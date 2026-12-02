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
    mesa       check_image.py's mesa check fails on a GPU root that lacks
               a library vtium opens, libgbm's backend, the library glvnd's
               vendor file names, or any library one of those needs, to the
               end, and on one whose vtium.conf lights the framebuffer; the GPU flavour has no Mesa disk and no initramfs, and
               no build or release step, page or document names them
    tag        a clone of vtium's tag is used only at the tag's commit,
               with no change, and with a tag the pinned key signed
    commit     a clone of a vtium commit is used only at that commit, with
               no change; the commit is named by its full SHA, and never
               beside a tag
    tree       vtium's make install-tree builds for aarch64 through
               INSTALL_TARGET when vtium's Makefile names it, and through
               X86_TARGET, with the sysroots, environment and command line
               that needs, when it does not; the tree it stages holds no
               program for another machine
"""

import gzip
import io
import os
import posixpath
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
sys.path.insert(0, HERE)
import check_image  # noqa: E402
import demo  # noqa: E402
import fetch  # noqa: E402
import flavours  # noqa: E402
import gpu  # noqa: E402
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


class PackTest(unittest.TestCase):
    def test_the_archive_sets_its_root_to_0755(self):
        # Without an entry for ".", the kernel leaves / at 1777, and vtium
        # refuses the image's fonts and batch file.
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "root")
            os.makedirs(os.path.join(root, "etc"))
            os.makedirs(os.path.join(root, "dev"))
            image = os.path.join(tmp, "image.cpio.gz")
            demo.pack(root, image, 0)
            with gzip.open(image) as f:
                entries = newc.read(f.read())
        self.assertEqual(entries[0].path, ".")
        self.assertEqual((entries[0].kind, entries[0].mode, entries[0].uid, entries[0].gid),
                         ("dir", 0o755, 0, 0))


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
        E(".", "dir", 0o755),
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
            (".", {"mode": 0o1777}), ("etc/shadow", {"mode": 0o644}), ("root", {"mode": 0o755}),
            ("home/demo", {"uid": 0}), ("tmp", {"mode": 0o755}),
            ("dev/console", {"mode": 0o666}), ("dev/console", {"rdev": (4, 1)}),
        ]:
            entries = self.changed(path, **fields)
            self.assertTrue(self.failures(check_image.check_modes, entries), (path, fields))


def elf_needing(*needed):
    """A 64-bit little-endian ELF file whose dynamic section names needed,
    in order, as NEEDED: a header, a string table, a dynamic section and the
    section headers of a null section and those two."""
    strings = b"\0"
    offsets = []
    for name in needed:
        offsets.append(len(strings))
        strings += name.encode() + b"\0"
    dynamic = b"".join(struct.pack("<qQ", 1, at) for at in offsets) + struct.pack("<qQ", 0, 0)
    str_at = 64
    dyn_at = str_at + len(strings)
    sh_at = dyn_at + len(dynamic)
    header = (b"\x7fELF" + bytes([2, 1, 1]) + bytes(9)
              + struct.pack("<HHIQQQIHHHHHH", 3, 183, 1, 0, 0, sh_at, 0, 64, 0, 0, 64, 3, 0))

    def section(kind, offset, size, link):
        return struct.pack("<IIQQQQIIQQ", 0, kind, 0, 0, offset, size, link, 0, 1, 0)
    return (header + strings + dynamic + section(0, 0, 0, 0) + section(3, str_at, len(strings), 0)
            + section(6, dyn_at, len(dynamic), 1))


class MesaTest(unittest.TestCase):
    """check_image.py's mesa check: the libraries vtium opens, the ones
    they load by a file's name and every library each of them needs, to
    the end, are in the GPU root where the dynamic loader looks."""

    LIB = gpu.LIBDIR

    def root(self, drop=(), files=None):
        """The entries of a small GPU root, with the paths of drop left out
        and the files of files, path -> bytes, in place of its own."""
        lib = self.LIB
        own = {
            f"{lib}/libEGL.so.1.1.0": elf_needing("libGLdispatch.so.0", "libc.so.6"),
            f"{lib}/libGLdispatch.so.0": elf_needing("libc.so.6"),
            f"{lib}/libEGL_mesa.so.0": elf_needing("libgallium-25.0.7.so", "libgbm.so.1"),
            f"{lib}/libgbm.so.1.0.0": elf_needing("libdrm.so.2"),
            f"{lib}/gbm/dri_gbm.so": elf_needing("libgallium-25.0.7.so"),
            f"{lib}/libgallium-25.0.7.so": elf_needing("libLLVM.so.19.1", "libz.so.1"),
            f"{lib}/libLLVM.so.19.1": elf_needing("libz3.so.4"),
            f"{lib}/libz3.so.4": elf_needing(),
            f"{lib}/libdrm.so.2": elf_needing(),
            f"{lib}/libc.so.6": elf_needing(),
            # In usr/lib, the third folder the loader looks in.
            "usr/lib/libz.so.1": elf_needing(),
            gpu.VENDOR_FILE: b'{"file_format_version": "1.0.0", "ICD": {"library_path": "libEGL_mesa.so.0"}}\n',
            gpu.VTIUM_CONF: b"[rules]\ndisplay connector:platform-kwvirtio.0/Virtual-1 -> demo\n" + gpu.GPU_RULE,
        }
        own.update(files or {})
        folders = {posixpath.dirname(p) for p in own} | {"usr/lib", "usr/share/glvnd"}
        while any(posixpath.dirname(f) and posixpath.dirname(f) not in folders for f in folders):
            folders |= {posixpath.dirname(f) for f in folders if posixpath.dirname(f)}
        entries = [newc.Entry(f, "dir", 0o755) for f in sorted(folders)]
        entries += [newc.Entry("lib", "link", 0o777, target="usr/lib")]
        entries += [newc.Entry(f"{lib}/libEGL.so.1", "link", 0o777, target="libEGL.so.1.1.0"),
                    newc.Entry(f"{lib}/libgbm.so.1", "link", 0o777, target="libgbm.so.1.0.0")]
        entries += [newc.Entry(path, "file", 0o644, data=data) for path, data in own.items()]
        return [e for e in entries if e.path not in drop]

    def failures(self, entries):
        return check_image.check_mesa(entries, None)

    def test_elf_needed_reads_the_needed_names_in_order(self):
        self.assertEqual(gpu.elf_needed(elf_needing("libz.so.1", "libc.so.6")), ["libz.so.1", "libc.so.6"])
        self.assertEqual(gpu.elf_needed(elf_needing()), [])
        with self.assertRaises(gpu.ElfError):
            gpu.elf_needed(b"#!/bin/sh\n" + bytes(64))

    def test_a_whole_root_passes(self):
        self.assertEqual(self.failures(self.root()), [])

    def test_fails_without_a_library_vtium_opens(self):
        for rel in (f"{self.LIB}/libEGL.so.1.1.0", f"{self.LIB}/libgbm.so.1"):
            self.assertTrue(any(gpu.EGL in f or gpu.GBM in f for f in self.failures(self.root(drop=[rel]))), rel)

    def test_fails_without_the_gbm_backend(self):
        self.assertEqual(self.failures(self.root(drop=[gpu.GBM_BACKEND])),
                         [f"the root has no /{gpu.GBM_BACKEND}, libgbm's backend"])

    def test_fails_without_the_library_the_vendor_file_names(self):
        self.assertEqual(self.failures(self.root(drop=[f"{self.LIB}/libEGL_mesa.so.0"])),
                         [f"/{gpu.VENDOR_FILE} names 'libEGL_mesa.so.0', which is no library the loader finds"])
        self.assertEqual(self.failures(self.root(drop=[gpu.VENDOR_FILE])),
                         [f"the root has no /{gpu.VENDOR_FILE}, through which glvnd's libEGL finds Mesa's"])

    def test_fails_without_the_driver(self):
        failures = self.failures(self.root(drop=[f"{self.LIB}/libgallium-25.0.7.so"]))
        self.assertIn(f"/{self.LIB}/libEGL_mesa.so.0 needs libgallium-25.0.7.so, which is in none of the "
                      "folders the loader looks in", failures)
        self.assertIn(f"/{gpu.GBM_BACKEND} needs libgallium-25.0.7.so, which is in none of the "
                      "folders the loader looks in", failures)

    def test_follows_each_library_to_the_end(self):
        self.assertEqual(self.failures(self.root(drop=[f"{self.LIB}/libz3.so.4"])),
                         [f"/{self.LIB}/libLLVM.so.19.1 needs libz3.so.4, which is in none of the folders "
                          "the loader looks in"])

    def test_fails_on_a_vtium_conf_that_lights_the_framebuffer(self):
        want = [f"/{gpu.VTIUM_CONF} does not turn the framebuffer off with 'display * -> off' in place of "
                "'display * -> demo'"]
        self.assertEqual(self.failures(self.root(files={gpu.VTIUM_CONF: b"[rules]\n" + gpu.CPU_RULE})), want)
        self.assertEqual(self.failures(self.root(drop=[gpu.VTIUM_CONF])), want)

    def test_the_checks_of_each_flavour(self):
        self.assertIn("mesa", check_image.default_checks(flavours.GPU))
        self.assertIn("sources", check_image.default_checks(flavours.GPU))
        self.assertNotIn("mesa", check_image.default_checks(flavours.DEBIAN))
        self.assertIn("sources", check_image.default_checks(flavours.DEBIAN))
        cpu = check_image.default_checks(flavours.CPU)
        self.assertFalse({"mesa", "distro", "apt", "sources", "reviewfonts"} & set(cpu), cpu)


class NoMesaDiskTest(unittest.TestCase):
    """The GPU flavour has no Mesa disk and no initramfs of its own: no
    build or release step, no page and no document names them."""

    # What the GPU flavour's disk and initramfs were called and how they
    # were mounted.
    GONE = ("vtium-demo-gpu-mesa", "gpu-aarch64.cpio", "Mesa disk", "Mesa's disk", "MESA_MOUNT",
            "/dev/wda", "gpu-init", "mesa.erofs")

    def files(self):
        repo = os.path.join(HERE, "..")
        names = ["Makefile", "README.md", "tests/check"]
        for folder, suffixes in (("build", (".py", ".tsv", "resolve")), ("page", (".js", ".html")),
                                 (".github/workflows", (".yml",))):
            names += [f"{folder}/{n}" for n in sorted(os.listdir(os.path.join(repo, folder)))
                      if n.endswith(suffixes)]
        return {n: open(os.path.join(repo, n), encoding="utf-8").read() for n in names}

    def test_no_build_or_release_step_names_the_mesa_disk(self):
        found = [(name, word) for name, text in self.files().items() for word in self.GONE if word in text]
        self.assertEqual(found, [])

    def test_the_gpu_flavour_is_a_root_with_mesa(self):
        self.assertTrue(flavours.GPU.root and flavours.GPU.mesa)
        self.assertTrue(flavours.GPU.image.endswith(".erofs"))
        self.assertFalse(flavours.DEBIAN.mesa)
        self.assertFalse(hasattr(flavours.GPU, "disk"))


class TagTest(unittest.TestCase):
    """A repository with a tag signed by a key made for the test, in a
    keyring of the test's own, and git without the user's configuration."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.env = {
            "GNUPGHOME": os.path.join(cls.tmp, "gnupg"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        os.makedirs(cls.env["GNUPGHOME"], mode=0o700)
        cls.key = cls.make_key("signer@example.com")
        cls.other = cls.make_key("other@example.com")
        cls.repo = os.path.join(cls.tmp, "repo")
        cls.run_git("init", "-q", "-b", "main", cls.repo)
        with open(os.path.join(cls.repo, "file"), "w") as f:
            f.write("one\n")
        cls.run_git("-C", cls.repo, "add", "file")
        cls.run_git("-C", cls.repo, "commit", "-q", "-m", "one")
        cls.run_git("-C", cls.repo, "-c", "gpg.format=openpgp", "-c", f"user.signingkey={cls.key}",
                    "tag", "-s", "-m", "v1", "v1")
        cls.run_git("-C", cls.repo, "-c", "gpg.format=openpgp", "-c", f"user.signingkey={cls.other}",
                    "tag", "-s", "-m", "v1-other", "v1-other")
        cls.run_git("-C", cls.repo, "tag", "-a", "-m", "v1-unsigned", "v1-unsigned")
        cls.run_git("-C", cls.repo, "commit", "-q", "--allow-empty", "-m", "two")
        cls.run_git("-C", cls.repo, "checkout", "-q", "v1")

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["gpgconf", "--kill", "all"], env=dict(os.environ, **cls.env))
        shutil.rmtree(cls.tmp)

    @classmethod
    def run_git(cls, *args):
        subprocess.run(["git", *args], env=dict(os.environ, **cls.env), check=True,
                       capture_output=True)

    @classmethod
    def make_key(cls, uid):
        env = dict(os.environ, **cls.env)
        subprocess.run(["gpg", "--batch", "--passphrase", "", "--quick-gen-key", uid,
                        "ed25519", "sign", "never"], env=env, check=True, capture_output=True)
        out = subprocess.run(["gpg", "--batch", "--with-colons", "--list-keys", uid], env=env,
                             check=True, capture_output=True, text=True).stdout
        return next(line.split(":")[9] for line in out.splitlines() if line.startswith("fpr:"))

    def check(self, tag="v1"):
        with mock.patch.dict(os.environ, self.env):
            quiet(demo.check_tag_checkout, self.repo, tag, self.key)

    def stops(self, tag="v1"):
        with self.assertRaises(SystemExit):
            self.check(tag)

    def test_a_clean_checkout_of_a_signed_tag_passes(self):
        self.check()

    def test_stops_on_another_commit(self):
        self.run_git("-C", self.repo, "checkout", "-q", "main")
        self.addCleanup(self.run_git, "-C", self.repo, "checkout", "-q", "v1")
        self.stops()

    def test_stops_on_a_changed_file(self):
        path = os.path.join(self.repo, "file")
        with open(path, "a") as f:
            f.write("changed\n")
        self.addCleanup(self.run_git, "-C", self.repo, "checkout", "-q", "--", "file")
        self.stops()

    def test_stops_on_a_new_file(self):
        path = os.path.join(self.repo, "new")
        open(path, "w").close()
        self.addCleanup(os.remove, path)
        self.stops()

    def test_stops_on_a_tag_another_key_signed(self):
        self.stops("v1-other")

    def test_stops_on_an_unsigned_tag(self):
        self.stops("v1-unsigned")

    def test_stops_on_no_such_tag(self):
        self.stops("v9")


