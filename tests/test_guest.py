"""make test: the guest system's own files in guest/, with no network and no
vtium build.

    set-lang   the start script's set-lang writes the keyboard layout and
               the LANG of each locale mode script's language, from the
               language tag a browser gives, and us and C.UTF-8 for any other
               language or none
    conf       the demo's vtium.conf has the one top-level xkb-layout= line
               that set-lang rewrites, each look names a font set the image
               carries, and the image carries the locale data of each LANG
               that set-lang writes; its rules light Virtual-1 and the
               Debian root's framebuffer, and the GPU root's copy turns the
               framebuffer off
    reviewconf the demo's vtium.conf, and the GPU root's copy, set each
               setting of the review's own vtium.conf, font-ligatures=on
               among them; check_image.py's reviewconf check fails on one
               left out, changed or set only in a section
    lang       check_image.py's lang check passes on locale mode scripts
               that agree with set-lang, and fails on one that does not
    welcome    the welcome at login: each greeting's script has a font in
               vtium's default font set, cullet-mono, which the head draws
               with no font named, each greeting names its language,
               the picture goes out as the kitty graphics protocol's chunks,
               every line fits 80 columns and the screen's 48 rows, the
               title's two halves match, and every attribute is reset at the
               end; the line on the screen names each value the system gives
               (its pixels, its columns and rows, its cells, the CPU) and
               leaves out each it does not, on a pseudo-terminal that
               answers vtium's way or not at all; check_image.py's welcome
               check fails on an image without
               the welcome's picture, whose things to try leave out a
               locale mode script, without vtium-demo-help at mode 0755, or
               without the link in the demo user's home that leads to the
               welcome; where the root holds the virtual machine's file, the
               welcome describes the virtual machine, its keyboard and its
               download, says that sudo apt install installs other programs
               where the root has sudo, and names no browser, and the things
               to try, which every root shows, name no browser either; a
               line says that Ctrl with the mouse wheel, Ctrl+= and Ctrl+-
               make text larger or smaller, in the virtual machine alone; on
               the virtual machine's screen of 160 columns and 40 rows,
               1280x720 in its look's 8x18 cells, the welcome
               fits, with the picture in six rows beside two columns of
               greetings and the things to try as a table, which the
               browser's roots and a narrower screen never get
    link       the builder stages the guest's link /home/demo/welcome, in
               the Debian root and in the virtual machine's, and it leads to
               the welcome
    vmconf     guest-vm's vtium.conf is guest's but for its first
               paragraph and the head's look, demo, which names no font, at
               13 points in the virtual machine and 14 in the browser's
               roots, and the builder stages each in its own root
    help       vtium-demo-help runs the welcome with no arguments, as
               /etc/profile does, the welcome's things to try name it, and
               the builder stages it from guest/ so that the image holds it
               at mode 0755
    start      on unkernel's base, the start script runs the kw layer's rc,
               welcome and net, then set-lang, and mounts nothing; busybox
               init's table runs it first and the stop script at the end;
               check_image.py's init check fails on a table that starts a
               program the image lacks; with no kw layer, as in the
               downloadable virtual machine, it mounts the kernel's file
               systems that are not mounted yet, names the machine, brings up
               the loopback and eth0 by DHCP in the background with its DHCP
               script, then runs set-lang
    shells     each guest script whose read takes -t, -d or -n names
               busybox's sh, /usr/bin/busybox, where every root has it, in
               its #! line; check_image.py's scripts check passes on the
               guest's scripts in a root whose /bin/sh is dash, as Debian's
               is, and fails on such a script under /bin/sh and on a #! line
               that names a program the root lacks; with dash and busybox on
               this machine, vtium-demo-video plays a loop under the shell
               its #! line names, as a root runs it, and dash stops it at its
               first read with "Illegal option -t"
    vm         the VM's table, guest-vm/etc/inittab, starts vtium on tty1 and
               on tty2 without switching VTs, and the font service, after the
               start script and before the stop script; check_image.py's vm
               check passes on it and fails on the browser's table, on a
               root with unkernel's name or layer, on one without the
               DHCP script, and on one without the virtual machine's file,
               which the distro check refuses in a browser's root; the
               builder stages that file from guest-vm/ in the virtual
               machine's root alone; the DHCP script gives eth0 the lease's address,
               a default route through its first router and its name
               servers, and brings eth0 up with no address before a lease
    sudo       guest-vm's rule gives the demo user every command with no
               password, and guest-vm's /etc/hosts names the machine;
               check_image.py's sudo check passes on them and on
               sudo as root's setuid program, and fails without the rule,
               on a rule that is not root's at 0440 or asks for a password,
               on a sudo that is not setuid, and on hosts that leave out the
               machine, whose name sudo would warn it cannot resolve; the distro check fails on a
               browser's root with sudo or the rule; the modes check lets
               sudo alone be setuid, in the VM's root alone; the boot check
               types the line that checks sudo and the line that walks the
               review's pages, and tells a welcome that ends above the
               screen's last rows from one that reaches them
    review     vtium-review says which guides run in the image and what the
               others need, refuses to run one that cannot, walks the pages
               that name vtium's acceptance font sets in the demo's, and
               gives the pass 8 seconds for each answer, and walks the links
               page, which needs a mouse, as vtium wrote it in every root,
               the GPU root with its DRM card included;
               in the virtual machine's root its offer of the fonts says
               they come from Debian's archive and names no browser;
               the builder takes the files of vtium's tools/vt that
               vtium-review runs, and check_image.py's review check fails on
               one that differs, is missing or is not vtium's
"""

import base64
import fcntl
import os
import posixpath
import pty
import random
import re
import select
import shutil
import stat
import subprocess
import sys
import struct
import tempfile
import termios
import time
import tty
import unicodedata
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GUEST = os.path.join(REPO, "guest")
sys.path.insert(0, os.path.join(REPO, "build"))
sys.path.insert(0, HERE)
import boot_vm  # noqa: E402
import check_image  # noqa: E402
import demo  # noqa: E402
import flavours  # noqa: E402
import gpu  # noqa: E402
import erofs  # noqa: E402
import root as rootfs  # noqa: E402
import test_root  # noqa: E402

SET_LANG = os.path.join(GUEST, "usr/lib/vtium-demo/set-lang")
VTIUM_CONF = os.path.join(GUEST, "etc/vtium/vtium.conf")
WELCOME = os.path.join(GUEST, "usr/lib/vtium-demo/welcome")
THINGS = os.path.join(GUEST, "usr/share/vtium-demo/things-to-try")
REVIEW = os.path.join(GUEST, "usr/bin/vtium-review")
HELP = os.path.join(GUEST, "usr/bin/vtium-demo-help")
WELCOME_LINK = os.path.join(GUEST, "home/demo/welcome")
VIRTUAL_MACHINE = os.path.join(REPO, "guest-vm", "usr/share/vtium-demo/virtual-machine")

# What vtium's locale mode scripts in tools/vt/locale name: the language,
# then the LANG the script sets and the keyboard layout it names. make check
# reads them from the scripts themselves.
LOCALES = {
    "ar": ("ar_EG.UTF-8", "ara"),
    "de": ("de_DE.UTF-8", "de"),
    "he": ("he_IL.UTF-8", "il"),
    "hi": ("hi_IN.UTF-8", "in"),
    "ja": ("ja_JP.UTF-8", "jp"),
}


def read(path):
    with open(path, "rb") as f:
        return f.read()


def locale_script(lang, locale, layout):
    """A locale mode script with the lines check_image.py reads, as vtium's
    scripts write them."""
    return (f"if command vtium-config use-frit noto-{lang}; then\n"
            f"\texport LANG={locale}\n"
            f"\techo 'For the layout, set xkb-layout = {layout} in vtium.conf and start vtium again.'\n"
            "fi\n").encode()


def image(scripts=None, **files):
    """The entries of an image with the guest's set-lang, vtium.conf,
    welcome and things to try, the welcome's picture, vtium-demo-help at
    mode 0755, the locale mode scripts scripts (lang -> bytes), and files
    (path -> bytes) in place of or beside those."""
    if scripts is None:
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
    data = {check_image.SET_LANG: read(SET_LANG), check_image.VTIUM_CONF: read(VTIUM_CONF),
            check_image.WELCOME: read(WELCOME), check_image.THINGS: read(THINGS),
            check_image.welcome_picture(read(WELCOME).decode()): png(4, 2)}
    data.update({f"{check_image.LOCALE_SCRIPTS}/{lang}.sh": text for lang, text in scripts.items()})
    data.update({path.replace("__", "/"): text for path, text in files.items()})
    return [erofs.Entry(path, "file", 0o644, data=text) for path, text in data.items()] + \
        [erofs.Entry(check_image.HELP, "file", 0o755, data=read(HELP)),
         erofs.Entry(check_image.WELCOME_LINK, "link", 0o777, target=os.readlink(WELCOME_LINK))]


class SetLangTest(unittest.TestCase):
    def run_set_lang(self, cmdline):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [os.path.join(tmp, n) for n in ("cmdline", "vtium.conf", "locale.conf")]
            with open(paths[0], "w") as f:
                f.write(cmdline)
            shutil.copyfile(VTIUM_CONF, paths[1])
            os.chmod(paths[1], 0o640)
            subprocess.run(["sh", SET_LANG, *paths], check=True, capture_output=True)
            with open(paths[1]) as f:
                conf = f.read()
            with open(paths[2]) as f:
                locale = f.read()
            self.assertEqual(stat.S_IMODE(os.stat(paths[1]).st_mode), 0o640, "vtium.conf kept its mode")
        return conf, locale

    def assert_sets(self, cmdline, locale, layout):
        conf, written = self.run_set_lang(cmdline)
        self.assertEqual(written, f"LANG={locale}\n", cmdline)
        with open(VTIUM_CONF) as f:
            want = re.sub(r"(?m)^xkb-layout=.*$", f"xkb-layout={layout}", f.read())
        self.assertEqual(conf, want, cmdline)

    def test_each_locale_script_language(self):
        for lang, (locale, layout) in LOCALES.items():
            self.assert_sets(f"console=hvc0 vtium.demo.lang={lang} quiet\n", locale, layout)

    def test_a_tag_with_a_region(self):
        for tag, lang in [("ar-SA", "ar"), ("de-AT", "de"), ("he-IL", "he"), ("hi-IN", "hi"),
                          ("ja-JP", "ja"), ("DE-de", "de"), ("ja_JP", "ja")]:
            self.assert_sets(f"vtium.demo.lang={tag}", *LOCALES[lang])

    def test_hebrew_by_its_old_code(self):
        self.assert_sets("vtium.demo.lang=iw-IL", *LOCALES["he"])

    def test_any_other_language_or_none(self):
        for cmdline in ["vtium.demo.lang=en-US", "vtium.demo.lang=fr", "vtium.demo.lang=",
                        "quiet", "", "vtium.demo.lang=dee", "vtium.demo.lang=de;reboot",
                        "vtium.demo.lang=*", "vtium.demo.lang=$(reboot)"]:
            self.assert_sets(cmdline, "C.UTF-8", "us")

    def test_the_last_tag_wins(self):
        self.assert_sets("vtium.demo.lang=de vtium.demo.lang=ja", *LOCALES["ja"])


