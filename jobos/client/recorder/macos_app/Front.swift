// What is left out of the pictures: the windows that are on the screen, which of them can be seen,
// and which of those the person's list names.
//
// The list lies in the directory `front` of JobOS's state directory, as the recorder has made it
// for this system: {"apps": ["com.example.vault"], "titles": [], "keep_titles": true, "private":
// {"com.example.browser": {"ends": [" - Private"], "first": ["Browser"]}}}. A window is left out
// when its application is among `apps`, when its title has a word of `titles`, both in small
// letters, or when it is of a browser of `private` and its title has one of the `ends` of a private
// window. One that has a title of `first` has not said yet which kind it is. `keep_titles` is
// whether the log of the windows keeps their titles (Log.swift).
//
// The rule by which a window can be seen is the same on every system. It is written here and in
// jobos/client/recorder/front.py, and the cases of tests/front_cases.json hold the two together:
// `JobOS judge FILE` answers them.
//
// Two things keep such a window out of the recording. The filter of a stream has macOS leave the
// application out of the picture, and its sound out of the sound (`Capture.cut`). Until the filter
// is in force, and for what it cannot do, `JobOS screen` asks a `Judge` before it writes a picture,
// and `Film` writes a plain gray one in the place of each that may not be written. What the judge
// knows stands in `front/now.json`, for `jobos client status` and the icon. It names applications
// that are left out, so it stays on this computer.

import AppKit
import ScreenCaptureKit

/// A rectangle in pixels. The upper left corner of the main screen is at zero.
struct Box: Equatable {
    var left, top, width, height: Int

    var right: Int { left + width }
    var bottom: Int { top + height }
    var isEmpty: Bool { width <= 0 || height <= 0 }

    /// The part that both have, which can be empty.
    func within(_ other: Box) -> Box {
        let left = max(self.left, other.left), top = max(self.top, other.top)
        return Box(left: left, top: top, width: min(right, other.right) - left,
                   height: min(bottom, other.bottom) - top)
    }

    /// What is left of it once `other` is taken away: at most four rectangles.
    func without(_ other: Box) -> [Box] {
        let both = within(other)
        if both.isEmpty { return [self] }
        return [Box(left: left, top: top, width: width, height: both.top - top),
                Box(left: left, top: both.bottom, width: width, height: bottom - both.bottom),
                Box(left: left, top: both.top, width: both.left - left, height: both.height),
                Box(left: both.right, top: both.top, width: right - both.right,
                    height: both.height)].filter { !$0.isEmpty }
    }
}

/// One window of a look, with the fields that every system tells (`Window` in front.py).
struct Window {
    let app: String         // the application's identifier, or its name where it has none
    let name: String        // what a person calls the application
    let title: String       // "" where macOS does not tell it
    let box: Box
    let solid: Bool         // whether nothing behind it shows through it
    let front: Bool         // whether it takes what is typed
    var process: pid_t = 0  // whose it is. This and its number are for this program alone
    var number: CGWindowID = 0

    /// It as `JobOS windows` tells it.
    var fields: [String: Any] {
        ["app": app, "name": name, "title": title, "solid": solid, "front": front,
         "box": [box.left, box.top, box.width, box.height]]
    }
}

extension Window {
    /// The other way round, for the cases of the tests.
    init(_ fields: [String: Any]) {
        let box = fields["box"] as? [Int] ?? [0, 0, 0, 0]
        self.init(app: fields["app"] as? String ?? "", name: fields["name"] as? String ?? "",
                  title: fields["title"] as? String ?? "",
                  box: Box(left: box[0], top: box[1], width: box[2], height: box[3]),
                  solid: fields["solid"] as? Bool ?? false,
                  front: fields["front"] as? Bool ?? false)
    }
}

extension Window {
    /// One that macOS names for a filter. Nobody asks where it lies.
    init(_ one: SCWindow) {
        let owner = one.owningApplication, name = owner?.applicationName ?? ""
        let app = owner.map { $0.bundleIdentifier.isEmpty ? name : $0.bundleIdentifier } ?? ""
        self.init(app: app, name: name, title: one.title ?? "",
                  box: Box(left: 0, top: 0, width: 0, height: 0), solid: false, front: false,
                  process: owner?.processID ?? 0, number: one.windowID)
    }
}

/// The list of what is left out.
struct List: Equatable {
    var apps: Set<String> = []
    var titles: [String] = []
    var keepsTitles = false
    // By the browser: the ends of the title of a private window, and the titles of a new one.
    var ends: [String: [String]] = [:]
    var first: [String: Set<String>] = [:]

    /// The list that a JSON object holds, or nil where it is none.
    init?(_ fields: Any?) {
        guard let fields = fields as? [String: Any], let apps = fields["apps"] as? [String],
              let titles = fields["titles"] as? [String] else { return nil }
        (self.apps, self.titles) = (Set(apps), titles)
        keepsTitles = fields["keep_titles"] as? Bool ?? false
        let browsers = fields["private"] as? [String: [String: [String]]] ?? [:]
        ends = browsers.mapValues { ($0["ends"] ?? []).filter { !$0.isEmpty } }
        first = browsers.mapValues { Set($0["first"] ?? []) }
    }

    func has(_ app: String) -> Bool { apps.contains(app.lowercased()) }

    /// Whether it is a browser of which private windows are left out.
    func knows(_ app: String) -> Bool { ends[app.lowercased()] != nil }

