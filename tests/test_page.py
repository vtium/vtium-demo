"""make test: the launch page's choices, page/choose.js, run under Node with
no browser.

    flavour    the page boots the Debian root when the site carries it,
               ?cpu the CPU image and ?gpu the GPU root; without the
               Debian root it chooses as before
    files      a root's files name the root, its data disk and what the
               boot reads, and no initramfs; the GPU root's ask for
               unkernel's virtio-gpu card and its guest memory
    disk       the data disk lives in OPFS where the kernel runs in a
               worker and in IndexedDB on the page's thread, named for the
               root, and optional, so a browser that refuses the store
               boots without it; a tab without the disk's lock gets no
               disk; the lock is named after the disk
    large      the root and the copy of Debian come from the site itself
               by default, and from site.json's largeFiles when it names
               another address
    net        the guest's network routes the copy's host to the copy and
               nothing else, for the Debian root and for the GPU root, ?net=0
               and a site without the copy give no
               network, and a worker's spec names a Wisp server the
               browser refuses at once, so an unrouted host is refused
    page       the page passes the root as unkernel's distro and no
               initramfs of its own, from the large files' address, with
               the routes of the flavour it boots as a worker's spec or as
               fetch routes with no backend on the page's thread, holds the
               lock before it boots, and syncs the guest's disks when the
               page is hidden; the GPU root gets unkernel's GL renderer and
               virtio-gpu card and no disk of Mesa's

Node runs choose.js as a module; a machine without Node skips these tests.
"""

import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "..", "page")
CHOOSE = os.path.join(PAGE, "choose.js")
NODE = shutil.which("node")

SITE = {
    "image": {"file": "image/vtium-demo-aarch64.cpio.gz", "bytes": 50},
    "download": {"bytes": 60},
    "debian": {
        "image": {"file": "image/vtium-demo-debian-aarch64.erofs", "bytes": 78},
        "disk": {"name": "vtium-demo-0123456789abcdef"},
        "boot": {"login": 30, "welcome": 35, "measured": "2026-12-01", "vtium": "c" * 40},
        "download": {"bytes": 40},
        "apt": {"host": "deb.debian.org", "path": "apt", "packages": ["fonts-dejavu-mono"], "bytes": 5},
    },
    "largeFiles": "./",
}
PAGE_URL = "https://vtium.github.io/vtium-demo/?debian"
R2 = "https://files.example/vtium-demo/"
GPU = {
    "image": {"file": "image/vtium-demo-gpu-aarch64.erofs", "bytes": 120},
    "disk": {"name": "vtium-demo-fedcba9876543210"},
    "boot": {"login": 50, "welcome": 55, "measured": "2026-12-02", "vtium": "d" * 40},
    "memoryMiB": 1024,
    "download": {"bytes": 70},
    "apt": {"host": "deb.debian.org", "path": "apt", "packages": ["fonts-dejavu-mono"], "bytes": 5},
}


def choose(expression):
    """The value of a JavaScript expression over choose.js's exports, which
    it reaches as c."""
    script = (f"const c = await import({json.dumps('file://' + os.path.abspath(CHOOSE))});\n"
              f"process.stdout.write(JSON.stringify({expression}));\n")
    done = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


@unittest.skipUnless(NODE, "the page's tests need Node")
class FlavourTest(unittest.TestCase):
    def flavour(self, site, search="", webgl2=True):
        return choose(f"c.chooseFlavour({json.dumps(site)}, {json.dumps(search)}, {json.dumps(webgl2)})")

    def test_the_debian_root_is_the_default(self):
        self.assertEqual(self.flavour(SITE), {"flavour": "debian", "why": "debian"})
        self.assertEqual(self.flavour(dict(SITE, gpu=GPU)), {"flavour": "debian", "why": "debian"})
        self.assertEqual(self.flavour(SITE, "?debian"), {"flavour": "debian", "why": "asked"})

    def test_cpu_boots_the_initramfs_and_gpu_the_gpu_root(self):
        self.assertEqual(self.flavour(SITE, "?cpu"), {"flavour": "cpu", "why": "asked"})
        self.assertEqual(self.flavour(dict(SITE, gpu=GPU), "?gpu"), {"flavour": "gpu", "why": "asked"})
        # A site without the GPU root boots the Debian root for ?gpu.
        self.assertEqual(self.flavour(SITE, "?gpu"), {"flavour": "debian", "why": "debian"})

    def test_a_site_without_the_root_chooses_as_before(self):
        old = {k: v for k, v in SITE.items() if k != "debian"}
        self.assertEqual(self.flavour(old), {"flavour": "cpu", "why": "no-gpu"})
        self.assertEqual(self.flavour(dict(old, gpu=GPU)), {"flavour": "gpu", "why": "webgl2"})
        self.assertEqual(self.flavour(dict(old, gpu=GPU), webgl2=False), {"flavour": "cpu", "why": "no-webgl2"})


