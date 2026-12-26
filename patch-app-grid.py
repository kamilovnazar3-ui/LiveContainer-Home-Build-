#!/usr/bin/env python3
# Keep the grid patch in the same validation/build revision as switcher fixes.
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit('usage: patch-app-grid.py <LiveContainer source directory>')
root = Path(sys.argv[1]).resolve()


def replace_once(path: Path, old: str, new: str, label: str) -> None:
    text = path.read_text()
    count = text.count(old)
    if count != 1:
        raise SystemExit(f'{label}: expected exactly one matching source block, found {count} in {path}')
    path.write_text(text.replace(old, new, 1))
    print(f'Patched {label}: {path.relative_to(root)}')


# UI-only changes: preserve app models, install/launch paths, SideStore integration and dependencies.
app_list = root / 'LiveContainerSwiftUI/Views/AppList/LCAppListView.swift'
replace_once(
    app_list,
    'struct LCAppListView : View, LCAppBannerDelegate, LCAppModelDelegate {\n    @State var didAppear = false',
    '''struct LCAppListView : View, LCAppBannerDelegate, LCAppModelDelegate {
    @Environment(\\.horizontalSizeClass) private var horizontalSizeClass
    private var appGridColumns: [GridItem] {
        let count = horizontalSizeClass == .regular ? 6 : 4
        return Array(repeating: GridItem(.flexible(), spacing: 10, alignment: .top), count: count)
    }

    @State var didAppear = false
    @State private var draggedAppID: String? = nil
    @State private var homePage = 0
    @AppStorage("LCNativeHomePageCount", store: LCUtils.appGroupUserDefault) private var savedHomePageCount = 1

    private var homePageCount: Int {
        max(savedHomePageCount, max(1, (filteredApps.count + 23) / 24))
    }''',
    'responsive app-grid columns'
)

replace_once(
    app_list,
    r'''                LazyVStack {
                    ForEach(filteredApps, id: \.self) { app in
                        LCAppBanner(appModel: app, delegate: self)
                    }
                    .transition(.scale)
                }
                .padding()
                .animation(searchContext.isTyping ? nil : .easeInOut, value: filteredApps)''',
    r'''                if filteredApps.isEmpty {
                    VStack(spacing: 12) {
                        Image(systemName: "square.grid.2x2")
                            .font(.system(size: 42, weight: .light))
                            .foregroundStyle(.secondary)
                        Text("No Apps")
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity)
                    .frame(height: 660)
                } else {
                    VStack(spacing: 0) {
                        TabView(selection: $homePage) {
                            ForEach(0..<homePageCount, id: \.self) { pageIndex in
                                let pageApps = Array(filteredApps.dropFirst(pageIndex * 24).prefix(24))
                                LazyVGrid(columns: appGridColumns, alignment: .leading, spacing: 8) {
                                    ForEach(pageApps, id: \.self) { app in
                                        LCAppBanner(appModel: app, delegate: self)
                                            .onDrag {
                                                guard let uniqueID = sharedAppSortManager.getUniqueIdentifier(for: app) else {
                                                    return NSItemProvider()
                                                }
                                                draggedAppID = uniqueID
                                                return NSItemProvider(object: uniqueID as NSString)
                                            }
                                            .onDrop(
                                                of: [.text],
                                                delegate: AppGridReorderDelegate(
                                                    targetApp: app,
                                                    draggedAppID: $draggedAppID,
                                                    sortManager: sharedAppSortManager
                                                )
                                            )
                                    }
                                }
                                .padding(.horizontal, 5)
                                .padding(.top, 10)
                                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                                .tag(pageIndex)
                            }
                        }
                        .tabViewStyle(.page(indexDisplayMode: .never))
                        .environment(\.layoutDirection, .leftToRight)
                        .frame(maxWidth: .infinity)
                        .frame(height: 600)
                        .onChange(of: filteredApps) { _ in homePage = 0 }
                        .animation(searchContext.isTyping ? nil : .easeInOut, value: filteredApps)

                        if homePage == homePageCount - 1 {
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
                        }
                    }
                    .frame(maxWidth: .infinity)
                    .frame(height: 660)
                }''',
    'main apps grid'
)

