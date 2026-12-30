// What Chrome, Edge and Brave answer to an Apple Event: which of their windows are private ones.
//
// They tell it to every program that macOS lets ask them. macOS has the person decide that, once
// for each browser, in a window of its own that has a sentence of JobOS's in it
// (`NSAppleEventsUsageDescription` in Info.plist). It shows that window only where `permission` is
// called with `asks`: for the recording, and by `JobOS browsers front DIRECTORY ask`. Both ask
// about the browsers that the list has under `events`, and it has them once the person has said yes
// to JobOS's own question.
//
// With that permission a program can have the browser do whatever a script can. **All that JobOS
// does with it is in this file:** it asks for the mode, the place and the title of the windows. It
// asks for nothing else and has the browser do nothing (tests/test_events_mac.py reads the sources
// for that). An event goes to a process and never to the name of an application, so it starts none.
//
// The browser does not know the number that a window has in macOS's list. So its place says which
// one it is, and its title where two windows have the same place (`kinds`).

import AppKit

/// A window as its browser tells it. The place is in points, as in `There`.
struct Told {
    let isPrivate: Bool, box: Box, title: String

    /// `mode` is the browser's word. Whatever is not the one for an ordinary window is private.
    init(_ mode: String, _ box: Box, _ title: String) {
        (isPrivate, self.box, self.title) = (mode != "normal", box, title)
    }
}

/// A window of a process in macOS's list, on the screen or not.
struct There {
    let number: CGWindowID, box: Box, title: String
}

/// What the windows `open` of a browser are by its answer. `told` has all of its windows, and
/// `there` those of its process that macOS had in its list after that. `known` says what a window
/// was known for before.
///
/// `nothingYet` stands for one that the browser does not count among its windows, as a sheet or a
/// message. That is known only where each window of the answer is found in the list: one that is
/// being moved is at another place there. A window that is not known is not in the answer.
func kinds(_ open: Set<CGWindowID>, _ told: [Told], _ there: [There],
           _ known: (CGWindowID) -> Said?) -> [CGWindowID: Said] {
    /// Both round to whole points, and not always to the same one.
    func same(_ one: Box, _ other: Box) -> Bool {
        abs(one.left - other.left) < 2 && abs(one.top - other.top) < 2
            && abs(one.left + one.width - other.left - other.width) < 2
            && abs(one.top + one.height - other.top - other.height) < 2
    }
    var rest = told
    // Those that are known stand for themselves, and what is left is of the others.
    for one in there {
        guard let what = known(one.number) else { continue }
        let places = rest.indices.filter {
            rest[$0].isPrivate == (what == .itIsPrivate) && same(rest[$0].box, one.box)
        }
        if let place = places.first(where: { rest[$0].title == one.title }) ?? places.first {
            rest.remove(at: place)
        }
    }
    let new = there.filter { known($0.number) == nil }
    let isEachFound = rest.allSatisfy { one in new.contains { same($0.box, one.box) } }
    var found: [CGWindowID: Said] = [:]
    for one in new where open.contains(one.number) {
        let here = rest.filter { same($0.box, one.box) }
        if here.isEmpty && isEachFound { found[one.number] = .nothingYet }
        let isOneKind = Set(here.map(\.isPrivate)).count == 1
        let fits = isOneKind ? here : here.filter { $0.title == one.title }
        if Set(fits.map(\.isPrivate)).count == 1 {
            found[one.number] = fits[0].isPrivate ? .itIsPrivate : .ordinary
        }
    }
    return found
}

// MARK: - what is asked of macOS and of the browser

/// How long a browser has for the answer to one event.
let eventSeconds = 0.5

/// What macOS says to the question whether this program may ask a browser. `open` is one about
/// which it has not asked the person yet, and `gone` one that does not run.
enum Permission: String { case allowed, refused, open, gone }

