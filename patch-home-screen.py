#!/usr/bin/env python3
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-home-screen.py <LiveContainer source directory>")
root = Path(sys.argv[1]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    source = path.read_text()
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {path}")
    path.write_text(source.replace(old, new, 1))
    print(f"Patched {label}: {path.relative_to(root)}")


shared = root / "LiveContainerSwiftUI/Utilities/Shared.swift"
replace_once(
    shared,
    """public enum LCTabIdentifier: Hashable {
    case sources
    case apps
    case tweaks
    case settings
}""",
    """public enum LCTabIdentifier: Hashable {
    case home
    case apps
    case tweaks
    case settings
    case install
    case sources
}""",
    "home and install tab identifiers"
)
replace_once(
    shared,
    "@Published var selectedTab: LCTabIdentifier = .apps",
    "@Published var selectedTab: LCTabIdentifier = .home",
    "open the Home Screen on launch"
)

tabs = root / "LiveContainerSwiftUI/Views/LCTabView.swift"
replace_once(
    tabs,
    """import Foundation
import SwiftUI""",
    """import Foundation
import SwiftUI
import UIKit
import UniformTypeIdentifiers""",
    "home screen drag-and-drop imports"
)

replace_once(
    tabs,
    '    @State var errorInfo = ""',
    '    @State var errorInfo = ""\n    @State private var showInstallActions = false',
    "bottom install action dialog state"
)
replace_once(
    tabs,
    """        TabView(selection: $sharedModel.selectedTab) {
            if DataManager.shared.model.multiLCStatus != 2 {
                LCSourcesView()
                    .tabItem {
                        Label("lc.tabView.sources".loc, systemImage: "books.vertical")
                    }
                    .tag(LCTabIdentifier.sources)
            }
            LCAppListView()
                .tabItem {
                    Label("lc.tabView.apps".loc, systemImage: "square.stack.3d.up.fill")
                }
                .tag(LCTabIdentifier.apps)
            if DataManager.shared.model.multiLCStatus != 2 {
                LCTweaksView()
                    .tabItem{
                        Label("lc.tabView.tweaks".loc, systemImage: "wrench.and.screwdriver")
                    }
                    .tag(LCTabIdentifier.tweaks)
            }
            
            LCSettingsView()
                .tabItem {
                    Label("lc.tabView.settings".loc, systemImage: "gearshape.fill")
                }
                .tag(LCTabIdentifier.settings)
        }""",
    """        TabView(selection: $sharedModel.selectedTab) {
            LCHomeScreenView()
                .tabItem { Image(systemName: "house.fill") }
                .tag(LCTabIdentifier.home)

            LCAppListView()
                .tabItem { Image(systemName: "square.grid.2x2.fill") }
                .tag(LCTabIdentifier.apps)

            if DataManager.shared.model.multiLCStatus != 2 {
                LCTweaksView()
                    .tabItem { Image(systemName: "wrench.and.screwdriver.fill") }
                    .tag(LCTabIdentifier.tweaks)
            }

            LCSettingsView()
                .tabItem { Image(systemName: "gearshape.fill") }
                .tag(LCTabIdentifier.settings)

            if DataManager.shared.model.multiLCStatus != 2 {
                Color.clear
                    .tabItem { Image(systemName: "plus.app.fill") }
                    .tag(LCTabIdentifier.install)
            }

            if DataManager.shared.model.multiLCStatus != 2 {
                LCSourcesView()
                    .tabItem { Image(systemName: "books.vertical.fill") }
                    .tag(LCTabIdentifier.sources)
            }
        }
        // Do not eagerly construct MultitaskDockManager while the root SwiftUI
        // hierarchy is still being installed. Its initializer attaches UIKit
        // views to the active key window and assumes the window hierarchy exists.
        // It is created lazily by the existing guest-app/multitasking path instead.
        .onChange(of: sharedModel.selectedTab) { selectedTab in
            guard selectedTab == .install else { return }
            sharedModel.selectedTab = .apps
            showInstallActions = true
        }
        .confirmationDialog("Install App", isPresented: $showInstallActions, titleVisibility: .visible) {
            Button("Install IPA") {
                NotificationCenter.default.post(name: NSNotification.InstallAppNotification, object: nil)
            }
            Button("Install from URL") {
                NotificationCenter.default.post(name: NSNotification.InstallAppNotification, object: "url")
            }
            Button("Open Link") {
                NotificationCenter.default.post(name: NSNotification.InstallAppNotification, object: "web")
            }
            Button("Help") {
                NotificationCenter.default.post(name: NSNotification.InstallAppNotification, object: "help")
            }
            Button("Cancel", role: .cancel) {}
        }""",
    "iPhone-style icon-only tab bar and bottom install action"
)

# The install action now lives in the bottom tab bar, not in the app-list navigation bar.
app_list = root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
replace_once(
    app_list,
    """                ToolbarItem(placement: .topBarLeading) {
                    if sharedModel.multiLCStatus != 2 {
                        if !installprogressVisible {
                            Menu {
                                
                                Button("lc.appList.installFromIpa".loc, systemImage: "doc.badge.plus", action: {
                                    choosingIPA = true
                                })
                                Button("lc.appList.installFromUrl".loc, systemImage: "link.badge.plus", action: {
                                    Task{ await startInstallFromUrl() }
                                })
                            } label: {
                                Label("add", systemImage: "plus")
                            }
                            
                        } else {
                            ProgressView().progressViewStyle(.circular).padding(.horizontal, 8)
                        }
                    }
                }
""",
    "",
    "remove the upper install plus menu"
)
replace_once(
    app_list,
    """                ToolbarItem(placement: .topBarTrailing) {
                    Button("lc.appList.openLink".loc, systemImage: "link", action: {
                        Task { await onOpenWebViewTapped() }
                    })
                }
""",
    "",
    "remove the upper link/paperclip button"
)
replace_once(
    app_list,
    """        .onReceive(NotificationCenter.default.publisher(for: NSNotification.InstallAppNotification)) { obj in
            if let obj2 = obj.object as? [String: Any], let installUrl = obj2["url"] as? URL {
                Task { await installFromUrl(urlStr: installUrl.absoluteString) }
            }
        }""",
    """        .onReceive(NotificationCenter.default.publisher(for: NSNotification.InstallAppNotification)) { obj in
            if let obj2 = obj.object as? [String: Any], let installUrl = obj2["url"] as? URL {
                Task { await installFromUrl(urlStr: installUrl.absoluteString) }
            } else if let action = obj.object as? String, action == "url" {
                Task { await startInstallFromUrl() }
            } else if let action = obj.object as? String, action == "web" {
                Task { await onOpenWebViewTapped() }
            } else if let action = obj.object as? String, action == "help" {
                helpPresent = true
            } else {
                choosingIPA = true
            }
        }""",
    "route bottom install action to the existing IPA picker"
)

# Add a paged Home Screen. App order is stored by stable app identifier, independently of list sorting.
tabs.write_text(tabs.read_text() + r"""

private struct LCHomeScreenView: View {
    @EnvironmentObject private var sharedModel: SharedModel
    @AppStorage("LCHomeScreenPages", store: LCUtils.appGroupUserDefault) private var pagesRaw = ""
    @AppStorage("darkModeIcon", store: LCUtils.appGroupUserDefault) private var darkModeIcon = false
    @State private var selectedPage = 0
    @State private var draggedAppID: String?
    @State private var launchError = ""

    private let columns = Array(repeating: GridItem(.flexible(), spacing: 14), count: 4)
    private let maximumIconsPerPage = 24

    private var allApps: [LCAppModel] {
        sharedModel.apps
    }

    private var storedPages: [[String]] {
        guard !pagesRaw.isEmpty else { return [[]] }
        let pages = pagesRaw.split(separator: ";", omittingEmptySubsequences: false)
            .map { page in page.split(separator: ",").map(String.init) }
        return pages.isEmpty ? [[]] : pages
    }

    private func uniqueID(for app: LCAppModel) -> String? {
        guard let bundleID = app.appInfo.bundleIdentifier(),
              let relativePath = app.appInfo.relativeBundlePath else { return nil }
        let scope = app.appInfo.isShared ? "shared" : "local"
        return "\(scope):\(bundleID):\(relativePath)"
    }

    private var appByID: [String: LCAppModel] {
        // App metadata can temporarily contain duplicate entries while local/shared
        // app discovery is being refreshed. Dictionary(uniqueKeysWithValues:) traps
        // on duplicates and would terminate the host during the first SwiftUI render.
        var result: [String: LCAppModel] = [:]
        for app in allApps {
            guard let id = uniqueID(for: app), result[id] == nil else { continue }
            result[id] = app
        }
        return result
    }

    private var installedAppIDs: [String] {
        allApps.compactMap { uniqueID(for: $0) }
    }

    private var pageCount: Int { max(storedPages.count, 1) }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            VStack(spacing: 12) {
                TabView(selection: $selectedPage) {
                    ForEach(0..<pageCount, id: \.self) { pageIndex in
                        LazyVGrid(columns: columns, alignment: .center, spacing: 19) {
                            ForEach(storedPages[pageIndex], id: \.self) { appID in
                                if let app = appByID[appID] {
                                    appTile(app, appID: appID, pageIndex: pageIndex)
                                }
                            }
                        }
                        .padding(.horizontal, 16)
                        .padding(.top, 52)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                        .contentShape(Rectangle())
                        .onDrop(of: [.text], isTargeted: nil) { _ in
                            moveDraggedApp(to: pageIndex, before: nil)
                        }
                        .tag(pageIndex)
                    }
                }
                .tabViewStyle(.page(indexDisplayMode: .never))

                HStack(spacing: 14) {
                    HStack(spacing: 7) {
                        ForEach(0..<pageCount, id: \.self) { index in
                            Circle()
                                .fill(index == selectedPage ? Color.white : Color.white.opacity(0.35))
                                .frame(width: 6, height: 6)
                                .padding(6)
                                .contentShape(Rectangle())
                                .onTapGesture { selectedPage = index }
                                .onDrop(of: [.text], isTargeted: nil) { _ in
                                    moveDraggedApp(to: index, before: nil)
                                }
                        }
                    }

                    Button {
                        addPage()
                    } label: {
                        Image(systemName: "plus.circle.fill")
                            .font(.system(size: 19, weight: .medium))
                            .foregroundStyle(.white.opacity(0.85))
                    }
                    .accessibilityLabel("Add Home Screen page")
                    .onDrop(of: [.text], isTargeted: nil) { _ in
                        guard let draggedAppID else { return false }
                        var pages = storedPages
                        for index in pages.indices {
                            pages[index].removeAll { $0 == draggedAppID }
                        }
                        pages.append([draggedAppID])
                        save(pages)
                        selectedPage = pages.count - 1
                        self.draggedAppID = nil
                        return true
                    }
                }
                .padding(.bottom, 8)
            }
            .ignoresSafeArea(edges: .top)
        }
        .onAppear { synchronizeInstalledApps() }
        .onChange(of: installedAppIDs) { _ in synchronizeInstalledApps() }
        .onChange(of: pageCount) { count in
            selectedPage = min(selectedPage, max(count - 1, 0))
        }
        .alert("Unable to launch app", isPresented: Binding(
            get: { !launchError.isEmpty },
            set: { if !$0 { launchError = "" } }
        )) {
            Button("OK", role: .cancel) { launchError = "" }
        } message: {
            Text(launchError)
        }
    }

    private func appTile(_ app: LCAppModel, appID: String, pageIndex: Int) -> some View {
        LCHomeScreenAppTile(
            app: app,
            appID: appID,
            pageIndex: pageIndex,
            draggedAppID: $draggedAppID,
            darkModeIcon: darkModeIcon,
            iconRefresh: iconRefresh,
            onLaunch: launch,
            onDrop: { page, target in moveDraggedApp(to: page, before: target) }
        )
    }

    private func launch(_ app: LCAppModel) {
        Task {
            if app.uiIsLocked && !sharedModel.isHiddenAppUnlocked {
                do {
                    guard try await LCUtils.authenticateUser() else { return }
                } catch {
                    await MainActor.run { launchError = error.localizedDescription }
                    return
                }
            }
            do {
                try await app.runApp(multitask: nil)
            } catch {
                await MainActor.run { launchError = error.localizedDescription }
            }
        }
    }

    private func addPage() {
        var pages = storedPages
        pages.append([])
        save(pages)
        selectedPage = pages.count - 1
    }

    private func synchronizeInstalledApps() {
        let installedIDs = allApps.compactMap { uniqueID(for: $0) }
        let installed = Set(installedIDs)
        var pages = storedPages

        // Repair stale/duplicated IDs in persisted layouts before SwiftUI ForEach
        // receives them. Duplicate identities can confuse diffing and view updates.
        var seen = Set<String>()
        pages = pages.map { page in
            page.filter { id in
                installed.contains(id) && seen.insert(id).inserted
            }
        }

        var placed = seen
        for id in installedIDs where !placed.contains(id) {
            if let page = pages.indices.first(where: { pages[$0].count < maximumIconsPerPage }) {
                pages[page].append(id)
            } else {
                pages.append([id])
            }
            placed.insert(id)
        }
        if pages.isEmpty { pages = [[]] }
        save(pages)
    }

    private func moveDraggedApp(to destinationPage: Int, before targetID: String?) -> Bool {
        guard let draggedAppID else { return false }
        var pages = storedPages
        guard pages.indices.contains(destinationPage) else { return false }

        if targetID == draggedAppID {
            self.draggedAppID = nil
            return true
        }

        for index in pages.indices {
            pages[index].removeAll { $0 == draggedAppID }
        }

        let targetIndex: Int
        if let targetID, let index = pages[destinationPage].firstIndex(of: targetID) {
            targetIndex = index
        } else {
            // On a full page, insert before the final icon so that icon can flow
            // to the next page instead of pushing the dragged icon off this page.
            targetIndex = min(pages[destinationPage].count, maximumIconsPerPage - 1)
        }

        pages[destinationPage].insert(draggedAppID, at: targetIndex)

        var pageIndex = destinationPage
        while pages[pageIndex].count > maximumIconsPerPage {
            let overflow = pages[pageIndex].removeLast()
            if pageIndex + 1 >= pages.count {
                pages.append([])
            }
            pages[pageIndex + 1].insert(overflow, at: 0)
            pageIndex += 1
        }

        save(pages)
        selectedPage = destinationPage
        self.draggedAppID = nil
        return true
    }

    private func save(_ pages: [[String]]) {
        pagesRaw = pages.map { $0.joined(separator: ",") }.joined(separator: ";")
    }
}

private struct LCHomeScreenAppTile: View {
    @ObservedObject var app: LCAppModel
    let appID: String
    let pageIndex: Int
    @Binding var draggedAppID: String?
    let darkModeIcon: Bool
    let iconRefresh: Int
    let onLaunch: (LCAppModel) -> Void
    let onDrop: (Int, String?) -> Bool

    @ViewBuilder
    var body: some View {
        if !app.uiIsHidden {
            Button {
                onLaunch(app)
            } label: {
                VStack(spacing: 5) {
                    Image(uiImage: LCCustomAppIconStore.image(for: app.appInfo) ?? app.appInfo.iconIsDarkIcon(darkModeIcon) ?? UIImage())
                        .resizable()
                        .scaledToFit()
                        .frame(width: 58, height: 58)
                        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                        .id(iconRefresh)
                    Text(app.displayName)
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                        .frame(maxWidth: .infinity)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .onDrag {
                draggedAppID = appID
                return NSItemProvider(object: appID as NSString)
            }
            .onDrop(of: [.text], isTargeted: nil) { _ in
                onDrop(pageIndex, appID)
            }
        }
    }
}
""")


# Reuse custom icons in both the Home Screen and the app-list tiles.
banner = root / "LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppBannerView.swift"
replace_once(
    banner,
    """import Foundation
import UIKit""",
    """import Foundation
import UIKit

enum LCCustomAppIconStore {
    private static let cache = NSCache<NSString, UIImage>()

    private static func identity(for appInfo: LCAppInfo) -> String {
        let scope = appInfo.isShared ? "shared" : "local"
        let bundle = appInfo.bundleIdentifier() ?? "unknown"
        let path = appInfo.relativeBundlePath ?? "unknown"
        let raw = Data("\(scope)|\(bundle)|\(path)".utf8).base64EncodedString()
        return raw
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    private static func fileURL(for appInfo: LCAppInfo) -> URL {
        LCPath.lcGroupDocPath
            .appendingPathComponent("CustomAppIcons", isDirectory: true)
            .appendingPathComponent("\(identity(for: appInfo)).png")
    }

    static func image(for appInfo: LCAppInfo) -> UIImage? {
        let key = identity(for: appInfo) as NSString
        if let cached = cache.object(forKey: key) { return cached }
        guard let data = try? Data(contentsOf: fileURL(for: appInfo)),
              let image = UIImage(data: data) else { return nil }
        cache.setObject(image, forKey: key)
        return image
    }

    static func save(_ image: UIImage, for appInfo: LCAppInfo) {
        guard image.size.width > 0, image.size.height > 0 else { return }
        let target = CGSize(width: 256, height: 256)
        let scale = max(target.width / image.size.width, target.height / image.size.height)
        let scaledSize = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        let drawRect = CGRect(
            x: (target.width - scaledSize.width) / 2,
            y: (target.height - scaledSize.height) / 2,
            width: scaledSize.width,
            height: scaledSize.height
        )
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let renderer = UIGraphicsImageRenderer(size: target, format: format)
        let resized = renderer.image { _ in image.draw(in: drawRect) }
        guard let data = resized.pngData() else { return }
        let url = fileURL(for: appInfo)
        try? FileManager.default.createDirectory(
            at: url.deletingLastPathComponent(),
            withIntermediateDirectories: true
        )
        do {
            try data.write(to: url, options: .atomic)
            cache.setObject(resized, forKey: identity(for: appInfo) as NSString)
        } catch {
            return
        }
    }

    static func remove(for appInfo: LCAppInfo) {
        try? FileManager.default.removeItem(at: fileURL(for: appInfo))
        cache.removeObject(forKey: identity(for: appInfo) as NSString)
    }
}""",
    "persistent per-app custom icon storage"
)
replace_once(
    banner,
    "let icon = appInfo.iconIsDarkIcon(darkModeIcon) ?? UIImage()",
    "let icon = LCCustomAppIconStore.image(for: appInfo) ?? appInfo.iconIsDarkIcon(darkModeIcon) ?? UIImage()",
    "display custom icons in the app list"
)

controller = root / "LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppBannerViewController.swift"
replace_once(
    controller,
    "import UIKit",
    "import UIKit\nimport PhotosUI",
    "Photos picker support for custom app icons"
)
replace_once(
    controller,
    "final class LCAppBannerViewController: UIViewController, UIContextMenuInteractionDelegate, UIDocumentPickerDelegate, UIAdaptivePresentationControllerDelegate {",
    "final class LCAppBannerViewController: UIViewController, UIContextMenuInteractionDelegate, UIDocumentPickerDelegate, UIAdaptivePresentationControllerDelegate, PHPickerViewControllerDelegate {",
    "custom icon picker delegate"
)
replace_once(
    controller,
    """        var sectionChildren: [UIMenuElement] = []
        if !model.uiIsShared, model.uiSelectedContainer != nil {""",
    """        var sectionChildren: [UIMenuElement] = []
        sectionChildren.append(UIAction(
            title: "Change App Icon",
            image: UIImage(systemName: "photo")
        ) { [weak self] _ in
            self?.presentIconPicker()
        })
        if LCCustomAppIconStore.image(for: appInfo) != nil {
            sectionChildren.append(UIAction(
                title: "Reset App Icon",
                image: UIImage(systemName: "arrow.counterclockwise")
            ) { [weak self] _ in
                LCCustomAppIconStore.remove(for: appInfo)
                self?.refreshView()
                NotificationCenter.default.post(name: Notification.Name("LCCustomAppIconDidChange"), object: nil)
            })
        }
        if !model.uiIsShared, model.uiSelectedContainer != nil {""",
    "add change and reset icon actions to the long-press menu"
)
replace_once(
    controller,
    """    private func openSettings() {
        delegate.openNavigationView(view: AnyView(LCAppSettingsView(model: configuration.model)))
    }""",
    """    private func presentIconPicker() {
        var pickerConfiguration = PHPickerConfiguration()
        pickerConfiguration.filter = .images
        pickerConfiguration.selectionLimit = 1
        let picker = PHPickerViewController(configuration: pickerConfiguration)
        picker.delegate = self
        present(picker, animated: true)
    }

    func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
        picker.dismiss(animated: true)
        guard let provider = results.first?.itemProvider,
              provider.canLoadObject(ofClass: UIImage.self) else { return }
        let appInfo = configuration.model.appInfo
        provider.loadObject(ofClass: UIImage.self) { [weak self] object, _ in
            guard let image = object as? UIImage else { return }
            DispatchQueue.main.async {
                LCCustomAppIconStore.save(image, for: appInfo)
                self?.refreshView()
                NotificationCenter.default.post(name: Notification.Name("LCCustomAppIconDidChange"), object: nil)
            }
        }
    }

    private func openSettings() {
        delegate.openNavigationView(view: AnyView(LCAppSettingsView(model: configuration.model)))
    }""",
    "present photo picker and persist selected app icon"
)

replace_once(
    tabs,
    '    @State private var launchError = ""',
    """    @State private var launchError = ""
    @State private var iconRefresh = 0""",
    "refresh Home Screen when custom icons change"
)
replace_once(
    tabs,
    """        .onAppear { synchronizeInstalledApps() }
        .onChange(of: installedAppIDs) { _ in synchronizeInstalledApps() }""",
    """        .navigationBarHidden(true)
        .statusBarHidden(true)
        .onAppear {
            synchronizeInstalledApps()
            iconRefresh += 1
        }
        .onReceive(NotificationCenter.default.publisher(for: Notification.Name("LCCustomAppIconDidChange"))) { _ in
            iconRefresh += 1
        }
        .onChange(of: installedAppIDs) { _ in synchronizeInstalledApps() }""",
    "observe custom app icon changes on the Home Screen"
)
print("Home Screen pages, icon-only tabs, and bottom install action patched.")
