//! Network link for the top bar: Wi-Fi signal strength, a cable, or nothing. Port of sb/wifi.py.
use std::net::UdpSocket;
use std::sync::RwLock;
use std::time::Duration;

/// ("unknown", 0) until the first reading; ("wifi", 0-100) | ("wired", 0) | ("none", 0)
static STATE: RwLock<(&'static str, i32)> = RwLock::new(("unknown", 0));

pub fn state() -> (&'static str, i32) {
    *STATE.read().unwrap()
}

fn has_route() -> bool {
    let Ok(s) = UdpSocket::bind("0.0.0.0:0") else { return false };
    if s.connect("8.8.8.8:80").is_err() {
        return false;
    }
    s.local_addr().map(|a| {
        let ip = a.ip().to_string();
        !ip.starts_with("127.") && !ip.starts_with("0.")
    }).unwrap_or(false)
}

fn read() -> (&'static str, i32) {
    if let Ok(t) = std::fs::read_to_string("/proc/net/wireless") {
        for line in t.lines().skip(2) {
            let p: Vec<&str> = line.split_whitespace().collect();
            if p.len() > 2 {
                if let Ok(link) = p[2].trim_end_matches('.').parse::<f64>() {
                    if link > 0.0 {
                        return ("wifi", ((link * 100.0 / 70.0) as i32).clamp(1, 100));
                    }
                }
            }
        }
    }
    if has_route() { ("wired", 0) } else { ("none", 0) }
}

pub fn start() {
    std::thread::Builder::new().name("wifi".into()).spawn(|| loop {
        let s = read();
        *STATE.write().unwrap() = s;
        std::thread::sleep(Duration::from_secs_f64(if s.0 == "none" { 2.0 } else { 10.0 }));
    }).ok();
}
