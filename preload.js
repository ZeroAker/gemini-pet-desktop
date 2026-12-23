const { contextBridge, ipcRenderer } = require('electron');

// 暫時停用本機電腦操控權限（與 main.js 同步）；待功能完善後改回 true 即可重新開放
const DESKTOP_CONTROL_ENABLED = false;

function subscribeChannel(channel, cb) {
  if (typeof cb !== 'function') return () => {};
  const handler = (_event, payload) => cb(payload);
  ipcRenderer.on(channel, handler);
  return () => ipcRenderer.removeListener(channel, handler);
}

contextBridge.exposeInMainWorld('electronPet', {
  isElectron: true,
  setExpanded: (expanded) => ipcRenderer.send('pet:set-expanded', Boolean(expanded)),
  setIgnoreMouseEvents: (ignore) => ipcRenderer.send('pet:set-ignore-mouse', Boolean(ignore)),
  ensureOnTop: () => ipcRenderer.send('pet:ensure-on-top'),
  moveWindowBy: (dx, dy) => ipcRenderer.send('pet:move-by', { dx: Math.round(dx), dy: Math.round(dy) }),
  setWindowLayer: (layer) => ipcRenderer.send('pet:set-window-layer', layer === 'normal' ? 'normal' : 'top'),
  setAlwaysOnTop: (isTop, level) =>
    ipcRenderer.send('pet:set-window-layer', isTop ? 'top' : 'normal', typeof level === 'string' ? level : undefined),
  openExternal: (url) => ipcRenderer.send('pet:open-external', String(url || '')),
  saveServerUrl: (payload) => ipcRenderer.invoke('pet:save-server-url', payload),
  openUrlSetup: () => ipcRenderer.send('pet:open-url-setup'),
  getSettings: () => ipcRenderer.invoke('pet:get-settings'),
  saveSettings: (settings) => ipcRenderer.invoke('pet:save-settings', settings),
  resetSettings: () => ipcRenderer.invoke('pet:reset-settings'),
  openSettings: () => ipcRenderer.send('pet:open-settings'),
  loadLive2dBundle: () => ipcRenderer.invoke('pet:load-live2d-bundle'),
  onCursorGaze: (cb) => subscribeChannel('pet:cursor-gaze', cb),
  waConnect: () => ipcRenderer.invoke('wa:connect'),
  waDisconnect: () => ipcRenderer.invoke('wa:disconnect'),
  waGetStatus: () => ipcRenderer.invoke('wa:get-status'),
  onWaStatus: (cb) => subscribeChannel('wa:status', cb),
  onWaAlert: (cb) => subscribeChannel('wa:alert', cb),
  onTogglePanel: (cb) => subscribeChannel('pet:toggle-panel', cb),
  onDisplaySettings: (cb) => subscribeChannel('pet:display-settings', cb),
  captureScreenContext: (opts) => ipcRenderer.invoke('vision:capture-context', opts || {}),
  checkVisionStatus: () => ipcRenderer.invoke('vision:check-status'),
  getVisionConfig: () => ipcRenderer.invoke('vision:get-config'),
  saveVisionConfig: (cfg) => ipcRenderer.invoke('vision:save-config', cfg),
  openVisionHintsFile: () => ipcRenderer.invoke('vision:open-hints-file'),
  reloadVisionHintsFile: () => ipcRenderer.invoke('vision:reload-hints-file'),
  openVlmPromptsFile: () => ipcRenderer.invoke('vision:open-vlm-prompts-file'),
  openPetStyleFile: () => ipcRenderer.invoke('vision:open-pet-style-file'),
  getPetStylePrompt: () => ipcRenderer.invoke('vision:get-pet-style-prompt'),
  testProactiveVision: () => ipcRenderer.invoke('vision:test-proactive'),
  generateLocalScreenReaction: (payload) => ipcRenderer.invoke('vision:local-react', payload || {}),
  reportProactiveOutcome: (payload) => ipcRenderer.invoke('vision:report-outcome', payload || {}),
  onProactiveVisionCandidate: (cb) => subscribeChannel('vision:proactive-candidate', cb),
  onVisionConfigUpdated: (cb) => subscribeChannel('vision:config-updated', cb),
  onGamePerfMode: (cb) => subscribeChannel('pet:game-perf-mode', cb),
  onAtlasJob: (cb) => subscribeChannel('vision:atlas-job', cb),
  completeAtlasJob: (jobId, result) => ipcRenderer.invoke('vision:atlas-job-complete', { jobId, result }),
  ...(DESKTOP_CONTROL_ENABLED
    ? {
        executeDesktopActions: (actions) => ipcRenderer.invoke('actions:execute', actions),
        getActionsConfig: () => ipcRenderer.invoke('actions:get-config'),
        saveActionsConfig: (cfg) => ipcRenderer.invoke('actions:save-config', cfg),
        onActionProgress: (cb) => subscribeChannel('actions:progress', cb),
      }
    : {}),
});
