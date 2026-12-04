"""make test: the default font set of the roots (decision 257 of vtium's
steering record), with no network and no vtium build.

    check      check_image.py's defaultfont check passes on a root whose
               vtium.conf names no font and whose default set, cullet-mono,
               names the noto-emoji and unifont layers, with each layer file
               there and each font of the set and its layers in the root and
               active; it fails on a root that lacks the unifont layer's
               file, on a set that leaves the layer out, on a vtium.conf
               that names a font at its top level or in the head's look, on
               a root without the set, on a font file no list activates, and
               on a family no active font is of
    families   the check reads a font's family from its name table, in a
               font file and in each face of a collection
    conf       the roots' own vtium.conf files name no font
"""

import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "build"))
import check_image  # noqa: E402
import erofs  # noqa: E402

CULLET = "/usr/share/vtium/fonts/CulletMono-Regular.ttf"
UNIFONT = "/usr/share/vtium/fonts/unifont_all-17.0.03.hex"
EMOJI = "/usr/share/fonts/noto/NotoColorEmoji.ttf"
SYMBOLS = "/usr/share/fonts/TTF/SymbolsNerdFontMono-Regular.ttf"
BATCH = "usr/share/vtium/batch.d/vtium-demo.conf"
FRIT = f"{check_image.FRITS_DIR}/console/cullet-mono.vtfrit"
LAYERS = check_image.LAYERS_DIR


def name_table(family):
    """A name table that gives family as name ID 1, in UTF-16BE for
    Windows (platform 3)."""
    raw = family.encode("utf-16-be")
    return struct.pack(">HHH", 0, 1, 6 + 12) + struct.pack(">6H", 3, 1, 0x409, 1, len(raw), 0) + raw


def font(family, tag=b"\x00\x01\x00\x00"):
    """The bytes of a font file that holds a name table alone, whose
    family is family."""
    table = name_table(family)
    return tag + struct.pack(">HHHH", 1, 16, 0, 0) + struct.pack(">4sIII", b"name", 0, 28, len(table)) + table


def collection(*families):
    """A font collection (ttcf) with one face for each of families."""
    faces = [font(f) for f in families]
    head = 12 + 4 * len(faces)
    offsets, at = [], head
    for face in faces:
        offsets.append(at)
        at += len(face)
    # Each face's table offsets count from the collection's start.
    body = b""
    for face, off in zip(faces, offsets):
        tag, rest = face[:12], face[12:]
        name_off = struct.unpack(">I", rest[8:12])[0] + off
        body += tag + rest[:8] + struct.pack(">I", name_off) + rest[12:]
    return b"ttcf" + struct.pack(">HHI", 1, 0, len(faces)) + struct.pack(f">{len(faces)}I", *offsets) + body


def conf(head_look="demo", look_keys="font-size = 14\n", top=""):
    return (f"version = 1\n{top}\n[look {head_look}]\n{look_keys}\n[look noto]\nfont-name = noto-scripts\n\n"
            f"[head demo]\nlook = {head_look}\n\n[rules]\ndisplay * -> demo\n")


def root(**change):
    """The entries of a root as far as the defaultfont check reads them,
    with change's paths (path with / as __) in place, or left out where
    None."""
    files = {
        check_image.VTIUM_CONF: conf().encode(),
        FRIT: (f"name=cullet-mono\nsource=outline:{CULLET}\nlayer=nerd-symbols\nlayer=noto-emoji\n"
               "layer=unifont\n").encode(),
        f"{LAYERS}/nerd-symbols.vtlayer": b"role=symbols\nsource=font:Symbols Nerd Font Mono\nversion=3.4.0\n",
        f"{LAYERS}/noto-emoji.vtlayer": b"role=emoji\nsource=font:Noto Color Emoji\n",
        f"{LAYERS}/unifont.vtlayer": f"role=fallback\nsource=hex:{UNIFONT}\ncover=U+0000-U+DFFF\n".encode(),
        CULLET.lstrip("/"): b"cullet",
        UNIFONT.lstrip("/"): b"0041:00",
        EMOJI.lstrip("/"): font("Noto Color Emoji"),
        SYMBOLS.lstrip("/"): font("Symbols Nerd Font Mono"),
        BATCH: f"# fonts\n{EMOJI}\n{SYMBOLS}\n".encode(),
    }
    files.update({k.replace("__", "/"): v for k, v in change.items()})
    files = {k: v for k, v in files.items() if v is not None}
    dirs = sorted({os.path.dirname(path)[:i] for path in files for i, c in enumerate(os.path.dirname(path) + "/")
                   if c == "/"} - {""})
    return [erofs.Entry(d, "dir", 0o755) for d in dirs] + \
        [erofs.Entry(path, "file", 0o644, data=data) for path, data in files.items()]


