/**
 * Electron main-process entrypoint, lifecycle wiring, and IPC/event contract facade.
 * Public contracts: DESKTOP_CONTROL_ENABLED flag, all 32 ipcMain handlers, and all 10 webContents.send channels live here verbatim.
 * Invariant: Delegates config, window, tray, gaze, and background polling mechanics to lib/main/*.js (one-way deps).
 */
const { app, BrowserWindow, ipcMain, shell } = require('electron');
const path = require('node:path');
const { createWhatsAppService } = require('./whatsapp-service');
const { createScreenVisionService } = require('./screen-vision-service');
const { createLocalActionsService } = require('./local-actions-service');
const { isSafeHttpUrl, isSameServerOrigin, isTrustedIpcSender, createConfigStore } = require('./lib/main/config-store');
const {
  applyCaptureStealth,
  getAppIconPath,
  createBoundsSaver,
  createSettingsBrowserWindow,
  openEnsuredFile,
  readLive2dBundle,
} = require('./lib/main/window-helpers');
const { createPetWindowController } = require('./lib/main/pet-window-controller');
const { buildPetMenu, createTray } = require('./lib/main/tray-menu');
const { CURSOR_GAZE_INTERVAL_MS, createGazeTracker } = require('./lib/main/gaze-tracker');
const { createRuntimeLoops } = require('./lib/main/runtime-loops');

// 暫時停用本機電腦操控權限（含 IPC 與動作執行服務）；待功能完善後改回 true 即可重新啟用
const DESKTOP_CONTROL_ENABLED = false;
const LIVE2D_ASSETS_DIR = path.join(__dirname, 'assets', 'live2d');
const LIVE2D_REQUIRED_FILES = Object.freeze({ js: 'p2l.js', wasm: 'p2l_runtime.wasm', rig: 'gemini_pet_chibi.p2lrt' });
const UNAUTHORIZED_IPC_ERR = '未授權的 IPC 呼叫來源';

let settingsWindow = null;
let tray = null;
let isExpandedState = false;
let isSetupMode = false;
let isQuitting = false;
let waService = null;
let visionService = null;
let actionsService = null;
let proactiveWatchTimer = null;
let streamPollTimer = null;
let atlasJobTimer = null;
let cursorGazeTimer = null;

const configStore = createConfigStore({ app });
const scheduleSaveWindowBounds = createBoundsSaver(configStore, () => isSetupMode);
const gazeTracker = createGazeTracker();
const petWin = createPetWindowController({
  rootDir: __dirname,
  configStore,
  scheduleSaveWindowBounds,
  getState: () => ({ isQuitting, isSetupMode, isExpandedState }),
  setSetupMode: (v) => { isSetupMode = Boolean(v); },
  setExpandedState: (v) => { isExpandedState = Boolean(v); },
  onTrayUpdate: () => updateTrayMenu(),
  onDisplaySettings: (payload) => {
    const win = petWin.getMainWindow();
    if (win && !win.isDestroyed()) win.webContents.send('pet:display-settings', payload);
  },
  onDidFinishLoadReady: (win) => {
    if (waService) win.webContents.send('wa:status', waService.getStatus());
  },
  onContextMenu: (win) => buildMainMenu().popup({ window: win }),
});
const runtimeLoops = createRuntimeLoops({
  getState: () => ({ isQuitting, isSetupMode, isExpandedState }),
  getMainWindow: petWin.getMainWindow,
  getVisionService: () => visionService,
  onGamePerfMode: (payload) => {
    const win = petWin.getMainWindow();
    if (win && !win.isDestroyed()) win.webContents.send('pet:game-perf-mode', payload);
  },
  onAtlasJob: (job) => {
    const win = petWin.getMainWindow();
    if (win && !win.isDestroyed() && !isSetupMode) win.webContents.send('vision:atlas-job', job);
  },
  onProactiveCandidate: (eventPayload) => {
    const win = petWin.getMainWindow();
    if (win && !win.isDestroyed() && !isSetupMode) win.webContents.send('vision:proactive-candidate', eventPayload);
  },
});

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on('second-instance', () => petWin.showPetWindow());
}

function assertTrustedIpcSender(event, options = {}) {
  return isTrustedIpcSender(event, {
    mainWindow: petWin.getMainWindow(),
    settingsWindow,
    isSetupMode,
    savedServerUrl: configStore.loadSavedServerUrl(),
    allowSetup: options.allowSetup,
    allowSettings: options.allowSettings,
  });
}

function openSettingsWindow() {
  if (settingsWindow && !settingsWindow.isDestroyed()) {
    settingsWindow.show();
    settingsWindow.focus();
    return settingsWindow;
  }
  settingsWindow = createSettingsBrowserWindow({
    rootDir: __dirname,
    initialSettings: configStore.loadSavedSettings(),
    captureStealth: configStore.loadSavedCaptureStealth(),
    onClosed: () => { settingsWindow = null; },
  });
  return settingsWindow;
}

