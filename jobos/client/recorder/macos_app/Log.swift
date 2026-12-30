// The log of the windows: which application was in front on this Mac, from when on, and what stood
// in the title of its window.
//
// jobos/client/front_log.py writes the same log on the other systems. It says what a file holds,
// when a window gets a line and when a file ends, and the cases of tests/front_log_cases.json hold
// the two together: `JobOS judge FILE` plays them. This program lasts for as long as the recording
// goes on, so one log begins file after file here.
//
// While nothing of the list runs, `Judge` looks at the windows once a second and not ten times. So
// the moment at which a window came is right to a second.

import Foundation

/// What is in front, or `leftOut` while something is left out.
struct Shown: Equatable {
    var app: String?        // as macOS calls the application
    var name: String?
    var title: String?      // of its window, nil where the titles are not kept

    static let leftOut = Shown()

    func isOfOneApplication(with other: Shown) -> Bool { app == other.app && name == other.name }

    /// What the log keeps of it. Where macOS does not say which application it is, it can be one
    /// that is left out, so the title is not kept.
    var kept: Shown {
        guard let app = app.map({ Shown.words($0, 300) }) else { return self }
        let name = Shown.words(self.name ?? "", 300)
        return Shown(app: app, name: name.isEmpty ? app : name,
                     title: app.isEmpty ? nil : title.map { Shown.words($0, 4000) })
    }

    /// A text without what has no width, with a blank in the place of each line feed, and with no
    /// more than `longest` characters. Of a title those are as many as the server reads. The server
    /// shortens one after it has taken out what is secret, because nobody can tell half a key.
    private static func words(_ text: String, _ longest: Int) -> String {
        var words = String.UnicodeScalarView(), count = 0
        for one in text.unicodeScalars where count < longest {
            switch one.properties.generalCategory {
            case .spaceSeparator, .lineSeparator, .paragraphSeparator:
                words.append(" ")
            case .control where "\t\n\u{0B}\u{0C}\r\u{85}".unicodeScalars.contains(one):
                words.append(" ")
            case .control, .format, .surrogate:
                continue
            default:
                words.append(one)
            }
            count += 1
        }
        return String(words)
    }
}

/// The files of the log. `look` and `lost` take what each look found and wait for no disk. `write`
/// brings the files up to date, and is called on one queue.
final class WindowLog {
    static let standsSeconds = 1.0      // how long a window is in front before it counts
    static let titleSeconds = 3.0       // the same of another title in the window that is there
    static let frontSeconds = 60.0      // how long the last one counts while none is in front
    static let lateSeconds = 5.0        // the longest time between two looks that the log bridges
    static let fileBytes: UInt64 = 64 * 1024    // the size at which a file is full
    /// Two looks that are a second apart are so only to some milliseconds.
    static let inexact = 0.05

    private final class File {
        var first: Double, last: Double         // the first line's moment and the last look's
        let until: Double                       // from when on nothing more goes into it
        var lines: [(at: Double, said: Shown)] = []     // those that are not in the file yet
        var path: String?                       // nil until it is made
        var size: UInt64 = 0                    // of all lines that are in it

        init(_ first: Double) {
            (self.first, last) = (first, first)
            // One period of the recordings, and the ten seconds that one can be longer.
            until = ((first / 300).rounded(.down) + 1) * 300 + 10
        }
    }

    private let directory: String, wall: () -> Double
    private let lock = NSLock()             // around everything below
    private var unfinished: [File] = []     // the files of which something is still to be written
    private var file: File?                 // the last of them, while it goes on
    private var last = -Double.infinity     // the moment of the last look
    private var shown: Shown?               // what is in front, or was so last
    private var shownAt = -Double.infinity  // when it was seen there last
    private var said: Shown?                // what the last line says
    private var coming: Shown?              // what is in front and in no line yet
    private var since = 0.0                 // and since when

    /// `wall` is the clock of the lines, in seconds since 1970.
    init(_ directory: String, _ wall: @escaping () -> Double = { Date().timeIntervalSince1970 }) {
        (self.directory, self.wall) = (directory, wall)
    }

    // MARK: what a look found

    /// What is in front at this moment, nil while no window is. The answer says whether there is a
    /// line to write.
    func look(_ found: Shown?) -> Bool {
        lock.withLock {
            let at = wall()
            if at < last || at - last > WindowLog.lateSeconds { end() }     // it can be set back
            last = at
            if let found {
                (shown, shownAt) = (found.kept, at)
            } else if at - shownAt > WindowLog.frontSeconds {
                end()
            }
            var isNew = false
            if let said, file.map({ at >= $0.until }) ?? true {
                file = nil
                line(at, said)
                isNew = true
            }
            if let shown, counts(shown, at) {
                (said, coming) = (shown, nil)
                line(since, shown)
                isNew = true
            }
            file?.last = at
            return isNew
        }
    }

    /// Nobody can tell what is in front. The log says nothing of this time.
    func lost() { lock.withLock { end() } }

