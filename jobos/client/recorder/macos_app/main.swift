// JobOS.app, the helper application of the recorder on macOS.
//
// macOS grants the screen and the microphone to an application. The recorder's capture module
// (jobos/client/recorder/macos.py) therefore starts this program for the pictures and the
// sound, and reads them from its standard output:
//
//   JobOS screen WIDTH HEIGHT FPS       each changed picture of the main screen, as raw NV12:
//                                       WIDTH x HEIGHT bytes of Y, then half as many of CbCr.
//                                       Behind them can stand DISPLAY,LEFT,TOP,WIDTH,HEIGHT for
//                                       each of several screens: the picture is then one of all of
//                                       them, in which each has that place (`Whole`). With `front
//                                       DIRECTORY` at the end the applications of the list in that
//                                       directory are left out (Front.swift)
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
//                                       {"asks_browsers":true,"every_screen":true,
//                                       "hears_titles":true,"leaves_out":2,
//                                       "microphone":"granted","screen":true}. The microphone is
//                                       "granted", "denied" or "unknown". `every_screen` and
//                                       `leaves_out` say that this program can record several
//                                       screens and that it knows the list of what is left out,
//                                       `asks_browsers` that it can ask browsers which of their
//                                       windows are private (Events.swift), and `hears_titles` that
//                                       it can hear what windows say to a screen reader where macOS
//                                       lets it (Titles.swift)
//   JobOS                               ask the person for what is missing, also with any word
//                                       that begins with a hyphen
//   JobOS titles                        have macOS ask the person whether this application may
//                                       hear what windows say to a screen reader (Titles.swift).
//                                       Nothing else has it ask that
//   JobOS browsers front DIRECTORY      whether macOS lets this application ask each browser that
//                                       the list in that directory has under `asked` or `events`,
//                                       as {"com.example.browser":"allowed"}. The other words are
//                                       "refused", "open" where macOS has not asked the person yet,
//                                       and "gone" where that cannot be told, because the browser
//                                       does not run. With `ask` behind it macOS asks the person
//                                       about those that run (Events.swift)
//   JobOS agent PLIST                   whether macOS starts the launchd agent of the file PLIST
//                                       at login: "on", "off" when the person switched it off
//                                       under Login Items in System Settings, or "unknown"
//   JobOS run PROGRAM ARGUMENT...       run a program, and pass a request to stop on to it
//   JobOS face PROGRAM ARGUMENT...      the same with the program of JobOS's icon, which this one
//                                       shows (Face.swift). Without a program it ends well, by
//                                       which JobOS knows that this application has the word
//   JobOS windows                       the windows that are on the screen now, front to back, as
//                                       one line of JSON (`Window` in Front.swift). With `front
//                                       DIRECTORY` behind it a window of a browser that the list
//                                       there has under `asked` has as `mark` what it says to a
//                                       screen reader, and one of a browser under `events` has
//                                       "private", "ordinary" or "perhaps private" there, where
//                                       macOS lets this application ask that
//   JobOS judge FILE                    the answers to the cases in FILE, for the tests
//
// `run` is for starting the recorder itself. macOS holds the program that launchd started
// responsible for everything that program starts. When launchd starts this application with
// `run` and the recorder's command, the recorder and the `screen` and `sound` processes it
// starts all count as this application, and System Settings lists one "JobOS".
//
// `screen` and `sound` end with exit code 5 when the person stopped the stream in the menu bar,
// with 6 when macOS does not allow it, and with 1 when the stream fails for another reason.
// They end with 0 when the screens or the default microphone are others than at the start, or the
// sound service of macOS has begun anew, and the capture module then starts them again. They also
// end when the program that started them is gone or no longer reads. Both kinds of end stop the
// streams first (`Capture.leave`).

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

/// How long one of several screens waits until its stream is started again.
let againSeconds = 5.0

/// Objects that have to live as long as the program does.
var kept: [Any] = []

/// What this program records, once it does: a stream for each screen, or the one of the sound.
var captures: [Capture] = []

/// With what the program ends once nothing is left of its streams (`Capture.ended`).
var endsWith: Int32 = 0

