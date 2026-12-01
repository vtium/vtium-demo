"""The GPU flavour's own files: Mesa's disk, the links to it, and the /init
that mounts it (flavours.py says why the flavour keeps Mesa on a disk).

The disk holds the files of MESA_FILES, from bookworm's Mesa and the
libraries it loads, each at the name the dynamic loader looks it up by:
libEGL from glvnd, which finds Mesa's EGL through the vendor file
50_mesa.json; Mesa's EGL and GBM; the Gallium megadriver under the one name
the virtio-gpu card's driver is looked up by, dri/virtio_gpu_dri.so; and the
libraries those name as NEEDED. Mesa's other drivers, its X11, Wayland and
Vulkan parts and its tools stay out: vtium opens libEGL.so.1 and
libgbm.so.1, on a virtio-gpu card, and nothing else.

The image holds what is small and read at once: the vendor file, each
package's copyright file, the /init, and the links into the disk. Every
file on the disk has a row in the image's licence list, under the path it
has once the disk is mounted.
"""

import os
import shutil
import subprocess
import sys

import fetch

LIBDIR = "usr/lib/aarch64-linux-gnu"
# Where the image's /init mounts the disk.
MESA_MOUNT = "usr/lib/vtium-demo/gpu"
# The image's /init, which the link /init names in this flavour.
INIT = "usr/lib/vtium-demo/gpu-init"
# The disk's label, which the /init does not need and a person reading the
# disk sees.
LABEL = "vtium-mesa"
# The block device the page attaches the disk as: unkernel names its disks
# wda, wdb and on, in the order the page gives them, and the page gives one.
DEVICE = "/dev/wda"

# The files the disk takes from each Debian package: the path in the
# package, then the path on the disk. A link in the package is followed, so
# the disk holds the file it names.
MESA_FILES = {
    "libegl1": [f"{LIBDIR}/libEGL.so.1"],
    "libglvnd0": [f"{LIBDIR}/libGLdispatch.so.0"],
    "libegl-mesa0": [f"{LIBDIR}/libEGL_mesa.so.0"],
    "libgbm1": [f"{LIBDIR}/libgbm.so.1"],
    "libglapi-mesa": [f"{LIBDIR}/libglapi.so.0"],
    "libgl1-mesa-dri": [f"{LIBDIR}/dri/virtio_gpu_dri.so"],
    "libdrm2": [f"{LIBDIR}/libdrm.so.2"],
    "libdrm-amdgpu1": [f"{LIBDIR}/libdrm_amdgpu.so.1"],
    "libdrm-nouveau2": [f"{LIBDIR}/libdrm_nouveau.so.2"],
    "libdrm-radeon1": [f"{LIBDIR}/libdrm_radeon.so.1"],
    "libllvm15": [f"{LIBDIR}/libLLVM-15.so.1"],
    "libz3-4": [f"{LIBDIR}/libz3.so.4"],
    "libicu72": [f"{LIBDIR}/libicuuc.so.72", f"{LIBDIR}/libicudata.so.72"],
    "libxml2": [f"{LIBDIR}/libxml2.so.2"],
    "libstdc++6": [f"{LIBDIR}/libstdc++.so.6"],
    "libedit2": [f"{LIBDIR}/libedit.so.2"],
    "libbsd0": [f"{LIBDIR}/libbsd.so.0"],
    "libmd0": [f"{LIBDIR}/libmd.so.0"],
    "libffi8": [f"{LIBDIR}/libffi.so.8"],
    "libelf1": [f"{LIBDIR}/libelf.so.1"],
    "libsensors5": [f"{LIBDIR}/libsensors.so.5"],
    "libexpat1": ["lib/aarch64-linux-gnu/libexpat.so.1"],
    "liblzma5": ["lib/aarch64-linux-gnu/liblzma.so.5"],
    "zlib1g": ["lib/aarch64-linux-gnu/libz.so.1"],
    "libzstd1": [f"{LIBDIR}/libzstd.so.1"],
    "libwayland-client0": [f"{LIBDIR}/libwayland-client.so.0"],
    "libwayland-server0": [f"{LIBDIR}/libwayland-server.so.0"],
    "libx11-xcb1": [f"{LIBDIR}/libX11-xcb.so.1"],
    "libxau6": [f"{LIBDIR}/libXau.so.6"],
    "libxdmcp6": [f"{LIBDIR}/libXdmcp.so.6"],
    "libxcb1": [f"{LIBDIR}/libxcb.so.1"],
    "libxcb-dri2-0": [f"{LIBDIR}/libxcb-dri2.so.0"],
    "libxcb-dri3-0": [f"{LIBDIR}/libxcb-dri3.so.0"],
    "libxcb-present0": [f"{LIBDIR}/libxcb-present.so.0"],
    "libxcb-randr0": [f"{LIBDIR}/libxcb-randr.so.0"],
    "libxcb-sync1": [f"{LIBDIR}/libxcb-sync.so.1"],
    "libxcb-xfixes0": [f"{LIBDIR}/libxcb-xfixes.so.0"],
    "libxshmfence1": [f"{LIBDIR}/libxshmfence.so.1"],
}

