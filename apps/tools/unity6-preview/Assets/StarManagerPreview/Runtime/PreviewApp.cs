using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.SceneManagement;
using HS2Next;
using Object = UnityEngine.Object;

namespace StarManager.Unity6Preview
{
    public sealed partial class PreviewApp : MonoBehaviour
    {
        private static readonly Color LightBackgroundColor = new Color32(222, 223, 228, 255);
        private const float KeyLightIntensity = 1.05f;
        private const float FillLightIntensity = 0.65f;
        private const float MannequinLightScale = 0.70f;
        private const int ClothingLightingLayer = 28;
        private const float RimLightIntensity = 0.42f;
        private const float StudioReflectionIntensity = 0.55f;
        private const float VerticalFieldOfViewDegrees = 35f;
        private PreviewRequest request = new PreviewRequest();
        private PreviewReport report;
        private readonly List<AssetBundle> bundles = new List<AssetBundle>();
        private readonly List<string> dependencyPaths = new List<string>();
        private readonly Queue<string> messages = new Queue<string>();
        private readonly Dictionary<Renderer, Material[]> originalMaterials = new Dictionary<Renderer, Material[]>();
        private readonly List<Material> fallbackMaterials = new List<Material>();
        private readonly List<Object> compatibilityAssets = new List<Object>();
        private readonly ClothingMannequin mannequin = new();
        private readonly List<Object> mannequinHairMaterials = new List<Object>();
        private GameObject mannequinHairTemplateRoot;
        private GameObject mannequinHairTemplate;
        private FileInfo mannequinHairShader;
        private const float BundleIdleSeconds = 10;
        private AssetBundle mainBundle;
        private AssetBundle recentClothingBundle;
        private string recentClothingBundleKey;
        private float clothingBundleIdleDeadline;
        private GameObject[] prefabs = Array.Empty<GameObject>();
        private GameObject model;
        private Scene loadedMapScene;
        private Camera previewCamera;
        private Light keyLight;
        private Light fillLight;
        private Light clothingFillLight;
        private Light rimLight;
        private Cubemap studioEnvironment;
        private Texture previousReflection;
        private DefaultReflectionMode previousReflectionMode;
        private float previousReflectionIntensity;
        private bool studioLighting;
        private Light faceKeyLight;
        private Light faceFillLight;
        private Light bodyKeyLight;
        private Light bodyFillLight;
        private Light skinFillLight;
        private Light bodySkinFillLight;
        private GUIStyle titleStyle;
        private Vector2 sidebarScroll;
        private string bundleInput = "";
        private string assetInput = "";
        private string status = "Choose a local AssetBundle to begin.";
        private bool busy;
        private bool fallback;
        private bool lightBackground;
        private Vector3 target;
        private Vector3 previousMouse;
        private float yaw = 25;
        private float pitch = 12;
        private float distance = 3;
        private float radius = 1;
        private Bounds garmentFrame;
        private Bounds mannequinFrame;
        private Bounds poseFrame;
        private float poseDefaultDistance;
        private const float PoseViewportFill = 0.94f;
        private bool IsFemalePose => report?.contentType == "female-pose";
        private bool IsClothingPreview => report?.contentType == "prefab" && IsClothing(request);
        private static bool IsClothing(PreviewRequest next) => next.clothingKind is >= 240 and <= 247;

        private static string ClothingBundleKey(PreviewRequest next) =>
            IsClothing(next) && !string.IsNullOrEmpty(next.pipeName) && next.dependencies.Length == 0
                ? next.mainBundleReuseKey : "";
        private bool IsClothingMannequinVisible => IsClothingPreview && mannequin.Visible;
        private bool IsUpperClothingMannequinVisible => IsClothingMannequinVisible && request.clothingKind is 240 or 242;
        private bool IsHairPreview => report?.contentType == "prefab" && !IsClothing(request) && (request.hairKind is >= 300 and <= 303 ||
            report.compatibilityComponents.Contains("AIChara.CmpHair"));
        private bool draggingViewport;
        private float PanelWidth => Mathf.Clamp(Screen.width * 0.29f, 290, 420);

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        private static void Bootstrap()
        {
            new GameObject("Star Manager Preview").AddComponent<PreviewApp>();
        }

        private void Awake()
        {
            Application.logMessageReceived += OnLog;
            Application.runInBackground = true;
            Application.targetFrameRate = 60;
#if UNITY_6000_6_OR_NEWER
            foreach (var camera in FindObjectsByType<Camera>()) camera.enabled = false;
            foreach (var light in FindObjectsByType<Light>()) light.enabled = false;
#elif UNITY_6000_0_OR_NEWER
            foreach (var camera in FindObjectsByType<Camera>(FindObjectsSortMode.None)) camera.enabled = false;
            foreach (var light in FindObjectsByType<Light>(FindObjectsSortMode.None)) light.enabled = false;
#else
            foreach (var camera in FindObjectsOfType<Camera>()) camera.enabled = false;
            foreach (var light in FindObjectsOfType<Light>()) light.enabled = false;
#endif
            previewCamera = new GameObject("Preview Camera").AddComponent<Camera>();
            previewCamera.fieldOfView = VerticalFieldOfViewDegrees;
            previewCamera.gateFit = Camera.GateFitMode.Vertical;
            previewCamera.focalLength = Camera.FieldOfViewToFocalLength(VerticalFieldOfViewDegrees, previewCamera.sensorSize.y);
            previewCamera.clearFlags = CameraClearFlags.SolidColor;
            previewCamera.backgroundColor = new Color(0.12f, 0.14f, 0.18f);
            previewCamera.allowHDR = false;
            keyLight = AddLight("Key", new Vector3(35, -35, 0), KeyLightIntensity, Color.white);
            fillLight = AddLight("Fill", new Vector3(15, 35, 0), FillLightIntensity, new Color(0.82f, 0.89f, 1));
            clothingFillLight = AddLight("Clothing fill", new Vector3(12, 22, 0), 0.30f, Color.white);
            clothingFillLight.cullingMask = 1 << ClothingLightingLayer;
            clothingFillLight.renderMode = LightRenderMode.ForcePixel;
            clothingFillLight.enabled = false;
            rimLight = AddLight("Rim", new Vector3(27, 140, 0), RimLightIntensity, new Color(0.96f, 0.98f, 1f));
            rimLight.renderMode = LightRenderMode.ForcePixel;
            rimLight.cullingMask &= ~(1 << ClothingMannequin.LightingLayer);
            rimLight.enabled = false;
            var mannequinKeyColor = new Color(1, 0.96f, 0.92f);
            var mannequinFillColor = new Color(0.96f, 0.98f, 1);
            faceKeyLight = AddMannequinSpot("Mannequin face key", mannequinKeyColor, 2.35f, 42);
            faceFillLight = AddMannequinSpot("Mannequin face fill", mannequinFillColor, 1.4f, 47);
            bodyKeyLight = AddMannequinSpot("Mannequin body key", mannequinKeyColor, 1.25f, 72);
            bodyFillLight = AddMannequinSpot("Mannequin body fill", mannequinFillColor, 0.72f, 76);
            skinFillLight = AddLight("Mannequin skin fill", new Vector3(18, 12, 0), 0.48f, new Color(1, 0.97f, 0.94f));
            skinFillLight.cullingMask = ClothingMannequin.LightingMask;
            skinFillLight.renderMode = LightRenderMode.ForcePixel;
            skinFillLight.enabled = false;
            bodySkinFillLight = AddMannequinSpot("Mannequin body skin fill", new Color(1f, 0.99f, 0.98f), 1.42f, 50f);
            bodySkinFillLight.cullingMask = 1 << ClothingMannequin.BodySkinLayer;
            RenderSettings.ambientMode = AmbientMode.Flat;
            RenderSettings.ambientLight = new Color(0.48f, 0.48f, 0.48f);
            try
            {
                request = PreviewRequest.FromArguments(Environment.GetCommandLineArgs());
                bundleInput = request.bundlePath;
                assetInput = request.assetName;
                dependencyPaths.AddRange(request.dependencies);
                if (!string.IsNullOrEmpty(request.pipeName)) StartEmbeddedServer();
                if (!string.IsNullOrEmpty(request.bundlePath)) StartCoroutine(LoadGuarded(request));
            }
            catch (Exception error)
            {
                ShowError(error);
                if (!Application.isEditor) Application.Quit(2);
            }
        }