class CommitTest(unittest.TestCase):
    """A repository of two commits, cloned as the builder clones vtium for
    COMMIT=, with git without the user's configuration."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.env = {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        cls.repo = os.path.join(cls.tmp, "repo")
        cls.run_git("init", "-q", "-b", "main", cls.repo)
        with open(os.path.join(cls.repo, "file"), "w") as f:
            f.write("one\n")
        cls.run_git("-C", cls.repo, "add", "file")
        cls.run_git("-C", cls.repo, "commit", "-q", "-m", "one")
        cls.first = cls.rev_parse("HEAD")
        cls.run_git("-C", cls.repo, "commit", "-q", "--allow-empty", "-m", "two")
        cls.second = cls.rev_parse("HEAD")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    @classmethod
    def run_git(cls, *args):
        subprocess.run(["git", *args], env=dict(os.environ, **cls.env), check=True,
                       capture_output=True)

    @classmethod
    def rev_parse(cls, rev, repo=None):
        return subprocess.run(["git", "-C", repo or cls.repo, "rev-parse", rev],
                              env=dict(os.environ, **cls.env), check=True, capture_output=True,
                              text=True).stdout.strip()

    def setUp(self):
        self.out = tempfile.mkdtemp(dir=self.tmp)

    def checkout(self, commit=None, url=None):
        args = demo.parse_args(["image", "--commit", commit or self.first, "--out", self.out])
        with mock.patch.dict(os.environ, self.env):
            return quiet(demo.vtium_checkout, args, self.out, None, url=url or self.repo)

    def stops(self, commit=None, url=None):
        with self.assertRaises(SystemExit):
            self.checkout(commit, url)

    def test_a_clone_at_the_commit_passes(self):
        src = self.checkout()
        self.assertEqual(src, os.path.join(self.out, "src", f"vtium-{self.first}"))
        self.assertEqual(self.rev_parse("HEAD", src), self.first)

    def test_the_clone_is_used_again(self):
        src = self.checkout()
        self.assertEqual(self.checkout(url=os.path.join(self.tmp, "no-such-repository")), src)

    def test_stops_on_a_commit_the_repository_lacks(self):
        self.stops("0" * 40)
        self.assertEqual(os.listdir(os.path.join(self.out, "src")), [])

    def test_stops_on_a_wrong_head(self):
        src = self.checkout()
        self.run_git("-C", src, "checkout", "-q", self.second)
        self.stops()

    def test_stops_on_a_changed_file(self):
        src = self.checkout()
        with open(os.path.join(src, "file"), "a") as f:
            f.write("changed\n")
        self.stops()

    def test_stops_on_a_new_file(self):
        src = self.checkout()
        open(os.path.join(src, "new"), "w").close()
        self.stops()

    def test_stops_on_a_short_or_uppercase_sha(self):
        for commit in (self.first[:12], self.first[:39], self.first.upper(), self.first + "0"):
            with self.assertRaises(SystemExit, msg=commit):
                quiet(demo.parse_args, ["image", "--commit", commit])

    def test_stops_on_a_tag_with_a_commit(self):
        with self.assertRaises(SystemExit):
            quiet(demo.parse_args, ["image", "--tag", "v1", "--commit", self.first])

    def test_make_stops_on_tag_with_commit(self):
        def make(*args):
            env = {k: v for k, v in os.environ.items() if not k.startswith("MAKE")}
            return subprocess.run(["make", "-n", "-C", os.path.join(HERE, ".."), *args,
                                   f"OUT={self.out}"], env=env, capture_output=True, text=True)

        for target in ("check", "image"):
            both = make(target, "TAG=v1", f"COMMIT={self.first}")
            self.assertNotEqual(both.returncode, 0, target)
            self.assertIn("not both", both.stderr, target)
            alone = make(target, f"COMMIT={self.first}")
            self.assertEqual(alone.returncode, 0, alone.stderr)
            self.assertIn(f"--commit {self.first}", alone.stdout, target)


def elf_header(machine):
    """The 64-byte header of an ELF64 shared object for machine, the
    header's e_machine: 62 for x86_64, 183 for aarch64."""
    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    return struct.pack("<16sHHIQQQIHHHHHH", ident, 3, machine, 1, 0, 0, 0, 0, 64, 56, 0, 64, 0, 0)


