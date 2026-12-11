using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using UnityEngine.Rendering;
using Object = UnityEngine.Object;

namespace StarManager.Unity6Preview
{
    internal sealed class ClothingMannequin
    {
        public const int LightingLayer = 30;
        public const int BodySkinLayer = 29;
        public const int LightingMask = (1 << LightingLayer) | (1 << BodySkinLayer);
        private const int FemaleShoeKind = 247;
        private const string FileName = "furuta-yuka.bytes";
        private static readonly string[] SkinMapProperties = { "_BumpMap", "_BumpMap2", "_OcclusionMap", "_DetailMainTex" };
        private readonly List<Object> assets = new();
        private readonly List<Binding> bindings = new();
        private readonly List<AdditionalBone> additionalBones = new();
        private GameObject template;
        private GameObject instance;
        private Texture2D[][] skinMaps;
        private Transform hair;
        private Transform hairParent;
        private Transform hairAnchor;

        private sealed class Binding
        {
            public SkinnedMeshRenderer renderer;
            public Transform[] original;
            public Transform[] fitted;
        }

        private sealed class AdditionalBone
        {
            public Transform bone;
            public Transform originalParent;
            public int originalIndex;
            public Transform fittedParent;
        }

        public int FittedRenderers => bindings.Count;
        public int AdditionalBoneRoots => additionalBones.Count;
        public bool Available => instance;
        public bool Visible => instance && instance.activeSelf;
        public bool WearingHair => hair && Visible;
        public Transform Root => instance ? instance.transform : null;
        public Bounds HeadBounds { get; private set; }
        public Bounds BodyBounds { get; private set; }
        public int HiddenHairParts { get; private set; }
        public int VisibleOutfitParts { get; private set; }
        public float PoseFrontYaw { get; private set; }

        private bool CreateInstance(Vector3 position)
        {
            if (!template)
            {
                var path = Path.Combine(Application.streamingAssetsPath, FileName);
                if (!File.Exists(path)) return false;
                try { ReadTemplate(path); }
                catch { Dispose(); throw; }
            }

            instance = Object.Instantiate(template, position, Quaternion.identity);
            instance.name = "Furuta Yuka";
            return true;
        }

        public bool Fit(GameObject garment, TextAsset additionalBoneList, PreviewRequest request,
            PreviewReport report, List<Object> owned)
        {
            if (!CreateInstance(garment.transform.position)) return false;
            instance.transform.SetParent(garment.transform, true);
            var skeleton = instance.transform.GetChild(0);
            var rig = IndexBones(skeleton);
            var attached = FindAdditionalBones(garment.transform, rig, additionalBoneList);
            BindRenderers(garment, rig, requireMajority: true, attached: attached);
            if (bindings.Count == 0)
            {
                Clear();
                return false;
            }

            if (request.clothingKind == FemaleShoeKind && request.heelPose?.enabled == true)
            {
                ApplyHeelPose(rig, request.heelPose);
                // The snapshot's skin is static. Bake it against the same bones as the fitted shoes.
                instance.SetActive(true);
                FemalePose.Bake(instance.transform, skeleton, owned);
                report.mannequinHeelPoseApplied = true;
            }
            return ShowInstance();
        }

        private static void ApplyHeelPose(Dictionary<string, Transform> rig, PreviewHeelPose pose)
        {
            rig["cf_N_height"].localPosition = new Vector3(0, pose.rootHeight, 0);
            PoseHeelJoint(rig["cf_J_Foot01_L"], pose.ankle);
            PoseHeelJoint(rig["cf_J_Foot02_L"], pose.foot);
            PoseHeelJoint(rig["cf_J_Foot01_R"], pose.ankle);
            PoseHeelJoint(rig["cf_J_Foot02_R"], pose.foot);
            PoseHeelJoint(rig["cf_J_Toes01_L"], pose.toes);
            PoseHeelJoint(rig["cf_J_Toes01_R"], pose.toes);
        }

