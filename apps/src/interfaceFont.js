export const DEFAULT_UI_FONT = "Microsoft YaHei UI";
const FALLBACK_FONTS = '"Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif';

function quotedFamily(family) {
  return JSON.stringify(String(family).replace(/[\r\n\f]/g, " "));
}

export function createInterfaceFontController({ root, fonts, FontFaceClass, readFont }) {
  let activeFace = null;
  let generation = 0;
  return async function applyFont(settings) {
    const current = ++generation;
    let face = null;
    let family = settings.uiFontFamily || DEFAULT_UI_FONT;
    if (settings.uiFontFile) {
      const result = await readFont(settings.uiFontFile);
      if (!result?.ok) throw new Error(result?.error || "字体文件无法读取");
      family = `StarManagerFont_${settings.uiFontFile.split(".")[0]}`;
      face = new FontFaceClass(family, `url("${result.dataUrl}")`);
      await face.load();
    }
    if (current !== generation) return;
    if (face) fonts.add(face);
    root.style.setProperty("--font", `${quotedFamily(family)}, ${FALLBACK_FONTS}`);
    if (activeFace) fonts.delete(activeFace);
    activeFace = face;
  };
}

let applyFont;
export function applyInterfaceFont(settings) {
  applyFont ||= createInterfaceFontController({
    root: document.documentElement, fonts: document.fonts, FontFaceClass: FontFace,
    readFont: file => window.desktopApi?.readInterfaceFont?.(file)
  });
  return applyFont(settings);
}
