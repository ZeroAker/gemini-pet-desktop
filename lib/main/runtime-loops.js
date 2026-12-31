/**
 * Background vision polling loops (Atlas jobs, 2-stage stream events, proactive fallback).
 * Public API: { createRuntimeLoops(deps) }.
 * Invariant: Defers proactive fallback while stream watcher is active; emits IPC events via callbacks in main.js.
 */
const { powerMonitor } = require('electron');

function createRuntimeLoops({
  getState,
  getMainWindow,
  getVisionService,
  onGamePerfMode,
  onAtlasJob,
  onProactiveCandidate,
}) {
  let isProactiveTickRunning = false;
  let isStreamPollRunning = false;
  let isAtlasJobPollRunning = false;
  let lastProactiveEvalAt = 0;
  let lastProactiveWinKey = '';
  let lastObservedWinKey = '';
  let lastWinChangedAt = Date.now();
  let lastGamePerfModeKey = '0|';

  function getWindowStaySec() {
    return lastWinChangedAt > 0 ? Math.max(0, Math.round((Date.now() - lastWinChangedAt) / 1000)) : 0;
  }

  async function runAtlasJobPoll() {
    const { isQuitting, isSetupMode, isExpandedState } = getState();
    const mainWindow = getMainWindow();
    const visionService = getVisionService();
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
          onGamePerfMode({
            active: nextPerfActive,
            process: nextPerfProc,
          });
        }
      }
      if (job && job.job_id && mainWindow && !mainWindow.isDestroyed() && !getState().isSetupMode) {
        onAtlasJob(job);
      }
    } catch {
      // ignore transient sidecar errors
    } finally {
      isAtlasJobPollRunning = false;
    }
  }

  async function runStreamEventPoll() {
    const { isQuitting, isSetupMode, isExpandedState } = getState();
    const mainWindow = getMainWindow();
    const visionService = getVisionService();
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
        if (mainWindow && !mainWindow.isDestroyed() && !getState().isSetupMode) {
          onProactiveCandidate(polled.event);
        }
      }
    } catch {
      // keep silent on transient errors
    } finally {
      isStreamPollRunning = false;
      // Immediately re-arm Long-Poll when stream watcher is active (<5ms delivery; no busy-loop when idle)
      const latestVision = getVisionService();
      if (
        shouldRearmImmediately &&
        !getState().isQuitting &&
        latestVision &&
        latestVision.getVisionConfig().companionMode === 'standard'
      ) {
        setTimeout(() => {
          runStreamEventPoll().catch(() => {});
        }, 80);
      }
    }
  }

  async function runProactiveWatchTick() {
    const { isSetupMode, isExpandedState } = getState();
    const mainWindow = getMainWindow();
    const visionService = getVisionService();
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
        if (mainWindow && !mainWindow.isDestroyed() && !getState().isSetupMode) {
          onProactiveCandidate(result);
        }
      }
    } catch {
      // keep watch loop silent on transient errors
    } finally {
      isProactiveTickRunning = false;
    }
  }

  return {
    getWindowStaySec,
    runAtlasJobPoll,
    runStreamEventPoll,
    runProactiveWatchTick,
  };
}

module.exports = { createRuntimeLoops };
