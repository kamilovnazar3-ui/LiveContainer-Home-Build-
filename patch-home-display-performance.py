#!/usr/bin/env python3
"""Home display, AMOLED wallpaper, grid controls and launch diagnostics.

Apply after patch-app-grid.py and patch-interface-enhancements.py.
This patch is intentionally exact-match: it aborts rather than guessing if
upstream or the preceding patch scripts changed the expected source layout.
"""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-home-display-performance.py <LiveContainer source directory>")

root = Path(sys.argv[1]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(
            f"{label}: expected exactly one matching block, found {count} in {path}"
        )
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}: {path.relative_to(root)}")


# 1. User-adjustable desktop grid: column count and page capacity stay in sync.
app_list = root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
replace_once(
    app_list,
    '''    @Environment(\\.horizontalSizeClass) private var horizontalSizeClass
    private var appGridColumns: [GridItem] {
        let count = horizontalSizeClass == .regular ? 6 : 4
        return Array(repeating: GridItem(.flexible(), spacing: 10, alignment: .top), count: count)
    }''',
    '''    @Environment(\\.horizontalSizeClass) private var horizontalSizeClass
    @AppStorage("LCNativeGridColumns", store: LCUtils.appGroupUserDefault) private var savedGridColumnCount = 4
    @AppStorage("LCNativeGridIconScale", store: LCUtils.appGroupUserDefault) private var savedGridIconScale = 1.0

    private var appGridColumnCount: Int {
        let maximum = horizontalSizeClass == .regular ? 8 : 6
        return min(max(savedGridColumnCount, 3), maximum)
    }

    private var appPageCapacity: Int {
        appGridColumnCount * 5
    }

    private var appGridColumns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 10, alignment: .top), count: appGridColumnCount)
    }''',
    "make desktop grid columns adjustable"
)
replace_once(
    app_list,
    '''    private var homePageCount: Int {
        max(savedHomePageCount, max(1, (filteredApps.count + 23) / 24))
    }''',
    '''    private var homePageCount: Int {
        max(savedHomePageCount, max(1, (filteredApps.count + appPageCapacity - 1) / appPageCapacity))
    }''',
    "recalculate desktop pages for the selected grid"
)
replace_once(
    app_list,
    "let pageApps = Array(filteredApps.dropFirst(pageIndex * 24).prefix(24))",
    "let pageApps = Array(filteredApps.dropFirst(pageIndex * appPageCapacity).prefix(appPageCapacity))",
    "keep app paging consistent with grid columns"
)
replace_once(
    app_list,
    "                        .onChange(of: filteredApps) { _ in homePage = 0 }",
    "                        .onChange(of: filteredApps) { _ in homePage = 0 }\n                        .onChange(of: savedGridColumnCount) { _ in homePage = 0 }",
    "reset to the first page when grid columns change"
)

# 2. Add grid controls to Settings, using the same shared app-group preferences.
settings = root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"
replace_once(
    settings,
    '''    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system"
    @AppStorage("LCWallpaperEnabled", store: LCUtils.appGroupUserDefault) private var wallpaperEnabled = false''',
    '''    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system"
    @AppStorage("LCNativeGridColumns", store: LCUtils.appGroupUserDefault) private var gridColumnCount = 4
    @AppStorage("LCNativeGridIconScale", store: LCUtils.appGroupUserDefault) private var gridIconScale = 1.0
    @AppStorage("LCWallpaperEnabled", store: LCUtils.appGroupUserDefault) private var wallpaperEnabled = false''',
    "persist grid and icon size settings"
)
replace_once(
    settings,
    '''            Form {
                if UserDefaults.sideStoreExist() {
                    Section {
                        Button {
                            LCUtils.openSideStore()
                        } label: {
                            Label("SideStore", systemImage: "shippingbox")
                        }
                    }
                }''',
    '''            Form {
                if UserDefaults.sideStoreExist() {
                    Section {
                        Button {
                            LCUtils.openSideStore()
                        } label: {
                            Label("SideStore", systemImage: "shippingbox")
                        }
                    }
                }

                Section {
                    Stepper(value: $gridColumnCount, in: 3...6) {
                        HStack {
                            Text("Columns")
                            Spacer()
                            Text("\\(gridColumnCount)")
                                .foregroundStyle(.secondary)
                                .monospacedDigit()
                        }
                    }
                    HStack {
                        Text("Icon size")
                        Spacer()
                        Text("\\(Int((gridIconScale * 100).rounded()))%")
                            .foregroundStyle(.secondary)
                            .monospacedDigit()
                    }
                    Slider(value: $gridIconScale, in: 0.70...1.35, step: 0.05)
                } header: {
                    Text("Home Screen")
                } footer: {
                    Text("Choose the number of app columns and the displayed icon size.")
                }''',
    "place compact grid controls after SideStore in Settings"
)
settings_source = settings.read_text()
if settings_source.count('Label("SideStore", systemImage: "shippingbox")') != 1:
    raise SystemExit("Settings patch must contain exactly one SideStore launcher after inserting grid controls.")

# 2b. Size the home screen from the real NavigationView content viewport.
# The viewport is measured inside NavigationView, so the system navigation bar
# and the app's bottom tab bar are excluded automatically.
grid_source = app_list.read_text()
if grid_source.count(".frame(height: 600)") != 1:
    raise SystemExit("size the app pages to the measured viewport: expected one 600pt TabView frame")
