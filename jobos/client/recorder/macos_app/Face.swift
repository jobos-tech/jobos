// The face of JobOS's icon on a Mac: what macOS lets an application do alone.
//
// The program of the icon is Python (jobos/client/icon.py). It decides when something is said, and
// has the words for it. This application starts it as its child and exchanges lines of one JSON
// object each with it:
//
//   {"say": {"title": "...", "text": "...", "keep": true}}
//                                               to this program: give a notification. `keep` marks
//                                               what came of a click, which the icon says as well
//   {"ask": true}                               to it, once: have macOS ask the person whether it may
//                                               show the notifications of this application
//   {"show": {...}}                             to it: the icon and its menu (Menu.swift, where the
//                                               line that answers it is, too)
//   {"idle": 3.2}                               from it, every fifteen seconds: those since the last
//                                               key or movement of the mouse
//   {"place": true}                             from it, once: the menu bar has a place for an icon
//   {"notifications": "allowed"}                from it, at the start and when it changes: whether
//                                               macOS shows the notifications of this application.
//                                               "unasked" until macOS has asked the person, "asked"
//                                               while its question stands unanswered, and "refused"
//                                               where the person has said no
//
// Either program ends when the other one has.

import AppKit
import UserNotifications

final class Face: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    /// How often the age of the last key is told.
    static let tellSeconds = 15.0

    private let center = UNUserNotificationCenter.current()
    private let reads: Int32
    private let writes: Int32
    private var rest = Data()
    private var notifications = ""
    /// Whether the question of macOS waits for the person.
    private var asks = false
    /// The icon in the menu bar. It is there once the first line tells what it shows.
    private lazy var icon = StatusItem { [self] line in send(line) }

    /// The ends of the two pipes to the program of the icon.
    init(_ reads: Int32, _ writes: Int32) {
        self.reads = reads
        self.writes = writes
        super.init()
        center.delegate = self
    }

    func begin() {
        let lines = DispatchSource.makeReadSource(fileDescriptor: reads, queue: .main)
        lines.setEventHandler { [self] in
            var bytes = [UInt8](repeating: 0, count: 65536)
            let count = read(reads, &bytes, bytes.count)
            // The end of the lines is that of the child, which ends this program (`start`).
            if count <= 0 { return lines.cancel() }
            rest.append(contentsOf: bytes[..<count])
            while let end = rest.firstIndex(of: 10) {
                take(rest[..<end])
                rest = Data(rest[(end + 1)...])
            }
        }
        lines.resume()
        send(["place": true])
        let clock = DispatchSource.makeTimerSource(queue: .main)
        clock.schedule(deadline: .now(), repeating: Face.tellSeconds)
        clock.setEventHandler { [self] in
            // Of any kind, for which the system's headers have a number and no name in Swift.
            let any = CGEventType(rawValue: ~0)!
            send(["idle": CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: any)])
            look()
        }
        clock.resume()
        kept += [lines, clock]
    }

    /// Have macOS ask the person, which it does once for an application. Its question waits for as
    /// long as this program runs. If the program ends before the answer, macOS takes that for a no.
    private func ask() {
        asks = true
        look()
        center.requestAuthorization(options: [.alert]) { _, _ in
            DispatchQueue.main.async { [self] in
                asks = false
                look()
            }
        }
    }

    /// Tell whether macOS shows the notifications of this application, if that has changed. The
    /// person can change it at any time in System Settings. The settings call an application denied
    /// while its question waits as well, so they do not tell the two apart.
    private func look() {
        center.getNotificationSettings { settings in
            let shown = settings.authorizationStatus == .authorized && settings.alertStyle != .none
            let isNew = settings.authorizationStatus == .notDetermined
            DispatchQueue.main.async { [self] in
                let now = shown ? "allowed" : asks ? "asked" : isNew ? "unasked" : "refused"
                if now == notifications { return }
                notifications = now
                send(["notifications": now])
            }
        }
    }

    private func take(_ line: Data) {
        guard let line = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { return }
        if let shown = line["show"] as? [String: Any] { icon.show(shown) }
        if line["ask"] as? Bool == true { ask() }
        if let said = line["say"] as? [String: Any],
           let title = said["title"] as? String, let text = said["text"] as? String {
            say(title, text, keep: said["keep"] as? Bool ?? false)
        }
    }

    private func say(_ title: String, _ text: String, keep: Bool) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = text
        center.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)) { error in
            DispatchQueue.main.async { [self] in
                icon.say(title, text, keep: keep, isRefused: error != nil || notifications != "allowed")
            }
        }
    }

    private func send(_ line: [String: Any]) {
        guard var bytes = try? JSONSerialization.data(withJSONObject: line) else { return }
        bytes.append(10)
        bytes.withUnsafeBytes { all in
            var at = all.baseAddress!, left = all.count
            while left > 0 {
                let count = write(writes, at, left)
                if count < 0 && errno == EINTR { continue }
                if count <= 0 { return }
                at += count
                left -= count
            }
        }
    }

    /// Without this macOS keeps the notification of an application that is in front to itself, as
    /// this one is while its menu is open.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler show: @escaping (UNNotificationPresentationOptions) -> Void) {
        show([.banner, .list])
    }

    /// A click on a notification puts this application in front, which has no window. The one that
    /// the person was working in gets the keyboard back.
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        DispatchQueue.main.async { NSApp.hide(nil) }
        done()
    }

    /// macOS has this application quit when it may record the screen since a moment ago ("Quit &
    /// Reopen"). launchd starts the icon again after a status that is not 0.
    func applicationWillTerminate(_ notification: Notification) {
        exit(1)
    }
}

/// Run `command`, the program of the icon, and be its face until it has ended.
func face(_ command: [String]) -> Never {
    signal(SIGPIPE, SIG_IGN)        // a child that has ended is seen by its end
    var input: [Int32] = [0, 0], output: [Int32] = [0, 0]
    var files: posix_spawn_file_actions_t?
    guard pipe(&input) == 0, pipe(&output) == 0, posix_spawn_file_actions_init(&files) == 0
    else { fail("no pipe to the program of the icon: \(String(cString: strerror(errno)))") }
    posix_spawn_file_actions_adddup2(&files, input[0], 0)
    posix_spawn_file_actions_adddup2(&files, output[1], 1)
    for end in input + output { posix_spawn_file_actions_addclose(&files, end) }
    start(command, &files)
    close(input[0])
    close(output[1])
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let face = Face(output[0], input[1])
    app.delegate = face
    kept.append(face)
    // Else macOS can hold the clock of a program back that has no window.
    kept.append(ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep,
                                                      reason: "JobOS says when nothing is recorded"))
    face.begin()
    app.run()
    exit(0)
}
