#!/usr/bin/env python3
from pathlib import Path
import shutil
import sys

if len(sys.argv) != 3:
    raise SystemExit("usage: patch-interface-jit.py <LiveContainer source> <Strata source>")

root = Path(sys.argv[1]).resolve()
strata = Path(sys.argv[2]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}: {path.relative_to(root)}")


def copy_file(source_rel: str, target_rel: str | None = None) -> None:
    source = strata / source_rel
    target = root / (target_rel or source_rel)
    if not source.is_file():
        raise SystemExit(f"Required Strata source is missing: {source_rel}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def copy_tree(source_rel: str, target_rel: str | None = None) -> None:
    source = strata / source_rel
    target = root / (target_rel or source_rel)
    if not source.is_dir():
        raise SystemExit(f"Required Strata directory is missing: {source_rel}")
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)


# Vendor the StikJIT implementation and its matching idevice FFI dependency.
copy_tree("ShareExtension/StikJIT")
copy_tree("Vendor/StikJIT")
for relative in (
    "ShareExtension/StrataJITWorker.swift",
    "ShareExtension/StrataJITScriptSafety.swift",
    "ShareExtension/EXExtensionContextImplementationHook.m",
    "LiveContainerSwiftUI/Views/LiveBoardBuiltInJIT.swift",
    "LiveContainerSwiftUI/Views/StrataPairingRecord.swift",
    "LiveContainerSwiftUI/Views/StrataJITHandoff.swift",
    "LiveProcess/StrataJITGuestGate.h",
    "LiveProcess/StrataJITGuestGate.m",
    "MultitaskSupport/StrataGuestAcknowledgement.h",
    "Vendor/StikJIT/LICENSE",
    "Vendor/StikJIT/UPSTREAM.txt",
):
    copy_file(relative)

# The bundled helper is a headless copy of ShareExtension.appex, with its own extension ID.
embed_script = root / "Scripts/embed-jit-helper.py"
embed_script.parent.mkdir(parents=True, exist_ok=True)
embed_script.write_text("""#!/usr/bin/env python3
from pathlib import Path
import plistlib
import shutil
import sys

app = Path(sys.argv[1]).resolve()
source = app / "PlugIns/ShareExtension.appex"
target = app / "PlugIns/JITHelper.appex"
if not source.is_dir():
    raise SystemExit("ShareExtension must be present in the IPA before creating JITHelper.")
if target.exists():
    shutil.rmtree(target)
shutil.copytree(source, target, symlinks=True)
info_path = target / "Info.plist"
info = plistlib.loads(info_path.read_bytes())
main = plistlib.loads((app / "Info.plist").read_bytes())
info["CFBundleIdentifier"] = main["CFBundleIdentifier"] + ".JITHelper"
info["CFBundleDisplayName"] = "LiveContainer JIT Helper"
info["NSLocalNetworkUsageDescription"] = "Connect to the configured local development tunnel to enable JIT."
info["NSExtension"] = {
    "NSExtensionPointIdentifier": "com.apple.ar.viewer",
    "NSExtensionPrincipalClass": "StrataJITRequestHandler",
    "NSExtensionAttributes": {"NSExtensionActivationRule": "FALSEPREDICATE"},
    "NSExtensionContextClass": "NSExtensionContext",
    "NSExtensionContextHostClass": "NSExtensionContext",
}
info_path.write_bytes(plistlib.dumps(info))
print("Embedded the headless LiveContainer JITHelper extension.")
""")

# StikJIT settings required by the Share Extension target.
share_config = root / "xcconfigs/ShareExtension.xcconfig"
share_config.write_text(share_config.read_text().rstrip() + """

SWIFT_INCLUDE_PATHS = $(inherited) $(SRCROOT)/Vendor/StikJIT/idevice $(SRCROOT)/Vendor/StikJIT/iokit
HEADER_SEARCH_PATHS = $(inherited) $(SRCROOT)/Vendor/StikJIT/idevice $(SRCROOT)/Vendor/StikJIT/iokit
LIBRARY_SEARCH_PATHS = $(inherited) $(SRCROOT)/Vendor/StikJIT/idevice
OTHER_LDFLAGS = $(inherited) -Wl,-hidden-lidevice_ffi -framework JavaScriptCore -framework Network -framework Security -framework CFNetwork -framework SystemConfiguration -framework IOKit
""")

