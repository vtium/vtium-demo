"""The Debian flavour's root: Debian 13's trixie-slim root for arm64, with
vtium's install tree, the packages vtium needs that trixie-slim lacks and the
demo's own files, packed as an EROFS file system labelled kwroot. The GPU
flavour's root is built the same way, with its own vtium and with trixie's
Mesa (MESA, gpu.py). The VM flavour's root is the GPU flavour's for amd64,
from the rows of root.tsv for amd64 (pins_for), written as a tar archive
(pack_tar), with no name for unkernel's base (build/flavours.py), and with
sudo, which gives the demo user root (VM_PACKAGES).

unkernel's base initramfs mounts a disk labelled kwroot read-only as the
lower layer of its overlay root and runs the disk's /sbin/init. unkernel's
guest/README.md says so under "Adding a distro". The root therefore carries
an /sbin/init, which is busybox's init here, and none of the files of
unkernel's kw layer, which the base puts on top of every root.

demo.py builds the root in these steps, with the functions below:

1. unpack_tarball unpacks the pinned trixie-slim tarball (root.tsv) with
   Python's tar reader and keeps each entry's owner and mode for the
   packer. The setuid and setgid bits are dropped, because the browser's
   roots run no program that raises its privileges, and check_image.py
   refuses them. The one bit kept is sudo's, in the VM's root (SETUID).
2. install_package unpacks each package of PACKAGES whole, and in the GPU
   flavour's root each of MESA too, and in the VM's each of VM_PACKAGES,
   and records it in dpkg's database the way dpkg records a package it
   installs, so dpkg and apt know it: its files in info/NAME.list, its
   control files beside it, and its stanza in the status file. A package
   that ships a maintainer script stops the build, because no script of
   the root's can run on this machine, unless CONFIGURED gives what its
   scripts do on a first install, which the builder does in their place.
   A trigger that a package activates is left pending for the package that
   waits on it, so the guest's next dpkg run handles it: libxkbcommon0
   leaves ldconfig pending for libc-bin.
3. demo.py stages vtium's install tree, the fonts, the pictures, the
   review's files, the video and the Boing Ball into the root.
4. stage_locales takes the folders of the locale mode scripts' locales
   from trixie's locales-all, which the root does not install whole.
5. stage_guest stages the demo's guest/ files. Two of them replace
   Debian's: /etc/profile and /etc/hostname. The account files merge: the
   demo's users and groups join Debian's, and Debian's lines stay as they
   are. /usr/sbin/init leads to busybox. A guest file of GUEST_MODES
   takes the mode given there, such as the VM's sudoers rule's 0440. stage_distro names the root for
   unkernel's base in /usr/lib/kw-distro and /usr/lib/kw-image, so that the
   base keeps the visitor's changes on the data disk. mirror.py's
   stage_lists puts apt's lists of the site's copy of Debian in
   /var/lib/apt/lists, and a debian.sources that names only that copy's
   suite in place of Debian's, so apt in the guest installs the review's
   packages with no apt-get update.
6. licence_rows gives every file and link that demo.py did not stage to
   the Debian package that owns it, as dpkg's lists name it, or to the
   component a root row of licences.tsv names.
7. pack writes the root as a tar archive in path order, with every time
   SOURCE_DATE_EPOCH and the owners and modes the steps above kept, and
   mkfs.erofs packs the archive. Two builds from the same vtium tree and
   the same pins give the same bytes. The VM flavour's root is that tar
   archive itself (pack_tar).
"""

import fnmatch
import hashlib
import io
import os
import re
import shutil
import stat
import subprocess
import tarfile

import fetch

