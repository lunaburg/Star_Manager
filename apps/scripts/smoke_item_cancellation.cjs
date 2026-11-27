// Production renderer + cancellable HTTP reads in an isolated Electron window.
const { app, BrowserWindow, ipcMain } = require("electron");
const assert = require("node:assert/strict");
const http = require("node:http");
const path = require("node:path");
const fs = require("node:fs");
const { createItemRequestRegistry, fetchBackendRequest } = require("../electron/backend-request.cjs");
const root = path.resolve(__dirname, "..");
fs.mkdirSync(path.join(root, ".test-tmp"), { recursive: true });
app.setPath("userData", fs.mkdtempSync(path.join(root, ".test-tmp/item-cancellation-")));
app.disableHardwareAcceleration();
// This Windows test environment cannot launch the separate GPU executable.
app.commandLine.appendSwitch("in-process-gpu");
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const requests = [], disconnects = [], errors = [], checks = [];
let delay = 20;
const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://mock");
  const offset = Number(url.searchParams.get("offset") || 0);
  const limit = Number(url.searchParams.get("limit") || 240);
  const timer = setTimeout(() => {
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify({ok:true, data:{exists:true, total:url.searchParams.get("include_total") === "0" ? null : 42292,
      rows:Array.from({length:Math.min(limit, 42292-offset)}, (_, i) => ({id:offset+i+1,name:`Item ${offset+i+1}`,kind:"205",status:"ok",source_type:"mod"}))
    }}));
  }, delay);
  res.on("close", () => { clearTimeout(timer); if (!res.writableEnded) disconnects.push(offset); });
});
app.whenReady().then(async () => {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const registry = createItemRequestRegistry((route, options) => fetchBackendRequest(`http://127.0.0.1:${server.address().port}${route}`, options));
  ipcMain.handle("test:items:request", async (event, route, options) => {
    const record = {id:options.requestId, offset:Number(new URL(route, "http://mock").searchParams.get("offset") || 0), cancelled:false, done:false, startedAt:Date.now()};
    requests.push(record);
    const result = await registry.run(event.sender.id, route, options);
    record.done = true; record.cancelled = Boolean(result.cancelled); record.elapsedMs = Date.now() - record.startedAt;
    return result;
  });
  ipcMain.on("test:items:cancel", (event, id) => {
    const record = requests.find(r => r.id === id);
    if (record) record.cancelRequestedMs = Date.now() - record.startedAt;
    registry.cancel(event.sender.id, id);
  });
  const win = new BrowserWindow({show:false,width:1440,height:1000,webPreferences:{
    preload:path.join(__dirname, "fixtures/navigation-preload.cjs"), additionalArguments:["--item-cancellation-test"],
    sandbox:false,contextIsolation:true,backgroundThrottling:false
  }});
  win.webContents.on("console-message", event => { if (event.level === "error") errors.push(event.message); });
  const run = source => win.webContents.executeJavaScript(source);
  const until = async (condition, label) => {
    for (let i=0;i<300;i++) { if (await condition()) return; await pause(20); }
    throw new Error(`Timed out: ${label}`);
  };
  const click = async label => {
    await until(() => run(`[...document.querySelectorAll('button')].some(n => (n.getAttribute('aria-label') || n.textContent.trim()) === ${JSON.stringify(label)})`), `button ${label}`);
    await run(`(() => { const button=[...document.querySelectorAll('button')].find(n => (n.getAttribute('aria-label') || n.textContent.trim()) === ${JSON.stringify(label)}); button.click(); })()`);
    await pause(50);
  };
  const jump = async position => {
    await run(`(() => {const n=document.querySelector('.mod-page .table-wrap'); n.scrollTop=${position}; n.dispatchEvent(new Event('scroll'));})()`);
  };
  const filled = () => run("document.querySelectorAll('[data-item-key]').length > 10 && !document.querySelector('.item-row-loading,.compact-item-card--loading')");
  try {
    await win.loadFile(path.join(root, "dist/index.html"));
    await until(() => run("!!document.querySelector('.start-view')"), "startup");
    await win.webContents.insertCSS("*,*::before,*::after {animation:none !important;transition:none !important;}");
    await click("模组"); await click("items");
    await until(filled, "first page");
    for (const mode of ["紧凑"]) {
      await pause(1100);
      delay = 2000;
      const index = requests.length;
      await jump(200000);
      await until(() => requests.slice(index).some(r => !r.done && r.offset > 5000), "first distant request");
      const old = requests.slice(index).find(r => !r.done && r.offset > 5000);
      await pause(60);
      await jump(500000);
      await until(() => old.cancelled, "obsolete request cancelled");
      await until(filled, "current viewport filled");
      assert.ok(disconnects.includes(old.offset), "HTTP connection did not close");
      checks.push(`${mode}: distant read aborted, current viewport populated`);
      const leaveIndex = requests.length;
      await jump(800000);
      await until(() => requests.slice(leaveIndex).some(r => !r.done), "request before leaving");
      const leaving = requests.slice(leaveIndex).filter(r => !r.done);
      await click("总览");
      await until(() => leaving.every(r => r.cancelled), "leave cancels reads");
      await click("模组");
      await until(filled, "return repopulates cancelled page");
      checks.push(`${mode}: leave cancels, return retries the visible page`);
      delay = 20;
    }
    // Interrupt the very first count/page request, then return immediately.
    await click("总览"); delay = 2000;
    await win.reload();
    await until(() => run("!!document.querySelector('.start-view')"), "reload");
    await click("模组");
    const index = requests.length;
    await click("items");
    await until(() => requests.slice(index).some(r => !r.done), "initial request");
    const first = requests.slice(index).find(r => !r.done);
    await click("总览"); await click("模组");
    await until(() => first.cancelled, "initial request cancelled");
    await until(filled, "interrupted initial request restarted");
    checks.push("initial load: leaving and returning does not leave a loading lock");
    assert.deepEqual(errors, []);
  } catch (error) { errors.push(error.stack); }
  registry.clear(win.webContents.id);
  await until(() => requests.every(record => record.done), "shutdown requests settled");
  server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
  fs.mkdirSync(path.join(root, "artifacts"), {recursive:true});
  const result = {checks, errors, requests, disconnects};
  fs.writeFileSync(path.join(root, "artifacts/item-cancellation-smoke.json"), JSON.stringify(result, null, 2));
  process.stdout.write(JSON.stringify({checks, errors, cancelled:requests.filter(r => r.cancelled).length, disconnects:disconnects.length}, null, 2) + "\n");
  app.exit(errors.length ? 1 : 0);
}).catch(error => {process.stderr.write(error.stack);app.exit(1);});
