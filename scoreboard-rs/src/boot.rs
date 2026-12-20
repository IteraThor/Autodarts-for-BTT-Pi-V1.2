//! Start-up on the board: logging (held until systemd has taken the boot's early start over),
//! readiness for systemd, boot timing, and the hand-over of start.py.
//!
//! At boot it runs twice, on purpose: boot/init.sh starts it right after the start screen picture
//! (SCOREBOARD_EARLY=1, its process number in /dev/.scoreboard-early); then systemd starts
//! scoreboard.service, whose first step (boot/adopt.sh) moves the early one into the service. The
//! service's own start then only keeps watch on it (keep_watch).
use std::io::Write;
use std::sync::Mutex;

static STARTED: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();

/// Runs f; with SB_TIMING set, logs how long it took.
pub fn timed<T>(label: &str, f: impl FnOnce() -> T) -> T {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    if !*ON.get_or_init(|| std::env::var_os("SB_TIMING").is_some()) {
        return f();
    }
    let t = std::time::Instant::now();
    let r = f();
    log("timing", &format!("{label} {:.1} ms", t.elapsed().as_secs_f64() * 1e3));
    r
}

/// Seconds since this program started.
pub fn since_start() -> f64 {
    STARTED.get_or_init(std::time::Instant::now).elapsed().as_secs_f64()
}

pub const EARLY_PID: &str = "/dev/.scoreboard-early";

/// Log lines while the early start is not part of the service yet: kept, written out once it is.
static HELD: Mutex<Option<Vec<String>>> = Mutex::new(None);

pub fn log(name: &str, msg: &str) {
    let line = format!("{} INFO {}: {}\n", chrono::Local::now().format("%Y-%m-%d %H:%M:%S,%3f"), name, msg);
    let mut h = HELD.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(buf) = h.as_mut() {
        buf.push(line);
        return;
    }
    let _ = std::io::stdout().write_all(line.as_bytes());
    let _ = std::io::stdout().flush();
}

/// Seconds since Linux started (CLOCK_BOOTTIME); 0 where there is none.
pub fn uptime() -> f64 {
    #[cfg(target_os = "linux")]
    unsafe {
        let mut ts: libc::timespec = std::mem::zeroed();
        if libc::clock_gettime(libc::CLOCK_BOOTTIME, &mut ts) == 0 {
            return ts.tv_sec as f64 + ts.tv_nsec as f64 / 1e9;
        }
    }
    0.0
}

/// Tells systemd (Type=notify) something, e.g. READY=1.
pub fn sd_notify(message: &str) {
    #[cfg(target_os = "linux")]
    {
        use std::os::linux::net::SocketAddrExt;
        use std::os::unix::net::{SocketAddr, UnixDatagram};
        let Ok(addr) = std::env::var("NOTIFY_SOCKET") else { return };
        let Ok(sock) = UnixDatagram::unbound() else { return };
        let target = if let Some(name) = addr.strip_prefix('@') {
            SocketAddr::from_abstract_name(name.as_bytes())
        } else {
            SocketAddr::from_pathname(&addr)
        };
        if let Ok(t) = target {
            let _ = sock.send_to_addr(message.as_bytes(), &t);
        }
    }
    #[cfg(not(target_os = "linux"))]
    let _ = message;
}

#[cfg(target_os = "linux")]
fn read(path: &str) -> String {
    std::fs::read_to_string(path).unwrap_or_default()
}

/// The process number of the scoreboard the boot started, if it still runs (and is not us).
#[cfg(target_os = "linux")]
fn early_scoreboard() -> Option<i32> {
    let pid: i32 = read(EARLY_PID).trim().parse().ok()?;
    let cmd = std::fs::read(format!("/proc/{pid}/cmdline")).ok()?;
    let cmd = String::from_utf8_lossy(&cmd);
    (pid != std::process::id() as i32 && (cmd.contains("start.py") || cmd.contains("scoreboard-rs"))).then_some(pid)
}

/// Run first thing in main(). Returns normally when this process is the scoreboard; exits when it
/// only had to keep watch on the boot's early start.
pub fn hand_over() {
    since_start();
    #[cfg(target_os = "linux")]
    {
        if std::env::var("SCOREBOARD_EARLY").as_deref() == Ok("1") {
            *HELD.lock().unwrap() = Some(vec![]);
            std::thread::Builder::new().name("journal".into()).spawn(log_to_journal_once_adopted).ok();
            return;
        }
        if let Some(pid) = early_scoreboard() {
            let ours = read(&format!("/proc/{pid}/cgroup")) == read("/proc/self/cgroup");
            if ours {
                keep_watch(pid);
            }
            // not part of the service (stop and restart would miss it): replaced by a normal start
            unsafe {
                libc::kill(pid, libc::SIGTERM);
            }
            std::thread::sleep(std::time::Duration::from_secs(1));
        }
    }
}

/// Before exiting: whatever is still held goes out (to the kernel log, where the boot sent stdout).
pub fn release_held() {
    let lines = HELD.lock().unwrap_or_else(|e| e.into_inner()).take();
    if let Some(lines) = lines {
        let _ = std::io::stdout().write_all(lines.concat().as_bytes());
        let _ = std::io::stdout().flush();
    }
}

#[cfg(target_os = "linux")]
fn keep_watch(pid: i32) -> ! {
    sd_notify("READY=1\nSTATUS=Scoreboard started at boot");
    println!("Scoreboard started by the boot (process {pid}): kept as this service");
    unsafe {
        let fd = libc::syscall(libc::SYS_pidfd_open, pid, 0) as i32;
        if fd >= 0 {
            let mut p = libc::pollfd { fd, events: libc::POLLIN, revents: 0 };
            while libc::poll(&mut p, 1, -1) < 0 {}
        }
    }
    println!("Scoreboard ended: the service starts it again");
    std::process::exit(1);
}

/// Waits until boot/adopt.sh has moved this process into scoreboard.service, then sends stdout and
/// stderr to the system log as systemd does for its services (journalctl -u scoreboard).
#[cfg(target_os = "linux")]
fn log_to_journal_once_adopted() {
    use std::os::fd::AsRawFd;
    let until = std::time::Instant::now() + std::time::Duration::from_secs(120);
    while std::time::Instant::now() < until {
        if read("/proc/self/cgroup").contains("scoreboard.service")
            && std::path::Path::new("/run/systemd/journal/stdout").exists()
        {
            if let Ok(mut s) = std::os::unix::net::UnixStream::connect("/run/systemd/journal/stdout") {
                // identifier, unit, priority, level prefix, to syslog, to kernel log, to console
                if s.write_all(b"scoreboard\n\n6\n1\n0\n0\n0\n").is_ok() {
                    let _ = s.shutdown(std::net::Shutdown::Read);
                    unsafe {
                        libc::dup2(s.as_raw_fd(), 1);
                        libc::dup2(s.as_raw_fd(), 2);
                    }
                }
            }
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(200));
    }
    release_held();
}
