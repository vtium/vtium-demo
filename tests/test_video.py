"""make test: the demo video, with no network and no vtium build.

    frames    build/frames.py writes the same frames twice, 72 PNG files of
              384x216 numbered from 000.png, and the info file the player
              reads; skipped where ffmpeg is missing
    licences  build/licences.tsv gives the video's files to the component
              vtium-demo-video, under MIT, whose source is assets/
    player    guest/usr/bin/vtium-demo-video, run on a pty against a fake
              terminal that answers as vtium does: it sends each frame's path
              through the kitty graphics protocol inside a synchronized
              update, stops after its loops, on a key or on Ctrl-C, says why
              when the terminal refuses a frame or does not answer, and in
              each case deletes the picture, puts the terminal's modes back
              and leaves no answer for the shell to read as typed input
"""

import base64
import fcntl
import os
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "build"))
import demo  # noqa: E402
import frames  # noqa: E402

PLAYER = os.path.join(REPO, "guest/usr/bin/vtium-demo-video")
FRAME = re.compile(rb"\x1b\[\?2026h\x1b\[(\d+);(\d+)H\x1b_G([^;]*);([A-Za-z0-9+/=]+)\x1b\\\x1b\[\?2026l")
DELETE = b"\x1b_Ga=d,d=I,i=31337,q=2\x1b\\"


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR", path
    return struct.unpack(">II", head[16:24])


