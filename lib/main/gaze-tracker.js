/**
 * Global cursor gaze polling helper for Live2D eye/head tracking.
 * Public API: { CURSOR_GAZE_INTERVAL_MS, createGazeTracker }.
 * Invariant: Emits { x, y } only when normalized gaze shifts >= 0.008 or resets to origin.
 */
const { screen } = require('electron');
const { sanitizeGazeRadius, sanitizeGazeTrackingMode } = require('./config-store');

const CURSOR_GAZE_INTERVAL_MS = 33;

function createGazeTracker() {
  let lastGazeSentX = null;
  let lastGazeSentY = null;

  function reset() {
    lastGazeSentX = null;
    lastGazeSentY = null;
  }

  function poll({ isQuitting, isSetupMode, mainWindow, settings, onGaze }) {
    if (isQuitting || isSetupMode || !mainWindow || mainWindow.isDestroyed() || !mainWindow.isVisible()) return;
    try {
      const mode = sanitizeGazeTrackingMode(settings && settings.gazeTrackingMode);
      if (mode === 'off') {
        if (lastGazeSentX !== 0 || lastGazeSentY !== 0) {
          lastGazeSentX = 0;
          lastGazeSentY = 0;
          onGaze({ x: 0, y: 0 });
        }
        return;
      }
      const cursor = screen.getCursorScreenPoint();
      const bounds = mainWindow.getBounds();
      const avatarScale = (settings && Number(settings.avatarScale)) || 1;
      const stageWidth = Math.round(180 * avatarScale);
      const stageHeight = Math.round(200 * avatarScale);
      const petCenterX = bounds.x + bounds.width - 10 - stageWidth * 0.5;
      const petCenterY = bounds.y + bounds.height - 10 - stageHeight * 0.5;
      const headX = petCenterX;
      const headY = bounds.y + bounds.height - 10 - stageHeight * 0.65;
      if (mode === 'hover') {
        const baseRadius = sanitizeGazeRadius(settings && settings.gazeRadius);
        const gazeRadius = Math.round(baseRadius * avatarScale);
        const dx = cursor.x - petCenterX;
        const dy = cursor.y - petCenterY;
        if (dx * dx + dy * dy > gazeRadius * gazeRadius) {
          if (lastGazeSentX !== 0 || lastGazeSentY !== 0) {
            lastGazeSentX = 0;
            lastGazeSentY = 0;
            onGaze({ x: 0, y: 0 });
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
      onGaze({ x: gx, y: gy });
    } catch {
      // ignore transient display query errors
    }
  }

  return { reset, poll };
}

module.exports = {
  CURSOR_GAZE_INTERVAL_MS,
  createGazeTracker,
};
