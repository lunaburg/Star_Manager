const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');

function extractFunction(name, nextName) {
  const from = source.indexOf(`async function ${name}(`);
  const to = source.indexOf(`\nfunction ${nextName}(`, from) >= 0
    ? source.indexOf(`\nfunction ${nextName}(`, from)
    : source.indexOf(`\nasync function ${nextName}(`, from);
  assert.ok(from >= 0 && to > from, `could not find ${name}`);
  return source.slice(from, to);
}

test('stale item rows reload without losing the saved filter state or scroll position', async () => {
  const calls = [];
  const state = vm.createContext({
    libraryMode: { value: 'items' },
    activeView: { value: 'mods' },
    backendReady: { value: true },
    itemRowsStale: true,
    modLibraryScrollPositions: { items: 18420 },
    modTableScrollTarget: { value: { scrollTop: 18420 } },
    itemDatabase: { loading: false, loadingMore: false, checked: true, exists: true, loadedCount: 300 },
    checkModDatabase: async () => true,
    loadItemRows: async (options) => {
      calls.push(['load', options]);
      return [{ id: 1 }];
    },
    loadItemFilters: async () => calls.push(['filters']),
    nextTick: async () => {},
    restoreModTableScrollPosition: (mode) => calls.push(['restore', mode])
  });
  vm.runInContext(extractFunction('ensureItemDatabaseLoaded', 'selectedItemRefreshSnapshot'), state);

  await state.ensureItemDatabaseLoaded();

  assert.equal(calls[0][0], 'load');
  assert.equal(calls[0][1].reset, true);
  assert.equal(calls[0][1].preserveViewport, true);
  assert.ok(calls.some(([name, mode]) => name === 'restore' && mode === 'items'));
  assert.equal(state.itemRowsStale, false);
  assert.equal(state.modLibraryScrollPositions.items, 18420);
});

test('item list refresh query retains the active filters', () => {
  const state = vm.createContext({
    URLSearchParams,
    itemDatabase: { limit: 96 },
    itemFilters: {
      search: 'blue coat', kind: '1', author: 'Creator', authorMissing: false,
      status: 'error', source: 'mod'
    },
    itemNavigationZipmodId: { value: 0 },
    dependencyUsageFilter: { value: 'unused' },
    paths: { gameDir: 'D:\\HS2' },
    encodeQuery: encodeURIComponent
  });
  const from = source.indexOf('function buildItemRowsQuery(');
  const to = source.indexOf('function itemPageOffset(', from);
  assert.ok(from >= 0 && to > from);
  vm.runInContext(source.slice(from, to), state);

  const query = state.buildItemRowsQuery({ offset: 0, includeTotal: true });
  assert.equal(query.get('search'), 'blue coat');
  assert.equal(query.get('kind'), '1');
  assert.equal(query.get('author'), 'Creator');
  assert.equal(query.get('status'), 'error');
  assert.equal(query.get('usage'), 'unused');
  assert.equal(query.get('source'), 'mod');
  assert.equal(query.get('game_dir'), 'D:\\HS2');
});

function summaryRefreshHarness(database = { exists: true, zipmod_count: 20, item_count: 1000 }) {
  const calls = [];
  const rows = Array.from({ length: 9 }, (_, i) => ({ id: i + 1 }));
  const state = vm.createContext({
    paths: { gameDir: '' }, stats: {}, taskHint: { value: '' }, modDatabase: {},
    itemDatabase: { checked: true, exists: true, total: 9, limit: 256, loadedCount: 9, offset: 9 },
    itemRows: { value: rows }, itemLoadedPages: new Set([0]), itemPageRequests: new Map(),
    itemPrefetchEpoch: 0, itemPrefetchTimer: null, itemViewportPages: null,
    itemRowsRequestSeq: 1, itemRequestSerial: 0, itemRequestSession: 'summary-test',
    activeView: { value: 'mods' }, libraryMode: { value: 'items' },
    selectedItem: { value: null }, modRows: { value: [] }, selectedMod: { value: null },
    selectedModIds: { value: new Set() }, selectedModItems: { value: [] },
    encodeQuery: encodeURIComponent, log: () => {}, mapModItemRow: row => row,
    buildItemRowsQuery: ({ offset }) => new URLSearchParams({ offset }),
    window: {
      clearTimeout: () => {},
      desktopApi: {
        backendRequest: async route => {
          calls.push(route);
          if (route === '/mods/database') return { ok: true, database };
          const offset = Number(new URL(route, 'http://mock').searchParams.get('offset'));
          return { ok: true, data: { exists: true, total: null, rows: rows.slice(offset, offset + 256) } };
        }
      }
    }
  });
  vm.runInContext(extractFunction('checkModDatabase', 'checkStartupDatabaseChanges'), state);
  const from = source.indexOf('function itemPageOffset(');
  const to = source.indexOf('function waitForAnimationFrame(', from);
  vm.runInContext(source.slice(from, to), state);
  return { state, calls, rows };
}

test('a late post-delete database summary cannot inflate the filtered list or create blank pages', async () => {
  const { state, calls, rows } = summaryRefreshHarness();
  // The filtered count/page has already returned. A deletion's slower global
  // summary completes afterwards, before the existing idle prefetch timer.
  assert.equal(await state.checkModDatabase(), true);
  const offset = state.nextUnloadedItemPage();
  if (offset != null) await state.loadItemPage(offset);

  assert.equal(state.itemDatabase.total, 9);
  assert.equal(state.itemRows.value, rows);
  assert.equal(state.itemRows.value.filter(Boolean).length, 9);
  assert.equal(state.itemDatabase.loadedCount, 9);
  assert.equal(offset, null, 'no phantom page should be requested outside the filter result');
  assert.deepEqual(calls, ['/mods/database']);
  assert.equal(state.stats.modItems, 1000, 'the global summary still updates');
});

test('a summary preserves an empty filtered result in a nonempty database', async () => {
  const { state } = summaryRefreshHarness();
  state.itemDatabase.total = 0;
  state.itemDatabase.loadedCount = 0;
  state.itemRows.value = [];
  await state.checkModDatabase();
  assert.equal(state.itemDatabase.total, 0);
  assert.equal(state.itemRows.value.length, 0);
});

test('a builtin-only summary preserves the active filtered rows and count', async () => {
  const { state, rows } = summaryRefreshHarness({ exists: true, zipmod_count: 0, item_count: 0, builtin_item_count: 100 });
  await state.checkModDatabase();
  assert.equal(state.itemDatabase.total, 9);
  assert.equal(state.itemRows.value, rows);
  assert.equal(state.stats.builtinItems, 100);
});

test('missing or truly empty databases clear the item list and pending reads', async () => {
  for (const database of [{ exists: false }, { exists: true, zipmod_count: 2, item_count: 0 }]) {
    const { state } = summaryRefreshHarness(database);
    state.itemPageRequests.set(256, { id: 'pending-read', cancelled: false });
    await state.checkModDatabase();
    assert.equal(state.itemDatabase.total, 0);
    assert.equal(state.itemDatabase.loadedCount, 0);
    assert.equal(state.itemRows.value.length, 0);
    assert.equal(state.itemLoadedPages.size, 0);
    assert.equal(state.itemPageRequests.size, 0);
  }
});
