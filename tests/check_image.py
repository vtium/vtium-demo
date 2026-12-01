#!/usr/bin/env python3
"""Checks a built demo image, as make check runs it.

    check_image.py --vtium-src DIR IMAGE [CHECK...]

The checks, all of them unless CHECK names some:
    licences  every file and link in the image has one row in its licence
              list, each row names a file the image holds, and each row has
              a licence and a source
    locale    the image's locale mode scripts are vtium's tools/vt/locale/*.sh,
              byte for byte, and no others
    machine   every ELF file in the image is a program or library for
              AArch64, as readelf -h reads its header
    texts     every /usr/share/common-licenses path a package's copyright
              file names is a licence text in the image
    modes     no entry is setuid or setgid, only /tmp is sticky, and
              /etc/shadow, /root, /home/demo and /dev/console keep their
              owners and modes

Each failure is a line that starts with FAIL, and the status is 1 when any
check fails.
"""

import argparse
import gzip
import os
import posixpath
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build"))
import newc  # noqa: E402

LICENCE_LIST = "usr/share/vtium-demo/licences.tsv"
LOCALE_SCRIPTS = "usr/share/vtium-demo/locale"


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


def check_machine(entries, _src):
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
            if machine != ["AArch64"]:
                failures.append(f"/{e.path} is for {machine[0] if machine else 'no machine readelf knows'}, not AArch64")
    return failures


# A path under /usr/share/common-licenses as a copyright file writes it,
# without a full stop that ends its sentence.
COMMON_LICENCE = re.compile(r"/usr/share/common-licenses/([A-Za-z0-9+_.-]*[A-Za-z0-9+_-])")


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
            text = resolve(by_path, f"usr/share/common-licenses/{name}")
            if text is None or text.kind != "file":
                failures.append(f"/{e.path} names /usr/share/common-licenses/{name}, "
                                "which is not a file in the image")
    return failures


# The entries whose owner and mode the builder sets: path -> (kind, mode,
# uid, gid), and for a device its major and minor.
EXPECTED = {
    # The archive's own root: without it the kernel leaves / at 1777, and
    # vtium refuses every font and batch file under a folder others can change.
    ".": ("dir", 0o755, 0, 0),
    "etc/shadow": ("file", 0o600, 0, 0),
    "root": ("dir", 0o700, 0, 0),
    "home/demo": ("dir", 0o755, 1000, 1000),
    "tmp": ("dir", 0o1777, 0, 0),
    "dev/console": ("char", 0o600, 0, 0),
}
CONSOLE = (5, 1)


def check_modes(entries, _src):
    by_path = {e.path: e for e in entries}
    failures = []
    for e in entries:
        if e.mode & 0o6000:
            failures.append(f"/{e.path} is setuid or setgid, mode {e.mode:04o}")
        if e.mode & 0o1000 and e.path != "tmp":
            failures.append(f"/{e.path} is sticky, mode {e.mode:04o}")
    for path, want in EXPECTED.items():
        e = by_path.get(path)
        got = (e.kind, e.mode, e.uid, e.gid) if e else None
        if got != want:
            failures.append(f"/{path} is {got}, not {want} (kind, mode, owner, group)")
    console = by_path.get("dev/console")
    if console and console.rdev != CONSOLE:
        failures.append(f"/dev/console is the device {console.rdev}, not {CONSOLE}")
    return failures


CHECKS = {"licences": check_licences, "locale": check_locale, "machine": check_machine,
          "texts": check_texts, "modes": check_modes}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vtium-src", required=True)
    parser.add_argument("image")
    parser.add_argument("checks", nargs="*")
    args = parser.parse_args()
    for name in args.checks:
        if name not in CHECKS:
            parser.error(f"no check {name}; the checks are {', '.join(CHECKS)}")
    with gzip.open(args.image) as f:
        entries = newc.read(f.read())
    failed = False
    for name in args.checks or list(CHECKS):
        failures = CHECKS[name](entries, args.vtium_src)
        for line in failures:
            print(f"FAIL {name}: {line}")
        print(f"{'FAIL' if failures else 'ok'}: {name}")
        failed |= bool(failures)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
