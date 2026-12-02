"""Assembles the launch page's site, ready for actions/upload-pages-artifact.

    pages.py --image DIR --site DIR [--out DIR] [--tag TAG]

The site holds the page from page/, the files of the pinned unkernel
release that build/unkernel.tsv names, and the built images with their
licence lists. DIR of --image holds the files of a vtium-demo release:
the CPU image vtium-demo-aarch64.cpio.gz, licences.tsv and SHA256SUMS,
with the GPU flavour also its image vtium-demo-gpu-aarch64.cpio.gz, its
disk vtium-demo-gpu-mesa.erofs and its licence list licences-gpu.tsv, and
with the Debian flavour also its root vtium-demo-debian-aarch64.erofs and
its licence list licences-debian.tsv. The page boots the Debian root when
the site carries it.
--tag names the vtium the images were built from, which the page shows: a
release tag, or a commit's git describe, such as
v0.1.0-alpha.13-322-g9318fef4b.

Every file is checked before it is used. The images, the disk and the
licence lists must match SHA256SUMS, which must name the CPU flavour's two
files, those of the GPU flavour's three or the Debian flavour's two that the
release carries, and nothing else. unkernel's
files come through build/fetch.py, which refuses one whose SHA-256 differs
from its pin, and the release's page.json must name the pinned tag, abi and
kernel. Any missing or mismatched file stops the assembly, and the site is
then left as it was.

The site's layout:

    index.html, page.css, page.js   the page, from page/
    coi-sw.js                       the page's service worker, which makes
                                    the site cross-origin isolated where
                                    the server sends no COOP and COEP
    site.json                       what the page loads and how much it
                                    downloads, which the page reads
    sources.html                    the licences, and the source of each
                                    GPL or LGPL component of the images, of
                                    each package of the copy of Debian, and
                                    of unkernel
    unkernel/                       unkernel's kernels, for one CPU and for
                                    several, page code, GL renderer and
                                    licence texts
    image/                          the images, the disk, the Debian
                                    root, the licence lists and SHA256SUMS
    apt/                            with the Debian root, the site's copy
                                    of Debian, which build/mirror.py
                                    describes, and apt/licences.tsv, the
                                    licence of each package it serves

The Debian root is read by range as the guest reads it, so a first visit
downloads the kernel, the page code and the parts of the root the boot
reads. build/boot.tsv records how much that was when it was last measured,
and site.json carries the figure, so that the page can say it before the
boot. The page keeps the visitor's changes on a data disk in the browser's
own storage, named for the root's SHA-256, so each root starts with a fresh
one. The page answers the guest's plain HTTP to deb.debian.org with the
copy of Debian under apt/, and routes no other host.

The large files, the Debian root and the copy of Debian, are fetched from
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

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fetch  # noqa: E402
import flavours  # noqa: E402
import mirror  # noqa: E402
import root as rootfs  # noqa: E402

IMAGE = flavours.CPU.image
LICENCES = "licences.tsv"
GPU_IMAGE = flavours.GPU.image
GPU_DISK = flavours.GPU.disk
GPU_LICENCES = "licences-gpu.tsv"
DEBIAN_ROOT = flavours.DEBIAN.image
DEBIAN_LICENCES = "licences-debian.tsv"
# What a first visit's boot reads of the Debian root, as last measured.
BOOT_READS = os.path.join(HERE, "boot.tsv")
# The data disk that keeps the visitor's changes to the Debian root is named
# for the root: this, then the first DISK_HASH hex digits of its SHA-256.
DISK_PREFIX = "vtium-demo-"
DISK_HASH = 16
SUMS = "SHA256SUMS"
# The guest memory the GPU image boots with, in MiB: the measured need with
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
# The files a first visit downloads before vtium's first frame. The page
# code travels gzipped, as GitHub Pages sends text; the kernel and the
# image are gzip files already.
FIRST_VISIT_TEXT = ("index.html", "page.css", "page.js", SERVICE_WORKER, "site.json",
                    "unkernel/web.mjs", "unkernel/_chunks/core.mjs")
FIRST_VISIT_GZIP = ("unkernel/" + KERNEL, "image/" + IMAGE)
# The GPU image's first visit adds unkernel's GL renderer, counted as it is,
# and downloads the GPU image in place of the CPU one. The parts of the disk
# the guest reads come on top, read as it needs them.
GPU_FIRST_VISIT_TEXT = FIRST_VISIT_TEXT + ("unkernel/virgl.mjs",)
GPU_FIRST_VISIT_RAW = ("unkernel/" + KERNEL, "unkernel/virgl.wasm", "image/" + GPU_IMAGE)
# The Debian root's first visit adds the parts of the root the boot reads,
# which build/boot.tsv gives.
DEBIAN_FIRST_VISIT_RAW = ("unkernel/" + KERNEL,)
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


def read_image(folder):
    """The release's files, checked against SHA256SUMS: name -> bytes.
    SHA256SUMS must name the CPU flavour's image and licence list, with
    or without the GPU flavour's image, disk and licence list and the
    Debian flavour's root and licence list, and nothing else."""
    sums_path = os.path.join(folder, SUMS)
    if not os.path.isfile(sums_path):
        raise SiteError(f"{folder} has no {SUMS}")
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
    cpu, gpu, debian = {IMAGE, LICENCES}, {GPU_IMAGE, GPU_DISK, GPU_LICENCES}, {DEBIAN_ROOT, DEBIAN_LICENCES}
    if set(sums) not in (cpu, cpu | gpu, cpu | debian, cpu | gpu | debian):
        raise SiteError(f"{sums_path} names {', '.join(sorted(sums)) or 'nothing'}, "
                        f"and must name {' and '.join(sorted(cpu))}, with or without "
                        f"{', '.join(sorted(gpu))} and with or without {' and '.join(sorted(debian))}")
    out = {}
    for name, digest in sums.items():
        path = os.path.join(folder, name)
        if os.path.islink(path) or not os.path.isfile(path):
            raise SiteError(f"{folder} has no file {name}")
        with open(path, "rb") as f:
            data = f.read()
        if sha256_bytes(data) != digest:
            raise SiteError(f"{path} has the SHA-256 {sha256_bytes(data)}, and {SUMS} names {digest}")
        out[name] = data
    return out


