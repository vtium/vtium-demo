"""make test: the builder's format and safety code, with no network and no
vtium build.

    newc       an archive written and read back holds the same entries,
               names that are not ASCII and the owners and modes ATTRS
               sets included
"""

import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "build"))
import newc  # noqa: E402


class NewcTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "root")
            for folder in ("etc", "home/demo", "usr/share/vtium-demo/ünïcödé"):
                os.makedirs(os.path.join(root, folder))
            files = {
                "etc/shadow": b"root:!:1::::::\n",
                "usr/share/vtium-demo/ünïcödé/日本語.txt": "テキスト\n".encode(),
                "usr/share/vtium-demo/plain": b"x" * 5,
            }
            for rel, data in files.items():
                with open(os.path.join(root, rel), "wb") as f:
                    f.write(data)
            run = os.path.join(root, "usr/share/vtium-demo/run")
            with open(run, "wb") as f:
                f.write(b"#!/bin/sh\n")
            os.chmod(run, 0o700)
            os.symlink("ünïcödé/日本語.txt", os.path.join(root, "usr/share/vtium-demo/リンク"))
            attrs = {"etc/shadow": (0o600, 0, 0), "home/demo": (0o755, 1000, 1000)}

            entries = newc.from_tree(root, attrs)
            entries.append(newc.Entry("dev", "dir", 0o755))
            entries.append(newc.Entry("dev/console", "char", 0o600, rdev=(5, 1)))
            out = io.BytesIO()
            size = newc.write(entries, out, 1700000000)
            data = out.getvalue()

        self.assertEqual(size, len(data))
        self.assertEqual(len(data) % 4, 0)
        got = {e.path: e for e in newc.read(data)}
        self.assertEqual(sorted(got), sorted(e.path for e in entries))
        for rel, content in files.items():
            self.assertEqual(got[rel].data, content, rel)
        self.assertEqual((got["etc/shadow"].mode, got["etc/shadow"].uid), (0o600, 0))
        demo_home = got["home/demo"]
        self.assertEqual((demo_home.kind, demo_home.mode, demo_home.uid, demo_home.gid),
                         ("dir", 0o755, 1000, 1000))
        self.assertEqual(got["usr/share/vtium-demo/run"].mode, 0o755)
        self.assertEqual(got["usr/share/vtium-demo/plain"].mode, 0o644)
        link = got["usr/share/vtium-demo/リンク"]
        self.assertEqual((link.kind, link.target), ("link", "ünïcödé/日本語.txt"))
        console = got["dev/console"]
        self.assertEqual((console.kind, console.mode, console.rdev), ("char", 0o600, (5, 1)))

    def test_namesize_counts_bytes(self):
        out = io.BytesIO()
        newc.write([newc.Entry("é", "file", 0o644, data=b"")], out, 0)
        namesize = int(out.getvalue()[6 + 8 * 11:6 + 8 * 12], 16)
        self.assertEqual(namesize, len("é".encode()) + 1)
