/**
 * Builds the data URL HTML for the Gemini Pet display settings window.
 */
function buildSettingsHtml(initialSettings, defaults) {
  const safeInit = JSON.stringify(initialSettings);
  const safeDefaults = JSON.stringify(defaults);

  const html = `<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <title>Gemini 桌寵 · 顯示設定</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 100%;
      height: 100%;
      background: transparent;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      color: #e6e8f0;
      overflow: hidden;
      user-select: none;
    }
    .card {
      width: 100%;
      height: 100%;
      background: linear-gradient(180deg, #171b2e 0%, #101322 100%);
      border: 1px solid #384166;
      border-radius: 18px;
      padding: 18px 20px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      -webkit-app-region: drag;
      box-shadow: 0 14px 34px rgba(0, 0, 0, 0.55);
    }
    .no-drag { -webkit-app-region: no-drag; }
    .header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-shrink: 0;
      margin-bottom: 12px;
    }
    .settings-body {
      flex: 1;
      min-height: 0;
      overflow-y: auto;
      overscroll-behavior: contain;
      padding-right: 4px;
      scrollbar-width: thin;
      scrollbar-color: #3a4469 transparent;
    }
    .settings-body::-webkit-scrollbar { width: 6px; }
    .settings-body::-webkit-scrollbar-track { background: transparent; }
    .settings-body::-webkit-scrollbar-thumb { background: #3a4469; border-radius: 999px; }
    .settings-body::-webkit-scrollbar-thumb:hover { background: #525f8f; }
    .settings-footer {
      flex-shrink: 0;
      padding-top: 8px;
    }
    button:focus-visible, input[type="range"]:focus-visible {
      outline: 2px solid #a99eff;
      outline-offset: 2px;
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        transition: none !important;
        animation: none !important;
        scroll-behavior: auto !important;
      }
    }
    h2 {
      font-size: 16px;
      font-weight: 700;
      color: #fff;
    }
    .close-x {
      width: 28px;
      height: 28px;
      border-radius: 8px;
      border: 1px solid #323952;
      background: #202538;
      color: #9aa3bd;
      font-size: 14px;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .close-x:hover { color: #fff; border-color: #6c5ce7; }
    .section {
      background: rgba(11, 14, 25, 0.65);
      border: 1px solid #2b3352;
      border-radius: 12px;
      padding: 13px 14px;
      margin-bottom: 12px;
    }
    .section-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
    }
    .section-title {
      font-size: 13px;
      font-weight: 600;
      color: #dfe4f5;
    }
    .value-badge {
      font-size: 12px;
      font-weight: 700;
      color: #a99eff;
      background: rgba(108, 92, 231, 0.16);
      border: 1px solid rgba(108, 92, 231, 0.4);
      border-radius: 999px;
      padding: 2px 9px;
    }
    input[type="range"] {
      width: 100%;
      accent-color: #7c6ff7;
      cursor: pointer;
      margin-bottom: 10px;
    }
    .presets {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .preset-btn {
      flex: 1;
      min-width: 64px;
      border-radius: 8px;
      padding: 6px 8px;
      font-size: 11.5px;
      font-weight: 600;
      cursor: pointer;
      border: 1px solid #323952;
      background: #1b2033;
      color: #b7c0d9;
      transition: all 0.15s ease;
    }
    .preset-btn:hover { border-color: #6c5ce7; color: #fff; }
    .preset-btn.active {
      background: #6c5ce7;
      border-color: #7c6ff7;
      color: #fff;
    }
    .footer {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-top: 4px;
    }
    .btn {
      border-radius: 10px;
      padding: 8px 14px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      border: 1px solid #323952;
      background: #23283a;
      color: #cfd5e6;
    }
    .btn:hover { border-color: #6c5ce7; color: #fff; }
    .btn.danger {
      border-color: #5b3340;
      background: #2b1a22;
      color: #ff9aa2;
    }
    .btn.danger:hover { border-color: #ff7675; color: #fff; }
    .btn.primary {
      background: #6c5ce7;
      border-color: #6c5ce7;
      color: #fff;
    }
    .btn.primary:hover { background: #7c6ff7; }
    .status {
      font-size: 11.5px;
      color: #7ee787;
      min-height: 16px;
      margin-bottom: 6px;
      text-align: right;
    }
  </style>
</head>
<body>
  <div class="card">
    <div class="header">
      <h2>⚙️ 桌寵顯示設定</h2>
      <button type="button" class="close-x no-drag" id="closeTopBtn" title="關閉 (Esc)" aria-label="關閉設定視窗">✕</button>
    </div>

    <div class="settings-body no-drag">
      <div class="section">
        <div class="section-top">
          <span class="section-title">🐱 Avatar 大小比例</span>
          <span class="value-badge" id="avatarVal">100%</span>
        </div>
        <input id="avatarRange" type="range" min="0.5" max="2.0" step="0.05" aria-label="Avatar 大小比例" aria-valuetext="100%" />
        <div class="presets" id="avatarPresets">
          <button type="button" class="preset-btn" data-val="0.75">75% 小</button>
          <button type="button" class="preset-btn" data-val="1">100% 預設</button>
          <button type="button" class="preset-btn" data-val="1.25">125% 大</button>
          <button type="button" class="preset-btn" data-val="1.5">150% 特大</button>
        </div>
      </div>

      <div class="section">
        <div class="section-top">
          <span class="section-title">💬 對話泡泡大小比例</span>
          <span class="value-badge" id="bubbleVal">100%</span>
        </div>
        <input id="bubbleRange" type="range" min="0.6" max="1.8" step="0.05" aria-label="對話泡泡大小比例" aria-valuetext="100%" />
        <div class="presets" id="bubblePresets">
          <button type="button" class="preset-btn" data-val="0.8">80% 精簡</button>
          <button type="button" class="preset-btn" data-val="1">100% 預設</button>
          <button type="button" class="preset-btn" data-val="1.2">120% 寬敞</button>
          <button type="button" class="preset-btn" data-val="1.4">140% 大型</button>
        </div>
      </div>

      <div class="section">
        <div class="section-top">
          <span class="section-title">👀 Live2D 滑鼠視線追蹤</span>
          <span class="value-badge" id="gazeVal">全局追蹤</span>
        </div>
        <div class="presets" id="gazePresets">
          <button type="button" class="preset-btn" data-gaze="global">🌐 全局追蹤</button>
          <button type="button" class="preset-btn" data-gaze="hover">🐾 靠近本體</button>
          <button type="button" class="preset-btn" data-gaze="off">⏸️ 關閉</button>
        </div>
        <div id="gazeRadiusBox" style="margin-top:11px;">
          <div class="section-top" style="margin-bottom:6px;">
            <span class="section-title" style="font-size:12px;color:#b7c0d9;">📏 靠近本體感應半徑（隨大小縮放）</span>
            <span class="value-badge" id="gazeRadiusVal">220px</span>
          </div>
          <input id="gazeRadiusRange" type="range" min="100" max="500" step="10" aria-label="靠近本體感應半徑" aria-valuetext="220px" style="margin-bottom:0;" />
        </div>
      </div>

      <div class="section">
        <div class="section-top">
          <span class="section-title">👗 服飾造型</span>
          <span class="value-badge" id="outfitVal">原裝</span>
        </div>
        <div class="presets" id="outfitPresets">
          <button type="button" class="preset-btn" data-outfit="default">✨ 原裝</button>
          <button type="button" class="preset-btn" data-outfit="xmas">🎄 聖誕裝</button>
          <button type="button" class="preset-btn" id="mustacheToggleBtn">🎅 白色鬍鬚</button>
        </div>
      </div>
    </div>

    <div class="settings-footer no-drag">
      <div class="status" id="statusMsg" role="status" aria-live="polite"></div>
      <div class="footer">
        <button type="button" class="btn danger" id="resetBtn">↺ 重設設定</button>
        <button type="button" class="btn primary" id="doneBtn">完成</button>
      </div>
    </div>
  </div>

  <script>
    const DEFAULTS = ${safeDefaults};
    let current = ${safeInit};

    const avatarRange = document.getElementById('avatarRange');
    const avatarVal = document.getElementById('avatarVal');
    const avatarPresetBtns = Array.from(document.querySelectorAll('#avatarPresets .preset-btn'));

    const bubbleRange = document.getElementById('bubbleRange');
    const bubbleVal = document.getElementById('bubbleVal');
    const bubblePresetBtns = Array.from(document.querySelectorAll('#bubblePresets .preset-btn'));

    const gazeVal = document.getElementById('gazeVal');
    const gazePresetBtns = Array.from(document.querySelectorAll('#gazePresets .preset-btn'));
    const gazeRadiusBox = document.getElementById('gazeRadiusBox');
    const gazeRadiusRange = document.getElementById('gazeRadiusRange');
    const gazeRadiusVal = document.getElementById('gazeRadiusVal');
    const GAZE_LABELS = { global: '全局追蹤', hover: '靠近本體', off: '已關閉' };

    const outfitVal = document.getElementById('outfitVal');
    const outfitPresetBtns = Array.from(document.querySelectorAll('#outfitPresets .preset-btn[data-outfit]'));
    const mustacheToggleBtn = document.getElementById('mustacheToggleBtn');

    const statusMsg = document.getElementById('statusMsg');
    const resetBtn = document.getElementById('resetBtn');
    const doneBtn = document.getElementById('doneBtn');
    const closeTopBtn = document.getElementById('closeTopBtn');

    let statusTimer = null;
    function flashStatus(text) {
      statusMsg.textContent = text;
      if (statusTimer) clearTimeout(statusTimer);
      statusTimer = setTimeout(() => { statusMsg.textContent = ''; }, 1800);
    }

    function syncControl(rangeEl, badgeEl, buttons, val) {
      const num = Number(val);
      const pctText = Math.round(num * 100) + '%';
      rangeEl.value = String(num);
      rangeEl.setAttribute('aria-valuetext', pctText);
      badgeEl.textContent = pctText;
      buttons.forEach((btn) => {
        const bVal = Number(btn.getAttribute('data-val'));
        btn.classList.toggle('active', Math.abs(bVal - num) < 0.001);
      });
    }

    function render() {
      syncControl(avatarRange, avatarVal, avatarPresetBtns, current.avatarScale);
      syncControl(bubbleRange, bubbleVal, bubblePresetBtns, current.bubbleScale);
      const mode = (current.gazeTrackingMode === 'hover' || current.gazeTrackingMode === 'off')
        ? current.gazeTrackingMode
        : 'global';
      const radius = Number.isFinite(Number(current.gazeRadius)) ? Math.round(Number(current.gazeRadius)) : (DEFAULTS.gazeRadius || 220);
      gazeVal.textContent = GAZE_LABELS[mode] || '全局追蹤';
      gazePresetBtns.forEach((btn) => {
        btn.classList.toggle('active', btn.getAttribute('data-gaze') === mode);
      });
      gazeRadiusRange.value = String(radius);
      gazeRadiusRange.setAttribute('aria-valuetext', radius + 'px');
      gazeRadiusVal.textContent = radius + 'px';
      gazeRadiusBox.style.opacity = mode === 'hover' ? '1' : '0.45';
      gazeRadiusRange.disabled = mode !== 'hover';

      const outfit = current.outfitMode === 'xmas' ? 'xmas' : 'default';
      const mustacheOn = typeof current.xmasMustache === 'boolean' ? current.xmasMustache : true;
      outfitVal.textContent = outfit === 'xmas' ? (mustacheOn ? '聖誕裝＋鬍鬚' : '聖誕裝') : '原裝';
      outfitPresetBtns.forEach((btn) => {
        btn.classList.toggle('active', btn.getAttribute('data-outfit') === outfit);
      });
      mustacheToggleBtn.classList.toggle('active', outfit === 'xmas' && mustacheOn);
      mustacheToggleBtn.disabled = outfit !== 'xmas';
      mustacheToggleBtn.style.opacity = outfit === 'xmas' ? '1' : '0.45';
    }

    let saveTimer = null;
    let hasPendingSave = false;
    function cancelPendingSave() {
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      hasPendingSave = false;
    }
    function flushPendingSave() {
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      if (!hasPendingSave) return;
      hasPendingSave = false;
      window.electronPet.saveSettings({ ...current });
    }
    function scheduleSave() {
      if (saveTimer) clearTimeout(saveTimer);
      hasPendingSave = true;
      saveTimer = setTimeout(() => {
        saveTimer = null;
        flushPendingSave();
      }, 100);
    }

    function closeSettingsWindow() {
      flushPendingSave();
      window.close();
    }

    async function persist(next, msg) {
      cancelPendingSave();
      current = await window.electronPet.saveSettings(next);
      render();
      if (msg) flashStatus(msg);
    }

    avatarRange.addEventListener('input', () => {
      current.avatarScale = Number(avatarRange.value);
      render();
      scheduleSave();
    });
    avatarRange.addEventListener('change', flushPendingSave);

    bubbleRange.addEventListener('input', () => {
      current.bubbleScale = Number(bubbleRange.value);
      render();
      scheduleSave();
    });
    bubbleRange.addEventListener('change', flushPendingSave);

    avatarPresetBtns.forEach((btn) => {
      btn.onclick = () => {
        current.avatarScale = Number(btn.getAttribute('data-val'));
        persist(current, '已套用 Avatar 比例');
      };
    });

    bubblePresetBtns.forEach((btn) => {
      btn.onclick = () => {
        current.bubbleScale = Number(btn.getAttribute('data-val'));
        persist(current, '已套用對話泡泡比例');
      };
    });

    gazePresetBtns.forEach((btn) => {
      btn.onclick = () => {
        const mode = btn.getAttribute('data-gaze') || 'global';
        current.gazeTrackingMode = mode;
        persist(current, '已套用視線追蹤：' + (GAZE_LABELS[mode] || '全局追蹤'));
      };
    });

    gazeRadiusRange.addEventListener('input', () => {
      current.gazeRadius = Number(gazeRadiusRange.value);
      render();
      scheduleSave();
    });
    gazeRadiusRange.addEventListener('change', flushPendingSave);

    outfitPresetBtns.forEach((btn) => {
      btn.onclick = () => {
        const nextOutfit = btn.getAttribute('data-outfit') === 'xmas' ? 'xmas' : 'default';
        current.outfitMode = nextOutfit;
        persist(current, nextOutfit === 'xmas' ? '已換上聖誕服飾 🎄' : '已換回原裝 ✨');
      };
    });

    mustacheToggleBtn.onclick = () => {
      if (current.outfitMode !== 'xmas') return;
      const curMustache = typeof current.xmasMustache === 'boolean' ? current.xmasMustache : true;
      current.xmasMustache = !curMustache;
      persist(current, current.xmasMustache ? '已戴上白色鬍鬚 🎅' : '已除下白色鬍鬚');
    };

    resetBtn.onclick = async () => {
      cancelPendingSave();
      current = await window.electronPet.resetSettings();
      render();
      flashStatus('已重設為預設設定');
    };

    doneBtn.onclick = closeSettingsWindow;
    closeTopBtn.onclick = closeSettingsWindow;
    window.addEventListener('beforeunload', flushPendingSave);
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeSettingsWindow();
    });

    render();
  </script>
</body>
</html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

module.exports = { buildSettingsHtml };
