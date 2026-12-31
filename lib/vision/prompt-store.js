/**
 * Local JSON persistence and mtime-based caches for app hints, VLM prompts, and Cantonese pet style files.
 * Public API: { createPromptStore({ getConfig, documentsDir }) }.
 * Invariant: Files live in Documents\GeminiPetWorkspace\; invalid JSON never overwrites the user's file.
 */
const fs = require('node:fs');
const path = require('node:path');
const { DEFAULT_APP_HINTS, DEFAULT_VLM_PROMPTS, DEFAULT_PET_STYLE_PROMPT } = require('./defaults');
const {
  getDefaultVlmPromptsFilePath,
  getDefaultPetStyleFilePath,
  resolveAppHintsFilePath,
  sanitizeAppHints,
  buildInitialSeedHints,
  sanitizeVlmPrompts,
  sanitizePetStylePrompt,
} = require('./config-sanitize');

function createPromptStore({ getConfig, documentsDir }) {
  let hintsCache = {
    filePath: '',
    mtimeMs: -1,
    hints: DEFAULT_APP_HINTS.map((h) => ({ ...h })),
    error: '',
  };

  let vlmPromptsCache = {
    filePath: '',
    mtimeMs: -1,
    data: sanitizeVlmPrompts(DEFAULT_VLM_PROMPTS),
    error: '',
  };

  let petStyleCache = {
    filePath: '',
    mtimeMs: -1,
    data: sanitizePetStylePrompt(DEFAULT_PET_STYLE_PROMPT),
    error: '',
  };

  function getActiveHintsFilePath(rawCfg) {
    const cfg = rawCfg && typeof rawCfg === 'object' ? rawCfg : getConfig();
    return resolveAppHintsFilePath(cfg && cfg.appHintsFilePath, documentsDir);
  }

  function writeAppHintsToFile(filePath, rawHints) {
    const cleaned = sanitizeAppHints(rawHints);
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(filePath, `${JSON.stringify(cleaned, null, 2)}\n`, 'utf8');
    let mtimeMs = Date.now();
    try {
      mtimeMs = fs.statSync(filePath).mtimeMs;
    } catch {
      // ignore stat failure right after write
    }
    hintsCache = {
      filePath,
      mtimeMs,
      hints: cleaned,
      error: '',
    };
    return cleaned;
  }

  function ensureAndLoadAppHintsFile(rawCfg, options = {}) {
    const forceReload = Boolean(options.forceReload);
    const cfg = rawCfg && typeof rawCfg === 'object' ? rawCfg : getConfig();
    const filePath = getActiveHintsFilePath(cfg);

    if (!fs.existsSync(filePath)) {
      try {
        const legacyHints = cfg && Array.isArray(cfg.appHints) ? cfg.appHints : null;
        const seeded = writeAppHintsToFile(filePath, buildInitialSeedHints(legacyHints));
        return { filePath, hints: seeded, created: true, error: '' };
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        return {
          filePath,
          hints: hintsCache.hints,
          created: false,
          error: `無法建立本機規則檔：${msg}`,
        };
      }
    }

    try {
      const stat = fs.statSync(filePath);
      if (!forceReload && hintsCache.filePath === filePath && hintsCache.mtimeMs === stat.mtimeMs) {
        return {
          filePath,
          hints: hintsCache.hints,
          created: false,
          error: hintsCache.error,
        };
      }
      const rawText = fs.readFileSync(filePath, 'utf8');
      const parsed = JSON.parse(rawText);
      const list = Array.isArray(parsed)
        ? parsed
        : parsed && typeof parsed === 'object' && Array.isArray(parsed.app_hints)
          ? parsed.app_hints
          : null;
      if (!list) {
        const errMsg = '本機規則檔必須是 JSON 陣列（或含 app_hints 陣列的物件），目前沿用上一份有效規則';
        hintsCache = {
          filePath,
          mtimeMs: stat.mtimeMs,
          hints: hintsCache.hints,
          error: errMsg,
        };
        return { filePath, hints: hintsCache.hints, created: false, error: errMsg };
      }
      const cleaned = sanitizeAppHints(list);
      hintsCache = {
        filePath,
        mtimeMs: stat.mtimeMs,
        hints: cleaned,
        error: '',
      };
      return { filePath, hints: cleaned, created: false, error: '' };
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      let statMtime = hintsCache.mtimeMs;
      try {
        statMtime = fs.statSync(filePath).mtimeMs;
      } catch {
        // ignore
      }
      const errMsg = `本機規則檔 JSON 解析失敗（未覆寫原檔，暫沿用舊規則）：${msg}`;
      hintsCache = {
        filePath,
        mtimeMs: statMtime,
        hints: hintsCache.hints,
        error: errMsg,
      };
      return { filePath, hints: hintsCache.hints, created: false, error: errMsg };
    }
  }

  function ensureAndLoadJsonConfigFile(filePath, defaultObj, sanitizer, cacheRef, setCache, forceReload = false) {
    if (!fs.existsSync(filePath)) {
      try {
        fs.mkdirSync(path.dirname(filePath), { recursive: true });
        fs.writeFileSync(filePath, `${JSON.stringify(defaultObj, null, 2)}\n`, 'utf8');
        let mtimeMs = Date.now();
        try {
          mtimeMs = fs.statSync(filePath).mtimeMs;
        } catch {
          // ignore
        }
        const cleaned = sanitizer(defaultObj);
        setCache({ filePath, mtimeMs, data: cleaned, error: '' });
        return { filePath, data: cleaned, created: true, error: '' };
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        return { filePath, data: cacheRef.data, created: false, error: `無法建立本機檔案：${msg}` };
      }
    }
    try {
      const stat = fs.statSync(filePath);
      if (!forceReload && cacheRef.filePath === filePath && cacheRef.mtimeMs === stat.mtimeMs) {
        return { filePath, data: cacheRef.data, created: false, error: cacheRef.error };
      }
      const parsed = JSON.parse(fs.readFileSync(filePath, 'utf8'));
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        const errMsg = '本機提示詞檔必須是 JSON 物件 {...}，目前沿用上一份有效設定';
        setCache({ filePath, mtimeMs: stat.mtimeMs, data: cacheRef.data, error: errMsg });
        return { filePath, data: cacheRef.data, created: false, error: errMsg };
      }
      const cleaned = sanitizer(parsed);
      setCache({ filePath, mtimeMs: stat.mtimeMs, data: cleaned, error: '' });
      return { filePath, data: cleaned, created: false, error: '' };
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      let statMtime = cacheRef.mtimeMs;
      try {
        statMtime = fs.statSync(filePath).mtimeMs;
      } catch {
        // ignore
      }
      const errMsg = `本機提示詞檔 JSON 解析失敗（未覆寫原檔，暫沿用舊設定）：${msg}`;
      setCache({ filePath, mtimeMs: statMtime, data: cacheRef.data, error: errMsg });
      return { filePath, data: cacheRef.data, created: false, error: errMsg };
    }
  }

  function ensureAndLoadVlmPromptsFile(options = {}) {
    return ensureAndLoadJsonConfigFile(
      getDefaultVlmPromptsFilePath(documentsDir),
      DEFAULT_VLM_PROMPTS,
      sanitizeVlmPrompts,
      vlmPromptsCache,
      (next) => { vlmPromptsCache = next; },
      Boolean(options.forceReload)
    );
  }

  function ensureAndLoadPetStyleFile(options = {}) {
    return ensureAndLoadJsonConfigFile(
      getDefaultPetStyleFilePath(documentsDir),
      DEFAULT_PET_STYLE_PROMPT,
      sanitizePetStylePrompt,
      petStyleCache,
      (next) => { petStyleCache = next; },
      Boolean(options.forceReload)
    );
  }

  function ensureAppHintsFile() {
    return ensureAndLoadAppHintsFile(getConfig(), { forceReload: true });
  }

  function ensureVlmPromptsFile() {
    return ensureAndLoadVlmPromptsFile({ forceReload: true });
  }

  function ensurePetStyleFile() {
    return ensureAndLoadPetStyleFile({ forceReload: true });
  }

  function getPetStylePrompt() {
    const loaded = ensureAndLoadPetStyleFile();
    return {
      ok: true,
      filePath: loaded.filePath,
      error: loaded.error || '',
      style: loaded.data,
    };
  }

  return {
    writeAppHintsToFile,
    ensureAndLoadAppHintsFile,
    ensureAndLoadVlmPromptsFile,
    ensureAndLoadPetStyleFile,
    ensureAppHintsFile,
    ensureVlmPromptsFile,
    ensurePetStyleFile,
    getPetStylePrompt,
  };
}

module.exports = { createPromptStore };