# The vendor file through which glvnd's libEGL finds Mesa's.
VENDOR_FILE = ("libegl-mesa0", "usr/share/glvnd/egl_vendor.d/50_mesa.json")

INIT_SCRIPT = f"""#!/bin/sh
# The GPU image's /init. It mounts the disk that holds Mesa and the
# libraries it loads at /{MESA_MOUNT}, where the links in /{LIBDIR} lead,
# and then starts busybox's init. Without the disk the links lead nowhere,
# and vtium draws with its CPU path. vtium-demo's builder wrote this file.
bb=/usr/bin/busybox
$bb mount -t devtmpfs devtmpfs /dev
if ! $bb mount -t erofs -o ro {DEVICE} /{MESA_MOUNT}; then
    echo "gpu-init: no Mesa disk at {DEVICE}, so vtium draws with its CPU path" > /dev/console
fi
$bb umount /dev
exec $bb init
""".encode()


# The guest's vtium.conf, and its rule for the CPU image's one display, the
# framebuffer. In the GPU image that rule would light the framebuffer beside
# the virtio-gpu card's Virtual-1, so the GPU image's copy turns it off.
VTIUM_CONF = "etc/vtium/vtium.conf"
CPU_RULE = b"display * -> demo\n"
GPU_RULE = b"display * -> off\n"


def vtium_conf(data, die):
    """The GPU image's vtium.conf: data, the guest's, with CPU_RULE, which
    it must hold once, replaced by GPU_RULE."""
    lines = data.splitlines(keepends=True)
    if lines.count(CPU_RULE) != 1:
        die(f"the guest's {VTIUM_CONF} must hold the line {CPU_RULE.decode().strip()!r} once")
    lines[lines.index(CPU_RULE)] = GPU_RULE
    return b"".join(lines)


def disk_path(inner):
    """The path a file of MESA_FILES has on the disk: its path under the
    library folder."""
    for top in (LIBDIR + "/", "lib/aarch64-linux-gnu/"):
        if inner.startswith(top):
            return inner[len(top):]
    raise ValueError(f"{inner} is not in a library folder")


def links(files):
    """The image's links into the disk: for each file on the disk, the
    link at its name in the library folder, and its target. A file in a
    subfolder, such as dri/virtio_gpu_dri.so, gets a link for the folder."""
    out = {}
    for rel in files:
        top = rel.split("/", 1)[0]
        out[f"{LIBDIR}/{top}"] = os.path.relpath(f"{MESA_MOUNT}/{top}", LIBDIR)
    return sorted(out.items())


def stage_disk(disk, image, pins, inputs_dir, downloads, die):
    """Stages the disk's files in the Stage disk, and in the Stage image the
    vendor file, each package's copyright file, the links into the disk and
    the /init."""
    for name, files in MESA_FILES.items():
        pin = pins.get(name)
        if pin is None:
            die(f"build/pins.tsv pins no {name}, which the GPU flavour's disk takes files from")
        unpacked = os.path.join(inputs_dir, name)
        shutil.rmtree(unpacked, ignore_errors=True)
        fetch.unpack_deb(fetch.fetch(pin, downloads), unpacked)
        for inner in files:
            path = os.path.join(unpacked, inner)
            if not os.path.lexists(path):
                die(f"{name} {pin.version} has no {inner}")
            disk.file(path, disk_path(inner), name, follow=True, within=unpacked)
        if name == VENDOR_FILE[0]:
            image.file(os.path.join(unpacked, VENDOR_FILE[1]), VENDOR_FILE[1], name, within=unpacked)
        doc = os.path.join(unpacked, "usr/share/doc", name)
        if os.path.islink(doc):
            # libstdc++6's folder is a link to gcc-12-base's, which the
            # CPU flavour's image takes already.
            image.link(f"usr/share/doc/{name}", os.readlink(doc), name)
        else:
            image.file(os.path.join(doc, "copyright"), f"usr/share/doc/{name}/copyright", name,
                       within=unpacked)
    for rel, target in links(disk.files()):
        image.link(rel, target, "vtium-demo")
    os.makedirs(image.path(MESA_MOUNT), exist_ok=True)
    image.data(INIT, INIT_SCRIPT, "vtium-demo", mode=0o755)


def disk_rows(disk):
    """The disk's files as the image's licence list names them: (path in
    the image once the disk is mounted, component)."""
    return [(f"{MESA_MOUNT}/{rel}", disk.component[rel]) for rel in disk.files()]


def pack_disk(root, path, mtime):
    """Packs the folder root as the EROFS image path: compressed with
    microLZMA, which unkernel's kernel reads, every entry owned by root and
    dated mtime, and the same bytes from the same files. mkfs.erofs comes
    from erofs-utils."""
    part = path + ".part"
    cmd = ["mkfs.erofs", "--quiet", "-zlzma", "-C65536", f"-T{mtime}", "--all-root",
           "-U", "00000000-0000-0000-0000-000000000000", f"-L{LABEL}", part, root]
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError:
        print("demo: the GPU flavour's disk needs mkfs.erofs, from erofs-utils", file=sys.stderr)
        sys.exit(1)
    os.rename(part, path)
