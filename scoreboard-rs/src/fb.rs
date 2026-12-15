//! Drawing straight to the Linux framebuffer (/dev/fb0) and reading the touchscreen from /dev/input.
//! Port of sb/fbscreen.py.
use std::sync::mpsc::Sender;

#[derive(Clone, Copy, Debug)]
pub enum Touch {
    Down(i32, i32),
    Move(i32, i32),
    Up(i32, i32),
}

#[cfg(target_os = "linux")]
pub use linux::*;

#[cfg(not(target_os = "linux"))]
pub struct FrameBuffer;
#[cfg(not(target_os = "linux"))]
impl FrameBuffer {
    pub fn open() -> Option<FrameBuffer> {
        None
    }
    pub fn show(&mut self, _bgr: &[u8]) {}
    pub fn raw_bytes(&self, bgr: &[u8]) -> Vec<u8> {
        bgr.to_vec()
    }
}
#[cfg(not(target_os = "linux"))]
pub fn start_touch(_size: (i32, i32), _tx: Sender<Touch>) {}

#[cfg(target_os = "linux")]
mod linux {
    use super::Touch;
    use crate::boot::{log, uptime};
    use std::fs::OpenOptions;
    use std::io::Read;
    use std::os::fd::AsRawFd;
    use std::sync::mpsc::Sender;
    use std::time::{Duration, Instant};

    fn sysfs(name: &str) -> Option<String> {
        std::fs::read_to_string(format!("/sys/class/graphics/fb0/{name}")).ok().map(|s| s.trim().to_string())
    }

    pub struct FrameBuffer {
        pub w: i32,
        pub h: i32,
        bpp: i32,
        stride: usize,
        mem: *mut u8,
        _file: std::fs::File,
    }

    unsafe impl Send for FrameBuffer {}

    impl FrameBuffer {
        pub fn open() -> Option<FrameBuffer> {
            if !std::path::Path::new("/dev/fb0").exists() {
                return None;
            }
            // started by the boot itself, /sys may not be there yet: wait for the screen's details
            let until = Instant::now() + Duration::from_secs(8);
            while sysfs("stride").is_none() && Instant::now() < until {
                std::thread::sleep(Duration::from_millis(20));
            }
            let size = sysfs("virtual_size").unwrap_or_else(|| "1024,600".into());
            let mut it = size.split(',').map(|v| v.parse::<i32>().unwrap_or(0));
            let (w, h) = (it.next().unwrap_or(1024), it.next().unwrap_or(600));
            let bpp: i32 = sysfs("bits_per_pixel").and_then(|v| v.parse().ok()).unwrap_or(32);
            let stride: usize = sysfs("stride").and_then(|v| v.parse().ok()).unwrap_or((w * bpp / 8) as usize);
            // early in the boot the device's permissions may not be set yet: wait a little
            let until = Instant::now() + Duration::from_secs(15);
            let file = loop {
                match OpenOptions::new().read(true).write(true).open("/dev/fb0") {
                    Ok(f) => break f,
                    Err(_) if Instant::now() < until => std::thread::sleep(Duration::from_millis(100)),
                    Err(e) => {
                        log("scoreboard.fb", &format!("No framebuffer: {e}"));
                        return None;
                    }
                }
            };
            let len = stride * h as usize;
            let mem = unsafe {
                libc::mmap(std::ptr::null_mut(), len, libc::PROT_READ | libc::PROT_WRITE, libc::MAP_SHARED, file.as_raw_fd(), 0)
            };
            if mem == libc::MAP_FAILED {
                return None;
            }
            hide_console();
            take_over_from_splash();
            log("scoreboard.fb", &format!("Framebuffer {w}x{h}, {bpp} bpp, stride {stride}"));
            Some(FrameBuffer { w, h, bpp, stride, mem: mem as *mut u8, _file: file })
        }

        /// The picture (3 bytes a pixel, blue green red) in the framebuffer's own byte layout, rows
        /// without padding (the start picture the boot shows).
        pub fn raw_bytes(&self, bgr: &[u8]) -> Vec<u8> {
            if self.bpp == 24 {
                return bgr.to_vec();
            }
            let mut out = Vec::with_capacity(bgr.len() / 3 * 4);
            for p in bgr.chunks_exact(3) {
                out.extend_from_slice(&[p[0], p[1], p[2], 255]);
            }
            out
        }

        /// Shows a picture given as 3 bytes a pixel (blue, green, red), w x h.
        pub fn show(&mut self, bgr: &[u8]) {
            let (w, h) = (self.w as usize, self.h as usize);
            if bgr.len() < w * h * 3 {
                return;
            }
            unsafe {
                for y in 0..h {
                    let row = self.mem.add(y * self.stride);
                    let src = &bgr[y * w * 3..(y + 1) * w * 3];
                    if self.bpp == 24 {
                        std::ptr::copy_nonoverlapping(src.as_ptr(), row, w * 3);
                    } else {
                        for x in 0..w {
                            *row.add(x * 4) = src[x * 3];
                            *row.add(x * 4 + 1) = src[x * 3 + 1];
                            *row.add(x * 4 + 2) = src[x * 3 + 2];
                            *row.add(x * 4 + 3) = 255;
                        }
                    }
                }
            }
        }
    }

