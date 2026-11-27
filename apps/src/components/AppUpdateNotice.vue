<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { connectAppUpdates, useAppUpdate } from "../appUpdate";

const { state, message, download, install, ignore } = useAppUpdate();
const dismissed = ref("");
const noticeKey = computed(() => `${state.version}:${state.promptId}:${state.status}`);
const visible = computed(() => state.enabled && state.prompt && ["available", "downloading", "downloaded", "installing"].includes(state.status) && dismissed.value !== noticeKey.value);
const dialogVisible = computed(() => visible.value && state.status === "available");
const dialog = ref(null);
const ignoring = ref(false);
const releaseNotes = computed(() => {
  // GitHub feeds contain HTML. Parse in an inert template and display only text;
  // scripts, remote images and links never enter the live document.
  const template = document.createElement("template");
  template.innerHTML = (state.releaseNotes || "")
    .replace(/<br\s*\/?\s*>/gi, "\n")
    .replace(/<\/(?:p|div|h[1-6]|li|ul|ol|pre|blockquote)>/gi, "$&\n")
    .replace(/<li(?:\s[^>]*)?>/gi, "• ");
  template.content.querySelectorAll("script,style,iframe,object,embed,template").forEach(node => node.remove());
  return template.content.textContent.replace(/\n[ \t]*\n(?:[ \t]*\n)+/g, "\n\n").trim() || "此版本未提供更新说明。";
});
let previousFocus;
watch(dialogVisible, async (open) => {
  if (open) {
    previousFocus = document.activeElement;
    await nextTick();
    dialog.value?.focus();
  } else if (previousFocus?.isConnected) {
    previousFocus.focus();
  }
});
function dismiss() { if (!ignoring.value) dismissed.value = noticeKey.value; }
async function ignoreVersion() {
  ignoring.value = true;
  try { await ignore(); } finally { ignoring.value = false; }
}
function onDialogKeydown(event) {
  if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); dismiss(); }
  if (event.key !== "Tab") return;
  const buttons = [...dialog.value.querySelectorAll("button:not(:disabled)")];
  const first = buttons[0], last = buttons.at(-1);
  if (!first) { event.preventDefault(); return; }
  if (event.shiftKey && [dialog.value, first].includes(document.activeElement)) {
    event.preventDefault(); last.focus();
  } else if (!event.shiftKey && [dialog.value, last].includes(document.activeElement)) {
    event.preventDefault(); first.focus();
  }
}
let disconnect;
onMounted(() => { disconnect = connectAppUpdates(); });
onBeforeUnmount(() => disconnect?.());
</script>

<template>
  <Teleport to="body">
    <div v-if="dialogVisible" class="prompt-backdrop app-update-backdrop" @click.self="dismiss">
      <section ref="dialog" class="prompt-panel app-update-dialog" role="dialog" aria-modal="true" aria-labelledby="app-update-title" tabindex="-1" @keydown="onDialogKeydown">
        <header class="app-update-notice-head">
          <div>
            <h2 id="app-update-title">发现新版本 {{ state.version }}</h2>
            <p class="app-update-current">当前版本 {{ state.currentVersion }}</p>
          </div>
          <button type="button" class="app-update-dismiss" aria-label="稍后处理更新" :disabled="ignoring" @click="dismiss">×</button>
        </header>
        <div class="app-update-release-notes">
          <h3>更新内容</h3>
          <p>{{ releaseNotes }}</p>
        </div>
        <p v-if="state.error" class="app-update-error" role="alert">{{ state.error }}</p>
        <footer class="app-update-actions">
          <button type="button" :disabled="ignoring" @click="ignoreVersion">{{ ignoring ? '保存中…' : '不再提示此版本' }}</button>
          <button type="button" class="primary" :disabled="ignoring" @click="download">更新</button>
        </footer>
      </section>
    </div>
    <aside v-else-if="visible" class="app-update-notice" aria-label="应用更新" aria-live="polite">
      <div class="app-update-notice-head">
        <strong>应用更新</strong>
        <button v-if="state.status !== 'installing'" type="button" class="app-update-dismiss" aria-label="稍后处理更新" @click="dismissed = noticeKey">×</button>
      </div>
      <p :class="{ 'app-update-error': state.error }">{{ message }}</p>
      <progress v-if="state.status === 'downloading'" :value="state.percent" max="100" aria-label="更新下载进度"></progress>
      <div class="app-update-actions">
        <button v-if="state.status === 'downloaded'" type="button" class="primary" @click="install">重启更新</button>
      </div>
    </aside>
  </Teleport>
</template>
