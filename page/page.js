// The launch page. It reads site.json, checks that the browser can run
// unkernel, chooses the image to boot (choose.js), shows how much a first
// visit downloads, and on a click boots the image on unkernel and draws
// vtium's screen on the canvas.
//
// The Debian root, which the page boots by default, and the GPU root,
// which it boots for ?gpu, are no initramfs:
// unkernel's base initramfs, which the kernel carries, mounts it read-only
// as the lower layer of an overlay root, and unkernel reads it over HTTP
// Range requests as the guest reads it. The overlay's upper layer lives on
// a data disk in the browser's own storage, named for the root, so the
// visitor's changes stay across visits and each new root starts afresh.
// One tab holds the disk at a time, by a Web Lock; a second tab boots
// without it and says so. The page asks the guest to write its changes out
// when the page is hidden.
//
// The guest's network has one host, deb.debian.org, which unkernel's fetch
// routes answer from the site's copy of Debian (choose.js aptRoutes()), so
// apt in the guest installs the review's packages from the site. Any other
// host fails at once. The roots and the copy come from site.json's
// largeFiles, the site itself unless they moved (choose.js largeFileUrl()).
//
// The CPU image and the Debian root draw with vtium's CPU path on
// unkernel's framebuffer. The GPU root draws with vtium's GPU path:
// unkernel gives the guest a virtio-gpu card whose 3D commands its GL
// renderer runs on a WebGL2 context of the page, and Mesa's virgl driver in
// the root drives the card. The root's Mesa is read by range like the rest
// of the root, as vtium opens it.
//
// The page boots as unkernel.dev boots (choose.js chooseCpus()): where the
// page is cross-origin isolated, the kernel runs in a Web Worker, with
// input and frames through shared memory, and the SMP kernel on several
// CPUs, each on a thread of its own; elsewhere the kernel for one CPU on
// the page's own thread. A server that sends no COOP and COEP headers,
// such as GitHub Pages, gets them from the page's service worker
// (coi-sw.js), which the page registers and which reloads the page once
// when it first takes control. window.vtiumDemo holds the page's state,
// for whoever checks that the page boots.

import {
  aptRoutes, chooseCpus, chooseFlavour, dataDiskSpec, diskLock, fallBack, flavourFiles, largeFileUrl, netSpec,
} from "./choose.js";

const $ = (id) => document.getElementById(id);

// The display the guest gets, the framebuffer and the virtio-gpu card's.
// vtium draws on it with its CPU or GPU path. It is 1024 pixels wide, so
// the page shows it at 1:1, and 912 tall, so the welcome's 48 rows of
// 19-pixel cells (Noto Sans Mono at 14 points) fit. unkernel falls back
// to 640x480 past about 4 MiB of framebuffer, and 1024x912 is 3.7 MB.
const DISPLAY = { width: 1024, height: 912, dpi: 96 };
// How much of the console the page keeps.
const LOG_CHARS = 64 * 1024;
// How long a worker may take to report back before the page counts it as
// one that did not start, as unkernel.dev's page does.
const WORKER_WATCHDOG_MS = 20000;
// sessionStorage: the page reloaded once for its service worker to take
// control, so a page still not isolated after it does not reload again.
const COI_RELOAD_KEY = "vtium-demo-coi-reload";

