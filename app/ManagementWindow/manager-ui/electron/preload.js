'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('localLLMWindow', {
  getAlwaysOnTop: () => ipcRenderer.invoke('local-llm-window:get-always-on-top'),
  setAlwaysOnTop: enabled => ipcRenderer.invoke('local-llm-window:set-always-on-top', enabled),
  recoverManager: () => ipcRenderer.invoke('local-llm-window:recover-manager'),
  restartApp: () => ipcRenderer.invoke('local-llm-window:restart-app'),
});
