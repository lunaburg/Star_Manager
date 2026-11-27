const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const { pathToFileURL } = require('node:url');
const { createSSRApp } = require('vue');
const { renderToString } = require('vue/server-renderer');

const modulePromise = import(pathToFileURL(path.join(__dirname, '../src/startPlugins.js')).href);
const appSource = fs.readFileSync(path.join(__dirname, '../src/App.vue'), 'utf8');
const viewSource = fs.readFileSync(path.join(__dirname, '../src/components/views/StartView.vue'), 'utf8');

test('all six plugins are found at arbitrary depths with case-insensitive exact filenames', async () => {
  const { START_PLUGIN_DEFINITIONS, resolveStartPlugins } = await modulePromise;
  const files = START_PLUGIN_DEFINITIONS.map((definition, index) => {
    const parts = definition.relativePath.split('/');
    return {
      relative_path: `${parts[0]}/${parts[1]}/自定义/${index}/nested/${parts.at(-1)}`.toUpperCase(),
      enabled: true
    };
  });
  const items = resolveStartPlugins(files);
  assert.equal(items.length, 6);
  items.forEach((item, index) => {
    assert.equal(item.installed, true);
    assert.equal(item.enabled, true);
    assert.equal(item.itemError, '');
    assert.equal(item.actualPath, files[index].relative_path);
  });
});

test('disabled suffixes preserve the actual path and disabled state', async () => {
  const { resolveStartPlugins } = await modulePromise;
  for (const name of ['DHH_AI4.dl_', 'DHH_AI4.dll.dl_', 'DHH_AI4.dll.disabled']) {
    const relative_path = `BepInEx\\Plugins\\other\\${name}`;
    const item = resolveStartPlugins([{ relative_path, enabled: false }]).find(item => item.key === 'dhh');
    assert.equal(item.installed, true);
    assert.equal(item.enabled, false);
    assert.equal(item.actualPath, relative_path);
  }
});

test('similar filenames, wrong areas and path substrings do not match', async () => {
  const { resolveStartPlugins } = await modulePromise;
  const files = [
    'BepInEx/Plugins/HS2_PovX.Helper.dll',
    'BepInEx/Plugins/HS2_BetterAA.dll.bak',
    'BepInEx/Plugins/DHH_AI4.dll/Unrelated.dll',
    'BepInEx/patchers/DHH_AI4.dll',
    'BepInEx/core/HS2_Autosave.dll',
    'BepInEx/Plugins/BepInEx.SplashScreen.Patcher.BepInEx5.dll',
    'BepInEx/config/HS2Graphics.dll',
    'Backup/BepInEx/Plugins/HS2Graphics.dll',
    'BepInEx/Plugins/../core/DHH_AI4.dll'
  ].map(relative_path => ({ relative_path, enabled: true }));
  assert.ok(resolveStartPlugins(files).every(item => !item.installed));
});

test('duplicate locations and active/disabled siblings report conflicts regardless of order', async () => {
  const { resolveStartPlugins } = await modulePromise;
  for (const second of ['BepInEx/Plugins/other/DHH_AI4.dll', 'BepInEx/Plugins/DHH_AI4.dl_']) {
    const files = [
      { relative_path: 'BepInEx/Plugins/DHH_AI4.dll', enabled: true },
      { relative_path: second, enabled: false }
    ];
    for (const ordered of [files, [...files].reverse()]) {
      const item = resolveStartPlugins(ordered).find(item => item.key === 'dhh');
      assert.equal(item.installed, true);
      assert.match(item.itemError, /发现多个同名插件/);
      files.forEach(file => assert.ok(item.itemError.includes(file.relative_path)));
    }
  }
});

test('begin-page loader and toggle submit the discovered nested path and retain returned rename', async () => {
  const { resolveStartPlugins } = await modulePromise;
  const actualPath = 'BepInEx/Plugins/任意目录/deep/HS2_Autosave.dl_';
  const requests = [];
  const state = vm.createContext({
    paths: { gameDir: 'D:/HS2' },
    startPluginSettings: { loading: false, error: '', items: [] },
    resetStartPluginSettings() {}, resolveStartPlugins,
    START_SPECIAL_SETTING_DEFINITIONS: [], URLSearchParams,
    window: { desktopApi: { backendRequest: async (url, options) => {
      requests.push({ url, options });
      if (url.startsWith('/plugins/status?')) return { ok: true, data: { items: [{ relative_path: actualPath, enabled: false }] } };
      if (url.startsWith('/game/special-settings?')) return { ok: true, data: { items: [] } };
      return { ok: true, data: { enabled: true, relative_path: actualPath.replace('.dl_', '.dll') } };
    } } }
  });
  vm.runInContext(appSource.slice(appSource.indexOf('async function loadStartPluginSettings('), appSource.indexOf('async function loadPluginStats(')), state);
  vm.runInContext(appSource.slice(appSource.indexOf('async function toggleStartPlugin('), appSource.indexOf('function applyGameSetupPayload(')), state);
  assert.equal((await state.loadStartPluginSettings()).ok, true);
  assert.equal(requests.length, 2);
  const plugin = state.startPluginSettings.items.find(item => item.key === 'autosave');
  await state.toggleStartPlugin(plugin);
  assert.equal(requests[2].options.body.relative_path, actualPath);
  assert.equal(plugin.actualPath, actualPath.replace('.dl_', '.dll'));
  assert.equal(plugin.enabled, true);
  plugin.itemError = '重复插件';
  await state.toggleStartPlugin(plugin);
  assert.equal(requests.length, 3);
});

test('start-page switch renders conflicts as unavailable and shows discovered path on hover', async () => {
  const { resolveStartPlugins } = await modulePromise;
  const from = viewSource.indexOf('<section class="start-plugin-settings"');
  const to = viewSource.indexOf('</section>', from) + '</section>'.length;
  const files = [
    { relative_path: 'BepInEx/Plugins/新位置/DHH_AI4.dll', enabled: true },
    { relative_path: 'BepInEx/Plugins/a/HS2_Autosave.dll', enabled: true },
    { relative_path: 'BepInEx/Plugins/b/HS2_Autosave.dll', enabled: true }
  ];
  const app = createSSRApp({
    template: viewSource.slice(from, to),
    data: () => ({ ctx: { paths: { gameDir: 'D:/HS2' }, startPluginSettings: { loading: false, error: '', items: resolveStartPlugins(files) } } })
  });
  app.config.globalProperties.$t = value => value;
  const html = await renderToString(app);
  const buttons = html.match(/<button\b[^>]*>/g);
  assert.equal(buttons.length, 6);
  assert.equal(buttons.filter(button => /\sdisabled(?:[\s=>])/.test(button)).length, 5);
  assert.ok(html.includes('title="BepInEx/Plugins/新位置/DHH_AI4.dll"'));
  assert.ok(html.includes('不可用'));
});
