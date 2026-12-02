"""The fonts vtium's review needs that no Debian package holds, which the
Debian root carries (vtium's ADR-1511 D7): Terminus's console fonts
ter-v12n, ter-v16n and ter-v32n, and Monoid Nerd Font Mono, at the paths
the review's font sets name them by, with their licence texts.

- Terminus's PSF files are built from Terminus's pinned source release
  (pins.tsv's terminus-font-psf) with the release's own tools, as its
  Makefile builds ter-v*.psf: bin/ucstoany.py takes the BDF font to the
  XOS4 2 character set of uni/xos4-2.uni, and bin/bdftopsf.py writes the
  PSF with the duplicate glyphs of dup/vgagr.dup and dup/xos4-2.dup. The
  tools are Python 3 and run from the unpacked release, with this
  machine's Python, as the release's Makefile runs them. Each file is
  compressed with gzip at level 9 with no name and no time, as Arch Linux
  and Debian ship console fonts compressed, so two builds give the same
  bytes. The PSF files are the same bytes as Arch Linux's terminus-font
  4.49.1 package's, unpacked.
- Monoid Nerd Font Mono's Regular face is taken as it is from the pinned
  Nerd Fonts release's Monoid archive (pins.tsv's monoid-nerd-font), with
  the archive's LICENSE and its README.md, which lists the licence of each
  icon set the font adds.

The other fonts the review's font sets name are Debian packages, which the
demo's font service installs on the visitor's request
(guest/usr/share/vtium-demo/review-fonts.tsv).
"""

import gzip
import os
import shutil
import subprocess
import sys
import tarfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch  # noqa: E402

TERMINUS = "terminus-font-psf"
MONOID = "monoid-nerd-font"
CONSOLEFONTS = "usr/share/kbd/consolefonts"
# The face of each console font: Terminus's size, normal weight.
TERMINUS_SIZES = (12, 16, 32)
MONOID_FILE = "MonoidNerdFontMono-Regular.ttf"
MONOID_PATH = f"usr/share/fonts/TTF/{MONOID_FILE}"


def terminus_psf(source, size, work):
    """The bytes of ter-vSIZEn.psf, built from the unpacked Terminus
    release source in the folder work, as the release's Makefile builds
    it."""
    py = [sys.executable, "-E", "-s"]
    bdf = os.path.join(source, f"ter-u{size}n.bdf")
    out = os.path.join(work, f"ter-v{size}n.psf")
    charset = subprocess.run(py + [os.path.join(source, "bin/ucstoany.py"), bdf, "XOS4", "2",
                                   os.path.join(source, "uni/xos4-2.uni")],
                             cwd=work, capture_output=True, check=True)
    subprocess.run(py + [os.path.join(source, "bin/bdftopsf.py"), "-o", out,
                         os.path.join(source, "dup/vgagr.dup"), os.path.join(source, "dup/xos4-2.dup")],
                   cwd=work, input=charset.stdout, capture_output=True, check=True)
    with open(out, "rb") as f:
        return f.read()


def gzipped(data):
    """data compressed as a gzip file with no name and the time 0."""
    return gzip.compress(data, compresslevel=9, mtime=0)


def read_tar_member(archive, member):
    """The bytes of the file member in the tar archive. The member's name is
    never used as a path."""
    with tarfile.open(archive) as tar:
        try:
            info = tar.getmember(member)
        except KeyError:
            raise fetch.PinError(f"{archive} has no member {member}") from None
        if not info.isfile():
            raise fetch.PinError(f"{archive}'s member {member} is not a file")
        return tar.extractfile(info).read()


def stage(stage, pins, inputs_dir, downloads):
    """Stages the fonts and their licence texts in stage, a demo.Stage, and
    returns the fonts' paths in the image."""
    archive = fetch.fetch(pins[TERMINUS], downloads)
    folder = os.path.join(inputs_dir, TERMINUS)
    shutil.rmtree(folder, ignore_errors=True)
    unpacked, work = os.path.join(folder, "source"), os.path.join(folder, "work")
    os.makedirs(unpacked)
    os.makedirs(work)
    with tarfile.open(archive, "r:gz") as tar:
        fetch.unpack_members(tar, unpacked, archive)
    tops = os.listdir(unpacked)
    if len(tops) != 1:
        raise fetch.PinError(f"{archive} holds {len(tops)} folders at its top, not one")
    source = os.path.join(unpacked, tops[0])
    fonts = []
    for size in TERMINUS_SIZES:
        rel = f"{CONSOLEFONTS}/ter-v{size}n.psf.gz"
        try:
            psf = terminus_psf(source, size, work)
        except subprocess.CalledProcessError as e:
            raise fetch.PinError(f"Terminus's tools fail on ter-u{size}n.bdf: "
                                 f"{e.stderr.decode('utf-8', 'replace').strip()}") from None
        stage.data(rel, gzipped(psf), TERMINUS)
        fonts.append(rel)
    stage.file(os.path.join(source, "OFL.TXT"), f"usr/share/licenses/{TERMINUS}/OFL.TXT", TERMINUS)
    archive = fetch.fetch(pins[MONOID], downloads)
    stage.data(MONOID_PATH, read_tar_member(archive, MONOID_FILE), MONOID)
    # Monoid's licence, and the README that lists the icon sets' licences.
    for name in ("LICENSE", "README.md"):
        stage.data(f"usr/share/licenses/{MONOID}/{name}", read_tar_member(archive, name), MONOID)
    fonts.append(MONOID_PATH)
    return fonts
