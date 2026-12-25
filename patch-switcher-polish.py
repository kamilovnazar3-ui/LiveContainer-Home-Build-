#!/usr/bin/env python3
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-switcher-polish.py <LiveContainer source directory>")

root = Path(sys.argv[1]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}")


dock = root / "LiveContainerSwiftUI/MultitaskSupport/MultitaskDockView.swift"

replace_once(
    dock,
    "    @Published var switcherPreviews: [String: UIView] = [:]",
    "    @Published var switcherPreviewRects: [String: CGRect] = [:]\n    @Published var switcherForegroundAppUUID: String?",
    "store immutable rendered app previews and foreground identity"
)

replace_once(
    dock,
    """            self.switcherPreviousAppUUID = self.apps.first(where: { app in
                guard let view = app.view else { return false }
                return !view.isHidden && view.alpha > 0.1
            })?.appUUID

            // Capture previews before minimizing; minimized remote views may no longer render.
            var previews: [String: UIView] = [:]
            for app in self.apps {
                if let snapshot = app.view?.snapshotView(afterScreenUpdates: false) {
                    previews[app.appUUID] = snapshot
                }
            }
            self.switcherPreviews = previews
            self.minimizeAllWindows()
""",
    """            // Resolve the frontmost guest by actual host-view z-order.
            self.switcherForegroundAppUUID = self.windowHostingView.subviews.reversed().compactMap { topView in
                self.apps.first(where: { $0.view === topView })
            }.first(where: { app in
                guard let view = app.view else { return false }
                return !view.isHidden && view.alpha > 0.1
            })?.appUUID
            self.switcherPreviousAppUUID = self.switcherForegroundAppUUID

            // Capture the real display surface only for the foreground guest.
            // Other guests keep their last cached frame from when they were foreground.
            if let foregroundUUID = self.switcherForegroundAppUUID,
               let foregroundApp = self.apps.first(where: { $0.appUUID == foregroundUUID }) {
                self.captureSwitcherPreview(for: foregroundApp)
            }
            self.minimizeAllWindows()
""",
    "capture real app frames before minimizing scenes"
)

replace_once(
    dock,
    """    @objc public func minimizeAllWindows(except: DecoratedAppSceneViewController? = nil) {""",
    """    @objc public func cacheSwitcherPreviewForAppUUID(_ uuid: String) {
        guard let app = self.apps.first(where: { $0.appUUID == uuid }) else { return }
        self.captureSwitcherPreview(for: app)
    }

    @objc public func minimizeAllWindows(except: DecoratedAppSceneViewController? = nil) {""",
    "expose preview cache for individual app minimization"
)

replace_once(
    dock,
    """    @objc public func minimizeAllWindows(except: DecoratedAppSceneViewController? = nil) {
        DispatchQueue.main.async {
            self.apps.forEach { app in
                if let vc = app.view?._viewDelegate() as? DecoratedAppSceneViewController,
                   vc != except {
                    app.view?.layer.removeAllAnimations()
                    vc.minimizeWindow()
                }
            }
        }
    }
""",
    "cache app frame before minimization"
)

replace_once(
    dock,
    """                Color.black.opacity(isPresented ? 0.64 : 0)""",
    """                Color.black.opacity(isPresented ? 0.97 : 0)""",
    "make switcher backdrop near-black"
)

replace_once(
    dock,
    """        .background(.regularMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 30))""",
    """        .background(Color.black.opacity(0.99))
        .overlay {
            RoundedRectangle(cornerRadius: 30)
                .fill(.ultraThinMaterial)
                .environment(\\.colorScheme, .dark)
                .opacity(0.08)
        }
        .clipShape(RoundedRectangle(cornerRadius: 30))""",
    "make card surface near-black while retaining subtle glass"
)

replace_once(
    dock,
    """            HStack(spacing: 10) {
                if let icon = app.appInfo?.iconIsDarkIcon(false) {""",
    """            HStack(spacing: 10) {
                if app.appUUID == dockManager.switcherForegroundAppUUID {
                    Text("ACTIVE")
                        .font(.system(size: 9, weight: .heavy, design: .rounded))
                        .tracking(0.8)
                        .foregroundStyle(.black)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 4)
                        .background(Color.white, in: Capsule())
                }
                if let icon = app.appInfo?.iconIsDarkIcon(false) {""",
    "show an explicit active card marker"
)

replace_once(
    dock,
    """                            if let firstApp = dockManager.apps.reversed().first {
                                proxy.scrollTo(firstApp.appUUID, anchor: .center)
                            }""",
    """                            if let foregroundUUID = dockManager.switcherForegroundAppUUID {
                                proxy.scrollTo(foregroundUUID, anchor: .center)
                            } else if let firstApp = dockManager.apps.reversed().first {
                                proxy.scrollTo(firstApp.appUUID, anchor: .center)
                            }""",
    "center the actual foreground app when opening the switcher"
)