    /// Whether a browser says by the end of the title that the window is a private one. The end is
    /// compared character by character, without the marks for the direction of writing.
    func isPrivate(_ window: Window) -> Bool {
        guard let ends = ends[window.app.lowercased()] else { return false }
        var title = String.UnicodeScalarView()
        title.append(contentsOf: window.title.unicodeScalars.filter {
            switch $0.value {
            case 0x200E, 0x200F, 0x202A...0x202E, 0x2066...0x2069: return false
            default: return true
            }
        })
        return ends.contains {
            String(title).range(of: $0, options: [.literal, .anchored, .backwards]) != nil
        }
    }

    /// Whether the title is one that every window of this browser has at first. A menu and a tip
    /// have none at all, and nobody waits for them.
    func isOpen(_ window: Window) -> Bool {
        !window.title.isEmpty && first[window.app.lowercased()]?.contains(window.title) ?? false
    }

    func names(_ window: Window) -> Bool {
        if has(window.app) || isPrivate(window) { return true }
        if titles.isEmpty { return false }
        let title = window.title.lowercased()
        // Character by character, as Python compares, and not by what looks the same.
        return titles.contains { title.range(of: $0, options: .literal) != nil }
    }
}

/// Whether some part of the window at `place` lies on the screen and is covered by no solid window
/// before it. `windows` come from front to back.
func canBeSeen(_ place: Int, _ windows: [Window], _ screen: Box) -> Bool {
    var open = [windows[place].box.within(screen)].filter { !$0.isEmpty }
    for before in windows[..<place] where before.solid {
        if open.isEmpty { return false }
        open = open.flatMap { $0.without(before.box) }
    }
    return !open.isEmpty
}

/// The windows that the list names and that can be seen, by their places in `windows`.
func leftOut(_ windows: [Window], _ list: List, _ screen: Box) -> [Int] {
    windows.indices.filter { list.names(windows[$0]) && canBeSeen($0, windows, screen) }
}

// MARK: - a look

/// The main screen, which is the one that is recorded.
struct Screen {
    let pixels: Box
    let scale: Double       // pixels per point

    static func main() -> Screen {
        let main = CGMainDisplayID()
        let mode = CGDisplayCopyDisplayMode(main)
        let scale = mode.map { Double($0.pixelWidth) / Double(max($0.width, 1)) } ?? 1
        // As the screen is shown: the width and the height of a turned one are turned.
        let points = CGDisplayBounds(main)
        return Screen(pixels: Box(left: 0, top: 0, width: Int(points.width * scale),
                                  height: Int(points.height * scale)), scale: scale)
    }

    /// A place that macOS tells in points. Nil for one that no window can have.
    func box(_ points: CGRect) -> Box? {
        let edges = [points.minX, points.minY, points.maxX, points.maxY].map { $0 * scale }
        guard edges.allSatisfy({ $0.isFinite && abs($0) < 1e9 }) else { return nil }
        let left = Int(edges[0].rounded(.down)), top = Int(edges[1].rounded(.down))
        return Box(left: left, top: top, width: Int(edges[2].rounded(.up)) - left,
                   height: Int(edges[3].rounded(.up)) - top)
    }
}

/// Whose windows they are. The answers of macOS are kept, because a look asks for each window.
final class Applications {
    private let lock = NSLock()
    private var known: [pid_t: (app: String, name: String)] = [:]

    /// The identifier of the application that the process `number` is, and its name. Both are
    /// `owner`, the name in the list of windows, where macOS knows no application or no identifier.
    /// Such an answer is not kept: macOS can have a better one a moment later.
    func of(_ number: pid_t, _ owner: String) -> (app: String, name: String) {
        if let found = lock.withLock({ known[number] }) { return found }
        let found = NSRunningApplication(processIdentifier: number)
        let name = found?.localizedName ?? owner
        guard let app = found?.bundleIdentifier else { return (name, name) }
        lock.withLock { known[number] = (app, name) }
        return (app, name)
    }

    /// Forget them all, because applications have started or ended: a number can be given again.
    func forget() { lock.withLock { known = [:] } }
}

/// The windows that are on the screen at this moment, from the front one to the one farthest back,
/// with the menus and the small windows that lie above all others. Nil where macOS gives no list.
func look(_ screen: Screen, _ applications: Applications) -> [Window]? {
    guard let found = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID)
            as? [[String: Any]] else { return nil }
    var front = NSWorkspace.shared.frontmostApplication?.processIdentifier
    return found.map { one in
        let process = one[kCGWindowOwnerPID as String] as? pid_t ?? 0
        let ordinary = one[kCGWindowLayer as String] as? Int == 0
        let place = (one[kCGWindowBounds as String] as? NSDictionary)
            .flatMap { CGRect(dictionaryRepresentation: $0) }.flatMap(screen.box)
        let owner = one[kCGWindowOwnerName as String] as? String ?? ""
        let (app, name) = applications.of(process, owner)
        let first = ordinary && process == front
        if first { front = nil }
        // Never solid. Of a window through which one can read what lies behind it, as Terminal has
        // them, macOS says the same as of every other (seen on macOS 27.2, `kCGWindowAlpha` 1).
        // One without a place can be anywhere.
        return Window(app: app, name: name, title: one[kCGWindowName as String] as? String ?? "",
                      box: place ?? screen.pixels, solid: false, front: first, process: process,
                      number: one[kCGWindowNumber as String] as? CGWindowID ?? 0)
    }
}