function buildMainMenu() {
  const mainWindow = petWin.getMainWindow();
  const isVisible = Boolean(mainWindow && !mainWindow.isDestroyed() && mainWindow.isVisible());
  const companionMode = (visionService && visionService.getVisionConfig().companionMode) || 'off';
  return buildPetMenu({
    isVisible,
    isExpanded: isExpandedState,
    isSetupMode,
    companionMode,
    hasVisionService: Boolean(visionService),
    captureStealth: configStore.loadSavedCaptureStealth(),
    onToggleWindow: petWin.togglePetWindow,
    onTogglePanel: () => {
      petWin.showPetWindow();
      const win = petWin.getMainWindow();
      if (win && !win.isDestroyed() && !isSetupMode) win.webContents.send('pet:toggle-panel');
    },
    onOpenSettings: openSettingsWindow,
    onSetCompanionMode: (nextMode) => {
      if (!visionService) return;
      const nextCfg = visionService.updateVisionConfig({ companionMode: nextMode });
      const win = petWin.getMainWindow();
      if (win && !win.isDestroyed() && !isSetupMode) win.webContents.send('vision:config-updated', nextCfg);
      updateTrayMenu();
    },
    onToggleCaptureStealth: (checked) => {
      const nextVal = configStore.saveCaptureStealthToDisk(checked);
      applyCaptureStealth(petWin.getMainWindow(), nextVal);
      applyCaptureStealth(settingsWindow, nextVal);
      updateTrayMenu();
    },
    onOpenSetup: () => {
      petWin.showPetWindow();
      petWin.enterSetupMode();
    },
    onReload: () => {
      const win = petWin.getMainWindow();
      if (win && !win.isDestroyed()) win.reload();
    },
    onQuit: () => {
      isQuitting = true;
      app.quit();
    },
  });
}

function updateTrayMenu() {
  if (!tray || tray.isDestroyed()) return;
  tray.setContextMenu(buildMainMenu());
}

function ensureTray() {
  if (tray && !tray.isDestroyed()) return tray;
  tray = createTray({ iconPath: getAppIconPath(__dirname), onClick: petWin.togglePetWindow, onDoubleClick: petWin.showPetWindow });
  updateTrayMenu();
  return tray;
}

// Keep all 32 IPC registrations verbatim in main.js for check-contracts.mjs
ipcMain.on('pet:set-expanded', (event, expanded) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  isExpandedState = Boolean(expanded);
  petWin.syncPetOnTop(petWin.getMainWindow(), true);
  updateTrayMenu();
});
ipcMain.on('pet:set-ignore-mouse', (event, ignore) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  const win = petWin.getMainWindow();
  if (ignore) win.setIgnoreMouseEvents(true, { forward: true });
  else win.setIgnoreMouseEvents(false);
  petWin.syncPetOnTop(win, false);
});
ipcMain.on('pet:ensure-on-top', (event) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  petWin.syncPetOnTop(petWin.getMainWindow(), true);
});
ipcMain.on('pet:set-window-layer', (event, layer) => {
  if (!assertTrustedIpcSender(event) || isSetupMode) return;
  const normalized = configStore.saveWindowLayerToDisk(layer);
  petWin.syncPetOnTop(petWin.getMainWindow(), normalized === 'top');
});
ipcMain.on('pet:move-by', (event, delta) => {
  if (!assertTrustedIpcSender(event) || !delta) return;
  const dx = Number(delta.dx) || 0;
  const dy = Number(delta.dy) || 0;
  if (dx === 0 && dy === 0) return;
  const win = petWin.getMainWindow();
  const [x, y] = win.getPosition();
  win.setPosition(Math.round(x + dx), Math.round(y + dy), false);
  scheduleSaveWindowBounds(win);
});
ipcMain.on('pet:open-external', (event, rawUrl) => {
  if (!assertTrustedIpcSender(event)) return;
  if (isSafeHttpUrl(rawUrl)) shell.openExternal(String(rawUrl)).catch(() => {});
});
ipcMain.on('pet:open-url-setup', (event) => {
  if (!assertTrustedIpcSender(event, { allowSetup: true })) return;
  petWin.enterSetupMode();
});
ipcMain.on('pet:open-settings', (event) => {
  if (!assertTrustedIpcSender(event)) return;
  openSettingsWindow();
});

