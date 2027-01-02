#!/usr/bin/env python3
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-multitask-switcher.py <LiveContainer source directory>")

root = Path(sys.argv[1]).resolve()
dock = root / "LiveContainerSwiftUI/MultitaskSupport/MultitaskDockView.swift"


def replace_once(old: str, new: str, label: str) -> None:
    source = dock.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count}")
    dock.write_text(source.replace(old, new, 1))
    print(f"Patched {label}")


# Keep the existing virtual-window process manager and lifecycle intact.
# The switcher is an additional presentation layer over the existing windows.
replace_once(
    """    @Published var settingsChanged: Bool = false

    @objc public var windowHostingView = VirtualWindowsHostView()
    internal var hostingController: UIHostingController<AnyView>?
""",
    """    @Published var settingsChanged: Bool = false
    @Published var switcherPreviews: [String: UIView] = [:]

    @objc public var windowHostingView = VirtualWindowsHostView()
    internal var hostingController: UIHostingController<AnyView>?
    private var switcherHostingController: UIHostingController<AnyView>?
""",
    "switcher presentation state"
)

replace_once(
    """            if self.apps.isEmpty {
                self.hideDock()
            } else if self.isVisible {
""",
    """            if self.apps.isEmpty {
                self.hideDock()
                self.dismissAppSwitcher()
            } else if self.isVisible {
""",
    "dismiss switcher when the last app exits"
)

replace_once(
    """    @objc public func toggleDockCollapse() {
""",
    """    @objc public func showAppSwitcher() {
        // The persistent edge handle is an explicit switcher entry point.
        // Visual dock collapse does not override the global multitasking preference.
        guard isDockEnabled(), !apps.isEmpty else { return }

        DispatchQueue.main.async {
            guard let window = EdgeMultitaskHandleController.shared.overlayWindow else { return }

            // Capture previews before minimizing; minimized remote views may no longer render.
            var previews: [String: UIView] = [:]
            for app in self.apps {
                if let snapshot = app.view?.snapshotView(afterScreenUpdates: false) {
                    previews[app.appUUID] = snapshot
                }
            }
            self.switcherPreviews = previews
            self.minimizeAllWindows()

            if self.switcherHostingController == nil {
                let root = AnyView(MultitaskAppSwitcherView().environmentObject(self))
                let controller = UIHostingController(rootView: root)
                controller.view.backgroundColor = .clear
                controller.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
                self.switcherHostingController = controller
            }

            guard let controller = self.switcherHostingController,
                  let rootController = window.rootViewController,
                  let overlayRoot = rootController.viewIfLoaded else { return }
            controller.view.frame = window.bounds
            if controller.parent !== rootController {
                rootController.addChild(controller)
                overlayRoot.addSubview(controller.view)
                controller.didMove(toParent: rootController)
            } else if controller.view.superview !== overlayRoot {
                overlayRoot.addSubview(controller.view)
            }
            controller.view.layer.zPosition = CGFloat.greatestFiniteMagnitude
        }
    }

    @objc public func dismissAppSwitcher() {
        DispatchQueue.main.async {
            if let controller = self.switcherHostingController {
                controller.willMove(toParent: nil)
                controller.view.removeFromSuperview()
                controller.removeFromParent()
            }
            self.switcherPreviews.removeAll()
        }
    }

    @objc public func switchToAppFromSwitcher(_ appUUID: String) {
        dismissAppSwitcher()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) {
            _ = self.bringMultitaskViewToFront(uuid: appUUID)
        }
    }

    @objc public func closeAppFromSwitcher(_ appUUID: String) {
        guard let app = apps.first(where: { $0.appUUID == appUUID }),
              let view = app.view,
              let controller = view._viewDelegate() else {
            return
        }

        // If this is the final card, reveal the native app list immediately instead
        // of waiting for the asynchronous scene-termination notification to arrive.
        if apps.count <= 1 {
            dismissAppSwitcherToAppMenu()
        }

        // closeWindow is implemented by DecoratedAppSceneViewController. Calling its
        // existing selector preserves the upstream termination and cleanup sequence.
        let selector = NSSelectorFromString("closeWindow")
        guard controller.responds(to: selector) else { return }
        _ = controller.perform(selector)
    }

    @objc public func toggleDockCollapse() {
""",
    "app switcher actions"
)

replace_once(
    """                        MinimizeAllButtonView()
                            .onTapGesture {
                                dockManager.minimizeAllWindows()
                            }
""",
    """                        MinimizeAllButtonView()
                            .onTapGesture {
                                dockManager.showAppSwitcher()
                            }
""",
    "dock switcher entry point"
)

replace_once(
    """            Image(systemName: "rectangle.stack.badge.minus")
""",
    """            Image(systemName: "rectangle.stack")
""",
    "switcher dock icon"
)

# Repair the upstream registration race: LCUtils first adds an app with view:nil,
# then DecoratedAppSceneViewController registers the same UUID with the real UIView.
replace_once(
    """    @objc public func addRunningAppWithInfo(_ appInfo: LCAppInfo?, appUUID: String, view: UIView?) {
        guard isDockEnabled() else { return }
        
        if apps.contains(where: { $0.appUUID == appUUID }) {
            return
        }
        
        let appName = appInfo?.displayName() ?? "Unknown App"
        let appModel = DockAppModel(appName: appName, appUUID: appUUID, appInfo: appInfo, view: view)
        
        DispatchQueue.main.async {
            self.apps.append(appModel)
            
            if self.apps.count == 1 {
                self.showDock()
            } else if self.isVisible {
                self.updateDockFrame()
            }
        }
    }
""",
    """    @objc public func addRunningAppWithInfo(_ appInfo: LCAppInfo?, appUUID: String, view: UIView?) {
        guard isDockEnabled() else { return }

        DispatchQueue.main.async {
            if let index = self.apps.firstIndex(where: { $0.appUUID == appUUID }) {
                let existing = self.apps[index]
                let resolvedInfo = appInfo ?? existing.appInfo
                let resolvedView = view ?? existing.view
                let resolvedName = resolvedInfo?.displayName() ?? existing.appName
                if let resolvedView {
                    EdgeMultitaskHandleController.shared.installThreeFingerGesture(on: resolvedView)
                }
                self.apps[index] = DockAppModel(
                    appName: resolvedName,
                    appUUID: appUUID,
                    appInfo: resolvedInfo,
                    view: resolvedView
                )
                if self.isVisible {
                    self.updateDockFrame()
                }
                return
            }

            let appName = appInfo?.displayName() ?? "Unknown App"
            let appModel = DockAppModel(appName: appName, appUUID: appUUID, appInfo: appInfo, view: view)
            if let view {
                EdgeMultitaskHandleController.shared.installThreeFingerGesture(on: view)
            }
            self.apps.append(appModel)

            if self.apps.count == 1 {
                self.showDock()
            } else if self.isVisible {
                self.updateDockFrame()
            }
        }
    }
""",
    "repair duplicate running-app registration"
)

