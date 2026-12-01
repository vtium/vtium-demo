# boing

An Amiga-style Boing Ball drawn in the terminal through the kitty graphics protocol. It is a single Rust file with no outside crates and no build script.

It is a tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical of Amiga Corporation, first shown at CES in January 1984. This project is not affiliated with or endorsed by the owners of the Amiga trademark.

```
cargo build --release                                      # host
cargo build --release --target aarch64-unknown-linux-gnu   # or -musl for a static binary
./target/release/boing            # q, Esc or Ctrl-C quits
./target/release/boing --help     # all options
./target/release/boing --bench 100   # time render and encode without a terminal
```

The terminal must support kitty graphics (`a=T`, `f=24`, optional `o=z`, `c`/`r` scaling, `C=1`, placement ids) and synchronized updates (mode 2026). The view is a 4:3 image, 320x240 at 25 fps by default, centred in the window.
