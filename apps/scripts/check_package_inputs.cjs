const fs = require("node:fs");
const path = require("node:path");
const { REQUIRED_PLUGIN_FILE_NAMES: requiredPluginFileNames } = require("../electron/game-plugins.cjs");

const root = path.join(__dirname, "..");
const previewRoot = path.join(root, "build/unity6-preview-builtin");
for (const name of [
  "build-info.json",
  "StarManager.Unity6Preview.exe",
  "UnityPlayer.dll",
  "StarManager.Unity6Preview_Data/Managed/StarManager.Unity6Preview.dll",
  "StarManager.Unity6Preview_Data/StreamingAssets/furuta-yuka.pose",
  "MonoBleedingEdge/EmbedRuntime/mono-2.0-bdwgc.dll"
]) {
  const input = path.join(previewRoot, name);
  if (!fs.existsSync(input)) throw new Error(`Unity 6 preview input is missing: ${input}. Run tools/unity6-preview/build.ps1 before packaging.`);
}
const previewInfo = JSON.parse(fs.readFileSync(path.join(previewRoot, "build-info.json"), "utf8"));
if (previewInfo.pipeline !== "Built-in" || previewInfo.embeddedReusable !== true) {
  throw new Error("Packaging requires the current Built-in Unity 6 preview Player. Run tools/unity6-preview/build.ps1 before packaging.");
}
const remoteIndexPath = path.join(
  root,
  "backend",
  "runtime",
  "remote",
  "remote_zipmod_index.sqlite"
);
const bundledPluginDirectory = path.join(root, "tools", "StarManager");

if (!fs.existsSync(remoteIndexPath) || !fs.statSync(remoteIndexPath).isFile()) {
  console.error(`Required remote mod database is missing: ${remoteIndexPath}`);
  console.error("Build or place the remote index before running npm run package:win.");
  process.exit(1);
}

console.log(`Package input found: ${remoteIndexPath}`);

const missingPlugins = requiredPluginFileNames.filter((fileName) => {
  const filePath = path.join(bundledPluginDirectory, fileName);
  return !fs.existsSync(filePath) || !fs.statSync(filePath).isFile();
});
if (missingPlugins.length) {
  console.error(`Required bundled Star Manager plugins are missing from ${bundledPluginDirectory}:`);
  missingPlugins.forEach((fileName) => console.error(`- ${fileName}`));
  process.exit(1);
}

console.log(`Bundled Star Manager plugins found: ${requiredPluginFileNames.join(", ")}`);