@unittest.skipUnless(shutil.which("ffmpeg"), "the frames need ffmpeg")
class FramesTest(unittest.TestCase):
    def test_the_same_frames_twice(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            first = frames.write_frames(frames.VIDEO, a)
            second = frames.write_frames(frames.VIDEO, b)
            self.assertEqual(first, [f"{n:03d}.png" for n in range(72)])
            self.assertEqual(first, second)
            for name in first:
                with open(os.path.join(a, name), "rb") as f, open(os.path.join(b, name), "rb") as g:
                    self.assertEqual(f.read(), g.read(), name)
            self.assertEqual({png_size(os.path.join(a, n)) for n in first}, {(384, 216)})

    def test_the_stage_holds_the_frames_and_the_info(self):
        with tempfile.TemporaryDirectory() as root:
            stage = demo.Stage(root)
            frames.stage_video(stage, lambda rel: "vtium-demo-video")
            files = stage.files()
            self.assertEqual(files[0], "usr/share/vtium-demo/video/000.png")
            self.assertEqual(files[-1], "usr/share/vtium-demo/video/info")
            self.assertEqual(len(files), 73)
            with open(stage.path("usr/share/vtium-demo/video/info")) as f:
                self.assertEqual(f.read(), "FPS=12\nWIDTH=384\nHEIGHT=216\nFRAMES=72\n")


class LicencesTest(unittest.TestCase):
    def test_the_video_has_its_own_component(self):
        components, rules = demo.read_licences(os.path.join(REPO, "build/licences.tsv"))
        for rel in ("usr/share/vtium-demo/video/000.png", "usr/share/vtium-demo/video/info"):
            self.assertEqual(demo.classify(rules, rel), "vtium-demo-video")
        self.assertEqual(components["vtium-demo-video"],
                         ("MIT", "https://github.com/vtium/vtium-demo/tree/{demo}/assets"))


def shell():
    """busybox sh where this machine has it, as the image runs the player;
    bash otherwise, whose read takes the same -t, -d and -n."""
    return shutil.which("busybox") and ["busybox", "sh"] or ["bash"]


class FakeTerminal:
    """Runs the player on a pty of 48 rows and 128 columns and answers as
    vtium does: CSI 16 t with a cell of 16x8 pixels, and each kitty command
    with OK, or with what answer(n) returns for the nth frame."""

    def __init__(self, test, video, args, answer=None, cell=True, key_after=None,
                 interrupt_at=None):
        self.answer, self.cell, self.key_after = answer, cell, key_after
        self.interrupt_at = interrupt_at
        player = os.path.join(video, "player")
        with open(PLAYER) as f:
            text = f.read().replace("dir=/usr/share/vtium-demo/video", f"dir={video}", 1)
        with open(player, "w") as f:
            f.write(text)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            # After the player, the shell reads a line of what the terminal
            # sent, for a second, and prints it: what the login shell would
            # take as typed input.
            then = 'read -r -t 1 rest; printf "LEFT[%s]" "$rest"; exit $s'
            # The wrapper shell gets Ctrl-C's SIGINT too, as the whole
            # foreground group does; a no-op handler keeps it alive to report
            # the player's status. A handler, unlike an ignored signal, goes
            # back to the default in the player, which sets its own trap.
            os.execvp(shell()[0], shell() + ["-c", f'trap : INT; "$@"; s=$?; {then}', "-", *shell(), player, *args])
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", 48, 128, 0, 0))
        self.before = None

    def run(self, timeout=20):
        out, frames_seen, done = b"", 0, time.monotonic() + timeout
        pending = b""
        while time.monotonic() < done:
            r, _, _ = select.select([self.fd], [], [], 0.1)
            if not r:
                continue
            try:
                chunk = os.read(self.fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            if self.before is None:
                self.before = termios.tcgetattr(self.fd)
            out += chunk
            pending += chunk
            if b"\x1b[16t" in pending and self.cell:
                pending = pending.replace(b"\x1b[16t", b"")
                os.write(self.fd, b"\x1b[6;16;8t")
            while True:
                m = FRAME.search(pending)
                if not m:
                    break
                pending = pending[m.end():]
                answer = self.answer(frames_seen) if self.answer else b"OK"
                frames_seen += 1
                if self.key_after is not None and frames_seen == self.key_after:
                    os.write(self.fd, b"q")
                if frames_seen == self.interrupt_at:
                    # Ctrl-C while the frame is decoded, and its answer after.
                    os.write(self.fd, b"\x03")
                    time.sleep(0.3)
                    os.write(self.fd, b"\x1b_Gi=31337,p=1;OK\x1b\\\n")
                    answer = None
                if answer is not None:
                    os.write(self.fd, b"\x1b_Gi=31337,p=1;" + answer + b"\x1b\\")
        attrs = termios.tcgetattr(self.fd)
        _, status = os.waitpid(self.pid, 0)
        os.close(self.fd)
        return out, os.waitstatus_to_exitcode(status), attrs


class PlayerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.video = self.tmp.name
        # Five frames at 50 a second: a loop takes a tenth of a second.
        for n in range(5):
            open(os.path.join(self.video, f"{n:03d}.png"), "wb").close()
        with open(os.path.join(self.video, "info"), "w") as f:
            f.write("FPS=50\nWIDTH=384\nHEIGHT=216\nFRAMES=5\n")

    def tearDown(self):
        self.tmp.cleanup()

    def frames(self, out):
        return [(int(m[1]), int(m[2]), m[3], base64.b64decode(m[4]).decode()) for m in FRAME.finditer(out)]

    def assert_put_back(self, out, attrs):
        """The picture deleted, the cursor shown, echo and canonical input
        on again, and nothing left for the shell to read."""
        self.assertIn(b"LEFT[]", out)
        tail = out[out.rindex(DELETE):]
        self.assertIn(b"\x1b[?25h", tail)
        self.assertTrue(attrs[3] & termios.ECHO, "echo is on again")
        self.assertTrue(attrs[3] & termios.ICANON, "canonical input is on again")

    def test_it_plays_its_loops_frame_by_frame_and_puts_the_terminal_back(self):
        out, code, attrs = FakeTerminal(self, self.video, ["3"]).run()
        self.assertEqual(code, 0, out)
        sent = self.frames(out)
        self.assertGreaterEqual(len(sent), 3, out)
        # Centred: 384x216 pixels in 8x16 cells is 48x14 cells, with the
        # caption's line below, on a screen of 128x48 cells.
        self.assertEqual({(r, c) for r, c, _, _ in sent}, {(17, 41)})
        self.assertEqual({k for _, _, k, _ in sent}, {b"a=T,t=f,f=100,i=31337,p=1,C=1,q=0"})
        paths = [p for _, _, _, p in sent]
        self.assertEqual(paths[0], os.path.join(self.video, "000.png"))
        self.assertTrue(set(paths) <= {os.path.join(self.video, f"{n:03d}.png") for n in range(5)})
        self.assertIn(b"A ray-traced loop", out)
        self.assertRegex(out, rb"\d+ frames in \d+\.\d s: \d+\.\d frames a second, of the video's 50")
        self.assert_put_back(out, attrs)

    def test_a_key_stops_it(self):
        out, code, attrs = FakeTerminal(self, self.video, [], key_after=2).run()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.frames(out)), 2, out)
        self.assert_put_back(out, attrs)

    def test_ctrl_c_reads_the_answer_on_its_way_and_puts_the_terminal_back(self):
        out, code, attrs = FakeTerminal(self, self.video, [], interrupt_at=2).run()
        self.assertEqual(code, 130, out)
        self.assertEqual(len(self.frames(out)), 2, out)
        self.assertIn(b"LEFT[]", out)
        self.assertNotIn(b"frames a second", out)
        self.assert_put_back(out, attrs)

    def test_a_refused_frame_stops_it_and_says_why(self):
        out, code, attrs = FakeTerminal(self, self.video, [],
                                        answer=lambda n: b"ENOENT:no such file").run()
        self.assertEqual(code, 1, out)
        self.assertIn(b"the terminal refused frame 0: ENOENT:no such file", out)
        self.assert_put_back(out, attrs)

    def test_a_terminal_that_does_not_answer_is_named(self):
        out, code, attrs = FakeTerminal(self, self.video, [], cell=False).run()
        self.assertEqual(code, 1, out)
        self.assertIn(b"the terminal did not report its cell size", out)
        self.assertEqual(self.frames(out), [])
        self.assertTrue(attrs[3] & termios.ECHO, "echo is on again")

    def test_loops_must_be_a_number(self):
        r = subprocess.run(shell() + [PLAYER, "x"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage: vtium-demo-video [LOOPS]", r.stderr)


if __name__ == "__main__":
    unittest.main()