replace_once(
    app_list,
    r'''                    let appCount = sharedModel.isHiddenAppUnlocked ? filteredApps.count + filteredHiddenApps.count : filteredApps.count
                    Text(appCount > 0 || searchContext.debouncedQuery != "" ? "lc.appList.appCounter %lld".localizeWithFormat(appCount) : (sharedModel.multiLCStatus == 2 ? "lc.appList.convertToSharedToShowInLC2".loc : "lc.appList.installTip".loc))
                        .padding(.horizontal)
                        .foregroundStyle(.gray)
                        .animation(searchContext.isTyping ? nil : .easeInOut, value: appCount)
                        .onTapGesture(count: 3) {
                            Task { await authenticateUser() }
                        }''',
    '',
    'remove the app-count footer while retaining hidden-app unlock gesture on its container'
)

replace_once(
    app_list,
    r'''                }.animation(searchContext.isTyping ? nil : .easeInOut, value: LCUtils.appGroupUserDefault.bool(forKey: "LCStrictHiding"))''',
    r'''                }
                .animation(searchContext.isTyping ? nil : .easeInOut, value: LCUtils.appGroupUserDefault.bool(forKey: "LCStrictHiding"))
                .onTapGesture(count: 3) {
                    Task { await authenticateUser() }
                }''',
    'preserve hidden-app unlock with a triple tap on the list container'
)

replace_once(
    app_list,
    '.navigationTitle("lc.appList.myApps".loc)',
    '.navigationTitle("")',
    'remove the My Apps navigation title'
)

# Move the built-in SideStore launcher from the app-list toolbar into Settings.
replace_once(
    app_list,
    r'''                ToolbarItem(placement: .topBarLeading) {
                    if(UserDefaults.sideStoreExist()) {
                        Button {
                            LCUtils.openSideStore(delegate: self)
                        } label: {
                            IconImageView(icon: BuiltInSideStoreAppInfo.shared.iconIsDarkIcon(darkModeIcon))
                                .frame(width: UIFont.preferredFont(forTextStyle: .body).lineHeight, height: UIFont.preferredFont(forTextStyle: .body).lineHeight)

                        }
                    } else {
                        Button("Help", systemImage: "questionmark") {
                            helpPresent = true
                        }
                    }
                    

                }
''',
    '',
    'remove SideStore and Help from the app-list toolbar'
)

replace_once(
    app_list,
    r'''                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Picker("Sort by", selection: $sharedAppSortManager.appSortType) {
                            ForEach(AppSortType.allCases, id: \.self) { sortType in
                                Label(sortType.displayName, systemImage: sortType.systemImage)
                                    .tag(sortType)
                            }
                        }
                        .onChange(of: sharedAppSortManager.appSortType) { newValue in
                            if sharedAppSortManager.appSortType == .custom {
                                customSortViewPresent = true
                            }
                        }
                        if sharedAppSortManager.appSortType == .custom {
                            Divider()
                            
                            Button {
                                customSortViewPresent = true
                            } label: {
                                Label("lc.appList.sort.customManage".loc, systemImage: "slider.horizontal.3")
                            }
                        }
                    } label: {
                        Label("Sort by", systemImage: "line.3.horizontal.decrease.circle")
                    }
                }
''',
    '',
    'remove the sort toolbar button now that apps are reordered by drag-and-drop'
)

settings = root / 'LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift'
replace_once(
    settings,
    '            Form {',
    r'''            Form {
                if UserDefaults.sideStoreExist() {
                    Section {
                        Button {
                            LCUtils.openSideStore()
                        } label: {
                            Label("SideStore", systemImage: "shippingbox")
                        }
                    }
                }''',
    'add SideStore launcher to Settings'
)