replace_once(
    """    private func collapsedDockHeight(for width: CGFloat) -> CGFloat {
        let buttonSize = calculateButtonSize(for: width)
        return Constants.dockVerticalPadding + buttonSize
    }
""",
    """    private func collapsedDockHeight(for width: CGFloat) -> CGFloat {
        let buttonSize = calculateButtonSize(for: width)
        return Constants.dockVerticalPadding + buttonSize * 2 + Constants.dockContentSpacing
    }
""",
    "reserve room for the collapsed-dock switcher button"
)

replace_once(
    """                if dockManager.isCollapsed {
                    CollapsedDockView(isHidden: dockManager.isDockHidden)
                        .onTapGesture {
                            dockManager.toggleDockCollapse()
                        }
                } else {
""",
    """                if dockManager.isCollapsed {
                    VStack(spacing: 8) {
                        CollapsedDockView(isHidden: dockManager.isDockHidden)
                            .onTapGesture {
                                dockManager.toggleDockCollapse()
                            }

                        MinimizeAllButtonView()
                            .onTapGesture {
                                dockManager.showAppSwitcher()
                            }
                    }
                } else {
""",
    "expose switcher while dock is collapsed"
)

replace_once(
    """    private var switcherHostingController: UIHostingController<AnyView>?
""",
    """    private var switcherHostingController: UIHostingController<AnyView>?
    private var switcherPreviousAppUUID: String?
""",
    "remember the foreground app before presenting the switcher"
)

replace_once(
    """            // Capture previews before minimizing; minimized remote views may no longer render.
            var previews: [String: UIView] = [:]
""",
    """            self.switcherPreviousAppUUID = self.apps.first(where: { app in
                guard let view = app.view else { return false }
                return !view.isHidden && view.alpha > 0.1
            })?.appUUID

            // Capture previews before minimizing; minimized remote views may no longer render.
            var previews: [String: UIView] = [:]
""",
    "capture the foreground app before minimizing"
)

replace_once(
    """    @objc public func dismissAppSwitcher() {
        DispatchQueue.main.async {
            if let controller = self.switcherHostingController {
                controller.willMove(toParent: nil)
                controller.view.removeFromSuperview()
                controller.removeFromParent()
            }
            self.switcherPreviews.removeAll()
        }
    }

    @objc public func switchToAppFromSwitcher(_ appUUID: String) {
        dismissAppSwitcher()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) {
            _ = self.bringMultitaskViewToFront(uuid: appUUID)
        }
    }
""",
    """    @objc public func dismissAppSwitcher() {
        dismissAppSwitcher(restorePrevious: true)
    }

    @objc public func dismissAppSwitcherToAppMenu() {
        // Keep all virtual apps minimized and reveal LiveContainer's app list.
        dismissAppSwitcher(restorePrevious: false)
    }

    private func dismissAppSwitcher(restorePrevious: Bool) {
        DispatchQueue.main.async {
            let previousUUID = self.switcherPreviousAppUUID
            self.switcherPreviousAppUUID = nil
            if let controller = self.switcherHostingController {
                controller.willMove(toParent: nil)
                controller.view.removeFromSuperview()
                controller.removeFromParent()
            }
            self.switcherPreviews.removeAll()

            if restorePrevious, let previousUUID {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) {
                    _ = self.bringMultitaskViewToFront(uuid: previousUUID)
                }
            }
        }
    }

    @objc public func switchToAppFromSwitcher(_ appUUID: String) {
        dismissAppSwitcher(restorePrevious: false)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) {
            _ = self.bringMultitaskViewToFront(uuid: appUUID)
        }
    }
""",
    "restore previous app when switcher is dismissed"
)

# Swift 6 rejects IteratorProtocol.makeIterator in this async context.
# FileManager.DirectoryEnumerator is synchronous, so iterate it explicitly.
storage = root / "LiveContainerSwiftUI/Models/LCStorageManagementModel.swift"
storage_source = storage.read_text()
old_loop = """        for case let fileURL as URL in enumerator {
            try Task.checkCancellation()
"""
new_loop = """        while let fileURL = enumerator.nextObject() as? URL {
            try Task.checkCancellation()
"""
if storage_source.count(old_loop) != 1:
    raise SystemExit("Swift 6 storage loop: expected exactly one matching block")
storage.write_text(storage_source.replace(old_loop, new_loop, 1))
print("Patched Swift 6-compatible storage enumeration")

# Launch every virtual app as a true fullscreen surface: no title/navigation bar,
# no close/minimize/maximize controls, no resize handle, and no window border.
decorated = root / "LiveContainerSwiftUI/MultitaskSupport/DecoratedAppSceneViewController.m"
decorated_source = decorated.read_text()

def replace_objc_once(old: str, new: str, label: str) -> None:
    global decorated_source
    count = decorated_source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count}")
    decorated_source = decorated_source.replace(old, new, 1)
    print(f"Patched {label}")

# Respect LiveContainer's original per-app fullscreen preference.
launch_maximized_preference = '_isMaximized = [NSUserDefaults.lcUserDefaults boolForKey:@"LCLaunchMultitaskMaximized"];'
if decorated_source.count(launch_maximized_preference) != 1:
    raise SystemExit("Expected the upstream LCLaunchMultitaskMaximized preference exactly once.")
if '_isMaximized = YES;' in decorated_source:
    raise SystemExit("Forced fullscreen override must not be present.")

replace_objc_once(
    '    self.view.layer.cornerRadius = 10;\n    self.view.layer.masksToBounds = YES;',
    '    self.view.layer.cornerRadius = 0;\n    self.view.layer.masksToBounds = YES;',
    "remove rounded app-window frame"
)
replace_objc_once(
    '    BOOL hideWindowBar = MultitaskDockManager.shared.isCollapsed && self.isMaximized;',
    '    BOOL hideWindowBar = self.isMaximized;',
    "always hide the app title bar in fullscreen mode"
)
replace_objc_once(
    '    self.view.layer.borderWidth = _isMaximized ? 0.0 : 1.0;',
    '    self.view.layer.borderWidth = 0.0;',
    "remove app-window border"
)
decorated.write_text(decorated_source)