/// On which every stream hands over what it has. One for all, because the streams of several
/// screens write into one picture.
let streams = DispatchQueue(label: "tech.jobos.capture", qos: .userInitiated)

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
    if captures.isEmpty { exit(0) }
    captures.forEach { $0.leave() }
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

/// One stream: of a screen, or of the sound.
final class Capture: NSObject, SCStreamOutput, SCStreamDelegate {
    let queue = streams
    let sides = [Side(0), Side(1)]
    let configuration: SCStreamConfiguration, outputs: [SCStreamOutputType]
    /// The screen, where it is one of several, and where its pictures go then. Without it the
    /// stream is of the main one, and its pictures are the whole.
    let display: CGDirectDisplayID?, part: (whole: Whole, number: Int)?
    // Read and changed on the main queue.
    var stream: SCStream?
    var filter: SCContentFilter?
    var started = false
    var leaving = false
    var over = false        // it had to leave, and has
    var lost = false        // it does not run, while others do
    var said = ""           // why it did not the last time
    // Read and changed on `queue`.
    var quiet = false
    // Set before the start, where anything is left out (Front.swift): what knows the windows, and
    // what decides which pictures are written.
    var judge: Judge?
    var film: Film<CVPixelBuffer>?
    var heard: Browsers?    // what browsers have said of their windows
    /// What macOS was asked for on the main queue and has not answered yet: a single picture, or
    /// another filter.
    let asked = DispatchGroup()
    // On the main queue, for `cut`: the applications that the filter leaves out, whether it is
    // being changed, when there was a reason for that last, and the next look at it.
    var cutOut: [pid_t: SCRunningApplication] = [:]
    var cutting = false
    var changedAt = 0.0
    var nextCut: DispatchWorkItem?

    init(_ configuration: SCStreamConfiguration, _ outputs: [SCStreamOutputType],
         display: CGDirectDisplayID? = nil, part: (whole: Whole, number: Int)? = nil) {
        (self.configuration, self.outputs) = (configuration, outputs)
        (self.display, self.part) = (display, part)
    }

