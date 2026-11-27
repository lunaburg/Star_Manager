using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;

namespace StarManager.Unity6Preview
{
    internal static class ModelInspection
    {
        public static Bounds Measure(GameObject model, Transform excluded = null)
        {
            var renderers = model.GetComponentsInChildren<Renderer>().Where(r =>
                r.enabled && GeometryMesh(r) && (!excluded || !r.transform.IsChildOf(excluded))).ToArray();
            if (renderers.Length == 0) throw new InvalidOperationException("Selected object has no active renderers.");
            var bounds = GeometryBounds(renderers[0]);
            foreach (var renderer in renderers.Skip(1)) bounds.Encapsulate(GeometryBounds(renderer));
            if (float.IsNaN(bounds.size.sqrMagnitude) || float.IsInfinity(bounds.size.sqrMagnitude))
                throw new InvalidOperationException("Model bounds contain invalid numbers.");
            return bounds;
        }

        public static Bounds MeasureProjection(GameObject model, Quaternion rotation)
        {
            var worldToView = Matrix4x4.Rotate(Quaternion.Inverse(rotation));
            var min = Vector3.positiveInfinity;
            var max = Vector3.negativeInfinity;
            void IncludeVertices(Mesh mesh, Transform owner)
            {
                var transform = worldToView * owner.localToWorldMatrix;
                foreach (var vertex in mesh.vertices)
                {
                    var point = transform.MultiplyPoint3x4(vertex);
                    min = Vector3.Min(min, point);
                    max = Vector3.Max(max, point);
                }
            }
            foreach (var filter in model.GetComponentsInChildren<MeshFilter>())
                if (filter.sharedMesh && filter.TryGetComponent<MeshRenderer>(out var renderer) && renderer.enabled)
                    IncludeVertices(filter.sharedMesh, filter.transform);

            var skins = model.GetComponentsInChildren<SkinnedMeshRenderer>();
            if (skins.Length > 0)
            {
                var baked = new Mesh();
                try
                {
                    foreach (var skin in skins)
                    {
                        if (!skin.enabled || !skin.sharedMesh || skin.forceRenderingOff) continue;
                        skin.BakeMesh(baked, useScale: false);
                        IncludeVertices(baked, skin.transform);
                    }
                }
                finally { UnityEngine.Object.Destroy(baked); }
            }
            var bounds = new Bounds();
            bounds.SetMinMax(min, max);
            if (!float.IsFinite(bounds.size.sqrMagnitude))
                throw new InvalidOperationException("Pose projection has no finite geometry.");
            return bounds;
        }

        private static Mesh GeometryMesh(Renderer renderer)
        {
            var skin = renderer as SkinnedMeshRenderer;
            if (skin) return skin.sharedMesh;
            var filter = renderer.GetComponent<MeshFilter>();
            return filter ? filter.sharedMesh : null;
        }

        private static Bounds GeometryBounds(Renderer renderer)
        {
            var skin = renderer as SkinnedMeshRenderer;
            if (!skin || !skin.sharedMesh) return renderer.bounds;
            // Game-authored culling bounds can cover the whole character or animation range.
            // Frame the actual current skin pose without modifying the loaded bundle.
            var baked = new Mesh();
            try
            {
                skin.BakeMesh(baked, useScale: true);
                var vertices = baked.vertices;
                if (vertices.Length == 0) return renderer.bounds;
                var bounds = new Bounds(skin.transform.TransformPoint(vertices[0]), Vector3.zero);
                for (var i = 1; i < vertices.Length; i++) bounds.Encapsulate(skin.transform.TransformPoint(vertices[i]));
                return bounds;
            }
            finally { UnityEngine.Object.Destroy(baked); }
        }

        public static void FillReport(GameObject model, PreviewReport report)
        {
            var renderers = model.GetComponentsInChildren<Renderer>(true);
            report.rendererCount = renderers.Length;
            report.drawableRendererCount = renderers.Count(r => r.enabled && r.gameObject.activeInHierarchy && GeometryMesh(r));
            report.triangleCount = 0;
            foreach (var renderer in renderers)
            {
                var skinned = renderer as SkinnedMeshRenderer;
                var filter = renderer.GetComponent<MeshFilter>();
                var mesh = skinned ? skinned.sharedMesh : filter ? filter.sharedMesh : null;
                if (!mesh) continue;
                for (var i = 0; i < mesh.subMeshCount; i++)
                    if (mesh.GetTopology(i) == MeshTopology.Triangles)
                        report.triangleCount += (long)mesh.GetIndexCount(i) / 3;
            }
            report.materials = renderers.SelectMany(r => r.sharedMaterials).Where(m => m).Distinct()
                .Select(m => new MaterialReport
                {
                    name = m.name,
                    shader = m.shader ? m.shader.name : "<missing>",
                    supported = m.shader && m.shader.isSupported,
                    renderQueue = m.renderQueue
                }).ToArray();
        }

    }
}
