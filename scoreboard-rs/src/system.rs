//! The device's Wi-Fi, clock, power and board software updates, for the settings screens. Port of
//! sb/system.py (board only: NetworkManager's nmcli, systemd). Everything can take seconds, so the
//! screen calls run() and gets the result later; the screen never waits. Commands that need admin
//! rights are retried with "sudo -n" (never asks for a password; a sudoers rule allows them).
use serde_json::Value;
use std::process::Command;
use std::sync::{Mutex, MutexGuard};
use std::time::Duration;

#[derive(Clone, Debug, Default)]
pub struct Network {
    pub ssid: String,
    pub signal: i32,
    pub secure: bool,
    pub known: bool,
    pub active: bool,
}

#[derive(Clone, Debug, Default)]
pub struct Status {
    pub version: u64,
    pub busy: String, // "scan", "connect", "disconnect", "time", "power"
    pub networks: Vec<Network>,
    pub wifi_error: String,
    pub clock_offset: Option<f64>,
    pub message: Option<(String, bool)>,
}

static STATUS: Mutex<Option<Status>> = Mutex::new(None);

pub fn status() -> MutexGuard<'static, Option<Status>> {
    let mut g = STATUS.lock().unwrap_or_else(|e| e.into_inner());
    if g.is_none() {
        *g = Some(Status::default());
    }
    g
}

pub fn get() -> Status {
    status().clone().unwrap()
}

fn changed(f: impl FnOnce(&mut Status)) {
    let mut g = status();
    let s = g.as_mut().unwrap();
    f(s);
    s.version += 1;
}

pub fn take_message() -> Option<(String, bool)> {
    status().as_mut().unwrap().message.take()
}

const WIN: bool = cfg!(windows);

fn cmd(args: &[&str], timeout: f64) -> (i32, String) {
    let mut c = Command::new(args[0]);
    c.args(&args[1..]);
    let child = c.stdout(std::process::Stdio::piped()).stderr(std::process::Stdio::piped()).spawn();
    let Ok(child) = child else { return (1, format!("{} not found", args[0])) };
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = tx.send(child.wait_with_output());
    });
    match rx.recv_timeout(Duration::from_secs_f64(timeout)) {
        Ok(Ok(o)) => (o.status.code().unwrap_or(1),
                      String::from_utf8_lossy(&o.stdout).to_string() + &String::from_utf8_lossy(&o.stderr)),
        Ok(Err(e)) => (1, e.to_string()),
        Err(_) => (1, "timed out".into()),
    }
}

fn is_root() -> bool {
    #[cfg(unix)]
    unsafe {
        return libc::geteuid() == 0;
    }
    #[allow(unreachable_code)]
    false
}

/// Run as is; retried with sudo -n when refused.
fn admin(args: &[&str], timeout: f64) -> (i32, String) {
    let (code, out) = cmd(args, timeout);
    if code != 0 && !WIN && !is_root() {
        let mut a = vec!["sudo", "-n"];
        a.extend_from_slice(args);
        let (c2, o2) = cmd(&a, timeout);
        if c2 == 0 || !o2.to_lowercase().contains("password") {
            return (c2, o2);
        }
    }
    (code, out)
}

/// Do job in the background; its (message, ok) is shown when done.
pub fn run(job: impl FnOnce() -> (String, bool) + Send + 'static, busy: &str) {
    {
        let mut g = status();
        let s = g.as_mut().unwrap();
        if !s.busy.is_empty() {
            return;
        }
        s.busy = busy.to_string();
        s.version += 1;
    }
    std::thread::spawn(move || {
        let msg = job();
        changed(|s| {
            s.busy.clear();
            s.message = if msg.0.is_empty() { None } else { Some(msg) };
        });
    });
}

/// Restart ("reboot") or switch off ("poweroff") the board.
pub fn power(action: &str) -> (String, bool) {
    if WIN || !(action == "reboot" || action == "poweroff") {
        return ("Only on the Pi".into(), false);
    }
    let (code, out) = admin(&["systemctl", action], 20.0);
    if code != 0 {
        let low = out.to_lowercase();
        let msg = if low.contains("password") || low.contains("denied") {
            "Not allowed yet - run setup-power.sh on the Pi".to_string()
        } else {
            format!("Failed: {}", out.trim().chars().take(80).collect::<String>())
        };
        return (msg, false);
    }
    (String::new(), true)
}

// --- Wi-Fi -------------------------------------------------------------------------------------------
pub const PORTAL_HOLD: &str = "/dev/shm/scoreboard-wifi";
const SETUP_WIFI: &str = "autodarts-setup";