        private static void PoseHeelJoint(Transform bone, HeelJointPose joint)
        {
            if (joint.fixedRotation) bone.localRotation = Quaternion.identity;
            bone.localPosition += joint.move;
            bone.localScale = joint.scale;
            var roll = joint.roll;
            var min = joint.rollMin;
            var max = joint.rollMax;
            if (min != Vector3.zero || max != Vector3.zero)
            {
                roll.x = Mathf.Clamp(roll.x, min.x, max.x);
                roll.y = Mathf.Clamp(roll.y, min.y, max.y);
                roll.z = Mathf.Clamp(roll.z, min.z, max.z);
            }
            // As in HS2 Next, each roll uses the joint's own axis after the previous roll.
            bone.localRotation *= Quaternion.AngleAxis(roll.x, Vector3.right) *
                Quaternion.AngleAxis(roll.y, Vector3.up) * Quaternion.AngleAxis(roll.z, Vector3.forward);
        }

        public bool FitHair(GameObject part, int weights)
        {
            if (!CreateInstance(Vector3.zero)) return false;
            var skeleton = instance.transform.GetChild(0);
            var bones = skeleton.GetComponentsInChildren<Transform>(true);
            hairAnchor = bones.FirstOrDefault(bone => bone.name == "N_hair_Root");
            if (!hairAnchor)
            {
                Clear();
                return false;
            }

            HideSnapshotHair();
            ShowOutfit();

            hair = part.transform;
            hairParent = hair.parent;
            foreach (var skin in part.GetComponentsInChildren<SkinnedMeshRenderer>(true))
                skin.quality = SkinQuality.Bone4;
            if (weights == 1) BindRenderers(part, IndexBones(skeleton), requireMajority: false);
            if (weights == 2)
            {
                var faceRoot = bones.FirstOrDefault(bone => bone.name == "cf_J_FaceRoot");
                if (faceRoot) BindRenderers(part, IndexBones(faceRoot), requireMajority: false);
            }
            return ShowInstance();
        }

        public bool AttachDefaultHair(GameObject part)
        {
            var anchor = instance.transform.GetChild(0).GetComponentsInChildren<Transform>(true)
                .FirstOrDefault(bone => bone.name == "N_hair_Root");
            if (!anchor) return false;
            part.transform.SetParent(anchor, false);
            HideSnapshotHair();
            return true;
        }

        private void HideSnapshotHair()
        {
            // The standing snapshot stores its original hair as two direct mesh children.
            foreach (Transform part in instance.transform)
            {
                if ((part.name is "ChildOf-001" or "ChildOf-002") &&
                    part.TryGetComponent<MeshRenderer>(out var renderer) && renderer.enabled)
                {
                    renderer.enabled = false;
                    HiddenHairParts++;
                }
            }
        }

        public void FitPose(GameObject parent, RuntimeAnimatorController controller, PreviewRequest request,
            PreviewReport report, List<Object> owned)
        {
            if (!CreateInstance(parent.transform.position))
                throw new InvalidOperationException("缺少女性姿势预览模特。");
            instance.transform.SetParent(parent.transform, false);
            ShowOutfit();
            instance.SetActive(true);
            var skeleton = instance.transform.GetChild(0);
            report.poseClip = FemalePose.Sample(skeleton, controller, request.poseState);
            PoseFrontYaw = FemalePose.FrontYaw(skeleton);
            report.poseSkinnedRenderers = FemalePose.Bake(instance.transform, skeleton, owned);
            ShowInstance();
            report.mannequinSkinShaders = ApplySkin(request, owned);
        }

        private void ShowOutfit()
        {
            foreach (Transform part in instance.transform)
            {
                if (!IsOutfitPart(part.name) || !part.TryGetComponent<MeshRenderer>(out var renderer)) continue;
                renderer.enabled = true;
                VisibleOutfitParts++;
            }
        }

        private static Dictionary<string, Transform> IndexBones(Transform skeleton)
        {
            var rig = new Dictionary<string, Transform>(StringComparer.Ordinal);
            foreach (var bone in skeleton.GetComponentsInChildren<Transform>(true))
                rig.TryAdd(bone.name, bone);
            return rig;
        }

