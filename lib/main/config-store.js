/**
 * Desktop config persistence, URL/origin validators, and display settings sanitizers.
 * Public API: DEFAULT_SETTINGS, pure validators/sanitizers, createConfigStore({ app }).
 * Invariant: Pure helpers stay side-effect free; captureStealth defaults ON (WDA_EXCLUDEFROMCAPTURE).
 */
const fs = require('node:fs');
const path = require('node:path');

const DEFAULT_SETTINGS = Object.freeze({
  avatarScale: 1,
  bubbleScale: 1,
  gazeTrackingMode: 'global',
  gazeRadius: 220,
  outfitMode: 'default',
  xmasMustache: true,
});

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

function isSameServerOrigin(targetUrl, serverUrl) {
  if (!targetUrl || !serverUrl) return false;
  try {
    return new URL(targetUrl).origin === new URL(serverUrl).origin;
  } catch {
    return false;
  }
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

function isTrustedIpcSender(event, { mainWindow, settingsWindow, isSetupMode, savedServerUrl, allowSetup = false, allowSettings = false }) {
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

  if (!savedServerUrl) return false;
  return isSameServerOrigin(frameUrl, savedServerUrl);
}

function createConfigStore({ app }) {
  let cachedDisplaySettings = { ...DEFAULT_SETTINGS };

  function getConfigFilePath() {
    return path.join(app.getPath('userData'), 'pet-desktop-config.json');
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

  function loadSavedWindowLayer() {
    return normalizeWindowLayer(readConfigFile().windowLayer);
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

  function loadSavedSettings() {
    cachedDisplaySettings = sanitizeSettings(readConfigFile().settings);
    return cachedDisplaySettings;
  }

  function getCachedDisplaySettings() {
    return cachedDisplaySettings;
  }

  function saveSettingsToDisk(rawSettings) {
    const sanitized = sanitizeSettings(rawSettings);
    writeConfigFile({ settings: sanitized });
    cachedDisplaySettings = sanitized;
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

  function saveDesktopSecretToDisk(rawSecret) {
    const trimmed = String(rawSecret || '').trim();
    if (!trimmed) {
      throw new Error('請輸入 DESKTOP_IPC_SECRET');
    }
    writeConfigFile({ desktopIpcSecret: trimmed });
    return trimmed;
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

  return {
    getConfigFilePath,
    readConfigFile,
    writeConfigFile,
    loadSavedWindowLayer,
    saveWindowLayerToDisk,
    loadSavedWindowPosition,
    loadSavedSettings,
    getCachedDisplaySettings,
    saveSettingsToDisk,
    resetSettingsOnDisk,
    loadSavedServerUrl,
    saveServerUrlToDisk,
    loadSavedDesktopSecret,
    saveDesktopSecretToDisk,
    loadSavedCaptureStealth,
    saveCaptureStealthToDisk,
  };
}

module.exports = {
  DEFAULT_SETTINGS,
  isSafeHttpUrl,
  normalizeDesktopUrl,
  normalizeWindowLayer,
  isSameServerOrigin,
  clampScale,
  sanitizeGazeTrackingMode,
  sanitizeGazeRadius,
  sanitizeOutfitMode,
  sanitizeSettings,
  isTrustedIpcSender,
  createConfigStore,
};
