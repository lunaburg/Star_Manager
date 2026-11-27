<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";

const { ctx } = defineProps({ ctx: { type: Object, required: true } });
const search = ref("");
const category = ref("all");
const loading = ref(false);
const togglingId = ref("");
const error = ref("");
const actionError = ref("");
const actionNotice = ref("");
let feedbackTimer = 0;
const scanned = ref(false);
const items = ref([]);
const selectedId = ref("");
const bepinexPath = ref("");
const summary = ref({ total: 0, plugins: 0, patchers: 0, core: 0, metadata_errors: 0, duplicates: 0, described: 0, with_dependencies: 0 });

const selected = computed(() => items.value.find((item) => item.id === selectedId.value) || null);
const orderedItems = computed(() => {
  const groups = [];
  const duplicateGroups = new Map();
  for (const item of items.value) {
    if (item.status !== "duplicate" || !item.plugin_guid) {
      groups.push([item]);
      continue;
    }

    const guid = item.plugin_guid.toLowerCase();
    let group = duplicateGroups.get(guid);
    if (!group) {
      group = [];
      duplicateGroups.set(guid, group);
      groups.push(group);
    }
    group.push(item);
  }
  return groups.flat();
});
const filteredItems = computed(() => {
  const needle = search.value.trim().toLowerCase();
  return orderedItems.value.filter((item) => (
    (category.value === "all" || item.category === category.value)
    && (!needle || [item.name, item.plugin_guid, item.assembly_name, item.relative_path].some((value) => String(value || "").toLowerCase().includes(needle)))
  ));
});
const enabledCount = computed(() => items.value.filter((item) => item.enabled !== false).length);
const disabledCount = computed(() => items.value.filter((item) => item.enabled === false).length);
const categoryLabel = (value) => ({ plugin: "插件", patcher: "Patcher", core: "核心" }[value] || value);
const displayVersion = (item) => item.plugin_version || item.assembly_version || "—";

function statusLabel(item) {
  if (item.enabled === false) return "已禁用";
  return "已启用";
}

function statusTone(item) {
  return item.enabled === false ? "disabled" : "ok";
}

function diagnosticLabel(item) {
  if (item.status === "duplicate") return "GUID 重复";
  if (item.metadata_status === "error") return "解析失败";
  return "";
}

async function scanPlugins(forceRefresh = false) {
  if (!ctx.paths.gameDir || loading.value) return;
  loading.value = true;
  error.value = "";
  try {
    const query = new URLSearchParams({ game_dir: ctx.paths.gameDir, limit: "1000" });
    if (forceRefresh === true) query.set("refresh", "1");
    const result = await window.desktopApi.backendRequest(`/plugins?${query.toString()}`);
    if (!result?.ok) throw new Error(result?.error || "插件扫描失败");
    const data = result.data || {};
    items.value = data.items || [];
    summary.value = { ...summary.value, ...(data.summary || {}) };
    bepinexPath.value = data.bepinex_path || `${ctx.paths.gameDir}\\BepInEx`;
    scanned.value = true;
    if (!items.value.some((item) => item.id === selectedId.value)) selectedId.value = items.value[0]?.id || "";
  } catch (scanError) {
    error.value = scanError?.message || String(scanError);
    items.value = [];
  } finally {
    loading.value = false;
  }
}

function togglePlugin(item) {
  if (!item || togglingId.value) return;
  applyPluginToggle(item);
}

function showActionFeedback({ error = "", notice = "" }) {
  window.clearTimeout(feedbackTimer);
  actionError.value = error;
  actionNotice.value = notice;
  feedbackTimer = window.setTimeout(() => {
    actionError.value = "";
    actionNotice.value = "";
  }, error ? 6000 : 4500);
}

