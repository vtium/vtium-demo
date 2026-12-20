"""make test: the builder's format and safety code, with no network and no
vtium build.

    unpack     unpack_deb refuses a package whose members would write
               outside its folder or copy a file from outside it
    classify   build/licences.tsv gives each licence text and font to its
               own component, and the build stops on one it does not name
    stage      a link the builder follows must lead to a file inside the
               unpacked package, and a link inside a folder it copies stays
               a link
    checks     check_image.py's checks of the licence texts and of owners
               and modes fail on a root that lacks them
    mesa       check_image.py's mesa check fails on a GPU root that lacks
               a library vtium opens, libgbm's backend, the library glvnd's
               vendor file names, or any library one of those needs, to the
               end, and on one whose vtium.conf lights the framebuffer; the
               GPU flavour has no Mesa disk and no initramfs, and no build
               or release step, page or document names them
    flavours   a release carries the Debian root and the GPU root, and no
               initramfs: make check builds both by default, make
               release-files copies each root with its licence list,
               ci.yml's release step builds each flavour and compares it
               with make check's, release.yml publishes exactly those files
               and the virtual machine's,
               and no build or release step, page or document names the
               Debian 12 initramfs, its pins or its builder
    vmci       ci.yml builds the virtual machine for a release, a run by
               hand, and a change that reaches its files, writes its disk
               and downloads twice in Debian's pinned image with tools from
               the root's snapshot and compares them, and hands on the two
               files with SHA256SUMS-vm; vm-boot boots both; release.yml
               attests each file in a job of its own, pinned by SHA, with
               only that job allowed to write attestations. Pages can
               read them. A commit run publishes the two files and
               their sums as the prerelease preview; the find step never
               takes preview for a vtium release
    tag        a clone of vtium's tag is used only at the tag's commit,
               with no change, and with a tag the pinned key signed
    commit     a clone of a vtium commit is used only at that commit, with
               no change; the commit is named by its full SHA, and never
               beside a tag
    tree       vtium's make install-tree builds for aarch64 through
               INSTALL_TARGET when vtium's Makefile names it, and through
               X86_TARGET, with the sysroots, environment and command line
               that needs, when it does not; the tree it stages holds no
               program for another machine; for the VM flavour it builds
               for x86_64, with the GPU flavour's features and HWACCEL=on
    vm         the VM flavour is the GPU flavour's root for x86_64, as a tar
               archive; check_image.py's
               checks of it expect x86-64 programs, Mesa's x86_64 folders
               and no framebuffer rule, unkernel's base nowhere, and the
               root's own vtium in the config check
"""

import io
import os
import posixpath
import re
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
import erofs  # noqa: E402
import pages  # noqa: E402
import vm  # noqa: E402


