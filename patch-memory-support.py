#!/usr/bin/env python3
from pathlib import Path
import plistlib
import shutil
import sys

if len(sys.argv) != 3:
    raise SystemExit("usage: patch-memory-support.py <LiveContainer source> <Strata source>")

root, strata = (Path(arg).resolve() for arg in sys.argv[1:])

def replace_once(path, old, new, label):
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}: {path.relative_to(root)}")

def copy_file(relative, destination=None):
    source = strata / relative
    if not source.is_file():
        raise SystemExit(f"Required Strata memory source is missing: {source}")
    target = root / (destination or relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)

# Restore the App ID capability manager and per-process memory diagnostics.
for relative in (
    "LiveContainer/StrataProcessMemory.h",
    "LiveContainer/StrataProcessMemory.m",
    "LiveProcess/StrataGuestMemory.h",
    "LiveProcess/StrataGuestMemory.m",
):
    copy_file(relative)

# LiveProcess uses the StrataProcessMemory implementation already linked into
# LiveContainerShared.framework. Keep a single definition and call it from the
# extension through the framework dependency already present in the Xcode project.

# Keep Game Mode declared on the actual host app. On iOS 27 this is relevant
# to the memory budget available to guest code hosted by LiveContainer.
info_path = root / "LiveContainer/Info.plist"
info = plistlib.loads(info_path.read_bytes())
info["GCSupportsGameMode"] = True
info["LSSupportsGameMode"] = True
info_path.write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_XML, sort_keys=False))
print("Enabled Game Mode declarations in LiveContainer/Info.plist.")

utils_header = root / "LiveContainerSwiftUI/Utilities/LCUtils.h"
replace_once(
    utils_header,
    "@interface LCUtils : NSObject\n",
    "@interface LCUtils : NSObject\n+ (NSDictionary *)strataMemoryStatus;\n",
    "declare installed and running memory status"
)

utils = root / "LiveContainerSwiftUI/Utilities/LCUtils.m"
replace_once(
    utils,
    '#import <IOKit/IOKitLib.h>\n',
    '#import <IOKit/IOKitLib.h>\n#import <os/proc.h>\n#import <mach/mach.h>\n',
    "import process memory accounting APIs"
)
memory_status = r''' + (NSDictionary *)strataMemoryStatus {
    void *task = SecTaskCreateFromSelf(NULL);
    BOOL (^flag)(NSString *) = ^BOOL(NSString *key) {
        if (!task) return NO;
        CFTypeRef value = SecTaskCopyValueForEntitlement(task, (__bridge CFStringRef)key, NULL);
        BOOL enabled = value && CFEqual(value, kCFBooleanTrue);
        if (value) CFRelease(value);
        return enabled;
    };
    NSString *memoryKey = @"com.apple.developer.kernel.increased-memory-limit";
    NSString *addressKey = @"com.apple.developer.kernel.extended-virtual-addressing";
    NSString *debugKey = @"com.apple.developer.kernel.increased-debugging-memory-limit";
    BOOL hostMemory = flag(memoryKey), hostAddress = flag(addressKey), hostDebug = flag(debugKey);
    CFTypeRef signedIDValue = task ? SecTaskCopyValueForEntitlement(task, CFSTR("application-identifier"), NULL) : NULL;
    NSString *hostSignedID = signedIDValue && CFGetTypeID(signedIDValue) == CFStringGetTypeID() ? [(__bridge NSString *)signedIDValue copy] : @"";
    if (signedIDValue) CFRelease(signedIDValue);
    if (task) CFRelease(task);

    NSBundle *guest = [NSBundle bundleWithPath:[NSBundle.mainBundle.builtInPlugInsPath stringByAppendingPathComponent:@"LiveProcess.appex"]];
    NSString *xml = guest.executablePath ? getExecutableEntitlementXML(guest.executablePath) : nil;
    NSDictionary *entitlements = xml ? [NSPropertyListSerialization propertyListWithData:[xml dataUsingEncoding:NSUTF8StringEncoding] options:0 format:nil error:nil] : nil;

    NSURL *root = [NSFileManager.defaultManager containerURLForSecurityApplicationGroupIdentifier:[LCSharedUtils appGroupID]];
    NSData *sampleData = root ? [NSData dataWithContentsOfURL:[root URLByAppendingPathComponent:@"Library/StrataDiagnostics/guest-memory.json"]] : nil;
    NSDictionary *sample = sampleData ? [NSJSONSerialization JSONObjectWithData:sampleData options:0 error:nil] : nil;
    if (![sample isKindOfClass:NSDictionary.class] || ![sample[@"schema"] isEqual:@1]) sample = @{};

    task_vm_info_data_t vm = {0};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    BOOL footprintReported = task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &count) == KERN_SUCCESS;
    return @{
        @"footprintReported":@(footprintReported),
        @"usedMB":@(footprintReported ? vm.phys_footprint / (1024 * 1024) : 0),
        @"guestSample":sample,
        @"hostMemory":@(hostMemory),
        @"hostAddress":@(hostAddress),
        @"hostDebugMemory":@(hostDebug),
        @"guestDebugMemory":@([entitlements[debugKey] boolValue]),
        @"guestMemory":@([entitlements[memoryKey] boolValue]),
        @"guestAddress":@([entitlements[addressKey] boolValue]),
        @"hostSignedID":hostSignedID,
        @"guestSignedID":[entitlements[@"application-identifier"] isKindOfClass:NSString.class] ? entitlements[@"application-identifier"] : @"",
        @"guestID":guest.bundleIdentifier ?: @"",
        @"teamID":[LCSharedUtils teamIdentifier] ?: @"",
        @"availableMB":@(os_proc_available_memory() / (1024 * 1024)),
        @"physicalMB":@(NSProcessInfo.processInfo.physicalMemory / (1024 * 1024))
    };
}
'''
replace_once(
    utils,
    "#pragma mark Certificate & password\n",
    memory_status + "\n#pragma mark Certificate & password\n",
    "read signed host and LiveProcess entitlements plus real process memory headroom"
)

