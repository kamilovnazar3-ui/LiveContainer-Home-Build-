#!/usr/bin/env python3
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-interface-enhancements.py <LiveContainer source directory>")
root = Path(sys.argv[1]).resolve()

def replace_once(path: Path, old: str, new: str, label: str) -> None:
    text = path.read_text()
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching source block, found {count} in {path}")
    path.write_text(text.replace(old, new, 1))
    print(f"Patched {label}: {path.relative_to(root)}")

# Move page controls out of the long grid and anchor them just above the bottom tab bar.
app_list = root / "LiveContainerSwiftUI/Views/AppList/LCAppListView.swift"
replace_once(
    app_list,
    r'''                        if homePage == homePageCount - 1 {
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
                                ForEach(0..<homePageCount, id: \.self) { page in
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
                        }''',
    "",
    "remove page controls from grid flow"
)
replace_once(
    app_list,
    '''            .coordinateSpace(name: "scroll")
            .onAppear {
                if !didAppear {
                    onAppear()
                }
            }''',
    '''            .coordinateSpace(name: "scroll")
            .overlay(alignment: .bottom) {
                if !filteredApps.isEmpty {
                    VStack(spacing: 1) {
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
                                    .frame(height: 28)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }

                        if homePageCount > 1 {
                            HStack(spacing: 7) {
                                ForEach(0..<homePageCount, id: \.self) { page in
                                    Capsule()
                                        .fill(page == homePage ? Color.primary.opacity(0.9) : Color.secondary.opacity(0.35))
                                        .frame(width: page == homePage ? 16 : 6, height: 6)
                                        .contentShape(Rectangle().size(width: 20, height: 20))
                                        .onTapGesture {
                                            withAnimation(.easeInOut(duration: 0.20)) {
                                                homePage = page
                                            }
                                        }
                                }
                            }
                            .frame(maxWidth: .infinity)
                            .frame(height: 22)
                        }
                    }
                    .padding(.horizontal, 12)
                    .padding(.bottom, 5)
                    .background {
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
                    }
                    .zIndex(20)
                }
            }
            .onAppear {
                if !didAppear {
                    onAppear()
                }
            }''',
    "pin Add Page and page indicators above the bottom dock"
)

# Persistent home wallpaper loaded behind the app grid.
(root / "LiveContainerSwiftUI/Utilities/LCInterfaceWallpaperBackground.swift").write_text(r'''import SwiftUI
import UIKit

struct LCInterfaceWallpaperBackground: View {
    @AppStorage("LCWallpaperEnabled", store: LCUtils.appGroupUserDefault) private var enabled = false
    @AppStorage("LCWallpaperRevision", store: LCUtils.appGroupUserDefault) private var revision = 0
    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var theme = "system"

    private var wallpaperURL: URL {
        LCPath.docPath.appendingPathComponent("LCInterfaceWallpaper.jpg")
    }

    var body: some View {
        GeometryReader { geometry in
            Group {
                if theme == "amoled" {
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
                }
            }
        }
        .ignoresSafeArea()
        .accessibilityHidden(true)
        .id(revision)
    }
}
''')
print("Created LiveContainerSwiftUI/Utilities/LCInterfaceWallpaperBackground.swift")

