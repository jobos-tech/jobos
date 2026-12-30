// JobOS.app, the helper application of the recorder on macOS.
//
// macOS grants the screen and the microphone to an application. The recorder's capture module
// (jobos/client/recorder/macos.py) therefore starts this program for the pictures and the
// sound, and reads them from its standard output:
//
//   JobOS screen WIDTH HEIGHT FPS       each changed picture of the main screen, as raw NV12:
//                                       WIDTH x HEIGHT bytes of Y, then half as many of CbCr.
//                                       With `front DIRECTORY` behind them the applications of
//                                       the list in that directory are left out (Front.swift)
//   JobOS sound                         what the Mac plays and the microphone, as packets: one
//                                       byte for the side (0 played, 1 microphone), the number
//                                       of samples as 32 bits, little-endian, then that many
//                                       16-bit mono samples at 48 kHz. `front DIRECTORY` leaves
//                                       out what the applications of the list play. Every two
//                                       seconds a packet between them says who uses the sound: its
//                                       byte is 2, and it holds JSON (Calls.swift)
//   JobOS users                         the processes that listen to a microphone or play now, as
//                                       one line of JSON (Calls.swift)
//   JobOS state                         what macOS allows this application, as one line of JSON:
//                                       {"leaves_out":1,"microphone":"granted","screen":true}. The
//                                       microphone is "granted", "denied" or "unknown", and the
//                                       first says that this program knows the list of what is
//                                       left out
//   JobOS                               ask the person for what is missing, also with any word
//                                       that begins with a hyphen
//   JobOS agent PLIST                   whether macOS starts the launchd agent of the file PLIST
//                                       at login: "on", "off" when the person switched it off
//                                       under Login Items in System Settings, or "unknown"
//   JobOS run PROGRAM ARGUMENT...       run a program, and pass a request to stop on to it
//   JobOS face PROGRAM ARGUMENT...      the same with the program of JobOS's icon, which this one
//                                       shows (Face.swift). Without a program it ends well, by
//                                       which JobOS knows that this application has the word
//   JobOS windows                       the windows that are on the screen now, front to back, as
//                                       one line of JSON (`Window` in Front.swift)
//   JobOS judge FILE                    the answers to the cases in FILE, for the tests
//
// `run` is for starting the recorder itself. macOS holds the program that launchd started
// responsible for everything that program starts. When launchd starts this application with
// `run` and the recorder's command, the recorder and the `screen` and `sound` processes it
// starts all count as this application, and System Settings lists one "JobOS".
//
// `screen` and `sound` end with exit code 5 when the person stopped the stream in the menu bar,
// with 6 when macOS does not allow it, and with 1 when the stream fails for another reason.
// They end with 0 when the main screen or the default microphone is another one than at the
// start, and the capture module then starts them again. They also end when the program that
// started them is gone or no longer reads. Both kinds of end stop the stream first
// (`Capture.leave`).

import AVFoundation
import AppKit
import ScreenCaptureKit
import ServiceManagement

// The capture module reads these two exit codes: STOPPED and REFUSED in macos.py.
let stoppedByPerson: Int32 = 5
let notAllowed: Int32 = 6

/// How many seconds a program that is to end gives macOS to finish the start of its stream and to
/// stop it, which takes about a tenth of a second. After that time it ends all the same.
let stopSeconds = 10.0

/// Objects that have to live as long as the program does.
var kept: [Any] = []

/// What this program records, once it does.
var capture: Capture?

func say(_ text: String) {
    // Not by `write(_:)`, which ends the program with an exception when the reader is gone.
    try? FileHandle.standardError.write(contentsOf: Data((text + "\n").utf8))
}

func fail(_ text: String, _ code: Int32 = 1) -> Never {
    say(text)
    exit(code)
}

/// End because nobody needs this program any more. Runs on the main queue.
func leave() {
    guard let capture else { exit(0) }
    capture.leave()
}

/// Write all of it to standard output, or leave when the reader is gone.
func emit(_ start: UnsafeRawPointer, _ count: Int) {
    var at = start
    var left = count
    while left > 0 {
        let n = write(1, at, left)
        if n < 0 {
            if errno == EINTR { continue }
            return DispatchQueue.main.async(execute: leave)
        }
        at += n
        left -= n
    }
}

/// Leave when the process with this number ends, also when it was killed.
func endWith(_ process: pid_t) {
    let watch = DispatchSource.makeProcessSource(identifier: process, eventMask: .exit, queue: .main)
    watch.setEventHandler(handler: leave)
    watch.resume()
    kept.append(watch)
}

