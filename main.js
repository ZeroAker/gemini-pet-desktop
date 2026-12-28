const { app, BrowserWindow, ipcMain, Menu, powerMonitor, screen, shell, Tray, nativeImage } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { buildSettingsHtml } = require('./settings-ui');
const { createWhatsAppService } = require('./whatsapp-service');
const { createScreenVisionService } = require('./screen-vision-service');
const { createLocalActionsService } = require('./local-actions-service');

const PET_WIDTH = 580;
const PET_HEIGHT = 730;
const SETUP_WIDTH = 440;
const SETUP_HEIGHT = 420;
const SETTINGS_WIDTH = 440;
const SETTINGS_HEIGHT = 700;
// 暫時停用本機電腦操控權限（含 IPC 與動作執行服務）；待功能完善後改回 true 即可重新啟用
const DESKTOP_CONTROL_ENABLED = false;
const DEFAULT_SETTINGS = Object.freeze({
  avatarScale: 1,
  bubbleScale: 1,
  gazeTrackingMode: 'global',
  gazeRadius: 220,
  outfitMode: 'default',
  xmasMustache: true,
});
const LIVE2D_ASSETS_DIR = path.join(__dirname, 'assets', 'live2d');
const LIVE2D_REQUIRED_FILES = Object.freeze({
  js: 'p2l.js',
  wasm: 'p2l_runtime.wasm',
  rig: 'gemini_pet_chibi.p2lrt',
});
const CURSOR_GAZE_INTERVAL_MS = 33;

let mainWindow = null;
let settingsWindow = null;
let tray = null;
let isExpandedState = false;
let isSetupMode = false;
let isQuitting = false;
let waService = null;
let visionService = null;
let actionsService = null;
let saveBoundsTimer = null;
let proactiveWatchTimer = null;
let streamPollTimer = null;
let atlasJobTimer = null;
let cursorGazeTimer = null;
let isProactiveTickRunning = false;
let isStreamPollRunning = false;
let isAtlasJobPollRunning = false;
let lastProactiveEvalAt = 0;
let lastProactiveWinKey = '';
let lastObservedWinKey = '';
let lastWinChangedAt = Date.now();
let lastGamePerfModeKey = '0|';
let cachedDisplaySettings = { ...DEFAULT_SETTINGS };
let lastGazeSentX = null;
let lastGazeSentY = null;

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    showPetWindow();
  });
}

function getConfigFilePath() {
  return path.join(app.getPath('userData'), 'pet-desktop-config.json');
}