const state = {
  phase: "loading",
  problems: [],
  bootStarted: null,
  firstFrameMs: null,
  mode: null,
  exit: null,
  flavour: null,
  why: null,
  // Which of unkernel's outputs the page draws: "gpu" (the virtio-gpu
  // card's scanout) or "display" (the framebuffer); null before a frame.
  drawn: null,
  // Whether the page is cross-origin isolated, and how: "headers" (the
  // server sent them), "service-worker", or null.
  isolated: null,
  // The plan the page boots with (choose.js chooseCpus()), the CPUs the
  // kernel got (its stats()), and how input and frames travel in a worker.
  plan: null,
  cpus: null,
  transport: null,
  // Why the page fell back from its first plan, or null.
  fellBack: null,
  memoryMiB: null,
  // The root's data disk: { name, held (this tab has its lock),
  // backend, skipped (why unkernel booted without it, or null) }, or null.
  disk: null,
  // The hosts the guest's network routes, host -> base URL, or null for no
  // network.
  routes: null,
  // What the root's boot has read: { root, block }. root is the
  // bytes unkernel fetched of the root, which it counts where the kernel
  // runs on the page's thread (null in a worker); block is the bytes the
  // guest read from its disks.
  read: null,
};
window.vtiumDemo = state;
// The root as the page opened it on its own thread, whose counters
// say what unkernel fetched of it, or null.
let rootDisk = null;

const megabytes = (bytes) => `${Math.round(bytes / 1e6)} MB`;

function setStatus(text) {
  $("status").textContent = text;
}

function log(text) {
  const pre = $("log");
  pre.textContent = (pre.textContent + text).slice(-LOG_CHARS);
}

// The browser cannot run the demo: the message names the browsers that
// work, with what unkernel's check found missing.
function unsupported(problems) {
  state.phase = "unsupported";
  state.problems = problems;
  const list = $("problems");
  list.replaceChildren(...problems.map((p) => {
    const li = document.createElement("li");
    li.textContent = p;
    return li;
  }));
  $("unsupported").hidden = false;
  $("start").hidden = true;
}

function fail(message) {
  state.phase = "failed";
  state.problems.push(message);
  setStatus(message);
  $("log-box").open = true;
}

// Makes the page cross-origin isolated where the server sends no COOP and
// COEP headers: registers the service worker that adds them, and reloads
// once when it first takes control. True when the page reloads. A page in
// a frame never reloads for it: only the top page's own headers can make a
// frame isolated, and a frame whose top page is not isolated stays as it
// is, on one CPU on its own thread.
async function isolate() {
  let reloaded = false;
  try {
    reloaded = sessionStorage.getItem(COI_RELOAD_KEY) !== null;
    sessionStorage.removeItem(COI_RELOAD_KEY);
  } catch {
    // No sessionStorage: no guard against a reload loop, so no reload.
    return false;
  }
  if (window.crossOriginIsolated) {
    state.isolated = navigator.serviceWorker?.controller ? "service-worker" : "headers";
    return false;
  }
  if (reloaded || window.top !== window || !window.isSecureContext || !("serviceWorker" in navigator)) return false;
  try {
    await navigator.serviceWorker.register("coi-sw.js");
    await navigator.serviceWorker.ready;
    sessionStorage.setItem(COI_RELOAD_KEY, "1");
  } catch (err) {
    log(`The page's service worker did not start: ${err.message}\n`);
    return false;
  }
  location.reload();
  return true;
}

