const { app, BrowserWindow, ipcMain, Menu, screen, Tray, nativeImage } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const { buildSettingsHtml } = require('./settings-ui');
const { createWhatsAppService } = require('./whatsapp-service');

const PET_WIDTH = 580;
const PET_HEIGHT = 730;
const SETUP_WIDTH = 420;
const SETUP_HEIGHT = 320;
const SETTINGS_WIDTH = 440;
const SETTINGS_HEIGHT = 430;
const DEFAULT_SETTINGS = Object.freeze({
  avatarScale: 1,
  bubbleScale: 1,
});

let mainWindow = null;
let settingsWindow = null;
let tray = null;
let isExpandedState = false;
let isSetupMode = false;
let isQuitting = false;
let waService = null;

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

function normalizeDesktopUrl(raw) {
  const trimmed = String(raw || '').trim();
  if (!trimmed) return '';
  const withProto = /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
  const parsed = new URL(withProto);
  parsed.searchParams.set('mode', 'desktop');
  return parsed.toString();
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

function sanitizeSettings(raw) {
  const src = raw && typeof raw === 'object' ? raw : {};
  return {
    avatarScale: clampScale(src.avatarScale, 0.5, 2.0, DEFAULT_SETTINGS.avatarScale),
    bubbleScale: clampScale(src.bubbleScale, 0.6, 1.8, DEFAULT_SETTINGS.bubbleScale),
  };
}

function loadSavedSettings() {
  const data = readConfigFile();
  return sanitizeSettings(data.settings);
}

function saveSettingsToDisk(rawSettings) {
  const sanitized = sanitizeSettings(rawSettings);
  writeConfigFile({ settings: sanitized });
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

function buildSetupHtml(currentUrl = '') {
  const displayUrl = currentUrl ? currentUrl.replace(/[?&]mode=desktop\b/i, '').replace(/\?$/, '') : '';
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
    const errEl = document.getElementById('errMsg');
    const saveBtn = document.getElementById('saveBtn');
    const quitBtn = document.getElementById('quitBtn');

    async function submitUrl() {
      const val = input.value.trim();
      if (!val) {
        errEl.textContent = '請填入 Cloudflare Workers 網址';
        return;
      }
      saveBtn.disabled = true;
      errEl.textContent = '';
      try {
        await window.electronPet.saveServerUrl(val);
      } catch (e) {
        errEl.textContent = (e && e.message) ? e.message : '網址格式無效，請重新確認';
        saveBtn.disabled = false;
      }
    }

    saveBtn.onclick = submitUrl;
    input.addEventListener('keydown', (e) => {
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
    win.setAlwaysOnTop(true, 'screen-saver');
    if (shouldMoveTop && win.isVisible() && typeof win.moveTop === 'function') {
      win.moveTop();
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
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.webContents
            .executeJavaScript('window.togglePetChatPanel && window.togglePetChatPanel();')
            .catch(() => {});
        }
      },
    },
    {
      label: '⚙️ 顯示設定（Avatar / 泡泡大小）...',
      click: () => openSettingsWindow(),
    },
    {
      label: '🔗 更換 Cloudflare 連線網址...',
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
  win.setIgnoreMouseEvents(false);
  win.setResizable(true);
  win.setMinimumSize(SETUP_WIDTH, SETUP_HEIGHT);
  win.setSize(SETUP_WIDTH, SETUP_HEIGHT);
  win.center();
  win.setResizable(false);
  win.loadURL(buildSetupHtml(currentUrl));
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
  const workArea = screen.getDisplayMatching(bounds).workArea;
  const newX = Math.max(workArea.x, Math.round(right - targetWidth));
  const newY = Math.max(workArea.y, Math.round(bottom - targetHeight));

  applyWindowBounds(win, {
    x: newX,
    y: newY,
    width: targetWidth,
    height: targetHeight,
  });

  const payload = JSON.stringify(safe);
  win.webContents
    .executeJavaScript(`(() => {
      const s = ${payload};
      const avatarScale = Number(s.avatarScale) || 1;
      const bubbleScale = Number(s.bubbleScale) || 1;
      const root = document.documentElement;

      root.style.setProperty('--pet-avatar-scale', String(avatarScale));
      root.style.setProperty('--desktop-chat-bubble-scale', String(bubbleScale));

      let styleEl = document.getElementById('electron-pet-custom-scale');
      if (!styleEl) {
        styleEl = document.createElement('style');
        styleEl.id = 'electron-pet-custom-scale';
        document.head.appendChild(styleEl);
      }

      const stageWidth = Math.round(180 * avatarScale);
      const stageHeight = Math.round(200 * avatarScale);
      const bubbleRight = Math.max(10, Math.round(10 + stageWidth - 15));

      styleEl.textContent = \`
        :root {
          --pet-avatar-scale: \${avatarScale};
          --desktop-chat-bubble-scale: \${bubbleScale};
        }

        /* 1. Desktop Standee Avatar (桌寵立繪舞台) */
        #petStage,
        body.mode-desktop #petStage,
        .pet-stage {
          width: \${stageWidth}px !important;
          height: \${stageHeight}px !important;
          min-width: \${stageWidth}px !important;
          min-height: \${stageHeight}px !important;
          max-width: \${stageWidth}px !important;
          max-height: \${stageHeight}px !important;
          right: 10px !important;
          bottom: 10px !important;
          transform-origin: center bottom !important;
        }

        #petStageAvatarWrap,
        .pet-stage-avatar-wrap {
          width: 100% !important;
          height: 100% !important;
          max-width: 100% !important;
          max-height: 100% !important;
          display: flex !important;
          align-items: center !important;
          justify-content: center !important;
        }

        #petAvatarImg,
        .pet-avatar-img {
          width: 100% !important;
          height: 100% !important;
          max-width: 100% !important;
          max-height: 100% !important;
          object-fit: contain !important;
        }

        /* 2. Chat Bubble Header Avatar (對話框頭像 / Emoji) */
        body.mode-desktop .desktop-chat-bubble .avatar,
        .pet-info .avatar,
        #petEmoji {
          width: calc(34px * \${avatarScale}) !important;
          height: calc(34px * \${avatarScale}) !important;
          font-size: calc(18px * \${avatarScale}) !important;
        }

        /* 3. Desktop Chat Bubble (對話泡泡整體縮放與相對立繪定位) */
        #desktopChatBubble,
        .desktop-chat-bubble,
        [data-desktop-chat-bubble] {
          zoom: \${bubbleScale} !important;
          right: calc(\${bubbleRight}px / \${bubbleScale}) !important;
          transform-origin: bottom right !important;
        }
      \`;

      // 直接對現有 DOM 元素附加 inline style 與屬性，確保即刻生效不被覆蓋
      const petStage = document.getElementById('petStage');
      if (petStage) {
        petStage.style.setProperty('width', stageWidth + 'px', 'important');
        petStage.style.setProperty('height', stageHeight + 'px', 'important');
        petStage.style.setProperty('min-width', stageWidth + 'px', 'important');
        petStage.style.setProperty('min-height', stageHeight + 'px', 'important');
        petStage.style.setProperty('max-width', stageWidth + 'px', 'important');
        petStage.style.setProperty('max-height', stageHeight + 'px', 'important');
      }

      const petAvatarImg = document.getElementById('petAvatarImg');
      if (petAvatarImg) {
        petAvatarImg.style.setProperty('width', '100%', 'important');
        petAvatarImg.style.setProperty('height', '100%', 'important');
        petAvatarImg.style.setProperty('object-fit', 'contain', 'important');
      }

      const desktopChatBubble = document.getElementById('desktopChatBubble');
      if (desktopChatBubble) {
        desktopChatBubble.style.setProperty('zoom', String(bubbleScale), 'important');
        desktopChatBubble.style.setProperty('right', (bubbleRight / bubbleScale) + 'px', 'important');
      }

      window.dispatchEvent(new CustomEvent('electron-pet-settings', { detail: s }));
    })();`)
    .catch(() => {});
}

function openSettingsWindow() {
  if (settingsWindow && !settingsWindow.isDestroyed()) {
    settingsWindow.show();
    settingsWindow.focus();
    return settingsWindow;
  }

  settingsWindow = new BrowserWindow({
    width: SETTINGS_WIDTH,
    height: SETTINGS_HEIGHT,
    transparent: true,
    frame: false,
    resizable: false,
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
  const primaryDisplay = screen.getPrimaryDisplay();
  const workArea = primaryDisplay.workArea;
  const startX = Math.round(workArea.x + workArea.width - initWidth - 32);
  const startY = Math.round(workArea.y + workArea.height - initHeight - 32);

  applyWindowBounds(win, {
    x: startX,
    y: startY,
    width: initWidth,
    height: initHeight,
  });
  win.setIgnoreMouseEvents(true, { forward: true });
  win.loadURL(targetUrl);
  updateTrayMenu();
}

function createPetWindow() {
  mainWindow = new BrowserWindow({
    width: PET_WIDTH,
    height: PET_HEIGHT,
    minWidth: PET_WIDTH,
    minHeight: PET_HEIGHT,
    transparent: true,
    frame: false,
    alwaysOnTop: true,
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

  mainWindow.setAlwaysOnTop(true, 'screen-saver');
  mainWindow.on('show', () => {
    ensurePetOnTop(mainWindow, true);
    updateTrayMenu();
  });
  mainWindow.on('blur', () => {
    if (!isSetupMode) {
      ensurePetOnTop(mainWindow, false);
    }
  });
  mainWindow.on('always-on-top-changed', (_event, isAlwaysOnTop) => {
    if (!isAlwaysOnTop && !isSetupMode) {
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
  if (savedUrl) {
    launchPetDesktopUrl(mainWindow, savedUrl);
  } else {
    enterSetupMode(mainWindow);
  }

  return mainWindow;
}

ipcMain.on('pet:set-expanded', (_event, expanded) => {
  if (!mainWindow || mainWindow.isDestroyed() || isSetupMode) return;
  isExpandedState = Boolean(expanded);
  ensurePetOnTop(mainWindow, true);
  updateTrayMenu();
});

ipcMain.on('pet:set-ignore-mouse', (_event, ignore) => {
  if (!mainWindow || mainWindow.isDestroyed() || isSetupMode) return;
  if (ignore) {
    mainWindow.setIgnoreMouseEvents(true, { forward: true });
  } else {
    mainWindow.setIgnoreMouseEvents(false);
  }
  ensurePetOnTop(mainWindow, false);
});

ipcMain.on('pet:ensure-on-top', () => {
  if (!mainWindow || mainWindow.isDestroyed() || isSetupMode) return;
  ensurePetOnTop(mainWindow, true);
});

ipcMain.on('pet:move-by', (_event, delta) => {
  if (!mainWindow || mainWindow.isDestroyed() || !delta) return;
  const dx = Number(delta.dx) || 0;
  const dy = Number(delta.dy) || 0;
  if (dx === 0 && dy === 0) return;
  const [x, y] = mainWindow.getPosition();
  mainWindow.setPosition(Math.round(x + dx), Math.round(y + dy), false);
});

ipcMain.on('pet:open-url-setup', () => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    enterSetupMode(mainWindow);
  }
});

ipcMain.handle('pet:save-server-url', (_event, rawUrl) => {
  const normalized = saveServerUrlToDisk(rawUrl);
  if (mainWindow && !mainWindow.isDestroyed()) {
    launchPetDesktopUrl(mainWindow, normalized);
  }
  return { ok: true, url: normalized };
});

ipcMain.handle('pet:get-settings', () => {
  return loadSavedSettings();
});

ipcMain.handle('pet:save-settings', (_event, rawSettings) => {
  const saved = saveSettingsToDisk(rawSettings);
  applyDisplaySettingsToPetWindow(mainWindow, saved);
  return saved;
});

ipcMain.handle('pet:reset-settings', () => {
  const reset = resetSettingsOnDisk();
  applyDisplaySettingsToPetWindow(mainWindow, reset);
  return reset;
});

ipcMain.on('pet:open-settings', () => {
  openSettingsWindow();
});

ipcMain.handle('wa:connect', () => {
  if (!waService) return { status: 'disconnected' };
  return waService.connect();
});

ipcMain.handle('wa:disconnect', () => {
  if (!waService) return { status: 'disconnected' };
  return waService.disconnect();
});

ipcMain.handle('wa:get-status', () => {
  if (!waService) return { status: 'disconnected' };
  return waService.getStatus();
});

app.on('before-quit', () => {
  isQuitting = true;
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
  createTray();
  createPetWindow();
  waService.autoConnectIfLinked();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createPetWindow();
    } else {
      showPetWindow();
    }
  });
});
