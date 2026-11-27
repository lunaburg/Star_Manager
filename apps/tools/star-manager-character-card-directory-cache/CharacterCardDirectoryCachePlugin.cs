using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using AIChara;
using BepInEx;
using BepInEx.Configuration;
using HarmonyLib;

namespace StarManager.CharacterCardDirectoryCache
{
    [BepInPlugin(PluginGuid, PluginName, PluginVersion)]
    [BepInProcess("HoneySelect2.exe")]
    public sealed class CharacterCardDirectoryCachePlugin : BaseUnityPlugin
    {
        public const string PluginGuid = "star.manager.charactercarddirectorycache";
        public const string PluginName = "Star Manager Character Card Directory Cache";
        public const string PluginVersion = "0.1.7";
        internal static CharacterCardDirectoryCachePlugin Instance;
        internal CardThumbnailCache Thumbnails { get; private set; }

        private ConfigEntry<bool> configEnabled;
        private ConfigEntry<string> databasePath;
        private ConfigEntry<int> refreshSeconds;
        private Harmony harmony;
        private Harmony thumbnailHarmony;
        private Thread worker;
        private volatile bool stop;
        private volatile CardDirectorySnapshot publication;
        private CardDirectorySnapshot snapshot;
        private string dbPath;

        private void Awake()
        {
            Instance = this;
            configEnabled = Config.Bind("General", "Enabled", true, "Use the Star Manager database for character-card directory metadata.");
            databasePath = Config.Bind("Cache", "DatabasePath", "", "Existing Star Manager star_manager.sqlite. Empty uses STAR_MANAGER_RUNTIME_DIR.");
            refreshSeconds = Config.Bind("Cache", "RefreshSeconds", 60, "Background database refresh interval in seconds.");
            bool thumbnailsEnabled = Config.Bind("Thumbnails", "Enabled", true,
                "Decode character-card list covers on a worker and upload small textures over multiple frames. Restart after changing.").Value;
            if (!configEnabled.Value) return;
            if (thumbnailsEnabled) StartThumbnails();
            dbPath = ResolveDatabasePath(databasePath.Value);
            if (string.IsNullOrWhiteSpace(dbPath))
            {
                Logger.LogWarning("Character-card directory cache disabled: set Cache.DatabasePath or STAR_MANAGER_RUNTIME_DIR.");
                return;
            }
            try
            {
                MethodInfo target = AccessTools.Method(typeof(CharaCustom.CustomCharaFileInfoAssist), "AddList",
                    new[] { typeof(List<CharaCustom.CustomCharaFileInfo>), typeof(string), typeof(byte), typeof(bool), typeof(bool), typeof(bool), typeof(bool), typeof(int).MakeByRefType() });
                if (target == null) throw new MissingMethodException("CharaCustom.CustomCharaFileInfoAssist.AddList");
                if (new[] { "index", "name", "sex", "FullPath", "FileName", "time", "pngData", "data_uuid", "isInSaveData" }
                    .Any(name => typeof(CharaCustom.CustomCharaFileInfo).GetField(name, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic) == null))
                    throw new MissingFieldException("CustomCharaFileInfo directory fields");
                harmony = new Harmony(PluginGuid);
                harmony.Patch(target, prefix: new HarmonyMethod(typeof(CharacterCardDirectoryCachePlugin), nameof(AddListPrefix)));
                worker = new Thread(WorkerLoop) { IsBackground = true, Name = "StarManager card directory cache" };
                worker.Start();
                Logger.LogInfo("Character-card directory cache enabled; database=" + dbPath + "; native click loading remains unchanged.");
            }
            catch (Exception ex)
            {
                harmony?.UnpatchSelf();
                harmony = null;
                Logger.LogError("Character-card directory cache disabled; original directory behavior retained: " + ex);
            }
        }

        private void Update()
        {
            Thumbnails?.Update();
            CardDirectorySnapshot published = publication;
            if (published != null && !ReferenceEquals(snapshot, published))
            {
                snapshot = published;
                Logger.LogInfo(published.Error == null ? "Character-card directory database ready: " + published.Records.Count + " cards." : "Character-card directory database unavailable; native fallback: " + published.Error);
            }
        }

        private void StartThumbnails()
        {
            try
            {
                if (CardThumbnailPatch.SetData == null || CardThumbnailPatch.UpdateRow == null)
                    throw new MissingMethodException("Character-card scroll view methods");
                thumbnailHarmony = new Harmony(PluginGuid + ".thumbnails");
                Thumbnails = new CardThumbnailCache(BepInEx.Paths.GameRootPath, Logger);
                thumbnailHarmony.Patch(CardThumbnailPatch.SetData,
                    transpiler: new HarmonyMethod(typeof(CardThumbnailPatch), nameof(CardThumbnailPatch.Transpiler)));
                thumbnailHarmony.Patch(CardThumbnailPatch.UpdateRow,
                    postfix: new HarmonyMethod(typeof(CardThumbnailPatch), nameof(CardThumbnailPatch.Prefetch)));
                Logger.LogInfo("Character-card list thumbnails enabled: WIC worker, 352 px, frame-budgeted uploads.");
            }
            catch (Exception ex)
            {
                thumbnailHarmony?.UnpatchSelf();
                thumbnailHarmony = null;
                Thumbnails?.Dispose();
                Thumbnails = null;
                Logger.LogWarning("Character-card thumbnail patch unavailable: " + ex);
            }
        }

