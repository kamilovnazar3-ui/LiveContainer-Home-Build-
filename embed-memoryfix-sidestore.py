#!/usr/bin/env python3
"""Replace the bundled SideStore binary with the Increased Memory Limit fix build.

The source is built from the pinned LiveContainer/SideStore tree after applying
patch-sidestore-memory-fix.py. This packager keeps the existing LiveContainer
payload and LCAppInfo.plist, verifies OpenSSL ABI compatibility, converts
SideStore to the embedded dylib form, and verifies both memory requests.
"""
from pathlib import Path
import hashlib
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

MEMORY_KEY = "com.apple.developer.kernel.increased-memory-limit"
EXPECTED_VERSION = "0.7.0-memoryfix"
EXPECTED_SDK = "iphoneos27.2"
EMBEDDED_RELATIVE = Path("Frameworks/SideStoreApp.framework")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_entitlements(binary: Path) -> dict:
    result = subprocess.run(
        ["ldid", "-e", str(binary)],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0 or not result.stdout.strip():
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise SystemExit(f"Cannot read Mach-O entitlements from {binary.name}: {detail}")
    try:
        value = plistlib.loads(result.stdout)
    except Exception as error:
        raise SystemExit(f"Cannot parse Mach-O entitlements from {binary.name}: {error}")
    require(isinstance(value, dict), f"Invalid entitlements dictionary in {binary.name}")
    return value


def zip_mode(entry: zipfile.ZipInfo) -> int:
    return stat.S_IMODE(entry.external_attr >> 16)


def manifest(archive: zipfile.ZipFile) -> dict:
    result = {}
    for entry in archive.infolist():
        digest = None if entry.is_dir() else hashlib.sha256(archive.read(entry)).hexdigest()
        result[entry.filename] = (digest, zip_mode(entry))
    return result


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(
            "usage: embed-memoryfix-sidestore.py <built SideStore.app> <LiveContainer IPA>"
        )
    source_app = Path(sys.argv[1]).resolve()
    ipa = Path(sys.argv[2]).resolve()
    require(source_app.is_dir(), f"SideStore.app not found: {source_app}")
    require(ipa.is_file(), f"LiveContainer IPA not found: {ipa}")
    for tool in ("dylibify", "ldid"):
        require(shutil.which(tool) is not None, f"{tool} is required on PATH")

    source_info_path = source_app / "Info.plist"
    source_binary = source_app / "SideStore"
    source_openssl = source_app / "Frameworks/OpenSSL.framework/OpenSSL"
    require(source_info_path.is_file(), "Patched SideStore Info.plist is missing")
    require(source_binary.is_file(), "Patched SideStore executable is missing")
    require(source_openssl.is_file(), "Patched SideStore OpenSSL.framework is missing")

    source_info = plistlib.loads(source_info_path.read_bytes())
    require(
        source_info.get("CFBundleShortVersionString") == EXPECTED_VERSION,
        "Unexpected SideStore version: "
        + str(source_info.get("CFBundleShortVersionString")),
    )
    require(
        source_info.get("DTSDKName") == EXPECTED_SDK,
        "Unexpected SideStore SDK: " + str(source_info.get("DTSDKName")),
    )

    with tempfile.TemporaryDirectory(prefix="lc-memoryfix-sidestore-") as temp_name:
        root = Path(temp_name)
        with zipfile.ZipFile(ipa) as archive:
            bad = archive.testzip()
            require(bad is None, f"Input IPA CRC failure: {bad}")
            entries = archive.infolist()
            archive.extractall(root)
            # Restore executable and directory modes; extractall otherwise loses them.
            for entry in entries:
                target = root / entry.filename
                mode = zip_mode(entry)
                if target.exists() and mode:
                    target.chmod(mode)

        payload = root / "Payload"
        apps = list(payload.glob("*.app"))
        require(len(apps) == 1, f"Expected one host app, found {len(apps)}")
        app = apps[0]
        embedded = app / EMBEDDED_RELATIVE
        require(embedded.is_dir(), f"Bundled SideStore framework not found: {embedded}")

        old_openssl = embedded / "Frameworks/OpenSSL.framework/OpenSSL"
        require(old_openssl.is_file(), "Existing embedded OpenSSL.framework is missing")
        require(
            sha256(source_openssl) == sha256(old_openssl),
            "SideStore memoryfix OpenSSL does not match the LiveContainer bundled ABI; "
            "refusing to replace the embedded SideStore.",
        )

        lc_app_info = embedded / "LCAppInfo.plist"
        require(lc_app_info.is_file(), "Existing LCAppInfo.plist is missing")
        lc_app_info_bytes = lc_app_info.read_bytes()

        shutil.rmtree(embedded)
        shutil.copytree(source_app, embedded, symlinks=True)
        (embedded / "LCAppInfo.plist").write_bytes(lc_app_info_bytes)

        input_executable = embedded / "SideStore"
        converted_executable = embedded / "SideStore.dylib"
        subprocess.run(
            ["dylibify", str(input_executable), str(converted_executable)],
            check=True,
        )
        input_executable.unlink()
        converted_executable.rename(input_executable)
        subprocess.run(["ldid", "-S", str(input_executable)], check=True)

        # The host LiveWidgetExtension was already retained by the upstream
        # SideStore packaging script. The embedded SideStore must not carry a
        # second copy of its app extension.
        for extension in sorted(embedded.rglob("*.appex"), reverse=True):
            shutil.rmtree(extension)
        for signature in sorted(app.rglob("_CodeSignature"), reverse=True):
            shutil.rmtree(signature)

        binary_data = input_executable.read_bytes()
        require(
            len(binary_data) >= 16
            and struct.unpack_from("<I", binary_data)[0] == 0xFEEDFACF
            and struct.unpack_from("<I", binary_data, 12)[0] == 6,
            "Embedded SideStore is not a 64-bit MH_DYLIB.",
        )
        require(
            b"INCREASED_MEMORY_LIMIT" in binary_data
            and MEMORY_KEY.encode() in binary_data
            and b"bundleIdCapabilities" in binary_data,
            "The embedded SideStore binary does not contain the Increased Memory Limit provisioning fix.",
        )

        host_info = plistlib.loads((app / "Info.plist").read_bytes())
        host_executable = app / host_info.get("CFBundleExecutable", "")
        guest_info_path = app / "PlugIns/LiveProcess.appex/Info.plist"
        require(host_executable.is_file(), "LiveContainer host executable is missing")
        require(guest_info_path.is_file(), "LiveProcess.appex is missing")
        guest_info = plistlib.loads(guest_info_path.read_bytes())
        guest_executable = app / "PlugIns/LiveProcess.appex" / guest_info.get("CFBundleExecutable", "")
        require(guest_executable.is_file(), "LiveProcess executable is missing")

        for executable in (host_executable, guest_executable):
            entitlements = read_entitlements(executable)
            require(
                entitlements.get(MEMORY_KEY) is True,
                f"{executable.name} lost the Increased Memory Limit request before installation.",
            )

        output = ipa.with_name(ipa.stem + "-memoryfix" + ipa.suffix)
        if output.exists():
            output.unlink()
        subprocess.run(
            ["/usr/bin/zip", "-qry", str(output), "Payload"],
            cwd=root,
            check=True,
        )

        with zipfile.ZipFile(ipa) as before_archive, zipfile.ZipFile(output) as after_archive:
            bad = after_archive.testzip()
            require(bad is None, f"Output IPA CRC failure: {bad}")
            before = manifest(before_archive)
            after = manifest(after_archive)
            embedded_prefix = f"Payload/{app.name}/{EMBEDDED_RELATIVE}/"
            expected_host = {
                name: value
                for name, value in before.items()
                if not name.startswith(embedded_prefix)
                and "/_CodeSignature/" not in name
            }
            actual_host = {
                name: value
                for name, value in after.items()
                if not name.startswith(embedded_prefix)
                and "/_CodeSignature/" not in name
            }
            # The packaging operation may only replace SideStoreApp.framework.
            require(
                expected_host == actual_host,
                "Unexpected payload or Unix permission changes outside SideStoreApp.framework.",
            )
        output.replace(ipa)
        require(ipa.is_file(), "Patched LiveContainer IPA was not restored to its original path.")

    print(
        "PASS: patched SideStore embedded; OpenSSL ABI matched; "
        "host and LiveProcess memory requests retained."
    )


if __name__ == "__main__":
    main()