dock.write_text(dock.read_text() + r'''

// Plain-text diagnostics are written by the host process into Documents,
// which is already exposed in the iOS Files app by the upstream Info.plist.
private enum LCTripleTapFileLogger {
    // All diagnostic file I/O is serialized away from the UIKit main thread.
    // Lifecycle callbacks must never synchronously read growing guest logs.
    private static let ioQueue = DispatchQueue(label: "LCTripleTapFileLogger.io", qos: .utility)
    private static var importedGuestLogOffset: UInt64 = 0

    static func importGuestLog() {
        ioQueue.async {
            guard let groupURL = LCSharedUtils.appGroupPath() else { return }
            let guestURL = groupURL.appendingPathComponent("Library/Logs/LiveContainer-TripleTap-Guest.log")
            guard let data = try? Data(contentsOf: guestURL) else { return }
            let currentSize = UInt64(data.count)
            if currentSize < importedGuestLogOffset { importedGuestLogOffset = 0 }
            guard currentSize > importedGuestLogOffset else { return }
            let newData = data.dropFirst(Int(importedGuestLogOffset))
            let text = String(decoding: newData, as: UTF8.self)
            importedGuestLogOffset = currentSize
            for line in text.split(separator: "\n") {
                append("Guest trace: \(line)")
            }
        }
    }

    static func append(_ message: String) {
        ioQueue.async {
            let fileManager = FileManager.default
            guard let documents = fileManager.urls(for: .documentDirectory, in: .userDomainMask).first else {
                NSLog("[LCTripleTap] Documents directory unavailable")
                return
            }

            let url = documents.appendingPathComponent("LiveContainer-TripleTap.log")
            let timestamp = ISO8601DateFormatter().string(from: Date())
            let line = "\(timestamp) \(message)\n"
            do {
                let data = Data(line.utf8)
                if fileManager.fileExists(atPath: url.path) {
                    let attributes = try fileManager.attributesOfItem(atPath: url.path)
                    let currentSize = (attributes[.size] as? NSNumber)?.intValue ?? 0
                    if currentSize > 262144 {
                        try data.write(to: url, options: .atomic)
                        return
                    }
                    let handle = try FileHandle(forWritingTo: url)
                    try handle.seekToEnd()
                    try handle.write(contentsOf: data)
                    try handle.close()
                } else {
                    try data.write(to: url, options: .atomic)
                }
            } catch {
                NSLog("[LCTripleTap] log file write failed: %@", String(describing: error))
            }
        }
    }
}

// MARK: - In-container iOS-style app switcher

@available(iOS 16.0, *)
private struct MultitaskAppSwitcherView: View {
    @EnvironmentObject private var dockManager: MultitaskDockManager
    @State private var isPresented = false

    private var cardWidth: CGFloat { min(UIScreen.main.bounds.width * 0.80, 344) }
    private var cardHeight: CGFloat { min(UIScreen.main.bounds.height * 0.70, 660) }

    var body: some View {
        ZStack {
            Button {
                dockManager.dismissAppSwitcherToAppMenu()
            } label: {
                Color.black.opacity(isPresented ? 0.64 : 0)
                    .contentShape(Rectangle())
                    .ignoresSafeArea()
            }
            .buttonStyle(.plain)

            VStack(spacing: 16) {
                HStack {
                    Text("Recent Apps")
                        .font(.system(size: 26, weight: .bold))
                        .foregroundStyle(.white)
                    Spacer()
                }
                .padding(.horizontal, 22)
                .padding(.top, 12)

                if dockManager.apps.isEmpty {
                    Spacer()
                    Text("No running apps")
                        .foregroundStyle(.white.opacity(0.8))
                    Spacer()
                } else {
                    ScrollViewReader { proxy in
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 14) {
                                ForEach(Array(dockManager.apps.reversed())) { app in
                                    MultitaskSwitcherCard(app: app, cardWidth: cardWidth, cardHeight: cardHeight)
                                        .id(app.appUUID)
                                }
                            }
                            .padding(.horizontal, max(16, (UIScreen.main.bounds.width - cardWidth) / 2))
                            .padding(.vertical, 18)
                        }
                        .onAppear {
                            if let firstApp = dockManager.apps.reversed().first {
                                proxy.scrollTo(firstApp.appUUID, anchor: .center)
                            }
                            withAnimation(.spring(response: 0.42, dampingFraction: 0.88)) {
                                isPresented = true
                            }
                        }
                    }
                }

                Text("Swipe up on a card to close · Tap empty space to cancel")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(.white.opacity(0.72))
                    .padding(.bottom, 14)
            }
            .padding(.top, 8)
            .offset(y: isPresented ? 0 : 24)
            .opacity(isPresented ? 1 : 0)
        }
        .ignoresSafeArea()
    }
}

@available(iOS 16.0, *)
private struct MultitaskSwitcherCard: View {
    let app: DockAppModel
    let cardWidth: CGFloat
    let cardHeight: CGFloat
    @EnvironmentObject private var dockManager: MultitaskDockManager
    @State private var verticalOffset: CGFloat = 0
    @State private var isClosing = false

    var body: some View {
        VStack(spacing: 0) {
            Group {
                if let preview = dockManager.switcherPreviews[app.appUUID] {
                    SwitcherSnapshotView(snapshot: preview)
                } else {
                    ZStack {
                        RoundedRectangle(cornerRadius: 18)
                            .fill(Color.white.opacity(0.08))
                        VStack(spacing: 12) {
                            if let icon = app.appInfo?.iconIsDarkIcon(false) {
                                Image(uiImage: icon)
                                    .resizable()
                                    .scaledToFit()
                                    .frame(width: 64, height: 64)
                                    .clipShape(RoundedRectangle(cornerRadius: 14))
                            } else {
                                Image(systemName: "app.fill")
                                    .font(.system(size: 48))
                                    .foregroundStyle(.white.opacity(0.55))
                            }
                            Text(app.appName)
                                .font(.system(size: 13, weight: .medium))
                                .foregroundStyle(.white.opacity(0.75))
                                .lineLimit(1)
                        }
                    }
                }
            }
            .frame(height: cardHeight - 70)
            .frame(maxWidth: .infinity)
            .clipped()
            .contentShape(Rectangle())
            .onTapGesture {
                guard !isClosing else { return }
                dockManager.switchToAppFromSwitcher(app.appUUID)
            }

            HStack(spacing: 10) {
                if let icon = app.appInfo?.iconIsDarkIcon(false) {
                    Image(uiImage: icon)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 28, height: 28)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                } else {
                    Image(systemName: "app.fill")
                        .font(.system(size: 24))
                        .foregroundStyle(.secondary)
                }

                Text(app.appName)
                    .font(.system(size: 15, weight: .semibold))
                    .lineLimit(1)
                    .foregroundStyle(.primary)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14)
            .frame(height: 58)
            .background(.regularMaterial)
        }
        .frame(width: cardWidth, height: cardHeight)
        .background(.regularMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 30))
        .overlay(
            RoundedRectangle(cornerRadius: 30)
                .stroke(.white.opacity(0.20), lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.35), radius: 18, x: 0, y: 9)
        .offset(y: verticalOffset)
        .scaleEffect(isClosing ? 0.82 : 1)
        .opacity(isClosing ? 0 : 1)
        .contentShape(RoundedRectangle(cornerRadius: 30))
        .simultaneousGesture(
            DragGesture(minimumDistance: 12, coordinateSpace: .local)
                .onChanged { value in
                    // Let the horizontal ScrollView own horizontal movement.
                    let dx = abs(value.translation.width)
                    let dy = abs(value.translation.height)
                    guard dy > dx * 1.12 else { return }
                    verticalOffset = min(0, max(-cardHeight * 1.25, value.translation.height))
                }
                .onEnded { value in
                    let dx = abs(value.translation.width)
                    let dy = abs(value.translation.height)
                    let isVerticalSwipe = dy > dx * 1.12
                    let projectedUpwardTravel = min(value.translation.height, value.predictedEndTranslation.height)
                    if isVerticalSwipe && projectedUpwardTravel < -105 {
                        closeApp()
                    } else {
                        withAnimation(.interactiveSpring(response: 0.32, dampingFraction: 0.82)) {
                            verticalOffset = 0
                        }
                    }
                }
        )
    }

    private func closeApp() {
        guard !isClosing else { return }
        withAnimation(.easeIn(duration: 0.22)) {
            isClosing = true
            verticalOffset = -max(cardHeight, UIScreen.main.bounds.height)
        }
        let uuid = app.appUUID
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.23) {
            dockManager.closeAppFromSwitcher(uuid)
        }
    }
}

@available(iOS 16.0, *)
private struct SwitcherSnapshotView: UIViewRepresentable {
    let snapshot: UIView

    func makeUIView(context: Context) -> UIView {
        let container = UIView()
        container.backgroundColor = .secondarySystemBackground
        snapshot.frame = container.bounds
        snapshot.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        container.addSubview(snapshot)
        return container
    }

    func updateUIView(_ uiView: UIView, context: Context) {
        if snapshot.superview !== uiView {
            snapshot.removeFromSuperview()
            snapshot.frame = uiView.bounds
            snapshot.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            uiView.addSubview(snapshot)
        }
    }
}
''')
print("Added the in-container app switcher UI to MultitaskDockView.swift.")


