"""make test: the site's copy of Debian (build/mirror.py), with no network.

Each test makes a small archive signed by a key made for the tests
(fakeapt.py), on file: URLs, with a pin file that pins it.

    good        the copy holds InRelease, both indexes under their names and
                by hash, the packages at the indexes' paths and a licence
                list of the seven; the root's lists are InRelease and the
                unpacked indexes under apt's names, and its debian.sources
                names the one suite and component
    signature   an InRelease whose signed text changed after signing, or
                that another key signed, is refused
    package     a package whose download differs from its pin is refused,
                and so is a pin whose SHA-256 differs from the index's
    index       a Packages.xz other than the one InRelease names is refused
    depends     a package that needs a package the copy lacks is refused
    pins        build/root.tsv pins InRelease and the seven packages, and
                the repository's apt check passes on lists that match
                InRelease and fails on ones that do not
    vm          the VM root's lists are the same InRelease with the amd64
                and all indexes, under the names apt gives Debian's snapshot
                at root.tsv's date, and its debian.sources names that
                snapshot over plain HTTP; the apt check of the VM root
                passes on them and fails on the copy's, and the copy's on
                them

gpg makes the keys, so a machine without gpg skips these tests.
"""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
sys.path.insert(0, HERE)
import check_image  # noqa: E402
import fakeapt  # noqa: E402
import fetch  # noqa: E402
import mirror  # noqa: E402
import erofs  # noqa: E402


@unittest.skipUnless(fakeapt.GPG, "the copy's tests need gpg")
class MirrorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vtium-demo-mirror-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.archive = fakeapt.Archive(os.path.join(self.tmp, "archive"))
        self.downloads = os.path.join(self.tmp, "downloads")

    def gather(self):
        self.archive.make()
        return self.archive.gather(self.downloads)

    def refused(self, error=mirror.MirrorError, words=None):
        with self.assertRaises(error) as caught:
            self.gather()
        if words:
            self.assertIn(words, str(caught.exception))


class GoodTest(MirrorTest):
    def test_the_copy_and_the_lists(self):
        m = self.gather()
        files = m.site_files()
        dists = "apt/debian/dists/trixie"
        self.assertIn(f"{dists}/InRelease", files)
        for arch in ("arm64", "all"):
            xz = f"{dists}/main/binary-{arch}/Packages.xz"
            self.assertIn(xz, files)
            self.assertIn(f"{dists}/main/binary-{arch}/by-hash/SHA256/{fetch.sha256_of(files[xz])}", files)
        for name in mirror.PACKAGES:
            path = f"apt/debian/{self.archive.filename(name)}"
            with open(files[path], "rb") as f:
                self.assertEqual(f.read(), self.archive.debs[name])
        self.assertEqual(len(files), 1 + 4 + len(mirror.PACKAGES))

        licences = m.licences().decode().splitlines()
        rows = [line.split("\t") for line in licences if not line.startswith("#")]
        self.assertEqual(sorted(r[0] for r in rows), sorted(mirror.PACKAGES))
        self.assertEqual({r[2] for r in rows}, {"OFL-1.1"})
        self.assertEqual(m.bytes(), sum(len(d) for d in self.archive.debs.values()))

        lists = m.lists()
        self.assertEqual(sorted(lists), [
            "deb.debian.org_debian_dists_trixie_InRelease",
            "deb.debian.org_debian_dists_trixie_main_binary-all_Packages",
            "deb.debian.org_debian_dists_trixie_main_binary-arm64_Packages",
        ])
        self.assertIn(b"Package: fonts-noto-cjk\n", lists["deb.debian.org_debian_dists_trixie_main_binary-arm64_Packages"])
        sources = m.sources().decode()
        self.assertIn("URIs: http://deb.debian.org/debian\nSuites: trixie\nComponents: main\n", sources)
        self.assertIn("Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp\n", sources)

    def test_write_copy(self):
        m = self.gather()
        dest = os.path.join(self.tmp, "copy")
        mirror.write_copy(m, dest)
        self.assertTrue(os.path.isfile(os.path.join(dest, "apt/licences.tsv")))
        self.assertTrue(os.path.isfile(os.path.join(dest, "apt/debian/dists/trixie/InRelease")))


class SignatureTest(MirrorTest):
    def test_refuses_a_text_changed_after_signing(self):
        self.archive.tamper = (b"Codename: trixie", b"Codename: trixie\nX-Added: yes")
        self.refused(words="no good signature")

    def test_refuses_another_key(self):
        self.archive.signer = "other"
        self.refused(words="no good signature")


class PackageTest(MirrorTest):
    def test_refuses_a_download_that_differs_from_its_pin(self):
        self.archive.served_deb["fonts-noto-cjk"] = b"!<arch>\nsomething else\n"
        self.refused(fetch.PinError, "fonts-noto-cjk")

    def test_refuses_a_pin_that_differs_from_the_index(self):
        other = b"!<arch>\nanother build\n"
        self.archive.served_deb["fonts-jetbrains-mono"] = other
        self.archive.pin_sha["fonts-jetbrains-mono"] = fakeapt.sha(other)
        self.refused(words="fonts-jetbrains-mono")


class IndexTest(MirrorTest):
    def test_refuses_an_index_other_than_inreleases(self):
        self.archive.packages_xz["all"] = b"\xfd7zXZ\0 another index"
        self.refused(fetch.PinError, "packages")