HERE = os.path.dirname(os.path.abspath(__file__))
PINS = os.path.join(HERE, "root.tsv")
# The pin of the root's tarball, and of the package the locale folders
# come from.
TARBALL = "debian-trixie-slim"
LOCALES = "locales-all"
# The packages the root installs on top of trixie-slim: vtium's keyboard
# library, which trixie-slim lacks, with its keyboard layouts, and busybox,
# which serves as init.
PACKAGES = ("busybox-static", "libxkbcommon0", "xkb-data")
# The packages the GPU flavour's root installs on top of those: trixie's
# Mesa, as vtium's GPU path loads it, and every package that Mesa's depend
# on in turn that trixie-slim lacks, so that dpkg and apt find the root
# whole. vtium opens libEGL.so.1, glvnd's, which loads Mesa's EGL through
# its vendor file, and libgbm.so.1, which loads its backend gbm/dri_gbm.so.
# Mesa's EGL and that backend both link Mesa's Gallium driver,
# libgallium-VERSION.so, which holds virtio_gpu's virgl driver. Mesa's
# libgl1-mesa-dri, whose files only an X server's driver loader opens, and
# the Vulkan loader it needs stay out. gpu.py lists what vtium loads.
MESA = (
    "libegl1", "libglvnd0", "libegl-mesa0", "libgbm1", "mesa-libgallium",
    "libdrm2", "libdrm-common", "libdrm-amdgpu1", "libllvm19", "libz3-4", "libxml2",
    "libedit2", "libffi8", "libelf1t64", "libsensors5", "libsensors-config", "libexpat1",
    "libwayland-client0", "libwayland-server0", "libx11-6", "libx11-data", "libx11-xcb1",
    "libxau6", "libxdmcp6", "libxcb1", "libxcb-dri3-0", "libxcb-present0", "libxcb-randr0",
    "libxcb-shm0", "libxcb-sync1", "libxcb-xfixes0", "libxshmfence1",
)
# The packages Mesa needs on a machine beyond those of MESA: on amd64,
# mesa-libgallium also depends on Intel's libdrm, which needs libpciaccess.
MESA_MORE = {"amd64": ("libdrm-intel1", "libpciaccess0")}
# The packages the VM flavour's root installs on top of those: sudo, by
# which the demo user installs other programs with apt (the maintainer's
# decision 231 of 2026-12-02), and the AppArmor library it needs, which
# trixie-slim lacks. The browser's roots have no sudo.
VM_PACKAGES = ("libapparmor1", "sudo")
# The packages whose maintainer scripts the builder has read, with what
# those scripts do on a first install, which the builder does in their
# place: the modes they set, path -> mode. sudo's postinst makes
# /etc/sudoers root's and mode 0440; the rest of its scripts act only on an
# upgrade, a removal or a purge, or through programs the root lacks
# (systemd-tmpfiles, and update-rc.d and invoke-rc.d for its init script,
# which busybox init does not run). The scripts stay in dpkg's info folder,
# so that dpkg runs them when the visitor removes or upgrades the package.
CONFIGURED = {"sudo": {"etc/sudoers": 0o440}}
# The one file whose setuid bit the builder keeps: sudo's, which raises the
# demo user's privileges, as the VM's /etc/sudoers.d/demo allows.
SETUID = {"usr/bin/sudo"}
# The guest's files that take a mode of their own, which git cannot keep:
# sudo reads a rule in /etc/sudoers.d only when it is root's and no other
# user may write it, and visudo asks for mode 0440.
GUEST_MODES = {"etc/sudoers.d/demo": (0o440, 0, 0)}
LABEL = "kwroot"
UUID = "00000000-0000-0000-0000-000000000000"

DPKG = "var/lib/dpkg"
STATUS = f"{DPKG}/status"
INFO = f"{DPKG}/info"
# The control files of a package that are maintainer scripts.
SCRIPTS = ("preinst", "postinst", "prerm", "postrm", "config")
SPECIAL = stat.S_ISUID | stat.S_ISGID