        private Light AddLight(string name, Vector3 rotation, float intensity, Color color)
        {
            var light = new GameObject(name).AddComponent<Light>();
            light.type = LightType.Directional;
            light.intensity = intensity;
            light.color = color;
            // Keep the light direction relative to the viewer during orbit.
            light.transform.SetParent(previewCamera.transform, false);
            light.transform.localRotation = Quaternion.Euler(rotation);
            return light;
        }

        private Light AddMannequinSpot(string name, Color color, float intensity, float angle)
        {
            var light = new GameObject(name).AddComponent<Light>();
            light.transform.SetParent(previewCamera.transform, false);
            light.type = LightType.Spot;
            light.renderMode = LightRenderMode.ForcePixel;
            light.cullingMask = ClothingMannequin.LightingMask;
            light.color = color;
            light.intensity = intensity;
            light.spotAngle = angle;
            light.innerSpotAngle = angle * 0.65f;
            light.enabled = false;
            return light;
        }

        private IEnumerator LoadGuarded(PreviewRequest next)
        {
            next.ValidateOutputPaths();
            if (!string.IsNullOrEmpty(next.pipeName) && IsClothing(next)) BeginEmbeddedClothingLoad();
            busy = true;
            request = next;
            report = new PreviewReport
            {
                bundlePath = next.bundlePath,
                assetName = next.assetName,
                dependencies = next.dependencies,
                renderPipeline = GraphicsSettings.currentRenderPipeline == null ? "Built-in" : "Unsupported"
            };
            var routine = LoadRoutine(next);
            var succeeded = true;
            while (true)
            {
                object instruction;
                try
                {
                    if (!routine.MoveNext()) break;
                    instruction = routine.Current;
                }
                catch (Exception error)
                {
                    succeeded = false;
                    ShowError(error);
                    break;
                }
                yield return instruction;
            }
            if (!succeeded)
            {
                ClearModel();
                var unloading = BeginUnloadMapScene();
                if (unloading != null) yield return unloading;
                ClearLoadedAssets();
                ReleaseRecentClothingBundle();
                EndEmbeddedClothingLoad();
                busy = false;
                if (request.quitAfterCapture) Application.Quit(2);
                yield break;
            }
            var reuseKey = ClothingBundleKey(next);
            if (IsClothingPreview && !string.IsNullOrEmpty(reuseKey))
            {
                recentClothingBundle = mainBundle;
                recentClothingBundleKey = reuseKey;
            }
            if (!string.IsNullOrEmpty(next.pipeName) && report.contentType == "prefab" && model.GetComponentInChildren<SkinnedMeshRenderer>())
                yield return null;
            if (!string.IsNullOrEmpty(next.screenshotPath))
            {
                // Render once after instantiation/bone bounds have settled.
                yield return null;
                try { Capture(next.screenshotPath); }
                catch (Exception error)
                {
                    EndEmbeddedClothingLoad();
                    busy = false;
                    ShowError(error);
                    if (next.quitAfterCapture) Application.Quit(2);
                    yield break;
                }
                if (next.quitAfterCapture) Application.Quit(0);
            }
            busy = false;
        }