X86_64, AARCH64 = 62, 183

# The Makefile lines that tell the two builds apart. alpha.13's Makefile has
# INSTALL_TARGET_DIR, and names INSTALL_TARGET in comments, but sets no
# INSTALL_TARGET.
BEFORE_ALPHA14 = (
    "X86_TARGET := x86_64-unknown-linux-gnu\n"
    "# make install-tree INSTALL_TARGET=aarch64-unknown-linux-gnu\n"
    "INSTALL_TARGET_DIR := $(or $(CARGO_TARGET_DIR),target)/install\n"
    "\t$(MAKE) INSTALL_TARGET=$(X86_TARGET)\n"
)
FROM_ALPHA14 = BEFORE_ALPHA14 + "INSTALL_TARGET := $(X86_TARGET)\n"


class TreeTest(unittest.TestCase):
    """build_tree against a vtium checkout that holds only a Makefile, with
    every command it would run recorded instead."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.src = os.path.join(self.tmp, "vtium")
        os.makedirs(self.src)
        self.tree = os.path.join(self.tmp, "tree")

    def makefile(self, text):
        with open(os.path.join(self.src, "Makefile"), "w") as f:
            f.write(text)

    def build(self, makefile, flavour=None):
        """Runs build_tree on a checkout with makefile for flavour, and gives
        the commands it ran, each as (argv, env), and the tree it checked."""
        self.makefile(makefile)
        calls, checked = [], []

        def run(argv, env=None, **kwargs):
            calls.append((argv, env))
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

        with mock.patch.object(demo.subprocess, "run", run), \
                mock.patch.object(demo, "sysroot", lambda src, verb, arch: f"/sysroots/{arch}"), \
                mock.patch.object(demo, "check_machine", checked.append):
            quiet(demo.build_tree, self.src, os.path.join(self.tmp, "out"), self.tree, flavour)
        self.assertEqual(checked, [self.tree])
        return calls

    def install_tree(self, calls):
        """The make install-tree command, its variables, and its env."""
        [(argv, env)] = [(a, e) for a, e in calls if "install-tree" in a]
        return argv[argv.index("install-tree") + 1:], env

    def fetches(self, calls):
        return [a[2] for a, _ in calls if a[0].endswith("tools/arm/sysroot") and a[1] == "fetch"]

    def test_a_makefile_without_install_target_builds_through_x86_target(self):
        self.makefile(BEFORE_ALPHA14)
        self.assertEqual(demo.tree_build(self.src, lambda arch: arch).how, "X86_TARGET")

    def test_a_makefile_with_install_target_builds_through_it(self):
        for line in ("INSTALL_TARGET := x", "INSTALL_TARGET=x", "INSTALL_TARGET\t:= x"):
            self.makefile(BEFORE_ALPHA14 + line + "\n")
            self.assertEqual(demo.tree_build(self.src, lambda arch: arch).how, "INSTALL_TARGET", line)

    def test_the_install_target_build_names_install_target_alone(self):
        calls = self.build(FROM_ALPHA14)
        args, env = self.install_tree(calls)
        self.assertIn(f"INSTALL_TARGET={demo.TRIPLE}", args)
        self.assertFalse([a for a in args if a.startswith(("X86_TARGET=", "CARGO_", "PKG_CONFIG"))], args)
        self.assertFalse([k for k in env if "AARCH64" in k.upper() and k not in os.environ], env)
        # vtium's Makefile fetches the sysroot itself.
        self.assertEqual(self.fetches(calls), [])
        for want in (f"FEATURES={flavours.CPU.features}", f"FRITS={demo.FRITS}",
                     f"FRIT_LAYERS={demo.FRIT_LAYERS}", f"DESTDIR={self.tree}"):
            self.assertIn(want, args)

    def test_the_cpu_path_flavours_build_scroll_pan_and_the_gpu_flavour_does_not(self):
        # The maintainer chose scroll-pan for the demo's CPU path on
        # 2026-12-01. The GPU root keeps the GPU image's features.
        want = {"cpu": "images bidi filters scroll-pan", "debian": "images bidi filters scroll-pan",
                "gpu": "images bidi filters gpu"}
        for name, features in want.items():
            args, _ = self.install_tree(self.build(FROM_ALPHA14, flavours.named(name)))
            self.assertIn(f"FEATURES={features}", args, name)

    def test_the_x86_target_build_retargets_the_x86_64_build(self):
        calls = self.build(BEFORE_ALPHA14)
        args, env = self.install_tree(calls)
        wrap = os.path.join(self.src, "tools", "arm")
        self.assertIn(f"X86_TARGET={demo.TRIPLE}", args)
        self.assertFalse([a for a in args if a.startswith("INSTALL_TARGET=")], args)
        # The aarch64 build links through the aarch64 tools and sysroot.
        self.assertEqual(env["CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER"],
                         f"{wrap}/aarch64-unknown-linux-gnu-cc")
        self.assertEqual(env["PKG_CONFIG_aarch64_unknown_linux_gnu"],
                         f"{wrap}/aarch64-unknown-linux-gnu-pkg-config")
        self.assertEqual(env["PKG_CONFIG_SYSROOT_DIR_aarch64_unknown_linux_gnu"], "/sysroots/arm64")
        # The build scripts keep the x86_64 tools and sysroot, on make's
        # command line, where they outrank the Makefile's own exports.
        self.assertIn(f"CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER={wrap}/x86_64-unknown-linux-gnu-cc", args)
        self.assertIn(f"PKG_CONFIG_x86_64_unknown_linux_gnu={wrap}/x86_64-unknown-linux-gnu-pkg-config", args)
        self.assertIn("PKG_CONFIG_SYSROOT_DIR_x86_64_unknown_linux_gnu=/sysroots/amd64", args)
        for want in (f"FEATURES={flavours.CPU.features}", f"FRITS={demo.FRITS}",
                     f"FRIT_LAYERS={demo.FRIT_LAYERS}", f"DESTDIR={self.tree}"):
            self.assertIn(want, args)
        # The aarch64 sysroot is fetched before make install-tree runs.
        self.assertIn("arm64", self.fetches(calls))
        first_make = next(i for i, (a, _) in enumerate(calls) if "install-tree" in a)
        first_fetch = next(i for i, (a, _) in enumerate(calls) if a[0].endswith("tools/arm/sysroot"))
        self.assertLess(first_fetch, first_make)

    def stage(self, rel, data):
        path = os.path.join(self.tree, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def test_the_machine_check_passes_a_tree_of_aarch64_programs(self):
        self.stage("usr/bin/vtium", elf_header(AARCH64))
        self.stage("usr/lib/x/libfoo.so", elf_header(AARCH64))
        self.stage("usr/bin/script", b"#!/bin/sh\n")
        os.symlink("vtium", os.path.join(self.tree, "usr/bin/link"))
        quiet(demo.check_machine, self.tree)

    def test_the_machine_check_refuses_an_x86_64_program(self):
        for rel in ("usr/bin/vtium-config", "usr/lib/x/libfoo.so"):
            shutil.rmtree(self.tree, ignore_errors=True)
            self.stage("usr/bin/vtium", elf_header(AARCH64))
            self.stage(rel, elf_header(X86_64))
            with self.assertRaises(SystemExit, msg=rel):
                quiet(demo.check_machine, self.tree)

    def test_the_machine_check_refuses_a_tree_with_no_program(self):
        self.stage("usr/bin/script", b"#!/bin/sh\n")
        with self.assertRaises(SystemExit):
            quiet(demo.check_machine, self.tree)
