"""The downloadable virtual machine's disk: Debian 13's generic kernel for
amd64, a busybox initramfs and the VM flavour's root on one raw disk that a
PC with BIOS boots (ADR-1511 D5's note of 2026-12-02).

make vm builds the VM flavour's root, vtium-demo-vm-x86_64.tar
(build/flavours.py), and this script writes the disk from it,
vtium-demo-vm-x86_64.img, 2 GiB and sparse:

- The first sector holds syslinux's mbr.bin and a partition table of two
  partitions.
- The first partition, from 1 MiB, is a FAT file system of 64 MiB, the boot
  partition. syslinux boots from it: ldlinux.sys and ldlinux.c32, the
  settings syslinux.cfg, the kernel vmlinuz, the initramfs initrd.img, and
  licences.tsv, the licence and source of each file on it.
- The second partition, the rest of the disk, is the root as a writable
  ext4 file system, with the kernel's modules that the initramfs loads in
  /usr/lib/modules and a row for each in the root's licence list.

The kernel is the pin of build/root.tsv named linux-image-VERSION-unsigned,
the unsigned build of Debian's generic amd64 kernel, which has VTs, DRM and
the drivers of QEMU's, VirtualBox's and VMware's devices as modules. Its
package's Source field names linux, so its source link is the kernel's own
source. syslinux is the pin named syslinux, and the root's busybox, from
busybox-static, serves the initramfs too.

The initramfs holds busybox, its init (build/vm-init), MODULES and the
modules they need, and their modules.dep and modules.alias, which this
script writes from each module's own .modinfo section, as depmod would. The
root's module tree holds the same files, so a module that the kernel or a
person loads by name after the root takes over is found there too, through
busybox's modprobe at /usr/sbin/modprobe, where the kernel looks for
modprobe.

Nothing on the disk depends on the time or the machine of the build. The
initramfs is an archive written here, every time the root's
SOURCE_DATE_EPOCH. mtools writes the boot partition with that time and a
fixed serial number. mkfs.ext4 writes the root from a tar archive (e2fsprogs
1.47.1 and later read one with -d) with fixed UUIDs and hash seed, the
fake time E2FSPROGS_FAKE_TIME and settings of its own, not the machine's
mke2fs.conf. So two builds from the same root give the same bytes. None of
it needs root.

The builder runs one program from its inputs: syslinux's installer, from
the pinned syslinux package, which writes ldlinux.sys and ldlinux.c32 to
the boot partition through mtools and points the partition's boot sector at
ldlinux.sys. The installer carries ldlinux.sys inside it, so no other
program can install the ldlinux.c32 of the same build. Every other input is
only read.

make vm-files runs this script as vm.py files, which writes the two
downloads from the disk, each with QEMU's qemu-img:

- vtium-demo-vm-x86_64.ova, for VirtualBox and VMware: an OVF file filled in
  from vm.ovf.in, a manifest of SHA-256 sums and the disk as a
  streamOptimized VMDK, in a tar archive.
- vtium-demo-vm-x86_64-qemu.zip, for QEMU: the disk as a compressed qcow2,
  vm/'s scripts that start it, run-qemu.sh and run-qemu.bat, and README.txt,
  and the disk's two licence lists, read from the disk itself.

Both give the machine CPUS CPUs and MEMORY_MIB MiB of memory. Every time in
them is the disk's own, the time mkfs.ext4 wrote the root, and qemu-img's
one random value, the VMDK's content ID, is replaced with a fixed one, so
that two runs on one machine give the same bytes.
"""

import argparse
import hashlib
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
import time
import zipfile

import fetch
import flavours
import root as rootfs

HERE = os.path.dirname(os.path.abspath(__file__))
INIT = os.path.join(HERE, "vm-init")
OVF_IN = os.path.join(HERE, "vm.ovf.in")
SCRIPTS = os.path.join(os.path.dirname(HERE), "vm")

# The disk's file name, beside the root's.
DISK = "vtium-demo-vm-x86_64.img"
# The root's licence list, as build/demo.py writes it.
LICENCE_LIST = "usr/share/vtium-demo/licences.tsv"

# The disk's layout, in sectors of 512 bytes: the boot partition from 1 MiB,
# 64 MiB long, and the root after it to the end of the disk, 2 GiB in all.
SECTOR = 512
DISK_SECTORS = 4 * 1024 * 1024
BOOT_START = 2048
BOOT_SECTORS = 64 * 2048
ROOT_START = BOOT_START + BOOT_SECTORS
ROOT_SECTORS = DISK_SECTORS - ROOT_START
# The MBR's partition types, FAT16 addressed by LBA and Linux, its disk
# signature, and the geometry its CHS fields and the FAT's boot sector use.
FAT16_LBA = 0x0E
LINUX = 0x83
SIGNATURE = 0x76746D64
HEADS, TRACK = 255, 63

# The boot partition's label and serial number, and the root's label,
# UUID and directory hash seed.
BOOT_LABEL = "VTIUMBOOT"
BOOT_SERIAL = "76746D64"
ROOT_LABEL = "vtiumroot"
ROOT_UUID = "76746975-6d64-4065-ad6f-000000000001"
HASH_SEED = "76746975-6d64-4065-ad6f-000000000002"
# mke2fs's settings for the root: Debian's ext4 defaults, written here so
# that the machine's /etc/mke2fs.conf does not change the disk.
MKE2FS_CONF = """[defaults]
	base_features = sparse_super,large_file,filetype,resize_inode,dir_index,ext_attr
	default_mntopts = acl,user_xattr
	blocksize = 4096
	inode_size = 256
	inode_ratio = 16384

[fs_types]
	ext4 = {
		features = has_journal,extent,huge_file,flex_bg,metadata_csum,64bit,dir_nlink,extra_isize
	}
"""