@unittest.skipUnless(NODE, "the page's tests need Node")
class DiskTest(unittest.TestCase):
    def files(self, flavour="debian"):
        return choose(f"c.flavourFiles({json.dumps(SITE)}, {json.dumps(flavour)})")

    def spec(self, held, worker, flavour="debian"):
        return choose(f"c.dataDiskSpec(c.flavourFiles({json.dumps(SITE)}, {json.dumps(flavour)}), "
                      f"{json.dumps(held)}, {json.dumps(worker)})")

    def test_the_roots_files(self):
        f = self.files()
        self.assertIsNone(f["image"])
        self.assertEqual(f["root"], "image/vtium-demo-debian-aarch64.erofs")
        self.assertEqual(f["rootBytes"], 78)
        self.assertEqual(f["dataDisk"], "vtium-demo-0123456789abcdef")
        self.assertEqual(f["boot"]["welcome"], 35)
        self.assertEqual(f["download"], 40)

    def test_in_a_worker_the_disk_lives_in_opfs(self):
        self.assertEqual(self.spec(True, True), {
            "kind": "data", "template": "bundled", "mode": "persistent", "backend": "opfs",
            "name": "vtium-demo-0123456789abcdef", "optional": True})

    def test_on_the_pages_thread_the_disk_lives_in_indexeddb(self):
        self.assertEqual(self.spec(True, False)["backend"], "idb")

    def test_a_tab_without_the_lock_gets_no_disk(self):
        self.assertIsNone(self.spec(False, True))
        self.assertIsNone(self.spec(False, False))

    def test_an_initramfs_image_gets_no_disk(self):
        self.assertIsNone(self.spec(True, True, "cpu"))
        self.assertIsNone(self.files("cpu")["root"])
        self.assertFalse(self.files("cpu")["gpu"])

    def test_the_gpu_roots_files(self):
        f = choose(f"c.flavourFiles({json.dumps(dict(SITE, gpu=GPU))}, 'gpu')")
        self.assertIsNone(f["image"])
        self.assertEqual(f["root"], "image/vtium-demo-gpu-aarch64.erofs")
        self.assertEqual(f["rootBytes"], 120)
        self.assertTrue(f["gpu"])
        self.assertEqual(f["dataDisk"], "vtium-demo-fedcba9876543210")
        self.assertEqual(f["boot"]["welcome"], 55)
        self.assertEqual(f["memoryMiB"], 1024)
        self.assertEqual(f["download"], 70)
        self.assertFalse(self.files()["gpu"])
        self.assertIsNone(self.files()["memoryMiB"])
        spec = choose(f"c.dataDiskSpec(c.flavourFiles({json.dumps(dict(SITE, gpu=GPU))}, 'gpu'), true, true)")
        self.assertEqual(spec["name"], "vtium-demo-fedcba9876543210")

    def test_the_lock_is_named_after_the_disk(self):
        self.assertEqual(choose('c.diskLock("vtium-demo-0123456789abcdef")'), "kwdisk:vtium-demo-0123456789abcdef")


@unittest.skipUnless(NODE, "the page's tests need Node")
class LargeFilesTest(unittest.TestCase):
    def url(self, site, path):
        return choose(f"c.largeFileUrl({json.dumps(site)}, {json.dumps(path)}, {json.dumps(PAGE_URL)})")

    def test_the_site_itself_by_default(self):
        self.assertEqual(self.url(SITE, "image/vtium-demo-debian-aarch64.erofs"),
                         "https://vtium.github.io/vtium-demo/image/vtium-demo-debian-aarch64.erofs")
        old = {k: v for k, v in SITE.items() if k != "largeFiles"}
        self.assertEqual(self.url(old, "apt"), "https://vtium.github.io/vtium-demo/apt")

    def test_a_changed_address(self):
        self.assertEqual(self.url(dict(SITE, largeFiles=R2), "image/vtium-demo-debian-aarch64.erofs"),
                         "https://files.example/vtium-demo/image/vtium-demo-debian-aarch64.erofs")


