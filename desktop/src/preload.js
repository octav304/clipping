'use strict';
const { contextBridge, ipcRenderer, webUtils } = require('electron');

/* The only door between the web UI and the computer. Nothing here exposes Node, the file system or arbitrary commands. */
contextBridge.exposeInMainWorld('clipfactory', {
  version: ipcRenderer.sendSync('app:version'),
  pickVideos: () => ipcRenderer.invoke('dialog:pick-videos'),
  pickFolder: () => ipcRenderer.invoke('dialog:pick-folder'),
  pathForFile: (file) => { try { return webUtils.getPathForFile(file); } catch { return ''; } },
  openPath: (p) => ipcRenderer.invoke('shell:open-path', String(p)),
  showInFolder: (p) => ipcRenderer.send('shell:show-in-folder', String(p)),
  saveDiagnostics: () => ipcRenderer.invoke('app:save-diagnostics'),
  notify: (title, body) => ipcRenderer.send('app:notify', String(title), String(body)),
});

// splash / error pages use these
contextBridge.exposeInMainWorld('shell', {
  onStatus: (cb) => ipcRenderer.on('splash:status', (_e, s) => cb(s)),
  action: (name) => ipcRenderer.send('shell:action', String(name)),
});
