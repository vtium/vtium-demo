"""Assembles the launch page's site, ready for actions/upload-pages-artifact.

    pages.py --image DIR --site DIR [--out DIR] [--tag TAG]
             [--vm DIR --vm-release NAME]

The site holds the page from page/, the files of the pinned unkernel
release that build/unkernel.tsv names, the built roots with their licence
lists, and the copy of Debian that apt in the roots installs from. DIR of
--image holds the files of a vtium-demo release: the Debian root
vtium-demo-debian-aarch64.erofs and its licence list licences-debian.tsv,
the GPU root vtium-demo-gpu-aarch64.erofs and its licence list
licences-gpu.tsv, and SHA256SUMS. The page boots the GPU root where the
browser gives a WebGL2 context, and the Debian root otherwise or for
?gpu=0.
--tag names the vtium the images were built from, which the page shows: a
release tag, or a commit's git describe, such as
v0.1.0-alpha.13-322-g9318fef4b.

Every file is checked before it is used. The roots and the licence lists
must match SHA256SUMS, which must name those four files and nothing else,
so a release with any other image, such as an initramfs, stops the
assembly. unkernel's
files come through build/fetch.py, which refuses one whose SHA-256 differs
from its pin, and the release's page.json must name the pinned tag, abi and
kernel. Any missing or mismatched file stops the assembly, and the site is
then left as it was.

--vm names a folder that holds the downloadable virtual machine's files,
the OVA and the QEMU zip, and SHA256SUMS-vm, which must name those two and
nothing else; --vm-release names where they are published: the vtium-demo
release of the vtium tag --tag names, or the rolling prerelease preview
after a run that builds a vtium commit. The site serves none of them:
site.json gives each file's address on that release, its size and its
SHA-256, and what the virtual machine is built from, which the page shows
in its section "Should I trust this VM?": Debian's trixie-slim root for
amd64 by its digest and the snapshot, from build/root.tsv, and the vtium
and vtium-demo commits, from the zip's licence list. sources.html then
links the source of each component of the virtual machine's licence
lists. Without --vm, site.json names no virtual machine and the page
offers none.

The site's layout:

    index.html, page.css, page.js   the page, from page/
    coi-sw.js                       the page's service worker, which makes
                                    the site cross-origin isolated where
                                    the server sends no COOP and COEP
    site.json                       what the page loads and how much it
                                    downloads, which the page reads, and
                                    where the virtual machine's files are
    sources.html                    the licences, and the source of each
                                    GPL or LGPL component of the roots, of
                                    each package of the copy of Debian, of
                                    unkernel, and of each component of the
                                    virtual machine
    unkernel/                       unkernel's kernels, for one CPU and for
                                    several, page code, GL renderer and
                                    licence texts
    image/                          the Debian and GPU roots, their
                                    licence lists and SHA256SUMS
    apt/                            the site's copy of Debian, which
                                    build/mirror.py describes, and
                                    apt/licences.tsv, the licence of each
                                    package it serves

A root is read by range as the guest reads it, so a first visit downloads
the kernel, the page code and the parts of the root the boot reads, with
unkernel's GL renderer for the GPU root. build/boot.tsv records how much
the boot read of each root when it was last measured, and site.json carries
the figures, so that the page can say them before the boot. The page keeps
the visitor's changes on a data disk in the browser's own storage, named
for the root's SHA-256, so each root starts with a fresh one. The page
answers the guest's plain HTTP to deb.debian.org with the copy of Debian
under apt/, and routes no other host.

The large files, the roots and the copy of Debian, are fetched from
the address that site.json's largeFiles gives, which --large-files sets.
By default it is ./, the site itself. Another address, such as a bucket on
Cloudflare R2 that holds the same files at the same paths, moves them
there with no change to the page; that address must send the CORS and
Cross-Origin-Resource-Policy headers a cross-origin isolated page needs.
"""

import argparse
import gzip
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fetch  # noqa: E402
import flavours  # noqa: E402
import mirror  # noqa: E402
import root as rootfs  # noqa: E402
import versions  # noqa: E402
import vm  # noqa: E402

