"""vtium-demo-boing: the Boing Ball program in programs/boing, built from its
source for the root's machine, aarch64 or x86_64, and installed as
/usr/lib/vtium-demo/boing. The guest's
/usr/bin/vtium-demo-boing runs it with --fill 0.5 --fps 30 before the visitor's own
arguments, so the ball fills half the browser's window.

The program is a tribute to the Amiga Boing Ball demo by Dale Luck and
R. J. Mical (Amiga Corporation, first shown at CES in January 1984), and is
not affiliated with or endorsed by the owners of the Amiga trademark. It
draws the ball live and sends each frame to vtium through the kitty
graphics protocol.

It is built as vtium's own binaries are: for aarch64-unknown-linux-gnu, or
x86_64-unknown-linux-gnu for the VM flavour's root, with the Rust toolchain
vtium's rust-toolchain.toml pins, linked by vtium's tools/arm wrapper for
that target against vtium's bookworm sysroot for its machine. So it needs
only the C library the image already carries, and no Rust target beyond the
one vtium's build needs.

The program uses no crate, so cargo runs with --offline, and with --locked,
so that a Cargo.lock that does not match Cargo.toml stops the build. The
build is reproducible: the source and build folders are remapped to fixed
names, and the binary carries no time.
"""

import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flavours  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PROGRAM = os.path.join(REPO, "programs", "boing")
BINARY = "boing"
INSTALL = "usr/lib/vtium-demo/boing"
LICENCE = "usr/share/licenses/vtium-demo-boing/LICENSE"

# The names the source and build folders take in the binary, in place of
# this machine's paths.
REMAP_SOURCE = "/vtium-demo/programs/boing"
REMAP_BUILD = "/vtium-demo/build"

# rust-toolchain.toml's channel line, which ci.yml reads the same way.
CHANNEL_LINE = re.compile(r'^channel = "([^"]+)"$', re.M)


class BuildError(Exception):
    pass


def toolchain(src):
    """The Rust toolchain vtium's rust-toolchain.toml in src pins."""
    path = os.path.join(src, "rust-toolchain.toml")
    try:
        with open(path, encoding="utf-8") as f:
            found = CHANNEL_LINE.search(f.read())
    except FileNotFoundError:
        raise BuildError(f"{path} is missing, so the toolchain vtium builds with is unknown") from None
    if not found:
        raise BuildError(f"{path} names no channel")
    return found.group(1)


def check_lock(program):
    """Stops the build unless program has a Cargo.lock that names the
    program's own package and no other, so that cargo needs no crate."""
    path = os.path.join(program, "Cargo.lock")
    try:
        with open(path, encoding="utf-8") as f:
            lock = f.read()
    except FileNotFoundError:
        raise BuildError(f"{path} is missing; the build runs with --locked and needs it") from None
    packages = re.findall(r'^\[\[package\]\]\nname = "([^"]+)"', lock, re.M)
    if packages != [BINARY]:
        raise BuildError(f"{path} names the packages {packages}, not {BINARY} alone; "
                         "the build runs with --offline and fetches no crate")


def cargo_command(program, build_dir, arch=flavours.ARM64):
    """The cargo command that builds program for arch's target in
    build_dir."""
    return [
        "cargo", "build", "--release", "--locked", "--offline",
        "--manifest-path", os.path.join(program, "Cargo.toml"),
        "--target", arch.triple, "--target-dir", build_dir,
    ]


def cargo_env(src, program, build_dir, base, arch=flavours.ARM64):
    """The environment cargo_command runs in: base, with vtium's toolchain,
    vtium's linker wrapper for arch's target, the build folder for cargo's
    intermediate files too, and the path remapping."""
    env = dict(base)
    env["RUSTUP_TOOLCHAIN"] = toolchain(src)
    linker = "CARGO_TARGET_" + arch.triple.upper().replace("-", "_") + "_LINKER"
    env[linker] = os.path.join(src, "tools", "arm", f"{arch.triple}-cc")
    env["CARGO_BUILD_BUILD_DIR"] = build_dir
    # The flags go to rustc as they are, and outrank any RUSTFLAGS and
    # any rustflags a cargo configuration file sets.
    env["CARGO_ENCODED_RUSTFLAGS"] = "\x1f".join([
        f"--remap-path-prefix={program}={REMAP_SOURCE}",
        f"--remap-path-prefix={build_dir}={REMAP_BUILD}",
    ])
    env.pop("RUSTFLAGS", None)
    return env


def check_machine(path, arch=flavours.ARM64):
    """Stops the build unless path is a 64-bit little-endian ELF file for
    arch's machine."""
    with open(path, "rb") as f:
        head = f.read(20)
    if len(head) < 20 or head[:4] != b"\x7fELF" or head[4] != 2 or head[5] != 1:
        raise BuildError(f"{path} is not a 64-bit little-endian ELF file")
    machine = int.from_bytes(head[18:20], "little")
    if machine != arch.em:
        raise BuildError(f"{path} is built for ELF machine {machine}, not {arch.triple.split('-')[0]} ({arch.em})")


def build(src, build_dir, program=PROGRAM, run=subprocess.run, arch=flavours.ARM64):
    """Builds program for arch in build_dir, with the toolchain and the
    sysroot for arch of the vtium checkout src, and gives the binary's
    path."""
    check_lock(program)
    env = cargo_env(src, program, build_dir, os.environ, arch)
    run([os.path.join(src, "tools", "arm", "sysroot"), "fetch", arch.debian], cwd=src, check=True)
    run(cargo_command(program, build_dir, arch), cwd=program, env=env, check=True)
    binary = os.path.join(build_dir, arch.triple, "release", BINARY)
    check_machine(binary, arch)
    return binary


def stage(stage, src, build_dir, classify, program=PROGRAM, run=subprocess.run, arch=flavours.ARM64):
    """Builds the program for arch, and stages it as INSTALL and its
    licence text as LICENCE. classify gives each path its component, from
    build/licences.tsv's rows."""
    stage.file(build(src, build_dir, program, run, arch), INSTALL, classify(INSTALL))
    stage.file(os.path.join(program, "LICENSE"), LICENCE, classify(LICENCE))
