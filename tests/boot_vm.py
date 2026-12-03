"""make vm-boot and make vm-boot-files: the boot checks of the virtual
machine's disk and of the two downloads.

    python3 tests/boot_vm.py DISK OUT
    python3 tests/boot_vm.py --ova OVA OUT
    python3 tests/boot_vm.py --zip ZIP OUT

QEMU boots DISK, the disk build/vm.py writes, on a q35 machine with 4 CPUs,
2 GiB of memory, virtio's display, disk and network and a USB tablet, under
KVM where /dev/kvm opens and else under TCG, or under the accelerator that
the environment's ACCEL names. The disk is opened with snapshot=on, so the
boot writes nothing to it.

With --ova, the check takes the VMDK out of the OVA, after it checks the
SHA-256 sums of the OVA's manifest, and boots it as the OVF's machine has
it where QEMU can: the disk on SATA (AHCI) and an e1000 network adapter.
The display stays virtio-vga, since vmwgfx refuses QEMU's VMware SVGA.
With --zip, it unpacks the zip and runs the zip's own run-qemu.sh start,
with options after it that boot with -snapshot and give the check its
serial log, its machine protocol and no window; the script chooses the
accelerator. SIZE=WIDTHxHEIGHT in the environment adds --size SIZE, and
the check then wants the screen at the login prompt to be that size, and
each size vtium logs for its display to be SIZE: vtium logs its display's
size where the display does not hold a whole number of cells.

The check then drives the machine through QEMU's machine protocol (QMP)
and its screen dumps:

1. vtium starts on tty1 and draws its login prompt: the serial console
   logs vtium's "Display" line, and the screen settles on a picture that is
   not blank. A screen has settled when two dumps half a second apart
   differ in no more than the blinking cursor.
2. The keys d, e, m, o and Enter log in as demo, and the screen settles on
   a picture that differs from the login prompt and holds the welcome's
   picture: thousands of colors, where text holds a few dozen. The
   welcome fits the screen: its last BLANK pixel lines are all one color,
   so the welcome and the prompt below it end above them and nothing
   scrolled off the top.
3. The demo user types SUDO, which runs sudo -n true and, when it exits 0,
   writes SUDO_OK to the serial console as root, through sudo again: sudo
   gives demo root with no password (decision 231). The first sudo's
   messages go to the serial console too, before SUDO_OK, and there are
   none, such as a warning that it cannot resolve the machine's name. The
   screen then settles.
4. Ctrl+Alt+F2 shows tty2, where the second vtium draws its login prompt:
   the screen settles on the same picture as tty1's prompt, and the serial
   console logs a second "Display" line.

OUT receives the serial console's log and a PNG of each screen, login.png,
welcome.png, sudo.png and tty2.png. The check prints each step and exits 1 at the
first that fails.
"""

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import zipfile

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
# The line vtium logs once it has set up a display, and the line that
# gives the display's size, WIDTH×HEIGHT, where its cells leave pixels
# over.
DISPLAY_LINE = re.compile(rb"^Display \S+ with backend ", re.M)
DISPLAY_SIZE = re.compile("^Display \\S+ is (\\d+)\u00d7(\\d+) and holds ".encode(), re.M)
# The pixel lines at the bottom of the screen that the welcome and the
# prompt leave blank: at least two rows of the default look's 20-pixel
# cells.
BLANK = 40
# What the demo user types to check sudo, and the line it writes to the
# serial console when sudo -n true exits 0.
SUDO_OK = "sudo -n true exits 0"
SUDO = f"(sudo -n true 2>&1 && echo {SUDO_OK}) | sudo -n tee /dev/ttyS0"
# QEMU's key codes for the characters SUDO and the login use: a letter or
# digit is its own code, and these others are a key with or without Shift
# on a US keyboard, as the virtual machine's layout is.
KEYS = {" ": ("spc",), "-": ("minus",), "/": ("slash",), ".": ("dot",), "&": ("shift", "7"),
        "|": ("shift", "backslash"), ">": ("shift", "dot"), "(": ("shift", "9"), ")": ("shift", "0"),
        "\n": ("ret",)}
# A line sudo writes, such as its warning that it cannot resolve the
# machine's name.
SUDO_SAYS = re.compile(rb"^sudo: [^\r\n]*", re.M)


class BootError(Exception):
    pass


# The machine the check boots: what vm.CPUS and vm.MEMORY_MIB give the
# downloads.
CPUS, MEMORY_MIB = 4, 2048


def check_options(out):
    """The serial log, the machine protocol's socket and no window, which
    the check adds to each machine."""
    return ["-serial", f"file:{os.path.join(out, 'serial.log')}",
            "-qmp", f"unix:{os.path.join(out, 'qmp.sock')},server=on,wait=off",
            "-display", "none", "-no-reboot"]