        private HashSet<Transform> FindAdditionalBones(Transform garment, Dictionary<string, Transform> rig, TextAsset asset)
        {
            var attached = new HashSet<Transform>();
            if (!asset) return attached;
            using var lines = new StringReader(asset.text);
            string line;
            while ((line = lines.ReadLine()) != null)
            {
                var fields = line.Split('\t');
                if (fields[0] != garment.name) continue;
                var names = new HashSet<string>(fields.Skip(1), StringComparer.Ordinal);
                Collect(garment);
                break;

                // A registered root carries its descendants and keeps the prefab's local transform.
                void Collect(Transform parent)
                {
                    foreach (Transform child in parent)
                    {
                        if (child == instance.transform) continue;
                        if (!names.Contains(child.name) || !rig.TryGetValue(parent.name, out var target))
                        {
                            Collect(child);
                            continue;
                        }
                        additionalBones.Add(new AdditionalBone
                        {
                            bone = child, originalParent = parent, originalIndex = child.GetSiblingIndex(), fittedParent = target
                        });
                        attached.UnionWith(child.GetComponentsInChildren<Transform>(true));
                    }
                }
            }
            return attached;
        }

        private void BindRenderers(GameObject part, Dictionary<string, Transform> rig, bool requireMajority,
            HashSet<Transform> attached = null)
        {
            foreach (var renderer in part.GetComponentsInChildren<SkinnedMeshRenderer>())
            {
                if (!renderer.enabled || !renderer.sharedMesh) continue;
                var original = renderer.bones;
                var fitted = (Transform[])original.Clone();
                int matched = 0;
                for (int i = 0; i < fitted.Length; i++)
                {
                    var bone = original[i];
                    if (!bone) continue;
                    if (attached?.Contains(bone) == true)
                    {
                        matched++;
                    }
                    else if (rig.TryGetValue(bone.name, out var target))
                    {
                        fitted[i] = target;
                        matched++;
                    }
                }
                if (matched == 0 || (requireMajority && matched * 2 < original.Length)) continue;
                renderer.quality = SkinQuality.Bone4;
                bindings.Add(new Binding { renderer = renderer, original = original, fitted = fitted });
            }
        }

        private bool ShowInstance()
        {
            SetVisible(true);
            var head = instance.transform.Find("o_head");
            if (head && head.TryGetComponent<MeshRenderer>(out var headRenderer)) HeadBounds = headRenderer.bounds;
            var body = instance.transform.Find("o_body_cf");
            if (body && body.TryGetComponent<MeshRenderer>(out var bodyRenderer)) BodyBounds = bodyRenderer.bounds;
            return true;
        }

        public void SetVisible(bool visible)
        {
            if (!instance) return;
            if (hair) hair.SetParent(visible ? hairAnchor : hairParent, false);
            foreach (var entry in additionalBones)
            {
                if (!entry.bone) continue;
                var parent = visible ? entry.fittedParent : entry.originalParent;
                if (entry.bone.parent == parent) continue;
                entry.bone.SetParent(parent, false);
                if (!visible) entry.bone.SetSiblingIndex(entry.originalIndex);
            }
            foreach (var binding in bindings)
                if (binding.renderer) binding.renderer.bones = visible ? binding.fitted : binding.original;
            instance.SetActive(visible);
        }

