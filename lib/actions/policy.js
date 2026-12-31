/**
 * Pure safety policy helpers for local actions (path guards, config normalization, hotkey/VK tables).
 * Public API: policy sets/arrays, sanitizeActionsConfig, path guards, resolveSafePath, mapKeyNameToVk.
 * Invariant: Zero Electron, filesystem, or subprocess I/O.
 */
const os = require('node:os');
const path = require('node:path');

const SAFE_TIER1_HOTKEYS = new Set([
  'escape',
  'esc',
  'pageup',
  'pagedown',
  'home',
  'end',
  'up',
  'down',
  'left',
  'right',
  'tab',
  'ctrl+c',
  'ctrl+a',
  'ctrl+f',
]);

const SENSITIVE_GUI_PROCESSES = new Set([
  'powershell',
  'pwsh',
  'cmd',
  'windowsterminal',
  'wt',
  'regedit',
  'taskmgr',
  'mmc',
]);

const PRIVACY_GUI_KEYWORDS = [
  '1password',
  'bitwarden',
  'keepass',
  'lastpass',
  '無痕',
  'inprivate',
  'incognito',
  '銀行',
  'ebanking',
  '.env',
];

function getDefaultWorkspaceDir(documentsDir) {
  const baseDocs = documentsDir || path.join(os.homedir(), 'Documents');
  return path.join(baseDocs, 'GeminiPetWorkspace');
}

function sanitizeActionsConfig(raw, documentsDir) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const defaultWs = getDefaultWorkspaceDir(documentsDir);
  let workspaceDir = typeof src.workspaceDir === 'string' && src.workspaceDir.trim()
    ? path.resolve(src.workspaceDir.trim())
    : defaultWs;

  if (!path.isAbsolute(workspaceDir)) {
    workspaceDir = defaultWs;
  }

  return {
    enabled: Boolean(src.enabled),
    guiEnabled: Boolean(src.guiEnabled),
    workspaceDir,
  };
}

function isPathInside(targetPath, parentDir) {
  const rel = path.relative(path.resolve(parentDir), path.resolve(targetPath));
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

function isHardBlockedPath(targetPath, userDataDir) {
  const normalized = path.resolve(targetPath).toLowerCase();
  const baseName = path.basename(normalized);
  if (baseName === '.env' || baseName.startsWith('.env.')) {
    return '禁止存取 .env 環境變數敏感檔案';
  }
  if (userDataDir && isPathInside(normalized, userDataDir)) {
    return '禁止存取桌寵核心設定與 WhatsApp 憑證目錄';
  }
  const home = os.homedir().toLowerCase();
  const blockedPrefixes = [
    path.join(home, '.ssh'),
    path.join(home, '.gnupg'),
    path.join(home, '.aws'),
    path.join(home, 'appdata'),
    'c:\\windows',
    'c:\\program files',
    'c:\\program files (x86)',
  ];
  for (const prefix of blockedPrefixes) {
    if (normalized === prefix || normalized.startsWith(`${prefix}\\`)) {
      return `禁止存取系統或憑證保護目錄 (${prefix})`;
    }
  }
  return null;
}

function resolveSafePath(rawPath, workspaceDir) {
  const input = String(rawPath || '').trim();
  if (!input || input === '.' || input.toLowerCase() === 'workspace') {
    return path.resolve(workspaceDir);
  }
  const home = os.homedir();
  const aliasMap = [
    ['workspace/', workspaceDir],
    ['workspace\\', workspaceDir],
    ['desktop/', path.join(home, 'Desktop')],
    ['desktop\\', path.join(home, 'Desktop')],
    ['downloads/', path.join(home, 'Downloads')],
    ['downloads\\', path.join(home, 'Downloads')],
    ['documents/', path.join(home, 'Documents')],
    ['documents\\', path.join(home, 'Documents')],
    ['~/', home],
    ['~\\', home],
  ];
  const lower = input.toLowerCase();
  for (const [prefix, base] of aliasMap) {
    if (lower === prefix.slice(0, -1)) {
      return path.resolve(base);
    }
    if (lower.startsWith(prefix)) {
      return path.resolve(base, input.slice(prefix.length));
    }
  }
  if (path.isAbsolute(input)) {
    return path.resolve(input);
  }
  return path.resolve(workspaceDir, input);
}

function mapKeyNameToVk(keyToken) {
  const k = String(keyToken || '').trim().toLowerCase();
  const map = {
    ctrl: 0x11,
    control: 0x11,
    shift: 0x10,
    alt: 0x12,
    win: 0x5b,
    meta: 0x5b,
    enter: 0x0d,
    return: 0x0d,
    tab: 0x09,
    escape: 0x1b,
    esc: 0x1b,
    space: 0x20,
    backspace: 0x08,
    delete: 0x2e,
    del: 0x2e,
    home: 0x24,
    end: 0x23,
    pageup: 0x21,
    pagedown: 0x22,
    left: 0x25,
    up: 0x26,
    right: 0x27,
    down: 0x28,
    f1: 0x70, f2: 0x71, f3: 0x72, f4: 0x73, f5: 0x74, f6: 0x75,
    f7: 0x76, f8: 0x77, f9: 0x78, f10: 0x79, f11: 0x7a, f12: 0x7b,
  };
  if (map[k]) return map[k];
  if (/^[a-z0-9]$/.test(k)) {
    return k.toUpperCase().charCodeAt(0);
  }
  return null;
}

module.exports = {
  SAFE_TIER1_HOTKEYS,
  SENSITIVE_GUI_PROCESSES,
  PRIVACY_GUI_KEYWORDS,
  getDefaultWorkspaceDir,
  sanitizeActionsConfig,
  isPathInside,
  isHardBlockedPath,
  resolveSafePath,
  mapKeyNameToVk,
};