/// Leave when the program that started this one ends, also when that one was killed.
func endWithParent() {
    // A session of its own, so that this program ends by that word alone. An interrupt from the
    // terminal and launchd's end of a job reach the whole process group of the recorder, and would
    // end this program at once.
    setsid()
    let parent = getppid()
    endWith(parent)
    // It may have ended before the watch began.
    if getppid() != parent { exit(0) }
}

// MARK: - the screen and the sound

final class Capture: NSObject, SCStreamOutput, SCStreamDelegate {
    let queue = DispatchQueue(label: "tech.jobos.capture", qos: .userInitiated)
    let sides = [Side(0), Side(1)]
    // Read and changed on the main queue.
    var stream: SCStream?
    var filter: SCContentFilter?
    var started = false
    var leaving = false
    // Read and changed on `queue`.
    var quiet = false
    // Set before the start, where anything is left out (Front.swift): what knows the windows, and
    // what decides which pictures are written.
    var judge: Judge?
    var film: Film<CVPixelBuffer>?
    /// What macOS was asked for on the main queue and has not answered yet: a single picture, or
    /// another filter.
    let asked = DispatchGroup()
    // On the main queue, for `cut`: the applications that the filter leaves out, whether it is
    // being changed, when there was a reason for that last, and the next look at it.
    var cutOut: [pid_t: SCRunningApplication] = [:]
    var cutting = false
    var changedAt = 0.0
    var nextCut: DispatchWorkItem?

    /// Write nothing more, stop the stream by macOS's own call, and end the program when that has
    /// returned. A start that is under way is finished first.
    ///
    /// Where the program of a stream ends while macOS still starts it, macOS goes on with that
    /// stream for nobody until the person logs out (seen on macOS 27.2): the menu bar shows that
    /// the screen or the sound is recorded, and Stop Sharing does nothing there. The recorder can
    /// end a stream that soon after its start, because the person can stop the recording at any
    /// moment, also in the one in which the programs for the next files start.
    func leave() {
        if leaving { return }
        leaving = true
        judge?.leave()
        queue.async { self.quiet = true }
        if stream == nil { exit(0) }        // macOS was not asked for one yet
        DispatchQueue.global().asyncAfter(deadline: .now() + stopSeconds) { exit(0) }
        if started { stop() }
    }

    /// To be called on the main queue. A single picture or another filter that is under way is
    /// finished first, as the start of a stream is.
    func stop() {
        asked.notify(queue: .main) { self.stream?.stopCapture { _ in exit(0) } }
    }

    /// Start a stream of the main screen that delivers `outputs`.
    func start(_ configuration: SCStreamConfiguration, _ outputs: [SCStreamOutputType]) {
        signal(SIGPIPE, SIG_IGN)        // `emit` finds out that the reader is gone
        // An application of the list is to be named also while it has no window on the screen.
        SCShareableContent.getExcludingDesktopWindows(
            false, onScreenWindowsOnly: judge == nil) { content, error in
            guard let content else { self.refused(error) }
            guard let (filter, out, kept) = self.leavingOut(content) else {
                fail("The main screen cannot be recorded.")
            }
            self.judge?.cuts(Set(out.keys), keeping: kept, since: -.infinity)
            let stream = SCStream(filter: filter, configuration: configuration, delegate: self)
            do {
                for output in outputs {
                    try stream.addStreamOutput(self, type: output, sampleHandlerQueue: self.queue)
                }
            } catch { self.refused(error) }
            DispatchQueue.main.async {
                if self.leaving { exit(0) }
                self.stream = stream
                (self.filter, self.cutOut) = (filter, out)
                stream.startCapture { error in
                    if let error { self.refused(error) }
                    DispatchQueue.main.async {
                        self.started = true
                        if self.leaving { self.stop() }
                        self.cutAnew()  // what has started since then
                    }
                }
            }
        }
    }

    /// End the program with the exit code that says why there is no stream.
    func refused(_ error: Error?) -> Never {
        let code = (error as NSError?)?.code ?? 0
        let text = "\(error?.localizedDescription ?? "no reason given") (\(code))"
        switch code {
        case SCStreamError.userDeclined.rawValue: fail("macOS does not allow it: \(text)", notAllowed)
        case SCStreamError.userStopped.rawValue: fail("Stopped in the menu bar: \(text)", stoppedByPerson)
        default: fail("The stream ended: \(text)")
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) { refused(error) }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        if quiet { return }
        switch type {
        case .screen: picture(sample)
        case .audio: sides[0].take(sample)
        case .microphone: sides[1].take(sample)
        @unknown default: break
        }
    }

