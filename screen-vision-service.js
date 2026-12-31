/**
 * Thin screen-vision orchestrator facade coordinating Sidecar, fallback capture, Ollama, and prompt stores.
 * Public contract: Preserves all original module.exports keys and SIDECAR_ROUTES (/v1/vision/*) literals verbatim.
 * Invariant: check-contracts.mjs scans this file for all 8 /v1/vision/* routes; keep literals in SIDECAR_ROUTES.
 */
const path = require('node:path');
const { createGpuVisionSidecar } = require('./gpu-vision-sidecar');
const {
  APP_HINTS_FILE_NAME,
  VLM_PROMPTS_FILE_NAME,
  PET_STYLE_FILE_NAME,
  DEFAULT_APP_HINTS,
  DEFAULT_VLM_PROMPTS,
  DEFAULT_PET_STYLE_PROMPT,
  RESOLUTION_PRESETS,
} = require('./lib/vision/defaults');
const {
  DEFAULT_VISION_CONFIG,
  getDefaultAppHintsFilePath,
  getDefaultVlmPromptsFilePath,
  getDefaultPetStyleFilePath,
  sanitizeAppHints,
  sanitizeVlmPrompts,
  sanitizePetStylePrompt,
  sanitizeVisionConfig,
  matchAppHint,
  isPrivacyBlocked,
} = require('./lib/vision/config-sanitize');
const { createPromptStore } = require('./lib/vision/prompt-store');
const { createActivityMemory } = require('./lib/vision/activity-memory');
const { getForegroundWindowInfo, captureCompressedScreen } = require('./lib/vision/fallback-capture');
const {
  checkOllamaStatus,
  describeWithLocalOllama,
  generateLocalScreenReaction: requestLocalScreenReaction,
} = require('./lib/vision/ollama-client');
const { createSidecarBridge } = require('./lib/vision/sidecar-bridge');

// Keep all 8 Sidecar route literals directly in this facade for scripts/check-contracts.mjs
const SIDECAR_ROUTES = Object.freeze({
  capture: '/v1/vision/capture',
  proactiveCheck: '/v1/vision/proactive-check',
  streamPause: '/v1/vision/stream/pause',
  streamSync: '/v1/vision/stream/sync',
  streamWait: '/v1/vision/stream/wait',
  jobsPop: '/v1/vision/jobs/pop',
  jobsComplete: '/v1/vision/jobs/complete',
  logsOutcome: '/v1/vision/logs/outcome',
});

