#if os(macOS)
import AppKit
import AVFoundation

private final class TranscriptRecoveryWindow: NSPanel {
    override var canBecomeKey: Bool { true }
}

@MainActor
final class TranscriptPanel: NSObject {
    private let panel: TranscriptRecoveryWindow
    private let textView = NSTextView()
    private let explanation = NSTextField(wrappingLabelWithString: "")
    private let previewHeight: NSLayoutConstraint
    var onCopy: ((String) -> Bool)?

    override init() {
        panel = TranscriptRecoveryWindow(contentRect: NSRect(x: 0, y: 0, width: 460, height: 240),
                                        styleMask: [.titled, .closable, .nonactivatingPanel],
                                        backing: .buffered, defer: false)
        let scroll = NSScrollView()
        previewHeight = scroll.heightAnchor.constraint(equalToConstant: 58)
        super.init()
        panel.title = "Voicepad · Transcript"
        panel.isReleasedWhenClosed = false
        panel.hidesOnDeactivate = false
        panel.becomesKeyOnlyIfNeeded = true
        panel.backgroundColor = VoicepadPalette.paper
        let heading = NSTextField(labelWithString: "Your transcript")
        heading.font = NSFont(name: "Georgia", size: 25) ?? .systemFont(ofSize: 25, weight: .semibold)
        heading.textColor = VoicepadPalette.ink
        textView.isEditable = false
        textView.isSelectable = true
        textView.isRichText = false
        textView.font = .systemFont(ofSize: 15)
        textView.textColor = VoicepadPalette.ink
        textView.insertionPointColor = VoicepadPalette.ink
        textView.backgroundColor = VoicepadPalette.ivory
        textView.drawsBackground = true
        textView.textContainerInset = NSSize(width: 16, height: 14)
        textView.autoresizingMask = [.width]
        textView.isVerticallyResizable = true
        textView.isHorizontallyResizable = false
        textView.textContainer?.widthTracksTextView = true
        textView.setAccessibilityLabel("Transcribed text")
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.borderType = .noBorder
        scroll.backgroundColor = VoicepadPalette.ivory
        scroll.documentView = textView
        let copy = NSButton(title: "Copy transcript", target: self, action: #selector(copyText))
        copy.setAccessibilityLabel("Copy transcript to clipboard")
        copy.bezelStyle = .rounded
        copy.contentTintColor = VoicepadPalette.accent
        copy.font = .systemFont(ofSize: 13, weight: .semibold)
        let dismiss = NSButton(title: "Dismiss", target: self, action: #selector(dismissPanel))
        dismiss.bezelStyle = .rounded
        dismiss.keyEquivalent = "\u{1b}"
        let actions = NSStackView(views: [dismiss, copy])
        actions.orientation = .horizontal
        actions.spacing = 8
        explanation.font = .systemFont(ofSize: 13)
        explanation.textColor = VoicepadPalette.muted
        let stack = NSStackView(views: [heading, explanation, scroll])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false
        panel.contentView?.addSubview(stack)
        if let content = panel.contentView {
            actions.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(actions)
            NSLayoutConstraint.activate([
                stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 24),
                stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
                stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 22),
                scroll.widthAnchor.constraint(equalTo: stack.widthAnchor),
                explanation.widthAnchor.constraint(equalTo: stack.widthAnchor),
                previewHeight,
                actions.topAnchor.constraint(equalTo: stack.bottomAnchor, constant: 14),
                actions.trailingAnchor.constraint(equalTo: stack.trailingAnchor)
            ])
        }
    }

    func setTranscript(_ text: String, message: String, show: Bool) {
        textView.string = text
        explanation.stringValue = show ? message
            .replacingOccurrences(of: "No focused editable field was captured.", with: "Voicepad couldn’t find a text field to paste into.")
            .replacingOccurrences(of: " Use Copy Last Transcript.", with: "") : "Ready to copy whenever you need it."
        textView.scrollRangeToVisible(NSRange(location: 0, length: 0))
        if show {
            resizeToFit()
            panel.orderFrontRegardless() // Blocked paste: visible recovery, without activation.
        }
        else { panel.orderOut(nil) } // Do not leave an earlier recovery window over typing.
    }

    func showExplicitly() {
        resizeToFit()
        NSApp.activate(ignoringOtherApps: true)
        panel.makeKeyAndOrderFront(nil)
    }

    private func resizeToFit() {
        let width: CGFloat = 460
        let font = textView.font ?? .systemFont(ofSize: 15)
        let sample = String(textView.string.prefix(2_000)) as NSString
        let textHeight = sample.boundingRect(with: NSSize(width: width - 104, height: 1_000),
                                            options: [.usesLineFragmentOrigin, .usesFontLeading],
                                            attributes: [.font: font]).height
        previewHeight.constant = min(230, max(58, ceil(textHeight) + 30))
        let detailSize = explanation.cell?.cellSize(forBounds: NSRect(x: 0, y: 0, width: width - 48, height: 1000)).height ?? 32
        let top = panel.frame.maxY
        panel.setContentSize(NSSize(width: width, height: 138 + max(18, ceil(detailSize)) + previewHeight.constant))
        if panel.isVisible {
            panel.setFrameTopLeftPoint(NSPoint(x: panel.frame.minX, y: top))
        } else {
            panel.center()
        }
    }

