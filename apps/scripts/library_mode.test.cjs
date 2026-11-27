const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
const from = source.indexOf('function setLibraryMode(');
const to = source.indexOf('function isPoseItemKind(', from);
assert.ok(from > 0 && to > from);

for (const modTab of ['详情', '物品', '诊断']) {
  test(`browser round trips preserve the mod detail tab: ${modTab}`, () => {
    const calls = [];
    const state = vm.createContext({
      libraryMode: { value: 'mods' }, modTab: { value: modTab },
      itemNavigationZipmodId: { value: 12 },
      exitModBulkMode: () => calls.push('exitBulk'),
      ensureItemDatabaseLoaded: () => calls.push('items'),
      ensureModDatabaseLoaded: () => calls.push('mods')
    });
    vm.runInContext(source.slice(from, to), state);
    for (const mode of ['mods', 'items', 'items', 'mods', 'items', 'mods']) {
      state.setLibraryMode(mode);
      assert.equal(state.libraryMode.value, mode);
      assert.equal(state.modTab.value, modTab);
    }
    assert.equal(state.itemNavigationZipmodId.value, 0);
    assert.equal(calls.filter(call => call === 'exitBulk').length, 3);
    assert.equal(calls.filter(call => call === 'items').length, 3);
    assert.equal(calls.filter(call => call === 'mods').length, 3);
  });
}
