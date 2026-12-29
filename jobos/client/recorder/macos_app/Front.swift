// What is left out of the pictures: the windows that are on the screen, which of them can be seen,
// and which of those the person's list names.
//
// The list lies in the directory `front` of JobOS's state directory, as the recorder has made it
// for this system: {"apps": ["com.example.vault"], "titles": []}, all in small letters. A window
// is left out when its application is among `apps`, or when its title has a word of `titles`.
//
// The rule by which a window can be seen is the same on every system. It is written here and in
// jobos/client/recorder/front.py, and the cases of tests/front_cases.json hold the two together:
// `JobOS judge FILE` answers them.
//
// `JobOS screen` asks a `Judge` before it writes a picture, and `Film` writes a plain gray one in
// the place of each that may not be written. What the judge knows stands in `front/now.json`, for
// `jobos client status` and the icon. It names applications that are left out, so it stays on this
// computer.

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
    var process: pid_t = 0  // whose it is. For this program alone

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

/// The list of what is left out.
struct List: Equatable {
    var apps: Set<String> = []
    var titles: [String] = []

    /// The list that a JSON object holds, or nil where it is none.
    init?(_ fields: Any?) {
        guard let fields = fields as? [String: Any], let apps = fields["apps"] as? [String],
              let titles = fields["titles"] as? [String] else { return nil }
        (self.apps, self.titles) = (Set(apps), titles)
    }

    func names(_ window: Window) -> Bool {
        if apps.contains(window.app.lowercased()) { return true }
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
                      box: place ?? screen.pixels, solid: false, front: first, process: process)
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
/// A look is made with each picture, and ten times a second besides: a window can come and go while
/// the pictures wait for a slow reader. **While nothing of the list runs, no picture waits for a
/// look.** macOS tells of an application some tenths of a second before its first window is there.
/// One look a second goes on, for a window whose application macOS did not tell of, and because the
/// icon asks which application is in front.
///
/// **What cannot be told counts as something to leave out:** a list that could not be read since
/// this program began, and a look that fails while an application of the list runs.
///
/// It asks nothing of macOS itself, so that `JobOS judge` can take it through a story. Any thread
/// may call it.
final class Judge {
    static let goneSeconds = 0.5

    private let screen: Box, clock: () -> Double, look: () -> [Window]?
    private let looking = NSLock()          // around a look, so that no two are made at once
    private let lock = NSLock()             // around all that follows, and never while one is made
    private var list: List?                 // nil until one could be read
    private var running: [pid_t: String] = [:]
    private var beats = 0
    private var seenAt = -Double.infinity   // when a look saw a window of the list last
    private var names: [String] = []        // the applications that the last look saw
    private var since: Double?              // when that began
    private var error = "", failing: Double?        // why the windows cannot be told, since when
    private var front: [String: String]?, frontAt = -Double.infinity

    init(_ screen: Box, _ clock: @escaping () -> Double, _ look: @escaping () -> [Window]?) {
        (self.screen, self.clock, self.look) = (screen, clock, look)
    }

    /// Whether a picture may be written that was taken at the moment `taken`. Asked once it came.
    func allows(_ taken: Double) -> Bool {
        if lock.withLock({ matters }) { see() }
        return lock.withLock { taken >= seenAt + Judge.goneSeconds }
    }

    /// Whether nothing that is to be left out has been seen for so many seconds.
    func clear(for seconds: Double) -> Bool { lock.withLock { clock() >= seenAt + seconds } }

    /// To be called ten times a second. The answer says whether it is time for the files in
    /// `front`: when a look has found something new, and otherwise once a second.
    func beat() -> Bool {
        let (second, matters) = lock.withLock {
            beats += 1
            return (beats % 10 == 1, self.matters)
        }
        return (second || matters) && see() || second
    }

    /// The list as it is now. While it cannot be read, the last one that could be counts on: a
    /// damaged list is not an empty one.
    func take(_ list: List?) { lock.withLock { self.list = list ?? self.list } }

    /// The applications that run, by the numbers of their processes.
    func runs(_ running: [pid_t: String]) { lock.withLock { self.running = running } }

    /// Whether there can be something on the screen that is to be left out.
    private var matters: Bool {
        guard let list else { return true }
        return !names.isEmpty || !list.titles.isEmpty
            || running.values.contains { list.apps.contains($0.lowercased()) }
    }

    /// Look once. The answer says whether it is another one than that of the last look.
    @discardableResult private func see() -> Bool {
        looking.withLock {
            let windows = look(), now = clock()
            return lock.withLock { took(windows, now) }
        }
    }

    private func took(_ windows: [Window]?, _ now: Double) -> Bool {
        let before = (names, front, error)
        if list == nil {
            error = "the list of what is left out cannot be read"
        } else {
            error = windows == nil && matters ? "macOS gives no list of the windows" : ""
        }
        names = []
        if let windows, let list {
            for one in leftOut(windows, list, screen).map({ windows[$0] }) {
                let name = one.name.isEmpty ? one.app : one.name
                if !names.contains(name) { names.append(name) }
            }
        }
        if !names.isEmpty || !error.isEmpty { seenAt = now }
        since = names.isEmpty ? nil : since ?? now
        failing = error.isEmpty ? nil : failing ?? now
        if let one = windows?.first(where: \.front) {
            (front, frontAt) = (["app": one.app, "name": one.name], now)
        } else if now - frontAt > 60 {
            // Up to then the last one stays, as when the desktop takes what is typed.
            front = nil
        }
        return (names, front, error) != before
    }

