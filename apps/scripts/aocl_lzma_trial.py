"""Opt-in, test-only AOCL raw LZMA1 adapter; never imported by the app."""
from __future__ import annotations

import ctypes
import hashlib
import os
from pathlib import Path


class AoclEncoder:
    def __init__(self, dll: Path):
        self.path = dll.resolve(strict=True)
        self.directory = os.add_dll_directory(str(self.path.parent))
        self.dll = ctypes.CDLL(str(self.path))  # Releases the GIL during native encoding.
        self.encode = self.dll.trial_encode
        self.encode.argtypes = [ctypes.c_char_p, ctypes.c_size_t,
                                ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
        self.encode.restype = ctypes.c_int
        self.native_calls = 0
        self.empty_fallbacks = 0
        from star_manager.services.mod_database_assets import _compress_unity_lzma
        self.empty_encoder = _compress_unity_lzma
        # Finish global dynamic dispatch initialization before any worker starts.
        self(b"AOCL initialization")
        self.native_calls = 0

    def __call__(self, data: bytes) -> bytes:
        if not data:
            self.empty_fallbacks += 1
            return self.empty_encoder(data)
        output = ctypes.create_string_buffer(len(data) + len(data) // 3 + 65536)
        length = ctypes.c_size_t(len(output))
        code = self.encode(data, len(data), output, ctypes.byref(length))
        if code:
            raise RuntimeError(f"AOCL LZMA encode failed: {code}")
        self.native_calls += 1
        encoded = output.raw[:length.value]
        if encoded[:5] != b"\x5d\x00\x00\x02\x00":
            raise AssertionError("Unexpected LZMA properties")
        return encoded

    def metadata(self):
        return {
            "wrapper": str(self.path),
            "wrapper_sha256": hashlib.sha256(self.path.read_bytes()).hexdigest(),
            "aocl_sha256": hashlib.sha256((self.path.parent / "aocl_compression.dll").read_bytes()).hexdigest(),
            "native_calls": self.native_calls, "empty_fallbacks": self.empty_fallbacks,
            "parameters": {"dict_size": 131072, "lc": 3, "lp": 0, "pb": 2,
                           "algo": 1, "btMode": 1, "numHashBytes": 4, "fb": 123,
                           "mc": 77, "writeEndMark": 1, "numThreads": 1,
                           "cacheEfficientStrategy": 0},
            "allocation": "New native context and buffers per block, no handle reuse",
            "internal_threading": "AOCL_ENABLE_THREADS=OFF; NATIVE_ENABLE_THREADS=OFF; _7ZIP_ST",
        }
