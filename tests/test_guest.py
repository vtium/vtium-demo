"""make test: the guest system's own files in guest/, with no network and no
vtium build.

    set-lang   the start script's set-lang writes the keyboard layout and
               the LANG of each locale mode script's language, from the
               language tag a browser gives, and us and C.UTF-8 for any other
               language or none
    conf       the demo's vtium.conf has the one top-level xkb-layout= line
               that set-lang rewrites, each look names a font set the image
               carries, and the image carries the locale data of each LANG
               that set-lang writes
    lang       check_image.py's lang check passes on locale mode scripts
               that agree with set-lang, and fails on one that does not
    motd       the login message names each locale mode script, and
               check_image.py's motd check fails when it leaves one out
    review     vtium-review says which guides run in the image and what the
               others need, refuses to run one that cannot, and walks the
               pages that name vtium's acceptance font sets in the demo's;
               the builder takes the files of vtium's tools/vt that
               vtium-review runs, and check_image.py's review check fails on
               one that differs, is missing or is not vtium's
"""

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
GUEST = os.path.join(REPO, "guest")
sys.path.insert(0, os.path.join(REPO, "build"))
sys.path.insert(0, HERE)
import check_image  # noqa: E402
import demo  # noqa: E402
import newc  # noqa: E402

SET_LANG = os.path.join(GUEST, "usr/lib/vtium-demo/set-lang")
VTIUM_CONF = os.path.join(GUEST, "etc/vtium/vtium.conf")
MOTD = os.path.join(GUEST, "etc/motd")
REVIEW = os.path.join(GUEST, "usr/bin/vtium-review")

# What vtium's locale mode scripts in tools/vt/locale name: the language,
# then the LANG the script sets and the keyboard layout it names. make check
# reads them from the scripts themselves.
LOCALES = {
    "ar": ("ar_EG.UTF-8", "ara"),
    "de": ("de_DE.UTF-8", "de"),
    "he": ("he_IL.UTF-8", "il"),
    "hi": ("hi_IN.UTF-8", "in"),
    "ja": ("ja_JP.UTF-8", "jp"),
}


def read(path):
    with open(path, "rb") as f:
        return f.read()


def locale_script(lang, locale, layout):
    """A locale mode script with the lines check_image.py reads, as vtium's
    scripts write them."""
    return (f"if command vtium-config use-frit noto-{lang}; then\n"
            f"\texport LANG={locale}\n"
            f"\techo 'For the layout, set xkb-layout = {layout} in vtium.conf and start vtium again.'\n"
            "fi\n").encode()


def image(scripts=None, **files):
    """The entries of an image with the guest's set-lang, vtium.conf and
    motd, the locale mode scripts scripts (lang -> bytes), and files
    (path -> bytes) in place of or beside those."""
    if scripts is None:
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
    data = {check_image.SET_LANG: read(SET_LANG), check_image.VTIUM_CONF: read(VTIUM_CONF),
            check_image.MOTD: read(MOTD)}
    data.update({f"{check_image.LOCALE_SCRIPTS}/{lang}.sh": text for lang, text in scripts.items()})
    data.update({path.replace("__", "/"): text for path, text in files.items()})
    return [newc.Entry(path, "file", 0o644, data=text) for path, text in data.items()]


class SetLangTest(unittest.TestCase):
    def run_set_lang(self, cmdline):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [os.path.join(tmp, n) for n in ("cmdline", "vtium.conf", "locale.conf")]
            with open(paths[0], "w") as f:
                f.write(cmdline)
            shutil.copyfile(VTIUM_CONF, paths[1])
            os.chmod(paths[1], 0o640)
            subprocess.run(["sh", SET_LANG, *paths], check=True, capture_output=True)
            with open(paths[1]) as f:
                conf = f.read()
            with open(paths[2]) as f:
                locale = f.read()
            self.assertEqual(stat.S_IMODE(os.stat(paths[1]).st_mode), 0o640, "vtium.conf kept its mode")
        return conf, locale

    def assert_sets(self, cmdline, locale, layout):
        conf, written = self.run_set_lang(cmdline)
        self.assertEqual(written, f"LANG={locale}\n", cmdline)
        with open(VTIUM_CONF) as f:
            want = re.sub(r"(?m)^xkb-layout=.*$", f"xkb-layout={layout}", f.read())
        self.assertEqual(conf, want, cmdline)

    def test_each_locale_script_language(self):
        for lang, (locale, layout) in LOCALES.items():
            self.assert_sets(f"console=hvc0 vtium.demo.lang={lang} quiet\n", locale, layout)

    def test_a_tag_with_a_region(self):
        for tag, lang in [("ar-SA", "ar"), ("de-AT", "de"), ("he-IL", "he"), ("hi-IN", "hi"),
                          ("ja-JP", "ja"), ("DE-de", "de"), ("ja_JP", "ja")]:
            self.assert_sets(f"vtium.demo.lang={tag}", *LOCALES[lang])

    def test_hebrew_by_its_old_code(self):
        self.assert_sets("vtium.demo.lang=iw-IL", *LOCALES["he"])

    def test_any_other_language_or_none(self):
        for cmdline in ["vtium.demo.lang=en-US", "vtium.demo.lang=fr", "vtium.demo.lang=",
                        "quiet", "", "vtium.demo.lang=dee", "vtium.demo.lang=de;reboot",
                        "vtium.demo.lang=*", "vtium.demo.lang=$(reboot)"]:
            self.assert_sets(cmdline, "C.UTF-8", "us")

    def test_the_last_tag_wins(self):
        self.assert_sets("vtium.demo.lang=de vtium.demo.lang=ja", *LOCALES["ja"])


