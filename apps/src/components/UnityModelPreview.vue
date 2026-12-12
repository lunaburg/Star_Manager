<script setup>
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from "vue";
import LoadingAnimation from "./LoadingAnimation.vue";

const props = defineProps({ itemId: { type: [Number, String], required: true }, autoLoad: Boolean });
const emit = defineEmits(["ready-change", "lighting-change"]);
const viewport = ref(null);
const state = ref("idle");
const message = ref("");
const image = ref("");
const expanded = ref(false);
// 切物品时详情抽屉可能短暂把预览组件卸载再挂回来。
// <script setup> 的顶层变量是组件实例私有的，交接快照必须挂在 window 上。
const PANEL_CARRY_SLOT = "__starManagerPanelCarry";
const PANEL_CARRY_TTL = 10000;
function readPanelCarry() {
  const carry = window[PANEL_CARRY_SLOT];
  if (!carry || carry.path !== window.location.pathname + window.location.search || performance.now() - carry.at > PANEL_CARRY_TTL) return null;
  return carry;
}
function savePanelCarry() {
  const anyOpen = lightingPanelOpen.value || posePanelOpen.value || backgroundPanelOpen.value;
  if (!anyOpen) {
    window[PANEL_CARRY_SLOT] = null;
    return;
  }
  window[PANEL_CARRY_SLOT] = {
    path: window.location.pathname + window.location.search,
    at: performance.now(),
    lightingPanelOpen: lightingPanelOpen.value,
    posePanelOpen: posePanelOpen.value,
    backgroundPanelOpen: backgroundPanelOpen.value,
    lightingPanelLeft: lightingPanelLeft.value,
    lightingPanelTop: lightingPanelTop.value,
    posePanelLeft: posePanelLeft.value,
    posePanelTop: posePanelTop.value,
    backgroundPanelLeft: backgroundPanelLeft.value,
    backgroundPanelTop: backgroundPanelTop.value,
    autoStackEnabled,
    selectedPoseId: selectedPoseId.value,
    lightingStyle: lightingStyle.value,
    lightingDraft: lightingDraft.value.map((field) => ({ key: field.key, value: field.value })),
    background: background.value,
    backgroundMode: backgroundMode.value,
    customBackground: customBackground.value,
    colorMode: colorMode.value,
    colorHue: colorHue.value,
    colorSat: colorSat.value,
    colorValue: colorValue.value
  };
}
const carriedPanelState = readPanelCarry();
let unmounting = false;
let closingPanelsForDeactivate = false;
const BACKGROUND_COLOR_KEY = "star-manager.background.color";
const BACKGROUND_MODE_KEY = "star-manager.background.mode";
const BACKGROUND_PRESET_COLORS = { white: "#dee0e4", tone: "#8d8792", black: "#090909" };
function readSavedBackgroundState() {
  try {
    const mode = window.localStorage.getItem(BACKGROUND_MODE_KEY);
    const color = window.localStorage.getItem(BACKGROUND_COLOR_KEY);
    const validColor = /^#[0-9a-f]{6}$/i.test(color || "") ? color.toLowerCase() : "";
    if (mode === "custom" && validColor) return { value: validColor, mode, custom: validColor };
    if (mode === "tone" || mode === "black" || mode === "white")
      return { value: mode, mode, custom: validColor || BACKGROUND_PRESET_COLORS.tone };
    return { value: "white", mode: "white", custom: validColor || BACKGROUND_PRESET_COLORS.tone };
  } catch {
    return { value: "white", mode: "white", custom: BACKGROUND_PRESET_COLORS.tone };
  }
}
const savedBackground = readSavedBackgroundState();
const background = ref(carriedPanelState?.background || savedBackground.value);
const backgroundMode = ref(carriedPanelState?.backgroundMode || savedBackground.mode);
const customBackground = ref(carriedPanelState?.customBackground || savedBackground.custom);
const lightingStyles = [
  { id: "default", label: "默认" },
  { id: "studio", label: "影棚" },
  { id: "soft", label: "柔光" },
  { id: "hard", label: "硬光" },
  { id: "warm", label: "暖调" },
  { id: "cool", label: "冷调" },
  { id: "flat", label: "平光" }
];
const lightFields = [
  { key: "bright", label: "亮度", min: 0.7, max: 1.2, step: 0.01, value: 1 },
  { key: "exposure", label: "曝光", min: -1, max: 1, step: 0.01, value: 0 },
  { key: "contrast", label: "对比度", min: -1, max: 1, step: 0.01, value: 0 },
  { key: "ambient", label: "环境光", min: 0, max: 1, step: 0.01, value: 0.62 },
  { key: "warm", label: "色温", min: -1, max: 1, step: 0.01, value: 0 },
  { key: "soft", label: "柔硬", min: -1, max: 1, step: 0.01, value: 0 },
  { key: "sat", label: "饱和度", min: -1, max: 3, step: 0.01, value: 0 }
];
// 饱和度上限单独放宽到 300%，其余四条保持原范围。
const lightingStyle = ref(carriedPanelState?.lightingStyle || "default");
const LIGHTING_CUSTOM_KEY = "star-manager.lighting.custom";
const LIGHTING_STYLE_KEY = "star-manager.lighting.style";
const MANNEQUIN_VISIBLE_KEY = "star-manager.mannequin.visible";
function readSavedMannequinVisible() {
  try {
    const saved = window.localStorage.getItem(MANNEQUIN_VISIBLE_KEY);
    return saved === "1" ? true : saved === "0" ? false : null;
  } catch {
    return null;
  }
}
function rememberMannequinVisible(visible) {
  try { window.localStorage.setItem(MANNEQUIN_VISIBLE_KEY, visible ? "1" : "0"); } catch { /* 存储不可用时只保留本次会话 */ }
}
function rememberLightingStyle(style) {
  try { window.localStorage.setItem(LIGHTING_STYLE_KEY, style); } catch { /* 存储不可用时只保留本次会话 */ }
}
function readCustomTune() {
  try {
    const saved = JSON.parse(window.localStorage.getItem(LIGHTING_CUSTOM_KEY) || "null");
    if (!saved || typeof saved !== "object") return null;
    const tune = {};
    for (const field of lightFields) {
      // 老版本存的五参没有曝光/对比度，缺项按中性值补，别整份作废。
      const value = saved[field.key] === undefined ? field.value : Number(saved[field.key]);
      if (!Number.isFinite(value)) return null;
      tune[field.key] = Math.min(field.max, Math.max(field.min, value));
    }
    return tune;
  } catch {
    return null;
  }
}
const customTune = ref(readCustomTune());
function rememberCustomTune(tune) {
  customTune.value = { ...tune };
  try { window.localStorage.setItem(LIGHTING_CUSTOM_KEY, JSON.stringify(customTune.value)); } catch { /* 存储不可用时只保留本次会话 */ }
}
const lightingPanelOpen = ref(carriedPanelState?.lightingPanelOpen === true);
const posePanelOpen = ref(carriedPanelState?.posePanelOpen === true);
const PANEL_Z_BASE = 2147483000;
const panelZ = ref({ lighting: PANEL_Z_BASE + 1, pose: PANEL_Z_BASE + 2, background: PANEL_Z_BASE + 3 });
const panelOrder = ref(["lighting", "pose", "background"]);
function bringToFront(name) {
  const order = panelOrder.value.filter((item) => item !== name);
  order.push(name);
  panelOrder.value = order;
  order.forEach((item, index) => { panelZ.value[item] = PANEL_Z_BASE + index + 1; });
}
const poseCatalog = ref([]);
const poseCatalogError = ref("");
const poseCatalogLoading = ref(false);
const selectedPoseId = ref(carriedPanelState?.selectedPoseId || "");
const hasPose = ref(false);
const poseButton = ref(null);
const posePanel = ref(null);
const posePanelLeft = ref(carriedPanelState?.posePanelLeft ?? 12);
const posePanelTop = ref(carriedPanelState?.posePanelTop ?? 12);
const POSE_SHORTCUT_KEY = "star-manager:pose-shortcuts:v1";
function readPoseShortcuts() {
  const fallback = [1, 2, 3, 4, 5];
  try {
    const parsed = JSON.parse(window.localStorage.getItem(POSE_SHORTCUT_KEY) || "null");
    if (!Array.isArray(parsed) || parsed.length !== 5) return fallback;
    return parsed.map((value) => Number.isFinite(Number(value)) ? Math.max(0, Math.round(Number(value))) : 0);
  } catch {
    return fallback;
  }
}
const poseShortcuts = ref(readPoseShortcuts());
const poseShortcutEdit = ref(-1);
const poseShortcutDraft = ref("");
function shortcutPoseLabel(index) {
  if (!index) return "未设置";
  if (index === 1) return "默认姿势";
  return poseCatalog.value[index - 2]?.label || `姿势 ${index}`;
}
function rememberPoseShortcuts() {
  try { window.localStorage.setItem(POSE_SHORTCUT_KEY, JSON.stringify(poseShortcuts.value)); } catch { /* 存储不可用时只保留本次会话 */ }
}
function beginPoseShortcutEdit(slot) {
  poseShortcutEdit.value = slot;
  poseShortcutDraft.value = poseShortcuts.value[slot] ? String(poseShortcuts.value[slot]) : "";
}
async function savePoseShortcutEdit() {
  if (poseShortcutEdit.value < 0) return;
  const slot = poseShortcutEdit.value;
  const total = poseTotal.value;
  const raw = String(poseShortcutDraft.value || "").trim();
  let next = 0;
  if (raw) {
    const value = Number(raw);
    if (!Number.isFinite(value)) return;
    next = Math.min(Math.max(1, Math.round(value)), Math.max(1, total));
  }
  poseShortcuts.value = poseShortcuts.value.map((item, index) => index === slot ? next : item);
  rememberPoseShortcuts();
  poseShortcutEdit.value = -1;
  poseShortcutDraft.value = "";
}
async function usePoseShortcut(slot) {
  if (poseShortcutEdit.value >= 0) return;
  if (poseCatalogLoading.value) await loadPoseCatalog();
  const index = poseShortcuts.value[slot];
  if (!index || index > poseTotal.value) {
    beginPoseShortcutEdit(slot);
    return;
  }
  await selectPose(index === 1 ? "" : poseCatalog.value[index - 2].id);
}
const selectedPoseLabel = computed(() => {
  if (!selectedPoseId.value) return "默认姿势";
  return poseCatalog.value.find((pose) => pose.id === selectedPoseId.value)?.label || "自定义姿势";
});
const poseTotal = computed(() => poseCatalog.value.length + 1);
const selectedPoseIndex = computed(() => {
  if (!selectedPoseId.value) return 0;
  const index = poseCatalog.value.findIndex((pose) => pose.id === selectedPoseId.value);
  return index < 0 ? 0 : index + 1;
});
function readCarriedLightingDraft() {
  const base = lightFields.map((field) => ({ ...field }));
  const carried = carriedPanelState?.lightingDraft;
  if (!Array.isArray(carried)) return base;
  for (const field of base) {
    const saved = carried.find((item) => item.key === field.key);
    const value = Number(saved?.value);
    if (Number.isFinite(value)) field.value = Math.min(field.max, Math.max(field.min, value));
  }
  return base;
}
const lightingDraft = ref(readCarriedLightingDraft());
const lightingButton = ref(null);
const lightingTop = ref(0);
const lightingPanel = ref(null);
const lightingPanelLeft = ref(carriedPanelState?.lightingPanelLeft ?? 0);
const lightingPanelTop = ref(carriedPanelState?.lightingPanelTop ?? 0);
const lightingLabel = computed(() => lightingStyle.value === "custom" ? "自定" : (lightingStyles.find((style) => style.id === lightingStyle.value)?.label || "默认"));

