"""A reader of an EROFS image's tree: each entry's path, kind, mode, owner and
link target, read from the image's inodes and folders, and the volume label.

check_image.py reads each root with it, because fsck.erofs extracts
files as the user who runs it and so cannot show their owners. The file
data comes from fsck.erofs --extract, which also checks that every file
decompresses; this reader leaves compressed data alone.

It reads the on-disk format that the kernel's fs/erofs/erofs_fs.h defines,
as far as a tree needs it: the superblock at byte 1024, compact (32-byte)
and extended (64-byte) inodes, the inline xattr area that follows an inode,
and the folders and links, which mkfs.erofs stores uncompressed, as plain
blocks with the last part inline after the inode.
"""

import stat
import struct

SUPER_OFFSET = 1024
MAGIC = 0xE0F5E1E2
FLAT_PLAIN, FLAT_INLINE = 0, 2
DIRENT = 12


class Entry:
    """One entry of the tree: kind is 'dir', 'file', 'link', 'char' or
    'other', and a link has its target. check_image.py adds a file's bytes
    as data, and the tests make the entries of a small image with it."""

    def __init__(self, path, kind, mode, uid=0, gid=0, target="", data=b""):
        self.path, self.kind, self.mode = path, kind, mode
        self.uid, self.gid, self.target, self.data = uid, gid, target, data


class FormatError(Exception):
    pass


class Image:
    def __init__(self, data):
        self.data = data
        if len(data) < SUPER_OFFSET + 128:
            raise FormatError("the image is shorter than an EROFS superblock")
        sb = data[SUPER_OFFSET:SUPER_OFFSET + 128]
        if struct.unpack_from("<I", sb, 0)[0] != MAGIC:
            raise FormatError("the image has no EROFS superblock at byte 1024")
        self.blkszbits = sb[12]
        self.root_nid = struct.unpack_from("<H", sb, 14)[0]
        self.meta_blkaddr = struct.unpack_from("<I", sb, 40)[0]
        self.label = sb[64:80].rstrip(b"\0").decode()
        self.block = 1 << self.blkszbits

    def inode(self, nid):
        """(mode, uid, gid, size, layout, raw block address, offset of the
        inline data) of the inode nid."""
        at = (self.meta_blkaddr << self.blkszbits) + (nid << 5)
        fmt, xattr_count, mode = struct.unpack_from("<HHH", self.data, at)
        layout = (fmt >> 1) & 0x7
        if fmt & 1:
            size, raw, _ino, uid, gid = struct.unpack_from("<QIIII", self.data, at + 8)
            isize = 64
        else:
            size, _mtime, raw, _ino, uid, gid = struct.unpack_from("<IIIIHH", self.data, at + 8)
            isize = 32
        xattrs = 12 + (xattr_count - 1) * 4 if xattr_count else 0
        return mode, uid, gid, size, layout, raw, at + isize + xattrs

    def body(self, nid):
        """The bytes of an uncompressed inode: a folder or a link."""
        mode, _, _, size, layout, raw, inline = self.inode(nid)
        if layout == FLAT_PLAIN:
            start = raw << self.blkszbits
            return self.data[start:start + size]
        if layout == FLAT_INLINE:
            full = size - size % self.block
            start = raw << self.blkszbits
            return self.data[start:start + full] + self.data[inline:inline + size - full]
        raise FormatError(f"the inode {nid} (mode {mode:o}) has the layout {layout}, "
                          "which this reader does not read")

    def children(self, nid):
        """The (name, nid) of each entry of the folder nid but . and .."""
        body = self.body(nid)
        out = []
        for start in range(0, len(body), self.block):
            blk = body[start:start + self.block]
            first = struct.unpack_from("<H", blk, 8)[0]
            count = first // DIRENT
            for i in range(count):
                child, nameoff = struct.unpack_from("<QH", blk, i * DIRENT)
                end = struct.unpack_from("<H", blk, (i + 1) * DIRENT + 8)[0] if i + 1 < count else len(blk)
                name = blk[nameoff:end].split(b"\0", 1)[0].decode()
                if name not in (".", ".."):
                    out.append((name, child))
        return out

    def entries(self):
        """Every entry of the tree, the root as '.', in path order."""
        out = []

        def walk(nid, path):
            mode, uid, gid, _, _, _, _ = self.inode(nid)
            kind = {stat.S_IFDIR: "dir", stat.S_IFREG: "file", stat.S_IFLNK: "link",
                    stat.S_IFCHR: "char"}.get(stat.S_IFMT(mode), "other")
            target = self.body(nid).decode() if kind == "link" else ""
            out.append(Entry(path, kind, stat.S_IMODE(mode), uid, gid, target))
            if kind == "dir":
                for name, child in sorted(self.children(nid)):
                    walk(child, name if path == "." else f"{path}/{name}")

        walk(self.root_nid, ".")
        return out


def read(path):
    """The Image of the EROFS file at path."""
    with open(path, "rb") as f:
        return Image(f.read())
