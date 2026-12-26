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

replace_once(
    "            .alert(\"lc.common.error\".loc, isPresented: $errorShow){\n            } message: {\n                Text(errorInfo)\n            }\n            .alert(\"lc.common.success\".loc, isPresented: $successShow){\n            } message: {\n                Text(successInfo)\n            }\n            .alert(\"lc.settings.importCertificate\".loc, isPresented: $certificateImportAlert.show) {\n                Button {\n                    certificateImportAlert.close(result: true)\n                } label: {\n                    Text(\"lc.common.ok\".loc)\n                }\n\n                Button(\"lc.common.cancel\".loc, role: .cancel) {\n                    certificateImportAlert.close(result: false)\n                }\n            } message: {\n                Text(\"lc.settings.importCertificateDesc\".loc)\n            }\n            .alert(\"lc.settings.removeCertificate\".loc, isPresented: $certificateRemoveAlert.show) {\n                Button(role: .destructive) {\n                    certificateRemoveAlert.close(result: true)\n                } label: {\n                    Text(\"lc.common.ok\".loc)\n                }\n\n                Button(\"lc.common.cancel\".loc, role: .cancel) {\n                    certificateRemoveAlert.close(result: false)\n                }\n            } message: {\n                Text(\"lc.settings.removeCertificateDesc\".loc)\n            }\n            .alert(\"lc.settings.importCertFromBuiltinSideStore\".loc, isPresented: $certificateImportFromBuiltInSideStoreAlert.show) {\n                Button {\n                    certificateImportFromBuiltInSideStoreAlert.close(result: true)\n                } label: {\n                    Text(\"lc.common.ok\".loc)\n                }\n                Button(\"lc.common.cancel\".loc, role: .cancel) {\n                    certificateImportFromBuiltInSideStoreAlert.close(result: false)\n                }\n            } message: {\n                Text(\"lc.settings.importCertFromBuiltinSideStoreDesc\".loc)\n            }\n            .betterFileImporter(isPresented: $certificateImportFileAlert.show, types: [.p12], multiple: false, callback: { fileUrls in\n                certificateImportFileAlert.close(result: fileUrls[0])\n            }, onDismiss: {\n                certificateImportFileAlert.close(result: nil)\n            })\n            .textFieldAlert(\n                isPresented: $certificateImportPasswordAlert.show,\n                title: \"lc.settings.importCertificateInputPassword\".loc,\n                text: $certificateImportPasswordAlert.initVal,\n                placeholder: \"\",\n                action: { newText in\n                    certificateImportPasswordAlert.close(result: newText)\n                },\n                actionCancel: {_ in\n                    certificateImportPasswordAlert.close(result: nil)\n                    certificateImportPasswordAlert.show = false\n                }\n            )",
    "            .modifier(LCSettingsStatusAlertModifier(\n                errorPresented: $errorShow,\n                errorMessage: errorInfo,\n                successPresented: $successShow,\n                successMessage: successInfo\n            ))\n            .modifier(LCSettingsCertificateAlertModifier(\n                importPresented: $certificateImportAlert.show,\n                removePresented: $certificateRemoveAlert.show,\n                builtInStorePresented: $certificateImportFromBuiltInSideStoreAlert.show,\n                onImportConfirm: { certificateImportAlert.close(result: true) },\n                onImportCancel: { certificateImportAlert.close(result: false) },\n                onRemoveConfirm: { certificateRemoveAlert.close(result: true) },\n                onRemoveCancel: { certificateRemoveAlert.close(result: false) },\n                onBuiltInStoreConfirm: { certificateImportFromBuiltInSideStoreAlert.close(result: true) },\n                onBuiltInStoreCancel: { certificateImportFromBuiltInSideStoreAlert.close(result: false) }\n            ))\n            .modifier(LCSettingsCertificateImportModifier(\n                fileImporterPresented: $certificateImportFileAlert.show,\n                onFileSelected: { fileUrls in certificateImportFileAlert.close(result: fileUrls[0]) },\n                onFileDismissed: { certificateImportFileAlert.close(result: nil) },\n                passwordPresented: $certificateImportPasswordAlert.show,\n                password: $certificateImportPasswordAlert.initVal,\n                onPasswordEntered: { newText in certificateImportPasswordAlert.close(result: newText) },\n                onPasswordCancelled: {\n                    certificateImportPasswordAlert.close(result: nil)\n                    certificateImportPasswordAlert.show = false\n                }\n            ))",
    "split alert, certificate confirmation and import modifiers into separate views"
)

