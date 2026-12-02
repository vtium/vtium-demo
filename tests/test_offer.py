"""make test: the offer of the review's fonts on the Debian root (vtium's
ADR-1511 D7), with no network and no vtium build.

    map        review-fonts.sh gives each font path the list maps its Debian
               path once Debian's file is there, and leaves every other line
               of a font set as it is; the list names the site's copy's
               packages
    offer      vtium-review asks once, with the fonts, the sizes, where they
               come from and that they stay in this browser, only where apt
               is and the pages' font sets name a missing font a package
               holds; on yes it has the font service install them, shows the
               progress, and walks the review's own font sets with Debian's
               paths; on no, with no service, or when the download fails,
               which one line says, it walks the demo's sets as before and
               lists the files the other sets lack
    service    the font service runs apt-get for the list's packages, writes
               the mapped font sets and the batch list, and sends SIGHUP to
               the vtium init started; it refuses every other request, and
               after a failed download it writes nothing
    init       busybox init's table starts the service, and the builder
               leaves that line out of the initramfs images
    welcome    the welcome names the download and its size where apt is,
               until the fonts are installed
    setuid     no file in guest/ is setuid or setgid, the service among them
    check      check_image.py's reviewfonts check fails on a list whose
               packages or sizes are not the copy's, on a font a font set
               names that is neither in the root nor mapped, and on a font in
               the root that no batch list activates
"""

import grp
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GUEST = os.path.join(REPO, "guest")
sys.path.insert(0, os.path.join(REPO, "build"))
sys.path.insert(0, HERE)
import check_image  # noqa: E402
import demo  # noqa: E402
import test_guest  # noqa: E402
import mirror  # noqa: E402
import newc  # noqa: E402

LIB = os.path.join(GUEST, "usr/lib/vtium-demo/review-fonts.sh")
LIST = os.path.join(GUEST, "usr/share/vtium-demo/review-fonts.tsv")
SERVICE = os.path.join(GUEST, "usr/lib/vtium-demo/review-fonts-service")
REVIEW = os.path.join(GUEST, "usr/bin/vtium-review")
WELCOME = os.path.join(GUEST, "usr/lib/vtium-demo/welcome")
INITTAB = os.path.join(GUEST, "etc/inittab")

DEJAVU = "/usr/share/fonts/TTF/DejaVuSansMono.ttf"
DEJAVU_DEBIAN = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
HEBREW = "/usr/share/fonts/noto/NotoSansHebrew-Regular.ttf"
HEBREW_DEBIAN = "/usr/share/fonts/truetype/noto/NotoSansHebrew-Regular.ttf"
CJK = "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"
CJK_DEBIAN = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
TER16 = "/usr/share/kbd/consolefonts/ter-v16n.psf.gz"
TER12 = "/usr/share/kbd/consolefonts/ter-v12n.psf.gz"
MONOID = "/usr/share/fonts/TTF/MonoidNerdFontMono-Regular.ttf"

# The review's font sets as the tests have them: vtium's, cut to the lines
# that matter here.
FRITS = {
    "acceptance-outline": ("# Arch Linux's paths\nname=acceptance-outline\nlicense=Bitstream-Vera AND OFL-1.1\n"
                           f"source=outline:{DEJAVU}\nsource=outline:{HEBREW}\nsource=outline:{CJK}\n"
                           "source=builtin:unifont\n"),
    "acceptance-bitmap": f"name=acceptance-bitmap\nsource=file:{TER16}\nsource=builtin:unifont\n",
    "acceptance-large": "name=acceptance-large\nsource=file:/usr/share/kbd/consolefonts/ter-v32n.psf.gz\n",
    "glyph-fit-default": (f"name=glyph-fit-default\nsource=outline:{DEJAVU}\nsource=outline:{MONOID}\n"
                          "cover=U+E000-U+F8FF\nline-spacing=30\n"),
    "bitmap-outline-smooth": f"name=bitmap-outline-smooth\nsource=file:{TER16}\nsource=outline:{DEJAVU}\nrender=smooth\n",
    "script-terminus": f"name=script-terminus\nsource=file:{TER16}\nscript-source=file:{TER12}\n",
}
PAGES = {
    "10-a.sh": "# frits: acceptance-outline acceptance-bitmap\n",
    "20-b.sh": "# font-switch: acceptance-large\n",
    "30-c.sh": "# frits: glyph-fit-default bitmap-outline-smooth\n",
    "40-d.sh": "# frits: script-terminus\n",
    "50-e.sh": "echo a page with no font set\n",
}
# The fonts the Debian root carries itself, at the paths the sets name.
IMAGE_FONTS = (TER16, TER12, "/usr/share/kbd/consolefonts/ter-v32n.psf.gz", MONOID)

