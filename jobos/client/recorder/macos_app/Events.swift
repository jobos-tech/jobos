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
// one it is, and its title where the place does not (`kinds`).

import AppKit

/// A window as its browser tells it. The place is in points, as in `There`.
struct Told {
    let isPrivate: Bool, box: Box, title: String
}

/// A window of a process in macOS's list, on the screen or not.
struct There {
    let number: CGWindowID, box: Box, title: String
}

/// What the windows `open` of a browser are by its answer. `told` has all of its windows, and
/// `there` those of its process that macOS had in its list after that. `known` says what a window
/// was known for before.
///
/// A window is found in the list by its place. By its title it is where the place can be that of
/// another, and where it is at none that the browser tells: Stage Manager lists those at the side
/// of the screen with the place of their small picture, and the browser tells where they are on the
/// stage.
///
/// Between the answer and the list a window can be moved, and a page can get another title, also
/// the one that another window had. So of several at one place the titles say which is which only
/// where the list has each that the browser tells there, and just as often. **Where more windows
/// stand at a place than the browser told there, none of them is taken for anything:** one has
/// come from elsewhere. An ordinary one that is taken for a private one would stand for that one
/// from then on, and what is left for the private one is the entry of an ordinary window. None is
/// taken for an ordinary one while a private one of the answer can be `lost`, and for nothing while
/// its title is that of a window of the other kind elsewhere. The browser is asked again a moment
/// later.
///
/// `nothingYet` stands for one that the browser does not count among its windows, as a sheet or a
/// message. That is known only where none is lost and none has its title. A window that is not
/// known is not in what this returns. With the kinds that it finds as `known` it can find more.
func kinds(_ open: Set<CGWindowID>, _ told: [Told], _ there: [There],
           _ known: (CGWindowID) -> Said?) -> [CGWindowID: Said] {
    /// Both round to whole points, and not always to the same one.
    func same(_ one: Box, _ other: Box) -> Bool {
        abs(one.left - other.left) < 2 && abs(one.top - other.top) < 2
            && abs(one.left + one.width - other.left - other.width) < 2
            && abs(one.top + one.height - other.top - other.height) < 2
    }
    let new = there.filter { known($0.number) == nil }
    // Those that are known stand for themselves, and what is left is of the others.
    var rest = told, away: [There] = []
    func listed(_ place: Box) -> [There] { new.filter { same($0.box, place) } }
    /// Whether the list has fewer windows at this place than the browser tells.
    func isLost(_ one: Told) -> Bool {
        listed(one.box).count < rest.filter { same($0.box, one.box) }.count
    }
    /// Whether it has fewer of this title there.
    func isAway(_ one: Told) -> Bool {
        listed(one.box).filter { $0.title == one.title }.count
            < rest.filter { same($0.box, one.box) && $0.title == one.title }.count
    }
    for one in there where known(one.number) != nil {
        let isPrivate = known(one.number) == .itIsPrivate
        let places = rest.indices.filter {
            rest[$0].isPrivate == isPrivate && same(rest[$0].box, one.box)
        }
        if let place = places.first(where: { rest[$0].title == one.title }) ?? places.first {
            rest.remove(at: place)
        } else { away.append(one) }
    }
    for one in away {
        let isPrivate = known(one.number) == .itIsPrivate
        if let place = rest.firstIndex(where: {
            $0.isPrivate == isPrivate && $0.title == one.title && isAway($0)
        }) { rest.remove(at: place) }
    }
    let isAnyLost = rest.contains(where: isLost)
    let isPrivateLost = rest.contains { $0.isPrivate && isLost($0) }
    // The titles of those that are at none of these places, as at the side of the screen.
    let aside = Set(new.filter { one in !rest.contains { same($0.box, one.box) } }.map(\.title))
    var found: [CGWindowID: Said] = [:]
    for one in new where open.contains(one.number) {
        let there = listed(one.box), named = rest.filter { $0.title == one.title }
        let here = rest.filter {
            same($0.box, one.box) && !(aside.contains($0.title) && isAway($0))
        }
        if here.isEmpty && named.isEmpty && !isAnyLost { found[one.number] = .nothingYet }
        guard here.isEmpty || there.count <= here.count else { continue }
        let hereNamed = here.filter { $0.title == one.title }
        let isByPlace = Set(here.map(\.isPrivate)).count == 1
        let agree = here.allSatisfy { one in
            there.filter { $0.title == one.title }.count
                == here.filter { $0.title == one.title }.count
        }
        let fits = here.isEmpty ? named.filter(isAway) : isByPlace ? here : agree ? hereNamed : []
        guard Set(fits.map(\.isPrivate)).count == 1, let isPrivate = fits.first?.isPrivate,
              !hereNamed.isEmpty || !named.contains(where: { $0.isPrivate != isPrivate })
        else { continue }
        if isPrivate || !isPrivateLost { found[one.number] = isPrivate ? .itIsPrivate : .ordinary }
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
enum Property: String {
    case mode = "mode"
    case place = "pbnd"
    case title = "pnam"
}

private func code(_ four: String) -> OSType {
    four.unicodeScalars.reduce(0) { $0 << 8 | $1.value }
}

/// The answer of a process to the question for one property of its private windows, or of all the
/// others, one after the other from the front one on. Nil where it gives none in time. Whatever the
/// browser does not call `normal` is private.
private func answer(_ process: pid_t, _ property: Property,
                    ofPrivate: Bool) -> [NSAppleEventDescriptor]? {
    func word(_ four: String) -> NSAppleEventDescriptor { .init(enumCode: code(four)) }
    func record(_ kind: String,
                _ parts: [String: NSAppleEventDescriptor?]) -> NSAppleEventDescriptor? {
        let one = NSAppleEventDescriptor.record()
        for (name, part) in parts {
            guard let part else { return nil }
            one.setDescriptor(part, forKeyword: code(name))
        }
        return one.coerce(toDescriptorType: code(kind))
    }
    /// A part of `whole`, in the form in which Apple Events name one.
    func part(_ kind: String, _ form: String, _ which: NSAppleEventDescriptor?,
              of whole: NSAppleEventDescriptor?) -> NSAppleEventDescriptor? {
        record("obj ", ["want": .init(typeCode: code(kind)), "form": word(form), "seld": which,
                        "from": whole])
    }
    func named(_ property: Property,
               of whole: NSAppleEventDescriptor?) -> NSAppleEventDescriptor? {
        part("prop", "prop", .init(typeCode: code(property.rawValue)), of: whole)
    }
    // The windows for which it holds that their mode is this word, or that it is not.
    let each = NSAppleEventDescriptor(descriptorType: code("exmn"), bytes: nil, length: 0)
    let isOrdinary = record("cmpd", ["relo": word("=   "), "obj1": named(.mode, of: each),
                                     "obj2": .init(string: "normal")])
    let one = NSAppleEventDescriptor.list()
    if let isOrdinary { one.insert(isOrdinary, at: 1) }
    let those = ofPrivate ? record("logi", ["logc": word("NOT "), "term": one]) : isOrdinary
    guard let wanted = named(property, of: part("cwin", "test", those, of: .null()))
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

/// All windows of a browser, by its answers to four questions: for the places and the titles of
/// its private windows, and for those of the others.
///
/// **One question is about windows of one kind.** A browser tells its windows from the front one
/// on, and while one opens that order changes and changes back. Asked for the modes, the places and
/// the titles of all windows, Chrome has told a private one with the title of an ordinary one. Here
/// a window has at the most the title of another one of its own kind.
func everyWindow(_ ask: (_ what: Property, _ ofPrivate: Bool) -> [NSAppleEventDescriptor]?)
        -> [Told]? {
    var told: [Told] = []
    for isPrivate in [true, false] {
        guard let places = ask(.place, isPrivate), let titles = ask(.title, isPrivate),
              places.count == titles.count else { return nil }
        for (place, title) in zip(places, titles) {
            guard let place = box(place) else { return nil }
            told.append(Told(isPrivate: isPrivate, box: place, title: title.stringValue ?? ""))
        }
    }
    return told
}

/// The windows of a browser as it tells them, with those of its process in macOS's list after that.
func tells(_ process: pid_t, asks: Bool) -> Answer {
    switch permission(process, asks: asks) {
    case .allowed: break
    case .refused: return .refused
    case .open, .gone: return .gone
    }
    guard let told = everyWindow({ answer(process, $0, ofPrivate: $1) }),
          let there = listed(process) else { return .nothing }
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
            var found: [CGWindowID: Said] = [:]
            for _ in 0..<3 {
                found.merge(kinds(open, told, there) {
                    found[$0] == .nothingYet ? nil : found[$0]
                }) { $1 }
            }
            for one in open {
                marks[one] = found[one].map { $0 == .itIsPrivate ? "private" : "ordinary" }
                    ?? "perhaps private"
            }
        default: for one in open { marks[one] = "perhaps private" }
        }
    }
    return marks
}

// MARK: - for the tests

/// The windows that the browser of a case has by its answers. `orders` has its windows as they are
/// when each question comes.
func answered(_ one: [String: Any]) -> [String: Any] {
    var orders = one["orders"] as? [[[Any]]] ?? []
    let told = everyWindow { what, ofPrivate in
        guard !orders.isEmpty else { return nil }
        return orders.removeFirst().filter { ($0[0] as? String != "normal") == ofPrivate }.map {
            let box = $0[1] as! [Int]
            var edges = [box[1], box[0], box[1] + box[3], box[0] + box[2]].map(Int16.init)
            return what == .title ? NSAppleEventDescriptor(string: $0[2] as! String)
                : NSAppleEventDescriptor(descriptorType: typeQDRectangle, bytes: &edges, length: 8)!
        }
    }
    return ["windows": told.map {
        $0.map { one -> [Any] in
            [one.isPrivate ? "private" : "ordinary",
             [one.box.left, one.box.top, one.box.width, one.box.height], one.title]
        }
    } as Any? ?? NSNull()]
}
