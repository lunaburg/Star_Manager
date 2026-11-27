export const START_PLUGIN_DEFINITIONS = Object.freeze([
  {
    key: "splashScreen",
    label: "Enable SplashScreen",
    relativePath: "BepInEx/patchers/BepInEx.SplashScreen/BepInEx.SplashScreen.Patcher.BepInEx5.dll"
  },
  {
    key: "graphicsMod",
    label: "激活 GraphicsMod",
    relativePath: "BepInEx/Plugins/Graphics/HS2Graphics.dll"
  },
  {
    key: "dhh",
    label: "激活 DHH",
    relativePath: "BepInEx/Plugins/DHH_AI4.dll"
  },
  {
    key: "autosave",
    label: "启动自动保存",
    relativePath: "BepInEx/Plugins/HS2_Plugins/HS2_Autosave.dll"
  },
  {
    key: "betterAA",
    label: "启动更好的抗锯齿",
    relativePath: "BepInEx/Plugins/HS2_BetterAA.dll"
  },
  {
    key: "povX",
    label: "Activate PoVX",
    relativePath: "BepInEx/Plugins/HS2_PovX.dll"
  }
]);

function pluginFileKey(value) {
  const parts = String(value || "").replaceAll("\\", "/").toLowerCase().split("/");
  if (parts.length < 3 || parts[0] !== "bepinex" || parts.some(part => !part || part === "." || part === "..")) return "";
  const name = parts.at(-1)
    .replace(/\.dll\.dl_$/, ".dll")
    .replace(/\.disabled$/, "")
    .replace(/\.dl_$/, ".dll");
  return `${parts[1]}/${name}`;
}

export function resolveStartPlugins(files) {
  // Index the single lightweight inventory once, independent of nesting depth.
  const byFile = new Map();
  for (const item of files) {
    const key = pluginFileKey(item.relative_path);
    if (!key) continue;
    const matches = byFile.get(key) || [];
    matches.push(item);
    byFile.set(key, matches);
  }
  return START_PLUGIN_DEFINITIONS.map(definition => {
    const matches = byFile.get(pluginFileKey(definition.relativePath)) || [];
    const item = matches.length === 1 ? matches[0] : null;
    return {
      ...definition,
      kind: "plugin",
      installed: matches.length > 0,
      enabled: Boolean(item?.enabled),
      actualPath: item?.relative_path || definition.relativePath,
      itemError: matches.length > 1
        ? `发现多个同名插件，请在插件管理中处理：\n${matches.map(match => match.relative_path).join("\n")}`
        : "",
      busy: false
    };
  });
}