# accept.sh, as far as vtium-review uses it: --frits lists the font sets of
# the pages named (each a prefix of a page's file name), or of all; a walk
# prints the pages' font set lines, then each staged font set.
ACCEPT = r'''#!/bin/bash
mode=
case ${1:-} in --frits|--check) mode=$1; shift ;; esac
files=()
for f in "$ACCEPT_PAGES"/*.sh; do
	if [ $# -eq 0 ]; then files+=("$f"); continue; fi
	for want in "$@"; do case ${f##*/} in "$want"*) files+=("$f") ;; esac; done
done
if [ "$mode" = --frits ]; then
	sed -n 's/^# \(frits\|font-switch\): //p' "${files[@]}" | tr ' ' '\n' | sed '/^$/d' | sort -u
	exit 0
fi
echo "walk $*"
grep -h '^# frits:\|^# font-switch:' "${files[@]}"
for f in "$ACCEPT_PAGES"/frits/*.vtfrit; do echo "== ${f##*/}"; cat "$f"; done
'''

# apt-get for the service: it logs its arguments, and installs each mapped
# font by writing the file at its Debian path, or fails as apt does with no
# network.
APT = r'''#!/bin/bash
printf '%s\n' "$*" >> "$TEST_APT_LOG"
if [ -n "${TEST_APT_FAIL:-}" ]; then
	echo "Get:1 http://deb.debian.org/debian trixie/main arm64 fonts-dejavu-mono all 2.37-8"
	echo "E: Failed to fetch http://deb.debian.org/debian/pool/main/f/fonts-dejavu/fonts-dejavu-mono_2.37-8_all.deb  Could not connect to deb.debian.org:80"
	exit 100
fi
echo "Get:1 http://deb.debian.org/debian trixie/main arm64 fonts-dejavu-mono all 2.37-8"
for path in $TEST_APT_INSTALLS; do mkdir -p "$TEST_ROOT${path%/*}"; echo font > "$TEST_ROOT$path"; done
echo "Setting up fonts-dejavu-mono (2.37-8) ..."
'''


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def debian_paths():
    """The Debian paths of the list's map."""
    return sorted({line.split("\t")[2] for line in read(LIST).splitlines() if line.startswith("path\t")})


def own_group():
    return grp.getgrgid(os.getgid()).gr_name