# The same extension binary serves the normal share UI and the hidden headless JIT helper.
share_handler = root / "ShareExtension/ShareExtensionHandler.swift"
replace_once(
    share_handler,
    """import SwiftUI
import UIKit

final class ShareExtensionHandler: UIViewController {
    private let viewModel = ShareExtensionViewModel()""",
    """import SwiftUI
import UIKit

final class ShareExtensionHandler: UIViewController {
    private var jitStarted = false
    private func handleJIT(_ context: NSExtensionContext) -> Bool {
        if jitStarted { return true }
        jitStarted = StrataJITWorker.handle(context)
        return jitStarted
    }
    private let viewModel = ShareExtensionViewModel()""",
    "headless JIT request detection"
)
replace_once(
    share_handler,
    """    override func viewDidLoad() {
        super.viewDidLoad()
        let root = ShareExtensionRootView(viewModel: viewModel, extensionContext: extensionContext)""",
    """    override func viewDidLoad() {
        super.viewDidLoad()
        if let context = extensionContext, handleJIT(context) { return }
        let root = ShareExtensionRootView(viewModel: viewModel, extensionContext: extensionContext)""",
    "run JIT requests without presenting the share UI"
)
replace_once(
    share_handler,
    """    override func beginRequest(with context: NSExtensionContext) {
        viewModel.loadPayload(from: context)
    }""",
    """    override func beginRequest(with context: NSExtensionContext) {
        if handleJIT(context) { return }
        viewModel.loadPayload(from: context)
    }""",
    "route extension requests to the built-in JIT worker"
)

# Built-in JIT is a first-class provider, without changing the existing provider values.
settings = root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"
replace_once(
    settings,
    "    case StosDebugLC = 6\n",
    "    case StosDebugLC = 6\n    case BuiltIn = 7\n",
    "add the built-in JIT provider identifier"
)
replace_once(
    settings,
    """        switch self {
        case .StikJIT: "StikDebug\"""",
    """        switch self {
        case .BuiltIn: "Built-in JIT (LocalDevVPN)"
        case .StikJIT: "StikDebug\""",
    "display the built-in JIT provider"
)

# Import PhotosUI for the persistent wallpaper picker.
replace_once(
    settings,
    "import UserNotifications",
    "import UserNotifications\nimport PhotosUI",
    "Photos picker dependency"
)
replace_once(
    settings,
    """    @AppStorage("darkModeIcon", store: LCUtils.appGroupUserDefault) var darkModeIcon = false""",
    """    @AppStorage("darkModeIcon", store: LCUtils.appGroupUserDefault) var darkModeIcon = false
    @AppStorage("LCInterfaceWallpaperPath", store: LCUtils.appGroupUserDefault) private var interfaceWallpaperPath = ""
    @State private var interfaceWallpaperItem: PhotosPickerItem?""",
    "persist wallpaper selection in the shared app group"
)

# Add a direct entry to the built-in JIT pairing / VPN setup page.
replace_once(
    settings,
    """                    } label: {
                        Text("lc.settings.jitEnabler".loc)
                    }

                } header: {
                    Text("JIT")""",
    """                    } label: {
                        Text("lc.settings.jitEnabler".loc)
                    }
                    NavigationLink {
                        LiveBoardJITSetup()
                    } label: {
                        Label("Built-in JIT setup", systemImage: "bolt.shield")
                    }

                } header: {
                    Text("JIT")""",
    "open built-in JIT setup from the JIT settings section"
)

# Add AMOLED black and photo-library wallpaper choices to the existing appearance section.
replace_once(
    settings,
    """                        Text("System").tag("system")
                        Text("Light").tag("light")
                        Text("Dark").tag("dark")""",
    """                        Text("System").tag("system")
                        Text("Light").tag("light")
                        Text("Dark").tag("dark")
                        Text("AMOLED Black").tag("amoled")""",
    "add the AMOLED Black interface theme"
)
replace_once(
    settings,
    """                    } label: {
                        Text("Appearance")
                    }
                    Toggle(isOn: $dynamicColors) {""",
    """                    } label: {
                        Text("Appearance")
                    }
                    PhotosPicker(selection: $interfaceWallpaperItem, matching: .images, photoLibrary: .shared()) {
                        Label("Choose wallpaper from Photos", systemImage: "photo")
                    }
                    .onChange(of: interfaceWallpaperItem) { item in
                        guard let item else { return }
                        Task {
                            guard let data = try? await item.loadTransferable(type: Data.self),
                                  let image = UIImage(data: data),
                                  let jpeg = image.jpegData(compressionQuality: 0.92) else { return }
                            let url = LCPath.lcGroupDocPath.appendingPathComponent("LCInterfaceWallpaper.jpg")
                            do {
                                try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
                                try jpeg.write(to: url, options: .atomic)
                                interfaceWallpaperPath = url.path
                            } catch {
                                errorInfo = error.localizedDescription
                                errorShow = true
                            }
                        }
                    }
                    if !interfaceWallpaperPath.isEmpty {
                        Button(role: .destructive) {
                            try? FileManager.default.removeItem(atPath: interfaceWallpaperPath)
                            interfaceWallpaperPath = ""
                        } label: {
                            Label("Remove wallpaper", systemImage: "trash")
                        }
                    }
                    Toggle(isOn: $dynamicColors) {""",
    "select and persist a wallpaper from the photo library"
)

# Apply the saved theme and wallpaper beneath the full tab interface.
app_root = root / "LiveContainerSwiftUI/App/LiveContainerSwiftUIApp.swift"
replace_once(
    app_root,
    """    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system" """.rstrip(),
    """    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system"
    @AppStorage("LCInterfaceWallpaperPath", store: LCUtils.appGroupUserDefault) private var interfaceWallpaperPath = "" """.rstrip(),
    "read the selected wallpaper at the app root"
)
replace_once(
    app_root,
    """            LCTabView()
                .handlesExternalEvents(preferring: ["*"], allowing: ["*"])
                .environmentObject(DataManager.shared.model)
                .environmentObject(LCAppSortManager.shared)
                .preferredColorScheme(
                    interfaceTheme == "dark" ? .dark :
                    (interfaceTheme == "light" ? .light : nil)
                )""",
    """            ZStack {
                if interfaceTheme == "amoled" {
                    Color.black.ignoresSafeArea()
                } else if !interfaceWallpaperPath.isEmpty,
                          let wallpaper = UIImage(contentsOfFile: interfaceWallpaperPath) {
                    Image(uiImage: wallpaper)
                        .resizable()
                        .scaledToFill()
                        .ignoresSafeArea()
                }
                LCTabView()
                    .handlesExternalEvents(preferring: ["*"], allowing: ["*"])
                    .environmentObject(DataManager.shared.model)
                    .environmentObject(LCAppSortManager.shared)
                    .background(Color.clear)
            }
            .preferredColorScheme(
                interfaceTheme == "dark" || interfaceTheme == "amoled" ? .dark :
                (interfaceTheme == "light" ? .light : nil)
            )""",
    "apply AMOLED and wallpaper backgrounds app-wide"
)

