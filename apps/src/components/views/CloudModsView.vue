<script setup>
import { computed, nextTick, reactive, ref, shallowRef, watch } from "vue";

const { ctx } = defineProps({ ctx: { type: Object, required: true } });
const defaultSource = "betterrepack";
const entries = shallowRef([]);
const source = ref(defaultSource);
const guidSearch = ref("");
const selectedAuthor = ref(null);
const authorQuery = ref("");
const authorOpen = ref(false);
const authorActiveIndex = ref(-1);
const authorInput = ref(null);
const authorList = ref(null);
const page = ref(1);
const pageInput = ref("1");
const tableViewport = ref(null);
const loading = ref(false);
const loadError = ref("");
const missingCovers = reactive(new Set());
const coverRevision = ref(0);
const activeDownloads = reactive(new Map());
const activeUninstalls = reactive(new Set());
const actionErrors = reactive(new Map());
const downloadBatch = ref([]);
const downloadBatchSize = 3;
let catalogRequest = 0;
let reorderCatalog = true;

const pageSize = 50;
const authors = computed(() => [...new Set(entries.value.map((entry) => entry.author.trim()))]
  .sort((a, b) => a.localeCompare(b)));
const authorSuggestions = computed(() => {
  const query = authorQuery.value === selectedAuthor.value ? "" : authorQuery.value.trim().toLowerCase();
  return query ? authors.value.filter((author) => author.toLowerCase().includes(query)) : [null, ...authors.value];
});
const matchingEntries = computed(() => {
  const guid = guidSearch.value.trim().toLowerCase();
  const author = selectedAuthor.value;
  return entries.value.filter((entry) => (
    (!guid || entry.guid.toLowerCase().includes(guid))
    && (author === null || entry.author.trim() === author)
  ));
});
const hasFilters = computed(() => Boolean(guidSearch.value.trim() || selectedAuthor.value !== null));
const totalPages = computed(() => Math.max(1, Math.ceil(matchingEntries.value.length / pageSize)));
const visibleEntries = computed(() => matchingEntries.value.slice((page.value - 1) * pageSize, page.value * pageSize));
const tasksById = computed(() => new Map(ctx.recentTasks.map((record) => [record.id, record.task])));
const waitingDownloads = computed(() => [...activeDownloads.values()].filter((transfer) => transfer.waiting));
const downloadQueue = computed(() => [...activeDownloads.values()]
  .map((transfer) => ({ transfer, task: tasksById.value.get(transfer.taskId) })));
const batchIsDownloading = computed(() => downloadBatch.value.some((transfer) => {
  if (transfer.finished) return false;
  const task = tasksById.value.get(transfer.taskId);
  return !task || (task.phase !== "install" && !["completed", "failed", "cancelled"].includes(task.status));
}));
const visibleRows = computed(() => visibleEntries.value.map((entry) => {
  const key = entryKey(entry);
  const id = installKey(ctx.paths.gameDir, entry);
  const transfer = activeDownloads.get(id);
  const thisTransfer = transfer?.source === source.value && transfer.entryKey === key ? transfer : null;
  return {
    entry,
    key,
    waiting: thisTransfer?.waiting,
    downloading: thisTransfer && !thisTransfer.waiting,
    busy: Boolean(transfer) || activeUninstalls.has(id),
    cancelling: thisTransfer?.cancelRequested,
    coverUrl: entry.installed && entry.local_zipmod_id ? coverAssetUrl(entry.local_zipmod_id) : "",
    task: thisTransfer ? tasksById.value.get(thisTransfer.taskId) : null,
    error: actionErrors.get(actionKey(source.value, key)),
  };
}));
const canInstall = computed(() => ctx.backendStatus === "ready" && ctx.gameDirStatus === "目录有效");
const canDownloadPage = computed(() => canInstall.value && visibleRows.value.some(({ entry, busy }) => isDownloadable(entry) && !busy));

