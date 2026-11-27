using System.Reflection;
using System.Security.Cryptography;
using FavorHide.Badges;
using HS2_FavorHide;
using CharaCustom;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.EventSystems;
using BepInEx.Bootstrap;
using Mono.Cecil;

int checks = 0;
void Assert(bool ok, string message) { if (!ok) throw new Exception(message); checks++; }
void Call(object target, string method, params object[] args)
{
    Type type = target as Type ?? target.GetType();
    type.GetMethod(method, BindingFlags.Instance | BindingFlags.Static | BindingFlags.NonPublic)!
        .Invoke(target is Type ? null : target, args);
}

string game = args[0], artifact = args[1];
using (var original = AssemblyDefinition.ReadAssembly(Path.Combine(game, "BepInEx", "Plugins", "HS2_FavorHide.dll")))
{
    string hash = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(original.MainModule.FileName)));
    Assert(hash == "BC1138FAD022C9E46030827AD08089E9F3B1992F9A25B183B8E0E86009206B79", "Original DLL identity changed");
    var core = original.MainModule.GetType("HS2_FavorHide.FavorHideCore");
    foreach (string name in new[] { "GetItemIdentity", "IsFavorited", "IsHidden", "SaveFavorites", "SaveHidden" })
        Assert(core.Methods.Any(m => m.Name == name && m.IsStatic), "Original method missing: " + name);
    var identity = core.Methods.Single(m => m.Name == "GetItemIdentity");
    Assert(identity.Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(new[] {
        "CharaCustom.CustomSelectInfo", "System.String&", "System.Int32&", "System.Int32&" }), "Identity signature mismatch");
    Assert(identity.Body.Instructions.Any(i => i.Operand is MethodReference mr && mr.Name == "TryGetResolutionInfo"), "Original UAR lookup missing");
    foreach (string name in new[] { "ToggleFavorite", "ToggleHidden" })
    {
        var method = core.Methods.Single(m => m.Name == name);
        Assert(method.IsStatic && method.ReturnType.FullName == "System.Void" && method.Parameters.Count == 1 &&
            method.Parameters[0].ParameterType.FullName == "CharaCustom.CustomSelectInfo", "Original toggle contract changed");
    }
    var hooks = original.MainModule.GetType("HS2_FavorHide.FavorHideHooks");
    var gate = hooks.Methods.Single(m => m.Name == "IsTargetController");
    Assert(gate.IsStatic && gate.ReturnType.FullName == "System.Boolean" && gate.Parameters.Count == 1 &&
        gate.Parameters[0].ParameterType.FullName == "CharaCustom.CustomSelectScrollController", "Original scope gate contract changed");
    foreach (string name in new[] { "OnListCreating", "OnListCreated" })
        Assert(hooks.Methods.Single(m => m.Name == name).Body.Instructions.Any(i =>
            i.Operand is MethodReference mr && mr.FullName == gate.FullName), "Original list hook bypasses scope gate: " + name);
    Assert(hooks.Methods.Single(m => m.Name == "OnListCreated").Body.Instructions.Any(i =>
        i.Operand is MethodReference mr && mr.Name == "EnsureSidebar"), "Original sidebar entry changed");
}
using (var original = AssemblyDefinition.ReadAssembly(Path.Combine(game, "HoneySelect2_Data", "Managed", "Assembly-CSharp.dll")))
{
    var view = original.MainModule.GetType("CharaCustom.CustomSelectScrollViewInfo");
    var rows = view.Fields.Single(f => f.Name == "rows");
    Assert(rows.FieldType.IsArray, "Game row field changed");
    var row = view.NestedTypes.Single(t => t.Name == "RowInfo");
    Assert(row.Fields.Single(f => f.Name == "imgThumb").FieldType.FullName == "UnityEngine.UI.Image", "Thumbnail field changed");
    Assert(view.Methods.Single(m => m.Name == "SetData").Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(new[] {
        "System.Int32", "CharaCustom.CustomSelectScrollController/ScrollData", "System.Action`1<System.Boolean>",
        "System.Action`2<System.String,System.Int32>", "System.Action" }), "Real SetData signature mismatch");
    var hair = original.MainModule.GetType("CharaCustom.CvsH_Hair");
    Assert(hair.Fields.Single(f => f.Name == "sscHairType").FieldType.FullName ==
        "CharaCustom.CustomSelectScrollController", "Hair does not use the shared list controller");
    var updateHair = hair.Methods.Single(m => m.Name == "UpdateHairList");
    Assert(updateHair.Body.Instructions.Any(i => i.Operand is MethodReference mr &&
        mr.DeclaringType.FullName == "CharaCustom.CustomSelectScrollController" && mr.Name == "CreateList"), "Hair list creation contract changed");
    var arrayRef = updateHair.Body.Instructions.Select(i => i.Operand).OfType<FieldReference>()
        .Single(f => f.DeclaringType.Name == "<PrivateImplementationDetails>");
    byte[] categories = original.MainModule.GetType("<PrivateImplementationDetails>").Fields.Single(f => f.Name == arrayRef.Name).InitialValue;
    Assert(categories.Length == 16 && Enumerable.Range(0, 4).Select(i => BitConverter.ToInt32(categories, i * 4))
        .SequenceEqual(new[] { 300, 301, 302, 303 }), "Hair category mapping changed");
}
using (var output = AssemblyDefinition.ReadAssembly(artifact))
{
    Assert(!output.MainModule.AssemblyReferences.Any(r => r.Name == "HS2_FavorHide"), "Unnecessary binary reference to original");
    var plugin = output.MainModule.GetType("FavorHide.Badges.BadgesPlugin");
    Assert(plugin.CustomAttributes.Any(a => a.AttributeType.Name == "BepInDependency"), "Hard dependency missing");
    var binding = output.MainModule.GetType("FavorHide.Badges.BadgeBinding");
    Assert(!binding.Methods.Any(m => m.Name == "Update" || m.Name == "LateUpdate"), "Unexpected per-cell polling");
    foreach (var type in output.MainModule.Types)
        foreach (var method in type.Methods.Where(m => m.HasBody))
            Assert(!method.Body.Instructions.Any(i => i.Operand is MethodReference mr &&
                (mr.DeclaringType.FullName == "System.IO.File" || mr.Name == "LoadAsset" || mr.Name == "CreateList")),
                "Overlay unexpectedly accesses files/resources or rebuilds the list");
}

