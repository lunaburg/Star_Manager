const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const mode = process.argv[2] || "check";
const root = path.join(__dirname, "..");
const defaultPythonExecutable = "D:\\desktop_app\\anaconda\\envs\\mm_env\\python.exe";
const pythonExecutable = process.env.PYTHON_EXECUTABLE || defaultPythonExecutable;
const condaEnv = process.env.STAR_MANAGER_CONDA_ENV || "mm_env";

function getPythonEnvironmentRoot() {
  return path.dirname(pythonExecutable);
}

function getCondaBinaryArgs() {
  const libraryBin = path.join(getPythonEnvironmentRoot(), "Library", "bin");
  const pythonRoot = getPythonEnvironmentRoot();
  const binaryEntries = [
    [path.join(libraryBin, "libexpat.dll"), "."],
    [path.join(libraryBin, "libbz2.dll"), "."],
    [path.join(libraryBin, "ffi-8.dll"), "."],
    [path.join(libraryBin, "isa-l.dll"), "."],
    [
      path.join(
        pythonRoot,
        "Lib",
        "site-packages",
        "fmod_toolkit",
        "libfmod",
        "Windows",
        "x64",
        "fmod.dll"
      ),
      path.join("fmod_toolkit", "libfmod", "Windows", "x64")
    ]
  ];

  return binaryEntries.flatMap(([binaryPath, destination]) => {
    return fs.existsSync(binaryPath) ? ["--add-binary", `${binaryPath}${path.delimiter}${destination}`] : [];
  });
}

const pythonArgsByMode = {
  check: [
    "-m",
    "py_compile",
    "backend/app/server.py",
    "backend/app/bridge.py",
    "backend/star_manager/services/sims4_workbench.py",
    "scripts/extract_ts4_package_fbx.py"
  ],
  dev: ["backend/app/server.py"],
  "check-package-deps": ["scripts/check_package_deps.py"],
  pyinstaller: [
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onedir",
    "--name",
    "star_manager_backend",
    "--distpath",
    "build/backend",
    "--workpath",
    "build/pyinstaller",
    "--specpath",
    "build",
    "--paths",
    "backend",
    "--paths",
    "backend/app",
    "--paths",
    "scripts",
    "--hidden-import",
    "pyexpat",
    "--hidden-import",
    "xml.parsers.expat",
    "--hidden-import",
    "extract_ts4_package_fbx",
    "--add-data",
    `${path.join(root, "backend", "star_manager", "data", "plugin_descriptions.json")}${path.delimiter}star_manager/data`,
    ...["ts4_reference_rig.fbx", "attach_ts4_skin_blender.py"].flatMap((name) => [
      "--add-data",
      `${path.join(root, "resources", "sims4", name)}${path.delimiter}sims4`
    ]),
    "--exclude-module",
    "pytest",
    "--exclude-module",
    "_pytest",
    "--collect-submodules",
    "PIL",
    "--collect-submodules",
    "UnityPy",
    "--collect-data",
    "UnityPy",
    "--collect-submodules",
    "texture2ddecoder",
    "--collect-submodules",
    "etcpak",
    "--collect-submodules",
    "astc_encoder",
    "--collect-all",
    "fmod_toolkit",
    "--collect-data",
    "archspec",
    ...["pillow", "UnityPy", "texture2ddecoder", "etcpak", "astc-encoder-py", "archspec"]
      .flatMap((name) => ["--copy-metadata", name]),
    ...getCondaBinaryArgs(),
    "backend/app/server.py"
  ]
};

if (!pythonArgsByMode[mode]) {
  console.error(`Unknown python script mode: ${mode}`);
  process.exit(1);
}

const command = pythonExecutable || "conda";
const args = pythonExecutable
  ? pythonArgsByMode[mode]
  : ["run", "-n", condaEnv, "python", ...pythonArgsByMode[mode]];

const child = spawn(command, args, {
  cwd: root,
  stdio: "inherit",
  shell: false,
  windowsHide: true
});

child.on("exit", (code, signal) => {
  if (signal) {
    console.error(`Python process exited by signal ${signal}`);
    process.exit(1);
  }
  process.exit(code ?? 0);
});
