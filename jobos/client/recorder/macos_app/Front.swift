// What is left out of the pictures: the windows that are on the screen, which of them can be seen,
// and which of those the person's list names.
//
// The list lies in the directory `front` of JobOS's state directory, as the recorder has made it
// for this system: {"apps": ["com.example.vault"], "titles": [], "keep_titles": true, "private":
// {"com.example.browser": {"ends": [" - Private"], "first": ["Browser"]}}}. A window is left out
// when its application is among `apps`, in small letters, when words of `titles` stand in its title
// (`catches`), or when it is of a browser of `private` and its title has one of the `ends` of a
// private window. One that has a title of `first` has not said yet which kind it is. `asked` has
// browsers of the same form that say it to a screen reader alone (Titles.swift). They count only
// while macOS lets this program hear that. `events` has the names of those that are asked by an
// Apple Event (Events.swift). `keep_titles` is whether the log of the windows keeps their titles
// (Log.swift).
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
// that are left out, so it stays on this computer. Under `browsers` it has what macOS says of each
// browser that is asked about its windows (`Browsers.states`), which counts on after a restart.
//
// Of several screens each has a stream, a filter, a judge and a film of its own, so one that is
// gray for a moment costs the others nothing. The looks at the windows are made for all of them
// (`Looks`).

import AppKit
import ScreenCaptureKit

/// A rectangle in pixels. The upper left corner of the main screen is at zero.
struct Box: Equatable {
    var left, top, width, height: Int

    var right: Int { left + width }
    var bottom: Int { top + height }
    var isEmpty: Bool { width <= 0 || height <= 0 }

    /// The smallest one that has both in it.
    func around(_ other: Box) -> Box {
        let left = min(self.left, other.left), top = min(self.top, other.top)
        return Box(left: left, top: top, width: max(right, other.right) - left,
                   height: max(bottom, other.bottom) - top)
    }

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
    var process: pid_t = 0  // whose it is. This and what follows are for this program alone
    var number: CGWindowID = 0
    var said = Said.notAsked    // where its application is asked which windows are private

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
    // By the browser: the marks in the title of a private window, and the titles of a new one.
    var marks: [String: Marks] = [:]
    var first: [String: Set<String>] = [:]
    // The browsers whose windows say it to a screen reader alone, with the marks of what they say,
    // and those of them that macOS does not let this program hear.
    var asked: [String: Marks] = [:], unheard: Set<String> = []
    // The browsers that say it to an Apple Event.
    var events: Set<String> = []

    /// The list that a JSON object holds, or nil where it is none.
    init?(_ fields: Any?) {
        guard let fields = fields as? [String: Any], let apps = fields["apps"] as? [String],
              let titles = fields["titles"] as? [String] else { return nil }
        (self.apps, self.titles) = (Set(apps), titles)
        keepsTitles = fields["keep_titles"] as? Bool ?? false
        let browsers = fields["private"] as? [String: [String: [String]]] ?? [:]
        marks = browsers.mapValues(Marks.init)
        first = browsers.mapValues { Set($0["first"] ?? []) }
        asked = (fields["asked"] as? [String: [String: [String]]] ?? [:]).mapValues(Marks.init)
        events = Set(fields["events"] as? [String] ?? [])
    }

    /// The list as it counts by whether macOS lets this program hear what windows say to a screen
    /// reader. Without that the windows of the browsers under `asked` are like all others.
    ///
    /// Where the list has no such browser nobody looks whether it does. macOS 27.2 puts a program
    /// that looks on the page of this permission in System Settings, and JobOS is to stand there
    /// only once the person has said yes. The list has these browsers from then on.
    func hearing(_ allowed: @autoclosure () -> Bool) -> List {
        var list = self
        if !asked.isEmpty && !allowed() { (list.asked, list.unheard) = ([:], Set(asked.keys)) }
        return list
    }

    func has(_ app: String) -> Bool { apps.contains(app.lowercased()) }

    /// Whether it is a browser of which private windows are left out.
    func knows(_ app: String) -> Bool {
        marks[app.lowercased()] != nil || isAsked(app)
    }

    /// The browsers that are asked which of their windows are private.
    var everyAsked: Set<String> { events.union(asked.keys) }

    private func isAsked(_ app: String) -> Bool { everyAsked.contains(app.lowercased()) }

    /// Whether a browser says that its window is a private one: where it is asked, and otherwise in
    /// the title. One that has not said it in time counts as one.
    func isPrivate(_ window: Window) -> Bool {
        window.said == .itIsPrivate || window.said == .untold
            || marks[window.app.lowercased()]?.are(in: window.title) ?? false
    }

    /// Whether the window has yet to say what it is: it was asked and has not answered, or its
    /// title is one that every window of this browser has at first. A menu and a tip have none at
    /// all, and nobody waits for them.
    func isOpen(_ window: Window) -> Bool {
        window.said == .nothingYet || !window.title.isEmpty
            && first[window.app.lowercased()]?.contains(window.title) ?? false
    }

    /// Whether a window is known for none that a browser calls private. One that never says what it
    /// is can belong to one that is left out, as a sheet does.
    func isOrdinary(_ window: Window) -> Bool {
        isAsked(window.app) ? window.said == .ordinary
            : !window.title.isEmpty && !isPrivate(window)
    }

    /// Whether words of the list stand in the title of the window. The list has them in the form
    /// that the title gets here (`comparable` in front.py), and they are compared character by
    /// character, as Python does it.
    func catches(_ window: Window) -> Bool {
        if titles.isEmpty { return false }
        let title = window.title.precomposedStringWithCompatibilityMapping.lowercased()
        return titles.contains { title.range(of: $0, options: .literal) != nil }
    }

