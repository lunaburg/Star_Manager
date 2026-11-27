// Isolated production renderer/preload, real update controller, simulated release.
const { app, BrowserWindow, ipcMain } = require("electron");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { createAppUpdate, createUpdatePreferences } = require("../electron/app-update.cjs");
const root = path.resolve(__dirname, "..");
fs.mkdirSync(path.join(root, ".test-tmp"), { recursive: true });
const profile = fs.mkdtempSync(path.join(root, ".test-tmp", "app-update-"));
app.setPath("userData", profile);
app.disableHardwareAcceleration();
app.commandLine.appendSwitch("disable-gpu");
app.commandLine.appendSwitch("disable-gpu-compositing");
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const errors = [];
let win, finishDownload, taskRunning = true, installed = 0;
const updater = new EventEmitter();
let releaseVersion = "0.2.0";
const notes = '<h2>浏览体验</h2><ul><li>修复人物卡加载 &amp; 筛选</li><li>优化物品列表滚动</li></ul><script>window.releaseNotesExecuted = true</script><img src="https://example.invalid/update-note-image.png" onerror="window.releaseNotesExecuted = true">';
updater.checkForUpdates = async () => updater.emit("update-available", { version: releaseVersion, releaseNotes: notes });
updater.downloadUpdate = () => new Promise(resolve => {
  updater.emit("download-progress", { percent: 42, transferred: 42, total: 100 });
  finishDownload = () => { updater.emit("update-downloaded", { version: releaseVersion }); resolve(); };
});
updater.quitAndInstall = () => { installed += 1; };
const preferences = createUpdatePreferences(path.join(profile, "update-preferences.json"));
function createController() {
  updater.removeAllListeners();
  return createAppUpdate({
    updater, currentVersion: "0.1.0", enabled: true,
    ignoredVersions: preferences.load(), persistIgnoredVersions: versions => preferences.save(versions),
    prepareInstall: async () => { if (taskRunning) throw new Error("仍有后台任务，请完成或取消后再重启"); },
    notify: state => win?.webContents.send("app-update:state", state)
  });
}
let updates = createController();
ipcMain.on("settings:getStartupWallpaper", event => { event.returnValue = {}; });
ipcMain.on("renderer:ready", () => {});
ipcMain.handle("settings:load", () => ({ ok: true, settings: { startupView: "settings", gameDir: "" } }));
ipcMain.handle("backend:request", (_event, route) => route === "/health" ? { ok: true } : { ok: true, data: {}, achievements: [], preferences: {} });
ipcMain.handle("app-update:state", () => updates.snapshot());
for (const method of ["check", "download", "install", "ignore"]) ipcMain.handle(`app-update:${method}`, () => updates[method]());
ipcMain.handle("app-update:runtime", () => ({ path: path.join(profile, "runtime"), canImport: true }));
app.whenReady().then(async () => {
  win = new BrowserWindow({ show: false, width: 1440, height: 1000, webPreferences: {
    preload: path.join(root, "electron/preload.cjs"), contextIsolation: true, sandbox: false, backgroundThrottling: false
  } });
  win.webContents.on("console-message", event => { if (event.level === "error") errors.push(event.message); });
  const run = code => win.webContents.executeJavaScript(code);
  async function waitFor(code) {
    for (let attempt = 0; attempt < 100; attempt++) { if (await run(code)) return; await pause(50); }
    throw new Error(`UI timeout: ${code}`);
  }
  const click = label => run(`(() => { const button = [...document.querySelectorAll('#settings-updates button')].find(node => node.textContent.trim() === ${JSON.stringify(label)}); if (!button || button.disabled) throw new Error('Missing enabled button'); button.click(); })()`);
  const clickDialog = label => run(`(() => { const button = [...document.querySelectorAll('.app-update-dialog button')].find(node => (node.getAttribute('aria-label') || node.textContent.trim()) === ${JSON.stringify(label)}); if (!button || button.disabled) throw new Error('Missing dialog button'); button.click(); })()`);
  try {
    await win.loadFile(path.join(root, "dist/index.html"));
    await waitFor("document.querySelector('#settings-updates')?.textContent.includes('0.1.0')");
    await run("document.querySelector('#settings-updates').scrollIntoView()");
    await updates.check({ automatic: true });
    await waitFor("document.querySelector('.app-update-dialog')?.textContent.includes('0.2.0')");
    assert.ok(await run("document.querySelector('.app-update-release-notes').textContent.includes('修复人物卡加载 & 筛选')"));
    assert.equal(await run("document.querySelectorAll('.app-update-release-notes script, .app-update-release-notes img').length"), 0);
    assert.equal(await run("window.releaseNotesExecuted === true"), false);
    assert.equal(await run("document.activeElement.classList.contains('app-update-dialog')"), true);
    await clickDialog("不再提示此版本");
    await waitFor("document.querySelector('.app-update-dialog') === null");
    assert.deepEqual(preferences.load(), ["0.2.0"]);
    // Simulate a fresh main controller and renderer using the saved disk preference.
    updates = createController();
    await win.loadFile(path.join(root, "dist/index.html"));
    await waitFor("document.querySelector('#settings-updates')?.textContent.includes('0.1.0')");
    await updates.check({ automatic: true });
    await pause(100);
    assert.equal(await run("document.querySelector('.app-update-dialog') !== null"), false);
    assert.equal(await run("document.querySelector('.app-update-notice') !== null"), false);
    // An explicit check can still offer the ignored release.
    await run("window.desktopApi.checkAppUpdate()");
    await waitFor("document.querySelector('.app-update-dialog')?.textContent.includes('0.2.0')");
    await clickDialog("稍后处理更新");
    releaseVersion = "0.3.0";
    await updates.check({ automatic: true });
    await waitFor("document.querySelector('.app-update-dialog')?.textContent.includes('0.3.0')");
    const artifactRoot = path.join(root, "artifacts", "app-update");
    fs.mkdirSync(artifactRoot, { recursive: true });
    await pause(150);
    fs.writeFileSync(path.join(artifactRoot, "dialog-1440.png"), (await win.webContents.capturePage()).toPNG());
    win.setSize(1180, 820);
    await pause(150);
    const dialogLayout = await run(`(() => { const panel=document.querySelector('.app-update-dialog'); const rect=panel.getBoundingClientRect(); return { left:rect.left,right:rect.right,top:rect.top,bottom:rect.bottom,width:innerWidth,height:innerHeight }; })()`);
    assert.ok(dialogLayout.left >= 0 && dialogLayout.right <= dialogLayout.width && dialogLayout.top >= 0 && dialogLayout.bottom <= dialogLayout.height);
    fs.writeFileSync(path.join(artifactRoot, "dialog-1180.png"), (await win.webContents.capturePage()).toPNG());
    await clickDialog("更新");
    await waitFor("document.querySelector('#settings-updates progress')?.value === 42");
    assert.equal(await run("document.querySelector('.app-update-notice progress').value"), 42);
    finishDownload();
    await waitFor("document.querySelector('#settings-updates')?.textContent.includes('重启更新')");
    await click("重启更新");
    await waitFor("document.querySelector('#settings-updates')?.textContent.includes('仍有后台任务')");
    assert.equal(installed, 0);
    await pause(150);
    fs.writeFileSync(path.join(artifactRoot, "settings-1440.png"), (await win.webContents.capturePage()).toPNG());
    win.setSize(1180, 820);
    await pause(150);
    const layout = await run(`(() => { const panel = document.querySelector('#settings-updates'); const rect = panel.getBoundingClientRect(); const buttons = [...panel.querySelectorAll('button')].map(node => node.getBoundingClientRect()); return { panel: {left:rect.left,right:rect.right}, buttons: buttons.map(rect => ({left:rect.left,right:rect.right})), width:innerWidth }; })()`);
    assert.ok(layout.buttons.every(rect => rect.left >= layout.panel.left && rect.right <= layout.panel.right + 1));
    assert.ok(layout.panel.right <= layout.width + 1);
    fs.writeFileSync(path.join(artifactRoot, "settings-1180.png"), (await win.webContents.capturePage()).toPNG());
    taskRunning = false;
    await click("重启更新");
    await pause(100);
    assert.equal(installed, 1);
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ ok: true, checks: ["production preload", "automatic update dialog", "release notes as inert text", "ignore persisted on disk", "restart suppresses ignored version", "manual check bypasses ignore", "later version prompts", "download progress", "global notice", "busy task refusal", "retry install", "1440/1180 layouts"], profile, artifacts: artifactRoot }));
    app.exit(0);
  } catch (error) { console.error(error.stack, errors); app.exit(1); }
});