DEBIAN_ROOT = flavours.DEBIAN.image
DEBIAN_LICENCES = "licences-debian.tsv"
GPU_ROOT = flavours.GPU.image
GPU_LICENCES = "licences-gpu.tsv"
SUMS = "SHA256SUMS"
# The files of a release beside SHA256SUMS, each root with its licence
# list, which SHA256SUMS must name and nothing else.
RELEASE_FILES = (DEBIAN_ROOT, DEBIAN_LICENCES, GPU_ROOT, GPU_LICENCES)
# The downloadable virtual machine's files, which a release carries beside
# the roots, or the rolling prerelease PREVIEW after a run by hand that
# builds a vtium commit. They have a sums file of their own, which must name
# VM_FILES and nothing else, because the site serves the roots and SHA256SUMS
# and only links the virtual machine's files where they are published.
VM_SUMS = "SHA256SUMS-vm"
VM_FILES = (vm.OVA, vm.QEMU_ZIP)
PREVIEW = "preview"
# The repository whose releases hold the virtual machine's files, and the
# address of its downloads.
REPOSITORY = "vtium/vtium-demo"
RELEASES = "https://github.com/{repository}/releases"
# The name each root carries its licence list under, in
# /usr/share/vtium-demo.
LICENCES = "licences.tsv"
# What a first visit's boot reads of each root, as last measured: the
# Debian root's rows have no prefix, and the GPU root's start with gpu-.
BOOT_READS = os.path.join(HERE, "boot.tsv")
GPU_BOOT = "gpu-"
# The data disk that keeps the visitor's changes to a root is named for the
# root: this, then the first DISK_HASH hex digits of its SHA-256.
DISK_PREFIX = "vtium-demo-"
DISK_HASH = 16
# The guest memory the GPU root boots with, in MiB: the measured need with
# room to spare (README.md, The launch page).
GPU_MEMORY_MIB = 1024
KERNEL = "unkernel-up.wasm.gz"
# The SMP kernel, which the page boots on several CPUs in a worker where
# the page is cross-origin isolated.
KERNEL_SMP = "unkernel-smp.wasm.gz"
# The page's service worker (page/coi-sw.js), which read_page requires.
SERVICE_WORKER = "coi-sw.js"
PACKAGE = "unkernel.tgz"
PAGE_JSON = "unkernel-page.json"
# The members of unkernel's npm package that the site serves, and where.
# web.mjs imports ./_chunks/core.mjs, so the two keep their places.
PACKAGE_MEMBERS = {
    "package/dist/web.mjs": "unkernel/web.mjs",
    "package/dist/_chunks/core.mjs": "unkernel/_chunks/core.mjs",
    "package/dist/virgl.mjs": "unkernel/virgl.mjs",
    "package/dist/virgl.wasm": "unkernel/virgl.wasm",
    "package/LICENSE": "unkernel/LICENSE",
    "package/LICENSE-MIT": "unkernel/LICENSE-MIT",
    "package/THIRD-PARTY.md": "unkernel/THIRD-PARTY.md",
}
# The files a first visit downloads before vtium's first frame, besides
# the parts of the root the boot reads, which build/boot.tsv gives. The
# page code travels gzipped, as GitHub Pages sends text; the kernel is a
# gzip file already. The GPU root's first visit adds unkernel's GL
# renderer, counted as it is.
FIRST_VISIT_TEXT = ("index.html", "page.css", "page.js", SERVICE_WORKER, "site.json",
                    "unkernel/web.mjs", "unkernel/_chunks/core.mjs")
FIRST_VISIT_RAW = ("unkernel/" + KERNEL,)
GPU_FIRST_VISIT_TEXT = FIRST_VISIT_TEXT + ("unkernel/virgl.mjs",)
GPU_FIRST_VISIT_RAW = FIRST_VISIT_RAW + ("unkernel/virgl.wasm",)
# Where the page fetches the large files from by default: the site itself.
LARGE_FILES = "./"
# A file of the site that marks a folder as one this script wrote, so that
# --site never replaces a folder of something else.
MARKER = "site.json"


class SiteError(Exception):
    pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def read_unkernel_pins(path):
    """The settings and the four pins of build/unkernel.tsv."""
    settings = fetch.read_settings(path)
    for key in ("release", "abi"):
        if not settings.get(key):
            raise SiteError(f"{path} names no {key}")
    pins = fetch.read_pins(path)
    for name in (KERNEL, KERNEL_SMP, PACKAGE, PAGE_JSON):
        if name not in pins:
            raise SiteError(f"{path} pins no {name}")
        if pins[name].kind != "file":
            raise SiteError(f"{path}: {name} has the kind {pins[name].kind}, not file")
    return settings, pins


def check_page_json(path, settings, kernel, kernel_smp):
    """Stops unless the release's page.json names the pinned tag, the
    pinned abi, and the pinned gzipped kernels for one CPU and for
    several."""
    with open(path, encoding="utf-8") as f:
        page = json.load(f)
    if page.get("tag") != settings["release"]:
        raise SiteError(f"page.json names the release {page.get('tag')}, "
                        f"and unkernel.tsv pins {settings['release']}")
    if str(page.get("abi")) != settings["abi"]:
        raise SiteError(f"page.json names the abi {page.get('abi')}, "
                        f"and unkernel.tsv pins {settings['abi']}")
    for key, name, pin in (("kernel", KERNEL, kernel), ("kernelSmp", KERNEL_SMP, kernel_smp)):
        gz = (page.get(key) or {}).get("gz") or {}
        if gz.get("file") != name or gz.get("sha256") != pin.sha256:
            raise SiteError(f"page.json names the {key} {gz.get('file')} with the SHA-256 "
                            f"{gz.get('sha256')}, and unkernel.tsv pins {name} with {pin.sha256}")
    return {g.get("file"): g.get("sha256") for g in page.get("gl") or []}