watch([waitingDownloads, batchIsDownloading, () => ctx.backendStatus], startWaitingDownloads);
watch([guidSearch, selectedAuthor], () => changePage(1));
watch(authors, (options) => {
  if (selectedAuthor.value !== null && !options.includes(selectedAuthor.value)) selectAuthor(null);
});
watch(totalPages, (total) => { if (page.value > total) changePage(total); });
watch([() => ctx.activeView, () => ctx.backendStatus, () => ctx.paths.gameDir], ([view, status, gameDir], previous) => {
  if (previous.length && gameDir !== previous[2]) {
    catalogRequest += 1;
    reorderCatalog = true;
    loading.value = false;
    actionErrors.clear();
    missingCovers.clear();
    entries.value = entries.value.map((entry) => ({ ...entry, installed: false, local_zipmod_id: null, conflicting_version: null }));
  }
  if (view !== "cloud-mods") return;
  if (previous[0] !== view && source.value !== defaultSource) {
    changeSource(defaultSource);
  } else if (status === "ready") {
    void loadCatalog();
  }
}, { immediate: true });

function changePage(nextPage) {
  page.value = nextPage;
  pageInput.value = String(nextPage);
  if (tableViewport.value) tableViewport.value.scrollTop = 0;
}

function applyPageInput(event) {
  if (event.isComposing || event.keyCode === 229) return;
  const text = pageInput.value.trim().normalize("NFKC");
  const target = /^[0-9]+$/.test(text) ? Math.min(totalPages.value, Math.max(1, Number(text))) : page.value;
  if (target !== page.value) changePage(target);
  else resetPageInput();
}

function resetPageInput() {
  pageInput.value = String(page.value);
}

function openAuthorList() {
  authorOpen.value = true;
  authorActiveIndex.value = -1;
}

function closeAuthorList() {
  authorOpen.value = false;
  authorActiveIndex.value = -1;
  authorQuery.value = selectedAuthor.value ?? "";
}

function selectAuthor(author) {
  selectedAuthor.value = author;
  closeAuthorList();
}

function editAuthor(event) {
  if (event.target.composing || event.isComposing) return;
  if (!event.target.value.trim()) selectedAuthor.value = null;
  openAuthorList();
  if (authorList.value) authorList.value.scrollTop = 0;
}

function toggleAuthorList() {
  if (authorOpen.value) {
    closeAuthorList();
  } else {
    authorInput.value?.focus();
    openAuthorList();
  }
}