# Keep the tab bar as Liquid Glass normally; make its surface pure black in AMOLED mode.
tabs = root / "LiveContainerSwiftUI/Views/LCTabView.swift"
replace_once(
    tabs,
    """        }
        .downloadAlert(helper: downloadHelper)""",
    """        }
        .toolbarBackground(interfaceTheme == "amoled" ? Color.black : .ultraThinMaterial, for: .tabBar)
        .toolbarBackground(.visible, for: .tabBar)
        .downloadAlert(helper: downloadHelper)""",
    "style the bottom Liquid Glass bar for AMOLED"
)
replace_once(
    tabs,
    """    @EnvironmentObject var sharedModel : SharedModel""",
    """    @EnvironmentObject var sharedModel : SharedModel
    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system" """.rstrip(),
    "read the selected theme in the root tab view"
)

# Make the running-app switcher use a dark color scheme for AMOLED too.
dock = root / "LiveContainerSwiftUI/MultitaskSupport/MultitaskDockView.swift"
dock_source = dock.read_text()
dock_source_new = dock_source.replace('theme == "dark" ? .dark : (theme == "light" ? .light : nil)',
                                      'theme == "dark" || theme == "amoled" ? .dark : (theme == "light" ? .light : nil)')
if dock_source_new == dock_source:
    raise SystemExit("AMOLED switcher theme: expected color-scheme expression was not found")
dock.write_text(dock_source_new)

# Add a stable bottom control strip. The page itself remains scrollable; the controls
# are pinned immediately above the main tab/dock buttons instead of being below the grid.
app_list = root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
replace_once(
    app_list,
    """                        if homePage == homePageCount - 1 {
                            Button {
                                let nextPage = savedHomePageCount
                                savedHomePageCount += 1
                                withAnimation(.easeInOut(duration: 0.22)) {
                                    homePage = nextPage
                                }
                            } label: {
                                HStack(spacing: 7) {
                                    Image(systemName: "plus")
                                        .font(.system(size: 13, weight: .semibold))
                                    Text("Add Page")
                                        .font(.system(size: 11, weight: .medium))
                                }
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity)
                                .frame(height: 34)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .padding(.top, 2)
                        }

                        if homePageCount > 1 {
                            HStack(spacing: 7) {
                                ForEach(0..<homePageCount, id: \\.self) { page in
                                    Capsule()
                                        .fill(page == homePage ? Color.primary.opacity(0.9) : Color.secondary.opacity(0.35))
                                        .frame(width: page == homePage ? 16 : 6, height: 6)
                                        .contentShape(Rectangle().size(width: 18, height: 18))
                                        .onTapGesture {
                                            withAnimation(.easeInOut(duration: 0.20)) {
                                                homePage = page
                                            }
                                        }
                                }
                            }
                            .frame(maxWidth: .infinity)
                            .frame(height: 18)
                            .padding(.top, 4)
                            .padding(.bottom, 4)
                        }
""",
    "",
    "remove page controls from the bottom of the scrolling grid"
)
replace_once(
    app_list,
    """        .navigationViewStyle(StackNavigationViewStyle())
        .alert("lc.common.error".loc, isPresented: $errorShow){""",
    """        .navigationViewStyle(StackNavigationViewStyle())
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if !manageLibrary {
                VStack(spacing: 2) {
                    if homePage == homePageCount - 1 {
                        Button {
                            let nextPage = savedHomePageCount
                            savedHomePageCount += 1
                            withAnimation(.easeInOut(duration: 0.22)) {
                                homePage = nextPage
                            }
                        } label: {
                            Label("Add Page", systemImage: "plus")
                                .font(.system(size: 11, weight: .medium))
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity)
                                .frame(height: 30)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                    if homePageCount > 1 {
                        HStack(spacing: 7) {
                            ForEach(0..<homePageCount, id: \\.self) { page in
                                Capsule()
                                    .fill(page == homePage ? Color.primary.opacity(0.9) : Color.secondary.opacity(0.35))
                                    .frame(width: page == homePage ? 16 : 6, height: 6)
                                    .frame(minWidth: 18, minHeight: 18)
                                    .contentShape(Rectangle())
                                    .onTapGesture {
                                        withAnimation(.easeInOut(duration: 0.20)) { homePage = page }
                                    }
                            }
                        }
                        .frame(maxWidth: .infinity)
                        .frame(height: 18)
                    }
                }
                .padding(.horizontal, 12)
                .padding(.bottom, 1)
                .background(interfaceTheme == "amoled" ? Color.black : Color.clear)
            }
        }
        .alert("lc.common.error".loc, isPresented: $errorShow){""",
    "pin Add Page and page indicators above the bottom dock"
)