class Fixture:
    """A review folder, a folder of the demo's font sets and a root with
    the font list, its functions, the image's own fonts and, unless apt is
    False, an apt-get and the font service's folders."""

    def __init__(self, test, apt=True):
        self.tmp = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, "root")
        self.review = os.path.join(self.root, "usr/share/vtium-demo/review")
        self.fonts = os.path.join(self.root, "etc/vtium/fonts")
        self.log = os.path.join(self.tmp, "apt.log")
        open(self.log, "w").close()
        write(os.path.join(self.review, "accept.sh"), ACCEPT, 0o755)
        write(os.path.join(self.review, "feedback.sh"), "echo feedback\n")
        for name in ("blink.inc", "mode.inc", "sections/common.inc"):
            write(os.path.join(self.review, name), "")
        for name, text in PAGES.items():
            write(os.path.join(self.review, "sections", name), text)
        for name, text in FRITS.items():
            write(os.path.join(self.review, "sections/frits", f"{name}.vtfrit"), text)
        write(os.path.join(self.fonts, "noto-scripts.vtfrit"), "name=noto-scripts\nsource=font:Noto Sans Mono\n")
        write(os.path.join(self.fonts, "terminus-large.vtfrit"), "name=terminus-large\n")
        write(os.path.join(self.fonts, "console/terminus.vtfrit"), "name=terminus\n")
        write(os.path.join(self.root, "etc/vtium/vtium.conf"), "version = 1\n")
        write(os.path.join(self.root, "usr/lib/vtium-demo/review-fonts.sh"), read(LIB))
        write(os.path.join(self.root, "usr/share/vtium-demo/review-fonts.tsv"), read(LIST))
        for path in IMAGE_FONTS:
            write(self.root + path, "font")
        if apt:
            write(os.path.join(self.root, "usr/bin/apt-get"), APT, 0o755)
        self.env = dict(os.environ, VTIUM_REVIEW_DIR=self.review, VTIUM_REVIEW_FONTS=self.fonts,
                        VTIUM_REVIEW_CONF=os.path.join(self.root, "etc/vtium/vtium.conf"),
                        VTIUM_REVIEW_ROOT=self.root, HOME=self.tmp, TEST_ROOT=self.root,
                        TEST_APT_LOG=self.log, TEST_APT_INSTALLS=" ".join(debian_paths()))
        self.env.pop("XDG_RUNTIME_DIR", None)

    def review_run(self, *args, answer="", **env):
        return subprocess.run(["bash", REVIEW, *args], env=dict(self.env, **env), input=answer,
                              capture_output=True, text=True, timeout=60)

    def apt_calls(self):
        return read(self.log).splitlines()

    def start_service(self, test, **env):
        """The real font service on this root, in the test user's group."""
        proc = subprocess.Popen(["bash", SERVICE, self.root, own_group()], env=dict(self.env, **env),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        test.addCleanup(lambda: (proc.kill(), proc.wait()))
        fifo = os.path.join(self.root, "run/vtium-demo/review-fonts")
        for _ in range(100):
            if os.path.exists(fifo) and stat.S_ISFIFO(os.stat(fifo).st_mode) and \
                    stat.S_IMODE(os.stat(fifo).st_mode) == 0o620:
                return proc
            time.sleep(0.05)
        test.fail("the font service made no FIFO")

    def fake_vtium(self, test, ppid=1, name="vtium"):
        """A process the service takes for the vtium init started, through a
        stat file of its own in the root's /proc."""
        proc = subprocess.Popen(["sleep", "60"])
        test.addCleanup(lambda: (proc.kill(), proc.wait()))
        write(os.path.join(self.root, "proc", str(proc.pid), "stat"),
              f"{proc.pid} ({name}) S {ppid} {proc.pid} 0 0 -1 4194560\n")
        return proc

    def status(self):
        path = os.path.join(self.root, "run/vtium-demo/review-fonts.status")
        return read(path).splitlines() if os.path.exists(path) else []

    def ask(self, line, until=("ok", "failed: ", "refused: ")):
        """Writes line to the service's FIFO and waits for an answer."""
        before = self.status()
        fd = os.open(os.path.join(self.root, "run/vtium-demo/review-fonts"), os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, line.encode())
        os.close(fd)
        for _ in range(200):
            now = self.status()
            if now and now != before and any(now[-1].startswith(u) or now[0].startswith(u) for u in until):
                return now
            time.sleep(0.05)
        raise AssertionError(f"the service did not answer {line!r}: {self.status()}")


def map_frit(fix, text):
    """review_map_frit's copy of the font set text, in fix's root."""
    src, out = os.path.join(fix.tmp, "in.vtfrit"), os.path.join(fix.tmp, "out.vtfrit")
    write(src, text)
    subprocess.run(["bash", "-c", '. "$1" && review_fonts_read "$2" && review_map_frit "$3" "$4" "$5"', "-",
                    LIB, LIST, src, out, fix.root], check=True)
    return read(out)


class MapTest(unittest.TestCase):
    def setUp(self):
        self.fix = Fixture(self)

    def test_each_mapped_path_takes_debian_path_once_debian_file_is_there(self):
        for path in (DEJAVU_DEBIAN, CJK_DEBIAN):
            write(self.fix.root + path, "font")
        out = map_frit(self.fix, FRITS["acceptance-outline"])
        self.assertEqual(out, FRITS["acceptance-outline"]
                         .replace(DEJAVU, DEJAVU_DEBIAN).replace(CJK, CJK_DEBIAN))
        # Hebrew's Debian file is not there, so its line names Arch's path.
        self.assertIn(f"source=outline:{HEBREW}\n", out)

    def test_without_debian_files_the_set_stays_as_it_is(self):
        for text in FRITS.values():
            self.assertEqual(map_frit(self.fix, text), text)

    def test_every_source_key_is_mapped_and_nothing_else(self):
        write(self.fix.root + DEJAVU_DEBIAN, "font")
        text = (f"# source=outline:{DEJAVU}\nscript-source=outline:{DEJAVU}\nsource=font:DejaVu Sans Mono\n"
                f"source=outline:{DEJAVU}.bak\nurl=https://example.com{DEJAVU}\nrender=smooth")
        self.assertEqual(map_frit(self.fix, text),
                         f"# source=outline:{DEJAVU}\nscript-source=outline:{DEJAVU_DEBIAN}\n"
                         f"source=font:DejaVu Sans Mono\nsource=outline:{DEJAVU}.bak\n"
                         f"url=https://example.com{DEJAVU}\nrender=smooth\n")

    def test_the_map_names_the_review_fonts_debian_packages_hold(self):
        rows = [line.split("\t") for line in read(LIST).splitlines() if line and not line.startswith("#")]
        packages = [r[1] for r in rows if r[0] == "package"]
        self.assertEqual(sorted(packages), sorted(mirror.PACKAGES))
        paths = {r[1]: r[2] for r in rows if r[0] == "path"}
        self.assertEqual(paths[DEJAVU], DEJAVU_DEBIAN)
        self.assertEqual(paths[CJK], CJK_DEBIAN)
        self.assertEqual(paths[HEBREW], HEBREW_DEBIAN)
        self.assertEqual(len(paths), 8)
        for arch, debian in paths.items():
            self.assertEqual(os.path.basename(arch), os.path.basename(debian))
            self.assertTrue(debian.startswith("/usr/share/fonts/"), debian)
        # The fonts Debian lacks are in the image at the sets' own paths.
        for path in IMAGE_FONTS:
            self.assertNotIn(path, paths)


OFFER = ("The review's pages use fonts this demo does not carry: DejaVu Sans Mono, Noto Sans and Noto "
         "Sans CJK, Noto Color Emoji and JetBrains Mono. They are seven Debian 13 packages: 81 MB to "
         "download, 161 MB once installed. They come from this site's copy of Debian's packages, "
         "checked against Debian's signature, and they stay in this browser until you clear the site's "
         "data.")
ASK = "Download them now? [y/N] "
NO = "The pages walk in the demo's own font sets, and a page whose fonts are missing is a skip."


def answered(out):
    """The lines out has after the offer's question, which the answer
    ends, as a terminal would show them, or all of out's lines."""
    return out.split(ASK, 1)[-1].splitlines()


def offer_text(out):
    """The offer's paragraph in out, as one line, or None."""
    if ASK not in out:
        return None
    lines = out.split(ASK)[0].splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("The review's pages"))
    return " ".join(lines[start:])