        private IEnumerator LoadRoutine(PreviewRequest next)
        {
            if (!File.Exists(next.bundlePath)) throw new FileNotFoundException("AssetBundle not found.", next.bundlePath);
            if (report.renderPipeline != "Built-in") throw new InvalidOperationException("This preview requires the Built-in Render Pipeline.");
            if (!Application.isEditor && (!report.is64Bit || SystemInfo.graphicsDeviceType != GraphicsDeviceType.Direct3D11))
                throw new InvalidOperationException("This preview requires Windows x64 / D3D11. Launch with -force-d3d11.");
            ClearModel();
            var previousScene = BeginUnloadMapScene();
            if (previousScene != null) yield return previousScene;
            ClearLoadedAssets();
            yield return null;
            var reuseKey = ClothingBundleKey(next);
            if (string.IsNullOrEmpty(reuseKey) || !string.Equals(recentClothingBundleKey, reuseKey, StringComparison.Ordinal))
                ReleaseRecentClothingBundle();
            var unique = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { Path.GetFullPath(next.bundlePath) };
            foreach (var dependency in next.dependencies ?? Array.Empty<string>())
            {
                var path = Path.GetFullPath(dependency);
                if (!unique.Add(path)) continue;
                if (!File.Exists(path)) throw new FileNotFoundException("Dependency not found.", path);
                SetStatus("Loading dependency: " + Path.GetFileName(path), "loading-dependency");
                var operation = AssetBundle.LoadFromFileAsync(path);
                yield return operation;
                if (!operation.assetBundle) throw new InvalidOperationException("Could not load dependency: " + path + ". See native Unity messages.");
                bundles.Add(operation.assetBundle);
            }
            SetStatus("Loading main AssetBundle...", "loading-bundle");
            if (recentClothingBundle)
            {
                mainBundle = recentClothingBundle;
                report.mainBundleReused = true;
            }
            else
            {
                var load = AssetBundle.LoadFromFileAsync(next.bundlePath);
                yield return load;
                mainBundle = load.assetBundle;
            }
            if (!mainBundle) throw new InvalidOperationException("Unity could not read this AssetBundle. See native Unity messages.");
            bundles.Add(mainBundle);
            if (next.femalePose)
            {
                report.contentType = "female-pose";
                SetStatus("Loading female pose...", "loading-selected-asset");
                var loadController = mainBundle.LoadAssetAsync<RuntimeAnimatorController>(next.assetName);
                yield return loadController;
                if (!(loadController.asset is RuntimeAnimatorController controller))
                    throw new InvalidOperationException("找不到女性姿势控制器：" + next.assetName);
                model = new GameObject("Female Pose Preview");
                mannequin.FitPose(model, controller, next, report, compatibilityAssets);
                PrepareLoadedModel(controller.name, next.useFallbackMaterials);
                yield break;
            }
            if (mainBundle.isStreamedSceneAssetBundle)
            {
                report.contentType = "scene";
                report.assetPaths = mainBundle.GetAllScenePaths();
                report.assets = report.assetPaths.Select(Path.GetFileNameWithoutExtension).ToArray();
                var scenePath = SelectScenePath(report.assetPaths, next.assetName);
                report.scenePath = scenePath;
                SetStatus("Loading map scene...", "loading-scene");
                var sceneLoad = SceneManager.LoadSceneAsync(scenePath, LoadSceneMode.Additive);
                if (sceneLoad == null) throw new InvalidOperationException("Could not start loading the selected map scene.");
                yield return sceneLoad;
                loadedMapScene = SceneManager.GetSceneByPath(scenePath);
                if (!loadedMapScene.IsValid() || !loadedMapScene.isLoaded)
                    throw new InvalidOperationException("The map scene did not finish loading.");
                var roots = loadedMapScene.GetRootGameObjects();
                report.sceneRootCount = roots.Length;
                model = new GameObject("Preview Map");
                SceneManager.MoveGameObjectToScene(model, loadedMapScene);
                foreach (var root in roots)
                {
                    MaterialCopies.Capture(root);
                    // Keep scene instances, static batching, lightmap indices and world transforms.
                    root.transform.SetParent(model.transform, true);
                }
                foreach (var listener in model.GetComponentsInChildren<AudioListener>(true)) listener.enabled = false;
                foreach (var audio in model.GetComponentsInChildren<AudioSource>(true)) { audio.Stop(); audio.enabled = false; }
                foreach (var script in model.GetComponentsInChildren<MonoBehaviour>(true)) if (script) script.enabled = false;
                PrepareLoadedModel(Path.GetFileNameWithoutExtension(scenePath), next.useFallbackMaterials);
                yield break;
            }
            report.assetPaths = mainBundle.GetAllAssetNames();
            var assetPath = string.IsNullOrEmpty(next.pipeName) ? null : FindUniquePrefabPath(report.assetPaths, next.assetName);
            if (assetPath != null)
            {
                SetStatus("Loading selected GameObject...", "loading-selected-asset");
                var loadSelected = mainBundle.LoadAssetAsync<GameObject>(assetPath);
                yield return loadSelected;
                if (loadSelected.asset is GameObject prefab &&
                    (next.assetName.Contains('/') || next.assetName.Contains('\\') ||
                        string.Equals(prefab.name, Path.GetFileNameWithoutExtension(next.assetName), StringComparison.OrdinalIgnoreCase)))
                {
                    MaterialCopies.Capture(prefab);
                    report.assets = new[] { prefab.name };
                    SelectPrefab(prefab, next.useFallbackMaterials);
                    yield break;
                }
            }
            SetStatus("Reading GameObject assets...", "loading-assets");
            var assets = mainBundle.LoadAllAssetsAsync<GameObject>();
            yield return assets;
            prefabs = assets.allAssets.OfType<GameObject>().OrderBy(p => p.name, StringComparer.OrdinalIgnoreCase).ToArray();
            foreach (var prefab in prefabs) MaterialCopies.Capture(prefab);
            report.assets = prefabs.Select(p => p.name).ToArray();
            GameObject selected;
            if (string.IsNullOrEmpty(next.assetName))
                selected = prefabs.FirstOrDefault(p => p.GetComponentInChildren<Renderer>(true));
            else
            {
                var matches = prefabs.Where(p => string.Equals(p.name, next.assetName, StringComparison.OrdinalIgnoreCase)).ToArray();
                if (matches.Length > 1) throw new InvalidOperationException("Ambiguous GameObject name. Use its complete AssetBundle asset path.");
                selected = matches.SingleOrDefault();
                if (!selected)
                {
                    var asset = mainBundle.LoadAssetAsync<GameObject>(next.assetName);
                    yield return asset;
                    selected = asset.asset as GameObject;
                }
            }
            if (!selected) throw new InvalidOperationException("Requested GameObject was not found, or this bundle contains no prefab. Scene bundles require a separate scene loader.");
            SelectPrefab(selected, next.useFallbackMaterials);
        }

        private static string FindUniquePrefabPath(string[] paths, string requested)
        {
            if (string.IsNullOrEmpty(requested)) return null;
            requested = requested.Replace('\\', '/');
            var qualified = requested.Contains('/');
            string match = null;
            foreach (var path in paths)
            {
                var name = Path.GetFileName(path);
                var matchesPath = string.Equals(path, requested, StringComparison.OrdinalIgnoreCase);
                var matchesName = !qualified && (string.Equals(name, requested, StringComparison.OrdinalIgnoreCase) ||
                    (name.EndsWith(".prefab", StringComparison.OrdinalIgnoreCase) &&
                        string.Equals(Path.GetFileNameWithoutExtension(name), requested, StringComparison.OrdinalIgnoreCase)));
                if (!matchesPath && !matchesName) continue;
                if (match != null) return null;
                match = path;
            }
            return match;
        }

        private void SelectPrefab(GameObject prefab, bool useFallback)
        {
            ClearModel();
            model = Instantiate(prefab);
            model.name = prefab.name;
            PrepareLoadedModel(prefab.name, useFallback);
        }

