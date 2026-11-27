const PAGE_SIZE = 50;
const state = {
  mode: "mods",
  db: "",
  page: 1,
  total: 0,
  query: "",
  author: "",
  enabled: "",
  category: "",
  sort: "name",
  order: "asc",
  selectedModId: null,
  selectedItem: null,
};

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[character]));
const formatNumber = (value) => new Intl.NumberFormat("zh-CN").format(Number(value || 0));
const formatBytes = (value) => {
  const size = Number(value || 0);
  if (size < 1024) return `${size} B`;
  if (size < 1024 ** 2) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 ** 3) return `${(size / 1024 ** 2).toFixed(1)} MB`;
  return `${(size / 1024 ** 3).toFixed(2)} GB`;
};
const thumbnailUrl = (modId) => `/api/mod/${Number(modId)}/thumbnail?db=${encodeURIComponent(state.db)}`;
const thumbnailMarkup = (modId, kind, fallback = "MOD") => Number(kind) === 1
  ? `<img data-thumbnail src="${thumbnailUrl(modId)}" alt="模组缩略图" loading="lazy"><span>${fallback}</span>`
  : `<span>${fallback}</span>`;

function bindThumbnails(root) {
  root.querySelectorAll("img[data-thumbnail]").forEach((image) => {
    image.addEventListener("load", () => image.parentElement.classList.add("has-thumbnail"), { once: true });
    image.addEventListener("error", () => image.remove(), { once: true });
  });
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
  return result;
}

function setStatus(message, isError = false) {
  const node = $("#status-message");
  node.textContent = message;
  node.classList.toggle("status-error", isError);
}

function currentParams() {
  const params = new URLSearchParams({ db: state.db, page: String(state.page), limit: String(PAGE_SIZE) });
  if (state.query) params.set("q", state.query);
  if (state.mode === "mods") {
    if (state.author) params.set("author", state.author);
    if (state.enabled) params.set("enabled", state.enabled);
    params.set("sort", state.sort);
    params.set("order", state.order);
  } else {
    if (state.category) params.set("category", state.category);
  }
  return params;
}

async function loadBootstrap() {
  const params = new URLSearchParams();
  if (state.db) params.set("db", state.db);
  const data = await requestJson(`/api/bootstrap?${params}`);
  state.db = data.database;
  const select = $("#database-select");
  select.innerHTML = data.databases.map((db) => `<option value="${escapeHtml(db.name)}">${escapeHtml(db.name)} · ${formatNumber(db.mods)}</option>`).join("");
  select.value = data.database;
  $("#game-name").textContent = `${data.game} 本地索引`;
  $("#database-meta").textContent = `${formatBytes(data.databaseSize)} · 更新于 ${data.modified.replace("T", " ")}`;
  $("#count-mods").textContent = formatNumber(data.counts.mods);
  $("#count-items").textContent = formatNumber(data.counts.items);
  $("#count-authors").textContent = formatNumber(data.counts.authors);
  $("#count-enabled").textContent = formatNumber(data.counts.enabled);
  $("#count-invalid").textContent = formatNumber(data.counts.invalid);
  $("#tab-mod-count").textContent = formatNumber(data.counts.mods);
  $("#tab-item-count").textContent = formatNumber(data.counts.items);
  const authors = $("#author-filter");
  const currentAuthor = state.author;
  authors.innerHTML = `<option value="">全部作者</option>${data.authors.map((author) => `<option value="${escapeHtml(author)}">${escapeHtml(author)}</option>`).join("")}`;
  authors.value = currentAuthor;
  await loadList();
}

function showError(message) {
  $("#result-list").innerHTML = `<div class="error-banner">${escapeHtml(message)}</div>`;
  setStatus(message, true);
}

async function loadList() {
  const endpoint = state.mode === "mods" ? "/api/mods" : "/api/items";
  try {
    const data = await requestJson(`${endpoint}?${currentParams()}`);
    state.total = data.total;
    $("#record-summary").textContent = `${formatNumber(data.total)} 条本地记录`;
    renderList(data.items);
    updatePagination(data.page, data.limit, data.total);
    setStatus("仅访问本机缓存与预览程序");
  } catch (error) {
    showError(error.message);
  }
}