// MARK: - the guard

/// Seconds of the clock that macOS writes on the pictures.
func moment() -> Double { CMClockGetTime(CMClockGetHostTimeClock()).seconds }

/// Whether a picture of the screen may be written.
///
/// One rule decides it: a picture is written if the look that was made after it had arrived sees no
/// window of the list, and if it was taken at least `goneSeconds` after the last look that did. The
/// first half is for a window that comes. The second is for one that goes, because a picture that
/// has waited for its turn can still show it.
///
/// Neither half counts for a window whose application the filter leaves out, where the picture was
/// taken since then. A tenth of a second is added to that: macOS confirms a new filter, and does
/// not say of a picture with which one it was made.
///
/// A look is made with each picture, and ten times a second besides: a window can come and go while
/// the pictures wait for a slow reader. **While nothing of the list runs that the filter lets
/// through, no picture waits for a look.** macOS tells of an application some tenths of a second
/// before its first window is there. One look a second goes on, for a window whose application
/// macOS did not tell of, and because the icon asks which application is in front.
///
/// **What cannot be told counts as something to leave out:** a list that could not be read since
/// this program began, and a look that fails while an application of the list runs that the filter
/// lets through.
///
/// **Of a browser the filter leaves out the private windows alone.** While it has one, the filter
/// leaves the browser out but for the windows that are known for ordinary ones (`kept`). So its
/// next private window is in no picture from the beginning. Its next ordinary one is in it once
/// the filter lets it in, and its menus and tips are not before the last private one has gone.
///
/// The film stands still for a second at the most while a new window of a browser has not said what
/// it is, and while the filter does not leave a new private one out yet. After that second the
/// private one makes the film plain, and the other one counts as an ordinary one.
///
/// The same looks tell the log which window is in front (`note`). It says no more than the film
/// shows: while that is plain, and while a window of the list is in front, that something was left
/// out, and of a time in which nobody could tell the windows nothing.
///
/// It asks nothing of macOS itself, so that `JobOS judge` can take it through a story. Any thread
/// may call it.
final class Judge {
    static let goneSeconds = 0.5
    static let cutSeconds = 0.1
    /// How long the film stands still at the most for a new window of a browser (`HOLD_SECONDS`).
    static let holdSeconds = 1.0
    /// A window, by its process and its number.
    private struct Seen: Hashable {
        let process: pid_t, number: CGWindowID
    }
    /// Stands for what cannot be told where otherwise a window does.
    private static let unknown = Seen(process: -1, number: 0)

    private let screen: Box, clock: () -> Double, look: () -> [Window]?
    private let pictures: Bool              // whether it is for them, and not for the sound
    private let looking = NSLock()          // around a look, so that no two are made at once
    private let lock = NSLock()             // around all that follows, and never while one is made
    private var list: List?                 // nil until one could be read
    private var running: [pid_t: String] = [:]
    private var ours: Set<pid_t> = []       // those of them that the list names
    private var cut: [pid_t: Double] = [:]  // what the filter leaves out, since when
    private var ended: Set<pid_t> = []      // those of them that do not run any more
    // Of the browsers whose windows the filter tells apart: the windows that it lets through, and
    // those that it is to let through by the last look.
    private var kept: [pid_t: Set<CGWindowID>] = [:], wanted: [pid_t: Set<CGWindowID>] = [:]
    private var privates: Set<CGWindowID> = []      // the private windows that the last look saw
    private var last: [pid_t: Double] = [:] // when a look saw one of a browser last
    private var born: [CGWindowID: Double] = [:]    // when a look saw each window first
    private var held = false                // whether the film waits for one of a browser
    private var seen: [Seen: Double] = [:]  // when a look saw a window last that a picture can show
    private var shown = false               // whether the last look did
    private var uncut = false               // whether that was one for the filter to leave out
    private var names: [String] = []        // the applications of the list that it saw at all
    private var since: Double?              // when that began
    private var error = "", failing: Double?        // why the windows cannot be told, since when
    private var front: [String: String]?, frontAt = -Double.infinity
    private var log: WindowLog?             // nil for a stream without pictures, and at the end
    private var plain = false               // from such a look on until a picture may be written
    private var unsure = false              // whether that is because nobody could tell the windows

    init(_ screen: Box, _ clock: @escaping () -> Double, _ log: WindowLog? = nil,
         pictures: Bool = true, _ look: @escaping () -> [Window]?) {
        (self.screen, self.clock, self.log, self.look) = (screen, clock, log, look)
        self.pictures = pictures
    }

    /// The recording has ended, and what comes to the front from now on is not noted.
    func leave() { lock.withLock { log = nil } }

    /// Whether a picture may be written that was taken at the moment `taken`. Asked once it came.
    func allows(_ taken: Double) -> Bool {
        if lock.withLock({ matters(taken) }) { see(taken) }
        return lock.withLock {
            let allowed = isClear(taken, Judge.goneSeconds) && !held
            if allowed { plain = false }
            return allowed
        }
    }

    /// Whether nothing that is to be left out has been seen for so many seconds.
    func clear(for seconds: Double) -> Bool { lock.withLock { isClear(clock(), seconds) } }

    private func isClear(_ moment: Double, _ seconds: Double) -> Bool {
        seen.allSatisfy { moment >= $0.value + seconds || isOut($0.key, moment) }
    }

