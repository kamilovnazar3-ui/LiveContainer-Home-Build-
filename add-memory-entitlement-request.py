#!/usr/bin/env python3
"""Embed and verify Increased Memory Limit requests in the unsigned LiveContainer IPA.

The archive is made with CODE_SIGNING_ALLOWED=NO. Source entitlement files alone
are not visible to sideloaders that inspect Mach-O signatures. This helper adds
a minimal ad-hoc request to the host and LiveProcess executables. The sideloader
must replace those ad-hoc signatures with the user's provisioning profile.
"""
from pathlib import Path
import os
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

KEY = "com.apple.developer.kernel.increased-memory-limit"


def read_entitlements(binary: Path, required: bool = True) -> dict:
    result = subprocess.run(
        ["ldid", "-e", str(binary)],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        if required:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise SystemExit(f"ldid could not read entitlements from {binary}: {detail}")
        return {}
    if not result.stdout.strip():
        if required:
            raise SystemExit(f"ldid returned no entitlements for {binary}")
        return {}
    try:
        value = plistlib.loads(result.stdout)
    except Exception as error:
        raise SystemExit(f"Cannot parse entitlements from {binary}: {error}")
    if not isinstance(value, dict):
        raise SystemExit(f"Entitlements for {binary} are not a dictionary")
    return value


def verify_request(binary: Path) -> None:
    entitlements = read_entitlements(binary)
    if entitlements.get(KEY) is not True:
        raise SystemExit(f"{binary} does not carry {KEY}=true")
    print(f"PASS: {KEY}=true in {binary.name}")


def add_request(binary: Path, entitlements_file: Path) -> None:
    # Preserve any existing ad-hoc entitlement requests.
    entitlements = read_entitlements(binary, required=False)
    entitlements[KEY] = True
    with entitlements_file.open("wb") as stream:
        plistlib.dump(entitlements, stream, fmt=plistlib.FMT_XML, sort_keys=True)

    result = subprocess.run(
        ["ldid", "-S" + str(entitlements_file), str(binary)],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise SystemExit(f"ldid could not sign {binary}: {detail}")
    verify_request(binary)


def main() -> None:
    verify_only = len(sys.argv) == 3 and sys.argv[2] == "--verify-only"
    if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and not verify_only):
        raise SystemExit(
            "usage: add-memory-entitlement-request.py <LiveContainer IPA> [--verify-only]"
        )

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
            entries = archive.infolist()
            archive.extractall(root)
            # zipfile.extractall does not restore Unix executable bits.
            # Preserve the exact modes before rewriting the IPA with /usr/bin/zip.
            for entry in entries:
                target = root / entry.filename
                mode = stat.S_IMODE(entry.external_attr >> 16)
                if target.exists() and mode:
                    target.chmod(mode)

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

        if verify_only:
            verify_request(host_binary)
            verify_request(guest_binary)
            print(f"PASS: final IPA contains both memory entitlement requests: {ipa.name}")
            return

        entitlements_file = root / "memory-request.entitlements"
        add_request(host_binary, entitlements_file)
        add_request(guest_binary, entitlements_file)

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

    print(f"PASS: host and LiveProcess memory entitlement requests embedded in {ipa.name}")


if __name__ == "__main__":
    main()
