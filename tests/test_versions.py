"""make test: the checks release.yml makes of the vtium it builds and of
the vtium the live site runs, with no network.

    commit     the commit a run by hand names is a full SHA, 40 lowercase
               hex digits, and nothing else
    newer      a scheduled run deploys a release only when it is newer than
               the vtium the live site runs, which a commit's git describe
               can name: alpha.13 is not newer than alpha.13-322-g..., and
               alpha.14 is
    live       the vtium a site's site.json names, which make site writes,
               and never the release that holds the virtual machine's
               files, such as the prerelease preview
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "..", "build")
sys.path.insert(0, BUILD)
import versions  # noqa: E402

SHA = "9318fef4b5c1a2db4582c48fb7d10f4ecad45f82"
PREVIEW = "v0.1.0-alpha.13-322-g9318fef4b"


def run(*args):
    """versions.py's command line: (exit status, stdout)."""
    p = subprocess.run([sys.executable, "-E", "-s", os.path.join(BUILD, "versions.py"), *args],
                       capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


class CommitTest(unittest.TestCase):
    def test_a_full_sha_passes(self):
        self.assertTrue(versions.is_commit(SHA))
        self.assertEqual(run("commit", SHA), (0, SHA))

    def test_refuses_anything_else(self):
        for bad in ("", SHA[:12], SHA + "0", SHA.upper(), " " + SHA, SHA + "\n",
                    "g" + SHA[1:], "v0.1.0-alpha.13", "HEAD", "main", SHA[:39] + "-"):
            with self.subTest(bad=bad):
                self.assertFalse(versions.is_commit(bad))
                self.assertEqual(run("commit", bad)[0], 1)


class NewerTest(unittest.TestCase):
    def newer(self, release, live):
        return versions.newer(release, live)

    def test_the_release_the_preview_builds_on_is_not_newer(self):
        self.assertFalse(self.newer("v0.1.0-alpha.13", PREVIEW))
        self.assertEqual(run("newer", "v0.1.0-alpha.13", PREVIEW), (0, "false"))

    def test_the_next_release_is_newer_than_the_preview(self):
        self.assertTrue(self.newer("v0.1.0-alpha.14", PREVIEW))
        self.assertEqual(run("newer", "v0.1.0-alpha.14", PREVIEW), (0, "true"))

    def test_the_release_the_site_runs_is_not_newer(self):
        self.assertFalse(self.newer("v0.1.0-alpha.13", "v0.1.0-alpha.13"))

    def test_an_older_release_is_not_newer(self):
        self.assertFalse(self.newer("v0.1.0-alpha.12", PREVIEW))
        self.assertFalse(self.newer("v0.1.0-alpha.13", "v0.1.0-alpha.14-3-gabcdef012"))

    def test_numbers_compare_as_numbers(self):
        self.assertTrue(self.newer("v0.1.0-alpha.10", "v0.1.0-alpha.9"))
        self.assertTrue(self.newer("v0.10.0", "v0.9.0"))

    def test_a_release_is_newer_than_its_prereleases(self):
        self.assertTrue(self.newer("v0.1.0", "v0.1.0-alpha.13-322-g9318fef4b"))
        self.assertTrue(self.newer("v0.1.0-beta.1", "v0.1.0-alpha.20"))
        self.assertFalse(self.newer("v0.1.0-alpha.20", "v0.1.0"))

    def test_a_site_that_names_no_vtium_takes_any_release(self):
        self.assertTrue(self.newer("v0.1.0-alpha.13", ""))
        self.assertEqual(run("newer", "v0.1.0-alpha.13", ""), (0, "true"))

    def test_stops_on_a_version_it_cannot_read(self):
        for release, live in (("v0.1.0-alpha.13-322-g9318fef4b", PREVIEW),
                              ("main", PREVIEW), ("v0.1.0-alpha.14", "9318fef4b5c1"),
                              ("v0.1.0-alpha.14", "v0.1")):
            with self.subTest(release=release, live=live):
                with self.assertRaises(ValueError):
                    self.newer(release, live)
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(run("newer", release, live)[0], 2)


class LiveTest(unittest.TestCase):
    def live(self, manifest):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "site.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(manifest, f)
            return versions.live(path), run("live", path)

    def test_reads_the_vtium_a_site_names(self):
        got, cli = self.live({"vtium": {"tag": PREVIEW, "commit": SHA}})
        self.assertEqual(got, PREVIEW)
        self.assertEqual(cli, (0, PREVIEW))

    def test_the_virtual_machines_release_is_not_the_vtium_the_site_runs(self):
        for vm in ({"release": "preview"}, {"release": "v0.1.0-alpha.14"}):
            with self.subTest(vm=vm):
                got, cli = self.live({"vtium": {"tag": PREVIEW, "commit": SHA}, "vm": vm})
                self.assertEqual(got, PREVIEW)
                self.assertEqual(cli, (0, PREVIEW))
                got, cli = self.live({"vtium": {"tag": None, "commit": SHA}, "vm": vm})
                self.assertEqual((got, cli), ("", (0, "")))

    def test_a_site_that_names_no_vtium_gives_nothing(self):
        for manifest in ({"vtium": {"tag": None, "commit": SHA}}, {}):
            with self.subTest(manifest=manifest):
                got, cli = self.live(manifest)
                self.assertEqual(got, "")
                self.assertEqual(cli, (0, ""))


if __name__ == "__main__":
    unittest.main()
