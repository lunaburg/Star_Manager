using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace StarManager.ThumbnailCache
{
    // Explicit COM ABI calls work on Unity Mono without runtime COM wrappers. Each call owns
    // its interfaces on the calling worker; SHCreateMemStream supplies a native, copied stream.
    internal static class WicThumbnailDecoder
    {
        private static readonly Guid FactoryClass = new Guid("cacaf262-9370-4615-a13b-9f5539da4c0a");
        private static readonly Guid FactoryInterface = new Guid("ec5ec8a9-c395-4314-9c77-54d7a935ff70");
        private static readonly Guid DecoderInterface = new Guid("9edde9e7-8dee-47ea-99df-e6faf2ed44bf");
        private static readonly Guid PngDecoder = new Guid("389ea17b-5078-4cde-b6ef-25c15175c751");
        private static readonly Guid JpegDecoder = new Guid("9456a480-e88b-43ea-9e73-0b2d9b71b1ca");
        private static readonly Guid Bgra = new Guid("6fddc324-4e03-4bfe-b185-3d77768dc90f");
        private static readonly Guid PremultipliedBgra = new Guid("6fddc324-4e03-4bfe-b185-3d77768dc910");

        internal static byte[] Decode(byte[] bytes, ThumbnailImageDecoder.Header header, int width, int height, CancellationToken cancellation)
        {
            int initialized = CoInitializeEx(IntPtr.Zero, 0); // MTA; an existing apartment is also usable.
            if (initialized < 0 && initialized != unchecked((int)0x80010106)) Check(initialized, "CoInitializeEx");
            IntPtr factory = IntPtr.Zero, stream = IntPtr.Zero, decoder = IntPtr.Zero, frame = IntPtr.Zero;
            IntPtr premultiplied = IntPtr.Zero, scaler = IntPtr.Zero, converter = IntPtr.Zero;
            try
            {
                cancellation.ThrowIfCancellationRequested();
                Guid clsid = FactoryClass, iid = FactoryInterface;
                Check(CoCreateInstance(ref clsid, IntPtr.Zero, 1, ref iid, out factory), "Create WIC factory");
                var encoded = GCHandle.Alloc(bytes, GCHandleType.Pinned);
                try { stream = SHCreateMemStream(encoded.AddrOfPinnedObject(), checked((uint)bytes.Length)); }
                finally { encoded.Free(); }
                if (stream == IntPtr.Zero) throw new IOException("Cannot create native image stream");
                // Select Microsoft's built-in codec explicitly, avoiding third-party codec discovery.
                clsid = header.Format == "PNG" ? PngDecoder : JpegDecoder; iid = DecoderInterface;
                Check(CoCreateInstance(ref clsid, IntPtr.Zero, 1, ref iid, out decoder), "Create WIC decoder");
                Check(Call<InitializeDecoder>(decoder, 4)(decoder, stream, 0), "Initialize WIC decoder");
                Check(Call<GetFrame>(decoder, 13)(decoder, 0, out frame), "Read image frame");
                uint sourceWidth, sourceHeight;
                Check(Call<GetSize>(frame, 3)(frame, out sourceWidth, out sourceHeight), "Read image dimensions");
                if (sourceWidth != header.Width || sourceHeight != header.Height) throw new IOException("Image dimensions disagree with header");
                cancellation.ThrowIfCancellationRequested();
                IntPtr source = frame;
                if (width != header.Width || height != header.Height)
                {
                    // Filter premultiplied pixels to avoid transparent-edge color fringes.
                    premultiplied = Convert(factory, frame, PremultipliedBgra);
                    Check(Call<CreateComponent>(factory, 11)(factory, out scaler), "Create WIC scaler");
                    Check(Call<InitializeScaler>(scaler, 8)(scaler, premultiplied, (uint)width, (uint)height, 3), "Resize image"); // Fant
                    source = scaler;
                }
                converter = Convert(factory, source, Bgra); // Straight alpha for Unity RGBA32.
                cancellation.ThrowIfCancellationRequested();
                var pixels = new byte[checked(width * height * 4)];
                var output = GCHandle.Alloc(pixels, GCHandleType.Pinned);
                try
                {
                    Check(Call<CopyPixels>(converter, 7)(converter, IntPtr.Zero, checked((uint)width * 4),
                        (uint)pixels.Length, output.AddrOfPinnedObject()), "Decode image pixels");
                }
                finally { output.Free(); }
                cancellation.ThrowIfCancellationRequested();
                return pixels;
            }
            finally
            {
                Release(converter); Release(scaler); Release(premultiplied); Release(frame);
                Release(decoder); Release(stream); Release(factory);
                if (initialized >= 0) CoUninitialize();
            }
        }

        private static IntPtr Convert(IntPtr factory, IntPtr source, Guid format)
        {
            IntPtr converter;
            Check(Call<CreateComponent>(factory, 10)(factory, out converter), "Create WIC converter");
            try
            {
                Check(Call<InitializeConverter>(converter, 8)(converter, source, ref format, 0, IntPtr.Zero, 0, 0), "Convert image pixels");
                return converter;
            }
            catch { Release(converter); throw; }
        }
        private static T Call<T>(IntPtr instance, int slot) where T : class
        {
            IntPtr method = Marshal.ReadIntPtr(Marshal.ReadIntPtr(instance), checked(slot * IntPtr.Size));
            return (T)(object)Marshal.GetDelegateForFunctionPointer(method, typeof(T));
        }
        private static void Release(IntPtr instance)
        {
            if (instance != IntPtr.Zero) Call<ReleaseInterface>(instance, 2)(instance);
        }
        private static void Check(int result, string action)
        {
            if (result < 0) throw new IOException(action + " failed (HRESULT 0x" + result.ToString("X8") + ")");
        }

        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate uint ReleaseInterface(IntPtr self);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int InitializeDecoder(IntPtr self, IntPtr stream, uint cache);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int GetFrame(IntPtr self, uint index, out IntPtr frame);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int GetSize(IntPtr self, out uint width, out uint height);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int CreateComponent(IntPtr self, out IntPtr component);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int InitializeScaler(IntPtr self, IntPtr source, uint width, uint height, uint interpolation);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int InitializeConverter(IntPtr self, IntPtr source, ref Guid format, uint dither, IntPtr palette, double alphaThreshold, uint paletteType);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int CopyPixels(IntPtr self, IntPtr rectangle, uint stride, uint size, IntPtr buffer);
        [DllImport("ole32.dll", ExactSpelling = true)] private static extern int CoInitializeEx(IntPtr reserved, uint apartment);
        [DllImport("ole32.dll", ExactSpelling = true)] private static extern void CoUninitialize();
        [DllImport("ole32.dll", ExactSpelling = true)] private static extern int CoCreateInstance(ref Guid clsid, IntPtr outer, uint context, ref Guid iid, out IntPtr instance);
        [DllImport("shlwapi.dll", ExactSpelling = true)] private static extern IntPtr SHCreateMemStream(IntPtr bytes, uint length);
    }
}
