#!/usr/bin/env python3
"""Checks a built demo image, as make check runs it.

    check_image.py --vtium-src DIR [--vtium-bin DIR] [--flavour NAME] IMAGE [CHECK...]

IMAGE is the root of the Debian or the GPU flavour, an EROFS disk, or of
the VM flavour, a tar archive. An EROFS root's owners, modes and folders
come from erofs.py, and its files from fsck.erofs, from erofs-utils, which
checks that each decompresses as it extracts them; a tar root's come from
Python's tar reader. --flavour names IMAGE's flavour (build/flavours.py),
which chooses the checks and what they expect: debian by default.

The checks, all of them unless CHECK names some:
    licences  every file and link in the image has one row in its licence
              list, each row names a file the image holds, and each row has
              a licence and a source
    locale    the image's locale mode scripts are vtium's tools/vt/locale/*.sh,
              byte for byte, and no others
    machine   every ELF file in the image is a program or library for the
              flavour's machine, AArch64, or x86-64 for the VM flavour, as
              readelf -h reads its header
    texts     every /usr/share/common-licenses path a package's copyright
              file names is a licence text in the image
    modes     no entry is setuid or setgid, but in the VM flavour's root
              /usr/bin/sudo, root's at mode 4755; only /tmp, /var/tmp and
              /run/lock are sticky, and /, /root, /home/demo and /tmp keep
              their owners and modes, and /etc/shadow is Debian's, readable
              by the group shadow
    review    the image's VT review files are vtium's tools/vt files that
              build/demo.py's REVIEW_FILES names, byte for byte, and no others,
              and the image has vtium-review
    lang      for each locale mode script in the image, the image's start
              script, given the script's language as vtium.demo.lang=, writes
              the keyboard layout and the LANG the script names
    welcome   the image has the login's welcome and the picture it shows,
              its list of things to try names each locale mode script in
              the image, the image has /usr/bin/vtium-demo-help, which
              shows the welcome again, at mode 0755, and the demo user's
              home holds the link welcome, which leads to the welcome
    config    vtium check-config exits 0 on the image's vtium.conf, run as
              root of a user namespace in a copy of the image's root, so that
              it finds the image's font sets and fonts and no others; it needs
              unshare, and subordinate ids for the user in /etc/subuid and
              /etc/subgid. For an aarch64 root it needs --vtium-bin DIR, a
              folder that holds vtium and vtium-font-helper built for this
              machine from the image's vtium tree; the VM flavour's root,
              built for this machine, runs its own
    init      each program busybox init's table, /etc/inittab, starts is a
              program in the image
    scripts   each of the demo's scripts from guest/ and guest-vm/ names in
              its #! line a program the image holds, and a script whose read
              takes an option besides -r, such as -t, -d or -n, runs under
              busybox or bash, whose read takes them: the roots' /bin/sh is
              Debian's dash, whose read takes -r alone
    distro    the browser's roots: its label is kwroot, /sbin/init leads to
              a program, it holds nothing under /usr/lib/kw, where
              unkernel's base puts its own layer, and /usr/lib/kw-distro and
              /usr/lib/kw-image name it for the base, which keeps the
              visitor's changes only for a root with a name; it does not
              hold /usr/share/vtium-demo/virtual-machine, so its welcome and
              vtium-review describe the browser, and it holds neither
              /usr/bin/sudo nor the VM's rule /etc/sudoers.d/demo, so the
              demo user never becomes root in the browser
    vm        the VM flavour's root alone: /sbin/init leads to a program,
              it holds nothing of unkernel's base, no layer and no name, and
              busybox init's table starts vtium on tty1 and on tty2, each
              again whenever it exits, the start script's DHCP script
              is a program, and it holds /usr/share/vtium-demo/virtual-machine,
              so its welcome and vtium-review describe the virtual machine
    sudo      the VM flavour's root alone: /usr/bin/sudo is root's program,
              setuid at mode 4755, and /etc/sudoers.d/demo is root's, at mode
              0440, and gives the demo user every command with no password
              (decision 231); /etc/hosts names the machine that
              /etc/hostname names, which sudo looks up at each run, so it
              gives no warning; and the root's own visudo -c, run as root of a
              user namespace in a copy of the root, passes /etc/sudoers and
              the files it includes, their owners and modes too. It needs
              unshare and a machine of the root's, x86-64
    apt       apt's lists for the site's copy of
              Debian are there, InRelease and the unpacked arm64 and all
              indexes, each index with the SHA-256 and size InRelease gives
              it, and the root's apt sources name only that copy's suite
              and component at deb.debian.org (build/mirror.py); in the VM
              flavour's root, the same for Debian's snapshot, with the
              amd64 and all indexes
    sources   each package of dpkg's status file has
              rows in the licence list, and each of them names the
              package's version in the status file and its source package
              at that source's exact version on snapshot.debian.org, as
              the package's Source field gives them; and the table of GPL
              and LGPL components that build/pages.py makes for
              sources.html from the licence list links each GPL or LGPL
              package at that address
    mesa      the GPU and VM roots only: the libraries vtium opens, libEGL.so.1 and
              libgbm.so.1, are files in the library folder; glvnd's vendor
              file names Mesa's EGL, which is there; libgbm's backend
              gbm/dri_gbm.so is there; and each library that any of them
              names as NEEDED, and each that one of those names in turn, is
              a file in one of the folders the dynamic loader looks in
              (build/gpu.py), so vtium's GPU path loads whole; and the GPU
              root's vtium.conf turns the framebuffer off
    reviewfonts
              the review's font list names the
              packages of the site's copy of Debian, and the download and
              installed sizes the root's apt lists give them; each font
              file the review's font sets name is a file in the root, which
              a batch list activates, or a path the list maps to a Debian
              package's path; and the root has the font service that
              /etc/inittab starts
    reviewconf
              the image's vtium.conf sets, at its top level, each setting
              that vtium's tools/vt/config/vtium.conf, the review's own
              vtium.conf, sets, as that file writes it, since the review's
              pages run in the image's vtium and expect those settings, such
              as font-ligatures=on for the ligatures page
    defaultfont
              the root draws vtium's default font set, cullet-mono, as a
              default install does: vtium.conf names no font, at its top
              level or in a head's look; the set is in /etc/vtium/fonts or
              a category folder of it, names the layers noto-emoji and
              unifont, and each layer it names is a file of
              /etc/vtium/fonts/layers; each font file the set and its
              layers name by path is in the root and active, through a
              batch list or, with no /etc/vtium/batch.conf, as one of
              vtium's own fonts, and each family they name is the family
              of a font the root activates; and vtium config fonts, run as
              the demo user in a copy of the root, lists the set as one that
              reads with no font missing. For an aarch64 root it needs
              --vtium-bin DIR with vtium-config too, as the config check
              needs vtium

Each failure is a line that starts with FAIL, and the status is 1 when any
check fails.
"""

import argparse
import functools
import json
import os
import platform
import posixpath
import re
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
import demo  # noqa: E402
import erofs  # noqa: E402
import flavours  # noqa: E402
import gpu  # noqa: E402
import mirror  # noqa: E402
import pages  # noqa: E402
import root as rootfs  # noqa: E402

# This machine's target: a root built for it runs its own vtium in the
# config check.
HOST = {"x86_64": flavours.AMD64.triple, "aarch64": flavours.ARM64.triple}.get(platform.machine())

