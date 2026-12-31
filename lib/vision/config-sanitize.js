/**
 * Pure vision configuration sanitizers, workspace path helpers, app-hint matching, privacy guard, and JSON parsers.
 * Public API: DEFAULT_VISION_CONFIG, path getters, sanitizers, matchAppHint, isPrivacyBlocked, parseVisionJsonResponse.
 * Invariant: Zero filesystem, Electron, or network I/O.
 */
const os = require('node:os');
const path = require('node:path');
const {
  APP_HINTS_FILE_NAME,
  VLM_PROMPTS_FILE_NAME,
  PET_STYLE_FILE_NAME,
  MAX_APP_HINTS,
  MAX_FOCUS_PROMPT_LENGTH,
  MAX_STYLE_BLOCK_LENGTH,
  DEFAULT_VLM_PROMPTS,
  DEFAULT_PET_STYLE_PROMPT,
  RESOLUTION_PRESETS,
  DEFAULT_APP_HINTS,
} = require('./defaults');

function getDefaultWorkspaceFilePath(documentsDir, fileName) {
  const baseDocs = documentsDir || path.join(os.homedir(), 'Documents');
  return path.join(baseDocs, 'GeminiPetWorkspace', fileName);
}

function getDefaultAppHintsFilePath(documentsDir) {
  return getDefaultWorkspaceFilePath(documentsDir, APP_HINTS_FILE_NAME);
}

function getDefaultVlmPromptsFilePath(documentsDir) {
  return getDefaultWorkspaceFilePath(documentsDir, VLM_PROMPTS_FILE_NAME);
}

function getDefaultPetStyleFilePath(documentsDir) {
  return getDefaultWorkspaceFilePath(documentsDir, PET_STYLE_FILE_NAME);
}

function joinPromptLines(raw, maxLen = MAX_STYLE_BLOCK_LENGTH, separator = '\n') {
  if (Array.isArray(raw)) {
    return raw
      .filter((line) => typeof line === 'string' && line.trim().length > 0)
      .map((line) => line.trim())
      .join(separator)
      .slice(0, maxLen);
  }
  return typeof raw === 'string' ? raw.trim().slice(0, maxLen) : '';
}

function sanitizeVlmPrompts(raw) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const srcSens = src.sensitivity_rules && typeof src.sensitivity_rules === 'object' ? src.sensitivity_rules : {};
  const cap = joinPromptLines(src.capture_system_prompt, 3000, ' ') || joinPromptLines(DEFAULT_VLM_PROMPTS.capture_system_prompt, 3000, ' ');
  const pro = joinPromptLines(src.proactive_system_prompt, 3000, ' ') || joinPromptLines(DEFAULT_VLM_PROMPTS.proactive_system_prompt, 3000, ' ');
  return {
    capture_system_prompt: cap,
    proactive_system_prompt: pro,
    sensitivity_rules: {
      chatty: joinPromptLines(srcSens.chatty, 600, ' ') || DEFAULT_VLM_PROMPTS.sensitivity_rules.chatty,
      balanced: joinPromptLines(srcSens.balanced, 600, ' ') || DEFAULT_VLM_PROMPTS.sensitivity_rules.balanced,
      quiet: joinPromptLines(srcSens.quiet, 600, ' ') || DEFAULT_VLM_PROMPTS.sensitivity_rules.quiet,
    },
    capture_user_suffix: joinPromptLines(src.capture_user_suffix, 400, ' ') || DEFAULT_VLM_PROMPTS.capture_user_suffix,
    proactive_user_suffix: joinPromptLines(src.proactive_user_suffix, 400, ' ') || DEFAULT_VLM_PROMPTS.proactive_user_suffix,
  };
}

function sanitizePetStylePrompt(raw) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const cantonese =
    joinPromptLines(src.cantonese_style_rule, MAX_STYLE_BLOCK_LENGTH, '\n') ||
    joinPromptLines(DEFAULT_PET_STYLE_PROMPT.cantonese_style_rule, MAX_STYLE_BLOCK_LENGTH, '\n');
  const screenExtra = joinPromptLines(src.screen_reaction_extra_rule, 900, '\n');
  const chatExtra = joinPromptLines(src.chat_extra_rule, 900, '\n');
  return {
    cantonese_style_rule: cantonese,
    screen_reaction_extra_rule: screenExtra,
    chat_extra_rule: chatExtra,
  };
}