        public string[] ApplySkin(PreviewRequest request, List<Object> owned)
        {
            const string bodyAsset = "assets/illusion/assetbundle/prefabs/chara/base/mm_base/cf_m_skin_body_00.mat";
            const string faceAsset = "assets/illusion/assetbundle/prefabs/chara/30/fo_head_30/cf_m_skin_head_02.mat";
            var face = instance.transform.Find("o_head")?.GetComponent<MeshRenderer>();
            var body = instance.transform.Find("o_body_cf")?.GetComponent<MeshRenderer>();
            string[] fallback = { face?.sharedMaterial.shader.name ?? "", body?.sharedMaterial.shader.name ?? "" };
            if (!face || !body) return fallback;
            try
            {
                var faceSource = LoadSkin(request.mannequinFaceBundle, faceAsset, "cf_m_skin_head_02", "AIT/Skin True Face", owned);
                var bodySource = LoadSkin(request.mannequinBodyBundle, bodyAsset, "cf_m_skin_body_00", "AIT/Skin True", owned);
                if (!faceSource || !bodySource) return fallback;
                var maps = LoadSkinMaps();
                var faceMaterial = MakeSkin(faceSource, face.sharedMaterial.mainTexture, maps?[0], owned);
                var bodyMaterial = MakeSkin(bodySource, body.sharedMaterial.mainTexture, maps?[1], owned);
                face.sharedMaterial = faceMaterial;
                body.sharedMaterial = bodyMaterial;
                return new[] { faceMaterial.shader.name, bodyMaterial.shader.name };
            }
            catch (Exception error)
            {
                Debug.LogWarning("Could not apply HS2 skin materials: " + error.Message);
                return fallback;
            }
        }

        private static Material LoadSkin(string path, string asset, string name, string shaderName, List<Object> owned)
        {
            if (string.IsNullOrEmpty(path) || !File.Exists(path)) return null;
            var bundle = owned.OfType<AssetBundle>().FirstOrDefault(candidate => candidate && candidate.Contains(asset));
            if (!bundle)
            {
                bundle = AssetBundle.LoadFromFile(path);
                if (bundle) owned.Add(bundle);
            }
            var source = bundle ? bundle.LoadAsset<Material>(name) : null;
            return source && source.shader && source.shader.name == shaderName &&
                source.shader.isSupported && source.passCount > 0 ? source : null;
        }

        private static Material MakeSkin(Material source, Texture color, Texture2D[] maps, List<Object> owned)
        {
            var skin = new Material(source);
            owned.Add(skin);
            skin.SetTexture("_MainTex", color);
            Texture[] neutral = { Texture2D.normalTexture, Texture2D.normalTexture, Texture2D.whiteTexture, Texture2D.blackTexture };
            for (int i = 0; i < SkinMapProperties.Length; i++)
                skin.SetTexture(SkinMapProperties[i], maps == null ? neutral[i] : maps[i]);
            // The baked face albedo already includes the eyebrows and makeup.
            skin.SetTexture("_Texture3", Texture2D.blackTexture);
            skin.SetColor("_Color", Color.white);
            skin.SetFloat("_Gloss", 0.38f);
            skin.SetFloat("_BumpScale", 0.35f);
            skin.SetFloat("_BumpScale2", 0.18f);
            skin.SetFloat("_OcclusionStrength", 0.45f);
            return skin;
        }

        private Texture2D[][] LoadSkinMaps()
        {
            if (skinMaps != null) return skinMaps;
            string path = Path.ChangeExtension(Path.Combine(Application.streamingAssetsPath, FileName), ".skin");
            if (!File.Exists(path)) return null;
            using var reader = new BinaryReader(File.OpenRead(path));
            if (reader.ReadUInt32() != 0x314B5359) throw new InvalidDataException("Invalid mannequin skin asset.");
            var maps = new Texture2D[2][];
            var loaded = new List<Texture2D>();
            try
            {
                for (int part = 0; part < maps.Length; part++)
                {
                    maps[part] = new Texture2D[SkinMapProperties.Length];
                    for (int index = 0; index < maps[part].Length; index++)
                    {
                        bool srgb = reader.ReadBoolean();
                        int length = reader.ReadInt32();
                        if (length <= 0 || length > reader.BaseStream.Length - reader.BaseStream.Position)
                            throw new InvalidDataException("Invalid mannequin skin texture length.");
                        var texture = new Texture2D(2, 2, TextureFormat.RGBA32, true, !srgb)
                        {
                            name = (part == 0 ? "Face " : "Body ") + SkinMapProperties[index],
                            wrapMode = TextureWrapMode.Clamp,
                            filterMode = FilterMode.Trilinear,
                        };
                        loaded.Add(texture);
                        if (!texture.LoadImage(reader.ReadBytes(length), true))
                            throw new InvalidDataException("Invalid mannequin skin texture.");
                        maps[part][index] = texture;
                    }
                }
                if (reader.BaseStream.Position != reader.BaseStream.Length)
                    throw new InvalidDataException("Unexpected mannequin skin data.");
                assets.AddRange(loaded);
                return skinMaps = maps;
            }
            catch
            {
                foreach (var texture in loaded) Object.Destroy(texture);
                throw;
            }
        }

