const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { pathToFileURL } = require('node:url');
const { createSSRApp } = require('vue');
const { renderToString } = require('vue/server-renderer');

const modulePromise = import(pathToFileURL(path.join(__dirname, '../src/remoteModProgress.js')).href);
const source = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');

function state() {
  return { taskIds: {}, taskGuids: {}, transfers: {}, progress: {}, statuses: {}, busyGuids: {} };
}

test('three independent tasks keep their own phase, percentage and bytes under interleaved updates', async () => {
  const { applyRemoteModProgress, remoteModInlineProgress } = await modulePromise;
  const remote = state();
  for (const [guid, id] of [['a', 'one'], ['b', 'two'], ['c', 'three']]) {
    remote.taskGuids[id] = [guid];
    remote.taskIds[guid] = id;
  }
  applyRemoteModProgress(remote, { id: 'one', status: 'running', phase: 'download', phase_progress: 15, downloaded_bytes: 150, total_bytes: 1000 });
  applyRemoteModProgress(remote, { id: 'two', status: 'running', phase: 'install', phase_progress: 10, downloaded_bytes: 2000, total_bytes: 2000 });
  applyRemoteModProgress(remote, { id: 'three', status: 'paused', phase: 'download', phase_progress: 80, downloaded_bytes: 800, total_bytes: 1000 });
  assert.equal(remoteModInlineProgress(remote, 'a').downloadProgress, 15);
  assert.equal(remoteModInlineProgress(remote, 'a').downloadedBytes, 150);
  assert.equal(remoteModInlineProgress(remote, 'b').installProgress, 10);
  assert.equal(remoteModInlineProgress(remote, 'c').downloadProgress, 80);
  assert.equal(remote.statuses.c, 'paused');
  applyRemoteModProgress(remote, { id: 'one', status: 'running', phase: 'download', phase_progress: 20, downloaded_bytes: 200 });
  assert.equal(remoteModInlineProgress(remote, 'a').downloadProgress, 20);
  assert.equal(remoteModInlineProgress(remote, 'c').downloadedBytes, 800);
});

test('batch task uses per-GUID progress and distinguishes installed, indexing and waiting files', async () => {
  const { applyRemoteModProgress, remoteModInlineProgress } = await modulePromise;
  const remote = state();
  remote.taskGuids.batch = ['a', 'b', 'c'];
  remote.taskIds = { a: 'batch', b: 'batch', c: 'batch' };
  applyRemoteModProgress(remote, { id: 'batch', status: 'running', phase: 'download', phase_progress: 50,
    file_progress: Object.fromEntries([['a', 10], ['b', 50], ['c', 90]].map(([guid, value]) => [guid, {
      phase: 'download', download_progress: value, downloaded_bytes: value * 10, total_bytes: 1000
    }])) });
  assert.deepEqual(['a', 'b', 'c'].map(guid => remoteModInlineProgress(remote, guid).downloadProgress), [10, 50, 90]);
  applyRemoteModProgress(remote, { id: 'batch', status: 'running', phase: 'install', phase_progress: 40,
    file_progress: {
      a: { phase: 'completed', download_progress: 100, install_progress: 100 },
      b: { phase: 'install', download_progress: 100, install_progress: 20 },
      c: { phase: 'downloaded', download_progress: 100, install_progress: 0 }
    } });
  assert.equal(remoteModInlineProgress(remote, 'a').installProgress, 100);
  assert.equal(remoteModInlineProgress(remote, 'b').installProgress, 20);
  assert.equal(remoteModInlineProgress(remote, 'c').installProgress, 0);
  assert.equal(remoteModInlineProgress(remote, 'c').message, '等待安装');
  assert.equal(remoteModInlineProgress(remote, 'a').message, '索引完成');
});

test('missing batch file snapshots never copy the batch aggregate into rows', async () => {
  const { applyRemoteModProgress, remoteModInlineProgress } = await modulePromise;
  const remote = state();
  remote.taskGuids.batch = ['a', 'b'];
  remote.taskIds = { a: 'batch', b: 'batch' };
  remote.byGuid = { a: { candidates: [{ file_size: 2048 }] } };
  applyRemoteModProgress(remote, { id: 'batch', status: 'running', phase: 'install', phase_progress: 60 });
  assert.equal(remoteModInlineProgress(remote, 'a').downloadProgress, 0);
  assert.equal(remoteModInlineProgress(remote, 'a').totalBytes, 2048);
  assert.equal(remoteModInlineProgress(remote, 'b').totalBytes, 0);
  assert.equal(remoteModInlineProgress(remote, 'b').installProgress, 0);
});

