using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Threading;
using ICSharpCode.SharpZipLib.Zip;

namespace StarManager.ThumbnailCache
{
    // Immutable strings cross the worker boundary; no Unity object or Sideloader ZipFile does.
    internal sealed class NativeThumbnailSource
    {
        internal string File, Member;
        internal bool Image;
        internal string Description => File + (Member == null ? "" : " :: " + Member);

        internal byte[] Read(int limitMiB, CancellationToken cancellation)
        {
            cancellation.ThrowIfCancellationRequested();
            using (var file = new FileStream(File, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            {
                long length = file.Length, modified = System.IO.File.GetLastWriteTimeUtc(File).Ticks;
                byte[] bytes;
                if (Member == null) bytes = ReadFully(file, file.Length, limitMiB, cancellation);
                else
                {
                    // Independent handle: never race the game's shared SharpZipLib streams.
                    using (var zip = new ZipFile(File))
                    {
                        ZipEntry match = null;
                        foreach (ZipEntry entry in zip)
                        {
                            cancellation.ThrowIfCancellationRequested();
                            if (!string.Equals(entry.Name.Replace('\\', '/'), Member.Replace('\\', '/'), StringComparison.OrdinalIgnoreCase)) continue;
                            if (match != null) throw new IOException("Ambiguous archive member");
                            match = entry;
                        }
                        if (match == null) throw new FileNotFoundException("Thumbnail archive member missing", Member);
                        using (var input = zip.GetInputStream(match)) bytes = ReadFully(input, match.Size, limitMiB, cancellation);
                    }
                }
                cancellation.ThrowIfCancellationRequested();
                if (new FileInfo(File).Length != length || System.IO.File.GetLastWriteTimeUtc(File).Ticks != modified)
                    throw new IOException("Archive changed during thumbnail read");
                return bytes;
            }
        }
        private static byte[] ReadFully(Stream stream, long length, int limitMiB, CancellationToken cancellation)
        {
            if (length <= 0 || length > (long)limitMiB * 1048576 || length > int.MaxValue) throw new IOException("Native thumbnail source exceeds read limit");
            var bytes = new byte[(int)length];
            int offset = 0;
            while (offset < bytes.Length)
            {
                cancellation.ThrowIfCancellationRequested();
                int read = stream.Read(bytes, offset, Math.Min(65536, bytes.Length - offset));
                if (read == 0) throw new EndOfStreamException("Native thumbnail source truncated");
                offset += read;
            }
            return bytes;
        }
    }

    internal sealed class NativeSourceResolver
    {
        private readonly string game;
        private readonly FieldInfo pngList, bundles;
        internal NativeSourceResolver(string gameRoot)
        {
            game = gameRoot;
            var side = typeof(Sideloader.Sideloader);
            pngList = side.GetField("PngList", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public);
            bundles = side.Assembly.GetType("Sideloader.BundleManager", true).GetField("Bundles", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public);
            if (pngList == null || bundles == null) throw new MissingFieldException("Sideloader thumbnail provider fields");
        }
        internal List<NativeThumbnailSource> Resolve(string bundle, string asset)
        {
            string relative = CacheDatabase.Reference(bundle);
            if (!CacheDatabase.IsSafeReference(relative) || string.IsNullOrWhiteSpace(asset)) throw new IOException("Invalid native thumbnail reference");
            var result = new List<NativeThumbnailSource>();
            string png = "abdata/" + relative.Replace(".unity3d", "") + "/" + asset + ".png";
            var images = (IDictionary)pngList.GetValue(null);
            if (images.Contains(png)) result.Add(new NativeThumbnailSource { File = Field<string>(images[png], "FileName"), Member = png, Image = true });
            var providers = (IDictionary)bundles.GetValue(null);
            // Follow the live loader order, including overrides; do not invoke Instance/get_Initialize.
            if (providers.Contains(relative))
            {
                foreach (object lazy in (IEnumerable)providers[relative])
                {
                    var factory = (Delegate)Property(lazy, "Factory");
                    object info = factory.Target;
                    if (info == null || info.GetType().FullName != "Sideloader.BundleLoadInfo")
                        throw new NotSupportedException("Unknown Sideloader bundle factory; synchronous fallback is not allowed");
                    result.Add(new NativeThumbnailSource { File = (string)Property(info, "ArchiveFilename"), Member = (string)Property(info, "BundleFullPath") });
                }
            }
            string physical = Path.Combine(game, "abdata", relative);
            if (System.IO.File.Exists(physical)) result.Add(new NativeThumbnailSource { File = physical });
            return result;
        }
        private static T Field<T>(object value, string name)
        {
            var field = value.GetType().GetField(name, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            return field == null ? throw new MissingFieldException(name) : (T)field.GetValue(value);
        }
        private static object Property(object value, string name)
        {
            var property = value.GetType().GetProperty(name, BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
            return property == null ? throw new MissingMemberException(name) : property.GetValue(value, null);
        }
    }
}
