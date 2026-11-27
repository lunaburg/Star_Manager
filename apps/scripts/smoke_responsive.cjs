// Built renderer with an isolated, read-only bridge; no game/backend access.
const { app, BrowserWindow } = require("electron");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const temp = path.join(root, ".test-tmp");
fs.mkdirSync(temp, { recursive: true });
app.setPath("userData", fs.mkdtempSync(path.join(temp, "responsive-")));
app.disableHardwareAcceleration();
app.commandLine.appendSwitch("in-process-gpu");
const scale = process.argv.includes("--scale3") ? 3 : 1;
app.commandLine.appendSwitch("force-device-scale-factor", String(scale));
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const checks = [];
const errors = [];
app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, frame: false, width: 1420, height: 900,
    webPreferences: { preload: path.join(__dirname, "fixtures/navigation-preload.cjs"),
      sandbox: false, contextIsolation: true, backgroundThrottling: false, offscreen: true } });
  win.webContents.on("console-message", event => { if (event.level === "error") errors.push(event.message); });
  win.webContents.on("render-process-gone", (_event, details) => errors.push(JSON.stringify(details)));
  const run = code => win.webContents.executeJavaScript(code);
  const waitFor = async (code, label) => {
    for (let i = 0; i < 100; i++) { if (await run(code)) return; await pause(50); }
    throw new Error(`Timed out: ${label}`);
  };
  const click = async label => {
    await run(`(() => {
      const button = [...document.querySelectorAll('.sidebar button')].find(node =>
        (node.getAttribute('aria-label') || node.textContent.trim()) === ${JSON.stringify(label)});
      if (!button) throw new Error('Missing navigation: ' + ${JSON.stringify(label)});
      button.scrollIntoView({ block: 'nearest' }); button.click();
    })()`);
    await pause(150);
  };
  const measure = () => run(`(() => {
    const box = node => { const r=node.getBoundingClientRect(); return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom}; };
    const selectors=['.app-shell','.sidebar','.main','.workspace','.nav-secondary','.top-actions','.path-box','.start-columns','.mod-management-layout','.character-layout','.settings-page-shell','.plugin-browser'];
    const boxes=Object.fromEntries(selectors.map(s => [s,document.querySelector(s) && box(document.querySelector(s))]));
    const page=document.querySelector('.workspace-page');
    return { width:innerWidth,height:innerHeight,dpr:devicePixelRatio,boxes,
      pageOverflow:page.scrollWidth-page.clientWidth,
      body:box(document.body),
      rebuild: [...document.querySelectorAll('.top-actions button')].map(node=>({ ...box(node),textWidth:node.scrollWidth,clientWidth:node.clientWidth })),
      primaryNav: (() => { const n=document.querySelector('.sidebar > .nav'); return {height:n.clientHeight,scrollHeight:n.scrollHeight}; })()
    };
  })()`);
  try {
    await win.loadFile(path.join(root, "dist/index.html"));
    await waitFor("document.querySelector('.start-view') !== null", "start");
    await win.webContents.insertCSS("*,*::before,*::after { animation:none !important; transition:none !important; scroll-behavior:auto !important; }");
    const sizes = [[1420,900],[1280,672],[1180,640],[960,540],[800,480],[720,420],[1280,672],[1420,900]];
    for (const [width,height] of sizes) {
      win.setContentSize(width,height);
      await waitFor(`innerWidth === ${width} && innerHeight === ${height}`, "resize");
      await pause(180);
      await click("开始游戏");
      await waitFor("document.querySelector('.start-view') !== null", "return to start");
      const state = await measure();
      assert.equal(state.dpr,scale);
      assert.ok(state.body.width <= width && state.body.height <= height, JSON.stringify(state));
      for (const key of ['.app-shell','.sidebar','.main','.workspace','.nav-secondary','.top-actions','.path-box']) {
        const b=state.boxes[key];
        assert.ok(b && b.x >= -1 && b.y >= -1 && b.right <= width+1 && b.bottom <= height+1, `${key} outside viewport: ${JSON.stringify(state)}`);
      }
      for (const b of state.rebuild) assert.ok(b.textWidth <= b.clientWidth, `clipped rebuild text: ${JSON.stringify(b)}`);
      assert.ok(await run("(() => { const r=document.querySelector('.system-status').getBoundingClientRect(); return [...document.querySelector('.system-status').children].every(n=>{const c=n.getBoundingClientRect(); return c.top>=r.top && c.bottom<=r.bottom;}); })()"), 'task status contents escaped their button');
      assert.ok(state.pageOverflow <= 1, `start horizontal overflow: ${JSON.stringify(state)}`);
      // Scroll the configuration and directory panels to their final actions.
      for (const selector of ['.start-config-section .wide-action','.quick-add-button']) {
        const visible=await run(`(() => { const n=document.querySelector(${JSON.stringify(selector)}); n.scrollIntoView({block:'nearest'}); const r=n.getBoundingClientRect(); const w=document.querySelector('.workspace').getBoundingClientRect(); return r.top>=w.top-1 && r.bottom<=w.bottom+1; })()`);
        assert.ok(visible, `unreachable ${selector} at ${width}x${height}`);
      }
      checks.push({page:'start',width,height,dpr:state.dpr,nav:state.primaryNav});
      if ((width===1280 && height===672) || width===800) {
        await run("document.querySelectorAll('.workspace-page,.start-config-section,.quick-list').forEach(n=>n.scrollTop=0)");
        win.webContents.invalidate();
        await pause(200);
        const artifacts=path.join(root,'artifacts'); fs.mkdirSync(artifacts,{recursive:true});
        const name=width===800 ? `responsive-narrow-${scale}x.png` : `responsive-${scale}x.png`;
        fs.writeFileSync(path.join(artifacts,name),(await win.capturePage()).toPNG());
      }
      for (const [label,selector] of [['总览','.overview-grid'],['mods','.mod-management-layout'],['items','.compact-item-grid'],['卡片','.character-layout'],['插件','.plugin-browser'],['工作台','.workbench-view'],['回收站','.trash-view'],['设置','.settings-page-shell']]) {
        await click(label);
        await waitFor(`document.querySelector(${JSON.stringify(selector)}) !== null`, label);
        const pageState=await measure();
        assert.ok(pageState.pageOverflow <= 1, `${label} horizontal overflow at ${width}x${height}: ${JSON.stringify(pageState)}`);
        const w=pageState.boxes['.workspace'];
        assert.ok(w.height>100 && w.bottom<=height+1, `${label} collapsed/offscreen workspace`);
        if (label==='items') {
          await waitFor("document.querySelectorAll('[data-item-key]').length > 0", 'virtual items after resize');
          const itemCount=await run("document.querySelectorAll('[data-item-key]').length");
          assert.ok(itemCount<250, 'resizing must retain virtualization');
          await run("document.querySelector('.detail-assembly-toggle').click()");
          await waitFor("document.querySelector('.assembly-topbar') !== null", 'assembly mode');
          const assembly=await run(`(() => {
            const r=document.querySelector('.assembly-topbar').getBoundingClientRect();
            return {right:r.right,scroll:document.querySelector('.assembly-topbar').scrollWidth,width:r.width};
          })()`);
          assert.ok(assembly.right<=width+1 && assembly.scroll<=assembly.width+1, `assembly overflow: ${JSON.stringify(assembly)}`);
          await run("document.querySelector('.detail-assembly-toggle').click()");
          await waitFor("document.querySelector('.topbar-item-library') !== null", 'exit assembly');
          checks.push({page:'assembly',width,height});
        }
        if (label==='插件') {
          const head=await run("(() => {const n=document.querySelector('.plugin-list-head');return {scroll:n.scrollWidth,width:n.clientWidth};})()");
          assert.ok(head.scroll<=head.width+1, `plugin heading clipped: ${JSON.stringify(head)}`);
        }
        checks.push({page:label,width,height});
      }
    }
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(root,'artifacts',`responsive-${scale}x.json`),JSON.stringify({checks,errors},null,2));
    console.log(JSON.stringify({checks:checks.length,scale,errors}));
    // Release video/Lottie and offscreen surfaces before Electron tears down GPU state.
    await win.loadURL('about:blank');
    win.destroy();
    app.quit();
  } catch(error) {
    console.error(error);
    fs.mkdirSync(path.join(root,'artifacts'),{recursive:true});
    fs.writeFileSync(path.join(root,'artifacts',`responsive-failure-${scale}x.png`),(await win.capturePage()).toPNG());
    app.exit(1);
  }
});
