const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { createAppUpdate, createMaintenanceGate, createUpdatePreferences } = require("./app-update.cjs");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

function fixture(overrides = {}) {
  const updater = new EventEmitter();
  const calls = [];
  updater.checkForUpdates = async () => updater.emit("update-available", { version: "0.2.0" });
  updater.downloadUpdate = async () => {
    updater.emit("download-progress", { percent: 35, transferred: 35, total: 100 });
    updater.emit("update-downloaded", { version: "0.2.0" });
  };
  updater.quitAndInstall = () => calls.push("install");
  const states = [];
  const controller = createAppUpdate({ updater, currentVersion: "0.1.0", enabled: true,
    prepareInstall: async () => calls.push("cleanup"), notify: value => states.push(value), ...overrides });
  return { updater, calls, states, controller };
}

test("download is explicit; install waits for backend cleanup", async () => {
  const installDirectory = "D:\\Apps and Tools\\Star_Manager";
  const { updater, calls, states, controller } = fixture({ installDirectory });
  updater.quitAndInstall = (silent, restart) => {
    assert.equal(updater.installDirectory, installDirectory);
    assert.equal(silent, false);
    assert.equal(restart, true);
    calls.push("install");
  };
  assert.equal(updater.autoDownload, false);
  assert.equal(updater.autoInstallOnAppQuit, false);
  assert.equal(updater.allowPrerelease, false);
  await controller.check();
  assert.equal(controller.snapshot().status, "available");
  assert.deepEqual(calls, []);
  await controller.download();
  assert.equal(states.find(value => value.status === "downloading" && value.percent === 35).total, 100);
  assert.equal(controller.snapshot().status, "downloaded");
  await controller.install();
  assert.deepEqual(calls, ["cleanup", "install"]);
});

test("automatic checks retain release notes and require an explicit download", async () => {
  const { updater, controller, calls } = fixture();
  updater.checkForUpdates = async () => updater.emit("update-available", {
    version: "0.2.0", releaseNotes: "<h2>更新内容</h2><ul><li>修复卡片加载</li></ul>"
  });
  await controller.check({ automatic: true });
  assert.equal(controller.snapshot().prompt, true);
  assert.match(controller.snapshot().releaseNotes, /修复卡片加载/);
  assert.deepEqual(calls, []);
  updater.checkForUpdates = async () => updater.emit("update-available", {
    version: "0.3.0", releaseNotes: [{ version: "0.3.0", note: "新版本" }, { version: "0.2.0", note: "旧版本" }]
  });
  await controller.check({ automatic: true });
  assert.equal(controller.snapshot().releaseNotes, "0.3.0\n新版本\n\n0.2.0\n旧版本");
  updater.checkForUpdates = async () => updater.emit("update-available", { version: "0.4.0" });
  await controller.check({ automatic: true });
  assert.equal(controller.snapshot().releaseNotes, "");
});

test("ignored versions survive restart, manual checks remain available, and a later version prompts", async t => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "star-manager-updates-"));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const preferences = createUpdatePreferences(path.join(directory, "update-preferences.json"));
  assert.deepEqual(preferences.load(), []);
  const options = () => ({ ignoredVersions: preferences.load(), persistIgnoredVersions: versions => preferences.save(versions) });
  const first = fixture(options());
  await first.controller.check({ automatic: true });
  assert.equal((await first.controller.ignore()).ok, true);
  assert.equal(first.controller.snapshot().prompt, false);
  const restarted = fixture(options());
  await restarted.controller.check({ automatic: true });
  assert.equal(restarted.controller.snapshot().status, "available");
  assert.equal(restarted.controller.snapshot().ignored, true);
  assert.equal(restarted.controller.snapshot().prompt, false);
  await restarted.controller.check();
  assert.equal(restarted.controller.snapshot().prompt, true);
  assert.equal((await restarted.controller.download()).ok, true);
  const newer = fixture(options());
  newer.updater.checkForUpdates = async () => newer.updater.emit("update-available", { version: "0.3.0" });
  await newer.controller.check({ automatic: true });
  assert.equal(newer.controller.snapshot().ignored, false);
  assert.equal(newer.controller.snapshot().prompt, true);
  await newer.controller.ignore();
  assert.deepEqual(preferences.load(), ["0.2.0", "0.3.0"]);
});

test("failed preference persistence leaves the prompt open and allows retry", async () => {
  let fail = true;
  const { controller } = fixture({ persistIgnoredVersions: async () => { if (fail) throw new Error("无法保存更新偏好"); } });
  await controller.check({ automatic: true });
  assert.equal((await controller.ignore()).ok, false);
  assert.equal(controller.snapshot().status, "available");
  assert.equal(controller.snapshot().prompt, true);
  assert.equal(controller.snapshot().ignored, false);
  assert.match(controller.snapshot().error, /无法保存/);
  fail = false;
  assert.equal((await controller.ignore()).ok, true);
  assert.equal(controller.snapshot().prompt, false);
});

test("busy backend keeps the downloaded update available for retry", async () => {
  let busy = true;
  const { controller, calls } = fixture({ prepareInstall: async () => { if (busy) throw new Error("后台任务运行中"); } });
  await controller.check(); await controller.download();
  assert.equal((await controller.install()).ok, false);
  assert.equal(controller.snapshot().status, "downloaded");
  assert.deepEqual(calls, []);
  busy = false;
  assert.equal((await controller.install()).ok, true);
  assert.deepEqual(calls, ["install"]);
});

test("failed network check can retry; overlapping checks are rejected", async () => {
  const { updater, controller } = fixture();
  let release;
  updater.checkForUpdates = () => new Promise((resolve) => { release = resolve; });
  const first = controller.check();
  assert.equal((await controller.check()).ok, false);
  release(); await first;
  updater.emit("error", new Error("network unavailable"));
  assert.equal(controller.snapshot().status, "error");
  updater.checkForUpdates = async () => updater.emit("update-not-available");
  await controller.check();
  assert.equal(controller.snapshot().status, "not-available");
});

test("installer failure restores the backend and permits retry", async () => {
  let recoveries = 0;
  const { updater, controller } = fixture({ recoverInstall: async () => { recoveries += 1; } });
  await controller.check(); await controller.download();
  updater.quitAndInstall = () => { throw new Error("installer unavailable"); };
  assert.equal((await controller.install()).ok, false);
  assert.equal(recoveries, 1);
  assert.equal(controller.snapshot().status, "downloaded");
});

test("development and unpacked apps never load or call an updater", async () => {
  const controller = createAppUpdate({ enabled: false, updater: null, currentVersion: "0.1.0" });
  assert.equal((await controller.check()).ok, false);
  assert.equal((await controller.download()).ok, false);
  assert.equal((await controller.install()).ok, false);
});

test("maintenance gate rejects active writes and new work after locking", async () => {
  const gate = createMaintenanceGate();
  let finish;
  const pending = gate.run(() => new Promise(resolve => { finish = resolve; }));
  assert.throws(() => gate.lock(), /操作进行中/);
  finish(); await pending;
  gate.lock();
  let ran = false;
  assert.equal((await gate.run(() => { ran = true; })).ok, false);
  assert.equal(ran, false);
  gate.unlock();
  await gate.run(() => { ran = true; });
  assert.equal(ran, true);
});