# The guest's files that replace Debian's, and those that merge with
# Debian's. Any other guest file that Debian's root already has stops the
# build.
REPLACE = {"etc/profile", "etc/hostname"}
ACCOUNTS = ("etc/passwd", "etc/group", "etc/shadow")
SHELLS = "etc/shells"
GSHADOW = "etc/gshadow"
# The init that unkernel's base runs, and the demo's home folder.
INIT = ("usr/sbin/init", "../bin/busybox")
HOME = ("home/demo", (0o755, 1000, 1000))
# The files that name the root for unkernel's base: the distribution's name,
# which names the folder of the visitor's changes on the data disk,
# /data/distros/NAME, and the image's id, which the base compares with the
# id those changes were last used with. Without a name the base keeps no
# change. unkernel's guest/README.md and .agents/data-disk.md say so.
KW_DISTRO = "usr/lib/kw-distro"
KW_IMAGE = "usr/lib/kw-image"
DISTRO = "vtiumdemo"
# What the base takes as a distribution's name.
DISTRO_NAME = re.compile(r"^[a-z0-9]+$")


class RootError(Exception):
    pass


def read_pins():
    return fetch.read_pins(PINS)


def mesa(arch):
    """Mesa's packages for the machine arch, Debian's name for it, as the
    GPU and VM flavours' roots install them."""
    return MESA + MESA_MORE.get(arch, ())


def all_packages():
    """Every package that some flavour's root installs on top of
    trixie-slim, for any machine."""
    return PACKAGES + MESA + tuple(p for more in MESA_MORE.values() for p in more) + VM_PACKAGES


# The machine of the browser's roots, whose rows of root.tsv carry no
# machine in their names, and the machine of a package's file, as its pool
# path names it.
FIRST_ARCH = "arm64"
DEB_ARCH = re.compile(r"_([a-z0-9]+)\.deb$")


def pins_for(pins, arch):
    """root.tsv's pins as the root for the machine arch takes them, by
    name. A row named NAME:ARCH pins NAME for that machine; the rows
    without a machine in their name pin it for arm64, the machine of the
    browser's roots. So for another machine each NAME:ARCH row takes the
    place of NAME's, and a deb row whose file is another machine's package
    is left out, so that a package with no row for arch is missing rather
    than taken for the wrong machine. A row of an Architecture: all package,
    or a file row, serves every machine."""
    out = {}
    for name, pin in pins.items():
        base, _, machine = name.partition(":")
        if machine:
            continue
        found = DEB_ARCH.search(pin.url) if pin.kind == "deb" else None
        if arch != FIRST_ARCH and found and found.group(1) not in (arch, "all"):
            continue
        out[base] = pin
    if arch != FIRST_ARCH:
        for name, pin in pins.items():
            base, _, machine = name.partition(":")
            if machine == arch:
                out[base] = pin
    return out


def read_licences(path):
    """The root's rows of licences.tsv: package rows, NAME -> LICENCE, which
    give each Debian package of the root its licence as its copyright file
    states it, and root rows, (PATTERN, COMPONENT) in order, which give a
    file no package owns to a package or a component."""
    packages, rules = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            cols = line.rstrip("\n").split("\t")
            if cols[0] == "package" and len(cols) == 3:
                packages[cols[1]] = cols[2]
            elif cols[0] == "root" and len(cols) == 3:
                rules.append((cols[1], cols[2]))
    return packages, rules


def unpack_tarball(path, root, owners):
    """Unpacks the root's tarball into root, which must be empty, and records
    each entry's owner and mode in owners, without setuid and setgid."""
    with tarfile.open(path, "r:gz") as tar:
        fetch.unpack_members(tar, root, path, owners, strict=True)
    for rel, (mode, uid, gid) in owners.items():
        owners[rel] = (mode & ~SPECIAL, uid, gid)


# A stanza of dpkg's status file, and its fields.
FIELD = re.compile(r"^([A-Za-z0-9-]+):", re.M)