class DefaultFontCheckTest(unittest.TestCase):
    def check(self, **change):
        return check_image.default_frit_failures(root(**change))

    def test_passes_on_a_root_that_holds_together(self):
        self.assertEqual(self.check(), [])

    def test_fails_on_a_root_that_lacks_the_unifont_layer(self):
        failures = self.check(**{f"{LAYERS}/unifont.vtlayer": None})
        self.assertEqual(failures, ["the font set cullet-mono names the layer unifont, and the root has no "
                                    f"/{LAYERS}/unifont.vtlayer"])

    def test_fails_on_a_set_that_leaves_a_layer_out(self):
        frit = f"name=cullet-mono\nsource=outline:{CULLET}\nlayer=noto-emoji\n".encode()
        self.assertEqual(self.check(**{FRIT: frit}), ["the font set cullet-mono has no layer=unifont"])

    def test_fails_on_a_conf_that_names_a_font(self):
        failures = self.check(**{check_image.VTIUM_CONF: conf(look_keys="font-name = noto-scripts\n").encode()})
        self.assertEqual(len(failures), 1)
        self.assertIn("names the font noto-scripts", failures[0])
        failures = self.check(**{check_image.VTIUM_CONF: conf(top="font-name = terminus\n").encode()})
        self.assertEqual(len(failures), 1)
        self.assertIn("top level", failures[0])

    def test_finds_the_set_in_the_folder_itself_before_its_categories(self):
        own = f"{check_image.FRITS_DIR}/cullet-mono.vtfrit"
        self.assertEqual(self.check(**{own: b"name=cullet-mono\nlayer=noto-emoji\n"}),
                         ["the font set cullet-mono has no layer=unifont"])

    def test_fails_without_the_set(self):
        failures = self.check(**{FRIT: None})
        self.assertEqual(len(failures), 1)
        self.assertIn("no font set cullet-mono", failures[0])

    def test_fails_on_a_font_file_that_is_missing_or_not_active(self):
        failures = self.check(**{UNIFONT.lstrip("/"): None})
        self.assertEqual(failures, [f"the layer unifont names hex:{UNIFONT}, which is not a file in the root"])
        # With /etc/vtium/batch.conf, vtium's own fonts are active only where
        # a list names them.
        failures = self.check(**{"etc/vtium/batch.conf": b"# none\n"})
        self.assertEqual(sorted(failures), sorted([
            f"the font set cullet-mono names outline:{CULLET}, which no batch list in the root activates",
            f"the layer unifont names hex:{UNIFONT}, which no batch list in the root activates"]))

    def test_fails_on_a_family_no_active_font_is_of(self):
        failures = self.check(**{SYMBOLS.lstrip("/"): None})
        self.assertEqual(failures, ["the layer nerd-symbols names font:Symbols Nerd Font Mono, and no font the "
                                    "root activates is of that family"])
        failures = self.check(**{BATCH: f"# fonts\n{EMOJI}\n".encode()})
        self.assertEqual(len(failures), 1)
        self.assertIn("Symbols Nerd Font Mono", failures[0])

    def test_needs_vtium_config_to_ask_it(self):
        failures = check_image.check_defaultfont(root(), None)
        self.assertEqual(len(failures), 1)
        self.assertIn("--vtium-bin", failures[0])


class FamiliesTest(unittest.TestCase):
    def test_reads_a_font_and_each_face_of_a_collection(self):
        self.assertEqual(check_image.font_families(font("Noto Sans Mono")), {"Noto Sans Mono"})
        self.assertEqual(check_image.font_families(font("Noto Sans CJK JP", b"OTTO")), {"Noto Sans CJK JP"})
        self.assertEqual(check_image.font_families(collection("Noto Sans CJK JP", "Noto Sans CJK KR")),
                         {"Noto Sans CJK JP", "Noto Sans CJK KR"})
        self.assertEqual(check_image.font_families(b"0041:00\n"), set())


class ConfTest(unittest.TestCase):
    def test_the_roots_vtium_conf_names_no_font(self):
        for path in (os.path.join(REPO, "guest", check_image.VTIUM_CONF),
                     os.path.join(REPO, "guest-vm", check_image.VTIUM_CONF)):
            with open(path, "rb") as f:
                failures = check_image.default_frit_failures(root(**{check_image.VTIUM_CONF: f.read()}))
            self.assertEqual(failures, [], path)


if __name__ == "__main__":
    unittest.main()
