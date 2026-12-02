"""make test: the Debian flavour's root (build/root.py), with no network and
no vtium build.

    tarball    the root's tarball unpacks with its owners and modes, the
               setuid and setgid bits dropped, and a member written through
               a link stops it
    install    a package unpacks whole and joins dpkg's database: its list,
               its control files and its stanza in the status file, in the
               order of the package names, with the triggers it activates
               left pending for the package that waits on them; a package
               with a maintainer script stops the build, unless the builder
               has read its scripts (CONFIGURED), as sudo's: then its scripts
               stay in dpkg's info folder, runnable, the builder gives the
               modes they set, and sudo alone keeps its setuid bit
    guest      the demo's users and groups join Debian's account files,
               Debian's lines stay, and a guest file that would replace
               another Debian file stops the build; the GPU root's copy of
               vtium.conf turns the framebuffer off; the VM's sudo rule is
               root's at mode 0440
    licences   every file and link of the root has a licence row: from the
               package whose dpkg list names it, or from a root row; a file
               with neither stops the build, and so does a Debian package
               with no package row, and a row for a package no flavour's
               root installs; build/licences.tsv and build/root.tsv give
               each of the GPU root's Mesa packages a licence and a pin;
               check_image.py's licence check fails on a root whose list
               leaves out a file
    sources    a package's source link names its source package at that
               source's exact version, a binNMU's included, from the Source
               field of its record; check_image.py's sources check fails on
               a root package with no row in the licence list, on a row whose
               version or source link is not the package's exact one, and on
               a GPL or LGPL package that sources.html would not link
    pack       the disk is the same bytes from the same tree, whatever times
               the files on this machine carry, and a changed
               SOURCE_DATE_EPOCH changes it; erofs.py reads back the owners
               and modes the packer gave; check_image.py's distro check
               fails on a disk with another label, no /sbin/init, a file
               of unkernel's base layer, or no name and image id for the
               base in /usr/lib/kw-distro and /usr/lib/kw-image
    vm         the VM flavour's root takes root.tsv's NAME:amd64 rows in
               place of the arm64 rows, keeps the rows of Architecture: all
               packages and drops other arm64 packages; the repository pins
               every package of it for amd64, with a licence row each, Mesa
               with Intel's libdrm and libpciaccess on amd64 alone, and
               sudo with libapparmor1 for the VM's root alone; its
               guest-vm/ files take the place of guest/'s or join them; its
               tar archive is the same bytes from the same tree whatever
               its times, and check_image.py reads back the owners, modes
               and links from it
"""

import io
import os
import re
import shutil
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
sys.path.insert(0, HERE)
import check_image  # noqa: E402
import demo  # noqa: E402
import erofs  # noqa: E402
import fetch  # noqa: E402
import flavours  # noqa: E402
import gpu  # noqa: E402
import root as rootfs  # noqa: E402

HAVE_EROFS = shutil.which("mkfs.erofs") and shutil.which("fsck.erofs")


def tar_bytes(members, compress=""):
    """A tar archive of members, each (name, kind, value, mode, uid, gid):
    kind 'file' with its bytes, 'dir', or 'sym' with its target."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=f"w:{compress}", format=tarfile.GNU_FORMAT) as tar:
        for name, kind, value, mode, uid, gid in members:
            info = tarfile.TarInfo(name)
            info.mode, info.uid, info.gid = mode, uid, gid
            if kind == "file":
                info.size = len(value)
                tar.addfile(info, io.BytesIO(value))
                continue
            info.type = {"dir": tarfile.DIRTYPE, "sym": tarfile.SYMTYPE}[kind]
            if kind == "sym":
                info.linkname = value
            tar.addfile(info)
    return buf.getvalue()


def ar_member(name, body):
    header = (name.encode().ljust(16) + b"0".ljust(12) + b"0".ljust(6) + b"0".ljust(6)
              + b"100644".ljust(8) + str(len(body)).encode().ljust(10) + b"`\n")
    return header + body + (b"\n" if len(body) % 2 else b"")


def make_deb(path, control, data):
    """A Debian package at path: control maps a control file's name to its
    bytes, and data lists the members of its data archive."""
    ctl = tar_bytes([(f"./{name}", "file", body, 0o644, 0, 0) for name, body in control.items()])
    with open(path, "wb") as f:
        f.write(b"!<arch>\n" + ar_member("debian-binary", b"2.0\n") + ar_member("control.tar", ctl)
                + ar_member("data.tar", tar_bytes(data)))


STATUS = """Package: base-files
Status: install ok installed
Version: 13.8

Package: libc-bin
Status: install ok installed
Source: glibc
Version: 2.41-12
Description: the C library's programs
 with a second line

Package: zlib1g
Status: install ok installed
Source: zlib (1:1.3)
Version: 1:1.3+b1

