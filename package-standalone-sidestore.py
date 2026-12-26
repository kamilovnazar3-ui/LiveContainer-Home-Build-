#!/usr/bin/env python3
"""Package the patched SideStore.app as a standalone unsigned IPA for bootstrap installation."""
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile


EXPECTED_BUNDLE_ID = "com.SideStore.SideStore"


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: package-standalone-sidestore.py <SideStore.app> <output IPA>")
    app = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2]).resolve()
    if not app.is_dir():
        raise SystemExit(f"SideStore.app not found: {app}")
    info_path = app / "Info.plist"
    if not info_path.is_file():
        raise SystemExit("SideStore Info.plist is missing")
    info = plistlib.loads(info_path.read_bytes())
    if info.get("CFBundleIdentifier") != EXPECTED_BUNDLE_ID:
        raise SystemExit(
            "Unexpected SideStore bundle identifier: "
            + str(info.get("CFBundleIdentifier"))
        )
    executable = app / str(info.get("CFBundleExecutable", ""))
    if not executable.is_file():
        raise SystemExit("SideStore main executable is missing")
    if not (app / "Frameworks/OpenSSL.framework/OpenSSL").is_file():
        raise SystemExit("SideStore OpenSSL.framework is missing")

    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()
    with tempfile.TemporaryDirectory(prefix="standalone-sidestore-") as temp_name:
        root = Path(temp_name)
        payload = root / "Payload"
        payload.mkdir()
        shutil.copytree(app, payload / "SideStore.app", symlinks=True)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(payload.rglob("*")):
                relative = path.relative_to(root).as_posix()
                if path.is_dir():
                    info_entry = zipfile.ZipInfo(relative + "/")
                    info_entry.external_attr = (stat.S_IFDIR | stat.S_IMODE(path.stat().st_mode)) << 16
                    archive.writestr(info_entry, b"")
                else:
                    file_info = zipfile.ZipInfo(relative)
                    file_info.external_attr = (stat.S_IFREG | stat.S_IMODE(path.stat().st_mode)) << 16
                    archive.writestr(file_info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)

    with zipfile.ZipFile(output) as archive:
        bad = archive.testzip()
        if bad:
            raise SystemExit(f"Standalone SideStore IPA CRC failure: {bad}")
        required = {
            "Payload/SideStore.app/Info.plist",
            "Payload/SideStore.app/SideStore",
            "Payload/SideStore.app/Frameworks/OpenSSL.framework/OpenSSL",
        }
        missing = required - set(archive.namelist())
        if missing:
            raise SystemExit("Standalone SideStore IPA missing: " + ", ".join(sorted(missing)))
        packaged_info = plistlib.loads(archive.read("Payload/SideStore.app/Info.plist"))
        if packaged_info.get("CFBundleIdentifier") != EXPECTED_BUNDLE_ID:
            raise SystemExit("Packaged SideStore bundle identifier changed")
        executable_info = next(
            item for item in archive.infolist()
            if item.filename == "Payload/SideStore.app/SideStore"
        )
        mode = stat.S_IMODE(executable_info.external_attr >> 16)
        if not (mode & stat.S_IXUSR):
            raise SystemExit("Packaged SideStore executable lost its executable bit")

    print(
        f"PASS: standalone {EXPECTED_BUNDLE_ID} IPA packaged "
        f"({output.stat().st_size:,} bytes): {output}"
    )


if __name__ == "__main__":
    main()