async function applyPluginToggle(item) {
  const enabled = item.enabled === false;
  const action = enabled ? "启用" : "禁用";
  togglingId.value = item.id;
  window.clearTimeout(feedbackTimer);
  actionError.value = "";
  actionNotice.value = "";
  try {
    const result = await window.desktopApi.backendRequest("/plugins/toggle", {
      method: "POST",
      body: { game_dir: ctx.paths.gameDir, relative_path: item.relative_path, enabled },
    });
    if (!result?.ok) throw new Error(result?.error || `${action}插件失败`);
    const data = result.data || {};
    item.enabled = typeof data.enabled === "boolean" ? data.enabled : enabled;
    if (data.relative_path) item.relative_path = data.relative_path;
    showActionFeedback({ notice: `“${item.name}”已${action}。请重启游戏后使状态生效。` });
  } catch (toggleError) {
    showActionFeedback({ error: toggleError?.message || String(toggleError) });
  } finally {
    togglingId.value = "";
  }
}

async function openBepinexDirectory() {
  if (bepinexPath.value && window.desktopApi?.openDirectory) await window.desktopApi.openDirectory(bepinexPath.value);
}

async function revealPluginFile(item) {
  if (!ctx.paths.gameDir || !item?.relative_path) return;
  const gameDir = String(ctx.paths.gameDir).replace(/[\\/]+$/, "");
  const relativePath = String(item.relative_path).replaceAll("/", "\\");
  try {
    const result = await window.desktopApi?.showItemInFolder?.(`${gameDir}\\${relativePath}`);
    if (!result?.ok) showActionFeedback({ error: result?.error || "无法在资源管理器中定位插件文件" });
  } catch (revealError) {
    showActionFeedback({ error: revealError?.message || String(revealError) });
  }
}

watch(() => ctx.paths.gameDir, () => {
  window.clearTimeout(feedbackTimer);
  scanned.value = false;
  selectedId.value = "";
  items.value = [];
  actionError.value = "";
  actionNotice.value = "";
  if (ctx.paths.gameDir) scanPlugins();
});

onMounted(() => { if (ctx.paths.gameDir) scanPlugins(); });
onUnmounted(() => window.clearTimeout(feedbackTimer));
</script>