    /// What `now.json` says. Its times are those of the wall clock, by which it is `wall` now. That
    /// the windows cannot be told is said once it has been so for ten seconds.
    func told(_ wall: Double) -> [String: Any] {
        lock.withLock {
            let now = clock(), lasts = failing.map { now - $0 >= 10 } ?? false
            func at(_ moment: Double?) -> Any {
                moment.flatMap { $0.isFinite ? wall - (now - $0) : nil } ?? NSNull()
            }
            return ["at": wall, "front": front ?? NSNull(), "left_out": names, "how": "plain",
                    "since": at(lasts ? failing : since), "seen": at(seenAt),
                    "error": lasts ? error : ""]
        }
    }
}

/// What goes into the film: the pictures that may be written, and a plain one in the place of the
/// others. The recorder's feeder repeats the last one every second, a plain one too.
///
/// No picture is kept for later. macOS sends pictures only while something changes, and the last
/// one before the screen stood still can show the window. So once nothing of the list has been seen
/// for a while and no picture has come that may be written, a single one is taken.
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
        guard owed, !asking, judge.clear(for: Judge.goneSeconds + 0.15), clock() >= askAt
        else { return }
        (asking, askAt) = (true, clock() + 1)
        single { picture, asked in
            self.asking = false
            if let picture { self.arrived(picture, asked) }
        }
    }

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
    /// Leave out of the pictures of `configuration` what the list in `directory` names, from the
    /// first picture on. To be called on the main thread, before the start of the stream.
    func leaveOut(_ directory: String, _ configuration: SCStreamConfiguration) {
        let screen = Screen.main(), applications = Applications(), files = FrontFiles(directory)
        let judge = Judge(screen.pixels, moment) { look(screen, applications) }
        judge.take(files.list())
        // Not the notification of a start, which macOS does not send for an application without an
        // icon in the Dock. This one is told while the main thread runs its event loop.
        kept.append(NSWorkspace.shared.observe(\.runningApplications, options: .initial) { all, _ in
            applications.forget()
            judge.runs(Dictionary(all.runningApplications.map {
                ($0.processIdentifier, $0.bundleIdentifier ?? $0.localizedName ?? "")
            }) { $1 })
        })
        let width = configuration.width, height = configuration.height
        let film = Film<CVPixelBuffer>(judge, moment, write: write, gray: {
            let plain = [UInt8](repeating: 48, count: width * height)
                + [UInt8](repeating: 128, count: width * height / 2)
            emit(plain, plain.count)
        }, single: { then in self.single(configuration, then) })
        self.film = film
        // Three queues: a look waits neither for the reader of the pictures nor for the disk.
        let disk = DispatchQueue(label: "tech.jobos.front")
        let beat = DispatchSource.makeTimerSource(
            flags: .strict, queue: DispatchQueue(label: "tech.jobos.looks", qos: .userInitiated))
        beat.schedule(deadline: .now(), repeating: 0.1, leeway: .milliseconds(10))
        beat.setEventHandler {
            let due = judge.beat()
            self.queue.async { if !self.quiet { film.beat() } }
            if due {
                disk.async {
                    judge.take(files.list())
                    files.keep(judge.told(Date().timeIntervalSince1970))
                }
            }
        }
        beat.resume()
        kept.append(beat)
    }

    /// Have one picture taken of the screen as it is, and hand it over on `queue` with the moment
    /// at which it was asked for.
    func single(_ configuration: SCStreamConfiguration,
                _ then: @escaping (CVPixelBuffer?, Double) -> Void) {
        DispatchQueue.main.async {
            if self.leaving { return }
            let asked = moment()
            func here(_ picture: CVPixelBuffer?) {
                self.queue.async { if !self.quiet { then(picture, asked) } }
            }
            guard let filter = self.filter else { return here(nil) }
            self.singles.enter()
            SCScreenshotManager.captureSampleBuffer(
                contentFilter: filter, configuration: configuration) { sample, _ in
                self.singles.leave()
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
    printJSON(cases.map { $0["story"] == nil ? judged($0) : filmed($0) })
}

/// What gets into the film of a case that is a story, with the moment of each picture: "plain",
/// "single", or for one of the stream the moment at which it was taken. Further the number of
/// looks, and what `now.json` says at the end.
///
/// A step of the story has its moment, `at`, and what is so from then on: `list`, `running` with
/// the identifiers of applications, and `windows`, null where a look fails. Or it has a `picture`,
/// which arrives then and was taken at the moment that it names. `single` is how long macOS takes
/// for a single picture from then on, a twentieth of a second without that word, and null where it
/// gives none. The judge has its ten beats a second. `until` is the story's end.
func filmed(_ one: [String: Any]) -> [String: Any] {
    guard let size = one["screen"] as? [Int], size.count == 2, let until = one["until"] as? Double,
          var steps = one["story"] as? [[String: Any]] else { return [:] }
    var now = 0.0, windows: [Window]? = [], looks = 0, beats = 0, film: [[Any]] = []
    var singles: [(at: Double, here: () -> Void)] = [], takes: Double? = 0.05
    func rounded(_ value: Double) -> Double { (value * 1000).rounded() / 1000 }
    let judge = Judge(Box(left: 0, top: 0, width: size[0], height: size[1]), { now }) {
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
                judge.runs(Dictionary(uniqueKeysWithValues: running.enumerated().map {
                    (pid_t($0.offset), $0.element)
                }))
            }
            if let seen = step["windows"] { windows = (seen as? [[String: Any]])?.map(Window.init) }
            if let single = step["single"] { takes = single as? Double }
            if let taken = step["picture"] as? Double { made.arrived(taken, taken) }
        } else if picture == now {
            singles.removeFirst().here()
        } else {
            beats += 1
            _ = judge.beat()
            made.beat()
        }
    }
    now = until
    let told = judge.told(now).mapValues { ($0 as? Double).map(rounded) ?? $0 }
    return ["film": film, "looks": looks, "now": told]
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
