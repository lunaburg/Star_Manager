using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace StarManager.Unity6Preview
{
    [Serializable]
    public sealed class PreviewRequest
    {
        internal static string MannequinHairPrefabPath =>
            Path.Combine(Application.streamingAssetsPath, "pickle-hair-46", "data_prefab_000.unity3d");
        internal static string MannequinHairTexturePath =>
            Path.Combine(Application.streamingAssetsPath, "pickle-hair-46", "data_texture_000.unity3d");

        public int schemaVersion = 1;
        public string bundlePath = "";
        public string mainBundleReuseKey = "";
        public string assetName = "";
        public string[] dependencies = Array.Empty<string>();
        public string screenshotPath = "";
        public string reportPath = "";
        public bool useFallbackMaterials;
        public bool quitAfterCapture;
        public Hs2MaterialContext hs2;
        public int clothingKind;
        public PreviewHeelPose heelPose;
        public int hairKind;
        public int hairWeights;
        public bool femalePose;
        public string poseState = "";
        public string mannequinFaceBundle = "";
        public string mannequinBodyBundle = "";
        public string mannequinHairShaderBundle = "";
        public string pipeName = "";
        public int parentProcessId;
        private string sourceRequestPath = "";

        public static PreviewRequest FromArguments(string[] args)
        {
            var request = new PreviewRequest();
            var baseDirectory = Directory.GetCurrentDirectory();
            for (var i = 1; i < args.Length; i++)
            {
                if (args[i] != "--request") continue;
                var path = Path.GetFullPath(NextValue(args, ref i));
                request = JsonUtility.FromJson<PreviewRequest>(File.ReadAllText(path));
                if (request == null || request.schemaVersion != 1)
                    throw new ArgumentException("Request schemaVersion must be 1.");
                baseDirectory = Path.GetDirectoryName(path);
                request.sourceRequestPath = path;
                request.NormalizePaths(baseDirectory);
            }

            var dependencies = new List<string>(request.dependencies ?? Array.Empty<string>());
            for (var i = 1; i < args.Length; i++)
            {
                switch (args[i])
                {
                    case "--request": NextValue(args, ref i); break;
                    case "--ipc-pipe": request.pipeName = NextValue(args, ref i); break;
                    case "--parent-pid": request.parentProcessId = int.Parse(NextValue(args, ref i)); break;
                    case "--bundle": request.bundlePath = Path.GetFullPath(NextValue(args, ref i)); break;
                    case "--asset": request.assetName = NextValue(args, ref i); break;
                    case "--dependency": dependencies.Add(Path.GetFullPath(NextValue(args, ref i))); break;
                    case "--screenshot": request.screenshotPath = Path.GetFullPath(NextValue(args, ref i)); break;
                    case "--report": request.reportPath = Path.GetFullPath(NextValue(args, ref i)); break;
                    case "--fallback-materials": request.useFallbackMaterials = true; break;
                    case "--quit-after-capture": request.quitAfterCapture = true; break;
                    default:
                        // Unity's own single-dash Player/Editor arguments pass through unchanged.
                        if (args[i].StartsWith("--", StringComparison.Ordinal))
                            throw new ArgumentException("Unknown preview option: " + args[i]);
                        break;
                }
            }
            request.dependencies = dependencies.ToArray();
            request.NormalizePaths(baseDirectory);
            request.ValidateOutputPaths();
            if (request.quitAfterCapture && (string.IsNullOrEmpty(request.screenshotPath) || string.IsNullOrEmpty(request.bundlePath)))
                throw new ArgumentException("--quit-after-capture requires a bundle and screenshot path.");
            return request;
        }

        public void ValidateOutputPaths()
        {
            EnsureOutputIsNotSource(reportPath);
            EnsureOutputIsNotSource(screenshotPath);
            if (!string.IsNullOrEmpty(reportPath) && !string.IsNullOrEmpty(screenshotPath) && SamePath(reportPath, screenshotPath))
                throw new ArgumentException("Report and screenshot must have different output paths.");
        }

        public void EnsureOutputIsNotSource(string path)
        {
            if (string.IsNullOrEmpty(path)) return;
            var sources = new List<string> { bundlePath, sourceRequestPath, hs2?.clothesCompositorPath, mannequinFaceBundle, mannequinBodyBundle };
            if (dependencies != null) sources.AddRange(dependencies);
            if (!string.IsNullOrEmpty(mannequinHairShaderBundle))
            {
                sources.Add(mannequinHairShaderBundle);
                sources.Add(MannequinHairPrefabPath);
                sources.Add(MannequinHairTexturePath);
            }
            if (hs2?.clothesPatterns != null)
                foreach (var pattern in hs2.clothesPatterns)
                    if (pattern != null) sources.Add(pattern.bundlePath);
            foreach (var source in sources)
                if (!string.IsNullOrEmpty(source) && SamePath(path, source))
                    throw new ArgumentException("Output must not overwrite an input resource or request: " + path);
        }

        private static bool SamePath(string left, string right)
        {
            return string.Equals(Path.GetFullPath(left), Path.GetFullPath(right), StringComparison.OrdinalIgnoreCase);
        }

        private static string NextValue(string[] args, ref int index)
        {
            if (index + 1 >= args.Length || args[index + 1].StartsWith("--", StringComparison.Ordinal))
                throw new ArgumentException("Missing value for " + args[index]);
            return args[++index];
        }

        private void NormalizePaths(string baseDirectory)
        {
            bundlePath = Resolve(baseDirectory, bundlePath);
            screenshotPath = Resolve(baseDirectory, screenshotPath);
            reportPath = Resolve(baseDirectory, reportPath);
            mannequinFaceBundle = Resolve(baseDirectory, mannequinFaceBundle);
            mannequinBodyBundle = Resolve(baseDirectory, mannequinBodyBundle);
            mannequinHairShaderBundle = Resolve(baseDirectory, mannequinHairShaderBundle);
            if (hs2 != null) hs2.clothesCompositorPath = Resolve(baseDirectory, hs2.clothesCompositorPath);
            if (hs2?.clothesPatterns != null)
                foreach (var pattern in hs2.clothesPatterns)
                    if (pattern != null) pattern.bundlePath = Resolve(baseDirectory, pattern.bundlePath);
            assetName = assetName ?? "";
            dependencies = dependencies ?? Array.Empty<string>();
            for (var i = 0; i < dependencies.Length; i++)
            {
                dependencies[i] = Resolve(baseDirectory, dependencies[i]);
                if (string.IsNullOrEmpty(dependencies[i])) throw new ArgumentException("Empty dependency path.");
            }
        }

        private static string Resolve(string baseDirectory, string path)
        {
            return string.IsNullOrWhiteSpace(path) ? "" : Path.GetFullPath(Path.Combine(baseDirectory, path));
        }
    }

    [Serializable]
    public sealed class PreviewHeelPose
    {
        public bool enabled;
        public float rootHeight;
        public HeelJointPose ankle;
        public HeelJointPose foot;
        public HeelJointPose toes;
    }

    [Serializable]
    public struct HeelJointPose
    {
        public bool fixedRotation;
        public Vector3 move;
        public Vector3 scale;
        public Vector3 roll;
        public Vector3 rollMin;
        public Vector3 rollMax;
    }

    [Serializable]
    public sealed class Hs2MaterialContext
    {
        public string clothesCompositorPath = "";
        public ClothesTextureGroup[] clothesTextures;
        public ClothesPattern[] clothesPatterns;
        public bool allowPrefabTextureFallback;
        public string hairTexture = "";
        public string hairShaderMaterial = "";
        public Color hairColor = new Color(0.12f, 0.08f, 0.06f, 1);
        public Color hairTopColor = new Color(0.12f, 0.08f, 0.06f, 1);
        public Color hairUnderColor = new Color(0.12f, 0.08f, 0.06f, 1);
        public Color hairSpecular = Color.white;
        public float hairMetallic;
        public float hairSmoothness = 0.3f;
    }

    [Serializable]
    public sealed class ClothesTextureGroup
    {
        public string mainTexture;
        public string maskTexture;
    }

    [Serializable]
    public sealed class ClothesPattern
    {
        public int id;
        public string bundlePath;
        public string texture;
    }

    [Serializable]
    public sealed class MaterialReport
    {
        public string name;
        public string shader;
        public bool supported;
        public int renderQueue;
        public string renderedShader;
        public bool renderedSupported;
        public string mode;
    }

    [Serializable]
    public sealed class PreviewReport
    {
        public int schemaVersion = 1;
        public string status = "starting";
        public string error = "";
        public string errorMessage = "";
        public string contentType = "prefab";
        public string poseClip = "";
        public int poseSkinnedRenderers;
        public string scenePath = "";
        public int sceneRootCount;
        public string unityVersion = Application.unityVersion;
        public string graphicsApi = SystemInfo.graphicsDeviceType.ToString();
        public string graphicsDevice = SystemInfo.graphicsDeviceName;
        public bool is64Bit = IntPtr.Size == 8;
        public string renderPipeline;
        public string bundlePath;
        public bool mainBundleReused;
        public string assetName;
        public string[] dependencies;
        public string[] assets = Array.Empty<string>();
        public string[] assetPaths = Array.Empty<string>();
        public int rendererCount;
        public int drawableRendererCount;
        public int frozenParticleSystems;
        public long triangleCount;
        public Vector3 modelBoundsCenter;
        public Vector3 modelBoundsSize;
        public float cameraYaw;
        public float cameraPitch;
        public bool cameraOrthographic;
        public Vector3 cameraPosition;
        public Vector3 cameraTarget;
        public bool fallbackMaterials;
        public string materialMode = "builtin-original";
        public string[] activeShaders = Array.Empty<string>();
        public string[] compatibilityComponents = Array.Empty<string>();
        public int compositedClothesGroups;
        public int[] compositedClothesPatternIds = Array.Empty<int>();
        public bool hairParametersApplied;
        public int mannequinFittedRenderers;
        public int mannequinAdditionalBoneRoots;
        public int clothingKind;
        public int hairKind;
        public int mannequinSkinWeights;
        public bool mannequinHeelPoseApplied;
        public string[] mannequinSkinShaders = Array.Empty<string>();
        public bool mannequinAvailable;
        public bool mannequinVisible;
        public int mannequinHiddenHairParts;
        public string mannequinHairAsset = "";
        public bool mannequinHairCacheHit;
        public int mannequinVisibleOutfitParts;
        public string[] materialWarnings = Array.Empty<string>();
        public MaterialReport[] materials = Array.Empty<MaterialReport>();
        public MaterialReport[] sourceMaterials = Array.Empty<MaterialReport>();
        public string screenshotPath = "";
        public string[] messages = Array.Empty<string>();
    }
}
