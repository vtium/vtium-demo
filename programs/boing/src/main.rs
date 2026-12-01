//! Amiga-style Boing Ball in the terminal, drawn through the kitty graphics
//! protocol.
//!
//! Tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical (Amiga
//! Corporation, first shown at CES in January 1984). Not affiliated with or
//! endorsed by the owners of the Amiga trademark.
//!
//! A port of boing.py with no outside crates, sized for slow CPUs: the room is
//! drawn once, the ball's per-pixel texture coordinates and the shadow mask are
//! precomputed, and each frame only copies the room, darkens the shadow and
//! looks up the checker colour. Frames go out as RGB, either zlib-compressed by
//! the small deflate encoder below or raw, wrapped in synchronized-update
//! escapes so the swap is flicker-free.
//!
//! With --shell, the ball takes the upper right of the window, a text beside
//! it says why the layout works, and a shell runs in the rows below, on a
//! pseudo-terminal of its own: see the `shell` section.
//!
//! Keys: q, Esc or Ctrl-C quits. With --shell every key goes to the shell,
//! and Boing ends when the shell does.

use std::f64::consts::PI;
use std::io::{self, Write};
use std::time::{Duration, Instant};

const BACKGROUND: [u8; 3] = [170, 170, 170];
const GRID: [u8; 3] = [170, 0, 170];
const RED: [u32; 3] = [255, 0, 0];
const WHITE: [u32; 3] = [255, 255, 255];
const IMAGE_ID: u32 = 1;
/// The picture's id with --shell, so that a Boing run inside the shell, with
/// IMAGE_ID, places a picture of its own.
const SHELL_IMAGE_ID: u32 = 2;

const SS: usize = 2; // supersamples per axis for the ball's edges and checks
const SAMPLES: usize = SS * SS;
const OUTSIDE: i8 = i8::MIN; // band value for a sample that misses the ball
const SEGMENTS: f64 = 16.0; // checks around the ball
const BANDS: f64 = 8.0; // checks from pole to pole
const SHADOW_STRENGTH: f64 = 0.6;

const USAGE: &str = "\
usage: boing [options]

Amiga-style Boing Ball through the kitty graphics protocol.
Keys: q, Esc or Ctrl-C quits; with --shell, typing exit in the shell quits.
Tribute to the Amiga Boing Ball demo by Dale Luck and R. J. Mical (1984).

By default the picture is drawn one pixel per screen pixel: --fill sets how
much of the window the 4:3 view takes, and boing renders exactly that many
pixels. With --scale it renders --width pixels and the terminal scales the
picture to --fill of the window instead.

  --fps N       frames per second (default 25)
  --fill F      fraction of the window the 4:3 view takes (default 0.9)
  --width N     render N pixels wide, 3/4 of that high; without --scale the
                picture is drawn 1:1 at that size, a smaller ball
  --scale       let the terminal scale the picture to --fill of the window;
                renders --width pixels (default 320)
  --shell [ROWS]
                draw the ball in the upper right, say beside it why this
                works, and run $SHELL (or /bin/sh) in the ROWS rows below
                (default: every row under the picture); the picture is
                --width pixels wide (default 320), 1:1, and shrinks only to
                fit above the shell and leave the text 30 columns
  --raw         send raw RGB instead of zlib-compressed RGB
  --bell        ring the terminal bell each time the ball touches the floor
  --speed F     time multiplier (default 1)
  --bounce S    seconds per bounce (default 1.4)
  --cross S     seconds to cross the room (default 4)
  --spin R      radians of spin per room crossing (default 12)
  --tilt D      spin-axis tilt in degrees (default -17)
  --bench N     render, encode and write N frames to /dev/null at the size
                boing would draw in this terminal, and print timings
  -h, --help    show this help
";

// ---------------------------------------------------------------- options

struct Options {
    fps: f64,
    width: Option<usize>,
    fill: f64,
    scale: bool,
    shell: bool,
    shell_rows: Option<u32>,
    raw: bool,
    bell: bool,
    speed: f64,
    bounce: f64,
    cross: f64,
    spin: f64,
    tilt: f64,
    bench: Option<usize>,
}

impl Default for Options {
    fn default() -> Self {
        Options {
            fps: 25.0,
            width: None,
            fill: 0.9,
            scale: false,
            shell: false,
            shell_rows: None,
            raw: false,
            bell: false,
            speed: 1.0,
            bounce: 1.4,
            cross: 4.0,
            spin: 12.0,
            tilt: -17.0,
            bench: None,
        }
    }
}

fn number(args: &mut impl Iterator<Item = String>, name: &str) -> Result<f64, String> {
    let v = args.next().ok_or_else(|| format!("{name} needs a value"))?;
    match v.parse::<f64>() {
        Ok(x) if x.is_finite() => Ok(x),
        _ => Err(format!("{name}: '{v}' is not a number")),
    }
}

fn parse_args(args: impl Iterator<Item = String>) -> Result<Options, String> {
    let mut args = args.peekable();
    let mut o = Options::default();
    while let Some(a) = args.next() {
        match a.as_str() {
            "--fps" => o.fps = number(&mut args, &a)?,
            "--width" => o.width = Some(number(&mut args, &a)? as usize),
            "--fill" => o.fill = number(&mut args, &a)?,
            "--scale" => o.scale = true,
            "--shell" => {
                o.shell = true;
                // ROWS is optional: the next argument is taken only when it
                // is a whole number.
                if let Some(n) = args.peek().and_then(|v| v.parse::<u32>().ok()) {
                    args.next();
                    if n == 0 {
                        return Err("--shell ROWS must be at least 1".into());
                    }
                    o.shell_rows = Some(n);
                }
            }
            "--raw" => o.raw = true,
            "--bell" => o.bell = true,
            "--speed" => o.speed = number(&mut args, &a)?,
            "--bounce" => o.bounce = number(&mut args, &a)?,
            "--cross" => o.cross = number(&mut args, &a)?,
            "--spin" => o.spin = number(&mut args, &a)?,
            "--tilt" => o.tilt = number(&mut args, &a)?,
            "--bench" => o.bench = Some(number(&mut args, &a)?.max(1.0) as usize),
            "-h" | "--help" => {
                print!("{USAGE}");
                std::process::exit(0);
            }
            _ => return Err(format!("unknown option '{a}' (see --help)")),
        }
    }
    if o.fps <= 0.0 {
        return Err("--fps must be positive".into());
    }
    if o.width.is_some_and(|w| !(64..=4096).contains(&w)) {
        return Err("--width must be between 64 and 4096".into());
    }
    if !(o.fill > 0.0 && o.fill <= 1.0) {
        return Err("--fill must be in (0, 1]".into());
    }
    if o.bounce <= 0.0 || o.cross <= 0.0 {
        return Err("--bounce and --cross must be positive".into());
    }
    if o.shell && o.scale {
        return Err("--shell draws the picture 1:1, so it takes no --scale".into());
    }
    Ok(o)
}

// ---------------------------------------------------------------- scene

struct Image {
    w: usize,
    h: usize,
    px: Vec<u8>, // RGB, row-major
}

impl Image {
    fn new(w: usize, h: usize, color: [u8; 3]) -> Image {
        let mut px = Vec::with_capacity(w * h * 3);
        for _ in 0..w * h {
            px.extend_from_slice(&color);
        }
        Image { w, h, px }
    }

    /// Fill the rectangle [x0, x1) x [y0, y1), clipped to the image.
    fn fill(&mut self, x0: i64, x1: i64, y0: i64, y1: i64, color: [u8; 3]) {
        let (w, h) = (self.w as i64, self.h as i64);
        let (x0, x1) = (x0.clamp(0, w), x1.clamp(0, w));
        let (y0, y1) = (y0.clamp(0, h), y1.clamp(0, h));
        for y in y0..y1 {
            for x in x0..x1 {
                let i = ((y * w + x) * 3) as usize;
                self.px[i..i + 3].copy_from_slice(&color);
            }
        }
    }
}

/// Texture coordinates for every supersample of a ball of radius r centred on
/// a pixel. Each frame adds the spin phase to `lon` and takes the checker
/// parity, so no trigonometry runs per frame.
struct BallTable {
    half: i64,
    side: usize,
    lon: Vec<f32>, // longitude in units of one check, before spin
    band: Vec<i8>, // latitude band, or OUTSIDE
}

impl BallTable {
    fn new(r: f64, tilt: f64) -> BallTable {
        let half = r.ceil() as i64 + 1;
        let side = (2 * half) as usize;
        let (ct, st) = (tilt.cos(), tilt.sin());
        let seg = 2.0 * PI / SEGMENTS;
        let band_h = PI / BANDS;
        let mut lon = vec![0f32; side * side * SAMPLES];
        let mut band = vec![OUTSIDE; side * side * SAMPLES];
        for by in 0..side {
            for bx in 0..side {
                for sy in 0..SS {
                    for sx in 0..SS {
                        let dx = (bx as f64 - half as f64 + (sx as f64 + 0.5) / SS as f64) / r;
                        let dy = (by as f64 - half as f64 + (sy as f64 + 0.5) / SS as f64) / r;
                        let r2 = dx * dx + dy * dy;
                        if r2 >= 1.0 {
                            continue;
                        }
                        let z = (1.0 - r2).sqrt();
                        // Rotate into the ball's frame; v runs along the spin axis.
                        let u = dx * ct - dy * st;
                        let v = dx * st + dy * ct;
                        let i = (by * side + bx) * SAMPLES + sy * SS + sx;
                        lon[i] = (u.atan2(z) / seg) as f32;
                        band[i] = (v.clamp(-1.0, 1.0).asin() / band_h).floor() as i8;
                    }
                }
            }
        }
        BallTable {
            half,
            side,
            lon,
            band,
        }
    }

    fn draw(&self, img: &mut Image, cx: i64, cy: i64, phase: f64) {
        let spin = (phase / (2.0 * PI / SEGMENTS)) as f32;
        for by in 0..self.side {
            let y = cy - self.half + by as i64;
            if y < 0 || y >= img.h as i64 {
                continue;
            }
            for bx in 0..self.side {
                let x = cx - self.half + bx as i64;
                if x < 0 || x >= img.w as i64 {
                    continue;
                }
                let base = (by * self.side + bx) * SAMPLES;
                let (mut red, mut white) = (0u32, 0u32);
                for s in base..base + SAMPLES {
                    let b = self.band[s];
                    if b == OUTSIDE {
                        continue;
                    }
                    if ((self.lon[s] + spin).floor() as i32 + b as i32) & 1 == 0 {
                        red += 1;
                    } else {
                        white += 1;
                    }
                }
                if red + white == 0 {
                    continue;
                }
                let out = SAMPLES as u32 - red - white;
                let i = ((y as usize) * img.w + x as usize) * 3;
                for c in 0..3 {
                    let v = img.px[i + c] as u32 * out + RED[c] * red + WHITE[c] * white;
                    img.px[i + c] = ((v + SAMPLES as u32 / 2) / SAMPLES as u32) as u8;
                }
            }
        }
    }
}

/// Per-pixel brightness factor (0..=256) for the round shadow on the wall.
struct ShadowTable {
    half: i64,
    side: usize,
    keep: Vec<u16>,
}

impl ShadowTable {
    fn new(r: f64) -> ShadowTable {
        let half = r.ceil() as i64 + 1;
        let side = (2 * half) as usize;
        let mut keep = vec![256u16; side * side];
        for by in 0..side {
            for bx in 0..side {
                let dx = bx as f64 - half as f64 + 0.5;
                let dy = by as f64 - half as f64 + 0.5;
                let cover = (r - (dx * dx + dy * dy).sqrt() + 0.5).clamp(0.0, 1.0);
                keep[by * side + bx] = (256.0 * (1.0 - SHADOW_STRENGTH * cover)).round() as u16;
            }
        }
        ShadowTable { half, side, keep }
    }

