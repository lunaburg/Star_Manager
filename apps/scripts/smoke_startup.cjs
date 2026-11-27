// Exercise the production Electron entry, preload, Vue build and Python backend
// against a disposable game, settings directory and runtime.
const { app } = require("electron");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const { performance } = require("node:perf_hooks");
const { REQUIRED_PLUGIN_FILE_NAMES } = require("../electron/game-plugins.cjs");

const root = path.resolve(__dirname, "..");
const label = process.argv.find(arg => arg.startsWith("--label="))?.slice(8) || "startup";
assert.match(label, /^[a-z0-9-]+$/i);
fs.mkdirSync(path.join(root, ".test-tmp"), { recursive: true });
const fixture = fs.mkdtempSync(path.join(root, ".test-tmp", "startup-"));
const profile = path.join(fixture, "profile");
const runtime = path.join(fixture, "runtime");
const game = path.join(fixture, "game");
for (const directory of [profile, runtime, "game/UserData/chara/female", "game/UserData/coordinate/female",
  "game/UserData/Studio/scene", "game/mods", "game/BepInEx/Plugins/StarManager"]) {
  fs.mkdirSync(path.isAbsolute(directory) ? directory : path.join(fixture, directory), { recursive: true });
}
const logFile = path.join(runtime, "star-manager.log");
fs.writeFileSync(logFile, "previous session must be overwritten");
fs.writeFileSync(path.join(game, "HoneySelect2.exe"), "isolated startup fixture");
for (const name of REQUIRED_PLUGIN_FILE_NAMES) {
  fs.copyFileSync(path.join(root, "tools/StarManager", name), path.join(game, "BepInEx/Plugins/StarManager", name));
}
// Exercise directory enumeration and rejection of ordinary PNG candidates.
for (const category of ["chara/female", "coordinate/female", "Studio/scene"]) {
  for (let index = 0; index < 40; index++) {
    const folder = path.join(game, "UserData", category, String(index));
    fs.mkdirSync(folder);
    fs.writeFileSync(path.join(folder, "ordinary.png"), "not a game card");
  }
}
app.setPath("appData", profile);
fs.mkdirSync(path.join(profile, "electron"), { recursive: true });
app.setPath("userData", path.join(profile, "electron"));
fs.mkdirSync(path.join(profile, "star-manager"), { recursive: true });
fs.writeFileSync(path.join(profile, "star-manager/settings.json"), JSON.stringify({
  gameDir: game, startupView: "logs", checkDatabaseChangesOnStartup: true,
  wallpaperPath: "", wallpaperType: "", workbenchWorkspacePath: ""
}));
// Only replace the runtime location; all production startup operations run.
require("../electron/runtime-data.cjs").resolveRuntimeDirectory = () => runtime;
app.disableHardwareAcceleration();
app.commandLine.appendSwitch("in-process-gpu");
process.env.STAR_MANAGER_DISABLE_GPU = "1";
process.env.PYTHON_EXECUTABLE ||= "D:\\desktop_app\\anaconda\\envs\\mm_env\\python.exe";

const started = performance.now();
const output = [];
const errors = [];
let shownMs = null;
let maxEventLoopLagMs = 0;
let expectedTick = performance.now() + 20;
const lagTimer = setInterval(() => {
  const now = performance.now();
  maxEventLoopLagMs = Math.max(maxEventLoopLagMs, now - expectedTick);
  expectedTick = now + 20;
}, 20);
lagTimer.unref();
let finished = false;
let startupDetails = {};
app.on("quit", () => {
  if (process.exitCode) process.exit(process.exitCode);
});
const timeout = setTimeout(() => finish(new Error("Startup exceeded 45 seconds")), 45000);
timeout.unref();
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

