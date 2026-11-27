using System;
using System.IO;
using System.Linq;

namespace StarManager.CharacterCardDirectoryCache
{
    internal static class CardCover
    {
        private static readonly byte[] PngSignature = { 137, 80, 78, 71, 13, 10, 26, 10 };

        internal static byte[] Read(string path, int maximumBytes = int.MaxValue)
        {
            using (var stream = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete))
            using (var reader = new BinaryReader(stream))
            {
                if (!reader.ReadBytes(PngSignature.Length).SequenceEqual(PngSignature))
                    return null;

                long length = stream.Length;
                while (stream.Position + 12 <= length)
                {
                    byte[] header = reader.ReadBytes(8);
                    if (header.Length != 8)
                        return null;
                    uint chunkSize = ((uint)header[0] << 24) | ((uint)header[1] << 16) | ((uint)header[2] << 8) | header[3];
                    long chunkEnd = stream.Position + chunkSize + 4;
                    if (chunkEnd > length)
                        return null;
                    if (header[4] == 'I' && header[5] == 'E' && header[6] == 'N' && header[7] == 'D')
                    {
                        if (chunkEnd > maximumBytes)
                            return null;
                        stream.Position = 0;
                        byte[] cover = reader.ReadBytes((int)chunkEnd);
                        return cover.Length == chunkEnd ? cover : null;
                    }
                    stream.Position = chunkEnd;
                }
                return null;
            }
        }
    }
}