LICENCE_LIST = "usr/share/vtium-demo/licences.tsv"
LOCALE_SCRIPTS = "usr/share/vtium-demo/locale"
SET_LANG = "usr/lib/vtium-demo/set-lang"
VTIUM_CONF = "etc/vtium/vtium.conf"
WELCOME = "usr/lib/vtium-demo/welcome"
THINGS = "usr/share/vtium-demo/things-to-try"
HELP = "usr/bin/vtium-demo-help"
# The link in the demo user's home to the welcome, so that the welcome can
# be read again.
WELCOME_LINK = "home/demo/welcome"
# The file that only the virtual machine's root holds, by which its welcome
# and vtium-review tell it from the browser's roots.
VIRTUAL_MACHINE = "usr/share/vtium-demo/virtual-machine"
REVIEW_PROGRAM = "usr/bin/vtium-review"
# sudo, which only the virtual machine's root has, the VM's rule that gives
# the demo user root with no password, and the root's own visudo, which
# the sudo check runs. The rule is a line of sudoers(5)'s grammar.
SUDO = "usr/bin/sudo"
SUDO_RULE = "etc/sudoers.d/demo"
VISUDO = "usr/sbin/visudo"
HOSTS = "etc/hosts"
HOSTNAME = "etc/hostname"
DEMO_RULE = re.compile(r"^demo\s+ALL\s*=\s*\(ALL(?::ALL)?\)\s*NOPASSWD:\s*ALL\s*$", re.M)


