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
