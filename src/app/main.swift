// Mac Hands: camera, hotkey, red label and mouse.
//
// All hand logic lives in ../gestures.py, so tuning it never changes this app.
// (Rebuilding the app makes macOS forget the permissions you gave it.)

import AppKit
import AVFoundation
import Carbon.HIToolbox

let frameWidth = 640, frameHeight = 360
let projectFolder = Bundle.main.bundleURL.deletingLastPathComponent()

struct Problem: Error { let text: String; init(_ text: String) { self.text = text } }

// MARK: - Hand finder (Python, no network, cannot write files)

final class Worker {
    private var process: Process?
    private var toWorker: FileHandle?
    private var fromWorker: Int32 = -1
    private var buffer = Data()

    private static let sandbox = """
    (version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (literal "/dev/null"))
    """

    func startIfNeeded() throws {
        if process?.isRunning == true { return }
        let python = projectFolder.appendingPathComponent(".venv/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            throw Problem("Setup missing. Open “Start Mac Hands”")
        }
        let p = Process(), input = Pipe(), output = Pipe()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/sandbox-exec")
        p.arguments = ["-p", Self.sandbox, python.path, "-B", "-s", "-E",
                       projectFolder.appendingPathComponent("src/worker.py").path]
        p.standardInput = input
        p.standardOutput = output
        p.standardError = Self.openLog()
        try p.run()
        try? input.fileHandleForReading.close()
        try? output.fileHandleForWriting.close()
        process = p
        toWorker = input.fileHandleForWriting
        outputPipe = output
        fromWorker = output.fileHandleForReading.fileDescriptor
        buffer.removeAll()
        // The first start can wait on a macOS permission question.
        do {
            guard try answer(within: 60) == "ready" else { throw Problem("Hand finder did not start") }
        } catch {
            stop()   // a half-started one would answer out of step later
            throw error
        }
    }
    private var outputPipe: Pipe?

    private static func openLog() -> FileHandle {
        let url = projectFolder.appendingPathComponent("mac-hands.log")
        let file = open(url.path, O_WRONLY | O_CREAT | O_TRUNC, 0o644)
        return file >= 0 ? FileHandle(fileDescriptor: file, closeOnDealloc: true) : .nullDevice
    }

    /// Safe from any thread: a waiting `answer` ends at once.
    func interrupt() { process?.terminate() }

    func stop() {
        process?.terminate()
        process = nil
        toWorker = nil
        outputPipe = nil
    }

    func ask(_ kind: String, _ numbers: [Double], _ pixels: Data = Data()) throws -> String {
        guard let toWorker, process?.isRunning == true else { throw Problem("Hand finder stopped") }
        var message = Data(kind.utf8)
        for n in numbers { withUnsafeBytes(of: n.bitPattern.littleEndian) { message.append(contentsOf: $0) } }
        message.append(pixels)
        try toWorker.write(contentsOf: message)
        return try answer(within: 5)
    }

    private func answer(within seconds: Double) throws -> String {
        let deadline = Date().addingTimeInterval(seconds)
        while true {
            if let end = buffer.firstIndex(of: 10) {
                let line = String(decoding: buffer[buffer.startIndex..<end], as: UTF8.self)
                buffer = Data(buffer[buffer.index(after: end)...])
                return line
            }
            var p = pollfd(fd: fromWorker, events: Int16(POLLIN), revents: 0)
            let left = Int32(max(0, deadline.timeIntervalSinceNow * 1000))
            guard poll(&p, 1, left) > 0 else { throw Problem("Hand finder is not answering") }
            var chunk = [UInt8](repeating: 0, count: 4096)
            let n = read(fromWorker, &chunk, chunk.count)
            guard n > 0 else { throw Problem("Hand finder stopped, see mac-hands.log") }
            buffer.append(contentsOf: chunk[0..<n])
        }
    }
}

// MARK: - Mouse

enum Mouse {
    private static let source: CGEventSource? = {
        let s = CGEventSource(stateID: .hidSystemState)
        s?.localEventsSuppressionInterval = 0   // your real mouse keeps working
        return s
    }()
    static var position: CGPoint { CGEvent(source: nil)?.location ?? .zero }

