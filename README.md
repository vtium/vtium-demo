# VTium demo

vtium-demo builds the demo of [vtium](https://github.com/vtium/vtium), a terminal that runs on a Linux virtual terminal (VT) in place of the login prompt. The demo is a small Linux system that boots straight into vtium, so you can try vtium without installing it.

The demo runs in your browser on [unkernel](https://github.com/pithings/unkernel), a tool that runs Linux compiled to WebAssembly. vtium-demo uses unkernel as that tool, and vtium does not depend on it. unkernel runs programs built for 64-bit ARM (aarch64), so the demo carries vtium's aarch64 build.

vtium's decision record ADR-1511, in vtium's `docs/architecture/project/`, describes the demo: what the image carries, how each vtium release rebuilds it, and how the page runs it.

## What the image holds

The builder makes one file, `vtium-demo-aarch64.cpio.gz`. It is an initramfs: a gzip-compressed cpio archive that the kernel unpacks into memory at boot, so the demo needs no disk image. unkernel's kernel unpacks gzip only. The image holds:

- vtium's install tree for aarch64, as vtium's `make install-tree` stages it, with the features `images`, `bidi`, `filters` and `scroll-pan`. With `scroll-pan`, vtium draws rows ahead of a scroll and moves them into place, rather than drawing each scroll's rows again (vtium's ADR-1310 D6), at about 4.6 MB more of vtium's memory in the demo (see "The launch page");
- busybox, which serves as init, login and the basic commands, and bash;
- the C library and the other shared libraries vtium and bash need, from Debian 12 (bookworm);
- xkb's keyboard layouts, and the locale data of `C.UTF-8` and of the locales vtium's locale mode scripts switch to;
- the Noto fonts those scripts' font sets name, for Arabic, Hebrew, Japanese and the scripts of India, with Noto Sans Mono and Noto Color Emoji, and a list that makes the fonts active for vtium;
- two NASA photographs to show as images, and vtium's locale mode scripts, in `/usr/share/vtium-demo`;
- the pages and guides of vtium's VT review, from vtium's `tools/vt`, in `/usr/share/vtium-demo/review`;
- `guest/`, the files of the guest system itself: busybox init's table, which starts one vtium, the start script `rcS` and the stop script `rcK`, a user `demo` with no password, and what the demo shows:
  - `/etc/vtium/vtium.conf`, whose looks use the demo's own font sets in `/etc/vtium/fonts` and vtium's Terminus. The demo's sets draw every script the image has a font for, and leave out the Nerd Fonts icons that vtium's own sets add, since the image carries no Nerd Fonts file. So `vtium check-config` finds no font missing.
  - `/usr/lib/vtium-demo/welcome`, which `/etc/profile` runs at each login. It clears the screen and shows a title in letters of double size, a picture of the Earth beside a greeting in twelve languages, a few lines on what vtium is, drawn with the text effects they name, and the things to try from `/usr/share/vtium-demo/things-to-try`: the picture gallery, the looks in `vtium-config tui`, the font sets, the locale mode scripts and the review. `vtium-demo-help`, the last thing to try, runs the welcome again, so a visitor can see the list once a command has filled the screen. The first font set, `cullet-scripts`, has a font for each greeting's script. The welcome sends the picture in the kitty graphics protocol, as `vtium-gallery` does. vtium removes a picture only when the whole screen is erased, and busybox's `clear` erases from the top left corner down, so `/etc/profile` makes `clear` erase the whole screen.
  - `/usr/lib/vtium-demo/set-lang`, which `rcS` runs before vtium starts. The launch page puts the browser's language on the kernel command line as `vtium.demo.lang=`, such as `vtium.demo.lang=de-AT`. When one of vtium's locale mode scripts is for that language, `set-lang` writes the script's keyboard layout into vtium.conf and its locale into `/etc/locale.conf`, which `/etc/profile` reads. Any other language gets the layout `us` and `C.UTF-8`.
  - `vtium-review`, which runs vtium's acceptance pass in the image, as `make vt-accept` runs it on a machine with VTs, and the guides that need no sudo, systemd, Python, VT or vtium checkout. `vtium-review guides` says what each other guide needs. The pages that switch to vtium's `acceptance-outline`, `acceptance-bitmap` and `acceptance-large` font sets, whose fonts the image lacks, switch to the demo's `noto-scripts`, `terminus` and `terminus-large` instead.
- a licence list, `/usr/share/vtium-demo/licences.tsv`, which names every file's licence and where its source is, and Debian's licence texts in `/usr/share/common-licenses`, which the packages' copyright files refer to.

unkernel's kernel has no VTs, so init starts one vtium without a VT, and vtium runs on a VT of its own making.

## The Debian root

ADR-1511 moves the demo to a Debian 13 (trixie) root that unkernel reads in pieces, and `make image FLAVOUR=debian` builds that root as `vtium-demo-debian-aarch64.erofs`. The file is an [EROFS](https://docs.kernel.org/filesystems/erofs.html) file system, a compressed read-only Linux file system, labelled `kwroot`. unkernel's base initramfs, which unkernel's kernel carries, mounts a disk with that label as the read-only lower layer of its overlay root, and runs the disk's `/sbin/init`. The launch page boots the root by default, and the CPU image stays as it is until ADR-1511's later slices retire it. The GPU flavour is a Debian root too, the same root with trixie's Mesa (see "The GPU root"). The root holds:

- Debian's own trixie-slim root for arm64, which the official `debian:trixie-slim` image is made from, with apt and dpkg and 78 packages. The setuid and setgid bits are dropped from its programs, so no program in the root raises its privileges.
- busybox from trixie's `busybox-static`, which serves as init through `/usr/sbin/init`, and vtium's keyboard library `libxkbcommon0` with the layouts of `xkb-data`. The builder unpacks each of the three packages whole and records it in dpkg's database, as dpkg records a package it installs, so dpkg and apt know them. No maintainer script runs, and a package that has one stops the build. The trigger `libxkbcommon0` activates stays pending, so the guest's next dpkg run updates the loader's cache.
- the locale data of the locale mode scripts' locales, from trixie's `locales-all`;
- vtium's install tree, the fonts, the pictures, the review's files, the video and the Boing Ball, as in the CPU image;
- `guest/`, the files of the guest system. Its `/etc/profile` and `/etc/hostname` replace Debian's. The demo's users and groups join Debian's account files, and Debian's own lines stay as they are. busybox's init runs the same `rcS` as in the CPU image, which finds unkernel's layer on this root and does what unkernel's guest/README.md, "Adding a distro", asks of a distribution's init: it runs the layer's `/usr/lib/kw/rc`, which mounts `/dev/pts` and `/dev/shm` and names the machine, its `welcome`, which writes what the base says about the root to the console, and its `net`, which brings up the network while the boot goes on. The base has mounted `/dev`, `/proc`, `/sys`, `/run`, `/tmp` and the data disk `/data` before, so `rcS` mounts nothing there. At poweroff `rcK` runs the layer's `shutdown`, which leaves the data disk clean.
- `/usr/lib/kw-distro`, which names the root `vtiumdemo` for unkernel's base, and `/usr/lib/kw-image`, the image's id, made of the vtium and vtium-demo commits. The base keeps the visitor's changes to the root in `/data/distros/vtiumdemo` on the data disk, and keeps none for a root without a name.
- apt's lists for the site's copy of Debian (see "The site's copy of Debian"): trixie's `InRelease` and its `Packages` indexes for arm64 and for all architectures, unpacked, in `/var/lib/apt/lists`, where `apt-get update` would leave them, and a `debian.sources` in place of Debian's that names only that suite and component. So apt in the guest knows the packages with no `apt-get update`.
- the fonts the review's font sets name that no Debian package holds, at the paths the sets name them by: Terminus's console fonts `ter-v12n`, `ter-v16n` and `ter-v32n` in `/usr/share/kbd/consolefonts`, which the builder builds from Terminus's pinned source release with the release's own tools, as its Makefile builds them, and Monoid Nerd Font Mono in `/usr/share/fonts/TTF`, from a pinned Nerd Fonts release (`build/reviewfonts.py`). The image's list of active fonts names them too;
- the offer of the review's other fonts (see "The review's fonts"): the list `/usr/share/vtium-demo/review-fonts.tsv`, and the font service `/usr/lib/vtium-demo/review-fonts-service`, which busybox's init keeps running;
- the licence list, `/usr/share/vtium-demo/licences.tsv`, which names every file of the root, Debian's included.

The root carries none of the files of unkernel's own layer, which unkernel's base puts on top of every root under `/usr/lib/kw`.

### The review's fonts

vtium's review pages switch to font sets that name fonts by their paths on Arch Linux, and the image carries only some of those fonts. ADR-1511 D7 has the Debian root download the others on the visitor's request:

- The welcome names the download, while the fonts are not installed: "vtium-review offers its fonts: 81 MB from this site, kept in this browser."
- `vtium-review` asks once, before it walks or lists pages whose font sets name a missing font that the download holds. It names the fonts, DejaVu Sans Mono, Noto Sans and Noto Sans CJK, Noto Color Emoji and JetBrains Mono, the seven Debian 13 packages that hold them, 81 MB to download and 161 MB once installed, says that they come from the site's copy of Debian, checked against Debian's signature, and that they stay in this browser until the visitor clears the site's data, and asks `[y/N]`. `/usr/share/vtium-demo/review-fonts.tsv` lists the packages, the sizes and the paths.
- On yes, `vtium-review` asks the font service and shows its progress. The demo user has no root and no sudo, and the image has no setuid file, so the service is the one way in: busybox's init starts it as root, and it reads requests from the FIFO `/run/vtium-demo/review-fonts`, which only root and the group `demo` may write. It takes one request, `install TAG`, and refuses any other line. For it, the service runs `apt-get install` for the list's packages from the site's copy, writes a copy of each of the review's font sets into `/etc/vtium/fonts` with the list's Debian paths, lists the installed fonts in `/etc/vtium/batch.d/vtium-review.conf`, which makes them active, and sends SIGHUP to the vtium that init started, so that vtium reads its active fonts again. Its progress and result are in `/run/vtium-demo/review-fonts.status`, which `vtium-review` reads.
- `vtium-review` walks copies of the pages and font sets. In each copy, a font path that the list maps names Debian's path once Debian's file is there, so no vtium file changes, and the record names Debian's paths and packages. The pass then walks every font set as the pages name it.
- On no, with no network, or when the download fails, `vtium-review` says why in one line and walks the pages as before: the pages that switch to `acceptance-outline`, `acceptance-bitmap` and `acceptance-large` switch to the demo's `noto-scripts`, `terminus` and `terminus-large`, and a page whose font set lacks a file is a skip that says which. `vtium-review --frits` lists, after the font sets, the files each one lacks.
- The installed fonts are on the data disk, so they stay for the next visit, offline too, until a new image starts a fresh writable layer.

The CPU image has no apt, so it makes no offer, and the builder leaves the service's line out of its init table. The GPU root makes the offer as the Debian root does.

### The GPU root

`make image FLAVOUR=gpu` builds `vtium-demo-gpu-aarch64.erofs`, the root in which vtium draws with its GPU path, through Mesa's virgl driver on the browser's WebGL2. It is built as the Debian root is, from the same pins, with two differences:

- its vtium is built with the features `images`, `bidi`, `filters` and `gpu`, and with `HWACCEL=on`, so hwaccel is on by default. Its copy of vtium.conf turns the framebuffer off, `display * -> off`, so that vtium draws each frame once, on the virtio-gpu card's `Virtual-1`;
- it installs trixie's Mesa as Debian packages, unpacked whole and recorded in dpkg's database as the root's other packages are: 32 packages, 42.5 MB to download and 189 MiB unpacked, which `build/root.py` lists as `MESA` and `build/root.tsv` pins.

vtium opens two libraries by name, glvnd's `libEGL.so.1` and Mesa's `libgbm.so.1`. glvnd's libEGL loads Mesa's EGL, `libEGL_mesa.so.0`, which its vendor file `50_mesa.json` names, and libgbm loads its backend `gbm/dri_gbm.so`. Both link Mesa's Gallium driver, `libgallium-25.0.7-2+deb13u1.so` from `mesa-libgallium`, which holds the virtio-gpu card's virgl driver, and the driver links LLVM 19 and the rest. So the root takes `libegl1`, `libegl-mesa0`, `libgbm1`, `mesa-libgallium` and every package they depend on in turn that trixie-slim lacks, so that dpkg and apt find the root whole and `apt-get install` works in it. `libgl1-mesa-dri`, whose `dri/*_dri.so` files only an X server's driver loader opens from Mesa 24.2 on, stays out, with the Vulkan loader it needs; it also has maintainer scripts, which no root package may have.

unkernel reads the root by range as the guest reads it, so Mesa's files cost a download only when vtium opens them, and its unused parts, most of LLVM among them, never leave the site. The GPU flavour is a root of its own, not a part of the Debian root, so that the Debian root, which a visitor without `?gpu` boots, stays exactly as it is: one root for both would carry two vtium builds and Mesa in every visitor's root. The two roots share the site's copy of Debian, and each has a data disk of its own, named for its SHA-256.

The GPU root's licence list covers Mesa's packages as it covers the root's others: each package's row in `build/licences.tsv` gives the licences its copyright file names, and `sources.html` links each GPL or LGPL one at its source's exact version. The rows serve the GPU root alone, and the Debian root's build does not count them as rows for a package it lacks.

## Building it

```sh
make image VTIUM=../vtium   # from a vtium checkout
make image TAG=TAG          # from a vtium tag, which the builder clones once
make image COMMIT=SHA       # from a vtium commit, named by its full SHA
make test                   # test the builder's own code, with no network
make check VTIUM=../vtium   # build the image twice and check it
make image FLAVOUR=debian COMMIT=SHA              # the Debian root
make image FLAVOUR=gpu COMMIT=SHA                 # the GPU root, the Debian root with Mesa
make check FLAVOURS="cpu debian gpu" COMMIT=SHA   # build each twice and check it
```

Before each build from a tag, the builder checks its clone: the clone must be at the tag's commit and hold no changes. The tag must also carry a good signature by the key that `build/pins.tsv` pins as `vtium-key`, so gpg must hold that key. A build from a commit clones vtium whole once and checks, before each build, that the clone is at that commit and holds no changes. `COMMIT` takes only a full 40-character SHA, and never beside `TAG`.

The build needs what vtium's `make install-tree` needs for an aarch64 build: Rust with the `aarch64-unknown-linux-gnu` target, clang, `tic`, FontForge for vtium's Cullet Mono font, and the tools vtium's `tools/arm/README.md` lists. vtium's `tools/arm/sysroot` fetches the aarch64 sysroot it links against. The builder itself needs Python 3, git, make, `curl`, `gzip` and `readelf`, and no root.

`OUT` is the folder that holds the downloads, the Rust builds and the image. It is `out/` beside the Makefile, or `/data/1/cargo/vtium/vtium-demo` on a machine with that build volume, and `make image OUT=DIR` names another.

## How the builder works

`build/demo.py` runs vtium's `make install-tree INSTALL_TARGET=aarch64-unknown-linux-gnu`, checks that every program and library the tree stages is built for AArch64, adds the inputs, stages the image's root and packs it. vtium's Makefile names `INSTALL_TARGET` from alpha.14 on. For an older release, whose Makefile builds the tree for x86_64 alone, the builder names aarch64 as the Makefile's `X86_TARGET` instead, fetches the aarch64 sysroot, gives the aarch64 build its linker and pkg-config through the environment, and keeps the x86_64 linker and pkg-config for the build scripts that cargo runs on the build machine. Every input is pinned by the SHA-256 of its download in `build/pins.tsv`:

- Debian packages come from Debian's main archive, or from a dated snapshot of it once the main archive drops the pinned version. `build/resolve` reads their versions and SHA-256s again from the snapshot's index, which it checks against Debian's archive key.
- The shared libraries vtium links against take their pins from vtium's own `tools/arm/pin.tsv`, so the image carries the libraries vtium was built and tested with.
- The fonts come from the Noto projects' own releases.

`build/fetch.py` downloads each input into a folder of its own and refuses one whose SHA-256 differs from its pin. It unpacks the packages and font archives with Python's own readers, so no input that `pins.tsv` names runs on the build machine. It refuses a package whose members would write or copy a file through a link. vtium's own source does run: its Makefile, cargo and FontForge build the install tree.

`build/newc.py` writes the cpio archive. It sets each entry's owner and mode itself, so the build needs no root. The entries are in path order, every timestamp is `SOURCE_DATE_EPOCH`, and `gzip -n` leaves out the name and time. So two builds from the same vtium tree and the same pins give the same bytes. `SOURCE_DATE_EPOCH` is the time of vtium's commit unless you set it.

`build/licences.tsv` gives the licence and source of the files from vtium's tree and of the builder's own files. `pins.tsv` gives them for each pinned input.

`build/root.py` builds the Debian root, and `build/root.tsv` pins its inputs in `pins.tsv`'s format: the trixie-slim tarball at a commit of debuerreotype's `docker-debian-artifacts`, by the SHA-256 that the commit's `oci/index.json` names, and the packages the root adds, from a trixie snapshot of the tarball's date. `build/resolve build/root.tsv` reads the package rows again from that snapshot. The root's packages come from Debian 13 while the CPU image takes its from Debian 12, so the two files keep their pins apart. The rows of Mesa and the packages it depends on, which the GPU root alone installs, are among them. `root.py` writes the root as a tar archive in path order, with every time `SOURCE_DATE_EPOCH`, the owners and modes of Debian's tarball and packages, and the UUID zero, and `mkfs.erofs` packs the archive with microLZMA. So two builds from the same vtium tree and the same pins give the same bytes, and the build needs no root.

`build/mirror.py` gathers the site's copy of Debian, which the next section describes, and gives the root apt's lists for it. Its inputs are rows of `build/root.tsv` too, so the copy and the root's own packages come from the same snapshot: trixie's `InRelease` at the snapshot, pinned by its SHA-256 and checked against Debian's archive key as `build/resolve` checks it, and the seven packages of fonts. Their licences, from each package's copyright file, are in their rows.

Each file of the root takes its licence from one of three kinds of row in `build/licences.tsv`. A file that dpkg's list of a Debian package names takes the package's row, which gives the licences that the package's copyright file names, as an SPDX expression. Its version is the one in dpkg's status file, and its source is its source package at that source's exact version on snapshot.debian.org, as the package's `Source` field names them: a binNMU such as `sqv 1.3.0-3+b2` links `rust-sequoia-sqv` at `1.3.0-3`. A file that no package lists, such as `/etc/passwd`, which a package's script made, takes a root row, which names the package or the tool that made it. A file the builder stages takes a path or component row, as in the CPU image. A file with no row stops the build, and so do a package with no row and a row for a package the root lacks, unless the GPU root installs it.

## The checks

`make test` tests the builder's own code and the guest's files in about a second, with no network and no vtium build. It covers the cpio writer, the unpacking of packages, the licence rules, the pins, the checks of a tag's clone and of a commit's clone, the choice between the `INSTALL_TARGET` and `X86_TARGET` builds and what each passes to vtium's `make install-tree`, the check of the tree's machine, `set-lang` for each locale mode script's language, `vtium-review`'s choice of guides and font sets, the offer of the review's fonts, its path map, the font service, which refuses every request but its one, and the walk without the fonts, the welcome's text and picture, five of the image checks below, the mesa check below, which fails on a GPU root that lacks a library vtium opens, the backend or the EGL those load by name or any library one of them needs, the Debian root's unpacking, package records, accounts, licence rows, source links and packing, and the reading of its disk, the sources check below, which fails on a package with no licence row, a link to another version and a GPL or LGPL package that `sources.html` would not link, the start script on unkernel's base, the site's copy of Debian, which refuses an `InRelease` whose signature fails, a package whose SHA-256 differs from its pin or its pin's from Debian's index, and a package that needs one the copy lacks, against a small archive signed by a key that gpg makes for the tests, the launch page's choices in `page/choose.js`, its large files' address and its routes, which it runs under Node where the machine has it, and the checks `release.yml` makes of a vtium commit and of the vtium the live page runs.

`make check` builds each image of `FLAVOURS`, the CPU image and the GPU root unless it names others, such as all three with `FLAVOURS="cpu debian gpu"`, twice, each time in a folder of its own, and fails unless the two builds are the same bytes. Both builds run on one machine and share one Rust build folder. So they show that staging and packing repeat for one vtium tree, and they do not build vtium twice from scratch. `make check` then reads each image and checks that:

- every file in the image has a row in the licence list;
- every licence text that a package's copyright file refers to in `/usr/share/common-licenses` is in the image;
- the locale mode scripts in the image are vtium's `tools/vt/locale/*.sh`, byte for byte;
- every program and library in the image is built for AArch64, as `readelf -h` reads its header;
- no file is setuid or setgid, only `/tmp` is sticky, and `/etc/shadow`, `/root`, `/home/demo` and `/dev/console` have the owners and modes the builder gives them;
- the review files in the image are the files of vtium's `tools/vt` that `vtium-review` runs, byte for byte;
- for each locale mode script in the image, `set-lang` writes the keyboard layout and the `LANG` that the script names, given the script's language;
- the image has the welcome's picture and `/usr/bin/vtium-demo-help` at mode 0755, and the welcome's things to try name each locale mode script;
- `vtium check-config` exits 0 on the image's vtium.conf, with the image's font sets and fonts and no others;
- busybox init's table starts only programs the image holds;
- for a Debian root, the Debian flavour's or the GPU flavour's, the disk's label is `kwroot`, `/sbin/init` leads to a program, nothing is under `/usr/lib/kw`, and `/usr/lib/kw-distro` and `/usr/lib/kw-image` name it for unkernel's base;
- for a Debian root, apt's lists hold `InRelease` and the arm64 and all indexes, each index with the SHA-256 and size `InRelease` gives it, and the root's apt sources name only the copy's suite and component at `deb.debian.org`;
- for a Debian root, each package of dpkg's status file has rows in the licence list, each with the package's version from the status file and its source package at that source's exact version on snapshot.debian.org, and the table that `build/pages.py` makes for `sources.html` from the list links each GPL or LGPL package there. The check reads which licences are the GPL or the LGPL on its own, so a page that left out a package would fail it;
- for a Debian root, the review's font list names the copy's packages with the download and installed sizes the root's apt lists give them, every font file the review's font sets name is in the root and active or is one the list maps to a Debian package's path, and the root has the font service;
- for the GPU root, `libEGL.so.1` and `libgbm.so.1` are files in the library folder, glvnd's vendor file names Mesa's EGL, which is there, libgbm's backend `gbm/dri_gbm.so` is there, and every library any of them names as `NEEDED`, and each that one of those names in turn, is a file in a folder the dynamic loader looks in, so vtium's GPU path loads whole, and its vtium.conf turns the framebuffer off.

A Debian root differs in three places. `/var/tmp` and `/run/lock` are sticky too, `/etc/shadow` is Debian's, readable by the group `shadow`, and the root has no `/dev/console`, because unkernel's base mounts `/dev`. `make check` reads the root's owners and modes with `tests/erofs.py`, and its files with `fsck.erofs`, which checks that each one decompresses.

For the `vtium check-config` check, `make check` builds vtium and its font helper for the build machine from the same vtium tree, and `tests/inroot` runs them in a copy of the image's root. It runs them as root of a user namespace, which needs `unshare` from util-linux and subordinate ids for your user in `/etc/subuid` and `/etc/subgid`, and no root.

## How the image is published

GitHub Actions builds and publishes the image with two workflows in `.github/workflows/`.

`ci.yml` runs on every pull request and on every push to `main`. It lints the shell and Python files, runs `make test`, and runs `make check` for the CPU image and the GPU root against one vtium release, which `VTIUM_TAG` in the workflow names. Its job `ci` is the check that `main`'s branch rule can require. The pin is `v0.1.0-alpha.13`, whose Makefile has no `INSTALL_TARGET`, so it builds through the `X86_TARGET` build above. A run of `ci.yml` started by hand may name a vtium commit by its full SHA, which it then builds in place of the tag, to try an unreleased vtium.

`release.yml` watches vtium's releases, prereleases included. It runs once a day, when started by hand with an optional tag, and when vtium's release workflow sends it the `vtium-release` event. So a vtium release reaches the demo within a day, or at once when the event arrives. When vtium-demo has no release for vtium's newest tag yet, the workflow runs `ci.yml`'s job on that tag. That run also builds each image with `make image`, and fails unless each file is the same bytes as the one `make check` built and checked. Then `release.yml` publishes a vtium-demo release named for vtium's tag, which is a prerelease when vtium's release is one. The release carries the CPU image `vtium-demo-aarch64.cpio.gz` and its licence list `licences.tsv`, the GPU root `vtium-demo-gpu-aarch64.erofs` and its licence list `licences-gpu.tsv`, and `SHA256SUMS` for all four. The workflows do not build the Debian flavour's root yet, so the published page boots the GPU root where the browser gives WebGL2 and the CPU image elsewhere until they do; `make release-files` and `make site` carry the Debian root where `OUT` holds one.

A build from a tag needs vtium's tag-signing key in gpg. Both workflows import the copy that vtium's Arch Linux recipes carry and check its fingerprint against `vtium-key` in `build/pins.tsv`.

After the release, `release.yml`'s job `pages` runs `make site` with the release's files and deploys the launch page to GitHub Pages, at <https://vtium.github.io/vtium-demo/>, with `actions/upload-pages-artifact` and `actions/deploy-pages`. The deploy runs in the same workflow run as the release, because a release that the workflow's own token publishes starts no other workflow. `release.yml` does not boot the images before the release yet; the boot check joins before the release job and the deploy.

A run of `release.yml` by hand may name a vtium commit in place of a tag, to put an unreleased vtium on the launch page:

```sh
gh workflow run release.yml -R vtium/vtium-demo -f commit=SHA
```

`commit` takes only a full 40-character SHA, and never beside `tag`. The run builds the CPU image and the GPU root from that commit through `ci.yml`'s job, in the same steps as a release's run, and deploys the launch page with them. It publishes no vtium-demo release. The page names the vtium it runs by the commit's `git describe`, such as `v0.1.0-alpha.13-322-g9318fef4b`: 322 commits past alpha.13.

The daily run and the `vtium-release` event deploy the page only when the release they build is newer than the vtium the live page runs, which they read from the live page's `site.json`. So they never replace a newer commit's page with an older release: alpha.13 is not newer than `v0.1.0-alpha.13-322-g9318fef4b`, and alpha.14 is. Such a run still publishes the release. A page that answers 404 or names no vtium takes any release, and a page that cannot be read stops the run. A run by hand with a tag always deploys that tag. `build/versions.py` holds both checks, the commit's and the comparison.

## The launch page

`page/` holds the page that boots the image in a browser: `index.html`, `page.css`, the modules `page.js` and `choose.js`, and the service worker `coi-sw.js`. It uses no framework and loads nothing from another site. The page first runs unkernel's own support check. A browser without JSPI gets a message that names the browsers that work: Chrome and Edge 137 and later, Firefox 153 and later, and Safari 27 and later. In a browser that passes, the page shows how much a first visit downloads and how many CPUs it boots on, and a click boots the image. The keys typed on the screen go to the guest's keyboard.

### The Debian root on the page

Where the site carries the Debian root, the page boots it: `?cpu` boots the CPU image instead, `?gpu` the GPU root, and `?debian` asks for the Debian root. The page boots the GPU root as it boots the Debian root, and adds unkernel's GL renderer and its virtio-gpu card, whose 3D commands the renderer runs on a WebGL2 context of the page. The page passes a root to unkernel as the distribution's root and no initramfs of its own, so the kernel boots unkernel's base, which mounts the root under its overlay. unkernel reads the root over HTTP Range requests as the guest reads it, so a first visit downloads only what the boot reads.

The overlay's upper layer, which holds every change to the root, such as the files in `/home/demo`, lives on unkernel's data disk in the browser's own storage: in the origin's private file system (OPFS) where the kernel runs in a worker, and in IndexedDB on the page's thread. The disk is named for the root's SHA-256, `vtium-demo-` and its first 16 hex digits, so each root gets a fresh disk, as ADR-1511 D7 decides: a new release starts clean, and a changed file of an older root never hides the new root's. The page asks the guest to write its changes out whenever the page is hidden or goes, as unkernel's own page does. A browser that refuses the store, as a private window may, boots without the disk and the page says so. Disks of older roots stay in the browser's storage until the visitor clears the site's data.

One tab holds the disk at a time. Before it boots, the page takes the Web Lock `kwdisk:` and the disk's name, and holds it while the page lives. A second tab of the page finds the lock taken, boots without the disk, and says so in one line: its changes last until the tab closes.

`build/boot.tsv` records what a first visit's boot reads of the root, measured in headless Chromium with the SDK's own counter of what it fetched, on the page's thread with `?worker=0`, where the page opens the root itself: the bytes by vtium's login prompt and by the welcome after the login, the date, and the vtium commit. `make site` puts the figures into `site.json`, and the page states the first visit as the kernel, the page code and the bytes by the welcome. On 2026-12-01, for vtium at `67910a7a7`, a first visit downloaded 4.4 MB of kernel and page code, 43.0 MB of the root by the login prompt and 47.2 MB by the welcome, 51.6 MB in all, where the CPU image's first visit downloads 58.4 MB. A boot in a worker on four CPUs fetched the same bytes of the root. Whether a later visit takes the root's parts from the browser's HTTP cache depends on how the browser caches Range requests: against `make serve`, a second visit in the same headless Chromium profile downloaded the same 43.0 MB by the login prompt again.

The GPU root's figures are `build/boot.tsv`'s `gpu-` rows. On 2026-12-02, for vtium at `6490bd9ee`, in headless Chromium with SwiftShader's WebGL2 and `?gpu&worker=0`, the boot read 87.8 MB of the GPU root by the login prompt and 89.1 MB by the welcome, the same in two boots, and a first visit downloads 94.1 MB in all with the kernel, the page code and unkernel's GL renderer. vtium opens Mesa when it starts, so by the login prompt the boot has read Mesa's libraries, LLVM's above all, about 45 MB more than the Debian root's boot. In a worker on four CPUs, the GPU root reached the welcome and `vtium-demo-boing` drew 20.9 frames a second on the canvas, where the GPU initramfs that this root replaces drew 19.3 on the same machine just after.

Most of the Debian root's share is vtium's fonts. vtium opens its first look's font set when it starts, before the login prompt, and that set draws every script the welcome greets in: it reads Noto Sans CJK JP, 12.4 MB on the disk, and Noto Color Emoji, 9.8 MB, whole, 22.2 MB of the 43.0 MB. The login and the welcome add 4.2 MB: bash, the picture and the rest. The root's files are not laid out in the order the boot reads them, so the SDK's read-ahead fetches about 12 MB more than the guest reads, 43.0 MB fetched for 31.2 MB read by the login prompt; a boot-order layout, as unkernel's own images have, would save most of that.

vtium in the CPU flavours is built with `scroll-pan`. After the login and `seq 1 2000`, vtium's resident memory was 37.7 and 38.1 MB in two boots without the feature and 42.5 and 42.6 MB in two with it, the same root and the same steps otherwise: about 4.6 MB more, near the 3.7 MB of one more screen of 1024×912 pixels, which holds the rows drawn ahead.

The page boots as unkernel's own page, unkernel.dev, does. Where the page is cross-origin isolated, unkernel runs the kernel in a Web Worker, with input and frames through shared memory, and boots its SMP kernel on several CPUs, each on a thread of its own: half the device's threads, at most 4 on desktops and 2 in Firefox and on phones. vtium runs as several processes, the console, the font helper, the image helper and the shell, which then run side by side. The guest gets the memory unkernel's `autoMemoryMiB()` gives the device, 2048 MiB on desktops, and at least what the GPU root needs. Where the page is not isolated, unkernel runs the kernel for one CPU on the page's own thread. The page falls back to one CPU where unkernel.dev does: when the SMP kernel does not load or its CPUs do not start, and to the page's own thread when the worker does not start or does not report back within 20 s. `?cpus=N` asks for N CPUs, `?cpus=1` for one in the worker, and `?worker=0` for one on the page's thread, to compare.

A page is cross-origin isolated when the server sends `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp`. `make serve` sends both. GitHub Pages sends neither, so the page registers its service worker, `coi-sw.js`, which adds both headers to every response of the site's own origin, and reloads once when the service worker first takes control. This is the approach of [coi-serviceworker](https://github.com/gzuidhof/coi-serviceworker), written anew for this page. A page in a frame never reloads for it: a frame is isolated only when the page around it is, so the demo embedded in another page boots on one CPU unless that page is cross-origin isolated itself.

`build/unkernel.tsv` pins the unkernel release the page runs on: its kernels for one CPU and for several, its npm package, which holds the page code and unkernel's licence texts, and the release's `page.json`, each by its SHA-256. `make site` assembles the site in one folder:

- it fetches unkernel's files through `build/fetch.py`, which refuses a file whose SHA-256 differs from its pin, and stops unless `page.json` names the pinned release, the pinned `abi` and the pinned kernels;
- it checks the files in `IMAGE` against `SHA256SUMS`, which must name the CPU image and `licences.tsv`, with or without the Debian root and `licences-debian.tsv`, and with or without the GPU root and `licences-gpu.tsv`, and no other;
- with the Debian root or the GPU root, it gathers the site's copy of Debian through `build/mirror.py`, which checks each file as the section below says;
- it stops on a GPL or LGPL row of a licence list whose source is not an https link, and on a package of the copy whose pin in `build/root.tsv` names another source than the package's record in the index gives;
- it writes the page with its service worker, unkernel's kernels, page code and licence texts, the image with its licence list and `SHA256SUMS`, `site.json`, which tells the page where the files are, how much a first visit downloads and, for each root, the name of its data disk and what `build/boot.tsv` says its boot reads, and `sources.html`, which links the source of each GPL or LGPL component of each image at its exact version, with the licence list that names it, and of unkernel's kernel, and with a root the copy of Debian under `apt/`, its licence list `apt/licences.tsv` and the source of each of its packages.

A missing or mismatched file stops `make site`, and the site folder stays as it was. `make test` covers each of these checks.

### The site's copy of Debian

The review's pages need fonts the root does not carry, and ADR-1511 D7 has apt install them from Debian when the visitor asks. A page in a browser cannot open TCP connections, and unkernel's proxy and Debian mirror admit only unkernel's own sites, so the site serves a copy of Debian of its own under `apt/debian/`:

- trixie's `InRelease`, as Debian signed it, at the snapshot `build/root.tsv` names;
- its `Packages.xz` indexes for arm64 and for all architectures, under their own names and under `by-hash/SHA256/`, where `apt-get update` asks for them;
- seven packages, at the paths the indexes give them: `fonts-dejavu-mono`, `fonts-dejavu-core`, `fonts-noto-core`, `fonts-noto-mono`, `fonts-noto-cjk`, `fonts-noto-color-emoji` and `fonts-jetbrains-mono`, 81.4 MB in all.

`apt/licences.tsv` names each package, its version and its licence, and `sources.html` links it. `sources.html` also links each package's source on snapshot.debian.org: its source package at its exact version, which the package's record in the arm64 index gives, and which its pin in `build/root.tsv` must name too. The indexes list all of Debian, so apt in the guest knows every package, and installing one the copy lacks fails with a 404 from the site. apt checks Debian's own signature on `InRelease` with the keyring Debian's root carries, so the demo keeps no key of its own.

When the page boots a root, it routes the guest's `deb.debian.org` to the copy with unkernel's fetch routes, and routes nothing else. unkernel answers the guest's plain HTTP to that host on port 80 with the browser's `fetch()` from the copy, which is the page's own origin, so no CORS header is needed. In a worker the page passes the routes in its network spec, whose Wisp backend must name a server: it names `none:`, an address the browser refuses at once, so no proxy is needed and a host the page does not route fails at once, with "Connection refused". On the page's thread the page passes the routes alone, and a host it does not route does not resolve. `?net=0` boots with no network. In headless Chromium on 2026-12-01, in a worker on four CPUs, `apt-get install fonts-dejavu-mono` installed from the site in 18 to 33 s, most of it apt reading its 80 MB of lists, and `wget http://example.com/` failed in 6 ms.

The large files, the roots and the copy, come from the address that `site.json`'s `largeFiles` names, which is `./`, the site itself, unless `make site LARGE_FILES=URL` names an https address ending in `/`. That address must hold the same files at the same paths, `image/` and `apt/`, and send the CORS and `Cross-Origin-Resource-Policy` headers that a cross-origin isolated page needs. So moving them to a bucket such as Cloudflare R2 takes that one setting and an upload; the site still carries them.

To run the page on your own machine, build an image, collect its release files, assemble the site and serve it:

```sh
make image VTIUM=../vtium
make image FLAVOUR=debian VTIUM=../vtium   # the Debian root, which the page then boots
make image FLAVOUR=gpu VTIUM=../vtium      # the GPU root, which ?gpu boots
make release-files   # OUT/release: the images, their licence lists and SHA256SUMS
make site            # OUT/site
make serve           # http://localhost:8000/
```

`make site IMAGE=DIR` takes the files of a published release instead, such as those that `gh release download TAG -R vtium/vtium-demo -D DIR` fetches. `make serve` runs `build/serve.py` on 127.0.0.1. It answers HTTP Range requests, which unkernel reads the roots with, and sends the two headers that make the page cross-origin isolated. `build/serve.py --no-isolation` leaves the headers out, as GitHub Pages does, so that the service worker makes the page isolated instead. Another static file server works if it answers Range requests; without the headers, the page isolates itself through its service worker.

## License

vtium-demo is under the MIT License; see [LICENSE](LICENSE). The image it builds holds programs, fonts and data under their own licences, which the image's licence list names.