# Make app-list scroll content reveal the selected wallpaper.
replace_once(
    app_list,
    """            ScrollView {
                NavigationLink(""",
    """            ScrollView {
                NavigationLink(""",
    "retain app list scroll container"
)
replace_once(
    app_list,
    """            .navigationBarProgressBar(show:$installprogressVisible, progress: $installProgressPercentage)
            .coordinateSpace(name: "scroll")""",
    """            .navigationBarProgressBar(show:$installprogressVisible, progress: $installProgressPercentage)
            .scrollContentBackground(.hidden)
            .background(Color.clear)
            .coordinateSpace(name: "scroll")""",
    "show wallpaper through the app-list scroll background"
)

# AMOLED controls, forms and list surfaces are all black, while the font remains in dark mode.
settings_source = settings.read_text()
if '.scrollContentBackground(.hidden)' not in settings_source:
    settings_source = settings_source.replace(
        """            Form {
                if sharedModel.multiLCStatus != 2 {""",
        """            Form {
                if sharedModel.multiLCStatus != 2 {""",
        1
    )
    anchor = """            }
            .navigationTitle("lc.settings.title".loc)"""
    if anchor in settings_source:
        settings_source = settings_source.replace(
            anchor,
            """            }
            .scrollContentBackground(.hidden)
            .background(interfaceTheme == "amoled" ? Color.black : Color.clear)
            .navigationTitle("lc.settings.title".loc)""",
            1
        )
settings.write_text(settings_source)

# Add the JIT availability helpers to LCUtils.
lcutils_h = root / "LiveContainerSwiftUI/Utilities/LCUtils.h"
replace_once(
    lcutils_h,
    """+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler API_AVAILABLE(ios(16.0));""",
    """+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler API_AVAILABLE(ios(16.0));
+ (void)launchMultitaskGuestApp:(NSString *)displayName waitForJIT:(BOOL)waitForJIT completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler API_AVAILABLE(ios(17.4));
+ (BOOL)strataCanDebug;
+ (NSObject *)strataStartJITHelper:(NSDictionary *)payload error:(NSError **)error;
+ (void)strataStopJITHelper:(NSObject *)helper;""",
    "declare built-in JIT helper and launch entry points"
)

