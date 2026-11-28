const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronPet', {
  isElectron: true,
  setExpanded: (expanded) => ipcRenderer.send('pet:set-expanded', Boolean(expanded)),
  setIgnoreMouseEvents: (ignore) => ipcRenderer.send('pet:set-ignore-mouse', Boolean(ignore)),
  moveWindowBy: (dx, dy) => ipcRenderer.send('pet:move-by', { dx: Math.round(dx), dy: Math.round(dy) }),
  saveServerUrl: (url) => ipcRenderer.invoke('pet:save-server-url', String(url || '')),
  openUrlSetup: () => ipcRenderer.send('pet:open-url-setup'),
  getSettings: () => ipcRenderer.invoke('pet:get-settings'),
  saveSettings: (settings) => ipcRenderer.invoke('pet:save-settings', settings),
  resetSettings: () => ipcRenderer.invoke('pet:reset-settings'),
  openSettings: () => ipcRenderer.send('pet:open-settings'),
});