<template>
  <section class="view plugin-view">
    <section class="panel plugin-page">
      <div class="module-head plugin-head"><h1>插件管理</h1></div>
      <div class="toolbar plugin-toolbar">
        <input v-model="search" class="search" type="search" placeholder="搜索插件名称 / GUID / DLL">
        <button type="button" :disabled="!scanned" @click="openBepinexDirectory">打开 BepInEx 目录</button>
      </div>
      <div v-if="error" class="plugin-error"><strong>无法读取插件</strong><span>{{ error }}</span><button type="button" @click="scanPlugins">重试</button></div>
      <div class="plugin-browser">
        <div class="plugin-list-head"><span>插件</span><span>版本</span><span>类型</span><span>状态</span></div>
        <div v-if="loading" class="plugin-empty"><div class="plugin-scan-loader"><i></i><i></i><i></i></div><strong>正在分析 BepInEx</strong><p>读取程序集和 BepInEx attribute，不会执行 DLL 中的代码。</p></div>
        <div v-else-if="!scanned || filteredItems.length === 0" class="plugin-empty"><strong>{{ !ctx.paths.gameDir ? "先选择 HS2 游戏目录" : (scanned ? "没有匹配的插件" : "准备扫描 BepInEx") }}</strong><p>{{ scanned ? "尝试清除搜索词或切换插件分类。" : "扫描后将显示 Plugins、patchers 与 core 中的 DLL。" }}</p></div>
        <div v-else class="plugin-list" role="listbox">
          <div v-for="item in filteredItems" :key="item.id" class="plugin-row" role="option" tabindex="0" :aria-selected="selectedId === item.id" :class="{ active: selectedId === item.id, disabled: item.enabled === false }" @click="selectedId = item.id" @keydown.enter="selectedId = item.id" @keydown.space.prevent="selectedId = item.id">
            <span class="plugin-name-cell"><b>{{ item.name }}</b><small>{{ item.plugin_guid || item.assembly_name || item.relative_path }}</small></span>
            <code>{{ displayVersion(item) }}</code><span>{{ categoryLabel(item.category) }}</span><span class="plugin-status-cell"><span v-if="diagnosticLabel(item)" class="plugin-diagnostic-badge">{{ diagnosticLabel(item) }}</span><button type="button" class="plugin-status-button" :class="statusTone(item)" :disabled="togglingId === item.id" @click.stop="togglePlugin(item)">{{ togglingId === item.id ? "处理中…" : statusLabel(item) }}</button></span>
          </div>
        </div>
        <aside class="plugin-detail-placeholder">
          <template v-if="selected">
            <span class="plugin-detail-index">{{ String(orderedItems.indexOf(selected) + 1).padStart(2, "0") }}</span>
            <div class="plugin-detail-title">
              <strong>{{ selected.name }}</strong>
              <div class="plugin-detail-path-control">
                <p>{{ selected.relative_path }}</p>
                <button type="button" class="plugin-reveal-button" aria-label="在资源管理器中显示插件文件" title="在资源管理器中显示插件文件" :disabled="togglingId === selected.id" @click="revealPluginFile(selected)">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 7.5A1.5 1.5 0 0 1 5 6h4.2l2 2H19a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z"/><path d="M3.8 10h16.4"/></svg>
                </button>
              </div>
            </div>
            <section class="plugin-description"><span>{{ selected.description_source === "assembly" ? "DLL 自带说明" : (selected.description_source === "catalog" ? "已知插件" : "功能识别") }}</span><p>{{ selected.description }}</p></section>
            <dl><div><dt>PLUGIN GUID</dt><dd>{{ selected.plugin_guid || "非 BepInEx 插件入口" }}</dd></div><div><dt>PLUGIN VERSION</dt><dd>{{ selected.plugin_version || "—" }}</dd></div></dl>
            <section class="plugin-detail-section"><h3>依赖</h3><p v-if="!selected.dependencies?.length">未声明 BepInEx 依赖</p><ul v-else><li v-for="dependency in selected.dependencies" :key="`${dependency.guid}-${dependency.minimum_version}`"><code>{{ dependency.guid }}</code><span>{{ dependency.minimum_version ? `≥ ${dependency.minimum_version}` : "任意版本" }}</span></li></ul></section>
            <section v-if="selected.processes?.length" class="plugin-detail-section"><h3>适用进程</h3><div class="plugin-process-tags"><code v-for="process in selected.processes" :key="process">{{ process }}</code></div></section>
            <section v-if="selected.metadata_error" class="plugin-detail-section danger-note"><h3>解析诊断</h3><p>{{ selected.metadata_error }}</p></section>
          </template>
          <template v-else><span class="plugin-detail-index">00</span><div><strong>插件详情</strong><p>选择一个插件后查看版本、文件和依赖关系。</p></div></template>
        </aside>
      </div>
      <footer v-if="scanned" class="plugin-result-footer"><span>显示 {{ filteredItems.length }} / {{ summary.total }} 个程序集</span><span>启用 {{ enabledCount }} · 禁用 {{ disabledCount }} · Core {{ summary.core }} · Metadata errors {{ summary.metadata_errors }} · Duplicate GUID {{ summary.duplicates }}</span></footer>
    </section>
    <Teleport to="body">
      <Transition name="plugin-toast">
        <div v-if="actionError || actionNotice" class="plugin-action-feedback" :class="actionError ? 'plugin-action-feedback--error' : 'plugin-action-feedback--success'" :role="actionError ? 'alert' : 'status'">
          <strong v-if="actionError">状态修改失败</strong><span>{{ actionError || actionNotice }}</span>
        </div>
      </Transition>
    </Teleport>
  </section>
</template>