    fn draw(&self, img: &mut Image, cx: i64, cy: i64) {
        for by in 0..self.side {
            let y = cy - self.half + by as i64;
            if y < 0 || y >= img.h as i64 {
                continue;
            }
            for bx in 0..self.side {
                let x = cx - self.half + bx as i64;
                let k = self.keep[by * self.side + bx] as u32;
                if x < 0 || x >= img.w as i64 || k == 256 {
                    continue;
                }
                let i = ((y as usize) * img.w + x as usize) * 3;
                for c in 0..3 {
                    img.px[i + c] = ((img.px[i + c] as u32 * k) >> 8) as u8;
                }
            }
        }
    }
}

struct Scene {
    room: Image,
    cy_low: f64,
    cy_high: f64,
    cx_min: f64,
    cx_max: f64,
    shadow_dx: f64,
    ball: BallTable,
    shadow: ShadowTable,
}

impl Scene {
    fn new(w: usize, h: usize, tilt: f64) -> Scene {
        let (wf, hf) = (w as f64, h as f64);
        let r = 0.2 * hf;
        let t = ((hf / 220.0).round() as i64).max(1); // grid line thickness
        let mut room = Image::new(w, h, BACKGROUND);

        let margin = 0.05 * hf;
        let wall_rows = 12i64;
        let cell = 0.72 * hf / wall_rows as f64;
        let wall_cols = (((wf - 2.0 * margin) / cell).floor() as i64).max(2);
        let x0 = (wf - wall_cols as f64 * cell) / 2.0;
        let x1 = x0 + wall_cols as f64 * cell;
        let y0 = margin;
        let yb = margin + wall_rows as f64 * cell; // floor's back edge
        let yf = hf - 0.03 * hf; // floor's front edge
        let rd = |v: f64| v.round() as i64;

        // Back wall: a flat square grid.
        for k in 0..=wall_cols {
            let x = rd(x0 + k as f64 * cell);
            room.fill(x, x + t, rd(y0), rd(yb) + t, GRID);
        }
        for j in 0..=wall_rows {
            let y = rd(y0 + j as f64 * cell);
            room.fill(rd(x0), rd(x1) + t, y, y + t, GRID);
        }

        // Floor: lines run from the wall's base toward a vanishing point above
        // the screen centre; the front edge is `widen` times the back width.
        let widen = 1.3;
        let cx = wf / 2.0;
        let depth = (yf - yb) / (widen - 1.0);
        let vy = yb - depth;
        for y in rd(yb)..=rd(yf) {
            let s = (y as f64 - vy) / depth;
            for k in 0..=wall_cols {
                let x = rd(cx + (x0 + k as f64 * cell - cx) * s);
                room.fill(x, x + t, y, y + 1, GRID);
            }
        }
        // Horizontal floor lines are evenly spaced in depth, so their screen
        // spacing grows toward the viewer.
        let floor_rows = 4;
        for i in 0..=floor_rows {
            let z = 1.0 - i as f64 * (1.0 - 1.0 / widen) / floor_rows as f64;
            let y = rd(vy + depth / z).min(h as i64 - t);
            let s = (y as f64 - vy) / depth;
            room.fill(
                rd(cx + (x0 - cx) * s),
                rd(cx + (x1 - cx) * s) + t,
                y,
                y + t,
                GRID,
            );
        }

        // Bounce limits: the ball touches down halfway across the floor and
        // peaks just under the top of the wall.
        let shadow_dx = 0.4 * r;
        let (mut cx_min, mut cx_max) = (x0 + r, x1 - r - shadow_dx);
        if cx_max <= cx_min {
            cx_min = wf / 2.0;
            cx_max = cx_min;
        }
        Scene {
            room,
            cy_low: (yb + yf) / 2.0 - r,
            cy_high: y0 + r + 0.02 * hf,
            cx_min,
            cx_max,
            shadow_dx,
            ball: BallTable::new(r, tilt),
            shadow: ShadowTable::new(r),
        }
    }

    /// Ball centre and spin phase at time t (seconds).
    fn state(&self, t: f64, o: &Options) -> (f64, f64, f64) {
        let u = t.rem_euclid(o.bounce) / o.bounce * 2.0 - 1.0; // floor at both ends
        let cy = self.cy_low - (self.cy_low - self.cy_high) * (1.0 - u * u);
        // Triangle wave across the room; the spin follows the position, so the
        // rotation reverses whenever the ball bounces off a side wall.
        let mut s = (t / o.cross).rem_euclid(2.0);
        if s > 1.0 {
            s = 2.0 - s;
        }
        let cx = self.cx_min + s * (self.cx_max - self.cx_min);
        (cx, cy, s * o.spin)
    }

    fn render(&self, frame: &mut Image, cx: f64, cy: f64, phase: f64) {
        frame.px.copy_from_slice(&self.room.px);
        let (x, y) = (cx.round() as i64, cy.round() as i64);
        self.shadow
            .draw(frame, (cx + self.shadow_dx).round() as i64, y);
        self.ball.draw(frame, x, y, phase);
    }
}

// ---------------------------------------------------------------- zlib

const LEN_BASE: [u32; 29] = [
    3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131,
    163, 195, 227, 258,
];
const LEN_EXTRA: [u32; 29] = [
    0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0,
];
const DIST_BASE: [u32; 30] = [
    1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537,
    2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577,
];
const DIST_EXTRA: [u32; 30] = [
    0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13,
    13,
];
const MAX_MATCH: usize = 258;
const MAX_DIST: usize = 32768;

struct BitWriter {
    out: Vec<u8>,
    acc: u64,
    n: u32,
}

impl BitWriter {
    /// Append `count` bits of `bits`, least significant first.
    fn put(&mut self, bits: u32, count: u32) {
        self.acc |= (bits as u64) << self.n;
        self.n += count;
        while self.n >= 8 {
            self.out.push(self.acc as u8);
            self.acc >>= 8;
            self.n -= 8;
        }
    }

    /// Append a Huffman code, which deflate stores most significant bit first.
    fn code(&mut self, code: u32, len: u32) {
        self.put(code.reverse_bits() >> (32 - len), len);
    }

    /// A literal/length symbol from the fixed Huffman table (RFC 1951 3.2.6).
    fn symbol(&mut self, v: u32) {
        match v {
            0..=143 => self.code(0x30 + v, 8),
            144..=255 => self.code(0x190 + v - 144, 9),
            256..=279 => self.code(v - 256, 7),
            _ => self.code(0xC0 + v - 280, 8),
        }
    }

    fn finish(&mut self) {
        if self.n > 0 {
            self.out.push(self.acc as u8);
        }
        self.acc = 0;
        self.n = 0;
    }
}

fn adler32(data: &[u8]) -> u32 {
    let (mut a, mut b) = (1u32, 0u32);
    for chunk in data.chunks(5552) {
        for &x in chunk {
            a += x as u32;
            b += a;
        }
        a %= 65521;
        b %= 65521;
    }
    (b << 16) | a
}

/// zlib stream for an RGB image using one fixed-Huffman deflate block. Matches
/// are only tried against the previous pixel and the pixel above: cheap, and
/// enough for a scene of flat colour and straight lines.
fn zlib_rgb(data: &[u8], stride: usize, out: Vec<u8>) -> Vec<u8> {
    let mut bw = BitWriter { out, acc: 0, n: 0 };
    bw.out.clear();
    bw.out.extend_from_slice(&[0x78, 0x01]);
    bw.put(1, 1); // final block
    bw.put(1, 2); // fixed Huffman codes

    let candidates = [3usize, stride];
    let n = data.len();
    let mut i = 0;
    while i < n {
        let max = (n - i).min(MAX_MATCH);
        let (mut best_len, mut best_dist) = (0, 0);
        for &d in &candidates {
            if d == 0 || d > i || d > MAX_DIST {
                continue;
            }
            let mut l = 0;
            while l < max && data[i + l] == data[i + l - d] {
                l += 1;
            }
            if l > best_len {
                best_len = l;
                best_dist = d;
            }
        }
        if best_len >= 3 {
            let len = best_len as u32;
            let c = LEN_BASE.iter().rposition(|&b| b <= len).unwrap();
            bw.symbol(257 + c as u32);
            bw.put(len - LEN_BASE[c], LEN_EXTRA[c]);
            let dist = best_dist as u32;
            let d = DIST_BASE.iter().rposition(|&b| b <= dist).unwrap();
            bw.code(d as u32, 5);
            bw.put(dist - DIST_BASE[d], DIST_EXTRA[d]);
            i += best_len;
        } else {
            bw.symbol(data[i] as u32);
            i += 1;
        }
    }
    bw.symbol(256); // end of block
    bw.finish();
    bw.out.extend_from_slice(&adler32(data).to_be_bytes());
    bw.out
}

// ---------------------------------------------------------------- kitty

const B64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

