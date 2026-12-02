#!/usr/bin/env python3
"""Builds vtium-demo-aarch64.cpio.gz, the demo image: vtium's install tree
for aarch64 with what it needs to boot into vtium, packed as one gzip
compressed newc cpio initramfs. The other flavours of build/flavours.py
build the GPU image, and the Debian root, an EROFS disk that build/root.py
describes.

    demo.py image --vtium DIR    build from the vtium checkout DIR
    demo.py image --tag TAG      build from vtium's tag TAG, cloned once and
                                 checked on each build
    demo.py image --commit SHA   build from vtium's commit SHA, named by its
                                 full 40-character SHA, cloned once and
                                 checked on each build

Options:
    --out DIR     the folder for downloads, builds and the image
                  (default: out/ beside build/)
    --work DIR    the folder the image is staged in (default: OUT/work)
    --image PATH  the image to write (default: OUT/vtium-demo-aarch64.cpio.gz)
    --tree DIR    use the install tree already staged in DIR, and build none

The steps:
1. vtium's `make install-tree` stages the tree for aarch64-unknown-linux-gnu
   with the flavour's FEATURES (flavours.py), and with the font sets of the locale
   mode scripts beside the console's own: through INSTALL_TARGET when
   vtium's Makefile names it, as it does from alpha.14 on, and through
   X86_TARGET before that. Every program and library the tree stages must
   be built for aarch64.
2. Each input pins.tsv names is fetched and checked (fetch.py).
3. The image's root is staged: the tree, busybox as init, login and the
   basic commands, bash, the C library and the other libraries the
   binaries need, xkb's data, the locale data of the locale mode scripts'
   locales, the Noto fonts those scripts' font sets name and a list that
   activates them, the sample pictures, the locale mode scripts, the VT
   review's pages and guides that vtium-review runs, guest/ (the files of
   the guest system itself), and the licence list.
4. The root is packed in path order, every entry owned by root unless
   ATTRS says otherwise, every time SOURCE_DATE_EPOCH, and gzip -n
   compresses it. SOURCE_DATE_EPOCH defaults to the time of vtium's commit.
   Two builds from the same vtium tree and the same pins give the same
   bytes.
"""

import argparse
import fnmatch
import glob
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import boing  # noqa: E402
import fetch  # noqa: E402
import flavours  # noqa: E402
import frames  # noqa: E402
import gpu  # noqa: E402
import mirror  # noqa: E402
import newc  # noqa: E402
import reviewfonts  # noqa: E402
import root as rootfs  # noqa: E402
import versions  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
IMAGE_NAME = "vtium-demo-aarch64.cpio.gz"
TRIPLE = "aarch64-unknown-linux-gnu"
HOST_TRIPLE = "x86_64-unknown-linux-gnu"
LIBDIR = "usr/lib/aarch64-linux-gnu"
VTIUM_URL = "https://github.com/vtium/vtium"

# The font sets vtium's make install-tree builds: the console's own, with
# those the locale mode scripts switch to. Each flavour names its features
# (flavours.py).
FRITS = "terminus cullet-mono jetbrains-mono unifont-icons unscii-icons noto-arabic noto-cjk-jp noto-hebrew noto-indic"
FRIT_LAYERS = "nerd-symbols nerd-symbols-small noto-emoji noto-emoji-small unifont arabic cjk-jp hebrew indic"

# The locales of vtium's locale mode scripts in tools/vt/locale/, as glibc
# names their folders. Hindi has UTF-8 alone, so its folder carries no
# codeset, and glibc finds it for hi_IN.UTF-8 too.
LOCALES = ["ar_EG.utf8", "de_DE.utf8", "he_IL.utf8", "hi_IN", "ja_JP.utf8"]

# The files the image takes from each Debian package: the path in the
# package, then the path in the image. A link in the package is followed,
# so the image holds the file it names.
DEB_FILES = {
    "libc6": [(f"lib/aarch64-linux-gnu/{f}", f"{LIBDIR}/{f}") for f in (
        "ld-linux-aarch64.so.1", "libc.so.6", "libm.so.6",
        "libpthread.so.0", "libdl.so.2", "librt.so.1",
    )],
    "libgcc-s1": [("lib/aarch64-linux-gnu/libgcc_s.so.1", f"{LIBDIR}/libgcc_s.so.1")],
    "gcc-12-base": [],
    "libtinfo6": [("lib/aarch64-linux-gnu/libtinfo.so.6", f"{LIBDIR}/libtinfo.so.6")],
    "libudev1": [(f"{LIBDIR}/libudev.so.1", f"{LIBDIR}/libudev.so.1")],
    "libxkbcommon0": [(f"{LIBDIR}/libxkbcommon.so.0", f"{LIBDIR}/libxkbcommon.so.0")],
    "busybox-static": [("bin/busybox", "usr/bin/busybox")],
    "bash": [("bin/bash", "usr/bin/bash")],
    # C.UTF-8, the profile's default locale.
    "libc-bin": [("usr/lib/locale/C.utf8", "usr/lib/locale/C.utf8")],
    "locales-all": [(f"usr/lib/locale/{loc}", f"usr/lib/locale/{loc}") for loc in LOCALES],
    "xkb-data": [("usr/share/X11/xkb", "usr/share/X11/xkb")],
    # The licence texts the other packages' copyright files point to.
    "base-files": [("usr/share/common-licenses", "usr/share/common-licenses")],
}