replace_once(
    dock,
    """                            HStack(spacing: 14) {
                                ForEach(Array(dockManager.apps.reversed())) { app in
                                    MultitaskSwitcherCard(app: app, cardWidth: cardWidth, cardHeight: cardHeight)
                                        .id(app.appUUID)
                                }
                            }
                            .padding(.horizontal, max(16, (UIScreen.main.bounds.width - cardWidth) / 2))
                            .padding(.vertical, 18)
                        }
                        .onAppear {
                            if let foregroundUUID = dockManager.switcherForegroundAppUUID {
                                proxy.scrollTo(foregroundUUID, anchor: .center)
                            } else if let firstApp = dockManager.apps.reversed().first {
                                proxy.scrollTo(firstApp.appUUID, anchor: .center)
                            }
                            withAnimation(.spring(response: 0.42, dampingFraction: 0.88)) {
                                isPresented = true
                            }
                        }""",
    """                            HStack(spacing: 12) {
                                ForEach(Array(dockManager.apps.reversed())) { app in
                                    MultitaskSwitcherCard(app: app, cardWidth: cardWidth, cardHeight: cardHeight)
                                        .id(app.appUUID)
                                }
                            }
                            .modifier(SwitcherTargetLayout())
                            .padding(.horizontal, max(16, (UIScreen.main.bounds.width - cardWidth) / 2))
                            .padding(.vertical, 22)
                        }
                        .modifier(SwitcherPagingBehavior())
                        .scrollIndicators(.hidden)
                        .onAppear {
                            if let foregroundUUID = dockManager.switcherForegroundAppUUID {
                                proxy.scrollTo(foregroundUUID, anchor: .center)
                            } else if let firstApp = dockManager.apps.reversed().first {
                                proxy.scrollTo(firstApp.appUUID, anchor: .center)
                            }
                            withAnimation(.spring(response: 0.42, dampingFraction: 0.88)) {
                                isPresented = true
                            }
                        }""",
    "native aligned horizontal paging and cleaner spacing"
)

replace_once(
    dock,
    """                if let preview = dockManager.switcherPreviews[app.appUUID] {
                    SwitcherSnapshotView(snapshot: preview)
                } else {""",
    """                if let preview = dockManager.switcherPreviews[app.appUUID],
                   let cropRect = dockManager.switcherPreviewRects[app.appUUID] {
                    SwitcherSnapshotView(snapshot: preview, cropRect: cropRect)
                } else {""",
    "display captured bitmap instead of a detached live view"
)

replace_once(
    dock,
    """        .overlay(
            RoundedRectangle(cornerRadius: 24)
                .stroke(
                    app.appUUID == dockManager.switcherForegroundAppUUID
                        ? Color.white.opacity(0.72)
                        : Color.white.opacity(0.14),
                    lineWidth: app.appUUID == dockManager.switcherForegroundAppUUID ? 1.5 : 1
                )
        )
        .shadow(color: .black.opacity(0.24), radius: 12, x: 0, y: 6)
        .offset(y: verticalOffset)
        .scaleEffect(isClosing ? 0.94 : 1)""",
    """        .overlay(
            RoundedRectangle(cornerRadius: 30)
                .stroke(
                    app.appUUID == dockManager.switcherForegroundAppUUID
                        ? Color.white.opacity(0.78)
                        : Color.white.opacity(0.16),
                    lineWidth: app.appUUID == dockManager.switcherForegroundAppUUID ? 2 : 1
                )
        )
        .shadow(
            color: .black.opacity(app.appUUID == dockManager.switcherForegroundAppUUID ? 0.48 : 0.22),
            radius: app.appUUID == dockManager.switcherForegroundAppUUID ? 28 : 12,
            x: 0,
            y: app.appUUID == dockManager.switcherForegroundAppUUID ? 16 : 7
        )
        .offset(y: verticalOffset)
        .scaleEffect(isClosing ? 0.82 : 1)""",
    "visually elevate the foreground app card"
)

# Remove the live UIView snapshot wrapper: cards now render immutable UIImage values.
replace_once(
    dock,
    "replace proxy snapshot host with native paging modifiers"
)

# Apply the selected app appearance to the overlay's independently hosted SwiftUI tree.
replace_once(
    dock,
    """                let root = AnyView(MultitaskAppSwitcherView().environmentObject(self))""",
    """                let theme = LCUtils.appGroupUserDefault.string(forKey: "LCInterfaceTheme") ?? "system"
                let colorScheme: ColorScheme? = theme == "dark" ? .dark : (theme == "light" ? .light : nil)
                let root = AnyView(
                    MultitaskAppSwitcherView()
                        .environmentObject(self)
                        .preferredColorScheme(colorScheme)
                )""",
    "synchronize switcher and Liquid Glass appearance with app theme"
)