function createScreenVisionService({ getConfig, saveConfig, getMainWindow, documentsDir }) {
  let isInferring = false;
  const promptStore = createPromptStore({ getConfig, documentsDir });
  const memory = createActivityMemory();

  const gpuSidecar = createGpuVisionSidecar({
    getAppHintsFilePath: () => promptStore.ensureAndLoadAppHintsFile(getConfig()).filePath,
    getVlmPromptsFilePath: () => promptStore.ensureAndLoadVlmPromptsFile().filePath,
    getWorkspaceDir: () => path.dirname(promptStore.ensureAndLoadAppHintsFile(getConfig()).filePath),
  });

  function getVisionConfig(options = {}) {
    const raw = getConfig();
    const sanitized = sanitizeVisionConfig(raw, documentsDir);
    const loaded = promptStore.ensureAndLoadAppHintsFile(raw, { forceReload: Boolean(options.forceReload) });
    const vlmLoaded = promptStore.ensureAndLoadVlmPromptsFile({ forceReload: Boolean(options.forceReload) });
    const styleLoaded = promptStore.ensureAndLoadPetStyleFile({ forceReload: Boolean(options.forceReload) });
    return {
      ...sanitized,
      appHintsFilePath: loaded.filePath,
      appHints: loaded.hints,
      appHintsError: loaded.error || '',
      vlmPromptsFilePath: vlmLoaded.filePath,
      vlmPromptsError: vlmLoaded.error || '',
      petStyleFilePath: styleLoaded.filePath,
      petStyleError: styleLoaded.error || '',
    };
  }

  const sidecarBridge = createSidecarBridge({
    gpuSidecar,
    routes: SIDECAR_ROUTES,
    getVisionConfig,
    ensureAndLoadVlmPromptsFile: promptStore.ensureAndLoadVlmPromptsFile,
    memory,
  });

  function reloadAppHints() {
    return getVisionConfig({ forceReload: true });
  }

  function updateVisionConfig(nextRaw) {
    const currentRaw = getConfig();
    const incoming = nextRaw && typeof nextRaw === 'object' ? { ...nextRaw } : {};
    // Keep companionMode and legacy proactiveEnabled strictly in sync
    if (typeof incoming.companionMode === 'string') {
      incoming.proactiveEnabled = incoming.companionMode !== 'off';
    } else if (typeof incoming.proactiveEnabled === 'boolean') {
      incoming.companionMode = incoming.proactiveEnabled ? 'standard' : 'off';
    }
    const mergedRaw = {
      ...(currentRaw && typeof currentRaw === 'object' ? currentRaw : {}),
      ...incoming,
    };
    const sanitized = sanitizeVisionConfig(mergedRaw, documentsDir);
    const targetPath = sanitized.appHintsFilePath;

    let appHintsError = '';
    let activeHints = sanitized.appHints;

    // Only write the local file when caller explicitly passes appHints (prevents stale UI from clobbering external file edits)
    if (nextRaw && typeof nextRaw === 'object' && Array.isArray(nextRaw.appHints)) {
      try {
        activeHints = promptStore.writeAppHintsToFile(targetPath, nextRaw.appHints);
      } catch (err) {
        appHintsError = `寫入本機規則檔失敗：${err instanceof Error ? err.message : String(err)}`;
        activeHints = promptStore.ensureAndLoadAppHintsFile(mergedRaw).hints;
      }
    } else {
      const loaded = promptStore.ensureAndLoadAppHintsFile(mergedRaw);
      activeHints = loaded.hints;
      appHintsError = loaded.error || '';
    }

    // Store config without duplicating the full appHints payload inside pet-desktop-config.json
    const { appHints: _omittedHints, ...configToPersist } = sanitized;
    saveConfig(configToPersist);

    if (sanitized.companionMode === 'standard') {
      sidecarBridge.syncStreamWatcher(true).catch(() => {});
    } else {
      sidecarBridge.syncStreamWatcher(false).catch(() => {});
      gpuSidecar.stop();
    }
    return {
      ...sanitized,
      appHintsFilePath: targetPath,
      appHints: activeHints,
      appHintsError,
    };
  }

  function stop() {
    gpuSidecar.stop();
  }

  async function checkStatus() {
    const config = getVisionConfig();
    const sidecarInfo = gpuSidecar.getInfo();
    const sidecarHealthy = await gpuSidecar.isHealthy(600);
    return checkOllamaStatus(config, sidecarInfo, sidecarHealthy);
  }

  async function captureScreenContext(options = {}) {
    if (isInferring) {
      return { ok: false, error: '正在分析上一個畫面，請稍候再試' };
    }

    const config = getVisionConfig();
    const requestedMode = options.mode === 'cloud_vision' ? 'cloud_vision' : 'local_vlm';
    const userPrompt = typeof options.userPrompt === 'string' ? options.userPrompt : '';

    isInferring = true;
    const startedAt = Date.now();
    try {
      // Primary path: GPU-direct DXGI Sidecar (skip only for forceImage GUI-action coordinate calls)
      if (options.forceImage !== true) {
        const effectiveMode = requestedMode === 'cloud_vision' && config.allowCloudFallback ? 'cloud_vision' : 'local_vlm';
        const dims = RESOLUTION_PRESETS[config.resolution] || RESOLUTION_PRESETS['1440p'];
        const vlmPromptsLoaded = promptStore.ensureAndLoadVlmPromptsFile();
        const sidecarRes = await gpuSidecar.postJson(SIDECAR_ROUTES.capture, {
          mode: effectiveMode,
          userPrompt,
          detail: true,
          max_width: dims.width,
          max_height: dims.height,
          crop_mode: config.cropMode,
          privacy_keywords: config.privacyKeywords,
          app_hints: config.appHints,
          vlm_prompts: vlmPromptsLoaded.data,
          ollama_url: config.ollamaUrl,
          model: config.model,
        }, 20000);
        if (!sidecarRes.sidecarUnavailable) {
          if (sidecarRes.blocked) {
            return {
              ok: false,
              blocked: true,
              reason: `目前螢幕包含隱私視窗（${sidecarRes.reason || 'privacy'}），已自動略過截圖`,
              elapsed_ms: sidecarRes.elapsed_ms || Date.now() - startedAt,
            };
          }
          if (sidecarRes.ok) {
            const evList = Array.isArray(sidecarRes.visible_evidence)
              ? sidecarRes.visible_evidence.filter((e) => typeof e === 'string' && e.trim()).slice(0, 4)
              : [];
            const baseSummary = typeof sidecarRes.summary === 'string' ? sidecarRes.summary.trim() : '';
            const enrichedSummary =
              evList.length > 0 && baseSummary ? `${baseSummary}\n畫面實證：${evList.join('｜')}` : baseSummary;
            return { ...sidecarRes, visible_evidence: evList, summary: enrichedSummary };
          }
        }
      }

      // Fallback path: Electron desktopCapturer + local Ollama
      const winInfo = await getForegroundWindowInfo();
      const blockedKeyword = isPrivacyBlocked(winInfo, config);
      if (blockedKeyword) {
        return { ok: false, blocked: true, reason: `目前前景視窗包含隱私關鍵字（${blockedKeyword}），已自動略過截圖` };
      }

      const shot = await captureCompressedScreen(getMainWindow());
      const appTitle = [winInfo.processName, winInfo.title].filter(Boolean).join(' - ').slice(0, 120);

      if (options.forceImage === true) {
        return {
          ok: true,
          source: 'gui_vision',
          app_title: appTitle,
          display: shot.display,
          image_base64: shot.base64,
          image_mime: shot.mime,
          elapsed_ms: Date.now() - startedAt,
        };
      }

      if (requestedMode === 'cloud_vision' && config.allowCloudFallback) {
        return {
          ok: true,
          source: 'cloud_vision',
          app_title: appTitle,
          display: shot.display,
          image_base64: shot.base64,
          image_mime: shot.mime,
          elapsed_ms: Date.now() - startedAt,
        };
      }

      const result = await describeWithLocalOllama(shot.base64, winInfo, userPrompt, config, { proactive: false });
      return { ok: true, source: 'local_vlm', app_title: appTitle, summary: result.summary, elapsed_ms: Date.now() - startedAt };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) };
    } finally {
      isInferring = false;
    }
  }

  async function checkForegroundWindow() {
    const config = getVisionConfig();
    const winInfo = await getForegroundWindowInfo();
    const blockedKeyword = isPrivacyBlocked(winInfo, config);
    return {
      winInfo,
      blockedKeyword,
      windowKey: `${winInfo.processName || ''}|${winInfo.title || ''}`,
    };
  }

  async function evaluateProactiveScreen(options = {}) {
    const config = getVisionConfig();
    const force = Boolean(options.force);
    if ((!force && !config.proactiveEnabled) || isInferring) {
      return { ok: false, skipped: true };
    }

    isInferring = true;
    const startedAt = Date.now();
    try {
      const dims = RESOLUTION_PRESETS[config.resolution] || RESOLUTION_PRESETS['1440p'];
      const vlmPromptsLoaded = promptStore.ensureAndLoadVlmPromptsFile();
      const sidecarRes = await gpuSidecar.postJson(SIDECAR_ROUTES.proactiveCheck, {
        sensitivity: config.proactiveSensitivity,
        force,
        max_width: dims.width,
        max_height: dims.height,
        crop_mode: config.cropMode,
        privacy_keywords: config.privacyKeywords,
        app_hints: config.appHints,
        vlm_prompts: vlmPromptsLoaded.data,
        ollama_url: config.ollamaUrl,
        model: config.model,
      }, 20000);
      if (!sidecarRes.sidecarUnavailable) {
        if (sidecarRes.blocked) {
          return {
            ok: false,
            blocked: true,
            skipped: true,
            reason: `目前螢幕包含隱私視窗（${sidecarRes.reason || 'privacy'}），已自動略過截圖`,
          };
        }
        if (sidecarRes.skipped_static) {
          return { ok: true, should_react: false, skipped: true };
        }
        if (sidecarRes.ok) {
          const identity = sidecarRes.app_identity || sidecarRes.app_title || '';
          const keywords = memory.normalizeKeywords(sidecarRes.keywords, identity);
          const continuityInfo = memory.evaluateTaskContinuity(keywords, identity, options.windowStaySec);
          const recentMemory = memory.getRecentMemorySnapshot();
          memory.recordObservation(identity, sidecarRes.summary || '', keywords);
          return {
            ok: true,
            log_id: typeof sidecarRes.log_id === 'string' ? sidecarRes.log_id : '',
            frame_id: typeof sidecarRes.frame_id === 'string' ? sidecarRes.frame_id : '',
            should_react: force ? true : Boolean(sidecarRes.should_react),
            sensitivity: config.proactiveSensitivity,
            app_title: sidecarRes.app_title || '',
            app_identity: identity,
            process_name: sidecarRes.process_name || '',
            visible_evidence: Array.isArray(sidecarRes.visible_evidence)
              ? sidecarRes.visible_evidence.filter((e) => typeof e === 'string' && e.trim()).slice(0, 4)
              : [],
            summary: sidecarRes.summary || '',
            keywords,
            continuity: continuityInfo.continuity,
            matched_keywords: continuityInfo.matched_keywords,
            returned_after_sec: continuityInfo.returned_after_sec,
            mood_hint: sidecarRes.mood_hint || 'caring',
            stay_sec: continuityInfo.stay_sec,
            recent_memory: recentMemory,
            elapsed_ms: sidecarRes.elapsed_ms || Date.now() - startedAt,
          };
        }
      }

      const winInfo = options.winInfo || (await getForegroundWindowInfo());
      const blockedKeyword = isPrivacyBlocked(winInfo, config);
      if (blockedKeyword) {
        return {
          ok: false,
          blocked: true,
          skipped: true,
          reason: `目前前景視窗包含隱私關鍵字（${blockedKeyword}），已自動略過截圖`,
        };
      }

      const shot = await captureCompressedScreen(getMainWindow());
      const appTitle = [winInfo.processName, winInfo.title].filter(Boolean).join(' - ').slice(0, 120);
      const result = await describeWithLocalOllama(shot.base64, winInfo, '', config, {
        proactive: true,
        sensitivity: config.proactiveSensitivity,
        windowStaySec: options.windowStaySec,
      });

      const shouldReact = force ? true : Boolean(result.parsed && result.parsed.should_react === true);
      const moodHint = typeof result.parsed?.mood_hint === 'string' ? result.parsed.mood_hint : 'idle';
      const keywords = memory.normalizeKeywords(result.parsed?.keywords, appTitle);
      const continuityInfo = memory.evaluateTaskContinuity(keywords, appTitle, options.windowStaySec);
      const recentMemory = memory.getRecentMemorySnapshot();
      memory.recordObservation(appTitle, result.summary, keywords);
      return {
        ok: true,
        should_react: shouldReact,
        sensitivity: config.proactiveSensitivity,
        app_title: appTitle,
        summary: result.summary,
        keywords,
        continuity: continuityInfo.continuity,
        matched_keywords: continuityInfo.matched_keywords,
        returned_after_sec: continuityInfo.returned_after_sec,
        mood_hint: moodHint,
        stay_sec: continuityInfo.stay_sec,
        recent_memory: recentMemory,
        elapsed_ms: Date.now() - startedAt,
      };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) };
    } finally {
      isInferring = false;
    }
  }

  async function generateLocalScreenReaction(payload = {}) {
    return requestLocalScreenReaction(payload, getVisionConfig(), promptStore.ensureAndLoadPetStyleFile().data);
  }

  // Ensure local vision-app-hints.json exists on startup & pre-warm whichever companion mode is active
  try {
    const startupCfg = getVisionConfig();
    if (startupCfg.companionMode === 'standard') {
      sidecarBridge.syncStreamWatcher(true).catch(() => {});
    }
  } catch {
    // ignore startup init errors
  }

  return {
    getVisionConfig,
    updateVisionConfig,
    ensureAppHintsFile: promptStore.ensureAppHintsFile,
    ensureVlmPromptsFile: promptStore.ensureVlmPromptsFile,
    ensurePetStyleFile: promptStore.ensurePetStyleFile,
    getPetStylePrompt: promptStore.getPetStylePrompt,
    reloadAppHints,
    checkStatus,
    captureScreenContext,
    checkForegroundWindow,
    evaluateProactiveScreen,
    generateLocalScreenReaction,
    syncStreamWatcher: sidecarBridge.syncStreamWatcher,
    setProactivePaused: sidecarBridge.setProactivePaused,
    pollStreamEvent: sidecarBridge.pollStreamEvent,
    reportProactiveOutcome: sidecarBridge.reportProactiveOutcome,
    isStreamWatcherActive: sidecarBridge.isStreamWatcherActive,
    popAtlasJob: sidecarBridge.popAtlasJob,
    getGameForegroundState: sidecarBridge.getGameForegroundState,
    completeAtlasJob: sidecarBridge.completeAtlasJob,
    stop,
  };
}

module.exports = {
  APP_HINTS_FILE_NAME,
  VLM_PROMPTS_FILE_NAME,
  PET_STYLE_FILE_NAME,
  DEFAULT_APP_HINTS,
  DEFAULT_VLM_PROMPTS,
  DEFAULT_PET_STYLE_PROMPT,
  DEFAULT_VISION_CONFIG,
  getDefaultAppHintsFilePath,
  getDefaultVlmPromptsFilePath,
  getDefaultPetStyleFilePath,
  sanitizeAppHints,
  sanitizeVlmPrompts,
  sanitizePetStylePrompt,
  sanitizeVisionConfig,
  matchAppHint,
  createScreenVisionService,
};