    /// Whether what is in front has stood for long enough to get a line.
    private func counts(_ shown: Shown, _ at: Double) -> Bool {
        if shown == said {
            coming = nil
            return false
        }
        // Where the title alone is another one, it has to stand itself. An application that has
        // just come counts from when it came, whatever its title is meanwhile.
        let titleAlone = said.map(shown.isOfOneApplication) ?? false
        let stands = coming.map { titleAlone ? $0 == shown : $0.isOfOneApplication(with: shown) }
        coming = shown
        if stands != true { since = at }
        return shown == .leftOut || at - since + WindowLog.inexact
            >= (titleAlone ? WindowLog.titleSeconds : WindowLog.standsSeconds)
    }

    private func line(_ at: Double, _ said: Shown) {
        let open = file ?? File(at)
        if file == nil {
            file = open
            unfinished.append(open)
        }
        open.lines.append((at, said))
    }

    /// No window that was in front until now is known to be so any longer.
    private func end() { (file, shown, said, coming) = (nil, nil, nil, nil) }

    // MARK: the files

    /// Bring the files up to date: the lines that came since the last time, and the moment of the
    /// last look as the time of the file. What the disk does not take is written the next time.
    func write() {
        while let (one, lines, last, goesOn) = lock.withLock({
            unfinished.first.map { ($0, $0.lines, $0.last, $0 === file) }
        }) {
            guard let there = put(one, lines, last) else { return }
            let isDone: Bool = lock.withLock {
                one.lines.removeFirst(lines.count)
                if !goesOn { unfinished.removeAll { $0 === one } }
                if one !== file { return false }
                if there && one.size < WindowLog.fileBytes { return true }
                file = nil          // the next look begins another one
                return false
            }
            if isDone { return }
        }
    }

    /// Write these lines to the end of a file: false where it is there no more, and nil where the
    /// disk does not take them. A deletion takes the log of its stretch away, and what was in front
    /// then does not come back with the next line.
    private func put(_ file: File, _ lines: [(at: Double, said: Shown)], _ last: Double) -> Bool? {
        guard let path = file.path ?? create(file) else { return nil }
        let out = open(path, O_WRONLY)
        if out < 0 { return errno == ENOENT ? false : nil }
        defer { close(out) }
        let data = lines.reduce(into: Data()) { $0 += text(max($1.at, file.first), $1.said) }
        // Over a line of which a full disk took a part.
        let taken = data.withUnsafeBytes { pwrite(out, $0.baseAddress, $0.count, off_t(file.size)) }
        if taken != data.count { return nil }
        file.size += UInt64(data.count)
        let whole = last.rounded(.down)
        let time = timespec(tv_sec: Int(whole), tv_nsec: Int((last - whole) * 1e9))
        futimens(out, [time, time])
        return true
    }

    /// Make the file, readable by its owner alone. Two streams can begin one in the same second,
    /// where one takes over from the other. The later one gets the next name.
    private func create(_ file: File) -> String? {
        while true {
            var second = time_t(file.first), parts = tm()
            gmtime_r(&second, &parts)
            let path = directory + String(
                format: "/w-%04d%02d%02dT%02d%02d%02d.jsonl",
                parts.tm_year + 1900, parts.tm_mon + 1, parts.tm_mday,
                parts.tm_hour, parts.tm_min, parts.tm_sec)
            let made = open(path, O_WRONLY | O_CREAT | O_EXCL, 0o600)
            if made >= 0 {
                close(made)
                file.path = path
                return path
            }
            if errno != EEXIST { return nil }
            file.first = file.first.rounded(.down) + 1
        }
    }

    /// A line as it is written, with an escape for each character outside of ASCII, as in a
    /// request. So a file is no larger in the request that takes it to the server.
    private func text(_ at: Double, _ said: Shown) -> Data {
        var fields: [String: Any] = ["at": (at * 10).rounded() / 10]
        if said == .leftOut {
            fields["left_out"] = true
        } else {
            fields["app"] = said.app
            fields["name"] = said.name
            fields["title"] = said.title    // no key where it is nil
        }
        let line = try! JSONSerialization.data(withJSONObject: fields, options: .sortedKeys)
        return Data(String(decoding: line, as: UTF8.self).utf16.map {
            $0 < 0x80 ? String(UnicodeScalar(UInt8($0))) : String(format: "\\u%04x", Int($0))
        }.joined().utf8) + [0x0A]
    }
}

// MARK: - for the tests

/// Write the log of a case into its directory `log`. Each of its `looks` has the moment, and behind
/// it the application, its name and the title, or three times null where something is left out. It
/// is the moment alone while no window is in front, and empty where nobody can tell.
func logged(_ one: [String: Any]) -> [String: Any] {
    var now = 0.0
    let log = WindowLog(one["log"] as? String ?? "") { now }
    for look in one["looks"] as? [[Any]] ?? [] {
        if let at = look.first as? Double {
            let words = look.dropFirst().map { $0 as? String }
            now = at
            _ = log.look(words.count < 3 ? nil : Shown(app: words[0], name: words[1],
                                                       title: words[2]))
        } else {
            log.lost()
        }
        log.write()
    }
    return [:]
}
