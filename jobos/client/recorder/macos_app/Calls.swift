// Which processes use the sound of this Mac, as Core Audio tells it. By that the recorder knows when a
// call is over (calls.py). Which program a process belongs to is for the recorder to say
// (calls_macos.py). Here is what macOS answers and nothing more, and it takes no permission.

import CoreAudio
import Foundation

/// The first byte of a packet that says who uses the sound, in the place of a side. It is `USERS` in
/// macos.py.
let usersTag: UInt8 = 2

/// A number that Core Audio has for one of its objects, nil where it has none.
private func number(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32? {
    var address = AudioObjectPropertyAddress(mSelector: selector,
                                             mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
    var found: UInt32 = 0
    var size = UInt32(MemoryLayout<UInt32>.size)
    guard AudioObjectGetPropertyData(object, &address, 0, nil, &size, &found) == noErr else { return nil }
    return found
}

/// The processes that listen to a microphone or play at this moment, each with its number and the
/// path of its file. nil where macOS does not tell.
func soundUsers() -> [[String: Any]]? {
    var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyProcessObjectList,
                                             mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
    let system = AudioObjectID(kAudioObjectSystemObject)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr else { return nil }
    // One that goes before the list is read leaves a zero at its end, which is no object.
    var objects = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &objects) == noErr else { return nil }
    var users: [[String: Any]] = []
    for one in objects {
        let listens = number(one, kAudioProcessPropertyIsRunningInput) ?? 0
        let plays = number(one, kAudioProcessPropertyIsRunningOutput) ?? 0
        guard listens != 0 || plays != 0, let process = number(one, kAudioProcessPropertyPID) else { continue }
        var path = [UInt8](repeating: 0, count: 4 * Int(MAXPATHLEN))
        let length = proc_pidpath(pid_t(bitPattern: process), &path, UInt32(path.count))
        guard length > 0 else { continue }
        users.append(["listens": listens != 0, "plays": plays != 0, "process": Int(process),
                      "path": String(decoding: path.prefix(Int(length)), as: UTF8.self)])
    }
    return users
}

/// Write who uses the sound as a packet: the tag, the number of 16-bit units as 32 bits,
/// little-endian, then that many of JSON.
func emitSoundUsers() {
    guard let users = soundUsers(), var text = try? JSONSerialization.data(withJSONObject: users) else { return }
    if text.count % 2 != 0 { text.append(0x20) }
    var packet = [usersTag]
    withUnsafeBytes(of: UInt32(text.count / 2).littleEndian) { packet.append(contentsOf: $0) }
    packet.append(contentsOf: text)
    emit(packet, packet.count)
}
