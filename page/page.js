// The launch page. It reads site.json, checks that the browser can run
// unkernel, shows how much a first visit downloads, and on a click boots
// the demo image on unkernel and draws vtium's screen on the canvas.
//
// The kernel runs on the page's own thread with one CPU, which needs no
// cross-origin isolation. window.vtiumDemo holds the page's state, for
// whoever checks that the page boots.

const $ = (id) => document.getElementById(id);

// The display the guest gets: vtium draws on it with its CPU path. It is
// 1024 pixels wide, so the page shows it at 1:1, and 912 tall, so the
// welcome's 48 rows of 19-pixel cells (Noto Sans Mono at 14 points) fit.
// unkernel falls back to 640x480 past about 4 MiB of framebuffer, and
// 1024x912 is 3.7 MB.
const DISPLAY = { width: 1024, height: 912, dpi: 96 };
// How much of the console the page keeps.
const LOG_CHARS = 64 * 1024;

const state = {
  phase: "loading",
  problems: [],
  bootStarted: null,
  firstFrameMs: null,
  mode: null,
  exit: null,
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
  $("size").textContent = `A first visit downloads about ${megabytes(site.download.bytes)}, `
    + "and a later visit takes the files from the browser's cache.";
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
  button.addEventListener("click", () => boot(site, sdk), { once: true });
}

async function boot(site, sdk) {
  state.phase = "booting";
  state.bootStarted = performance.now();
  $("boot").disabled = true;
  setStatus("Downloading...");
  const loads = new Map();
  const decoder = new TextDecoder();

  let vm;
  try {
    vm = await sdk.createKernel({
      kernel: site.unkernel.kernel,
      initrd: site.image.file,
      cmdline: "console=hvc0 rdinit=/init",
      display: DISPLAY,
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

  const draw = () => {
    if (state.phase !== "running") return;
    const mode = vm.display?.mode;
    if (mode) {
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
        if (state.firstFrameMs === null) {
          state.firstFrameMs = Math.round(performance.now() - state.bootStarted);
          setStatus(`vtium drew its first frame ${(state.firstFrameMs / 1000).toFixed(1)} s after the start.`);
          canvas.focus();
        }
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