var root = new GameObject("Clothes");
root.AddComponent<CvsC_Clothes>();
var viewObject = new GameObject("View");
viewObject.transform.SetParent(root.transform, false);
var scrollView = viewObject.AddComponent<CustomSelectScrollViewInfo>();
var cell = new GameObject("Thumbnail", typeof(RectTransform));
cell.transform.SetParent(viewObject.transform, false);
var image = cell.AddComponent<Image>();
scrollView.SetRows(new CustomSelectScrollViewInfo.RowInfo { imgThumb = image });
Chainloader.PluginInfos[BadgesPlugin.FavorHideGuid] = new BepInEx.PluginInfo { Instance = new BepInEx.BaseUnityPlugin() };
var pluginObject = new GameObject("Plugin");
var badges = pluginObject.AddComponent<BadgesPlugin>();
Call(badges, "Awake");
Assert(badges.Logger.Errors.Count == 0 && HarmonyLib.Harmony.Patches.Count == 4, "Initialization/patch registration failed");
Assert(HarmonyLib.Harmony.Patches.Any(p => p.target.Name == "IsTargetController" && p.postfix == "ExtendControllerScope"),
    "Hair scope patch was not registered");
bool Scope(CustomSelectScrollController controller, bool originalResult)
{
    object[] arguments = { controller, originalResult };
    Call(typeof(BadgesPlugin), "ExtendControllerScope", arguments);
    return (bool)arguments[1];
}
var clothesController = viewObject.AddComponent<CustomSelectScrollController>();
var hairRoot = new GameObject("Hair");
hairRoot.AddComponent<CvsH_Hair>();
var hairControllerObject = new GameObject("HairController");
hairControllerObject.transform.SetParent(hairRoot.transform, false);
var hairController = hairControllerObject.AddComponent<CustomSelectScrollController>();
var unrelatedController = new GameObject("OtherPanel").AddComponent<CustomSelectScrollController>();
Assert(Scope(clothesController, true), "Original clothing scope was lost");
Assert(Scope(hairController, false), "Hair controller was not admitted");
Assert(!Scope(unrelatedController, false), "Scope expanded to an unrelated panel");
Assert(Scope(unrelatedController, true), "Scope patch overwrote a prior true result");
Assert(!Scope(null, false), "Null controller was admitted");