    /// To be called ten times a second: look where something can be there that is to be left out,
    /// or `anyway`. The answer says whether the look has found something new.
    func beat(_ anyway: Bool) -> Bool {
        (anyway || lock.withLock { matters(clock()) }) && see()
    }

    /// The list as it is now, and whether it is another one. While it cannot be read, the last one
    /// that could be counts on: a damaged list is not an empty one.
    @discardableResult func take(_ list: List?) -> Bool {
        lock.withLock {
            guard let list, list != self.list else { return false }
            self.list = list
            count()
            return true
        }
    }

    /// The applications that run, by the numbers of their processes.
    func runs(_ running: [pid_t: String]) {
        lock.withLock {
            // The filter goes on leaving out one that has ended, whose last window can be in the
            // list a moment longer. It does not know another one that has the same number later.
            for process in cut.keys {
                if self.running[process] != nil && running[process] == nil {
                    ended.insert(process)
                } else if running[process] != nil && ended.remove(process) != nil {
                    (cut[process], kept[process]) = (nil, nil)
                }
            }
            self.running = running
            count()
        }
    }

    private func count() {
        ours = list.map { list in Set(running.filter { list.has($0.value) }.keys) } ?? []
    }

    /// The filter leaves out these processes and no others, from the moment `since` on, and not the
    /// windows of theirs that are in `keeping`.
    func cuts(_ processes: Set<pid_t>, keeping: [pid_t: Set<CGWindowID>] = [:], since: Double) {
        lock.withLock {
            cut = Dictionary(uniqueKeysWithValues: processes.map { process in
                let showed = kept[process]?.subtracting(keeping[process] ?? []) ?? []
                return (process, showed.isDisjoint(with: privates) ? cut[process] ?? since : since)
            })
            kept = keeping
            ended.formIntersection(processes)
            uncut = false
        }
    }

    /// Whether the filter in force is this one.
    func has(_ processes: Set<pid_t>, keeping: [pid_t: Set<CGWindowID>]) -> Bool {
        leavesOut == processes && lock.withLock { kept == keeping }
    }

    /// The browsers that have a private window among `windows`, each with the numbers of those that
    /// are known for ordinary ones. So it is for half a second after a private one has gone, whose
    /// last picture can be on its way. An application of the list is no such browser: all of it is
    /// left out.
    func apart(_ windows: [Window]) -> [pid_t: Set<CGWindowID>] {
        lock.withLock { apart(windows, clock()) }
    }

    private func apart(_ windows: [Window], _ now: Double) -> [pid_t: Set<CGWindowID>] {
        guard let list else { return [:] }
        let known = windows.filter { list.knows($0.app) && !list.has($0.app) }
        let browsers = Set(known.filter {
            list.isPrivate($0) || now - (last[$0.process] ?? -.infinity) < Judge.goneSeconds
        }.map(\.process))
        return Dictionary(grouping: known.filter { browsers.contains($0.process) }, by: \.process)
            .mapValues { all in
                Set(all.filter { !$0.title.isEmpty && !list.isPrivate($0) && !waits($0, now) }
                    .map(\.number))
            }
    }

    /// Whether a new window of a browser has not said yet which kind it is.
    private func waits(_ window: Window, _ now: Double) -> Bool {
        list?.isOpen(window) ?? false
            && now - (born[window.number] ?? now) < Judge.holdSeconds
    }

    /// The processes that the filter leaves out and that have not ended.
    var leavesOut: Set<pid_t> { lock.withLock { Set(cut.keys).subtracting(ended) } }

    /// Whether the filter has to be another one: an application of the list runs that it lets
    /// through, or it leaves one out that is not on the list any more.
    var needsCut: Bool {
        let leavesOut = self.leavesOut
        return lock.withLock {
            list != nil && (uncut || !misses.isEmpty || !ours.isSubset(of: leavesOut)
                            || leavesOut.contains {
                running[$0] != nil && !ours.contains($0) && kept[$0] == nil
            })
        }
    }

    /// What the filter has to do by the last look and does not: whether it lets a window of an
    /// application of the list through, and what it misses of the browsers.
    var lacks: Lacks { lock.withLock { Lacks(uncut: uncut, windows: misses) } }

    struct Lacks: Equatable {
        var uncut = false, windows: [pid_t: Set<CGWindowID>] = [:]
    }

    /// The browsers whose windows the filter does not tell apart as the last look does, each with
    /// the windows that it is to let through or not to.
    private var misses: [pid_t: Set<CGWindowID>] {
        if !pictures { return [:] }
        var found: [pid_t: Set<CGWindowID>] = [:]
        for (process, windows) in wanted {
            guard let there = kept[process] else { found[process] = windows; continue }
            let other = windows.subtracting(there).union(there.intersection(privates))
            if !other.isEmpty { found[process] = other }
        }
        for process in kept.keys where wanted[process] == nil && running[process] != nil {
            found[process] = []
        }
        return found
    }

    /// Whether the film waits for a browser, or for the filter to leave its new window out.
    var waits: Bool { lock.withLock { held } }

    /// Whether the process runs and the list names its application.
    func lists(_ process: pid_t) -> Bool { lock.withLock { ours.contains(process) } }

