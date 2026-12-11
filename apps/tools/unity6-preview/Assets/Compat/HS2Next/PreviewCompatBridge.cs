using System;
using System.Collections.Generic;
using System.Linq;
using AIChara;
using HS2Next;
using StarManager.Unity6Preview;
using UnityEngine;
using Object = UnityEngine.Object;

internal static class PreviewCompatBridge
{
    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
    private static void Register() => PreviewCompatibility.Apply = Apply;

    private static void Apply(GameObject model, PreviewRequest request, PreviewReport report,
        IReadOnlyList<AssetBundle> bundles, List<Object> owned)
    {
        var components = model.GetComponentsInChildren<MonoBehaviour>(true).Where(c => c).ToArray();
        report.compatibilityComponents = components.Select(c => c.GetType().FullName).Distinct().ToArray();
        var clothes = components.OfType<CmpClothes>().ToArray();
        if (report.clothingKind != 0) ShowFullyWornClothes(model, clothes);
        var warnings = new List<string>();
        T Load<T>(string name) where T : Object
        {
            if (string.IsNullOrEmpty(name) || name == "0") return null;
            for (var i = bundles.Count - 1; i >= 0; i--)
            {
                if (bundles[i].isStreamedSceneAssetBundle) continue;
                var asset = bundles[i].LoadAsset<T>(name);
                if (asset) return asset;
                var path = bundles[i].GetAllAssetNames().FirstOrDefault(p => string.Equals(p, name, StringComparison.OrdinalIgnoreCase));
                if (path != null) { asset = bundles[i].LoadAsset<T>(path); if (asset) return asset; }
            }
            return null;
        }
        Material Copy(Material source)
        {
            var material = MaterialCopies.Copy(source);
            owned.Add(material);
            return material;
        }
        var context = request.hs2;
        if (report.contentType == "prefab" && context?.clothesTextures != null)
        {
            var patternIds = new HashSet<int>();
            report.compositedClothesGroups = PreviewClothesColors.Apply(clothes,
                context, Load<Texture2D>, Copy, owned, warnings, patternIds);
            report.compositedClothesPatternIds = patternIds.OrderBy(id => id).ToArray();
        }
        var hairComponents = report.clothingKind == 0 ? components.OfType<CmpHair>() : Enumerable.Empty<CmpHair>();
        foreach (var hair in hairComponents)
        {
            if (context == null || string.IsNullOrEmpty(context.hairTexture))
            { warnings.Add("Hair texture/display context absent; prefab values retained."); continue; }
            var texture = Load<Texture>(context.hairTexture);
            var shaderMaterial = Load<Material>(context.hairShaderMaterial);
            if ((!texture && !context.allowPrefabTextureFallback) || (!string.IsNullOrEmpty(context.hairShaderMaterial) && !shaderMaterial))
            { warnings.Add("Hair texture or requested shader material missing; hair initialization skipped."); continue; }
            var initialized = 0;
            foreach (var renderer in hair.rendHair ?? new List<Renderer>())
            {
                if (!renderer) continue;
                var slots = renderer.sharedMaterials;
                for (var i = 0; i < slots.Length; i++)
                {
                    if (!slots[i]) continue;
                    var inputTexture = texture;
                    if (!inputTexture && context.allowPrefabTextureFallback && slots[i].HasProperty("_MainTex"))
                    {
                        inputTexture = slots[i].GetTexture("_MainTex");
                        if (inputTexture) warnings.Add("Explicit prefab texture fallback: hair CSV texture absent; using the prefab's _MainTex.");
                    }
                    if (!inputTexture) { warnings.Add("Hair slot has no requested or prefab texture; slot skipped."); continue; }
                    slots[i] = Copy(slots[i]);
                    var queue = slots[i].renderQueue;
                    if (shaderMaterial) MaterialCopies.SetShader(slots[i], shaderMaterial.shader);
                    slots[i].SetTexture("_MainTex", inputTexture);
                    if (slots[i].HasProperty("_Color")) slots[i].SetColor("_Color", context.hairColor);
                    if (slots[i].HasProperty("_TopColor")) slots[i].SetColor("_TopColor", context.hairTopColor);
                    if (slots[i].HasProperty("_UnderColor")) slots[i].SetColor("_UnderColor", context.hairUnderColor);
                    if (slots[i].HasProperty("_Specular")) slots[i].SetColor("_Specular", context.hairSpecular);
                    if (slots[i].HasProperty("_Metallic")) slots[i].SetFloat("_Metallic", context.hairMetallic);
                    if (slots[i].HasProperty("_Smoothness")) slots[i].SetFloat("_Smoothness", context.hairSmoothness);
                    slots[i].renderQueue = queue;
                    initialized++;
                }
                renderer.sharedMaterials = slots;
            }
            report.hairParametersApplied = initialized > 0;
        }
        report.materialWarnings = warnings.Distinct().ToArray();
    }

    private static void ShowFullyWornClothes(GameObject model, CmpClothes[] clothes)
    {
        var worn = clothes.SelectMany(part => new[] { part.objTopDef, part.objBotDef })
            .Where(part => part && part.transform.IsChildOf(model.transform)).Distinct().ToArray();
        if (worn.Length == 0) return;
        foreach (var part in worn) part.SetActive(true);

        // HS2 prefabs store their clothing renderers disabled; the game enables the
        // rendNormal slots when the item is worn. The preview must do the same, or
        // prefabs such as LSZC yy tops measure as having no active renderers.
        foreach (var component in clothes)
        {
            var topWorn = component.objTopDef && component.objTopDef.transform.IsChildOf(model.transform);
            var botWorn = component.objBotDef && component.objBotDef.transform.IsChildOf(model.transform);
            if (!topWorn && !botWorn) continue;
            EnableRenderers(component.rendNormal01, model);
            EnableRenderers(component.rendNormal02, model);
            EnableRenderers(component.rendNormal03, model);
        }

        foreach (var part in clothes.SelectMany(component => new[] { component.objTopHalf, component.objBotHalf }))
        {
            if (!part || part == model || !part.transform.IsChildOf(model.transform)) continue;
            // Some prefabs share objects between states. Keep any worn branch that depends on this object.
            if (!worn.Any(active => active.transform.IsChildOf(part.transform))) part.SetActive(false);
        }
    }

    private static void EnableRenderers(IEnumerable<Renderer> renderers, GameObject model)
    {
        if (renderers == null) return;
        foreach (var renderer in renderers)
            if (renderer && renderer.transform.IsChildOf(model.transform) && renderer.gameObject.activeInHierarchy)
                renderer.enabled = true;
    }
}