/// Whether macOS lets this program ask the browser that this process is. With `asks` macOS puts
/// the question to the person where it has not yet, and this returns once they have answered. While
/// macOS asks about the same browser for another program, this waits too, also without `asks`.
func permission(_ process: pid_t, asks: Bool) -> Permission {
    let browser = NSAppleEventDescriptor(processIdentifier: process)
    switch Int(AEDeterminePermissionToAutomateTarget(browser.aeDesc, typeWildCard, typeWildCard,
                                                     asks)) {
    case Int(noErr): return .allowed
    case errAEEventNotPermitted: return .refused
    case errAEEventWouldRequireUserConsent: return .open
    default: return .gone
    }
}

/// What is asked for, by the code that the dictionaries of these browsers have for it.
private enum Property: String {
    case mode = "mode"
    case place = "pbnd"
    case title = "pnam"
}

private func code(_ four: String) -> OSType {
    four.unicodeScalars.reduce(0) { $0 << 8 | $1.value }
}

/// The answer of a process to the question for one property of all its windows, one after the other
/// from the front one on. Nil where it gives none in time.
private func answer(_ process: pid_t, _ property: Property) -> [NSAppleEventDescriptor]? {
    /// A part of `whole`, in the form in which Apple Events name one.
    func part(_ kind: String, _ form: String, _ which: NSAppleEventDescriptor,
              of whole: NSAppleEventDescriptor) -> NSAppleEventDescriptor? {
        let one = NSAppleEventDescriptor.record()
        one.setDescriptor(NSAppleEventDescriptor(typeCode: code(kind)), forKeyword: code("want"))
        one.setDescriptor(NSAppleEventDescriptor(enumCode: code(form)), forKeyword: code("form"))
        one.setDescriptor(which, forKeyword: code("seld"))
        one.setDescriptor(whole, forKeyword: code("from"))
        return one.coerce(toDescriptorType: code("obj "))
    }
    var every = code("all ")
    guard let all = NSAppleEventDescriptor(descriptorType: code("abso"), bytes: &every, length: 4),
          let windows = part("cwin", "indx", all, of: .null()),
          let wanted = part("prop", "prop",
                            NSAppleEventDescriptor(typeCode: code(property.rawValue)), of: windows)
    else { return nil }
    let event = NSAppleEventDescriptor(
        eventClass: code("core"), eventID: code("getd"),
        targetDescriptor: NSAppleEventDescriptor(processIdentifier: process),
        returnID: AEReturnID(kAutoGenerateReturnID),
        transactionID: AETransactionID(kAnyTransactionID))
    event.setParam(wanted, forKeyword: code("----"))
    let reply = try? event.sendEvent(options: [.waitForReply, .neverInteract],
                                     timeout: eventSeconds)
    guard let all = reply?.paramDescriptor(forKeyword: code("----")),
          all.descriptorType == typeAEList else { return nil }
    return (0..<all.numberOfItems).compactMap { all.atIndex($0 + 1) }
}

/// The windows of a browser as it tells them, with those of its process in macOS's list after that.
///
/// The browser is asked for its windows one property after the other, and one can open or close
/// meanwhile, or come to the front. So the first question is asked again at the end, and an answer
/// counts only where both agree.
func tells(_ process: pid_t, asks: Bool) -> Answer {
    switch permission(process, asks: asks) {
    case .allowed: break
    case .refused: return .refused
    case .open, .gone: return .gone
    }
    guard let modes = answer(process, .mode)?.map(\.stringValue),
          let places = answer(process, .place)?.map(box), let titles = answer(process, .title),
          let again = answer(process, .mode)?.map(\.stringValue), modes == again,
          places.count == modes.count, titles.count == modes.count else { return .nothing }
    var told: [Told] = []
    for (number, mode) in modes.enumerated() {
        guard let place = places[number] else { return .nothing }
        told.append(Told(mode ?? "", place, titles[number].stringValue ?? ""))
    }
    guard let there = listed(process) else { return .nothing }
    return .windows(told, there: there)
}