replace_once(
    """    private func isDockEnabled() -> Bool {""",
    """    fileprivate func isDockEnabled() -> Bool {""",
    "expose the original multitask mode gate to the edge controller"
)

replace_once(
    """    @objc public func removeRunningApp(_ appUUID: String) {
        guard isDockEnabled() else { return }
""",
    """    @objc public func removeRunningApp(_ appUUID: String) {
""",
    "keep the running-app registry current while multitasking is disabled"
)

replace_once(
    """    @objc private func userDefaultsDidChange() {
        DispatchQueue.main.async {
            self.settingsChanged.toggle()
            if self.isVisible {
                self.updateDockFrame()
            }
        }
    }""",
    """    @objc private func userDefaultsDidChange() {
        DispatchQueue.main.async {
            self.settingsChanged.toggle()
            if self.isDockEnabled() {
                if self.isVisible {
                    self.updateDockFrame()
                }
            } else {
                self.hideDock()
                self.dismissAppSwitcher()
            }
            EdgeMultitaskHandleController.shared.show()
        }
    }""",
    "hide the dock and switcher and synchronize the edge overlay when the native mode changes"
)

replace_once(
    """        setupDockView()
        NotificationCenter.default.addObserver(
""",
    """        setupDockView()
        EdgeMultitaskHandleController.shared.start()
        NotificationCenter.default.addObserver(
""",
    "install persistent right-edge multitasking handle"
)

replace_once(
    """            if self.apps.count == 1 {
                self.showDock()
            } else if self.isVisible {
                self.updateDockFrame()
            }
""",
    """            if self.apps.count == 1 {
                EdgeMultitaskHandleController.shared.show()
            } else if self.isVisible {
                self.updateDockFrame()
            }
""",
    "show right-edge handle when the dock is collapsed"
)