def read_boot_reads(path):
    """What build/boot.tsv says a first visit's boot reads of the Debian
    root: the bytes fetched by vtium's login prompt and by the welcome after
    the login, the date of the measurement and the vtium it measured."""
    if not os.path.isfile(path):
        raise SiteError(f"{path} is missing, and it gives what a first visit's boot reads of the Debian root")
    settings = fetch.read_settings(path)
    out = {}
    for key in ("login", "welcome"):
        value = settings.get(key, "")
        if not value.isdigit() or int(value) == 0:
            raise SiteError(f"{path} gives no {key} in bytes, and it needs a measured figure")
        out[key] = int(value)
    if out["welcome"] < out["login"]:
        raise SiteError(f"{path} gives fewer bytes by the welcome than by the login prompt")
    for key in ("measured", "vtium"):
        if not settings.get(key):
            raise SiteError(f"{path} names no {key}")
        out[key] = settings[key]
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
    Debian root root: one name for each root."""
    return DISK_PREFIX + sha256_bytes(root)[:DISK_HASH]


def read_licences(data):
    """The rows of licences.tsv: (path, component, version, licence,
    source)."""
    rows = []
    for line in data.decode("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) != 5:
            raise SiteError(f"{LICENCES}: a row has 5 columns, this one {len(cols)}: {line}")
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
    """The version and source of a component of licences.tsv."""
    for _, comp, version, _, source in rows:
        if comp == name:
            return version, source
    raise SiteError(f"{LICENCES} names no file of {name}")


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


def sources_page(lists, settings, pins, tag, gpu=False, debian=False, copy=()):
    """sources.html: where the licences are, and the source of each GPL or
    LGPL component the site serves and of each package of its copy of
    Debian. lists gives each licence list the site serves, (name, rows),
    gpu and debian say whether it serves the GPU flavour and the Debian
    root, and copy gives copy_rows of its copy of Debian."""
    e = html.escape
    rows = [r for _, list_rows in lists for r in list_rows]
    # Each GPL or LGPL row, with the licence lists that name it: the CPU
    # image takes its packages from Debian 12 and the root from Debian 13,
    # so a component can have a row for each.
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
    gpu_text = (f"""
