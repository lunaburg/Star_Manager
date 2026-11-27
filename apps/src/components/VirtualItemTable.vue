<script setup>
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, reactive, ref, watch } from "vue";
import LazyThumbnail from "./LazyThumbnail.vue";

const props = defineProps({
  rows: { type: Array, default: () => [] },
  selectedId: { type: [String, Number], default: null },
  badgeClass: { type: Function, required: true },
  isMapSceneItem: { type: Function, required: true }
});

const emit = defineEmits(["item-click", "item-dblclick", "item-contextmenu", "scroll", "visible-range"]);

const viewportElement = ref(null);
const viewport = reactive({
  scrollTop: 0,
  height: 0
});

const ROW_HEIGHT = 60;
const OVERSCAN_ROWS = 8;
const columns = "70px 70px minmax(160px, 1.55fr) minmax(72px, .6fr) minmax(120px, 1fr) minmax(180px, 1.6fr)";

let resizeObserver = null;
let viewportRaf = 0;
let viewportActive = false;

defineExpose({
  getScrollElement: () => viewportElement.value
});

function scheduleViewportUpdate() {
  if (!viewportActive || viewportRaf) return;
  viewportRaf = window.requestAnimationFrame(() => {
    viewportRaf = 0;
    if (updateViewport()) emitVisibleRange();
  });
}

function updateViewport() {
  if (!viewportActive || !viewportElement.value?.isConnected) return false;
  if (!viewportElement.value.clientHeight) return false;
  viewport.scrollTop = viewportElement.value.scrollTop;
  viewport.height = viewportElement.value.clientHeight;
  return true;
}

const totalHeight = computed(() => props.rows.length * ROW_HEIGHT);
const firstVisibleRow = computed(() => Math.max(
  0,
  Math.floor(Math.max(0, viewport.scrollTop) / ROW_HEIGHT) - OVERSCAN_ROWS
));
const lastVisibleRow = computed(() => Math.min(
  props.rows.length,
  Math.ceil(Math.max(0, viewport.scrollTop + viewport.height) / ROW_HEIGHT) + OVERSCAN_ROWS
));
const visibleEntries = computed(() => Array.from(
  { length: Math.max(0, lastVisibleRow.value - firstVisibleRow.value) },
  (_, index) => ({
    row: props.rows[firstVisibleRow.value + index] || null,
    index: firstVisibleRow.value + index
  })
));
const offsetTop = computed(() => firstVisibleRow.value * ROW_HEIGHT);

function emitVisibleRange() {
  if (!viewportActive || !viewportElement.value?.isConnected) return;
  emit("visible-range", {
    start: firstVisibleRow.value,
    end: lastVisibleRow.value
  });
}

function isSelected(row) {
  if (props.selectedId == null) return false;
  return String(props.selectedId) === String(row?.id);
}

function handleScroll(event) {
  emit("scroll", event);
  scheduleViewportUpdate();
}

function bindViewport() {
  if (viewportActive) return;
  const target = viewportElement.value;
  if (!target) return;
  viewportActive = true;
  target.addEventListener("scroll", handleScroll, { passive: true });
  resizeObserver = typeof ResizeObserver === "function"
    ? new ResizeObserver(scheduleViewportUpdate)
    : null;
  resizeObserver?.observe(target);
  updateViewport();
  window.addEventListener("resize", scheduleViewportUpdate, { passive: true });
  scheduleViewportUpdate();
}

onMounted(() => {
  bindViewport();
  void nextTick(emitVisibleRange);
});

function unbindViewport() {
  viewportActive = false;
  if (viewportRaf) window.cancelAnimationFrame(viewportRaf);
  viewportRaf = 0;
  viewportElement.value?.removeEventListener("scroll", handleScroll);
  resizeObserver?.disconnect();
  resizeObserver = null;
  window.removeEventListener("resize", scheduleViewportUpdate);
}

onActivated(bindViewport);
onDeactivated(unbindViewport);
onBeforeUnmount(unbindViewport);