    /// Those of `applications` that the list names.
    func listed(_ applications: [SCRunningApplication]) -> [SCRunningApplication] {
        guard let list = lock.withLock({ list }) else { return [] }
        return applications.filter {
            list.has($0.bundleIdentifier.isEmpty ? $0.applicationName : $0.bundleIdentifier)
        }
    }

    /// Whether a picture that was taken at that moment can show something that is to be left out.
    private func matters(_ taken: Double) -> Bool {
        guard let list else { return true }
        return shown || !list.titles.isEmpty || ours.contains { !isCut($0, taken) }
            || pictures && running.values.contains(where: list.knows)
    }

    /// Whether the filter has left the process out of a picture that was taken at that moment.
    private func isCut(_ process: pid_t, _ taken: Double) -> Bool {
        cut[process].map { taken >= $0 + Judge.cutSeconds } ?? false
    }

    /// The same of a window: of a process that it leaves out the filter can let some through.
    private func isOut(_ one: Seen, _ taken: Double) -> Bool {
        isCut(one.process, taken) && !(kept[one.process]?.contains(one.number) ?? false)
    }

    private func isOut(_ window: Window, _ taken: Double) -> Bool {
        isOut(Seen(process: window.process, number: window.number), taken)
    }

    /// Look once, for a picture that was taken at the moment `taken` or for one of this moment. The
    /// answer says whether it is another one than that of the last look.
    @discardableResult private func see(_ taken: Double? = nil) -> Bool {
        looking.withLock {
            let windows = look(), now = clock()
            return lock.withLock { took(windows, now, taken ?? now) }
        }
    }

    private func took(_ windows: [Window]?, _ now: Double, _ taken: Double) -> Bool {
        let before = (names, shown, front, error)
        if list == nil {
            error = "the list of what is left out cannot be read"
        } else {
            error = windows == nil && matters(taken) ? "macOS gives no list of the windows" : ""
        }
        (names, shown, uncut, held) = ([], false, false, false)
        if let windows, let list {
            born = Dictionary(windows.map { ($0.number, born[$0.number] ?? now) }) { one, _ in one }
            let hidden = windows.filter { !list.has($0.app) && list.isPrivate($0) }
            privates = Set(hidden.map(\.number))
            for one in hidden { last[one.process] = now }
            wanted = apart(windows, now)
            for one in leftOut(windows, list, screen).map({ windows[$0] }) {
                let isPrivate = !list.has(one.app) && list.isPrivate(one)
                let name = (one.name.isEmpty ? one.app : one.name) + (isPrivate ? " (private)" : "")
                if !names.contains(name) { names.append(name) }
                if isOut(one, taken) { continue }
                if isPrivate && now - (born[one.number] ?? now) < Judge.holdSeconds {
                    held = true
                    continue
                }
                (shown, seen[Seen(process: one.process, number: one.number)]) = (true, now)
                if list.has(one.app) && cut[one.process] == nil { uncut = true }
            }
            held = held || windows.contains {
                waits($0, now) && !$0.box.within(screen).isEmpty && !isOut($0, taken)
            }
        }
        if !error.isEmpty { seen[Judge.unknown] = now }
        // What was seen a minute ago is in no picture any more. When that was last is told on.
        let newest = seen.values.max()
        seen = seen.filter { now - $0.value < 60 || $0.value == newest }
        if shown || !error.isEmpty { (plain, unsure) = (true, !shown) }
        since = names.isEmpty ? nil : since ?? now
        failing = error.isEmpty ? nil : failing ?? now
        if let one = windows?.first(where: \.front) {
            (front, frontAt) = (["app": one.app, "name": one.name], now)
        } else if now - frontAt > 60 {
            // Up to then the last one stays, as when the desktop takes what is typed.
            front = nil
        }
        let isNew = note(windows, now)
        return isNew || (names, shown, front, error) != before
    }

    /// Hand the window in front to the log. `windows` are those of the look that was made at the
    /// moment `now`, nil where it failed. The answer says whether the log has something to write.
    private func note(_ windows: [Window]?, _ now: Double) -> Bool {
        guard let log else { return false }
        let isPlain = plain || !isClear(now, Judge.goneSeconds)
        guard let windows, let list, !(isPlain && unsure) else {
            log.lost()
            return false
        }
        // The filter leaves the application out, and the film goes on without it. macOS can have
        // told of its process and not yet of the identifier that its windows are known by.
        let ahead = windows.first(where: \.front)
        if let ahead, waits(ahead, now) { return false }    // it is noted once it is known
        if isPlain || ahead.map({ list.names($0) || ours.contains($0.process) }) ?? false {
            return log.look(.leftOut)
        }
        return log.look(ahead.map {
            Shown(app: $0.app, name: $0.name, title: list.keepsTitles ? $0.title : nil)
        })
    }

    /// What `now.json` says. Its times are those of the wall clock, by which it is `wall` now. That
    /// the windows cannot be told is said once it has been so for ten seconds.
    func told(_ wall: Double) -> [String: Any] {
        lock.withLock {
            let now = clock(), lasts = failing.map { now - $0 >= 10 } ?? false
            func at(_ moment: Double?) -> Any {
                moment.flatMap { $0.isFinite ? wall - (now - $0) : nil } ?? NSNull()
            }
            return ["at": wall, "front": front ?? NSNull(), "left_out": names,
                    "how": shown || !error.isEmpty ? "plain" : "cut",
                    "since": at(lasts ? failing : since), "seen": at(seen.values.max()),
                    "error": lasts ? error : ""]
        }
    }
}

