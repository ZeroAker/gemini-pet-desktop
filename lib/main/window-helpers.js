/**
 * Window bounds, layering, capture stealth, settings window factory, and local asset/file helpers.
 * Public API: window dimension constants, layering/bounds helpers, createSettingsBrowserWindow, readLive2dBundle, openEnsuredFile.
 * Invariant: Keeps settings window DPI fit (minWidth: 380, minHeight: 460) and screen-saver always-on-top behavior.
 */
const { BrowserWindow, screen, shell } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { buildSettingsHtml } = require('../../settings-ui');
const { DEFAULT_SETTINGS } = require('./config-store');

const PET_WIDTH = 580;
const PET_HEIGHT = 730;
const SETUP_WIDTH = 440;
const SETUP_HEIGHT = 420;
const SETTINGS_WIDTH = 440;
const SETTINGS_HEIGHT = 700;

function clampPositionToWorkArea(x, y, width, height) {
  const display = screen.getDisplayMatching({ x, y, width, height });
  const workArea = display ? display.workArea : screen.getPrimaryDisplay().workArea;
  const maxX = Math.max(workArea.x, workArea.x + workArea.width - width);
  const maxY = Math.max(workArea.y, workArea.y + workArea.height - height);
  return {
    x: Math.min(maxX, Math.max(workArea.x, Math.round(x))),
    y: Math.min(maxY, Math.max(workArea.y, Math.round(y))),
  };
}

function applyCaptureStealth(win, enabled) {
  if (!win || win.isDestroyed() || typeof win.setContentProtection !== 'function') return;
  try {
    win.setContentProtection(Boolean(enabled));
  } catch {
    // Ignore on platforms that do not support WDA_EXCLUDEFROMCAPTURE
  }
}

function ensurePetOnTop(win, windowLayer, shouldMoveTop = false) {
  if (!win || win.isDestroyed()) return;
  try {
    if (windowLayer === 'top') {
      win.setAlwaysOnTop(true, 'screen-saver');
      if (shouldMoveTop && win.isVisible() && typeof win.moveTop === 'function') {
        win.moveTop();
      }
    } else {
      win.setAlwaysOnTop(false);
    }
  } catch {
    // ignore window layering error
  }
}

function applyWindowBounds(win, bounds, windowLayer) {
  if (!win || win.isDestroyed()) return;
  win.setResizable(true);
  win.setMinimumSize(bounds.width, bounds.height);
  win.setBounds(bounds, false);
  win.setResizable(false);
  ensurePetOnTop(win, windowLayer, true);
}

function getAppIconPath(rootDir) {
  const icoPath = path.join(rootDir, 'assets', 'icon.ico');
  if (fs.existsSync(icoPath)) return icoPath;
  const pngPath = path.join(rootDir, 'assets', 'icon.png');
  if (fs.existsSync(pngPath)) return pngPath;
  return undefined;
}

function createBoundsSaver(configStore, isSetupMode) {
  let saveBoundsTimer = null;
  return function scheduleSaveWindowBounds(win) {
    if (!win || win.isDestroyed() || isSetupMode()) return;
    if (saveBoundsTimer) clearTimeout(saveBoundsTimer);
    saveBoundsTimer = setTimeout(() => {
      saveBoundsTimer = null;
      if (!win || win.isDestroyed() || isSetupMode()) return;
      const bounds = win.getBounds();
      configStore.writeConfigFile({ windowPosition: { x: bounds.x, y: bounds.y } });
    }, 300);
  };
}

function createSettingsBrowserWindow({ rootDir, initialSettings, captureStealth, onClosed }) {
  const workArea = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workAreaSize;
  const maxFitHeight = Math.max(460, Math.min(SETTINGS_HEIGHT, workArea.height - 40));

  const win = new BrowserWindow({
    width: SETTINGS_WIDTH,
    height: maxFitHeight,
    minWidth: 380,
    minHeight: 460,
    transparent: true,
    frame: false,
    resizable: true,
    maximizable: false,
    alwaysOnTop: true,
    hasShadow: false,
    icon: getAppIconPath(rootDir),
    backgroundColor: '#00000000',
    webPreferences: {
      preload: path.join(rootDir, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  win.on('closed', onClosed);
  applyCaptureStealth(win, captureStealth);
  win.loadURL(buildSettingsHtml(initialSettings, DEFAULT_SETTINGS));
  return win;
}

async function openEnsuredFile(ensured, missingErrorMsg) {
  if (!ensured || !ensured.filePath) {
    return { ok: false, error: missingErrorMsg };
  }
  try {
    const openErr = await shell.openPath(ensured.filePath);
    if (openErr) shell.showItemInFolder(ensured.filePath);
    return { ok: true, filePath: ensured.filePath, created: Boolean(ensured.created) };
  } catch (err) {
    return {
      ok: false,
      filePath: ensured.filePath,
      error: err instanceof Error ? err.message : String(err),
    };
  }
}

function readLive2dBundle(assetsDir, requiredFiles) {
  try {
    const jsPath = path.join(assetsDir, requiredFiles.js);
    const wasmPath = path.join(assetsDir, requiredFiles.wasm);
    const rigPath = path.join(assetsDir, requiredFiles.rig);
    if (!fs.existsSync(jsPath) || !fs.existsSync(wasmPath) || !fs.existsSync(rigPath)) {
      return { ok: false, reason: 'missing' };
    }
    const jsText = fs.readFileSync(jsPath, 'utf8');
    const wasmBuf = fs.readFileSync(wasmPath);
    const rigBuf = fs.readFileSync(rigPath);
    return {
      ok: true,
      jsText,
      wasmBytes: new Uint8Array(wasmBuf.buffer, wasmBuf.byteOffset, wasmBuf.byteLength),
      rigBytes: new Uint8Array(rigBuf.buffer, rigBuf.byteOffset, rigBuf.byteLength),
    };
  } catch (err) {
    return {
      ok: false,
      reason: 'read_error',
      error: err instanceof Error ? err.message : String(err),
    };
  }
}

module.exports = {
  PET_WIDTH,
  PET_HEIGHT,
  SETUP_WIDTH,
  SETUP_HEIGHT,
  SETTINGS_WIDTH,
  SETTINGS_HEIGHT,
  clampPositionToWorkArea,
  applyCaptureStealth,
  ensurePetOnTop,
  applyWindowBounds,
  getAppIconPath,
  createBoundsSaver,
  createSettingsBrowserWindow,
  openEnsuredFile,
  readLive2dBundle,
};