def stanzas(text):
    """The stanzas of a status or control file, each as its text without the
    blank line that ends it."""
    return [s for s in re.split(r"\n\n+", text.strip("\n")) if s]


def field(stanza, name):
    found = re.search(rf"^{name}: *(.*)$", stanza, re.M)
    return found.group(1).strip() if found else None


def info_name(control):
    """The name dpkg gives the package's files in its info folder: NAME, or
    NAME:ARCH for a package that may be installed for several machines."""
    name = field(control, "Package")
    if field(control, "Multi-Arch") == "same":
        return f"{name}:{field(control, 'Architecture')}"
    return name


def install_package(root, owners, name, deb):
    """Unpacks the Debian package deb into root and records it in dpkg's
    database, as dpkg records a package it installs. Returns the paths it
    installed."""
    kind, body = fetch._deb_member(deb, "control.tar")
    control_files = {}
    with tarfile.open(fileobj=io.BytesIO(body), mode=f"r:{kind}") as tar:
        for m in tar.getmembers():
            rel = fetch._safe_member(m.name, deb)
            if m.isreg() and "/" not in rel:
                control_files[rel] = tar.extractfile(m).read()
    control = control_files.pop("control").decode()
    if field(control, "Package") != name:
        raise RootError(f"{deb} holds the package {field(control, 'Package')}, not {name}")
    scripts = sorted(set(control_files) & set(SCRIPTS))
    if scripts and name not in CONFIGURED:
        raise RootError(f"{name} has the maintainer scripts {', '.join(scripts)}, "
                        "which cannot run on this machine")
    kind, body = fetch._deb_member(deb, "data.tar")
    added = {}
    with tarfile.open(fileobj=io.BytesIO(body), mode=f"r:{kind}") as tar:
        listed = ["/."] + ["/" + fetch._safe_member(m.name, deb) for m in tar.getmembers()
                           if fetch._safe_member(m.name, deb)]
        fetch.unpack_members(tar, root, deb, added, strict=True)
    added.pop(".", None)
    for rel, (mode, uid, gid) in added.items():
        owners[rel] = (mode if rel in SETUID else mode & ~SPECIAL, uid, gid)
    for rel, mode in CONFIGURED.get(name, {}).items():
        if rel not in added:
            raise RootError(f"{name} has no /{rel}, whose mode its scripts set")
        owners[rel] = (mode, 0, 0)

    base = os.path.join(root, INFO, info_name(control))
    files = dict(control_files, list=("\n".join(listed) + "\n").encode())
    for ext, data in sorted(files.items()):
        with open(f"{base}.{ext}", "xb") as f:
            f.write(data)
        # dpkg runs a maintainer script from here, so it keeps its x bits.
        os.chmod(f"{base}.{ext}", 0o755 if ext in SCRIPTS else 0o644)

    stanza = control.strip("\n")
    lines = stanza.split("\n")
    lines.insert(1, "Status: install ok installed")
    conffiles = control_files.get("conffiles", b"").decode().split()
    if conffiles:
        lines.append("Conffiles:")
        for path in conffiles:
            with open(os.path.join(root, path.lstrip("/")), "rb") as f:
                lines.append(f" {path} {hashlib.md5(f.read()).hexdigest()}")
    add_status(root, "\n".join(lines))
    pend_triggers(root, control_files.get("triggers", b"").decode())
    return [p.lstrip("/") for p in listed[1:]]


def add_status(root, stanza):
    """Adds stanza to dpkg's status file, which keeps its stanzas in the
    order of their package names."""
    path = os.path.join(root, STATUS)
    with open(path, encoding="utf-8") as f:
        old = stanzas(f.read())
    name = field(stanza, "Package")
    if any(field(s, "Package") == name for s in old):
        raise RootError(f"dpkg's status file has {name} already")
    new = sorted(old + [stanza], key=lambda s: field(s, "Package"))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(new) + "\n\n")