def quiet(fn, *args, **kwargs):
    """Calls fn with its messages on stderr dropped."""
    with redirect_stderr(io.StringIO()):
        return fn(*args, **kwargs)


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
        for rel in ["usr/bin/vtium", "usr/bin/vtium-config", "usr/lib/vtium-demo/specimens",
                    "etc/vtium/vtium.conf.example",
                    "etc/vtium/fonts/console/terminus.vtfrit", "usr/share/man/man1/vticlip.1",
                    "usr/share/vtium/looks/ink.vtlook", "usr/share/vtium/palettes/ink.palette",
                    "usr/share/vtium/pointers.svg", "usr/lib/systemd/system/vtium@.service",
                    "usr/share/zsh/site-functions/_vtium-config",
                    "usr/share/bash-completion/completions/vtium-config",
                    "usr/share/bash-completion/completions/vtcfg",
                    "usr/share/fish/vendor_completions.d/vtium-config.fish",
                    "usr/share/fish/vendor_completions.d/vtcfg.fish",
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
    """The entries of a small root that passes the texts and modes
    checks."""
    E = erofs.Entry
    copyright_text = (b"See /usr/share/common-licenses/GPL-2 and /usr/share/common-licenses/GPL.\n")
    return [
        E(".", "dir", 0o755),
        E("etc", "dir", 0o755), E("etc/shadow", "file", 0o640, 0, 42, data=b""),
        E("home", "dir", 0o755), E("home/demo", "dir", 0o755, 1000, 1000),
        E("root", "dir", 0o700), E("tmp", "dir", 0o1777),
        E("var/tmp", "dir", 0o1777), E("run/lock", "dir", 0o1777),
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

    def test_modes_fails_on_a_sticky_folder_other_than_the_temporary_ones(self):
        entries = self.changed("root", mode=0o1700)
        self.assertTrue(self.failures(check_image.check_modes, entries))

    def test_modes_fails_on_each_changed_owner_or_mode(self):
        for path, fields in [
            (".", {"mode": 0o1777}), ("etc/shadow", {"mode": 0o644}), ("etc/shadow", {"gid": 0}),
            ("root", {"mode": 0o755}), ("home/demo", {"uid": 0}), ("tmp", {"mode": 0o755}),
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
        entries = [erofs.Entry(f, "dir", 0o755) for f in sorted(folders)]
        entries += [erofs.Entry("lib", "link", 0o777, target="usr/lib")]
        entries += [erofs.Entry(f"{lib}/libEGL.so.1", "link", 0o777, target="libEGL.so.1.1.0"),
                    erofs.Entry(f"{lib}/libgbm.so.1", "link", 0o777, target="libgbm.so.1.0.0")]
        entries += [erofs.Entry(path, "file", 0o644, data=data) for path, data in own.items()]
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
        for flavour in flavours.RELEASE:
            self.assertTrue({"distro", "apt", "sources", "reviewfonts"} <= set(check_image.default_checks(flavour)))
            self.assertNotIn("vm", check_image.default_checks(flavour))


REPO = os.path.join(HERE, "..")


def repo_files():
    """The text of each build and release step, page and document: path ->
    text."""
    names = ["Makefile", "README.md", "tests/check"]
    for folder, suffixes in (("build", (".py", ".tsv", "resolve")), ("page", (".js", ".html")),
                             (".github/workflows", (".yml",))):
        names += [f"{folder}/{n}" for n in sorted(os.listdir(os.path.join(REPO, folder)))
                  if n.endswith(suffixes)]
    out = {}
    for n in names:
        with open(os.path.join(REPO, n), encoding="utf-8") as f:
            out[n] = f.read()
    return out


class NoMesaDiskTest(unittest.TestCase):
    """The GPU flavour has no Mesa disk and no initramfs of its own: no
    build or release step, no page and no document names them."""

    # What the GPU flavour's disk and initramfs were called and how they
    # were mounted.
    GONE = ("vtium-demo-gpu-mesa", "gpu-aarch64.cpio", "Mesa disk", "Mesa's disk", "MESA_MOUNT",
            "/dev/wda", "gpu-init", "mesa.erofs")

    def test_no_build_or_release_step_names_the_mesa_disk(self):
        found = [(name, word) for name, text in repo_files().items() for word in self.GONE if word in text]
        self.assertEqual(found, [])

    def test_the_gpu_flavour_is_a_root_with_mesa(self):
        self.assertTrue(flavours.GPU.mesa)
        self.assertTrue(flavours.GPU.image.endswith(".erofs"))
        self.assertFalse(flavours.DEBIAN.mesa)
        self.assertFalse(hasattr(flavours.GPU, "disk"))


class ReleaseFlavoursTest(unittest.TestCase):
    """A release carries the Debian root and the GPU root, each with its
    licence list, and no initramfs (vtium's ADR-1511 D7)."""

    # What the Debian 12 initramfs, its pins and its builder were called,
    # and the query parameter that booted it: patterns.
    GONE = (r"vtium-demo-aarch64\.cpio", r"\bcpio\b", r"\bnewc\b", r"suite\tbookworm", r"Debian 12",
            r"\+deb12u", r"FLAVOUR=cpu", r"flavours\.CPU", r"\?cpu\b(?!s)", r"\bstage_debs\b", r"\bDEB_FILES\b",
            r"\bpack\(root, image")

    def test_the_flavours_are_the_two_roots(self):
        self.assertEqual({f.name for f in flavours.RELEASE}, {"debian", "gpu"})
        self.assertEqual({f.image for f in flavours.RELEASE}, {pages.DEBIAN_ROOT, pages.GPU_ROOT})
        self.assertTrue(all(f.image.endswith(".erofs") for f in flavours.RELEASE))

    def test_no_build_or_release_step_names_the_cpu_initramfs(self):
        found = [(name, word) for name, text in repo_files().items() for word in self.GONE
                 if re.search(word, text)]
        self.assertEqual(found, [])

    def test_make_check_builds_both_by_default(self):
        with open(os.path.join(REPO, "Makefile"), encoding="utf-8") as f:
            text = f.read()
        [line] = [line for line in text.splitlines() if line.startswith("FLAVOURS ?=")]
        self.assertEqual(sorted(line.split("=", 1)[1].split()), sorted(f.name for f in flavours.RELEASE))
        [line] = [line for line in text.splitlines() if line.startswith("FLAVOUR ?=")]
        self.assertEqual(line.split("=", 1)[1].strip(), flavours.DEBIAN.name)

    def test_release_files_writes_each_root_with_its_licence_list_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as out:
            for f in flavours.RELEASE:
                with open(os.path.join(out, f.image), "wb") as w:
                    w.write(f"the {f.name} root".encode())
                lists = os.path.join(out, f.work, "root/usr/share/vtium-demo")
                os.makedirs(lists)
                with open(os.path.join(lists, "licences.tsv"), "w") as w:
                    w.write(f"# the {f.name} root's list\n")
            # What an earlier build of the initramfs left in OUT.
            with open(os.path.join(out, "vtium-demo-aarch64.cpio.gz"), "wb") as w:
                w.write(b"old")
            os.makedirs(os.path.join(out, "work/root/usr/share/vtium-demo"))
            with open(os.path.join(out, "work/root/usr/share/vtium-demo/licences.tsv"), "w") as w:
                w.write("# old\n")
            subprocess.run(["make", "--no-print-directory", "-s", "-C", REPO, "release-files", f"OUT={out}"],
                           check=True, capture_output=True)
            release = os.path.join(out, "release")
            self.assertEqual(sorted(os.listdir(release)), sorted(pages.RELEASE_FILES + (pages.SUMS,)))
            got = pages.read_image(release)
            self.assertEqual(got[pages.GPU_LICENCES], b"# the gpu root's list\n")
            self.assertEqual(got[pages.DEBIAN_ROOT], b"the debian root")

    def run_block(self, workflow, step):
        """The run block of the step named step in .github/workflows/workflow,
        with its indentation removed."""
        with open(os.path.join(REPO, ".github/workflows", workflow), encoding="utf-8") as f:
            text = f.read()
        found = re.search(rf"- name: {re.escape(step)}\n(?:\s+(?!- )\S.*\n)*?\s+run: \|\n((?:\s{{10}}.*\n|\n)+)",
                          text)
        self.assertIsNotNone(found, f"{workflow} has no step {step}")
        return "\n".join(line.strip() for line in found.group(1).splitlines())

    def test_ci_builds_and_compares_each_flavour_a_release_carries(self):
        run = self.run_block("ci.yml", "make image")
        built = re.findall(r'^make image TAG="\$VTIUM_TAG" COMMIT="\$VTIUM_COMMIT" FLAVOUR=(\S+)$', run, re.M)
        self.assertEqual(sorted(built), sorted(f.name for f in flavours.RELEASE))
        compared = re.findall(r'^cmp "\$OUT/(\S+)" "\$OUT/check/(\S+)/a/(\S+)"$', run, re.M)
        self.assertEqual(sorted(compared), sorted((f.image, f.name, f.image) for f in flavours.RELEASE))
        # make check puts each flavour's first build where the step looks.
        with open(os.path.join(REPO, "tests/check"), encoding="utf-8") as f:
            self.assertIn("debian | gpu | vm) dir=$out/check/$flavour ;;", f.read())
        self.assertIn("\nmake release-files\n", run)

    def published(self, step):
        """The files the gh release create of release.yml's step step
        publishes: the words after its last option's value."""
        run = self.run_block("release.yml", step)
        create = run[run.index("gh release create"):].replace("\\\n", " ").split("\n")[0].split()
        files = []
        for word in reversed(create):
            if word.startswith(("-", '"')) or word.endswith('"'):
                break
            files.append(word)
        return run, sorted(files)

    def test_release_yml_publishes_exactly_the_release_files(self):
        run, files = self.published("Publish the release")
        self.assertEqual(files, sorted(pages.RELEASE_FILES + (pages.SUMS,) + pages.VM_FILES + (pages.VM_SUMS,)))
        for name in pages.RELEASE_FILES + pages.VM_FILES + (pages.VM_SUMS,):
            self.assertIn(f"- \\`{name}\\`", run)


class VmCiTest(unittest.TestCase):
    """How ci.yml builds and boots the virtual machine, and how release.yml
    attests and publishes its files."""

    def workflow(self, name):
        with open(os.path.join(REPO, ".github/workflows", name), encoding="utf-8") as f:
            return f.read()

    run_block = ReleaseFlavoursTest.run_block
    published = ReleaseFlavoursTest.published

    def jobs(self, name):
        """The workflow's jobs: name -> the text of the job."""
        text = self.workflow(name)
        body = text[text.index("\njobs:\n"):]
        parts = re.split(r"\n  (?=[a-z][\w-]*:\n)", body)
        return {p.split(":", 1)[0]: p for p in parts[1:]}

    def test_the_vm_paths_name_the_virtual_machines_files_alone(self):
        found = re.search(r"^  VM_PATHS: '(.*)'$", self.workflow("ci.yml"), re.M)
        self.assertIsNotNone(found)
        paths = re.compile(found.group(1))
        for name in ("build/vm.py", "build/vm.ovf.in", "build/vm-init", "build/flavours.py", "vm/run-qemu.sh",
                     "guest-vm/etc/inittab", "tests/boot_vm.py", ".github/workflows/ci.yml"):
            self.assertTrue(paths.search(name), name)
        for name in ("page/index.html", "build/pages.py", "tests/test_vm.py", "README.md", "build/vmx.py",
                     "guest/etc/inittab", ".github/workflows/release.yml"):
            self.assertFalse(paths.search(name), name)

    def test_ci_builds_the_vm_for_a_release_a_run_by_hand_and_a_change_to_it(self):
        run = self.run_block("ci.yml", "Decide whether to build the virtual machine")
        self.assertIn('if [ "$RELEASE" = true ] || [ "$EVENT" = workflow_dispatch ]; then', run)
        self.assertIn('git diff --name-only HEAD^1 HEAD > "$RUNNER_TEMP/changed"', run)
        self.assertIn('if grep -E "$VM_PATHS" "$RUNNER_TEMP/changed"; then', run)
        self.assertIn("fetch-depth: 2", self.jobs("ci.yml")["ci"])

    def test_ci_checks_the_root_and_writes_the_files_twice_in_debians_image(self):
        run = self.run_block("ci.yml", "make check of the virtual machine's root")
        self.assertIn('make check TAG="$VTIUM_TAG" COMMIT="$VTIUM_COMMIT" FLAVOURS=vm', run)
        self.assertIn(f'cmp "$OUT/{flavours.VM.image}" "$OUT/check/vm/a/{flavours.VM.image}"', run)
        run = self.run_block("ci.yml", "Write the virtual machine's disk and downloads")
        self.assertRegex(self.workflow("ci.yml"), r"\n  VM_TOOLS: debian:trixie-slim@sha256:[0-9a-f]{64}\n")
        self.assertIn("awk -F '\\t' '$1 == \"snapshot\" { print $2 }' build/root.tsv", run)
        self.assertIn('echo "deb [check-valid-until=no] http:$SNAPSHOT trixie main" > /etc/apt/sources.list', run)
        for line in ('python3 -E -s build/vm.py --out "$OUT"', 'python3 -E -s build/vm.py files --out "$OUT"',
                     'cmp "$OUT/$f" "$again/$f"'):
            self.assertIn(line, run)
        self.assertIn(f"for f in {vm.DISK} {vm.OVA} {vm.QEMU_ZIP}; do", run)
        self.assertIn(f"sha256sum {' '.join(pages.VM_FILES)} > {pages.VM_SUMS}", run)
        self.assertIn('exec setpriv --reuid="${IDS%:*}" --regid="${IDS#*:}" --clear-groups', run)

    def test_vm_boot_boots_both_files_from_the_artifact(self):
        job = self.jobs("ci.yml")["vm-boot"]
        self.assertIn("needs: ci", job)
        self.assertIn("if: needs.ci.outputs.vm == 'true'", job)
        self.assertIn("name: ${{ needs.ci.outputs.vm-artifact }}", job)
        self.assertIn('KERNEL=="kvm", GROUP="kvm", MODE="0666"', job)
        self.assertIn('make -C "$GITHUB_WORKSPACE" vm-boot-files OUT="$RUNNER_TEMP/vm"', job)
        self.assertIn("runs under TCG", job)

    def test_the_attestation_job_alone_may_write_attestations(self):
        jobs = self.jobs("release.yml")
        attest = jobs["attest"]
        self.assertRegex(attest, r"uses: actions/attest-build-provenance@[0-9a-f]{40} # v\d")
        self.assertIn("id-token: write", attest)
        self.assertIn("attestations: write", attest)
        self.assertNotIn("contents: write", attest)
        for name in pages.VM_FILES:
            self.assertIn(f"vm/{name}\n", attest)
        for name, job in jobs.items():
            if name == "pages":
                self.assertEqual(re.findall(r"attestations:\s*(\w+)", job), ["read"])
            elif name != "attest":
                self.assertNotIn("attestations:", job, name)
        self.assertNotIn("attestations:", self.workflow("ci.yml"))
        # Publishing needs the attestation.
        for name in ("release", "preview"):
            self.assertIn("needs: [find, build, attest]", jobs[name], name)

    def test_a_commits_run_publishes_the_files_as_the_preview(self):
        jobs = self.jobs("release.yml")
        self.assertIn("if: needs.find.outputs.commit != ''", jobs["preview"])
        run, files = self.published("Publish the preview")
        self.assertEqual(files, sorted(pages.VM_FILES + (pages.VM_SUMS,)))
        self.assertIn(f"gh release create {pages.PREVIEW} ", run)
        self.assertIn("--prerelease", run)
        self.assertIn(f"gh release delete {pages.PREVIEW} -R", run)
        self.assertIn("vtium $DESCRIBE", run)
        # The page links the preview after a commit's run, and the release
        # of the tag after a tag's.
        self.assertIn("VM_RELEASE: ${{ needs.find.outputs.tag || 'preview' }}", jobs["pages"])
        self.assertIn('VM="$RUNNER_TEMP/vm" VM_RELEASE="$VM_RELEASE"', jobs["pages"])
        self.assertIn("needs.preview.result == 'success'", jobs["pages"])

    def find_step(self, env):
        """Runs release.yml's find step up to its check of the tag, with a gh
        that fails if it is called: (exit status, output)."""
        run = self.run_block("release.yml", "Find the vtium to build")
        head = run[:run.index("esac") + len("esac")]
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh")
            with open(gh, "w") as f:
                f.write("#!/bin/sh\necho gh was called >&2\nexit 99\n")
            os.chmod(gh, 0o755)
            out = os.path.join(tmp, "out")
            done = subprocess.run(["bash", "-euc", head + "\necho tag=$tag"], capture_output=True, text=True,
                                  env={"PATH": f"{tmp}:{os.environ['PATH']}", "GITHUB_OUTPUT": out,
                                       "COMMIT": "", **env})
        return done.returncode, done.stdout + done.stderr

    def test_the_find_step_never_takes_the_preview_for_a_vtium_release(self):
        for want in (pages.PREVIEW, "Preview", "preview-1"):
            code, out = self.find_step({"WANT": want})
            self.assertEqual(code, 1, out)
            self.assertIn("is not a vtium release tag", out)
            self.assertNotIn("gh was called", out)
        self.assertEqual(self.find_step({"WANT": "v0.1.0-alpha.14"}), (0, "tag=v0.1.0-alpha.14\n"))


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

    def test_ssh_tag_needs_the_release_signer(self):
        key = os.path.join(self.tmp, "signer")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
        self.run_git("-C", self.repo, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}",
                     "tag", "-s", "-m", "ssh", "v1-ssh")
        self.stops("v1-ssh")
        with open(key + ".pub") as f, open(os.path.join(self.tmp, "allowed_signers"), "w") as out:
            out.write('test@example.com namespaces="git" ' + f.read())
        with mock.patch.object(demo, "HERE", self.tmp):
            self.check("v1-ssh")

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

    def build(self, makefile, flavour=flavours.DEBIAN):
        """Runs build_tree on a checkout with makefile for flavour, and gives
        the commands it ran, each as (argv, env), and the tree it checked."""
        self.makefile(makefile)
        calls, checked = [], []

        def run(argv, env=None, **kwargs):
            calls.append((argv, env))
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

        with mock.patch.object(demo.subprocess, "run", run), \
                mock.patch.object(demo, "sysroot", lambda src, verb, arch: f"/sysroots/{arch}"), \
                mock.patch.object(demo, "check_machine", lambda tree, arch: checked.append((tree, arch))):
            quiet(demo.build_tree, self.src, os.path.join(self.tmp, "out"), self.tree, flavour)
        self.assertEqual(checked, [(self.tree, flavour.arch)])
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
        for want in (f"FEATURES={flavours.DEBIAN.features}", f"FRITS={demo.FRITS}",
                     f"FRIT_LAYERS={demo.FRIT_LAYERS}", f"DESTDIR={self.tree}"):
            self.assertIn(want, args)

    def test_the_review_builds_specimens_for_the_guest_only_with_the_card(self):
        def plan(flavour):
            makefile = "INSTALL_TARGET := x\ninstall-tree: config-release\nconfig-release: ; @:\n"
            calls = self.build(makefile, flavour)
            [(argv, env)] = [(a, e) for a, e in calls if "install-tree" in a]
            return subprocess.check_output(argv + ["-n"], env=env, text=True)

        self.assertNotIn("specimens", plan(flavours.VM))
        os.makedirs(os.path.join(self.src, "tools/vt"))
        open(os.path.join(self.src, "tools/vt/card.map"), "w").close()
        for flavour in (flavours.VM, flavours.DEBIAN):
            commands = plan(flavour)
            self.assertIn(f"--target {flavour.arch.triple}", commands)
            self.assertIn(f"/{flavour.arch.triple}/release/specimens {self.tree}/usr/lib/vtium-demo/specimens",
                          commands)

    def test_the_image_with_the_card_needs_its_map_and_executable(self):
        os.makedirs(os.path.join(self.src, "tools/vt"))
        open(os.path.join(self.src, "tools/vt/card.map"), "w").close()
        self.assertIn("card.map", demo.review_files(self.src))
        entries = [erofs.Entry(f"{demo.REVIEW}/card.map", "file", 0o644, data=b""),
                   erofs.Entry(check_image.REVIEW_PROGRAM, "file", 0o755)]
        path = "usr/lib/vtium-demo/specimens"
        self.assertIn(path, " ".join(check_image.check_review(entries, self.src)))
        entries.append(erofs.Entry(path, "file", 0o644))
        self.assertIn(path, " ".join(check_image.check_review(entries, self.src)))
        entries[-1].mode = 0o755
        self.assertEqual(check_image.check_review(entries, self.src), [])

    def test_the_cpu_path_flavour_builds_scroll_pan_and_the_gpu_flavour_does_not(self):
        # The maintainer chose scroll-pan for the demo's CPU path on
        # 2026-12-01. The GPU root keeps the GPU image's features.
        want = {"debian": "images bidi filters scroll-pan", "gpu": "images bidi filters gpu"}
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
        for want in (f"FEATURES={flavours.DEBIAN.features}", f"FRITS={demo.FRITS}",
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

    def test_the_vm_flavour_builds_for_x86_64_with_the_gpu_path(self):
        args, env = self.install_tree(self.build(FROM_ALPHA14, flavours.VM))
        self.assertIn("INSTALL_TARGET=x86_64-unknown-linux-gnu", args)
        self.assertIn("FEATURES=images bidi filters gpu", args)
        self.assertIn("HWACCEL=on", args)
        # A Makefile before alpha.14 builds for x86_64 already, so nothing
        # retargets it.
        calls = self.build(BEFORE_ALPHA14, flavours.VM)
        args, env = self.install_tree(calls)
        self.assertFalse([a for a in args if a.startswith(("X86_TARGET=", "INSTALL_TARGET=", "CARGO_", "PKG_CONFIG"))],
                         args)
        self.assertFalse([k for k in env if "AARCH64" in k.upper() and k not in os.environ], env)
        self.assertEqual(self.fetches(calls), [])

    def test_the_machine_check_takes_the_flavours_machine(self):
        self.stage("usr/bin/vtium", elf_header(X86_64))
        self.stage("usr/lib/x/libfoo.so", elf_header(X86_64))
        quiet(demo.check_machine, self.tree, flavours.AMD64)
        with self.assertRaises(SystemExit):
            quiet(demo.check_machine, self.tree, flavours.ARM64)
        self.stage("usr/lib/x/libbar.so", elf_header(AARCH64))
        with self.assertRaises(SystemExit):
            quiet(demo.check_machine, self.tree, flavours.AMD64)

    def test_the_machine_check_refuses_a_tree_with_no_program(self):
        self.stage("usr/bin/script", b"#!/bin/sh\n")
        with self.assertRaises(SystemExit):
            quiet(demo.check_machine, self.tree)


class VmFlavourTest(unittest.TestCase):
    """The VM flavour: the GPU flavour's root for x86_64, as a tar archive,
    which the downloadable virtual machine boots (ADR-1511 D5's note of
    2026-12-02). A release carries the virtual machine's files, which
    build/vm.py writes from it, and not the root itself."""

    def test_the_vm_flavour_is_the_gpu_root_for_x86_64_as_a_tar_archive(self):
        vm = flavours.named("vm")
        self.assertEqual(vm.arch, flavours.AMD64)
        self.assertEqual(vm.features, "images bidi filters gpu")
        self.assertEqual(vm.hwaccel, "on")
        self.assertTrue(vm.mesa)
        self.assertTrue(vm.vm)
        self.assertEqual(vm.image, "vtium-demo-vm-x86_64.tar")
        self.assertNotIn(vm, flavours.RELEASE)
        for f in flavours.RELEASE:
            self.assertEqual(f.arch, flavours.ARM64, f.name)
            self.assertFalse(f.vm, f.name)

    def test_the_checks_of_the_vm_root(self):
        checks = check_image.default_checks(flavours.VM)
        self.assertTrue({"vm", "mesa", "apt", "sources", "reviewfonts", "config", "machine", "init"} <= set(checks))
        self.assertNotIn("distro", checks)

    def elf(self, machine):
        return erofs.Entry("usr/bin/vtium", "file", 0o755, data=elf_header(machine) + bytes(64))

    def test_the_machine_check_of_the_vm_root_wants_x86_64(self):
        machine = check_image.flavour_checks(flavours.VM)["machine"]
        self.assertEqual(machine([self.elf(X86_64)], None), [])
        self.assertEqual(machine([self.elf(AARCH64)], None),
                         ["/usr/bin/vtium is for AArch64, not Advanced Micro Devices X86-64"])
        self.assertTrue(check_image.flavour_checks(flavours.GPU)["machine"]([self.elf(X86_64)], None))

    def test_the_mesa_check_of_the_vm_root_reads_x86_64s_folders_and_no_framebuffer_rule(self):
        # The GPU root's small root, in x86_64's folders, with the guest's
        # vtium.conf as the VM root keeps it.
        libs = gpu.Libraries("x86_64-linux-gnu")
        mesa = MesaTest()
        mesa.LIB = libs.libdir
        entries = mesa.root(files={gpu.VTIUM_CONF: b"[rules]\n" + gpu.CPU_RULE})
        check = check_image.flavour_checks(flavours.VM)["mesa"]
        self.assertEqual(check(entries, None), [])
        self.assertTrue(check_image.flavour_checks(flavours.GPU)["mesa"](entries, None))
        gone = [e for e in entries if e.path != libs.gbm_backend]
        self.assertEqual(check(gone, None), [f"the root has no /{libs.gbm_backend}, libgbm's backend"])

    def test_the_config_check_of_the_vm_root_runs_its_own_vtium(self):
        ran = []

        def run(argv, **kwargs):
            ran.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        with mock.patch.object(check_image.subprocess, "run", run), \
                mock.patch.object(check_image, "HOST", flavours.AMD64.triple):
            config = check_image.flavour_checks(flavours.VM)["config"]
            self.assertEqual(config([erofs.Entry("etc", "dir", 0o755)], None), [])
        self.assertEqual(ran[0][0], os.path.join(HERE, "inroot"))
        self.assertEqual(ran[0][2:], ["-", "-", "check-config", "--no-devices", "/etc/vtium/vtium.conf"])
        # A root for another machine needs vtium built for this one.
        with mock.patch.object(check_image, "HOST", flavours.AMD64.triple):
            self.assertEqual(check_image.flavour_checks(flavours.GPU)["config"]([], None),
                             ["this check needs --vtium-bin, the folder of vtium and vtium-font-helper "
                              "built for this machine"])