def check_licences(entries, _src):
    by_path = {e.path: e for e in entries}
    if LICENCE_LIST not in by_path:
        return [f"the image has no licence list, /{LICENCE_LIST}"]
    failures = []
    rows = {}
    for n, line in enumerate(by_path[LICENCE_LIST].data.decode().splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != 5 or not all(cols):
            failures.append(f"licence list line {n} does not have five columns, each filled: {line!r}")
            continue
        path = cols[0].lstrip("/")
        if path in rows:
            failures.append(f"/{path} has two rows in the licence list")
        rows[path] = cols
    for e in entries:
        if e.kind in ("file", "link") and e.path not in rows:
            failures.append(f"/{e.path} has no row in the licence list")
    for path in rows:
        if path not in by_path or by_path[path].kind not in ("file", "link"):
            failures.append(f"the licence list names /{path}, which is not a file or link in the image")
    return failures


def check_locale(entries, src):
    theirs = {}
    folder = os.path.join(src, "tools/vt/locale")
    for name in os.listdir(folder):
        if name.endswith(".sh"):
            with open(os.path.join(folder, name), "rb") as f:
                theirs[name] = f.read()
    if not theirs:
        return [f"{folder} holds no locale mode script"]
    ours = {e.path[len(LOCALE_SCRIPTS) + 1:]: e.data for e in entries
            if e.path.startswith(LOCALE_SCRIPTS + "/") and e.kind == "file"}
    failures = []
    for name in sorted(set(theirs) | set(ours)):
        if name not in ours:
            failures.append(f"the image has no /{LOCALE_SCRIPTS}/{name}")
        elif name not in theirs:
            failures.append(f"/{LOCALE_SCRIPTS}/{name} is not one of vtium's locale mode scripts")
        elif ours[name] != theirs[name]:
            failures.append(f"/{LOCALE_SCRIPTS}/{name} differs from vtium's tools/vt/locale/{name}")
    return failures


def check_machine(entries, _src, arch=flavours.ARM64):
    failures = []
    elves = [e for e in entries if e.kind == "file" and e.data[:4] == b"\x7fELF"]
    if not elves:
        return ["the image holds no ELF file"]
    with tempfile.TemporaryDirectory() as tmp:
        for e in elves:
            path = os.path.join(tmp, "elf")
            with open(path, "wb") as f:
                f.write(e.data)
            header = subprocess.run(["readelf", "-h", path], capture_output=True, text=True).stdout
            machine = [line.split(":", 1)[1].strip() for line in header.splitlines()
                       if line.strip().startswith("Machine:")]
            if machine != [arch.machine]:
                failures.append(f"/{e.path} is for {machine[0] if machine else 'no machine readelf knows'}, "
                                f"not {arch.machine}")
    return failures


# A path under /usr/share/common-licenses as a copyright file writes it,
# without a full stop that ends its sentence.
COMMON_LICENCE = re.compile(r"/usr/share/common-licenses/([A-Za-z0-9+_.-]*[A-Za-z0-9+_-])")
# Names of texts that a copyright file gets wrong, and the text it means.
# trixie's gzip names GFDL-3, which Debian never had, for the licence its
# License field calls GFDL-1.3+-no-invariant.
MISNAMED = {"GFDL-3": "GFDL-1.3"}


def resolve(by_path, path):
    """The entry path names in the image, its links followed, or None."""
    for _ in range(40):
        e = by_path.get(path)
        if e is None or e.kind != "link":
            return e
        base = "" if e.target.startswith("/") else posixpath.dirname(path)
        path = posixpath.normpath(posixpath.join(base, e.target.lstrip("/")))
    return None


def check_texts(entries, _src):
    by_path = {e.path: e for e in entries}
    failures = []
    copyrights = [e for e in entries if e.kind == "file" and e.path.startswith("usr/share/doc/")
                  and e.path.endswith("/copyright")]
    if not copyrights:
        return ["the image holds no copyright file under /usr/share/doc"]
    for e in copyrights:
        for name in sorted(set(COMMON_LICENCE.findall(e.data.decode("utf-8", "replace")))):
            text = resolve(by_path, f"usr/share/common-licenses/{MISNAMED.get(name, name)}")
            if text is None or text.kind != "file":
                failures.append(f"/{e.path} names /usr/share/common-licenses/{name}, "
                                "which is not a file in the image")
    return failures


# The entries whose owner and mode the root must have: path -> (kind, mode,
# uid, gid).
EXPECTED = {
    # The root's own folder: at 1777, vtium would refuse every font and
    # batch file under a folder others can change.
    ".": ("dir", 0o755, 0, 0),
    # Debian's, readable by the group shadow.
    "etc/shadow": ("file", 0o640, 0, 42),
    "root": ("dir", 0o700, 0, 0),
    "home/demo": ("dir", 0o755, 1000, 1000),
    "tmp": ("dir", 0o1777, 0, 0),
}
# The folders that may be sticky.
STICKY = {"tmp", "var/tmp", "run/lock"}


def check_modes(entries, _src, setuid=()):
    """The modes check; setuid names the programs that may be setuid, as
    root's at mode 4755: sudo in the VM flavour's root."""
    by_path = {e.path: e for e in entries}
    failures = []
    for e in entries:
        if e.mode & 0o6000 and not (e.path in setuid and e.kind == "file" and e.mode == 0o4755
                                    and (e.uid, e.gid) == (0, 0)):
            failures.append(f"/{e.path} is setuid or setgid, mode {e.mode:04o}")
        if e.mode & 0o1000 and e.path not in STICKY:
            failures.append(f"/{e.path} is sticky, mode {e.mode:04o}")
    for path, want in EXPECTED.items():
        e = by_path.get(path)
        got = (e.kind, e.mode, e.uid, e.gid) if e else None
        if got != want:
            failures.append(f"/{path} is {got}, not {want} (kind, mode, owner, group)")
    return failures


def check_review(entries, src):
    theirs = {}
    for rel in demo.review_files(src):
        with open(os.path.join(src, "tools/vt", rel), "rb") as f:
            theirs[rel] = f.read()
    if not theirs:
        return [f"{src}/tools/vt holds none of the VT review's files"]
    prefix = demo.REVIEW + "/"
    ours = {e.path[len(prefix):]: e.data for e in entries
            if e.path.startswith(prefix) and e.kind == "file"}
    failures = []
    for rel in sorted(set(theirs) | set(ours)):
        if rel not in ours:
            failures.append(f"the image has no /{prefix}{rel}")
        elif rel not in theirs:
            failures.append(f"/{prefix}{rel} is not one of the VT review's files in vtium's tools/vt")
        elif ours[rel] != theirs[rel]:
            failures.append(f"/{prefix}{rel} differs from vtium's tools/vt/{rel}")
    programs = [REVIEW_PROGRAM]
    if "card.map" in theirs:
        programs.append("usr/lib/vtium-demo/specimens")
    for path in programs:
        program = next((e for e in entries if e.path == path and e.kind == "file"), None)
        if not program:
            failures.append(f"the image has no /{path}")
        elif not program.mode & 0o001:
            failures.append(f"the demo user cannot run /{path}")
    return failures


def locale_scripts(entries):
    """Each locale mode script in the image: its language, which is its
    file's name without .sh, then the LANG it sets and the keyboard layout
    it names, or None for one it does not name."""
    out = []
    for e in sorted(entries, key=lambda e: e.path):
        if e.kind != "file" or not e.path.startswith(LOCALE_SCRIPTS + "/") or not e.path.endswith(".sh"):
            continue
        text = e.data.decode("utf-8", "replace")
        lang = re.search(r"^\s*export LANG=(\S+)", text, re.M)
        layout = re.search(r"xkb-layout = (\w+)", text)
        out.append((posixpath.basename(e.path)[:-3], lang and lang.group(1), layout and layout.group(1)))
    return out


def run_set_lang(script, conf, tag):
    """Runs the start script's set-lang, the bytes script, with the kernel
    command line vtium.demo.lang=TAG and conf as vtium.conf, and returns the
    xkb-layout= values of the vtium.conf it leaves and the locale file it
    writes."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = {name: os.path.join(tmp, name) for name in ("set-lang", "cmdline", "vtium.conf", "locale.conf")}
        for name, data in (("set-lang", script), ("vtium.conf", conf),
                           ("cmdline", f"console=hvc0 vtium.demo.lang={tag} quiet\n".encode())):
            with open(paths[name], "wb") as f:
                f.write(data)
        subprocess.run(["sh", paths["set-lang"], paths["cmdline"], paths["vtium.conf"], paths["locale.conf"]],
                       check=True, capture_output=True)
        with open(paths["vtium.conf"], encoding="utf-8") as f:
            layouts = re.findall(r"^xkb-layout=(.*)$", f.read(), re.M)
        with open(paths["locale.conf"], encoding="utf-8") as f:
            return layouts, f.read()


def check_lang(entries, _src):
    by_path = {e.path: e for e in entries}
    for path in (SET_LANG, VTIUM_CONF):
        if path not in by_path:
            return [f"the image has no /{path}"]
    scripts = locale_scripts(entries)
    if not scripts:
        return [f"the image has no locale mode script in /{LOCALE_SCRIPTS}"]
    failures = []
    for lang, want_lang, want_layout in scripts:
        if not want_lang or not want_layout:
            failures.append(f"/{LOCALE_SCRIPTS}/{lang}.sh names no LANG or no xkb-layout that this check can read")
            continue
        layouts, locale = run_set_lang(by_path[SET_LANG].data, by_path[VTIUM_CONF].data, lang)
        if layouts != [want_layout] or locale != f"LANG={want_lang}\n":
            failures.append(f"vtium.demo.lang={lang} gives xkb-layout {layouts} and {locale.strip()!r}, "
                            f"where {lang}.sh names {want_layout} and LANG={want_lang}")
    return failures


def welcome_picture(script):
    """The picture the welcome script shows when it is given none."""
    found = re.search(r"(?m)^picture=\$\{1:-/([^}]+)\}$", script)
    return found and found.group(1)


def check_welcome(entries, _src):
    files = {e.path: e for e in entries if e.kind == "file"}
    failures = [f"the image has no /{path}" for path in (WELCOME, THINGS) if path not in files]
    if failures:
        return failures
    picture = welcome_picture(files[WELCOME].data.decode("utf-8", "replace"))
    if not picture:
        failures.append(f"/{WELCOME} names no picture as picture=${{1:-PATH}}")
    elif picture not in files:
        failures.append(f"the image has no /{picture}, the picture /{WELCOME} shows")
    if HELP not in files:
        failures.append(f"the image has no /{HELP}")
    elif files[HELP].mode != 0o755:
        failures.append(f"/{HELP} is mode {files[HELP].mode:04o}, not 0755")
    by_path = {e.path: e for e in entries}
    link = by_path.get(WELCOME_LINK)
    if link is None or link.kind != "link":
        failures.append(f"the image has no link /{WELCOME_LINK}")
    elif resolve(by_path, WELCOME_LINK) is not files[WELCOME]:
        failures.append(f"/{WELCOME_LINK} leads to {link.target}, not to /{WELCOME}")
    text = files[THINGS].data.decode("utf-8", "replace")
    return failures + [f"/{THINGS} does not name the locale mode script {lang}.sh"
                       for lang, _, _ in locale_scripts(entries)
                       if not re.search(rf"\b{re.escape(lang)}\.sh\b", text)]


def unpack(entries, root):
    """Writes the image's folders, files and links under root. A device is
    left out, since only root may make one."""
    for e in sorted(entries, key=lambda e: e.path.split("/")):
        path = os.path.join(root, e.path)
        if e.kind == "dir":
            os.makedirs(path, exist_ok=True)
        elif e.kind == "file":
            with open(path, "wb") as f:
                f.write(e.data)
            os.chmod(path, e.mode)
        elif e.kind == "link":
            os.symlink(e.target, path)
    for e in entries:
        if e.kind == "dir":
            os.chmod(os.path.join(root, e.path), e.mode)


def give_back(tmp):
    """Makes every folder under tmp its owner's to change again, so that the
    copy of a root can be removed: the folders the image keeps from others,
    such as /root, are its owner's alone."""
    for dirpath, dirnames, _ in os.walk(tmp):
        for d in dirnames:
            full = os.path.join(dirpath, d)
            if not os.path.islink(full):
                os.chmod(full, 0o755)


def check_config(entries, _src, vtium_bin=None, own=False):
    """vtium check-config on the image's vtium.conf in a copy of its root:
    with vtium and its font helper from vtium_bin, built for this machine,
    or with own, the root's own, which are built for this machine."""
    if not vtium_bin and not own:
        return ["this check needs --vtium-bin, the folder of vtium and vtium-font-helper built for this machine"]
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "root")
        os.makedirs(root)
        unpack(entries, root)
        if own:
            vtium, helper = "-", "-"
        else:
            # A vtium before 0.1.0-alpha.14 has its font helper inside it, so
            # there is no helper program to put over the image's.
            vtium, helper = os.path.join(vtium_bin, "vtium"), os.path.join(vtium_bin, "vtium-font-helper")
            helper = helper if os.path.exists(helper) else "-"
        run = subprocess.run(
            [os.path.join(HERE, "inroot"), root, vtium, helper,
             "check-config", "--no-devices", "/" + VTIUM_CONF],
            capture_output=True, text=True)
        give_back(tmp)
    if run.returncode != 0:
        return [f"vtium check-config exits {run.returncode} on /{VTIUM_CONF}:"] + \
            [line for line in (run.stdout + run.stderr).splitlines() if line]
    return []