class ConfTest(unittest.TestCase):
    def test_one_top_level_layout_line(self):
        with open(VTIUM_CONF) as f:
            text = f.read()
        top = text.split("\n[", 1)[0]
        self.assertEqual(re.findall(r"(?m)^xkb-layout=.*$", top), ["xkb-layout=us"])
        self.assertEqual(re.findall(r"(?m)^xkb-layout=.*$", text), ["xkb-layout=us"])

    def test_each_look_names_a_font_set_the_image_carries(self):
        with open(VTIUM_CONF) as f:
            names = re.findall(r"(?m)^font-name = (\S+)$", f.read())
        self.assertTrue(names)
        ours = {n[:-7] for n in os.listdir(os.path.join(GUEST, "etc/vtium/fonts")) if n.endswith(".vtfrit")}
        for name in names:
            self.assertIn(name, ours | set(demo.FRITS.split()), name)

    def test_the_image_has_each_locale(self):
        # glibc names a locale's folder with the codeset in lower case and
        # no hyphen, or with none for a locale of one codeset.
        folders = set(demo.LOCALES) | {"C.utf8"}
        for locale in [v[0] for v in LOCALES.values()] + ["C.UTF-8"]:
            name, codeset = locale.split(".")
            self.assertTrue({f"{name}.utf8", name} & folders, locale)


