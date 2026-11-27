const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { computed, reactive, ref, createSSRApp } = require('vue');
const { renderToString } = require('vue/server-renderer');

const source = fs.readFileSync(path.join(__dirname, '../src/components/views/ModsView.vue'), 'utf8');
const from = source.indexOf('const selectedModTypes =');
const to = source.indexOf('const modelPreview =', from);
const label = source.indexOf('<span>模组类型</span>');
const rowFrom = source.lastIndexOf('<div', label);
const rowTo = source.indexOf('</div>', label) + 6;
assert.ok(from > 0 && to > from && rowFrom > to && rowTo > rowFrom);
const template = source.slice(rowFrom, rowTo);

function harness() {
  const ctx = reactive({ selectedMod: null });
  const state = vm.createContext({ ctx, computed });
  vm.runInContext(source.slice(from, to) + '\nglobalThis.types = selectedModTypes;', state);
  return { ctx, state };
}

test('actual detail row renders the four indexed mod types and retains mixed types', async () => {
  const { ctx, state } = harness();
  for (const [types, text] of [
    [['normal'], '普通模组'], [['uncensor'], '解码模组'], [['shader'], '着色器模组'], [['studio'], '工作室模组'],
    [['uncensor', 'shader'], '解码模组、着色器模组']
  ]) {
    ctx.selectedMod = { id: 1, raw: { mod_types: types } };
    const html = await renderToString(createSSRApp({
      template, data: () => ({ selectedModTypes: state.types.value })
    }));
    assert.ok(html.includes(`<strong>${text}</strong>`));
  }
});

test('selection and refreshed database rows update classification without manifest requests', () => {
  const { ctx, state } = harness();
  ctx.selectedMod = { id: 1, raw: { mod_types: ['shader'] } };
  assert.equal(state.types.value.join('、'), '着色器模组');
  ctx.selectedMod = { id: 2, raw: { mod_types: ['normal'] } };
  assert.equal(state.types.value.join('、'), '普通模组');
  ctx.selectedMod = { id: 2, raw: { mod_types: ['uncensor'] } };
  assert.equal(state.types.value.join('、'), '解码模组');
  ctx.selectedMod = null;
  assert.equal(state.types.value.length, 0);
});

test('unclassified old rows and unreadable manifests are not displayed as normal mods', async () => {
  const { ctx, state } = harness();
  for (const raw of [{}, { mod_types: [] }, { mod_types: 'normal' }]) {
    ctx.selectedMod = { id: 1, raw };
    const html = await renderToString(createSSRApp({
      template, data: () => ({ selectedModTypes: state.types.value })
    }));
    assert.ok(html.includes('<strong>-</strong>'));
    assert.ok(!html.includes('普通模组'));
  }
});

test('uncensor associations render read-only entries with names, roles, and GUIDs', async () => {
  const position = source.indexOf('v-else-if="ctx.modTab === \'物品\'"');
  const end = source.indexOf('<div v-else class="drawer-tab-panel active">', position);
  const template = source.slice(position - '<div '.length, end).replace(
    'v-else-if="ctx.modTab === \'物品\'"', ''
  );
  const { ctx, state } = harness();
  vm.runInContext('globalThis.hasUncensors = selectedModHasUncensors; globalThis.roleLabels = uncensorRoleLabels;', state);
  ctx.selectedMod = { itemCount: 0, raw: { mod_types: ['uncensor'] } };
  ctx.selectedModItems = [];
  ctx.selectedModUncensors = { entries: [
    { role: 'body', guid: 'Anacs01', name: 'G7O827.Anacs01' },
    { role: 'balls', guid: 'Resource.Balls', name: '' },
  ] };

  const render = () => renderToString(createSSRApp({
    template,
    components: { LazyThumbnail: { render: () => null } },
    data: () => ({ ctx, selectedModHasUncensors: state.hasUncensors.value, uncensorRoleLabels: state.roleLabels }),
  }));
  const html = await render();
  assert.match(html, /身体解码.*<strong>G7O827\.Anacs01<\/strong><span>Anacs01<\/span>/s);
  assert.match(html, /睾丸解码.*<strong>Resource\.Balls<\/strong>/s);
  assert.doesNotMatch(html, /<button|暂无关联物品/);

  ctx.selectedMod.itemCount = 1;
  ctx.selectedModItems = [{ id: 10, name: 'CSV item', status: 'ok' }];
  ctx.badgeClass = () => 'ok';
  ctx.relatedItemCategoryLabel = () => 'Test category';
  const mixed = await render();
  assert.match(mixed, /G7O827\.Anacs01/);
  assert.match(mixed, /<button[^>]+class="related-item".*CSV item/s);

  ctx.selectedMod.raw.mod_types = ['normal'];
  assert.doesNotMatch(await render(), /解码资源|G7O827\.Anacs01/);
});