function resolveAppHintsFilePath(rawPath, documentsDir) {
  const fallback = getDefaultAppHintsFilePath(documentsDir);
  if (typeof rawPath !== 'string' || !rawPath.trim()) {
    return fallback;
  }
  const resolved = path.resolve(rawPath.trim());
  return path.isAbsolute(resolved) ? resolved : fallback;
}

function focusPromptToString(rawPrompt) {
  if (Array.isArray(rawPrompt)) {
    return rawPrompt
      .filter((line) => typeof line === 'string' && line.trim().length > 0)
      .map((line) => line.trim())
      .join(' ')
      .slice(0, MAX_FOCUS_PROMPT_LENGTH);
  }
  return typeof rawPrompt === 'string' ? rawPrompt.trim().slice(0, MAX_FOCUS_PROMPT_LENGTH) : '';
}

function sanitizeFocusPrompt(rawPrompt) {
  if (Array.isArray(rawPrompt)) {
    const out = [];
    let total = 0;
    for (const line of rawPrompt) {
      if (typeof line !== 'string') continue;
      const trimmed = line.trim();
      if (!trimmed) continue;
      const sep = out.length > 0 ? 1 : 0;
      const remaining = MAX_FOCUS_PROMPT_LENGTH - total - sep;
      if (remaining <= 0) break;
      const slice = trimmed.slice(0, remaining);
      out.push(slice);
      total += sep + slice.length;
    }
    return out;
  }
  return typeof rawPrompt === 'string' ? rawPrompt.trim().slice(0, MAX_FOCUS_PROMPT_LENGTH) : '';
}

function normalizeProcessToken(proc) {
  return String(proc || '').trim().toLowerCase().replace(/\.exe$/i, '');
}