dock.write_text(dock.read_text() + r'''
 
// MARK: - Persistent right-edge multitasking handle

final class MultitaskPassThroughWindow: UIWindow {
    override func hitTest(_ point: CGPoint, with event: UIEvent?) -> UIView? {
        guard let hit = super.hitTest(point, with: event) else { return nil }
        if hit === rootViewController?.view { return nil }
        return hit
    }
}

@available(iOS 16.0, *)
final class EdgeMultitaskHandleController: NSObject, UIGestureRecognizerDelegate {
    static let shared = EdgeMultitaskHandleController()

    private(set) var overlayWindow: MultitaskPassThroughWindow?
    private weak var installedScene: UIWindowScene?
    private var handle: EdgeMultitaskHandleView?
    private var isObservingLifecycle = false
    private let tripleTapWindows = NSHashTable<UIWindow>.weakObjects()
    private let tripleTapViews = NSHashTable<UIView>.weakObjects()

    private let hitWidth: CGFloat = 28
    private let hitHeight: CGFloat = 104

    func start() {
        if !isObservingLifecycle {
            isObservingLifecycle = true
            NotificationCenter.default.addObserver(
                self,
                selector: #selector(sceneLifecycleChanged(_:)),
                name: UIScene.didActivateNotification,
                object: nil
            )
            NotificationCenter.default.addObserver(
                self,
                selector: #selector(sceneLifecycleChanged(_:)),
                name: UIScene.willEnterForegroundNotification,
                object: nil
            )
            NotificationCenter.default.addObserver(
                self,
                selector: #selector(applicationDidBecomeActive(_:)),
                name: UIApplication.didBecomeActiveNotification,
                object: nil
            )
            NotificationCenter.default.addObserver(
                self,
                selector: #selector(deviceOrientationChanged(_:)),
                name: UIDevice.orientationDidChangeNotification,
                object: nil
            )
            // Guest/app windows can be created after the dock manager starts.
            // Install the gesture as each real window enters the active scene.
            NotificationCenter.default.addObserver(
                self,
                selector: #selector(windowBecameVisible(_:)),
                name: UIWindow.didBecomeVisibleNotification,
                object: nil
            )
            NotificationCenter.default.addObserver(
                self,
                selector: #selector(windowBecameVisible(_:)),
                name: UIWindow.didBecomeKeyNotification,
                object: nil
            )
        }
        syncMultitaskAvailability()
    }

    func show() {
        syncMultitaskAvailability()
    }

    private func syncMultitaskAvailability() {
        guard MultitaskDockManager.shared.isDockEnabled() else {
            DispatchQueue.main.async {
                self.overlayWindow?.isHidden = true
                self.installedScene = nil
            }
            return
        }
        installForActiveScene()
    }

    @objc private func sceneLifecycleChanged(_ notification: Notification) {
        LCTripleTapFileLogger.importGuestLog()
        installForActiveScene(preferredScene: notification.object as? UIWindowScene)
    }

    @objc private func applicationDidBecomeActive(_ notification: Notification) {
        LCTripleTapFileLogger.importGuestLog()
        installForActiveScene()
    }

    @objc private func deviceOrientationChanged(_ notification: Notification) {
        DispatchQueue.main.async {
            self.positionHandle()
            self.bringToFront()
        }
    }

    @objc private func windowBecameVisible(_ notification: Notification) {
        guard MultitaskDockManager.shared.isDockEnabled(),
              let window = notification.object as? UIWindow,
              let scene = window.windowScene else { return }
        DispatchQueue.main.async {
            self.installThreeFingerGesture(in: scene)
        }
    }

    private func installForActiveScene(preferredScene: UIWindowScene? = nil) {
        guard MultitaskDockManager.shared.isDockEnabled() else {
            DispatchQueue.main.async {
                self.overlayWindow?.isHidden = true
                self.installedScene = nil
            }
            return
        }
        DispatchQueue.main.async {
            let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            let scene = preferredScene.flatMap { $0.activationState == .foregroundActive ? $0 : nil }
                ?? scenes.first(where: { $0.activationState == .foregroundActive })
            guard let scene else { return }
            self.installThreeFingerGesture(in: scene)

            if self.installedScene === scene,
               let window = self.overlayWindow,
               !window.isHidden {
                self.positionHandle()
                self.bringToFront()
                return
            }

            self.overlayWindow?.isHidden = true
            let window = MultitaskPassThroughWindow(windowScene: scene)
            window.frame = scene.coordinateSpace.bounds
            window.backgroundColor = .clear
            window.isOpaque = false
            window.windowLevel = UIWindow.Level(rawValue: UIWindow.Level.normal.rawValue + 1)
            let root = UIViewController()
            root.view.backgroundColor = .clear
            root.view.isOpaque = false
            window.rootViewController = root
            self.overlayWindow = window
            self.installedScene = scene
            window.isHidden = false

            let handle = self.handle ?? EdgeMultitaskHandleView(
                frame: CGRect(x: 0, y: 0, width: self.hitWidth, height: self.hitHeight)
            )
            self.configureGestures(on: handle)
            root.view.addSubview(handle)
            self.handle = handle
            self.positionHandle()
            self.bringToFront()
        }
    }

    private func installThreeFingerGesture(in scene: UIWindowScene) {
        guard MultitaskDockManager.shared.isDockEnabled() else { return }
        for app in apps {
            if let appView = app.view {
                installThreeFingerGesture(on: appView)
            }
        }
        for window in scene.windows where window !== overlayWindow && !window.isHidden {
            guard !tripleTapWindows.contains(window) else { continue }
            let tap = UITapGestureRecognizer(target: self, action: #selector(openSwitcher))
            tap.numberOfTouchesRequired = 3
            tap.numberOfTapsRequired = 1
            tap.cancelsTouchesInView = false
            tap.delaysTouchesBegan = false
            tap.delegate = self
            window.isMultipleTouchEnabled = true
            window.addGestureRecognizer(tap)
            tripleTapWindows.add(window)
        }
    }

    func installThreeFingerGesture(on view: UIView) {
        guard MultitaskDockManager.shared.isDockEnabled(),
              !tripleTapViews.contains(view) else { return }
        view.isMultipleTouchEnabled = true
        let tap = UITapGestureRecognizer(target: self, action: #selector(openSwitcher))
        tap.numberOfTouchesRequired = 3
        tap.numberOfTapsRequired = 1
        tap.cancelsTouchesInView = false
        tap.delaysTouchesBegan = false
        tap.delegate = self
        view.addGestureRecognizer(tap)
        tripleTapViews.add(view)
    }

    private func positionHandle() {
        guard let window = overlayWindow, let handle else { return }
        handle.frame = CGRect(
            x: window.bounds.maxX - hitWidth,
            y: window.bounds.midY - hitHeight / 2,
            width: hitWidth,
            height: hitHeight
        )
        handle.setNeedsDisplay()
    }

    private func configureGestures(on handle: EdgeMultitaskHandleView) {
        guard handle.gestureRecognizers?.isEmpty ?? true else { return }
        let tap = UITapGestureRecognizer(target: self, action: #selector(openSwitcher))
        let swipe = UIPanGestureRecognizer(target: self, action: #selector(handleSwipe(_:)))
        swipe.delegate = self
        handle.addGestureRecognizer(tap)
        handle.addGestureRecognizer(swipe)
    }

    private func bringToFront() {
        guard let root = overlayWindow?.rootViewController?.view, let handle else { return }
        if handle.superview !== root {
            handle.removeFromSuperview()
            root.addSubview(handle)
        } else {
            root.bringSubviewToFront(handle)
        }
    }

    @objc private func openSwitcher() {
        guard MultitaskDockManager.shared.isDockEnabled() else { return }
        MultitaskDockManager.shared.showAppSwitcher()
    }

    @objc private func handleSwipe(_ gesture: UIPanGestureRecognizer) {
        let translation = gesture.translation(in: overlayWindow)
        if gesture.state == .ended && translation.x < -12 {
            openSwitcher()
        }
    }

    func gestureRecognizer(
        _ gestureRecognizer: UIGestureRecognizer,
        shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer
    ) -> Bool {
        true
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
    }
}

private final class EdgeMultitaskHandleView: UIView {
    override init(frame: CGRect) {
        super.init(frame: frame)
        isUserInteractionEnabled = true
        isAccessibilityElement = true
        accessibilityLabel = "Open multitasking"
        accessibilityTraits = .button
        backgroundColor = .clear
        isOpaque = false
        contentMode = .redraw
    }

    required init?(coder: NSCoder) { super.init(coder: coder) }

    override func draw(_ rect: CGRect) {
        let width: CGFloat = 3
        let height: CGFloat = 54
        let capsule = CGRect(
            x: rect.maxX - width - 2,
            y: rect.midY - height / 2,
            width: width,
            height: height
        )
        UIColor.white.withAlphaComponent(0.72).setFill()
        UIBezierPath(roundedRect: capsule, cornerRadius: width / 2).fill()
    }
}
''')


