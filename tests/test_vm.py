"""make test: the virtual machine's disk (build/vm.py) and its boot check
(tests/boot_vm.py), with no network, no kernel and no vtium build.

    modules    a module's .modinfo fields are read from its ELF file, xz
               compressed or not; loading a driver loads each module it
               needs first, a module the kernel lacks stops the build, and
               modules.dep and modules.alias are written as depmod writes
               them, so busybox's modprobe loads the deepest module first
    initramfs  the archive reads back whole, as cpio reads it; the
               initramfs holds init, busybox and its links, modprobe where
               the kernel looks for it, the module tree, /etc/modules in
               MODULES' order, the folders init mounts on and
               /dev/console; it is xz with the CRC32 check the kernel reads
    root       the module tree and modprobe join the root's tar archive in
               path order with the folders they need, the root's licence
               list is replaced, a path the root already has stops it, and
               the list check fails on a file with no row and on a row with
               no file
    licences   every file the disk adds has a component, a new one stops
               the build, and the boot partition's list has a row for each
               of its files and each file inside the initramfs
    disk       the MBR holds the boot code, the signature, a bootable FAT
               partition from 1 MiB and the root after it; syslinux's
               settings name the kernel, the initramfs and the root's UUID;
               the boot partition holds exactly its files and is the same
               bytes twice; an mkfs.ext4 older than 1.47.1 stops the build
    pins       build/root.tsv pins one kernel and syslinux for amd64 alone,
               the kernel's source being the kernel's own, and MODULES
               names the display, network, disk and input drivers
    boot       the boot check compares screens but for the cursor, and
               boots the disk with snapshot=on
"""

import io
import lzma
import os
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
sys.path.insert(0, HERE)
import boot_vm  # noqa: E402
import demo  # noqa: E402
import fetch  # noqa: E402
import root as rootfs  # noqa: E402
import vm  # noqa: E402

VERSION = "6.0.0-test"