def lookup(by_path, path):
    """The entry path names in the image, with the links on its way and at
    its end followed, or None."""
    done = ""
    parts = path.split("/")
    for _ in range(40):
        if not parts:
            return by_path.get(done or ".")
        part = parts.pop(0)
        here = posixpath.normpath(posixpath.join(done, part)) if done else part
        e = by_path.get(here)
        if e is None:
            return None
        if e.kind == "link":
            base = "" if e.target.startswith("/") else posixpath.dirname(here)
            target = posixpath.normpath(posixpath.join(base, e.target.lstrip("/")))
            parts = [p for p in target.split("/") if p and p != "."] + parts
            done = ""
        else:
            done = here
    return None


INITTAB = "etc/inittab"


def check_init(entries, _src):
    """Each program busybox init's table starts is a program in the image.
    A table that names one the image lacks starts nothing at that point: the
    Debian root has no /sbin/reboot, for one."""
    by_path = {e.path: e for e in entries}
    table = lookup(by_path, INITTAB)
    if table is None or table.kind != "file":
        return [f"the image has no /{INITTAB}"]
    failures = []
    for n, line in enumerate(table.data.decode("utf-8", "replace").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = line.split(":", 3)
        if len(fields) != 4 or not fields[3].split():
            failures.append(f"/{INITTAB}:{n} is not a line of busybox init's table: {line}")
            continue
        program = fields[3].split()[0].lstrip("-")
        found = lookup(by_path, program.lstrip("/"))
        if not program.startswith("/") or found is None or found.kind != "file" or not found.mode & 0o111:
            failures.append(f"/{INITTAB}:{n} starts {program}, which is no program in the image")
    return failures


# The folders of the demo's own files, which build/demo.py stages in the
# roots.
GUEST_FOLDERS = tuple(os.path.join(demo.REPO, f) for f in ("guest", demo.GUEST_VM))
# A read and the words after it, up to the end of its command.
READ = re.compile(r"(?:^|[\s;&|(!])read\s+([^;&|<>\n]*)")
# The shells whose read takes -t, -d and -n: busybox's sh and bash.
READ_SHELLS = ("busybox", "bash")


def guest_paths():
    """The paths in a root of the demo's files from guest/ and guest-vm/."""
    paths = set()
    for top in GUEST_FOLDERS:
        for dirpath, _, filenames in os.walk(top):
            paths.update(os.path.relpath(os.path.join(dirpath, n), top).replace(os.sep, "/") for n in filenames)
    return paths


def shell_reads(text):
    """The numbers of the lines of a shell script whose read takes an option
    besides -r, which POSIX's read alone takes."""
    lines = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        for m in READ.finditer(line):
            if any(re.fullmatch(r"-[A-Za-z]+", w) and set(w[1:]) - {"r"} for w in m[1].split()):
                lines.append(n)
                break
    return lines


def check_scripts(entries, _src):
    """Each of the demo's scripts names a program the image holds in its #!
    line, and one whose read takes -t, -d or -n runs under busybox or bash.
    vtium-demo-video's #! line named /bin/sh, the roots' dash, which stopped
    it at its first read -t with "read: Illegal option -t"."""
    by_path = {e.path: e for e in entries}
    failures = []
    for path in sorted(guest_paths()):
        e = by_path.get(path)
        if e is None or e.kind != "file" or not e.data.startswith(b"#!"):
            continue
        text = e.data.decode("utf-8", "replace")
        words = text.splitlines()[0][2:].split()
        program = lookup(by_path, words[0].lstrip("/")) if words else None
        if program is None or program.kind != "file" or not program.mode & 0o111:
            failures.append(f"/{path} runs under {words[0] if words else 'nothing'}, which is no program in the image")
            continue
        shell = posixpath.basename(program.path)
        reads = shell_reads(text)
        if reads and shell not in READ_SHELLS:
            failures.append(f"/{path} runs under {words[0]}, which is {shell}, and its read on line "
                            f"{', '.join(map(str, reads))} takes an option that only busybox's sh and bash take")
    return failures


def check_distro(entries, _src, label=None):
    """The Debian root carries what unkernel's base needs of a distribution's
    root, none of the base's own files, and not the virtual machine's
    file that would make its welcome and vtium-review describe the VM."""
    failures = []
    if label != rootfs.LABEL:
        failures.append(f"the disk's label is {label!r}, not {rootfs.LABEL!r}")
    by_path = {e.path: e for e in entries}
    init = lookup(by_path, "sbin/init")
    if init is None or init.kind != "file" or not init.mode & 0o111:
        failures.append("/sbin/init leads to no program")
    failures += [f"/{e.path} is in unkernel's base layer's folder /usr/lib/kw" for e in entries
                 if e.path == "usr/lib/kw" or e.path.startswith("usr/lib/kw/")]
    # Without a name the base keeps none of the visitor's changes.
    name = by_path.get(rootfs.KW_DISTRO)
    text = name.data.decode("utf-8", "replace").strip() if name and name.kind == "file" else ""
    if not rootfs.DISTRO_NAME.match(text):
        failures.append(f"/{rootfs.KW_DISTRO} names no distribution of a-z and 0-9 ({text!r}), "
                        "so unkernel's base would keep none of the visitor's changes")
    image = by_path.get(rootfs.KW_IMAGE)
    if image is None or image.kind != "file" or not image.data.strip():
        failures.append(f"/{rootfs.KW_IMAGE} names no image id")
    if VIRTUAL_MACHINE in by_path:
        failures.append(f"/{VIRTUAL_MACHINE} is the virtual machine's, so the welcome and vtium-review "
                        "would describe the virtual machine in the browser")
    failures += [f"/{path} is the virtual machine's, and the browser's root gives the demo user no root"
                 for path in (SUDO, SUDO_RULE) if path in by_path]
    return failures


# The VM's busybox init table starts vtium on each of these VTs.
VM_VTS = ("tty1", "tty2")
DHCP = "usr/lib/vtium-demo/dhcp"


def check_vm(entries, _src):
    """The VM flavour's root boots on its own kernel: it carries none of
    unkernel's base, neither its layer nor a name for it, its init is a
    program, busybox init's table starts vtium on tty1 and on tty2, each
    again whenever it exits, the DHCP script rcS names is a program, and it
    holds the file that makes its welcome and vtium-review describe the
    virtual machine."""
    by_path = {e.path: e for e in entries}
    failures = []
    init = lookup(by_path, "sbin/init")
    if init is None or init.kind != "file" or not init.mode & 0o111:
        failures.append("/sbin/init leads to no program")
    failures += [f"/{e.path} is unkernel's base's, which the virtual machine does not boot on"
                 for e in entries if e.path in (rootfs.KW_DISTRO, rootfs.KW_IMAGE, "usr/lib/kw")
                 or e.path.startswith("usr/lib/kw/")]
    table = lookup(by_path, INITTAB)
    lines = table.data.decode("utf-8", "replace").splitlines() if table is not None and table.kind == "file" else []
    started = []
    for line in lines:
        fields = line.split(":", 3)
        if line.lstrip().startswith("#") or len(fields) != 4 or fields[2] != "respawn":
            continue
        words = fields[3].split()
        if words and words[0] == "/usr/bin/vtium":
            started += [w[len("--vt="):] for w in words[1:] if w.startswith("--vt=")]
    if sorted(started) != sorted(VM_VTS):
        failures.append(f"/{INITTAB} respawns vtium on {', '.join(started) or 'no VT'}, "
                        f"not on {' and '.join(VM_VTS)}")
    dhcp = lookup(by_path, DHCP)
    if dhcp is None or dhcp.kind != "file" or not dhcp.mode & 0o111:
        failures.append(f"the root has no program /{DHCP}, the script rcS gives udhcpc")
    marker = by_path.get(VIRTUAL_MACHINE)
    if marker is None or marker.kind != "file":
        failures.append(f"the root has no /{VIRTUAL_MACHINE}, so the welcome and vtium-review "
                        "would describe the browser")
    return failures


def check_sudo(entries, _src, visudo=True):
    """The VM flavour's root gives the demo user root through sudo, with no
    password (decision 231): sudo is root's setuid program, /etc/hosts names
    the machine, which sudo looks up, the rule in /etc/sudoers.d/demo is
    root's at mode 0440 and gives demo every command with no password, and,
    where visudo is true, the root's own visudo -c
    passes the root's sudoers files, their owners and modes. visudo runs as
    root of a user namespace, chrooted in a copy of the root, so the copy's
    files, which are this user's, are root's there."""
    by_path = {e.path: e for e in entries}
    failures = []
    sudo = by_path.get(SUDO)
    if sudo is None or sudo.kind != "file" or sudo.mode != 0o4755 or (sudo.uid, sudo.gid) != (0, 0):
        got = f"mode {sudo.mode:04o}, owner {sudo.uid}:{sudo.gid}" if sudo else "missing"
        failures.append(f"/{SUDO} is not root's setuid program at mode 4755 ({got})")
    name = by_path.get(HOSTNAME)
    machine = name.data.decode("utf-8", "replace").strip() if name and name.kind == "file" else ""
    hosts = by_path.get(HOSTS)
    named = {word for line in (hosts.data.decode("utf-8", "replace").splitlines() if hosts and hosts.kind == "file"
                               else []) for word in line.split("#", 1)[0].split()[1:]}
    if not machine or machine not in named:
        failures.append(f"/{HOSTS} does not name the machine {machine!r} that /{HOSTNAME} names, "
                        "so sudo warns at each run that it cannot resolve it")
    rule = by_path.get(SUDO_RULE)
    if rule is None or rule.kind != "file":
        failures.append(f"the root has no /{SUDO_RULE}, the rule that gives the demo user root")
        return failures
    if rule.mode != 0o440 or (rule.uid, rule.gid) != (0, 0):
        failures.append(f"/{SUDO_RULE} is mode {rule.mode:04o}, owner {rule.uid}:{rule.gid}, "
                        "not root's at 0440, so sudo ignores it")
    if not DEMO_RULE.search(rule.data.decode("utf-8", "replace")):
        failures.append(f"/{SUDO_RULE} has no line that gives demo every command with no password: "
                        "demo ALL=(ALL:ALL) NOPASSWD: ALL")
    if not visudo:
        return failures
    if HOST != flavours.AMD64.triple:
        return failures + [f"this check runs the root's own /{VISUDO}, which needs an x86-64 machine"]
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "root")
        os.makedirs(root)
        unpack(entries, root)
        run = subprocess.run(["unshare", "--map-root-user", "chroot", root, "/" + VISUDO, "-c"],
                             capture_output=True, text=True)
        give_back(tmp)
    if run.returncode != 0:
        failures += [f"visudo -c exits {run.returncode}:"] + \
            [line for line in (run.stdout + run.stderr).splitlines() if line]
    return failures


