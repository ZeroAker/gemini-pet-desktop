#!/usr/bin/env python3
"""Lightweight zero-dependency stdio MCP Server exposing live World of Warcraft telemetry.

Reads real-time GeminiPetBridge pixel telemetry from the local Gemini Pet GPU Vision Sidecar
(default http://127.0.0.1:8766/v1/vision/wow/telemetry) and exposes MCP tools for any MCP client.

Tools:
  - get_wow_live_state: Live WoW telemetry (zone, exact group count/mode, player HP & resource,
    pet HP, target/ToT/OT status, party deaths, loot quality).
  - get_wow_recent_observations: Recent screen observations & summaries from the local sidecar.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

SIDECAR_URL = os.environ.get("GEMINI_PET_SIDECAR_URL", "http://127.0.0.1:8766").rstrip("/")
PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_wow_live_state",
        "description": (
            "Read live World of Warcraft in-game telemetry decoded from the GeminiPetBridge addon "
            "(exact group headcount 0..40, solo/party/raid mode, zone name, player HP/resource type & %, "
            "pet HP, target name/kind/HP/ToT/OT aggro, teammate dead/low-HP counts, and recent rare/epic loot)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "refresh": {
                    "type": "boolean",
                    "description": "Force a fresh 3ms DXGI frame read if WoW is foreground (default true).",
                    "default": True,
                }
            },
        },
    },
    {
        "name": "get_wow_recent_observations",
        "description": "Read the latest visual/telemetry observations recorded by the local Gemini Pet Vision Sidecar.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of recent log entries to return (1..20, default 5).",
                    "default": 5,
                }
            },
        },
    },
]


def _http_get_json(path: str, timeout: float = 4.0) -> dict[str, Any]:
    url = f"{SIDECAR_URL}{path}"
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            return data if isinstance(data, dict) else {"ok": True, "data": data}
    except urllib.error.URLError as exc:
        return {
            "ok": False,
            "error": f"Cannot reach Gemini Pet Vision Sidecar at {url}: {exc.reason}. Make sure Gemini Pet Desktop is running.",
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _handle_tool_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "get_wow_live_state":
        refresh = bool(args.get("refresh", True))
        qs = "?refresh=1" if refresh else ""
        data = _http_get_json(f"/v1/vision/wow/telemetry{qs}")
        return {
            "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
            "isError": not bool(data.get("ok")),
        }
    if name == "get_wow_recent_observations":
        try:
            limit = max(1, min(20, int(args.get("limit", 5))))
        except (TypeError, ValueError):
            limit = 5
        data = _http_get_json("/v1/vision/logs")
        if data.get("ok") and isinstance(data.get("logs"), list):
            slim = []
            for entry in data["logs"][:limit]:
                if not isinstance(entry, dict):
                    continue
                slim.append(
                    {
                        "ts": entry.get("ts"),
                        "source": entry.get("source"),
                        "status": entry.get("status"),
                        "app_title": entry.get("app_title"),
                        "summary": entry.get("summary"),
                        "visible_evidence": entry.get("visible_evidence"),
                        "wow_state": entry.get("wow_state"),
                    }
                )
            payload = {"ok": True, "count": len(slim), "observations": slim}
        else:
            payload = data
        return {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
            "isError": not bool(payload.get("ok")),
        }
    return {
        "content": [{"type": "text", "text": json.dumps({"ok": False, "error": f"Unknown tool: {name}"})}],
        "isError": True,
    }


def handle_rpc_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    req_id = msg.get("id")
    method = str(msg.get("method") or "")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    # Notifications have no id and expect no response
    if req_id is None and method.startswith("notifications/"):
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "gemini-pet-wow-telemetry", "version": "1.0.0"},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        return {"jsonrpc": "2.0", "id": req_id, "result": _handle_tool_call(tool_name, tool_args)}

    if req_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    for line in sys.stdin:
        text = line.strip()
        if not text:
            continue
        try:
            msg = json.loads(text)
            if not isinstance(msg, dict):
                continue
            resp = handle_rpc_request(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
            sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
