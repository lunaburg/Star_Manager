const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
const restoreFrom = source.indexOf('function restoreItemKindNavigation()');
const persistFrom = source.indexOf('function persistItemKindNavigation()', restoreFrom);
const restoreCall = source.indexOf('restoreItemKindNavigation();', persistFrom);
assert.ok(restoreFrom >= 0 && persistFrom > restoreFrom && restoreCall > persistFrom);
const navigationFunctions = [
  source.slice(restoreFrom, persistFrom),
  source.slice(persistFrom, restoreCall)
].join('\n');

function createState(savedValue) {
  const values = new Map();
  if (savedValue !== undefined) values.set('star-manager.item-kind-navigation', savedValue);
  return vm.createContext({
    window: {
      localStorage: {
        getItem: key => values.get(key) || null,
        setItem: (key, value) => values.set(key, value)
      }
    },
    ITEM_KIND_NAV_STORAGE_KEY: 'star-manager.item-kind-navigation',
    ITEM_KIND_LABELS: { '240': '女/服饰/上衣', '241': '女/服饰/下衣' },
    TOPBAR_KIND_GROUPS: [{
      key: 'female', categories: [{ key: 'clothes', kinds: ['240', '241'] }]
    }],
    itemKindLevel: { value: 'categories' },
    itemKindGroup: { value: 'male' },
    itemKindCategory: { value: '' },
    itemFilters: { kind: '' },
    values
  });
}

test('restores and persists a valid topbar subcategory and Kind selection', () => {
  const state = createState(JSON.stringify({
    level: 'children', group: 'female', category: 'clothes', kind: '240'
  }));
  vm.runInContext(navigationFunctions, state);

  state.restoreItemKindNavigation();
  assert.equal(state.itemKindLevel.value, 'children');
  assert.equal(state.itemKindGroup.value, 'female');
  assert.equal(state.itemKindCategory.value, 'clothes');
  assert.equal(state.itemFilters.kind, '240');

  state.itemFilters.kind = '241';
  state.persistItemKindNavigation();
  assert.deepEqual(JSON.parse(state.values.get('star-manager.item-kind-navigation')),
    { level: 'children', group: 'female', category: 'clothes', kind: '241' });
});

test('invalid or obsolete topbar state falls back to the default category view', () => {
  const state = createState(JSON.stringify({
    level: 'children', group: 'removed-group', category: 'removed-category', kind: 'missing'
  }));
  vm.runInContext(navigationFunctions, state);

  state.restoreItemKindNavigation();

  assert.equal(state.itemKindLevel.value, 'categories');
  assert.equal(state.itemKindGroup.value, 'male');
  assert.equal(state.itemKindCategory.value, '');
  assert.equal(state.itemFilters.kind, '');
});