class ConfTest(unittest.TestCase):
    def test_one_top_level_layout_line(self):
        with open(VTIUM_CONF) as f:
            text = f.read()
        top = text.split("\n[", 1)[0]
        self.assertEqual(re.findall(r"(?m)^xkb-layout=.*$", top), ["xkb-layout=us"])
        self.assertEqual(re.findall(r"(?m)^xkb-layout=.*$", text), ["xkb-layout=us"])

    def test_each_look_names_a_font_set_the_image_carries(self):
        with open(VTIUM_CONF) as f:
            names = re.findall(r"(?m)^font-name = (\S+)$", f.read())
        self.assertTrue(names)
        ours = {n[:-7] for n in os.listdir(os.path.join(GUEST, "etc/vtium/fonts")) if n.endswith(".vtfrit")}
        for name in names:
            self.assertIn(name, ours | set(demo.FRITS.split()), name)

    def test_each_image_routes_the_head_to_one_display(self):
        # The Debian root keeps the guest's rules, whose last display rule
        # lights its framebuffer; the GPU root's copy turns that display
        # off, so only Virtual-1 is lit.
        with open(VTIUM_CONF, "rb") as f:
            data = f.read()
        rules = lambda text: re.findall(r"(?m)^display .*$", text.decode())
        self.assertEqual(rules(data), ["display connector:platform-kwvirtio.0/Virtual-1 -> demo",
                                       "display * -> demo"])
        self.assertEqual(rules(gpu.vtium_conf(data, self.fail)),
                         ["display connector:platform-kwvirtio.0/Virtual-1 -> demo",
                          "display * -> off"])

    def test_the_gpu_copy_needs_the_cpu_rule_once(self):
        def die(message):
            raise RuntimeError(message)
        for data in (b"[rules]\n", b"display * -> demo\ndisplay * -> demo\n"):
            with self.assertRaises(RuntimeError):
                gpu.vtium_conf(data, die)

    def test_the_image_has_each_locale(self):
        # glibc names a locale's folder with the codeset in lower case and
        # no hyphen, or with none for a locale of one codeset.
        folders = set(demo.LOCALES) | {"C.utf8"}
        for locale in [v[0] for v in LOCALES.values()] + ["C.UTF-8"]:
            name, codeset = locale.split(".")
            self.assertTrue({f"{name}.utf8", name} & folders, locale)


# The review's own vtium.conf, vtium's tools/vt/config/vtium.conf, as
# alpha.13 and later write it, cut to its settings and one comment.
REVIEW_CONF = ("# vtium's config for the VT review\n"
               "font-ligatures=on\n\n# The Looks sizes page\nallow-window-ops\n")


class ReviewConfTest(unittest.TestCase):
    """The demo's vtium.conf sets what the review's own vtium.conf sets, so
    that the review's pages, which run in the demo's vtium, draw as they
    do under make vt-accept: the ligatures page's JetBrains Mono joins its
    operators only while font-ligatures is on."""

    def check(self, conf, review=REVIEW_CONF):
        with tempfile.TemporaryDirectory() as src:
            path = os.path.join(src, check_image.REVIEW_CONF)
            os.makedirs(os.path.dirname(path))
            with open(path, "w") as f:
                f.write(review)
            entries = [erofs.Entry("etc/vtium", "dir", 0o755),
                       erofs.Entry(check_image.VTIUM_CONF, "file", 0o644, data=conf)]
            return check_image.check_reviewconf(entries, src)

    def test_each_image_sets_the_review_confs_settings(self):
        data = read(VTIUM_CONF)
        self.assertEqual(self.check(data), [])
        self.assertEqual(self.check(gpu.vtium_conf(data, self.fail)), [])

    def test_the_check_fails_on_a_setting_left_out_or_changed(self):
        failures = self.check(b"version = 1\n")
        self.assertEqual(len(failures), 2)
        self.assertIn("font-ligatures=on", failures[0])
        self.assertIn("allow-window-ops", failures[1])
        failures = self.check(b"font-ligatures=off\nallow-window-ops\n")
        self.assertEqual(len(failures), 1)
        self.assertIn("(it has font-ligatures=off)", failures[0])
        # A setting in a section is not the top level's.
        self.assertEqual(len(self.check(b"allow-window-ops\n[look a]\nfont-ligatures=on\n")), 1)
        self.assertEqual(self.check(b"version = 1\n", review="# nothing set\n"), [])

    def test_the_check_fails_without_the_review_conf(self):
        with tempfile.TemporaryDirectory() as src:
            self.assertEqual(len(check_image.check_reviewconf([], src)), 1)


