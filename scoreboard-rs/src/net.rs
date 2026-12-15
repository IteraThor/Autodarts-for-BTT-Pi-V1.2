//! Connection to Autodarts in background threads: sign-in (device code or password), the board's live
//! state and the running match, and the game controls. Port of sb/net.py (same server calls).
//! The screen reads `Shared`; nothing here draws.
use crate::demo::{now, wall};
use crate::segments;
use serde_json::{Map, Value, json};
use std::io::ErrorKind;
use std::net::{IpAddr, UdpSocket};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};

const AUTH: &str = "https://api.autodarts.com/auth/v1";
const GS: &str = "https://api.autodarts.com/gs/v0";
const BS: &str = "https://api.autodarts.com/bs/v0";
const WS_TICKET: &str = "https://play.ws.autodarts.com/ms/v0/tickets";
const WS_URL: &str = "wss://play.ws.autodarts.com/ms/v0/subscribe?code=";
const DEVICE_CLIENT: &str = "darts-caller";
const PLAY_CLIENT: &str = "autodarts-play";
const UA: &str = "Mozilla/5.0 (X11; Linux aarch64) AutodartsScoreboard/0.1";
const END_WORDS: [&str; 10] = ["finish", "finished", "end", "ended", "abort", "aborted", "delete", "deleted", "stop", "cancel"];
pub const KEEP_FINISHED: f64 = 20.0;

#[derive(Clone, Debug, PartialEq)]
pub struct Login {
    pub link: String,
    pub code: String,
    pub short: String,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Board {
    pub id: String,
    pub name: String,
}

/// What the screen reads. Writers change it through Shared::set (which counts the version up).
#[derive(Clone, Debug)]
pub struct State {
    pub version: u64,
    pub status: String, // starting | login | connecting | online | offline
    pub status_text: String,
    pub login: Option<Login>,
    pub signed_out: bool,
    pub login_busy: bool,
    pub avatar: Option<Arc<Vec<u8>>>,
    pub user: String,
    pub user_id: String,
    pub boards: Vec<Board>,
    pub board_id: String,
    pub board_name: String,
    pub starting: bool,
    pub board_status: String,
    pub match_id: Option<String>,
    pub match_state: Option<Value>,
    pub match_rev: u64, // counts up whenever match_state changes
    pub match_ended_at: f64,
    pub toast: Option<(String, bool, f64)>,
}

impl Default for State {
    fn default() -> Self {
        State {
            version: 0, status: "starting".into(), status_text: "Starting ...".into(), login: None, signed_out: false,
            login_busy: false, avatar: None, user: String::new(), user_id: String::new(), boards: vec![],
            board_id: String::new(), board_name: String::new(), starting: false, board_status: String::new(),
            match_id: None, match_state: None, match_rev: 0, match_ended_at: 0.0, toast: None,
        }
    }
}

#[derive(Clone, Default)]
pub struct Shared(Arc<Mutex<State>>);

impl Shared {
    pub fn lock(&self) -> MutexGuard<'_, State> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }
    pub fn set(&self, f: impl FnOnce(&mut State)) {
        let mut s = self.lock();
        f(&mut s);
        s.version += 1;
    }
    pub fn say(&self, text: &str, ok: bool) {
        let t = text.to_string();
        self.set(|s| s.toast = Some((t, ok, now())));
    }
    pub fn status(&self, status: &str, text: &str) {
        let (a, b) = (status.to_string(), text.to_string());
        self.set(|s| {
            s.status = a;
            s.status_text = b;
        });
    }
    pub fn snapshot(&self) -> State {
        self.lock().clone()
    }
}

// --- network checks ------------------------------------------------------------------------------
fn local_ips() -> Vec<IpAddr> {
    let mut ips = vec![];
    if let Ok(s) = UdpSocket::bind("0.0.0.0:0") {
        if s.connect("192.0.2.1:80").is_ok() {
            if let Ok(a) = s.local_addr() {
                ips.push(a.ip());
            }
        }
    }
    ips
}

fn own_board(boards: &[Value]) -> Option<&Value> {
    let ips: Vec<String> = local_ips().iter().map(|i| i.to_string()).collect();
    boards.iter().find(|b| {
        let ip = crate::model::text_of(b.get("ip"));
        let host = ip.rsplit("://").next().unwrap_or("").split(':').next().unwrap_or("").split('/').next().unwrap_or("");
        !host.is_empty() && ips.iter().any(|i| i == host)
    })
}

/// True once there is an IPv4 default route (or if that cannot be told).
pub fn has_default_route() -> bool {
    let Ok(t) = std::fs::read_to_string("/proc/net/route") else { return true };
    t.lines().skip(1).any(|l| {
        let p: Vec<&str> = l.split_whitespace().collect();
        p.len() > 3 && p[1] == "00000000" && u32::from_str_radix(p[3], 16).is_ok_and(|f| f & 1 != 0)
    })
}

fn link_switched_on() -> bool {
    let Ok(dir) = std::fs::read_dir("/sys/class/net") else { return true };
    for e in dir.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if name == "lo" {
            continue;
        }
        if let Ok(f) = std::fs::read_to_string(format!("/sys/class/net/{name}/flags")) {
            if u32::from_str_radix(f.trim().trim_start_matches("0x"), 16).is_ok_and(|v| v & 1 != 0) {
                return true;
            }
        }
    }
    false
}

