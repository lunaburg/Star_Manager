using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;
using Object = UnityEngine.Object;

namespace StarManager.Unity6Preview
{
    internal static class FemalePose
    {
        public static string Sample(Transform rig, RuntimeAnimatorController controller, string state)
        {
            var animationRoot = rig.Find("p_cf_anim");
            if (!animationRoot) throw new InvalidOperationException("模特缺少女性姿势骨架。");
            var animator = animationRoot.gameObject.AddComponent<Animator>();
            try
            {
                animator.applyRootMotion = false;
                animator.cullingMode = AnimatorCullingMode.AlwaysAnimate;
                animator.runtimeAnimatorController = controller;
                animator.Update(0);
                if (!string.IsNullOrEmpty(state) && state != "0")
                {
                    int hash = Animator.StringToHash(state);
                    if (!animator.HasState(0, hash))
                        hash = Animator.StringToHash(animator.GetLayerName(0) + "." + state);
                    if (!animator.HasState(0, hash))
                    {
                        // A Maker list can name the clip directly, even when its controller uses a different state name.
                        var namedClips = controller.animationClips
                            .Where(clip => clip && clip.name == state).Distinct().Take(2).ToArray();
                        if (namedClips.Length != 1)
                            throw new InvalidOperationException("找不到唯一的姿势状态或动画：" + state);
                        animator.enabled = false;
                        namedClips[0].SampleAnimation(animationRoot.gameObject, 0);
                        return namedClips[0].name;
                    }
                    animator.Play(hash, 0, 0);
                    animator.Update(0);
                }
                var clips = animator.GetCurrentAnimatorClipInfo(0);
                if (clips.Length == 0 || !clips[0].clip)
                    throw new InvalidOperationException("姿势控制器没有可预览的动画。");
                return clips[0].clip.name;
            }
            finally
            {
                animator.enabled = false;
                Object.Destroy(animator);
            }
        }

        public static float FrontYaw(Transform rig)
        {
            var bones = rig.GetComponentsInChildren<Transform>(true);
            var hips = bones.FirstOrDefault(bone => bone.name == "cf_J_Hips");
            var chest = bones.FirstOrDefault(bone => bone.name == "cf_J_Spine03");
            if (!hips || !chest) return 180;
            // The hips and chest give the body's facing even if the head is looking aside.
            var right = hips.right + chest.right;
            if (right.x * right.x + right.z * right.z < 0.001f) right = hips.right;
            return Mathf.Repeat(180 + Mathf.Atan2(-right.z, right.x) * Mathf.Rad2Deg, 360);
        }

        public static int Bake(Transform model, Transform rig, List<Object> owned)
        {
            var path = Path.Combine(Application.streamingAssetsPath, "furuta-yuka.pose");
            if (!File.Exists(path)) throw new InvalidOperationException("缺少女性姿势预览资源。");
            using var reader = new BinaryReader(File.OpenRead(path));
            if (reader.ReadUInt32() != 0x31535059) throw new InvalidDataException("女性姿势预览资源格式无效。");
            var bones = rig.GetComponentsInChildren<Transform>(true);
            var reference = new GameObject("Pose baking renderer");
            reference.transform.SetParent(model, false);
            var skin = reference.AddComponent<SkinnedMeshRenderer>();
            skin.quality = SkinQuality.Bone4;
            skin.forceRenderingOff = true;
            var count = reader.ReadInt32();
            try
            {
                for (int part = 0; part < count; part++)
                {
                    var name = System.Text.Encoding.UTF8.GetString(reader.ReadBytes(reader.ReadInt32()));
                    var target = model.Find(name)?.GetComponent<MeshFilter>();
                    var vertices = reader.ReadInt32();
                    var boneCount = reader.ReadInt32();
                    if (!target || target.sharedMesh.vertexCount != vertices)
                        throw new InvalidDataException("女性姿势网格与模特不匹配：" + name);
                    var binding = new Transform[boneCount];
                    var bindposes = new Matrix4x4[boneCount];
                    for (int i = 0; i < boneCount; i++)
                    {
                        binding[i] = bones[reader.ReadInt32()];
                        for (int row = 0; row < 4; row++)
                            for (int column = 0; column < 4; column++)
                                bindposes[i][row, column] = reader.ReadSingle();
                    }
                    var weights = new BoneWeight[vertices];
                    for (int i = 0; i < vertices; i++)
                    {
                        weights[i] = new BoneWeight
                        {
                            boneIndex0 = reader.ReadInt32(), boneIndex1 = reader.ReadInt32(),
                            boneIndex2 = reader.ReadInt32(), boneIndex3 = reader.ReadInt32(),
                            weight0 = reader.ReadSingle(), weight1 = reader.ReadSingle(),
                            weight2 = reader.ReadSingle(), weight3 = reader.ReadSingle()
                        };
                    }
                    var positions = ReadVectors(reader, vertices);
                    var normals = ReadVectors(reader, vertices);
                    var input = Object.Instantiate(target.sharedMesh);
                    try
                    {
                        input.vertices = positions;
                        input.normals = normals;
                        input.bindposes = bindposes;
                        input.boneWeights = weights;
                        skin.bones = binding;
                        skin.sharedMesh = input;
                        var output = new Mesh { name = name };
                        owned.Add(output);
                        skin.BakeMesh(output, false);
                        output.RecalculateBounds();
                        if (name is "o_head" or "o_body_cf") output.RecalculateTangents();
                        target.sharedMesh = output;
                    }
                    finally { Object.Destroy(input); }
                }
                if (reader.BaseStream.Position != reader.BaseStream.Length)
                    throw new InvalidDataException("女性姿势预览资源有额外数据。");
                return count;
            }
            finally
            {
                skin.sharedMesh = null;
                Object.Destroy(reference);
            }
        }

        private static Vector3[] ReadVectors(BinaryReader reader, int length)
        {
            var vectors = new Vector3[length];
            for (int i = 0; i < length; i++)
                vectors[i] = new Vector3(reader.ReadSingle(), reader.ReadSingle(), reader.ReadSingle());
            return vectors;
        }
    }
}
