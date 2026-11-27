using System;
using System.IO;
using System.Threading;

namespace StarManager.ThumbnailCache
{
    // Retains one immutable bundle payload. Every caller gets private bytes for CAB rewriting.
    internal sealed class NativeReadCache : IDisposable
    {
        private readonly object gate = new object();
        private readonly long capacity;
        private string cachedKey;
        private long cachedLength, cachedModified, generation, hits;
        private byte[] cachedBytes;
        private bool disposed;
        internal long Hits => Interlocked.Read(ref hits);
        internal NativeReadCache(long maximumBytes) { capacity = Math.Max(0, maximumBytes); }

        internal byte[] Read(NativeThumbnailSource source, int limitMiB, CancellationToken cancellation)
        {
            cancellation.ThrowIfCancellationRequested();
            if (source.Image || capacity == 0) return source.Read(limitMiB, cancellation);
            string key = Path.GetFullPath(source.File) + "\n" + (source.Member ?? "").Replace('\\', '/');
            var before = new FileInfo(source.File);
            long length = before.Length, modified = before.LastWriteTimeUtc.Ticks, epoch;
            byte[] saved = null;
            lock (gate)
            {
                epoch = generation;
                if (!disposed && cachedBytes != null && StringComparer.OrdinalIgnoreCase.Equals(key, cachedKey)
                    && length == cachedLength && modified == cachedModified && cachedBytes.Length <= limitMiB * 1048576L)
                    saved = cachedBytes;
            }
            if (saved != null)
            {
                var copy = (byte[])saved.Clone();
                cancellation.ThrowIfCancellationRequested();
                var after = new FileInfo(source.File);
                if (after.Length == length && after.LastWriteTimeUtc.Ticks == modified)
                {
                    Interlocked.Increment(ref hits);
                    return copy;
                }
            }
            byte[] bytes = source.Read(limitMiB, cancellation);
            if (bytes.LongLength <= capacity)
            {
                var after = new FileInfo(source.File);
                if (after.Length == length && after.LastWriteTimeUtc.Ticks == modified)
                {
                    var immutable = (byte[])bytes.Clone();
                    cancellation.ThrowIfCancellationRequested();
                    lock (gate)
                    {
                        if (!disposed && generation == epoch)
                        {
                            cachedKey = key; cachedLength = length; cachedModified = modified;
                            cachedBytes = immutable;
                        }
                    }
                }
            }
            return bytes;
        }

        internal void Clear()
        {
            lock (gate) { generation++; cachedBytes = null; cachedKey = null; }
        }
        public void Dispose()
        {
            lock (gate) { disposed = true; generation++; cachedBytes = null; cachedKey = null; }
        }
    }
}