void Bind(CustomSelectInfo item) => Call(typeof(BadgesPlugin), "CellBound", scrollView, 0,
    item == null ? null : new CustomSelectScrollController.ScrollData { info = item });
void Saved()
{
    Call(typeof(BadgesPlugin), "CollectionSaved");
    Call(badges, "LateUpdate");
}
GameObject Badge(bool hidden) => cell.transform.children.Select(t => t.gameObject)
    .SingleOrDefault(g => g.name == (hidden ? "FavorHide_HiddenBadge" : "FavorHide_FavoriteBadge"));
bool Visible(bool hidden) => Badge(hidden)?.activeSelf == true;
void AssertEye(bool crossed)
{
    var mesh = new VertexHelper();
    Call(Badge(true).GetComponent<BadgeGraphic>(), "OnPopulateMesh", mesh);
    Assert(mesh.vertices.Any(v => v.ink.r == 255 && v.ink.g == 121 && v.ink.b == 133) == crossed,
        crossed ? "Hidden item lacks the red slash" : "Visible item has a red slash");
    // The red slash and its dark separation stroke contribute exactly four triangles.
    Assert(mesh.triangles.Count / 3 == (crossed ? 100 : 96), "Unexpected eye/slash geometry");
}

var mod = new CustomSelectInfo { category = 240, id = 100000123 };
FavorHideCore.Identities[mod.id] = ("example.guid", 240, 123);
FavorHideCore.Favorites.Add(FavorHideCore.Key("example.guid", 240, 123));
Bind(mod);
Assert(Visible(false) && !Visible(true), "Mod favorite not shown using original slot");
Assert(cell.transform.children.Count == 1, "Unneeded hidden badge allocated");
var bindingComponent = image.GetComponent<BadgeBinding>();
Bind(new CustomSelectInfo { category = 240, id = 12 });
Assert(!Visible(false) && !Visible(true), "Recycled row leaked the previous favorite");
Assert(image.GetComponent<BadgeBinding>() == bindingComponent, "Binding recreated during scroll");
Assert(image.raycastTarget, "Non-raycast thumbnail cannot receive hover");
var pointer = new PointerEventData();
bindingComponent.OnPointerEnter(pointer);
Assert(Visible(false) && Visible(true), "Unfavorited hover did not show both actions");
AssertEye(false);
var outline = new VertexHelper();
Call(Badge(false).GetComponent<BadgeGraphic>(), "OnPopulateMesh", outline);
Assert(outline.vertices.Any(v => v.ink.r == 245 && v.ink.g == 247), "Unfavorited star is not white");
bindingComponent.OnPointerExit(pointer);
Assert(!Visible(false) && !Visible(true), "Unfavorited actions remain after pointer exit");

