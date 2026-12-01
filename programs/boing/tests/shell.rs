//! Boing with --shell, run on a pseudo-terminal of the browser demo's size
//! (48x128 cells of 8x19 pixels), with a stand-in shell: a script that
//! prints known lines, some of them in pieces, and exits. The test reads
//! everything Boing writes and follows the cursor's row through it, as the
//! terminal would, to see where each of the stand-in's lines lands.

use std::fs::{File, OpenOptions};
use std::io::Read;
use std::os::raw::{c_char, c_int, c_ulong};
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::os::unix::io::AsRawFd;
use std::os::unix::process::CommandExt;
use std::process::Command;
use std::time::{Duration, Instant};

extern "C" {
    fn grantpt(fd: c_int) -> c_int;
    fn unlockpt(fd: c_int) -> c_int;
    fn ptsname_r(fd: c_int, buf: *mut c_char, n: usize) -> c_int;
    fn ioctl(fd: c_int, request: c_ulong, ...) -> c_int;
    fn setsid() -> c_int;
}

const TIOCSWINSZ: c_ulong = 0x5414;
const TIOCSCTTY: c_ulong = 0x540E;
const O_NOCTTY: i32 = 0o400;

/// A pseudo-terminal of rows x cols cells and xpix x ypix pixels: its
/// controlling side and its terminal side.
fn pty(rows: u16, cols: u16, xpix: u16, ypix: u16) -> (File, File) {
    let master = OpenOptions::new()
        .read(true)
        .write(true)
        .custom_flags(O_NOCTTY)
        .open("/dev/ptmx")
        .unwrap();
    let fd = master.as_raw_fd();
    let mut name = [0 as c_char; 128];
    let ws = [rows, cols, xpix, ypix];
    unsafe {
        assert_eq!(grantpt(fd), 0);
        assert_eq!(unlockpt(fd), 0);
        assert_eq!(ptsname_r(fd, name.as_mut_ptr(), name.len()), 0);
        assert_eq!(ioctl(fd, TIOCSWINSZ, ws.as_ptr()), 0);
    }
    let path = unsafe { std::ffi::CStr::from_ptr(name.as_ptr()) };
    let tty = OpenOptions::new()
        .read(true)
        .write(true)
        .custom_flags(O_NOCTTY)
        .open(path.to_str().unwrap())
        .unwrap();
    (master, tty)
}

/// Where printed text lands: each run of printable characters with the row
/// it was printed on, counted from 1. Rows follow CUP, VPA, LF, DECSTBM,
/// DECOM, DECSC and DECRC as a VT500 does them; columns are not followed.
/// It also says whether every string (OSC, APC and the others) ended with
/// ST or BEL before any other escape began.
struct Screen {
    rows: u32,
    row: u32,
    margins: (u32, u32),
    origin: bool,
    saved: (u32, bool),
    printed: Vec<(u32, String)>,
    strings_whole: bool,
}

impl Screen {
    fn new(rows: u32) -> Screen {
        Screen {
            rows,
            row: 1,
            margins: (1, rows),
            origin: false,
            saved: (1, false),
            printed: Vec::new(),
            strings_whole: true,
        }
    }

    fn home(&mut self) {
        self.row = if self.origin { self.margins.0 } else { 1 };
    }

    fn print(&mut self, c: char) {
        match self.printed.last_mut() {
            Some((row, text)) if *row == self.row => text.push(c),
            _ => self.printed.push((self.row, c.to_string())),
        }
    }

    fn feed(&mut self, b: &[u8]) {
        let s = String::from_utf8_lossy(b);
        let c: Vec<char> = s.chars().collect();
        let mut i = 0;
        while i < c.len() {
            match c[i] {
                '\x1b' => i = self.escape(&c, i),
                '\n' => {
                    if self.row == self.margins.1 {
                    } else if self.row < self.rows {
                        self.row += 1;
                    }
                    self.printed.push((self.row, String::new()));
                    i += 1;
                }
                c if c >= ' ' => {
                    self.print(c);
                    i += 1;
                }
                _ => i += 1,
            }
        }
    }

