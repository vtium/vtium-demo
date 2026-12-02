// Which image the launch page boots, and the data disk that keeps the
// visitor's changes. It has no access to the page, so a test runs it under
// Node with no browser (tests/test_page.py).
//
// The page boots the Debian root when the site carries one. Otherwise it
// boots the GPU image when the site carries one and the browser can give
// unkernel a WebGL2 context, and the CPU image otherwise. A query parameter
// chooses: ?cpu boots the CPU image, ?gpu the GPU image even without
// WebGL2, in which case vtium draws with its CPU path there, and ?debian
// the Debian root.

// The image the page boots: { flavour, why }. flavour is "debian", "cpu"
// or "gpu"; why is "asked" (a query parameter chose), "debian" (the site
// carries the Debian root, which the page boots unless asked otherwise),
// "no-gpu" (the site carries no GPU image), "no-webgl2" (the browser gave
// no WebGL2 context) or "webgl2" (the browser has WebGL2, so the GPU
// image).
export function chooseFlavour(site, search, webgl2) {
  const query = new URLSearchParams(search);
  if (query.has("cpu")) return { flavour: "cpu", why: "asked" };
  if (query.has("gpu") && site.gpu) return { flavour: "gpu", why: "asked" };
  if (site.debian) return { flavour: "debian", why: query.has("debian") ? "asked" : "debian" };
  if (!site.gpu) return { flavour: "cpu", why: "no-gpu" };
  if (query.has("gpu")) return { flavour: "gpu", why: "asked" };
  if (!webgl2) return { flavour: "cpu", why: "no-webgl2" };
  return { flavour: "gpu", why: "webgl2" };
}

// What the page needs to boot a flavour of site.json: the image (an
// initramfs) or the root (the Debian root, read by range), the disk or
// null, the guest memory or null for unkernel's own choice, the bytes a
// first visit downloads, and for the root the name of the data disk that
// keeps the visitor's changes and what the boot read of it when measured.
export function flavourFiles(site, flavour) {
  if (flavour === "debian") {
    const debian = site.debian;
    return {
      image: null,
      root: debian.image.file,
      rootBytes: debian.image.bytes,
      disk: null,
      diskBytes: 0,
      dataDisk: debian.disk.name,
      boot: debian.boot,
      memoryMiB: null,
      download: debian.download.bytes,
    };
  }
  if (flavour === "gpu") {
    const gpu = site.gpu;
    return {
      image: gpu.image.file,
      disk: gpu.disk.file,
      diskBytes: gpu.disk.bytes,
      memoryMiB: gpu.memoryMiB,
      download: gpu.download.bytes,
    };
  }
  return { image: site.image.file, disk: null, diskBytes: 0, memoryMiB: null, download: site.download.bytes };
}

// The address of a large file of the site, path, such as the Debian root or
// the copy of Debian: under site.json's largeFiles, which is ./, the site
// itself, unless the files moved elsewhere, such as to a Cloudflare R2
// bucket that keeps their paths. page is the page's own address.
export function largeFileUrl(site, path, page) {
  return new URL(path, new URL(site.largeFiles ?? "./", page)).href;
}

// The guest's network, as host -> base URL, or null for none: the Debian
// root's apt host routed to the site's copy of Debian, and nothing else.
// unkernel's fetch routes answer the guest's plain HTTP to that host with
// the browser's fetch() from the copy, so the copy's address must answer
// the page (it does, as the site itself). ?net=0 boots with no network.
export function aptRoutes(site, page, search) {
  const apt = site.debian?.apt;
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
  if (!files.dataDisk || !held) return null;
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
// Worker, chosen as unkernel.dev's page chooses them (web/src/config.ts,
// readConfig(), at the release build/unkernel.tsv pins).
//
// The kernel runs in a worker by default where the page is cross-origin
// isolated, so that input and frames go through shared memory. In a
// worker it boots the SMP kernel on the suggested count of CPUs: half the
// device's threads, at most 4 on desktops and 2 in Firefox and on phones,
// and one CPU on a device with fewer than 4 threads. Several CPUs need the
// worker and cross-origin isolation, because a CPU blocks while it waits
// for another, which a page's main thread may not.
//
// ?cpus=N asks for N CPUs (1 to 16, at most the device's threads), which
// implies the worker; ?worker=0 runs the kernel on the page's thread, on
// one CPU unless ?cpus= asks for more, and ?worker=1 in a worker.

// unkernel.dev's suggested counts (config.ts SUGGESTED_CPUS) and the
// kernel's own limit (MAX_CPUS).
export const SUGGESTED_CPUS = { desktop: 4, firefox: 2, mobile: 2 };
export const MAX_CPUS = 16;

// env: { threads (navigator.hardwareConcurrency), mobile, firefox,
// isolated (SharedArrayBuffer, crossOriginIsolated and Worker all there),
// smpBlocker (why this page cannot start CPU threads: the SDK's
// webCpuBlocker({ worker: true }), or null), smpKernel (the site carries
// the SMP kernel) }.
//
// The plan: { cpus, worker, workerParam, workerAsked, cpusAsked,
// suggested, smpWhy }. worker is whether the kernel runs in a worker,
// which several CPUs imply; workerParam whether ?worker= or the default
// asks for one. smpWhy says why the page boots on one CPU although ?cpus=
// asks for more, or null.
export function chooseCpus(env, search) {
  const query = new URLSearchParams(search);
  const threads = env.threads || 1;
  const cpuMax = Math.max(1, Math.min(MAX_CPUS, threads));
  const cap = env.mobile ? SUGGESTED_CPUS.mobile : env.firefox ? SUGGESTED_CPUS.firefox : SUGGESTED_CPUS.desktop;
  const half = Math.min(cap, Math.floor(threads / 2));
  const suggested = half >= 2 ? Math.min(half, cpuMax) : 0;
  const smpBlocked = !env.smpKernel ? "this site carries no SMP kernel"
    : env.smpBlocker ? env.smpBlocker
    : threads < 2 ? "this device reports a single CPU thread"
    : null;
  const workerAsked = query.has("worker");
  const workerParam = workerAsked ? query.get("worker") !== "0" : Boolean(env.isolated);
  const cpuDefault = !smpBlocked && workerParam && suggested ? suggested : 1;
  const cpusAsked = query.has("cpus");
  const smpParam = cpusAsked
    ? Math.max(1, Math.min(MAX_CPUS, Math.floor(Number(query.get("cpus"))) || 1))
    : cpuDefault;
  const smpWhy = smpParam < 2 ? null : smpBlocked;
  const cpus = smpWhy ? 1 : Math.min(smpParam, cpuMax);
  return { cpus, worker: workerParam || cpus > 1, workerParam, workerAsked, cpusAsked, suggested, smpWhy };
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
