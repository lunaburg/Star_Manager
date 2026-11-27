const fs = require("node:fs");
const path = require("node:path");

function prepareRuntimePreservingInstaller(projectDir) {
  const libraryRoot = path.dirname(require.resolve("app-builder-lib/package.json"));
  const source = fs.readFileSync(path.join(libraryRoot, "templates/nsis/include/installUtil.nsh"), "utf8");
  // Use this build's safe uninstaller when upgrading, including when the old
  // version still has the upstream recursive-delete implementation.
  const replacements = [
    ['!insertmacro copyFile "$uninstallerFileName" "$uninstallerFileNameTemp"',
      'File /oname=$PLUGINSDIR\\old-uninstaller.exe "${UNINSTALLER_OUT_FILE}"'],
    ['ExecWait \'"$uninstallerFileName" /S /KEEP_APP_DATA $0 _?=$installationDir\' $R0',
      'ExecWait \'"$uninstallerFileNameTemp" /S /KEEP_APP_DATA $0 _?=$installationDir\' $R0']
  ];
  let patched = source;
  for (const [before, after] of replacements) {
    if (patched.split(before).length !== 2) throw new Error("NSIS upgrade template changed; refusing to build without runtime preservation");
    patched = patched.replace(before, after);
  }
  const directory = path.join(projectDir, "build", "nsis-runtime-preserve");
  fs.mkdirSync(directory, { recursive: true });
  // NSIS 3.0 has no prepend include-directory option. Keep its normal working
  // directory layout so common/multiUser includes cannot resolve to NSIS's
  // unrelated stock MultiUser.nsh when compiling the generated helper.
  fs.cpSync(path.join(libraryRoot, "templates", "nsis"), directory, { recursive: true });
  const assistedPath = path.join(directory, "assistedInstaller.nsh");
  let assisted = fs.readFileSync(assistedPath, "utf8");
  const directoryPage = "!insertmacro MUI_PAGE_DIRECTORY";
  const installModePage = "!insertmacro PAGE_INSTALL_MODE";
  const normalizeFunction = /Function instFilesPre\r?\n[\s\S]*?FunctionEnd/;
  if (assisted.split(directoryPage).length !== 2 || !assisted.includes(installModePage) || !normalizeFunction.test(assisted)) {
    throw new Error("NSIS directory template changed; refusing to build without the application subfolder rule");
  }
  assisted = assisted.replace(installModePage, [
    '!include "${PROJECT_DIR}\\build-resources\\update-install.nsh"',
    "!define STAR_MANAGER_UPDATE_INSTALL_HELPER",
    installModePage
  ].join("\n"));
  assisted = assisted.replace(directoryPage, [
    // The stock page rejects drive roots before instFilesPre can append the
    // application folder. Validate after our leave callback normalizes it.
    "!define MUI_DIRECTORYPAGE_VERIFYONLEAVE",
    "!define MUI_PAGE_CUSTOMFUNCTION_SHOW StarManagerDirectoryShow",
    "!define MUI_PAGE_CUSTOMFUNCTION_LEAVE StarManagerDirectoryLeave",
    directoryPage,
    '!include "${PROJECT_DIR}\\build-resources\\install-directory.nsh"',
    "!define STAR_MANAGER_INSTALL_SUBFOLDER_HELPER"
  ].join("\n"));
  assisted = assisted.replace("!include StrContains.nsh", "; Final directory component is checked by install-directory.nsh.");
  assisted = assisted.replace(normalizeFunction, [
    "Function instFilesPre",
    "  ${IfNot} ${isUpdated}",
    "    Call StarManagerNormalizeInstallDirectory",
    "  ${EndIf}",
    "FunctionEnd"
  ].join("\n"));
  fs.writeFileSync(assistedPath, assisted);
  const installSectionPath = path.join(directory, "installSection.nsh");
  let installSection = fs.readFileSync(installSectionPath, "utf8");
  const startInstall = 'StrCpy $appExe "$INSTDIR\\${APP_EXECUTABLE_FILENAME}"';
  const removePerUser = '${if} $installMode == "all"';
  if (installSection.split(startInstall).length !== 2 || installSection.split(removePerUser).length !== 2) {
    throw new Error("NSIS install section changed; refusing to build without the in-place update rule");
  }
  installSection = installSection.replace(startInstall, [
    "${If} ${isUpdated}",
    "  StrCpy $INSTDIR $starManagerUpdateDirectory",
    "${EndIf}",
    startInstall
  ].join("\n"));
  installSection = installSection.replace(removePerUser, [removePerUser, "${AndIfNot} ${isUpdated}"].join("\n"));
  fs.writeFileSync(installSectionPath, installSection);
  fs.writeFileSync(path.join(directory, "compiler-paths.nsh"), [
    `!addincludedir "${directory}"`,
    `!addincludedir "${path.join(directory, "include")}"`, ""
  ].join("\n"));
  const target = path.join(directory, "installUtil.nsh");
  fs.writeFileSync(target, "!define STAR_MANAGER_RUNTIME_SAFE_UPGRADE_HELPER\n" + patched);
  return target;
}

module.exports = { prepareRuntimePreservingInstaller };
