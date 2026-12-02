"""The site's copy of Debian: the packages the review needs, served beside
the page, and the apt lists the Debian root carries for them.

    mirror.py --out DIR [--copy DIR]

The page answers the guest's plain HTTP to deb.debian.org with the site's
copy, through unkernel's fetch routes, so apt in the guest installs from the
site and from nowhere else. The copy is a Debian archive with one suite and
seven packages:

    apt/debian/dists/trixie/InRelease          Debian's own, signed by Debian
    apt/debian/dists/trixie/main/binary-ARCH/Packages.xz
                                               Debian's own indexes, for
                                               arm64 and all, under their names
                                               and under by-hash/SHA256/,
                                               where apt fetches them
    apt/debian/pool/...                        the seven packages, at the
                                               paths the indexes give them
    apt/licences.tsv                           the licence of each package

The indexes list all of Debian, so apt knows every package, and a package
the copy lacks fails to download. apt checks Debian's signature on InRelease
with the Debian archive keyring the root already has, so the demo keeps no
key of its own.

Every input is pinned and checked before it is used:

- InRelease is a file row of build/root.tsv, fetched from the snapshot that
  root.tsv's settings name, and its signature must be a good one by `key`,
  the Debian archive key, as build/resolve checks it. gpg reads only the
  signed text, so nothing outside the signature counts.
- Each Packages.xz is fetched from the same snapshot and must have the
  SHA-256 that InRelease gives it, and the index it unpacks to the SHA-256
  and size InRelease gives that.
- Each package is a deb row of root.tsv, fetched by build/fetch.py, which
  refuses a file whose SHA-256 differs from its row. The row's version,
  SHA-256 and pool path must also be the ones the arm64 index gives the
  package, so apt in the guest accepts the file, and every package a package
  depends on or recommends must be in the copy too.

The Debian root carries the same InRelease and the two indexes, unpacked, in
/var/lib/apt/lists, where apt-get update would leave them, and a
debian.sources that names this one suite, so apt in the guest knows the
packages with no apt-get update (stage_lists).

The VM flavour's root boots in a virtual machine, where no page routes
deb.debian.org to a copy. Its apt fetches from Debian's snapshot at the
date root.tsv's settings name (snapshot), the archive this InRelease came
from, so the packages it installs are the ones of the root's own date, and
the review's offer installs the same seven packages. It carries the same
InRelease with the amd64 and all indexes, as apt names them for the
snapshot's address, and a debian.sources that names the snapshot. The
address is plain HTTP, as apt checks Debian's signature and trixie-slim has
no certificates for HTTPS.
"""

import argparse
import hashlib
import lzma
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fetch  # noqa: E402

PINS = os.path.join(HERE, "root.tsv")
# The packages the review's pages need (vtium's ADR-1511 D7), each a deb
# row of root.tsv.
PACKAGES = ("fonts-dejavu-mono", "fonts-dejavu-core", "fonts-noto-core", "fonts-noto-mono",
            "fonts-noto-cjk", "fonts-noto-color-emoji", "fonts-jetbrains-mono")
# The file row of root.tsv that pins the suite's InRelease.
INRELEASE = "debian-trixie-inrelease"
COMPONENT = "main"
ARCHES = ("arm64", "all")
# The host the guest's apt fetches from, which the page routes to the copy,
# and the copy's folder in the site, whose debian/ is the archive's root.
HOST = "deb.debian.org"
ARCHIVE = "debian"
FOLDER = "apt"
LICENCES = "licences.tsv"
# Where the root carries apt's lists and sources.
LISTS = "var/lib/apt/lists"
SOURCES = "etc/apt/sources.list.d/debian.sources"
KEYRING = "/usr/share/keyrings/debian-archive-keyring.pgp"


@dataclass(frozen=True)
class Apt:
    """Where a root's apt fetches from: the address its debian.sources
    names, and the machines whose indexes the root carries as apt's
    lists."""
    uri: str
    arches: tuple
    # The page routes the address to the site's copy.
    copy: bool = False

    def prefix(self, suite):
        """The start of the names apt gives the lists of suite at uri in
        /var/lib/apt/lists: the address without its scheme, each / an _."""
        return self.uri.split("://", 1)[1].rstrip("/").replace("/", "_") + f"_dists_{suite}_"