function layoutLightingButton() {
  const canvas = viewport.value;
  const siblings = canvas ? Array.from(canvas.querySelectorAll(".model-preview-expand-button,.model-preview-background-button,.model-preview-mannequin-button,.model-preview-thumbnail-button")) : [];
  const box = canvas ? canvas.getBoundingClientRect() : null;
  let maxBottom = 0;
  for (const sibling of siblings) {
    const rect = sibling.getBoundingClientRect();
    if (rect.height > 0 && rect.bottom > maxBottom) maxBottom = rect.bottom;
  }
  if (!box) return;
  if (maxBottom > 0) lightingTop.value = Math.round(maxBottom - box.top + 6);
}

function layoutLighting() {
  const canvas = viewport.value;
  layoutLightingButton();
  const box = canvas ? canvas.getBoundingClientRect() : null;
  if (!box) return;
  const button = lightingButton.value;
  const panel = lightingPanel.value;
  if (button) {
    const rect = button.getBoundingClientRect();
    const width = panel?.offsetWidth || 282;
    const height = panel?.offsetHeight || 300;
    let left = (box.left - width - 12);
    if (left < 12) left = Math.min(window.innerWidth - width - 12, box.right + 12);
    lightingPanelLeft.value = Math.round(Math.max(12, left));
    let top = Math.max(box.top, rect.top);
    if (top + height > window.innerHeight - 12) top = Math.max(12, window.innerHeight - height - 12);
    lightingPanelTop.value = Math.round(Math.max(12, top));
  }
}
const backgroundPanelOpen = ref(carriedPanelState?.backgroundPanelOpen === true);
const backgroundButton = ref(null);
const backgroundPanel = ref(null);
const backgroundPanelLeft = ref(carriedPanelState?.backgroundPanelLeft ?? 0);
const backgroundPanelTop = ref(carriedPanelState?.backgroundPanelTop ?? 0);
const colorMode = ref(carriedPanelState?.colorMode || "H");
const colorModes = ["H", "S", "V", "R", "G", "B"];
const colorHue = ref(carriedPanelState?.colorHue ?? 0);
const colorSat = ref(carriedPanelState?.colorSat ?? 0);
const colorValue = ref(carriedPanelState?.colorValue ?? 100);
const colorPlane = ref(null);
const backgroundActionLabel = computed(() => {
  if (backgroundMode.value === "custom") return "切换为浅灰背景";
  if (backgroundMode.value === "tone") return "切换为黑色背景";
  if (backgroundMode.value === "black") return customBackground.value ? "切换为自定义背景" : "切换为浅灰背景";
  return "切换为深灰背景";
});

function layoutBackground() {
  const canvas = viewport.value;
  const button = backgroundButton.value;
  const panel = backgroundPanel.value;
  if (!canvas || !button) return;
  const box = canvas.getBoundingClientRect();
  const rect = button.getBoundingClientRect();
  const width = panel?.offsetWidth || 180;
  const height = panel?.offsetHeight || 170;
  let left = box.left - width - 12;
  if (left < 12) left = Math.min(window.innerWidth - width - 12, box.right + 12);
  backgroundPanelLeft.value = Math.round(Math.max(12, left));
  let top = Math.max(box.top, rect.top);
  if (top + height > window.innerHeight - 12) top = Math.max(12, window.innerHeight - height - 12);
  backgroundPanelTop.value = Math.round(Math.max(12, top));
}

function layoutAllPanels() {
  layoutLighting();
  layoutPose();
  layoutBackground();
}

let autoStackEnabled = carriedPanelState?.autoStackEnabled !== false;// 切预览时只冻结自动排版，不关闭任何面板，也不改 autoStackEnabled。
// 用户手动拖动/打开面板仍然照常生效。
let preservePanelLayout = Boolean(carriedPanelState);
let panelLayoutToken = 0;
function beginPanelLayoutHold() {
  panelLayoutToken += 1;
  preservePanelLayout = true;
  return panelLayoutToken;
}
function releasePanelLayoutHold(token) {
  if (token !== panelLayoutToken) return;
  setTimeout(() => {
    if (token === panelLayoutToken) preservePanelLayout = false;
  }, 0);
}
function restorePanelCarry() {
  const carried = readPanelCarry();
  if (!carried) return;
  lightingPanelOpen.value = carried.lightingPanelOpen === true;
  posePanelOpen.value = carried.posePanelOpen === true;
  backgroundPanelOpen.value = carried.backgroundPanelOpen === true;
  lightingPanelLeft.value = carried.lightingPanelLeft ?? lightingPanelLeft.value;
  lightingPanelTop.value = carried.lightingPanelTop ?? lightingPanelTop.value;
  posePanelLeft.value = carried.posePanelLeft ?? posePanelLeft.value;
  posePanelTop.value = carried.posePanelTop ?? posePanelTop.value;
  backgroundPanelLeft.value = carried.backgroundPanelLeft ?? backgroundPanelLeft.value;
  backgroundPanelTop.value = carried.backgroundPanelTop ?? backgroundPanelTop.value;
  autoStackEnabled = carried.autoStackEnabled !== false;
  if (carried.selectedPoseId) selectedPoseId.value = carried.selectedPoseId;
  if (carried.lightingStyle) lightingStyle.value = carried.lightingStyle;
  if (Array.isArray(carried.lightingDraft)) {
    const base = lightFields.map((field) => ({ ...field }));
    for (const field of base) {
      const saved = carried.lightingDraft.find((item) => item.key === field.key);
      const value = Number(saved?.value);
      if (Number.isFinite(value)) field.value = Math.min(field.max, Math.max(field.min, value));
    }
    lightingDraft.value = base;
  }
  if (carried.background) background.value = carried.background;
  if (carried.backgroundMode) backgroundMode.value = carried.backgroundMode;
  if (carried.customBackground) customBackground.value = carried.customBackground;
  if (carried.colorMode) colorMode.value = carried.colorMode;
  if (Number.isFinite(Number(carried.colorHue))) colorHue.value = Number(carried.colorHue);
  if (Number.isFinite(Number(carried.colorSat))) colorSat.value = Number(carried.colorSat);
  if (Number.isFinite(Number(carried.colorValue))) colorValue.value = Number(carried.colorValue);
  beginPanelLayoutHold();
  nextTick(() => {
    if (backgroundPanelOpen.value) scheduleColorPlaneDraw();
    void alignRestoredPose();
  });
}
function openPanelCount() {
  return [lightingPanelOpen.value, posePanelOpen.value, backgroundPanelOpen.value].filter(Boolean).length;
}
function notePanelClosed() {
  autoStackEnabled = openPanelCount() === 0;
}
function stackOpenPanels() {
  const canvas = viewport.value;
  if (!canvas) return false;
  const box = canvas.getBoundingClientRect();
  const entries = [
    { open: backgroundPanelOpen.value, panel: backgroundPanel.value, width: 180, height: 170, set: (left, top) => { backgroundPanelLeft.value = left; backgroundPanelTop.value = top; } },
    { open: posePanelOpen.value, panel: posePanel.value, width: 232, height: 131, set: (left, top) => { posePanelLeft.value = left; posePanelTop.value = top; } },
    { open: lightingPanelOpen.value, panel: lightingPanel.value, width: 282, height: 245, set: (left, top) => { lightingPanelLeft.value = left; lightingPanelTop.value = top; } }
  ].filter((entry) => entry.open);
  if (entries.length < 2) return false;
  const gap = 8;
  const heights = entries.map((entry) => Math.round(entry.panel?.offsetHeight || entry.height));
  const total = heights.reduce((sum, height) => sum + height, 0) + gap * (entries.length - 1);
  // 整体下移约一行标题的高度，让面板组顶部对齐右侧详情内容卡片的起线。
  const stackDrop = 26;
  let cursor = box.top + box.height / 2 - total / 2 + stackDrop;
  cursor = Math.max(12, Math.min(window.innerHeight - total - 12, cursor));
  entries.forEach((entry, index) => {
    const width = Math.round(entry.panel?.offsetWidth || entry.width);
    let left = box.left - width - 12;
    if (left < 12) left = Math.min(window.innerWidth - width - 12, box.right + 12);
    entry.set(Math.round(Math.max(12, left)), Math.round(cursor));
    cursor += heights[index] + gap;
  });
  return true;
}
function layoutOnPanelOpen(name) {
  if (openPanelCount() >= 2 && autoStackEnabled && stackOpenPanels()) return;
  if (name === "background") layoutBackground();
  else if (name === "pose") layoutPose();
  else layoutLighting();
}

function clamp01(value) {
  return Math.min(1, Math.max(0, value));
}

function hsvToRgb(h, s, v) {
  const hue = ((Number(h) % 360) + 360) % 360;
  const sat = clamp01(Number(s) / 100);
  const val = clamp01(Number(v) / 100);
  const c = val * sat;
  const x = c * (1 - Math.abs((hue / 60) % 2 - 1));
  const m = val - c;
  let r = 0, g = 0, b = 0;
  if (hue < 60) [r, g, b] = [c, x, 0];
  else if (hue < 120) [r, g, b] = [x, c, 0];
  else if (hue < 180) [r, g, b] = [0, c, x];
  else if (hue < 240) [r, g, b] = [0, x, c];
  else if (hue < 300) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  return { r: Math.round((r + m) * 255), g: Math.round((g + m) * 255), b: Math.round((b + m) * 255) };
}

