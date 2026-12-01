# boing

An Amiga-style Boing Ball drawn in the terminal through the kitty graphics protocol. It is a single Rust file with no outside crates and no build script.

It is a tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical of Amiga Corporation, first shown at CES in January 1984. This project is not affiliated with or endorsed by the owners of the Amiga trademark.

```
cargo build --release                                      # host
cargo build --release --target aarch64-unknown-linux-gnu   # or -musl for a static binary
./target/release/boing            # q, Esc or Ctrl-C quits
./target/release/boing --shell    # the ball, why it works, and a shell below; exit leaves
./target/release/boing --help     # all options
./target/release/boing --bench 100   # time render, encode and write at this terminal's size
```

The terminal must support kitty graphics (`a=T`, `f=24`, optional `o=z`, `C=1`, placement ids, and `c`/`r` scaling for `--scale`) and synchronized updates (mode 2026). The view is 4:3, at 25 fps by default, centred in the window.

By default the picture is drawn one pixel per screen pixel. boing reads the window's size in cells and in pixels, and `--fill` (default 0.9) sets how much of the window the 4:3 view takes. It fits the view to whole cells and renders exactly the pixels of those cells, so the picture is 4:3 to within half a cell, and the terminal draws it without scaling. When the window changes size, the next frames follow. `--width N` instead renders a picture N pixels wide and 3/4 of that high, drawn 1:1 in the middle of the window, which gives a smaller ball.

`--scale` keeps the older way: boing renders `--width` pixels (default 320) and the terminal scales the picture to `--fill` of the window. That sends fewer pixels, and the terminal pays for the scaling each frame.

`--shell [ROWS]` shares the window with a shell. The ball goes in the upper right, drawn 1:1 at `--width` (default 320, so 320x240), and a text beside it says why the layout works. The shell, `$SHELL` or `/bin/sh`, runs in the bottom ROWS rows, by default every row under the picture, under a one-line rule that shows the frames a second. Every key goes to the shell, and typing `exit` there ends Boing. The picture shrinks, keeping 4:3, only when it would be taller than the rows above the rule or leave the text fewer than 30 columns.

How it works:

- The shell runs on a pseudo-terminal of its own, sized to its rows and the window's columns, with their pixel size. When the window changes size, Boing lays the screen out again and sets the pseudo-terminal's size, and the kernel sends the shell SIGWINCH.
- The shell's rows are the terminal's scroll region (DECSTBM), and origin mode (DECOM) counts cursor rows from the region's top, so the shell's output scrolls inside its rows and `CSI 1;1 H` is the region's top left.
- Boing passes the shell's output through between frames. It reads the output's escape sequences, strings and UTF-8 characters, and sends a frame only between them. Each frame saves the cursor (DECSC), turns origin mode off to place the picture, turns it on again and restores the cursor (DECRC), so the shell's cursor, pen and origin mode come back as they were. While the shell has saved a cursor of its own and not yet restored it, frames wait for up to half a second.
- A few of the shell's sequences would reach the rows above, so Boing changes them: DECSTBM moves down into the shell's rows; ED 2 (erase the screen) becomes DECERA over the region; RIS and DECSTR set the region again; the shell's own DECOM is kept by Boing; the alternate screen modes (47, 1047, 1049) erase the region instead of switching screens; DECCOLM and DECALN stay in the region or go no further.

What works, as tried in the browser demo: commands that print lines, such as `ls` and `cat`, `clear`, line editing in bash, and busybox's full-screen `top`, `less` and `vi`, which draw inside the shell's rows. What does not: when a program leaves its alternate screen, as `vi` does, the rows it drew are erased, not restored to the shell's earlier output. A program that sets a scroll region of its own and then moves the cursor outside it, which origin mode does not allow, draws those rows at the region's edge. ED 1 (erase to the cursor) and a cursor saved with DECSC across more than half a second can still reach the text and the rule, which Boing draws again each second. The erase of the region uses DECERA, which vtium supports and some terminals do not.

`--bench N` times N frames at the size boing would draw in the terminal it runs in, each rendered, compressed and written to /dev/null. A release build on a Ryzen 9 9950X3D takes about 0.7 ms a frame for the 512x384 picture of a 1024x912 window at `--fill 0.5`, and about 4.5 ms for the 1296x976 picture of a 1920x1080 window at 0.9: 1.8 ms to render and 2.7 ms to compress and encode. Frames are zlib-compressed by default: at 1296x976, `--raw` saves at most 0.3 ms a frame and sends about 4.8 MiB a frame where zlib sends about 92 KiB.
