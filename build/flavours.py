"""The flavours of the demo image: what each builds vtium with, and the
files the builder writes for it.

The CPU flavour, vtium-demo-aarch64.cpio.gz, draws with vtium's CPU path.
Its vtium is built with the feature scroll-pan, so that it scrolls by
copying the rows it has drawn ahead into place, where unkernel's
framebuffer cannot pan, rather than drawing each scroll's rows again
(vtium's ADR-1310 D6). The maintainer chose it for the demo on 2026-12-01.
The GPU flavour, vtium-demo-gpu-aarch64.cpio.gz, draws with vtium's GPU path
through Mesa's virgl driver, which unkernel offers in a browser with WebGL2.
Its vtium is built with the feature gpu and with HWACCEL=on, so hwaccel is
on by default and the guest's vtium.conf needs no line for it.

The GPU flavour keeps Mesa out of its initramfs. Mesa and the libraries it
loads are 200 MB, and most of it, LLVM above all, is never read while vtium
draws. They go on a second file, vtium-demo-gpu-mesa.erofs, an EROFS image
that the page attaches as unkernel's disk /dev/wda, which unkernel reads
lazily over HTTP Range requests, so a visit downloads only the parts the
guest reads. The image's /init mounts that disk at MESA_MOUNT and then
starts busybox's init, and the image holds a link from each library's name
in the library folder to its file on the disk. Without the disk the links
lead nowhere, and vtium draws with its CPU path, as it does whenever the GPU
path's set-up fails.

The Debian flavour, vtium-demo-debian-aarch64.erofs, is no initramfs. It is
Debian 13's root on an EROFS disk labelled kwroot, which unkernel's base
initramfs mounts as the lower layer of its overlay root (build/root.py). Its
vtium draws with the CPU path, built with the CPU flavour's features.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Flavour:
    # The name make image's FLAVOUR and demo.py's --flavour take.
    name: str
    # The image's file name.
    image: str
    # The features vtium's make install-tree builds the console with.
    features: str
    # The HWACCEL vtium's Makefile is given, or "" for none.
    hwaccel: str = ""
    # The disk image beside the image, or "" for none.
    disk: str = ""
    # The folder under OUT the image is staged in.
    work: str = "work"
    # Whether the image is the Debian root (build/root.py) rather than an
    # initramfs.
    root: bool = False


CPU = Flavour(
    name="cpu",
    image="vtium-demo-aarch64.cpio.gz",
    features="images bidi filters scroll-pan",
)

GPU = Flavour(
    name="gpu",
    image="vtium-demo-gpu-aarch64.cpio.gz",
    features="images bidi filters gpu",
    hwaccel="on",
    disk="vtium-demo-gpu-mesa.erofs",
    work="work-gpu",
)

DEBIAN = Flavour(
    name="debian",
    image="vtium-demo-debian-aarch64.erofs",
    features=CPU.features,
    work="work-debian",
    root=True,
)

FLAVOURS = {f.name: f for f in (CPU, GPU, DEBIAN)}


def named(name):
    """The flavour named name. An unknown name raises KeyError with the
    names there are."""
    try:
        return FLAVOURS[name]
    except KeyError:
        raise KeyError(f"no flavour {name}; the flavours are {', '.join(FLAVOURS)}") from None