    /// Take one picture of the stream. A buffer whose status is not `complete`, as for a screen
    /// that did not change, is left out.
    func picture(_ sample: CMSampleBuffer) {
        guard let notes = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                as? [[SCStreamFrameInfo: Any]],
              let status = notes.first?[.status] as? Int, SCFrameStatus(rawValue: status) == .complete,
              let pixels = CMSampleBufferGetImageBuffer(sample) else { return }
        guard let film else { return write(pixels) }
        // The moment at which the screen showed it. One that does not say so counts as an old one.
        let shown = (notes.first?[.displayTime] as? UInt64).map(CMClockMakeHostTimeFromSystemUnits)
        film.arrived(pixels, shown?.seconds ?? -.infinity)
    }

    /// Write one picture, without the padding at the end of its rows.
    func write(_ pixels: CVPixelBuffer) {
        CVPixelBufferLockBaseAddress(pixels, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        for plane in 0..<CVPixelBufferGetPlaneCount(pixels) {
            guard let base = CVPixelBufferGetBaseAddressOfPlane(pixels, plane) else { return }
            // The second plane holds two bytes, Cb and Cr, for each of its pixels.
            let row = CVPixelBufferGetWidthOfPlane(pixels, plane) * (plane == 0 ? 1 : 2)
            let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, plane)
            let height = CVPixelBufferGetHeightOfPlane(pixels, plane)
            if row == stride {
                emit(base, row * height)
            } else {
                for y in 0..<height { emit(base + y * stride, row) }
            }
        }
    }
}

/// One side of the sound, converted to 16-bit mono at 48 kHz and written as packets.
final class Side {
    static let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 48000, channels: 1, interleaved: true)!
    let tag: UInt8
    var from: AVAudioFormat?
    var converter: AVAudioConverter?

    init(_ tag: UInt8) { self.tag = tag }

    func take(_ sample: CMSampleBuffer) {
        guard let description = CMSampleBufferGetFormatDescription(sample) else { return }
        let format = AVAudioFormat(cmAudioFormatDescription: description)
        // One converter per format, kept until a buffer arrives in another one.
        if format != from {
            from = format
            converter = AVAudioConverter(from: format, to: Side.format)
            converter?.downmix = true
        }
        let count = AVAudioFrameCount(CMSampleBufferGetNumSamples(sample))
        guard count > 0, let converter, let input = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: count) else { return }
        input.frameLength = count
        guard CMSampleBufferCopyPCMDataIntoAudioBufferList(
                sample, at: 0, frameCount: Int32(count), into: input.mutableAudioBufferList) == noErr,
              let output = AVAudioPCMBuffer(
                pcmFormat: Side.format,
                frameCapacity: AVAudioFrameCount(Double(count) * 48000 / format.sampleRate) + 512) else { return }
        // The converter asks for input until it is told that there is no more for now.
        var given = false
        converter.convert(to: output, error: nil) { _, status in
            status.pointee = given ? .noDataNow : .haveData
            defer { given = true }
            return given ? nil : input
        }
        guard output.frameLength > 0, let samples = output.int16ChannelData else { return }
        var head = [tag]
        withUnsafeBytes(of: UInt32(output.frameLength).littleEndian) { head.append(contentsOf: $0) }
        emit(head, head.count)
        emit(samples[0], Int(output.frameLength) * 2)
    }
}

func screen(_ width: Int, _ height: Int, _ fps: Int, front: String?) -> Never {
    let c = SCStreamConfiguration()
    c.width = width
    c.height = height
    c.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(fps))
    c.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
    // The colors as the film says it has them (`shared.COLORS`). Without a color space macOS gives
    // the values of the display, and that of a MacBook has a wider range of colors.
    c.colorSpaceName = CGColorSpace.sRGB
    c.colorMatrix = CGDisplayStream.yCbCrMatrix_ITU_R_709_2
    c.showsCursor = true
    c.scalesToFit = true
    let made = Capture()
    capture = made
    if let front { made.leaveOut(front, pictures: c) }
    made.start(c, [.screen])
    // Another main screen, or another size of it, needs another stream: end, and the capture
    // module starts this program again with the new size.
    func shape() -> [Int] {
        let main = CGMainDisplayID()
        return [Int(main), CGDisplayPixelsWide(main), CGDisplayPixelsHigh(main),
                CGDisplayCopyDisplayMode(main)?.pixelWidth ?? 0]
    }
    let first = shape()
    everySecond { if shape() != first { leave() } }
}

