"""make vm-boot: the boot check of the virtual machine's disk.

    python3 tests/boot_vm.py DISK OUT

QEMU boots DISK, the disk build/vm.py writes, on a q35 machine with
virtio's display, disk and network and a USB tablet, under KVM where
/dev/kvm opens and else under TCG, or under the accelerator that the
environment's ACCEL names. The disk is opened with snapshot=on, so
the boot writes nothing to it. The check then drives the machine through
QEMU's machine protocol (QMP) and its screen dumps:

1. vtium starts on tty1 and draws its login prompt: the serial console
   logs vtium's "Display" line, and the screen settles on a picture that is
   not blank. A screen has settled when two dumps half a second apart
   differ in no more than the blinking cursor.
2. The keys d, e, m, o and Enter log in as demo, and the screen settles on
   a picture that differs from the login prompt and holds the welcome's
   picture: thousands of colors, where text holds a few dozen.
3. Ctrl+Alt+F2 shows tty2, where the second vtium draws its login prompt:
   the screen settles on the same picture as tty1's prompt, and the serial
   console logs a second "Display" line.

OUT receives the serial console's log and a PNG of each screen, login.png,
welcome.png and tty2.png. The check prints each step and exits 1 at the
first that fails.
"""

import json
import os
import re
import socket
import subprocess
import sys
import time

# The colors of a login prompt: vtium draws it in the demo's outline font,
# whose smoothed edges give it more than PROMPT_COLORS, where the kernel's
# own console, in its bitmap font, has at most 16, and a screen of text
# holds at most TEXT_COLORS. The welcome's picture gives the screen after
# the login at least PICTURE_COLORS.
PROMPT_COLORS = 16
TEXT_COLORS = 256
PICTURE_COLORS = 2000
# The box in which two dumps of one screen may differ, in pixels: vtium's
# cursor blinks, and one cell of the demo's largest look is under 32x64.
CURSOR = (32, 64)
# The line vtium logs once it has set up a display.
DISPLAY_LINE = re.compile(rb"^Display \S+ with backend ", re.M)


class BootError(Exception):
    pass


def qemu_command(disk, out, accel):
    return [
        "qemu-system-x86_64", "-M", "q35", "-accel", accel, "-m", "2048", "-smp", "2",
        "-drive", f"file={disk},format=raw,if=virtio,snapshot=on",
        "-device", "virtio-vga",
        "-netdev", "user,id=net", "-device", "virtio-net-pci,netdev=net",
        "-device", "qemu-xhci", "-device", "usb-tablet",
        "-serial", f"file:{os.path.join(out, 'serial.log')}",
        "-qmp", f"unix:{os.path.join(out, 'qmp.sock')},server=on,wait=off",
        "-display", "none", "-no-reboot",
    ]


class Qmp:
    """A connection to QEMU's machine protocol."""

    def __init__(self, path, deadline):
        while True:
            try:
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.connect(path)
                break
            except OSError:
                self.sock.close()
                if time.monotonic() > deadline:
                    raise BootError(f"QEMU's machine protocol did not answer at {path}") from None
                time.sleep(0.1)
        self.file = self.sock.makefile("rw")
        self.file.readline()
        self.call("qmp_capabilities")

    def call(self, command, **arguments):
        message = {"execute": command}
        if arguments:
            message["arguments"] = arguments
        self.file.write(json.dumps(message) + "\n")
        self.file.flush()
        while True:
            line = self.file.readline()
            if not line:
                raise BootError(f"QEMU closed its machine protocol during {command}")
            reply = json.loads(line)
            if "error" in reply:
                raise BootError(f"QEMU refused {command}: {reply['error'].get('desc')}")
            if "return" in reply:
                return reply["return"]

    def keys(self, *names):
        """Presses the keys names, QEMU's key codes, together."""
        self.call("send-key", keys=[{"type": "qcode", "data": n} for n in names])

    def screen(self, path):
        """The screen, (width, pixels), read from a dump in PPM format at
        path."""
        self.call("screendump", filename=path)
        with open(path, "rb") as f:
            data = f.read()
        fields = data.split(maxsplit=4)
        if fields[0] != b"P6" or fields[3] != b"255":
            raise BootError(f"QEMU's screen dump {path} is not a PPM file of 8-bit colors")
        return int(fields[1]), data[-int(fields[1]) * int(fields[2]) * 3:]


def colors(screen):
    _, pixels = screen
    return len({pixels[i:i + 3] for i in range(0, len(pixels), 3)})