# The kernel command line: the root by its UUID, and the kernel's messages
# on the first VT and on the first serial port, which is the console init
# and vtium write to where the machine has one.
CMDLINE = f"root=UUID={ROOT_UUID} console=tty0 console=ttyS0,115200"
SYSLINUX_CFG = f"""# syslinux's settings on the vtium demo virtual machine's boot partition,
# which vtium-demo's build/vm.py writes. syslinux starts the kernel at once.
DEFAULT vtium
PROMPT 0
TIMEOUT 0
LABEL vtium
	LINUX /vmlinuz
	INITRD /initrd.img
	APPEND {CMDLINE}
"""

# The drivers the initramfs loads, in this order, for the devices of QEMU,
# VirtualBox and VMware: the disk and the root's ext4, whose checksums need
# crc32c; the displays, QEMU's virtio-gpu and standard VGA (bochs),
# VMware's SVGA, which VirtualBox's VMSVGA also is (vmwgfx), and
# VirtualBox's own VGA (vboxvideo); input, the PS/2 mouse, the USB host
# controllers, USB keyboards, mice and tablets (usbhid), virtio's input
# devices, and the event devices vtium reads; and network. The kernel has
# the PS/2 keyboard, virtio's PCI transport and fbcon built in.
MODULES = (
    "virtio_blk", "ahci", "ata_piix", "sd_mod", "crc32c_generic", "ext4",
    "virtio_gpu", "bochs", "vmwgfx", "vboxvideo",
    "evdev", "psmouse", "xhci_pci", "ehci_pci", "ohci_pci", "uhci_hcd", "usbhid", "hid_generic",
    "virtio_input",
    "virtio_net", "e1000", "e1000e",
)
# The initramfs's busybox commands, each a link to busybox: what vm-init
# runs, and modprobe where the kernel looks for it.
APPLETS = ("findfs", "modprobe", "mount", "sh", "sleep", "switch_root")
MODPROBE = "usr/sbin/modprobe"


class VmError(Exception):
    pass


def die(msg):
    print(f"vm: {msg}", file=sys.stderr)
    sys.exit(1)


# The kernel's pin and its version.
KERNEL_PREFIX = "linux-image-"
KERNEL_SUFFIX = "-unsigned"


def kernel_pin(pins):
    """The one pin of pins, root.tsv's for amd64, whose name is
    linux-image-VERSION-unsigned, and VERSION, the kernel's release as
    uname -r gives it and as its module folder is named."""
    found = [name for name in pins if name.startswith(KERNEL_PREFIX) and name.endswith(KERNEL_SUFFIX)]
    if len(found) != 1:
        raise VmError(f"build/root.tsv pins {len(found)} kernels for amd64, "
                      f"named {KERNEL_PREFIX}VERSION{KERNEL_SUFFIX}; the disk needs one")
    name = found[0]
    return pins[name], name[len(KERNEL_PREFIX):-len(KERNEL_SUFFIX)]


# A module's file name, and its name as the kernel and modules.dep give it,
# with - as _.
def module_name(path):
    base = os.path.basename(path)
    for ext in (".ko.xz", ".ko"):
        if base.endswith(ext):
            return base[:-len(ext)].replace("-", "_")
    raise VmError(f"{path} is not a kernel module")


def modinfo(data):
    """The fields of the .modinfo section of the kernel module data, a
    64-bit little-endian ELF file, xz-compressed or not: name -> [values],
    in the order the section gives them."""
    if data[:6] == b"\xfd7zXZ\x00":
        data = lzma.decompress(data)
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise VmError("a module is not a 64-bit little-endian ELF file")
    shoff, = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x3A)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)]
    names = sections[shstrndx][4]
    for sec in sections:
        start = names + sec[0]
        if data[start:data.index(b"\0", start)] != b".modinfo":
            continue
        fields = {}
        for item in data[sec[4]:sec[4] + sec[5]].split(b"\0"):
            key, sep, value = item.decode("utf-8", "replace").partition("=")
            if sep:
                fields.setdefault(key, []).append(value)
        return fields
    raise VmError("a module has no .modinfo section")


def depends(fields):
    """The names of the modules that a module with the .modinfo fields
    needs, as modules.dep names them."""
    return [d.replace("-", "_") for d in ",".join(fields.get("depends", [])).split(",") if d]


def closure(wanted, info):
    """The modules that loading each of wanted needs, wanted among them, in
    an order that loads each module after the ones it needs. info maps a
    module's name to its .modinfo fields; a module it lacks raises
    VmError."""
    order, seen = [], set()

    def visit(name, chain):
        if name in seen:
            return
        if name not in info:
            raise VmError(f"the kernel has no module {name}" + (f", which {chain[-1]} needs" if chain else ""))
        if name in chain:
            raise VmError(f"the modules {' -> '.join(chain + [name])} need each other")
        for dep in sorted(depends(info[name])):
            visit(dep, chain + [name])
        seen.add(name)
        order.append(name)

    for name in wanted:
        visit(name, [])
    return order


