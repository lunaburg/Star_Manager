const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { promisify } = require("node:util");
const { execFile } = require("node:child_process");
const { normalizeFontSettings, importFontFile, readFontFile, listSystemFonts } = require("./interface-font.cjs");

test("old settings keep the default and unsafe imported identifiers are discarded", () => {
  assert.equal(normalizeFontSettings().uiFontFamily, "Microsoft YaHei UI");
  assert.equal(normalizeFontSettings({ uiFontFile: "../outside.ttf" }).uiFontFile, "");
  const saved = { uiFontFamily: "思源黑体", uiFontFile: `${"a".repeat(64)}.otf`, uiFontLabel: "自定义.otf" };
  assert.deepEqual(normalizeFontSettings(JSON.parse(JSON.stringify(saved))), saved);
});

test("imports preserve a private copy after source removal and reject bad files", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "star-manager-font-test-"));
  try {
    const source = path.join(root, "示例.ttf");
    const directory = path.join(root, "fonts");
    const bytes = Buffer.from([0, 1, 0, 0, 0, 0, 0, 0]);
    fs.writeFileSync(source, bytes);
    const font = await importFontFile(source, directory);
    assert.deepEqual(await importFontFile(source, directory), font);
    fs.writeFileSync(path.join(directory, font.uiFontFile), "damaged copy");
    await importFontFile(source, directory);
    assert.deepEqual(fs.readFileSync(path.join(directory, font.uiFontFile)), bytes);
    fs.unlinkSync(source);
    assert.equal(font.uiFontLabel, "示例.ttf");
    assert.equal(await readFontFile(font.uiFontFile, directory), `data:font/ttf;base64,${bytes.toString("base64")}`);
    await assert.rejects(readFontFile("../outside.ttf", directory), /无效/);
    fs.writeFileSync(source, "not a font");
    await assert.rejects(importFontFile(source, directory), /格式/);
    fs.writeFileSync(source, "");
    await assert.rejects(importFontFile(source, directory), /不能为空/);
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});

test("Windows system font enumeration returns installed Unicode family names", { skip: process.platform !== "win32" }, async () => {
  const fonts = await listSystemFonts(async (command, args, options) => {
    const { stdout } = await promisify(execFile)(command, args, { ...options, encoding: "utf8", windowsHide: true });
    return stdout;
  });
  assert.ok(fonts.length > 5);
  assert.ok(fonts.some(name => /YaHei|雅黑/.test(name)));
  assert.equal(new Set(fonts).size, fonts.length);
});
