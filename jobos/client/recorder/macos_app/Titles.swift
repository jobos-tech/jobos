// What the windows of some browsers say to a screen reader: whether they are private ones.
//
// The list of windows that macOS gives has a title for each. Firefox alone says there that a window
// is private. Safari, Chrome, Edge and Brave say it in the title that a screen reader hears, and
// macOS hands that one to a program only where the person has allowed what macOS 27 calls Device
// Control and Data Access, and an older one Accessibility.
//
// That permission reaches far beyond titles. **All that JobOS does with it is in this file:** it
// asks the browsers that the list has under `asked` for their windows, and each of those for its
// number and once for its title. It calls no other function of that kind, asks for no other
// attribute and asks no other program (tests/test_titles_mac.py reads the sources for that).
// macOS asks the person only where a command has this program do it (`JobOS titles`), and nobody
// looks whether it is allowed before they have said yes to the question that comes before that.
//
// Asking for more would cost the person something as well. Chrome gets every page ready for a
// screen reader, which makes the pages slower, once a program asks for the role of the application
// (seen with Chrome 159). For the windows and their titles it switches nothing on.

import AppKit
import ApplicationServices

/// By what a title is known for that of a private window: by how it ends, or by how it begins.
struct Marks: Equatable {
    var ends: [String] = [], starts: [String] = []

    init(_ fields: [String: [String]]) {
        ends = (fields["ends"] ?? []).filter { !$0.isEmpty }
        starts = (fields["starts"] ?? []).filter { !$0.isEmpty }
    }

    /// They are compared character by character, without the marks for the direction of writing.
    func are(in title: String) -> Bool {
        var scalars = String.UnicodeScalarView()
        scalars.append(contentsOf: title.unicodeScalars.filter {
            switch $0.value {
            case 0x200E, 0x200F, 0x202A...0x202E, 0x2066...0x2069: return false
            default: return true
            }
        })
        let bare = String(scalars)
        return ends.contains {
            bare.range(of: $0, options: [.literal, .anchored, .backwards]) != nil
        } || starts.contains { bare.range(of: $0, options: [.literal, .anchored]) != nil }
    }
}

/// What a window has said of itself to a screen reader. `notAsked` is one whose application is not
/// asked, and one without a title that has said nothing, as a menu.
enum Said { case notAsked, nothingYet, ordinary, itIsPrivate }

/// What a browser answers to the question for the titles of its windows.
enum Answer {
    case titles([CGWindowID: String])   // of those that it names, by the numbers of the windows
    case nothing                        // it is busy, or it hangs
    case refused                        // macOS does not let this program ask it
}

/// Asks the windows of the browsers under `asked` and keeps what each has said.
///
/// A window of these browsers is private or ordinary for as long as it is there, and says so with
/// the first title that it gives. So it is asked until it has given one and never again. What it
/// has said is kept by its number, also while it is on another space, where macOS lets it say
/// nothing.
///
/// No look waits for an answer, because a browser can be busy or hang. Each has a thread of its own
/// for its questions, and gets one at a time. What a judge does with a window that has not answered
/// is told there. For a browser that macOS does not let this program ask nobody waits: its windows
/// are like all others, until it answers.
///
/// It asks nothing of macOS itself, so that `JobOS judge` can take it through a story. Any thread
/// may call it.
final class Titles {
    /// Asks the process for the titles of these windows, and hands over what it answers.
    typealias Ask = (pid_t, Set<CGWindowID>, @escaping (Answer) -> Void) -> Void

    /// So many times a window that says nothing is asked quickly, and after that once a second. A
    /// sheet, as for opening a file, has a title in the list and never answers.
    static let quickly = 10
    /// So many seconds after it was refused a browser is asked again: the person can allow it at
    /// any time.
    static let refusedFor = 30.0
    /// The windows of a process that have said nothing yet, how often in a row they were asked, and
    /// when they are asked again.
    private struct Silent {
        let windows: Set<CGWindowID>, times: Int, next: Double
    }

    private let clock: () -> Double, ask: Ask
    private let lock = NSLock()             // around all that follows, and never while one asks
    private var asked: [String: Marks] = [:]
    private var said: [CGWindowID: (process: pid_t, what: Said)] = [:]
    private var asking: Set<pid_t> = []
    private var silent: [pid_t: Silent] = [:]
    private var refused: [String: Double] = [:]     // by the application, until when

    init(_ clock: @escaping () -> Double, _ ask: @escaping Ask) {
        (self.clock, self.ask) = (clock, ask)
    }

    /// The browsers that are asked from now on, each with its marks.
    func take(_ asked: [String: Marks]) {
        lock.withLock {
            if asked != self.asked { (self.asked, refused) = (asked, [:]) }
        }
    }

    /// Those of them that macOS lets this program ask, as far as one has shown it.
    var hears: [String] { lock.withLock { asked.keys.filter { refused[$0] == nil }.sorted() } }

    /// Forget what the windows of processes have said that do not run any more.
    func runs(_ processes: Set<pid_t>) {
        lock.withLock {
            said = said.filter { processes.contains($0.value.process) }
            silent = silent.filter { processes.contains($0.key) }
        }
    }