    /// The escape at c[i]; returns the index after it.
    fn escape(&mut self, c: &[char], i: usize) -> usize {
        let Some(&next) = c.get(i + 1) else {
            return c.len();
        };
        match next {
            '[' => {
                let mut j = i + 2;
                while j < c.len() && !('\x40'..='\x7e').contains(&c[j]) {
                    j += 1;
                }
                let body: String = c[i + 2..j.min(c.len())].iter().collect();
                if let Some(&fin) = c.get(j) {
                    self.csi(&body, fin);
                }
                j + 1
            }
            ']' | '_' | 'P' | '^' | 'X' => {
                let mut j = i + 2;
                while j < c.len() {
                    if c[j] == '\x07' {
                        return j + 1;
                    }
                    if c[j] == '\x1b' {
                        if c.get(j + 1) != Some(&'\\') {
                            self.strings_whole = false;
                        }
                        return j + 2;
                    }
                    j += 1;
                }
                self.strings_whole = false;
                j
            }
            '7' => {
                self.saved = (self.row, self.origin);
                i + 2
            }
            '8' => {
                (self.row, self.origin) = self.saved;
                i + 2
            }
            '(' | ')' | '#' => i + 3,
            _ => i + 2,
        }
    }

    fn csi(&mut self, body: &str, fin: char) {
        let private = body.starts_with('?');
        let p: Vec<u32> = body
            .trim_start_matches('?')
            .split(';')
            .map(|n| n.parse().unwrap_or(0))
            .collect();
        let first = p.first().copied().unwrap_or(0).max(1);
        match (private, fin) {
            (false, 'H' | 'f' | 'd') => {
                self.row = if self.origin {
                    (self.margins.0 + first - 1).min(self.margins.1)
                } else {
                    first.min(self.rows)
                };
            }
            (false, 'r') => {
                let t = first;
                let b = match p.get(1).copied().unwrap_or(0) {
                    0 => self.rows,
                    b => b.min(self.rows),
                };
                if t < b {
                    self.margins = (t, b);
                    self.home();
                }
            }
            (true, 'h' | 'l') if p.contains(&6) => {
                self.origin = fin == 'h';
                self.home();
            }
            _ => {}
        }
    }

    /// The rows that `text` was printed on.
    fn rows_of(&self, text: &str) -> Vec<u32> {
        self.printed
            .iter()
            .filter(|(_, t)| t.contains(text))
            .map(|(r, _)| *r)
            .collect()
    }
}

fn count(hay: &[u8], needle: &[u8]) -> usize {
    hay.windows(needle.len()).filter(|w| *w == needle).count()
}

