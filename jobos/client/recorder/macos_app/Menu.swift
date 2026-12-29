// The icon in the menu bar of a Mac, with its menu.
//
// The Python program of the icon decides what both show and what a click does
// (jobos/client/icon_menu.py), and this file draws it. It knows none of the menu's words. The two
// exchange lines with one JSON object each. Those about the menu are:
//
//   {"show": {"state": "paused", "menu": [["text", "key", [...]], ...]}}      to this program
//   {"chosen": "pause 1800"}                                                  from it
//
// An item of the menu is its text, its key and the items of the menu below it. One without a key
// says something or has a menu below it, and one without a text is the line between two groups.
// {"chosen": "open"} says that the menu is about to be seen, and the Python program answers with a
// new line to show.
//
// Everything here runs on the main queue.

import AppKit

final class StatusItem: NSObject, NSMenuDelegate {
    /// The system's symbol for each state. The menu bar gives all of them its own color, so it is
    /// their shape that tells them apart. At the size that they have there, an eye with a ring
    /// around it looks like the disc of `recording`.
    static let symbols = ["recording": "record.circle", "left_out": "eye.slash",
                          "paused": "pause.circle", "cannot": "exclamationmark.triangle",
                          "stopped": "circle"]

    /// How long an opening menu waits for the newest state. The answer comes within some
    /// milliseconds, and where none comes the menu shows what it knows.
    static let openSeconds = 0.5

    /// How long a bubble stands under the icon, and how wide its text is.
    static let bubbleSeconds = 12.0
    static let bubbleWidth: CGFloat = 320

    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    /// The bubble with the last word, and the window that it hangs on.
    private(set) var bubble: NSPopover?
    private(set) var hook: NSWindow?

    private let send: ([String: Any]) -> Void
    private var state = ""
    private var items: [Any] = []
    private var isAnswered = false
    /// The last word that macOS did not show, and beside it what came of the last click.
    private var word: Word?
    private var answer: Word?

    /// A word that the icon says itself. The menu opens with it `once`, or until JobOS records again.
    private struct Word {
        let title: String
        let text: String
        let once: Bool
    }

    /// `send` takes the object of each line for the Python program.
    init(send: @escaping ([String: Any]) -> Void) {
        self.send = send
        super.init()
        menu.delegate = self
        item.menu = menu
    }

    /// Whether the icon shows that the screen is recorded, which can be two seconds old. macOS shows no
    /// notification while it is recorded unless the person has allowed that in System Settings, and it
    /// does not say so to the program that gave one (seen on macOS 27.2).
    var records: Bool { state == "recording" || state == "left_out" }

    /// Show a state and its menu: the object of a line `show`. A menu that is open stays as it is,
    /// so that no item moves away under the pointer.
    func show(_ shown: [String: Any]) {
        state = shown["state"] as? String ?? ""
        items = shown["menu"] as? [Any] ?? []
        isAnswered = true
        // What was said because nothing was recorded is over once JobOS records again.
        if records, word?.once == false { word = nil }
        draw()
    }