def qemu_command(disk, out, accel):
    """The disk on virtio, as the QEMU download's scripts give it."""
    return [
        "qemu-system-x86_64", "-M", "q35", "-accel", accel, "-m", str(MEMORY_MIB), "-smp", str(CPUS),
        "-drive", f"file={disk},format=raw,if=virtio,snapshot=on",
        "-device", "virtio-vga",
        "-netdev", "user,id=net", "-device", "virtio-net-pci,netdev=net",
        "-device", "qemu-xhci", "-device", "usb-tablet",
    ] + check_options(out)


def ova_command(vmdk, out, accel):
    """The OVA's VMDK as the OVF's machine has it: the disk on SATA (AHCI),
    which if=ide gives on q35, and an e1000 network adapter."""
    return [
        "qemu-system-x86_64", "-M", "q35", "-accel", accel, "-m", str(MEMORY_MIB), "-smp", str(CPUS),
        "-drive", f"file={vmdk},format=vmdk,if=ide,snapshot=on",
        "-device", "virtio-vga",
        "-netdev", "user,id=net", "-device", "e1000,netdev=net",
        "-device", "qemu-xhci", "-device", "usb-tablet",
    ] + check_options(out)


def zip_command(script, out, size=None):
    """The zip's run-qemu.sh start, with --size size where size is given,
    which writes nothing to the disk with -snapshot."""
    return ["sh", script, "start"] + (["--size", size] if size else []) + ["-snapshot"] + check_options(out)