def pend_triggers(root, triggers):
    """For each trigger that triggers, a package's triggers file, activates,
    marks the packages that wait on it as having it pending, as dpkg marks
    them when it installs the package."""
    names = [line.split()[1] for line in triggers.splitlines()
             if line.split() and line.split()[0] in ("activate", "activate-await", "activate-noawait")]
    if not names:
        return
    info = os.path.join(root, INFO)
    waiting = {}
    for entry in sorted(os.listdir(info)):
        if not entry.endswith(".triggers"):
            continue
        package = entry[:-len(".triggers")].split(":")[0]
        with open(os.path.join(info, entry), encoding="utf-8") as f:
            for line in f:
                words = line.split()
                if len(words) == 2 and words[0] in ("interest", "interest-await", "interest-noawait") and words[1] in names:
                    waiting.setdefault(package, []).append(words[1])
    if not waiting:
        return
    path = os.path.join(root, STATUS)
    with open(path, encoding="utf-8") as f:
        old = stanzas(f.read())
    new = []
    for s in old:
        package = field(s, "Package")
        if package in waiting:
            pending = sorted(set((field(s, "Triggers-Pending") or "").split()) | set(waiting[package]))
            s = re.sub(r"^Triggers-Pending:.*\n?", "", s, flags=re.M).rstrip("\n")
            s = re.sub(r"^Status: install ok \S+$", "Status: install ok triggers-pending", s, flags=re.M)
            s += "\nTriggers-Pending: " + " ".join(pending)
        new.append(s)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(new) + "\n\n")


# Where snapshot.debian.org keeps the source of each version of a source
# package: the source package's name, then its version.
SNAPSHOT = "https://snapshot.debian.org/package/{}/{}/"
# A record's Source field: the source package's name, and its version in
# brackets when it differs from the binary package's, as for a binNMU.
SOURCE = re.compile(r"^([a-z0-9][a-z0-9+.-]+)(?: \(([^ ()]+)\))?$")


def source_of(name, version, source=None):
    """(source package, source version) of the binary package name at
    version, from the Source field of its record in dpkg's status file or in
    an archive's index. With no field the source has the package's own name
    and version; with a name alone, the package's version. A field of
    another form raises RootError."""
    if not source:
        return name, version
    found = SOURCE.match(source)
    if not found:
        raise RootError(f"{name} {version} names its source {source!r}, which is not a name "
                        "with an optional version in brackets")
    return found.group(1), found.group(2) or version


def source_link(name, version, source=None):
    """The source of the binary package name at version on
    snapshot.debian.org: its source package at that source's exact version."""
    return SNAPSHOT.format(*source_of(name, version, source))


def read_status(text):
    """The packages of the text of dpkg's status file: name -> (version,
    source package, source version)."""
    out = {}
    for s in stanzas(text):
        name, version = field(s, "Package"), field(s, "Version")
        out[name] = (version, *source_of(name, version, field(s, "Source")))
    return out


def packages(root):
    """The packages of dpkg's status file in root, as read_status gives
    them."""
    with open(os.path.join(root, STATUS), encoding="utf-8") as f:
        return read_status(f.read())


# A file of dpkg's info folder: the package's name, an optional :ARCH, and
# the kind of file.
INFO_FILE = re.compile(r"^(.+?)(?::[a-z0-9]+)?\.([a-z0-9]+)$")


def owners_of(root):
    """The package that owns each path in root, as dpkg's lists name it,
    with each package's own files in dpkg's info folder."""
    info = os.path.join(root, INFO)
    owned = {}
    for entry in sorted(os.listdir(info)):
        found = INFO_FILE.match(entry)
        if not found:
            continue
        package = found.group(1)
        owned[f"{INFO}/{entry}"] = package
        if found.group(2) != "list":
            continue
        with open(os.path.join(info, entry), encoding="utf-8") as f:
            for line in f:
                rel = line.rstrip("\n").lstrip("/")
                if rel and rel != ".":
                    owned.setdefault(rel, package)
    return owned