settings = root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"
replace_once(
    settings,
    "\n                Section {\n                    Picker(selection: $selected32BitEmulator) {",
    "\n                Section {\n                    NavigationLink(\"Memory and signing permissions\") { StrataMemorySettings() }\n                }\n                Section {\n                    Picker(selection: $selected32BitEmulator) {",
    "restore Memory and signing permissions in main Settings"
)

bootstrap = root / "LiveContainer/LCBootstrap.m"
replace_once(
    bootstrap,
    '#import "utils.h"\n',
    '#import "utils.h"\n#import "StrataProcessMemory.h"\n',
    "import host-process memory diagnostics"
)
replace_once(
    bootstrap,
    "    if (selectedApp || isSideStore) {\n",
    "    if (selectedApp || isSideStore) {\n"
    "        if (!isLiveProcess) {\n"
    "            StrataStartProcessMemoryDiagnostics([LCSharedUtils appGroupID], selectedApp ?: @\"builtinSideStore\", @\"inProcess\");\n"
    "        }\n",
    "sample real in-process guest entitlement and memory headroom"
)

live_main = root / "LiveProcess/main.m"
replace_once(
    live_main,
    '#import "../LiveContainer/LCSharedUtils.h"\n',
    '#import "../LiveContainer/LCSharedUtils.h"\n#import "StrataGuestMemory.h"\n',
    "import LiveProcess memory diagnostics"
)
replace_once(
    live_main,
    "    return LiveContainerMain(argc, argv);",
    "    StrataStartGuestMemoryDiagnostics([LCSharedUtils appGroupID], (NSString *)(appInfo[@\"selected\"] ?: @\"Guest\"));\n"
    "    return LiveContainerMain(argc, argv);",
    "sample real LiveProcess entitlement and process memory headroom"
)