fn wait_for(check: impl Fn() -> bool, limit: f64) {
    let until = Instant::now() + Duration::from_secs_f64(limit);
    while Instant::now() < until && !check() {
        std::thread::sleep(Duration::from_millis(200));
    }
}

// --- the link ------------------------------------------------------------------------------------
type R<T> = Result<T, String>;

pub struct Link {
    pub s: Shared,
    secrets_path: String,
    board_manager: String,
    follow_match: Option<String>,
    raw_log: Option<String>,
    sec: Mutex<Map<String, Value>>,
    token_lock: Mutex<()>,
    wake: (Mutex<bool>, Condvar),
    relogin: AtomicBool,
    started: AtomicBool,
    ws_out: Mutex<Vec<String>>, // messages for the live connection (sent by its thread)
    ws_up: AtomicBool,
    avatar_url: Mutex<Option<String>>,
    agent: ureq::Agent,
}

fn log(msg: &str) {
    crate::boot::log("scoreboard.net", msg);
}

impl Link {
    pub fn new(shared: Shared, secrets_path: String, board_manager: String, follow_match: Option<String>,
               raw_log: Option<String>) -> Arc<Link> {
        let sec = std::fs::read_to_string(&secrets_path).ok()
            .and_then(|t| serde_json::from_str::<Value>(&t).ok())
            .and_then(|v| v.as_object().cloned()).unwrap_or_default();
        let agent: ureq::Agent = ureq::Agent::config_builder()
            .http_status_as_error(false)
            .user_agent(UA)
            .timeout_global(Some(Duration::from_secs(12)))
            .build()
            .into();
        Arc::new(Link {
            s: shared, secrets_path, board_manager: board_manager.trim_end_matches('/').to_string(), follow_match,
            raw_log, sec: Mutex::new(sec), token_lock: Mutex::new(()), wake: (Mutex::new(false), Condvar::new()),
            relogin: AtomicBool::new(false), started: AtomicBool::new(false), ws_out: Mutex::new(vec![]),
            ws_up: AtomicBool::new(false), avatar_url: Mutex::new(None), agent,
        })
    }

    pub fn has_refresh_token(&self) -> bool {
        self.sec.lock().unwrap().get("refresh_token").is_some_and(|v| v.is_string())
    }

    fn sec_get(&self, k: &str) -> Option<Value> {
        self.sec.lock().unwrap().get(k).cloned()
    }

