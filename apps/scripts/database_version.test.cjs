const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { createSSRApp } = require('vue');
const { renderToString } = require('vue/server-renderer');

const source = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
const checkFrom = source.indexOf('async function checkStartupDatabaseChanges(');
const checkTo = source.indexOf('async function loadModRows(', checkFrom);
const buildFrom = source.indexOf('async function buildModDatabase(');
const buildTo = source.indexOf('async function importExternalZipmods(', buildFrom);
assert.ok(checkFrom > 0 && checkTo > checkFrom && buildFrom > 0 && buildTo > buildFrom);

function harness(changes, auxiliaryModDirs = []) {
  const submitted = [];
  const requested = [];
  const state = vm.createContext({
    paths: { gameDir: 'D:/HS2' }, isBusy: { value: false },
    managerSettings: { auxiliaryModDirs }, URLSearchParams,
    gameDirStatus: { value: '目录有效' }, taskHint: { value: '' },
    modDatabase: { requiresFullRebuild: false, databaseVersion: '', builderVersion: '' },
    checkModDatabase: async () => {}, log: () => {},
    submitTask: async (type, payload) => submitted.push({ type, payload }),
    window: { desktopApi: { backendRequest: async (route) => {
      requested.push(route);
      return { ok: true, data: changes };
    } } }
  });
  vm.runInContext(source.slice(checkFrom, checkTo) + source.slice(buildFrom, buildTo), state);
  return { state, submitted, requested };
}

test('version mismatch requests a manual full rebuild without starting incremental work', async () => {
  for (const databaseVersion of ['', '0', '999']) {
    const { state, submitted } = harness({
      exists: true, requires_full_rebuild: true, needs_rebuild: true,
      database_version: databaseVersion, builder_version: '1',
      recommended_action: 'manual_full_rebuild'
    });
    await state.checkStartupDatabaseChanges();
    assert.equal(submitted.length, 0);
    assert.equal(state.modDatabase.requiresFullRebuild, true);
    assert.equal(state.modDatabase.databaseVersion, databaseVersion);
    assert.match(state.taskHint.value, /全量重建/);
    await state.buildModDatabase();
    assert.equal(submitted[0].type, 'build_mod_database');
    assert.equal(submitted[0].payload.mode, 'full');
  }
});

test('matching versions retain automatic incremental updates and forward card changes', async () => {
  const changes = { changed_total: 1 };
  const { state, submitted, requested } = harness({
    exists: true, requires_full_rebuild: false, needs_rebuild: true,
    recommended_action: 'auto_incremental', total_changes: 1,
    changes: { cards: changes }
  }, ['E:/附属 #mod%', 'F:/附属 +mods']);
  await state.checkStartupDatabaseChanges();
  assert.deepEqual(new URL(requested[0], 'http://localhost').searchParams.getAll('auxiliary_mod_dir'), [
    'E:/附属 #mod%', 'F:/附属 +mods'
  ]);
  assert.equal(submitted.length, 1);
  assert.equal(submitted[0].payload.mode, 'incremental');
  assert.equal(submitted[0].payload.card_changes, changes);
});

test('matching current database stays idle and ordinary rebuild remains incremental', async () => {
  const { state, submitted } = harness({ needs_rebuild: false });
  await state.checkStartupDatabaseChanges();
  assert.equal(submitted.length, 0);
  await state.buildModDatabase();
  assert.equal(submitted[0].payload.mode, 'incremental');
});

test('auxiliary directory selection appends unique paths and removing one retains the others', async () => {
  const from = source.indexOf('async function updateAuxiliaryModDirectories(');
  const to = source.indexOf('async function saveDefaultOutputDirectory(', from);
  assert.ok(from > 0 && to > from);
  const events = [];
  let selected = [];
  const state = vm.createContext({
    auxiliaryModDirectory: { busy: false, error: '', message: '' },
    isBusy: { value: false },
    managerSettings: { auxiliaryModDirs: ['D:/旧目录'] },
    gameDirStatus: { value: '目录有效' },
    window: { desktopApi: { selectDirectories: async () => selected } },
    saveAppSettings: async ({ auxiliaryModDirs }) => {
      events.push(['save', Array.from(auxiliaryModDirs)]);
      return { ok: true };
    },
    buildModDatabase: async () => {
      events.push(['build', Array.from(state.managerSettings.auxiliaryModDirs)]);
      return { status: 'completed' };
    }
  });
  vm.runInContext(source.slice(from, to), state);
  await state.updateAuxiliaryModDirectories();
  assert.deepEqual(events, []);
  selected = ['E:/额外模组', 'F:/备用模组', 'D:/旧目录'];
  await state.updateAuxiliaryModDirectories();
  await state.updateAuxiliaryModDirectories('E:/额外模组');
  assert.deepEqual(events, [
    ['save', ['D:/旧目录', 'E:/额外模组', 'F:/备用模组']],
    ['build', ['D:/旧目录', 'E:/额外模组', 'F:/备用模组']],
    ['save', ['D:/旧目录', 'F:/备用模组']],
    ['build', ['D:/旧目录', 'F:/备用模组']]
  ]);
});

test('Electron settings preserve the old single directory and respect an explicitly emptied list', () => {
  const main = fs.readFileSync(path.join(__dirname, '../electron/main.cjs'), 'utf8');
  const from = main.indexOf('function normalizeAuxiliaryModDirs(');
  const to = main.indexOf('function normalizeSettings(', from);
  assert.ok(from > 0 && to > from);
  const normalize = vm.runInNewContext(main.slice(from, to) + '\nnormalizeAuxiliaryModDirs;', {
    path: path.win32, process: { platform: 'win32' }
  });
  assert.deepEqual(Array.from(normalize({ auxiliaryModDir: 'D:/旧目录' })), ['D:/旧目录']);
  assert.deepEqual(Array.from(normalize({ auxiliaryModDir: 'D:/旧目录', auxiliaryModDirs: [] })), []);
  assert.deepEqual(Array.from(normalize({ auxiliaryModDirs: ['D:/Mods', 'd:\\mods\\', 'E:/Mods'] })), ['D:/Mods', 'E:/Mods']);
});

test('actual rebuild button shows required mode and both versions', async () => {
  const click = source.indexOf('@click="buildModDatabase"');
  const from = source.lastIndexOf('<button', click);
  const to = source.indexOf('</button>', click) + 9;
  const template = source.slice(from, to);
  for (const requiresFullRebuild of [false, true]) {
    const html = await renderToString(createSSRApp({
      template,
      data: () => ({
        isBusy: false, activeAction: '', buildModDatabase: () => {},
        modDatabase: { requiresFullRebuild, databaseVersion: requiresFullRebuild ? '' : '1', builderVersion: '1' }
      })
    }));
    assert.ok(html.includes(requiresFullRebuild ? '>全量重建数据库<' : '>重建数据库<'));
    assert.ok(html.includes('构建器版本：1'));
    assert.ok(html.includes(requiresFullRebuild ? '数据库版本：未标记' : '数据库版本：1'));
  }
});
