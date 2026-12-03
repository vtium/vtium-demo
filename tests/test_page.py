"""make test: the launch page's choices, page/choose.js, and its mouse,
page/pointer.js, run under Node with no browser.

    flavour    the page boots the GPU root where the browser gives a
               WebGL2 context, and the Debian root, the CPU choice,
               otherwise; ?gpu=0 boots the Debian root and ?gpu the GPU
               root whatever the browser gives; the CPU choice boots the
               Debian root with the routes to the copy of Debian
    cpus       the page boots 4 CPUs in a worker on every device, with
               fewer only where the device has fewer threads, and one where
               the page is not cross-origin isolated, the site has no SMP
               kernel, the SDK names a blocker or the device has a single
               thread; ?cpus=N and ?worker=0 still choose; the info panel
               says how many CPUs the demo has, and when it has fewer than
               the page asks for, why, also after a fallback and after the
               boot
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
               virtio-gpu card and no disk of Mesa's, and forwards the
               mouse on the canvas with the SDK's button codes
    vm         where site.json names the virtual machine's files, the page
               offers them in one paragraph, with a link to the OVA and to
               the QEMU zip and the size of each, and a section that starts
               closed, "Should I trust this VM?", which names the pinned
               inputs from site.json, the commands that build the files
               again and their SHA-256, and gh attestation verify for each
               file; with no vm in site.json the page offers nothing, and
               the section stays hidden
    pointer    the mouse on the canvas reaches the guest's tablet: its
               position as a fraction of the canvas, the left, middle and
               right buttons, a second button pressed during a drag, the
               release of each held button when the pointer is cancelled or
               the canvas loses focus, and the wheel in whole clicks, a
               notch a click, with a touchpad's small turns added up; while
               the guest has the tablet open, the canvas keeps the wheel,
               the context menu and a press from the browser, except the
               wheel with Ctrl, and while it is closed, the browser keeps
               them

Node runs choose.js, vm.js and pointer.js as modules; a machine without Node skips
these tests.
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
VM_JS = os.path.join(PAGE, "vm.js")
POINTER = os.path.join(PAGE, "pointer.js")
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


# A device the page can boot several CPUs on: 8 threads, cross-origin
# isolated, with the SMP kernel.
DEVICE = {"threads": 8, "isolated": True, "smpBlocker": None, "smpKernel": True}


@unittest.skipUnless(NODE, "the page's tests need Node")
class CpusTest(unittest.TestCase):
    def plan(self, search="", **env):
        return choose(f"c.chooseCpus({json.dumps({**DEVICE, **env})}, {json.dumps(search)})")

    def said(self, search="", running=None, fell_back=None, **env):
        """What the info panel says of the CPUs, before the boot or, with
        running, after it, and after a fallback when fell_back is a
        failure."""
        plan = f"c.chooseCpus({json.dumps({**DEVICE, **env})}, {json.dumps(search)})"
        if fell_back:
            plan = f"c.fallBack({plan}, {json.dumps(fell_back)})"
        return " ".join(choose(f"c.cpuSentences({plan}, {json.dumps(running)})"))

    def test_four_cpus_in_a_worker_by_default(self):
        plan = self.plan()
        self.assertEqual((plan["cpus"], plan["asked"], plan["worker"], plan["smpWhy"]), (4, 4, True, None))
        self.assertEqual(self.said(), "The demo boots on 4 CPUs. The kernel runs in a Web Worker.")

    def test_four_cpus_on_every_device_with_the_threads(self):
        # Firefox and phones too: the page reads no browser or device kind,
        # and a device with 4 threads boots on all 4.
        for threads in (4, 6, 32):
            self.assertEqual(self.plan(threads=threads, mobile=True, firefox=True)["cpus"], 4, threads)

    def test_the_devices_threads_cap_the_count_and_the_panel_says_so(self):
        for threads in (2, 3):
            plan = self.plan(threads=threads)
            self.assertEqual((plan["cpus"], plan["worker"]), (threads, True))
            self.assertEqual(self.said(threads=threads),
                             f"The demo boots on {threads} CPUs, not 4, because this device reports {threads} "
                             "CPU threads. The kernel runs in a Web Worker.")
        self.assertEqual(self.said(threads=1), "The demo boots on one CPU, not 4, because this device reports a "
                         "single CPU thread. The kernel runs in a Web Worker.")

    def test_a_page_that_is_not_isolated_boots_one_cpu_and_says_why(self):
        plan = self.plan(isolated=False, smpBlocker="shared memory needs a cross-origin isolated page")
        self.assertEqual((plan["cpus"], plan["worker"]), (1, False))
        self.assertEqual(self.said(isolated=False, smpBlocker="shared memory needs a cross-origin isolated page"),
                         "The demo boots on one CPU, not 4, because this page is not cross-origin isolated, which "
                         "several CPUs need. The kernel runs on the page's own thread.")

    def test_a_site_with_no_smp_kernel_boots_one_cpu_and_says_why(self):
        self.assertEqual(self.plan(smpKernel=False)["cpus"], 1)
        self.assertEqual(self.said(smpKernel=False), "The demo boots on one CPU, not 4, because this site carries "
                         "no kernel for several CPUs. The kernel runs in a Web Worker.")

    def test_the_sdks_blocker_gives_one_cpu(self):
        plan = self.plan(smpBlocker="this engine has no Atomics.waitAsync")
        self.assertEqual((plan["cpus"], plan["smpWhy"]), (1, "this engine has no Atomics.waitAsync"))

    def test_the_address_asks_for_a_count(self):
        self.assertEqual(self.plan("?cpus=2")["cpus"], 2)
        self.assertEqual(self.said("?cpus=2"), "The demo boots on 2 CPUs. The kernel runs in a Web Worker.")
        self.assertEqual(self.plan("?cpus=8", threads=32)["cpus"], 8)
        self.assertEqual(self.said("?cpus=8", threads=6), "The demo boots on 6 CPUs, not 8, because this device "
                         "reports 6 CPU threads. The kernel runs in a Web Worker.")
        plan = self.plan("?cpus=1")
        self.assertEqual((plan["cpus"], plan["worker"], plan["smpWhy"]), (1, True, None))
        # Several CPUs take the worker even where ?worker=0 asks for the
        # page's thread.
        self.assertEqual((lambda p: (p["cpus"], p["worker"]))(self.plan("?worker=0&cpus=4")), (4, True))

    def test_the_pages_thread_on_one_cpu_for_worker_0(self):
        plan = self.plan("?worker=0")
        self.assertEqual((plan["cpus"], plan["worker"], plan["smpWhy"], plan["suggested"]), (1, False, None, 4))
        self.assertEqual(self.said("?worker=0"), "The demo boots on one CPU. The kernel runs on the page's own thread.")

    def test_after_the_boot_the_panel_says_what_the_kernel_got(self):
        self.assertEqual(self.said(running={"cpus": 4, "transport": "shared"}), "The demo runs on 4 CPUs. The kernel "
                         "runs in a Web Worker, with input and frames through shared memory.")
        self.assertEqual(self.said(running={"cpus": 2, "transport": "shared"}), "The demo runs on 2 CPUs, not 4, "
                         "because the other CPUs' threads did not start. The kernel runs in a Web Worker, with input "
                         "and frames through shared memory.")

    def test_a_fallback_says_why(self):
        self.assertEqual(self.said(fell_back={"why": "the SMP kernel did not load", "workerStart": False}),
                         "The demo boots on one CPU, not 4, because its first try failed: the SMP kernel did not "
                         "load. The kernel runs in a Web Worker.")
        self.assertEqual(self.said("?cpus=1", fell_back={"why": "no worker", "workerStart": True}),
                         "The demo boots on one CPU. The kernel runs on the page's own thread, because its first "
                         "try in a Web Worker failed: no worker.")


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


# The canvas that pointer.js gets in PointerTest: 512x456 CSS pixels at
# (10, 20) on the page, the 1024x912 display at half size.
CANVAS = {"left": 10, "top": 20, "width": 512, "height": 456}
# The pinned SDK's domButtonToLinux (unkernel 0.3.0-261130-3ef745b): the
# left, middle and right buttons as BTN_LEFT, BTN_MIDDLE and BTN_RIGHT.
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 272, 273, 274


def pointer(events, tablet_open=True):
    """Runs pointer.js's forwardPointer on a canvas of CANVAS with an evdev
    that records each call, fires events at the canvas, each [type,
    fields], and gives what the evdev was called with, each [name, args...],
    and, for each event, whether the page took it from the browser
    (preventDefault)."""
    script = f"""
