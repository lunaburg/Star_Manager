using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

namespace StarManager.ThumbnailCache
{
    internal sealed class NativeThumbnailResult
    {
        internal string Key, Error, Source, FailureKind;
        internal DecodedThumbnail Image;
        internal Texture2D Texture;
        internal bool Cancelled;
        internal double ElapsedMs;
    }

    // Exactly one source read or Unity request at a time, including cancelled operations.
    internal sealed class AsyncNativeThumbnail : IDisposable
    {
        private readonly NativeSourceResolver resolver;
        private readonly NativeReadCache readCache;
        private readonly Stopwatch watch = new Stopwatch();
        private CancellationTokenSource cancellation;
        private sealed class PreparedSource
        {
            internal byte[] BundleBytes;
            internal DecodedThumbnail Image;
        }
        private Task<PreparedSource> read;
        private AssetBundleCreateRequest creating;
        private AssetBundleRequest loading;
        private AssetBundle ownedBundle;
        private List<NativeThumbnailSource> sources;
        private int sourceIndex, limit, decodeSide;
        private string key, asset, error, failureKind;
        private bool disposed;
        internal bool Busy => key != null;
        internal string Key => key;
        internal long ReadReuseCount => readCache.Hits;
        internal void ClearReadCache() { readCache.Clear(); }