function renderList(items) {
  const heading = $("#list-heading");
  const root = $("#result-list");
  if (!items.length) {
    heading.innerHTML = state.mode === "mods"
      ? "<span>模组名称 / 文件</span><span>作者</span><span>物品</span><span>状态</span>"
      : "<span>物品名称 / ID</span><span>所属模组</span><span>类别</span><span>状态</span>";
    root.innerHTML = `<div class="empty-row">${state.query ? "没有匹配的本地记录" : "当前索引中没有记录"}</div>`;
    if (state.mode === "mods") renderModDetail(null);
    return;
  }

  if (state.mode === "mods") {
    heading.innerHTML = "<span>模组名称 / 文件</span><span>作者</span><span>物品</span><span>状态</span>";
    root.innerHTML = items.map((item) => {
      const title = item.name || item.file_name;
      const selected = Number(item.id) === Number(state.selectedModId);
      const status = Number(item.valid) === 0 ? "invalid" : Number(item.enabled) === 0 ? "off" : "";
      return `<button class="result-row ${selected ? "selected" : ""}" role="option" aria-selected="${selected}" data-mod-id="${Number(item.id)}" type="button">
        <span class="row-primary"><span class="row-badge">${thumbnailMarkup(item.id, item.thumb_kind)}</span><span class="row-copy"><span class="row-title" title="${escapeHtml(title)}">${escapeHtml(title)}</span><span class="row-subtitle" title="${escapeHtml(item.file_name)}">${escapeHtml(item.file_name)}</span></span></span>
        <span class="row-author" title="${escapeHtml(item.author || "未署名")}">${escapeHtml(item.author || "未署名")}</span>
        <span class="row-count">${formatNumber(item.item_count)}</span>
        <span class="row-state" title="${Number(item.valid) === 0 ? "无效" : Number(item.enabled) === 0 ? "已禁用" : "已启用"}"><i class="state-dot ${status}"></i></span>
      </button>`;
    }).join("");
    bindThumbnails(root);
    root.querySelectorAll("[data-mod-id]").forEach((button) => button.addEventListener("click", () => selectMod(Number(button.dataset.modId))));
    if (!items.some((item) => Number(item.id) === Number(state.selectedModId))) {
      state.selectedModId = Number(items[0].id);
      selectMod(state.selectedModId);
    }
  } else {
    heading.innerHTML = "<span>物品名称 / ID</span><span>所属模组</span><span>类别</span><span></span>";
    root.innerHTML = items.map((item, index) => {
      const selected = state.selectedItem && Number(state.selectedItem.id) === Number(item.id);
      return `<button class="result-row ${selected ? "selected" : ""}" role="option" aria-selected="${Boolean(selected)}" data-item-index="${index}" type="button">
        <span class="row-primary"><span class="row-badge item">${thumbnailMarkup(item.mod_id, item.thumb_kind, "ITEM")}</span><span class="row-copy"><span class="row-title" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</span><span class="row-subtitle">${escapeHtml(item.item_id || "无 ID")}</span></span></span>
        <span class="row-author" title="${escapeHtml(item.mod_name || item.file_name)}">${escapeHtml(item.mod_name || item.file_name)}</span>
        <span class="row-category">${escapeHtml(item.cat_no)}</span>
        <span></span>
      </button>`;
    }).join("");
    bindThumbnails(root);
    root.querySelectorAll("[data-item-index]").forEach((button) => button.addEventListener("click", () => {
      state.selectedItem = items[Number(button.dataset.itemIndex)];
      renderItemDetail(state.selectedItem);
      root.querySelectorAll(".result-row").forEach((row) => row.classList.remove("selected"));
      button.classList.add("selected");
    }));
    if (!items.some((item) => state.selectedItem && Number(item.id) === Number(state.selectedItem.id))) {
      state.selectedItem = items[0];
      renderItemDetail(state.selectedItem);
    }
  }
}