def check_gl(package, gl):
    """Stops unless the GL renderer in unkernel's npm package is the one
    the release's page.json names, file by file."""
    for name in ("virgl.mjs", "virgl.wasm"):
        got = sha256_bytes(package["unkernel/" + name])
        if gl.get(name) != got:
            raise SiteError(f"unkernel's package holds {name} with the SHA-256 {got}, "
                            f"and page.json names {gl.get(name)}")


def read_package(path, release):
    """The bytes of each member of PACKAGE_MEMBERS in unkernel's npm
    package, which must be the pinned release's. The members' names are
    never used as paths."""
    out = {}
    with tarfile.open(path, "r:gz") as tar:
        names = {m.name: m for m in tar.getmembers()}
        version = None
        if "package/package.json" in names and names["package/package.json"].isreg():
            with tar.extractfile(names["package/package.json"]) as f:
                version = json.load(f).get("version")
        if version != release.removeprefix("v"):
            raise SiteError(f"{path} is unkernel {version}, and unkernel.tsv pins {release}")
        for member, dest in PACKAGE_MEMBERS.items():
            m = names.get(member)
            if m is None or not m.isreg():
                raise SiteError(f"{path} has no file {member}")
            with tar.extractfile(m) as f:
                out[dest] = f.read()
    return out


