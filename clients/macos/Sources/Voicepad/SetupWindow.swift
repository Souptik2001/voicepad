#if os(macOS)
import AppKit
import AVFoundation

enum VoicepadPalette {
    static let paper = adaptive(0xF5F2E9, 0x26211E)
    static let ivory = adaptive(0xFCFAF5, 0x332B26)
    static let ink = adaptive(0x302E29, 0xF5E9DF)
    static let muted = adaptive(0x706C62, 0xCDBCB0)
    static let accent = adaptive(0xA94F35, 0xF0AA8E)

    private static func adaptive(_ light: UInt32, _ dark: UInt32) -> NSColor {
        NSColor(name: nil) { appearance in
            let rgb = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? dark : light
            return NSColor(srgbRed: CGFloat((rgb >> 16) & 255) / 255,
                           green: CGFloat((rgb >> 8) & 255) / 255,
                           blue: CGFloat(rgb & 255) / 255, alpha: 1)
        }
    }
}

private final class SetupDocumentView: NSView {
    override var isFlipped: Bool { true }
}

@MainActor
final class SetupWindow: NSObject, NSWindowDelegate, NSTextFieldDelegate {
    private let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 590, height: 620),
                                  styleMask: [.titled, .closable], backing: .buffered, defer: false)
    private let address = NSTextField(string: "")
    private let serverStatus = NSTextField(wrappingLabelWithString: "")
    private let accountStatus = NSTextField(wrappingLabelWithString: "")
    private let microphoneStatus = NSTextField(wrappingLabelWithString: "")
    private let accessibilityStatus = NSTextField(wrappingLabelWithString: "")
    private let monitoringStatus = NSTextField(wrappingLabelWithString: "")
    private let finishButton = NSButton(title: "Done", target: nil, action: nil)
    private let connectButton = NSButton(title: "Connect", target: nil, action: nil)
    private let accountButton = NSButton(title: "Sign In in Browser", target: nil, action: nil)
    private let micButton = NSButton(title: "Allow Microphone", target: nil, action: nil)
    private let accessibilityButton = NSButton(title: "Open Settings", target: nil, action: nil)
    private let monitoringButton = NSButton(title: "Enable Double-Command", target: nil, action: nil)
    private let fallbackButton = NSButton(title: "Use Hold Shortcut", target: nil, action: nil)
    private let instructions = NSTextField(wrappingLabelWithString: "")
    var onConnect: ((String) -> Void)?
    var onAccount: (() -> Void)?
    var onMicrophone: (() -> Void)?
    var onAccessibility: (() -> Void)?
    var onMonitoring: (() -> Void)?
    var onHoldShortcut: (() -> Void)?
    var onRefresh: (() -> Void)?
    var onDone: (() -> Void)?
    var onVisibility: (() -> Void)?
    var isVisible: Bool { window.isVisible }
    private var ready = false
    private var dirty = false
    private var currentURL = ""
    private var accountAction = 0

    override init() {
        super.init()
        window.title = "Voicepad Setup"
        window.isReleasedWhenClosed = false
        window.delegate = self
        address.drawsBackground = true
        address.backgroundColor = VoicepadPalette.ivory
        address.textColor = VoicepadPalette.ink
        address.placeholderString = "https://your-server.example/voicepad/"
        address.setAccessibilityLabel("Voicepad server URL")
        address.delegate = self
        address.target = self
        address.action = #selector(connect)
        let title = NSTextField(labelWithString: "Set up Voicepad")
        title.font = NSFont(name: "Georgia", size: 30) ?? .systemFont(ofSize: 30, weight: .semibold)
        title.textColor = VoicepadPalette.ink
        let eyebrow = heading("VOICEPAD  /  SETUP")
        eyebrow.font = .systemFont(ofSize: 11, weight: .semibold)
        let intro = detail("Connect to your server, then choose how Voicepad records and pastes on this Mac.")
        wire(connectButton, #selector(connect))
        wire(accountButton, #selector(account))
        wire(micButton, #selector(microphone))
        wire(accessibilityButton, #selector(accessibility))
        wire(monitoringButton, #selector(monitoring))
        wire(fallbackButton, #selector(holdShortcut))
        wire(finishButton, #selector(done))
        let refreshButton = NSButton(title: "Recheck Setup", target: self, action: #selector(refresh))
        refreshButton.bezelStyle = .rounded
        let urlRow = row([address, connectButton])
        address.setContentHuggingPriority(.defaultLow, for: .horizontal)
        connectButton.setContentHuggingPriority(.required, for: .horizontal)
        let accountRow = row([accountButton])
        let stack = NSStackView(views: [eyebrow, title, intro, heading("1. Voicepad server"), urlRow, serverStatus,
                                       heading("2. Account"), accountStatus, accountRow,
                                       heading("3. macOS permissions"), section(microphoneStatus, micButton),
                                       section(accessibilityStatus, accessibilityButton), section(monitoringStatus, monitoringButton),
                                       row([fallbackButton]), instructions, row([refreshButton, finishButton])])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        stack.setCustomSpacing(5, after: eyebrow)
        for sectionEnd in [intro as NSView, serverStatus, accountRow] {
            stack.setCustomSpacing(19, after: sectionEnd)
        }
        stack.translatesAutoresizingMaskIntoConstraints = false
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = false
        scroll.backgroundColor = VoicepadPalette.paper
        scroll.drawsBackground = true
        let document = SetupDocumentView()
        scroll.documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(stack)
        window.contentView = scroll
        NSLayoutConstraint.activate([
            document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -24),
            stack.topAnchor.constraint(equalTo: document.topAnchor, constant: 21),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -21),
            urlRow.widthAnchor.constraint(equalTo: stack.widthAnchor)
        ])
        for field in [intro, serverStatus, accountStatus, microphoneStatus, accessibilityStatus, monitoringStatus, instructions] {
            style(field)
            field.widthAnchor.constraint(lessThanOrEqualTo: stack.widthAnchor, constant: -2).isActive = true
        }
        finishButton.isEnabled = false
    }

    func show(url: String) {
        if !isVisible {
            setAddress(url)
            window.center()
            window.makeFirstResponder(address)
        }
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        onVisibility?()
    }

    func setAddress(_ value: String) {
        currentURL = value
        address.stringValue = value
        dirty = false
        finishButton.isEnabled = ready
        accountButton.isEnabled = accountAction == 1 || accountAction == 2
    }

    func render(server: String, account: String, connecting: Bool, signInState: Int,
                microphone: AVAuthorizationStatus, microphoneRequesting: Bool, accessibility: Bool, monitoring: Bool,
                shortcut: String, doubleCommandSelected: Bool, shortcutArmed: Bool, canFinish: Bool) {
        serverStatus.stringValue = server
        accountStatus.stringValue = account
        address.isEnabled = !connecting && signInState != 2
        connectButton.isEnabled = address.isEnabled
        connectButton.title = connecting ? "Connecting…" : "Connect"
        accountAction = signInState
        accountButton.title = signInState == 2 ? "Cancel Sign-In" : "Sign In in Browser"
        accountButton.isEnabled = signInState == 2 || (signInState == 1 && !dirty)
        switch microphone {
        case .authorized: microphoneStatus.stringValue = "Microphone: Allowed. Required to record."
        case .denied: microphoneStatus.stringValue = "Microphone: Not allowed. Enable Voicepad in System Settings."
        case .restricted: microphoneStatus.stringValue = "Microphone: Restricted by macOS or your administrator."
        case .notDetermined: microphoneStatus.stringValue = "Microphone: Not yet requested. Required to record."
        @unknown default: microphoneStatus.stringValue = "Microphone: Cannot verify permission."
        }
        micButton.title = microphone == .notDetermined ? "Allow Microphone" : "Open Microphone Settings"
        micButton.isEnabled = !microphoneRequesting && microphone != .authorized && microphone != .restricted
        accessibilityStatus.stringValue = accessibility
            ? "Accessibility: Allowed. Voicepad can paste into the original field."
            : "Accessibility (optional): Enable Voicepad for automatic paste, or copy transcripts yourself. If Voicepad is missing in Settings, add it from Applications."
        accessibilityButton.isEnabled = !accessibility
        monitoringStatus.stringValue = monitoring
            ? "Input Monitoring: Allowed for Double-Command."
            : "Input Monitoring (optional): Enable for Double-Command, or use the hold shortcut."
        monitoringButton.title = monitoring ? "Use Double-Command" : "Enable Double-Command"
        monitoringButton.isEnabled = !(doubleCommandSelected && shortcutArmed)
        fallbackButton.isEnabled = doubleCommandSelected || !shortcutArmed
        instructions.stringValue = shortcutArmed
            ? "Your shortcut: \(shortcut). You can reopen this window from VP → Setup…"
            : "The shortcut isn’t armed yet. Pick a hold shortcut, or use Start Recording from the VP menu. If macOS asks, quit and reopen Voicepad after granting Input Monitoring."
        ready = canFinish && !connecting
        finishButton.isEnabled = ready && !dirty
    }

    func windowDidBecomeKey(_ notification: Notification) { onRefresh?() }
    func windowWillClose(_ notification: Notification) {
        // windowWillClose fires before isVisible changes.
        Task { @MainActor [weak self] in self?.onVisibility?() }
    }
    func controlTextDidChange(_ notification: Notification) {
        dirty = address.stringValue != currentURL
        finishButton.isEnabled = ready && !dirty
        accountButton.isEnabled = accountAction == 2 || (accountAction == 1 && !dirty)
    }
    @objc private func connect() { onConnect?(address.stringValue) }
    @objc private func account() { onAccount?() }
    @objc private func microphone() { onMicrophone?() }
    @objc private func accessibility() { onAccessibility?() }
    @objc private func monitoring() { onMonitoring?() }
    @objc private func holdShortcut() { onHoldShortcut?() }
    @objc private func refresh() { onRefresh?() }
    @objc private func done() { guard ready && !dirty else { return }; onDone?(); window.close() }

    private func heading(_ text: String) -> NSTextField {
        let label = NSTextField(labelWithString: text)
        label.font = .systemFont(ofSize: 14, weight: .semibold)
        label.textColor = VoicepadPalette.accent
        return label
    }
    private func detail(_ text: String) -> NSTextField { NSTextField(wrappingLabelWithString: text) }
    private func style(_ label: NSTextField) {
        label.font = .systemFont(ofSize: 12)
        label.textColor = VoicepadPalette.muted
    }
    private func wire(_ button: NSButton, _ action: Selector) {
        button.target = self
        button.action = action
        button.bezelStyle = .rounded
    }
    private func row(_ views: [NSView]) -> NSStackView {
        let stack = NSStackView(views: views)
        stack.orientation = .horizontal
        stack.alignment = .centerY
        stack.spacing = 8
        return stack
    }
    private func section(_ label: NSTextField, _ button: NSButton) -> NSStackView {
        let stack = NSStackView(views: [label, button])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 4
        return stack
    }
}
#endif
