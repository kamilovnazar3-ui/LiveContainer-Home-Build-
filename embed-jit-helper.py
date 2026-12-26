#!/usr/bin/env python3
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

if len(sys.argv) != 2:
    raise SystemExit("usage: embed-jit-helper.py <LiveContainer IPA>")

ipa = Path(sys.argv[1]).resolve()
if not ipa.is_file():
    raise SystemExit(f"IPA not found: {ipa}")

with tempfile.TemporaryDirectory(prefix="lc-jit-helper-") as temp_name:
    root = Path(temp_name)
    with zipfile.ZipFile(ipa) as archive:
        bad = archive.testzip()
        if bad:
            raise SystemExit(f"Input IPA CRC failure: {bad}")
        entries = archive.infolist()
        archive.extractall(root)
        # zipfile.extractall does not restore Unix executable bits.
        for entry in entries:
            target = root / entry.filename
            mode = stat.S_IMODE(entry.external_attr >> 16)
            if target.exists() and mode:
                target.chmod(mode)

    app_candidates = list((root / "Payload").glob("*.app"))
    if len(app_candidates) != 1:
        raise SystemExit(f"Expected one app under Payload, found {len(app_candidates)}")
    app = app_candidates[0]
    plugins = app / "PlugIns"
    share = plugins / "ShareExtension.appex"
    helper = plugins / "JITHelper.appex"
    if not (share / "Info.plist").is_file():
        raise SystemExit("ShareExtension.appex is missing; the archive must keep app extensions.")
    if helper.exists():
        shutil.rmtree(helper)
    shutil.copytree(share, helper)

    main_info_path = app / "Info.plist"
    helper_info_path = helper / "Info.plist"
    with main_info_path.open("rb") as stream:
        main_info = plistlib.load(stream)
    with helper_info_path.open("rb") as stream:
        helper_info = plistlib.load(stream)

    main_bundle_id = main_info.get("CFBundleIdentifier")
    if not main_bundle_id:
        raise SystemExit("Main app bundle identifier is missing.")

    # StikJIT resolves the iOS RemotePairing service with Bonjour. Both the containing
    # app and the helper extension need the matching local-network privacy declarations.
    remote_pairing_service = "_remotepairing._tcp"
    local_network_description = "Find the device's Remote Pairing service to enable JIT."
    for info in (main_info, helper_info):
        info["NSLocalNetworkUsageDescription"] = local_network_description
        services = info.get("NSBonjourServices", [])
        if not isinstance(services, list):
            raise SystemExit("NSBonjourServices must be an array in the app Info.plist.")
        if remote_pairing_service not in services:
            services.append(remote_pairing_service)
        info["NSBonjourServices"] = services

    with main_info_path.open("wb") as stream:
        plistlib.dump(main_info, stream, fmt=plistlib.FMT_XML, sort_keys=False)

    helper_info["CFBundleIdentifier"] = main_bundle_id + ".JITHelper"
    helper_info["CFBundleName"] = "JITHelper"
    helper_info["CFBundleDisplayName"] = "Built-in JIT Helper"
    helper_info["NSExtension"] = {
        "NSExtensionPointIdentifier": "com.apple.ar.viewer",
        "NSExtensionPrincipalClass": "StrataJITRequestHandler",
        "NSExtensionAttributes": {
            "NSExtensionActivationRule": "FALSEPREDICATE"
        },
        "NSExtensionContextClass": "NSExtensionContext",
        "NSExtensionContextHostClass": "NSExtensionContext",
    }
    helper_info["NSLocalNetworkUsageDescription"] = local_network_description

    # The package is unsigned for SideStore. Discard any inherited signature because
    # the cloned extension has a new identifier and a different NSExtension role.
    signature = helper / "_CodeSignature"
    if signature.exists():
        shutil.rmtree(signature)
    code_resources = helper / "CodeResources"
    if code_resources.exists():
        code_resources.unlink()

    with helper_info_path.open("wb") as stream:
        plistlib.dump(helper_info, stream, fmt=plistlib.FMT_XML, sort_keys=False)

    executable = helper_info.get("CFBundleExecutable")
    if not executable or not (helper / executable).is_file():
        raise SystemExit("The cloned JIT helper executable is missing.")
    output = ipa.with_name(ipa.stem + "-JITHelper" + ipa.suffix)
    if output.exists():
        output.unlink()
    files = [child.name for child in root.iterdir()]
    subprocess.run(
        ["/usr/bin/zip", "-qry", str(output), *files],
        cwd=root,
        check=True,
    )

    with zipfile.ZipFile(output) as archive:
        bad = archive.testzip()
        if bad:
            raise SystemExit(f"Output IPA CRC failure: {bad}")
        names = set(archive.namelist())
        required = {
            f"Payload/{app.name}/PlugIns/JITHelper.appex/Info.plist",
            f"Payload/{app.name}/PlugIns/JITHelper.appex/{executable}",
        }
        missing = sorted(required - names)
        if missing:
            raise SystemExit("Built-in JIT helper payload is incomplete:\n" + "\n".join(missing))
        info = plistlib.loads(archive.read(f"Payload/{app.name}/PlugIns/JITHelper.appex/Info.plist"))
        extension = info.get("NSExtension", {})
        if info.get("CFBundleIdentifier") != main_bundle_id + ".JITHelper":
            raise SystemExit("JIT helper bundle identifier verification failed.")
        if extension.get("NSExtensionPrincipalClass") != "StrataJITRequestHandler":
            raise SystemExit("JIT helper principal class verification failed.")
        for plist_path in (
            f"Payload/{app.name}/Info.plist",
            f"Payload/{app.name}/PlugIns/JITHelper.appex/Info.plist",
        ):
            privacy = plistlib.loads(archive.read(plist_path))
            if remote_pairing_service not in privacy.get("NSBonjourServices", []):
                raise SystemExit(f"Bonjour RemotePairing service missing from {plist_path}")
            if not privacy.get("NSLocalNetworkUsageDescription"):
                raise SystemExit(f"Local Network description missing from {plist_path}")

    print(f"PASS: embedded Built-in JIT helper at PlugIns/JITHelper.appex ({output.stat().st_size:,} bytes).")
