from __future__ import annotations

import base64
import json
import logging
import re
import subprocess
import sys
import threading
import time
from typing import Any

import cv2
import numpy as np

from vision.privacy import redact_sensitive_text

logger = logging.getLogger("vision.wow_ocr")

# Persistent PowerShell worker using Windows native WinRT OCR (zh-Hant-TW / zh-Hant-HK) purely in RAM.
_PS_OCR_WORKER_SCRIPT = r"""
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Foundation, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
$chosen = ($langs | Where-Object { $_.LanguageTag -eq 'zh-Hant-TW' } | Select-Object -First 1)
if (-not $chosen) {
    $chosen = ($langs | Where-Object { $_.LanguageTag -like 'zh-Hant*' } | Select-Object -First 1)
}
if (-not $chosen) {
    $chosen = ($langs | Select-Object -First 1)
}
if (-not $chosen) {
    Write-Output '{"ready":false,"error":"No Windows OCR language installed"}'
    exit 1
}

$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($chosen)
if (-not $ocr) {
    Write-Output '{"ready":false,"error":"TryCreateFromLanguage returned null"}'
    exit 1
}

Write-Output (@{ ready = $true; lang = $chosen.LanguageTag } | ConvertTo-Json -Compress)

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $trimmed = $line.Trim()
    if (-not $trimmed) { continue }
    if ($trimmed -eq '{"cmd":"quit"}') { break }
    try {
        $req = $trimmed | ConvertFrom-Json
        $sw = [System.Diagnostics.Stopwatch]::StartNew()
        $texts = @{}
        if ($req.crops) {
            foreach ($prop in $req.crops.PSObject.Properties) {
                $slot = $prop.Name
                $b64 = [string]$prop.Value
                if (-not $b64) {
                    $texts[$slot] = ""
                    continue
                }
                try {
                    $bytes = [Convert]::FromBase64String($b64)
                    $ras = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
                    $writer = [Windows.Storage.Streams.DataWriter]::new($ras)
                    $writer.WriteBytes($bytes)
                    $null = Await ($writer.StoreAsync()) ([uint32])
                    $ras.Seek(0)
                    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ras)) ([Windows.Graphics.Imaging.BitmapDecoder])
                    $sbmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
                    $res = Await ($ocr.RecognizeAsync($sbmp)) ([Windows.Media.Ocr.OcrResult])
                    $writer.Dispose()
                    $ras.Dispose()
                    $texts[$slot] = [string]$res.Text
                } catch {
                    $texts[$slot] = ""
                }
            }
        }
        $sw.Stop()
        Write-Output (@{ ok = $true; texts = $texts; ms = [math]::Round($sw.Elapsed.TotalMilliseconds, 1) } | ConvertTo-Json -Compress -Depth 4)
    } catch {
        Write-Output (@{ ok = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress)
    }
}
"""

_CJK_SPACE_RE = re.compile(r"(?<=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef])\s+(?=[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef])")
_CJK_NUM_SPACE_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[0-9%])|(?<=[0-9%])\s+(?=[\u4e00-\u9fff])")
_NUM_PCT_SPACE_RE = re.compile(r"(?<=[0-9])\s+(?=%)")

OCR_ROI_SLOTS = ("PLAYER", "TARGET", "ZONE", "DPS", "ALERT", "RESOURCE")


def clean_ocr_cjk_text(raw: str, max_len: int = 160) -> str:
    txt = str(raw or "").replace("\r", " ").replace("\n", " ").strip()
    if not txt:
        return ""
    txt = re.sub(r"\s{2,}", " ", txt)
    txt = _CJK_SPACE_RE.sub("", txt)
    txt = _CJK_NUM_SPACE_RE.sub("", txt)
    txt = _NUM_PCT_SPACE_RE.sub("", txt)
    txt = redact_sensitive_text(txt).strip()
    return txt[:max_len]


def preprocess_crop_for_ocr(crop_bgr: np.ndarray) -> str:
    """Upscale tiny WoW HUD crops cleanly with Lanczos4 (no ringing halo on dense CJK strokes) and encode as lossless PNG."""
    h, w = crop_bgr.shape[:2]
    if h <= 0 or w <= 0:
        return ""
    scale = 1.0
    if h < 120:
        scale = min(2.0, 120.0 / max(1, h))
    elif w < 240:
        scale = min(2.0, 240.0 / max(1, w))
    if scale > 1.05:
        img = cv2.resize(
            crop_bgr,
            (max(8, int(round(w * scale))), max(8, int(round(h * scale)))),
            interpolation=cv2.INTER_LANCZOS4,
        )
    else:
        img = crop_bgr.copy()

    # Add clean dark padding border so WinRT OCR never clips edge characters
    padded = cv2.copyMakeBorder(img, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=(18, 18, 22))
    ok, buf = cv2.imencode(".png", padded)
    if not ok:
        return ""
    return base64.b64encode(buf.tobytes()).decode("ascii")


