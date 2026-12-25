#!/usr/bin/env python3
from pathlib import Path
import shutil
import sys

if len(sys.argv) != 4:
    raise SystemExit("usage: patch-builtin-jit.py <LiveContainer source> <Strata source> <StikJIT source>")

root, strata, stikjit = (Path(arg).resolve() for arg in sys.argv[1:])

def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}")

def copy_file(source: Path, destination: Path) -> None:
    if not source.is_file():
        raise SystemExit(f"Required upstream JIT source is missing: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)

# StikJIT is built as its official XCFramework by the CI workflow.
# The extension links the framework as a module; do not compile its private
# Swift sources and static FFI archive directly into ShareExtension.
if not (stikjit / "project.yml").is_file():
    raise SystemExit(f"Pinned StikJIT project.yml is missing: {stikjit}")
framework = root / "Vendor" / "StikJIT" / "StikJIT.xcframework" / "ios-arm64" / "StikJIT.framework"
if not (framework / "StikJIT").is_file():
    raise SystemExit(
        "StikJIT.xcframework must be built before applying this patch: "
        f"{framework}"
    )

vendor = root / "Vendor" / "StikJIT"
copy_file(stikjit / "LICENSE", vendor / "LICENSE")
(vendor / "UPSTREAM.txt").write_text(
    "https://github.com/StikDebug/StikJIT\n"
    "a9ccad90c7a8cb547f77ff338890e6633a65ac43\n"
)

# Copy the Strata app-side coordinator, pairing validation and handoff protocol.
for relative in (
    "LiveContainerSwiftUI/Views/LiveBoardBuiltInJIT.swift",
    "LiveContainerSwiftUI/Views/LiveBoardJITSetup.swift",
    "LiveContainerSwiftUI/Views/StrataPairingRecord.swift",
    "LiveContainerSwiftUI/Views/StrataJITHandoff.swift",
    "LiveContainerSwiftUI/Views/StrataJITScriptPolicy.swift",
    "LiveContainerSwiftUI/Views/StrataJITScriptSelection.swift",
    "ShareExtension/StrataJITWorker.swift",
    "ShareExtension/StrataJITScriptSafety.swift",
    "ShareExtension/EXExtensionContextImplementationHook.m",
    "LiveProcess/StrataJITGuestGate.h",
    "LiveProcess/StrataJITGuestGate.m",
):
    copy_file(strata / relative, root / relative)

copy_file(
    strata / "MultitaskSupport/StrataGuestAcknowledgement.h",
    root / "LiveContainerSwiftUI/MultitaskSupport/StrataGuestAcknowledgement.h"
)

# The copied setup view should only expose the requested JIT and diagnostics sections.
setup_view = root / "LiveContainerSwiftUI/Views/LiveBoardJITSetup.swift"
replace_once(
    setup_view,
    '                Section { NavigationLink("Memory and signing permissions") { StrataMemorySettings() } }\n',
    '',
    "remove unrelated Strata memory settings link"
)
replace_once(
    setup_view,
    'Text("Built-in JIT uses a guest process to keep its debugger connection alive. Normal launch requests open that guest full-screen. Keep app extensions when installing Strata. On newer iOS versions, the guest may also need a compatible JIT script in its app settings.").foregroundStyle(.secondary)',
    'Text("Built-in JIT keeps the guest process paused until the debugger attaches. Keep app extensions when installing LiveContainer. On iOS versions with TXM/SPTM, the guest also needs a compatible JIT script in its app settings.").foregroundStyle(.secondary)',
    "adapt setup instructions for LiveContainer guest windows"
)

replace_once(
    setup_view,
    'Text("Enable Developer Mode in iPhone Settings. Connect LocalDevVPN and Wi-Fi before using Launch with JIT. The first launch may download a developer disk image.")',
    'Text("Enable Developer Mode, connect LocalDevVPN and Wi-Fi, and allow Local Network access for LiveContainer when prompted. StikJIT discovers the Remote Pairing service automatically. The first launch may download a developer disk image.")',
    "explain Bonjour discovery and Local Network permission"
)
replace_once(
    setup_view,
    'TextField("Remote pairing port", text: $remotePairPort)',
    'TextField("Fallback RemotePairing port", text: $remotePairPort)',
    "clarify that the configured port is the discovery fallback"
)
replace_once(
    setup_view,
    'Text("Copy the Device IP/Endpoint and RemotePair Port from your working SideStore connection. This does not change VPN settings.").font(.footnote).foregroundStyle(.secondary)',
    'Text("The helper first discovers the Remote Pairing port through Bonjour. These values are used as fallback when discovery is unavailable; copy them from your working SideStore connection. This does not change VPN settings.").font(.footnote).foregroundStyle(.secondary)',
    "document automatic RemotePairing discovery and fallback settings"
)

worker = root / "ShareExtension/StrataJITWorker.swift"
replace_once(
    worker,
    "import Foundation\n",
    "import Foundation\nimport StikJIT\n",
    "import the prebuilt StikJIT XCFramework into the helper extension"
)
replace_once(
    worker,
    "StikJIT.Configuration(deviceAddress: address, rsdPort: endpointPort)",
    "StikJIT.Configuration(deviceAddress: address, rsdPort: endpointPort, automaticallyDiscoverRSDPort: true)",
    "discover the actual RemotePairing port instead of assuming 49152"
)

# Link the prebuilt XCFramework into the helper extension. Its own framework
# build owns idevice FFI and IOKit linkage; the host app does not link these APIs.
xcconfig = root / "xcconfigs/ShareExtension.xcconfig"
xcconfig.write_text(xcconfig.read_text().rstrip() + """

FRAMEWORK_SEARCH_PATHS = $(inherited) $(SRCROOT)/Vendor/StikJIT/StikJIT.xcframework/ios-arm64
DEAD_CODE_STRIPPING = YES
""")

# ShareExtension has target-level overrides in the upstream project file.
# Put the framework linker option and iOS 17.4 minimum on that target explicitly;
# target-level OTHER_LDFLAGS and deployment settings otherwise override xcconfig.
project_file = root / "LiveContainer.xcodeproj/project.pbxproj"
project_source = project_file.read_text()
for config_id, config_name in (
    ("17E23DEB2F443A9300C55733", "Debug"),
    ("17E23DEC2F443A9300C55733", "Release"),
):
    marker = f"{config_id} /* {config_name} */ = {{"
    start = project_source.find(marker)
    if start < 0:
        raise SystemExit(f"Could not find ShareExtension {config_name} build settings.")
    name_marker = f"name = {config_name};"
    name_end = project_source.find(name_marker, start)
    end = project_source.find("};", name_end)
    if name_end < 0 or end < 0:
        raise SystemExit(f"Could not find end of ShareExtension {config_name} build settings.")
    end += 2
    block = project_source[start:end]
    if block.count('OTHER_LDFLAGS = "";') != 1:
        raise SystemExit(f"Unexpected ShareExtension {config_name} OTHER_LDFLAGS.")
    if block.count("IPHONEOS_DEPLOYMENT_TARGET = 16.0;") != 1:
        raise SystemExit(f"Unexpected ShareExtension {config_name} deployment target.")
    block = block.replace(
        'OTHER_LDFLAGS = "";',
        'OTHER_LDFLAGS = ("$(inherited)", "-framework", "StikJIT",);'
    )
    block = block.replace(
        "IPHONEOS_DEPLOYMENT_TARGET = 16.0;",
        "IPHONEOS_DEPLOYMENT_TARGET = 17.4;"
    )
    project_source = project_source[:start] + block + project_source[end:]
project_file.write_text(project_source)
print("Configured the ShareExtension target to link StikJIT on iOS 17.4+.")

# Add the helper-facing API to LCUtils.
utils_h = root / "LiveContainerSwiftUI/Utilities/LCUtils.h"
replace_once(
    utils_h,
    '+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler API_AVAILABLE(ios(16.0));',
    '+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler API_AVAILABLE(ios(16.0));\n'
    '+ (void)launchMultitaskGuestApp:(NSString *)displayName waitForJIT:(BOOL)waitForJIT completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler API_AVAILABLE(ios(16.0));\n'
    '+ (BOOL)strataCanDebug;\n'
    '+ (NSObject *)strataStartJITHelper:(NSDictionary *)payload error:(NSError **)error;\n'
    '+ (void)strataStopJITHelper:(NSObject *)helper;',
    "declare helper extension and JIT-aware guest launcher APIs"
)

utils_m = root / "LiveContainerSwiftUI/Utilities/LCUtils.m"
replace_once(
    utils_m,
    '#import "LiveContainerSwiftUI-Swift.h"\n',
    '#import "LiveContainerSwiftUI-Swift.h"\n\n'
    'extern void *SecTaskCreateFromSelf(CFAllocatorRef allocator);\n'
    'extern CFTypeRef SecTaskCopyValueForEntitlement(void *task, CFStringRef entitlement, CFErrorRef *error);\n'
    '@interface NSExtension (LCJITPrivate)\n'
    '- (void)_kill:(int)signal;\n'
    '@end\n',
    "declare Security entitlement checks and extension lifecycle selector"
)
old_launcher = '''+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler {
    if(!self.liveProcessBundleIdentifier) {
        NSError *error = [NSError errorWithDomain:displayName code:2 userInfo:@{NSLocalizedDescriptionKey: @"LiveProcess extension not found. Please reinstall LiveContainer and select Keep Extensions"}];
        if (completionHandler) completionHandler(nil, error);
        return;
    }
    
    NSUserDefaults *lcUserDefaults = NSUserDefaults.standardUserDefaults;
    NSString* bundleId = [lcUserDefaults stringForKey:@"selected"];
    NSString* dataUUID = [lcUserDefaults stringForKey:@"selectedContainer"];
    
    [lcUserDefaults removeObjectForKey:@"selected"];
    [lcUserDefaults removeObjectForKey:@"selectedContainer"];
    
    dispatch_async(dispatch_get_main_queue(), ^{
        if (@available(iOS 16.1, *)) {
            if(UIApplication.sharedApplication.supportsMultipleScenes && [NSUserDefaults.lcSharedDefaults integerForKey:@"LCMultitaskMode"] == 1) {
                [MultitaskWindowManager openAppWindowWithDisplayName:displayName dataUUID:dataUUID bundleId:bundleId pidCallback:completionHandler];
                MultitaskDockManager *dock = [MultitaskDockManager shared];
                [dock addRunningApp:displayName appUUID:dataUUID view:nil];
                return;
            }
        }
        
        UIViewController *rootVC = ((UIWindowScene *)UIApplication.sharedApplication.connectedScenes.anyObject).keyWindow.rootViewController;
        DecoratedAppSceneViewController *launcherView = [[DecoratedAppSceneViewController alloc] initWindowName:displayName bundleId:bundleId dataUUID:dataUUID rootVC:rootVC];
        // Wire PID callback
        launcherView.pidAvailableHandler = completionHandler;
        launcherView.view.autoresizingMask = UIViewAutoresizingFlexibleTopMargin | UIViewAutoresizingFlexibleLeftMargin | UIViewAutoresizingFlexibleRightMargin | UIViewAutoresizingFlexibleBottomMargin;
        launcherView.view.center = rootVC.view.center;
    });
}'''
new_launcher = '''+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler {
    [self launchMultitaskGuestApp:displayName waitForJIT:NO completionHandler:completionHandler];
}

+ (void)launchMultitaskGuestApp:(NSString *)displayName waitForJIT:(BOOL)waitForJIT completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler {
    if(!self.liveProcessBundleIdentifier) {
        NSError *error = [NSError errorWithDomain:displayName code:2 userInfo:@{NSLocalizedDescriptionKey: @"LiveProcess extension not found. Please reinstall LiveContainer and select Keep Extensions"}];
        if (completionHandler) completionHandler(nil, error);
        return;
    }

    NSUserDefaults *lcUserDefaults = NSUserDefaults.standardUserDefaults;
    NSString* bundleId = [lcUserDefaults stringForKey:@"selected"];
    NSString* dataUUID = [lcUserDefaults stringForKey:@"selectedContainer"];

    [lcUserDefaults removeObjectForKey:@"selected"];
    [lcUserDefaults removeObjectForKey:@"selectedContainer"];

    dispatch_async(dispatch_get_main_queue(), ^{
        if (!waitForJIT) {
            if (@available(iOS 16.1, *)) {
                if(UIApplication.sharedApplication.supportsMultipleScenes && [NSUserDefaults.lcSharedDefaults integerForKey:@"LCMultitaskMode"] == 1) {
                    [MultitaskWindowManager openAppWindowWithDisplayName:displayName dataUUID:dataUUID bundleId:bundleId pidCallback:completionHandler];
                    MultitaskDockManager *dock = [MultitaskDockManager shared];
                    [dock addRunningApp:displayName appUUID:dataUUID view:nil];
                    return;
                }
            }
        }

        UIViewController *rootVC = ((UIWindowScene *)UIApplication.sharedApplication.connectedScenes.anyObject).keyWindow.rootViewController;
        NSString *jitToken = waitForJIT ? NSUUID.UUID.UUIDString : nil;
        DecoratedAppSceneViewController *launcherView = [[DecoratedAppSceneViewController alloc] initWindowName:displayName bundleId:bundleId dataUUID:dataUUID rootVC:rootVC jitToken:jitToken];
        launcherView.pidAvailableHandler = completionHandler;
        launcherView.view.autoresizingMask = UIViewAutoresizingFlexibleTopMargin | UIViewAutoresizingFlexibleLeftMargin | UIViewAutoresizingFlexibleRightMargin | UIViewAutoresizingFlexibleBottomMargin;
        launcherView.view.center = rootVC.view.center;
    });
}'''
replace_once(utils_m, old_launcher, new_launcher, "route Built-in JIT launches through the debugger startup gate")

replace_once(
    utils_m,
    '#pragma mark Multitasking\n',
    '''#pragma mark Multitasking

+ (BOOL)strataCanDebug {
    void *task = SecTaskCreateFromSelf(NULL);
    if (!task) return NO;
    CFTypeRef value = SecTaskCopyValueForEntitlement(task, CFSTR("get-task-allow"), NULL);
    BOOL allowed = value && CFEqual(value, kCFBooleanTrue);
    if (value) CFRelease(value);
    CFRelease(task);
    return allowed;
}

+ (NSObject *)strataStartJITHelper:(NSDictionary *)payload error:(NSError **)error {
    NSString *identifier = [[NSBundle.mainBundle.bundleIdentifier stringByAppendingString:@".JITHelper"] copy];
    NSExtension *extension = [NSExtension extensionWithIdentifier:identifier error:error];
    if (!extension) return nil;
    NSExtensionItem *item = [NSExtensionItem new];
    item.userInfo = payload;
    [extension beginExtensionRequestWithInputItems:@[item] completion:^(NSUUID *requestIdentifier) {}];
    return extension;
}

+ (void)strataStopJITHelper:(NSObject *)helper {
    if ([helper isKindOfClass:NSExtension.class]) {
        [(NSExtension *)helper _kill:0];
    }
}
''',
    "add get-task-allow preflight and helper extension launcher"
)

# Extend decorated guest windows with an optional JIT handshake token.
scene_h = root / "LiveContainerSwiftUI/MultitaskSupport/AppSceneViewController.h"
replace_once(
    scene_h,
    '- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate;',
    '- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate;\n'
    '- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate jitToken:(NSString*)jitToken;',
    "declare JIT-aware AppSceneViewController initializer"
)

scene_m = root / "LiveContainerSwiftUI/MultitaskSupport/AppSceneViewController.m"
replace_once(
    scene_m,
    '#import "UIKitPrivate+MultitaskSupport.h"\n',
    '#import "UIKitPrivate+MultitaskSupport.h"\n#import "StrataGuestAcknowledgement.h"\n#import <signal.h>\n\n'
    '@interface NSExtension (LCJITPrivate)\n'
    '- (void)_kill:(int)signal;\n'
    '@end\n',
    "import signal support for timed JIT startup gate"
)
replace_once(
    scene_m,
    '@property(nonatomic) NSExtension* extension;\n',
    '@property(nonatomic) NSExtension* extension;\n'
    '@property(nonatomic) NSString *strataJITToken;\n'
    '@property(nonatomic) NSURL *strataJITRecordURL;\n',
    "store the per-launch JIT token and shared acknowledgement URL"
)
replace_once(
    scene_m,
    '''- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate {
    self = [super initWithNibName:nil bundle:nil];''',
    '''- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate {
    return [self initWithBundleId:bundleId dataUUID:dataUUID delegate:delegate jitToken:nil];
}

- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate jitToken:(NSString*)jitToken {
    self = [super initWithNibName:nil bundle:nil];''',
    "add optional JIT token to guest process creation"
)
replace_once(
    scene_m,
    '''    item.userInfo = userInfo;''',
    '''    self.strataJITToken = jitToken;
    if (jitToken.length > 0) {
        NSString *group = [LCSharedUtils appGroupID];
        NSURL *sharedRoot = group ? [NSFileManager.defaultManager containerURLForSecurityApplicationGroupIdentifier:group] : nil;
        if (!sharedRoot) {
            NSError *jitError = [NSError errorWithDomain:@"StrataJITGuest" code:4 userInfo:@{NSLocalizedDescriptionKey:@"The LiveContainer shared app-group container is unavailable."}];
            [delegate appSceneVC:self didInitializeWithError:jitError];
            return nil;
        }
        userInfo[@"strataJITToken"] = jitToken;
        userInfo[@"strataJITGroup"] = group;
        self.strataJITRecordURL = [sharedRoot URLByAppendingPathComponent:[NSString stringWithFormat:@"Library/StrataJITGuest/%@.json", jitToken]];
    }
    item.userInfo = userInfo;''',
    "pass JIT launch token and app-group location to LiveProcess"
)
replace_once(
    scene_m,
    '''    [_extension setRequestCancellationBlock:^(NSUUID *uuid, NSError *error) {
        [weakSelf appTerminationCleanUp];
        [weakSelf.delegate appSceneVC:weakSelf didInitializeWithError:error];
    }];
    [_extension setRequestInterruptionBlock:^(NSUUID *uuid) {
        [weakSelf appTerminationCleanUp];
    }];''',
    '''    [_extension setRequestCancellationBlock:^(NSUUID *uuid, NSError *error) {
        [weakSelf recordStrataJITExit:error.localizedDescription ?: @"Guest extension cancelled."];
        [weakSelf appTerminationCleanUp];
        [weakSelf.delegate appSceneVC:weakSelf didInitializeWithError:error];
    }];
    [_extension setRequestInterruptionBlock:^(NSUUID *uuid) {
        [weakSelf recordStrataJITExit:@"Guest extension interrupted during JIT startup."];
        [weakSelf appTerminationCleanUp];
        if (weakSelf.strataJITToken) {
            NSError *jitError = [NSError errorWithDomain:@"StrataJITGuest" code:5 userInfo:@{NSLocalizedDescriptionKey:@"Guest extension interrupted during JIT startup."}];
            [weakSelf.delegate appSceneVC:weakSelf didInitializeWithError:jitError];
        }
    }];''',
    "report guest extension interruption to the JIT coordinator"
)
replace_once(
    scene_m,
    '''            self.pid = [self.extension pidForRequestIdentifier:self.identifier];
            [delegate appSceneVC:self didInitializeWithError:nil];
            dispatch_async(dispatch_get_main_queue(), ^{
                [self setUpAppPresenter];
            });''',
    '''            self.pid = [self.extension pidForRequestIdentifier:self.identifier];
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self.strataJITToken) {
                    [self awaitStrataJITGuestUntil:NSProcessInfo.processInfo.systemUptime + 15.0];
                } else {
                    [delegate appSceneVC:self didInitializeWithError:nil];
                    [self setUpAppPresenter];
                }
            });''',
    "wait for guest acknowledgement before starting debugger attach"
)
replace_once(
    scene_m,
    '''- (void)setUpAppPresenter {''',
    '''- (void)recordStrataJITExit:(NSString *)message {
    if (!self.strataJITToken || !self.strataJITRecordURL) return;
    NSMutableDictionary *record = [NSMutableDictionary dictionaryWithDictionary:@{
        @"token":self.strataJITToken,
        @"pid":@(self.pid),
        @"revision":@12,
        @"stage":@"failed",
        @"message":message ?: @"Guest startup failed.",
        @"timestamp":@([NSDate.date timeIntervalSince1970])
    }];
    NSData *encoded = [NSJSONSerialization dataWithJSONObject:record options:0 error:nil];
    if (!encoded) return;
    [NSFileManager.defaultManager createDirectoryAtURL:self.strataJITRecordURL.URLByDeletingLastPathComponent withIntermediateDirectories:YES attributes:nil error:nil];
    [encoded writeToURL:self.strataJITRecordURL options:NSDataWritingAtomic error:nil];
    if (self.pid > 0) {
        NSURL *pidURL = [self.strataJITRecordURL.URLByDeletingLastPathComponent URLByAppendingPathComponent:[NSString stringWithFormat:@"%d.json", self.pid]];
        [encoded writeToURL:pidURL options:NSDataWritingAtomic error:nil];
    }
}

- (void)awaitStrataJITGuestUntil:(NSTimeInterval)deadline {
    if (_isAppTerminationCleanUpCalled) return;
    NSData *data = [NSData dataWithContentsOfURL:self.strataJITRecordURL];
    NSDictionary *record = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if ([record[@"token"] isEqual:self.strataJITToken]) {
        int guestPID = [record[@"pid"] intValue];
        int requestPID = [self.extension pidForRequestIdentifier:self.identifier];
        if ([record[@"stage"] isEqual:@"failed"] || guestPID <= 0 || guestPID != requestPID) {
            [self.extension _kill:SIGTERM];
            NSString *message = [record[@"message"] isKindOfClass:NSString.class] ? record[@"message"] : [NSString stringWithFormat:@"Guest PID acknowledgement mismatch (guest %d, extension %d).", guestPID, requestPID];
            NSError *jitError = [NSError errorWithDomain:@"StrataJITGuest" code:2 userInfo:@{NSLocalizedDescriptionKey:message}];
            [self.delegate appSceneVC:self didInitializeWithError:jitError];
            return;
        }
        self.pid = guestPID;
        [self.delegate appSceneVC:self didInitializeWithError:nil];
        [self awaitStrataJITAttachmentUntil:NSProcessInfo.processInfo.systemUptime + 360.0];
        return;
    }
    if (_isAppTerminationCleanUpCalled || NSProcessInfo.processInfo.systemUptime >= deadline) {
        [self.extension _kill:SIGTERM];
        NSError *jitError = [NSError errorWithDomain:@"StrataJITGuest" code:1 userInfo:@{NSLocalizedDescriptionKey:@"Guest did not acknowledge the Built-in JIT startup gate. Reinstall LiveContainer with all app extensions preserved."}];
        [self.delegate appSceneVC:self didInitializeWithError:jitError];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        [self awaitStrataJITGuestUntil:deadline];
    });
}

- (void)awaitStrataJITAttachmentUntil:(NSTimeInterval)deadline {
    if (_isAppTerminationCleanUpCalled) return;
    NSData *data = [NSData dataWithContentsOfURL:self.strataJITRecordURL];
    NSDictionary *record = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if ([record[@"token"] isEqual:self.strataJITToken] && [record[@"stage"] isEqual:@"attached"]) {
        [self setUpAppPresenter];
        return;
    }
    if ([record[@"stage"] isEqual:@"failed"] || NSProcessInfo.processInfo.systemUptime >= deadline) {
        [self.extension _kill:SIGTERM];
        [self recordStrataJITExit:@"The Built-in JIT debugger did not attach before the startup deadline."];
        [self appTerminationCleanUp];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        [self awaitStrataJITAttachmentUntil:deadline];
    });
}

- (void)setUpAppPresenter {''',
    "coordinate guest PID acknowledgement and debugger attach before displaying its scene"
)

decorated_h = root / "LiveContainerSwiftUI/MultitaskSupport/DecoratedAppSceneViewController.h"
replace_once(
    decorated_h,
    '- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC;',
    '- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC;\n'
    '- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC jitToken:(NSString*)jitToken;',
    "declare JIT-aware decorated guest initializer"
)
decorated_m = root / "LiveContainerSwiftUI/MultitaskSupport/DecoratedAppSceneViewController.m"
replace_once(
    decorated_m,
    '''- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC {
    self = [super initWithNibName:nil bundle:nil];''',
    '''- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC {
    return [self initWindowName:windowName bundleId:bundleId dataUUID:dataUUID rootVC:rootVC jitToken:nil];
}

- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC jitToken:(NSString*)jitToken {
    self = [super initWithNibName:nil bundle:nil];''',
    "support ordinary and JIT-gated decorated guest windows"
)
replace_once(
    decorated_m,
    '_appSceneVC = [[AppSceneViewController alloc] initWithBundleId:bundleId dataUUID:dataUUID delegate:self];',
    '_appSceneVC = [[AppSceneViewController alloc] initWithBundleId:bundleId dataUUID:dataUUID delegate:self jitToken:jitToken];',
    "forward JIT token to LiveProcess scene controller"
)

# Enable the Built-in JIT choice without changing the existing default for current users.
settings = root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"
replace_once(
    settings,
    '    case StosDebugLC = 6\n',
    '    case StosDebugLC = 6\n    case BuiltIn = 7\n',
    "add Built-in JIT as a JIT provider"
)
replace_once(
    settings,
    '        case .SideJITServer: "SideJITServer/JITStreamer 2.0"\n',
    '        case .SideJITServer: "SideJITServer/JITStreamer 2.0"\n        case .BuiltIn: "Built-in JIT (Strata)"\n',
    "add Built-in JIT provider label"
)
replace_once(
    settings,
    '''                    Picker(selection: $JITEnabler) {
                        ForEach(JITEnablerType.allCases) { enablerType in
                            Text(enablerType.displayName).tag(enablerType)
                        }
                    } label: {
                        Text("lc.settings.jitEnabler".loc)
                    }

                } header: {''',
    '''                    Picker(selection: $JITEnabler) {
                        ForEach(JITEnablerType.allCases) { enablerType in
                            Text(enablerType.displayName).tag(enablerType)
                        }
                    } label: {
                        Text("lc.settings.jitEnabler".loc)
                    }
                    if JITEnabler == .BuiltIn {
                        if #available(iOS 17.4, *) {
                            NavigationLink {
                                LiveBoardJITSetup()
                            } label: {
                                Label("Built-in JIT setup", systemImage: "cpu")
                            }
                        } else {
                            Label("Built-in JIT requires iOS 17.4 or later.", systemImage: "exclamationmark.triangle")
                                .foregroundStyle(.secondary)
                        }
                    }

                } header: {''',
    "expose Built-in JIT pairing and preparation controls in Settings"
)

# Force Built-in JIT workloads through the decorated guest so its debugger gate can attach before runtime initialization.
app_model = root / "LiveContainerSwiftUI/Models/LCAppModel.swift"
replace_once(
    app_model,
    '''        let classicMode = appInfo.defaultClassicMode
        let multitask = classicMode == 0 ? (multitask ?? shouldLaunchInMultitaskMode) : false''',
    '''        let classicMode = appInfo.defaultClassicMode
        let builtInJIT = LCUtils.appGroupUserDefault.integer(forKey: "LCJITEnablerType") == JITEnablerType.BuiltIn.rawValue
        let willNeedJIT = forceJIT ?? (appInfo.isJITNeeded || appInfo.is32bit)
        if builtInJIT && willNeedJIT {
            guard #available(iOS 17.4, *) else { throw "Built-in JIT requires iOS 17.4 or later." }
            guard classicMode == 0 else { throw "Built-in JIT requires normal compatibility mode. Disable classic mode for this app." }
        }
        let multitask = classicMode == 0 ? (builtInJIT && willNeedJIT ? true : (multitask ?? shouldLaunchInMultitaskMode)) : false''',
    "route Built-in JIT guests through the multitask debugger gate"
)
replace_once(
    app_model,
    'LCUtils.launchMultitaskGuestApp(appInfo.displayName()) { pidNumber, error in',
    'LCUtils.launchMultitaskGuestApp(appInfo.displayName(), waitForJIT: builtInJIT) { pidNumber, error in',
    "pause Built-in JIT guest until helper debugger attach"
)

replace_once(
    app_model,
    '''                            if let scriptData = self.jitLaunchScriptJs, !scriptData.isEmpty {
                                await self.delegate?.jitLaunch(withPID: pidNumber.intValue, withScript: scriptData, appName: self.appInfo.displayName())
                            } else {''',
    '''                            let scriptData = builtInJIT ? self.resolvedJITScript : self.jitLaunchScriptJs
                            if let scriptData, !scriptData.isEmpty {
                                await self.delegate?.jitLaunch(withPID: pidNumber.intValue, withScript: scriptData, appName: self.appInfo.displayName())
                            } else {''',
    "resolve per-app StikJIT script policy before launching the helper"
)

# Add Strata's verified per-app script policy and expose mode selection.
app_settings = root / "LiveContainerSwiftUI/Views/AppList/AppSettings/LCAppSettingsView.swift"
replace_once(
    app_settings,
    '''                if #available(iOS 26.0, *), model.uiIsJITNeeded, !model.uiIs32bit {
                    HStack {''',
    '''                if #available(iOS 17.4, *), (model.uiIsJITNeeded || model.uiIs32bit) {
                    Picker("JIT script", selection: Binding(
                        get: { model.strataJITScriptMode },
                        set: { model.strataJITScriptMode = $0 }
                    )) {
                        ForEach(StrataJITScriptMode.allCases) { mode in
                            Text(mode.title).tag(mode)
                        }
                    }
                    Text("Automatic keeps an imported script and uses Built-in Universal only for verified compatible apps. Select Built-in Universal only when the app or emulator supports it; other apps need their recommended script.")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
                if #available(iOS 26.0, *), (model.uiIsJITNeeded || model.uiIs32bit) {
                    HStack {''',
    "expose Automatic, Universal and imported per-app JIT script modes"
)

# Start the helper from LiveContainer itself instead of opening StikDebug as a separate app.
app_list = root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
replace_once(
    app_list,
    '''    func jitLaunch(withPID pid: Int, withScript script: String? = nil, appName: String) async {
        await MainActor.run {''',
    '''    func jitLaunch(withPID pid: Int, withScript script: String? = nil, appName: String) async {
        if LCUtils.appGroupUserDefault.integer(forKey: "LCJITEnablerType") == JITEnablerType.BuiltIn.rawValue {
            let session = LiveBoardJITSession.shared
            let started = await MainActor.run { () -> Bool in
                self.jitLog = ""
                return session.startLaunch(
                    pid: Int32(pid),
                    script: script,
                    onGuestAttached: {
                        Task { @MainActor in self.jitAlert.close(result: true) }
                    },
                    progress: { message in
                        Task { @MainActor in self.jitLog += message + "\\n" }
                    },
                    completion: { succeeded in
                        guard !succeeded else { return }
                        kill(Int32(pid), SIGTERM)
                        Task { @MainActor in
                            self.jitAlert.close(result: false)
                            self.errorInfo = session.message
                            self.errorShow = true
                        }
                    }
                )
            }
            guard started else {
                await MainActor.run {
                    self.errorInfo = "Another Built-in JIT operation is already running."
                    self.errorShow = true
                }
                kill(Int32(pid), SIGKILL)
                return
            }
            let completed = await jitAlert.open()
            if completed != true {
                await MainActor.run { session.cancel() }
                kill(Int32(pid), SIGKILL)
            }
            return
        }

        await MainActor.run {''',
    "run Built-in JIT automatically and display helper progress"
)

# Wait at the very start of LiveProcessMain, before entering the guest application's runtime.
live_main = root / "LiveProcess/main.m"
replace_once(
    live_main,
    '#import "../LiveContainer/LCSharedUtils.h"\n',
    '#import "../LiveContainer/LCSharedUtils.h"\n#import "StrataJITGuestGate.h"\n'
    '#import <sys/types.h>\n#import <unistd.h>\n'
    '#ifndef CS_OPS_STATUS\n#define CS_OPS_STATUS 0\n#endif\n'
    '#ifndef CS_DEBUGGED\n#define CS_DEBUGGED 0x10000000u\n#endif\n'
    'extern int csops(pid_t pid, unsigned int ops, void *useraddr, size_t usersize);\n',
    "import the guest-side debugger gate"
)
replace_once(
    live_main,
    '''    return LiveContainerMain(argc, argv);''',
    '''    NSString *jitToken = appInfo[@"strataJITToken"];
    if (jitToken.length > 0) {
        NSString *group = appInfo[@"strataJITGroup"];
        NSURL *sharedRoot = group.length > 0
            ? [NSFileManager.defaultManager containerURLForSecurityApplicationGroupIdentifier:group]
            : nil;
        NSError *jitError = StrataWaitForGuestDebugger(jitToken, sharedRoot, 360.0, ^BOOL(NSError **error) {
            uint32_t flags = 0;
            if (csops(getpid(), 0, &flags, sizeof(flags)) != 0) {
                if (error) *error = [NSError errorWithDomain:@"StrataJITGuest" code:10 userInfo:@{NSLocalizedDescriptionKey:@"Could not read the guest debugger status."}];
                return NO;
            }
            return (flags & CS_DEBUGGED) != 0;
        });
        if (jitError) {
            [LiveProcessHandler.extensionContext cancelRequestWithError:jitError];
            return 1;
        }
    }

    return LiveContainerMain(argc, argv);''',
    "block guest runtime until CS_DEBUGGED confirms helper attachment"
)

# Apply the StikJIT share-extension request hook and helper-side worker code through the extension's filesystem-synchronized group.
print("Built-in StikJIT integration patch completed.")
