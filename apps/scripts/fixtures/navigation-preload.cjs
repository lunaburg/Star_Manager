// Read-only test bridge. Never starts the backend or reads the user's game.
const { contextBridge, ipcRenderer } = require("electron");
const total = 42292;
const cancellationTest = process.argv.includes("--item-cancellation-test");
const deletionTest = process.argv.includes("--item-deletion-test");
contextBridge.exposeInMainWorld("desktopApi", {
  loadSettings: async () => ({ ok: true, settings: { startupView: "start", gameDir: "" } }),
  notifyRendererReady: () => {},
  cancelBackendRequest: requestId => {
    if (cancellationTest) ipcRenderer.send("test:items:cancel", requestId);
  },
  backendRequest: async (route, options) => {
    const url = new URL(route, "http://mock");
    if (deletionTest && url.pathname.startsWith('/mods/')) {
      return ipcRenderer.invoke('test:deletion:request', route, options);
    }
    if (url.pathname === "/health") return { ok: true };
    if (url.pathname === "/achievements") return { ok: true, achievements: [], preferences: {} };
    if (url.pathname === "/mods/database") return { ok: true, database: { exists: true, zipmod_count: 10, item_count: total } };
    if (url.pathname === "/mods/items") {
      if (cancellationTest) return ipcRenderer.invoke("test:items:request", route, options);
      await new Promise(resolve => setTimeout(resolve, 30));
      const offset = Number(url.searchParams.get("offset") || 0);
      const limit = Number(url.searchParams.get("limit") || 240);
      return { ok: true, data: {
        exists: true, total: url.searchParams.get("include_total") === "0" ? null : total,
        rows: Array.from({ length: Math.min(limit, total - offset) }, (_, i) => ({
          id: offset + i + 1, name: `Item ${offset + i + 1}`, kind: offset + i === 1 ? "501" : "205",
          status: "ok", source_type: "mod"
        }))
      } };
    }
    if (url.pathname === "/mods/zipmods") return { ok: true, data: { exists: true, total: 1, rows: [
      { id: 1, name: "Mock mod", guid: "mock", author: "Test", status: "ok", item_count: total }
    ] } };
    return { ok: true, data: { authors: [], kinds: [], rows: [], exists: true, total: 0 }, items: [], pending: [], achievements: [], preferences: {} };
  }
});
window.addEventListener("error", event => console.error("WINDOW_ERROR", event.error?.stack || event.message));
window.addEventListener("unhandledrejection", event => console.error("UNHANDLED_REJECTION", event.reason?.stack || event.reason));
