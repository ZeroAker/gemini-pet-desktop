from __future__ import annotations

DEBUG_HTML = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Local GPU Vision Workbench — WoW 特化工作台</title>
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
  </style>
</head>
<body>
  <div class="top">
    <div>
      <div class="title">👁️ Local GPU Vision Workbench — 觀察日誌 & 魔獸世界 (WoW) 視覺訓練台</div>
      <div class="meta" id="statusLine">載入狀態中...</div>
    </div>
    <div class="actions">
      <label class="meta"><input type="checkbox" id="previewChk" /> 顯示最新一幀（純 RAM）</label>
      <label class="meta"><input type="checkbox" id="autoChk" checked /> 每 2 秒自動刷新</label>
      <button id="refreshBtn">立即刷新</button>
      <button id="clearBtn">清空紀錄</button>
    </div>
  </div>

  <div class="tabs">
    <button class="tab-btn active" data-tab="logs">📋 即時觀察日誌</button>
    <button class="tab-btn" data-tab="stream">📡 串流快篩監控 (Stage 1→2)</button>
    <button class="tab-btn" data-tab="wow-cal">🔌 WoW Bridge & ROI 校準</button>
    <button class="tab-btn" data-tab="wow-samples">📚 標準範例庫（Few-Shot / LoRA）</button>
  </div>

  <!-- TAB 1: LOGS -->
  <div class="tab-pane active" id="tab-logs">
    <div class="filter-bar" id="logFilterBar" style="margin-bottom:6px;">
      <span class="meta" style="align-self:center;">類型：</span>
      <button type="button" class="filter-btn active" data-filter="all">全部 <span id="cntAll"></span></button>
      <button type="button" class="filter-btn" data-filter="proactive">💬 PROACTIVE（4K 精讀／主動反應） <span id="cntProactive"></span></button>
      <button type="button" class="filter-btn" data-filter="stream">📡 STREAM（Stage 1 低清快篩） <span id="cntStream"></span></button>
      <button type="button" class="filter-btn" data-filter="capture">📸 CAPTURE（手動睇畫面） <span id="cntCapture"></span></button>
    </div>
    <div class="filter-bar" id="statusFilterBar">
      <span class="meta" style="align-self:center;">狀態（可多選）：</span>
      <button type="button" class="filter-btn active" data-status="all">全部狀態</button>
      <button type="button" class="filter-btn" data-status="react">🟢 REACT <span id="stCnt_react"></span></button>
      <button type="button" class="filter-btn" data-status="trigger">⚡ TRIGGER <span id="stCnt_trigger"></span></button>
      <button type="button" class="filter-btn" data-status="pass">⚪ PASS <span id="stCnt_pass"></span></button>
      <button type="button" class="filter-btn" data-status="quiet">🔵 QUIET <span id="stCnt_quiet"></span></button>
      <button type="button" class="filter-btn" data-status="ok">✅ OK <span id="stCnt_ok"></span></button>
      <button type="button" class="filter-btn" data-status="skipped_static">⏸️ SKIPPED <span id="stCnt_skipped_static"></span></button>
      <button type="button" class="filter-btn" data-status="blocked">🛡️ BLOCKED <span id="stCnt_blocked"></span></button>
    </div>
    <div class="preview-box" id="previewBox"><img id="previewImg" alt="Latest RAM frame" /></div>
    <div class="list" id="logList"><div class="empty">尚無觀察紀錄，等桌寵主動掃描一次或點擊「測試睇畫面」就會出現。</div></div>
  </div>

  <!-- TAB 1.5: STREAM WATCHER (PLAN A) -->
  <div class="tab-pane" id="tab-stream">
    <div class="grid-2">
      <div class="panel">
        <h3>📡 兩段式串流設定（共用 qwen3.5:9b）</h3>
        <div class="meta" id="streamCfgPath" style="margin-bottom:10px;word-break:break-all;"></div>
        <div class="field"><label><input type="checkbox" id="stEnabledChk" checked /> 啟用 2-Stage 串流監測（取代舊式定時盲截）</label></div>
        <div class="field">
          <label>Stage 1 快篩畫面模式（隨時一鍵切換）</label>
          <div style="display:flex;gap:8px;margin-top:4px;flex-wrap:wrap;">
            <button type="button" class="slot-btn" id="stModeSingleBtn" style="border-color:#74b9ff;">🖼️ 單張低清 (480×270 · 最快)</button>
            <button type="button" class="slot-btn" id="stModeStripBtn" style="border-color:#50e678;">🎞️ 3 幀動態條 (T-6s/T-3s/NOW)</button>
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label for="stIntervalInput">快篩頻率（秒，預設 3）</label>
            <input type="number" id="stIntervalInput" min="1.5" max="15" step="0.5" value="3" />
          </div>
          <div class="field">
            <label for="stCooldownInput">命中後反應冷卻（秒）</label>
            <input type="number" id="stCooldownInput" min="15" max="600" step="5" value="60" />
          </div>
        </div>
        <div class="field-row">
          <div class="field">
            <label for="stGlobalDiffInput">全畫面變動門檻 (Diff)</label>
            <input type="number" id="stGlobalDiffInput" min="0.3" max="20" step="0.2" value="1.6" />
          </div>
          <div class="field">
            <label for="stRoiDiffInput">WoW ROI 局部變動門檻</label>
            <input type="number" id="stRoiDiffInput" min="0.5" max="25" step="0.2" value="2.4" />
          </div>
        </div>
        <div class="field">
          <label for="stHiresSourceSel">Stage 2 高清精讀畫面來源</label>
          <select id="stHiresSourceSel">
            <option value="trigger_frame">⚡ 觸發當下 RAM 4K 原幀（零錯過瞬閃彈窗 · 推薦）</option>
            <option value="fresh_capture">📸 觸發後即時重新擷取最新 4K 畫面</option>
          </select>
        </div>
        <div class="field"><label><input type="checkbox" id="stWowOnlyChk" /> 只喺魔獸世界前景時執行串流快篩 (WoW Only)</label></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
          <button class="primary" id="saveStreamCfgBtn" type="button">💾 儲存串流設定</button>
          <button id="toggleStreamRunBtn" type="button">▶️ 啟動／暫停背景監測</button>
        </div>
        <div class="status-toast" id="streamStatusMsg"></div>
      </div>

      <div class="panel">
        <div class="row" style="justify-content:space-between;margin-bottom:10px;">
          <strong style="font-size:14px;">💓 即時心跳與 Stage 1 快篩預覽</strong>
          <div class="row" style="margin:0;">
            <button id="testScoutOnceBtn" type="button">⚡ 立即試跑一次 Stage 1</button>
            <button id="testFullCascadeBtn" type="button">🔥 強制跑完整 Stage 1 → 4K Stage 2</button>
          </div>
        </div>
        <div class="wow-chips" id="streamMetricChips" style="margin-bottom:10px;"></div>
        <div class="ev" id="streamLastScoutBox">尚未執行 Stage 1 快篩。</div>
        <div style="margin-top:10px;">
          <div class="meta" style="margin-bottom:6px;">🎞️ 最新一次送入 Stage 1 守門員嘅畫面（切換「單張低清 / 3 幀動態條」可即時睇到差異）：</div>
          <img id="streamScoutPreviewImg" alt="Last Stage-1 scout preview" style="width:100%;max-width:760px;border-radius:10px;border:1px solid rgba(255,255,255,0.14);background:#070910;min-height:120px;object-fit:contain;" />
        </div>
      </div>
    </div>
  </div>

  <!-- TAB 2: WOW CALIBRATOR -->
  <div class="tab-pane" id="tab-wow-cal">
    <div class="panel" style="margin-bottom:14px;border-color:rgba(75,215,245,0.28);">
      <div class="row" style="justify-content:space-between;margin-bottom:8px;">
        <div class="row" style="margin:0;">
          <strong style="font-size:14px;">🔌 GeminiPetBridge 官方 API 遙測即時檢測</strong>
          <span class="badge b-skipped_static" id="bridgeLiveBadge">尚未檢測</span>
        </div>
        <div class="row" style="margin:0;">
          <button class="primary" id="bridgeDelayTestBtn" type="button" title="按完後 3 秒內 Alt+Tab 切去 WoW 畫面即可即時解碼">⏱️ 3 秒後即時檢測 Bridge</button>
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
        <div class="field"><label><input type="checkbox" id="wowFewShotChk" checked /> 自動注入已修正嘅 Few-Shot 標準範例</label></div>
        <div class="field">
          <label for="wowMaxFewShot">每次推論最多注入範例數（0–3）</label>
          <input type="number" id="wowMaxFewShot" min="0" max="3" value="2" />
        </div>

        <hr style="border:none;border-top:1px solid rgba(255,255,255,0.09);margin:12px 0;" />
        <h3>🧙‍♂️ 主人角色名單（Roster）</h3>
        <div class="meta" style="margin-bottom:8px;">填寫你嘅大號／分身名，系統就會 100% 分得清「你 vs Boss／隊友」。</div>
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
            <strong style="font-size:14px;">🎯 ROI 拖拉畫框工具</strong>
            <select id="calVersionSelect">
              <option value="forever">WoW Forever（永恆版）</option>
              <option value="retail">WoW Retail（正式服）</option>
            </select>
          </div>
          <div class="row" style="margin:0;">
            <button id="calDelayCapBtn" type="button" title="按完後 3 秒內 Alt+Tab 切去 WoW 畫面即可自動截取">⏱️ 3 秒後擷取 WoW 畫面</button>
            <button id="calNowCapBtn" type="button">📸 立即擷取</button>
            <button id="calLoadLatestBtn" type="button">🖼️ 載入最新 WoW 幀</button>
            <button id="calPreviewCompositeBtn" type="button">🧪 預覽 4K 合成效果</button>
          </div>
        </div>
        <div class="meta" style="margin-bottom:8px;">步驟：1) 擷取或載入 WoW 截圖 → 2) 點擊下方想畫嘅標籤按鈕 → 3) 喺圖上拖拉畫出對應框 → 4) 撳左邊「💾 儲存 WoW 設定」。</div>
        <div class="slot-bar" id="slotBtnBar"></div>
        <div class="canvas-wrap">
          <canvas id="roiCanvas" width="960" height="540"></canvas>
        </div>
        <div id="compositePreviewWrap" style="display:none;margin-top:12px;">
          <div class="row" style="justify-content:space-between;">
            <span class="meta">🧪 合成效果預覽（實際送俾 qwen3.5:9b 嘅圖片：頂部 4K 放大 HUD 條 + 底部標框全景）</span>
            <button type="button" onclick="document.getElementById('compositePreviewWrap').style.display='none'">收起預覽</button>
          </div>
          <img id="compositePreviewImg" style="width:100%;border-radius:10px;border:1px solid rgba(255,255,255,0.16);" />
          <div id="compositePreviewStats" class="ev" style="display:none;margin-top:8px;"></div>
          <div id="partyDebugWrap" style="display:none;margin-top:8px;">
            <div class="meta" style="margin-bottom:4px;">🔍 [PARTY] 色塊放大核對圖（逐格編號 #1..#N）：</div>
            <img id="partyDebugImg" style="max-width:720px;width:100%;border-radius:8px;border:1px solid rgba(80,255,160,0.4);" />
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- TAB 3: GOLDEN SAMPLES -->
  <div class="tab-pane" id="tab-wow-samples">
    <div class="row" style="justify-content:space-between;margin-bottom:12px;">
      <div>
        <strong style="font-size:15px;">📚 WoW 標準範例庫（自動支援 Few-Shot 糾偏 + 匯出 LoRA JSONL）</strong>
        <div class="meta" id="samplesMetaLine">載入中...</div>
      </div>
      <button id="reloadSamplesBtn" type="button">🔄 重新載入範例</button>
    </div>
    <div class="sample-grid" id="sampleGrid"><div class="empty">暫無標準範例。喺「即時觀察日誌」見到 WoW 紀錄時撳「✏️ 修正 / 存為範例」即可新增！</div></div>
  </div>

  <!-- CORRECTION MODAL -->
  <div class="modal-bg" id="correctModal">
    <div class="modal">
      <div class="row" style="justify-content:space-between;margin-bottom:10px;">
        <strong style="font-size:15px;">✏️ 修正 WoW 畫面判讀 → 存為標準範例</strong>
        <button id="closeModalBtn" type="button">✕ 關閉</button>
      </div>
      <div class="modal-grid">
        <div>
          <img id="modalFrameImg" alt="WoW frame" />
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
              <input type="text" id="mZoneName" placeholder="如 奧格瑪 / 黑翼之巢（睇唔清留空）" />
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
              <input type="text" id="mPlayerName" placeholder="只填主人角色名，睇唔清留空" />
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
            <textarea id="mSummary" rows="3" placeholder="準確簡潔嘅繁中摘要（只寫畫面睇到嘅事實）"></textarea>
          </div>
          <div class="field">
            <label><input type="checkbox" id="mPinned" checked /> 📌 釘選為優先 Few-Shot 範例（推論時自動注入教模型）</label>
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
      PLAYER:   { zh: '操作角色(可包寵物)', color: '#50e678' },
      TARGET:   { zh: '目標/Boss(含ToT)', color: '#ff5f5f' },
      ZONE:     { zh: '區域/地圖', color: '#4bd7f5' },
      DPS:      { zh: '輸出統計', color: '#ffaf46' },
      PARTY:    { zh: '隊伍框架', color: '#c882eb' },
      ALERT:    { zh: '拾取/警報', color: '#f5eb46' },
      RESOURCE: { zh: '資源條(純CV+OCR)', color: '#4b9bff' }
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
    let activeSlot = 'PLAYER';
    let calFrameId = '';
    let calImageObj = null;
    let isDragging = false;
    let dragStart = null;
    let dragCurrent = null;
    let modalFrameId = '';

    function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }

    // Tabs
    document.querySelectorAll('.tab-btn').forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
        document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
        btn.classList.add('active');
        document.getElementById('tab-' + btn.dataset.tab).classList.add('active');
        if (btn.dataset.tab === 'stream') loadStreamStatus(true);
        if (btn.dataset.tab === 'wow-cal') loadWowProfile();
        if (btn.dataset.tab === 'wow-samples') loadSamples();
      };
    });

    previewChk.onchange = () => {
      previewBox.style.display = previewChk.checked ? 'block' : 'none';
      if (previewChk.checked) previewImg.src = '/v1/vision/latest-frame?t=' + Date.now();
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

    function renderFilteredLogs() {
      const kindMatched = latestLogs
        .map((it, origIdx) => ({ it, origIdx }))
        .filter(({ it }) => activeLogFilter === 'all' || (it.kind || '') === activeLogFilter);

      const stCounts = { react: 0, trigger: 0, pass: 0, quiet: 0, ok: 0, skipped_static: 0, blocked: 0 };
      kindMatched.forEach(({ it }) => {
        const s = String(it.status || '').toLowerCase();
        if (s in stCounts) stCounts[s] += 1;
      });
      Object.entries(stCounts).forEach(([k, v]) => {
        const el = document.getElementById('stCnt_' + k);
        if (el) el.textContent = v > 0 ? `(${v})` : '';
      });

      const filtered = activeStatusFilters.size === 0
        ? kindMatched
        : kindMatched.filter(({ it }) => activeStatusFilters.has(String(it.status || '').toLowerCase()));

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
            ${ws.zone_name ? `<span class="wchip zone">🗺️ ${esc(ws.zone_name)}</span>` : ''}
            <span class="wchip player">🧙‍♂️ 主人: ${esc(p.name || '(未讀到)')}${p.hp_pct >= 0 ? ' ' + p.hp_pct + '%' : ''} [${esc(p.status || 'unknown')}]</span>
            ${t.name ? `<span class="wchip target">🎯 目標(${esc(t.kind)}): ${esc(t.name)}${t.hp_pct >= 0 ? ' ' + t.hp_pct + '%' : ''}</span>` : '<span class="wchip">🎯 無目標</span>'}
            ${(ws.party_count != null && ws.party_count >= 0) ? `<span class="wchip">👥 CV人數: ${ws.party_count}人 (${esc(ws.group_mode)})</span>` : (ws.group_mode && ws.group_mode !== 'unknown' ? `<span class="wchip">👥 ${esc(ws.group_mode)}</span>` : '')}
            ${(it.wow_roi_slots || []).length ? `<span class="wchip">📐 ROI: ${esc(it.wow_roi_slots.join(','))}</span>` : ''}
            ${it.wow_few_shot_count ? `<span class="wchip">📚 Few-Shot: ${it.wow_few_shot_count}</span>` : ''}
          </div>`;
        }
        const ocrEntries = it.wow_ocr_texts && typeof it.wow_ocr_texts === 'object'
          ? Object.entries(it.wow_ocr_texts).filter(([_, v]) => v)
          : [];
        const ocrBox = ocrEntries.length
          ? `<div class="ev" style="border-left-color:#4bd7f5;background:rgba(75,215,245,0.08);color:#b7ecff;">🔤 4K OCR (${esc(it.wow_ocr_ms || 0)}ms)：${ocrEntries.map(([k, v]) => `[${esc(k)}] ${esc(v)}`).join(' ｜ ')}</div>`
          : '';
        const correctBtn = it.frame_id
          ? `<button type="button" onclick="openCorrectModal(${origIdx})" style="margin-left:auto;">✏️ 修正 / 存為 WoW 範例</button>`
          : '';
        const scoutBadge = it.kind === 'proactive' && it.scout_event
          ? `<span class="badge b-trigger">⚡ 由 STREAM 觸發: ${esc(it.scout_event)} (${esc(it.scout_ms || 0)}ms · ${esc(it.scout_mode || '')})</span>`
          : (it.kind === 'stream' && it.scout_mode ? `<span class="badge b-quiet">${esc(it.scout_mode)}</span>` : '');
        return `<div class="card">
          <div class="row">
            <span class="meta">${esc(it.ts)}</span>
            <span class="badge b-${esc(it.status)}">${esc((it.kind || '').toUpperCase())} · ${esc((it.status || '').toUpperCase())}</span>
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
          ${ocrBox}
          ${evs}
          ${body}
          ${kws ? `<div class="kws">${kws}</div>` : ''}
        </div>`;
      }).join('');
    }

    async function loadLogs() {
      try {
        const [stRes, lgRes] = await Promise.all([fetch('/v1/vision/status'), fetch('/v1/vision/logs')]);
        const st = await stRes.json();
        const lg = await lgRes.json();
        statusLine.textContent = `Model: ${st.model} | Backend: ${st.captureBackend} | Crop: ${st.cropMode} | Ollama: ${st.online ? 'ONLINE' : 'OFFLINE'} | Stream: ${st.streamActive ? 'ON (' + st.streamMode + ')' : 'STANDBY'} | WoW Samples: ${st.wowSamplesCount ?? 0}`;
        if (previewChk.checked) previewImg.src = '/v1/vision/latest-frame?t=' + Date.now();
        if (document.getElementById('tab-stream').classList.contains('active')) {
          loadStreamStatus(false);
        }
        latestLogs = lg.logs || [];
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
          selectedStage1Mode = cfg.stage1_mode === 'single_lowres' ? 'single_lowres' : 'strip_3frame';
          renderStage1ModeButtons();
          document.getElementById('stIntervalInput').value = String(cfg.interval_sec ?? 3);
          document.getElementById('stCooldownInput').value = String(cfg.react_cooldown_sec ?? 60);
          document.getElementById('stGlobalDiffInput').value = String(cfg.diff_threshold ?? 1.6);
          document.getElementById('stRoiDiffInput').value = String(cfg.roi_diff_threshold ?? 2.4);
          document.getElementById('stHiresSourceSel').value = cfg.hires_source || 'trigger_frame';
          document.getElementById('stWowOnlyChk').checked = Boolean(cfg.wow_only);
        }
        const runBtn = document.getElementById('toggleStreamRunBtn');
        runBtn.textContent = st.runtime_active ? '⏸️ 暫停背景監測' : '▶️ 立即啟動背景監測';

        document.getElementById('streamMetricChips').innerHTML = `
          <span class="wchip ${st.active ? 'player' : ''}">狀態: ${st.active ? '🟢 運行中' : '⚪ 待命'}</span>
          <span class="wchip zone">Stage1 模式: ${esc(cfg.stage1_mode)}</span>
          <span class="wchip">掃描: ${stats.ticks || 0} 次 (靜止略過 ${stats.skipped_static || 0})</span>
          <span class="wchip">快篩呼叫: ${stats.scout_calls || 0} 次 (${stats.last_scout_ms || 0} ms)</span>
          <span class="wchip target">觸發 4K 精讀: ${stats.triggers || 0} 次 (${stats.last_hires_ms || 0} ms)</span>
          <span class="wchip">Diff: 全 ${stats.last_global_diff || 0} / ROI ${stats.last_roi_diff || 0}</span>
          <span class="wchip">3幀緩衝: ${st.buffer_frames || 0}/3 ｜ 冷卻剩餘: ${st.cooldown_remaining_sec || 0}s</span>
        `;

        const last = stats.last_scout_result;
        const box = document.getElementById('streamLastScoutBox');
        if (last) {
          box.textContent = `[${last.ts}] Stage 1 (${last.mode} · ${last.resolution}) → trigger=${last.trigger ? 'TRUE ⚡' : 'false'} | event=${last.event_type} | 原因：${last.reason || '(無)'}`;
          document.getElementById('streamScoutPreviewImg').src = '/v1/vision/stream/last-scout?t=' + Date.now();
        } else if (stats.last_error) {
          box.textContent = '⚠️ 最近錯誤：' + stats.last_error;
        }
      } catch (e) {
        document.getElementById('streamStatusMsg').textContent = '⚠️ 讀取串流狀態失敗：' + e.message;
      }
    }

    async function saveStreamConfig(extraFields) {
      const payload = {
        enabled: document.getElementById('stEnabledChk').checked,
        stage1_mode: selectedStage1Mode,
        interval_sec: parseFloat(document.getElementById('stIntervalInput').value) || 3.0,
        react_cooldown_sec: parseInt(document.getElementById('stCooldownInput').value, 10) || 60,
        diff_threshold: parseFloat(document.getElementById('stGlobalDiffInput').value) || 1.6,
        roi_diff_threshold: parseFloat(document.getElementById('stRoiDiffInput').value) || 2.4,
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
        <button type="button" class="danger" style="padding:2px 7px;" onclick="removeChar(${idx})">✕</button>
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
          ${box ? `<button type="button" style="padding:2px 7px;" onclick="clearSingleRoi('${slot}')">清除</button>` : ''}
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
        ctx2d.fillText('請按右上「⏱️ 3 秒後擷取 WoW 畫面」或「🖼️ 載入最新 WoW 幀」以開始畫框', 28, h / 2);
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
      img.src = '/v1/vision/frame/' + encodeURIComponent(frameId) + '?raw=1&t=' + Date.now();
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
          msg.textContent = `⏱️ ${i} 秒後擷取畫面，請即刻切換到 WoW 視窗...`;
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
        parts.push(`💧 [RESOURCE] 純本地 CV+OCR（唔佔拼圖）：${data.resource_info.display}`);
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
      document.getElementById('modalFrameImg').src = '/v1/vision/frame/' + encodeURIComponent(it.frame_id) + '?t=' + Date.now();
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
      correctModal.classList.add('open');
    };
    document.getElementById('closeModalBtn').onclick = () => correctModal.classList.remove('open');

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
        setTimeout(() => { correctModal.classList.remove('open'); loadSamples(); }, 650);
      } else {
        msg.textContent = '⚠️ 儲存失敗：' + (data.error || 'unknown');
      }
    };

    async function loadSamples() {
      const res = await fetch('/v1/vision/wow/samples');
      const data = await res.json();
      const list = data.samples || [];
      document.getElementById('samplesMetaLine').textContent = `累積標準範例：${list.length} 筆 ｜ LoRA JSONL：${data.dataset_path || ''}`;
      const grid = document.getElementById('sampleGrid');
      if (!list.length) {
        grid.innerHTML = '<div class="empty">暫無標準範例。喺「即時觀察日誌」見到 WoW 紀錄時撳「✏️ 修正 / 存為範例」即可新增！</div>';
        return;
      }
      grid.innerHTML = list.map(s => `<div class="sample-card">
        <div class="row" style="justify-content:space-between;margin:0;">
          <div class="row" style="margin:0;">
            <span class="badge b-wow">WoW ${esc((s.wow_version || '').toUpperCase())}</span>
            ${s.pinned ? '<span class="badge b-ok">📌 Few-Shot 優先</span>' : '<span class="badge b-skipped_static">一般</span>'}
            <span class="meta">${esc(s.ts)}</span>
          </div>
          <div class="row" style="margin:0;">
            <button type="button" onclick="togglePinSample('${esc(s.id)}', ${s.pinned ? 'false' : 'true'})">${s.pinned ? '取消釘選' : '📌 釘選'}</button>
            <button type="button" class="danger" onclick="deleteSample('${esc(s.id)}')">🗑️</button>
          </div>
        </div>
        <img src="/v1/vision/wow/sample-image/${encodeURIComponent(s.id)}?t=${Date.now()}" alt="sample" />
        <pre class="sample-json">${esc(JSON.stringify(s.ground_truth, null, 2))}</pre>
      </div>`).join('');
    }
    window.togglePinSample = async (id, pinned) => {
      await fetch('/v1/vision/wow/samples/pin', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, pinned })
      });
      loadSamples();
    };
    window.deleteSample = async (id) => {
      await fetch('/v1/vision/wow/samples/delete', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id })
      });
      loadSamples();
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
        msg.textContent = `⏱️ ${i} 秒後即時讀取左上角像素橋接，請即刻 Alt+Tab 切入 WoW...`;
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

    document.getElementById('refreshBtn').onclick = loadLogs;
    document.getElementById('clearBtn').onclick = async () => { await fetch('/v1/vision/logs/clear', { method: 'POST' }); loadLogs(); };
    document.getElementById('reloadSamplesBtn').onclick = loadSamples;

    renderSlotButtons();
    loadLogs();
    setInterval(() => { if (autoChk.checked) loadLogs(); }, 2000);
    setInterval(() => {
      const bChk = document.getElementById('bridgeAutoChk');
      if (bChk && bChk.checked) fetchBridgeTelemetry(false);
    }, 2000);
  </script>
</body>
</html>
"""