        public void Clear()
        {
            SetVisible(false);
            hair = hairParent = hairAnchor = null;
            HiddenHairParts = 0;
            VisibleOutfitParts = 0;
            bindings.Clear();
            additionalBones.Clear();
            if (instance) Object.Destroy(instance);
            instance = null;
            HeadBounds = default;
            BodyBounds = default;
        }

        public void Dispose()
        {
            Clear();
            if (template) Object.Destroy(template);
            template = null;
            skinMaps = null;
            foreach (var asset in assets)
                if (asset) Object.Destroy(asset);
            assets.Clear();
        }

        private void ReadTemplate(string path)
        {
            using var file = File.OpenRead(path);
            using var reader = new BinaryReader(file);
            if (reader.ReadUInt32() != 0x314B5559) throw new InvalidDataException("Invalid mannequin asset.");
            int boneCount = reader.ReadInt32();
            int textureCount = reader.ReadInt32();
            int materialCount = reader.ReadInt32();
            int meshCount = reader.ReadInt32();
            template = new GameObject("Furuta Yuka template");
            template.SetActive(false);
            var bones = new Transform[boneCount];
            for (int i = 0; i < bones.Length; i++)
            {
                var bone = new GameObject(ReadName(reader)).transform;
                int parent = reader.ReadInt32();
                bone.SetParent(parent < 0 ? template.transform : bones[parent], false);
                bone.localPosition = ReadVector(reader);
                bone.localRotation = new Quaternion(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                bone.localScale = ReadVector(reader);
                bones[i] = bone;
            }

            var textures = new Texture2D[textureCount];
            for (int i = 0; i < textures.Length; i++)
            {
                var texture = new Texture2D(2, 2, TextureFormat.RGBA32, true)
                {
                    wrapModeU = (TextureWrapMode)reader.ReadByte(),
                    wrapModeV = (TextureWrapMode)reader.ReadByte(),
                    filterMode = FilterMode.Trilinear
                };
                assets.Add(texture);
                if (!texture.LoadImage(reader.ReadBytes(reader.ReadInt32()), true))
                    throw new InvalidDataException("Invalid mannequin texture.");
                textures[i] = texture;
            }

            var shader = Shader.Find("Standard");
            if (!shader) throw new InvalidOperationException("Mannequin shader is unavailable.");
            var materials = new Material[materialCount];
            var twoSided = new bool[materialCount];
            for (int i = 0; i < materials.Length; i++)
            {
                var material = new Material(shader) { name = ReadName(reader) };
                assets.Add(material);
                int texture = reader.ReadInt32();
                twoSided[i] = reader.ReadBoolean();
                float cutoff = reader.ReadSingle();
                var color = new Color(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
                if (QualitySettings.activeColorSpace == ColorSpace.Gamma) color = color.gamma;
                material.color = color;
                material.SetFloat("_Glossiness", 0.24f);
                material.mainTexture = texture >= 0 ? textures[texture] : null;
                material.mainTextureScale = ReadUv(reader);
                material.mainTextureOffset = ReadUv(reader);
                if (cutoff >= 0)
                {
                    material.SetFloat("_Mode", 1f);
                    material.SetFloat("_Cutoff", cutoff);
                    material.SetOverrideTag("RenderType", "TransparentCutout");
                    material.EnableKeyword("_ALPHATEST_ON");
                    material.renderQueue = (int)RenderQueue.AlphaTest;
                }
                materials[i] = material;
            }

            for (int i = 0; i < meshCount; i++)
            {
                var part = new GameObject(ReadName(reader));
                part.transform.SetParent(template.transform, false);
                part.layer = part.name == "o_body_cf" ? BodySkinLayer : LightingLayer;
                bool eyelashes = part.name == "o_eyelashes";
                var mesh = new Mesh { name = part.name };
                assets.Add(mesh);
                int count = reader.ReadInt32();
                int sections = reader.ReadInt32();
                var positions = new Vector3[count];
                var normals = new Vector3[count];
                var uv = new Vector2[count];
                var uv2 = new Vector2[count];
                for (int v = 0; v < count; v++) positions[v] = ReadVector(reader);
                for (int v = 0; v < count; v++) normals[v] = ReadVector(reader);
                for (int v = 0; v < count; v++) uv[v] = ReadUv(reader);
                for (int v = 0; v < count; v++) uv2[v] = ReadUv(reader);
                mesh.indexFormat = count > ushort.MaxValue ? IndexFormat.UInt32 : IndexFormat.UInt16;
                mesh.vertices = positions;
                mesh.normals = normals;
                mesh.uv = uv;
                mesh.uv2 = uv2;
                if (eyelashes)
                {
                    // The sprite shader reads vertex tint and renders both sides in one pass.
                    var colors = new Color32[count];
                    Array.Fill(colors, new Color32(255, 255, 255, 255));
                    mesh.colors32 = colors;
                }
                mesh.subMeshCount = sections;
                var slots = new Material[sections];
                for (int slot = 0; slot < sections; slot++)
                {
                    int material = reader.ReadInt32();
                    slots[slot] = materials[material];
                    int indexCount = reader.ReadInt32();
                    int[] triangles = new int[indexCount * (twoSided[material] && !eyelashes ? 2 : 1)];
                    for (int t = 0; t < indexCount; t++) triangles[t] = reader.ReadInt32();
                    for (int t = indexCount; t < triangles.Length; t += 3)
                    {
                        int front = t - indexCount;
                        triangles[t] = triangles[front];
                        triangles[t + 1] = triangles[front + 2];
                        triangles[t + 2] = triangles[front + 1];
                    }
                    mesh.SetTriangles(triangles, slot, false);
                }
                mesh.RecalculateBounds();
                if (part.name is "o_head" or "o_body_cf") mesh.RecalculateTangents();
                part.AddComponent<MeshFilter>().sharedMesh = mesh;
                var renderer = part.AddComponent<MeshRenderer>();
                renderer.enabled = !IsOutfitPart(part.name) && part.name is not ("o_bra_a" or "o_shorts_a");
                if (eyelashes)
                {
                    var blendShader = Shader.Find("Sprites/Default");
                    if (!blendShader) throw new InvalidOperationException("Eyelash transparency shader is unavailable.");
                    for (int slot = 0; slot < slots.Length; slot++)
                    {
                        var original = slots[slot];
                        var lash = new Material(blendShader)
                        {
                            name = original.name,
                            mainTexture = original.mainTexture,
                            color = original.color
                        };
                        assets.Add(lash);
                        slots[slot] = lash;
                    }
                    renderer.shadowCastingMode = ShadowCastingMode.Off;
                    renderer.receiveShadows = false;
                }
                renderer.sharedMaterials = slots;
            }
            if (file.Position != file.Length) throw new InvalidDataException("Unexpected mannequin model data.");
        }

        private static bool IsOutfitPart(string name) => name is "n_top_a" or "n_bot_a" or "n_shoes_00";
        private static string ReadName(BinaryReader reader) => System.Text.Encoding.UTF8.GetString(reader.ReadBytes(reader.ReadInt32()));
        private static Vector3 ReadVector(BinaryReader reader) => new(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
        private static Vector2 ReadUv(BinaryReader reader) => new(reader.ReadSingle(), reader.ReadSingle());
    }
}