    private static var clicks: Int64 = 1
    /// Where we hold the left button down, if we do.
    private(set) static var held: CGPoint?

    private static func post(_ type: CGEventType, _ point: CGPoint, _ button: CGMouseButton = .left) {
        guard let e = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: point, mouseButton: button)
        else { return }
        e.flags = []   // a held Control key must not turn a pinch into a right click
        if type != .mouseMoved { e.setIntegerValueField(.mouseEventClickState, value: button == .left ? clicks : 1) }
        e.post(tap: .cghidEventTap)
    }
    static func move(to p: CGPoint) { post(.mouseMoved, p) }
    static func down(at p: CGPoint, clicks count: Int) {
        clicks = count == 2 ? 2 : 1
        held = p
        post(.leftMouseDown, p)
    }
    static func drag(to p: CGPoint) { if held != nil { held = p; post(.leftMouseDragged, p) } }
    static func up() { if let p = held { held = nil; post(.leftMouseUp, p) } }
    static func right(at p: CGPoint) {
        post(.rightMouseDown, p, .right)
        usleep(30_000)
        post(.rightMouseUp, p, .right)
    }
    static func scroll(_ amount: Int32) {
        let e = CGEvent(scrollWheelEvent2Source: source, units: .pixel, wheelCount: 1, wheel1: amount, wheel2: 0, wheel3: 0)
        e?.flags = []
        e?.post(tap: .cghidEventTap)
    }
}

// MARK: - Keys (only the ones listed here, whatever the hand finder sends)

enum Keys {
    /// Command stays down while the app switcher is open.
    private static var switching = false

    static func press(_ name: String) {
        switch name {
        case "zoom_in": key(kVK_ANSI_Equal, .maskCommand)
        case "zoom_out": key(kVK_ANSI_Minus, .maskCommand)
        case "app_next", "app_previous":
            if !switching { send(kVK_Command, true, .maskCommand) }
            switching = true
            key(kVK_Tab, name == "app_next" ? .maskCommand : [.maskCommand, .maskShift])
        case "app_done": letGo()
        case "volume_up": media(0)
        case "volume_down": media(1)
        case "mission_control":
            NSWorkspace.shared.openApplication(at: URL(fileURLWithPath: "/System/Applications/Mission Control.app"),
                                               configuration: .init())
        default: break
        }
    }
    static func letGo() {
        guard switching else { return }
        switching = false
        send(kVK_Command, false, [])
    }
    private static func key(_ code: Int, _ flags: CGEventFlags) {
        send(code, true, flags)
        send(code, false, flags)
    }
    private static func send(_ code: Int, _ down: Bool, _ flags: CGEventFlags) {
        let e = CGEvent(keyboardEventSource: CGEventSource(stateID: .hidSystemState),
                        virtualKey: CGKeyCode(code), keyDown: down)
        e?.flags = flags
        e?.post(tap: .cghidEventTap)
    }
    /// The keyboard's own volume keys, so macOS shows its volume display.
    private static func media(_ code: Int) {
        for state in [0xA, 0xB] {
            NSEvent.otherEvent(with: .systemDefined, location: .zero, modifierFlags: .init(rawValue: UInt(state << 8)),
                               timestamp: 0, windowNumber: 0, context: nil, subtype: 8,
                               data1: code << 16 | state << 8, data2: -1)?.cgEvent?.post(tap: .cghidEventTap)
        }
    }
}

// MARK: - Camera

