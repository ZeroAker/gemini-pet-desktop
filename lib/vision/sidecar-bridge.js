/**
 * GPU Vision Sidecar stream watcher, Atlas job queue, and outcome reporting adapter.
 * Public API: { createSidecarBridge({ gpuSidecar, routes, getVisionConfig, ensureAndLoadVlmPromptsFile, memory }) }.
 * Invariant: Sidecar route literals are injected via `routes` from screen-vision-service.js for check-contracts.mjs.
 */
const { RESOLUTION_PRESETS } = require('./defaults');

function createSidecarBridge({ gpuSidecar, routes, getVisionConfig, ensureAndLoadVlmPromptsFile, memory }) {
  let streamWatcherActiveFlag = false;
  let lastPausedState = null;
  let lastGameFgState = { active: false, process: '' };

  async function setProactivePaused(paused) {
    const nextPaused = Boolean(paused);
    if (lastPausedState === nextPaused) return;
    lastPausedState = nextPaused;
    const config = getVisionConfig();
    const healthy = await gpuSidecar.isHealthy(350);
    if (!healthy) return;
    if (config.companionMode === 'standard') {
      await gpuSidecar.postJson(routes.streamPause, { paused: nextPaused }, 1800).catch(() => {});
    }
  }

  async function syncStreamWatcher(active) {
    const config = getVisionConfig();
    const shouldRun = Boolean(active && config.companionMode === 'standard');
    if (!shouldRun) {
      streamWatcherActiveFlag = false;
      const healthy = await gpuSidecar.isHealthy(400);
      if (healthy) {
        await gpuSidecar.postJson(routes.streamSync, { active: false }, 2000).catch(() => {});
      }
      return { ok: true, active: false };
    }
    const dims = RESOLUTION_PRESETS[config.resolution] || RESOLUTION_PRESETS['1440p'];
    const vlmPromptsLoaded = ensureAndLoadVlmPromptsFile();
    const res = await gpuSidecar.postJson(
      routes.streamSync,
      {
        active: true,
        paused: Boolean(lastPausedState),
        sensitivity: config.proactiveSensitivity,
        react_cooldown_sec: config.proactiveCooldownSec,
        max_width: dims.width,
        max_height: dims.height,
        crop_mode: config.cropMode,
        privacy_keywords: config.privacyKeywords,
        app_hints: config.appHints,
        vlm_prompts: vlmPromptsLoaded.data,
        ollama_url: config.ollamaUrl,
        model: config.model,
      },
      5000
    );
    streamWatcherActiveFlag = Boolean(res && res.ok && res.active);
    return res;
  }

  async function pollStreamEvent(options = {}) {
    const config = getVisionConfig();
    if (config.companionMode !== 'standard') {
      streamWatcherActiveFlag = false;
      return { ok: true, active: false, event: null };
    }
    const healthy = await gpuSidecar.isHealthy(400);
    if (!healthy) {
      streamWatcherActiveFlag = false;
      return { ok: false, active: false, event: null };
    }
    const waitSec = typeof options.waitSec === 'number' ? options.waitSec : 12;
    const res = await gpuSidecar.postJson(
      routes.streamWait,
      { timeout_sec: waitSec },
      Math.max(4000, Math.round((waitSec + 4) * 1000))
    );
    if (!res || !res.ok) {
      streamWatcherActiveFlag = false;
      return { ok: false, active: false, event: null };
    }
    streamWatcherActiveFlag = Boolean(res.active);
    const ev = res.event;
    if (!ev || !ev.summary) {
      return { ok: true, active: streamWatcherActiveFlag, event: null };
    }

    const identity = ev.app_identity || ev.app_title || '';
    const keywords = memory.normalizeKeywords(ev.keywords, identity);
    const continuityInfo = memory.evaluateTaskContinuity(keywords, identity, options.windowStaySec);
    const recentMemory = memory.getRecentMemorySnapshot();
    memory.recordObservation(identity, ev.summary || '', keywords);
    return {
      ok: true,
      active: streamWatcherActiveFlag,
      event: {
        ok: true,
        log_id: typeof ev.log_id === 'string' ? ev.log_id : '',
        frame_id: typeof ev.frame_id === 'string' ? ev.frame_id : '',
        source: ev.source || 'stream_single_pass',
        should_react: Boolean(ev.should_react),
        bypass_cooldown: Boolean(ev.bypass_cooldown),
        captured_at_ms: ev.captured_at_ms || 0,
        frame_age_ms: ev.frame_age_ms || 0,
        scout_event: ev.scout_event || '',
        scout_reason: ev.scout_reason || '',
        scene_type: typeof ev.scene_type === 'string' ? ev.scene_type : '',
        ocr_excerpt: typeof ev.ocr_excerpt === 'string' ? ev.ocr_excerpt.slice(0, 600) : '',
        state_delta: typeof ev.state_delta === 'string' ? ev.state_delta.slice(0, 200) : '',
        game_scene_mode: typeof ev.game_scene_mode === 'string' ? ev.game_scene_mode : '',
        tension: typeof ev.tension === 'string' ? ev.tension : '',
        sensitivity: config.proactiveSensitivity,
        app_title: ev.app_title || '',
        app_identity: identity,
        process_name: ev.process_name || '',
        visible_evidence: Array.isArray(ev.visible_evidence)
          ? ev.visible_evidence.filter((e) => typeof e === 'string' && e.trim()).slice(0, 4)
          : [],
        summary: ev.summary || '',
        keywords,
        continuity: continuityInfo.continuity,
        matched_keywords: continuityInfo.matched_keywords,
        returned_after_sec: continuityInfo.returned_after_sec,
        mood_hint: ev.mood_hint || 'caring',
        stay_sec: continuityInfo.stay_sec,
        recent_memory: recentMemory,
        elapsed_ms: ev.elapsed_ms || 0,
      },
    };
  }

  function isStreamWatcherActive() {
    return streamWatcherActiveFlag;
  }

  async function popAtlasJob() {
    const healthy = await gpuSidecar.isHealthy(400);
    if (!healthy) {
      lastGameFgState = { active: false, process: '' };
      return null;
    }
    const res = await gpuSidecar.postJson(routes.jobsPop, {}, 2500);
    if (res && res.ok) {
      lastGameFgState = {
        active: Boolean(res.isGameForeground),
        process: String(res.foregroundProcess || ''),
      };
      if (res.job && res.job.job_id) {
        return res.job;
      }
    }
    return null;
  }

  function getGameForegroundState() {
    return { ...lastGameFgState };
  }

  async function completeAtlasJob(jobId, result) {
    if (!jobId) return { ok: false, error: 'Missing jobId' };
    const healthy = await gpuSidecar.isHealthy(600);
    if (!healthy) return { ok: false, error: 'GPU Vision Sidecar 未啟動' };
    return gpuSidecar.postJson(
      routes.jobsComplete,
      { job_id: String(jobId), result: result && typeof result === 'object' ? result : {} },
      6000
    );
  }

  async function reportProactiveOutcome(payload = {}) {
    try {
      const logId = typeof payload.log_id === 'string' ? payload.log_id.trim() : '';
      const frameId = typeof payload.frame_id === 'string' ? payload.frame_id.trim() : '';
      if (!logId && !frameId) {
        return { ok: false, skipped: true };
      }
      return await gpuSidecar.postJson(
        routes.logsOutcome,
        {
          log_id: logId,
          frame_id: frameId,
          status: typeof payload.status === 'string' ? payload.status : 'skipped',
          reason: typeof payload.reason === 'string' ? payload.reason.slice(0, 160) : '',
          reply: typeof payload.reply === 'string' ? payload.reply.slice(0, 200) : '',
          model_used: typeof payload.model_used === 'string' ? payload.model_used.slice(0, 64) : '',
          latency_ms: typeof payload.latency_ms === 'number' && Number.isFinite(payload.latency_ms) ? payload.latency_ms : undefined,
          reaction_id: typeof payload.reaction_id === 'string' ? payload.reaction_id.slice(0, 64) : '',
        },
        2000
      );
    } catch {
      return { ok: false };
    }
  }

  return {
    setProactivePaused,
    syncStreamWatcher,
    pollStreamEvent,
    isStreamWatcherActive,
    popAtlasJob,
    getGameForegroundState,
    completeAtlasJob,
    reportProactiveOutcome,
  };
}

module.exports = { createSidecarBridge };