class LangCheckTest(unittest.TestCase):
    def test_agreeing_scripts_pass(self):
        self.assertEqual(check_image.check_lang(image(), None), [])

    def test_fails_on_a_script_with_another_layout(self):
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
        scripts["de"] = locale_script("de", "de_DE.UTF-8", "ch")
        failures = check_image.check_lang(image(scripts), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("vtium.demo.lang=de", failures[0])

    def test_fails_on_a_script_set_lang_does_not_know(self):
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
        scripts["fr"] = locale_script("fr", "fr_FR.UTF-8", "fr")
        failures = check_image.check_lang(image(scripts), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("vtium.demo.lang=fr", failures[0])

    def test_fails_on_a_script_it_cannot_read(self):
        failures = check_image.check_lang(image({"de": b"echo hello\n"}), None)
        self.assertEqual(len(failures), 1)


class MotdTest(unittest.TestCase):
    def test_names_each_script(self):
        self.assertEqual(check_image.check_motd(image(), None), [])

    def test_fails_on_a_script_it_leaves_out(self):
        scripts = {lang: locale_script(lang, *v) for lang, v in LOCALES.items()}
        scripts["fr"] = locale_script("fr", "fr_FR.UTF-8", "fr")
        failures = check_image.check_motd(image(scripts), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("fr.sh", failures[0])

    def test_lines_fit_an_80_column_console(self):
        with open(MOTD, encoding="utf-8") as f:
            for line in f:
                self.assertLessEqual(len(line.rstrip("\n")), 80, line)


class ReviewTest(unittest.TestCase):
    """vtium-review on a review folder of the test's own, with an accept.sh
    that prints what it is given in place of vtium's."""

    GUIDES = {
        "plain": "title: a plain guide\nstep: one\nrun: printf hello\nexpect: hello\n",
        "root": "title: needs root\nstep: one\nrun: sudo true\nexpect: nothing\n",
        "probe": "title: a probe\nstep: one\nprobe: focus\nexpect: nothing\n",
        "vt": "title: a VT\nstep: one\ndo: press Ctrl-Alt-F{vt}\nexpect: the VT\n",
        "prose": "# make vt-check GUIDE=prose\ntitle: prose\nstep: one\ndo: make the text larger\nexpect: larger\n",
    }

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.review = os.path.join(self.tmp, "review")
        self.fonts = os.path.join(self.tmp, "fonts")
        for d in ("checks", "sections/frits", "sections/text"):
            os.makedirs(os.path.join(self.review, d))
        os.makedirs(os.path.join(self.fonts, "console"))
        for name, text in self.GUIDES.items():
            self.write(f"review/checks/{name}.guide", text)
        self.write("review/checks/guide.sh", "#!/bin/bash\necho guide.sh \"$@\"\n")
        self.write("review/accept.sh", "#!/bin/bash\n"
                   "grep -h '^# frits:\\|^# font-switch:' \"$ACCEPT_PAGES\"/*.sh\n"
                   "ls \"$ACCEPT_PAGES\"/frits\n"
                   "ls \"${ACCEPT_VTIUM_CONF%/config/vtium.conf}\"/frits\n"
                   "echo args \"$@\"\n")
        for name in ("blink.inc", "mode.inc", "feedback.sh", "sections/common.inc"):
            self.write(f"review/{name}", "")
        self.write("review/sections/10-a.sh", "# frits: acceptance-outline acceptance-bitmap\n")
        self.write("review/sections/20-b.sh", "# font-switch: acceptance-large\n")
        self.write("review/sections/30-c.sh", "# frits: glyph-fit-default acceptance-outline-2\n")
        self.write("review/sections/frits/acceptance-outline.vtfrit", "name=acceptance-outline\n")
        for name in ("noto-scripts", "terminus-large"):
            self.write(f"fonts/{name}.vtfrit", f"name={name}\nsource=font:X\n")
        self.write("fonts/console/terminus.vtfrit", "name=terminus\n")
        self.write("vtium.conf", "version = 1\n")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel, text):
        with open(os.path.join(self.tmp, rel), "w") as f:
            f.write(text)

    def run_review(self, *args):
        env = dict(os.environ, VTIUM_REVIEW_DIR=self.review, VTIUM_REVIEW_FONTS=self.fonts,
                   VTIUM_REVIEW_CONF=os.path.join(self.tmp, "vtium.conf"), HOME=self.tmp)
        env.pop("XDG_RUNTIME_DIR", None)
        return subprocess.run(["bash", REVIEW, *args], env=env, capture_output=True, text=True)

    def test_guides_says_which_run_here(self):
        out = self.run_review("guides").stdout
        lines = {line.split()[0]: line for line in out.splitlines()}
        self.assertIn("runs here", lines["plain"])
        self.assertIn("runs here", lines["prose"])
        self.assertIn("needs sudo", lines["root"])
        self.assertIn("needs python3", lines["probe"])
        self.assertIn("needs a VT", lines["vt"])

    def test_guide_runs_one_that_can(self):
        run = self.run_review("guide", "plain")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("plain.guide", run.stdout)

    def test_guide_refuses_one_that_cannot(self):
        run = self.run_review("guide", "root")
        self.assertEqual(run.returncode, 2)
        self.assertIn("needs sudo", run.stderr)
        self.assertNotIn("guide.sh", run.stdout)

    def test_pages_walk_the_demo_font_sets(self):
        run = self.run_review("--frits", "10")
        self.assertEqual(run.returncode, 0, run.stderr)
        out = run.stdout.splitlines()
        self.assertIn("# frits: noto-scripts terminus", out)
        self.assertIn("# font-switch: terminus-large", out)
        # A name that only starts with a swapped one stays as it is.
        self.assertIn("# frits: glyph-fit-default acceptance-outline-2", out)
        self.assertIn("args --frits 10", out)
        # The pages' font set folder has the demo's sets, and the TUI pages'
        # folder has them under the names the pages write.
        for name in ("noto-scripts.vtfrit", "terminus.vtfrit", "terminus-large.vtfrit",
                     "acceptance-outline.vtfrit", "acceptance-bitmap.vtfrit", "acceptance-large.vtfrit"):
            self.assertIn(name, out)
        # The work folder is removed.
        self.assertFalse([n for n in os.listdir(self.tmp) if n.startswith("vtium-review.")])

    def test_the_builder_takes_what_vtium_review_runs(self):
        src = os.path.join(self.tmp, "src")
        vt = os.path.join(src, "tools/vt")
        names = ["accept.sh", "blink.inc", "mode.inc", "common.sh", "feedback.sh", "run-vt.sh",
                 "sections/10-a.sh", "sections/common.inc", "sections/frits/a.vtfrit",
                 "sections/text/udhr.tsv", "checks/guide.sh", "checks/guide-wait",
                 "checks/a.guide", "checks/probe.py", "checks/a.conf", "tests/test_accept.py"]
        for name in names:
            os.makedirs(os.path.dirname(os.path.join(vt, name)), exist_ok=True)
            open(os.path.join(vt, name), "w").close()
        self.assertEqual(demo.review_files(src), sorted(
            n for n in names if n not in ("run-vt.sh", "checks/probe.py", "checks/a.conf", "tests/test_accept.py")))

    def test_review_check(self):
        src = os.path.join(self.tmp, "src")
        shutil.copytree(self.review, os.path.join(src, "tools/vt"))
        entries = [newc.Entry(f"{demo.REVIEW}/{rel}", "file", 0o644,
                              data=read(os.path.join(src, "tools/vt", rel)))
                   for rel in demo.review_files(src)]
        self.assertEqual(check_image.check_review(entries, src), [])
        changed = [newc.Entry(e.path, e.kind, e.mode, data=e.data + b"x") if e.path.endswith("accept.sh") else e
                   for e in entries]
        self.assertEqual(len(check_image.check_review(changed, src)), 1)
        self.assertEqual(len(check_image.check_review(entries[1:], src)), 1)
        extra = entries + [newc.Entry(f"{demo.REVIEW}/sections/99-new.sh", "file", 0o644, data=b"")]
        self.assertEqual(len(check_image.check_review(extra, src)), 1)


if __name__ == "__main__":
    unittest.main()