/// nmcli -t fields are ':'-separated with '\:' inside values.
fn nm_split(line: &str) -> Vec<String> {
    let mut out = vec![String::new()];
    let mut chars = line.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '\\' && chars.peek() == Some(&':') {
            out.last_mut().unwrap().push(':');
            chars.next();
        } else if c == ':' {
            out.push(String::new());
        } else {
            out.last_mut().unwrap().push(c);
        }
    }
    out
}

/// Tell the setup portal that the touchscreen is handling the Wi-Fi right now (cheap: call often).
pub fn hold_portal() {
    if !WIN {
        let _ = std::fs::write(PORTAL_HOLD, (crate::demo::wall() as i64).to_string());
    }
}

fn close_setup_wifi() {
    hold_portal();
    let (_, active) = cmd(&["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"], 20.0);
    if active.lines().any(|l| nm_split(l)[0] == SETUP_WIFI) {
        admin(&["nmcli", "connection", "down", "id", SETUP_WIFI], 20.0);
        std::thread::sleep(Duration::from_secs(2));
    }
}

pub fn scan() -> (String, bool) {
    if WIN {
        changed(|s| {
            s.networks = vec![
                Network { ssid: "Home".into(), signal: 82, secure: true, known: true, active: true },
                Network { ssid: "Neighbour".into(), signal: 40, secure: true, known: false, active: false },
            ];
            s.wifi_error.clear();
        });
        return (String::new(), true);
    }
    close_setup_wifi();
    let (code, out) = cmd(&["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "--rescan", "yes"], 30.0);
    if code != 0 {
        let err = if out.to_lowercase().contains("not found") { "No Wi-Fi adapter".to_string() }
                  else { out.chars().take(60).collect() };
        changed(|s| {
            s.networks.clear();
            s.wifi_error = err;
        });
        return (String::new(), true);
    }
    let (_, conns) = cmd(&["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], 20.0);
    let known: Vec<String> = conns.lines().filter(|l| l.contains("wireless")).map(|l| nm_split(l)[0].clone()).collect();
    let mut nets: Vec<Network> = vec![];
    for line in out.lines() {
        let f = nm_split(line);
        if f.len() < 4 || f[1].is_empty() {
            continue;
        }
        let n = Network { ssid: f[1].clone(), signal: f[2].parse().unwrap_or(0), secure: !(f[3].is_empty() || f[3] == "--"),
                          known: known.contains(&f[1]), active: f[0] == "*" };
        match nets.iter_mut().find(|x| x.ssid == n.ssid) {
            Some(x) => {
                if n.signal > x.signal || n.active {
                    *x = n;
                }
            }
            None => nets.push(n),
        }
    }
    nets.sort_by_key(|n| (!n.active, -n.signal));
    changed(|s| {
        s.networks = nets;
        s.wifi_error.clear();
    });
    (String::new(), true)
}

/// The network just joined: no router push-button (WPS) try before each connect.
fn no_wps() {
    let (code, name) = cmd(&["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", "wlan0"], 10.0);
    if code == 0 && !name.trim().is_empty() {
        admin(&["nmcli", "connection", "modify", "id", name.trim(), "802-11-wireless-security.wps-method", "disabled"], 10.0);
    }
}

pub fn connect(ssid: &str, password: Option<String>) -> (String, bool) {
    if WIN {
        return ("Only on the Pi".into(), false);
    }
    close_setup_wifi();
    let (code, out) = match &password {
        None => {
            let r = admin(&["nmcli", "connection", "up", "id", ssid], 40.0);
            if r.0 != 0 { admin(&["nmcli", "dev", "wifi", "connect", ssid], 40.0) } else { r }
        }
        Some(pw) => admin(&["nmcli", "dev", "wifi", "connect", ssid, "password", pw], 40.0),
    };
    drop(password);
    scan();
    if code == 0 {
        no_wps();
        return (format!("Connected to {ssid}"), true);
    }
    let low = out.to_lowercase();
    if low.contains("secrets were required") || low.contains("password") || low.contains("802-1x") {
        return ("Wrong password".into(), false);
    }
    if low.contains("not authorized") || low.contains("permission") || low.contains("insufficient") {
        return ("Not allowed to change Wi-Fi".into(), false);
    }
    (format!("Could not connect to {ssid}"), false)
}

pub fn disconnect() -> (String, bool) {
    if WIN {
        return ("Only on the Pi".into(), false);
    }
    let (_, devs) = cmd(&["nmcli", "-t", "-f", "DEVICE,TYPE", "dev"], 20.0);
    let dev = devs.lines().map(nm_split).find(|f| f.last().map(|s| s.as_str()) == Some("wifi"))
        .map(|f| f[0].clone()).unwrap_or_else(|| "wlan0".into());
    let (code, _) = admin(&["nmcli", "dev", "disconnect", &dev], 20.0);
    scan();
    if code == 0 { ("Wi-Fi disconnected".into(), true) } else { ("Could not disconnect".into(), false) }
}

pub fn forget(ssid: &str) -> (String, bool) {
    if WIN {
        return ("Only on the Pi".into(), false);
    }
    let (code, _) = admin(&["nmcli", "connection", "delete", "id", ssid], 20.0);
    scan();
    if code == 0 { (format!("Forgot {ssid}"), true) } else { ("Could not forget it".into(), false) }
}

// --- clock -------------------------------------------------------------------------------------------
const TIME_URL: &str = "https://api.autodarts.com/";

/// The time from a web server's Date header, corrected for half the round trip.
pub fn internet_time() -> Option<f64> {
    let agent: ureq::Agent = ureq::Agent::config_builder().http_status_as_error(false)
        .timeout_global(Some(Duration::from_secs(6))).user_agent("AutodartsScoreboard").build().into();
    let t0 = crate::demo::wall();
    let r = agent.head(TIME_URL).call().ok()?;
    let t1 = crate::demo::wall();
    let date = r.headers().get("date")?.to_str().ok()?.to_string();
    let dt = chrono::DateTime::parse_from_rfc2822(&date).ok()?;
    Some(dt.timestamp() as f64 + 0.5 + (t1 - t0) / 2.0)
}

pub fn check_clock() -> (String, bool) {
    let r = internet_time();
    changed(|s| s.clock_offset = r.map(|t| crate::demo::wall() - t));
    if r.is_some() { (String::new(), true) } else { ("No internet to check the time".into(), false) }
}

pub fn sync_time() -> (String, bool) {
    if WIN {
        check_clock();
        return ("Only on the Pi".into(), false);
    }
    let mut code = 1;
    for args in [&["chronyc", "-a", "makestep"][..], &["systemctl", "restart", "systemd-timesyncd"][..]] {
        code = admin(args, 30.0).0;
        if code == 0 {
            std::thread::sleep(Duration::from_secs(3));
            break;
        }
    }
    if let Some(r) = internet_time() {
        if (crate::demo::wall() - r).abs() > 2.0 {
            code = admin(&["date", "-u", "-s", &format!("@{}", r.round() as i64)], 20.0).0;
        }
    }
    check_clock();
    let off = get().clock_offset;
    if off.is_some_and(|o| o.abs() <= 2.0) {
        return ("Time is correct".into(), true);
    }
    if code != 0 { ("Could not set the time".into(), false) } else { ("Time synced".into(), true) }
}

// --- board software updates ---------------------------------------------------------------------------
pub const UPDATE_STATE: &str = "/var/lib/autodarts-btt/update.json";
static UPDATE: Mutex<(Option<std::time::SystemTime>, Option<Value>)> = Mutex::new((None, None));

/// What the updater last wrote: current/latest version, available, phase, progress, message ...
pub fn update_state() -> Value {
    let Ok(meta) = std::fs::metadata(UPDATE_STATE) else { return Value::Object(Default::default()) };
    let mtime = meta.modified().ok();
    let mut u = UPDATE.lock().unwrap();
    if u.0 != mtime {
        if let Ok(t) = std::fs::read_to_string(UPDATE_STATE) {
            if let Ok(v) = serde_json::from_str::<Value>(&t) {
                *u = (mtime, Some(if v.is_object() { v } else { Value::Object(Default::default()) }));
            }
        }
    }
    u.1.clone().unwrap_or(Value::Object(Default::default()))
}

/// what: "check" (is a newer version out?) or "install". Returns at once; the state file follows.
pub fn start_update(what: &str) -> (String, bool) {
    if WIN || !(what == "check" || what == "install") {
        return ("Only on the Pi".into(), false);
    }
    let unit = format!("autodarts-btt-{what}.service");
    let (code, out) = cmd(&["sudo", "-n", "/usr/bin/systemctl", "start", "--no-block", &unit], 20.0);
    if code == 0 {
        (String::new(), true)
    } else {
        let t = out.trim();
        let tail: String = t.chars().rev().take(120).collect::<Vec<_>>().into_iter().rev().collect();
        (format!("Could not start the updater: {tail}"), false)
    }
}
