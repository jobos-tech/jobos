// What the windows of some browsers have said of themselves: whether they are private ones.
//
// The list of windows that macOS gives has a title for each, and Firefox alone says there that a
// window is private. The others say it to whoever asks them, if the person has allowed that:
// Chrome, Edge and Brave to an Apple Event (Events.swift), and Safari to a screen reader
// (Titles.swift). This file decides whom to ask and when, and keeps the answers. It asks nothing of
// macOS itself, so that `JobOS judge` can take it through a story.

import AppKit

/// What a window has said of itself. `notAsked` is one whose application is not asked, and one
/// without a title that has said nothing, as a menu. `untold` is one of which nobody has said for
/// half a second what it is: it can be a private one.
enum Said { case notAsked, nothingYet, ordinary, itIsPrivate, untold }

/// What a browser answers to the question for its windows.
enum Answer {
    case titles([CGWindowID: String])   // what its windows say to a screen reader, or nothing yet
    case windows([Told], there: [There])    // all of them, and those in macOS's list after that
    case nothing                        // it is busy, or it hangs
    case gone                           // the process has ended, and macOS says nothing of it
    case refused                        // macOS does not let this program ask it
}

/// Asks the browsers under `asked` and `events` about their windows and keeps what each has said.
///
/// A window of these browsers is private or ordinary for as long as it is there. So it is asked
/// about until that is known and never again. What it has said is kept by its number, also while
/// it is on another space, where macOS lets it say nothing.
///
/// No look waits for an answer, because a browser can be busy or hang, and macOS can have put a
/// question to the person that nobody answers. Each has a thread of its own for its questions, and
/// gets one at a time. What a judge does with a window that has not answered is told there. For a
/// browser that macOS does not let this program ask nobody waits: its windows are like all others,
/// until it answers.
///
/// Any thread may call it.
final class Browsers {
    /// Asks the process about these windows, by an Apple Event or for what they say to a screen
    /// reader, and hands over what it answers.
    typealias Ask = (pid_t, Set<CGWindowID>, _ byEvent: Bool, @escaping (Answer) -> Void) -> Void

    /// So many times a window that says nothing is asked quickly, and after that once a second. A
    /// sheet, as for opening a file, has a title in the list, and no browser counts it among its
    /// windows.
    static let quickly = 10
    /// So many seconds after it was refused a browser is asked again: the person can allow it at
    /// any time.
    static let refusedFor = 30.0
    /// So many seconds the film waits for what a browser says of a new window. From then on the
    /// window is left out until it is known.
    static let untoldAfter = 0.5
    /// The windows of a process that have said nothing yet, how often in a row they were asked, and
    /// when they are asked again.
    private struct Silent {
        let windows: Set<CGWindowID>, times: Int, next: Double
    }

    private let clock: () -> Double, ask: Ask
    private let lock = NSLock()             // around all that follows, and never while one asks
    private var asked: [String: Marks] = [:], events: Set<String> = [], unheard: Set<String> = []
    private var said: [CGWindowID: (process: pid_t, what: Said)] = [:]
    // The windows that are not known, since when, and those of them that the browser does not count
    // among its windows.
    private var open: [CGWindowID: (process: pid_t, since: Double)] = [:]
    private var others: Set<CGWindowID> = []
    private var asking: Set<pid_t> = []
    private var silent: [pid_t: Silent] = [:]
    private var refused: [String: Double] = [:]     // by the application, until when
    private var allowed: Set<String> = []           // those that have answered once

    /// `last` is what `states` was when this program ran before.
    init(_ clock: @escaping () -> Double, last: [String: String] = [:], _ ask: @escaping Ask) {
        (self.clock, self.ask) = (clock, ask)
        refused = last.filter { $0.value == Permission.refused.rawValue }.mapValues { _ in 0 }
        allowed = Set(last.filter { $0.value == Permission.allowed.rawValue }.keys)
    }

    /// The browsers of this list are asked from now on. Where others are asked than before, one
    /// that was refused is asked again at once.
    func take(_ list: List) {
        lock.withLock {
            // macOS has just said that these may be heard. What it said last can be its no from
            // the moment when the Mac was shut down.
            for app in list.asked.keys where asked[app] == nil { refused[app] = nil }
            unheard = list.unheard
            if (list.asked, list.events) == (asked, events) { return }
            (asked, events) = (list.asked, list.events)
            refused = refused.mapValues { _ in 0 }
        }
    }