def stage_locales(stage, pins, inputs_dir, downloads, locales):
    """The folders of locales, from trixie's locales-all, at their paths in
    the package. The root takes them as files, so dpkg does not list
    locales-all as installed."""
    pin = pins[LOCALES]
    unpacked = os.path.join(inputs_dir, LOCALES)
    shutil.rmtree(unpacked, ignore_errors=True)
    fetch.unpack_deb(fetch.fetch(pin, downloads), unpacked)
    for loc in locales:
        rel = f"usr/lib/locale/{loc}"
        if not os.path.isdir(os.path.join(unpacked, rel)):
            raise RootError(f"{LOCALES} {pin.version} has no {rel}")
        stage.file(os.path.join(unpacked, rel), rel, LOCALES, follow=True, within=unpacked)
    stage.share_copies("usr/lib/locale")


def merge_lines(debian, guest, path):
    """Debian's lines of an account file, then each of the guest's whose
    name Debian's lacks. A group both have gains the guest's members. A new
    name whose id Debian's file already uses stops the build. Returns the
    merged text, the names added and the members added to each group."""
    lines = [line.split(":") for line in debian.splitlines() if line]
    names = {cols[0]: cols for cols in lines}
    ids = {cols[2] for cols in lines if len(cols) > 2 and path != "etc/shadow"}
    added, members = [], {}
    for line in guest.splitlines():
        if not line:
            continue
        cols = line.split(":")
        if cols[0] in names:
            if path == "etc/group":
                have = [m for m in names[cols[0]][3].split(",") if m]
                new = [m for m in cols[3].split(",") if m and m not in have]
                if new:
                    names[cols[0]][3] = ",".join(have + new)
                    members[cols[0]] = new
            continue
        if path != "etc/shadow" and cols[2] in ids:
            raise RootError(f"/{path}: the demo's {cols[0]} has the id {cols[2]}, which Debian's root uses")
        lines.append(cols)
        names[cols[0]] = cols
        added.append(cols[0])
    return "".join(":".join(cols) + "\n" for cols in lines), added, members


def merge_gshadow(debian, groups, added, members):
    """Debian's gshadow, with a line for each group the demo adds and the
    members the demo adds to Debian's groups."""
    lines = [line.split(":") for line in debian.splitlines() if line]
    by_name = {cols[0]: cols for cols in lines}
    for name, new in members.items():
        if name in by_name:
            have = [m for m in by_name[name][3].split(",") if m]
            by_name[name][3] = ",".join(have + [m for m in new if m not in have])
    for name in added:
        lines.append([name, "!", "", groups[name][3]])
    return "".join(":".join(cols) + "\n" for cols in lines)


def overlaid(guest, overlay=None):
    """The guest's files, rel -> the file staged at rel: guest's, with each
    file of the folder overlay in place of guest's file at the same path or
    beside guest's files."""
    out = {}
    for folder in (guest, overlay) if overlay else (guest,):
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames.sort()
            for name in sorted(filenames):
                full = os.path.join(dirpath, name)
                out[os.path.relpath(full, folder)] = full
    return out


