from __future__ import annotations

DEBUG_HTML = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Local GPU Vision Workbench — 多遊戲視覺認知與訓練台</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0d101b; color: #e8eeff; padding: 16px 20px; }
    .top { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; padding-bottom: 12px; border-bottom: 1px solid rgba(255,255,255,0.1); }
    .title { font-size: 18px; font-weight: 700; }
    .meta { font-size: 12px; color: #9aa7c7; font-family: ui-monospace, Consolas, monospace; }
    .actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .tabs { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }
    .tab-btn { background: rgba(255,255,255,0.05); color: #b9c6e6; border: 1px solid rgba(255,255,255,0.12); border-radius: 10px; padding: 8px 14px; cursor: pointer; font-size: 13px; font-weight: 600; }
    .tab-btn.active { background: rgba(116,185,255,0.22); color: #ffffff; border-color: rgba(116,185,255,0.6); }
    .tab-pane { display: none; }
    .tab-pane.active { display: block; }
    button { background: rgba(116,185,255,0.16); color: #dfeaff; border: 1px solid rgba(116,185,255,0.35); border-radius: 8px; padding: 6px 12px; cursor: pointer; font-size: 12px; }
    button:hover { background: rgba(116,185,255,0.28); }
    button.primary { background: rgba(46,204,113,0.25); border-color: rgba(46,204,113,0.6); color: #d6ffea; font-weight: 600; }
    button.primary:hover { background: rgba(46,204,113,0.38); }
    button.danger { background: rgba(231,76,60,0.2); border-color: rgba(231,76,60,0.5); color: #ffd4d0; }
    button.danger:hover { background: rgba(231,76,60,0.35); }
    input[type="text"], input[type="number"], select, textarea {
      background: rgba(15,18,30,0.9); color: #eef3ff; border: 1px solid rgba(255,255,255,0.16);
      border-radius: 7px; padding: 6px 8px; font-size: 12px;
    }
    .list { display: flex; flex-direction: column; gap: 10px; max-width: 1060px; }
    .card { background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; padding: 12px 14px; }
    .row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; font-size: 12px; }
    .badge { padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 11px; }
    .b-react, .b-ok { background: rgba(46,204,113,0.2); color: #55efc4; }
    .b-quiet { background: rgba(116,185,255,0.18); color: #74b9ff; }
    .b-trigger { background: rgba(245,190,65,0.24); color: #ffd76a; }
    .b-pass { background: rgba(130,150,190,0.16); color: #a7b7d9; }
    .b-skipped_static { background: rgba(255,255,255,0.08); color: #9aa7c7; }
    .b-blocked { background: rgba(231,76,60,0.22); color: #ff7675; }
    .b-bubble-shown { background: rgba(46,204,113,0.32); color: #b8ffda; border: 1px solid rgba(46,204,113,0.65); }
    .b-bubble-quiet { background: rgba(245,190,65,0.18); color: #ffd76a; border: 1px solid rgba(245,190,65,0.4); }
    .b-bubble-skipped { background: rgba(160,174,205,0.18); color: #c7d2ea; border: 1px solid rgba(160,174,205,0.38); }
    .b-bubble-error { background: rgba(231,76,60,0.26); color: #ffb3b0; border: 1px solid rgba(231,76,60,0.55); }
    .b-bubble-pending { background: rgba(116,185,255,0.12); color: #9fcfff; border: 1px dashed rgba(116,185,255,0.45); }
    .bubble-reply-box { font-size: 13px; color: #eafff2; background: rgba(46,204,113,0.12); border-left: 3px solid #2ecc71; padding: 6px 10px; margin: 6px 0 8px; border-radius: 5px; line-height: 1.45; }
    .filter-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
    .filter-btn { background: rgba(255,255,255,0.05); color: #b5c3e3; border: 1px solid rgba(255,255,255,0.12); border-radius: 999px; padding: 5px 12px; font-size: 12px; cursor: pointer; }
    .filter-btn.active { background: rgba(116,185,255,0.24); color: #fff; border-color: rgba(116,185,255,0.65); font-weight: 600; }
    .b-wow { background: rgba(245,190,65,0.22); color: #ffd76a; border: 1px solid rgba(245,190,65,0.4); }
    .app { color: #b8c7e8; font-weight: 600; }
    .summary { font-size: 14px; line-height: 1.5; color: #f4f7ff; margin: 4px 0 8px; }
    .kws { display: flex; gap: 6px; flex-wrap: wrap; }
    .kw { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: rgba(162,155,254,0.18); color: #c7c2ff; font-family: ui-monospace, Consolas, monospace; }
    .ev { font-size: 12px; color: #9ee6c2; background: rgba(46,204,113,0.08); border-left: 2px solid #2ecc71; padding: 5px 9px; margin: 5px 0 7px; border-radius: 4px; }
    .wow-chips { display: flex; gap: 6px; flex-wrap: wrap; margin: 6px 0; }
    .wchip { font-size: 11px; padding: 3px 8px; border-radius: 6px; background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.12); }
    .wchip.player { border-color: rgba(80,230,120,0.5); color: #8af5a7; }
    .wchip.target { border-color: rgba(255,95,95,0.5); color: #ff9c9c; }
    .wchip.zone { border-color: rgba(75,215,245,0.5); color: #89e5fb; }
    .preview-box { margin-bottom: 14px; display: none; }
    .preview-box img { max-width: 680px; width: 100%; border-radius: 10px; border: 1px solid rgba(255,255,255,0.14); }
    .empty { color: #8c98b8; padding: 20px 0; }

    /* WoW Calibrator */
    .grid-2 { display: grid; grid-template-columns: 340px 1fr; gap: 16px; align-items: start; }
    @media (max-width: 980px) { .grid-2 { grid-template-columns: 1fr; } }
    .panel { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; padding: 14px; }
    .panel h3 { margin: 0 0 10px; font-size: 14px; color: #dbe6ff; }
    .slot-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
    .slot-btn { padding: 5px 10px; border-radius: 8px; font-size: 12px; font-weight: 700; border: 2px solid transparent; background: rgba(255,255,255,0.06); color: #e8eeff; cursor: pointer; }
    .slot-btn.active { box-shadow: 0 0 0 2px #fff; }
    .canvas-wrap { position: relative; background: #070910; border: 1px solid rgba(255,255,255,0.15); border-radius: 10px; overflow: hidden; min-height: 260px; display: flex; align-items: center; justify-content: center; }
    #roiCanvas { display: block; max-width: 100%; height: auto; cursor: crosshair; user-select: none; }
    .roi-item { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 5px 8px; margin-bottom: 5px; border-radius: 7px; background: rgba(255,255,255,0.04); font-size: 12px; font-family: ui-monospace, Consolas, monospace; }
    .char-row { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 6px 8px; margin-bottom: 6px; border-radius: 7px; background: rgba(255,255,255,0.04); font-size: 12px; }
    .form-inline { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
    .form-inline input, .form-inline select { flex: 1; min-width: 85px; }
    .status-toast { font-size: 12px; color: #7ef5b5; min-height: 18px; margin-top: 6px; }

    /* Modal */
    .modal-bg { position: fixed; inset: 0; background: rgba(5,7,14,0.82); display: none; align-items: center; justify-content: center; z-index: 999; padding: 16px; }
    .modal-bg.open { display: flex; }
    .modal { background: #14192a; border: 1px solid rgba(255,255,255,0.16); border-radius: 14px; max-width: 980px; width: 100%; max-height: 92vh; overflow-y: auto; padding: 16px 18px; }
    .modal-grid { display: grid; grid-template-columns: 1.1fr 1fr; gap: 14px; align-items: start; }
    @media (max-width: 860px) { .modal-grid { grid-template-columns: 1fr; } }
    .modal img { width: 100%; border-radius: 8px; border: 1px solid rgba(255,255,255,0.14); }
    .field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 8px; }
    .field label { font-size: 11px; color: #9eb0d6; }
    .field-row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }

    /* Sample cards */
    .sample-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 12px; }
    .sample-card { background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.1); border-radius: 12px; padding: 12px; display: flex; flex-direction: column; gap: 8px; }
    .sample-card img { width: 100%; border-radius: 8px; border: 1px solid rgba(255,255,255,0.12); max-height: 220px; object-fit: contain; background: #080b12; }
    .sample-json { font-size: 11px; font-family: ui-monospace, Consolas, monospace; color: #b7c8eb; background: rgba(0,0,0,0.28); padding: 8px; border-radius: 8px; max-height: 150px; overflow: auto; white-space: pre-wrap; margin: 0; }

    /* Refined Header, Quick Bar, Config Groups & Manual */
    .hdr-pills { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }
    .hpill { font-size: 11px; padding: 2px 9px; border-radius: 999px; background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.12); color: #cfd9f2; font-family: ui-monospace, Consolas, monospace; }
    .hpill.ok { border-color: rgba(46,204,113,0.45); color: #8af5a7; background: rgba(46,204,113,0.1); }
    .hpill.warn { border-color: rgba(245,190,65,0.45); color: #ffd76a; background: rgba(245,190,65,0.1); }
    .hpill.err { border-color: rgba(231,76,60,0.45); color: #ff9c9c; background: rgba(231,76,60,0.12); }
    .quick-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.09); border-radius: 11px; padding: 8px 12px; margin-bottom: 10px; }
    .quick-bar .q-left { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .quick-bar .q-right { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
    .grid-stream { display: grid; grid-template-columns: minmax(400px, 500px) 1fr; gap: 16px; align-items: start; }
    @media (max-width: 1040px) { .grid-stream { grid-template-columns: 1fr; } }
    .stream-sticky { position: sticky; top: 12px; }
    .cfg-group { background: rgba(255,255,255,0.025); border: 1px solid rgba(255,255,255,0.08); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
    .cfg-group-title { font-size: 12px; font-weight: 700; color: #b8ceff; margin: 0 0 8px; display: flex; align-items: center; justify-content: space-between; gap: 6px; }
    .preset-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
    .preset-btn { font-size: 11.5px; padding: 4px 10px; background: rgba(124,111,247,0.14); border-color: rgba(124,111,247,0.42); color: #dfd9ff; }
    .preset-btn:hover { background: rgba(124,111,247,0.28); }
    .legacy-dim { opacity: 0.52; transition: opacity 0.18s; }
    .legacy-dim:hover { opacity: 0.92; }
    .ov-note { font-size: 11px; color: #ffd76a; background: rgba(245,190,65,0.1); border-left: 2px solid #f5be41; padding: 4px 8px; border-radius: 4px; margin: 4px 0 8px; display: none; }
    .save-bar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; position: sticky; bottom: 0; background: rgba(15,19,32,0.95); padding: 10px 4px 2px; border-top: 1px solid rgba(255,255,255,0.08); margin-top: 6px; }
    .manual-wrap { max-width: 1120px; display: flex; flex-direction: column; gap: 12px; }
    .manual-top { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; justify-content: space-between; }
    .manual-nav { display: flex; gap: 6px; flex-wrap: wrap; }
    .manual-nav a { color: #b9d1ff; font-size: 12px; text-decoration: none; padding: 4px 10px; border-radius: 999px; background: rgba(116,185,255,0.1); border: 1px solid rgba(116,185,255,0.28); }
    .manual-nav a:hover { background: rgba(116,185,255,0.22); }
    .manual-sec { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.09); border-radius: 12px; padding: 14px 16px; }
    .manual-sec h3 { margin: 0 0 10px; font-size: 15px; color: #e2ebff; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .manual-sec p, .manual-sec li { font-size: 13px; line-height: 1.6; color: #cbd6ee; }
    .manual-sec ul, .manual-sec ol { margin: 6px 0; padding-left: 20px; }
    .manual-flow { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin: 8px 0; }
    .m-node { font-size: 12px; padding: 6px 10px; border-radius: 8px; background: rgba(116,185,255,0.12); border: 1px solid rgba(116,185,255,0.3); color: #e8f1ff; font-weight: 600; }
    .m-arrow { color: #7e8fb3; font-weight: 700; }
    .manual-tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; margin-top: 6px; }
    .manual-tbl th, .manual-tbl td { border: 1px solid rgba(255,255,255,0.09); padding: 7px 9px; text-align: left; vertical-align: top; }
    .manual-tbl th { background: rgba(255,255,255,0.06); color: #dce7ff; font-weight: 600; }
    .manual-tbl td { color: #c7d3ec; }
    .manual-tbl code { font-family: ui-monospace, Consolas, monospace; font-size: 11.5px; background: rgba(0,0,0,0.32); padding: 1px 5px; border-radius: 4px; color: #9ee6c2; }
    .manual-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px; margin-top: 8px; }
    .manual-mini { background: rgba(0,0,0,0.2); border: 1px solid rgba(255,255,255,0.08); border-radius: 9px; padding: 10px 12px; }
    .manual-mini strong { font-size: 13px; color: #e8f0ff; }
    .tab-btn.manual-tab { border-color: rgba(162,155,254,0.35); color: #d6d2ff; }
    .tab-btn.manual-tab.active { background: rgba(162,155,254,0.24); border-color: rgba(162,155,254,0.7); color: #fff; }
    .help-icon-btn { width: 30px; height: 30px; padding: 0; border-radius: 999px; font-weight: 700; font-size: 14px; display: inline-flex; align-items: center; justify-content: center; border-color: rgba(162,155,254,0.45); color: #d6d2ff; }
    .help-icon-btn:hover { background: rgba(162,155,254,0.22); }
    .modal-sm { max-width: 480px; }
    .modal-err { font-size: 12px; color: #ff9c9c; min-height: 16px; margin-top: 4px; }
    .toast-stack { position: fixed; top: 16px; right: 16px; z-index: 1200; display: flex; flex-direction: column; gap: 8px; max-width: min(400px, calc(100vw - 32px)); pointer-events: none; }
    .toast-item { pointer-events: auto; display: flex; align-items: flex-start; gap: 10px; background: #192036; border: 1px solid rgba(116,185,255,0.45); border-radius: 10px; padding: 10px 12px; font-size: 12.5px; line-height: 1.45; color: #eef3ff; box-shadow: 0 10px 26px rgba(0,0,0,0.45); }
    .toast-item.ok { border-color: rgba(46,204,113,0.65); background: #132820; color: #dcffea; }
    .toast-item.error { border-color: rgba(231,76,60,0.72); background: #2c1619; color: #ffd9d6; }
    .toast-close { background: transparent; border: none; color: inherit; opacity: 0.72; padding: 0 2px; font-size: 14px; line-height: 1; cursor: pointer; margin-left: auto; }
    .toast-close:hover { opacity: 1; background: transparent; }
    button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible, a:focus-visible {
      outline: 2px solid #8ab4ff;
      outline-offset: 2px;
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        transition: none !important;
        animation: none !important;
        scroll-behavior: auto !important;
      }
    }
  </style>
</head>
<body>
  <div class="top">
    <div>
      <div class="title">👁️ Local GPU Vision Workbench — 多遊戲視覺認知與訓練工作台</div>
      <div class="hdr-pills" id="hdrPills"></div>
      <div class="meta" id="statusLine" style="margin-top:4px;font-size:11px;opacity:0.78;">載入狀態中...</div>
    </div>
    <div class="actions">
      <label class="meta"><input type="checkbox" id="previewChk" /> 顯示最新一幀（純 RAM）</label>
      <label class="meta"><input type="checkbox" id="autoChk" checked /> 每 2 秒自動刷新</label>
      <button id="refreshBtn" type="button">🔄 立即刷新</button>
      <button id="clearBtn" type="button">🗑️ 清空紀錄</button>
      <button type="button" class="help-icon-btn" id="quickHelpBtn" data-action="switch-tab" data-tab-target="manual" title="快捷開啟使用手冊" aria-label="開啟使用手冊">?</button>
    </div>
  </div>

  <div class="tabs" role="tablist" aria-label="視覺工作台分頁">
    <button type="button" class="tab-btn active" id="tabbtn-logs" role="tab" aria-selected="true" aria-controls="tab-logs" tabindex="0" data-tab="logs">📋 觀察日誌</button>
    <button type="button" class="tab-btn" id="tabbtn-stream" role="tab" aria-selected="false" aria-controls="tab-stream" tabindex="-1" data-tab="stream">⚙️ 監測與冷卻</button>
    <button type="button" class="tab-btn" id="tabbtn-game-atlas" role="tab" aria-selected="false" aria-controls="tab-game-atlas" tabindex="-1" data-tab="game-atlas">🎮 遊戲圖鑑 (Atlas)</button>
    <button type="button" class="tab-btn" id="tabbtn-wow-cal" role="tab" aria-selected="false" aria-controls="tab-wow-cal" tabindex="-1" data-tab="wow-cal">🔌 WoW Bridge & ROI</button>
    <button type="button" class="tab-btn" id="tabbtn-wow-samples" role="tab" aria-selected="false" aria-controls="tab-wow-samples" tabindex="-1" data-tab="wow-samples">📚 範例庫與飛輪</button>
    <button type="button" class="tab-btn manual-tab" id="tabbtn-manual" role="tab" aria-selected="false" aria-controls="tab-manual" tabindex="-1" data-tab="manual">📖 使用手冊</button>
  </div>

  <!-- TAB 1: LOGS -->
  <div class="tab-pane active" id="tab-logs" role="tabpanel" aria-labelledby="tabbtn-logs">
    <div class="quick-bar" id="logsQuickBar">
      <div class="q-left" id="logsQuickChips">
        <span class="hpill">載入即時冷卻狀態中...</span>
      </div>
      <div class="q-right">
        <button type="button" id="logsQuickToggleBtn" data-action="toggle-stream-runtime">⏸️ 暫停／啟動</button>
        <button type="button" id="logsQuickTestBtn" data-action="run-quick-test">⚡ 立即試跑</button>
        <button type="button" class="primary" data-action="switch-tab" data-tab-target="stream">⚙️ 調整冷卻</button>
      </div>
    </div>
    <div class="filter-bar" id="logFilterBar" style="margin-bottom:6px;">
      <span class="meta" style="align-self:center;">類型：</span>
      <button type="button" class="filter-btn active" data-filter="all">全部 <span id="cntAll"></span></button>
      <button type="button" class="filter-btn" data-filter="proactive">💬 PROACTIVE（4K 精讀／主動反應） <span id="cntProactive"></span></button>
      <button type="button" class="filter-btn" data-filter="stream">📡 STREAM（Stage 1 低清快篩） <span id="cntStream"></span></button>
      <button type="button" class="filter-btn" data-filter="capture">📸 CAPTURE（手動截圖辨識） <span id="cntCapture"></span></button>
    </div>
    <div class="filter-bar" id="statusFilterBar">
      <span class="meta" style="align-self:center;">狀態（可多選）：</span>
      <button type="button" class="filter-btn active" data-status="all">全部狀態</button>
      <button type="button" class="filter-btn" data-status="react">🟢 REACT <span id="stCnt_react"></span></button>
      <button type="button" class="filter-btn" data-status="bubble_shown">💬 已顯示 BUBBLE <span id="stCnt_bubble_shown"></span></button>
      <button type="button" class="filter-btn" data-status="bubble_missed">🚫 REACT 未顯示 <span id="stCnt_bubble_missed"></span></button>
      <button type="button" class="filter-btn" data-status="trigger">⚡ TRIGGER <span id="stCnt_trigger"></span></button>
      <button type="button" class="filter-btn" data-status="pass">⚪ PASS <span id="stCnt_pass"></span></button>
      <button type="button" class="filter-btn" data-status="quiet">🔵 QUIET <span id="stCnt_quiet"></span></button>
      <button type="button" class="filter-btn" data-status="ok">✅ OK <span id="stCnt_ok"></span></button>
      <button type="button" class="filter-btn" data-status="skipped_static">⏸️ SKIPPED <span id="stCnt_skipped_static"></span></button>
      <button type="button" class="filter-btn" data-status="blocked">🛡️ BLOCKED <span id="stCnt_blocked"></span></button>
    </div>
    <div class="preview-box" id="previewBox"><img id="previewImg" alt="最新擷取畫面預覽（純記憶體）" /></div>
    <div class="list" id="logList"><div class="empty">尚無觀察紀錄，待桌寵主動掃描一次或點擊「測試辨識畫面」後顯示。</div></div>
  </div>

  <!-- TAB 1.5: STREAM WATCHER & COOLDOWN SETTINGS -->
  <div class="tab-pane" id="tab-stream" role="tabpanel" aria-labelledby="tabbtn-stream">
    <div class="grid-stream">
      <div class="panel">
        <div class="row" style="justify-content:space-between;margin-bottom:6px;">
          <h3 style="margin:0;">⚙️ 主動監測與冷卻設定</h3>
          <button type="button" data-action="switch-tab" data-tab-target="manual" data-scroll-id="manual-cooldowns" style="font-size:11px;padding:3px 8px;">📖 參數說明</button>
        </div>
        <div class="meta" id="streamCfgPath" style="margin-bottom:8px;word-break:break-all;font-size:11px;"></div>

        <div class="preset-bar">
          <span class="meta" style="align-self:center;">快捷預設：</span>
          <button type="button" class="preset-btn" data-action="apply-stream-preset" data-preset="game_quiet">🎮 遊戲低干擾</button>
          <button type="button" class="preset-btn" data-action="apply-stream-preset" data-preset="balanced">⚖️ 均衡日常</button>
          <button type="button" class="preset-btn" data-action="apply-stream-preset" data-preset="active">💬 積極互動</button>
          <button type="button" class="preset-btn" data-action="apply-stream-preset" data-preset="focus">🤫 安靜專注</button>
        </div>

        <div class="cfg-group">
          <div class="cfg-group-title"><span>1. 引擎與畫質</span><span class="meta">熱重載</span></div>
          <div class="field"><label><input type="checkbox" id="stEnabledChk" checked /> 啟用標準主動監測（整合 OS 雜訊過濾、視窗切換防抖與新鮮度保護）</label></div>
          <div class="field"><label><input type="checkbox" id="stWowOnlyChk" /> 僅於魔獸世界前景時執行監測 (WoW Only)</label></div>
          <div class="field-row">
            <div class="field">
              <label for="stPipelineModeSel">分析模式</label>
              <select id="stPipelineModeSel">
                <option value="single_pass" selected>⚡ 單次直讀（推薦）</option>
                <option value="two_stage">🎞️ 兩段式（Stage 1→2）</option>
              </select>
            </div>
            <div class="field">
              <label for="stProactiveResSel">分析解析度（清晰 vs 速度）</label>
              <select id="stProactiveResSel">
                <option value="0x0">🔄 跟隨桌寵設定（預設）</option>
                <option value="960x540">540p（960×540 · 最快）</option>
                <option value="1280x720">720p（1280×720 · 均衡）</option>
                <option value="1600x900">900p（1600×900 · 清晰）</option>
                <option value="1920x1080">1080p（1920×1080 · 高清）</option>
                <option value="2560x1440">2K（2560×1440 · 極清）</option>
                <option value="3840x2160">4K（3840×2160 · 原生）</option>
              </select>
            </div>
          </div>
          <div id="legacyTwoStageBlock" class="legacy-dim" style="margin-top:4px;padding-top:6px;border-top:1px dashed rgba(255,255,255,0.1);">
            <div class="field">
              <label>兩段式 Stage 1 快篩畫面模式（單次直讀模式下不適用）</label>
              <div style="display:flex;gap:8px;margin-top:3px;flex-wrap:wrap;">
                <button type="button" class="slot-btn" id="stModeSingleBtn" style="border-color:#74b9ff;font-size:11px;">🖼️ 單張低清 (640×360)</button>
                <button type="button" class="slot-btn" id="stModeStripBtn" style="border-color:#50e678;font-size:11px;">🎞️ 3 幀動態條 (T-6/T-3/NOW)</button>
              </div>
            </div>
            <div class="field" style="margin-bottom:0;">
              <label for="stHiresSourceSel">Stage 2 精讀畫面來源（僅兩段式）</label>
              <select id="stHiresSourceSel">
                <option value="trigger_frame">⚡ 觸發當下 RAM 原幀（推薦）</option>
                <option value="fresh_capture">📸 觸發後即時重新擷取</option>
              </select>
            </div>
          </div>
        </div>

        <div class="cfg-group">
          <div class="cfg-group-title"><span>2. 通用／遊戲冷卻與防抖</span><span class="meta">單位：秒</span></div>
          <div class="ov-note" id="stCooldownOvNote"></div>
          <div class="field-row">
            <div class="field">
              <label for="stCooldownInput">命中後反應冷卻（全局／遊戲，15–600）</label>
              <input type="number" id="stCooldownInput" min="15" max="600" step="5" value="120" />
            </div>
            <div class="field">
              <label for="stAiQuietCooldownInput">AI 靜音短冷卻（0=無冷卻，0–600）</label>
              <input type="number" id="stAiQuietCooldownInput" min="0" max="600" step="10" value="60" />
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label for="stIntervalInput">掃描頻率（1.5–30）</label>
              <input type="number" id="stIntervalInput" min="1.5" max="30" step="0.5" value="4" />
            </div>
            <div class="field">
              <label for="stSettleInput">切視窗穩定等待（0.4–5）</label>
              <input type="number" id="stSettleInput" min="0.4" max="5" step="0.2" value="1.8" />
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label for="stMaxStaleInput">畫面過期上限（4–30）</label>
              <input type="number" id="stMaxStaleInput" min="4" max="30" step="1" value="12" />
            </div>
            <div class="field">
              <label for="stGlobalDiffInput">全畫面變動門檻 (Diff)</label>
              <input type="number" id="stGlobalDiffInput" min="0.3" max="20" step="0.2" value="2.2" />
            </div>
          </div>
          <div class="field" style="margin-bottom:0;">
            <label for="stRoiDiffInput">WoW ROI 局部變動門檻</label>
            <input type="number" id="stRoiDiffInput" min="0.5" max="25" step="0.2" value="2.6" />
          </div>
        </div>

        <div class="cfg-group">
          <div class="cfg-group-title"><span>3. 非遊戲／瀏覽器防洗版冷卻</span><span class="meta">Chrome / YouTube 等</span></div>
          <div class="field-row">
            <div class="field">
              <label for="stVideoCooldownInput">影片／YouTube 冷卻（0=跟隨全局）</label>
              <input type="number" id="stVideoCooldownInput" min="0" max="3600" step="30" value="300" />
            </div>
            <div class="field">
              <label for="stVideoDwellInput">影片停留觸發秒數（5–120）</label>
              <input type="number" id="stVideoDwellInput" min="5" max="120" step="5" value="20" />
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label for="stNonGameCooldownInput">其他非遊戲冷卻（0=內建預設）</label>
              <input type="number" id="stNonGameCooldownInput" min="0" max="3600" step="30" value="0" />
            </div>
            <div class="field">
              <label for="stNonGameQuietTtlInput">本地 quiet 防重掃 TTL（0=關閉）</label>
              <input type="number" id="stNonGameQuietTtlInput" min="0" max="1800" step="15" value="120" />
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label for="stCrossSceneGapInput">跨場景最短間隔（5–180）</label>
              <input type="number" id="stCrossSceneGapInput" min="5" max="180" step="5" value="25" />
            </div>
            <div class="field">
              <label for="stNonGameOcrIntervalInput">報錯 OCR 掃描間隔（1.5–30）</label>
              <input type="number" id="stNonGameOcrIntervalInput" min="1.5" max="30" step="0.5" value="4" />
            </div>
          </div>
          <div class="field" style="margin-bottom:0;"><label><input type="checkbox" id="stNonGameOcrChk" checked /> 啟用非遊戲報錯 OCR 快速通道（Terminal / IDE）</label></div>
        </div>

        <div class="cfg-group" style="margin-bottom:6px;">
          <div class="cfg-group-title"><span>4. 魔獸世界專屬警報門檻</span><span class="meta">Bridge 即時偵測</span></div>
          <div class="field">
            <label for="stWowDeathCooldownInput">WoW 死亡／跑屍冷卻（秒，0=關閉）</label>
            <input type="number" id="stWowDeathCooldownInput" min="0" max="3600" step="30" value="300" />
          </div>
          <div class="field-row" style="margin-bottom:0;">
            <div class="field" style="margin-bottom:0;">
              <label for="stWowOtCooldownInput">WoW OT 播報冷卻（秒，0=關閉）</label>
              <input type="number" id="stWowOtCooldownInput" min="0" max="3600" step="30" value="600" />
            </div>
            <div class="field" style="margin-bottom:0;">
              <label for="stWowOtMinGroupInput">WoW OT 最少隊伍人數（2–40）</label>
              <input type="number" id="stWowOtMinGroupInput" min="2" max="40" step="1" value="3" />
            </div>
          </div>
        </div>

        <div class="save-bar">
          <button class="primary" id="saveStreamCfgBtn" type="button">💾 儲存監測設定</button>
          <button id="toggleStreamRunBtn" type="button">▶️ 啟動／暫停背景監測</button>
          <span class="status-toast" id="streamStatusMsg" style="margin-top:0;"></span>
        </div>
      </div>

      <div class="panel stream-sticky">
        <div class="row" style="justify-content:space-between;margin-bottom:10px;">
          <strong style="font-size:14px;">💓 即時心跳與最新分析畫面預覽</strong>
          <div class="row" style="margin:0;">
            <button id="testScoutOnceBtn" type="button">⚡ 立即試跑一次</button>
            <button id="testFullCascadeBtn" type="button">🔥 強制完整精讀</button>
          </div>
        </div>
        <div class="wow-chips" id="streamMetricChips" style="margin-bottom:8px;"></div>
        <div class="wow-chips" id="streamCooldownChips" style="margin-bottom:10px;"></div>
        <div class="ev" id="streamLastScoutBox">尚未執行分析。</div>
        <div style="margin-top:10px;">
          <div class="meta" style="margin-bottom:6px;">🎞️ 最新一次送入 VLM 的畫面：</div>
          <img id="streamScoutPreviewImg" alt="最近一次 Stage 1 快篩預覽" style="width:100%;max-width:760px;border-radius:10px;border:1px solid rgba(255,255,255,0.14);background:#070910;min-height:120px;object-fit:contain;" />
        </div>
      </div>
    </div>
  </div>

  <!-- TAB 2: WOW CALIBRATOR -->
  <div class="tab-pane" id="tab-wow-cal" role="tabpanel" aria-labelledby="tabbtn-wow-cal">
    <div class="panel" style="margin-bottom:14px;border-color:rgba(75,215,245,0.28);">
      <div class="row" style="justify-content:space-between;margin-bottom:8px;">
        <div class="row" style="margin:0;">
          <strong style="font-size:14px;">🔌 GeminiPetBridge 官方 API 遙測即時檢測</strong>
          <span class="badge b-skipped_static" id="bridgeLiveBadge">尚未檢測</span>
        </div>
        <div class="row" style="margin:0;">
          <button class="primary" id="bridgeDelayTestBtn" type="button" title="點擊後 3 秒內 Alt+Tab 切換至 WoW 畫面即可即時解碼">⏱️ 3 秒後即時檢測 Bridge</button>
          <button id="bridgePollNowBtn" type="button">🔄 讀取即時／快取遙測</button>
          <label class="meta" style="display:flex;align-items:center;gap:4px;"><input type="checkbox" id="bridgeAutoChk" /> 每 2 秒自動刷新</label>
        </div>
      </div>
      <div class="status-toast" id="bridgeTestStatusMsg" style="margin-top:0;margin-bottom:8px;"></div>
      <div class="wow-chips" id="bridgeLiveChips" style="margin-bottom:8px;"></div>
      <pre class="sample-json" id="bridgeRawJson" style="max-height:170px;margin:0;">點擊「⏱️ 3 秒後即時檢測 Bridge」再 Alt+Tab 切入 WoW，即可即時驗證左上角像素橋接解碼結果。</pre>
    </div>
    <div class="grid-2">
      <div class="panel">
        <h3>⚙️ WoW 特化設定</h3>
        <div class="meta" id="wowProfilePath" style="margin-bottom:10px;word-break:break-all;"></div>
        <div class="field"><label><input type="checkbox" id="wowEnabledChk" checked /> 啟用魔獸世界專屬 Schema + 防混淆規則</label></div>
        <div class="field"><label><input type="checkbox" id="wowHudStripChk" checked /> 合成 4K 原清 HUD 放大條（細字清晰 3–4 倍）</label></div>
        <div class="field"><label><input type="checkbox" id="wowFewShotChk" checked /> 自動注入已修正的 Few-Shot 標準範例</label></div>
        <div class="field">
          <label for="wowMaxFewShot">每次推論最多注入範例數（0–3）</label>
          <input type="number" id="wowMaxFewShot" min="0" max="3" value="2" />
        </div>

        <hr style="border:none;border-top:1px solid rgba(255,255,255,0.09);margin:12px 0;" />
        <h3>🧙‍♂️ 主人角色名單（Roster）</h3>
        <div class="meta" style="margin-bottom:8px;">填寫您的主要／分身角色名稱，系統即可精準區分「玩家 vs Boss／隊友」。</div>
        <div id="charList"></div>
        <div class="form-inline">
          <input type="text" id="newCharName" placeholder="角色名（如 ZeroMage）" />
          <input type="text" id="newCharClass" placeholder="職業（如 法師）" />
        </div>
        <div class="form-inline">
          <input type="text" id="newCharRole" placeholder="定位（DPS/Tank/Heal）" />
          <select id="newCharVer">
            <option value="forever">WoW Forever</option>
            <option value="retail">WoW Retail</option>
            <option value="all">全版本共用</option>
          </select>
          <button id="addCharBtn" type="button">➕ 新增</button>
        </div>

        <hr style="border:none;border-top:1px solid rgba(255,255,255,0.09);margin:12px 0;" />
        <h3>📐 已設定 ROI 座標（<span id="roiVerBadge">forever</span>）</h3>
        <div id="roiCoordList"></div>
        <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;">
          <button class="primary" id="saveWowProfileBtn" type="button">💾 儲存 WoW 設定</button>
          <button class="danger" id="clearAllRoisBtn" type="button">清空此版本框線</button>
        </div>
        <div class="status-toast" id="calStatusMsg"></div>
      </div>

      <div class="panel">
        <div class="row" style="justify-content:space-between;margin-bottom:10px;">
          <div class="row" style="margin:0;">
            <strong style="font-size:14px;">🎯 ROI 拖曳框選工具</strong>
            <select id="calVersionSelect">
              <option value="forever">WoW Forever（永恆版）</option>
              <option value="retail">WoW Retail（正式服）</option>
            </select>
          </div>
          <div class="row" style="margin:0;">
            <button id="calDelayCapBtn" type="button" title="點擊後 3 秒內 Alt+Tab 切換至 WoW 畫面即可自動擷取">⏱️ 3 秒後擷取 WoW 畫面</button>
            <button id="calNowCapBtn" type="button">📸 立即擷取</button>
            <button id="calLoadLatestBtn" type="button">🖼️ 載入最新 WoW 幀</button>
            <button id="calPreviewCompositeBtn" type="button">🧪 預覽 4K 合成效果</button>
          </div>
        </div>
        <div class="meta" style="margin-bottom:8px;">步驟：1) 擷取或載入 WoW 截圖 → 2) 點擊下方標籤按鈕 → 3) 於圖片上拖曳框選對應區域 → 4) 點擊左側「💾 儲存 WoW 設定」。</div>
        <div class="slot-bar" id="slotBtnBar"></div>
        <div class="canvas-wrap">
          <canvas id="roiCanvas" width="960" height="540"></canvas>
        </div>
        <div id="compositePreviewWrap" style="display:none;margin-top:12px;">
          <div class="row" style="justify-content:space-between;">
            <span class="meta">🧪 合成效果預覽（實際送交 VLM 的圖片：頂部 4K 放大 HUD 條 + 底部標框全景）</span>
            <button type="button" data-action="hide-element" data-target-id="compositePreviewWrap">收起預覽</button>
          </div>
          <img id="compositePreviewImg" alt="WoW 合成效果預覽圖" style="width:100%;border-radius:10px;border:1px solid rgba(255,255,255,0.16);" />
          <div id="compositePreviewStats" class="ev" style="display:none;margin-top:8px;"></div>
          <div id="partyDebugWrap" style="display:none;margin-top:8px;">
            <div class="meta" style="margin-bottom:4px;">🔍 [PARTY] 色塊放大核對圖（逐格編號 #1..#N）：</div>
            <img id="partyDebugImg" alt="隊伍色塊放大核對圖" style="max-width:720px;width:100%;border-radius:8px;border:1px solid rgba(80,255,160,0.4);" />
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- TAB: GAME VISUAL ATLAS -->
  <div class="tab-pane" id="tab-game-atlas" role="tabpanel" aria-labelledby="tabbtn-game-atlas">
    <div class="panel" style="margin-bottom:14px;border-color:rgba(124,111,247,0.45);background:linear-gradient(135deg,rgba(124,111,247,0.12),rgba(18,22,36,0.92));">
      <div class="row" style="justify-content:space-between;align-items:center;">
        <div>
          <strong style="font-size:15px;">🎮 通用遊戲視覺圖鑑 & 物件認知（Visual Atlas + 知識卡）</strong>
          <div class="meta">以純本機 OpenCV 視覺特徵比對（&lt;5ms、免重訓模型）精準辨識《異環》等遊戲的操作角色／隊伍／Boss／物件，並自動將準確名稱與角色設定注入 VLM 與廣東話反應。</div>
        </div>
        <div class="row">
          <select id="atlasGameSelect" style="min-width:220px;background:#0b0e19;color:#eef2ff;border:1px solid #2b3452;border-radius:8px;padding:6px 10px;font-size:13px;"></select>
          <button type="button" id="atlasNewGameBtn">➕ 新增遊戲</button>
          <button type="button" class="primary" id="atlasSaveProfileBtn">💾 儲存遊戲設定 & ROI</button>
        </div>
      </div>
      <div class="field-row" style="margin-top:10px;grid-template-columns:1.1fr 1.1fr 1fr 0.7fr 0.7fr 0.7fr 0.8fr;">
        <div class="field"><label>遊戲顯示名稱</label><input type="text" id="atlasDispName" placeholder="異環 (Neverness to Everness)" /></div>
        <div class="field"><label>匹配進程（逗號分隔）</label><input type="text" id="atlasProcs" placeholder="nteglobalgame.exe, htgame.exe" /></div>
        <div class="field"><label>匹配標題關鍵字</label><input type="text" id="atlasTitles" placeholder="異環, neverness" /></div>
        <div class="field"><label>本機比對門檻</label><input type="number" id="atlasThreshold" min="0.45" max="0.95" step="0.02" value="0.68" /></div>
        <div class="field"><label>自動入庫門檻(2A)</label><input type="number" id="atlasAutoEnrollTh" min="0.55" max="0.98" step="0.02" value="0.85" /></div>
        <div class="field"><label>每日雲端上限(0=不限)</label><input type="number" id="atlasDailyCap" min="0" max="2000" step="10" value="150" /></div>
        <div class="field">
          <label>開關</label>
          <div style="margin-top:4px;display:flex;flex-direction:column;gap:3px;font-size:12px;">
            <label style="display:flex;align-items:center;gap:5px;"><input type="checkbox" id="atlasEnabledChk" checked /> 啟用圖鑑</label>
            <label style="display:flex;align-items:center;gap:5px;"><input type="checkbox" id="atlasAutoLearnChk" checked /> 🤖 自動學習</label>
          </div>
        </div>
      </div>
      <div class="meta" id="atlasProfileMsg" style="margin-top:4px;color:#7ef5b5;"></div>
    </div>

    <div class="grid-2" style="grid-template-columns:1.25fr 0.95fr;">
      <!-- LEFT: LIVE CALIBRATION CANVAS & ONE-CLICK REGISTER -->
      <div class="panel">
        <div class="row" style="justify-content:space-between;margin-bottom:8px;">
          <strong style="font-size:14px;">📐 步驟 1：擷取遊戲畫面 → 框選 ROI 或擷取角色頭像</strong>
          <div class="row">
            <button type="button" class="primary" id="atlasCaptureDelayBtn">⏱️ 3 秒後擷取（切入遊戲用）</button>
            <button type="button" id="atlasCaptureNowBtn">📸 立即擷取</button>
            <button type="button" id="atlasAutoCalBtn" title="將目前截圖交給雲端 Gemini Vision 自動框選所有 HUD 槽位">🤖 雲端自動框選 HUD</button>
            <button type="button" id="atlasTestMatchBtn">🧪 即時測試辨識</button>
          </div>
        </div>
        <div class="meta" id="atlasCaptureInfo" style="margin-bottom:8px;">提示：點擊「⏱️ 3 秒後擷取」後立即 Alt+Tab 切換至《異環》遊戲畫面，返回後即可直接於截圖上拖曳框選角色頭像與 HUD 區域。</div>

        <div class="slot-btns" id="atlasSlotBtns" style="margin-bottom:8px;"></div>
        <div class="row" style="margin-bottom:8px;justify-content:space-between;">
          <span class="meta" id="atlasActiveSlotHint">選擇一個槽位並於下方截圖拖曳框選</span>
          <button type="button" id="atlasClearSlotBtn" style="font-size:11px;padding:4px 8px;">🧹 清除此 ROI</button>
        </div>

        <div class="canvas-wrap">
          <canvas id="atlasCanvas" width="960" height="540"></canvas>
        </div>

        <div class="panel" style="margin-top:12px;background:#0e1220;border-color:#2c3658;">
          <strong style="font-size:13px;">➕ 步驟 2：從目前截圖裁切並註冊角色／物件到圖鑑</strong>
          <div class="meta" id="atlasCropBoxInfo" style="margin:4px 0 8px;">尚未選取裁切框（請先擷取畫面，點選已標定的 ROI 槽位或直接拖曳框選頭像）。</div>
          <div class="field-row">
            <div class="field"><label>角色／物件名稱（必填，同名會自動加多一張角度圖）</label><input type="text" id="atlasEntName" placeholder="例如：娜娜莉 / 薄荷 / 早霧" /></div>
            <div class="field">
              <label>類別</label>
              <select id="atlasEntCategory">
                <option value="character">character（角色）</option>
                <option value="boss">boss（Boss）</option>
                <option value="enemy">enemy（敵人）</option>
                <option value="npc">npc（NPC）</option>
                <option value="item">item（道具/裝備）</option>
                <option value="vehicle">vehicle（載具）</option>
                <option value="location">location（地點/地標）</option>
                <option value="ui">ui（介面狀態）</option>
              </select>
            </div>
          </div>
          <div class="field-row">
            <div class="field"><label>別名／英文名（選填，OCR 亦會自動匹配）</label><input type="text" id="atlasEntAliases" placeholder="例如：Nanally, 納納莉" /></div>
            <div class="field"><label>關鍵字標籤（選填，逗號分隔）</label><input type="text" id="atlasEntTags" placeholder="例如：異環, 貓耳, 近戰" /></div>
          </div>
          <div class="field">
            <label>角色／物件知識卡（Lore — 桌寵辨識到目標時會參考此描述回應）</label>
            <textarea id="atlasEntLore" rows="2" placeholder="例如：紅髮貓耳少女，個性率直帶點傲嬌，擅長高速近戰輸出，為玩家常用主力。"></textarea>
          </div>
          <div class="row" style="justify-content:space-between;margin-top:6px;">
            <span class="meta" id="atlasSaveEntMsg" style="color:#7ef5b5;"></span>
            <button type="button" class="primary" id="atlasAddEntBtn">📥 裁切並存入圖鑑</button>
          </div>
        </div>
      </div>

      <!-- RIGHT: LIVE MATCH RESULT & REGISTERED ATLAS ENTRIES -->
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div class="panel">
          <div class="row" style="justify-content:space-between;margin-bottom:6px;">
            <strong style="font-size:14px;">🤖 自動學習狀態 & 待確認候選 <span class="meta" id="atlasCandCount">(0)</span></strong>
            <span class="meta" id="atlasAutoMeta">今日雲端：0</span>
          </div>
          <div id="atlasPendingList" style="display:flex;flex-direction:column;gap:8px;margin-bottom:8px;">
            <div class="meta">暫無低信心待確認項目（≥85% 信心度會自動直接入庫）。</div>
          </div>
          <div id="atlasAutoEvents" style="display:flex;flex-direction:column;gap:4px;max-height:140px;overflow-y:auto;"></div>
        </div>

        <div class="panel">
          <div class="row" style="justify-content:space-between;margin-bottom:6px;">
            <strong style="font-size:14px;">🧪 即時辨識測試結果 (&lt;5ms)</strong>
            <span class="meta" id="atlasTestTiming">-</span>
          </div>
          <div id="atlasTestResult" class="meta">擷取遊戲畫面並完成 ROI 標定後，點擊「🧪 即時測試辨識」即可檢視每個槽位的命中角色、相似度分數與注入 VLM 的 Ground Truth。</div>
        </div>

        <div class="panel" style="flex:1;">
          <div class="row" style="justify-content:space-between;margin-bottom:8px;">
            <strong style="font-size:14px;">📚 已登錄角色／物件圖鑑 <span class="meta" id="atlasEntCount">(0)</span></strong>
            <button type="button" id="atlasReloadBtn" style="font-size:11px;padding:4px 8px;">🔄 重新載入</button>
          </div>
          <div id="atlasEntriesList" style="display:flex;flex-direction:column;gap:10px;max-height:680px;overflow-y:auto;">
            <div class="empty">此遊戲尚未登錄角色或物件圖鑑。</div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- TAB 4: MULTI-GAME GOLDEN SAMPLES & TEACHER FLYWHEEL (STAGE B) -->
  <div class="tab-pane" id="tab-wow-samples" role="tabpanel" aria-labelledby="tabbtn-wow-samples">
    <div class="panel" style="margin-bottom:14px;border-color:rgba(46,204,113,0.4);background:linear-gradient(135deg,rgba(46,204,113,0.10),rgba(18,22,36,0.92));">
      <div class="row" style="justify-content:space-between;align-items:center;">
        <div>
          <strong style="font-size:15px;">📚 多遊戲標準範例庫 &amp; 自動訓練飛輪（Dynamic Few-Shot ＋ LoRA JSONL）</strong>
          <div class="meta" id="samplesMetaLine">載入中...</div>
        </div>
        <div class="row">
          <select id="samplesGameFilter" style="min-width:160px;background:#0b0e19;color:#eef2ff;border:1px solid #2b3452;border-radius:8px;padding:6px 10px;font-size:12.5px;">
            <option value="all">全部遊戲</option>
            <option value="nte">異環 (nte)</option>
            <option value="wow-forever">WoW Forever</option>
            <option value="wow-retail">WoW Retail</option>
          </select>
          <button id="reloadSamplesBtn" type="button">🔄 重新載入</button>
          <button id="saveFlywheelCfgBtn" type="button" class="primary">💾 儲存飛輪設定</button>
        </div>
      </div>

      <div style="margin-top:10px;background:#0c101d;border:1px solid #263150;border-radius:8px;padding:8px 10px;">
        <div class="row" style="justify-content:space-between;margin-bottom:5px;">
          <span style="font-size:12.5px;font-weight:600;color:#d6e4ff;" id="loraProgressLabel">Stage C LoRA 訓練就緒進度：0 / 200 筆</span>
          <span class="meta" id="flywheelLiveMeta">今日 Teacher：0/40</span>
        </div>
        <div style="height:8px;background:#1a2136;border-radius:999px;overflow:hidden;">
          <div id="loraProgressBar" style="height:100%;width:0%;background:linear-gradient(90deg,#6c5ce7,#2ecc71);transition:width 0.3s;"></div>
        </div>
        <div class="wow-chips" id="samplesByGameChips" style="margin-top:6px;"></div>
      </div>

      <div class="field-row" style="margin-top:10px;grid-template-columns:1.1fr 0.65fr 0.65fr 0.65fr 0.7fr 0.85fr 0.75fr;">
        <div class="field">
          <label>自動飛輪開關</label>
          <div style="margin-top:4px;display:flex;flex-direction:column;gap:3px;font-size:12px;">
            <label style="display:flex;align-items:center;gap:5px;"><input type="checkbox" id="fwAutoHarvestChk" checked /> 📸 自動採樣 + Teacher 標註</label>
            <label style="display:flex;align-items:center;gap:5px;"><input type="checkbox" id="fwDynFewShotChk" checked /> 🎯 動態 DINOv2 Few-Shot</label>
          </div>
        </div>
        <div class="field"><label>採樣間隔(秒)</label><input type="number" id="fwIntervalSec" min="15" max="600" step="5" value="45" /></div>
        <div class="field"><label>多樣性去重</label><input type="number" id="fwDivTh" min="0.70" max="0.98" step="0.02" value="0.88" /></div>
        <div class="field"><label>自動入庫門檻</label><input type="number" id="fwAutoApproveTh" min="0.65" max="0.99" step="0.02" value="0.90" /></div>
        <div class="field"><label>每日上限(0不限)</label><input type="number" id="fwDailyCap" min="0" max="500" step="5" value="40" /></div>
        <div class="field">
          <label>Teacher 思考深度</label>
          <select id="fwThinkingLevel">
            <option value="LOW">LOW（最快／節省 token）</option>
            <option value="MEDIUM" selected>MEDIUM（預設平衡）</option>
            <option value="HIGH">HIGH（最深／精細）</option>
          </select>
        </div>
        <div class="field"><label>Few-Shot數(0-2)</label><input type="number" id="fwMaxFewShot" min="0" max="2" step="1" value="1" /></div>
      </div>
      <div class="meta" id="flywheelMsg" style="margin-top:4px;color:#7ef5b5;"></div>
      <div id="flywheelEvents" style="margin-top:6px;display:flex;flex-direction:column;gap:3px;max-height:90px;overflow-y:auto;"></div>
    </div>

    <div class="panel" id="thinkingComparePanel" style="display:none;margin-bottom:14px;border-color:rgba(124,111,247,0.55);background:rgba(124,111,247,0.08);">
      <div class="row" style="justify-content:space-between;margin-bottom:8px;">
        <div>
          <strong style="font-size:14px;">🔬 Teacher 思考深度對比（LOW vs MEDIUM vs HIGH）</strong>
          <span class="meta" id="thinkingCompareMeta" style="margin-left:8px;"></span>
        </div>
        <button type="button" data-action="hide-element" data-target-id="thinkingComparePanel">✕ 收起</button>
      </div>
      <div id="thinkingCompareGrid" style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;"></div>
    </div>

    <div class="panel" style="margin-bottom:14px;border-color:rgba(245,196,81,0.35);">
      <div class="row" style="justify-content:space-between;margin-bottom:8px;">
        <strong style="font-size:14px;">🟡 待審核 Teacher 草稿 <span class="meta" id="draftsCountBadge">(0)</span></strong>
        <span class="meta">信心 ≥ 90% 已自動入庫；50%–89% 會暫存於此處等待人工確認</span>
      </div>
      <div class="sample-grid" id="draftsGrid"><div class="empty">暫無待審核草稿。正常遊玩《異環》或 WoW 即可自動採樣並送交雲端 Teacher 標註。</div></div>
    </div>

    <div class="panel">
      <div class="row" style="justify-content:space-between;margin-bottom:8px;">
        <strong style="font-size:14px;">✅ 已驗證標準範例（自動驅動 Few-Shot ＆ 同步寫入 LoRA JSONL）</strong>
      </div>
      <div class="sample-grid" id="sampleGrid"><div class="empty">暫無標準範例。開啟自動飛輪正常遊玩，或於「即時觀察日誌」點擊「🤖 Teacher 標註」即可累積。</div></div>
    </div>
  </div>

  <!-- TAB 5: MANUAL PAGE -->
  <div class="tab-pane" id="tab-manual" role="tabpanel" aria-labelledby="tabbtn-manual">
    <div class="manual-wrap">
      <div class="panel manual-top">
        <div>
          <strong style="font-size:16px;">📖 Local GPU Vision Workbench 使用手冊</strong>
          <div class="meta" style="margin-top:3px;">系統流程、冷卻參數、設定優先序、狀態標籤與常見問題排錯</div>
        </div>
        <input type="text" id="manualSearchInput" aria-label="搜尋使用手冊關鍵字" placeholder="🔎 搜尋關鍵字（例如：video、ai_quiet、Atlas、優先序）" style="min-width:290px;max-width:100%;" />
      </div>

      <div class="manual-nav">
        <a href="#manual-arch">1. 系統流程</a>
        <a href="#manual-tabs">2. 分頁功能</a>
        <a href="#manual-cooldowns">3. 冷卻與防重</a>
        <a href="#manual-files">4. 設定檔優先序</a>
        <a href="#manual-badges">5. 徽章與標籤</a>
        <a href="#manual-faq">6. 常見問題</a>
        <a href="#manual-reload">7. 生效與重啟</a>
      </div>

      <section class="manual-sec" id="manual-arch">
        <h3><span>1. 系統總覽與資料流</span><button type="button" data-action="switch-tab" data-tab-target="logs">查看觀察日誌 →</button></h3>
        <p>主動畫面陪伴採用「本機視覺感測＋雲端／本機反應判斷」雙層架構，所有原始截圖僅保留於本機記憶體，不會上傳雲端：</p>
        <div class="manual-flow">
          <span class="m-node">1. DXGI 隨選擷取</span><span class="m-arrow">→</span>
          <span class="m-node">2. 防抖／冷卻／去重</span><span class="m-arrow">→</span>
          <span class="m-node">3. WoW Bridge / Atlas / OCR</span><span class="m-arrow">→</span>
          <span class="m-node">4. 本機 VLM 摘要 (Qwen)</span><span class="m-arrow">→</span>
          <span class="m-node">5. 新鮮度檢查</span><span class="m-arrow">→</span>
          <span class="m-node">6. Gemini 決定是否回應</span><span class="m-arrow">→</span>
          <span class="m-node">7. Bubble 顯示並回報</span>
        </div>
        <ul>
          <li><code>stream_watcher.py</code> 負責前景視窗追蹤、冷卻與場景去重，並於 <code>REACT</code> 發生時推送事件予桌面端。</li>
          <li>桌面端收到事件後呼叫雲端 <code>/v1/pet/screen-react</code>（或本機模型），最後透過 <code>POST /v1/vision/logs/outcome</code> 將實際結果（<code>shown</code> / <code>ai_quiet</code> / <code>skipped</code> / <code>error</code>）寫回日誌並視情況縮短冷卻。</li>
        </ul>
      </section>

      <section class="manual-sec" id="manual-tabs">
        <h3><span>2. 分頁功能導覽</span></h3>
        <div class="manual-grid">
          <div class="manual-mini">
            <strong>📋 觀察日誌</strong>
            <p>檢視最近 40 筆主動／手動分析紀錄及 60 筆 Stage 1 快篩紀錄；上方快捷列可即時檢視冷卻與暫停／試跑；每筆可送交 Teacher 標註或修正為 WoW 範例。</p>
            <button type="button" data-action="switch-tab" data-tab-target="logs">前往</button>
          </div>
          <div class="manual-mini">
            <strong>⚙️ 監測與冷卻</strong>
            <p>集中管理分析模式、解析度、快捷預設、遊戲全局冷卻、影片／非遊戲防洗版冷卻、OCR 快速通道與 WoW 死亡／OT 警報門檻；修改後即時寫入並熱生效。</p>
            <button type="button" data-action="switch-tab" data-tab-target="stream">前往</button>
          </div>
          <div class="manual-mini">
            <strong>🎮 遊戲圖鑑 (Atlas)</strong>
            <p>以本機 DINOv2 / OpenCV 特徵辨識《異環》等遊戲角色、隊伍與物件，支援 ROI 標定、參考圖管理、知識卡編輯及背景自動學習審核。</p>
            <button type="button" data-action="switch-tab" data-tab-target="game-atlas">前往</button>
          </div>
          <div class="manual-mini">
            <strong>🔌 WoW Bridge & ROI</strong>
            <p>驗證 <code>GeminiPetBridge</code> 左上角像素遙測，管理玩家角色名單（區分自己 vs 隊友／Boss），以及標定 Details / 警報區域 4K 合成框線。</p>
            <button type="button" data-action="switch-tab" data-tab-target="wow-cal">前往</button>
          </div>
          <div class="manual-mini">
            <strong>📚 範例庫與飛輪</strong>
            <p>管理多遊戲標準範例、待審核 Teacher 草稿、動態 Few-Shot 注入與 LoRA JSONL 訓練資料進度，並支援 LOW / MEDIUM / HIGH 思考深度對比。</p>
            <button type="button" data-action="switch-tab" data-tab-target="wow-samples">前往</button>
          </div>
        </div>
      </section>

      <section class="manual-sec" id="manual-cooldowns">
        <h3><span>3. 冷卻與防重機制詳解</span><button type="button" data-action="switch-tab" data-tab-target="stream">調整冷卻 →</button></h3>
        <table class="manual-tbl">
          <thead>
            <tr><th>參數鍵名</th><th>預設／範圍</th><th>設為 0 的含義</th><th>實際行為說明</th></tr>
          </thead>
          <tbody>
            <tr><td><code>react_cooldown_sec</code></td><td>120（15–600）</td><td>不適用</td><td><strong>全局／遊戲</strong>命中並顯示 Bubble 後的冷卻秒數。若桌面端有傳入覆寫值，將以桌面端設定優先。</td></tr>
            <tr><td><code>ai_quiet_cooldown_sec</code></td><td>60（0–600）</td><td>無冷卻（立即重試）</td><td>本機回報 <code>REACT</code>，但雲端／本機反應模型判定 <code>ai_quiet</code>（未顯示 Bubble）時，將該次冷卻縮短至此秒數，避免未回應卻鎖死 10 分鐘。</td></tr>
            <tr><td><code>video_cooldown_sec</code></td><td>300（0 / 30–3600）</td><td>跟隨 <code>react_cooldown_sec</code></td><td>Chrome / Edge 等 <strong>YouTube / Bilibili / Twitch 影片場景</strong>的獨立冷卻。與遊戲冷卻分開計算。</td></tr>
            <tr><td><code>video_dwell_sec</code></td><td>20（5–120）</td><td>不適用</td><td>切換至新影片或 Shorts 後，須停留超過此秒數才會評估，減少快速滑動誤觸發。</td></tr>
            <tr><td><code>non_game_cooldown_sec</code></td><td>0（0 / 30–3600）</td><td>跟隨內建預設</td><td>覆寫其他非遊戲場景冷卻（<code>shopping_compare</code> 180s、<code>reading_docs</code> 240s、<code>general_other</code> 240s、<code>chat_social</code> 420s）。</td></tr>
            <tr><td><code>non_game_quiet_ttl_sec</code></td><td>120（0 / 15–1800）</td><td>停用</td><td>非遊戲畫面經本機 VLM 判定 <code>quiet</code> 後，暫時抑制同一標題畫面的重複掃描，避免每 3–4 秒重複推論。</td></tr>
            <tr><td><code>min_cross_scene_gap_sec</code></td><td>25（5–180）</td><td>不適用</td><td>任意兩次主動反應之間的最短跨場景間隔（例如剛在遊戲觸發，切至 Chrome 至少需等待此秒數）。</td></tr>
            <tr><td><code>max_stale_sec</code></td><td>12（4–30）</td><td>不適用</td><td>從擷取至推送的最長容許耗時；高解析度（1080p/2K）建議設為 <code>8–12</code> 秒，避免推論耗時導致事件被丟棄。</td></tr>
            <tr><td><code>wow_death_cooldown_sec</code></td><td>300（0–3600）</td><td>關閉死亡提醒</td><td>WoW <code>player_death</code> 即時警報冷卻；另搭配 <code>_death_episode_active</code> 鎖定同一次死亡，跨 Alt-Tab 或墓地轉區必須偵測到復活（<code>is_dead=false</code>）才會解除。</td></tr>
            <tr><td><code>wow_ot_cooldown_sec</code></td><td>600（0–3600）</td><td>關閉 OT 警報</td><td>WoW <code>ot_aggro</code> / <code>tank_lost_aggro</code> 防洗版冷卻，需同時滿足 <code>wow_ot_min_group</code> 人數門檻與有效目標條件。</td></tr>
          </tbody>
        </table>
      </section>

      <section class="manual-sec" id="manual-files">
        <h3><span>4. 設定檔位置與優先序</span></h3>
        <p>目前系統同時存在多個設定檔，且桌面端與除錯頁之間為<strong>單向同步</strong>（除錯頁不會回寫桌面端）：</p>
        <table class="manual-tbl">
          <thead>
            <tr><th>檔案路徑</th><th>負責模組</th><th>關鍵欄位與優先序</th></tr>
          </thead>
          <tbody>
            <tr><td><code>GeminiPetWorkspace\\stream_watcher_config.json</code></td><td>本頁「監測與冷卻」</td><td>解析度（<code>proactive_max_width/height</code>）、所有冷卻、<code>video_*</code>、<code>non_game_*</code>、<code>wow_*</code>、<code>max_stale_sec</code>。<strong>解析度以此檔優先</strong>。</td></tr>
            <tr><td><code>%APPDATA%\\gemini-pet-desktop\\pet-desktop-config.json</code></td><td>桌面寵設定視窗</td><td><code>visionConfig</code>（<code>proactiveCooldownSec</code>、<code>proactiveSensitivity</code>、<code>resolution</code>、<code>reactionModel</code>）。<strong>冷卻與敏感度目前以此檔的 runtime override 優先</strong>。</td></tr>
            <tr><td><code>GeminiPetWorkspace\\vision_settings.yaml</code></td><td>Sidecar 核心預設</td><td>本機 VLM 模型名稱（如 <code>qwen3.5-pet:v2</code>）、擷取後端、預設壓縮品質與服務埠號。</td></tr>
            <tr><td><code>GeminiPetWorkspace\\vision-app-hints.json</code></td><td>應用程式提示規則</td><td>依程序名稱／路徑／標題注入專屬辨識重點（如《異環》、WoW Forever/Retail、YouTube）。</td></tr>
            <tr><td><code>GeminiPetWorkspace\\pet-style-prompt.json</code></td><td>廣東話口吻風格</td><td>定義回應語言規範、遊戲術語與補充提示詞。</td></tr>
          </tbody>
        </table>
      </section>

      <section class="manual-sec" id="manual-badges">
        <h3><span>5. 觀察日誌狀態徽章與 Bubble 標籤</span></h3>
        <table class="manual-tbl">
          <thead>
            <tr><th>徽章</th><th>意義</th></tr>
          </thead>
          <tbody>
            <tr><td><span class="badge b-react">PROACTIVE · REACT</span></td><td>本機 VLM（或 Bridge 即時觸發）判定值得回應且通過新鮮度檢查，已推送至桌面端佇列。<strong>不等同於已顯示 Bubble</strong>。</td></tr>
            <tr><td><span class="badge b-quiet">PROACTIVE · QUIET</span></td><td>本機 VLM 判定無須回應，或推論逾時遭丟棄；非遊戲畫面將套用 <code>non_game_quiet_ttl_sec</code>。</td></tr>
            <tr><td><span class="badge b-bubble-shown">💬 已顯示 BUBBLE</span></td><td>桌面端確實顯示了氣泡，徽章提示會附上反應模型與延遲毫秒，卡片下方綠框顯示實際文字。</td></tr>
            <tr><td><span class="badge b-bubble-quiet">🤫 未顯示 BUBBLE (AI 靜音)</span></td><td>反應模型回傳 <code>should_react=false</code>，同時將本次冷卻縮短為 <code>ai_quiet_cooldown_sec</code>。</td></tr>
            <tr><td><span class="badge b-bubble-skipped">⏭️ 未顯示 BUBBLE：原因</span></td><td>桌面端略過顯示，常見原因：<code>panel_open</code>、<code>busy</code>、<code>stale_client</code>、<code>duplicate</code>。</td></tr>
            <tr><td><span class="badge b-bubble-error">⚠️ BUBBLE 失敗</span></td><td>呼叫 BFF 或本機模型時發生錯誤（如 <code>no_token</code> 或網路逾時）。</td></tr>
            <tr><td><span class="badge b-bubble-pending">⏳ BUBBLE 待回報</span></td><td>已寫入推送佇列，但尚未收到桌面端回報（可能仍在處理中，或在佇列等待期間逾時遭丟棄）。</td></tr>
          </tbody>
        </table>
      </section>

      <section class="manual-sec" id="manual-faq">
        <h3><span>6. 常見問題排錯（FAQ）</span></h3>
        <ul>
          <li><strong>為什麼玩遊戲很久都沒有 Bubble？</strong> 先於「觀察日誌」篩選 <code>REACT</code>：若顯示大量 <code>AI 靜音</code>，請調低 <code>ai_quiet_cooldown_sec</code>（如 45–60s）或調整桌面寵敏感度；若停在 <code>待回報</code>，請檢查 <code>max_stale_sec</code> 是否小於實際推論耗時（1080p 約 3–4s，建議設 8–12s）。</li>
          <li><strong>為什麼 Chrome / YouTube 頻繁跳出反應？</strong> 影片場景使用獨立的 <code>video_cooldown_sec</code> 與 <code>video_dwell_sec</code>。將 <code>video_cooldown_sec</code> 設為 <code>0</code>（跟隨全局）或 <code>300–600</code> 秒，並確保 <code>non_game_quiet_ttl_sec</code> ≥ 120 秒即可大幅減少重複掃描。</li>
          <li><strong>為什麼 WoW 死亡跑屍一直重複播報？</strong> 確認 <code>wow_death_cooldown_sec</code> 大於 0（建議 300s），並已重啟 Sidecar 載入 <code>_death_episode_active</code> 跨視窗鎖定邏輯。</li>
          <li><strong>在「監測與冷卻」改了冷卻秒數，為何剩餘時間好像沒變？</strong> 檢查該欄位上方是否出現黃色覆寫提示——若桌面寵設定視窗有設定 <code>proactiveCooldownSec</code>，會優先覆蓋此處；請兩邊同步修改。</li>
          <li><strong>遊戲時開啟主動陪伴出現掉幀怎麼辦？</strong> 將解析度降至 <code>540p</code> 或 <code>720p</code>、確認分析模式為 <code>single_pass</code>，並適當提高 <code>interval_sec</code>（5–8s）與 <code>react_cooldown_sec</code>（300–600s）。</li>
        </ul>
      </section>

      <section class="manual-sec" id="manual-reload">
        <h3><span>7. 生效與重啟指南</span></h3>
        <ul>
          <li><strong>修改冷卻／解析度／WoW ROI／Atlas／飛輪參數</strong>：點擊對應分頁的「儲存」按鈕即可<strong>即時熱生效</strong>，無須重啟。</li>
          <li><strong>更新 Sidecar Python 程式碼或新版 <code>/debug</code> 頁面</strong>：重新啟動本機 Sidecar 行程（或重開桌面寵）。</li>
          <li><strong>更新桌面端 Electron 主行程（<code>main.js</code> / <code>preload.js</code> / <code>screen-vision-service.js</code>）</strong>：重新啟動開發版，或重新打包 <code>.exe</code>。</li>
          <li><strong>更新雲端 BFF（反應 Prompt / <code>desktop-adapter.js</code>）</strong>：須部署 <code>gemini-pet-bff</code> 至 Cloudflare Workers 後才會於線上版桌面寵生效。</li>
        </ul>
      </section>
    </div>
  </div>

  <!-- TOAST STACK -->
  <div id="toastStack" class="toast-stack" aria-label="系統通知"></div>

  <!-- TEACHER HINT MODAL -->
  <div class="modal-bg" id="teacherHintModal" role="dialog" aria-modal="true" aria-labelledby="teacherHintModalTitle">
    <div class="modal modal-sm">
      <div class="row" style="justify-content:space-between;margin-bottom:10px;">
        <strong id="teacherHintModalTitle" style="font-size:15px;">🤖 Teacher 人工補充提示</strong>
        <button id="closeTeacherHintBtn" type="button" aria-label="關閉視窗">✕ 關閉</button>
      </div>
      <form id="teacherHintForm">
        <p id="teacherHintModalDesc" class="meta" style="margin:0 0 8px;line-height:1.5;color:#cbd6ee;"></p>
        <div class="field">
          <label for="teacherHintInput">人工補充提示（選填）</label>
          <textarea id="teacherHintInput" rows="3" placeholder="例如：目前操作角色為殘虹，正於幻境戰鬥中"></textarea>
        </div>
        <div class="row" style="justify-content:flex-end;margin-top:10px;">
          <button id="cancelTeacherHintBtn" type="button">取消</button>
          <button class="primary" type="submit">送交 Teacher</button>
        </div>
      </form>
    </div>
  </div>

  <!-- NEW GAME MODAL -->
  <div class="modal-bg" id="newGameModal" role="dialog" aria-modal="true" aria-labelledby="newGameModalTitle">
    <div class="modal modal-sm">
      <div class="row" style="justify-content:space-between;margin-bottom:10px;">
        <strong id="newGameModalTitle" style="font-size:15px;">➕ 新增遊戲設定檔</strong>
        <button id="closeNewGameBtn" type="button" aria-label="關閉視窗">✕ 關閉</button>
      </div>
      <form id="newGameForm" novalidate>
        <div class="field">
          <label for="ngNameInput">遊戲名稱 *</label>
          <input type="text" id="ngNameInput" placeholder="例如：鳴潮 / 絕區零 / 原神" required />
        </div>
        <div class="field">
          <label for="ngIdInput">簡短英文代碼 *</label>
          <input type="text" id="ngIdInput" placeholder="例如：wuwa / zzz / genshin" required />
        </div>
        <div class="field">
          <label for="ngProcInput">遊戲執行檔名稱（選填，多筆可用逗號分隔）</label>
          <input type="text" id="ngProcInput" placeholder="例如：Client-Win64-Shipping.exe" />
        </div>
        <div id="ngErrorMsg" class="modal-err" role="alert" aria-live="assertive"></div>
        <div class="row" style="justify-content:flex-end;margin-top:10px;">
          <button id="cancelNewGameBtn" type="button">取消</button>
          <button class="primary" type="submit">建立遊戲設定檔</button>
        </div>
      </form>
    </div>
  </div>

  <!-- CORRECTION MODAL -->
  <div class="modal-bg" id="correctModal" role="dialog" aria-modal="true" aria-labelledby="correctModalTitle">
    <div class="modal">
      <div class="row" style="justify-content:space-between;margin-bottom:10px;">
        <strong id="correctModalTitle" style="font-size:15px;">✏️ 修正 WoW 畫面判讀 → 存為標準範例</strong>
        <button id="closeModalBtn" type="button">✕ 關閉</button>
      </div>
      <div class="modal-grid">
        <div>
          <img id="modalFrameImg" alt="待修正的 WoW 畫面截圖" />
          <div class="meta" id="modalFrameMeta" style="margin-top:6px;"></div>
        </div>
        <div>
          <div class="field-row">
            <div class="field">
              <label>魔獸版本</label>
              <select id="mWowVer">
                <option value="forever">WoW Forever</option>
                <option value="retail">WoW Retail</option>
              </select>
            </div>
            <div class="field">
              <label>場景模式 (scene_mode)</label>
              <select id="mSceneMode">
                <option value="combat">combat (戰鬥中)</option>
                <option value="dungeon_raid">dungeon_raid (副本/團本)</option>
                <option value="city_idle">city_idle (主城掛機)</option>
                <option value="open_world_travel">open_world_travel (野外/趕路)</option>
                <option value="auction_house">auction_house (拍賣場)</option>
                <option value="dead_ghost">dead_ghost (陣亡/靈魂)</option>
                <option value="loot_roll">loot_roll (拾取/需求貪婪)</option>
                <option value="menu_bag">menu_bag (介面/背包)</option>
                <option value="loading_or_charselect">loading_or_charselect (載入/選角)</option>
                <option value="other">other (其他)</option>
              </select>
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>區域名稱 (zone_name)</label>
              <input type="text" id="mZoneName" placeholder="如 奧格瑪 / 黑翼之巢（無法辨識請留空）" />
            </div>
            <div class="field">
              <label>隊伍模式 (group_mode)</label>
              <select id="mGroupMode">
                <option value="solo">solo (單人)</option>
                <option value="party_5">party_5 (5人隊伍)</option>
                <option value="raid">raid (團隊)</option>
                <option value="unknown">unknown</option>
              </select>
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>操作角色名 (player_self.name)</label>
              <input type="text" id="mPlayerName" placeholder="僅填寫玩家角色名稱（無法辨識請留空）" />
            </div>
            <div class="field">
              <label>角色狀態 (player_self.status)</label>
              <select id="mPlayerStatus">
                <option value="normal">normal</option>
                <option value="low_hp">low_hp (殘血)</option>
                <option value="casting">casting (施法中)</option>
                <option value="dead_ghost">dead_ghost (靈魂)</option>
                <option value="drinking_eating">drinking_eating (飲水)</option>
                <option value="mounted">mounted (騎乘)</option>
                <option value="afk_idle">afk_idle (掛機)</option>
                <option value="unknown">unknown</option>
              </select>
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>操作角色血量 % (-1=未知)</label>
              <input type="number" id="mPlayerHp" min="-1" max="100" value="-1" />
            </div>
            <div class="field">
              <label>操作角色資源/魔力 % (-1=未知)</label>
              <input type="number" id="mPlayerRes" min="-1" max="100" value="-1" />
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>目標名稱 (target_entity.name)</label>
              <input type="text" id="mTargetName" placeholder="敵人/Boss/NPC 名（無目標留空）" />
            </div>
            <div class="field">
              <label>目標類型 (target_entity.kind)</label>
              <select id="mTargetKind">
                <option value="none">none (無目標)</option>
                <option value="boss">boss</option>
                <option value="elite">elite (精英)</option>
                <option value="rare">rare (稀有)</option>
                <option value="mob">mob (小怪)</option>
                <option value="friendly_npc">friendly_npc (友善NPC)</option>
                <option value="player">player (其他玩家)</option>
              </select>
            </div>
          </div>
          <div class="field-row">
            <div class="field">
              <label>目標血量 % (-1=未知)</label>
              <input type="number" id="mTargetHp" min="-1" max="100" value="-1" />
            </div>
            <div class="field">
              <label>心情建議 (mood_hint)</label>
              <select id="mMoodHint">
                <option value="idle">idle</option>
                <option value="happy">happy</option>
                <option value="caring">caring</option>
                <option value="thinking">thinking</option>
                <option value="excited">excited</option>
                <option value="surprised">surprised</option>
                <option value="teasing">teasing</option>
              </select>
            </div>
          </div>
          <div class="field">
            <label>重點事件 (highlight_event)</label>
            <input type="text" id="mHighlight" placeholder="如：DPS 第 1、掉落紫裝、殘血危險" />
          </div>
          <div class="field">
            <label>標準繁中摘要 (summary)</label>
            <textarea id="mSummary" rows="3" placeholder="準確簡潔的繁體中文摘要（僅記錄畫面可見事實）"></textarea>
          </div>
          <div class="field">
            <label><input type="checkbox" id="mPinned" checked /> 📌 釘選為優先 Few-Shot 範例（推論時自動注入供模型參考）</label>
          </div>
          <div class="row" style="justify-content:flex-end;margin-top:8px;">
            <span class="meta" id="modalSaveMsg" style="margin-right:auto;color:#7ef5b5;"></span>
            <button class="primary" id="saveSampleBtn" type="button">💾 存為 WoW 標準範例</button>
          </div>
        </div>
      </div>
    </div>
  </div>

  <script>
    const SLOT_META = {
      DPS:   { zh: '輸出/治療統計 (Details)', color: '#ffaf46' },
      ALERT: { zh: '拾取/警報/DBM提醒', color: '#f5eb46' }
    };

    const statusLine = document.getElementById('statusLine');
    const logList = document.getElementById('logList');
    const autoChk = document.getElementById('autoChk');
    const previewChk = document.getElementById('previewChk');
    const previewBox = document.getElementById('previewBox');
    const previewImg = document.getElementById('previewImg');

    let latestLogs = [];
    let activeLogFilter = 'all';
    let activeStatusFilters = new Set();
    let wowProfile = { enabled: true, use_hud_strip: true, use_few_shot: true, max_few_shot: 2, characters: [], rois: { forever: {}, retail: {} } };
    let streamState = null;
    let selectedStage1Mode = 'strip_3frame';
    let activeSlot = 'DPS';
    let calFrameId = '';
    let calImageObj = null;
    let isDragging = false;
    let dragStart = null;
    let dragCurrent = null;
    let modalFrameId = '';
    let atlasEntriesById = new Map();
    let atlasCacheVer = 1;
    let latestPreviewVer = 1;
    let lastPreviewLogKey = '';
    let lastScoutImgKey = '';
    const openModalStack = [];
    let teacherHintResolve = null;

    function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }

    function showToast(message, level = 'info') {
      const stack = document.getElementById('toastStack');
      if (!stack) return;
      const el = document.createElement('div');
      el.className = 'toast-item ' + (level === 'error' ? 'error' : (level === 'ok' ? 'ok' : 'info'));
      el.setAttribute('role', level === 'error' ? 'alert' : 'status');
      el.setAttribute('aria-live', level === 'error' ? 'assertive' : 'polite');
      const txt = document.createElement('span');
      txt.textContent = String(message || '');
      const closeBtn = document.createElement('button');
      closeBtn.type = 'button';
      closeBtn.className = 'toast-close';
      closeBtn.setAttribute('aria-label', '關閉通知');
      closeBtn.textContent = '×';
      let timer = null;
      const remove = () => {
        if (timer) { clearTimeout(timer); timer = null; }
        el.remove();
      };
      closeBtn.addEventListener('click', remove);
      el.appendChild(txt);
      el.appendChild(closeBtn);
      stack.appendChild(el);
      timer = setTimeout(remove, level === 'error' ? 6000 : 4000);
    }

    function openModal(modalEl, focusEl) {
      if (!modalEl) return;
      const prev = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      modalEl.classList.add('open');
      openModalStack.push({ modalEl, prev });
      if (focusEl && typeof focusEl.focus === 'function') {
        setTimeout(() => focusEl.focus(), 0);
      }
    }

    function closeModal(modalEl) {
      if (!modalEl) return;
      modalEl.classList.remove('open');
      for (let i = openModalStack.length - 1; i >= 0; i--) {
        if (openModalStack[i].modalEl === modalEl) {
          const entry = openModalStack.splice(i, 1)[0];
          if (entry.prev && document.body.contains(entry.prev)) {
            entry.prev.focus();
          }
          break;
        }
      }
    }

    function cancelTeacherHintModal() {
      const resolver = teacherHintResolve;
      teacherHintResolve = null;
      closeModal(document.getElementById('teacherHintModal'));
      if (resolver) resolver(null);
    }

    function openTeacherHintModal({ title, desc, placeholder }) {
      const modal = document.getElementById('teacherHintModal');
      const titleEl = document.getElementById('teacherHintModalTitle');
      const descEl = document.getElementById('teacherHintModalDesc');
      const inputEl = document.getElementById('teacherHintInput');
      if (teacherHintResolve) cancelTeacherHintModal();
      titleEl.textContent = title || '🤖 Teacher 人工補充提示';
      descEl.textContent = desc || '';
      inputEl.value = '';
      inputEl.placeholder = placeholder || '例如：目前操作角色為殘虹，正於幻境戰鬥中';
      openModal(modal, inputEl);
      return new Promise(resolve => {
        teacherHintResolve = resolve;
      });
    }

    function getActiveTab() {
      const pane = document.querySelector('.tab-pane.active');
      return pane ? pane.id.replace(/^tab-/, '') : 'logs';
    }

    function switchDebugTab(tabName, scrollId) {
      document.querySelectorAll('.tab-btn').forEach(b => {
        const isActive = b.dataset.tab === tabName;
        b.classList.toggle('active', isActive);
        b.setAttribute('aria-selected', isActive ? 'true' : 'false');
        b.setAttribute('tabindex', isActive ? '0' : '-1');
      });
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.toggle('active', p.id === 'tab-' + tabName));
      if (tabName === 'logs') loadLogs();
      if (tabName === 'stream') loadStreamStatus(true);
      if (tabName === 'game-atlas') loadAtlasProfiles();
      if (tabName === 'wow-cal') {
        loadWowProfile();
        const bChk = document.getElementById('bridgeAutoChk');
        if (bChk && bChk.checked) fetchBridgeTelemetry(false);
      }
      if (tabName === 'wow-samples') loadSamples();
      if (scrollId) {
        setTimeout(() => {
          const el = document.getElementById(scrollId);
          if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 40);
      }
    }
    window.switchDebugTab = switchDebugTab;

    window.filterManualSections = () => {
      const q = (document.getElementById('manualSearchInput')?.value || '').trim().toLowerCase();
      document.querySelectorAll('#tab-manual .manual-sec').forEach(sec => {
        const hit = !q || sec.textContent.toLowerCase().includes(q);
        sec.style.display = hit ? '' : 'none';
      });
    };

    const STREAM_PRESETS = {
      game_quiet: {
        pipeline_mode: 'single_pass', proactive_max_width: 960, proactive_max_height: 540,
        react_cooldown_sec: 600, ai_quiet_cooldown_sec: 60, interval_sec: 5.0, settle_sec: 1.8, max_stale_sec: 8.0,
        video_cooldown_sec: 300, video_dwell_sec: 25, non_game_cooldown_sec: 0, non_game_quiet_ttl_sec: 120,
        min_cross_scene_gap_sec: 25, wow_death_cooldown_sec: 300, wow_ot_cooldown_sec: 600,
      },
      balanced: {
        pipeline_mode: 'single_pass', proactive_max_width: 1600, proactive_max_height: 900,
        react_cooldown_sec: 180, ai_quiet_cooldown_sec: 60, interval_sec: 5.0, settle_sec: 1.8, max_stale_sec: 10.0,
        video_cooldown_sec: 240, video_dwell_sec: 20, non_game_cooldown_sec: 0, non_game_quiet_ttl_sec: 120,
        min_cross_scene_gap_sec: 25, wow_death_cooldown_sec: 300, wow_ot_cooldown_sec: 600,
      },
      active: {
        pipeline_mode: 'single_pass', proactive_max_width: 1600, proactive_max_height: 900,
        react_cooldown_sec: 90, ai_quiet_cooldown_sec: 30, interval_sec: 4.0, settle_sec: 1.4, max_stale_sec: 10.0,
        video_cooldown_sec: 120, video_dwell_sec: 12, non_game_cooldown_sec: 90, non_game_quiet_ttl_sec: 60,
        min_cross_scene_gap_sec: 15, wow_death_cooldown_sec: 180, wow_ot_cooldown_sec: 300,
      },
      focus: {
        pipeline_mode: 'single_pass', proactive_max_width: 1600, proactive_max_height: 900,
        react_cooldown_sec: 600, ai_quiet_cooldown_sec: 180, interval_sec: 6.0, settle_sec: 2.0, max_stale_sec: 10.0,
        video_cooldown_sec: 600, video_dwell_sec: 35, non_game_cooldown_sec: 480, non_game_quiet_ttl_sec: 300,
        min_cross_scene_gap_sec: 45, wow_death_cooldown_sec: 300, wow_ot_cooldown_sec: 900,
      },
    };

    window.applyStreamPreset = async (name) => {
      const p = STREAM_PRESETS[name];
      if (!p) return;
      const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = String(v); };
      setVal('stPipelineModeSel', p.pipeline_mode);
      setVal('stProactiveResSel', `${p.proactive_max_width}x${p.proactive_max_height}`);
      setVal('stCooldownInput', p.react_cooldown_sec);
      setVal('stAiQuietCooldownInput', p.ai_quiet_cooldown_sec);
      setVal('stIntervalInput', p.interval_sec);
      setVal('stSettleInput', p.settle_sec);
      setVal('stMaxStaleInput', p.max_stale_sec);
      setVal('stVideoCooldownInput', p.video_cooldown_sec);
      setVal('stVideoDwellInput', p.video_dwell_sec);
      setVal('stNonGameCooldownInput', p.non_game_cooldown_sec);
      setVal('stNonGameQuietTtlInput', p.non_game_quiet_ttl_sec);
      setVal('stCrossSceneGapInput', p.min_cross_scene_gap_sec);
      setVal('stWowDeathCooldownInput', p.wow_death_cooldown_sec);
      setVal('stWowOtCooldownInput', p.wow_ot_cooldown_sec);
      syncLegacyTwoStageDim();
      await saveStreamConfig(p);
    };

    function syncLegacyTwoStageDim() {
      const blk = document.getElementById('legacyTwoStageBlock');
      const mode = document.getElementById('stPipelineModeSel')?.value || 'single_pass';
      if (blk) blk.classList.toggle('legacy-dim', mode === 'single_pass');
    }

    function renderHeaderPills(st) {
      const el = document.getElementById('hdrPills');
      if (!el || !st) return;
      el.innerHTML = [
        `<span class="hpill ok">模型: ${esc(st.model || '-')}</span>`,
        `<span class="hpill ${st.online ? 'ok' : 'err'}">Ollama: ${st.online ? '線上' : '離線'}</span>`,
        `<span class="hpill ${st.streamActive ? 'ok' : 'warn'}">主動監測: ${st.streamActive ? '運行中 (' + esc(st.streamPipelineMode || st.streamMode || '') + ')' : '待命'}</span>`,
        `<span class="hpill">圖鑑: ${esc(st.atlasEntitiesCount ?? 0)}</span>`,
        `<span class="hpill">範例: ${esc(st.multiSamplesCount ?? 0)} (草稿 ${esc(st.multiDraftsCount ?? 0)})</span>`,
      ].join('');
    }

    function renderLogsQuickBar(st) {
      const chipsEl = document.getElementById('logsQuickChips');
      const btnEl = document.getElementById('logsQuickToggleBtn');
      if (!chipsEl || !st) return;
      const cfg = st.config || {};
      const scCd = st.scene_cooldowns_remaining || {};
      const videoCdTxt = (parseInt(cfg.video_cooldown_sec || 0, 10) > 0) ? `${cfg.video_cooldown_sec}s` : `全局 ${cfg.react_cooldown_sec ?? 120}s`;
      const parts = [
        `<span class="hpill ${st.active && !st.paused ? 'ok' : 'warn'}">${st.active ? (st.paused ? '⏸️ 已暫停' : '🟢 監測中') : '⚪ 待命'}</span>`,
        `<span class="hpill">遊戲冷卻: ${esc(st.cooldown_remaining_sec || 0)}s / ${esc(cfg.react_cooldown_sec ?? 120)}s</span>`,
        `<span class="hpill">影片冷卻: ${esc(scCd.video || 0)}s / ${esc(videoCdTxt)}</span>`,
        `<span class="hpill">AI 靜音: ${esc(cfg.ai_quiet_cooldown_sec ?? 60)}s</span>`,
        `<span class="hpill">quiet 防重: ${esc(cfg.non_game_quiet_ttl_sec ?? 120)}s</span>`,
      ];
      if (st.stats && st.stats.last_skip_reason) {
        parts.push(`<span class="hpill">近期跳過: ${esc(st.stats.last_skip_reason)}</span>`);
      }
      chipsEl.innerHTML = parts.join('');
      if (btnEl) btnEl.textContent = st.runtime_active ? '⏸️ 暫停監測' : '▶️ 啟動監測';
    }

    window.toggleStreamRuntimeQuick = async () => {
      if (!streamState) await loadStreamStatus(false);
      const nextActive = !(streamState && streamState.runtime_active);
      await saveStreamConfig({ runtime_active: nextActive });
      await loadLogs();
    };

    window.runQuickTestOnce = async () => {
      const chipsEl = document.getElementById('logsQuickChips');
      if (chipsEl) chipsEl.insertAdjacentHTML('beforeend', '<span class="hpill warn" id="quickRunPill">試跑中...</span>');
      try {
        await fetch('/v1/vision/stream/test-once', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ force_stage2: false })
        });
      } finally {
        await loadLogs();
      }
    };

    // Tabs + keyboard navigation (ArrowLeft / ArrowRight / Home / End)
    const tabButtons = Array.from(document.querySelectorAll('.tab-btn'));
    tabButtons.forEach(btn => {
      btn.onclick = () => switchDebugTab(btn.dataset.tab);
    });
    const tabListEl = document.querySelector('.tabs[role="tablist"]');
    if (tabListEl) {
      tabListEl.addEventListener('keydown', e => {
        const idx = tabButtons.indexOf(document.activeElement);
        if (idx === -1) return;
        let nextIdx = -1;
        if (e.key === 'ArrowRight') nextIdx = (idx + 1) % tabButtons.length;
        else if (e.key === 'ArrowLeft') nextIdx = (idx - 1 + tabButtons.length) % tabButtons.length;
        else if (e.key === 'Home') nextIdx = 0;
        else if (e.key === 'End') nextIdx = tabButtons.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          const target = tabButtons[nextIdx];
          target.focus();
          switchDebugTab(target.dataset.tab);
        }
      });
    }

    const manualSearchEl = document.getElementById('manualSearchInput');
    if (manualSearchEl) manualSearchEl.addEventListener('input', filterManualSections);

    previewChk.onchange = () => {
      previewBox.style.display = previewChk.checked ? 'block' : 'none';
      if (previewChk.checked) {
        latestPreviewVer += 1;
        previewImg.src = '/v1/vision/latest-frame?v=' + latestPreviewVer;
      }
    };

    document.querySelectorAll('#logFilterBar .filter-btn').forEach(btn => {
      btn.onclick = () => {
        activeLogFilter = btn.dataset.filter || 'all';
        document.querySelectorAll('#logFilterBar .filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        renderFilteredLogs();
      };
    });

    function syncStatusFilterButtons() {
      document.querySelectorAll('#statusFilterBar .filter-btn').forEach(btn => {
        const st = btn.dataset.status;
        if (st === 'all') {
          btn.classList.toggle('active', activeStatusFilters.size === 0);
        } else {
          btn.classList.toggle('active', activeStatusFilters.has(st));
        }
      });
    }

    document.querySelectorAll('#statusFilterBar .filter-btn').forEach(btn => {
      btn.onclick = () => {
        const st = btn.dataset.status;
        if (st === 'all') {
          activeStatusFilters.clear();
        } else if (activeStatusFilters.has(st)) {
          activeStatusFilters.delete(st);
        } else {
          activeStatusFilters.add(st);
        }
        syncStatusFilterButtons();
        renderFilteredLogs();
      };
    });

    let lastLogsRenderSig = '';
    let lastDraftsRenderSig = '';
    let lastSamplesRenderSig = '';
    let lastAtlasCandsRenderSig = '';

    function isUserInteractingInside(el) {
      if (!el) return false;
      const active = document.activeElement;
      if (active && el.contains(active) && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT' || active.tagName === 'SELECT')) {
        return true;
      }
      const sel = window.getSelection && window.getSelection();
      if (sel && !sel.isCollapsed && sel.anchorNode && el.contains(sel.anchorNode)) {
        return true;
      }
      return false;
    }

    function renderFilteredLogs(force = false) {
      const kindMatched = latestLogs
        .map((it, origIdx) => ({ it, origIdx }))
        .filter(({ it }) => activeLogFilter === 'all' || (it.kind || '') === activeLogFilter);

      const stCounts = { react: 0, bubble_shown: 0, bubble_missed: 0, trigger: 0, pass: 0, quiet: 0, ok: 0, skipped_static: 0, blocked: 0 };
      kindMatched.forEach(({ it }) => {
        const s = String(it.status || '').toLowerCase();
        if (s in stCounts) stCounts[s] += 1;
        if (it.bubble_status === 'shown') stCounts.bubble_shown += 1;
        if (s === 'react' && it.bubble_status && it.bubble_status !== 'shown' && it.bubble_status !== 'pending') stCounts.bubble_missed += 1;
      });
      Object.entries(stCounts).forEach(([k, v]) => {
        const el = document.getElementById('stCnt_' + k);
        if (el) el.textContent = v > 0 ? `(${v})` : '';
      });

      const filtered = activeStatusFilters.size === 0
        ? kindMatched
        : kindMatched.filter(({ it }) => {
            const s = String(it.status || '').toLowerCase();
            if (activeStatusFilters.has(s)) return true;
            if (activeStatusFilters.has('bubble_shown') && it.bubble_status === 'shown') return true;
            if (activeStatusFilters.has('bubble_missed') && s === 'react' && it.bubble_status && it.bubble_status !== 'shown' && it.bubble_status !== 'pending') return true;
            return false;
          });

      if (!force && isUserInteractingInside(logList)) return;
      const logsSig = activeLogFilter + '|' + Array.from(activeStatusFilters).sort().join(',') + '|' +
        filtered.map(({ it }) => `${it.ts}|${it.kind}|${it.status}|${it.bubble_status || ''}|${it.bubble_reason || ''}|${(it.bubble_reply || '').slice(0, 16)}|${it.frame_id || ''}|${it.elapsed_ms || ''}|${(it.summary || '').slice(0, 24)}`).join(';');
      if (!force && logsSig === lastLogsRenderSig) return;
      lastLogsRenderSig = logsSig;

      if (!filtered.length) {
        logList.innerHTML = '<div class="empty">此篩選條件下暫無觀察紀錄。</div>';
        return;
      }
      logList.innerHTML = filtered.map(({ it, origIdx }) => {
        const kws = (it.keywords || []).map(k => `<span class="kw">#${esc(k)}</span>`).join('');
        const evs = (it.visible_evidence || []).length ? `<div class="ev">🔎 畫面證據：${(it.visible_evidence || []).map(esc).join(' ｜ ')}</div>` : '';
        const body = it.summary ? `<div class="summary">${esc(it.summary)}</div>` : (it.reason ? `<div class="summary">🛡️ 已略過：${esc(it.reason)}</div>` : `<div class="summary">畫面靜止未變化（diff=${esc(it.frame_diff)}），跳過 VLM。</div>`);
        let wowChips = '';
        if (it.wow_state) {
          const ws = it.wow_state;
          const p = ws.player_self || {};
          const t = ws.target_entity || {};
          wowChips = `<div class="wow-chips">
            <span class="wchip">🎬 ${esc(ws.scene_mode)}</span>
            ${ws.telemetry_source === 'addon_bridge+vlm_visual' ? '<span class="wchip" style="border-color:#2ecc71;color:#8ff5b5;">🔌 Bridge + 👁️ 畫面雙軌</span>' : (ws.telemetry_source === 'addon_bridge' ? '<span class="wchip" style="border-color:#4bd7f5;color:#9de8ff;">🔌 Bridge 瞬發</span>' : '')}
            ${ws.zone_name ? `<span class="wchip zone">🗺️ ${esc(ws.zone_name)}</span>` : ''}
            ${ws.mplus && ws.mplus.active && ws.mplus.level > 0 ? `<span class="wchip" style="border-color:#ffaf46;color:#ffd479;">🔑 M+${esc(ws.mplus.level)} ${esc(ws.mplus.timer_display || '')}${ws.mplus.deaths > 0 ? ' · 死亡' + esc(ws.mplus.deaths) : ''}</span>` : ''}
            <span class="wchip player">🧙‍♂️ 主人: ${esc(p.name || '(未讀到)')}${p.hp_pct >= 0 ? ' ' + p.hp_pct + '%' : ''} [${esc(p.status || 'unknown')}]</span>
            ${t.name ? `<span class="wchip target">🎯 目標(${esc(t.kind)}): ${esc(t.name)}${t.hp_pct >= 0 ? ' ' + t.hp_pct + '%' : ''}</span>` : '<span class="wchip">🎯 無目標</span>'}
            ${ws.visual_scene ? `<span class="wchip" style="border-color:#7c6ff7;color:#dcd6ff;">👁️ 畫面所見: ${esc(ws.visual_scene)}</span>` : ''}
            ${(ws.party_count != null && ws.party_count >= 0) ? `<span class="wchip">👥 人數: ${ws.party_count}人 (${esc(ws.group_mode)})</span>` : (ws.group_mode && ws.group_mode !== 'unknown' ? `<span class="wchip">👥 ${esc(ws.group_mode)}</span>` : '')}
            ${(it.wow_roi_slots || []).length ? `<span class="wchip">📐 ROI: ${esc(it.wow_roi_slots.join(','))}</span>` : ''}
            ${it.wow_few_shot_count ? `<span class="wchip">📚 Few-Shot: ${it.wow_few_shot_count}</span>` : ''}
          </div>`;
        }
        let atlasChips = '';
        if (it.game_atlas && typeof it.game_atlas === 'object') {
          const ga = it.game_atlas;
          atlasChips = `<div class="wow-chips">
            <span class="wchip" style="border-color:#7c6ff7;color:#dcd6ff;">🎮 圖鑑 (${esc(ga.elapsed_ms || 0)}ms)</span>
            ${ga.active_char ? `<span class="wchip player">⭐ 操作角色: ${esc(ga.active_char)} (${Math.round((ga.active_score || 0) * 100)}%)</span>` : ''}
            ${(ga.squad || []).length ? `<span class="wchip zone">👥 隊伍: ${esc(ga.squad.join('、'))}</span>` : ''}
            ${(ga.others || []).length ? `<span class="wchip target">🎯 辨識物件: ${esc(ga.others.join('、'))}</span>` : ''}
          </div>`;
        }
        const ocrObj = (it.ocr_texts && typeof it.ocr_texts === 'object' && Object.keys(it.ocr_texts).length)
          ? it.ocr_texts
          : (it.wow_ocr_texts && typeof it.wow_ocr_texts === 'object' ? it.wow_ocr_texts : null);
        const ocrEntries = ocrObj
          ? Object.entries(ocrObj).filter(([_, v]) => v)
          : [];
        const ocrMsVal = it.ocr_ms || it.wow_ocr_ms || 0;
        const ocrBox = ocrEntries.length
          ? `<div class="ev" style="border-left-color:#4bd7f5;background:rgba(75,215,245,0.08);color:#b7ecff;">🔤 4K OCR (${esc(ocrMsVal)}ms)：${ocrEntries.map(([k, v]) => `[${esc(k)}] ${esc(v)}`).join(' ｜ ')}</div>`
          : '';
        const teacherBtn = it.frame_id
          ? `<button type="button" data-action="send-frame-teacher" data-idx="${origIdx}" style="font-size:11px;padding:3px 8px;" title="把此幀送交雲端 Gemini 4 Teacher 標註並加入 Stage B 訓練集">🤖 Teacher 標註</button>`
          : '';
        const correctBtn = it.frame_id
          ? `<div class="row" style="margin-left:auto;gap:6px;">${teacherBtn}${it.wow_state ? `<button type="button" data-action="open-correct-modal" data-idx="${origIdx}">✏️ 修正 WoW 範例</button>` : ''}</div>`
          : '';
        const scoutBadge = it.kind === 'proactive' && it.scout_event
          ? `<span class="badge b-trigger">⚡ 由 STREAM 觸發: ${esc(it.scout_event)} (${esc(it.scout_ms || 0)}ms · ${esc(it.scout_mode || '')})</span>`
          : (it.kind === 'stream' && it.scout_mode ? `<span class="badge b-quiet">${esc(it.scout_mode)}</span>` : '');
        const bStatus = String(it.bubble_status || '');
        const bReason = it.bubble_reason ? `：${esc(it.bubble_reason)}` : '';
        const bMeta = [it.bubble_model, it.bubble_latency_ms ? `${it.bubble_latency_ms}ms` : ''].filter(Boolean).join(' · ');
        let bubbleBadge = '';
        if (bStatus === 'shown') {
          bubbleBadge = `<span class="badge b-bubble-shown" title="${esc(bMeta)}">💬 已顯示 BUBBLE${bMeta ? ' (' + esc(bMeta) + ')' : ''}</span>`;
        } else if (bStatus === 'ai_quiet') {
          bubbleBadge = `<span class="badge b-bubble-quiet" title="雲端/本機反應模型決定保持靜默${bReason}">🤫 未顯示 BUBBLE (AI 靜音${bReason})</span>`;
        } else if (bStatus === 'skipped') {
          bubbleBadge = `<span class="badge b-bubble-skipped" title="桌面端略過顯示${bReason}">⏭️ 未顯示 BUBBLE${bReason}</span>`;
        } else if (bStatus === 'error') {
          bubbleBadge = `<span class="badge b-bubble-error" title="顯示失敗${bReason}">⚠️ BUBBLE 失敗${bReason}</span>`;
        } else if (bStatus === 'pending') {
          bubbleBadge = `<span class="badge b-bubble-pending" title="已送交桌面端等待 BFF 回覆（舊版本未回報時亦會停留於此）">⏳ BUBBLE 待回報</span>`;
        }
        const bubbleReplyBox = (bStatus === 'shown' && it.bubble_reply)
          ? `<div class="bubble-reply-box">💬 實際顯示：${esc(it.bubble_reply)}</div>`
          : '';
        return `<div class="card">
          <div class="row">
            <span class="meta">${esc(it.ts)}</span>
            <span class="badge b-${esc(it.status)}">${esc((it.kind || '').toUpperCase())} · ${esc((it.status || '').toUpperCase())}</span>
            ${bubbleBadge}
            ${it.wow_version ? `<span class="badge b-wow">⚔️ WoW ${esc(it.wow_version.toUpperCase())}</span>` : ''}
            ${scoutBadge}
            ${it.hint_matched ? `<span class="badge b-quiet">🏷️ ${esc(it.hint_matched)}</span>` : ''}
            ${it.sensitivity ? `<span class="meta">mode: ${esc(it.sensitivity)}</span>` : ''}
            ${it.resolution ? `<span class="meta">${esc(it.resolution)}</span>` : ''}
            ${it.elapsed_ms ? `<span class="meta">${esc(it.elapsed_ms)} ms</span>` : ''}
            ${it.mood_hint ? `<span class="meta">mood: ${esc(it.mood_hint)}</span>` : ''}
            ${correctBtn}
          </div>
          <div class="app">${esc(it.app_title || '(無視窗標題)')}</div>
          ${wowChips}
          ${atlasChips}
          ${ocrBox}
          ${evs}
          ${body}
          ${bubbleReplyBox}
          ${kws ? `<div class="kws">${kws}</div>` : ''}
        </div>`;
      }).join('');
    }

    async function loadLogs() {
      try {
        const [stRes, lgRes] = await Promise.all([fetch('/v1/vision/status'), fetch('/v1/vision/logs')]);
        const st = await stRes.json();
        const lg = await lgRes.json();
        renderHeaderPills(st);
        statusLine.textContent = `後端: ${st.captureBackend} | 裁切: ${st.cropMode} | 圖鑑引擎: ${st.atlasBackend || 'cv'}`;
        if (document.getElementById('tab-stream').classList.contains('active') || document.getElementById('tab-logs').classList.contains('active')) {
          loadStreamStatus(false);
        }
        if (document.getElementById('tab-game-atlas').classList.contains('active') && currentAtlasProfile) {
          loadAtlasCandidates(currentAtlasProfile.id);
        }
        if (document.getElementById('tab-wow-samples').classList.contains('active')) {
          loadSamples(false);
        }
        latestLogs = lg.logs || [];
        if (previewChk.checked) {
          const curPreviewKey = latestLogs.length ? String(latestLogs[0].frame_id || latestLogs[0].ts || '') : '';
          if (curPreviewKey && curPreviewKey !== lastPreviewLogKey) {
            lastPreviewLogKey = curPreviewKey;
            latestPreviewVer += 1;
            previewImg.src = '/v1/vision/latest-frame?v=' + latestPreviewVer;
          }
        }
        const c = lg.counts || {};
        document.getElementById('cntAll').textContent = `(${c.all ?? latestLogs.length})`;
        document.getElementById('cntProactive').textContent = `(${c.proactive ?? 0})`;
        document.getElementById('cntStream').textContent = `(${c.stream ?? 0})`;
        document.getElementById('cntCapture').textContent = `(${c.capture ?? 0})`;
        renderFilteredLogs();
      } catch (e) {
        statusLine.textContent = '無法連線至 Sidecar：' + e.message;
      }
    }

    // ==================== Stream Watcher (Plan A) ====================
    function renderStage1ModeButtons() {
      document.getElementById('stModeSingleBtn').classList.toggle('active', selectedStage1Mode === 'single_lowres');
      document.getElementById('stModeStripBtn').classList.toggle('active', selectedStage1Mode === 'strip_3frame');
    }

    async function loadStreamStatus(syncInputs) {
      try {
        const res = await fetch('/v1/vision/stream/status');
        const st = await res.json();
        streamState = st;
        const cfg = st.config || {};
        const stats = st.stats || {};
        document.getElementById('streamCfgPath').textContent = '📄 ' + (st.config_path || '');
        if (syncInputs) {
          document.getElementById('stEnabledChk').checked = Boolean(cfg.enabled);
          document.getElementById('stPipelineModeSel').value = cfg.pipeline_mode || 'single_pass';
          const pw = parseInt(cfg.proactive_max_width || 0, 10);
          const ph = parseInt(cfg.proactive_max_height || 0, 10);
          const resKey = (pw >= 640 && ph >= 360) ? `${pw}x${ph}` : '0x0';
          const resSel = document.getElementById('stProactiveResSel');
          if (resSel) resSel.value = Array.from(resSel.options).some(o => o.value === resKey) ? resKey : '0x0';
          selectedStage1Mode = cfg.stage1_mode === 'strip_3frame' ? 'strip_3frame' : 'single_lowres';
          renderStage1ModeButtons();
          document.getElementById('stIntervalInput').value = String(cfg.interval_sec ?? 4);
          document.getElementById('stCooldownInput').value = String(cfg.react_cooldown_sec ?? 120);
          document.getElementById('stSettleInput').value = String(cfg.settle_sec ?? 1.8);
          document.getElementById('stMaxStaleInput').value = String(cfg.max_stale_sec ?? 12);
          document.getElementById('stGlobalDiffInput').value = String(cfg.diff_threshold ?? 2.2);
          document.getElementById('stRoiDiffInput').value = String(cfg.roi_diff_threshold ?? 2.6);
          const aiQuietCdEl = document.getElementById('stAiQuietCooldownInput');
          if (aiQuietCdEl) aiQuietCdEl.value = String(cfg.ai_quiet_cooldown_sec ?? 60);
          const vCdEl = document.getElementById('stVideoCooldownInput');
          if (vCdEl) vCdEl.value = String(cfg.video_cooldown_sec ?? 300);
          const vDwEl = document.getElementById('stVideoDwellInput');
          if (vDwEl) vDwEl.value = String(cfg.video_dwell_sec ?? 20);
          const ngCdEl = document.getElementById('stNonGameCooldownInput');
          if (ngCdEl) ngCdEl.value = String(cfg.non_game_cooldown_sec ?? 0);
          const ngQTtlEl = document.getElementById('stNonGameQuietTtlInput');
          if (ngQTtlEl) ngQTtlEl.value = String(cfg.non_game_quiet_ttl_sec ?? 120);
          const crossGapEl = document.getElementById('stCrossSceneGapInput');
          if (crossGapEl) crossGapEl.value = String(cfg.min_cross_scene_gap_sec ?? 25);
          const ocrIntEl = document.getElementById('stNonGameOcrIntervalInput');
          if (ocrIntEl) ocrIntEl.value = String(cfg.non_game_ocr_min_interval_sec ?? 4);
          const ocrChkEl = document.getElementById('stNonGameOcrChk');
          if (ocrChkEl) ocrChkEl.checked = cfg.non_game_ocr_enabled !== false;
          const deathCdEl = document.getElementById('stWowDeathCooldownInput');
          if (deathCdEl) deathCdEl.value = String(cfg.wow_death_cooldown_sec ?? 300);
          const otCdEl = document.getElementById('stWowOtCooldownInput');
          if (otCdEl) otCdEl.value = String(cfg.wow_ot_cooldown_sec ?? 600);
          const otGrpEl = document.getElementById('stWowOtMinGroupInput');
          if (otGrpEl) otGrpEl.value = String(cfg.wow_ot_min_group ?? 3);
          document.getElementById('stHiresSourceSel').value = cfg.hires_source || 'trigger_frame';
          document.getElementById('stWowOnlyChk').checked = Boolean(cfg.wow_only);
          syncLegacyTwoStageDim();
        }
        renderLogsQuickBar(st);
        const ovActive = st.runtime_overrides_active || {};
        const ovNoteEl = document.getElementById('stCooldownOvNote');
        if (ovNoteEl) {
          if (ovActive.react_cooldown_sec != null) {
            ovNoteEl.style.display = 'block';
            ovNoteEl.textContent = `ℹ️ 桌面寵設定視窗目前正在覆寫「命中後反應冷卻」為 ${ovActive.react_cooldown_sec} 秒` + (ovActive.sensitivity ? `、「敏感度」為 ${ovActive.sensitivity}` : '') + '。若需修改請同步更新桌面寵設定。';
          } else {
            ovNoteEl.style.display = 'none';
          }
        }
        const runBtn = document.getElementById('toggleStreamRunBtn');
        runBtn.textContent = st.runtime_active ? '⏸️ 暫停背景監測' : '▶️ 立即啟動背景監測';

        const resText = (cfg.proactive_max_width >= 640 && cfg.proactive_max_height >= 360)
          ? `${cfg.proactive_max_width}×${cfg.proactive_max_height}`
          : '跟隨設定';
        document.getElementById('streamMetricChips').innerHTML = `
          <span class="wchip ${st.active ? 'player' : ''}">狀態: ${st.active ? (st.paused ? '⏸️ 暫停' : '🟢 運行中') : '⚪ 待命'}</span>
          <span class="wchip zone">模式: ${esc(cfg.pipeline_mode || 'single_pass')}</span>
          <span class="wchip">解析度: ${esc(resText)}</span>
          <span class="wchip">掃描: ${stats.ticks || 0} (靜止 ${stats.skipped_static || 0} / 冷卻 ${stats.skipped_cooldown || 0} / 穩窗 ${stats.skipped_settling || 0} / 過期 ${stats.skipped_stale || 0})</span>
          <span class="wchip target">觸發: ${stats.triggers || 0} 次 (${stats.last_hires_ms || 0} ms)</span>
          <span class="wchip">Diff: 全 ${stats.last_global_diff || 0} / ROI ${stats.last_roi_diff || 0}</span>
        `;
        const scRem = st.scene_cooldowns_remaining || {};
        const scChips = [
          `<span class="wchip">全局／遊戲冷卻剩餘: ${st.cooldown_remaining_sec || 0}s</span>`,
          ...Object.entries(scRem).map(([k, v]) => `<span class="wchip zone">${esc(k)} 剩餘: ${esc(v)}s</span>`),
        ];
        if (stats.last_skip_reason) scChips.push(`<span class="wchip">最近跳過: ${esc(stats.last_skip_reason)}</span>`);
        const cdBox = document.getElementById('streamCooldownChips');
        if (cdBox) cdBox.innerHTML = scChips.join('');

        const last = stats.last_scout_result;
        const box = document.getElementById('streamLastScoutBox');
        if (last) {
          box.textContent = `[${last.ts}] (${last.mode} · ${last.resolution}) → trigger=${last.trigger ? 'TRUE ⚡' : 'false'} | event=${last.event_type} | 原因：${last.reason || '(無)'}`;
          const scoutKey = `${last.ts || ''}_${last.mode || ''}_${last.resolution || ''}_${last.event_type || ''}`;
          if (scoutKey !== lastScoutImgKey) {
            lastScoutImgKey = scoutKey;
            document.getElementById('streamScoutPreviewImg').src = '/v1/vision/stream/last-scout?v=' + encodeURIComponent(scoutKey);
          }
        } else if (stats.last_error) {
          box.textContent = '⚠️ 最近錯誤：' + stats.last_error;
        }
      } catch (e) {
        document.getElementById('streamStatusMsg').textContent = '⚠️ 讀取串流狀態失敗：' + e.message;
      }
    }

    async function saveStreamConfig(extraFields) {
      const resRaw = (document.getElementById('stProactiveResSel')?.value || '0x0').split('x');
      const pw = parseInt(resRaw[0], 10) || 0;
      const ph = parseInt(resRaw[1], 10) || 0;
      const payload = {
        enabled: document.getElementById('stEnabledChk').checked,
        pipeline_mode: document.getElementById('stPipelineModeSel').value || 'single_pass',
        proactive_max_width: pw,
        proactive_max_height: ph,
        stage1_mode: selectedStage1Mode,
        interval_sec: parseFloat(document.getElementById('stIntervalInput').value) || 4.0,
        react_cooldown_sec: parseInt(document.getElementById('stCooldownInput').value, 10) || 120,
        ai_quiet_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stAiQuietCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 60;
        })(),
        video_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stVideoCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 300;
        })(),
        video_dwell_sec: parseFloat(document.getElementById('stVideoDwellInput')?.value) || 20.0,
        non_game_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stNonGameCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 0;
        })(),
        non_game_quiet_ttl_sec: (() => {
          const v = parseInt(document.getElementById('stNonGameQuietTtlInput')?.value, 10);
          return Number.isFinite(v) ? v : 120;
        })(),
        min_cross_scene_gap_sec: parseInt(document.getElementById('stCrossSceneGapInput')?.value, 10) || 25,
        non_game_ocr_min_interval_sec: parseFloat(document.getElementById('stNonGameOcrIntervalInput')?.value) || 4.0,
        non_game_ocr_enabled: document.getElementById('stNonGameOcrChk') ? document.getElementById('stNonGameOcrChk').checked : true,
        settle_sec: parseFloat(document.getElementById('stSettleInput').value) || 1.8,
        max_stale_sec: parseFloat(document.getElementById('stMaxStaleInput').value) || 12.0,
        diff_threshold: parseFloat(document.getElementById('stGlobalDiffInput').value) || 2.2,
        roi_diff_threshold: parseFloat(document.getElementById('stRoiDiffInput').value) || 2.6,
        wow_death_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stWowDeathCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 300;
        })(),
        wow_ot_cooldown_sec: (() => {
          const v = parseInt(document.getElementById('stWowOtCooldownInput')?.value, 10);
          return Number.isFinite(v) ? v : 600;
        })(),
        wow_ot_min_group: parseInt(document.getElementById('stWowOtMinGroupInput')?.value, 10) || 3,
        hires_source: document.getElementById('stHiresSourceSel').value,
        wow_only: document.getElementById('stWowOnlyChk').checked,
        ...(extraFields || {})
      };
      const res = await fetch('/v1/vision/stream/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      const msg = document.getElementById('streamStatusMsg');
      if (data.ok) {
        msg.textContent = '✅ 串流設定已儲存並熱生效！（' + new Date().toLocaleTimeString() + '）';
        loadStreamStatus(true);
      } else {
        msg.textContent = '⚠️ 儲存失敗：' + (data.error || 'unknown');
      }
    }

    document.getElementById('stPipelineModeSel').onchange = () => syncLegacyTwoStageDim();
    document.getElementById('stModeSingleBtn').onclick = () => { selectedStage1Mode = 'single_lowres'; renderStage1ModeButtons(); saveStreamConfig(); };
    document.getElementById('stModeStripBtn').onclick = () => { selectedStage1Mode = 'strip_3frame'; renderStage1ModeButtons(); saveStreamConfig(); };
    document.getElementById('saveStreamCfgBtn').onclick = () => saveStreamConfig();
    document.getElementById('toggleStreamRunBtn').onclick = () => {
      const nextActive = !(streamState && streamState.runtime_active);
      saveStreamConfig({ runtime_active: nextActive });
    };
    document.getElementById('testScoutOnceBtn').onclick = async () => {
      const msg = document.getElementById('streamStatusMsg');
      msg.textContent = '⚡ 正在試跑一次 Stage 1 快篩...';
      const res = await fetch('/v1/vision/stream/test-once', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force_stage2: false })
      });
      const data = await res.json();
      msg.textContent = data.ok ? ('✅ 完成：stage=' + data.stage) : ('⚠️ ' + (data.error || 'failed'));
      loadStreamStatus(false);
      loadLogs();
    };
    document.getElementById('testFullCascadeBtn').onclick = async () => {
      const msg = document.getElementById('streamStatusMsg');
      msg.textContent = '🔥 正在強制試跑 Stage 1 → 4K Stage 2 完整精讀...';
      const res = await fetch('/v1/vision/stream/test-once', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force_stage2: true })
      });
      const data = await res.json();
      msg.textContent = data.ok ? ('✅ 完整精讀完成！可切換到「即時觀察日誌」查看結果') : ('⚠️ ' + (data.error || 'failed'));
      loadStreamStatus(false);
      loadLogs();
    };

    // ==================== WoW Calibrator ====================
    const calVersionSelect = document.getElementById('calVersionSelect');
    const roiCanvas = document.getElementById('roiCanvas');
    const ctx2d = roiCanvas.getContext('2d');

    function renderSlotButtons() {
      const bar = document.getElementById('slotBtnBar');
      bar.innerHTML = Object.entries(SLOT_META).map(([k, info]) => {
        const active = k === activeSlot ? 'active' : '';
        return `<button type="button" class="slot-btn ${active}" data-slot="${k}" style="border-color:${info.color};">
          <span style="color:${info.color};">●</span> [${k}] ${info.zh}
        </button>`;
      }).join('');
      bar.querySelectorAll('.slot-btn').forEach(b => {
        b.onclick = () => { activeSlot = b.dataset.slot; renderSlotButtons(); };
      });
    }

    function getCurrentRois() {
      const ver = calVersionSelect.value || 'forever';
      if (!wowProfile.rois) wowProfile.rois = { forever: {}, retail: {} };
      if (!wowProfile.rois[ver]) wowProfile.rois[ver] = {};
      return wowProfile.rois[ver];
    }

    function renderCharList() {
      const el = document.getElementById('charList');
      const chars = wowProfile.characters || [];
      if (!chars.length) {
        el.innerHTML = '<div class="meta" style="margin-bottom:6px;">尚未新增角色（建議填寫你常用角色名）</div>';
        return;
      }
      el.innerHTML = chars.map((c, idx) => `<div class="char-row">
        <span><strong>${esc(c.name)}</strong> ${c.class ? '(' + esc(c.class) + (c.role ? '/' + esc(c.role) : '') + ')' : ''} <span class="badge b-quiet">${esc(c.version || 'all')}</span></span>
        <button type="button" class="danger" style="padding:2px 7px;" data-action="remove-char" data-idx="${idx}" aria-label="移除角色 ${esc(c.name)}">✕</button>
      </div>`).join('');
    }
    window.removeChar = (idx) => { wowProfile.characters.splice(idx, 1); renderCharList(); };

    function renderRoiCoordList() {
      const ver = calVersionSelect.value || 'forever';
      document.getElementById('roiVerBadge').textContent = ver;
      const rois = getCurrentRois();
      const el = document.getElementById('roiCoordList');
      el.innerHTML = Object.entries(SLOT_META).map(([slot, info]) => {
        const box = rois[slot];
        const coordTxt = box ? `[${box.join(', ')}]` : '(未設定)';
        return `<div class="roi-item">
          <span><strong style="color:${info.color};">[${slot}]</strong> ${coordTxt}</span>
          ${box ? `<button type="button" style="padding:2px 7px;" data-action="clear-single-roi" data-slot="${esc(slot)}">清除</button>` : ''}
        </div>`;
      }).join('');
    }
    window.clearSingleRoi = (slot) => { delete getCurrentRois()[slot]; renderRoiCoordList(); drawCanvas(); };

    function drawCanvas() {
      const w = roiCanvas.width;
      const h = roiCanvas.height;
      ctx2d.clearRect(0, 0, w, h);
      ctx2d.fillStyle = '#070910';
      ctx2d.fillRect(0, 0, w, h);
      if (calImageObj) {
        ctx2d.drawImage(calImageObj, 0, 0, w, h);
      } else {
        ctx2d.fillStyle = '#7f8eb3';
        ctx2d.font = '15px sans-serif';
        ctx2d.fillText('請點擊右上角「⏱️ 3 秒後擷取 WoW 畫面」或「🖼️ 載入最新 WoW 幀」以開始框選', 28, h / 2);
      }
      const rois = getCurrentRois();
      Object.entries(rois).forEach(([slot, box]) => {
        if (!box || box.length !== 4) return;
        const info = SLOT_META[slot] || { color: '#ffffff' };
        const x1 = (box[0] / 1000) * w, y1 = (box[1] / 1000) * h;
        const x2 = (box[2] / 1000) * w, y2 = (box[3] / 1000) * h;
        ctx2d.strokeStyle = info.color;
        ctx2d.lineWidth = 2.5;
        ctx2d.strokeRect(x1, y1, x2 - x1, y2 - y1);
        ctx2d.fillStyle = info.color;
        const label = `[${slot}]`;
        ctx2d.font = 'bold 13px Consolas, monospace';
        const tw = ctx2d.measureText(label).width + 10;
        const ly = Math.max(18, y1);
        ctx2d.fillRect(x1, ly - 18, tw, 18);
        ctx2d.fillStyle = '#0a0d14';
        ctx2d.fillText(label, x1 + 5, ly - 5);
      });
      if (isDragging && dragStart && dragCurrent) {
        const info = SLOT_META[activeSlot] || { color: '#ffffff' };
        const x = Math.min(dragStart.x, dragCurrent.x);
        const y = Math.min(dragStart.y, dragCurrent.y);
        const bw = Math.abs(dragCurrent.x - dragStart.x);
        const bh = Math.abs(dragCurrent.y - dragStart.y);
        ctx2d.strokeStyle = info.color;
        ctx2d.setLineDash([6, 4]);
        ctx2d.lineWidth = 2;
        ctx2d.strokeRect(x, y, bw, bh);
        ctx2d.setLineDash([]);
      }
    }

    function getCanvasPoint(evt) {
      const rect = roiCanvas.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(roiCanvas.width, (evt.clientX - rect.left) * (roiCanvas.width / rect.width))),
        y: Math.max(0, Math.min(roiCanvas.height, (evt.clientY - rect.top) * (roiCanvas.height / rect.height)))
      };
    }

    roiCanvas.addEventListener('mousedown', e => {
      if (!calImageObj) return;
      isDragging = true;
      dragStart = getCanvasPoint(e);
      dragCurrent = dragStart;
      drawCanvas();
    });
    roiCanvas.addEventListener('mousemove', e => {
      if (!isDragging) return;
      dragCurrent = getCanvasPoint(e);
      drawCanvas();
    });
    window.addEventListener('mouseup', () => {
      if (!isDragging) return;
      isDragging = false;
      if (dragStart && dragCurrent) {
        const x1 = Math.round((Math.min(dragStart.x, dragCurrent.x) / roiCanvas.width) * 1000);
        const y1 = Math.round((Math.min(dragStart.y, dragCurrent.y) / roiCanvas.height) * 1000);
        const x2 = Math.round((Math.max(dragStart.x, dragCurrent.x) / roiCanvas.width) * 1000);
        const y2 = Math.round((Math.max(dragStart.y, dragCurrent.y) / roiCanvas.height) * 1000);
        if ((x2 - x1) >= 8 && (y2 - y1) >= 8) {
          getCurrentRois()[activeSlot] = [x1, y1, x2, y2];
          renderRoiCoordList();
        }
      }
      dragStart = null;
      dragCurrent = null;
      drawCanvas();
    });

    function loadCalImage(frameId) {
      calFrameId = frameId;
      const img = new Image();
      img.onload = () => {
        calImageObj = img;
        const maxW = 1120;
        const scale = Math.min(1, maxW / img.naturalWidth);
        roiCanvas.width = Math.round(img.naturalWidth * scale);
        roiCanvas.height = Math.round(img.naturalHeight * scale);
        drawCanvas();
      };
      img.src = '/v1/vision/frame/' + encodeURIComponent(frameId) + '?raw=1&v=' + encodeURIComponent(frameId);
    }

    async function loadWowProfile() {
      const res = await fetch('/v1/vision/wow/profile');
      const data = await res.json();
      if (data && data.profile) {
        wowProfile = data.profile;
        document.getElementById('wowProfilePath').textContent = '📄 ' + (data.profile_path || '');
        document.getElementById('wowEnabledChk').checked = Boolean(wowProfile.enabled);
        document.getElementById('wowHudStripChk').checked = Boolean(wowProfile.use_hud_strip);
        document.getElementById('wowFewShotChk').checked = Boolean(wowProfile.use_few_shot);
        document.getElementById('wowMaxFewShot').value = String(wowProfile.max_few_shot ?? 2);
        renderCharList();
        renderRoiCoordList();
        drawCanvas();
      }
    }

    calVersionSelect.onchange = () => { renderRoiCoordList(); drawCanvas(); };
    document.getElementById('addCharBtn').onclick = () => {
      const name = document.getElementById('newCharName').value.trim();
      if (!name) return;
      wowProfile.characters = wowProfile.characters || [];
      wowProfile.characters.push({
        name,
        class: document.getElementById('newCharClass').value.trim(),
        role: document.getElementById('newCharRole').value.trim(),
        version: document.getElementById('newCharVer').value
      });
      document.getElementById('newCharName').value = '';
      document.getElementById('newCharClass').value = '';
      document.getElementById('newCharRole').value = '';
      renderCharList();
    };
    document.getElementById('clearAllRoisBtn').onclick = () => {
      wowProfile.rois[calVersionSelect.value || 'forever'] = {};
      renderRoiCoordList();
      drawCanvas();
    };

    async function saveWowProfile() {
      wowProfile.enabled = document.getElementById('wowEnabledChk').checked;
      wowProfile.use_hud_strip = document.getElementById('wowHudStripChk').checked;
      wowProfile.use_few_shot = document.getElementById('wowFewShotChk').checked;
      wowProfile.max_few_shot = Math.max(0, Math.min(3, parseInt(document.getElementById('wowMaxFewShot').value, 10) || 0));
      const res = await fetch('/v1/vision/wow/profile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(wowProfile)
      });
      const data = await res.json();
      const msg = document.getElementById('calStatusMsg');
      if (data.ok) {
        wowProfile = data.profile;
        renderCharList();
        renderRoiCoordList();
        msg.textContent = '✅ 已儲存並熱生效！（' + new Date().toLocaleTimeString() + '）';
      } else {
        msg.textContent = '⚠️ 儲存失敗：' + (data.error || 'unknown');
      }
    }
    document.getElementById('saveWowProfileBtn').onclick = saveWowProfile;

    async function captureCalibrationFrame(delaySec) {
      const msg = document.getElementById('calStatusMsg');
      if (delaySec > 0) {
        for (let i = delaySec; i > 0; i--) {
          msg.textContent = `⏱️ ${i} 秒後擷取畫面，請立即切換至 WoW 視窗...`;
          await new Promise(r => setTimeout(r, 1000));
        }
      }
      msg.textContent = '📸 正在擷取畫面...';
      const res = await fetch('/v1/vision/wow/capture-cal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      });
      const data = await res.json();
      if (!data.ok) {
        msg.textContent = '⚠️ 擷取失敗：' + (data.error || data.reason || 'unknown');
        return;
      }
      if (data.wow_version) {
        calVersionSelect.value = data.wow_version;
        renderRoiCoordList();
      }
      loadCalImage(data.frame_id);
      const b = data.bridge_info;
      const bd = data.bridge_diag;
      const bridgeNote = (b && b.ok)
        ? ` ｜ 🔌 GeminiPetBridge 已連線（${b.zone_name || '-'} · ${b.group_count}人 · HP ${b.player?.hp_pct ?? '?'}%）`
        : (bd ? ` ｜ ⚠️ Bridge 未命中 (${bd.stage_failed || 'unknown'})` : '');
      msg.textContent = `✅ 已擷取 (${data.width}x${data.height})：${data.app_title || '前景視窗'}${bridgeNote}`;
    }
    document.getElementById('calDelayCapBtn').onclick = () => captureCalibrationFrame(3);
    document.getElementById('calNowCapBtn').onclick = () => captureCalibrationFrame(0);
    document.getElementById('calLoadLatestBtn').onclick = () => {
      const found = latestLogs.find(it => it.frame_id && it.wow_version) || latestLogs.find(it => it.frame_id);
      const msg = document.getElementById('calStatusMsg');
      if (!found) {
        msg.textContent = '⚠️ 暫無快取幀，請先按「3 秒後擷取 WoW 畫面」。';
        return;
      }
      if (found.wow_version) {
        calVersionSelect.value = found.wow_version;
        renderRoiCoordList();
      }
      loadCalImage(found.frame_id);
      msg.textContent = '✅ 已載入最新快取幀：' + (found.app_title || found.frame_id);
    };
    document.getElementById('calPreviewCompositeBtn').onclick = async () => {
      const msg = document.getElementById('calStatusMsg');
      if (!calFrameId) { msg.textContent = '⚠️ 請先擷取或載入一張畫面'; return; }
      const res = await fetch('/v1/vision/wow/preview-composite', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          frame_id: calFrameId,
          rois: getCurrentRois(),
          use_hud_strip: document.getElementById('wowHudStripChk').checked
        })
      });
      const data = await res.json();
      if (!data.ok) { msg.textContent = '⚠️ 預覽失敗：' + (data.error || 'unknown'); return; }
      document.getElementById('compositePreviewImg').src = 'data:image/jpeg;base64,' + data.image_base64;
      const statsEl = document.getElementById('compositePreviewStats');
      const parts = [];
      if (data.bridge_info && data.bridge_info.ok) {
        const b = data.bridge_info;
        const bp = b.player || {};
        const bt = b.target || {};
        const bpet = b.pet || {};
        const modeZh = b.group_count <= 1 ? '單人' : (b.group_count <= 5 ? '隊伍' : '團隊');
        const specBits = [bp.class_zh, bp.spec_name].filter(Boolean).join('·');
        const roleTag = (specBits || bp.role_zh) ? `(${specBits}${bp.role_zh ? '/' + bp.role_zh : ''})` : '';
        let aggroTag = '';
        if (bt.exists && b.group_count >= 2 && b.in_combat) {
          if (bp.role === 'tank') {
            aggroTag = bt.tank_lost_aggro ? ' ⚠️甩仇恨/隊友OT' : (bt.targeting_player ? ' 🛡️扛怪中' : '');
          } else if (bt.targeting_player) {
            aggroTag = ' ⚠️OT警告';
          }
        }
        const tgtTxt = bt.exists ? ` ｜ 目標:${bt.name || bt.kind}(${bt.hp_pct}%)${aggroTag}` : '';
        const petTxt = bpet.present ? ` ｜ 寵物:${bpet.hp_pct}%` : '';
        parts.push(`🔌 GeminiPetBridge 官方API直連（零誤差）：${b.zone_name || '-'} · ${modeZh}(${b.group_count}人) ｜ ${bp.name || '主人'}${roleTag} HP ${bp.hp_pct}% · ${bp.resource_label_zh || '資源'} ${bp.resource_pct}%${bp.resource_value ? '(' + bp.resource_value + ')' : ''}${petTxt}${tgtTxt}`);
      } else {
        if (data.bridge_diag) {
          parts.push(`⚠️ Bridge 診斷：${JSON.stringify(data.bridge_diag)}`);
        }
        if (data.party_count != null && data.party_count >= 0) {
          const modeZh = data.party_count <= 1 ? '單人' : (data.party_count <= 5 ? '隊伍' : '團隊');
          const gridStr = (data.party_cols && data.party_rows) ? ` · ${data.party_cols}欄×${data.party_rows}列` : '';
          parts.push(`👥 [PARTY] OpenCV 色塊偵測：${data.party_count} 人 (${modeZh}${gridStr} · 信心度 ${data.party_confidence})`);
        }
      }
      if (!data.bridge_info && data.resource_info && data.resource_info.pct != null && data.resource_info.pct >= 0) {
        parts.push(`💧 [RESOURCE] 純本機 CV+OCR（不佔拼圖）：${data.resource_info.display}`);
      }
      const partyWrap = document.getElementById('partyDebugWrap');
      if (data.party_debug_base64) {
        document.getElementById('partyDebugImg').src = 'data:image/jpeg;base64,' + data.party_debug_base64;
        partyWrap.style.display = 'block';
      } else {
        partyWrap.style.display = 'none';
      }
      const previewOcr = data.ocr_texts && typeof data.ocr_texts === 'object'
        ? Object.entries(data.ocr_texts).filter(([_, v]) => v)
        : [];
      if (previewOcr.length) {
        parts.push(`🔤 4K 無損 OCR (${data.ocr_ms || 0}ms)：` + previewOcr.map(([k, v]) => `[${k}] ${v}`).join(' ｜ '));
      }
      if (parts.length) {
        statsEl.textContent = parts.join('\\n');
        statsEl.style.whiteSpace = 'pre-line';
        statsEl.style.display = 'block';
      } else {
        statsEl.style.display = 'none';
      }
      document.getElementById('compositePreviewWrap').style.display = 'block';
      msg.textContent = `✅ 預覽已更新（合成解析度 ${data.width}x${data.height}）`;
    };

    // ==================== Correction Modal & Samples ====================
    const correctModal = document.getElementById('correctModal');
    window.openCorrectModal = (logIdx) => {
      const it = latestLogs[logIdx];
      if (!it || !it.frame_id) return;
      modalFrameId = it.frame_id;
      const ws = it.wow_state || {};
      const ps = ws.player_self || {};
      const te = ws.target_entity || {};
      document.getElementById('modalFrameImg').src = '/v1/vision/frame/' + encodeURIComponent(it.frame_id) + '?v=' + encodeURIComponent(it.frame_id);
      document.getElementById('modalFrameMeta').textContent = `Frame ID: ${it.frame_id} | App: ${it.app_title || ''}`;
      document.getElementById('mWowVer').value = it.wow_version === 'retail' ? 'retail' : 'forever';
      document.getElementById('mSceneMode').value = ws.scene_mode || 'combat';
      document.getElementById('mZoneName').value = ws.zone_name || '';
      document.getElementById('mGroupMode').value = ws.group_mode || 'unknown';
      document.getElementById('mPlayerName').value = ps.name || '';
      document.getElementById('mPlayerStatus').value = ps.status || 'normal';
      document.getElementById('mPlayerHp').value = ps.hp_pct != null ? ps.hp_pct : -1;
      document.getElementById('mPlayerRes').value = ps.resource_pct != null ? ps.resource_pct : -1;
      document.getElementById('mTargetName').value = te.name || '';
      document.getElementById('mTargetKind').value = te.kind || 'none';
      document.getElementById('mTargetHp').value = te.hp_pct != null ? te.hp_pct : -1;
      document.getElementById('mMoodHint').value = ws.mood_hint || it.mood_hint || 'thinking';
      document.getElementById('mHighlight').value = ws.highlight_event || '';
      document.getElementById('mSummary').value = ws.summary || it.summary || '';
      document.getElementById('mPinned').checked = true;
      document.getElementById('modalSaveMsg').textContent = '';
      openModal(correctModal, document.getElementById('closeModalBtn'));
    };
    document.getElementById('closeModalBtn').onclick = () => closeModal(correctModal);

    document.getElementById('saveSampleBtn').onclick = async () => {
      if (!modalFrameId) return;
      const msg = document.getElementById('modalSaveMsg');
      msg.textContent = '儲存中...';
      const payload = {
        frame_id: modalFrameId,
        wow_version: document.getElementById('mWowVer').value,
        pinned: document.getElementById('mPinned').checked,
        ground_truth: {
          scene_mode: document.getElementById('mSceneMode').value,
          zone_name: document.getElementById('mZoneName').value.trim(),
          group_mode: document.getElementById('mGroupMode').value,
          player_self: {
            name: document.getElementById('mPlayerName').value.trim(),
            hp_pct: parseInt(document.getElementById('mPlayerHp').value, 10),
            resource_pct: parseInt(document.getElementById('mPlayerRes').value, 10),
            status: document.getElementById('mPlayerStatus').value
          },
          target_entity: {
            name: document.getElementById('mTargetName').value.trim(),
            kind: document.getElementById('mTargetKind').value,
            hp_pct: parseInt(document.getElementById('mTargetHp').value, 10)
          },
          highlight_event: document.getElementById('mHighlight').value.trim(),
          summary: document.getElementById('mSummary').value.trim(),
          mood_hint: document.getElementById('mMoodHint').value
        }
      };
      const res = await fetch('/v1/vision/wow/samples', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.ok) {
        msg.textContent = '✅ 已存入標準範例庫並同步更新 LoRA JSONL！';
        setTimeout(() => { closeModal(correctModal); loadSamples(); }, 650);
      } else {
        msg.textContent = '⚠️ 儲存失敗：' + (data.error || 'unknown');
      }
    };

    window.sendFrameToTeacher = async (idx) => {
      const it = latestLogs[idx];
      if (!it || !it.frame_id) return;
      const manualHint = await openTeacherHintModal({
        title: '🤖 送交 Gemini 4 Teacher 標註',
        desc: '可選填「人工補充提示」提供予 Teacher（例如：目前操作角色為殘虹，正於幻境戰鬥中；留空可直接送出）。',
        placeholder: '人工補充提示（可留空）',
      });
      if (manualHint === null) return;
      const gid = it.wow_version
        ? ('wow-' + it.wow_version)
        : ((it.game_atlas && it.game_atlas.game_id) || 'general');
      const gname = it.wow_version
        ? ('魔獸世界 (' + it.wow_version + ')')
        : ((it.game_atlas && it.game_atlas.display_name) || it.hint_matched || it.app_title || gid);
      const res = await fetch('/v1/vision/samples/teacher-now', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          frame_id: it.frame_id,
          game_id: gid,
          game_name: gname,
          ground_truth_hints: (it.visible_evidence || []).join(' ｜ '),
          student_draft: it.summary || '',
          manual_hint: manualHint.trim(),
        }),
      });
      const data = await res.json();
      if (data.ok) {
        showToast('✅ 已排入雲端 Gemini 4 Teacher 標註！完成後將自動入庫或顯示於「📚 範例庫與飛輪」分頁。', 'ok');
      } else {
        showToast('⚠️ 排入失敗：' + (data.error || 'unknown'), 'error');
      }
    };

    window.relabelWithTeacher = async (targetId, isDraft) => {
      const manualHint = await openTeacherHintModal({
        title: '🤖 Teacher 人工補充重標',
        desc: '請輸入「人工補充提示」後交由 Teacher 重新標註（例如：目前操作角色為殘虹，處於戰鬥中而非待機）。',
        placeholder: '輸入人工補充提示（可留空）',
      });
      if (manualHint === null) return;
      const res = await fetch('/v1/vision/samples/relabel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: targetId,
          is_draft: Boolean(isDraft),
          manual_hint: manualHint.trim(),
        }),
      });
      const data = await res.json();
      if (data.ok) {
        const msg = document.getElementById('flywheelMsg');
        const okTxt = '🔁 已排入 Teacher 人工補充重標（' + (data.thinking_level || 'MEDIUM') + '），完成後會自動更新！';
        if (msg) msg.textContent = okTxt;
        showToast(okTxt, 'ok');
        loadSamples(false);
      } else {
        showToast('⚠️ 排入重標失敗：' + (data.error || 'unknown'), 'error');
      }
    };

    async function loadSamples(syncInputs = true) {
      const filterEl = document.getElementById('samplesGameFilter');
      const selectedGame = filterEl ? filterEl.value : 'all';
      const res = await fetch('/v1/vision/samples?game_id=' + encodeURIComponent(selectedGame));
      const data = await res.json();
      if (!data || !data.ok) return;

      const cfg = data.config || {};
      if (syncInputs) {
        document.getElementById('fwAutoHarvestChk').checked = cfg.auto_harvest_enabled !== false && cfg.auto_teacher_label !== false;
        document.getElementById('fwDynFewShotChk').checked = cfg.use_dynamic_few_shot !== false;
        document.getElementById('fwIntervalSec').value = String(cfg.harvest_interval_sec ?? 45);
        document.getElementById('fwDivTh').value = String(cfg.diversity_sim_threshold ?? 0.88);
        document.getElementById('fwAutoApproveTh').value = String(cfg.auto_approve_threshold ?? 0.90);
        document.getElementById('fwDailyCap').value = String(cfg.daily_teacher_cap ?? 40);
        document.getElementById('fwThinkingLevel').value = String(cfg.teacher_thinking_level || 'MEDIUM').toUpperCase();
        document.getElementById('fwMaxFewShot').value = String(cfg.max_few_shot ?? 1);
      }

      const total = data.total_samples || 0;
      const pct = Math.min(100, Math.round((total / 200) * 100));
      document.getElementById('loraProgressLabel').textContent = `Stage C LoRA 訓練就緒進度：${total} / 200 筆（${pct}%）`;
      document.getElementById('loraProgressBar').style.width = pct + '%';
      const capLabel = cfg.daily_teacher_cap === 0 ? '不限' : String(cfg.daily_teacher_cap ?? 40);
      document.getElementById('flywheelLiveMeta').textContent =
        `今日 Teacher：${data.daily_teacher_used || 0}/${capLabel} ｜ 排隊中：${data.pending_jobs || 0} ｜ 標註中：${data.inflight_jobs || 0}`;
      document.getElementById('samplesMetaLine').textContent =
        `LoRA JSONL（可直接給 LLaMA-Factory / Unsloth 訓練）：${data.dataset_path || ''}`;

      const byGame = data.by_game || {};
      document.getElementById('samplesByGameChips').innerHTML = Object.keys(byGame).length
        ? Object.entries(byGame).map(([g, n]) => `<span class="wchip zone">🎮 ${esc(g)}: ${n} 筆</span>`).join('')
        : '<span class="meta">尚未累積多遊戲樣本</span>';

      // Keep game filter options synced with discovered games
      if (filterEl) {
        const existingOpts = new Set(Array.from(filterEl.options).map(o => o.value));
        for (const g of Object.keys(byGame)) {
          if (!existingOpts.has(g)) {
            const opt = document.createElement('option');
            opt.value = g;
            opt.textContent = g;
            filterEl.appendChild(opt);
          }
        }
      }

      const evs = data.recent_events || [];
      document.getElementById('flywheelEvents').innerHTML = evs.slice(0, 6).map(e =>
        `<div class="meta" style="font-size:11.5px;color:#b8c7ea;">[${esc(e.ts)}] ${esc(e.detail || e.status)}</div>`
      ).join('');

      const drafts = data.drafts || [];
      document.getElementById('draftsCountBadge').textContent = `(${drafts.length})`;
      const dGrid = document.getElementById('draftsGrid');
      const draftsSig = selectedGame + '|' + JSON.stringify(drafts.map(d => [d.id, d.confidence, d.scene_type, d.correction_note, d.ground_truth]));
      if (draftsSig !== lastDraftsRenderSig && !isUserInteractingInside(dGrid)) {
        lastDraftsRenderSig = draftsSig;
        if (!drafts.length) {
          dGrid.innerHTML = '<div class="empty">暫無待審核草稿（信心 ≥ 90% 已自動入庫）。</div>';
        } else {
          dGrid.innerHTML = drafts.map(d => {
            const gt = d.ground_truth || {};
            const confPct = Math.round((d.confidence || 0) * 100);
            const ver = encodeURIComponent(d.ts || d.id);
            return `<div class="sample-card" style="border-color:#6b5c2c;background:rgba(245,196,81,0.05);">
              <div class="row" style="justify-content:space-between;margin:0;">
                <div class="row" style="margin:0;">
                  <span class="badge b-wow">${esc(d.game_name || d.game_id)}</span>
                  <span class="badge b-trigger">${esc(d.scene_type)} · ${confPct}%</span>
                </div>
                <div class="row" style="margin:0;">
                  <button type="button" data-action="relabel-teacher" data-id="${esc(d.id)}" data-is-draft="true" title="輸入人工補充提示，交由 Teacher 重新標註此草稿">🤖 補充重標</button>
                  <button type="button" class="primary" data-action="approve-draft-sample" data-id="${esc(d.id)}">✅ 確認入庫</button>
                  <button type="button" class="danger" data-action="dismiss-draft-sample" data-id="${esc(d.id)}" aria-label="捨棄此草稿">✕</button>
                </div>
              </div>
              <img src="/v1/vision/samples/draft-image/${encodeURIComponent(d.id)}?v=${ver}" alt="${esc((d.game_name || d.game_id || '遊戲') + ' 草稿截圖')}" />
              ${d.correction_note ? `<div class="meta" style="color:#ffd479;">💡 Teacher 修正重點：${esc(d.correction_note)}</div>` : ''}
              <textarea id="draftSum_${esc(d.id)}" aria-label="${esc((d.game_name || d.game_id || '草稿') + ' 摘要')}" rows="2" style="width:100%;background:#0b0e19;color:#eef2ff;border:1px solid #2b3452;border-radius:6px;padding:6px;font-size:12px;">${esc(gt.summary || '')}</textarea>
              <pre class="sample-json" style="max-height:110px;">${esc(JSON.stringify(gt, null, 2))}</pre>
            </div>`;
          }).join('');
        }
      }

      const list = data.samples || [];
      const grid = document.getElementById('sampleGrid');
      const samplesSig = selectedGame + '|' + JSON.stringify(list.map(s => [s.id, s.pinned, s.note, s.ts, s.scene_type, s.source, s.ground_truth]));
      if (samplesSig === lastSamplesRenderSig || isUserInteractingInside(grid)) {
        return;
      }
      lastSamplesRenderSig = samplesSig;
      if (!list.length) {
        grid.innerHTML = '<div class="empty">此篩選條件下暫無標準範例。正常遊玩《異環》或 WoW 即可自動採樣並標註入庫。</div>';
        return;
      }
      grid.innerHTML = list.map(s => `<div class="sample-card">
        <div class="row" style="justify-content:space-between;margin:0;">
          <div class="row" style="margin:0;">
            <span class="badge b-wow">${esc(s.game_name || s.game_id)}</span>
            <span class="badge b-quiet">${esc(s.scene_type || 'other')} · ${esc(s.source || 'manual')}</span>
            ${s.thinking_level ? `<span class="badge b-trigger">🧠 ${esc(s.thinking_level)}${s.teacher_ms ? ' ' + esc(s.teacher_ms) + 'ms' : ''}</span>` : ''}
            ${s.pinned ? '<span class="badge b-ok">📌 Few-Shot 優先</span>' : ''}
            <span class="meta">${esc(s.ts)}</span>
          </div>
          <div class="row" style="margin:0;">
            <button type="button" data-action="relabel-teacher" data-id="${esc(s.id)}" data-is-draft="false" title="輸入人工補充提示，交由 Teacher 重新標註並覆寫此範例">🤖 補充重標</button>
            <button type="button" data-action="compare-thinking-sample" data-id="${esc(s.id)}" title="以同一張圖片比較 LOW / MEDIUM / HIGH 思考深度的標註品質與速度">🔬 對比思考</button>
            <button type="button" data-action="toggle-pin-sample" data-id="${esc(s.id)}" data-pinned="${s.pinned ? 'false' : 'true'}">${s.pinned ? '取消釘選' : '📌 釘選'}</button>
            <button type="button" class="danger" data-action="delete-sample" data-id="${esc(s.id)}" aria-label="刪除此範例">🗑️</button>
          </div>
        </div>
        <img src="/v1/vision/samples/image/${encodeURIComponent(s.id)}?v=${encodeURIComponent(s.ts || s.id)}" alt="${esc((s.game_name || s.game_id || '遊戲') + ' 範例截圖')}" />
        ${s.note ? `<div class="meta" style="color:#9de8ff;">📝 ${esc(s.note)}</div>` : ''}
        <pre class="sample-json">${esc(JSON.stringify(s.ground_truth, null, 2))}</pre>
      </div>`).join('');
    }
    let activeCompareId = '';
    let comparePollTimer = null;
    function renderCompareSession(sess) {
      const panel = document.getElementById('thinkingComparePanel');
      const meta = document.getElementById('thinkingCompareMeta');
      const cGrid = document.getElementById('thinkingCompareGrid');
      if (!sess || !panel || !cGrid) return;
      panel.style.display = 'block';
      meta.textContent = `樣本：${sess.game_name || sess.game_id} / ${sess.sample_id}（建立於 ${sess.created_at}）`;
      const levels = ['LOW', 'MEDIUM', 'HIGH'];
      let allFinished = true;
      cGrid.innerHTML = levels.map(lvl => {
        const r = (sess.results && sess.results[lvl]) || { status: 'queued' };
        if (r.status === 'queued') {
          allFinished = false;
          return `<div class="card" style="padding:10px;">
            <div class="row" style="justify-content:space-between;"><strong>🧠 ${lvl}</strong><span class="badge b-trigger">⏳ 標註中...</span></div>
            <div class="meta">等待桌寵送出雲端並回傳結果（需保持桌寵開啟）...</div>
          </div>`;
        }
        if (r.status === 'error') {
          return `<div class="card" style="padding:10px;border-color:#ff7675;">
            <div class="row" style="justify-content:space-between;"><strong>🧠 ${lvl}</strong><span class="badge b-blocked">失敗</span></div>
            <div class="meta" style="color:#ff9c9c;">${esc(r.error || 'unknown')}</div>
          </div>`;
        }
        const confPct = Math.round((r.confidence || 0) * 100);
        const lbl = r.label || {};
        return `<div class="card" style="padding:10px;">
          <div class="row" style="justify-content:space-between;">
            <strong>🧠 ${lvl}</strong>
            <span class="badge b-ok">${confPct}% · ${esc(r.elapsed_ms || 0)}ms</span>
          </div>
          <div class="meta" style="margin:4px 0;">模型：${esc(r.model_used || '-')} ｜ 場景：${esc(r.scene_type || '-')}</div>
          <div class="summary" style="font-size:12.5px;">${esc(lbl.summary || '')}</div>
          ${lbl.visual_scene ? `<div class="ev" style="font-size:11.5px;">👁️ ${esc(lbl.visual_scene)}</div>` : ''}
          ${r.correction_note ? `<div class="meta" style="color:#ffd479;margin-bottom:4px;">💡 ${esc(r.correction_note)}</div>` : ''}
          <pre class="sample-json" style="max-height:170px;">${esc(JSON.stringify(lbl, null, 2))}</pre>
        </div>`;
      }).join('');
      if (allFinished && comparePollTimer) {
        clearInterval(comparePollTimer);
        comparePollTimer = null;
      }
    }
    window.compareThinkingSample = async (id) => {
      const msg = document.getElementById('flywheelMsg');
      msg.textContent = '🔬 正在排入 LOW / MEDIUM / HIGH 三組思考深度對比（需部署最新 BFF 並保持桌寵開啟）...';
      const res = await fetch('/v1/vision/samples/compare-thinking', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sample_id: id })
      });
      const data = await res.json();
      if (!data.ok) {
        msg.textContent = '⚠️ 對比排入失敗：' + (data.error || 'unknown');
        return;
      }
      activeCompareId = data.compare_id;
      renderCompareSession(data.session);
      document.getElementById('thinkingComparePanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      if (comparePollTimer) clearInterval(comparePollTimer);
      comparePollTimer = setInterval(async () => {
        if (document.hidden || !activeCompareId) return;
        const sr = await fetch('/v1/vision/samples/compare-status?compare_id=' + encodeURIComponent(activeCompareId));
        const sd = await sr.json();
        if (sd && sd.ok && sd.session) renderCompareSession(sd.session);
      }, 2000);
    };
    window.approveDraftSample = async (id) => {
      const sumEl = document.getElementById('draftSum_' + id);
      await fetch('/v1/vision/samples/drafts/approve', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ draft_id: id, overrides: { summary: sumEl ? sumEl.value.trim() : undefined } })
      });
      loadSamples(false);
    };
    window.dismissDraftSample = async (id) => {
      await fetch('/v1/vision/samples/drafts/dismiss', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ draft_id: id })
      });
      loadSamples(false);
    };
    window.togglePinSample = async (id, pinned) => {
      await fetch('/v1/vision/samples/pin', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, pinned })
      });
      loadSamples(false);
    };
    window.deleteSample = async (id) => {
      await fetch('/v1/vision/samples/delete', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id })
      });
      loadSamples(false);
    };

    document.getElementById('samplesGameFilter').onchange = () => {
      lastDraftsRenderSig = '';
      lastSamplesRenderSig = '';
      loadSamples(false);
    };
    document.getElementById('saveFlywheelCfgBtn').onclick = async () => {
      const on = document.getElementById('fwAutoHarvestChk').checked;
      const cap = parseInt(document.getElementById('fwDailyCap').value, 10);
      const res = await fetch('/v1/vision/samples/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          auto_harvest_enabled: on,
          auto_teacher_label: on,
          use_dynamic_few_shot: document.getElementById('fwDynFewShotChk').checked,
          harvest_interval_sec: parseInt(document.getElementById('fwIntervalSec').value, 10) || 45,
          diversity_sim_threshold: parseFloat(document.getElementById('fwDivTh').value) || 0.88,
          auto_approve_threshold: parseFloat(document.getElementById('fwAutoApproveTh').value) || 0.90,
          daily_teacher_cap: Number.isFinite(cap) && cap >= 0 ? cap : 40,
          teacher_thinking_level: document.getElementById('fwThinkingLevel').value || 'MEDIUM',
          max_few_shot: parseInt(document.getElementById('fwMaxFewShot').value, 10) || 0,
        }),
      });
      const data = await res.json();
      document.getElementById('flywheelMsg').textContent = data.ok ? '✅ 已儲存多遊戲訓練飛輪設定！' : '⚠️ 儲存失敗';
      loadSamples(true);
    };

    // ---------- GEMINIPETBRIDGE LIVE DETECTOR ----------
    function renderBridgeTelemetry(data) {
      const badge = document.getElementById('bridgeLiveBadge');
      const chips = document.getElementById('bridgeLiveChips');
      const rawEl = document.getElementById('bridgeRawJson');
      if (!data) return;
      rawEl.textContent = JSON.stringify(data, null, 2);
      const t = data.telemetry;
      if (data.bridge_active && t && t.ok) {
        badge.className = 'badge b-ok';
        badge.textContent = `🟢 已連線 v${t.protocol_version || '?'} · HB #${t.heartbeat ?? 0}`;
      } else if (t && t.ok) {
        badge.className = 'badge b-trigger';
        badge.textContent = `🟡 快取資料 (${data.age_sec ?? '?'}s 前)`;
      } else {
        badge.className = 'badge b-blocked';
        const failStage = data.diag && data.diag.stage_failed ? ` · ${data.diag.stage_failed}` : '';
        badge.textContent = `🔴 未偵測到${failStage}`;
      }
      if (t && t.ok) {
        const p = t.player || {};
        const pet = t.pet || {};
        const tgt = t.target || {};
        const modeZh = t.group_count <= 1 ? '單人' : (t.group_count <= 5 ? '隊伍' : '團隊');
        const roleIcon = p.role === 'tank' ? '🛡️' : (p.role === 'healer' ? '💚' : '⚔️');
        const specTxt = [p.class_zh, p.spec_name].filter(Boolean).join('·');
        const rolePart = (specTxt || p.role_zh) ? `${roleIcon} 專精：${esc(specTxt || '-')}${p.role_zh ? ' (' + esc(p.role_zh) + ')' : ''}` : '';
        const list = [
          `<span>🗺️ 地區：${esc(t.zone_name || '(無)')}</span>`,
          `<span>👥 隊伍：${t.group_count}人 (${modeZh})</span>`,
          `<span>🧙 主人：${esc(p.name || '-')} Lv.${p.level ?? '?'} ｜ HP ${p.hp_pct ?? '?'}%</span>`,
        ];
        if (rolePart) list.push(`<span>${rolePart}</span>`);
        list.push(
          `<span>💧 ${esc(p.resource_label_zh || '資源')}：${p.resource_pct ?? '?'}%${p.resource_value ? ' (' + esc(p.resource_value) + ')' : ''}</span>`,
          `<span>⚔️ 戰鬥：${t.in_combat ? '戰鬥中' : '非戰鬥'}</span>`
        );
        if (pet.present) list.push(`<span>🐾 寵物：HP ${pet.hp_pct ?? '?'}% (${esc(pet.status || '-')})</span>`);
        if (tgt.exists) {
          let aggroBadge = '';
          if (t.group_count >= 2 && t.in_combat) {
            if (p.role === 'tank') {
              aggroBadge = tgt.tank_lost_aggro ? ' ⚠️甩仇恨/隊友OT' : (tgt.targeting_player ? ' 🛡️主坦扛怪穩' : '');
            } else if (tgt.targeting_player) {
              aggroBadge = ' ⚠️OT警告';
            }
          }
          list.push(`<span>🎯 目標：${esc(tgt.name || tgt.kind || '-')} (${tgt.hp_pct ?? '?'}%)${tgt.target_of_target ? ' → ' + esc(tgt.target_of_target) : ''}${aggroBadge}</span>`);
        }
        if (t.used_statusbar_fallback) list.push(`<span>🛡️ Secret-Value 原生血條解碼</span>`);
        if (t.mplus && t.mplus.active && t.mplus.level > 0) {
          const dPart = t.mplus.deaths > 0 ? ` · 死亡 ${t.mplus.deaths}` : '';
          list.push(`<span style="color:#ffd479;font-weight:600;">🔑 M+${esc(t.mplus.level)} ｜ ${esc(t.mplus.timer_display || '')}${dPart}</span>`);
        }
        if (t.loot_label_zh) list.push(`<span>🎁 掉落：${esc(t.loot_label_zh)}</span>`);
        chips.innerHTML = list.join('');
      } else {
        chips.innerHTML = `<span style="color:#ffd4d4;">${esc(data.note || '尚未讀到 GeminiPetBridge 數據')}</span>`;
      }
    }

    async function fetchBridgeTelemetry(forceRefresh) {
      try {
        const res = await fetch('/v1/vision/wow/telemetry' + (forceRefresh ? '?refresh=1' : ''));
        const data = await res.json();
        renderBridgeTelemetry(data);
        return data;
      } catch (err) {
        document.getElementById('bridgeTestStatusMsg').textContent = '⚠️ 請求失敗：' + err;
        return null;
      }
    }

    document.getElementById('bridgePollNowBtn').onclick = async () => {
      const msg = document.getElementById('bridgeTestStatusMsg');
      msg.textContent = '🔄 讀取中...';
      const data = await fetchBridgeTelemetry(false);
      msg.textContent = data && data.bridge_active
        ? '✅ 已即時讀到 GeminiPetBridge 數據！（' + new Date().toLocaleTimeString() + '）'
        : ('ℹ️ ' + ((data && data.note) || '完成'));
    };

    document.getElementById('bridgeDelayTestBtn').onclick = async () => {
      const msg = document.getElementById('bridgeTestStatusMsg');
      for (let i = 3; i > 0; i--) {
        msg.textContent = `⏱️ ${i} 秒後即時讀取左上角像素橋接，請立即 Alt+Tab 切換至 WoW...`;
        await new Promise(r => setTimeout(r, 1000));
      }
      msg.textContent = '🔌 正在解碼 WoW 畫面...';
      const data = await fetchBridgeTelemetry(true);
      if (data && data.bridge_active) {
        msg.textContent = '✅ 檢測成功！GeminiPetBridge 官方 API 直連正常！（' + new Date().toLocaleTimeString() + '）';
      } else {
        const stage = data && data.diag && data.diag.stage_failed ? ` (${data.diag.stage_failed})` : '';
        msg.textContent = `⚠️ 未命中${stage}：${(data && data.note) || '請確認 WoW 為前景並已啟用插件'}`;
      }
    };

    document.getElementById('refreshBtn').onclick = () => {
      lastLogsRenderSig = '';
      lastDraftsRenderSig = '';
      lastSamplesRenderSig = '';
      lastAtlasCandsRenderSig = '';
      lastPreviewLogKey = '';
      latestPreviewVer += 1;
      atlasCacheVer += 1;
      if (previewChk.checked) previewImg.src = '/v1/vision/latest-frame?v=' + latestPreviewVer;
      loadLogs();
    };
    document.getElementById('clearBtn').onclick = async () => { await fetch('/v1/vision/logs/clear', { method: 'POST' }); lastLogsRenderSig = ''; loadLogs(); };
    document.getElementById('reloadSamplesBtn').onclick = () => { lastDraftsRenderSig = ''; lastSamplesRenderSig = ''; loadSamples(true); };

    // ==================== Game Visual Atlas (Stage A) ====================
    const ATLAS_SLOT_META = {
      ACTIVE_CHAR: { zh: '目前操作角色頭像', color: '#50e678', mode: 'atlas' },
      SQUAD_1:     { zh: '隊伍格 1', color: '#4bd7f5', mode: 'atlas' },
      SQUAD_2:     { zh: '隊伍格 2', color: '#4b9bff', mode: 'atlas' },
      SQUAD_3:     { zh: '隊伍格 3', color: '#9b7bff', mode: 'atlas' },
      SQUAD_4:     { zh: '隊伍格 4', color: '#c882eb', mode: 'atlas' },
      BOSS:        { zh: 'Boss 血條區(支援1~4隻)', color: '#ff5f5f', mode: 'atlas+ocr' },
      BOSS_2:      { zh: 'Boss 2 獨立血條(選填)', color: '#ff7b54', mode: 'atlas+ocr' },
      BOSS_3:      { zh: 'Boss 3 獨立血條(選填)', color: '#ff9654', mode: 'atlas+ocr' },
      BOSS_4:      { zh: 'Boss 4 獨立血條(選填)', color: '#ffb254', mode: 'atlas+ocr' },
      ZONE:        { zh: '區域/任務文字', color: '#ffaf46', mode: 'ocr' },
      DIALOG:      { zh: '對話角色/台詞', color: '#f5eb46', mode: 'ocr' },
      CROP_ONLY:   { zh: '✂️ 自由框選截圖存圖鑑（不改ROI）', color: '#ff82c4', mode: 'crop' }
    };

    let atlasProfiles = [];
    let currentAtlasProfile = null;
    let atlasActiveSlot = 'ACTIVE_CHAR';
    let atlasFrameId = '';
    let atlasImgObj = null;
    let atlasDragging = false;
    let atlasDragStart = null;
    let atlasDragCurrent = null;
    let atlasCustomCropBox = null;

    function getAtlasCropTargetBox() {
      if (atlasActiveSlot === 'CROP_ONLY') return atlasCustomCropBox;
      if (currentAtlasProfile && currentAtlasProfile.rois && currentAtlasProfile.rois[atlasActiveSlot]) {
        return currentAtlasProfile.rois[atlasActiveSlot];
      }
      return atlasCustomCropBox;
    }

    function updateAtlasCropBoxLabel() {
      const el = document.getElementById('atlasCropBoxInfo');
      if (!el) return;
      const box = getAtlasCropTargetBox();
      if (!atlasFrameId) {
        el.textContent = '尚未擷取遊戲畫面（請先點上方「⏱️ 3 秒後擷取」或「📸 立即擷取」）。';
      } else if (!box) {
        el.textContent = `已擷取畫面，請於截圖上拖曳框選「${(ATLAS_SLOT_META[atlasActiveSlot] || {}).zh || atlasActiveSlot}」。`;
      } else {
        const srcName = atlasActiveSlot === 'CROP_ONLY' ? '自由框選' : `ROI [${atlasActiveSlot}]`;
        el.textContent = `✅ 準備裁切來源：${srcName} · 座標 [${box.join(', ')}]（填好名稱按「📥 裁切並存入圖鑑」）`;
      }
    }

    function renderAtlasSlotButtons() {
      const wrap = document.getElementById('atlasSlotBtns');
      if (!wrap) return;
      const rois = (currentAtlasProfile && currentAtlasProfile.rois) || {};
      wrap.innerHTML = Object.entries(ATLAS_SLOT_META).map(([slot, m]) => {
        const has = slot !== 'CROP_ONLY' && Boolean(rois[slot]);
        const isAct = slot === atlasActiveSlot;
        return `<button type="button" class="slot-btn ${isAct ? 'active' : ''} ${has ? 'has-box' : ''}" data-aslot="${slot}" style="border-left:4px solid ${m.color};">${esc(slot)} · ${esc(m.zh)}${has ? ' ✓' : ''}</button>`;
      }).join('');
      wrap.querySelectorAll('.slot-btn').forEach(b => {
        b.onclick = () => {
          atlasActiveSlot = b.dataset.aslot;
          renderAtlasSlotButtons();
          drawAtlasCanvas();
          updateAtlasCropBoxLabel();
        };
      });
      const hint = document.getElementById('atlasActiveSlotHint');
      if (hint) {
        const m = ATLAS_SLOT_META[atlasActiveSlot] || { zh: atlasActiveSlot, mode: 'atlas' };
        hint.textContent = atlasActiveSlot === 'CROP_ONLY'
          ? '自由框選模式：於截圖上拖曳框選任何角色／怪物／物件區域，即可直接存入圖鑑（不會改動現有 ROI）。'
          : `目前校準槽位：[${atlasActiveSlot}] ${m.zh}（模式：${m.mode}）— 拖曳截圖即可框選。`;
      }
    }

    function drawAtlasCanvas() {
      const canvas = document.getElementById('atlasCanvas');
      if (!canvas) return;
      const c = canvas.getContext('2d');
      c.clearRect(0, 0, canvas.width, canvas.height);
      if (atlasImgObj) {
        c.drawImage(atlasImgObj, 0, 0, canvas.width, canvas.height);
      } else {
        c.fillStyle = '#0a0d16';
        c.fillRect(0, 0, canvas.width, canvas.height);
        c.fillStyle = '#7c8aa6';
        c.font = '15px sans-serif';
        c.fillText('請先點擊上方「⏱️ 3 秒後擷取（切入遊戲用）」或「📸 立即擷取」', 170, canvas.height / 2);
      }

      const rois = (currentAtlasProfile && currentAtlasProfile.rois) || {};
      for (const [slot, box] of Object.entries(rois)) {
        if (!Array.isArray(box) || box.length !== 4) continue;
        const m = ATLAS_SLOT_META[slot] || { color: '#7c6ff7', zh: slot };
        const x1 = box[0] * canvas.width / 1000;
        const y1 = box[1] * canvas.height / 1000;
        const w = (box[2] - box[0]) * canvas.width / 1000;
        const h = (box[3] - box[1]) * canvas.height / 1000;
        c.strokeStyle = m.color;
        c.lineWidth = slot === atlasActiveSlot ? 3 : 2;
        c.strokeRect(x1, y1, w, h);
        c.fillStyle = m.color;
        c.fillRect(x1, Math.max(0, y1 - 18), Math.max(70, slot.length * 9 + 14), 18);
        c.fillStyle = '#0c0e14';
        c.font = 'bold 12px sans-serif';
        c.fillText(slot, x1 + 5, Math.max(13, y1 - 5));
      }

      if (atlasActiveSlot === 'CROP_ONLY' && atlasCustomCropBox) {
        const b = atlasCustomCropBox;
        const x1 = b[0] * canvas.width / 1000;
        const y1 = b[1] * canvas.height / 1000;
        const w = (b[2] - b[0]) * canvas.width / 1000;
        const h = (b[3] - b[1]) * canvas.height / 1000;
        c.strokeStyle = '#ff82c4';
        c.lineWidth = 2.5;
        c.setLineDash([6, 4]);
        c.strokeRect(x1, y1, w, h);
        c.setLineDash([]);
      }

      if (atlasDragging && atlasDragStart && atlasDragCurrent) {
        const x = Math.min(atlasDragStart.x, atlasDragCurrent.x);
        const y = Math.min(atlasDragStart.y, atlasDragCurrent.y);
        const w = Math.abs(atlasDragCurrent.x - atlasDragStart.x);
        const h = Math.abs(atlasDragCurrent.y - atlasDragStart.y);
        c.strokeStyle = '#ffffff';
        c.lineWidth = 2;
        c.setLineDash([5, 4]);
        c.strokeRect(x, y, w, h);
        c.setLineDash([]);
      }
    }

    function atlasCanvasPos(e) {
      const canvas = document.getElementById('atlasCanvas');
      const r = canvas.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(canvas.width, (e.clientX - r.left) * (canvas.width / r.width))),
        y: Math.max(0, Math.min(canvas.height, (e.clientY - r.top) * (canvas.height / r.height))),
      };
    }

    const atlasCanvasEl = document.getElementById('atlasCanvas');
    if (atlasCanvasEl) {
      atlasCanvasEl.addEventListener('mousedown', e => {
        if (!atlasImgObj) return;
        atlasDragging = true;
        atlasDragStart = atlasCanvasPos(e);
        atlasDragCurrent = atlasDragStart;
        drawAtlasCanvas();
      });
      atlasCanvasEl.addEventListener('mousemove', e => {
        if (!atlasDragging) return;
        atlasDragCurrent = atlasCanvasPos(e);
        drawAtlasCanvas();
      });
      window.addEventListener('mouseup', () => {
        if (!atlasDragging) return;
        atlasDragging = false;
        if (atlasDragStart && atlasDragCurrent) {
          const x1 = Math.round(Math.min(atlasDragStart.x, atlasDragCurrent.x) * 1000 / atlasCanvasEl.width);
          const y1 = Math.round(Math.min(atlasDragStart.y, atlasDragCurrent.y) * 1000 / atlasCanvasEl.height);
          const x2 = Math.round(Math.max(atlasDragStart.x, atlasDragCurrent.x) * 1000 / atlasCanvasEl.width);
          const y2 = Math.round(Math.max(atlasDragStart.y, atlasDragCurrent.y) * 1000 / atlasCanvasEl.height);
          if (x2 - x1 >= 8 && y2 - y1 >= 8) {
            if (atlasActiveSlot === 'CROP_ONLY') {
              atlasCustomCropBox = [x1, y1, x2, y2];
            } else if (currentAtlasProfile) {
              if (!currentAtlasProfile.rois) currentAtlasProfile.rois = {};
              currentAtlasProfile.rois[atlasActiveSlot] = [x1, y1, x2, y2];
            }
            renderAtlasSlotButtons();
            updateAtlasCropBoxLabel();
          }
        }
        atlasDragStart = null;
        atlasDragCurrent = null;
        drawAtlasCanvas();
      });
    }

    function syncAtlasProfileInputs() {
      const p = currentAtlasProfile;
      if (!p) return;
      document.getElementById('atlasDispName').value = p.display_name || '';
      document.getElementById('atlasProcs').value = (p.match_process || []).join(', ');
      document.getElementById('atlasTitles').value = (p.match_title || []).join(', ');
      document.getElementById('atlasThreshold').value = String(p.match_threshold ?? 0.68);
      document.getElementById('atlasAutoEnrollTh').value = String(p.auto_enroll_threshold ?? 0.85);
      document.getElementById('atlasDailyCap').value = String(p.daily_cloud_cap ?? 150);
      document.getElementById('atlasEnabledChk').checked = p.enabled !== false;
      document.getElementById('atlasAutoLearnChk').checked = p.auto_learn !== false;
      renderAtlasSlotButtons();
      drawAtlasCanvas();
      updateAtlasCropBoxLabel();
    }

    async function loadAtlasProfiles(preferredId) {
      try {
        const res = await fetch('/v1/vision/atlas/profiles');
        const data = await res.json();
        atlasProfiles = data.profiles || [];
        const sel = document.getElementById('atlasGameSelect');
        const wantId = preferredId || (currentAtlasProfile && currentAtlasProfile.id) || (atlasProfiles[0] && atlasProfiles[0].id) || 'nte';
        sel.innerHTML = atlasProfiles.map(p =>
          `<option value="${esc(p.id)}">${esc(p.display_name)} (${p.entity_count || 0} 物件 / ${p.image_count || 0} 圖)</option>`
        ).join('');
        currentAtlasProfile = atlasProfiles.find(p => p.id === wantId) || atlasProfiles[0] || null;
        if (currentAtlasProfile) {
          sel.value = currentAtlasProfile.id;
          syncAtlasProfileInputs();
          await loadAtlasEntries(currentAtlasProfile.id);
          await loadAtlasCandidates(currentAtlasProfile.id);
        }
      } catch (err) {
        document.getElementById('atlasProfileMsg').textContent = '⚠️ 載入遊戲圖鑑失敗：' + err;
      }
    }

    async function loadAtlasCandidates(gameId) {
      if (!gameId) return;
      try {
        const res = await fetch('/v1/vision/atlas/candidates?game_id=' + encodeURIComponent(gameId));
        const data = await res.json();
        const cands = data.pending_candidates || [];
        document.getElementById('atlasCandCount').textContent = `(${cands.length})`;
        const rawCap = currentAtlasProfile && typeof currentAtlasProfile.daily_cloud_cap === 'number'
          ? currentAtlasProfile.daily_cloud_cap
          : 150;
        const capLabel = rawCap === 0 ? '不限' : String(rawCap);
        const backendTag = data.backend === 'dinov2_small+cv_elliptical' ? '🧠 DINOv2-small + OpenCV' : '📐 OpenCV';
        document.getElementById('atlasAutoMeta').textContent =
          `${backendTag} ｜ 今日雲端：${data.daily_cloud_used || 0}/${capLabel} ｜ 排隊中：${data.pending_jobs || 0} ｜ 處理中：${data.inflight_jobs || 0}`;

        const pList = document.getElementById('atlasPendingList');
        const candsSig = gameId + '|' + JSON.stringify(cands.map(c => [c.id, c.name, c.confidence, c.lore, c.image]));
        if (candsSig !== lastAtlasCandsRenderSig && !isUserInteractingInside(pList)) {
          lastAtlasCandsRenderSig = candsSig;
          if (!cands.length) {
            pList.innerHTML = '<div class="meta">暫無低信心待確認項目（≥85% 信心度將自動入庫；遊玩時遇到新角色會於背景自動學習）。</div>';
          } else {
            pList.innerHTML = cands.map(c => {
              const pct = Math.round((c.confidence || 0) * 100);
              const imgHtml = c.image
                ? `<img src="/v1/vision/atlas/pending-image/${encodeURIComponent(gameId)}/${encodeURIComponent(c.image)}?v=${encodeURIComponent(c.created_at || c.id)}" alt="${esc(c.name || '待確認候選角色截圖')}" style="width:52px;height:52px;object-fit:cover;border-radius:6px;border:1px solid #48547a;" />`
                : '';
              return `<div class="card" style="padding:8px;border-color:#6b5c2c;background:rgba(245,196,81,0.06);">
                <div class="row" style="align-items:flex-start;gap:10px;">
                  ${imgHtml}
                  <div style="flex:1;min-width:0;">
                    <div class="row" style="justify-content:space-between;">
                      <strong>[${esc(c.slot)}] ${esc(c.name)} <span class="badge b-trigger" style="margin-left:4px;">${pct}%</span></strong>
                      <div class="row">
                        <button type="button" class="primary" style="font-size:11px;padding:3px 8px;" data-action="approve-atlas-cand" data-game-id="${esc(gameId)}" data-id="${esc(c.id)}">✅ 確認入庫</button>
                        <button type="button" class="danger" style="font-size:11px;padding:3px 7px;" data-action="dismiss-atlas-cand" data-game-id="${esc(gameId)}" data-id="${esc(c.id)}" aria-label="捨棄候選項目 ${esc(c.name || '')}">✕</button>
                      </div>
                    </div>
                    <div class="field-row" style="margin-top:5px;grid-template-columns:0.8fr 1.4fr;">
                      <input type="text" id="candName_${esc(c.id)}" aria-label="${esc((c.name || '候選') + ' 名稱')}" value="${esc(c.name)}" placeholder="名稱" style="font-size:11.5px;padding:4px 6px;" />
                      <input type="text" id="candLore_${esc(c.id)}" aria-label="${esc((c.name || '候選') + ' 知識卡')}" value="${esc(c.lore || '')}" placeholder="知識卡" style="font-size:11.5px;padding:4px 6px;" />
                    </div>
                    ${c.reason ? `<div class="meta" style="margin-top:3px;">依據：${esc(c.reason)}</div>` : ''}
                  </div>
                </div>
              </div>`;
            }).join('');
          }
        }

        const evBox = document.getElementById('atlasAutoEvents');
        const evs = data.recent_events || [];
        evBox.innerHTML = evs.length
          ? evs.slice(0, 8).map(e => `<div class="meta" style="font-size:11.5px;color:#b8c7ea;">[${esc(e.ts)}] ${esc(e.detail || e.status)}</div>`).join('')
          : '';
      } catch (_err) {}
    }

    window.approveAtlasCand = async function(gameId, candId) {
      const nameEl = document.getElementById('candName_' + candId);
      const loreEl = document.getElementById('candLore_' + candId);
      await fetch('/v1/vision/atlas/candidates/approve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          game_id: gameId,
          candidate_id: candId,
          overrides: {
            name: nameEl ? nameEl.value.trim() : undefined,
            lore: loreEl ? loreEl.value.trim() : undefined,
          },
        }),
      });
      atlasCacheVer += 1;
      await loadAtlasProfiles(gameId);
    };

    window.dismissAtlasCand = async function(gameId, candId) {
      await fetch('/v1/vision/atlas/candidates/dismiss', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: gameId, candidate_id: candId }),
      });
      await loadAtlasCandidates(gameId);
    };

    async function loadAtlasEntries(gameId) {
      if (!gameId) return;
      try {
        const res = await fetch('/v1/vision/atlas/entries?game_id=' + encodeURIComponent(gameId));
        const data = await res.json();
        const list = data.entries || [];
        atlasEntriesById = new Map(list.map(ent => [String(ent.id), ent]));
        document.getElementById('atlasEntCount').textContent = `(${list.length})`;
        const box = document.getElementById('atlasEntriesList');
        if (!list.length) {
          box.innerHTML = '<div class="empty">此遊戲尚未登錄角色或物件圖鑑。請擷取遊戲畫面並從左側裁切角色頭像存入！</div>';
          return;
        }
        box.innerHTML = list.map(ent => {
          const isBossThumb = ent.category === 'boss';
          const thumbStyle = isBossThumb
            ? 'width:136px;height:44px;object-fit:contain;background:#0a0d16;border-radius:6px;border:1px solid #4d3640;'
            : 'width:54px;height:54px;object-fit:cover;border-radius:6px;border:1px solid #354166;';
          const imgVer = encodeURIComponent((ent.created_at || '') + '_' + atlasCacheVer);
          const thumbs = (ent.images || []).map(img => `
            <div style="position:relative;display:inline-block;">
              <img src="/v1/vision/atlas/image/${encodeURIComponent(gameId)}/${encodeURIComponent(img)}?v=${imgVer}" alt="${esc((ent.name || '圖鑑項目') + ' 參考圖')}" style="${thumbStyle}" />
              <button type="button" title="刪除此參考圖" aria-label="刪除 ${esc(ent.name || '圖鑑項目')} 的參考圖" data-action="delete-atlas-entity" data-game-id="${esc(gameId)}" data-id="${esc(ent.id)}" data-image="${esc(img)}" style="position:absolute;top:-5px;right:-5px;padding:0 4px;font-size:10px;line-height:14px;border-radius:999px;background:#3a1922;border-color:#ff7675;color:#ffd0d0;">×</button>
            </div>
          `).join('');
          return `<div class="card" style="padding:10px;">
            <div class="row" style="justify-content:space-between;">
              <div>
                <strong style="font-size:14px;color:#fff;">${esc(ent.name)}</strong>
                <span class="badge b-wow" style="margin-left:6px;">${esc(ent.category)}</span>
                ${(ent.aliases || []).length ? `<span class="meta" style="margin-left:6px;">別名：${esc(ent.aliases.join(' / '))}</span>` : ''}
              </div>
              <div class="row">
                <button type="button" style="font-size:11px;padding:3px 7px;" data-action="prefill-atlas-entity" data-id="${esc(ent.id)}">✏️ 編輯 / 加圖</button>
                <button type="button" class="danger" style="font-size:11px;padding:3px 7px;" data-action="delete-atlas-entity" data-game-id="${esc(gameId)}" data-id="${esc(ent.id)}" data-image="" aria-label="刪除 ${esc(ent.name || '圖鑑項目')}">🗑️</button>
              </div>
            </div>
            ${ent.lore ? `<div class="meta" style="margin-top:4px;color:#cfd9f5;">📖 ${esc(ent.lore)}</div>` : ''}
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">${thumbs || '<span class="meta">（純文字/OCR 詞條，無參考圖）</span>'}</div>
          </div>`;
        }).join('');
      } catch (err) {
        document.getElementById('atlasEntriesList').innerHTML = `<div class="empty">載入失敗：${esc(err)}</div>`;
      }
    }

    window.prefillAtlasEntity = function(ent) {
      if (!ent) return;
      document.getElementById('atlasEntName').value = ent.name || '';
      document.getElementById('atlasEntCategory').value = ent.category || 'character';
      document.getElementById('atlasEntAliases').value = (ent.aliases || []).join(', ');
      document.getElementById('atlasEntTags').value = (ent.tags || []).join(', ');
      document.getElementById('atlasEntLore').value = ent.lore || '';
      document.getElementById('atlasSaveEntMsg').textContent = `✏️ 已載入「${ent.name}」，可直接新增多一張角度參考圖或修改知識卡！`;
    };

    window.deleteAtlasEntity = async function(gameId, entityId, imgName) {
      await fetch('/v1/vision/atlas/entries/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: gameId, entity_id: entityId, image_name: imgName || '' }),
      });
      atlasCacheVer += 1;
      await loadAtlasProfiles(gameId);
    };

    function renderAtlasTestResult(res) {
      const box = document.getElementById('atlasTestResult');
      const timing = document.getElementById('atlasTestTiming');
      if (!res || !res.ok) {
        box.innerHTML = `<span style="color:#ff9494;">⚠️ ${esc((res && res.error) || '測試失敗')}</span>`;
        return;
      }
      timing.textContent = `${res.elapsed_ms ?? 0} ms` + (res.ocr_ms ? ` (含 OCR ${res.ocr_ms}ms)` : '');
      const rows = (res.roi_matches || []).map(m => {
        const pct = Math.round((m.score || 0) * 100);
        const hitTxt = m.matched
          ? `<span style="color:#7ef5b5;font-weight:700;">✅ ${esc(m.name)} (${pct}% · ${esc(m.source)})</span>`
          : (m.best_candidate ? `<span style="color:#ffd479;">未達門檻（最接近：${esc(m.best_candidate)} ${pct}%）</span>` : '<span class="meta">未命中</span>');
        const ocrPart = m.ocr_text ? `<div class="meta" style="color:#9de8ff;">OCR：${esc(m.ocr_text)}</div>` : '';
        return `<div style="padding:6px 8px;border-radius:6px;background:#0e1220;border:1px solid #262f4b;margin-bottom:6px;">
          <div class="row" style="justify-content:space-between;"><strong>[${esc(m.slot)}]</strong> ${hitTxt}</div>
          ${ocrPart}
        </div>`;
      }).join('');
      const promptHtml = res.prompt_block
        ? `<div class="ev" style="margin-top:8px;white-space:pre-wrap;font-size:11.5px;">${esc(res.prompt_block)}</div>`
        : '<div class="meta" style="margin-top:6px;">（目前未有命中項目可注入 VLM Prompt；請先標定 ROI 並存入角色參考圖）</div>';
      box.innerHTML = (rows || '<div class="meta">尚未標定任何 ROI。</div>') + promptHtml;
    }

    async function captureAtlasCalFrame(delaySec) {
      const info = document.getElementById('atlasCaptureInfo');
      if (delaySec > 0) {
        for (let i = delaySec; i > 0; i--) {
          info.textContent = `⏱️ ${i} 秒後擷取遊戲畫面，請立即 Alt+Tab 切換至遊戲...`;
          await new Promise(r => setTimeout(r, 1000));
        }
      }
      info.textContent = '📸 擷取遊戲畫面中...';
      try {
        const res = await fetch('/v1/vision/atlas/capture-cal', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ game_id: currentAtlasProfile ? currentAtlasProfile.id : '' }),
        });
        const data = await res.json();
        if (!data.ok) {
          info.textContent = '⚠️ 擷取失敗：' + (data.reason || data.error || 'unknown');
          return;
        }
        atlasFrameId = data.frame_id;
        info.textContent = `✅ 已擷取：${data.app_title || data.process_name} (${data.width}x${data.height}) ｜ 可直接拖曳框選 ROI 或裁切頭像！`;
        const img = new Image();
        img.onload = () => {
          atlasImgObj = img;
          const canvas = document.getElementById('atlasCanvas');
          canvas.width = 960;
          canvas.height = Math.round(960 * img.naturalHeight / Math.max(1, img.naturalWidth));
          drawAtlasCanvas();
          updateAtlasCropBoxLabel();
        };
        img.src = '/v1/vision/frame/' + encodeURIComponent(atlasFrameId) + '?raw=1&v=' + encodeURIComponent(atlasFrameId);
        if (data.atlas_result) {
          renderAtlasTestResult(data.atlas_result);
        }
      } catch (err) {
        info.textContent = '⚠️ 擷取請求錯誤：' + err;
      }
    }

    document.getElementById('atlasGameSelect').onchange = async e => {
      const gid = e.target.value;
      currentAtlasProfile = atlasProfiles.find(p => p.id === gid) || null;
      syncAtlasProfileInputs();
      await loadAtlasEntries(gid);
      await loadAtlasCandidates(gid);
    };

    const newGameModal = document.getElementById('newGameModal');
    const teacherHintModal = document.getElementById('teacherHintModal');

    document.getElementById('atlasNewGameBtn').onclick = () => {
      document.getElementById('ngNameInput').value = '';
      document.getElementById('ngIdInput').value = 'game_' + Date.now().toString().slice(-4);
      document.getElementById('ngProcInput').value = '';
      document.getElementById('ngErrorMsg').textContent = '';
      openModal(newGameModal, document.getElementById('ngNameInput'));
    };

    document.getElementById('closeNewGameBtn').onclick = () => closeModal(newGameModal);
    document.getElementById('cancelNewGameBtn').onclick = () => closeModal(newGameModal);
    document.getElementById('newGameForm').addEventListener('submit', async e => {
      e.preventDefault();
      const rawName = document.getElementById('ngNameInput').value.trim();
      const rawId = document.getElementById('ngIdInput').value.trim();
      const rawProc = document.getElementById('ngProcInput').value.trim();
      const errEl = document.getElementById('ngErrorMsg');
      if (!rawName) {
        errEl.textContent = '請輸入遊戲名稱。';
        document.getElementById('ngNameInput').focus();
        return;
      }
      if (!rawId || !/^[a-zA-Z0-9_-]+$/.test(rawId)) {
        errEl.textContent = '英文代碼僅能包含英文字母、數字、底線或連字號。';
        document.getElementById('ngIdInput').focus();
        return;
      }
      errEl.textContent = '';
      try {
        const res = await fetch('/v1/vision/atlas/profile', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            id: rawId,
            display_name: rawName,
            match_process: rawProc ? rawProc.split(',').map(s => s.trim()).filter(Boolean) : [],
            match_title: [rawName],
            match_threshold: 0.68,
            enabled: true,
            rois: {},
          }),
        });
        const data = await res.json();
        if (data.ok && data.profile) {
          closeModal(newGameModal);
          const msg = `✅ 已新增遊戲設定檔：${data.profile.display_name}`;
          document.getElementById('atlasProfileMsg').textContent = msg;
          showToast(msg, 'ok');
          await loadAtlasProfiles(data.profile.id);
        } else {
          errEl.textContent = '新增失敗：' + ((data && data.error) || 'unknown');
        }
      } catch (err) {
        errEl.textContent = '請求錯誤：' + err;
      }
    });

    document.getElementById('closeTeacherHintBtn').onclick = cancelTeacherHintModal;
    document.getElementById('cancelTeacherHintBtn').onclick = cancelTeacherHintModal;
    document.getElementById('teacherHintForm').addEventListener('submit', e => {
      e.preventDefault();
      const val = document.getElementById('teacherHintInput').value;
      const resolver = teacherHintResolve;
      teacherHintResolve = null;
      closeModal(teacherHintModal);
      if (resolver) resolver(val);
    });

    // Global modal backdrop click & Escape close
    [correctModal, newGameModal, teacherHintModal].forEach(modalEl => {
      if (!modalEl) return;
      modalEl.addEventListener('click', e => {
        if (e.target !== modalEl) return;
        if (modalEl === teacherHintModal) cancelTeacherHintModal();
        else closeModal(modalEl);
      });
    });
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return;
      if (!openModalStack.length) return;
      const top = openModalStack[openModalStack.length - 1].modalEl;
      if (top === teacherHintModal) cancelTeacherHintModal();
      else closeModal(top);
    });

    // Delegated click handler for all static & dynamic data-action buttons
    document.addEventListener('click', e => {
      const btn = e.target.closest('[data-action]');
      if (!btn) return;
      const action = btn.dataset.action;
      switch (action) {
        case 'switch-tab':
          switchDebugTab(btn.dataset.tabTarget || 'logs', btn.dataset.scrollId || '');
          break;
        case 'toggle-stream-runtime':
          toggleStreamRuntimeQuick();
          break;
        case 'run-quick-test':
          runQuickTestOnce();
          break;
        case 'apply-stream-preset':
          applyStreamPreset(btn.dataset.preset || '');
          break;
        case 'hide-element': {
          const target = document.getElementById(btn.dataset.targetId || '');
          if (target) target.style.display = 'none';
          break;
        }
        case 'send-frame-teacher': {
          const idx = Number(btn.dataset.idx);
          if (Number.isInteger(idx) && idx >= 0) sendFrameToTeacher(idx);
          break;
        }
        case 'open-correct-modal': {
          const idx = Number(btn.dataset.idx);
          if (Number.isInteger(idx) && idx >= 0) openCorrectModal(idx);
          break;
        }
        case 'remove-char': {
          const idx = Number(btn.dataset.idx);
          if (Number.isInteger(idx) && idx >= 0) removeChar(idx);
          break;
        }
        case 'clear-single-roi':
          if (btn.dataset.slot) clearSingleRoi(btn.dataset.slot);
          break;
        case 'relabel-teacher':
          relabelWithTeacher(btn.dataset.id || '', btn.dataset.isDraft === 'true');
          break;
        case 'approve-draft-sample':
          approveDraftSample(btn.dataset.id || '');
          break;
        case 'dismiss-draft-sample':
          dismissDraftSample(btn.dataset.id || '');
          break;
        case 'compare-thinking-sample':
          compareThinkingSample(btn.dataset.id || '');
          break;
        case 'toggle-pin-sample':
          togglePinSample(btn.dataset.id || '', btn.dataset.pinned === 'true');
          break;
        case 'delete-sample':
          deleteSample(btn.dataset.id || '');
          break;
        case 'approve-atlas-cand':
          approveAtlasCand(btn.dataset.gameId || '', btn.dataset.id || '');
          break;
        case 'dismiss-atlas-cand':
          dismissAtlasCand(btn.dataset.gameId || '', btn.dataset.id || '');
          break;
        case 'prefill-atlas-entity': {
          const ent = atlasEntriesById.get(btn.dataset.id || '');
          if (ent) prefillAtlasEntity(ent);
          break;
        }
        case 'delete-atlas-entity':
          deleteAtlasEntity(btn.dataset.gameId || '', btn.dataset.id || '', btn.dataset.image || '');
          break;
        default:
          break;
      }
    });

    document.getElementById('atlasSaveProfileBtn').onclick = async () => {
      if (!currentAtlasProfile) return;
      const parsedCap = parseInt(document.getElementById('atlasDailyCap').value, 10);
      const payload = {
        ...currentAtlasProfile,
        display_name: document.getElementById('atlasDispName').value.trim() || currentAtlasProfile.id,
        match_process: document.getElementById('atlasProcs').value.split(',').map(s => s.trim()).filter(Boolean),
        match_title: document.getElementById('atlasTitles').value.split(',').map(s => s.trim()).filter(Boolean),
        match_threshold: parseFloat(document.getElementById('atlasThreshold').value) || 0.68,
        auto_enroll_threshold: parseFloat(document.getElementById('atlasAutoEnrollTh').value) || 0.85,
        daily_cloud_cap: Number.isFinite(parsedCap) && parsedCap >= 0 ? parsedCap : 150,
        enabled: document.getElementById('atlasEnabledChk').checked,
        auto_learn: document.getElementById('atlasAutoLearnChk').checked,
      };
      const res = await fetch('/v1/vision/atlas/profile', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.ok) {
        document.getElementById('atlasProfileMsg').textContent = '✅ 已儲存遊戲設定檔與 ROI（自動熱重載生效）！';
        await loadAtlasProfiles(data.profile.id);
      }
    };

    document.getElementById('atlasClearSlotBtn').onclick = () => {
      if (atlasActiveSlot === 'CROP_ONLY') {
        atlasCustomCropBox = null;
      } else if (currentAtlasProfile && currentAtlasProfile.rois) {
        delete currentAtlasProfile.rois[atlasActiveSlot];
      }
      renderAtlasSlotButtons();
      drawAtlasCanvas();
      updateAtlasCropBoxLabel();
    };

    document.getElementById('atlasCaptureDelayBtn').onclick = () => captureAtlasCalFrame(3);
    document.getElementById('atlasCaptureNowBtn').onclick = () => captureAtlasCalFrame(0);
    document.getElementById('atlasAutoCalBtn').onclick = async () => {
      if (!currentAtlasProfile || !atlasFrameId) {
        document.getElementById('atlasProfileMsg').textContent = '⚠️ 請先點「⏱️ 3 秒後擷取」或「📸 立即擷取」取得一張遊戲畫面';
        return;
      }
      const msg = document.getElementById('atlasProfileMsg');
      msg.textContent = '🤖 已派發雲端 Gemini Vision 自動框選 HUD 任務，請稍候數秒（需保持桌寵開啟）...';
      const res = await fetch('/v1/vision/atlas/trigger-auto-cal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: currentAtlasProfile.id, frame_id: atlasFrameId }),
      });
      const data = await res.json();
      if (!data.ok) {
        msg.textContent = '⚠️ 觸發失敗：' + (data.error || 'unknown');
        return;
      }
      await loadAtlasCandidates(currentAtlasProfile.id);
      setTimeout(() => loadAtlasProfiles(currentAtlasProfile.id), 6500);
    };
    document.getElementById('atlasReloadBtn').onclick = () => {
      atlasCacheVer += 1;
      loadAtlasProfiles(currentAtlasProfile ? currentAtlasProfile.id : '');
    };

    document.getElementById('atlasAddEntBtn').onclick = async () => {
      if (!currentAtlasProfile) return;
      const name = document.getElementById('atlasEntName').value.trim();
      const msg = document.getElementById('atlasSaveEntMsg');
      if (!name) {
        msg.textContent = '⚠️ 請填寫角色／物件名稱';
        return;
      }
      const box = getAtlasCropTargetBox();
      const payload = {
        game_id: currentAtlasProfile.id,
        name,
        category: document.getElementById('atlasEntCategory').value,
        aliases: document.getElementById('atlasEntAliases').value,
        tags: document.getElementById('atlasEntTags').value,
        lore: document.getElementById('atlasEntLore').value.trim(),
        frame_id: atlasFrameId || '',
        box: box || null,
        roi_slot: atlasActiveSlot !== 'CROP_ONLY' ? atlasActiveSlot : '',
      };
      msg.textContent = '⏳ 寫入圖鑑中...';
      const res = await fetch('/v1/vision/atlas/entries', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (data.ok) {
        atlasCacheVer += 1;
        msg.textContent = `✅ 已存入「${data.entity.name}」（目前共 ${(data.entity.images || []).length} 張參考圖）！`;
        await loadAtlasProfiles(currentAtlasProfile.id);
      } else {
        msg.textContent = '⚠️ 失敗：' + (data.error || 'unknown');
      }
    };

    document.getElementById('atlasTestMatchBtn').onclick = async () => {
      if (!currentAtlasProfile || !atlasFrameId) {
        renderAtlasTestResult({ ok: false, error: '請先擷取遊戲畫面' });
        return;
      }
      // Save latest ROI edits first so test-match uses what is drawn on canvas
      await document.getElementById('atlasSaveProfileBtn').onclick();
      const res = await fetch('/v1/vision/atlas/test-match', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ game_id: currentAtlasProfile.id, frame_id: atlasFrameId }),
      });
      const data = await res.json();
      renderAtlasTestResult(data);
    };

    renderSlotButtons();
    renderAtlasSlotButtons();
    loadLogs();

    function shouldPollLogsTab(tab) {
      return tab === 'logs' || tab === 'stream' || tab === 'game-atlas' || tab === 'wow-samples';
    }

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) return;
      const tab = getActiveTab();
      if (autoChk.checked && shouldPollLogsTab(tab)) loadLogs();
      if (tab === 'wow-cal') {
        const bChk = document.getElementById('bridgeAutoChk');
        if (bChk && bChk.checked) fetchBridgeTelemetry(false);
      }
    });

    setInterval(() => {
      if (document.hidden || !autoChk.checked) return;
      if (shouldPollLogsTab(getActiveTab())) loadLogs();
    }, 2000);
    setInterval(() => {
      if (document.hidden || getActiveTab() !== 'wow-cal') return;
      const bChk = document.getElementById('bridgeAutoChk');
      if (bChk && bChk.checked) fetchBridgeTelemetry(false);
    }, 2000);
  </script>
</body>
</html>
"""
