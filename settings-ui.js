/**
 * Display settings window HTML facade built on shared Obsidian Violet theme tokens.
 * Public API: { SHARED_DIALOG_CSS, buildSettingsHtml }.
 * Invariant: Re-exports SHARED_DIALOG_CSS for main.js dialogs and preserves all settings controls/IDs.
 */
const { SHARED_DIALOG_CSS } = require('./lib/settings/shared-theme');
const { buildSettingsScript } = require('./lib/settings/settings-script');

/**
 * Builds the data URL HTML for the Gemini Pet display settings window.
 */
function buildSettingsHtml(initialSettings, defaults) {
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
${buildSettingsScript(initialSettings, defaults)}
  </script>
</body>
</html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

module.exports = { SHARED_DIALOG_CSS, buildSettingsHtml };