@unittest.skipUnless(NODE, "the page's tests need Node")
class NetTest(unittest.TestCase):
    def routes(self, site=SITE, search="", flavour=None):
        extra = f", {json.dumps(flavour)}" if flavour else ""
        return choose(f"c.aptRoutes({json.dumps(site)}, {json.dumps(PAGE_URL)}, {json.dumps(search)}{extra})")

    def test_routes_the_copys_host_to_the_copy_alone(self):
        self.assertEqual(self.routes(), {"deb.debian.org": "https://vtium.github.io/vtium-demo/apt"})

    def test_the_gpu_root_routes_to_the_copy_too(self):
        gpu_only = dict({k: v for k, v in SITE.items() if k != "debian"}, gpu=GPU)
        self.assertEqual(self.routes(gpu_only, flavour="gpu"),
                         {"deb.debian.org": "https://vtium.github.io/vtium-demo/apt"})
        self.assertIsNone(self.routes(gpu_only, "?net=0", "gpu"))
        # The CPU image has no apt, so no network.
        self.assertIsNone(self.routes(dict(SITE, gpu=GPU), flavour="cpu"))

    def test_routes_to_a_changed_address(self):
        self.assertEqual(self.routes(dict(SITE, largeFiles=R2)), {"deb.debian.org": R2 + "apt"})

    def test_no_network_without_the_copy_or_with_net_0(self):
        self.assertIsNone(self.routes(search="?net=0"))
        debian = {k: v for k, v in SITE["debian"].items() if k != "apt"}
        self.assertIsNone(self.routes(dict(SITE, debian=debian)))
        self.assertIsNone(self.routes({k: v for k, v in SITE.items() if k != "debian"}))

    def test_a_workers_spec(self):
        spec = choose(f"c.netSpec(c.aptRoutes({json.dumps(SITE)}, {json.dumps(PAGE_URL)}, ''))")
        self.assertEqual(spec, {"kind": "net", "backend": {"kind": "wisp", "servers": ["none:"],
                                "routes": {"deb.debian.org": "https://vtium.github.io/vtium-demo/apt"}}})

    def test_an_unrouted_host_is_refused_at_once(self):
        # unkernel's Wisp backend opens each server with new WebSocket(url)
        # and counts one whose constructor throws as unavailable at once,
        # so a connection to a host the page does not route fails at once
        # and nothing leaves the browser. Node's WebSocket follows the same
        # standard as the browsers'.
        got = choose("(() => { try { new WebSocket(c.NO_PROXY); return 'opened'; } "
                     "catch (e) { return e.name; } })()")
        self.assertEqual(got, "SyntaxError")


class PageTest(unittest.TestCase):
    """What page.js passes unkernel, read from its text: the page itself
    runs only in a browser, which the headless run covers."""

    def setUp(self):
        with open(os.path.join(PAGE, "page.js"), encoding="utf-8") as f:
            self.page = f.read()

    def test_the_root_boots_as_unkernels_distro_with_no_initramfs_of_the_pages(self):
        self.assertIn("const root = largeFileUrl(site, files.root, location.href);", self.page)
        self.assertIn("boot = { distro: rootDisk ?? root", self.page)
        self.assertNotIn("initrd: url(files.image),\n", self.page)

    def test_the_root_boots_with_the_routes(self):
        self.assertIn("state.routes = aptRoutes(site, location.href, location.search, state.flavour);", self.page)
        self.assertIn("boot.net = plan.worker ? netSpec(state.routes) : sdk.fetchRoutes(undefined, state.routes);",
                      self.page)

    def test_the_gpu_root_gets_the_renderer_and_the_card_and_no_mesa_disk(self):
        self.assertIn("const gpu = files.gpu ? { gl: true, gpu: true } : {};", self.page)
        self.assertNotIn('kind: "http"', self.page)
        self.assertNotIn("files.disk", self.page)

    def test_the_lock_comes_before_the_boot(self):
        claim = self.page.index("await claimDisk(diskLock(files.dataDisk))")
        self.assertLess(claim, self.page.index("vm = await start(site, sdk, files, plan)"))
        self.assertIn("navigator.locks.request(name, { ifAvailable: true }", self.page)

    def test_the_guest_syncs_when_the_page_is_hidden(self):
        self.assertIn('document.visibilityState === "hidden") sync()', self.page)
        self.assertIn('window.addEventListener("pagehide", sync)', self.page)

    def test_the_page_has_the_line_that_says_where_the_changes_go(self):
        with open(os.path.join(PAGE, "index.html"), encoding="utf-8") as f:
            self.assertIn('<p id="disk" hidden></p>', f.read())


if __name__ == "__main__":
    unittest.main()