final class Hands: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    private let control = DispatchQueue(label: "machands.control")
    private let frames = DispatchQueue(label: "machands.frames", qos: .userInteractive)
    private let lock = NSLock()
    private var on = false
    private var session: AVCaptureSession?
    private let worker = Worker()
    private var pixels = Data(count: frameWidth * frameHeight * 4)
    private var lastMove = CGPoint(x: -1, y: -1)
    var onProblem: (String) -> Void = { _ in }
    var onNote: (String) -> Void = { _ in }
    var onMode: (String) -> Void = { _ in }
    var onHands: ([[CGPoint]], CGPoint, Bool) -> Void = { _, _, _ in }
    private var drawsHands = false

    private var isOn: Bool {
        get { lock.withLock { on } }
        set { lock.withLock { on = newValue } }
    }

    /// The Mac's own camera; an iPhone is never picked while there is one.
    static func camera() -> AVCaptureDevice? {
        let find = { (t: [AVCaptureDevice.DeviceType]) in
            AVCaptureDevice.DiscoverySession(deviceTypes: t, mediaType: .video, position: .unspecified).devices.first
        }
        return find([.builtInWideAngleCamera]) ?? find([.external])
    }

    func prepare() { control.async { try? self.frames.sync { try self.worker.startIfNeeded() } } }

    func start(done: @escaping (_ speak: Bool, _ draw: Bool) -> Void) {
        isOn = true
        control.async {
            guard self.isOn else { return }   // turned off again before we got here
            do {
                let screen = CGDisplayBounds(CGMainDisplayID())
                let reply = try self.frames.sync { () -> String in
                    try self.worker.startIfNeeded()
                    return try self.worker.ask("S", [screen.width, screen.height])
                }
                let session = try self.session ?? self.makeSession()
                self.session = session
                let draw = reply.contains("hud=1")
                self.frames.sync { self.drawsHands = draw }
                session.startRunning()
                guard session.isRunning else { throw Problem("The camera did not start") }
                DispatchQueue.main.async {
                    done(reply.contains("speak=1"), draw)
                    let problem = reply.components(separatedBy: "problem=").dropFirst().joined(separator: "problem=")
                    if !problem.isEmpty { self.onNote(problem) }
                }
            } catch { self.fail(error) }
        }
    }

    func stop() {
        isOn = false   // at once: nothing moves the mouse after this
        control.async {
            self.session?.stopRunning()
            self.frames.sync { Mouse.up(); Keys.letGo() }   // never leave anything held
        }
    }

    func quit() {
        isOn = false
        worker.interrupt()
        control.sync {
            self.session?.stopRunning()
            self.frames.sync { Mouse.up(); Keys.letGo() }
        }
        worker.stop()
    }

    private func fail(_ error: Error) {
        isOn = false
        let text = (error as? Problem)?.text ?? error.localizedDescription
        control.async {
            self.session?.stopRunning()
            self.frames.sync { Mouse.up(); Keys.letGo(); self.worker.stop() }
        }
        DispatchQueue.main.async { self.onProblem(text) }
    }

    private func makeSession() throws -> AVCaptureSession {
        guard let device = Self.camera() else { throw Problem("No camera found") }
        // Center Stage pans to follow your face, which would move the cursor.
        AVCaptureDevice.centerStageControlMode = .app
        AVCaptureDevice.isCenterStageEnabled = false
        let s = AVCaptureSession()
        s.beginConfiguration()
        if s.canSetSessionPreset(.hd1280x720) { s.sessionPreset = .hd1280x720 }
        let input = try AVCaptureDeviceInput(device: device)
        let output = AVCaptureVideoDataOutput()
        output.alwaysDiscardsLateVideoFrames = true
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
                                kCVPixelBufferWidthKey as String: frameWidth,
                                kCVPixelBufferHeightKey as String: frameHeight]
        output.setSampleBufferDelegate(self, queue: frames)
        guard s.canAddInput(input), s.canAddOutput(output) else { throw Problem("The camera cannot be used") }
        s.addInput(input)
        s.addOutput(output)
        s.commitConfiguration()
        return s
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        guard isOn, let image = CMSampleBufferGetImageBuffer(sample) else { return }
        CVPixelBufferLockBaseAddress(image, .readOnly)
        let fits = CVPixelBufferGetWidth(image) == frameWidth && CVPixelBufferGetHeight(image) == frameHeight
        if fits, let base = CVPixelBufferGetBaseAddress(image) {
            let stride = CVPixelBufferGetBytesPerRow(image), row = frameWidth * 4
            pixels.withUnsafeMutableBytes { to in
                for y in 0..<frameHeight { memcpy(to.baseAddress! + y * row, base + y * stride, row) }
            }
        }
        CVPixelBufferUnlockBaseAddress(image, .readOnly)
        guard fits else { return fail(Problem("Unexpected camera picture size")) }

        let time = CMSampleBufferGetPresentationTimeStamp(sample).seconds, at = Mouse.position
        do { act(on: try worker.ask("F", [time, at.x, at.y], pixels)) } catch { if isOn { fail(error) } }
    }

    private func act(on answer: String) {
        var hands: [[CGPoint]] = []
        for part in answer.split(separator: ";").dropFirst() {
            let words = part.split(separator: " "), numbers = words.dropFirst().compactMap { Double($0) }
            guard isOn, let name = words.first else { return }
            if name == "key", words.count == 2 { Keys.press(String(words[1])); continue }
            if name == "mode", words.count == 2 { onMode(String(words[1])); continue }
            if name == "scroll", let n = numbers.first { Mouse.scroll(Int32(max(-2000, min(2000, n)))); continue }
            if name == "hand" {
                let points = stride(from: 0, to: numbers.count - 1, by: 2).map { CGPoint(x: numbers[$0], y: numbers[$0 + 1]) }
                hands = stride(from: 0, to: points.count - 20, by: 21).map { Array(points[$0..<$0 + 21]) }
                continue
            }
            guard numbers.count >= 2 else { continue }
            let p = CGPoint(x: numbers[0], y: numbers[1])
            switch name {
            case "down": Mouse.down(at: p, clicks: Int(numbers.last ?? 1))
            case "drag": Mouse.drag(to: p)
            case "up": Mouse.up()
            case "right": Mouse.right(at: p)
            case "move" where hypot(p.x - lastMove.x, p.y - lastMove.y) > 0.3:
                lastMove = p
                Mouse.move(to: p)
            default: break
            }
        }
        if drawsHands { onHands(hands, Mouse.held ?? Mouse.position, Mouse.held != nil) }
    }
}

