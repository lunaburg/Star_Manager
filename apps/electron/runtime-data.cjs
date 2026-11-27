const fs = require("node:fs");
const path = require("node:path");

const INSTALL_MARKER = "star-manager-installed.json";
const REMOTE_INDEX = "remote_zipmod_index.sqlite";

function isInstalled(executable) {
  return fs.existsSync(path.join(path.dirname(executable), INSTALL_MARKER));
}

function resolveRuntimeDirectory({ packaged, executable, developmentRoot }) {
  if (!packaged) return developmentRoot;
  // Keep installed data beside the executable so the application directory is
  // self-contained. Do not automatically migrate the previous AppData runtime.
  return path.join(path.dirname(executable), "runtime");
}

function validateLegacyRuntime(source, target) {
  const resolved = path.resolve(source);
  const destination = path.resolve(target);
  const relative = path.relative(resolved, destination);
  const reverse = path.relative(destination, resolved);
  if (!relative || !reverse || (!relative.startsWith("..") && !path.isAbsolute(relative))
      || (!reverse.startsWith("..") && !path.isAbsolute(reverse))) {
    throw new Error("请选择独立的旧版数据目录");
  }
  if (!fs.statSync(path.join(resolved, "star_manager.sqlite")).isFile()) throw new Error("目录中没有旧版数据库");
  return resolved;
}

// Copy into a staging directory first. Keep the source and previous destination
// as recoverable backups; never merge unrelated databases or recycle bins.
function importLegacyRuntime(source, target) {
  source = validateLegacyRuntime(source, target);
  const staging = `${target}.import-${Date.now()}`;
  const backup = `${target}.backup-${Date.now()}`;
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.cpSync(source, staging, { recursive: true, errorOnExist: true, force: false });
  function rebase(value) {
    if (typeof value === "string") {
      const normalized = value.replaceAll("\\", "/");
      const prefix = source.replaceAll("\\", "/").replace(/\/$/, "") + "/";
      if (normalized.toLowerCase().startsWith(prefix.toLowerCase())) return path.join(target, normalized.slice(prefix.length));
      return value;
    }
    if (Array.isArray(value)) return value.map(rebase);
    if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, rebase(item)]));
    return value;
  }
  function rebaseJson(directory) {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      const file = path.join(directory, entry.name);
      if (entry.isDirectory()) rebaseJson(file);
      else if (entry.isFile() && entry.name.endsWith(".json")) {
        // JSON caches may be malformed, but recycle-bin and pending-operation
        // records must be valid before committing the imported directory.
        const record = JSON.parse(fs.readFileSync(file, "utf8"));
        fs.writeFileSync(file, JSON.stringify(rebase(record), null, 2));
      }
    }
  }
  rebaseJson(staging);
  fs.writeFileSync(path.join(staging, "legacy-runtime.json"), JSON.stringify({ source, importedAt: new Date().toISOString() }));
  let saved = false;
  try {
    if (fs.existsSync(target)) { fs.renameSync(target, backup); saved = true; }
    fs.renameSync(staging, target);
  } catch (error) {
    if (saved && !fs.existsSync(target)) fs.renameSync(backup, target);
    throw error;
  }
  return saved ? backup : "";
}

function prepareRuntimeDirectory({ runtime, seedDirectory }) {
  fs.mkdirSync(path.join(runtime, "remote"), { recursive: true });
  const source = path.join(seedDirectory, REMOTE_INDEX);
  const target = path.join(runtime, "remote", REMOTE_INDEX);
  if (!fs.existsSync(source)) throw new Error("发行包缺少远端模组索引");
  const signature = `${fs.statSync(source).size}:${fs.statSync(source).mtimeMs}`;
  const stamp = path.join(runtime, "remote", "bundled-index-version.txt");
  if (!fs.existsSync(target) || !fs.existsSync(stamp) || fs.readFileSync(stamp, "utf8") !== signature) {
    fs.copyFileSync(source, `${target}.tmp`);
    fs.renameSync(`${target}.tmp`, target);
    fs.writeFileSync(stamp, signature);
  }
}

module.exports = { INSTALL_MARKER, isInstalled, resolveRuntimeDirectory, validateLegacyRuntime, importLegacyRuntime, prepareRuntimeDirectory };
