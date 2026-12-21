const { contextBridge, ipcRenderer, webUtils } = require('electron')

function listen(channel, listener) {
  const callback = (_event, ...values) => listener(...values)
  ipcRenderer.on(channel, callback)
  return () => ipcRenderer.removeListener(channel, callback)
}

contextBridge.exposeInMainWorld('boxlens', {
  request: (id, action, args) => ipcRenderer.invoke('boxlens:run', id, action, args),
  cancel: (id) => ipcRenderer.send('boxlens:cancel', id),
  onProgress: (callback) => listen('boxlens:progress', callback),
  onOpen: (callback) => listen('boxlens:open', callback),
  initialPath: () => ipcRenderer.invoke('boxlens:initial-path'),
  demo: () => ipcRenderer.invoke('boxlens:demo'),
  pick: (options) => ipcRenderer.invoke('boxlens:pick', options),
  reveal: (path) => ipcRenderer.invoke('boxlens:reveal', path),
  openExternal: (url) => ipcRenderer.invoke('boxlens:external', url),
  theme: (dark, color) => ipcRenderer.invoke('boxlens:theme', dark, color),
  dropPaths: (files) => ipcRenderer.invoke('boxlens:drop', files.map((file) => webUtils.getPathForFile(file)).filter(Boolean)),
})