# Ask UIKit for the highest ProMotion range the current screen supports.
(root / "LiveContainerSwiftUI/Utilities/LCDisplayPreferences.swift").write_text(r'''import SwiftUI
import UIKit
import QuartzCore

struct LCHideScrollContentBackgroundCompatibility: ViewModifier {
    @ViewBuilder
    func body(content: Content) -> some View {
        if #available(iOS 16.0, *) {
            content.scrollContentBackground(.hidden)
        } else {
            content
        }
    }
}

struct LCTabBarBackgroundCompatibility: ViewModifier {
    let isAMOLED: Bool

    @ViewBuilder
    func body(content: Content) -> some View {
        if #available(iOS 16.0, *) {
            content
                .toolbarBackground(isAMOLED ? Color.black : Color.clear, for: .tabBar)
                .toolbarBackground(isAMOLED ? Visibility.visible : Visibility.automatic, for: .tabBar)
        } else {
            content
        }
    }
}

struct LCHighRefreshRateBridge: UIViewControllerRepresentable {
    let enabled: Bool

    func makeUIViewController(context: Context) -> Controller {
        let controller = Controller()
        controller.enabled = enabled
        return controller
    }

    func updateUIViewController(_ controller: Controller, context: Context) {
        controller.enabled = enabled
        controller.applyPreference()
    }

    final class Controller: UIViewController {
        var enabled = true

        override func viewDidAppear(_ animated: Bool) {
            super.viewDidAppear(animated)
            applyPreference()
        }

        func applyPreference() {
            DispatchQueue.main.async { [weak self] in
                guard let self,
                      let screen = self.view.window?.windowScene?.screen else { return }
                let deviceMaximum = Float(min(screen.maximumFramesPerSecond, 120))
                let requestedMaximum = self.enabled ? deviceMaximum : min(deviceMaximum, 60)
                let preferred = requestedMaximum
                let minimum = self.enabled && requestedMaximum >= 120 ? 80 : min(30, requestedMaximum)
                let range = CAFrameRateRange(minimum: minimum, maximum: requestedMaximum, preferred: preferred)

                var current: UIViewController? = self
                while let controller = current {
                    controller.preferredFrameRateRange = range
                    current = controller.parent
                }
                if let root = self.view.window?.rootViewController {
                    root.preferredFrameRateRange = range
                }
            }
        }
    }
}
''')
print("Created LiveContainerSwiftUI/Utilities/LCDisplayPreferences.swift")

# Extend the existing Appearance section from patch-switcher-polish.
settings = root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"
replace_once(
    settings,
    '''import UserNotifications''',
    '''import UserNotifications
import PhotosUI
import UIKit''',
    "import PhotosUI for the wallpaper picker"
)
replace_once(
    settings,
    '''    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system"''',
    '''    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system"
    @AppStorage("LCHighRefreshRate", store: LCUtils.appGroupUserDefault) private var highRefreshRate = true
    @AppStorage("LCWallpaperEnabled", store: LCUtils.appGroupUserDefault) private var wallpaperEnabled = false
    @AppStorage("LCWallpaperRevision", store: LCUtils.appGroupUserDefault) private var wallpaperRevision = 0
    @State private var wallpaperPickerPresented = false
    @State private var wallpaperError = ""
    @State private var wallpaperErrorShown = false''',
    "add stored display and wallpaper settings"
)
replace_once(
    settings,
    '''                        Text("Dark").tag("dark")
                    } label: {
                        Text("Appearance")
                    }
                    Toggle(isOn: $dynamicColors) {''',
    '''                        Text("Dark").tag("dark")
                        Text("AMOLED Black").tag("amoled")
                    } label: {
                        Text("Appearance")
                    }
                    Toggle(isOn: $highRefreshRate) {
                        Text("High refresh rate (up to 120 Hz)")
                    }
                    Text("Requests the highest refresh rate supported by the display. iOS may lower it for power, heat or app scheduling.")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    Button {
                        wallpaperPickerPresented = true
                    } label: {
                        Label("Choose wallpaper from Photos", systemImage: "photo")
                    }
                    if wallpaperEnabled {
                        Button("Remove wallpaper", role: .destructive) {
                            try? FileManager.default.removeItem(at: LCPath.docPath.appendingPathComponent("LCInterfaceWallpaper.jpg"))
                            wallpaperEnabled = false
                            wallpaperRevision += 1
                        }
                    }
                    Text("The selected image is used behind the app library.")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    Toggle(isOn: $dynamicColors) {''',
    "add AMOLED, 120 Hz and Photos wallpaper controls"
)

