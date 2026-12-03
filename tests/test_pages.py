"""make test: the site assembly, build/pages.py, with no network.

Each test makes the pinned unkernel files, a release's five files, a small
copy of Debian's archive (fakeapt.py) and a page in a folder of its own.
unkernel's files are fetched from file: URLs through build/fetch.py, so a
pin whose SHA-256 differs goes through the same check as a download.

    good        a site from good inputs holds the page, unkernel's files,
                both roots and their licence lists, and a site.json that
                gives each root's download
    pins        a file whose SHA-256 differs from its pin stops the
                assembly, and so does a page.json that names another tag,
                abi, kernel or SMP kernel, or a package of another version
                or without its page code; build/unkernel.tsv pins the SMP
                kernel of its release
    page        a page without its service worker stops the assembly
    serve       build/serve.py sends COOP and COEP, and leaves them out
                with --no-isolation
    image       a missing root or licence list, a file that differs from
                SHA256SUMS, a SHA256SUMS that names another set of files,
                and a release that carries the CPU initramfs, beside the
                roots or in their place, each stop the assembly
    site        a stopped assembly leaves the site as it was, and a folder
                that is not a site is never replaced
    debian      site.json gives the Debian root, a data disk named for the
                root's SHA-256, so that each root gets a fresh one, and a
                first visit of the kernel, the page code and what
                build/boot.tsv says the boot reads; a missing or unmeasured
                boot.tsv stops the assembly
    apt         the site serves the copy of Debian that build/mirror.py
                checks, with its licence list, which sources.html links,
                and site.json names the host the page routes to it; a copy
                whose signature fails stops the assembly
    sources     sources.html links each GPL or LGPL package of the roots at
                the source its licence row names, and each package of the
                copy of Debian at its source package's exact version on
                snapshot.debian.org, as its record gives it; a GPL or LGPL
                row with no link to its source, and a copy's pin that names
                another source than its record, stop the assembly
    gpu         site.json gives the GPU root, a data disk of its own, the
                guest memory, the copy of Debian and a first visit of the
                kernel, the page code, unkernel's GL renderer and what
                build/boot.tsv's gpu- rows say the boot reads; sources.html
                links each GPL or LGPL package of Mesa that licences-gpu.tsv
                lists; a release that names a Mesa disk, or a GPU root
                without its measurement, stops the assembly
    large       site.json gives the large files' address: ./, the site
                itself, by default, and the address --large-files names;
                an address that is not https or does not end in / stops
                the assembly
    vm          with the virtual machine's files, site.json names the
                release or the preview prerelease that holds them, each
                file's address, size and SHA-256, its sums file, and what
                it is built from: Debian's trixie-slim root for amd64 by
                its digest, the snapshot, and the vtium and vtium-demo
                commits; sources.html links the source of each component
                of its licence lists; SHA256SUMS-vm that lacks a file or
                names another, a file that differs from it, a release
                other than vtium's tag or preview, a virtual machine of
                another vtium than the roots', or apt lists of another
                snapshot stop the assembly; without them site.json names
                no virtual machine
"""

import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
import functools
import http.server
import tempfile
import threading
import unittest
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
sys.path.insert(0, HERE)
import fakeapt  # noqa: E402
import fetch  # noqa: E402
import mirror  # noqa: E402
import pages as site_py  # noqa: E402
import serve  # noqa: E402

RELEASE = "v0.9.0-test"
LICENCES = (
    "# The licence of every file in this image.\n"
    "/usr/bin/vtium\tvtium\t" + "a" * 40 + "\tGPL-3.0-or-later\thttps://example.org/vtium/tree/" + "a" * 40 + "\n"
    "/etc/inittab\tvtium-demo\t" + "b" * 40 + "\tMIT\thttps://example.org/vtium-demo/tree/" + "b" * 40 + "\n"
    "/usr/bin/busybox\tbusybox-static\t1:1.35\tGPL-2.0-only\thttps://example.org/busybox/1.35/\n"
)

# Rows of the Debian root's licence list: an LGPL package whose record names
# its source with a binNMU's version, a GPL one, and one under the Zlib
# licence.
DEBIAN_ROWS = (
    "/usr/bin/ldd\tlibc-bin\t2.41-12+b1\tLGPL-2.1-or-later\thttps://snapshot.debian.org/package/glibc/2.41-12/\n"
    "/usr/bin/bash\tbash\t5.2.37-2\tGPL-3.0-or-later\thttps://snapshot.debian.org/package/bash/5.2.37-2/\n"
    "/usr/lib/libz.so.1\tzlib1g\t1:1.3+b1\tZlib\thttps://snapshot.debian.org/package/zlib/1:1.3/\n"
)


# Rows of the GPU root's licence list: Mesa's driver, and an LGPL package
# Mesa depends on, whose source has another name.
GPU_ROWS = (
    "/usr/lib/aarch64-linux-gnu/libgallium-25.0.7-2+deb13u1.so\tmesa-libgallium\t25.0.7-2+deb13u1\t"
    "MIT AND GPL-2.0-only\thttps://snapshot.debian.org/package/mesa/25.0.7-2+deb13u1/\n"
    "/usr/lib/aarch64-linux-gnu/libsensors.so.5\tlibsensors5\t1:3.6.2-2\tGPL-2.0-or-later AND LGPL-2.1-or-later\t"
    "https://snapshot.debian.org/package/lm-sensors/1:3.6.2-2/\n"
)