ipcMain.handle('pet:save-server-url', (event, payload) => {
  if (!assertTrustedIpcSender(event, { allowSetup: true })) throw new Error(UNAUTHORIZED_IPC_ERR);
  const rawUrl = typeof payload === 'string' ? payload : payload?.url;
  const rawSecret = typeof payload === 'object' && payload ? payload.desktopSecret : '';
  const normalized = configStore.saveServerUrlToDisk(rawUrl);
  if (typeof rawSecret === 'string' && rawSecret.trim()) configStore.saveDesktopSecretToDisk(rawSecret);
  else if (!configStore.loadSavedDesktopSecret()) throw new Error('請填入 DESKTOP_IPC_SECRET（需與 Cloudflare 設定相同）');
  const win = petWin.getMainWindow();
  if (win && !win.isDestroyed()) petWin.launchPetDesktopUrl(win, normalized);
  return { ok: true, url: normalized };
});
ipcMain.handle('pet:get-settings', (event) => {
  if (!assertTrustedIpcSender(event, { allowSettings: true })) throw new Error(UNAUTHORIZED_IPC_ERR);
  return configStore.loadSavedSettings();
});
ipcMain.handle('pet:save-settings', (event, rawSettings) => {
  if (!assertTrustedIpcSender(event, { allowSettings: true })) throw new Error(UNAUTHORIZED_IPC_ERR);
  const saved = configStore.saveSettingsToDisk(rawSettings);
  gazeTracker.reset();
  petWin.applyDisplaySettingsToPetWindow(petWin.getMainWindow(), saved);
  return saved;
});
ipcMain.handle('pet:reset-settings', (event) => {
  if (!assertTrustedIpcSender(event, { allowSettings: true })) throw new Error(UNAUTHORIZED_IPC_ERR);
  const reset = configStore.resetSettingsOnDisk();
  gazeTracker.reset();
  petWin.applyDisplaySettingsToPetWindow(petWin.getMainWindow(), reset);
  return reset;
});
ipcMain.handle('pet:load-live2d-bundle', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return readLive2dBundle(LIVE2D_ASSETS_DIR, LIVE2D_REQUIRED_FILES);
});
ipcMain.handle('wa:connect', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return waService ? waService.connect() : { status: 'disconnected' };
});
ipcMain.handle('wa:disconnect', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return waService ? waService.disconnect() : { status: 'disconnected' };
});
ipcMain.handle('wa:get-status', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return waService ? waService.getStatus() : { status: 'disconnected' };
});
ipcMain.handle('vision:capture-context', (event, opts) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? visionService.captureScreenContext(opts || {}) : { ok: false, error: '視覺服務尚未初始化' };
});
ipcMain.handle('vision:check-status', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? visionService.checkStatus() : { online: false, modelReady: false, error: '視覺服務尚未初始化' };
});
ipcMain.handle('vision:get-config', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? visionService.getVisionConfig() : null;
});
ipcMain.handle('vision:save-config', (event, cfg) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  if (!visionService) return null;
  const saved = visionService.updateVisionConfig(cfg);
  updateTrayMenu();
  return saved;
});
ipcMain.handle('vision:open-hints-file', async (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? openEnsuredFile(visionService.ensureAppHintsFile(), '無法取得本機規則檔路徑') : { ok: false, error: '視覺服務尚未初始化' };
});
ipcMain.handle('vision:reload-hints-file', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? visionService.reloadAppHints() : null;
});
ipcMain.handle('vision:open-vlm-prompts-file', async (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? openEnsuredFile(visionService.ensureVlmPromptsFile(), '無法取得 VLM 提示詞檔路徑') : { ok: false, error: '視覺服務尚未初始化' };
});
ipcMain.handle('vision:open-pet-style-file', async (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? openEnsuredFile(visionService.ensurePetStyleFile(), '無法取得桌寵風格檔路徑') : { ok: false, error: '視覺服務尚未初始化' };
});
ipcMain.handle('vision:get-pet-style-prompt', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? visionService.getPetStylePrompt() : null;
});
ipcMain.handle('vision:test-proactive', (event) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? visionService.evaluateProactiveScreen({ force: true, windowStaySec: runtimeLoops.getWindowStaySec() }) : { ok: false, error: '視覺服務尚未初始化' };
});
ipcMain.handle('vision:local-react', (event, payload) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService ? visionService.generateLocalScreenReaction(payload || {}) : { ok: false, should_react: false, error: '視覺服務尚未初始化' };
});
ipcMain.handle('vision:report-outcome', (event, payload) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return visionService && typeof visionService.reportProactiveOutcome === 'function' ? visionService.reportProactiveOutcome(payload || {}) : { ok: false };
});
ipcMain.handle('vision:atlas-job-complete', (event, payload) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  if (!visionService || typeof visionService.completeAtlasJob !== 'function') return { ok: false, error: '視覺服務尚未初始化' };
  const jobId = payload && typeof payload.jobId === 'string' ? payload.jobId : '';
  const result = payload && typeof payload.result === 'object' ? payload.result : {};
  return visionService.completeAtlasJob(jobId, result);
});
ipcMain.handle('actions:execute', (event, actions) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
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
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return !DESKTOP_CONTROL_ENABLED || !actionsService ? { enabled: false, guiEnabled: false, workspaceDir: '', disabled: true } : actionsService.getActionsConfig();
});
ipcMain.handle('actions:save-config', (event, cfg) => {
  if (!assertTrustedIpcSender(event)) throw new Error(UNAUTHORIZED_IPC_ERR);
  return !DESKTOP_CONTROL_ENABLED || !actionsService ? { enabled: false, guiEnabled: false, workspaceDir: '', disabled: true } : actionsService.updateActionsConfig(cfg);
});

