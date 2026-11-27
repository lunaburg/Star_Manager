using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

namespace StarManager.ThumbnailCache
{
    internal sealed class CacheRecord
    {
        internal string Key, Guid, ThumbAB, ThumbTex, Path, Version, ZipPath;
        internal int Category, Slot;
        internal bool Builtin;
    }

    internal sealed class DatabaseSnapshot
    {
        internal readonly Dictionary<string, CacheRecord> Records = new Dictionary<string, CacheRecord>(StringComparer.Ordinal);
        internal readonly HashSet<string> Conflicts = new HashSet<string>(StringComparer.Ordinal);
        internal string Error;
        internal void Add(CacheRecord row)
        {
            if (Conflicts.Contains(row.Key)) return;
            if (Records.ContainsKey(row.Key))
            {
                Records.Remove(row.Key);
                Conflicts.Add(row.Key); // Duplicate CSV identities are ambiguous, even if paths coincide.
            }
            else Records.Add(row.Key, row);
        }
    }

    internal static class CacheDatabase
    {
        internal static string Identity(string guid, int category, int slot)
        {
            return (guid ?? "").Trim().ToLowerInvariant() + "|" + category.ToString(CultureInfo.InvariantCulture)
                + "|" + slot.ToString(CultureInfo.InvariantCulture);
        }
        internal static string Reference(string value)
        {
            string result = (value ?? "").Trim().Replace('\\', '/').TrimStart('/');
            return result.StartsWith("abdata/", StringComparison.OrdinalIgnoreCase) ? result.Substring(7) : result;
        }
        internal static bool SamePath(string a, string b)
        {
            try { return string.Equals(Path.GetFullPath(a).TrimEnd('\\', '/'), Path.GetFullPath(b).TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase); }
            catch (Exception) { return false; }
        }
        internal static string ResolveImage(string raw, string root, bool builtin)
        {
            if (string.IsNullOrWhiteSpace(raw) || string.IsNullOrWhiteSpace(root)) return null;
            root = Path.GetFullPath(root).TrimEnd('\\', '/') + Path.DirectorySeparatorChar;
            string full = Path.GetFullPath(raw);
            if (full.StartsWith(root, StringComparison.OrdinalIgnoreCase) && File.Exists(full)) return full;
            string name = Path.GetFileName(raw), stem = Path.GetFileNameWithoutExtension(name);
            if (stem.Length != 40 || stem.Any(c => !Uri.IsHexDigit(c)) || !name.EndsWith(".png", StringComparison.OrdinalIgnoreCase)) return null;
            string migrated = Path.Combine(root, builtin ? "builtin" : "", stem.Substring(0, 2), stem.Substring(2, 2), name);
            return File.Exists(migrated) ? migrated : null; // Read only: never copy an old external file.
        }

        internal static DatabaseSnapshot Read(string database, string thumbnails, string game)
        {
            var snapshot = new DatabaseSnapshot();
            List<string[]> modRows, builtinRows;
            using (var db = new NativeSqlite(database))
            {
                // One short snapshot for both tables. WAL is read by SQLite; never copy only the main file.
                db.Execute("BEGIN");
                try
                {
                    modRows = db.Query(@"SELECT m.zipmod_guid, m.kind, m.item_id, m.thumb_ab, m.thumb_tex,
                        m.thumbnail_cache_path, m.updated_at, z.file_path, z.file_size, z.modified_at
                        FROM mod_items m JOIN zipmods z ON z.id=m.zipmod_id
                        WHERE z.scan_status='ok' AND m.parse_status='ok' AND m.item_domain!='studio'
                          AND m.thumbnail_status IN ('ready','ok') AND m.thumbnail_cache_path!=''");
                    builtinRows = db.Query(@"SELECT '', category_no, item_id, thumb_ab, thumb_tex,
                        thumbnail_cache_path, updated_at, '', '', '' FROM builtin_items
                        WHERE game_dir_key=? AND item_domain='builtin'
                          AND thumbnail_status IN ('ready','ok') AND thumbnail_cache_path!=''",
                        Path.GetFullPath(game).TrimEnd('\\', '/').ToLowerInvariant());
                    db.Execute("COMMIT");
                }
                catch { db.Execute("ROLLBACK"); throw; }
            }
            // Filesystem validation happens after the SQLite snapshot closes, allowing checkpoints/writers.
            var sources = new Dictionary<string, bool>(StringComparer.OrdinalIgnoreCase);
            foreach (string[] row in modRows)
            {
                bool valid;
                if (!sources.TryGetValue(row[7], out valid))
                {
                    valid = CurrentZip(row[7], row[8], row[9], game);
                    sources.Add(row[7], valid);
                }
                string reference = Reference(row[3]);
                if (valid && IsSafeReference(reference) && !File.Exists(Path.Combine(game, "abdata", reference))) Add(snapshot, row, thumbnails, false);
            }
            foreach (string[] row in builtinRows) Add(snapshot, row, thumbnails, true);
            return snapshot;
        }

        internal static bool IsSafeReference(string reference)
        {
            return !string.IsNullOrEmpty(reference) && !Path.IsPathRooted(reference)
                && !reference.Split('/').Any(part => part == ".." || part == ".") && reference.IndexOf(':') < 0;
        }

        private static void Add(DatabaseSnapshot snapshot, string[] row, string root, bool builtin)
        {
            int category, slot;
            if (!int.TryParse(row[1], out category) || !int.TryParse(row[2], out slot)) return;
            string image;
            try { image = ResolveImage(row[5], root, builtin); }
            catch (Exception) { return; }
            if (image == null || string.IsNullOrWhiteSpace(row[3]) || string.IsNullOrWhiteSpace(row[4])) return;
            var stat = new FileInfo(image);
            snapshot.Add(new CacheRecord
            {
                Key = Identity(row[0], category, slot), Guid = row[0], Category = category, Slot = slot,
                ThumbAB = Reference(row[3]), ThumbTex = row[4], Path = image, ZipPath = row[7], Builtin = builtin,
                Version = row[6] + "|" + stat.Length + "|" + stat.LastWriteTimeUtc.Ticks,
            });
        }

        private static bool CurrentZip(string path, string size, string time, string game)
        {
            try
            {
                string root = Path.GetFullPath(Path.Combine(game, "mods")).TrimEnd('\\', '/') + Path.DirectorySeparatorChar;
                if (!Path.GetFullPath(path).StartsWith(root, StringComparison.OrdinalIgnoreCase)) return false;
                long expected;
                DateTimeOffset timestamp;
                var stat = new FileInfo(path);
                return stat.Exists && long.TryParse(size, out expected) && stat.Length == expected
                    && DateTimeOffset.TryParse(time, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out timestamp)
                    && stat.LastWriteTimeUtc.Ticks / TimeSpan.TicksPerSecond == timestamp.UtcTicks / TimeSpan.TicksPerSecond;
            }
            catch (Exception) { return false; }
        }
    }
}
