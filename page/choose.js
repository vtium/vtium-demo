// Which image the launch page boots. It has no access to the page, so a
// test runs it under Node with no browser.
//
// The page boots the GPU image when the site carries one and the browser
// can give unkernel a WebGL2 context, and the CPU image otherwise. A query
// parameter chooses: ?cpu boots the CPU image, and ?gpu the GPU image even
// without WebGL2, in which case vtium draws with its CPU path there.

// The image the page boots: { flavour, why }. flavour is "cpu" or "gpu";
// why is "asked" (a query parameter chose), "no-gpu" (the site carries no
// GPU image), "no-webgl2" (the browser gave no WebGL2 context) or "webgl2"
// (the browser has WebGL2, so the GPU image).
export function chooseFlavour(site, search, webgl2) {
  const query = new URLSearchParams(search);
  if (query.has("cpu")) return { flavour: "cpu", why: "asked" };
  if (!site.gpu) return { flavour: "cpu", why: "no-gpu" };
  if (query.has("gpu")) return { flavour: "gpu", why: "asked" };
  if (!webgl2) return { flavour: "cpu", why: "no-webgl2" };
  return { flavour: "gpu", why: "webgl2" };
}

// What the page needs to boot a flavour of site.json: the image, the disk
// or null, the guest memory or null for unkernel's own choice, and the
// bytes a first visit downloads.
export function flavourFiles(site, flavour) {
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