<p>The GPU image, which draws with vtium's GPU path, lists its files in <a href="image/{GPU_LICENCES}">{GPU_LICENCES}</a>, which it carries as <code>/usr/share/vtium-demo/{LICENCES}</code>. That list also names the files of its disk, <code>{GPU_DISK}</code>, which holds Mesa and the libraries Mesa loads, under the paths they have once the image mounts the disk.</p>""" if gpu else "")
    debian_text = (f"""
<p>The Debian root, <code>{DEBIAN_ROOT}</code>, which the page boots, lists its files in <a href="image/{DEBIAN_LICENCES}">{DEBIAN_LICENCES}</a>, which it carries as <code>/usr/share/vtium-demo/{LICENCES}</code>. Each Debian package's licence is the one its copyright file in <code>/usr/share/doc</code> states.</p>
<p>The site also serves a copy of Debian with the packages of fonts that the review's pages need, which apt in the demo installs from. <a href="{mirror.FOLDER}/{mirror.LICENCES}">{mirror.FOLDER}/{mirror.LICENCES}</a> gives the licence of each, and each package installs its own copyright file in <code>/usr/share/doc</code>. <a href="#copy">The site's copy of Debian</a>, below, links the source of each.</p>""" if debian else "")
    copy_text = (f"""

<h2 id="copy">The site's copy of Debian</h2>
<p>Each row names a package the site's copy of Debian serves, and the source of its exact version on snapshot.debian.org.</p>
<div class="scroll">
<table>
<thead><tr><th>Package</th><th>Version</th><th>Licence</th><th>Source</th></tr></thead>
<tbody>
{table(copy)}
</tbody>
</table>
</div>""" if copy else "")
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

<h2>The image</h2>
<p>The demo image lists the licence of every file it holds, and where the source of that file is, in <a href="image/{LICENCES}">{LICENCES}</a>. The image carries the same list as <code>/usr/share/vtium-demo/{LICENCES}</code>, and the licence texts in <code>/usr/share/licenses</code>, <code>/usr/share/doc</code> and <code>/usr/share/common-licenses</code>. <a href="image/{SUMS}">{SUMS}</a> gives the SHA-256 of each file the site serves from a release.</p>{gpu_text}{debian_text}
<p>The image holds {e(vtium_name)}, built from <a href="{e(vtium_source)}">vtium's source at {e(vtium_version[:12])}</a>, by <a href="{e(demo_source)}">vtium-demo at {e(demo_version[:12])}</a>.</p>

<h2>The programs under the GPL and the LGPL</h2>
<p>Each row names the source of the exact version an image carries, and the licence list that names it. A Debian package of the Debian root has the version in the root's <code>/var/lib/dpkg/status</code>, and its source is its source package at that source's version on snapshot.debian.org.</p>
<div class="scroll">
<table>
<thead><tr><th>Component</th><th>Version</th><th>Licence</th><th>Source</th><th>Listed in</th></tr></thead>
<tbody>
{table(gpl, where)}
</tbody>
</table>
</div>{copy_text}