def modules_dep(order, paths, info):
    """modules.dep's text for the modules of order: for each, its path and
    the paths of every module it needs, directly or through another, the
    ones it needs first last, as depmod writes them and modprobe loads them
    from the end. paths maps a module's name to its path under the module
    folder."""
    position = {name: n for n, name in enumerate(order)}
    lines = []
    for name in sorted(order, key=lambda m: paths[m]):
        needed, todo = set(), list(depends(info[name]))
        while todo:
            dep = todo.pop()
            if dep not in needed:
                needed.add(dep)
                todo.extend(depends(info[dep]))
        deps = sorted(needed, key=lambda m: -position[m])
        lines.append(f"{paths[name]}:" + "".join(f" {paths[d]}" for d in deps) + "\n")
    return "".join(lines)


def modules_alias(order, info):
    """modules.alias's text for the modules of order: each alias a module's
    .modinfo gives it, which the kernel asks modprobe for by that alias."""
    lines = ["# Aliases extracted from modules themselves.\n"]
    for name in sorted(order):
        for alias in info[name].get("alias", []):
            lines.append(f"alias {alias} {name}\n")
    return "".join(lines)


def kernel_files(unpacked, version):
    """The kernel and the module folder of the kernel package unpacked at
    unpacked: (vmlinuz's bytes, the folder usr/lib/modules/VERSION)."""
    vmlinuz = os.path.join(unpacked, "boot", f"vmlinuz-{version}")
    folder = os.path.join(unpacked, "usr", "lib", "modules", version)
    if not os.path.isfile(vmlinuz) or not os.path.isdir(folder):
        raise VmError(f"the kernel package has no boot/vmlinuz-{version} or usr/lib/modules/{version}")
    with open(vmlinuz, "rb") as f:
        return f.read(), folder


def module_tree(folder, version, wanted=MODULES):
    """The module tree the initramfs and the root share: {path under
    lib/modules/VERSION: bytes}, the modules of wanted with every module
    they need, modules.dep, modules.alias and the kernel's modules.builtin
    files, and the order in which those modules load."""
    paths = {}
    for dirpath, dirnames, filenames in os.walk(os.path.join(folder, "kernel")):
        for f in filenames:
            rel = os.path.relpath(os.path.join(dirpath, f), folder)
            paths[module_name(rel)] = rel
    info, data = {}, {}

    def read(name):
        if name not in info and name in paths:
            with open(os.path.join(folder, paths[name]), "rb") as f:
                data[name] = f.read()
            info[name] = modinfo(data[name])
            for dep in depends(info[name]):
                read(dep)

    for name in wanted:
        read(name)
    order = closure(wanted, info)
    tree = {paths[name]: data[name] for name in order}
    tree["modules.dep"] = modules_dep(order, paths, info).encode()
    tree["modules.alias"] = modules_alias(order, info).encode()
    for name in ("modules.builtin", "modules.builtin.modinfo"):
        with open(os.path.join(folder, name), "rb") as f:
            tree[name] = f.read()
    return tree, order


# The initramfs's archive format, which the kernel unpacks: each entry a
# header of ASCII hex fields that starts 070701, its name and its data, as
# the kernel's Documentation/driver-api/early-userspace/buffer-format.rst
# describes it.
ARCHIVE_MAGIC = b"070701"


def pack_archive(entries, mtime):
    """An initramfs archive of entries, each (path, mode, data, rdev): a folder,
    a file with data, a link whose data is its target, or a character
    device (major, minor) with no data. Every entry is root's, with the time
    mtime and an inode number of its own."""
    out = io.BytesIO()

    def put(ino, name, mode, nlink, data, rdev):
        name = name.encode() + b"\0"
        fields = (ino, mode, 0, 0, nlink, mtime, len(data), 0, 0, rdev[0], rdev[1], len(name), 0)
        out.write(ARCHIVE_MAGIC + "".join(f"{v:08X}" for v in fields).encode() + name)
        out.write(b"\0" * (-out.tell() % 4))
        out.write(data)
        out.write(b"\0" * (-out.tell() % 4))

    for ino, (name, mode, data, rdev) in enumerate(entries, 1):
        put(ino, name, mode, 2 if stat.S_ISDIR(mode) else 1, data, rdev or (0, 0))
    put(0, "TRAILER!!!", 0, 1, b"", (0, 0))
    return out.getvalue()


def read_archive(data):
    """The entries of an archive that pack_archive writes: path -> (mode,
    data, rdev), for the tests and the checks."""
    out, pos = {}, 0
    while True:
        if data[pos:pos + 6] != ARCHIVE_MAGIC:
            raise VmError(f"the initramfs has no entry header at {pos}")
        fields = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
        namesize, size = fields[11], fields[6]
        pos += 110
        name = data[pos:pos + namesize - 1].decode()
        pos += namesize + (-(pos + namesize) % 4)
        body = data[pos:pos + size]
        pos += size + (-(pos + size) % 4)
        if name == "TRAILER!!!":
            return out
        out[name] = (fields[1], body, (fields[9], fields[10]))


def folders(paths):
    """Every folder above each of paths, in path order."""
    out = set()
    for p in paths:
        parts = p.split("/")[:-1]
        for n in range(1, len(parts) + 1):
            out.add("/".join(parts[:n]))
    return sorted(out, key=lambda p: p.split("/"))


