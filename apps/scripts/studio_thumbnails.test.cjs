const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { createSSRApp } = require('vue');
const { renderToString } = require('vue/server-renderer');
const app = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
const view = fs.readFileSync(path.join(__dirname, '../src/components/views/ModsView.vue'), 'utf8');

test('Studio rows use extracted URLs and retain placeholders only when absent', () => {
  const from = app.indexOf('function mapModItemRow(');
  const to = app.indexOf('function currentErrorItemFilterPayload', from);
  const state = vm.createContext({
    backendAssetUrl: value => value ? `http://local${value}` : '',
    itemFallbackThumbnailUrl: () => 'studio-placeholder.png',
    normalizeItemStatus: () => 'ready', itemKindLabel: () => 'Studio'
  });
  vm.runInContext(app.slice(from, to), state);
  const row = state.mapModItemRow({ id: 2, kind: '__studio_item__', item_domain: 'studio',
                                  thumbnail_url: '/mods/thumbnails?path=studio/test.png' });
  assert.equal(row.thumbnailUrl, 'http://local/mods/thumbnails?path=studio/test.png');
  assert.equal(row.fallbackThumbnail, false);
  assert.equal(state.mapModItemRow({ item_domain: 'studio' }).thumbnailUrl, 'studio-placeholder.png');
});

function harness() {
  const imports = [];
  const state = vm.createContext({
    modelPreviewReady: { value: true }, thumbnailChoiceBusy: { value: false },
    thumbnailChoiceError: { value: '' }, thumbnailChoiceOpen: { value: true },
    modelPreview: { value: { captureScreenshot: async () => 'data:image/png;base64,captured' } },
    ctx: { selectedItem: { id: 42, itemDomain: 'studio' }, repairThumbnailItem: async (...args) => {
      imports.push(args); return true;
    } }
  });
  state.thumbnailCaptureDisabled = {
    get value() {
      return !state.modelPreviewReady.value || state.thumbnailChoiceBusy.value || state.ctx.isBusy || state.ctx.repairingThumbnailItemId != null;
    }
  };
  const from = view.indexOf('async function importThumbnailFromPreview(');
  const to = view.indexOf('watch(() => ctx.selectedItem?.id', from);
  vm.runInContext(view.slice(from, to), state);
  return { state, imports };
}

test('Studio tool captures the preview and locks until screenshot persistence completes', async () => {
  const h = harness();
  let release;
  h.state.ctx.repairThumbnailItem = async (...args) => {
    h.imports.push(args); return new Promise(resolve => { release = resolve; });
  };
  const pending = h.state.importThumbnailFromPreview();
  await Promise.resolve();
  assert.equal(h.state.thumbnailChoiceBusy.value, true);
  await h.state.importThumbnailFromPreview();
  assert.equal(h.imports.length, 1);
  assert.equal(h.imports[0][0].id, 42);
  assert.equal(h.imports[0][1].imageData, 'data:image/png;base64,captured');
  release(true);
  await pending;
  assert.equal(h.state.thumbnailChoiceBusy.value, false);
});

test('capture and save failures surface inline and allow retry', async () => {
  const h = harness();
  h.state.modelPreview.value.captureScreenshot = async () => { throw Error('capture failed'); };
  await h.state.importThumbnailFromPreview();
  assert.match(h.state.thumbnailChoiceError.value, /capture failed/);
  assert.equal(h.state.thumbnailChoiceBusy.value, false);
  assert.equal(h.imports.length, 0);
  h.state.modelPreview.value.captureScreenshot = async () => 'data:image/png;base64,captured';
  h.state.ctx.repairThumbnailItem = async () => false;
  await h.state.importThumbnailFromPreview();
  assert.match(h.state.thumbnailChoiceError.value, /缩略图写入失败/);
  assert.equal(h.state.thumbnailChoiceBusy.value, false);
});

test('unloaded or switched previews cannot be saved to another item', async () => {
  const h = harness();
  h.state.modelPreviewReady.value = false;
  await h.state.importThumbnailFromPreview();
  assert.equal(h.imports.length, 0);
  h.state.modelPreviewReady.value = true;
  h.state.ctx.repairingThumbnailItemId = 41;
  await h.state.importThumbnailFromPreview();
  assert.equal(h.imports.length, 0);
  h.state.ctx.repairingThumbnailItemId = null;
  let release;
  h.state.modelPreview.value.captureScreenshot = () => new Promise(resolve => { release = resolve; });
  const pending = h.state.importThumbnailFromPreview();
  h.state.ctx.selectedItem = { id: 43 };
  release('data:image/png;base64,captured');
  await pending;
  assert.equal(h.imports.length, 0);
  assert.match(h.state.thumbnailChoiceError.value, /物品已切换/);
});

test('single-item tool renders its pending state and disabled control', async () => {
  const label = view.indexOf('<strong>重建缩略图</strong>');
  const from = view.indexOf('<button', label);
  const template = view.slice(from, view.indexOf('</button>', from) + 9);
  for (const [ready, busy] of [[false, false], [true, false], [true, true]]) {
    const html = await renderToString(createSSRApp({ template,
      methods: { importThumbnailFromPreview() {} },
      data: () => ({ modelPreviewReady: ready, thumbnailChoiceBusy: busy, thumbnailCaptureDisabled: !ready || busy,
        ctx: { isBusy: false, repairingThumbnailItemId: null, selectedItem: { id: 42 } } }) }));
    assert.equal(html.includes('disabled'), !ready || busy);
    assert.ok(html.includes(busy ? '重建中…' : '重建'));
  }
});

test('screenshot upload updates the visible Studio row and detail without rescanning mods', async () => {
  for (const switchSelection of [false, true]) {
  const item = { id: 42, itemDomain: 'studio', raw: { item_id: '2', zipmod_id: 1, csv_path: 'studio.csv' } };
  const requests = [];
  let release;
  const state = vm.createContext({
    selectedItem: { value: item }, selectedMod: { value: null },
    repairingThumbnailItemId: { value: null }, libraryMode: { value: 'items' },
    itemRows: { value: [item] }, log: () => {}, loadAchievements: async () => {},
    mapModItemRow: row => ({ ...row, itemDomain: row.item_domain }),
    window: { desktopApi: { backendRequest: async (route, options) => {
      requests.push({ route, options });
      return new Promise(resolve => { release = resolve; });
    } } }
  });
  const from = app.indexOf('async function repairThumbnailItem(');
  vm.runInContext(app.slice(from, app.indexOf('async function deleteSelectedItem', from)), state);
  const pending = state.repairThumbnailItem(item, { imageData: 'data:image/png;base64,captured' });
  assert.equal(state.repairingThumbnailItemId.value, 42);
  assert.equal(requests[0].route, '/mods/items/42/import-thumbnail');
  assert.equal(requests[0].options.body.image_data, 'data:image/png;base64,captured');
  if (switchSelection) {
    state.selectedItem.value = { id: 43, itemDomain: 'studio' };
    state.libraryMode.value = 'mods';
  }
  release({ ok: true, item: { id: 42, item_domain: 'studio', thumbnail_url: '/new.png' } });
  assert.equal(await pending, true);
  assert.equal(state.itemRows.value[0].thumbnail_url, '/new.png');
  assert.equal(state.selectedItem.value.itemDomain, 'studio');
  assert.equal(state.selectedItem.value.id, switchSelection ? 43 : 42, 'saving must preserve a newer selection');
  assert.equal(state.repairingThumbnailItemId.value, null);
  assert.equal(requests.length, 1);
  }
});