    func names(_ window: Window) -> Bool {
        has(window.app) || isPrivate(window) || catches(window)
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

/// What is looked at, in the pixels of the main screen: that one, or all that are recorded.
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

/// The looks at the windows, which all judges share: a look that is made for one of them is there
/// for the others too. What follows from all of them together is here as well, the log of the
/// windows (`note`) and what `now.json` says (`told`).
///
/// The log says no more than the film shows: while that is plain, and while a window of the list is
/// in front, that something was left out, and of a time in which nobody could tell the windows
/// nothing. Of several screens those count on which the window in front lies.
///
/// It asks nothing of macOS itself, so that `JobOS judge` can take it through a story. Any thread
/// may call it.
final class Looks {
    private let clock: () -> Double, look: () -> [Window]?
    private let looking = NSLock()          // around a look, so that no two are made at once
    private let lock = NSLock()             // around all that follows, and never while one is made
    private(set) var judges: [Judge] = []   // one for each screen, and never none
    private var log: WindowLog?             // nil for a stream without pictures, and at the end
    private var names: [String] = []        // the applications of the list that the last one saw
    private var since: Double?              // when that began
    private var front: [String: String]?, frontAt = -Double.infinity

    /// A judge for each of `screens`. `pictures` is whether they are for them, and not for the
    /// sound.
    init(_ screens: [Box], _ clock: @escaping () -> Double, _ log: WindowLog? = nil,
         pictures: Bool = true, _ look: @escaping () -> [Window]?) {
        (self.clock, self.log, self.look) = (clock, log, look)
        judges = screens.map { Judge($0, clock, pictures: pictures, self) }
    }

    /// The recording has ended, and what comes to the front from now on is not noted.
    func leave() { lock.withLock { log = nil } }

    /// To be called ten times a second: look where something can be there that is to be left out,
    /// or `anyway`. The answer says whether the look has found something new.
    func beat(_ anyway: Bool) -> Bool {
        (anyway || judges.contains { $0.matters() }) && see()
    }

    /// Look once, for a picture of the screen of `judge` that was taken at the moment `taken`, or
    /// for this moment. The answer says whether it is another one than that of the last look.
    @discardableResult func see(_ judge: Judge? = nil, _ taken: Double? = nil) -> Bool {
        looking.withLock {
            let windows = look(), now = clock()
            let news = judges.map { $0.took(windows, now, $0 === judge ? taken ?? now : now) }
            return lock.withLock { took(windows, now) || news.contains(true) }
        }
    }

    private func took(_ windows: [Window]?, _ now: Double) -> Bool {
        let before = (names, front)
        names = judges.map(\.found.names).reduce(into: []) { all, some in
            all += some.filter { !all.contains($0) }
        }
        since = names.isEmpty ? nil : since ?? now
        if let one = windows?.first(where: \.front) {
            (front, frontAt) = (["app": one.app, "name": one.name], now)
        } else if now - frontAt > 60 {
            // Up to then the last one stays, as when the desktop takes what is typed.
            front = nil
        }
        let isNew = note(windows, now)
        return isNew || (names, front) != before
    }

    /// Hand the window in front to the log. `windows` are those of the look that was made at the
    /// moment `now`, nil where it failed. The answer says whether the log has something to write.
    private func note(_ windows: [Window]?, _ now: Double) -> Bool {
        guard let log else { return false }
        let ahead = windows?.first(where: \.front)
        let there = judges.filter { one in
            ahead.map { !$0.box.within(one.screen).isEmpty } ?? false
        }
        let film = (there.isEmpty ? judges : there).map { $0.shows(now) }
        guard windows != nil, !film.contains(.nothingKnown) else {
            log.lost()
            return false
        }
        // The filter leaves the application out, and the film goes on without it. macOS can have
        // told of its process and not yet of the identifier that its windows are known by.
        let isOut = ahead.map { judges[0].isOut($0, now) } ?? .no
        if isOut == .notYetKnown { return false }           // it is noted once it is known
        if film.contains(.plain) || isOut == .yes { return log.look(.leftOut) }
        return log.look(ahead.map {
            Shown(app: $0.app, name: $0.name, title: judges[0].keepsTitles ? $0.title : nil)
        })
    }

    /// What `now.json` says. Its times are those of the wall clock, by which it is `wall` now. That
    /// the windows cannot be told is said once it has been so for ten seconds, and of several
    /// screens where it is so of each. `how` is "part" where some of them are plain and others not.
    func told(_ wall: Double) -> [String: Any] {
        lock.withLock {
            let now = clock(), found = judges.map(\.found)
            let failing = found.compactMap(\.failing)
            let lasts = failing.count == found.count && failing.allSatisfy { now - $0 >= 10 }
            func at(_ moment: Double?) -> Any {
                moment.flatMap { $0.isFinite ? wall - (now - $0) : nil } ?? NSNull()
            }
            let plain = found.filter(\.isPlain).count
            return ["at": wall, "front": front ?? NSNull(), "left_out": names,
                    "how": plain == 0 ? "cut" : plain == found.count ? "plain" : "part",
                    "since": at(lasts ? failing.min() : since),
                    "seen": at(found.compactMap(\.seen).max()),
                    "error": lasts ? found[0].error : ""]
        }
    }
}

/// Whether a picture of a screen may be written.
///
/// One rule decides it: a picture is written if the look that was made after it had arrived sees no
/// window of the list, and if it was taken at least `goneSeconds` after the first look that did not
/// see it any more. The first half is for a window that comes. The second is for one that goes,
/// because a picture that has waited for its turn can still show it.
///
/// **What the last look had is there until the next one that does not have it.** The window went at
/// some moment between the two, and more than a second can lie there where this program gets no
/// turn. That holds for the words of a title as well, for a window for which the film waits, and
/// for a private one while the filter leaves it out.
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
/// So it is with a window of any application that is left out for words in its title. It stays left
/// out for two seconds after they have gone from there (`hasWords`): a browser can show the old
/// page until the next one of the site is there, with the address of that one in the title.
///
/// The film stands still for a second at the most while a new window of a browser has not said what
/// it is, and while the filter does not leave a new private one out yet. After that second the
/// private one makes the film plain, and the other one counts as an ordinary one. Not so with a
/// browser that is asked: a window of which it has not said for half a second what it is is left
/// out as a private one is, until it has (`Said.untold`). Where such a window goes before that, the
/// second half of the rule counts for it too, and the film stands still for as long (`waited`).
///
/// Any thread may call it.
final class Judge {
    static let goneSeconds = 0.5
    static let cutSeconds = 0.1
    /// How long the film stands still at the most for a new window of a browser (`HOLD_SECONDS`).
    static let holdSeconds = 1.0
    /// How long a window stays left out in all once the words of the list have gone from its title
    /// (`TITLE_SECONDS`).
    static let titleSeconds = 2.0
    /// A window, by its process and its number.
    private struct Seen: Hashable {
        let process: pid_t, number: CGWindowID

        init(process: pid_t, number: CGWindowID) {
            (self.process, self.number) = (process, number)
        }

        init(_ window: Window) { self.init(process: window.process, number: window.number) }
    }
    /// Stands for what cannot be told where otherwise a window does.
    private static let unknown = Seen(process: -1, number: 0)

    let screen: Box
    private let clock: () -> Double
    private let pictures: Bool              // whether it is for them, and not for the sound
    private unowned let looks: Looks
    private let lock = NSLock()             // around all that follows, and never while one looks
    private var list: List?                 // nil until one could be read
    private var running: [pid_t: String] = [:]
    private var ours: Set<pid_t> = []       // those of them that the list names
    private var cut: [pid_t: Double] = [:]  // what the filter leaves out, since when
    private var ended: Set<pid_t> = []      // those of them that do not run any more
    // Of the browsers whose windows the filter tells apart: the windows that it lets through, and
    // those that it is to let through by the last look.
    private var kept: [pid_t: Set<CGWindowID>] = [:], wanted: [pid_t: Set<CGWindowID>] = [:]
    // The windows that the last look saw of those that the filter is to leave out by themselves.
    private var privates: Set<CGWindowID> = []
    // Until when each of these counts as there, and which of them the last look had: an application
    // with a window that is left out by itself, a title with words of the list, a window of a
    // browser for which the film waits, and one to be left out that a picture can show.
    private var last: [pid_t: Double] = [:], hiding: Set<pid_t> = []
    private var worded: [CGWindowID: Double] = [:], words: Set<CGWindowID> = []
    private var waited: [Seen: Double] = [:], open: Set<Seen> = []
    private var seen: [Seen: Double] = [:], there: Set<Seen> = []
    private var born: [CGWindowID: Double] = [:]    // when a look saw each window first
    private var shown = false               // whether the last look saw one that a picture can show
    private var uncut = false               // whether that was one for the filter to leave out
    private var names: [String] = []        // the applications of the list that it saw at all
    private var error = "", failing: Double?        // why the windows cannot be told, since when
    private var plain = false               // from such a look on until a picture may be written
    private var unsure = false              // whether that is because nobody could tell the windows

    /// Made by `Looks`.
    fileprivate init(_ screen: Box, _ clock: @escaping () -> Double, pictures: Bool,
                     _ looks: Looks) {
        (self.screen, self.clock, self.pictures, self.looks) = (screen, clock, pictures, looks)
    }

    /// The recording has ended (`Looks.leave`).
    func leave() { looks.leave() }

    /// Whether a picture may be written that was taken at the moment `taken`. Asked once it came.
    func allows(_ taken: Double) -> Bool {
        if lock.withLock({ matters(taken) }) { looks.see(self, taken) }
        return lock.withLock {
            let allowed = isClear(taken, Judge.goneSeconds) && !waits(taken)
            if allowed { plain = false }
            return allowed
        }
    }

    /// Whether nothing that is to be left out has been seen for so many seconds.
    func clear(for seconds: Double) -> Bool { lock.withLock { isClear(clock(), seconds) } }

    private func isClear(_ moment: Double, _ seconds: Double) -> Bool {
        hasNone(of: seen, moment, seconds)
    }

    /// Whether a picture of that moment shows none of these, each with until when it was there.
    private func hasNone(of these: [Seen: Double], _ moment: Double, _ seconds: Double) -> Bool {
        these.allSatisfy { moment >= $0.value + seconds || isOut($0.key, moment) }
    }

    /// Whether a picture of that moment can show a window for which the film waits, or for which it
    /// did before that one was closed or went to another screen. It is not written, and no plain
    /// one takes its place.
    private func waits(_ moment: Double) -> Bool {
        !hasNone(of: waited, moment, Judge.goneSeconds)
    }

    /// Whether something can be there now that is to be left out.
    fileprivate func matters() -> Bool { lock.withLock { matters(clock()) } }

    /// What the last look has found.
    struct Found {
        let names: [String], isPlain: Bool, seen: Double?, error: String, failing: Double?
    }

    fileprivate var found: Found {
        lock.withLock {
            Found(names: names, isPlain: shown || !error.isEmpty, seen: seen.values.max(),
                  error: error, failing: failing)
        }
    }

    enum Shows { case picture, plain, nothingKnown }

    /// What the film shows of the screen at the moment `now`: the pictures, or the plain one, and
    /// that one also because nobody could tell the windows.
    fileprivate func shows(_ now: Double) -> Shows {
        lock.withLock {
            let isPlain = plain || !isClear(now, Judge.goneSeconds)
            return !isPlain ? .picture : unsure ? .nothingKnown : .plain
        }
    }

    enum Out { case no, yes, notYetKnown }

    /// Whether a window is left out by the list, or because its process is of an application of it.
    fileprivate func isOut(_ window: Window, _ now: Double) -> Out {
        lock.withLock {
            guard list != nil, !waits(window, now) else { return .notYetKnown }
            return isNamed(window, now) || ours.contains(window.process) ? .yes : .no
        }
    }

    fileprivate var keepsTitles: Bool { lock.withLock { list?.keepsTitles ?? false } }

    /// The list as it is now, and whether it is another one. While it cannot be read, the last one
    /// that could be counts on: a damaged list is not an empty one.
    @discardableResult func take(_ list: List?) -> Bool {
        lock.withLock {
            guard let list, list != self.list else { return false }
            // Of a browser that is asked from now on nobody knows yet what its windows are, so
            // they count as new ones.
            if !list.everyAsked.isSubset(of: self.list?.everyAsked ?? []) { born = [:] }
            self.list = list
            count()
            return true
        }
    }

    /// The applications that run, by the numbers of their processes.
    func runs(_ running: [pid_t: String]) {
        lock.withLock {
            // The filter goes on leaving out one that has ended, whose last window can be in the
            // list a moment longer, a browser until its last picture is there (`misses`). It does
            // not know another one that has the same number later.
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

    /// Whether words of the list are in the title of the window, or were so until a moment ago.
    private func hasWords(_ window: Window, _ now: Double) -> Bool {
        list?.catches(window) ?? false
            || now - (worded[window.number] ?? -.infinity) < Judge.titleSeconds
    }

    /// Whether the window is one to be left out.
    private func isNamed(_ window: Window, _ now: Double) -> Bool {
        list?.names(window) ?? false || hasWords(window, now)
    }

    /// The processes of the applications that have a window among `windows` that is left out by
    /// itself, a private one or one for its title, each with the numbers of those that are known
    /// for others. So it is for half a second after the last such window has gone, whose last
    /// picture can be on its way. An application of the list is none of them, because all of it is
    /// left out.
    ///
    /// It counts for every process of such an application. macOS 27.2 leaves out an application
    /// and not a process, and the other windows of another one would be missing.
    func apart(_ windows: [Window]) -> [pid_t: Set<CGWindowID>] {
        lock.withLock { apart(windows, clock()) }
    }

    private func apart(_ windows: [Window], _ now: Double) -> [pid_t: Set<CGWindowID>] {
        guard let list else { return [:] }
        let known = windows.filter {
            (list.knows($0.app) || !list.titles.isEmpty) && !list.has($0.app)
                && !ours.contains($0.process)
        }
        let these = Set(known.filter {
            isNamed($0, now) || now - (last[$0.process] ?? -.infinity) < Judge.goneSeconds
        }.map(\.app))
        return Dictionary(grouping: known.filter { these.contains($0.app) }, by: \.process)
            .mapValues { all in
                // Of a browser only what macOS names as its own can be asked what it is.
                let isBrowser = all.contains { list.knows($0.app) }
                return Set(all.filter {
                    list.isOrdinary($0) && !hasWords($0, now) && !waits($0, now)
                        && (!isBrowser || list.knows($0.app))
                }.map(\.number))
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
    ///
    /// A browser is to be let through again once its last private window has been gone for half a
    /// second, as in `apart`, and that also where it has ended. macOS 27.2 leaves out an
    /// application and not a process: with the old filter every window of the browser would be
    /// missing once it is started again.
    private var misses: [pid_t: Set<CGWindowID>] {
        if !pictures { return [:] }
        var found: [pid_t: Set<CGWindowID>] = [:]
        for (process, windows) in wanted {
            guard let there = kept[process] else { found[process] = windows; continue }
            let other = windows.subtracting(there).union(there.intersection(privates))
            if !other.isEmpty { found[process] = other }
        }
        for process in kept.keys where wanted[process] == nil
            && clock() - (last[process] ?? -.infinity) >= Judge.goneSeconds { found[process] = [] }
        return found
    }

    /// Whether the film waits for a browser, or for the filter to leave its new window out, or
    /// until such a window is in no picture any more.
    var waits: Bool { lock.withLock { waits(clock()) } }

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
            || pictures && (!open.isEmpty || running.values.contains(where: list.knows))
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
        isOut(Seen(window), taken)
    }

    /// Take a look that was made at the moment `now`, for a picture that was taken at the moment
    /// `taken`. Its `windows` are nil where it failed. The answer says whether it is another one
    /// than the last.
    fileprivate func took(_ windows: [Window]?, _ now: Double, _ taken: Double) -> Bool {
        lock.withLock { takes(windows, now, taken) }
    }

    private func takes(_ windows: [Window]?, _ now: Double, _ taken: Double) -> Bool {
        let before = (names, shown, error)
        if list == nil {
            error = "the list of what is left out cannot be read"
        } else {
            error = windows == nil && matters(taken) ? "macOS gives no list of the windows" : ""
        }
        (names, shown, uncut) = ([], false, false)
        let had = (open: open, there: there)
        open = []
        there = []
        if let windows, let list {
            born = Dictionary(windows.map { ($0.number, born[$0.number] ?? now) }) { one, _ in one }
            let caught = Set(windows.filter { list.catches($0) }.map(\.number))
            for number in caught.union(words) { worded[number] = now }
            words = caught
            worded = worded.filter {
                !list.titles.isEmpty && now - $0.value < Judge.titleSeconds
            }
            let hidden = windows.filter { !list.has($0.app) && isNamed($0, now) }
            privates = Set(hidden.map(\.number))
            let these = Set(hidden.map(\.app))
            let processes = Set(windows.filter { these.contains($0.app) }.map(\.process))
            for process in processes.union(hiding) { last[process] = now }
            hiding = processes
            wanted = apart(windows, now)
            for (place, one) in windows.enumerated()
            where isNamed(one, now) && canBeSeen(place, windows, screen) {
                let isWhole = list.has(one.app)     // or it is this window alone
                let kind = isWhole ? "" : !list.isPrivate(one) ? " (by its title)"
                    : one.said == .untold ? " (perhaps private)" : " (private)"
                let name = (one.name.isEmpty ? one.app : one.name) + kind
                if !names.contains(name) { names.append(name) }
                if isOut(one, taken) { continue }
                if !isWhole && now - (born[one.number] ?? now) < Judge.holdSeconds {
                    open.insert(Seen(one))
                    continue
                }
                shown = true
                // The words were in its title until `worded`, and two seconds are all it gets.
                if list.names(one) {
                    there.insert(Seen(one))
                } else {
                    seen[Seen(one)] = (worded[one.number] ?? now)
                        + Judge.titleSeconds - Judge.goneSeconds
                }
                if isWhole && cut[one.process] == nil { uncut = true }
            }
            for one in windows {
                if waits(one, now) {
                    if one.box.within(screen).isEmpty || isOut(one, taken) { continue }
                    open.insert(Seen(one))
                } else if !isNamed(one, now) { waited[Seen(one)] = nil }   // it is an ordinary one
            }
        }
        if !error.isEmpty { there.insert(Judge.unknown) }
        // What the last look had is there until this one, unless it says now that it is ordinary.
        for one in had.there { seen[one] = max(seen[one] ?? now, now) }
        for one in there { seen[one] = now }
        for one in had.open where waited[one] != nil { waited[one] = now }
        for one in open { waited[one] = now }
        // What was seen a minute ago is in no picture any more. When that was last is told on.
        let newest = seen.values.max()
        seen = seen.filter { now - $0.value < 60 || $0.value == newest }
        waited = waited.filter { now - $0.value < 60 }
        if shown || !error.isEmpty { (plain, unsure) = (true, !shown) }
        failing = error.isEmpty ? nil : failing ?? now
        return (names, shown, error) != before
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

    /// The film is plain from now on, until a picture comes that may be written.
    func hide() {
        if !plain { gray() }
        (plain, owed) = (true, true)
    }
}

/// The two files in the directory `front`. Used on one queue.
final class FrontFiles {
    private let directory: String
    private var written: NSDictionary?, at = 0.0

    init(_ directory: String) { self.directory = directory }

    private func read(_ name: String) -> Any? {
        FileManager.default.contents(atPath: directory + "/" + name)
            .flatMap { try? JSONSerialization.jsonObject(with: $0) }
    }

    func list() -> List? { List(read("list.json")) }

    /// What macOS said last of each browser (`Browsers.states`), however long ago that was.
    func states() -> [String: String] {
        (read("now.json") as? [String: Any])?["browsers"] as? [String: String] ?? [:]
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

/// Leave out of these streams what the list in `directory` names, from their start on. They are
/// those of the recorded screens, or the one of the sound. Each picture of a screen is judged, and
/// each screen has its own judge. To be called on the main thread, before the streams start.
func leaveOut(_ directory: String, of captures: [Capture]) {
    let main = Screen.main(), applications = Applications(), files = FrontFiles(directory)
    let pictures = captures[0].outputs.contains(.screen)
    // The places of the screens as they are now. While macOS has them at others, until this program
    // ends for that, nobody can tell which window is on which of them.
    func places() -> [CGRect] {
        captures.map { CGDisplayBounds($0.display ?? CGMainDisplayID()) }
    }
    let first = places(), log = pictures ? WindowLog(directory) : nil
    log?.idle = secondsUntouched
    let boxes = zip(captures, first).map { one, place in
        one.display == nil ? main.pixels : main.box(place) ?? main.pixels
    }
    let screen = Screen(pixels: boxes.dropFirst().reduce(boxes[0]) { $0.around($1) },
                        scale: main.scale)
    // Each question to a browser runs on a thread that nothing else waits for. Before the first one
    // to a browser that is asked by an Apple Event macOS asks the person, where it has not yet.
    let heard = Browsers(moment, last: files.states()) { process, windows, byEvent, then in
        DispatchQueue.global(qos: .userInitiated).async {
            then(byEvent ? tells(process, asks: true) : titles(of: process, windows))
        }
    }
    let looks = Looks(boxes, moment, log, pictures: pictures) {
        captures.count > 1 && places() != first ? nil : look(screen, applications).map(heard.told)
    }
    // macOS is not asked again after its yes: it says no to every program while the Mac shuts down.
    // Where the person has taken the permission back, the browser refuses the next question.
    var hears = false
    func mayHear() -> Bool {
        hears = hears || pictures && hearsTitles()
        return hears
    }
    /// The list as it is now, for all that go by it. The answer says whether it is another one. It
    /// is that also where macOS lets this program hear the titles from now on.
    func takeList() -> Bool {
        var list = files.list()?.hearing(mayHear())
        if !pictures { list?.events = [] }
        if let list { heard.take(list) }
        return looks.judges.map { $0.take(list) }.contains(true)
    }
    for (one, judge) in zip(captures, looks.judges) { (one.judge, one.heard) = (judge, heard) }
    _ = takeList()
    func cutAnew() { captures.forEach { $0.cutAnew() } }
    // Not the notification of a start, which macOS does not send for an application without an
    // icon in the Dock. This one is told while the main thread runs its event loop.
    kept.append(NSWorkspace.shared.observe(\.runningApplications, options: .initial) { all, _ in
        applications.forget()
        let running = Dictionary(all.runningApplications.map {
            ($0.processIdentifier, $0.bundleIdentifier ?? $0.localizedName ?? "")
        }) { $1 }
        heard.runs(Set(running.keys))
        looks.judges.forEach { $0.runs(running) }
        cutAnew()
    })
    if pictures {
        for (one, judge) in zip(captures, looks.judges) {
            one.film = Film<CVPixelBuffer>(judge, moment, write: one.write, gray: one.gray,
                                           single: one.single)
        }
    }
    // Three queues: a look waits neither for the reader of the pictures nor for the disk. The
    // sound has no picture that shows a window, and its looks only find what is to be cut out.
    let inOneSecond = pictures ? 10 : 1
    let disk = DispatchQueue(label: "tech.jobos.front")
    let beat = DispatchSource.makeTimerSource(
        flags: .strict, queue: DispatchQueue(label: "tech.jobos.looks", qos: .userInitiated))
    beat.schedule(deadline: .now(), repeating: 1 / Double(inOneSecond),
                  leeway: .milliseconds(10))
    var beats = 0, lacks = captures.map { _ in Judge.Lacks() }
    beat.setEventHandler {
        let second = beats % inOneSecond == 0
        beats += 1
        let found = looks.beat(second && pictures)
        for (number, one) in captures.enumerated() {
            if let film = one.film { one.queue.async { if !one.quiet { film.beat() } } }
            let lack = looks.judges[number].lacks
            if lack != lacks[number] {
                lacks[number] = lack
                if lack != Judge.Lacks() { DispatchQueue.main.async(execute: one.cutAnew) }
            }
        }
        if !found && !second { return }
        disk.async {
            if takeList() { DispatchQueue.main.async(execute: cutAnew) }
            if pictures {
                files.keep(looks.told(Date().timeIntervalSince1970)
                    .merging(["browsers": heard.states]) { $1 })
            }
            log?.write()
        }
    }
    beat.resume()
    kept.append(beat)
}

extension Capture {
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
                        if stream !== self.stream { return }    // it has ended meanwhile (`gone`)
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

    /// The filter for the screen that leaves out what the list names, the applications by the
    /// numbers of their processes, and of the browsers among them the windows that it lets through.
    /// Nil where `content` does not have the screen.
    ///
    /// Nothing of a browser is left out of the sound, for which macOS knows no windows.
    func leavingOut(_ content: SCShareableContent)
        -> (SCContentFilter, [pid_t: SCRunningApplication], [pid_t: Set<CGWindowID>])? {
        let number = self.display ?? CGMainDisplayID()
        guard let display = content.displays.first(where: { $0.displayID == number })
        else { return nil }
        var out: [pid_t: SCRunningApplication] = [:], kept: [pid_t: Set<CGWindowID>] = [:]
        if let judge {
            // One that has no window at this moment is not named, and stays left out all the same.
            out = cutOut.filter { judge.lists($0.key) }
            for one in judge.listed(content.applications) { out[one.processID] = one }
            if film != nil {
                let windows = content.windows.map(Window.init)
                kept = judge.apart(heard?.known(windows) ?? windows)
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
    func single(_ then: @escaping (CVPixelBuffer?, Double) -> Void) {
        DispatchQueue.main.async {
            if self.leaving { return }
            let now = moment()
            func here(_ picture: CVPixelBuffer?) {
                self.queue.async { if !self.quiet { then(picture, now) } }
            }
            guard let filter = self.filter else { return here(nil) }
            self.asked.enter()
            SCScreenshotManager.captureSampleBuffer(
                contentFilter: filter, configuration: self.configuration) { sample, _ in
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
        $0["story"] != nil ? filmed($0) : $0["looks"] != nil ? logged($0)
            : $0["parts"] != nil ? wholes($0) : $0["told"] != nil ? found($0)
            : $0["orders"] != nil ? answered($0) : judged($0)
    })
}

/// The screens of a case: its `screens`, each with its place, or the one `screen` with its size.
func screens(_ one: [String: Any]) -> [Box]? {
    if let all = one["screens"] as? [[Int]] {
        return all.map { Box(left: $0[0], top: $0[1], width: $0[2], height: $0[3]) }
    }
    guard let size = one["screen"] as? [Int], size.count == 2 else { return nil }
    return [Box(left: 0, top: 0, width: size[0], height: size[1])]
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
/// second, but none for so many seconds from then on as `rests` says: the program gets no turn. A
/// window can have its `number`, and `keeps` has for each browser among `cut` the numbers of those
/// that the filter lets through. `until` is the story's end. Then `wants` says whether
/// another filter is needed, and `cut` how many processes that run the one in force leaves out. A
/// story that names a directory as `log` has the log of the windows written there. It begins at
/// 10:15 on 14 March 2026 in UTC. A window is of the process of its application, or of that of the
/// application `process_of`. With `sound` it is the story of the stream of the sound.
///
/// `hears` is whether macOS lets the program hear what windows say to a screen reader. Without that
/// word it does not. A window can have what it `says` there, and an answer has what was so when the
/// question came. A browser that is asked by an Apple Event has `mode` for each of its windows and,
/// where they are not those in the list, the place `told_box` and the title `told_title`. That
/// answer has what is so when it comes. `answers` has for an application how many seconds it takes
/// for one from then on, a fiftieth without that word. With null it gives none, which is known
/// after `answerSeconds` or `eventSeconds`. With "refused" it answers that macOS does not let the
/// program ask it, and with "gone" that its process has ended. `last` has what macOS had said of
/// the browsers before. The story's answer has each question as `asked`: its moment, the
/// application and the windows. `browsers` in it is what holds for them in the end, and `looked`
/// how often it was looked up whether macOS lets the program hear the titles.
///
/// Where the case has several `screens`, a step with `of` is for the screen with that number alone:
/// its picture, or the filter of its stream. In the film the number then stands behind the moment,
/// and `wants` and `cut` have an answer for each screen.
func filmed(_ one: [String: Any]) -> [String: Any] {
    guard let boxes = screens(one), let until = one["until"] as? Double,
          var steps = one["story"] as? [[String: Any]] else { return [:] }
    let several = one["screens"] != nil
    var now = 0.0, windows: [Window]? = [], count = 0, beats = 0, film: [[Any]] = []
    var singles: [(at: Double, here: () -> Void)] = [], takes: Double? = 0.05
    var answers: [(at: Double, here: () -> Void)] = [], ways: [String: Any] = [:]
    var numbers: [String: pid_t] = [:], list: Any?, hears = false, looked = 0
    var says: [CGWindowID: String] = [:], asked: [[Any]] = []
    func rounded(_ value: Double) -> Double { (value * 1000).rounded() / 1000 }
    func number(_ app: String) -> pid_t {
        let known = numbers[app.lowercased()] ?? pid_t(numbers.count + 1)
        numbers[app.lowercased()] = known
        return known
    }
    let log = (one["log"] as? String).map { WindowLog($0) { 1773483300 + now } }
    var tells: [pid_t: (told: [Told], there: [There])] = [:]
    let last = one["last"] as? [String: String] ?? [:]
    let heard = Browsers({ now }, last: last) { process, windows, byEvent, then in
        let app = numbers.first { $0.value == process }!.key
        asked.append([rounded(now), app, windows.sorted().map(Int.init)])
        let way = ways[app] ?? 0.02, seconds = way is String ? 0.02 : way as? Double
        let says = says.filter { windows.contains($0.key) }
        answers.append((now + (seconds ?? (byEvent ? eventSeconds : Double(answerSeconds))), {
            let all = tells[process] ?? ([], [])
            then(way as? String == "gone" ? .gone : way is String ? .refused
                 : seconds == nil ? .nothing
                 : byEvent ? .windows(all.told, there: all.there) : .titles(says))
        }))
    }
    let looks = Looks(boxes, { now }, log, pictures: one["sound"] == nil) {
        count += 1
        return windows.map(heard.told)
    }
    let made = looks.judges.enumerated().map { number, judge in
        func wrote(_ what: Any) {
            film.append(several ? [rounded(now), number, what] : [rounded(now), what])
        }
        return Film<Any>(judge, { now }, write: wrote, gray: { wrote("plain") }, single: { then in
            let asked = now, given = takes != nil
            singles.append((now + (takes ?? 0.05), { then(given ? "single" : nil, asked) }))
        })
    }
    while true {
        let step = steps.first?["at"] as? Double ?? .infinity
        let picture = singles.first?.at ?? .infinity
        answers.sort { $0.at < $1.at }
        let answer = answers.first?.at ?? .infinity
        now = min(step, picture, answer, Double(beats) / 10)
        if now > until { break }
        if step == now {
            let step = steps.removeFirst(), of = step["of"] as? Int
            if let word = step["hears"] { hears = word as? Bool ?? false }
            if let word = step["list"] { list = word }
            if step["list"] != nil || step["hears"] != nil {
                func allowed() -> Bool { looked += 1; return hears }
                let list = List(list)?.hearing(allowed())
                if let list { heard.take(list) }
                looks.judges.forEach { $0.take(list) }
            }
            ways.merge(step["answers"] as? [String: Any] ?? [:]) { $1 }
            if let running = step["running"] as? [String] {
                let numbers = running.map { (number($0), $0) }
                heard.runs(Set(numbers.map(\.0)))
                looks.judges.forEach { $0.runs(Dictionary(uniqueKeysWithValues: numbers)) }
            }
            if let seen = step["windows"] {
                tells = [:]
                windows = (seen as? [[String: Any]])?.map {
                    var one = Window($0)
                    one.process = number($0["process_of"] as? String ?? one.app)
                    one.number = $0["number"] as? CGWindowID ?? 0
                    says[one.number] = $0["says"] as? String
                    tells[one.process, default: ([], [])].there.append(
                        There(number: one.number, box: one.box, title: one.title))
                    if let mode = $0["mode"] as? String {
                        let place = Window(["box": $0["told_box"] as Any]).box
                        let title = $0["told_title"] as? String ?? one.title
                        tells[one.process]!.told.append(
                            Told(isPrivate: mode != "normal", box: place, title: title))
                    }
                    return one
                }
            }
            if let cut = step["cut"] as? [String] {
                var keeps: [pid_t: Set<CGWindowID>] = [:]
                for (app, windows) in step["keeps"] as? [String: [CGWindowID]] ?? [:] {
                    keeps[number(app)] = Set(windows)
                }
                for (screen, judge) in looks.judges.enumerated() where of ?? screen == screen {
                    judge.cuts(Set(cut.map(number)), keeping: keeps, since: now)
                    made[screen].renew()
                }
            }
            if let single = step["single"] { takes = single as? Double }
            if let rests = step["rests"] as? Double {
                beats = max(beats, Int(((now + rests) * 10).rounded(.up)))
            }
            if let taken = step["picture"] as? Double { made[of ?? 0].arrived(taken, taken) }
        } else if picture == now {
            singles.removeFirst().here()
        } else if answer == now {
            answers.removeFirst().here()
        } else {
            _ = looks.beat(beats % 10 == 0)
            beats += 1
            made.forEach { $0.beat() }
            log?.write()
        }
    }
    now = until
    let told = looks.told(now).mapValues { ($0 as? Double).map(rounded) ?? $0 }
    let wants = looks.judges.map(\.needsCut), cut = looks.judges.map(\.leavesOut.count)
    return ["film": film, "looks": count, "wants": several ? wants : wants[0],
            "cut": several ? cut : cut[0], "now": told, "asked": asked, "browsers": heard.states,
            "looked": looked]
}

/// What the windows `open` of a case are by the answer `told` of their browser.
func found(_ one: [String: Any]) -> [String: Any] {
    func box(_ of: Any) -> Box { Window(["box": of]).box }
    guard let told = one["told"] as? [[Any]], let there = one["there"] as? [[Any]],
          let known = one["known"] as? [String: String], let open = one["open"] as? [CGWindowID]
    else { return [:] }
    let words: [Said: String] = [.itIsPrivate: "private", .ordinary: "ordinary",
                                 .nothingYet: "sheet"]
    let all = told.map {
        Told(isPrivate: $0[0] as! String != "normal", box: box($0[1]), title: $0[2] as! String)
    }
    let found = kinds(Set(open), all, there.map {
        There(number: $0[0] as! CGWindowID, box: box($0[1]), title: $0[2] as! String)
    }) { number in
        words.first { $0.value == known[String(number)] }?.key
    }
    return ["kinds": Dictionary(uniqueKeysWithValues: found.map {
        (String($0.key), words[$0.value]!)
    })]
}

/// The windows of a case that can be seen on one of its screens, and those of them that its list
/// names, by their places.
func judged(_ one: [String: Any]) -> [String: Any] {
    guard let screens = screens(one), let list = List(one["list"]),
          let windows = (one["windows"] as? [[String: Any]])?.map(Window.init) else { return [:] }
    return ["seen": windows.indices.filter { place in
                screens.contains { canBeSeen(place, windows, $0) }
            },
            "left_out": Set(screens.flatMap { leftOut(windows, list, $0) }).sorted()]
}

/// The pictures that go out of a case with the places of its `parts` in one of the size `whole`,
/// each with its moment and its bytes. Its `steps` have their moment, `at`, and the number of a
/// screen, `of`. One with `light` has a picture for it: that is its light in the first row, and one
/// more in each row after it, and its two colors are 7 and 9. One without covers the screen.
/// `pause` and `until` are those of `Whole` and of the case.
func wholes(_ one: [String: Any]) -> [String: Any] {
    guard let size = one["whole"] as? [Int], let words = one["parts"] as? [String],
          let pause = one["pause"] as? Double, let until = one["until"] as? Double,
          var steps = one["steps"] as? [[String: Any]] else { return [:] }
    let places = words.compactMap { Part($0, size[0], size[1])?.place }
    if places.count < words.count { return ["refused": true] }
    var now = 0.0, waiting: [(at: Double, what: () -> Void)] = [], out: [[Any]] = []
    let whole = Whole(size[0], size[1], places, pause: pause, { now },
                      later: { waiting.append((now + $0, $1)) },
                      out: { out.append([(now * 1000).rounded() / 1000, $0.map(Int.init)]) })
    while true {
        waiting.sort { $0.at < $1.at }
        let step = steps.first?["at"] as? Double ?? .infinity, next = waiting.first?.at ?? .infinity
        if min(step, next) > until { break }
        now = min(step, next)
        if next <= step { waiting.removeFirst().what(); continue }
        let what = steps.removeFirst(), number = what["of"] as? Int ?? 0
        guard let light = what["light"] as? Int else { whole.gray(number); continue }
        whole.put(picture(places[number].width, places[number].height, light), number)
    }
    return ["pictures": out]
}

/// A picture as macOS hands one over, whose rows can be longer than it is wide.
private func picture(_ width: Int, _ height: Int, _ light: Int) -> CVPixelBuffer {
    var made: CVPixelBuffer?
    CVPixelBufferCreate(nil, width, height, kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                        [kCVPixelBufferBytesPerRowAlignmentKey: 64] as CFDictionary, &made)
    let made_ = made!
    CVPixelBufferLockBaseAddress(made_, [])
    defer { CVPixelBufferUnlockBaseAddress(made_, []) }
    for plane in 0..<2 {
        let row = CVPixelBufferGetBytesPerRowOfPlane(made_, plane)
        let base = CVPixelBufferGetBaseAddressOfPlane(made_, plane)!
            .assumingMemoryBound(to: UInt8.self)
        for y in 0..<height >> plane {
            for x in 0..<row {
                base[y * row + x] = x >= width ? 255 : plane == 0 ? UInt8(light + y) : [7, 9][x % 2]
            }
        }
    }
    return made_
}

/// Print an answer as one line of JSON.
func printJSON(_ answer: Any) {
    let data = try! JSONSerialization.data(withJSONObject: answer, options: .sortedKeys)
    print(String(data: data, encoding: .utf8)!)
}
