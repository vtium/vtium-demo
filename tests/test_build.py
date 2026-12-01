"""make test: the builder's format and safety code, with no network and no
vtium build.

    pins       a row that takes its pin from vtium's tools/arm/pin.tsv
               names its source at that version
    newc       an archive written and read back holds the same entries,
               names that are not ASCII and the owners and modes ATTRS
               sets included
    unpack     unpack_deb refuses a package whose members would write
               outside its folder or copy a file from outside it
    classify   build/licences.tsv gives each licence text and font to its
               own component, and the build stops on one it does not name
    stage      a link the builder follows must lead to a file inside the
               unpacked package, and a link inside a folder it copies stays
               a link
    checks     check_image.py's checks of the licence texts and of owners
               and modes fail on an image that lacks them
"""

import io
import os
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
sys.path.insert(0, HERE)
import check_image  # noqa: E402
import demo  # noqa: E402
import fetch  # noqa: E402
import newc  # noqa: E402


def quiet(fn, *args, **kwargs):
    """Calls fn with its messages on stderr dropped."""
    with redirect_stderr(io.StringIO()):
        return fn(*args, **kwargs)


class PinsTest(unittest.TestCase):
    def test_a_vtium_row_names_its_source_at_its_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            ours, theirs = os.path.join(tmp, "pins.tsv"), os.path.join(tmp, "pin.tsv")
            with open(ours, "w") as f:
                f.write("archive\thttps://deb.example/debian\n"
                        "snapshot\thttps://snapshot.example/archive/debian/20261020T000000Z\n"
                        "vtium\tlibc6\t-\t-\t-\tLGPL-2.1-or-later\thttps://snapshot.example/package/glibc/\n"
                        "vtium\tlibfoo1\t-\t-\t-\tMIT\thttps://snapshot.example/package/foo\n")
            with open(theirs, "w") as f:
                f.write("deb\tarm64\tlibc6\t2.36-9+deb12u14\t" + "a" * 64
                        + "\tpool/main/g/glibc/libc6_2.36-9+deb12u14_arm64.deb\n"
                        "deb\tamd64\tlibfoo1\t9\t" + "c" * 64 + "\tpool/main/f/foo/libfoo1_9_amd64.deb\n"
                        "deb\tarm64\tlibfoo1\t1:2.0-3+b2\t" + "b" * 64
                        + "\tpool/main/f/foo/libfoo1_2.0-3+b2_arm64.deb\n")
            pins = fetch.read_pins(ours, theirs)
        self.assertEqual(pins["libc6"].source, "https://snapshot.example/package/glibc/2.36-9+deb12u14/")
        self.assertEqual(pins["libc6"].url,
                         "https://deb.example/debian/pool/main/g/glibc/libc6_2.36-9+deb12u14_arm64.deb")
        # A binary-only rebuild, +b2, has its source at the version without it.
        self.assertEqual(pins["libfoo1"].version, "1:2.0-3+b2")
        self.assertEqual(pins["libfoo1"].source, "https://snapshot.example/package/foo/1:2.0-3/")


class NewcTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "root")
            for folder in ("etc", "home/demo", "usr/share/vtium-demo/ünïcödé"):
                os.makedirs(os.path.join(root, folder))
            files = {
                "etc/shadow": b"root:!:1::::::\n",
                "usr/share/vtium-demo/ünïcödé/日本語.txt": "テキスト\n".encode(),
                "usr/share/vtium-demo/plain": b"x" * 5,
            }
            for rel, data in files.items():
                with open(os.path.join(root, rel), "wb") as f:
                    f.write(data)
            run = os.path.join(root, "usr/share/vtium-demo/run")
            with open(run, "wb") as f:
                f.write(b"#!/bin/sh\n")
            os.chmod(run, 0o700)
            os.symlink("ünïcödé/日本語.txt", os.path.join(root, "usr/share/vtium-demo/リンク"))
            attrs = {"etc/shadow": (0o600, 0, 0), "home/demo": (0o755, 1000, 1000)}

            entries = newc.from_tree(root, attrs)
            entries.append(newc.Entry("dev", "dir", 0o755))
            entries.append(newc.Entry("dev/console", "char", 0o600, rdev=(5, 1)))
            out = io.BytesIO()
            size = newc.write(entries, out, 1700000000)
            data = out.getvalue()

        self.assertEqual(size, len(data))
        self.assertEqual(len(data) % 4, 0)
        got = {e.path: e for e in newc.read(data)}
        self.assertEqual(sorted(got), sorted(e.path for e in entries))
        for rel, content in files.items():
            self.assertEqual(got[rel].data, content, rel)
        self.assertEqual((got["etc/shadow"].mode, got["etc/shadow"].uid), (0o600, 0))
        demo_home = got["home/demo"]
        self.assertEqual((demo_home.kind, demo_home.mode, demo_home.uid, demo_home.gid),
                         ("dir", 0o755, 1000, 1000))
        self.assertEqual(got["usr/share/vtium-demo/run"].mode, 0o755)
        self.assertEqual(got["usr/share/vtium-demo/plain"].mode, 0o644)
        link = got["usr/share/vtium-demo/リンク"]
        self.assertEqual((link.kind, link.target), ("link", "ünïcödé/日本語.txt"))
        console = got["dev/console"]
        self.assertEqual((console.kind, console.mode, console.rdev), ("char", 0o600, (5, 1)))

    def test_namesize_counts_bytes(self):
        out = io.BytesIO()
        newc.write([newc.Entry("é", "file", 0o644, data=b"")], out, 0)
        namesize = int(out.getvalue()[6 + 8 * 11:6 + 8 * 12], 16)
        self.assertEqual(namesize, len("é".encode()) + 1)


