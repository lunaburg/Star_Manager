const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");
const { parse } = require("@vue/compiler-sfc");
const { createSSRApp, h } = require("vue");
const { renderToString } = require("vue/server-renderer");

const readSource = file => fs.readFileSync(path.join(__dirname, "../src", file), "utf8");
const app = readSource("App.vue");
const { descriptor } = parse(readSource("components/views/ModsView.vue"));

function findItemDetail(node) {
  if (node.props?.some(prop => prop.name === "else-if" && prop.exp?.content === "ctx.libraryMode === 'items'" && node.tag === "template")) return node;
  for (const child of node.children || []) {
    const found = findItemDetail(child);
    if (found) return found;
  }
}

const detail = findItemDetail(descriptor.template.ast);
const template = detail.children.map(node => node.loc.source).join("");
const policy = vm.runInNewContext([
  app.slice(app.indexOf("const MAP_SCENE_KIND ="), app.indexOf("const GAME_CLOTHING_CATEGORY_NOS =")),
  app.match(/^const POSE_ITEM_KIND_CODES = .*$/m)[0],
  app.slice(app.indexOf("const TOPBAR_KIND_GROUPS ="), app.indexOf("const TOPBAR_KIND_ICON_URLS =")),
  app.slice(app.indexOf("function isPoseItemKind("), app.indexOf("function itemFallbackThumbnailUrl(")),
  app.slice(app.indexOf("function isMapSceneItem("), app.indexOf("function isStudioItem(")),
  "({ isMapSceneItem, isPoseModItem, itemSupportsModelPreview });"
].join("\n"));

async function renderDetail(kindCode, { isBuiltin = false, raw = {}, workbenchTemplateSelection } = {}) {
  const id = isBuiltin ? "builtin:42" : 42;
  const mounted = [];
  const html = await renderToString(createSSRApp({
    template,
    components: { ModelPreview: { props: { itemId: [Number, String], autoLoad: Boolean }, setup(props, { slots }) {
      mounted.push([props.itemId, props.autoLoad]);
      return () => h("div", { class: "model-preview-card" }, slots["viewport-actions"]?.());
    } } },
    computed: {
      isPoseModItem() { return this.ctx.isPoseModItem(this.ctx.selectedItem); }
    },
    data: () => ({
      modelPreviewReady: false, thumbnailCaptureDisabled: true, thumbnailChoiceBusy: false, thumbnailChoiceError: "",
      ctx: { ...policy, workbenchTemplateSelection, selectedItem: { id, kindCode, isBuiltin, raw }, badgeClass: () => "",
        isStudioItem: item => item.kindCode === "__studio_item__", itemUnity3dFileName: () => raw.main_ab }
    })
  }));
  return { html, mounted };
}

const renderPreview = async (...args) => (await renderDetail(...args)).mounted;

test("supported mod items autoload in the same panel as their details and applicable tools", async () => {
  for (const kindCode of ["240", "300", "351", "__studio_item__", "__map_scene__"]) {
    const { html, mounted } = await renderDetail(kindCode);
    assert.deepEqual(mounted, [[42, true]], kindCode);
    assert.doesNotMatch(html, /item-detail-tabs/);
    assert.match(html, /model-preview-card[\s\S]*来源模组/, kindCode);
    assert.equal(html.includes('class="model-preview-thumbnail-button"'), kindCode !== "__map_scene__", kindCode);
    if (kindCode === "__map_scene__") assert.doesNotMatch(html, /物品工具|删除物品/);
    else assert.match(html, /model-preview-card[\s\S]*来源模组[\s\S]*物品工具[\s\S]*重建缩略图[\s\S]*删除物品/, kindCode);
  }
  for (const kindCode of ["210", "231", "348", "500"]) assert.deepEqual(await renderPreview(kindCode), [], kindCode);
});

test("pose mod items show sources and deletion without standard tools", async () => {
  for (const kindCode of ["500", "501"]) {
    const { html, mounted } = await renderDetail(kindCode);
    assert.doesNotMatch(html, /item-detail-tabs|物品工具|使用 SB3Utility 打开|重建缩略图|批量缩略图工具/);
    assert.match(html, /来源模组[\s\S]*删除物品/, kindCode);
    assert.deepEqual(mounted, kindCode === "501" ? [[42, true]] : []);
  }
  const { html } = await renderDetail("240");
  for (const label of ["物品工具", "使用 SB3Utility 打开", "重建缩略图", "批量缩略图工具"]) {
    assert.ok(html.includes(label), label);
  }
});

test("workbench template selection exposes its temporary tool in mod item details", async () => {
  const { html } = await renderDetail("240", {
    raw: { main_ab: "chara/top.unity3d" },
    workbenchTemplateSelection: { active: true }
  });
  assert.match(html, /临时工具[\s\S]*作为模板[\s\S]*来源模组/);
  assert.doesNotMatch((await renderDetail("240")).html, /作为模板/);
});

test("built-in details autoload previews above resource information", async () => {
  const raw = { resource_status: "in_game", main_ab: "chara/hair.unity3d", main_data: "hair" };
  for (const kindCode of ["__game_map_scene__", "300", "501"]) {
    const { html, mounted } = await renderDetail(kindCode, { isBuiltin: true, raw });
    assert.deepEqual(mounted, [["builtin:42", true]], kindCode);
    assert.match(html, /class="drawer-hero[^"]*"[\s\S]*class="model-preview-card"[\s\S]*class="drawer-section mod-detail-section builtin-item-detail"/);
    assert.doesNotMatch(html, />来源<|物品 ID|原版列表/, kindCode);
    const fields = kindCode === "__game_map_scene__"
      ? /地图编号[\s\S]*场景资源[\s\S]*地图索引/
      : /分类[\s\S]*模型资源[\s\S]*资源状态/;
    assert.match(html, fields, kindCode);
  }
  assert.deepEqual(await renderPreview("300", { isBuiltin: true, raw: { ...raw, main_data: "0" } }), []);
  assert.deepEqual(await renderPreview("300", { isBuiltin: true, raw: { ...raw, resource_status: "missing" } }), []);
  assert.deepEqual(await renderPreview("348", { isBuiltin: true, raw }), []);
});

test("mod item details omit the item ID and registration table", async () => {
  const raw = { item_id: "100", csv_path: "abdata/list/characustom/test.csv", main_ab: "preview.unity3d" };
  for (const kindCode of ["240", "501", "__studio_item__", "__map_scene__"]) {
    const { html } = await renderDetail(kindCode, { raw });
    assert.doesNotMatch(html, /物品 ID|分类表|地图编号|地图注册表|test\.csv/, kindCode);
    assert.match(html, /来源模组[\s\S]*包标识[\s\S]*preview\.unity3d/, kindCode);
  }
});
