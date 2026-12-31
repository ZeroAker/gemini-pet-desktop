/**
 * Main pet BrowserWindow lifecycle controller (create, show/hide/toggle, setup mode, launch, display resize).
 * Public API: { createPetWindowController(deps) }.
 * Invariant: IPC sends stay in caller callbacks inside main.js so check-contracts.mjs sees all channel literals.
 */
const { BrowserWindow, screen, shell } = require('electron');
const path = require('node:path');
const { isSafeHttpUrl, isSameServerOrigin, sanitizeSettings } = require('./config-store');
const { buildSetupHtml } = require('./setup-html');
const {
  PET_WIDTH,
  PET_HEIGHT,
  SETUP_WIDTH,
  SETUP_HEIGHT,
  clampPositionToWorkArea,
  applyCaptureStealth,
  ensurePetOnTop,
  applyWindowBounds,
  getAppIconPath,
} = require('./window-helpers');

function createPetWindowController({
  rootDir,
  configStore,
  scheduleSaveWindowBounds,
  getState,
  setSetupMode,
  setExpandedState,
  onTrayUpdate,
  onDisplaySettings,
  onDidFinishLoadReady,
  onContextMenu,
}) {
  let mainWindow = null;

  function getMainWindow() {
    return mainWindow;
  }

  function syncPetOnTop(win = mainWindow, shouldMoveTop = false) {
    ensurePetOnTop(win, configStore.loadSavedWindowLayer(), shouldMoveTop);
  }

  function showPetWindow() {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    if (!mainWindow.isVisible()) mainWindow.show();
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
    onTrayUpdate();
  }

  function hidePetWindow() {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    if (mainWindow.isVisible()) mainWindow.hide();
    onTrayUpdate();
  }

  function togglePetWindow() {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    if (mainWindow.isVisible()) hidePetWindow();
    else showPetWindow();
  }

  function enterSetupMode(win = mainWindow) {
    if (!win || win.isDestroyed()) return;
    setSetupMode(true);
    setExpandedState(false);
    win.setIgnoreMouseEvents(false);
    win.setResizable(true);
    win.setMinimumSize(SETUP_WIDTH, SETUP_HEIGHT);
    win.setSize(SETUP_WIDTH, SETUP_HEIGHT);
    win.center();
    win.setResizable(false);
    win.loadURL(buildSetupHtml(configStore.loadSavedServerUrl(), Boolean(configStore.loadSavedDesktopSecret())));
    onTrayUpdate();
  }

  function applyDisplaySettingsToPetWindow(win = mainWindow, settings = configStore.loadSavedSettings()) {
    if (!win || win.isDestroyed() || getState().isSetupMode) return;
    const safe = sanitizeSettings(settings);
    const scaleFactor = Math.max(1, safe.avatarScale, safe.bubbleScale);
    const targetWidth = Math.round(PET_WIDTH * scaleFactor);
    const targetHeight = Math.round(PET_HEIGHT * scaleFactor);
    const bounds = win.getBounds();
    const clamped = clampPositionToWorkArea(
      bounds.x + bounds.width - targetWidth,
      bounds.y + bounds.height - targetHeight,
      targetWidth,
      targetHeight
    );
    const windowLayer = configStore.loadSavedWindowLayer();
    applyWindowBounds(win, { x: clamped.x, y: clamped.y, width: targetWidth, height: targetHeight }, windowLayer);
    scheduleSaveWindowBounds(win);
    onDisplaySettings({ ...safe, windowLayer });
  }

  function launchPetDesktopUrl(win, targetUrl) {
    if (!win || win.isDestroyed()) return;
    setSetupMode(false);
    setExpandedState(false);
    const savedSettings = configStore.loadSavedSettings();
    const scaleFactor = Math.max(1, savedSettings.avatarScale, savedSettings.bubbleScale);
    const initWidth = Math.round(PET_WIDTH * scaleFactor);
    const initHeight = Math.round(PET_HEIGHT * scaleFactor);
    const savedPos = configStore.loadSavedWindowPosition();
    const primaryWorkArea = screen.getPrimaryDisplay().workArea;
    const clamped = clampPositionToWorkArea(
      savedPos ? savedPos.x : Math.round(primaryWorkArea.x + primaryWorkArea.width - initWidth - 32),
      savedPos ? savedPos.y : Math.round(primaryWorkArea.y + primaryWorkArea.height - initHeight - 32),
      initWidth,
      initHeight
    );
    applyWindowBounds(win, { x: clamped.x, y: clamped.y, width: initWidth, height: initHeight }, configStore.loadSavedWindowLayer());
    win.setIgnoreMouseEvents(true, { forward: true });
    win.loadURL(targetUrl);
    onTrayUpdate();
  }

  function createPetWindow() {
    const initialLayerTop = configStore.loadSavedWindowLayer() === 'top';
    mainWindow = new BrowserWindow({
      width: PET_WIDTH,
      height: PET_HEIGHT,
      minWidth: PET_WIDTH,
      minHeight: PET_HEIGHT,
      transparent: true,
      frame: false,
      alwaysOnTop: initialLayerTop,
      hasShadow: false,
      resizable: false,
      maximizable: false,
      skipTaskbar: true,
      icon: getAppIconPath(rootDir),
      backgroundColor: '#00000000',
      webPreferences: {
        preload: path.join(rootDir, 'preload.js'),
        contextIsolation: true,
        nodeIntegration: false,
      },
    });
    syncPetOnTop(mainWindow, initialLayerTop);
    applyCaptureStealth(mainWindow, configStore.loadSavedCaptureStealth());
    mainWindow.on('show', () => {
      syncPetOnTop(mainWindow, true);
      applyCaptureStealth(mainWindow, configStore.loadSavedCaptureStealth());
      onTrayUpdate();
    });
    mainWindow.on('blur', () => {
      if (!getState().isSetupMode) syncPetOnTop(mainWindow, false);
    });
    mainWindow.on('always-on-top-changed', (_event, isAlwaysOnTop) => {
      if (!isAlwaysOnTop && !getState().isSetupMode && configStore.loadSavedWindowLayer() === 'top') {
        syncPetOnTop(mainWindow, true);
      }
    });
    mainWindow.on('hide', onTrayUpdate);
    mainWindow.on('close', (event) => {
      const { isQuitting, isSetupMode } = getState();
      if (!isQuitting && !isSetupMode) {
        event.preventDefault();
        hidePetWindow();
      }
    });
    mainWindow.webContents.setWindowOpenHandler(({ url }) => {
      if (isSafeHttpUrl(url)) shell.openExternal(url).catch(() => {});
      return { action: 'deny' };
    });
    mainWindow.webContents.on('will-navigate', (event, url) => {
      if (getState().isSetupMode && url.startsWith('data:text/html')) return;
      const savedUrl = configStore.loadSavedServerUrl();
      if (savedUrl && isSameServerOrigin(url, savedUrl)) return;
      event.preventDefault();
      if (isSafeHttpUrl(url)) shell.openExternal(url).catch(() => {});
    });
    mainWindow.webContents.on('did-finish-load', () => {
      if (!getState().isSetupMode) {
        applyDisplaySettingsToPetWindow(mainWindow, configStore.loadSavedSettings());
        onDidFinishLoadReady(mainWindow);
      }
    });
    mainWindow.webContents.on('context-menu', () => onContextMenu(mainWindow));
    const savedUrl = configStore.loadSavedServerUrl();
    if (savedUrl && configStore.loadSavedDesktopSecret()) launchPetDesktopUrl(mainWindow, savedUrl);
    else enterSetupMode(mainWindow);
    return mainWindow;
  }

  return {
    getMainWindow,
    syncPetOnTop,
    showPetWindow,
    hidePetWindow,
    togglePetWindow,
    enterSetupMode,
    applyDisplaySettingsToPetWindow,
    launchPetDesktopUrl,
    createPetWindow,
  };
}

module.exports = { createPetWindowController };
