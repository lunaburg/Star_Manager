using System;
using System.Collections.Generic;
using UnityEngine;

namespace StarManager.Unity6Preview
{
    internal static class PreviewMaterials
    {
        public static Material StandardFallback(Material source, Shader shader)
        {
            var material = new Material(shader) { name = "Preview approximation: " + source.name };
            foreach (var property in new[] { "_MainTex", "_BaseMap", "_BaseColorMap" })
            {
                if (!source.HasProperty(property) || !source.GetTexture(property)) continue;
                material.mainTexture = source.GetTexture(property);
                material.mainTextureScale = source.GetTextureScale(property);
                material.mainTextureOffset = source.GetTextureOffset(property);
                break;
            }
            if (source.HasProperty("_Color")) material.color = source.GetColor("_Color");
            else if (source.HasProperty("_BaseColor")) material.color = source.GetColor("_BaseColor");
            return material;
        }
    }

    // The Assembly-CSharp bridge can reference this asmdef, while the preview need not reference default assemblies.
    public static class PreviewCompatibility
    {
        public static Action<GameObject, PreviewRequest, PreviewReport, IReadOnlyList<AssetBundle>, List<UnityEngine.Object>> Apply;
    }
}
