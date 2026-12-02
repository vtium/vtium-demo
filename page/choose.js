// Which root the launch page boots, and the data disk that keeps the
// visitor's changes. It has no access to the page, so a test runs it under
// Node with no browser (tests/test_page.py).
//
// The site carries two roots, each Debian 13 with vtium. The page boots the
// GPU root, where vtium draws with its GPU path, when the browser can give
// unkernel a WebGL2 context, and the Debian root, where vtium draws with its
// CPU path, otherwise. A query parameter chooses: ?gpu=0 boots the Debian
// root, and ?gpu the GPU root even without WebGL2, in which case vtium draws
// with its CPU path there.

// The root the page boots: { flavour, why }. flavour is "gpu" or "debian";
// why is "asked" (?gpu chose), "webgl2" (the browser has WebGL2, so the GPU
// root) or "no-webgl2" (the browser gave no WebGL2 context, so the Debian
// root).
export function chooseFlavour(search, webgl2) {
  const query = new URLSearchParams(search);
  if (query.has("gpu")) return { flavour: query.get("gpu") === "0" ? "debian" : "gpu", why: "asked" };
  return webgl2 ? { flavour: "gpu", why: "webgl2" } : { flavour: "debian", why: "no-webgl2" };
}

// What the page needs to boot a root of site.json, flavour "debian" or
// "gpu": the root, read by range, whether the guest gets unkernel's
// virtio-gpu card (gpu), the guest memory or null for unkernel's own
// choice, the bytes a first visit downloads, the name of the data disk that
// keeps the visitor's changes, and what the boot read of the root when
// measured.
export function flavourFiles(site, flavour) {
  const root = site[flavour];
  return {
    root: root.image.file,
    rootBytes: root.image.bytes,
    gpu: flavour === "gpu",
    dataDisk: root.disk.name,
    boot: root.boot,
    memoryMiB: root.memoryMiB ?? null,
    download: root.download.bytes,
  };
}

// The address of a large file of the site, path, such as a root or the copy
// of Debian: under site.json's largeFiles, which is ./, the site
// itself, unless the files moved elsewhere, such as to a Cloudflare R2
// bucket that keeps their paths. page is the page's own address.
export function largeFileUrl(site, path, page) {
  return new URL(path, new URL(site.largeFiles ?? "./", page)).href;
}

// The guest's network, as host -> base URL, or null for none: the apt host
// of flavour's root, the Debian or the GPU root, routed to the site's copy
// of Debian, and nothing else. unkernel's fetch routes answer the guest's
// plain HTTP to that host with the browser's fetch() from the copy, so the
// copy's address must answer the page (it does, as the site itself).
// ?net=0 boots with no network.
export function aptRoutes(site, page, search, flavour) {
  const apt = site[flavour]?.apt;
  if (!apt || new URLSearchParams(search).get("net") === "0") return null;
  return { [apt.host]: largeFileUrl(site, apt.path, page) };
}

// The Wisp server the worker's network names, which is none: a worker takes
// its network as a spec, and the spec's routes need a Wisp backend, whose
// servers are required. The browser refuses a WebSocket address whose
// scheme is not ws or wss at once, so the backend counts the server as
// unavailable at once, a host the page does not route fails at once, and
// no connection leaves the browser except the routes' fetches.
export const NO_PROXY = "none:";

// The network spec a worker boots with for routes, aptRoutes()'s.
export function netSpec(routes) {
  return { kind: "net", backend: { kind: "wisp", servers: [NO_PROXY], routes } };
}

// The Web Lock that one tab holds while it boots and runs with the data
// disk name. unkernel's own page names its lock the same way, after its
// store: kwdisk:kwdata.
export function diskLock(name) {
  return `kwdisk:${name}`;
}

// The data disk the page passes unkernel, or null for none. files is
// flavourFiles()'s; held says whether this tab holds the disk's lock, and
// worker whether the kernel runs in a worker. The disk lives in OPFS, the
// browser's private file system, where the kernel runs in a worker, and in
// IndexedDB on the page's thread, where OPFS cannot be written to at once.
// It is optional: where the browser refuses the store, as a private window
// may, unkernel boots without it and says why (skippedDisks).
export function dataDiskSpec(files, held, worker) {
  if (!held) return null;
  return {
    kind: "data",
    template: "bundled",
    mode: "persistent",
    backend: worker ? "opfs" : "idb",
    name: files.dataDisk,
    optional: true,
  };
}

// How many CPUs the page boots, and whether the kernel runs in a Web
// Worker. The page chooses where the kernel runs as unkernel.dev's page
// does (web/src/config.ts, readConfig(), at the release build/unkernel.tsv
// pins), and the count differently.
//
// The kernel runs in a worker by default where the page is cross-origin
// isolated, so that input and frames go through shared memory. Several
// CPUs need the worker and cross-origin isolation, because a CPU blocks
// while it waits for another, which a page's main thread may not.
//
// unkernel.dev suggests half the device's threads, at most 4 on desktops
// and 2 in Firefox and on phones. This page boots 4 CPUs on every device
// and on both roots, the maintainer's choice of 2026-12-02: vtium runs as
// several processes, the console, the font helper, the image helper and
// the shell, and with 4 CPUs they run side by side wherever the demo runs.
// Only the device's threads cap the count, so a device with 2 threads gets
// 2 CPUs, and a single thread, no SMP kernel, no cross-origin isolation or
// another of the SDK's blockers leave one CPU.
//
// ?cpus=N asks for N CPUs (1 to 16, at most the device's threads), which
// implies the worker; ?worker=0 runs the kernel on the page's thread, on
// one CPU unless ?cpus= asks for more, and ?worker=1 in a worker.

