'use strict'
const { contextBridge, ipcRenderer } = require('electron')

function listen(channel, listener) {
  const relay = (_event, value) => listener(value)
  ipcRenderer.on(channel, relay)
  return () => ipcRenderer.removeListener(channel, relay)
}

// The page gets these named actions and nothing else. ipcRenderer itself is never exposed.
contextBridge.exposeInMainWorld('suzaris', {
  connection: () => ipcRenderer.invoke('connection'),
  onBackend: (listener) => listen('backend', listener),
  onActivate: (listener) => listen('activate', () => listener()),
  setApiKey: (provider, key) => ipcRenderer.invoke('api-key', provider, key),
  setHotkey: (hotkey) => ipcRenderer.invoke('hotkey', hotkey),
  setLaunchAtStartup: (on) => ipcRenderer.invoke('startup', on),
  setTheme: (dark) => ipcRenderer.send('theme', dark),
  notify: (title, body) => ipcRenderer.send('notify', title, body),
  pickFolder: () => ipcRenderer.invoke('pick-folder'),
  openLogs: () => ipcRenderer.send('logs'),
})
