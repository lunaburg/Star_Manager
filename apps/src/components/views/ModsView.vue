<script setup>
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from "vue";
import ModelPreview from "../ModelPreview.vue";
import LazyThumbnail from "../LazyThumbnail.vue";
import LoadingAnimation from "../LoadingAnimation.vue";
import VirtualItemGrid from "../VirtualItemGrid.vue";
import assemblyDisconnectedLoadingAnimation from "../../assets/assembly-disconnected-loading.json";

const { ctx } = defineProps({
  ctx: { type: Object, required: true }
});

const selectedModTypes = computed(() => {
  const labels = { uncensor: "解码模组", shader: "着色器模组", studio: "工作室模组", normal: "普通模组" };
  const types = ctx.selectedMod?.raw?.mod_types;
  return Array.isArray(types) ? types.map((type) => labels[type]).filter(Boolean) : [];
});
const selectedModHasUncensors = computed(() => ctx.selectedMod?.raw?.mod_types?.includes("uncensor"));
const uncensorRoleLabels = { body: "身体解码", penis: "阴茎解码", balls: "睾丸解码" };

const modelPreview = ref(null);
const modelPreviewReady = ref(false);
const isPoseModItem = computed(() => ctx.isPoseModItem(ctx.selectedItem));
const thumbnailChoiceOpen = ref(false);
const thumbnailChoiceBusy = ref(false);
const thumbnailChoiceError = ref("");
const thumbnailCaptureDisabled = computed(() => (
  !modelPreviewReady.value || ctx.isBusy || thumbnailChoiceBusy.value || ctx.repairingThumbnailItemId != null
));
const expandedAssemblyGroup = ref("clothes");
const selectedAssemblySlotKey = ref("");
const sortMenuOpen = ref(false);
const sortMoreOpen = ref(false);
const sortControl = ref(null);
const primarySortFields = computed(() => ctx.modSortFields.filter((field) => !field.more));
const extraSortFields = computed(() => ctx.modSortFields.filter((field) => field.more));
const modTableWrap = ref(null);
const modTableBody = ref(null);
const registeredScrollTarget = ref(null);
const itemListScrollbarWidth = ref(0);
let itemListResizeObserver = null;

function updateItemListScrollbarWidth() {
  const target = modTableWrap.value;
  if (ctx.activeView !== "mods" || ctx.libraryMode !== "items" || !target?.clientWidth) return;
  itemListScrollbarWidth.value = Math.max(0, target.offsetWidth - target.clientWidth);
}

function currentScrollTarget() {
  if (ctx.libraryMode === "mods") return modTableBody.value || modTableWrap.value;
  return modTableWrap.value;
}

function registerCurrentScrollTarget() {
  if (ctx.activeView !== "mods") return;
  const target = currentScrollTarget();
  if (!target) return;
  if (registeredScrollTarget.value && registeredScrollTarget.value !== target) {
    ctx.unregisterModTableScrollContainer(registeredScrollTarget.value);
  }
  registeredScrollTarget.value = target;
  ctx.registerModTableScrollContainer(target);
  itemListResizeObserver?.disconnect();
  if (ctx.libraryMode === "items") {
    updateItemListScrollbarWidth();
    itemListResizeObserver?.observe(target);
    if (target.firstElementChild) itemListResizeObserver?.observe(target.firstElementChild);
  }
}

function handleModTableScroll(event) {
  ctx.captureModTableScrollPosition(ctx.libraryMode, event.currentTarget);
  ctx.handleModTableScroll(event);
}

function handleItemVisibleRange(range) {
  if (ctx.activeView !== "mods" || ctx.libraryMode !== "items") return;
  ctx.ensureItemRowsRange?.(range?.start || 0, range?.end || 0);
}

function handleOuterScroll(event) {
  if (ctx.libraryMode === "items") handleModTableScroll(event);
}

onMounted(() => {
  itemListResizeObserver = new ResizeObserver(updateItemListScrollbarWidth);
  registerCurrentScrollTarget();
  document.addEventListener("click", closeSortMenuOnOutsideClick);
});

onActivated(() => {
  // Keep the parent registration valid after KeepAlive moves this view back
  // into the workspace, then restore the current mode after the DOM returns.
  registerCurrentScrollTarget();
});

onDeactivated(() => {
  itemListResizeObserver?.disconnect();
  sortMenuOpen.value = false;
  sortMoreOpen.value = false;
  if (registeredScrollTarget.value) {
    ctx.unregisterModTableScrollContainer(registeredScrollTarget.value);
    registeredScrollTarget.value = null;
  }
});

onBeforeUnmount(() => {
  itemListResizeObserver?.disconnect();
  document.removeEventListener("click", closeSortMenuOnOutsideClick);
  if (registeredScrollTarget.value) {
    ctx.unregisterModTableScrollContainer(registeredScrollTarget.value);
  }
});

function closeSortMenuOnOutsideClick(event) {
  if (!sortControl.value?.contains(event.target)) {
    sortMenuOpen.value = false;
    sortMoreOpen.value = false;
  }
}

function chooseSortField(value) {
  ctx.setModSort(value);
  sortMenuOpen.value = false;
  sortMoreOpen.value = false;
}

function chooseSortOrder(value) {
  ctx.setModSort(ctx.modFilters.sortBy, value);
  sortMenuOpen.value = false;
  sortMoreOpen.value = false;
}

watch(() => [
  ctx.modRows?.length,
  ctx.itemRows?.length,
  ctx.modDatabase?.loading,
  ctx.itemDatabase?.loading,
  ctx.modDatabase?.loadingMore,
  ctx.itemDatabase?.loadingMore
], async () => {
  await nextTick();
  registerCurrentScrollTarget();
  ctx.scheduleModTableScrollRestore();
});

watch(() => ctx.libraryMode, async () => {
  await nextTick();
  registerCurrentScrollTarget();
});

watch(() => ctx.assemblyMode, (enabled) => {
  if (!enabled) selectedAssemblySlotKey.value = "";
});

watch(() => [
  ctx.assemblyContext?.scene,
  ctx.assemblyContext?.available,
  ctx.currentGameState?.available
], () => {
  if (!ctx.currentGameState?.available) selectedAssemblySlotKey.value = "";
});

function toggleAssemblyGroup(groupKey) {
  if (!ctx.gameCurrentGroups?.some((group) => group.key === groupKey)) return;
  expandedAssemblyGroup.value = expandedAssemblyGroup.value === groupKey ? "" : groupKey;
}

function assemblySlotKey(group, item) {
  if (group.key === "accessories") return `accessories:${item.partIndex}`;
  return `${group.key}:${item.partIndex}:${item.categoryNo}`;
}

function assemblySlotTitle(group, item) {
  if (
    selectedAssemblySlotKey.value === assemblySlotKey(group, item)
    && Number(item.localSlot || 0) !== 0
  ) return "再次点击以定位左侧已装配物品";
  if (group.key === "accessories") return "右键选择饰品部位，点击后筛选该部位饰品";
  return `点击以筛选可装配到${ctx.gameCurrentSlotLabel(item)}的物品`;
}

function handleAssemblySlotContextMenu(group, item, event) {
  if (group.key !== "accessories") return;
  ctx.openAssemblyAccessoryPartMenu(item, event, group.key);
}

async function selectAssemblySlot(group, item, event = null) {
  const key = assemblySlotKey(group, item);
  if (
    selectedAssemblySlotKey.value === key
    && Number(item.localSlot || 0) !== 0
  ) {
    await ctx.locateAssemblyCurrentItem(item);
    return;
  }
  const selected = await ctx.selectAssemblySlot(item, group.key);
  if (selected) {
    selectedAssemblySlotKey.value = key;
    return;
  }
  if (group.key === "accessories" && event && Number(event.clientX) > 0) {
    ctx.openAssemblyAccessoryPartMenu(item, event, group.key);
  }
}

async function assignAccessoryPart(categoryNo) {
  const menu = ctx.assemblyAccessoryPartMenu;
  const groupKey = menu?.groupKey || "accessories";
  const item = menu?.item;
  const assigned = await ctx.assignAssemblyAccessoryPart(categoryNo);
  if (assigned && item) selectedAssemblySlotKey.value = assemblySlotKey({ key: groupKey }, item);
}

async function handleItemClick(row) {
  if (ctx.assemblyMode) {
    await ctx.applyAssemblyItem(row);
    return;
  }
  ctx.selectItem(row);
}

function handleItemDoubleClick(row) {
  if (ctx.assemblyMode) return;
  ctx.locateSourceMod(row);
}

function openThumbnailChoice() {
  thumbnailChoiceError.value = "";
  thumbnailChoiceOpen.value = true;
}

async function importThumbnailFromFile() {
  thumbnailChoiceOpen.value = false;
  await ctx.repairThumbnailItem(ctx.selectedItem);
}

async function importThumbnailFromPreview() {
  if (thumbnailCaptureDisabled.value || !ctx.selectedItem?.id) return;
  const item = ctx.selectedItem;
  thumbnailChoiceBusy.value = true;
  thumbnailChoiceError.value = "";
  try {
    const imageData = await modelPreview.value?.captureScreenshot?.();
    if (!imageData) throw new Error("无法取得 3D 预览画面");
    if (ctx.selectedItem?.id !== item.id) throw new Error("物品已切换，请重新截图");
    const imported = await ctx.repairThumbnailItem(item, { imageData });
    if (!imported) throw new Error("缩略图写入失败，详情见 runtime/star-manager.log");
    thumbnailChoiceOpen.value = false;
  } catch (error) {
    thumbnailChoiceError.value = error instanceof Error ? error.message : String(error);
  } finally {
    thumbnailChoiceBusy.value = false;
  }
}

watch(() => ctx.selectedItem?.id, () => {
  modelPreviewReady.value = false;
  thumbnailChoiceError.value = "";
}, { flush: "sync" });