    func clear() { textView.string = ""; panel.orderOut(nil) }
    @objc private func dismissPanel() { panel.orderOut(nil) }
    @objc private func copyText() {
        guard onCopy?(textView.string) == true else {
            explanation.stringValue = "Couldn’t copy. You can still select the text and copy it manually."
            resizeToFit()
            return
        }
        panel.orderOut(nil)
    }
}

@MainActor
enum PermissionPresentation {
    /// Only this explicit menu action may request Input Monitoring.
    static func enableDoubleCommand() -> Bool {
        let alert = NSAlert()
        alert.messageText = "Enable Double-Command Detection"
        alert.informativeText = "Tap either Command key twice to start recording; repeat to stop and transcribe. Use the same physical key for both taps, with no other keys or mouse clicks. Each tap must be released within 0.3 seconds; the gap may be up to 0.35 seconds.\n\nThis requires Input Monitoring to observe modifier changes and reject mixed gestures. Voicepad does not log typing or suppress normal shortcuts. While listening, profile keys 0–9 are consumed only when handled and Accessibility permits suppression; click the nonactivating profile chips otherwise. Accessibility is separately required for automatic paste: Voicepad temporarily puts the transcript on the clipboard and requests standard Command-V in the original focused field, without submitting it. Release all modifier keys before paste.\n\nEnable Voicepad in System Settings → Privacy & Security → Input Monitoring. macOS may require quitting and reopening Voicepad. Then choose this menu item again to retry. Hold shortcuts and menu recording work without Input Monitoring."
        alert.addButton(withTitle: "Enable / Retry")
        alert.addButton(withTitle: "Open Input Monitoring Settings")
        alert.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            if !CGPreflightListenEventAccess() {
                _ = CGRequestListenEventAccess()
                if !CGPreflightListenEventAccess() { openPrivacy("Privacy_ListenEvent") }
            }
            return true
        case .alertSecondButtonReturn:
            openPrivacy("Privacy_ListenEvent")
            return true
        default: return false
        }
    }

    static func show() {
        let microphone: String
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: microphone = "Allowed"
        case .denied: microphone = "Denied"
        case .restricted: microphone = "Restricted by your administrator"
        case .notDetermined: microphone = "Not requested — start a recording to request access"
        @unknown default: microphone = "Unknown"
        }
        let alert = NSAlert()
        alert.messageText = "Voicepad Permissions"
        alert.informativeText = "Microphone (required): \(microphone).\n\nAccessibility (required for automatic paste and global profile number keys): \(TextInserter.isTrusted ? "Allowed" : "Not allowed"). Voicepad requests standard Command-V only when the original app and editable field remain focused. It never activates that app, presses Return or submits text. Protected fields are excluded. Recording and Copy work without Accessibility; menu recordings use Copy.\n\nClipboard: automatic paste temporarily replaces the clipboard with the transcript after saving all available representations in memory (up to 16 MB). It restores the saved clipboard after confirming text arrived, or after a two-second paste window when delivery cannot be read back, only if Voicepad still owns the clipboard. A newer copy is preserved. Recovery text remains in the VP menu. A very slow receiver may need manual recovery. Check the field before pasting again: an unconfirmed request may have arrived. There is no automatic retry.\n\nInput Monitoring (Double-Command only): \(CGPreflightListenEventAccess() ? "Allowed" : "Not allowed"). Use Enable Double-Command Detection… to request access or retry. Hold shortcuts and menu recording do not need it. Voicepad does not log typing or suppress normal shortcuts. While listening, profile keys 0–9 are consumed only when handled and Accessibility permits suppression; click the nonactivating profile chips otherwise. Escape outside Voicepad works only with Accessibility; Cancel is always in the menu and activity panel.\n\nMac sign-in stores a Voicepad device credential in Keychain. Browser and provider credentials are not stored in the app. Keep macOS security protections enabled."
        alert.addButton(withTitle: "Microphone Settings")
        alert.addButton(withTitle: "Accessibility Settings")
        alert.addButton(withTitle: "Close")
        NSApp.activate(ignoringOtherApps: true)
        let response = alert.runModal()
        if response == .alertFirstButtonReturn {
            openPrivacy("Privacy_Microphone")
        } else if response == .alertSecondButtonReturn {
            openPrivacy("Privacy_Accessibility")
        }
    }

    static func openPrivacy(_ section: String) {
        guard let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(section)") else { return }
        NSWorkspace.shared.open(url)
    }
}
#endif