    /// For each of these browsers what macOS answered last to the question whether this program may
    /// ask it: `allowed`, `refused`, or `open` where it has not answered yet. That is so also for
    /// one that does not run now.
    var states: [String: String] {
        lock.withLock {
            var states = [String: Permission]()
            for app in unheard { states[app] = .refused }
            for app in asked.keys { states[app] = refused[app] == nil ? .allowed : .refused }
            for app in events {
                states[app] = refused[app] != nil ? .refused
                    : allowed.contains(app) ? .allowed : .open
            }
            return states.mapValues(\.rawValue)
        }
    }

    /// Forget what the windows of processes have said that do not run any more.
    func runs(_ processes: Set<pid_t>) {
        lock.withLock {
            said = said.filter { processes.contains($0.value.process) }
            silent = silent.filter { processes.contains($0.key) }
            open = open.filter { processes.contains($0.value.process) }
            others = others.filter { open[$0] != nil }
        }
    }

    /// The windows of a look, each with what it has said. Those that have said nothing are asked.
    /// Without a title a window is not: that is a menu or a tip.
    func told(_ windows: [Window]) -> [Window] {
        let new = lock.withLock {
            let new = windows.filter { isToAsk($0) }
            for one in new where open[one.number] == nil {
                open[one.number] = (one.process, clock())
            }
            return new
        }
        for (process, windows) in Dictionary(grouping: new, by: \.process) {
            let numbers = Set(windows.map(\.number)), app = windows[0].app.lowercased()
            guard let byEvent = begins(process, numbers, app) else { continue }
            ask(process, numbers, byEvent) { self.answered(process, numbers, $0, app) }
        }
        return known(windows)
    }

    private func isToAsk(_ window: Window) -> Bool {
        let app = window.app.lowercased()
        return (asked[app] != nil || events.contains(app)) && said[window.number] == nil
            && !window.title.isEmpty
    }

    /// The same without a question, for windows that are not on the screen as well.
    func known(_ windows: [Window]) -> [Window] {
        lock.withLock {
            windows.map {
                let app = $0.app.lowercased()
                guard asked[app] != nil || events.contains(app) else { return $0 }
                var one = $0
                one.said = said[one.number]?.what
                    ?? (isToAsk(one) && refused[app] == nil ? silence(one.number) : .notAsked)
                return one
            }
        }
    }

    /// What holds for a window that was asked about and has said nothing.
    private func silence(_ window: CGWindowID) -> Said {
        guard let since = open[window]?.since, !others.contains(window) else { return .nothingYet }
        return clock() - since < Browsers.untoldAfter ? .nothingYet : .untold
    }

    /// Whether a process is asked about these windows by an Apple Event now, or for what they say
    /// to a screen reader. Nil while a question is out, and until it is time for the next one.
    private func begins(_ process: pid_t, _ windows: Set<CGWindowID>, _ app: String) -> Bool? {
        lock.withLock {
            if asking.contains(process) || clock() < refused[app] ?? 0 { return nil }
            if let last = silent[process], windows.isSubset(of: last.windows), clock() < last.next {
                return nil
            }
            asking.insert(process)
            return events.contains(app)
        }
    }

    private func answered(_ process: pid_t, _ windows: Set<CGWindowID>, _ answer: Answer,
                          _ app: String) {
        lock.withLock {
            asking.remove(process)
            switch answer {
            case .refused:
                refused[app] = clock() + Browsers.refusedFor
                return
            case .titles(let titles):
                // The person can have changed their list since the question.
                guard let marks = asked[app] else { break }
                others.subtract(windows)
                others.formUnion(windows.subtracting(titles.keys))
                for (number, title) in titles where !title.isEmpty {
                    said[number] = (process, marks.are(in: title) ? .itIsPrivate : .ordinary)
                    open[number] = nil
                }
                allowed.insert(app)
            case .windows(let told, let there):
                others.subtract(windows)
                for (number, what) in kinds(windows, told, there, { self.said[$0]?.what }) {
                    if what == .nothingYet { others.insert(number) } else {
                        (said[number], open[number]) = ((process, what), nil)
                        others.remove(number)
                    }
                }
                allowed.insert(app)
            case .nothing, .gone: break
            }
            if case .gone = answer {} else { refused[app] = nil }
            let left = windows.filter { said[$0] == nil }, last = silent[process]
            let times = last.map { left.isSubset(of: $0.windows) ? $0.times + 1 : 1 } ?? 1
            silent[process] = Silent(windows: left, times: times,
                                     next: clock() + (times < Browsers.quickly ? 0.1 : 1))
        }
    }
}
