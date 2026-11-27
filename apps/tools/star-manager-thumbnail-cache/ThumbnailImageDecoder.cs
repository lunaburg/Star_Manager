using System;
using System.Diagnostics;
using System.IO;
using System.Threading;

namespace StarManager.ThumbnailCache
{
    internal sealed class DecodedThumbnail
    {
        internal byte[] Rgba;
        internal int Width, Height, SourceWidth, SourceHeight;
        internal string Format;
        internal double DecodeMs;
        internal bool Resized => Width != SourceWidth || Height != SourceHeight;
    }

    // WIC runs exclusively on workers. No GDI+, managed stream callbacks, Unity API or disk writes.
    internal static class ThumbnailImageDecoder
    {
        internal const int MaxFileMiB = 32;
        internal const int MaxSourceSide = 32768;
        internal const long MaxSourcePixels = 64L * 1024 * 1024;
        internal const int MaxThumbnailSide = 512;

        internal sealed class Header
        {
            internal int Width, Height;
            internal string Format;
        }

        internal static Header Inspect(byte[] bytes)
        {
            if (bytes == null || bytes.Length < 4 || bytes.Length > MaxFileMiB * 1048576)
                throw new IOException("Image exceeds encoded read limit or is truncated");
            Header header = null;
            if (bytes.Length >= 33 && bytes[0] == 137 && bytes[1] == 80 && bytes[2] == 78 && bytes[3] == 71
                && bytes[4] == 13 && bytes[5] == 10 && bytes[6] == 26 && bytes[7] == 10)
            {
                if (Read32(bytes, 8) != 13 || bytes[12] != 'I' || bytes[13] != 'H' || bytes[14] != 'D' || bytes[15] != 'R')
                    throw new IOException("PNG is missing its initial IHDR");
                long width = Read32(bytes, 16), height = Read32(bytes, 20);
                ValidateDimensions(width, height);
                header = new Header { Width = (int)width, Height = (int)height, Format = "PNG" };
            }
            else if (bytes[0] == 255 && bytes[1] == 216 && bytes[2] == 255)
            {
                int offset = 2;
                while (offset < bytes.Length)
                {
                    if (bytes[offset++] != 255) throw new IOException("Invalid JPEG marker");
                    while (offset < bytes.Length && bytes[offset] == 255) offset++;
                    if (offset >= bytes.Length) break;
                    int marker = bytes[offset++];
                    if (marker == 0 || marker == 216) throw new IOException("Invalid JPEG marker");
                    if (marker == 217 || marker == 218) break;
                    if (marker == 1 || (marker >= 208 && marker <= 215)) continue;
                    if (offset + 2 > bytes.Length) break;
                    int length = (bytes[offset] << 8) | bytes[offset + 1];
                    if (length < 2 || length > bytes.Length - offset) throw new IOException("Truncated JPEG segment");
                    bool frame = marker >= 192 && marker <= 207 && marker != 196 && marker != 200 && marker != 204;
                    if (frame)
                    {
                        if (length < 8) throw new IOException("Truncated JPEG frame");
                        int height = (bytes[offset + 3] << 8) | bytes[offset + 4];
                        int width = (bytes[offset + 5] << 8) | bytes[offset + 6];
                        int components = bytes[offset + 7];
                        if (components == 0 || length != 8 + 3 * components) throw new IOException("Invalid JPEG component table");
                        ValidateDimensions(width, height);
                        header = new Header { Width = width, Height = height, Format = "JPEG" };
                        break;
                    }
                    offset += length;
                }
                if (header == null) throw new IOException("JPEG has no supported size header");
            }
            if (header == null) throw new IOException("Thumbnail must contain PNG or JPEG bytes (extension is ignored)");
            return header;
        }

        private static long Read32(byte[] bytes, int start)
        {
            return ((long)bytes[start] << 24) | ((long)bytes[start + 1] << 16) | ((long)bytes[start + 2] << 8) | bytes[start + 3];
        }
        private static void ValidateDimensions(long width, long height)
        {
            if (width < 1 || height < 1 || width > MaxSourceSide || height > MaxSourceSide || width * height > MaxSourcePixels)
                throw new IOException("Image exceeds source safety limit (32768 per side / 64M pixels)");
        }

        internal static DecodedThumbnail Decode(byte[] bytes, int maximumSide, CancellationToken cancellation)
        {
            cancellation.ThrowIfCancellationRequested();
            var watch = Stopwatch.StartNew();
            Header header = Inspect(bytes); // Reject unbounded allocation before calling the native codec.
            int edge = Math.Max(64, Math.Min(MaxThumbnailSide, maximumSide));
            int longest = Math.Max(header.Width, header.Height);
            int width = longest <= edge ? header.Width : Math.Max(1, (int)(((long)header.Width * edge + longest / 2) / longest));
            int height = longest <= edge ? header.Height : Math.Max(1, (int)(((long)header.Height * edge + longest / 2) / longest));
            byte[] bgra = WicThumbnailDecoder.Decode(bytes, header, width, height, cancellation);
            byte[] rgba = CopyRgba(bgra, width, height, cancellation);
            return new DecodedThumbnail { Rgba = rgba, Width = width, Height = height, SourceWidth = header.Width,
                SourceHeight = header.Height, Format = header.Format, DecodeMs = watch.Elapsed.TotalMilliseconds };
        }

        internal static byte[] CopyRgba(byte[] bgra, int width, int height, CancellationToken cancellation)
        {
            int stride = checked(width * 4);
            var rgba = new byte[checked(stride * height)];
            if (bgra.Length != rgba.Length) throw new IOException("Unexpected WIC pixel buffer size");
            for (int y = 0; y < height; y++)
            {
                cancellation.ThrowIfCancellationRequested();
                int source = y * stride, destination = (height - y - 1) * stride;
                for (int x = 0; x < stride; x += 4)
                {
                    rgba[destination + x] = bgra[source + x + 2];
                    rgba[destination + x + 1] = bgra[source + x + 1];
                    rgba[destination + x + 2] = bgra[source + x];
                    rgba[destination + x + 3] = bgra[source + x + 3];
                }
            }
            return rgba;
        }
    }
}