    /// Write nothing more, stop the stream by macOS's own call, and end the program when that has
    /// returned for every stream. A start that is under way is finished first.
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
        if stream == nil { return ended() }     // macOS was not asked for one yet
        DispatchQueue.global().asyncAfter(deadline: .now() + stopSeconds) { exit(endsWith) }
        if started { stop() }
    }

    /// Nothing of this stream is left. On the main queue.
    func ended() {
        over = true
        if captures.allSatisfy(\.over) { exit(endsWith) }
    }

    /// To be called on the main queue. A single picture or another filter that is under way is
    /// finished first, as the start of a stream is.
    func stop() {
        asked.notify(queue: .main) {
            guard let stream = self.stream else { return self.ended() }
            stream.stopCapture { _ in DispatchQueue.main.async(execute: self.ended) }
        }
    }

    /// Start the stream. To be called on the main queue.
    func start() {
        signal(SIGPIPE, SIG_IGN)        // `emit` finds out that the reader is gone
        // An application of the list is to be named also while it has no window on the screen.
        SCShareableContent.getExcludingDesktopWindows(
            false, onScreenWindowsOnly: judge == nil) { content, error in
            guard let content else { return self.refused(error) }
            guard let (filter, out, kept) = self.leavingOut(content) else {
                return self.gone(self.display == nil ? "The main screen cannot be recorded."
                                 : "A screen cannot be recorded.")
            }
            self.judge?.cuts(Set(out.keys), keeping: kept, since: -.infinity)
            let stream = SCStream(filter: filter, configuration: self.configuration, delegate: self)
            do {
                for output in self.outputs {
                    try stream.addStreamOutput(self, type: output, sampleHandlerQueue: self.queue)
                }
            } catch { return self.refused(error) }
            DispatchQueue.main.async {
                if self.leaving { return self.ended() }
                self.stream = stream
                (self.filter, self.cutOut) = (filter, out)
                stream.startCapture { error in
                    if let error { return self.refused(error) }
                    DispatchQueue.main.async {
                        self.started = true
                        if self.leaving { self.stop() }
                        self.cutAnew()  // what has started since then
                    }
                }
            }
        }
    }

    /// There is no stream, or none any more. Where the person has ended it or macOS does not allow
    /// it, that is so for every screen, and the program ends with the exit code that says so.
    func refused(_ error: Error?) {
        let code = (error as NSError?)?.code ?? 0
        let text = "\(error?.localizedDescription ?? "no reason given") (\(code))"
        switch code {
        case SCStreamError.userDeclined.rawValue:
            end("macOS does not allow it: \(text)", notAllowed)
        case SCStreamError.userStopped.rawValue:
            end("Stopped in the menu bar: \(text)", stoppedByPerson)
        default: gone("The stream ended: \(text)")
        }
    }

    /// This stream has ended for a reason that holds for all. Those of the other screens are
    /// stopped first, as in `leave`.
    func end(_ why: String, _ code: Int32) {
        if captures.count == 1 { fail(why, code) }
        DispatchQueue.main.async {
            if endsWith != code { say(why) }
            (endsWith, self.stream) = (code, nil)
            captures.forEach { $0.leave() }
            self.ended()
        }
    }

    /// The stream has ended for another reason. The program ends with it where no other screen is
    /// recorded any more. Otherwise that one goes on: the part of this one is gray, and its stream
    /// is started again after `againSeconds`. So a screen that macOS does not give costs the others
    /// nothing.
    func gone(_ why: String) {
        if captures.count == 1 { fail(why) }
        DispatchQueue.main.async {
            if self.leaving { return self.ended() }
            if self.lost { return }
            self.lost = true
            if captures.allSatisfy(\.lost) { fail(why) }
            if why != self.said { say(why) }        // it can be so for days
            self.said = why
            (self.stream, self.filter, self.started, self.cutting) = (nil, nil, false, false)
            self.queue.async { self.film.map { $0.hide() } ?? self.gray() }
            DispatchQueue.main.asyncAfter(deadline: .now() + againSeconds) {
                self.lost = false
                if !self.leaving { self.start() }
            }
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

    /// Write one picture, without the padding at the end of its rows, or put it into its place.
    func write(_ pixels: CVPixelBuffer) {
        if let part { return part.whole.put(pixels, part.number) }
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

    /// The same with the plain gray one, which stands in the place of a picture that shows
    /// something that is left out.
    func gray() {
        if let part { return part.whole.gray(part.number) }
        let count = configuration.width * configuration.height
        let plain = [UInt8](repeating: grayLight, count: count)
            + [UInt8](repeating: noColor, count: count / 2)
        emit(plain, plain.count)
    }
}

/// The bytes of the plain gray picture, and that of black: their light, and the color of both.
let grayLight: UInt8 = 48, blackLight: UInt8 = 16, noColor: UInt8 = 128

/// A screen in the picture of several: which one it is, and its place there.
struct Part {
    let display: CGDirectDisplayID
    let place: Box

    /// It as the capture module says it, DISPLAY,LEFT,TOP,WIDTH,HEIGHT, in a picture of this size.
    /// Nil for another word, and for a place that is not all in the picture or not even.
    init?(_ word: String, _ width: Int, _ height: Int) {
        let numbers = word.split(separator: ",", omittingEmptySubsequences: false).compactMap {
            Int($0)
        }
        guard word.filter({ $0 == "," }).count == 4, numbers.count == 5,
              let display = CGDirectDisplayID(exactly: numbers[0]) else { return nil }
        place = Box(left: numbers[1], top: numbers[2], width: numbers[3], height: numbers[4])
        guard numbers[1...].allSatisfy({ (0...65536).contains($0) && $0 % 2 == 0 }), !place.isEmpty,
              place.right <= width, place.bottom <= height else { return nil }
        self.display = display
    }
}

/// The one picture of several screens. Each has its place in it, and the whole goes out when one of
/// them has changed: at once, but no sooner than `pause` after the one before. What changes within
/// that time is in one picture, so two screens on which something moves do not make twice as many.
///
/// What no screen fills is black. The place of a screen that has no picture yet is gray, and the
/// first one waits for all of them, `patience` at the most.
///
/// All of it is called on one queue.
final class Whole {
    static let patience = 2.0
    private let width: Int, height: Int, places: [Box], pause: Double, clock: () -> Double
    private let later: (Double, @escaping () -> Void) -> Void, out: ([UInt8]) -> Void
    private var bytes: [UInt8]
    private var missing: Set<Int>
    private var began: Double?              // when the first screen had something
    private var next = -Double.infinity     // from when on another picture may go out
    private var owed = false                // whether one has changed since the last

    /// `later` calls something after so many seconds, and `out` writes a picture.
    init(_ width: Int, _ height: Int, _ places: [Box], pause: Double,
         _ clock: @escaping () -> Double,
         later: @escaping (Double, @escaping () -> Void) -> Void,
         out: @escaping ([UInt8]) -> Void) {
        (self.width, self.height, self.places, self.pause) = (width, height, places, pause)
        (self.clock, self.later, self.out) = (clock, later, out)
        bytes = [UInt8](repeating: blackLight, count: width * height)
            + [UInt8](repeating: noColor, count: width * height / 2)
        missing = Set(places.indices)
        places.forEach(plain)
    }

    /// The screen with this number shows this picture, which is as large as its place.
    func put(_ pixels: CVPixelBuffer, _ number: Int) {
        CVPixelBufferLockBaseAddress(pixels, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(pixels, .readOnly) }
        let place = places[number]
        for plane in 0..<min(2, CVPixelBufferGetPlaneCount(pixels)) {
            guard let from = CVPixelBufferGetBaseAddressOfPlane(pixels, plane) else { return }
            let stride = CVPixelBufferGetBytesPerRowOfPlane(pixels, plane)
            let count = min(place.width, stride)
            let rows = min(place.height >> plane, CVPixelBufferGetHeightOfPlane(pixels, plane))
            bytes.withUnsafeMutableBytes { whole in
                for y in 0..<rows {
                    whole.baseAddress!.advanced(by: row(place, plane, y))
                        .copyMemory(from: from + y * stride, byteCount: count)
                }
            }
        }
        changed(number)
    }

    /// The screen with this number is covered.
    func gray(_ number: Int) {
        plain(places[number])
        changed(number)
    }

    private func plain(_ place: Box) {
        for (plane, value) in [grayLight, noColor].enumerated() {
            for y in 0..<place.height >> plane {
                let start = row(place, plane, y)
                bytes.replaceSubrange(start..<start + place.width,
                                      with: repeatElement(value, count: place.width))
            }
        }
    }

    /// Where a row of a place begins. The second plane holds two bytes, Cb and Cr, for two pixels
    /// of every second row.
    private func row(_ place: Box, _ plane: Int, _ y: Int) -> Int {
        plane * width * height + (place.top >> plane + y) * width + place.left
    }

    private func changed(_ number: Int) {
        missing.remove(number)
        (owed, began) = (true, began ?? clock())
        goOut()
    }

    private func goOut() {
        guard owed, let began else { return }
        let now = clock(), at = missing.isEmpty ? next : max(next, began + Whole.patience)
        if now < at { return later(at - now, goOut) }
        (owed, next) = (false, now + pause)
        out(bytes)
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

/// Record the main screen, or those of `parts` in one picture.
func screen(_ width: Int, _ height: Int, _ fps: Int, _ parts: [Part], front: String?) -> Never {
    if parts.isEmpty {
        captures = [Capture(pictures(width, height, fps), [.screen])]
    } else {
        let whole = Whole(width, height, parts.map(\.place), pause: 1 / Double(fps), moment,
                          later: { streams.asyncAfter(deadline: .now() + $0, execute: $1) },
                          out: { if !captures[0].quiet { emit($0, $0.count) } })
        captures = parts.enumerated().map { number, one in
            Capture(pictures(one.place.width, one.place.height, fps), [.screen],
                    display: one.display, part: (whole, number))
        }
    }
    if let front { leaveOut(front, of: captures) }
    captures.forEach { $0.start() }
    // Another main screen, or another size of it, needs another stream: end, and the capture
    // module starts this program again with the new size. Of several screens each counts, and
    // whether one has come or gone.
    let first = shape(parts.isEmpty)
    everySecond {
        let now = shape(parts.isEmpty)
        if now != first && !now.isEmpty { leave() }
    }
}

/// How a stream of pictures is asked for.
func pictures(_ width: Int, _ height: Int, _ fps: Int) -> SCStreamConfiguration {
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
    return c
}

/// What the screens are like: which is the main one and how large it is, or `alone` false, the same
/// and the place of every one. Of these macOS names none while they sleep. The answer is empty
/// then, which is no change.
func shape(_ alone: Bool) -> [Int] {
    let main = CGMainDisplayID()
    func size(_ one: CGDirectDisplayID) -> [Int] {
        [Int(one), CGDisplayPixelsWide(one), CGDisplayPixelsHigh(one),
         CGDisplayCopyDisplayMode(one)?.pixelWidth ?? 0]
    }
    if alone { return size(main) }
    var numbers = [CGDirectDisplayID](repeating: 0, count: 32), count: UInt32 = 0
    CGGetActiveDisplayList(UInt32(numbers.count), &numbers, &count)
    if count == 0 { return [] }
    return [Int(main)] + numbers.prefix(Int(count)).flatMap { one in
        size(one) + [Int(CGDisplayBounds(one).minX), Int(CGDisplayBounds(one).minY)]
    }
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
    let made = Capture(c, c.captureMicrophone ? [.audio, .microphone] : [.audio])
    captures = [made]
    if let front { leaveOut(front, of: captures) }
    made.start()
    // The sound service of macOS can end and begin anew, as where a program brings a sound device of
    // its own. The stream then goes on without what the Mac plays, and nothing says so. Another
    // default microphone for a moment gives it away, but a Mac mini can have none at all.
    var begunAnew = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyServiceRestarted,
                                               mScope: kAudioObjectPropertyScopeGlobal,
                                               mElement: kAudioObjectPropertyElementMain)
    AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &begunAnew,
                                        .main) { _, _ in leave() }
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
    ["screen": CGPreflightScreenCaptureAccess(), "microphone": microphoneState(), "leaves_out": 2,
     "every_screen": true, "hears_titles": canHearTitles, "asks_browsers": true]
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

let usage = "usage: JobOS [agent PLIST | browsers front DIRECTORY [ask] | "
    + "face PROGRAM ARGUMENT... | judge FILE | "
    + "run PROGRAM ARGUMENT... | "
    + "screen WIDTH HEIGHT FPS [DISPLAY,LEFT,TOP,WIDTH,HEIGHT]... [front DIRECTORY] | "
    + "sound [front DIRECTORY] | state | titles | users | windows [front DIRECTORY]]"
let words = Array(CommandLine.arguments.dropFirst())
switch words.first {
case "run" where words.count > 1:
    start(Array(words.dropFirst()))
    dispatchMain()
case "face" where words.count > 1:
    face(Array(words.dropFirst()))
case "face":
    exit(0)
case "screen" where words.count >= 4:
    guard let width = Int(words[1]), let height = Int(words[2]), let fps = Int(words[3]), width > 1, height > 1, fps > 0
    else { fail("screen needs a width, a height and a rate") }
    var rest = Array(words.dropFirst(4)), front: String?
    if rest.count > 1, rest[rest.count - 2] == "front" {
        front = rest.removeLast()
        rest.removeLast()
    }
    let parts = rest.compactMap { Part($0, width, height) }
    if parts.count < rest.count { fail(usage, 2) }
    endWithParent()
    screen(width, height, fps, parts, front: front)
case "sound" where words.count == 1 || (words.count == 3 && words[1] == "front"):
    endWithParent()
    sound(front: words.count == 3 ? words[2] : nil)
case "state":
    printJSON(state())
case "titles" where words.count == 1:
    askForTitles()
case "browsers" where words.count > 2 && words[1] == "front"
    && [[], ["ask"]].contains(words.dropFirst(3)):
    printJSON(browsers(words[2], asks: words.count == 4))
case "windows" where words.count == 1 || (words.count == 3 && words[1] == "front"):
    guard let windows = look(Screen.main(), Applications())
    else { fail("macOS gives no list of the windows") }
    let list = words.count == 3 ? FrontFiles(words[2]).list()?.hearing(hearsTitles()) : nil
    let marks = said(windows, list?.asked ?? [:])
        .merging(marks(windows, list?.events ?? [])) { $1 }
    printJSON(windows.map { window in
        window.fields.merging(marks[window.number].map { ["mark": $0] } ?? [:]) { $1 }
    })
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
    fail(usage, 2)
}