var builtin = new CustomSelectInfo { category = 240, id = 12 };
FavorHideCore.Hidden.Add(FavorHideCore.Key("[['BASE'GAME'ITEM']]", 240, 12));
Saved();
Assert(!Visible(false) && !Visible(true), "Hidden action was shown without hover");
bindingComponent.OnPointerEnter(pointer);
Assert(Visible(false) && Visible(true), "Hidden builtin hover did not show actions");
AssertEye(true);
Bind(null);
Assert(!Visible(false) && !Visible(true), "Null ScrollData retained badges");
Bind(builtin);
Assert(Visible(true), "Rebinding did not restore hidden badge");
FavorHideCore.Hidden.Clear();
Saved();
Assert(Visible(false) && Visible(true), "Hover actions disappeared after unhide");
AssertEye(false);
bindingComponent.OnPointerExit(pointer);
Assert(!Visible(false) && !Visible(true), "Actions did not clear after unhide + pointer exit");
Bind(mod);
bindingComponent.OnPointerEnter(pointer);
var star = Badge(false).GetComponent<BadgeGraphic>();
var eye = Badge(true).GetComponent<BadgeGraphic>();
void Click(BadgeGraphic graphic, PointerEventData.InputButton button = PointerEventData.InputButton.Left)
{
    var data = new PointerEventData { button = button };
    graphic.OnPointerDown(data);
    graphic.OnPointerUp(data);
    graphic.OnPointerClick(data);
    Assert(data.used, "Action click was not consumed");
}
int toggles = FavorHideCore.FavoriteToggles;
Click(star);
Assert(FavorHideCore.FavoriteToggles == toggles + 1 && !FavorHideCore.Favorites.Contains(FavorHideCore.Key("example.guid", 240, 123)), "Star did not unfavorite current item");
Click(star);
Assert(FavorHideCore.Favorites.Contains(FavorHideCore.Key("example.guid", 240, 123)), "Empty star did not favorite current item");
Click(eye);
Assert(FavorHideCore.Hidden.Contains(FavorHideCore.Key("example.guid", 240, 123)) && !FavorHideCore.Favorites.Contains(FavorHideCore.Key("example.guid", 240, 123)), "Eye did not use original hide semantics");
AssertEye(true);
Click(eye);
Assert(!FavorHideCore.Hidden.Contains(FavorHideCore.Key("example.guid", 240, 123)), "Eye did not unhide current item");
AssertEye(false);
toggles = FavorHideCore.FavoriteToggles;
Click(star, PointerEventData.InputButton.Right);
Assert(FavorHideCore.FavoriteToggles == toggles, "Right click invoked the left-click action");
star.OnPointerDown(new PointerEventData());
Bind(builtin);
star.OnPointerClick(new PointerEventData());
Assert(FavorHideCore.FavoriteToggles == toggles, "Recycled cell accepted a stale pressed action");
Bind(mod);
Click(star);
bindingComponent.OnPointerExit(pointer);
Assert(Visible(false) && !Visible(true), "Favorite star did not persist after hover exit");
badges.ShowFavorites.Value = false;
Call(badges, "LateUpdate");
Assert(!Visible(false), "Configuration disable did not clear favorite");
badges.ShowFavorites.Value = true;
badges.BadgeSize.Value = 30;
Call(badges, "LateUpdate");
Assert(Visible(false) && ((RectTransform)Badge(false).transform).sizeDelta.x == 30, "Configuration restore/resize failed");

int before = FavorHideCore.Reads;
Call(typeof(BadgesPlugin), "CollectionSaved");
Call(typeof(BadgesPlugin), "CollectionSaved");
Call(badges, "LateUpdate");
Assert(FavorHideCore.Reads == before + 1, "Bulk save refreshes were not coalesced");
Call(badges, "LateUpdate");
Assert(FavorHideCore.Reads == before + 1, "Idle frame polled original state");
cell.SetActive(false);
FavorHideCore.Favorites.Clear();
Saved();
cell.SetActive(true);
Call(bindingComponent, "OnEnable");
Assert(!Visible(false), "Re-enabled cell retained an obsolete favorite");
FavorHideCore.Favorites.Add(FavorHideCore.Key("example.guid", 240, 123));
Bind(mod);
viewObject.transform.SetParent(null, false);
Bind(mod);
Assert(!Visible(false) && !Visible(true), "Clothes/hair scope leaked to another panel");
viewObject.transform.SetParent(hairRoot.transform, false);
// Every hair group uses the same original category-aware identity. Exercise
// both base-game and resolved mod items with deliberately colliding slots.
foreach (int category in new[] { 300, 301, 302, 303 })
{
    foreach (bool isMod in new[] { false, true })
    {
        var hairItem = new CustomSelectInfo { category = category, id = isMod ? 100000000 + category : 12 };
        string guid = isMod ? "example.guid" : "[['BASE'GAME'ITEM']]";
        int slot = isMod ? 123 : 12;
        if (isMod) FavorHideCore.Identities[hairItem.id] = (guid, category, slot);
        string key = FavorHideCore.Key(guid, category, slot);
        Bind(hairItem);
        Assert(!Visible(false) && !Visible(true), "Hair inherited a favorite from another category");
        bindingComponent.OnPointerEnter(pointer);
        Assert(Visible(false) && Visible(true), "Hair hover actions missing");
        AssertEye(false);
        Click(star);
        Assert(FavorHideCore.Favorites.Contains(key), "Hair favorite used the wrong identity");
        bindingComponent.OnPointerExit(pointer);
        Assert(Visible(false) && !Visible(true), "Hair favorite did not persist on hover exit");
        Bind(null);
        Assert(!Visible(false) && !Visible(true), "Empty hair row retained a badge");
        Bind(hairItem);
        Assert(Visible(false) && !Visible(true), "Rebound hair lost its favorite");
        bindingComponent.OnPointerEnter(pointer);
        Click(eye);
        Assert(FavorHideCore.Hidden.Contains(key) && !FavorHideCore.Favorites.Contains(key), "Hair hide did not use original mutual exclusion");
        AssertEye(true);
        Click(eye);
        Assert(!FavorHideCore.Hidden.Contains(key), "Hair unhide failed");
        AssertEye(false);
        bindingComponent.OnPointerExit(pointer);
        Assert(!Visible(false) && !Visible(true), "Hair actions remained after unhide and hover exit");
        Assert(FavorHideCore.Favorites.Contains(FavorHideCore.Key("example.guid", 240, 123)), "Hair operations changed clothing state");
    }
}
viewObject.transform.SetParent(root.transform, false);
Bind(mod);