# Route the three-finger gesture from the guest process to the host.
# A multitask guest owns the UIWindow receiving touch events; host-side
# recognizers attached to remote app views do not reliably receive them.
live_process = root / "LiveProcess/LivePlugIn.m"
live_source = live_process.read_text()
if "LCGuestTripleTapRelay" in live_source:
    raise SystemExit("Guest triple-tap relay is already present; refusing a duplicate patch.")

guest_relay = r'''
#import <CoreFoundation/CoreFoundation.h>
#import <objc/runtime.h>

static void LCGuestTripleTapWriteLog(NSString *message) {
    @autoreleasepool {
        NSString *groupID = LCSharedUtils.appGroupID;
        NSURL *groupURL = [[NSFileManager defaultManager]
            containerURLForSecurityApplicationGroupIdentifier:groupID];
        if (!groupURL) return;
        NSURL *directory = [groupURL URLByAppendingPathComponent:@"Library/Logs" isDirectory:YES];
        NSError *error = nil;
        [[NSFileManager defaultManager] createDirectoryAtURL:directory
                                 withIntermediateDirectories:YES
                                                  attributes:nil
                                                       error:&error];
        if (error) return;
        NSURL *fileURL = [directory URLByAppendingPathComponent:@"LiveContainer-TripleTap-Guest.log"];
        NSString *line = [NSString stringWithFormat:@"%@ %@\n", NSDate.date, message ?: @"(empty)"];
        NSData *data = [line dataUsingEncoding:NSUTF8StringEncoding];
        if ([[NSFileManager defaultManager] fileExistsAtPath:fileURL.path]) {
            NSFileHandle *handle = [NSFileHandle fileHandleForWritingAtPath:fileURL.path];
            if (handle) {
                @try {
                    [handle seekToEndOfFile];
                    [handle writeData:data];
                    [handle closeFile];
                } @catch (__unused NSException *exception) {
                    [handle closeFile];
                }
            }
        } else {
            [data writeToURL:fileURL options:NSDataWritingAtomic error:nil];
        }
    }
}

static NSString * const LCGuestSwitcherRequestNotification =
    @"com.kamilovnazar3.livecontainer.switcher.request";

@interface LCGuestTripleTapRelay : NSObject <UIGestureRecognizerDelegate>
@property(nonatomic) NSHashTable<UIWindow *> *installedWindows;
+ (instancetype)shared;
- (void)start;
- (void)installInWindow:(UIWindow *)window;
@end

@interface UIWindow (LCGuestTripleTapRelay)
- (void)lc_guest_makeKeyAndVisible;
@end

@implementation LCGuestTripleTapRelay

+ (instancetype)shared {
    static LCGuestTripleTapRelay *relay;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        relay = [LCGuestTripleTapRelay new];
    });
    return relay;
}

- (instancetype)init {
    self = [super init];
    if (self) {
        _installedWindows = [NSHashTable weakObjectsHashTable];
    }
    return self;
}

- (void)start {
    LCGuestTripleTapWriteLog([NSString stringWithFormat:@"relay start invoked; mainThread=%d", NSThread.isMainThread]);
    // LiveProcess is an App Extension: never use UIApplication.sharedApplication.
    // The guest executable is loaded after this method, so hook both the UIKit
    // visibility notification and UIWindow's makeKeyAndVisible entry point.
    static dispatch_once_t hookOnce;
    dispatch_once(&hookOnce, ^{
        Method original = class_getInstanceMethod(UIWindow.class, @selector(makeKeyAndVisible));
        Method hooked = class_getInstanceMethod(UIWindow.class, @selector(lc_guest_makeKeyAndVisible));
        if (original && hooked) method_exchangeImplementations(original, hooked);
    });

    [NSNotificationCenter.defaultCenter
        addObserver:self
           selector:@selector(windowBecameVisible:)
               name:UIWindowDidBecomeVisibleNotification
             object:nil];
    NSLog(@"[LCTripleTap] guest relay started pid=%d", getpid());
    LCGuestTripleTapWriteLog([NSString stringWithFormat:@"relay started; pid=%d", getpid()]);
    CFNotificationCenterPostNotification(
        CFNotificationCenterGetDarwinNotifyCenter(),
        CFSTR("com.kamilovnazar3.livecontainer.tripleTap.relayStarted"),
        NULL, NULL, true);
}

- (void)windowBecameVisible:(NSNotification *)notification {
    if ([notification.object isKindOfClass:UIWindow.class]) {
        UIWindow *window = (UIWindow *)notification.object;
        LCGuestTripleTapWriteLog([NSString stringWithFormat:@"window became visible; window=%p hidden=%d", window, window.hidden]);
        dispatch_async(dispatch_get_main_queue(), ^{
            [self installInWindow:window];
        });
    }
}

- (void)installInWindow:(UIWindow *)window {
    if (!window || [self.installedWindows containsObject:window]) return;
    [self.installedWindows addObject:window];
    LCGuestTripleTapWriteLog([NSString stringWithFormat:@"installing recognizer; window=%p hidden=%d", window, window.hidden]);
    NSLog(@"[LCTripleTap] installed on guest window=%p hidden=%d", window, window.hidden);
    CFNotificationCenterPostNotification(
        CFNotificationCenterGetDarwinNotifyCenter(),
        CFSTR("com.kamilovnazar3.livecontainer.tripleTap.windowInstalled"),
        NULL, NULL, true);

    UITapGestureRecognizer *gesture =
        [[UITapGestureRecognizer alloc] initWithTarget:self
                                                action:@selector(threeFingerTap:)];
    gesture.numberOfTouchesRequired = 3;
    gesture.numberOfTapsRequired = 1;
    gesture.cancelsTouchesInView = NO;
    gesture.delaysTouchesBegan = NO;
    gesture.delaysTouchesEnded = NO;
    gesture.delegate = self;
    window.multipleTouchEnabled = YES;
    [window addGestureRecognizer:gesture];
}

- (void)threeFingerTap:(UITapGestureRecognizer *)gesture {
    if (gesture.state != UIGestureRecognizerStateRecognized) return;
    LCGuestTripleTapWriteLog([NSString stringWithFormat:@"three-finger gesture recognized; pid=%d", getpid()]);
    NSLog(@"[LCTripleTap] three-finger gesture recognized pid=%d", getpid());
    CFNotificationCenterPostNotification(
        CFNotificationCenterGetDarwinNotifyCenter(),
        CFSTR("com.kamilovnazar3.livecontainer.tripleTap.gestureRecognized"),
        NULL, NULL, true);
    CFNotificationCenterPostNotification(
        CFNotificationCenterGetDarwinNotifyCenter(),
        (__bridge CFStringRef)LCGuestSwitcherRequestNotification,
        NULL, NULL, true);
}

- (BOOL)gestureRecognizer:(UIGestureRecognizer *)gesture
    shouldRecognizeSimultaneouslyWithGestureRecognizer:(UIGestureRecognizer *)other {
    return YES;
}

@end

@implementation UIWindow (LCGuestTripleTapRelay)
- (void)lc_guest_makeKeyAndVisible {
    [self lc_guest_makeKeyAndVisible];
    [[LCGuestTripleTapRelay shared] installInWindow:self];
}
@end
'''

