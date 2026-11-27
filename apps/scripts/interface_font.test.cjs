const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const { parse, compileScript } = require("@vue/compiler-sfc");
const { transformSync } = require("esbuild");
const { createSSRApp } = require("vue");
const { renderToString } = require("vue/server-renderer");

async function harness() {
  const { createInterfaceFontController } = await import("../src/interfaceFont.js");
  const faces = new Set();
  let css = "";
  const apply = createInterfaceFontController({
    root: { style: { setProperty: (_key, value) => { css = value; } } },
    fonts: faces,
    FontFaceClass: class {
      constructor(family, source) { this.family = family; this.source = source; }
      async load() { if (this.source.includes("invalid")) throw new Error("decode failed"); return this; }
    },
    readFont: async file => ({ ok: true, dataUrl: file === "bad.ttf" ? "invalid" : "data:font/ttf;base64,valid" })
  });
  return { apply, faces, css: () => css };
}

test("font changes quote system names and release the previous imported face", async () => {
  const h = await harness();
  await h.apply({ uiFontFile: "good.ttf" });
  assert.equal(h.faces.size, 1);
  await h.apply({ uiFontFamily: '中文 \"字体\"' });
  assert.equal(h.faces.size, 0);
  assert.ok(h.css().startsWith(JSON.stringify('中文 \"字体\"')));
});

test("failed font decoding leaves the current face and CSS unchanged", async () => {
  const h = await harness();
  await h.apply({ uiFontFile: "good.ttf" });
  const previous = h.css();
  await assert.rejects(h.apply({ uiFontFile: "bad.ttf" }), /decode failed/);
  assert.equal(h.css(), previous);
  assert.equal(h.faces.size, 1);
});

test("a late import cannot override a newer system-font choice", async () => {
  const h = await harness();
  const pending = h.apply({ uiFontFile: "good.ttf" });
  await h.apply({ uiFontFamily: "SimSun" });
  await pending;
  assert.match(h.css(), /^"SimSun"/);
  assert.equal(h.faces.size, 0);
});

test("the actual Settings template offers only the default font and current import", async () => {
  const filename = path.join(__dirname, "../src/components/views/SettingsView.vue");
  const { descriptor } = parse(fs.readFileSync(filename, "utf8"));
  const compiled = compileScript(descriptor, { id: "font-settings", inlineTemplate: true });
  const mod = { exports: {} };
  const scopedRequire = name => {
    if (name.endsWith(".png")) return "/fixture.png";
    if (name === "../../appUpdate") {
      const updates = { exports: {} };
      const source = fs.readFileSync(path.join(__dirname, "../src/appUpdate.js"), "utf8");
      new Function("require", "module", "exports", transformSync(source, { format: "cjs" }).code)(require, updates, updates.exports);
      return updates.exports;
    }
    return require(name);
  };
  new Function("require", "module", "exports", transformSync(compiled.content, { format: "cjs" }).code)(scopedRequire, mod, mod.exports);
  const ctx = {
    managerSettings: { startupView: "start", uiFontFamily: "思源黑体", uiFontFile: "", auxiliaryModDirs: [] },
    interfaceFontDraft: { uiFontFamily: "Microsoft YaHei UI", uiFontFile: "", uiFontLabel: "" },
    interfaceFontDirty: true, interfaceFontBusy: false, systemFontsLoading: false,
    systemFonts: ["Microsoft YaHei UI", "思源黑体"], interfaceFontNotice: { type: "success", message: "字体已应用并保存" },
    achievementPreferences: {}, achievementUnlockedCount: 0, achievements: [], databaseWorkerOptions: [1], paths: { outputDir: "" },
    auxiliaryModDirectory: { busy: false, error: "", message: "" },
    startCoverSource: "/cover.png", wallpaperSource: "/wallpaper.png"
  };
  const settingsApp = createSSRApp(mod.exports.default, { ctx });
  settingsApp.config.globalProperties.$t = value => value;
  let html = await renderToString(settingsApp);
  assert.match(html, /aria-label="界面字体"/);
  assert.match(html, /<select value="Microsoft YaHei UI" aria-label="界面字体"/);
  let fontSelect = html.match(/<select[^>]*aria-label="界面字体"[^>]*>([\s\S]*?)<\/select>/)[1];
  assert.equal((fontSelect.match(/<option/g) || []).length, 1);
  assert.match(fontSelect, /<option value="Microsoft YaHei UI">Microsoft YaHei UI<\/option>/);
  assert.doesNotMatch(fontSelect, /思源黑体/);
  assert.doesNotMatch(descriptor.scriptSetup.content, /loadSystemFonts/);
  assert.match(html, /应用字体/);
  assert.doesNotMatch(html, /刷新字体/);
  assert.match(html, /导入字体/);
  ctx.interfaceFontDraft.uiFontFile = `${"a".repeat(64)}.ttf`;
  ctx.interfaceFontDraft.uiFontLabel = "自选字体.ttf";
  ctx.interfaceFontDirty = true;
  const importedFontApp = createSSRApp(mod.exports.default, { ctx });
  importedFontApp.config.globalProperties.$t = value => value;
  html = await renderToString(importedFontApp);
  assert.match(html, /<select value="__imported__" aria-label="界面字体"/);
  assert.match(html, /自选字体.ttf（待应用）/);
  fontSelect = html.match(/<select[^>]*aria-label="界面字体"[^>]*>([\s\S]*?)<\/select>/)[1];
  assert.equal((fontSelect.match(/<option/g) || []).length, 2);
  assert.doesNotMatch(fontSelect, /思源黑体/);
});