class LangCheckTest(unittest.TestCase):
    def test_agreeing_scripts_pass(self):
        self.assertEqual(check_image.check_lang(image(), None), [])

    def test_fails_on_a_script_with_another_layout(self):
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
        scripts["de"] = locale_script("de", "de_DE.UTF-8", "ch")
        failures = check_image.check_lang(image(scripts), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("vtium.demo.lang=de", failures[0])

    def test_fails_on_a_script_set_lang_does_not_know(self):
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
        scripts["fr"] = locale_script("fr", "fr_FR.UTF-8", "fr")
        failures = check_image.check_lang(image(scripts), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("vtium.demo.lang=fr", failures[0])

    def test_fails_on_a_script_it_cannot_read(self):
        failures = check_image.check_lang(image({"de": b"echo hello\n"}), None)
        self.assertEqual(len(failures), 1)


def png(width, height):
    """A PNG picture of width by height grey pixels of a fixed noise, which
    compresses badly, so that the picture is larger than one kitty chunk."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    noise = random.Random(1)
    rows = b"".join(b"\0" + noise.randbytes(width) for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


# The fonts of vtium's default font set, cullet-mono, which the head draws
# since its look names no font, that draw the welcome's text: for each range
# of characters, its script and the frit line that adds the font. Cullet
# Mono has the Latin, Greek, Cyrillic and Hebrew letters, the bullet and the
# arrow; fc-query finds each of these ranges in the CulletMono-Regular.ttf
# of vtium's alpha.14 candidate, c6365e9d4. GNU Unifont, the unifont layer,
# draws Arabic, Devanagari, kana, Han and Hangul. vtium's own
# crates/vtium-config/frits/console/cullet-mono.vtfrit holds these lines, and
# make check's defaultfont check finds the set with both layers in each
# root. A character outside these ranges fails the test until its font is
# checked and added here.
CULLET_MONO = "source=outline:/usr/share/vtium/fonts/CulletMono-Regular.ttf"
DEFAULT_FRIT_LINES = {CULLET_MONO, "layer=noto-emoji", "layer=unifont"}
SCRIPT_FONTS = [
    (0x0020, 0x007E, "Latin", CULLET_MONO),
    (0x00A0, 0x017F, "Latin", CULLET_MONO),
    (0x0384, 0x03CE, "Greek", CULLET_MONO),
    (0x0400, 0x045F, "Cyrillic", CULLET_MONO),
    (0x05D0, 0x05EA, "Hebrew", CULLET_MONO),
    (0x2022, 0x2022, "the bullet", CULLET_MONO),
    (0x2192, 0x2192, "the arrow", CULLET_MONO),
    (0x0600, 0x06FF, "Arabic", "layer=unifont"),
    (0x0900, 0x097F, "Devanagari", "layer=unifont"),
    (0x3040, 0x30FF, "Japanese kana", "layer=unifont"),
    (0x4E00, 0x9FFF, "Chinese characters", "layer=unifont"),
    (0xAC00, 0xD7AF, "Korean hangul", "layer=unifont"),
    (0x1F300, 0x1FAFF, "emoji", "layer=noto-emoji"),
]


def system(folder, framebuffer="1024,912\n", render_node=False, vm=False):
    """A ROOT for the welcome in folder: the kernel's framebuffer with the
    size framebuffer gives in sysfs (none when it is None), a GPU render
    node when render_node is true, and the virtual machine's file when vm
    is true."""
    if vm:
        os.makedirs(os.path.join(folder, "usr/share/vtium-demo"))
        shutil.copy(VIRTUAL_MACHINE, os.path.join(folder, "usr/share/vtium-demo"))
    if framebuffer is not None:
        os.makedirs(os.path.join(folder, "sys/class/graphics/fb0"))
        with open(os.path.join(folder, "sys/class/graphics/fb0/virtual_size"), "w") as f:
            f.write(framebuffer)
    if render_node:
        os.makedirs(os.path.join(folder, "dev/dri"))
        open(os.path.join(folder, "dev/dri/renderD128"), "w").close()
    return folder


def run_welcome(picture, things=THINGS, root="/nonexistent"):
    """The bytes the welcome writes, given the picture, the things to try and
    the system's ROOT, with no terminal to ask."""
    done = subprocess.run(["bash", WELCOME, picture, things, root], stdin=subprocess.DEVNULL,
                          check=True, capture_output=True, timeout=30)
    assert done.stderr == b"", done.stderr
    return done.stdout


# vtium's answers to the welcome's two questions, as alpha.13 gives them on
# the demo's screen at 14 points: the cell is 19 pixels tall and 8 wide
# (CSI 16 t), and the text area 48 rows of 128 columns (CSI 18 t).
CELL = (b"\x1b[16t", b"\x1b[6;19;8t")
GRID = (b"\x1b[18t", b"\x1b[8;48;128t")


def run_welcome_on_terminal(picture, root, answers=(CELL, GRID)):
    """The bytes the welcome writes on a pseudo-terminal that answers each
    question in answers, a pair of what the welcome writes and the reply,
    once the welcome has written it; the terminal answers nothing else.
    The terminal is raw, so the bytes are the welcome's own."""
    master, slave = pty.openpty()
    tty.setraw(slave)
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(["bash", WELCOME, picture, THINGS, root], stdin=slave, stdout=slave,
                                stderr=err)
        os.close(slave)
        out, waiting = b"", list(answers)
        try:
            while select.select([master], [], [], 30)[0]:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the welcome has ended and closed the terminal
                    break
                if not chunk:
                    break
                out += chunk
                for question, reply in list(waiting):
                    if question in out:
                        os.write(master, reply)
                        waiting.remove((question, reply))
            assert proc.wait(timeout=30) == 0
        finally:
            os.close(master)
            if proc.poll() is None:
                proc.kill()
        err.seek(0)
        assert err.read() == b""
    return out


def screen_lines(out):
    """The text of the welcome's two lines after the explanation: the line
    on the demo and the line on the screen, or the empty string where the
    welcome leaves the second out."""
    _, rows = screen(out)
    texts = [r["text"] for r in rows]
    at = next(i for i, text in enumerate(texts) if text.startswith("This demo"))
    return texts[at], texts[at + 1]


def screen(out):
    """The welcome's output as a console draws it: the kitty commands it
    sends, and for each row the line size (2 after ESC # 3, 4 or 6), the
    text with the escape sequences taken out, the columns it reaches, and
    the characters written over others on that row.
    A character that East Asian width calls wide takes two columns, and a
    combining mark none."""
    text = out.decode("utf-8")
    rows, apcs, row, col = {}, [], 0, 0
    line = lambda: rows.setdefault(row, {"size": 1, "text": "", "reach": 0, "cells": set(),  # noqa: E731
                                         "overwritten": ""})
    i = 0
    while i < len(text):
        c = text[i]
        if text.startswith("\x1b_", i):
            end = text.index("\x1b\\", i)
            apcs.append(text[i + 2:end])
            i = end + 2
            continue
        if text.startswith("\x1b[", i):
            m = re.compile(r"\x1b\[([0-9:;?]*)([@-~])").match(text, i)
            arg = int(m.group(1)) if m.group(1).isdigit() else 1
            if m.group(2) == "G":
                col = arg - 1
            elif m.group(2) == "A":
                row -= arg
            i = m.end()
            continue
        if text.startswith("\x1b#", i):
            line()["size"] = 2 if text[i + 2] in "346" else 1
            i += 3
            continue
        self_check = c != "\x1b"
        assert self_check, f"an escape sequence the test does not read at {text[i:i + 10]!r}"
        if c == "\n":
            line()
            row, col = row + 1, 0
        else:
            width = 0 if unicodedata.combining(c) or unicodedata.category(c) == "Mn" else \
                2 if unicodedata.east_asian_width(c) in "WF" else 1
            entry = line()
            cells = set(range(col, col + width))
            if cells & entry["cells"]:
                entry["overwritten"] += c
            entry["cells"] |= cells
            col += width
            entry["text"] += c
            entry["reach"] = max(entry["reach"], col * entry["size"])
        i += 1
    return apcs, [rows.get(r, {"size": 1, "text": "", "reach": 0, "overwritten": ""})
                  for r in range(row + 1)]


class WelcomeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.picture = os.path.join(tmp.name, "picture.png")
        with open(self.picture, "wb") as f:
            f.write(png(300, 200))
        self.out = run_welcome(self.picture, root=system(os.path.join(tmp.name, "root")))
        with open(WELCOME, encoding="utf-8") as f:
            self.greetings = re.findall(r"(?m)^\t'([^|']+)\|([^']+)'$",
                                        f.read().split("greetings=(", 1)[1].split(")", 1)[0])

    def test_each_character_has_a_font_in_the_default_font_set(self):
        with open(VTIUM_CONF, encoding="utf-8") as f:
            sections = check_image.conf_sections(f.read())
        look = sections[("head", "demo")]["look"]
        self.assertNotIn("font-name", sections[("look", look)], "the head's look names a font")
        self.assertNotIn("font-name", sections[("", "")], "vtium.conf names a font")
        frit, lines = check_image.DEFAULT_FRIT, DEFAULT_FRIT_LINES
        _, rows = screen(self.out)
        with open(THINGS, encoding="utf-8") as f:
            things = f.read()
        for c in sorted(set("".join(r["text"] for r in rows)) - set(things) - {" "}):
            if unicodedata.combining(c) or unicodedata.category(c) == "Mn":
                continue
            found = [(script, need) for lo, hi, script, need in SCRIPT_FONTS if lo <= ord(c) <= hi]
            self.assertTrue(found, f"{c!r} U+{ord(c):04X} is in no script the test knows a font for")
            script, need = found[0]
            self.assertIn(need, lines, f"{c!r} ({script}) needs {need} in {frit}.vtfrit")

    def test_each_greeting_names_its_language(self):
        self.assertGreaterEqual(len(self.greetings), 10)
        languages = [lang for _, lang in self.greetings]
        self.assertEqual(len(set(languages)), len(languages))
        for greeting, lang in self.greetings:
            self.assertRegex(lang, r"^[A-Z][a-z]+$")
            self.assertIn(greeting.encode(), self.out)
            self.assertIn(lang.encode(), self.out)
        right_to_left = [g for g, _ in self.greetings
                         if any(unicodedata.bidirectional(c) in ("R", "AL") for c in g)]
        self.assertTrue(right_to_left, "no greeting is written right to left")

    def test_each_line_fits_80_columns_and_the_screen_48_rows_and_writes_over_nothing(self):
        _, rows = screen(self.out)
        for r in rows:
            self.assertLessEqual(r["reach"], 80, r["text"])
            self.assertEqual(r["overwritten"], "", r["text"])
        # The prompt takes the row after the last.
        self.assertLessEqual(len(rows), 48)

    def test_the_title_is_two_halves_of_one_double_height_line(self):
        text = self.out.decode()
        top = re.findall(r"\x1b#3(.*)\n", text)
        bottom = re.findall(r"\x1b#4(.*)\n", text)
        self.assertEqual(len(top), 1)
        self.assertEqual(top, bottom)
        self.assertNotIn("\x1b#6", text)

    def test_every_attribute_is_reset_at_the_end(self):
        self.assertTrue(self.out.endswith(b"\x1b[0m"))
        self.assertNotIn(b"\x1b[?2026h", self.out)

    def test_the_picture_goes_out_in_kitty_chunks(self):
        apcs, _ = screen(self.out)
        self.assertGreater(len(apcs), 1)
        keys = [dict(kv.split("=") for kv in a[1:].split(";")[0].split(",")) for a in apcs]
        self.assertEqual({k: keys[0][k] for k in "atfqC"},
                         {"a": "T", "t": "d", "f": "100", "q": "2", "C": "1"})
        self.assertEqual([k["m"] for k in keys], ["1"] * (len(keys) - 1) + ["0"])
        self.assertEqual([set(k) for k in keys[1:]], [{"m"}] * (len(keys) - 1))
        payloads = [a.split(";", 1)[1] for a in apcs]
        self.assertTrue(all(len(p) <= 4096 for p in payloads))
        with open(self.picture, "rb") as f:
            self.assertEqual(base64.b64decode("".join(payloads)), f.read())

    def test_without_its_picture_it_still_greets(self):
        out = run_welcome(os.path.join(os.path.dirname(self.picture), "none.png"))
        apcs, rows = screen(out)
        self.assertEqual(apcs, [])
        for greeting, _ in self.greetings:
            self.assertIn(greeting.encode(), out)

    def test_it_prints_the_things_to_try(self):
        with open(THINGS, "rb") as f:
            self.assertIn(f.read(), self.out)


class WelcomeScreenTest(unittest.TestCase):
    """The welcome's line on the screen, with each value the running system
    gives and without each it does not."""

    DEMO_CPU = "This demo is a small Linux system in your browser, where vtium draws on the CPU."
    DEMO = "This demo is a small Linux system in your browser."
    KEYBOARD = "The keyboard layout follows your browser's language."

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.picture = os.path.join(tmp.name, "picture.png")
        with open(self.picture, "wb") as f:
            f.write(png(30, 20))

    def root(self, name, **kw):
        return system(os.path.join(self.tmp, name), **kw)

    def test_every_value(self):
        out = run_welcome_on_terminal(self.picture, self.root("r"))
        self.assertEqual(screen_lines(out), (
            self.DEMO_CPU, "Its screen is 1024×912 pixels: 128 columns and 48 rows of 8×19 cells."))

    def test_without_the_framebuffer(self):
        out = run_welcome_on_terminal(self.picture, self.root("r", framebuffer=None))
        self.assertEqual(screen_lines(out), (
            self.DEMO_CPU, "Its screen has 128 columns and 48 rows of 8×19 cells."))

    def test_with_a_framebuffer_size_it_cannot_read(self):
        out = run_welcome_on_terminal(self.picture, self.root("r", framebuffer="1024x912\n"))
        self.assertEqual(screen_lines(out), (
            self.DEMO_CPU, "Its screen has 128 columns and 48 rows of 8×19 cells."))

    def test_without_the_grid(self):
        out = run_welcome_on_terminal(self.picture, self.root("r"), answers=[CELL])
        self.assertEqual(screen_lines(out), (self.DEMO_CPU, "Its screen is 1024×912 pixels, in 8×19 cells."))

    def test_without_the_cell(self):
        out = run_welcome_on_terminal(self.picture, self.root("r"), answers=[GRID])
        self.assertEqual(screen_lines(out), (
            self.DEMO_CPU, "Its screen is 1024×912 pixels: 128 columns and 48 rows."))

    def test_with_the_cell_alone(self):
        out = run_welcome_on_terminal(self.picture, self.root("r", framebuffer=None), answers=[CELL])
        self.assertEqual(screen_lines(out), (self.DEMO_CPU, "Its screen has cells of 8×19 pixels."))

    def test_with_an_answer_it_cannot_read(self):
        out = run_welcome_on_terminal(self.picture, self.root("r"),
                                      answers=[(b"\x1b[16t", b"\x1b[6;19;xt"), GRID])
        self.assertEqual(screen_lines(out), (
            self.DEMO_CPU, "Its screen is 1024×912 pixels: 128 columns and 48 rows."))

    def test_on_a_terminal_that_never_answers(self):
        start = time.monotonic()
        out = run_welcome_on_terminal(self.picture, self.root("r"), answers=[])
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(screen_lines(out), (self.DEMO_CPU, "Its screen is 1024×912 pixels."))

    def test_without_a_terminal_it_asks_nothing(self):
        out = run_welcome(self.picture, root=self.root("r"))
        self.assertNotIn(b"\x1b[16t", out)
        self.assertNotIn(b"\x1b[18t", out)
        self.assertEqual(screen_lines(out), (self.DEMO_CPU, "Its screen is 1024×912 pixels."))

    def test_without_any_value_the_line_is_left_out(self):
        out = run_welcome(self.picture, root=self.root("r", framebuffer=None))
        self.assertEqual(screen_lines(out), (self.DEMO_CPU, self.KEYBOARD))
        self.assertNotIn(b"Its screen", out)

    def test_the_keyboard_layout_follows_the_screen(self):
        out = run_welcome(self.picture, root=self.root("r"))
        _, rows = screen(out)
        texts = [r["text"] for r in rows]
        at = texts.index(self.DEMO_CPU)
        self.assertEqual(texts[at + 1:at + 3], ["Its screen is 1024×912 pixels.", self.KEYBOARD])

    def test_with_a_render_node_it_names_no_drawing_path(self):
        out = run_welcome_on_terminal(self.picture, self.root("r", render_node=True))
        self.assertEqual(screen_lines(out), (
            self.DEMO, "Its screen is 1024×912 pixels: 128 columns and 48 rows of 8×19 cells."))

    def test_the_widest_values_fit_80_columns(self):
        out = run_welcome_on_terminal(self.picture, self.root("r", framebuffer="3840,2160\n"), answers=[
            (b"\x1b[16t", b"\x1b[6;32;16t"), (b"\x1b[18t", b"\x1b[8;135;480t")])
        self.assertEqual(screen_lines(out)[1],
                         "Its screen is 3840×2160 pixels: 480 columns and 135 rows of 16×32 cells.")
        _, rows = screen(out.replace(b"\x1b[16t\x1b[18t", b""))
        for r in rows:
            self.assertLessEqual(r["reach"], 80, r["text"])
        self.assertLessEqual(len(rows), 48)


class WelcomeCheckTest(unittest.TestCase):
    def test_passes_on_the_guest(self):
        self.assertEqual(check_image.check_welcome(image(), None), [])

    def test_fails_on_a_script_it_leaves_out(self):
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
        scripts["fr"] = locale_script("fr", "fr_FR.UTF-8", "fr")
        failures = check_image.check_welcome(image(scripts), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("fr.sh", failures[0])

    def test_fails_without_the_picture(self):
        entries = [e for e in image() if e.path != check_image.welcome_picture(read(WELCOME).decode())]
        failures = check_image.check_welcome(entries, None)
        self.assertEqual(len(failures), 1)
        self.assertIn("picture", failures[0])

    def test_fails_without_the_help(self):
        failures = check_image.check_welcome([e for e in image() if e.path != check_image.HELP], None)
        self.assertEqual(failures, [f"the image has no /{check_image.HELP}"])

    def test_fails_on_a_help_nobody_may_run(self):
        entries = [e for e in image() if e.path != check_image.HELP] + \
            [erofs.Entry(check_image.HELP, "file", 0o644, data=read(HELP))]
        failures = check_image.check_welcome(entries, None)
        self.assertEqual(failures, [f"/{check_image.HELP} is mode 0644, not 0755"])

    def test_things_to_try_fit_an_80_column_console(self):
        with open(THINGS, encoding="utf-8") as f:
            for line in f:
                self.assertLessEqual(len(line.rstrip("\n")), 80, line)

    def test_fails_without_the_link_in_the_home(self):
        entries = [e for e in image() if e.path != check_image.WELCOME_LINK]
        self.assertEqual(check_image.check_welcome(entries, None),
                         [f"the image has no link /{check_image.WELCOME_LINK}"])
        entries.append(erofs.Entry(check_image.WELCOME_LINK, "file", 0o644, data=read(WELCOME)))
        self.assertEqual(check_image.check_welcome(entries, None),
                         [f"the image has no link /{check_image.WELCOME_LINK}"])

    def test_fails_on_a_link_that_leads_elsewhere(self):
        for target in ("/" + check_image.THINGS, "../../usr/lib/vtium-demo/nothing", "welcome"):
            entries = [e for e in image() if e.path != check_image.WELCOME_LINK] + \
                [erofs.Entry(check_image.WELCOME_LINK, "link", 0o777, target=target)]
            self.assertEqual(check_image.check_welcome(entries, None),
                             [f"/{check_image.WELCOME_LINK} leads to {target}, not to /{check_image.WELCOME}"])

    def test_passes_on_an_absolute_link(self):
        entries = [e for e in image() if e.path != check_image.WELCOME_LINK] + \
            [erofs.Entry(check_image.WELCOME_LINK, "link", 0o777, target="/" + check_image.WELCOME)]
        self.assertEqual(check_image.check_welcome(entries, None), [])

    def test_things_to_try_name_no_browser(self):
        # Every root shows them, the virtual machine's too.
        self.assertNotIn(b"browser", read(THINGS))


class WelcomeLinkTest(unittest.TestCase):
    """The link welcome in the demo user's home, as the builder stages it."""

    def stage(self, overlay=None):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        stage = demo.Stage(test_root.debian_root(tmp))
        rootfs.stage_guest(stage, GUEST, overlay=overlay)
        return stage

    def test_the_image_holds_a_link_to_the_welcome(self):
        for overlay in (None, GUEST_VM):
            stage = self.stage(overlay)
            path = stage.path(check_image.WELCOME_LINK)
            self.assertTrue(os.path.islink(path), overlay)
            self.assertEqual(stage.component.get(check_image.WELCOME_LINK), "vtium-demo")
            # It leads to the welcome inside the image's root.
            self.assertEqual(os.path.realpath(path), os.path.realpath(stage.path(check_image.WELCOME)))
            self.assertEqual(posix_join(os.path.dirname("/" + check_image.WELCOME_LINK), os.readlink(path)),
                             "/" + check_image.WELCOME)

    def test_only_the_virtual_machine_holds_its_file(self):
        self.assertFalse(os.path.lexists(self.stage().path(check_image.VIRTUAL_MACHINE)))
        self.assertTrue(os.path.isfile(self.stage(GUEST_VM).path(check_image.VIRTUAL_MACHINE)))


class VmConfTest(unittest.TestCase):
    """guest-vm's vtium.conf, the virtual machine's, against guest's, the
    browser roots'."""

    VM_CONF = os.path.join(REPO, "guest-vm", check_image.VTIUM_CONF)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def without_the_vms_own(self, text):
        """text's paragraphs, but for the first paragraph of its first
        comment and the comment and font-size of the look demo."""
        blocks = text.split("\n\n")
        blocks[0] = blocks[0].split("\n#\n", 1)[1]
        [at] = [n for n, b in enumerate(blocks) if "\n[look demo]\n" in b]
        blocks[at] = [line for line in blocks[at].splitlines()
                      if not line.startswith("#") and not line.startswith("font-size")]
        return blocks

    def size(self, text):
        """The font-size of the look demo, which the head uses and which
        names no font."""
        self.assertIn("\n[head demo]\nlook = demo\n", text)
        self.assertEqual(check_image.conf_sections(text)[("look", "demo")].keys(), {"font-size"})
        return re.search(r"\n\[look demo\]\n(?:[^[\n].*\n)*?font-size = (\S+)\n", text).group(1)

    def test_it_is_the_guests_but_for_the_heads_size(self):
        self.assertEqual(self.without_the_vms_own(self.read(self.VM_CONF)),
                         self.without_the_vms_own(self.read(VTIUM_CONF)),
                         "guest-vm/etc/vtium/vtium.conf differs from guest/'s in more than the look demo's "
                         "size and comment; make the change in both")

    def test_the_head_is_13_points_in_the_vm_and_14_in_the_browser(self):
        self.assertEqual(self.size(self.read(self.VM_CONF)), "13")
        self.assertEqual(self.size(self.read(VTIUM_CONF)), "14")

    def test_each_root_gets_its_own(self):
        for overlay, want in ((None, VTIUM_CONF), (GUEST_VM, self.VM_CONF)):
            tmp = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, tmp)
            stage = demo.Stage(test_root.debian_root(tmp))
            rootfs.stage_guest(stage, GUEST, overlay=overlay)
            self.assertEqual(self.read(stage.path(check_image.VTIUM_CONF)), self.read(want), overlay)
        self.assertEqual(stat.S_IMODE(os.stat(self.VM_CONF).st_mode), 0o644)


def posix_join(base, target):
    """Where the link target in the folder base leads, as a path."""
    return posixpath.normpath(posixpath.join(base, target))


class WelcomeVmTest(unittest.TestCase):
    """The welcome in the virtual machine's root, which holds the file the
    browser's roots lack."""

    DEMO_CPU = "This demo runs Debian 13 in a virtual machine, where vtium draws on the CPU."
    KEYBOARD = "The keyboard layout is English (US)."
    ZOOM = "Ctrl with the mouse wheel, or Ctrl+= and Ctrl+-, makes text larger or smaller."

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def welcome(self, vm=True, apt=False):
        root = system(tempfile.mkdtemp(dir=self.tmp), vm=vm)
        if apt:
            os.makedirs(os.path.join(root, "usr/bin"))
            with open(os.path.join(root, "usr/bin/apt-get"), "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(os.path.join(root, "usr/bin/apt-get"), 0o755)
            os.makedirs(os.path.join(root, "usr/share/vtium-demo"), exist_ok=True)
            shutil.copy(os.path.join(GUEST, "usr/share/vtium-demo/review-fonts.tsv"),
                        os.path.join(root, "usr/share/vtium-demo"))
        return run_welcome("/nonexistent.png", root=root)

    def texts(self, out):
        _, rows = screen(out)
        return [r["text"] for r in rows]

    def test_it_describes_the_virtual_machine(self):
        texts = self.texts(self.welcome())
        at = texts.index(self.DEMO_CPU)
        self.assertEqual(texts[at + 1:at + 4], ["Its screen is 1024×912 pixels.", self.ZOOM, self.KEYBOARD])

    def test_it_names_the_download_from_debians_archive(self):
        texts = self.texts(self.welcome(apt=True))
        self.assertIn("vtium-review offers its fonts: 81 MB from Debian's archive.", texts)

    def test_it_names_no_browser(self):
        for apt in (False, True):
            self.assertNotIn(b"browser", self.welcome(apt=apt))
            self.assertNotIn(b"this site", self.welcome(apt=apt))

    def test_the_browsers_roots_keep_their_own_lines(self):
        out = self.welcome(vm=False, apt=True)
        texts = self.texts(out)
        self.assertIn(WelcomeScreenTest.DEMO_CPU, texts)
        self.assertIn(WelcomeScreenTest.KEYBOARD, texts)
        self.assertNotIn(b"virtual machine", out)
        # In the browser, Ctrl with the wheel zooms the page.
        self.assertNotIn(b"mouse wheel", out)

    def test_it_fits_80_columns_and_the_screens_48_rows(self):
        _, rows = screen(self.welcome(apt=True))
        for r in rows:
            self.assertLessEqual(r["reach"], 80, r["text"])
        # The last row is the cursor's, where the prompt goes.
        self.assertLessEqual(len(rows), 48)


# vtium's answers on the virtual machine's screen of 1280x720 pixels, in its
# look (guest-vm's vtium.conf): cells of 8x18 pixels, and 40 rows of 160
# columns, as vtium drew them on QEMU's virtio-vga. 1366x768 and 1024x768
# give 40 rows too, of 8x19 cells.
VM_CELL = (b"\x1b[16t", b"\x1b[6;18;8t")
VM_GRID = (b"\x1b[18t", b"\x1b[8;40;160t")


class WelcomeVmScreenTest(unittest.TestCase):
    """The welcome on the virtual machine's own screen: the picture and the
    greetings take six rows, the things to try form a table, and the welcome
    with its prompt fits the 40 rows of 1280x720; and the sudo line."""

    SUDO = "sudo apt install NAME installs other programs from Debian."

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.picture = os.path.join(self.tmp, "picture.png")
        with open(self.picture, "wb") as f:
            f.write(png(300, 200))

    def root(self, vm=True, sudo=True):
        root = system(tempfile.mkdtemp(dir=self.tmp), framebuffer="1280,720\n", vm=vm)
        os.makedirs(os.path.join(root, "usr/bin"))
        for name in ("apt-get", "sudo") if sudo else ("apt-get",):
            with open(os.path.join(root, "usr/bin", name), "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(os.path.join(root, "usr/bin", name), 0o755)
        os.makedirs(os.path.join(root, "usr/share/vtium-demo"), exist_ok=True)
        shutil.copy(os.path.join(GUEST, "usr/share/vtium-demo/review-fonts.tsv"),
                    os.path.join(root, "usr/share/vtium-demo"))
        return root

    def welcome(self, root, answers=(VM_CELL, VM_GRID)):
        out = run_welcome_on_terminal(self.picture, root, answers=answers)
        return out.replace(b"\x1b[16t\x1b[18t", b"")

    def test_it_fits_the_vms_160_columns_and_40_rows(self):
        apcs, rows = screen(self.welcome(self.root()))
        for r in rows:
            self.assertLessEqual(r["reach"], 160, r["text"])
            self.assertEqual(r["overwritten"], "", r["text"])
        # The last row is the prompt's; nothing scrolls off the top, and
        # two rows or more stay blank below it, as the boot check wants.
        self.assertLessEqual(len(rows), 38)
        self.assertEqual(rows[0]["text"].strip(), "Welcome to vtium")
        self.assertTrue(apcs)
        texts = [r["text"] for r in rows]
        at = texts.index("Its screen is 1280×720 pixels: 160 columns and 40 rows of 8×18 cells.")
        self.assertEqual(texts[at + 1], WelcomeVmTest.ZOOM)

    def test_the_picture_takes_six_rows_beside_two_columns_of_greetings(self):
        apcs, rows = screen(self.welcome(self.root()))
        keys = dict(kv.split("=") for kv in apcs[0][1:].split(";")[0].split(","))
        self.assertEqual((keys["c"], keys["r"]), ("13", "6"))
        with open(WELCOME, encoding="utf-8") as f:
            greetings = re.findall(r"(?m)^\t'([^|']+)\|([^']+)'$",
                                   f.read().split("greetings=(", 1)[1].split(")", 1)[0])
        texts = [r["text"] for r in rows]
        # Row 4 holds the first greeting and the seventh, and row 9 the sixth
        # and the twelfth, each with its language's name.
        for i, (greeting, lang) in enumerate(greetings):
            self.assertEqual(texts[3 + i % 6].count(greeting + lang), 1, (greeting, texts[3 + i % 6]))
        self.assertEqual(texts[9], "")

    def test_the_things_to_try_form_a_table(self):
        _, rows = screen(self.welcome(self.root()))
        texts = [r["text"] for r in rows]
        with open(THINGS, encoding="utf-8") as f:
            things = f.read().splitlines()
        first = texts.index("  vtium-gallery /usr/share/vtium-demo/pictures"
                            "Shows two NASA photographs as images in the terminal.")
        table = texts[first:first + 13]
        self.assertEqual(table[2], "  vtium-demo-boing [--shell]"
                         "Tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical (1984).")
        self.assertEqual(table[3], "q stops it. --shell: why it works, and a shell below; type exit to leave.")
        self.assertEqual(table[-1], "  vtium-demo-helpShows this screen again.")
        # Every character of the things to try, in their order, but for the
        # spaces, which the table moves.
        self.assertEqual("".join(table).replace(" ", ""), "".join(things).replace(" ", ""))
        # Each row's description starts three columns past the widest
        # command: the gallery's, with its folder.
        out = self.welcome(self.root()).decode()
        self.assertEqual(out.count(f"\x1b[{len('  vtium-gallery /usr/share/vtium-demo/pictures') + 3}G"),
                         len(table))

    def test_a_narrower_screen_or_the_browser_keeps_the_list(self):
        with open(THINGS, "rb") as f:
            things = f.read()
        narrow = (b"\x1b[18t", b"\x1b[8;40;120t")
        # 121 columns, the table's width, hold it.
        self.assertNotIn(things, self.welcome(self.root(), answers=(VM_CELL, (b"\x1b[18t", b"\x1b[8;40;121t"))))
        self.assertIn(things, self.welcome(self.root(), answers=(VM_CELL, narrow)))
        self.assertIn(things, self.welcome(self.root(vm=False)))

    def test_it_says_that_sudo_installs_other_programs(self):
        _, rows = screen(self.welcome(self.root()))
        texts = [r["text"] for r in rows]
        at = texts.index("vtium-review offers its fonts: 81 MB from Debian's archive.")
        self.assertEqual(texts[at + 1], self.SUDO)
        self.assertNotIn(self.SUDO.encode(), self.welcome(self.root(sudo=False)))
        self.assertNotIn(self.SUDO.encode(), self.welcome(self.root(vm=False)))


class HelpTest(unittest.TestCase):
    """vtium-demo-help, run by the image's own shell where the machine has
    busybox, with the welcome's path pointed at a fake that prints its name
    and each argument it is given on a line of its own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        with open(HELP, encoding="utf-8") as f:
            self.text = f.read()
        fake = os.path.join(self.tmp, "welcome")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\necho welcome\nfor a in \"$@\"; do printf '%s\\n' \"$a\"; done\n")
        os.chmod(fake, 0o755)
        self.help = os.path.join(self.tmp, "vtium-demo-help")
        with open(self.help, "w") as f:
            f.write(self.text.replace("/" + check_image.WELCOME, fake))

    def run_help(self, *args):
        # The host's busybox by its full path, not a stub of the same name.
        busybox = shutil.which("busybox")
        shell = [busybox, "sh"] if busybox else ["sh"]
        done = subprocess.run(shell + [self.help, *args], capture_output=True, text=True, check=True)
        self.assertEqual(done.stderr, "")
        return done.stdout.splitlines()

    def test_it_is_a_sh_script_that_runs_the_welcome(self):
        self.assertTrue(self.text.startswith("#!/bin/sh\n"))
        self.assertIn(f"\nexec /{check_image.WELCOME}\n", self.text)
        self.assertTrue(os.access(HELP, os.X_OK))

    def test_it_runs_the_welcome_as_profile_does(self):
        self.assertEqual(self.run_help(), ["welcome"])
        with open(os.path.join(GUEST, "etc/profile"), encoding="utf-8") as f:
            self.assertIn(f"\t/{check_image.WELCOME}\n", f.read())

    def test_it_gives_the_welcome_none_of_the_visitors_arguments(self):
        self.assertEqual(self.run_help("--help", "/tmp/picture.png"), ["welcome"])

    def test_the_welcome_names_it_in_the_things_to_try(self):
        out = run_welcome("/nonexistent.png")
        _, rows = screen(out)
        self.assertIn("  vtium-demo-help      Shows this screen again.", [r["text"] for r in rows])

    def test_the_image_holds_it_executable(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        stage = demo.Stage(test_root.debian_root(tmp))
        rootfs.stage_guest(stage, GUEST)
        self.assertEqual(stage.component.get(check_image.HELP), "vtium-demo")
        self.assertEqual(rootfs.default_attrs(stage.path(check_image.HELP)), (0o755, 0, 0))


class ReviewTest(unittest.TestCase):
    """vtium-review on a review folder of the test's own, with an accept.sh
    that prints what it is given in place of vtium's."""

    GUIDES = {
        "plain": "title: a plain guide\nstep: one\nrun: printf hello\nexpect: hello\n",
        "root": "title: needs root\nstep: one\nrun: sudo true\nexpect: nothing\n",
        "probe": "title: a probe\nstep: one\nprobe: focus\nexpect: nothing\n",
        "vt": "title: a VT\nstep: one\ndo: press Ctrl-Alt-F{vt}\nexpect: the VT\n",
        "prose": "# make vt-check GUIDE=prose\ntitle: prose\nstep: one\ndo: make the text larger\nexpect: larger\n",
    }

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.review = os.path.join(self.tmp, "review")
        self.fonts = os.path.join(self.tmp, "fonts")
        for d in ("checks", "sections/frits", "sections/text"):
            os.makedirs(os.path.join(self.review, d))
        os.makedirs(os.path.join(self.fonts, "console"))
        for name, text in self.GUIDES.items():
            self.write(f"review/checks/{name}.guide", text)
        self.write("review/checks/guide.sh", "#!/bin/bash\necho guide.sh \"$@\"\n")
        self.write("review/accept.sh", "#!/bin/bash\n"
                   "grep -h '^# frits:\\|^# font-switch:' \"$ACCEPT_PAGES\"/*.sh\n"
                   "ls \"$ACCEPT_PAGES\"/frits\n"
                   "ls \"${ACCEPT_VTIUM_CONF%/config/vtium.conf}\"/frits\n"
                   "echo args \"$@\"\n")
        for name in ("blink.inc", "mode.inc", "feedback.sh", "sections/common.inc"):
            self.write(f"review/{name}", "")
        self.write("review/sections/10-a.sh", "# frits: acceptance-outline acceptance-bitmap\n")
        self.write("review/sections/20-b.sh", "# font-switch: acceptance-large\n")
        self.write("review/sections/30-c.sh", "# frits: glyph-fit-default acceptance-outline-2\n")
        self.write("review/sections/frits/acceptance-outline.vtfrit", "name=acceptance-outline\n")
        for name in ("noto-scripts", "terminus-large"):
            self.write(f"fonts/{name}.vtfrit", f"name={name}\nsource=font:X\n")
        self.write("fonts/console/terminus.vtfrit", "name=terminus\n")
        self.write("vtium.conf", "version = 1\n")
        # The root vtium-review finds the review's font list in, with no
        # apt.
        self.root = os.path.join(self.tmp, "root")
        for rel in ("usr/lib/vtium-demo/review-fonts.sh", "usr/share/vtium-demo/review-fonts.tsv"):
            os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
            shutil.copy(os.path.join(GUEST, rel), os.path.join(self.root, rel))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        with open(os.path.join(self.tmp, rel), "w") as f:
            f.write(text)

    def run_review(self, *args):
        env = dict(os.environ, VTIUM_REVIEW_DIR=self.review, VTIUM_REVIEW_FONTS=self.fonts,
                   VTIUM_REVIEW_CONF=os.path.join(self.tmp, "vtium.conf"), HOME=self.tmp,
                   VTIUM_REVIEW_ROOT=self.root)
        env.pop("XDG_RUNTIME_DIR", None)
        return subprocess.run(["bash", REVIEW, *args], env=env, capture_output=True, text=True)

    def test_guides_says_which_run_here(self):
        out = self.run_review("guides").stdout
        lines = {line.split()[0]: line for line in out.splitlines()}
        self.assertIn("runs here", lines["plain"])
        self.assertIn("runs here", lines["prose"])
        self.assertIn("needs sudo", lines["root"])
        self.assertIn("needs python3", lines["probe"])
        self.assertIn("needs a VT", lines["vt"])

    def test_guide_runs_one_that_can(self):
        run = self.run_review("guide", "plain")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("plain.guide", run.stdout)

    def test_guide_refuses_one_that_cannot(self):
        run = self.run_review("guide", "root")
        self.assertEqual(run.returncode, 2)
        self.assertIn("needs sudo", run.stderr)
        self.assertNotIn("guide.sh", run.stdout)

    def test_pages_walk_the_demo_font_sets(self):
        run = self.run_review("--frits", "10")
        self.assertEqual(run.returncode, 0, run.stderr)
        out = run.stdout.splitlines()
        self.assertIn("# frits: noto-scripts terminus", out)
        self.assertIn("# font-switch: terminus-large", out)
        # A name that only starts with a swapped one stays as it is.
        self.assertIn("# frits: glyph-fit-default acceptance-outline-2", out)
        self.assertIn("args --frits 10", out)
        # The pages' font set folder has the demo's sets, and the TUI pages'
        # folder has them under the names the pages write.
        for name in ("noto-scripts.vtfrit", "terminus.vtfrit", "terminus-large.vtfrit",
                     "acceptance-outline.vtfrit", "acceptance-bitmap.vtfrit", "acceptance-large.vtfrit"):
            self.assertIn(name, out)
        # The work folder is removed.
        self.assertFalse([n for n in os.listdir(self.tmp) if n.startswith("vtium-review.")])

    def test_the_pass_waits_8_seconds_for_each_answer(self):
        # The emulated machine answers a switch to a font set it has not
        # loaded yet in more than accept.sh's default second.
        self.write("review/accept.sh", "#!/bin/bash\necho \"wait ${ACCEPT_ANSWER_WAIT-unset}\"\n")
        run = self.run_review("10")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("wait 8", run.stdout.splitlines())
        os.environ["ACCEPT_ANSWER_WAIT"] = "2.5"
        try:
            self.assertIn("wait 2.5", self.run_review("10").stdout.splitlines())
        finally:
            del os.environ["ACCEPT_ANSWER_WAIT"]

    MOUSE_PAGE = ("#!/bin/bash\n"
                  "# look-for: a dashed underline under the pointer.\n"
                  "# wrong-looks-like: no underline.\n"
                  "printf 'Move the mouse pointer over each word below.\\n'\n")

    def walk_the_links_page(self):
        """vtium-review's walk of the links page: the page as the pass finds
        it."""
        self.write("review/sections/80-links.sh", self.MOUSE_PAGE)
        self.write("review/accept.sh", "#!/bin/bash\ncat \"$ACCEPT_PAGES/80-links.sh\"\n")
        run = self.run_review("80")
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_the_debian_root_walks_the_links_page_as_vtium_wrote_it(self):
        os.makedirs(os.path.join(self.root, "dev/dri"), exist_ok=True)
        self.assertEqual(self.walk_the_links_page(), self.MOUSE_PAGE)

    def test_the_gpu_root_walks_the_links_page_as_vtium_wrote_it(self):
        os.makedirs(os.path.join(self.root, "dev/dri"), exist_ok=True)
        open(os.path.join(self.root, "dev/dri/card0"), "w").close()
        self.assertEqual(self.walk_the_links_page(), self.MOUSE_PAGE)

    def test_the_virtual_machine_walks_the_links_page_as_vtium_wrote_it(self):
        os.makedirs(os.path.join(self.root, "usr/share/vtium-demo"), exist_ok=True)
        shutil.copy(VIRTUAL_MACHINE, os.path.join(self.root, "usr/share/vtium-demo"))
        self.assertEqual(self.walk_the_links_page(), self.MOUSE_PAGE)

    def test_in_the_virtual_machine_the_offer_names_debians_archive(self):
        import test_offer  # noqa: E402 # it imports this module
        fix = test_offer.Fixture(self)
        os.makedirs(os.path.join(fix.root, "usr/share/vtium-demo"), exist_ok=True)
        shutil.copy(VIRTUAL_MACHINE, os.path.join(fix.root, "usr/share/vtium-demo"))
        run = fix.review_run("--frits", answer="n\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(test_offer.offer_text(run.stdout), test_offer.OFFER.split(" They come from")[0] +
                         " They come from Debian's archive, checked against Debian's signature.")
        self.assertNotIn("browser", run.stdout)
        for line in run.stdout.split(test_offer.ASK)[0].splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_the_builder_takes_what_vtium_review_runs(self):
        src = os.path.join(self.tmp, "src")
        vt = os.path.join(src, "tools/vt")
        names = ["accept.sh", "blink.inc", "mode.inc", "common.sh", "feedback.sh", "run-vt.sh",
                 "sections/10-a.sh", "sections/common.inc", "sections/frits/a.vtfrit",
                 "sections/text/udhr.tsv", "checks/guide.sh", "checks/guide-wait",
                 "checks/a.guide", "checks/probe.py", "checks/a.conf", "tests/test_accept.py"]
        for name in names:
            os.makedirs(os.path.dirname(os.path.join(vt, name)), exist_ok=True)
            open(os.path.join(vt, name), "w").close()
        self.assertEqual(demo.review_files(src), sorted(
            n for n in names if n not in ("run-vt.sh", "checks/probe.py", "checks/a.conf", "tests/test_accept.py")))

    def test_review_check(self):
        src = os.path.join(self.tmp, "src")
        shutil.copytree(self.review, os.path.join(src, "tools/vt"))
        entries = [erofs.Entry(f"{demo.REVIEW}/{rel}", "file", 0o644,
                              data=read(os.path.join(src, "tools/vt", rel)))
                   for rel in demo.review_files(src)]
        entries.append(erofs.Entry(check_image.REVIEW_PROGRAM, "file", 0o755, data=read(REVIEW)))
        self.assertEqual(check_image.check_review(entries, src), [])
        changed = [erofs.Entry(e.path, e.kind, e.mode, data=e.data + b"x") if e.path.endswith("accept.sh") else e
                   for e in entries]
        self.assertEqual(len(check_image.check_review(changed, src)), 1)
        self.assertEqual(len(check_image.check_review(entries[1:], src)), 1)
        extra = entries + [erofs.Entry(f"{demo.REVIEW}/sections/99-new.sh", "file", 0o644, data=b"")]
        self.assertEqual(len(check_image.check_review(extra, src)), 1)

    def test_review_check_fails_on_an_image_without_the_review_program(self):
        src = os.path.join(self.tmp, "src")
        shutil.copytree(self.review, os.path.join(src, "tools/vt"))
        entries = [erofs.Entry(f"{demo.REVIEW}/{rel}", "file", 0o644,
                              data=read(os.path.join(src, "tools/vt", rel)))
                   for rel in demo.review_files(src)]
        program = erofs.Entry(check_image.REVIEW_PROGRAM, "file", 0o755, data=read(REVIEW))
        self.assertEqual(check_image.check_review(entries + [program], src), [])
        self.assertEqual(check_image.check_review(entries, src),
                         [f"the image has no /{check_image.REVIEW_PROGRAM}"])


RCS = os.path.join(GUEST, "etc/init.d/rcS")
INITTAB = os.path.join(GUEST, "etc/inittab")
GUEST_VM = os.path.join(REPO, demo.GUEST_VM)
VM_INITTAB = os.path.join(GUEST_VM, "etc/inittab")
DHCP = os.path.join(GUEST_VM, "usr/lib/vtium-demo/dhcp")


class StartTest(unittest.TestCase):
    """The start script rcS on unkernel's base, given a folder of stand-ins
    for the kw layer's rc, welcome and net and for set-lang, each of which
    writes its name and arguments to a log, and a PATH whose mount, mdev,
    hostname, ln and mkdir write theirs too."""

    STANDINS = ("usr/lib/kw/rc", "usr/lib/kw/welcome", "usr/lib/kw/net", "usr/lib/vtium-demo/set-lang")
    COMMANDS = ("mount", "mdev", "hostname", "ln", "mkdir", "busybox", "mountpoint")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, "root")
        self.bin = os.path.join(self.tmp, "bin")
        self.log = os.path.join(self.tmp, "log")
        os.makedirs(self.bin)
        for rel in self.STANDINS:
            self.standin(os.path.join(self.root, rel), os.path.basename(rel))
        for name in self.COMMANDS:
            self.standin(os.path.join(self.bin, name), "host " + name)

    def standin(self, path, name):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\necho "{name}${{1:+ $*}}" >> {self.log}\n')
        os.chmod(path, 0o755)

    def run_rcs(self):
        # The host's busybox by its full path, not a stub of the same name.
        busybox = shutil.which("busybox")
        shell = [busybox, "sh"] if busybox else ["sh"]
        env = {"PATH": self.bin + os.pathsep + "/usr/bin:/bin"}
        done = subprocess.run(shell + [RCS, self.root], env=env, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        with open(self.log) as f:
            return f.read().splitlines()

    def test_on_unkernels_base_it_runs_the_kw_layers_start_then_set_lang(self):
        # The base has mounted the kernel's file systems, so rcS mounts
        # nothing, and the kw layer's rc names the machine.
        self.assertEqual(self.run_rcs(), ["rc", "welcome", "net background", "set-lang"])

    def test_without_the_kw_layer_it_mounts_names_the_machine_and_brings_up_eth0(self):
        shutil.rmtree(os.path.join(self.root, "usr/lib/kw"))
        # Nothing is mounted yet: mountpoint answers no.
        with open(os.path.join(self.bin, "mountpoint"), "a") as f:
            f.write("exit 1\n")
        log = [line for line in self.run_rcs() if not line.startswith(("host mountpoint", "host ln"))]
        self.assertEqual(log, [
            "host mount -t proc proc /proc",
            "host mount -t sysfs sysfs /sys",
            "host mount -t devtmpfs devtmpfs /dev",
            "host mkdir -p /dev/pts /dev/shm",
            "host mount -t devpts -o gid=5,mode=620,ptmxmode=666 devpts /dev/pts",
            "host mount -t tmpfs -o mode=1777 tmpfs /dev/shm",
            "host mount -t tmpfs -o mode=755 tmpfs /run",
            "host hostname -F /etc/hostname",
            "host busybox ip link set lo up",
            f"host busybox udhcpc -b -i eth0 -s {self.root}/usr/lib/vtium-demo/dhcp",
            "set-lang",
        ])

    def test_without_the_kw_layer_it_mounts_nothing_already_mounted(self):
        shutil.rmtree(os.path.join(self.root, "usr/lib/kw"))
        log = self.run_rcs()
        self.assertFalse([line for line in log if line.startswith("host mount ")], log)
        self.assertIn(f"host busybox udhcpc -b -i eth0 -s {self.root}/usr/lib/vtium-demo/dhcp", log)

    def test_init_runs_it_first_and_rck_at_the_end(self):
        for table in (INITTAB, VM_INITTAB):
            with open(table, encoding="utf-8") as f:
                lines = [line for line in f.read().splitlines() if line and not line.startswith("#")]
            self.assertEqual(lines[0], "::sysinit:/etc/init.d/rcS", table)
            self.assertIn("::shutdown:/etc/init.d/rcK", lines, table)
            self.assertIn("::respawn:/usr/lib/vtium-demo/review-fonts-service", lines, table)
        for rel in ("etc/init.d/rcS", "etc/init.d/rcK"):
            self.assertTrue(os.access(os.path.join(GUEST, rel), os.X_OK), rel)


class VmInitTest(unittest.TestCase):
    """The downloadable virtual machine's busybox init table and
    check_image.py's vm check."""

    def image(self, table, extra=()):
        entries = InitCheckTest().image(table) + [
            erofs.Entry("sbin", "link", 0o777, target="usr/sbin"),
            erofs.Entry(check_image.DHCP, "file", 0o755, data=b"#!/bin/sh\n"),
            erofs.Entry(check_image.VIRTUAL_MACHINE, "file", 0o644, data=read(VIRTUAL_MACHINE)),
        ]
        return entries + list(extra)

    def table(self, path=VM_INITTAB):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_it_starts_vtium_on_tty1_and_tty2_without_switching_vts(self):
        lines = [line for line in self.table().splitlines() if line and not line.startswith("#")]
        self.assertEqual([line for line in lines if "/usr/bin/vtium" in line], [
            "::respawn:/usr/bin/vtium --vt=tty1 --no-switchvt",
            "::respawn:/usr/bin/vtium --vt=tty2 --no-switchvt",
        ])

    def test_the_vm_check_passes_on_the_vm_table(self):
        entries = self.image(self.table())
        self.assertEqual(check_image.check_init(entries, None), [])
        self.assertEqual(check_image.check_vm(entries, None), [])

    def test_the_vm_check_fails_on_the_browsers_table(self):
        self.assertEqual(check_image.check_vm(self.image(self.table(INITTAB)), None),
                         ["/etc/inittab respawns vtium on no VT, not on tty1 and tty2"])
        one = self.table().replace("::respawn:/usr/bin/vtium --vt=tty2 --no-switchvt\n", "")
        self.assertEqual(check_image.check_vm(self.image(one), None),
                         ["/etc/inittab respawns vtium on tty1, not on tty1 and tty2"])
        once = self.table().replace("::respawn:/usr/bin/vtium --vt=tty2", "::once:/usr/bin/vtium --vt=tty2")
        self.assertEqual(len(check_image.check_vm(self.image(once), None)), 1)

    def test_the_vm_check_fails_on_unkernels_base(self):
        for path in (rootfs.KW_DISTRO, rootfs.KW_IMAGE, "usr/lib/kw/rc"):
            entries = self.image(self.table(), [erofs.Entry(path, "file", 0o644, data=b"vtiumdemo\n")])
            self.assertEqual(check_image.check_vm(entries, None),
                             [f"/{path} is unkernel's base's, which the virtual machine does not boot on"], path)

    def test_the_vm_check_fails_without_the_dhcp_script_or_init(self):
        entries = [e for e in self.image(self.table()) if e.path != check_image.DHCP]
        self.assertEqual(check_image.check_vm(entries, None),
                         [f"the root has no program /{check_image.DHCP}, the script rcS gives udhcpc"])
        entries = [e for e in self.image(self.table()) if e.path != "usr/sbin/init"]
        self.assertEqual(check_image.check_vm(entries, None), ["/sbin/init leads to no program"])

    def test_the_vm_check_fails_without_the_virtual_machines_file(self):
        entries = [e for e in self.image(self.table()) if e.path != check_image.VIRTUAL_MACHINE]
        self.assertEqual(check_image.check_vm(entries, None), [
            f"the root has no /{check_image.VIRTUAL_MACHINE}, so the welcome and vtium-review "
            "would describe the browser"])

    def test_the_distro_check_fails_on_the_virtual_machines_file(self):
        base = [e for e in self.image(self.table()) if e.path != check_image.VIRTUAL_MACHINE] + [
            erofs.Entry(rootfs.KW_DISTRO, "file", 0o644, data=(rootfs.DISTRO + "\n").encode()),
            erofs.Entry(rootfs.KW_IMAGE, "file", 0o644, data=b"vtiumdemo-test\n")]
        self.assertEqual(check_image.check_distro(base, None, label=rootfs.LABEL), [])
        marked = base + [erofs.Entry(check_image.VIRTUAL_MACHINE, "file", 0o644, data=b"")]
        self.assertEqual(check_image.check_distro(marked, None, label=rootfs.LABEL), [
            f"/{check_image.VIRTUAL_MACHINE} is the virtual machine's, so the welcome and vtium-review "
            "would describe the virtual machine in the browser"])


SUDO_RULE = os.path.join(GUEST_VM, "etc/sudoers.d/demo")
VM_HOSTS = os.path.join(GUEST_VM, "etc/hosts")


class SudoTest(unittest.TestCase):
    """guest-vm's sudo rule, check_image.py's sudo check, the browser's
    roots without sudo, and the modes check's one setuid program."""

    def image(self, rule_mode=0o440, sudo_mode=0o4755, rule=None, hosts=None):
        return [
            erofs.Entry(check_image.HOSTNAME, "file", 0o644, data=read(os.path.join(GUEST, "etc/hostname"))),
            erofs.Entry(check_image.HOSTS, "file", 0o644, data=read(VM_HOSTS) if hosts is None else hosts),
            erofs.Entry("usr/bin", "dir", 0o755),
            erofs.Entry(check_image.SUDO, "file", sudo_mode, data=b"\x7fELF"),
            erofs.Entry("etc/sudoers.d", "dir", 0o755),
            erofs.Entry(check_image.SUDO_RULE, "file", rule_mode, data=read(SUDO_RULE) if rule is None else rule),
        ]

    def test_the_rule_gives_demo_every_command_with_no_password(self):
        rules = [line for line in read(SUDO_RULE).decode().splitlines() if line and not line.startswith("#")]
        self.assertEqual(rules, ["demo\tALL=(ALL:ALL) NOPASSWD: ALL"])

    def test_the_sudo_check_passes_on_the_vms_rule(self):
        self.assertEqual(check_image.check_sudo(self.image(), None, visudo=False), [])

    def test_the_sudo_check_fails_without_the_rule(self):
        entries = [e for e in self.image() if e.path != check_image.SUDO_RULE]
        self.assertEqual(check_image.check_sudo(entries, None, visudo=False), [
            f"the root has no /{check_image.SUDO_RULE}, the rule that gives the demo user root"])

    def test_the_sudo_check_fails_on_a_rule_sudo_ignores_or_one_that_asks_a_password(self):
        self.assertEqual(check_image.check_sudo(self.image(rule_mode=0o644), None, visudo=False), [
            f"/{check_image.SUDO_RULE} is mode 0644, owner 0:0, not root's at 0440, so sudo ignores it"])
        entries = self.image()
        entries[-1].uid = 1000
        self.assertEqual(len(check_image.check_sudo(entries, None, visudo=False)), 1)
        for rule in (b"demo ALL=(ALL:ALL) ALL\n", b"# demo ALL=(ALL:ALL) NOPASSWD: ALL\n", b""):
            self.assertEqual(check_image.check_sudo(self.image(rule=rule), None, visudo=False), [
                f"/{check_image.SUDO_RULE} has no line that gives demo every command with no password: "
                "demo ALL=(ALL:ALL) NOPASSWD: ALL"], rule)

    def test_the_sudo_check_fails_on_a_sudo_that_is_not_setuid(self):
        self.assertEqual(check_image.check_sudo(self.image(sudo_mode=0o755), None, visudo=False), [
            f"/{check_image.SUDO} is not root's setuid program at mode 4755 (mode 0755, owner 0:0)"])
        entries = [e for e in self.image() if e.path != check_image.SUDO]
        self.assertEqual(check_image.check_sudo(entries, None, visudo=False), [
            f"/{check_image.SUDO} is not root's setuid program at mode 4755 (missing)"])

    def test_the_distro_check_fails_on_sudo_or_its_rule(self):
        base = [erofs.Entry("usr", "dir", 0o755), erofs.Entry("usr/sbin", "dir", 0o755),
                erofs.Entry("usr/sbin/init", "file", 0o755, data=b"#!/bin/sh\n"),
                erofs.Entry("sbin", "link", 0o777, target="usr/sbin"),
                erofs.Entry(rootfs.KW_DISTRO, "file", 0o644, data=(rootfs.DISTRO + "\n").encode()),
                erofs.Entry(rootfs.KW_IMAGE, "file", 0o644, data=b"vtiumdemo-test\n")]
        self.assertEqual(check_image.check_distro(base, None, label=rootfs.LABEL), [])
        for e in self.image()[3::2]:
            self.assertEqual(check_image.check_distro(base + [e], None, label=rootfs.LABEL), [
                f"/{e.path} is the virtual machine's, and the browser's root gives the demo user no root"])

    def test_the_modes_check_lets_sudo_alone_be_setuid_in_the_vm(self):
        # The folders whose owners and modes the check expects, as the root
        # has them.
        base = [erofs.Entry(path, kind, mode, uid, gid) for path, (kind, mode, uid, gid)
                in check_image.EXPECTED.items()]
        self.assertEqual(check_image.check_modes(base, None), [])
        sudo = base + [e for e in self.image() if e.path == check_image.SUDO]
        self.assertEqual(check_image.check_modes(sudo, None, setuid=(check_image.SUDO,)), [])
        self.assertEqual(check_image.check_modes(sudo, None),
                         [f"/{check_image.SUDO} is setuid or setgid, mode 4755"])
        other = base + [erofs.Entry("usr/bin/su", "file", 0o4755)]
        self.assertEqual(check_image.check_modes(other, None, setuid=(check_image.SUDO,)),
                         ["/usr/bin/su is setuid or setgid, mode 4755"])
        for mode, uid in ((0o6755, 0), (0o4755, 1000)):
            entries = base + [erofs.Entry(check_image.SUDO, "file", mode, uid)]
            self.assertEqual(check_image.check_modes(entries, None, setuid=(check_image.SUDO,)),
                             [f"/{check_image.SUDO} is setuid or setgid, mode {mode:04o}"])

    def test_the_sudo_check_fails_on_hosts_that_leave_out_the_machine(self):
        want = [f"/{check_image.HOSTS} does not name the machine 'vtium-demo' that /{check_image.HOSTNAME} "
                "names, so sudo warns at each run that it cannot resolve it"]
        for hosts in (b"127.0.0.1\tlocalhost\n", b"# 127.0.1.1\tvtium-demo\n", b"127.0.1.1\tlocalhost # vtium-demo\n",
                      b"vtium-demo\n"):
            self.assertEqual(check_image.check_sudo(self.image(hosts=hosts), None, visudo=False), want, hosts)
        entries = [e for e in self.image() if e.path != check_image.HOSTS]
        self.assertEqual(check_image.check_sudo(entries, None, visudo=False), want)
        self.assertEqual(check_image.check_sudo(self.image(hosts=b"127.0.1.1 other vtium-demo\n"), None,
                                                visudo=False), [])

    def test_the_vm_root_alone_gets_the_sudo_check(self):
        self.assertIn("sudo", check_image.default_checks(flavours.VM))
        for flavour in (flavours.DEBIAN, flavours.GPU):
            self.assertNotIn("sudo", check_image.default_checks(flavour))

    def test_the_boot_check_types_the_login_the_sudo_line_and_the_review(self):
        self.assertEqual(boot_vm.keys_for("demo\n"), [("d",), ("e",), ("m",), ("o",), ("ret",)])
        keys = boot_vm.keys_for(boot_vm.SUDO)
        self.assertEqual(len(keys), len(boot_vm.SUDO))
        self.assertEqual(keys[boot_vm.SUDO.index("&")], ("shift", "7"))
        self.assertEqual(keys[boot_vm.SUDO.index("|")], ("shift", "backslash"))
        self.assertEqual(keys[boot_vm.SUDO.index("S0")], ("shift", "s"))
        self.assertTrue(boot_vm.SUDO.startswith("(sudo -n true 2>&1 && "))
        self.assertEqual(keys[boot_vm.SUDO.index(">")], ("shift", "dot"))
        self.assertEqual([keys[boot_vm.SUDO.index(c)] for c in "()"], [("shift", "9"), ("shift", "0")])
        keys = boot_vm.keys_for(boot_vm.REVIEW)
        self.assertEqual(len(keys), len(boot_vm.REVIEW))
        self.assertEqual(keys[boot_vm.REVIEW.index("_")], ("shift", "minus"))
        self.assertEqual(keys[boot_vm.REVIEW.index("=")], ("equal",))
        self.assertEqual(boot_vm.SUDO_SAYS.findall(
            b"[ 1.0] eth0: up\nsudo: unable to resolve host vtium-demo: Name or service not known\n"
            + boot_vm.SUDO_OK.encode() + b"\n"),
            [b"sudo: unable to resolve host vtium-demo: Name or service not known"])
        self.assertEqual(boot_vm.SUDO_SAYS.findall(boot_vm.SUDO_OK.encode() + b"\n"), [])
        with self.assertRaises(boot_vm.BootError):
            boot_vm.keys_for("demo;")

    def test_the_boot_check_tells_a_welcome_that_reaches_the_last_rows(self):
        width, height = 16, 100
        blank = (width, b"\0\0\0" * width * height)
        self.assertTrue(boot_vm.blank_bottom(blank))
        for y, fits in ((height - boot_vm.BLANK, False), (height - boot_vm.BLANK - 1, True), (height - 1, False)):
            pixels = bytearray(blank[1])
            pixels[(y * width + 5) * 3] = 200
            self.assertEqual(boot_vm.blank_bottom((width, bytes(pixels))), fits, y)


class DhcpTest(unittest.TestCase):
    """guest-vm's DHCP script, run as udhcpc runs it, with a busybox on PATH
    that writes its arguments to a log."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        self.log = os.path.join(self.tmp, "log")
        self.resolv = os.path.join(self.tmp, "resolv.conf")
        with open(self.resolv, "w") as f:
            f.write("nameserver 192.0.2.53\n")
        with open(os.path.join(self.bin, "busybox"), "w") as f:
            f.write(f'#!/bin/sh\necho "$*" >> {self.log}\n')
        os.chmod(os.path.join(self.bin, "busybox"), 0o755)

    def run_dhcp(self, event, **lease):
        env = {"PATH": self.bin + os.pathsep + "/usr/bin:/bin", "RESOLV_CONF": self.resolv,
               "interface": "eth0", **lease}
        done = subprocess.run(["sh", DHCP, event], env=env, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        log = []
        if os.path.exists(self.log):
            with open(self.log) as f:
                log = f.read().splitlines()
        with open(self.resolv) as f:
            return log, f.read()

    def test_a_lease_gives_the_address_the_route_and_the_name_servers(self):
        for event in ("bound", "renew"):
            if os.path.exists(self.log):
                os.remove(self.log)
            log, resolv = self.run_dhcp(event, ip="10.0.2.15", mask="24", router="10.0.2.2 10.0.2.9",
                                        dns="10.0.2.3 192.0.2.1")
            self.assertEqual(log, [
                "ip -4 addr flush dev eth0",
                "ip addr add 10.0.2.15/24 dev eth0",
                "ip route replace default via 10.0.2.2 dev eth0",
            ], event)
            self.assertEqual(resolv, "nameserver 10.0.2.3\nnameserver 192.0.2.1\n", event)

    def test_a_lease_without_name_servers_keeps_resolv_conf(self):
        log, resolv = self.run_dhcp("bound", ip="10.0.2.15", mask="24")
        self.assertEqual(log, ["ip -4 addr flush dev eth0", "ip addr add 10.0.2.15/24 dev eth0"])
        self.assertEqual(resolv, "nameserver 192.0.2.53\n")

    def test_before_a_lease_eth0_is_up_with_no_address(self):
        log, resolv = self.run_dhcp("deconfig")
        self.assertEqual(log, ["ip -4 addr flush dev eth0", "ip link set eth0 up"])
        self.assertEqual(resolv, "nameserver 192.0.2.53\n")

    def test_another_event_changes_nothing(self):
        self.assertEqual(self.run_dhcp("leasefail"), ([], "nameserver 192.0.2.53\n"))

    def test_it_is_a_program(self):
        self.assertTrue(os.access(DHCP, os.X_OK))


class InitCheckTest(unittest.TestCase):
    """check_image.py's init check reads busybox init's table in an image."""

    def image(self, table, programs=("usr/bin/busybox", "usr/bin/vtium", "etc/init.d/rcS", "etc/init.d/rcK",
                                     "usr/lib/vtium-demo/review-fonts-service")):
        entries = [erofs.Entry(d, "dir", 0o755) for d in ("etc", "etc/init.d", "usr", "usr/bin", "usr/sbin",
                                                          "usr/lib", "usr/lib/vtium-demo")]
        entries += [erofs.Entry("etc/inittab", "file", 0o644, data=table.encode()),
                   erofs.Entry("usr/sbin/init", "link", 0o777, target="../bin/busybox")]
        return entries + [erofs.Entry(p, "file", 0o755, data=b"#!/bin/sh\n") for p in programs]

    def test_the_guests_table_passes_on_an_image_with_its_programs(self):
        with open(INITTAB, encoding="utf-8") as f:
            self.assertEqual(check_image.check_init(self.image(f.read()), None), [])

    def test_fails_on_a_program_the_image_lacks(self):
        failures = check_image.check_init(self.image("::ctrlaltdel:/sbin/reboot\n"), None)
        self.assertEqual(failures, ["/etc/inittab:1 starts /sbin/reboot, which is no program in the image"])

    def test_follows_links_and_fails_on_a_file_that_is_no_program(self):
        entries = self.image("::sysinit:/usr/sbin/init\n::respawn:/etc/hostname\n")
        entries.append(erofs.Entry("etc/hostname", "file", 0o644, data=b"vtium\n"))
        self.assertEqual(check_image.check_init(entries, None),
                         ["/etc/inittab:2 starts /etc/hostname, which is no program in the image"])


VIDEO = os.path.join(GUEST, "usr/bin/vtium-demo-video")
# Where every root has busybox: busybox-static's /usr/bin/busybox, to which
# the root's init leads.
BUSYBOX = "/usr/bin/busybox"
VIDEO_FRAME = re.compile(rb"\x1b_Ga=T[^;]*;[A-Za-z0-9+/=]+\x1b\\")


def guest_scripts():
    """The path in a root and the text of each guest file with a #! line."""
    scripts = {}
    for top in check_image.GUEST_FOLDERS:
        for dirpath, _, filenames in os.walk(top):
            for name in filenames:
                path = os.path.join(dirpath, name)
                with open(path, "rb") as f:
                    text = f.read()
                if text.startswith(b"#!"):
                    scripts[os.path.relpath(path, top)] = text
    return scripts


def debian_root(scripts, busybox=True):
    """The entries of a root with Debian's shells, /bin/sh leading to dash
    through the link /bin to usr/bin, and the scripts (path -> bytes)."""
    parts = [p.split("/")[:-1] for p in scripts] + [["usr", "bin"]]
    folders = {"/".join(p[:n]) for p in parts for n in range(1, len(p) + 1)}
    entries = [erofs.Entry(f, "dir", 0o755) for f in sorted(folders)]
    entries += [erofs.Entry("bin", "link", 0o777, target="usr/bin"),
               erofs.Entry("usr/bin/sh", "link", 0o777, target="dash"),
               erofs.Entry("usr/bin/dash", "file", 0o755, data=b"\x7fELF"),
               erofs.Entry("usr/bin/bash", "file", 0o755, data=b"\x7fELF")]
    if busybox:
        entries.append(erofs.Entry(BUSYBOX.lstrip("/"), "file", 0o755, data=b"\x7fELF"))
    return entries + [erofs.Entry(p, "file", 0o755, data=t) for p, t in scripts.items()]


def run_video(command, timeout=20):
    """Runs command, a shell and its arguments, then vtium-demo-video's copy
    with five frames at 50 a second, on a pty that answers as vtium does,
    for one loop; its output and its exit status."""
    with tempfile.TemporaryDirectory() as video:
        for n in range(5):
            open(os.path.join(video, f"{n:03d}.png"), "wb").close()
        with open(os.path.join(video, "info"), "w") as f:
            f.write("FPS=50\nWIDTH=384\nHEIGHT=216\nFRAMES=5\n")
        player = os.path.join(video, "player")
        with open(VIDEO) as f:
            text = f.read().replace("dir=/usr/share/vtium-demo/video", f"dir={video}", 1)
        with open(player, "w") as f:
            f.write(text)
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(command[0], command + [player, "1"])
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 48, 128, 0, 0))
        out, pending, done = b"", b"", time.monotonic() + timeout
        while time.monotonic() < done:
            r, _, _ = select.select([fd], [], [], 0.1)
            if not r:
                continue
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
            pending += chunk
            if b"\x1b[16t" in pending:
                pending = pending.replace(b"\x1b[16t", b"")
                os.write(fd, b"\x1b[6;16;8t")
            pending, frames = VIDEO_FRAME.subn(b"", pending)
            os.write(fd, b"\x1b_Gi=31337,p=1;OK\x1b\\" * frames)
        _, status = os.waitpid(pid, 0)
        os.close(fd)
    return out, os.waitstatus_to_exitcode(status)


class ShellTest(unittest.TestCase):
    """The guest's scripts run under the shell their read needs: the roots'
    /bin/sh is Debian's dash, whose read takes -r alone."""

    def test_the_root_has_busybox_where_the_scripts_name_it(self):
        target = posixpath.join(posixpath.dirname(rootfs.INIT[0]), rootfs.INIT[1])
        self.assertEqual("/" + posixpath.normpath(target), BUSYBOX)

    def test_each_script_whose_read_takes_more_than_r_names_busybox(self):
        for path, text in guest_scripts().items():
            first = text.decode().splitlines()[0]
            if check_image.shell_reads(text.decode()) and "bash" not in first:
                self.assertEqual(first, f"#!{BUSYBOX} sh", path)

    def test_the_reads_it_finds(self):
        text = ("read -r up _ </proc/uptime\n"
                "if read -r -t 2 -d t cell; then\n"
                "# read -t in a comment\n"
                'x=1; read -r -t "$((w / 100)).$((w % 10))" -n 1 _\n'
                "echo thread -t\n"
                "while read -r line; do :; done\n"
                "read -d '' -r rest\n")
        self.assertEqual(check_image.shell_reads(text), [2, 4, 7])

    def test_the_guests_scripts_pass_in_a_debian_root(self):
        self.assertEqual(check_image.check_scripts(debian_root(guest_scripts()), None), [])

    def test_fails_on_a_read_with_t_under_dash(self):
        entries = debian_root({"usr/bin/vtium-demo-video": b"#!/bin/sh\nread -r -t 1 -d t x\n"})
        self.assertEqual(check_image.check_scripts(entries, None),
                         ["/usr/bin/vtium-demo-video runs under /bin/sh, which is dash, and its read on line 2 "
                          "takes an option that only busybox's sh and bash take"])

    def test_fails_on_a_shell_the_root_lacks(self):
        entries = debian_root({"usr/bin/vtium-demo-video": read(VIDEO)}, busybox=False)
        self.assertEqual(check_image.check_scripts(entries, None),
                         [f"/usr/bin/vtium-demo-video runs under {BUSYBOX}, which is no program in the image"])

    @unittest.skipUnless(shutil.which("dash") and shutil.which("busybox"), "the run needs dash and busybox")
    def test_the_video_plays_under_the_shell_its_line_names(self):
        # As a root runs it: /bin/sh is dash there, busybox is busybox.
        words = read(VIDEO).decode().splitlines()[0][2:].split()
        shell = {"/bin/sh": "dash", BUSYBOX: "busybox"}[words[0]]
        out, code = run_video([shutil.which(shell), *words[1:]])
        self.assertNotIn(b"Illegal option", out)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, rb"\d+ frames in \d+\.\d s")

    @unittest.skipUnless(shutil.which("dash"), "the run needs dash")
    def test_dash_stops_the_video_at_its_first_read(self):
        out, code = run_video([shutil.which("dash")])
        self.assertIn(b"read: Illegal option -t", out)
        self.assertNotEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
