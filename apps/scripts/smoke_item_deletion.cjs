// Production renderer, mock data only: hold a deletion's summary response
// until the item browser has already loaded its smaller filtered result.
const { app, BrowserWindow, ipcMain } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
fs.mkdirSync(path.join(root, '.test-tmp'), { recursive: true });
fs.mkdirSync(path.join(root, 'artifacts'), { recursive: true });
app.setPath('userData', fs.mkdtempSync(path.join(root, '.test-tmp/item-deletion-')));
app.disableHardwareAcceleration();
app.commandLine.appendSwitch('in-process-gpu');
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const requests = [], errors = [], checks = [];
let deleted = false, holdNextSummary = false, heldSummary = null;

ipcMain.handle('test:deletion:request', async (_event, route) => {
  const url = new URL(route, 'http://mock');
  requests.push(route);
  if (url.pathname.endsWith('/delete')) {
    deleted = true;
    holdNextSummary = true;
    return { ok: true };
  }
  if (url.pathname === '/mods/database') {
    if (holdNextSummary) {
      holdNextSummary = false;
      await new Promise(resolve => { heldSummary = resolve; });
    }
    return { ok: true, database: { exists: true, zipmod_count: 20, item_count: deleted ? 1000 : 1010 } };
  }
  if (url.pathname.endsWith('/diagnostics')) return { ok: true, can_delete: true, issues: [] };
  if (url.pathname === '/mods/zipmods') return { ok: true, data: { exists: true, total: 1, rows: [
    { id: 1, name: 'Mock removable mod', guid: 'mock', author: 'Test', status: 'ok', item_count: 10 }
  ] } };
  if (url.pathname === '/mods/items') {
    const offset = Number(url.searchParams.get('offset') || 0);
    const limit = Number(url.searchParams.get('limit') || 256);
    const total = deleted ? 9 : 19;
    return { ok: true, data: {
      exists: true, total: url.searchParams.get('include_total') === '0' ? null : total,
      rows: Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, i) => ({
        id: offset + i + 1, name: `Filtered item ${offset + i + 1}`, kind: '205',
        status: 'ok', source_type: 'mod', item_domain: 'studio'
      }))
    } };
  }
  return { ok: true, data: { authors: [], kinds: [], rows: [], exists: true, total: 0 }, items: [] };
});

app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, width: 1440, height: 1000, webPreferences: {
    preload: path.join(__dirname, 'fixtures/navigation-preload.cjs'),
    additionalArguments: ['--item-deletion-test'], sandbox: false,
    contextIsolation: true, backgroundThrottling: false
  } });
  win.webContents.on('console-message', event => { if (event.level === 'error') errors.push(event.message); });
  const run = source => win.webContents.executeJavaScript(source);
  const until = async (condition, label) => {
    for (let i = 0; i < 150; i++) { if (await condition()) return; await pause(20); }
    throw new Error(`Timed out: ${label}`);
  };
  const click = async label => {
    await until(() => run(`[...document.querySelectorAll('button')].some(n => (n.getAttribute('aria-label') || n.textContent.trim()) === ${JSON.stringify(label)})`), `button ${label}`);
    await run(`(() => { const n=[...document.querySelectorAll('button')].find(n => (n.getAttribute('aria-label') || n.textContent.trim()) === ${JSON.stringify(label)}); n.click(); })()`);
  };
  const inspect = () => run(`(() => {
    const cards=[...document.querySelectorAll('.compact-item-card')];
    return { loaded: cards.filter(n => n.dataset.itemKey).length,
      placeholders: cards.filter(n => n.classList.contains('compact-item-card--loading')).length,
      images: cards.filter(n => n.querySelector('img')?.naturalWidth > 0).length,
      search: document.querySelector('input[aria-label="搜索物品名字或模组 GUID"]')?.value };
  })()`);
  try {
    await win.loadFile(path.join(root, 'dist/index.html'));
    await until(() => run("!!document.querySelector('.start-view')"), 'startup');
    await win.webContents.insertCSS('*,*::before,*::after {animation:none !important;transition:none !important;}');
    await click('items');
    await until(async () => (await inspect()).loaded === 19, 'initial items');
    await run(`(() => {const n=document.querySelector('input[aria-label="搜索物品名字或模组 GUID"]'); n.value='Filtered'; n.dispatchEvent(new Event('input', {bubbles:true}));})()`);
    await pause(300);
    await click('mods');
    await until(() => run("!!document.querySelector('.mod-table-body tbody tr')"), 'mod row');
    await run("document.querySelector('.mod-table-body tbody tr').click()");
    await click('诊断');
    await click('删除模组');
    await click('确认删除模组');
    await until(() => Boolean(heldSummary), 'post-delete summary waiting');
    await click('items');
    await until(async () => (await inspect()).loaded === 9, 'filtered page before delayed summary');
    heldSummary(); heldSummary = null;
    // Allow the real 500ms idle prefetch to expose phantom pages.
    await pause(1200);
    const state = await inspect();
    assert.equal(state.loaded, 9, 'surviving records must remain populated');
    assert.equal(state.placeholders, 0, 'late global summary created blank cards');
    assert.equal(state.images, 9, 'all surviving thumbnails must load');
    assert.equal(state.search, 'Filtered', 'returning must retain filters');
    checks.push({ scenario: 'late deletion summary after filtered page', ...state });
    for (const label of ['总览', 'mods']) {
      await click(label);
      await click('items');
      await until(async () => (await inspect()).loaded === 9, `return from ${label}`);
      assert.equal((await inspect()).placeholders, 0);
      checks.push({ scenario: `return from ${label}`, ...(await inspect()) });
    }
    assert.deepEqual(errors, []);
  } catch (error) { errors.push(error.stack); }
  if (heldSummary) heldSummary();
  fs.mkdirSync(path.join(root, 'artifacts'), { recursive: true });
  fs.writeFileSync(path.join(root, 'artifacts/item-deletion-smoke.json'), JSON.stringify({ checks, errors, requests }, null, 2));
  process.stdout.write(JSON.stringify({ checks, errors }, null, 2) + '\n');
  win.destroy();
  app.exit(errors.length ? 1 : 0);
}).catch(error => { process.stderr.write(error.stack); app.exit(1); });