# The browser's roots: deb.debian.org, which the page routes to the copy.
COPY = Apt(f"http://{HOST}/{ARCHIVE}", ARCHES, copy=True)


def snapshot(settings, arch):
    """The VM root's apt: Debian's snapshot that root.tsv's settings name,
    over plain HTTP, with the indexes of the machine arch and of all."""
    return Apt(settings["snapshot"].rstrip("/").replace("https://", "http://", 1), (arch, "all"))


# The status line of gpg for a good signature: the signing key's
# fingerprint, and last the fingerprint of its primary key.
VALIDSIG = re.compile(r"^\[GNUPG:\] VALIDSIG ([0-9A-F]{40}) .* ([0-9A-F]{40})$", re.M)


class MirrorError(Exception):
    pass


def index_path(arch, name="Packages.xz"):
    return f"{COMPONENT}/binary-{arch}/{name}"


def verify_release(inrelease, key, gnupghome):
    """The signed text of inrelease, a clearsigned InRelease, when one of
    its signatures is a good one by key, the fingerprint of a primary key
    in the keyring gnupghome. Raises MirrorError otherwise. InRelease
    carries other signatures too, whose keys the keyring may lack; the
    status line of key's own is the verdict, as in build/resolve."""
    with tempfile.TemporaryDirectory() as tmp:
        status, text = os.path.join(tmp, "status"), os.path.join(tmp, "Release")
        subprocess.run(["gpg", "--batch", "--no-auto-key-retrieve", "--status-file", status,
                        "--output", text, "--decrypt", inrelease],
                       env=dict(os.environ, GNUPGHOME=gnupghome), capture_output=True)
        with open(status, encoding="utf-8") as f:
            lines = f.read()
        good = {primary for _, primary in VALIDSIG.findall(lines)}
        if key.upper() not in good:
            raise MirrorError(f"{inrelease} carries no good signature by {key}")
        with open(text, encoding="utf-8") as f:
            return f.read()


def release_field(release, name):
    found = re.search(rf"^{name}: *(.*)$", release, re.M)
    return found.group(1).strip() if found else None


def release_files(release):
    """The SHA256 section of a Release file: path -> (sha256, size)."""
    out, inside = {}, False
    for line in release.splitlines():
        if line.startswith("SHA256:"):
            inside = True
        elif not line.startswith(" "):
            inside = False
        elif inside:
            sha, size, path = line.split()
            out[path] = (sha, int(size))
    return out


def stanzas(text):
    """The stanzas of a Packages index, each as a dict of its fields."""
    out = []
    for block in re.split(r"\n\n+", text.strip("\n")):
        fields, last = {}, None
        for line in block.split("\n"):
            if line[:1] in (" ", "\t") and last:
                fields[last] += "\n" + line
            elif ":" in line:
                last, _, value = line.partition(":")
                fields[last] = value.strip()
        if fields:
            out.append(fields)
    return out


def depends(fields):
    """Each dependency group of a package, its Pre-Depends, Depends and
    Recommends, as the list of the package names it allows."""
    groups = []
    for name in ("Pre-Depends", "Depends", "Recommends"):
        for group in (fields.get(name) or "").split(","):
            names = [re.split(r"[ (:\[]", alt.strip(), maxsplit=1)[0] for alt in group.split("|")]
            if any(names):
                groups.append([n for n in names if n])
    return groups