class WinRtOcrWorker:
    """Persistent Windows native WinRT OCR (zh-Hant) background worker for lossless 4K HUD crops."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._lang: str = ""
        self._available: bool | None = None

    @property
    def language(self) -> str:
        return self._lang

    def _ensure_started_locked(self) -> bool:
        if sys.platform != "win32":
            self._available = False
            return False
        if self._proc is not None and self._proc.poll() is None:
            return True
        if self._available is False:
            return False

        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            encoded_cmd = base64.b64encode(_PS_OCR_WORKER_SCRIPT.encode("utf-16le")).decode("ascii")
            self._proc = subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-EncodedCommand",
                    encoded_cmd,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            assert self._proc.stdout is not None
            ready_line = self._proc.stdout.readline().strip()
            if not ready_line:
                self._stop_locked()
                self._available = False
                return False
            info = json.loads(ready_line)
            if not info.get("ready"):
                logger.warning("WinRT OCR unavailable: %s", info.get("error"))
                self._stop_locked()
                self._available = False
                return False
            self._lang = str(info.get("lang") or "zh-Hant")
            self._available = True
            logger.info("Initialized persistent Windows WinRT OCR worker (lang=%s)", self._lang)
            return True
        except Exception as exc:
            logger.warning("Failed to start WinRT OCR worker: %s", exc)
            self._stop_locked()
            self._available = False
            return False

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write('{"cmd":"quit"}\n')
                proc.stdin.flush()
                proc.wait(timeout=1.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self._stop_locked()

    def read_wow_rois(
        self,
        raw_bgr: np.ndarray,
        rois: dict[str, list[int]],
    ) -> tuple[dict[str, str], float]:
        """Run lossless 4K OCR on calibrated text-bearing WoW ROIs (PLAYER/TARGET/ZONE/DPS/ALERT)."""
        if raw_bgr is None or not rois:
            return {}, 0.0

        raw_h, raw_w = raw_bgr.shape[:2]
        crops_payload: dict[str, str] = {}
        for slot in OCR_ROI_SLOTS:
            box = rois.get(slot)
            if not box or len(box) != 4:
                continue
            rx1 = max(0, min(raw_w - 2, int(round(box[0] * raw_w / 1000.0))))
            ry1 = max(0, min(raw_h - 2, int(round(box[1] * raw_h / 1000.0))))
            rx2 = max(rx1 + 2, min(raw_w, int(round(box[2] * raw_w / 1000.0))))
            ry2 = max(ry1 + 2, min(raw_h, int(round(box[3] * raw_h / 1000.0))))
            crop = raw_bgr[ry1:ry2, rx1:rx2]
            if slot == "TARGET" and crop.shape[0] >= 32 and crop.shape[1] >= 48:
                # Split [TARGET] into upper main frame (TARGET) + lower-right sub-frame (TARGET_TOT)
                # so debuff icons & ToT text never pollute Main Target OCR and VLM never mixes them up.
                th, tw = crop.shape[:2]
                main_crop = crop[: max(12, int(round(th * 0.58))), :]
                tot_crop = crop[int(round(th * 0.48)) :, int(round(tw * 0.42)) :]
                b64_main = preprocess_crop_for_ocr(main_crop)
                if b64_main:
                    crops_payload["TARGET"] = b64_main
                b64_tot = preprocess_crop_for_ocr(tot_crop)
                if b64_tot:
                    crops_payload["TARGET_TOT"] = b64_tot
            else:
                b64_png = preprocess_crop_for_ocr(crop)
                if b64_png:
                    crops_payload[slot] = b64_png

        if not crops_payload:
            return {}, 0.0

        t0 = time.perf_counter()
        with self._lock:
            if not self._ensure_started_locked():
                return {}, 0.0
            assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
            try:
                req_line = json.dumps({"crops": crops_payload}, ensure_ascii=False)
                self._proc.stdin.write(req_line + "\n")
                self._proc.stdin.flush()
                resp_line = self._proc.stdout.readline().strip()
                if not resp_line:
                    self._stop_locked()
                    return {}, 0.0
                data = json.loads(resp_line)
                if not data.get("ok"):
                    return {}, 0.0
                raw_texts = data.get("texts") or {}
                cleaned: dict[str, str] = {}
                for slot, raw_val in raw_texts.items():
                    c = clean_ocr_cjk_text(str(raw_val or ""))
                    if c:
                        cleaned[slot] = c
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return cleaned, round(elapsed_ms, 1)
            except Exception as exc:
                logger.warning("WinRT OCR request failed (restarting worker next call): %s", exc)
                self._stop_locked()
                return {}, 0.0