/// Run a check every second, for ever. macOS tells a program about changes of its screens and
/// devices only while its main thread runs an event loop, which this also provides.
func everySecond(_ check: @escaping () -> Void) -> Never {
    Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in check() }
    RunLoop.main.run()
    exit(0)
}

func sound(front: String?) -> Never {
    let c = SCStreamConfiguration()
    // A stream always has a picture as well. The smallest one, once a second, which nobody reads.
    c.width = 2
    c.height = 2
    c.minimumFrameInterval = CMTime(value: 1, timescale: 1)
    c.capturesAudio = true
    c.sampleRate = 48000
    c.channelCount = 2
    let allowed = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    let microphone = AVCaptureDevice.default(for: .audio)?.uniqueID
    c.captureMicrophone = allowed && microphone != nil
    let made = Capture()
    capture = made
    if let front { made.leaveOut(front, pictures: nil) }
    made.start(c, c.captureMicrophone ? [.audio, .microphone] : [.audio])
    // Another default microphone, or a changed permission for it, needs another stream: end,
    // and the capture module starts this program again. But macOS 27.2 does not tell a process
    // that runs of a changed permission. The recorder learns of one from a new process and then
    // replaces this one (`Capture.ask` in macos.py).
    var looks = 0
    everySecond {
        if AVCaptureDevice.default(for: .audio)?.uniqueID != microphone
            || (AVCaptureDevice.authorizationStatus(for: .audio) == .authorized) != allowed { leave() }
        looks += 1
        // On the queue that writes the samples, so that no packet is written into another.
        if looks % 2 == 0 { made.queue.async { if !made.quiet { emitSoundUsers() } } }
    }
}

// MARK: - the permissions

func microphoneState() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: return "granted"
    case .denied, .restricted: return "denied"
    case .notDetermined: return "unknown"
    @unknown default: return "unknown"
    }
}

func state() -> [String: Any] {
    // 1 stands for the applications of the list alone, 2 for the private windows of browsers too.
    ["screen": CGPreflightScreenCaptureAccess(), "microphone": microphoneState(), "leaves_out": 2]
}

/// What a process that has just started is told. A process that runs already keeps getting the
/// answer that was true when it first asked.
func freshState() -> [String: Any] {
    let process = Process()
    let pipe = Pipe()
    process.executableURL = Bundle.main.executableURL
    process.arguments = ["state"]
    process.standardOutput = pipe
    guard (try? process.run()) != nil else { return [:] }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
}

/// The number of the file that is at the place of this program, or 0 where none is. A build puts
/// another file there.
func file() -> UInt64 {
    var about = stat()
    return stat(Bundle.main.executablePath ?? "", &about) == 0 ? UInt64(about.st_ino) : 0
}

/// Keep, until this program ends, the lock of the one that asks for the microphone with the program
/// file `number`. Returns the lock where another program has it.
func lockOfAnother(_ number: UInt64) -> Int32? {
    let path = NSTemporaryDirectory() + "tech.jobos.asking.\(number)"
    let lock = open(path, O_CREAT | O_RDONLY | O_CLOEXEC, 0o600)
    return lock < 0 || flock(lock, LOCK_EX | LOCK_NB) == 0 ? nil : lock
}

/// Ask for the microphone, then for the screen.
///
/// macOS leaves its question about the microphone on the screen until it is answered, also when
/// the program that asked has ended, and nobody would ask about the screen after that answer. So
/// this program waits for it without a limit, whatever becomes of the command that had it opened.
/// It ends earlier only where a build has put another application in its place, which asks anew.
func ask() -> Never {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    app.activate(ignoringOtherApps: true)
    let own = file()
    Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in if file() != own { exit(0) } }
    if microphoneState() == "unknown", let lock = lockOfAnother(own) {
        // The question is on the screen already, over every window, and needs no second one
        // beside it. This program ends with the one that asked it.
        DispatchQueue.global().async {
            flock(lock, LOCK_SH)
            exit(0)
        }
    } else {
        AVCaptureDevice.requestAccess(for: .audio) { _ in
            DispatchQueue.main.async(execute: askForTheScreen)
        }
    }
    app.run()
    exit(0)
}

