using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;
using BepInEx;
using BepInEx.Configuration;
using CharaCustom;
using HarmonyLib;
using UnityEngine;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace StarManager.ThumbnailCache
{
    [BepInPlugin(Guid, "Star Manager Thumbnail Cache", "0.3.2")]
    [BepInProcess("HoneySelect2.exe")]
    [BepInDependency(Sideloader.Sideloader.GUID, BepInDependency.DependencyFlags.HardDependency)]
    public sealed class ThumbnailCachePlugin : BaseUnityPlugin
    {
        public const string Guid = "star.manager.thumbnailcache";
        internal static ThumbnailCachePlugin Instance;
        private ConfigEntry<string> databasePath, thumbnailRoot;
        private ConfigEntry<int> memoryMiB, prefetchCount, refreshSeconds, nativeReadMiB, nativeReuseMiB, nativeIdleMs, nativeFailureCooldownSeconds, thumbnailMaxSide;
        private ConfigEntry<float> frameBudget;
        private ConfigEntry<bool> pluginEnabled;
        private ConfigEntry<KeyboardShortcut> reloadKey;
        private readonly Dictionary<Image, Binding> bindings = new Dictionary<Image, Binding>();
        private readonly Dictionary<string, Entry> cache = new Dictionary<string, Entry>(StringComparer.Ordinal);
        private readonly Dictionary<object, ListState> lists = new Dictionary<object, ListState>();
        private readonly ImageWorkQueue work = new ImageWorkQueue();
        private readonly ConcurrentQueue<ReadResult> completed = new ConcurrentQueue<ReadResult>();
        private readonly List<ReadResult> prepared = new List<ReadResult>();
        private readonly HashSet<string> decodedKeys = new HashSet<string>(StringComparer.Ordinal);
        private readonly NativeFailureCache nativeFailures = new NativeFailureCache(2048);
        private readonly Dictionary<string, long> nativeFailureKinds = new Dictionary<string, long>(StringComparer.Ordinal);
        private readonly HashSet<string> visibleKeys = new HashSet<string>(StringComparer.Ordinal);
        private readonly List<Image> destroyedBindings = new List<Image>();
        private int preparedPending;
        private readonly AutoResetEvent wake = new AutoResetEvent(false);
        private readonly CancellationTokenSource shutdown = new CancellationTokenSource();
        private readonly Stopwatch timer = Stopwatch.StartNew();
        private Thread worker;
        private Harmony harmony;
        private RuntimeCatalog runtime;
        private AsyncNativeThumbnail nativeLoader;
        private NativeThumbnailResult pendingNative;
        private volatile DatabaseSnapshot publication;
        private DatabaseSnapshot snapshot;
        private volatile bool stop;
        private volatile bool forceRefresh;
        private long currentFrame;
        private string dbFile, imageRoot, gameRoot;
        private int refreshInterval;
        private volatile int decodeSide;
        private long usedBytes, hits, queued, fallback, decodeCount, redecodedCount, errors, staleResults, nativeStarted, nativeCancelled, nativeFailed, nativeCooldownHits;
        private long pngCount, jpegCount, resizedCount, slowUploads;
        private long preparedCount, updateCount, slowUpdateFrames, cacheDecoded, cacheDecodeMicros, bindCount;
        private double workerDecodeMs, uploadMs, maxUploadMs, updateMs, maxUpdateMs, bindMs, maxBindMs;
        private double nextStats;
        private double lastBindMs, nativeReadMs;
        private string lastWarning;

        internal sealed class Entry
        {
            internal string Key, Bundle, Asset;
            internal CacheRecord Record;
            internal Texture2D Texture;
            internal Sprite Sprite;
            internal bool OwnTexture, Failed, Finished, NativeFailure;
            internal long Bytes, LastFrame;
        }
        private sealed class Binding
        {
            internal CustomSelectInfo Info;
            internal string Key;
            internal double Started;
        }
        private sealed class ListState
        {
            internal CustomSelectInfo[] Items;
            internal Dictionary<string, int> Positions;
            internal int LastPosition = -1;
        }
        internal sealed class ReadResult
        {
            internal string Key;
            internal DecodedThumbnail Image;
            internal string Error;
        }

        internal sealed class NativeFailureCache
        {
            private readonly int capacity;
            private readonly Dictionary<string, double> failures = new Dictionary<string, double>(StringComparer.Ordinal);
            internal NativeFailureCache(int maxEntries) { capacity = Math.Max(1, maxEntries); }
            internal bool Contains(string key, double now, double cooldownMs)
            {
                double failed;
                if (!failures.TryGetValue(key, out failed)) return false;
                if (now - failed < cooldownMs) return true;
                failures.Remove(key);
                return false;
            }
            internal void Remember(string key, double now)
            {
                if (string.IsNullOrEmpty(key)) return;
                if (failures.Count >= capacity && !failures.ContainsKey(key))
                {
                    string oldest = failures.OrderBy(pair => pair.Value).Select(pair => pair.Key).FirstOrDefault();
                    if (oldest != null) failures.Remove(oldest);
                }
                failures[key] = now;
            }
            internal void Clear() { failures.Clear(); }
        }

        private void Awake()
        {
            Instance = this;
            pluginEnabled = Config.Bind("General", "Enabled", true, "Enable maker item thumbnail acceleration. Restart after changing.");
            databasePath = Config.Bind("Cache", "DatabasePath", "", "Absolute path to existing Star Manager star_manager.sqlite. Empty uses STAR_MANAGER_RUNTIME_DIR.");
            thumbnailRoot = Config.Bind("Cache", "ThumbnailDirectory", "", "Existing thumbnails directory. Empty uses thumbnails beside the database.");
            memoryMiB = Config.Bind("Performance", "MemoryMiB", 128, "Approximate plugin-owned texture budget; active images are pinned. Range 16..1024.");
            frameBudget = Config.Bind("Performance", "MainThreadBudgetMs", 2f, "Time between image operations per frame, with at most one raw-image upload. Uploads cannot be interrupted. Range 0.5..8.");
            thumbnailMaxSide = Config.Bind("Performance", "ThumbnailMaxSide", 256, "Worker-decoded PNG/JPEG thumbnail longest side, without upscaling. Range 64..512. Restart after changing.");
            prefetchCount = Config.Bind("Performance", "PrefetchItems", 24, "Nearby image preparation requests, prioritized below bound rows. Range 0..96.");
            refreshSeconds = Config.Bind("Cache", "RefreshSeconds", 60, "Background refresh including image file timestamps and WAL contents. Range 10..600.");
            nativeReadMiB = Config.Bind("Performance", "NativeReadMiB", 512, "Maximum uncompressed bytes for one asynchronous native bundle. Range 32..1024 MiB; not included in texture budget.");
            nativeReuseMiB = Config.Bind("Performance", "NativeReuseMiB", 32, "Retain one bundle payload up to this size to avoid repeated ZIP decompression. CPU memory separate from texture budget. Range 0..128. Restart after changing.");
            nativeIdleMs = Config.Bind("Performance", "NativeIdleMs", 150, "Wait for list bindings to settle before starting a native fallback. Range 0..1000 ms.");
            nativeFailureCooldownSeconds = Config.Bind("Performance", "NativeFailureCooldownSeconds", 30, "Suppress repeated native fallback attempts after a failure. Range 5..600 seconds.");
            reloadKey = Config.Bind("General", "ReloadKey", new KeyboardShortcut(KeyCode.F8), "Refresh database and UAR mapping; does not rebuild Star Manager data.");
            if (!pluginEnabled.Value) return;
            gameRoot = Paths.GameRootPath;
            string configuredRuntime = Environment.GetEnvironmentVariable("STAR_MANAGER_RUNTIME_DIR");
            dbFile = string.IsNullOrWhiteSpace(databasePath.Value)
                ? (string.IsNullOrWhiteSpace(configuredRuntime) ? "" : Path.Combine(configuredRuntime, "star_manager.sqlite")) : databasePath.Value;
            if (string.IsNullOrWhiteSpace(dbFile))
            {
                Logger.LogWarning("Set Cache.DatabasePath to the existing Star Manager database, then restart the game. No patch installed.");
                return;
            }
            try
            {
                dbFile = Path.GetFullPath(dbFile);
                imageRoot = Path.GetFullPath(string.IsNullOrWhiteSpace(thumbnailRoot.Value) ? Path.Combine(Path.GetDirectoryName(dbFile), "thumbnails") : thumbnailRoot.Value);
                refreshInterval = Math.Max(10, Math.Min(600, refreshSeconds.Value));
                decodeSide = Math.Max(64, Math.Min(ThumbnailImageDecoder.MaxThumbnailSide, thumbnailMaxSide.Value));
                nativeLoader = new AsyncNativeThumbnail(gameRoot, nativeReuseMiB.Value);
                harmony = new Harmony(Guid);
                MethodInfo target = AccessTools.Method(typeof(CustomSelectScrollViewInfo), "SetData");
                harmony.Patch(target, transpiler: new HarmonyMethod(typeof(ThumbnailPatch), nameof(ThumbnailPatch.Transpiler)));
                if (!ThumbnailPatch.Applied) throw new InvalidOperationException("Thumbnail patch did not apply.");
                harmony.Patch(AccessTools.Method(typeof(CustomSelectScrollController), "CreateList"),
                    prefix: new HarmonyMethod(typeof(ThumbnailPatch), nameof(ThumbnailPatch.ListPrefix)));
                worker = new Thread(WorkerLoop) { IsBackground = true, Name = "StarManager thumbnails" };
                worker.Start();
                Logger.LogInfo("Thumbnail cache ready; database read-only: " + dbFile + "; game MVID=" + typeof(CustomSelectInfo).Assembly.ManifestModule.ModuleVersionId
                    + "; images=worker WIC PNG/JPEG decode + RGBA resize <=" + decodeSide + "; native fallback=async ZIP read + Unity async bundle/asset; synchronous fallback disabled");
            }
            catch (Exception ex)
            {
                harmony?.UnpatchSelf();
                harmony = null;
                Logger.LogError("Thumbnail acceleration disabled; original game behavior retained: " + ex);
            }
        }

        // Called only from the replacement thumbnail block. Native events and row metadata are untouched.
        internal static void Bind(Image image, CustomSelectInfo info)
        {
            if (Instance == null || image == null || info == null) return;
            try { Instance.BindImage(image, info); }
            catch (Exception ex)
            {
                Instance.Warn("Image binding", ex);
                // Per-image failure must not prevent the rest of SetData from registering native state.
                image.sprite = null;
            }
        }
        private void BindImage(Image image, CustomSelectInfo info)
        {
            double started = timer.Elapsed.TotalMilliseconds;
            try { BindImageCore(image, info); }
            finally
            {
                double elapsed = timer.Elapsed.TotalMilliseconds - started;
                bindMs += elapsed;
                maxBindMs = Math.Max(maxBindMs, elapsed);
                bindCount++;
            }
        }
        private void BindImageCore(Image image, CustomSelectInfo info)
        {
            if (runtime == null) runtime = new RuntimeCatalog();
            var binding = new Binding { Info = info, Started = timer.Elapsed.TotalSeconds };
            bindings[image] = binding; // Overwrites the old identity before any asynchronous completion.
            lastBindMs = timer.Elapsed.TotalMilliseconds;
            image.sprite = null;
            Request(image, binding);
            try { Prefetch(info); }
            catch (Exception ex) { Warn("Prefetch", ex); }
        }
        private void Request(Image image, Binding binding)
        {
            CustomSelectInfo info = binding.Info;
            bool warming = snapshot == null || runtime == null || !runtime.Ready;
            if (warming && timer.Elapsed.TotalSeconds - binding.Started < 2 && runtime?.Error == null) return;
            CacheRecord row = runtime?.Match(snapshot, (int)info.category, info.id, info.assetBundle, info.assetName);
            string key = row == null ? "native|" + info.assetBundle + "|" + info.assetName : row.Key + "|" + row.Version + "|" + row.Path;
            binding.Key = key;
            Entry entry;
            if (!cache.TryGetValue(key, out entry))
            {
                entry = new Entry { Key = key, Record = row, Bundle = info.assetBundle, Asset = info.assetName };
                cache.Add(key, entry);
                queued++;
            }
            entry.LastFrame = currentFrame;
            if (entry.Sprite != null) { image.sprite = entry.Sprite; hits++; return; }
            if (entry.Finished)
            {
                if (!entry.NativeFailure || nativeFailures.Contains(entry.Key, timer.Elapsed.TotalMilliseconds,
                    Math.Max(5, Math.Min(600, nativeFailureCooldownSeconds.Value)) * 1000.0)) return;
                entry.Finished = false;
                entry.NativeFailure = false;
            }
            if (entry.Record != null && !entry.Failed)
            {
                work.Enqueue(key, row.Path, currentFrame, true, 256);
                wake.Set();
            }
        }

        internal void RegisterList(object owner, IEnumerable<CustomSelectInfo> items)
        {
            var array = items.ToArray();
            var positions = new Dictionary<string, int>();
            for (int i = 0; i < array.Length; i++) if (array[i] != null) positions[Local(array[i])] = i;
            if (lists.Count > 24) lists.Clear();
            lists[owner] = new ListState { Items = array, Positions = positions };
        }
        private static string Local(CustomSelectInfo item) { return (int)item.category + ":" + item.id; }
        private void Prefetch(CustomSelectInfo info)
        {
            if (snapshot == null || runtime == null || !runtime.Ready) return;
            foreach (ListState list in lists.Values)
            {
                int position;
                if (!list.Positions.TryGetValue(Local(info), out position)) continue;
                int direction = list.LastPosition <= position ? 1 : -1;
                list.LastPosition = position;
                int count = Math.Max(0, Math.Min(96, prefetchCount.Value));
                for (int n = 1; n <= count; n++)
                {
                    int i = position + direction * n;
                    if (i < 0 || i >= list.Items.Length) break;
                    CustomSelectInfo item = list.Items[i];
                    if (item == null) continue;
                    CacheRecord row = runtime.Match(snapshot, (int)item.category, item.id, item.assetBundle, item.assetName);
                    if (row == null) continue;
                    string key = row.Key + "|" + row.Version + "|" + row.Path;
                    Entry entry;
                    if (!cache.TryGetValue(key, out entry)) cache.Add(key, entry = new Entry { Key = key, Record = row, Bundle = item.assetBundle, Asset = item.assetName });
                    entry.LastFrame = currentFrame;
                    if (entry.Sprite == null && !entry.Failed && !entry.Finished) work.Enqueue(key, row.Path, currentFrame, false, 256);
                }
                wake.Set();
                break;
            }
        }

        private void Update()
        {
            double started = timer.Elapsed.TotalMilliseconds;
            try { UpdateCore(); }
            finally
            {
                double elapsed = timer.Elapsed.TotalMilliseconds - started;
                updateMs += elapsed;
                maxUpdateMs = Math.Max(maxUpdateMs, elapsed);
                updateCount++;
                if (elapsed >= 16) slowUpdateFrames++;
            }
        }

        private void UpdateCore()
        {
            if (harmony == null) return;
            Interlocked.Exchange(ref currentFrame, Time.frameCount);
            if (reloadKey.Value.IsDown())
            {
                Config.Reload();
                forceRefresh = true;
                nativeFailures.Clear();
                nativeLoader.ClearReadCache();
                runtime?.Dispose();
                runtime = new RuntimeCatalog();
                wake.Set();
            }
            bool catalogBecameReady = false;
            if (runtime != null && !runtime.Ready && runtime.Error == null)
            {
                double deadline = timer.Elapsed.TotalMilliseconds + 1;
                do { runtime.Step(); } while (!runtime.Ready && runtime.Error == null && timer.Elapsed.TotalMilliseconds < deadline);
                catalogBecameReady = runtime.Ready;
                if (runtime.Error != null) Logger.LogWarning("Runtime mapping unavailable; thumbnails use native fallback: " + runtime.Error);
            }
            DatabaseSnapshot published = publication;
            bool databaseChanged = published != null && !ReferenceEquals(snapshot, published);
            if (databaseChanged)
            {
                snapshot = published;
                Logger.LogInfo(snapshot.Error == null ? "Database snapshot: " + snapshot.Records.Count + " image entries; ambiguous=" + snapshot.Conflicts.Count : "Database unavailable; native fallback: " + snapshot.Error);
            }
            if (databaseChanged || catalogBecameReady)
            {
                // Rebind only the picture, never repeat SetData/listener registration.
                foreach (var pair in bindings)
                {
                    // An unchanged snapshot is not a reason to clear/rebind every visible image.
                    Entry existing;
                    CacheRecord refreshed;
                    if (!catalogBecameReady && pair.Value.Key != null && cache.TryGetValue(pair.Value.Key, out existing)
                        && (existing.Record != null
                            && snapshot.Records.TryGetValue(existing.Record.Key, out refreshed)
                            && refreshed.Version == existing.Record.Version && refreshed.Path == existing.Record.Path)) continue;
                    if (pair.Key != null) pair.Key.sprite = null;
                    pair.Value.Key = null;
                    pair.Value.Started = timer.Elapsed.TotalSeconds;
                }
            }
            visibleKeys.Clear();
            destroyedBindings.Clear();
            foreach (var pair in bindings)
            {
                Image image = pair.Key;
                if (image == null) { destroyedBindings.Add(image); continue; }
                if (!image.gameObject.activeInHierarchy) continue;
                Binding binding = pair.Value;
                if (binding.Key == null || !cache.ContainsKey(binding.Key)) Request(image, binding);
                Entry entry;
                if (binding.Key != null && cache.TryGetValue(binding.Key, out entry))
                {
                    if (entry.Sprite != null && entry.Texture == null)
                    {
                        Evict(entry); // A scene/resource unload can destroy a borrowed native texture.
                        Request(image, binding);
                        if (binding.Key != null) visibleKeys.Add(binding.Key);
                        continue;
                    }
                    visibleKeys.Add(entry.Key);
                    entry.LastFrame = currentFrame;
                    if (entry.NativeFailure && !nativeFailures.Contains(entry.Key, timer.Elapsed.TotalMilliseconds,
                        Math.Max(5, Math.Min(600, nativeFailureCooldownSeconds.Value)) * 1000.0))
                    {
                        entry.Finished = false;
                        entry.NativeFailure = false;
                    }
                    if (entry.Sprite == null && !entry.Finished && entry.Record != null && !entry.Failed)
                        work.Enqueue(entry.Key, entry.Record.Path, currentFrame, true, 256);
                }
            }
            foreach (Image image in destroyedBindings) bindings.Remove(image);
            double budget = Math.Max(0.5, Math.Min(8, frameBudget.Value));
            double end = timer.Elapsed.TotalMilliseconds + budget;
            bool uploaded = false;
            // A completed visible native image must not starve behind continuous cache prefetch uploads.
            if (pendingNative != null)
            {
                NativeThumbnailResult native = pendingNative;
                pendingNative = null;
                uploaded = native.Image != null;
                CompleteNative(native);
            }
            ReadResult result;
            while (prepared.Count < 4 && completed.TryDequeue(out result))
            {
                prepared.Add(result);
                preparedCount++;
            }
            while (!uploaded && timer.Elapsed.TotalMilliseconds < end && prepared.Count > 0)
            {
                int selected = SelectPrepared(prepared, visibleKeys);
                result = prepared[selected];
                prepared.RemoveAt(selected);
                Interlocked.Decrement(ref preparedPending);
                work.Complete(result.Key);
                Entry entry;
                if (!cache.TryGetValue(result.Key, out entry) || (!IsVisibleDemand(result.Key) && entry.LastFrame < currentFrame - 120)) { staleResults++; continue; }
                if (entry.Sprite != null || entry.Finished) continue;
                if (result.Error != null) { entry.Failed = true; errors++; Warn("Image preparation " + entry.Record?.Path, new IOException(result.Error)); continue; }
                uploaded = true;
                try { Upload(entry, result.Image); }
                catch (Exception ex) { entry.Failed = true; errors++; Warn("Image upload " + entry.Record?.Path, ex); }
            }
            // Poll even during scrolling so cancelled Unity requests can finish and release ownership.
            if (nativeLoader.Busy)
            {
                string activeKey = nativeLoader.Key;
                NativeThumbnailResult native = nativeLoader.Step(IsNativeDemand(activeKey));
                if (native != null) pendingNative = native;
            }
            if (pendingNative != null && (!uploaded || pendingNative.Image == null) && timer.Elapsed.TotalMilliseconds < end)
            {
                NativeThumbnailResult native = pendingNative;
                pendingNative = null;
                CompleteNative(native);
            }
            // Do not load hidden pooled rows or scroll-past entries. No CommonLib.LoadAsset here.
            if (timer.Elapsed.TotalMilliseconds < end)
            {
                if (!nativeLoader.Busy && pendingNative == null && timer.Elapsed.TotalMilliseconds - lastBindMs >= Math.Max(0, Math.Min(1000, nativeIdleMs.Value)))
                {
                    foreach (var pair in bindings)
                    {
                        if (pair.Key == null || !pair.Key.gameObject.activeInHierarchy || !IsNativeDemand(pair.Value.Key)) continue;
                        Entry entry = cache[pair.Value.Key];
                        try
                        {
                            if (nativeFailures.Contains(entry.Key, timer.Elapsed.TotalMilliseconds,
                                Math.Max(5, Math.Min(600, nativeFailureCooldownSeconds.Value)) * 1000.0))
                            {
                                entry.Finished = true;
                                entry.NativeFailure = true;
                                nativeCooldownHits++;
                                continue;
                            }
                            nativeLoader.Begin(entry.Key, entry.Bundle, entry.Asset, Math.Max(32, Math.Min(1024, nativeReadMiB.Value)), decodeSide);
                            nativeStarted++;
                        }
                        catch (Exception ex)
                        {
                            RecordNativeFailure(entry, "source");
                            Warn("Async native source " + entry.Bundle + "/" + entry.Asset, ex);
                        }
                        break;
                    }
                }
            }
            if (Time.frameCount % 30 == 0) Trim();
            if (timer.Elapsed.TotalSeconds >= nextStats)
            {
                nextStats = timer.Elapsed.TotalSeconds + 30;
                LogStats(false);
            }
        }

        private void LogStats(bool final)
        {
            Logger.LogInfo("Thumbnails" + (final ? " final" : "") + " hits=" + hits + " queued=" + queued + " decoded=" + decodeCount + " native=" + fallback
                    + " errors=" + errors + " stale=" + staleResults + " entries=" + cache.Count + " ownedMiB=" + (usedBytes / 1048576)
                    + " nativeStarted=" + nativeStarted + " nativeCancelled=" + nativeCancelled + " nativeFailed=" + nativeFailed
                    + " nativeCooldown=" + nativeCooldownHits
                    + " nativeBusy=" + (nativeLoader.Busy || pendingNative != null ? 1 : 0) + " nativeWallMs=" + nativeReadMs.ToString("F0")
                    + " png=" + pngCount + " jpeg=" + jpegCount + " resized=" + resizedCount
                    + " workerDecodeMs=" + workerDecodeMs.ToString("F1") + " uploadMs=" + uploadMs.ToString("F1")
                    + " maxUploadMs=" + maxUploadMs.ToString("F1") + " slowUploads=" + slowUploads
                    + " prepared=" + preparedCount + " updateCount=" + updateCount + " updateMs=" + updateMs.ToString("F1")
                    + " updateAvgMs=" + (updateCount == 0 ? 0 : updateMs / updateCount).ToString("F2")
                    + " maxUpdateMs=" + maxUpdateMs.ToString("F2") + " slowUpdateFrames=" + slowUpdateFrames
                    + " bindCount=" + bindCount + " bindMs=" + bindMs.ToString("F1") + " maxBindMs=" + maxBindMs.ToString("F2")
                    + " cacheDecoded=" + Interlocked.Read(ref cacheDecoded) + " cacheDecodeMs=" + (Interlocked.Read(ref cacheDecodeMicros) / 1000.0).ToString("F1")
                    + " redecoded=" + Interlocked.Read(ref redecodedCount) + " nativeReadReuse=" + nativeLoader.ReadReuseCount
                    + " nativeFailureKinds=" + string.Join(",", nativeFailureKinds.Select(pair => pair.Key + ":" + pair.Value).ToArray()));
        }

        internal static int SelectPrepared(IList<ReadResult> results, ISet<string> visible)
        {
            for (int i = 0; i < results.Count; i++) if (visible.Contains(results[i].Key)) return i;
            return results.Count == 0 ? -1 : 0;
        }

        private bool IsVisibleDemand(string key)
        {
            return key != null && visibleKeys.Contains(key);
        }

        private void Upload(Entry entry, DecodedThumbnail image)
        {
            if (image == null || image.Width < 1 || image.Height < 1 || image.Width > ThumbnailImageDecoder.MaxThumbnailSide
                || image.Height > ThumbnailImageDecoder.MaxThumbnailSide || image.Rgba == null
                || image.Rgba.Length != (long)image.Width * image.Height * 4) throw new IOException("Invalid prepared RGBA thumbnail");
            Texture2D texture = null;
            Sprite sprite = null;
            double start = timer.Elapsed.TotalMilliseconds;
            try
            {
                texture = new Texture2D(image.Width, image.Height, TextureFormat.RGBA32, false);
                texture.LoadRawTextureData(image.Rgba);
                texture.Apply(false, true); // Upload bounded raw pixels and release Unity's CPU copy.
                texture.wrapMode = TextureWrapMode.Clamp;
                sprite = Sprite.Create(texture, new Rect(0, 0, texture.width, texture.height), new Vector2(0.5f, 0.5f));
                entry.Texture = texture;
                entry.Sprite = sprite;
                entry.OwnTexture = true;
                entry.Bytes = (long)texture.width * texture.height * 4;
                usedBytes += entry.Bytes;
                entry.Finished = true;
                decodeCount++;
                if (image.Format == "PNG") pngCount++; else jpegCount++;
                if (image.Resized) resizedCount++;
                workerDecodeMs += image.DecodeMs;
                Publish(entry);
            }
            catch
            {
                if (sprite != null) Object.Destroy(sprite);
                if (texture != null) Object.Destroy(texture);
                throw;
            }
            finally
            {
                double elapsed = timer.Elapsed.TotalMilliseconds - start;
                uploadMs += elapsed;
                maxUploadMs = Math.Max(maxUploadMs, elapsed);
                if (elapsed >= 16) slowUploads++;
                ReportSlow("RGBA upload " + image.Width + "x" + image.Height, elapsed);
            }
        }
        private bool IsNativeDemand(string key)
        {
            Entry entry;
            if (key == null || !cache.TryGetValue(key, out entry) || entry.Finished || entry.Sprite != null
                || (entry.Record != null && !entry.Failed)) return false;
            return IsVisibleDemand(key);
        }
        private void CompleteNative(NativeThumbnailResult result)
        {
            nativeReadMs += result.ElapsedMs; // Wall latency includes background work and frame waits, not main-thread CPU.
            if (result.Cancelled || !IsNativeDemand(result.Key))
            {
                nativeCancelled++;
                if (result.Texture != null) Object.Destroy(result.Texture);
                return;
            }
            Entry entry = cache[result.Key];
            try
            {
                if (result.Error != null) throw new IOException(result.Error);
                if (result.Image != null) Upload(entry, result.Image);
                else if (result.Texture != null)
                {
                    Texture2D texture = result.Texture;
                    entry.Sprite = Sprite.Create(texture, new Rect(0, 0, texture.width, texture.height), new Vector2(0.5f, 0.5f));
                    entry.Texture = texture;
                    entry.OwnTexture = true; // Private bundle was unloaded(false); this texture belongs to us.
                    entry.Bytes = (long)texture.width * texture.height * 4; usedBytes += entry.Bytes;
                }
                fallback++;
                Publish(entry);
            }
            catch (Exception ex)
            {
                if (result.Texture != null && entry.Texture != result.Texture) Object.Destroy(result.Texture);
                RecordNativeFailure(entry, result.Error == null ? "upload" : result.FailureKind ?? "unknown");
                Warn("Async native thumbnail [" + (result.FailureKind ?? "upload") + "] " + result.Source + " / " + entry.Asset, ex);
            }
            finally { entry.Finished = true; }
        }
        private void RecordNativeFailure(Entry entry, string kind)
        {
            entry.Finished = true;
            entry.NativeFailure = true;
            nativeFailures.Remember(entry.Key, timer.Elapsed.TotalMilliseconds);
            long count;
            nativeFailureKinds.TryGetValue(kind, out count);
            nativeFailureKinds[kind] = count + 1;
            errors++; nativeFailed++;
        }
        private void Publish(Entry entry)
        {
            foreach (var pair in bindings)
                if (pair.Key != null && pair.Key.gameObject.activeInHierarchy && pair.Value.Key == entry.Key) pair.Key.sprite = entry.Sprite;
        }
        private void Trim()
        {
            long budget = Math.Max(16, Math.Min(1024, memoryMiB.Value)) * 1048576L;
            if (usedBytes <= budget && cache.Count <= 4096) return;
            foreach (Entry entry in PlanEvictions(cache.Values, visibleKeys, usedBytes, budget, 4096, nativeLoader?.Key, pendingNative?.Key))
                Evict(entry);
        }
        internal static List<Entry> PlanEvictions(ICollection<Entry> entries, ISet<string> pinned, long used,
            long budget, int countLimit, string busyKey, string pendingKey)
        {
            var victims = new List<Entry>();
            int count = entries.Count;
            if (used <= budget && count <= countLimit) return victims;
            foreach (Entry entry in entries.OrderBy(e => e.LastFrame))
            {
                if (used <= budget && count <= countLimit) break;
                if (pinned.Contains(entry.Key) || busyKey == entry.Key || pendingKey == entry.Key) continue;
                victims.Add(entry);
                used -= entry.Bytes;
                count--;
            }
            return victims;
        }
        private void Evict(Entry entry)
        {
            cache.Remove(entry.Key);
            foreach (var pair in bindings)
            {
                if (pair.Value.Key != entry.Key) continue;
                if (pair.Key != null && pair.Key.sprite == entry.Sprite) pair.Key.sprite = null;
                pair.Value.Key = null;
            }
            if (entry.Sprite != null) Object.Destroy(entry.Sprite);
            if (entry.OwnTexture && entry.Texture != null) Object.Destroy(entry.Texture);
            usedBytes -= entry.Bytes;
        }
        internal void Warn(string action, Exception ex)
        {
            string message = action + ": " + ex.Message;
            if (message != lastWarning) { lastWarning = message; Logger.LogWarning(message); }
        }
        private void ReportSlow(string operation, double milliseconds)
        {
            if (milliseconds >= 16) Logger.LogDebug(operation + " thumbnail operation took " + milliseconds.ToString("F1") + " ms");
        }

        private void WorkerLoop()
        {
            DateTime nextRefresh = DateTime.MinValue;
            while (!stop)
            {
                if (forceRefresh || DateTime.UtcNow >= nextRefresh)
                {
                    forceRefresh = false;
                    try { publication = CacheDatabase.Read(dbFile, imageRoot, gameRoot); }
                    catch (Exception ex) { publication = new DatabaseSnapshot { Error = ex.Message }; }
                    nextRefresh = DateTime.UtcNow.AddSeconds(refreshInterval);
                }
                if (stop) break;
                if (Volatile.Read(ref preparedPending) >= 4) { wake.WaitOne(20); continue; } // <=4 MiB prepared RGBA, plus one worker image.
                ImageWorkQueue.Ticket ticket = work.Take(Interlocked.Read(ref currentFrame) - 120);
                if (ticket == null) { wake.WaitOne(100); continue; }
                var result = new ReadResult { Key = ticket.Key };
                try
                {
                    var source = new NativeThumbnailSource { File = ticket.Path, Image = true };
                    byte[] bytes = source.Read(ThumbnailImageDecoder.MaxFileMiB, shutdown.Token);
                    if (!work.IsCurrent(ticket, Interlocked.Read(ref currentFrame) - 120)) { work.Complete(ticket.Key); continue; }
                    result.Image = ThumbnailImageDecoder.Decode(bytes, decodeSide, shutdown.Token);
                    Interlocked.Increment(ref cacheDecoded);
                    Interlocked.Add(ref cacheDecodeMicros, (long)(result.Image.DecodeMs * 1000));
                    if (!decodedKeys.Add(ticket.Key)) Interlocked.Increment(ref redecodedCount);
                }
                catch (OperationCanceledException) { work.Complete(ticket.Key); break; }
                catch (Exception ex) { result.Image = null; result.Error = ex.Message; }
                if (stop || !work.IsCurrent(ticket, Interlocked.Read(ref currentFrame) - 120)) { work.Complete(ticket.Key); continue; }
                Interlocked.Increment(ref preparedPending);
                completed.Enqueue(result);
            }
        }
        private void OnDestroy()
        {
            stop = true;
            shutdown.Cancel();
            wake.Set();
            worker?.Join(1000);
            if (harmony != null) LogStats(true);
            harmony?.UnpatchSelf();
            runtime?.Dispose();
            nativeLoader?.Dispose();
            if (pendingNative?.Texture != null) Object.Destroy(pendingNative.Texture);
            pendingNative = null;
            ReadResult discarded;
            while (completed.TryDequeue(out discarded)) { }
            prepared.Clear();
            Interlocked.Exchange(ref preparedPending, 0);
            nativeFailures.Clear();
            // Clear only sprites owned by this plugin before destroying their resources.
            var owned = new HashSet<Sprite>(cache.Values.Where(e => e.Sprite != null).Select(e => e.Sprite));
            foreach (var pair in bindings) if (pair.Key != null && owned.Contains(pair.Key.sprite)) pair.Key.sprite = null;
            foreach (Entry entry in cache.Values.ToArray()) Evict(entry);
            bindings.Clear(); lists.Clear(); work.Clear();
            if (Instance == this) Instance = null;
        }
    }
}
