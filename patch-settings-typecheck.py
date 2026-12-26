#!/usr/bin/env python3
"""Split added Settings sections into independent SwiftUI views to keep type-checking bounded."""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-settings-typecheck.py <LiveContainer source directory>")

root = Path(sys.argv[1]).resolve()
settings = root / "LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift"


def normalize(source: str) -> str:
    return "\n".join(line.rstrip() for line in source.splitlines()) + "\n"


def replace_once(old: str, new: str, label: str) -> None:
    source = normalize(settings.read_text())
    old = normalize(old).rstrip("\n")
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count} in {settings}")
    settings.write_text(source.replace(old, new, 1))
    print(f"Patched {label}")


# Keep the optional launcher and the adjustable grid controls out of the parent Form's
# large result-builder expression. Their behavior and ordering remain unchanged.
replace_once(
    '''                if UserDefaults.sideStoreExist() {
                    Section {
                        Button {
                            LCUtils.openSideStore()
                        } label: {
                            Label("SideStore", systemImage: "shippingbox")
                        }
                    }
                }''',
    '''                sideStoreLauncherSection''',
    "extract SideStore launcher section"
)

replace_once(
    '''                Section {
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
    '''                homeScreenSettingsSection''',
    "extract Home Screen grid and slider section"
)

# The extended appearance controls include the AMOLED selector and wallpaper picker.
# Keep the controls as a separate view property so they do not inflate LCSettingsView.body.
replace_once(
    '''                Section{
                    Picker(selection: $interfaceTheme) {
                        Text("System").tag("system")
                        Text("Light").tag("light")
                        Text("Dark").tag("dark")
                        Text("AMOLED Black").tag("amoled")
                    } label: {
                        Text("Appearance")
                    }
                    Label("ProMotion display support", systemImage: "display")
                    Text("LiveContainer permits refresh rates up to the display maximum. iOS automatically selects the rate and may lower it for power, heat or system policy.")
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
                    Toggle(isOn: $dynamicColors) {
                        Text("lc.settings.dynamicColors".loc)
                    }
                    if #available(iOS 18.0, *) {
                        Toggle(isOn: $darkModeIcon) {
                            Text("lc.settings.darkModeIcon".loc)
                        }
                    }
                    
                } header: {
                    Text("lc.settings.interface".loc)
                } footer: {
                    Text("lc.settings.dynamicColors.desc".loc)
                }''',
    '''                appearanceSettingsSection''',
    "extract Appearance and AMOLED settings section"
)

replace_once(
    '''                    if JITEnabler == .BuiltIn {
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
                    }''',
    '''                    builtInJITSettingsRow''',
    "extract Built-in JIT setup row"
)

replace_once(
    '''                VStack{
                    Text(LCUtils.getVersionInfo())
                        .foregroundStyle(.gray)
                        .onTapGesture(count: 5) {
                            sharedModel.developerMode = true
                        }
                }
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
                    .background(interfaceTheme == "amoled" ? Color.black : Color(UIColor.systemGroupedBackground))
                    .listRowInsets(EdgeInsets())''',
    '''                versionInfoRow''',
    "extract version row from the main Form result builder"
)

replace_once(
    '''                if sharedModel.developerMode {
                    Section {
                        Toggle(isOn: $injectToLCItelf) {
                            Text("lc.settings.injectLCItself".loc)
                        }
                        Toggle(isOn: $ignoreJITOnLaunch) {
                            Text("Ignore JIT on Launching App")
                        }
                        Toggle(isOn: $keepSelectedWhenQuit) {
                            Text("Keep Selected App when Quit")
                        }
                        Toggle(isOn: $waitForDebugger) {
                            Text("Wait For Debugger")
                        }
                        Toggle(isOn: $sharePrivateDataWithLiveProcess) {
                            Text("Allow Private Data access from LiveProcess")
                        }
                        Toggle(isOn: $disableLiveProcessWatchdog) {
                            Text("Disable LiveProcess watchdog termination")
                        }
                        Button {
                            export()
                        } label: {
                            Text("Export Cert")
                        }
                        Button {
                            exportDyld()
                        } label: {
                            Text("Export Dyld")
                        }
                        Button {
                            Task { await nukeSideStore() }
                        } label: {
                            Text("Nuke SideStore")
                        }
                        Button {
                            exportMainBundle()
                        } label: {
                            Text("Export Main Bundle")
                        }
                        Button {
                            resetSymbolOffsets()
                        } label: {
                            Text("Reset Symbol Offsets")
                        }
                        Button {
                            presentFLEXOverlay()
                        } label: {
                            Text("Show FLEX Overlay")
                        }
                        .disabled(NSClassFromString("FLEXManager") == nil)
                    } header: {
                        Text("Developer Settings")
                    } footer: {
                        Text("lc.settings.injectLCItselfDesc".loc)
                    }
                }''',
    '''                developerSettingsSection''',
    "extract Developer Settings from the main Form result builder"
)


replace_once(
    '''                Section {
                    NavigationLink("Memory diagnostics") { StrataMemorySettings() }
                }''',
    '''                memoryDiagnosticsSection''',
    "extract memory diagnostics section"
)

properties = r'''
    @ViewBuilder
    private var sideStoreLauncherSection: some View {
        if UserDefaults.sideStoreExist() {
            Section {
                Button {
                    LCUtils.openSideStore()
                } label: {
                    Label("SideStore", systemImage: "shippingbox")
                }
            }
        }
    }

    private var homeScreenSettingsSection: some View {
        Section {
            Stepper(value: $gridColumnCount, in: 3...6) {
                HStack {
                    Text("Columns")
                    Spacer()
                    Text("\(gridColumnCount)")
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
            }
            HStack {
                Text("Icon size")
                Spacer()
                Text("\(Int((gridIconScale * 100).rounded()))%")
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
            Slider(value: $gridIconScale, in: 0.70...1.35, step: 0.05)
        } header: {
            Text("Home Screen")
        } footer: {
            Text("Choose the number of app columns and the displayed icon size.")
        }
    }

    private var appearanceSettingsSection: some View {
        Section {
            Picker(selection: $interfaceTheme) {
                Text("System").tag("system")
                Text("Light").tag("light")
                Text("Dark").tag("dark")
                Text("AMOLED Black").tag("amoled")
            } label: {
                Text("Appearance")
            }
            Label("ProMotion display support", systemImage: "display")
            Text("LiveContainer permits refresh rates up to the display maximum. iOS automatically selects the rate and may lower it for power, heat or system policy.")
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
            Toggle(isOn: $dynamicColors) {
                Text("lc.settings.dynamicColors".loc)
            }
            if #available(iOS 18.0, *) {
                Toggle(isOn: $darkModeIcon) {
                    Text("lc.settings.darkModeIcon".loc)
                }
            }
        } header: {
            Text("lc.settings.interface".loc)
        } footer: {
            Text("lc.settings.dynamicColors.desc".loc)
        }
    }

    @ViewBuilder
    private var builtInJITSettingsRow: some View {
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
    }

    private var memoryDiagnosticsSection: some View {
        Section {
            NavigationLink("Memory diagnostics") {
                StrataMemorySettings()
            }
        }
    }

    private var versionInfoRow: some View {
        VStack {
            Text(LCUtils.getVersionInfo())
                .foregroundStyle(.gray)
                .onTapGesture(count: 5) {
                    sharedModel.developerMode = true
                }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
        .background(interfaceTheme == "amoled" ? Color.black : Color(UIColor.systemGroupedBackground))
        .listRowInsets(EdgeInsets())
    }

    @ViewBuilder
    private var developerSettingsSection: some View {
        if sharedModel.developerMode {
            Section {
                developerSettingsToggleRows
                developerSettingsActionRows
            } header: {
                Text("Developer Settings")
            } footer: {
                Text("lc.settings.injectLCItselfDesc".loc)
            }
        }
    }

    private var developerSettingsToggleRows: some View {
        Group {
            Toggle(isOn: $injectToLCItelf) {
                Text("lc.settings.injectLCItself".loc)
            }
            Toggle(isOn: $ignoreJITOnLaunch) {
                Text("Ignore JIT on Launching App")
            }
            Toggle(isOn: $keepSelectedWhenQuit) {
                Text("Keep Selected App when Quit")
            }
            Toggle(isOn: $waitForDebugger) {
                Text("Wait For Debugger")
            }
            Toggle(isOn: $sharePrivateDataWithLiveProcess) {
                Text("Allow Private Data access from LiveProcess")
            }
            Toggle(isOn: $disableLiveProcessWatchdog) {
                Text("Disable LiveProcess watchdog termination")
            }
        }
    }

    private var developerSettingsActionRows: some View {
        Group {
            Button {
                export()
            } label: {
                Text("Export Cert")
            }
            Button {
                exportDyld()
            } label: {
                Text("Export Dyld")
            }
            Button {
                Task { await nukeSideStore() }
            } label: {
                Text("Nuke SideStore")
            }
            Button {
                exportMainBundle()
            } label: {
                Text("Export Main Bundle")
            }
            Button {
                resetSymbolOffsets()
            } label: {
                Text("Reset Symbol Offsets")
            }
            Button {
                presentFLEXOverlay()
            } label: {
                Text("Show FLEX Overlay")
            }
            .disabled(NSClassFromString("FLEXManager") == nil)
        }
    }

'''
replace_once(
    '''    func openGitHub() {''',
    properties + '''    func openGitHub() {''',
    "add independently type-checked Settings section views"
)

print("Settings result-builder decomposition completed.")