lcutils_m = root / "LiveContainerSwiftUI/Utilities/LCUtils.m"
replace_once(
    lcutils_m,
    """+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler {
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
}""",
    """+ (void)launchMultitaskGuestApp:(NSString *)displayName completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler {
    [self launchMultitaskGuestApp:displayName waitForJIT:NO completionHandler:completionHandler];
}

+ (void)launchMultitaskGuestApp:(NSString *)displayName waitForJIT:(BOOL)waitForJIT completionHandler:(void (^)(NSNumber *pid, NSError *error))completionHandler {
    if(!self.liveProcessBundleIdentifier) {
        NSError *error = [NSError errorWithDomain:displayName code:2 userInfo:@{NSLocalizedDescriptionKey: @"LiveProcess extension not found. Please reinstall LiveContainer and select Keep Extensions"}];
        if (completionHandler) completionHandler(nil, error);
        return;
    }

    NSUserDefaults *lcUserDefaults = NSUserDefaults.standardUserDefaults;
    NSString *bundleId = [lcUserDefaults stringForKey:@"selected"];
    NSString *dataUUID = [lcUserDefaults stringForKey:@"selectedContainer"];
    [lcUserDefaults removeObjectForKey:@"selected"];
    [lcUserDefaults removeObjectForKey:@"selectedContainer"];

    dispatch_async(dispatch_get_main_queue(), ^{
        if (@available(iOS 16.1, *)) {
            if (!waitForJIT && UIApplication.sharedApplication.supportsMultipleScenes &&
                [NSUserDefaults.lcSharedDefaults integerForKey:@"LCMultitaskMode"] == 1) {
                [MultitaskWindowManager openAppWindowWithDisplayName:displayName dataUUID:dataUUID bundleId:bundleId pidCallback:completionHandler];
                MultitaskDockManager *dock = [MultitaskDockManager shared];
                [dock addRunningApp:displayName appUUID:dataUUID view:nil];
                return;
            }
        }

        UIViewController *rootVC = ((UIWindowScene *)UIApplication.sharedApplication.connectedScenes.anyObject).keyWindow.rootViewController;
        NSString *jitToken = waitForJIT ? NSUUID.UUID.UUIDString : nil;
        DecoratedAppSceneViewController *launcherView =
            [[DecoratedAppSceneViewController alloc] initWindowName:displayName bundleId:bundleId
                dataUUID:dataUUID rootVC:rootVC jitToken:jitToken];
        launcherView.pidAvailableHandler = completionHandler;
        launcherView.view.autoresizingMask = UIViewAutoresizingFlexibleTopMargin | UIViewAutoresizingFlexibleLeftMargin |
                                             UIViewAutoresizingFlexibleRightMargin | UIViewAutoresizingFlexibleBottomMargin;
        launcherView.view.center = rootVC.view.center;
    });
}

+ (BOOL)strataCanDebug {
    SecTaskRef task = SecTaskCreateFromSelf(NULL);
    if (!task) return NO;
    CFTypeRef value = SecTaskCopyValueForEntitlement(task, CFSTR("get-task-allow"), NULL);
    BOOL allowed = value && CFEqual(value, kCFBooleanTrue);
    if (value) CFRelease(value);
    CFRelease(task);
    return allowed;
}

+ (NSObject *)strataStartJITHelper:(NSDictionary *)payload error:(NSError **)error {
    NSString *identifier = [NSBundle.mainBundle.bundleIdentifier stringByAppendingString:@".JITHelper"];
    NSExtension *extension = [NSExtension extensionWithIdentifier:identifier error:error];
    if (!extension) return nil;
    NSExtensionItem *item = [NSExtensionItem new];
    item.userInfo = payload;
    [extension beginExtensionRequestWithInputItems:@[item] completion:^(NSUUID *request) {}];
    return extension;
}

+ (void)strataStopJITHelper:(NSObject *)helper {
    [(NSExtension *)helper _kill:0];
}""",
    "launch JIT guests through the gate and start the headless helper"
)

# Make the JIT provider default to built-in on fresh installs.
app_delegate = root / "LiveContainerSwiftUI/App/AppDelegate.swift"
replace_once(
    app_delegate,
    """    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? ) -> Bool {
        application.shortcutItems = nil""",
    """    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? ) -> Bool {
        if LCUtils.appGroupUserDefault.object(forKey: "LCJITEnablerType") == nil {
            LCUtils.appGroupUserDefault.set(JITEnablerType.BuiltIn.rawValue, forKey: "LCJITEnablerType")
        }
        application.shortcutItems = nil""",
    "default new installations to built-in JIT"
)

# Route selected built-in JIT launches through the isolated LiveProcess guest.
app_model = root / "LiveContainerSwiftUI/Models/LCAppModel.swift"
replace_once(
    app_model,
    """        let classicMode = appInfo.defaultClassicMode
        let multitask = classicMode == 0 ? (multitask ?? shouldLaunchInMultitaskMode) : false""",
    """        let classicMode = appInfo.defaultClassicMode
        let builtInJIT = LCUtils.appGroupUserDefault.integer(forKey: "LCJITEnablerType") == JITEnablerType.BuiltIn.rawValue
            && (forceJIT ?? (appInfo.isJITNeeded || appInfo.is32bit))
        if builtInJIT && classicMode != 0 {
            throw "Built-in JIT requires normal compatibility mode. Turn off Classic Mode for this app, then retry."
        }
        let multitask = classicMode == 0 ? (builtInJIT || (multitask ?? shouldLaunchInMultitaskMode)) : false""",
    "force built-in JIT apps into the LiveProcess guest path"
)
replace_once(
    app_model,
    """                    LCUtils.launchMultitaskGuestApp(appInfo.displayName()) { pidNumber, error in""",
    """                    LCUtils.launchMultitaskGuestApp(appInfo.displayName(), waitForJIT: builtInJIT) { pidNumber, error in""",
    "pass the startup-gate flag into LiveProcess"
)

