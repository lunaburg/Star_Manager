using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Drawing;
using System.Drawing.Imaging;
using CharaCustom;
using HarmonyLib;

namespace StarManager.ThumbnailCache.Validation
{
    internal static class Program
    {
        private static int Main(string[] args)
        {
            string testRoot = Path.Combine(Path.GetTempPath(), "star-thumbnail-validation-" + System.Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(testRoot);
            try
            {
                TestDatabase(testRoot);
                TestRuntimeMatching();
                TestQueue();
                TestScheduling();
                TestNativeReadReuse(testRoot);
                TestImageDecoder(testRoot);
                TestImageThreadBoundary();
                TestPatch();
                TestSideloaderSurface();
                if (args.Length == 2 && args[0] == "--audit-images") AuditImages(args[1]);
                else if (args.Length == 3)
                {
                    var watch = Stopwatch.StartNew();
                    DatabaseSnapshot snapshot = CacheDatabase.Read(args[0], args[1], args[2]);
                    Console.WriteLine("Existing database: eligible=" + snapshot.Records.Count + " conflicts=" + snapshot.Conflicts.Count + " elapsedMs=" + watch.ElapsedMilliseconds);
                }
                Console.WriteLine("PASS: UTF-8/read-only/WAL, source freshness, duplicate identities, UAR identity matching, provider-independent cache lookup, builtin lookup, in-flight coalescing, visible-result scheduling, failure cooldown, native read reuse/invalidation, PNG/JPEG/resize/RGBA/cancellation/safety, worker decode boundary, and actual game IL replacement.");
                return 0;
            }
            catch (Exception ex) { Console.Error.WriteLine(ex); return 1; }
            finally { Directory.Delete(testRoot, true); }
        }

        private static void TestDatabase(string root)
        {
            string game = Path.Combine(root, "游戏"), images = Path.Combine(root, "thumbnails"), database = Path.Combine(root, "star_manager.sqlite");
            Directory.CreateDirectory(Path.Combine(game, "mods"));
            Directory.CreateDirectory(images);
            string archive = Path.Combine(game, "mods", "模组.zipmod"), image = Path.Combine(images, "中文图.png");
            File.WriteAllBytes(archive, new byte[] { 1, 2, 3 });
            File.WriteAllBytes(image, new byte[] { 4, 5, 6 });
            string time = File.GetLastWriteTimeUtc(archive).ToString("yyyy-MM-dd'T'HH:mm:ss+00:00", CultureInfo.InvariantCulture);
            IntPtr writer;
            Assert(Open(Utf8(database), out writer, 6, IntPtr.Zero) == 0, "Fixture create failed");
            try
            {
                Exec(writer, @"PRAGMA journal_mode=WAL; PRAGMA wal_autocheckpoint=0;
                    CREATE TABLE zipmods(id INTEGER, file_path TEXT, file_size INTEGER, modified_at TEXT, scan_status TEXT);
                    CREATE TABLE mod_items(zipmod_id INTEGER,zipmod_guid TEXT,kind TEXT,item_id TEXT,thumb_ab TEXT,thumb_tex TEXT,thumbnail_cache_path TEXT,updated_at TEXT,parse_status TEXT,item_domain TEXT,thumbnail_status TEXT);
                    CREATE TABLE builtin_items(game_dir_key TEXT,category_no TEXT,item_id TEXT,thumb_ab TEXT,thumb_tex TEXT,thumbnail_cache_path TEXT,updated_at TEXT,item_domain TEXT,thumbnail_status TEXT);");
                Exec(writer, "INSERT INTO zipmods VALUES(1," + Q(archive) + ",3," + Q(time) + ",'ok');");
                string values = "(1,'example.guid','240','100001','example/thumb.unity3d','图标'," + Q(image) + ",'v1','ok','mod','ready')";
                Exec(writer, "INSERT INTO mod_items VALUES" + values + ";");
                Assert(File.Exists(database + "-wal"), "WAL not present");
                using (var reader = new NativeSqlite(database))
                {
                    Assert(reader.Query("SELECT thumb_tex FROM mod_items WHERE item_id=?", "100001")[0][0] == "图标", "UTF8/bind/WAL read mismatch");
                    bool refused = false;
                    try { reader.Execute("DELETE FROM mod_items"); } catch (IOException) { refused = true; }
                    Assert(refused, "Production connection allowed a write");
                }
                DatabaseSnapshot first = CacheDatabase.Read(database, images, game);
                Assert(first.Records.Count == 1, "Valid cache row rejected");
                string version = first.Records.Values.Single().Version;
                File.AppendAllText(image, "changed");
                Assert(CacheDatabase.Read(database, images, game).Records.Values.Single().Version != version, "Same-path image replacement not invalidated");
                Exec(writer, "INSERT INTO mod_items VALUES" + values + ";");
                Assert(CacheDatabase.Read(database, images, game).Conflicts.Count == 1, "Duplicate identity not rejected");
                Exec(writer, "DELETE FROM mod_items WHERE rowid=(SELECT MAX(rowid) FROM mod_items);");
                File.AppendAllText(archive, "modified");
                Assert(CacheDatabase.Read(database, images, game).Records.Count == 0, "Changed source archive accepted");
                string hash = new string('a', 40), builtin = Path.Combine(images, "builtin", "aa", "aa", hash + ".png");
                Directory.CreateDirectory(Path.GetDirectoryName(builtin));
                File.WriteAllBytes(builtin, new byte[] { 1 });
                string old = Path.Combine(root, "old", hash + ".png");
                Assert(CacheDatabase.ResolveImage(old, images, true) == builtin, "Builtin relocated path not resolved");
                Exec(writer, "INSERT INTO builtin_items VALUES(" + Q(Path.GetFullPath(game).ToLowerInvariant()) + ",'240','1','builtin/thumb.unity3d','icon'," + Q(old) + ",'v1','builtin','ready');");
                Assert(CacheDatabase.Read(database, images, game).Records.Values.Single().Builtin, "Builtin database lookup failed");
                Assert(CacheDatabase.Read(database, images, Path.Combine(root, "other-game")).Records.Count == 0, "Wrong game directory accepted");
                Assert(!CacheDatabase.IsSafeReference("../escape.unity3d"), "Unsafe bundle reference accepted");
            }
            finally { Close(writer); }
        }
        private static void TestRuntimeMatching()
        {
            var snapshot = new DatabaseSnapshot();
            var mod = new CacheRecord
            {
                Key = CacheDatabase.Identity("example.guid", 140, 558167), Guid = "example.guid", Category = 140, Slot = 558167,
                ThumbAB = "chara/example", ThumbTex = "thumbnail", Path = "cached.png",
            };
            var builtin = new CacheRecord
            {
                Key = CacheDatabase.Identity("", 240, 1), Guid = "", Category = 240, Slot = 1,
                ThumbAB = "builtin/clothes", ThumbTex = "native_icon", Path = "builtin.png", Builtin = true,
            };
            snapshot.Add(mod);
            snapshot.Add(builtin);

            var mapping = new Dictionary<string, string>(StringComparer.Ordinal);
            RuntimeCatalog.AddMapping(mapping, 140, 100000771, "example.guid", 558167);
            Assert(ReferenceEquals(RuntimeCatalog.Match(snapshot, mapping, 140, 100000771, "abdata/chara/example", "thumbnail"), mod),
                "UAR identity did not match without provider/archive metadata");
            Assert(RuntimeCatalog.Match(snapshot, mapping, 140, 100000771, "chara/example", "other") == null, "Wrong ThumbTex was accepted");
            Assert(RuntimeCatalog.Match(snapshot, mapping, 140, 100000771, "chara/other", "thumbnail") == null, "Wrong ThumbAB was accepted");
            Assert(ReferenceEquals(RuntimeCatalog.Match(snapshot, mapping, 240, 1, "abdata/builtin/clothes", "native_icon"), builtin),
                "Builtin local identity did not match");

            RuntimeCatalog.AddMapping(mapping, 140, 100000771, "other.guid", 558167);
            Assert(RuntimeCatalog.Match(snapshot, mapping, 140, 100000771, "chara/example", "thumbnail") == null,
                "Ambiguous UAR local mapping was accepted");
        }
        private static void TestQueue()
        {
            var queue = new ImageWorkQueue();
            queue.Enqueue("visible", "a", 10, true, 2);
            queue.Enqueue("prefetch", "b", 11, false, 2);
            Assert(queue.Take(0).Key == "visible", "Prefetch outranked visible demand");
            queue.Enqueue("prefetch", "b", 12, true, 2);
            Assert(queue.Take(12).Key == "prefetch", "Demand refresh failed");
            Assert(queue.Take(0) == null, "Duplicate request was not coalesced");
            queue.Enqueue("stale", "a", 1, true, 2);
            Assert(queue.Take(2) == null, "Stale scrolling demand was not cancelled");
            queue.Enqueue("one", "a", 10, true, 1);
            queue.Enqueue("two", "b", 11, true, 1);
            Assert(queue.Take(0).Key == "two", "Bounded queue retained obsolete demand");
            queue.Enqueue("two", "b", 20, true, 1);
            Assert(queue.Take(0) == null, "In-flight read was queued a second time");
            queue.Complete("two");
            queue.Enqueue("two", "b", 21, false, 1);
            var active = queue.Take(0);
            Assert(queue.IsCurrent(active, 21) && !queue.IsCurrent(active, 22), "In-flight age check failed");
            queue.Enqueue("two", "b", 30, true, 1);
            Assert(queue.IsCurrent(active, 30) && active.Visible, "Visible demand did not refresh in-flight work");
            queue.Complete("two");
            Assert(!queue.IsCurrent(active, 0), "Completed work stayed current");
        }

        private static void TestScheduling()
        {
            var results = new List<ThumbnailCachePlugin.ReadResult>
            {
                new ThumbnailCachePlugin.ReadResult { Key = "prefetch" },
                new ThumbnailCachePlugin.ReadResult { Key = "visible" },
                new ThumbnailCachePlugin.ReadResult { Key = "next" },
            };
            var visible = new HashSet<string> { "visible" };
            Assert(ThumbnailCachePlugin.SelectPrepared(results, visible) == 1, "Ready prefetch delayed visible image");
            visible.Clear(); visible.Add("next");
            Assert(ThumbnailCachePlugin.SelectPrepared(results, visible) == 2, "Prepared priority retained old scrolling demand");
            visible.Clear();
            Assert(ThumbnailCachePlugin.SelectPrepared(results, visible) == 0, "Background results lost FIFO order");
            results.Clear();
            Assert(ThumbnailCachePlugin.SelectPrepared(results, visible) == -1, "Empty prepared queue returned an index");

            var entries = new List<ThumbnailCachePlugin.Entry>
            {
                new ThumbnailCachePlugin.Entry { Key = "old", LastFrame = 1, Bytes = 10 },
                new ThumbnailCachePlugin.Entry { Key = "visible", LastFrame = 2, Bytes = 10 },
                new ThumbnailCachePlugin.Entry { Key = "new", LastFrame = 1000, Bytes = 10 },
            };
            visible.Add("visible");
            Assert(ThumbnailCachePlugin.PlanEvictions(entries, visible, 30, 30, 10, null, null).Count == 0,
                "Idle cached image evicted with spare capacity");
            Assert(ThumbnailCachePlugin.PlanEvictions(entries, visible, 30, 20, 10, null, null).Single().Key == "old",
                "Memory pressure did not evict exactly the oldest unpinned image");
            Assert(ThumbnailCachePlugin.PlanEvictions(entries, visible, 30, 0, 10, "old", "new").Count == 0,
                "Visible or in-flight image evicted under memory pressure");
            Assert(ThumbnailCachePlugin.PlanEvictions(entries, visible, 30, 100, 2, null, null).Single().Key == "old",
                "Entry count limit ignored with spare texture memory");

            var failures = new ThumbnailCachePlugin.NativeFailureCache(2);
            failures.Remember("missing", 100);
            Assert(failures.Contains("missing", 129, 30), "Failure cooldown lost retained failure");
            Assert(!failures.Contains("missing", 130, 30), "Expired failure blocked retry");
            failures.Remember("first", 200); failures.Remember("second", 201); failures.Remember("third", 202);
            Assert(!failures.Contains("first", 203, 30) && failures.Contains("second", 203, 30), "Bounded failure cache evicted wrong entry");
            failures.Clear();
            Assert(!failures.Contains("third", 203, 30), "Explicit refresh did not release failure cooldown");
        }

        private static void TestNativeReadReuse(string root)
        {
            string file = Path.Combine(root, "native-reuse.unity3d");
            byte[] original = Encoding.ASCII.GetBytes("UnityFS\0CAB-" + new string('a', 32) + "\0" + new string('x', 64));
            File.WriteAllBytes(file, original);
            var source = new NativeThumbnailSource { File = file };
            using (var reuse = new NativeReadCache(1048576))
            {
                byte[] first = reuse.Read(source, 1, CancellationToken.None);
                Assert(AsyncNativeThumbnail.RandomizeVisibleCab(first), "Native reuse fixture CAB not rewritten");
                byte[] second = reuse.Read(source, 1, CancellationToken.None);
                Assert(reuse.Hits == 1 && second.SequenceEqual(original), "CAB rewrite mutated shared payload");
                second[0] = 0;
                Assert(reuse.Read(source, 1, CancellationToken.None).SequenceEqual(original), "Caller mutated future payload");
                byte[] replacement = (byte[])original.Clone(); replacement[replacement.Length - 1] = 42;
                File.WriteAllBytes(file, replacement);
                File.SetLastWriteTimeUtc(file, DateTime.UtcNow.AddMinutes(1));
                long hits = reuse.Hits;
                Assert(reuse.Read(source, 1, CancellationToken.None).SequenceEqual(replacement) && reuse.Hits == hits,
                    "Same-size replaced native source reused stale payload");
                reuse.Clear();
                reuse.Read(source, 1, CancellationToken.None);
                Assert(reuse.Hits == hits, "Explicit refresh retained native payload");
                bool refused = false;
                try { reuse.Read(source, 0, CancellationToken.None); } catch (IOException) { refused = true; }
                Assert(refused, "Native reuse bypassed caller read limit");
                using (var cancel = new CancellationTokenSource())
                {
                    cancel.Cancel();
                    bool cancelled = false;
                    try { reuse.Read(source, 1, cancel.Token); } catch (OperationCanceledException) { cancelled = true; }
                    Assert(cancelled, "Cached native payload ignored cancellation");
                }
            }
            using (var tooSmall = new NativeReadCache(1))
            {
                tooSmall.Read(source, 1, CancellationToken.None); tooSmall.Read(source, 1, CancellationToken.None);
                Assert(tooSmall.Hits == 0, "Payload exceeded native retention budget");
            }
            Console.WriteLine("Scheduling verified: live visible priority, capacity-only LRU/pinned/in-flight retention, bounded failure expiry/refresh, immutable CAB payload reuse, source freshness, read cap and cancellation.");
        }

        private static void TestImageDecoder(string root)
        {
            using (var bitmap = new Bitmap(2, 2, PixelFormat.Format32bppArgb))
            {
                bitmap.SetPixel(0, 0, Color.Red); bitmap.SetPixel(1, 0, Color.FromArgb(128, 20, 100, 200));
                bitmap.SetPixel(0, 1, Color.Blue); bitmap.SetPixel(1, 1, Color.Transparent);
                byte[] png = Encode(bitmap, ImageFormat.Png);
                DecodedThumbnail image = Task.Run(() => ThumbnailImageDecoder.Decode(png, 256, CancellationToken.None)).GetAwaiter().GetResult();
                Assert(image.Format == "PNG" && image.Width == 2 && image.Height == 2 && !image.Resized, "PNG was upscaled");
                Assert(image.Rgba.Take(4).SequenceEqual(new byte[] { 0, 0, 255, 255 }), "RGBA bottom-left pixel is not blue");
                Assert(image.Rgba.Skip(8).Take(4).SequenceEqual(new byte[] { 255, 0, 0, 255 }), "RGBA top-left pixel is not red");
                Assert(image.Rgba[7] == 0 && image.Rgba[15] == 128, "PNG transparency changed");
                Assert(Math.Abs(image.Rgba[12] - 20) <= 1 && Math.Abs(image.Rgba[13] - 100) <= 1
                    && Math.Abs(image.Rgba[14] - 200) <= 1, "BGRA/straight-alpha channel conversion failed");
                byte[] jpeg = Encode(bitmap, ImageFormat.Jpeg);
                var jpegHeader = ThumbnailImageDecoder.Inspect(jpeg);
                Assert(jpegHeader.Width == 2 && jpegHeader.Height == 2, "JPEG SOF dimensions failed");
                byte[] withApp = jpeg.Take(2).Concat(new byte[] { 255, 225, 0, 4, 0, 0 }).Concat(jpeg.Skip(2)).ToArray();
                Assert(ThumbnailImageDecoder.Inspect(withApp).Format == "JPEG", "JPEG APP metadata was not skipped");
                byte[] filled = jpeg.Take(2).Concat(new byte[] { 255 }).Concat(jpeg.Skip(2)).ToArray();
                Assert(ThumbnailImageDecoder.Inspect(filled).Format == "JPEG", "JPEG marker padding failed");
                string misleading = Path.Combine(root, "actually-jpeg.png");
                File.WriteAllBytes(misleading, jpeg);
                image = ThumbnailImageDecoder.Decode(File.ReadAllBytes(misleading), 256, CancellationToken.None);
                Assert(image.Format == "JPEG" && image.Rgba.Where((b, i) => i % 4 == 3).All(b => b == 255), "JPEG extension or opaque alpha failed");
                AssertRejected(new byte[] { 71, 73, 70, 56 }, "Unsupported GIF accepted");
                AssertRejected(jpeg.Take(12).ToArray(), "Truncated JPEG accepted");
                byte[] segment = { 255, 216, 255, 224, 0, 1 };
                AssertRejected(segment, "Invalid JPEG segment length accepted");
                var bomb = (byte[])png.Clone();
                bomb[16] = 127; bomb[17] = 255; bomb[18] = 255; bomb[19] = 255;
                AssertRejected(bomb, "Unbounded PNG allocation accepted");
                bomb = (byte[])png.Clone(); bomb[12] = 0;
                AssertRejected(bomb, "PNG without IHDR accepted");
                bomb = (byte[])png.Clone();
                for (int offset = 16; offset <= 20; offset += 4)
                {
                    bomb[offset] = 0; bomb[offset + 1] = 0; bomb[offset + 2] = 64; bomb[offset + 3] = 0;
                }
                AssertRejected(bomb, "PNG below side cap but above pixel cap accepted");
                AssertRejected(new byte[ThumbnailImageDecoder.MaxFileMiB * 1048576 + 1], "Oversized encoded input accepted");
                bool cancelled = false;
                using (var token = new CancellationTokenSource())
                {
                    token.Cancel();
                    try { ThumbnailImageDecoder.Decode(png, 256, token.Token); } catch (OperationCanceledException) { cancelled = true; }
                }
                Assert(cancelled, "Cancelled image was decoded");
                bool damaged = false;
                try { ThumbnailImageDecoder.Decode(png.Take(33).ToArray(), 256, CancellationToken.None); }
                catch (IOException) { damaged = true; }
                Assert(damaged, "Header-only PNG was decoded");
                // The cache worker and native-provider worker can decode at the same time.
                var workers = Enumerable.Range(0, 2).Select(worker => Task.Run(() =>
                {
                    for (int i = 0; i < 100; i++)
                    {
                        byte[] encoded = (i + worker) % 2 == 0 ? png : jpeg;
                        var decoded = ThumbnailImageDecoder.Decode(encoded, 256, CancellationToken.None);
                        Assert(decoded.Width == 2 && decoded.Height == 2, "Concurrent WIC decode failed");
                    }
                })).ToArray();
                Task.WaitAll(workers);
            }
            using (var large = new Bitmap(5000, 1000, PixelFormat.Format32bppArgb))
            {
                using (var graphics = Graphics.FromImage(large)) graphics.Clear(Color.FromArgb(160, 40, 100, 180));
                var image = ThumbnailImageDecoder.Decode(Encode(large, ImageFormat.Png), 256, CancellationToken.None);
                Assert(image.SourceWidth == 5000 && image.Width == 256 && image.Height == 51 && image.Resized
                    && image.Rgba.Length == 256 * 51 * 4, "Previously rejected PNG was not downscaled with aspect preserved");
            }
            using (var indexed = new Bitmap(3, 5, PixelFormat.Format8bppIndexed))
            {
                var image = ThumbnailImageDecoder.Decode(Encode(indexed, ImageFormat.Png), 256, CancellationToken.None);
                Assert(image.Width == 3 && image.Height == 5 && image.Rgba.Length == 60, "Indexed/odd-width PNG failed");
            }
            Console.WriteLine("Image fixtures verified: WIC PNG/JPEG, straight alpha, channel order, bottom-up output, indexed PNG, 5000px resize, damaged input, 200 concurrent worker decodes, cancellation and safety limits.");
        }
        private static byte[] Encode(Bitmap bitmap, ImageFormat format)
        {
            using (var stream = new MemoryStream()) { bitmap.Save(stream, format); return stream.ToArray(); }
        }
        private static void AssertRejected(byte[] bytes, string message)
        {
            bool refused = false;
            try { ThumbnailImageDecoder.Inspect(bytes); } catch (IOException) { refused = true; }
            Assert(refused, message);
        }
        private static void TestImageThreadBoundary()
        {
            Assert(!typeof(ThumbnailImageDecoder).Assembly.GetReferencedAssemblies().Any(reference => reference.Name == "System.Drawing"
                || reference.Name == "System.IO.Compression"), "Runtime plugin still references GDI+ or unavailable ZIP assembly");
            Type plugin = typeof(ThumbnailCachePlugin);
            var mainMethods = new[] { "Update", "UpdateCore", "BindImage", "BindImageCore", "Upload", "CompleteNative" }.Select(name => plugin.GetMethod(name, BindingFlags.NonPublic | BindingFlags.Instance));
            foreach (MethodInfo method in mainMethods)
                foreach (var instruction in PatchProcessor.GetOriginalInstructions(method))
                    if (instruction.operand is MethodInfo called)
                        Assert(called.Name != "LoadImage" && !(called.DeclaringType == typeof(ThumbnailImageDecoder) && called.Name == "Decode"),
                            "Main-thread method still decodes a compressed image: " + method.Name);
            foreach (MethodInfo method in typeof(ThumbnailImageDecoder).GetMethods(BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static))
                foreach (var instruction in PatchProcessor.GetOriginalInstructions(method))
                    if (instruction.operand is MethodBase called)
                        Assert(!(called.DeclaringType?.Namespace ?? "").StartsWith("UnityEngine", StringComparison.Ordinal), "Worker decoder touches Unity");
            var upload = plugin.GetMethod("Upload", BindingFlags.NonPublic | BindingFlags.Instance);
            var calls = PatchProcessor.GetOriginalInstructions(upload).Where(i => i.operand is MethodInfo).Select(i => ((MethodInfo)i.operand).Name).ToArray();
            Assert(calls.Contains("LoadRawTextureData") && calls.Contains("Apply"), "Prepared image bypasses raw Unity upload");
        }

        private static void AuditImages(string database)
        {
            string[] paths;
            using (var db = new NativeSqlite(database))
                paths = db.Query(@"SELECT thumbnail_cache_path FROM mod_items WHERE thumbnail_status IN ('ready','ok')
                    UNION SELECT thumbnail_cache_path FROM builtin_items WHERE thumbnail_status IN ('ready','ok')").Select(row => row[0])
                    .Where(path => !string.IsNullOrWhiteSpace(path)).Distinct(StringComparer.OrdinalIgnoreCase).OrderBy(path => path).ToArray();
            int png = 0, jpeg = 0, oversized = 0, missing = 0, invalid = 0, tested = 0, failed = 0, resized = 0, maxWidth = 0, maxHeight = 0;
            double totalMs = 0, maxMs = 0;
            for (int i = 0; i < paths.Length; i++)
            {
                string path = paths[i];
                if (!File.Exists(path)) { missing++; continue; }
                ThumbnailImageDecoder.Header header;
                try
                {
                    using (var file = File.OpenRead(path))
                    {
                        byte[] prefix = new byte[(int)Math.Min(file.Length, 65536)];
                        int offset = 0, read;
                        while (offset < prefix.Length && (read = file.Read(prefix, offset, prefix.Length - offset)) > 0) offset += read;
                        if (file.Length > ThumbnailImageDecoder.MaxFileMiB * 1048576L) throw new IOException("Encoded file exceeds safety limit");
                        header = ThumbnailImageDecoder.Inspect(prefix);
                    }
                }
                catch (Exception ex) { invalid++; Console.WriteLine("AUDIT HEADER FAIL: " + path + " :: " + ex.Message); continue; }
                if (header.Format == "PNG") png++; else jpeg++;
                bool oldOversized = header.Width > 4096 || header.Height > 4096 || (long)header.Width * header.Height > 4194304;
                if (header.Format == "PNG" && oldOversized) oversized++;
                maxWidth = Math.Max(maxWidth, header.Width); maxHeight = Math.Max(maxHeight, header.Height);
                // Decode every JPEG / previously rejected PNG, plus a deterministic normal PNG sample.
                if (header.Format != "JPEG" && !oldOversized && i % 257 != 0) continue;
                tested++;
                try
                {
                    var image = Task.Run(() => ThumbnailImageDecoder.Decode(File.ReadAllBytes(path), 256, CancellationToken.None)).GetAwaiter().GetResult();
                    Assert(image.Width <= 256 && image.Height <= 256 && image.Rgba.Length == image.Width * image.Height * 4, "Output exceeds upload cap");
                    if (image.Resized) resized++;
                    totalMs += image.DecodeMs; maxMs = Math.Max(maxMs, image.DecodeMs);
                }
                catch (Exception ex) { failed++; Console.WriteLine("AUDIT DECODE FAIL: " + path + " :: " + ex.Message); }
            }
            Console.WriteLine("IMAGE AUDIT: paths=" + paths.Length + " png=" + png + " jpeg=" + jpeg + " oldOversizedPng=" + oversized
                + " missing=" + missing + " invalid=" + invalid + " sourceMaxWidth=" + maxWidth + " sourceMaxHeight=" + maxHeight
                + " decoded=" + tested + " failed=" + failed + " resized=" + resized
                + " workerTotalMs=" + totalMs.ToString("F1") + " workerMaxMs=" + maxMs.ToString("F1"));
            Assert(failed == 0 && invalid == 0, "Actual cache image audit failed");
        }
        private static void TestPatch()
        {
            MethodInfo target = AccessTools.Method(typeof(CustomSelectScrollViewInfo), "SetData");
            var original = PatchProcessor.GetOriginalInstructions(target).ToList();
            var patched = ThumbnailPatch.Transpiler(original).ToList();
            Assert(patched.Count < original.Count, "Thumbnail block not replaced");
            Assert(patched.Count(i => i.operand is MethodInfo m && m.DeclaringType == typeof(ThumbnailCachePlugin) && m.Name == "Bind") == 1, "Cache binding not emitted exactly once");
            Assert(!patched.Any(i => i.operand is MethodInfo m && m.DeclaringType == typeof(CommonLib) && m.Name == "LoadAsset"), "Original load still present");
            Assert(!patched.Any(i => i.operand is MethodInfo m && m.DeclaringType.FullName == "UnityEngine.Sprite" && m.Name == "Create"), "Per-binding Sprite creation retained");
            var labels = new HashSet<Label>(patched.SelectMany(i => i.labels));
            foreach (CodeInstruction instruction in patched)
            {
                if (instruction.operand is Label label) Assert(labels.Contains(label), "Dangling branch label");
                if (instruction.operand is Label[] targets) foreach (Label item in targets) Assert(labels.Contains(item), "Dangling switch label");
            }
            var keepOriginal = original.Where(i => i.operand is MethodInfo m && m.DeclaringType != typeof(CommonLib)
                && m.DeclaringType.FullName != "UnityEngine.Sprite" && !(m.DeclaringType.FullName == "UnityEngine.UI.Image" && m.Name == "set_sprite")
                && !(m.DeclaringType.FullName == "UnityEngine.Object" && m.Name == "op_Implicit")
                && !(m.DeclaringType.FullName == "UnityEngine.Texture" && (m.Name == "get_width" || m.Name == "get_height"))).Select(i => i.operand).ToList();
            var actual = patched.Where(i => keepOriginal.Contains(i.operand)).Select(i => i.operand).ToList();
            Assert(actual.SequenceEqual(keepOriginal), "Unrelated native UI calls changed");
            bool refused = false;
            try { ThumbnailPatch.Transpiler(original.Where(i => !(i.operand is MethodInfo m) || m.DeclaringType != typeof(CommonLib))).ToList(); }
            catch (InvalidOperationException) { refused = true; }
            Assert(refused, "Unknown game IL was not rejected");
            Console.WriteLine("Game IL verified: " + original.Count + " -> " + patched.Count + " instructions; MVID=" + target.Module.ModuleVersionId);
        }
        private static void TestSideloaderSurface()
        {
            var loader = typeof(Sideloader.Sideloader);
            foreach (string name in new[] { "Zipmods", "PngList" })
            {
                var field = loader.GetField(name, BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic);
                Assert(field != null && typeof(System.Collections.IDictionary).IsAssignableFrom(field.FieldType), "Unsupported Sideloader dictionary: " + name);
                Type value = field.FieldType.GetGenericArguments()[1];
                Assert(value.GetField("FileName")?.FieldType == typeof(string), "Sideloader archive path field changed");
                Assert(typeof(System.Collections.IEnumerable).IsAssignableFrom(value.GetField("BundleInfos").FieldType), "Sideloader bundle metadata changed");
            }
            var bundle = loader.Assembly.GetType("Sideloader.BundleLoadInfo", true);
            Assert(bundle.GetProperty("BundleTrimmedPath")?.PropertyType == typeof(string), "Sideloader virtual bundle path changed");
        }
        private static void Assert(bool value, string message) { if (!value) throw new InvalidOperationException(message); }
        private static byte[] Utf8(string text) { return Encoding.UTF8.GetBytes(text + "\0"); }
        private static string Q(string text) { return "'" + text.Replace("'", "''") + "'"; }
        private static void Exec(IntPtr db, string sql)
        {
            IntPtr error;
            int code = Execute(db, Utf8(sql), IntPtr.Zero, IntPtr.Zero, out error);
            string message = error == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(error);
            if (error != IntPtr.Zero) Free(error);
            Assert(code == 0, "Fixture SQL failed: " + message);
        }
        [DllImport("winsqlite3.dll", EntryPoint="sqlite3_open_v2", CallingConvention=CallingConvention.Cdecl)] private static extern int Open(byte[] path, out IntPtr db, int flags, IntPtr vfs);
        [DllImport("winsqlite3.dll", EntryPoint="sqlite3_close_v2", CallingConvention=CallingConvention.Cdecl)] private static extern int Close(IntPtr db);
        [DllImport("winsqlite3.dll", EntryPoint="sqlite3_exec", CallingConvention=CallingConvention.Cdecl)] private static extern int Execute(IntPtr db, byte[] sql, IntPtr callback, IntPtr state, out IntPtr error);
        [DllImport("winsqlite3.dll", EntryPoint="sqlite3_free", CallingConvention=CallingConvention.Cdecl)] private static extern void Free(IntPtr ptr);
    }
}
