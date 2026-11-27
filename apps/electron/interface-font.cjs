const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_UI_FONT = "Microsoft YaHei UI";
const MAX_FONT_BYTES = 50 * 1024 * 1024;
const FONT_TYPES = {
  ".ttf": { mime: "font/ttf", signature: "00010000" },
  ".otf": { mime: "font/otf", signature: "4f54544f" },
  ".woff": { mime: "font/woff", signature: "774f4646" },
  ".woff2": { mime: "font/woff2", signature: "774f4632" }
};

function normalizeFontSettings(settings = {}) {
  const family = typeof settings.uiFontFamily === "string" ? settings.uiFontFamily.trim().slice(0, 200) : "";
  const file = typeof settings.uiFontFile === "string" ? settings.uiFontFile : "";
  return {
    uiFontFamily: family || DEFAULT_UI_FONT,
    uiFontFile: /^[a-f0-9]{64}\.(ttf|otf|woff2?)$/.test(file) ? file : "",
    uiFontLabel: typeof settings.uiFontLabel === "string" ? settings.uiFontLabel.trim().slice(0, 240) : ""
  };
}

function validateFontBytes(bytes, extension) {
  const type = FONT_TYPES[extension];
  if (!type) throw new Error("仅支持 TTF、OTF、WOFF 和 WOFF2 字体");
  if (!bytes.length || bytes.length > MAX_FONT_BYTES) throw new Error("字体文件须小于或等于 50 MB，且不能为空");
  const signature = bytes.subarray(0, 4).toString("hex");
  if (signature !== type.signature && !(extension === ".ttf" && signature === "74727565")) {
    throw new Error("字体文件格式与扩展名不符");
  }
  return type;
}

async function importFontFile(source, directory) {
  const extension = path.extname(source).toLowerCase();
  const stat = await fs.promises.stat(source);
  if (!stat.isFile() || stat.size > MAX_FONT_BYTES) throw new Error("请选择不超过 50 MB 的字体文件");
  const bytes = await fs.promises.readFile(source);
  validateFontBytes(bytes, extension);
  const digest = crypto.createHash("sha256").update(bytes).digest("hex");
  const file = `${digest}${extension}`;
  await fs.promises.mkdir(directory, { recursive: true });
  // Identical imports share one copy; reimport also repairs an altered copy.
  try {
    await fs.promises.writeFile(path.join(directory, file), bytes, { flag: "wx" });
  } catch (error) {
    if (error.code !== "EEXIST") throw error;
    const target = path.join(directory, file);
    const existing = await fs.promises.readFile(target);
    if (!existing.equals(bytes)) await fs.promises.writeFile(target, bytes);
  }
  return { uiFontFamily: "StarManagerImportedFont", uiFontFile: file, uiFontLabel: path.basename(source) };
}

async function readFontFile(file, directory) {
  if (!file || normalizeFontSettings({ uiFontFile: file }).uiFontFile !== file) throw new Error("无效的导入字体");
  const target = path.join(directory, file);
  const stat = await fs.promises.stat(target);
  if (!stat.isFile() || stat.size > MAX_FONT_BYTES) throw new Error("字体文件大小无效");
  const bytes = await fs.promises.readFile(target);
  const type = validateFontBytes(bytes, path.extname(file));
  return `data:${type.mime};base64,${bytes.toString("base64")}`;
}

async function listSystemFonts(execFileText) {
  const output = await execFileText("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command",
    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); Add-Type -AssemblyName System.Drawing; $fonts = [System.Drawing.Text.InstalledFontCollection]::new(); try { ConvertTo-Json -Compress -InputObject @($fonts.Families | ForEach-Object { $_.Name } | Sort-Object -Unique) } finally { $fonts.Dispose() }"
  ], { timeout: 15000, maxBuffer: 4 * 1024 * 1024 });
  const parsed = JSON.parse(output.trim().replace(/^\uFEFF/, ""));
  if (!Array.isArray(parsed)) throw new Error("无法读取系统字体列表");
  return [...new Set(parsed.filter(name => typeof name === "string" && name.trim()))]
    .sort((a, b) => a.localeCompare(b, "zh-CN"));
}

module.exports = { DEFAULT_UI_FONT, normalizeFontSettings, importFontFile, readFontFile, listSystemFonts };