class OfferTest(unittest.TestCase):
    def setUp(self):
        self.fix = Fixture(self)

    def test_it_asks_once_with_the_fonts_sizes_source_and_where_they_stay(self):
        run = self.fix.review_run("--frits", answer="n\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.count(ASK), 1)
        self.assertEqual(offer_text(run.stdout), OFFER)
        for line in run.stdout.split(ASK)[0].splitlines():
            self.assertLessEqual(len(line), 80, line)
            self.assertEqual(line, line.rstrip(), line)
        self.assertIn(NO, answered(run.stdout))

    def test_it_asks_for_the_pages_whose_sets_lack_a_packaged_font(self):
        for pages in (["10"], ["20", "30"], ["30"]):
            run = self.fix.review_run("--frits", *pages, answer="n\n")
            self.assertIn(ASK, run.stdout, pages)

    def test_it_does_not_ask_when_the_pages_lack_no_packaged_font(self):
        # 20-b's and 40-d's sets name only the Terminus fonts the image
        # carries, and 50-e names no set.
        for pages in (["20"], ["40"], ["50"], ["20", "40", "50"]):
            run = self.fix.review_run("--frits", *pages)
            self.assertNotIn(ASK, run.stdout, pages)

    def test_it_does_not_ask_for_a_font_the_download_does_not_hold(self):
        # 40-d's set then lacks a Terminus font, which no package holds.
        os.remove(self.fix.root + TER16)
        run = self.fix.review_run("--frits", "40")
        self.assertNotIn(ASK, run.stdout)
        self.assertIn(f"the font set script-terminus needs files this machine lacks: {TER16}",
                      run.stdout.splitlines())

    def test_it_does_not_ask_without_apt_or_for_check(self):
        self.assertNotIn(ASK, Fixture(self, apt=False).review_run("--frits").stdout)
        run = self.fix.review_run("--check")
        self.assertNotIn(ASK, run.stdout)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_it_does_not_ask_once_the_fonts_are_there(self):
        for path in debian_paths():
            write(self.fix.root + path, "font")
        self.assertNotIn(ASK, self.fix.review_run("--frits").stdout)

    def test_a_walk_asks_before_the_first_page(self):
        run = self.fix.review_run(answer="n\n")
        self.assertLess(run.stdout.index(ASK), run.stdout.index("walk"))

    def test_no_walks_the_demo_sets_and_lists_what_the_others_lack(self):
        run = self.fix.review_run("--frits", answer="no\n")
        out = answered(run.stdout)
        self.assertEqual(self.fix.apt_calls(), [])
        # The three swapped sets walk in the demo's own.
        for name in ("noto-scripts", "terminus", "terminus-large", "glyph-fit-default"):
            self.assertIn(name, out)
        for name in ("acceptance-outline", "acceptance-bitmap", "acceptance-large"):
            self.assertNotIn(name, out)
        self.assertIn(f"the font set glyph-fit-default needs files this machine lacks: {DEJAVU}", out)
        self.assertIn(f"the font set bitmap-outline-smooth needs files this machine lacks: {DEJAVU}", out)
        self.assertFalse([line for line in out if "script-terminus needs" in line])

    def test_anything_but_yes_is_no(self):
        for answer in ("", "\n", "maybe\n", "N\n"):
            run = self.fix.review_run("--frits", "10", answer=answer)
            self.assertIn(NO, answered(run.stdout), repr(answer))
        self.assertEqual(self.fix.apt_calls(), [])

    def test_without_the_service_one_line_says_why(self):
        run = self.fix.review_run("--frits", answer="y\n")
        lines = [line for line in answered(run.stdout) if line.startswith("vtium-review: ")]
        self.assertEqual(lines, ["vtium-review: the fonts are not installed: the demo's font service is "
                                 "not running. The pages walk in the demo's own font sets, and a page "
                                 "whose fonts are missing is a skip."])
        self.assertIn("noto-scripts", answered(run.stdout))

    def test_a_service_that_does_not_answer(self):
        fifo = os.path.join(self.fix.root, "run/vtium-demo/review-fonts")
        os.makedirs(os.path.dirname(fifo))
        os.mkfifo(fifo, 0o620)
        run = self.fix.review_run("--frits", "10", answer="y\n", VTIUM_REVIEW_WAIT="1")
        self.assertIn("vtium-review: the fonts are not installed: the demo's font service did not answer.",
                      run.stdout)
        self.assertIn("noto-scripts", answered(run.stdout))

    def test_yes_installs_shows_the_progress_and_walks_the_review_sets(self):
        self.fix.start_service(self)
        # The demo user may only write to the FIFO, as its group.
        os.chmod(os.path.join(self.fix.root, "run/vtium-demo/review-fonts"), 0o220)
        vtium = self.fix.fake_vtium(self)
        run = self.fix.review_run("--frits", answer="y\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        out = answered(run.stdout)
        self.assertIn("Downloading and installing the fonts. This takes a few minutes.", out)
        self.assertIn("  Get:1 http://deb.debian.org/debian trixie/main arm64 fonts-dejavu-mono all 2.37-8", out)
        self.assertIn("  Setting up fonts-dejavu-mono (2.37-8) ...", out)
        self.assertIn("The fonts are installed, and vtium draws with them now.", out)
        self.assertEqual(len(self.fix.apt_calls()), 1)
        self.assertEqual(vtium.wait(10), -signal.SIGHUP)
        # The sets as the pages write them, and no file missing.
        for name in ("acceptance-outline", "acceptance-bitmap", "acceptance-large", "glyph-fit-default",
                     "bitmap-outline-smooth", "script-terminus"):
            self.assertIn(name, out)
        for name in ("noto-scripts", "terminus", "terminus-large"):
            self.assertNotIn(name, out)
        self.assertFalse([line for line in out if "needs files" in line])
        # The next run asks nothing.
        again = self.fix.review_run("--frits")
        self.assertNotIn(ASK, again.stdout)
        self.assertEqual(again.stdout.splitlines(), sorted(FRITS))

    def test_after_the_install_the_pages_walk_the_review_sets_with_debian_paths(self):
        self.fix.start_service(self)
        run = self.fix.review_run("10", answer="y\n")
        walk = run.stdout.split("walk", 1)[1]
        self.assertIn("# frits: acceptance-outline acceptance-bitmap", walk)
        staged = walk.split("== acceptance-outline.vtfrit\n", 1)[1].split("==", 1)[0]
        mapped = (FRITS["acceptance-outline"].replace(DEJAVU, DEJAVU_DEBIAN).replace(HEBREW, HEBREW_DEBIAN)
                  .replace(CJK, CJK_DEBIAN))
        self.assertEqual(staged, mapped)
        # vtium's copy, which the service wrote, is the same bytes.
        self.assertEqual(read(os.path.join(self.fix.fonts, "acceptance-outline.vtfrit")), mapped)

    def test_a_failed_download_says_why_in_one_line_and_walks_as_before(self):
        self.fix.start_service(self, TEST_APT_FAIL="1")
        run = self.fix.review_run("--frits", answer="y\n")
        lines = [line for line in answered(run.stdout) if line.startswith("vtium-review: ")]
        self.assertEqual(lines, ["vtium-review: the fonts are not installed: E: Failed to fetch "
                                 "http://deb.debian.org/debian/pool/main/f/fonts-dejavu/"
                                 "fonts-dejavu-mono_2.37-8_all.deb  Could not connect to deb.debian.org:80. "
                                 "The pages walk in the demo's own font sets, and a page whose fonts are "
                                 "missing is a skip."])
        out = answered(run.stdout)
        self.assertIn("noto-scripts", out)
        self.assertIn(f"the font set glyph-fit-default needs files this machine lacks: {DEJAVU}", out)


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.fix = Fixture(self)

    def test_its_fifo_only_root_and_the_group_may_write(self):
        self.fix.start_service(self)
        st = os.stat(os.path.join(self.fix.root, "run/vtium-demo/review-fonts"))
        self.assertTrue(stat.S_ISFIFO(st.st_mode))
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o620)
        self.assertEqual(st.st_gid, os.getgid())
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.fix.root, "run/vtium-demo")).st_mode), 0o755)

    def test_install_installs_the_list_maps_the_sets_activates_and_reloads(self):
        self.fix.start_service(self)
        vtium = self.fix.fake_vtium(self)
        child = self.fix.fake_vtium(self, ppid=vtium.pid)
        other = self.fix.fake_vtium(self, name="bash")
        status = self.fix.ask("install abc123\n")
        self.assertEqual(status[0], "request abc123")
        self.assertEqual(status[-1], "ok")
        self.assertEqual(self.fix.apt_calls(), [
            "install -y -q --no-install-recommends -o Dpkg::Use-Pty=0 fonts-dejavu-mono fonts-dejavu-core "
            "fonts-noto-core fonts-noto-mono fonts-noto-cjk fonts-noto-color-emoji fonts-jetbrains-mono"])
        for name, text in FRITS.items():
            self.assertEqual(read(os.path.join(self.fix.fonts, f"{name}.vtfrit")), map_frit(self.fix, text))
            mode = stat.S_IMODE(os.stat(os.path.join(self.fix.fonts, f"{name}.vtfrit")).st_mode)
            self.assertEqual(mode, 0o644)
        batch = read(os.path.join(self.fix.root, "etc/vtium/batch.d/vtium-review.conf")).splitlines()
        self.assertEqual([line for line in batch if not line.startswith("#")], debian_paths())
        self.assertEqual(vtium.wait(10), -signal.SIGHUP)
        # The drawing process and any other program are left alone.
        time.sleep(0.2)
        self.assertIsNone(child.poll())
        self.assertIsNone(other.poll())

    def test_it_refuses_every_other_request_and_runs_nothing(self):
        self.fix.start_service(self)
        vtium = self.fix.fake_vtium(self)
        for line in ("rm -rf /\n", "install\n", "install \n", "INSTALL abc\n", "install abc def\n",
                     "install ../x\n", "install $(id)\n", "install abc;reboot\n", " install abc\n",
                     "install " + "a" * 33 + "\n", "install abc" + "x" * 90 + "\n", "remove fonts-noto-cjk\n",
                     "install fonts-noto-cjk/sid\n"):
            status = self.fix.ask(line)
            self.assertEqual(len(status), 1, line)
            self.assertTrue(status[0].startswith("refused: "), (line, status))
            os.remove(os.path.join(self.fix.root, "run/vtium-demo/review-fonts.status"))
        self.assertEqual(self.fix.apt_calls(), [])
        self.assertFalse(os.path.exists(os.path.join(self.fix.root, "etc/vtium/batch.d")))
        self.assertIsNone(vtium.poll())

    def test_after_a_failed_download_it_writes_nothing(self):
        self.fix.start_service(self, TEST_APT_FAIL="1")
        vtium = self.fix.fake_vtium(self)
        status = self.fix.ask("install t1\n")
        self.assertTrue(status[-1].startswith("failed: E: Failed to fetch "), status)
        self.assertFalse(os.path.exists(os.path.join(self.fix.root, "etc/vtium/batch.d")))
        self.assertEqual(sorted(os.listdir(self.fix.fonts)), ["console", "noto-scripts.vtfrit", "terminus-large.vtfrit"])
        self.assertIsNone(vtium.poll())


