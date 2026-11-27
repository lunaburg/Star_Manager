const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { resolveRuntimeDirectory, importLegacyRuntime, prepareRuntimeDirectory } = require("./runtime-data.cjs");

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "star-manager-update-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}

test("packaged runtime stays beside the executable; development keeps its root", () => {
  const config = { packaged: true, installed: true, executable: path.resolve("program/Star_Manager.exe"), appData: path.resolve("profile"), developmentRoot: "development" };
  assert.equal(resolveRuntimeDirectory(config), path.resolve("program/runtime"));
  assert.equal(resolveRuntimeDirectory({ ...config, installed: false }), path.resolve("program/runtime"));
  assert.equal(resolveRuntimeDirectory({ ...config, packaged: false }), "development");
});

test("import preserves source and destination backup, rebases recycle bin payloads", (t) => {
  const root = fixture(t);
  const source = path.join(root, "old-runtime"), target = path.join(root, "new-runtime");
  fs.mkdirSync(source); fs.mkdirSync(target);
  fs.writeFileSync(path.join(source, "star_manager.sqlite"), "old database");
  fs.writeFileSync(path.join(target, "star_manager.sqlite"), "new database");
  fs.writeFileSync(path.join(source, "record.json"), JSON.stringify({ payload_path: path.join(source, "trash/file.png"), source_path: path.join(root, "game/card.png") }));
  const backup = importLegacyRuntime(source, target);
  assert.equal(fs.readFileSync(path.join(source, "star_manager.sqlite"), "utf8"), "old database");
  assert.equal(fs.readFileSync(path.join(backup, "star_manager.sqlite"), "utf8"), "new database");
  assert.equal(fs.readFileSync(path.join(target, "star_manager.sqlite"), "utf8"), "old database");
  const record = JSON.parse(fs.readFileSync(path.join(target, "record.json")));
  assert.equal(record.payload_path, path.join(target, "trash/file.png"));
  assert.equal(record.source_path, path.join(root, "game/card.png"));
  assert.throws(() => importLegacyRuntime(source, path.join(source, "nested")), /独立/);
});

test("invalid import never replaces current user data", (t) => {
  const root = fixture(t), source = path.join(root, "source"), target = path.join(root, "target");
  fs.mkdirSync(source); fs.mkdirSync(target);
  fs.writeFileSync(path.join(source, "star_manager.sqlite"), "source");
  fs.writeFileSync(path.join(source, "record.json"), "invalid JSON");
  fs.writeFileSync(path.join(target, "star_manager.sqlite"), "keep");
  assert.throws(() => importLegacyRuntime(source, target));
  assert.equal(fs.readFileSync(path.join(target, "star_manager.sqlite"), "utf8"), "keep");
});

test("bundled remote index refresh leaves local state and recycle bin intact", (t) => {
  const root = fixture(t), runtime = path.join(root, "runtime"), seedDirectory = path.join(root, "seed");
  fs.mkdirSync(runtime); fs.mkdirSync(seedDirectory);
  fs.writeFileSync(path.join(runtime, "star_manager.sqlite"), "user state");
  fs.writeFileSync(path.join(seedDirectory, "remote_zipmod_index.sqlite"), "seed");
  prepareRuntimeDirectory({ runtime, seedDirectory });
  fs.writeFileSync(path.join(seedDirectory, "remote_zipmod_index.sqlite"), "new remote data");
  prepareRuntimeDirectory({ runtime, seedDirectory });
  assert.equal(fs.readFileSync(path.join(runtime, "star_manager.sqlite"), "utf8"), "user state");
  assert.equal(fs.readFileSync(path.join(runtime, "remote/remote_zipmod_index.sqlite"), "utf8"), "new remote data");
});

test("startup never imports the old AppData runtime automatically", (t) => {
  const root = fixture(t), legacy = path.join(root, "profile", "star-manager", "runtime"), runtime = path.join(root, "install", "runtime");
  const seedDirectory = path.join(root, "seed");
  fs.mkdirSync(legacy, { recursive: true }); fs.mkdirSync(seedDirectory, { recursive: true });
  fs.writeFileSync(path.join(legacy, "star_manager.sqlite"), "legacy database");
  fs.writeFileSync(path.join(seedDirectory, "remote_zipmod_index.sqlite"), "seed");
  prepareRuntimeDirectory({ runtime, seedDirectory });
  assert.equal(fs.existsSync(path.join(runtime, "star_manager.sqlite")), false);
  assert.equal(fs.existsSync(path.join(runtime, "legacy-runtime.json")), false);
  assert.equal(fs.readFileSync(path.join(runtime, "remote", "remote_zipmod_index.sqlite"), "utf8"), "seed");
  assert.equal(fs.readFileSync(path.join(legacy, "star_manager.sqlite"), "utf8"), "legacy database");
});