class Mirror:
    """The checked inputs of the copy: the InRelease file and its signed
    text, each index as Packages.xz and unpacked, and each package's file
    and its stanza in the arm64 index."""

    def __init__(self, settings, inrelease, release, indexes, packages):
        self.settings = settings
        self.suite = settings["suite"]
        self.inrelease = inrelease
        self.release = release
        # arch -> (Packages.xz path, its sha256, unpacked bytes)
        self.indexes = indexes
        # name -> (pin, deb path, stanza)
        self.packages = packages

    def dists(self):
        return f"{ARCHIVE}/dists/{self.suite}"

    def site_files(self):
        """The copy in the site: path under the site -> the file it is."""
        out = {f"{FOLDER}/{self.dists()}/InRelease": self.inrelease}
        for arch, (path, sha, _) in self.indexes.items():
            out[f"{FOLDER}/{self.dists()}/{index_path(arch)}"] = path
            out[f"{FOLDER}/{self.dists()}/{index_path(arch, 'by-hash/SHA256/' + sha)}"] = path
        for _, deb, fields in self.packages.values():
            out[f"{FOLDER}/{ARCHIVE}/{fields['Filename']}"] = deb
        return out

    def licences(self):
        """The copy's licence list, apt/licences.tsv."""
        head = ("# The licence of each Debian package this site's copy of Debian serves, as its\n"
                "# copyright file in /usr/share/doc states it. The columns: the package, its\n"
                "# version, its licence, and its file in the copy.\n")
        rows = [f"{name}\t{pin.version}\t{pin.licence}\t{ARCHIVE}/{fields['Filename']}\n"
                for name, (pin, _, fields) in sorted(self.packages.items())]
        return (head + "".join(rows)).encode()

    def bytes(self):
        """The bytes a visitor downloads to install every package of the copy."""
        return sum(int(fields["Size"]) for _, _, fields in self.packages.values())

    def lists(self, apt=COPY):
        """apt's lists for apt's address, as apt-get update leaves them for
        the sources of sources(apt): name in /var/lib/apt/lists -> bytes."""
        if tuple(self.indexes) != tuple(apt.arches):
            raise MirrorError(f"the lists for {apt.uri} need the indexes of {', '.join(apt.arches)}, "
                              f"and gather fetched {', '.join(self.indexes)}")
        prefix = apt.prefix(self.suite)
        with open(self.inrelease, "rb") as f:
            out = {prefix + "InRelease": f.read()}
        for arch, (_, _, data) in self.indexes.items():
            out[prefix + index_path(arch, "Packages").replace("/", "_")] = data
        return out

    def sources(self, apt=COPY):
        """The root's debian.sources: the copy's one suite and component,
        or for the snapshot the same suite and component at its address."""
        if not apt.copy:
            return (
                "# Debian's snapshot of the date this root was built from, which keeps every\n"
                "# package of that date, so apt installs the versions the root's own packages\n"
                "# come from. apt checks Debian's own signature on it.\n"
                "Types: deb\n"
                f"URIs: {apt.uri}\n"
                f"Suites: {self.suite}\n"
                f"Components: {COMPONENT}\n"
                f"Signed-By: {KEYRING}\n"
            ).encode()
        return (
            "# The demo's page answers the guest's plain HTTP to deb.debian.org with its\n"
            "# site's copy of Debian, which serves this suite as Debian's snapshot below\n"
            "# has it and only the packages vtium's review needs, so this is the one\n"
            "# suite apt reads. apt checks Debian's own signature on it.\n"
            "Types: deb\n"
            f"# {self.settings['snapshot'].replace('https://', 'http://', 1)}\n"
            f"URIs: http://{HOST}/{ARCHIVE}\n"
            f"Suites: {self.suite}\n"
            f"Components: {COMPONENT}\n"
            f"Signed-By: {KEYRING}\n"
        ).encode()


def receive_key(key, gnupghome):
    """Fetches key into the keyring gnupghome from a key server, unless the
    keyring has it, as build/resolve does."""
    env = dict(os.environ, GNUPGHOME=gnupghome)
    os.makedirs(gnupghome, mode=0o700, exist_ok=True)
    if subprocess.run(["gpg", "--batch", "--list-keys", key], env=env, capture_output=True).returncode:
        subprocess.run(["gpg", "--batch", "--keyserver", "hkps://keyserver.ubuntu.com", "--recv-keys", key],
                       env=env, check=True)