# The fonts the image takes from each font release: the member of the
# release's archive, then the file's name in the image's font folder. The
# Regular and Bold faces of each family the locale mode scripts' font sets
# name, Noto Sans CJK JP's Regular face alone, since each of its faces is
# 16 MB, and the release's licence text.
NOTO = "usr/share/fonts/noto"
NOTO_CJK = "usr/share/fonts/noto-cjk"
NOTO_FAMILIES = {
    "noto-sans-mono": "NotoSansMono",
    "noto-sans-arabic": "NotoSansArabic",
    "noto-sans-hebrew": "NotoSansHebrew",
    "noto-sans-devanagari": "NotoSansDevanagari",
    "noto-sans-bengali": "NotoSansBengali",
    "noto-sans-gurmukhi": "NotoSansGurmukhi",
    "noto-sans-gujarati": "NotoSansGujarati",
    "noto-sans-oriya": "NotoSansOriya",
    "noto-sans-tamil": "NotoSansTamil",
    "noto-sans-telugu": "NotoSansTelugu",
    "noto-sans-kannada": "NotoSansKannada",
    "noto-sans-malayalam": "NotoSansMalayalam",
    "noto-sans-sinhala": "NotoSansSinhala",
}
# Three releases keep their licence one folder up, as ../OFL.txt.
NOTO_LICENCE = {"noto-sans-gurmukhi": "../OFL.txt", "noto-sans-tamil": "../OFL.txt",
                "noto-sans-malayalam": "../OFL.txt"}

# The image's entries whose owner or mode differ from the default, which is
# root's, 0755 for a folder and a file its owner may run, 0644 for any
# other file: path -> (mode, uid, gid).
ATTRS = {
    "tmp": (0o1777, 0, 0),
    "root": (0o700, 0, 0),
    "etc/shadow": (0o600, 0, 0),
    "home/demo": (0o755, 1000, 1000),
}

# The folders the guest mounts its file systems on, and the others it needs
# from the start.
EMPTY_DIRS = ["dev", "proc", "sys", "run", "tmp", "root", "home/demo", "var/log", "mnt"]

LICENCE_LIST = "usr/share/vtium-demo/licences.tsv"
BATCH_LIST = "usr/share/vtium/batch.d/vtium-demo.conf"
PICTURES = "usr/share/vtium-demo/pictures"
LOCALE_SCRIPTS = "usr/share/vtium-demo/locale"
REVIEW = "usr/share/vtium-demo/review"

# The files of vtium's VT review that the image's vtium-review runs, as
# globs under vtium's tools/vt: the acceptance pass with its pages, and the
# guided checks with their guides. The Python probes stay out, because the
# image has no Python.
REVIEW_FILES = [
    "accept.sh", "blink.inc", "mode.inc", "common.sh", "feedback.sh",
    "sections/*.sh", "sections/common.inc", "sections/frits/*.vtfrit", "sections/text/*",
    "checks/guide.sh", "checks/guide-wait", "checks/*.guide",
]


def review_files(src):
    """The files under src's tools/vt that REVIEW_FILES names, as paths
    relative to tools/vt, sorted."""
    base = os.path.join(src, "tools/vt")
    return sorted({rel for pattern in REVIEW_FILES for rel in glob.glob(pattern, root_dir=base)
                   if os.path.isfile(os.path.join(base, rel))})


def die(msg):
    print(f"demo: {msg}", file=sys.stderr)
    sys.exit(1)