/// A place as the browser tells it: four numbers of 16 bits, for the top, the left, the bottom and
/// the right edge.
private func box(_ one: NSAppleEventDescriptor) -> Box? {
    guard let data = one.coerce(toDescriptorType: typeQDRectangle)?.data, data.count == 8
    else { return nil }
    let edges = data.withUnsafeBytes { Array($0.bindMemory(to: Int16.self)).map(Int.init) }
    return Box(left: edges[1], top: edges[0], width: edges[3] - edges[1],
               height: edges[2] - edges[0])
}

/// The windows that macOS has in its list for a process, on the screen or not.
private func listed(_ process: pid_t) -> [There]? {
    guard let found = CGWindowListCopyWindowInfo(.optionAll, kCGNullWindowID) as? [[String: Any]]
    else { return nil }
    let screen = Screen(pixels: Box(left: 0, top: 0, width: 0, height: 0), scale: 1)
    return found.compactMap { one in
        guard one[kCGWindowOwnerPID as String] as? pid_t == process,
              let number = one[kCGWindowNumber as String] as? CGWindowID,
              let place = (one[kCGWindowBounds as String] as? NSDictionary)
                  .flatMap({ CGRect(dictionaryRepresentation: $0) }).flatMap(screen.box)
        else { return nil }
        return There(number: number, box: place,
                     title: one[kCGWindowName as String] as? String ?? "")
    }
}

// MARK: - for a command

/// What `what` returns, or nil where it takes longer than a command can wait for it: a browser can
/// hang, and macOS can be waiting for a person.
private func soon<Found>(_ what: @escaping () -> Found) -> Found? {
    let done = DispatchSemaphore(value: 0)
    var found: Found?
    DispatchQueue.global(qos: .userInitiated).async {
        found = what()
        done.signal()
    }
    return done.wait(timeout: .now() + 3) == .success ? found : nil
}

/// What macOS says of each browser that the list in `directory` has, as `Browsers.states` has it.
/// Of one that does not run it is what the recorder heard last. With `asks` macOS asks the person
/// about those that run, one after the other, and this returns once they have answered.
func browsers(_ directory: String, asks: Bool) -> [String: String] {
    let files = FrontFiles(directory), last = files.states()
    guard let list = files.list()?.hearing(hearsTitles()) else { return [:] }
    var states: [String: String] = [:]
    for app in list.unheard { states[app] = Permission.refused.rawValue }
    for app in list.asked.keys { states[app] = Permission.allowed.rawValue }
    for app in list.events.sorted() {
        states[app] = last[app] ?? Permission.gone.rawValue
        for one in NSWorkspace.shared.runningApplications
            where one.bundleIdentifier?.lowercased() == app {
            let process = one.processIdentifier
            let said = asks ? permission(process, asks: true)
                : soon { permission(process, asks: false) } ?? .open
            states[app] = said.rawValue
        }
    }
    return states
}

/// What the browsers of the list say of these windows, by their numbers, for a command that shows
/// how it is at this moment: "private", "ordinary", or "perhaps private" of one that is not known.
func marks(_ windows: [Window], _ events: Set<String>) -> [CGWindowID: String] {
    var marks: [CGWindowID: String] = [:]
    let theirs = windows.filter { events.contains($0.app.lowercased()) && !$0.title.isEmpty }
    for (process, windows) in Dictionary(grouping: theirs, by: \.process) {
        let open = Set(windows.map(\.number))
        switch soon({ tells(process, asks: false) }) {
        case .refused: continue
        case .windows(let told, let there):
            let found = kinds(open, told, there) { _ in nil }
            for one in open {
                marks[one] = found[one].map { $0 == .itIsPrivate ? "private" : "ordinary" }
                    ?? "perhaps private"
            }
        default: for one in open { marks[one] = "perhaps private" }
        }
    }
    return marks
}