async function main() {
  if (await isolate()) return;
  let site;
  try {
    const r = await fetch("site.json", { cache: "no-cache" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    site = await r.json();
  } catch (err) {
    fail(`The page could not read site.json: ${err.message}`);
    return;
  }
  state.site = site;
  const choice = chooseFlavour(site, location.search, hasWebGL2());
  state.flavour = choice.flavour;
  state.why = choice.why;
  const files = flavourFiles(site, choice.flavour);
  describe(site, choice, files);
  const vtium = site.vtium.tag ? `vtium ${site.vtium.tag}` : `vtium at ${site.vtium.commit.slice(0, 12)}`;
  $("versions").textContent = `${vtium}, on unkernel ${site.unkernel.release}.`;

  let sdk;
  try {
    sdk = await import(`./${site.unkernel.sdk}`);
  } catch (err) {
    unsupported([`unkernel's page code did not load: ${err.message}`]);
    return;
  }
  const support = await sdk.checkSupport();
  if (!support.ok) {
    unsupported(support.problems);
    return;
  }
  const plan = chooseCpus({
    threads: navigator.hardwareConcurrency || 1,
    mobile: sdk.isMobile(),
    firefox: /Firefox\//.test(navigator.userAgent),
    isolated: typeof SharedArrayBuffer === "function" && window.crossOriginIsolated === true && typeof Worker === "function",
    smpBlocker: sdk.webCpuBlocker({ worker: true }) ?? null,
    smpKernel: Boolean(site.unkernel.kernelSmp),
  }, location.search);
  state.plan = plan;
  describeCpus(plan, null);
  // On several CPUs the page downloads the SMP kernel in place of the one
  // for one CPU.
  if (plan.cpus > 1) {
    files.download += site.unkernel.kernelSmpBytes - site.unkernel.kernelBytes;
    describeSize(files);
  }
  state.phase = "ready";
  const button = $("boot");
  button.disabled = false;
  button.addEventListener("click", () => boot(site, sdk, files, plan), { once: true });
}

// A link to this page with the query parameters of set changed, those set
// to null left out, and the rest kept.
function linkWith(text, set) {
  const query = new URLSearchParams(location.search);
  for (const [k, v] of Object.entries(set)) {
    if (v === null) query.delete(k);
    else query.set(k, v);
  }
  const a = document.createElement("a");
  a.href = `${location.pathname}?${query.toString().replace(/=(?=&|$)/g, "")}`;
  a.textContent = text;
  return a;
}

const cpusText = (n) => (n === 1 ? "one CPU" : `${n} CPUs`);

// Says how many CPUs the page boots, or booted, with and where the kernel
// runs, with links to compare: before the boot from the plan, after it
// (running set) from what the kernel got.
function describeCpus(plan, running) {
  const p = $("cpus");
  p.replaceChildren();
  const cpus = running ? running.cpus : plan.cpus;
  const where = plan.worker ? "with the kernel in a Web Worker" : "on the page's own thread";
  p.append(running ? `It runs on ${cpusText(cpus)}, ${where}` : `It boots on ${cpusText(cpus)}, ${where}`);
  if (running && running.cpus < plan.cpus) p.append(` (${plan.cpus} asked for; the other CPUs' threads did not start)`);
  if (plan.worker && running?.transport) p.append(`, input and frames through ${running.transport === "shared" ? "shared memory" : "messages"}`);
  p.append(". ");
  if (plan.fellBack) {
    p.append(`It fell back from the first try, because ${plan.fellBack}. `);
  } else if (plan.smpWhy) {
    p.append(`It boots on one CPU although ${plan.cpusAsked ? "the address asks" : "the page would ask"} for more, because ${plan.smpWhy}. `);
  } else if (!window.crossOriginIsolated && !plan.worker) {
    p.append("Several CPUs need a cross-origin isolated page, which this one is not. ");
  }
  if (running) return;
  if (plan.cpus > 1) {
    p.append(linkWith("Boot on one CPU", { cpus: "1" }), " or ",
      linkWith("on the page's thread", { worker: "0" }), " to compare.");
  } else if (plan.worker) {
    p.append(linkWith("Boot on the page's thread", { worker: "0" }), " to compare.");
  } else if (plan.suggested && window.crossOriginIsolated) {
    p.append(linkWith(`Boot on ${plan.suggested} CPUs in a worker`, { cpus: String(plan.suggested), worker: null }), " to compare.");
  }
}

// Whether the browser gives a WebGL2 context, which unkernel's GL renderer
// draws on.
function hasWebGL2() {
  try {
    return Boolean(document.createElement("canvas").getContext("webgl2"));
  } catch {
    return false;
  }
}

// Says which image the page boots, with a link that boots the other, and
// how much a first visit downloads.
function describe(site, choice, files) {
  const other = (text, query) => {
    const a = document.createElement("a");
    a.href = `${location.pathname}${query}`;
    a.textContent = text;
    return a;
  };
  const p = $("flavour");
  if (choice.flavour === "debian") {
    p.append("This page boots Debian 13 with vtium as its console: vtium draws with its CPU path. ",
      other("Boot the earlier image instead.", "?cpu"));
    if (site.gpu) p.append(" ", other("Boot it with Mesa, where vtium draws with its GPU path.", "?gpu"));
  } else if (choice.flavour === "gpu") {
    p.append("This page boots Debian 13 with Mesa and vtium as its console: vtium draws with its GPU path, "
      + "through Mesa's virgl driver on your browser's WebGL2. ",
      other(site.debian ? "Boot it without Mesa instead." : "Boot the CPU image instead.", site.debian ? "" : "?cpu"));
  } else if (choice.why === "no-webgl2") {
    p.append("This page boots the CPU image, because this browser gives no WebGL2 context for the GPU root: vtium draws with its CPU path.");
  } else if (site.gpu) {
    p.append("This page boots the CPU image: vtium draws with its CPU path. ",
      other("Boot the GPU root instead.", "?gpu"));
  } else {
    p.append("This page boots the demo image: vtium draws with its CPU path.");
  }
  describeSize(files);
}

// Says how much a first visit downloads.
function describeSize(files) {
  if (files.root) {
    $("size").textContent = `A first visit downloads about ${megabytes(files.download)}: the kernel, `
      + `the page code${files.gpu ? ", unkernel's GL renderer" : ""} and the parts of the `
      + `${megabytes(files.rootBytes)} ${files.gpu ? "root with Mesa" : "Debian root"} that the boot `
      + `reads, ${megabytes(files.boot.welcome)} of it by the welcome when measured on `
      + `${files.boot.measured}. A later visit takes the kernel and the page code from the browser's cache.`;
    return;
  }
  $("size").textContent = `A first visit downloads about ${megabytes(files.download)}, `
    + "and a later visit takes the files from the browser's cache.";
}

// Boots the image on plan, and on a failure falls back as unkernel.dev
// does (choose.js fallBack()).
async function boot(site, sdk, files, plan) {
  state.phase = "booting";
  state.bootStarted = performance.now();
  $("boot").disabled = true;
  setStatus("Downloading...");
  // The SDK's memory for this device (2048 MiB on desktops, 512 on
  // phones), and at least what the GPU root needs.
  state.memoryMiB = Math.max(sdk.autoMemoryMiB({ mobile: sdk.isMobile() }).mib, files.memoryMiB ?? 0);
  if (files.dataDisk) {
    state.disk = { name: files.dataDisk, held: await claimDisk(diskLock(files.dataDisk)), backend: null, skipped: null };
    if (!state.disk.held) {
      describeDisk("Another tab has this demo open, so this tab boots without its disk: "
        + "your changes here last until you close the tab.");
    }
  }

  let vm;
  for (;;) {
    state.plan = plan;
    try {
      vm = await start(site, sdk, files, plan);
      break;
    } catch (err) {
      const next = fallBack(plan, err.failure ?? { why: err.message, workerStart: false });
      if (!next) {
        fail(`The demo did not start: ${err.message}`);
        return;
      }
      log(`[page] ${err.message}; booting on ${cpusText(next.cpus)} ${next.worker ? "in a worker" : "on the page's thread"} instead\n`);
      state.fellBack = next.fellBack;
      plan = next;
      describeCpus(plan, null);
    }
  }
  state.phase = "running";
  window.vtiumDemoKernel = vm;
  if (state.disk?.held) keepDisk(vm);
  state.cpus = vm.stats().cpus;
  state.transport = plan.worker ? vm.transport : null;
  describeCpus(plan, { cpus: state.cpus, transport: state.transport });
  vm.exited.then((exit) => {
    state.exit = exit;
    state.phase = "exited";
    setStatus(`The demo stopped (${exit.kind ?? "exit"} ${exit.code}). Reload the page to start it again.`);
  });
  show(vm, sdk);
}

// Takes the Web Lock name for as long as the page lives, and says whether
// it got it. A browser without Web Locks gets no disk, since the page
// cannot tell whether another tab has it.
function claimDisk(name) {
  if (!navigator.locks) return Promise.resolve(false);
  return new Promise((resolve) => {
    navigator.locks.request(name, { ifAvailable: true }, (lock) => {
      resolve(Boolean(lock));
      // Held until the page goes.
      return lock ? new Promise(() => {}) : undefined;
    }).catch(() => resolve(false));
  });
}

// Says in one line what happens to the visitor's changes.
function describeDisk(text) {
  const p = $("disk");
  p.textContent = text;
  p.hidden = false;
}

// After the boot with the data disk: says whether unkernel kept it, and asks
// the guest to write its changes out whenever the page is hidden or goes,
// as unkernel's own page does.
function keepDisk(vm) {
  const skipped = (vm.skippedDisks ?? [])[0];
  if (skipped) {
    state.disk.skipped = skipped.reason;
    describeDisk(`This browser did not give the demo its disk (${state.disk.skipped}), `
      + "so your changes last until you close the tab.");
    return;
  }
  state.disk.backend = vm.disks?.[0]?.backend ?? null;
  describeDisk("Your changes, such as the files in your home folder, stay in this browser "
    + "for this version of the demo. A new version starts afresh.");
  const sync = () => { vm.sync({ timeout: 5000 }).catch(() => {}); };
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") sync();
  });
  window.addEventListener("pagehide", sync);
}