/// Ask for the screen, and wait until the person has allowed it or five minutes have passed. macOS
/// shows its own question for it only once, and again after its entry was removed. Otherwise only
/// System Settings can allow it, so a second run opens them at the right page.
func askForTheScreen() {
    if freshState()["screen"] as? Bool == true { exit(0) }
    let settings = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture")!
    let asked = UserDefaults.standard.bool(forKey: "asked")
    UserDefaults.standard.set(true, forKey: "asked")
    // macOS asks again where its entry was removed since. Its question then lies over the window
    // of System Settings, which is given the time to open, and not behind it.
    if asked { NSWorkspace.shared.open(settings) }
    DispatchQueue.main.asyncAfter(deadline: .now() + (asked ? 3 : 0)) {
        CGRequestScreenCaptureAccess()
    }
    let end = Date().addingTimeInterval(300)
    let watch = DispatchSource.makeTimerSource(queue: .global())
    watch.schedule(deadline: .now() + 1, repeating: 1)
    watch.setEventHandler {
        if freshState()["screen"] as? Bool == true { exit(0) }
        if Date() > end { exit(notAllowed) }
    }
    watch.resume()
    kept.append(watch)
}

// MARK: - running a program

/// Start `command` as a child, with the pipes that `files` gives it. Once it has ended, this program
/// ends with its exit code, or with 128 plus the number of the signal that ended it. That is seen on
/// the main queue, which the caller has to run.
func start(_ command: [String], _ files: UnsafePointer<posix_spawn_file_actions_t?>? = nil) {
    // posix_spawn and not Process: the child then stays in this program's process group, which
    // launchd ends as a whole.
    var pid: pid_t = 0
    let arguments: [UnsafeMutablePointer<CChar>?] = command.map { strdup($0) } + [nil]
    let error = posix_spawn(&pid, command[0], files, nil, arguments, environ)
    if error != 0 { fail("\(command[0]) does not start: \(String(cString: strerror(error)))") }
    func ended(_ options: Int32) {
        var status: Int32 = 0
        guard waitpid(pid, &status, options) == pid else { return }
        exit(status & 0x7f == 0 ? (status >> 8) & 0xff : 128 + (status & 0x7f))
    }
    // A request to stop goes to the child alone. The recorder closes its files then, and this
    // program ends when the recorder has.
    for number in [SIGTERM, SIGINT] {
        signal(number, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: number, queue: .main)
        source.setEventHandler { kill(pid, number) }
        source.resume()
        kept.append(source)
    }
    let watch = DispatchSource.makeProcessSource(identifier: pid, eventMask: .exit, queue: .main)
    // macOS tells of the end of a process a moment before it can be waited for, and only once.
    watch.setEventHandler { ended(0) }
    watch.resume()
    kept.append(watch)
    // It may have ended before the watch began.
    ended(WNOHANG)
}

let words = Array(CommandLine.arguments.dropFirst())
switch words.first {
case "run" where words.count > 1:
    start(Array(words.dropFirst()))
    dispatchMain()
case "face" where words.count > 1:
    face(Array(words.dropFirst()))
case "face":
    exit(0)
case "screen" where words.count == 4 || (words.count == 6 && words[4] == "front"):
    guard let width = Int(words[1]), let height = Int(words[2]), let fps = Int(words[3]), width > 1, height > 1, fps > 0
    else { fail("screen needs a width, a height and a rate") }
    endWithParent()
    screen(width, height, fps, front: words.count == 6 ? words[5] : nil)
case "sound" where words.count == 1 || (words.count == 3 && words[1] == "front"):
    endWithParent()
    sound(front: words.count == 3 ? words[2] : nil)
case "state":
    printJSON(state())
case "windows" where words.count == 1:
    guard let windows = look(Screen.main(), Applications())
    else { fail("macOS gives no list of the windows") }
    printJSON(windows.map(\.fields))
case "users" where words.count == 1:
    guard let users = soundUsers() else { fail("macOS does not tell which programs use the sound") }
    printJSON(users)
case "judge" where words.count == 2:
    judge(words[1])
case "agent" where words.count == 2:
    switch SMAppService.statusForLegacyPlist(at: URL(fileURLWithPath: words[1])) {
    case .enabled: print("on")
    case .requiresApproval: print("off")
    default: print("unknown")
    }
case nil:
    ask()
default:
    // Finder and launchd can add arguments of their own when a person opens the application, and an
    // older JobOS adds `--for PID`.
    if words[0].hasPrefix("-") { ask() }
    fail("usage: JobOS [agent PLIST | face PROGRAM ARGUMENT... | judge FILE | run PROGRAM ARGUMENT... | "
         + "screen WIDTH HEIGHT FPS [front DIRECTORY] | sound [front DIRECTORY] | state | users | windows]", 2)
}
