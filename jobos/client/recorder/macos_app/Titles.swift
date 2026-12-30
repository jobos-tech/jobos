// What the windows of Safari say to a screen reader: whether they are private ones.
//
// The list of windows that macOS gives has a title for each, which says nothing of that. Safari
// says it in the title that a screen reader hears, and no other way is known. macOS hands that one
// to a program only where the person has allowed what macOS calls Accessibility, Device Control and
// Data Access or System & App Protection Override, by its version.
//
// That permission reaches far beyond titles. **All that JobOS does with it is in this file:** it
// asks the browsers that the list has under `asked`, which is Safari alone, for their windows, and
// each of those for its number and for its title. It calls no other function of that kind, asks for
// no other attribute and asks no other program (tests/test_titles_mac.py reads the sources for
// that). macOS asks the person only where a command has this program do it (`JobOS titles`), and
// nobody looks whether it is allowed before they have said yes to the question that comes before
// that.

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

// MARK: - what is asked of macOS

/// How long Safari has for one answer, before it is asked again.
let answerSeconds: Float = 1

/// The function by which macOS tells the number that a window has in its list. It is not a public
/// one, so a macOS can come without it. Nil there, and no browser is asked then.
private let windowNumber = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "_AXUIElementGetWindow")
    .map { unsafeBitCast($0, to: (@convention(c) (AXUIElement, UnsafeMutablePointer<CGWindowID>)
                                  -> AXError).self) }

/// Whether this macOS has what it takes to hear them, with the permission or without.
var canHearTitles: Bool { windowNumber != nil }

/// The word by which macOS is asked for the permission for certain applications. It has one from
/// 27.3 on, where the person can allow it for these alone. Nil before that.
private let forApplications = dlsym(UnsafeMutableRawPointer(bitPattern: -2),
                                    "kAXTrustedCheckOptionTargetBundleIdentifier")
    .map { $0.assumingMemoryBound(to: Unmanaged<CFString>.self).pointee.takeUnretainedValue() }

/// Whether macOS lets this program hear what the windows of Safari say to a screen reader.
///
/// macOS 27.3 answers yes to the question without a name as soon as this program may hear one
/// application, whichever that is. So Safari is named there.
///
/// macOS 27.2 puts a program that looks here on the page of the permission in System Settings,
/// switched off, and a program that a terminal has started puts the terminal there. So nobody looks
/// before the person has said yes to JobOS's own question (`List.hearing`).
func hearsTitles() -> Bool {
    guard windowNumber != nil else { return false }
    guard let forApplications else { return AXIsProcessTrusted() }
    return AXIsProcessTrustedWithOptions([forApplications: ["com.apple.Safari"]] as CFDictionary)
}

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

/// What a process says of these windows, and an empty title for one that it names and that has not
/// said it. An application does not name one on another space, nor a sheet of a window.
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
    var found: [CGWindowID: String] = [:], hangs = false
    for window in windows {
        var number: CGWindowID = 0
        guard windowNumber(window, &number) == .success, wanted.contains(number) else { continue }
        found[number] = ""
        if hangs { continue }                       // so it would with the next one
        let (title, error) = value(window, kAXTitleAttribute)
        hangs = error == .cannotComplete
        found[number] = title as? String ?? ""
    }
    return .titles(found)
}