function updatePagination(page, limit, total) {
  const pages = Math.max(1, Math.ceil(total / limit));
  $("#page-label").textContent = `${formatNumber((page - 1) * limit + (total ? 1 : 0))}–${formatNumber(Math.min(page * limit, total))} / ${formatNumber(total)}`;
  $("#prev-page").disabled = page <= 1;
  $("#next-page").disabled = page >= pages;
}

async function selectMod(id) {
  state.selectedModId = id;
  state.selectedItem = null;
  document.querySelectorAll(".result-row").forEach((row) => row.classList.toggle("selected", Number(row.dataset.modId) === id));
  try {
    const params = new URLSearchParams({ db: state.db });
    const data = await requestJson(`/api/mod/${id}?${params}`);
    renderModDetail(data);
  } catch (error) {
    showError(error.message);
  }
}

function renderModDetail(data) {
  const pane = $("#detail-pane");
  if (!data) {
    pane.innerHTML = `<div class="detail-empty"><span class="detail-mark">X</span><h2>没有匹配记录</h2><p>调整搜索条件后重试。</p></div>`;
    return;
  }
  const mod = data.mod;
  const title = mod.name || mod.file_name;
  const stateLabel = Number(mod.valid) === 0 ? "无效" : Number(mod.enabled) === 0 ? "已禁用" : "已启用";
  pane.innerHTML = `<div class="detail-header">
    <div class="detail-topline"><span class="detail-cover">${thumbnailMarkup(mod.id, mod.thumb_kind)}</span><div><p class="detail-kicker">MOD / LOCAL RECORD ${Number(mod.id).toString().padStart(5, "0")}</p>
    <h2>${escapeHtml(title)}</h2>
    <p class="detail-file">${escapeHtml(mod.file_name)}</p></div></div>
    <div class="detail-actions"><button class="primary-action" id="preview-button" type="button">用 XRM 预览器打开</button><button class="secondary-action" id="copy-path-button" type="button">复制本地路径</button></div>
  </div>
  <dl class="detail-grid">
    ${detailCell("作者", mod.author || "未署名")}
    ${detailCell("版本", mod.version || "—")}
    ${detailCell("状态", stateLabel)}
    ${detailCell("物品", formatNumber(mod.item_count))}
    ${detailCell("目录", mod.dir || "—")}
    ${detailCell("GUID", mod.guid || "—")}
    ${detailCell("大小", formatBytes(mod.size))}
    ${detailCell("游戏匹配", Number(mod.game_match) ? "匹配" : "未匹配")}
  </dl>
  ${mod.path ? `<p class="detail-description">${escapeHtml(mod.path)}</p>` : ""}
  ${mod.description ? `<p class="detail-description">${escapeHtml(mod.description)}</p>` : ""}
  ${mod.error ? `<div class="error-banner">${escapeHtml(mod.error)}</div>` : ""}
  <section class="items-section"><div class="items-section-head"><strong>关联物品</strong><span>${formatNumber(data.items.length)}${data.itemsTruncated ? "+" : ""}</span></div>
    <div class="detail-items">${data.items.length ? data.items.map((item) => `<div class="detail-item"><span class="detail-item-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</span><span class="detail-item-cat">${escapeHtml(item.cat_no)}</span></div>`).join("") : `<div class="empty-row">没有物品记录</div>`}</div>
  </section>`;
  bindThumbnails(pane);
  $("#preview-button").addEventListener("click", () => launchPreview(mod.id));
  $("#copy-path-button").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(mod.path || "");
      setStatus("已复制本地路径");
    } catch {
      setStatus("浏览器未授予剪贴板权限", true);
    }
  });
}

function detailCell(label, value) {
  return `<div class="detail-cell"><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`;
}

function renderItemDetail(item) {
  if (!item) return;
  $("#detail-pane").innerHTML = `<div class="detail-header">
    <p class="detail-kicker">ITEM / LOCAL RECORD ${Number(item.id).toString().padStart(5, "0")}</p>
    <h2>${escapeHtml(item.name)}</h2>
    <p class="detail-file">${escapeHtml(item.item_id || "无本地 ID")}</p>
    <div class="detail-actions"><button class="primary-action" id="preview-item-button" type="button">打开所属模组预览</button><button class="secondary-action" id="show-mod-button" type="button">查看所属模组</button></div>
  </div>
  <dl class="detail-grid">
    ${detailCell("类别编号", item.cat_no)}
    ${detailCell("Kind", item.kind ?? "—")}
    ${detailCell("持有状态", item.possess ?? "—")}
    ${detailCell("作者", item.author || "未署名")}
  </dl>
  <section class="item-detail-block"><h3>所属模组</h3><p>${escapeHtml(item.mod_name || item.file_name)}</p><p class="detail-file">${escapeHtml(item.file_name)}</p></section>`;
  $("#preview-item-button").addEventListener("click", () => launchPreview(item.mod_id));
  $("#show-mod-button").addEventListener("click", () => {
    state.mode = "mods";
    state.query = item.file_name || item.mod_name || "";
    state.page = 1;
    $("#search-input").value = state.query;
    setMode("mods");
    loadList();
  });
}

async function launchPreview(modId) {
  try {
    const result = await requestJson("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ modId, db: state.db }),
    });
    setStatus(`已启动预览器：${result.fileName} · PID ${result.pid}`);
  } catch (error) {
    setStatus(error.message, true);
  }
}

function setMode(mode) {
  state.mode = mode;
  state.page = 1;
  state.selectedItem = null;
  document.querySelectorAll(".mode-button").forEach((button) => {
    const active = button.dataset.mode === mode;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
  });
  $("#author-filter-wrap").hidden = mode !== "mods";
  $("#enabled-filter-wrap").hidden = mode !== "mods";
  $("#sort-filter-wrap").hidden = mode !== "mods";
  $("#sort-direction").hidden = mode !== "mods";
  $("#category-filter-wrap").hidden = mode !== "items";
  $("#search-input").placeholder = mode === "mods" ? "搜索名称、文件名、作者或 GUID" : "搜索物品名称、ID 或所属模组";
  loadList();
}

let searchTimer;
$("#search-input").addEventListener("input", (event) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.query = event.target.value.trim();
    state.page = 1;
    loadList();
  }, 220);
});
$("#search-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    clearTimeout(searchTimer);
    state.query = event.currentTarget.value.trim();
    state.page = 1;
    loadList();
  }
});
$("#author-filter").addEventListener("change", (event) => { state.author = event.target.value; state.page = 1; loadList(); });
$("#enabled-filter").addEventListener("change", (event) => { state.enabled = event.target.value; state.page = 1; loadList(); });
$("#category-filter").addEventListener("input", (event) => { state.category = event.target.value.replace(/\D/g, ""); event.target.value = state.category; state.page = 1; loadList(); });
$("#sort-filter").addEventListener("change", (event) => { state.sort = event.target.value; state.page = 1; loadList(); });
$("#sort-direction").addEventListener("click", () => { state.order = state.order === "asc" ? "desc" : "asc"; $("#sort-direction").textContent = state.order === "asc" ? "↑" : "↓"; state.page = 1; loadList(); });
$("#database-select").addEventListener("change", (event) => { state.db = event.target.value; state.page = 1; state.selectedModId = null; loadBootstrap(); });
$("#refresh-button").addEventListener("click", () => loadBootstrap());
$("#prev-page").addEventListener("click", () => { if (state.page > 1) { state.page -= 1; loadList(); } });
$("#next-page").addEventListener("click", () => { if (state.page * PAGE_SIZE < state.total) { state.page += 1; loadList(); } });
document.querySelectorAll(".mode-button").forEach((button) => button.addEventListener("click", () => setMode(button.dataset.mode)));

loadBootstrap().catch((error) => showError(error.message));
