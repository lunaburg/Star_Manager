// Run with npm run test:mod-selection. Renders actual row/header templates and CSS.
const { app, BrowserWindow } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const tempRoot = path.join(root, '.test-tmp');
fs.mkdirSync(tempRoot, { recursive: true });
const profile = fs.mkdtempSync(path.join(tempRoot, 'mod-selection-scroll-'));
app.setPath('userData', profile);
app.disableHardwareAcceleration();
app.commandLine.appendSwitch('in-process-gpu');
app.commandLine.appendSwitch('no-sandbox');

app.whenReady().then(async () => {
  const win = new BrowserWindow({ show: false, width: 1100, height: 500,
    webPreferences: { sandbox: false, backgroundThrottling: false } });
  const checks = [];
  try {
    const html = path.join(profile, 'index.html');
    fs.writeFileSync(html, '<!doctype html><meta charset="utf-8"><div id="app"></div>', 'utf8');
    await win.loadFile(html);
    const run = script => win.webContents.executeJavaScript(script);
    await win.webContents.insertCSS(fs.readFileSync(path.join(root, 'src/styles.css'), 'utf8'));
    await win.webContents.insertCSS('#app { background:linear-gradient(120deg,#d2e2ff,#666478 55%,#dfd4e6) !important; }');
    await run(fs.readFileSync(path.join(root, 'node_modules/vue/dist/vue.global.js'), 'utf8'));
    const source = fs.readFileSync(path.join(root, 'src/components/views/ModsView.vue'), 'utf8');
    const rowStart = source.lastIndexOf('<tr', source.indexOf('v-for="row in ctx.modRows"'));
    const row = source.slice(rowStart, source.indexOf('</tr>', rowStart) + 5);
    const appSource = fs.readFileSync(path.join(root, 'src/App.vue'), 'utf8');
    const selectionStart = appSource.indexOf('function enterModBulkMode(');
    const selectionEnd = appSource.indexOf('async function openModItemInItemBrowser(', selectionStart);
    assert.ok(selectionStart > 0 && selectionEnd > selectionStart);
    const selectionFunctions = appSource.slice(selectionStart, selectionEnd);
    const headStart = source.indexOf('<table', source.indexOf('<div class="mod-table-header">'));
    const header = source.slice(headStart, source.indexOf('</table>', headStart) + 8);
    const template = `<div class="mod-management-layout" style="display:block;padding:20px">
      <section class="mod-page" style="display:block;width:744px;height:360px">
        <div class="mod-table-shell"><div class="mod-table-header">${header}</div>
          <div class="mod-table-body"><table :class="{'bulk-mode-table':ctx.modBulkMode}"><tbody>${row}</tbody></table></div>
        </div>
      </section></div>`;
    await run(`
      window.state = Vue.reactive({ modRows:Array.from({length:30},(_,id)=>({
        id:id+1,name:'Cyberware Cheeks '+id,author:'K1T0-K1TN',version:'1.0',itemCount:9,status:'正常',
        coverUrl:[
          'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jOCsAAAAASUVORK5CYII=',
          'data:image/png;base64,invalid',
        ][id],
        guid:'com.k1t0k1tn.2.cyberware1.cheeks.'+'long-guid.'.repeat(100+id)
      })),selectedMod:null,selectedModIds:new Set(),modBulkMode:false,
        badgeClass:()=> 'ok',handleModRowClick:row=>{state.selectedMod=row;},
        openModContextMenu:()=>{},toggleModSelection:()=>{},toggleAllVisibleMods:()=>{}
      });
      const {modRows,selectedModIds,modBulkMode}=Vue.toRefs(state);
      const modSelectionAnchorId=Vue.ref(null);
      const visibleModIds=Vue.computed(()=>state.modRows.map(row=>Number(row.id)));
      const allVisibleModsSelected=Vue.computed(()=>visibleModIds.value.every(id=>state.selectedModIds.has(id)));
      function selectMod(row) {state.selectedMod=row;}
      ${selectionFunctions}
      Object.assign(state,{handleModRowClick,toggleModSelection,toggleAllVisibleMods});
      Vue.createApp({template:${JSON.stringify(template)},setup:()=>({ctx:state})}).mount('#app');void 0;
    `);
    const covers = await run(`(async () => {
      const slots = [...document.querySelectorAll('.mod-list-cover')].slice(0, 3);
      const [loaded, failed] = slots.map(slot => slot.querySelector('img'));
      await loaded.decode();
      await failed.decode().catch(() => {});
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      return {
        loaded: loaded.naturalWidth > 0 && !loaded.hidden,
        lazy: loaded.loading === 'lazy',
        failedHidden: failed.hidden && getComputedStyle(failed).display === 'none',
        empty: !slots[2].querySelector('img'),
        dimensions: slots.map(slot => [slot.offsetWidth, slot.offsetHeight]),
      };
    })()`);
    assert.deepEqual(covers, {
      loaded: true, lazy: true, failedHidden: true, empty: true, dimensions: [[28, 28], [28, 28], [28, 28]],
    });
    await run("document.querySelectorAll('tbody tr')[1].click();Vue.nextTick()");
    for (const width of [480, 744, 980]) {
      for (const bulk of [false, true]) {
        await run(`document.querySelector('.mod-page').style.width='${width}px';state.modBulkMode=${bulk};state.selectedModIds=new Set(${bulk ? '[1,2]' : '[]'});Vue.nextTick()`);
        for (const fraction of [0, 0.5, 1]) {
          const result = await run(`(() => {
            const body=document.querySelector('.mod-table-body');
            body.scrollLeft=(body.scrollWidth-body.clientWidth)*${fraction};
            const table=body.querySelector('table'), row=body.querySelector('tr.selected-row');
            const b=body.getBoundingClientRect(),r=row.getBoundingClientRect();
            const cover=row.querySelector('.mod-cover-column');
            const status=row.querySelector('.mod-status-column');
            const coverHeader=document.querySelector('.mod-table-header .mod-cover-column');
            return {width:${width},bulk:${bulk},fraction:${fraction},scrollLeft:body.scrollLeft,
              scrollWidth:body.scrollWidth,clientWidth:body.clientWidth,tableWidth:table.getBoundingClientRect().width,
              left:r.left,right:r.right,viewportLeft:b.left,viewportRight:b.left+body.clientWidth,height:r.height,
              selected:body.querySelectorAll('tr.selected-row').length,
              bulkRows:body.querySelectorAll('tr.bulk-selected-row').length,
              coverBeforeStatus:cover.nextElementSibling===status && coverHeader.nextElementSibling.classList.contains('mod-status-column'),
              coverColumnAligned:cover.cellIndex===coverHeader.cellIndex && cover.offsetWidth===coverHeader.offsetWidth,
              titles:[...body.querySelectorAll('.mod-guid-column > span')].every(n=>n.title===n.textContent),
              painted:getComputedStyle(row).backgroundColor!=='rgba(0, 0, 0, 0)'};
          })()`);
          assert.ok(result.scrollWidth <= Math.max(result.tableWidth, result.clientWidth) + 1,
            'GUID content extends beyond painted table: ' + JSON.stringify(result));
          assert.ok(result.left <= result.viewportLeft + 1 && result.right >= result.viewportRight - 1,
            'selected background does not cover visible row: ' + JSON.stringify(result));
          assert.equal(result.selected, 1);
          assert.equal(result.bulkRows, bulk ? 2 : 0);
          assert.equal(result.height, 42);
          assert.ok(result.coverBeforeStatus && result.coverColumnAligned);
          assert.ok(result.titles && result.painted);
          checks.push(result);
        }
      }
    }
    const clickRow = (index, shiftKey = false) => run(`document.querySelectorAll('tbody tr')[${index}].dispatchEvent(new MouseEvent('click',{bubbles:true,shiftKey:${shiftKey}}));Vue.nextTick()`);
    const clickCheckbox = (index, shiftKey = false) => run(`document.querySelectorAll('tbody tr')[${index}].querySelector('input').dispatchEvent(new MouseEvent('click',{bubbles:true,shiftKey:${shiftKey}}));Vue.nextTick()`);
    const selectedIds = () => run('[...state.selectedModIds].sort((a,b)=>a-b)');
    await run('exitModBulkMode();Vue.nextTick()');
    await clickRow(0);
    await clickRow(4, true);
    assert.deepEqual(await selectedIds(), [1,2,3,4,5]);
    assert.equal(await run('state.modBulkMode'), true);
    await clickRow(8);
    await clickRow(6, true);
    assert.deepEqual(await selectedIds(), [1,2,3,4,5,7,8,9]);
    await run('exitModBulkMode();enterModBulkMode();Vue.nextTick()');
    await clickCheckbox(5);
    await clickCheckbox(1, true);
    assert.deepEqual(await selectedIds(), [2,3,4,5,6]);
    await clickCheckbox(1);
    assert.deepEqual(await selectedIds(), [3,4,5,6]);
    await clickCheckbox(5, true);
    assert.deepEqual(await selectedIds(), [2,3,4,5,6]);
    assert.equal(await run("[...document.querySelectorAll('tbody tr input')].every((node,index)=>node.checked===state.selectedModIds.has(index+1))"),true);
    assert.equal(await run("document.querySelector('tbody tr').dispatchEvent(new MouseEvent('mousedown',{bubbles:true,cancelable:true,shiftKey:true}))"),false);
    await run("state.modBulkMode=false;state.selectedModIds=new Set();document.querySelector('.mod-page').style.width='744px';Vue.nextTick()");
    await run('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
    const artifacts = path.join(root, 'artifacts');
    fs.mkdirSync(artifacts, { recursive: true });
    fs.writeFileSync(path.join(artifacts, 'mod-selection-scroll.png'), (await win.capturePage()).toPNG());
    console.log(JSON.stringify({ passed:true, checks:checks.length, rangeChecks:7, narrowMaxScroll:checks.filter(n=>n.width===480&&n.fraction===1) },null,2));
    app.exit(0);
  } catch (error) { console.error(error); app.exit(1); }
});