/// What goes into the film: the pictures that may be written, and a plain one in the place of the
/// others. The recorder's feeder repeats the last one every second, a plain one too.
///
/// No picture is kept for later. macOS sends pictures only while something changes, and the last
/// one before the screen stood still can show the window. So once nothing of the list has been seen
/// for a while and no picture has come that may be written, a single one is taken. So it is after a
/// change of the filter: on a screen that stands still the stream can be silent for seconds then.
///
/// All of it is called on one queue.
final class Film<Picture> {
    private let judge: Judge, clock: () -> Double
    private let write: (Picture) -> Void, gray: () -> Void
    private let single: (@escaping (Picture?, Double) -> Void) -> Void
    private var plain = false               // whether the last picture in the film is the plain one
    private var newest = -Double.infinity   // when the last other one was taken
    private var owed = false                // whether the screen has changed since then
    private var asking = false, askAt = -Double.infinity

    /// `write` writes a picture and `gray` the plain one. `single` has a picture taken of the
    /// screen as it is, and hands it over with the moment at which it was asked for, or nil.
    init(_ judge: Judge, _ clock: @escaping () -> Double, write: @escaping (Picture) -> Void,
         gray: @escaping () -> Void,
         single: @escaping (@escaping (Picture?, Double) -> Void) -> Void) {
        (self.judge, self.clock, self.write) = (judge, clock, write)
        (self.gray, self.single) = (gray, single)
    }

    /// A picture is here that was taken at the moment `taken`.
    func arrived(_ picture: Picture, _ taken: Double) {
        if judge.allows(taken) {
            write(picture)
            (plain, owed, newest) = (false, false, taken)
        } else if !judge.clear(for: Judge.goneSeconds) {
            hide()
        } else if taken > newest {
            owed = true
        }
    }

    /// To be called ten times a second, after the judge has looked.
    func beat() {
        if !judge.clear(for: Judge.goneSeconds) { return hide() }
        // The stream has a little longer to bring a picture by itself.
        guard owed, !asking, !judge.waits, judge.clear(for: Judge.goneSeconds + 0.15),
              clock() >= askAt else { return }
        (asking, askAt) = (true, clock() + 1)
        single { picture, asked in
            self.asking = false
            // The stream can have brought one meanwhile.
            if let picture, asked > self.newest { self.arrived(picture, asked) }
        }
    }

    /// The stream has another filter from now on.
    func renew() { (owed, askAt) = (true, max(askAt, clock() + 0.15)) }

    private func hide() {
        if !plain { gray() }
        (plain, owed) = (true, true)
    }
}

/// The two files in the directory `front`. Used on one queue.
final class FrontFiles {
    private let directory: String
    private var written: NSDictionary?, at = 0.0

    init(_ directory: String) { self.directory = directory }

    func list() -> List? {
        let data = FileManager.default.contents(atPath: directory + "/list.json")
        return List(data.flatMap { try? JSONSerialization.jsonObject(with: $0) })
    }

    /// Write `now.json` when it has something new to say, and otherwise every ten seconds: what is
    /// older than thirty counts no more. One that cannot be written is tried again the next time.
    func keep(_ told: [String: Any]) {
        let said = told.filter { !["at", "since", "seen"].contains($0.key) } as NSDictionary
        let now = told["at"] as? Double ?? 0
        if said == written && abs(now - at) < 10 { return }
        // In one step, by the kind of name that JobOS's own files have until they are whole.
        let unfinished = directory + String(format: "/now.json.%08d.tmp", getpid())
        guard let data = try? JSONSerialization.data(withJSONObject: told, options: .sortedKeys),
              FileManager.default.createFile(atPath: unfinished, contents: data,
                                             attributes: [.posixPermissions: 0o600]),
              rename(unfinished, directory + "/now.json") == 0 else { return }
        (written, at) = (said, now)
    }
}

extension Capture {
    /// Leave out of the stream what the list in `directory` names, from its start on. For a stream
    /// of pictures `pictures` is their configuration, and each is judged. To be called on the main
    /// thread, before the start of the stream.
    func leaveOut(_ directory: String, pictures: SCStreamConfiguration?) {
        let screen = Screen.main(), applications = Applications(), files = FrontFiles(directory)
        let log = pictures == nil ? nil : WindowLog(directory)
        let judge = Judge(screen.pixels, moment, log, pictures: pictures != nil) {
            look(screen, applications)
        }
        self.judge = judge
        judge.take(files.list())
        // Not the notification of a start, which macOS does not send for an application without an
        // icon in the Dock. This one is told while the main thread runs its event loop.
        kept.append(NSWorkspace.shared.observe(\.runningApplications, options: .initial) { all, _ in
            applications.forget()
            judge.runs(Dictionary(all.runningApplications.map {
                ($0.processIdentifier, $0.bundleIdentifier ?? $0.localizedName ?? "")
            }) { $1 })
            self.cutAnew()
        })
        if let pictures {
            let width = pictures.width, height = pictures.height
            film = Film<CVPixelBuffer>(judge, moment, write: write, gray: {
                let plain = [UInt8](repeating: 48, count: width * height)
                    + [UInt8](repeating: 128, count: width * height / 2)
                emit(plain, plain.count)
            }, single: { then in self.single(pictures, then) })
        }
        // Three queues: a look waits neither for the reader of the pictures nor for the disk. The
        // sound has no picture that shows a window, and its looks only find what is to be cut out.
        let film = self.film, inOneSecond = film == nil ? 1 : 10
        let disk = DispatchQueue(label: "tech.jobos.front")
        let beat = DispatchSource.makeTimerSource(
            flags: .strict, queue: DispatchQueue(label: "tech.jobos.looks", qos: .userInitiated))
        beat.schedule(deadline: .now(), repeating: 1 / Double(inOneSecond),
                      leeway: .milliseconds(10))
        var beats = 0, lacks = Judge.Lacks()
        beat.setEventHandler {
            let second = beats % inOneSecond == 0
            beats += 1
            let found = judge.beat(second && film != nil)
            if let film { self.queue.async { if !self.quiet { film.beat() } } }
            if judge.lacks != lacks {
                lacks = judge.lacks
                if lacks != Judge.Lacks() { DispatchQueue.main.async(execute: self.cutAnew) }
            }
            if !found && !second { return }
            disk.async {
                if judge.take(files.list()) { DispatchQueue.main.async(execute: self.cutAnew) }
                if film != nil { files.keep(judge.told(Date().timeIntervalSince1970)) }
                log?.write()
            }
        }
        beat.resume()
        kept.append(beat)
    }