marker = '#import "../LiveContainer/LCSharedUtils.h"'
if live_source.count(marker) != 1:
    raise SystemExit("Guest relay import point: expected exactly one match.")
live_source = live_source.replace(marker, marker + "\n\n" + guest_relay, 1)

main_marker = '''    NSDictionary *appInfo = LivePlugInHandler.retrievedAppInfo;

    configError = LCRunGuestExtension(appInfo, argc, argv, envp, apple);'''
main_replacement = '''    NSDictionary *appInfo = LivePlugInHandler.retrievedAppInfo;

    // Install inside the actual guest process: its UIWindow receives the
    // three-finger touch sequence. The Darwin notification relays the request
    // to the single host-side switcher without presenting a second UI here.
    [[LCGuestTripleTapRelay shared] start];

    configError = LCRunGuestExtension(appInfo, argc, argv, envp, apple);'''
if live_source.count(main_marker) != 1:
    raise SystemExit("Guest relay startup point: expected exactly one match.")
live_source = live_source.replace(main_marker, main_replacement, 1)
live_process.write_text(live_source)
print("Installed guest-process three-finger gesture relay")

# The host-side remote UIView recognizers are deliberately disabled. Touches
# are observed in LiveProcess and relayed to this one host-side presentation.
replace_once(
    """    private var isObservingLifecycle = false
    private let tripleTapWindows = NSHashTable<UIWindow>.weakObjects()
    private let tripleTapViews = NSHashTable<UIView>.weakObjects()
""",
    """    private var isObservingLifecycle = false
    private var isObservingGuestSwitcherRequest = false
""",
    "replace unreliable host-side touch recognizers with guest relay"
)

replace_once(
    """        if !isObservingLifecycle {
            isObservingLifecycle = true
""",
    """        if !isObservingGuestSwitcherRequest {
            isObservingGuestSwitcherRequest = true
            LCTripleTapFileLogger.append("Host: switcher listener started")
            LCTripleTapFileLogger.importGuestLog()

            for eventName in [
                "com.kamilovnazar3.livecontainer.tripleTap.relayStarted",
                "com.kamilovnazar3.livecontainer.tripleTap.windowInstalled",
                "com.kamilovnazar3.livecontainer.tripleTap.gestureRecognized"
            ] {
                CFNotificationCenterAddObserver(
                    CFNotificationCenterGetDarwinNotifyCenter(),
                    Unmanaged.passUnretained(self).toOpaque(),
                    { _, _, name, _, _ in
                        let event = name.map { String(describing: $0) } ?? "unknown"
                        DispatchQueue.main.async {
                            LCTripleTapFileLogger.append("Guest: \(event)")
                        }
                    },
                    eventName as CFString,
                    nil,
                    .deliverImmediately
                )
            }

            CFNotificationCenterAddObserver(
                CFNotificationCenterGetDarwinNotifyCenter(),
                Unmanaged.passUnretained(self).toOpaque(),
                { _, _, _, _, _ in
                    NSLog("[LCTripleTap] host received guest switcher request")
                    DispatchQueue.main.async {
                        LCTripleTapFileLogger.append("Host: received switcher request")
                        let manager = MultitaskDockManager.shared
                        guard manager.isDockEnabled(), !manager.apps.isEmpty else {
                            NSLog("[LCTripleTap] host ignored request: multitasking disabled or no running apps")
                            LCTripleTapFileLogger.append("Host: ignored request, no running apps")
                            return
                        }
                        LCTripleTapFileLogger.append("Host: opening existing app switcher")
                        manager.showAppSwitcher()
                    }
                },
                "com.kamilovnazar3.livecontainer.switcher.request" as CFString,
                nil,
                .deliverImmediately
            )
        }

        if !isObservingLifecycle {
            isObservingLifecycle = true
""",
    "listen for guest-process three-finger requests in the host"
)

replace_once(
    """    private func installThreeFingerGesture(in scene: UIWindowScene) {
        guard MultitaskDockManager.shared.isDockEnabled() else { return }
        for app in apps {
            if let appView = app.view {
                installThreeFingerGesture(on: appView)
            }
        }
        for window in scene.windows where window !== overlayWindow && !window.isHidden {
            guard !tripleTapWindows.contains(window) else { continue }
            let tap = UITapGestureRecognizer(target: self, action: #selector(openSwitcher))
            tap.numberOfTouchesRequired = 3
            tap.numberOfTapsRequired = 1
            tap.cancelsTouchesInView = false
            tap.delaysTouchesBegan = false
            tap.delegate = self
            window.isMultipleTouchEnabled = true
            window.addGestureRecognizer(tap)
            tripleTapWindows.add(window)
        }
    }

    func installThreeFingerGesture(on view: UIView) {
        guard MultitaskDockManager.shared.isDockEnabled(),
              !tripleTapViews.contains(view) else { return }
        view.isMultipleTouchEnabled = true
        let tap = UITapGestureRecognizer(target: self, action: #selector(openSwitcher))
        tap.numberOfTouchesRequired = 3
        tap.numberOfTapsRequired = 1
        tap.cancelsTouchesInView = false
        tap.delaysTouchesBegan = false
        tap.delegate = self
        view.addGestureRecognizer(tap)
        tripleTapViews.add(view)
    }
""",
    """    private func installThreeFingerGesture(in scene: UIWindowScene) {
        // Gesture recognition lives in LiveProcess, where the guest UIWindow
        // receives the real touch stream. This host method is intentionally empty.
    }

    func installThreeFingerGesture(on view: UIView) {
        // Kept as a compatibility no-op for existing app registration call sites.
    }
""",
    "remove duplicate host-side recognizer installation"
)



