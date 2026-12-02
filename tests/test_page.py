"""make test: the launch page's choices, page/choose.js, run under Node with
no browser.

    flavour    the page boots the GPU root where the browser gives a
               WebGL2 context, and the Debian root, the CPU choice,
               otherwise; ?gpu=0 boots the Debian root and ?gpu the GPU
               root whatever the browser gives; the CPU choice boots the
               Debian root with the routes to the copy of Debian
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
               and a site without the copy give no network, and a worker's spec names a Wisp server the
               browser refuses at once, so an unrouted host is refused
    layout     the page keeps every element page.js uses, sets its notes
               on the boot in one panel marked with an information symbol,
               and says how the demo works in sections that start closed;
               its CSS loads nothing from another site and has a dark
               color scheme
    page       the page passes the root as unkernel's distro and no
               initramfs of its own, from the large files' address, with
               the routes of the flavour it boots as a worker's spec or as
               fetch routes with no backend on the page's thread, holds the
               lock before it boots, and syncs the guest's disks when the
               page is hidden; the GPU root gets unkernel's GL renderer and
               virtio-gpu card and no disk of Mesa's

Node runs choose.js as a module; a machine without Node skips these tests.
"""

import html.parser
import json
import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "..", "page")
CHOOSE = os.path.join(PAGE, "choose.js")
NODE = shutil.which("node")

SITE = {
    "debian": {
        "image": {"file": "image/vtium-demo-debian-aarch64.erofs", "bytes": 78},
        "disk": {"name": "vtium-demo-0123456789abcdef"},
        "boot": {"login": 30, "welcome": 35, "measured": "2026-12-01", "vtium": "c" * 40},
        "download": {"bytes": 40},
        "apt": {"host": "deb.debian.org", "path": "apt", "packages": ["fonts-dejavu-mono"], "bytes": 5},
    },
    "largeFiles": "./",
}
PAGE_URL = "https://vtium.github.io/vtium-demo/?gpu=0"
R2 = "https://files.example/vtium-demo/"
GPU = {
    "image": {"file": "image/vtium-demo-gpu-aarch64.erofs", "bytes": 120},
    "disk": {"name": "vtium-demo-fedcba9876543210"},
    "boot": {"login": 50, "welcome": 55, "measured": "2026-12-02", "vtium": "d" * 40},
    "memoryMiB": 1024,
    "download": {"bytes": 70},
    "apt": {"host": "deb.debian.org", "path": "apt", "packages": ["fonts-dejavu-mono"], "bytes": 5},
}
SITE["gpu"] = GPU


def choose(expression):
    """The value of a JavaScript expression over choose.js's exports, which
    it reaches as c."""
    script = (f"const c = await import({json.dumps('file://' + os.path.abspath(CHOOSE))});\n"
              f"process.stdout.write(JSON.stringify({expression}));\n")
    done = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


@unittest.skipUnless(NODE, "the page's tests need Node")
class FlavourTest(unittest.TestCase):
    def flavour(self, search="", webgl2=True):
        return choose(f"c.chooseFlavour({json.dumps(search)}, {json.dumps(webgl2)})")

    def test_the_gpu_root_where_the_browser_has_webgl2(self):
        self.assertEqual(self.flavour(), {"flavour": "gpu", "why": "webgl2"})

    def test_the_cpu_choice_is_the_debian_root(self):
        self.assertEqual(self.flavour(webgl2=False), {"flavour": "debian", "why": "no-webgl2"})
        self.assertEqual(self.flavour("?gpu=0"), {"flavour": "debian", "why": "asked"})
        self.assertEqual(self.flavour("?net=0&gpu=0", webgl2=False), {"flavour": "debian", "why": "asked"})

    def test_gpu_asks_for_the_gpu_root_whatever_the_browser_gives(self):
        for search in ("?gpu", "?gpu=1", "?gpu=&cpus=2"):
            self.assertEqual(self.flavour(search, webgl2=False), {"flavour": "gpu", "why": "asked"}, search)

    def test_the_cpu_choice_boots_the_debian_root_with_the_routes(self):
        # What page.js passes unkernel for the root it chose: the root, its
        # data disk and the routes of the copy of Debian.
        for search, webgl2 in (("", False), ("?gpu=0", True)):
            got = choose(f"(() => {{ const f = c.chooseFlavour({json.dumps(search)}, {json.dumps(webgl2)}).flavour; "
                         f"const files = c.flavourFiles({json.dumps(SITE)}, f); "
                         f"return {{ root: files.root, gpu: files.gpu, disk: c.dataDiskSpec(files, true, true).name, "
                         f"routes: c.aptRoutes({json.dumps(SITE)}, {json.dumps(PAGE_URL)}, {json.dumps(search)}, f) }}; }})()")
            self.assertEqual(got, {"root": "image/vtium-demo-debian-aarch64.erofs", "gpu": False,
                                   "disk": "vtium-demo-0123456789abcdef",
                                   "routes": {"deb.debian.org": "https://vtium.github.io/vtium-demo/apt"}},
                             (search, webgl2))


