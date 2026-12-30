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

/// Asks the windows of the browsers under `asked` and keeps what each has said.
///
/// A window of these browsers is private or ordinary for as long as it is there, and says so with
/// the first title that it gives. So it is asked until it has given one and never again. What it
/// has said is kept by its number, also while it is on another space, where macOS lets it say
/// nothing.
///
/// No look waits for an answer, because a browser can be busy or hang. Each has a thread of its own
/// for its questions, and gets one at a time. What a judge does with a window that has not answered
/// is told there.
///
/// It asks nothing of macOS itself, so that `JobOS judge` can take it through a story. Any thread
/// may call it.
final class Titles {
    /// Asks the process for the titles of these windows, and hands over those that it gives, by
    /// their numbers. Nil where it gave no answer.
    typealias Ask = (pid_t, Set<CGWindowID>, @escaping ([CGWindowID: String]?) -> Void) -> Void

    /// So many times a window that says nothing is asked quickly, and after that once a second. A
    /// sheet, as for opening a file, has a title in the list and never answers.
    static let quickly = 10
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

    init(_ clock: @escaping () -> Double, _ ask: @escaping Ask) {
        (self.clock, self.ask) = (clock, ask)
    }

    /// The browsers that are asked from now on, each with its marks.
    func take(_ asked: [String: Marks]) { lock.withLock { self.asked = asked } }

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
        let told = known(windows)
        let open = Dictionary(grouping: told.filter { $0.said == .nothingYet }, by: \.process)
        for (process, windows) in open {
            let numbers = Set(windows.map(\.number))
            guard let marks = begins(process, numbers, windows[0].app) else { continue }
            ask(process, numbers) { self.answered(process, numbers, $0, marks) }
        }
        return told
    }

    /// The same without a question, for windows that are not on the screen as well.
    func known(_ windows: [Window]) -> [Window] {
        lock.withLock {
            windows.map {
                guard asked[$0.app.lowercased()] != nil else { return $0 }
                var one = $0
                one.said = said[one.number]?.what ?? (one.title.isEmpty ? .notAsked : .nothingYet)
                return one
            }
        }
    }

    /// The marks by which the answers are judged, where these windows of a process are asked now.
    /// Nil while a question is out, and until it is time for the next one.
    private func begins(_ process: pid_t, _ windows: Set<CGWindowID>, _ app: String) -> Marks? {
        lock.withLock {
            if asking.contains(process) { return nil }
            if let last = silent[process], windows.isSubset(of: last.windows), clock() < last.next {
                return nil
            }
            let marks = asked[app.lowercased()]
            if marks != nil { asking.insert(process) }
            return marks
        }
    }

    private func answered(_ process: pid_t, _ windows: Set<CGWindowID>,
                          _ titles: [CGWindowID: String]?, _ marks: Marks) {
        lock.withLock {
            asking.remove(process)
            for (number, title) in titles ?? [:] where !title.isEmpty {
                said[number] = (process, marks.are(in: title) ? .itIsPrivate : .ordinary)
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

/// Whether macOS lets this program hear what windows say to a screen reader.
func hearsTitles() -> Bool { windowNumber != nil && AXIsProcessTrusted() }

/// The titles of these windows of a process, by their numbers. An application does not name one on
/// another space, nor a sheet of a window. Nil where it does not answer.
func titles(of process: pid_t, _ wanted: Set<CGWindowID>) -> [CGWindowID: String]? {
    func value(_ of: AXUIElement, _ name: String) -> (CFTypeRef?, AXError) {
        AXUIElementSetMessagingTimeout(of, answerSeconds)
        var found: CFTypeRef?
        let error = AXUIElementCopyAttributeValue(of, name as CFString, &found)
        return (found, error)
    }
    let (windows, _) = value(AXUIElementCreateApplication(process), kAXWindowsAttribute)
    guard let windowNumber, let windows = windows as? [AXUIElement] else { return nil }
    var found: [CGWindowID: String] = [:]
    for window in windows {
        var number: CGWindowID = 0
        guard windowNumber(window, &number) == .success, wanted.contains(number) else { continue }
        let (title, error) = value(window, kAXTitleAttribute)
        if error == .cannotComplete { break }       // it hangs, and so it would with the next one
        found[number] = title as? String
    }
    return found
}
