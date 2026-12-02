"""A small Debian archive for the tests of build/mirror.py and build/pages.py,
signed by a key made for the tests, on file: URLs, with a pin file in
build/root.tsv's format that pins it.

gpg makes the key once per test run, in a keyring of its own, and the
keyring of the archive key a test checks against holds only that key's
public half. A second key, which the pin file does not name, signs an
InRelease that the checks must refuse.
"""

import atexit
import hashlib
import lzma
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
import mirror  # noqa: E402
import root as rootfs  # noqa: E402

GPG = shutil.which("gpg")
SUITE = "trixie"
_keys = {}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _gpg(home, *args, data=None):
    return subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", *args],
                          env=dict(os.environ, GNUPGHOME=home), input=data, capture_output=True, check=True)


def keys():
    """(secret keyring, public keyring, fingerprint of the archive key,
    fingerprint of the other key), made once."""
    if not _keys:
        top = tempfile.mkdtemp(prefix="vtium-demo-gpg-")
        atexit.register(shutil.rmtree, top, True)
        secret, public = os.path.join(top, "s"), os.path.join(top, "p")
        os.mkdir(secret, 0o700)
        os.mkdir(public, 0o700)
        fprs = []
        for uid in ("archive <archive@example.invalid>", "other <other@example.invalid>"):
            _gpg(secret, "--quick-gen-key", uid, "ed25519", "sign", "never")
            out = _gpg(secret, "--with-colons", "--list-keys", uid).stdout.decode()
            fprs.append(next(line.split(":")[9] for line in out.splitlines() if line.startswith("fpr:")))
        _gpg(public, "--import", data=_gpg(secret, "--export", fprs[0]).stdout)
        for home in (secret, public):
            atexit.register(subprocess.run, ["gpgconf", "--kill", "gpg-agent"],
                            env=dict(os.environ, GNUPGHOME=home), capture_output=True)
        _keys.update(secret=secret, public=public, archive=fprs[0], other=fprs[1])
    return _keys


def stanza(name, version, filename, data, depends=None, source=None):
    lines = [f"Package: {name}"]
    if source:
        lines.append(f"Source: {source}")
    lines += [f"Version: {version}", "Architecture: all"]
    if depends:
        lines.append(f"Depends: {depends}")
    lines += [f"Filename: {filename}", f"Size: {len(data)}", f"SHA256: {sha(data)}", "Description: a font"]
    return "\n".join(lines) + "\n"


class Archive:
    """The archive, in folder: settings that a test may change before
    make(), which writes the archive and its pin file, self.pins."""

    def __init__(self, folder):
        self.folder = folder
        self.pins = os.path.join(folder, "root.tsv")
        self.served = os.path.join(folder, "served")
        self.debs = {name: f"!<arch>\n{name} deb\n".encode() for name in mirror.PACKAGES}
        self.depends = {"fonts-dejavu-core": "fonts-dejavu-mono", "fonts-noto-core": "fonts-noto-mono"}
        # Changes a test makes: the key that signs, a pinned SHA-256 that
        # differs from the index's, the file served in place of a deb, the
        # signed text changed after signing, and a Packages.xz other than
        # the one InRelease names. source gives a package's record a Source
        # field, and pin_source pins a source other than the one its record
        # gives.
        self.source = {}
        self.pin_source = {}
        self.signer = "archive"
        self.pin_sha = {}
        self.served_deb = {}
        self.tamper = None
        self.packages_xz = {}

    def filename(self, name):
        return f"pool/main/f/{name}/{name}_1.0-1_all.deb"

    def make(self):
        k = keys()
        dists = os.path.join(self.served, "dists", SUITE)
        lines = []
        index = "".join(stanza(n, "1.0-1", self.filename(n), self.debs[n], self.depends.get(n),
                               self.source.get(n)) + "\n"
                        for n in mirror.PACKAGES).encode()
        index = b"Package: other\nVersion: 2\nFilename: pool/main/o/other.deb\nSHA256: 00\n\n" + index
        # amd64's index too, which the VM root's lists take.
        for arch in mirror.ARCHES + ("amd64",):
            xz = lzma.compress(index, preset=0)
            self._write(os.path.join(dists, mirror.index_path(arch)), self.packages_xz.get(arch, xz))
            lines.append(f" {sha(xz)} {len(xz)} {mirror.index_path(arch)}")
            lines.append(f" {sha(index)} {len(index)} {mirror.index_path(arch, 'Packages')}")
        release = (f"Origin: Debian\nCodename: {SUITE}\nNo-Support-for-Architecture-all: Packages\n"
                   "SHA256:\n" + "\n".join(lines) + "\n")
        signed = _gpg(k["secret"], "--local-user", k[self.signer], "--clearsign", data=release.encode()).stdout
        if self.tamper:
            signed = signed.replace(*self.tamper)
        self._write(os.path.join(dists, "InRelease"), signed)
        for name, data in self.debs.items():
            self._write(os.path.join(self.served, self.filename(name)), self.served_deb.get(name, data))
        url = "file://" + self.served
        rows = [f"archive\t{url}", f"snapshot\t{url}", f"suite\t{SUITE}", f"key\t{k['archive']}",
                "\t".join(["file", mirror.INRELEASE, "1", f"{url}/dists/{SUITE}/InRelease", sha(signed),
                           "none stated", url])]
        for name, data in self.debs.items():
            rows.append("\t".join(["deb", name, "1.0-1", f"{url}/{self.filename(name)}",
                                   self.pin_sha.get(name, sha(data)), "OFL-1.1",
                                   self.pin_source.get(name) or rootfs.source_link(name, "1.0-1",
                                                                                    self.source.get(name))]))
        with open(self.pins, "w", encoding="utf-8") as f:
            f.write("\n".join(rows) + "\n")

    def _write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def gather(self, downloads, arches=mirror.ARCHES):
        return mirror.gather(downloads, self.pins, keys()["public"], arches)