// One try at booting the image on plan. A failure carries .failure, which
// choose.js fallBack() reads: { why, workerStart }.
async function start(site, sdk, files, plan) {
  const loads = new Map();
  const decoder = new TextDecoder();
  const url = (path) => new URL(path, location.href).href;
  const smp = plan.cpus > 1;
  // A worker that never reports back must not leave the page waiting.
  const abort = new AbortController();
  let silent = false;
  let watchdog;
  if (plan.worker) {
    watchdog = setTimeout(() => {
      silent = true;
      abort.abort(new Error("the kernel worker did not report back within 20 s"));
    }, WORKER_WATCHDOG_MS);
  }
  // The GPU root: unkernel's GL renderer and its virtio-gpu card.
  const gpu = files.gpu ? { gl: true, gpu: true } : {};
  // A root: no initramfs of the page's own, so the kernel boots its base,
  // which mounts the root. On the page's thread the page opens the root
  // itself, so that it can read what unkernel fetched of it.
  let boot = { initrd: url(files.image) };
  rootDisk = null;
  if (files.root) {
    const data = dataDiskSpec(files, state.disk?.held, plan.worker);
    const root = largeFileUrl(site, files.root, location.href);
    if (!plan.worker) rootDisk = await sdk.openDistroDisk(root);
    boot = { distro: rootDisk ?? root, ...(data ? { disks: [data] } : {}) };
    // A worker takes its network as a spec; on the page's thread the
    // routes alone, with no backend behind them.
    state.routes = aptRoutes(site, location.href, location.search, state.flavour);
    if (state.routes) boot.net = plan.worker ? netSpec(state.routes) : sdk.fetchRoutes(undefined, state.routes);
  }
  try {
    return await sdk.createKernel({
      // Absolute, because a worker has no base of its own.
      kernel: url(smp ? site.unkernel.kernelSmp : site.unkernel.kernel),
      ...boot,
      cmdline: "console=hvc0 rdinit=/init",
      display: DISPLAY,
      memoryMiB: state.memoryMiB,
      ...(plan.worker ? { worker: true, cpus: smp ? plan.cpus : undefined } : {}),
      ...gpu,
      signal: abort.signal,
      onOutput: (bytes) => log(decoder.decode(bytes, { stream: true })),
      log: (line) => log(`${line}\n`),
      onDisplay: (mode) => { state.mode = mode; },
      onProgress: (p) => {
        if (p.stage === "worker") {
          clearTimeout(watchdog);
        } else if (p.stage === "download") {
          loads.set(p.what, p);
          let loaded = 0;
          let total = 0;
          for (const l of loads.values()) {
            loaded += l.loaded;
            total += l.total;
          }
          setStatus(total
            ? `Downloading: ${megabytes(loaded)} of ${megabytes(total)}`
            : `Downloading: ${megabytes(loaded)}`);
        } else if (p.stage === "compile") {
          setStatus("Preparing the kernel...");
        } else if (p.stage === "start") {
          setStatus("Starting Linux and vtium...");
        }
      },
    });
  } catch (err) {
    const why = silent ? "the kernel worker did not report back within 20 s" : err.message;
    const e = new Error(smp ? `booting on ${plan.cpus} CPUs failed (${why})` : why);
    e.failure = { why, workerStart: silent || (err instanceof sdk.BootError && err.stage === "support") };
    throw e;
  } finally {
    clearTimeout(watchdog);
  }
}