replace_once(
    app_list,
    r'''                            LazyVStack {
                                HStack {
                                    Text("lc.appList.hiddenApps".loc)
                                        .font(.system(.title2).bold())
                                    Spacer()
                                }
                                
                                ForEach(filteredHiddenApps, id: \.self) { app in
                                    LCAppBanner(appModel: app, delegate: self)
                                }
                                .transition(.scale)
                                
                            }''',
    r'''                            VStack(alignment: .leading, spacing: 12) {
                                HStack {
                                    Text("lc.appList.hiddenApps".loc)
                                        .font(.system(.title2).bold())
                                    Spacer()
                                }

                                LazyVGrid(columns: appGridColumns, alignment: .center, spacing: 16) {
                                    ForEach(filteredHiddenApps, id: \.self) { app in
                                        LCAppBanner(appModel: app, delegate: self)
                                    }
                                    .transition(.scale)
                                }
                            }''',
    'strict-hidden apps grid'
)

replace_once(
    app_list,
    r'''                        LazyVStack {
                            HStack {
                                Text("lc.appList.hiddenApps".loc)
                                    .font(.system(.title2).bold())
                                Spacer()
                            }
                            ForEach(filteredHiddenApps, id: \.self) { app in
                                if sharedModel.isHiddenAppUnlocked {
                                    LCAppBanner(appModel: app, delegate: self)
                                } else {
                                    LCAppSkeletonBanner()
                                        .onTapGesture {
                                            Task { await authenticateUser() }
                                        }
                                }
                            }
                            .animation(.easeInOut, value: sharedModel.isHiddenAppUnlocked)
                        }''',
    r'''                        VStack(alignment: .leading, spacing: 12) {
                            HStack {
                                Text("lc.appList.hiddenApps".loc)
                                    .font(.system(.title2).bold())
                                Spacer()
                            }
                            LazyVGrid(columns: appGridColumns, alignment: .center, spacing: 16) {
                                ForEach(filteredHiddenApps, id: \.self) { app in
                                    if sharedModel.isHiddenAppUnlocked {
                                        LCAppBanner(appModel: app, delegate: self)
                                    } else {
                                        LCAppSkeletonBanner()
                                            .onTapGesture {
                                                Task { await authenticateUser() }
                                            }
                                    }
                                }
                            }
                            .animation(.easeInOut, value: sharedModel.isHiddenAppUnlocked)
                        }''',
    'locked-hidden apps grid'
)

banner = root / 'LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppBannerView.swift'
replace_once(banner, 'static let bannerHeight: CGFloat = 88', 'static let bannerHeight: CGFloat = 96', 'grid tile height')
replace_once(
    banner,
    '    private let nameStack = UIStackView()\n    private let detailStack = UIStackView()',
    '    private let nameStack = UIStackView()\n    private let badgeStack = UIStackView()\n    private let detailStack = UIStackView()',
    'badge row container'
)
replace_once(banner, '        layer.cornerRadius = 22', '        layer.cornerRadius = 16', 'compact tile corner radius')
replace_once(
    banner,
    '        configureLabel(nameLabel, font: .systemFont(ofSize: 16, weight: .bold))',
    '        configureLabel(nameLabel, font: .systemFont(ofSize: 11, weight: .semibold))\n        nameLabel.textAlignment = .center',
    'compact centered app name'
)
replace_once(
    banner,
    '''        nameLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        nameLabel.setContentHuggingPriority(.required, for: .horizontal)
        nameSpacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        nameSpacer.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        nameStack.translatesAutoresizingMaskIntoConstraints = false
        nameStack.axis = .horizontal
        nameStack.alignment = .center
        nameStack.spacing = 8
        nameStack.addArrangedSubview(nameLabel)
        nameStack.addArrangedSubview(sharedBadge)
        nameStack.addArrangedSubview(jitBadge)
        nameStack.addArrangedSubview(bit32Badge)
        nameStack.addArrangedSubview(lockBadge)
        nameStack.addArrangedSubview(nameSpacer)

        detailStack.translatesAutoresizingMaskIntoConstraints = false
        detailStack.axis = .vertical
        detailStack.alignment = .fill
        detailStack.distribution = .fill
        detailStack.spacing = 1
        detailStack.addArrangedSubview(nameStack)
        detailStack.addArrangedSubview(versionLabel)''',
    '''        nameLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        nameLabel.setContentHuggingPriority(.defaultLow, for: .horizontal)
        nameStack.translatesAutoresizingMaskIntoConstraints = false
        nameStack.axis = .horizontal
        nameStack.alignment = .center
        nameStack.distribution = .fill
        nameStack.spacing = 2
        nameStack.addArrangedSubview(nameLabel)

        badgeStack.translatesAutoresizingMaskIntoConstraints = false
        badgeStack.axis = .horizontal
        badgeStack.alignment = .center
        badgeStack.distribution = .equalSpacing
        badgeStack.spacing = 3
        badgeStack.addArrangedSubview(sharedBadge)
        badgeStack.addArrangedSubview(jitBadge)
        badgeStack.addArrangedSubview(bit32Badge)
        badgeStack.addArrangedSubview(lockBadge)

        detailStack.translatesAutoresizingMaskIntoConstraints = false
        detailStack.axis = .vertical
        detailStack.alignment = .center
        detailStack.distribution = .fill
        detailStack.spacing = 1
        detailStack.addArrangedSubview(nameStack)
        detailStack.addArrangedSubview(badgeStack)
        detailStack.addArrangedSubview(versionLabel)''',
    'vertical icon/name/status layout'
)

