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
    downloads  the OVF gives the machine its CPUs, memory, SATA disk, e1000
               adapter on NAT, display and BIOS, and the VMDK's size, and
               names nothing the builder does not fill; the manifest sums
               each file; the VMDK's content ID is fixed; the OVA is a
               USTAR archive with the OVF first, and the zip holds its
               folder, the scripts with their modes and the .bat with CRLF;
               both are the same bytes twice; the disk's time is its root's
    scripts    run-qemu.sh prints its help, its header, and starts
               nothing unless its first word is start, and exits 2 on
               another word; it gives QEMU the machine and the accelerator
               of each system, the display at 1920x1080 or the size of
               --size, which takes 32x32 to 8192x8192, virgl with --gl,
               and further options; run-qemu.bat, read as text, prints its
               rem block as its help, gives the same machine with WHPX or
               TCG, and takes start and --size as the .sh does; the helps
               and README.txt name the same sizes, the default, the sizes
               for a smaller screen and QEMU's Zoom To Fit, and say that
               Ctrl with the mouse wheel, Ctrl+= and Ctrl+- zoom; no step
               of the Makefile, CI or the tests runs the .bat or an
               emulator of Windows for it
    boot       the boot check compares screens but for the cursor, reads
               the size of each display vtium logs, boots the disk with
               snapshot=on at the scripts' size, the OVA's VMDK as the OVF
               has it after checking the manifest, and the zip with its own
               script, started with start and, with SIZE, --size; its
               blank lines fit the welcome at 1280x720; it turns the wheel
               with Ctrl held at the middle of the screen, and reads the
               console's rows and columns from the serial console
"""

import glob
import io
import lzma
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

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


OVF_NS = {"ovf": "http://schemas.dmtf.org/ovf/envelope/1",
          "rasd": "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_ResourceAllocationSettingData",
          "vssd": "http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/CIM_VirtualSystemSettingData",
          "vmw": "http://www.vmware.com/schema/ovf"}


def ovf_attr(element, name, ns="ovf"):
    return element.get(f"{{{OVF_NS[ns]}}}{name}")


def write(path, data, mode=0o644):
    with open(path, "wb") as f:
        f.write(data)
    os.chmod(path, mode)
    return path


class OvfTest(unittest.TestCase):
    def setUp(self):
        self.root = ET.fromstring(vm.ovf(123456, "vtium-1", "demo-2"))

    def items(self):
        """The hardware's items: {ResourceType: [the item's {name: text}]}."""
        out = {}
        for item in self.root.iterfind(".//ovf:VirtualHardwareSection/ovf:Item", OVF_NS):
            fields = {child.tag.split("}")[1]: child.text for child in item}
            fields["required"] = ovf_attr(item, "required")
            out.setdefault(fields["ResourceType"], []).append(fields)
        return out

    def test_the_disk_is_the_streamoptimized_vmdk(self):
        [ref] = self.root.iterfind("ovf:References/ovf:File", OVF_NS)
        self.assertEqual((ovf_attr(ref, "href"), ovf_attr(ref, "size")), (vm.VMDK, "123456"))
        [disk] = self.root.iterfind("ovf:DiskSection/ovf:Disk", OVF_NS)
        self.assertEqual(ovf_attr(disk, "fileRef"), ovf_attr(ref, "id"))
        self.assertEqual(ovf_attr(disk, "capacity"), str(2 << 30))
        self.assertTrue(ovf_attr(disk, "format").endswith("vmdk.html#streamOptimized"))

    def test_the_machine(self):
        items = self.items()
        [cpu], [memory] = items["3"], items["4"]
        self.assertEqual(cpu["VirtualQuantity"], "4")
        self.assertEqual(vm.CPUS, 4)
        self.assertEqual((memory["VirtualQuantity"], memory["AllocationUnits"]), ("2048", "byte * 2^20"))
        # The disk on a SATA (AHCI) controller, as VMware names it and
        # VirtualBox reads it.
        [sata], [disk] = items["20"], items["17"]
        self.assertEqual(sata["ResourceSubType"], "vmware.sata.ahci")
        self.assertEqual(disk["Parent"], sata["InstanceID"])
        [vdisk] = self.root.iterfind("ovf:DiskSection/ovf:Disk", OVF_NS)
        self.assertEqual(disk["HostResource"], "ovf:/disk/" + ovf_attr(vdisk, "diskId"))
        # An e1000 on the network NAT, which the network section declares.
        [nic] = items["10"]
        self.assertEqual((nic["ResourceSubType"], nic["Connection"]), ("E1000", "NAT"))
        self.assertEqual([ovf_attr(n, "name") for n in self.root.iterfind(".//ovf:Network", OVF_NS)], ["NAT"])
        # The display and the USB controller, which an importer may leave out.
        self.assertEqual([i["required"] for i in items["24"] + items["23"]], ["false", "false"])
        [config] = self.root.iterfind(".//ovf:VirtualHardwareSection/vmw:Config", OVF_NS)
        self.assertEqual((ovf_attr(config, "key", "vmw"), ovf_attr(config, "value", "vmw")), ("firmware", "bios"))
        ids = [i["InstanceID"] for kind in items.values() for i in kind]
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_versions_and_the_operating_system(self):
        [version] = self.root.iterfind(".//ovf:ProductSection/ovf:Version", OVF_NS)
        self.assertEqual(version.text, "vtium-1")
        [full] = self.root.iterfind(".//ovf:ProductSection/ovf:FullVersion", OVF_NS)
        self.assertIn("demo-2", full.text)
        # CIM's operating system 96 is Debian 64-bit.
        [os_section] = self.root.iterfind(".//ovf:OperatingSystemSection", OVF_NS)
        self.assertEqual(ovf_attr(os_section, "id"), "96")

    def test_a_field_the_builder_does_not_fill_stops_it(self):
        self.assertEqual(vm.fill("a @X@ b", {"X": 1}), "a 1 b")
        with self.assertRaisesRegex(vm.VmError, "names @Y@"):
            vm.fill("@X@ @Y@", {"X": 1})
        self.assertNotRegex(vm.ovf(1, "v", "d"), r"@[A-Z_]+@")


def sparse_vmdk(path, descriptor):
    """A file with a sparse VMDK's header and descriptor at sector 1."""
    head = bytearray(512)
    head[:4] = b"KDMV"
    struct.pack_into("<QQ", head, 28, 1, 2)
    write(path, bytes(head) + descriptor.ljust(1024, b"\0") + b"grain")


class DownloadsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_the_manifest_sums_each_file(self):
        a = write(os.path.join(self.tmp, "a"), b"abc")
        self.assertEqual(vm.manifest({"x.ovf": a}),
                         "SHA256(x.ovf)= ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad\n")

    def test_the_vmdk_content_id_is_fixed(self):
        # qemu-img writes the random ID with no leading zeros, so it may be
        # shorter than eight digits.
        out = []
        for cid in (b"1a2b3c4d", b"abc12"):
            path = os.path.join(self.tmp, cid.decode() + ".vmdk")
            sparse_vmdk(path, b"# Disk DescriptorFile\nversion=1\nCID=" + cid + b"\nparentCID=ffffffff\n")
            vm.fix_cid(path)
            with open(path, "rb") as f:
                out.append(f.read())
        self.assertEqual(out[0], out[1])
        self.assertIn(b"\nCID=76746d64\nparentCID=ffffffff\n\0", out[0])
        self.assertEqual(len(out[0]), 512 + 1024 + 5)
        self.assertTrue(out[0].endswith(b"grain"))
        path = os.path.join(self.tmp, "d.vmdk")
        sparse_vmdk(path, b"version=1\nparentCID=ffffffff\n")
        with self.assertRaisesRegex(vm.VmError, "0 content IDs"):
            vm.fix_cid(path)
        # The end of an earlier, longer text after the descriptor's zero
        # byte, as qemu-img leaves it, becomes zeros.
        sparse_vmdk(path, b"version=1\nCID=abc12\n\0\n")
        vm.fix_cid(path)
        with open(path, "rb") as f:
            self.assertEqual(f.read()[512:1536], b"version=1\nCID=76746d64\n".ljust(1024, b"\0"))
        sparse_vmdk(path, b"#" * 1016 + b"\nCID=1\n")
        with self.assertRaisesRegex(vm.VmError, "no room"):
            vm.fix_cid(path)
        write(path, b"\0" * 512)
        with self.assertRaisesRegex(vm.VmError, "not a sparse VMDK"):
            vm.fix_cid(path)

    @unittest.skipUnless(shutil.which("qemu-img"), "needs qemu-img")
    def test_qemu_img_gives_the_same_vmdk_twice(self):
        raw = write(os.path.join(self.tmp, "d.img"), b"vtium" * 300000)
        out = []
        # Sixteen runs, so that at least one random ID of fewer than eight
        # digits turns up with a chance of 64%.
        for name in "abcdefghijklmnop":
            os.makedirs(os.path.join(self.tmp, name))
            vmdk = os.path.join(self.tmp, name, vm.VMDK)
            subprocess.run(["qemu-img", "convert", "-f", "raw", "-O", "vmdk", "-o", "subformat=streamOptimized",
                            raw, vmdk], check=True, capture_output=True)
            vm.fix_cid(vmdk)
            with open(vmdk, "rb") as f:
                out.append(f.read())
        self.assertEqual(len(set(out)), 1)

    def test_the_ova(self):
        files = [(vm.OVF, write(os.path.join(self.tmp, "o"), b"<Envelope/>")),
                 (vm.MANIFEST, write(os.path.join(self.tmp, "m"), b"SHA256")),
                 (vm.VMDK, write(os.path.join(self.tmp, "v"), b"KDMV" * 1000, 0o600))]
        ova = os.path.join(self.tmp, "x.ova")
        vm.pack_ova(ova, files, 1700000000)
        with open(ova, "rb") as f:
            data = f.read()
        # Each header is USTAR's, which VMware reads, with no GNU or pax
        # header before it.
        self.assertEqual(data[257:265], b"ustar\x0000")
        with tarfile.open(ova) as tar:
            members = tar.getmembers()
            self.assertEqual([m.name for m in members], [vm.OVF, vm.MANIFEST, vm.VMDK])
            for m in members:
                self.assertEqual((m.mode, m.uid, m.gid, m.mtime, m.type), (0o644, 0, 0, 1700000000, tarfile.REGTYPE))
            self.assertEqual(tar.extractfile(vm.VMDK).read(), b"KDMV" * 1000)
        again = os.path.join(self.tmp, "y.ova")
        vm.pack_ova(again, files, 1700000000)
        with open(again, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_the_zip(self):
        members = [(vm.QCOW2, write(os.path.join(self.tmp, "q"), b"QFI\xfb" + b"\0" * 5000), 0o644),
                   ("run-qemu.sh", write(os.path.join(self.tmp, "s"), b"#!/bin/sh\n"), 0o755),
                   ("README.txt", write(os.path.join(self.tmp, "r"), b"text\n" * 100), 0o644)]
        zips = []
        for name in ("a.zip", "b.zip"):
            zips.append(os.path.join(self.tmp, name))
            vm.pack_zip(zips[-1], vm.BASE, members, 1700000000)
        with open(zips[0], "rb") as a, open(zips[1], "rb") as b:
            self.assertEqual(a.read(), b.read())
        with zipfile.ZipFile(zips[0]) as z:
            infos = z.infolist()
            self.assertEqual([i.filename for i in infos],
                             [vm.BASE + "/", f"{vm.BASE}/{vm.QCOW2}", f"{vm.BASE}/run-qemu.sh", f"{vm.BASE}/README.txt"])
            by = {i.filename.split("/")[-1]: i for i in infos}
            self.assertTrue(by[""].is_dir())
            self.assertEqual(by["run-qemu.sh"].external_attr >> 16, stat.S_IFREG | 0o755)
            self.assertEqual(by["README.txt"].external_attr >> 16, stat.S_IFREG | 0o644)
            self.assertEqual(by[vm.QCOW2].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(by["README.txt"].compress_type, zipfile.ZIP_DEFLATED)
            self.assertEqual({i.date_time for i in infos}, {(2023, 11, 14, 22, 13, 20)})
            self.assertEqual({i.create_system for i in infos}, {3})
            self.assertEqual(z.read(f"{vm.BASE}/README.txt"), b"text\n" * 100)

    def test_the_bat_has_windows_line_ends(self):
        bat = vm.script("run-qemu.bat")
        self.assertEqual(bat.count(b"\n"), bat.count(b"\r\n"))
        self.assertGreater(bat.count(b"\r\n"), 10)
        self.assertNotIn(b"\r", vm.script("run-qemu.sh"))
        self.assertEqual(set(vm.SCRIPT_FILES), set(os.listdir(vm.SCRIPTS)))

    def test_the_disk_time_is_its_roots(self):
        disk = os.path.join(self.tmp, "d.img")
        with open(disk, "wb") as f:
            f.truncate(vm.SUPERBLOCK + 1024)
        with self.assertRaisesRegex(vm.VmError, "no ext4 root"):
            vm.disk_time(disk)
        with open(disk, "r+b") as f:
            f.seek(vm.SUPERBLOCK + 0x38)
            f.write(struct.pack("<H", 0xEF53))
            f.seek(vm.SUPERBLOCK + 0x108)
            f.write(struct.pack("<I", 1796245432))
        self.assertEqual(vm.disk_time(disk), 1796245432)

    def test_each_version_comes_from_the_list(self):
        rows = {"/a": ("vtium", "abc", "MIT", "s"), "/b": ("vtium", "abc", "MIT", "s"),
                "/c": ("other", "1", "MIT", "s")}
        self.assertEqual(vm.component_version(rows, "vtium"), "abc")
        rows["/d"] = ("vtium", "def", "MIT", "s")
        with self.assertRaisesRegex(vm.VmError, "2 versions"):
            vm.component_version(rows, "vtium")


SIZES = ["1024x768", "1280x720", "1366x768", "1920x1080", "2560x1440"]


def header(path, mark):
    """The comment block at the top of path, after its first line, each line
    without mark and the one space after it: the help the script prints."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()[1:]
    out = []
    for line in lines:
        if line != mark and not line.startswith(mark + " "):
            break
        out.append(line[len(mark) + 1:])
    return out


class ScriptsTest(unittest.TestCase):
    """run-qemu.sh, run with a stand-in QEMU that prints its arguments and
    records that it ran, and, for macOS, a stand-in uname."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        # A folder with a comma, which QEMU's options read as two.
        self.folder = os.path.join(self.tmp, "my,vm")
        os.makedirs(self.folder)
        shutil.copy(os.path.join(vm.SCRIPTS, "run-qemu.sh"), self.folder)
        self.ran = os.path.join(self.tmp, "ran")
        self.qemu = write(os.path.join(self.tmp, "qemu"),
                          f'#!/bin/sh\n: > "{self.ran}"\nprintf "%s\\n" "$@"\n'.encode(), 0o755)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_script(self, *args, system=None):
        """The script's exit status, output and errors."""
        env = {"PATH": os.environ["PATH"], "QEMU": self.qemu}
        if system:
            write(os.path.join(self.bin, "uname"),
                  f'#!/bin/sh\ncase $1 in -s) echo {system[0]} ;; -m) echo {system[1]} ;; esac\n'.encode(), 0o755)
            env["PATH"] = self.bin + os.pathsep + env["PATH"]
        done = subprocess.run(["sh", os.path.join(self.folder, "run-qemu.sh"), *args], env=env,
                              capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr

    def start(self, *args, system=None):
        """QEMU's arguments from ./run-qemu.sh start args."""
        status, out, err = self.run_script("start", *args, system=system)
        self.assertEqual(status, 0, err)
        self.assertTrue(os.path.exists(self.ran))
        return out.splitlines()

    def option(self, args, name):
        return [args[n + 1] for n, a in enumerate(args) if a == name]

    def test_the_machine(self):
        args = self.start()
        self.assertEqual(self.option(args, "-machine"), ["q35"])
        self.assertEqual(self.option(args, "-smp"), [str(vm.CPUS)])
        self.assertEqual(self.option(args, "-m"), [str(vm.MEMORY_MIB)])
        self.assertEqual(self.option(args, "-drive"),
                         [f"file={self.tmp}/my,,vm/{vm.QCOW2},format=qcow2,if=virtio"])
        # 1920x1080 without --size.
        # No USB tablet: vtium never sees one, which comes after it starts,
        # and q35's VMware mouse carries the pointer.
        self.assertEqual(self.option(args, "-device"), ["virtio-vga,xres=1920,yres=1080", "virtio-net-pci,netdev=net"])
        self.assertEqual(self.option(args, "-machine"), ["q35"])
        self.assertEqual(self.option(args, "-netdev"), ["user,id=net"])
        kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
        self.assertEqual(self.option(args, "-accel"), ["kvm" if kvm else "tcg"])
        self.assertEqual(self.option(args, "-cpu"), ["host" if kvm else "qemu64"])

    def test_the_accelerator_of_each_system(self):
        for system, accel, cpu in ((("Darwin", "x86_64"), "hvf", "host"), (("Darwin", "arm64"), "tcg", "qemu64"),
                                   (("FreeBSD", "amd64"), "tcg", "qemu64")):
            args = self.start(system=system)
            self.assertEqual((self.option(args, "-accel"), self.option(args, "-cpu")), ([accel], [cpu]), system)

    def test_gl_and_further_options(self):
        args = self.start("--gl", "-m", "4096")
        self.assertEqual(self.option(args, "-device")[0], "virtio-vga-gl,xres=1920,yres=1080")
        self.assertEqual(self.option(args, "-display"), ["gtk,gl=on"])
        # The options given last, which QEMU takes over the script's.
        self.assertEqual(args[-2:], ["-m", "4096"])
        self.assertEqual(self.start("-snapshot")[-1], "-snapshot")

    def test_no_arguments_print_the_help_and_start_nothing(self):
        help_text = header(os.path.join(vm.SCRIPTS, "run-qemu.sh"), "#")
        self.assertGreater(len(help_text), 20)
        self.assertIn("  ./run-qemu.sh start [--size WIDTHxHEIGHT] [--gl] [QEMU option...]", help_text)
        for args in ((), ("-h",), ("--help",)):
            self.assertEqual(self.run_script(*args), (0, "\n".join(help_text) + "\n", ""), args)
            self.assertFalse(os.path.exists(self.ran), args)

    def test_an_unknown_word_prints_the_help_and_exits_2(self):
        help_text = header(os.path.join(vm.SCRIPTS, "run-qemu.sh"), "#")
        for word in ("run", "--gl", "-snapshot", "START", ""):
            status, out, err = self.run_script(word, "-m", "4096")
            self.assertEqual((status, out), (2, ""), word)
            lines = err.splitlines()
            self.assertEqual(lines[:-1], help_text, word)
            self.assertEqual(lines[-1], f"run-qemu.sh: {word!r} is not known; "
                             "./run-qemu.sh start starts the machine", word)
            self.assertFalse(os.path.exists(self.ran), word)

    def test_the_size(self):
        args = self.start("--size", "1280x720")
        self.assertEqual(self.option(args, "-device")[0], "virtio-vga,xres=1280,yres=720")
        self.assertEqual(self.option(self.start("--size=1920x1080"), "-device")[0],
                         "virtio-vga,xres=1920,yres=1080")
        # With --gl, in either order, and with QEMU's options after them.
        for args in (("--gl", "--size", "2560x1440", "-m", "4096"), ("--size", "2560x1440", "--gl", "-m", "4096")):
            got = self.start(*args)
            self.assertEqual(self.option(got, "-device")[0], "virtio-vga-gl,xres=2560,yres=1440", args)
            self.assertEqual(got[-2:], ["-m", "4096"], args)
        for size in SIZES + ["32x32", "8192x8192", "1000x600"]:
            w, h = size.split("x")
            self.assertEqual(self.option(self.start("--size", size), "-device")[0],
                             f"virtio-vga,xres={w},yres={h}", size)

    def test_a_size_out_of_range_starts_nothing(self):
        for size in ("1280", "1280x", "x720", "0x720", "01280x720", "1280x720x1", "31x720", "1280x31",
                     "8193x720", "1280x8193", "99999999999999999999x720", "1280X720", "big", ""):
            status, out, err = self.run_script("start", "--size", size)
            self.assertEqual((status, out), (2, ""), size)
            self.assertEqual(err, f"run-qemu.sh: --size takes WIDTHxHEIGHT from 32x32 to 8192x8192, "
                             f"such as 1280x720, not {size!r}\n", size)
            self.assertFalse(os.path.exists(self.ran), size)
        status, _, err = self.run_script("start", "--size")
        self.assertEqual(status, 2)
        self.assertIn("--size takes WIDTHxHEIGHT", err)
        self.assertFalse(os.path.exists(self.ran))

    def texts(self):
        """The .sh's help, the .bat's help and README.txt, each as one
        text with its lines joined by spaces."""
        with open(os.path.join(vm.SCRIPTS, "README.txt"), encoding="utf-8") as f:
            readme = f.read().splitlines()
        return [" ".join(" ".join(lines).split()) for lines in (
            header(os.path.join(vm.SCRIPTS, "run-qemu.sh"), "#"),
            header(os.path.join(vm.SCRIPTS, "run-qemu.bat"), "rem"), readme)]

    def test_the_help_names_the_sizes(self):
        sh, bat, readme = self.texts()
        for text in (sh, bat, readme):
            for size in SIZES:
                self.assertIn(size, text)
            self.assertIn("32x32 to 8192x8192", text)
            self.assertNotIn("1280x800", text)
            # A smaller screen gives a smaller size, or QEMU scales its
            # window with Zoom To Fit, which is off by default.
            self.assertIn("Zoom To Fit, in the View menu of QEMU's window" if text is readme else
                          "Zoom To Fit in the View menu of QEMU's window", text)
        for text in (sh, bat):
            self.assertIn("Without it the screen is 1920x1080.", text)
            self.assertIn("QEMU's window is as large as the machine's screen, so where this computer's screen is "
                          "smaller, give a smaller size, such as --size 1366x768 or --size 1280x720,", text)
        self.assertIn("The machine's screen is 1920x1080, and QEMU's window is as large. Where your screen is "
                      "smaller, --size after start sets a smaller size", readme)
        self.assertIn("./run-qemu.sh start --size 1366x768", readme)
        self.assertIn("passwordless sudo", readme)
        self.assertIn("./run-qemu.sh start", readme)
        self.assertIn("run-qemu.bat start", readme)

    def test_the_help_says_how_to_zoom(self):
        for text in self.texts():
            self.assertIn("Ctrl with the mouse wheel makes the text larger or smaller, and so do vtium's keys "
                          "Ctrl+= and Ctrl+-.", text)


class BatTest(unittest.TestCase):
    """run-qemu.bat, read as text: Windows' command interpreter does not run
    here."""

    def setUp(self):
        path = os.path.join(vm.SCRIPTS, "run-qemu.bat")
        self.help = header(path, "rem")
        with open(path, encoding="utf-8") as f:
            self.lines = f.read().splitlines()

    def option(self, args, name):
        return [args[n + 1] for n, a in enumerate(args) if a == name]

    def line(self, start):
        [line] = [line for line in self.lines if line.startswith(start)]
        return line

    def test_the_bat_gives_the_same_machine(self):
        args = self.line('"%QEMU%"').split()
        self.assertEqual(self.option(args, "-machine"), ["q35"])
        self.assertEqual(self.option(args, "-smp"), [str(vm.CPUS)])
        self.assertEqual(self.option(args, "-m"), [str(vm.MEMORY_MIB)])
        self.assertEqual(self.option(args, "-accel"), ["whpx,kernel-irqchip=off", "tcg"])
        self.assertEqual(self.option(args, "-drive"),
                         [f'"file=%HERE%{vm.QCOW2},format=qcow2,if=virtio"'])
        self.assertEqual(self.option(args, "-device"),
                         ['"%VGA%"', "virtio-net-pci,netdev=net"])
        # The arguments after start and the size, which QEMU takes over the
        # file's.
        self.assertEqual(args[-1], "%ARGS%")

    def test_the_help_is_the_rem_block(self):
        self.assertEqual(self.lines[0], "@echo off")
        self.assertGreater(len(self.help), 20)
        self.assertEqual(self.lines[1:1 + len(self.help)], ["rem " + h if h else "rem" for h in self.help])
        # The lines the help printer reads, as for /f reads them: from the
        # second line, skipping empty lines, to the first that is not rem.
        printed = []
        for line in (line for line in self.lines[1:] if line):
            if line[:3].lower() != "rem":
                break
            printed.append(line[4:])
        self.assertEqual(printed, self.help)
        self.assertIn("  run-qemu.bat start [--size WIDTHxHEIGHT] [QEMU option...]", self.help)
        # The help printer reads the file from its second line, and stops at
        # the first line that is not rem.
        self.assertIn('for /f "usebackq skip=1 delims=" %%l in ("%~f0") do (', self.lines)
        self.assertIn('\tif /i not "!LINE:~0,3!"=="rem" (endlocal & goto :eof)', self.lines)
        self.assertIn("\techo(!LINE:~4!", self.lines)
        # No % or ! in the help, which the interpreter would expand.
        self.assertFalse([h for h in self.help if "%" in h or "!" in h or "^" in h])

    def test_only_start_starts_it(self):
        lines = self.lines
        at = lines.index(":main")
        # No arguments and -h, --help or /? print the help and exit 0; start
        # starts; any other first word prints the help, says the word is not
        # known and exits 2.
        self.assertEqual(lines[at + 1:at + 7], [
            'if "%~1"=="" goto help',
            'if "%~1"=="-h" goto help',
            'if "%~1"=="--help" goto help',
            'if "%~1"=="/?" goto help',
            'if "%~1"=="start" goto start',
            ">&2 call :usage",
        ])
        unknown = lines.index(">&2 echo run-qemu.bat: '%~1' is not known; run-qemu.bat start starts the machine")
        self.assertEqual(lines[unknown + 1:unknown + 3], ["call :pause", "exit /b 2"])
        helps = lines.index(":help")
        self.assertEqual(lines[helps + 1:helps + 4], ["call :usage", "call :pause", "exit /b 0"])

    def test_the_size(self):
        lines = self.lines
        # 1920x1080 without --size, as the .sh gives.
        self.assertIn('set "VGA=virtio-vga,xres=1920,yres=1080"', lines)
        self.assertNotIn('set "VGA=virtio-vga"', lines)
        self.assertIn('set "VGA=virtio-vga,xres=%XRES%,yres=%YRES%"', lines)
        self.assertIn('if not "%~2"=="--size" goto run', lines)
        # Each side is digits alone, with no leading zero, and the two sides
        # make the size again; checked by the interpreter alone, since
        # findstr /r is not in every findstr.
        self.assertIn('if not "%XRES%x%YRES%"=="%SIZE%" goto badsize', lines)
        self.assertIn('for /f "delims=0123456789" %%c in ("%XRES%%YRES%") do goto badsize', lines)
        self.assertFalse([line for line in lines if "findstr" in line and not line.startswith("rem ")])
        for var in ("XRES", "YRES"):
            self.assertIn(f'if "%{var}:~0,1%"=="0" goto badsize', lines)
            self.assertIn(f'if not "%{var}:~4%"=="" goto badsize', lines)
            self.assertIn(f"if %{var}% LSS 32 goto badsize", lines)
            self.assertIn(f"if %{var}% GTR 8192 goto badsize", lines)
        self.assertIn(">&2 echo run-qemu.bat: --size takes WIDTHxHEIGHT from 32x32 to 8192x8192, "
                      "such as 1280x720, not '%SIZE%'", lines)


class NoBatRunTest(unittest.TestCase):
    """run-qemu.bat is tested by its text alone (decision 255): no target of
    the Makefile, step of a workflow or test runs it, or runs an emulator of
    Windows for it."""

    # The emulator, and Windows' command interpreter run with /c or by its
    # .exe name, each written so that this file does not hold it.
    # A subprocess given the .bat, too.
    RUNS = re.compile(r"\bwin[e]\b|\bcm[d](\.exe)?\s+/[ck]\b|\bcm[d]\.exe\b"
                      r"|subprocess\.\w+\(.*run-qemu\.ba[t]", re.I)

    def files(self):
        top = os.path.join(HERE, "..")
        return [os.path.join(top, "Makefile")] + sorted(
            glob.glob(os.path.join(top, ".github", "workflows", "*.yml")) +
            glob.glob(os.path.join(top, "tests", "*.py")) + glob.glob(os.path.join(top, "tests", "check")))

    def test_nothing_runs_the_bat(self):
        self.assertGreater(len(self.files()), 10)
        for path in self.files():
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    self.assertIsNone(self.RUNS.search(line), f"{path}:{n}: {line.strip()}")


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
                f.write("x\nDisplay Virtual-1 with backend [drm2d] text renderer [cpu], cell size 9x20\n"
                        "Display Virtual-1 is 1280\u00d7800 and holds 142 columns of 9 pixels, "
                        "so 2 pixel columns are left over.\n".encode())
            self.assertEqual(boot_vm.displays(tmp), 1)
            self.assertEqual(boot_vm.display_sizes(tmp), ["1280x800"])
            # The screen and each logged size must be the size asked for.
            screen = (1280, b"\0" * 3 * 1280 * 800)
            self.assertEqual(boot_vm.check_size(tmp, screen, "1280x800"), ["1280x800"])
            with self.assertRaisesRegex(boot_vm.BootError, r"QEMU's screen is 1280x800, not 1280x720"):
                boot_vm.check_size(tmp, screen, "1280x720")
            with self.assertRaisesRegex(boot_vm.BootError, r"logs its display as \['1280x800'\], not 1280x720"):
                boot_vm.check_size(tmp, (1280, b"\0" * 3 * 1280 * 720), "1280x720")

    def test_qemu_writes_nothing_to_the_disk(self):
        cmd = boot_vm.qemu_command("/d.img", "/out", "tcg")
        self.assertIn("file=/d.img,format=raw,if=virtio,snapshot=on", cmd)
        self.assertEqual(cmd[cmd.index("-accel") + 1], "tcg")
        # The disk's screen is the scripts' size, or the size given; the
        # OVA's is QEMU's own, as the OVF names none.
        self.assertIn("virtio-vga,xres=1920,yres=1080", cmd)
        self.assertIn("virtio-vga,xres=1366,yres=768", boot_vm.qemu_command("/d.img", "/out", "tcg", "1366x768"))
        cmd = boot_vm.ova_command("/d.vmdk", "/out", "kvm")
        self.assertIn("file=/d.vmdk,format=vmdk,if=ide,snapshot=on", cmd)
        self.assertIn("e1000,netdev=net", cmd)
        self.assertIn("virtio-vga", cmd)
        cmd = boot_vm.zip_command("/z/run-qemu.sh", "/out")
        self.assertEqual(cmd[:4], ["sh", "/z/run-qemu.sh", "start", "-snapshot"])
        self.assertIn("unix:/out/qmp.sock,server=on,wait=off", cmd)
        cmd = boot_vm.zip_command("/z/run-qemu.sh", "/out", "1280x720")
        self.assertEqual(cmd[:6], ["sh", "/z/run-qemu.sh", "start", "--size", "1280x720", "-snapshot"])

    def test_the_check_boots_the_downloads_machine(self):
        self.assertEqual((boot_vm.CPUS, boot_vm.MEMORY_MIB), (vm.CPUS, vm.MEMORY_MIB))
        cmd = boot_vm.qemu_command("/d.img", "/out", "kvm")
        self.assertEqual((cmd[cmd.index("-smp") + 1], cmd[cmd.index("-m") + 1]), ("4", "2048"))
        # The display run-qemu.sh gives without --size.
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(os.path.join(vm.SCRIPTS, "run-qemu.sh"), tmp)
            qemu = write(os.path.join(tmp, "qemu"), b'#!/bin/sh\nprintf "%s\\n" "$@"\n', 0o755)
            args = subprocess.run(["sh", os.path.join(tmp, "run-qemu.sh"), "start"], env={**os.environ, "QEMU": qemu},
                                  capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(args[args.index("-device") + 1], cmd[cmd.index("-device") + 1])

    def test_the_blank_lines_fit_the_welcome_at_1280x720(self):
        # Two rows of the VM look's 18-pixel cells, which the 40 rows of
        # 1280x720 leave below the welcome's 37 with its prompt.
        self.assertEqual(boot_vm.BLANK, 2 * 18)
        self.assertLessEqual(37 * 18 + boot_vm.BLANK, 720)

    def test_ctrl_and_the_wheel_at_the_middle_of_the_screen(self):
        move, press, down, up, release = boot_vm.zoom_events("wheel-up")
        self.assertEqual(move, [{"type": "abs", "data": {"axis": "x", "value": 16384}},
                                {"type": "abs", "data": {"axis": "y", "value": 16384}}])
        # Ctrl is pressed before the wheel's step and let go after it, and
        # the wheel's button goes down and up, each in a batch of its own.
        self.assertEqual([[(e["type"], e["data"]["down"]) for e in batch] for batch in (press, down, up, release)],
                         [[("key", True)], [("btn", True)], [("btn", False)], [("key", False)]])
        self.assertEqual({e["data"]["key"]["data"] for e in press + release}, {"ctrl"})
        self.assertEqual({e["data"]["button"] for e in down + up}, {"wheel-up"})
        self.assertEqual({e["data"]["button"] for e in boot_vm.zoom_events("wheel-down")[2]}, {"wheel-down"})
        # GRID types with the keys the check knows.
        self.assertTrue(boot_vm.keys_for(boot_vm.GRID))

    def test_review_shows_cjk_then_emoji_on_both_kinds_of_guest(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotIn("\n", boot_vm.REVIEW)
            # Run the line the check types, with a stand-in for each guest's walk.
            command = ('clear() { :; }; vtium-review() { echo "$ACCEPT_NOPROMPT $*"; }; '
                       + boot_vm.REVIEW.replace("/usr/share/vtium-demo/review", tmp)
                       .replace("/usr/lib/vtium-demo", tmp))

            def walk():
                return subprocess.run(["bash", "-c", command], input="  ", capture_output=True,
                                      text=True, check=True).stdout.splitlines()

            self.assertEqual(walk(), ["1 50-cjk 70-emoji"])
            write(os.path.join(tmp, "card.map"), b"")
            write(os.path.join(tmp, "specimens"),
                  b'#!/bin/sh\nif [ "$1" = screens ]; then printf "8\\temoji/emoji\\n4\\ttext/cjk\\n"; '
                  b'else echo "$@"; fi\n', 0o755)
            self.assertEqual(walk(), ["screen 80 20 4 0", "screen 80 20 8 0"])

    def test_a_screen_dump_loses_the_end_of_each_row(self):
        # Two rows of 2 pixels, 6 bytes, which QEMU writes 8 bytes apart, as
        # it writes a screen 1366 pixels wide 4100 bytes apart; the pixels
        # start with a byte that is whitespace.
        rows = [b"\n\x01\x02\x03\x04\x05", b"\x06\x07\x08\x09\x0a\x0b"]
        self.assertEqual(boot_vm.ppm(b"P6\n2 2\n255\n" + b"".join(r + b"\xee\xee" for r in rows), "x"),
                         (2, b"".join(rows)))
        self.assertEqual(boot_vm.ppm(b"P6\n2 2\n255\n" + b"".join(rows), "x"), (2, b"".join(rows)))
        for bad in (b"P6\n2 2\n255\n" + b"".join(rows)[:-1], b"P5\n2 2\n255\n" + b"".join(rows),
                    b"P6\n2 2\n65535\n" + b"".join(rows) * 2):
            with self.assertRaises(boot_vm.BootError):
                boot_vm.ppm(bad, "x")

    def test_the_grids_come_from_the_serial_console(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "serial.log"), "wb") as f:
                f.write(b"grid 60 240\r\nnoise grid 1 2\r\ngrid 54 213\r\ngrid 60 240\n")
            self.assertEqual(boot_vm.grids(tmp), [(60, 240), (54, 213), (60, 240)])

    def test_the_ova_disk_is_checked_against_the_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            ovf = write(os.path.join(tmp, "o"), b"<Envelope/>")
            vmdk = write(os.path.join(tmp, "v"), b"KDMV")
            mf = write(os.path.join(tmp, "m"), vm.manifest({vm.OVF: ovf, vm.VMDK: vmdk}).encode())
            ova = os.path.join(tmp, "x.ova")
            vm.pack_ova(ova, [(vm.OVF, ovf), (vm.MANIFEST, mf), (vm.VMDK, vmdk)], 1)
            self.assertEqual(boot_vm.ova_disk(ova, os.path.join(tmp, "out")),
                             os.path.join(tmp, "out", "ova", vm.VMDK))
            write(vmdk, b"KDMW")
            vm.pack_ova(ova, [(vm.OVF, ovf), (vm.MANIFEST, mf), (vm.VMDK, vmdk)], 1)
            with self.assertRaisesRegex(boot_vm.BootError, "SHA-256 is not the manifest's"):
                boot_vm.ova_disk(ova, os.path.join(tmp, "out"))

    def test_the_zip_unpacks_with_its_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            members = [("run-qemu.sh", write(os.path.join(tmp, "s"), b"#!/bin/sh\n"), 0o755),
                       ("README.txt", write(os.path.join(tmp, "r"), b"x"), 0o644)]
            qemu_zip = os.path.join(tmp, "x.zip")
            vm.pack_zip(qemu_zip, vm.BASE, members, 1700000000)
            script = boot_vm.zip_script(qemu_zip, os.path.join(tmp, "out"))
            self.assertEqual(script, os.path.join(tmp, "out", "zip", vm.BASE, "run-qemu.sh"))
            self.assertEqual(stat.S_IMODE(os.stat(script).st_mode), 0o755)

if __name__ == "__main__":
    unittest.main()
