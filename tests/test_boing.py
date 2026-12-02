"""make test: the Boing Ball's build step, with no network and no vtium build.

    command   build/boing.py runs cargo for aarch64-unknown-linux-gnu with
              --release, --locked and --offline, in a build folder it names
    env       cargo runs with the toolchain vtium's rust-toolchain.toml pins,
              vtium's aarch64 linker wrapper, its intermediate files in the
              same build folder, and the source and build folders remapped
    lock      a missing Cargo.lock, or one that names another crate, stops
              the build before cargo runs
    machine   a binary that is not an aarch64 ELF file stops the build
    build     the sysroot is fetched, then cargo runs, and the binary it
              leaves is checked and staged as /usr/lib/vtium-demo/boing with
              its licence text
    x86       for the VM flavour's root it is built for
              x86_64-unknown-linux-gnu, with the amd64 sysroot and vtium's
              x86_64 linker wrapper, and an aarch64 binary stops the build
    wrapper   /usr/bin/vtium-demo-boing, a file of guest/, runs the staged
              program with --fill 0.5 --fps 30 first and the visitor's arguments
              after, each as it was given, so the ball fills half the
              browser's window unless the visitor names a --fill
    licences  build/licences.tsv gives the program and its licence text to
              the component vtium-demo-boing, under MIT, whose source is
              programs/boing, and the guest stages the wrapper as vtium-demo
    credit    the program's licence keeps its copyright line, and its README,
              doc comment and --help credit Dale Luck and R. J. Mical
    modes     the program's README and --help say that the picture is drawn
              one pixel per screen pixel by default and that --scale lets
              the terminal scale it, and the wrapper passes no --scale
    shell     --help and the README describe --shell, the things to try
              name it and how to leave it, the wrapper passes it on, and
              the login shell exports its prompt to the shell it starts
"""

import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "build"))
sys.path.insert(0, HERE)
import boing  # noqa: E402
import demo  # noqa: E402
import flavours  # noqa: E402
import root as rootfs  # noqa: E402
import test_root  # noqa: E402

TOOLCHAIN = '[toolchain]\nchannel = "1.99.1"\nprofile = "minimal"\n'


def elf_header(machine, cls=2, data=1):
    """The first 64 bytes of an ELF file for machine."""
    head = b"\x7fELF" + bytes([cls, data, 1]) + bytes(9)
    return head + struct.pack("<HH", 2, machine) + bytes(44)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.src = os.path.join(self.tmp, "vtium")
        os.makedirs(self.src)
        with open(os.path.join(self.src, "rust-toolchain.toml"), "w") as f:
            f.write(TOOLCHAIN)
        self.program = os.path.join(self.tmp, "boing")
        shutil.copytree(boing.PROGRAM, self.program, ignore=shutil.ignore_patterns("target"))
        self.build_dir = os.path.join(self.tmp, "build")


class CommandTest(Fixture):
    def test_the_cargo_command(self):
        self.assertEqual(boing.cargo_command(self.program, self.build_dir), [
            "cargo", "build", "--release", "--locked", "--offline",
            "--manifest-path", os.path.join(self.program, "Cargo.toml"),
            "--target", "aarch64-unknown-linux-gnu", "--target-dir", self.build_dir,
        ])


class EnvTest(Fixture):
    def env(self, base=None):
        return boing.cargo_env(self.src, self.program, self.build_dir,
                               base if base is not None else {"PATH": "/usr/bin"})

    def test_vtium_toolchain_and_linker(self):
        env = self.env()
        self.assertEqual(env["RUSTUP_TOOLCHAIN"], "1.99.1")
        self.assertEqual(env["CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER"],
                         os.path.join(self.src, "tools/arm/aarch64-unknown-linux-gnu-cc"))
        self.assertEqual(env["PATH"], "/usr/bin")

    def test_intermediate_files_stay_in_the_build_folder(self):
        self.assertEqual(self.env()["CARGO_BUILD_BUILD_DIR"], self.build_dir)

    def test_paths_are_remapped(self):
        env = self.env({"RUSTFLAGS": "-C target-cpu=native"})
        self.assertEqual(env["CARGO_ENCODED_RUSTFLAGS"].split("\x1f"), [
            f"--remap-path-prefix={self.program}=/vtium-demo/programs/boing",
            f"--remap-path-prefix={self.build_dir}=/vtium-demo/build",
        ])
        self.assertNotIn("RUSTFLAGS", env)

    def test_refuses_a_checkout_with_no_toolchain_pin(self):
        os.remove(os.path.join(self.src, "rust-toolchain.toml"))
        with self.assertRaisesRegex(boing.BuildError, "rust-toolchain.toml is missing"):
            self.env()

    def test_refuses_a_toolchain_pin_with_no_channel(self):
        with open(os.path.join(self.src, "rust-toolchain.toml"), "w") as f:
            f.write("[toolchain]\nprofile = \"minimal\"\n")
        with self.assertRaisesRegex(boing.BuildError, "names no channel"):
            self.env()