DEBIAN_ROOT = b"\0" * 1024 + b"kwroot erofs"
GPU_ROOT = b"\0" * 1024 + b"kwroot erofs with mesa"
BOOT = ("login\t30000000\nwelcome\t35000000\nmeasured\t2026-12-01\nvtium\t" + "c" * 40 + "\n"
        "gpu-login\t50000000\ngpu-welcome\t55000000\ngpu-measured\t2026-12-02\ngpu-vtium\t" + "d" * 40 + "\n")


def sha(data):
    return hashlib.sha256(data).hexdigest()


# The vtium release tag of the tests of the virtual machine.
VM_TAG = "v1.0.0-alpha.14"
# The virtual machine's inputs as a pin file, root.tsv's form: the snapshot
# and Debian's trixie-slim root for each machine.
SNAPSHOT = "https://snapshot.debian.org/archive/debian/20260101T000000Z"
VM_PINS = (
    f"snapshot\t{SNAPSHOT}\n"
    "file\tdebian-trixie-slim\t13.0-20260101\thttps://example.org/arm64/rootfs.tar.gz\t" + "1" * 64
    + "\t-\thttps://example.org/arm64\n"
    "file\tdebian-trixie-slim:amd64\t13.0-20260101\thttps://example.org/amd64/rootfs.tar.gz\t" + "2" * 64
    + "\t-\thttps://example.org/amd64\n"
)
# The virtual machine's licence lists, the root's and the boot partition's,
# as its QEMU zip holds them.
VM_ROOT_LIST = LICENCES + (
    "/var/lib/apt/lists/trixie_InRelease\tdebian-trixie-inrelease\t13.0-20260101\tnone stated\t"
    f"{SNAPSHOT}/dists/trixie/\n"
)
VM_BOOT_LIST = (
    "# The boot partition's list.\n"
    "/vmlinuz\tlinux-image-6.12.0-amd64-unsigned\t6.12.0-1\tGPL-2.0-only\t"
    "https://snapshot.debian.org/package/linux/6.12.0-1/\n"
    "/ldlinux.sys\tsyslinux\t3:6.04\tGPL-2.0-or-later\thttps://snapshot.debian.org/package/syslinux/3:6.04/\n"
)


def qemu_zip(root_list, boot_list):
    """A QEMU zip with the virtual machine's two licence lists."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{site_py.vm.BASE}/{site_py.vm.QCOW2}", b"QFI\xfb")
        z.writestr(f"{site_py.vm.BASE}/{site_py.vm.ROOT_LIST}", root_list)
        z.writestr(f"{site_py.vm.BASE}/{site_py.vm.BOOT_LIST}", boot_list)
    return buf.getvalue()


def tgz(members):
    """A gzipped tar of members: name -> bytes."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class Inputs:
    """The inputs of one assembly, in tmp: the release files on a file: URL,
    their pin file, a release folder and a page."""

    def __init__(self, tmp):
        self.tmp = tmp
        self.kernel = gzip.compress(b"\0asm kernel", mtime=0)
        self.kernel_smp = gzip.compress(b"\0asm kernel for several CPUs", mtime=0)
        self.package = {
            "package/package.json": json.dumps({"version": RELEASE[1:]}).encode(),
            "package/dist/web.mjs": b'import "./_chunks/core.mjs";\n',
            "package/dist/_chunks/core.mjs": b"export const core = 1;\n",
            "package/LICENSE": b"GPL-2.0\n",
            "package/LICENSE-MIT": b"MIT\n",
            "package/THIRD-PARTY.md": b"# Third party\n",
            "package/dist/virgl.mjs": b"export default 1;\n",
            "package/dist/virgl.wasm": b"\0asm virgl",
        }
        self.page_json = {"tag": RELEASE, "abi": 4,
                          "kernel": {"gz": {"file": "unkernel-up.wasm.gz", "sha256": sha(self.kernel)}},
                          "kernelSmp": {"gz": {"file": "unkernel-smp.wasm.gz", "sha256": sha(self.kernel_smp)}},
                          "gl": [{"file": "virgl.mjs", "sha256": sha(self.package["package/dist/virgl.mjs"])},
                                 {"file": "virgl.wasm", "sha256": sha(self.package["package/dist/virgl.wasm"])}]}
        # The release's files: each root and its licence list, and any
        # other file the release carries. A value of None leaves the file
        # out of the release and out of SHA256SUMS.
        self.release_files = {
            site_py.DEBIAN_ROOT: DEBIAN_ROOT, site_py.DEBIAN_LICENCES: LICENCES.encode(),
            site_py.GPU_ROOT: GPU_ROOT, site_py.GPU_LICENCES: (LICENCES + GPU_ROWS).encode(),
        }
        self.page = {"index.html": b"<!doctype html>\n", "page.css": b"body{}\n", "page.js": b"// page\n",
                     "coi-sw.js": b"// service worker\n"}
        self.release = os.path.join(tmp, "release")
        self.site = os.path.join(tmp, "site")
        self.out = os.path.join(tmp, "out")
        self.pins = os.path.join(tmp, "unkernel.tsv")
        self.page_dir = os.path.join(tmp, "page")
        self.pin_overrides = {}
        # build/boot.tsv's text.
        self.boot = BOOT
        self.boot_path = os.path.join(tmp, "boot.tsv")
        # The copy of Debian's archive (fakeapt.py), and the large files'
        # address.
        self.apt = fakeapt.Archive(os.path.join(tmp, "archive"))
        self.large_files = site_py.LARGE_FILES
        # The virtual machine's files, as the release names them, or None
        # for a site without them; their sums file, or None for one written
        # from them; the release they are published as; and the pins they
        # were built from.
        self.vm = None
        self.vm_sums = None
        self.vm_release = ""
        self.vm_dir = os.path.join(tmp, "vm")
        self.vm_pins = VM_PINS
        self.vm_pins_path = os.path.join(tmp, "root.tsv")

    def with_vm(self, release=VM_TAG, root_list=VM_ROOT_LIST, boot_list=VM_BOOT_LIST):
        self.vm = {site_py.vm.OVA: b"ova " * 100, site_py.vm.QEMU_ZIP: qemu_zip(root_list, boot_list)}
        self.vm_release = release

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def make(self, sums=None):
        served = os.path.join(self.tmp, "served")
        files = {
            "unkernel-up.wasm.gz": self.kernel,
            "unkernel-smp.wasm.gz": self.kernel_smp,
            "unkernel.tgz": tgz(self.package),
            "page.json": json.dumps(self.page_json).encode(),
        }
        rows = [f"release\t{RELEASE}", "abi\t4"]
        for (name, data), url_name in zip(
                [("unkernel-up.wasm.gz", files["unkernel-up.wasm.gz"]),
                 ("unkernel-smp.wasm.gz", files["unkernel-smp.wasm.gz"]),
                 ("unkernel.tgz", files["unkernel.tgz"]),
                 ("unkernel-page.json", files["page.json"])],
                ["unkernel-up.wasm.gz", "unkernel-smp.wasm.gz", "unkernel.tgz", "page.json"]):
            path = os.path.join(served, url_name)
            self.write(path, data)
            pinned = self.pin_overrides.get(name, sha(data))
            rows.append("\t".join(["file", name, RELEASE, "file://" + path, pinned, "MIT",
                                   "https://example.org/unkernel/" + RELEASE]))
        self.write(self.pins, ("\n".join(rows) + "\n").encode())
        released = {name: data for name, data in self.release_files.items() if data is not None}
        for name, data in released.items():
            self.write(os.path.join(self.release, name), data)
        if sums is None:
            sums = "".join(f"{sha(data)}  {name}\n" for name, data in released.items())
        if self.boot is not None:
            self.write(self.boot_path, self.boot.encode())
        self.write(os.path.join(self.release, site_py.SUMS), sums.encode())
        for name, data in self.page.items():
            self.write(os.path.join(self.page_dir, name), data)
        self.write(self.vm_pins_path, self.vm_pins.encode())
        if self.vm is not None:
            vm_files = {name: data for name, data in self.vm.items() if data is not None}
            for name, data in vm_files.items():
                self.write(os.path.join(self.vm_dir, name), data)
            vm_sums = self.vm_sums
            if vm_sums is None:
                vm_sums = "".join(f"{sha(data)}  {name}\n" for name, data in vm_files.items())
            self.write(os.path.join(self.vm_dir, site_py.VM_SUMS), vm_sums.encode())

    def assemble(self, tag="v1.0"):
        self.apt.make()
        return site_py.assemble(self.release, self.site, self.out, tag,
                                pins_path=self.pins, page_dir=self.page_dir, boot_path=self.boot_path,
                                large_files=self.large_files, mirror_pins=self.apt.pins,
                                gnupghome=fakeapt.keys()["public"],
                                vm_dir=self.vm_dir if self.vm is not None else None,
                                vm_release=self.vm_release, root_pins=self.vm_pins_path)