def initramfs(init, busybox, tree, version, order, mtime):
    """The initramfs's archive: init, busybox and the links to it,
    the module tree at lib/modules/VERSION, /etc/modules, which names the
    drivers of order that init loads, the folders init mounts on, and
    /dev/console, through which the kernel gives init its output."""
    files = {"init": (0o100755, init), "bin/busybox": (0o100755, busybox),
             "etc/modules": (0o100644, "".join(f"{m}\n" for m in order).encode())}
    for applet in APPLETS:
        files[f"bin/{applet}"] = (0o120777, b"busybox")
    files["sbin/modprobe"] = (0o120777, b"../bin/busybox")
    for rel, data in tree.items():
        files[f"lib/modules/{version}/{rel}"] = (0o100644, data)
    dirs = set(folders(files)) | {"dev", "proc", "sys", "newroot"}
    entries = [(d, 0o040755, b"", None) for d in sorted(dirs, key=lambda p: p.split("/"))]
    entries.append(("dev/console", 0o020600, b"", (5, 1)))
    entries += [(rel, mode, data, None) for rel, (mode, data) in sorted(files.items(), key=lambda i: i[0].split("/"))]
    return pack_archive(entries, mtime)


def xz(data):
    """data compressed with xz as the kernel unpacks an initramfs: LZMA2
    with a CRC32 check."""
    return lzma.compress(data, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32,
                         filters=[{"id": lzma.FILTER_LZMA2, "preset": 9, "dict_size": 1 << 23}])


# The licence list's rows: /PATH, component, version, licence, source.
def read_list(text):
    """The header and rows of a licence list: (comment lines, {path:
    (component, version, licence, source)})."""
    head, rows = [], {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            head.append(line)
            continue
        cols = line.split("\t")
        if len(cols) != 5:
            raise VmError(f"the root's licence list has a row of {len(cols)} columns: {line!r}")
        rows[cols[0]] = tuple(cols[1:])
    return head, rows


def write_list(head, rows):
    return ("".join(f"{line}\n" for line in head)
            + "".join(f"{path}\t" + "\t".join(cols) + "\n" for path, cols in sorted(rows.items()))).encode()


def pin_row(pin, name):
    return (name, pin.version, pin.licence, pin.source)


# The files of the module tree that this script writes, and the files of
# the boot partition, other than the initramfs, by the component each comes
# from.
GENERATED = ("modules.dep", "modules.alias")
BOOT_PARTS = {"(MBR)": "syslinux", "ldlinux.sys": "syslinux", "ldlinux.c32": "syslinux",
              "vmlinuz": "kernel", "syslinux.cfg": "demo", "licences.tsv": "demo"}


def component_of(path, version):
    """The component of a file or link the disk adds, by its path in the
    root, in the initramfs or on the boot partition: kernel, syslinux,
    busybox or demo, vtium-demo's own. A path of no known component raises
    VmError, so a new file stops the build until it has one."""
    for folder in (f"usr/lib/modules/{version}/", f"lib/modules/{version}/"):
        if path.startswith(folder):
            return "demo" if path[len(folder):] in GENERATED else "kernel"
    if path in (MODPROBE, "sbin/modprobe") or path.startswith("bin/"):
        return "busybox"
    if path in ("init", "etc/modules"):
        return "demo"
    if path in BOOT_PARTS:
        return BOOT_PARTS[path]
    raise VmError(f"the disk's {path} comes from no component that build/vm.py knows")


def boot_rows(files, version, parts):
    """The rows of the boot partition's licence list: one for each of files,
    {name: bytes}, of BOOT_PARTS, licences.tsv and the MBR, and one for each
    file and link inside the initramfs, as /initrd.img/PATH. parts maps a
    component to its row."""
    rows = {}
    for name in sorted(set(files) | set(BOOT_PARTS)):
        if name != "initrd.img":
            rows["/" + name if name != "(MBR)" else name] = parts[component_of(name, version)]
    for name, (mode, _data, _rdev) in read_archive(lzma.decompress(files["initrd.img"])).items():
        if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
            rows[f"/initrd.img/{name}"] = parts[component_of(name, version)]
    return rows


def check_list(tar_path):
    """Stops unless the licence list in the root's tar archive at tar_path
    has a row for each of its files and links and no other row."""
    with tarfile.open(tar_path) as tar:
        entries = {m.name for m in tar if m.isreg() or m.issym() or m.islnk()}
        _head, rows = read_list(tar.extractfile(LICENCE_LIST).read().decode())
    listed = {path.lstrip("/") for path in rows}
    for what, paths in (("no row", entries - listed), ("a row but is no file", listed - entries)):
        if paths:
            raise VmError(f"the root's licence list: /{sorted(paths)[0]} has {what}"
                          + (f", and {len(paths) - 1} more" if len(paths) > 1 else ""))


# The tar archive of the root with the module tree.
def tar_key(path):
    return path.split("/")


def add_to_root(source, out, added, licences, mtime):
    """Copies the tar archive source to out with added, {path: (mode,
    data)} of files and links, among its entries in path order, the
    folders they need that it lacks, and its licence list replaced by the
    text licences. Every new entry is root's, with the time mtime."""
    new = dict(added)
    with tarfile.open(source) as tar:
        names = set(m.name for m in tar.getmembers())
        for d in folders(added):
            if d not in names:
                new[d] = (0o040755, b"")
        clash = sorted(set(added) & names)
        if clash:
            raise VmError(f"the root already has /{clash[0]}")
        if LICENCE_LIST not in names:
            raise VmError(f"the root has no /{LICENCE_LIST}")
        pending = sorted(new, key=tar_key)
        with tarfile.open(out, "w", format=tarfile.GNU_FORMAT, encoding="utf-8") as dest:
            def put(path):
                mode, data = new[path]
                info = tarfile.TarInfo(path)
                info.mode, info.uid, info.gid, info.mtime = stat.S_IMODE(mode), 0, 0, mtime
                info.uname = info.gname = ""
                if stat.S_ISDIR(mode):
                    info.type = tarfile.DIRTYPE
                    dest.addfile(info)
                elif stat.S_ISLNK(mode):
                    info.type, info.linkname = tarfile.SYMTYPE, data.decode()
                    dest.addfile(info)
                else:
                    info.size = len(data)
                    dest.addfile(info, io.BytesIO(data))

            for m in tar:
                while pending and tar_key(pending[0]) < tar_key(m.name):
                    put(pending.pop(0))
                if m.name == LICENCE_LIST:
                    m.size = len(licences)
                    dest.addfile(m, io.BytesIO(licences))
                elif m.isreg():
                    dest.addfile(m, tar.extractfile(m))
                else:
                    dest.addfile(m)
            while pending:
                put(pending.pop(0))


def read_member(tar_path, name):
    with tarfile.open(tar_path) as tar:
        try:
            return tar.extractfile(tar.getmember(name)).read()
        except KeyError:
            raise VmError(f"the root has no /{name}") from None


# The master boot record.
def chs(lba):
    """The CHS address of the sector lba, in a partition entry's three bytes,
    or the largest address for a sector beyond it."""
    cylinder = lba // (HEADS * TRACK)
    if cylinder > 1023:
        return bytes([HEADS - 1, 0xFF, 0xFF])
    head = lba // TRACK % HEADS
    sector = lba % TRACK + 1
    return bytes([head, sector | (cylinder >> 2 & 0xC0), cylinder & 0xFF])


def mbr(code, partitions):
    """The disk's first sector: the boot code code, the disk signature and
    partitions, each (bootable, type, first sector, sectors)."""
    if len(code) > 440:
        raise VmError(f"the boot code is {len(code)} bytes, more than an MBR's 440")
    out = bytearray(SECTOR)
    out[:len(code)] = code
    struct.pack_into("<I", out, 440, SIGNATURE)
    for n, (bootable, kind, start, count) in enumerate(partitions):
        at = 446 + 16 * n
        out[at] = 0x80 if bootable else 0
        out[at + 1:at + 4] = chs(start)
        out[at + 4] = kind
        out[at + 5:at + 8] = chs(start + count - 1)
        struct.pack_into("<II", out, at + 8, start, count)
    out[510:512] = b"\x55\xaa"
    return bytes(out)


def copy_sparse(src, dest, offset):
    """Writes the file src into the open file dest at offset, skipping each
    block of zeros, so that dest stays sparse."""
    block = 1 << 16
    with open(src, "rb") as f:
        pos = offset
        while True:
            chunk = f.read(block)
            if not chunk:
                return
            if chunk.count(0) != len(chunk):
                dest.seek(pos)
                dest.write(chunk)
            pos += len(chunk)


def run(cmd, env, what, binary=False):
    """cmd's output, text or with binary bytes; a failure, or a program
    that is not there, raises VmError."""
    try:
        done = subprocess.run(cmd, env=env, capture_output=True, text=not binary)
    except FileNotFoundError:
        raise VmError(f"{what} is not installed: {cmd[0]}") from None
    if done.returncode:
        err = done.stderr.decode(errors="replace") if binary else done.stdout + done.stderr
        raise VmError(f"{what} failed: {' '.join(cmd)}\n{err}")
    return done.stdout


def tool_env(work, mtime):
    """The environment of mtools, syslinux's installer and mkfs.ext4: the
    caller's PATH, a home with no settings, the time mtime, and mke2fs's
    settings."""
    conf = os.path.join(work, "mke2fs.conf")
    with open(conf, "w", encoding="utf-8") as f:
        f.write(MKE2FS_CONF)
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": work, "LC_ALL": "C",
            "SOURCE_DATE_EPOCH": str(mtime), "E2FSPROGS_FAKE_TIME": str(mtime),
            "MKE2FS_CONFIG": conf, "MTOOLS_SKIP_CHECK": "1"}