class LockTest(Fixture):
    def test_the_program_lock_names_itself_alone(self):
        boing.check_lock(boing.PROGRAM)

    def test_refuses_a_missing_lock(self):
        os.remove(os.path.join(self.program, "Cargo.lock"))
        with self.assertRaisesRegex(boing.BuildError, "Cargo.lock is missing"):
            boing.check_lock(self.program)

    def test_refuses_a_lock_that_names_a_crate(self):
        with open(os.path.join(self.program, "Cargo.lock"), "a") as f:
            f.write('\n[[package]]\nname = "libc"\nversion = "0.2.180"\n'
                    'source = "registry+https://github.com/rust-lang/crates.io-index"\n')
        with self.assertRaisesRegex(boing.BuildError, "fetches no crate"):
            boing.check_lock(self.program)


class MachineTest(Fixture):
    def write(self, data):
        path = os.path.join(self.tmp, "elf")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_accepts_aarch64(self):
        boing.check_machine(self.write(elf_header(183)))

    def test_refuses_x86_64(self):
        with self.assertRaisesRegex(boing.BuildError, "machine 62, not aarch64"):
            boing.check_machine(self.write(elf_header(62)))

    def test_refuses_32_bit_and_big_endian_and_not_elf(self):
        for data in (elf_header(183, cls=1), elf_header(183, data=2), b"#!/bin/sh\n" + bytes(20), b""):
            with self.assertRaises(boing.BuildError, msg=data[:8]):
                boing.check_machine(self.write(data))


class FakeStage:
    def __init__(self):
        self.files = []

    def file(self, src, rel, component):
        with open(src, "rb") as f:
            self.files.append((rel, component, f.read()))


class BuildTest(Fixture):
    def fake_run(self, machine=183):
        calls = []

        def run(cmd, cwd=None, env=None, check=False):
            calls.append((cmd, cwd, env))
            if cmd[0] == "cargo":
                out = os.path.join(self.build_dir, "aarch64-unknown-linux-gnu", "release")
                os.makedirs(out, exist_ok=True)
                with open(os.path.join(out, "boing"), "wb") as f:
                    f.write(elf_header(machine))
        return run, calls

    def test_fetches_the_sysroot_then_runs_cargo(self):
        run, calls = self.fake_run()
        binary = boing.build(self.src, self.build_dir, self.program, run=run)
        self.assertEqual(binary, os.path.join(self.build_dir, "aarch64-unknown-linux-gnu/release/boing"))
        self.assertEqual([c[0] for c in calls], [
            [os.path.join(self.src, "tools/arm/sysroot"), "fetch", "arm64"],
            boing.cargo_command(self.program, self.build_dir),
        ])
        self.assertEqual(calls[0][1], self.src)
        self.assertEqual(calls[1][1], self.program)
        self.assertEqual(calls[1][2]["RUSTUP_TOOLCHAIN"], "1.99.1")

    def test_a_missing_lock_stops_the_build_before_cargo_runs(self):
        os.remove(os.path.join(self.program, "Cargo.lock"))
        run, calls = self.fake_run()
        with self.assertRaises(boing.BuildError):
            boing.build(self.src, self.build_dir, self.program, run=run)
        self.assertEqual(calls, [])

    def test_a_binary_for_another_machine_stops_the_build(self):
        run, _ = self.fake_run(machine=62)
        with self.assertRaisesRegex(boing.BuildError, "not aarch64"):
            boing.build(self.src, self.build_dir, self.program, run=run)


    def test_stages_the_binary_and_its_licence(self):
        run, _ = self.fake_run()
        stage = FakeStage()
        boing.stage(stage, self.src, self.build_dir, lambda rel: f"component of {rel}", self.program, run)
        with open(os.path.join(self.program, "LICENSE"), "rb") as f:
            licence = f.read()
        self.assertEqual(stage.files, [
            ("usr/lib/vtium-demo/boing", "component of usr/lib/vtium-demo/boing", elf_header(183)),
            ("usr/share/licenses/vtium-demo-boing/LICENSE",
             "component of usr/share/licenses/vtium-demo-boing/LICENSE", licence),
        ])