@unittest.skipUnless(NODE, "the page's tests need Node")
class DiskTest(unittest.TestCase):
    def files(self, flavour="debian"):
        return choose(f"c.flavourFiles({json.dumps(SITE)}, {json.dumps(flavour)})")

    def spec(self, held, worker, flavour="debian"):
        return choose(f"c.dataDiskSpec(c.flavourFiles({json.dumps(SITE)}, {json.dumps(flavour)}), "
                      f"{json.dumps(held)}, {json.dumps(worker)})")

    def test_the_roots_files(self):
        self.assertEqual(self.files(), {
            "root": "image/vtium-demo-debian-aarch64.erofs", "rootBytes": 78, "gpu": False,
            "dataDisk": "vtium-demo-0123456789abcdef", "boot": SITE["debian"]["boot"], "memoryMiB": None,
            "download": 40})

    def test_in_a_worker_the_disk_lives_in_opfs(self):
        self.assertEqual(self.spec(True, True), {
            "kind": "data", "template": "bundled", "mode": "persistent", "backend": "opfs",
            "name": "vtium-demo-0123456789abcdef", "optional": True})

    def test_on_the_pages_thread_the_disk_lives_in_indexeddb(self):
        self.assertEqual(self.spec(True, False)["backend"], "idb")

    def test_a_tab_without_the_lock_gets_no_disk(self):
        self.assertIsNone(self.spec(False, True))
        self.assertIsNone(self.spec(False, False))

    def test_the_gpu_roots_files(self):
        self.assertEqual(self.files("gpu"), {
            "root": "image/vtium-demo-gpu-aarch64.erofs", "rootBytes": 120, "gpu": True,
            "dataDisk": "vtium-demo-fedcba9876543210", "boot": GPU["boot"], "memoryMiB": 1024,
            "download": 70})
        self.assertEqual(self.spec(True, True, "gpu")["name"], "vtium-demo-fedcba9876543210")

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
    def routes(self, site=SITE, search="", flavour="debian"):
        return choose(f"c.aptRoutes({json.dumps(site)}, {json.dumps(PAGE_URL)}, {json.dumps(search)}, "
                      f"{json.dumps(flavour)})")

    def test_routes_the_copys_host_to_the_copy_alone(self):
        self.assertEqual(self.routes(), {"deb.debian.org": "https://vtium.github.io/vtium-demo/apt"})

    def test_the_gpu_root_routes_to_the_copy_too(self):
        self.assertEqual(self.routes(flavour="gpu"), {"deb.debian.org": "https://vtium.github.io/vtium-demo/apt"})
        self.assertIsNone(self.routes(search="?net=0", flavour="gpu"))

    def test_routes_to_a_changed_address(self):
        self.assertEqual(self.routes(dict(SITE, largeFiles=R2)), {"deb.debian.org": R2 + "apt"})

    def test_no_network_without_the_copy_or_with_net_0(self):
        self.assertIsNone(self.routes(search="?net=0"))
        debian = {k: v for k, v in SITE["debian"].items() if k != "apt"}
        self.assertIsNone(self.routes(dict(SITE, debian=debian)))

    def test_a_workers_spec(self):
        spec = choose(f"c.netSpec(c.aptRoutes({json.dumps(SITE)}, {json.dumps(PAGE_URL)}, '', 'debian'))")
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


class Element:
    def __init__(self, tag, attrs, parent):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.children = []
        self.text = []

    def all_text(self):
        """The element's text, its children's included, with spaces
        joined."""
        parts = list(self.text)
        for child in self.children:
            parts.append(child.all_text())
        return " ".join(" ".join(parts).split())

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def ancestors(self):
        e = self.parent
        while e is not None:
            yield e
            e = e.parent


