// The launch page. It reads site.json, checks that the browser can run
// unkernel, chooses the image to boot (choose.js), shows how much a first
// visit downloads, and on a click boots the image on unkernel and draws
// vtium's screen on the canvas.
//
// The CPU image draws with vtium's CPU path on unkernel's framebuffer. The
// GPU image draws with vtium's GPU path: unkernel gives the guest a
// virtio-gpu card whose 3D commands its GL renderer runs on a WebGL2
// context of the page, and attaches the image's Mesa disk, which it reads
// over HTTP Range requests as the guest reads it.
//
// The kernel runs on the page's own thread with one CPU, which needs no
// cross-origin isolation. window.vtiumDemo holds the page's state, for
// whoever checks that the page boots.

import { chooseFlavour, flavourFiles } from "./choose.js";

const $ = (id) => document.getElementById(id);

// The display the guest gets, the framebuffer and the virtio-gpu card's.
const DISPLAY = { width: 1024, height: 768, dpi: 96 };
// How much of the console the page keeps.
const LOG_CHARS = 64 * 1024;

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
};
window.vtiumDemo = state;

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

async function main() {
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
  state.phase = "ready";
  const button = $("boot");
  button.disabled = false;
  button.addEventListener("click", () => boot(site, sdk, files), { once: true });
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
  if (choice.flavour === "gpu") {
    p.append("This page boots the GPU image: vtium draws with its GPU path, through Mesa's virgl driver on your browser's WebGL2. ",
      other("Boot the CPU image instead.", "?cpu"));
  } else if (choice.why === "no-webgl2") {
    p.append("This page boots the CPU image, because this browser gives no WebGL2 context for the GPU image: vtium draws with its CPU path.");
  } else if (site.gpu) {
    p.append("This page boots the CPU image: vtium draws with its CPU path. ",
      other("Boot the GPU image instead.", "?gpu"));
  } else {
    p.append("This page boots the demo image: vtium draws with its CPU path.");
  }
  $("size").textContent = files.disk
    ? `A first visit downloads about ${megabytes(files.download)}, and then the parts of Mesa's `
      + `${megabytes(files.diskBytes)} disk that the guest reads, as it reads them. `
      + "A later visit takes the files from the browser's cache."
    : `A first visit downloads about ${megabytes(files.download)}, `
      + "and a later visit takes the files from the browser's cache.";
}

async function boot(site, sdk, files) {
  state.phase = "booting";
  state.bootStarted = performance.now();
  $("boot").disabled = true;
  setStatus("Downloading...");
  const loads = new Map();
  const decoder = new TextDecoder();

  let vm;
  try {
    const gpu = files.disk ? {
      gl: true,
      gpu: true,
      memoryMiB: files.memoryMiB,
      disks: [{ kind: "http", url: new URL(files.disk, location.href).href, readOnly: true }],
    } : {};
    vm = await sdk.createKernel({
      kernel: site.unkernel.kernel,
      initrd: files.image,
      cmdline: "console=hvc0 rdinit=/init",
      display: DISPLAY,
      ...gpu,
      onOutput: (bytes) => log(decoder.decode(bytes, { stream: true })),
      log: (line) => log(`${line}\n`),
      onDisplay: (mode) => { state.mode = mode; },
      onProgress: (p) => {
        if (p.stage === "download") {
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
    fail(`The demo did not start: ${err.message}`);
    return;
  }
  state.phase = "running";
  window.vtiumDemoKernel = vm;
  vm.exited.then((exit) => {
    state.exit = exit;
    state.phase = "exited";
    setStatus(`The demo stopped (${exit.kind ?? "exit"} ${exit.code}). Reload the page to start it again.`);
  });
  show(vm, sdk);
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

  const draw = () => {
    if (state.phase !== "running") return;
    // The GPU image: the virtio-gpu card's scanout, while a 3D resource is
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