# The host starts the helper as soon as the real LiveProcess PID is known.
app_list = root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
replace_once(
    app_list,
    """    func jitLaunch(withPID pid: Int, withScript script: String? = nil, appName: String) async {
        await MainActor.run {""",
    """    func jitLaunch(withPID pid: Int, withScript script: String? = nil, appName: String) async {
        if LCUtils.appGroupUserDefault.integer(forKey: "LCJITEnablerType") == JITEnablerType.BuiltIn.rawValue {
            jitLog = ""
            let session = LiveBoardJITSession.shared
            var guestPresented = false
            let started = session.startLaunch(pid: Int32(pid), script: script, onGuestAttached: {
                guestPresented = true
                jitAlert.close(result: true)
            }, progress: { message in
                jitLog += message + "\\n"
            }, completion: { success in
                if !guestPresented {
                    jitAlert.close(result: success)
                    if !success { errorInfo = jitLog; errorShow = true }
                } else if !success {
                    errorInfo = session.message
                    errorShow = true
                }
            })
            guard started else {
                kill(Int32(pid), SIGKILL)
                errorInfo = "Another built-in JIT operation is already running. Finish or cancel it in JIT setup first."
                errorShow = true
                return
            }
            let completed = await jitAlert.open()
            if completed != true {
                session.cancel()
                kill(Int32(pid), SIGKILL)
            }
            return
        }
        await MainActor.run {""",
    "start the built-in JIT helper from LiveContainer's launch flow"
)

# Disable the manual Launch Now action while the built-in provider waits for attachment.
replace_once(
    app_list,
    """                    Button {
                        jitAlert.close(result: true)
                    } label: {
                        Text("lc.appBanner.jitLaunchNow".loc)
                    }""",
    """                    Button {
                        jitAlert.close(result: true)
                    } label: {
                        Text("lc.appBanner.jitLaunchNow".loc)
                    }
                    .disabled(LCUtils.appGroupUserDefault.integer(forKey: "LCJITEnablerType") == JITEnablerType.BuiltIn.rawValue)""",
    "prevent bypassing the built-in debugger startup gate"
)

# Thread the per-launch token from the decorated guest window to LiveProcess.
scene_header = root / "LiveContainerSwiftUI/MultitaskSupport/AppSceneViewController.h"
replace_once(
    scene_header,
    """- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate;""",
    """- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate;
- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate jitToken:(NSString *)jitToken;""",
    "declare the token-aware LiveProcess initializer"
)

