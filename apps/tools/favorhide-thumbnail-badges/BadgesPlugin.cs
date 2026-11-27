using System;
using System.Collections.Generic;
using System.Reflection;
using BepInEx;
using BepInEx.Bootstrap;
using BepInEx.Configuration;
using CharaCustom;
using HarmonyLib;
using UnityEngine;
using UnityEngine.UI;

namespace FavorHide.Badges
{
    [BepInPlugin(PluginGuid, "HS2 FavorHide Thumbnail Badges", "1.2.0")]
    [BepInDependency(FavorHideGuid, "1.2.7")]
    [BepInProcess("HoneySelect2")]
    [BepInProcess("HoneySelect2VR")]
    public sealed class BadgesPlugin : BaseUnityPlugin
    {
        internal const string PluginGuid = "star.manager.hs2.favorhide.badges";
        internal const string FavorHideGuid = "com.kumiho.bepinex.hs2.favorhide";
        internal static BadgesPlugin Instance;
        internal FavorHideAdapter Adapter;
        internal ConfigEntry<bool> ShowFavorites;
        internal ConfigEntry<bool> ShowHidden;
        internal ConfigEntry<int> BadgeSize;
        private readonly HashSet<BadgeBinding> bindings = new HashSet<BadgeBinding>();
        private Harmony harmony;
        private FieldInfo rowsField, thumbnailField;
        private bool dirty, warned;

        private void Awake()
        {
            try
            {
                ShowFavorites = Config.Bind("Badges", "Show favorites", true, "Show a gold favorite star; show an empty white star on hover. Click to toggle favorite.");
                ShowHidden = Config.Bind("Badges", "Show hidden", true, "Show an eye on hover; a red slash indicates the item is hidden. Click to toggle hidden.");
                BadgeSize = Config.Bind("Badges", "Size", 22, new ConfigDescription("Badge size in UI pixels.",
                    new AcceptableValueRange<int>(14, 36)));
                ShowFavorites.SettingChanged += SettingsChanged;
                ShowHidden.SettingChanged += SettingsChanged;
                BadgeSize.SettingChanged += SettingsChanged;
                Adapter = new FavorHideAdapter(Chainloader.PluginInfos[FavorHideGuid].Instance.GetType().Assembly);

                Type view = typeof(CustomSelectScrollViewInfo);
                rowsField = AccessTools.Field(view, "rows");
                Type row = rowsField?.FieldType.GetElementType();
                thumbnailField = row == null ? null : AccessTools.Field(row, "imgThumb");
                MethodInfo setData = AccessTools.Method(view, "SetData", new[] { typeof(int),
                    typeof(CustomSelectScrollController.ScrollData), typeof(Action<bool>), typeof(Action<string, int>), typeof(Action) });
                if (rowsField == null || thumbnailField?.FieldType != typeof(Image) || setData == null)
                    throw new MissingMemberException("Unsupported game thumbnail binding layout.");

                Instance = this;
                harmony = new Harmony(PluginGuid);
                // Installed before maker lists are built, so the original list
                // cache, filters and sidebar also accept hair controllers.
                harmony.Patch(Adapter.IsTargetController, postfix: new HarmonyMethod(typeof(BadgesPlugin), nameof(ExtendControllerScope)));
                harmony.Patch(Adapter.SaveFavorites, postfix: new HarmonyMethod(typeof(BadgesPlugin), nameof(CollectionSaved)));
                harmony.Patch(Adapter.SaveHidden, postfix: new HarmonyMethod(typeof(BadgesPlugin), nameof(CollectionSaved)));
                harmony.Patch(setData, postfix: new HarmonyMethod(typeof(BadgesPlugin), nameof(CellBound)));
                Logger.LogInfo("FavorHide thumbnail badges 1.2.0 ready: clothes and hair favorites / hidden filters / sidebar / thumbnail actions.");
            }
            catch (Exception ex)
            {
                harmony?.UnpatchSelf();
                Instance = null;
                Logger.LogError("FavorHide thumbnail badges disabled: " + ex);
                enabled = false;
            }
        }

        private static void CellBound(CustomSelectScrollViewInfo __instance, int __0, CustomSelectScrollController.ScrollData __1)
        {
            BadgesPlugin plugin = Instance;
            if (plugin == null || __instance == null) return;
            try
            {
                Array rows = plugin.rowsField.GetValue(__instance) as Array;
                if (rows == null || __0 < 0 || __0 >= rows.Length) return;
                object row = rows.GetValue(__0);
                if (row == null) return;
                Image image = plugin.thumbnailField.GetValue(row) as Image;
                if (image == null) return;
                BadgeBinding binding = image.GetComponent<BadgeBinding>();
                // Clear pooled overlays when reused outside the supported panels.
                if (!IsSupportedPanel(__instance))
                {
                    if (binding != null) binding.Clear();
                    return;
                }
                if (binding == null && __1?.info == null) return;
                if (binding == null) binding = image.gameObject.AddComponent<BadgeBinding>();
                binding.Bind(plugin, __1?.info);
            }
            catch (Exception ex) { plugin.WarnOnce(ex); }
        }

        private static void ExtendControllerScope(CustomSelectScrollController __0, ref bool __result)
        {
            // Keep results supplied by the original plugin or other patches.
            if (!__result && __0 != null && __0.GetComponentInParent<CvsH_Hair>() != null)
                __result = true;
        }

        private static bool IsSupportedPanel(Component component)
        {
            return component != null && (component.GetComponentInParent<CvsC_Clothes>() != null ||
                component.GetComponentInParent<CvsH_Hair>() != null);
        }

        private static void CollectionSaved() { if (Instance != null) Instance.dirty = true; }
        private void SettingsChanged(object sender, EventArgs args) { dirty = true; }
        internal void Register(BadgeBinding binding) { bindings.Add(binding); }
        internal void Unregister(BadgeBinding binding) { bindings.Remove(binding); }

        private void LateUpdate()
        {
            if (!dirty) return;
            dirty = false;
            foreach (BadgeBinding binding in bindings)
                if (binding != null && binding.isActiveAndEnabled) binding.Refresh();
        }

        internal void WarnOnce(Exception ex)
        {
            if (warned) return;
            warned = true;
            Logger.LogWarning("Could not update a FavorHide badge: " + ex);
        }

        private void OnDestroy()
        {
            harmony?.UnpatchSelf();
            if (ShowFavorites != null) ShowFavorites.SettingChanged -= SettingsChanged;
            if (ShowHidden != null) ShowHidden.SettingChanged -= SettingsChanged;
            if (BadgeSize != null) BadgeSize.SettingChanged -= SettingsChanged;
            foreach (BadgeBinding binding in new List<BadgeBinding>(bindings))
            {
                if (binding == null) continue;
                binding.Clear();
                Destroy(binding);
            }
            bindings.Clear();
            if (Instance == this) Instance = null;
        }
    }
}