        internal AsyncNativeThumbnail(string game, int reuseMiB = 32)
        {
            resolver = new NativeSourceResolver(game);
            readCache = new NativeReadCache(Math.Max(0, Math.Min(128, reuseMiB)) * 1048576L);
        }
        internal void Begin(string identity, string bundle, string assetName, int limitMiB, int maximumSide)
        {
            if (Busy || disposed) throw new InvalidOperationException("Native thumbnail loader is busy");
            // Resolve on main thread; the worker receives only copied file/member strings.
            sources = resolver.Resolve(bundle, assetName);
            key = identity; asset = assetName; sourceIndex = 0; limit = limitMiB; error = null;
            failureKind = "provider";
            decodeSide = maximumSide;
            cancellation = new CancellationTokenSource();
            watch.Restart();
        }
        internal NativeThumbnailResult Step(bool wanted)
        {
            if (!Busy) return null;
            if (!wanted) cancellation.Cancel();
            bool cancelled = cancellation.IsCancellationRequested;
            try
            {
                if (loading != null)
                {
                    if (!loading.isDone) return null; // Never access asset before completion.
                    Texture2D texture = cancelled ? null : loading.asset as Texture2D;
                    loading = null;
                    if (texture != null)
                    {
                        ownedBundle.Unload(false); ownedBundle = null;
                        return Finish(texture, null, false);
                    }
                    ReleaseBundle();
                    if (cancelled) return Finish(null, null, true);
                    error = "Texture missing from asynchronous bundle"; failureKind = "texture"; sourceIndex++;
                    return null;
                }
                if (creating != null)
                {
                    if (!creating.isDone) return null; // assetBundle getter can block on incomplete requests.
                    ownedBundle = creating.assetBundle; creating = null;
                    if (cancelled) { ReleaseBundle(); return Finish(null, null, true); }
                    if (ownedBundle == null) { error = "Unity rejected asynchronous thumbnail bundle"; failureKind = "bundle"; sourceIndex++; return null; }
                    // Sideloader uses bundle.name to redirect back into synchronous lazy factories.
                    // This private bundle already represents the selected live provider.
                    ownedBundle.name = "star-thumbnail-private-" + System.Guid.NewGuid().ToString("N");
                    loading = ownedBundle.LoadAssetAsync<Texture2D>(asset);
                    return null;
                }
                if (read != null)
                {
                    if (!read.IsCompleted) return null;
                    Task<PreparedSource> finished = read; read = null;
                    if (cancelled) { var observed = finished.Exception; return Finish(null, null, true); }
                    if (finished.IsFaulted) { error = finished.Exception.GetBaseException().Message; failureKind = "read"; sourceIndex++; return null; }
                    if (finished.IsCanceled) return Finish(null, null, true);
                    PreparedSource prepared = finished.Result;
                    if (prepared.Image != null) return Finish(null, prepared.Image, false);
                    // All ZIP IO and outer decompression has already completed on the worker.
                    creating = AssetBundle.LoadFromMemoryAsync(prepared.BundleBytes);
                    return null;
                }
                if (cancelled) return Finish(null, null, true);
                if (sourceIndex >= sources.Count) return Finish(null, null, false);
                NativeThumbnailSource source = sources[sourceIndex];
                CancellationToken token = cancellation.Token;
                int maximum = source.Image ? ThumbnailImageDecoder.MaxFileMiB : limit;
                int edge = decodeSide;
                read = Task.Run(() =>
                {
                    byte[] bytes = readCache.Read(source, maximum, token);
                    if (source.Image) return new PreparedSource { Image = ThumbnailImageDecoder.Decode(bytes, edge, token) };
                    RandomizeVisibleCab(bytes);
                    token.ThrowIfCancellationRequested();
                    return new PreparedSource { BundleBytes = bytes };
                }, token);
                return null;
            }
            catch (Exception ex)
            {
                failureKind = "request";
                ReleaseBundle(); error = ex.Message; sourceIndex++;
                if (cancelled) return Finish(null, null, true);
                return null;
            }
        }
        // Equivalent visible-header boundary to Sideloader; never edit compressed payload bytes.
        internal static bool RandomizeVisibleCab(byte[] bytes)
        {
            if (bytes == null || bytes.Length < 40) return false;
            string header = Encoding.ASCII.GetString(bytes, 0, Math.Min(1024, bytes.Length));
            int start = header.IndexOf("CAB-", StringComparison.Ordinal), end;
            if (start < 0 || (end = header.IndexOf((char)0, start)) != start + 36) return false;
            for (int i = start + 4; i < end; i++) if (!Uri.IsHexDigit(header[i])) return false;
            byte[] unique = Encoding.ASCII.GetBytes(System.Guid.NewGuid().ToString("N"));
            Buffer.BlockCopy(unique, 0, bytes, start + 4, unique.Length);
            return true;
        }
        private NativeThumbnailResult Finish(Texture2D texture, DecodedThumbnail image, bool cancelled)
        {
            var result = new NativeThumbnailResult { Key = key, Texture = texture, Image = image, Cancelled = cancelled,
                Error = !cancelled && texture == null && image == null ? error ?? "No supported native thumbnail provider" : null,
                Source = sources.Count == 0 ? "unresolved" : sources[Math.Min(sourceIndex, sources.Count - 1)].Description,
                FailureKind = failureKind, ElapsedMs = watch.Elapsed.TotalMilliseconds };
            key = null; sources = null; cancellation.Dispose(); cancellation = null;
            return result;
        }
        private void ReleaseBundle()
        {
            if (ownedBundle != null) ownedBundle.Unload(true);
            ownedBundle = null; loading = null;
        }
        public void Dispose()
        {
            if (disposed) return; disposed = true;
            readCache.Dispose();
            cancellation?.Cancel();
            // Unity operations cannot be cancelled; release only this plugin's bundle when done.
            if (creating != null)
            {
                var pending = creating; creating = null;
                pending.completed += _ => { if (pending.assetBundle != null) pending.assetBundle.Unload(true); };
            }
            if (loading != null && ownedBundle != null)
            {
                AssetBundle bundle = ownedBundle; ownedBundle = null;
                loading.completed += _ => { if (bundle != null) bundle.Unload(true); };
                loading = null;
            }
            ReleaseBundle();
            if (read != null)
            {
                CancellationTokenSource pendingCancellation = cancellation;
                read.ContinueWith(t => { var observed = t.Exception; pendingCancellation.Dispose(); }, TaskScheduler.Default);
                cancellation = null; read = null;
            }
            cancellation?.Dispose(); cancellation = null; key = null;
        }
    }
}