replace_once(
    settings,
    '''        }
        .navigationViewStyle(StackNavigationViewStyle())''',
    '''        }
        .sheet(isPresented: $wallpaperPickerPresented) {
            LCWallpaperPhotoPicker(isPresented: $wallpaperPickerPresented) { image in
                saveInterfaceWallpaper(image)
            }
        }
        .alert("Wallpaper", isPresented: $wallpaperErrorShown) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(wallpaperError)
        }
        .navigationViewStyle(StackNavigationViewStyle())''',
    "handle Photos selection and report wallpaper errors"
)
replace_once(
    settings,
    '''    func handleURL(url: URL) {''',
    '''    private func saveInterfaceWallpaper(_ image: UIImage) {
        do {
            let maxDimension: CGFloat = 3000
            let scale = min(1, maxDimension / max(image.size.width, image.size.height))
            let size = CGSize(width: max(1, image.size.width * scale), height: max(1, image.size.height * scale))
            let renderer = UIGraphicsImageRenderer(size: size)
            let resized = renderer.image { _ in image.draw(in: CGRect(origin: .zero, size: size)) }
            guard let jpeg = resized.jpegData(compressionQuality: 0.88) else {
                throw NSError(domain: "LCWallpaper", code: 2, userInfo: [NSLocalizedDescriptionKey: "The photo could not be encoded."])
            }

            try FileManager.default.createDirectory(at: LCPath.docPath, withIntermediateDirectories: true)
            try jpeg.write(to: LCPath.docPath.appendingPathComponent("LCInterfaceWallpaper.jpg"), options: .atomic)
            wallpaperEnabled = true
            wallpaperRevision += 1
        } catch {
            wallpaperError = error.localizedDescription
            wallpaperErrorShown = true
        }
    }

    func handleURL(url: URL) {''',
    "save and resize the selected wallpaper"
)

# PHPickerViewController exists on iOS 14+, so keep the wallpaper picker compatible with the project's iOS 15 minimum.
settings.write_text(settings.read_text() + r"""

private struct LCWallpaperPhotoPicker: UIViewControllerRepresentable {
    @Binding var isPresented: Bool
    let onImagePicked: (UIImage) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(parent: self)
    }

    func makeUIViewController(context: Context) -> PHPickerViewController {
        var configuration = PHPickerConfiguration(photoLibrary: .shared())
        configuration.filter = .images
        configuration.selectionLimit = 1
        let picker = PHPickerViewController(configuration: configuration)
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: PHPickerViewController, context: Context) {}

    final class Coordinator: NSObject, PHPickerViewControllerDelegate {
        private let parent: LCWallpaperPhotoPicker

        init(parent: LCWallpaperPhotoPicker) {
            self.parent = parent
        }

        func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
            guard let provider = results.first?.itemProvider,
                  provider.canLoadObject(ofClass: UIImage.self) else {
                parent.isPresented = false
                return
            }

            provider.loadObject(ofClass: UIImage.self) { [weak self] object, _ in
                DispatchQueue.main.async {
                    guard let self else { return }
                    if let image = object as? UIImage {
                        self.parent.onImagePicked(image)
                    }
                    self.parent.isPresented = false
                }
            }
        }
    }
}
""")

# The detached switcher has its own SwiftUI host, so synchronize its appearance too.
dock = root / "LiveContainerSwiftUI/MultitaskSupport/MultitaskDockView.swift"
replace_once(
    dock,
    '''let colorScheme: ColorScheme? = theme == "dark" ? .dark : (theme == "light" ? .light : nil)''',
    '''let colorScheme: ColorScheme? = (theme == "dark" || theme == "amoled") ? .dark : (theme == "light" ? .light : nil)''',
    "apply dark color scheme to the switcher in AMOLED mode"
)

