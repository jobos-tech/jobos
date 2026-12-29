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

import AppKit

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

// MARK: - for the tests

/// Print the answers to the cases in `file`, a JSON list, as one JSON list. Asks nothing of macOS.
func judge(_ file: String) {
    guard let data = FileManager.default.contents(atPath: file),
          let cases = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]]
    else { fail("\(file) holds no cases") }
    printJSON(cases.map(judged))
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