foreach (Transform child in cell.transform.children)
{
    var graphic = child.gameObject.GetComponent<BadgeGraphic>();
    Assert(!graphic.raycastTarget && graphic.maskable, "Non-hovered badge intercepts input or ignores clipping");
    Assert(child.gameObject.GetComponent<LayoutElement>().ignoreLayout, "Badge participates in item layout");
    foreach (int size in new[] { 14, 22, 36 })
    {
        graphic.rectTransform.sizeDelta = new Vector2(size, size);
        var mesh = new VertexHelper();
        Call(graphic, "OnPopulateMesh", mesh);
        Assert(mesh.vertices.Count > 0 && mesh.triangles.All(i => i >= 0 && i < mesh.vertices.Count), "Invalid badge mesh");
        Assert(mesh.vertices.All(v => float.IsFinite(v.point.x) && float.IsFinite(v.point.y) &&
            v.point.x >= 0 && v.point.y >= 0 && v.point.x <= size && v.point.y <= size), "Badge mesh outside thumbnail corner");
    }
}
var starGraphic = Badge(false).GetComponent<BadgeGraphic>();
var eyeGraphic = Badge(true).GetComponent<BadgeGraphic>();
var starMesh = new VertexHelper(); var eyeMesh = new VertexHelper();
Call(starGraphic, "OnPopulateMesh", starMesh); Call(eyeGraphic, "OnPopulateMesh", eyeMesh);
Assert(starMesh.vertices.Count != eyeMesh.vertices.Count, "Favorite and hidden icons are not distinct");
Assert(starMesh.vertices.Any(v => v.ink.r == 255 && v.ink.g == 216), "Favorited star is not gold");
starGraphic.SetFilled(false);
var emptyMesh = new VertexHelper();
Call(starGraphic, "OnPopulateMesh", emptyMesh);
Assert(emptyMesh.vertices.Count != starMesh.vertices.Count, "Empty star is not an outline");
Call(badges, "OnDestroy");
Assert(HarmonyLib.Harmony.Patches.Count == 0 && BadgesPlugin.Instance == null, "Plugin teardown retained patches");
Assert(cell.transform.children.Count == 0 && image.GetComponent<BadgeBinding>() == null, "Plugin teardown retained badge objects");
Assert(!image.raycastTarget, "Teardown did not restore the thumbnail raycast setting");
Console.WriteLine("PASS: " + checks + " checks: original/game contracts; hair scope registration; four hair categories with builtin/UAR identity and isolated state; hover-only actions; persistent gold/empty white star; click toggles; stale press cancellation; pooled rebinding/null clearing; saves/bulk coalescing; settings; reactivation; clothes/hair scope; input/clipping; geometry; teardown. Unity/Harmony are stand-ins: this is not a game-session test.");
