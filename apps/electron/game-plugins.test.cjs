const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const childProcess = require("node:child_process");

const {
  REQUIRED_PLUGIN_FILE_NAMES,
  ensureBundledPlugins,
  getBundledPluginDirectory
} = require("./game-plugins.cjs");

function getPluginInstallDirectory(gameDir) {
  return path.join(gameDir, "BepInEx", "Plugins", "StarManager");
}

function createPluginFixture() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "star-manager-plugins-"));
  const gameDir = path.join(root, "game");
  const sourceDir = path.join(root, "bundled");
  fs.mkdirSync(gameDir, { recursive: true });
  fs.mkdirSync(sourceDir, { recursive: true });
  fs.writeFileSync(path.join(gameDir, "HoneySelect2.exe"), "game");
  REQUIRED_PLUGIN_FILE_NAMES.forEach((fileName, index) => {
    fs.writeFileSync(path.join(sourceDir, fileName), `plugin-${index}`);
  });
  return { root, gameDir, sourceDir, databasePath: path.join(root, "runtime", "star_manager.sqlite") };
}

function removeFixture(root) {
  fs.rmSync(root, { recursive: true, force: true });
}

test("bundled plugin installation installs missing plugins and replaces mismatched versions", async () => {
  const fixture = createPluginFixture();
  try {
    const first = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir,
      databasePath: fixture.databasePath
    });
    assert.equal(first.ok, true);
    assert.equal(first.installed_count, REQUIRED_PLUGIN_FILE_NAMES.length);
    assert.equal(first.config_updated, true);
    assert.equal(first.database_path, fixture.databasePath);
    const configPath = path.join(fixture.gameDir, "BepInEx", "config", "star.manager.thumbnailcache.cfg");
    assert.equal(fs.readFileSync(configPath, "utf8").includes(`DatabasePath = ${fixture.databasePath}`), true);
    const characterCardConfigPath = path.join(fixture.gameDir, "BepInEx", "config", "star.manager.charactercarddirectorycache.cfg");
    assert.equal(fs.readFileSync(characterCardConfigPath, "utf8").includes(`DatabasePath = ${fixture.databasePath}`), true);
    for (const fileName of REQUIRED_PLUGIN_FILE_NAMES) {
      assert.equal(
        fs.readFileSync(path.join(getPluginInstallDirectory(fixture.gameDir), fileName), "utf8").startsWith("plugin-"),
        true
      );
    }

    const target = path.join(getPluginInstallDirectory(fixture.gameDir), REQUIRED_PLUGIN_FILE_NAMES[0]);
    fs.writeFileSync(target, "user-version");
    const second = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir,
      databasePath: fixture.databasePath
    });
    assert.equal(second.ok, true);
    assert.equal(second.installed_count, 0);
    assert.equal(second.updated_count, 1);
    assert.equal(second.destination_dir, getPluginInstallDirectory(fixture.gameDir));
    assert.equal(fs.readFileSync(target, "utf8"), "plugin-0");
    const third = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir,
      databasePath: fixture.databasePath
    });
    assert.equal(third.updated_count, 0);
    assert.equal(third.installed_count, 0);
    assert.equal(third.config_updated, false);
    assert.equal(third.character_card_config_updated, false);
  } finally {
    removeFixture(fixture.root);
  }
});

test("character card read probe is not part of the automatic plugin bundle", () => {
  assert.equal(REQUIRED_PLUGIN_FILE_NAMES.includes("StarManager.CharacterCardReadProbe.dll"), false);
});

test("a disabled plugin counts as installed without being re-enabled", async () => {
  const fixture = createPluginFixture();
  try {
    const pluginDir = getPluginInstallDirectory(fixture.gameDir);
    fs.mkdirSync(pluginDir, { recursive: true });
    fs.writeFileSync(path.join(pluginDir, `${REQUIRED_PLUGIN_FILE_NAMES[0].slice(0, -4)}.dl_`), "disabled");

    const result = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir,
      databasePath: fixture.databasePath
    });
    assert.equal(result.ok, true);
    assert.equal(result.installed_count, REQUIRED_PLUGIN_FILE_NAMES.length - 1);
    assert.equal(result.updated_count, 1);
    assert.equal(fs.existsSync(path.join(pluginDir, `${REQUIRED_PLUGIN_FILE_NAMES[0].slice(0, -4)}.dl_`)), true);
    assert.equal(fs.readFileSync(path.join(pluginDir, `${REQUIRED_PLUGIN_FILE_NAMES[0].slice(0, -4)}.dl_`), "utf8"), "plugin-0");
    assert.equal(fs.existsSync(path.join(pluginDir, REQUIRED_PLUGIN_FILE_NAMES[0])), false);
  } finally {
    removeFixture(fixture.root);
  }
});