def read_sums(folder, sums_name, names):
    """The SHA-256 of each file the sums file sums_name in folder names,
    which must be names and nothing else: name -> hex digest."""
    sums_path = os.path.join(folder, sums_name)
    if not os.path.isfile(sums_path):
        raise SiteError(f"{folder} has no {sums_name}")
    sums = {}
    with open(sums_path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line:
                continue
            digest, sep, name = line.partition("  ")
            if not sep:
                digest, sep, name = line.partition(" *")
            if not sep or len(digest) != 64:
                raise SiteError(f"{sums_path}:{n} is not a line of sha256sum")
            if name in sums:
                raise SiteError(f"{sums_path} names {name} twice")
            sums[name] = digest.lower()
    if set(sums) != set(names):
        raise SiteError(f"{sums_path} names {', '.join(sorted(sums)) or 'nothing'}, "
                        f"and must name {', '.join(names)} and nothing else")
    return sums


def file_in(folder, name):
    """The path of the plain file name in folder."""
    path = os.path.join(folder, name)
    if os.path.islink(path) or not os.path.isfile(path):
        raise SiteError(f"{folder} has no file {name}")
    return path


def read_image(folder):
    """The release's files, checked against SHA256SUMS: name -> bytes.
    SHA256SUMS must name RELEASE_FILES and nothing else."""
    out = {}
    for name, digest in read_sums(folder, SUMS, RELEASE_FILES).items():
        path = file_in(folder, name)
        with open(path, "rb") as f:
            data = f.read()
        if sha256_bytes(data) != digest:
            raise SiteError(f"{path} has the SHA-256 {sha256_bytes(data)}, and {SUMS} names {digest}")
        out[name] = data
    return out


def read_vm(folder):
    """The virtual machine's files in folder, checked against VM_SUMS, which
    must name VM_FILES and nothing else: name -> (bytes, SHA-256), and the
    two licence lists in the QEMU zip, the root's and the boot
    partition's, as text. The files are read in blocks, not held."""
    files = {}
    for name, digest in read_sums(folder, VM_SUMS, VM_FILES).items():
        path = file_in(folder, name)
        got = vm.sha256(path)
        if got != digest:
            raise SiteError(f"{path} has the SHA-256 {got}, and {VM_SUMS} names {digest}")
        files[name] = (os.path.getsize(path), digest)
    lists = []
    try:
        with zipfile.ZipFile(os.path.join(folder, vm.QEMU_ZIP)) as z:
            for name in (vm.ROOT_LIST, vm.BOOT_LIST):
                lists.append(z.read(f"{vm.BASE}/{name}").decode("utf-8"))
    except (zipfile.BadZipFile, KeyError) as err:
        raise SiteError(f"{vm.QEMU_ZIP} has no licence lists: {err}") from None
    return files, lists


def vm_inputs(rows, pins_path=None):
    """What the virtual machine is built from, from rows, the rows of its
    root's licence list, and from build/root.tsv, the pins it was built
    with: Debian's trixie-slim root for amd64 by its digest, the dated
    snapshot of Debian, and the vtium and vtium-demo commits. The snapshot
    must be the one the root's apt lists come from."""
    pins_path = pins_path or rootfs.PINS
    settings = fetch.read_settings(pins_path)
    snapshot = settings.get("snapshot", "")
    if not snapshot.startswith("https://snapshot.debian.org/archive/debian/"):
        raise SiteError(f"{pins_path} names no snapshot of Debian")
    base = rootfs.pins_for(fetch.read_pins(pins_path), flavours.VM.arch.debian).get(rootfs.TARBALL)
    if base is None:
        raise SiteError(f"{pins_path} pins no {rootfs.TARBALL} for {flavours.VM.arch.debian}")
    lists = {source for _, comp, _, _, source in rows if comp == mirror.INRELEASE}
    if not lists or any(not s.startswith(snapshot.rstrip("/") + "/") for s in lists):
        raise SiteError(f"the virtual machine's apt lists come from {', '.join(sorted(lists)) or 'nowhere'}, "
                        f"and {pins_path} names the snapshot {snapshot}")
    vtium_commit, vtium_source = component(rows, "vtium")
    demo_commit, demo_source = component(rows, "vtium-demo")
    return {
        "base": {"name": base.name, "version": base.version, "sha256": base.sha256, "url": base.url,
                 "source": base.source},
        "snapshot": snapshot,
        "vtium": {"commit": vtium_commit, "source": vtium_source},
        "demo": {"commit": demo_commit, "source": demo_source},
    }


def check_vm_release(release, tag):
    """Stops unless release, where the virtual machine's files are
    published, is PREVIEW or the vtium release tag tag that the site names:
    a release of vtium-demo is named for vtium's tag."""
    if release == PREVIEW:
        return release
    try:
        _, describe = versions.parse(release)
    except ValueError:
        describe = True
    if describe or release != tag:
        raise SiteError(f"the virtual machine's files are published as {release!r}, which is neither "
                        f"{PREVIEW} nor the vtium release {tag!r} that the site names")
    return release


def vm_manifest(folder, release, tag, vtium_commit, repository=REPOSITORY, pins_path=None):
    """site.json's vm: where the virtual machine's files are published, the
    release named release or the prerelease PREVIEW, each file's name,
    address, size and SHA-256, the sums file, and what the files are built
    from. Also returns the rows of the virtual machine's two licence lists
    for sources.html."""
    check_vm_release(release, tag)
    files, lists = read_vm(folder)
    root_rows = read_licences(vm.ROOT_LIST, lists[0].encode("utf-8"))
    boot_rows = read_licences(vm.BOOT_LIST, lists[1].encode("utf-8"))
    inputs = vm_inputs(root_rows, pins_path)
    if inputs["vtium"]["commit"] != vtium_commit:
        raise SiteError(f"the virtual machine holds vtium {inputs['vtium']['commit']}, "
                        f"and the roots vtium {vtium_commit}")
    base = RELEASES.format(repository=repository)
    def entry(name):
        size, digest = files[name]
        return {"name": name, "url": f"{base}/download/{release}/{name}", "bytes": size, "sha256": digest}
    manifest = {
        "release": release,
        "page": f"{base}/tag/{release}",
        "repository": repository,
        "ova": entry(vm.OVA),
        "qemu": entry(vm.QEMU_ZIP),
        "sums": {"name": VM_SUMS, "url": f"{base}/download/{release}/{VM_SUMS}"},
        "inputs": inputs,
    }
    return manifest, [(vm.ROOT_LIST, root_rows), (vm.BOOT_LIST, boot_rows)]


def read_boot_reads(path, prefix=""):
    """What build/boot.tsv says a first visit's boot reads of a root, the
    Debian root's by its rows with no prefix and the GPU root's by those
    that start with GPU_BOOT: the bytes fetched by vtium's login prompt and
    by the welcome after the login, the date of the measurement and the
    vtium it measured."""
    if not os.path.isfile(path):
        raise SiteError(f"{path} is missing, and it gives what a first visit's boot reads of a root")
    settings = fetch.read_settings(path)
    out = {}
    for key in ("login", "welcome"):
        value = settings.get(prefix + key, "")
        if not value.isdigit() or int(value) == 0:
            raise SiteError(f"{path} gives no {prefix}{key} in bytes, and it needs a measured figure")
        out[key] = int(value)
    if out["welcome"] < out["login"]:
        raise SiteError(f"{path} gives fewer bytes by {prefix}welcome than by {prefix}login")
    for key in ("measured", "vtium"):
        if not settings.get(prefix + key):
            raise SiteError(f"{path} names no {prefix}{key}")
        out[key] = settings[prefix + key]
    return out


def check_large_files(base):
    """Stops unless base, the address of the large files, is ./, the site
    itself, or an https address that ends in /, under which the files keep
    their paths in the site."""
    if base != LARGE_FILES and not (base.startswith("https://") and base.endswith("/") and len(base) > 9):
        raise SiteError(f"the large files' address {base!r} is neither {LARGE_FILES} nor an https address ending in /")
    return base


def disk_name(root):
    """The name of the data disk that keeps the visitor's changes to the
    root root, a Debian or a GPU root: one name for each root."""
    return DISK_PREFIX + sha256_bytes(root)[:DISK_HASH]


def read_licences(name, data):
    """The rows of a root's licence list, named name: (path, component,
    version, licence, source)."""
    rows = []
    for line in data.decode("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != 5:
            raise SiteError(f"{name}: a row has 5 columns, this one {len(cols)}: {line}")
        rows.append(tuple(cols))
    return rows


def read_page(folder):
    """The page's files: name -> bytes. page/ holds plain files only."""
    out = {}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if os.path.islink(path) or not os.path.isfile(path):
            raise SiteError(f"{path} is not a plain file, and page/ holds plain files only")
        with open(path, "rb") as f:
            out[name] = f.read()
    for name in ("index.html", "page.css", "page.js", SERVICE_WORKER):
        if name not in out:
            raise SiteError(f"{folder} has no {name}")
    return out


def component(rows, name):
    """The version and source of a component of the licence lists' rows."""
    for _, comp, version, _, source in rows:
        if comp == name:
            return version, source
    raise SiteError(f"no licence list names a file of {name}")


def copyleft(licence):
    """Whether licence, an SPDX expression or words, names the GPL, the LGPL
    or the AGPL, whose source sources.html links."""
    return "GPL" in licence


def gpl_rows(rows):
    """The rows of sources.html's table of the GPL and LGPL components:
    (component, version, licence, source), one for each component and
    version of rows, the rows of licence lists, whose licence is copyleft.
    A Debian package of the Debian root is a component whose version is
    the one in dpkg's status file, and whose source is its source package at
    its exact version on snapshot.debian.org. A row whose source is not an
    https link raises SiteError."""
    out = set()
    for _, comp, version, licence, source in rows:
        if not copyleft(licence):
            continue
        if not source.startswith("https://"):
            raise SiteError(f"{comp} {version} is under {licence}, and its licence row names "
                            f"no link to its source but {source!r}")
        out.add((comp, version, licence, source))
    return sorted(out)


def copy_rows(copy):
    """The rows of sources.html's table of the site's copy of Debian:
    (package, version, licence, source), one for each package the copy
    serves, whose source is its source package at its exact version on
    snapshot.debian.org, as the package's record in the arm64 index gives
    them. A pin in build/root.tsv that names another source raises
    SiteError."""
    out = []
    for name, (pin, _, fields) in sorted(copy.packages.items()):
        try:
            link = rootfs.source_link(name, fields["Version"], fields.get("Source"))
        except rootfs.RootError as err:
            raise SiteError(str(err)) from None
        if pin.source != link:
            raise SiteError(f"build/root.tsv names {pin.source} as the source of {name} "
                            f"{fields['Version']}, and its record in the index gives {link}")
        out.append((name, fields["Version"], pin.licence, link))
    return out


def vm_rows(lists):
    """The rows of sources.html's table of the virtual machine: (component,
    version, licence, source), one for each component and version that its
    licence lists, lists, (name, rows), name: the kernel, syslinux, busybox,
    each Debian package for amd64, vtium and vtium-demo. A row whose source
    is not an https link raises SiteError."""
    out = set()
    for name, rows in lists:
        for _, comp, version, licence, source in rows:
            if not source.startswith("https://"):
                raise SiteError(f"{name}: {comp} {version} names no link to its source but {source!r}")
            out.add((comp, version, licence, source))
    return sorted(out)


def vm_section(vm_lists):
    """sources.html's section on the virtual machine, from its two licence
    lists, or "" when the site links no virtual machine."""
    if not vm_lists:
        return ""
    e = html.escape
    body = "\n".join(f"<tr><td>{e(c)}</td><td>{e(v)}</td><td>{e(lic)}</td>"
                     f'<td><a href="{e(s)}">{e(s)}</a></td></tr>'
                     for c, v, lic, s in vm_rows(vm_lists))
    return f"""
<h2 id="vm">The virtual machine</h2>
<p>The virtual machine that the page links runs Debian 13 for amd64 with vtium, Debian's generic amd64 kernel, and syslinux, which boots it. Its QEMU zip holds its two licence lists: <code>{vm.ROOT_LIST}</code>, the root's, which the root also carries as <code>/usr/share/vtium-demo/{LICENCES}</code>, and <code>{vm.BOOT_LIST}</code>, the boot partition's. Each row names a component of those lists and the source of the exact version the virtual machine carries.</p>
<div class="scroll">
<table>
<thead><tr><th>Component</th><th>Version</th><th>Licence</th><th>Source</th></tr></thead>
<tbody>
{body}
</tbody>
</table>
</div>
"""


def sources_page(lists, settings, pins, tag, copy, vm_lists=()):
    """sources.html: where the licences are, and the source of each GPL or
    LGPL component the site serves and of each package of its copy of
    Debian. lists gives each root's licence list, (name, rows), and copy
    gives copy_rows of the copy of Debian. vm_lists gives the virtual
    machine's licence lists, (name, rows), when the page links it, and
    sources.html then links the source of each of its components."""
    e = html.escape
    rows = [r for _, list_rows in lists for r in list_rows]
    # Each GPL or LGPL row, with the licence lists that name it: a component
    # both roots carry has a row in each list.
    where = {}
    for name, list_rows in lists:
        for row in gpl_rows(list_rows):
            where.setdefault(row, []).append(name)
    gpl = sorted(where)
    vtium_version, vtium_source = component(rows, "vtium")
    demo_version, demo_source = component(rows, "vtium-demo")
    release = settings["release"]
    kernel = pins[KERNEL]
    def table(rows, listed=None):
        return "\n".join(
            f"<tr><td>{e(c)}</td><td>{e(v)}</td><td>{e(lic)}</td>"
            f'<td><a href="{e(s)}">{e(s)}</a></td>'
            + ("<td>" + ", ".join(f'<a href="image/{e(n)}">{e(n)}</a>' for n in listed[(c, v, lic, s)]) + "</td>"
               if listed else "")
            + "</tr>"
            for c, v, lic, s in rows)
    vtium_name = f"vtium {tag}" if tag else "vtium"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Licences and sources</title>
<link rel="stylesheet" href="page.css">
</head>
<body>
<main class="text">
<h1>Licences and sources</h1>
<p><a href="./">Back to the demo</a></p>

<h2>The roots</h2>
<p>The page boots one of two roots, each Debian 13's root with vtium. The Debian root, <code>{DEBIAN_ROOT}</code>, draws with vtium's CPU path. The GPU root, <code>{GPU_ROOT}</code>, draws with vtium's GPU path, and adds trixie's Mesa and the packages Mesa depends on, installed as Debian packages. Each lists the licence of every file it holds, and where the source of that file is, in <a href="image/{DEBIAN_LICENCES}">{DEBIAN_LICENCES}</a> and <a href="image/{GPU_LICENCES}">{GPU_LICENCES}</a>. Each root carries its list as <code>/usr/share/vtium-demo/{LICENCES}</code>, and the licence texts in <code>/usr/share/licenses</code>, <code>/usr/share/doc</code> and <code>/usr/share/common-licenses</code>. Each Debian package's licence is the one its copyright file in <code>/usr/share/doc</code> states. <a href="image/{SUMS}">{SUMS}</a> gives the SHA-256 of each file the site serves from a release.</p>
<p>The site also serves a copy of Debian with the packages of fonts that the review's pages need, which apt in the demo installs from. <a href="{mirror.FOLDER}/{mirror.LICENCES}">{mirror.FOLDER}/{mirror.LICENCES}</a> gives the licence of each, and each package installs its own copyright file in <code>/usr/share/doc</code>. <a href="#copy">The site's copy of Debian</a>, below, links the source of each.</p>
<p>The roots hold {e(vtium_name)}, built from <a href="{e(vtium_source)}">vtium's source at {e(vtium_version[:12])}</a>, by <a href="{e(demo_source)}">vtium-demo at {e(demo_version[:12])}</a>.</p>

<h2>The programs under the GPL and the LGPL</h2>
<p>Each row names the source of the exact version a root carries, and the licence list that names it. A Debian package of a root has the version in the root's <code>/var/lib/dpkg/status</code>, and its source is its source package at that source's version on snapshot.debian.org.</p>
<div class="scroll">
<table>
<thead><tr><th>Component</th><th>Version</th><th>Licence</th><th>Source</th><th>Listed in</th></tr></thead>
<tbody>
{table(gpl, where)}
</tbody>
</table>
</div>

<h2 id="copy">The site's copy of Debian</h2>
<p>Each row names a package the site's copy of Debian serves, and the source of its exact version on snapshot.debian.org.</p>
<div class="scroll">
<table>
<thead><tr><th>Package</th><th>Version</th><th>Licence</th><th>Source</th></tr></thead>
<tbody>
{table(copy)}
</tbody>
</table>
</div>

<h2>unkernel</h2>
<p>The page runs the roots on <a href="https://github.com/pithings/unkernel">unkernel</a> {e(release)}. Its kernels, <code>{e(KERNEL)}</code> for one CPU and <code>{e(KERNEL_SMP)}</code> for several, hold Linux, unkernel's emulator and a small base system, under {e(kernel.licence)}. Its page code and its GL renderer, <code>virgl.mjs</code> and <code>virgl.wasm</code>, are under the MIT License, and THIRD-PARTY.md names what the renderer takes from virglrenderer. The source of that release is <a href="{e(kernel.source)}">unkernel at {e(release)}</a>. The licence texts and the notices of what unkernel takes from others: <a href="unkernel/LICENSE">LICENSE</a>, <a href="unkernel/LICENSE-MIT">LICENSE-MIT</a> and <a href="unkernel/THIRD-PARTY.md">THIRD-PARTY.md</a>.</p>
{vm_section(vm_lists)}</main>
</body>
</html>
"""


def first_visit(files, text, raw):
    """The bytes a first visit downloads: the files of text gzipped, as
    GitHub Pages sends text, and the files of raw as they are."""
    return (sum(len(gzip.compress(files[n], 6, mtime=0)) for n in text)
            + sum(len(files[n]) for n in raw))


def assemble(image_dir, site, out, tag="", pins_path=None, page_dir=None, boot_path=None,
             large_files=LARGE_FILES, mirror_pins=None, gnupghome=None, vm_dir=None, vm_release="",
             root_pins=None):
    """Writes the site into the folder site, replacing a site this script
    wrote before. Every input is checked first; on any error the folder is
    left as it was. large_files is the address of the large files, and
    mirror_pins and gnupghome the pin file and the keyring build/mirror.py
    checks the copy of Debian with (by default build/root.tsv and
    OUT/downloads/gnupg). vm_dir, when given, holds the virtual machine's
    files and VM_SUMS, published as the release or prerelease vm_release,
    and site.json then names them (vm_manifest, which reads root_pins, by
    default build/root.tsv)."""
    check_large_files(large_files)
    if bool(vm_dir) != bool(vm_release):
        raise SiteError("the virtual machine's files need both their folder and the release they are published as")
    pins_path = pins_path or os.path.join(HERE, "unkernel.tsv")
    page_dir = page_dir or os.path.join(REPO, "page")
    if os.path.lexists(site) and not os.path.isfile(os.path.join(site, MARKER)):
        raise SiteError(f"{site} exists and is not a site this script wrote; name another folder")

    settings, pins = read_unkernel_pins(pins_path)
    downloads = os.path.join(out, "downloads")
    got = {name: fetch.fetch(pins[name], downloads) for name in (KERNEL, KERNEL_SMP, PACKAGE, PAGE_JSON)}
    gl = check_page_json(got[PAGE_JSON], settings, pins[KERNEL], pins[KERNEL_SMP])
    files = {}
    for name in (KERNEL, KERNEL_SMP):
        with open(got[name], "rb") as f:
            files["unkernel/" + name] = f.read()
    package = read_package(got[PACKAGE], settings["release"])
    check_gl(package, gl)
    files.update(package)
    image = read_image(image_dir)
    boot = read_boot_reads(boot_path or BOOT_READS)
    gpu_boot = read_boot_reads(boot_path or BOOT_READS, GPU_BOOT)
    lists = [(name, read_licences(name, image[name])) for name in (DEBIAN_LICENCES, GPU_LICENCES)]
    rows = [r for _, list_rows in lists for r in list_rows]
    for name, data in image.items():
        files["image/" + name] = data
    with open(os.path.join(image_dir, SUMS), "rb") as f:
        files["image/" + SUMS] = f.read()
    page = read_page(page_dir)
    files.update(page)
    # The copy of Debian, which both roots' apt installs from, whose files
    # are copied as they are.
    copy = mirror.gather(downloads, mirror_pins or mirror.PINS, gnupghome)
    copies = copy.site_files()
    files[f"{mirror.FOLDER}/{mirror.LICENCES}"] = copy.licences()
    vtium_version, _ = component(rows, "vtium")
    vm_site, vm_lists = (vm_manifest(vm_dir, vm_release, tag, vtium_version, pins_path=root_pins)
                         if vm_dir else (None, ()))
    files["sources.html"] = sources_page(lists, settings, pins, tag, copy_rows(copy), vm_lists).encode("utf-8")

    manifest = {
        "vtium": {"tag": tag or None, "commit": vtium_version},
        # Where the page fetches the roots and the copy of Debian from,
        # which a path of the site's is relative to.
        "largeFiles": large_files,
        "unkernel": {
            "release": settings["release"],
            "abi": int(settings["abi"]),
            "kernel": "unkernel/" + KERNEL,
            "kernelBytes": len(files["unkernel/" + KERNEL]),
            # The page swaps the SMP kernel's bytes for the kernel's in the
            # first visit's size when it boots on several CPUs.
            "kernelSmp": "unkernel/" + KERNEL_SMP,
            "kernelSmpBytes": len(files["unkernel/" + KERNEL_SMP]),
            "sdk": "unkernel/web.mjs",
        },
    }
    # The first visit's size counts site.json too, so it is measured with
    # its own figure in place.
    def root_manifest(name, boot):
        root = image[name]
        return {
            "image": {
                "file": "image/" + name,
                "bytes": len(root),
                "sha256": sha256_bytes(root),
            },
            # The data disk in the browser's storage that keeps the
            # visitor's changes to this root.
            "disk": {"name": disk_name(root)},
            # What the boot read of the root, as build/boot.tsv gives it.
            "boot": boot,
            # The kernel and the page code, and the parts of the root the
            # boot reads up to the welcome.
            "download": {"bytes": 0},
            # The copy of Debian the page routes the guest's host to: the
            # folder that holds the archive's debian/, the packages it
            # serves, and the bytes they download.
            "apt": {
                "host": mirror.HOST,
                "path": mirror.FOLDER,
                "packages": sorted(copy.packages),
                "bytes": copy.bytes(),
            },
        }
    manifest["debian"] = root_manifest(DEBIAN_ROOT, boot)
    manifest["gpu"] = dict(root_manifest(GPU_ROOT, gpu_boot), memoryMiB=GPU_MEMORY_MIB)
    # The downloadable virtual machine, which the page links where it is
    # published.
    if vm_site:
        manifest["vm"] = vm_site
    for _ in range(2):
        files["site.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
        manifest["debian"]["download"]["bytes"] = (first_visit(files, FIRST_VISIT_TEXT, FIRST_VISIT_RAW)
                                                   + boot["welcome"])
        manifest["gpu"]["download"]["bytes"] = (first_visit(files, GPU_FIRST_VISIT_TEXT, GPU_FIRST_VISIT_RAW)
                                                + gpu_boot["welcome"])
    files["site.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")

    new = site.rstrip("/") + ".new"
    shutil.rmtree(new, ignore_errors=True)
    for name, data in sorted(files.items()):
        path = os.path.join(new, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    for name, src in sorted(copies.items()):
        path = os.path.join(new, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(src, path)
    if os.path.lexists(site):
        shutil.rmtree(site)
    os.rename(new, site)
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--image", required=True, help="the folder that holds a release's roots, their licence lists and SHA256SUMS")
    p.add_argument("--site", required=True, help="the folder to write the site into")
    p.add_argument("--out", default=os.path.join(REPO, "out"), help="the folder whose downloads/ holds unkernel's files")
    p.add_argument("--tag", default="", help="the vtium the images were built from: a release tag, or a commit's git describe")
    p.add_argument("--large-files", default=LARGE_FILES,
                   help="the address the page fetches the roots and the copy of Debian from (default ./, the site)")
    p.add_argument("--vm", default="", help="the folder that holds the virtual machine's files and " + VM_SUMS)
    p.add_argument("--vm-release", default="",
                   help=f"the vtium-demo release the virtual machine's files are published as: vtium's tag, or {PREVIEW}")
    args = p.parse_args()
    try:
        m = assemble(args.image, args.site, args.out, args.tag, large_files=args.large_files,
                     vm_dir=args.vm or None, vm_release=args.vm_release)
    except (SiteError, mirror.MirrorError, fetch.PinError, OSError, ValueError, tarfile.TarError,
            subprocess.CalledProcessError) as err:
        print(f"site: {err}", file=sys.stderr)
        sys.exit(1)
    print(f"site: {args.site}: unkernel {m['unkernel']['release']}")
    for key, name in (("debian", "the Debian root"), ("gpu", "the GPU root")):
        d = m[key]
        print(f"site: {name} {d['image']['bytes']} bytes, data disk {d['disk']['name']}, "
              f"a first visit downloads about {d['download']['bytes']} bytes, "
              f"{d['boot']['welcome']} of them the root's, as measured on {d['boot']['measured']}")
    apt = m["debian"]["apt"]
    print(f"site: the copy of Debian serves {len(apt['packages'])} packages, "
          f"{apt['bytes']} bytes, from {m['largeFiles']}")
    if "vm" in m:
        for key in ("ova", "qemu"):
            f = m["vm"][key]
            print(f"site: the page links {f['url']}, {f['bytes']} bytes, sha256 {f['sha256']}")
    else:
        print("site: the page links no virtual machine")


if __name__ == "__main__":
    main()
