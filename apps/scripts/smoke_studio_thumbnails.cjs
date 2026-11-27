// Production renderer with simulated thumbnail persistence. --native uses the indexed 2B hair.
const { app, BrowserWindow, ipcMain, nativeImage } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const { createUnityPreview } = require('../electron/unity-preview.cjs');
const root = path.resolve(__dirname, '..');
const native = process.argv.includes('--native');
const itemId = native ? 4011 : 42;
fs.mkdirSync(path.join(root, '.test-tmp'), { recursive: true });
const output = path.join(root, native ? `artifacts/thumbnail-camera-unity-${Date.now()}` : 'artifacts/studio-screenshot-ui-20261117');
fs.mkdirSync(output, { recursive: true });
app.setPath('userData', fs.mkdtempSync(path.join(root, '.test-tmp/studio-screenshot-')));
app.disableHardwareAcceleration();
if (!native) {
  app.commandLine.appendSwitch('use-angle', 'swiftshader');
  app.commandLine.appendSwitch('enable-unsafe-swiftshader');
}
const runtime = path.join(output, 'runtime');
const manager = native && createUnityPreview({
  getPlayer: () => path.join(root, 'build/unity6-preview-builtin/StarManager.Unity6Preview.exe'),
  getRuntime: () => runtime,
  prepare: async id => {
    const python = process.env.PYTHON_EXECUTABLE || 'D:/desktop_app/anaconda/envs/mm_env/python.exe';
    const command = "import json,sys;from pathlib import Path;from star_manager.services.unity_preview import prepare_unity_item_preview;print(json.dumps(prepare_unity_item_preview(int(sys.argv[1]),Path('backend/runtime/star_manager.sqlite'))))";
    const { stdout } = await promisify(execFile)(python, ['-c', command, String(id)], {
      cwd: root, env: { ...process.env, PYTHONPATH: path.join(root, 'backend'), STAR_MANAGER_RUNTIME_DIR: runtime }
    });
    return JSON.parse(stdout);
  }
});
if (manager) {
  for (const [channel, method] of [['prewarm', 'prewarm'], ['open', 'open'], ['command', 'command'], ['close', 'close']]) {
    ipcMain.handle(`unity-preview:${channel}`, (event, ...args) => manager[method](event.sender.id, ...args));
  }
}
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
let saved = null, releaseUpload = null, failUpload = false;
const uploads = [], errors = [], checks = [];
const item = () => ({ id: itemId, name: native ? '2B' : 'Studio screenshot sample', kind: native ? '300' : '__studio_item__',
  item_domain: native ? 'mod' : 'studio', source_type: 'mod', status: 'ok', unity3d_status: 'in_mod',
  thumbnail_status: saved ? 'ready' : 'not_applicable', thumbnail_url: saved ? `/preview.png?v=${uploads.length}` : '' });
ipcMain.handle('test:studio:request', async (_event, route, options) => {
  const url = new URL(route, 'http://mock');
  if (route === '/tasks') {
    assert.equal(options.body.task_type, 'check_game_dir', 'screenshot must not submit a PNG scan task');
    return { ok: true, task: { id: 'check', task_type: 'check_game_dir', status: 'running', data: {} } };
  }
  if (url.pathname === '/tasks/check') return { ok: true, task: {
    id: 'check', task_type: 'check_game_dir', status: 'completed', progress: 100, data: { is_valid: true }
  } };
  if (url.pathname === '/mods/database') return { ok: true,
    database: { exists: true, zipmod_count: 1, item_count: 1, mod_items: 1 } };
  if (url.pathname === '/mods/items') return { ok: true, data: { exists: true, total: 1, rows: [item()] } };
  if (url.pathname === '/mods/items/42/model-preview') return { ok: true, url: '/model.gltf' };
  if (url.pathname === `/mods/items/${itemId}/import-thumbnail`) {
    const data = options.body.image_data;
    assert.ok(data.startsWith('data:image/png;base64,'));
    const image = nativeImage.createFromDataURL(data);
    assert.deepEqual(image.getSize(), { width: 512, height: 512 });
    const bitmap = image.toBitmap();
    const colors = new Set();
    for (let i = 0; i < bitmap.length; i += 64) colors.add(bitmap.readUInt32LE(i));
    assert.ok(colors.size > 20, 'capture must contain the rendered model');
    uploads.push({ route, width: 512, height: 512, colors: colors.size });
    await new Promise(resolve => { releaseUpload = resolve; });
    if (failUpload) return { ok: false, error: '模拟写入失败' };
    saved = image.toPNG();
    fs.writeFileSync(path.join(output, 'screenshot.png'), saved);
    return { ok: true, item: item() };
  }
  return { ok: true, data: { authors: [], kinds: [], rows: [], exists: true, total: 0 },
    items: [], pending: [], achievements: [], preferences: {} };
});

