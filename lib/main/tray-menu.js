/**
 * System tray lifecycle and pet context-menu builder.
 * Public API: { buildPetMenu, createTray }.
 * Invariant: All IPC sends stay in caller callbacks inside main.js so check-contracts.mjs sees literals.
 */
const { Menu, Tray, nativeImage } = require('electron');

function buildPetMenu({
  isVisible,
  isExpanded,
  isSetupMode,
  companionMode,
  hasVisionService,
  captureStealth,
  onToggleWindow,
  onTogglePanel,
  onOpenSettings,
  onSetCompanionMode,
  onToggleCaptureStealth,
  onOpenSetup,
  onReload,
  onQuit,
}) {
  return Menu.buildFromTemplate([
    {
      label: isVisible ? '🔽 隱藏到系統列' : '👁️ 顯示桌寵',
      click: onToggleWindow,
    },
    {
      label: isExpanded ? '💬 收合對話泡泡' : '💬 展開對話泡泡',
      enabled: !isSetupMode,
      click: onTogglePanel,
    },
    {
      label: '⚙️ 顯示設定（Avatar / 泡泡大小）...',
      click: onOpenSettings,
    },
    {
      label: '👁️ 畫面陪伴模式',
      enabled: !isSetupMode && hasVisionService,
      submenu: [
        { label: '⏹️ 關閉', type: 'radio', checked: companionMode === 'off', click: () => onSetCompanionMode('off') },
        { label: '🧠 主動畫面陪伴（低耗精準 · Gemini）', type: 'radio', checked: companionMode === 'standard', click: () => onSetCompanionMode('standard') },
      ],
    },
    {
      label: '👻 截圖／視覺隱身（免遮擋遊戲畫面）',
      type: 'checkbox',
      checked: captureStealth,
      click: (menuItem) => onToggleCaptureStealth(Boolean(menuItem.checked)),
    },
    {
      label: '🔗 更換 Cloudflare 網址 / Desktop Secret...',
      click: onOpenSetup,
    },
    {
      label: '🔄 重新整理',
      click: onReload,
    },
    { type: 'separator' },
    {
      label: '❌ 結束桌寵',
      click: onQuit,
    },
  ]);
}

function createTray({ iconPath, onClick, onDoubleClick }) {
  const icon = iconPath ? nativeImage.createFromPath(iconPath) : nativeImage.createEmpty();
  const tray = new Tray(icon);
  tray.setToolTip('Gemini 桌寵');
  tray.on('click', onClick);
  tray.on('double-click', onDoubleClick);
  return tray;
}

module.exports = {
  buildPetMenu,
  createTray,
};