fn base64(data: &[u8], out: &mut Vec<u8>) {
    out.clear();
    for c in data.chunks(3) {
        let b = [c[0], *c.get(1).unwrap_or(&0), *c.get(2).unwrap_or(&0)];
        let v = (b[0] as u32) << 16 | (b[1] as u32) << 8 | b[2] as u32;
        out.push(B64[(v >> 18) as usize & 63]);
        out.push(B64[(v >> 12) as usize & 63]);
        out.push(if c.len() > 1 {
            B64[(v >> 6) as usize & 63]
        } else {
            b'='
        });
        out.push(if c.len() > 2 {
            B64[v as usize & 63]
        } else {
            b'='
        });
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
struct Placement {
    top: u32,
    left: u32,
    rows: u32,
    cols: u32,
}

/// Cell box holding a centred 4:3 view of the window.
fn placement(rows: u32, cols: u32, xpix: u32, ypix: u32, fill: f64) -> Placement {
    let (cw, ch) = (xpix as f64 / cols as f64, ypix as f64 / rows as f64);
    fit(rows, cols, xpix, ypix, cw, ch, fill)
}

/// Cell box holding a centred 4:3 view that takes `fill` of the window, for
/// cells of cw x ch pixels.
fn fit(rows: u32, cols: u32, xpix: u32, ypix: u32, cw: f64, ch: f64, fill: f64) -> Placement {
    let w = (xpix as f64 * fill).min(ypix as f64 * fill * 4.0 / 3.0);
    let c = ((w / cw).round() as u32).clamp(4.min(cols), cols);
    let r = ((c as f64 * cw * 0.75 / ch).round() as u32).clamp(3.min(rows), rows);
    Placement {
        top: (rows - r) / 2,
        left: (cols - c) / 2,
        rows: r,
        cols: c,
    }
}

/// The width boing renders with --scale when no --width is given.
const SCALED_WIDTH: usize = 320;

/// What boing draws in a window: the picture's size in pixels, the cell box
/// it goes in, and whether the terminal scales the picture to that box.
#[derive(Clone, Copy, PartialEq, Debug)]
struct View {
    w: usize,
    h: usize,
    place: Placement,
    scaled: bool,
}

/// The view for a window of rows x cols cells and xpix x ypix pixels.
///
/// With --scale, the picture is --width pixels wide (SCALED_WIDTH by default)
/// and the terminal scales it to `placement`'s box. Otherwise it is drawn one
/// pixel per screen pixel: with no --width, it is the pixel size of the
/// cell box that `fit` gives for whole-pixel cells, so it covers exactly
/// those cells and is 4:3 to within half a cell; with --width N it is
/// N x 3N/4, in the cells it covers, centred in the window.
fn view(rows: u32, cols: u32, xpix: u32, ypix: u32, o: &Options) -> View {
    if o.scale {
        let w = o.width.unwrap_or(SCALED_WIDTH);
        let place = placement(rows, cols, xpix, ypix, o.fill);
        return View {
            w,
            h: w * 3 / 4,
            place,
            scaled: true,
        };
    }
    // Whole pixels per cell. A window whose pixel size is not a whole number
    // of cells, such as 1080 pixels in 67 rows, has a few pixels to spare at
    // its edge, which the picture leaves.
    let cw = (xpix / cols).max(1) as usize;
    let ch = (ypix / rows).max(1) as usize;
    match o.width {
        None => {
            let place = fit(rows, cols, xpix, ypix, cw as f64, ch as f64, o.fill);
            View {
                w: place.cols as usize * cw,
                h: place.rows as usize * ch,
                place,
                scaled: false,
            }
        }
        Some(w) => {
            let h = w * 3 / 4;
            let c = (w.div_ceil(cw) as u32).min(cols);
            let r = (h.div_ceil(ch) as u32).min(rows);
            let place = Placement {
                top: (rows - r) / 2,
                left: (cols - c) / 2,
                rows: r,
                cols: c,
            };
            View {
                w,
                h,
                place,
                scaled: false,
            }
        }
    }
}

/// Reusable buffers for turning a frame into kitty graphics escapes.
struct Encoder {
    zbuf: Vec<u8>,
    b64: Vec<u8>,
    out: Vec<u8>,
    id: u32,
}

impl Encoder {
    fn new() -> Encoder {
        Encoder::with_id(IMAGE_ID)
    }

    fn with_id(id: u32) -> Encoder {
        Encoder {
            zbuf: Vec::new(),
            b64: Vec::new(),
            out: Vec::new(),
            id,
        }
    }

    /// Escapes that replace the encoder's image with `img` at `p`'s corner:
    /// scaled into `p`'s cells when `scaled`, and drawn at its own size
    /// otherwise.
    fn frame(&mut self, img: &Image, p: Placement, scaled: bool, raw: bool) -> &[u8] {
        self.frame_in(img, p, scaled, raw, b"", b"")
    }

    /// `frame`'s escapes with `before` and `after` inside the synchronized
    /// update, around the move to the corner and the picture.
    fn frame_in(
        &mut self,
        img: &Image,
        p: Placement,
        scaled: bool,
        raw: bool,
        before: &[u8],
        after: &[u8],
    ) -> &[u8] {
        if raw {
            base64(&img.px, &mut self.b64);
        } else {
            self.zbuf = zlib_rgb(&img.px, img.w * 3, std::mem::take(&mut self.zbuf));
            base64(&self.zbuf, &mut self.b64);
        }
        let out = &mut self.out;
        out.clear();
        // Begin a synchronized update and move the cursor to the image's corner.
        out.extend_from_slice(b"\x1b[?2026h");
        out.extend_from_slice(before);
        let _ = write!(out, "\x1b[{};{}H", p.top + 1, p.left + 1);
        let mut chunks = self.b64.chunks(4096).peekable();
        let mut first = true;
        while let Some(chunk) = chunks.next() {
            let more = chunks.peek().is_some() as u8;
            if first {
                let _ = write!(
                    out,
                    "\x1b_Ga=T,i={},p=1,f=24,{}s={},v={},",
                    self.id,
                    if raw { "" } else { "o=z," },
                    img.w,
                    img.h
                );
                if scaled {
                    let _ = write!(out, "c={},r={},", p.cols, p.rows);
                }
                let _ = write!(out, "C=1,q=2,m={more};");
                first = false;
            } else {
                let _ = write!(out, "\x1b_Gm={more},q=2;");
            }
            out.extend_from_slice(chunk);
            out.extend_from_slice(b"\x1b\\");
        }
        out.extend_from_slice(after);
        out.extend_from_slice(b"\x1b[?2026l");
        &self.out
    }
}

// ---------------------------------------------------------------- terminal

mod term {
    //! The few libc calls the program needs, declared by hand to stay
    //! dependency-free. Constants and struct layouts are Linux's, which are
    //! the same on aarch64 and x86_64 for glibc and musl.
    use std::os::raw::{c_char, c_int, c_ulong, c_void};

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct Termios {
        iflag: u32,
        oflag: u32,
        cflag: u32,
        lflag: u32,
        line: u8,
        cc: [u8; 32],
        ispeed: u32,
        ospeed: u32,
    }

    #[repr(C)]
    pub struct Winsize {
        row: u16,
        col: u16,
        xpix: u16,
        ypix: u16,
    }

    #[repr(C)]
    struct PollFd {
        fd: c_int,
        events: i16,
        revents: i16,
    }

    extern "C" {
        fn tcgetattr(fd: c_int, t: *mut Termios) -> c_int;
        fn tcsetattr(fd: c_int, action: c_int, t: *const Termios) -> c_int;
        fn ioctl(fd: c_int, request: c_ulong, ...) -> c_int;
        fn poll(fds: *mut PollFd, n: c_ulong, timeout: c_int) -> c_int;
        fn read(fd: c_int, buf: *mut c_void, n: usize) -> isize;
        fn isatty(fd: c_int) -> c_int;
        fn cfmakeraw(t: *mut Termios);
        fn grantpt(fd: c_int) -> c_int;
        fn unlockpt(fd: c_int) -> c_int;
        fn ptsname_r(fd: c_int, buf: *mut c_char, n: usize) -> c_int;
        fn setsid() -> c_int;
    }

    const ISIG: u32 = 0o1;
    const ICANON: u32 = 0o2;
    const ECHO: u32 = 0o10;
    const VTIME: usize = 5;
    const VMIN: usize = 6;
    const TCSANOW: c_int = 0;
    const TIOCGWINSZ: c_ulong = 0x5413;
    const TIOCSWINSZ: c_ulong = 0x5414;
    const TIOCSCTTY: c_ulong = 0x540E;
    const POLLIN: i16 = 1;
    const POLLHUP: i16 = 0x10;
    const POLLERR: i16 = 0x8;
    const O_NOCTTY: i32 = 0o400;

    pub fn is_tty(fd: i32) -> bool {
        unsafe { isatty(fd) == 1 }
    }

    /// Switch stdin to unbuffered, unechoed input with signal keys passed
    /// through as bytes; returns the previous settings.
    pub fn raw_input() -> std::io::Result<Termios> {
        unsafe {
            let mut saved: Termios = std::mem::zeroed();
            if tcgetattr(0, &mut saved) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            let mut t = saved;
            t.lflag &= !(ICANON | ECHO | ISIG);
            t.cc[VMIN] = 1;
            t.cc[VTIME] = 0;
            if tcsetattr(0, TCSANOW, &t) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(saved)
        }
    }

    /// Switch stdin to raw mode, as cfmakeraw sets it: every byte, Enter's
    /// CR and the signal keys included, arrives as it is typed, for the
    /// shell's pseudo-terminal to interpret. Returns the previous settings.
    pub fn raw_all() -> std::io::Result<Termios> {
        unsafe {
            let mut saved: Termios = std::mem::zeroed();
            if tcgetattr(0, &mut saved) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            let mut t = saved;
            cfmakeraw(&mut t);
            t.cc[VMIN] = 1;
            t.cc[VTIME] = 0;
            if tcsetattr(0, TCSANOW, &t) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(saved)
        }
    }

    pub fn restore(saved: &Termios) {
        unsafe {
            tcsetattr(0, TCSANOW, saved);
        }
    }

    /// A pseudo-terminal's controlling side, and the path of its terminal
    /// side, which the shell opens as its terminal.
    pub fn open_pty() -> std::io::Result<(std::fs::File, String)> {
        use std::os::unix::fs::OpenOptionsExt;
        use std::os::unix::io::AsRawFd;
        let master = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(O_NOCTTY)
            .open("/dev/ptmx")?;
        let fd = master.as_raw_fd();
        let mut name = [0 as c_char; 128];
        unsafe {
            if grantpt(fd) != 0 || unlockpt(fd) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            let e = ptsname_r(fd, name.as_mut_ptr(), name.len());
            if e != 0 {
                return Err(std::io::Error::from_raw_os_error(e));
            }
        }
        let name = unsafe { std::ffi::CStr::from_ptr(name.as_ptr()) };
        Ok((master, name.to_string_lossy().into_owned()))
    }

    /// Opens a pseudo-terminal's terminal side without making it this
    /// process's controlling terminal.
    pub fn open_tty(path: &str) -> std::io::Result<std::fs::File> {
        use std::os::unix::fs::OpenOptionsExt;
        std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(O_NOCTTY)
            .open(path)
    }

    /// Gives the terminal on fd the settings `t`.
    pub fn set_attrs(fd: c_int, t: &Termios) -> std::io::Result<()> {
        if unsafe { tcsetattr(fd, TCSANOW, t) } != 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(())
    }

    /// Sets the size of the terminal on fd, in cells and pixels; the kernel
    /// sends SIGWINCH to its foreground process group when it changes.
    pub fn set_size(fd: c_int, rows: u32, cols: u32, xpix: u32, ypix: u32) -> std::io::Result<()> {
        let ws = Winsize {
            row: rows.min(u16::MAX as u32) as u16,
            col: cols.min(u16::MAX as u32) as u16,
            xpix: xpix.min(u16::MAX as u32) as u16,
            ypix: ypix.min(u16::MAX as u32) as u16,
        };
        if unsafe { ioctl(fd, TIOCSWINSZ, &ws as *const Winsize) } != 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(())
    }

    /// In a child before exec: a session of its own, with stdin, its
    /// pseudo-terminal, as the controlling terminal.
    pub fn take_terminal() -> std::io::Result<()> {
        unsafe {
            if setsid() < 0 || ioctl(0, TIOCSCTTY, 0 as c_ulong) != 0 {
                return Err(std::io::Error::last_os_error());
            }
        }
        Ok(())
    }

    /// Waits up to `ms` for input on each of `fds`, and says which has
    /// input or has hung up.
    pub fn ready<const N: usize>(fds: [c_int; N], ms: i32) -> [bool; N] {
        let mut p = fds.map(|fd| PollFd {
            fd,
            events: POLLIN,
            revents: 0,
        });
        let mut out = [false; N];
        unsafe {
            if poll(p.as_mut_ptr(), N as c_ulong, ms) > 0 {
                for (o, p) in out.iter_mut().zip(&p) {
                    *o = p.revents & (POLLIN | POLLHUP | POLLERR) != 0;
                }
            }
        }
        out
    }

    /// Reads what fd has, which may be nothing at its end.
    pub fn read_fd(fd: c_int, buf: &mut [u8]) -> std::io::Result<usize> {
        let n = unsafe { read(fd, buf.as_mut_ptr() as *mut c_void, buf.len()) };
        if n < 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(n as usize)
    }

    /// (rows, cols, xpixels, ypixels); pixel size is guessed when unreported.
    pub fn size() -> (u32, u32, u32, u32) {
        let mut ws = Winsize {
            row: 0,
            col: 0,
            xpix: 0,
            ypix: 0,
        };
        let ok = unsafe { ioctl(1, TIOCGWINSZ, &mut ws as *mut Winsize) } == 0;
        let (rows, cols) = if ok && ws.row > 0 && ws.col > 0 {
            (ws.row as u32, ws.col as u32)
        } else {
            (24, 80)
        };
        if ok && ws.xpix > 0 && ws.ypix > 0 {
            (rows, cols, ws.xpix as u32, ws.ypix as u32)
        } else {
            (rows, cols, cols * 10, rows * 20)
        }
    }

    /// Wait up to `ms` for input on stdin and return what arrived.
    pub fn keys(ms: i32, buf: &mut [u8]) -> &[u8] {
        let mut p = PollFd {
            fd: 0,
            events: POLLIN,
            revents: 0,
        };
        unsafe {
            if poll(&mut p, 1, ms) > 0 && p.revents & POLLIN != 0 {
                let n = read(0, buf.as_mut_ptr() as *mut c_void, buf.len());
                if n > 0 {
                    return &buf[..n as usize];
                }
            }
        }
        &[]
    }
}

/// Restores the terminal however the animation loop ends: writes `first`,
/// deletes picture `id`, shows the cursor, leaves the alternate screen and
/// restores the input settings.
struct Restore {
    saved: term::Termios,
    id: u32,
    first: &'static [u8],
}

impl Drop for Restore {
    fn drop(&mut self) {
        let mut out = io::stdout().lock();
        let _ = out.write_all(self.first);
        let _ = write!(
            out,
            "\x1b_Ga=d,d=I,i={},q=2\x1b\\\x1b[?25h\x1b[?1049l",
            self.id
        );
        let _ = out.flush();
        term::restore(&self.saved);
    }
}

fn animate(o: &Options) -> io::Result<()> {
    let mut enc = Encoder::new();
    let mut keybuf = [0u8; 64];

    let _restore = Restore {
        saved: term::raw_input()?,
        id: IMAGE_ID,
        first: b"",
    };
    let mut out = io::stdout().lock();
    out.write_all(b"\x1b[?1049h\x1b[?25l\x1b[2J")?;

    let frame_time = Duration::from_secs_f64(1.0 / o.fps);
    let start = Instant::now();
    let mut next = start;
    let mut shown: Option<(View, Scene, Image)> = None;
    let mut last_bounce = 0i64;
    let mut n = 0u64;
    loop {
        if n.is_multiple_of(8) {
            let (rows, cols, xpix, ypix) = term::size();
            let v = view(rows, cols, xpix, ypix, o);
            if shown.as_ref().map(|s| s.0) != Some(v) {
                out.write_all(b"\x1b[2J")?;
                // The scene is built for its pixel size, so a new size needs
                // a new one; a scaled picture keeps its size and its scene.
                shown = match shown.take() {
                    Some((old, scene, frame)) if (old.w, old.h) == (v.w, v.h) => {
                        Some((v, scene, frame))
                    }
                    _ => Some((
                        v,
                        Scene::new(v.w, v.h, o.tilt.to_radians()),
                        Image::new(v.w, v.h, BACKGROUND),
                    )),
                };
            }
        }
        let (v, scene, frame) = shown.as_mut().unwrap();
        let t = start.elapsed().as_secs_f64() * o.speed;
        let (cx, cy, phase) = scene.state(t, o);
        scene.render(frame, cx, cy, phase);
        out.write_all(enc.frame(frame, v.place, v.scaled, o.raw))?;

        let bounce = (t / o.bounce).floor() as i64; // floor contact at each multiple
        if o.bell && bounce != last_bounce {
            out.write_all(b"\x07")?;
        }
        last_bounce = bounce;
        out.flush()?;
        n += 1;

        next += frame_time;
        let now = Instant::now();
        if next < now {
            next = now; // fell behind; drop frames rather than catch up
        }
        let wait = (next - now).as_millis() as i32;
        let keys = term::keys(wait, &mut keybuf);
        if keys.iter().any(|&k| matches!(k, b'q' | b'Q' | 0x1b | 0x03)) {
            return Ok(());
        }
    }
}

/// Times `count` frames at the view boing would show in this terminal (or in
/// an 80x24 window of 10x20 cells when stdout is not one), each rendered,
/// encoded and written to /dev/null, and prints the cost of each step.
fn bench(o: &Options, count: usize) -> io::Result<()> {
    let (rows, cols, xpix, ypix) = term::size();
    let v = if o.shell {
        layout_for((rows, cols, xpix, ypix), o)
            .map_err(io::Error::other)?
            .view
    } else {
        view(rows, cols, xpix, ypix, o)
    };
    let t0 = Instant::now();
    let scene = Scene::new(v.w, v.h, o.tilt.to_radians());
    let setup = t0.elapsed();
    let mut frame = Image::new(v.w, v.h, BACKGROUND);
    let mut enc = Encoder::new();
    let mut null = std::fs::OpenOptions::new().write(true).open("/dev/null")?;
    let (mut render, mut encode, mut write) = (Duration::ZERO, Duration::ZERO, Duration::ZERO);
    let mut bytes = 0usize;
    for i in 0..count {
        let (cx, cy, phase) = scene.state(i as f64 / o.fps * o.speed, o);
        let t = Instant::now();
        scene.render(&mut frame, cx, cy, phase);
        let t2 = Instant::now();
        let escapes = enc.frame(&frame, v.place, v.scaled, o.raw);
        let t3 = Instant::now();
        null.write_all(escapes)?;
        write += t3.elapsed();
        encode += t3 - t2;
        render += t2 - t;
        bytes += escapes.len();
    }
    let ms = |d: Duration| d.as_secs_f64() * 1000.0 / count as f64;
    println!(
        "window {xpix}x{ypix} ({cols}x{rows} cells), {}x{} {} {}: setup {:.1} ms; \
         per frame: render {:.2} ms, encode {:.2} ms, write {:.2} ms, {:.1} KiB sent",
        v.w,
        v.h,
        if v.scaled { "scaled" } else { "1:1" },
        if o.raw { "raw" } else { "zlib" },
        setup.as_secs_f64() * 1000.0,
        ms(render),
        ms(encode),
        ms(write),
        bytes as f64 / 1024.0 / count as f64
    );
    Ok(())
}

// ---------------------------------------------------------------- shell
//
// With --shell the window has three parts: the picture in the upper right,
// a text beside it in the upper left, and the shell's rows at the bottom,
// under a one-line rule. The shell's rows are the terminal's scroll region
// (DECSTBM), and origin mode (DECOM) counts the cursor's rows from the
// region's top, so a shell on a pseudo-terminal of the region's size
// scrolls and moves its cursor inside those rows. Each frame saves the
// cursor (DECSC), turns origin mode off to place the picture at the top,
// turns it on again and restores the cursor (DECRC), so the shell's cursor,
// colours and origin mode come back as they were.

/// The picture's width with --shell when --width names none.
const SHELL_WIDTH: usize = 320;
/// Columns between the text and the picture.
const TEXT_GAP: u32 = 2;
/// The fewest columns the text keeps; the picture shrinks to leave them.
const TEXT_MIN_COLS: u32 = 30;
/// The fewest rows the shell keeps when --shell names no ROWS.
const SHELL_MIN_ROWS: u32 = 3;
/// The narrowest picture, as --width allows.
const MIN_WIDTH: usize = 64;

/// Where each part goes with --shell. Rows and columns count from 0.
#[derive(Clone, Copy, PartialEq, Debug)]
struct ShellLayout {
    /// The picture, drawn 1:1 in the upper right.
    view: View,
    /// The text's box in the upper left.
    text: Placement,
    /// The rule's row.
    rule: u32,
    /// The shell's first row and its number of rows: the scroll region.
    top: u32,
    rows: u32,
    /// The window's columns, which the shell's rows take in full.
    cols: u32,
    /// The pixel size of the shell's rows, which its pseudo-terminal reports.
    xpix: u32,
    ypix: u32,
}

/// The layout for a window of rows x cols cells and xpix x ypix pixels.
///
/// The shell takes `shell_rows` rows at the bottom, or with none every row
/// under the picture, and keeps at least SHELL_MIN_ROWS. The rule takes the
/// row above it, and the rows above the rule hold the picture and the text.
/// The picture is `width` pixels wide (SHELL_WIDTH by default) and 3/4 of
/// that high, drawn 1:1. It shrinks, keeping 4:3, only when it would be
/// taller than the rows above the rule or leave the text fewer than
/// TEXT_MIN_COLS columns.
fn shell_layout(
    rows: u32,
    cols: u32,
    xpix: u32,
    ypix: u32,
    width: Option<usize>,
    shell_rows: Option<u32>,
) -> Result<ShellLayout, String> {
    let cw = (xpix / cols.max(1)).max(1) as usize;
    let ch = (ypix / rows.max(1)).max(1) as usize;
    let want = width.unwrap_or(SHELL_WIDTH);
    let top = match shell_rows {
        Some(n) => rows.saturating_sub(n.saturating_add(1)),
        None => ((want * 3 / 4).div_ceil(ch) as u32).min(rows.saturating_sub(1 + SHELL_MIN_ROWS)),
    };
    let by_rows = top as usize * ch * 4 / 3;
    let by_cols = cols.saturating_sub(TEXT_GAP + TEXT_MIN_COLS) as usize * cw;
    let w = want.min(by_rows).min(by_cols);
    if w < MIN_WIDTH {
        return Err(match shell_rows {
            Some(n) => format!(
                "--shell {n} leaves too little room above it in a window of {cols}x{rows} cells"
            ),
            None => format!("a window of {cols}x{rows} cells is too small for --shell"),
        });
    }
    let h = w * 3 / 4;
    let (pc, pr) = (w.div_ceil(cw) as u32, h.div_ceil(ch) as u32);
    let shell = rows - top - 1;
    Ok(ShellLayout {
        view: View {
            w,
            h,
            place: Placement {
                top: 0,
                left: cols - pc,
                rows: pr,
                cols: pc,
            },
            scaled: false,
        },
        text: Placement {
            top: 0,
            left: 0,
            rows: top,
            cols: cols - pc - TEXT_GAP,
        },
        rule: top,
        top: top + 1,
        rows: shell,
        cols,
        xpix: cols * cw as u32,
        ypix: shell * ch as u32,
    })
}

impl ShellLayout {
    /// The escapes that make the shell's rows the scroll region and turn
    /// origin mode on, which moves the cursor to the region's top left.
    fn region(&self) -> String {
        format!("\x1b[{};{}r\x1b[?6h", self.top + 1, self.top + self.rows)
    }
}

/// Word-wraps `text` to lines of at most `width` characters; a word longer
/// than that is cut.
fn wrap(text: &str, width: usize) -> Vec<String> {
    let mut lines = Vec::new();
    let mut line = String::new();
    for word in text.split_whitespace() {
        let mut word: Vec<char> = word.chars().collect();
        loop {
            let len = line.chars().count();
            let gap = usize::from(len > 0);
            if len + gap + word.len() <= width {
                if gap == 1 {
                    line.push(' ');
                }
                line.extend(word.iter());
                break;
            }
            if len > 0 {
                lines.push(std::mem::take(&mut line));
                continue;
            }
            let rest = word.split_off(width.max(1));
            lines.push(word.iter().collect());
            word = rest;
            if word.is_empty() {
                break;
            }
        }
    }
    if !line.is_empty() {
        lines.push(line);
    }
    lines
}

/// The text beside the picture, which says why the layout works: a title
/// and paragraphs, with a blank line between them when the rows allow, cut
/// to the text's box. `on_vtium` names vtium as the terminal.
fn shell_text(l: &ShellLayout, on_vtium: bool) -> Vec<String> {
    let terminal = if on_vtium { "vtium" } else { "the terminal" };
    let mut paragraphs = vec![
        format!(
            "The ball is a picture of {}x{} pixels. Boing renders each frame and sends it \
             with the kitty graphics protocol (ESC _ G ... ESC \\), and {terminal} draws it \
             at its own size, one pixel per screen pixel.",
            l.view.w, l.view.h
        ),
        format!(
            "The rows under the line are a scroll region, set with DECSTBM (CSI {};{} r), \
             and origin mode, DECOM (CSI ? 6 h), counts the cursor's rows from the region's \
             top. So the shell's output scrolls inside those rows, and its cursor stays in them.",
            l.top + 1,
            l.top + l.rows
        ),
        format!(
            "The shell runs on a pseudo-terminal of its own, {} rows by {} columns. Boing \
             passes the shell's output through between frames, never inside an escape \
             sequence, and draws each frame between DECSC and DECRC (ESC 7, ESC 8), so the \
             shell's cursor stays where the shell left it.",
            l.rows, l.cols
        ),
    ];
    if on_vtium {
        paragraphs
            .push("Everything on this screen is one vtium console on Linux's text-mode VT.".into());
    }
    let width = l.text.cols as usize;
    let wrapped: Vec<Vec<String>> = paragraphs.iter().map(|p| wrap(p, width)).collect();
    let lines: usize = wrapped.iter().map(Vec::len).sum();
    let spaced = 1 + wrapped.len() + lines <= l.text.rows as usize;
    let mut out = wrap("Why this works", width);
    for p in wrapped {
        if spaced {
            out.push(String::new());
        }
        out.extend(p);
    }
    out.truncate(l.text.rows as usize);
    out
}

/// The rule above the shell's rows: what the rows are and how to leave,
/// and the frames a second once Boing has counted them.
fn shell_rule(l: &ShellLayout, fps: Option<f64>) -> String {
    let cols = l.cols as usize;
    let left = format!(
        "── shell, on a pseudo-terminal of {}x{}: type exit to leave ",
        l.cols, l.rows
    );
    let right = fps.map_or(String::new(), |f| format!(" {f:.1} frames a second ──"));
    let (ln, rn) = (left.chars().count(), right.chars().count());
    let mut rule: String = if ln + rn <= cols {
        left + &"─".repeat(cols - ln - rn) + &right
    } else {
        left
    };
    if rule.chars().count() > cols {
        rule = rule.chars().take(cols).collect();
    } else {
        let n = cols - rule.chars().count();
        rule.push_str(&"─".repeat(n));
    }
    rule
}

/// The escapes that draw the text and the rule, from the top left of the
/// screen with origin mode off. Each text line is padded with spaces to
/// the text's width, so it writes over what was there and never reaches
/// the picture's cells.
fn shell_screen(l: &ShellLayout, text: &[String], rule: &str) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(b"\x1b[0m\x1b(B");
    for row in 0..l.text.rows {
        let line = text.get(row as usize).map_or("", String::as_str);
        let pad = (l.text.cols as usize).saturating_sub(line.chars().count());
        let _ = write!(out, "\x1b[{};1H", row + 1);
        if row == 0 {
            let _ = write!(out, "\x1b[1m{line}\x1b[0m");
        } else {
            out.extend_from_slice(line.as_bytes());
        }
        out.extend(std::iter::repeat_n(b' ', pad));
    }
    let _ = write!(out, "\x1b[{};1H\x1b[2m{rule}\x1b[0m", l.rule + 1);
    out
}

/// What the escape scanner of `Relay` is in the middle of.
#[derive(Clone, Copy, PartialEq, Debug)]
enum Scan {
    Ground,
    /// A UTF-8 character with this many bytes still to come.
    Utf8(u8),
    /// An escape sequence, ESC and any intermediates, held in `seq`.
    Esc,
    /// A control sequence, ESC [ and its parameters, held in `seq`.
    Csi,
    /// A control sequence longer than SEQ_MAX, passed on as it comes.
    CsiLong,
    /// A string (OSC, DCS, APC, PM or SOS), passed on as it comes.
    Str,
    /// An ESC inside a string, which ST (ESC \) may follow.
    StrEsc,
}

/// The longest control sequence `Relay` holds back to read.
const SEQ_MAX: usize = 64;
/// How long a frame waits for the shell to restore a cursor it saved.
const SAVED_WAIT: Duration = Duration::from_millis(500);
/// DECERA over the scroll region: with origin mode on, the rectangle's rows
/// count from the region's top, and the terminal cuts it at the region's
/// bottom and the window's right edge.
const ERASE_REGION: &[u8] = b"\x1b[1;1;9999;9999$z";

/// The shell's output on its way to the terminal. It passes through as it
/// came, but for the sequences that would reach outside the shell's rows,
/// which `Relay` turns into ones that stay inside them, and `Relay` knows
/// where each escape sequence ends, so that a frame goes only between them.
struct Relay {
    scan: Scan,
    seq: Vec<u8>,
    /// The shell's first row on the screen, from 0, and its number of rows.
    top: u32,
    rows: u32,
    /// The scroll margins the shell set, from 1 in its own rows.
    margins: (u32, u32),
    /// Whether the shell turned origin mode on itself.
    origin: bool,
    /// When the shell saved its cursor, until it restores it: a frame's own
    /// DECSC would replace what the shell saved.
    saved: Option<Instant>,
}

impl Relay {
    fn new(top: u32, rows: u32) -> Relay {
        Relay {
            scan: Scan::Ground,
            seq: Vec::new(),
            top,
            rows,
            margins: (1, rows),
            origin: false,
            saved: None,
        }
    }

    /// The shell's rows moved or changed in number; the region is set anew,
    /// with the shell's margins at its edges.
    fn resize(&mut self, top: u32, rows: u32) {
        self.top = top;
        self.rows = rows;
        self.margins = (1, rows);
        self.origin = false;
    }

    /// Whether a frame may go now: the shell's output is between escape
    /// sequences and characters, and no cursor it saved waits to be
    /// restored, or it has waited SAVED_WAIT.
    fn may_draw(&self, now: Instant) -> bool {
        self.scan == Scan::Ground
            && self
                .saved
                .is_none_or(|t| now.duration_since(t) >= SAVED_WAIT)
    }

    /// Passes `input`, the shell's output, to `out`.
    fn relay(&mut self, input: &[u8], out: &mut Vec<u8>, now: Instant) {
        for &b in input {
            self.byte(b, out, now);
        }
    }

    fn byte(&mut self, b: u8, out: &mut Vec<u8>, now: Instant) {
        match self.scan {
            Scan::Ground => self.ground(b, out),
            Scan::Utf8(left) => {
                if b & 0xc0 == 0x80 {
                    out.push(b);
                    self.scan = if left > 1 {
                        Scan::Utf8(left - 1)
                    } else {
                        Scan::Ground
                    };
                } else {
                    self.scan = Scan::Ground;
                    self.ground(b, out);
                }
            }
            Scan::Esc => {
                self.seq.push(b);
                match b {
                    b'[' if self.seq.len() == 2 => self.scan = Scan::Csi,
                    b']' | b'P' | b'_' | b'^' | b'X' if self.seq.len() == 2 => {
                        out.extend_from_slice(&self.seq);
                        self.scan = Scan::Str;
                    }
                    // A new ESC replaces the unfinished sequence, as it
                    // does in the terminal.
                    0x1b => {
                        self.seq.clear();
                        self.seq.push(b);
                    }
                    0x18 | 0x1a => {
                        out.extend_from_slice(&self.seq);
                        self.scan = Scan::Ground;
                    }
                    0x00..=0x2f | 0x7f => {
                        if self.seq.len() > SEQ_MAX {
                            out.extend_from_slice(&self.seq);
                            self.scan = Scan::Ground;
                        }
                    }
                    _ => {
                        self.escape(out, now);
                        self.scan = Scan::Ground;
                    }
                }
            }
            Scan::Csi => {
                self.seq.push(b);
                match b {
                    0x40..=0x7e => {
                        self.csi(out, now);
                        self.scan = Scan::Ground;
                    }
                    0x1b => {
                        self.seq.clear();
                        self.seq.push(b);
                        self.scan = Scan::Esc;
                    }
                    0x18 | 0x1a => {
                        out.extend_from_slice(&self.seq);
                        self.scan = Scan::Ground;
                    }
                    _ => {
                        if self.seq.len() > SEQ_MAX {
                            out.extend_from_slice(&self.seq);
                            self.scan = Scan::CsiLong;
                        }
                    }
                }
            }
            Scan::CsiLong => match b {
                0x1b => {
                    self.seq.clear();
                    self.seq.push(b);
                    self.scan = Scan::Esc;
                }
                0x40..=0x7e | 0x18 | 0x1a => {
                    out.push(b);
                    self.scan = Scan::Ground;
                }
                _ => out.push(b),
            },
            Scan::Str => match b {
                0x1b => self.scan = Scan::StrEsc,
                0x07 | 0x18 | 0x1a => {
                    out.push(b);
                    self.scan = Scan::Ground;
                }
                _ => out.push(b),
            },
            Scan::StrEsc => {
                if b == b'\\' {
                    out.extend_from_slice(b"\x1b\\");
                    self.scan = Scan::Ground;
                } else {
                    // The ESC ends the string and begins an escape sequence.
                    self.seq.clear();
                    self.seq.push(0x1b);
                    self.scan = Scan::Esc;
                    self.byte(b, out, now);
                }
            }
        }
    }

    fn ground(&mut self, b: u8, out: &mut Vec<u8>) {
        match b {
            0x1b => {
                self.seq.clear();
                self.seq.push(b);
                self.scan = Scan::Esc;
            }
            0xc0..=0xdf => {
                out.push(b);
                self.scan = Scan::Utf8(1);
            }
            0xe0..=0xef => {
                out.push(b);
                self.scan = Scan::Utf8(2);
            }
            0xf0..=0xf7 => {
                out.push(b);
                self.scan = Scan::Utf8(3);
            }
            _ => out.push(b),
        }
    }

    /// The scroll region and origin mode again.
    fn region(&self, out: &mut Vec<u8>) {
        let _ = write!(
            out,
            "\x1b[{};{}r\x1b[?6h",
            self.top + 1,
            self.top + self.rows
        );
    }

    /// An escape sequence, ESC to its final byte, is in `seq`.
    fn escape(&mut self, out: &mut Vec<u8>, now: Instant) {
        match self.seq.as_slice() {
            // RIS would clear the whole screen and delete the picture:
            // DECSTR resets the modes instead, and the region is set again,
            // cleared, with the cursor at its top left.
            b"\x1bc" => {
                out.extend_from_slice(b"\x1b[!p");
                self.region(out);
                out.extend_from_slice(ERASE_REGION);
                self.margins = (1, self.rows);
                self.origin = false;
                self.saved = None;
            }
            // DECALN fills the whole screen with E: it fills the region.
            b"\x1b#8" => {
                self.margins = (1, self.rows);
                self.region(out);
                out.extend_from_slice(b"\x1b[69;1;1;9999;9999$x");
            }
            b"\x1b7" => {
                self.saved = Some(now);
                out.extend_from_slice(&self.seq);
            }
            b"\x1b8" => {
                self.saved = None;
                out.extend_from_slice(&self.seq);
            }
            _ => out.extend_from_slice(&self.seq),
        }
    }

    /// A control sequence, ESC [ to its final byte, is in `seq`.
    fn csi(&mut self, out: &mut Vec<u8>, now: Instant) {
        let seq = std::mem::take(&mut self.seq);
        let body = &seq[2..seq.len() - 1];
        let fin = seq[seq.len() - 1];
        let (marker, rest) = match body.first() {
            Some(&m @ b'<'..=b'?') => (Some(m), &body[1..]),
            _ => (None, body),
        };
        let split = rest
            .iter()
            .position(|c| !(b'0'..=b';').contains(c))
            .unwrap_or(rest.len());
        let (params, inter) = rest.split_at(split);
        // Plain numbers between semicolons, an empty one 0; sub-parameters
        // and anything else leave the sequence as it is.
        let nums: Option<Vec<u32>> = if params.contains(&b':') || inter.iter().any(|c| *c > 0x2f) {
            None
        } else {
            params
                .split(|&c| c == b';')
                .map(|p| match p {
                    b"" => Some(0),
                    _ => std::str::from_utf8(p).ok()?.parse().ok(),
                })
                .collect()
        };
        let done = match (marker, inter, fin, nums.as_deref()) {
            (None, b"", b'r', Some(p)) => {
                self.set_margins(p, out);
                true
            }
            (None, b"", b'H' | b'f' | b'd', Some(p)) => self.address(p, fin, out),
            // ED 2 would erase the whole screen and delete the picture.
            (None, b"", b'J', Some([2])) => {
                out.extend_from_slice(ERASE_REGION);
                true
            }
            (Some(b'?'), b"", b'h' | b'l', Some(p)) => {
                self.modes(p, fin == b'h', out);
                true
            }
            // DECSTR resets the margins and origin mode.
            (None, b"!", b'p', _) => {
                out.extend_from_slice(&seq);
                self.region(out);
                self.margins = (1, self.rows);
                self.origin = false;
                self.saved = None;
                true
            }
            (None, b"", b's', _) if params.is_empty() => {
                self.saved = Some(now);
                false
            }
            (None, b"", b'u', _) if params.is_empty() => {
                self.saved = None;
                false
            }
            _ => false,
        };
        if !done {
            out.extend_from_slice(&seq);
        }
        self.seq = seq;
    }

    /// DECSTBM: the shell's margins, in its own rows, moved down to its
    /// rows on the screen and kept inside them.
    fn set_margins(&mut self, p: &[u32], out: &mut Vec<u8>) {
        let t = p.first().copied().unwrap_or(0).max(1);
        let b = match p.get(1).copied().unwrap_or(0) {
            0 => self.rows,
            b => b.min(self.rows),
        };
        // A region of one row or none is ignored, as the terminal ignores it.
        if t >= b {
            return;
        }
        self.margins = (t, b);
        let _ = write!(out, "\x1b[{};{}r", self.top + t, self.top + b);
    }

    /// CUP, HVP and VPA. With origin mode on, the terminal counts rows from
    /// the top margin; when the shell set its top margin below its first
    /// row and did not ask for origin mode, the row moves up by as much.
    fn address(&self, p: &[u32], fin: u8, out: &mut Vec<u8>) -> bool {
        let shift = if self.origin { 0 } else { self.margins.0 - 1 };
        if shift == 0 {
            return false;
        }
        let row = p[0].max(1).saturating_sub(shift).max(1);
        let _ = match (fin, p.get(1)) {
            (b'H' | b'f', Some(col)) => write!(out, "\x1b[{row};{col}{}", fin as char),
            _ => write!(out, "\x1b[{row}{}", fin as char),
        };
        true
    }

    /// DECSET and DECRST. Boing keeps origin mode on, and the shell's rows
    /// stay the screen it has: the alternate screen's modes clear its rows
    /// instead of switching screens, and DECCOLM, which would clear the
    /// whole screen, goes no further.
    fn modes(&mut self, p: &[u32], set: bool, out: &mut Vec<u8>) {
        let mut keep = Vec::new();
        let (mut home, mut erase) = (false, false);
        for &m in p {
            match m {
                6 => {
                    self.origin = set;
                    home = true;
                }
                47 | 1047 | 1049 => erase = true,
                3 => {}
                _ => keep.push(m.to_string()),
            }
        }
        if !keep.is_empty() {
            let _ = write!(
                out,
                "\x1b[?{}{}",
                keep.join(";"),
                if set { 'h' } else { 'l' }
            );
        }
        if erase {
            out.extend_from_slice(ERASE_REGION);
        }
        if home || (erase && !set) {
            out.extend_from_slice(b"\x1b[H");
        }
    }
}

/// Before the picture in each frame with --shell: save the cursor, with the
/// shell's pen and origin mode (DECSC), and turn origin mode off, so that
/// the picture's row counts from the top of the screen.
const FRAME_BEFORE: &[u8] = b"\x1b7\x1b[?6l";
/// After the picture: origin mode on again, and the shell's cursor back
/// (DECRC), which also restores its pen and its origin mode.
const FRAME_AFTER: &[u8] = b"\x1b[?6h\x1b8";

/// A frame with --shell: the picture at its corner, then `extra` (the text,
/// the rule, the bell), between FRAME_BEFORE and FRAME_AFTER, inside one
/// synchronized update.
fn shell_frame<'a>(
    enc: &'a mut Encoder,
    img: &Image,
    l: &ShellLayout,
    raw: bool,
    extra: &mut Vec<u8>,
) -> &'a [u8] {
    extra.extend_from_slice(FRAME_AFTER);
    enc.frame_in(img, l.view.place, false, raw, FRAME_BEFORE, extra)
}