class X86Test(Fixture):
    """The VM flavour's root is for x86_64, and its Boing Ball too."""

    def fake_run(self, machine):
        calls = []

        def run(cmd, cwd=None, env=None, check=False):
            calls.append((cmd, cwd, env))
            if cmd[0] == "cargo":
                out = os.path.join(self.build_dir, "x86_64-unknown-linux-gnu", "release")
                os.makedirs(out, exist_ok=True)
                with open(os.path.join(out, "boing"), "wb") as f:
                    f.write(elf_header(machine))
        return run, calls

    def test_the_vm_root_builds_it_for_x86_64(self):
        run, calls = self.fake_run(62)
        binary = boing.build(self.src, self.build_dir, self.program, run=run, arch=flavours.AMD64)
        self.assertEqual(binary, os.path.join(self.build_dir, "x86_64-unknown-linux-gnu/release/boing"))
        self.assertEqual(calls[0][0], [os.path.join(self.src, "tools/arm/sysroot"), "fetch", "amd64"])
        self.assertEqual(calls[1][0][calls[1][0].index("--target") + 1], "x86_64-unknown-linux-gnu")
        env = calls[1][2]
        self.assertEqual(env["CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER"],
                         os.path.join(self.src, "tools/arm/x86_64-unknown-linux-gnu-cc"))
        self.assertNotEqual(env.get("CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER"),
                            os.path.join(self.src, "tools/arm/aarch64-unknown-linux-gnu-cc"))

    def test_an_aarch64_binary_stops_the_vm_roots_build(self):
        run, _ = self.fake_run(183)
        with self.assertRaisesRegex(boing.BuildError, "machine 183, not x86_64"):
            boing.build(self.src, self.build_dir, self.program, run=run, arch=flavours.AMD64)


class DemoTest(Fixture):
    def test_stage_root_builds_the_program_in_its_inputs_folder(self):
        calls = []
        stage = mock.Mock(root="/work/root")
        root_pins = {rootfs.TARBALL: "tarball", **{name: name for name in rootfs.PACKAGES}}
        with mock.patch.object(demo.fetch, "fetch"), mock.patch.object(rootfs, "unpack_tarball"), \
                mock.patch.object(rootfs, "install_package"), mock.patch.object(demo, "stage_tree"), \
                mock.patch.object(rootfs, "stage_locales"), mock.patch.object(demo.reviewfonts, "stage"), \
                mock.patch.object(demo, "stage_fonts"), mock.patch.object(demo, "stage_from_vtium_source"), \
                mock.patch.object(demo.frames, "stage_video"), \
                mock.patch.object(rootfs, "stage_guest", return_value={}), \
                mock.patch.object(boing, "stage", lambda *a, **k: calls.append((a, k))):
            demo.stage_root(stage, self.src, "TREE", {}, root_pins, "/work/inputs", "/out/downloads",
                            [("usr/lib/vtium-demo/boing", "vtium-demo-boing")], {})
        self.assertEqual(len(calls), 1)
        (staged, src, build_dir, classify), kwargs = calls[0]
        self.assertEqual((staged, src, build_dir), (stage, self.src, "/work/inputs/vtium-demo-boing"))
        self.assertEqual(kwargs, {"arch": flavours.ARM64})
        self.assertEqual(classify("usr/lib/vtium-demo/boing"), "vtium-demo-boing")

    def test_stage_root_builds_it_for_the_vm_roots_machine(self):
        calls = []
        stage = mock.Mock(root="/work/root")
        root_pins = {rootfs.TARBALL: "tarball", **{name: name for name in rootfs.all_packages()}}
        with mock.patch.object(demo.fetch, "fetch"), mock.patch.object(rootfs, "unpack_tarball"), \
                mock.patch.object(rootfs, "install_package"), mock.patch.object(demo, "stage_tree"), \
                mock.patch.object(rootfs, "stage_locales"), mock.patch.object(demo.reviewfonts, "stage"), \
                mock.patch.object(demo, "stage_fonts"), mock.patch.object(demo, "stage_from_vtium_source"), \
                mock.patch.object(demo.frames, "stage_video"), \
                mock.patch.object(rootfs, "stage_guest", return_value={}), \
                mock.patch.object(boing, "stage", lambda *a, **k: calls.append(k)):
            demo.stage_root(stage, self.src, "TREE", {}, root_pins, "/work/inputs", "/out/downloads",
                            [("usr/lib/vtium-demo/boing", "vtium-demo-boing")], {}, flavours.VM)
        self.assertEqual(calls, [{"arch": flavours.AMD64}])

    def test_a_build_error_stops_the_image(self):
        def fail(*_args, **_kwargs):
            raise boing.BuildError("programs/boing/Cargo.lock is missing")
        with mock.patch.object(boing, "stage", fail), redirect_stderr(io.StringIO()) as err, \
                self.assertRaises(SystemExit):
            demo.stage_boing(FakeStage(), self.src, self.tmp, [])
        self.assertEqual(err.getvalue(), "demo: programs/boing/Cargo.lock is missing\n")


