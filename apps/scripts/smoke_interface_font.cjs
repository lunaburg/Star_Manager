// npm run build, then electron scripts/smoke_interface_font.cjs
// Uses production preload and font services with an isolated test profile.
const { app, BrowserWindow, ipcMain } = require("electron");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { normalizeFontSettings, importFontFile, readFontFile, listSystemFonts } = require("../electron/interface-font.cjs");

const root = path.resolve(__dirname, "..");
fs.mkdirSync(path.join(root, ".test-tmp"), { recursive: true });
const profile = fs.mkdtempSync(path.join(root, ".test-tmp/interface-font-"));
const fontDirectory = path.join(profile, "fonts");
const settingsFile = path.join(profile, "settings.json");
app.setPath("userData", profile);
app.disableHardwareAcceleration();
app.commandLine.appendSwitch("in-process-gpu");
const errors = [];
const checks = [];
let failureOnSave = false;
let canceledImport = false;
let invalidImport = false;
let saved = { startupView: "settings", gameDir: "", ...normalizeFontSettings() };
const systemFonts = listSystemFonts(async (command, args, options) => {
  const { stdout } = await promisify(execFile)(command, args, { ...options, encoding: "utf8", windowsHide: true });
  return stdout;
});

ipcMain.on("settings:getStartupWallpaper", event => { event.returnValue = saved; });
ipcMain.on("renderer:ready", () => {});
ipcMain.handle("settings:load", () => ({ ok: true, settings: saved }));
ipcMain.handle("settings:save", (_event, value) => {
  if (failureOnSave) return { ok: false, error: "test save failure" };
  saved = { ...value, ...normalizeFontSettings(value) };
  fs.writeFileSync(settingsFile, JSON.stringify(saved), "utf8");
  return { ok: true, settings: saved };
});
ipcMain.handle("fonts:listSystem", async () => ({ ok: true, fonts: await systemFonts }));
ipcMain.handle("fonts:read", async (_event, file) => {
  try { return { ok: true, dataUrl: await readFontFile(file, fontDirectory) }; }
  catch (error) { return { ok: false, error: error.message }; }
});
ipcMain.handle("fonts:import", async () => {
  if (canceledImport) return { ok: true, canceled: true };
  const source = path.join(profile, invalidImport ? "broken.ttf" : "外部字体.ttf");
  if (invalidImport) fs.writeFileSync(source, Buffer.from([0, 1, 0, 0, 0, 0, 0, 0]));
  else fs.copyFileSync(path.join(process.env.WINDIR || "C:/Windows", "Fonts/arial.ttf"), source);
  try {
    const font = await importFontFile(source, fontDirectory);
    fs.unlinkSync(source);
    return { ok: true, font };
  } catch (error) { return { ok: false, error: error.message }; }
});
ipcMain.handle("backend:request", (_event, route) => {
  if (route === "/health") return { ok: true };
  return { ok: true, data: { authors: [], kinds: [], rows: [], exists: true, total: 0 },
    items: [], pending: [], achievements: [], preferences: {} };
});