        private void WorkerLoop()
        {
            int seconds = Math.Max(10, Math.Min(600, refreshSeconds.Value));
            while (!stop)
            {
                try { publication = CardDirectorySnapshot.Read(dbPath, BepInEx.Paths.GameRootPath); }
                catch (Exception ex) { publication = new CardDirectorySnapshot { Error = ex.Message }; }
                if (stop) break;
                Thread.Sleep(TimeSpan.FromSeconds(seconds));
            }
        }

        private string ResolveDatabasePath(string configured)
        {
            if (!string.IsNullOrWhiteSpace(configured)) return Path.GetFullPath(configured.Trim());
            string runtime = Environment.GetEnvironmentVariable("STAR_MANAGER_RUNTIME_DIR");
            if (!string.IsNullOrWhiteSpace(runtime)) return Path.Combine(runtime, "star_manager.sqlite");
            return "";
        }

        private static bool AddListPrefix(
            List<CharaCustom.CustomCharaFileInfo> _list,
            string path,
            byte sex,
            bool useMyData,
            bool useDownload,
            bool preset,
            bool _isFindSaveData,
            ref int idx)
        {
            CharacterCardDirectoryCachePlugin plugin = Instance;
            if (plugin == null || plugin.snapshot == null || plugin.snapshot.Error != null || _list == null || string.IsNullOrWhiteSpace(path)) return true;
            // The game also passes useDownload=true for the normal local UserData
            // browser. The database/file checks below already constrain the cache
            // to indexed local PNGs, so only preset lists must retain native loading.
            if (preset)
            {
                plugin.Logger.LogInfo("Character-card directory cache fallback: preset=" + preset
                    + " useDownload=" + useDownload
                    + " useMyData=" + useMyData
                    + " isFindSaveData=" + _isFindSaveData
                    + " path=" + path);
                return true;
            }
            try
            {
                List<CardDirectoryRecord> records;
                string reason;
                if (!plugin.snapshot.TryGetDirectory(path, sex, out records, out reason))
                {
                    plugin.Logger.LogInfo("Character-card directory cache fallback: " + reason + " path=" + path + " sex=" + sex);
                    return true;
                }
                int current = idx;
                var entries = new List<CharaCustom.CustomCharaFileInfo>(records.Count);
                foreach (CardDirectoryRecord record in records)
                {
                    byte[] cover = CardCover.Read(record.Path);
                    if (cover == null || cover.Length == 0)
                    {
                        plugin.Logger.LogInfo("Character-card directory cache fallback: cover-unavailable path=" + record.Path);
                        return true;
                    }
                    var info = new CharaCustom.CustomCharaFileInfo();
                    Set(info, "index", ++current);
                    Set(info, "name", record.Name);
                    Set(info, "sex", (int)record.Sex);
                    Set(info, "FullPath", record.Path);
                    Set(info, "FileName", record.FileName);
                    Set(info, "time", record.ModifiedUtc);
                    Set(info, "pngData", cover);
                    Set(info, "data_uuid", record.Uid);
                    Set(info, "isInSaveData", false);
                    entries.Add(info);
                }
                _list.AddRange(entries);
                idx = current;
                plugin.Logger.LogInfo("Character-card directory cache hit: cards=" + records.Count + " path=" + path + " sex=" + sex);
                return false;
            }
            catch (Exception ex)
            {
                plugin.Logger.LogWarning("Character-card directory cache fallback: prefix-error " + ex.GetType().Name + " path=" + path);
                return true;
            }
        }

        private static void Set(CharaCustom.CustomCharaFileInfo target, string name, object value)
        {
            FieldInfo field = typeof(CharaCustom.CustomCharaFileInfo).GetField(name, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            if (field == null) throw new MissingFieldException(typeof(CharaCustom.CustomCharaFileInfo).FullName, name);
            if (value == null || field.FieldType.IsInstanceOfType(value)) field.SetValue(target, value);
            else if (field.FieldType == typeof(int) && value is byte) field.SetValue(target, (int)(byte)value);
            else field.SetValue(target, Convert.ChangeType(value, field.FieldType));
        }

        private void OnDestroy()
        {
            stop = true;
            if (worker != null && worker.IsAlive) worker.Join(1000);
            thumbnailHarmony?.UnpatchSelf();
            Thumbnails?.Dispose();
            harmony?.UnpatchSelf();
            if (Instance == this) Instance = null;
        }
    }
}