function matchAppHint(hints, processName, windowTitle, exePath = '') {
  if (!Array.isArray(hints) || hints.length === 0) return null;
  const procRaw = String(processName || '').trim().toLowerCase();
  const procNorm = normalizeProcessToken(procRaw);
  const titleLow = String(windowTitle || '').trim().toLowerCase();
  const pathLow = String(exePath || '').trim().toLowerCase().replace(/\//g, '\\');
  for (const rule of hints) {
    if (!rule || typeof rule !== 'object') continue;
    const matchProcs = Array.isArray(rule.match_process) ? rule.match_process : [];
    const matchPaths = Array.isArray(rule.match_path) ? rule.match_path : [];
    const matchTitles = Array.isArray(rule.match_title) ? rule.match_title : [];
    if (matchProcs.length === 0 && matchPaths.length === 0 && matchTitles.length === 0) continue;
    const procOk =
      matchProcs.length === 0 ||
      matchProcs.some((p) => {
        const clean = String(p || '').trim().toLowerCase();
        return clean && (clean === procRaw || normalizeProcessToken(clean) === procNorm);
      });
    const pathOk =
      matchPaths.length === 0 ||
      matchPaths.some((p) => {
        const clean = String(p || '').trim().toLowerCase().replace(/\//g, '\\');
        return clean && pathLow.includes(clean);
      });
    const titleOk =
      matchTitles.length === 0 ||
      matchTitles.some((t) => {
        const clean = String(t || '').trim().toLowerCase();
        return clean && titleLow.includes(clean);
      });
    if (procOk && pathOk && titleOk) {
      return rule;
    }
  }
  return null;
}

const DEFAULT_VISION_CONFIG = Object.freeze({
  ollamaUrl: 'http://127.0.0.1:11434',
  model: 'qwen3.5:9b',
  resolution: '1440p',
  cropMode: 'active_window',
  reactionModel: 'balanced',
  allowCloudFallback: false,
  companionMode: 'off', // 'off' | 'standard'
  proactiveEnabled: false,
  proactiveCooldownSec: 120,
  proactiveSensitivity: 'balanced',
  privacyKeywords: [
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
  ],
  appHintsFilePath: '',
  appHints: DEFAULT_APP_HINTS,
});

function sanitizeAppHints(rawHints) {
  if (!Array.isArray(rawHints)) {
    return DEFAULT_APP_HINTS.map((h) => ({ ...h }));
  }
  const cleaned = [];
  for (const item of rawHints.slice(0, MAX_APP_HINTS)) {
    if (!item || typeof item !== 'object') continue;
    const matchProcess = Array.isArray(item.match_process)
      ? item.match_process.filter((p) => typeof p === 'string' && p.trim()).map((p) => p.trim().toLowerCase()).slice(0, 10)
      : [];
    const matchPath = Array.isArray(item.match_path)
      ? item.match_path.filter((p) => typeof p === 'string' && p.trim()).map((p) => p.trim().toLowerCase()).slice(0, 10)
      : [];
    const matchTitle = Array.isArray(item.match_title)
      ? item.match_title.filter((t) => typeof t === 'string' && t.trim()).map((t) => t.trim().toLowerCase()).slice(0, 10)
      : [];
    if (matchProcess.length === 0 && matchPath.length === 0 && matchTitle.length === 0) continue;
    cleaned.push({
      match_process: matchProcess,
      ...(matchPath.length > 0 ? { match_path: matchPath } : {}),
      ...(matchTitle.length > 0 ? { match_title: matchTitle } : {}),
      display_name: typeof item.display_name === 'string' ? item.display_name.trim().slice(0, 80) : '',
      tags: Array.isArray(item.tags)
        ? item.tags.filter((t) => typeof t === 'string' && t.trim()).map((t) => t.trim().toLowerCase()).slice(0, 6)
        : [],
      focus_prompt: sanitizeFocusPrompt(item.focus_prompt),
    });
  }
  return cleaned;
}

function buildInitialSeedHints(legacyHints) {
  const defaults = DEFAULT_APP_HINTS.map((h) => ({ ...h }));
  if (!Array.isArray(legacyHints) || legacyHints.length === 0) {
    return defaults;
  }
  const sanitizedLegacy = sanitizeAppHints(legacyHints);
  const defaultProcessSet = new Set();
  for (const d of defaults) {
    for (const p of d.match_process || []) {
      defaultProcessSet.add(p.toLowerCase());
    }
  }
  // Preserve any custom rules the user previously added for other apps/games
  const customExtras = sanitizedLegacy.filter((item) => {
    const procs = Array.isArray(item.match_process) ? item.match_process : [];
    const hasTitles = Array.isArray(item.match_title) && item.match_title.length > 0;
    if (procs.length === 0) return hasTitles;
    const isLegacyYouTube =
      hasTitles &&
      item.match_title.length === 1 &&
      item.match_title[0] === 'youtube' &&
      procs.every((p) => defaultProcessSet.has(p));
    if (isLegacyYouTube) return false;
    return procs.some((p) => !defaultProcessSet.has(p)) || hasTitles;
  });
  return [...defaults, ...customExtras].slice(0, MAX_APP_HINTS);
}

function sanitizeVisionConfig(raw, documentsDir) {
  const src = raw && typeof raw === 'object' ? raw : {};
  let ollamaUrl = typeof src.ollamaUrl === 'string' && src.ollamaUrl.trim()
    ? src.ollamaUrl.trim().replace(/\/+$/, '')
    : DEFAULT_VISION_CONFIG.ollamaUrl;
  try {
    const parsed = new URL(ollamaUrl);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      ollamaUrl = DEFAULT_VISION_CONFIG.ollamaUrl;
    }
  } catch {
    ollamaUrl = DEFAULT_VISION_CONFIG.ollamaUrl;
  }

  const model = typeof src.model === 'string' && src.model.trim()
    ? src.model.trim().slice(0, 80)
    : DEFAULT_VISION_CONFIG.model;

  const rawCooldown = Number(src.proactiveCooldownSec);
  const proactiveCooldownSec = Number.isFinite(rawCooldown)
    ? Math.max(30, Math.min(600, Math.round(rawCooldown)))
    : DEFAULT_VISION_CONFIG.proactiveCooldownSec;

  const rawSens = typeof src.proactiveSensitivity === 'string' ? src.proactiveSensitivity.trim().toLowerCase() : '';
  const proactiveSensitivity = rawSens === 'quiet' || rawSens === 'chatty' ? rawSens : 'balanced';

  const privacyKeywords = Array.isArray(src.privacyKeywords)
    ? src.privacyKeywords
        .filter((k) => typeof k === 'string' && k.trim().length > 0)
        .map((k) => k.trim().toLowerCase())
        .slice(0, 30)
    : [...DEFAULT_VISION_CONFIG.privacyKeywords];

  const rawRes = typeof src.resolution === 'string' ? src.resolution.trim().toLowerCase() : '';
  const resolution = Object.prototype.hasOwnProperty.call(RESOLUTION_PRESETS, rawRes)
    ? rawRes
    : DEFAULT_VISION_CONFIG.resolution;

  const rawCrop = typeof src.cropMode === 'string' ? src.cropMode.trim().toLowerCase() : '';
  const cropMode = rawCrop === 'full_monitor' ? 'full_monitor' : 'active_window';

  const rawReactionModel = typeof src.reactionModel === 'string' ? src.reactionModel.trim().toLowerCase() : '';
  const reactionModel =
    rawReactionModel === 'fast' || rawReactionModel === 'local' ? rawReactionModel : 'balanced';

  const rawCompanionMode = typeof src.companionMode === 'string' ? src.companionMode.trim().toLowerCase() : '';
  let companionMode;
  if (rawCompanionMode === 'off' || rawCompanionMode === 'standard') {
    companionMode = rawCompanionMode;
  } else {
    companionMode = src.proactiveEnabled || rawCompanionMode === 'live_stream' ? 'standard' : 'off';
  }
  const proactiveEnabled = companionMode !== 'off';

  const appHintsFilePath = resolveAppHintsFilePath(src.appHintsFilePath, documentsDir);
  const appHints = sanitizeAppHints(src.appHints);

  return {
    ollamaUrl,
    model,
    resolution,
    cropMode,
    reactionModel,
    allowCloudFallback: Boolean(src.allowCloudFallback),
    companionMode,
    proactiveEnabled,
    proactiveCooldownSec,
    proactiveSensitivity,
    privacyKeywords: privacyKeywords.length > 0 ? privacyKeywords : [...DEFAULT_VISION_CONFIG.privacyKeywords],
    appHintsFilePath,
    appHints,
  };
}

function isPrivacyBlocked(winInfo, config) {
  const haystack = `${winInfo.title || ''} ${winInfo.processName || ''}`.toLowerCase();
  if (!haystack.trim()) return null;
  for (const kw of config.privacyKeywords) {
    if (kw && haystack.includes(kw.toLowerCase())) {
      return kw;
    }
  }
  return null;
}

function formatVisionSummary(parsedJson) {
  if (!parsedJson || typeof parsedJson !== 'object') return '';
  const parts = [];
  if (typeof parsedJson.app === 'string' && parsedJson.app.trim()) {
    parts.push(`應用程式：${parsedJson.app.trim()}`);
  }
  if (typeof parsedJson.activity === 'string' && parsedJson.activity.trim()) {
    parts.push(`正在進行：${parsedJson.activity.trim()}`);
  }
  if (typeof parsedJson.summary === 'string' && parsedJson.summary.trim()) {
    parts.push(`畫面重點：${parsedJson.summary.trim()}`);
  }
  if (typeof parsedJson.errors_or_notable === 'string' && parsedJson.errors_or_notable.trim()) {
    parts.push(`異常或細節：${parsedJson.errors_or_notable.trim()}`);
  }
  return parts.join('\n').slice(0, 700);
}

function parseVisionJsonResponse(rawText) {
  const cleaned = String(rawText || '')
    .replace(/<think>[\s\S]*?<\/think>/gi, '')
    .trim();
  if (!cleaned) return { parsed: null, summary: '' };

  const candidates = [cleaned];
  const jsonMatch = cleaned.match(/\{[\s\S]*\}/);
  if (jsonMatch && jsonMatch[0] !== cleaned) {
    candidates.push(jsonMatch[0]);
  }

  for (const candidate of candidates) {
    try {
      const parsed = JSON.parse(candidate);
      const formatted = formatVisionSummary(parsed);
      return { parsed, summary: formatted || cleaned.slice(0, 700) };
    } catch {
      // try next candidate
    }
  }
  return { parsed: null, summary: cleaned.slice(0, 700) };
}

module.exports = {
  DEFAULT_VISION_CONFIG,
  getDefaultWorkspaceFilePath,
  getDefaultAppHintsFilePath,
  getDefaultVlmPromptsFilePath,
  getDefaultPetStyleFilePath,
  sanitizeVlmPrompts,
  sanitizePetStylePrompt,
  resolveAppHintsFilePath,
  focusPromptToString,
  sanitizeAppHints,
  buildInitialSeedHints,
  sanitizeVisionConfig,
  matchAppHint,
  isPrivacyBlocked,
  formatVisionSummary,
  parseVisionJsonResponse,
};