<h2>unkernel</h2>
<p>The page runs the image on <a href="https://github.com/pithings/unkernel">unkernel</a> {e(release)}. Its kernels, <code>{e(KERNEL)}</code> for one CPU and <code>{e(KERNEL_SMP)}</code> for several, hold Linux, unkernel's emulator and a small base system, under {e(kernel.licence)}. Its page code and its GL renderer, <code>virgl.mjs</code> and <code>virgl.wasm</code>, are under the MIT License, and THIRD-PARTY.md names what the renderer takes from virglrenderer. The source of that release is <a href="{e(kernel.source)}">unkernel at {e(release)}</a>. The licence texts and the notices of what unkernel takes from others: <a href="unkernel/LICENSE">LICENSE</a>, <a href="unkernel/LICENSE-MIT">LICENSE-MIT</a> and <a href="unkernel/THIRD-PARTY.md">THIRD-PARTY.md</a>.</p>
</main>
</body>
</html>
"""


def first_visit(files, text, raw):
    """The bytes a first visit downloads: the files of text gzipped, as
    GitHub Pages sends text, and the files of raw as they are."""
    return (sum(len(gzip.compress(files[n], 6, mtime=0)) for n in text)
            + sum(len(files[n]) for n in raw))


def assemble(image_dir, site, out, tag="", pins_path=None, page_dir=None, boot_path=None,
             large_files=LARGE_FILES, mirror_pins=None, gnupghome=None):
    """Writes the site into the folder site, replacing a site this script
    wrote before. Every input is checked first; on any error the folder is
    left as it was. large_files is the address of the large files, and
    mirror_pins and gnupghome the pin file and the keyring build/mirror.py
    checks the copy of Debian with (by default build/root.tsv and
    OUT/downloads/gnupg)."""
    check_large_files(large_files)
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
    has_gpu = GPU_IMAGE in image
    has_debian = DEBIAN_ROOT in image
    boot = read_boot_reads(boot_path or BOOT_READS) if has_debian else None
    lists = [(LICENCES, read_licences(image[LICENCES]))]
    if has_gpu:
        lists.append((GPU_LICENCES, read_licences(image[GPU_LICENCES])))
    if has_debian:
        lists.append((DEBIAN_LICENCES, read_licences(image[DEBIAN_LICENCES])))
    rows = [r for _, list_rows in lists for r in list_rows]
    for name, data in image.items():
        files["image/" + name] = data
    with open(os.path.join(image_dir, SUMS), "rb") as f:
        files["image/" + SUMS] = f.read()
    page = read_page(page_dir)
    files.update(page)
    # The copy of Debian, whose files are copied as they are.
    copies = {}
    copy = None
    if has_debian:
        copy = mirror.gather(downloads, mirror_pins or mirror.PINS, gnupghome)
        copies = copy.site_files()
        files[f"{mirror.FOLDER}/{mirror.LICENCES}"] = copy.licences()
    files["sources.html"] = sources_page(lists, settings, pins, tag, has_gpu, has_debian,
                                         copy_rows(copy) if copy else ()).encode("utf-8")

    vtium_version, _ = component(rows, "vtium")
    manifest = {
        "vtium": {"tag": tag or None, "commit": vtium_version},
        # Where the page fetches the Debian root and the copy of Debian
        # from, which a path of the site's is relative to.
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
        "image": {
            "file": "image/" + IMAGE,
            "bytes": len(image[IMAGE]),
            "sha256": sha256_bytes(image[IMAGE]),
        },
    }
    # The first visit's size counts site.json too, so it is measured with
    # its own figure in place.
    if has_gpu:
        manifest["gpu"] = {
            "image": {
                "file": "image/" + GPU_IMAGE,
                "bytes": len(image[GPU_IMAGE]),
                "sha256": sha256_bytes(image[GPU_IMAGE]),
            },
            "disk": {
                "file": "image/" + GPU_DISK,
                "bytes": len(image[GPU_DISK]),
                "sha256": sha256_bytes(image[GPU_DISK]),
            },
            "memoryMiB": GPU_MEMORY_MIB,
            "download": {"bytes": 0},
        }
    if has_debian:
        root = image[DEBIAN_ROOT]
        manifest["debian"] = {
            "image": {
                "file": "image/" + DEBIAN_ROOT,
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
    manifest["download"] = {"bytes": 0}
    for _ in range(2):
        files["site.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
        manifest["download"]["bytes"] = first_visit(files, FIRST_VISIT_TEXT, FIRST_VISIT_GZIP)
        if has_gpu:
            manifest["gpu"]["download"]["bytes"] = first_visit(files, GPU_FIRST_VISIT_TEXT,
                                                               GPU_FIRST_VISIT_RAW)
        if has_debian:
            manifest["debian"]["download"]["bytes"] = (first_visit(files, FIRST_VISIT_TEXT, DEBIAN_FIRST_VISIT_RAW)
                                                       + boot["welcome"])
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
    p.add_argument("--image", required=True, help="the folder that holds the image, licences.tsv and SHA256SUMS")
    p.add_argument("--site", required=True, help="the folder to write the site into")
    p.add_argument("--out", default=os.path.join(REPO, "out"), help="the folder whose downloads/ holds unkernel's files")
    p.add_argument("--tag", default="", help="the vtium the images were built from: a release tag, or a commit's git describe")
    p.add_argument("--large-files", default=LARGE_FILES,
                   help="the address the page fetches the Debian root and the copy of Debian from (default ./, the site)")
    args = p.parse_args()
    try:
        m = assemble(args.image, args.site, args.out, args.tag, large_files=args.large_files)
    except (SiteError, mirror.MirrorError, fetch.PinError, OSError, ValueError, tarfile.TarError,
            subprocess.CalledProcessError) as err:
        print(f"site: {err}", file=sys.stderr)
        sys.exit(1)
    print(f"site: {args.site}: unkernel {m['unkernel']['release']}, image {m['image']['bytes']} bytes, "
          f"a first visit downloads {m['download']['bytes']} bytes")
    if "gpu" in m:
        g = m["gpu"]
        print(f"site: the GPU image {g['image']['bytes']} bytes and its disk {g['disk']['bytes']} bytes, "
              f"a first visit downloads {g['download']['bytes']} bytes and the parts of the disk the guest reads")
    if "debian" in m:
        d = m["debian"]
        print(f"site: the Debian root {d['image']['bytes']} bytes, data disk {d['disk']['name']}, "
              f"a first visit downloads about {d['download']['bytes']} bytes, "
              f"{d['boot']['welcome']} of them the root's, as measured on {d['boot']['measured']}")
        print(f"site: the copy of Debian serves {len(d['apt']['packages'])} packages, "
              f"{d['apt']['bytes']} bytes, from {m['largeFiles']}")


if __name__ == "__main__":
    main()