# Avoid Objective-C class initialization and Swift static-property dispatch_once
# in the relaunch path. The old @objcMembers NSObject class had lazily initialized
# static Set/NSLock storage; crashes show recursive dispatch_once while resolving
# its metaclass. Keep the behavior in plain module-level functions with no
# static stored state, and bridge the Objective-C caller through a C ABI thunk.
relaunch_swift = root / "LiveContainerSwiftUI/MultitaskSupport/MultitaskAppWindow.swift"
relaunch_objc = root / "LiveContainerSwiftUI/MultitaskSupport/DecoratedAppSceneViewController.m"

swift_source = relaunch_swift.read_text()
old_swift_call = "MultitaskRelaunchManager.scheduleRelaunchIfNeeded(bundleId: appInfo.bundleId, dataUUID: appInfo.dataUUID, isManualTermination: false)"
if swift_source.count(old_swift_call) != 1:
    raise SystemExit(f"Swift relaunch call: expected exactly one occurrence, found {swift_source.count(old_swift_call)}")
swift_source = swift_source.replace(
    old_swift_call,
    "scheduleMultitaskRelaunch(bundleId: appInfo.bundleId, dataUUID: appInfo.dataUUID, isManualTermination: false)",
    1
)

start_token = "@objcMembers\nclass MultitaskRelaunchManager: NSObject {"
if swift_source.count(start_token) != 1:
    raise SystemExit("Expected original MultitaskRelaunchManager class exactly once")
start = swift_source.index(start_token)
# Replace through the end of the manager class; it is the final declaration in this source file.
replacement = r'''private func scheduleMultitaskRelaunch(bundleId: String, dataUUID: String, isManualTermination: Bool) {
    let defaults = LCUtils.appGroupUserDefault
    let multitaskMode = MultitaskMode(rawValue: defaults.integer(forKey: "LCMultitaskMode")) ?? .virtualWindow
    guard defaults.bool(forKey: "LCSkipTerminatedScreen"),
          defaults.bool(forKey: "LCRestartTerminatedApp"),
          multitaskMode == .virtualWindow,
          !isManualTermination else { return }

    // UserDefaults supplies process-shared deduplication without Swift static
    // storage (and therefore without a new dispatch_once token).
    let pendingKey = "Nexora.MultitaskRelaunchPending.\\(bundleId)#\\(dataUUID)"
    let now = Date().timeIntervalSince1970
    let previous = defaults.object(forKey: pendingKey) as? Double ?? 0
    guard now - previous > 10 else { return }
    defaults.set(now, forKey: pendingKey)

    Task {
        defer {
            if defaults.double(forKey: pendingKey) == now {
                defaults.removeObject(forKey: pendingKey)
            }
        }
        try? await Task.sleep(nanoseconds: 500_000_000)
        await relaunchMultitaskApp(bundleId: bundleId, dataUUID: dataUUID)
    }
}

private func relaunchMultitaskApp(bundleId: String, dataUUID: String) async {
    guard let appModel = await MainActor.run(body: { lookupMultitaskAppModel(bundleId: bundleId) }),
          appModel.appInfo.lastLaunched.distance(to: .now) > 2
    else {
        return
    }

    do {
        try await appModel.runApp(multitask: true, containerFolderName: dataUUID)
    } catch {
        print("Failed to restart \(bundleId): \(error)")
    }
}

@MainActor
private func lookupMultitaskAppModel(bundleId: String) -> LCAppModel? {
    let sharedModel = DataManager.shared.model
    if let app = sharedModel.apps.first(where: { $0.appInfo.relativeBundlePath == bundleId }) {
        return app
    }
    return sharedModel.hiddenApps.first(where: { $0.appInfo.relativeBundlePath == bundleId })
}

@_cdecl("LCScheduleMultitaskRelaunch")
public func lc_scheduleMultitaskRelaunch(
    _ bundleId: UnsafePointer<CChar>?,
    _ dataUUID: UnsafePointer<CChar>?,
    _ isManualTermination: Int32
) {
    guard let bundleId, let dataUUID else { return }
    scheduleMultitaskRelaunch(
        bundleId: String(cString: bundleId),
        dataUUID: String(cString: dataUUID),
        isManualTermination: isManualTermination != 0
    )
}
'''
swift_source = swift_source[:start] + replacement
relaunch_swift.write_text(swift_source)
print("Patched relaunch manager to stateless Swift functions + C ABI bridge")

objc_source = relaunch_objc.read_text()
old_objc_call = "[MultitaskRelaunchManager scheduleRelaunchIfNeededWithBundleId:self.appSceneVC.bundleId dataUUID:self.dataUUID isManualTermination:isManual];"
if objc_source.count(old_objc_call) != 1:
    raise SystemExit(f"Objective-C relaunch call: expected exactly one occurrence, found {objc_source.count(old_objc_call)}")
objc_source = objc_source.replace(
    old_objc_call,
    "LCScheduleMultitaskRelaunch(self.appSceneVC.bundleId.UTF8String, self.dataUUID.UTF8String, isManual ? 1 : 0);",
    1
)
import_marker = '#import "utils.h"'
if objc_source.count(import_marker) != 1:
    raise SystemExit("Objective-C import insertion point not unique")
objc_source = objc_source.replace(
    import_marker,
    import_marker + '\n\n#include <stdint.h>\nextern void LCScheduleMultitaskRelaunch(const char *bundleId, const char *dataUUID, int32_t isManualTermination);',
    1
)
relaunch_objc.write_text(objc_source)
print("Patched Objective-C relaunch caller to use C ABI bridge")

print("Three-finger input now routes guest UIWindow → Darwin relay → existing host switcher.")