scene = root / "LiveContainerSwiftUI/MultitaskSupport/AppSceneViewController.m"
replace_once(
    scene,
    """@property(nonatomic) NSExtension* extension;
@property(nonatomic) bool isAppTerminationCleanUpCalled;""",
    """@property(nonatomic) NSExtension* extension;
@property(nonatomic) bool isAppTerminationCleanUpCalled;
@property(nonatomic) NSString *strataJITToken;
@property(nonatomic) NSURL *strataJITRecordURL;""",
    "store the guest JIT launch token"
)
replace_once(
    scene,
    """- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate {
    self = [super initWithNibName:nil bundle:nil];""",
    """- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate {
    return [self initWithBundleId:bundleId dataUUID:dataUUID delegate:delegate jitToken:nil];
}

- (instancetype)initWithBundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID delegate:(id<AppSceneViewControllerDelegate>)delegate jitToken:(NSString *)jitToken {
    self = [super initWithNibName:nil bundle:nil];""",
    "add a token-aware AppSceneViewController initializer"
)
replace_once(
    scene,
    """    NSMutableDictionary *userInfo = @{
        @"hostUrlScheme": NSUserDefaults.lcAppUrlScheme,
        @"selected": _bundleId,
        @"selectedContainer": _dataUUID,
        @"bookmarks": bookmarks,
        @"lcHomePath": NSHomeDirectory(),
    }.mutableCopy;""",
    """    NSMutableDictionary *userInfo = @{
        @"hostUrlScheme": NSUserDefaults.lcAppUrlScheme,
        @"selected": _bundleId,
        @"selectedContainer": _dataUUID,
        @"bookmarks": bookmarks,
        @"lcHomePath": NSHomeDirectory(),
    }.mutableCopy;
    self.strataJITToken = jitToken;
    if (jitToken) {
        NSString *group = [LCSharedUtils appGroupID];
        NSURL *sharedRoot = group ? [NSFileManager.defaultManager containerURLForSecurityApplicationGroupIdentifier:group] : nil;
        userInfo[@"strataJITToken"] = jitToken;
        userInfo[@"strataJITGroup"] = group ?: @"";
        self.strataJITRecordURL = [sharedRoot URLByAppendingPathComponent:[NSString stringWithFormat:@"Library/StrataJITGuest/%@.json", jitToken]];
    }""",
    "pass the launch token and shared container to LiveProcess"
)
replace_once(
    scene,
    """    [_extension setRequestCancellationBlock:^(NSUUID *uuid, NSError *error) {
        [weakSelf appTerminationCleanUp];
        [weakSelf.delegate appSceneVC:weakSelf didInitializeWithError:error];
    }];
    [_extension setRequestInterruptionBlock:^(NSUUID *uuid) {
        [weakSelf appTerminationCleanUp];
    }];""",
    """    [_extension setRequestCancellationBlock:^(NSUUID *uuid, NSError *error) {
        [weakSelf recordStrataJITExit:error.localizedDescription ?: @"Guest extension cancelled."];
        [weakSelf appTerminationCleanUp];
        [weakSelf.delegate appSceneVC:weakSelf didInitializeWithError:error];
    }];
    [_extension setRequestInterruptionBlock:^(NSUUID *uuid) {
        [weakSelf recordStrataJITExit:@"Guest extension interrupted during JIT startup."];
        [weakSelf appTerminationCleanUp];
        if (weakSelf.strataJITToken) {
            [weakSelf.delegate appSceneVC:weakSelf didInitializeWithError:
                [NSError errorWithDomain:@"StrataJITGuest" code:3
                    userInfo:@{NSLocalizedDescriptionKey:@"Guest extension interrupted during JIT startup."}]];
        }
    }];""",
    "report guest extension interruption to the JIT host"
)
replace_once(
    scene,
    """            self.pid = [self.extension pidForRequestIdentifier:self.identifier];
            [delegate appSceneVC:self didInitializeWithError:nil];
            dispatch_async(dispatch_get_main_queue(), ^{
                [self setUpAppPresenter];
            });""",
    """            self.pid = [self.extension pidForRequestIdentifier:self.identifier];
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self.strataJITToken) {
                    [self awaitStrataJITGuestUntil:NSProcessInfo.processInfo.systemUptime + 15.0];
                } else {
                    [delegate appSceneVC:self didInitializeWithError:nil];
                    [self setUpAppPresenter];
                }
            });""",
    "wait for the guest PID acknowledgement before presenting a JIT app"
)
insert_before = """- (void)setUpAppPresenter {"""
jit_methods = """- (void)recordStrataJITExit:(NSString *)message {
    if (!self.strataJITRecordURL) return;
    NSData *data = [NSData dataWithContentsOfURL:self.strataJITRecordURL];
    NSMutableDictionary *record = data ? [[NSJSONSerialization JSONObjectWithData:data options:0 error:nil] mutableCopy] : nil;
    if (!record) record = [@{@"token":self.strataJITToken ?: @"", @"pid":@(self.pid), @"revision":@12} mutableCopy];
    record[@"stage"] = @"failed";
    record[@"message"] = message;
    record[@"timestamp"] = @([NSDate.date timeIntervalSince1970]);
    NSData *encoded = [NSJSONSerialization dataWithJSONObject:record options:0 error:nil];
    [encoded writeToURL:self.strataJITRecordURL options:NSDataWritingAtomic error:nil];
    if (self.pid > 0) {
        NSURL *pidURL = [[self.strataJITRecordURL URLByDeletingLastPathComponent] URLByAppendingPathComponent:[NSString stringWithFormat:@"%d.json", self.pid]];
        [encoded writeToURL:pidURL options:NSDataWritingAtomic error:nil];
    }
}

- (void)awaitStrataJITGuestUntil:(NSTimeInterval)deadline {
    if (self.isAppTerminationCleanUpCalled) return;
    NSData *data = [NSData dataWithContentsOfURL:self.strataJITRecordURL];
    NSDictionary *record = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    int ownPID = [record[@"pid"] intValue];
    if ([record[@"token"] isEqual:self.strataJITToken] && ownPID > 0) {
        int requestPID = [self.extension pidForRequestIdentifier:self.identifier];
        if (!StrataGuestAcknowledgementMatches(record, self.strataJITToken, requestPID) || self.isAppTerminationCleanUpCalled) {
            [self.extension _kill:SIGTERM];
            NSString *message = [record[@"stage"] isEqual:@"failed"] ? record[@"message"] :
                [NSString stringWithFormat:@"Guest PID acknowledgement mismatch (guest %d, extension %d).", ownPID, requestPID];
            [self.delegate appSceneVC:self didInitializeWithError:
                [NSError errorWithDomain:@"StrataJITGuest" code:2 userInfo:@{NSLocalizedDescriptionKey:message}]];
            return;
        }
        self.pid = ownPID;
        [self.delegate appSceneVC:self didInitializeWithError:nil];
        [self awaitStrataJITAttachmentUntil:NSProcessInfo.processInfo.systemUptime + 360.0];
        return;
    }
    if (self.isAppTerminationCleanUpCalled || NSProcessInfo.processInfo.systemUptime >= deadline) {
        [self.extension _kill:SIGTERM];
        [self.delegate appSceneVC:self didInitializeWithError:
            [NSError errorWithDomain:@"StrataJITGuest" code:1
                userInfo:@{NSLocalizedDescriptionKey:@"Guest did not acknowledge the JIT startup gate. Check the JIT helper installation and retry."}]];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        [self awaitStrataJITGuestUntil:deadline];
    });
}

- (void)awaitStrataJITAttachmentUntil:(NSTimeInterval)deadline {
    if (self.isAppTerminationCleanUpCalled) return;
    NSData *data = [NSData dataWithContentsOfURL:self.strataJITRecordURL];
    NSDictionary *record = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    if ([record[@"token"] isEqual:self.strataJITToken] && [record[@"stage"] isEqual:@"attached"]) {
        [self setUpAppPresenter];
        return;
    }
    if ([record[@"stage"] isEqual:@"failed"] || NSProcessInfo.processInfo.systemUptime >= deadline) {
        [self.extension _kill:SIGTERM];
        [self recordStrataJITExit:@"Debugger attachment did not complete before timeout."];
        [self appTerminationCleanUp];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        [self awaitStrataJITAttachmentUntil:deadline];
    });
}

"""
replace_once(scene, insert_before, jit_methods + insert_before, "add guest acknowledgement and debugger attach polling")

