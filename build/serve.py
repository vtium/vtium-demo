"""Serves the site on this machine, as make serve runs it, answering Range
requests as GitHub Pages does, and cross-origin isolated.

    serve.py --directory SITE --port PORT [--no-isolation]

unkernel reads the GPU image's Mesa disk over HTTP Range requests, and
Python's own http.server answers every request with the whole file, which
unkernel refuses. This server answers a request for one range of bytes with
206 and that range, and any other request as http.server does. It binds to
127.0.0.1 alone.

Every response carries Cross-Origin-Opener-Policy: same-origin and
Cross-Origin-Embedder-Policy: require-corp, which make the page
cross-origin isolated, so that it runs unkernel's kernel in a worker on
several CPUs. GitHub Pages sends neither header, and there the page's
service worker, coi-sw.js, adds them. --no-isolation leaves them out, to
serve the site as GitHub Pages does.
"""

import argparse
import functools
import http.server
import os
import re

RANGE = re.compile(r"bytes=(\d*)-(\d*)$")


def parse_range(header, size):
    """The (first, last) byte of the one range header names in a file of
    size bytes, None when header names no single range this server
    answers, or "unsatisfiable" when the range lies past the file's end."""
    m = RANGE.match(header.strip())
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if not m.group(1):
        # The last N bytes.
        n = int(m.group(2))
        if n == 0:
            return "unsatisfiable"
        return max(0, size - n), size - 1
    first = int(m.group(1))
    last = int(m.group(2)) if m.group(2) else size - 1
    if first >= size or last < first:
        return "unsatisfiable"
    return first, min(last, size - 1)


# The headers that make a page cross-origin isolated.
ISOLATION = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
}


class Handler(http.server.SimpleHTTPRequestHandler):
    isolate = True

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        if self.isolate:
            for name, value in ISOLATION.items():
                self.send_header(name, value)
        super().end_headers()

    def send_head(self):
        header = self.headers.get("Range")
        path = self.translate_path(self.path)
        if not header or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path)
        r = parse_range(header, size)
        if r is None:
            return super().send_head()
        if r == "unsatisfiable":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        first, last = r
        f = open(path, "rb")
        f.seek(first)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self.send_header("Content-Length", str(last - first + 1))
        self.end_headers()
        self._left = last - first + 1
        return f

    def copyfile(self, source, outputfile):
        left = getattr(self, "_left", None)
        if left is None:
            return super().copyfile(source, outputfile)
        self._left = None
        while left > 0:
            block = source.read(min(left, 1 << 16))
            if not block:
                break
            outputfile.write(block)
            left -= len(block)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--directory", required=True)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--no-isolation", action="store_true",
                   help="send no COOP and COEP headers, as GitHub Pages does")
    args = p.parse_args()
    handler = functools.partial(Handler, directory=args.directory)
    Handler.isolate = not args.no_isolation
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        how = "without COOP and COEP" if args.no_isolation else "cross-origin isolated"
        print(f"serve: http://localhost:{args.port}/ serves {args.directory}, {how}")
        server.serve_forever()


if __name__ == "__main__":
    main()