def vm_apt():
    """The VM flavour's apt: Debian's snapshot of root.tsv's date."""
    return mirror.snapshot(mirror.fetch.read_settings(mirror.PINS), flavours.VM.arch.debian)


def check_apt(entries, _src, apt=mirror.COPY):
    """apt in the root knows the packages of apt's address with no apt-get
    update: its lists match InRelease, and its sources name the one suite
    at that address, the site's copy of Debian in the browser's roots."""
    by_path = {e.path: e for e in entries}
    suite = mirror.fetch.read_settings(mirror.PINS)["suite"]
    prefix = f"{mirror.LISTS}/{apt.prefix(suite)}"
    inrelease = by_path.get(prefix + "InRelease")
    if inrelease is None or inrelease.kind != "file":
        return [f"the root has no /{prefix}InRelease, so apt knows no package of {apt.uri}"]
    failures = []
    listed = mirror.release_files(inrelease.data.decode("utf-8", "replace"))
    for arch in apt.arches:
        index = mirror.index_path(arch, "Packages")
        e = by_path.get(prefix + index.replace("/", "_"))
        if e is None or e.kind != "file":
            failures.append(f"the root has no list of {index}")
        elif listed.get(index) != (mirror.hashlib.sha256(e.data).hexdigest(), len(e.data)):
            failures.append(f"the root's list of {index} is not the one InRelease names")
    sources = [e for e in entries if e.kind in ("file", "link")
               and (e.path == "etc/apt/sources.list" or e.path.startswith("etc/apt/sources.list.d/"))]
    if [e.path for e in sources] != [mirror.SOURCES]:
        failures.append(f"the root's apt sources are {', '.join('/' + e.path for e in sources) or 'none'}, "
                        f"not /{mirror.SOURCES} alone")
    elif sources[0].kind != "file":
        failures.append(f"/{mirror.SOURCES} is not a file")
    else:
        fields = {}
        for line in sources[0].data.decode("utf-8", "replace").splitlines():
            if line and not line.startswith("#") and ":" in line:
                key, _, value = line.partition(":")
                fields.setdefault(key, []).append(value.strip())
        want = {"Types": ["deb"], "URIs": [apt.uri], "Suites": [suite],
                "Components": [mirror.COMPONENT], "Signed-By": [mirror.KEYRING]}
        if fields != want:
            failures.append(f"/{mirror.SOURCES} names {fields}, not {want}")
    return failures


# A licence expression that names the GPL, the LGPL or the AGPL, read here
# apart from build/pages.py, so that the check does not take the page's own
# choice of rows on trust.
COPYLEFT = re.compile(r"(?<![A-Za-z])[AL]?GPL(?![A-Za-z])")


def check_sources(entries, _src):
    """The licence list of the Debian root covers each package of dpkg's
    status file, at its exact version, and sources.html links the source
    of each GPL or LGPL one at that version."""
    by_path = {e.path: e for e in entries}
    status = by_path.get(rootfs.STATUS)
    if status is None or status.kind != "file":
        return [f"the root has no /{rootfs.STATUS}"]
    listed = by_path.get(LICENCE_LIST)
    if listed is None or listed.kind != "file":
        return [f"the root has no licence list, /{LICENCE_LIST}"]
    try:
        installed = rootfs.read_status(status.data.decode("utf-8"))
    except rootfs.RootError as err:
        return [f"/{rootfs.STATUS}: {err}"]
    rows = [tuple(line.split("\t")) for line in listed.data.decode("utf-8").splitlines()
            if line and not line.startswith("#")]
    rows = [r for r in rows if len(r) == 5]
    by_component = {}
    for r in rows:
        by_component.setdefault(r[1], []).append(r)
    failures = []
    try:
        linked = {(c, v): s for c, v, _, s in pages.gpl_rows(rows)}
    except pages.SiteError as err:
        failures.append(f"sources.html: {err}")
        linked = {}
    for name, (version, src, src_version) in sorted(installed.items()):
        link = rootfs.SNAPSHOT.format(src, src_version)
        own = by_component.get(name)
        if not own:
            failures.append(f"the root's package {name} {version} has no row in the licence list")
            continue
        for path, _, v, licence, source in own:
            if (v, source) != (version, link):
                failures.append(f"the licence list gives {path} to {name} {v} with the source {source}, "
                                f"and dpkg's status file gives {version}, whose source is {link}")
        licences = {licence for _, _, _, licence, _ in own}
        if any(COPYLEFT.search(lic) for lic in licences) and linked.get((name, version)) != link:
            failures.append(f"sources.html does not link the source of {name} {version}, under "
                            f"{' and '.join(sorted(licences))}, at {link}")
    return failures


