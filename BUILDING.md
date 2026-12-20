# Build the VTium demo

Each release uses the same vtium tag for two ARM64 browser images and one x86-64 virtual machine. To try a published build, follow the [login instructions](README.md#your-first-login).

- [Requirements](#requirements) and [source selection](#choose-the-source)
- [Run the browser demo locally](#run-the-browser-demo-locally)
- [Build and boot the VM](#build-and-boot-the-vm)
- [Reproduce the downloads](#reproduce-the-downloads)
- [Check a change](#check-a-change)
- [Guest files and fonts](#guest-files-and-fonts)
- [Browser runtime](#browser-runtime)
- [Release workflow](#release-workflow)

## Requirements

Run the commands from the top of a vtium-demo checkout on x86-64 Linux. Run the builder as an ordinary user. The first build downloads Debian packages, fonts, and Rust dependencies. Run `make help` to list the targets.

| Task | Tools |
|---|---|
| Build a guest filesystem | GNU Make, Python 3, Git, curl, GnuPG, gzip, tar, xz, sha256sum, binutils, Clang, pkg-config, tic, FFmpeg, and FontForge |
| Compile vtium | Rust and Cargo from the selected vtium checkout’s `rust-toolchain.toml`. Add `aarch64-unknown-linux-gnu` for the browser images. |
| Build and check browser images | `mkfs.erofs` and `fsck.erofs` from erofs-utils. The build fetches the target libraries with [vtium’s sysroot tools](https://github.com/vtium/vtium/tree/main/tools/arm). |
| Write the VM disk | mtools and `mkfs.ext4` from e2fsprogs 1.47.1 or later with libarchive support for tar input |
| Package and boot the VM | `qemu-img`, `debugfs` from e2fsprogs, and `qemu-system-x86_64` |
| Run `make check` | `unshare` from util-linux, unprivileged user namespaces, and subordinate IDs in `/etc/subuid` and `/etc/subgid`. The browser image checks also build host binaries. |

For the host build, CI installs the development packages for libudev, libxkbcommon, libsystemd, and libseat. The Cullet Mono font files must match vtium’s pinned hashes. If FontForge produces different bytes, check the version and build steps in [ci.yml](.github/workflows/ci.yml).

## Choose the source

The examples assume a [vtium checkout](https://github.com/vtium/vtium) next to this repository. Choose one source argument for `make image`, `make vm`, or `make check`.

| Argument | Source |
|---|---|
| `VTIUM=../vtium` | Local files, including edits to the checkout |
| `TAG=TAG` | A published release tag. Replace the second `TAG` with the full tag, including the leading `v`. |
| `COMMIT=SHA` | A commit from the vtium repository. Replace `SHA` with the full 40-character lowercase commit ID. |

The builder caches clones in `OUT/src`. Each use checks that the clone is clean and points to the requested commit. For release tags, Git verifies the SSH signature against [allowed_signers](build/allowed_signers). Older OpenPGP tags require the public key whose fingerprint appears as `vtium-key` in [pins.tsv](build/pins.tsv).

`OUT` holds downloads, Cargo output, images, and test results. The default is `out/`, or `/data/1/cargo/vtium/vtium-demo` on hosts with the `/data/1/cargo` build volume. Use a separate `OUT` per checkout. To choose another directory, pass the same `OUT=DIR` to every step.

## Run the browser demo locally

Build both images from the same source, then collect their release files and serve the site.

```sh
make image VTIUM=../vtium
make image VTIUM=../vtium FLAVOUR=gpu
make release-files
make site
make serve
```

Open [localhost:8000](http://localhost:8000/). To compare renderers, open [the CPU image](http://localhost:8000/?gpu=0) and [the GPU image](http://localhost:8000/?gpu). Press Ctrl+C in the server terminal to stop it.

`make release-files` replaces `OUT/release` with the two images, `licences-debian.tsv`, `licences-gpu.tsv`, and `SHA256SUMS`. The checksum file must list exactly the four other files.

### Use an existing release

To work on the page without compiling vtium, download the [release assets](https://github.com/vtium/vtium-demo/releases) with the GitHub CLI. Set `TAG` to the published demo tag and use an empty directory for the files.

```sh
gh release download "$TAG" -R vtium/vtium-demo -D release-input
make site IMAGE=release-input VTIUM_TAG="$TAG"
make serve
```

To include download links, add `VM=release-input VM_RELEASE="$TAG"` to `make site`. The directory must then contain the OVA, the QEMU zip, and `SHA256SUMS-vm`. The site checks both downloads against that list and compares the VM’s vtium commit with the browser build. The links point to GitHub Releases.

### Serve the files

[build/pages.py](build/pages.py) checks the release files, fetches unkernel, and assembles the font packages. The build checks the runtime’s release, ABI, kernels, and npm package against [unkernel.tsv](build/unkernel.tsv). A failed input check leaves the existing site intact.

The output directory defaults to `OUT/site`. Set `SITE=DIR` for both `make site` and `make serve` to change it. The server listens on 127.0.0.1 and accepts `PORT=NUMBER`. Another static server must support HTTP Range requests.

The images under `image/` and packages under `apt/` can also come from a separate host. Copy both directories there and set `LARGE_FILES=https://host.example/path/` on `make site`, including the trailing slash. Configure CORS and Cross-Origin-Resource-Policy for the page’s origin. The site still includes local copies.

## Build and boot the VM

```sh
make vm VTIUM=../vtium
make vm-boot
make vm-files
make vm-boot-files
```

`make vm` writes `OUT/vtium-demo-vm-x86_64.img`, a sparse 2 GiB BIOS disk. To build just the guest filesystem, run `make image FLAVOUR=vm VTIUM=../vtium`. The resulting tar archive needs a kernel and boot loader before it can boot.

[build/vm.py](build/vm.py) installs Syslinux and Debian’s generic amd64 kernel. The disk starts with a master boot record and two partitions.

| Label | Filesystem | Contents |
|---|---|---|
| `VTIUMBOOT` | 64 MiB FAT starting at 1 MiB | Boot loader, configuration, kernel, initial RAM filesystem (initramfs), and `licences.tsv` |
| `vtiumroot` | Writable ext4 on the remaining space | Debian, vtium, and the same kernel modules as the initramfs |

[build/vm-init](build/vm-init) loads the disk, display, input, and network drivers with BusyBox `modprobe`. The initramfs uses a fixed driver list because it has no udev. The script finds the root partition by UUID, mounts it, and starts `/sbin/init`.

`make vm-files` converts the disk with `qemu-img`. Both packages specify four CPUs and 2 GiB of memory.

| File in `OUT` | Contents |
|---|---|
| `vtium-demo-vm-x86_64.ova` | A [machine description](build/vm.ovf.in), SHA-256 manifest, and streamOptimized VMDK. The VM uses SATA, VMware SVGA, and an Intel e1000 network adapter. |
| `vtium-demo-vm-x86_64-qemu.zip` | Compressed qcow2 disk, [startup scripts and instructions](vm/), `licences.tsv` for the root filesystem, and `licences-boot.tsv` for the boot partition |

The QEMU scripts use a q35 machine with virtio storage, user networking, and `virtio-vga`. The PS/2 VMware mouse is available when vtium starts. A USB tablet can appear too late for this guest to detect it. For GPU rendering on Linux, use `./run-qemu.sh start --gl` with QEMU’s GTK display and virglrenderer.

## Reproduce the downloads

Open **Should I trust this VM?** on the [launch page](https://vtium.github.io/vtium-demo/#vm) for the exact commits, base image digest, Debian snapshot, and commands. Use the indicated vtium-demo commit as well as the vtium version. Both commit IDs appear in the guest’s license list.

The builder sorts tar entries by path and uses `SOURCE_DATE_EPOCH` for timestamps. The default is the vtium commit time. The VM build fixes the FAT serial number, filesystem UUIDs, ext4 directory hash seed, and VMDK content ID.

Tool versions also affect the output. FFmpeg can encode the same frame differently across releases. Different versions of mtools, `qemu-img`, or zlib can produce different disk or archive bytes.

For a byte comparison, follow **Write the virtual machine's disk and downloads** in [ci.yml](.github/workflows/ci.yml). CI builds the tar archive on the runner, then runs `build/vm.py` inside the Debian 13 container pinned by `VM_TOOLS`. The container installs its tools from the same Debian snapshot as the guest. CI writes the disk, OVA, and zip twice and compares each pair before generating `SHA256SUMS-vm`.

With `OUT=out` and the published checksum file in the checkout, compare the two downloads from inside the output directory.

```sh
(cd out && sha256sum -c ../SHA256SUMS-vm)
```

## Check a change

Start with the offline tests. They exercise the builder, guest scripts, launch page, and release logic without compiling vtium.

```sh
make test
```

Some tests skip when a tool is missing, including Node.js, GnuPG, BusyBox, dash, FFmpeg, erofs-utils, cpio, mtools, or `qemu-img`. To see each skip and its reason, run `python3 -E -s -m unittest discover -s tests -v`.

### Image checks

```sh
make check VTIUM=../vtium
make check VTIUM=../vtium FLAVOURS=vm
```

The first command checks both browser images. Set `FLAVOURS=debian` or `FLAVOURS=gpu` to check one. [tests/check](tests/check) stages each image in two directories under `OUT/check` and compares the results byte for byte. Both builds share Cargo output, so this tests repeatable assembly and packaging.

[tests/check_image.py](tests/check_image.py) reads the packed image and checks its contents.

- Every binary must match the target architecture. The checks cover owners, permissions, startup commands, and the programs each guest needs.
- The locale scripts and review files must match vtium’s source. The tests exercise keyboard selection and check the welcome screen’s files and links.
- `vtium check-config` validates the guest configuration. As the demo user, `vtium config fonts` must find the default font set and its layers.
- The apt indexes must match Debian’s signed metadata. The font download list must match the package sizes and paths. License records and source links must cover the installed files.
- The GPU and VM images must contain the libraries vtium loads by name, their backends, and their dependencies.
- The VM must start two consoles and pass `visudo -c` with the installed sudo rules.

[tests/inroot](tests/inroot) runs the configuration checks in a disposable filesystem copy inside a user namespace. For ARM64 images on x86-64, the checks use host builds of vtium, its font helper, and vtium-config. The VM checks use the guest binaries and libraries.

### Boot checks

[tests/boot_vm.py](tests/boot_vm.py) sends keys and mouse input through QEMU’s machine protocol. The tests run in snapshot mode and save serial logs and screenshots.

| Command | What boots | Results under `OUT` |
|---|---|---|
| `make vm-boot` | The raw disk on virtio | `vm-boot/` |
| `make vm-boot-files` | The OVA’s VMDK on SATA after manifest verification, then the zip’s qcow2 through the bundled shell script | `vm-boot-ova/` and `vm-boot-zip/` |

Each run checks login, the welcome image and layout, passwordless sudo, zoom in both directions, CJK text, color emoji, and the second console. The OVA check uses QEMU’s virtio display. Import into VirtualBox or VMware and startup on Windows still need separate manual checks.

QEMU uses KVM when available and falls back to software emulation with TCG. Set `ACCEL=kvm` or `ACCEL=tcg` for the raw disk or VMDK. The zip’s script picks its own accelerator. To exercise a smaller window, run `make vm-boot-files SIZE=1280x720`.

## Guest files and fonts

[build/flavours.py](build/flavours.py) defines the three guest filesystems. All use Debian 13 (trixie-slim) with BusyBox init and a vtium build that includes `images`, `bidi`, and `filters`.

| `FLAVOUR` | Output from `make image` | Rendering |
|---|---|---|
| `debian` (default) | `vtium-demo-debian-aarch64.erofs` | CPU. The `scroll-pan` feature renders rows ahead of a scroll. |
| `gpu` | `vtium-demo-gpu-aarch64.erofs` | Mesa’s virgl driver sends commands through virtio-gpu to WebGL2. The guest disables the extra framebuffer output to avoid rendering twice. |
| `vm` | `vtium-demo-vm-x86_64.tar` | Like `gpu`, this build enables `gpu` and `HWACCEL=on`. vtium falls back to the CPU when the virtual hardware lacks acceleration. |

### Inputs and packaging

[build/demo.py](build/demo.py) invokes vtium’s `make install-tree` with `INSTALL_TARGET=aarch64-unknown-linux-gnu` or `INSTALL_TARGET=x86_64-unknown-linux-gnu`. Older ARM builds use the `X86_TARGET` compatibility path. [build/review.mk](build/review.mk) adds the `specimens` program when the review uses a test card.

| Source | What it controls |
|---|---|
| [build/root.tsv](build/root.tsv) | Debian base archives, packages, kernel, and snapshot. The VM uses `:amd64` rows and shares architecture-independent packages with the browser images. |
| [build/pins.tsv](build/pins.tsv) | Font archives and the legacy release key fingerprint |
| [build/licences.tsv](build/licences.tsv) | License and source rules for packages, generated files, and files from both repositories |
| [guest/](guest/) | Startup scripts, accounts, console configuration, welcome screen, and demo commands |
| [guest-vm/](guest-vm/) | VM overrides, including the second console, sudo policy, and DHCP client script |

[build/fetch.py](build/fetch.py) verifies SHA-256 digests and rejects archive writes through unsafe links. [build/resolve](build/resolve) reads package versions and hashes from the snapshot after checking Debian’s signature.

[build/root.py](build/root.py) unpacks the base filesystem, adds packages, and updates dpkg’s database without running guest maintainer scripts. A package with maintainer scripts needs an explicit first-install rule. For example, the builder sets `/etc/sudoers` to mode 0440 and keeps the scripts for later upgrades. Only the VM’s `/usr/bin/sudo` keeps its setuid bit. Neither browser image includes sudo.

The build runs code from the vtium checkout and uses the Terminus release’s Python utilities to generate console fonts. The VM build also runs the installer from the pinned Syslinux package.

Each guest lists the component, version, license, and source of each file in `/usr/share/vtium-demo/licences.tsv`. Debian source links use the exact source package version, which can differ from the binary version. Missing license records stop the build. The site publishes source links in `sources.html` and checks that GPL and LGPL components have HTTPS source URLs.

### Startup and display

BusyBox runs [rcS](guest/etc/init.d/rcS) before starting vtium. In the browser, unkernel supplies the boot environment and a single console. [set-lang](guest/usr/lib/vtium-demo/set-lang) reads `vtium.demo.lang` from the kernel command line and sets the keyboard layout and locale. The fallback is `us` and `C.UTF-8`.

The VM mounts its own system filesystems and configures `eth0` by DHCP. Its [init table](guest-vm/etc/inittab) starts vtium on tty1 and tty2 with `--no-switchvt`. The first console stays active at boot.

The default look sets only the size, so vtium uses `cullet-mono` with Symbols Nerd Font Mono, Noto Color Emoji, and GNU Unifont. The [browser configuration](guest/etc/vtium/vtium.conf) uses 14 points. The [VM configuration](guest-vm/etc/vtium/vtium.conf) uses 13 points to fit the welcome screen at 1280×720. Both preserve enough cell width for Unifont’s eight-pixel glyphs.

The login shell runs [welcome](guest/usr/lib/vtium-demo/welcome), also available as `~/welcome`. The welcome, [video player](assets/README.md), and [Boing Ball](programs/boing/README.md) all use the kitty graphics protocol.

### Optional review fonts

[vtium-review](guest/usr/bin/vtium-review) uses copies of vtium’s review pages and font sets. The guest includes the Terminus console fonts and Monoid Nerd Font Mono. The [font list](guest/usr/share/vtium-demo/review-fonts.tsv) maps the remaining Arch Linux paths to seven Debian packages, about 161 MB installed.

When a visitor agrees to the download, the [font service](guest/usr/lib/vtium-demo/review-fonts-service) accepts `install TAG` through `/run/vtium-demo/review-fonts`. Only root and the demo group can write to that pipe. The tag identifies the request in `review-fonts.status`.

The service installs only the listed packages, rewrites paths in the copied font sets, and activates the fonts in `/etc/vtium/batch.d/vtium-review.conf`. A SIGHUP tells vtium to reload them.

Without the download, `acceptance-outline`, `acceptance-bitmap`, and `acceptance-large` use `noto-scripts`, `terminus`, and `terminus-large` respectively. Run `vtium-review --frits` to list font sets and missing files.

## Browser runtime

The [launch page](page/) reads `site.json` to locate the kernel, guest images, and optional VM downloads. [choose.js](page/choose.js) selects the renderer, CPU count, and storage backend.

| Query | Effect |
|---|---|
| `?gpu=0` | Boot the CPU image. |
| `?gpu` | Boot the GPU image even if WebGL2 is unavailable. vtium can fall back to CPU rendering. |
| `?cpus=N` | Request 1 to 16 CPUs, limited by the device’s reported threads. |
| `?worker=0` | Run one CPU on the page’s main thread. |
| `?net=0` | Disable guest networking, including font downloads. |

### Threads and storage

With cross-origin isolation, unkernel runs in a Web Worker and uses shared memory for input and frames. The default is up to four CPUs. If the multiprocessor kernel fails to load, the page retries with one CPU. If the default worker fails to start or stays silent for 20 seconds, the page retries on the main thread.

`make serve` sends `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp`. On GitHub Pages, the [service worker](page/coi-sw.js) adds these headers and the page reloads once. An embedded demo needs isolation on the enclosing page too. To test the service worker locally with `OUT=out`, run `python3 build/serve.py --directory out/site --no-isolation`.

unkernel mounts the compressed, read-only EROFS image labeled `kwroot` under a writable overlay. The data disk name starts with `vtium-demo-` followed by the first 16 hexadecimal digits of the image’s SHA-256. Changes to an older image therefore can’t hide files in a new one.

The worker uses the browser’s origin private file system (OPFS). The main thread uses IndexedDB. A Web Lock gives one tab access to each disk. If the lock or storage is unavailable, the tab runs with temporary changes only.

### Download estimates and apt

unkernel reads the image in ranges as Linux requests files. The page estimates first-visit traffic from the runtime size and measured transfers through the welcome screen. [build/boot.tsv](build/boot.tsv) records the measurements and commits. Repeat the measurements after changes to the fonts or boot sequence.

To repeat the measurement, open a fresh browser profile with `?worker=0`. Read `window.vtiumDemo.read.root` once the byte count settles at login and again after the welcome. Repeat with `?gpu&worker=0`. Browser caching of range requests varies between visits.

[build/mirror.py](build/mirror.py) stages Debian’s signed `InRelease`, the arm64 and architecture-independent indexes, and the seven review packages under `apt/debian/`. The build checks each index against `InRelease`, then checks package paths, versions, hashes, and dependencies. All guests ship with apt lists already populated.

The page routes HTTP requests for `deb.debian.org` to that local copy. The indexes describe the whole distribution, so apt can list packages that the site can’t supply. The VM instead contacts the Debian snapshot directly and uses the amd64 and architecture-independent indexes. Both use Debian’s archive keyring.

## Release workflow

[ci.yml](.github/workflows/ci.yml) runs on pull requests and pushes to `main`. CI lints the scripts, runs `make test` and Boing’s Rust tests, and checks both browser images against `VTIUM_TAG`. Changes matching `VM_PATHS` also trigger the VM build and boot checks. Manual and release builds always include the VM. The `vtium-demo-vm-boot` artifact contains the boot logs and screenshots.

[release.yml](.github/workflows/release.yml) checks daily for the newest published vtium tag, including prereleases. The `vtium-release` event and a manual run can also start the workflow. Scheduled runs skip tags that already have a demo release.

1. CI checks all three guest filesystems and compares the release builds with the tested images. QEMU boots both VM packages. The workflow checks browser images without booting them.
2. GitHub signs build provenance attestations for the VM downloads. The release uses the vtium tag and prerelease status and includes the browser and VM files with separate checksums.
3. The Pages job assembles and deploys the [launch page](https://vtium.github.io/vtium-demo/). Scheduled and event runs deploy only if the release is newer than the live version or no version is present. A manual build of a new tag deploys that tag.

To refresh the launch page after a documentation or browser change, name a published demo tag. The workflow checks the release files and reuses them. The VM downloads and browser disk images stay unchanged. Choose the tag carefully because a manual run can replace a newer page.

```sh
gh workflow run release.yml -R vtium/vtium-demo --ref main -f tag=v0.1.0-alpha.17
```

If a maintainer published the downloads after an Actions upload failed, that maintainer runs the refresh. The demo tag must have a verified signature. The workflow checks both VM attestations against the commit that the tag names. In either case, the original publisher must have uploaded both checksum files before publication.

To publish a preview, a maintainer can run the following command with a full vtium commit ID in `SHA`. This replaces the live demo and the rolling `preview` prerelease, including its VM downloads.

```sh
gh workflow run release.yml -R vtium/vtium-demo -f commit="$SHA"
```

A run accepts either a tag or a commit. The preview page uses `git describe` to identify the build. [build/versions.py](build/versions.py) compares the live version with subsequent tags. See [ADR-1511](https://github.com/vtium/vtium/blob/main/docs/architecture/project/ADR-1511-a-demo-image-built-from-each-release-s-tree-boots-into-vtium-and-the-vtium-demo-repository-s-page-boots-it-in-a-browser.md) for the design decisions.