def fake_module(fields):
    """A 64-bit ELF file with a .modinfo section of fields, NAME=VALUE."""
    info = b"".join(f.encode() + b"\0" for f in fields)
    names = b"\0.modinfo\0.shstrtab\0"
    info_at = 64
    names_at = info_at + len(info)
    shoff = (names_at + len(names) + 7) // 8 * 8
    head = bytearray(64)
    head[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<Q", head, 0x28, shoff)
    struct.pack_into("<HHH", head, 0x3A, 64, 3, 2)
    body = bytes(head) + info + names
    body += b"\0" * (shoff - len(body))
    for sec in ((0, 0, 0, 0, 0, 0, 0, 0, 0, 0), (1, 1, 0, 0, info_at, len(info), 0, 0, 1, 0),
                (10, 3, 0, 0, names_at, len(names), 0, 0, 1, 0)):
        body += struct.pack("<IIQQQQIIQQ", *sec)
    return body


def kernel_folder(top, modules):
    """A module folder at top: modules maps a path under kernel/ to its
    .modinfo fields; each module is written xz-compressed."""
    for rel, fields in modules.items():
        path = os.path.join(top, "kernel", rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(lzma.compress(fake_module(fields)))
    for name in ("modules.builtin", "modules.builtin.modinfo"):
        with open(os.path.join(top, name), "wb") as f:
            f.write(f"{name}\n".encode())


# Three modules: a driver that needs a helper and a core, and a helper that
# needs the core.
MODULES = {
    "drivers/a/drv-a.ko.xz": ["alias=pci:v00001234d*", "depends=help_b,core-c", "name=drv_a"],
    "drivers/b/help_b.ko.xz": ["depends=core_c", "name=help_b"],
    "lib/core-c.ko.xz": ["depends=", "name=core_c"],
    "lib/unused.ko.xz": ["depends=", "name=unused"],
}


class ModulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        kernel_folder(self.tmp, MODULES)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_modinfo_reads_the_section_compressed_or_not(self):
        raw = fake_module(["alias=one", "alias=two", "depends=x,y-z"])
        for data in (raw, lzma.compress(raw)):
            fields = vm.modinfo(data)
            self.assertEqual(fields["alias"], ["one", "two"])
            self.assertEqual(vm.depends(fields), ["x", "y_z"])

    def test_a_driver_loads_after_the_modules_it_needs(self):
        tree, order = vm.module_tree(self.tmp, VERSION, wanted=("drv_a",))
        self.assertEqual(order, ["core_c", "help_b", "drv_a"])
        self.assertEqual(sorted(tree), ["kernel/drivers/a/drv-a.ko.xz", "kernel/drivers/b/help_b.ko.xz",
                                        "kernel/lib/core-c.ko.xz", "modules.alias", "modules.builtin",
                                        "modules.builtin.modinfo", "modules.dep"])
        with open(os.path.join(self.tmp, "kernel/lib/core-c.ko.xz"), "rb") as f:
            self.assertEqual(tree["kernel/lib/core-c.ko.xz"], f.read())

    def test_modules_dep_lists_the_deepest_module_last(self):
        tree, _ = vm.module_tree(self.tmp, VERSION, wanted=("drv_a",))
        self.assertEqual(tree["modules.dep"].decode(),
                         "kernel/drivers/a/drv-a.ko.xz: kernel/drivers/b/help_b.ko.xz kernel/lib/core-c.ko.xz\n"
                         "kernel/drivers/b/help_b.ko.xz: kernel/lib/core-c.ko.xz\n"
                         "kernel/lib/core-c.ko.xz:\n")
        self.assertIn("alias pci:v00001234d* drv_a\n", tree["modules.alias"].decode())

    def test_a_missing_module_stops_the_build(self):
        os.remove(os.path.join(self.tmp, "kernel/lib/core-c.ko.xz"))
        with self.assertRaisesRegex(vm.VmError, "no module core_c, which drv_a needs"):
            vm.module_tree(self.tmp, VERSION, wanted=("drv_a",))
        with self.assertRaisesRegex(vm.VmError, "no module nothere"):
            vm.module_tree(self.tmp, VERSION, wanted=("nothere",))

    def test_modules_that_need_each_other_stop_the_build(self):
        info = {"a": {"depends": ["b"]}, "b": {"depends": ["a"]}}
        with self.assertRaisesRegex(vm.VmError, "need each other"):
            vm.closure(["a"], info)


class InitramfsTest(unittest.TestCase):
    def build(self):
        tree = {"kernel/x.ko.xz": b"module", "modules.dep": b"kernel/x.ko.xz:\n"}
        return vm.initramfs(b"#!/bin/sh\n", b"BUSYBOX", tree, VERSION, ("x", "y"), 1234)

    def test_the_archive_reads_back(self):
        entries = vm.read_archive(self.build())
        self.assertEqual(entries["init"], (0o100755, b"#!/bin/sh\n", (0, 0)))
        self.assertEqual(entries["bin/busybox"][:2], (0o100755, b"BUSYBOX"))
        for applet in vm.APPLETS:
            self.assertEqual(entries[f"bin/{applet}"][:2], (0o120777, b"busybox"), applet)
        self.assertEqual(entries["sbin/modprobe"][:2], (0o120777, b"../bin/busybox"))
        self.assertEqual(entries[f"lib/modules/{VERSION}/kernel/x.ko.xz"][1], b"module")
        self.assertEqual(entries["etc/modules"][1], b"x\ny\n")
        self.assertEqual(entries["dev/console"], (0o020600, b"", (5, 1)))
        for d in ("dev", "proc", "sys", "newroot", "bin", "sbin", "etc", f"lib/modules/{VERSION}/kernel"):
            self.assertTrue(stat.S_ISDIR(entries[d][0]), d)

    def test_the_init_loads_modules_in_the_order_given(self):
        # vm-init reads /etc/modules, which the build fills from MODULES.
        with open(vm.INIT, encoding="utf-8") as f:
            init = f.read()
        self.assertIn("done < /etc/modules", init)
        self.assertIn("exec switch_root /newroot /sbin/init", init)

    def test_every_entry_has_its_time_and_root_as_owner(self):
        data = self.build()
        pos = 0
        while True:
            fields = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
            name_end = pos + 110 + fields[11] - 1
            name = data[pos + 110:name_end].decode()
            if name == "TRAILER!!!":
                break
            self.assertEqual(fields[2:4], [0, 0], name)
            self.assertEqual(fields[5], 1234, name)
            pos = name_end + 1
            pos += -pos % 4
            pos += fields[6] + (-(pos + fields[6]) % 4)
        self.assertEqual(vm.pack_archive([], 1234), vm.pack_archive([], 1234))

    @unittest.skipUnless(shutil.which("cpio"), "needs cpio")
    def test_cpio_lists_the_archive(self):
        done = subprocess.run(["cpio", "-t", "--quiet"], input=self.build(), capture_output=True, check=True)
        self.assertEqual(sorted(done.stdout.decode().split()), sorted(vm.read_archive(self.build())))

    def test_xz_is_what_the_kernel_reads(self):
        packed = vm.xz(b"initramfs" * 100)
        self.assertEqual(packed[:6], b"\xfd7zXZ\x00")
        # The stream flags: the check is CRC32.
        self.assertEqual(packed[6:8], b"\x00\x01")
        self.assertEqual(lzma.decompress(packed), b"initramfs" * 100)


def small_root(path, licences):
    """A tar archive of a small root at path, with busybox and a licence
    list."""
    with tarfile.open(path, "w", format=tarfile.GNU_FORMAT) as tar:
        for name, data in ((".", None), ("usr", None), ("usr/bin", None), ("usr/bin/busybox", b"bb"),
                           ("usr/lib", None), ("usr/share", None), ("usr/share/vtium-demo", None),
                           (vm.LICENCE_LIST, licences), ("var", None)):
            info = tarfile.TarInfo(name)
            info.mtime = 77
            if data is None:
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
            else:
                info.size, info.mode = len(data), 0o644
                tar.addfile(info, io.BytesIO(data))


class RootTest(unittest.TestCase):
    LIST = (b"# head\n/usr/bin/busybox\tbusybox-static\t1\tGPL-2.0-only\ts\n"
            b"/usr/share/vtium-demo/licences.tsv\tvtium-demo\tc\tMIT\td\n")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "root.tar")
        small_root(self.src, self.LIST)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def add(self, added, rows):
        out = os.path.join(self.tmp, "out.tar")
        head, old = vm.read_list(self.LIST.decode())
        old.update(rows)
        vm.add_to_root(self.src, out, added, vm.write_list(head, old), 99)
        return out

    def test_the_tree_joins_the_root_in_path_order(self):
        added = {f"usr/lib/modules/{VERSION}/kernel/x.ko.xz": (0o100644, b"m"),
                 vm.MODPROBE: (0o120777, b"../bin/busybox")}
        out = self.add(added, {"/" + p: ("k", "1", "GPL-2.0-only", "s") for p in added})
        with tarfile.open(out) as tar:
            members = tar.getmembers()
        names = [m.name for m in members]
        self.assertEqual(names, sorted(names, key=vm.tar_key))
        self.assertEqual(names, [".", "usr", "usr/bin", "usr/bin/busybox", "usr/lib", "usr/lib/modules",
                                 f"usr/lib/modules/{VERSION}", f"usr/lib/modules/{VERSION}/kernel",
                                 f"usr/lib/modules/{VERSION}/kernel/x.ko.xz", "usr/sbin", vm.MODPROBE,
                                 "usr/share", "usr/share/vtium-demo", vm.LICENCE_LIST, "var"])
        by = {m.name: m for m in members}
        self.assertEqual(by[vm.MODPROBE].linkname, "../bin/busybox")
        self.assertEqual((by["usr/sbin"].mode, by["usr/sbin"].uid, by["usr/sbin"].mtime), (0o755, 0, 99))
        self.assertEqual(by["usr/bin/busybox"].mtime, 77)
        vm.check_list(out)

    def test_the_list_check_fails_on_a_missing_or_extra_row(self):
        out = self.add({"usr/lib/x": (0o100644, b"m")}, {})
        with self.assertRaisesRegex(vm.VmError, "/usr/lib/x has no row"):
            vm.check_list(out)
        out = self.add({}, {"/usr/lib/y": ("k", "1", "GPL-2.0-only", "s")})
        with self.assertRaisesRegex(vm.VmError, "/usr/lib/y has a row but is no file"):
            vm.check_list(out)

    def test_a_path_the_root_has_stops_it(self):
        with self.assertRaisesRegex(vm.VmError, "already has /usr/bin/busybox"):
            self.add({"usr/bin/busybox": (0o100644, b"x")}, {})


class LicencesTest(unittest.TestCase):
    PARTS = {name: (name, "1", "L", "S") for name in ("kernel", "syslinux", "busybox", "demo")}

    def test_each_added_file_has_its_component(self):
        cases = {f"usr/lib/modules/{VERSION}/kernel/a.ko.xz": "kernel",
                 f"usr/lib/modules/{VERSION}/modules.builtin": "kernel",
                 f"usr/lib/modules/{VERSION}/modules.dep": "demo",
                 f"lib/modules/{VERSION}/modules.alias": "demo",
                 vm.MODPROBE: "busybox", "sbin/modprobe": "busybox", "bin/sh": "busybox",
                 "init": "demo", "etc/modules": "demo", "vmlinuz": "kernel", "ldlinux.sys": "syslinux",
                 "ldlinux.c32": "syslinux", "(MBR)": "syslinux", "syslinux.cfg": "demo", "licences.tsv": "demo"}
        for path, component in cases.items():
            self.assertEqual(vm.component_of(path, VERSION), component, path)
        with self.assertRaisesRegex(vm.VmError, "no component"):
            vm.component_of("usr/lib/other", VERSION)

    def test_the_boot_list_has_a_row_for_each_file(self):
        tree = {"kernel/x.ko.xz": b"m", "modules.dep": b""}
        initrd = vm.xz(vm.initramfs(b"init", b"bb", tree, VERSION, ("x",), 5))
        rows = vm.boot_rows({"vmlinuz": b"k", "initrd.img": initrd, "syslinux.cfg": b"c"}, VERSION, self.PARTS)
        self.assertEqual(rows["(MBR)"][0], "syslinux")
        self.assertEqual(rows["/vmlinuz"][0], "kernel")
        self.assertEqual(rows["/licences.tsv"][0], "demo")
        self.assertEqual(rows["/initrd.img/bin/busybox"][0], "busybox")
        self.assertEqual(rows["/initrd.img/init"][0], "demo")
        self.assertEqual(rows[f"/initrd.img/lib/modules/{VERSION}/kernel/x.ko.xz"][0], "kernel")
        self.assertEqual(rows[f"/initrd.img/lib/modules/{VERSION}/modules.dep"][0], "demo")
        self.assertNotIn("/initrd.img", rows)
        self.assertNotIn("/initrd.img/dev/console", rows)
        files = {"(MBR)", "/vmlinuz", "/syslinux.cfg", "/licences.tsv", "/ldlinux.sys", "/ldlinux.c32"}
        members = {"/initrd.img/" + n for n, (mode, _, _) in vm.read_archive(lzma.decompress(initrd)).items()
                   if not stat.S_ISDIR(mode) and not stat.S_ISCHR(mode)}
        self.assertEqual(set(rows), files | members)


class DiskTest(unittest.TestCase):
    def test_the_mbr(self):
        sector = vm.mbr(b"\xeb\x63" + b"\x90" * 438, [(True, vm.FAT16_LBA, vm.BOOT_START, vm.BOOT_SECTORS),
                                                    (False, vm.LINUX, vm.ROOT_START, vm.ROOT_SECTORS)])
        self.assertEqual(len(sector), 512)
        self.assertEqual(sector[:2], b"\xeb\x63")
        self.assertEqual(sector[510:], b"\x55\xaa")
        self.assertEqual(struct.unpack_from("<I", sector, 440)[0], vm.SIGNATURE)
        first = sector[446:462]
        self.assertEqual((first[0], first[4]), (0x80, 0x0E))
        self.assertEqual(struct.unpack_from("<II", first, 8), (2048, 64 * 2048))
        self.assertEqual(first[1:4], bytes([32, 33, 0]))
        second = sector[462:478]
        self.assertEqual((second[0], second[4]), (0, 0x83))
        self.assertEqual(struct.unpack_from("<II", second, 8), (2048 + 64 * 2048, vm.DISK_SECTORS - 2048 - 64 * 2048))
        self.assertEqual(sector[478:510], b"\0" * 32)
        self.assertEqual(vm.DISK_SECTORS * 512, 2 << 30)
        # Past cylinder 1023 a CHS field holds its largest address.
        self.assertEqual(vm.chs(1024 * 255 * 63), bytes([254, 0xFF, 0xFF]))
        with self.assertRaisesRegex(vm.VmError, "more than an MBR's 440"):
            vm.mbr(b"\0" * 441, [])

    def test_syslinux_starts_the_kernel_with_the_roots_uuid(self):
        cfg = vm.SYSLINUX_CFG
        self.assertIn("\tLINUX /vmlinuz\n", cfg)
        self.assertIn("\tINITRD /initrd.img\n", cfg)
        self.assertIn(f"root=UUID={vm.ROOT_UUID} ", cfg)
        self.assertIn("TIMEOUT 0\n", cfg)

    def test_an_old_mkfs_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "mkfs.ext4")
            for version, ok in (("1.47.0", False), ("1.47.1", True), ("1.48.0", True), ("1.46.6", False)):
                with open(fake, "w") as f:
                    f.write(f"#!/bin/sh\necho 'mke2fs {version} (1-Jan-2025)' >&2\n")
                os.chmod(fake, 0o755)
                env = {"PATH": tmp}
                if ok:
                    vm.need_mkfs(env)
                else:
                    with self.assertRaisesRegex(vm.VmError, f"e2fsprogs {version}"):
                        vm.need_mkfs(env)

    @unittest.skipUnless(shutil.which("mformat") and shutil.which("mcopy"), "the boot partition needs mtools")
    def test_the_boot_partition_holds_its_files_and_repeats(self):
        with tempfile.TemporaryDirectory() as tmp:
            # A stand-in for syslinux's installer, which writes its two files.
            installer = os.path.join(tmp, "syslinux")
            with open(installer, "w") as f:
                f.write("#!/bin/sh\nfor n in ldlinux.sys ldlinux.c32; do "
                        "echo $n | mcopy -i \"$2\" - ::$n || exit 1; done\n")
            os.chmod(installer, 0o755)
            images = []
            for run in ("a", "b"):
                work = os.path.join(tmp, run)
                os.makedirs(work)
                env = vm.tool_env(work, 1700000000)
                fat = os.path.join(work, "boot.img")
                vm.boot_partition(fat, {"vmlinuz": b"k", "syslinux.cfg": b"c"}, installer, env)
                with open(fat, "rb") as f:
                    images.append(f.read())
            self.assertEqual(images[0], images[1])
            # The FAT's boot sector: the hidden sectors before it, its fixed
            # serial number and its label.
            self.assertEqual(struct.unpack_from("<I", images[0], 28)[0], vm.BOOT_START)
            self.assertEqual(struct.unpack_from("<I", images[0], 39)[0], int(vm.BOOT_SERIAL, 16))
            self.assertIn(vm.BOOT_LABEL.encode(), images[0][:512])
            with open(installer, "w") as f:
                f.write("#!/bin/sh\necho x | mcopy -i \"$2\" - ::ldlinux.sys\n")
            work = os.path.join(tmp, "c")
            os.makedirs(work)
            with self.assertRaisesRegex(vm.VmError, "boot partition holds"):
                vm.boot_partition(os.path.join(work, "boot.img"), {"vmlinuz": b"k"}, installer,
                                  vm.tool_env(work, 1700000000))