/// What Boing writes when it ends with --shell, before `Restore`'s own
/// escapes: CAN ends any sequence the shell left unfinished; then the pen,
/// origin mode, the scroll region, the cursor and keypad keys, mouse
/// reporting and bracketed paste go back to their defaults, and the screen
/// is cleared.
const SHELL_RESTORE: &[u8] = b"\x18\x1b[?2026l\x1b[0m\x1b[?6l\x1b[r\x1b[?1l\x1b>\
\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?2004l\x1b[2J";

/// The size of the window, in cells and pixels.
type Size = (u32, u32, u32, u32);

fn layout_for(size: Size, o: &Options) -> Result<ShellLayout, String> {
    let (rows, cols, xpix, ypix) = size;
    shell_layout(rows, cols, xpix, ypix, o.width, o.shell_rows)
}

/// Boing with --shell: the ball, the text and the rule above, and $SHELL on
/// a pseudo-terminal of its own in the rows below, until the shell ends.
fn shell(o: &Options) -> io::Result<()> {
    use std::os::unix::io::AsRawFd;
    use std::os::unix::process::CommandExt;
    use std::process::Command;

    let mut size = term::size();
    let mut l = layout_for(size, o).map_err(io::Error::other)?;
    let on_vtium = std::env::var_os("TERM_PROGRAM").is_some_and(|v| v == "vtium");
    let program = std::env::var("SHELL")
        .ok()
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "/bin/sh".into());

    let (master, path) = term::open_pty()?;
    let mfd = master.as_raw_fd();
    term::set_size(mfd, l.rows, l.cols, l.xpix, l.ypix)?;
    let tty = term::open_tty(&path)?;
    let restore = Restore {
        saved: term::raw_all()?,
        id: SHELL_IMAGE_ID,
        first: SHELL_RESTORE,
    };
    // The shell's terminal starts with the settings this one had.
    term::set_attrs(tty.as_raw_fd(), &restore.saved)?;
    let mut cmd = Command::new(&program);
    cmd.stdin(tty.try_clone()?)
        .stdout(tty.try_clone()?)
        .stderr(tty);
    // SAFETY: take_terminal calls only setsid and ioctl, which are safe to
    // call between fork and exec.
    unsafe {
        cmd.pre_exec(term::take_terminal);
    }
    let mut child = cmd
        .spawn()
        .map_err(|e| io::Error::new(e.kind(), format!("{program}: {e}")))?;
    // The command holds the shell's terminal open until it goes, and the
    // shell's end shows on the master only once no one holds it.
    drop(cmd);

    let mut out = io::stdout().lock();
    out.write_all(b"\x1b[?1049h\x1b[0m\x1b[r\x1b[?6l\x1b[2J")?;
    out.write_all(&shell_screen(
        &l,
        &shell_text(&l, on_vtium),
        &shell_rule(&l, None),
    ))?;
    out.write_all(l.region().as_bytes())?;
    out.flush()?;

    let mut enc = Encoder::with_id(SHELL_IMAGE_ID);
    let mut scene = Scene::new(l.view.w, l.view.h, o.tilt.to_radians());
    let mut frame = Image::new(l.view.w, l.view.h, BACKGROUND);
    let mut relay = Relay::new(l.top, l.rows);
    let mut relayed = Vec::new();
    let mut buf = vec![0u8; 16384];
    let mut keys = [0u8; 256];
    let mut after = Vec::new();

    let frame_time = Duration::from_secs_f64(1.0 / o.fps);
    let start = Instant::now();
    let mut next = start;
    let (mut counted_at, mut counted) = (start, 0u32);
    let mut fps = None;
    let mut redraw = false;
    let mut last_bounce = 0i64;
    let mut n = 0u64;
    loop {
        let now = Instant::now();
        if now >= next && relay.may_draw(now) {
            if n.is_multiple_of(8) && term::size() != size {
                size = term::size();
                if let Ok(new) = layout_for(size, o) {
                    if new != l {
                        // Clear the screen and lay it out anew; the shell
                        // learns its new size through SIGWINCH.
                        out.write_all(b"\x1b[0m\x1b[r\x1b[?6l\x1b[2J")?;
                        if (new.view.w, new.view.h) != (l.view.w, l.view.h) {
                            scene = Scene::new(new.view.w, new.view.h, o.tilt.to_radians());
                            frame = Image::new(new.view.w, new.view.h, BACKGROUND);
                        }
                        l = new;
                        term::set_size(mfd, l.rows, l.cols, l.xpix, l.ypix)?;
                        relay.resize(l.top, l.rows);
                        out.write_all(l.region().as_bytes())?;
                        redraw = true;
                    }
                }
            }
            let t = start.elapsed().as_secs_f64() * o.speed;
            let (cx, cy, phase) = scene.state(t, o);
            scene.render(&mut frame, cx, cy, phase);
            after.clear();
            if redraw {
                after.extend(shell_screen(
                    &l,
                    &shell_text(&l, on_vtium),
                    &shell_rule(&l, fps),
                ));
                redraw = false;
            }
            let bounce = (t / o.bounce).floor() as i64;
            if o.bell && bounce != last_bounce {
                after.push(0x07);
            }
            last_bounce = bounce;
            out.write_all(shell_frame(&mut enc, &frame, &l, o.raw, &mut after))?;
            out.flush()?;
            n += 1;
            counted += 1;
            next += frame_time;
            if next < now {
                next = now;
            }
        }
        // Once a second: the frames a second, and the text and the rule
        // drawn again, in case the shell wrote over them.
        let since = counted_at.elapsed();
        if since >= Duration::from_secs(1) {
            fps = Some(counted as f64 / since.as_secs_f64());
            (counted_at, counted) = (Instant::now(), 0);
            redraw = true;
        }

        let now = Instant::now();
        let wait = if relay.may_draw(now) {
            next.saturating_duration_since(now).as_millis() as i32
        } else {
            10
        };
        let [typed, output] = term::ready([0, mfd], wait);
        if typed {
            let k = term::read_fd(0, &mut keys)?;
            if k == 0 {
                break;
            }
            (&master).write_all(&keys[..k])?;
        }
        let mut ended = false;
        if output {
            match term::read_fd(mfd, &mut buf) {
                Ok(0) | Err(_) => ended = true,
                Ok(k) => {
                    relayed.clear();
                    relay.relay(&buf[..k], &mut relayed, Instant::now());
                    out.write_all(&relayed)?;
                    out.flush()?;
                }
            }
        }
        if ended || child.try_wait()?.is_some() {
            // What the shell wrote last, then the end.
            while term::ready([mfd], 0)[0] {
                match term::read_fd(mfd, &mut buf) {
                    Ok(k) if k > 0 => {
                        relayed.clear();
                        relay.relay(&buf[..k], &mut relayed, Instant::now());
                        out.write_all(&relayed)?;
                    }
                    _ => break,
                }
            }
            break;
        }
    }
    out.flush()?;
    drop(out);
    drop(restore);
    drop(master);
    let _ = child.try_wait();
    Ok(())
}

