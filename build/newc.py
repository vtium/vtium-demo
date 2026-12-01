"""A writer of newc cpio archives, the format the Linux kernel unpacks as an
initramfs, that sets each entry's owner, mode and time itself.

It needs no root and no fakeroot: the owner and mode of each entry come from
the caller, not from the files on disk. Two archives of the same tree are the
same bytes. The entries are sorted by path, so that a folder comes before
what it holds, every entry has the same time, and the inode numbers count up
from 1 in that order. Each regular file is its own entry, with one link.

The format is described in the kernel's
Documentation/driver-api/early-userspace/buffer-format.rst and in cpio(5).
"""

import os
import stat

TRAILER = "TRAILER!!!"


def _header(ino, mode, uid, gid, nlink, mtime, size, rdev_major, rdev_minor, name):
    # namesize counts the name's bytes in UTF-8 and its closing NUL.
    raw = name.encode()
    fields = (ino, mode, uid, gid, nlink, mtime, size, 0, 0, rdev_major, rdev_minor, len(raw) + 1, 0)
    return b"070701" + b"".join(b"%08X" % v for v in fields) + raw + b"\0"


def _pad(n):
    return b"\0" * (-n % 4)


class Entry:
    """One entry: kind is 'dir', 'file', 'link' or 'char'. A file has its
    bytes in data, a link its target, a char device its major and minor."""

    def __init__(self, path, kind, mode, uid=0, gid=0, data=b"", target="", rdev=(0, 0)):
        self.path, self.kind, self.mode = path, kind, mode
        self.uid, self.gid = uid, gid
        self.data, self.target, self.rdev = data, target, rdev


_TYPE = {"dir": stat.S_IFDIR, "file": stat.S_IFREG, "link": stat.S_IFLNK, "char": stat.S_IFCHR}


def sort_key(path):
    return path.split("/")


def write(entries, out, mtime):
    """Writes entries to the binary stream out, sorted by path, with every
    time set to mtime. Returns the number of bytes written."""
    entries = sorted(entries, key=lambda e: sort_key(e.path))
    seen = set()
    written = 0
    for ino, e in enumerate(entries, 1):
        if e.path in seen:
            raise ValueError(f"{e.path} is in the archive twice")
        parent = e.path.rpartition("/")[0]
        if parent and parent not in seen:
            raise ValueError(f"{e.path} comes with no entry for its folder {parent}")
        seen.add(e.path)
        if e.kind == "link":
            body = e.target.encode()
        elif e.kind == "file":
            body = e.data
        else:
            body = b""
        nlink = 2 if e.kind == "dir" else 1
        header = _header(ino, _TYPE[e.kind] | e.mode, e.uid, e.gid, nlink, mtime,
                         len(body), e.rdev[0], e.rdev[1], e.path)
        chunk = header + _pad(len(header)) + body + _pad(len(body))
        out.write(chunk)
        written += len(chunk)
    trailer = _header(0, 0, 0, 0, 1, 0, 0, 0, 0, TRAILER)
    chunk = trailer + _pad(len(trailer))
    out.write(chunk)
    written += len(chunk)
    return written


def read(data):
    """The entries of the newc archive data, in order, as Entry objects with
    the inode and time left out. The tests read the image with it."""
    entries = []
    pos = 0
    while True:
        if data[pos:pos + 6] != b"070701":
            raise ValueError(f"no newc header at byte {pos}")
        f = [int(data[pos + 6 + 8 * i: pos + 14 + 8 * i], 16) for i in range(13)]
        mode, uid, gid, size, rmaj, rmin, namesize = f[1], f[2], f[3], f[6], f[9], f[10], f[11]
        pos += 110
        name = data[pos:pos + namesize - 1].decode()
        pos += namesize
        pos += -pos % 4
        body = data[pos:pos + size]
        pos += size
        pos += -pos % 4
        if name == TRAILER:
            return entries
        kind = {stat.S_IFDIR: "dir", stat.S_IFREG: "file", stat.S_IFLNK: "link",
                stat.S_IFCHR: "char"}[stat.S_IFMT(mode)]
        entries.append(Entry(
            name, kind, stat.S_IMODE(mode), uid, gid,
            data=body if kind == "file" else b"",
            target=body.decode() if kind == "link" else "",
            rdev=(rmaj, rmin),
        ))


def from_tree(root, attrs):
    """The entries for every file, folder and link under root, the root
    itself left out. A regular file is 0755 when its owner may run it and
    0644 otherwise, a folder 0755 and a link 0777, all owned by root, unless
    attrs, a dict of path -> (mode, uid, gid), says otherwise."""
    entries = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            path = os.path.relpath(full, root)
            st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                e = Entry(path, "link", 0o777, target=os.readlink(full))
            elif stat.S_ISDIR(st.st_mode):
                e = Entry(path, "dir", 0o755)
            elif stat.S_ISREG(st.st_mode):
                with open(full, "rb") as f:
                    data = f.read()
                e = Entry(path, "file", 0o755 if st.st_mode & stat.S_IXUSR else 0o644, data=data)
            else:
                raise ValueError(f"{full} is neither a file, a folder nor a link")
            if path in attrs:
                e.mode, e.uid, e.gid = attrs[path]
            entries.append(e)
    return entries