test('actual App task updates, inline reader and cleanup retain unrelated transfers', async () => {
  const { applyRemoteModProgress, remoteModInlineProgress } = await modulePromise;
  const remote = state();
  const context = vm.createContext({ cardDependencyRemote: remote, applyRemoteModProgress, remoteModInlineProgress,
    rememberTask() {}, seenTaskMessages: { value: new Set() }, normalizeCardDependencyGuid: d => d.mod_id,
    log() {}, taskName: {}, progress: {}, taskId: {}, taskHint: {}, stats: {}, paths: {} });
  const start = source.indexOf('function applyTask(');
  const end = source.indexOf('\nasync function ', start);
  // Extract exactly one function without depending on the following helper names.
  let depth = 0, finish;
  for (let i = source.indexOf('{', start); i < end; i++) {
    if (source[i] === '{') depth++;
    if (source[i] === '}' && --depth === 0) { finish = i + 1; break; }
  }
  vm.runInContext(source.slice(start, finish), context);
  vm.runInContext(source.slice(source.indexOf('function cardDependencyInlineProgress('), source.indexOf('async function loadCardDependencyRemoteCandidates(')), context);
  vm.runInContext(source.slice(source.indexOf('function clearCardDependencyDownloadTask('), source.indexOf('async function toggleCardDependencyDownload(')), context);
  remote.taskGuids = { one: ['a'], two: ['b'] };
  remote.taskIds = { a: 'one', b: 'two' };
  context.applyTask({ id: 'one', task_type: 'download_card_missing_mods', status: 'running', phase: 'download', phase_progress: 12 });
  context.applyTask({ id: 'two', task_type: 'download_card_missing_mods', status: 'running', phase: 'install', phase_progress: 75 });
  assert.equal(context.cardDependencyInlineProgress({ mod_id: 'a' }).downloadProgress, 12);
  assert.equal(context.cardDependencyInlineProgress({ mod_id: 'b' }).installProgress, 75);
  context.clearCardDependencyDownloadTask('one', ['a']);
  assert.equal(context.cardDependencyInlineProgress({ mod_id: 'a' }), null);
  assert.equal(context.cardDependencyInlineProgress({ mod_id: 'b' }).installProgress, 75);
  remote.taskGuids.old = ['b'];
  context.applyTask({ id: 'old', task_type: 'download_card_missing_mods', status: 'running', phase: 'download', phase_progress: 1 });
  context.clearCardDependencyDownloadTask('old', ['b']);
  assert.equal(context.cardDependencyInlineProgress({ mod_id: 'b' }).installProgress, 75);
});

test('actual dependency progress template renders three distinct percentages and byte counts', async () => {
  const { applyRemoteModProgress, remoteModInlineProgress } = await modulePromise;
  const remote = state();
  remote.taskGuids.batch = ['a', 'b', 'c'];
  remote.taskIds = { a: 'batch', b: 'batch', c: 'batch' };
  applyRemoteModProgress(remote, { id: 'batch', status: 'running', phase: 'download', phase_progress: 50,
    file_progress: Object.fromEntries([['a', 10], ['b', 50], ['c', 90]].map(([guid, value]) => [guid, {
      phase: 'download', download_progress: value, downloaded_bytes: value * 10, total_bytes: 1000
    }])) });
  const view = fs.readFileSync(path.join(__dirname, '../src/components/views/CharactersView.vue'), 'utf8');
  const from = view.indexOf('<div v-if="ctx.cardDependencyInlineProgress(dependency)"');
  const fragment = view.slice(from);
  const to = fragment.search(/<button\s+v-if="ctx.cardDependencyRemote.taskIds/);
  assert.ok(from > 0 && to > 0);
  const html = await renderToString(createSSRApp({
    template: `<div v-for="dependency in dependencies">${fragment.slice(0, to)}</div>`,
    data: () => ({ dependencies: ['a', 'b', 'c'].map(mod_id => ({ mod_id })), ctx: {
      cardDependencyRemote: remote,
      cardDependencyInlineProgress: dependency => remoteModInlineProgress(remote, dependency.mod_id),
      normalizeCardDependencyGuid: dependency => dependency.mod_id,
      formatDownloadedBytes: value => `${value} B`
    } })
  }));
  for (const percentage of [10, 50, 90]) {
    assert.ok(html.includes(`<strong>${percentage}%</strong>`));
    assert.ok(html.includes(`width:${percentage}%`));
    assert.ok(html.includes(`>${percentage * 10} B / 1000 B</small>`));
  }
});
