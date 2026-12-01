"""The pinned inputs: reading pins.tsv, fetching each input and checking it.

Each input is downloaded into a folder of its own under the downloads
folder, named for the input and its SHA-256, and is used only once its
SHA-256 matches its row. A later build finds it there, checks it again and
makes no network request. A download whose SHA-256 differs stops the build
and is never unpacked.

A Debian package is unpacked by reading its data archive with Python's own
ar and tar readers. A member whose path is absolute or climbs out with ..
stops the build, and so does one that would write or copy through a link.
Nothing downloaded runs on this machine.
"""

import hashlib
import io
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass


@dataclass
class Pin:
    kind: str
    name: str
    version: str
    url: str
    sha256: str
    licence: str
    source: str
    # The archive's other address, for a Debian package the main archive no
    # longer serves.
    fallback: str = ""


class PinError(Exception):
    pass


def read_settings(path):
    """The settings rows of pins.tsv, the rows of two columns: name ->
    value."""
    settings = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            cols = line.rstrip("\n").split("\t")
            if len(cols) == 2 and not cols[0].startswith("#"):
                settings[cols[0]] = cols[1]
    return settings


def read_pins(path, vtium_pins=None):
    """Reads pins.tsv into a dict of Pin by name. A vtium row takes its
    version, URL and SHA-256 from the arm64 row of vtium's tools/arm/pin.tsv,
    vtium_pins, and its source column names the source package's folder on
    the snapshot, to which the version is added."""
    settings = read_settings(path)
    pins = {}
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) == 2:
                continue
            if len(cols) != 7:
                raise PinError(f"{path}:{n}: a row has 2 or 7 columns, this one {len(cols)}")
            pin = Pin(*cols)
            if pin.name in pins:
                raise PinError(f"{path}:{n}: {pin.name} is pinned twice")
            pins[pin.name] = pin
    archive = settings.get("archive", "").rstrip("/")
    snapshot = settings.get("snapshot", "").rstrip("/")
    vtium_rows = read_vtium_pins(vtium_pins) if vtium_pins else {}
    for pin in pins.values():
        if pin.kind == "vtium":
            if pin.name not in vtium_rows:
                raise PinError(f"vtium's {vtium_pins} pins no arm64 {pin.name}")
            pin.version, pool, pin.sha256 = vtium_rows[pin.name]
            pin.url = f"{archive}/{pool}"
            # The source package's version: a binary-only rebuild, +bN,
            # has the source of the version without it.
            pin.source = f"{pin.source.rstrip('/')}/{re.sub(r'[+]b[0-9]+$', '', pin.version)}/"
        elif pin.kind not in ("deb", "file"):
            raise PinError(f"{path}: {pin.name} has the kind {pin.kind}, not deb, vtium or file")
        if pin.kind in ("deb", "vtium") and pin.url.startswith(archive + "/"):
            pin.fallback = snapshot + pin.url[len(archive):]
    return pins