REVIEW_FONTS = "usr/share/vtium-demo/review-fonts.tsv"
# The lists that make fonts active for vtium: the batch file and the
# packages' and root's list folders.
BATCH_LISTS = re.compile(r"^(etc/vtium/batch\.conf|usr/share/vtium/batch\.d/[^/]+\.conf|etc/vtium/batch\.d/[^/]+\.conf)$")
# A font set's source line that names a font file by its path.
FONT_PATH = re.compile(r"^[a-z-]+=(?:outline|file|bdf):(/.+)$", re.M)


def read_review_fonts(text):
    """The rows of the review's font list: its packages, its sizes and its
    map, Arch path -> Debian path."""
    packages, sizes, paths = [], None, {}
    for line in text.splitlines():
        cols = line.split("\t")
        if cols[0] == "package" and len(cols) == 2:
            packages.append(cols[1])
        elif cols[0] == "size" and len(cols) == 3:
            sizes = (int(cols[1]), int(cols[2]))
        elif cols[0] == "path" and len(cols) == 3:
            paths[cols[1]] = cols[2]
    return packages, sizes, paths


def check_reviewfonts(entries, _src, apt=mirror.COPY):
    """The Debian root's offer of the review's fonts holds together: the
    list's packages and sizes are the site's copy's, and every font the
    review's font sets name is in the root and active, or is a package's."""
    by_path = {e.path: e for e in entries}
    listed = by_path.get(REVIEW_FONTS)
    if listed is None or listed.kind != "file":
        return [f"the root has no /{REVIEW_FONTS}"]
    packages, sizes, paths = read_review_fonts(listed.data.decode("utf-8", "replace"))
    failures = []
    if sorted(packages) != sorted(mirror.PACKAGES):
        failures.append(f"/{REVIEW_FONTS} names the packages {', '.join(packages)}, not the site's copy's "
                        f"{', '.join(mirror.PACKAGES)}")
    pins = mirror.fetch.read_pins(mirror.PINS)
    suite = mirror.fetch.read_settings(mirror.PINS)["suite"]
    want = {name: pins[name].version for name in mirror.PACKAGES if name in pins}
    download = installed = 0
    found = set()
    for arch in apt.arches:
        index = mirror.index_path(arch, "Packages").replace("/", "_")
        e = by_path.get(f"{mirror.LISTS}/{apt.prefix(suite)}{index}")
        if e is None:
            continue
        for block in re.split(rb"\n\n+", e.data):
            name = re.match(rb"Package: (\S+)", block)
            if not name or name.group(1).decode() not in want:
                continue
            fields = mirror.stanzas(block.decode("utf-8", "replace"))[0]
            if fields.get("Version") == want[fields["Package"]] and fields["Package"] not in found:
                found.add(fields["Package"])
                download += int(fields["Size"])
                installed += int(fields["Installed-Size"]) * 1024
    if found != set(want):
        failures.append(f"the root's apt lists lack {', '.join(sorted(set(want) - found))} at the pinned versions")
    elif sizes != (download, installed):
        failures.append(f"/{REVIEW_FONTS} gives the sizes {sizes}, and the root's apt lists "
                        f"{(download, installed)}")
    active = set()
    for e in entries:
        if e.kind == "file" and BATCH_LISTS.match(e.path):
            active |= {line.strip() for line in e.data.decode("utf-8", "replace").splitlines()
                       if line.strip().startswith("/")}
    prefix = f"{demo.REVIEW}/sections/frits/"
    frits = [e for e in entries if e.kind == "file" and e.path.startswith(prefix) and e.path.endswith(".vtfrit")]
    if not frits:
        failures.append(f"the root has none of the review's font sets in /{prefix}")
    for e in sorted(frits, key=lambda e: e.path):
        for path in FONT_PATH.findall(e.data.decode("utf-8", "replace")):
            font = lookup(by_path, path.lstrip("/"))
            if font is not None and font.kind == "file":
                if path not in active:
                    failures.append(f"/{e.path} names {path}, which no batch list in the root activates")
            elif path not in paths:
                failures.append(f"/{e.path} names {path}, which is neither in the root nor in "
                                f"/{REVIEW_FONTS}'s map")
    service = lookup(by_path, demo.REVIEW_SERVICE.lstrip("/"))
    if service is None or service.kind != "file" or not service.mode & 0o111:
        failures.append(f"the root has no font service {demo.REVIEW_SERVICE}")
    return failures


REVIEW_CONF = "tools/vt/config/vtium.conf"


def top_settings(text):
    """The settings of a vtium.conf's top level, before its first section:
    each key with its value, or None for a switch written as its bare
    name, in the file's order."""
    settings = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            break
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        settings.append((key.strip(), value.strip() if sep else None))
    return settings


def written(key, value):
    return key if value is None else f"{key}={value}"


def check_reviewconf(entries, src):
    """The image's vtium.conf sets each setting of the review's own
    vtium.conf, which make vt-accept gives vtium, as that file writes it."""
    path = os.path.join(src, REVIEW_CONF)
    if not os.path.isfile(path):
        return [f"{src} has no {REVIEW_CONF}, the review's own vtium.conf"]
    with open(path, encoding="utf-8") as f:
        theirs = top_settings(f.read())
    conf = next((e for e in entries if e.path == VTIUM_CONF and e.kind == "file"), None)
    if conf is None:
        return [f"the image has no /{VTIUM_CONF}"]
    ours = dict(top_settings(conf.data.decode()))
    return [f"/{VTIUM_CONF} does not set {written(key, value)}, which vtium's {REVIEW_CONF} sets "
            f"for the review's pages" + (f" (it has {written(key, ours[key])})" if key in ours else "")
            for key, value in theirs if key not in ours or ours[key] != value]


# The font set vtium draws where vtium.conf names no font: cullet-mono, in
# every build that adds a feature on top of minspec, as each flavour's does
# (vtium's ADR-1204 D2 and its font::DEFAULT_SETS). Every root draws it, as
# a default install does (decision 257 of vtium's steering record).
DEFAULT_FRIT = "cullet-mono"
# The folder of vtium's font sets in the root, the category folders vtium
# looks in after the folder itself, in its order, and the folder of layers
# (vtium's ADR-1204 D3, D5 and D9).
FRITS_DIR = "etc/vtium/fonts"
FRIT_CATEGORIES = ("console", "classic", "code", "nerd", "scripts", "small")
LAYERS_DIR = f"{FRITS_DIR}/layers"
# The layers the default set must have to draw what the demo shows: GNU
# Unifont, which draws Han, kana, Hangul, Hebrew and the rest of Unicode,
# and Noto Color Emoji.
DEFAULT_LAYERS = ("noto-emoji", "unifont")
# vtium's own font folder: with no /etc/vtium/batch.conf, vtium takes the
# list of a fresh install, which holds the fonts vtium installs there.
VTIUM_FONTS = "usr/share/vtium/fonts/"
# The demo user's ids, which vtium config fonts runs as: it refuses to run
# as root.
DEMO_USER = "1000:1000"
# A font set's or layer's source line: its kind and what it names.
SOURCE = re.compile(r"^source=([a-z]+):(.+)$", re.M)
LAYER = re.compile(r"^layer=(\S+)$", re.M)