# Blacken the actual UITabBar/Liquid Glass panel for AMOLED and install the refresh preference bridge.
tabs = root / "LiveContainerSwiftUI/Views/LCTabView.swift"
replace_once(
    tabs,
    '''import Foundation
import SwiftUI''',
    '''import Foundation
import SwiftUI
import UIKit''',
    "import UIKit for tab-bar appearance"
)
replace_once(
    tabs,
    '''    @StateObject var downloadHelper = DownloadHelper()''',
    '''    @StateObject var downloadHelper = DownloadHelper()
    @AppStorage("LCInterfaceTheme", store: LCUtils.appGroupUserDefault) private var interfaceTheme = "system"
    @AppStorage("LCHighRefreshRate", store: LCUtils.appGroupUserDefault) private var highRefreshRate = true''',
    "read AMOLED and refresh-rate preferences at the app shell"
)
replace_once(
    tabs,
    '''        }
        .downloadAlert(helper: downloadHelper)''',
    '''        }
        .background {
            if interfaceTheme == "amoled" { Color.black.ignoresSafeArea() }
        }
        .background {
            LCHighRefreshRateBridge(enabled: highRefreshRate)
                .frame(width: 0, height: 0)
        }
        .modifier(LCTabBarBackgroundCompatibility(isAMOLED: interfaceTheme == "amoled"))
        .onAppear { applyTabBarAppearance() }
        .onChange(of: interfaceTheme) { _ in applyTabBarAppearance() }
        .downloadAlert(helper: downloadHelper)''',
    "apply AMOLED tab-bar surface and high-refresh-rate preference"
)
replace_once(
    tabs,
    '''    func dispatchURL(url: URL) {''',
    '''    private func applyTabBarAppearance() {
        let amoled = interfaceTheme == "amoled"
        let tab = UITabBarAppearance()
        if amoled {
            tab.configureWithOpaqueBackground()
            tab.backgroundColor = .black
            tab.backgroundEffect = nil
            tab.shadowColor = .clear
            UITabBar.appearance().isTranslucent = false
            UITableView.appearance().backgroundColor = .black
            UITableViewCell.appearance().backgroundColor = .black
            UICollectionView.appearance().backgroundColor = .black
            UICollectionViewCell.appearance().backgroundColor = .black
            UIScrollView.appearance().backgroundColor = .black
        } else {
            tab.configureWithDefaultBackground()
            UITabBar.appearance().isTranslucent = true
            UITableView.appearance().backgroundColor = nil
            UITableViewCell.appearance().backgroundColor = nil
            UICollectionView.appearance().backgroundColor = nil
            UICollectionViewCell.appearance().backgroundColor = nil
            UIScrollView.appearance().backgroundColor = nil
        }
        let navigation = UINavigationBarAppearance()
        if amoled {
            navigation.configureWithOpaqueBackground()
            navigation.backgroundColor = .black
            navigation.shadowColor = .clear
        } else {
            navigation.configureWithDefaultBackground()
        }
        UINavigationBar.appearance().standardAppearance = navigation
        UINavigationBar.appearance().scrollEdgeAppearance = navigation
        UINavigationBar.appearance().compactAppearance = navigation
        UITabBar.appearance().standardAppearance = tab
        UITabBar.appearance().scrollEdgeAppearance = tab
    }

    func dispatchURL(url: URL) {''',
    "configure an opaque pure-black bottom panel for AMOLED"
)

# Apply the background only to the app library, not to the app previews or running guests.
# Keep grouped settings rows and their scrolling surface fully black in AMOLED mode.
replace_once(
    settings,
    '''            .navigationBarTitle("lc.tabView.settings".loc)''',
    '''            .modifier(LCHideScrollContentBackgroundCompatibility())
            .background(interfaceTheme == "amoled" ? Color.black : Color.clear)
            .navigationBarTitle("lc.tabView.settings".loc)''',
    "apply an opaque AMOLED surface to the Settings form"
)
replace_once(
    settings,
    '''                    .background(Color(UIColor.systemGroupedBackground))''',
    '''                    .background(interfaceTheme == "amoled" ? Color.black : Color(UIColor.systemGroupedBackground))''',
    "blacken the version row in AMOLED mode"
)

replace_once(
    app_list,
    '''            .navigationBarProgressBar(show:$installprogressVisible, progress: $installProgressPercentage)
            .coordinateSpace(name: "scroll")''',
    '''            .navigationBarProgressBar(show:$installprogressVisible, progress: $installProgressPercentage)
            .modifier(LCHideScrollContentBackgroundCompatibility())
            .background(LCInterfaceWallpaperBackground())
            .coordinateSpace(name: "scroll")''',
    "apply selected wallpaper to the app library background"
)

app_root = root / "LiveContainerSwiftUI/App/LiveContainerSwiftUIApp.swift"
replace_once(
    app_root,
    '''interfaceTheme == "dark" ? .dark :
                    (interfaceTheme == "light" ? .light : nil)''',
    '''(interfaceTheme == "dark" || interfaceTheme == "amoled") ? .dark :
                    (interfaceTheme == "light" ? .light : nil)''',
    "apply dark semantic colors to AMOLED"
)

# The home-screen patch can leave whitespace on inserted blank lines.
# Normalize this touched file before either CI pipeline runs git diff --check.
app_list_text = app_list.read_text()
app_list_clean = "\n".join(line.rstrip() for line in app_list_text.splitlines())
if app_list_text.endswith("\n"):
    app_list_clean += "\n"
if app_list_clean != app_list_text:
    app_list.write_text(app_list_clean)

print("Interface enhancements patch completed.")