function model() {
  const positions = new Float32Array([0, 1, 0, -1, -1, 1, 1, -1, 1, 0, -1, -1]);
  const indices = new Uint16Array([0, 1, 2, 0, 2, 3, 0, 3, 1, 1, 3, 2]);
  const bytes = Buffer.concat([Buffer.from(positions.buffer), Buffer.from(indices.buffer)]);
  return JSON.stringify({ asset: { version: '2.0' }, scene: 0, scenes: [{ nodes: [0] }],
    nodes: [{ mesh: 0 }], buffers: [{ byteLength: bytes.length,
      uri: `data:application/octet-stream;base64,${bytes.toString('base64')}` }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: positions.byteLength },
      { buffer: 0, byteOffset: positions.byteLength, byteLength: indices.byteLength }],
    accessors: [{ bufferView: 0, componentType: 5126, count: 4, type: 'VEC3', min: [-1,-1,-1], max: [1,1,1] },
      { bufferView: 1, componentType: 5123, count: 12, type: 'SCALAR' }],
    materials: [{ doubleSided: true, pbrMetallicRoughness: { baseColorFactor: [0.1,0.65,0.3,1], roughnessFactor: 0.5 } }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 }, indices: 1, material: 0 }] }] });
}
app.whenReady().then(async () => {
  const server = http.createServer((request, response) => {
    const isModel = request.url.startsWith('/model.gltf');
    response.writeHead(200, { 'Content-Type': isModel ? 'model/gltf+json' : 'image/png', 'Access-Control-Allow-Origin': '*' });
    response.end(isModel ? model() : saved);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const win = new BrowserWindow({ show: false, width: 1440, height: 1000, webPreferences: {
    preload: path.join(__dirname, 'fixtures/studio-thumbnails-preload.cjs'),
    additionalArguments: native ? [`--thumbnail-base=${base}`, '--native-thumbnail-preview'] : [`--thumbnail-base=${base}`], sandbox: false,
    contextIsolation: true, backgroundThrottling: false
  } });
  let failed = false;
  win.webContents.on('console-message', event => { if (event.level === 'error') errors.push(event.message); });
  const run = code => win.webContents.executeJavaScript(code);
  const until = async (condition, label) => {
    for (let i = 0; i < (native ? 1000 : 200); i++) { if (await condition()) return; await pause(40); }
    throw new Error(`Timed out: ${label}\n${await run('document.body.innerText.slice(-1800)')}`);
  };
  const click = label => run(`(() => {const n=[...document.querySelectorAll('button')].find(n =>
    (n.getAttribute('aria-label') || n.textContent.trim()) === ${JSON.stringify(label)});
    if (!n) throw Error('Missing button '+${JSON.stringify(label)}); n.click();})()`);
  const tool = "[...document.querySelectorAll('.item-tool-card')].find(n=>n.textContent.includes('重建缩略图')).querySelector('button')";
  const camera = "document.querySelector('.model-preview-thumbnail-button')";
  try {
    await win.loadFile(path.join(root, 'dist/index.html'));
    await until(() => run("document.body.textContent.includes('目录有效')"), 'startup validation');
    await win.webContents.insertCSS('*,*::before,*::after {animation:none !important;transition:none !important;}');
    await click('items');
    await until(() => run("!!document.querySelector('[data-item-key]')"), 'initial item');
    await run("document.querySelector('[data-item-key]').click()");
    await until(() => run(`!!(${tool})`), 'Studio tool');
    assert.equal(await run("document.querySelector('.item-detail-tabs') === null && !!document.querySelector('.source-mod-link')"), true);
    await until(() => run(`(${camera}) && !(${camera}).disabled`), 'autoplay preview ready');
    assert.equal(await run(`(${camera}).getAttribute('aria-label')`), '重建缩略图');
    if (native) {
      const checkCameraPosition = () => run(`(() => {
        const camera = (${camera}).getBoundingClientRect();
        const mannequin = document.querySelector('.model-preview-mannequin-button').getBoundingClientRect();
        return camera.right === mannequin.right && camera.width === mannequin.width && camera.top === mannequin.bottom + 6;
      })()`);
      assert.equal(await checkCameraPosition(), true);
      await click('放大 3D 预览');
      assert.equal(await checkCameraPosition(), true);
      await click('退出放大预览');
    }
    checks.push('Selecting an item loads its preview and exposes the camera button');
    failUpload = true;
    await run(`(${camera}).click()`);
    await until(() => Boolean(releaseUpload), 'first screenshot upload');
    assert.equal(await run(`(${tool}).disabled`), true);
    assert.equal(await run(`(${camera}).disabled && document.querySelector('.thumbnail-rebuild-panel') === null`), true);
    releaseUpload(); releaseUpload = null;
    await until(() => run("document.querySelector('.model-preview-thumbnail-error[role=alert]')?.textContent.includes('缩略图写入失败')"), 'inline upload failure');
    checks.push('Failed save shows an inline error and unlocks retry');
    failUpload = false;
    await run(native ? `(${camera}).click()` : `(${tool}).click()`);
    await until(() => Boolean(releaseUpload), 'retry screenshot upload');
    releaseUpload(); releaseUpload = null;
    await until(() => run("document.querySelector('[data-item-key] img')?.naturalWidth === 512"), 'saved image in list');
    await until(() => run("document.querySelector('.drawer-thumb img')?.naturalWidth === 512"), 'saved image in detail');
    assert.equal(await run("document.querySelector('.model-preview-thumbnail-error') === null"), true);
    if (native) {
      await run("document.querySelector('.unity-viewport img').decode()");
      const rect = await run(`(() => {
        const viewport = document.querySelector('.unity-viewport').getBoundingClientRect();
        return { x: Math.floor(viewport.left), y: Math.floor(viewport.top),
          width: Math.ceil(viewport.width), height: Math.ceil(viewport.height) };
      })()`);
      await win.webContents.capturePage(rect);
      await pause(250);
      fs.writeFileSync(path.join(output, 'camera.png'), (await win.webContents.capturePage(rect)).toPNG());
    }
    checks.push('Real 512px screenshot appears in both list and detail');
    await click(native ? '切换为黑色背景' : '下一个背景选项');
    await run(`(${camera}).click()`);
    await until(() => Boolean(releaseUpload), 'second screenshot upload');
    releaseUpload(); releaseUpload = null;
    await until(() => run("document.querySelector('[data-item-key] img')?.src.endsWith('v=3')"), 'replacement image URL');
    const screenshot = nativeImage.createFromBuffer(saved).toBitmap();
    assert.ok(screenshot[0] < 10 && screenshot[1] < 10 && screenshot[2] < 10, 'capture respects black preview background');
    checks.push('Taking another screenshot replaces the preview and respects the chosen background');
    await click('总览');
    await until(() => run("document.querySelectorAll('.action-item').length === 4"), 'Overview tool remains removed');
    await click('items');
    await until(() => run("document.querySelector('[data-item-key] img')?.naturalWidth === 512"), 'image retained across navigation');
    assert.deepEqual(errors, []);
    await run('new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))');
    await pause(250);
    fs.writeFileSync(path.join(output, 'items.png'), (await win.capturePage()).toPNG());
    fs.writeFileSync(path.join(output, 'report.json'), JSON.stringify({ checks, uploads, errors }, null, 2));
    process.stdout.write(JSON.stringify({ checks, uploads, errors }, null, 2) + '\n');
  } catch (error) {
    process.stderr.write(error.stack + '\n' + JSON.stringify({ uploads, errors }) + '\n');
    failed = true;
  } finally {
    if (manager) await manager.stopAll(true);
    win.destroy();
    await new Promise(resolve => server.close(resolve));
    app.exit(failed ? 1 : 0);
  }
}).catch(error => { process.stderr.write(error.stack); app.exit(1); });
