// Electron-independent state machine so download/quit failures can be tested.
function createAppUpdate({ updater, currentVersion, enabled, installDirectory, prepareInstall, recoverInstall = async () => {}, notify = () => {},
  ignoredVersions = [], persistIgnoredVersions = () => {} }) {
  const ignored = new Set(ignoredVersions);
  let automaticCheck = false;
  let state = {
    enabled, currentVersion, version: "", status: enabled ? "idle" : "disabled",
    percent: 0, transferred: 0, total: 0, error: "", releaseDate: "",
    releaseNotes: "", ignored: false, prompt: false, promptId: 0
  };
  let action = null;
  const snapshot = () => ({ ...state });
  const change = (patch) => { state = { ...state, ...patch }; notify(snapshot()); };
  const fail = (error, status = "error") => change({ status, error: String(error?.message || error) });
  if (enabled) {
    updater.autoDownload = false;
    updater.autoInstallOnAppQuit = false;
    updater.allowPrerelease = false;
    updater.allowDowngrade = false;
    updater.on("checking-for-update", () => change({ status: "checking", error: "" }));
    updater.on("update-available", (info) => change({
      status: "available", version: info.version, releaseDate: info.releaseDate || "", error: "", percent: 0,
      releaseNotes: normalizeReleaseNotes(info.releaseNotes), ignored: ignored.has(info.version),
      prompt: !automaticCheck || !ignored.has(info.version), promptId: state.promptId + 1
    }));
    updater.on("update-not-available", () => change({ status: "not-available", version: "", releaseNotes: "", prompt: false, ignored: false, error: "" }));
    updater.on("download-progress", (info) => change({
      status: "downloading", percent: Math.max(0, Math.min(100, Number(info.percent) || 0)),
      transferred: Number(info.transferred) || 0, total: Number(info.total) || 0
    }));
    updater.on("update-downloaded", (info) => change({ status: "downloaded", version: info.version, percent: 100, error: "" }));
    updater.on("error", (error) => {
      const installing = state.status === "installing";
      fail(error, installing ? "downloaded" : "error");
      if (installing) void recoverInstall();
    });
  }
  async function run(name, allowed, operation) {
    if (!enabled) return { ok: false, error: "请使用安装版检查更新", state: snapshot() };
    if (action || !allowed.includes(state.status)) return { ok: false, error: "当前状态无法执行此操作", state: snapshot() };
    action = name;
    try {
      await operation();
      return { ok: true, state: snapshot() };
    } catch (error) {
      fail(error, name === "install" ? "downloaded" : name === "ignore" ? "available" : "error");
      return { ok: false, error: state.error, state: snapshot() };
    } finally { action = null; }
  }
  return {
    snapshot,
    check: ({ automatic = false } = {}) => run("check", ["idle", "not-available", "error", "available"], async () => {
      change({ status: "checking", error: "" });
      automaticCheck = automatic;
      try { await updater.checkForUpdates(); } finally { automaticCheck = false; }
    }),
    ignore: () => run("ignore", ["available"], async () => {
      const versions = [...new Set([...ignored, state.version])];
      await persistIgnoredVersions(versions);
      ignored.add(state.version);
      change({ ignored: true, prompt: false, error: "" });
    }),
    download: () => run("download", ["available"], async () => {
      change({ status: "downloading", error: "", percent: 0, prompt: true });
      await updater.downloadUpdate();
    }),
    install: () => run("install", ["downloaded"], async () => {
      change({ status: "installing", error: "" });
      await prepareInstall();
      // Backend cleanup has finished before electron-updater requests app.quit.
      try {
        updater.installDirectory = installDirectory;
        updater.quitAndInstall(false, true);
        if (state.error) throw new Error(state.error);
      } catch (error) {
        await recoverInstall();
        throw error;
      }
    })
  };
}

function normalizeReleaseNotes(notes) {
  if (typeof notes === "string") return notes;
  if (!Array.isArray(notes)) return "";
  return notes.map(entry => typeof entry?.note === "string"
    ? `${entry.version ? `${entry.version}\n` : ""}${entry.note}` : "").filter(Boolean).join("\n\n");
}

// Independent of the renderer's settings snapshot so later settings saves
// cannot accidentally restore a previously ignored release.
function createUpdatePreferences(filePath) {
  const fs = require("node:fs");
  const path = require("node:path");
  return {
    load() {
      try {
        const value = JSON.parse(fs.readFileSync(filePath, "utf8"));
        return Array.isArray(value.ignoredVersions)
          ? [...new Set(value.ignoredVersions.filter(version => typeof version === "string" && version))] : [];
      } catch (error) {
        if (error.code !== "ENOENT") console.warn(`[update] failed to read preferences: ${error.message}`);
        return [];
      }
    },
    save(ignoredVersions) {
      fs.mkdirSync(path.dirname(filePath), { recursive: true });
      const temporary = `${filePath}.${process.pid}.tmp`;
      try {
        fs.writeFileSync(temporary, JSON.stringify({ ignoredVersions }, null, 2), "utf8");
        fs.renameSync(temporary, filePath);
      } finally {
        fs.rmSync(temporary, { force: true });
      }
    }
  };
}

// Prevent a new renderer operation from racing the task check and backend exit.
function createMaintenanceGate() {
  let locked = false;
  let active = 0;
  return {
    async run(operation, tracked = true) {
      if (locked) return { ok: false, error: "正在准备重启，请稍后再试" };
      if (tracked) active += 1;
      try { return await operation(); } finally { if (tracked) active -= 1; }
    },
    lock() {
      if (locked || active) throw new Error("仍有操作进行中，请完成后重试");
      locked = true;
    },
    unlock() { locked = false; }
  };
}

module.exports = { createAppUpdate, createMaintenanceGate, createUpdatePreferences };