replace_once(
    banner,
    '''            iconImageView.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 14),
            iconImageView.centerYAnchor.constraint(equalTo: centerYAnchor),
            iconImageView.widthAnchor.constraint(equalToConstant: 60),
            iconImageView.heightAnchor.constraint(equalToConstant: 60),

            detailStack.leadingAnchor.constraint(equalTo: iconImageView.trailingAnchor, constant: 10),
            detailStack.trailingAnchor.constraint(lessThanOrEqualTo: runControl.leadingAnchor, constant: -10),
            detailStack.centerYAnchor.constraint(equalTo: centerYAnchor),

            runControl.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -14),
            runControl.centerYAnchor.constraint(equalTo: centerYAnchor),
            runControl.widthAnchor.constraint(equalToConstant: 70),
            runControl.heightAnchor.constraint(equalToConstant: 32)''',
    '''            iconImageView.centerXAnchor.constraint(equalTo: centerXAnchor),
            iconImageView.topAnchor.constraint(equalTo: topAnchor, constant: 5),
            iconImageView.widthAnchor.constraint(equalToConstant: 56),
            iconImageView.heightAnchor.constraint(equalToConstant: 56),

            detailStack.topAnchor.constraint(equalTo: iconImageView.bottomAnchor, constant: 4),
            detailStack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 2),
            detailStack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -2),
            detailStack.bottomAnchor.constraint(lessThanOrEqualTo: bottomAnchor, constant: -4),
            nameStack.widthAnchor.constraint(equalTo: detailStack.widthAnchor),

            runControl.centerXAnchor.constraint(equalTo: iconImageView.centerXAnchor),
            runControl.centerYAnchor.constraint(equalTo: iconImageView.centerYAnchor),
            runControl.widthAnchor.constraint(equalTo: iconImageView.widthAnchor),
            runControl.heightAnchor.constraint(equalTo: iconImageView.heightAnchor)''',
    'home-screen icon tile constraints'
)