function settingsHarness() {
  const source = fs.readFileSync(path.join(__dirname, "../src/App.vue"), "utf8");
  const start = source.indexOf("function selectInterfaceSystemFont(");
  const end = source.indexOf("async function updateDatabaseWorkerCount(", start);
  const state = {
    managerSettings: { uiFontFamily: "Old font", uiFontFile: "", uiFontLabel: "" },
    interfaceFontDraft: { uiFontFamily: "Old font", uiFontFile: "", uiFontLabel: "" },
    interfaceFontBusy: { value: false }, interfaceFontNotice: { type: "", message: "" },
    DEFAULT_UI_FONT: "Microsoft YaHei UI"
  };
  const interfaceFontDirty = { get value() {
    return Object.keys(state.interfaceFontDraft).some(key => state.interfaceFontDraft[key] !== state.managerSettings[key]);
  } };
  let applied = "Old font";
  let saveFails = false;
  let saveCount = 0;
  let importResult = { ok: true, canceled: true };
  const bindings = { ...state, interfaceFontDirty,
    applyInterfaceFont: async next => {
      if (next.uiFontFile === "broken.ttf") throw new Error("decode failed");
      applied = next.uiFontFamily;
    },
    saveAppSettings: async () => { saveCount += 1; return { ok: !saveFails, error: "save failed" }; },
    window: { desktopApi: { importInterfaceFont: async () => importResult } }
  };
  const actions = new Function(...Object.keys(bindings), source.slice(start, end) + ";return {selectInterfaceSystemFont,applySelectedInterfaceFont,importInterfaceFont};")(...Object.values(bindings));
  return { ...state, interfaceFontDirty, ...actions, applied: () => applied, saves: () => saveCount, failSave: () => { saveFails = true; }, importResult: value => { importResult = value; } };
}

test("actual App font actions save selections and roll back failed saves", async () => {
  const h = settingsHarness();
  await h.selectInterfaceSystemFont("New font");
  assert.equal(h.interfaceFontDraft.uiFontFamily, "Old font");
  await h.selectInterfaceSystemFont("Microsoft YaHei UI");
  assert.equal(h.interfaceFontDraft.uiFontFamily, "Microsoft YaHei UI");
  assert.equal(h.managerSettings.uiFontFamily, "Old font");
  assert.equal(h.applied(), "Old font");
  assert.equal(h.saves(), 0);
  await h.applySelectedInterfaceFont();
  assert.equal(h.managerSettings.uiFontFamily, "Microsoft YaHei UI");
  assert.equal(h.applied(), "Microsoft YaHei UI");
  assert.equal(h.saves(), 1);
  h.failSave();
  h.importResult({ ok: true, font: { uiFontFamily: "Unsaved font", uiFontFile: "good.ttf", uiFontLabel: "good.ttf" } });
  await h.importInterfaceFont();
  assert.equal(h.interfaceFontDraft.uiFontFamily, "Unsaved font");
  assert.equal(h.managerSettings.uiFontFamily, "Microsoft YaHei UI");
  assert.equal(h.applied(), "Microsoft YaHei UI");
  await h.applySelectedInterfaceFont();
  assert.equal(h.interfaceFontDraft.uiFontFamily, "Unsaved font");
  assert.equal(h.managerSettings.uiFontFamily, "Microsoft YaHei UI");
  assert.equal(h.applied(), "Microsoft YaHei UI");
  assert.equal(h.interfaceFontBusy.value, false);
  assert.match(h.interfaceFontNotice.message, /save failed/);
});

test("actual App import actions preserve settings on cancellation and invalid decoding", async () => {
  const h = settingsHarness();
  await h.importInterfaceFont();
  assert.equal(h.applied(), "Old font");
  h.importResult({ ok: true, font: { uiFontFamily: "Import", uiFontFile: "broken.ttf", uiFontLabel: "bad.ttf" } });
  await h.importInterfaceFont();
  assert.equal(h.managerSettings.uiFontFamily, "Old font");
  assert.equal(h.applied(), "Old font");
  assert.equal(h.interfaceFontDraft.uiFontFile, "broken.ttf");
  assert.equal(h.saves(), 0);
  await h.applySelectedInterfaceFont();
  assert.equal(h.managerSettings.uiFontFamily, "Old font");
  assert.equal(h.applied(), "Old font");
  assert.equal(h.interfaceFontBusy.value, false);
  assert.match(h.interfaceFontNotice.message, /decode failed/);
});