class DependsTest(MirrorTest):
    def test_refuses_a_package_that_needs_one_the_copy_lacks(self):
        self.archive.depends["fonts-noto-cjk"] = "fontconfig (>= 2) | fontconfig-light"
        self.refused(words="fontconfig or fontconfig-light")

    def test_a_dependency_inside_the_copy_passes(self):
        self.archive.depends["fonts-noto-cjk"] = "fontconfig | fonts-noto-mono"
        self.gather()


class PinsTest(unittest.TestCase):
    def test_root_tsv_pins_the_copy(self):
        pins = fetch.read_pins(mirror.PINS)
        settings = fetch.read_settings(mirror.PINS)
        self.assertEqual(settings["suite"], "trixie")
        self.assertEqual(pins[mirror.INRELEASE].url,
                         f"{settings['snapshot']}/dists/trixie/InRelease")
        for name in mirror.PACKAGES:
            self.assertEqual(pins[name].kind, "deb", name)
            self.assertRegex(pins[name].url, rf"/pool/main/f/[a-z-]+/{name}_[^/]+_all\.deb$")


@unittest.skipUnless(fakeapt.GPG, "the copy's tests need gpg")
class AptCheckTest(MirrorTest):
    """check_image.py's apt check, on the root's entries."""

    def entries(self, m, change=None):
        out = [erofs.Entry(f"{mirror.LISTS}/{name}", "file", 0o644, data=data) for name, data in m.lists().items()]
        out.append(erofs.Entry(mirror.SOURCES, "file", 0o644, data=m.sources()))
        if change:
            out = [change(e) or e for e in out]
        return out

    def test_passes_on_the_copys_lists(self):
        self.assertEqual(check_image.check_apt(self.entries(self.gather()), None), [])

    def test_fails_on_a_list_that_differs_from_inrelease(self):
        def change(e):
            if e.path.endswith("binary-arm64_Packages"):
                return erofs.Entry(e.path, "file", 0o644, data=e.data + b"\n")
        failures = check_image.check_apt(self.entries(self.gather(), change), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("binary-arm64", failures[0])

    def test_fails_on_sources_that_name_another_suite(self):
        def change(e):
            if e.path == mirror.SOURCES:
                return erofs.Entry(e.path, "file", 0o644, data=e.data.replace(b"Suites: trixie", b"Suites: trixie trixie-updates"))
        self.assertTrue(check_image.check_apt(self.entries(self.gather(), change), None))

    def test_fails_on_a_root_without_lists(self):
        m = self.gather()
        entries = [e for e in self.entries(m) if "InRelease" not in e.path]
        self.assertTrue(check_image.check_apt(entries, None))



# Debian's snapshot as root.tsv names it.
SNAPSHOT = {"snapshot": "https://snapshot.debian.org/archive/debian/20261116T000000Z"}
VM_PREFIX = "snapshot.debian.org_archive_debian_20261116T000000Z_dists_trixie_"


@unittest.skipUnless(fakeapt.GPG, "the copy's tests need gpg")
class VmTest(MirrorTest):
    """The VM root's apt, at Debian's snapshot."""

    def gather_vm(self):
        self.archive.make()
        return self.archive.gather(self.downloads, ("amd64", "all"))

    def entries(self, m, apt):
        out = [erofs.Entry(f"{mirror.LISTS}/{name}", "file", 0o644, data=data) for name, data in m.lists(apt).items()]
        return out + [erofs.Entry(mirror.SOURCES, "file", 0o644, data=m.sources(apt))]

    def test_the_lists_and_sources_name_the_snapshot(self):
        apt = mirror.snapshot(SNAPSHOT, "amd64")
        self.assertEqual(apt.uri, "http://snapshot.debian.org/archive/debian/20261116T000000Z")
        m = self.gather_vm()
        lists = m.lists(apt)
        self.assertEqual(sorted(lists), [VM_PREFIX + "InRelease", VM_PREFIX + "main_binary-all_Packages",
                                         VM_PREFIX + "main_binary-amd64_Packages"])
        with open(m.inrelease, "rb") as f:
            self.assertEqual(lists[VM_PREFIX + "InRelease"], f.read())
        self.assertIn(b"Package: fonts-noto-cjk\n", lists[VM_PREFIX + "main_binary-amd64_Packages"])
        sources = m.sources(apt).decode()
        self.assertIn("Types: deb\nURIs: http://snapshot.debian.org/archive/debian/20261116T000000Z\n"
                      "Suites: trixie\nComponents: main\n", sources)
        self.assertIn("Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp\n", sources)
        self.assertNotIn("deb.debian.org", sources)

    def test_lists_need_the_indexes_they_name(self):
        with self.assertRaisesRegex(mirror.MirrorError, "amd64"):
            self.gather().lists(mirror.snapshot(SNAPSHOT, "amd64"))

    def test_the_apt_check_of_each_root_takes_its_own_lists(self):
        apt = mirror.snapshot(SNAPSHOT, "amd64")
        vm = self.entries(self.gather_vm(), apt)
        self.assertEqual(check_image.check_apt(vm, None, apt), [])
        self.assertTrue(check_image.check_apt(vm, None))
        copy = self.entries(self.gather(), mirror.COPY)
        self.assertTrue(check_image.check_apt(copy, None, apt))
        self.assertEqual(check_image.check_apt(copy, None), [])

    def test_the_vm_roots_apt_is_root_tsvs_snapshot(self):
        apt = check_image.vm_apt()
        self.assertEqual(apt.uri, "http://snapshot.debian.org/archive/debian/20261116T000000Z")
        self.assertEqual(apt.arches, ("amd64", "all"))
        self.assertEqual(apt.prefix("trixie"), VM_PREFIX)


if __name__ == "__main__":
    unittest.main()
