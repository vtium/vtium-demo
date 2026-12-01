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

Each failure is a line that starts with FAIL, and the status is 1 when any
check fails.
"""

import argparse
import gzip
import os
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


CHECKS = {"licences": check_licences, "locale": check_locale, "machine": check_machine}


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