def ar_member(name, body):
    header = (name.encode().ljust(16) + b"0".ljust(12) + b"0".ljust(6) + b"0".ljust(6)
              + b"100644".ljust(8) + str(len(body)).encode().ljust(10) + b"`\n")
    return header + body + (b"\n" if len(body) % 2 else b"")


def make_deb(path, members):
    """Writes a Debian package at path whose data.tar holds members, each
    (name, kind, value): kind 'file' with its bytes, 'dir', 'sym' with its
    target, or 'hard' with the member it links to."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for name, kind, value in members:
            info = tarfile.TarInfo(name)
            info.mode = 0o755 if kind == "dir" else 0o644
            if kind == "file":
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
                continue
            info.type = {"dir": tarfile.DIRTYPE, "sym": tarfile.SYMTYPE, "hard": tarfile.LNKTYPE}[kind]
            if kind in ("sym", "hard"):
                info.linkname = value
            tar.addfile(info)
    with open(path, "wb") as f:
        f.write(b"!<arch>\n" + ar_member("debian-binary", b"2.0\n")
                + ar_member("data.tar", buf.getvalue()))


class UnpackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        self.outside = os.path.join(self.tmp, "outside")
        os.makedirs(self.outside)
        self.host_file = os.path.join(self.outside, "host-secret")
        with open(self.host_file, "wb") as f:
            f.write(b"a file of the host's\n")
        self.dest = os.path.join(self.tmp, "unpacked")

    def unpack(self, members):
        deb = os.path.join(self.tmp, "test.deb")
        make_deb(deb, members)
        fetch.unpack_deb(deb, self.dest)

    def refuses(self, members):
        with self.assertRaises(fetch.PinError):
            self.unpack(members)
        self.assertEqual(sorted(os.listdir(self.outside)), ["host-secret"])
        with open(self.host_file, "rb") as f:
            self.assertEqual(f.read(), b"a file of the host's\n")

    def test_a_good_package_unpacks(self):
        self.unpack([
            ("./", "dir", None), ("./usr/", "dir", None), ("./usr/lib/", "dir", None),
            ("./usr/lib/libx.so.1.0", "file", b"library"),
            ("./usr/lib/libx.so.1", "sym", "libx.so.1.0"),
            ("./usr/lib/copy", "hard", "./usr/lib/libx.so.1.0"),
        ])
        lib = os.path.join(self.dest, "usr/lib")
        self.assertEqual(os.readlink(os.path.join(lib, "libx.so.1")), "libx.so.1.0")
        with open(os.path.join(lib, "copy"), "rb") as f:
            self.assertEqual(f.read(), b"library")

    def test_refuses_an_absolute_member(self):
        self.refuses([("/" + self.outside.lstrip("/") + "/planted", "file", b"x")])

    def test_refuses_a_member_that_climbs_out(self):
        self.refuses([("./../outside/planted", "file", b"x")])

    def test_refuses_a_file_written_through_a_link_of_the_same_name(self):
        self.refuses([
            ("./host-secret", "sym", self.host_file),
            ("./host-secret", "file", b"written through the link\n"),
        ])

    def test_refuses_a_file_written_through_a_link_to_a_new_name(self):
        self.refuses([
            ("./planted", "sym", os.path.join(self.outside, "planted")),
            ("./planted", "file", b"written through the link\n"),
        ])

    def test_refuses_a_hard_link_to_a_symlink(self):
        self.refuses([
            ("./host", "sym", self.host_file),
            ("./copy", "hard", "./host"),
        ])
        self.assertFalse(os.path.lexists(os.path.join(self.dest, "copy")))

    def test_refuses_a_hard_link_through_a_linked_folder(self):
        self.refuses([
            ("./out", "sym", self.outside),
            ("./copy", "hard", "./out/host-secret"),
        ])
        self.assertFalse(os.path.lexists(os.path.join(self.dest, "copy")))

    def test_refuses_a_member_twice(self):
        self.refuses([("./a", "file", b"first"), ("./a", "file", b"second")])


class ClassifyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.rules = demo.read_licences(os.path.join(HERE, "..", "build", "licences.tsv"))

    def classify(self, rel):
        return quiet(demo.classify, self.rules, rel)

    def test_each_licence_text_has_its_component(self):
        for rel, component in [
            ("usr/share/licenses/vtium/LICENSE", "vtium"),
            ("usr/share/licenses/vtium/COPYING", "vtium"),
            ("usr/share/licenses/vtium/tiny-skia-LICENSE", "tiny-skia"),
            ("usr/share/licenses/vtium/rgb-license.txt", "xorg-rgb"),
            ("usr/share/licenses/vtium/OFL-1.1.txt", "unifont"),
            ("usr/share/licenses/vtium/cullet-mono/NOTICES.txt", "cullet-mono"),
            ("usr/share/licenses/vtium/palettes/dracula-LICENSE", "dracula"),
        ]:
            self.assertEqual(self.classify(rel), component, rel)

    def test_each_font_has_its_component(self):
        for rel, component in [
            ("usr/share/vtium/fonts/ter-u16n.bdf.gz", "terminus-font"),
            ("usr/share/vtium/fonts/unifont_all-17.0.03.hex", "unifont"),
            ("usr/share/vtium/fonts/CulletMono-Regular.ttf", "cullet-mono"),
        ]:
            self.assertEqual(self.classify(rel), component, rel)

    def test_vtium_own_files(self):
        for rel in ["usr/bin/vtium", "usr/bin/vtium-config", "etc/vtium/vtium.conf.example",
                    "etc/vtium/fonts/console/terminus.vtfrit", "usr/share/man/man1/vticlip.1",
                    "usr/share/vtium/looks/ink.vtlook", "usr/share/vtium/palettes/ink.palette",
                    "usr/share/vtium/pointers.svg", "usr/lib/systemd/system/vtium@.service",
                    "usr/share/terminfo/x/xterm-vtium"]:
            self.assertEqual(self.classify(rel), "vtium", rel)

    def test_stops_on_a_licence_text_no_row_names(self):
        for rel in ["usr/share/licenses/vtium/new-crate-LICENSE",
                    "usr/share/licenses/vtium/cullet-mono-2/LICENSE",
                    "usr/share/licenses/other/LICENSE"]:
            with self.assertRaises(SystemExit, msg=rel):
                self.classify(rel)

    def test_stops_on_a_font_no_row_names(self):
        for rel in ["usr/share/vtium/fonts/NewFont-Regular.ttf",
                    "usr/share/vtium/fonts/sub/ter-u16n.bdf.gz"]:
            with self.assertRaises(SystemExit, msg=rel):
                self.classify(rel)

    def test_stops_on_a_file_no_row_names(self):
        with self.assertRaises(SystemExit):
            self.classify("usr/lib/aarch64-linux-gnu/libnew.so.1")

    def test_a_wildcard_vtium_row_never_takes_a_licence_text_or_font(self):
        rules = [("usr/share/*", "vtium")]
        for rel in ["usr/share/licenses/vtium/new-crate-LICENSE",
                    "usr/share/vtium/fonts/NewFont-Regular.ttf"]:
            with self.assertRaises(SystemExit, msg=rel):
                quiet(demo.classify, rules, rel)


class StageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        self.unpacked = os.path.join(self.tmp, "unpacked")
        self.outside = os.path.join(self.tmp, "outside")
        os.makedirs(os.path.join(self.unpacked, "lib"))
        os.makedirs(self.outside)
        with open(os.path.join(self.outside, "host-file"), "wb") as f:
            f.write(b"a file of the host's\n")
        with open(os.path.join(self.unpacked, "lib/libx.so.1.0"), "wb") as f:
            f.write(b"library")
        os.symlink("libx.so.1.0", os.path.join(self.unpacked, "lib/libx.so.1"))
        root = os.path.join(self.tmp, "root")
        os.makedirs(root)
        self.stage = demo.Stage(root)

    def test_follows_a_link_inside_the_package(self):
        self.stage.file(os.path.join(self.unpacked, "lib/libx.so.1"), "usr/lib/libx.so.1", "x",
                        within=self.unpacked)
        with open(self.stage.path("usr/lib/libx.so.1"), "rb") as f:
            self.assertEqual(f.read(), b"library")

    def test_stops_on_a_link_to_a_file_outside(self):
        os.symlink(os.path.join(self.outside, "host-file"), os.path.join(self.unpacked, "lib/host"))
        with self.assertRaises(SystemExit):
            quiet(self.stage.file, os.path.join(self.unpacked, "lib/host"), "usr/lib/host", "x",
                  within=self.unpacked)
        self.assertFalse(os.path.lexists(self.stage.path("usr/lib/host")))

    def test_stops_on_a_link_outside_in_a_folder_it_copies(self):
        os.symlink(self.outside, os.path.join(self.unpacked, "lib/out"))
        with self.assertRaises(SystemExit):
            quiet(self.stage.file, os.path.join(self.unpacked, "lib"), "usr/lib", "x",
                  within=self.unpacked)
        self.assertFalse(os.path.lexists(self.stage.path("usr/lib/out/host-file")))

    def test_keeps_a_link_inside_a_folder_it_copies(self):
        self.stage.file(os.path.join(self.unpacked, "lib"), "usr/lib", "x", within=self.unpacked)
        self.assertEqual(os.readlink(self.stage.path("usr/lib/libx.so.1")), "libx.so.1.0")
        self.assertEqual(self.stage.files(), ["usr/lib/libx.so.1", "usr/lib/libx.so.1.0"])


def good_image():
    """The entries of a small image that passes the texts and modes
    checks."""
    E = newc.Entry
    copyright_text = (b"See /usr/share/common-licenses/GPL-2 and /usr/share/common-licenses/GPL.\n")
    return [
        E("dev", "dir", 0o755), E("dev/console", "char", 0o600, rdev=(5, 1)),
        E("etc", "dir", 0o755), E("etc/shadow", "file", 0o600, data=b""),
        E("home", "dir", 0o755), E("home/demo", "dir", 0o755, 1000, 1000),
        E("root", "dir", 0o700), E("tmp", "dir", 0o1777),
        E("usr/bin/busybox", "file", 0o755, data=b""),
        E("usr/share/common-licenses/GPL", "link", 0o777, target="GPL-3"),
        E("usr/share/common-licenses/GPL-2", "file", 0o644, data=b"GPL 2"),
        E("usr/share/common-licenses/GPL-3", "file", 0o644, data=b"GPL 3"),
        E("usr/share/doc/bash/copyright", "file", 0o644, data=copyright_text),
    ]


class CheckImageTest(unittest.TestCase):
    def failures(self, check, entries):
        return check(entries, None)

    def changed(self, path, **fields):
        entries = good_image()
        for e in entries:
            if e.path == path:
                for k, v in fields.items():
                    setattr(e, k, v)
        return entries

    def test_a_good_image_passes(self):
        self.assertEqual(self.failures(check_image.check_texts, good_image()), [])
        self.assertEqual(self.failures(check_image.check_modes, good_image()), [])

    def test_texts_fails_on_a_missing_text(self):
        entries = [e for e in good_image() if e.path != "usr/share/common-licenses/GPL-2"]
        failures = self.failures(check_image.check_texts, entries)
        self.assertEqual(len(failures), 1)
        self.assertIn("common-licenses/GPL-2,", failures[0])

    def test_texts_fails_on_a_link_to_no_text(self):
        entries = [e for e in good_image() if e.path != "usr/share/common-licenses/GPL-3"]
        failures = self.failures(check_image.check_texts, entries)
        self.assertEqual(len(failures), 1)
        self.assertIn("common-licenses/GPL,", failures[0])

    def test_modes_fails_on_setuid_and_setgid(self):
        for mode in (0o4755, 0o2755):
            entries = self.changed("usr/bin/busybox", mode=mode)
            self.assertEqual(len(self.failures(check_image.check_modes, entries)), 1, oct(mode))

    def test_modes_fails_on_a_sticky_folder_other_than_tmp(self):
        entries = self.changed("root", mode=0o1700)
        self.assertTrue(self.failures(check_image.check_modes, entries))

    def test_modes_fails_on_each_changed_owner_or_mode(self):
        for path, fields in [
            ("etc/shadow", {"mode": 0o644}), ("root", {"mode": 0o755}),
            ("home/demo", {"uid": 0}), ("tmp", {"mode": 0o755}),
            ("dev/console", {"mode": 0o666}), ("dev/console", {"rdev": (4, 1)}),
        ]:
            entries = self.changed(path, **fields)
            self.assertTrue(self.failures(check_image.check_modes, entries), (path, fields))