"""


def debian_root(tmp):
    """A small Debian root: dpkg's status file and info folder, with
    libc-bin waiting on the trigger ldconfig, and the account files."""
    root = os.path.join(tmp, "root")
    info = os.path.join(root, rootfs.INFO)
    os.makedirs(info)
    os.makedirs(os.path.join(root, "etc"))
    files = {
        rootfs.STATUS: STATUS,
        f"{rootfs.INFO}/libc-bin.triggers": "# a comment\ninterest-await ldconfig\n",
        f"{rootfs.INFO}/libc-bin.list": "/.\n/usr\n/usr/bin\n/usr/bin/ldd\n",
        f"{rootfs.INFO}/base-files.list": "/.\n/etc\n/etc/os-release\n",
        f"{rootfs.INFO}/zlib1g:arm64.list": "/.\n/usr\n/usr/lib\n/usr/lib/libz.so.1\n",
        "etc/os-release": "PRETTY_NAME=Debian\n",
        "etc/passwd": "root:x:0:0:root:/root:/bin/bash\nnobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n",
        "etc/group": "root:x:0:\nvideo:x:44:\nnogroup:x:65534:\n",
        "etc/shadow": "root:*:20000:0:99999:7:::\nnobody:*:20000:0:99999:7:::\n",
        "etc/gshadow": "root:*::\nvideo:*::\nnogroup:*::\n",
        "etc/shells": "/bin/sh\n/usr/bin/bash\n",
        "etc/profile": "debian\n",
        "usr/bin/ldd": "#!/bin/sh\n",
        "usr/lib/libz.so.1": "z",
    }
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "w", encoding="utf-8") as f:
            f.write(text)
    return root


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


class TarballTest(unittest.TestCase):
    def unpack(self, members):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rootfs.tar.gz")
            with open(path, "wb") as f:
                f.write(tar_bytes(members, "gz"))
            root = os.path.join(tmp, "root")
            os.makedirs(root)
            owners = {}
            rootfs.unpack_tarball(path, root, owners)
            return owners

    def test_keeps_owners_and_modes_and_drops_setuid_and_setgid(self):
        owners = self.unpack([
            (".", "dir", None, 0o755, 0, 0),
            ("etc", "dir", None, 0o755, 0, 0),
            ("etc/shadow", "file", b"root:*:::::::\n", 0o640, 0, 42),
            ("tmp", "dir", None, 0o1777, 0, 0),
            ("var", "dir", None, 0o755, 0, 0),
            ("var/mail", "dir", None, 0o2775, 0, 8),
            ("usr", "dir", None, 0o755, 0, 0),
            ("usr/bin", "dir", None, 0o755, 0, 0),
            ("usr/bin/su", "file", b"su", 0o4755, 0, 0),
            ("bin", "sym", "usr/bin", 0o777, 0, 0),
        ])
        self.assertEqual(owners["."], (0o755, 0, 0))
        self.assertEqual(owners["etc/shadow"], (0o640, 0, 42))
        self.assertEqual(owners["tmp"], (0o1777, 0, 0))
        self.assertEqual(owners["var/mail"], (0o775, 0, 8))
        self.assertEqual(owners["usr/bin/su"], (0o755, 0, 0))

    def test_stops_on_a_member_written_through_a_link(self):
        with self.assertRaises(fetch.PinError):
            self.unpack([
                ("usr", "dir", None, 0o755, 0, 0),
                ("usr/bin", "dir", None, 0o755, 0, 0),
                ("bin", "sym", "usr/bin", 0o777, 0, 0),
                ("bin/sh", "file", b"sh", 0o755, 0, 0),
            ])


class InstallTest(unittest.TestCase):
    CONTROL = (b"Package: libxkbcommon0\nSource: libxkbcommon\nVersion: 1.7.0-2\nArchitecture: arm64\n"
               b"Multi-Arch: same\nDescription: a keyboard library\n second line\n")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = debian_root(self.tmp)
        self.deb = os.path.join(self.tmp, "pkg.deb")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def install(self, control=None, extra=None):
        files = {"control": control or self.CONTROL, "md5sums": b"00  usr/lib/libxkbcommon.so.0\n",
                 "triggers": b"activate-noawait ldconfig\n"}
        files.update(extra or {})
        make_deb(self.deb, files, [
            (".", "dir", None, 0o755, 0, 0),
            ("./usr", "dir", None, 0o755, 0, 0),
            ("./usr/lib", "dir", None, 0o755, 0, 0),
            ("./usr/lib/libxkbcommon.so.0", "file", b"xkb", 0o644, 0, 0),
        ])
        owners = {}
        return rootfs.install_package(self.root, owners, "libxkbcommon0", self.deb), owners

    def test_the_package_joins_dpkgs_database(self):
        installed, owners = self.install()
        self.assertEqual(installed, ["usr", "usr/lib", "usr/lib/libxkbcommon.so.0"])
        self.assertEqual(owners["usr/lib/libxkbcommon.so.0"], (0o644, 0, 0))
        base = os.path.join(rootfs.INFO, "libxkbcommon0:arm64")
        self.assertEqual(read(self.root, base + ".list"), "/.\n/usr\n/usr/lib\n/usr/lib/libxkbcommon.so.0\n")
        self.assertEqual(read(self.root, base + ".md5sums"), "00  usr/lib/libxkbcommon.so.0\n")
        self.assertTrue(os.path.exists(os.path.join(self.root, base + ".triggers")))
        packages = rootfs.packages(self.root)
        self.assertEqual(list(packages), ["base-files", "libc-bin", "libxkbcommon0", "zlib1g"])
        self.assertEqual(packages["libxkbcommon0"], ("1.7.0-2", "libxkbcommon", "1.7.0-2"))
        self.assertEqual(packages["zlib1g"], ("1:1.3+b1", "zlib", "1:1.3"))
        status = read(self.root, rootfs.STATUS)
        self.assertIn("Package: libxkbcommon0\nStatus: install ok installed\nSource: libxkbcommon\n", status)
        self.assertIn("Description: a keyboard library\n second line\n\nPackage: zlib1g", status)

    def test_the_trigger_it_activates_is_left_pending(self):
        self.install()
        status = read(self.root, rootfs.STATUS)
        self.assertIn("Package: libc-bin\nStatus: install ok triggers-pending\n", status)
        self.assertIn(" with a second line\nTriggers-Pending: ldconfig\n\n", status)
        self.assertIn("Package: zlib1g\nStatus: install ok installed\n", status)

    def test_stops_on_a_maintainer_script(self):
        with self.assertRaises(rootfs.RootError):
            self.install(extra={"postinst": b"#!/bin/sh\n"})

    def sudo(self, postinst=True, files=None):
        """Installs a package named sudo with a postinst, /etc/sudoers at
        mode 0644, as Debian's has it, and two setuid programs, sudo and
        another."""
        control = {"control": b"Package: sudo\nVersion: 1.9\nArchitecture: amd64\nDescription: sudo\n"}
        if postinst:
            control["postinst"] = b"#!/bin/sh\nchmod 440 /etc/sudoers\n"
        make_deb(self.deb, control, files or [
            (".", "dir", None, 0o755, 0, 0),
            ("./etc", "dir", None, 0o755, 0, 0),
            ("./etc/sudoers", "file", b"root ALL=(ALL:ALL) ALL\n", 0o644, 0, 0),
            ("./usr", "dir", None, 0o755, 0, 0),
            ("./usr/bin", "dir", None, 0o755, 0, 0),
            ("./usr/bin/sudo", "file", b"sudo", 0o4755, 0, 0),
            ("./usr/bin/other", "file", b"other", 0o4755, 0, 0),
        ])
        owners = {}
        rootfs.install_package(self.root, owners, "sudo", self.deb)
        return owners

    def test_a_package_whose_scripts_the_builder_read_keeps_them(self):
        owners = self.sudo()
        script = os.path.join(self.root, rootfs.INFO, "sudo.postinst")
        self.assertEqual(read(self.root, script), "#!/bin/sh\nchmod 440 /etc/sudoers\n")
        # dpkg runs it when the visitor removes or upgrades the package.
        self.assertEqual(os.stat(script).st_mode & 0o777, 0o755)
        self.assertEqual(os.stat(os.path.join(self.root, rootfs.INFO, "sudo.list")).st_mode & 0o777, 0o644)
        # The builder sets the mode its postinst sets.
        self.assertEqual(owners["etc/sudoers"], (0o440, 0, 0))

    def test_sudo_alone_keeps_its_setuid_bit(self):
        owners = self.sudo()
        self.assertEqual(owners["usr/bin/sudo"], (0o4755, 0, 0))
        self.assertEqual(owners["usr/bin/other"], (0o755, 0, 0))

    def test_a_read_package_without_the_file_its_scripts_set_stops(self):
        with self.assertRaisesRegex(rootfs.RootError, "sudo has no /etc/sudoers"):
            self.sudo(files=[(".", "dir", None, 0o755, 0, 0)])

    def test_stops_on_another_package(self):
        with self.assertRaises(rootfs.RootError):
            self.install(control=self.CONTROL.replace(b"libxkbcommon0", b"libother"))


class GuestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = debian_root(self.tmp)
        self.guest = os.path.join(self.tmp, "guest")
        files = {
            "etc/passwd": "root:x:0:0:root:/root:/bin/sh\ndemo::1000:1000:vtium demo:/home/demo:/usr/bin/bash\n",
            "etc/group": "root:x:0:\nvideo:x:44:demo\ndemo:x:1000:\n",
            "etc/shadow": "root:*:20000:0:99999:7:::\ndemo::20000:0:99999:7:::\n",
            "etc/shells": "/bin/sh\n/usr/bin/bash\n/usr/bin/zsh\n",
            "etc/profile": "the demo's\n",
            "etc/vtium/vtium.conf": "conf\n",
        }
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.guest, rel)), exist_ok=True)
            with open(os.path.join(self.guest, rel), "w", encoding="utf-8") as f:
                f.write(text)
        self.stage = demo.Stage(self.root)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_the_demos_accounts_join_debians(self):
        extra = rootfs.stage_guest(self.stage, self.guest)
        self.assertEqual(read(self.root, "etc/passwd"),
                         "root:x:0:0:root:/root:/bin/bash\nnobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n"
                         "demo::1000:1000:vtium demo:/home/demo:/usr/bin/bash\n")
        self.assertEqual(read(self.root, "etc/group"), "root:x:0:\nvideo:x:44:demo\nnogroup:x:65534:\ndemo:x:1000:\n")
        self.assertEqual(read(self.root, "etc/gshadow"), "root:*::\nvideo:*::demo\nnogroup:*::\ndemo:!::\n")
        self.assertTrue(read(self.root, "etc/shadow").endswith("demo::20000:0:99999:7:::\n"))
        self.assertEqual(read(self.root, "etc/shells"), "/bin/sh\n/usr/bin/bash\n/usr/bin/zsh\n")
        self.assertEqual(read(self.root, "etc/profile"), "the demo's\n")
        self.assertEqual(os.readlink(os.path.join(self.root, "usr/sbin/init")), "../bin/busybox")
        self.assertEqual(extra, {"home/demo": (0o755, 1000, 1000)})
        self.assertEqual(self.stage.component["etc/passwd"], "vtium-demo")

    def test_stops_on_a_guest_file_that_would_replace_another(self):
        with open(os.path.join(self.guest, "etc/os-release"), "w", encoding="utf-8") as f:
            f.write("PRETTY_NAME=demo\n")
        with self.assertRaises(rootfs.RootError):
            rootfs.stage_guest(self.stage, self.guest)

    def test_the_gpu_roots_vtium_conf_turns_the_framebuffer_off(self):
        conf = os.path.join(self.guest, "etc/vtium/vtium.conf")
        with open(conf, "w", encoding="utf-8") as f:
            f.write("[rules]\ndisplay connector:platform-kwvirtio.0/Virtual-1 -> demo\ndisplay * -> demo\n")
        edit = {gpu.VTIUM_CONF: lambda data: gpu.vtium_conf(data, self.fail)}
        rootfs.stage_guest(self.stage, self.guest, edit)
        self.assertEqual(read(self.root, "etc/vtium/vtium.conf"),
                         "[rules]\ndisplay connector:platform-kwvirtio.0/Virtual-1 -> demo\ndisplay * -> off\n")
        self.assertEqual(self.stage.component["etc/vtium/vtium.conf"], "vtium-demo")

    def test_an_edit_never_replaces_a_debian_file(self):
        with open(os.path.join(self.guest, "etc/os-release"), "w", encoding="utf-8") as f:
            f.write("PRETTY_NAME=demo\n")
        with self.assertRaisesRegex(rootfs.RootError, "etc/os-release"):
            rootfs.stage_guest(self.stage, self.guest, {"etc/os-release": lambda data: data})

    def test_the_root_names_itself_for_unkernels_base(self):
        rootfs.stage_distro(self.stage, "a" * 40, "b" * 40)
        name = read(self.root, rootfs.KW_DISTRO)
        self.assertEqual(name, "vtiumdemo\n")
        # The base reads the name's first line and takes only a-z and 0-9.
        self.assertRegex(name.splitlines()[0], rootfs.DISTRO_NAME)
        self.assertEqual(read(self.root, rootfs.KW_IMAGE), "vtiumdemo-aaaaaaaaaaaa-bbbbbbbbbbbb\n")
        self.assertEqual(self.stage.component[rootfs.KW_DISTRO], "vtium-demo")

    def test_the_vm_roots_guest_files_take_the_place_of_guests_or_join_them(self):
        with open(os.path.join(self.guest, "etc/inittab"), "w", encoding="utf-8") as f:
            f.write("the browser's table\n")
        overlay = os.path.join(self.tmp, "guest-vm")
        for rel, text in (("etc/inittab", "the VM's table\n"), ("usr/lib/vtium-demo/dhcp", "#!/bin/sh\n")):
            os.makedirs(os.path.dirname(os.path.join(overlay, rel)), exist_ok=True)
            with open(os.path.join(overlay, rel), "w", encoding="utf-8") as f:
                f.write(text)
        os.chmod(os.path.join(overlay, "usr/lib/vtium-demo/dhcp"), 0o755)
        rootfs.stage_guest(self.stage, self.guest, overlay=overlay)
        self.assertEqual(read(self.root, "etc/inittab"), "the VM's table\n")
        self.assertEqual(read(self.root, "usr/lib/vtium-demo/dhcp"), "#!/bin/sh\n")
        self.assertTrue(os.access(os.path.join(self.root, "usr/lib/vtium-demo/dhcp"), os.X_OK))
        self.assertEqual(self.stage.component["etc/inittab"], "vtium-demo")
        self.assertEqual(self.stage.component["usr/lib/vtium-demo/dhcp"], "vtium-demo")
        # The guest's own files still merge as before.
        self.assertEqual(read(self.root, "etc/profile"), "the demo's\n")

    def test_the_vms_sudo_rule_is_roots_at_0440(self):
        overlay = os.path.join(self.tmp, "guest-vm")
        os.makedirs(os.path.join(overlay, "etc/sudoers.d"))
        with open(os.path.join(overlay, "etc/sudoers.d/demo"), "w", encoding="utf-8") as f:
            f.write("demo ALL=(ALL:ALL) NOPASSWD: ALL\n")
        extra = rootfs.stage_guest(self.stage, self.guest, overlay=overlay)
        self.assertEqual(extra["etc/sudoers.d/demo"], (0o440, 0, 0))
        self.assertEqual(self.stage.component["etc/sudoers.d/demo"], "vtium-demo")
        self.assertNotIn("etc/sudoers.d/demo", rootfs.stage_guest(demo.Stage(debian_root(
            tempfile.mkdtemp(dir=self.tmp))), self.guest))

    def test_the_browsers_roots_take_guests_files_alone(self):
        with open(os.path.join(self.guest, "etc/inittab"), "w", encoding="utf-8") as f:
            f.write("the browser's table\n")
        rootfs.stage_guest(self.stage, self.guest)
        self.assertEqual(read(self.root, "etc/inittab"), "the browser's table\n")
        self.assertFalse(os.path.lexists(os.path.join(self.root, "usr/lib/vtium-demo/dhcp")))

    def test_stops_on_a_new_user_with_an_id_debian_uses(self):
        with open(os.path.join(self.guest, "etc/passwd"), "a", encoding="utf-8") as f:
            f.write("clash:x:65534:65534::/:/bin/false\n")
        with self.assertRaises(rootfs.RootError):
            rootfs.stage_guest(self.stage, self.guest)


class LicencesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = debian_root(self.tmp)
        self.stage = demo.Stage(self.root)
        self.stage.data("usr/bin/vtium", b"vtium", "vtium", mode=0o755)
        self.rules = [("etc/passwd", "base-passwd"), ("etc/group", "base-passwd"), ("etc/shadow", "passwd"),
                      ("etc/gshadow", "passwd"), ("etc/shells", "debianutils"), ("etc/profile", "base-files"),
                      ("var/lib/dpkg/*", "dpkg")]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_every_file_has_a_package_or_a_root_row(self):
        rows = dict(rootfs.licence_rows(self.stage, self.rules))
        self.assertEqual(rows["usr/bin/ldd"], "libc-bin")
        self.assertEqual(rows["usr/lib/libz.so.1"], "zlib1g")
        self.assertEqual(rows[f"{rootfs.INFO}/zlib1g:arm64.list"], "zlib1g")
        self.assertEqual(rows["etc/passwd"], "base-passwd")
        self.assertEqual(rows[rootfs.STATUS], "dpkg")
        self.assertNotIn("usr/bin/vtium", rows)
        self.assertNotIn("usr", rows)

    def test_stops_on_a_file_with_no_row(self):
        with open(os.path.join(self.root, "etc/machine-id"), "w", encoding="utf-8") as f:
            f.write("0\n")
        with self.assertRaisesRegex(rootfs.RootError, "/etc/machine-id"):
            rootfs.licence_rows(self.stage, self.rules)

    def test_each_package_has_a_row_and_each_row_a_package(self):
        licences = {"base-files": "GPL-2.0-or-later", "libc-bin": "LGPL-2.1-or-later", "zlib1g": "Zlib"}
        rows = rootfs.package_rows(self.root, licences, {"vtium": ("MIT", "")})
        self.assertEqual(rows["zlib1g"], ("1:1.3+b1", "Zlib", "https://snapshot.debian.org/package/zlib/1:1.3/"))
        with self.assertRaisesRegex(rootfs.RootError, "no package row for zlib1g"):
            rootfs.package_rows(self.root, {k: v for k, v in licences.items() if k != "zlib1g"}, {})
        with self.assertRaisesRegex(rootfs.RootError, "libgone"):
            rootfs.package_rows(self.root, dict(licences, libgone="MIT"), {})

    def test_a_row_another_flavours_root_installs_is_no_stale_row(self):
        # The Debian flavour's root lacks Mesa, whose rows serve the GPU
        # flavour's root; a row for a package no flavour installs is stale.
        licences = {"base-files": "GPL-2.0-or-later", "libc-bin": "LGPL-2.1-or-later", "zlib1g": "Zlib",
                    "libgbm1": "MIT"}
        rows = rootfs.package_rows(self.root, licences, {}, other=("libgbm1",))
        self.assertNotIn("libgbm1", rows)
        with self.assertRaisesRegex(rootfs.RootError, "libgbm1, which the root does not have"):
            rootfs.package_rows(self.root, licences, {})
        with self.assertRaisesRegex(rootfs.RootError, "libgone"):
            rootfs.package_rows(self.root, dict(licences, libgone="MIT"), {}, other=("libgbm1",))

    def test_the_repositorys_rows_name_known_components(self):
        path = os.path.join(HERE, "..", "build", "licences.tsv")
        packages, rules = rootfs.read_licences(path)
        components, _ = demo.read_licences(path)
        self.assertGreater(len(packages), 70)
        for pattern, component in rules:
            self.assertTrue(component in packages or component in components, (pattern, component))
        for name in rootfs.PACKAGES:
            self.assertIn(name, packages)

    def test_the_repositorys_rows_cover_mesas_packages(self):
        # The GPU root's licence list takes each Mesa package's licence from
        # its package row, its version and source from dpkg's status file,
        # and the build fetches it by its pin in root.tsv.
        packages, _ = rootfs.read_licences(os.path.join(HERE, "..", "build", "licences.tsv"))
        pins = rootfs.read_pins()
        for name in ("libegl1", "libegl-mesa0", "libgbm1", "mesa-libgallium", "libllvm19", "libsensors5"):
            self.assertIn(name, rootfs.MESA)
        self.assertEqual(len(set(rootfs.MESA)), len(rootfs.MESA))
        for name in rootfs.MESA:
            self.assertIn(name, packages)
            pin = pins.get(name)
            self.assertIsNotNone(pin, name)
            self.assertEqual(pin.kind, "deb", name)
            self.assertEqual(pin.licence, packages[name], name)
            self.assertRegex(pin.source, r"^https://snapshot\.debian\.org/package/[a-z0-9.+-]+/[^/]+/$", name)


class SourcesTest(unittest.TestCase):
    # The licences of STATUS's packages.
    LICENCES = {"base-files": "GPL-2.0-or-later", "libc-bin": "LGPL-2.1-or-later", "zlib1g": "Zlib"}
    LINKS = {"base-files": "https://snapshot.debian.org/package/base-files/13.8/",
             "libc-bin": "https://snapshot.debian.org/package/glibc/2.41-12/",
             "zlib1g": "https://snapshot.debian.org/package/zlib/1:1.3/"}
    FILES = {"base-files": "etc/os-release", "libc-bin": "usr/bin/ldd", "zlib1g": "usr/lib/libz.so.1"}

    def test_a_link_names_the_exact_version(self):
        installed = rootfs.read_status(STATUS)
        self.assertEqual(installed["zlib1g"], ("1:1.3+b1", "zlib", "1:1.3"))
        self.assertEqual(installed["libc-bin"], ("2.41-12", "glibc", "2.41-12"))
        self.assertEqual(installed["base-files"], ("13.8", "base-files", "13.8"))
        self.assertEqual(rootfs.source_link("zlib1g", "1:1.3+b1", "zlib (1:1.3)"), self.LINKS["zlib1g"])
        self.assertEqual(rootfs.source_link("libc-bin", "2.41-12", "glibc"), self.LINKS["libc-bin"])
        self.assertEqual(rootfs.source_link("base-files", "13.8"), self.LINKS["base-files"])
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        rows = rootfs.package_rows(debian_root(tmp), self.LICENCES, {})
        self.assertEqual({name: row[2] for name, row in rows.items()}, self.LINKS)
        for source in ("zlib (1:1.3", "zlib 1:1.3", "Zlib", "zlib (1:1.3) (2)"):
            with self.assertRaisesRegex(rootfs.RootError, "names its source"):
                rootfs.source_of("zlib1g", "1:1.3+b1", source)

    def entries(self, rows):
        """A root's entries: STATUS, the files the rows name and a licence
        list of rows, each (package, version, licence, source)."""
        lines = "".join(f"/{self.FILES[name]}\t{name}\t{version}\t{licence}\t{source}\n"
                        for name, version, licence, source in rows)
        out = [erofs.Entry(rootfs.STATUS, "file", 0o644, data=STATUS.encode()),
               erofs.Entry(check_image.LICENCE_LIST, "file", 0o644, data=("# a list\n" + lines).encode())]
        return out + [erofs.Entry(path, "file", 0o644, data=b"x") for path in self.FILES.values()]

    def good_rows(self):
        versions = {name: version for name, (version, _, _) in rootfs.read_status(STATUS).items()}
        return [(name, versions[name], self.LICENCES[name], self.LINKS[name]) for name in sorted(self.FILES)]

    def test_the_sources_check_passes_a_root_whose_list_covers_each_package(self):
        self.assertEqual(check_image.check_sources(self.entries(self.good_rows()), None), [])

    def test_the_sources_check_fails_on_a_package_with_no_licence_row(self):
        rows = [r for r in self.good_rows() if r[0] != "zlib1g"]
        self.assertEqual(check_image.check_sources(self.entries(rows), None),
                         ["the root's package zlib1g 1:1.3+b1 has no row in the licence list"])

    def test_the_sources_check_fails_on_a_gpl_package_with_no_source_link(self):
        rows = [r if r[0] != "libc-bin" else r[:3] + ("-",) for r in self.good_rows()]
        failures = check_image.check_sources(self.entries(rows), None)
        self.assertIn("sources.html: libc-bin 2.41-12 is under LGPL-2.1-or-later, and its licence row "
                      "names no link to its source but '-'", failures)
        self.assertIn("sources.html does not link the source of libc-bin 2.41-12, under LGPL-2.1-or-later, "
                      "at https://snapshot.debian.org/package/glibc/2.41-12/", failures)

    def test_the_sources_check_fails_on_a_link_to_another_version(self):
        # The binNMU's own version, which snapshot.debian.org has no source of.
        rows = [r if r[0] != "zlib1g" else r[:3] + ("https://snapshot.debian.org/package/zlib/1:1.3+b1/",)
                for r in self.good_rows()]
        self.assertEqual(check_image.check_sources(self.entries(rows), None),
                         ["the licence list gives /usr/lib/libz.so.1 to zlib1g 1:1.3+b1 with the source "
                          "https://snapshot.debian.org/package/zlib/1:1.3+b1/, and dpkg's status file gives "
                          "1:1.3+b1, whose source is https://snapshot.debian.org/package/zlib/1:1.3/"])
        rows = [r if r[0] != "base-files" else (r[0], "13.7") + r[2:] for r in self.good_rows()]
        self.assertEqual(len(check_image.check_sources(self.entries(rows), None)), 2)


@unittest.skipUnless(HAVE_EROFS, "the root's disk needs erofs-utils")
class PackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "root")
        for rel in ("etc", "tmp", "home/demo", "usr/sbin", "usr/bin", "usr/share/vtium-demo"):
            os.makedirs(os.path.join(self.root, rel))
        for rel, data in (("etc/shadow", b"root:*:::::::\n"), ("usr/bin/busybox", b"\x7fELF"),
                          ("usr/share/vtium-demo/licences.tsv", b"")):
            with open(os.path.join(self.root, rel), "wb") as f:
                f.write(data)
        os.chmod(os.path.join(self.root, "usr/bin/busybox"), 0o755)
        os.symlink("usr/sbin", os.path.join(self.root, "sbin"))
        os.symlink("../bin/busybox", os.path.join(self.root, "usr/sbin/init"))
        self.owners = {".": (0o755, 0, 0), "etc/shadow": (0o640, 0, 42), "tmp": (0o1777, 0, 0),
                       "home/demo": (0o755, 1000, 1000)}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def pack(self, name, mtime):
        image = os.path.join(self.tmp, name)
        rootfs.pack(self.root, self.owners, image, mtime)
        with open(image, "rb") as f:
            return f.read()

    def touch_all(self, when):
        for dirpath, dirnames, filenames in os.walk(self.root):
            for name in dirnames + filenames:
                os.utime(os.path.join(dirpath, name), (when, when), follow_symlinks=False)

    def test_the_same_tree_gives_the_same_bytes_whatever_its_times(self):
        self.touch_all(1_000_000_000)
        first = self.pack("a.erofs", 1_700_000_000)
        self.touch_all(1_900_000_000)
        second = self.pack("b.erofs", 1_700_000_000)
        self.assertEqual(first, second)

    def test_a_changed_mtime_makes_two_builds_differ(self):
        self.assertNotEqual(self.pack("a.erofs", 1_700_000_000), self.pack("b.erofs", 1_700_000_001))

    def test_the_owners_and_modes_come_back(self):
        self.pack("root.erofs", 1_700_000_000)
        disk = erofs.read(os.path.join(self.tmp, "root.erofs"))
        self.assertEqual(disk.label, "kwroot")
        got = {e.path: (e.kind, e.mode, e.uid, e.gid, e.target) for e in disk.entries()}
        self.assertEqual(got["."], ("dir", 0o755, 0, 0, ""))
        self.assertEqual(got["etc/shadow"], ("file", 0o640, 0, 42, ""))
        self.assertEqual(got["tmp"], ("dir", 0o1777, 0, 0, ""))
        self.assertEqual(got["home/demo"], ("dir", 0o755, 1000, 1000, ""))
        self.assertEqual(got["usr/bin/busybox"], ("file", 0o755, 0, 0, ""))
        self.assertEqual(got["sbin"], ("link", 0o777, 0, 0, "usr/sbin"))

    def entries(self, name="root.erofs"):
        self.pack(name, 1_700_000_000)
        return check_image.root_entries(os.path.join(self.tmp, name))

    def test_the_licence_check_fails_on_a_root_file_with_no_row(self):
        rows = "".join(f"/{p}\tc\t1\tMIT\thttps://example.org/\n" for p in
                       ("etc/shadow", "usr/bin/busybox", "usr/share/vtium-demo/licences.tsv", "sbin"))
        with open(os.path.join(self.root, "usr/share/vtium-demo/licences.tsv"), "w", encoding="utf-8") as f:
            f.write(rows)
        entries, _ = self.entries()
        self.assertEqual(check_image.check_licences(entries, None),
                         ["/usr/sbin/init has no row in the licence list"])
        with open(os.path.join(self.root, "usr/share/vtium-demo/licences.tsv"), "a", encoding="utf-8") as f:
            f.write("/usr/sbin/init\tc\t1\tMIT\thttps://example.org/\n")
        entries, _ = self.entries("again.erofs")
        self.assertEqual(check_image.check_licences(entries, None), [])

    def test_the_modes_check_takes_debians_shadow(self):
        entries, _ = self.entries()
        os.makedirs(os.path.join(self.root, "root"))
        self.owners["root"] = (0o700, 0, 0)
        entries, _ = self.entries("again.erofs")
        self.assertEqual(check_image.check_modes(entries, None), [])
        self.owners["etc/shadow"] = (0o600, 0, 0)
        entries, _ = self.entries("shadow.erofs")
        self.assertEqual(check_image.check_modes(entries, None),
                         ["/etc/shadow is ('file', 384, 0, 0), not ('file', 416, 0, 42) (kind, mode, owner, group)"])

    def name_the_root(self, name=rootfs.DISTRO + "\n", image="vtiumdemo-test\n"):
        for rel, text in ((rootfs.KW_DISTRO, name), (rootfs.KW_IMAGE, image)):
            path = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.lexists(path):
                os.remove(path)
            if text is not None:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)

    def test_the_distro_check(self):
        self.name_the_root()
        entries, label = self.entries()
        self.assertEqual(check_image.check_distro(entries, None, label=label), [])
        self.assertTrue(check_image.check_distro(entries, None, label="other"))
        os.remove(os.path.join(self.root, "usr/sbin/init"))
        entries, label = self.entries("noinit.erofs")
        self.assertEqual(check_image.check_distro(entries, None, label=label), ["/sbin/init leads to no program"])
        os.makedirs(os.path.join(self.root, "usr/lib/kw"))
        entries, label = self.entries("kw.erofs")
        self.assertIn("/usr/lib/kw is in unkernel's base layer's folder /usr/lib/kw",
                      check_image.check_distro(entries, None, label=label))

    def test_the_distro_check_fails_on_a_root_the_base_cannot_name(self):
        self.name_the_root()
        entries, label = self.entries()
        self.assertEqual(check_image.check_distro(entries, None, label=label), [])
        self.name_the_root(name="vtium-demo\n")
        entries, label = self.entries("dash.erofs")
        self.assertEqual(len(check_image.check_distro(entries, None, label=label)), 1)
        self.assertIn("names no distribution", check_image.check_distro(entries, None, label=label)[0])
        self.name_the_root(name=None)
        entries, label = self.entries("noname.erofs")
        self.assertIn("names no distribution", check_image.check_distro(entries, None, label=label)[0])
        self.name_the_root(image=None)
        entries, label = self.entries("noimage.erofs")
        self.assertEqual(check_image.check_distro(entries, None, label=label),
                         [f"/{rootfs.KW_IMAGE} names no image id"])



class TarTest(unittest.TestCase):
    """The VM flavour's root, a tar archive that mkfs.ext4 -d reads."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, "root")
        for rel in ("etc", "tmp", "home/demo", "usr/sbin", "usr/bin"):
            os.makedirs(os.path.join(self.root, rel))
        for rel, data in (("etc/shadow", b"root:*:::::::\n"), ("usr/bin/busybox", b"\x7fELF")):
            with open(os.path.join(self.root, rel), "wb") as f:
                f.write(data)
        os.chmod(os.path.join(self.root, "usr/bin/busybox"), 0o755)
        os.symlink("usr/sbin", os.path.join(self.root, "sbin"))
        os.symlink("../bin/busybox", os.path.join(self.root, "usr/sbin/init"))
        self.owners = {".": (0o755, 0, 0), "etc/shadow": (0o640, 0, 42), "tmp": (0o1777, 0, 0),
                       "home/demo": (0o755, 1000, 1000)}

    def pack(self, name, mtime=1_700_000_000):
        image = os.path.join(self.tmp, name)
        rootfs.pack_tar(self.root, self.owners, image, mtime)
        with open(image, "rb") as f:
            return f.read()

    def test_the_same_tree_gives_the_same_bytes_whatever_its_times(self):
        for when, name in ((1_000_000_000, "a.tar"), (1_900_000_000, "b.tar")):
            for dirpath, dirnames, filenames in os.walk(self.root):
                for n in dirnames + filenames:
                    os.utime(os.path.join(dirpath, n), (when, when), follow_symlinks=False)
            self.pack(name)
        with open(os.path.join(self.tmp, "a.tar"), "rb") as a, open(os.path.join(self.tmp, "b.tar"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertNotEqual(self.pack("c.tar", 1_700_000_001), self.pack("d.tar"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "a.tar.part")))

    def test_check_image_reads_the_owners_modes_and_links_back(self):
        self.pack("root.tar")
        entries, label = check_image.root_entries(os.path.join(self.tmp, "root.tar"))
        self.assertIsNone(label)
        got = {e.path: (e.kind, e.mode, e.uid, e.gid, e.target) for e in entries}
        self.assertEqual(got["."], ("dir", 0o755, 0, 0, ""))
        self.assertEqual(got["etc/shadow"], ("file", 0o640, 0, 42, ""))
        self.assertEqual(got["tmp"], ("dir", 0o1777, 0, 0, ""))
        self.assertEqual(got["home/demo"], ("dir", 0o755, 1000, 1000, ""))
        self.assertEqual(got["usr/bin/busybox"], ("file", 0o755, 0, 0, ""))
        self.assertEqual(got["sbin"], ("link", 0o777, 0, 0, "usr/sbin"))
        self.assertEqual({e.path: e.data for e in entries if e.kind == "file"},
                         {"etc/shadow": b"root:*:::::::\n", "usr/bin/busybox": b"\x7fELF"})


def pin(name, url, kind="deb"):
    return fetch.Pin(kind, name, "1", url, "0" * 64, "MIT", "https://example.org/")


class PinsForTest(unittest.TestCase):
    """root.pins_for gives each flavour's root the rows of its machine."""

    PINS = {p.name: p for p in (
        pin("debian-trixie-slim", "https://example.org/arm64/rootfs.tar.gz", "file"),
        pin("debian-trixie-slim:amd64", "https://example.org/amd64/rootfs.tar.gz", "file"),
        pin("busybox-static", "https://example.org/busybox-static_1_arm64.deb"),
        pin("busybox-static:amd64", "https://example.org/busybox-static_1_amd64.deb"),
        pin("xkb-data", "https://example.org/xkb-data_1_all.deb"),
        pin("libonly-arm", "https://example.org/libonly-arm_1_arm64.deb"),
        pin("debian-trixie-inrelease", "https://example.org/InRelease", "file"),
    )}

    def test_arm64_takes_the_rows_without_a_machine(self):
        got = rootfs.pins_for(self.PINS, "arm64")
        self.assertEqual(sorted(got), ["busybox-static", "debian-trixie-inrelease", "debian-trixie-slim",
                                       "libonly-arm", "xkb-data"])
        self.assertTrue(got["busybox-static"].url.endswith("_arm64.deb"))
        self.assertIn("/arm64/", got["debian-trixie-slim"].url)

    def test_amd64_takes_its_own_rows_and_all_and_drops_arm64_packages(self):
        got = rootfs.pins_for(self.PINS, "amd64")
        self.assertEqual(sorted(got), ["busybox-static", "debian-trixie-inrelease", "debian-trixie-slim",
                                       "xkb-data"])
        self.assertTrue(got["busybox-static"].url.endswith("_amd64.deb"))
        self.assertIn("/amd64/", got["debian-trixie-slim"].url)
        self.assertTrue(got["xkb-data"].url.endswith("_all.deb"))

    def test_mesa_needs_intels_libdrm_on_amd64_alone(self):
        self.assertEqual(rootfs.mesa("arm64"), rootfs.MESA)
        self.assertEqual(set(rootfs.mesa("amd64")) - set(rootfs.MESA), {"libdrm-intel1", "libpciaccess0"})
        self.assertEqual(set(rootfs.all_packages()),
                         set(rootfs.PACKAGES) | set(rootfs.MESA) | {"libdrm-intel1", "libpciaccess0"}
                         | {"sudo", "libapparmor1"})

    def test_the_vm_root_alone_installs_sudo(self):
        self.assertEqual(set(rootfs.VM_PACKAGES), {"sudo", "libapparmor1"})
        self.assertTrue(set(rootfs.VM_PACKAGES) <= set(demo.root_packages(flavours.VM)))
        for flavour in (flavours.DEBIAN, flavours.GPU):
            self.assertFalse(set(rootfs.VM_PACKAGES) & set(demo.root_packages(flavour)), flavour.name)
        # The browser's roots have no row of sudo's to take.
        self.assertFalse(set(rootfs.VM_PACKAGES) & set(rootfs.pins_for(rootfs.read_pins(), "arm64")))

    def test_the_repository_pins_the_vm_root_for_amd64(self):
        pins = rootfs.pins_for(rootfs.read_pins(), "amd64")
        arm64 = rootfs.read_pins()
        packages, _ = rootfs.read_licences(os.path.join(HERE, "..", "build", "licences.tsv"))
        self.assertTrue(pins[rootfs.TARBALL].url.endswith("/trixie/slim/oci/blobs/rootfs.tar.gz"))
        self.assertNotEqual(pins[rootfs.TARBALL].sha256, arm64[rootfs.TARBALL].sha256)
        self.assertEqual(pins[rootfs.TARBALL].version, arm64[rootfs.TARBALL].version)
        for name in (rootfs.LOCALES,) + rootfs.PACKAGES + rootfs.mesa("amd64") + rootfs.VM_PACKAGES:
            self.assertIn(name, pins, name)
            self.assertEqual(pins[name].kind, "deb", name)
            self.assertRegex(pins[name].url, rf"/{re.escape(name)}_[^/]+_(amd64|all)\.deb$", name)
            # The same version as the arm64 root's, from the same snapshot.
            if name in arm64:
                self.assertEqual(pins[name].version, arm64[name].version, name)
        # Each package of Mesa's and sudo's has its licence row, which its
        # pin repeats.
        for name in rootfs.mesa("amd64") + rootfs.VM_PACKAGES:
            self.assertEqual(pins[name].licence, packages.get(name), name)


if __name__ == "__main__":
    unittest.main()
