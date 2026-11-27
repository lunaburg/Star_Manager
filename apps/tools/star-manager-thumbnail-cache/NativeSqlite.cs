using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace StarManager.ThumbnailCache
{
    // Windows 10/11 inbox SQLite, no bundled provider or target database migrations.
    internal sealed class NativeSqlite : IDisposable
    {
        private IntPtr handle;
        internal NativeSqlite(string path)
        {
            if (!File.Exists(path)) throw new FileNotFoundException("Star Manager database not found", path);
            int result = sqlite3_open_v2(Utf8(Path.GetFullPath(path)), out handle, 1, IntPtr.Zero); // SQLITE_OPEN_READONLY
            if (result != 0)
            {
                string error = Error();
                Dispose();
                throw new IOException("SQLite read-only open failed: " + error);
            }
            sqlite3_busy_timeout(handle, 500);
            Execute("PRAGMA query_only=ON");
        }

        internal List<string[]> Query(string sql, params string[] parameters)
        {
            IntPtr statement;
            Check(sqlite3_prepare_v2(handle, Utf8(sql), -1, out statement, IntPtr.Zero));
            try
            {
                for (int i = 0; i < parameters.Length; i++)
                {
                    byte[] value = Utf8(parameters[i] ?? "");
                    Check(sqlite3_bind_text(statement, i + 1, value, value.Length - 1, new IntPtr(-1)));
                }
                var rows = new List<string[]>();
                int result;
                while ((result = sqlite3_step(statement)) == 100)
                {
                    var row = new string[sqlite3_column_count(statement)];
                    for (int i = 0; i < row.Length; i++)
                        row[i] = ReadUtf8(sqlite3_column_text(statement, i), sqlite3_column_bytes(statement, i));
                    rows.Add(row);
                }
                if (result != 101) Check(result);
                return rows;
            }
            finally { sqlite3_finalize(statement); }
        }

        internal void Execute(string sql) { Query(sql); }
        private void Check(int code) { if (code != 0) throw new IOException("SQLite: " + Error() + " (" + code + ")"); }
        private string Error()
        {
            IntPtr ptr = handle == IntPtr.Zero ? IntPtr.Zero : sqlite3_errmsg(handle);
            if (ptr == IntPtr.Zero) return "unavailable";
            int length = 0;
            while (length < 4096 && Marshal.ReadByte(ptr, length) != 0) length++;
            return ReadUtf8(ptr, length);
        }
        private static byte[] Utf8(string value) { return Encoding.UTF8.GetBytes(value + "\0"); }
        private static string ReadUtf8(IntPtr ptr, int length)
        {
            if (ptr == IntPtr.Zero || length == 0) return "";
            var bytes = new byte[length];
            Marshal.Copy(ptr, bytes, 0, length);
            return Encoding.UTF8.GetString(bytes);
        }
        public void Dispose()
        {
            if (handle != IntPtr.Zero) { sqlite3_close_v2(handle); handle = IntPtr.Zero; }
        }

        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_open_v2(byte[] name, out IntPtr db, int flags, IntPtr vfs);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_close_v2(IntPtr db);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_busy_timeout(IntPtr db, int milliseconds);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern IntPtr sqlite3_errmsg(IntPtr db);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_prepare_v2(IntPtr db, byte[] sql, int bytes, out IntPtr statement, IntPtr tail);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_bind_text(IntPtr statement, int index, byte[] value, int bytes, IntPtr destructor);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_step(IntPtr statement);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_finalize(IntPtr statement);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_column_count(IntPtr statement);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern IntPtr sqlite3_column_text(IntPtr statement, int index);
        [DllImport("winsqlite3.dll", CallingConvention = CallingConvention.Cdecl, ExactSpelling = true)] private static extern int sqlite3_column_bytes(IntPtr statement, int index);
    }
}
