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
            guard let window = self.keyWindow else { return }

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

            guard let controller = self.switcherHostingController else { return }
            controller.view.frame = window.bounds
            if controller.view.superview !== window {
                controller.view.removeFromSuperview()
                window.addSubview(controller.view)
            }
            controller.view.layer.zPosition = CGFloat.greatestFiniteMagnitude
        }
    }

    @objc public func dismissAppSwitcher() {
        DispatchQueue.main.async {
            self.switcherHostingController?.view.removeFromSuperview()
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
              let controller = view._viewDelegate() as? NSObject else {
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
            self.switcherHostingController?.view.removeFromSuperview()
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

    private func dismissAppSwitcher(restorePrevious: Bool) {
        DispatchQueue.main.async {
            let previousUUID = self.switcherPreviousAppUUID
            self.switcherPreviousAppUUID = nil
            self.switcherHostingController?.view.removeFromSuperview()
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

dock.write_text(dock.read_text() + r'''

// MARK: - In-container iOS-style app switcher

@available(iOS 16.0, *)
private struct MultitaskAppSwitcherView: View {
    @EnvironmentObject private var dockManager: MultitaskDockManager

    var body: some View {
        ZStack {
            Color.black.opacity(0.62)
                .ignoresSafeArea()

            VStack(spacing: 18) {
                HStack {
                    Text("Recent Apps")
                        .font(.system(size: 26, weight: .bold))
                        .foregroundStyle(.white)
                    Spacer()
                    Button {
                        dockManager.dismissAppSwitcher()
                    } label: {
                        Image(systemName: "xmark")
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(.white)
                            .frame(width: 38, height: 38)
                            .background(.white.opacity(0.16), in: Circle())
                    }
                }
                .padding(.horizontal, 22)
                .padding(.top, 12)

                if dockManager.apps.isEmpty {
                    Spacer()
                    Text("No running apps")
                        .foregroundStyle(.white.opacity(0.8))
                    Spacer()
                } else {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 18) {
                            ForEach(Array(dockManager.apps.reversed())) { app in
                                MultitaskSwitcherCard(app: app)
                            }
                        }
                        .padding(.horizontal, 24)
                        .padding(.vertical, 12)
                    }
                }

                Text("Swipe up to close an app · Tap a card to return")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(.white.opacity(0.72))
                    .padding(.bottom, 14)
            }
            .padding(.top, 8)
        }
        .ignoresSafeArea()
    }
}

@available(iOS 16.0, *)
private struct MultitaskSwitcherCard: View {
    let app: DockAppModel
    @EnvironmentObject private var dockManager: MultitaskDockManager
    @State private var verticalOffset: CGFloat = 0
    @State private var isClosing = false

    var body: some View {
        VStack(spacing: 0) {
            ZStack(alignment: .topTrailing) {
                Group {
                    if let preview = dockManager.switcherPreviews[app.appUUID] {
                        SwitcherSnapshotView(snapshot: preview)
                    } else {
                        ZStack {
                            RoundedRectangle(cornerRadius: 18)
                                .fill(Color(uiColor: .secondarySystemBackground))
                            Image(systemName: "app.fill")
                                .font(.system(size: 54))
                                .foregroundStyle(.secondary)
                        }
                    }
                }
                .frame(height: 340)
                .frame(maxWidth: .infinity)
                .clipped()
                .contentShape(Rectangle())
                .onTapGesture {
                    guard !isClosing else { return }
                    dockManager.switchToAppFromSwitcher(app.appUUID)
                }

                Button {
                    closeApp()
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.system(size: 27))
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(.white, .black.opacity(0.48))
                        .padding(10)
                }
                .accessibilityLabel("Close app")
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
        .frame(width: 258, height: 398)
        .background(.regularMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 22))
        .overlay(
            RoundedRectangle(cornerRadius: 22)
                .stroke(.white.opacity(0.18), lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.35), radius: 18, x: 0, y: 9)
        .offset(y: verticalOffset)
        .scaleEffect(isClosing ? 0.82 : 1)
        .opacity(isClosing ? 0 : 1)
        .contentShape(RoundedRectangle(cornerRadius: 22))
        .simultaneousGesture(
            DragGesture(minimumDistance: 12)
                .onChanged { value in
                    guard abs(value.translation.height) > abs(value.translation.width) else { return }
                    verticalOffset = min(0, value.translation.height)
                }
                .onEnded { value in
                    if value.translation.height < -90 {
                        closeApp()
                    } else {
                        withAnimation(.spring(response: 0.28, dampingFraction: 0.78)) {
                            verticalOffset = 0
                        }
                    }
                }
        )
    }

    private func closeApp() {
        guard !isClosing else { return }
        withAnimation(.easeIn(duration: 0.2)) {
            isClosing = true
            verticalOffset = -460
        }
        let uuid = app.appUUID
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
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