class PinsTest(unittest.TestCase):
    def test_root_tsv_pins_one_kernel_and_syslinux_for_amd64(self):
        pins = rootfs.pins_for(rootfs.read_pins(), "amd64")
        kernel, version = vm.kernel_pin(pins)
        self.assertRegex(version, r"^\d+\.\d+\.\d+\+deb13-amd64$")
        self.assertTrue(kernel.url.endswith("_amd64.deb"), kernel.url)
        self.assertRegex(kernel.source, r"^https://snapshot\.debian\.org/package/linux/[^/]+/$")
        self.assertIn("syslinux", pins)
        self.assertTrue(pins["syslinux"].url.endswith("_amd64.deb"))
        for pin in (kernel, pins["syslinux"]):
            self.assertTrue(pin.licence.startswith("GPL-2.0-"), pin.name)
            self.assertEqual(pin.kind, "deb")
        # The browser's roots take neither.
        arm64 = rootfs.pins_for(rootfs.read_pins(), "arm64")
        self.assertFalse([n for n in arm64 if n.startswith("linux-image-") or n == "syslinux"])

    def test_one_kernel_and_one_alone(self):
        pin = fetch.Pin("deb", "x", "1", "u", "s", "L", "S")
        self.assertEqual(vm.kernel_pin({"linux-image-6.1.0-9-amd64-unsigned": pin, "x": pin})[1], "6.1.0-9-amd64")
        for pins in ({}, {"linux-image-1-unsigned": pin, "linux-image-2-unsigned": pin}):
            with self.assertRaisesRegex(vm.VmError, "the disk needs one"):
                vm.kernel_pin(pins)

    def test_the_drivers_cover_the_hosts(self):
        for name in ("virtio_gpu", "bochs", "vmwgfx", "vboxvideo", "virtio_net", "e1000", "e1000e",
                     "virtio_blk", "ahci", "ext4", "psmouse", "usbhid", "hid_generic", "virtio_input",
                     "evdev", "xhci_pci", "ehci_pci", "ohci_pci", "uhci_hcd"):
            self.assertIn(name, vm.MODULES)
        self.assertEqual(len(set(vm.MODULES)), len(vm.MODULES))
        # The disk drivers and ext4 load before the rest.
        self.assertLess(vm.MODULES.index("ext4"), vm.MODULES.index("virtio_gpu"))

    def test_the_licence_list_is_the_roots(self):
        self.assertEqual(vm.LICENCE_LIST, demo.LICENCE_LIST)