async function finish(error, details = {}) {
  if (finished) return;
  finished = true;
  clearTimeout(timeout);
  clearInterval(lagTimer);
  const result = {
    ok: !error, label, fixture, shownMs,
    totalMs: +(performance.now() - started).toFixed(2),
    maxEventLoopLagMs: +maxEventLoopLagMs.toFixed(2),
    ...startupDetails, ...details, errors, error: error?.stack || "", rendererConsole: output
  };
  const artifacts = path.join(root, "artifacts/startup-20261114");
  fs.mkdirSync(artifacts, { recursive: true });
  fs.writeFileSync(path.join(artifacts, `${label}.json`), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
  if (error) process.exitCode = 1;
  app.quit();
}

app.on("browser-window-created", (_event, win) => {
  win.on("show", () => {
    shownMs ??= +(performance.now() - started).toFixed(2);
    win.hide();
  });
  win.webContents.on("console-message", event => {
    output.push(event.message);
    if (event.level === "error" && event.message !== "runtime log error verification") errors.push(event.message);
  });
  win.webContents.on("render-process-gone", (_event, details) => finish(new Error(JSON.stringify(details))));
  win.webContents.once("did-finish-load", async () => {
    try {
      let logs = "";
      while (!finished) {
        logs = fs.readFileSync(logFile, "utf8");
        if (/onMounted startup path completed in/.test(logs)) break;
        await pause(50);
      }
      if (finished) return;
      startupDetails = { startupCompleteMs: +(performance.now() - started).toFixed(2), logs };
      assert.match(logs, /Python backend is ready/);
      assert.match(logs, /loadCardTree after settings completed/);
      assert.match(logs, /loadClothesTree after settings completed/);
      assert.match(logs, /loadSceneTree after settings completed/);
      assert.match(logs, /checkStartupDatabaseChanges completed/);
      assert.doesNotMatch(logs, /previous session must be overwritten/);
      assert.match(logs, /\[main\/log\].*first-screen-shown/);
      assert.match(logs, /\[renderer\/info\].*Ready\./);
      assert.match(logs, /\[backend\/info\].*backend listening/);
      const ui = await win.webContents.executeJavaScript(`({
        startVisible: !!document.querySelector('.start-view'),
        logNavigation: [...document.querySelectorAll('.sidebar button')].some(node => node.textContent.trim() === '日志'),
        logPage: !!document.querySelector('.log-view'),
        statusTag: document.querySelector('.system-status')?.tagName
      })`);
      assert.deepEqual(ui, { startVisible: true, logNavigation: false, logPage: false, statusTag: "DIV" });
      await win.webContents.executeJavaScript(`(() => {
        document.querySelector('.nav-secondary button').click();
        console.error('runtime log error verification');
      })()`);
      for (let attempt = 0; attempt < 100; attempt++) {
        if (await win.webContents.executeJavaScript("!!document.querySelector('.settings-page-shell')")) break;
        await pause(50);
      }
      assert.equal(await win.webContents.executeJavaScript("!!document.querySelector('.settings-page-shell')"), true);
      assert.equal(await win.webContents.executeJavaScript("!!document.querySelector('option[value=logs]')"), false);
      assert.match(fs.readFileSync(logFile, "utf8"), /\[renderer\/error\].*runtime log error verification/);
      assert.doesNotMatch(logs, /\[(?:Settings|Backend|Database|Cards|Clothes Cards|Scene Cards) Error\]/);
      assert.deepEqual(errors, []);
      // Wait for exact clothes counts before checking rejected PNG candidates.
      let probe;
      for (let attempt = 0; attempt < 100; attempt++) {
        probe = await win.webContents.executeJavaScript(`(async () => {
          const routes = ['/library/cards/tree', '/library/clothes/tree', '/library/scene/tree'];
          const trees = await Promise.all(routes.map(route => window.desktopApi.backendRequest(route + '?game_dir=' + encodeURIComponent(${JSON.stringify(game)}))));
          return trees.map(tree => ({ ok:tree.ok, total:tree.total, indexing:tree.indexing || false }));
        })()`);
        if (probe.every(tree => !tree.indexing)) break;
        await pause(50);
      }
      startupDetails.trees = probe;
      assert.ok(probe.every(tree => tree.ok && tree.total === 0 && !tree.indexing), "ordinary PNGs must not count as game cards");
      assert.ok(!fs.existsSync(path.join(runtime, "legacy-runtime.json")));
      await finish(null, { logs, trees: probe });
    } catch (error) {
      await finish(error);
    }
  });
});

(async () => {
  const server = net.createServer();
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  process.env.STAR_MANAGER_BACKEND_PORT = String(server.address().port);
  await new Promise(resolve => server.close(resolve));
  require("../electron/main.cjs");
})().catch(error => finish(error));