    /// The windows of a look, each with what it has said. Those that have said nothing are asked.
    /// Without a title a window is not: that is a menu or a tip.
    func told(_ windows: [Window]) -> [Window] {
        let open = lock.withLock { windows.filter { isToAsk($0) } }
        for (process, windows) in Dictionary(grouping: open, by: \.process) {
            let numbers = Set(windows.map(\.number)), app = windows[0].app.lowercased()
            guard let marks = begins(process, numbers, app) else { continue }
            ask(process, numbers) { self.answered(process, numbers, $0, app, marks) }
        }
        return known(windows)
    }

    private func isToAsk(_ window: Window) -> Bool {
        asked[window.app.lowercased()] != nil && said[window.number] == nil && !window.title.isEmpty
    }

    /// The same without a question, for windows that are not on the screen as well.
    func known(_ windows: [Window]) -> [Window] {
        lock.withLock {
            windows.map {
                let app = $0.app.lowercased()
                guard asked[app] != nil else { return $0 }
                var one = $0
                one.said = said[one.number]?.what
                    ?? (isToAsk(one) && refused[app] == nil ? .nothingYet : .notAsked)
                return one
            }
        }
    }

    /// The marks by which the answers are judged, where these windows of a process are asked now.
    /// Nil while a question is out, and until it is time for the next one.
    private func begins(_ process: pid_t, _ windows: Set<CGWindowID>, _ app: String) -> Marks? {
        lock.withLock {
            if asking.contains(process) || clock() < refused[app] ?? 0 { return nil }
            if let last = silent[process], windows.isSubset(of: last.windows), clock() < last.next {
                return nil
            }
            if asked[app] != nil { asking.insert(process) }
            return asked[app]
        }
    }

    private func answered(_ process: pid_t, _ windows: Set<CGWindowID>, _ answer: Answer,
                          _ app: String, _ marks: Marks) {
        lock.withLock {
            asking.remove(process)
            refused[app] = nil
            if case .refused = answer {
                refused[app] = clock() + Titles.refusedFor
                return
            }
            if case .titles(let titles) = answer {
                for (number, title) in titles where !title.isEmpty {
                    said[number] = (process, marks.are(in: title) ? .itIsPrivate : .ordinary)
                }
            }
            let left = windows.filter { said[$0] == nil }, last = silent[process]
            let times = last.map { left.isSubset(of: $0.windows) ? $0.times + 1 : 1 } ?? 1
            silent[process] = Silent(windows: left, times: times,
                                     next: clock() + (times < Titles.quickly ? 0.1 : 1))
        }
    }
}

// MARK: - what is asked of macOS

/// How long a browser has for one answer, before it is asked again.
let answerSeconds: Float = 1

/// The function by which macOS tells the number that a window has in its list. It is not a public
/// one, so a macOS can come without it. Nil there, and no browser is asked then.
private let windowNumber = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "_AXUIElementGetWindow")
    .map { unsafeBitCast($0, to: (@convention(c) (AXUIElement, UnsafeMutablePointer<CGWindowID>)
                                  -> AXError).self) }

/// Whether this macOS has what it takes to hear them, with the permission or without.
var canHearTitles: Bool { windowNumber != nil }

/// Whether macOS lets this program hear what windows say to a screen reader. One that has the
/// permission for some applications alone, as macOS 27.3 can give it, is refused by the others.
///
/// macOS 27.2 puts a program that looks here on the page of the permission in System Settings,
/// switched off, and a program that a terminal has started puts the terminal there. So nobody looks
/// before the person has said yes to JobOS's own question (`List.hearing`, `JobOS titles allowed`).
func hearsTitles() -> Bool { windowNumber != nil && AXIsProcessTrusted() }

/// Have macOS ask the person for that. The question stays when this program has ended.
func askForTitles() {
    let word = kAXTrustedCheckOptionPrompt.takeUnretainedValue()
    _ = AXIsProcessTrustedWithOptions([word: true] as CFDictionary)
}

/// What the browsers under `asked` say of these windows, by their numbers, for a command that shows
/// how it is at this moment.
func said(_ windows: [Window], _ asked: [String: Marks]) -> [CGWindowID: String] {
    var said: [CGWindowID: String] = [:]
    let theirs = windows.filter { asked[$0.app.lowercased()] != nil }
    for (process, windows) in Dictionary(grouping: theirs, by: \.process) {
        if case .titles(let titles) = titles(of: process, Set(windows.map(\.number))) {
            said.merge(titles) { $1 }
        }
    }
    return said
}

/// What a process says of these windows. An application does not name one on another space, nor a
/// sheet of a window.
func titles(of process: pid_t, _ wanted: Set<CGWindowID>) -> Answer {
    func value(_ of: AXUIElement, _ name: String) -> (CFTypeRef?, AXError) {
        AXUIElementSetMessagingTimeout(of, answerSeconds)
        var found: CFTypeRef?
        let error = AXUIElementCopyAttributeValue(of, name as CFString, &found)
        return (found, error)
    }
    let (windows, error) = value(AXUIElementCreateApplication(process), kAXWindowsAttribute)
    if error == .apiDisabled { return .refused }
    guard let windowNumber, let windows = windows as? [AXUIElement] else { return .nothing }
    var found: [CGWindowID: String] = [:]
    for window in windows {
        var number: CGWindowID = 0
        guard windowNumber(window, &number) == .success, wanted.contains(number) else { continue }
        let (title, error) = value(window, kAXTitleAttribute)
        if error == .cannotComplete { break }       // it hangs, and so it would with the next one
        found[number] = title as? String
    }
    return .titles(found)
}
