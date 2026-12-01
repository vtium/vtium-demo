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
//! Keys: q, Esc or Ctrl-C quits.

use std::f64::consts::PI;
use std::io::{self, Write};
use std::time::{Duration, Instant};

const BACKGROUND: [u8; 3] = [170, 170, 170];
const GRID: [u8; 3] = [170, 0, 170];
const RED: [u32; 3] = [255, 0, 0];
const WHITE: [u32; 3] = [255, 255, 255];
const IMAGE_ID: u32 = 1;

const SS: usize = 2; // supersamples per axis for the ball's edges and checks
const SAMPLES: usize = SS * SS;
const OUTSIDE: i8 = i8::MIN; // band value for a sample that misses the ball
const SEGMENTS: f64 = 16.0; // checks around the ball
const BANDS: f64 = 8.0; // checks from pole to pole
const SHADOW_STRENGTH: f64 = 0.6;

const USAGE: &str = "\
usage: boing [options]

Amiga-style Boing Ball through the kitty graphics protocol.
Keys: q, Esc or Ctrl-C quits.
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

fn parse_args(mut args: impl Iterator<Item = String>) -> Result<Options, String> {
    let mut o = Options::default();
    while let Some(a) = args.next() {
        match a.as_str() {
            "--fps" => o.fps = number(&mut args, &a)?,
            "--width" => o.width = Some(number(&mut args, &a)? as usize),
            "--fill" => o.fill = number(&mut args, &a)?,
            "--scale" => o.scale = true,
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
}

impl Encoder {
    fn new() -> Encoder {
        Encoder {
            zbuf: Vec::new(),
            b64: Vec::new(),
            out: Vec::new(),
        }
    }

    /// Escapes that replace image IMAGE_ID with `img` at `p`'s corner: scaled
    /// into `p`'s cells when `scaled`, and drawn at its own size otherwise.
    fn frame(&mut self, img: &Image, p: Placement, scaled: bool, raw: bool) -> &[u8] {
        if raw {
            base64(&img.px, &mut self.b64);
        } else {
            self.zbuf = zlib_rgb(&img.px, img.w * 3, std::mem::take(&mut self.zbuf));
            base64(&self.zbuf, &mut self.b64);
        }
        let out = &mut self.out;
        out.clear();
        // Begin a synchronized update and move the cursor to the image's corner.
        let _ = write!(out, "\x1b[?2026h\x1b[{};{}H", p.top + 1, p.left + 1);
        let mut chunks = self.b64.chunks(4096).peekable();
        let mut first = true;
        while let Some(chunk) = chunks.next() {
            let more = chunks.peek().is_some() as u8;
            if first {
                let _ = write!(
                    out,
                    "\x1b_Ga=T,i={IMAGE_ID},p=1,f=24,{}s={},v={},",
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
        out.extend_from_slice(b"\x1b[?2026l");
        &self.out
    }
}

// ---------------------------------------------------------------- terminal

mod term {
    //! The few libc calls the program needs, declared by hand to stay
    //! dependency-free. Constants and struct layouts are Linux's, which are
    //! the same on aarch64 and x86_64 for glibc and musl.
    use std::os::raw::{c_int, c_ulong, c_void};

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
    struct Winsize {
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
    }

    const ISIG: u32 = 0o1;
    const ICANON: u32 = 0o2;
    const ECHO: u32 = 0o10;
    const VTIME: usize = 5;
    const VMIN: usize = 6;
    const TCSANOW: c_int = 0;
    const TIOCGWINSZ: c_ulong = 0x5413;
    const POLLIN: i16 = 1;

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

    pub fn restore(saved: &Termios) {
        unsafe {
            tcsetattr(0, TCSANOW, saved);
        }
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

/// Restores the terminal however the animation loop ends.
struct Restore(term::Termios);

impl Drop for Restore {
    fn drop(&mut self) {
        let mut out = io::stdout().lock();
        let _ = write!(
            out,
            "\x1b_Ga=d,d=I,i={IMAGE_ID},q=2\x1b\\\x1b[?25h\x1b[?1049l"
        );
        let _ = out.flush();
        term::restore(&self.0);
    }
}

fn animate(o: &Options) -> io::Result<()> {
    let mut enc = Encoder::new();
    let mut keybuf = [0u8; 64];

    let _restore = Restore(term::raw_input()?);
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
    let v = view(rows, cols, xpix, ypix, o);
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
    if let Err(e) = animate(&o) {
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
}