    /// The boot picture (boot/splash.py) runs until we are ready: say we are here, wait until it is gone.
    fn take_over_from_splash() {
        if std::fs::write("/dev/shm/scoreboard-ready", std::process::id().to_string()).is_err() {
            return;
        }
        let until = Instant::now() + Duration::from_millis(1500);
        while std::path::Path::new("/dev/shm/scoreboard-splash").exists() && Instant::now() < until {
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    /// The text console shares this framebuffer: hide its blinking cursor and clear it.
    fn hide_console() {
        for tty in ["/dev/tty1", "/dev/tty0"] {
            if std::fs::write(tty, "\x1b[?25l\x1b[2J\x1b[H").is_ok() {
                return;
            }
        }
    }

    const EV_SYN: u16 = 0;
    const EV_KEY: u16 = 1;
    const EV_ABS: u16 = 3;
    const BTN_TOUCH: u16 = 0x14A;
    const BTN_LEFT: u16 = 0x110;
    const ABS_X: u16 = 0;
    const ABS_Y: u16 = 1;
    const ABS_MT_X: u16 = 0x35;
    const ABS_MT_Y: u16 = 0x36;

    /// (min, max) of an axis (EVIOCGABS).
    fn absinfo(fd: i32, axis: u16) -> Option<(i32, i32)> {
        let mut buf = [0i32; 6];
        let req = 0x8018_4540u64 + axis as u64;
        let r = unsafe { libc::ioctl(fd, req as _, buf.as_mut_ptr()) };
        (r >= 0).then_some((buf[1], buf[2]))
    }

    /// The first input device with absolute X/Y and a touch button: the screen's touch panel.
    fn find_touch() -> Option<String> {
        let t = std::fs::read_to_string("/proc/bus/input/devices").ok()?;
        for b in t.split("\n\n") {
            let abs = b.lines().find_map(|l| l.strip_prefix("B: ABS=")).unwrap_or("0");
            let handlers = b.lines().find(|l| l.starts_with("H: Handlers=")).unwrap_or("");
            let ev = handlers.split_whitespace().find(|h| h.starts_with("event"));
            let bits = u64::from_str_radix(abs.split_whitespace().last().unwrap_or("0"), 16).unwrap_or(0);
            if let Some(ev) = ev {
                if bits & 0b11 != 0 {
                    return Some(format!("/dev/input/{ev}"));
                }
            }
        }
        None
    }

    /// Reads the touch panel in its own thread; taps go to tx in screen pixels.
    pub fn start_touch(size: (i32, i32), tx: Sender<Touch>) {
        std::thread::Builder::new().name("touch".into()).spawn(move || loop {
            // the first seconds after power-on the panel is just appearing: look often, later now and then
            let booting = uptime() < 20.0;
            let Some(path) = find_touch() else {
                std::thread::sleep(Duration::from_millis(if booting { 100 } else { 2000 }));
                continue;
            };
            if let Err(e) = read(&path, size, &tx) {
                if e.kind() == std::io::ErrorKind::BrokenPipe {
                    return; // the screen is gone (program ends)
                }
                if !booting {
                    log("scoreboard.fb", &format!("Touch {path} gone ({e}), looking again"));
                }
            }
            std::thread::sleep(Duration::from_millis(if booting { 100 } else { 1000 }));
        }).ok();
    }

    fn read(path: &str, size: (i32, i32), tx: &Sender<Touch>) -> std::io::Result<()> {
        let mut f = std::fs::File::open(path)?;
        let fd = f.as_raw_fd();
        let mut ranges: Vec<(u16, i32, i32)> = vec![];
        for axis in [ABS_X, ABS_Y, ABS_MT_X, ABS_MT_Y] {
            if let Some((lo, hi)) = absinfo(fd, axis) {
                if hi > lo {
                    ranges.push((axis, lo, hi));
                }
            }
        }
        log("scoreboard.fb", &format!("Touch panel {path}, ranges {:?}", ranges));
        let (mut x, mut y): (Option<i32>, Option<i32>) = (None, None);
        let (mut down, mut was_down) = (false, false);
        let mut buf = [0u8; 24 * 32];
        loop {
            let n = f.read(&mut buf)?;
            if n == 0 {
                return Err(std::io::Error::other("closed"));
            }
            for ev in buf[..n].chunks_exact(24) {
                let typ = u16::from_ne_bytes([ev[16], ev[17]]);
                let code = u16::from_ne_bytes([ev[18], ev[19]]);
                let value = i32::from_ne_bytes([ev[20], ev[21], ev[22], ev[23]]);
                if typ == EV_ABS {
                    if let Some(&(_, lo, hi)) = ranges.iter().find(|r| r.0 == code) {
                        if code == ABS_X || code == ABS_MT_X {
                            x = Some((value - lo) * (size.0 - 1) / (hi - lo).max(1));
                        } else {
                            y = Some((value - lo) * (size.1 - 1) / (hi - lo).max(1));
                        }
                    }
                } else if typ == EV_KEY && (code == BTN_TOUCH || code == BTN_LEFT) {
                    down = value != 0;
                } else if typ == EV_SYN && code == 0 {
                    if let (Some(px), Some(py)) = (x, y) {
                        let p = (px.clamp(0, size.0 - 1), py.clamp(0, size.1 - 1));
                        let ev = if down && !was_down { Some(Touch::Down(p.0, p.1)) }
                                 else if down { Some(Touch::Move(p.0, p.1)) }
                                 else if was_down { Some(Touch::Up(p.0, p.1)) } else { None };
                        if let Some(e) = ev {
                            if tx.send(e).is_err() {
                                return Err(std::io::Error::from(std::io::ErrorKind::BrokenPipe));
                            }
                        }
                        was_down = down;
                    }
                }
            }
        }
    }
}