@unittest.skipUnless(fakeapt.GPG, "the site needs gpg for its copy of Debian")
class SiteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.inputs = Inputs(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def stops(self, *errors, tag="v1.0"):
        self.inputs.make()
        with self.assertRaises(errors or (site_py.SiteError,)):
            self.inputs.assemble(tag)
        self.assertFalse(os.path.exists(self.inputs.site))


class GoodTest(SiteTest):
    def test_a_site_from_good_inputs(self):
        self.inputs.make()
        m = self.inputs.assemble()
        site = self.inputs.site
        for name in ("index.html", "page.css", "page.js", "coi-sw.js", "site.json", "sources.html",
                     "unkernel/unkernel-up.wasm.gz", "unkernel/unkernel-smp.wasm.gz", "unkernel/web.mjs", "unkernel/_chunks/core.mjs",
                     "unkernel/LICENSE", "unkernel/LICENSE-MIT", "unkernel/THIRD-PARTY.md",
                     "image/vtium-demo-debian-aarch64.erofs", "image/licences-debian.tsv",
                     "image/vtium-demo-gpu-aarch64.erofs", "image/licences-gpu.tsv", "image/SHA256SUMS",
                     "apt/licences.tsv"):
            self.assertTrue(os.path.isfile(os.path.join(site, name)), name)
        self.assertEqual(sorted(os.listdir(os.path.join(site, "image"))),
                         sorted(site_py.RELEASE_FILES + (site_py.SUMS,)))
        with open(os.path.join(site, "site.json")) as f:
            on_disk = json.load(f)
        self.assertEqual(on_disk, m)
        self.assertEqual(m["vtium"], {"tag": "v1.0", "commit": "a" * 40})
        self.assertEqual(m["unkernel"]["release"], RELEASE)
        self.assertEqual(m["unkernel"]["kernelSmp"], "unkernel/unkernel-smp.wasm.gz")
        self.assertEqual(m["unkernel"]["kernelBytes"], len(self.inputs.kernel))
        self.assertEqual(m["unkernel"]["kernelSmpBytes"], len(self.inputs.kernel_smp))
        with open(os.path.join(site, "unkernel/unkernel-smp.wasm.gz"), "rb") as f:
            self.assertEqual(f.read(), self.inputs.kernel_smp)
        # The page boots one of the two roots, and no image of another kind.
        self.assertEqual(sorted(m), ["debian", "gpu", "largeFiles", "unkernel", "vtium"])
        with open(os.path.join(site, "unkernel/_chunks/core.mjs"), "rb") as f:
            self.assertEqual(f.read(), self.inputs.package["package/dist/_chunks/core.mjs"])

    def test_sources_name_each_gpl_program_and_unkernel(self):
        self.inputs.make()
        self.inputs.assemble()
        with open(os.path.join(self.inputs.site, "sources.html")) as f:
            page = f.read()
        self.assertIn("https://example.org/busybox/1.35/", page)
        self.assertIn("https://example.org/vtium/tree/", page)
        self.assertIn("https://example.org/unkernel/" + RELEASE, page)
        # vtium-demo's own MIT files are not a row of the GPL table.
        self.assertNotIn("<td>vtium-demo</td>", page)

    def test_a_second_assembly_replaces_the_first(self):
        self.inputs.make()
        self.inputs.assemble()
        self.inputs.page["page.js"] = b"// page 2\n"
        self.inputs.make()
        self.inputs.assemble()
        with open(os.path.join(self.inputs.site, "page.js"), "rb") as f:
            self.assertEqual(f.read(), b"// page 2\n")


class PinsTest(SiteTest):
    def test_stops_on_a_kernel_that_differs_from_its_pin(self):
        self.inputs.pin_overrides["unkernel-up.wasm.gz"] = "0" * 64
        self.stops(fetch.PinError)

    def test_stops_on_a_package_that_differs_from_its_pin(self):
        self.inputs.pin_overrides["unkernel.tgz"] = "0" * 64
        self.stops(fetch.PinError)

    def test_stops_on_a_page_json_that_differs_from_its_pin(self):
        self.inputs.pin_overrides["unkernel-page.json"] = "0" * 64
        self.stops(fetch.PinError)

    def test_stops_on_an_smp_kernel_that_differs_from_its_pin(self):
        self.inputs.pin_overrides["unkernel-smp.wasm.gz"] = "0" * 64
        self.stops(fetch.PinError)

    def test_stops_on_a_page_json_that_names_another_smp_kernel(self):
        self.inputs.page_json["kernelSmp"]["gz"]["sha256"] = "1" * 64
        self.stops()

    def test_stops_on_a_page_json_without_an_smp_kernel(self):
        del self.inputs.page_json["kernelSmp"]
        self.stops()

    def test_the_pin_file_pins_the_smp_kernel_of_its_release(self):
        path = os.path.join(HERE, "..", "build", "unkernel.tsv")
        settings, pins = site_py.read_unkernel_pins(path)
        pin = pins[site_py.KERNEL_SMP]
        self.assertEqual(pin.kind, "file")
        self.assertEqual(pin.url, "https://github.com/pithings/unkernel/releases/download/"
                         f"{settings['release']}/{site_py.KERNEL_SMP}")
        self.assertRegex(pin.sha256, "^[0-9a-f]{64}$")

    def test_stops_on_a_page_json_of_another_abi(self):
        self.inputs.page_json["abi"] = 5
        self.stops()

    def test_stops_on_a_page_json_of_another_release(self):
        self.inputs.page_json["tag"] = "v0.9.1-test"
        self.stops()

    def test_stops_on_a_page_json_that_names_another_kernel(self):
        self.inputs.page_json["kernel"]["gz"]["sha256"] = "1" * 64
        self.stops()

    def test_stops_on_a_package_of_another_version(self):
        self.inputs.package["package/package.json"] = b'{"version": "0.8.0"}'
        self.stops()

    def test_stops_on_a_package_without_its_page_code(self):
        del self.inputs.package["package/dist/_chunks/core.mjs"]
        self.stops()


# The CPU initramfs and its licence list, which releases carried before
# the Debian root took its place.
CPU_INITRAMFS = {"vtium-demo-aarch64.cpio.gz": gzip.compress(b"070701 cpio", mtime=0),
                 "licences.tsv": LICENCES.encode()}


class ImageTest(SiteTest):
    def test_stops_on_a_missing_root_or_licence_list(self):
        for name in site_py.RELEASE_FILES:
            saved = self.inputs.release_files[name]
            self.inputs.release_files[name] = None
            self.stops()
            self.inputs.release_files[name] = saved

    def test_stops_on_a_root_that_differs_from_sha256sums(self):
        for name in (site_py.DEBIAN_ROOT, site_py.GPU_ROOT):
            self.inputs.make()
            with open(os.path.join(self.inputs.release, name), "ab") as f:
                f.write(b"x")
            with self.assertRaises(site_py.SiteError, msg=name):
                self.inputs.assemble()

    def test_stops_on_sha256sums_that_lack_a_file(self):
        files = self.inputs.release_files
        self.inputs.make(sums="".join(f"{sha(files[n])}  {n}\n" for n in site_py.RELEASE_FILES[:3]))
        with self.assertRaises(site_py.SiteError):
            self.inputs.assemble()

    def test_stops_on_sha256sums_that_name_another_file(self):
        self.inputs.release_files["extra.txt"] = b""
        self.stops()

    def test_stops_on_a_release_that_carries_the_cpu_initramfs(self):
        self.inputs.release_files.update(CPU_INITRAMFS)
        self.stops()

    def test_stops_on_a_release_of_the_cpu_initramfs_alone(self):
        # A release as they were before the Debian root: the initramfs,
        # its list and the GPU root.
        self.inputs.release_files.update(CPU_INITRAMFS)
        self.inputs.release_files[site_py.DEBIAN_ROOT] = None
        self.inputs.release_files[site_py.DEBIAN_LICENCES] = None
        self.stops()

    def test_stops_on_a_missing_sha256sums(self):
        self.inputs.make()
        os.remove(os.path.join(self.inputs.release, site_py.SUMS))
        with self.assertRaises(site_py.SiteError):
            self.inputs.assemble()


class PageTest(SiteTest):
    def test_stops_on_a_page_without_its_service_worker(self):
        del self.inputs.page["coi-sw.js"]
        self.stops()

    def test_the_page_registers_its_service_worker(self):
        page = os.path.join(HERE, "..", "page")
        self.assertTrue(os.path.isfile(os.path.join(page, site_py.SERVICE_WORKER)))
        with open(os.path.join(page, "page.js"), encoding="utf-8") as f:
            self.assertIn(f'serviceWorker.register("{site_py.SERVICE_WORKER}")', f.read())


class ServeTest(unittest.TestCase):
    def headers(self, isolate):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "index.html"), "w") as f:
                f.write("page")
            handler = type("H", (serve.Handler,), {"isolate": isolate,
                                                     "log_message": lambda *a: None})
            server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), functools.partial(handler, directory=tmp))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_address[1]}/index.html"
                with urllib.request.urlopen(url) as r:
                    return dict(r.headers)
            finally:
                server.shutdown()
                server.server_close()

    def test_sends_the_isolation_headers(self):
        h = self.headers(True)
        self.assertEqual(h.get("Cross-Origin-Opener-Policy"), "same-origin")
        self.assertEqual(h.get("Cross-Origin-Embedder-Policy"), "require-corp")

    def test_no_isolation_sends_neither(self):
        h = self.headers(False)
        self.assertNotIn("Cross-Origin-Opener-Policy", h)
        self.assertNotIn("Cross-Origin-Embedder-Policy", h)


