// Run after npm run build: electron scripts/smoke_navigation.cjs
// Optional --dev covers the running Vite app as well.
// Optional --detail-tabs-only runs only the mod tabs and item detail scenarios.
const { app, BrowserWindow } = require("electron");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const root = path.resolve(__dirname, "..");
fs.mkdirSync(path.join(root, ".test-tmp"), { recursive: true });
const profile = fs.mkdtempSync(path.join(root, ".test-tmp/navigation-"));
app.setPath("userData", profile);
app.disableHardwareAcceleration();
app.commandLine.appendSwitch("in-process-gpu");
const errors = [];
const checks = [];
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, width: 1440, height: 1000, webPreferences: {
    preload: path.join(__dirname, "fixtures/navigation-preload.cjs"),
    sandbox: false, contextIsolation: true, backgroundThrottling: false
  } });
  win.webContents.on("console-message", (event) => { if (event.level === "error") errors.push(event.message); });
  win.webContents.on("render-process-gone", (_event, details) => errors.push(JSON.stringify(details)));
  const run = source => win.webContents.executeJavaScript(source);
  const waitFor = async (source, label) => {
    for (let i = 0; i < 100; i++) { if (await run(source)) return; await pause(50); }
    throw new Error(`Timed out: ${label}`);
  };
  const click = async label => {
    await run(`(() => { const button=[...document.querySelectorAll('button')].find(node => (node.getAttribute('aria-label') || node.textContent.trim()) === ${JSON.stringify(label)}); if (!button) throw new Error('Missing button: ' + ${JSON.stringify(label)}); button.click(); })()`);
    await pause(100);
  };
  const inspect = async (id, mode) => {
    await waitFor(`document.querySelector('.workspace-page[data-page="${id}"] > .view') !== null`, id);
    const state = await run(`(() => {
      const workspace=document.querySelector('.workspace');
      const page=workspace.querySelector('.workspace-page');
      const view=page.querySelector('.view');
      const rect=node => ({height:node.getBoundingClientRect().height, width:node.getBoundingClientRect().width});
      return { pages:workspace.children.length, page:page.dataset.page, workspace:rect(workspace), view:rect(view),
        mods:workspace.querySelectorAll('.mod-management-layout').length,
        rows:workspace.querySelectorAll('[data-item-key]').length, text:view.textContent.slice(0,80) };
    })()`);
    assert.equal(state.pages, 1, `${id}: stale page remains in workspace`);
    assert.equal(state.page, id);
    assert.ok(state.view.height > state.workspace.height * .85, `${id}: collapsed height ${state.view.height}`);
    assert.equal(state.mods, id === "mods" ? 1 : 0, `${id}: mod page leaked`);
    if (id === "mods") {
      assert.ok(state.rows >= 30, `${mode}: viewport did not recover (${state.rows})`);
      assert.equal(await run("document.querySelectorAll('.mod-head .mod-summary .badge').length"), 0, "item browser must hide the shared mod summary badges");
    }
    checks.push({ id, mode, ...state });
  };
  try {
    if (process.argv.includes("--dev")) await win.loadURL("http://127.0.0.1:5173");
    else await win.loadFile(path.join(root, "dist/index.html"));
    await waitFor("document.querySelector('.start-view') !== null", "startup");
    await run("localStorage.setItem('star-manager:item-view-mode', 'table')");
    await win.reload();
    await waitFor("document.querySelector('.start-view') !== null", "startup with legacy table preference");
    await pause(300);
    await win.webContents.insertCSS("*,*::before,*::after { animation:none !important; transition:none !important; }");
    const pages = [["overview", "总览"], ["plugins", "插件"], ["workbench", "工作台"], ["trash", "回收站"], ["start", "开始游戏"], ["characters", "卡片"], ["settings", "设置"]];
    const assertDetailTab = async (label, scenario) => {
      const active = await run("document.querySelector('.mod-detail-tabs button.active')?.textContent.trim()");
      assert.equal(active, label, `${scenario}: detail tab was reset`);
      checks.push({ scenario, detailTab: active });
    };
    const assertItemDetail = async (scenario, { pose = false } = {}) => {
      await waitFor(`(() => {
        const panel = document.querySelector('.mod-detail-panel');
        if (!panel?.querySelector('.item-danger-zone') || !panel.querySelector('.source-mod-link')) return false;
        return ${pose} ? Boolean(panel.querySelector('.model-preview-card')) : Boolean(panel.querySelector('.item-tools-list'));
      })()`, scenario);
      assert.equal(await run("document.querySelector('.item-detail-tabs') === null"), true);
      checks.push({ scenario, mergedItemDetail: true });
    };
    await click('mods');
    await waitFor("document.querySelector('.mod-table-body tbody tr') !== null", 'mod row for detail tabs');
    await run("document.querySelector('.mod-table-body tbody tr').click()");
    assert.deepEqual(await run("Array.from(document.querySelectorAll('.mod-detail-tabs button'), button => button.textContent.trim())"), ['关联', '详情', '诊断']);
    await assertDetailTab('关联', 'first mod selection opens associations by default');
    await waitFor("document.querySelector('.related-item') !== null", 'associated items');
    await click('items');
    await waitFor("document.querySelector('[data-item-key]') !== null", 'item for merged details');
    await run("document.querySelector('[data-item-key]').click()");
    await assertItemDetail('opening an item shows details and tools together');
    await click('mods');
    await assertDetailTab('关联', 'return from item details to mod associations');
    assert.ok(await run("document.querySelector('.related-item') !== null"), 'association content must remain visible');
    await click('mods');
    await assertDetailTab('关联', 'click current browser mode again');
    await click('items');
    await assertItemDetail('return from mod associations to combined item details');
    await click('mods');
    await click('诊断');
    await click('items');
    await click('mods');
    await assertDetailTab('诊断', 'return from items to mod diagnostics');
    await click('总览');
    await click('mods');
    await assertDetailTab('诊断', 'return from another page using mod mode button');
    await click('详情');
    await click('items');
    await assertItemDetail('mod tab changes do not affect the item panel');
    await run("document.querySelector('[data-item-key=\"mod:2\"]').click()");
    await assertItemDetail('combined pose details', { pose: true });
    await run("document.querySelector('[data-item-key=\"mod:1\"]').click()");
    await assertItemDetail('leaving a pose shows the next item and its tools');
    if (process.argv.includes('--detail-tabs-only')) {
      assert.deepEqual(errors, []);
      process.stdout.write(JSON.stringify({ checks: checks.length, errors }, null, 2) + '\n');
      win.destroy();
      app.quit();
      return;
    }
    // Start the existing navigation/scroll scenarios with their original clean state.
    await win.reload();
    await waitFor("document.querySelector('.start-view') !== null", 'startup after detail tab checks');
    await pause(300);
    await win.webContents.insertCSS("*,*::before,*::after { animation:none !important; transition:none !important; }");
    for (const mode of ["compact"]) {
      await click("模组"); await click("items");
      await waitFor("document.querySelectorAll('[data-item-key]').length > 10", "item rows");
      assert.equal(await run("document.querySelectorAll('.item-view-switch, .item-table-virtual-viewport').length"), 0, "item browser must only expose compact mode");
      assert.ok(await run("document.querySelector('.compact-item-grid') !== null"), "legacy table preference must still open compact mode");
      assert.equal(await run("document.querySelectorAll('.mod-page .mod-head').length"), 0, "item browser must not retain an empty workspace header");
      assert.equal(await run("document.querySelectorAll('.mod-head .mod-summary .badge').length"), 0, "item browser must hide all summary badges");
      assert.ok(await run("(() => { const topbar = document.querySelector('.topbar').getBoundingClientRect(); const toolbar = document.querySelector('.library-toolbar').getBoundingClientRect(); return toolbar.top - topbar.bottom <= 20; })()"), "item filters must sit directly below the category topbar");
      await click("mods");
      await waitFor("document.querySelectorAll('.mod-head .mod-summary .badge').length === 5", "mod summary badges");
      await click("items");
      const assemblyButton = await run(`(() => {
        const heading = document.querySelector('.mod-detail-head');
        const button = heading?.querySelector('.detail-assembly-toggle');
        if (!button) return null;
        const buttonRect = button.getBoundingClientRect();
        const titleRect = heading.querySelector('h2').getBoundingClientRect();
        const headingRect = heading.getBoundingClientRect();
        return { label:button.textContent.trim(), ariaPressed:button.getAttribute('aria-pressed'),
          button:{x:buttonRect.x,y:buttonRect.y,right:buttonRect.right,bottom:buttonRect.bottom},
          title:{right:titleRect.right,y:titleRect.y,bottom:titleRect.bottom},
          heading:{right:headingRect.right,y:headingRect.y,bottom:headingRect.bottom},
          topbarButtons:document.querySelectorAll('.topbar .assembly-mode-toggle').length };
      })()`);
      assert.ok(assemblyButton, 'assembly toggle must sit in the detail header');
      assert.ok(assemblyButton.button.x >= assemblyButton.title.right, 'assembly toggle must sit to the right of the detail title');
      assert.ok(assemblyButton.heading.right - assemblyButton.button.right <= 16, 'assembly toggle must align to the right edge');
      assert.ok(assemblyButton.button.y >= assemblyButton.heading.y && assemblyButton.button.bottom <= assemblyButton.heading.bottom, 'assembly toggle must remain inside the header');
      assert.equal(assemblyButton.topbarButtons, 0, 'assembly toggle must not remain in the topbar');
      assert.equal(assemblyButton.ariaPressed, 'false');
      const readBrowserPanels = () => run(`(() => {
        const rect = selector => {
          const node = document.querySelector(selector);
          const { top, bottom, height } = node.getBoundingClientRect();
          return { top, bottom, height };
        };
        return { list: rect('.mod-management-layout > .mod-page'), detail: rect('.mod-management-layout > .mod-detail-panel') };
      })()`);
      const browserPanelSizes = new Map();
      const resizeBrowser = async size => {
        win.setSize(...size);
        const [width, height] = win.getContentSize();
        await waitFor(`innerWidth === ${width} && innerHeight === ${height}`, `renderer resize to ${width}x${height}`);
        await run("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
      };
      for (const size of [[1440, 1000], [1280, 820]]) {
        await resizeBrowser(size);
        const categoryMargins = await run(`(() => {
          const header = document.querySelector('.topbar-item-library').getBoundingClientRect();
          const first = document.querySelector('.topbar-kind-clear').getBoundingClientRect();
          const last = document.querySelector('.topbar-kind-group-studio .topbar-kind-category').getBoundingClientRect();
          return { left: first.left - header.left, right: header.right - last.right, firstWidth: first.width, lastWidth: last.width };
        })()`);
        assert.ok(Math.abs(categoryMargins.left - categoryMargins.right) < 1, `category toolbar side margins must match at ${size[0]}px: ${JSON.stringify(categoryMargins)}`);
        assert.ok(Math.abs(categoryMargins.firstWidth - categoryMargins.lastWidth) < 1, 'All and outer category tracks must have equal widths');
        browserPanelSizes.set(size[0], await readBrowserPanels());
      }
      const assertBrowserPanelsUnchanged = async (width, label) => {
        const before = browserPanelSizes.get(width);
        const after = await readBrowserPanels();
        for (const panel of ['list', 'detail']) {
          for (const metric of ['top', 'bottom', 'height']) {
            assert.ok(Math.abs(after[panel][metric] - before[panel][metric]) < 1, `${label}: ${panel} ${metric} changed at ${width}px: ${JSON.stringify({ before, after })}`);
          }
        }
      };
      await resizeBrowser([1440, 1000]);
      await run("document.querySelector('.detail-assembly-toggle').click()");
      await waitFor("document.querySelector('.assembly-topbar') !== null && document.querySelector('.detail-assembly-toggle[aria-pressed=\"true\"]') !== null", "assembly mode");
      assert.equal(await run("document.querySelectorAll('.detail-assembly-toggle').length"), 1);
      assert.equal(await run("document.querySelector('.detail-assembly-toggle').textContent.trim()"), '装配');
      await waitFor("document.querySelector('.assembly-topbar-state, .assembly-topbar-notice') !== null", "assembly status panel");
      for (const size of [[1440, 1000], [1280, 820]]) {
        await resizeBrowser(size);
        await assertBrowserPanelsUnchanged(size[0], 'enter assembly mode');
        const panels = await run(`(() => {
          const left = document.querySelector('.assembly-topbar .assembly-hero').getBoundingClientRect();
          const right = document.querySelector('.assembly-topbar-state, .assembly-topbar-notice').getBoundingClientRect();
          return { left: { top: left.top, height: left.height }, right: { top: right.top, height: right.height } };
        })()`);
        assert.ok(Math.abs(panels.left.height - panels.right.height) < 1, `assembly panels must have equal heights at ${size[0]}px: ${JSON.stringify(panels)}`);
        assert.ok(Math.abs(panels.left.top - panels.right.top) < 1, 'assembly panels must align at the top');
      }
      await resizeBrowser([1440, 1000]);
      fs.writeFileSync(path.join(root, "artifacts/assembly-header-smoke.png"), (await win.capturePage()).toPNG());
      await run("document.querySelector('.detail-assembly-toggle').click()");
      await waitFor("document.querySelector('.topbar-item-kind-filter') !== null && document.querySelector('.detail-assembly-toggle[aria-pressed=\"false\"]') !== null", "exit assembly mode");
      for (const size of [[1440, 1000], [1280, 820]]) {
        await resizeBrowser(size);
        await assertBrowserPanelsUnchanged(size[0], 'exit assembly mode');
      }
      await resizeBrowser([1440, 1000]);
      assert.equal(await run("document.querySelectorAll('.mod-head .assembly-mode-toggle').length"), 0);
      await run("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
      await pause(250);
      fs.mkdirSync(path.join(root, "artifacts"), { recursive: true });
      fs.writeFileSync(path.join(root, "artifacts/item-compact-smoke.png"), (await win.capturePage()).toPNG());
      for (const size of [[1440, 1000], [1280, 820]]) {
        win.setSize(...size); await pause(100);
        for (const [id, label] of pages) {
          await click(label); await inspect(id, mode);
          await click("模组"); await inspect("mods", mode);
        }
        await pause(1100);
        await run(`(() => { const node=document.querySelector('.mod-page .table-wrap'); node.scrollTop=180000; node.dispatchEvent(new Event('scroll')); })()`);
        await pause(400);
        const before = await run("document.querySelector('.mod-page .table-wrap').scrollTop");
        assert.ok(before > 100000, "deep scroll failed");
        await click("总览"); await inspect("overview", mode);
        await click("模组"); await pause(400); await inspect("mods", mode);
        const after = await run("document.querySelector('.mod-page .table-wrap').scrollTop");
        assert.ok(Math.abs(after - before) < 2, `${mode}: lost scroll (${before} -> ${after})`);
      }
    }
    await run(`(() => { const buttons=[...document.querySelectorAll('.nav-main-button')]; for (let i=0;i<48;i++) setTimeout(() => buttons[i % buttons.length].click(), i*8); })()`);
    await pause(700);
    await click("总览"); await inspect("overview", "rapid");
    await click("模组"); await inspect("mods", "compact");
    if (process.argv.includes("--dev")) {
      await run(`(async () => { const m=await import('/src/components/views/ModsView.vue'); __VUE_HMR_RUNTIME__.reload(m.default.__hmrId, m.default); })()`);
      await pause(200);
      await click("总览"); await inspect("overview", "hmr");
      await click("模组"); await inspect("mods", "compact");
    }
    await click("总览"); await inspect("overview", "final");
    await run("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
    await pause(250);
    fs.mkdirSync(path.join(root, "artifacts"), { recursive: true });
    fs.writeFileSync(path.join(root, "artifacts/navigation-smoke.png"), (await win.capturePage()).toPNG());
    assert.deepEqual(errors, []);
  } catch (error) { errors.push(error.stack); }
  fs.mkdirSync(path.join(root, "artifacts"), { recursive: true });
  fs.writeFileSync(path.join(root, "artifacts/navigation-smoke.json"), JSON.stringify({ errors, checks }, null, 2));
  process.stdout.write(JSON.stringify({ checks: checks.length, errors }, null, 2) + "\n");
  app.exit(errors.length ? 1 : 0);
}).catch(error => { process.stderr.write(error.stack); app.exit(1); });
