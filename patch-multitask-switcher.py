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

replace_objc_once(
    '_isMaximized = [NSUserDefaults.lcUserDefaults boolForKey:@"LCLaunchMultitaskMaximized"];',
    '_isMaximized = YES;',
    "force fullscreen app presentation"
)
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
        }
        installForActiveScene()
    }

    @objc private func sceneLifecycleChanged(_ notification: Notification) {
        installForActiveScene(preferredScene: notification.object as? UIWindowScene)
    }

    @objc private func applicationDidBecomeActive(_ notification: Notification) {
        installForActiveScene()
    }

    @objc private func deviceOrientationChanged(_ notification: Notification) {
        DispatchQueue.main.async {
            self.positionHandle()
            self.bringToFront()
        }
    }

    private func installForActiveScene(preferredScene: UIWindowScene? = nil) {
        DispatchQueue.main.async {
            let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
            let scene = preferredScene.flatMap { $0.activationState == .foregroundActive ? $0 : nil }
                ?? scenes.first(where: { $0.activationState == .foregroundActive })
            guard let scene else { return }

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
            window.windowLevel = .normal + 1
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
        MultitaskDockManager.shared.showAppSwitcher()
    }

    @objc private func handleSwipe(_ gesture: UIPanGestureRecognizer) {
        guard let window = overlayWindow else { return }
        let translation = gesture.translation(in: window)
        if gesture.state == .ended {
            if translation.x < -12 {
                openSwitcher()
            }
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
        let width: CGFloat = 4
        let height: CGFloat = 58
        let capsule = CGRect(
            x: rect.maxX - width - 2,
            y: rect.midY - height / 2,
            width: width,
            height: height
        )
        let path = UIBezierPath(roundedRect: capsule, cornerRadius: width / 2)
        UIColor.white.withAlphaComponent(0.78).setFill()
        path.fill()
    }
}
''')
