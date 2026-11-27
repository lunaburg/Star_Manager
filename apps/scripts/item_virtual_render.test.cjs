const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const { parse, compileTemplate } = require("@vue/compiler-sfc");
const { transformSync } = require("esbuild");
const { createRenderer, reactive, nextTick } = require("vue");

// Execute the real compiled templates with Vue's patcher. A build alone does
// not detect an invalid v-memo cache guard on the first render.
function node(type, text = "") {
  return { type, text, props: {}, children: [], parent: null };
}

const renderer = createRenderer({
  createElement: type => node(type),
  createText: text => node("text", text),
  createComment: text => node("comment", text),
  setText: (target, text) => { target.text = text; },
  setElementText: (target, text) => { target.text = text; target.children = []; },
  patchProp: (target, key, _previous, value) => { target.props[key] = value; },
  parentNode: target => target.parent,
  nextSibling: target => {
    const siblings = target.parent?.children || [];
    return siblings[siblings.indexOf(target) + 1] || null;
  },
  insert: (target, parent, anchor = null) => {
    if (target.parent) target.parent.children.splice(target.parent.children.indexOf(target), 1);
    const index = anchor ? parent.children.indexOf(anchor) : -1;
    parent.children.splice(index < 0 ? parent.children.length : index, 0, target);
    target.parent = parent;
  },
  remove: target => {
    if (target.parent) target.parent.children.splice(target.parent.children.indexOf(target), 1);
    target.parent = null;
  }
});

function item(id) {
  return { id, sourceType: "mod", status: "ready", name: `Item ${id}`, kind: "Top", author: "Author", sourceMod: "Mod" };
}

function mount(name, rows) {
  const filename = path.join(__dirname, `../src/components/${name}.vue`);
  const { descriptor } = parse(fs.readFileSync(filename, "utf8"));
  const compiled = compileTemplate({ source: descriptor.template.content, filename, id: name });
  assert.deepEqual(compiled.errors, []);
  const mod = { exports: {} };
  new Function("require", "module", "exports", transformSync(compiled.code, { format: "cjs" }).code)(require, mod, mod.exports);
  const state = reactive({
    totalHeight: 42292 * 126, offsetTop: 0, columns: "1fr",
    metrics: { cardHeight: 124, rowHeight: 126 },
    visibleEntries: rows.map((row, index) => ({ row, index })),
    selectedId: null,
    isSelected: row => row != null && state.selectedId === row.id,
    props: { badgeClass: () => "", isMapSceneItem: () => false },
    emit: () => {}
  });
  const errors = [];
  const app = renderer.createApp({ setup: () => state, render: mod.exports.render, components: { LazyThumbnail: { render: () => null } } });
  app.config.errorHandler = error => errors.push(error);
  const root = node("root");
  app.mount(root);
  const entries = () => {
    const result = [];
    function visit(target) {
      if (target.props.role === (name === "VirtualItemGrid" ? "listitem" : "row")
          && (name === "VirtualItemGrid" || String(target.props.class).includes("item-table-virtual-row"))) result.push(target);
      target.children.forEach(visit);
    }
    visit(root);
    return result;
  };
  return { state, errors, app, entries };
}

for (const name of ["VirtualItemGrid", "VirtualItemTable"]) {
  test(`${name} renders loaded items on the first frame`, () => {
    const h = mount(name, [item(1), item(2)]);
    assert.deepEqual(h.errors, []);
    assert.deepEqual(h.entries().map(entry => entry.props["data-item-key"]), ["mod:1", "mod:2"]);
    h.app.unmount();
  });

  test(`${name} replaces sparse placeholders and updates memoized selection`, async () => {
    const h = mount(name, [null, null]);
    assert.deepEqual(h.errors, []);
    assert.equal(h.entries().length, 2);
    const visibleText = target => target.text + target.children.map(visibleText).join("");
    assert.ok(h.entries().every(entry => !visibleText(entry).includes("读取中")));
    h.state.visibleEntries[0].row = item(1);
    await nextTick();
    assert.deepEqual(h.errors, []);
    assert.equal(h.entries()[0].props["data-item-key"], "mod:1");
    h.state.selectedId = 1;
    await nextTick();
    assert.match(h.entries()[0].props.class, /selected/);
    h.state.visibleEntries = [{ row: item(40000), index: 39999 }, { row: null, index: 40000 }];
    await nextTick();
    assert.deepEqual(h.errors, []);
    assert.equal(h.entries().length, 2);
    assert.equal(h.entries()[0].props["data-item-key"], "mod:40000");
    h.app.unmount();
  });
}
