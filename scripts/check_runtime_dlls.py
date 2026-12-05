"""Fails when a bundled Windows binary needs a Visual C++ runtime DLL that is not bundled.

A clean Windows 10/11 has no VC++ Redistributable: msvcp140.dll & co must ship next to
python.exe, or ctranslate2 (Whisper) and onnxruntime fail to import on the user's PC while
everything works on the build machine (where the redistributable is installed).

Usage: python -I scripts/check_runtime_dlls.py <dir> [<dir> ...]   (run by stage-runtime.mjs)
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

RUNTIME_PREFIXES = ("msvcp", "vcruntime", "concrt", "vcomp", "vccorlib")


def pe_imports(path: Path) -> list[str]:
    """Names of the DLLs a PE file imports (import directory only, enough for the VC runtime)."""
    data = path.read_bytes()
    if data[:2] != b"MZ":
        return []
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return []
    sections = struct.unpack_from("<H", data, pe + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    import_rva = struct.unpack_from("<I", data, opt + (112 if magic == 0x20B else 96) + 8)[0]
    table = [struct.unpack_from("<8sIIII", data, opt + opt_size + i * 40) for i in range(sections)]

    def offset(rva: int) -> int | None:
        for _, vsize, vaddr, rsize, raw in table:
            if vaddr <= rva < vaddr + max(vsize, rsize):
                return rva - vaddr + raw
        return None

    names: list[str] = []
    pos = offset(import_rva) if import_rva else None
    while pos is not None and pos + 20 <= len(data):
        name_rva = struct.unpack_from("<I", data, pos + 12)[0]
        if not name_rva:
            break
        start = offset(name_rva)
        if start is None:
            break
        names.append(data[start:data.index(b"\0", start)].decode("ascii", "replace").lower())
        pos += 20
    return names


def main(dirs: list[str]) -> int:
    roots = [Path(d) for d in dirs]
    bundled = {p.name.lower() for r in roots for p in r.rglob("*.dll")}
    missing: dict[str, list[str]] = {}
    for root in roots:
        for path in root.rglob("*"):
            if path.suffix.lower() not in (".dll", ".pyd", ".exe"):
                continue
            try:
                deps = pe_imports(path)
            except (OSError, struct.error, ValueError):
                continue
            for dep in deps:
                if dep.startswith(RUNTIME_PREFIXES) and dep not in bundled:
                    missing.setdefault(dep, []).append(str(path.relative_to(root)))
    for dep, users in sorted(missing.items()):
        print(f"MISSING {dep}: needed by {', '.join(users[:5])}{' …' if len(users) > 5 else ''}")
    if missing:
        print("Bundle the Visual C++ runtime next to python.exe (msvc-runtime wheel).")
        return 1
    print(f"VC++ runtime check OK ({len(bundled)} DLLs bundled)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