        private void PrepareLoadedModel(string name, bool useFallback)
        {
            model.SetActive(true);
            foreach (var camera in model.GetComponentsInChildren<Camera>(true)) camera.enabled = false;
            foreach (var light in model.GetComponentsInChildren<Light>(true)) light.enabled = false;
            foreach (var animator in model.GetComponentsInChildren<Animator>(true)) animator.enabled = false;
            foreach (var skin in model.GetComponentsInChildren<SkinnedMeshRenderer>(true)) skin.updateWhenOffscreen = true;
            report.assetName = name;
            report.compositedClothesGroups = 0;
            report.compositedClothesPatternIds = Array.Empty<int>();
            report.hairParametersApplied = false;
            report.clothingKind = IsClothingPreview ? request.clothingKind : 0;
            // Assign the garment layer before attaching the mannequin and its hair.
            if (IsClothingPreview)
                foreach (var renderer in model.GetComponentsInChildren<Renderer>(true))
                    renderer.gameObject.layer = ClothingLightingLayer;
            ModelInspection.FillReport(model, report);
            report.sourceMaterials = report.materials;
            PreviewCompatibility.Apply?.Invoke(model, request, report, bundles, compatibilityAssets);
            ModelInspection.FillReport(model, report);
            foreach (var material in report.materials)
            {
                material.renderedShader = material.shader;
                material.renderedSupported = material.supported;
                material.mode = "builtin-original";
            }
            report.activeShaders = report.materials.Select(m => m.renderedShader).Distinct().ToArray();
            report.frozenParticleSystems = 0;
            foreach (var particles in model.GetComponentsInChildren<ParticleSystem>(true))
            {
                var renderer = particles.GetComponent<ParticleSystemRenderer>();
                if (!renderer || !renderer.sharedMaterials.Any(m => m && m.shader &&
                    m.shader.name == "Particles/Additive Intensify")) continue;
                // This viewer displays a static prefab; retain a reproducible visible particle frame.
                particles.useAutoRandomSeed = false;
                particles.randomSeed = 1;
                particles.Simulate(1f, false, true, true);
                particles.Pause(false);
                report.frozenParticleSystems++;
            }
            foreach (var renderer in model.GetComponentsInChildren<Renderer>(true)) originalMaterials[renderer] = renderer.sharedMaterials;
            fallback = false;
            report.fallbackMaterials = false;
            report.materialMode = "builtin-original";
            if (useFallback) SetFallback(true);
            report.mannequinHairAsset = "";
            report.mannequinHairCacheHit = false;
            report.mannequinHeelPoseApplied = false;
            if (IsFemalePose) ApplyMannequinHair();
            garmentFrame = ModelInspection.Measure(model);
            if (IsFemalePose)
            {
                mannequinFrame = garmentFrame;
                poseFrame = ModelInspection.MeasureProjection(model, Quaternion.Euler(0, mannequin.PoseFrontYaw, 0));
            }
            var hairPreview = IsHairPreview;
            report.hairKind = hairPreview ? request.hairKind : 0;
            if (hairPreview || IsClothingPreview)
            {
                try
                {
                    if (hairPreview ? mannequin.FitHair(model, request.hairWeights)
                        : mannequin.Fit(model, mainBundle.LoadAsset<TextAsset>("additional_bones"), request, report, compatibilityAssets))
                    {
                        mannequinFrame = hairPreview ? mannequin.HeadBounds : ModelInspection.Measure(model, mannequin.Root);
                        report.mannequinSkinShaders = mannequin.ApplySkin(request, compatibilityAssets);
                        if (!hairPreview) ApplyMannequinHair();
                    }
                }
                catch (Exception error)
                {
                    mannequin.Clear();
                    report.mannequinHeelPoseApplied = false;
                    Debug.LogWarning("Could not fit preview mannequin: " + error.Message);
                }
            }
            if (IsUpperClothingMannequinVisible)
            {
                var head = mannequin.HeadBounds;
                mannequinFrame.Encapsulate(head.min);
                mannequinFrame.Encapsulate(head.max);
                var size = mannequinFrame.size;
                size.x = Mathf.Min(size.x, size.y * 1.15f);
                mannequinFrame.size = size;
            }
            EnableStudioLighting();
            UpdateMannequinFrame();
            SetStatus("Loaded: " + name, "loaded");
        }

        private void UpdateMannequinFrame()
        {
            var bounds = mannequin.Visible ? mannequinFrame : garmentFrame;
            report.mannequinFittedRenderers = mannequin.FittedRenderers;
            report.mannequinAdditionalBoneRoots = mannequin.AdditionalBoneRoots;
            report.mannequinSkinWeights = mannequin.FittedRenderers > 0 || report.poseSkinnedRenderers > 0 ? 4 : 0;
            report.mannequinAvailable = mannequin.Available && report.contentType != "female-pose";
            report.mannequinVisible = mannequin.Visible;
            report.mannequinHiddenHairParts = mannequin.HiddenHairParts;
            report.mannequinVisibleOutfitParts = mannequin.Visible ? mannequin.VisibleOutfitParts : 0;
            report.modelBoundsCenter = bounds.center;
            report.modelBoundsSize = bounds.size;
            FrameModel();
        }