def stage_guest(stage, guest, edits=None, overlay=None):
    """The guest's files on the root, the link /usr/sbin/init to busybox,
    and the demo's home folder. edits maps a guest file's path to a function
    that gives the flavour's copy of it from the guest's bytes; Debian's root
    must not have the file. overlay is a folder whose files the flavour
    takes in place of guest's, or beside them (overlaid). Returns the owners
    and modes of the entries it adds that differ from the packer's
    default."""
    edits = edits or {}
    texts = {}
    for rel, full in sorted(overlaid(guest, overlay).items()):
        there = stage.path(rel)
        if rel in edits:
            if os.path.lexists(there):
                raise RootError(f"guest/{rel} would replace Debian's /{rel}")
            with open(full, "rb") as f:
                stage.data(rel, edits[rel](f.read()), "vtium-demo",
                           mode=stat.S_IMODE(os.stat(full).st_mode))
            continue
        if not os.path.lexists(there):
            stage.file(full, rel, "vtium-demo", follow=False)
            continue
        if rel in REPLACE:
            os.remove(there)
            stage.file(full, rel, "vtium-demo", follow=False)
        elif rel in ACCOUNTS or rel == SHELLS:
            with open(there, encoding="utf-8") as f:
                texts[rel] = f.read()
            with open(full, encoding="utf-8") as f:
                texts[rel + ":guest"] = f.read()
        else:
            raise RootError(f"guest/{rel} would replace Debian's /{rel}")
    added_groups, group_members = [], {}
    for rel in ACCOUNTS:
        if rel not in texts:
            raise RootError(f"Debian's root or the guest has no /{rel}")
        merged, added, members = merge_lines(texts[rel], texts[rel + ":guest"], rel)
        if rel == "etc/group":
            added_groups, group_members = added, members
            groups = {line.split(":")[0]: line.split(":") for line in merged.splitlines()}
        replace_data(stage, rel, merged.encode())
    if SHELLS in texts:
        have = texts[SHELLS].splitlines()
        new = [line for line in texts[SHELLS + ":guest"].splitlines() if line and line not in have]
        replace_data(stage, SHELLS, ("\n".join(have + new) + "\n").encode())
    with open(stage.path(GSHADOW), encoding="utf-8") as f:
        gshadow = merge_gshadow(f.read(), groups, added_groups, group_members)
    replace_data(stage, GSHADOW, gshadow.encode())
    stage.link(*INIT, "vtium-demo")
    os.makedirs(stage.path(HOME[0]), exist_ok=True)
    owners = {rel: attrs for rel, attrs in GUEST_MODES.items() if os.path.lexists(stage.path(rel))}
    return dict(owners, **{HOME[0]: HOME[1]})


def stage_distro(stage, vtium_rev, demo_rev):
    """The files that name the root for unkernel's base: its name, DISTRO,
    and an image id made of the vtium and vtium-demo commits it is built
    from."""
    stage.data(KW_DISTRO, (DISTRO + "\n").encode(), "vtium-demo")
    stage.data(KW_IMAGE, f"{DISTRO}-{vtium_rev[:12]}-{demo_rev[:12]}\n".encode(), "vtium-demo")


def replace_data(stage, rel, data):
    """Writes data over Debian's rel, which keeps Debian's owner and mode."""
    os.remove(stage.path(rel))
    stage.data(rel, data, "vtium-demo")


def classify(rules, rel):
    """The component the first root row whose pattern matches rel names, or
    None."""
    for pattern, component in rules:
        if fnmatch.fnmatchcase(rel, pattern):
            return component
    return None