app.on('before-quit', () => {
  isQuitting = true;
  if (proactiveWatchTimer) { clearInterval(proactiveWatchTimer); proactiveWatchTimer = null; }
  if (streamPollTimer) { clearInterval(streamPollTimer); streamPollTimer = null; }
  if (atlasJobTimer) { clearInterval(atlasJobTimer); atlasJobTimer = null; }
  if (cursorGazeTimer) { clearInterval(cursorGazeTimer); cursorGazeTimer = null; }
  if (visionService && typeof visionService.stop === 'function') visionService.stop();
  if (waService) waService.stop();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin' && (isQuitting || isSetupMode || !tray)) app.quit();
});

app.whenReady().then(() => {
  if (!gotSingleInstanceLock) return;
  waService = createWhatsAppService({
    userDataDir: app.getPath('userData'),
    onStatus: (statusPayload) => {
      const win = petWin.getMainWindow();
      if (win && !win.isDestroyed() && !isSetupMode) win.webContents.send('wa:status', statusPayload);
    },
    onAlert: (alertPayload) => {
      const win = petWin.getMainWindow();
      if (win && !win.isDestroyed() && !isSetupMode) win.webContents.send('wa:alert', alertPayload);
    },
  });
  visionService = createScreenVisionService({
    getConfig: () => configStore.readConfigFile().visionConfig,
    saveConfig: (nextVisionConfig) => configStore.writeConfigFile({ visionConfig: nextVisionConfig }),
    getMainWindow: petWin.getMainWindow,
    documentsDir: app.getPath('documents'),
  });
  actionsService = DESKTOP_CONTROL_ENABLED
    ? createLocalActionsService({
        getConfig: () => configStore.readConfigFile().actionsConfig,
        saveConfig: (nextActionsConfig) => configStore.writeConfigFile({ actionsConfig: nextActionsConfig }),
        getMainWindow: petWin.getMainWindow,
        getVisionService: () => visionService,
        documentsDir: app.getPath('documents'),
        userDataDir: app.getPath('userData'),
        onProgress: (progressPayload) => {
          const win = petWin.getMainWindow();
          if (win && !win.isDestroyed() && !isSetupMode) win.webContents.send('actions:progress', progressPayload);
        },
      })
    : null;
  ensureTray();
  const mainWindow = petWin.createPetWindow();
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.session.webRequest.onBeforeSendHeaders((details, callback) => {
      const requestHeaders = { ...details.requestHeaders };
      const savedUrl = configStore.loadSavedServerUrl();
      const desktopSecret = configStore.loadSavedDesktopSecret();
      if (!isSetupMode && desktopSecret && savedUrl && isSameServerOrigin(details.url, savedUrl)) {
        try {
          if (new URL(details.url).pathname.startsWith('/v1/pet/')) requestHeaders['X-Desktop-Client-Secret'] = desktopSecret;
        } catch {
          // ignore malformed URL
        }
      }
      callback({ requestHeaders });
    });
  }
  waService.autoConnectIfLinked();
  proactiveWatchTimer = setInterval(() => runtimeLoops.runProactiveWatchTick().catch(() => {}), 10000);
  streamPollTimer = setInterval(() => runtimeLoops.runStreamEventPoll().catch(() => {}), 2500);
  atlasJobTimer = setInterval(() => runtimeLoops.runAtlasJobPoll().catch(() => {}), 2000);
  cursorGazeTimer = setInterval(() => {
    gazeTracker.poll({
      isQuitting,
      isSetupMode,
      mainWindow: petWin.getMainWindow(),
      settings: configStore.getCachedDisplaySettings(),
      onGaze: (payload) => {
        const win = petWin.getMainWindow();
        if (win && !win.isDestroyed()) win.webContents.send('pet:cursor-gaze', payload);
      },
    });
  }, CURSOR_GAZE_INTERVAL_MS);

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) petWin.createPetWindow();
    else petWin.showPetWindow();
  });
});
