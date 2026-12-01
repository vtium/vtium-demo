# boing

An Amiga-style Boing Ball drawn in the terminal through the kitty graphics protocol. It is a single Rust file with no outside crates and no build script.

It is a tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical of Amiga Corporation, first shown at CES in January 1984. This project is not affiliated with or endorsed by the owners of the Amiga trademark.

```
cargo build --release                                      # host
cargo build --release --target aarch64-unknown-linux-gnu   # or -musl for a static binary
./target/release/boing            # q, Esc or Ctrl-C quits
./target/release/boing --help     # all options
./target/release/boing --bench 100   # time render, encode and write at this terminal's size
```

The terminal must support kitty graphics (`a=T`, `f=24`, optional `o=z`, `C=1`, placement ids, and `c`/`r` scaling for `--scale`) and synchronized updates (mode 2026). The view is 4:3, at 25 fps by default, centred in the window.

By default the picture is drawn one pixel per screen pixel. boing reads the window's size in cells and in pixels, and `--fill` (default 0.9) sets how much of the window the 4:3 view takes. It fits the view to whole cells and renders exactly the pixels of those cells, so the picture is 4:3 to within half a cell, and the terminal draws it without scaling. When the window changes size, the next frames follow. `--width N` instead renders a picture N pixels wide and 3/4 of that high, drawn 1:1 in the middle of the window, which gives a smaller ball.

`--scale` keeps the older way: boing renders `--width` pixels (default 320) and the terminal scales the picture to `--fill` of the window. That sends fewer pixels, and the terminal pays for the scaling each frame.

`--bench N` times N frames at the size boing would draw in the terminal it runs in, each rendered, compressed and written to /dev/null. A release build on a Ryzen 9 9950X3D takes about 0.7 ms a frame for the 512x384 picture of a 1024x912 window at `--fill 0.5`, and about 4.5 ms for the 1296x976 picture of a 1920x1080 window at 0.9: 1.8 ms to render and 2.7 ms to compress and encode. Frames are zlib-compressed by default: at 1296x976, `--raw` saves at most 0.3 ms a frame and sends about 4.8 MiB a frame where zlib sends about 92 KiB.
