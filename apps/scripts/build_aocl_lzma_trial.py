"""Build opt-in AOCL experiment binaries locally, without installing them.

Requires an extracted, pinned AOCL tree, clang-cl, CMake, Ninja and a compatible
Visual Studio x64 environment. Does not download or modify third-party sources.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "build", "clang-cl", "cmake", "ninja", "vcvars"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    build = args.build.resolve()
    app = Path(__file__).resolve().parents[1]
    if not build.is_relative_to((app / "tmp").resolve()):
        parser.error("Build must be inside apps/tmp")
    build.mkdir(parents=True, exist_ok=True)
    source = args.source.resolve(strict=True)
    commands = [
        ("configure", [str(args.cmake.resolve()), "-S", str(source), "-B", str(build),
            "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_C_COMPILER=" + str(args.clang_cl.resolve()),
            "-DCMAKE_CXX_COMPILER=" + str(args.clang_cl.resolve()),
            "-DCMAKE_MAKE_PROGRAM=" + str(args.ninja.resolve()),
            "-DAOCL_ENABLE_THREADS=OFF", "-DNATIVE_ENABLE_THREADS=OFF",
            "-DENABLE_STRICT_WARNINGS=OFF"] + [
                "-DAOCL_EXCLUDE_" + name + "=ON"
                for name in ("BZIP2", "LZ4", "LZ4HC", "SNAPPY", "ZLIB", "ZSTD")]),
        ("build", [str(args.cmake.resolve()), "--build", str(build),
                    "--target", "aocl_compression", "-j", "4"]),
        ("wrapper", [str(args.clang_cl.resolve()), "/nologo", "/O2", "/MD", "/LD",
            "/D_7ZIP_ST", "/DLZMA_DLL_IMPORT=1", "/I" + str(source),
            "/I" + str(build / "generated/algos/common"),
            "/Fo" + str(build / "aocl_trial.obj"),
            "/Fe" + str(build / "aocl_trial.dll"),
            str(app / "scripts/aocl_lzma_trial.c"), "/link", str(build / "aocl_compression.lib")]),
    ]
    for label, command in commands:
        text = "call " + subprocess.list2cmdline([str(args.vcvars.resolve(strict=True))])
        text += " && " + subprocess.list2cmdline(command)
        result = subprocess.run(["cmd.exe", "/d", "/s", "/c", text],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (build / (label + "-trial.log")).write_bytes(result.stdout)
        print(label, result.returncode, result.stdout.decode(errors="replace")[-2000:], flush=True)
        result.check_returncode()


if __name__ == "__main__":
    main()