WRAPPER = os.path.join(REPO, "guest", "usr", "bin", "vtium-demo-boing")


class WrapperTest(unittest.TestCase):
    """The wrapper, run by the image's own shell where the machine has
    busybox, with the program's path pointed at a fake that prints each
    argument it is given on a line of its own."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        with open(WRAPPER, encoding="utf-8") as f:
            self.text = f.read()
        fake = os.path.join(self.tmp, "boing")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nfor a in \"$@\"; do printf '%s\\n' \"$a\"; done\n")
        os.chmod(fake, 0o755)
        self.wrapper = os.path.join(self.tmp, "vtium-demo-boing")
        with open(self.wrapper, "w") as f:
            f.write(self.text.replace("/" + boing.INSTALL, fake))

    def run_wrapper(self, *args):
        shell = ["busybox", "sh"] if shutil.which("busybox") else ["sh"]
        done = subprocess.run(shell + [self.wrapper, *args], capture_output=True, text=True, check=True)
        return done.stdout.splitlines()

    def test_it_runs_the_staged_program(self):
        self.assertTrue(self.text.startswith("#!/bin/sh\n"))
        self.assertIn(f"exec /{boing.INSTALL} ", self.text)
        self.assertTrue(os.access(WRAPPER, os.X_OK))

    def test_it_passes_half_the_window_when_the_visitor_names_nothing(self):
        self.assertEqual(self.run_wrapper(), ["--fill", "0.5", "--fps", "30"])

    def test_it_passes_the_shell_variant_on(self):
        self.assertEqual(self.run_wrapper("--shell", "6"), ["--fill", "0.5", "--fps", "30", "--shell", "6"])

    def test_the_visitors_arguments_come_after_as_given(self):
        self.assertEqual(self.run_wrapper("--fill", "0.9", "--bell", "two words", ""),
                         ["--fill", "0.5", "--fps", "30", "--fill", "0.9", "--bell", "two words", ""])


class LicencesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.components, cls.rules = demo.read_licences(os.path.join(REPO, "build", "licences.tsv"))

    def classify(self, rel):
        with redirect_stderr(io.StringIO()):
            return demo.classify(self.rules, rel)

    def test_the_program_and_its_licence_are_vtium_demo_boing(self):
        self.assertEqual(self.classify(boing.INSTALL), "vtium-demo-boing")
        self.assertEqual(self.classify(boing.LICENCE), "vtium-demo-boing")
        self.assertEqual(self.components["vtium-demo-boing"],
                         ("MIT", "https://github.com/vtium/vtium-demo/tree/{demo}/programs/boing"))

    def test_the_program_is_staged_where_its_licence_row_names_it(self):
        self.assertEqual(boing.INSTALL, "usr/lib/vtium-demo/boing")
        self.assertIn((boing.INSTALL, "vtium-demo-boing"), self.rules)

    def test_the_guest_stages_the_wrapper_as_vtium_demo(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        stage = demo.Stage(test_root.debian_root(tmp))
        rootfs.stage_guest(stage, os.path.join(REPO, "guest"))
        self.assertEqual(stage.component.get("usr/bin/vtium-demo-boing"), "vtium-demo")
        self.assertNotIn(boing.INSTALL, stage.component)

    def test_vtium_programs_stay_vtium(self):
        self.assertEqual(self.classify("usr/bin/vtium"), "vtium")
        self.assertEqual(self.classify("usr/bin/vtium-config"), "vtium")


class CreditTest(unittest.TestCase):
    def read(self, rel):
        with open(os.path.join(boing.PROGRAM, rel), encoding="utf-8") as f:
            return f.read()

    def test_the_licence_keeps_its_copyright_line(self):
        licence = self.read("LICENSE")
        self.assertTrue(licence.startswith("MIT License\n"))
        self.assertIn("\nCopyright (c) 2026 Aaron Bockelie\n", licence)

    def test_readme_source_and_help_credit_the_original(self):
        flat = " ".join(self.read("README.md").split())
        self.assertIn("Amiga Boing Ball demo by Dale Luck and R. J. Mical of Amiga Corporation", flat)
        self.assertIn("not affiliated with or endorsed by the owners of the Amiga trademark", flat)
        source = self.read("src/main.rs")
        doc = " ".join(line[3:].strip() for line in source.splitlines() if line.startswith("//!"))
        self.assertIn("Tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical (Amiga "
                      "Corporation, first shown at CES in January 1984). Not affiliated with or "
                      "endorsed by the owners of the Amiga trademark.", doc)
        self.assertIn("Tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical (1984).", source)


class ModesTest(unittest.TestCase):
    """The staged program draws its picture 1:1 by default, and the demo's
    wrapper keeps that default."""

    def read(self, rel):
        with open(os.path.join(boing.PROGRAM, rel), encoding="utf-8") as f:
            return " ".join(f.read().split())

    def usage(self):
        source = self.read("src/main.rs")
        start = source.index('const USAGE: &str = "')
        return source[start:source.index('";', start)]

    def test_help_says_1_1_by_default_and_scale_on_request(self):
        usage = self.usage()
        self.assertIn("By default the picture is drawn one pixel per screen pixel", usage)
        self.assertIn("--scale let the terminal scale the picture to --fill of the window", usage)

    def test_readme_says_1_1_by_default_and_scale_on_request(self):
        readme = self.read("README.md")
        self.assertIn("drawn one pixel per screen pixel", readme)
        self.assertIn("`--scale`", readme)

    def test_the_wrapper_passes_no_scale(self):
        with open(WRAPPER, encoding="utf-8") as f:
            command = [line for line in f if line.startswith("exec ")]
        self.assertEqual(len(command), 1)
        self.assertNotIn("--scale", command[0])
        self.assertNotIn("--width", command[0])



THINGS = os.path.join(REPO, "guest", "usr", "share", "vtium-demo", "things-to-try")
PROFILE = os.path.join(REPO, "guest", "etc", "profile")


class ShellTest(unittest.TestCase):
    """The --shell variant: the ball in the upper right, why it works beside
    it, and the visitor's shell in the rows below until they type exit."""

    def flat(self, path):
        with open(path, encoding="utf-8") as f:
            return " ".join(f.read().split())

    def test_help_describes_the_option_and_how_to_leave(self):
        source = self.flat(os.path.join(boing.PROGRAM, "src", "main.rs"))
        start = source.index('const USAGE: &str = "')
        usage = source[start:source.index('";', start)]
        self.assertIn("--shell [ROWS] draw the ball in the upper right, say beside it why this works, "
                      "and run $SHELL (or /bin/sh) in the ROWS rows below", usage)
        self.assertIn("with --shell, typing exit in the shell quits", usage)

    def test_readme_says_how_it_works_and_what_does_not(self):
        readme = self.flat(os.path.join(boing.PROGRAM, "README.md"))
        for words in ("`--shell [ROWS]`", "scroll region (DECSTBM)", "origin mode (DECOM)",
                      "saves the cursor (DECSC)", "restores the cursor (DECRC)", "typing `exit` there ends Boing",
                      "What works:", "What does not:"):
            self.assertIn(words, readme)

    def test_things_to_try_name_it_and_how_to_leave(self):
        things = self.flat(THINGS)
        self.assertIn("vtium-demo-boing [--shell] Tribute to the Amiga Boing Ball demo by Dale Luck "
                      "and R. J. Mical (1984). q stops it. --shell: why it works, and a shell below; "
                      "type exit to leave.", things)

    def test_the_login_shell_exports_its_prompt(self):
        with open(PROFILE, encoding="utf-8") as f:
            self.assertIn("export PS1='\\u@\\h:\\w\\$ '\n", f.read())


if __name__ == "__main__":
    unittest.main()