async function moveAuthorOption(event, step) {
  if (event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  if (!authorOpen.value) openAuthorList();
  const last = authorSuggestions.value.length - 1;
  if (last < 0) return;
  authorActiveIndex.value = authorActiveIndex.value < 0 && step < 0
    ? last
    : Math.max(0, Math.min(last, authorActiveIndex.value + step));
  await nextTick();
  authorList.value?.children[authorActiveIndex.value]?.scrollIntoView({ block: "nearest" });
}

function confirmAuthor(event) {
  if (!authorOpen.value || event.isComposing || event.keyCode === 229) return;
  const query = authorQuery.value.trim().toLowerCase();
  if (authorActiveIndex.value < 0 && (!query || authorQuery.value === selectedAuthor.value)) {
    closeAuthorList();
    return;
  }
  const exact = authorSuggestions.value.findIndex((author) => author?.toLowerCase() === query);
  const index = authorActiveIndex.value >= 0 ? authorActiveIndex.value : Math.max(0, exact);
  if (index < authorSuggestions.value.length) {
    event.preventDefault();
    selectAuthor(authorSuggestions.value[index]);
  }
}

function dismissAuthor(event) {
  if (event.isComposing || event.keyCode === 229 || !authorOpen.value) return;
  event.preventDefault();
  closeAuthorList();
}

async function loadCatalog(refresh = false) {
  const request = ++catalogRequest;
  const query = new URLSearchParams({ source: source.value, game_dir: ctx.paths.gameDir || "" });
  if (refresh) {
    query.set("refresh", "1");
    reorderCatalog = true;
    missingCovers.clear();
    coverRevision.value += 1;
  }
  loading.value = true;
  loadError.value = "";
  try {
    const result = await window.desktopApi.backendRequest(`/remote/mods?${query}`);
    if (!result?.ok || !Array.isArray(result.entries)) throw new Error(result?.error || "");
    if (request === catalogRequest) {
      entries.value = reorderCatalog
        ? [...result.entries].sort((a, b) => Number(Boolean(a.installed)) - Number(Boolean(b.installed)))
        : keepCatalogOrder(result.entries);
      reorderCatalog = false;
    }
  } catch (error) {
    if (request === catalogRequest) loadError.value = error.message || "无法读取云端模组目录";
  } finally {
    if (request === catalogRequest) loading.value = false;
  }
}

function keepCatalogOrder(incoming) {
  const remaining = new Map(incoming.map((entry) => [entryKey(entry), entry]));
  const ordered = [];
  for (const entry of entries.value) {
    const key = entryKey(entry);
    const updated = remaining.get(key);
    if (updated) {
      ordered.push(updated);
      remaining.delete(key);
    }
  }
  return [...ordered, ...remaining.values()];
}

function changeSource(nextSource) {
  if (nextSource === source.value) return;
  catalogRequest += 1;
  reorderCatalog = true;
  loading.value = false;
  source.value = nextSource;
  selectAuthor(null);
  entries.value = [];
  loadError.value = "";
  changePage(1);
  if (ctx.backendStatus === "ready") void loadCatalog();
}

function entryKey(entry) {
  return entry.remote_id ?? entry.download_url;
}

function actionKey(catalogSource, key) {
  return JSON.stringify([catalogSource, key]);
}

function coverAssetUrl(localId) {
  return ctx.backendAssetUrl(`/mods/zipmods/${localId}/cover?v=${coverRevision.value}`);
}

function installKey(gameDir, entry) {
  return JSON.stringify([gameDir.toLowerCase(), normalizeGuid(entry.guid)]);
}

function normalizeGuid(guid) {
  return guid.trim().toLowerCase();
}

function isDownloadable(entry) {
  return !entry.installed && entry.conflicting_version == null;
}

async function uninstall(entry) {
  const gameDir = ctx.paths.gameDir;
  const id = installKey(gameDir, entry);
  if (!canInstall.value || !entry.local_zipmod_id || activeDownloads.has(id) || activeUninstalls.has(id)) return;
  const localId = entry.local_zipmod_id;
  const key = actionKey(source.value, entryKey(entry));
  activeUninstalls.add(id);
  actionErrors.delete(key);
  try {
    const result = await ctx.uninstallCloudMod(entry);
    if (result.queued || gameDir !== ctx.paths.gameDir) return;
    missingCovers.delete(coverAssetUrl(localId));
    entries.value = entries.value.map((row) => row.local_zipmod_id === localId
      ? { ...row, installed: false, local_zipmod_id: null }
      : row);
    void loadCatalog();
  } catch (error) {
    if (gameDir === ctx.paths.gameDir) actionErrors.set(key, error.message || "卸载模组失败");
  } finally {
    activeUninstalls.delete(id);
  }
}

function queueDownload(entry) {
  const gameDir = ctx.paths.gameDir;
  const installId = installKey(gameDir, entry);
  if (!canInstall.value || !isDownloadable(entry) || activeDownloads.has(installId) || activeUninstalls.has(installId)) return;
  const key = entryKey(entry);
  activeDownloads.set(installId, { installId, gameDir, source: source.value, entry, entryKey: key, taskId: "", waiting: true, finished: false });
  actionErrors.delete(actionKey(source.value, key));
}

function queuePageDownloads() {
  for (const entry of visibleEntries.value) queueDownload(entry);
}

function removeWaitingDownload(transfer) {
  if (transfer.waiting && activeDownloads.get(transfer.installId) === transfer) {
    activeDownloads.delete(transfer.installId);
  }
}

function canControlDownload(task) {
  return Boolean(task?.id) && !task.cancel_requested && (task.status === "paused"
    || (task.phase !== "install" && ["queued", "running"].includes(task.status)));
}

async function controlDownload(transfer, action) {
  const task = tasksById.value.get(transfer.taskId);
  if (!canControlDownload(task) || transfer.controlAction || transfer.cancelRequested || transfer.finished) return;
  transfer.controlAction = action;
  transfer.controlError = "";
  try {
    const result = await ctx.controlRemoteModTask(task.id, action);
    if (!result?.ok) throw new Error(result?.error || "无法控制下载");
    if (action === "cancel") transfer.cancelRequested = true;
  } catch (error) {
    transfer.controlError = error.message || "无法控制下载";
  } finally {
    transfer.controlAction = "";
  }
}

function startWaitingDownloads() {
  if (ctx.backendStatus !== "ready" || !waitingDownloads.value.length) return;
  if (!batchIsDownloading.value) downloadBatch.value = [];
  const batchSpace = downloadBatchSize - downloadBatch.value.length;
  for (const transfer of waitingDownloads.value.slice(0, batchSpace)) {
    transfer.waiting = false;
    downloadBatch.value.push(transfer);
    void startDownload(transfer);
  }
}

async function startDownload(transfer) {
  try {
    await ctx.submitCloudModDownload(transfer.entry, transfer.gameDir, async (task) => {
      finishDownload(transfer, task);
    }, (task) => {
      transfer.taskId = task.id;
    });
  } catch (error) {
    finishDownload(transfer, { status: "failed", error: error.message });
  }
}

function finishDownload(transfer, task) {
  if (transfer.finished) return;
  transfer.finished = true;
  activeDownloads.delete(transfer.installId);
  if (transfer.gameDir !== ctx.paths.gameDir) return;
  const installed = task.data?.installed_count > 0;
  if (installed) {
    const installedGuid = normalizeGuid(transfer.entry.guid);
    entries.value = entries.value.map((row) => {
      if (normalizeGuid(row.guid) !== installedGuid) return row;
      return row.version === transfer.entry.version
        ? { ...row, installed: true, conflicting_version: null }
        : { ...row, installed: false, local_zipmod_id: null, conflicting_version: transfer.entry.version };
    });
  }
  if (task.status === "failed") {
    actionErrors.set(actionKey(transfer.source, transfer.entryKey), task.error || "安装失败");
  }
  if (installed || task.status === "failed") void loadCatalog();
}
</script>

<template>
  <section class="view panel cloud-mods" aria-label="云端模组">
    <header class="cloud-mods-toolbar">
      <div class="cloud-mods-sources" role="group" aria-label="云端模组来源">
        <button type="button" :aria-pressed="source === 'betterrepack'" @click="changeSource('betterrepack')">BetterRepack</button>
        <button type="button" :aria-pressed="source === 'github'" @click="changeSource('github')">GitHub</button>
      </div>
      <div class="cloud-mods-filters">
        <button
          class="cloud-mods-download-page"
          type="button"
          title="下载当前页所有可下载模组"
          :disabled="!canDownloadPage"
          @click="queuePageDownloads"
        >全部下载</button>
        <input v-model="guidSearch" type="search" aria-label="搜索 GUID" placeholder="搜索 GUID" spellcheck="false">
        <div class="author-combobox cloud-mods-author">
          <input
            ref="authorInput"
            v-model="authorQuery"
            type="search"
            role="combobox"
            aria-label="按作者筛选"
            aria-autocomplete="list"
            aria-haspopup="listbox"
            :aria-expanded="authorOpen"
            :aria-controls="authorOpen ? 'cloud-mod-author-options' : undefined"
            :aria-activedescendant="authorOpen && authorActiveIndex >= 0 ? `cloud-mod-author-${authorActiveIndex}` : undefined"
            :placeholder="selectedAuthor === '' ? '未填写作者' : '全部作者'"
            autocomplete="off"
            spellcheck="false"
            @focus="openAuthorList"
            @click="openAuthorList"
            @blur="closeAuthorList"
            @input="editAuthor"
            @keydown.down="moveAuthorOption($event, 1)"
            @keydown.up="moveAuthorOption($event, -1)"
            @keydown.enter="confirmAuthor"
            @keydown.esc="dismissAuthor"
          >
          <button
            class="author-combobox-toggle"
            type="button"
            aria-label="显示作者列表"
            tabindex="-1"
            @mousedown.prevent
            @click="toggleAuthorList"
          >▼</button>
          <div
            v-if="authorOpen"
            id="cloud-mod-author-options"
            ref="authorList"
            class="author-option-list"
            role="listbox"
            aria-label="作者筛选选项"
          >
            <button
              v-for="(author, index) in authorSuggestions"
              :id="`cloud-mod-author-${index}`"
              :key="author === null ? 'all' : `author:${author}`"
              :class="{ active: index === authorActiveIndex }"
              :aria-selected="author === selectedAuthor"
              type="button"
              role="option"
              tabindex="-1"
              @mousedown.prevent
              @click="selectAuthor(author)"
            >{{ author === null ? "全部作者" : author || "未填写作者" }}</button>
            <div v-if="!authorSuggestions.length" class="author-option-empty" role="status">没有匹配作者</div>
          </div>
        </div>
        <button type="button" :disabled="loading || ctx.backendStatus !== 'ready'" @click="loadCatalog(true)">刷新</button>
      </div>
    </header>
    <p v-if="loadError" class="cloud-mods-message cloud-mods-error" role="alert">
      <strong>云端模组目录加载失败</strong>
      <span>{{ loadError }}</span>
    </p>
    <p v-if="entries.length && !canInstall" class="cloud-mods-message">请选择有效 HS2 目录</p>
    <div
      class="cloud-mods-viewport"
      :aria-busy="loading"
    >
      <table v-if="visibleEntries.length" role="table">
        <thead role="rowgroup">
          <tr role="row">
            <th scope="col" role="columnheader">名称</th>
            <th scope="col" role="columnheader">作者</th>
            <th scope="col" role="columnheader">版本</th>
            <th scope="col" role="columnheader">物品数</th>
            <th scope="col" role="columnheader">大小</th>
            <th scope="col" role="columnheader">操作</th>
          </tr>
        </thead>
        <tbody ref="tableViewport" role="rowgroup" tabindex="0">
          <tr v-for="{ entry, key, waiting, downloading, busy, task, error, coverUrl, cancelling } in visibleRows" :key="key" role="row">
            <th scope="row" role="rowheader">
              <div class="cloud-mods-label">
                <span v-if="coverUrl" class="cloud-mods-cover">
                  <img
                    v-if="!missingCovers.has(coverUrl)"
                    :key="coverUrl"
                    :src="coverUrl"
                    width="32"
                    height="32"
                    alt=""
                    loading="lazy"
                    decoding="async"
                    @error="missingCovers.add(coverUrl)"
                  >
                </span>
                <div class="cloud-mods-label-text">
                  <strong :title="entry.name">{{ entry.name || entry.guid }}</strong>
                  <small :title="entry.guid">{{ entry.guid }}</small>
                </div>
              </div>
            </th>
            <td role="cell"><span class="text-ellipsis" :title="entry.author">{{ entry.author || "—" }}</span></td>
            <td role="cell"><span class="text-ellipsis" :title="entry.version">{{ entry.version || "—" }}</span></td>
            <td role="cell">{{ entry.item_count ?? "—" }}</td>
            <td role="cell">{{ ctx.formatBytes(entry.file_size) }}</td>
            <td role="cell" class="cloud-mods-download">
              <span v-if="waiting" class="cloud-mods-waiting" role="status">等待</span>
              <div v-else-if="downloading" class="cloud-mods-progress" role="status">
                <span v-if="cancelling || task?.cancel_requested">正在取消下载</span>
                <span v-else-if="task?.status === 'paused'">下载已暂停</span>
                <span v-else-if="task?.phase === 'install'">正在安装...</span>
                <span v-else-if="task?.phase === 'download'">
                  {{ task.downloaded_bytes ? ctx.formatBytes(task.downloaded_bytes) : "0 B" }} / {{ ctx.formatBytes(entry.file_size) }}
                </span>
                <span v-else>准备下载</span>
                <progress :value="task?.phase_progress" max="100" aria-label="下载进度"></progress>
              </div>
              <button
                v-else-if="entry.installed"
                class="cloud-mods-uninstall"
                type="button"
                :disabled="!entry.local_zipmod_id || !canInstall || busy"
                @click="uninstall(entry)"
              >卸载</button>
              <span
                v-else-if="entry.conflicting_version != null"
                class="cloud-mods-conflict"
                :title="$t(`本地版本 ${entry.conflicting_version || '—'}`)"
              >已安装其他版本</span>
              <button v-else type="button" :disabled="!canInstall || busy" @click="queueDownload(entry)">
                {{ error ? "重试" : "下载" }}
              </button>
              <small v-if="error && entry.conflicting_version == null" class="cloud-mods-error" role="alert">
                {{ error }}
              </small>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else-if="loading || ctx.backendStatus === 'checking'" class="cloud-mods-empty" role="status">正在加载</p>
      <p v-else-if="!loadError && ctx.backendStatus !== 'ready'" class="cloud-mods-empty">后端未就绪</p>
      <p v-else-if="!loadError" class="cloud-mods-empty">
        {{ hasFilters ? "未找到匹配的模组" : "暂无云端模组" }}
      </p>
    </div>
    <footer v-if="entries.length || downloadQueue.length" class="cloud-mods-footer">
      <div class="cloud-mods-summary">
        <span v-if="entries.length">{{ matchingEntries.length }} / {{ entries.length }}</span>
        <details v-if="downloadQueue.length" class="cloud-mods-queue">
          <summary>{{ `下载任务 ${downloadQueue.length} 个` }}</summary>
          <ol aria-label="下载任务列表">
            <li v-for="{ transfer, task } in downloadQueue" :key="transfer.installId" :title="transfer.gameDir">
              <div class="cloud-mods-queue-entry">
                <span>{{ transfer.entry.name || transfer.entry.guid }}</span>
                <button
                  v-if="transfer.waiting"
                  class="cloud-mods-queue-remove"
                  type="button"
                  title="从待下载列表移除"
                  :aria-label="$t(`从待下载列表移除 ${transfer.entry.name || transfer.entry.guid}`)"
                  @click="removeWaitingDownload(transfer)"
                >×</button>
                <template v-else-if="canControlDownload(task) && !transfer.cancelRequested">
                  <button
                    class="cloud-mods-queue-control"
                    type="button"
                    :title="task.status === 'paused' ? '继续任务' : '暂停任务'"
                    :aria-label="task.status === 'paused' ? '继续任务' : '暂停任务'"
                    :disabled="Boolean(transfer.controlAction)"
                    @click="controlDownload(transfer, task.status === 'paused' ? 'resume' : 'pause')"
                  >
                    <svg viewBox="0 0 16 16" width="14" height="14" fill="currentColor" aria-hidden="true">
                      <path v-if="task.status === 'paused'" d="M5 3l8 5-8 5z" />
                      <path v-else d="M4 3h3v10H4zM9 3h3v10H9z" />
                    </svg>
                  </button>
                  <button
                    class="cloud-mods-queue-remove"
                    type="button"
                    title="取消下载"
                    aria-label="取消下载"
                    :disabled="Boolean(transfer.controlAction)"
                    @click="controlDownload(transfer, 'cancel')"
                  >×</button>
                </template>
              </div>
              <div v-if="!transfer.waiting" class="cloud-mods-progress cloud-mods-queue-progress">
                <div class="cloud-mods-queue-status">
                  <span v-if="transfer.cancelRequested || task?.cancel_requested">正在取消下载</span>
                  <span v-else-if="task?.status === 'paused'">下载已暂停</span>
                  <span v-else-if="task?.phase === 'install'">正在安装...</span>
                  <span v-else-if="task?.phase !== 'download'">准备下载</span>
                  <span v-else>{{ ctx.formatBytes(task.downloaded_bytes || 0) }} / {{ ctx.formatBytes(task.total_bytes || transfer.entry.file_size) }}</span>
                  <span v-if="task?.phase_progress != null">{{ Math.round(task.phase_progress) }}%</span>
                </div>
                <progress :value="task?.phase_progress" max="100" :aria-label="task?.phase === 'install' ? '安装进度' : '下载进度'"></progress>
              </div>
              <small v-if="transfer.controlError" class="cloud-mods-error" role="alert">{{ transfer.controlError }}</small>
            </li>
          </ol>
        </details>
      </div>
      <div v-if="totalPages > 1" class="cloud-mods-pagination">
        <button type="button" :disabled="page === 1" @click="changePage(page - 1)">上一页</button>
        <div class="cloud-mods-page-number">
          <input
            v-model="pageInput"
            type="text"
            inputmode="numeric"
            aria-label="指定页码"
            aria-describedby="cloud-mods-page-count"
            @focus="$event.target.select()"
            @keydown.enter="applyPageInput"
            @keydown.esc="resetPageInput"
            @blur="applyPageInput"
          >
          <span id="cloud-mods-page-count">/ {{ totalPages }}</span>
        </div>
        <button type="button" :disabled="page === totalPages" @click="changePage(page + 1)">下一页</button>
      </div>
    </footer>
  </section>
</template>

<style scoped>
.cloud-mods {
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
  padding: 16px;
  border: 0;
}

.cloud-mods-toolbar,
.cloud-mods-filters,
.cloud-mods-sources,
.cloud-mods-footer,
.cloud-mods-summary,
.cloud-mods-pagination {
  display: flex;
  align-items: center;
  gap: 8px;
}

.cloud-mods-toolbar {
  position: relative;
  z-index: 2;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.cloud-mods-sources {
  margin-right: auto;
  gap: 3px;
}

.cloud-mods-filters {
  flex: 0 1 454px;
  flex-wrap: wrap;
  min-width: 0;
}

.cloud-mods-filters > :is(input, .author-combobox) {
  flex: 1 1 120px;
  width: auto;
}

.cloud-mods-filters input {
  height: 32px;
  background: rgba(255, 255, 255, .68);
}

.cloud-mods button {
  flex: none;
  height: 30px;
  padding: 0 10px;
  border: 1px solid rgba(126, 143, 157, .3);
  background: rgba(255, 255, 255, .68);
  font-size: 12px;
  white-space: nowrap;
}

.cloud-mods button.cloud-mods-download-page {
  background: #e4f3fd;
}

.cloud-mods button:focus-visible,
.cloud-mods tbody:focus-visible {
  outline: 2px solid #257daa;
  outline-offset: -2px;
}

.cloud-mods .author-combobox-toggle {
  width: 30px;
  height: 100%;
  padding: 0;
  border: 0;
  background: transparent;
}

.cloud-mods .author-option-list button {
  padding: 6px 10px;
  border: 0;
  background: transparent;
}

.cloud-mods .author-option-list button:is(:hover, .active, [aria-selected="true"]) {
  background: var(--teal-soft);
}

.cloud-mods-viewport {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: auto;
  border-radius: 8px;
}

.cloud-mods table {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  flex: 1;
  width: 100%;
  min-width: 545px;
  min-height: 0;
  font-size: 12px;
  text-align: left;
}

.cloud-mods :is(thead, tbody) {
  display: block;
  scrollbar-gutter: stable;
}

.cloud-mods thead {
  overflow: hidden;
}

.cloud-mods tbody {
  overflow: auto;
}

.cloud-mods tr {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 16% 12% 10% 13% 140px;
}

.cloud-mods th,
.cloud-mods td {
  min-width: 0;
  height: auto;
  padding: 7px 10px;
  align-content: center;
}

.cloud-mods thead th {
  position: static;
  min-height: 42px;
  background: transparent;
  font-weight: 700;
}

.cloud-mods tbody tr {
  background: rgba(255, 255, 255, .44);
}

.cloud-mods tbody tr:hover {
  background: color-mix(in srgb, var(--teal-soft) 82%, transparent);
}

.cloud-mods tbody :is(th, td) {
  min-height: 48px;
  border-bottom: 1px solid rgba(125, 143, 159, .15);
  background: transparent;
}

.cloud-mods tbody th {
  position: static;
  color: var(--text);
}

.cloud-mods-label {
  display: flex;
  align-items: center;
  gap: 8px;
}

.cloud-mods-label-text {
  min-width: 0;
}

.cloud-mods-cover {
  flex: 0 0 32px;
  height: 32px;
  overflow: hidden;
  border-radius: 5px;
  background: rgba(126, 143, 157, .14);
}

.cloud-mods-cover img {
  display: block;
  object-fit: contain;
}

.cloud-mods tbody :is(th strong, th small, .text-ellipsis) {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cloud-mods th small {
  margin-top: 3px;
  color: #536270;
  font-weight: 400;
}

.cloud-mods-download button {
  background: #e4f3fd;
}

.cloud-mods-sources button[aria-pressed="true"] {
  border-color: rgba(39, 131, 173, .45);
  background: var(--teal);
}

.cloud-mods-download .cloud-mods-uninstall {
  padding-inline: 6px;
  background: rgba(255, 255, 255, .66);
  color: #812036;
}

.cloud-mods-waiting {
  color: #536270;
  font-weight: 700;
}

.cloud-mods-conflict {
  color: #87452d;
}

.cloud-mods-progress {
  display: grid;
  gap: 3px;
}

.cloud-mods-progress progress {
  width: 100%;
  height: 7px;
  accent-color: #277aab;
}

.cloud-mods-message,
.cloud-mods-empty {
  margin: 0;
  padding: 8px 10px;
  color: #4d5b68;
}

.cloud-mods-empty {
  padding: 32px 12px;
  text-align: center;
}

.cloud-mods-error {
  color: #8f2441;
  overflow-wrap: anywhere;
}

.cloud-mods-error span,
.cloud-mods-download small {
  display: block;
  margin-top: 3px;
}

.cloud-mods-footer {
  position: relative;
  z-index: 1;
  justify-content: space-between;
  min-height: 31px;
  margin-top: 8px;
  color: #4d5b68;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.cloud-mods-page-number {
  display: flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}

.cloud-mods-page-number input {
  width: 44px;
  height: 30px;
  padding: 0 5px;
  border-color: rgba(126, 143, 157, .3);
  background: rgba(255, 255, 255, .68);
  text-align: center;
}

.cloud-mods-queue {
  position: relative;
}

.cloud-mods-queue summary {
  padding: 4px 8px;
  border-radius: 6px;
  background: rgba(255, 255, 255, .64);
  color: #334451;
  cursor: pointer;
}

.cloud-mods-queue ol {
  position: absolute;
  bottom: calc(100% + 6px);
  left: 0;
  width: min(320px, 50vw);
  max-height: 260px;
  margin: 0;
  padding: 8px 12px 8px 30px;
  overflow: auto;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface-clean);
  color: var(--text);
  box-shadow: 0 8px 20px rgba(42, 38, 44, .14);
  overflow-wrap: anywhere;
}

.cloud-mods-queue li {
  padding: 1px 0;
}

.cloud-mods-queue-entry {
  display: flex;
  align-items: center;
  gap: 4px;
}

.cloud-mods-queue-entry > span {
  flex: 1;
  min-width: 0;
}

.cloud-mods button.cloud-mods-queue-control,
.cloud-mods button.cloud-mods-queue-remove {
  width: 24px;
  height: 24px;
  padding: 0;
  border-color: transparent;
  border-radius: 5px;
  background: transparent;
  color: #536270;
  font-size: 17px;
  line-height: 1;
}

.cloud-mods button.cloud-mods-queue-control {
  display: grid;
  place-items: center;
}

.cloud-mods button.cloud-mods-queue-control:hover:enabled {
  background: #e4f3fd;
  color: #17618c;
}

.cloud-mods button.cloud-mods-queue-remove:hover:enabled {
  background: #fbe9ed;
  color: #812036;
}

.cloud-mods-queue-progress {
  margin: 0 4px 6px 0;
  color: #4d5b68;
}

.cloud-mods-queue-status {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px;
}
</style>