if grid_source.count(".frame(height: 660)") != 2:
    raise SystemExit("size the app grid to the measured viewport: expected two legacy 660pt frames")
grid_source = grid_source.replace(
    ".frame(height: 600)",
    ".frame(height: max(0, viewport.size.height - (homePage == homePageCount - 1 ? 38 : 0) - (homePageCount > 1 ? 26 : 0)))"
)
grid_source = grid_source.replace(
    ".frame(height: 660)",
    ".frame(height: viewport.size.height)",
    2
)
app_list.write_text(grid_source)
print("Patched app grid: TabView and empty state now fill the measured viewport; no fixed-height spacers remain")

# 3. Scale only the rendered app icon; keep its tap target and tile geometry stable.
banner = root / "LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppBannerView.swift"
replace_once(
    banner,
    '''        iconImageView.image = icon
        nameLabel.text = model.displayName''',
    '''        iconImageView.image = icon
        let storedIconScale = LCUtils.appGroupUserDefault.double(forKey: "LCNativeGridIconScale")
        let iconScale = CGFloat(storedIconScale == 0 ? 1.0 : min(max(storedIconScale, 0.70), 1.35))
        iconImageView.transform = CGAffineTransform(scaleX: iconScale, y: iconScale)
        nameLabel.text = model.displayName''',
    "apply the saved icon size without changing launch hit targets"
)

# 4. AMOLED should blacken empty interface surfaces, never replace the user's wallpaper.
wallpaper = root / "LiveContainerSwiftUI/Utilities/LCInterfaceWallpaperBackground.swift"
replace_once(
    wallpaper,
    '''                if theme == "amoled" {
                    Color.black
                } else if enabled, let image = UIImage(contentsOfFile: wallpaperURL.path) {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height)
                        .clipped()
                        .overlay { Color.black.opacity(0.16) }
                } else {
                    Color.clear
                }''',
    '''                if enabled, let image = UIImage(contentsOfFile: wallpaperURL.path) {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFill()
                        .frame(width: geometry.size.width, height: geometry.size.height)
                        .clipped()
                        .overlay { Color.black.opacity(theme == "amoled" ? 0.0 : 0.16) }
                } else if theme == "amoled" {
                    Color.black
                } else {
                    Color.clear
                }''',
    "preserve selected wallpaper in AMOLED mode"
)

# 5. Remove the opaque bottom gradient that looked like a black spacer below the page controls.
replace_once(
    app_list,
    '''                    .background {
                        LinearGradient(
                            colors: [
                                Color.clear,
                                (LCUtils.appGroupUserDefault.string(forKey: "LCInterfaceTheme") == "amoled"
                                    ? Color.black
                                    : Color(uiColor: .systemBackground)).opacity(0.94)
                            ],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    }''',
    '''                    .background(Color.clear)''',
    "remove the opaque bottom page-control gradient"
)

# Settings viewport background is applied by patch-interface-enhancements.py.

# 7. Prefer user-initiated scheduling for taps, but keep the normal launch path intact.
controller = root / "LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppBannerViewController.swift"
replace_once(
    controller,
    '''        Task { [weak self] in
            await self?.runApp()
        }''',
    '''        Task(priority: .userInitiated) { [weak self] in
            await self?.runApp()
        }''',
    "schedule app launches at user-initiated priority"
)

# Measure the real pre-launch stages. Do not bypass code-signature or tweak validation.
model = root / "LiveContainerSwiftUI/Models/LCAppModel.swift"
replace_once(
    model,
    '''        if uiContainers.isEmpty {''',
    '''        let lcLaunchStartedAt = ProcessInfo.processInfo.systemUptime
        var lcSigningDuration: TimeInterval = 0

        if uiContainers.isEmpty {''',
    "start launch timing"
)
replace_once(
    model,
    '''        try await signApp(force: false)''',
    '''        let lcSigningStartedAt = ProcessInfo.processInfo.systemUptime
        try await signApp(force: false)
        lcSigningDuration = ProcessInfo.processInfo.systemUptime - lcSigningStartedAt
        let lcLaunchDispatchStartedAt = ProcessInfo.processInfo.systemUptime''',
    "measure signature validation without skipping it"
)
replace_once(
    model,
    '''        // Record the launch time
        appInfo.lastLaunched = Date()''',
    '''        let lcLaunchDispatchDuration = ProcessInfo.processInfo.systemUptime - lcLaunchDispatchStartedAt
        let lcTotalLaunchDuration = ProcessInfo.processInfo.systemUptime - lcLaunchStartedAt
        print(String(
            format: "[LCLaunchPerf] %@ | sign %.3fs | launch %.3fs | total %.3fs | mode %@ | JIT %@",
            appInfo.displayName(),
            lcSigningDuration,
            lcLaunchDispatchDuration,
            lcTotalLaunchDuration,
            multitask ? "multitask" : "classic",
            jitNeeded ? "yes" : "no"
        ))

        // Record the launch time
        appInfo.lastLaunched = Date()''',
    "log launch timing for targeted performance tuning"
)

print("Home display, AMOLED wallpaper, grid settings and launch diagnostics patch completed.")