// MARK: - App

final class App: NSObject, NSApplicationDelegate {
    private let hands = Hands()
    private let label = Label()
    private let hud = HUD()
    private let voice = AVSpeechSynthesizer()
    private var on = false, speaks = false, draws = false, mode = "point"
    private static let gestures = [
        "Point: move the cursor", "Pinch thumb + index: click (twice quickly: double-click)",
        "Hold that pinch and move: drag", "Pinch thumb + middle finger: right-click", "Two fingers up, move: scroll",
        "Three fingers up, move left or right: switch app", "Three fingers up, move up: Mission Control",
        "Little finger up, move: volume", "Pinch with both hands, pull apart or together: zoom", "Fist: rest",
    ]
    private var busy: NSObjectProtocol?
    private var status: NSStatusItem?
    private let toggleItem = NSMenuItem(title: "", action: #selector(toggle), keyEquivalent: "h")

    func applicationDidFinishLaunching(_ note: Notification) {
        signal(SIGPIPE, SIG_IGN)
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let menu = NSMenu()
        toggleItem.keyEquivalentModifierMask = [.control, .option]
        menu.addItem(toggleItem)
        let list = NSMenuItem(title: "Gestures", action: nil, keyEquivalent: "")
        list.submenu = NSMenu()
        for g in Self.gestures { list.submenu?.addItem(withTitle: g, action: nil, keyEquivalent: "") }
        menu.addItem(list)
        menu.addItem(withTitle: "Open Settings File", action: #selector(openSettings), keyEquivalent: "")
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Mac Hands", action: #selector(quit), keyEquivalent: "")
        for i in menu.items where i.submenu == nil { i.target = self }
        item.menu = menu
        status = item
        hands.onProblem = { [weak self] text in
            self?.turnOff()
            self?.label.flash(text)
        }
        hands.onMode = { [weak self] mode in
            DispatchQueue.main.async {
                guard let self, self.on else { return }
                self.mode = mode
                self.label.showOn(mode)
            }
        }
        hands.onHands = { [weak self] points, cursor, pressed in
            DispatchQueue.main.async {
                guard let self, self.on else { return }
                self.hud.draw(points, cursor: cursor, mode: self.mode, pressed: pressed)
            }
        }
        hands.onNote = { [weak self] text in self?.label.flash("Settings: " + text, thenBack: true) }
        setOn(false)
        if !registerHotkey({ [weak self] in self?.toggle() }) {
            label.flash("Control+Option+H is taken by another app")
        }
        // Never keep driving the mouse of a locked or sleeping Mac.
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(turnOff),
                                                          name: NSWorkspace.screensDidSleepNotification, object: nil)
        DistributedNotificationCenter.default().addObserver(self, selector: #selector(turnOff),
                                                            name: .init("com.apple.screenIsLocked"), object: nil)
        hands.prepare()
    }

    func applicationWillTerminate(_ note: Notification) { hands.quit() }

    private func say(_ text: String) {
        guard speaks else { return }
        let line = AVSpeechUtterance(string: text)
        line.voice = AVSpeechSynthesisVoice(language: "en-GB")
        voice.stopSpeaking(at: .immediate)
        voice.speak(line)
    }

    private func setOn(_ value: Bool) {
        if on != value { say(value ? "Hands online" : "Hands offline") }
        on = value
        mode = "point"
        value && draws ? hud.show() : hud.hide()
        toggleItem.title = value ? "Turn Hands Off" : "Turn Hands On"
        status?.button?.image = NSImage(systemSymbolName: value ? "hand.raised.fill" : "hand.raised",
                                        accessibilityDescription: value ? "Hands on" : "Hands off")
        value ? label.showOn() : label.hide()
        if value, busy == nil {
            busy = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .latencyCritical], reason: "Hands on")
        } else if !value, let b = busy {
            ProcessInfo.processInfo.endActivity(b)
            busy = nil
        }
    }

    private var starting = false
    private var attempt = 0   // so a cancelled start cannot finish a later one

    @objc func toggle() {
        if on || starting { return turnOff() }
        let ask = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        guard AXIsProcessTrustedWithOptions(ask) else {
            return label.flash("Allow Mac Hands to control this Mac, then try again")
        }
        starting = true
        attempt += 1
        let mine = attempt
        AVCaptureDevice.requestAccess(for: .video) { allowed in
            DispatchQueue.main.async {
                guard self.attempt == mine else { return }
                guard allowed else {
                    self.starting = false
                    return self.label.flash("Allow the camera for Mac Hands, then try again")
                }
                self.hands.start { speak, draw in
                    guard self.attempt == mine else { return }
                    self.starting = false
                    (self.speaks, self.draws) = (speak, draw)
                    self.setOn(true)
                }
            }
        }
    }

    @objc func turnOff() {
        starting = false
        attempt += 1
        hands.stop()
        setOn(false)
    }

    @objc func openSettings() { NSWorkspace.shared.open(projectFolder.appendingPathComponent("settings.toml")) }
    @objc func quit() { NSApp.terminate(nil) }
}