const MOD_STATUS_TONES = {
  normal: "ok",
  warning: "warn",
  manifest_author: "warn",
  unity3d_uncompressed: "warn",
  unity3d_in_game: "warn",
  unity3d_not_in_mod: "warn",
  thumbnail: "warn",
  duplicate_zipmod: "warn",
  error: "danger",
  read_error: "danger",
  unity3d_missing: "danger",
  unity3d_error: "danger"
};

function modStatusTone(status) {
  return MOD_STATUS_TONES[status] || "neutral";
}
</script>

<template>
  <section class="view">
    <div class="mod-layout mod-management-layout">
      <section class="panel browser-panel mod-page glass-surface--compact">
        <div v-if="ctx.libraryMode === 'mods'" class="module-head mod-head mod-library-head glass-surface--compact">
          <div
            ref="sortControl"
            class="mod-sort-control"
            @keydown.esc.stop="sortMenuOpen = false; sortMoreOpen = false"
          >
            <button
              class="mod-sort-trigger"
              type="button"
              :aria-expanded="sortMenuOpen"
              aria-haspopup="menu"
              @click.stop="sortMenuOpen = !sortMenuOpen; sortMoreOpen = false"
            >
              <svg viewBox="0 0 20 20" aria-hidden="true" focusable="false">
                <path d="M6 3v13m0 0-3-3m3 3 3-3M14 17V4m0 0-3 3m3-3 3 3" />
              </svg>
              <span>排序</span>
              <svg class="mod-sort-chevron" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="m4 6 4 4 4-4" /></svg>
            </button>
            <div v-if="sortMenuOpen" class="mod-sort-menu" role="menu" aria-label="排序方式" @click.stop>
              <button
                v-for="field in primarySortFields"
                :key="field.value"
                type="button"
                class="mod-sort-menu-item"
                role="menuitemradio"
                :aria-checked="ctx.modFilters.sortBy === field.value"
                @click="chooseSortField(field.value)"
              >
                <span class="mod-sort-check">{{ ctx.modFilters.sortBy === field.value ? '✓' : '' }}</span>
                <span>{{ field.label }}</span>
              </button>
              <div class="mod-sort-more-wrap" @mouseenter="sortMoreOpen = true" @mouseleave="sortMoreOpen = false">
                <button
                  type="button"
                  class="mod-sort-menu-item"
                  role="menuitem"
                  :aria-expanded="sortMoreOpen"
                  @click="sortMoreOpen = true"
                >
                  <span class="mod-sort-check"></span>
                  <span>更多</span>
                  <svg class="mod-sort-submenu-chevron" viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="m6 3 5 5-5 5" /></svg>
                </button>
                <div v-if="sortMoreOpen" class="mod-sort-menu mod-sort-submenu" role="menu" aria-label="更多排序字段">
                  <button
                    v-for="field in extraSortFields"
                    :key="field.value"
                    type="button"
                    class="mod-sort-menu-item"
                    role="menuitemradio"
                    :aria-checked="ctx.modFilters.sortBy === field.value"
                    @click="chooseSortField(field.value)"
                  >
                    <span class="mod-sort-check">{{ ctx.modFilters.sortBy === field.value ? '✓' : '' }}</span>
                    <span>{{ field.label }}</span>
                  </button>
                </div>
              </div>
              <div class="mod-sort-menu-separator"></div>
              <button type="button" class="mod-sort-menu-item" role="menuitemradio" :aria-checked="ctx.modFilters.sortOrder === 'asc'" @click="chooseSortOrder('asc')">
                <span class="mod-sort-check">{{ ctx.modFilters.sortOrder === 'asc' ? '•' : '' }}</span>
                <span>递增</span>
              </button>
              <button type="button" class="mod-sort-menu-item" role="menuitemradio" :aria-checked="ctx.modFilters.sortOrder === 'desc'" @click="chooseSortOrder('desc')">
                <span class="mod-sort-check">{{ ctx.modFilters.sortOrder === 'desc' ? '•' : '' }}</span>
                <span>递减</span>
              </button>
            </div>
          </div>
          <div class="library-summary mod-summary">
            <span class="badge ok">{{ ctx.formatStat(ctx.modDatabase.total) }} zipmod</span>
            <span class="badge warn">{{ ctx.formatStat(ctx.stats.zipmodWarnings) }} warnings</span>
            <span class="badge danger">{{ ctx.formatStat(ctx.stats.zipmodErrors) }} errors</span>
            <span class="badge neutral">{{ ctx.formatBytes(ctx.stats.zipmodTotalBytes) }}</span>
            <span class="badge">{{ ctx.formatStat(ctx.stats.modItems) }} items</span>
          </div>
        </div>

        <div
          class="toolbar library-toolbar glass-surface--compact"
          :class="{ 'item-library-toolbar': ctx.libraryMode === 'items' }"
          :style="ctx.libraryMode === 'items' ? { '--item-list-scrollbar-width': `${itemListScrollbarWidth}px` } : null"
        >
          <template v-if="ctx.libraryMode === 'items'">
          <div class="toolbar-left filter-grid items">
            <div class="item-search-control">
              <input
                v-model="ctx.itemFilters.search"
                class="search"
                aria-label="搜索物品名字或模组 GUID"
                placeholder="搜索物品名字 / 模组 GUID"
                @input="ctx.scheduleItemSearch"
              >
              <button
                v-if="ctx.itemFilters.search"
                class="item-search-clear"
                type="button"
                aria-label="清除物品搜索"
                title="清除搜索"
                @mousedown.prevent
                @click="ctx.clearItemSearch"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M6 6l12 12M18 6 6 18" fill="none"></path>
                </svg>
              </button>
            </div>
            <div class="author-combobox" @keydown.esc="ctx.itemAuthorFilterOpen = false">
              <input
                v-model="ctx.itemFilters.author"
                type="text"
                aria-label="作者筛选"
                aria-haspopup="listbox"
                :aria-expanded="ctx.itemAuthorFilterOpen"
                placeholder="输入作者关键字"
                autocomplete="off"
                spellcheck="false"
                @focus="ctx.itemAuthorFilterOpen = true; ctx.loadItemFilters()"
                @blur="ctx.closeItemAuthorFilterSoon"
                @input="ctx.itemFilters.authorMissing = false; ctx.itemAuthorFilterOpen = true; ctx.scheduleItemSearch()"
                @keydown.enter.prevent="ctx.applyItemFilters"
              >
              <button
                class="author-combobox-toggle"
                type="button"
                aria-label="显示作者列表"
                @mousedown.prevent
                @click="ctx.loadItemFilters(); ctx.itemAuthorFilterOpen = !ctx.itemAuthorFilterOpen"
              >
                ▼
              </button>
              <div v-if="ctx.itemAuthorFilterOpen" class="author-option-list" role="listbox" aria-label="作者筛选选项">
                <button
                  v-for="author in ctx.filteredItemAuthorOptions"
                  :key="author.key"
                  type="button"
                  :class="{ active: ctx.itemFilters.author === author.author && ctx.itemFilters.authorMissing === author.missing }"
                  role="option"
                  :aria-selected="ctx.itemFilters.author === author.author && ctx.itemFilters.authorMissing === author.missing"
                  @mousedown.prevent="ctx.selectItemAuthorFilter(author)"
                >
                  {{ author.label }}
                </button>
                <div v-if="ctx.filteredItemAuthorOptions.length === 0" class="author-option-empty">没有匹配作者</div>
              </div>
            </div>
            <select v-model="ctx.itemFilters.source" aria-label="物品来源筛选" title="筛选模组物品或游戏本体物品" @change="ctx.applyItemFilters">
              <option value="">全部来源</option>
              <option value="mod">模组物品</option>
              <option value="builtin">游戏本体</option>
            </select>
            <select v-model="ctx.itemFilters.status" aria-label="状态筛选" @change="ctx.applyItemFilters">
              <option value="">全部状态</option>
              <option value="ready">正常</option>
              <option value="error">错误</option>
              <option value="thumb">缩略图异常</option>
            </select>
          </div>
          <select
            class="dependency-usage-filter"
            aria-label="角色卡依赖筛选"
            :value="ctx.dependencyUsageFilter"
            @change="ctx.setDependencyUsageFilter($event.target.value)"
          >
            <option
              v-for="option in ctx.dependencyUsageOptions"
              :key="option.value || 'all'"
              :value="option.value"
            >{{ option.label }}</option>
          </select>
          </template>

          <template v-else>
          <div class="toolbar-left filter-grid mods">
            <button
              v-if="!ctx.modBulkMode"
              class="bulk-select-button"
              type="button"
              title="进入批量选择模式"
              aria-label="进入批量选择模式"
              @click="ctx.enterModBulkMode"
            >
              多选
            </button>
            <div v-else class="bulk-select-status" aria-live="polite">
              <span>已选 {{ ctx.selectedModCount }} 个</span>
              <button type="button" @click="ctx.exitModBulkMode">退出</button>
            </div>
          </div>
          <div class="mod-filter-end">
            <div class="author-combobox">
              <input
                v-model="ctx.modFilters.author"
                type="text"
                aria-label="作者筛选"
                placeholder="输入作者关键字"
                autocomplete="off"
                @focus="ctx.modAuthorFilterOpen = true; ctx.loadZipmodAuthors()"
                @blur="ctx.closeModAuthorFilterSoon"
                @input="ctx.modFilters.authorMissing = false; ctx.modAuthorFilterOpen = true; ctx.scheduleModAuthorFilter()"
                @keydown.enter.prevent="ctx.applyModFilters"
              >
              <button
                class="author-combobox-toggle"
                type="button"
                aria-label="显示作者列表"
                @mousedown.prevent
                @click="ctx.loadZipmodAuthors(); ctx.modAuthorFilterOpen = !ctx.modAuthorFilterOpen"
              >
                ▼
              </button>
              <div v-if="ctx.modAuthorFilterOpen" class="author-option-list" role="listbox">
                <button
                  v-for="author in ctx.filteredZipmodAuthorOptions"
                  :key="author.key"
                  type="button"
                  :class="{ active: ctx.modFilters.author === author.author && ctx.modFilters.authorMissing === author.missing }"
                  role="option"
                  :aria-selected="ctx.modFilters.author === author.author && ctx.modFilters.authorMissing === author.missing"
                  @mousedown.prevent="ctx.selectModAuthorFilter(author)"
                >
                  {{ author.label }}
                </button>
                <div v-if="ctx.filteredZipmodAuthorOptions.length === 0" class="author-option-empty">没有匹配作者</div>
              </div>
            </div>
            <select
              v-model="ctx.modFilters.status"
              class="mod-status-filter"
              :class="`status-filter-${modStatusTone(ctx.modFilters.status)}`"
              aria-label="状态筛选"
              @change="ctx.applyModFilters"
            >
              <option class="status-option-neutral" value="">全部状态</option>
              <option class="status-option-neutral" value="abnormal">全部异常</option>
              <option class="status-option-ok" value="normal">正常</option>
              <option class="status-option-warn" value="warning">警告</option>
              <option class="status-option-warn" value="manifest_author">　缺少模组作者</option>
              <option class="status-option-warn" value="unity3d_not_in_mod">　unity3d未在模组内</option>
              <option class="status-option-warn" value="unity3d_uncompressed">　未压缩unity3d</option>
              <option class="status-option-warn" value="thumbnail">　缩略图缺失</option>
              <option class="status-option-warn" value="duplicate_zipmod">　存在重复模组</option>
              <option class="status-option-danger" value="error">错误</option>
              <option class="status-option-danger" value="read_error">　读取错误</option>
              <option class="status-option-danger" value="unity3d_missing">　Unity3D 文件缺失</option>
              <option class="status-option-danger" value="unity3d_error">　Unity3D 资源读取异常</option>
            </select>
            <select
              v-model="ctx.modFilters.type"
              class="mod-type-filter"
              aria-label="模组类型筛选"
              @change="ctx.applyModFilters"
            >
              <option value="">全部类型</option>
              <option value="normal">普通模组</option>
              <option value="uncensor">解码模组</option>
              <option value="shader">着色器模组</option>
              <option value="studio">工作室模组</option>
            </select>
          <select
            class="dependency-usage-filter"
            aria-label="角色卡依赖筛选"
            :value="ctx.dependencyUsageFilter"
            @change="ctx.setDependencyUsageFilter($event.target.value)"
          >
            <option
              v-for="option in ctx.dependencyUsageOptions"
              :key="option.value || 'all'"
              :value="option.value"
            >{{ option.label }}</option>
          </select>
          </div>
          </template>

          <div v-if="ctx.libraryMode === 'mods' && ctx.modBulkMode" class="bulk-action-bar" aria-label="批量操作">
            <span
              v-if="ctx.modBulkProgress"
              class="mod-bulk-progress"
              role="status"
              aria-live="polite"
              :aria-label="`${ctx.modBulkProgress.label}进度 ${ctx.modBulkProgress.percentLabel}`"
            >
              <span class="mod-bulk-progress-meta">
                <span>{{ ctx.modBulkProgress.label }}</span>
                <strong>{{ ctx.modBulkProgress.percentLabel }}</strong>
              </span>
              <span class="mod-bulk-progress-rail" aria-hidden="true">
                <span :style="{ width: `${ctx.modBulkProgress.percent}%` }"></span>
              </span>
            </span>
            <button
              class="bulk-icon-button bulk-author-action"
              type="button"
              title="批量修改作者"
              aria-label="批量修改作者"
              :aria-busy="ctx.bulkActionBusy === 'author'"
              :disabled="ctx.selectedModCount === 0 || Boolean(ctx.bulkActionBusy)"
              @click="ctx.openBulkAuthorPrompt"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <circle cx="8" cy="6.5" r="2.6" fill="none"></circle>
                <path d="M3 19.25v-1.5a4.25 4.25 0 0 1 4.25-4.25h.5a4.25 4.25 0 0 1 3.15 1.35" fill="none"></path>
                <path d="m13 16.75 6-5.5 2 1.75-6 5.5-3 .5z" fill="none"></path>
                <path d="m17.5 12.75 2 1.75" fill="none"></path>
              </svg>
            </button>
            <button
              class="bulk-icon-button bulk-unity3d-action"
              type="button"
              title="批量剪切补入 unity3d"
              aria-label="批量剪切补入 unity3d"
              :aria-busy="ctx.bulkActionBusy === 'unity3d'"
              :disabled="ctx.selectedModCount === 0 || Boolean(ctx.bulkActionBusy)"
              @click="ctx.openBulkRepairUnity3dPrompt"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M3 6a1.5 1.5 0 0 1 1.5-1.5H9l2.5 3H19.5A1.5 1.5 0 0 1 21 9v10a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 19Z" fill="none"></path>
                <path d="M7.5 14h9" fill="none"></path>
                <path d="m13 10.5 3.5 3.5-3.5 3.5" fill="none"></path>
              </svg>
            </button>
            <button
              class="bulk-icon-button bulk-organize-action"
              type="button"
              title="按作者移动已选模组"
              aria-label="按作者移动已选模组"
              :aria-busy="ctx.bulkActionBusy === 'organize'"
              :disabled="ctx.selectedModCount === 0 || Boolean(ctx.bulkActionBusy)"
              @click="ctx.openBulkOrganizePrompt"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M3 6a1.5 1.5 0 0 1 1.5-1.5H9l2.5 3H19.5A1.5 1.5 0 0 1 21 9v10a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 19Z" fill="none"></path>
                <circle cx="14.5" cy="12" r="1.75" fill="none"></circle>
                <path d="M11.5 17.5a3 3 0 0 1 6 0" fill="none"></path>
              </svg>
            </button>
            <button
              class="bulk-icon-button bulk-export-action"
              type="button"
              title="导出已选模组"
              aria-label="导出已选模组"
              :aria-busy="ctx.bulkActionBusy === 'export'"
              :disabled="ctx.selectedModCount === 0 || Boolean(ctx.bulkActionBusy)"
              @click="ctx.openBulkExportPrompt"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M3.5 11v8a1.5 1.5 0 0 0 1.5 1.5h14a1.5 1.5 0 0 0 1.5-1.5v-8" fill="none"></path>
                <path d="M12 3.5V14" fill="none"></path>
                <path d="m7.5 8 4.5-4.5L16.5 8" fill="none"></path>
              </svg>
            </button>
            <button
              class="bulk-icon-button bulk-repack-action"
              type="button"
              title="批量重压缩 Unity3D"
              aria-label="批量重压缩 Unity3D"
              :aria-busy="ctx.bulkActionBusy === 'repack'"
              :disabled="ctx.selectedModCount === 0 || Boolean(ctx.bulkActionBusy)"
              @click="ctx.openBulkRepackPrompt"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M7 4H3.5v16H7M17 4h3.5v16H17" fill="none"></path>
                <path d="M12 3.5v4.5m-3-3 3 3 3-3M12 20.5V16m-3 3 3-3 3 3" fill="none"></path>
                <path d="M7.5 12h9" fill="none"></path>
              </svg>
            </button>
            <button
              class="bulk-icon-button bulk-duplicate-action"
              type="button"
              title="智能清理重复模组"
              aria-label="智能清理重复模组"
              :aria-busy="ctx.bulkActionBusy === 'duplicates'"
              :disabled="ctx.selectedModCount === 0 || Boolean(ctx.bulkActionBusy)"
              @click="ctx.openBulkDuplicateCleanupPrompt"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M10.5 11V4.5a1.5 1.5 0 0 1 3 0V11" fill="none"></path>
                <rect x="3.5" y="11" width="17" height="3" rx="1" fill="none"></rect>
                <path d="M6 14v5.5A1.5 1.5 0 0 0 7.5 21h9a1.5 1.5 0 0 0 1.5-1.5V14" fill="none"></path>
                <path d="M9 17v4m3-4v4m3-4v4" fill="none"></path>
              </svg>
            </button>
            <button
              class="bulk-icon-button bulk-delete-action"
              type="button"
              title="批量删除已选模组"
              aria-label="批量删除已选模组"
              :aria-busy="ctx.bulkActionBusy === 'delete'"
              :disabled="ctx.selectedModCount === 0 || Boolean(ctx.bulkActionBusy)"
              @click="ctx.openBulkDeletePrompt"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M3 6h18" fill="none"></path>
                <path d="M8.5 6V3.5h7V6" fill="none"></path>
                <path d="m5.5 6 1 13a1.5 1.5 0 0 0 1.5 1.5h8a1.5 1.5 0 0 0 1.5-1.5l1-13" fill="none"></path>
                <path d="M10 10v6.5m4-6.5v6.5" fill="none"></path>
              </svg>
            </button>
          </div>
        </div>

        <div
          ref="modTableWrap"
          class="table-wrap"
          :class="{ 'mod-list-scrollbar': ctx.libraryMode === 'mods' }"
          @scroll="handleOuterScroll"
        >
          <template v-if="ctx.libraryMode === 'items'">
            <div v-if="ctx.itemDatabase.loading && ctx.itemRows.length === 0" class="table-state">
              <strong>正在加载物品数据库</strong>
              <span>首批读取 {{ ctx.itemDatabase.limit }} 个对象。</span>
            </div>
            <div v-else-if="ctx.itemDatabase.checked && !ctx.itemDatabase.exists" class="table-state">
              <strong>请创建数据库</strong>
              <span>当前未找到模组数据库，创建后才能加载物品浏览列表。</span>
              <button type="button" @click="ctx.buildModDatabase">创建数据库</button>
            </div>
            <div v-else-if="ctx.itemDatabaseEmpty" class="table-state">
              <strong>物品数据库为空</strong>
              <span>请选择有效 HS2 游戏目录，然后重新创建数据库。</span>
              <button type="button" @click="ctx.selectGameDir">选择 HS2 目录</button>
              <button type="button" @click="ctx.buildModDatabase">重建数据库</button>
            </div>
            <div v-else-if="ctx.itemDatabase.error" class="table-state">
              <strong>物品列表加载失败</strong>
              <span>{{ ctx.itemDatabase.error }}</span>
              <button type="button" @click="ctx.refreshModDatabaseList">重试</button>
            </div>
            <VirtualItemGrid
              v-else
              :rows="ctx.itemRows"
              :selected-id="ctx.selectedItem?.id"
              :badge-class="ctx.badgeClass"
              :is-map-scene-item="ctx.isMapSceneItem"
              @item-click="handleItemClick"
              @item-dblclick="handleItemDoubleClick"
              @item-contextmenu="(row, event) => ctx.openItemContextMenu(row, event)"
              @visible-range="handleItemVisibleRange"
            />
          </template>

          <div v-else-if="ctx.modDatabase.loading && ctx.modRows.length === 0" class="table-state">
            <strong>正在加载模组数据库</strong>
            <span>首批读取 {{ ctx.modDatabase.limit }} 个对象。</span>
          </div>
          <div v-else-if="ctx.modDatabase.checked && !ctx.modDatabase.exists" class="table-state">
            <strong>请创建数据库</strong>
            <span>当前未找到模组数据库，创建后才能加载模组浏览列表。</span>
            <button type="button" @click="ctx.buildModDatabase">创建数据库</button>
          </div>
          <div v-else-if="ctx.modDatabaseEmpty" class="table-state">
            <strong>模组数据库为空</strong>
            <span>请选择有效 HS2 游戏目录，然后重新创建数据库。</span>
            <button type="button" @click="ctx.selectGameDir">选择 HS2 目录</button>
            <button type="button" @click="ctx.buildModDatabase">重建数据库</button>
          </div>
          <div v-else-if="ctx.modDatabase.error" class="table-state">
            <strong>模组列表加载失败</strong>
            <span>{{ ctx.modDatabase.error }}</span>
            <button type="button" @click="ctx.refreshModDatabaseList">重试</button>
          </div>
          <div v-else class="mod-table-shell">
            <div class="mod-table-header">
              <table :class="{ 'bulk-mode-table': ctx.modBulkMode }">
                <thead>
                  <tr>
                    <th v-if="ctx.modBulkMode" class="select-column">
                      <label class="select-all-cell">
                        <input
                          type="checkbox"
                          :checked="ctx.allVisibleModsSelected"
                          :indeterminate.prop="ctx.someVisibleModsSelected"
                          aria-label="全选当前加载的模组"
                          @change="ctx.toggleAllVisibleMods"
                        >
                        <span>全选</span>
                      </label>
                    </th>
                    <th class="mod-cover-column" scope="col" aria-label="封面"></th>
                    <th class="mod-status-column">状态</th>
                    <th class="mod-name-column">名称</th>
                    <th class="mod-author-column">作者</th>
                    <th class="mod-version-column">版本</th>
                    <th class="mod-item-count-column">物品数</th>
                    <th class="mod-guid-column">包标识 / GUID</th>
                  </tr>
                </thead>
              </table>
            </div>
            <div ref="modTableBody" class="mod-table-body" @scroll="handleModTableScroll">
              <table :class="{ 'bulk-mode-table': ctx.modBulkMode }">
                <tbody>
                  <tr
                    v-for="row in ctx.modRows"
                    :key="row.id"
                    :class="{ 'selected-row': ctx.selectedMod?.id === row.id, 'bulk-selected-row': ctx.selectedModIds.has(Number(row.id)) }"
                    @mousedown.shift.prevent
                    @click="ctx.handleModRowClick(row, $event)"
                    @contextmenu.prevent="ctx.openModContextMenu(row, $event)"
                  >
                    <td v-if="ctx.modBulkMode" class="select-column">
                      <input
                        type="checkbox"
                        :checked="ctx.selectedModIds.has(Number(row.id))"
                        :aria-label="`选择 ${row.name}`"
                        @click.stop="ctx.toggleModSelection(row, $event)"
                      >
                    </td>
                    <td class="mod-cover-column">
                      <span class="mod-list-cover" aria-hidden="true">
                        <img
                          v-if="row.coverUrl"
                          :key="row.coverUrl"
                          :src="row.coverUrl"
                          width="28"
                          height="28"
                          alt=""
                          loading="lazy"
                          decoding="async"
                          draggable="false"
                          @error="$event.currentTarget.hidden = true"
                        >
                      </span>
                    </td>
                    <td class="mod-status-column"><span class="badge" :class="ctx.badgeClass(row.status)">{{ row.status }}</span></td>
                    <td class="mod-name-column">
                      <span class="mod-name-content">
                        <span class="mod-visibility-icon" :title="row.raw?.visibility === 'private' ? '私有模组' : ''" aria-hidden="true">
                          <svg v-if="row.raw?.visibility === 'private'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" focusable="false">
                            <rect width="18" height="11" x="3" y="11" rx="2" />
                            <path d="M7 11V7a5 5 0 0 1 10 0v4" />
                            <circle cx="12" cy="16.5" r="1" />
                            <path d="M12 17.5V19" />
                          </svg>
                        </span>
                        <span class="text-ellipsis" :title="row.name">{{ row.name }}</span>
                      </span>
                    </td>
                    <td class="mod-author-column">{{ row.author }}</td>
                    <td class="mod-version-column">{{ row.version }}</td>
                    <td class="mod-item-count-column">{{ row.itemCount }}</td>
                    <td class="mod-guid-column"><span class="text-ellipsis mono" :title="row.guid">{{ row.guid }}</span></td>
                  </tr>
                </tbody>
              </table>
              <div v-if="ctx.libraryMode === 'mods' && ctx.modDatabase.exists" class="table-load-more">
                <span v-if="ctx.modDatabase.loadingMore">继续加载中...</span>
                <span v-else-if="ctx.modDatabase.hasMore">已加载 {{ ctx.modRows.length.toLocaleString() }} / {{ ctx.modDatabase.filteredTotal.toLocaleString() }}</span>
                <span v-else>已加载全部 {{ ctx.modRows.length.toLocaleString() }} 个对象</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <aside class="panel side-panel mod-detail-panel">
        <div class="panel-head mod-detail-head">
          <h2>{{ ctx.libraryMode === 'items' && ctx.assemblyMode ? '角色装配' : '详细信息' }}</h2>
          <span
            v-if="ctx.libraryMode === 'items' && ctx.assemblyMode && ctx.assemblyTargetSlot.active"
            class="assembly-selected-slot"
            :title="ctx.assemblyTargetSlot.label"
          >
            {{ ctx.assemblyTargetSlot.label }}
          </span>
          <span v-if="ctx.libraryMode === 'mods' && ctx.selectedMod" class="badge mod-detail-status" :class="ctx.badgeClass(ctx.selectedMod.status)">{{ ctx.selectedMod.status }}</span>
          <button
            v-if="ctx.libraryMode === 'items'"
            class="assembly-mode-toggle detail-assembly-toggle"
            :class="{ active: ctx.assemblyMode }"
            type="button"
            :aria-pressed="ctx.assemblyMode"
            title="切换右侧为游戏角色编辑器的实际装配信息"
            @click="ctx.setAssemblyMode(!ctx.assemblyMode)"
          >装配</button>
        </div>
        <div class="drawer-body mod-detail-body" :class="{ 'has-item-detail': ctx.libraryMode === 'items' && !ctx.assemblyMode && ctx.selectedItem }">
          <div v-if="ctx.libraryMode === 'items' && ctx.assemblyMode" class="assembly-detail-view" :class="{ 'is-disconnected': !ctx.currentGameState.available }">
            <template v-if="ctx.currentGameState.available">
              <div class="assembly-groups">
                <section v-for="group in ctx.gameCurrentGroups" :key="group.key" class="assembly-group" :class="{ 'is-expanded': expandedAssemblyGroup === group.key }">
                  <button
                    class="assembly-group-head"
                    type="button"
                    :aria-expanded="expandedAssemblyGroup === group.key"
                    :aria-controls="`assembly-group-content-${group.key}`"
                    :aria-label="`${expandedAssemblyGroup === group.key ? '收起' : '展开'}${group.label}`"
                    @click="toggleAssemblyGroup(group.key)"
                  >
                    <span class="assembly-group-head-copy">
                      <span class="assembly-group-label">{{ group.label }}</span>
                    </span>
                    <span class="assembly-group-head-actions">
                      <strong class="assembly-group-count">{{ (ctx.currentGameState[group.key] || []).length }}</strong>
                      <span class="assembly-group-chevron" :class="{ open: expandedAssemblyGroup === group.key }" aria-hidden="true">⌄</span>
                    </span>
                  </button>
                  <div v-if="expandedAssemblyGroup === group.key" :id="`assembly-group-content-${group.key}`" class="assembly-group-content">
                    <div v-if="(ctx.currentGameState[group.key] || []).length" class="assembly-slot-list">
                      <article
                        v-for="item in (ctx.currentGameState[group.key] || [])"
                        :key="assemblySlotKey(group, item)"
                        class="assembly-slot-row"
                        :class="{ empty: Number(item.localSlot || 0) === 0, selected: selectedAssemblySlotKey === assemblySlotKey(group, item) }"
                        role="button"
                        tabindex="0"
                        :aria-pressed="selectedAssemblySlotKey === assemblySlotKey(group, item)"
                        :title="assemblySlotTitle(group, item)"
                          @click="selectAssemblySlot(group, item, $event)"
                          @contextmenu.prevent="handleAssemblySlotContextMenu(group, item, $event)"
                          @keydown.enter.prevent="selectAssemblySlot(group, item)"
                          @keydown.space.prevent="selectAssemblySlot(group, item)"
                      >
                        <span
                          class="assembly-slot-thumb"
                          :class="{ empty: Number(item.localSlot || 0) === 0, placeholder: !item.thumbnailUrl }"
                          aria-hidden="true"
                        >
                          <LazyThumbnail
                            v-if="item.thumbnailUrl"
                            :src="item.thumbnailUrl"
                            :alt="`${ctx.gameCurrentItemName(item)}缩略图`"
                          />
                          <span v-else class="assembly-slot-thumb-placeholder">{{ Number(item.localSlot || 0) === 0 ? '—' : 'IMG' }}</span>
                        </span>
                        <div class="assembly-slot-copy">
                          <strong>
                            {{ ctx.gameCurrentSlotLabel(item) }}
                            <em v-if="item.partLabel"> · {{ item.partLabel }}</em>
                          </strong>
                          <span class="assembly-item-name">{{ ctx.gameCurrentItemName(item) }}</span>
                        </div>
                        <button
                          v-if="['clothes', 'accessories'].includes(group.key) && Number(item.localSlot || 0) !== 0"
                          class="assembly-slot-clear"
                          type="button"
                          :disabled="ctx.itemGameApply.busy"
                          :aria-label="group.key === 'accessories' ? '移除当前配饰' : '清除当前服装栏位'"
                          :title="group.key === 'accessories' ? '移除当前配饰' : '清除当前服装栏位'"
                          @click.stop="group.key === 'accessories' ? ctx.clearAssemblyAccessorySlot(item) : ctx.clearAssemblyClothingSlot(item)"
                        >
                          <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false">
                            <path d="M3.25 3.25 12.75 12.75M12.75 3.25 3.25 12.75" />
                          </svg>
                        </button>
                      </article>
                    </div>
                    <div v-else class="assembly-group-empty">游戏未返回该组栏位。</div>
                  </div>
                </section>
              </div>
            </template>
            <div v-else class="assembly-disconnected-state" role="status" aria-label="等待游戏连接">
              <LoadingAnimation
                class="assembly-disconnected-animation"
                :animation-data="assemblyDisconnectedLoadingAnimation"
              />
            </div>
          </div>
          <div v-else-if="(ctx.libraryMode === 'items' && !ctx.selectedItem) || (ctx.libraryMode === 'mods' && !ctx.selectedMod)" class="detail-empty">
            <strong>请选择一个对象</strong>
          </div>

          <template v-else-if="ctx.libraryMode === 'items'">
            <div class="drawer-hero item-drawer-hero mod-detail-hero">
              <span class="drawer-thumb" :aria-label="ctx.selectedItem.name + ' thumbnail'">
                <img v-if="ctx.selectedItem.thumbnailUrl && (ctx.isStudioItem(ctx.selectedItem) || ctx.selectedItem.status === 'ready' || ctx.isMapSceneItem(ctx.selectedItem))" :src="ctx.selectedItem.thumbnailUrl" :alt="ctx.selectedItem.name + ' preview'">
              </span>
              <div class="drawer-hero-content">
                <h3>{{ ctx.selectedItem.name }}</h3>
                <div class="library-summary">
                  <span class="badge">{{ ctx.selectedItem.kind }}</span>
                  <span class="badge">{{ ctx.selectedItem.author }}</span>
                  <span class="badge" :class="ctx.badgeClass(ctx.selectedItem.status)">{{ ctx.selectedItem.status }}</span>
                </div>
              </div>
            </div>
            <div v-if="ctx.itemGameNotice?.message" class="item-game-notice" :class="ctx.itemGameNotice.type" role="status" aria-live="polite">
              <span>{{ ctx.itemGameNotice.message }}</span>
              <button type="button" aria-label="关闭换装提示" @click="ctx.itemGameNotice.message = ''">×</button>
            </div>
            <div class="drawer-tab-panel active">
              <ModelPreview
                v-if="ctx.itemSupportsModelPreview(ctx.selectedItem)"
                ref="modelPreview"
                :item-id="ctx.selectedItem.id"
                auto-load
                @ready-change="modelPreviewReady = $event"
              >
                <template v-if="!ctx.selectedItem.isBuiltin && !ctx.isMapSceneItem(ctx.selectedItem) && !isPoseModItem" #viewport-actions>
                  <button
                    class="model-preview-thumbnail-button"
                    type="button"
                    :disabled="thumbnailCaptureDisabled"
                    :aria-busy="thumbnailChoiceBusy"
                    aria-label="重建缩略图"
                    :title="thumbnailChoiceBusy ? '重建中…' : '重建缩略图'"
                    @pointerdown.stop
                    @click.stop="importThumbnailFromPreview"
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                      <path d="M14.2 4a2 2 0 0 1 1.6.8L17 6h3a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h3l1.2-1.2a2 2 0 0 1 1.6-.8z" />
                      <circle cx="12" cy="13" r="3" />
                    </svg>
                  </button>
                  <div v-if="thumbnailChoiceError && !thumbnailChoiceOpen" class="model-preview-thumbnail-error" role="alert">{{ thumbnailChoiceError }}</div>
                </template>
              </ModelPreview>
              <div v-if="ctx.selectedItem.isBuiltin" class="drawer-section mod-detail-section builtin-item-detail">
                <template v-if="ctx.isMapSceneItem(ctx.selectedItem)">
                  <span class="drawer-section-title">原版地图场景</span>
                  <div class="kv mod-kv"><span>地图编号</span><strong>{{ ctx.selectedItem.raw.map_no || ctx.selectedItem.raw.item_id || '-' }}</strong></div>
                  <div class="kv mod-kv"><span>H 点位</span><strong>{{ ctx.selectedItem.raw.h_point_count || 0 }} 个</strong></div>
                  <div class="kv mod-kv"><span>HPointList</span><strong>{{ ctx.selectedItem.raw.h_point_list_status || '未知' }}</strong></div>
                  <div class="kv mod-kv"><span>场景资源</span><strong class="mono" :title="ctx.selectedItem.raw.main_ab || '-'">{{ ctx.itemUnity3dFileName(ctx.selectedItem) }}</strong></div>
                  <div class="kv mod-kv"><span>地图索引</span><strong class="mono" :title="ctx.selectedItem.raw.mapinfo_source || '-'">{{ ctx.selectedItem.raw.mapinfo_source || '-' }}</strong></div>
                  <div class="kv mod-kv"><span>户外地图</span><strong>{{ Number(ctx.selectedItem.raw.is_outdoors) ? '是' : '否' }}</strong></div>
                </template>
                <template v-else>
                  <span class="drawer-section-title">游戏本体物品</span>
                  <div class="kv mod-kv"><span>分类</span><strong>{{ ctx.selectedItem.kind }}</strong></div>
                  <div class="kv mod-kv"><span>模型资源</span><strong class="mono" :title="ctx.selectedItem.raw.main_ab || '-'">{{ ctx.itemUnity3dFileName(ctx.selectedItem) }}</strong></div>
                  <div class="kv mod-kv"><span>资源状态</span><strong>{{ ctx.selectedItem.raw.resource_status || '未知' }}</strong></div>
                </template>
              </div>
              <template v-else>
                <div v-if="ctx.workbenchTemplateSelection?.active" class="drawer-section mod-detail-section workbench-template-selection">
                  <div class="item-tools-heading">
                    <div>
                      <span class="drawer-section-title">临时工具</span>
                      <small>选择完成或取消后自动消失</small>
                    </div>
                    <span class="item-tools-count">一次性</span>
                  </div>
                  <div class="item-tool-card workbench-template-tool-card">
                    <span class="item-tool-icon" aria-hidden="true">
                      <svg viewBox="0 0 24 24" focusable="false">
                        <path d="m4 8 8-4 8 4-8 4-8-4Z"></path>
                        <path d="m4 8 .1 8 7.9 4 7.9-4L20 8M12 12v8"></path>
                        <path d="M16 15h5M18.5 12.5v5"></path>
                      </svg>
                    </span>
                    <div class="item-tool-copy">
                      <strong>作为模板</strong>
                    </div>
                    <button
                      type="button"
                      :disabled="ctx.workbenchTemplateSelection.busy || !ctx.selectedItem.raw?.main_ab || ctx.selectedItem.status === 'error' || ctx.isMapSceneItem(ctx.selectedItem)"
                      @click="ctx.selectWorkbenchTemplateFromItem(ctx.selectedItem)"
                    >
                      {{ ctx.workbenchTemplateSelection.busy ? "读取中..." : "选择" }}
                    </button>
                    <button type="button" :disabled="ctx.workbenchTemplateSelection.busy" @click="ctx.cancelWorkbenchTemplateSelection">取消</button>
                  </div>
                  <div v-if="ctx.workbenchTemplateSelection.error" class="setup-error" role="alert">
                    <span>!</span>{{ ctx.workbenchTemplateSelection.error }}
                  </div>
                </div>
                <div class="drawer-section mod-detail-section">
                  <span class="drawer-section-title">来源模组</span>
                  <div class="kv mod-kv"><span>模组名称</span><button type="button" class="source-mod-link" :title="`定位来源模组：${ctx.selectedItem.sourceMod}`" :aria-label="`定位来源模组：${ctx.selectedItem.sourceMod}`" @click="ctx.locateSourceMod()"><span>{{ ctx.selectedItem.sourceMod }}</span><span class="source-mod-link-icon" aria-hidden="true">↗</span></button></div>
                  <div class="kv mod-kv"><span>包标识</span><strong>{{ ctx.selectedItem.raw.zipmod_guid || "-" }}</strong></div>
                  <template v-if="ctx.isStudioItem(ctx.selectedItem)">
                    <div class="kv mod-kv"><span>Group</span><strong>{{ ctx.selectedItem.raw.studio_group_name || '-' }} <small class="mono">{{ ctx.selectedItem.raw.studio_group_id || '' }}</small></strong></div>
                    <div class="kv mod-kv"><span>Category</span><strong>{{ ctx.selectedItem.raw.studio_category_name || '-' }} <small class="mono">{{ ctx.selectedItem.raw.studio_category_id || '' }}</small></strong></div>
                  </template>
                  <div class="kv mod-kv"><span>{{ ctx.isMapSceneItem(ctx.selectedItem) ? '场景资源' : '依赖 Unity3D' }}</span><button type="button" class="unity3d-export-link mono" :disabled="ctx.exportingUnity3dItemId === ctx.selectedItem.id || !ctx.selectedItem.raw?.main_ab" :title="`点击复制导出 Unity3D：${ctx.itemUnity3dFileName(ctx.selectedItem)}`" :aria-label="`点击复制导出 Unity3D：${ctx.itemUnity3dFileName(ctx.selectedItem)}`" @click="ctx.exportItemUnity3d(ctx.selectedItem)"><span>{{ ctx.exportingUnity3dItemId === ctx.selectedItem.id ? '导出中...' : ctx.itemUnity3dFileName(ctx.selectedItem) }}</span><span class="unity3d-export-icon" aria-hidden="true">⇩</span></button></div>
                </div>
                <div v-if="!ctx.isMapSceneItem(ctx.selectedItem)" class="drawer-section mod-detail-section item-tools-section">
                  <template v-if="!isPoseModItem">
                    <div class="item-tools-heading">
                      <div>
                        <span class="drawer-section-title">物品工具</span>
                      </div>
                    </div>
                    <div class="item-tools-list">
                      <div v-if="ctx.isStudioItem(ctx.selectedItem)" class="item-tool-card">
                        <div class="item-tool-copy"><strong>重建缩略图</strong></div>
                        <button type="button" :disabled="thumbnailCaptureDisabled" :title="modelPreviewReady ? '使用当前 3D 预览截图' : '请先加载上方 3D 模型'" @click="importThumbnailFromPreview">{{ thumbnailChoiceBusy ? "重建中…" : "重建" }}</button>
                      </div>
                      <div v-if="!ctx.isStudioItem(ctx.selectedItem)" class="item-tool-card">
                        <div class="item-tool-copy">
                          <strong>使用 SB3Utility 打开</strong>
                        </div>
                        <button type="button" :disabled="ctx.openingUnity3dItemId === ctx.selectedItem.id" @click="ctx.openItemUnity3d(ctx.selectedItem)">{{ ctx.openingUnity3dItemId === ctx.selectedItem.id ? "打开中..." : "打开" }}</button>
                      </div>
                      <div v-if="!ctx.isStudioItem(ctx.selectedItem)" class="item-tool-card">
                        <div class="item-tool-copy">
                          <strong>重建缩略图</strong>
                        </div>
                        <span class="item-tool-status" :class="{ ready: ctx.selectedItem.raw.thumbnail_status === 'ready' }">{{ ctx.selectedItem.raw.thumbnail_status || "未知" }}</span>
                        <button type="button" :disabled="ctx.repairingThumbnailItemId === ctx.selectedItem.id" @click="openThumbnailChoice">{{ ctx.repairingThumbnailItemId === ctx.selectedItem.id ? "导入中..." : "重建" }}</button>
                      </div>
                      <div v-if="!ctx.isStudioItem(ctx.selectedItem)" class="item-tool-card">
                        <div class="item-tool-copy">
                          <strong>批量缩略图工具</strong>
                        </div>
                        <button type="button" :disabled="Boolean(ctx.bulkActionBusy)" @click="ctx.openThumbnailToolsPrompt">打开</button>
                      </div>
                    </div>
                  </template>
                  <div class="item-danger-zone">
                    <div class="item-tool-copy">
                      <strong>删除物品</strong>
                      <small :title="ctx.selectedItem.name">{{ ctx.selectedItem.name }}</small>
                    </div>
                    <button type="button" :disabled="ctx.deletingItemId === ctx.selectedItem.id" @click="ctx.deleteModItemRow(ctx.selectedItem)">{{ ctx.deletingItemId === ctx.selectedItem.id ? "删除中..." : "删除" }}</button>
                  </div>
                </div>
              </template>
            </div>
          </template>

          <template v-else>
            <div class="drawer-hero mod-detail-hero mod-metadata-hero">
              <h3>{{ ctx.selectedMod.name }}</h3>
              <div class="library-summary">
                <span class="badge">{{ ctx.selectedMod.author }}</span>
                <span class="badge">v{{ ctx.selectedMod.version }}</span>
                <span class="badge ok">{{ ctx.selectedMod.itemCount }} items</span>
                <span class="badge neutral">{{ ctx.formatBytes(ctx.selectedMod.raw.file_size) }}</span>
              </div>
            </div>
            <div class="tabs mod-detail-tabs" aria-label="模组详情视图">
              <button :class="{ active: ctx.modTab === '物品' }" type="button" @click="ctx.setModTab('物品')">关联</button>
              <button :class="{ active: ctx.modTab === '详情' }" type="button" @click="ctx.setModTab('详情')">详情</button>
              <button :class="{ active: ctx.modTab === '诊断' }" type="button" @click="ctx.setModTab('诊断')">诊断</button>
            </div>
            <div v-if="ctx.modTab === '详情'" class="drawer-tab-panel active">
              <div class="drawer-section mod-detail-section">
                <span class="drawer-section-title">基础信息</span>
                <div class="kv mod-kv"><span>数据库 ID</span><strong>{{ ctx.selectedMod.id }}</strong></div>
                <div class="kv mod-kv"><span>包标识</span><strong>{{ ctx.selectedMod.guid }}</strong></div>
                <div class="kv mod-kv"><span>模组类型</span><strong>{{ selectedModTypes.join('、') || '-' }}</strong></div>
                <div class="kv mod-kv"><span>公开性</span><strong>{{ ctx.selectedMod.raw.visibility === 'public' ? '公开' : ctx.selectedMod.raw.visibility === 'private' ? '私有' : '未比对' }}</strong></div>
                <div class="kv mod-kv"><span>模组大小</span><strong>{{ ctx.formatBytes(ctx.selectedMod.raw.file_size) }}</strong></div>
                <div class="kv mod-kv"><span>最近扫描</span><strong>{{ ctx.selectedMod.raw.last_scanned_at || "-" }}</strong></div>
              </div>
              <div class="drawer-section mod-detail-section">
                <span class="drawer-section-title">文件位置</span>
                <button
                  class="kv mod-kv folder-kv"
                  type="button"
                  :title="`在资源管理器中定位：${ctx.selectedMod.raw.file_name || '当前模组'}`"
                  :aria-label="`在资源管理器中定位：${ctx.selectedMod.raw.file_name || '当前模组'}`"
                  @click="ctx.openSelectedModInFolder"
                >
                  <span>文件名</span>
                  <strong>{{ ctx.selectedMod.raw.file_name || "-" }}</strong>
                </button>
              </div>
              <div class="drawer-section mod-detail-section">
                <span class="drawer-section-title">工具</span>
                <div class="kv mod-kv with-action tool-kv">
                  <span>Manifest</span>
                  <button type="button" @click="ctx.openManifestEditor">修改</button>
                </div>
              </div>
            </div>
            <div v-else-if="ctx.modTab === '物品'" class="drawer-tab-panel active">
              <section v-if="selectedModHasUncensors" class="drawer-section mod-detail-section mod-uncensor-section" aria-label="解码资源">
                <span class="drawer-section-title">解码资源</span>
                <div v-if="ctx.selectedModUncensors?.loading" class="detail-inline-state">正在读取解码资源...</div>
                <div v-else-if="ctx.selectedModUncensors?.error" class="detail-inline-state">{{ ctx.selectedModUncensors.error }}</div>
                <div v-else-if="!ctx.selectedModUncensors?.entries.length" class="detail-inline-state">暂无解码资源</div>
                <div v-for="(entry, index) in ctx.selectedModUncensors?.entries" v-else :key="index" class="kv mod-kv">
                  <span>{{ uncensorRoleLabels[entry.role] }}</span>
                  <div class="mod-uncensor-label">
                    <strong>{{ entry.name || entry.guid }}</strong>
                    <span v-if="entry.name && entry.name !== entry.guid">{{ entry.guid }}</span>
                  </div>
                </div>
              </section>
              <div v-if="!selectedModHasUncensors || ctx.selectedMod.itemCount > 0 || ctx.selectedModItems.length" class="drawer-section mod-detail-section">
                <span class="drawer-section-title">物品</span>
                <div v-if="ctx.selectedModItemsLoading" class="detail-inline-state">正在加载关联物品...</div>
                <div v-else-if="ctx.selectedModItemsError" class="detail-inline-state">{{ ctx.selectedModItemsError }}</div>
                <div v-else-if="ctx.selectedModItems.length === 0" class="detail-inline-state">暂无关联物品</div>
                <div v-else class="related-item-list">
                  <button v-for="item in ctx.selectedModItems" :key="item.id" type="button" class="related-item" @click="ctx.openModItemInItemBrowser(item)">
                    <span class="related-thumb" :class="ctx.badgeClass(item.status)">
                      <LazyThumbnail v-if="item.thumbnailUrl && (ctx.isStudioItem(item) || item.status === 'ready' || ctx.isMapSceneItem(item))" :src="item.thumbnailUrl" :alt="item.name + ' preview'" />
                      <span v-else>{{ item.status === "ready" ? (ctx.isMapSceneItem(item) ? "MAP" : "PNG") : "MISS" }}</span>
                    </span>
                    <div class="related-item-main">
                      <strong :title="item.name">{{ item.name }}</strong>
                      <p class="subtext mono" :title="ctx.relatedItemCategoryLabel(item)">{{ ctx.relatedItemCategoryLabel(item) }}</p>
                    </div>
                    <span class="badge" :class="ctx.badgeClass(item.status)">{{ item.status }}</span>
                  </button>
                </div>
              </div>
            </div>
            <div v-else class="drawer-tab-panel active">
              <div class="drawer-section mod-detail-section">
                <span class="drawer-section-title">诊断摘要</span>
                <div class="kv mod-kv"><span>扫描状态</span><strong>{{ ctx.selectedMod.status }}</strong></div>
                <div class="kv mod-kv mod-diagnostic-summary"><span>问题说明</span><strong>{{ ctx.selectedModDiagnosticSummary }}</strong></div>
              </div>
              <div class="drawer-section mod-detail-section">
                <span class="drawer-section-title">异常详情</span>
                <div v-if="ctx.unity3dRepairResult" class="detail-inline-state repair-result-state">
                  <template v-if="ctx.unity3dRepairResult.status === 'partial'">部分完成，仍有未处理文件；</template>
                  压缩前 {{ ctx.formatBytes(ctx.unity3dRepairResult.size_before) }}，压缩后 {{ ctx.formatBytes(ctx.unity3dRepairResult.size_after) }}；
                  {{ ctx.unity3dRepairResult.size_delta <= 0 ? "减少" : "增加" }} {{ ctx.formatByteChange(ctx.unity3dRepairResult.size_delta) }}
                  （{{ Math.abs(Number(ctx.unity3dRepairResult.size_change_percent || 0)).toFixed(1) }}%）
                </div>
                <div v-if="ctx.selectedModDiagnosticsLoading" class="detail-inline-state">正在读取诊断...</div>
                <div v-else-if="ctx.selectedModDiagnosticsError" class="detail-inline-state">{{ ctx.selectedModDiagnosticsError }}</div>
                <div v-else-if="!ctx.selectedModDiagnostics || ctx.selectedModDiagnosticGroups.length === 0" class="detail-inline-state diagnostic-empty-state">未发现异常</div>
                <div v-else class="diagnostic-list">
                  <article v-for="issue in ctx.selectedModDiagnosticGroups" :key="issue.type + ':' + issue.path" class="diagnostic-card">
                    <div class="diagnostic-card-head">
                      <strong>{{ issue.title }}</strong>
                      <span class="badge" :class="ctx.badgeClass(issue.badgeStatus)">{{ issue.affected_count }} {{ issue.type === 'unity3d' ? '件物品' : '项' }}</span>
                    </div>
                    <div v-if="issue.type === 'unity3d' && ['missing', 'in_game', 'not_in_mod'].includes(issue.status)" class="kv mod-kv unity3d-file-kv">
                      <span>引用路径</span><strong class="mono">{{ issue.path }}</strong>
                    </div>
                    <div v-if="issue.referenceUsage" class="kv mod-kv unity3d-file-kv">
                      <span>资源用途</span><strong>{{ issue.referenceUsage }}</strong>
                    </div>
                    <div v-if="issue.other_zipmods?.length" class="kv mod-kv unity3d-file-kv">
                      <span>提供模组</span>
                      <strong class="diagnostic-provider-list" :title="issue.other_zipmods.map(provider => provider.path).join('\n')">{{ issue.other_zipmods.map(provider => ctx.diagnosticFileName(provider.path)).join('\n') }}</strong>
                    </div>
                    <div v-else-if="issue.type === 'unity3d' && ['in_game', 'not_in_mod'].includes(issue.status)" class="kv mod-kv unity3d-file-kv">
                      <span>资源来源</span><strong>{{ issue.source === 'other_zipmod' ? '其它 zipmod' : '游戏目录' }}</strong>
                    </div>
                    <div v-if="issue.type === 'unity3d' && ['in_game', 'not_in_mod'].includes(issue.status) && issue.game_path" class="kv mod-kv unity3d-file-kv">
                      <span>游戏目录路径</span><strong class="mono">{{ issue.game_path }}</strong>
                    </div>
                    <div v-if="issue.type === 'unity3d' && issue.affected_items?.length" class="kv mod-kv unity3d-file-kv">
                      <span>受影响物品</span>
                      <div class="affected-items">
                        <span v-for="item in issue.affected_items" :key="item.id" class="badge neutral">{{ item.name || item.item_id }}</span>
                      </div>
                    </div>
                    <div v-else-if="issue.type !== 'thumbnail'" class="affected-items">
                      <span v-for="item in issue.affected_items" :key="item.id" class="badge neutral">{{ item.name || item.item_id }}</span>
                    </div>
                    <button
                      v-if="issue.type === 'manifest_author'"
                      type="button"
                      class="diagnostic-action"
                      @click="ctx.openManifestAuthorPrompt(issue)"
                    >
                      补作者
                    </button>
                    <div v-if="issue.type === 'thumbnail'" class="thumbnail-repair-list">
                      <div v-for="item in issue.affected_items" :key="item.id" class="thumbnail-repair-item">
                        <div class="thumbnail-repair-main">
                          <strong>{{ item.name || item.item_id }}</strong>
                          <p v-if="item.thumbnail_error_detail || item.thumbnail_error" class="subtext diagnostic-detail">
                            {{ ctx.thumbnailIssueReason(item) }}
                          </p>
                        </div>
                        <button
                          type="button"
                          class="diagnostic-action"
                          :disabled="ctx.repairingThumbnailItemId === item.id"
                          @click="ctx.repairThumbnailItem(item)"
                        >
                          {{ ctx.repairingThumbnailItemId === item.id ? "导入中..." : "选择图片" }}
                        </button>
                      </div>
                    </div>
                    <button
                      v-if="issue.type === 'duplicate_zipmod'"
                      type="button"
                      class="diagnostic-action"
                      :disabled="ctx.cleaningDuplicateZipmods"
                      @click="ctx.openDuplicateZipmodPrompt(issue)"
                    >
                      管理重复模组
                    </button>
                    <button
                      v-if="['copy_into_zipmod', 'copy_from_other_zipmod', 'move_from_other_zipmod'].includes(issue.repair_action)"
                      type="button"
                      class="diagnostic-action"
                      :disabled="ctx.repairingUnity3dPath === issue.path"
                      @click="ctx.repairUnity3dIssue(issue)"
                    >
                      {{ ctx.repairingUnity3dPath === issue.path ? "正在补入..." : issue.repair_action === 'copy_from_other_zipmod' ? "复制补入 zipmod" : "剪切补入 zipmod" }}
                    </button>
                    <button
                      v-if="issue.repair_action === 'repack_unity3d_lzma'"
                      type="button"
                      class="diagnostic-action"
                      :disabled="ctx.repairingUnity3dPath === issue.path"
                      @click="ctx.repairUnity3dIssue(issue)"
                    >
                      {{ ctx.repairingUnity3dPath === issue.path ? "正在重压缩..." : "重压缩" }}
                    </button>
                  </article>
                </div>
                <button
                  v-if="ctx.selectedModCanDelete"
                  type="button"
                  class="diagnostic-action"
                  @click="ctx.deleteSelectedMod"
                >
                  删除模组
                </button>
              </div>
            </div>
          </template>
        </div>
      </aside>
    </div>
  </section>
  <Teleport to="body">
    <div
      v-if="ctx.modContextMenu?.open"
      class="item-context-backdrop"
      @mousedown.self="ctx.closeModContextMenu"
      @contextmenu.prevent
    >
      <div
        class="item-context-menu mod-context-menu"
        :style="{ left: `${ctx.modContextMenu.x}px`, top: `${ctx.modContextMenu.y}px` }"
        role="menu"
        aria-label="模组快捷工具"
        @mousedown.stop
      >
        <div class="item-context-heading">模组快捷工具</div>
        <div class="item-context-name" :title="ctx.modContextMenu.mod?.name">{{ ctx.modContextMenu.mod?.name }}</div>
        <button type="button" class="item-context-action" role="menuitem" @click="ctx.openModContextFolder">定位模组文件</button>
        <button type="button" class="item-context-action" role="menuitem" @click="ctx.openModContextManifest">修改 Manifest</button>
        <button
          type="button"
          class="item-context-action danger-context-action"
          role="menuitem"
          @click="ctx.openModContextDelete"
        >
          删除模组
        </button>
      </div>
    </div>
    <div
      v-if="ctx.itemContextMenu?.open"
      class="item-context-backdrop"
      @mousedown.self="ctx.closeItemContextMenu"
      @contextmenu.prevent
    >
      <div class="item-context-menu" :style="{ left: `${ctx.itemContextMenu.x}px`, top: `${ctx.itemContextMenu.y}px` }" role="menu" @mousedown.stop>
        <div class="item-context-heading">物品操作</div>
        <div class="item-context-name" :title="ctx.itemContextMenu.item?.name">{{ ctx.itemContextMenu.item?.name }}</div>
        <button
          v-if="ctx.itemGameApplyVisible(ctx.itemContextMenu.item)"
          type="button"
          class="item-context-action primary-context-action"
          role="menuitem"
          :disabled="ctx.itemGameApply?.busy"
          @click="ctx.requestItemGameApply"
        >
          {{ ctx.itemGameApplyLabel(ctx.itemContextMenu.item) }}
        </button>
        <div v-if="!ctx.itemGameApplySpec(ctx.itemContextMenu.item).supported" class="item-context-boundary">
          {{ ctx.itemGameApplySpec(ctx.itemContextMenu.item).reason }}
        </div>
        <div v-if="!ctx.itemContextMenu.item?.isBuiltin" class="item-context-source-row">
          <button type="button" class="item-context-action" role="menuitem" @click="ctx.locateSourceMod(ctx.itemContextMenu.item); ctx.closeItemContextMenu()">定位所属模组</button>
          <button
            type="button"
            class="item-context-folder-button"
            role="menuitem"
            aria-label="打开所属模组文件夹并选中文件"
            title="打开所属模组文件夹并选中文件"
            @click.stop="ctx.openItemSourceModInFolder(ctx.itemContextMenu.item)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
              <path d="M3 7V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v2M3 7v12a1 1 0 0 0 1 1h15a1 1 0 0 0 1-.8L22 10H7l-3 9" />
            </svg>
          </button>
        </div>
        <button
          v-if="!ctx.itemContextMenu.item?.isBuiltin"
          type="button"
          class="item-context-action danger-context-action"
          role="menuitem"
          :disabled="ctx.deletingItemId === ctx.itemContextMenu.item?.id"
          @click="ctx.requestDeleteItemFromContextMenu"
        >
          删除物品
        </button>
      </div>
    </div>
    <div
      v-if="ctx.assemblyAccessoryPartMenu?.open"
      class="item-context-backdrop"
      @mousedown.self="ctx.closeAssemblyAccessoryPartMenu"
      @contextmenu.prevent
    >
      <div
        class="item-context-menu assembly-accessory-part-menu"
        :style="{ left: `${ctx.assemblyAccessoryPartMenu.x}px`, top: `${ctx.assemblyAccessoryPartMenu.y}px` }"
        role="menu"
        aria-label="选择饰品部位"
        @mousedown.stop
      >
        <div class="item-context-heading">饰品部位</div>
        <div class="item-context-name">应用到该配饰栏</div>
        <div class="assembly-accessory-part-grid">
          <button
            v-for="option in ctx.gameAccessoryPartOptions"
            :key="option.categoryNo"
            type="button"
            class="assembly-accessory-part-option"
            :class="{ selected: ctx.assemblyAccessoryPartMenu.categoryNo === option.categoryNo }"
            role="menuitem"
            @click="assignAccessoryPart(option.categoryNo)"
          >
            {{ option.label }}
          </button>
        </div>
      </div>
    </div>
    <div v-if="ctx.itemAccessoryPrompt?.open" class="prompt-backdrop" @click.self="ctx.closeItemAccessoryPrompt">
      <div class="prompt-panel game-item-slot-panel" role="dialog" aria-modal="true" aria-labelledby="game-item-slot-title">
        <strong id="game-item-slot-title">应用饰品到游戏角色</strong>
        <p>请选择角色制作器中的配饰槽。这个操作只改变当前角色，不会写入物品库或角色卡；请确认正在运行的 HS2 就是当前选择的游戏目录。</p>
        <div class="game-item-target" :title="ctx.itemAccessoryPrompt.item?.name">
          <span>目标物品</span>
          <strong>{{ ctx.itemAccessoryPrompt.item?.name }}</strong>
        </div>
        <label class="game-item-slot-field">
          <span>角色配饰槽</span>
          <select v-model.number="ctx.itemAccessoryPrompt.slotNo">
            <option v-for="option in ctx.gameAccessorySlotOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
        <div class="game-item-boundary-note">
          {{ ctx.itemGameApplySpec(ctx.itemAccessoryPrompt.item).isBuiltin
            ? '原版物品会使用 CategoryNo + 原版 ID 直接校验游戏列表；不会按名称猜测。'
            : '插件会用模组 GUID + 类别 + CSV slot 严格解析游戏运行时 ID；映射不唯一时会拒绝执行。' }}
        </div>
        <div v-if="ctx.itemAccessoryPrompt.error" class="prompt-error">{{ ctx.itemAccessoryPrompt.error }}</div>
        <div class="prompt-actions">
          <button type="button" :disabled="ctx.itemAccessoryPrompt.busy" @click="ctx.closeItemAccessoryPrompt">取消</button>
          <button class="primary" type="button" :disabled="ctx.itemAccessoryPrompt.busy || ctx.itemGameApply?.busy" @click="ctx.confirmItemAccessoryApply">
            {{ ctx.itemAccessoryPrompt.busy ? "正在换装…" : "应用到当前角色" }}
          </button>
        </div>
      </div>
    </div>
    <div v-if="ctx.itemFacePrompt?.open" class="prompt-backdrop" @click.self="ctx.closeItemFacePrompt">
      <div class="prompt-panel game-item-slot-panel" role="dialog" aria-modal="true" aria-labelledby="game-item-face-title">
        <strong id="game-item-face-title">应用面部物品到游戏角色</strong>
        <p>请选择左眼或右眼。这个操作只改变当前角色，不会写入物品库或角色卡；请确认正在运行的 HS2 就是当前选择的游戏目录。</p>
        <div class="game-item-target" :title="ctx.itemFacePrompt.item?.name">
          <span>目标物品</span>
          <strong>{{ ctx.itemFacePrompt.item?.name }}</strong>
        </div>
        <label class="game-item-slot-field">
          <span>眼别</span>
          <select v-model.number="ctx.itemFacePrompt.facePartNo">
            <option :value="0">左眼</option>
            <option :value="1">右眼</option>
          </select>
        </label>
        <div class="game-item-boundary-note">
          {{ ctx.itemGameApplySpec(ctx.itemFacePrompt.item).isBuiltin
            ? '原版物品会使用 CategoryNo + 原版 ID 直接校验游戏列表；不会按名称猜测。'
            : '插件会用模组 GUID + 类别 + CSV slot 严格解析游戏运行时 ID；映射不唯一时会拒绝执行。' }}
        </div>
        <div v-if="ctx.itemFacePrompt.error" class="prompt-error">{{ ctx.itemFacePrompt.error }}</div>
        <div class="prompt-actions">
          <button type="button" :disabled="ctx.itemFacePrompt.busy" @click="ctx.closeItemFacePrompt">取消</button>
          <button class="primary" type="button" :disabled="ctx.itemFacePrompt.busy || ctx.itemGameApply?.busy" @click="ctx.confirmItemFaceApply">
            {{ ctx.itemFacePrompt.busy ? "正在换装…" : "应用到当前角色" }}
          </button>
        </div>
      </div>
    </div>
    <div v-if="ctx.itemBodyPrompt?.open" class="prompt-backdrop" @click.self="ctx.closeItemBodyPrompt">
      <div class="prompt-panel game-item-slot-panel" role="dialog" aria-modal="true" aria-labelledby="game-item-body-title">
        <strong id="game-item-body-title">应用身体物品到游戏角色</strong>
        <p>普通身体物品会直接应用；身体彩绘请选择目标彩绘层。这个操作只改变当前角色，不会写入物品库或角色卡。</p>
        <div class="game-item-target" :title="ctx.itemBodyPrompt.item?.name">
          <span>目标物品</span>
          <strong>{{ ctx.itemBodyPrompt.item?.name }}</strong>
        </div>
        <label v-if="ctx.itemGameApplySpec(ctx.itemBodyPrompt.item).type === 'body' && ['8', '313'].includes(String(ctx.itemGameApplySpec(ctx.itemBodyPrompt.item).categoryNo))" class="game-item-slot-field">
          <span>彩绘层</span>
          <select v-model.number="ctx.itemBodyPrompt.bodyPartNo">
            <option v-for="option in ctx.GAME_BODY_PAINT_SLOT_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
        </label>
        <div class="game-item-boundary-note">
          {{ ctx.itemGameApplySpec(ctx.itemBodyPrompt.item).isBuiltin
            ? '原版物品会使用 CategoryNo + 原版 ID 直接校验游戏列表；不会按名称猜测。'
            : '插件会用模组 GUID + 类别 + CSV slot 严格解析游戏运行时 ID；映射不唯一时会拒绝执行。' }}
        </div>
        <div v-if="ctx.itemBodyPrompt.error" class="prompt-error">{{ ctx.itemBodyPrompt.error }}</div>
        <div class="prompt-actions">
          <button type="button" :disabled="ctx.itemBodyPrompt.busy" @click="ctx.closeItemBodyPrompt">取消</button>
          <button class="primary" type="button" :disabled="ctx.itemBodyPrompt.busy || ctx.itemGameApply?.busy" @click="ctx.confirmItemBodyApply">
            {{ ctx.itemBodyPrompt.busy ? "正在换装…" : "应用到当前角色" }}
          </button>
        </div>
      </div>
    </div>
    <div v-if="ctx.itemMapPrompt?.open" class="prompt-backdrop" @click.self="ctx.closeItemMapPrompt">
      <div class="prompt-panel game-item-slot-panel" role="dialog" aria-modal="true" aria-labelledby="game-item-map-title">
        <strong id="game-item-map-title">替换 H 场景地图</strong>
        <p>将当前地图加载到正在运行的 H 场景。这个操作只改变游戏当前场景，不会修改物品库或地图文件。</p>
        <div class="game-item-target" :title="ctx.itemMapPrompt.item?.name">
          <span>目标地图</span>
          <strong>{{ ctx.itemMapPrompt.item?.name }}</strong>
        </div>
        <div class="game-item-boundary-note">请先进入 H 场景并保持游戏运行；地图加载和 H 点位刷新可能需要几秒钟。</div>
        <div v-if="ctx.itemMapPrompt.error" class="prompt-error">{{ ctx.itemMapPrompt.error }}</div>
        <div class="prompt-actions">
          <button type="button" :disabled="ctx.itemMapPrompt.busy" @click="ctx.closeItemMapPrompt">取消</button>
          <button class="primary" type="button" :disabled="ctx.itemMapPrompt.busy || ctx.itemGameApply?.busy" @click="ctx.confirmItemMapApply">
            {{ ctx.itemMapPrompt.busy ? "正在替换…" : "替换当前地图" }}
          </button>
        </div>
      </div>
    </div>
    <div v-if="thumbnailChoiceOpen" class="prompt-backdrop" @click.self="thumbnailChoiceOpen = false">
      <div class="prompt-panel thumbnail-rebuild-panel" role="dialog" aria-modal="true" aria-labelledby="thumbnail-rebuild-title">
        <strong id="thumbnail-rebuild-title">重建物品缩略图</strong>
        <p>选择图片来源。两种方式都会写入当前 zipmod 并更新物品 CSV。</p>
        <div class="thumbnail-source-options">
          <button type="button" class="thumbnail-source-card" :disabled="thumbnailChoiceBusy" @click="importThumbnailFromFile">
            <span class="thumbnail-source-index">01</span>
            <strong>从外部导入</strong>
            <small>选择一张本地 PNG 图片</small>
          </button>
          <button type="button" class="thumbnail-source-card preview-source" :disabled="thumbnailCaptureDisabled" @click="importThumbnailFromPreview">
            <span class="thumbnail-source-index">02</span>
            <strong>{{ thumbnailChoiceBusy ? "正在生成…" : "使用 3D 截图" }}</strong>
            <small>{{ modelPreviewReady ? "采用当前旋转与缩放视角" : "请先加载上方 3D 模型" }}</small>
          </button>
        </div>
        <div v-if="thumbnailChoiceError" class="prompt-error">{{ thumbnailChoiceError }}</div>
        <div class="prompt-actions">
          <button type="button" :disabled="thumbnailChoiceBusy" @click="thumbnailChoiceOpen = false">取消</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.mod-uncensor-label {
  display: grid;
  gap: 3px;
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