def ova_disk(ova, out):
    """Takes the VMDK out of the OVA into OUT/ova, after checking each
    file's SHA-256 against the OVA's manifest. Returns its path."""
    folder = os.path.join(out, "ova")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    with tarfile.open(ova) as tar:
        names = tar.getnames()
        if not names or not names[0].endswith(".ovf"):
            raise BootError(f"{ova} does not start with its OVF file")
        tar.extractall(folder, filter="data")
    [mf] = [n for n in names if n.endswith(".mf")]
    sums = {}
    with open(os.path.join(folder, mf), encoding="utf-8") as f:
        for line in f:
            m = re.fullmatch(r"SHA256\((.+)\)= ([0-9a-f]{64})", line.strip())
            if not m:
                raise BootError(f"the manifest's line {line.strip()!r} is not a SHA-256 sum")
            sums[m.group(1)] = m.group(2)
    if set(sums) != set(names) - {mf}:
        raise BootError(f"the manifest names {sorted(sums)}, not the OVA's other files")
    for name, want in sums.items():
        with open(os.path.join(folder, name), "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != want:
                raise BootError(f"{name}'s SHA-256 is not the manifest's")
    [vmdk] = [n for n in names if n.endswith(".vmdk")]
    return os.path.join(folder, vmdk)


def zip_script(qemu_zip, out):
    """Unpacks the zip into OUT/zip, keeping each file's mode. Returns the
    path of its run-qemu.sh."""
    folder = os.path.join(out, "zip")
    shutil.rmtree(folder, ignore_errors=True)
    with zipfile.ZipFile(qemu_zip) as z:
        for info in z.infolist():
            path = os.path.realpath(os.path.join(folder, info.filename))
            if not path.startswith(os.path.realpath(folder) + os.sep):
                raise BootError(f"{info.filename} would unpack outside {folder}")
            z.extract(info, folder)
            if not info.is_dir():
                os.chmod(path, info.external_attr >> 16 & 0o777)
    [script] = [os.path.join(d, "run-qemu.sh") for d, _, files in os.walk(folder) if "run-qemu.sh" in files]
    return script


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


def keys_for(text):
    """The QEMU key codes to press, one tuple at a time, that type text."""
    out = []
    for c in text:
        if c in KEYS:
            out.append(KEYS[c])
        elif c.isascii() and (c.islower() or c.isdigit()):
            out.append((c,))
        elif c.isascii() and c.isupper():
            out.append(("shift", c.lower()))
        else:
            raise BootError(f"the check types no {c!r}")
    return out


def blank_bottom(screen, lines=BLANK):
    """Whether the last lines pixel lines of screen are all one color."""
    width, pixels = screen
    bottom = pixels[-lines * width * 3:]
    return len(bottom) == lines * width * 3 and bottom == bottom[:3] * (lines * width)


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


def serial(out):
    with open(os.path.join(out, "serial.log"), "rb") as f:
        return f.read()


def displays(out):
    return len(DISPLAY_LINE.findall(serial(out)))


def display_sizes(out):
    """The size vtium logs for each display, such as 1280x800, where it
    logs one."""
    return [f"{int(w)}x{int(h)}" for w, h in DISPLAY_SIZE.findall(serial(out))]


def check_size(out, screen, size):
    """Fails unless screen, a dump, is size, and each size vtium logged is
    size. Returns what vtium logged."""
    width, pixels = screen
    dumped = f"{width}x{len(pixels) // 3 // width}"
    if dumped != size:
        raise BootError(f"QEMU's screen is {dumped}, not {size}")
    logged = display_sizes(out)
    if any(s != size for s in logged):
        raise BootError(f"vtium logs its display as {logged}, not {size}")
    return logged


def wait_for(what, test, timeout):
    deadline = time.monotonic() + timeout
    while not test():
        if time.monotonic() > deadline:
            raise BootError(f"{what} in {timeout} s")
        time.sleep(0.25)


def accelerator():
    """ACCEL, or KVM where /dev/kvm opens and else TCG, as run-qemu.sh
    chooses on Linux."""
    return os.environ.get("ACCEL") or ("kvm" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg")


def check(what, path, out):
    """Boots path, a disk, an OVA or a zip as what says, and checks the
    login prompt, the welcome and tty2."""
    accel = accelerator()
    size = os.environ.get("SIZE") if what == "zip" else None
    # TCG emulates every instruction, so it gets more time.
    slow = 1 if accel == "kvm" else 6
    os.makedirs(out, exist_ok=True)
    for name in ("serial.log", "qmp.sock"):
        if os.path.lexists(os.path.join(out, name)):
            os.remove(os.path.join(out, name))
    if what == "disk":
        cmd = qemu_command(path, out, accel)
    elif what == "ova":
        cmd = ova_command(ova_disk(path, out), out, accel)
    else:
        if os.environ.get("ACCEL"):
            raise BootError("the zip's run-qemu.sh chooses its own accelerator; unset ACCEL")
        cmd = zip_command(zip_script(path, out), out, size)
    print(f"boot: {path} on QEMU with {accel.upper()}")
    qemu = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
    try:
        qmp = Qmp(os.path.join(out, "qmp.sock"), time.monotonic() + 10)
        wait_for("the serial console logged no Display line of vtium's",
                 lambda: displays(out) >= 1, 60 * slow)
        login = settled(qmp, out, "login", 30 * slow)
        if size:
            logged = check_size(out, login, size)
            print(f"ok: the screen is {size}" + (f", and vtium logs its display as {size}" if logged else
                                                 ", and vtium logs no size, its cells filling it exactly"))
        if not PROMPT_COLORS < colors(login) <= TEXT_COLORS:
            raise BootError(f"tty1's screen holds {colors(login)} colors, where vtium's login prompt "
                            f"holds more than {PROMPT_COLORS} and at most {TEXT_COLORS}")
        print(f"ok: tty1 shows vtium's login prompt ({colors(login)} colors)")

        for keys in keys_for("demo\n"):
            qmp.keys(*keys)
        welcome = settled(qmp, out, "welcome", 60 * slow, unlike=(login,))
        if colors(welcome) < PICTURE_COLORS:
            raise BootError(f"the screen after the login holds {colors(welcome)} colors, "
                            f"fewer than the welcome's picture's {PICTURE_COLORS}")
        print(f"ok: the login as demo shows the welcome ({colors(welcome)} colors)")
        if not blank_bottom(welcome):
            raise BootError(f"the welcome reaches into the screen's last {BLANK} pixel lines, "
                            "so its top may have scrolled off the screen")
        print(f"ok: the welcome and the prompt fit the screen, above its last {BLANK} pixel lines")

        for keys in keys_for(SUDO + "\n"):
            qmp.keys(*keys)
        wait_for(f"the serial console logged no {SUDO_OK!r} after {SUDO!r}",
                 lambda: SUDO_OK.encode() in serial(out), 15 * slow)
        said = SUDO_SAYS.findall(serial(out))
        if said:
            raise BootError(f"sudo -n true says {b' / '.join(said).decode(errors='replace')!r}")
        typed = settled(qmp, out, "sudo", 30 * slow, unlike=(welcome,))
        print(f"ok: sudo gives demo root with no password, and says nothing: {SUDO_OK}")

        qmp.keys("ctrl", "alt", "f2")
        tty2 = settled(qmp, out, "tty2", 30 * slow, unlike=(typed,))
        if not same(tty2, login) or colors(tty2) <= PROMPT_COLORS:
            raise BootError("tty2's screen is not the login prompt that tty1 showed")
        wait_for("the serial console logged no second Display line, for tty2's vtium",
                 lambda: displays(out) >= 2, 10 * slow)
        if size:
            check_size(out, tty2, size)
        print("ok: Ctrl+Alt+F2 shows the second vtium's login prompt on tty2")
        qmp.call("quit")
        qemu.wait(timeout=30)
    finally:
        if qemu.poll() is None:
            qemu.kill()
            qemu.wait()


def main():
    args = sys.argv[1:]
    what = "disk"
    if args and args[0] in ("--ova", "--zip"):
        what = args.pop(0)[2:]
    if len(args) != 2:
        sys.exit("usage: boot_vm.py [--ova | --zip] DISK OUT")
    try:
        check(what, os.path.abspath(args[0]), os.path.abspath(args[1]))
    except BootError as e:
        print(f"FAIL boot: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"ok: the virtual machine boots to the welcome from the {what}")


if __name__ == "__main__":
    main()