test("a legacy disabled plugin is still treated as installed", async () => {
  const fixture = createPluginFixture();
  try {
    const pluginDir = getPluginInstallDirectory(fixture.gameDir);
    fs.mkdirSync(pluginDir, { recursive: true });
    fs.writeFileSync(path.join(pluginDir, `${REQUIRED_PLUGIN_FILE_NAMES[0]}.disabled`), "legacy");

    const result = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir,
      databasePath: fixture.databasePath
    });
    assert.equal(result.ok, true);
    assert.equal(result.installed_count, REQUIRED_PLUGIN_FILE_NAMES.length - 1);
    assert.equal(result.updated_count, 1);
    assert.equal(fs.existsSync(path.join(pluginDir, `${REQUIRED_PLUGIN_FILE_NAMES[0]}.disabled`)), true);
    assert.equal(fs.readFileSync(path.join(pluginDir, `${REQUIRED_PLUGIN_FILE_NAMES[0]}.disabled`), "utf8"), "plugin-0");
    assert.equal(fs.existsSync(path.join(pluginDir, REQUIRED_PLUGIN_FILE_NAMES[0])), false);
  } finally {
    removeFixture(fixture.root);
  }
});

test("packaged and development resource paths are resolved separately", () => {
  assert.equal(
    getBundledPluginDirectory({ appIsPackaged: true, resourcesPath: "C:\\app\\resources" }),
    path.join("C:\\app\\resources", "StarManager")
  );
  assert.equal(
    getBundledPluginDirectory({ appIsPackaged: false, sourceDirectory: "C:\\source\\StarManager" }),
    path.resolve("C:\\source\\StarManager")
  );
});

test("thumbnail cache config follows the database and preserves other settings", async () => {
  const fixture = createPluginFixture();
  try {
    const configDirectory = path.join(fixture.gameDir, "BepInEx", "config");
    const configPath = path.join(configDirectory, "star.manager.thumbnailcache.cfg");
    fs.mkdirSync(configDirectory, { recursive: true });
    fs.writeFileSync(configPath, [
      "\uFEFF[General]",
      "# 保留用户设置",
      "Enabled = false",
      "",
      "[Cache]",
      "DatabasePath = D:\\old\\star_manager.sqlite",
      "RefreshSeconds = 90",
      ""
    ].join("\r\n"), "utf8");

    const result = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir,
      databasePath: fixture.databasePath
    });
    const config = fs.readFileSync(configPath, "utf8");
    assert.equal(result.ok, true);
    assert.match(config, /Enabled = false/);
    assert.equal(config.includes(`DatabasePath = ${fixture.databasePath}`), true);
    assert.match(config, /RefreshSeconds = 90/);
    assert.equal((config.match(/DatabasePath\s*=/g) || []).length, 1);
    assert.equal(config.startsWith("\uFEFF[General]\r\n# 保留用户设置\r\n"), true);

    const movedDatabase = path.join(fixture.root, "新版管理器", "runtime", "star_manager.sqlite");
    const repeated = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir,
      databasePath: movedDatabase
    });
    assert.equal(repeated.ok, true);
    assert.equal(repeated.installed_count, 0);
    assert.equal(repeated.updated_count, 0);
    assert.equal(repeated.config_updated, true);
    assert.equal(repeated.character_card_config_updated, true);
    assert.equal(fs.readFileSync(configPath, "utf8").includes(`DatabasePath = ${movedDatabase}`), true);
  } finally {
    removeFixture(fixture.root);
  }
});

