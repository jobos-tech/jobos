"""The programs that grab the screen on Windows hand over each picture when it is made, and do not
wait for the next one. ffmpeg gets a made picture in the place of a desktop. No screen is read."""

import os
import shutil
import subprocess
import threading
import unittest

from jobos.client.recorder import windows as W

FFMPEG = shutil.which("ffmpeg")
WIDTH, HEIGHT = 1920, 1080


# What stands in for `ddagrab` before a screen that changes no more: a picture at once and the next
# one after a thousand seconds, or three pictures, one a second, and then none for half an hour.
PICTURES = f"testsrc2=size={WIDTH}x{HEIGHT}"
ONE = f"{PICTURES}:rate=1/1000,realtime=limit=2000"
THREE = f"{PICTURES}:rate=1,setpts='if(lt(N,3),N,2000)/TB',realtime=limit=3000"


@unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
class TheLastPicture(unittest.TestCase):
    """A person opens a page and reads it. Nothing on the screen changes meanwhile, so no other
    picture follows the one that shows the page."""

    def arrive(self, command, count, seconds=30):
        """Whether so many whole pictures come from the program while it makes no other."""
        found = threading.Event()
        grabber = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, bufsize=0)

        def read():
            left = count * WIDTH * HEIGHT * 3 // 2
            while left and (got := os.read(grabber.stdout.fileno(), left)):
                left -= len(got)
            if not left:
                found.set()
        reader = threading.Thread(target=read)
        reader.start()
        try:
            return found.wait(seconds)
        finally:
            grabber.kill()
            grabber.wait()
            reader.join()
            grabber.stdout.close()

    def check(self, command, grabs, source, count):
        words = [word.replace(grabs, source) for word in command]
        self.assertNotEqual(words, command)
        if "-init_hw_device" in words:      # this computer may have no such device
            at = words.index("-init_hw_device")
            del words[at:at + 4]
        self.assertTrue(self.arrive(words, count),
                        "a picture is kept back until there is another one")

    def test_of_the_main_screen_alone(self):
        self.check(W.grab_command(FFMPEG, WIDTH, HEIGHT, 0, 15, "ddagrab"),
                   "ddagrab=framerate=15:dup_frames=0,hwdownload", ONE, 1)

    def test_of_one_of_several_screens(self):
        """Each of the three can be read before another one goes in, the third among them."""
        self.check(W.grab_output(FFMPEG, 0, 0, (WIDTH, HEIGHT), 0, 15),
                   "ddagrab=output_idx=0:framerate=15:dup_frames=0,hwdownload", THREE, 3)


class EveryProgram(unittest.TestCase):
    def test_each_writes_its_pictures_with_one_thread(self):
        """By itself ffmpeg takes a thread for each processor. On a computer with a single one it
        keeps nothing back, so the words are held here as well."""
        main = W.Monitor(r"\\.\DISPLAY1", (0, 0, WIDTH, HEIGHT), True, 0)
        there = [main, main._replace(box=(WIDTH, 0, WIDTH, HEIGHT), main=False)]
        for command in (*(W.grab_command("ffmpeg.exe", WIDTH, HEIGHT, 0, 15, way, once=once)
                          for way in ("ddagrab", "gdigrab") for once in (False, True)),
                        W.grab_output("ffmpeg.exe", 0, 1, (WIDTH, HEIGHT), 0, 15),
                        *(W.grab_desktop("ffmpeg.exe", there, 15, once=once)
                          for once in (False, True))):
            with self.subTest(command=command):
                self.assertEqual(command.count("-threads"), 1)
                at = command.index("-threads")
                self.assertEqual(command[at + 1], "1")
                # Behind the input: in front of it the words are for what reads the screen.
                self.assertGreater(at, max(command.index(word) for word in
                                           ("-i", "-filter_complex") if word in command))


if __name__ == "__main__":
    unittest.main()
