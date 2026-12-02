"""The flavours of the demo image: what each builds vtium with, and the
files the builder writes for it. A release carries the Debian flavour and
the GPU flavour (ADR-1511 D7); the VM flavour is the root of the
downloadable virtual machine (ADR-1511 D5's note of 2026-12-02).

The Debian and GPU flavours are each a root: Debian 13's trixie-slim root with vtium, on an EROFS
disk labelled kwroot, which unkernel's base initramfs mounts as the lower
layer of its overlay root (build/root.py). unkernel reads a root by range as
the guest reads it, so a file costs a download only when the guest opens it.

The Debian flavour, vtium-demo-debian-aarch64.erofs, draws with vtium's CPU
path. Its vtium is built with the feature scroll-pan, so that it scrolls by
copying the rows it has drawn ahead into place, where unkernel's
framebuffer cannot pan, rather than drawing each scroll's rows again
(vtium's ADR-1310 D6). The maintainer chose it for the demo on 2026-12-01.
The page boots it where the browser gives no WebGL2 context, and for
?gpu=0.

The GPU flavour, vtium-demo-gpu-aarch64.erofs, draws with vtium's GPU path
through Mesa's virgl driver, which unkernel offers in a browser with WebGL2.
It is a second root, built as the Debian flavour's is, with its own vtium
and with trixie's Mesa installed as Debian packages (root.MESA, gpu.py).
Its vtium is built with the feature gpu and with HWACCEL=on, so hwaccel is
on by default and the guest's vtium.conf needs no line for it. A second
root keeps the Debian flavour's root exactly as it is: one root for both
would carry two vtium builds and Mesa's 190 MiB in every visitor's root.

The VM flavour, vtium-demo-vm-x86_64.tar, is the same Debian 13 root for
amd64, to boot on its own kernel from a writable ext4 disk in a virtual
machine. Its vtium is built as the GPU flavour's is, with trixie's Mesa for
amd64, so that it draws with its GPU path where the virtual machine has a
GPU and falls back to its CPU path where it has none (the maintainer's
answer of 2026-12-02). It runs on VTs: busybox init starts a vtium on tty1
and one on tty2 (guest-vm/etc/inittab). It has no kw layer under it, so it
carries no name for unkernel's base, and the start script mounts the
kernel's file systems and brings up eth0 itself. apt's lists and sources
name Debian's snapshot at the root's date (build/mirror.py). The root is
written as a tar archive, with the owners and modes the packer keeps, from
which mkfs.ext4 -d makes the disk.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Arch:
    """A machine a root is built for."""
    # Debian's name for it, which its packages and dpkg's lists carry.
    debian: str
    # The Rust target vtium and the Boing Ball are built for.
    triple: str
    # Debian's multiarch folder name, as in usr/lib/NAME.
    multiarch: str
    # The machine readelf -h names in the header of its programs, and the
    # ELF header's e_machine.
    machine: str
    em: int


ARM64 = Arch("arm64", "aarch64-unknown-linux-gnu", "aarch64-linux-gnu", "AArch64", 183)
AMD64 = Arch("amd64", "x86_64-unknown-linux-gnu", "x86_64-linux-gnu", "Advanced Micro Devices X86-64", 62)


@dataclass(frozen=True)
class Flavour:
    # The name make image's FLAVOUR and demo.py's --flavour take.
    name: str
    # The image's file name.
    image: str
    # The features vtium's make install-tree builds the console with.
    features: str
    # The folder under OUT the image is staged in.
    work: str
    # The HWACCEL vtium's Makefile is given, or "" for none.
    hwaccel: str = ""
    # Whether the root installs trixie's Mesa (root.MESA), for vtium's GPU
    # path.
    mesa: bool = False
    # The machine the root is built for.
    arch: Arch = ARM64
    # Whether the root is the downloadable virtual machine's: written as a
    # tar archive, with no name for unkernel's base, with the files of
    # guest-vm/ over guest/'s, and with apt's lists of Debian's snapshot.
    vm: bool = False


DEBIAN = Flavour(
    name="debian",
    image="vtium-demo-debian-aarch64.erofs",
    features="images bidi filters scroll-pan",
    work="work-debian",
)

GPU = Flavour(
    name="gpu",
    image="vtium-demo-gpu-aarch64.erofs",
    features="images bidi filters gpu",
    work="work-gpu",
    hwaccel="on",
    mesa=True,
)

VM = Flavour(
    name="vm",
    image="vtium-demo-vm-x86_64.tar",
    features=GPU.features,
    work="work-vm",
    hwaccel=GPU.hwaccel,
    mesa=True,
    arch=AMD64,
    vm=True,
)

FLAVOURS = {f.name: f for f in (DEBIAN, GPU, VM)}
# The flavours a release carries.
RELEASE = (DEBIAN, GPU)


def named(name):
    """The flavour named name. An unknown name raises KeyError with the
    names there are."""
    try:
        return FLAVOURS[name]
    except KeyError:
        raise KeyError(f"no flavour {name}; the flavours are {', '.join(FLAVOURS)}") from None