def differ(a, b):
    """The box that holds every pixel in which the screens a and b differ,
    (width, height), or None where they are the same."""
    (width, pa), (_, pb) = a, b
    if len(pa) != len(pb):
        return (width, len(pa) // 3 // width)
    rows = [y for y in range(len(pa) // 3 // width)
            if pa[y * width * 3:(y + 1) * width * 3] != pb[y * width * 3:(y + 1) * width * 3]]
    if not rows:
        return None
    cols = [x for x in range(width) for y in rows
            if pa[(y * width + x) * 3:(y * width + x) * 3 + 3] != pb[(y * width + x) * 3:(y * width + x) * 3 + 3]]
    return (max(cols) - min(cols) + 1, rows[-1] - rows[0] + 1)


def same(a, b):
    """Whether a and b are one screen, but for the blinking cursor: they
    differ in no more than a box of one cell."""
    box = differ(a, b)
    return box is None or (box[0] <= CURSOR[0] and box[1] <= CURSOR[1])


def settled(qmp, out, name, timeout, unlike=()):
    """The screen once two dumps half a second apart are the same but for
    the cursor, it is not blank and it is none of unlike, but for the
    cursor. Saves it as OUT/NAME.png."""
    ppm = os.path.join(out, name + ".ppm")
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        now = qmp.screen(ppm)
        if last and same(now, last) and colors(now) > 1 and not any(same(now, u) for u in unlike):
            qmp.call("screendump", filename=os.path.join(out, name + ".png"), format="png")
            return now
        last = now
        time.sleep(0.5)
    raise BootError(f"the screen did not settle on a new picture for {name} in {timeout} s")


def displays(out):
    with open(os.path.join(out, "serial.log"), "rb") as f:
        return len(DISPLAY_LINE.findall(f.read()))


def wait_for(what, test, timeout):
    deadline = time.monotonic() + timeout
    while not test():
        if time.monotonic() > deadline:
            raise BootError(f"{what} in {timeout} s")
        time.sleep(0.25)


def check(disk, out):
    accel = os.environ.get("ACCEL") or ("kvm" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg")
    # TCG emulates every instruction, so it gets more time.
    slow = 1 if accel == "kvm" else 6
    os.makedirs(out, exist_ok=True)
    for name in ("serial.log", "qmp.sock"):
        if os.path.lexists(os.path.join(out, name)):
            os.remove(os.path.join(out, name))
    print(f"boot: {disk} on QEMU with {accel.upper()}")
    qemu = subprocess.Popen(qemu_command(disk, out, accel), stdin=subprocess.DEVNULL)
    try:
        qmp = Qmp(os.path.join(out, "qmp.sock"), time.monotonic() + 10)
        wait_for("the serial console logged no Display line of vtium's",
                 lambda: displays(out) >= 1, 60 * slow)
        login = settled(qmp, out, "login", 30 * slow)
        if not PROMPT_COLORS < colors(login) <= TEXT_COLORS:
            raise BootError(f"tty1's screen holds {colors(login)} colors, where vtium's login prompt "
                            f"holds more than {PROMPT_COLORS} and at most {TEXT_COLORS}")
        print(f"ok: tty1 shows vtium's login prompt ({colors(login)} colors)")

        for key in ("d", "e", "m", "o", "ret"):
            qmp.keys(key)
        welcome = settled(qmp, out, "welcome", 60 * slow, unlike=(login,))
        if colors(welcome) < PICTURE_COLORS:
            raise BootError(f"the screen after the login holds {colors(welcome)} colors, "
                            f"fewer than the welcome's picture's {PICTURE_COLORS}")
        print(f"ok: the login as demo shows the welcome ({colors(welcome)} colors)")

        qmp.keys("ctrl", "alt", "f2")
        tty2 = settled(qmp, out, "tty2", 30 * slow, unlike=(welcome,))
        if not same(tty2, login) or colors(tty2) <= PROMPT_COLORS:
            raise BootError("tty2's screen is not the login prompt that tty1 showed")
        wait_for("the serial console logged no second Display line, for tty2's vtium",
                 lambda: displays(out) >= 2, 10 * slow)
        print("ok: Ctrl+Alt+F2 shows the second vtium's login prompt on tty2")
        qmp.call("quit")
        qemu.wait(timeout=30)
    finally:
        if qemu.poll() is None:
            qemu.kill()
            qemu.wait()


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: boot_vm.py DISK OUT")
    try:
        check(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]))
    except BootError as e:
        print(f"FAIL boot: {e}", file=sys.stderr)
        sys.exit(1)
    print("ok: the virtual machine boots to the welcome")


if __name__ == "__main__":
    main()