class InitTest(unittest.TestCase):
    def test_init_keeps_the_service_running_on_the_debian_root(self):
        lines = [line for line in read(INITTAB).splitlines() if line and not line.startswith("#")]
        self.assertIn(f"::respawn:{demo.REVIEW_SERVICE}", lines)
        self.assertTrue(os.access(SERVICE, os.X_OK))

    def test_the_initramfs_images_start_no_service(self):
        table = demo.without_review_service(read(INITTAB).encode()).decode()
        self.assertNotIn(f":{demo.REVIEW_SERVICE}", table)
        self.assertEqual([line for line in read(INITTAB).splitlines() if demo.REVIEW_SERVICE not in line
                          or line.startswith("#")], table.splitlines())

    def test_the_initramfs_flavours_stage_the_table_without_it(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        stage = demo.Stage(os.path.join(tmp, "root"))
        demo.stage_guest(stage, edits={demo.INITTAB: demo.without_review_service})
        self.assertNotIn(f":{demo.REVIEW_SERVICE}", read(stage.path(demo.INITTAB)))


class WelcomeTest(unittest.TestCase):
    LINE = "vtium-review offers its fonts: 81 MB from this site, kept in this browser."

    def welcome(self, apt=True, installed=False):
        fix = Fixture(self, apt=apt)
        if installed:
            write(os.path.join(fix.root, "etc/vtium/batch.d/vtium-review.conf"), "")
        test_guest.system(fix.root)
        return test_guest.run_welcome("/nonexistent.png", root=fix.root).decode()

    def test_it_names_the_download_where_apt_is(self):
        out = self.welcome()
        self.assertIn(self.LINE + "\n", out)
        self.assertLessEqual(len(self.LINE), 80)

    def test_the_welcome_and_the_prompt_fit_the_screens_48_rows(self):
        # With the line on the screen too, the prompt takes the 48th row, so
        # nothing scrolls and the title's top half stays on the screen.
        _, rows = test_guest.screen(self.welcome().encode())
        texts = [r["text"] for r in rows]
        self.assertIn("Its screen is 1024×912 pixels.", texts)
        self.assertIn(self.LINE, texts)
        # The last row is the cursor's, where the prompt goes.
        self.assertLessEqual(len(rows), 48)

    def test_not_without_apt_or_once_the_fonts_are_installed(self):
        self.assertNotIn("vtium-review offers", self.welcome(apt=False))
        self.assertNotIn("vtium-review offers", self.welcome(installed=True))


class SetuidTest(unittest.TestCase):
    def test_no_guest_file_is_setuid_or_setgid(self):
        for dirpath, _, filenames in os.walk(GUEST):
            for name in filenames:
                mode = os.lstat(os.path.join(dirpath, name)).st_mode
                self.assertFalse(mode & (stat.S_ISUID | stat.S_ISGID), os.path.join(dirpath, name))
        self.assertEqual(stat.S_IMODE(os.stat(SERVICE).st_mode), 0o755)


def root_image(**change):
    """The entries of a Debian root as far as the reviewfonts check reads
    them, with change's paths (path with / as __) in place."""
    suite = mirror.fetch.read_settings(mirror.PINS)["suite"]
    pins = mirror.fetch.read_pins(mirror.PINS)
    stanzas = "".join(f"Package: {name}\nVersion: {pins[name].version}\nInstalled-Size: 1000\nSize: 2000\n\n"
                      for name in mirror.PACKAGES)
    index = mirror.index_path("all", "Packages").replace("/", "_")
    lst = f"{mirror.LISTS}/{mirror.HOST}_{mirror.ARCHIVE}_dists_{suite}_{index}"
    tsv = read(LIST).replace("size\t81420528\t160738304", f"size\t{2000 * 7}\t{1000 * 1024 * 7}")
    files = {
        lst: "Package: other\nVersion: 1\nSize: 5\nInstalled-Size: 5\n\n" + stanzas,
        check_image.REVIEW_FONTS: tsv,
        f"{demo.REVIEW}/sections/frits/acceptance-outline.vtfrit": FRITS["acceptance-outline"],
        f"{demo.REVIEW}/sections/frits/glyph-fit-default.vtfrit": FRITS["glyph-fit-default"],
        MONOID.lstrip("/"): "font",
        "usr/share/vtium/batch.d/vtium-demo.conf": f"# fonts\n{MONOID}\n",
        demo.REVIEW_SERVICE.lstrip("/"): "#!/bin/bash\n",
    }
    files.update({k.replace("__", "/"): v for k, v in change.items()})
    dirs = sorted({os.path.dirname(path)[:i] for path in files for i, c in enumerate(os.path.dirname(path) + "/")
                   if c == "/"} - {""})
    return [newc.Entry(d, "dir", 0o755) for d in dirs] + \
        [newc.Entry(path, "file", 0o755 if path == demo.REVIEW_SERVICE.lstrip("/") else 0o644,
                    data=text.encode()) for path, text in files.items() if text is not None]


class ReviewFontsCheckTest(unittest.TestCase):
    def check(self, **change):
        return check_image.check_reviewfonts(root_image(**change), None)

    def test_passes_on_a_root_that_holds_together(self):
        self.assertEqual(self.check(), [])

    def test_fails_on_packages_or_sizes_that_are_not_the_copys(self):
        tsv = next(e for e in root_image() if e.path == check_image.REVIEW_FONTS).data.decode()
        self.assertEqual(len(self.check(**{check_image.REVIEW_FONTS: tsv.replace(
            "package\tfonts-noto-cjk\n", "")})), 1)
        self.assertEqual(len(self.check(**{check_image.REVIEW_FONTS: tsv.replace(
            f"size\t{2000 * 7}\t", f"size\t{2000 * 7 + 1}\t")})), 1)

    def test_fails_on_a_font_neither_in_the_root_nor_mapped(self):
        failures = self.check(**{f"{demo.REVIEW}/sections/frits/x.vtfrit": "source=outline:/usr/share/fonts/X.ttf\n"})
        self.assertEqual(len(failures), 1)
        self.assertIn("/usr/share/fonts/X.ttf", failures[0])
        failures = self.check(**{MONOID.lstrip("/"): None})
        self.assertEqual(len(failures), 1)
        self.assertIn(MONOID, failures[0])

    def test_fails_on_a_font_in_the_root_no_batch_list_activates(self):
        failures = self.check(**{"usr/share/vtium/batch.d/vtium-demo.conf": "# none\n"})
        self.assertEqual(len(failures), 1)
        self.assertIn("activates", failures[0])

    def test_fails_without_the_service(self):
        self.assertEqual(len(self.check(**{demo.REVIEW_SERVICE.lstrip("/"): None})), 1)


if __name__ == "__main__":
    unittest.main()
