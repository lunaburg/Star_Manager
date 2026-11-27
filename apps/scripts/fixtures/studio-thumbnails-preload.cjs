// Isolated bridge for preview and thumbnail upload smoke tests.
const { contextBridge, ipcRenderer } = require('electron');
const nativePreview = process.argv.includes('--native-thumbnail-preview') ? {
  prewarmUnityPreview: () => ipcRenderer.invoke('unity-preview:prewarm'),
  openUnityPreview: (...args) => ipcRenderer.invoke('unity-preview:open', ...args),
  unityPreviewCommand: (...args) => ipcRenderer.invoke('unity-preview:command', ...args),
  closeUnityPreview: (...args) => ipcRenderer.invoke('unity-preview:close', ...args)
} : {};
contextBridge.exposeInMainWorld('desktopApi', {
  ...nativePreview,
  backendBaseUrl: process.argv.find(value => value.startsWith('--thumbnail-base='))?.slice(17),
  loadSettings: async () => ({ ok: true, settings: {
    gameDir: 'Z:/mock/HS2', startupView: 'start', checkDatabaseChangesOnStartup: false
  } }),
  notifyRendererReady: () => {},
  backendRequest: (route, options) => ipcRenderer.invoke('test:studio:request', route, options)
});
window.addEventListener('error', event => console.error(event.error?.stack || event.message));
window.addEventListener('unhandledrejection', event => console.error(event.reason?.stack || event.reason));
