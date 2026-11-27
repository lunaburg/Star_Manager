using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Sideloader.AutoResolver;

namespace StarManager.ThumbnailCache
{
    internal sealed class RuntimeCatalog : IDisposable
    {
        private readonly Dictionary<string, string> identities = new Dictionary<string, string>(StringComparer.Ordinal);
        private IEnumerator<ResolveInfo> records;
        private bool initialized;

        internal bool Ready { get; private set; }
        internal string Error { get; private set; }

        internal void Step()
        {
            if (Ready || Error != null) return;
            try
            {
                if (!initialized)
                {
                    IEnumerable<ResolveInfo> loaded = UniversalAutoResolver.LoadedResolutionInfo;
                    if (loaded == null) throw new InvalidOperationException("UAR resolution data is unavailable.");
                    records = loaded.GetEnumerator();
                    initialized = true;
                }

                for (int count = 0; count < 256; count++)
                {
                    if (!records.MoveNext())
                    {
                        Ready = true;
                        records.Dispose();
                        records = null;
                        return;
                    }
                    ResolveInfo info = records.Current;
                    if (info != null) AddMapping(identities, (int)info.CategoryNo, info.LocalSlot, info.GUID, info.Slot);
                }
            }
            catch (Exception ex)
            {
                Error = ex.Message;
                if (records != null) records.Dispose();
                records = null;
            }
        }

        internal CacheRecord Match(DatabaseSnapshot snapshot, int category, int localSlot, string assetBundle, string assetName)
        {
            if (!Ready) return null;
            return Match(snapshot, identities, category, localSlot, assetBundle, assetName);
        }

        internal static CacheRecord Match(DatabaseSnapshot snapshot, IDictionary<string, string> mapping,
            int category, int localSlot, string assetBundle, string assetName)
        {
            if (snapshot == null || mapping == null || string.IsNullOrWhiteSpace(assetBundle) || string.IsNullOrWhiteSpace(assetName)) return null;
            string localKey = LocalKey(category, localSlot);
            string identity;
            if (mapping.TryGetValue(localKey, out identity))
            {
                if (identity == null) return null;
            }
            else identity = CacheDatabase.Identity("", category, localSlot); // Builtin entries have no UAR record.

            CacheRecord row;
            if (!snapshot.Records.TryGetValue(identity, out row)) return null;
            if (!string.Equals(CacheDatabase.Reference(assetBundle), row.ThumbAB, StringComparison.OrdinalIgnoreCase)
                || !string.Equals(assetName.Trim(), row.ThumbTex.Trim(), StringComparison.OrdinalIgnoreCase)) return null;
            return row;
        }

        internal static void AddMapping(IDictionary<string, string> mapping, int category, int localSlot, string guid, int slot)
        {
            string key = LocalKey(category, localSlot);
            string identity = CacheDatabase.Identity(guid, category, slot);
            string existing;
            if (!mapping.TryGetValue(key, out existing)) mapping.Add(key, identity);
            else if (!string.Equals(existing, identity, StringComparison.Ordinal)) mapping[key] = null;
        }

        private static string LocalKey(int category, int localSlot)
        {
            return category.ToString(CultureInfo.InvariantCulture) + ":" + localSlot.ToString(CultureInfo.InvariantCulture);
        }

        public void Dispose()
        {
            if (records != null) records.Dispose();
            records = null;
            identities.Clear();
            Ready = false;
            initialized = false;
        }
    }
}
