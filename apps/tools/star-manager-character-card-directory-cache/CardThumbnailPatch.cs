using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using CharaCustom;
using HarmonyLib;
using UnityEngine;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace StarManager.CharacterCardDirectoryCache
{
    internal static class CardThumbnailPatch
    {
        internal static readonly MethodInfo SetData = AccessTools.Method(typeof(CustomCharaScrollViewInfo), "SetData");
        internal static readonly MethodInfo UpdateRow = AccessTools.Method(typeof(CustomCharaScrollController), "OnUpdate");
        private static CardThumbnailCache Cache => CharacterCardDirectoryCachePlugin.Instance?.Thumbnails;

        internal static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> instructions)
        {
            var code = instructions.ToList();
            MethodInfo convert = AccessTools.Method(typeof(PngAssist), nameof(PngAssist.ChangeTextureFromByte));
            MethodInfo getter = AccessTools.PropertyGetter(typeof(RawImage), nameof(RawImage.texture));
            MethodInfo setter = AccessTools.PropertySetter(typeof(RawImage), nameof(RawImage.texture));
            MethodInfo destroy = AccessTools.Method(typeof(Object), nameof(Object.Destroy), new[] { typeof(Object) });
            FieldInfo rows = AccessTools.Field(typeof(CustomCharaScrollViewInfo), "rows");
            FieldInfo empty = AccessTools.Field(typeof(CustomCharaScrollViewInfo), "texEmpty");
            int convertIndex = UniqueCall(code, convert);
            int destroyIndex = UniqueCall(code, destroy);
            int firstGetter = code.FindIndex(instruction => instruction.Calls(getter));
            int start = firstGetter - 5;
            if (start < 0 || convertIndex < firstGetter || destroyIndex <= firstGetter || destroyIndex >= convertIndex
                || convertIndex + 2 >= code.Count || code.Count(instruction => instruction.Calls(setter)) != 2
                || !code[convertIndex + 1].Calls(setter)
                || (code[convertIndex + 2].opcode != OpCodes.Br && code[convertIndex + 2].opcode != OpCodes.Br_S)
                || !(code[convertIndex + 2].operand is Label afterThumbnail)
                || code[start].opcode != OpCodes.Ldarg_0 || !Equals(code[start + 1].operand, rows)
                || code[start + 2].opcode != OpCodes.Ldarg_1 || code[start + 3].opcode != OpCodes.Ldelem_Ref
                || !(code[start + 4].operand is FieldInfo image) || image.Name != "imgThumb" || image.FieldType != typeof(RawImage)
                || empty == null || !typeof(Texture).IsAssignableFrom(empty.FieldType)
                || code.Skip(start).Take(5).Any(instruction => instruction.blocks.Count != 0)
                || code[destroyIndex].blocks.Count != 0)
            {
                throw new InvalidOperationException("Unexpected HS2 character-card thumbnail instructions.");
            }

            code[destroyIndex].operand = AccessTools.Method(typeof(CardThumbnailPatch), nameof(DestroyNative));
            foreach (CodeInstruction instruction in code.Where(instruction => instruction.Calls(setter)))
            {
                instruction.opcode = OpCodes.Call;
                instruction.operand = AccessTools.Method(typeof(CardThumbnailPatch), nameof(AssignNative));
            }
            // Reuse the game's own rows[index].imgThumb load and its join point before RowInfo.info is assigned.
            var guard = code.Skip(start).Take(5).Select(item => new CodeInstruction(item.opcode, item.operand)).ToList();
            guard[0].labels.AddRange(code[start].labels);
            code[start].labels.Clear();
            guard.Add(new CodeInstruction(OpCodes.Ldarg_2));
            guard.Add(new CodeInstruction(OpCodes.Ldarg_0));
            guard.Add(new CodeInstruction(OpCodes.Ldfld, empty));
            guard.Add(new CodeInstruction(OpCodes.Call, AccessTools.Method(typeof(CardThumbnailPatch), nameof(TryBind))));
            guard.Add(new CodeInstruction(OpCodes.Brtrue, afterThumbnail));
            // Both insertions can make an original short jump in the thumbnail block exceed one byte.
            for (int i = start - 1; i <= convertIndex + 2; i++)
            {
                if (code[i].opcode == OpCodes.Brtrue_S) code[i].opcode = OpCodes.Brtrue;
                else if (code[i].opcode == OpCodes.Brfalse_S) code[i].opcode = OpCodes.Brfalse;
                else if (code[i].opcode == OpCodes.Br_S) code[i].opcode = OpCodes.Br;
            }
            var loadOwner = new CodeInstruction(OpCodes.Ldarg_0);
            loadOwner.labels.AddRange(code[destroyIndex].labels);
            code[destroyIndex].labels.Clear();
            code.InsertRange(destroyIndex, new[] { loadOwner, new CodeInstruction(OpCodes.Ldfld, empty) });
            code.InsertRange(start, guard);
            return code;
        }

        private static int UniqueCall(List<CodeInstruction> code, MethodInfo method)
        {
            if (method == null || code.Count(instruction => instruction.Calls(method)) != 1) return -1;
            return code.FindIndex(instruction => instruction.Calls(method));
        }

        private static bool TryBind(RawImage image, CustomCharaScrollController.ScrollData data, Texture placeholder)
        {
            return Cache?.Bind(image, data?.info, placeholder) ?? false;
        }

        private static void DestroyNative(Object texture, Texture placeholder)
        {
            if (texture != placeholder && Cache?.Owns(texture) != true) Object.Destroy(texture);
        }

        private static void AssignNative(RawImage image, Texture texture)
        {
            Cache?.Unbind(image);
            image.texture = texture;
        }

        internal static void Prefetch(int _index, CustomCharaScrollController.ScrollData[] ___scrollerDatas, int ___countPerRow)
        {
            Cache?.ObserveRow(___scrollerDatas, ___countPerRow, _index);
        }
    }
}