function rgbToHsv(r, g, b) {
  const rr = clamp01(Number(r) / 255);
  const gg = clamp01(Number(g) / 255);
  const bb = clamp01(Number(b) / 255);
  const max = Math.max(rr, gg, bb);
  const min = Math.min(rr, gg, bb);
  const delta = max - min;
  let h = 0;
  if (delta) {
    if (max === rr) h = 60 * (((gg - bb) / delta) % 6);
    else if (max === gg) h = 60 * ((bb - rr) / delta + 2);
    else h = 60 * ((rr - gg) / delta + 4);
  }
  if (h < 0) h += 360;
  return { h: Math.round(h), s: Math.round((max ? delta / max : 0) * 100), v: Math.round(max * 100) };
}

function rgbToHex(r, g, b) {
  return "#" + [r, g, b].map((value) => Math.round(clamp01(Number(value) / 255) * 255).toString(16).padStart(2, "0")).join("");
}

function hexToRgb(hex) {
  const match = /^#([0-9a-f]{6})$/i.exec(String(hex || ""));
  if (!match) return { r: 222, g: 223, b: 228 };
  return {
    r: Number.parseInt(match[1].slice(0, 2), 16),
    g: Number.parseInt(match[1].slice(2, 4), 16),
    b: Number.parseInt(match[1].slice(4, 6), 16)
  };
}

const colorRgb = computed(() => hsvToRgb(colorHue.value, colorSat.value, colorValue.value));
const colorR = computed(() => colorRgb.value.r);
const colorG = computed(() => colorRgb.value.g);
const colorB = computed(() => colorRgb.value.b);
const colorHex = computed(() => rgbToHex(colorR.value, colorG.value, colorB.value));
const colorPlaneFill = computed(() => colorHex.value);
const colorBarMax = computed(() => colorMode.value === "H" ? 360 : colorMode.value === "R" || colorMode.value === "G" || colorMode.value === "B" ? 255 : 100);
const colorBarValue = computed(() => {
  if (colorMode.value === "H") return colorHue.value;
  if (colorMode.value === "S") return colorSat.value;
  if (colorMode.value === "V") return colorValue.value;
  if (colorMode.value === "R") return colorR.value;
  if (colorMode.value === "G") return colorG.value;
  return colorB.value;
});
const colorBarPercent = computed(() => Math.round(100 - colorBarValue.value / colorBarMax.value * 100));
const colorPlaneMarker = computed(() => {
  const mode = colorMode.value;
  if (mode === "H") return { left: `${colorSat.value}%`, top: `${100 - colorValue.value}%` };
  if (mode === "S") return { left: `${colorHue.value / 360 * 100}%`, top: `${100 - colorValue.value}%` };
  if (mode === "V") return { left: `${colorHue.value / 360 * 100}%`, top: `${100 - colorSat.value}%` };
  if (mode === "R") return { left: `${colorG.value / 255 * 100}%`, top: `${100 - colorB.value / 255 * 100}%` };
  if (mode === "G") return { left: `${colorR.value / 255 * 100}%`, top: `${100 - colorB.value / 255 * 100}%` };
  return { left: `${colorR.value / 255 * 100}%`, top: `${100 - colorG.value / 255 * 100}%` };
});
const colorBarBackground = computed(() => {
  const mode = colorMode.value;
  const color = colorRgb.value;
  if (mode === "H") return "linear-gradient(to bottom, #f00 0%, #ff0 16.7%, #0f0 33.3%, #0ff 50%, #00f 66.7%, #f0f 83.3%, #f00 100%)";
  if (mode === "S") {
    const low = hsvToRgb(colorHue.value, 0, colorValue.value);
    return `linear-gradient(to bottom, ${rgbToHex(low.r, low.g, low.b)}, ${rgbToHex(color.r, color.g, color.b)})`;
  }
  if (mode === "V") {
    const high = hsvToRgb(colorHue.value, colorSat.value, 100);
    return `linear-gradient(to bottom, #000000, ${rgbToHex(high.r, high.g, high.b)})`;
  }
  if (mode === "R") return `linear-gradient(to bottom, ${rgbToHex(0, color.g, color.b)}, ${rgbToHex(255, color.g, color.b)})`;
  if (mode === "G") return `linear-gradient(to bottom, ${rgbToHex(color.r, 0, color.b)}, ${rgbToHex(color.r, 255, color.b)})`;
  return `linear-gradient(to bottom, ${rgbToHex(color.r, color.g, 0)}, ${rgbToHex(color.r, color.g, 255)})`;
});

function colorAtPlane(x, y) {
  const xx = clamp01(x);
  const yy = clamp01(y);
  const mode = colorMode.value;
  if (mode === "H") return hsvToRgb(colorHue.value, xx * 100, yy * 100);
  if (mode === "S") return hsvToRgb(xx * 360, colorSat.value, yy * 100);
  if (mode === "V") return hsvToRgb(xx * 360, yy * 100, colorValue.value);
  const fixed = { r: colorR.value, g: colorG.value, b: colorB.value };
  if (mode === "R") return { r: fixed.r, g: Math.round(xx * 255), b: Math.round(yy * 255) };
  if (mode === "G") return { r: Math.round(xx * 255), g: fixed.g, b: Math.round(yy * 255) };
  return { r: Math.round(xx * 255), g: Math.round(yy * 255), b: fixed.b };
}

let colorPlaneFrame = 0;
function drawColorPlane() {
  const canvas = colorPlane.value;
  if (!canvas) return;
  const size = 240;
  if (canvas.width !== size) { canvas.width = size; canvas.height = size; }
  const context = canvas.getContext("2d", { willReadFrequently: true });
  if (!context) return;
  const pixels = context.createImageData(size, size);
  for (let py = 0; py < size; py += 1) {
    const y = 1 - py / (size - 1);
    for (let px = 0; px < size; px += 1) {
      const rgb = colorAtPlane(px / (size - 1), y);
      const index = (py * size + px) * 4;
      pixels.data[index] = rgb.r;
      pixels.data[index + 1] = rgb.g;
      pixels.data[index + 2] = rgb.b;
      pixels.data[index + 3] = 255;
    }
  }
  context.putImageData(pixels, 0, 0);
}
function scheduleColorPlaneDraw() {
  if (colorPlaneFrame) cancelAnimationFrame(colorPlaneFrame);
  colorPlaneFrame = requestAnimationFrame(() => {
    colorPlaneFrame = 0;
    drawColorPlane();
  });
}

function rememberBackground(mode, color) {
  try {
    if (mode === "custom") window.localStorage.setItem(BACKGROUND_COLOR_KEY, color);
    window.localStorage.setItem(BACKGROUND_MODE_KEY, mode);
  } catch { /* 存储不可用时只保留本次会话 */ }
}

function syncColorFromHex(hex) {
  const rgb = hexToRgb(hex);
  const hsv = rgbToHsv(rgb.r, rgb.g, rgb.b);
  colorHue.value = hsv.h;
  colorSat.value = hsv.s;
  colorValue.value = hsv.v;
  nextTick(scheduleColorPlaneDraw);
}

function setColorFromRgb(next, apply = true) {
  const hsv = rgbToHsv(next.r, next.g, next.b);
  colorHue.value = hsv.h;
  colorSat.value = hsv.s;
  colorValue.value = hsv.v;
  if (apply) applyBackgroundColor();
}

let backgroundCommandTimer = null;
let backgroundCommandLastAt = 0;
let backgroundCommandPending = null;
const BACKGROUND_COMMAND_INTERVAL = 32;

function sendBackgroundCommand(hex) {
  backgroundCommandPending = null;
  backgroundCommandLastAt = performance.now();
  if (state.value === "ready") void change("background", { background: hex });
}

function cancelBackgroundCommand() {
  if (backgroundCommandTimer) clearTimeout(backgroundCommandTimer);
  backgroundCommandTimer = null;
  backgroundCommandPending = null;
}

function flushBackgroundCommand() {
  if (!backgroundCommandPending) return;
  if (backgroundCommandTimer) clearTimeout(backgroundCommandTimer);
  backgroundCommandTimer = null;
  sendBackgroundCommand(backgroundCommandPending);
}

function queueBackgroundCommand(hex) {
  backgroundCommandPending = hex;
  const elapsed = performance.now() - backgroundCommandLastAt;
  if (!backgroundCommandTimer && elapsed >= BACKGROUND_COMMAND_INTERVAL) {
    sendBackgroundCommand(hex);
    return;
  }
  if (!backgroundCommandTimer) {
    backgroundCommandTimer = setTimeout(() => {
      backgroundCommandTimer = null;
      if (backgroundCommandPending) sendBackgroundCommand(backgroundCommandPending);
    }, Math.max(0, BACKGROUND_COMMAND_INTERVAL - elapsed));
  }
}

function applyBackgroundColor() {
  const hex = colorHex.value;
  backgroundMode.value = "custom";
  background.value = hex;
  customBackground.value = hex;
  rememberBackground("custom", hex);
  queueBackgroundCommand(hex);
}

function setColorMode(mode) {
  colorMode.value = mode;
  scheduleColorPlaneDraw();
}

function setColorFromPlane(event) {
  const canvas = colorPlane.value;
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  const x = clamp01((event.clientX - rect.left) / rect.width);
  const y = clamp01(1 - (event.clientY - rect.top) / rect.height);
  const mode = colorMode.value;
  if (mode === "H") { colorSat.value = Math.round(x * 100); colorValue.value = Math.round(y * 100); }
  else if (mode === "S") { colorHue.value = Math.round(x * 360); colorValue.value = Math.round(y * 100); }
  else if (mode === "V") { colorHue.value = Math.round(x * 360); colorSat.value = Math.round(y * 100); }
  else if (mode === "R") setColorFromRgb({ r: colorR.value, g: Math.round(x * 255), b: Math.round(y * 255) }, false);
  else if (mode === "G") setColorFromRgb({ r: Math.round(x * 255), g: colorG.value, b: Math.round(y * 255) }, false);
  else setColorFromRgb({ r: Math.round(x * 255), g: Math.round(y * 255), b: colorB.value }, false);
  applyBackgroundColor();
}

