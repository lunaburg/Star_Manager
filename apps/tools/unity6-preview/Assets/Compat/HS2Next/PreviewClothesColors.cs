using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using AIChara;
using StarManager.Unity6Preview;
using UnityEngine;
using Object = UnityEngine.Object;

internal static class PreviewClothesColors
{
    private const int MaxOutputDimension = 2048;
    private static readonly string[] TintProperties = { "_Color", "_Color2", "_Color3" };
    private static readonly string[] PatternTextures = { "_PatternMask1", "_PatternMask2", "_PatternMask3" };
    private static readonly string[] PatternColors = { "_Color1_2", "_Color2_2", "_Color3_2" };
    private static readonly string[] PatternLayouts = { "_patternuv1", "_patternuv2", "_patternuv3" };
    private static readonly string[] PatternRotations = { "_patternuv1Rotator", "_patternuv2Rotator", "_patternuv3Rotator" };

    public static int Apply(IEnumerable<CmpClothes> components, Hs2MaterialContext context,
        Func<string, Texture2D> load, Func<Material, Material> copy, List<Object> owned, List<string> warnings,
        HashSet<int> appliedPatterns)
    {
        if (string.IsNullOrEmpty(context.clothesCompositorPath)) return 0;
        Material compositor = null;
        var patternBundles = new Dictionary<string, AssetBundle>(StringComparer.OrdinalIgnoreCase);
        var patternTextures = new Dictionary<int, Texture2D>();
        var completed = 0;
        foreach (var clothes in components)
        {
            var enabled = new[] { clothes.useColorN01, clothes.useColorN02, clothes.useColorN03 };
            var enabledCount = enabled.Count(channel => channel != 0);
            if (enabledCount == 0) continue;

            var colors = new[] { clothes.defMainColor01, clothes.defMainColor02, clothes.defMainColor03 };
            var alphaEnabled = new[] { clothes.useColorA01, clothes.useColorA02, clothes.useColorA03 };
            var patternIds = new[] { clothes.defPtnIndex01, clothes.defPtnIndex02, clothes.defPtnIndex03 };
            var patternColors = new[] { clothes.defPatternColor01, clothes.defPatternColor02, clothes.defPatternColor03 };
            var layouts = new[] { clothes.defLayout01, clothes.defLayout02, clothes.defLayout03 };
            var rotations = new[] { clothes.defRotation01, clothes.defRotation02, clothes.defRotation03 };
            for (var channel = 0; channel < colors.Length; channel++)
            {
                if (enabled[channel] == 0)
                {
                    colors[channel] = Color.white;
                    patternIds[channel] = 0;
                }
                else if (alphaEnabled[channel] == 0) colors[channel].a = 1;
            }
            var hasPattern = patternIds.Any(id => id != 0);
            if (colors.Any(tint => !ValidColor(tint)) || (!hasPattern && colors.All(tint => tint == Color.white))) continue;
            var backgroundTint = (enabledCount > 1 || hasPattern) && ValidColor(clothes.defMainColor04)
                ? clothes.defMainColor04 : Color.white;
            var patterns = new Texture2D[patternIds.Length];
            var patternsReady = !hasPattern;

            var groups = new[] { clothes.rendNormal01, clothes.rendNormal02, clothes.rendNormal03 };
            for (var index = 0; index < Math.Min(groups.Length, context.clothesTextures.Length); index++)
            {
                var group = context.clothesTextures[index];
                if (groups[index] == null || groups[index].Count == 0 || group == null ||
                    string.IsNullOrEmpty(group.mainTexture) || string.IsNullOrEmpty(group.maskTexture) ||
                    string.Equals(group.mainTexture, group.maskTexture, StringComparison.OrdinalIgnoreCase)) continue;

                var main = load(group.mainTexture);
                var mask = load(group.maskTexture);
                if (!main || !mask || main == mask || main.width != mask.width || main.height != mask.height) continue;
                var targets = groups[index].Where(renderer =>
                {
                    if (!renderer || !renderer.enabled || !renderer.gameObject.activeInHierarchy) return false;
                    var material = renderer.sharedMaterial;
                    return material && material.HasProperty("_MainTex") && material.GetTexture("_MainTex") == main;
                }).Distinct().ToArray();
                if (targets.Length == 0) continue;

                if (!compositor)
                {
                    var bundle = File.Exists(context.clothesCompositorPath)
                        ? AssetBundle.LoadFromFile(context.clothesCompositorPath) : null;
                    if (bundle) owned.Add(bundle);
                    var source = bundle ? bundle.LoadAsset<Material>("create_clothes") : null;
                    if (!source || !source.shader || !source.shader.isSupported || source.passCount == 0 ||
                        !source.HasProperty("_ColorMask") || !source.HasProperty("_Color4") ||
                        !TintProperties.All(property => source.HasProperty(property)))
                    {
                        warnings.Add("HS2 clothing compositor unavailable; prefab textures retained.");
                        return completed;
                    }
                    compositor = copy(source);
                }

                if (!patternsReady)
                {
                    if (!compositor.HasProperty("_UVScalePattern") ||
                        !PatternTextures.Concat(PatternColors).Concat(PatternLayouts).Concat(PatternRotations)
                            .All(property => compositor.HasProperty(property)))
                    {
                        warnings.Add("HS2 clothing compositor has no pattern inputs; prefab textures retained.");
                        break;
                    }
                    for (var channel = 0; channel < patterns.Length; channel++)
                    {
                        if (patternIds[channel] == 0) continue;
                        patterns[channel] = LoadPattern(patternIds[channel], context.clothesPatterns,
                            patternBundles, patternTextures, owned);
                        if (patterns[channel]) continue;
                        warnings.Add($"HS2 clothing pattern {patternIds[channel]} unavailable; prefab textures retained.");
                        break;
                    }
                    patternsReady = patternIds.Select((id, channel) => id == 0 || patterns[channel]).All(ready => ready);
                    if (!patternsReady) break;
                }

                compositor.SetTexture("_ColorMask", mask);
                for (var tintIndex = 0; tintIndex < TintProperties.Length; tintIndex++)
                {
                    compositor.SetColor(TintProperties[tintIndex], colors[tintIndex]);
                    if (compositor.HasProperty(PatternTextures[tintIndex]))
                        compositor.SetTexture(PatternTextures[tintIndex], patterns[tintIndex]);
                    if (!patterns[tintIndex]) continue;
                    var layout = layouts[tintIndex];
                    compositor.SetColor(PatternColors[tintIndex], patternColors[tintIndex]);
                    compositor.SetVector(PatternLayouts[tintIndex], new Vector4(Mathf.Clamp(layout.x, 1, 20),
                        Mathf.Clamp(layout.y, 1, 20), Mathf.Clamp(layout.z, -1, 1), Mathf.Clamp(layout.w, -1, 1)));
                    compositor.SetFloat(PatternRotations[tintIndex], Mathf.Clamp(rotations[tintIndex], -1, 1));
                }
                if (hasPattern) compositor.SetVector("_UVScalePattern",
                    clothes.uvScalePattern == Vector4.zero ? new Vector4(1, 1, 0, 0) : clothes.uvScalePattern);
                compositor.SetColor("_Color4", backgroundTint);
                var result = Composite(main, compositor, owned);
                if (!result)
                {
                    warnings.Add("Could not create the clothing color texture; prefab textures retained.");
                    continue;
                }

                var copies = new Dictionary<Material, Material>();
                foreach (var renderer in targets)
                {
                    var original = renderer.sharedMaterial;
                    if (!copies.TryGetValue(original, out var material))
                    {
                        material = copy(original);
                        material.SetTexture("_MainTex", result);
                        copies.Add(original, material);
                    }
                    renderer.sharedMaterial = material;
                }
                appliedPatterns.UnionWith(patternIds.Where(id => id != 0));
                completed++;
            }
        }
        return completed;
    }