def need_mkfs(env):
    """Stops unless mkfs.ext4 is e2fsprogs 1.47.1 or later, which reads a
    tar archive with -d."""
    try:
        done = subprocess.run(["mkfs.ext4", "-V"], env=env, capture_output=True, text=True)
    except FileNotFoundError:
        raise VmError("the disk needs mkfs.ext4, from e2fsprogs 1.47.1 or later") from None
    words = (done.stdout + done.stderr).split()
    version = words[1] if len(words) > 1 and words[0] == "mke2fs" else ""
    numbers = tuple(int(n) for n in version.split(".") if n.isdigit())
    if numbers < (1, 47, 1):
        raise VmError(f"mkfs.ext4 is e2fsprogs {version or 'of an unknown version'}; "
                      "the disk needs 1.47.1 or later, which reads a tar archive")


def boot_partition(path, files, installer, env):
    """Writes the boot partition's FAT file system at path: syslinux's
    ldlinux.sys and ldlinux.c32, from the installer, and files, {name:
    bytes}, each in the top folder."""
    with open(path, "wb") as f:
        f.truncate(BOOT_SECTORS * SECTOR)
    run(["mformat", "-i", path, "-T", str(BOOT_SECTORS), "-h", str(HEADS), "-s", str(TRACK),
         "-H", str(BOOT_START), "-N", BOOT_SERIAL, "-v", BOOT_LABEL, "::"], env, "mformat")
    run([installer, "--install", path], env, "syslinux's installer")
    staged = os.path.join(os.path.dirname(path), "boot")
    shutil.rmtree(staged, ignore_errors=True)
    os.makedirs(staged)
    for name, data in sorted(files.items()):
        with open(os.path.join(staged, name), "wb") as f:
            f.write(data)
        os.utime(os.path.join(staged, name), (int(env["SOURCE_DATE_EPOCH"]),) * 2)
        run(["mcopy", "-i", path, "-m", os.path.join(staged, name), f"::{name}"], env, "mcopy")
    listing = run(["mdir", "-i", path, "-a", "-b", "::"], env, "mdir").split()
    want = sorted(["::/ldlinux.sys", "::/ldlinux.c32"] + [f"::/{n}" for n in files])
    if sorted(listing) != want:
        raise VmError(f"the boot partition holds {', '.join(sorted(listing))}, not {', '.join(want)}")


