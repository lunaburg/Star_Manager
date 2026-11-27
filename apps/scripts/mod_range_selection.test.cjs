const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
const from = source.indexOf('function enterModBulkMode(');
const to = source.indexOf('async function openModItemInItemBrowser(', from);
const filterFrom = source.indexOf('async function applyModFilters(');
const filterTo = source.indexOf('function setModSort(', filterFrom);
assert.ok(from > 0 && to > from && filterFrom > 0 && filterTo > filterFrom);
function harness(ids = [40, 7, 100, 2, 65]) {
  const state = vm.createContext({
    modRows: { value: ids.map(id => ({ id })) }, selectedMod: { value: null },
    selectedModIds: { value: new Set() }, modSelectionAnchorId: { value: null },
    modBulkMode: { value: false }, libraryMode: { value: 'mods' },
    visibleModIds: { get value() { return state.modRows.value.map(row => Number(row.id)); } },
    allVisibleModsSelected: { value: false },
    selectMod: row => { state.selectedMod.value = row; },
    ensureModDatabaseLoaded: async () => {}, loadModRows: async () => {}
  });
  vm.runInContext(source.slice(from, to) + source.slice(filterFrom, filterTo), state);
  return state;
}
const selected = state => [...state.selectedModIds.value].sort((a,b) => a-b);
test('plain first row then Shift last selects inclusive displayed order and enters bulk mode', () => {
  const s = harness();
  s.handleModRowClick(s.modRows.value[0]);
  assert.equal(s.modBulkMode.value, false);
  assert.deepEqual(selected(s), []);
  s.handleModRowClick(s.modRows.value[4], { shiftKey: true });
  assert.equal(s.modBulkMode.value, true);
  assert.deepEqual(selected(s), [2,7,40,65,100]);
  assert.equal(s.selectedMod.value.id, 65);
});
test('reverse selection and repeated Shift clicks keep the original anchor and other selections', () => {
  const s = harness();
  s.modBulkMode.value = true;
  s.selectedModIds.value.add(40);
  s.handleModRowClick(s.modRows.value[4]);
  s.handleModRowClick(s.modRows.value[2], { shiftKey: true });
  assert.deepEqual(selected(s), [2,40,65,100]);
  s.handleModRowClick(s.modRows.value[1], { shiftKey: true });
  assert.deepEqual(selected(s), [2,7,40,65,100]);
  assert.equal(s.modSelectionAnchorId.value, 65);
});
test('checkbox Shift selection adds the range even if endpoint is already checked', () => {
  const s = harness();
  s.enterModBulkMode();
  s.toggleModSelection(s.modRows.value[4]);
  s.toggleModSelection(s.modRows.value[0]);
  const checkbox = { type: 'checkbox', checked: false };
  s.toggleModSelection(s.modRows.value[4], { shiftKey: true, currentTarget: checkbox });
  assert.equal(checkbox.checked, true);
  assert.deepEqual(selected(s), [2,7,40,65,100]);
  s.toggleModSelection(s.modRows.value[4]);
  assert.deepEqual(selected(s), [2,7,40,100]);
});
test('newly appended rows participate in range selection', () => {
  const s = harness([8,3]);
  s.handleModRowClick(s.modRows.value[0]);
  s.modRows.value.push({id:30}, {id:1});
  s.handleModRowClick(s.modRows.value[3], { shiftKey: true });
  assert.deepEqual(selected(s), [1,3,8,30]);
});
test('missing anchor falls back to current row without selecting unrelated rows', () => {
  const s = harness();
  s.modSelectionAnchorId.value = 999;
  s.handleModRowClick(s.modRows.value[2], { shiftKey: true });
  assert.deepEqual(selected(s), [100]);
  assert.equal(s.modSelectionAnchorId.value, 100);
});
test('exit, select-all and removed anchors reset the range start', () => {
  const s = harness();
  s.handleModRowClick(s.modRows.value[0]);
  s.toggleAllVisibleMods();
  assert.equal(s.modSelectionAnchorId.value, null);
  s.handleModRowClick(s.modRows.value[0]);
  s.modRows.value.shift();
  s.syncSelectedModIdsWithVisibleRows();
  assert.equal(s.modSelectionAnchorId.value, null);
  s.handleModRowClick(s.modRows.value[0]);
  s.exitModBulkMode();
  assert.equal(s.modSelectionAnchorId.value, null);
  assert.deepEqual(selected(s), []);
});
test('filtering or sorting clears the anchor before asynchronous reload', async () => {
  const s = harness();
  s.handleModRowClick(s.modRows.value[0]);
  const pending = s.applyModFilters();
  assert.equal(s.modSelectionAnchorId.value, null);
  await pending;
});