        private void ApplyMannequinHair()
        {
            if (string.IsNullOrEmpty(request.mannequinHairShaderBundle)) return;
            var texturePath = PreviewRequest.MannequinHairTexturePath;
            var prefabPath = PreviewRequest.MannequinHairPrefabPath;
            if (!File.Exists(texturePath) || !File.Exists(prefabPath)) return;

            var owned = new List<Object>();
            GameObject part = null;
            GameObject templateRoot = null;
            try
            {
                var shader = new FileInfo(request.mannequinHairShaderBundle);
                var cacheHit = mannequinHairTemplate && shader.Exists &&
                    string.Equals(shader.FullName, mannequinHairShader.FullName, StringComparison.OrdinalIgnoreCase) &&
                    shader.Length == mannequinHairShader.Length && shader.LastWriteTimeUtc == mannequinHairShader.LastWriteTimeUtc;
                string assetName;
                if (cacheHit)
                {
                    part = Instantiate(mannequinHairTemplate);
                    assetName = mannequinHairTemplate.name;
                }
                else
                {
                    var hairBundles = new List<AssetBundle>();
                    foreach (var path in new[] { texturePath, shader.FullName, prefabPath })
                    {
                        var bundle = AssetBundle.LoadFromFile(path);
                        if (!bundle) throw new InvalidOperationException("Could not open the mannequin hair bundle.");
                        hairBundles.Add(bundle);
                        owned.Add(bundle);
                    }
                    var prefab = hairBundles[2].LoadAsset<GameObject>("Hair0307");
                    if (!prefab) throw new InvalidOperationException("Could not find the mannequin hair prefab.");
                    assetName = prefab.name;
                    MaterialCopies.Capture(prefab);
                    part = Instantiate(prefab);
                    foreach (var renderer in part.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                    {
                        renderer.quality = SkinQuality.Bone4;
                        renderer.updateWhenOffscreen = true;
                    }
                    var hairReport = new PreviewReport();
                    var hairRequest = new PreviewRequest
                    {
                        hs2 = new Hs2MaterialContext
                        {
                            hairTexture = "diffuse",
                            hairShaderMaterial = "hair_dithering",
                            allowPrefabTextureFallback = true
                        }
                    };
                    PreviewCompatibility.Apply?.Invoke(part, hairRequest, hairReport, hairBundles, owned);
                    if (!hairReport.hairParametersApplied)
                        throw new InvalidOperationException("Could not apply the mannequin hair material.");

                    if (!mannequinHairTemplate && shader.Exists)
                    {
                        templateRoot = new GameObject("Mannequin hair template");
                        templateRoot.SetActive(false);
                        var template = Instantiate(part, templateRoot.transform, false);
                        template.name = assetName;
                        // Keep the loaded assets while allowing another preview to open the same bundle IDs.
                        foreach (var bundle in hairBundles) bundle.Unload(false);
                        mannequinHairMaterials.AddRange(owned.Where(asset => asset is not AssetBundle));
                        owned.Clear();
                        mannequinHairShader = shader;
                        mannequinHairTemplate = template;
                        mannequinHairTemplateRoot = templateRoot;
                        templateRoot = null;
                    }
                }

                if (!mannequin.AttachDefaultHair(part))
                    throw new InvalidOperationException("Could not attach the mannequin hair.");
                compatibilityAssets.AddRange(owned);
                report.mannequinHairAsset = assetName;
                report.mannequinHairCacheHit = cacheHit;
            }
            catch (Exception error)
            {
                if (part) { part.SetActive(false); Destroy(part); }
                if (templateRoot) Destroy(templateRoot);
                ReleaseCompatibilityAssets(owned);
                Debug.LogWarning("Could not load default mannequin hair: " + error.Message);
            }
        }

        internal static string SelectScenePath(string[] paths, string requested)
        {
            if (paths == null || paths.Length == 0) throw new InvalidOperationException("The map bundle contains no scene.");
            requested = requested ?? "";
            var matches = paths.Where(p => string.Equals(p, requested, StringComparison.OrdinalIgnoreCase) ||
                string.Equals(Path.GetFileNameWithoutExtension(p), Path.GetFileNameWithoutExtension(requested), StringComparison.OrdinalIgnoreCase)).ToArray();
            if (matches.Length == 1) return matches[0];
            // MAPMOD registrations sometimes use a display label rather than the serialized scene name.
            if (matches.Length == 0 && paths.Length == 1) return paths[0];
            throw new InvalidOperationException("Multiple map scenes found. Select an exact scene name or path.");
        }

        private AsyncOperation BeginUnloadMapScene()
        {
            if (!loadedMapScene.IsValid() || !loadedMapScene.isLoaded) return null;
            var scene = loadedMapScene;
            loadedMapScene = default;
            return SceneManager.UnloadSceneAsync(scene);
        }

        private void FrameModel()
        {
            if (!model) return;
            var verticalFov = VerticalFieldOfViewDegrees * Mathf.Deg2Rad * 0.5f;
            if (IsFemalePose)
            {
                yaw = mannequin.PoseFrontYaw;
                pitch = 0;
                target = Quaternion.Euler(0, yaw, 0) * poseFrame.center;
                radius = Mathf.Max(poseFrame.extents.magnitude, 0.01f);
                poseDefaultDistance = radius / Mathf.Sin(verticalFov) * 1.1f;
                distance = poseDefaultDistance;
                previewCamera.nearClipPlane = Mathf.Clamp(radius * 0.001f, 0.001f, 0.1f);
                UpdateCamera();
                return;
            }
            var useFrontView = IsClothingMannequinVisible || (report.contentType == "prefab" &&
                (request.hairKind is >= 300 and <= 303 || report.compatibilityComponents.Any(component =>
                    component == "AIChara.CmpClothes" || component == "AIChara.CmpHair")));
            yaw = useFrontView ? 180 : 25;
            pitch = useFrontView ? 0 : 12;
            var bounds = new Bounds(report.modelBoundsCenter, report.modelBoundsSize);
            target = bounds.center;
            radius = Mathf.Max(bounds.extents.magnitude, 0.01f);
            if (mannequin.WearingHair)
            {
                // Frame the mannequin's face and shoulders at the same scale for every hairstyle.
                var headHeight = bounds.size.y;
                target.y -= headHeight * 0.16f;
                radius = headHeight * 0.86f;
            }
            var aspect = !string.IsNullOrEmpty(request.pipeName) ? 1f : Mathf.Max((Screen.width - PanelWidth) / Mathf.Max(Screen.height, 1), 0.1f);
            var fitFov = Mathf.Min(verticalFov, Mathf.Atan(Mathf.Tan(verticalFov) * aspect));
            distance = radius / Mathf.Sin(fitFov) * 1.1f;
            previewCamera.nearClipPlane = Mathf.Clamp(radius * 0.001f, 0.001f, 0.1f);
            previewCamera.farClipPlane = Mathf.Max(1000, distance + radius * 30);
            UpdateCamera();
        }

        private void SetFallback(bool enabled)
        {
            if (enabled == fallback) return;
            var standard = enabled ? Shader.Find("Standard") : null;
            if (enabled && (!standard || !standard.isSupported))
                throw new InvalidOperationException("Built-in Standard shader is unavailable in this Player.");
            foreach (var pair in originalMaterials)
            {
                if (!pair.Key) continue;
                if (!enabled) { pair.Key.sharedMaterials = pair.Value; continue; }
                var replacements = pair.Value.Select(source => source ? PreviewMaterials.StandardFallback(source, standard) : null).ToArray();
                fallbackMaterials.AddRange(replacements);
                pair.Key.sharedMaterials = replacements;
            }
            if (!enabled)
            {
                foreach (var material in fallbackMaterials) Destroy(material);
                fallbackMaterials.Clear();
            }
            fallback = enabled;
            report.fallbackMaterials = enabled;
            report.materialMode = enabled ? "forced-builtin-standard" : "builtin-original";
            report.activeShaders = model.GetComponentsInChildren<Renderer>(true).SelectMany(r => r.sharedMaterials)
                .Where(m => m && m.shader).Select(m => m.shader.name).Distinct().ToArray();
            WriteReport();
        }

        private void Update()
        {
            if (!previewCamera) return;
            if (!string.IsNullOrEmpty(request.pipeName))
            {
                UpdateEmbedded();
                return;
            }
            previewCamera.rect = new Rect(PanelWidth / Mathf.Max(Screen.width, 1), 0, Mathf.Max(0.01f, 1 - PanelWidth / Mathf.Max(Screen.width, 1)), 1);
            var mouse = Input.mousePosition;
            if (Input.GetMouseButtonDown(0) || Input.GetMouseButtonDown(1) || Input.GetMouseButtonDown(2))
                draggingViewport = mouse.x > PanelWidth;
            var delta = mouse - previousMouse;
            previousMouse = mouse;
            if (draggingViewport && Input.GetMouseButton(0))
            {
                yaw += delta.x * 0.3f;
                if (!IsFemalePose) pitch = Mathf.Clamp(pitch - delta.y * 0.3f, -85, 85);
            }
            if (draggingViewport && (Input.GetMouseButton(1) || Input.GetMouseButton(2)))
                target -= (previewCamera.transform.right * delta.x + previewCamera.transform.up * delta.y) * distance * 0.0012f;
            if (mouse.x > PanelWidth)
            {
                distance = Mathf.Clamp(distance * Mathf.Exp(-Input.mouseScrollDelta.y * 0.12f), radius * 0.03f, radius * 100);
                if (Input.GetKeyDown(KeyCode.F)) FrameModel();
            }
            UpdateCamera();
        }

        private void UpdateCamera()
        {
            previewCamera.orthographic = IsFemalePose;
            UpdateOrthographicProjection();
            previewCamera.transform.rotation = Quaternion.Euler(pitch, yaw, 0);
            var cameraDistance = previewCamera.orthographic ? Mathf.Max(distance, radius * 2) : distance;
            previewCamera.transform.position = target - previewCamera.transform.forward * cameraDistance;
            var cameraRise = IsUpperClothingMannequinVisible
                ? Mathf.Max(0f, mannequin.HeadBounds.center.y - mannequinFrame.center.y) : 0f;
            previewCamera.usePhysicalProperties = cameraRise > 0f;
            // Raise the viewpoint and shift the lens down to keep the clothing centered.
            previewCamera.transform.position += previewCamera.transform.up * cameraRise;
            var frameHeight = 2f * cameraDistance * Mathf.Tan(VerticalFieldOfViewDegrees * Mathf.Deg2Rad * 0.5f);
            previewCamera.lensShift = new Vector2(0f, -cameraRise / frameHeight);
            previewCamera.farClipPlane = Mathf.Max(1000, distance + radius * 30);
            UpdateMannequinLights();
            if (report != null)
            {
                report.cameraYaw = yaw;
                report.cameraPitch = pitch;
                report.cameraOrthographic = previewCamera.orthographic;
                report.cameraPosition = previewCamera.transform.position;
                report.cameraTarget = target;
            }
        }

        private void UpdateOrthographicProjection()
        {
            if (!previewCamera.orthographic || poseDefaultDistance <= 0) return;
            var aspect = Mathf.Max(previewCamera.aspect, 0.01f);
            var frameHeight = Mathf.Max(poseFrame.extents.y, poseFrame.extents.x / aspect);
            previewCamera.orthographicSize = Mathf.Max(0.001f, frameHeight * (distance / poseDefaultDistance) / PoseViewportFill);
        }

        private void UpdateMannequinLights()
        {
            var lightScale = mannequin.Visible ? MannequinLightScale : 1f;
            keyLight.intensity = KeyLightIntensity * lightScale;
            fillLight.intensity = FillLightIntensity * lightScale * (studioLighting ? 0.92f : 1f);
            clothingFillLight.enabled = IsClothingMannequinVisible;
            rimLight.intensity = RimLightIntensity * lightScale;
            rimLight.cullingMask = ~(mannequin.Visible ? ClothingMannequin.LightingMask : 1 << ClothingMannequin.LightingLayer);
            faceKeyLight.enabled = faceFillLight.enabled = skinFillLight.enabled = mannequin.Visible;
            var body = mannequin.BodyBounds;
            bodyKeyLight.enabled = bodyFillLight.enabled = bodySkinFillLight.enabled = mannequin.Visible && body.size.y > 0;
            if (!mannequin.Visible) return;

            var head = mannequin.HeadBounds;
            float headHeight = head.size.y;
            var camera = previewCamera.transform;
            var center = head.center - Vector3.up * (headHeight * 0.12f);
            // Anchor the spots to the model so zoom and pan do not change exposure.
            AimMannequinSpot(faceKeyLight, center, camera, new Vector3(-1.35f, 0.9f, -2.8f) * headHeight, headHeight * 4.8f);
            AimMannequinSpot(faceFillLight, center, camera, new Vector3(1.1f, 0.2f, -2.7f) * headHeight, headHeight * 4.5f);

            if (!bodyKeyLight.enabled) return;
            // Keep the broad body spots aimed down from the front so their upper edge blends below the face.
            var bodyHeight = body.size.y;
            var bodyTarget = new Vector3(body.center.x, body.min.y + 0.47f * bodyHeight, body.center.z);
            AimMannequinSpot(bodyKeyLight, bodyTarget, camera, new Vector3(-0.28f, 0.29f, -0.62f) * bodyHeight, bodyHeight * 1.45f);
            AimMannequinSpot(bodyFillLight, bodyTarget, camera, new Vector3(0.24f, 0.27f, -0.60f) * bodyHeight, bodyHeight * 1.4f);
            // Fade the body fill near the neckline even when the camera pitches.
            var lowerTarget = new Vector3(body.center.x, body.min.y + 0.48f * bodyHeight, body.center.z);
            var forward = Vector3.ProjectOnPlane(camera.forward, Vector3.up).normalized;
            bodySkinFillLight.transform.position = lowerTarget - forward * (1.2f * bodyHeight);
            bodySkinFillLight.transform.LookAt(lowerTarget, Vector3.up);
            bodySkinFillLight.range = 2.6f * bodyHeight;
        }

        private static void AimMannequinSpot(Light light, Vector3 target, Transform camera, Vector3 offset, float range)
        {
            light.transform.position = target + camera.TransformDirection(offset);
            light.transform.LookAt(target, camera.up);
            light.range = range;
        }

        private void EnableStudioLighting()
        {
            previousReflection = RenderSettings.customReflectionTexture;
            previousReflectionMode = RenderSettings.defaultReflectionMode;
            previousReflectionIntensity = RenderSettings.reflectionIntensity;
            studioLighting = true;
            rimLight.enabled = true;
            if (!SystemInfo.SupportsTextureFormat(TextureFormat.RGBAHalf)) return;

            if (!studioEnvironment) studioEnvironment = CreateStudioEnvironment();
            RenderSettings.defaultReflectionMode = DefaultReflectionMode.Custom;
            RenderSettings.customReflectionTexture = studioEnvironment;
            RenderSettings.reflectionIntensity = StudioReflectionIntensity;
        }

        private static Cubemap CreateStudioEnvironment()
        {
            const int size = 64;
            var texture = new Cubemap(size, TextureFormat.RGBAHalf, true) { name = "Preview Studio Reflection" };
            var key = new Vector3(-0.85f, 0.60f, 1f).normalized;
            var fill = new Vector3(1f, 0.25f, -0.60f).normalized;
            // Coarser reflection mips approximate a wider, dimmer highlight on rough materials.
            for (int mip = 0; mip < texture.mipmapCount; mip++)
            {
                int side = Mathf.Max(1, size >> mip);
                float roughness = mip / (float)(texture.mipmapCount - 1);
                float sharpness = Mathf.Lerp(40f, 1.2f, roughness);
                float intensity = Mathf.Lerp(3.1f, 0.30f, roughness);
                var pixels = new Color[side * side];
                for (int face = 0; face < 6; face++)
                {
                    for (int y = 0; y < side; y++)
                    for (int x = 0; x < side; x++)
                    {
                        float u = 2f * (x + 0.5f) / side - 1f;
                        float v = 2f * (y + 0.5f) / side - 1f;
                        var direction = ((CubemapFace)face switch
                        {
                            CubemapFace.PositiveX => new Vector3(1, v, -u),
                            CubemapFace.NegativeX => new Vector3(-1, v, u),
                            CubemapFace.PositiveY => new Vector3(u, 1, -v),
                            CubemapFace.NegativeY => new Vector3(u, -1, v),
                            CubemapFace.PositiveZ => new Vector3(u, v, 1),
                            _ => new Vector3(-u, v, -1)
                        }).normalized;
                        float value = 0.10f + 0.12f * Mathf.Max(direction.y, 0f);
                        value += intensity * Mathf.Pow(Mathf.Max(Vector3.Dot(direction, key), 0f), sharpness);
                        value += intensity * 0.65f * Mathf.Pow(Mathf.Max(Vector3.Dot(direction, fill), 0f), sharpness * 0.65f);
                        pixels[y * side + x] = new Color(value, value, value, 1f);
                    }
                    texture.SetPixels(pixels, (CubemapFace)face, mip);
                }
            }
            texture.Apply(false, true);
            return texture;
        }

        private void RenderPreview(RenderTexture texture)
        {
            var previous = previewCamera.targetTexture;
            try
            {
                previewCamera.targetTexture = texture;
                UpdateOrthographicProjection();
                previewCamera.Render();
            }
            finally { previewCamera.targetTexture = previous; }
        }

        private void RenderPreviewImage(RenderTexture output)
        {
            var maxDimension = Mathf.Max(output.width, output.height);
            var textureLimit = SystemInfo.maxTextureSize;
            if (maxDimension * 2 > textureLimit)
            {
                RenderPreview(output);
                return;
            }

            // Keep the 16-sample resolve within roughly four million render pixels.
            const int highQualityPixelLimit = 512 * 512;
            var useHighQuality = output.width * output.height <= highQualityPixelLimit && maxDimension * 4 <= textureLimit;
            var scale = useHighQuality ? 4 : 2;
            var descriptor = output.descriptor;
            descriptor.width *= scale;
            descriptor.height *= scale;
            var previous = RenderTexture.active;
            var previousSrgbWrite = GL.sRGBWrite;
            var supersampled = RenderTexture.GetTemporary(descriptor);
            RenderTexture halfSize = null;
            try
            {
                supersampled.filterMode = FilterMode.Bilinear;
                RenderPreview(supersampled);
                GL.sRGBWrite = output.sRGB;
                var resolveSource = supersampled;
                if (useHighQuality)
                {
                    // Two 2:1 reductions average all 16 samples in each output pixel.
                    descriptor.width = output.width * 2;
                    descriptor.height = output.height * 2;
                    descriptor.depthBufferBits = 0;
                    halfSize = RenderTexture.GetTemporary(descriptor);
                    halfSize.filterMode = FilterMode.Bilinear;
                    Graphics.Blit(supersampled, halfSize);
                    resolveSource = halfSize;
                }
                Graphics.Blit(resolveSource, output);
            }
            finally
            {
                GL.sRGBWrite = previousSrgbWrite;
                RenderTexture.active = previous;
                if (halfSize) RenderTexture.ReleaseTemporary(halfSize);
                RenderTexture.ReleaseTemporary(supersampled);
            }
        }

        private void Capture(string path)
        {
            if (!model) throw new InvalidOperationException("Load a model before taking a screenshot.");
            path = Path.GetFullPath(path);
            request.EnsureOutputIsNotSource(path);
            if (!string.IsNullOrEmpty(request.reportPath) && string.Equals(path, Path.GetFullPath(request.reportPath), StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Screenshot must not overwrite the diagnostic report.");
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            var texture = new RenderTexture(512, 512, 24, RenderTextureFormat.ARGB32);
            var image = new Texture2D(512, 512, TextureFormat.RGB24, false);
            var oldTarget = previewCamera.targetTexture;
            var oldActive = RenderTexture.active;
            var oldRect = previewCamera.rect;
            try
            {
                previewCamera.targetTexture = texture;
                previewCamera.rect = new Rect(0, 0, 1, 1);
                previewCamera.aspect = 1;
                RenderPreviewImage(texture);
                RenderTexture.active = texture;
                image.ReadPixels(new Rect(0, 0, 512, 512), 0, 0);
                image.Apply();
                File.WriteAllBytes(path, image.EncodeToPNG());
                report.screenshotPath = path;
                SetStatus("Screenshot saved: " + Path.GetFileName(path), "captured");
            }
            finally
            {
                previewCamera.targetTexture = oldTarget;
                previewCamera.rect = oldRect;
                previewCamera.ResetAspect();
                RenderTexture.active = oldActive;
                texture.Release();
                Destroy(texture);
                Destroy(image);
            }
        }

        private void OnGUI()
        {
            if (!string.IsNullOrEmpty(request.pipeName)) return;
            GUI.DrawTexture(new Rect(0, 0, PanelWidth, Screen.height), Texture2D.blackTexture);
            if (titleStyle == null) titleStyle = new GUIStyle(GUI.skin.label) { fontSize = 20, fontStyle = FontStyle.Bold };
            GUILayout.BeginArea(new Rect(12, 12, PanelWidth - 24, Screen.height - 24));
            sidebarScroll = GUILayout.BeginScrollView(sidebarScroll);
            GUILayout.Label("Star Manager / Unity 6", titleStyle);
            GUILayout.Label("Windows x64  |  Built-in  |  " + SystemInfo.graphicsDeviceType);
            GUILayout.Space(10);
            GUI.enabled = !busy;
            GUILayout.Label("Main AssetBundle");
            bundleInput = GUILayout.TextField(bundleInput);
            if (GUILayout.Button("Browse...")) UiAction(() => { var file = NativeFileDialog.OpenBundle(); if (file.Length > 0) bundleInput = file; });
            GUILayout.Label("GameObject / MainData (optional)");
            assetInput = GUILayout.TextField(assetInput);
            GUILayout.Label("Dependencies: " + dependencyPaths.Count);
            for (var i = 0; i < dependencyPaths.Count; i++)
            {
                GUILayout.BeginHorizontal();
                GUILayout.Label(Path.GetFileName(dependencyPaths[i]));
                if (GUILayout.Button("Remove", GUILayout.Width(65))) { dependencyPaths.RemoveAt(i); i--; }
                GUILayout.EndHorizontal();
            }
            if (GUILayout.Button("Add dependency...")) UiAction(() => { var file = NativeFileDialog.OpenBundle(); if (file.Length > 0) dependencyPaths.Add(file); });
            if (GUILayout.Button("Load / Reload", GUILayout.Height(32)))
                UiAction(() => StartCoroutine(LoadGuarded(new PreviewRequest
                {
                    bundlePath = Path.GetFullPath(bundleInput), assetName = assetInput.Trim(), dependencies = dependencyPaths.ToArray(),
                    reportPath = request.reportPath, useFallbackMaterials = fallback
                })));
            GUILayout.Space(10);
            GUI.enabled = !busy && model;
            if (GUILayout.Button("Frame model (F)")) UiAction(FrameModel);
            var nextFallback = GUILayout.Toggle(fallback, "Force Standard approximation");
            if (nextFallback != fallback) UiAction(() => SetFallback(nextFallback));
            if (GUILayout.Button("Background: " + (lightBackground ? "light" : "dark")))
            {
                lightBackground = !lightBackground;
                previewCamera.backgroundColor = lightBackground ? LightBackgroundColor : new Color(0.12f, 0.14f, 0.18f);
            }
            if (GUILayout.Button("Save 512 x 512 PNG...")) UiAction(() => { var file = NativeFileDialog.SaveScreenshot(); if (file.Length > 0) Capture(file); });
            GUI.enabled = true;
            GUILayout.Space(10);
            GUILayout.Label(status, GUI.skin.box);
            GUILayout.Label("Left drag: orbit\nRight / middle drag: pan\nWheel: zoom");
            if (report != null)
            {
                GUILayout.Label("Renderers: " + report.rendererCount + "   Triangles: " + report.triangleCount);
                GUILayout.Label("Shader mapping:");
                foreach (var material in report.materials)
                    GUILayout.Label(material.shader + " → " + material.renderedShader + " (" + material.mode + ")");
                foreach (var warning in report.materialWarnings) GUILayout.Label(warning);
            }
            GUILayout.Space(8);
            GUILayout.Label("GameObjects: " + prefabs.Length);
            GUI.enabled = !busy;
            foreach (var prefab in prefabs)
                if (GUILayout.Button(prefab.name)) UiAction(() => { assetInput = prefab.name; SelectPrefab(prefab, fallback); });
            GUI.enabled = true;
            GUILayout.Space(8);
            foreach (var message in messages.ToArray()) GUILayout.Label(message, GUI.skin.box);
            GUILayout.EndScrollView();
            GUILayout.EndArea();
        }

        private void UiAction(Action action)
        {
            try { action(); }
            catch (Exception error) { ShowError(error); }
        }

        private void SetStatus(string text, string state)
        {
            status = text;
            if (report != null)
            {
                report.status = state;
                if (state == "loaded" || state == "captured") report.error = "";
            }
            WriteReport();
        }

        private void ShowError(Exception error)
        {
            status = error.Message;
            if (report != null) { report.error = error.ToString(); report.errorMessage = error.Message; report.status = "error"; }
            Debug.LogError(error.ToString());
            WriteReport();
        }

        private void WriteReport()
        {
            if (report == null || string.IsNullOrEmpty(request.reportPath)) return;
            try
            {
                report.messages = messages.ToArray();
                Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(request.reportPath)));
                File.WriteAllText(request.reportPath, JsonUtility.ToJson(report, true));
            }
            catch (Exception error) { status += "\nReport write failed: " + error.Message; }
        }

        private void OnLog(string condition, string stackTrace, LogType type)
        {
            if (type == LogType.Log) return;
            messages.Enqueue(type + ": " + condition);
            while (messages.Count > 20) messages.Dequeue();
        }

        private void ClearModel()
        {
            if (studioLighting)
            {
                studioLighting = false;
                rimLight.enabled = false;
                RenderSettings.defaultReflectionMode = previousReflectionMode;
                RenderSettings.customReflectionTexture = previousReflection;
                RenderSettings.reflectionIntensity = previousReflectionIntensity;
                previousReflection = null;
            }
            mannequin.Clear();
            if (clothingFillLight) clothingFillLight.enabled = false;
            if (faceKeyLight) faceKeyLight.enabled = false;
            if (faceFillLight) faceFillLight.enabled = false;
            if (bodyKeyLight) bodyKeyLight.enabled = false;
            if (bodyFillLight) bodyFillLight.enabled = false;
            if (skinFillLight) skinFillLight.enabled = false;
            if (bodySkinFillLight) bodySkinFillLight.enabled = false;
            if (model) { model.SetActive(false); Destroy(model); model = null; }
            originalMaterials.Clear();
            foreach (var material in fallbackMaterials) Destroy(material);
            fallbackMaterials.Clear();
            ReleaseCompatibilityAssets(compatibilityAssets);
        }

        private void ReleaseCompatibilityAssets(List<Object> owned)
        {
            foreach (var asset in owned)
            {
                if (asset is AssetBundle) continue;
                if (asset is RenderTexture rt) rt.Release();
                if (asset) Destroy(asset);
            }
            foreach (var bundle in owned.OfType<AssetBundle>())
                if (bundle) bundle.Unload(true);
            owned.Clear();
        }

        private void ClearLoadedAssets()
        {
            ClearModel();
            prefabs = Array.Empty<GameObject>();
            mainBundle = null;
            for (var i = bundles.Count - 1; i >= 0; i--)
                if (bundles[i] && bundles[i] != recentClothingBundle) bundles[i].Unload(true);
            bundles.Clear();
            MaterialCopies.Forget();
        }

        private void ReleaseRecentClothingBundle()
        {
            if (recentClothingBundle) recentClothingBundle.Unload(true);
            recentClothingBundle = null;
            recentClothingBundleKey = null;
        }

        private void OnDestroy()
        {
            StopEmbeddedServer();
            Application.logMessageReceived -= OnLog;
            BeginUnloadMapScene();
            ClearLoadedAssets();
            ReleaseRecentClothingBundle();
            mannequin.Dispose();
            if (mannequinHairTemplateRoot) Destroy(mannequinHairTemplateRoot);
            ReleaseCompatibilityAssets(mannequinHairMaterials);
            if (studioEnvironment) Destroy(studioEnvironment);
        }
    }
}