replace_once(
    "                if (store != .Unknown && store != .ADP) || LCUtils.isAppGroupAltStoreLike() {\n                    Section{\n                        NavigationLink {\n                            LCMultiLCManagementView()\n                        } label: {\n                            if sharedModel.multiLCStatus == 0 {\n                                Text(\"lc.settings.multiLC\".loc)\n                            } else if sharedModel.multiLCStatus == 2 {\n                                Text(\"lc.settings.multiLCIsSecond\".loc)\n                            }\n                            \n                        }\n                        .disabled(sharedModel.multiLCStatus == 2)\n                        \n                        if(sharedModel.multiLCStatus == 2) {\n                            NavigationLink {\n                                LCJITLessDiagnoseView()\n                            } label: {\n                                Text(\"lc.settings.jitlessDiagnose\".loc)\n                            }\n                        }\n                    } footer: {\n                        Text(\"lc.settings.multiLCDesc\".loc)\n                    }\n                }",
    "                multiLCManagementSection",
    "extract Multi-LC settings section"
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

    @ViewBuilder
    private var multiLCManagementSection: some View {
        if (store != .Unknown && store != .ADP) || LCUtils.isAppGroupAltStoreLike() {
            LCMultiLCSettingsSection(multiLCStatus: sharedModel.multiLCStatus)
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

    private var developerSettingsSection: some View {
        LCSettingsDeveloperSection(
            isEnabled: sharedModel.developerMode,
            injectToLCItelf: $injectToLCItelf,
            ignoreJITOnLaunch: $ignoreJITOnLaunch,
            keepSelectedWhenQuit: $keepSelectedWhenQuit,
            waitForDebugger: $waitForDebugger,
            sharePrivateDataWithLiveProcess: $sharePrivateDataWithLiveProcess,
            disableLiveProcessWatchdog: $disableLiveProcessWatchdog,
            onExportCertificate: { export() },
            onExportDyld: { exportDyld() },
            onNukeSideStore: { Task { await nukeSideStore() } },
            onExportMainBundle: { exportMainBundle() },
            onResetSymbolOffsets: { resetSymbolOffsets() },
            onPresentFLEX: { presentFLEXOverlay() },
            isFLEXAvailable: NSClassFromString("FLEXManager") != nil
        )
    }

'''
replace_once(
    '''    func openGitHub() {''',
    properties + '''    func openGitHub() {''',
    "add independently type-checked Settings section views"
)

if "private struct LCSettingsDeveloperSection: View" in settings.read_text():
    raise SystemExit("Developer Settings view extraction already exists; refusing duplicate append.")
settings.write_text(settings.read_text() + "\n\nprivate struct LCMultiLCSettingsSection: View {
    let multiLCStatus: Int

    var body: some View {
        Section {
            NavigationLink {
                LCMultiLCManagementView()
            } label: {
                Group {
                    if multiLCStatus == 0 {
                        Text("lc.settings.multiLC".loc)
                    } else if multiLCStatus == 2 {
                        Text("lc.settings.multiLCIsSecond".loc)
                    } else {
                        EmptyView()
                    }
                }
            }
            .disabled(multiLCStatus == 2)

            if multiLCStatus == 2 {
                NavigationLink {
                    LCJITLessDiagnoseView()
                } label: {
                    Text("lc.settings.jitlessDiagnose".loc)
                }
            }
        } footer: {
            Text("lc.settings.multiLCDesc".loc)
        }
    }
}

private struct LCSettingsDeveloperSection: View {\n    let isEnabled: Bool\n    @Binding var injectToLCItelf: Bool\n    @Binding var ignoreJITOnLaunch: Bool\n    @Binding var keepSelectedWhenQuit: Bool\n    @Binding var waitForDebugger: Bool\n    @Binding var sharePrivateDataWithLiveProcess: Bool\n    @Binding var disableLiveProcessWatchdog: Bool\n\n    let onExportCertificate: () -> Void\n    let onExportDyld: () -> Void\n    let onNukeSideStore: () -> Void\n    let onExportMainBundle: () -> Void\n    let onResetSymbolOffsets: () -> Void\n    let onPresentFLEX: () -> Void\n    let isFLEXAvailable: Bool\n\n    @ViewBuilder\n    var body: some View {\n        if isEnabled {\n            Section {\n                LCSettingsDeveloperToggleRows(\n                    injectToLCItelf: $injectToLCItelf,\n                    ignoreJITOnLaunch: $ignoreJITOnLaunch,\n                    keepSelectedWhenQuit: $keepSelectedWhenQuit,\n                    waitForDebugger: $waitForDebugger,\n                    sharePrivateDataWithLiveProcess: $sharePrivateDataWithLiveProcess,\n                    disableLiveProcessWatchdog: $disableLiveProcessWatchdog\n                )\n                LCSettingsDeveloperActionRows(\n                    onExportCertificate: onExportCertificate,\n                    onExportDyld: onExportDyld,\n                    onNukeSideStore: onNukeSideStore,\n                    onExportMainBundle: onExportMainBundle,\n                    onResetSymbolOffsets: onResetSymbolOffsets,\n                    onPresentFLEX: onPresentFLEX,\n                    isFLEXAvailable: isFLEXAvailable\n                )\n            } header: {\n                Text(\"Developer Settings\")\n            } footer: {\n                Text(\"lc.settings.injectLCItselfDesc\".loc)\n            }\n        }\n    }\n}\n\nprivate struct LCSettingsDeveloperToggleRows: View {\n    @Binding var injectToLCItelf: Bool\n    @Binding var ignoreJITOnLaunch: Bool\n    @Binding var keepSelectedWhenQuit: Bool\n    @Binding var waitForDebugger: Bool\n    @Binding var sharePrivateDataWithLiveProcess: Bool\n    @Binding var disableLiveProcessWatchdog: Bool\n\n    var body: some View {\n        Group {\n            Toggle(isOn: $injectToLCItelf) {\n                Text(\"lc.settings.injectLCItself\".loc)\n            }\n            Toggle(isOn: $ignoreJITOnLaunch) {\n                Text(\"Ignore JIT on Launching App\")\n            }\n            Toggle(isOn: $keepSelectedWhenQuit) {\n                Text(\"Keep Selected App when Quit\")\n            }\n            Toggle(isOn: $waitForDebugger) {\n                Text(\"Wait For Debugger\")\n            }\n            Toggle(isOn: $sharePrivateDataWithLiveProcess) {\n                Text(\"Allow Private Data access from LiveProcess\")\n            }\n            Toggle(isOn: $disableLiveProcessWatchdog) {\n                Text(\"Disable LiveProcess watchdog termination\")\n            }\n        }\n    }\n}\n\nprivate struct LCSettingsDeveloperActionRows: View {\n    let onExportCertificate: () -> Void\n    let onExportDyld: () -> Void\n    let onNukeSideStore: () -> Void\n    let onExportMainBundle: () -> Void\n    let onResetSymbolOffsets: () -> Void\n    let onPresentFLEX: () -> Void\n    let isFLEXAvailable: Bool\n\n    var body: some View {\n        Group {\n            Button(action: onExportCertificate) {\n                Text(\"Export Cert\")\n            }\n            Button(action: onExportDyld) {\n                Text(\"Export Dyld\")\n            }\n            Button(action: onNukeSideStore) {\n                Text(\"Nuke SideStore\")\n            }\n            Button(action: onExportMainBundle) {\n                Text(\"Export Main Bundle\")\n            }\n            Button(action: onResetSymbolOffsets) {\n                Text(\"Reset Symbol Offsets\")\n            }\n            Button(action: onPresentFLEX) {\n                Text(\"Show FLEX Overlay\")\n            }\n            .disabled(!isFLEXAvailable)\n        }\n    }\n}\n")
print("Added isolated Developer Settings view components.")

if "private struct LCSettingsStatusAlertModifier: ViewModifier" in settings.read_text():
    raise SystemExit("Settings alert modifier extraction already exists; refusing duplicate append.")
settings.write_text(settings.read_text() + "\n\nprivate struct LCSettingsStatusAlertModifier: ViewModifier {\n    @Binding var errorPresented: Bool\n    let errorMessage: String\n    @Binding var successPresented: Bool\n    let successMessage: String\n\n    func body(content: Content) -> some View {\n        content\n            .alert(\"lc.common.error\".loc, isPresented: $errorPresented) {\n            } message: {\n                Text(errorMessage)\n            }\n            .alert(\"lc.common.success\".loc, isPresented: $successPresented) {\n            } message: {\n                Text(successMessage)\n            }\n    }\n}\n\nprivate struct LCSettingsCertificateAlertModifier: ViewModifier {\n    @Binding var importPresented: Bool\n    @Binding var removePresented: Bool\n    @Binding var builtInStorePresented: Bool\n\n    let onImportConfirm: () -> Void\n    let onImportCancel: () -> Void\n    let onRemoveConfirm: () -> Void\n    let onRemoveCancel: () -> Void\n    let onBuiltInStoreConfirm: () -> Void\n    let onBuiltInStoreCancel: () -> Void\n\n    func body(content: Content) -> some View {\n        content\n            .alert(\"lc.settings.importCertificate\".loc, isPresented: $importPresented) {\n                Button(action: onImportConfirm) {\n                    Text(\"lc.common.ok\".loc)\n                }\n                Button(\"lc.common.cancel\".loc, role: .cancel, action: onImportCancel)\n            } message: {\n                Text(\"lc.settings.importCertificateDesc\".loc)\n            }\n            .alert(\"lc.settings.removeCertificate\".loc, isPresented: $removePresented) {\n                Button(role: .destructive, action: onRemoveConfirm) {\n                    Text(\"lc.common.ok\".loc)\n                }\n                Button(\"lc.common.cancel\".loc, role: .cancel, action: onRemoveCancel)\n            } message: {\n                Text(\"lc.settings.removeCertificateDesc\".loc)\n            }\n            .alert(\"lc.settings.importCertFromBuiltinSideStore\".loc, isPresented: $builtInStorePresented) {\n                Button(action: onBuiltInStoreConfirm) {\n                    Text(\"lc.common.ok\".loc)\n                }\n                Button(\"lc.common.cancel\".loc, role: .cancel, action: onBuiltInStoreCancel)\n            } message: {\n                Text(\"lc.settings.importCertFromBuiltinSideStoreDesc\".loc)\n            }\n    }\n}\n\nprivate struct LCSettingsCertificateImportModifier: ViewModifier {\n    @Binding var fileImporterPresented: Bool\n    let onFileSelected: ([URL]) -> Void\n    let onFileDismissed: () -> Void\n    @Binding var passwordPresented: Bool\n    @Binding var password: String\n    let onPasswordEntered: (String?) -> Void\n    let onPasswordCancelled: () -> Void\n\n    func body(content: Content) -> some View {\n        content\n            .betterFileImporter(\n                isPresented: $fileImporterPresented,\n                types: [.p12],\n                multiple: false,\n                callback: onFileSelected,\n                onDismiss: onFileDismissed\n            )\n            .textFieldAlert(\n                isPresented: $passwordPresented,\n                title: \"lc.settings.importCertificateInputPassword\".loc,\n                text: $password,\n                placeholder: \"\",\n                action: onPasswordEntered,\n                actionCancel: { _ in onPasswordCancelled() }\n            )\n    }\n}\n")

print("Settings result-builder decomposition completed.")