    /// Say a word of which macOS was asked for a notification, where the person does not see that one:
    /// they have not allowed it (`isRefused`), or the screen is recorded. What came of a click (`keep`)
    /// is said always. After a deletion macOS records again and holds the notification back while the
    /// icon still shows the pause.
    ///
    /// A bubble under the icon has the word for some seconds, and the menu opens with it: once if it
    /// came of a click or was said while JobOS recorded, and otherwise until JobOS records again. For
    /// so long the bar also says in words that nothing is recorded.
    func say(_ title: String, _ text: String, keep: Bool, isRefused: Bool) {
        guard keep || isRefused || records else { return }
        // The line with the state that belongs to this word can be the next one.
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [self] in
            let said = Word(title: title, text: text, once: keep || records)
            if keep { answer = said } else { word = said }
            draw()
            // The bubble points at the icon, which moves first where the text beside it is new.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { [self] in
                showBubble(title, text)
            }
        }
    }

    private func draw() {
        guard let button = item.button else { return }
        let sentence = (items.first as? [Any])?.first as? String ?? ""
        button.image = NSImage(systemSymbolName: StatusItem.symbols[state] ?? "circle",
                               accessibilityDescription: sentence)
        button.imagePosition = .imageLeading
        button.title = word?.once == false ? "not recording" : ""
        button.toolTip = sentence
        // VoiceOver reads this in the place of the text above, which says less.
        button.setAccessibilityLabel(sentence)
    }

    // MARK: - the menu

    /// macOS calls this when the menu is about to be seen, by a click or from the keyboard. What is
    /// shown was right two seconds ago at the worst, and a pause can have ended since.
    func menuNeedsUpdate(_ menu: NSMenu) {
        closeBubble()
        isAnswered = false
        send(["chosen": "open"])
        let end = Date(timeIntervalSinceNow: StatusItem.openSeconds)
        while !isAnswered, end.timeIntervalSinceNow > 0 {
            RunLoop.current.run(mode: .default, before: end)
        }
        menu.removeAllItems()
        for said in [answer, word].compactMap({ $0 }) {
            fill(menu, [[said.title, "", [Any]()], [said.text, "", [Any]()], ["", "", [Any]()]])
        }
        answer = nil
        if word?.once == true { word = nil }
        fill(menu, items)
    }

    private func fill(_ menu: NSMenu, _ items: [Any]) {
        menu.autoenablesItems = false
        for one in items {
            guard let one = one as? [Any], one.count == 3, let text = one[0] as? String,
                  let key = one[1] as? String, let below = one[2] as? [Any] else { continue }
            if text.isEmpty {
                menu.addItem(.separator())
                continue
            }
            let entry = NSMenuItem(title: text, action: nil, keyEquivalent: "")
            if !key.isEmpty {
                entry.target = self
                entry.action = #selector(choose)
                entry.representedObject = key
            } else if !below.isEmpty {
                let submenu = NSMenu()
                fill(submenu, below)
                entry.submenu = submenu
            } else {
                entry.isEnabled = false
                // macOS writes an item that cannot be chosen in a gray that is too pale for a
                // sentence, and takes no other color for it. In a view of its own it does.
                let label = NSTextField(labelWithString: StatusItem.lines(text)
                    .joined(separator: "\n"))
                label.font = .menuFont(ofSize: 0)
                label.textColor = .labelColor
                let view = StatusItem.room(around: label, sides: 16, ends: 3)
                view.frame.size = view.fittingSize
                entry.view = view
            }
            menu.addItem(entry)
        }
    }

    @objc private func choose(_ entry: NSMenuItem) {
        guard let key = entry.representedObject as? String else { return }
        send(["chosen": key])
    }

    /// A sentence in lines of at most `most` characters. A menu is as wide as its widest item, and
    /// one that says something can have more than two hundred characters.
    static func lines(_ text: String, _ most: Int = 64) -> [String] {
        var lines: [String] = []
        for word in text.split(separator: " ") {
            if let last = lines.last, last.count + 1 + word.count <= most {
                lines[lines.count - 1] = "\(last) \(word)"
            } else {
                lines.append(String(word))
            }
        }
        return lines
    }

    /// A view that holds `view` with so much room at its sides, and above and below it.
    private static func room(around view: NSView, sides: CGFloat, ends: CGFloat) -> NSView {
        let room = NSView()
        view.translatesAutoresizingMaskIntoConstraints = false
        room.addSubview(view)
        NSLayoutConstraint.activate([
            view.leadingAnchor.constraint(equalTo: room.leadingAnchor, constant: sides),
            room.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: sides),
            view.topAnchor.constraint(equalTo: room.topAnchor, constant: ends),
            room.bottomAnchor.constraint(equalTo: view.bottomAnchor, constant: ends)])
        return room
    }

    // MARK: - the bubble

    private func showBubble(_ title: String, _ text: String) {
        guard let place = item.button?.window?.frame else { return }
        let head = NSTextField(labelWithString: title)
        head.font = .boldSystemFont(ofSize: NSFont.systemFontSize)
        let body = NSTextField(wrappingLabelWithString: text)
        // The bubble would otherwise be as wide as the title and cut the text off.
        body.preferredMaxLayoutWidth = StatusItem.bubbleWidth
        body.widthAnchor.constraint(equalToConstant: StatusItem.bubbleWidth).isActive = true
        let both = NSStackView(views: [head, body])
        both.orientation = .vertical
        both.alignment = .leading
        both.spacing = 4
        let holder = NSViewController()
        holder.view = StatusItem.room(around: both, sides: 14, ends: 12)
        closeBubble()
        // The bubble hangs on a window that nobody sees, a line right below the icon. While one
        // hangs on the icon itself, macOS opens no menu at a click there. A window over the icon
        // would have to let every click through, and the bubble would then do the same: a click on
        // it would arrive at what lies behind.
        let line = NSRect(x: place.minX, y: place.minY - 1, width: place.width, height: 1)
        let hook = NSPanel(contentRect: line, styleMask: [.borderless, .nonactivatingPanel],
                           backing: .buffered, defer: false)
        hook.isReleasedWhenClosed = false
        hook.isOpaque = false
        hook.backgroundColor = .clear
        hook.level = .statusBar
        hook.collectionBehavior = [.canJoinAllSpaces, .stationary]
        hook.orderFrontRegardless()
        let bubble = NSPopover()
        bubble.animates = false     // it goes with its window
        bubble.contentViewController = holder
        let view = hook.contentView!
        bubble.show(relativeTo: view.bounds, of: view, preferredEdge: .minY)
        (self.bubble, self.hook) = (bubble, hook)
        follow(hook)
        // VoiceOver reads a notification out by itself, and a bubble only when it is asked to. It
        // hears a program that is not in front only once it has noticed the program's bubble.
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
            guard bubble.isShown else { return }
            NSAccessibility.post(
                element: NSApplication.shared, notification: .announcementRequested,
                userInfo: [.announcement: "\(title). \(text)",
                           .priority: NSAccessibilityPriorityLevel.high.rawValue])
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + StatusItem.bubbleSeconds) { [self] in
            if self.bubble === bubble { closeBubble() }
        }
    }

    /// Keep the window of the bubble under the icon for as long as it stands. macOS puts a sign of its
    /// own beside the icon when a recording begins, and the icon moves by the width of that. The
    /// bubble goes with its window.
    private func follow(_ hook: NSWindow) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { [self] in
            guard hook.isVisible, let place = item.button?.window?.frame else { return }
            hook.setFrameOrigin(NSPoint(x: place.minX, y: place.minY - 1))
            follow(hook)
        }
    }

    private func closeBubble() {
        bubble?.close()
        hook?.close()
    }
}
