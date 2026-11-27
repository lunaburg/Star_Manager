using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using CharaCustom;
using HarmonyLib;
using UnityEngine;
using UnityEngine.UI;

namespace StarManager.ThumbnailCache
{
    internal static class ThumbnailPatch
    {
        internal static bool Applied;
        private static readonly MethodInfo BindMethod = AccessTools.Method(typeof(ThumbnailCachePlugin), nameof(ThumbnailCachePlugin.Bind));

        internal static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> original)
        {
            var code = original.ToList();
            var loads = code.Select((instruction, index) => new { instruction, index }).Where(x => IsTextureLoad(x.instruction)).ToList();
            if (loads.Count != 1) throw new InvalidOperationException("Expected exactly one thumbnail texture load; patch disabled.");
            int call = loads[0].index, start = call - 8;
            if (start < 0 || !IsLocalLoad(code[start]) || code[start + 1].opcode != OpCodes.Ldfld
                || !(code[start + 1].operand is FieldInfo info) || info.FieldType != typeof(CustomSelectInfo)
                || !(code[start + 2].operand is FieldInfo ab) || ab.Name != "assetBundle"
                || !(code[start + 5].operand is FieldInfo tex) || tex.Name != "assetName"
                || code[start + 6].opcode != OpCodes.Ldc_I4_0 || code[start + 7].opcode != OpCodes.Ldstr
                || (string)code[start + 7].operand != "") throw new InvalidOperationException("Unexpected thumbnail load operands; patch disabled.");
            MethodInfo setter = AccessTools.PropertySetter(typeof(Image), "sprite");
            var assignments = Enumerable.Range(call + 1, code.Count - call - 1).Where(i => code[i].Calls(setter)).Take(3).ToList();
            if (assignments.Count != 2 || code[assignments[1] - 1].opcode != OpCodes.Ldnull)
                throw new InvalidOperationException("Unexpected thumbnail assignment branch; patch disabled.");
            int end = assignments[1] + 1;
            if (!code.GetRange(call + 1, end - call - 1).Any(i => i.operand is MethodInfo m && m.DeclaringType == typeof(Sprite) && m.Name == "Create"))
                throw new InvalidOperationException("Sprite creation not found; patch disabled.");
            var removed = new HashSet<Label>(code.GetRange(start, end - start).SelectMany(i => i.labels));
            var firstLabels = new HashSet<Label>(code[start].labels);
            for (int i = 0; i < code.Count; i++)
            {
                if (i >= start && i < end) continue;
                IEnumerable<Label> targets = code[i].operand is Label label ? new[] { label } : code[i].operand as Label[] ?? Array.Empty<Label>();
                if (targets.Any(l => removed.Contains(l) && !firstLabels.Contains(l)))
                    throw new InvalidOperationException("External branch enters thumbnail block; patch disabled.");
            }
            if (code.GetRange(start, end - start).Any(i => i.blocks.Count != 0))
                throw new InvalidOperationException("Exception region intersects thumbnail block; patch disabled.");
            // Reuse the exact private rows[index].imgThumb load already emitted by the game.
            int imageStart = Enumerable.Range(call + 1, assignments[0] - call - 1).FirstOrDefault(i =>
                code[i].opcode == OpCodes.Ldarg_0 && i + 4 < code.Count
                && code[i + 4].operand is FieldInfo f && f.Name == "imgThumb" && f.FieldType == typeof(Image));
            if (imageStart <= call) throw new InvalidOperationException("Thumbnail Image field not found; patch disabled.");
            var replacement = new List<CodeInstruction>();
            for (int i = imageStart; i < imageStart + 5; i++) replacement.Add(new CodeInstruction(code[i].opcode, code[i].operand));
            replacement.Add(new CodeInstruction(code[start].opcode, code[start].operand));
            replacement.Add(new CodeInstruction(OpCodes.Ldfld, info));
            replacement.Add(new CodeInstruction(OpCodes.Call, BindMethod));
            replacement[0].labels.AddRange(code[start].labels);
            code.RemoveRange(start, end - start);
            code.InsertRange(start, replacement);
            Applied = true;
            return code;
        }
        private static bool IsLocalLoad(CodeInstruction instruction)
        {
            return instruction.opcode == OpCodes.Ldloc_0 || instruction.opcode == OpCodes.Ldloc_1
                || instruction.opcode == OpCodes.Ldloc_2 || instruction.opcode == OpCodes.Ldloc_3
                || instruction.opcode == OpCodes.Ldloc || instruction.opcode == OpCodes.Ldloc_S;
        }
        private static bool IsTextureLoad(CodeInstruction instruction)
        {
            var method = instruction.operand as MethodInfo;
            return instruction.opcode == OpCodes.Call && method != null && method.DeclaringType == typeof(CommonLib)
                && method.Name == "LoadAsset" && method.IsGenericMethod && method.GetGenericArguments().SequenceEqual(new[] { typeof(Texture2D) })
                && method.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(string), typeof(string), typeof(bool), typeof(string) });
        }
        internal static void ListPrefix(object __instance, object[] __args)
        {
            try
            {
                if (__args.Length > 0 && __args[0] is IEnumerable<CustomSelectInfo> items)
                    ThumbnailCachePlugin.Instance?.RegisterList(__instance, items);
            }
            catch (Exception ex) { ThumbnailCachePlugin.Instance?.Warn("List prefetch", ex); }
        }
    }
}
