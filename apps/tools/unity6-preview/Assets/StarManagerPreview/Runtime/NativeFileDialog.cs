using System;
using System.Runtime.InteropServices;
using System.Text;

namespace StarManager.Unity6Preview
{
    internal static class NativeFileDialog
    {
        public static string OpenBundle()
        {
            return Show(false, "Choose AssetBundle", "AssetBundle\0*.unity3d;*.bundle;*.assetbundle\0All files\0*.*\0\0", "");
        }

        public static string SaveScreenshot()
        {
            return Show(true, "Save preview screenshot", "PNG image\0*.png\0\0", "preview-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".png");
        }

        private static string Show(bool save, string title, string filter, string initialName)
        {
#if UNITY_STANDALONE_WIN || UNITY_EDITOR_WIN
            var dialog = new OpenFileName
            {
                structSize = Marshal.SizeOf(typeof(OpenFileName)),
                owner = GetActiveWindow(),
                filter = filter,
                file = Marshal.AllocHGlobal(32768 * 2),
                maxFile = 32768,
                title = title,
                defaultExtension = save ? "png" : null,
                // EXPLORER | NOCHANGEDIR | PATHMUSTEXIST | DONTADDTORECENT
                flags = 0x80000 | 0x8 | 0x800 | 0x2000000 | (save ? 0x2 : 0x1000)
            };
            try
            {
                // Mono does not support StringBuilder fields in marshalled structures.
                var initial = (initialName + "\0").ToCharArray();
                Marshal.Copy(initial, 0, dialog.file, initial.Length);
                var accepted = save ? GetSaveFileName(dialog) : GetOpenFileName(dialog);
                if (accepted) return Marshal.PtrToStringUni(dialog.file) ?? "";
                var error = CommDlgExtendedError();
                if (error != 0) throw new InvalidOperationException("Windows file dialog error: 0x" + error.ToString("X"));
                return "";
            }
            finally { Marshal.FreeHGlobal(dialog.file); }
#else
            throw new PlatformNotSupportedException("Use --bundle on platforms without the Windows dialog.");
#endif
        }

#if UNITY_STANDALONE_WIN || UNITY_EDITOR_WIN
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private sealed class OpenFileName
        {
            public int structSize;
            public IntPtr owner;
            public IntPtr instance;
            public string filter;
            public string customFilter;
            public int maxCustomFilter;
            public int filterIndex = 1;
            public IntPtr file;
            public int maxFile;
            public IntPtr fileTitle;
            public int maxFileTitle;
            public string initialDirectory;
            public string title;
            public int flags;
            public short fileOffset;
            public short fileExtension;
            public string defaultExtension;
            public IntPtr customData;
            public IntPtr hook;
            public string templateName;
            public IntPtr reserved;
            public int reservedSize;
            public int flagsEx;
        }

        [DllImport("comdlg32.dll", CharSet = CharSet.Unicode, EntryPoint = "GetOpenFileNameW")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool GetOpenFileName([In, Out] OpenFileName value);
        [DllImport("comdlg32.dll", CharSet = CharSet.Unicode, EntryPoint = "GetSaveFileNameW")]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool GetSaveFileName([In, Out] OpenFileName value);
        [DllImport("comdlg32.dll")]
        private static extern int CommDlgExtendedError();
        [DllImport("user32.dll")]
        private static extern IntPtr GetActiveWindow();
#endif
    }
}