test("missing cache keys are added in their section without changing other sections", async () => {
  const fixture = createPluginFixture();
  try {
    const options = { sourceDirectory: fixture.sourceDir, databasePath: fixture.databasePath };
    const first = await ensureBundledPlugins(fixture.gameDir, options);
    const configPath = first.config_path;
    const characterCardConfigPath = first.character_card_config_path;
    for (const content of [
      "[General]\nEnabled = false\n",
      "[Cache]\nRefreshSeconds = 90\n[Other]\nDatabasePath = other-plugin\n"
    ]) {
      fs.writeFileSync(configPath, content, "utf8");
      const result = await ensureBundledPlugins(fixture.gameDir, options);
      const updated = fs.readFileSync(configPath, "utf8");
      assert.equal(result.ok, true);
      assert.equal(updated.includes(`DatabasePath = ${fixture.databasePath}`), true);
      if (content.includes("[Other]")) {
        assert.equal(updated.includes("[Other]\nDatabasePath = other-plugin\n"), true);
      } else {
        assert.equal(updated.startsWith("[General]\nEnabled = false\n"), true);
      }
    }
    fs.rmSync(configPath);
    fs.mkdirSync(configPath);
    const failed = await ensureBundledPlugins(fixture.gameDir, options);
    assert.equal(failed.ok, false);
    assert.match(failed.error, /配置目标不是普通文件/);
    fs.rmSync(characterCardConfigPath);
  } finally {
    removeFixture(fixture.root);
  }
});

test("plugin metadata uses one asynchronous batch and retains same-version installs", { skip: process.platform !== "win32" }, async (t) => {
  const fixture = createPluginFixture();
  const batches = [];
  try {
    const pluginDir = getPluginInstallDirectory(fixture.gameDir);
    fs.mkdirSync(pluginDir, { recursive: true });
    for (const name of REQUIRED_PLUGIN_FILE_NAMES) fs.writeFileSync(path.join(pluginDir, name), "same version, different bytes");
    let release;
    t.mock.method(childProcess, "execFile", (_command, _args, options, callback) => {
      const paths = JSON.parse(options.env.STAR_MANAGER_PLUGIN_VERSION_PATHS);
      batches.push(paths);
      release = () => callback(null, JSON.stringify(paths.map(file => ({ path: file, version: "1.2.3.0" }))));
    });
    const pending = ensureBundledPlugins(fixture.gameDir, { sourceDirectory: fixture.sourceDir, databasePath: fixture.databasePath });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(batches.length, 1);
    assert.equal(batches[0].length, REQUIRED_PLUGIN_FILE_NAMES.length * 2);
    assert.equal(fs.existsSync(path.join(fixture.gameDir, "BepInEx/config")), false);
    release();
    const result = await pending;
    assert.equal(result.updated_count, 0);
    assert.ok(result.plugins.every(plugin => plugin.version_match && plugin.source_version === "1.2.3.0"));
    for (const name of REQUIRED_PLUGIN_FILE_NAMES) assert.equal(fs.readFileSync(path.join(pluginDir, name), "utf8"), "same version, different bytes");
  } finally {
    removeFixture(fixture.root);
  }
});

test("concurrent installation requests serialize for the same game", async () => {
  const fixture = createPluginFixture();
  try {
    const options = { sourceDirectory: fixture.sourceDir, databasePath: fixture.databasePath };
    const [first, second] = await Promise.all([
      ensureBundledPlugins(fixture.gameDir, options), ensureBundledPlugins(fixture.gameDir, options)
    ]);
    assert.equal(first.ok, true);
    assert.equal(second.ok, true);
    assert.equal(first.installed_count, REQUIRED_PLUGIN_FILE_NAMES.length);
    assert.equal(second.installed_count, 0);
    assert.equal(second.updated_count, 0);
  } finally {
    removeFixture(fixture.root);
  }
});

test("metadata subprocess failure falls back to hashes and preserves disabled state", { skip: process.platform !== "win32" }, async (t) => {
  const fixture = createPluginFixture();
  try {
    const pluginDir = getPluginInstallDirectory(fixture.gameDir);
    fs.mkdirSync(pluginDir, { recursive: true });
    const disabled = path.join(pluginDir, REQUIRED_PLUGIN_FILE_NAMES[0].replace(/\.dll$/, ".dl_"));
    fs.copyFileSync(path.join(fixture.sourceDir, REQUIRED_PLUGIN_FILE_NAMES[0]), disabled);
    t.mock.method(childProcess, "execFile", (_command, _args, _options, callback) => {
      setImmediate(() => callback(new Error("metadata unavailable")));
    });
    const result = await ensureBundledPlugins(fixture.gameDir, {
      sourceDirectory: fixture.sourceDir, databasePath: fixture.databasePath
    });
    assert.equal(result.ok, true);
    assert.equal(result.updated_count, 0);
    assert.equal(result.installed_count, REQUIRED_PLUGIN_FILE_NAMES.length - 1);
    assert.equal(fs.existsSync(disabled), true);
    assert.equal(fs.existsSync(path.join(pluginDir, REQUIRED_PLUGIN_FILE_NAMES[0])), false);
  } finally {
    removeFixture(fixture.root);
  }
});