def gather(downloads, pins_path=PINS, gnupghome=None, arches=ARCHES):
    """Fetches and checks the copy's inputs, and returns them as a Mirror
    with the indexes of arches, the first of which gives the packages'
    records. gnupghome is the keyring that holds the archive key, by
    default DOWNLOADS/gnupg, which receives the key when it lacks it."""
    settings = fetch.read_settings(pins_path)
    for name in ("snapshot", "suite", "key"):
        if not settings.get(name):
            raise MirrorError(f"{pins_path} names no {name}")
    settings["snapshot"] = settings["snapshot"].rstrip("/")
    pins = fetch.read_pins(pins_path)
    if INRELEASE not in pins:
        raise MirrorError(f"{pins_path} pins no {INRELEASE}")
    if gnupghome is None:
        gnupghome = os.path.join(downloads, "gnupg")
        receive_key(settings["key"], gnupghome)
    inrelease = fetch.fetch(pins[INRELEASE], downloads)
    release = verify_release(inrelease, settings["key"], gnupghome)
    if release_field(release, "Codename") != settings["suite"]:
        raise MirrorError(f"{inrelease} is {release_field(release, 'Codename')}'s, not {settings['suite']}'s")
    files = release_files(release)

    indexes = {}
    for arch in arches:
        listed, plain = files.get(index_path(arch)), files.get(index_path(arch, "Packages"))
        if not listed or not plain:
            raise MirrorError(f"{inrelease} lists no {index_path(arch)} or no {index_path(arch, 'Packages')}")
        pin = fetch.Pin("file", f"debian-{settings['suite']}-{arch}-packages", "-",
                        f"{settings['snapshot']}/dists/{settings['suite']}/{index_path(arch)}",
                        listed[0], "-", "-")
        path = fetch.fetch(pin, downloads)
        with open(path, "rb") as f:
            data = lzma.decompress(f.read())
        if hashlib.sha256(data).hexdigest() != plain[0] or len(data) != plain[1]:
            raise MirrorError(f"{path} unpacks to an index whose SHA-256 or size differs from InRelease's")
        indexes[arch] = (path, listed[0], data)

    index = {s.get("Package"): s for s in stanzas(indexes[arches[0]][2].decode("utf-8"))}
    packages = {}
    for name in PACKAGES:
        pin = pins.get(name)
        if pin is None or pin.kind != "deb":
            raise MirrorError(f"{pins_path} has no deb row for {name}")
        fields = index.get(name)
        if fields is None:
            raise MirrorError(f"{settings['suite']}'s {arches[0]} index has no {name}")
        if (pin.version, pin.sha256) != (fields.get("Version"), fields.get("SHA256")) \
                or not pin.url.endswith("/" + fields.get("Filename", "")):
            raise MirrorError(f"{name}: {pins_path} pins {pin.version} with the SHA-256 {pin.sha256} at "
                              f"{pin.url}, and the index has {fields.get('Version')} with "
                              f"{fields.get('SHA256')} at {fields.get('Filename')}")
        packages[name] = (pin, fetch.fetch(pin, downloads), fields)
    for name, (_, _, fields) in packages.items():
        for group in depends(fields):
            if not set(group) & set(PACKAGES):
                raise MirrorError(f"{name} needs {' or '.join(group)}, which the copy does not serve")
    return Mirror(settings, inrelease, release, indexes, packages)


def write_copy(mirror, dest):
    """Writes the copy into the folder dest, which must not exist yet."""
    os.makedirs(dest)
    for rel, src in sorted(mirror.site_files().items()):
        path = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(src, path)
    with open(os.path.join(dest, FOLDER, LICENCES), "wb") as f:
        f.write(mirror.licences())


def stage_lists(stage, mirror, replace, apt=COPY):
    """Stages apt's lists for apt's address into the root, and puts its
    debian.sources in place of Debian's with replace(rel, data). Their
    component is the InRelease pin, whose row gives their licence."""
    for name, data in sorted(mirror.lists(apt).items()):
        stage.data(f"{LISTS}/{name}", data, INRELEASE)
    replace(SOURCES, mirror.sources(apt))


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--out", required=True, help="the folder whose downloads/ holds the inputs")
    p.add_argument("--copy", help="write the copy into this folder, which must not exist yet")
    args = p.parse_args()
    try:
        m = gather(os.path.join(args.out, "downloads"))
        if args.copy:
            write_copy(m, args.copy)
    except (MirrorError, fetch.PinError, OSError, lzma.LZMAError, subprocess.CalledProcessError) as err:
        print(f"mirror: {err}", file=sys.stderr)
        sys.exit(1)
    print(f"mirror: {m.suite} at {m.settings['snapshot']}, {len(m.packages)} packages, "
          f"{m.bytes()} bytes to download")


if __name__ == "__main__":
    main()