# Add the token-aware initializer to the decorated guest window.
decorated_h = root / "LiveContainerSwiftUI/MultitaskSupport/DecoratedAppSceneViewController.h"
replace_once(
    decorated_h,
    """- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC;""",
    """- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC;
- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC jitToken:(NSString *)jitToken;""",
    "declare token-aware decorated guest initialization"
)
decorated_m = root / "LiveContainerSwiftUI/MultitaskSupport/DecoratedAppSceneViewController.m"
replace_once(
    decorated_m,
    """- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC {
    self = [super initWithNibName:nil bundle:nil];""",
    """- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC {
    return [self initWindowName:windowName bundleId:bundleId dataUUID:dataUUID rootVC:rootVC jitToken:nil];
}

- (instancetype)initWindowName:(NSString*)windowName bundleId:(NSString*)bundleId dataUUID:(NSString*)dataUUID rootVC:(UIViewController*)rootVC jitToken:(NSString *)jitToken {
    self = [super initWithNibName:nil bundle:nil];""",
    "add token-aware decorated guest initialization"
)
replace_once(
    decorated_m,
    """    _appSceneVC = [[AppSceneViewController alloc] initWithBundleId:bundleId dataUUID:dataUUID delegate:self];""",
    """    _appSceneVC = [[AppSceneViewController alloc] initWithBundleId:bundleId dataUUID:dataUUID delegate:self jitToken:jitToken];""",
    "forward the built-in JIT token into LiveProcess"
)

# Release the guest startup gate only after the actual LiveProcess PID is debugged.
live_main = root / "LiveProcess/main.m"
replace_once(
    live_main,
    """#import <dlfcn.h>""",
    """#import <dlfcn.h>
#import <sys/codesign.h>
#import "StrataJITGuestGate.h" """.rstrip(),
    "import the guest debugger startup gate"
)
replace_once(
    live_main,
    """    return LiveContainerMain(argc, argv);""",
    """    NSString *jitToken = appInfo[@"strataJITToken"];
    if (jitToken) {
        NSString *group = appInfo[@"strataJITGroup"];
        NSURL *root = group.length ? [NSFileManager.defaultManager containerURLForSecurityApplicationGroupIdentifier:group] : nil;
        NSError *gateError = StrataWaitForGuestDebugger(jitToken, root, 360.0, ^BOOL(NSError **error) {
            unsigned int flags = 0;
            if (csops(getpid(), 0, &flags, sizeof(flags)) != 0) {
                *error = [NSError errorWithDomain:@"StrataJITGuest" code:13
                    userInfo:@{NSLocalizedDescriptionKey:@"Cannot read guest debugging status."}];
                return NO;
            }
            return (flags & CS_DEBUGGED) != 0;
        });
        if (gateError) {
            [LiveProcessHandler.extensionContext cancelRequestWithError:gateError];
            return 1;
        }
    }
    return LiveContainerMain(argc, argv);""",
    "hold the guest runtime until debugger attachment"
)

# Update all app display trees to use true black when AMOLED is selected.
replace_once(
    app_list,
    """            .scrollContentBackground(.hidden)
            .background(Color.clear)
            .coordinateSpace(name: "scroll")""",
    """            .scrollContentBackground(.hidden)
            .background(interfaceTheme == "amoled" ? Color.black : Color.clear)
            .coordinateSpace(name: "scroll")""",
    "apply the AMOLED surface to the app grid"
)

print("Built-in JIT, AMOLED theme, wallpaper picker, and dock-pinned page controls patched.")