# Provide read-only diagnostics. Memory entitlement provisioning belongs to
# the sideloading profile: LiveProcess must use the LiveContainer main profile.
memory_view = root / "LiveContainerSwiftUI/Views/StrataMemoryCapabilities.swift"
memory_view.write_text(r'''import SwiftUI

struct StrataMemorySettings: View {
    @State private var snapshot: [String: Any] = [:]

    private var sample: [String: Any] {
        snapshot["guestSample"] as? [String: Any] ?? [:]
    }

    private func megabytes(_ value: Any?) -> UInt64 {
        if let number = value as? NSNumber { return number.uint64Value / 1_048_576 }
        if let number = value as? UInt64 { return number / 1_048_576 }
        return 0
    }

    private func refresh() {
        snapshot = LCUtils.strataMemoryStatus() as? [String: Any] ?? [:]
    }

    var body: some View {
        Form {
            Section("Installed process permissions") {
                Label(
                    snapshot["hostMemory"] as? Bool == true
                        ? "LiveContainer: Increased Memory Limit present"
                        : "LiveContainer: standard memory entitlement",
                    systemImage: "memorychip"
                )
                Label(
                    snapshot["guestMemory"] as? Bool == true
                        ? "LiveProcess executable: Increased Memory Limit requested"
                        : "LiveProcess executable: standard memory request",
                    systemImage: "app.connected.to.app.below.fill"
                )
                Text("Available to LiveContainer now: \(snapshot["availableMB"] as? UInt64 ?? (snapshot["availableMB"] as? NSNumber)?.uint64Value ?? 0) MB")
                Button("Refresh status", action: refresh)
            }

            Section("Latest guest-process sample") {
                if let guest = sample["guest"] as? String {
                    Text(guest).font(.headline)
                    Text("PID: \(sample["pid"] as? Int ?? 0)").font(.caption)
                    Label(
                        sample["increasedMemoryEntitlement"] as? Bool == true
                            ? "Running guest: Increased Memory Limit active"
                            : "Running guest: standard memory entitlement",
                        systemImage: "memorychip"
                    )
                    if sample["availableReported"] as? Bool == true {
                        Text("Available to running guest at sample: \(megabytes(sample["availableBytes"])) MB")
                    }
                    if sample["footprintReported"] as? Bool == true {
                        Text("Running guest memory used at sample: \(megabytes(sample["footprintBytes"])) MB")
                    }
                    if let timestamp = sample["sampledAt"] as? Double {
                        Text("Sampled: \(Date(timeIntervalSince1970: timestamp).formatted(date: .abbreviated, time: .standard))")
                            .font(.caption)
                    }
                } else {
                    Text("Launch a guest app, let it run briefly, then return here and tap Refresh status.")
                }
            }

            Section("How LiveContainer memory is provisioned") {
                Text("Guest apps run inside LiveProcess. LiveProcess must receive the same signing entitlements as the main LiveContainer app. The running-process sample above is the effective runtime check.")
                Text("When installing through SideStore, choose “Keep All Extensions (Use Main Profile)”. This signs LiveProcess with the main LiveContainer profile. Do not create a separate LiveProcess App ID for this installation mode.")
                Text("With Impactor, use “Only Register Main Bundle”. The installer adds the Increased Memory Limit capability to LiveContainer and uses the main profile for its extensions.")
                Text("This page is read-only. It does not sign in to Apple or modify App IDs. iOS determines the actual memory headroom dynamically.")
            }
        }
        .navigationTitle("Memory")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear(perform: refresh)
    }
}
''')
print("Installed read-only memory diagnostics; removed the in-app Apple capability sign-in flow.")

# LiveContainer's host target uses an explicit PBXGroup, so register its sampler.
project_path = root / "LiveContainer.xcodeproj/project.pbxproj"
project = project_path.read_text()
if "A20000000000000000000001 /* StrataProcessMemory.m in Sources */" not in project:
    build_file = "\t\tA20000000000000000000001 /* StrataProcessMemory.m in Sources */ = {isa = PBXBuildFile; fileRef = A20000000000000000000002 /* StrataProcessMemory.m */; };\n"
    file_refs = (
        "\t\tA20000000000000000000002 /* StrataProcessMemory.m */ = {isa = PBXFileReference; lastKnownFileType = sourcecode.c.objc; path = StrataProcessMemory.m; sourceTree = \"<group>\"; };\n"
        "\t\tA20000000000000000000003 /* StrataProcessMemory.h */ = {isa = PBXFileReference; lastKnownFileType = sourcecode.c.h; path = StrataProcessMemory.h; sourceTree = \"<group>\"; };\n"
    )
    if any(token in project for token in ("A20000000000000000000001", "A20000000000000000000002", "A20000000000000000000003")):
        raise SystemExit("StrataProcessMemory PBX identifiers are unexpectedly occupied.")
    project = project.replace("/* End PBXBuildFile section */", build_file + "/* End PBXBuildFile section */", 1)
    project = project.replace("/* End PBXFileReference section */", file_refs + "/* End PBXFileReference section */", 1)
    group_anchor = "\t\t\t\t172CA85A2D9D721700CF6989 /* LCBootstrap.m */,\n"
    group_add = (
        "\t\t\t\tA20000000000000000000002 /* StrataProcessMemory.m */,\n"
        "\t\t\t\tA20000000000000000000003 /* StrataProcessMemory.h */,\n"
    )
    if project.count(group_anchor) != 1:
        raise SystemExit("Could not locate LiveContainer PBXGroup child list.")
    project = project.replace(group_anchor, group_add + group_anchor, 1)
    source_anchor = "\t\t\t\tE1292C0B2DCA43560065E12D /* LCBootstrap.m in Sources */,\n"
    if project.count(source_anchor) != 1:
        raise SystemExit("Could not locate LiveContainer main target Sources phase.")
    project = project.replace(source_anchor, source_anchor + "\t\t\t\tA20000000000000000000001 /* StrataProcessMemory.m in Sources */,\n", 1)
    project_path.write_text(project)
    print("Registered host process memory sampler with the LiveContainer target.")

print("Memory permission, diagnostics and Game Mode integration completed.")