def read_vtium_pins(path):
    """vtium's arm64 deb rows: name -> (version, pool path, SHA-256)."""
    rows = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            cols = line.rstrip("\n").split("\t")
            if len(cols) == 6 and cols[0] == "deb" and cols[1] == "arm64":
                rows[cols[2]] = (cols[3], cols[5], cols[4])
    return rows


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(pin, downloads):
    """The path of pin's checked download, fetched into a folder of its own
    when it is not there yet."""
    folder = os.path.join(downloads, f"{pin.name}-{pin.sha256[:16]}")
    path = os.path.join(folder, pin.url.rsplit("/", 1)[-1])
    if os.path.isfile(path) and sha256_of(path) == pin.sha256:
        return path
    os.makedirs(downloads, exist_ok=True)
    work = tempfile.mkdtemp(prefix=f".{pin.name}.", dir=downloads)
    try:
        part = os.path.join(work, "part")
        tried = []
        for url in [pin.url] + ([pin.fallback] if pin.fallback else []):
            tried.append(url)
            done = subprocess.run(
                ["curl", "-fsSL", "--retry", "3", "-o", part, url]
            ).returncode == 0
            if not done:
                print(f"fetch: {pin.name}: not fetched from {url}", file=sys.stderr)
                continue
            got = sha256_of(part)
            if got != pin.sha256:
                raise PinError(
                    f"{pin.name}: the file from {url} has the SHA-256 {got}, "
                    f"and pins.tsv pins {pin.sha256}"
                )
            break
        else:
            raise PinError(f"{pin.name}: the download failed from {' and '.join(tried)}")
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        os.rename(part, path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return path


def _safe_member(name, where):
    parts = name.split("/")
    if name.startswith("/") or ".." in parts:
        raise PinError(f"{where}: the member {name} leaves the archive's folder")
    return "/".join(p for p in parts if p not in ("", "."))


def inside(path, folder):
    """Whether path, with every link on its way resolved, is folder or lies
    inside it."""
    real, top = os.path.realpath(path), os.path.realpath(folder)
    return real == top or real.startswith(top + os.sep)


def unpack_deb(deb, dest):
    """Unpacks the data archive of the Debian package deb into dest, which
    must not exist yet. Hard links become copies, and symlinks stay links.

    Nothing is written or read through a link: a member's folder must lie
    inside dest once its links are resolved, a member that names an entry
    an earlier member made stops the unpacking, unless both are the same
    folder, and a hard link must name a regular file inside dest that is
    not a link."""
    data = _deb_member(deb, "data.tar")
    os.makedirs(dest)
    with tarfile.open(fileobj=io.BytesIO(data[1]), mode=f"r:{data[0]}") as tar:
        unpack_members(tar, dest, deb)


def unpack_members(tar, dest, where, owners=None, strict=False):
    """Unpacks the members of the open tar archive tar into the folder
    dest, as unpack_deb does, where names the archive in messages. A
    device node or fifo is left out, unless strict is set, when it stops
    the unpacking.

    With owners, a dict, each member's owner and mode are recorded in it as
    path -> (mode, uid, gid), and the files on disk are left writable by
    their owner, so that the root's packer, not the file system, gives the
    owners and modes. With strict, every folder of a member must be a
    folder of dest and not a link, so that dest may already hold a tree
    with links of its own, such as the Debian root's bin -> usr/bin, and no
    member is written through one."""
    top = os.path.realpath(dest)
    for m in tar.getmembers():
        rel = _safe_member(m.name, where)
        if not rel:
            if owners is not None and m.isdir():
                owners["."] = (m.mode & 0o7777, m.uid, m.gid)
            continue
        out = os.path.join(dest, rel)
        if not inside(os.path.dirname(out), dest):
            raise PinError(f"{where}: the member {m.name} would be written outside the package's folder")
        if strict and os.path.realpath(os.path.dirname(out)) != os.path.join(top, os.path.dirname(rel)).rstrip("/"):
            raise PinError(f"{where}: the member {m.name} would be written through a link")
        if os.path.lexists(out) and not (m.isdir() and os.path.isdir(out) and not os.path.islink(out)):
            raise PinError(f"{where}: the member {m.name} names an entry that is already there")
        if m.isdir():
            os.makedirs(out, exist_ok=True)
        elif m.issym():
            os.makedirs(os.path.dirname(out), exist_ok=True)
            os.symlink(m.linkname, out)
        elif m.islnk():
            target = os.path.join(dest, _safe_member(m.linkname, where))
            if os.path.islink(target) or not os.path.isfile(target) or not inside(target, dest):
                raise PinError(f"{where}: the hard link {m.name} names {m.linkname}, "
                               "which is not a file of the package")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copyfile(target, out)
            os.chmod(out, m.mode & 0o777 | (0o600 if owners is not None else 0))
        elif m.isreg():
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with tar.extractfile(m) as src, open(out, "xb") as f:
                shutil.copyfileobj(src, f)
            os.chmod(out, m.mode & 0o777 | (0o600 if owners is not None else 0))
        elif strict:
            raise PinError(f"{where}: the member {m.name} is a device or a fifo, which the builder does not unpack")
        else:
            # Device nodes and fifos are left out; no package here has one.
            continue
        if owners is not None:
            owners[rel] = (m.mode & 0o7777, m.uid, m.gid)


def _deb_member(deb, prefix):
    """The compression and bytes of the ar member of deb whose name starts
    with prefix."""
    with open(deb, "rb") as f:
        if f.read(8) != b"!<arch>\n":
            raise PinError(f"{deb} is not an ar archive")
        while True:
            header = f.read(60)
            if len(header) < 60:
                break
            name = header[:16].decode().strip().rstrip("/")
            size = int(header[48:58])
            body = f.read(size)
            if size % 2:
                f.read(1)
            if name.startswith(prefix):
                kind = name[len(prefix):]
                if kind == ".xz":
                    return "", lzma.decompress(body)
                if kind == ".gz":
                    return "gz", body
                if kind == "":
                    return "", body
                if kind == ".zst":
                    raise PinError(f"{deb}: {name} is zstd, which Python cannot read")
                raise PinError(f"{deb}: {name} has a compression the builder does not read")
    raise PinError(f"{deb} has no {prefix} member")


def read_zip_member(archive, member):
    """The bytes of member in the zip archive. The member's name is never
    used as a path, so a name that climbs out of the archive is harmless."""
    with zipfile.ZipFile(archive) as z:
        try:
            return z.read(member)
        except KeyError:
            raise PinError(f"{archive} has no member {member}") from None