#[test]
fn a_stand_in_shells_lines_land_in_the_bottom_rows_and_frames_stay_whole() {
    let dir = std::path::Path::new(env!("CARGO_TARGET_TMPDIR"))
        .join(format!("shell-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let script = dir.join("stand-in-shell");
    // A CSI and a UTF-8 character arrive in two writes each, with time for
    // frames between them; the CUP homes the cursor; ED 2 must not reach
    // the rows above.
    std::fs::write(
        &script,
        "#!/bin/sh\n\
         printf 'alpha\\nbravo\\n'\n\
         sleep 0.3\n\
         printf '\\033[3'; sleep 0.3; printf '1mcrimson\\033[0m\\n'\n\
         printf '\\342\\224'; sleep 0.3; printf '\\200 box\\n'\n\
         printf '\\033[1;1HHOME\\n'\n\
         sleep 0.3\n\
         printf '\\033[2J'\n\
         printf 'charlie\\n'\n\
         sleep 0.3\n\
         exit 0\n",
    )
    .unwrap();
    std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o755)).unwrap();

    let (mut master, tty) = pty(48, 128, 1024, 912);
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_boing"));
    cmd.args(["--shell", "--fps", "25"])
        .env("SHELL", &script)
        .env("TERM_PROGRAM", "vtium")
        .stdin(tty.try_clone().unwrap())
        .stdout(tty.try_clone().unwrap())
        .stderr(tty);
    unsafe {
        cmd.pre_exec(|| {
            if setsid() < 0 || ioctl(0, TIOCSCTTY, 0 as c_ulong) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut boing = cmd.spawn().unwrap();
    drop(cmd);

    // Read until Boing's end closes the pseudo-terminal (EIO).
    let reader = std::thread::spawn(move || {
        let mut out = Vec::new();
        let mut buf = [0u8; 65536];
        while let Ok(n) = master.read(&mut buf) {
            if n == 0 {
                break;
            }
            out.extend_from_slice(&buf[..n]);
        }
        out
    });
    let start = Instant::now();
    let status = loop {
        if let Some(status) = boing.try_wait().unwrap() {
            break status;
        }
        assert!(
            start.elapsed() < Duration::from_secs(20),
            "Boing did not end with its shell"
        );
        std::thread::sleep(Duration::from_millis(20));
    };
    assert!(status.success(), "{status}");
    let out = reader.join().unwrap();
    std::fs::remove_dir_all(&dir).unwrap();

    let mut screen = Screen::new(48);
    screen.feed(&out);
    // The rule is on row 14 and the shell's rows are 15 to 48.
    // The rule, drawn as Boing starts and again each second, is on row 14,
    // and the text above it.
    let rule = screen.rows_of("type exit to leave");
    assert!(
        !rule.is_empty() && rule.iter().all(|r| *r == 14),
        "{rule:?}"
    );
    let title = screen.rows_of("Why this works");
    assert!(
        !title.is_empty() && title.iter().all(|r| *r == 1),
        "{title:?}"
    );
    assert!(out.starts_with(b"\x1b[?1049h"));
    assert_eq!(count(&out, b"\x1b[15;48r\x1b[?6h"), 1);
    for line in ["alpha", "bravo", "crimson", "\u{2500} box", "charlie"] {
        let rows = screen.rows_of(line);
        assert!(
            !rows.is_empty() && rows.iter().all(|r| *r >= 15),
            "{line}: {rows:?}"
        );
    }
    assert_eq!(screen.rows_of("alpha"), [15]);
    assert_eq!(screen.rows_of("bravo"), [16]);
    // CUP 1;1 is the region's top left.
    assert_eq!(screen.rows_of("HOME"), [15]);
    // The pieces arrive whole: no frame went between them.
    assert_eq!(count(&out, b"\x1b[31mcrimson"), 1);
    assert_eq!(count(&out, "\u{2500} box".as_bytes()), 1);
    // ED 2 became an erase of the region: the screen is erased whole only
    // as Boing starts and ends.
    assert_eq!(count(&out, b"\x1b[2J"), 2);
    assert_eq!(count(&out, b"\x1b[1;1;9999;9999$z"), 1);
    // Frames went out while the shell ran, each a whole graphics escape
    // inside DECSC and DECRC.
    let frames = count(&out, b"\x1b_Ga=T,i=2,");
    // The stand-in runs for about 1.5 s; a loaded machine draws fewer of
    // its 25 frames a second.
    assert!(frames >= 3, "{frames} frames");
    assert_eq!(
        count(&out, b"\x1b[?2026h\x1b7\x1b[?6l\x1b[1;89H\x1b_Ga=T"),
        frames
    );
    assert_eq!(count(&out, b"\x1b[?6h\x1b8\x1b[?2026l"), frames);
    assert!(screen.strings_whole);
    // At the end: the region and origin mode reset, the picture deleted, the
    // screen cleared, and the alternate screen left.
    let end = out.windows(4).rposition(|w| w == b"\x1b[r\x1b").unwrap();
    let tail = &out[end..];
    assert!(count(tail, b"\x1b[2J") == 1 && count(tail, b"\x1b_Ga=d,d=I,i=2,q=2\x1b\\") == 1);
    assert!(out[..end].ends_with(b"\x1b[?6l"));
    assert!(out.ends_with(b"\x1b[?25h\x1b[?1049l"));
}