const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, width: 1440, height: 1000, webPreferences: {
    preload: path.join(root, "electron/preload.cjs"), sandbox: true, contextIsolation: true, backgroundThrottling: false
  } });
  win.webContents.on("render-process-gone", (_event, details) => errors.push(JSON.stringify(details)));
  const run = source => win.webContents.executeJavaScript(source);
  const waitFor = async (source, label) => {
    for (let i = 0; i < 150; i++) { if (await run(source)) return; await pause(50); }
    throw new Error(`Timed out: ${label}`);
  };
  const click = label => run(`(() => {
    const button = [...document.querySelectorAll('.interface-font-actions button')].find(node => node.textContent.trim() === ${JSON.stringify(label)});
    if (!button) throw new Error('Missing font action');
    button.click();
  })()`);
  const choose = family => run(`(() => {
    const select = document.querySelector('select[aria-label="界面字体"]');
    select.value = ${JSON.stringify(family)}; select.dispatchEvent(new Event('change', { bubbles: true }));
  })()`);
  const fontCss = () => run("document.documentElement.style.getPropertyValue('--font')");
  try {
    await win.loadFile(path.join(root, "dist/index.html"));
    await waitFor(`document.querySelectorAll('select[aria-label="界面字体"] option').length > 5`, "system fonts");
    assert.match(await fontCss(), /^"Microsoft YaHei UI"/);
    checks.push("default and real Windows font list");
    const fonts = await systemFonts;
    const family = fonts.find(name => /SimSun|宋体/.test(name)) || fonts.find(name => name !== "Microsoft YaHei UI");
    await choose(family);
    await waitFor("document.querySelector('.interface-font-setting [role=status]')?.textContent === '字体已保存'", "system save");
    assert.equal(JSON.parse(fs.readFileSync(settingsFile, "utf8")).uiFontFamily, family);
    assert.ok((await fontCss()).startsWith(JSON.stringify(family)));
    checks.push("system font changes immediately and persists");
    await run("location.reload()");
    await waitFor("document.querySelector('.interface-font-controls select') !== null", "reload system");
    assert.ok((await fontCss()).startsWith(JSON.stringify(family)));
    checks.push("system font restored after reload");
    await click("导入字体");
    await waitFor("document.fonts.check('16px ' + getComputedStyle(document.querySelector('.interface-font-controls select')).fontFamily.split(',')[0]) && document.documentElement.style.getPropertyValue('--font').includes('StarManagerFont_')", "import decoded");
    await waitFor("!document.querySelector('.interface-font-actions .primary').disabled", "import save finished");
    assert.ok(saved.uiFontFile);
    const imported = saved.uiFontFile;
    assert.equal(fs.existsSync(path.join(profile, "外部字体.ttf")), false);
    checks.push("real TTF decodes, applies and survives source removal");
    await run("location.reload()");
    await waitFor("document.querySelector('.interface-font-controls select') !== null && document.documentElement.style.getPropertyValue('--font').includes('StarManagerFont_')", "import reload");
    checks.push("import restored through production preload after reload");
    for (const [width, height] of [[1440, 1000], [1200, 800]]) {
      win.setSize(width, height); await pause(100);
      await run("document.getElementById('settings-personalization').scrollIntoView({block:'start'})");
      const measurements = await run(`(() => {
        const block=document.querySelector('.interface-font-setting'), bounds=block.getBoundingClientRect();
        return { width:${width}, height:${height}, font: getComputedStyle(block.querySelector('select')).fontFamily,
          overflow:block.scrollWidth > block.clientWidth + 1,
          controls:[...block.querySelectorAll('input,select,button')].every(node=>{const r=node.getBoundingClientRect();return r.width>0 && r.left>=bounds.left-1 && r.right<=bounds.right+1;}) };
      })()`);
      assert.equal(measurements.overflow, false);
      assert.equal(measurements.controls, true);
      checks.push(measurements);
      fs.mkdirSync(path.join(root, "artifacts"), { recursive: true });
      fs.writeFileSync(path.join(root, `artifacts/interface-font-${width}.png`), (await win.capturePage()).toPNG());
    }
    invalidImport = true;
    await click("导入字体");
    await waitFor("document.querySelector('.interface-font-setting [role=alert]') !== null", "invalid font error");
    assert.equal(saved.uiFontFile, imported);
    assert.match(await fontCss(), /StarManagerFont_/);
    invalidImport = false; canceledImport = true;
    await click("导入字体"); await pause(100);
    assert.equal(saved.uiFontFile, imported);
    checks.push("decode failure and picker cancellation preserve previous font");
    canceledImport = false; failureOnSave = true;
    await click("恢复默认");
    await waitFor("document.querySelector('.interface-font-setting [role=alert]')?.textContent.includes('test save failure')", "save rollback");
    assert.equal(saved.uiFontFile, imported);
    assert.match(await fontCss(), /StarManagerFont_/);
    checks.push("failed settings save rolls back rendered font");
    failureOnSave = false;
    fs.unlinkSync(path.join(fontDirectory, imported));
    await run("location.reload()");
    await waitFor("document.querySelector('.interface-font-setting [role=alert]')?.textContent.includes('字体无法加载')", "missing font recovery");
    assert.match(await fontCss(), /^"Microsoft YaHei UI"/);
    checks.push("missing imported copy falls back with a visible recovery message");
    await click("恢复默认");
    await waitFor("document.querySelector('.interface-font-setting [role=status]')?.textContent === '字体已保存'", "restore default");
    assert.equal(saved.uiFontFile, "");
    assert.equal(saved.uiFontFamily, "Microsoft YaHei UI");
    checks.push("restore default persists and clears import selection");
  } catch (error) { errors.push(error.stack); }
  fs.mkdirSync(path.join(root, "artifacts"), { recursive: true });
  fs.writeFileSync(path.join(root, "artifacts/interface-font-smoke.json"), JSON.stringify({ checks, errors }, null, 2));
  process.stdout.write(JSON.stringify({ checks, errors }, null, 2) + "\n");
  win.destroy();
  app.exit(errors.length ? 1 : 0);
}).catch(error => { process.stderr.write(error.stack); app.exit(1); });