let colorPlanePointer = null;
function startColorPlane(event) {
  if (event.button !== 0) return;
  event.preventDefault();
  cancelBackgroundCommand();
  backgroundCommandLastAt = 0;
  colorPlanePointer = event.pointerId;
  event.currentTarget.setPointerCapture(event.pointerId);
  setColorFromPlane(event);
}
function moveColorPlane(event) {
  if (colorPlanePointer !== event.pointerId) return;
  setColorFromPlane(event);
}
function endColorPlane(event) {
  if (colorPlanePointer !== event.pointerId) return;
  colorPlanePointer = null;
  if (event.currentTarget?.hasPointerCapture?.(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  flushBackgroundCommand();
}

function setColorFromBar(event) {
  const bar = event.currentTarget;
  const rect = bar.getBoundingClientRect();
  const ratio = clamp01((event.clientY - rect.top) / rect.height);
  const value = Math.round((1 - ratio) * colorBarMax.value);
  const mode = colorMode.value;
  if (mode === "H") colorHue.value = Math.min(359, value);
  else if (mode === "S") colorSat.value = value;
  else if (mode === "V") colorValue.value = value;
  else if (mode === "R") setColorFromRgb({ r: value, g: colorG.value, b: colorB.value }, false);
  else if (mode === "G") setColorFromRgb({ r: colorR.value, g: value, b: colorB.value }, false);
  else setColorFromRgb({ r: colorR.value, g: colorG.value, b: value }, false);
  applyBackgroundColor();
}
let colorBarPointer = null;
function startColorBar(event) {
  if (event.button !== 0) return;
  event.preventDefault();
  cancelBackgroundCommand();
  backgroundCommandLastAt = 0;
  colorBarPointer = event.pointerId;
  event.currentTarget.setPointerCapture(event.pointerId);
  setColorFromBar(event);
}
function moveColorBar(event) {
  if (colorBarPointer !== event.pointerId) return;
  setColorFromBar(event);
}
function endColorBar(event) {
  if (colorBarPointer !== event.pointerId) return;
  colorBarPointer = null;
  if (event.currentTarget?.hasPointerCapture?.(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  flushBackgroundCommand();
}

function resetBackgroundColor() {
  cancelBackgroundCommand();
  backgroundCommandLastAt = performance.now();
  backgroundMode.value = "white";
  background.value = "white";
  rememberBackground("white", BACKGROUND_PRESET_COLORS.white);
  syncColorFromHex(BACKGROUND_PRESET_COLORS.white);
  if (state.value === "ready") void change("background", { background: "white" });
}

async function pickBackgroundColor() {
  if (!window.EyeDropper) return;
  try {
    const result = await new window.EyeDropper().open();
    const rgb = hexToRgb(result.sRGBHex);
    syncColorFromHex(result.sRGBHex);
    applyBackgroundColor();
  } catch { /* 用户取消取色 */ }
}

function toggleBackgroundPanel() {
  if (state.value !== "ready") return;
  if (backgroundPanelOpen.value) {
    closeBackgroundPanel();
    return;
  }
  openBackgroundPanel();
}

function openBackgroundPanel() {
  if (state.value !== "ready") return;
  const current = backgroundMode.value === "custom" ? customBackground.value : (BACKGROUND_PRESET_COLORS[backgroundMode.value] || BACKGROUND_PRESET_COLORS.white);
  syncColorFromHex(current);
  backgroundPanelOpen.value = true;
  bringToFront("background");
  nextTick(() => {
    layoutOnPanelOpen("background");
    scheduleColorPlaneDraw();
  });
}

function closeBackgroundPanel() {
  backgroundPanelOpen.value = false;
  notePanelClosed();
}

let backgroundDrag = null;
function startBackgroundDrag(event) {
  if (event.button !== 0) return;
  if (event.target.closest(".sm-panel-x")) return;
  autoStackEnabled = false;
  const panel = backgroundPanel.value;
  if (!panel) return;
  event.preventDefault();
  backgroundDrag = { id: event.pointerId, x: event.clientX, y: event.clientY, left: backgroundPanelLeft.value, top: backgroundPanelTop.value };
  window.addEventListener("pointermove", moveBackgroundDrag);
  window.addEventListener("pointerup", endBackgroundDrag);
  window.addEventListener("pointercancel", endBackgroundDrag);
}
function moveBackgroundDrag(event) {
  if (!backgroundDrag || event.pointerId !== backgroundDrag.id) return;
  const panel = backgroundPanel.value;
  const width = panel?.offsetWidth || 180;
  const height = panel?.offsetHeight || 160;
  const left = backgroundDrag.left + event.clientX - backgroundDrag.x;
  const top = backgroundDrag.top + event.clientY - backgroundDrag.y;
  backgroundPanelLeft.value = Math.round(Math.max(8, Math.min(window.innerWidth - width - 8, left)));
  backgroundPanelTop.value = Math.round(Math.max(8, Math.min(window.innerHeight - height - 8, top)));
}
function endBackgroundDrag() {
  backgroundDrag = null;
  window.removeEventListener("pointermove", moveBackgroundDrag);
  window.removeEventListener("pointerup", endBackgroundDrag);
  window.removeEventListener("pointercancel", endBackgroundDrag);
}

function layoutPose() {
  const canvas = viewport.value;
  const button = poseButton.value;
  const panel = posePanel.value;
  if (!canvas || !button) return;
  const box = canvas.getBoundingClientRect();
  const rect = button.getBoundingClientRect();
  const width = panel?.offsetWidth || 232;
  const height = panel?.offsetHeight || 131;
  let left = box.left - width - 12;
  if (left < 12) left = Math.min(window.innerWidth - width - 12, box.right + 12);
  posePanelLeft.value = Math.round(Math.max(12, left));
  let top = Math.round(rect.top);
  if (top + height > window.innerHeight - 12) top = Math.max(12, window.innerHeight - height - 12);
  posePanelTop.value = Math.max(12, top);
}

function closePosePanel() {
  posePanelOpen.value = false;
  notePanelClosed();
}

async function loadPoseCatalog(force = false) {
  if (poseCatalogLoading.value) return;
  if (!force && poseCatalog.value.length) return;
  poseCatalogLoading.value = true;
  poseCatalogError.value = "";
  try {
    const result = await window.desktopApi?.backendRequest?.("/mods/poses");
    const rows = result?.ok ? (result.data?.rows || result.rows || []) : [];
    if (!result?.ok && (result?.data?.error || result?.error)) throw new Error(result.data?.error || result.error);
    poseCatalog.value = rows
      .filter((row) => row && row.poseId)
      .map((row) => ({
        id: String(row.poseId),
        label: String(row.label || "姿势"),
        source: String(row.source || "mod"),
        sourceLabel: String(row.sourceLabel || ""),
        poseBundlePath: String(row.poseBundlePath || ""),
        poseAssetName: String(row.poseAssetName || ""),
        poseClip: String(row.poseClip || ""),
        poseTpose: row.poseTpose === true
      }));
  } catch (error) {
    poseCatalogError.value = error instanceof Error ? error.message : String(error);
  } finally {
    poseCatalogLoading.value = false;
  }
}

async function togglePosePanel() {
  if (state.value !== "ready" || !hasPose.value) return;
  if (posePanelOpen.value) {
    closePosePanel();
    return;
  }
  posePanelOpen.value = true;
  // 先把面板摆到目标位置再等姿势目录返回，否则首帧会停在默认的左上角。
  await nextTick();
  layoutOnPanelOpen("pose");
  bringToFront("pose");
  await loadPoseCatalog(true);
  if (!posePanelOpen.value) return;
  nextTick(() => layoutOnPanelOpen("pose"));
}

async function applyPose(pose) {
  if (state.value !== "ready") return;
  const payload = pose
    ? {
        poseBundlePath: pose.poseBundlePath,
        poseAssetName: pose.poseAssetName,
        poseClip: pose.poseClip,
        poseTpose: pose.poseTpose === true,
        poseDefault: false
      }
    : { poseBundlePath: "", poseAssetName: "", poseClip: "", poseTpose: false, poseDefault: true };
  await command("pose", payload);
}

// 面板恢复后，面板显示的是上一件物品的姿势编号，必须让新预览也真的落到这个姿势上。
async function alignRestoredPose() {
  if (!selectedPoseId.value || state.value !== "ready") return;
  if (!poseCatalog.value.length) return;
  const pose = poseCatalog.value.find((item) => item.id === selectedPoseId.value);
  if (!pose) {
    selectedPoseId.value = "";
    return;
  }
  try {
    await applyPose(pose);
  } catch (error) {
    selectedPoseId.value = "";
    poseCatalogError.value = error instanceof Error ? error.message : String(error);
  }
}

async function selectPose(id) {
  if (state.value !== "ready") return;
  const pose = id ? poseCatalog.value.find((item) => item.id === id) : null;
  const previous = selectedPoseId.value;
  selectedPoseId.value = pose ? pose.id : "";
  try {
    await applyPose(pose);
  } catch (error) {
    selectedPoseId.value = previous;
    poseCatalogError.value = error instanceof Error ? error.message : String(error);
  }
}

async function stepPose(delta) {
  if (poseCatalogLoading.value) await loadPoseCatalog();
  const total = poseTotal.value;
  if (total <= 0) return;
  const next = (selectedPoseIndex.value + delta + total) % total;
  await selectPose(next === 0 ? "" : poseCatalog.value[next - 1].id);
}

async function commitPoseNumber(event) {
  if (poseCatalogLoading.value) await loadPoseCatalog();
  const value = Number(String(event.target.value || "").trim());
  const total = poseTotal.value;
  if (!Number.isFinite(value) || total <= 0) {
    event.target.value = String(selectedPoseIndex.value + 1);
    return;
  }
  const index = Math.min(total - 1, Math.max(0, Math.round(value) - 1));
  await selectPose(index === 0 ? "" : poseCatalog.value[index - 1].id);
  event.target.value = String(selectedPoseIndex.value + 1);
}

async function resetPose() {
  const previous = selectedPoseId.value;
  selectedPoseId.value = "";
  try {
    await applyPose(null);
  } catch (error) {
    selectedPoseId.value = previous;
    poseCatalogError.value = error instanceof Error ? error.message : String(error);
    return;
  }
  try {
    await command("reset", {});
  } catch (error) {
    poseCatalogError.value = error instanceof Error ? error.message : String(error);
  }
}
const warnings = ref([]);
const hasMannequin = ref(false);
const mannequinVisible = ref(false);
let clientId = "";
let sessionId = "";
let generation = 0;
let queue = Promise.resolve();
let pollTimer;
let resizeTimer;
let inputTimer;
let resizeObserver;
let active = true;
let wasLoaded = false;
let pointer;
let pendingMotion = null;

function dimensions() {
  const rect = viewport.value?.getBoundingClientRect();
  const scale = Math.min(window.devicePixelRatio || 1, 1.5);
  return { width: Math.round(Math.min(1280, Math.max(64, (rect?.width || 640) * scale))), height: Math.round(Math.min(1280, Math.max(64, (rect?.height || 480) * scale))) };
}

function command(action, values = {}, updateImage = true) {
  const current = generation;
  const id = sessionId;
  const work = queue.then(async () => {
    if (!id || current !== generation) throw new Error("预览已切换");
    const response = await window.desktopApi.unityPreviewCommand(id, { action, ...dimensions(), ...values });
    if (current !== generation) throw new Error("预览已切换");
    if (!response?.ok) throw new Error(response?.error || "Unity 渲染失败");
    if (response.image && updateImage) image.value = `data:${response.mime};base64,${response.image}`;
    warnings.value = [...new Set([...warnings.value, ...(response.report?.materialWarnings || [])])];
    hasMannequin.value = response.report?.mannequinAvailable ?? (response.report?.mannequinFittedRenderers > 0);
    hasPose.value = response.report?.poseAvailable === true;
    // Unity 回传的 report 是命令执行前的快照，切模特后仍会报旧状态。
    // 只有模特命令按本次请求回写；首次 ready 的背景命令用报告初始化；
    // 其余命令（背景改色、取景、姿势、打光）不得再用旧报告覆盖当前显隐。
    if (action === "mannequin") mannequinVisible.value = values.enabled === true;
    else if (action === "background" && values.waitForReady === true) mannequinVisible.value = response.report?.mannequinVisible === true;
    return response;
  });
  queue = work.catch(() => {});
  return work;
}

function fail(error, current = generation) {
  if (current !== generation || !active) return;
  if (preservePanelLayout) releasePanelLayoutHold(panelLayoutToken);
  state.value = "error";
  message.value = error instanceof Error ? error.message : String(error);
  emit("ready-change", false);
  const closing = clientId;
  clientId = "";
  sessionId = "";
  if (closing) void window.desktopApi.closeUnityPreview(closing).catch(() => {});
}

async function toggleMannequin() {
  const next = !mannequinVisible.value;
  if (await change("mannequin", { enabled: next })) rememberMannequinVisible(next);
}

// 切物品会重开预览会话，播放器每次都从“显示模特”起步，这里按记住的开关补一刀。
function restoreMannequin() {
  const saved = readSavedMannequinVisible();
  if (saved === null || !hasMannequin.value || saved === mannequinVisible.value) return;
  void change("mannequin", { enabled: saved });
}

async function pollReady(current) {
  try {
    const keepPanelLayout = preservePanelLayout;
    const layoutToken = panelLayoutToken;
    // 上次关掉了模特的话，先把“隐藏模特”这一刀打完再出图，避免新预览先闪一下显示模特。
    const hideMannequinFirst = readSavedMannequinVisible() === false;
    const result = await command("background", { background: background.value, waitForReady: true }, !hideMannequinFirst);
    if (current !== generation) return;
    if (!result.ready) {
      pollTimer = setTimeout(() => pollReady(current), 150);
      return;
    }
    if (hideMannequinFirst) {
      try {
        await command("mannequin", { enabled: false });
      } catch {
        await command("background", { background: background.value });
      }
      if (current !== generation) return;
    }
    state.value = "ready";
    emit("ready-change", true);
    restoreMannequin();
    nextTick(layoutLightingButton);
    if (selectedPoseId.value) {
      if (!poseCatalog.value.length) void loadPoseCatalog();
      else void alignRestoredPose();
    } else if (posePanelOpen.value && !poseCatalog.value.length) {
      void loadPoseCatalog();
    }
    if (!keepPanelLayout) {
      if (posePanelOpen.value) nextTick(layoutPose);
      if (backgroundPanelOpen.value) nextTick(layoutBackground);
    }
    if (backgroundPanelOpen.value) nextTick(scheduleColorPlaneDraw);
    if (lightingPanelOpen.value) {
      // 面板一直开着切物品：面板里的数值就是当前试光，别让存档值把滑杆冲回去。
      // 档位标签保持用户原来的选择，不能因为面板打开就强行改成“自定”。
      const tune = Object.fromEntries(lightingDraft.value.map((field) => [field.key, field.value]));
      enqueueLighting("custom", tune);
      if (!keepPanelLayout) nextTick(layoutLighting);
    } else {
      restoreLighting();
    }
    if (keepPanelLayout) releasePanelLayoutHold(layoutToken);
  } catch (error) { fail(error, current); }
}

// 重开软件时把上次的档位接回来：播放器只记住具名预设，自定靠这里补。
function restoreLighting() {
  const saved = window.localStorage.getItem(LIGHTING_STYLE_KEY) || "";
  if (saved === "custom") {
    if (!customTune.value) return;
    lightingStyle.value = "custom";
    enqueueLighting("custom", customTune.value);
    return;
  }
  if (lightingStyles.some((style) => style.id === saved)) lightingStyle.value = saved;
}

async function loadPreview() {
  if (!active || state.value === "loading" || !props.itemId) return;
  stop();
  const current = generation;
  state.value = "loading";
  wasLoaded = true;
  message.value = "正在准备模型…";
  warnings.value = [];
  hasMannequin.value = false;
  hasPose.value = false;
  mannequinVisible.value = false;
  clientId = crypto.randomUUID();
  try {
    const result = await window.desktopApi.openUnityPreview(clientId, props.itemId, selectedPoseId.value || undefined);
    if (current !== generation) return;
    sessionId = result.sessionId;
    warnings.value = result.warnings || [];
    message.value = "正在加载材质…";
    await pollReady(current);
  } catch (error) { fail(error, current); }
}

function stop() {
  generation++;
  // 面板不随预览会话关（切物品、切预览都保持），只有 ✕ 或再点“打光”才收起。
  endPanelDrag();
  endBackgroundDrag();
  endPoseDrag();
  cancelBackgroundCommand();
  colorPlanePointer = null;
  colorBarPointer = null;
  lightingPending = null;
  lightingSeq += 1;
  clearTimeout(pollTimer);
  clearTimeout(resizeTimer);
  clearTimeout(inputTimer);
  inputTimer = null;
  pendingMotion = null;
  pointer = null;
  queue = Promise.resolve();
  const closing = clientId;
  clientId = "";
  sessionId = "";
  if (closing) void window.desktopApi.closeUnityPreview(closing).catch(() => {});
  image.value = "";
  emit("ready-change", false);
}

async function refresh() {
  if (state.value !== "ready" || !active) return;
  const current = generation;
  try { await command("frame"); } catch (error) { fail(error, current); }
}

function scheduleMotion(action, values) {
  if (state.value !== "ready") return;
  if (!pendingMotion || pendingMotion.action !== action) pendingMotion = { action, dx: 0, dy: 0, zoom: 0 };
  for (const key of ["dx", "dy", "zoom"]) pendingMotion[key] += values[key] || 0;
  if (inputTimer) return;
  const current = generation;
  inputTimer = setTimeout(async () => {
    const motion = pendingMotion;
    pendingMotion = null;
    try { if (motion) await command(motion.action, motion); } catch (error) { fail(error, current); }
    if (current !== generation) return;
    inputTimer = null;
    if (pendingMotion) scheduleMotion(pendingMotion.action, {});
  }, 25);
}

function pointerDown(event) {
  if (state.value !== "ready") return;
  event.preventDefault();
  viewport.value.focus();
  viewport.value.setPointerCapture(event.pointerId);
  pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, action: event.button === 0 ? "orbit" : "pan" };
}
function pointerMove(event) {
  if (pointer?.id !== event.pointerId) return;
  scheduleMotion(pointer.action, { dx: event.clientX - pointer.x, dy: event.clientY - pointer.y });
  pointer.x = event.clientX;
  pointer.y = event.clientY;
}
function pointerUp(event) {
  if (pointer?.id !== event.pointerId) return;
  pointer = null;
  if (viewport.value?.hasPointerCapture(event.pointerId)) viewport.value.releasePointerCapture(event.pointerId);
}
async function change(action, values) {
  const current = generation;
  try {
    await command(action, values);
    return true;
  } catch (error) {
    fail(error, current);
    return false;
  }
}
function applyBackgroundMode(mode) {
  cancelBackgroundCommand();
  backgroundCommandLastAt = performance.now();
  backgroundMode.value = mode;
  const value = mode === "custom" ? customBackground.value : mode;
  background.value = value;
  rememberBackground(mode, mode === "custom" ? customBackground.value : BACKGROUND_PRESET_COLORS[mode]);
  if (backgroundPanelOpen.value) syncColorFromHex(mode === "custom" ? customBackground.value : BACKGROUND_PRESET_COLORS[mode]);
  if (state.value === "ready") void change("background", { background: value });
}
function toggleBackground() {
  const mode = backgroundMode.value;
  if (mode === "custom") applyBackgroundMode("white");
  else if (mode === "white") applyBackgroundMode("tone");
  else if (mode === "tone") applyBackgroundMode("black");
  else applyBackgroundMode(customBackground.value ? "custom" : "white");
}
function setExpanded(value, keepLightingPanel = false) {
  expanded.value = value;
  // 展开预览时面板跟着收起并还原试光；收起预览是关会话，不用还原。
  // 切物品时预览会重开，但面板要留着（keepLightingPanel），别跟着预览会话一起收。
  if (value) { closeLightingPanel(); closePosePanel(); closeBackgroundPanel(); }
  // 切物品时面板和打开前的快照都要留着：新预览就绪后下发的只是试光，点 ✕ 还得能还原。
  else if (!keepLightingPanel) {
    lightingSnapshot = null;
    closeLightingPanel(false);
    closePosePanel();
    closeBackgroundPanel();
  }
  document.body.classList.toggle("model-preview-expanded", value);
  nextTick(() => {
    layoutLightingButton();
    if (preservePanelLayout) return;
    layoutLighting();
    layoutPose();
    refresh();
  });
}

// 打开面板前的灯光快照：点 ✕ 关闭时按快照还原，只有“应用”才算数。
let lightingSnapshot = null;
function openLightingPanel() {
  if (state.value !== "ready") return;
  lightingSnapshot = { style: lightingStyle.value, tune: customTune.value ? { ...customTune.value } : null };
  lightingPanelOpen.value = true;
  bringToFront("lighting");
  nextTick(() => layoutOnPanelOpen("lighting"));
}

function toggleLightingPanel() {
  if (state.value !== "ready") return;
  if (lightingPanelOpen.value) closeLightingPanel();
  else openLightingPanel();
}

function closeLightingPanel(cancel) {
  const restore = cancel === false ? null : lightingSnapshot;
  lightingSnapshot = null;
  lightingPanelOpen.value = false;
  notePanelClosed();
  if (!restore || state.value !== "ready") return;
  lightingStyle.value = restore.style;
  // 只有回到“自定”才带五参，具名预设按预设表走，别把自定数值混进去。
  applyLightingStyle(restore.style, restore.style === "custom" ? (restore.tune || undefined) : undefined);
}

function cycleLighting() {
  if (state.value !== "ready") return;
  // 自定排在默认后面，进去就能点到自己的灯光。
  const styles = customTune.value
    ? [lightingStyles[0], { id: "custom", label: "自定" }, ...lightingStyles.slice(1)]
    : lightingStyles;
  const index = styles.findIndex((style) => style.id === lightingStyle.value);
  lightingStyle.value = styles[(index + 1) % styles.length].id;
  // 面板开着点“打光”切档，切完就按新档算，关面板时不再还原。
  lightingSnapshot = null;
  void applyLightingStyle(lightingStyle.value, lightingStyle.value === "custom" ? customTune.value : undefined);
}

// 预览管道一次只接受一条指令，上一张还没渲染完时新指令会被直接拒绝。
// 这里自己排队串行下发，保证最后一次点击的档位/数值一定落到画面。
let lightingSeq = 0;
let lightingBusy = false;
let lightingPending = null;
const lightingWait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function applyLightingStyle(style, tune) {
  rememberLightingStyle(style);
  emit("lighting-change", style);
  enqueueLighting(style, tune);
}

function enqueueLighting(style, tune) {
  lightingSeq += 1;
  // tune 可能是响应式对象，统一取成纯数值快照再进管道。
  const plain = tune
    ? Object.fromEntries(lightFields.map((field) => [field.key, Number(tune[field.key])]))
    : undefined;
  if (plain) syncLightDraft(plain);
  lightingPending = { style, tune: plain, id: lightingSeq, generation };
  if (!lightingBusy) void flushLighting();
}

async function flushLighting() {
  if (lightingBusy) return;
  lightingBusy = true;
  try {
    let retries = 0;
    while (lightingPending) {
      const job = lightingPending;
      lightingPending = null;
      if (job.generation !== generation) continue;
      try {
        const response = await command("lighting", job.tune ? { preset: job.style, tune: job.tune } : { preset: job.style });
        retries = 0;
        const applied = response?.report?.lightingTune;
        if (job.id === lightingSeq && !job.tune && applied) syncLightDraft(applied);
      } catch {
        // 管道仍在渲染上一张：没有更新的意图时稍后重试这条，有更新的就让它接管。
        retries += 1;
        if (!lightingPending && retries <= 4) {
          lightingPending = job;
          await lightingWait(220 + retries * 160);
        }
      }
    }
  } finally {
    lightingBusy = false;
  }
}

function syncLightDraft(tune) {
  lightingDraft.value = lightingDraft.value.map((field) => (
    Number.isFinite(Number(tune[field.key])) ? { ...field, value: Number(tune[field.key]) } : field
  ));
}

function setLightDraft(key, value) {
  const field = lightingDraft.value.find((item) => item.key === key);
  if (!field) return;
  field.value = Math.min(field.max, Math.max(field.min, Number(value)));
  void pushLightTune();
}

// 面板数值统一按百分比显示：0.62 显示 62%，饱和度 3 显示 300%。
function toPercentValue(value) {
  return Math.round(Number(value) * 100);
}

// 输入框按百分比收数：允许带 % 号和空格，非法内容退回当前值。
function commitLightPercent(key, event) {
  const input = event.target;
  const parsed = Number(String(input.value).replace(/[%\s]/g, "").replace(",", "."));
  if (Number.isFinite(parsed)) setLightDraft(key, parsed / 100);
  const field = lightingDraft.value.find((item) => item.key === key);
  input.value = String(toPercentValue(field?.value ?? 0));
}

// 滑杆只做面板内的试光：画面跟着走，但不落成“自定”档，关面板就还原。
function pushLightTune() {
  // 切换预览时面板还开着，这时只改草稿，等新预览就绪后由 pollReady 统一下发。
  if (state.value !== "ready") return;
  const tune = Object.fromEntries(lightingDraft.value.map((field) => [field.key, field.value]));
  lightingStyle.value = "custom";
  enqueueLighting("custom", tune);
}

function resetLightTune() {
  lightingDraft.value = lightFields.map((field) => ({ ...field }));
  void pushLightTune();
}

function resetLightField(key) {
  const base = lightFields.find((field) => field.key === key);
  const field = lightingDraft.value.find((item) => item.key === key);
  if (!base || !field) return;
  field.value = base.value;
  void pushLightTune();
}

let panelDrag = null;
function startPanelDrag(event) {
  if (event.button !== 0) return;
  if (event.target.closest(".sm-panel-x")) return;
  autoStackEnabled = false;
  const panel = lightingPanel.value;
  if (!panel) return;
  event.preventDefault();
  panelDrag = { id: event.pointerId, x: event.clientX, y: event.clientY, left: lightingPanelLeft.value, top: lightingPanelTop.value };
  window.addEventListener("pointermove", movePanelDrag);
  window.addEventListener("pointerup", endPanelDrag);
  window.addEventListener("pointercancel", endPanelDrag);
}
function movePanelDrag(event) {
  if (!panelDrag || event.pointerId !== panelDrag.id) return;
  const panel = lightingPanel.value;
  const width = panel?.offsetWidth || 282;
  const height = panel?.offsetHeight || 320;
  const left = panelDrag.left + event.clientX - panelDrag.x;
  const top = panelDrag.top + event.clientY - panelDrag.y;
  lightingPanelLeft.value = Math.round(Math.max(8, Math.min(window.innerWidth - width - 8, left)));
  lightingPanelTop.value = Math.round(Math.max(8, Math.min(window.innerHeight - height - 8, top)));
}
function endPanelDrag() {
  panelDrag = null;
  window.removeEventListener("pointermove", movePanelDrag);
  window.removeEventListener("pointerup", endPanelDrag);
  window.removeEventListener("pointercancel", endPanelDrag);
}

let poseDrag = null;
function startPoseDrag(event) {
  if (event.button !== 0) return;
  if (event.target.closest(".sm-panel-x")) return;
  autoStackEnabled = false;
  const panel = posePanel.value;
  if (!panel) return;
  event.preventDefault();
  poseDrag = { id: event.pointerId, x: event.clientX, y: event.clientY, left: posePanelLeft.value, top: posePanelTop.value };
  window.addEventListener("pointermove", movePoseDrag);
  window.addEventListener("pointerup", endPoseDrag);
  window.addEventListener("pointercancel", endPoseDrag);
}
function movePoseDrag(event) {
  if (!poseDrag || event.pointerId !== poseDrag.id) return;
  const panel = posePanel.value;
  const width = panel?.offsetWidth || 300;
  const height = panel?.offsetHeight || 76;
  const left = poseDrag.left + event.clientX - poseDrag.x;
  const top = poseDrag.top + event.clientY - poseDrag.y;
  posePanelLeft.value = Math.round(Math.max(8, Math.min(window.innerWidth - width - 8, left)));
  posePanelTop.value = Math.round(Math.max(8, Math.min(window.innerHeight - height - 8, top)));
}
function endPoseDrag() {
  poseDrag = null;
  window.removeEventListener("pointermove", movePoseDrag);
  window.removeEventListener("pointerup", endPoseDrag);
  window.removeEventListener("pointercancel", endPoseDrag);
}

function applyLightTune() {
  const tune = Object.fromEntries(lightingDraft.value.map((field) => [field.key, field.value]));
  rememberCustomTune(tune);
  rememberLightingStyle("custom");
  lightingStyle.value = "custom";
  closeLightingPanel(false);
  void applyLightingStyle("custom", tune);
}
function keydown(event) {
  if (event.key === "Escape") setExpanded(false);
  else if (event.key.toLowerCase() === "f") void change("reset");
}
async function captureScreenshot() {
  if (state.value !== "ready") throw new Error("请先加载 3D 模型");
  const response = await command("capture", {}, false);
  return `data:image/png;base64,${response.image}`;
}

watch(() => props.itemId, () => {
  // 切预览只重开会话：姿势面板与已选姿势都保留，任何已打开的面板都不重新排版。
  beginPanelLayoutHold();
  stop();
  setExpanded(false, true);
  state.value = "idle";
  if (props.autoLoad && active) void loadPreview();
  else releasePanelLayoutHold(panelLayoutToken);
});
watch(viewport, (host) => {
  resizeObserver?.disconnect();
  if (!host) return;
  resizeObserver = new ResizeObserver(() => {
    layoutLightingButton();
    if (!preservePanelLayout) {
      layoutLighting();
      layoutPose();
      layoutBackground();
    }
    clearTimeout(resizeTimer);
    if (state.value === "ready") resizeTimer = setTimeout(refresh, 100);
  });
  resizeObserver.observe(host);
});
watch(state, (value) => {
  if (value === "ready") {
    nextTick(layoutLightingButton);
    if (!preservePanelLayout) {
      nextTick(layoutLighting);
      nextTick(layoutPose);
      nextTick(layoutBackground);
    }
  }
});
watch(backgroundPanelOpen, (value) => { if (value) nextTick(scheduleColorPlaneDraw); }, { immediate: true });
watch(poseCatalog, () => { void alignRestoredPose(); });
watch([colorMode, colorHue, colorSat, colorValue], scheduleColorPlaneDraw);
watch(lightingDraft, () => {
  if (!unmounting && !closingPanelsForDeactivate) savePanelCarry();
}, { deep: true });
watch([
  selectedPoseId, lightingStyle,
  background, backgroundMode, customBackground,
  colorMode, colorHue, colorSat, colorValue
], () => { if (!unmounting && !closingPanelsForDeactivate) savePanelCarry(); });
watch([
  lightingPanelOpen, posePanelOpen, backgroundPanelOpen,
  lightingPanelLeft, lightingPanelTop, posePanelLeft, posePanelTop,
  backgroundPanelLeft, backgroundPanelTop
], () => { if (!unmounting && !closingPanelsForDeactivate) savePanelCarry(); });
// 点面板外空白不再收起面板：只认 ✕ 或再点一次“打光”按钮。
function startPreview() {
  if (!active || state.value !== "idle") return;
  if (props.autoLoad || wasLoaded) void loadPreview();
  else void window.desktopApi?.prewarmUnityPreview?.().catch(() => {});
}
onActivated(() => { closingPanelsForDeactivate = false; active = true; restorePanelCarry(); startPreview(); });
nextTick(startPreview);
onDeactivated(() => {
  closingPanelsForDeactivate = true;
  savePanelCarry();
  active = false;
  stop();
  state.value = "idle";
  setExpanded(false);
});
onBeforeUnmount(() => {
  unmounting = true;
  savePanelCarry();
  active = false;
  cancelBackgroundCommand();
  stop();
  setExpanded(false);
  resizeObserver?.disconnect();
});
defineExpose({ loadPreview, captureScreenshot });
</script>

<template>
  <Teleport to="body" :disabled="!expanded">
    <section class="model-preview-card unity-model-preview" :class="{ 'is-expanded': expanded }">
      <div ref="viewport" class="model-preview-canvas unity-viewport" tabindex="0" aria-label="3D 模型预览"
        @pointerdown="pointerDown" @pointermove="pointerMove" @pointerup="pointerUp" @pointercancel="pointerUp"
        @contextmenu.prevent @wheel.prevent="scheduleMotion('zoom', { zoom: Math.sign($event.deltaY) })" @keydown="keydown">
        <img v-if="image" :src="image" alt="物品 3D 预览" draggable="false" />
        <button
          v-if="state === 'ready'"
          type="button"
          class="model-preview-expand-button"
          :aria-label="expanded ? '退出放大预览' : '放大 3D 预览'"
          :title="expanded ? '退出放大预览' : '放大预览'"
          @pointerdown.stop
          @click.stop="setExpanded(!expanded)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path
              v-if="expanded"
              class="collapse-arrows"
              d="M4 4l5 5 M4.5 9H9V4.5
                 M20 4l-5 5 M15 4.5V9h4.5
                 M4 20l5-5 M4.5 15H9v4.5
                 M20 20l-5-5 M15 19.5V15h4.5"
            />
            <path
              v-else
              d="M9 9L4 4 M9 4H4v5
                 M15 9l5-5 M15 4h5v5
                 M9 15l-5 5 M4 15v5h5
                 M15 15l5 5 M20 15v5h-5"
            />
          </svg>
        </button>
        <button
          v-if="state === 'ready'"
          ref="backgroundButton"
          type="button"
          class="model-preview-background-button"
          :aria-label="backgroundActionLabel"
          :title="`${backgroundActionLabel}（右键调色）`"
          @pointerdown.stop
          @click.stop="toggleBackground"
          @contextmenu.stop.prevent="toggleBackgroundPanel"
        >
          <svg v-if="backgroundMode === 'white'" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M11.48 3.5a.562.562 0 0 1 1.04 0l2.125 5.111a.563.563 0 0 0 .475.345l5.518.442c.499.04.701.663.321.988l-4.204 3.602a.563.563 0 0 0-.182.557l1.285 5.385a.562.562 0 0 1-.84.61l-4.725-2.885a.562.562 0 0 0-.586 0L6.982 20.599a.562.562 0 0 1-.84-.610l1.285-5.386a.562.562 0 0 0-.182-.557l-4.204-3.602a.562.562 0 0 1 .321-.988l5.518-.442a.563.563 0 0 0 .475-.345L11.48 3.5Z" />
          </svg>
          <svg v-else-if="backgroundMode === 'tone'" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M20.9 13.35A9 9 0 0 1 10.65 3.1 9 9 0 1 0 20.9 13.35Z" />
          </svg>
          <svg v-else-if="backgroundMode === 'custom'" viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="9" :style="{ fill: background }" />
            <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="1.2" />
          </svg>
          <svg v-else viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2m0 16v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42" />
          </svg>
        </button>
        <button
          v-if="state === 'ready' && hasMannequin"
          ref="poseButton"
          type="button"
          class="model-preview-mannequin-button"
          aria-label="模特显示"
          :title="hasPose ? (mannequinVisible ? '隐藏模特（右键切换姿势）' : '显示模特（右键切换姿势）') : (mannequinVisible ? '隐藏模特' : '显示模特')"
          :aria-pressed="mannequinVisible"
          @pointerdown.stop
          @click.stop="toggleMannequin"
          @contextmenu.stop.prevent="togglePosePanel"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="4.5" r="2" />
            <path d="M5 9l4 2h6l4-2M10 11v4l-2 6m6-10v4l2 6" />
            <path v-if="!mannequinVisible" class="mannequin-off-slash" d="M3 3l18 18" />
          </svg>
        </button>
        <button
          v-if="state === 'ready'"
          ref="lightingButton"
          type="button"
          class="model-preview-lighting-button"
          :style="{ top: `${lightingTop}px` }"
          :title="`打光：${lightingLabel}（左键切换，右键调节）`"
          :aria-label="`打光：${lightingLabel}`"
          :aria-expanded="lightingPanelOpen"
          @pointerdown.stop
          @click.stop="cycleLighting"
          @contextmenu.stop.prevent="toggleLightingPanel"
        >{{ lightingLabel }}</button>
        <slot v-if="state === 'ready'" name="viewport-actions" />
        <div v-if="state !== 'ready'" class="model-preview-placeholder">
          <LoadingAnimation v-if="state === 'loading'" class="model-preview-loading-animation" />
          <strong>{{ state === 'error' ? '暂时无法显示' : '3D 模型预览' }}</strong>
          <p v-if="message">{{ message }}</p>
          <button type="button" :disabled="state === 'loading'" @pointerdown.stop @click="loadPreview">{{ state === 'loading' ? '加载中…' : state === 'error' ? '重新尝试' : '加载模型' }}</button>
        </div>
      </div>
      <div v-if="state === 'ready' && warnings.length" class="unity-controls">
        <span :title="warnings.join('\n')">材质提示</span>
      </div>
    </section>
  </Teleport>
  <Teleport to="body">
    <div
      v-if="lightingPanelOpen"
      ref="lightingPanel"
      class="sm-panel"
      :style="{ left: `${lightingPanelLeft}px`, top: `${lightingPanelTop}px`, zIndex: panelZ.lighting }"
      role="dialog"
      aria-label="打光调节"
      @pointerdown.stop="bringToFront('lighting')"
      @wheel.stop
      @contextmenu.prevent
    >
      <div class="sm-panel-head" @pointerdown="startPanelDrag">
        <span class="sm-panel-title">打光调节</span>
        <span class="sm-panel-x" title="关闭" @click="closeLightingPanel">✕</span>
      </div>
      <div v-for="field in lightingDraft" :key="field.key" class="sm-row">
        <span class="sm-k">{{ field.label }}</span>
        <input
          class="sm-range"
          type="range"
          :min="field.min"
          :max="field.max"
          :step="field.step"
          :value="field.value"
          @input="setLightDraft(field.key, $event.target.value)"
        />
        <button type="button" class="sm-step" @click="setLightDraft(field.key, field.value - field.step)">−</button>
        <input
          class="sm-num"
          type="text"
          inputmode="decimal"
          :aria-label="`${field.label}数值`"
          :value="toPercentValue(field.value)"
          @change="commitLightPercent(field.key, $event)"
          @keydown.enter.prevent="$event.target.blur()"
          @pointerdown.stop
        />
        <span class="sm-unit">%</span>
        <button type="button" class="sm-step" @click="setLightDraft(field.key, field.value + field.step)">+</button>
        <button type="button" class="sm-reset" :title="`重置${field.label}`" @click="resetLightField(field.key)">↺</button>
      </div>
      <div class="sm-foot">
        <button type="button" class="sm-btn" @click="resetLightTune">重置</button>
        <button type="button" class="sm-btn sm-primary" @click="applyLightTune">应用</button>
      </div>
    </div>
  </Teleport>
  <Teleport to="body">
    <div
      v-if="posePanelOpen"
      ref="posePanel"
      class="sm-panel sm-pose-panel"
      :style="{ left: `${posePanelLeft}px`, top: `${posePanelTop}px`, zIndex: panelZ.pose }"
      role="dialog"
      aria-label="姿势切换"
      @pointerdown.stop="bringToFront('pose')"
      @wheel.stop
      @contextmenu.prevent
    >
      <div class="sm-panel-head" @pointerdown="startPoseDrag">
        <span class="sm-panel-title">姿势切换</span>
        <span class="sm-panel-x" title="关闭" @click="closePosePanel">✕</span>
      </div>
      <div v-if="poseCatalogLoading" class="sm-pose-tip">正在读取姿势列表…</div>
      <div v-else-if="poseCatalogError" class="sm-pose-tip is-error">{{ poseCatalogError }}</div>
      <div v-else class="sm-pose-body">
        <div class="sm-pose-caption">
          <span class="sm-pose-name">{{ selectedPoseLabel }}</span>
          <small v-if="selectedPoseId">{{ poseCatalog.find((pose) => pose.id === selectedPoseId)?.sourceLabel }}</small>
        </div>
        <div v-if="poseShortcutEdit >= 0" class="sm-pose-shortcut-editor">
          <span>快捷键 {{ poseShortcutEdit + 1 }}</span>
          <input
            v-model="poseShortcutDraft"
            type="text"
            inputmode="numeric"
            aria-label="快捷键姿势序号"
            placeholder="序号"
            @keydown.enter.prevent="savePoseShortcutEdit"
            @keydown.esc.prevent="poseShortcutEdit = -1"
          />
          <button type="button" @click="savePoseShortcutEdit">确定</button>
          <button type="button" class="is-plain" @click="poseShortcutEdit = -1">取消</button>
        </div>
        <div v-else class="sm-pose-shortcut-row">
          <button
            v-for="(index, slot) in poseShortcuts"
            :key="slot"
            type="button"
            class="sm-pose-shortcut"
            :class="{ 'is-empty': !index }"
            :title="`快捷键 ${slot + 1}：${shortcutPoseLabel(index)}（左键切换，右键设置序号）`"
            @click="usePoseShortcut(slot)"
            @contextmenu.prevent="beginPoseShortcutEdit(slot)"
          >{{ index || "—" }}</button>
        </div>
        <div class="sm-pose-footer">
          <button type="button" class="sm-pose-reset" title="重置为默认姿势并恢复相机" @click="resetPose">重置</button>
          <div class="sm-pose-nav">
            <button type="button" class="sm-pose-arrow" title="上一个姿势" @click="stepPose(-1)">◀</button>
            <input
              class="sm-pose-number"
              type="text"
              inputmode="numeric"
              aria-label="姿势序号"
              :value="selectedPoseIndex + 1"
              @change="commitPoseNumber"
              @keydown.enter.prevent="$event.target.blur()"
            />
            <span class="sm-pose-total">/ {{ poseTotal }}</span>
            <button type="button" class="sm-pose-arrow" title="下一个姿势" @click="stepPose(1)">▶</button>
          </div>
        </div>
      </div>
    </div>
  </Teleport>
  <Teleport to="body">
    <div
      v-if="backgroundPanelOpen"
      ref="backgroundPanel"
      class="sm-panel sm-bg-panel"
      :style="{ left: `${backgroundPanelLeft}px`, top: `${backgroundPanelTop}px`, zIndex: panelZ.background }"
      role="dialog"
      aria-label="背景调色"
      @pointerdown.stop="bringToFront('background')"
      @wheel.stop
      @contextmenu.prevent
    >
      <div class="sm-panel-head bg-head" @pointerdown="startBackgroundDrag">
        <span class="sm-panel-title">背景颜色</span>
        <div class="bg-tools">
          <span class="bg-swatch" :style="{ background: colorHex }" title="当前颜色"></span>
          <button type="button" class="sm-reset" title="恢复白色背景" @click="resetBackgroundColor">↺</button>
          <button type="button" class="bg-tool" title="屏幕取色" @click="pickBackgroundColor">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="m14 4 6 6M12.5 6.5l2 2M4 20l3.2-.5L18 8.7a1.4 1.4 0 0 0 0-2l-1.7-1.7a1.4 1.4 0 0 0-2 0L4.5 16.8 4 20Z" />
            </svg>
          </button>
          <span class="sm-panel-x" title="关闭" role="button" @pointerdown.stop @click="closeBackgroundPanel">✕</span>
        </div>
      </div>
      <div class="bg-body">
        <div class="bg-left">
          <div class="bg-modes">
            <button
              v-for="mode in colorModes"
              :key="mode"
              type="button"
              class="bg-mode"
              :class="{ 'is-active': colorMode === mode }"
              @click="setColorMode(mode)"
            >
              <span class="bg-radio"></span>
              <span>{{ mode }}</span>
            </button>
          </div>
        </div>
        <div class="bg-main">
          <div class="bg-plane-wrap">
            <canvas
              ref="colorPlane"
              class="bg-plane"
              @pointerdown="startColorPlane"
              @pointermove="moveColorPlane"
              @pointerup="endColorPlane"
              @pointercancel="endColorPlane"
            ></canvas>
            <span class="bg-plane-dot" :style="colorPlaneMarker"></span>
          </div>
          <div class="bg-meta">
            <span>{{ colorMode }}</span>
            <strong>{{ colorBarValue }}</strong>
            <span>{{ colorHex.toUpperCase() }}</span>
          </div>
        </div>
        <div
          class="bg-bar-wrap"
          :style="{ background: colorBarBackground }"
          @pointerdown="startColorBar"
          @pointermove="moveColorBar"
          @pointerup="endColorBar"
          @pointercancel="endColorBar"
        >
          <span class="bg-bar-marker" :style="{ top: `${colorBarPercent}%` }"></span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.unity-viewport { position: relative; overflow: hidden; touch-action: none; outline-offset: -2px; }
.unity-viewport img { position: absolute; width: 100%; height: 100%; object-fit: fill; user-select: none; pointer-events: none; }
.collapse-arrows { stroke-width: 2.4; }
.mannequin-off-slash { filter: drop-shadow(0 0 1px rgb(247 251 255 / 90%)); }
.unity-viewport .model-preview-placeholder p { max-height: 7em; overflow: auto; overflow-wrap: anywhere; white-space: pre-wrap; }
.unity-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px; font-size: 11px; }
.unity-controls span { color: #546170; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sm-panel.sm-pose-panel { width: 232px; min-height: 131px; padding: 12px 12px 11px; }
.sm-pose-panel .sm-panel-head { margin-bottom: 0; }
.sm-pose-tip { padding: 8px 10px; font-size: 11px; color: #65717e; line-height: 1.6; }
.sm-pose-tip.is-error { color: #b44a4a; }
.sm-pose-body { padding: 0; }
.sm-pose-shortcut-row { display: flex; align-items: center; justify-content: center; gap: 7px; }
.sm-pose-shortcut {
  display: grid; place-items: center;
  width: 30px; min-width: 30px; height: 30px; min-height: 30px; padding: 0;
  border: 1px solid rgb(255 255 255 / 60%); border-radius: 8px;
  color: #172f3e; background: rgb(247 251 255 / 52%);
  box-shadow: 0 2px 7px rgb(22 38 48 / 18%); backdrop-filter: blur(10px);
  font: inherit; font-size: 11px; font-weight: 600; font-variant-numeric: tabular-nums; line-height: 1;
  cursor: pointer; transition: transform .16s ease, background .16s ease, box-shadow .16s ease;
}
.sm-pose-shortcut:hover { transform: translateY(-1px); background: rgb(247 251 255 / 72%); box-shadow: 0 3px 9px rgb(22 38 48 / 22%); }
.sm-pose-shortcut:active { transform: translateY(0) scale(.96); }
.sm-pose-shortcut.is-empty { color: #8f9aa5; }
.sm-pose-caption {
  margin-top: -14px; margin-bottom: 10px; display: flex; align-items: baseline; justify-content: center; gap: 5px; min-height: 14px;
  font-size: 11px; color: #303842; overflow: hidden; white-space: nowrap;
}
.sm-pose-caption span { overflow: hidden; text-overflow: ellipsis; }
.sm-pose-caption small { color: #84909c; font-size: 9px; flex: none; }
.sm-pose-footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 14px; }
.sm-pose-nav { display: flex; align-items: center; gap: 5px; }
.sm-pose-arrow {
  width: 32px; min-width: 32px; height: 34px; padding: 0;
  border: 1px solid rgb(255 255 255 / 60%); border-radius: 9px; background: rgb(247 251 255 / 52%); box-shadow: 0 2px 7px rgb(22 38 48 / 18%);
  color: #303842; font: inherit; font-size: 10px; line-height: 1; cursor: pointer;
}
.sm-pose-arrow:hover, .sm-pose-reset:hover { background: rgb(63 94 125 / 10%); }
.sm-pose-number {
  width: 42px; height: 34px; border: 1px solid rgb(255 255 255 / 60%); border-radius: 9px; box-shadow: 0 2px 7px rgb(22 38 48 / 18%);
  text-align: center; font: inherit; font-size: 12px; font-variant-numeric: tabular-nums;
  color: #1f2830; background: #fff; padding: 0 2px;
}
.sm-pose-total { font-size: 10px; color: #65717e; white-space: nowrap; }
.sm-pose-reset {
  height: 34px; padding: 0 12px; border: 1px solid rgb(255 255 255 / 60%); border-radius: 9px; box-shadow: 0 2px 7px rgb(22 38 48 / 18%);
  background: rgb(247 251 255 / 52%); color: #303842; font: inherit; font-size: 12px;
  line-height: 1; cursor: pointer;
}
.sm-pose-shortcut-editor {
  display: flex; align-items: center; justify-content: center; gap: 4px; height: 36px;
  font-size: 10px; color: #55616e;
}
.sm-pose-shortcut-editor span { white-space: nowrap; }
.sm-pose-shortcut-editor input {
  width: 36px; height: 28px; border: 1px solid rgb(63 94 125 / 22%); border-radius: 6px;
  text-align: center; font: inherit; font-size: 10px; color: #1f2830; background: #fff; padding: 0 2px;
}
.sm-pose-shortcut-editor button {
  height: 28px; padding: 0 8px; border: 1px solid rgb(63 94 125 / 20%); border-radius: 6px;
  background: rgb(63 94 125 / 8%); color: #303842; font: inherit; font-size: 10px; cursor: pointer;
}
.sm-pose-shortcut-editor button.is-plain { background: transparent; color: #6f7b87; }
.sm-panel.sm-bg-panel { width: 180px; padding: 7px 8px 7px; border-radius: 10px; }
.sm-bg-panel .sm-panel-head { margin-bottom: 2px; }
.sm-bg-panel .sm-panel-title { font-size: 11.5px; letter-spacing: .2px; }
.bg-head { min-height: 16px; }
.bg-tools { display: flex; align-items: center; gap: 3px; }
.bg-swatch {
  width: 15px; height: 15px; border: 1px solid rgb(63 94 125 / 28%); border-radius: 3px;
  box-shadow: inset 0 0 0 1px rgb(255 255 255 / 45%);
}
.bg-tool {
  display: grid; place-items: center; width: 18px; height: 18px; padding: 0;
  border: 1px solid transparent; border-radius: 4px; color: #5f7487; background: transparent; cursor: pointer;
}
.bg-tool:hover { border-color: #d5e3ee; background: #f1f7fc; }
.bg-tool svg { width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.bg-body { display: grid; grid-template-columns: 26px minmax(0, 1fr) 12px; gap: 2px; align-items: stretch; }
.bg-left { display: flex; min-height: 0; flex-direction: column; }
.bg-modes { display: flex; flex: 1; flex-direction: column; justify-content: space-between; }
.bg-mode {
  display: flex; align-items: center; gap: 4px; height: 15px; padding: 0 1px;
  border: 0; color: #53697b; background: transparent; font: inherit; font-size: 9px;
  line-height: 1; text-align: left; cursor: pointer;
}
.bg-mode:hover { color: #203d54; }
.bg-mode.is-active { color: #17364d; font-weight: 700; }
.bg-radio {
  width: 8px; height: 8px; flex: none; border: 1px solid #9eb2c1; border-radius: 50%; background: #fff;
  box-shadow: inset 0 0 0 1px rgb(255 255 255 / 65%);
}
.bg-mode.is-active .bg-radio { border-color: #31536f; background: #31536f; box-shadow: inset 0 0 0 2px #f7fbfe; }
.bg-main { display: flex; min-width: 0; flex-direction: column; }
.bg-plane-wrap { position: relative; width: 100%; aspect-ratio: 1; }
.bg-plane {
  display: block; width: 100%; height: 100%; border: 1px solid rgb(63 94 125 / 24%); border-radius: 3px;
  cursor: crosshair; touch-action: none;
}
.bg-plane-dot {
  position: absolute; width: 8px; height: 8px; border: 1.4px solid #fff; border-radius: 50%;
  box-shadow: 0 0 0 1px #25333d, 0 1px 3px rgb(0 0 0 / 22%);
  transform: translate(-50%, -50%); pointer-events: none;
}
.bg-meta {
  display: flex; align-items: center; justify-content: space-between; height: 12px; margin-top: 2px;
  color: #718798; font-size: 8px; font-variant-numeric: tabular-nums; white-space: nowrap;
}
.bg-meta strong { color: #31485c; font-size: 9px; font-weight: 600; }
.bg-meta span:last-child { margin-left: 2px; overflow: hidden; text-overflow: ellipsis; }
.bg-bar-wrap {
  position: relative; align-self: stretch; margin-bottom: 14px; border: 1px solid rgb(63 94 125 / 20%); border-radius: 3px;
  cursor: pointer; touch-action: none; box-shadow: inset 0 0 0 1px rgb(255 255 255 / 20%);
}
.bg-bar-marker {
  position: absolute; left: -3px; width: 0; height: 0; border-top: 3px solid transparent;
  border-bottom: 3px solid transparent; border-right: 4px solid #25333d; transform: translateY(-50%);
  filter: drop-shadow(0 1px 1px rgb(255 255 255 / 65%)); pointer-events: none;
}
</style>
