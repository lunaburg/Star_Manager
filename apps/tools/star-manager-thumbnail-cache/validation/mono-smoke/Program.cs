using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace StarManager.ThumbnailCache
{
    internal static class MonoDecoderSmoke
    {
        private static int Main(string[] args)
        {
            try
            {
                string[] paths = File.ReadAllLines(args[0]);
                int decoded = 0, png = 0, jpeg = 0, resized = 0;
                Parallel.ForEach(paths, new ParallelOptions { MaxDegreeOfParallelism = 2 }, path =>
                {
                    byte[] bytes = File.ReadAllBytes(path);
                    var image = ThumbnailImageDecoder.Decode(bytes, 256, CancellationToken.None);
                    if (image.Width > 256 || image.Height > 256 || image.Rgba.Length != image.Width * image.Height * 4)
                        throw new IOException("Invalid output: " + path);
                    Interlocked.Increment(ref decoded);
                    if (image.Format == "PNG") Interlocked.Increment(ref png);
                    else Interlocked.Increment(ref jpeg);
                    if (image.Resized) Interlocked.Increment(ref resized);
                });
                Console.WriteLine("MONO WIC PASS: decoded=" + decoded + " png=" + png + " jpeg=" + jpeg + " resized=" + resized);
                return 0;
            }
            catch (Exception ex) { Console.Error.WriteLine(ex); return 1; }
        }
    }
}
