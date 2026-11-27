const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const yaml = require("js-yaml");
const asar = require("@electron/asar");
const root = path.resolve(__dirname, "..");
const pkg = require("../package.json");
const release = path.join(root, "release");
const metadata = yaml.load(fs.readFileSync(path.join(release, "latest.yml"), "utf8"));
if (metadata.version !== pkg.version) throw new Error("latest.yml version does not match package.json");
for (const entry of metadata.files || []) {
  const name = decodeURIComponent(entry.url);
  if (name !== path.basename(name)) throw new Error("Unexpected artifact path");
  const file = path.join(release, name);
  const bytes = fs.readFileSync(file);
  if (crypto.createHash("sha512").update(bytes).digest("base64") !== entry.sha512) throw new Error(`Checksum mismatch: ${name}`);
  if (entry.size !== bytes.length) throw new Error(`Size mismatch: ${name}`);
  if (!fs.existsSync(`${file}.blockmap`)) throw new Error(`Missing blockmap: ${name}`);
}
if (!metadata.files?.length) throw new Error("No update artifacts in latest.yml");
const archive = path.join(release, "win-unpacked", "resources", "app.asar");
const entries = asar.listPackage(archive).map(value => value.replaceAll("\\", "/"));
if (!entries.includes("/node_modules/electron-updater/out/main.js")) throw new Error("Packaged updater dependency is missing");
const installerInclude = asar.extractFile(archive, "build-resources/installer.nsh").toString("utf8");
if (!installerInclude.includes("STAR_MANAGER_INSTALL_SUBFOLDER_HELPER")
    || !entries.includes("/build-resources/install-directory.nsh")) {
  throw new Error("Packaged installation subfolder rules are missing");
}
if (!installerInclude.includes("!macro customRemoveFiles") || !installerInclude.includes('"preserveRuntime":true')
    || !installerInclude.includes("STAR_MANAGER_RUNTIME_SAFE_UPGRADE_HELPER")) {
  throw new Error("Packaged installer runtime-preservation rules are missing");
}
const config = yaml.load(fs.readFileSync(path.join(release, "win-unpacked", "resources", "app-update.yml"), "utf8"));
if (config.provider !== "github" || config.owner !== "lunaburg" || config.repo !== "Star_Manager") throw new Error("Unexpected update provider");
for (const name of [
  "backend/star_manager_backend.exe",
  "backend/_internal/base_library.zip",
  "backend/_internal/archspec/json/cpu/microarchitectures.json",
  "backend/_internal/archspec/json/cpu/cpuid.json",
  "backend/_internal/UnityPy/resources/lzma.tpk",
  "runtime-seed/remote/remote_zipmod_index.sqlite"
]) {
  if (!fs.existsSync(path.join(release, "win-unpacked", "resources", name))) throw new Error(`Missing packaged resource: ${name}`);
}
console.log(`Release ${pkg.version}: installer, blockmap, SHA-512, updater dependencies, runtime-preservation rules and resources verified.`);