function isSafeHttpUrl(raw) {
  try {
    const parsed = new URL(String(raw || ''));
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

function normalizeDesktopUrl(raw) {
  const trimmed = String(raw || '').trim();
  if (!trimmed) return '';
  const withProto = /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
  const parsed = new URL(withProto);
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new Error('僅支援 http:// 或 https:// 網址');
  }
  parsed.searchParams.set('mode', 'desktop');
  return parsed.toString();
}

function normalizeWindowLayer(layer) {
  return String(layer || '').toLowerCase().trim() === 'normal' ? 'normal' : 'top';
}

function loadSavedWindowLayer() {
  const data = readConfigFile();
  return normalizeWindowLayer(data.windowLayer);
}

function saveWindowLayerToDisk(layer) {
  const normalized = normalizeWindowLayer(layer);
  writeConfigFile({ windowLayer: normalized });
  return normalized;
}

function loadSavedWindowPosition() {
  const data = readConfigFile();
  const pos = data && data.windowPosition;
  if (!pos || typeof pos !== 'object') return null;
  const x = Number(pos.x);
  const y = Number(pos.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
  return { x: Math.round(x), y: Math.round(y) };
}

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

function scheduleSaveWindowBounds(win = mainWindow) {
  if (!win || win.isDestroyed() || isSetupMode) return;
  if (saveBoundsTimer) clearTimeout(saveBoundsTimer);
  saveBoundsTimer = setTimeout(() => {
    saveBoundsTimer = null;
    if (!win || win.isDestroyed() || isSetupMode) return;
    const bounds = win.getBounds();
    writeConfigFile({ windowPosition: { x: bounds.x, y: bounds.y } });
  }, 300);
}

function isSameServerOrigin(targetUrl, serverUrl) {
  if (!targetUrl || !serverUrl) return false;
  try {
    return new URL(targetUrl).origin === new URL(serverUrl).origin;
  } catch {
    return false;
  }
}

function assertTrustedIpcSender(event, options = {}) {
  const { allowSetup = false, allowSettings = false } = options;
  const sender = event && event.sender;
  const frameUrl = (event && event.senderFrame && event.senderFrame.url) || (sender && sender.getURL && sender.getURL()) || '';

  if (allowSettings && settingsWindow && !settingsWindow.isDestroyed() && sender === settingsWindow.webContents) {
    return frameUrl.startsWith('data:text/html');
  }

  if (!mainWindow || mainWindow.isDestroyed() || sender !== mainWindow.webContents) {
    return false;
  }

  if (allowSetup && isSetupMode && frameUrl.startsWith('data:text/html')) {
    return true;
  }

  const savedUrl = loadSavedServerUrl();
  if (!savedUrl) return false;
  return isSameServerOrigin(frameUrl, savedUrl);
}

function readConfigFile() {
  try {
    const cfgPath = getConfigFilePath();
    if (!fs.existsSync(cfgPath)) return {};
    const data = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
    return data && typeof data === 'object' ? data : {};
  } catch {
    return {};
  }
}

function writeConfigFile(patch) {
  const cfgPath = getConfigFilePath();
  const current = readConfigFile();
  const next = {
    ...current,
    ...patch,
    updatedAt: new Date().toISOString(),
  };
  fs.mkdirSync(path.dirname(cfgPath), { recursive: true });
  fs.writeFileSync(cfgPath, JSON.stringify(next, null, 2), 'utf8');
  return next;
}

function clampScale(value, min, max, fallback) {
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.round(Math.min(max, Math.max(min, num)) * 100) / 100;
}

function sanitizeGazeTrackingMode(raw) {
  const val = String(raw || '').toLowerCase().trim();
  if (val === 'hover' || val === 'off') return val;
  return 'global';
}

function sanitizeGazeRadius(raw) {
  const num = Number(raw);
  if (!Number.isFinite(num)) return DEFAULT_SETTINGS.gazeRadius;
  return Math.round(Math.min(500, Math.max(100, num)) / 10) * 10;
}

function sanitizeOutfitMode(raw) {
  return String(raw || '').toLowerCase().trim() === 'xmas' ? 'xmas' : 'default';
}

function sanitizeSettings(raw) {
  const src = raw && typeof raw === 'object' ? raw : {};
  return {
    avatarScale: clampScale(src.avatarScale, 0.5, 2.0, DEFAULT_SETTINGS.avatarScale),
    bubbleScale: clampScale(src.bubbleScale, 0.6, 1.8, DEFAULT_SETTINGS.bubbleScale),
    gazeTrackingMode: sanitizeGazeTrackingMode(src.gazeTrackingMode),
    gazeRadius: sanitizeGazeRadius(src.gazeRadius),
    outfitMode: sanitizeOutfitMode(src.outfitMode),
    xmasMustache: typeof src.xmasMustache === 'boolean' ? src.xmasMustache : DEFAULT_SETTINGS.xmasMustache,
  };
}

function loadSavedSettings() {
  const data = readConfigFile();
  cachedDisplaySettings = sanitizeSettings(data.settings);
  return cachedDisplaySettings;
}

function saveSettingsToDisk(rawSettings) {
  const sanitized = sanitizeSettings(rawSettings);
  writeConfigFile({ settings: sanitized });
  cachedDisplaySettings = sanitized;
  lastGazeSentX = null;
  lastGazeSentY = null;
  return sanitized;
}

function resetSettingsOnDisk() {
  return saveSettingsToDisk(DEFAULT_SETTINGS);
}

function loadSavedServerUrl() {
  if (process.env.PET_APP_URL && process.env.PET_APP_URL.trim()) {
    try {
      return normalizeDesktopUrl(process.env.PET_APP_URL);
    } catch {
      // ignore invalid env URL
    }
  }
  const data = readConfigFile();
  if (data && typeof data.serverUrl === 'string' && data.serverUrl.trim()) {
    try {
      return normalizeDesktopUrl(data.serverUrl);
    } catch {
      // ignore invalid saved URL
    }
  }
  return '';
}

function saveServerUrlToDisk(rawUrl) {
  const normalized = normalizeDesktopUrl(rawUrl);
  if (!normalized) {
    throw new Error('請輸入有效的 Cloudflare Workers 網址');
  }
  writeConfigFile({ serverUrl: normalized });
  return normalized;
}

function loadSavedDesktopSecret() {
  if (process.env.DESKTOP_IPC_SECRET && process.env.DESKTOP_IPC_SECRET.trim()) {
    return process.env.DESKTOP_IPC_SECRET.trim();
  }
  const data = readConfigFile();
  return typeof data.desktopIpcSecret === 'string' ? data.desktopIpcSecret.trim() : '';
}

function loadSavedCaptureStealth() {
  const data = readConfigFile();
  if (typeof data.captureStealth === 'boolean') {
    return data.captureStealth;
  }
  return true; // Default ON: desktop pet & chat bubble are invisible to DXCam/MSS screen capture (WDA_EXCLUDEFROMCAPTURE)
}

function saveCaptureStealthToDisk(enabled) {
  const val = Boolean(enabled);
  writeConfigFile({ captureStealth: val });
  return val;
}

function applyCaptureStealth(win, enabled = loadSavedCaptureStealth()) {
  if (!win || win.isDestroyed() || typeof win.setContentProtection !== 'function') return;
  try {
    win.setContentProtection(Boolean(enabled));
  } catch {
    // Ignore on platforms that do not support WDA_EXCLUDEFROMCAPTURE
  }
}

function saveDesktopSecretToDisk(rawSecret) {
  const trimmed = String(rawSecret || '').trim();
  if (!trimmed) {
    throw new Error('請輸入 DESKTOP_IPC_SECRET');
  }
  writeConfigFile({ desktopIpcSecret: trimmed });
  return trimmed;
}

function buildSetupHtml(currentUrl = '', hasSavedSecret = false) {
  const displayUrl = currentUrl ? currentUrl.replace(/[?&]mode=desktop\b/i, '').replace(/\?$/, '') : '';
  const secretHint = hasSavedSecret ? '已儲存本機 Secret（留空保持不變）' : '請填入與 Cloudflare DESKTOP_IPC_SECRET 相同的密碼';
  const html = `<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <title>Gemini 桌寵連線設定</title>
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
    .setup-card {
      width: 100%;
      height: 100%;
      background: linear-gradient(180deg, #171b2e 0%, #101322 100%);
      border: 1px solid #384166;
      border-radius: 18px;
      padding: 20px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      -webkit-app-region: drag;
      box-shadow: 0 14px 34px rgba(0, 0, 0, 0.55);
    }
    .no-drag { -webkit-app-region: no-drag; }
    .header-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    h2 {
      font-size: 16px;
      font-weight: 700;
      color: #fff;
    }
    .desc {
      font-size: 12px;
      color: #9aa3bd;
      line-height: 1.5;
      margin-top: 8px;
    }
    .field-wrap {
      margin-top: 12px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    label {
      font-size: 12px;
      color: #cfd5e6;
      font-weight: 600;
    }
    input {
      width: 100%;
      background: #0b0e19;
      color: #fff;
      border: 1px solid #323b5e;
      border-radius: 10px;
      padding: 10px 12px;
      font-size: 13px;
      outline: none;
    }
    input:focus { border-color: #7c6ff7; }
    .err {
      font-size: 11.5px;
      color: #ff7675;
      min-height: 16px;
    }
    .actions {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }
    button {
      border-radius: 10px;
      padding: 8px 14px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      border: 1px solid #323952;
      background: #23283a;
      color: #cfd5e6;
    }
    button:hover { border-color: #6c5ce7; color: #fff; }
    button.primary {
      background: #6c5ce7;
      border-color: #6c5ce7;
      color: #fff;
    }
    button.primary:hover { background: #7c6ff7; }
  </style>
</head>
<body>
  <div class="setup-card">
    <div>
      <div class="header-row">
        <h2>🐱 Gemini 桌寵 · 首次連線設定</h2>
      </div>
      <p class="desc">請輸入你的 Cloudflare Workers 部署網址。此設定僅儲存於你電腦本機的 AppData 目錄，不會寫入專案或上傳至 GitHub。</p>
      <div class="field-wrap no-drag">
        <label for="urlInput">Cloudflare Workers 網址</label>
        <input id="urlInput" type="url" placeholder="https://gemini-pet-bff.你的子網域.workers.dev" value="${displayUrl.replace(/"/g, '&quot;')}" autofocus />
      </div>
      <div class="field-wrap no-drag">
        <label for="secretInput">DESKTOP_IPC_SECRET（桌面端專屬驗證碼）</label>
        <input id="secretInput" type="password" placeholder="${secretHint.replace(/"/g, '&quot;')}" />
        <div class="err" id="errMsg"></div>
      </div>
    </div>
    <div class="actions no-drag">
      <button type="button" id="quitBtn">結束</button>
      <button type="button" class="primary" id="saveBtn">儲存並啟動桌寵</button>
    </div>
  </div>
  <script>
    const input = document.getElementById('urlInput');
    const secretInput = document.getElementById('secretInput');
    const errEl = document.getElementById('errMsg');
    const saveBtn = document.getElementById('saveBtn');
    const quitBtn = document.getElementById('quitBtn');
    const hasSavedSecret = ${hasSavedSecret ? 'true' : 'false'};

    async function submitUrl() {
      const val = input.value.trim();
      const secretVal = secretInput.value.trim();
      if (!val) {
        errEl.textContent = '請填入 Cloudflare Workers 網址';
        return;
      }
      if (!secretVal && !hasSavedSecret) {
        errEl.textContent = '請填入 DESKTOP_IPC_SECRET（需與 Cloudflare 設定相同）';
        return;
      }
      saveBtn.disabled = true;
      errEl.textContent = '';
      try {
        await window.electronPet.saveServerUrl({ url: val, desktopSecret: secretVal });
      } catch (e) {
        errEl.textContent = (e && e.message) ? e.message : '設定格式無效，請重新確認';
        saveBtn.disabled = false;
      }
    }

    saveBtn.onclick = submitUrl;
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') submitUrl();
    });
    secretInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') submitUrl();
    });
    quitBtn.onclick = () => window.close();
  </script>
</body>
</html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}

function ensurePetOnTop(win = mainWindow, shouldMoveTop = false) {
  if (!win || win.isDestroyed()) return;
  try {
    const isTop = loadSavedWindowLayer() === 'top';
    if (isTop) {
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

function applyWindowBounds(win, bounds) {
  if (!win || win.isDestroyed()) return;
  win.setResizable(true);
  win.setMinimumSize(bounds.width, bounds.height);
  win.setBounds(bounds, false);
  win.setResizable(false);
  ensurePetOnTop(win, true);
}

function getAppIconPath() {
  const icoPath = path.join(__dirname, 'assets', 'icon.ico');
  if (fs.existsSync(icoPath)) return icoPath;
  const pngPath = path.join(__dirname, 'assets', 'icon.png');
  if (fs.existsSync(pngPath)) return pngPath;
  return undefined;
}

function showPetWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (!mainWindow.isVisible()) {
    mainWindow.show();
  }
  if (mainWindow.isMinimized()) {
    mainWindow.restore();
  }
  mainWindow.focus();
  updateTrayMenu();
}

function hidePetWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isVisible()) {
    mainWindow.hide();
  }
  updateTrayMenu();
}

function togglePetWindow() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isVisible()) {
    hidePetWindow();
  } else {
    showPetWindow();
  }
}

function buildPetMenu() {
  const isVisible = Boolean(mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible());
  return Menu.buildFromTemplate([
    {
      label: isVisible ? '🔽 隱藏到系統列' : '👁️ 顯示桌寵',
      click: () => togglePetWindow(),
    },
    {
      label: isExpandedState ? '💬 收合對話泡泡' : '💬 展開對話泡泡',
      enabled: !isSetupMode,
      click: () => {
        showPetWindow();
        if (mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
          mainWindow.webContents.send('pet:toggle-panel');
        }
      },
    },
    {
      label: '⚙️ 顯示設定（Avatar / 泡泡大小）...',
      click: () => openSettingsWindow(),
    },
    {
      label: '👁️ 畫面陪伴模式',
      enabled: !isSetupMode && Boolean(visionService),
      submenu: (() => {
        const curMode = (visionService && visionService.getVisionConfig().companionMode) || 'off';
        const setMode = (nextMode) => {
          if (!visionService) return;
          const nextCfg = visionService.updateVisionConfig({ companionMode: nextMode });
          if (mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
            mainWindow.webContents.send('vision:config-updated', nextCfg);
          }
          updateTrayMenu();
        };
        return [
          { label: '⏹️ 關閉', type: 'radio', checked: curMode === 'off', click: () => setMode('off') },
          { label: '🧠 主動畫面陪伴（低耗精準 · Gemini）', type: 'radio', checked: curMode === 'standard', click: () => setMode('standard') },
        ];
      })(),
    },
    {
      label: '👻 截圖／視覺隱身（免遮擋遊戲畫面）',
      type: 'checkbox',
      checked: loadSavedCaptureStealth(),
      click: (menuItem) => {
        const nextVal = saveCaptureStealthToDisk(Boolean(menuItem.checked));
        applyCaptureStealth(mainWindow, nextVal);
        applyCaptureStealth(settingsWindow, nextVal);
        updateTrayMenu();
      },
    },
    {
      label: '🔗 更換 Cloudflare 網址 / Desktop Secret...',
      click: () => {
        showPetWindow();
        enterSetupMode(mainWindow);
      },
    },
    {
      label: '🔄 重新整理',
      click: () => {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.reload();
        }
      },
    },
    { type: 'separator' },
    {
      label: '❌ 結束桌寵',
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
}

function updateTrayMenu() {
  if (!tray || tray.isDestroyed()) return;
  tray.setContextMenu(buildPetMenu());
}

function createTray() {
  if (tray && !tray.isDestroyed()) return tray;
  const iconPath = getAppIconPath();
  const icon = iconPath ? nativeImage.createFromPath(iconPath) : nativeImage.createEmpty();
  tray = new Tray(icon);
  tray.setToolTip('Gemini 桌寵');
  tray.on('click', () => togglePetWindow());
  tray.on('double-click', () => showPetWindow());
  updateTrayMenu();
  return tray;
}

function enterSetupMode(win) {
  if (!win || win.isDestroyed()) return;
  isSetupMode = true;
  isExpandedState = false;
  const currentUrl = loadSavedServerUrl();
  const hasSavedSecret = Boolean(loadSavedDesktopSecret());
  win.setIgnoreMouseEvents(false);
  win.setResizable(true);
  win.setMinimumSize(SETUP_WIDTH, SETUP_HEIGHT);
  win.setSize(SETUP_WIDTH, SETUP_HEIGHT);
  win.center();
  win.setResizable(false);
  win.loadURL(buildSetupHtml(currentUrl, hasSavedSecret));
  updateTrayMenu();
}

function applyDisplaySettingsToPetWindow(win, settings = loadSavedSettings()) {
  if (!win || win.isDestroyed() || isSetupMode) return;
  const safe = sanitizeSettings(settings);
  const scaleFactor = Math.max(1, safe.avatarScale, safe.bubbleScale);
  const targetWidth = Math.round(PET_WIDTH * scaleFactor);
  const targetHeight = Math.round(PET_HEIGHT * scaleFactor);
  const bounds = win.getBounds();
  const right = bounds.x + bounds.width;
  const bottom = bounds.y + bounds.height;
  const clamped = clampPositionToWorkArea(right - targetWidth, bottom - targetHeight, targetWidth, targetHeight);

  applyWindowBounds(win, {
    x: clamped.x,
    y: clamped.y,
    width: targetWidth,
    height: targetHeight,
  });
  scheduleSaveWindowBounds(win);

  win.webContents.send('pet:display-settings', {
    ...safe,
    windowLayer: loadSavedWindowLayer(),
  });
}

function openSettingsWindow() {
  if (settingsWindow && !settingsWindow.isDestroyed()) {
    settingsWindow.show();
    settingsWindow.focus();
    return settingsWindow;
  }

  const workArea = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workAreaSize;
  const maxFitHeight = Math.max(460, Math.min(SETTINGS_HEIGHT, workArea.height - 40));

  settingsWindow = new BrowserWindow({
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
    icon: getAppIconPath(),
    backgroundColor: '#00000000',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  settingsWindow.on('closed', () => {
    settingsWindow = null;
  });

  applyCaptureStealth(settingsWindow, loadSavedCaptureStealth());
  settingsWindow.loadURL(buildSettingsHtml(loadSavedSettings(), DEFAULT_SETTINGS));
  return settingsWindow;
}

function launchPetDesktopUrl(win, targetUrl) {
  if (!win || win.isDestroyed()) return;
  isSetupMode = false;
  isExpandedState = false;
  const savedSettings = loadSavedSettings();
  const scaleFactor = Math.max(1, savedSettings.avatarScale, savedSettings.bubbleScale);
  const initWidth = Math.round(PET_WIDTH * scaleFactor);
  const initHeight = Math.round(PET_HEIGHT * scaleFactor);
  const savedPos = loadSavedWindowPosition();
  const primaryWorkArea = screen.getPrimaryDisplay().workArea;
  const fallbackX = Math.round(primaryWorkArea.x + primaryWorkArea.width - initWidth - 32);
  const fallbackY = Math.round(primaryWorkArea.y + primaryWorkArea.height - initHeight - 32);
  const clamped = clampPositionToWorkArea(
    savedPos ? savedPos.x : fallbackX,
    savedPos ? savedPos.y : fallbackY,
    initWidth,
    initHeight
  );

  applyWindowBounds(win, {
    x: clamped.x,
    y: clamped.y,
    width: initWidth,
    height: initHeight,
  });
  win.setIgnoreMouseEvents(true, { forward: true });
  win.loadURL(targetUrl);
  updateTrayMenu();
}

function createPetWindow() {
  const initialLayerTop = loadSavedWindowLayer() === 'top';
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
    icon: getAppIconPath(),
    backgroundColor: '#00000000',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  ensurePetOnTop(mainWindow, initialLayerTop);
  applyCaptureStealth(mainWindow, loadSavedCaptureStealth());
  mainWindow.on('show', () => {
    ensurePetOnTop(mainWindow, true);
    applyCaptureStealth(mainWindow, loadSavedCaptureStealth());
    updateTrayMenu();
  });
  mainWindow.on('blur', () => {
    if (!isSetupMode) {
      ensurePetOnTop(mainWindow, false);
    }
  });
  mainWindow.on('always-on-top-changed', (_event, isAlwaysOnTop) => {
    if (!isAlwaysOnTop && !isSetupMode && loadSavedWindowLayer() === 'top') {
      ensurePetOnTop(mainWindow, true);
    }
  });
  mainWindow.on('hide', updateTrayMenu);
  mainWindow.on('close', (event) => {
    if (!isQuitting && !isSetupMode) {
      event.preventDefault();
      hidePetWindow();
    }
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isSafeHttpUrl(url)) {
      shell.openExternal(url).catch(() => {});
    }
    return { action: 'deny' };
  });

  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (isSetupMode && url.startsWith('data:text/html')) {
      return;
    }
    const savedUrl = loadSavedServerUrl();
    if (savedUrl && isSameServerOrigin(url, savedUrl)) {
      return;
    }
    event.preventDefault();
    if (isSafeHttpUrl(url)) {
      shell.openExternal(url).catch(() => {});
    }
  });

  mainWindow.webContents.on('did-finish-load', () => {
    if (!isSetupMode) {
      applyDisplaySettingsToPetWindow(mainWindow, loadSavedSettings());
      if (waService) {
        mainWindow.webContents.send('wa:status', waService.getStatus());
      }
    }
  });

  mainWindow.webContents.on('context-menu', () => {
    buildPetMenu().popup({ window: mainWindow });
  });

  const savedUrl = loadSavedServerUrl();
  const savedSecret = loadSavedDesktopSecret();
  if (savedUrl && savedSecret) {
    launchPetDesktopUrl(mainWindow, savedUrl);
  } else {
    enterSetupMode(mainWindow);
  }

  return mainWindow;
}

ipcMain.on('pet:set-expanded', (event, expanded) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  isExpandedState = Boolean(expanded);
  ensurePetOnTop(mainWindow, true);
  updateTrayMenu();
});

ipcMain.on('pet:set-ignore-mouse', (event, ignore) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  if (ignore) {
    mainWindow.setIgnoreMouseEvents(true, { forward: true });
  } else {
    mainWindow.setIgnoreMouseEvents(false);
  }
  ensurePetOnTop(mainWindow, false);
});

ipcMain.on('pet:ensure-on-top', (event) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  ensurePetOnTop(mainWindow, true);
});

ipcMain.on('pet:set-window-layer', (event, layer) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  const normalized = saveWindowLayerToDisk(layer);
  ensurePetOnTop(mainWindow, normalized === 'top');
});

ipcMain.on('pet:move-by', (event, delta) => {
  if (!assertTrustedIpcSender(event) || !delta) return;
  const dx = Number(delta.dx) || 0;
  const dy = Number(delta.dy) || 0;
  if (dx === 0 && dy === 0) return;
  const [x, y] = mainWindow.getPosition();
  mainWindow.setPosition(Math.round(x + dx), Math.round(y + dy), false);
  scheduleSaveWindowBounds(mainWindow);
});

ipcMain.on('pet:open-external', (event, rawUrl) => {
  if (!assertTrustedIpcSender(event)) return;
  if (isSafeHttpUrl(rawUrl)) {
    shell.openExternal(String(rawUrl)).catch(() => {});
  }
});

ipcMain.on('pet:open-url-setup', (event) => {
  if (!assertTrustedIpcSender(event, { allowSetup: true })) return;
  if (mainWindow && !mainWindow.isDestroyed()) {
    enterSetupMode(mainWindow);
  }
});

ipcMain.handle('pet:save-server-url', (event, payload) => {
  if (!assertTrustedIpcSender(event, { allowSetup: true })) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  const rawUrl = typeof payload === 'string' ? payload : payload?.url;
  const rawSecret = typeof payload === 'object' && payload ? payload.desktopSecret : '';
  const normalized = saveServerUrlToDisk(rawUrl);
  if (typeof rawSecret === 'string' && rawSecret.trim()) {
    saveDesktopSecretToDisk(rawSecret);
  } else if (!loadSavedDesktopSecret()) {
    throw new Error('請填入 DESKTOP_IPC_SECRET（需與 Cloudflare 設定相同）');
  }
  if (mainWindow && !mainWindow.isDestroyed()) {
    launchPetDesktopUrl(mainWindow, normalized);
  }
  return { ok: true, url: normalized };
});

ipcMain.handle('pet:get-settings', (event) => {
  if (!assertTrustedIpcSender(event, { allowSettings: true })) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  return loadSavedSettings();
});

ipcMain.handle('pet:save-settings', (event, rawSettings) => {
  if (!assertTrustedIpcSender(event, { allowSettings: true })) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  const saved = saveSettingsToDisk(rawSettings);
  applyDisplaySettingsToPetWindow(mainWindow, saved);
  return saved;
});

ipcMain.handle('pet:reset-settings', (event) => {
  if (!assertTrustedIpcSender(event, { allowSettings: true })) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  const reset = resetSettingsOnDisk();
  applyDisplaySettingsToPetWindow(mainWindow, reset);
  return reset;
});

ipcMain.on('pet:open-settings', (event) => {
  if (!assertTrustedIpcSender(event)) return;
  openSettingsWindow();
});

ipcMain.handle('pet:load-live2d-bundle', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  try {
    const jsPath = path.join(LIVE2D_ASSETS_DIR, LIVE2D_REQUIRED_FILES.js);
    const wasmPath = path.join(LIVE2D_ASSETS_DIR, LIVE2D_REQUIRED_FILES.wasm);
    const rigPath = path.join(LIVE2D_ASSETS_DIR, LIVE2D_REQUIRED_FILES.rig);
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
});

ipcMain.handle('wa:connect', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!waService) return { status: 'disconnected' };
  return waService.connect();
});

ipcMain.handle('wa:disconnect', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!waService) return { status: 'disconnected' };
  return waService.disconnect();
});

ipcMain.handle('wa:get-status', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!waService) return { status: 'disconnected' };
  return waService.getStatus();
});

ipcMain.handle('vision:capture-context', (event, opts) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return { ok: false, error: '視覺服務尚未初始化' };
  return visionService.captureScreenContext(opts || {});
});

ipcMain.handle('vision:check-status', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return { online: false, modelReady: false, error: '視覺服務尚未初始化' };
  return visionService.checkStatus();
});

ipcMain.handle('vision:get-config', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return null;
  return visionService.getVisionConfig();
});

ipcMain.handle('vision:save-config', (event, cfg) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return null;
  const saved = visionService.updateVisionConfig(cfg);
  updateTrayMenu();
  return saved;
});

ipcMain.handle('vision:open-hints-file', async (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return { ok: false, error: '視覺服務尚未初始化' };
  const ensured = visionService.ensureAppHintsFile();
  if (!ensured || !ensured.filePath) {
    return { ok: false, error: '無法取得本機規則檔路徑' };
  }
  try {
    const openErr = await shell.openPath(ensured.filePath);
    if (openErr) {
      shell.showItemInFolder(ensured.filePath);
    }
    return { ok: true, filePath: ensured.filePath, created: Boolean(ensured.created) };
  } catch (err) {
    return {
      ok: false,
      filePath: ensured.filePath,
      error: err instanceof Error ? err.message : String(err),
    };
  }
});

ipcMain.handle('vision:reload-hints-file', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return null;
  return visionService.reloadAppHints();
});

ipcMain.handle('vision:open-vlm-prompts-file', async (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return { ok: false, error: '視覺服務尚未初始化' };
  const ensured = visionService.ensureVlmPromptsFile();
  if (!ensured || !ensured.filePath) {
    return { ok: false, error: '無法取得 VLM 提示詞檔路徑' };
  }
  try {
    const openErr = await shell.openPath(ensured.filePath);
    if (openErr) shell.showItemInFolder(ensured.filePath);
    return { ok: true, filePath: ensured.filePath, created: Boolean(ensured.created) };
  } catch (err) {
    return { ok: false, filePath: ensured.filePath, error: err instanceof Error ? err.message : String(err) };
  }
});

ipcMain.handle('vision:open-pet-style-file', async (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return { ok: false, error: '視覺服務尚未初始化' };
  const ensured = visionService.ensurePetStyleFile();
  if (!ensured || !ensured.filePath) {
    return { ok: false, error: '無法取得桌寵風格檔路徑' };
  }
  try {
    const openErr = await shell.openPath(ensured.filePath);
    if (openErr) shell.showItemInFolder(ensured.filePath);
    return { ok: true, filePath: ensured.filePath, created: Boolean(ensured.created) };
  } catch (err) {
    return { ok: false, filePath: ensured.filePath, error: err instanceof Error ? err.message : String(err) };
  }
});

ipcMain.handle('vision:get-pet-style-prompt', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return null;
  return visionService.getPetStylePrompt();
});

ipcMain.handle('vision:test-proactive', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return { ok: false, error: '視覺服務尚未初始化' };
  const realStaySec = lastWinChangedAt > 0 ? Math.max(0, Math.round((Date.now() - lastWinChangedAt) / 1000)) : 0;
  return visionService.evaluateProactiveScreen({ force: true, windowStaySec: realStaySec });
});

ipcMain.handle('vision:local-react', (event, payload) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService) return { ok: false, should_react: false, error: '視覺服務尚未初始化' };
  return visionService.generateLocalScreenReaction(payload || {});
});

ipcMain.handle('vision:report-outcome', (event, payload) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService || typeof visionService.reportProactiveOutcome !== 'function') {
    return { ok: false };
  }
  return visionService.reportProactiveOutcome(payload || {});
});

ipcMain.handle('vision:atlas-job-complete', (event, payload) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!visionService || typeof visionService.completeAtlasJob !== 'function') {
    return { ok: false, error: '視覺服務尚未初始化' };
  }
  const jobId = payload && typeof payload.jobId === 'string' ? payload.jobId : '';
  const result = payload && typeof payload.result === 'object' ? payload.result : {};
  return visionService.completeAtlasJob(jobId, result);
});

ipcMain.handle('actions:execute', (event, actions) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!DESKTOP_CONTROL_ENABLED || !actionsService) {
    return (Array.isArray(actions) ? actions : []).map((a) => ({
      call_id: String(a?.call_id || ''),
      tool: String(a?.tool || ''),
      result: { ok: false, disabled: true, error: '電腦操控功能暫時停用中' },
    }));
  }
  return actionsService.executePendingActions(actions);
});

ipcMain.handle('actions:get-config', (event) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!DESKTOP_CONTROL_ENABLED || !actionsService) {
    return { enabled: false, guiEnabled: false, workspaceDir: '', disabled: true };
  }
  return actionsService.getActionsConfig();
});

ipcMain.handle('actions:save-config', (event, cfg) => {
  if (!assertTrustedIpcSender(event)) {
    throw new Error('未授權的 IPC 呼叫來源');
  }
  if (!DESKTOP_CONTROL_ENABLED || !actionsService) {
    return { enabled: false, guiEnabled: false, workspaceDir: '', disabled: true };
  }
  return actionsService.updateActionsConfig(cfg);
});

async function runAtlasJobPoll() {
  if (isAtlasJobPollRunning || isQuitting || isSetupMode || !visionService) return;
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (typeof visionService.popAtlasJob !== 'function') return;

  isAtlasJobPollRunning = true;
  try {
    // Self-heal whichever companion mode is active, and pause when user is idle >= 180s or chat drawer is open
    const cfg = visionService.getVisionConfig();
    let isIdle = false;
    try {
      isIdle = powerMonitor.getSystemIdleTime() >= 180;
    } catch {
      isIdle = false;
    }
    if (typeof visionService.setProactivePaused === 'function') {
      visionService.setProactivePaused(Boolean(isIdle || isExpandedState)).catch(() => {});
    }
    if (
      cfg.companionMode === 'standard' &&
      typeof visionService.isStreamWatcherActive === 'function' &&
      !visionService.isStreamWatcherActive() &&
      typeof visionService.syncStreamWatcher === 'function'
    ) {
      await visionService.syncStreamWatcher(true).catch(() => {});
    }
    const job = await visionService.popAtlasJob();
    if (typeof visionService.getGameForegroundState === 'function') {
      const fgState = visionService.getGameForegroundState();
      const nextPerfActive = Boolean(cfg.companionMode === 'standard' && fgState && fgState.active);
      const nextPerfProc = nextPerfActive ? String((fgState && fgState.process) || '') : '';
      const nextPerfKey = `${nextPerfActive ? '1' : '0'}|${nextPerfProc}`;
      if (nextPerfKey !== lastGamePerfModeKey) {
        lastGamePerfModeKey = nextPerfKey;
        mainWindow.webContents.send('pet:game-perf-mode', {
          active: nextPerfActive,
          process: nextPerfProc,
        });
      }
    }
    if (job && job.job_id && mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
      mainWindow.webContents.send('vision:atlas-job', job);
    }
  } catch {
    // ignore transient sidecar errors
  } finally {
    isAtlasJobPollRunning = false;
  }
}

async function runStreamEventPoll() {
  if (isStreamPollRunning || isQuitting || isSetupMode || isExpandedState || !visionService) return;
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const cfg = visionService.getVisionConfig();
  if (cfg.companionMode !== 'standard') return;

  try {
    if (powerMonitor.getSystemIdleTime() >= 180) return;
  } catch {
    // ignore
  }

  isStreamPollRunning = true;
  let shouldRearmImmediately = false;
  try {
    const windowStaySec = lastWinChangedAt > 0 ? (Date.now() - lastWinChangedAt) / 1000 : 0;
    const polled = await visionService.pollStreamEvent({ windowStaySec, waitSec: 12 });
    shouldRearmImmediately = Boolean(polled && polled.ok && polled.active);
    if (polled && polled.event && polled.event.should_react && polled.event.summary) {
      lastProactiveEvalAt = Date.now();
      if (mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
        mainWindow.webContents.send('vision:proactive-candidate', polled.event);
      }
    }
  } catch {
    // keep silent on transient errors
  } finally {
    isStreamPollRunning = false;
    // Immediately re-arm Long-Poll when stream watcher is active (<5ms delivery; no busy-loop when idle)
    if (shouldRearmImmediately && !isQuitting && visionService && visionService.getVisionConfig().companionMode === 'standard') {
      setTimeout(() => {
        runStreamEventPoll().catch(() => {});
      }, 80);
    }
  }
}

async function runProactiveWatchTick() {
  if (isProactiveTickRunning || isSetupMode || isExpandedState || !visionService) return;
  if (!mainWindow || mainWindow.isDestroyed()) return;

  const cfg = visionService.getVisionConfig();
  if (cfg.companionMode !== 'standard') return;

  // Defer to 2-Stage Stream Watcher when active (prevents duplicate reactions)
  if (typeof visionService.isStreamWatcherActive === 'function' && visionService.isStreamWatcherActive()) {
    return;
  }

  try {
    if (powerMonitor.getSystemIdleTime() >= 300) return;
  } catch {
    // ignore powerMonitor error
  }

  const now = Date.now();
  const cooldownMs = Math.max(30, cfg.proactiveCooldownSec || 120) * 1000;
  if (now - lastProactiveEvalAt < cooldownMs) return;

  isProactiveTickRunning = true;
  try {
    const fg = await visionService.checkForegroundWindow();
    if (fg.blockedKeyword) return;

    if (fg.windowKey !== lastObservedWinKey) {
      lastObservedWinKey = fg.windowKey;
      lastWinChangedAt = now;
    }
    const windowStaySec = (now - lastWinChangedAt) / 1000;
    const windowChangedSinceLastEval = Boolean(fg.windowKey && fg.windowKey !== lastProactiveWinKey);
    const stayedLongEnough = windowStaySec >= Math.max(cfg.proactiveCooldownSec || 120, 180);

    if (!windowChangedSinceLastEval && !stayedLongEnough) {
      return;
    }

    lastProactiveEvalAt = now;
    lastProactiveWinKey = fg.windowKey;

    const result = await visionService.evaluateProactiveScreen({
      winInfo: fg.winInfo,
      windowStaySec,
    });
    if (result && result.ok && result.should_react && result.summary) {
      if (mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
        mainWindow.webContents.send('vision:proactive-candidate', result);
      }
    }
  } catch {
    // keep watch loop silent on transient errors
  } finally {
    isProactiveTickRunning = false;
  }
}

function pushGlobalCursorGaze() {
  if (isQuitting || isSetupMode || !mainWindow || mainWindow.isDestroyed() || !mainWindow.isVisible()) return;
  try {
    const mode = sanitizeGazeTrackingMode(cachedDisplaySettings && cachedDisplaySettings.gazeTrackingMode);
    if (mode === 'off') {
      if (lastGazeSentX !== 0 || lastGazeSentY !== 0) {
        lastGazeSentX = 0;
        lastGazeSentY = 0;
        mainWindow.webContents.send('pet:cursor-gaze', { x: 0, y: 0 });
      }
      return;
    }
    const cursor = screen.getCursorScreenPoint();
    const bounds = mainWindow.getBounds();
    const avatarScale = (cachedDisplaySettings && Number(cachedDisplaySettings.avatarScale)) || 1;
    const stageWidth = Math.round(180 * avatarScale);
    const stageHeight = Math.round(200 * avatarScale);
    const petCenterX = bounds.x + bounds.width - 10 - stageWidth * 0.5;
    const petCenterY = bounds.y + bounds.height - 10 - stageHeight * 0.5;
    const headX = petCenterX;
    const headY = bounds.y + bounds.height - 10 - stageHeight * 0.65;
    if (mode === 'hover') {
      const baseRadius = sanitizeGazeRadius(cachedDisplaySettings && cachedDisplaySettings.gazeRadius);
      const gazeRadius = Math.round(baseRadius * avatarScale);
      const dx = cursor.x - petCenterX;
      const dy = cursor.y - petCenterY;
      if (dx * dx + dy * dy > gazeRadius * gazeRadius) {
        if (lastGazeSentX !== 0 || lastGazeSentY !== 0) {
          lastGazeSentX = 0;
          lastGazeSentY = 0;
          mainWindow.webContents.send('pet:cursor-gaze', { x: 0, y: 0 });
        }
        return;
      }
    }
    const rawX = (cursor.x - headX) / 560;
    const rawY = (headY - cursor.y) / 460;
    const gx = Math.round(Math.max(-1, Math.min(1, rawX)) * 1000) / 1000;
    const gy = Math.round(Math.max(-1, Math.min(1, rawY)) * 1000) / 1000;
    if (
      lastGazeSentX !== null &&
      lastGazeSentY !== null &&
      Math.abs(gx - lastGazeSentX) < 0.008 &&
      Math.abs(gy - lastGazeSentY) < 0.008
    ) {
      return;
    }
    lastGazeSentX = gx;
    lastGazeSentY = gy;
    mainWindow.webContents.send('pet:cursor-gaze', { x: gx, y: gy });
  } catch {
    // ignore transient display query errors
  }
}

app.on('before-quit', () => {
  isQuitting = true;
  if (proactiveWatchTimer) {
    clearInterval(proactiveWatchTimer);
    proactiveWatchTimer = null;
  }
  if (streamPollTimer) {
    clearInterval(streamPollTimer);
    streamPollTimer = null;
  }
  if (atlasJobTimer) {
    clearInterval(atlasJobTimer);
    atlasJobTimer = null;
  }
  if (cursorGazeTimer) {
    clearInterval(cursorGazeTimer);
    cursorGazeTimer = null;
  }
  if (visionService && typeof visionService.stop === 'function') {
    visionService.stop();
  }
  if (waService) {
    waService.stop();
  }
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin' && (isQuitting || isSetupMode || !tray)) {
    app.quit();
  }
});

app.whenReady().then(() => {
  if (!gotSingleInstanceLock) return;
  waService = createWhatsAppService({
    userDataDir: app.getPath('userData'),
    onStatus: (statusPayload) => {
      if (mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
        mainWindow.webContents.send('wa:status', statusPayload);
      }
    },
    onAlert: (alertPayload) => {
      if (mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
        mainWindow.webContents.send('wa:alert', alertPayload);
      }
    },
  });
  visionService = createScreenVisionService({
    getConfig: () => readConfigFile().visionConfig,
    saveConfig: (nextVisionConfig) => writeConfigFile({ visionConfig: nextVisionConfig }),
    getMainWindow: () => mainWindow,
    documentsDir: app.getPath('documents'),
  });
  actionsService = DESKTOP_CONTROL_ENABLED
    ? createLocalActionsService({
        getConfig: () => readConfigFile().actionsConfig,
        saveConfig: (nextActionsConfig) => writeConfigFile({ actionsConfig: nextActionsConfig }),
        getMainWindow: () => mainWindow,
        getVisionService: () => visionService,
        documentsDir: app.getPath('documents'),
        userDataDir: app.getPath('userData'),
        onProgress: (progressPayload) => {
          if (mainWindow && !mainWindow.isDestroyed() && !isSetupMode) {
            mainWindow.webContents.send('actions:progress', progressPayload);
          }
        },
      })
    : null;
  createTray();
  createPetWindow();
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.session.webRequest.onBeforeSendHeaders((details, callback) => {
      const requestHeaders = { ...details.requestHeaders };
      const savedUrl = loadSavedServerUrl();
      const desktopSecret = loadSavedDesktopSecret();
      if (!isSetupMode && desktopSecret && savedUrl && isSameServerOrigin(details.url, savedUrl)) {
        try {
          if (new URL(details.url).pathname.startsWith('/v1/pet/')) {
            requestHeaders['X-Desktop-Client-Secret'] = desktopSecret;
          }
        } catch {
          // ignore malformed URL
        }
      }
      callback({ requestHeaders });
    });
  }
  waService.autoConnectIfLinked();
  proactiveWatchTimer = setInterval(() => {
    runProactiveWatchTick().catch(() => {});
  }, 10000);
  streamPollTimer = setInterval(() => {
    runStreamEventPoll().catch(() => {});
  }, 2500);
  atlasJobTimer = setInterval(() => {
    runAtlasJobPoll().catch(() => {});
  }, 2000);
  cursorGazeTimer = setInterval(() => {
    pushGlobalCursorGaze();
  }, CURSOR_GAZE_INTERVAL_MS);

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createPetWindow();
    } else {
      showPetWindow();
    }
  });
});
