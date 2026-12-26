#!/usr/bin/env python3
"""Embed an explicit Increased Memory Limit request into the unsigned IPA binaries.

Xcode archive is produced with CODE_SIGNING_ALLOWED=NO. The source .entitlements
files alone are not visible to a sideloader that inspects the Mach-O signature.
This adds a minimal ad-hoc entitlement request to the host and LiveProcess
executables. The sideloader must replace that ad-hoc signature with the user's
provisioning profile at install time.
"""
from pathlib import Path
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import zipfile

KEY = "com.apple.developer.kernel.increased-memory-limit"


def run_ldid(binary: Path, entitlements_file: Path) -> None:
    # Preserve any existing ad-hoc entitlement requests, adding only this key.
    existing = {}
    extracted = subprocess.run(
        ["ldid", "-e", str(binary)],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if extracted.returncode == 0 and extracted.stdout.strip():
        try:
            value = plistlib.loads(extracted.stdout)
            if isinstance(value, dict):
                existing.update(value)
        except Exception as error:
            raise SystemExit(f"Cannot parse existing entitlements from {binary}: {error}")

    existing[KEY] = True
    with entitlements_file.open("wb") as stream:
        plistlib.dump(existing, stream, fmt=plistlib.FMT_XML, sort_keys=True)

    subprocess.run(
        ["ldid", "-S" + str(entitlements_file), str(binary)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    verified = subprocess.run(
        ["ldid", "-e", str(binary)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    result = plistlib.loads(verified.stdout)
    if not isinstance(result, dict) or result.get(KEY) is not True:
        raise SystemExit(f"{binary} does not carry {KEY}=true after ldid signing")
    print(f"PASS: embedded {KEY}=true in {binary.relative_to(binary.parents[2])}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: add-memory-entitlement-request.py <LiveContainer IPA>")

    ipa = Path(sys.argv[1]).resolve()
    if not ipa.is_file():
        raise SystemExit(f"IPA not found: {ipa}")
    if shutil.which("ldid") is None:
        raise SystemExit("ldid is required but was not found on PATH")

    with tempfile.TemporaryDirectory(prefix="lc-memory-request-") as temp_name:
        root = Path(temp_name)
        with zipfile.ZipFile(ipa) as archive:
            bad = archive.testzip()
            if bad:
                raise SystemExit(f"Input IPA CRC failure: {bad}")
            archive.extractall(root)

        payload = root / "Payload"
        apps = list(payload.glob("*.app"))
        if len(apps) != 1:
            raise SystemExit(f"Expected one app under Payload, found {len(apps)}")
        app = apps[0]

        app_info = plistlib.loads((app / "Info.plist").read_bytes())
        app_executable = app_info.get("CFBundleExecutable")
        if not app_executable:
            raise SystemExit("LiveContainer CFBundleExecutable is missing")
        host_binary = app / app_executable

        live_process = app / "PlugIns" / "LiveProcess.appex"
        extension_info_path = live_process / "Info.plist"
        if not extension_info_path.is_file():
            raise SystemExit("LiveProcess.appex is missing from the IPA")
        extension_info = plistlib.loads(extension_info_path.read_bytes())
        extension_executable = extension_info.get("CFBundleExecutable")
        if not extension_executable:
            raise SystemExit("LiveProcess CFBundleExecutable is missing")
        guest_binary = live_process / extension_executable

        for binary in (host_binary, guest_binary):
            if not binary.is_file():
                raise SystemExit(f"Required executable is missing: {binary}")

        entitlements_file = root / "memory-request.entitlements"
        run_ldid(host_binary, entitlements_file)
        run_ldid(guest_binary, entitlements_file)

        output = ipa.with_name(ipa.stem + "-memory-request" + ipa.suffix)
        if output.exists():
            output.unlink()
        subprocess.run(
            ["/usr/bin/zip", "-qry", str(output), "Payload"],
            cwd=root,
            check=True,
        )
        with zipfile.ZipFile(output) as archive:
            bad = archive.testzip()
            if bad:
                raise SystemExit(f"Output IPA CRC failure: {bad}")
        os.replace(output, ipa)

    print(f"PASS: host and LiveProcess entitlement requests embedded in {ipa.name}")


if __name__ == "__main__":
    main()