class BootCheckTest(unittest.TestCase):
    def screen(self, *boxes):
        """A black screen of 100x100 pixels with white boxes, each (x, y,
        width, height)."""
        pixels = bytearray(b"\0\0\0" * 100 * 100)
        for x0, y0, w, h in boxes:
            for y in range(y0, y0 + h):
                for x in range(x0, x0 + w):
                    pixels[3 * (y * 100 + x):3 * (y * 100 + x) + 3] = b"\xff\xff\xff"
        return (100, bytes(pixels))

    def test_screens_compare_but_for_the_cursor(self):
        self.assertIsNone(boot_vm.differ(self.screen(), self.screen()))
        self.assertEqual(boot_vm.differ(self.screen(), self.screen((10, 20, 3, 4))), (3, 4))
        width, height = boot_vm.CURSOR
        self.assertTrue(boot_vm.same(self.screen(), self.screen((0, 0, width, height))))
        self.assertFalse(boot_vm.same(self.screen(), self.screen((0, 0, width + 1, height))))
        self.assertFalse(boot_vm.same(self.screen(), self.screen((0, 0, width, height + 1))))
        # A few pixels far apart, such as a line of text against a blank
        # screen with a cursor, are not one cell.
        self.assertFalse(boot_vm.same(self.screen((0, 0, 1, 1)), self.screen((60, 0, 1, 1))))
        self.assertEqual(boot_vm.colors(self.screen((0, 0, 1, 1))), 2)

    def test_the_display_line_is_counted_once_a_display(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "serial.log"), "wb") as f:
                f.write(b"x\nDisplay Virtual-1 with backend [drm2d] text renderer [cpu]\n"
                        b"Display Virtual-1 is 1280x800 and holds 142 columns\n")
            self.assertEqual(boot_vm.displays(tmp), 1)

    def test_qemu_writes_nothing_to_the_disk(self):
        cmd = boot_vm.qemu_command("/d.img", "/out", "tcg")
        self.assertIn("file=/d.img,format=raw,if=virtio,snapshot=on", cmd)
        self.assertEqual(cmd[cmd.index("-accel") + 1], "tcg")


if __name__ == "__main__":
    unittest.main()
