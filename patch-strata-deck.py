#!/usr/bin/env python3
"""Port Strata's stacked card-deck presentation and swipe-to-close gesture to LiveContainer.

The deck geometry, card stacking and vertical dismissal model are adapted from
Strata's AGPL-3.0-licensed LiveContainer/StrataGuestControls.m. This patch keeps
LiveContainer's own process/window lifecycle and delegates termination to the
existing DecoratedAppSceneViewController.closeWindow implementation.
"""
from pathlib import Path
import sys

if len(sys.argv) != 2:
    raise SystemExit("usage: patch-strata-deck.py <LiveContainer source directory>")

root = Path(sys.argv[1]).resolve()
dock = root / "LiveContainerSwiftUI/MultitaskSupport/MultitaskDockView.swift"
source = dock.read_text()


def replace_once(old: str, new: str, label: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one matching block, found {count}")
    source = source.replace(old, new, 1)
    print(f"Patched {label}")


# Call the typed, existing LiveContainer termination path rather than performing
# an untyped selector. closeWindow -> AppSceneViewController.terminate sends
# SIGTERM, escalates to SIGKILL if needed, and lets the normal cleanup remove the app.
old_close = """    @objc public func closeAppFromSwitcher(_ appUUID: String) {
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
"""
new_close = """    @objc public func closeAppFromSwitcher(_ appUUID: String) {
        guard let app = apps.first(where: { $0.appUUID == appUUID }),
              let controller = app.view?._viewDelegate() as? DecoratedAppSceneViewController else {
            return
        }

        // Close only through LiveContainer's existing guest lifecycle. The final
        // card returns to the launcher while the guest receives its termination request.
        if apps.count <= 1 {
            dismissAppSwitcherToAppMenu()
        }
        controller.closeWindow()
    }
"""
replace_once(old_close, new_close, "typed guest-process termination")

# The original SwiftUI switcher was a horizontal row. Replace only its presentation
# section; keep the edge-handle controller, triple-tap relay and window manager intact.
start_marker = "// MARK: - In-container iOS-style app switcher"
end_marker = "// MARK: - Persistent right-edge multitasking handle"
if source.count(start_marker) != 1 or source.count(end_marker) != 1:
    raise SystemExit("Strata deck section markers are missing or duplicated")
start = source.index(start_marker)
end = source.index(end_marker, start)
if end <= start:
    raise SystemExit("Strata deck section markers are out of order")

deck_section = r'''// Plain-text diagnostics are written by the host process into Documents.
// Keep this helper because the persistent edge-handle controller imports guest
// diagnostic lines when it becomes active.
private enum LCTripleTapFileLogger {
    private static var importedGuestLogOffset: UInt64 = 0

    static func importGuestLog() {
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

    static func append(_ message: String) {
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

deck_section = r'''// MARK: - Strata-style stacked app switcher deck
//
// Ported to SwiftUI for LiveContainer. Card geometry, depth, header fade,
// horizontal browsing and vertical card dismissal follow Strata's deck model.
// The previews and process lifecycle remain LiveContainer-owned.

@available(iOS 16.0, *)
private struct MultitaskAppSwitcherView: View {
    @EnvironmentObject private var dockManager: MultitaskDockManager
    @State private var deckPosition: CGFloat = 0
    @State private var deckPage: Int = 0
    @State private var isPresented = false
    @State private var closingAppIDs: Set<String> = []

    private let headerHeight: CGFloat = 36

    private var orderedApps: [DockAppModel] {
        let recents = Array(dockManager.apps.reversed()).filter {
            !closingAppIDs.contains($0.appUUID)
        }
        guard let foregroundID = dockManager.switcherForegroundAppUUID,
              let foregroundIndex = recents.firstIndex(where: { $0.appUUID == foregroundID }) else {
            return recents
        }
        let foreground = recents[foregroundIndex]
        return [foreground] + recents.enumerated().compactMap {
            $0.offset == foregroundIndex ? nil : $0.element
        }
    }

    private var orderedAppIDs: [String] {
        orderedApps.map(\.appUUID)
    }

    var body: some View {
        GeometryReader { geometry in
            let baseWidth = geometry.size.width * 0.685
            let baseHeight = geometry.size.height * 0.685
            ZStack(alignment: .topLeading) {
                Rectangle()
                    .fill(.ultraThinMaterial)
                    .environment(\.colorScheme, .dark)
                    .overlay(Color.black.opacity(isPresented ? 0.14 : 0.30))
                    .ignoresSafeArea()
                    .contentShape(Rectangle())
                    .onTapGesture {
                        dockManager.dismissAppSwitcher()
                    }

                if orderedApps.isEmpty {
                    Text("No running apps")
                        .font(.system(size: 17, weight: .medium))
                        .foregroundStyle(.white.opacity(0.82))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .transition(.opacity)
                } else {
                    ForEach(orderedApps.indices, id: \.self) { index in
                        let app = orderedApps[index]
                        let metrics = cardMetrics(
                            index: index,
                            position: deckPosition,
                            bounds: geometry.size
                        )
                        MultitaskSwitcherCard(
                            app: app,
                            cardWidth: metrics.width,
                            cardHeight: metrics.height,
                            headerOpacity: metrics.headerOpacity,
                            shadeOpacity: metrics.shadeOpacity,
                            onSelect: {
                                guard !closingAppIDs.contains(app.appUUID) else { return }
                                dockManager.switchToAppFromSwitcher(app.appUUID)
                            },
                            onClose: {
                                closingAppIDs.insert(app.appUUID)
                                dockManager.closeAppFromSwitcher(app.appUUID)
                            }
                        )
                        .frame(width: metrics.width, height: metrics.height + headerHeight)
                        .scaleEffect(isPresented ? 1 : 0.94)
                        .opacity(isPresented ? 1 : 0)
                        .offset(
                            x: (geometry.size.width - metrics.width) / 2 + metrics.offsetX,
                            y: geometry.size.height * 0.49 - baseHeight / 2 - headerHeight
                                + (isPresented ? 0 : 24)
                        )
                        .zIndex(Double(orderedApps.count - item.offset))
                        .animation(
                            .spring(response: 0.40, dampingFraction: 0.88),
                            value: isPresented
                        )
                    }
                }
            }
            .frame(width: geometry.size.width, height: geometry.size.height)
            .simultaneousGesture(horizontalDeckGesture(size: geometry.size))
            .onAppear {
                deckPage = 0
                deckPosition = 0
                withAnimation(.spring(response: 0.42, dampingFraction: 0.88)) {
                    isPresented = true
                }
            }
            .onChange(of: orderedAppIDs) { ids in
                let lastPage = max(0, ids.count - 1)
                let safePage = min(deckPage, lastPage)
                if safePage != deckPage {
                    deckPage = safePage
                    withAnimation(.spring(response: 0.34, dampingFraction: 0.88)) {
                        deckPosition = CGFloat(safePage)
                    }
                }
            }
        }
        .ignoresSafeArea()
    }

    private func cardMetrics(
        index: Int,
        position: CGFloat,
        bounds: CGSize
    ) -> (width: CGFloat, height: CGFloat, offsetX: CGFloat,
          headerOpacity: CGFloat, shadeOpacity: CGFloat) {
        let distance = CGFloat(index) - position
        let spread = min(max(position, 0), 1)
        let baseWidth = bounds.width * 0.685
        let baseHeight = bounds.height * 0.685
        var scaleX: CGFloat = 1
        var scaleY: CGFloat = 1
        var offsetX: CGFloat = 0

        if distance <= 0 {
            offsetX = -distance * max(1, bounds.width * 0.53)
        } else {
            let depth = min(distance, 4)
            let peek = 0.135 + spread * 0.045
            let inset = (
                min(distance, 1) * peek
                    + max(0, distance - 1) * 0.048
            ) * bounds.width
            scaleX = 1 - depth * 0.008
            scaleY = 1 - depth * 0.016
            offsetX = -inset
        }

        return (
            width: baseWidth * scaleX,
            height: baseHeight * scaleY,
            offsetX: offsetX,
            headerOpacity: max(0, 1 - abs(distance)),
            shadeOpacity: min(0.28, max(0, distance) * 0.24)
        )
    }

    private func horizontalDeckGesture(size: CGSize) -> some Gesture {
        DragGesture(minimumDistance: 12, coordinateSpace: .local)
            .onChanged { value in
                let dx = value.translation.width
                let dy = value.translation.height
                guard abs(dx) > abs(dy), !orderedApps.isEmpty else { return }

                let stride = max(1, size.width * 0.53)
                let proposed = CGFloat(deckPage) - dx / stride
                let clamped = min(max(proposed, 0), CGFloat(max(0, orderedApps.count - 1)))
                deckPosition = clamped + (proposed - clamped) * 0.20
            }
            .onEnded { value in
                let dx = value.translation.width
                let dy = value.translation.height
                guard abs(dx) > abs(dy), !orderedApps.isEmpty else { return }

                let stride = max(1, size.width * 0.53)
                let distance = -dx / stride
                let predicted = -value.predictedEndTranslation.width / stride
                let projected = min(max(predicted, distance - 1), distance + 1)
                let page = deckPage + Int(projected.rounded())
                settleDeck(on: page, count: orderedApps.count)
            }
    }

    private func settleDeck(on page: Int, count: Int) {
        let target = min(max(page, 0), max(0, count - 1))
        withAnimation(.spring(response: 0.34, dampingFraction: 0.90)) {
            deckPage = target
            deckPosition = CGFloat(target)
        }
    }
}

@available(iOS 16.0, *)
private struct MultitaskSwitcherCard: View {
    let app: DockAppModel
    let cardWidth: CGFloat
    let cardHeight: CGFloat
    let headerOpacity: CGFloat
    let shadeOpacity: CGFloat
    let onSelect: () -> Void
    let onClose: () -> Void

    @EnvironmentObject private var dockManager: MultitaskDockManager
    @State private var verticalOffset: CGFloat = 0
    @State private var isClosing = false

    private var cornerRadius: CGFloat {
        min(cardWidth, cardHeight) * 0.16
    }

    var body: some View {
        VStack(spacing: 8) {
            HStack(spacing: 8) {
                if let icon = app.appInfo?.iconIsDarkIcon(false) {
                    Image(uiImage: icon)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 28, height: 28)
                        .clipShape(RoundedRectangle(cornerRadius: 6.5))
                } else {
                    Image(systemName: "app.fill")
                        .font(.system(size: 22))
                        .foregroundStyle(.white.opacity(0.8))
                }

                Text(app.appName)
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(.white)
                    .lineLimit(1)

                Spacer(minLength: 0)
            }
            .frame(width: cardWidth * 0.84, height: 28, alignment: .leading)
            .opacity(Double(headerOpacity))

            ZStack {
                RoundedRectangle(cornerRadius: cornerRadius)
                    .fill(Color(uiColor: .secondarySystemBackground))

                if let preview = dockManager.switcherPreviews[app.appUUID],
                   let cropRect = dockManager.switcherPreviewRects[app.appUUID] {
                    SwitcherSnapshotView(snapshot: preview, cropRect: cropRect)
                } else {
                    VStack(spacing: 12) {
                        if let icon = app.appInfo?.iconIsDarkIcon(false) {
                            Image(uiImage: icon)
                                .resizable()
                                .scaledToFit()
                                .frame(width: 72, height: 72)
                                .clipShape(RoundedRectangle(cornerRadius: 16))
                        } else {
                            Image(systemName: "app.fill")
                                .font(.system(size: 48))
                                .foregroundStyle(.white.opacity(0.55))
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                }

                Rectangle()
                    .fill(Color.black.opacity(Double(shadeOpacity)))
                    .allowsHitTesting(false)
            }
            .frame(width: cardWidth, height: cardHeight)
            .clipShape(RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
                    .stroke(Color.white.opacity(0.18), lineWidth: 1)
            }
            .contentShape(RoundedRectangle(cornerRadius: cornerRadius))
        }
        .frame(width: cardWidth, height: cardHeight + 36, alignment: .top)
        .offset(y: verticalOffset)
        .scaleEffect(isClosing ? 0.98 : 1)
        .opacity(isClosing ? 0 : 1)
        .contentShape(Rectangle())
        .onTapGesture {
            guard !isClosing else { return }
            onSelect()
        }
        .simultaneousGesture(verticalDismissGesture)
    }

    private var verticalDismissGesture: some Gesture {
        DragGesture(minimumDistance: 12, coordinateSpace: .local)
            .onChanged { value in
                let dx = abs(value.translation.width)
                let dy = abs(value.translation.height)
                guard dy > dx * 1.12, value.translation.height < 0, !isClosing else { return }
                verticalOffset = min(0, value.translation.height)
            }
            .onEnded { value in
                let dx = abs(value.translation.width)
                let dy = abs(value.translation.height)
                let isVertical = dy > dx * 1.12
                let projectedUpwardTravel = min(
                    value.translation.height,
                    value.predictedEndTranslation.height
                )
                let shouldDismiss = isVertical
                    && value.translation.height < -28
                    && (
                        value.translation.height < -cardHeight * 0.10
                            || projectedUpwardTravel < -cardHeight * 0.25
                    )

                if shouldDismiss {
                    closeCard()
                } else {
                    withAnimation(.spring(response: 0.32, dampingFraction: 0.84)) {
                        verticalOffset = 0
                    }
                }
            }
    }

    private func closeCard() {
        guard !isClosing else { return }
        withAnimation(.easeOut(duration: 0.22)) {
            isClosing = true
            verticalOffset = -max(cardHeight, UIScreen.main.bounds.height)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.23) {
            onClose()
        }
    }
}

@available(iOS 16.0, *)
private struct SwitcherSnapshotView: UIViewRepresentable {
    let snapshot: UIView
    let cropRect: CGRect

    func makeUIView(context: Context) -> UIView {
        SwitcherSnapshotContainer(snapshot: snapshot, cropRect: cropRect)
    }

    func updateUIView(_ uiView: UIView, context: Context) {}
}

@available(iOS 16.0, *)
private final class SwitcherSnapshotContainer: UIView {
    private let snapshot: UIView
    private let snapshotSize: CGSize
    private let cropRect: CGRect

    init(snapshot: UIView, cropRect: CGRect) {
        self.snapshot = snapshot
        self.snapshotSize = snapshot.bounds.size
        self.cropRect = cropRect
        super.init(frame: .zero)
        clipsToBounds = true
        backgroundColor = .black
        addSubview(snapshot)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard cropRect.width > 0, cropRect.height > 0 else { return }
        let scale = max(bounds.width / cropRect.width, bounds.height / cropRect.height)
        let offsetX = (bounds.width - cropRect.width * scale) / 2 - cropRect.minX * scale
        let offsetY = (bounds.height - cropRect.height * scale) / 2 - cropRect.minY * scale
        snapshot.frame = CGRect(
            x: offsetX,
            y: offsetY,
            width: snapshotSize.width * scale,
            height: snapshotSize.height * scale
        )
    }
}
'''
source = source[:start] + deck_section + "\n" + source[end:]

# Release all transient state after the deck is dismissed. These values belong to
# one presentation only and must not leak into the next guest session.
old_cleanup = """            self.switcherPreviews.removeAll()
            self.switcherPreviewRects.removeAll()"""
new_cleanup = """            self.switcherPreviews.removeAll()
            self.switcherPreviewRects.removeAll()
            self.switcherForegroundAppUUID = nil"""
replace_once(old_cleanup, new_cleanup, "clear deck foreground and preview state")

dock.write_text(source)
print("Strata stacked deck, card gestures and process-close path installed.")