replace_once(
    banner,
    '        containerLabel.textColor = textColor\n\n        sharedBadge.isHidden',
    '        containerLabel.textColor = textColor\n        versionLabel.isHidden = true\n        remarkLabel.isHidden = true\n        containerLabel.isHidden = true\n\n        sharedBadge.isHidden',
    'hide secondary metadata from the icon grid while retaining accessibility data'
)
replace_once(
    banner,
    '        bit32Badge.isHidden = !model.uiIs32bit\n        bit32Badge.backgroundColor = UIColor(named: "32BitBadgeColor") ?? .systemBlue\n\n        visualBackgroundView.backgroundColor = dynamicColors\n            ? mainColor.withAlphaComponent(0.5)\n            : (UIColor(named: "AppBannerBG") ?? .secondarySystemBackground)',
    '        bit32Badge.isHidden = !model.uiIs32bit\n        bit32Badge.backgroundColor = UIColor(named: "32BitBadgeColor") ?? .systemBlue\n        badgeStack.isHidden = sharedBadge.isHidden && jitBadge.isHidden && lockBadge.isHidden && bit32Badge.isHidden\n\n        visualBackgroundView.backgroundColor = dynamicColors\n            ? mainColor.withAlphaComponent(0.06)\n            : UIColor.clear',
    'retain status badges and dynamic-color preference in compact form'
)
replace_once(
    banner,
    '            widthAnchor.constraint(equalToConstant: 16),\n            heightAnchor.constraint(equalToConstant: 16),',
    '            widthAnchor.constraint(equalToConstant: 12),\n            heightAnchor.constraint(equalToConstant: 12),',
    'compact status badge dimensions'
)
replace_once(
    banner,
    '        titleLabel.text = "lc.appBanner.run".loc\n',
    '        titleLabel.text = "lc.appBanner.run".loc\n        titleLabel.isHidden = true\n',
    'use the app icon itself as the run target'
)
replace_once(
    banner,
    '        baseLayer.backgroundColor = color.withAlphaComponent(isSigning ? 0.2 : 1).cgColor',
    '        baseLayer.backgroundColor = isSigning ? color.withAlphaComponent(0.28).cgColor : UIColor.clear.cgColor',
    'transparent icon launch target'
)
replace_once(
    banner,
    '        titleLabel.isHidden = isSigning',
    '        titleLabel.isHidden = true',
    'keep the legacy run label out of the home-screen icon'
)

skeleton = root / 'LiveContainerSwiftUI/Views/AppList/LCAppBanner/LCAppSkeletonBanner.swift'
skeleton.write_text('''import SwiftUI

struct LCAppSkeletonBanner: View {
    var body: some View {
        VStack(spacing: 7) {
            RoundedRectangle(cornerRadius: 16)
                .fill(Color.gray.opacity(0.3))
                .frame(width: 56, height: 56)

            RoundedRectangle(cornerRadius: 4)
                .fill(Color.gray.opacity(0.3))
                .frame(width: 58, height: 10)
        }
        .frame(maxWidth: .infinity)
        .frame(height: 112)
        .contentShape(Rectangle())
    }
}
''')
print(f'Patched hidden-app placeholder: {skeleton.relative_to(root)}')

# Add native long-press drag-and-drop reordering to the app grid.
# Build trigger: validate the updated app-switcher swipe-to-close integration.
app_list.write_text(app_list.read_text() + r"""

private struct AppGridReorderDelegate: DropDelegate {
    let targetApp: LCAppModel
    @Binding var draggedAppID: String?
    let sortManager: LCAppSortManager

    func dropEntered(info: DropInfo) {
        guard let draggedAppID,
              let sourceIndex = sortManager.sortedApps.firstIndex(where: {
                  sortManager.matches(uniqueId: draggedAppID, app: $0)
              }),
              let targetIndex = sortManager.sortedApps.firstIndex(of: targetApp),
              sourceIndex != targetIndex else { return }

        var reordered = sortManager.sortedApps
        let moving = reordered.remove(at: sourceIndex)
        reordered.insert(moving, at: targetIndex)

        let visibleIDs = reordered.compactMap { sortManager.getUniqueIdentifier(for: $0) }
        let otherIDs = sortManager.customSortOrder.filter { !visibleIDs.contains($0) }
        sortManager.customSortOrder = visibleIDs + otherIDs
        sortManager.appSortType = .custom
    }

    func dropUpdated(info: DropInfo) -> DropProposal? {
        DropProposal(operation: .move)
    }

    func performDrop(info: DropInfo) -> Bool {
        draggedAppID = nil
        return true
    }
}
""")

print('App grid and Settings patch completed. Built-in SideStore integration remains intact; only its launcher location changed.')

# UI-only patch: preserve the upstream app model and SideStore implementation unchanged.

# Measure the real app-list viewport instead of guessing device-specific heights.
replace_once(
    app_list,
    """        NavigationView {
            ScrollView {""",
    """        NavigationView {
            GeometryReader { viewport in
                ScrollView {""",
    "measure the actual app-list viewport"
)
replace_once(
    app_list,
    """            }
        }
        .navigationViewStyle(StackNavigationViewStyle())""",
    """            }
            }
        }
        .navigationViewStyle(StackNavigationViewStyle())""",
    "close the viewport geometry container"
)
