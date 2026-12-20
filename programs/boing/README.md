# Boing Ball

Run `vtium-demo-boing` in the [demo](../../README.md) to watch the ball bounce in the terminal. Press `q`, Esc, or Ctrl+C to stop. For a shell below the animation, run `vtium-demo-boing --shell` and type `exit` when you’re done.

Boing is a tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical of Amiga Corporation, first shown at CES in January 1984. This project is not affiliated with or endorsed by the owners of the Amiga trademark.

## Build and run

[Boing](src/main.rs) is a single Rust file with no external crates. Run these commands from `programs/boing` in a terminal that supports kitty graphics and synchronized updates (mode 2026).

```sh
cargo build --release
./target/release/boing
./target/release/boing --shell
./target/release/boing --help
```

For ARM64, use `cargo build --release --target aarch64-unknown-linux-gnu` or select `aarch64-unknown-linux-musl` for a static binary.

The terminal needs kitty graphics support for `a=T`, `f=24`, `C=1`, and placement IDs. By default Boing uses zlib compression (`o=z`). Use `--raw` if the terminal requires uncompressed RGB.

## Adjust the animation

By default the picture is drawn one pixel per screen pixel. Boing centers a 4:3 view, fits it to whole character cells, and recalculates the layout on resize. The standalone binary uses `--fill 0.9 --fps 25`. The [demo launcher](../../guest/usr/bin/vtium-demo-boing) sets `--fill 0.5 --fps 30`. Options you supply override those values.

| Option | Effect |
|---|---|
| `--fill 0.5` | Fit the view within half the window’s width and height. |
| `--width 320` | Render a fixed 320×240 image. |
| `--scale` | Ask the terminal to scale a fixed image to the requested fill using `c` and `r`. The default source width is 320 pixels. |
| `--fps 20` | Request 20 frames per second. |
| `--shell [ROWS]` | Reserve the bottom rows for a shell. This mode uses the original image size and doesn’t accept `--scale`. |

## Run a shell below the ball

The ball appears in the upper right with an explanation beside it. A line showing the frame rate separates the animation from the shell. All keystrokes go to the shell, and typing `exit` there ends Boing.

The image starts at 320×240 unless you set `--width`. Boing shrinks the image to fit above the shell and leave 30 columns for the explanation. By default the shell uses all rows below the divider. Use `--shell 12` to reserve twelve rows.

| What works: | What does not: |
|---|---|
| `ls`, `cat`, `clear`, and Bash line editing | Restoring earlier output when a full-screen program exits. Boing clears the shell area instead. |
| BusyBox `top`, `less`, and `vi` in the browser demo | Moving the cursor outside a program’s own scroll region. Origin mode limits movement to the edges. |

### How the layout works

1. Boing starts `$SHELL` or `/bin/sh` on a pseudo-terminal sized to the available rows. On resize, Boing updates the dimensions and the kernel sends SIGWINCH.
2. The shell occupies the terminal’s scroll region (DECSTBM). With origin mode (DECOM) enabled, the first row starts at the top of that region.
3. Boing inserts frames between complete escape sequences, control strings, and UTF-8 characters. For each frame it saves the cursor (DECSC), disables origin mode, places the image, re-enables origin mode, and restores the cursor (DECRC).
4. Boing adjusts scroll margins and handles resets and alternate-screen switches inside the shell area. To clear just those rows, it translates a full erase (ED 2) into a rectangular erase (DECERA). Some terminals lack DECERA support.

Boing waits up to half a second if the shell has saved the cursor. A longer delay or an erase to the cursor (ED 1) can still disturb the explanation and divider. Boing redraws them once per second.

## Measure rendering time

Run `./target/release/boing --bench 100` to render and encode 100 frames at the current window size. The benchmark writes to `/dev/null`, so it excludes terminal rendering.

On a Ryzen 9 9950X3D, a release build took about 0.7 ms per 512×384 frame and 4.5 ms per 1296×976 frame. At the larger size, rendering took 1.8 ms and compression and encoding took 2.7 ms. Using `--raw` saved at most 0.3 ms but increased each transfer from about 92 KiB to 4.8 MiB.