fn main() {
    let o = match parse_args(std::env::args().skip(1)) {
        Ok(o) => o,
        Err(e) => {
            eprintln!("boing: {e}");
            std::process::exit(2);
        }
    };
    if let Some(count) = o.bench {
        if let Err(e) = bench(&o, count) {
            eprintln!("boing: {e}");
            std::process::exit(1);
        }
        return;
    }
    if !term::is_tty(0) || !term::is_tty(1) {
        eprintln!("boing: needs an interactive terminal (or use --bench N)");
        std::process::exit(2);
    }
    let run = if o.shell { shell(&o) } else { animate(&o) };
    if let Err(e) = run {
        eprintln!("boing: {e}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn options(args: &[&str]) -> Options {
        parse_args(args.iter().map(|a| a.to_string())).unwrap()
    }

    /// (cols, rows, xpix, ypix): the browser demo's window, a 1080p laptop,
    /// the size guessed when the terminal reports none, and a 1440p screen
    /// with 10x20 cells.
    const WINDOWS: [(u32, u32, u32, u32); 4] = [
        (128, 57, 1024, 912),
        (240, 67, 1920, 1080),
        (80, 24, 800, 480),
        (256, 72, 2560, 1440),
    ];
    const FILLS: [f64; 4] = [0.25, 0.5, 0.9, 1.0];

    /// The first escape's control data, between ESC _ G and the semicolon.
    fn control(escapes: &[u8]) -> String {
        let s = String::from_utf8_lossy(escapes);
        let start = s.find("\x1b_G").unwrap() + 3;
        let end = start + s[start..].find(';').unwrap();
        s[start..end].to_string()
    }

    #[test]
    fn by_default_the_picture_is_the_pixel_size_of_the_cells_it_covers() {
        for (cols, rows, xpix, ypix) in WINDOWS {
            for fill in FILLS {
                let o = Options {
                    fill,
                    ..Options::default()
                };
                let v = view(rows, cols, xpix, ypix, &o);
                let (cw, ch) = ((xpix / cols) as usize, (ypix / rows) as usize);
                let at = format!("{xpix}x{ypix} at {fill}: {v:?}");
                assert!(!v.scaled, "{at}");
                assert_eq!(v.w, v.place.cols as usize * cw, "{at}");
                assert_eq!(v.h, v.place.rows as usize * ch, "{at}");
                assert!(
                    v.place.left + v.place.cols <= cols && v.place.top + v.place.rows <= rows,
                    "{at}"
                );
                assert_eq!(
                    (v.place.left, v.place.top),
                    ((cols - v.place.cols) / 2, (rows - v.place.rows) / 2),
                    "{at}"
                );
            }
        }
    }

    #[test]
    fn the_view_is_4_3_and_takes_fill_of_the_window_to_within_a_cell() {
        for (cols, rows, xpix, ypix) in WINDOWS {
            for fill in FILLS {
                let v = view(
                    rows,
                    cols,
                    xpix,
                    ypix,
                    &Options {
                        fill,
                        ..Options::default()
                    },
                );
                let (cw, ch) = ((xpix / cols) as f64, (ypix / rows) as f64);
                let (w, h) = (v.w as f64, v.h as f64);
                let at = format!("{xpix}x{ypix} at {fill}: {v:?}");
                // The 4:3 view that fill gives, before it is snapped to cells.
                let want = (xpix as f64 * fill).min(ypix as f64 * fill * 4.0 / 3.0);
                assert!((w - want).abs() <= cw / 2.0, "{at}: width {w}, want {want}");
                assert!(
                    (h - w * 0.75).abs() <= ch / 2.0,
                    "{at}: height {h}, want {}",
                    w * 0.75
                );
            }
        }
    }

    #[test]
    fn known_windows_give_known_pictures() {
        let at = |cols, rows, xpix, ypix, fill| {
            let v = view(
                rows,
                cols,
                xpix,
                ypix,
                &Options {
                    fill,
                    ..Options::default()
                },
            );
            (v.w, v.h, v.place)
        };
        // The browser demo at the wrapper's --fill 0.5: 64x24 cells of 8x16.
        assert_eq!(
            at(128, 57, 1024, 912, 0.5),
            (
                512,
                384,
                Placement {
                    top: 16,
                    left: 32,
                    rows: 24,
                    cols: 64
                }
            )
        );
        // A 1080p laptop with 8x16 cells at the default 0.9: 67 rows of 16
        // pixels leave 8 of the 1080 spare.
        assert_eq!(
            at(240, 67, 1920, 1080, 0.9),
            (
                1296,
                976,
                Placement {
                    top: 3,
                    left: 39,
                    rows: 61,
                    cols: 162
                }
            )
        );
    }

    #[test]
    fn an_explicit_width_is_drawn_1_1_in_the_cells_it_covers() {
        let o = options(&["--width", "640"]);
        let v = view(67, 240, 1920, 1080, &o);
        assert!(!v.scaled);
        assert_eq!((v.w, v.h), (640, 480));
        assert_eq!(
            v.place,
            Placement {
                top: 18,
                left: 80,
                rows: 30,
                cols: 80
            }
        );
        // 100 pixels over cells of 8x16 cover 13 columns, the last one in part.
        let v = view(67, 240, 1920, 1080, &options(&["--width", "100"]));
        assert_eq!((v.w, v.h, v.place.cols, v.place.rows), (100, 75, 13, 5));
        // A picture larger than the window starts at its top left corner.
        let v = view(24, 80, 800, 480, &options(&["--width", "4096"]));
        assert_eq!(
            v.place,
            Placement {
                top: 0,
                left: 0,
                rows: 24,
                cols: 80
            }
        );
    }

    #[test]
    fn scale_renders_the_width_and_lets_the_terminal_scale_it_to_fill() {
        for (cols, rows, xpix, ypix) in WINDOWS {
            let v = view(
                rows,
                cols,
                xpix,
                ypix,
                &options(&["--scale", "--fill", "0.5"]),
            );
            assert!(v.scaled);
            assert_eq!((v.w, v.h), (320, 240));
            assert_eq!(v.place, placement(rows, cols, xpix, ypix, 0.5));
            let v = view(
                rows,
                cols,
                xpix,
                ypix,
                &options(&["--width", "200", "--scale"]),
            );
            assert_eq!((v.w, v.h), (200, 150));
        }
    }

    #[test]
    fn options_default_to_1_1_with_no_width() {
        let o = options(&[]);
        assert!(!o.scale);
        assert_eq!(o.width, None);
        assert_eq!(o.fill, 0.9);
        assert!(parse_args(["--width", "32"].iter().map(|a| a.to_string())).is_err());
    }

    #[test]
    fn a_1_1_picture_is_placed_with_no_cell_scaling() {
        let v = view(57, 128, 1024, 912, &options(&["--fill", "0.5"]));
        let img = Image::new(v.w, v.h, BACKGROUND);
        for raw in [false, true] {
            let c = control(Encoder::new().frame(&img, v.place, v.scaled, raw));
            let keys: Vec<&str> = c
                .split(',')
                .map(|kv| kv.split('=').next().unwrap())
                .collect();
            assert!(c.contains("s=512,v=384,"), "{c}");
            assert!(!keys.contains(&"c") && !keys.contains(&"r"), "{c}");
        }
        let v = view(57, 128, 1024, 912, &options(&["--scale"]));
        let c = control(Encoder::new().frame(
            &Image::new(v.w, v.h, BACKGROUND),
            v.place,
            v.scaled,
            false,
        ));
        assert!(
            c.contains(&format!(
                "s=320,v=240,c={},r={},",
                v.place.cols, v.place.rows
            )),
            "{c}"
        );
    }

    #[test]
    fn the_escape_moves_to_the_view_corner() {
        let v = view(57, 128, 1024, 912, &options(&["--fill", "0.5"]));
        let mut enc = Encoder::new();
        let out = enc.frame(&Image::new(v.w, v.h, BACKGROUND), v.place, v.scaled, false);
        assert!(out.starts_with(b"\x1b[?2026h\x1b[17;33H\x1b_G"));
        assert!(out.ends_with(b"\x1b[?2026l"));
    }

    // ------------------------------------------------------------ --shell

    /// The browser demo's window: 1024x912 pixels, 128x48 cells of 8x19.
    const DEMO: (u32, u32, u32, u32) = (48, 128, 1024, 912);

    fn demo_layout() -> ShellLayout {
        let (rows, cols, xpix, ypix) = DEMO;
        shell_layout(rows, cols, xpix, ypix, None, None).unwrap()
    }

    fn relayed(r: &mut Relay, input: &[u8]) -> Vec<u8> {
        let mut out = Vec::new();
        r.relay(input, &mut out, Instant::now());
        out
    }

    #[test]
    fn shell_takes_an_optional_row_count() {
        let o = options(&["--shell"]);
        assert!(o.shell && o.shell_rows.is_none());
        let o = options(&["--shell", "6", "--fps", "10"]);
        assert_eq!((o.shell, o.shell_rows, o.fps), (true, Some(6), 10.0));
        let o = options(&["--shell", "--fps", "10"]);
        assert_eq!((o.shell_rows, o.fps), (None, 10.0));
        let err = |a: &[&str]| parse_args(a.iter().map(|a| a.to_string())).is_err();
        assert!(err(&["--shell", "0"]));
        assert!(err(&["--shell", "--scale"]));
    }

    #[test]
    fn the_demo_window_gives_the_ball_320x240_upper_right_and_the_shell_34_rows() {
        let l = demo_layout();
        assert_eq!((l.view.w, l.view.h, l.view.scaled), (320, 240, false));
        assert_eq!(
            l.view.place,
            Placement {
                top: 0,
                left: 88,
                rows: 13,
                cols: 40
            }
        );
        assert_eq!(
            l.text,
            Placement {
                top: 0,
                left: 0,
                rows: 13,
                cols: 86
            }
        );
        assert_eq!((l.rule, l.top, l.rows, l.cols), (13, 14, 34, 128));
        assert_eq!((l.xpix, l.ypix), (1024, 646));
        assert_eq!(l.region(), "\x1b[15;48r\x1b[?6h");
    }

    #[test]
    fn shell_rows_given_leave_the_ball_its_size_and_the_text_the_rest() {
        let (rows, cols, xpix, ypix) = DEMO;
        let l = shell_layout(rows, cols, xpix, ypix, None, Some(6)).unwrap();
        assert_eq!((l.view.w, l.view.h), (320, 240));
        assert_eq!((l.text.rows, l.rule, l.top, l.rows), (41, 41, 42, 6));
        assert_eq!((l.xpix, l.ypix), (1024, 114));
        assert_eq!(l.region(), "\x1b[43;48r\x1b[?6h");
    }

    #[test]
    fn the_ball_shrinks_only_to_fit_above_the_shell_or_beside_30_columns_of_text() {
        // Rows: 7 rows of 19 pixels above the rule hold 177x132.
        let (rows, cols, xpix, ypix) = DEMO;
        let l = shell_layout(rows, cols, xpix, ypix, None, Some(40)).unwrap();
        assert_eq!((l.view.w, l.view.h, l.view.place.rows), (177, 132, 7));
        // Columns: 60 columns of 8 pixels leave 28 for the picture, 224x168.
        let l = shell_layout(48, 60, 480, 912, None, None).unwrap();
        assert_eq!((l.view.w, l.view.h, l.view.place.cols), (224, 168, 28));
        assert_eq!(l.text.cols, TEXT_MIN_COLS);
        // --width sets the size the rule shrinks from.
        let l = shell_layout(rows, cols, xpix, ypix, Some(480), None).unwrap();
        assert_eq!(
            (l.view.w, l.view.h, l.view.place.rows, l.rows),
            (480, 360, 19, 28)
        );
        // Too little room for a picture of 64 pixels.
        assert!(shell_layout(10, 20, 160, 190, None, None).is_err());
        assert!(shell_layout(rows, cols, xpix, ypix, None, Some(46)).is_err());
    }

    #[test]
    fn the_layout_parts_never_overlap_and_take_the_whole_window() {
        let windows = [
            DEMO,
            (67, 240, 1920, 1080),
            (24, 80, 800, 480),
            (72, 256, 2560, 1440),
            (30, 70, 560, 570),
        ];
        for (rows, cols, xpix, ypix) in windows {
            for shell_rows in [None, Some(1), Some(6), Some(rows / 2)] {
                for width in [None, Some(64), Some(640)] {
                    let Ok(l) = shell_layout(rows, cols, xpix, ypix, width, shell_rows) else {
                        continue;
                    };
                    let at = format!("{cols}x{rows} {shell_rows:?} {width:?}: {l:?}");
                    let (cw, ch) = ((xpix / cols) as usize, (ypix / rows) as usize);
                    let p = l.view.place;
                    assert_eq!(l.view.h, l.view.w * 3 / 4, "{at}");
                    assert!(l.view.w <= width.unwrap_or(320), "{at}");
                    assert!(l.view.w <= p.cols as usize * cw, "{at}");
                    assert!(l.view.h <= p.rows as usize * ch, "{at}");
                    assert_eq!((p.top, p.left + p.cols), (0, cols), "{at}");
                    assert!(p.rows <= l.rule, "{at}");
                    assert!(l.text.cols + TEXT_GAP <= p.left, "{at}");
                    assert!(l.text.cols >= TEXT_MIN_COLS, "{at}");
                    assert_eq!((l.text.rows, l.top), (l.rule, l.rule + 1), "{at}");
                    assert_eq!(l.top + l.rows, rows, "{at}");
                    if let Some(n) = shell_rows {
                        assert_eq!(l.rows, n, "{at}");
                    } else {
                        assert!(l.rows >= SHELL_MIN_ROWS, "{at}");
                    }
                    assert_eq!(
                        (l.xpix, l.ypix),
                        (cols * cw as u32, l.rows * ch as u32),
                        "{at}"
                    );
                }
            }
        }
    }

    #[test]
    fn the_text_fits_its_box_and_names_what_the_layout_does() {
        let l = demo_layout();
        let text = shell_text(&l, true);
        assert!(text.len() <= l.text.rows as usize);
        for line in &text {
            assert!(line.chars().count() <= l.text.cols as usize, "{line}");
        }
        let flat = text.join(" ");
        for want in [
            "320x240",
            "kitty graphics protocol",
            "DECSTBM (CSI 15;48 r)",
            "DECOM (CSI ? 6 h)",
            "34 rows by 128 columns",
            "DECSC and DECRC (ESC 7, ESC 8)",
            "one vtium console on Linux's text-mode VT",
        ] {
            assert!(flat.contains(want), "{want} in {flat}");
        }
        assert!(!shell_text(&l, false).join(" ").contains("vtium"));
        // With room to spare, a blank line parts the paragraphs.
        let (rows, cols, xpix, ypix) = DEMO;
        let tall = shell_layout(rows, cols, xpix, ypix, None, Some(6)).unwrap();
        let text = shell_text(&tall, true);
        assert_eq!(text.iter().filter(|t| t.is_empty()).count(), 4);
        let rule = shell_rule(&l, Some(24.96));
        assert_eq!(rule.chars().count(), 128);
        assert!(rule.contains("type exit to leave") && rule.ends_with(" 25.0 frames a second ──"));
        assert_eq!(shell_rule(&l, None).chars().count(), 128);
    }

    #[test]
    fn wrap_breaks_at_spaces_and_cuts_a_word_too_long() {
        assert_eq!(wrap("a bb ccc dddd", 6), ["a bb", "ccc", "dddd"]);
        assert_eq!(wrap("aa bbb cc", 6), ["aa bbb", "cc"]);
        assert_eq!(wrap("abcdefgh ij", 3), ["abc", "def", "gh", "ij"]);
        assert!(wrap("", 10).is_empty());
    }

    #[test]
    fn the_screen_escapes_stay_left_of_the_picture() {
        let l = demo_layout();
        let screen = shell_screen(&l, &shell_text(&l, true), &shell_rule(&l, None));
        let s = String::from_utf8(screen).unwrap();
        // Each part starts at a cursor move to column 1; what it writes,
        // without its SGR escapes, is as wide as the text's box, or for the
        // rule on row 14, the window.
        let parts: Vec<&str> = s.split("\x1b[").collect();
        let mut rows = Vec::new();
        for (i, part) in parts.iter().enumerate() {
            let Some((row, text)) = part.split_once(";1H") else {
                continue;
            };
            let mut visible: String = text.into();
            for more in &parts[i + 1..] {
                match more.split_once('m') {
                    Some((sgr, rest))
                        if sgr.chars().all(|c| c.is_ascii_digit()) && !more.contains(";1H") =>
                    {
                        visible.push_str(rest)
                    }
                    _ => break,
                }
            }
            let row: u32 = row.parse().unwrap();
            let width = if row == 14 { 128 } else { 86 };
            assert_eq!(visible.chars().count(), width, "row {row}: {visible:?}");
            rows.push(row);
        }
        assert_eq!(rows, (1..=14).collect::<Vec<u32>>());
        assert!(!s.contains("\x1b[2J") && !s.contains("\x1b[K"));
    }

    #[test]
    fn a_shell_frame_saves_the_cursor_and_places_the_picture_with_origin_mode_off() {
        let l = demo_layout();
        let img = Image::new(l.view.w, l.view.h, BACKGROUND);
        let mut enc = Encoder::with_id(SHELL_IMAGE_ID);
        let mut extra = b"TEXT".to_vec();
        let out = shell_frame(&mut enc, &img, &l, false, &mut extra).to_vec();
        assert!(
            out.starts_with(b"\x1b[?2026h\x1b7\x1b[?6l\x1b[1;89H\x1b_Ga=T,i=2,p=1,"),
            "{:?}",
            String::from_utf8_lossy(&out[..40])
        );
        assert!(out.ends_with(b"\x1b\\TEXT\x1b[?6h\x1b8\x1b[?2026l"));
        let c = control(&out);
        assert!(
            c.contains("s=320,v=240,") && !c.contains("c=") && !c.contains("r="),
            "{c}"
        );
        // Every graphics escape is whole: each ESC _ G ends with ESC \ before
        // the next ESC.
        let s = String::from_utf8_lossy(&out);
        for part in s.split("\x1b_G").skip(1) {
            let end = part.find('\x1b').unwrap();
            assert!(part[end..].starts_with("\x1b\\"));
        }
    }

    #[test]
    fn the_relay_passes_text_and_holds_frames_inside_sequences_and_characters() {
        let mut r = Relay::new(14, 34);
        let now = Instant::now();
        assert_eq!(
            relayed(&mut r, b"ls\r\nbin  etc\r\n"),
            b"ls\r\nbin  etc\r\n"
        );
        assert!(r.may_draw(now));
        for (first, second) in [
            (&b"\x1b[3"[..], &b"1mred"[..]),
            (b"\x1b", b"[0m"),
            (b"\xe2\x94", b"\x80"),
            (b"\xc3", b"\xa9"),
            (b"\xf0\x9f", b"\x8e\xb1"),
            (b"\x1b]0;title", b"\x07"),
            (b"\x1b_Gi=5;AAAA\x1b", b"\\"),
            (b"\x1b(", b"B"),
        ] {
            let mut out = relayed(&mut r, first);
            assert!(!r.may_draw(now), "{first:?}");
            out.extend(relayed(&mut r, second));
            assert!(r.may_draw(now), "{first:?} {second:?}");
            let mut whole = first.to_vec();
            whole.extend_from_slice(second);
            assert_eq!(out, whole);
        }
        // Sub-parameters and unknown sequences pass as they are.
        assert_eq!(
            relayed(&mut r, b"\x1b[38:2::1:2:3m\x1b[>1u\x1b[3J"),
            b"\x1b[38:2::1:2:3m\x1b[>1u\x1b[3J"
        );
    }

    #[test]
    fn the_relay_keeps_the_shells_scroll_region_and_erases_inside_its_rows() {
        let mut r = Relay::new(14, 34);
        // DECSTBM moves down to the shell's rows and stays inside them.
        assert_eq!(relayed(&mut r, b"\x1b[r"), b"\x1b[15;48r");
        assert_eq!(relayed(&mut r, b"\x1b[2;10r"), b"\x1b[16;24r");
        assert_eq!(relayed(&mut r, b"\x1b[1;99r"), b"\x1b[15;48r");
        assert_eq!(relayed(&mut r, b"\x1b[5;5r"), b"");
        // ED 2 erases the shell's rows alone; ED 0 passes.
        assert_eq!(
            relayed(&mut r, b"\x1b[H\x1b[2J"),
            b"\x1b[H\x1b[1;1;9999;9999$z"
        );
        assert_eq!(relayed(&mut r, b"\x1b[J"), b"\x1b[J");
        // Origin mode stays Boing's, and the alternate screen is the same rows.
        assert_eq!(relayed(&mut r, b"\x1b[?6h"), b"\x1b[H");
        assert_eq!(relayed(&mut r, b"\x1b[?6l"), b"\x1b[H");
        assert_eq!(
            relayed(&mut r, b"\x1b[?1049;25h"),
            b"\x1b[?25h\x1b[1;1;9999;9999$z"
        );
        assert_eq!(
            relayed(&mut r, b"\x1b[?1049l"),
            b"\x1b[1;1;9999;9999$z\x1b[H"
        );
        assert_eq!(relayed(&mut r, b"\x1b[?2004h"), b"\x1b[?2004h");
        // RIS and DECSTR set the region again.
        assert_eq!(
            relayed(&mut r, b"\x1bc"),
            b"\x1b[!p\x1b[15;48r\x1b[?6h\x1b[1;1;9999;9999$z"
        );
        assert_eq!(relayed(&mut r, b"\x1b[!p"), b"\x1b[!p\x1b[15;48r\x1b[?6h");
    }

    #[test]
    fn rows_below_a_top_margin_move_up_by_it_while_origin_mode_is_the_shells_own() {
        let mut r = Relay::new(14, 34);
        assert_eq!(relayed(&mut r, b"\x1b[5H"), b"\x1b[5H");
        relayed(&mut r, b"\x1b[3;20r");
        assert_eq!(relayed(&mut r, b"\x1b[5;7H"), b"\x1b[3;7H");
        assert_eq!(relayed(&mut r, b"\x1b[10d"), b"\x1b[8d");
        assert_eq!(relayed(&mut r, b"\x1b[1H"), b"\x1b[1H");
        relayed(&mut r, b"\x1b[?6h");
        assert_eq!(relayed(&mut r, b"\x1b[5;7H"), b"\x1b[5;7H");
    }

    #[test]
    fn a_cursor_the_shell_saved_holds_frames_until_it_is_restored_or_half_a_second() {
        let mut r = Relay::new(14, 34);
        let t = Instant::now();
        let mut out = Vec::new();
        r.relay(b"\x1b7", &mut out, t);
        assert!(!r.may_draw(t));
        assert!(r.may_draw(t + SAVED_WAIT));
        r.relay(b"x\x1b8", &mut out, t);
        assert!(r.may_draw(t));
        r.relay(b"\x1b[s", &mut out, t);
        assert!(!r.may_draw(t));
        r.relay(b"\x1b[u", &mut out, t);
        assert!(r.may_draw(t));
        assert_eq!(out, b"\x1b7x\x1b8\x1b[s\x1b[u");
    }
}
