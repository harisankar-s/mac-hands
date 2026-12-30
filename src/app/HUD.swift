import AppKit

/// The glowing hand and cursor ring. It draws lines from the hand's points;
/// the camera picture itself is never shown. It takes no clicks and no focus.
final class HUD {
    private let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                                backing: .buffered, defer: true)
    let canvas = NSView()
    private let bones = CAShapeLayer(), joints = CAShapeLayer(), ring = CAShapeLayer(), core = CAShapeLayer()

    private static let lines = [[0, 1, 2, 3, 4], [0, 5, 6, 7, 8], [5, 9, 10, 11, 12], [9, 13, 14, 15, 16],
                                [13, 17, 18, 19, 20], [0, 17]]
    private static let cyan = NSColor(red: 0.30, green: 0.88, blue: 1.0, alpha: 1)
    private static let gold = NSColor(red: 1.0, green: 0.76, blue: 0.28, alpha: 1)

    init() {
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        canvas.wantsLayer = true
        for l in [bones, joints, ring, core] {
            l.fillColor = nil
            l.lineCap = .round
            l.lineJoin = .round
            l.shadowOffset = .zero
            l.shadowOpacity = 0.9
            l.shadowRadius = 6
            canvas.layer?.addSublayer(l)
        }
        bones.lineWidth = 2
        bones.opacity = 0.55
        joints.opacity = 0.8
        ring.lineWidth = 2.5
        panel.contentView = canvas
    }

    func show() {
        panel.setFrame(NSScreen.screens.first?.frame ?? .zero, display: true)
        clear()
        panel.orderFrontRegardless()
    }

    func hide() { panel.orderOut(nil) }

    func clear() { for l in [bones, joints, ring, core] { l.path = nil } }

    /// `hands` holds 21 points per hand, measured from the cursor, y down.
    func draw(_ hands: [[CGPoint]], cursor: CGPoint, mode: String, pressed: Bool) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        defer { CATransaction.commit() }
        guard !hands.isEmpty else { return clear() }

        let height = canvas.bounds.height
        let at = CGPoint(x: cursor.x, y: height - cursor.y)
        let active = pressed || mode != "point"
        let color = (active ? Self.gold : Self.cyan).cgColor
        for l in [bones, joints, ring, core] {
            l.strokeColor = color
            l.shadowColor = color
        }
        joints.fillColor = color
        core.fillColor = pressed ? color : nil

        let bonePath = CGMutablePath(), jointPath = CGMutablePath()
        for hand in hands where hand.count == 21 {
            let p = hand.map { CGPoint(x: at.x + $0.x, y: at.y - $0.y) }
            for line in Self.lines { bonePath.addLines(between: line.map { p[$0] }) }
            for q in p { jointPath.addEllipse(in: CGRect(x: q.x - 2, y: q.y - 2, width: 4, height: 4)) }
        }
        bones.path = bonePath
        joints.path = jointPath
        let r: CGFloat = pressed ? 13 : 22
        ring.path = CGPath(ellipseIn: CGRect(x: at.x - r, y: at.y - r, width: 2 * r, height: 2 * r), transform: nil)
        core.path = pressed ? CGPath(ellipseIn: CGRect(x: at.x - 5, y: at.y - 5, width: 10, height: 10), transform: nil) : nil
    }
}