def build(out, root_tar, disk, work, downloads):
    """Writes the disk at disk from the VM flavour's root, the tar archive
    root_tar, with the kernel, syslinux and the modules, in the folder
    work. Returns the bytes of the root's files with the modules."""
    os.makedirs(work, exist_ok=True)
    pins = rootfs.pins_for(rootfs.read_pins(), flavours.VM.arch.debian)
    kernel, version = kernel_pin(pins)
    if "syslinux" not in pins:
        raise VmError("build/root.tsv pins no syslinux for amd64")
    with tarfile.open(root_tar) as tar:
        mtime = tar.getmember(".").mtime

    unpacked = os.path.join(work, "kernel")
    shutil.rmtree(unpacked, ignore_errors=True)
    fetch.unpack_deb(fetch.fetch(kernel, downloads), unpacked)
    vmlinuz, folder = kernel_files(unpacked, version)
    tree, order = module_tree(folder, version)

    syslinux = os.path.join(work, "syslinux")
    shutil.rmtree(syslinux, ignore_errors=True)
    fetch.unpack_deb(fetch.fetch(pins["syslinux"], downloads), syslinux)
    installer = os.path.join(syslinux, "usr", "bin", "syslinux")
    with open(os.path.join(syslinux, "usr", "lib", "SYSLINUX", "mbr.bin"), "rb") as f:
        code = f.read()
    os.chmod(installer, 0o755)

    # The licence rows of what the disk adds: the kernel's and syslinux's
    # from their pins, and busybox's and vtium-demo's as the root's list
    # gives them.
    head, rows = read_list(read_member(root_tar, LICENCE_LIST).decode())
    if "/usr/bin/busybox" not in rows or f"/{LICENCE_LIST}" not in rows:
        raise VmError("the root's licence list has no row for /usr/bin/busybox or for itself")
    parts = {"kernel": pin_row(kernel, KERNEL_PREFIX + version + KERNEL_SUFFIX),
             "syslinux": pin_row(pins["syslinux"], "syslinux"),
             "busybox": rows["/usr/bin/busybox"], "demo": rows[f"/{LICENCE_LIST}"]}

    added = {f"usr/lib/modules/{version}/{rel}": (0o100644, data) for rel, data in tree.items()}
    added[MODPROBE] = (0o120777, b"../bin/busybox")
    for path in added:
        rows["/" + path] = parts[component_of(path, version)]
    root_with_modules = os.path.join(work, "root.tar")
    add_to_root(root_tar, root_with_modules, added, write_list(head, rows), mtime)
    check_list(root_with_modules)

    with open(INIT, "rb") as f:
        init = f.read()
    busybox = read_member(root_tar, "usr/bin/busybox")
    initrd = xz(initramfs(init, busybox, tree, version, MODULES, mtime))
    boot_files = {"vmlinuz": vmlinuz, "initrd.img": initrd, "syslinux.cfg": SYSLINUX_CFG.encode()}
    boot_list = write_list(BOOT_LIST_HEAD, boot_rows(boot_files, version, parts))
    boot_files["licences.tsv"] = boot_list

    env = tool_env(work, mtime)
    need_mkfs(env)
    fat = os.path.join(work, "boot.img")
    boot_partition(fat, boot_files, installer, env)

    part = disk + ".part"
    with open(part, "wb") as f:
        f.truncate(DISK_SECTORS * SECTOR)
        f.write(mbr(code, [(True, FAT16_LBA, BOOT_START, BOOT_SECTORS), (False, LINUX, ROOT_START, ROOT_SECTORS)]))
        copy_sparse(fat, f, BOOT_START * SECTOR)
    run(["mkfs.ext4", "-q", "-F", "-t", "ext4", "-L", ROOT_LABEL, "-U", ROOT_UUID,
         "-E", f"hash_seed={HASH_SEED},offset={ROOT_START * SECTOR},nodiscard,"
               "lazy_itable_init=0,lazy_journal_init=0,root_owner=0:0",
         "-d", root_with_modules, part, str(ROOT_SECTORS * SECTOR // 1024) + "k"], env, "mkfs.ext4")
    os.rename(part, disk)
    with tarfile.open(root_with_modules) as tar:
        return sum(m.size for m in tar if m.isreg()) + len(vmlinuz) + len(initrd)


BOOT_LIST_HEAD = [
    "# The licence of every file on the boot partition of the vtium demo's virtual",
    "# machine, and where its source is. vtium-demo's builder wrote this list. The",
    "# columns: the file, the component it comes from, the component's version, its",
    "# licence, and where the source of that version is. A path under /initrd.img/ is",
    "# a file inside the initramfs, and (MBR) is the boot code in the disk's first",
    "# sector, syslinux's mbr.bin. The root's own list is",
    f"# /{LICENCE_LIST} on the root.",
]


# The downloads. The machine both give: its CPUs and its memory, which the
# OVF and vm/'s scripts state.
CPUS = 4
MEMORY_MIB = 2048
# The files' names: the OVA and what it holds, and the QEMU zip, whose one
# folder holds the qcow2 and the files of FOLDER_FILES.
BASE = "vtium-demo-vm-x86_64"
OVA = BASE + ".ova"
OVF = BASE + ".ovf"
MANIFEST = BASE + ".mf"
VMDK = BASE + "-disk1.vmdk"
QEMU_ZIP = BASE + "-qemu.zip"
QCOW2 = BASE + ".qcow2"
# vm/'s files in the zip, each with its mode, and the two licence lists,
# the root's and the boot partition's.
SCRIPT_FILES = {"run-qemu.sh": 0o755, "run-qemu.bat": 0o644, "README.txt": 0o644}
ROOT_LIST, BOOT_LIST = "licences.tsv", "licences-boot.tsv"
# The VMDK's content ID, which qemu-img draws at random, and which a
# descriptor holds as eight hex digits.
VMDK_CID = "76746d64"

# Where the root's superblock is on the disk, and in it the ext4 magic
# number and the time mkfs.ext4 wrote the file system, which
# E2FSPROGS_FAKE_TIME made the root's SOURCE_DATE_EPOCH.
SUPERBLOCK = ROOT_START * SECTOR + 1024
EXT4_MAGIC, MAGIC_AT, MKFS_TIME_AT = 0xEF53, 0x38, 0x108


def disk_time(disk):
    """The time of the disk at the path disk: when mkfs.ext4 wrote its
    root."""
    with open(disk, "rb") as f:
        f.seek(SUPERBLOCK)
        block = f.read(1024)
    if len(block) < 1024 or struct.unpack_from("<H", block, MAGIC_AT)[0] != EXT4_MAGIC:
        raise VmError(f"{disk} has no ext4 root at sector {ROOT_START}")
    return struct.unpack_from("<I", block, MKFS_TIME_AT)[0]


def disk_lists(disk, env):
    """The disk's two licence lists, read from it: (the root's, the boot
    partition's), as bytes."""
    root = run(["debugfs", "-R", f"cat /{LICENCE_LIST}", f"{disk}?offset={ROOT_START * SECTOR}"],
               env, "debugfs", binary=True)
    boot = run(["mtype", "-i", f"{disk}@@{BOOT_START * SECTOR}", "::licences.tsv"], env, "mtype", binary=True)
    for name, text in (("root's", root), ("boot partition's", boot)):
        if not text.startswith(b"# "):
            raise VmError(f"the disk's {name} licence list does not start with its header")
    return root, boot


def fill(template, values):
    """template with each @NAME@ replaced by values[NAME]; a name that values
    lacks raises VmError."""
    def one(m):
        if m.group(1) not in values:
            raise VmError(f"{os.path.basename(OVF_IN)} names @{m.group(1)}@, which build/vm.py does not fill")
        return str(values[m.group(1)])
    return re.sub(r"@([A-Z_]+)@", one, template)


def ovf(vmdk_size, version, demo_version):
    """The OVF file's text for a VMDK of vmdk_size bytes, and vtium's and
    vtium-demo's versions."""
    with open(OVF_IN, encoding="utf-8") as f:
        template = f.read()
    return fill(template, {"VMDK": VMDK, "VMDK_SIZE": vmdk_size, "CAPACITY": DISK_SECTORS * SECTOR,
                           "CPUS": CPUS, "MEMORY_MIB": MEMORY_MIB, "VERSION": version,
                           "DEMO_VERSION": demo_version})


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest(paths):
    """The OVA's manifest for paths, {name in the OVA: path}: a line of
    each file's SHA-256, as VMware's ovftool writes it."""
    return "".join(f"SHA256({name})= {sha256(path)}\n" for name, path in paths.items())


def fix_cid(path):
    """Replaces the content ID in the descriptor of the VMDK at path, which
    qemu-img draws at random, with VMDK_CID, and zeros what follows the
    descriptor's text. The descriptor is plain text in the sectors that the
    sparse header's descriptor fields name."""
    with open(path, "r+b") as f:
        head = f.read(SECTOR)
        if head[:4] != b"KDMV":
            raise VmError(f"{path} is not a sparse VMDK")
        offset, size = struct.unpack_from("<QQ", head, 28)
        f.seek(offset * SECTOR)
        desc = f.read(size * SECTOR)
        # The descriptor's text ends at its first zero byte. qemu-img writes
        # the text more than once, and a longer earlier text leaves its end
        # after the last one's zero, so the rest of the sectors becomes
        # zeros. It writes the ID in hex with no leading zeros, so the fixed
        # one may be longer, and takes its bytes from those zeros.
        text = desc.partition(b"\0")[0]
        fixed, n = re.subn(rb"^CID=[0-9a-f]{1,8}$", b"CID=" + VMDK_CID.encode(), text, flags=re.M)
        if n != 1:
            raise VmError(f"{path}'s descriptor has {n} content IDs, not one")
        if len(fixed) >= len(desc):
            raise VmError(f"{path}'s descriptor has no room for the content ID")
        f.seek(offset * SECTOR)
        f.write(fixed.ljust(len(desc), b"\0"))


def pack_ova(out, members, mtime):
    """The OVA at out: a tar archive in the USTAR format that VirtualBox and
    VMware read, of members, [(name, path)], in that order, the OVF first.
    Each is root's, with the time mtime and the mode 0644."""
    with tarfile.open(out, "w", format=tarfile.USTAR_FORMAT) as tar:
        for name, path in members:
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = os.path.getsize(path), mtime, 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = "root"
            with open(path, "rb") as f:
                tar.addfile(info, f)


def zip_time(mtime):
    return time.gmtime(max(mtime, 315532800))[:6]


def pack_zip(out, folder, members, mtime):
    """The zip at out: the folder folder and members, [(name, path, mode)],
    in it in that order, each with the time mtime and mode, as a Unix zip
    gives them. The qcow2, whose clusters are compressed already, is
    stored, and the rest deflated."""
    with zipfile.ZipFile(out, "w") as z:
        info = zipfile.ZipInfo(folder + "/", zip_time(mtime))
        info.create_system, info.external_attr = 3, (stat.S_IFDIR | 0o755) << 16 | 0x10
        z.writestr(info, b"")
        for name, path, mode in members:
            info = zipfile.ZipInfo(f"{folder}/{name}", zip_time(mtime))
            info.create_system, info.external_attr = 3, (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_STORED if name.endswith(".qcow2") else zipfile.ZIP_DEFLATED
            info.file_size = os.path.getsize(path)
            with open(path, "rb") as src, z.open(info, "w") as dest:
                shutil.copyfileobj(src, dest, 1 << 20)


def script(name):
    """vm/'s file name as the zip holds it: run-qemu.bat with the CRLF line
    ends of Windows' command interpreter, and the rest as they are."""
    with open(os.path.join(SCRIPTS, name), "rb") as f:
        data = f.read()
    return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n") if name.endswith(".bat") else data


def component_version(rows, component):
    """The version the licence list rows give component."""
    found = {cols[1] for cols in rows.values() if cols[0] == component}
    if len(found) != 1:
        raise VmError(f"the root's licence list gives {component} {len(found)} versions, not one")
    return found.pop()


def write_files(disk, out, work):
    """Writes the OVA and the QEMU zip from the disk at disk into out, in
    the folder work. Returns their paths."""
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    mtime = disk_time(disk)
    env = tool_env(work, mtime)
    root_list, boot_list = disk_lists(disk, env)
    _head, rows = read_list(root_list.decode())

    vmdk = os.path.join(work, VMDK)
    run(["qemu-img", "convert", "-f", "raw", "-O", "vmdk", "-o", "subformat=streamOptimized", disk, vmdk],
        env, "qemu-img")
    fix_cid(vmdk)
    ovf_path = os.path.join(work, OVF)
    with open(ovf_path, "w", encoding="utf-8") as f:
        f.write(ovf(os.path.getsize(vmdk), component_version(rows, "vtium"),
                    component_version(rows, "vtium-demo")))
    mf_path = os.path.join(work, MANIFEST)
    with open(mf_path, "w", encoding="utf-8") as f:
        f.write(manifest({OVF: ovf_path, VMDK: vmdk}))
    ova = os.path.join(out, OVA)
    pack_ova(ova + ".part", [(OVF, ovf_path), (MANIFEST, mf_path), (VMDK, vmdk)], mtime)
    os.replace(ova + ".part", ova)

    qcow2 = os.path.join(work, QCOW2)
    run(["qemu-img", "convert", "-f", "raw", "-O", "qcow2", "-c", disk, qcow2], env, "qemu-img")
    members = [(QCOW2, qcow2, 0o644)]
    for name, data, mode in ([(n, script(n), m) for n, m in SCRIPT_FILES.items()]
                             + [(ROOT_LIST, root_list, 0o644), (BOOT_LIST, boot_list, 0o644)]):
        path = os.path.join(work, name)
        with open(path, "wb") as f:
            f.write(data)
        members.append((name, path, mode))
    qemu_zip = os.path.join(out, QEMU_ZIP)
    pack_zip(qemu_zip + ".part", BASE, members, mtime)
    os.replace(qemu_zip + ".part", qemu_zip)
    return ova, qemu_zip


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("what", nargs="?", choices=("disk", "files"), default="disk",
                        help="disk, the disk (the default), or files, the OVA and the QEMU zip from the disk")
    parser.add_argument("--out", required=True, help="the folder of make image's downloads and images")
    parser.add_argument("--root", help="the VM flavour's root, by default OUT/" + flavours.VM.image)
    parser.add_argument("--disk", help="the disk to write or read, by default OUT/" + DISK)
    parser.add_argument("--work", help="the folder to work in, by default OUT/work-vm-disk or OUT/work-vm-files")
    args = parser.parse_args()
    out = os.path.abspath(args.out)
    root_tar = os.path.abspath(args.root or os.path.join(out, flavours.VM.image))
    disk = os.path.abspath(args.disk or os.path.join(out, DISK))
    work = os.path.abspath(args.work or os.path.join(out, f"work-vm-{args.what}"))
    if args.what == "files":
        if not os.path.isfile(disk):
            die(f"there is no disk at {disk}; make vm builds it")
        try:
            paths = write_files(disk, out, work)
        except VmError as e:
            die(str(e))
        for path in paths:
            print(f"vm: {path}: {os.path.getsize(path)} bytes, sha256 {sha256(path)}")
        return
    if not os.path.isfile(root_tar):
        die(f"there is no root at {root_tar}; make image FLAVOUR=vm builds it")
    try:
        size = build(out, root_tar, disk, work, os.path.join(out, "downloads"))
    except (VmError, fetch.PinError) as e:
        die(str(e))
    used = os.stat(disk).st_blocks * 512
    print(f"vm: {disk}: {os.path.getsize(disk)} bytes, {used} of them written, "
          f"{size} bytes of files")


if __name__ == "__main__":
    main()
