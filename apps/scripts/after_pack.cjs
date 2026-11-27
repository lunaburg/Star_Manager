const fs = require("node:fs");
const path = require("node:path");
const { prepareRuntimePreservingInstaller } = require("./prepare_nsis_runtime_preservation.cjs");

// Runs before NSIS archives appOutDir. Clean only the generated build output,
// never the installed application's independent user-data directory.
module.exports = async ({ appOutDir, packager }) => {
  prepareRuntimePreservingInstaller(packager.projectDir);
  const output = path.resolve(appOutDir);
  const releaseRoot = path.resolve(packager.projectDir, "release");
  const relative = path.relative(releaseRoot, output);
  if (!relative || relative.startsWith("..") || path.isAbsolute(relative)) throw new Error(`Unexpected packaging output: ${output}`);
  // The local Electron distribution can contain logs from previous launches.
  fs.rmSync(path.join(output, "debug.log"), { force: true });
  for (const name of ["runtime", "star-manager-installed.json"]) {
    const target = path.join(output, name);
    fs.rmSync(target, { recursive: true, force: true });
  }
};
