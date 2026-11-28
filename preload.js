const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronPet', {
  isElectron: true,
  setExpanded: (expanded) => ipcRenderer.send('pet:set-expanded', Boolean(expanded)),
  setIgnoreMouseEvents: (ignore) => ipcRenderer.send('pet:set-ignore-mouse', Boolean(ignore)),
  ensureOnTop: () => ipcRenderer.send('pet:ensure-on-top'),
  moveWindowBy: (dx, dy) => ipcRenderer.send('pet:move-by', { dx: Math.round(dx), dy: Math.round(dy) }),
  saveServerUrl: (url) => ipcRenderer.invoke('pet:save-server-url', String(url || '')),
  openUrlSetup: () => ipcRenderer.send('pet:open-url-setup'),
  getSettings: () => ipcRenderer.invoke('pet:get-settings'),
  saveSettings: (settings) => ipcRenderer.invoke('pet:save-settings', settings),
  resetSettings: () => ipcRenderer.invoke('pet:reset-settings'),
  openSettings: () => ipcRenderer.send('pet:open-settings'),
  waConnect: () => ipcRenderer.invoke('wa:connect'),
  waDisconnect: () => ipcRenderer.invoke('wa:disconnect'),
  waGetStatus: () => ipcRenderer.invoke('wa:get-status'),
  onWaStatus: (cb) => {
    if (typeof cb !== 'function') return () => {};
    const handler = (_event, payload) => cb(payload);
    ipcRenderer.on('wa:status', handler);
    return () => ipcRenderer.removeListener('wa:status', handler);
  },
  onWaAlert: (cb) => {
    if (typeof cb !== 'function') return () => {};
    const handler = (_event, alert) => cb(alert);
    ipcRenderer.on('wa:alert', handler);
    return () => ipcRenderer.removeListener('wa:alert', handler);
  },
});