def conf_sections(text):
    """The settings of a vtium.conf by section, (kind, name) to a dict of
    key to value, with the top level as ("", "")."""
    sections, here = {("", ""): {}}, ("", "")
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        head = re.match(r"^\[(\S+)(?:\s+(.+?))?\]$", line)
        if head:
            here = (head.group(1), head.group(2) or "")
            sections.setdefault(here, {})
            continue
        key, sep, value = line.partition("=")
        sections[here][key.strip()] = value.strip() if sep else None
    return sections


def font_families(data):
    """The family names a font file gives in its name table, its name IDs 1
    and 16, in each face of a collection; empty for a file that is no
    TrueType or OpenType font."""
    families = set()
    offsets = [0]
    if data[:4] == b"ttcf" and len(data) >= 12:
        count = struct.unpack(">I", data[8:12])[0]
        offsets = list(struct.unpack(f">{count}I", data[12:12 + 4 * count]))
    for base in offsets:
        if data[base:base + 4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            continue
        tables = struct.unpack(">H", data[base + 4:base + 6])[0]
        for i in range(tables):
            tag, _, off, _ = struct.unpack(">4sIII", data[base + 12 + 16 * i:base + 28 + 16 * i])
            if tag != b"name":
                continue
            _, count, strings = struct.unpack(">HHH", data[off:off + 6])
            for j in range(count):
                platform_id, _, _, name_id, length, at = struct.unpack(
                    ">6H", data[off + 6 + 12 * j:off + 18 + 12 * j])
                if name_id not in (1, 16):
                    continue
                raw = data[off + strings + at:off + strings + at + length]
                families.add(raw.decode("utf-16-be" if platform_id in (0, 3) else "latin-1", "replace"))
    return families


def default_frit_failures(entries):
    """Why the root's default font set would not draw as decision 257 asks,
    read from the image alone: vtium.conf names a font, the set or a layer
    file is missing, the set lacks a layer of DEFAULT_LAYERS, or a source of
    the set or its layers names a font the root does not hold and activate."""
    by_path = {e.path: e for e in entries}
    failures = []
    conf = lookup(by_path, VTIUM_CONF)
    if conf is None or conf.kind != "file":
        return [f"the image has no /{VTIUM_CONF}"]
    sections = conf_sections(conf.data.decode("utf-8", "replace"))
    if "font-name" in sections[("", "")]:
        failures.append(f"/{VTIUM_CONF} names the font {sections[('', '')]['font-name']} at its top level")
    for (kind, name), keys in sorted(sections.items()):
        look = keys.get("look") if kind == "head" else None
        if look and "font-name" in sections.get(("look", look), {}):
            failures.append(f"/{VTIUM_CONF}'s head {name} draws the look {look}, which names the font "
                            f"{sections[('look', look)]['font-name']}")
    frit = next((e for e in (lookup(by_path, f"{FRITS_DIR}/{d}{DEFAULT_FRIT}.vtfrit")
                             for d in [""] + [c + "/" for c in FRIT_CATEGORIES])
                 if e is not None and e.kind == "file"), None)
    if frit is None:
        return failures + [f"the root has no font set {DEFAULT_FRIT} in /{FRITS_DIR} or its category folders"]
    text = frit.data.decode("utf-8", "replace")
    layers = LAYER.findall(text)
    failures += [f"the font set {DEFAULT_FRIT} has no layer={name}" for name in DEFAULT_LAYERS if name not in layers]
    sources = [(f"the font set {DEFAULT_FRIT}", kind, value.strip()) for kind, value in SOURCE.findall(text)]
    for name in layers:
        layer = lookup(by_path, f"{LAYERS_DIR}/{name}.vtlayer")
        if layer is None or layer.kind != "file":
            failures.append(f"the font set {DEFAULT_FRIT} names the layer {name}, and the root has no "
                            f"/{LAYERS_DIR}/{name}.vtlayer")
            continue
        sources += [(f"the layer {name}", kind, value.strip())
                    for kind, value in SOURCE.findall(layer.data.decode("utf-8", "replace"))]
    active = set()
    for e in entries:
        if e.kind == "file" and BATCH_LISTS.match(e.path):
            active |= {line.strip().lstrip("/") for line in e.data.decode("utf-8", "replace").splitlines()
                       if line.strip().startswith("/")}
    if lookup(by_path, "etc/vtium/batch.conf") is None:
        active |= {e.path for e in entries if e.kind == "file" and e.path.startswith(VTIUM_FONTS)}
    families = None
    for where, kind, value in sources:
        if kind != "font":
            font = lookup(by_path, value.lstrip("/"))
            if font is None or font.kind != "file":
                failures.append(f"{where} names {kind}:{value}, which is not a file in the root")
            elif value.lstrip("/") not in active:
                failures.append(f"{where} names {kind}:{value}, which no batch list in the root activates")
            continue
        if families is None:
            families = set()
            for path in sorted(active):
                font = lookup(by_path, path)
                if font is not None and font.kind == "file":
                    families |= font_families(font.data)
        if value not in families:
            failures.append(f"{where} names font:{value}, and no font the root activates is of that family")
    return failures


def check_defaultfont(entries, _src, vtium_bin=None, own=False):
    """The default font set of the root draws what the demo shows, as a
    default install draws it (default_frit_failures), and vtium-config,
    run as the demo user in a copy of the root, lists the set with no font
    missing: with vtium-config from vtium_bin, built for this machine, or
    with own, the root's own."""
    failures = default_frit_failures(entries)
    if not vtium_bin and not own:
        return failures + ["this check needs --vtium-bin, the folder of vtium, vtium-font-helper and "
                           "vtium-config built for this machine"]
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "root")
        os.makedirs(root)
        unpack(entries, root)
        env = dict(os.environ, INROOT_USER=DEMO_USER)
        if own:
            vtium, helper = "-", "-"
        else:
            vtium, helper = os.path.join(vtium_bin, "vtium"), os.path.join(vtium_bin, "vtium-font-helper")
            helper = helper if os.path.exists(helper) else "-"
            env["INROOT_CONFIG"] = os.path.join(vtium_bin, "vtium-config")
        run = subprocess.run([os.path.join(HERE, "inroot"), root, vtium, helper, "config", "fonts"],
                             capture_output=True, text=True, env=env)
        give_back(tmp)
    rows = [line.split("\t") for line in run.stdout.splitlines()]
    row = next((r for r in rows if r[0] == DEFAULT_FRIT), None)
    if row is None or len(row) < 2:
        failures.append(f"vtium config fonts lists no font set {DEFAULT_FRIT} (it exits {run.returncode}):")
        failures += [line for line in (run.stdout + run.stderr).splitlines() if line]
    elif row[1] != "reads" or (len(row) > 2 and row[2]):
        failures.append(f"vtium config fonts lists the font set {DEFAULT_FRIT} as {row[1]}, missing "
                        f"{row[2] if len(row) > 2 else 'nothing'}")
        failures += [line for line in run.stdout.splitlines() if line.startswith(f"Font set {DEFAULT_FRIT} ")]
    return failures


