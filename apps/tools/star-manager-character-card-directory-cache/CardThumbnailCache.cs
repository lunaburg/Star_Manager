using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using BepInEx.Logging;
using CharaCustom;
using StarManager.ThumbnailCache;
using UnityEngine;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace StarManager.CharacterCardDirectoryCache
{
    internal sealed class CardThumbnailCache : IDisposable
    {
        private const int ThumbnailSide = 352;
        private const int PrefetchCount = 24;
        private const int PreparedLimit = 4;
        private const int TextureLimit = 512;
        private const long MemoryBudget = 64L * 1024 * 1024;
        private const double UploadBudgetMs = 2;
        private readonly string femaleRoot, maleRoot;
        private readonly ManualLogSource logger;
        private readonly Thread worker;
        private readonly CancellationTokenSource shutdown = new CancellationTokenSource();
        private readonly object workGate = new object();
        private Queue<CoverKey> pending = new Queue<CoverKey>();
        private HashSet<CoverKey> desired = new HashSet<CoverKey>();
        private readonly List<Prepared> prepared = new List<Prepared>();
        private CoverKey? decoding;
        private readonly Dictionary<RawImage, Binding> bindings = new Dictionary<RawImage, Binding>();
        private readonly Dictionary<CoverKey, Entry> textures = new Dictionary<CoverKey, Entry>();
        private readonly HashSet<Object> ownedTextures = new HashSet<Object>();
        private readonly Dictionary<CoverKey, int> retryAfter = new Dictionary<CoverKey, int>();
        private readonly List<RawImage> inactive = new List<RawImage>();
        private CustomCharaScrollController.ScrollData[] list;
        private int perRow, rowIndex = -1, direction = 1;
        private bool demandChanged;
        private long stamp, textureBytes;
        private int hits, uploads, fallbackUploads, failures, slowUploads, lastLoggedUploads, lastLoggedHits, lastLoggedFailures;
        private double uploadMs, maxUploadMs;
        private float nextLog;

        internal CardThumbnailCache(string gameRoot, ManualLogSource logger)
        {
            this.logger = logger;
            femaleRoot = CardDirectorySnapshot.Normalize(Path.Combine(gameRoot, "UserData", "chara", "female"));
            maleRoot = CardDirectorySnapshot.Normalize(Path.Combine(gameRoot, "UserData", "chara", "male"));
            worker = new Thread(WorkerLoop) { IsBackground = true, Name = "Star Manager character-card covers" };
            worker.Start();
        }

        internal bool Owns(Object texture) => ownedTextures.Contains(texture);

        internal bool Bind(RawImage image, CustomCharaFileInfo card, Texture placeholder)
        {
            if (!image || !TryGetKey(card, out CoverKey key)) return false;

            if (bindings.TryGetValue(image, out Binding existing)
                && existing.Key.Equals(key) && ReferenceEquals(image.texture, existing.Displayed)) return true;

            Texture previous = image.texture;
            if (previous && previous != placeholder && !Owns(previous)) Object.Destroy(previous);
            var binding = new Binding { Key = key, Placeholder = placeholder, Demand = ++stamp, Active = image.isActiveAndEnabled };
            bindings[image] = binding;
            ShowCachedTexture(image, binding);
            demandChanged = true;
            return true;
        }

        private void ShowCachedTexture(RawImage image, Binding binding)
        {
            binding.Displayed = binding.Placeholder;
            if (binding.Active && textures.TryGetValue(binding.Key, out Entry entry) && entry.Texture)
            {
                entry.LastUse = ++stamp;
                binding.Displayed = entry.Texture;
                hits++;
            }
            image.texture = binding.Displayed;
        }

        internal void Unbind(RawImage image)
        {
            if (bindings.Remove(image)) demandChanged = true;
        }

        internal void ObserveRow(CustomCharaScrollController.ScrollData[] items, int countPerRow, int index)
        {
            if (items == null || countPerRow < 1 || index < 0) return;
            if (ReferenceEquals(items, list) && index == rowIndex) return;
            direction = ReferenceEquals(items, list) && index < rowIndex ? -1 : 1;
            list = items;
            perRow = countPerRow;
            rowIndex = index;
            demandChanged = true;
        }

        internal void Update()
        {
            if (bindings.Count == 0 && !demandChanged) return;
            foreach (var pair in bindings)
            {
                if (!pair.Key || !ReferenceEquals(pair.Key.texture, pair.Value.Displayed))
                {
                    inactive.Add(pair.Key);
                    continue;
                }
                bool active = pair.Key.isActiveAndEnabled;
                if (pair.Value.Active == active) continue;
                pair.Value.Active = active;
                if (active) pair.Value.Demand = ++stamp;
                ShowCachedTexture(pair.Key, pair.Value);
                demandChanged = true;
            }
            foreach (RawImage image in inactive) Unbind(image);
            inactive.Clear();
            if (demandChanged) PublishDemand();

            long started = Stopwatch.GetTimestamp();
            // Limit the number as well as the time. Unity uploads are synchronous once started.
            for (int i = 0; i < 2 && ElapsedMs(started) < UploadBudgetMs; i++)
            {
                Prepared result = TakePrepared();
                if (result == null) break;
                Upload(result);
            }
            Evict();
            LogStats();
        }

        private void PublishDemand()
        {
            demandChanged = false;
            var next = new List<CoverKey>();
            var wanted = new HashSet<CoverKey>();
            int now = Environment.TickCount;
            if (bindings.Count == 0)
            {
                list = null;
                rowIndex = -1;
            }
            var visible = bindings.Values.Where(binding => binding.Active).OrderByDescending(binding => binding.Demand).ToArray();
            foreach (Binding binding in visible)
                AddDemand(binding.Key, now, next, wanted);
            if (visible.Length != 0 && list != null)
            {
                int start = direction > 0 ? (rowIndex + 1) * perRow : rowIndex * perRow - 1;
                for (int step = 0, index = start; step < PrefetchCount && index >= 0 && index < list.Length; step++, index += direction)
                {
                    if (TryGetKey(list[index]?.info, out CoverKey key)) AddDemand(key, now, next, wanted);
                }
            }

            lock (workGate)
            {
                desired = wanted;
                prepared.RemoveAll(result => !wanted.Contains(result.Key));
                pending = new Queue<CoverKey>(next.Where(key => (!decoding.HasValue || !key.Equals(decoding.Value))
                    && !prepared.Any(result => result.Key.Equals(key))));
                Monitor.PulseAll(workGate);
            }
        }

        private void AddDemand(CoverKey key, int now, List<CoverKey> next, HashSet<CoverKey> wanted)
        {
            if (textures.ContainsKey(key) || (retryAfter.TryGetValue(key, out int retry) && unchecked(now - retry) < 0)) return;
            if (wanted.Add(key)) next.Add(key);
        }

        private Prepared TakePrepared()
        {
            lock (workGate)
            {
                if (prepared.Count == 0) return null;
                int index = prepared.FindIndex(result => bindings.Values.Any(binding => binding.Active && binding.Key.Equals(result.Key)));
                if (index < 0) index = 0;
                Prepared next = prepared[index];
                prepared.RemoveAt(index);
                Monitor.PulseAll(workGate);
                return next;
            }
        }

        private void WorkerLoop()
        {
            CancellationToken cancellation = shutdown.Token;
            while (true)
            {
                CoverKey key;
                lock (workGate)
                {
                    while (!cancellation.IsCancellationRequested && (pending.Count == 0 || prepared.Count >= PreparedLimit))
                        Monitor.Wait(workGate);
                    if (cancellation.IsCancellationRequested) return;
                    key = pending.Dequeue();
                    decoding = key;
                }

                var result = new Prepared { Key = key };
                byte[] bytes = null;
                try
                {
                    if (key.IsCurrent())
                        bytes = CardCover.Read(key.Path, ThumbnailImageDecoder.MaxFileMiB * 1024 * 1024);
                    if (bytes != null && key.IsCurrent())
                    {
                        ThumbnailImageDecoder.Inspect(bytes);
                        try { result.Image = ThumbnailImageDecoder.Decode(bytes, ThumbnailSide, cancellation); }
                        catch (OperationCanceledException) { return; }
                        catch (Exception) { result.NativePng = bytes; }
                    }
                }
                catch (Exception) { }

                lock (workGate)
                {
                    decoding = null;
                    if (cancellation.IsCancellationRequested) return;
                    if (desired.Contains(key)) prepared.Add(result);
                }
            }
        }

        private void Upload(Prepared result)
        {
            Texture2D texture = null;
            long started = Stopwatch.GetTimestamp();
            try
            {
                if (result.Image != null)
                {
                    DecodedThumbnail image = result.Image;
                    texture = new Texture2D(image.Width, image.Height, TextureFormat.RGBA32, false);
                    texture.LoadRawTextureData(image.Rgba);
                    texture.Apply(false, true);
                }
                else if (result.NativePng != null && bindings.Values.Any(binding => binding.Active && binding.Key.Equals(result.Key)))
                {
                    texture = PngAssist.ChangeTextureFromByte(result.NativePng, 0, 0, TextureFormat.RGBA32, false);
                    fallbackUploads++;
                }

                if (!texture)
                {
                    RegisterFailure(result.Key);
                    return;
                }

                texture.wrapMode = TextureWrapMode.Clamp;
                long bytes = (long)texture.width * texture.height * 4;
                textures.Add(result.Key, new Entry { Texture = texture, Bytes = bytes, LastUse = ++stamp });
                ownedTextures.Add(texture);
                textureBytes += bytes;
                foreach (var pair in bindings)
                {
                    Binding binding = pair.Value;
                    if (!binding.Active || !binding.Key.Equals(result.Key)) continue;
                    pair.Key.texture = texture;
                    binding.Displayed = texture;
                }
                uploads++;
                double elapsed = ElapsedMs(started);
                uploadMs += elapsed;
                maxUploadMs = Math.Max(maxUploadMs, elapsed);
                if (elapsed >= 16) slowUploads++;
            }
            catch (Exception ex)
            {
                if (texture && !Owns(texture)) Object.Destroy(texture);
                RegisterFailure(result.Key);
                logger.LogDebug("Character-card thumbnail upload failed: " + ex.Message);
            }
        }

        private void RegisterFailure(CoverKey key)
        {
            if (retryAfter.Count >= TextureLimit) retryAfter.Clear();
            retryAfter[key] = unchecked(Environment.TickCount + 30000);
            failures++;
        }

        private void Evict()
        {
            if (textureBytes <= MemoryBudget && textures.Count <= TextureLimit) return;
            var pinned = new HashSet<CoverKey>(bindings.Values.Where(binding => binding.Active).Select(binding => binding.Key));
            foreach (var item in textures.OrderBy(pair => pair.Value.LastUse).ToArray())
            {
                if (textureBytes <= MemoryBudget && textures.Count <= TextureLimit) break;
                if (pinned.Contains(item.Key)) continue;
                textures.Remove(item.Key);
                ownedTextures.Remove(item.Value.Texture);
                textureBytes -= item.Value.Bytes;
                Object.Destroy(item.Value.Texture);
            }
        }

        private bool TryGetKey(CustomCharaFileInfo card, out CoverKey key)
        {
            key = default;
            if (string.IsNullOrEmpty(card?.FullPath)) return false;
            try
            {
                string path = Path.GetFullPath(card.FullPath);
                if (!path.EndsWith(".png", StringComparison.OrdinalIgnoreCase)
                    || (!path.StartsWith(femaleRoot, StringComparison.OrdinalIgnoreCase)
                        && !path.StartsWith(maleRoot, StringComparison.OrdinalIgnoreCase))) return false;
                var info = new FileInfo(path);
                if (!info.Exists) return false;
                key = new CoverKey(path, info.Length, info.LastWriteTimeUtc.Ticks);
                return true;
            }
            catch (Exception) { return false; }
        }

        private void LogStats()
        {
            if (Time.realtimeSinceStartup < nextLog
                || (uploads == lastLoggedUploads && hits == lastLoggedHits && failures == lastLoggedFailures)) return;
            nextLog = Time.realtimeSinceStartup + 10;
            lastLoggedUploads = uploads;
            lastLoggedHits = hits;
            lastLoggedFailures = failures;
            logger.LogInfo($"Character-card thumbnails hits={hits} uploads={uploads} native={fallbackUploads} failures={failures}"
                + $" resident={textures.Count} MiB={textureBytes / 1048576d:F1} uploadMs={uploadMs:F1} maxUploadMs={maxUploadMs:F2} slowUploads={slowUploads}");
        }

        private static double ElapsedMs(long started) => (Stopwatch.GetTimestamp() - started) * 1000d / Stopwatch.Frequency;

        public void Dispose()
        {
            shutdown.Cancel();
            lock (workGate) Monitor.PulseAll(workGate);
            if (worker.Join(1000)) shutdown.Dispose();
            foreach (var pair in bindings)
            {
                if (pair.Key && ReferenceEquals(pair.Key.texture, pair.Value.Displayed)) pair.Key.texture = pair.Value.Placeholder;
            }
            bindings.Clear();
            foreach (Object texture in ownedTextures) Object.Destroy(texture);
            ownedTextures.Clear();
            textures.Clear();
        }

        private sealed class Binding
        {
            internal CoverKey Key;
            internal Texture Placeholder, Displayed;
            internal long Demand;
            internal bool Active;
        }

        private sealed class Entry
        {
            internal Texture2D Texture;
            internal long Bytes, LastUse;
        }

        private sealed class Prepared
        {
            internal CoverKey Key;
            internal DecodedThumbnail Image;
            internal byte[] NativePng;
        }

        private readonly struct CoverKey : IEquatable<CoverKey>
        {
            internal readonly string Path;
            private readonly long size, ticks;

            internal CoverKey(string path, long size, long ticks)
            {
                Path = path;
                this.size = size;
                this.ticks = ticks;
            }

            internal bool IsCurrent()
            {
                var info = new FileInfo(Path);
                return info.Exists && info.Length == size && info.LastWriteTimeUtc.Ticks == ticks;
            }

            public bool Equals(CoverKey other) => size == other.size && ticks == other.ticks
                && StringComparer.OrdinalIgnoreCase.Equals(Path, other.Path);
            public override bool Equals(object obj) => obj is CoverKey other && Equals(other);
            public override int GetHashCode() => unchecked((StringComparer.OrdinalIgnoreCase.GetHashCode(Path) * 397 ^ size.GetHashCode()) * 397 ^ ticks.GetHashCode());
        }
    }
}
