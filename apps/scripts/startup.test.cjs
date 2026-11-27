const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");

const source = fs.readFileSync(path.join(__dirname, "../src/App.vue"), "utf8");
const from = source.indexOf('    log(`[Settings] 已读取游戏目录：${gameDir}`);', source.indexOf("async function loadAppSettingsInternal("));
const to = source.indexOf("\n  } catch (error)", from);
assert.ok(from > 0 && to > from);

function harness(checkChanges = true) {
  const started = [];
  const pending = new Map();
  const hold = name => () => {
    started.push(name);
    return new Promise(resolve => pending.set(name, resolve));
  };
  const state = vm.createContext({
    gameDir: "D:/isolated-game", managerSettings: { checkDatabaseChangesOnStartup: checkChanges },
    log() {}, measureStep: (_name, action) => action(),
    validateGameDir: async () => { started.push("validate"); },
    ensureGamePlugins: hold("plugins"), loadStartPluginSettings: hold("plugin-settings"),
    loadPluginStats: hold("plugin-stats"), loadCardTree: hold("cards"),
    ensureClothesLibraryLoaded: hold("clothes"), ensureSceneLibraryLoaded: hold("scenes"),
    refreshWorkbenchProjects: hold("workbench"), loadGameSetup: hold("setup"),
    checkStartupDatabaseChanges: async () => { started.push("changes"); }
  });
  vm.runInContext(`async function initialize() { ${source.slice(from, to)} }`, state);
  return { state, started, pending };
}
const tick = () => new Promise(resolve => setImmediate(resolve));

test("startup overlaps independent reads and waits for plugin installation before plugin inventory", async () => {
  const { state, started, pending } = harness();
  const startup = state.initialize();
  await tick();
  assert.deepEqual([...started].sort(), ["validate", "plugins", "cards", "clothes", "scenes", "workbench", "setup"].sort());
  pending.get("plugins")();
  await tick();
  assert.ok(started.includes("plugin-settings"));
  assert.ok(!started.includes("plugin-stats"));
  pending.get("plugin-settings")();
  await tick();
  assert.ok(started.includes("plugin-stats"));
  for (const name of ["plugin-stats", "cards", "clothes", "workbench", "setup"]) pending.get(name)();
  await tick();
  assert.ok(!started.includes("changes"), "database mutations must wait for card startup reads");
  pending.get("scenes")();
  await startup;
  assert.equal(started.at(-1), "changes");
});

test("startup honors disabled database change detection", async () => {
  const { state, started, pending } = harness(false);
  const startup = state.initialize();
  for (let iteration = 0; iteration < 4; iteration++) {
    await tick();
    for (const resolve of pending.values()) resolve();
  }
  await startup;
  assert.ok(!started.includes("changes"));
});