// Draws each frame on the canvas and sends the keys typed on it to the
// guest's keyboard.
function show(vm, sdk) {
  const screen = $("screen");
  const canvas = $("display");
  const ctx = canvas.getContext("2d", { alpha: false });
  screen.hidden = false;
  $("hint").hidden = false;
  let buffer;

  const firstFrame = () => {
    if (state.firstFrameMs !== null) return;
    state.firstFrameMs = Math.round(performance.now() - state.bootStarted);
    setStatus(`vtium drew its first frame ${(state.firstFrameMs / 1000).toFixed(1)} s after the start.`);
    canvas.focus();
  };

  let counted = 0;
  const draw = (now) => {
    if (state.phase !== "running") return;
    // What a root's boot has read, once a second.
    if (state.disk && now - counted > 1000) {
      counted = now;
      state.read = { root: rootDisk?.stats?.bytes ?? null, block: vm.stats().block?.bytesRead ?? null };
    }
    // The GPU root: the virtio-gpu card's scanout, while a 3D resource is
    // on it; null means none is, and the framebuffer shows instead.
    const scanout = vm.gl?.gpu?.scanout;
    let resized = false;
    if (scanout && scanout.width && (canvas.width !== scanout.width || canvas.height !== scanout.height)) {
      canvas.width = scanout.width;
      canvas.height = scanout.height;
      resized = true;
    }
    // A resize clears the canvas, so the frame is drawn again.
    const drew = vm.gl?.gpu ? vm.gl.gpu.drawFrame(ctx, resized) : null;
    if (drew !== null) {
      state.drawn = "gpu";
      if (drew) firstFrame();
    } else if (vm.display?.mode) {
      const mode = vm.display.mode;
      if (!buffer || buffer.length !== mode.width * mode.height * 4) {
        buffer = new Uint8ClampedArray(mode.width * mode.height * 4);
      }
      const frame = vm.frame(buffer);
      if (frame) {
        if (canvas.width !== frame.width || canvas.height !== frame.height) {
          canvas.width = frame.width;
          canvas.height = frame.height;
        }
        ctx.putImageData(new ImageData(frame.data, frame.width, frame.height), 0, 0);
        state.drawn = "display";
        firstFrame();
      }
    }
    requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);

  // F11 and F12 stay with the browser, for full screen and its tools.
  const passKey = (e) => e.code === "F11" || e.code === "F12";
  const key = (down) => (e) => {
    if (passKey(e)) return;
    const code = vm.evdev?.keyboardOpen && sdk.domCodeToLinux(e.code);
    if (!code) return;
    e.preventDefault();
    vm.evdev.key(code, down);
  };
  canvas.addEventListener("keydown", key(true));
  canvas.addEventListener("keyup", key(false));
  canvas.addEventListener("blur", () => vm.evdev?.releaseAll());
  canvas.addEventListener("pointerdown", () => canvas.focus());
}

main().catch((err) => fail(`The page failed: ${err.message}`));