// MARK: - Hotkey (Control+Option+H, needs no permission)

private var hotkeyAction: () -> Void = {}

func registerHotkey(_ action: @escaping () -> Void) -> Bool {
    hotkeyAction = action
    var kind = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
    InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
        DispatchQueue.main.async { hotkeyAction() }
        return noErr
    }, 1, &kind, nil, nil)
    var ref: EventHotKeyRef?
    let id = EventHotKeyID(signature: 0x4D48_4E44, id: 1)
    return RegisterEventHotKey(UInt32(kVK_ANSI_H), UInt32(controlKey | optionKey), id,
                               GetApplicationEventTarget(), 0, &ref) == noErr
}

// MARK: - Start

/// `--check`: tests the setup without the camera, the mouse or any question.
func check() -> Int32 {
    signal(SIGPIPE, SIG_IGN)
    print("Camera to use:   \(Hands.camera()?.localizedName ?? "none found")")
    print("Hotkey free:     \(registerHotkey {} ? "yes" : "no, another app has Control+Option+H")")
    let worker = Worker()
    do {
        try worker.startIfNeeded()
        let begin = try worker.ask("S", [1512, 982])
        let blank = Data(count: frameWidth * frameHeight * 4)
        let t = Date()
        for i in 0..<30 { _ = try worker.ask("F", [Double(i) / 30, 0, 0], blank) }
        print("Settings:        \(begin)")
        print(String(format: "Hand finder:     works, %.0f ms a frame", Date().timeIntervalSince(t) * 1000 / 30))
        worker.stop()
        return 0
    } catch {
        print("Hand finder:     \((error as? Problem)?.text ?? "\(error)")")
        worker.stop()
        return 1
    }
}

if CommandLine.arguments.contains("--check") { exit(check()) }
let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