    /// To be called on the main queue when the filter may have to be another one: an application
    /// has started or ended, the list has changed, a look has found a window that the filter lets
    /// through or one of a browser that it is to let through, or the stream has started.
    func cutAnew() {
        changedAt = moment()
        cut()
    }

    /// Have the filter of the stream leave out the applications of the list, where it does not.
    ///
    /// macOS names an application only once it has a window, shown or not. In the trials that was
    /// 0.06 to 0.7 seconds after macOS had told that it runs, and 0.15 to 0.4 seconds before the
    /// window could be seen. So macOS is asked until the filter is right, at first after 0.02
    /// seconds and later after a tenth of the time that has passed.
    private func cut() {
        nextCut?.cancel()
        guard let judge, let stream, started, !leaving, !cutting, judge.needsCut else { return }
        cutting = true
        func done() {
            cutting = false
            let next = DispatchWorkItem(block: self.cut)
            nextCut = next
            DispatchQueue.main.asyncAfter(
                deadline: .now() + max(0.02, (moment() - changedAt) / 10), execute: next)
        }
        // Not those alone that have a window on the screen: the filter is to be there before one.
        SCShareableContent.getExcludingDesktopWindows(false, onScreenWindowsOnly: false) { all, _ in
            DispatchQueue.main.async {
                guard let all, !self.leaving, let (filter, out, kept) = self.leavingOut(all),
                      !judge.has(Set(out.keys), keeping: kept) else { return done() }
                self.asked.enter()
                stream.updateContentFilter(filter) { error in
                    let since = moment()
                    self.asked.leave()
                    DispatchQueue.main.async {
                        // After an error the next one has only what macOS names by itself.
                        self.cutOut = error == nil ? out : [:]
                        if error == nil {
                            self.filter = filter
                            judge.cuts(Set(out.keys), keeping: kept, since: since)
                            self.queue.async { self.film?.renew() }
                        }
                        done()
                    }
                }
            }
        }
    }

    /// The filter for the main screen that leaves out what the list names, the applications by the
    /// numbers of their processes, and of the browsers among them the windows that it lets through.
    /// Nil where `content` does not have the screen.
    ///
    /// Nothing of a browser is left out of the sound, for which macOS knows no windows.
    func leavingOut(_ content: SCShareableContent)
        -> (SCContentFilter, [pid_t: SCRunningApplication], [pid_t: Set<CGWindowID>])? {
        let main = CGMainDisplayID()
        guard let display = content.displays.first(where: { $0.displayID == main })
        else { return nil }
        var out: [pid_t: SCRunningApplication] = [:], kept: [pid_t: Set<CGWindowID>] = [:]
        if let judge {
            // One that has no window at this moment is not named, and stays left out all the same.
            out = cutOut.filter { judge.lists($0.key) }
            for one in judge.listed(content.applications) { out[one.processID] = one }
            if film != nil {
                kept = judge.apart(content.windows.map(Window.init))
                for one in content.applications where kept[one.processID] != nil {
                    out[one.processID] = one
                }
                kept = kept.filter { out[$0.key] != nil }
            }
        }
        if out.isEmpty {
            return (SCContentFilter(display: display, excludingWindows: []), [:], [:])
        }
        let ordinary = kept.values.reduce(into: Set()) { $0.formUnion($1) }
        return (SCContentFilter(display: display, excludingApplications: Array(out.values),
                                exceptingWindows: content.windows.filter {
                                    ordinary.contains($0.windowID)
                                }), out, kept)
    }

    /// Have one picture taken of the screen as it is, and hand it over on `queue` with the moment
    /// at which it was asked for.
    func single(_ configuration: SCStreamConfiguration,
                _ then: @escaping (CVPixelBuffer?, Double) -> Void) {
        DispatchQueue.main.async {
            if self.leaving { return }
            let now = moment()
            func here(_ picture: CVPixelBuffer?) {
                self.queue.async { if !self.quiet { then(picture, now) } }
            }
            guard let filter = self.filter else { return here(nil) }
            self.asked.enter()
            SCScreenshotManager.captureSampleBuffer(
                contentFilter: filter, configuration: configuration) { sample, _ in
                self.asked.leave()
                here(sample.flatMap(CMSampleBufferGetImageBuffer))
            }
        }
    }
}

