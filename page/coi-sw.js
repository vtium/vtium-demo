// The page's service worker. It makes the site cross-origin isolated on a
// server that sends no Cross-Origin-Opener-Policy and
// Cross-Origin-Embedder-Policy headers, such as GitHub Pages: it adds both
// to every response of the site's own origin. A cross-origin isolated page
// has SharedArrayBuffer, which unkernel needs to run its kernel in a worker
// on several CPUs.
//
// This is the approach of coi-serviceworker
// (https://github.com/gzuidhof/coi-serviceworker), written anew for this
// page. page.js registers this file and reloads once when it first takes
// control of the page; a server that sends the headers itself, as
// build/serve.py does, leaves it unused.

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const request = event.request;
  // Requests to another origin pass through untouched; the page makes none.
  if (new URL(request.url).origin !== self.location.origin) return;
  // A request the browser may answer only from its cache, outside the
  // page's own origin's mode, cannot be fetched again here.
  if (request.cache === "only-if-cached" && request.mode !== "same-origin") return;
  event.respondWith(fetch(request).then((response) => {
    // An opaque or error response has no headers to add to.
    if (response.status === 0) return response;
    const headers = new Headers(response.headers);
    headers.set("Cross-Origin-Opener-Policy", "same-origin");
    headers.set("Cross-Origin-Embedder-Policy", "require-corp");
    return new Response(response.body, { status: response.status, statusText: response.statusText, headers });
  }));
});
