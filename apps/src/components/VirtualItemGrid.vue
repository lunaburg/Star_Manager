<script setup>
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, reactive, ref, watch } from "vue";
import LazyThumbnail from "./LazyThumbnail.vue";

const props = defineProps({
  rows: { type: Array, default: () => [] },
  selectedId: { type: [String, Number], default: null },
  badgeClass: { type: Function, required: true },
  isMapSceneItem: { type: Function, required: true }
});

const emit = defineEmits(["item-click", "item-dblclick", "item-contextmenu", "visible-range"]);

const canvas = ref(null);
const viewport = reactive({
  scrollTop: 0,
  height: 0,
  width: 0
});
const metrics = reactive({
  columns: 1,
  cardHeight: 140,
  rowHeight: 142
});

let scrollParent = null;
let resizeObserver = null;
let viewportRaf = 0;
let viewportActive = false;

function findScrollParent(element) {
  let parent = element?.parentElement || null;
  while (parent) {
    const styles = window.getComputedStyle(parent);
    if (/(auto|scroll|overlay)/i.test(`${styles.overflowY} ${styles.overflow}`)) return parent;
    parent = parent.parentElement;
  }
  return null;
}

function scheduleViewportUpdate() {
  if (!viewportActive || viewportRaf) return;
  viewportRaf = window.requestAnimationFrame(() => {
    viewportRaf = 0;
    if (updateViewport()) emitVisibleRange();
  });
}

function updateViewport() {
  if (!viewportActive || !canvas.value?.isConnected || !scrollParent?.isConnected) return false;
  if (!scrollParent.clientWidth || !scrollParent.clientHeight) return false;
  viewport.scrollTop = scrollParent.scrollTop;
  viewport.height = scrollParent.clientHeight;
  viewport.width = scrollParent.clientWidth;

  const contentWidth = Math.max(0, viewport.width - 12);
  metrics.columns = Math.max(1, Math.floor((contentWidth + 2) / 106));
  const cardWidth = Math.max(104, (contentWidth - (metrics.columns - 1) * 2) / metrics.columns);
  metrics.cardHeight = Math.ceil(cardWidth + 20);
  metrics.rowHeight = metrics.cardHeight + 2;
  return true;
}

const rowCount = computed(() => Math.ceil(props.rows.length / metrics.columns));
const totalHeight = computed(() => Math.max(12, 12 + rowCount.value * metrics.rowHeight));
const startRow = computed(() => Math.max(0, Math.floor(viewport.scrollTop / metrics.rowHeight) - 4));
const endRow = computed(() => Math.min(
  rowCount.value,
  Math.ceil((viewport.scrollTop + viewport.height) / metrics.rowHeight) + 4
));
const visibleEntries = computed(() => {
  const start = startRow.value * metrics.columns;
  const end = Math.min(props.rows.length, endRow.value * metrics.columns);
  return Array.from({ length: Math.max(0, end - start) }, (_, index) => ({
    row: props.rows[start + index] || null,
    index: start + index
  }));
});
const offsetTop = computed(() => startRow.value * metrics.rowHeight);

function emitVisibleRange() {
  if (!viewportActive || !canvas.value?.isConnected) return;
  const start = startRow.value * metrics.columns;
  const end = Math.min(props.rows.length, endRow.value * metrics.columns);
  emit("visible-range", { start, end });
}

function isSelected(row) {
  if (props.selectedId == null) return false;
  return String(props.selectedId) === String(row?.id);
}

function handleScroll() {
  scheduleViewportUpdate();
}

function bindViewport() {
  if (viewportActive) return;
  scrollParent = findScrollParent(canvas.value);
  if (!scrollParent) return;
  viewportActive = true;
  scrollParent.addEventListener("scroll", handleScroll, { passive: true });
  resizeObserver = typeof ResizeObserver === "function"
    ? new ResizeObserver(scheduleViewportUpdate)
    : null;
  resizeObserver?.observe(scrollParent);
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
  scrollParent?.removeEventListener("scroll", handleScroll);
  resizeObserver?.disconnect();
  resizeObserver = null;
  scrollParent = null;
  window.removeEventListener("resize", scheduleViewportUpdate);
}

onActivated(bindViewport);
onDeactivated(unbindViewport);
onBeforeUnmount(unbindViewport);

watch(
  () => [
    props.rows.length,
    startRow.value,
    endRow.value,
    metrics.columns,
  ],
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
    ref="canvas"
    class="compact-item-virtual-canvas glass-surface--compact"
    :style="{ height: `${totalHeight}px` }"
  >
    <div
      class="compact-item-grid compact-item-grid--virtual glass-surface--compact"
      role="list"
      aria-label="物品紧凑视图"
      :style="{
        transform: `translateY(${offsetTop}px)`,
        '--compact-item-card-height': `${metrics.cardHeight}px`,
        '--compact-item-row-height': `${metrics.rowHeight}px`
      }"
    >
      <button
        v-for="entry in visibleEntries"
        :key="(entry.row ? `${entry.row.sourceType}:${entry.row.id}` : `placeholder:${entry.index}`)"
        v-memo="[entry.row, isSelected(entry.row)]"
        type="button"
        class="compact-item-card"
        :data-item-key="entry.row ? `${entry.row.sourceType || 'mod'}:${entry.row.id}` : undefined"
        :class="[
          { 'compact-item-card--loading': !entry.row },
          { selected: isSelected(entry.row) },
          entry.row ? props.badgeClass(entry.row.status) : '',
          { 'is-builtin': entry.row?.isBuiltin }
        ]"
        :disabled="!entry.row"
        :title="entry.row ? `${entry.row.name}\n${entry.row.kind}\n${entry.row.author} · ${entry.row.sourceMod}` : '正在读取物品信息'"
        role="listitem"
        @click="entry.row && emit('item-click', entry.row)"
        @dblclick="entry.row && emit('item-dblclick', entry.row)"
        @contextmenu.prevent="entry.row && emit('item-contextmenu', entry.row, $event)"
      >
        <template v-if="entry.row">
          <span class="compact-item-image">
          <LazyThumbnail
            v-if="entry.row.thumbnailUrl && (entry.row.isStudio || entry.row.status === 'ready' || props.isMapSceneItem(entry.row))"
            :src="entry.row.thumbnailUrl"
            :alt="entry.row.name + ' preview'"
            :eager="entry.index < 24"
          />
          <span v-else class="compact-item-placeholder">
            <b>{{ entry.row.status === 'ready' ? (props.isMapSceneItem(entry.row) ? 'MAP' : 'PNG') : 'MISS' }}</b>
            <small>{{ entry.row.status }}</small>
          </span>
          </span>
          <span v-if="entry.row.status !== 'ready'" class="compact-item-status">{{ entry.row.status }}</span>
          <span v-if="entry.row.isBuiltin" class="compact-item-source">本体</span>
          <span class="compact-item-name">{{ entry.row.name }}</span>
        </template>
        <span v-else class="compact-item-loading-label" aria-hidden="true"></span>
      </button>
    </div>
  </div>
</template>
