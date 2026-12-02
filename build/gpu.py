"""The GPU flavour's own parts: what vtium's GPU path loads of Mesa, which
the GPU flavour's root installs as trixie's packages (root.MESA), and the
guest's vtium.conf as that root carries it (flavours.py says why the
flavour is a root of its own).

vtium opens two libraries by name, through the dynamic loader:
libEGL.so.1, glvnd's, and libgbm.so.1, Mesa's (vtium's
crates/vtium-platform/src/gpu/egl.rs and gbm.rs). glvnd's libEGL finds
Mesa's EGL through the vendor file 50_mesa.json, which names the library
glvnd loads, and libgbm loads its backend from its folder gbm/. Mesa's EGL
and that backend link Mesa's Gallium driver, libgallium-VERSION.so, which
holds the virtio_gpu card's virgl driver, and the driver links LLVM and
the rest. Each library is a file of a Debian package at the path the
package gives it, so the loader finds each by its name in the library
folder; check_image.py's mesa check follows the chain in a built root.
"""

import struct

LIBDIR = "usr/lib/aarch64-linux-gnu"
# The libraries vtium opens.
EGL = f"{LIBDIR}/libEGL.so.1"
GBM = f"{LIBDIR}/libgbm.so.1"
# The vendor file through which glvnd's libEGL finds Mesa's, and the folder
# libgbm loads its backends from, with the backend Mesa's libgbm1 ships.
VENDOR_FILE = "usr/share/glvnd/egl_vendor.d/50_mesa.json"
GBM_BACKEND = f"{LIBDIR}/gbm/dri_gbm.so"
# The folders the dynamic loader looks a library up in, in Debian's
# order: the multiarch folders first. /lib is a link to usr/lib in the
# root, as Debian's /usr is merged.
LOADER_DIRS = (LIBDIR, "lib/aarch64-linux-gnu", "usr/lib", "lib")


# The guest's vtium.conf, and its rule for the Debian root's one display,
# the framebuffer, on which vtium draws with its CPU path. In the GPU root that rule would light the framebuffer beside
# the virtio-gpu card's Virtual-1, so the GPU root's copy turns it off.
VTIUM_CONF = "etc/vtium/vtium.conf"
CPU_RULE = b"display * -> demo\n"
GPU_RULE = b"display * -> off\n"


def vtium_conf(data, die):
    """The GPU root's vtium.conf: data, the guest's, with CPU_RULE, which
    it must hold once, replaced by GPU_RULE."""
    lines = data.splitlines(keepends=True)
    if lines.count(CPU_RULE) != 1:
        die(f"the guest's {VTIUM_CONF} must hold the line {CPU_RULE.decode().strip()!r} once")
    lines[lines.index(CPU_RULE)] = GPU_RULE
    return b"".join(lines)


class ElfError(Exception):
    pass


# The parts of a 64-bit little-endian ELF file that elf_needed reads.
SHT_DYNAMIC = 6
DT_NULL = 0
DT_NEEDED = 1


def elf_needed(data):
    """The libraries a 64-bit little-endian ELF file, data, names as
    NEEDED in its dynamic section, in order: the libraries the loader
    loads with it. A file with no dynamic section names none. A file that
    is not such an ELF file raises ElfError."""
    if data[:4] != b"\x7fELF" or len(data) < 64:
        raise ElfError("not an ELF file")
    if data[4] != 2 or data[5] != 1:
        raise ElfError("not a 64-bit little-endian ELF file")
    shoff, = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum = struct.unpack_from("<HH", data, 0x3A)
    sections = []
    for i in range(shnum):
        at = shoff + i * shentsize
        if at + 64 > len(data):
            raise ElfError("a section header lies past the file's end")
        kind, = struct.unpack_from("<I", data, at + 4)
        offset, size, link = struct.unpack_from("<QQI", data, at + 0x18)
        sections.append((kind, offset, size, link))
    out = []
    for kind, offset, size, link in sections:
        if kind != SHT_DYNAMIC:
            continue
        if link >= len(sections):
            raise ElfError("the dynamic section names no string table")
        _, str_offset, str_size, _ = sections[link]
        strings = data[str_offset:str_offset + str_size]
        for at in range(offset, offset + size - 15, 16):
            tag, value = struct.unpack_from("<qQ", data, at)
            if tag == DT_NULL:
                break
            if tag == DT_NEEDED:
                end = strings.find(b"\0", value)
                if end < 0:
                    raise ElfError("a NEEDED name runs past the string table")
                out.append(strings[value:end].decode("utf-8", "replace"))
    return out
