const SHARED_DIALOG_CSS = `
    :root {
      --gp-bg-canvas: #0f111a;
      --gp-bg-surface: #171a26;
      --gp-bg-elevated: #1e2336;
      --gp-bg-input: #0b0d14;
      --gp-border-subtle: #252b42;
      --gp-border-default: #323b5e;
      --gp-border-focus: #8f84ff;
      --gp-text-primary: #eef1f8;
      --gp-text-secondary: #b9c2d8;
      --gp-text-muted: #94a0bc;
      --gp-accent: #6c5ce7;
      --gp-accent-hover: #7c6ff7;
      --gp-accent-soft: rgba(124, 111, 247, 0.16);
      --gp-accent-text: #b7b0ff;
      --gp-success: #55efc4;
      --gp-warning: #ffd180;
      --gp-danger: #ff7675;
      --gp-info: #74b9ff;
      --gp-font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", "Microsoft JhengHei", sans-serif;
      --gp-font-mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      --gp-fs-xs: 11.5px;
      --gp-fs-sm: 12.5px;
      --gp-fs-base: 14px;
      --gp-fs-md: 15px;
      --gp-fs-lg: 16.5px;
      --gp-sp-1: 4px;
      --gp-sp-2: 8px;
      --gp-sp-3: 12px;
      --gp-sp-4: 16px;
      --gp-r-sm: 8px;
      --gp-r-md: 12px;
      --gp-r-lg: 16px;
      --gp-r-pill: 999px;
      --gp-shadow-panel: 0 14px 36px rgba(0, 0, 0, 0.55);
      --gp-focus-ring: 0 0 0 2px #0f111a, 0 0 0 4px var(--gp-border-focus);
      --gp-ease: cubic-bezier(0.22, 1, 0.36, 1);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    html, body {
      width: 100%;
      height: 100%;
      background: transparent;
      font-family: var(--gp-font-sans);
      font-size: var(--gp-fs-base);
      color: var(--gp-text-primary);
      overflow: hidden;
      user-select: none;
    }
    .card {
      width: 100%;
      height: 100%;
      background: linear-gradient(180deg, var(--gp-bg-surface) 0%, var(--gp-bg-canvas) 100%);
      border: 1px solid var(--gp-border-default);
      border-radius: var(--gp-r-lg);
      padding: 18px 20px;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      -webkit-app-region: drag;
      box-shadow: var(--gp-shadow-panel);
    }
    .no-drag { -webkit-app-region: no-drag; }
    h2 {
      font-size: var(--gp-fs-lg);
      font-weight: 700;
      color: var(--gp-text-primary);
    }
    .dialog-scroll {
      flex: 1;
      min-height: 0;
      overflow-y: auto;
      overscroll-behavior: contain;
      padding-right: var(--gp-sp-1);
      scrollbar-width: thin;
      scrollbar-color: var(--gp-border-default) transparent;
    }
    .dialog-scroll::-webkit-scrollbar { width: 6px; }
    .dialog-scroll::-webkit-scrollbar-track { background: transparent; }
    .dialog-scroll::-webkit-scrollbar-thumb { background: var(--gp-border-default); border-radius: var(--gp-r-pill); }
    .dialog-scroll::-webkit-scrollbar-thumb:hover { background: var(--gp-border-focus); }
    .btn, .btn-primary, .btn-secondary {
      border-radius: var(--gp-r-md);
      padding: var(--gp-sp-2) 14px;
      font-size: var(--gp-fs-sm);
      font-weight: 600;
      cursor: pointer;
      border: 1px solid var(--gp-border-default);
      background: var(--gp-bg-elevated);
      color: var(--gp-text-secondary);
      transition: background 0.16s var(--gp-ease), border-color 0.16s var(--gp-ease), color 0.16s var(--gp-ease);
    }
    .btn:hover, .btn-secondary:hover { border-color: var(--gp-accent); color: var(--gp-text-primary); }
    .btn.primary, .btn-primary {
      background: var(--gp-accent);
      border-color: var(--gp-accent);
      color: var(--gp-text-primary);
    }
    .btn.primary:hover, .btn-primary:hover {
      background: var(--gp-accent-hover);
      border-color: var(--gp-accent-hover);
    }
    .btn.danger {
      border-color: rgba(255, 118, 117, 0.42);
      background: rgba(255, 118, 117, 0.12);
      color: var(--gp-danger);
    }
    .btn.danger:hover {
      border-color: var(--gp-danger);
      background: rgba(255, 118, 117, 0.22);
      color: var(--gp-text-primary);
    }
    button:disabled { opacity: 0.45; cursor: not-allowed; }
    button:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible {
      outline: none;
      box-shadow: var(--gp-focus-ring);
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after {
        transition: none !important;
        animation: none !important;
        scroll-behavior: auto !important;
      }
    }
`;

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
${SHARED_DIALOG_CSS}
    .header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-shrink: 0;
      margin-bottom: var(--gp-sp-3);
    }
    .settings-body {
      flex: 1;
      min-height: 0;
      overflow-y: auto;
      overscroll-behavior: contain;
      padding-right: var(--gp-sp-1);
      scrollbar-width: thin;
      scrollbar-color: var(--gp-border-default) transparent;
    }
    .settings-body::-webkit-scrollbar { width: 6px; }
    .settings-body::-webkit-scrollbar-track { background: transparent; }
    .settings-body::-webkit-scrollbar-thumb { background: var(--gp-border-default); border-radius: var(--gp-r-pill); }
    .settings-body::-webkit-scrollbar-thumb:hover { background: var(--gp-border-focus); }
    .settings-footer {
      flex-shrink: 0;
      padding-top: var(--gp-sp-2);
    }
    .close-x {
      width: 28px;
      height: 28px;
      border-radius: var(--gp-r-sm);
      border: 1px solid var(--gp-border-default);
      background: var(--gp-bg-elevated);
      color: var(--gp-text-muted);
      font-size: var(--gp-fs-base);
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      transition: color 0.16s var(--gp-ease), border-color 0.16s var(--gp-ease);
    }
    .close-x:hover { color: var(--gp-text-primary); border-color: var(--gp-accent); }
    .section {
      background: var(--gp-bg-input);
      border: 1px solid var(--gp-border-subtle);
      border-radius: var(--gp-r-md);
      padding: var(--gp-sp-3) 14px;
      margin-bottom: var(--gp-sp-3);
    }
    .section-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
    }
    .section-title {
      font-size: var(--gp-fs-sm);
      font-weight: 600;
      color: var(--gp-text-primary);
    }
    .value-badge {
      font-size: var(--gp-fs-xs);
      font-weight: 700;
      color: var(--gp-accent-text);
      background: var(--gp-accent-soft);
      border: 1px solid rgba(143, 132, 255, 0.42);
      border-radius: var(--gp-r-pill);
      padding: 2px 9px;
      font-family: var(--gp-font-mono);
    }
    input[type="range"] {
      width: 100%;
      accent-color: var(--gp-accent-hover);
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
      border-radius: var(--gp-r-sm);
      padding: 6px var(--gp-sp-2);
      font-size: var(--gp-fs-xs);
      font-weight: 600;
      cursor: pointer;
      border: 1px solid var(--gp-border-default);
      background: var(--gp-bg-elevated);
      color: var(--gp-text-secondary);
      transition: background 0.15s var(--gp-ease), border-color 0.15s var(--gp-ease), color 0.15s var(--gp-ease);
    }
    .preset-btn:hover { border-color: var(--gp-accent); color: var(--gp-text-primary); }
    .preset-btn.active {
      background: var(--gp-accent);
      border-color: var(--gp-accent-hover);
      color: var(--gp-text-primary);
    }
    .footer {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: var(--gp-sp-2);
      margin-top: var(--gp-sp-1);
    }
    .status {
      font-size: var(--gp-fs-xs);
      color: var(--gp-success);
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
            <span class="section-title" style="font-size:var(--gp-fs-sm);color:var(--gp-text-secondary);">📏 靠近本體感應半徑（隨大小縮放）</span>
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

module.exports = { SHARED_DIALOG_CSS, buildSettingsHtml };