watch(
  () => [props.rows.length, firstVisibleRow.value, lastVisibleRow.value],
  () => {
    void nextTick(() => {
      updateViewport();
      emitVisibleRange();
    });
  }
);
</script>

<template>
  <div
    class="item-table-virtual-canvas glass-surface--compact"
    role="table"
    aria-label="物品表格"
    :style="{ '--item-table-columns': columns }"
  >
    <div class="item-table-virtual-header glass-surface--compact" role="row">
      <span role="columnheader">状态</span>
      <span role="columnheader">缩略图</span>
      <span role="columnheader">物品名</span>
      <span role="columnheader">Kind</span>
      <span role="columnheader">作者</span>
      <span role="columnheader">来源模组</span>
    </div>

    <div
      ref="viewportElement"
      class="item-table-virtual-viewport"
      role="rowgroup"
    >
      <div
        class="item-table-virtual-scroll-canvas"
        :style="{ height: `${totalHeight}px` }"
      >
        <div
          class="item-table-virtual-body"
          role="presentation"
          :style="{ transform: `translateY(${offsetTop}px)` }"
        >
          <div
            v-for="entry in visibleEntries"
            :key="(entry.row ? `${entry.row.sourceType}:${entry.row.id}` : `placeholder:${entry.index}`)"
            v-memo="[entry.row, isSelected(entry.row)]"
            class="item-table-virtual-row"
            :data-item-key="entry.row ? `${entry.row.sourceType || 'mod'}:${entry.row.id}` : undefined"
            :class="[
              { selected: isSelected(entry.row), 'builtin-item-row': entry.row?.isBuiltin, 'item-row-loading': !entry.row },
              entry.row ? props.badgeClass(entry.row.status) : ''
            ]"
            role="row"
            @click="entry.row && emit('item-click', entry.row)"
            @dblclick="entry.row && emit('item-dblclick', entry.row)"
            @contextmenu.prevent="entry.row && emit('item-contextmenu', entry.row, $event)"
          >
            <template v-if="entry.row">
              <span class="item-table-virtual-cell" role="cell">
                <span class="badge" :class="props.badgeClass(entry.row.status)">{{ entry.row.status }}</span>
              </span>
              <span class="item-table-virtual-cell" role="cell">
                <span class="item-thumb" :class="props.badgeClass(entry.row.status)">
                  <LazyThumbnail
                    v-if="entry.row.thumbnailUrl && (entry.row.isStudio || entry.row.status === 'ready' || props.isMapSceneItem(entry.row))"
                    :src="entry.row.thumbnailUrl"
                    :alt="entry.row.name + ' preview'"
                    :eager="entry.index < 24"
                  />
                  <span v-else>{{ entry.row.status === 'ready' ? (props.isMapSceneItem(entry.row) ? 'MAP' : 'PNG') : 'MISS' }}</span>
                </span>
              </span>
              <span class="item-table-virtual-cell" role="cell"><span class="text-ellipsis">{{ entry.row.name }}</span></span>
              <span class="item-table-virtual-cell" role="cell">{{ entry.row.kind }}</span>
              <span class="item-table-virtual-cell" role="cell">{{ entry.row.author }}</span>
              <span class="item-table-virtual-cell" role="cell">
                <span class="item-source-cell">
                  <span class="text-ellipsis" :title="entry.row.sourceMod">{{ entry.row.sourceMod }}</span>
                </span>
              </span>
            </template>
            <template v-else>
              <span class="item-table-virtual-cell item-table-loading-label" role="cell"></span>
              <span class="item-table-virtual-cell" role="cell"></span>
              <span class="item-table-virtual-cell" role="cell"></span>
              <span class="item-table-virtual-cell" role="cell"></span>
              <span class="item-table-virtual-cell" role="cell"></span>
              <span class="item-table-virtual-cell" role="cell"></span>
            </template>
          </div>
        </div>
      </div>
      <slot />
    </div>
  </div>
</template>
