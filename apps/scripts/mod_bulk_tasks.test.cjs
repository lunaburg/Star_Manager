const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { createSSRApp } = require('vue');
const { renderToString } = require('vue/server-renderer');

const source = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
const from = source.indexOf('async function bulkRepairUnity3dFromGame(');
const to = source.indexOf('const missingThumbnailTargetItems =', from);
assert.ok(from > 0 && to > from);
const view = fs.readFileSync(path.join(__dirname, '../src/components/views/ModsView.vue'), 'utf8');
const toolbarFrom = view.indexOf('<div v-if="ctx.libraryMode === \'mods\' && ctx.modBulkMode"');
const toolbarTo = view.indexOf('</div>', toolbarFrom) + 6;
assert.ok(toolbarFrom > 0 && toolbarTo > toolbarFrom);
const toolbar = view.slice(toolbarFrom, toolbarTo);

const actions = [
  ['author', 'bulkUpdateModAuthors', 'openBulkAuthorPrompt'],
  ['unity3d', 'submitBulkRepairUnity3dFromGame', 'bulkRepairUnity3dFromGame'],
  ['organize', 'submitBulkOrganize', 'openBulkOrganizePrompt'],
  ['export', 'submitBulkExport', 'openBulkExportPrompt'],
  ['repack', 'submitBulkRepackUnity3d', 'openBulkRepackPrompt'],
  ['duplicates', 'submitBulkDuplicateCleanup', 'openBulkDuplicateCleanupPrompt'],
  ['delete', 'submitBulkDeleteZipmods', 'openBulkDeletePrompt']
];

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function harness() {
  const submission = deferred();
  const refresh = deferred();
  const calls = [];
  const state = vm.createContext({
    selectedModIds: { value: new Set([12, 34]) }, selectedModCount: { value: 2 },
    selectedMod: { value: { id: 12 } }, selectedModDiagnostics: { value: {} },
    bulkActionBusy: { value: '' },
    bulkAuthorPrompt: { open: true, value: '测试作者', error: '' },
    bulkUnity3dPrompt: { open: true }, bulkRepackPrompt: { open: true, error: '' },
    bulkDuplicateCleanupPrompt: { open: true, error: '' }, bulkDeletePrompt: { open: true, error: '' },
    bulkExportPrompt: { open: true, targetDir: 'D:/Exports', mode: 'copy', error: '' },
    bulkOrganizePrompt: { open: true, targetDir: 'D:/Exports', error: '' },
    paths: { outputDir: 'D:/Exports' }, log: () => {}, taskSummary: () => '部分完成',
    loadZipmodAuthors: async () => {}, saveAppSettings: async () => {},
    window: { requestAnimationFrame: callback => callback() }, document: { activeElement: null },
    refreshModDatabaseList: () => refresh.promise,
    invalidateItemBrowserRows: () => {},
    submitTask: (type, payload) => { calls.push({ type, payload }); return submission.promise; },
    submitTaskInBackground: async (type, payload, onDone) => {
      calls.push({ type, payload, onDone });
      return submission.promise;
    }
  });
  vm.runInContext(source.slice(from, to), state);
  return { state, submission, refresh, calls };
}

async function assertButtons(state, busy) {
  const html = await renderToString(createSSRApp({
    template: toolbar,
    data: () => ({ ctx: { libraryMode: 'mods', modBulkMode: true,
      selectedModCount: 2, bulkActionBusy: state.bulkActionBusy.value } })
  }));
  const buttons = html.match(/<button\b[^>]*>/g);
  assert.equal(buttons.length, 7);
  assert.equal(buttons.filter(button => /\sdisabled(?:[\s=>])/.test(button)).length, busy ? 7 : 0);
  assert.equal(buttons.filter(button => /aria-busy="true"/.test(button)).length, busy ? 1 : 0);
}

async function assertOtherActionsBlocked(h) {
  for (const [, submit, open] of actions) {
    await h.state[open]();
    await h.state[submit]();
  }
  assert.equal(h.calls.length, 1, 'a second task was submitted while one was active');
}

for (const [action, submit] of actions) {
  test(`${action}: locks all seven buttons through submission, execution and refresh`, async () => {
    const h = harness();
    await assertButtons(h.state, false);
    const started = h.state[submit]();
    assert.equal(h.state.bulkActionBusy.value, action);
    await assertButtons(h.state, true);
    await assertOtherActionsBlocked(h);
    h.submission.resolve({ status: 'completed' });
    let done;
    if (h.calls[0].onDone) {
      await started;
      assert.equal(h.state.bulkActionBusy.value, action, 'submission must not unlock a running task');
      await assertOtherActionsBlocked(h);
      done = h.calls[0].onDone({ status: 'completed' });
    } else {
      done = started;
    }
    await Promise.resolve();
    assert.equal(h.state.bulkActionBusy.value, action);
    h.refresh.resolve();
    await done;
    assert.equal(h.state.bulkActionBusy.value, '');
    await assertButtons(h.state, false);
  });

  test(`${action}: submission failure restores buttons`, async () => {
    const h = harness();
    const started = h.state[submit]();
    h.submission.reject(new Error('提交失败'));
    await started;
    assert.equal(h.state.bulkActionBusy.value, '');
    await assertButtons(h.state, false);
  });

  if (!['unity3d', 'organize'].includes(action)) {
    for (const status of ['failed', 'cancelled', 'completed']) {
      test(`${action}: ${status} restores buttons after completion handling`, async () => {
        const h = harness();
        const started = h.state[submit]();
        h.submission.resolve({ id: 'test-task', status: 'queued' });
        await started;
        const done = h.calls[0].onDone({ status, error: '任务失败' });
        h.refresh.resolve();
        await done;
        assert.equal(h.state.bulkActionBusy.value, '');
      });
    }
    test(`${action}: refresh failure releases the lock`, async () => {
      const h = harness();
      const started = h.state[submit]();
      h.submission.resolve({ id: 'test-task', status: 'queued' });
      await started;
      const done = h.calls[0].onDone({ status: 'completed' });
      h.refresh.reject(new Error('刷新失败'));
      await done;
      assert.equal(h.state.bulkActionBusy.value, '');
    });
  }
}

test('export: settings failure after acceptance does not unlock the running task', async () => {
  const h = harness();
  h.state.saveAppSettings = async () => { throw new Error('保存设置失败'); };
  const started = h.state.submitBulkExport();
  h.submission.resolve({ id: 'test-task', status: 'queued' });
  await started;
  assert.equal(h.state.bulkActionBusy.value, 'export');
  await assertOtherActionsBlocked(h);
  await h.calls[0].onDone({ status: 'failed' });
  assert.equal(h.state.bulkActionBusy.value, '');
});
