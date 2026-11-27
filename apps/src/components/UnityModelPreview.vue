<script setup>
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from "vue";
import LoadingAnimation from "./LoadingAnimation.vue";

const props = defineProps({ itemId: { type: [Number, String], required: true }, autoLoad: Boolean });
const emit = defineEmits(["ready-change"]);
const viewport = ref(null);
const state = ref("idle");
const message = ref("");
const image = ref("");
const expanded = ref(false);
const background = ref("white");
const backgroundActionLabel = computed(() => background.value === "white" ? "切换为黑色背景" : "切换为浅灰背景");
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
    mannequinVisible.value = response.report?.mannequinVisible === true;
    return response;
  });
  queue = work.catch(() => {});
  return work;
}

function fail(error, current = generation) {
  if (current !== generation || !active) return;
  state.value = "error";
  message.value = error instanceof Error ? error.message : String(error);
  emit("ready-change", false);
  const closing = clientId;
  clientId = "";
  sessionId = "";
  if (closing) void window.desktopApi.closeUnityPreview(closing).catch(() => {});
}

async function pollReady(current) {
  try {
    const result = await command("background", { background: background.value, waitForReady: true });
    if (current !== generation) return;
    if (!result.ready) {
      pollTimer = setTimeout(() => pollReady(current), 150);
      return;
    }
    state.value = "ready";
    emit("ready-change", true);
  } catch (error) { fail(error, current); }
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
  mannequinVisible.value = false;
  clientId = crypto.randomUUID();
  try {
    const result = await window.desktopApi.openUnityPreview(clientId, props.itemId);
    if (current !== generation) return;
    sessionId = result.sessionId;
    warnings.value = result.warnings || [];
    message.value = "正在加载材质…";
    await pollReady(current);
  } catch (error) { fail(error, current); }
}

function stop() {
  generation++;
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
  try { await command(action, values); } catch (error) { fail(error, current); }
}
function toggleBackground() {
  background.value = background.value === "white" ? "black" : "white";
  void change("background", { background: background.value });
}
function setExpanded(value) {
  expanded.value = value;
  document.body.classList.toggle("model-preview-expanded", value);
  nextTick(refresh);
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
  stop();
  setExpanded(false);
  state.value = "idle";
  if (props.autoLoad && active) void loadPreview();
});
watch(viewport, (host) => {
  resizeObserver?.disconnect();
  if (!host) return;
  resizeObserver = new ResizeObserver(() => {
    clearTimeout(resizeTimer);
    if (state.value === "ready") resizeTimer = setTimeout(refresh, 100);
  });
  resizeObserver.observe(host);
});
function startPreview() {
  if (!active || state.value !== "idle") return;
  if (props.autoLoad || wasLoaded) void loadPreview();
  else void window.desktopApi?.prewarmUnityPreview?.().catch(() => {});
}
onActivated(() => { active = true; startPreview(); });
nextTick(startPreview);
onDeactivated(() => { active = false; stop(); state.value = "idle"; setExpanded(false); });
onBeforeUnmount(() => { active = false; stop(); setExpanded(false); resizeObserver?.disconnect(); });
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
          type="button"
          class="model-preview-background-button"
          :aria-label="backgroundActionLabel"
          :title="backgroundActionLabel"
          @pointerdown.stop
          @click.stop="toggleBackground"
        >
          <svg v-if="background === 'white'" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M20.9 13.35A9 9 0 0 1 10.65 3.1 9 9 0 1 0 20.9 13.35Z" />
          </svg>
          <svg v-else viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2m0 16v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42" />
          </svg>
        </button>
        <button
          v-if="state === 'ready' && hasMannequin"
          type="button"
          class="model-preview-mannequin-button"
          aria-label="模特显示"
          :title="mannequinVisible ? '隐藏模特' : '显示模特'"
          :aria-pressed="mannequinVisible"
          @pointerdown.stop
          @click.stop="change('mannequin', { enabled: !mannequinVisible })"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="4.5" r="2" />
            <path d="M5 9l4 2h6l4-2M10 11v4l-2 6m6-10v4l2 6" />
            <path v-if="!mannequinVisible" class="mannequin-off-slash" d="M3 3l18 18" />
          </svg>
        </button>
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
</template>

<style scoped>
.unity-viewport { position: relative; overflow: hidden; touch-action: none; outline-offset: -2px; }
.unity-viewport img { position: absolute; width: 100%; height: 100%; object-fit: fill; user-select: none; pointer-events: none; }
.collapse-arrows { stroke-width: 2.4; }
.mannequin-off-slash { filter: drop-shadow(0 0 1px rgb(247 251 255 / 90%)); }
.unity-viewport .model-preview-placeholder p { max-height: 7em; overflow: auto; overflow-wrap: anywhere; white-space: pre-wrap; }
.unity-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px; font-size: 11px; }
.unity-controls span { color: #546170; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
