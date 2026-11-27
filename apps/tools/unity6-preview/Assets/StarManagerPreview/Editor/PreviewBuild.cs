using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;

namespace StarManager.Unity6Preview.Editor
{
    public static class PreviewBuild
    {
        private const string ScenePath = "Assets/Generated/Preview.unity";
        private const string PrefabPath = "Assets/Generated/PreviewSmoke.prefab";

        [MenuItem("Tools/Star Manager Preview/Configure Built-in + D3D11")]
        public static void Configure()
        {
            if (!Application.unityVersion.StartsWith("6000.", StringComparison.Ordinal))
                throw new InvalidOperationException("Open this project with a Unity 6 (6000.x) editor.");
            if (GraphicsSettings.currentRenderPipeline != null || GraphicsSettings.defaultRenderPipeline != null)
                throw new InvalidOperationException("The preview project requires the Built-in Render Pipeline.");
            PlayerSettings.SetUseDefaultGraphicsAPIs(BuildTarget.StandaloneWindows64, false);
            PlayerSettings.SetGraphicsAPIs(BuildTarget.StandaloneWindows64, new[] { GraphicsDeviceType.Direct3D11 });
            PlayerSettings.SetScriptingBackend(NamedBuildTarget.Standalone, ScriptingImplementation.Mono2x);
            PlayerSettings.companyName = "StarManager";
            PlayerSettings.productName = "Star Manager Unity 6 Preview";
            PlayerSettings.bundleVersion = "0.1.0";
            PlayerSettings.colorSpace = ColorSpace.Linear;
            PlayerSettings.runInBackground = true;
            PlayerSettings.resizableWindow = true;
            PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
            PlayerSettings.defaultScreenWidth = 1280;
            PlayerSettings.defaultScreenHeight = 800;
            var settings = new SerializedObject(AssetDatabase.LoadAllAssetsAtPath("ProjectSettings/ProjectSettings.asset")[0]);
            var input = settings.FindProperty("activeInputHandler");
            if (input == null) throw new InvalidOperationException("Could not configure legacy Input Manager.");
            input.intValue = 0;
            settings.ApplyModifiedPropertiesWithoutUndo();
            Directory.CreateDirectory("Assets/Resources");
            Directory.CreateDirectory("Assets/Generated");
            AssetDatabase.Refresh();
            var standard = Shader.Find("Standard");
            if (!standard) throw new InvalidOperationException("Built-in Standard shader was not found.");
            var fixtureMaterial = AssetDatabase.LoadAssetAtPath<Material>("Assets/Resources/PreviewStandard.mat");
            if (!fixtureMaterial) AssetDatabase.CreateAsset(new Material(standard), "Assets/Resources/PreviewStandard.mat");
            else if (fixtureMaterial.shader != standard)
            {
                fixtureMaterial.shader = standard;
                EditorUtility.SetDirty(fixtureMaterial);
            }
            if (!File.Exists(ScenePath))
            {
                var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                if (!EditorSceneManager.SaveScene(scene, ScenePath)) throw new IOException("Could not save preview scene.");
            }
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };
            AssetDatabase.SaveAssets();
            Debug.Log("Preview configured: Unity " + Application.unityVersion + ", Windows x64, Built-in, D3D11, Mono.");
        }

        [MenuItem("Tools/Star Manager Preview/Build Windows x64")]
        public static void BuildWindows64()
        {
            Configure();
            if (!BuildPipeline.IsBuildTargetSupported(BuildTargetGroup.Standalone, BuildTarget.StandaloneWindows64))
                throw new InvalidOperationException("This Unity 6 editor does not support Windows Player builds. Install a Windows-capable Unity 6 editor.");
            var output = Argument("-previewOutput");
            if (string.IsNullOrEmpty(output)) output = Path.GetFullPath(Path.Combine(Application.dataPath, "../../../build/unity6-preview-builtin"));
            output = Path.GetFullPath(output);
            if (output.StartsWith(Application.dataPath + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) || output == Application.dataPath)
                throw new InvalidOperationException("Build output must be outside Assets.");
            Directory.CreateDirectory(output);
            var executable = Path.Combine(output, "StarManager.Unity6Preview.exe");
            var build = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { ScenePath }, locationPathName = executable,
                target = BuildTarget.StandaloneWindows64, options = BuildOptions.StrictMode
            });
            if (build.summary.result != BuildResult.Succeeded)
                throw new InvalidOperationException("Player build failed: " + build.summary.result + "; errors=" + build.summary.totalErrors);
            var fixture = "";
            if (Array.IndexOf(Environment.GetCommandLineArgs(), "-previewSmokeFixture") >= 0) fixture = BuildFixture(output);
            File.WriteAllText(Path.Combine(output, "build-info.json"), JsonUtility.ToJson(new BuildInfo
            {
                unityVersion = Application.unityVersion,
                executable = executable,
                smokeBundle = fixture,
                bytes = build.summary.totalSize,
                seconds = build.summary.totalTime.TotalSeconds
            }, true));
        }

        private static string BuildFixture(string output)
        {
            var root = new GameObject("PreviewSmoke");
            try
            {
                var material = AssetDatabase.LoadAssetAtPath<Material>("Assets/Resources/PreviewStandard.mat");
                var cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
                cube.transform.SetParent(root.transform, false);
                cube.transform.localScale = new Vector3(0.8f, 1.5f, 0.5f);
                cube.GetComponent<Renderer>().sharedMaterial = material;
                var sphere = GameObject.CreatePrimitive(PrimitiveType.Sphere);
                sphere.transform.SetParent(root.transform, false);
                sphere.transform.localPosition = new Vector3(0, 1.15f, 0);
                sphere.transform.localScale = Vector3.one * 0.65f;
                sphere.GetComponent<Renderer>().sharedMaterial = material;
                // HS2 prefabs can retain empty renderers with character-sized culling bounds.
                // They must not push the visible geometry out of the preview framing.
                var empty = new GameObject("Empty renderer with oversized culling bounds");
                empty.transform.SetParent(root.transform, false);
                empty.AddComponent<SkinnedMeshRenderer>().localBounds = new Bounds(Vector3.one * 100, Vector3.one * 200);
                PrefabUtility.SaveAsPrefabAsset(root, PrefabPath);
            }
            finally { UnityEngine.Object.DestroyImmediate(root); }
            var directory = Path.Combine(output, "fixtures");
            Directory.CreateDirectory(directory);
            var manifest = BuildPipeline.BuildAssetBundles(directory, new[]
            {
                new AssetBundleBuild { assetBundleName = "preview-smoke.unity3d", assetNames = new[] { PrefabPath } }
            }, BuildAssetBundleOptions.ChunkBasedCompression, BuildTarget.StandaloneWindows64);
            if (!manifest) throw new InvalidOperationException("Smoke AssetBundle build failed.");
            return Path.Combine(directory, "preview-smoke.unity3d");
        }

        private static string Argument(string key)
        {
            var args = Environment.GetCommandLineArgs();
            var index = Array.IndexOf(args, key);
            return index >= 0 && index + 1 < args.Length ? args[index + 1] : "";
        }

        [Serializable]
        private sealed class BuildInfo
        {
            public string unityVersion;
            public string target = "StandaloneWindows64";
            public string pipeline = "Built-in";
            public string graphicsApi = "Direct3D11";
            public string scriptingBackend = "Mono";
            public bool embeddedDeferredLoad = true;
            public bool embeddedReusable = true;
            public string executable;
            public string smokeBundle;
            public ulong bytes;
            public double seconds;
        }
    }
}
