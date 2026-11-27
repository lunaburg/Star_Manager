// Mount the actual preview wrapper in an isolated Electron renderer and render with Unity.
const { app, BrowserWindow, ipcMain } = require("electron");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { createUnityPreview } = require("../electron/unity-preview.cjs");
const root = path.resolve(__dirname, "..");
const output = path.join(root, "artifacts", "unity-preview-ui-" + Date.now());
const runtime = path.join(output, "runtime");
const maps = process.argv.includes("--maps");
const expectBlueDenim = process.argv.includes("--expect-blue-denim");
const expectMannequin = process.argv.includes("--expect-mannequin");
const itemOption = process.argv.indexOf("--item");
const selectedItem = itemOption < 0 ? null : Number(process.argv[itemOption + 1]);
if (selectedItem !== null && (!Number.isSafeInteger(selectedItem) || selectedItem < 1 || maps)) throw new Error("--item requires a positive indexed item ID without --maps");
if (expectBlueDenim && selectedItem === null) throw new Error("--expect-blue-denim requires --item");
const playerDirectory = path.resolve(process.env.STAR_MANAGER_PREVIEW_PLAYER_DIR || path.join(root, "build/unity6-preview-builtin"));
const sessionRoot = path.join(runtime, "model_previews/unity");
const directories = () => fs.existsSync(sessionRoot) ? fs.readdirSync(sessionRoot) : [];
let canceledPreparation;
let delayedRequestDirectory;
fs.mkdirSync(output, { recursive: true });
app.setPath("userData", path.join(output, "electron-data"));
app.disableHardwareAcceleration();
app.on("window-all-closed", () => {});
const manager = createUnityPreview({
  getPlayer: () => path.join(playerDirectory, "StarManager.Unity6Preview.exe"),
  getRuntime: () => runtime,
  prepare: async (item) => {
    if (Number(item) === 44) await new Promise(resolve => { canceledPreparation = resolve; });
    if ((maps || Number(item) === selectedItem) && Number(item) !== 44 && Number(item) !== 9999) {
      const { stdout } = await promisify(execFile)(process.env.PYTHON_EXECUTABLE || "D:/desktop_app/anaconda/envs/mm_env/python.exe", ["-c", "import json,sys;from pathlib import Path;from star_manager.services.unity_preview import prepare_unity_item_preview;print(json.dumps(prepare_unity_item_preview(int(sys.argv[1]),Path('backend/runtime/star_manager.sqlite'))))", String(maps ? 2 : item)], {
        cwd: root, env: { ...process.env, PYTHONPATH: path.join(root, "backend/.vendor") + path.delimiter + path.join(root, "backend"), STAR_MANAGER_RUNTIME_DIR: runtime }, maxBuffer: 1024 * 1024
      });
      return JSON.parse(stdout);
    }
    const dir = path.join(runtime, "model_previews/unity", crypto.randomBytes(16).toString("hex"));
    fs.mkdirSync(dir, { recursive: true });
    const request = path.join(dir, "request.json");
    const build = JSON.parse(fs.readFileSync(path.join(playerDirectory, "build-info.json"), "utf8"));
    fs.writeFileSync(request, JSON.stringify({ schemaVersion: 1, bundlePath: Number(item) === 9999 ? path.join(dir, "missing.unity3d") : build.smokeBundle, assetName: "PreviewSmoke", reportPath: path.join(dir, "report.json") }));
    if (Number(item) === 44) delayedRequestDirectory = dir;
    return { ok: true, requestPath: request };
  }
});
ipcMain.on("settings:getStartupWallpaper", event => { event.returnValue = {}; });
const renderedActions = [];
let prewarm;
let viewCleanup;
ipcMain.handle("unity-preview:prewarm", (event) => prewarm = manager.prewarm(event.sender.id));
ipcMain.handle("unity-preview:open", (event, client, item) => manager.open(event.sender.id, client, item));
ipcMain.handle("unity-preview:command", async (event, session, command) => {
  const result = await manager.command(event.sender.id, session, command);
  if (result.image) renderedActions.push(command.action);
  return result;
});
ipcMain.handle("unity-preview:close", (event, client) => viewCleanup = manager.close(event.sender.id, client));
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
app.whenReady().then(async () => {
  const { createServer } = await import("vite");
  const vue = (await import("@vitejs/plugin-vue")).default;
  const entry = `
      import { createApp, ref, defineComponent, h, KeepAlive } from 'vue';
      import ModelPreview from '/src/components/ModelPreview.vue';
      import '/src/styles.css';
      const shown=ref(true), item=ref(${maps ? 2 : selectedItem ?? 42}), viewer=ref(null), ready=ref(false), automatic=ref(false);
      const Page=defineComponent({ setup:()=>()=>h(ModelPreview,{ref:viewer,itemId:item.value,autoLoad:automatic.value,'onReady-change':v=>ready.value=v}) });
      const Other=defineComponent({render:()=>h('p','Other page')});
      createApp({setup:()=>()=>h('main',{style:'width:${selectedItem === null ? 460 : 332}px;padding:16px;margin:auto'},[
        h(KeepAlive,null,{default:()=>shown.value?h(Page):h(Other)})
      ])}).mount('#app');
      window.previewSmoke={ready:()=>ready.value, show:v=>shown.value=v, item:v=>item.value=v, automatic:()=>automatic.value=true, capture:()=>viewer.value.captureScreenshot()};
  `;
  const smokePlugin = { name: "unity-preview-smoke", resolveId(id) { if (id === "/__unity-smoke-entry.js") return id; }, load(id) { if (id === "/__unity-smoke-entry.js") return entry; }, configureServer(server) { server.middlewares.use((req, res, next) => {
    if (req.url !== "/__unity-smoke") return next();
    res.setHeader("Content-Type", "text/html; charset=utf-8");
    res.end('<!doctype html><html><body><div id="app"></div><script type="module" src="/__unity-smoke-entry.js"></script></body></html>');
  }); } };
  const server = await createServer({ configFile: false, root, plugins: [smokePlugin, vue()], optimizeDeps: { include: ["vue"] }, server: { host: "127.0.0.1", port: 0 } });
  await server.listen();
  const port = server.httpServer.address().port;
  const win = new BrowserWindow({ show: false, width: 900, height: 850, webPreferences: { preload: path.join(root, "electron/preload.cjs"), contextIsolation: true, sandbox: false, backgroundThrottling: false } });
  const owner = win.webContents.id;
  const ownerCleanup = new Promise(resolve => {
    win.webContents.once("destroyed", () => resolve(manager.closeOwner(owner)));
  });
  const errors = [];
  win.webContents.on("console-message", event => { if (event.level === "error") { errors.push(event.message); process.stderr.write(event.message + "\n"); } });
  const run = code => win.webContents.executeJavaScript(code);
  async function until(check, label) {
    const deadline = Date.now() + 45000;
    while (Date.now() < deadline) { if (await check()) return; await pause(80); }
    throw new Error(label + ": " + await run("document.body.innerText"));
  }
  async function ready() { await until(() => run("Boolean(window.previewSmoke?.ready())"), "model ready"); }
  async function checkFirstFrame(filename, checkDenim = false) {
    const { foreground, blue, area, source, corner } = await run(`(async () => {
      const image = document.querySelector('.unity-viewport img');
      await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      const context = canvas.getContext('2d');
      context.drawImage(image, 0, 0);
      const { data } = context.getImageData(0, 0, canvas.width, canvas.height);
      let foreground = 0;
      let blue = 0;
      for (let offset = 0; offset < data.length; offset += 4) {
        if (Math.abs(data[offset] - data[0]) > 12 || Math.abs(data[offset + 1] - data[1]) > 12 ||
          Math.abs(data[offset + 2] - data[2]) > 12) {
          foreground++;
          if (data[offset + 2] - data[offset] > 6) blue++;
        }
      }
      return { foreground, blue, area: canvas.width * canvas.height, source: image.src, corner: Array.from(data.slice(0, 3)) };
    })()`);
    fs.writeFileSync(path.join(output, filename), Buffer.from(source.split(",")[1], "base64"));
    assert.ok(foreground >= area * 0.01, `first preview frame is blank or nearly blank (${foreground}/${area})`);
    if (checkDenim) assert.ok(blue >= foreground * 0.7, `denim must retain its blue-gray base color (${blue}/${foreground})`);
    return corner;
  }
  function checkLightBackground(rgb) {
    assert.ok(rgb.every((channel, index) => Math.abs(channel - [222, 223, 228][index]) <= 3),
      `light background must match the thumbnail color (actual RGB ${rgb})`);
  }
  async function click(label) {
    await run(`(()=>{const b=[...document.querySelectorAll('button')].find(b=>(b.getAttribute('aria-label')||b.textContent.trim())===${JSON.stringify(label)});if(!b)throw Error('Missing button');b.click()})()`);
  }
  let failed = false;
  try {
    await win.loadURL(`http://127.0.0.1:${port}/__unity-smoke`);
    await until(() => Boolean(prewarm), "manual preview prewarms on mount");
    await prewarm;
    const [warmDirectory] = directories();
    assert.ok(warmDirectory && directories().length === 1);
    assert.deepEqual(renderedActions, []);
    await click("加载模型");
    await ready();
    assert.deepEqual(renderedActions, ["background"], "the first displayed frame renders once");
    checkLightBackground(await checkFirstFrame("initial.jpg"));
    assert.equal(await run("document.querySelector('.unity-controls button') === null"), true);
    const mannequinButton = ".model-preview-mannequin-button";
    assert.equal(await run(`Boolean(document.querySelector('${mannequinButton}'))`), expectMannequin || expectBlueDenim);
    if (expectMannequin || expectBlueDenim) {
      const state = () => run(`document.querySelector('${mannequinButton}').getAttribute('aria-pressed')`);
      assert.equal(await run(`document.querySelector('${mannequinButton}').textContent.trim()`), "");
      assert.ok(await run(`(() => {
        const mannequin = document.querySelector('${mannequinButton}').getBoundingClientRect();
        const background = document.querySelector('.model-preview-background-button').getBoundingClientRect();
        return Math.abs(mannequin.right - background.right) < 0.1 &&
          Math.abs(mannequin.width - background.width) < 0.1 &&
          Math.abs(mannequin.top - background.bottom - 6) < 0.1;
      })()`), "the mannequin icon sits 6px below the background button");
      assert.equal(await state(), "true");
      await click("模特显示");
      await until(async () => await state() === "false", "mannequin hidden");
      assert.ok(await run(`Boolean(document.querySelector('${mannequinButton} .mannequin-off-slash'))`));
      if (expectBlueDenim) await checkFirstFrame("garment-only.jpg", true);
      await click("模特显示");
      await until(async () => await state() === "true", "mannequin shown again");
    }
    assert.doesNotMatch(await run("document.querySelector('.unity-controls')?.textContent ?? ''"), /拖动旋转|滚轮缩放|右键平移/);
    if (maps) {
      const footer = await run("document.querySelector('.unity-controls')?.textContent.trim() ?? null");
      assert.ok(footer === null || footer === "材质提示", "the map footer is shown only for material warnings");
    }
    if (!maps && selectedItem === null) {
      assert.equal(await run("Boolean(document.querySelector('.unity-controls'))"), false, "a preview without controls or warnings has no footer");
    }
    const backgroundButton = ".model-preview-background-button";
    const imageSource = "document.querySelector('.unity-viewport img').src";
    const lightFrame = await run(imageSource);
    const buttonLayout = await run(`(() => {
      const expand = document.querySelector('.model-preview-expand-button').getBoundingClientRect();
      const background = document.querySelector('${backgroundButton}').getBoundingClientRect();
      return {
        aligned: Math.abs(expand.left - background.left) < 0.1 && Math.abs(expand.width - background.width) < 0.1,
        gap: background.top - expand.bottom,
      };
    })()`);
    assert.ok(buttonLayout.aligned && Math.abs(buttonLayout.gap - 6) < 0.1, "the background button sits 6px below the expand button");
    const glassControls = await run(`[...document.querySelectorAll(
      '.model-preview-expand-button, .model-preview-background-button, .model-preview-mannequin-button'
    )].map(button => {
      const { width, height, backgroundColor, backdropFilter, color } = getComputedStyle(button);
      return { width, height, backgroundColor, backdropFilter, color, icon: getComputedStyle(button.querySelector('svg')).width };
    })`);
    for (const control of glassControls) {
      assert.equal(control.width, "30px");
      assert.equal(control.height, "30px");
      assert.equal(control.icon, "16px");
      assert.equal(control.backdropFilter, "blur(10px)");
      assert.match(control.backgroundColor, /^rgba\(/);
      assert.equal(control.color, "rgb(23, 47, 62)");
    }
    const saveControls = async name => {
      const rect = await run(`(() => {
        const viewport = document.querySelector('.unity-viewport').getBoundingClientRect();
        return { x: Math.floor(viewport.right - 138), y: Math.ceil(viewport.top), width: 137, height: 134 };
      })()`);
      await win.webContents.capturePage();
      await pause(300);
      fs.writeFileSync(path.join(output, name), (await win.webContents.capturePage(rect)).toPNG());
    };
    if (expectMannequin) await saveControls("controls-light.png");
    await click("切换为黑色背景");
    await until(async () => (await run(imageSource)) !== lightFrame, "dark background renders");
    assert.ok(await run(`Boolean(document.querySelector('${backgroundButton} svg circle'))`), "the dark preview shows the sun icon");
    const blackFrame = await run(imageSource);
    if (expectMannequin) await saveControls("controls-dark.png");
    await click("切换为浅灰背景");
    await until(async () => (await run(imageSource)) !== blackFrame, "light background renders again");
    checkLightBackground(await checkFirstFrame("light-restored.jpg"));
    // Pointer events travel through the actual component handlers.
    await run("(()=>{const v=document.querySelector('.unity-viewport');v.dispatchEvent(new WheelEvent('wheel',{deltaY:-120,bubbles:true}));})()");
    await click("放大 3D 预览");
    await until(() => run("document.body.classList.contains('model-preview-expanded')"), "expanded");
    await click("退出放大预览");
    const capture = await run("window.previewSmoke.capture()");
    assert.ok(capture.startsWith("data:image/png;base64,"));
    fs.writeFileSync(path.join(output, "capture.png"), Buffer.from(capture.split(",")[1], "base64"));
    await run("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))");
    await win.webContents.capturePage();
    await pause(300);
    fs.writeFileSync(path.join(output, "embedded.png"), (await win.webContents.capturePage()).toPNG());
    await run("window.previewSmoke.automatic(); window.previewSmoke.show(false)");
    await until(() => directories().length === 1, "deactivation releases model files");
    assert.deepEqual(directories(), [warmDirectory]);
    const beforeAutomatic = renderedActions.length;
    await run("window.previewSmoke.show(true)");
    await ready();
    assert.deepEqual(renderedActions.slice(beforeAutomatic), ["background"], "automatic preview renders without any input");
    checkLightBackground(await checkFirstFrame("automatic-initial.jpg"));
    assert.ok(directories().includes(warmDirectory), "reactivation reuses the prewarmed Player");
    await run("window.previewSmoke.item(43); setTimeout(() => window.previewSmoke.item(45), 0)");
    await ready();
    assert.equal(directories().length, 2, "rapid switching retains only the current model and one Player");
    await run("window.previewSmoke.item(9999)");
    await until(() => run("document.querySelector('.model-preview-placeholder')?.textContent.includes('暂时无法显示')"), "load error");
    const errorText = await run("document.querySelector('.model-preview-placeholder').textContent");
    assert.ok(!errorText.includes("at StarManager") && errorText.length < 700, "error must not expose a stack trace");
    await run("window.previewSmoke.item(43)");
    await ready();
    viewCleanup = null;
    await run("window.previewSmoke.item(44)");
    await until(() => Boolean(canceledPreparation && viewCleanup), "delayed preparation started");
    await viewCleanup;
    viewCleanup = null;
    await run("window.previewSmoke.show(false)");
    await until(() => Boolean(viewCleanup), "cancel reaches the main process");
    canceledPreparation();
    await viewCleanup;
    assert.ok(delayedRequestDirectory && !fs.existsSync(delayedRequestDirectory), "canceled extraction is deleted after it finishes");
    assert.equal(directories().length, 1, "cancellation preserves the unloaded Player");
    assert.deepEqual(errors, []);
    win.destroy();
    await ownerCleanup;
    assert.deepEqual(directories(), [], "renderer destruction stops the retained Player");
    console.log(JSON.stringify({ ok: true, output, checks: ["manual prewarm", "visible first frame", "visible automatic first frame without input", "preview controls", "background toggle", "wheel input", "expand", "512 PNG", "page deactivation", "reactivation reuse", "rapid item switching", "load error recovery", "delayed preparation cancellation", "renderer destruction"] }, null, 2));
  } catch (error) {
    failed = true;
    const details = { error: error.stack, errors, body: win.isDestroyed() ? "" : await run("document.body.innerText").catch(() => "") };
    fs.writeFileSync(path.join(output, "failure.json"), JSON.stringify(details, null, 2));
    if (!win.isDestroyed()) fs.writeFileSync(path.join(output, "failure.png"), (await win.webContents.capturePage()).toPNG());
    process.stderr.write(JSON.stringify(details, null, 2) + "\n");
  } finally {
    canceledPreparation?.();
    await manager.stopAll(true);
    if (!win.isDestroyed()) win.destroy();
    await server.close();
    app.exit(failed ? 1 : 0);
  }
}).catch(error => { console.error(error); process.exitCode = 1; app.exit(1); });
