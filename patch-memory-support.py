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
    "LiveContainerSwiftUI/Views/StrataMemoryCapabilities.swift",
    "LiveContainerSwiftUI/Views/StrataMemoryRequestPolicy.swift",
    "LiveContainer/StrataProcessMemory.h",
    "LiveContainer/StrataProcessMemory.m",
    "LiveProcess/StrataGuestMemory.h",
    "LiveProcess/StrataGuestMemory.m",
):
    copy_file(relative)

# LiveProcess is a different process from the LiveContainer host. Give it its
# own sampler copy so the sample reads the extension's effective entitlement.
copy_file("LiveContainer/StrataProcessMemory.h", "LiveProcess/StrataProcessMemory.h")
copy_file("LiveContainer/StrataProcessMemory.m", "LiveProcess/StrataProcessMemory.m")
replace_once(
    root / "LiveProcess/StrataGuestMemory.m",
    '#import "../LiveContainer/StrataProcessMemory.h"',
    '#import "StrataProcessMemory.h"',
    "link the guest diagnostic helper against its process-local sampler"
)

# StosSign supplies the Apple App ID capability request flow used by Settings.
vendor_source = strata / "Vendor/StosSign"
vendor_target = root / "Vendor/StosSign"
if not (vendor_source / "Package.swift").is_file():
    raise SystemExit(f"StosSign Swift package is missing: {vendor_source}")
if not vendor_target.exists():
    shutil.copytree(vendor_source, vendor_target)
elif not (vendor_target / "Package.swift").is_file():
    raise SystemExit(f"Unexpected existing StosSign vendor directory: {vendor_target}")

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

# Link the local StosSign products into LiveContainerSwiftUI.
project_path = root / "LiveContainer.xcodeproj/project.pbxproj"
project = project_path.read_text()
if "A15000000000000000000000 /* StosSign */" not in project:
    build_files = """\t\tA15000000000000000000010 /* StosSign_API in Frameworks */ = {isa = PBXBuildFile; productRef = A15000000000000000000020 /* StosSign_API */; };
\t\tA15000000000000000000011 /* StosSign_Auth in Frameworks */ = {isa = PBXBuildFile; productRef = A15000000000000000000021 /* StosSign_Auth */; };
\t\tA15000000000000000000012 /* StosSign_Anisette in Frameworks */ = {isa = PBXBuildFile; productRef = A15000000000000000000022 /* StosSign_Anisette */; };
\t\tA15000000000000000000013 /* StosSign_Common in Frameworks */ = {isa = PBXBuildFile; productRef = A15000000000000000000023 /* StosSign_Common */; };
"""
    package_ref = """/* Begin XCLocalSwiftPackageReference section */
\t\tA15000000000000000000000 /* StosSign */ = {isa = XCLocalSwiftPackageReference; relativePath = Vendor/StosSign; };
/* End XCLocalSwiftPackageReference section */
"""
    products = """\t\tA15000000000000000000020 /* StosSign_API */ = {isa = XCSwiftPackageProductDependency; package = A15000000000000000000000 /* StosSign */; productName = StosSign_API; };
\t\tA15000000000000000000021 /* StosSign_Auth */ = {isa = XCSwiftPackageProductDependency; package = A15000000000000000000000 /* StosSign */; productName = StosSign_Auth; };
\t\tA15000000000000000000022 /* StosSign_Anisette */ = {isa = XCSwiftPackageProductDependency; package = A15000000000000000000000 /* StosSign */; productName = StosSign_Anisette; };
\t\tA15000000000000000000023 /* StosSign_Common */ = {isa = XCSwiftPackageProductDependency; package = A15000000000000000000000 /* StosSign */; productName = StosSign_Common; };
"""
    project = project.replace("/* End PBXBuildFile section */", build_files + "/* End PBXBuildFile section */", 1)
    if "/* Begin XCLocalSwiftPackageReference section */" in project:
        raise SystemExit("Unexpected existing local Swift package section.")
    if "/* Begin XCRemoteSwiftPackageReference section */" not in project:
        raise SystemExit("Could not locate Swift package reference section.")
    project = project.replace("/* Begin XCRemoteSwiftPackageReference section */",
                              package_ref + "/* Begin XCRemoteSwiftPackageReference section */", 1)
    if "/* End XCSwiftPackageProductDependency section */" not in project:
        raise SystemExit("Could not locate Swift package product dependency section.")
    project = project.replace("/* End XCSwiftPackageProductDependency section */",
                              products + "/* End XCSwiftPackageProductDependency section */", 1)

    phase_marker = "17413FB22D9C0BAE00F3F928 /* Frameworks */ = {"
    phase_start = project.find(phase_marker)
    phase_end = project.find("};", phase_start)
    if phase_start < 0 or phase_end < 0:
        raise SystemExit("Could not locate LiveContainerSwiftUI framework phase.")
    phase = project[phase_start:phase_end]
    phase_anchor = "\t\t\t\trunOnlyForDeploymentPostprocessing = 0;"
    phase_add = """\t\t\t\tA15000000000000000000013 /* StosSign_Common in Frameworks */,
\t\t\t\tA15000000000000000000012 /* StosSign_Anisette in Frameworks */,
\t\t\t\tA15000000000000000000011 /* StosSign_Auth in Frameworks */,
\t\t\t\tA15000000000000000000010 /* StosSign_API in Frameworks */,
"""
    if phase.count(phase_anchor) != 1:
        raise SystemExit("Unexpected LiveContainerSwiftUI framework phase layout.")
    phase = phase.replace(phase_anchor, phase_add + phase_anchor, 1)
    project = project[:phase_start] + phase + project[phase_end:]

    target_marker = "17413FB42D9C0BAE00F3F928 /* LiveContainerSwiftUI */ = {"
    target_start = project.find(target_marker)
    target_end = project.find("};", target_start)
    if target_start < 0 or target_end < 0:
        raise SystemExit("Could not locate LiveContainerSwiftUI native target.")
    target = project[target_start:target_end]
    dep_anchor = "\t\t\tpackageProductDependencies = (\n"
    dep_add = """\t\t\t\tA15000000000000000000023 /* StosSign_Common */,
\t\t\t\tA15000000000000000000022 /* StosSign_Anisette */,
\t\t\t\tA15000000000000000000021 /* StosSign_Auth */,
\t\t\t\tA15000000000000000000020 /* StosSign_API */,
"""
    if target.count(dep_anchor) != 1:
        raise SystemExit("Unexpected LiveContainerSwiftUI package dependencies layout.")
    target = target.replace(dep_anchor, dep_anchor + dep_add, 1)
    project = project[:target_start] + target + project[target_end:]

    project_anchor = "\t\t\tpackageReferences = (\n"
    project_add = "\t\t\t\tA15000000000000000000000 /* StosSign */,\n"
    if project.count(project_anchor) != 1:
        raise SystemExit("Could not locate unique PBXProject packageReferences list.")
    project = project.replace(project_anchor, project_anchor + project_add, 1)
    project_path.write_text(project)
    print("Linked StosSign products into LiveContainerSwiftUI.")

# LiveContainer's host target uses an explicit PBXGroup, so register its sampler.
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
