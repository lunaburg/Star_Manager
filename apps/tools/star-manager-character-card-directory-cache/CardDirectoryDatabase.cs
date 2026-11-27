using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

namespace StarManager.CharacterCardDirectoryCache
{
    internal sealed class CardDirectoryRecord
    {
        internal string Path;
        internal string FileName;
        internal string Name;
        internal string Uid;
        internal byte Sex;
        internal long Size;
        internal long ModifiedNs;
        internal DateTime ModifiedUtc;
    }

    internal sealed class CardDirectorySnapshot
    {
        internal readonly Dictionary<string, CardDirectoryRecord> Records = new Dictionary<string, CardDirectoryRecord>(StringComparer.OrdinalIgnoreCase);
        internal string Error;
        internal DateTime LoadedUtc;

        internal bool TryGetDirectory(string directory, byte sex, out List<CardDirectoryRecord> records)
        {
            string ignored;
            return TryGetDirectory(directory, sex, out records, out ignored);
        }

        internal bool TryGetDirectory(string directory, byte sex, out List<CardDirectoryRecord> records, out string reason)
        {
            records = null;
            reason = "unknown";
            if (Error != null) { reason = "snapshot-error"; return false; }
            if (string.IsNullOrWhiteSpace(directory)) { reason = "empty-directory"; return false; }
            string normalized = Normalize(directory);
            if (!Directory.Exists(normalized)) { reason = "directory-missing"; return false; }
            var files = new List<string>();
            try
            {
                foreach (string file in Directory.EnumerateFiles(normalized, "*.png", SearchOption.TopDirectoryOnly))
                    files.Add(NormalizeFile(file));
            }
            catch { reason = "directory-enumeration-failed"; return false; }
            files.Sort(StringComparer.OrdinalIgnoreCase);
            var result = new List<CardDirectoryRecord>(files.Count);
            foreach (string file in files)
            {
                CardDirectoryRecord record;
                if (!Records.TryGetValue(file, out record)) { reason = "database-row-missing"; return false; }
                if (record.Sex != sex) { reason = "sex-mismatch"; return false; }
                FileInfo info;
                try { info = new FileInfo(file); }
                catch { reason = "file-stat-failed"; return false; }
                if (!info.Exists || record.Size != info.Length || record.ModifiedNs != ToUnixNanoseconds(info.LastWriteTimeUtc))
                {
                    reason = "file-signature-mismatch";
                    return false;
                }
                result.Add(record);
            }
            records = result;
            reason = "matched";
            return true;
        }

        internal static CardDirectorySnapshot Read(string database, string gameRoot)
        {
            var snapshot = new CardDirectorySnapshot { LoadedUtc = DateTime.UtcNow };
            try
            {
                string root = Normalize(Path.Combine(gameRoot, "UserData", "chara"));
                using (var db = new NativeSqlite(database))
                {
                    db.Execute("BEGIN");
                    List<string[]> rows;
                    try
                    {
                        rows = db.Query(@"SELECT file_path,file_name,chara_name,card_uid,metadata_file_size,metadata_modified_ns
                            FROM character_cards WHERE parse_status='ok'");
                        db.Execute("COMMIT");
                    }
                    catch { db.Execute("ROLLBACK"); throw; }
                    foreach (string[] row in rows)
                    {
                        if (row.Length < 6 || string.IsNullOrWhiteSpace(row[0])) continue;
                        string path = NormalizeFile(row[0]);
                        if (!IsUnder(path, root) || !path.EndsWith(".png", StringComparison.OrdinalIgnoreCase)) continue;
                        string relative = path.Substring(root.Length).TrimStart('\\', '/');
                        string[] parts = relative.Split(new[] { '\\', '/' }, StringSplitOptions.RemoveEmptyEntries);
                        if (parts.Length < 2) continue;
                        byte sex;
                        if (string.Equals(parts[0], "female", StringComparison.OrdinalIgnoreCase)) sex = 1;
                        else if (string.Equals(parts[0], "male", StringComparison.OrdinalIgnoreCase)) sex = 0;
                        else continue;
                        long size, modifiedNs;
                        if (!long.TryParse(row[4], NumberStyles.Integer, CultureInfo.InvariantCulture, out size)
                            || !long.TryParse(row[5], NumberStyles.Integer, CultureInfo.InvariantCulture, out modifiedNs)) continue;
                        snapshot.Records[path] = new CardDirectoryRecord
                        {
                            Path = path,
                            FileName = string.IsNullOrWhiteSpace(row[1]) ? System.IO.Path.GetFileName(path) : row[1],
                            Name = string.IsNullOrWhiteSpace(row[2]) ? System.IO.Path.GetFileNameWithoutExtension(path) : row[2],
                            Uid = row[3] ?? "",
                            Sex = sex,
                            Size = size,
                            ModifiedNs = modifiedNs,
                            ModifiedUtc = File.GetLastWriteTimeUtc(path),
                        };
                    }
                }
            }
            catch (Exception ex) { snapshot.Error = ex.GetType().Name + ": " + ex.Message; }
            return snapshot;
        }

        internal static string Normalize(string path)
        {
            return System.IO.Path.GetFullPath(path).TrimEnd('\\', '/') + System.IO.Path.DirectorySeparatorChar;
        }

        internal static string NormalizeFile(string path)
        {
            return System.IO.Path.GetFullPath(path).TrimEnd('\\', '/');
        }

        private static bool IsUnder(string path, string root)
        {
            string normalizedPath = System.IO.Path.GetFullPath(path);
            string normalizedRoot = root.TrimEnd('\\', '/') + System.IO.Path.DirectorySeparatorChar;
            return normalizedPath.StartsWith(normalizedRoot, StringComparison.OrdinalIgnoreCase);
        }

        private static long ToUnixNanoseconds(DateTime utc)
        {
            return (utc.Ticks - 621355968000000000L) * 100L;
        }
    }
}
