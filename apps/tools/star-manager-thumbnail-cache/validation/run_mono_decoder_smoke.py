"""Run the isolated decoder executable on the game's embedded Mono in a child process."""
import ctypes
import os
from pathlib import Path
import sqlite3
import sys


def main():
    game, database, executable, selected = map(Path, sys.argv[1:])
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute(
            "SELECT thumbnail_cache_path FROM mod_items WHERE thumbnail_status IN ('ready','ok') "
            "UNION SELECT thumbnail_cache_path FROM builtin_items WHERE thumbnail_status IN ('ready','ok')"
        ).fetchall()
    paths = []
    ordinary = 0
    for (name,) in rows:
        if not name or not Path(name).is_file():
            continue
        with open(name, "rb") as source:
            header = source.read(24)
        jpeg = header.startswith(b"\xff\xd8\xff")
        png = header.startswith(b"\x89PNG\r\n\x1a\n")
        oversized = png and int.from_bytes(header[16:20], "big") * int.from_bytes(header[20:24], "big") > 4194304
        if jpeg or oversized or (png and ordinary < 16):
            paths.append(name)
            if png and not oversized:
                ordinary += 1
    selected.parent.mkdir(parents=True, exist_ok=True)
    selected.write_text("\n".join(paths), encoding="utf-8")
    print(f"Selected {len(paths)} images for target Mono, including JPEG and oversized PNG", flush=True)
    runtime = game / "MonoBleedingEdge" / "EmbedRuntime"
    with os.add_dll_directory(str(runtime)):
        mono = ctypes.CDLL(str(runtime / "mono-2.0-bdwgc.dll"))
        mono.mono_set_dirs.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        mono.mono_config_parse.argtypes = [ctypes.c_char_p]
        mono.mono_set_assemblies_path.argtypes = [ctypes.c_char_p]
        mono.mono_jit_init_version.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        mono.mono_jit_init_version.restype = ctypes.c_void_p
        mono.mono_domain_assembly_open.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        mono.mono_domain_assembly_open.restype = ctypes.c_void_p
        mono.mono_jit_exec.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
        mono.mono_jit_exec.restype = ctypes.c_int
        mono.mono_set_dirs(str(game / "HoneySelect2_Data" / "Managed").encode(), str(game / "MonoBleedingEdge" / "etc").encode())
        mono.mono_set_assemblies_path(str(game / "HoneySelect2_Data" / "Managed").encode())
        mono.mono_config_parse(None)
        domain = mono.mono_jit_init_version(b"StarManager decoder smoke", b"v4.0.30319")
        if not domain:
            raise RuntimeError("Cannot initialize game Mono")
        assembly = mono.mono_domain_assembly_open(domain, str(executable.resolve()).encode())
        if not assembly:
            raise RuntimeError("Cannot load smoke executable")
        argv = (ctypes.c_char_p * 2)(str(executable.resolve()).encode(), str(selected.resolve()).encode())
        return mono.mono_jit_exec(domain, assembly, len(argv), argv)


if __name__ == "__main__":
    sys.exit(main())