settings = root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"
decorated = root / "LiveContainerSwiftUI/MultitaskSupport/DecoratedAppSceneViewController.m"
replace_once(
    decorated,
    """- (void)minimizeWindow {
    if (self.view.hidden) return;""",
    """- (void)minimizeWindow {
    if (self.view.hidden) return;
    [MultitaskDockManager.shared cacheSwitcherPreviewForAppUUID:self.dataUUID];""",
    "cache app preview on direct minimize action"
)

replace_once(
    settings,
    """    @AppStorage("dynamicColors", store: LCUtils.appGroupUserDefault) var dynamicColors = true
    @AppStorage("darkModeIcon", store: LCUtils.appGroupUserDefault) var darkModeIcon = false""",
    """    @AppStorage("dynamicColors", store: LCUtils.appGroupUserDefault) var dynamicColors = true
    @AppStorage("darkModeIcon", store: LCUtils.appGroupUserDefault) var darkModeIcon = false
    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system" """.rstrip(),
    "persist appearance selection in the shared app-group defaults"
)

replace_once(
    settings,
    """                    Toggle(isOn: $dynamicColors) {
                        Text("lc.settings.dynamicColors".loc)
                    }
                    if #available(iOS 18.0, *) {""",
    """                    Picker(selection: $interfaceTheme) {
                        Text("System").tag("system")
                        Text("Light").tag("light")
                        Text("Dark").tag("dark")
                    } label: {
                        Text("Appearance")
                    }
                    Toggle(isOn: $dynamicColors) {
                        Text("lc.settings.dynamicColors".loc)
                    }
                    if #available(iOS 18.0, *) {""",
    "add System, Light and Dark appearance picker to settings"
)

app = root / "LiveContainerSwiftUI/App/LiveContainerSwiftUIApp.swift"
replace_once(
    app,
    """struct LiveContainerSwiftUIApp : SwiftUI.App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var appDelegate""",
    """struct LiveContainerSwiftUIApp : SwiftUI.App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var appDelegate
    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system" """.rstrip(),
    "read shared appearance preference at the app root"
)

replace_once(
    app,
    """            LCTabView()
                .handlesExternalEvents(preferring: ["*"], allowing: ["*"])
                .environmentObject(DataManager.shared.model)
                .environmentObject(LCAppSortManager.shared)""",
    """            LCTabView()
                .handlesExternalEvents(preferring: ["*"], allowing: ["*"])
                .environmentObject(DataManager.shared.model)
                .environmentObject(LCAppSortManager.shared)
                .preferredColorScheme(
                    interfaceTheme == "dark" ? .dark :
                    (interfaceTheme == "light" ? .light : nil)
                )""",
    "apply appearance app-wide, including native materials"
)

# Normalize trailing whitespace introduced by multiline Swift replacement blocks.
dock_source = dock.read_text()
normalized_dock_source = "\n".join(line.rstrip() for line in dock_source.splitlines()) + "\n"
if normalized_dock_source != dock_source:
    dock.write_text(normalized_dock_source)
    print("Normalized trailing whitespace in MultitaskDockView.swift")

print("Switcher polish and appearance patch completed.")


# Compact cards and use a restrained, native-feeling presentation curve.
replace_once(
    dock,
    "    private var cardWidth: CGFloat { min(UIScreen.main.bounds.width * 0.80, 344) }\\n    private var cardHeight: CGFloat { min(UIScreen.main.bounds.height * 0.70, 660) }",
    "    private var cardWidth: CGFloat { min(UIScreen.main.bounds.width * 0.70, 300) }\\n    private var cardHeight: CGFloat { min(UIScreen.main.bounds.height * 0.60, 560) }",
    "reduce switcher card footprint"
)

replace_once(
    dock,
    "                            HStack(spacing: 12) {\\n                                ForEach(Array(dockManager.apps.reversed())) { app in",
    "                            LazyHStack(spacing: 12) {\\n                                ForEach(Array(dockManager.apps.reversed())) { app in",
    "render only nearby switcher cards"
)

replace_once(
    dock,
    ".offset(y: isPresented ? 0 : 24)\\n            .opacity(isPresented ? 1 : 0)",
    ".offset(y: isPresented ? 0 : 14)\\n            .scaleEffect(isPresented ? 1 : 0.975)\\n            .opacity(isPresented ? 1 : 0)",
    "soften switcher entrance"
)

replace_once(
    dock,
    "withAnimation(.spring(response: 0.42, dampingFraction: 0.88)) {\\n                                isPresented = true",
    "withAnimation(.spring(response: 0.50, dampingFraction: 0.92, blendDuration: 0.10)) {\\n                                isPresented = true",
    "use a smoother iOS-style presentation spring"
)

replace_once(
    dock,
    ".scaleEffect(isClosing ? 0.82 : 1)\\n        .opacity(isClosing ? 0 : 1)",
    ".scaleEffect(isClosing ? 0.96 : 1)\\n        .opacity(isClosing ? 0 : 1)",
    "reduce abrupt card dismissal scaling"
)