// The CPUs the page boots by default, and the kernel's own limit.
export const DEFAULT_CPUS = 4;
export const MAX_CPUS = 16;

// env: { threads (navigator.hardwareConcurrency), isolated
// (SharedArrayBuffer, crossOriginIsolated and Worker all there),
// smpBlocker (why this page cannot start CPU threads: the SDK's
// webCpuBlocker({ worker: true }), or null), smpKernel (the site carries
// the SMP kernel) }.
//
// The plan: { cpus, asked, worker, workerParam, workerAsked, cpusAsked,
// suggested, smpWhy }. cpus is the count the page boots, and asked the
// count it asks for: ?cpus=N, one for ?worker=0, or DEFAULT_CPUS. worker
// is whether the kernel runs in a worker, which several CPUs imply;
// workerParam whether ?worker= or the default asks for one. suggested is
// the count the page boots by default on this device, or 0 for one CPU.
// smpWhy says why cpus is less than asked, as a clause that follows
// "because", or null.
export function chooseCpus(env, search) {
  const query = new URLSearchParams(search);
  const threads = env.threads || 1;
  const cpuMax = Math.max(1, Math.min(MAX_CPUS, threads));
  const workerAsked = query.has("worker");
  const workerParam = workerAsked ? query.get("worker") !== "0" : Boolean(env.isolated);
  const cpusAsked = query.has("cpus");
  const asked = cpusAsked ? Math.max(1, Math.min(MAX_CPUS, Math.floor(Number(query.get("cpus"))) || 1))
    : workerAsked && !workerParam ? 1
    : DEFAULT_CPUS;
  const suggested = cpuMax >= 2 ? Math.min(DEFAULT_CPUS, cpuMax) : 0;
  const smpBlocked = !env.smpKernel ? "this site carries no kernel for several CPUs"
    : !env.isolated ? "this page is not cross-origin isolated, which several CPUs need"
    : env.smpBlocker ? env.smpBlocker
    : threads < 2 ? "this device reports a single CPU thread"
    : null;
  const cpus = asked < 2 ? 1 : smpBlocked ? 1 : Math.min(asked, cpuMax);
  const smpWhy = cpus >= asked ? null : smpBlocked ?? `this device reports ${threads} CPU threads`;
  return { cpus, asked, worker: workerParam || cpus > 1, workerParam, workerAsked, cpusAsked, suggested, smpWhy };
}

export const cpusText = (n) => (n === 1 ? "one CPU" : `${n} CPUs`);

// What the info panel says of the CPUs, as sentences: before the boot from
// plan, and after it (running set) from what the kernel got, { cpus,
// transport }. When the demo has fewer CPUs than the page asks for, the
// first sentence says how many and why: the device's threads, no
// cross-origin isolation, no SMP kernel, a first try that failed, or CPUs
// whose threads did not start.
export function cpuSentences(plan, running) {
  const cpus = running ? running.cpus : plan.cpus;
  const verb = running ? "runs" : "boots";
  const why = running && running.cpus < plan.cpus ? "the other CPUs' threads did not start"
    : plan.fellBack ? `its first try failed: ${plan.fellBack}`
    : plan.smpWhy;
  const fewer = cpus < plan.asked && why;
  const sentences = [fewer
    ? `The demo ${verb} on ${cpusText(cpus)}, not ${plan.asked}, because ${why}.`
    : `The demo ${verb} on ${cpusText(cpus)}.`];
  if (!plan.worker) {
    sentences.push(plan.fellBack && !fewer
      ? `The kernel runs on the page's own thread, because its first try in a Web Worker failed: ${plan.fellBack}.`
      : "The kernel runs on the page's own thread.");
  } else if (running?.transport) {
    sentences.push(`The kernel runs in a Web Worker, with input and frames through ${running.transport === "shared" ? "shared memory" : "messages"}.`);
  } else {
    sentences.push("The kernel runs in a Web Worker.");
  }
  return sentences;
}

// The plan to try after a boot on plan failed, as unkernel.dev falls back
// (web/src/boot.ts, bootUpOnce()), or null when there is none. A default
// worker that could not start (the SDK's BootError of the stage
// "support", or no word from the worker within 20 s) falls back to the
// page's thread on one CPU. Several CPUs that did not start, the SMP
// kernel's download included, fall back to one CPU, in the worker when
// the worker was asked for or the default. failure: { why, workerStart },
// where workerStart says the worker itself did not start. The plan it
// gives carries fellBack, the failure's why.
export function fallBack(plan, failure) {
  if (plan.worker && !plan.workerAsked && failure.workerStart) {
    return { ...plan, cpus: 1, worker: false, workerParam: false, fellBack: failure.why };
  }
  if (plan.cpus > 1) {
    return { ...plan, cpus: 1, worker: plan.workerParam, fellBack: failure.why };
  }
  return null;
}