def find_library(by_path, name, libs=gpu.AARCH64):
    """The path of the file the dynamic loader loads for the library name,
    in the first of libs.loader_dirs that has it, or None."""
    for folder in libs.loader_dirs:
        e = lookup(by_path, f"{folder}/{name}")
        if e is not None and e.kind == "file":
            return f"{folder}/{name}"
    return None


def check_mesa(entries, _src, libs=gpu.AARCH64, framebuffer_off=True):
    """vtium's GPU path loads whole in the root: the libraries vtium opens,
    in libs's folders, the ones they load by a file's name, and every
    library each of them names as NEEDED, followed to its end; and with
    framebuffer_off, as in the GPU root, the root's vtium.conf turns the
    framebuffer off, so vtium draws on the virtio-gpu card's display
    alone."""
    by_path = {e.path: e for e in entries}
    failures = []
    conf = lookup(by_path, gpu.VTIUM_CONF)
    lines = conf.data.splitlines(keepends=True) if conf is not None and conf.kind == "file" else []
    if framebuffer_off and (gpu.GPU_RULE not in lines or gpu.CPU_RULE in lines):
        failures.append(f"/{gpu.VTIUM_CONF} does not turn the framebuffer off with "
                        f"{gpu.GPU_RULE.decode().strip()!r} in place of {gpu.CPU_RULE.decode().strip()!r}")
    start = []
    for rel, what in ((libs.egl, "glvnd's libEGL, which vtium opens"),
                      (libs.gbm, "Mesa's libgbm, which vtium opens"),
                      (libs.gbm_backend, "libgbm's backend")):
        e = lookup(by_path, rel)
        if e is None or e.kind != "file":
            failures.append(f"the root has no /{rel}, {what}")
        else:
            start.append(rel)
    vendor = lookup(by_path, gpu.VENDOR_FILE)
    if vendor is None or vendor.kind != "file":
        failures.append(f"the root has no /{gpu.VENDOR_FILE}, through which glvnd's libEGL finds Mesa's")
    else:
        try:
            library = json.loads(vendor.data)["ICD"]["library_path"]
        except (ValueError, KeyError, TypeError):
            library = None
        found = find_library(by_path, library, libs) if isinstance(library, str) and "/" not in library else None
        if found is None:
            failures.append(f"/{gpu.VENDOR_FILE} names {library!r}, which is no library the loader finds")
        else:
            start.append(found)
    seen = set()
    while start:
        rel = start.pop(0)
        if rel in seen:
            continue
        seen.add(rel)
        try:
            needed = gpu.elf_needed(lookup(by_path, rel).data)
        except gpu.ElfError as err:
            failures.append(f"/{rel}: {err}")
            continue
        for name in needed:
            found = find_library(by_path, name, libs)
            if found is None:
                failures.append(f"/{rel} needs {name}, which is in none of the folders the loader looks in")
            else:
                start.append(found)
    return failures


def tar_entries(image):
    """The entries of the root at image, a tar archive as build/root.py's
    write_tar writes it, with their data."""
    kinds = {tarfile.DIRTYPE: "dir", tarfile.REGTYPE: "file", tarfile.SYMTYPE: "link"}
    out = []
    with tarfile.open(image) as tar:
        for m in tar:
            path = m.name.rstrip("/") or "."
            if path.startswith("./"):
                path = path[2:]
            e = erofs.Entry(path, kinds.get(m.type, "other"), m.mode, m.uid, m.gid, m.linkname)
            if m.isreg():
                e.data = tar.extractfile(m).read()
            out.append(e)
    return out


def root_entries(image):
    """The entries of the root at image, an EROFS disk, with their data, and
    the disk's label; or of a tar archive, which has no label. An EROFS disk
    begins with 1024 zero bytes, which a tar reader would take for an empty
    archive, so its magic decides."""
    with open(image, "rb") as f:
        head = f.read(erofs.SUPER_OFFSET + 4)
    if head[erofs.SUPER_OFFSET:] != erofs.MAGIC.to_bytes(4, "little"):
        return tar_entries(image), None
    disk = erofs.read(image)
    tree = disk.entries()
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "root")
        run = subprocess.run(["fsck.erofs", f"--extract={out}", image], capture_output=True, text=True)
        if run.returncode != 0:
            sys.exit(f"check_image.py: fsck.erofs exits {run.returncode} on {image}: {run.stderr.strip()}")
        for e in tree:
            if e.kind == "file":
                with open(os.path.join(out, e.path), "rb") as f:
                    e.data = f.read()
        for dirpath, dirnames, _ in os.walk(tmp):
            for d in dirnames:
                if not os.path.islink(os.path.join(dirpath, d)):
                    os.chmod(os.path.join(dirpath, d), 0o755)
    return tree, disk.label


CHECKS = {"licences": check_licences, "locale": check_locale, "machine": check_machine,
          "texts": check_texts, "modes": check_modes, "review": check_review, "lang": check_lang,
          "welcome": check_welcome, "config": check_config, "init": check_init,
          "scripts": check_scripts, "distro": check_distro, "vm": check_vm, "sudo": check_sudo, "apt": check_apt,
          "sources": check_sources,
          "mesa": check_mesa, "reviewfonts": check_reviewfonts,
          "reviewconf": check_reviewconf, "defaultfont": check_defaultfont}
# The check of the roots with Mesa alone, of the browser's roots alone, and
# of the VM's root alone.
GPU_CHECKS = ("mesa",)
BROWSER_CHECKS = ("distro",)
VM_CHECKS = ("vm", "sudo")


def default_checks(flavour):
    """The checks make check runs on an image of flavour, a Flavour."""
    return [c for c in CHECKS if (flavour.mesa or c not in GPU_CHECKS)
            and (flavour.vm or c not in VM_CHECKS) and (not flavour.vm or c not in BROWSER_CHECKS)]


def flavour_checks(flavour, vtium_bin=None, label=None):
    """CHECKS, each given what it expects of a root of flavour."""
    libs = gpu.Libraries(flavour.arch.multiarch)
    apt = vm_apt() if flavour.vm else mirror.COPY
    return dict(CHECKS,
                machine=functools.partial(check_machine, arch=flavour.arch),
                modes=functools.partial(check_modes, setuid=(SUDO,) if flavour.vm else ()),
                config=functools.partial(check_config, vtium_bin=vtium_bin, own=flavour.arch.triple == HOST),
                defaultfont=functools.partial(check_defaultfont, vtium_bin=vtium_bin,
                                              own=flavour.arch.triple == HOST),
                distro=functools.partial(check_distro, label=label),
                apt=functools.partial(check_apt, apt=apt),
                reviewfonts=functools.partial(check_reviewfonts, apt=apt),
                mesa=functools.partial(check_mesa, libs=libs, framebuffer_off=not flavour.vm))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vtium-src", required=True)
    parser.add_argument("--vtium-bin")
    parser.add_argument("--flavour", default=flavours.DEBIAN.name, choices=sorted(flavours.FLAVOURS))
    parser.add_argument("image")
    parser.add_argument("checks", nargs="*")
    args = parser.parse_args()
    for name in args.checks:
        if name not in CHECKS:
            parser.error(f"no check {name}; the checks are {', '.join(CHECKS)}")
    flavour = flavours.named(args.flavour)
    entries, label = root_entries(args.image)
    checks = flavour_checks(flavour, args.vtium_bin, label)
    failed = False
    for name in args.checks or default_checks(flavour):
        failures = checks[name](entries, args.vtium_src)
        for line in failures:
            print(f"FAIL {name}: {line}")
        print(f"{'FAIL' if failures else 'ok'}: {name}")
        failed |= bool(failures)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
