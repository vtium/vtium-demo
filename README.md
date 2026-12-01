# VTium demo

vtium-demo builds the demo of [vtium](https://github.com/vtium/vtium), a terminal that runs on a Linux virtual terminal (VT) in place of the login prompt. The demo is a small Linux system that boots straight into vtium, so you can try vtium without installing it.

The demo runs in your browser on [unkernel](https://github.com/pithings/unkernel), a tool that runs Linux compiled to WebAssembly. vtium-demo uses unkernel as that tool, and vtium does not depend on it. unkernel runs programs built for 64-bit ARM (aarch64), so the demo carries vtium's aarch64 build.

vtium's decision record ADR-1511, in vtium's `docs/architecture/project/`, describes the demo: what the image carries, how each vtium release rebuilds it, and how the page runs it.

## What the image holds

The builder makes one file, `vtium-demo-aarch64.cpio.gz`. It is an initramfs: a gzip-compressed cpio archive that the kernel unpacks into memory at boot, so the demo needs no disk image. unkernel's kernel unpacks gzip only. The image holds:

- vtium's install tree for aarch64, as vtium's `make install-tree` stages it, with the features `images`, `bidi` and `filters`;
- busybox, which serves as init, login and the basic commands, and bash;
- the C library and the other shared libraries vtium and bash need, from Debian 12 (bookworm);
- xkb's keyboard layouts, and the locale data of `C.UTF-8` and of the locales vtium's locale mode scripts switch to;
- the Noto fonts those scripts' font sets name, for Arabic, Hebrew, Japanese and the scripts of India, with Noto Sans Mono and Noto Color Emoji, and a list that makes the fonts active for vtium;
- two NASA photographs to show as images, and vtium's locale mode scripts, in `/usr/share/vtium-demo`;
- the pages and guides of vtium's VT review, from vtium's `tools/vt`, in `/usr/share/vtium-demo/review`;
- `guest/`, the files of the guest system itself: busybox init's table, which starts one vtium, the start script `rcS`, a user `demo` with no password, and what the demo shows:
  - `/etc/vtium/vtium.conf`, whose looks use the demo's own font sets in `/etc/vtium/fonts` and vtium's Terminus. The demo's sets draw every script the image has a font for, and leave out the Nerd Fonts icons that vtium's own sets add, since the image carries no Nerd Fonts file. So `vtium check-config` finds no font missing.
  - `/usr/lib/vtium-demo/welcome`, which `/etc/profile` runs at each login. It clears the screen and shows a title in letters of double size, a picture of the Earth beside a greeting in twelve languages, a few lines on what vtium is, drawn with the text effects they name, and the things to try from `/usr/share/vtium-demo/things-to-try`: the picture gallery, the looks in `vtium-config tui`, the font sets, the locale mode scripts and the review. The first font set, `cullet-scripts`, has a font for each greeting's script. The welcome sends the picture in the kitty graphics protocol, as `vtium-gallery` does. vtium removes a picture only when the whole screen is erased, and busybox's `clear` erases from the top left corner down, so `/etc/profile` makes `clear` erase the whole screen.
  - `/usr/lib/vtium-demo/set-lang`, which `rcS` runs before vtium starts. The launch page puts the browser's language on the kernel command line as `vtium.demo.lang=`, such as `vtium.demo.lang=de-AT`. When one of vtium's locale mode scripts is for that language, `set-lang` writes the script's keyboard layout into vtium.conf and its locale into `/etc/locale.conf`, which `/etc/profile` reads. Any other language gets the layout `us` and `C.UTF-8`.
  - `vtium-review`, which runs vtium's acceptance pass in the image, as `make vt-accept` runs it on a machine with VTs, and the guides that need no sudo, systemd, Python, VT or vtium checkout. `vtium-review guides` says what each other guide needs. The pages that switch to vtium's `acceptance-outline`, `acceptance-bitmap` and `acceptance-large` font sets, whose fonts the image lacks, switch to the demo's `noto-scripts`, `terminus` and `terminus-large` instead.
- a licence list, `/usr/share/vtium-demo/licences.tsv`, which names every file's licence and where its source is, and Debian's licence texts in `/usr/share/common-licenses`, which the packages' copyright files refer to.

unkernel's kernel has no VTs, so init starts one vtium without a VT, and vtium runs on a VT of its own making.

## Building it

```sh
make image VTIUM=../vtium   # from a vtium checkout
make image TAG=TAG          # from a vtium tag, which the builder clones once
make test                   # test the builder's own code, with no network
make check VTIUM=../vtium   # build the image twice and check it
```

Before each build from a tag, the builder checks its clone: the clone must be at the tag's commit and hold no changes. The tag must also carry a good signature by the key that `build/pins.tsv` pins as `vtium-key`, so gpg must hold that key.

The build needs what vtium's `make install-tree` needs for an aarch64 build: Rust with the `aarch64-unknown-linux-gnu` target, clang, `tic`, FontForge for vtium's Cullet Mono font, and the tools vtium's `tools/arm/README.md` lists. vtium's own Makefile fetches the aarch64 sysroot it links against. The builder itself needs Python 3, git, make, `curl` and `gzip`, and no root. `make check` also needs `readelf`.

`OUT` is the folder that holds the downloads, the Rust builds and the image. It is `out/` beside the Makefile, or `/data/1/cargo/vtium/vtium-demo` on a machine with that build volume, and `make image OUT=DIR` names another.

## How the builder works

`build/demo.py` runs vtium's `make install-tree INSTALL_TARGET=aarch64-unknown-linux-gnu`, adds the inputs, stages the image's root and packs it. Every input is pinned by the SHA-256 of its download in `build/pins.tsv`:

- Debian packages come from Debian's main archive, or from a dated snapshot of it once the main archive drops the pinned version. `build/resolve` reads their versions and SHA-256s again from the snapshot's index, which it checks against Debian's archive key.
- The shared libraries vtium links against take their pins from vtium's own `tools/arm/pin.tsv`, so the image carries the libraries vtium was built and tested with.
- The fonts come from the Noto projects' own releases.

`build/fetch.py` downloads each input into a folder of its own and refuses one whose SHA-256 differs from its pin. It unpacks the packages and font archives with Python's own readers, so no input that `pins.tsv` names runs on the build machine. It refuses a package whose members would write or copy a file through a link. vtium's own source does run: its Makefile, cargo and FontForge build the install tree.

`build/newc.py` writes the cpio archive. It sets each entry's owner and mode itself, so the build needs no root. The entries are in path order, every timestamp is `SOURCE_DATE_EPOCH`, and `gzip -n` leaves out the name and time. So two builds from the same vtium tree and the same pins give the same bytes. `SOURCE_DATE_EPOCH` is the time of vtium's commit unless you set it.

`build/licences.tsv` gives the licence and source of the files from vtium's tree and of the builder's own files. `pins.tsv` gives them for each pinned input.

## The checks

`make test` tests the builder's own code and the guest's files in about a second, with no network and no vtium build. It covers the cpio writer, the unpacking of packages, the licence rules, the pins, the check of a tag's clone, `set-lang` for each locale mode script's language, `vtium-review`'s choice of guides and font sets, the welcome's text and picture, and five of the image checks below.

`make check` builds the image twice, each time in a folder of its own, and fails unless the two images are the same bytes. Both builds run on one machine and share one Rust build folder. So they show that staging and packing repeat for one vtium tree, and they do not build vtium twice from scratch. `make check` then reads the image and checks that:

- every file in the image has a row in the licence list;
- every licence text that a package's copyright file refers to in `/usr/share/common-licenses` is in the image;
- the locale mode scripts in the image are vtium's `tools/vt/locale/*.sh`, byte for byte;
- every program and library in the image is built for AArch64, as `readelf -h` reads its header;
- no file is setuid or setgid, only `/tmp` is sticky, and `/etc/shadow`, `/root`, `/home/demo` and `/dev/console` have the owners and modes the builder gives them;
- the review files in the image are the files of vtium's `tools/vt` that `vtium-review` runs, byte for byte;
- for each locale mode script in the image, `set-lang` writes the keyboard layout and the `LANG` that the script names, given the script's language;
- the image has the welcome's picture, and the welcome's things to try name each locale mode script;
- `vtium check-config` exits 0 on the image's vtium.conf, with the image's font sets and fonts and no others.

For the last check, `make check` builds vtium and its font helper for the build machine from the same vtium tree, and `tests/inroot` runs them in a copy of the image's root. It runs them as root of a user namespace, which needs `unshare` from util-linux and subordinate ids for your user in `/etc/subuid` and `/etc/subgid`, and no root.

## License

vtium-demo is under the MIT License; see [LICENSE](LICENSE). The image it builds holds programs, fonts and data under their own licences, which the image's licence list names.