    private static Texture2D LoadPattern(int id, ClothesPattern[] catalog,
        Dictionary<string, AssetBundle> bundles, Dictionary<int, Texture2D> textures, List<Object> owned)
    {
        if (textures.TryGetValue(id, out var texture)) return texture;
        var entries = catalog?.Where(entry => entry != null && entry.id == id).Take(2).ToArray();
        if (entries?.Length == 1 && !string.IsNullOrEmpty(entries[0].bundlePath) &&
            !string.IsNullOrEmpty(entries[0].texture))
        {
            var entry = entries[0];
            if (!bundles.TryGetValue(entry.bundlePath, out var bundle))
            {
                bundle = File.Exists(entry.bundlePath) ? AssetBundle.LoadFromFile(entry.bundlePath) : null;
                bundles.Add(entry.bundlePath, bundle);
                if (bundle) owned.Add(bundle);
            }
            if (bundle && !bundle.isStreamedSceneAssetBundle) texture = bundle.LoadAsset<Texture2D>(entry.texture);
        }
        textures.Add(id, texture);
        return texture;
    }

    private static bool ValidColor(Color tint) =>
        tint.r >= 0 && tint.r <= 1 && tint.g >= 0 && tint.g <= 1 &&
        tint.b >= 0 && tint.b <= 1 && tint.a >= 0 && tint.a <= 1;

    private static RenderTexture Composite(Texture2D main, Material material, List<Object> owned)
    {
        var scale = Mathf.Min(1f, (float)MaxOutputDimension / Mathf.Max(main.width, main.height));
        var result = new RenderTexture(Mathf.Max(1, Mathf.RoundToInt(main.width * scale)),
            Mathf.Max(1, Mathf.RoundToInt(main.height * scale)), 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB)
        {
            useMipMap = true, autoGenerateMips = true, name = main.name + " (preview color)",
            filterMode = main.filterMode, anisoLevel = main.anisoLevel,
            wrapModeU = main.wrapModeU, wrapModeV = main.wrapModeV,
        };
        owned.Add(result);
        var previous = RenderTexture.active;
        var srgb = GL.sRGBWrite;
        try
        {
            if (!result.Create()) return null;
            GL.sRGBWrite = true;
            Graphics.Blit(main, result, material, 0);
        }
        finally
        {
            GL.sRGBWrite = srgb;
            RenderTexture.active = previous;
        }
        return result;
    }
}