class Tree(html.parser.HTMLParser):
    """index.html as a tree of Elements."""

    VOID = {"meta", "link", "br", "img", "input", "hr"}

    def __init__(self, text):
        super().__init__()
        self.root = Element("#root", [], None)
        self.at = self.root
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        e = Element(tag, attrs, self.at)
        self.at.children.append(e)
        if tag not in self.VOID:
            self.at = e

    def handle_startendtag(self, tag, attrs):
        self.at.children.append(Element(tag, attrs, self.at))

    def handle_endtag(self, tag):
        e = self.at
        while e is not self.root and e.tag != tag:
            e = e.parent
        if e is not self.root:
            self.at = e.parent

    def handle_data(self, data):
        self.at.text.append(data)

    def by_id(self, ident):
        return next((e for e in self.root.walk() if e.attrs.get("id") == ident), None)


class LayoutTest(unittest.TestCase):
    """The launch page's markup and CSS, read from their text."""

    def setUp(self):
        with open(os.path.join(PAGE, "index.html"), encoding="utf-8") as f:
            self.html = f.read()
        self.tree = Tree(self.html)
        with open(os.path.join(PAGE, "page.css"), encoding="utf-8") as f:
            self.css = f.read()

    def test_every_element_the_scripts_use_is_there(self):
        with open(os.path.join(PAGE, "page.js"), encoding="utf-8") as f:
            used = set(re.findall(r'\$\("([\w-]+)"\)', f.read()))
        used |= set(re.findall(r'getElementById\("([\w-]+)"\)', self.html))
        self.assertGreaterEqual(used, {"boot", "cpus", "disk", "display", "flavour", "hint", "log", "log-box",
                                       "problems", "screen", "size", "start", "status", "unsupported", "versions"})
        for ident in sorted(used):
            self.assertIsNotNone(self.tree.by_id(ident), ident)

    def test_the_notes_on_the_boot_sit_in_one_panel_with_an_information_symbol(self):
        panel = self.tree.by_id("info")
        self.assertIsNotNone(panel, "the page has no element with the id info")
        self.assertIn("info", panel.attrs.get("class", "").split())
        self.assertTrue(panel.attrs.get("aria-label"))
        icons = [e for e in panel.walk() if "info-icon" in e.attrs.get("class", "").split()]
        self.assertEqual(len(icons), 1)
        self.assertEqual(icons[0].attrs.get("aria-hidden"), "true")
        for ident in ("cpus", "size", "disk"):
            self.assertIn(panel, list(self.tree.by_id(ident).ancestors()), ident)
        # The panel hides with the start section in a browser that cannot run
        # the demo.
        self.assertIn(self.tree.by_id("start"), list(panel.ancestors()))
        self.assertRegex(self.css, r"\.info\s*\{[^}]*border-radius")

    def test_how_the_demo_works_opens_on_a_click(self):
        details = [e for e in self.tree.root.walk() if e.tag == "details"]
        how = [d for d in details
               if any(c.tag == "summary" and c.all_text() == "How does this demo work?" for c in d.children)]
        self.assertEqual(len(how), 1, "no closed section headed How does this demo work?")
        self.assertNotIn("open", how[0].attrs)
        text = " ".join(d.all_text() for d in details if d.attrs.get("id") != "log-box")
        for words in ("Linux kernel", "WebAssembly", "Debian 13", "every pixel", "like a video", "unkernel",
                      "real hardware", "vtium-review", "52 MB", "94 MB"):
            self.assertIn(words, text)
        for d in details:
            self.assertNotIn("open", d.attrs, d.attrs.get("id"))

    def test_the_css_loads_nothing_and_has_a_dark_scheme(self):
        self.assertNotIn("@import", self.css)
        self.assertNotRegex(self.css, r"url\(")
        self.assertIn("@media (prefers-color-scheme: dark)", self.css)
        self.assertNotRegex(self.html, r'(?:href|src)="(?:https?:)?//[^"]*\.(?:css|js|woff2?)"')


class PageTest(unittest.TestCase):
    """What page.js passes unkernel, read from its text: the page itself
    runs only in a browser, which the headless run covers."""

    def setUp(self):
        with open(os.path.join(PAGE, "page.js"), encoding="utf-8") as f:
            self.page = f.read()

    def test_the_root_boots_as_unkernels_distro_with_no_initramfs_of_the_pages(self):
        self.assertIn("const root = largeFileUrl(site, files.root, location.href);", self.page)
        self.assertIn("const boot = { distro: rootDisk ?? root", self.page)
        self.assertNotIn("initrd", self.page)
        self.assertNotIn("files.image", self.page)

    def test_the_page_chooses_by_webgl2_and_links_the_other_root(self):
        self.assertIn("const choice = chooseFlavour(location.search, hasWebGL2());", self.page)
        self.assertIn('{ gpu: "0" }', self.page)
        self.assertNotIn("?cpu", self.page)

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