    fn save(&self) {
        let data = serde_json::to_string_pretty(&Value::Object(self.sec.lock().unwrap().clone())).unwrap_or_default();
        let tmp = format!("{}.tmp", self.secrets_path);
        if std::fs::write(&tmp, data).is_ok() {
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600));
            }
            let _ = std::fs::rename(&tmp, &self.secrets_path);
        }
    }

    fn raw(&self, what: &str) {
        if let Some(p) = &self.raw_log {
            use std::io::Write;
            if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(p) {
                let _ = writeln!(f, "{} {}", chrono::Local::now().format("%H:%M:%S"), what);
            }
        }
    }

    /// Starts the connection thread (once).
    pub fn start(self: &Arc<Self>) {
        if self.started.swap(true, Ordering::SeqCst) {
            return;
        }
        let me = self.clone();
        std::thread::Builder::new().name("autodarts".into()).spawn(move || me.thread()).ok();
    }

    fn spawn(self: &Arc<Self>, f: impl FnOnce(&Arc<Link>) + Send + 'static) {
        let me = self.clone();
        std::thread::spawn(move || f(&me));
    }

    // Controls, called from the screen
    pub fn undo(self: &Arc<Self>) {
        self.spawn(|l| l.match_action("undo", "Undo"));
    }
    pub fn next_player(self: &Arc<Self>) {
        self.spawn(|l| l.match_action("players/next", "Next player"));
    }
    pub fn reset_board(self: &Arc<Self>) {
        self.spawn(|l| l.reset_board_now());
    }
    pub fn calibrate_board(self: &Arc<Self>) {
        self.spawn(|l| l.calibrate_board_now());
    }
    pub fn correct_dart(self: &Arc<Self>, index: usize, label: String) {
        self.spawn(move |l| l.correct_dart_now(index, &label));
    }
    pub fn start_match(self: &Arc<Self>, setup: Value) {
        self.spawn(move |l| l.start_match_now(&setup));
    }
    pub fn end_match(self: &Arc<Self>) {
        self.spawn(|l| l.end_match_now());
    }
    pub fn password_login(self: &Arc<Self>, username: String, password: String) {
        self.spawn(move |l| l.password_login_now(&username, password));
    }

    /// Use another board of the account: saved, and the connection restarts on it.
    pub fn choose_board(&self, board_id: &str) {
        self.sec.lock().unwrap().insert("board_id".into(), json!(board_id));
        self.save();
        self.s.set(|s| {
            s.match_state = None;
            s.match_rev += 1;
            s.match_id = None;
        });
        self.relogin.store(true, Ordering::SeqCst);
    }

    /// Try to reach Autodarts again right away instead of waiting for the next attempt.
    pub fn retry_now(&self) {
        if self.started.load(Ordering::SeqCst) {
            self.s.status("connecting", "Connecting ...");
            self.poke();
        }
    }

    fn poke(&self) {
        *self.wake.0.lock().unwrap() = true;
        self.wake.1.notify_all();
    }

    /// Waits up to `secs` or until poked; true when poked.
    fn wait_wake(&self, secs: f64) -> bool {
        let g = self.wake.0.lock().unwrap();
        let (mut g, _) = self.wake.1.wait_timeout_while(g, Duration::from_secs_f64(secs), |w| !*w).unwrap();
        let woke = *g;
        *g = false;
        woke
    }

    pub fn sign_out(&self) {
        self.sec.lock().unwrap().clear();
        *self.avatar_url.lock().unwrap() = None;
        self.s.set(|s| s.avatar = None);
        let _ = std::fs::remove_file(&self.secrets_path);
        self.relogin.store(true, Ordering::SeqCst);
    }

    // --- main loop ---------------------------------------------------------------------------------
    fn thread(self: Arc<Self>) {
        let t = Instant::now();
        if !has_default_route() {
            self.s.set(|s| s.status_text = "Waiting for the network".into());
            wait_for(|| link_switched_on() || has_default_route(), 45.0);
        }
        if t.elapsed().as_secs_f64() > 0.2 {
            log(&format!("Network service started (waited {:.1} s)", t.elapsed().as_secs_f64()));
        }
        if !has_default_route() {
            let t = Instant::now();
            wait_for(has_default_route, 45.0);
            log(&format!("Network address there (waited {:.1} s)", t.elapsed().as_secs_f64()));
        }
        let mut delay = 3.0;
        loop {
            self.relogin.store(false, Ordering::SeqCst);
            let r = match self.token() {
                Ok(Some(_)) => self.run_session(),
                Ok(None) => self.device_login(),
                Err(e) => Err(e),
            };
            match r {
                Ok(()) => delay = 3.0,
                Err(e) => {
                    log(&format!("Connection problem: {e}"));
                    self.s.status("offline", "No connection to Autodarts");
                    if self.wait_wake(delay) {
                        delay = 3.0;
                    } else {
                        delay = (delay * 2.0).min(60.0);
                    }
                }
            }
        }
    }

    // --- http --------------------------------------------------------------------------------------
    fn request(&self, method: &str, url: &str, body: Option<&Value>, auth: Option<&str>, timeout: f64)
               -> R<(u16, String)> {
        let t = Some(Duration::from_secs_f64(timeout));
        let a = auth.map(|tok| format!("Bearer {tok}"));
        macro_rules! go {
            ($rb:expr) => {{
                let mut rb = $rb.config().timeout_global(t).build();
                if let Some(a) = &a {
                    rb = rb.header("Authorization", a);
                }
                rb
            }};
        }
        let resp = match method {
            "GET" => go!(self.agent.get(url)).call(),
            "DELETE" => go!(self.agent.delete(url)).call(),
            m => {
                let rb = match m {
                    "POST" => go!(self.agent.post(url)),
                    "PUT" => go!(self.agent.put(url)),
                    _ => go!(self.agent.patch(url)),
                };
                match body {
                    Some(b) => rb.header("Content-Type", "application/json").send_json(b),
                    None => rb.send_empty(),
                }
            }
        };
        let mut resp = resp.map_err(|e| e.to_string())?;
        let status = resp.status().as_u16();
        let text = resp.body_mut().with_config().limit(8 * 1024 * 1024).read_to_string().unwrap_or_default();
        Ok((status, text))
    }

    fn json_of(text: &str) -> Value {
        serde_json::from_str(text).unwrap_or(Value::Null)
    }

    // --- tokens ------------------------------------------------------------------------------------
    fn token(&self) -> R<Option<String>> {
        let _g = self.token_lock.lock().unwrap();
        let exp = self.sec_get("expires_at").and_then(|v| v.as_f64()).unwrap_or(0.0);
        if let Some(Value::String(t)) = self.sec_get("access_token") {
            if wall() < exp - 60.0 {
                return Ok(Some(t));
            }
        }
        let Some(Value::String(refresh)) = self.sec_get("refresh_token") else { return Ok(None) };
        let mut server_trouble = false;
        for ep in ["token", "device/token", "refresh"] {
            for cid in [DEVICE_CLIENT, PLAY_CLIENT] {
                let body = json!({"refresh_token": refresh, "client_id": cid, "grant_type": "refresh_token"});
                // network errors propagate: the main loop retries later and the login is kept
                let (st, text) = self.request("POST", &format!("{AUTH}/{ep}"), Some(&body), None, 8.0)?;
                if st == 200 {
                    self.store_tokens(&Self::json_of(&text));
                    log("Sign-in renewed");
                    return Ok(self.sec_get("access_token").and_then(|v| v.as_str().map(|s| s.to_string())));
                }
                if st >= 500 || st == 429 {
                    server_trouble = true;
                }
            }
        }
        if server_trouble {
            return Err("Autodarts sign-in service unavailable".into());
        }
        log("Autodarts no longer accepts the login - showing the sign-in screen");
        {
            let mut s = self.sec.lock().unwrap();
            for k in ["refresh_token", "access_token", "expires_at"] {
                s.remove(k);
            }
        }
        self.save();
        self.s.set(|s| s.signed_out = true);
        Ok(None)
    }

    fn bearer(&self) -> R<String> {
        self.token()?.ok_or_else(|| "not signed in".to_string())
    }

    fn store_tokens(&self, tok: &Value) {
        {
            let mut s = self.sec.lock().unwrap();
            if let Some(a) = tok.get("access_token") {
                s.insert("access_token".into(), a.clone());
            }
            if let Some(r) = tok.get("refresh_token").filter(|r| r.as_str().is_some_and(|x| !x.is_empty())) {
                s.insert("refresh_token".into(), r.clone());
            }
            let exp = tok.get("expires_in").and_then(|v| v.as_f64()).unwrap_or(900.0);
            s.insert("expires_at".into(), json!(wall() + exp));
        }
        self.save();
    }

    fn password_login_now(&self, username: &str, password: String) {
        self.s.set(|s| s.login_busy = true);
        let body = json!({"username": username, "password": password, "client_id": PLAY_CLIENT});
        drop(password);
        let r = self.request("POST", &format!("{AUTH}/login"), Some(&body), None, 12.0);
        drop(body);
        let (status, text) = match r {
            Ok(x) => x,
            Err(_) => {
                log("Password sign-in: no connection");
                self.s.set(|s| s.login_busy = false);
                self.s.say("Could not reach Autodarts", false);
                return;
            }
        };
        let data = Self::json_of(&text);
        if status == 200 && data.get("access_token").is_some_and(|a| a.is_string()) {
            self.store_tokens(&data);
            log("Signed in with username and password");
            self.s.set(|s| {
                s.login = None;
                s.signed_out = false;
                s.login_busy = false;
                s.status = "connecting".into();
                s.status_text = "Signed in".into();
            });
            self.poke(); // the waiting QR sign-in stops and the session starts
            return;
        }
        let err = data.get("error").cloned().unwrap_or(Value::Null);
        let code = match &err {
            Value::Object(o) => crate::model::text_of(o.get("code")),
            other => crate::model::text_of(Some(other)),
        };
        log(&format!("Password sign-in refused: {status} {code}"));
        let msg = if status == 400 || status == 401 || code.to_lowercase().contains("credential") {
            "Username or password incorrect".to_string()
        } else if status == 403 {
            "This account cannot sign in here - use the QR code".to_string()
        } else {
            format!("Sign-in failed ({status})")
        };
        self.s.set(|s| s.login_busy = false);
        self.s.say(&msg, false);
    }

    fn token_fresh(&self) -> bool {
        let exp = self.sec_get("expires_at").and_then(|v| v.as_f64()).unwrap_or(0.0);
        self.sec_get("access_token").is_some_and(|v| v.is_string()) && wall() < exp - 60.0
    }

    fn device_login(&self) -> R<()> {
        let (st, text) = self.request("POST", &format!("{AUTH}/device/code"), Some(&json!({"client_id": DEVICE_CLIENT})),
                                      None, 10.0)?;
        if st != 200 {
            return Err(format!("device code refused ({st})"));
        }
        let code = Self::json_of(&text);
        let g = |k: &str| crate::model::text_of(code.get(k));
        let link = if !g("verification_uri_complete").is_empty() { g("verification_uri_complete") } else { g("verification_uri") };
        let short = if g("verification_uri").is_empty() { link.clone() } else { g("verification_uri") };
        let login = Login { link, code: g("user_code"), short };
        self.s.set(|s| {
            s.status = "login".into();
            s.status_text = "Sign in to Autodarts".into();
            s.login = Some(login);
        });
        let mut interval = crate::model::num(code.get("interval")).unwrap_or(5).max(2) as f64;
        let deadline = now() + crate::model::num(code.get("expires_in")).unwrap_or(600) as f64;
        let body = json!({"client_id": DEVICE_CLIENT, "device_code": code.get("device_code"),
                          "grant_type": "urn:ietf:params:oauth:grant-type:device_code"});
        while now() < deadline {
            self.wait_wake(interval); // the next check, or early when the password sign-in got in
            if self.token_fresh() {
                return Ok(());
            }
            if self.relogin.load(Ordering::SeqCst) && !self.has_refresh_token() {
                self.relogin.store(false, Ordering::SeqCst);
            }
            let (st, text) = self.request("POST", &format!("{AUTH}/device/token"), Some(&body), None, 10.0)?;
            let data = Self::json_of(&text);
            if st == 200 && data.get("access_token").is_some_and(|a| a.is_string()) {
                self.store_tokens(&data);
                self.s.set(|s| {
                    s.login = None;
                    s.signed_out = false;
                    s.status = "connecting".into();
                    s.status_text = "Signed in".into();
                });
                return Ok(());
            }
            let err = crate::model::text_of(data.get("error"));
            if err == "slow_down" {
                interval += 2.0;
            } else if !(err == "authorization_pending" || err.is_empty()) {
                return Err(format!("sign-in failed: {err}"));
            }
        }
        Ok(()) // code expired: the loop asks for a new one
    }

    fn load_avatar(&self, url: &str) {
        if !url.starts_with("https://") || self.avatar_url.lock().unwrap().as_deref() == Some(url) {
            return;
        }
        let r = self.agent.get(url).config().timeout_global(Some(Duration::from_secs(10))).build().call();
        match r {
            Ok(mut resp) if resp.status().as_u16() == 200 => {
                if let Ok(data) = resp.body_mut().with_config().limit(3_000_000).read_to_vec() {
                    *self.avatar_url.lock().unwrap() = Some(url.to_string());
                    self.s.set(|s| s.avatar = Some(Arc::new(data)));
                }
            }
            Ok(_) => {}
            Err(e) => log(&format!("No profile picture: {e}")),
        }
    }

    fn get(&self, url: &str) -> R<Value> {
        let tok = self.bearer()?;
        let (st, text) = self.request("GET", url, None, Some(&tok), 8.0)?;
        if st == 200 {
            return Ok(Self::json_of(&text));
        }
        if st == 401 {
            self.sec.lock().unwrap().insert("expires_at".into(), json!(0));
        }
        let tail: Vec<&str> = url.rsplitn(3, '/').take(2).collect();
        Err(format!("GET {:?} -> {st}", tail))
    }

    // --- live session ------------------------------------------------------------------------------
    fn user_info(self: &Arc<Self>) {
        if let Ok(info) = self.get(&format!("{AUTH}/userinfo")) {
            let t = |k: &str| crate::model::text_of(info.get(k));
            let user = if !t("preferred_username").is_empty() { t("preferred_username") } else { t("name") };
            let uid = t("sub");
            self.s.set(|s| {
                s.user = user;
                s.user_id = uid;
            });
            let pic = t("picture");
            let me = self.clone();
            std::thread::spawn(move || me.load_avatar(&pic));
        }
    }

    fn run_session(self: &Arc<Self>) -> R<()> {
        self.s.status("connecting", "Connecting ...");
        let me = self.clone();
        std::thread::spawn(move || me.user_info());
        let boards_v = self.get(&format!("{BS}/boards"))?;
        let boards: Vec<Value> = boards_v.as_array().cloned().unwrap_or_default();
        let want = self.sec_get("board_id");
        let board = boards.iter().find(|b| b.get("id").is_some() && b.get("id") == want.as_ref())
            .or_else(|| own_board(&boards)).or(boards.first()).cloned();
        let list: Vec<Board> = boards.iter().filter_map(|b| {
            let id = crate::model::text_of(b.get("id"));
            let name = crate::model::text_of(b.get("name"));
            (!id.is_empty()).then(|| Board { id, name: if name.is_empty() { "Board".into() } else { name } })
        }).collect();
        self.s.set(|s| s.boards = list);
        if board.is_none() && self.follow_match.is_none() {
            self.s.status("online", "No board on this account");
            std::thread::sleep(Duration::from_secs(30));
            return Ok(());
        }
        let bid = board.as_ref().map(|b| crate::model::text_of(b.get("id"))).unwrap_or_default();
        if let Some(b) = &board {
            if want.as_ref().and_then(|v| v.as_str()) != Some(bid.as_str()) {
                self.sec.lock().unwrap().insert("board_id".into(), json!(bid));
                self.save();
            }
            let name = crate::model::text_of(b.get("name"));
            let name = if name.is_empty() { "Board".to_string() } else { name };
            let (n2, b2) = (name.clone(), bid.clone());
            self.s.set(|s| {
                s.board_name = n2;
                s.board_id = b2;
            });
            log(&format!("Board {} ({}), match on it: {}", name, bid,
                         b.get("matchId").and_then(|m| m.as_str()).unwrap_or("None")));
        }
        if let Some(m) = &self.follow_match {
            self.open_match(m);
        } else if let Some(mid) = board.as_ref().and_then(|b| b.get("matchId")).and_then(|m| m.as_str()) {
            if !mid.is_empty() {
                self.open_match(mid);
            }
        }

        let tok = self.bearer()?;
        let (_, text) = self.request("POST", WS_TICKET, None, Some(&tok), 8.0)?;
        let ticket = crate::model::text_of(Self::json_of(&text).get("code"));
        let (mut ws, _) = tungstenite::connect(format!("{WS_URL}{ticket}")).map_err(|e| e.to_string())?;
        set_read_timeout(&ws, Duration::from_millis(250));
        self.ws_up.store(true, Ordering::SeqCst);
        self.s.status("online", "Online");
        let mut out = vec![];
        if !bid.is_empty() {
            for topic in ["state", "events", "matches"] {
                out.push(json!({"type": "subscribe", "channel": "autodarts.boards", "topic": format!("{bid}.{topic}")}).to_string());
            }
        }
        if let Some(mid) = self.s.lock().match_id.clone() {
            for topic in ["state", "events"] {
                out.push(json!({"type": "subscribe", "channel": "autodarts.matches", "topic": format!("{mid}.{topic}")}).to_string());
            }
        }
        self.ws_out.lock().unwrap().splice(0..0, out);
        let mut last_ping = Instant::now();
        let mut last_heard = Instant::now();
        let result = loop {
            if self.relogin.load(Ordering::SeqCst) {
                let _ = ws.close(None);
                break Ok(());
            }
            let pending: Vec<String> = std::mem::take(&mut *self.ws_out.lock().unwrap());
            if let Some(e) = pending.into_iter().find_map(|m| ws.send(tungstenite::Message::text(m)).err()) {
                break Err(e.to_string());
            }
            if last_ping.elapsed() > Duration::from_secs(20) {
                let _ = ws.send(tungstenite::Message::Ping(Vec::new().into()));
                last_ping = Instant::now();
            }
            if last_heard.elapsed() > Duration::from_secs(45) {
                break Err("websocket silent".to_string());
            }
            match ws.read() {
                Ok(tungstenite::Message::Text(t)) => {
                    last_heard = Instant::now();
                    self.raw(t.as_str());
                    if let Ok(v) = serde_json::from_str::<Value>(t.as_str()) {
                        self.on_message(&bid, &v);
                    }
                }
                Ok(tungstenite::Message::Close(_)) => break Err("websocket closed".to_string()),
                Ok(_) => last_heard = Instant::now(),
                Err(tungstenite::Error::Io(e)) if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::TimedOut) => {}
                Err(e) => break Err(e.to_string()),
            }
        };
        self.ws_up.store(false, Ordering::SeqCst);
        self.ws_out.lock().unwrap().clear();
        if self.relogin.load(Ordering::SeqCst) {
            return Ok(());
        }
        result.and(Err("websocket closed".into()))
    }

    fn subscribe_match(&self, mid: &str) {
        if self.ws_up.load(Ordering::SeqCst) {
            let mut o = self.ws_out.lock().unwrap();
            for topic in ["state", "events"] {
                o.push(json!({"type": "subscribe", "channel": "autodarts.matches", "topic": format!("{mid}.{topic}")}).to_string());
            }
        }
    }

    fn open_match(&self, mid: &str) {
        let m = mid.to_string();
        self.s.set(|s| {
            s.match_id = Some(m);
            s.match_state = None;
            s.match_rev += 1;
            s.match_ended_at = 0.0;
        });
        self.subscribe_match(mid);
        // the live state (scores, turn, darts); the plain match info has only players and rules
        let data = self.get(&format!("{GS}/matches/{mid}/state")).or_else(|_| self.get(&format!("{GS}/matches/{mid}")));
        match data {
            Ok(d) => {
                self.raw(&format!("REST {d}"));
                if d.is_object() && self.s.lock().match_id.as_deref() == Some(mid) {
                    self.merge(&d);
                }
            }
            Err(e) => log(&format!("Could not load match {mid} yet: {e}")),
        }
    }

    fn merge(&self, state: &Value) {
        self.s.set(|s| {
            let prev = s.match_state.take();
            let merged = if state.get("variant").and_then(|v| v.as_str()) == Some("Bull-off") {
                // keep the match's own scores; just flag the bull-off
                let mut base = prev.and_then(|p| p.as_object().cloned()).unwrap_or_default();
                if let Some(o) = state.as_object() {
                    for k in ["players", "id", "turns", "player"] {
                        if let Some(v) = o.get(k) {
                            base.insert(k.into(), v.clone());
                        }
                    }
                }
                base.insert("bullOff".into(), json!(true));
                Value::Object(base)
            } else {
                let same = prev.as_ref().is_some_and(|p| {
                    let pid = p.get("id");
                    pid.is_none() || pid == Some(&Value::Null) || pid == state.get("id")
                });
                let mut m = if same { prev.and_then(|p| p.as_object().cloned()).unwrap_or_default() } else { Map::new() };
                if let Some(o) = state.as_object() {
                    for (k, v) in o {
                        m.insert(k.clone(), v.clone());
                    }
                }
                m.insert("bullOff".into(), json!(false));
                Value::Object(m)
            };
            s.match_state = Some(merged);
            s.match_rev += 1;
        });
    }

    fn on_message(&self, bid: &str, msg: &Value) {
        let channel = msg.get("channel").and_then(|c| c.as_str()).unwrap_or("");
        let topic = crate::model::text_of(msg.get("topic"));
        let Some(data) = msg.get("data").filter(|d| d.is_object()) else { return };
        let cur = self.s.lock().match_id.clone();
        if channel == "autodarts.boards" {
            if topic.ends_with(".state") {
                let status = crate::model::text_of(data.get("status"));
                self.s.set(|s| s.board_status = status);
                if let Some(mid) = data.get("matchId") {
                    let mid = mid.as_str().filter(|m| !m.is_empty());
                    if self.follow_match.is_some() {
                    } else if let Some(m) = mid.filter(|m| Some(*m) != cur.as_deref()) {
                        self.open_match(m);
                    } else if mid.is_none() && cur.is_some() {
                        self.match_gone();
                    }
                }
            } else if topic.ends_with(".matches") {
                let ev = {
                    let e = crate::model::text_of(data.get("event"));
                    if e.is_empty() { crate::model::text_of(data.get("type")) } else { e }
                }.to_lowercase();
                let mid = data.get("id").and_then(|v| v.as_str()).filter(|m| !m.is_empty())
                    .or_else(|| data.get("matchId").and_then(|v| v.as_str()));
                if self.follow_match.is_some() {
                } else if END_WORDS.contains(&ev.as_str()) {
                    self.match_gone();
                } else if let Some(m) = mid.filter(|m| !m.is_empty() && Some(*m) != cur.as_deref()) {
                    self.open_match(m);
                }
            }
            let _ = bid;
        } else if channel == "autodarts.matches" {
            let mid = topic.split('.').next().unwrap_or("");
            if topic.ends_with(".state") && Some(mid) == cur.as_deref() {
                self.merge(data);
            }
        }
    }

    fn match_gone(&self) {
        self.s.set(|s| {
            let finished = s.match_state.as_ref().and_then(|m| m.get("finished")).is_some_and(crate::model::truthy);
            if finished {
                s.match_ended_at = now(); // the screen keeps the result up for a while
            } else {
                s.match_state = None;
                s.match_rev += 1;
            }
            s.match_id = None;
        });
    }

    // --- controls ----------------------------------------------------------------------------------
    fn match_action(&self, path: &str, what: &str) {
        let Some(mid) = self.s.lock().match_id.clone() else {
            self.s.say("No match running", false);
            return;
        };
        let r = self.bearer().and_then(|tok| self.request("POST", &format!("{GS}/matches/{mid}/{path}"), None, Some(&tok), 8.0));
        match r {
            Ok((st, _)) => {
                let ok = matches!(st, 200 | 201 | 202 | 204);
                self.s.say(&if ok { what.to_string() } else { format!("{what} failed ({st})") }, ok);
            }
            Err(e) => self.s.say(&format!("{what} failed: {}", short_err(&e)), false),
        }
    }

    /// As play.autodarts.io does it: a dart the board saw is moved (PATCH), one it missed is added (POST).
    fn correct_dart_now(&self, index: usize, label: &str) {
        let (mid, seen) = {
            let s = self.s.lock();
            let seen = s.match_state.as_ref().and_then(|m| m.get("turns")).and_then(|t| t.as_array())
                .and_then(|t| t.last()).and_then(|t| t.get("throws")).and_then(|t| t.as_array()).map(|t| t.len()).unwrap_or(0);
            (s.match_id.clone(), seen)
        };
        let Some(mid) = mid else {
            self.s.say("No match running", false);
            return;
        };
        let seg = segments::segment(label);
        let r = if index < seen {
            self.api("PATCH", &format!("{GS}/matches/{mid}/throws"),
                     Some(json!({"changes": {index.to_string(): {"coords": segments::coords(label), "type": "normal"}}})))
        } else {
            self.api("POST", &format!("{GS}/matches/{mid}/throws"),
                     Some(json!({"coords": segments::coords(label), "entry": "manual_coords", "segment": seg})))
        };
        match r {
            Ok(_) => log(&format!("dart {} corrected to {}", index + 1, seg["name"].as_str().unwrap_or(label))),
            Err(e) => {
                log(&format!("correction failed: {e}"));
                self.s.say(&format!("Correction failed: {}", e.chars().take(60).collect::<String>()), false);
            }
        }
    }

    /// An authorised call; Autodarts' own message when it refuses.
    fn api(&self, method: &str, url: &str, body: Option<Value>) -> R<Value> {
        let tok = self.bearer()?;
        let (st, text) = self.request(method, url, body.as_ref(), Some(&tok), 10.0)?;
        if !matches!(st, 200 | 201 | 202 | 204) {
            let v = Self::json_of(&text);
            let msg = [v.get("message"), v.get("error")].into_iter().flatten()
                .map(|m| crate::model::text_of(Some(m))).find(|m| !m.is_empty()).unwrap_or(text);
            return Err(format!("{st}: {}", msg.chars().take(80).collect::<String>()));
        }
        Ok(if text.is_empty() { Value::Null } else { Self::json_of(&text) })
    }

    /// The lobby play.autodarts.io would create for these setup choices.
    pub fn lobby_body(st: &Value) -> Value {
        let mut body = json!({
            "variant": "X01",
            "settings": {"baseScore": st["base"], "inMode": st["in"], "outMode": st["out"],
                         "bullMode": st["bull"], "maxRounds": st["rounds"]},
            "bullOffMode": st["bulloff"], "isPrivate": true, "legs": st["legs"], "hasReferee": false,
        });
        if st.get("mode").and_then(|m| m.as_str()) == Some("sets") {
            body["sets"] = st["sets"].clone();
        }
        body
    }

    /// A lobby player as play.autodarts.io adds it: you, a guest on your board, or a bot.
    pub fn player_body(p: &Value, bid: &str, uid: &str, me: &str) -> Value {
        match p.get("kind").and_then(|k| k.as_str()) {
            Some("me") => json!({"boardId": bid, "name": me, "userId": uid}),
            Some("bot") => {
                let level = crate::model::num(p.get("level")).unwrap_or(5);
                json!({"cpuPPR": 10 + 10 * level,
                       "cpuSpeed": p.get("speed").and_then(|s| s.as_str()).unwrap_or("realistic"),
                       "name": format!("Bot Level {level}")})
            }
            _ => json!({"boardId": bid, "hostId": uid, "name": p.get("name").cloned().unwrap_or(json!(""))}),
        }
    }

    fn start_match_now(&self, st: &Value) {
        let (bid, uid, me) = {
            let s = self.s.lock();
            (s.board_id.clone(), s.user_id.clone(), s.user.clone())
        };
        if bid.is_empty() || uid.is_empty() {
            self.s.say("Not connected to Autodarts yet", false);
            return;
        }
        self.s.set(|s| s.starting = true);
        let mut lobby_id: Option<String> = None;
        let r = (|| -> R<()> {
            let lobby = self.api("POST", &format!("{GS}/lobbies"), Some(Self::lobby_body(st)))?;
            let id = crate::model::text_of(lobby.get("id"));
            lobby_id = Some(id.clone());
            self.raw(&format!("LOBBY {lobby}"));
            for p in st.get("players").and_then(|p| p.as_array()).cloned().unwrap_or_default() {
                self.api("POST", &format!("{GS}/lobbies/{id}/players"), Some(Self::player_body(&p, &bid, &uid, &me)))?;
            }
            let m = self.api("POST", &format!("{GS}/lobbies/{id}/start"), None)?;
            let mid = crate::model::text_of(m.get("id"));
            log(&format!("Match started: {mid}"));
            self.s.say("Game on!", true);
            if !mid.is_empty() {
                self.open_match(&mid);
            }
            Ok(())
        })();
        if let Err(e) = r {
            log(&format!("Could not start the match: {e}"));
            self.s.say(&format!("Could not start: {e}"), false);
            if let Some(id) = lobby_id {
                let _ = self.api("DELETE", &format!("{GS}/lobbies/{id}"), None);
            }
        }
        self.s.set(|s| s.starting = false);
    }

    fn end_match_now(&self) {
        let Some(mid) = self.s.lock().match_id.clone() else { return };
        match self.api("DELETE", &format!("{GS}/matches/{mid}"), None) {
            Ok(_) => self.s.say("Match ended", true),
            Err(e) => {
                self.s.say(&format!("Could not end the match: {e}"), false);
                return;
            }
        }
        self.s.set(|s| {
            s.match_state = None;
            s.match_rev += 1;
            s.match_id = None;
            s.match_ended_at = 0.0;
        });
    }

    fn reset_board_now(&self) {
        let bm = &self.board_manager;
        let mut attempts = vec![("POST", format!("{bm}/api/reset"), false), ("PUT", format!("{bm}/api/reset"), false)];
        if let Some(Value::String(b)) = self.sec_get("board_id") {
            attempts.push(("POST", format!("{BS}/boards/{b}/reset"), true));
        }
        self.board_command(&attempts, "Board reset", "Reset failed");
    }

    fn calibrate_board_now(&self) {
        let bm = &self.board_manager;
        let mut attempts = vec![("POST", format!("{bm}/api/config/calibration/auto"), false)];
        if let Some(Value::String(b)) = self.sec_get("board_id") {
            attempts.push(("POST", format!("{BS}/boards/{b}/calibrate"), true));
        }
        self.board_command(&attempts, "Calibrating board ...", "Calibration failed");
    }

    fn board_command(&self, attempts: &[(&str, String, bool)], ok_msg: &str, fail_msg: &str) {
        let mut last = String::new();
        for (method, url, auth) in attempts {
            let tok = if *auth { self.bearer().ok() } else { None };
            match self.request(method, url, None, tok.as_deref(), 4.0) {
                Ok((st, _)) if matches!(st, 200 | 201 | 202 | 204) => {
                    self.s.say(ok_msg, true);
                    return;
                }
                Ok((st, _)) => last = st.to_string(),
                Err(e) => last = short_err(&e),
            }
        }
        self.s.say(&format!("{fail_msg} ({last})"), false);
    }
}

/// A short name for an error (like Python's exception class name).
fn short_err(e: &str) -> String {
    let l = e.to_lowercase();
    if l.contains("timeout") || l.contains("timed out") {
        "Timeout".into()
    } else if l.contains("dns") || l.contains("resolve") || l.contains("connect") {
        "ConnectionError".into()
    } else {
        e.chars().take(40).collect()
    }
}

fn set_read_timeout(ws: &tungstenite::WebSocket<tungstenite::stream::MaybeTlsStream<std::net::TcpStream>>, d: Duration) {
    use tungstenite::stream::MaybeTlsStream;
    let tcp = match ws.get_ref() {
        MaybeTlsStream::Plain(s) => s,
        MaybeTlsStream::Rustls(s) => s.get_ref(),
        _ => return,
    };
    let _ = tcp.set_read_timeout(Some(d));
}
