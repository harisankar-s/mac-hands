import AppKit

/// The small red "HANDS ON" label, top right under the menu bar.
/// It never takes clicks or focus, and shows over full-screen apps.
final class Label {
    private let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                                backing: .buffered, defer: true)
    let pill = NSView()
    private let text = NSTextField(labelWithString: "")
    private var isOn = false
    private var hideTimer: Timer?

    init() {
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        pill.wantsLayer = true
        text.font = .systemFont(ofSize: 13, weight: .bold)
        text.textColor = .white
        pill.addSubview(text)
        panel.contentView = pill
    }

    func showOn(_ mode: String = "point") {
        isOn = true
        hideTimer?.invalidate()
        draw(mode == "point" ? "HANDS ON" : "HANDS ON · " + mode.uppercased(), .systemRed)
        panel.orderFrontRegardless()
    }

    func hide() {
        isOn = false
        hideTimer?.invalidate()
        panel.orderOut(nil)
    }

    /// A short grey message for problems. With `thenBack`, returns to "HANDS ON".
    func flash(_ message: String, thenBack: Bool = false) {
        draw(message, NSColor(white: 0.15, alpha: 1))
        panel.orderFrontRegardless()
        hideTimer?.invalidate()
        hideTimer = Timer.scheduledTimer(withTimeInterval: 5, repeats: false) { [weak self] _ in
            guard let self else { return }
            thenBack && self.isOn ? self.showOn() : self.hide()
        }
    }

    func draw(_ message: String, _ color: NSColor) {
        text.stringValue = message
        text.sizeToFit()
        let size = NSSize(width: ceil(text.frame.width) + 24, height: 26)
        text.setFrameOrigin(NSPoint(x: 12, y: (size.height - text.frame.height) / 2))
        pill.layer?.backgroundColor = color.cgColor
        pill.layer?.cornerRadius = size.height / 2
        let area = (NSScreen.screens.first ?? NSScreen.main)?.visibleFrame ?? .zero
        panel.setFrame(NSRect(x: area.maxX - size.width - 12, y: area.maxY - size.height - 8,
                              width: size.width, height: size.height), display: true)
    }
}