test('uncensor association reads ignore late results when reselecting a mod', async () => {
  const app = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
  const mod = id => ({ id, raw: { mod_types: ['uncensor'] } });
  const state = vm.createContext({ reactive, selectedMod: ref(null), selectedModUncensors: ref(null) });
  const queries = [];
  state.window = { desktopApi: { backendRequest: url => new Promise(resolve => queries.push({ url, resolve })) } };
  state.log = () => {};
  vm.runInContext(app.slice(app.indexOf('async function loadSelectedModUncensors('), app.indexOf('async function loadSelectedModUnity3dDependencies(')), state);
  function select(row) {
    state.selectedMod.value = row;
    state.selectedModUncensors.value = null;
    return state.loadSelectedModUncensors();
  }

  await select({ id: 1, raw: { mod_types: ['normal'] } });
  const first = select(mod(2));
  const second = select(mod(3));
  const current = select(mod(2));
  await state.loadSelectedModUncensors();
  assert.deepEqual(queries.map(({ url }) => url), [2, 3, 2].map(id => `/mods/zipmods/${id}/manifest`));
  queries[0].resolve({ ok: true, uncensor_entries: [{ guid: 'stale' }] });
  queries[1].resolve({ ok: false, error: 'stale error' });
  await Promise.all([first, second]);
  assert.equal(state.selectedModUncensors.value.loading, true);
  assert.equal(state.selectedModUncensors.value.entries.length, 0);
  assert.equal(state.selectedModUncensors.value.error, '');
  queries[2].resolve({ ok: true, uncensor_entries: [{ guid: 'current' }] });
  await current;
  assert.equal(state.selectedModUncensors.value.entries[0].guid, 'current');
  assert.equal(state.selectedModUncensors.value.loading, false);
});

test('type dropdown sits between status and dependency filters and offers all four types', async () => {
  const position = source.indexOf('aria-label="模组类型筛选"');
  const begin = source.lastIndexOf('<select', position);
  const end = source.indexOf('</select>', position) + 9;
  const control = source.slice(begin, end);
  assert.ok(source.indexOf('aria-label="状态筛选"') < begin);
  assert.ok(source.indexOf('aria-label="角色卡依赖筛选"', end) > end);
  for (const type of ['', 'normal', 'uncensor', 'shader', 'studio']) {
    const html = await renderToString(createSSRApp({
      template: control, data: () => ({ ctx: { modFilters: { type }, applyModFilters: () => {} } })
    }));
    assert.equal((html.match(/<option /g) || []).length, 5);
    assert.ok(html.includes(`value="${type}" selected`));
    for (const label of ['全部类型', '普通模组', '解码模组', '着色器模组', '工作室模组']) assert.ok(html.includes(label));
  }
});

test('mod list requests carry type with other filters across pages and remove it on all-types', async () => {
  const app = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
  const begin = app.indexOf('async function loadModRows(');
  const end = app.indexOf('async function loadItemRows(', begin);
  const queries = [];
  const state = vm.createContext({
    URLSearchParams, libraryMode: { value: 'mods' }, modSelectionAnchorId: { value: 3 },
    modDatabase: { exists: true, loading: false, loadingMore: false, total: 10, limit: 1, hasMore: true },
    modFilters: { type: 'shader', author: 'Creator', status: 'warning', sortBy: 'guid', sortOrder: 'asc' },
    dependencyUsageFilter: { value: 'unused' }, modRows: { value: [] },
    selectedMod: { value: null }, selectedModItems: { value: [] },
    modBulkMode: { value: false }, stats: {}, log: () => {}, mapZipmodRow: row => row,
    window: { desktopApi: { backendRequest: async url => {
      queries.push(new URL(url, 'http://localhost').searchParams);
      return { ok: true, data: { exists: true, rows: [{ id: queries.length }], total: 3, has_more: true } };
    } } }
  });
  vm.runInContext(app.slice(begin, end), state);
  await state.loadModRows({ reset: true });
  await state.loadModRows();
  assert.equal(queries[0].get('offset'), '0');
  assert.equal(queries[1].get('offset'), '1');
  for (const query of queries) {
    assert.equal(query.get('mod_type'), 'shader');
    assert.equal(query.get('author'), 'Creator');
    assert.equal(query.get('status'), 'warning');
    assert.equal(query.get('usage'), 'unused');
  }
  assert.equal(state.modDatabase.filteredTotal, 3);
  assert.equal(state.stats.zipmods, 10);
  state.modFilters.type = '';
  await state.loadModRows({ reset: true });
  assert.equal(queries[2].has('mod_type'), false);
  assert.equal(queries[2].get('offset'), '0');
});
