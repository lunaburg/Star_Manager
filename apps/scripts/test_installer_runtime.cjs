// Compiles and runs the actual removal macro without product registry keys,
// shortcuts, a real installation, or touching any existing user runtime.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { prepareRuntimePreservingInstaller } = require("./prepare_nsis_runtime_preservation.cjs");
const execute = promisify(execFile);

function findCompiler(directory, depth = 0) {
  if (depth > 4 || !fs.existsSync(directory)) return "";
  const direct = path.join(directory, "makensis.exe");
  if (fs.existsSync(direct)) return direct;
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const found = findCompiler(path.join(directory, entry.name), depth + 1);
    if (found) return found;
  }
  return "";
}

async function main() {
  const project = path.resolve(__dirname, "..");
  fs.mkdirSync(path.join(project, ".test-tmp"), { recursive: true });
  const root = fs.mkdtempSync(path.join(project, ".test-tmp", "nsis-runtime-"));
  const compiler = process.env.NSIS_MAKENSIS || findCompiler(path.join(process.env.LOCALAPPDATA, "electron-builder", "Cache"));
  assert.ok(compiler, "Build the NSIS installer first, or set NSIS_MAKENSIS");
  const helper = fs.readFileSync(prepareRuntimePreservingInstaller(project), "utf8");
  assert.ok(helper.includes('File /oname=$PLUGINSDIR\\old-uninstaller.exe "${UNINSTALLER_OUT_FILE}"'));
  assert.ok(!helper.includes('ExecWait \'"$uninstallerFileName"'));
  const upstream = fs.readFileSync(path.join(path.dirname(require.resolve("app-builder-lib/package.json")), "templates/nsis/uninstaller.nsh"), "utf8");
  const functions = ["atomicRMDir", "restoreFiles"].map(name => {
    const found = upstream.match(new RegExp(`Function un\\.${name}\\r?\\n[\\s\\S]*?FunctionEnd`));
    assert.ok(found, `Missing upstream ${name}`);
    return found[0];
  }).join("\n\n");
  const generator = path.join(root, "generate-uninstaller.exe");
  const script = path.join(root, "runtime-test.nsi");
  fs.writeFileSync(script, `
Unicode true
!include LogicLib.nsh
!define PROJECT_DIR "${project}"
!define UNINSTALL_FILENAME "Uninstall Star_Manager.exe"
!include "${path.join(project, "build-resources/installer.nsh")}"
Name "Runtime preservation isolated test"
OutFile "${generator}"
RequestExecutionLevel user
SilentInstall silent
SilentUnInstall silent
Section
  CreateDirectory "$INSTDIR"
  WriteUninstaller "$INSTDIR\\\${UNINSTALL_FILENAME}"
SectionEnd
${functions}
Section "Uninstall"
  !insertmacro customRemoveFiles
SectionEnd
`);
  await execute(compiler, ["-V2", script], { windowsHide: true, timeout: 30000 });
  const checks = [];
  const directoryCases = [
    ["D:\\", "D:\\Star_Manager"],
    ["D:\\应用", "D:\\应用\\Star_Manager"],
    ["D:\\应用\\", "D:\\应用\\Star_Manager"],
    ["D:\\Star_Manager", "D:\\Star_Manager"],
    ["D:\\Star_Manager\\", "D:\\Star_Manager"],
    ["D:\\star_manager", "D:\\star_manager"],
    ["D:\\Star_Manager-backups\\软件", "D:\\Star_Manager-backups\\软件\\Star_Manager"],
    ["D:\\Star_Manager\\other", "D:\\Star_Manager\\other\\Star_Manager"],
    ["\\\\server\\share\\", "\\\\server\\share\\Star_Manager"]
  ];
  const directoryReport = path.join(root, "directory-results.txt");
  const directoryExe = path.join(root, "directory-test.exe");
  const directoryScript = path.join(root, "directory-test.nsi");
  fs.writeFileSync(directoryScript, `\uFEFF
Unicode true
!include LogicLib.nsh
Var mui.DirectoryPage.Directory
!include "${path.join(project, "build-resources/install-directory.nsh")}"
Name "Installation directory isolated test"
OutFile "${directoryExe}"
RequestExecutionLevel user
SilentInstall silent
Section
  FileOpen $9 "${directoryReport}" w
${directoryCases.map(([input]) => `  StrCpy $INSTDIR "${input}"
  Call StarManagerNormalizeInstallDirectory
  FileWriteUTF16LE $9 "$INSTDIR$\\r$\\n"
  ; Normalizing twice must not add a second application folder.
  Call StarManagerNormalizeInstallDirectory
  FileWriteUTF16LE $9 "$INSTDIR$\\r$\\n"`).join("\n")}
  FileClose $9
SectionEnd
`);
  await execute(compiler, ["-V2", directoryScript], { windowsHide: true, timeout: 30000 });
  await execute(directoryExe, [], { windowsHide: true, timeout: 30000 });
  assert.deepEqual(fs.readFileSync(directoryReport, "utf16le").trim().split("\r\n"),
    directoryCases.flatMap(([, expected]) => [expected, expected]));
  checks.push(`${directoryCases.length} directory cases: drive root, Unicode, trailing separators, existing folder, case, parent-name substring and UNC; idempotent`);
  const machine = path.join(root, "所有用户 Apps", "旧版自定义目录");
  const user = path.join(root, "当前用户", "Star_Manager");
  const stale = path.join(root, "stale");
  for (const directory of [machine, user]) {
    fs.mkdirSync(directory, { recursive: true });
    fs.writeFileSync(path.join(directory, "Star_Manager.exe"), "fixture");
  }
  const updateCases = [
    ["", machine, "", "all", machine],
    ["", "", user, "CurrentUser", user],
    ["", machine, user, "", ""],
    [machine, machine, user, "all", machine],
    [user, machine, user, "CurrentUser", user],
    [machine + '\\"', machine, user, "all", machine],
    [user.toLowerCase() + "\\", machine, user, "CurrentUser", user],
    [stale, machine, user, "", ""],
    ["", stale, user, "CurrentUser", user],
    ["", stale, "", "", ""],
    [machine, machine, machine, "", ""]
  ];
  const updateReport = path.join(root, "update-directory-results.txt");
  const updateExe = path.join(root, "update-directory-test.exe");
  const updateScript = path.join(root, "update-directory-test.nsi");
  fs.writeFileSync(updateScript, `\uFEFF
Unicode true
!include LogicLib.nsh
!define APP_EXECUTABLE_FILENAME "Star_Manager.exe"
!include "${path.join(project, "build-resources/update-install.nsh")}"
Name "Update directory isolated test"
OutFile "${updateExe}"
RequestExecutionLevel user
SilentInstall silent
Section
  FileOpen $9 "${updateReport}" w
${updateCases.map(([requested, registeredMachine, registeredUser]) => `
  StrCpy $0 '${requested}'
  StrCpy $1 "${registeredMachine}"
  StrCpy $2 "${registeredUser}"
  Call StarManagerResolveUpdateInstall
  FileWriteUTF16LE $9 "$starManagerUpdateScope|$starManagerUpdateDirectory$\\r$\\n"
`).join("\n")}
  FileClose $9
SectionEnd
`);
  await execute(compiler, ["-V2", updateScript], { windowsHide: true, timeout: 30000 });
  await execute(updateExe, [], { windowsHide: true, timeout: 30000 });
  assert.deepEqual(fs.readFileSync(updateReport, "utf16le").trim().split(/\r?\n/),
    updateCases.map(([, , , scope, directory]) => `${scope}|${directory}`));
  checks.push(`${updateCases.length} update directory cases: both scopes, legacy paths, Unicode, ambiguous or missing registrations`);
  if (process.argv.includes("--ui")) {
    const uiScript = path.join(root, "directory-ui-test.nsi");
    fs.writeFileSync(uiScript, `
Unicode true
!include MUI2.nsh
Name "Star_Manager directory verification"
OutFile "${path.join(root, "directory-ui-test.exe")}"
InstallDir "D:\\Star_Manager"
RequestExecutionLevel user
!define MUI_DIRECTORYPAGE_VERIFYONLEAVE
!define MUI_PAGE_CUSTOMFUNCTION_SHOW StarManagerDirectoryShow
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE StarManagerDirectoryLeave
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_PAGE_CUSTOMFUNCTION_PRE instFilesPre
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
!include "${path.join(project, "build-resources/install-directory.nsh")}"
Function instFilesPre
  Call StarManagerNormalizeInstallDirectory
FunctionEnd
Section
  ; Record the chosen path only. Never install to or create that directory.
  FileOpen $9 "${path.join(root, "ui-directory-result.txt")}" w
  FileWriteUTF16LE $9 "$INSTDIR"
  FileClose $9
SectionEnd
`);
    await execute(compiler, ["-V2", uiScript], { windowsHide: true, timeout: 30000 });
  }
  for (const [scenario, runtimeName, arguments_] of [["upgrade", "runtime", ["--updated"]], ["uninstall", "Runtime", []]]) {
    const installation = path.join(root, scenario);
    await execute(generator, ["/S", `/D=${installation}`], { windowsHide: true, timeout: 30000 });
    const runtime = path.join(installation, runtimeName);
    const files = new Map([
      ["star_manager.sqlite", crypto.randomBytes(8192)],
      ["thumbnails/中文 缩略图.png", crypto.randomBytes(2048)],
      ["trash/mods/保留/record.json", Buffer.from('{"name":"不能删除"}')]
    ]);
    for (const [name, bytes] of files) {
      const target = path.join(runtime, name);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, bytes);
    }
    fs.mkdirSync(path.join(runtime, "empty"));
    fs.mkdirSync(path.join(installation, "resources/backend"), { recursive: true });
    fs.writeFileSync(path.join(installation, "resources/backend/old.exe"), "program");
    fs.writeFileSync(path.join(installation, "Star_Manager.exe"), "program");
    await execute(path.join(installation, "Uninstall Star_Manager.exe"), ["/S", ...arguments_, `_?=${installation}`], { windowsHide: true, timeout: 30000 });
    for (const [name, bytes] of files) assert.deepEqual(fs.readFileSync(path.join(runtime, name)), bytes, `${scenario}: changed ${name}`);
    assert.ok(fs.statSync(path.join(runtime, "empty")).isDirectory());
    assert.ok(!fs.existsSync(path.join(installation, "resources")), `${scenario}: application directory remains`);
    assert.ok(!fs.existsSync(path.join(installation, "Star_Manager.exe")), `${scenario}: application executable remains`);
    checks.push(`${scenario}: runtime bytes/Unicode paths/empty directories preserved, application files removed`);
  }
  console.log(JSON.stringify({ ok: true, root, checks }, null, 2));
}
main().catch(error => { console.error(error.stack, error.stdout || "", error.stderr || ""); process.exitCode = 1; });