const p = await import({json.dumps('file://' + os.path.abspath(POINTER))});
const calls = [];
const rect = {json.dumps(CANVAS)};
const canvas = new EventTarget();
canvas.getBoundingClientRect = () => rect;
canvas.setPointerCapture = (id) => calls.push(["capture", id]);
const evdev = {{
  tabletOpen: {json.dumps(tablet_open)},
  moveTo: (x, y) => calls.push(["moveTo", x, y]),
  tabletButton: (code, down) => calls.push(["tabletButton", code, down]),
  tabletWheel: (clicks) => calls.push(["tabletWheel", clicks]),
}};
const toLinux = (b) => (b === 0 ? {BTN_LEFT} : b === 1 ? {BTN_MIDDLE} : b === 2 ? {BTN_RIGHT} : undefined);
p.forwardPointer(canvas, () => evdev, toLinux);
const taken = [];
for (const [type, fields] of {json.dumps(events)}) {{
  const e = new Event(type, {{ cancelable: true }});
  Object.assign(e, {{ pointerId: 1, clientX: 0, clientY: 0, button: -1, buttons: 0, ctrlKey: false,
                      deltaMode: 0, deltaY: 0 }}, fields);
  canvas.dispatchEvent(e);
  taken.push(e.defaultPrevented);
}}
process.stdout.write(JSON.stringify({{ calls, taken }}));
"""
    done = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    out = json.loads(done.stdout)
    return out["calls"], out["taken"]


def at(x, y):
    """A pointer event's position on the page for (x, y) as fractions of
    the canvas."""
    return {"clientX": CANVAS["left"] + x * CANVAS["width"], "clientY": CANVAS["top"] + y * CANVAS["height"]}


def press(button, buttons, x=0.5, y=0.5, kind="pointerdown"):
    return [kind, dict(at(x, y), button=button, buttons=buttons)]


def buttons_of(calls):
    return [c[1:] for c in calls if c[0] == "tabletButton"]


def wheel_of(calls):
    return [c[1] for c in calls if c[0] == "tabletWheel"]


@unittest.skipUnless(NODE, "the page's tests need Node")
class PointerTest(unittest.TestCase):
    def test_a_move_lands_on_the_canvas_as_a_fraction(self):
        calls, _ = pointer([["pointermove", at(0.5, 0.25)], ["pointermove", at(0, 1)]])
        self.assertEqual(calls, [["moveTo", 0.5, 0.25], ["moveTo", 0, 1]])

    def test_the_left_button_goes_down_and_up_where_the_pointer_is(self):
        calls, _ = pointer([press(0, 1, 0.25, 0.75), press(0, 0, 0.75, 0.25, "pointerup")])
        self.assertEqual(calls, [["moveTo", 0.25, 0.75], ["capture", 1], ["tabletButton", BTN_LEFT, True],
                                 ["moveTo", 0.75, 0.25], ["tabletButton", BTN_LEFT, False]])

    def test_the_middle_and_right_buttons(self):
        calls, _ = pointer([press(1, 4), press(1, 0, kind="pointerup"), press(2, 2), press(2, 0, kind="pointerup")])
        self.assertEqual(buttons_of(calls), [[BTN_MIDDLE, True], [BTN_MIDDLE, False],
                                             [BTN_RIGHT, True], [BTN_RIGHT, False]])

    def test_a_second_button_during_a_drag(self):
        # The browser sends the right button's press and release during a
        # drag with the left as pointermoves that name the button.
        calls, _ = pointer([press(0, 1), ["pointermove", dict(at(0.6, 0.5), buttons=1)],
                            press(2, 3, kind="pointermove"), press(2, 1, kind="pointermove"),
                            press(0, 0, kind="pointerup")])
        self.assertEqual(buttons_of(calls), [[BTN_LEFT, True], [BTN_RIGHT, True], [BTN_RIGHT, False],
                                             [BTN_LEFT, False]])

    def test_a_button_held_outside_the_canvas_is_no_press(self):
        calls, _ = pointer([["pointermove", dict(at(0.5, 0.5), buttons=1)], press(4, 16)])
        self.assertEqual(buttons_of(calls), [])

    def test_a_cancelled_pointer_or_a_lost_focus_releases_the_held_buttons(self):
        for end in ("pointercancel", "lostpointercapture", "blur"):
            calls, _ = pointer([press(0, 1), press(2, 3, kind="pointermove"), [end, {}], press(0, 0, kind="pointerup")])
            self.assertEqual(sorted(buttons_of(calls)[2:]), [[BTN_LEFT, False], [BTN_RIGHT, False]], end)
            self.assertEqual(len(buttons_of(calls)), 4, end)

    def test_the_wheel_a_click_a_notch(self):
        # Up, then down, in Chrome's pixels and in Firefox's lines.
        calls, taken = pointer([["wheel", {"deltaY": -100}], ["wheel", {"deltaY": 100}],
                                ["wheel", {"deltaMode": 1, "deltaY": -3}], ["wheel", {"deltaMode": 1, "deltaY": 6}]])
        self.assertEqual(wheel_of(calls), [1, -1, 1, -2])
        self.assertEqual(taken, [True] * 4)

    def test_a_touchpads_small_turns_add_up(self):
        calls, _ = pointer([["wheel", {"deltaY": 30}]] * 4 + [["wheel", {"deltaY": -40}], ["wheel", {"deltaY": -60}]])
        # 120 pixels down make one click; turning back starts afresh, and
        # 100 pixels up make one.
        self.assertEqual(wheel_of(calls), [-1, 1])

    def test_the_wheel_moves_the_pointer_first(self):
        calls, _ = pointer([["wheel", dict(at(0.25, 0.5), deltaY=-100)]])
        self.assertEqual(calls, [["moveTo", 0.25, 0.5], ["tabletWheel", 1]])

    def test_while_the_tablet_is_open_the_canvas_keeps_the_mouse_from_the_browser(self):
        _, taken = pointer([["wheel", {"deltaY": 100}], ["contextmenu", {"button": 2}], ["mousedown", {"button": 0}],
                            ["mousedown", {"button": 1}], ["wheel", {"deltaY": 100, "ctrlKey": True}]])
        self.assertEqual(taken, [True, True, True, True, False])

    def test_while_the_tablet_is_closed_the_browser_keeps_the_mouse(self):
        calls, taken = pointer([["wheel", {"deltaY": 100}], ["contextmenu", {"button": 2}],
                                ["mousedown", {"button": 0}]], tablet_open=False)
        self.assertEqual(taken, [False, False, False])
        self.assertEqual(wheel_of(calls), [])


# site.json's vm for a release, as build/pages.py writes it.
RELEASES = "https://github.com/vtium/vtium-demo/releases"
VM = {
    "release": "v0.1.0-alpha.14",
    "page": f"{RELEASES}/tag/v0.1.0-alpha.14",
    "repository": "vtium/vtium-demo",
    "ova": {"name": "vtium-demo-vm-x86_64.ova", "url": f"{RELEASES}/download/v0.1.0-alpha.14/vtium-demo-vm-x86_64.ova",
            "bytes": 201226240, "sha256": "f" * 64},
    "qemu": {"name": "vtium-demo-vm-x86_64-qemu.zip",
             "url": f"{RELEASES}/download/v0.1.0-alpha.14/vtium-demo-vm-x86_64-qemu.zip",
             "bytes": 210096523, "sha256": "b" * 64},
    "sums": {"name": "SHA256SUMS-vm", "url": f"{RELEASES}/download/v0.1.0-alpha.14/SHA256SUMS-vm"},
    "inputs": {
        "base": {"name": "debian-trixie-slim:amd64", "version": "13.7-20261116", "sha256": "2" * 64,
                 "url": "https://example.org/rootfs.tar.gz", "source": "https://example.org/trixie/slim"},
        "snapshot": "https://snapshot.debian.org/archive/debian/20261116T000000Z",
        "vtium": {"commit": "a" * 40, "source": "https://github.com/vtium/vtium/tree/" + "a" * 40},
        "demo": {"commit": "d" * 40, "source": "https://github.com/vtium/vtium-demo/tree/" + "d" * 40},
    },
}


def render_vm(site):
    """vm.js's renderVm() of site, with a document that records the
    elements: {offer, proof} as trees of {tag, attrs, children} and texts,
    or None."""
    script = (f"const v = await import({json.dumps('file://' + os.path.abspath(VM_JS))});\n"
              "const node = (tag) => ({ tag, attrs: {}, children: [], setAttribute(k, x) { this.attrs[k] = x; },"
              " append(c) { this.children.push(c); } });\n"
              "const doc = { createElement: node, createTextNode: (text) => ({ text }) };\n"
              "const plain = (n) => n.text !== undefined ? n.text"
              " : { tag: n.tag, attrs: n.attrs, children: n.children.map(plain) };\n"
              f"const got = v.renderVm(doc, {json.dumps(site)});\n"
              "process.stdout.write(JSON.stringify(got && { offer: plain(got.offer), proof: got.proof.map(plain) }));\n")
    done = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def text_of(node):
    if isinstance(node, str):
        return node
    return "".join(text_of(c) for c in node["children"])


def nodes(node, tag):
    if isinstance(node, str):
        return []
    found = [node] if node["tag"] == tag else []
    for c in node["children"]:
        found += nodes(c, tag)
    return found


@unittest.skipUnless(NODE, "the page's tests need Node")
class VmTest(unittest.TestCase):
    def site(self, vm=VM, tag="v0.1.0-alpha.14"):
        return {**SITE, "vtium": {"tag": tag, "commit": "a" * 40}, **({"vm": vm} if vm else {})}

    def test_the_offer_links_each_file_with_its_size(self):
        got = render_vm(self.site())
        offer = got["offer"]
        self.assertEqual(offer["tag"], "p")
        links = [(a["attrs"]["href"], text_of(a)) for a in nodes(offer, "a")]
        self.assertEqual(links, [(VM["ova"]["url"], "OVA for VirtualBox and VMware"),
                                 (VM["qemu"]["url"], "zip for QEMU")])
        text = text_of(offer)
        self.assertIn("(201 MB)", text)
        self.assertIn("(210 MB)", text)
        for words in ("offline", "virtual machine", "far faster", "typical Linux distribution",
                      "install other packages and applications"):
            self.assertIn(words, text)

    def test_the_trust_section_names_the_pinned_inputs(self):
        proof = {"tag": "div", "attrs": {}, "children": render_vm(self.site())["proof"]}
        text = text_of(proof)
        for words in ("13.7-20261116", "2" * 64, "debian:trixie-slim", "snapshot of 2026-11-16",
                      "vtium v0.1.0-alpha.14", "commit " + "d" * 12, "vtium's commit " + "a" * 12):
            self.assertIn(words, text)
        hrefs = [a["attrs"]["href"] for a in nodes(proof, "a")]
        for href in (VM["inputs"]["base"]["source"], VM["inputs"]["snapshot"], VM["inputs"]["vtium"]["source"],
                     VM["inputs"]["demo"]["source"], VM["sums"]["url"], VM["page"]):
            self.assertIn(href, hrefs)

    def test_the_trust_section_rebuilds_a_release_from_its_tag(self):
        proof = {"tag": "div", "attrs": {}, "children": render_vm(self.site())["proof"]}
        pres = [text_of(p) for p in nodes(proof, "pre")]
        self.assertEqual(pres[0].splitlines(), [
            "git clone https://github.com/vtium/vtium-demo.git",
            "cd vtium-demo",
            "git checkout " + "d" * 40,
            "make vm TAG=v0.1.0-alpha.14 OUT=out",
            "make vm-files OUT=out",
            "sha256sum out/vtium-demo-vm-x86_64.ova out/vtium-demo-vm-x86_64-qemu.zip",
        ])
        self.assertIn("f" * 64, text_of(proof))
        self.assertIn("b" * 64, text_of(proof))
        self.assertEqual(pres[1].splitlines(), [
            "gh attestation verify vtium-demo-vm-x86_64.ova -R vtium/vtium-demo",
            "gh attestation verify vtium-demo-vm-x86_64-qemu.zip -R vtium/vtium-demo",
        ])

    def test_the_preview_rebuilds_from_the_commit(self):
        preview = json.loads(json.dumps(VM).replace("v0.1.0-alpha.14", "preview"))
        proof = {"tag": "div", "attrs": {}, "children":
                 render_vm(self.site(preview, tag="v0.1.0-alpha.13-322-g9318fef4b"))["proof"]}
        commands = text_of(nodes(proof, "pre")[0]).splitlines()
        self.assertIn(f"make vm COMMIT={'a' * 40} OUT=out", commands)
        self.assertIn(f"{RELEASES}/tag/preview", [a["attrs"]["href"] for a in nodes(proof, "a")])

    def test_no_vm_no_offer(self):
        self.assertIsNone(render_vm(self.site(vm=None)))
        self.assertIsNone(render_vm({**SITE, "vm": {"release": "preview"}}))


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

    def test_the_vm_section_is_hidden_until_site_json_names_the_files(self):
        vm = self.tree.by_id("vm")
        self.assertIsNotNone(vm)
        self.assertIn("hidden", vm.attrs)
        # It stays outside the start section, so a browser that cannot run
        # the demo still gets the offer.
        self.assertNotIn(self.tree.by_id("start"), list(vm.ancestors()))
        self.assertIn(self.tree.by_id("vm-offer"), list(vm.walk()))
        trust = self.tree.by_id("vm-trust")
        self.assertEqual(trust.tag, "details")
        self.assertIn(vm, list(trust.ancestors()))
        self.assertNotIn("open", trust.attrs)
        [summary] = [c for c in trust.children if c.tag == "summary"]
        self.assertEqual(summary.all_text(), "Should I trust this VM?")
        self.assertIn(self.tree.by_id("vm-proof"), list(trust.walk()))
        self.assertRegex(self.css, r"\.vm\[hidden\]\s*\{\s*display:\s*none")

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

    def test_the_page_forwards_the_mouse_with_the_sdks_button_codes(self):
        self.assertIn('import { forwardPointer } from "./pointer.js";', self.page)
        self.assertIn("forwardPointer(canvas, () => vm.evdev, sdk.domButtonToLinux);", self.page)
        # A click on the canvas still gives it the keyboard.
        self.assertIn('canvas.addEventListener("pointerdown", () => canvas.focus());', self.page)

    def test_the_info_panel_says_what_choose_js_says_of_the_cpus(self):
        self.assertIn('p.replaceChildren(cpuSentences(plan, running).join(" "), " ");', self.page)
        # The page tells chooseCpus() the device's threads, and not the
        # browser or the kind of device.
        env = re.search(r"chooseCpus\(\{(.*?)\}, location\.search\)", self.page, re.S).group(1)
        self.assertEqual(re.findall(r"^\s*(\w+):", env, re.M), ["threads", "isolated", "smpBlocker", "smpKernel"])

    def test_the_page_offers_the_vm_from_site_json_before_its_browser_check(self):
        self.assertIn('import { renderVm } from "./vm.js";', self.page)
        self.assertIn("const vm = renderVm(document, site);", self.page)
        self.assertIn('$("vm").hidden = false;', self.page)
        self.assertLess(self.page.index("showVm(site);"), self.page.index("await sdk.checkSupport()"))

    def test_the_page_has_the_line_that_says_where_the_changes_go(self):
        with open(os.path.join(PAGE, "index.html"), encoding="utf-8") as f:
            self.assertIn('<p id="disk" hidden></p>', f.read())


if __name__ == "__main__":
    unittest.main()