// MARK: - for the tests

/// Print the answers to the cases in `file`, a JSON list, as one JSON list. Asks nothing of macOS.
func judge(_ file: String) {
    guard let data = FileManager.default.contents(atPath: file),
          let cases = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]]
    else { fail("\(file) holds no cases") }
    printJSON(cases.map {
        $0["story"] != nil ? filmed($0) : $0["looks"] != nil ? logged($0) : judged($0)
    })
}

/// What gets into the film of a case that is a story, with the moment of each picture: "plain",
/// "single", or for one of the stream the moment at which it was taken. Further the number of
/// looks, and what `now.json` says at the end.
///
/// A step of the story has its moment, `at`, and what is so from then on: `list`, `running` with
/// the identifiers of applications, `windows`, null where a look fails, and `cut` with those that
/// the filter leaves out. Or it has a `picture`, which arrives then and was taken at the moment
/// that it names. `single` is how long macOS takes for a single picture from then on, a twentieth
/// of a second without that word, and null where it gives none. The judge has its ten beats a
/// second. A window can have its `number`, and `keeps` has for each browser among `cut` the numbers
/// of those that the filter lets through. `until` is the story's end. Then `wants` says whether
/// another filter is needed, and `cut` how many processes that run the one in force leaves out. A
/// story that names a directory as `log` has the log of the windows written there. It begins at
/// 10:15 on 14 March 2026 in UTC. A window is of the process of its application, or of that of the
/// application `process_of`. With `sound` it is the story of the stream of the sound.
func filmed(_ one: [String: Any]) -> [String: Any] {
    guard let size = one["screen"] as? [Int], size.count == 2, let until = one["until"] as? Double,
          var steps = one["story"] as? [[String: Any]] else { return [:] }
    var now = 0.0, windows: [Window]? = [], looks = 0, beats = 0, film: [[Any]] = []
    var singles: [(at: Double, here: () -> Void)] = [], takes: Double? = 0.05
    var numbers: [String: pid_t] = [:]
    func rounded(_ value: Double) -> Double { (value * 1000).rounded() / 1000 }
    func number(_ app: String) -> pid_t {
        let known = numbers[app.lowercased()] ?? pid_t(numbers.count + 1)
        numbers[app.lowercased()] = known
        return known
    }
    let log = (one["log"] as? String).map { WindowLog($0) { 1773483300 + now } }
    let judge = Judge(Box(left: 0, top: 0, width: size[0], height: size[1]), { now }, log,
                      pictures: one["sound"] == nil) {
        looks += 1
        return windows
    }
    let made = Film<Any>(judge, { now }, write: { film.append([rounded(now), $0]) },
                         gray: { film.append([rounded(now), "plain"]) }, single: { then in
        let asked = now, given = takes != nil
        singles.append((now + (takes ?? 0.05), { then(given ? "single" : nil, asked) }))
    })
    while true {
        let step = steps.first?["at"] as? Double ?? .infinity
        let picture = singles.first?.at ?? .infinity
        now = min(step, picture, Double(beats) / 10)
        if now > until { break }
        if step == now {
            let step = steps.removeFirst()
            if let list = step["list"] { judge.take(List(list)) }
            if let running = step["running"] as? [String] {
                judge.runs(Dictionary(uniqueKeysWithValues: running.map { (number($0), $0) }))
            }
            if let seen = step["windows"] {
                windows = (seen as? [[String: Any]])?.map {
                    var one = Window($0)
                    one.process = number($0["process_of"] as? String ?? one.app)
                    one.number = $0["number"] as? CGWindowID ?? 0
                    return one
                }
            }
            if let cut = step["cut"] as? [String] {
                var keeps: [pid_t: Set<CGWindowID>] = [:]
                for (app, windows) in step["keeps"] as? [String: [CGWindowID]] ?? [:] {
                    keeps[number(app)] = Set(windows)
                }
                judge.cuts(Set(cut.map(number)), keeping: keeps, since: now)
                made.renew()
            }
            if let single = step["single"] { takes = single as? Double }
            if let taken = step["picture"] as? Double { made.arrived(taken, taken) }
        } else if picture == now {
            singles.removeFirst().here()
        } else {
            _ = judge.beat(beats % 10 == 0)
            beats += 1
            made.beat()
            log?.write()
        }
    }
    now = until
    let told = judge.told(now).mapValues { ($0 as? Double).map(rounded) ?? $0 }
    return ["film": film, "looks": looks, "wants": judge.needsCut, "cut": judge.leavesOut.count,
            "now": told]
}

/// The windows of a case that can be seen, and those of them that its list names, by their places.
func judged(_ one: [String: Any]) -> [String: Any] {
    guard let size = one["screen"] as? [Int], size.count == 2, let list = List(one["list"]),
          let windows = (one["windows"] as? [[String: Any]])?.map(Window.init) else { return [:] }
    let screen = Box(left: 0, top: 0, width: size[0], height: size[1])
    return ["seen": windows.indices.filter { canBeSeen($0, windows, screen) },
            "left_out": leftOut(windows, list, screen)]
}

/// Print an answer as one line of JSON.
func printJSON(_ answer: Any) {
    let data = try! JSONSerialization.data(withJSONObject: answer, options: .sortedKeys)
    print(String(data: data, encoding: .utf8)!)
}