def first_visit(site, text, raw):
    """The bytes the site's files of text, gzipped, and of raw cost a first
    visit, as pages.py counts them."""
    files = {}
    for name in text + raw:
        with open(os.path.join(site, name), "rb") as f:
            files[name] = f.read()
    return site_py.first_visit(files, text, raw)


class DebianTest(SiteTest):
    ROOT = DEBIAN_ROOT

    def test_site_json_gives_the_root_its_disk_and_its_first_visit(self):
        self.inputs.make()
        m = self.inputs.assemble()
        d = m["debian"]
        self.assertEqual(d["image"], {"file": "image/vtium-demo-debian-aarch64.erofs", "bytes": len(self.ROOT),
                                      "sha256": sha(self.ROOT)})
        self.assertEqual(d["disk"], {"name": "vtium-demo-" + sha(self.ROOT)[:16]})
        self.assertEqual(d["boot"], {"login": 30000000, "welcome": 35000000, "measured": "2026-12-01",
                                     "vtium": "c" * 40})
        # The kernel and the page code, and what the boot reads by the
        # welcome. site.json carries its own figure, so its gzipped size is
        # that of the copy before the last figure went in, a byte or so off.
        want = first_visit(self.inputs.site, ("index.html", "page.css", "page.js", "coi-sw.js", "site.json",
                                              "unkernel/web.mjs", "unkernel/_chunks/core.mjs"),
                           ("unkernel/unkernel-up.wasm.gz",)) + 35000000
        self.assertLessEqual(abs(d["download"]["bytes"] - want), 4)
        for name in ("image/vtium-demo-debian-aarch64.erofs", "image/licences-debian.tsv"):
            self.assertTrue(os.path.isfile(os.path.join(self.inputs.site, name)), name)
        with open(os.path.join(self.inputs.site, "sources.html")) as f:
            self.assertIn('href="image/licences-debian.tsv"', f.read())

    def test_each_root_gets_a_disk_of_its_own(self):
        self.inputs.make()
        first = self.inputs.assemble()["debian"]["disk"]["name"]
        self.inputs.release_files[site_py.DEBIAN_ROOT] = self.ROOT + b"!"
        self.inputs.make()
        second = self.inputs.assemble()["debian"]["disk"]["name"]
        self.assertNotEqual(first, second)
        self.assertRegex(second, "^vtium-demo-[0-9a-f]{16}$")

    def test_stops_without_a_measurement(self):
        self.inputs.boot = None
        self.stops()

    def test_stops_on_a_measurement_without_the_welcome(self):
        self.inputs.boot = self.inputs.boot.replace("\nwelcome\t35000000\n", "\n")
        self.stops()

    def test_the_site_serves_the_copy_of_debian(self):
        self.inputs.make()
        m = self.inputs.assemble()
        apt = m["debian"]["apt"]
        self.assertEqual(apt["host"], "deb.debian.org")
        self.assertEqual(apt["path"], "apt")
        self.assertEqual(apt["packages"], sorted(mirror.PACKAGES))
        self.assertEqual(apt["bytes"], sum(len(d) for d in self.inputs.apt.debs.values()))
        site = self.inputs.site
        self.assertTrue(os.path.isfile(os.path.join(site, "apt/debian/dists/trixie/InRelease")))
        for arch in ("arm64", "all"):
            self.assertTrue(os.path.isfile(os.path.join(site, f"apt/debian/dists/trixie/main/binary-{arch}/Packages.xz")))
        for name, data in self.inputs.apt.debs.items():
            with open(os.path.join(site, "apt/debian", self.inputs.apt.filename(name)), "rb") as f:
                self.assertEqual(f.read(), data)
        with open(os.path.join(site, "apt/licences.tsv")) as f:
            rows = [line.split("\t")[0] for line in f if not line.startswith("#")]
        self.assertEqual(sorted(rows), sorted(mirror.PACKAGES))
        with open(os.path.join(site, "sources.html")) as f:
            self.assertIn('href="apt/licences.tsv"', f.read())

    def sources(self):
        with open(os.path.join(self.inputs.site, "sources.html")) as f:
            return f.read()

    def test_sources_link_each_gpl_or_lgpl_package_of_the_root(self):
        self.inputs.release_files[site_py.DEBIAN_LICENCES] = (LICENCES + DEBIAN_ROWS).encode()
        self.inputs.make()
        self.inputs.assemble()
        page = self.sources()
        self.assertIn("<tr><td>libc-bin</td><td>2.41-12+b1</td><td>LGPL-2.1-or-later</td>"
                      '<td><a href="https://snapshot.debian.org/package/glibc/2.41-12/">', page)
        self.assertIn('/">https://snapshot.debian.org/package/glibc/2.41-12/</a></td>'
                      '<td><a href="image/licences-debian.tsv">licences-debian.tsv</a></td></tr>', page)
        # A row both lists hold names both.
        self.assertIn('<td><a href="image/licences-debian.tsv">licences-debian.tsv</a>, '
                      '<a href="image/licences-gpu.tsv">licences-gpu.tsv</a></td></tr>', page)
        self.assertIn("<tr><td>bash</td><td>5.2.37-2</td>", page)
        self.assertIn("https://snapshot.debian.org/package/bash/5.2.37-2/", page)
        self.assertNotIn("<td>zlib1g</td>", page.split('id="copy"')[0])

    def test_stops_on_a_gpl_package_with_no_link_to_its_source(self):
        self.inputs.release_files[site_py.DEBIAN_LICENCES] = (
            LICENCES + DEBIAN_ROWS.replace("https://snapshot.debian.org/package/bash/5.2.37-2/", "-")).encode()
        self.stops()

    def test_sources_link_each_package_of_the_copy_at_its_exact_version(self):
        # A binNMU's record names its source's version, which the link takes.
        self.inputs.apt.source = {"fonts-noto-cjk": "fonts-noto-cjk (1:1.0-1)", "fonts-noto-core": "fonts-noto"}
        self.inputs.make()
        self.inputs.assemble()
        copy = self.sources().split('id="copy"')[1]
        for name in mirror.PACKAGES:
            self.assertIn(f"<tr><td>{name}</td><td>1.0-1</td><td>OFL-1.1</td>", copy)
        self.assertIn('href="https://snapshot.debian.org/package/fonts-noto-cjk/1:1.0-1/"', copy)
        self.assertIn('href="https://snapshot.debian.org/package/fonts-noto/1.0-1/"', copy)
        self.assertIn('href="https://snapshot.debian.org/package/fonts-dejavu-mono/1.0-1/"', copy)
        self.assertEqual(copy.count("https://snapshot.debian.org/package/") // 2, len(mirror.PACKAGES))

    def test_stops_on_a_copy_pin_that_names_another_source(self):
        self.inputs.apt.pin_source = {"fonts-noto-core": "https://snapshot.debian.org/package/fonts-noto-core/1.0-1/"}
        self.inputs.apt.source = {"fonts-noto-core": "fonts-noto"}
        self.stops()

    def test_stops_on_a_copy_record_whose_source_does_not_read(self):
        self.inputs.apt.source = {"fonts-noto-core": "fonts-noto (1.0"}
        self.inputs.apt.pin_source = {"fonts-noto-core": "https://snapshot.debian.org/package/fonts-noto/1.0-1/"}
        self.stops()

    def test_stops_on_a_copy_whose_signature_fails(self):
        self.inputs.apt.signer = "other"
        self.inputs.make()
        with self.assertRaises(mirror.MirrorError):
            self.inputs.assemble()
        self.assertFalse(os.path.exists(self.inputs.site))

    def test_the_large_files_are_the_sites_by_default(self):
        self.inputs.make()
        self.assertEqual(self.inputs.assemble()["largeFiles"], "./")

    def test_a_changed_large_files_address(self):
        self.inputs.large_files = "https://files.example/vtium-demo/"
        self.inputs.make()
        m = self.inputs.assemble()
        self.assertEqual(m["largeFiles"], "https://files.example/vtium-demo/")
        with open(os.path.join(self.inputs.site, "site.json")) as f:
            self.assertEqual(json.load(f)["largeFiles"], "https://files.example/vtium-demo/")
        # The site still holds them, ready to upload to that address.
        self.assertTrue(os.path.isfile(os.path.join(self.inputs.site, "image", site_py.DEBIAN_ROOT)))
        self.assertTrue(os.path.isfile(os.path.join(self.inputs.site, "apt/debian/dists/trixie/InRelease")))

    def test_stops_on_a_large_files_address_that_is_not_https_ending_in_a_slash(self):
        for base in ("http://files.example/", "https://files.example/vtium-demo", "files/", ""):
            self.inputs.large_files = base
            self.inputs.make()
            with self.assertRaises(site_py.SiteError, msg=base):
                self.inputs.assemble()

    def test_the_repositorys_measurement_reads(self):
        boot = site_py.read_boot_reads(site_py.BOOT_READS)
        self.assertGreater(boot["welcome"], 1_000_000)
        self.assertRegex(boot["measured"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(boot["vtium"], "^[0-9a-f]{40}$")


class GpuTest(SiteTest):
    ROOT = GPU_ROOT

    def test_site_json_gives_the_root_its_disk_its_renderer_and_its_first_visit(self):
        self.inputs.make()
        m = self.inputs.assemble()
        g = m["gpu"]
        self.assertEqual(g["image"], {"file": "image/vtium-demo-gpu-aarch64.erofs", "bytes": len(self.ROOT),
                                      "sha256": sha(self.ROOT)})
        self.assertEqual(g["disk"], {"name": "vtium-demo-" + sha(self.ROOT)[:16]})
        self.assertEqual(g["boot"], {"login": 50000000, "welcome": 55000000, "measured": "2026-12-02",
                                     "vtium": "d" * 40})
        self.assertEqual(g["memoryMiB"], 1024)
        self.assertEqual(g["apt"]["host"], "deb.debian.org")
        # The Debian root's first visit, with unkernel's GL renderer and
        # what the boot reads of this root by the welcome.
        site = self.inputs.site
        renderer = (len(gzip.compress(self.inputs.package["package/dist/virgl.mjs"], 6, mtime=0))
                    + len(self.inputs.package["package/dist/virgl.wasm"]))
        self.assertEqual(g["download"]["bytes"],
                         m["debian"]["download"]["bytes"] - 35000000 + renderer + 55000000)
        for name in ("image/vtium-demo-gpu-aarch64.erofs", "image/licences-gpu.tsv",
                     "apt/debian/dists/trixie/InRelease", "apt/licences.tsv"):
            self.assertTrue(os.path.isfile(os.path.join(site, name)), name)

    def test_each_root_has_its_own_disk_and_measurement(self):
        self.inputs.make()
        m = self.inputs.assemble()
        self.assertNotEqual(m["gpu"]["disk"], m["debian"]["disk"])
        self.assertEqual(m["debian"]["boot"]["welcome"], 35000000)
        self.assertEqual(m["gpu"]["boot"]["welcome"], 55000000)
        self.assertEqual(m["gpu"]["apt"], m["debian"]["apt"])

    def test_sources_link_each_gpl_or_lgpl_package_of_mesa(self):
        self.inputs.make()
        self.inputs.assemble()
        with open(os.path.join(self.inputs.site, "sources.html")) as f:
            page = f.read()
        self.assertIn('href="image/licences-gpu.tsv"', page)
        self.assertIn("<tr><td>mesa-libgallium</td><td>25.0.7-2+deb13u1</td><td>MIT AND GPL-2.0-only</td>"
                      '<td><a href="https://snapshot.debian.org/package/mesa/25.0.7-2+deb13u1/">', page)
        self.assertIn("<tr><td>libsensors5</td><td>1:3.6.2-2</td>", page)
        self.assertIn('/">https://snapshot.debian.org/package/lm-sensors/1:3.6.2-2/</a></td>'
                      '<td><a href="image/licences-gpu.tsv">licences-gpu.tsv</a></td></tr>', page)

    def test_stops_without_the_gpu_roots_measurement(self):
        self.inputs.boot = self.inputs.boot.replace("gpu-welcome\t55000000\n", "")
        self.stops()

    def test_stops_on_a_release_that_names_a_mesa_disk(self):
        self.inputs.release_files["vtium-demo-gpu-mesa.erofs"] = b"mesa"
        self.stops()

    def test_the_repositorys_measurement_reads(self):
        boot = site_py.read_boot_reads(site_py.BOOT_READS, site_py.GPU_BOOT)
        self.assertGreater(boot["welcome"], 1_000_000)
        self.assertRegex(boot["measured"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(boot["vtium"], "^[0-9a-f]{40}$")


RELEASES = "https://github.com/vtium/vtium-demo/releases"


class VmTest(SiteTest):
    def stops(self, *errors):
        super().stops(*errors, tag=VM_TAG)

    def expected(self, release):
        ova, qemu = self.inputs.vm[site_py.vm.OVA], self.inputs.vm[site_py.vm.QEMU_ZIP]
        return {
            "release": release,
            "page": f"{RELEASES}/tag/{release}",
            "repository": "vtium/vtium-demo",
            "ova": {"name": "vtium-demo-vm-x86_64.ova",
                    "url": f"{RELEASES}/download/{release}/vtium-demo-vm-x86_64.ova",
                    "bytes": 400, "sha256": sha(ova)},
            "qemu": {"name": "vtium-demo-vm-x86_64-qemu.zip",
                     "url": f"{RELEASES}/download/{release}/vtium-demo-vm-x86_64-qemu.zip",
                     "bytes": len(qemu), "sha256": sha(qemu)},
            "sums": {"name": "SHA256SUMS-vm", "url": f"{RELEASES}/download/{release}/SHA256SUMS-vm"},
            "inputs": {
                "base": {"name": "debian-trixie-slim:amd64", "version": "13.0-20260101", "sha256": "2" * 64,
                         "url": "https://example.org/amd64/rootfs.tar.gz", "source": "https://example.org/amd64"},
                "snapshot": SNAPSHOT,
                "vtium": {"commit": "a" * 40, "source": "https://example.org/vtium/tree/" + "a" * 40},
                "demo": {"commit": "b" * 40, "source": "https://example.org/vtium-demo/tree/" + "b" * 40},
            },
        }

    def test_site_json_names_the_files_of_a_release(self):
        self.inputs.with_vm(VM_TAG)
        self.inputs.make()
        m = self.inputs.assemble(VM_TAG)
        self.assertEqual(m["vm"], self.expected(VM_TAG))
        # The site links the files where they are published, and serves
        # none of them.
        for root, _, names in os.walk(self.inputs.site):
            for name in names:
                self.assertNotIn(name, site_py.VM_FILES + (site_py.VM_SUMS,), root)

    def test_site_json_names_the_preview_of_a_commit(self):
        self.inputs.with_vm("preview")
        self.inputs.make()
        m = self.inputs.assemble("v0.9.0-alpha.13-322-g9318fef4b")
        self.assertEqual(m["vm"], self.expected("preview"))
        self.assertEqual(m["vtium"]["tag"], "v0.9.0-alpha.13-322-g9318fef4b")

    def test_no_files_no_virtual_machine(self):
        self.inputs.make()
        m = self.inputs.assemble()
        self.assertNotIn("vm", m)
        with open(os.path.join(self.inputs.site, "sources.html")) as f:
            self.assertNotIn('id="vm"', f.read())

    def test_sources_link_each_component_of_the_virtual_machine(self):
        self.inputs.with_vm()
        self.inputs.make()
        self.inputs.assemble(VM_TAG)
        with open(os.path.join(self.inputs.site, "sources.html")) as f:
            page = f.read()
        vm_part = page[page.index('<h2 id="vm">'):]
        for row in ("<tr><td>linux-image-6.12.0-amd64-unsigned</td><td>6.12.0-1</td><td>GPL-2.0-only</td>"
                    '<td><a href="https://snapshot.debian.org/package/linux/6.12.0-1/">',
                    "<tr><td>syslinux</td><td>3:6.04</td><td>GPL-2.0-or-later</td>"
                    '<td><a href="https://snapshot.debian.org/package/syslinux/3:6.04/">',
                    "<tr><td>busybox-static</td><td>1:1.35</td>",
                    "<tr><td>vtium-demo</td>"):
            self.assertIn(row, vm_part)

    def test_stops_on_sums_that_lack_a_file(self):
        for name in site_py.VM_FILES:
            self.inputs.with_vm()
            self.inputs.vm_sums = "".join(f"{sha(data)}  {n}\n" for n, data in self.inputs.vm.items() if n != name)
            self.stops()

    def test_stops_on_a_missing_file(self):
        for name in site_py.VM_FILES:
            self.inputs.with_vm()
            self.inputs.vm[name] = None
            self.stops()

    def test_stops_on_sums_that_name_another_file(self):
        self.inputs.with_vm()
        self.inputs.vm["vtium-demo-vm-x86_64.img"] = b"disk"
        self.stops()

    def test_stops_on_a_file_that_differs_from_its_sum(self):
        self.inputs.with_vm()
        self.inputs.make()
        with open(os.path.join(self.inputs.vm_dir, site_py.vm.OVA), "ab") as f:
            f.write(b"x")
        with self.assertRaises(site_py.SiteError):
            self.inputs.assemble(VM_TAG)

    def test_stops_on_a_missing_sums_file(self):
        self.inputs.with_vm()
        self.inputs.make()
        os.remove(os.path.join(self.inputs.vm_dir, site_py.VM_SUMS))
        with self.assertRaises(site_py.SiteError):
            self.inputs.assemble(VM_TAG)

    def test_the_roots_sums_never_name_the_virtual_machine(self):
        self.inputs.release_files[site_py.vm.OVA] = b"ova"
        self.stops()

    def test_stops_on_a_release_other_than_the_tag_or_preview(self):
        for release in ("v0.9", "v1.0.0-alpha.13", "v1.0.0-alpha.14-3-gabcdef1", "latest", "Preview"):
            self.inputs.with_vm(release)
            self.stops()

    def test_stops_on_files_without_their_release(self):
        self.inputs.with_vm("")
        self.stops()

    def test_stops_on_a_virtual_machine_of_another_vtium(self):
        self.inputs.with_vm(root_list=VM_ROOT_LIST.replace("a" * 40, "e" * 40))
        self.stops()

    def test_stops_on_apt_lists_of_another_snapshot(self):
        self.inputs.with_vm(root_list=VM_ROOT_LIST.replace("20260101T", "20260102T"))
        self.stops()
        self.inputs.with_vm(root_list=LICENCES)
        self.stops()

    def test_stops_on_a_zip_without_the_licence_lists(self):
        self.inputs.with_vm()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(f"{site_py.vm.BASE}/{site_py.vm.QCOW2}", b"QFI")
        self.inputs.vm[site_py.vm.QEMU_ZIP] = buf.getvalue()
        self.stops()

    def test_the_repositorys_pins_name_the_base_and_the_snapshot(self):
        pins = site_py.rootfs.pins_for(fetch.read_pins(site_py.rootfs.PINS), "amd64")
        base = pins[site_py.rootfs.TARBALL]
        self.assertIn("dist-amd64", open(site_py.rootfs.PINS, encoding="utf-8").read())
        self.assertIn("/docker-debian-artifacts/", base.url)
        self.assertRegex(base.sha256, "^[0-9a-f]{64}$")
        settings = fetch.read_settings(site_py.rootfs.PINS)
        self.assertRegex(settings["snapshot"], r"^https://snapshot\.debian\.org/archive/debian/\d{8}T\d{6}Z$")


class SiteFolderTest(SiteTest):
    def test_a_stopped_assembly_leaves_the_site_as_it_was(self):
        self.inputs.make()
        self.inputs.assemble()
        with open(os.path.join(self.inputs.site, "site.json"), "rb") as f:
            before = f.read()
        self.inputs.page_json["abi"] = 5
        self.inputs.page["page.js"] = b"// page 2\n"
        self.inputs.make()
        with self.assertRaises(site_py.SiteError):
            self.inputs.assemble()
        with open(os.path.join(self.inputs.site, "site.json"), "rb") as f:
            self.assertEqual(f.read(), before)
        with open(os.path.join(self.inputs.site, "page.js"), "rb") as f:
            self.assertEqual(f.read(), b"// page\n")

    def test_never_replaces_a_folder_that_is_not_a_site(self):
        self.inputs.make()
        os.makedirs(self.inputs.site)
        keep = os.path.join(self.inputs.site, "keep.txt")
        with open(keep, "w") as f:
            f.write("mine")
        with self.assertRaises(site_py.SiteError):
            self.inputs.assemble()
        self.assertTrue(os.path.isfile(keep))


if __name__ == "__main__":
    unittest.main()