def git(src, *args):
    return subprocess.run(["git", "-C", src, *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def vtium_checkout(args, out, key, url=f"{VTIUM_URL}.git"):
    """The vtium checkout to build from: --vtium, or a clone of --tag or
    --commit, which check_tag_checkout or check_commit_checkout checks each
    time it is used."""
    if args.vtium:
        return os.path.abspath(args.vtium)
    if args.commit:
        src = os.path.join(out, "src", f"vtium-{args.commit}")
        if not os.path.isdir(src):
            clone_commit(url, args.commit, src)
        check_commit_checkout(src, args.commit)
        return src
    src = os.path.join(out, "src", f"vtium-{args.tag}")
    if not os.path.isdir(src):
        os.makedirs(os.path.dirname(src), exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", args.tag,
                        url, src], check=True)
    check_tag_checkout(src, args.tag, key)
    return src


def clone_commit(url, commit, src):
    """Clones url into src, checked out at commit. The clone is whole, so
    any commit on one of url's branches or tags is in it, and it is made
    beside src and moved there only once it is at the commit."""
    part = f"{src}.part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(os.path.dirname(src), exist_ok=True)
    try:
        subprocess.run(["git", "clone", "--quiet", "--no-checkout", url, part], check=True)
        subprocess.run(["git", "-C", part, "checkout", "--quiet", "--detach",
                        f"{commit}^{{commit}}"], check=True, capture_output=True)
    except subprocess.CalledProcessError:
        shutil.rmtree(part, ignore_errors=True)
        die(f"{url} has no commit {commit} on its branches and tags")
    os.rename(part, src)


def check_tag_checkout(src, tag, key):
    """Stops the build unless src is checked out at the commit of vtium's
    tag, holds no change and no new file, and the tag carries a good
    signature by key, the fingerprint of the key vtium's release tags are
    signed with. gpg must hold that key."""
    def run(*args):
        return subprocess.run(["git", "-C", src, *args], capture_output=True, text=True)

    want = run("rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}").stdout.strip()
    if not want:
        die(f"{src} has no tag {tag}")
    head = run("rev-parse", "HEAD").stdout.strip()
    if head != want:
        die(f"{src} is at {head}, not at {tag}'s commit {want}; remove it to clone {tag} again")
    if run("status", "--porcelain").stdout:
        die(f"{src} has changes or new files, so it is not {tag} as published; remove it to clone {tag} again")
    status = run("verify-tag", "--raw", tag).stderr
    if not re.search(rf"^\[GNUPG:\] VALIDSIG .*\b{key}\b", status, re.M):
        die(f"the tag {tag} has no good signature by vtium's key {key}; "
            "import that key into gpg's keyring, or build from a checkout with VTIUM=DIR")


def check_commit_checkout(src, commit):
    """Stops the build unless src is checked out at commit and holds no
    change and no new file. A commit has no signature to check: the full
    SHA names its tree, and the clone came from vtium's repository."""
    def run(*args):
        return subprocess.run(["git", "-C", src, *args], capture_output=True, text=True)

    head = run("rev-parse", "HEAD").stdout.strip()
    if head != commit:
        die(f"{src} is at {head or 'no commit'}, not at {commit}; remove it to clone {commit} again")
    if run("status", "--porcelain").stdout:
        die(f"{src} has changes or new files, so it is not {commit} as published; remove it to clone {commit} again")


class TreeBuild:
    """How vtium's make install-tree is told to build for aarch64: the
    sysroots fetched before it runs, the variables added to its
    environment, and the variables named on make's command line."""

    def __init__(self, how, fetch=(), env=None, args=()):
        self.how = how
        self.fetch = list(fetch)
        self.env = dict(env or {})
        self.args = list(args)


# The line of vtium's Makefile that names the target make install-tree
# builds for, from alpha.14 on.
INSTALL_TARGET_LINE = re.compile(r"^INSTALL_TARGET[ \t]*:?=", re.M)


def makefile_names_install_target(src):
    with open(os.path.join(src, "Makefile"), encoding="utf-8") as f:
        return bool(INSTALL_TARGET_LINE.search(f.read()))


def install_target_build():
    """A Makefile that names INSTALL_TARGET builds the install tree for it,
    with the sysroot, the linker and pkg-config of that target."""
    return TreeBuild("INSTALL_TARGET", args=[f"INSTALL_TARGET={TRIPLE}"])


def x86_target_build(src, sysroot_dir):
    """Builds the install tree for aarch64 through a Makefile that builds it
    for x86_64 alone, by naming aarch64 as its X86_TARGET. This serves vtium
    releases before alpha.14, whose Makefile has no INSTALL_TARGET.

    X86_TARGET names the cargo target and the folders the binaries are
    built in, and make install-tree checks their glibc and RELR there. The
    Makefile still fetches only the amd64 sysroot, and gives the linker,
    pkg-config and sysroot of the build to the x86_64 names alone, so the
    aarch64 sysroot is fetched here and the aarch64 names are set in the
    environment. The Makefile's x86_64 names would now give the aarch64
    linker and pkg-config to the build scripts and proc macros, which cargo
    builds for this x86_64 machine, so they are named on make's command
    line, which outranks the Makefile, with the x86_64 tools and sysroot
    they have in the release's own x86_64 build. The amd64 sysroot is
    fetched here too, since those tools link against it. sysroot_dir(arch)
    is the folder of vtium's sysroot for arch."""
    wrap = os.path.join(src, "tools", "arm")
    return TreeBuild(
        "X86_TARGET",
        fetch=["arm64", "amd64"],
        env={
            "CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER": f"{wrap}/{TRIPLE}-cc",
            "PKG_CONFIG_aarch64_unknown_linux_gnu": f"{wrap}/{TRIPLE}-pkg-config",
            "PKG_CONFIG_SYSROOT_DIR_aarch64_unknown_linux_gnu": sysroot_dir("arm64"),
        },
        args=[
            f"X86_TARGET={TRIPLE}",
            f"CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER={wrap}/{HOST_TRIPLE}-cc",
            f"PKG_CONFIG_x86_64_unknown_linux_gnu={wrap}/{HOST_TRIPLE}-pkg-config",
            f"PKG_CONFIG_SYSROOT_DIR_x86_64_unknown_linux_gnu={sysroot_dir('amd64')}",
        ],
    )


def tree_build(src, sysroot_dir):
    """The INSTALL_TARGET build when vtium's Makefile names INSTALL_TARGET,
    else the X86_TARGET build."""
    if makefile_names_install_target(src):
        return install_target_build()
    return x86_target_build(src, sysroot_dir)


def sysroot(src, *args):
    """Runs vtium's tools/arm/sysroot with args, and gives what it prints."""
    return subprocess.run([os.path.join(src, "tools", "arm", "sysroot"), *args], cwd=src,
                          check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


# The machine readelf -h names in the header of a program or library built
# for aarch64.
MACHINE = "AArch64"
MACHINE_LINE = re.compile(r"^\s*Machine:\s*(.*?)\s*$", re.M)


def check_machine(tree):
    """Stops the build unless every ELF file the install tree stages under
    usr/bin and usr/lib is a program or library for aarch64, as readelf -h
    reads its header, and the tree stages at least one."""
    found = 0
    for top in ("usr/bin", "usr/lib"):
        for dirpath, dirnames, filenames in os.walk(os.path.join(tree, top)):
            dirnames.sort()
            for name in sorted(filenames):
                path = os.path.join(dirpath, name)
                if os.path.islink(path):
                    continue
                with open(path, "rb") as f:
                    if f.read(4) != b"\x7fELF":
                        continue
                found += 1
                header = subprocess.run(["readelf", "-h", path], capture_output=True, text=True).stdout
                machine = MACHINE_LINE.search(header)
                if not machine or machine.group(1) != MACHINE:
                    die(f"{path} is built for {machine.group(1) if machine else 'no machine readelf reads'}, "
                        f"not {MACHINE}; vtium's make install-tree built it for another target")
    if not found:
        die(f"{tree} stages no program under usr/bin or usr/lib")


def build_tree(src, out, tree, flavour=None):
    """Stages vtium's install tree for aarch64 in tree, through vtium's own
    Makefile, with the Rust builds in OUT/target, for flavour (the CPU
    flavour when it is None): with its features, and with its HWACCEL when
    it names one."""
    flavour = flavour or flavours.CPU
    env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(out, "target"))
    make = ["make", "--no-print-directory", "-C", src]
    # The font files every install tree carries: staged once, and checked
    # against their pins on every build.
    if subprocess.run(make + ["font-files-check"], env=env, capture_output=True).returncode:
        subprocess.run(make + ["font-files", "cullet-mono"], env=env, check=True)
    build = tree_build(src, lambda arch: sysroot(src, "dir", arch))
    print(f"demo: vtium's make install-tree builds for {TRIPLE} through its {build.how}",
          file=sys.stderr)
    for arch in build.fetch:
        subprocess.run([os.path.join(src, "tools", "arm", "sysroot"), "fetch", arch], cwd=src,
                       env=env, check=True)
    env.update(build.env)
    shutil.rmtree(tree, ignore_errors=True)
    settings = [f"HWACCEL={flavour.hwaccel}"] if flavour.hwaccel else []
    subprocess.run(make + ["install-tree", *build.args, f"FEATURES={flavour.features}", *settings,
                           f"FRITS={FRITS}", f"FRIT_LAYERS={FRIT_LAYERS}", f"DESTDIR={tree}"],
                   env=env, check=True)
    check_machine(tree)


class Stage:
    """The image's root as it is staged, with the component each file and
    link comes from, which the licence list names."""

    def __init__(self, root):
        self.root = root
        self.component = {}

    def path(self, rel):
        return os.path.join(self.root, rel)

    def _claim(self, rel, component):
        if rel in self.component:
            die(f"{rel} is staged twice, from {self.component[rel]} and from {component}")
        if os.path.lexists(self.path(rel)):
            die(f"{rel} is already in the image's root")
        # The Debian root has links of its own, some of them absolute, and
        # nothing is written through one to a file of this machine's.
        if not fetch.inside(os.path.dirname(self.path(rel)), self.root):
            die(f"{rel} would be written through a link that leads out of the image's root")
        self.component[rel] = component
        os.makedirs(os.path.dirname(self.path(rel)) or self.root, exist_ok=True)

    def file(self, src, rel, component, follow=True, within=None, _folder=None):
        """Copies the file src to rel, or the folder src and all it holds. A
        link is copied as a link unless follow is set, in which case the
        file or folder it names is copied; in a folder that follow copies,
        a relative link to a file of the same folder stays a link, as the
        package has it. With within, the folder a package was unpacked
        into, every path followed must stay inside it, so that a link in
        the package never takes a file of this machine's."""
        if follow and within and not fetch.inside(src, within):
            die(f"{src} leads to {os.path.realpath(src)}, outside {within}")
        if (follow and _folder and os.path.islink(src) and not os.readlink(src).startswith("/")
                and fetch.inside(src, _folder)):
            follow = False
        if os.path.isdir(src) and (follow or not os.path.islink(src)):
            folder = _folder or (os.path.realpath(src) if follow else None)
            for name in sorted(os.listdir(src)):
                self.file(os.path.join(src, name), f"{rel}/{name}", component, follow, within, folder)
            os.makedirs(self.path(rel), exist_ok=True)
            return
        self._claim(rel, component)
        if os.path.islink(src) and not follow:
            os.symlink(os.readlink(src), self.path(rel))
        else:
            shutil.copyfile(src, self.path(rel))
            shutil.copymode(src, self.path(rel))

    def data(self, rel, data, component, mode=0o644):
        self._claim(rel, component)
        with open(self.path(rel), "wb") as f:
            f.write(data)
        os.chmod(self.path(rel), mode)

    def link(self, rel, target, component):
        self._claim(rel, component)
        os.symlink(target, self.path(rel))

    def files(self):
        return sorted(self.component)

    def share_copies(self, prefix):
        """Replaces each file under prefix that holds the same bytes as an
        earlier one, in path order, with a link to that one. glibc's
        locales share most of their data, as links between their folders
        in the package."""
        first = {}
        for rel in self.files():
            full = self.path(rel)
            if not rel.startswith(prefix + "/") or os.path.islink(full):
                continue
            with open(full, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            if digest in first:
                os.remove(full)
                os.symlink(os.path.relpath(self.path(first[digest]), os.path.dirname(full)), full)
            else:
                first[digest] = rel


def read_licences(path):
    components, rules = {}, []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            if cols[0] == "component" and len(cols) == 4:
                components[cols[1]] = (cols[2], cols[3])
            elif cols[0] == "path" and len(cols) == 3:
                rules.append((cols[1], cols[2]))
            elif cols[0] in ("package", "root") and len(cols) == 3:
                # The Debian root's rows, which build/root.py reads.
                continue
            else:
                die(f"{path}:{n}: a row is a component row of 4 columns, or a path, "
                    "package or root row of 3")
    for pattern, component in rules:
        if component not in components:
            die(f"{path}: the path row {pattern} names {component}, which has no component row")
    return components, rules


# The folders of licence texts and fonts: a file in one matches only a
# licences.tsv row whose pattern starts with that folder, so that no broad
# row gives a new licence text or font to the wrong component.
GUARDED = ("usr/share/licenses/", "usr/share/vtium/fonts/")


def classify(rules, rel):
    """The component licences.tsv's rules give rel to. A file no rule
    matches stops the build."""
    guard = next((g for g in GUARDED if rel.startswith(g)), "")
    for pattern, component in rules:
        if pattern.startswith(guard) and fnmatch.fnmatchcase(rel, pattern):
            return component
    die(f"build/licences.tsv gives {rel} to no component; add a path row for it")


def stage_tree(stage, tree, licence_rules):
    """vtium's install tree."""
    for dirpath, dirnames, filenames in os.walk(tree):
        dirnames.sort()
        for name in sorted(filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, tree)
            stage.file(full, rel, classify(licence_rules, rel), follow=False)


def stage_debs(stage, pins, inputs_dir, downloads):
    """The Debian packages: unpacked, and the files DEB_FILES names taken,
    with each package's copyright file."""
    for name, files in DEB_FILES.items():
        pin = pins[name]
        unpacked = os.path.join(inputs_dir, name)
        shutil.rmtree(unpacked, ignore_errors=True)
        fetch.unpack_deb(fetch.fetch(pin, downloads), unpacked)
        for inner, rel in files:
            path = os.path.join(unpacked, inner)
            if not os.path.lexists(path):
                die(f"{name} {pin.version} has no {inner}")
            stage.file(path, rel, name, follow=True, within=unpacked)
        doc = os.path.join(unpacked, "usr/share/doc", name)
        if os.path.islink(doc):
            # libgcc-s1's folder is a link to gcc-12-base's, which the
            # image takes too.
            if os.readlink(doc) not in DEB_FILES:
                die(f"{name}'s documentation is in {os.readlink(doc)}, which the image does not take")
            stage.link(f"usr/share/doc/{name}", os.readlink(doc), name)
        else:
            stage.file(os.path.join(doc, "copyright"), f"usr/share/doc/{name}/copyright", name,
                       within=unpacked)

    stage.share_copies("usr/lib/locale")


def stage_fonts(stage, pins, downloads, extra=()):
    """The fonts, each release's licence text, and the list that activates
    the fonts, so that vtium's font helper may read them. extra names fonts
    already staged that the list activates too."""
    fonts = list(extra)
    for name, family in NOTO_FAMILIES.items():
        archive = fetch.fetch(pins[name], downloads)
        for face in ("Regular", "Bold"):
            rel = f"{NOTO}/{family}-{face}.ttf"
            stage.data(rel, fetch.read_zip_member(archive, f"{family}/hinted/ttf/{family}-{face}.ttf"), name)
            fonts.append(rel)
        stage.data(f"usr/share/licenses/{name}/OFL.txt",
                   fetch.read_zip_member(archive, NOTO_LICENCE.get(name, "OFL.txt")), name)
    archive = fetch.fetch(pins["noto-sans-cjk-jp"], downloads)
    rel = f"{NOTO_CJK}/NotoSansCJKjp-Regular.otf"
    stage.data(rel, fetch.read_zip_member(archive, "NotoSansCJKjp-Regular.otf"), "noto-sans-cjk-jp")
    fonts.append(rel)
    stage.data("usr/share/licenses/noto-sans-cjk-jp/LICENSE",
               fetch.read_zip_member(archive, "LICENSE"), "noto-sans-cjk-jp")
    rel = f"{NOTO}/NotoColorEmoji.ttf"
    stage.file(fetch.fetch(pins["noto-color-emoji"], downloads), rel, "noto-color-emoji")
    fonts.append(rel)
    stage.file(fetch.fetch(pins["noto-color-emoji-licence"], downloads),
               "usr/share/licenses/noto-color-emoji/LICENSE", "noto-color-emoji-licence")
    batch = (
        "# The fonts the demo image carries for the font sets of vtium's locale mode\n"
        + ("# scripts and of vtium's review. vtium-demo's builder wrote this list, and\n"
           "# vtium reads it beside /etc/vtium/batch.conf, so these fonts are active from\n"
           "# the first start.\n\n" if extra else
           "# scripts. vtium-demo's builder wrote this list, and vtium reads it beside\n"
           "# /etc/vtium/batch.conf, so these fonts are active from the first start.\n\n")
        + "".join(f"/{f}\n" for f in sorted(fonts))
    )
    stage.data(BATCH_LIST, batch.encode(), "vtium-demo")


def stage_from_vtium_source(stage, src, licence_rules):
    """The sample pictures, the locale mode scripts and the VT review's
    files, from vtium's source."""
    photos = os.path.join(src, "tools/tier3/showcase-photos")
    for name in sorted(os.listdir(photos)):
        rel = f"{PICTURES}/{name}"
        stage.file(os.path.join(photos, name), rel, classify(licence_rules, rel))
    scripts = os.path.join(src, "tools/vt/locale")
    for name in sorted(os.listdir(scripts)):
        if name.endswith(".sh"):
            stage.file(os.path.join(scripts, name), f"{LOCALE_SCRIPTS}/{name}", "vtium")
    for rel in review_files(src):
        stage.file(os.path.join(src, "tools/vt", rel), f"{REVIEW}/{rel}", "vtium")


INITTAB = "etc/inittab"
REVIEW_SERVICE = "/usr/lib/vtium-demo/review-fonts-service"


def without_review_service(table):
    """busybox init's table without the line that starts the font service,
    for the initramfs images, which have no apt for it to run."""
    lines = table.decode().splitlines(keepends=True)
    kept = [line for line in lines if line.startswith("#") or REVIEW_SERVICE not in line]
    if len(kept) == len(lines):
        die(f"guest/{INITTAB} starts no {REVIEW_SERVICE}")
    return "".join(kept).encode()


def stage_guest(stage, init="usr/bin/busybox", edits=None):
    """The guest system's own files, then the links and folders it boots
    with. The kernel runs /init, which is init, busybox's init unless the
    flavour names another; /usr is merged, so the loader the binaries name,
    /lib/ld-linux-aarch64.so.1, is found through lib. edits maps a file's
    path in the image to a function that gives the flavour's copy of it
    from the guest's bytes."""
    edits = edits or {}
    guest = os.path.join(REPO, "guest")
    for dirpath, dirnames, filenames in os.walk(guest):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, guest)
            if rel in edits:
                with open(full, "rb") as f:
                    data = edits[rel](f.read())
                stage.data(rel, data, "vtium-demo", mode=stat.S_IMODE(os.stat(full).st_mode))
            else:
                stage.file(full, rel, "vtium-demo", follow=False)
    for rel, target in [
        ("bin", "usr/bin"), ("sbin", "usr/sbin"), ("lib", "usr/lib"),
        ("init", init), ("usr/bin/sh", "busybox"),
        ("usr/sbin/init", "../bin/busybox"),
        ("usr/lib/ld-linux-aarch64.so.1", "aarch64-linux-gnu/ld-linux-aarch64.so.1"),
    ]:
        stage.link(rel, target, "vtium-demo")
    for rel in EMPTY_DIRS:
        os.makedirs(stage.path(rel), exist_ok=True)


def stage_boing(stage, src, inputs_dir, licence_rules):
    """The live Boing Ball, built from programs/boing for aarch64 in a
    folder of inputs_dir (build/boing.py). The guest's vtium-demo-boing
    runs it."""
    try:
        boing.stage(stage, src, os.path.join(inputs_dir, "vtium-demo-boing"),
                    lambda rel: classify(licence_rules, rel))
    except boing.BuildError as e:
        die(str(e))


def stage_root(stage, src, tree, pins, inputs_dir, downloads, licence_rules, disk=None):
    """Stages the image's root, each part in turn, and with disk, a Stage,
    the GPU flavour's disk and the files in the image that go with it."""
    stage_tree(stage, tree, licence_rules)
    stage_debs(stage, pins, inputs_dir, downloads)
    stage_fonts(stage, pins, downloads)
    stage_from_vtium_source(stage, src, licence_rules)
    frames.stage_video(stage, lambda rel: classify(licence_rules, rel))
    stage_boing(stage, src, inputs_dir, licence_rules)
    if disk is None:
        stage_guest(stage, edits={INITTAB: without_review_service})
    else:
        gpu.stage_disk(disk, stage, pins, inputs_dir, downloads, die)
        stage_guest(stage, init=gpu.INIT,
                    edits={gpu.VTIUM_CONF: lambda data: gpu.vtium_conf(data, die),
                           INITTAB: without_review_service})


def stage_debian_root(stage, src, tree, pins, root_pins, inputs_dir, downloads, licence_rules, owners):
    """Stages the Debian flavour's root (build/root.py): trixie-slim's root,
    the packages vtium needs, vtium's tree and the files from vtium's
    source, the locale folders, the fonts, with the review's fonts that no
    Debian package holds (reviewfonts.py), the video, the Boing Ball and the
    guest's files. owners gathers the owners and modes the packer
    gives."""
    rootfs.unpack_tarball(fetch.fetch(root_pins[rootfs.TARBALL], downloads), stage.root, owners)
    for name in rootfs.PACKAGES:
        rootfs.install_package(stage.root, owners, name, fetch.fetch(root_pins[name], downloads))
    stage_tree(stage, tree, licence_rules)
    rootfs.stage_locales(stage, root_pins, inputs_dir, downloads, LOCALES)
    stage_fonts(stage, pins, downloads, reviewfonts.stage(stage, pins, inputs_dir, downloads))
    stage_from_vtium_source(stage, src, licence_rules)
    frames.stage_video(stage, lambda rel: classify(licence_rules, rel))
    stage_boing(stage, src, inputs_dir, licence_rules)
    owners.update(rootfs.stage_guest(stage, os.path.join(REPO, "guest")))


def licence_list(stage, pins, components, vtium_rev, demo_rev, disk_rows=(), packages=None):
    """The image's licence list: a row for each file and link of stage, and
    for each of disk_rows, (path, component): the files of the GPU
    flavour's disk at the paths they have once it is mounted, or the files
    of the Debian root that the builder did not stage. packages gives the
    version, licence and source of each Debian package of the root."""
    rows = []
    packages = packages or {}
    named = dict(stage.component)
    named.update(disk_rows)
    for rel in sorted(named) + [LICENCE_LIST]:
        name = named.get(rel, "vtium-demo")
        if name in packages:
            version, licence, source = packages[name]
        elif name in pins:
            pin = pins[name]
            version, licence, source = pin.version, pin.licence, pin.source
        else:
            licence, source = components[name]
            version = {"vtium": vtium_rev, "vtium-demo": demo_rev}.get(name, "-")
        source = source.replace("{vtium}", vtium_rev).replace("{demo}", demo_rev)
        rows.append(f"/{rel}\t{name}\t{version}\t{licence}\t{source}\n")
    head = (
        "# The licence of every file in this image, and where its source is. vtium-demo's\n"
        "# builder wrote this list. The columns: the file, the component it comes from,\n"
        "# the component's version, its licence, and where the source of that version is.\n"
        "# The licence texts are in /usr/share/licenses, /usr/share/doc and\n"
        "# /usr/share/common-licenses.\n"
    )
    if packages:
        head += ("# A Debian package's version is the one in /var/lib/dpkg/status, and its\n"
                 "# licence is the one its copyright file in /usr/share/doc states.\n")
    elif disk_rows:
        head += (f"# The files under /{gpu.MESA_MOUNT} are on the disk {flavours.GPU.disk},\n"
                 "# which /init mounts there.\n")
    return (head + "".join(sorted(rows))).encode()


def pack(root, image, mtime):
    entries = newc.from_tree(root, ATTRS)
    # The archive's own root, which from_tree leaves out. Without it the
    # kernel leaves / at 1777, and vtium refuses every font and batch file
    # under a folder other users can change.
    entries.append(newc.Entry(".", "dir", 0o755))
    # The kernel opens /dev/console for init before init mounts /dev.
    entries.append(newc.Entry("dev/console", "char", 0o600, rdev=(5, 1)))
    raw = image + ".cpio"
    with open(raw, "wb") as f:
        size = newc.write(entries, f, mtime)
    os.makedirs(os.path.dirname(image) or ".", exist_ok=True)
    with open(raw, "rb") as f, open(image + ".part", "wb") as gz:
        subprocess.run(["gzip", "-n", "-9", "-c"], stdin=f, stdout=gz, check=True)
    os.rename(image + ".part", image)
    os.remove(raw)
    return size


def build_debian_root(stage, src, tree, pins, components, rules, work, downloads, image, mtime,
                      vtium_rev, demo_rev):
    """Stages the Debian root in stage, writes its licence list and packs it
    as the EROFS disk image."""
    owners = {}
    try:
        root_pins = rootfs.read_pins()
        stage_debian_root(stage, src, tree, pins, root_pins, os.path.join(work, "inputs"), downloads,
                          rules, owners)
        rootfs.stage_distro(stage, vtium_rev, demo_rev)
        # apt's lists for the site's copy of Debian, so that apt in the
        # guest knows its packages with no apt-get update.
        mirror.stage_lists(stage, mirror.gather(downloads),
                           lambda rel, data: rootfs.replace_data(stage, rel, data))
        packages, root_rules = rootfs.read_licences(os.path.join(HERE, "licences.tsv"))
        rows = rootfs.licence_rows(stage, root_rules)
        known = set(components) | set(root_pins) | set(pins)
        packages = rootfs.package_rows(stage.root, packages, components)
        unknown = sorted({c for _, c in rows if c not in known and c not in packages})
        if unknown:
            die(f"build/licences.tsv's root rows name {', '.join(unknown)}, which is no package "
                "of the root and has no component row")
        stage.data(LICENCE_LIST, licence_list(stage, dict(pins, **root_pins), components, vtium_rev,
                                              demo_rev, rows, packages), "vtium-demo")
        size = rootfs.pack(stage.root, owners, image, mtime)
    except (fetch.PinError, rootfs.RootError, mirror.MirrorError) as e:
        die(str(e))
    print(f"demo: {image}: {os.path.getsize(image)} bytes, {size} unpacked, "
          f"vtium {vtium_rev[:12]}, SOURCE_DATE_EPOCH {mtime}")


def parse_args(argv=None):
    """The command line. One of --vtium, --tag and --commit names the vtium
    to build, and --commit takes a full SHA, so that it names one commit
    for as long as the repository has it."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("image")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--vtium")
    which.add_argument("--tag")
    which.add_argument("--commit")
    p.add_argument("--out", default=os.path.join(REPO, "out"))
    p.add_argument("--work")
    p.add_argument("--image")
    p.add_argument("--disk")
    p.add_argument("--tree")
    p.add_argument("--flavour", default=flavours.CPU.name, choices=sorted(flavours.FLAVOURS))
    args = parser.parse_args(argv)
    if args.commit is not None and not versions.is_commit(args.commit):
        p.error(f"--commit {args.commit} is not a full commit SHA, 40 lowercase hex digits")
    return args


def main():
    args = parse_args()
    flavour = flavours.named(args.flavour)

    out = os.path.abspath(args.out)
    work = os.path.abspath(args.work or os.path.join(out, flavour.work))
    image = os.path.abspath(args.image or os.path.join(out, flavour.image))
    disk_image = os.path.abspath(args.disk or os.path.join(os.path.dirname(image), flavour.disk)) \
        if flavour.disk else None
    downloads = os.path.join(out, "downloads")
    src = vtium_checkout(args, out, fetch.read_settings(os.path.join(HERE, "pins.tsv"))["vtium-key"])
    vtium_rev = git(src, "rev-parse", "HEAD")
    if git(src, "status", "--porcelain", "--untracked-files=no"):
        print(f"demo: note: {src} has changes not committed, so the image is not {vtium_rev}'s",
              file=sys.stderr)
    demo_rev = git(REPO, "rev-parse", "HEAD")
    mtime = int(os.environ.get("SOURCE_DATE_EPOCH") or git(src, "log", "-1", "--format=%ct"))

    tree = os.path.abspath(args.tree) if args.tree else os.path.join(work, "tree")
    if not args.tree:
        build_tree(src, out, tree, flavour)
    try:
        pins = fetch.read_pins(os.path.join(HERE, "pins.tsv"), os.path.join(src, "tools/arm/pin.tsv"))
    except fetch.PinError as e:
        die(str(e))
    components, rules = read_licences(os.path.join(HERE, "licences.tsv"))

    root = os.path.join(work, "root")
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root)
    stage = Stage(root)
    if flavour.root:
        build_debian_root(stage, src, tree, pins, components, rules, work, downloads, image, mtime,
                          vtium_rev, demo_rev)
        return
    disk = None
    if disk_image:
        disk_root = os.path.join(work, "disk")
        shutil.rmtree(disk_root, ignore_errors=True)
        os.makedirs(disk_root)
        disk = Stage(disk_root)
    try:
        stage_root(stage, src, tree, pins, os.path.join(work, "inputs"), downloads, rules, disk)
    except fetch.PinError as e:
        die(str(e))
    extra = gpu.disk_rows(disk) if disk else ()
    stage.data(LICENCE_LIST, licence_list(stage, pins, components, vtium_rev, demo_rev, extra),
               "vtium-demo")

    size = pack(root, image, mtime)
    print(f"demo: {image}: {os.path.getsize(image)} bytes, {size} unpacked, "
          f"vtium {vtium_rev[:12]}, SOURCE_DATE_EPOCH {mtime}")
    if disk:
        gpu.pack_disk(disk.root, disk_image, mtime)
        print(f"demo: {disk_image}: {os.path.getsize(disk_image)} bytes")


if __name__ == "__main__":
    main()