def tree(root):
    """Every path under root, files, links and folders, in path order."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            out.append(os.path.relpath(os.path.join(dirpath, name), root))
    return sorted(out, key=lambda p: p.split("/"))


def licence_rows(stage, rules):
    """(path, component) for each file and link of the root that demo.py did
    not stage: the Debian package that owns it, else the component of the
    first root row that matches it. A path that neither gives raises
    RootError."""
    owned = owners_of(stage.root)
    rows, missing = [], []
    for rel in tree(stage.root):
        if rel in stage.component or (os.path.isdir(stage.path(rel)) and not os.path.islink(stage.path(rel))):
            continue
        component = owned.get(rel) or classify(rules, rel)
        if component is None:
            missing.append(rel)
        rows.append((rel, component))
    if missing:
        raise RootError("build/licences.tsv gives no licence to "
                        + ", ".join(f"/{rel}" for rel in missing[:20])
                        + (f" and {len(missing) - 20} more" if len(missing) > 20 else "")
                        + "; no package of the root owns them, so add a root row for each")
    return rows


def package_rows(root, licences, components, other=()):
    """name -> (version, licence, source) of each package of the root, from
    dpkg's status file and the package rows of licences.tsv. A package with
    no row, or a row for a package the root lacks, raises RootError, unless
    other names it: the packages another flavour's root installs, such as
    MESA for the Debian flavour's root."""
    installed = packages(root)
    missing = sorted(set(installed) - set(licences))
    if missing:
        raise RootError(f"build/licences.tsv has no package row for {', '.join(missing)}")
    stale = sorted(set(licences) - set(installed) - set(other))
    if stale:
        raise RootError(f"build/licences.tsv has a package row for {', '.join(stale)}, "
                        "which the root does not have")
    clash = sorted(set(installed) & set(components))
    if clash:
        raise RootError(f"build/licences.tsv names {', '.join(clash)} as a component and as a package")
    return {name: (version, licences[name], SNAPSHOT.format(src, src_version))
            for name, (version, src, src_version) in installed.items()}


def default_attrs(path):
    """The owner and mode of a file or folder the packer has no record of:
    root's, 0755 for a folder and a file its owner may run, 0644 for any
    other file, and 0777 for a link."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        return (0o777, 0, 0)
    if stat.S_ISDIR(st.st_mode) or st.st_mode & stat.S_IXUSR:
        return (0o755, 0, 0)
    return (0o644, 0, 0)


def write_tar(root, owners, out, mtime):
    """Writes the tree under root as a tar archive at out, in path order,
    every time mtime, each entry's owner and mode from owners or else
    default_attrs, and no user or group names. Returns the bytes of the
    files and link targets it holds."""
    total = 0
    with tarfile.open(out, "w", format=tarfile.GNU_FORMAT, encoding="utf-8") as tar:
        for rel in ["."] + tree(root):
            full = os.path.join(root, rel)
            st = os.lstat(full)
            mode, uid, gid = owners.get(rel) or default_attrs(full)
            info = tarfile.TarInfo(rel)
            info.mode, info.uid, info.gid, info.mtime = mode, uid, gid, mtime
            info.uname = info.gname = ""
            if stat.S_ISLNK(st.st_mode):
                info.type, info.linkname = tarfile.SYMTYPE, os.readlink(full)
                total += len(os.fsencode(info.linkname))
                tar.addfile(info)
            elif stat.S_ISDIR(st.st_mode):
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            elif stat.S_ISREG(st.st_mode):
                info.size = st.st_size
                total += st.st_size
                with open(full, "rb") as f:
                    tar.addfile(info, f)
            else:
                raise RootError(f"{full} is neither a file, a folder nor a link")
    return total


def pack_tar(root, owners, image, mtime):
    """Writes root as the tar archive image, as write_tar writes it, through
    a file beside it that takes its name once whole. Returns the bytes of
    the root's files and link targets."""
    part = image + ".part"
    size = write_tar(root, owners, part, mtime)
    os.rename(part, image)
    return size


def pack(root, owners, image, mtime):
    """Packs root as the EROFS image at image, labelled kwroot: compressed
    with microLZMA, which unkernel's kernel reads, every time mtime, the
    UUID zero, and the owners and modes of write_tar. mkfs.erofs comes from
    erofs-utils. Returns the bytes of the root's files and link targets,
    uncompressed."""
    archive = image + ".tar"
    part = image + ".part"
    size = write_tar(root, owners, archive, mtime)
    try:
        subprocess.run(["mkfs.erofs", "--quiet", "--tar=f", "-zlzma", "-C65536", f"-T{mtime}",
                        "-U", UUID, f"-L{LABEL}", part, archive], check=True)
    except FileNotFoundError:
        raise RootError("a root needs mkfs.erofs, from erofs-utils") from None
    finally:
        os.remove(archive)
    os.rename(part, image)
    return size
