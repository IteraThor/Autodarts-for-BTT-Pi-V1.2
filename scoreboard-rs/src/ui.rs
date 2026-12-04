//! The scoreboard's building blocks: background, cards, icons, buttons. Port of the drawing helpers in
//! scoreboard.py (paint_background ... Button); positions and sizes mean the same.
use crate::gfx::{self, Canvas, Rect, Rgb, Weight, W, H, mix};
use crate::theme::{self, ON_DARK, INK};
use serde_json::Value;
use std::collections::HashMap;
use std::f32::consts::PI;
use std::sync::{Arc, Mutex, OnceLock};
use tiny_skia::Pixmap;

pub const M: Weight = Weight::Medium;
pub const SB: Weight = Weight::Semibold;
pub const B: Weight = Weight::Bold;
pub const D: Weight = Weight::Display;

/// text() of scoreboard.py; max_w 0 = no limit.
#[allow(clippy::too_many_arguments)]
pub fn text(c: &mut Canvas, s: &str, size: i32, color: Rgb, pos: (i32, i32), anchor: &str, max_w: i32, w: Weight) -> Rect {
    gfx::text(c, s, size, color, pos, anchor, (max_w > 0).then_some(max_w), w)
}

/// Height of a line of text at this size (pygame's Font.get_height()).
pub fn font_h(size: i32) -> i32 {
    gfx::measure_px("", gfx::px_for(size), M).1
}

/// Width of s at this size, not translated (pygame's Font.size()[0]).
pub fn font_w(s: &str, size: i32) -> i32 {
    gfx::size_px(s, gfx::px_for(size), M).0
}

/// TEXT, or the light or dark ink, whichever reads best on bg.
pub fn readable(bg: Rgb) -> Rgb {
    gfx::readable(bg, theme::t().text, ON_DARK, INK)
}

type Cache = Mutex<HashMap<String, Arc<Pixmap>>>;

fn cache() -> &'static Cache {
    static C: OnceLock<Cache> = OnceLock::new();
    C.get_or_init(|| Mutex::new(HashMap::new()))
}

fn cached(key: String, make: impl FnOnce() -> Option<Pixmap>) -> Option<Arc<Pixmap>> {
    let key = format!("{}/{}/{}", theme::t().name, theme::t().mode, key);
    if let Some(p) = cache().lock().unwrap().get(&key) {
        return Some(p.clone());
    }
    let p = Arc::new(make()?);
    let mut c = cache().lock().unwrap();
    if c.len() > 200 {
        c.clear();
    }
    c.insert(key, p.clone());
    Some(p)
}

/// The screen's background: a soft glow from the top left with a faint grain; made once per look.
pub fn paint_background(c: &mut Canvas) {
    match background() {
        Some(p) => c.copy_from(&p),
        None => c.fill(theme::t().bg),
    }
}

fn background() -> Option<Arc<Pixmap>> {
    // made once per look (also when two threads ask at the same time: the second waits)
    static MAKING: Mutex<()> = Mutex::new(());
    let _g = MAKING.lock().unwrap();
    cached("bg".into(), || {
        let t = theme::t();
        // the glow on a small grid, then stretched smoothly (bilinear) to the screen
        let (sw, sh) = (48usize, 28usize);
        let mut small = vec![[0f32; 3]; sw * sh];
        for y in 0..sh {
            for x in 0..sw {
                let d = (((x as f64 / (sw - 1) as f64 - 0.12) * 1.3).powi(2) + (y as f64 / (sh - 1) as f64 - 0.05).powi(2)).sqrt();
                let col = mix(t.bg, t.bg_glow, (1.0 - d).max(0.0).powf(2.2));
                small[y * sw + x] = [col.0 as f32, col.1 as f32, col.2 as f32];
            }
        }
        let (w, h) = (W as usize, H as usize);
        let xs: Vec<(usize, usize, f32)> = (0..w).map(|x| {
            let f = ((x as f32 + 0.5) * sw as f32 / w as f32 - 0.5).clamp(0.0, (sw - 1) as f32);
            let i = (f as usize).min(sw - 2);
            (i, i + 1, f - i as f32)
        }).collect();
        // a faint grain over the blend, so the panel shows no bands
        let mut rng = crate::demo::Rng::seeded(7);
        let grain: Vec<u8> = (0..64 * 64).map(|_| rng.below(3) as u8).collect();
        let mut pm = Pixmap::new(W as u32, H as u32)?;
        let data = pm.data_mut();
        let mut row = vec![[0f32; 3]; sw];
        for y in 0..h {
            let f = ((y as f32 + 0.5) * sh as f32 / h as f32 - 0.5).clamp(0.0, (sh - 1) as f32);
            let j = (f as usize).min(sh - 2);
            let fy = f - j as f32;
            for (x, r) in row.iter_mut().enumerate() {
                let (a, b) = (small[j * sw + x], small[(j + 1) * sw + x]);
                *r = [a[0] + (b[0] - a[0]) * fy, a[1] + (b[1] - a[1]) * fy, a[2] + (b[2] - a[2]) * fy];
            }
            let line = &mut data[y * w * 4..(y + 1) * w * 4];
            for (x, &(i0, i1, fx)) in xs.iter().enumerate() {
                let (a, b) = (row[i0], row[i1]);
                let v = grain[(y % 64) * 64 + x % 64] as f32;
                let px = &mut line[x * 4..x * 4 + 4];
                px[0] = (a[0] + (b[0] - a[0]) * fx + 0.5 + v).min(255.0) as u8;
                px[1] = (a[1] + (b[1] - a[1]) * fx + 0.5 + v).min(255.0) as u8;
                px[2] = (a[2] + (b[2] - a[2]) * fx + 0.5 + v).min(255.0) as u8;
                px[3] = 255;
            }
        }
        Some(pm)
    })
}

/// The New match card: the look's blend with the faint rings of a dartboard in its corner; made once,
/// with the background behind its corners, so it is copied onto the screen rather than blended.
pub fn hero(c: &mut Canvas, r: Rect, radius: i32) {
    static MAKING: Mutex<()> = Mutex::new(());
    let g = MAKING.lock().unwrap();
    let img = cached(format!("hero{}x{}+{}+{}", r.w, r.h, r.x, r.y), || {
        let t = theme::t();
        let (w, h) = (r.w, r.h);
        let mut card = Canvas::new(w, h);
        if let Some(bg) = background() {
            card.blit(&bg, -r.x, -r.y);
        }
        card.gradient(Rect::new(0, 0, w, h), t.hero_grad.0, t.hero_grad.1, radius);
        card.set_clip(Rect::new(0, 0, w, h), radius as f32);
        let (cx, cy) = ((w + 30) as f32, (h - 70) as f32);
        for (rr, a) in [(100.0, 34u8), (170.0, 26), (250.0, 30), (330.0, 22), (420.0, 26), (500.0, 16)] {
            card.ring((255, 255, 255), (cx, cy), rr + 0.5, 2.0, a);
        }
        for i in 0..20 {
            let ang = (9.0 + 18.0 * i as f32).to_radians();
            let p1 = (cx + 100.0 * ang.cos(), cy - 100.0 * ang.sin());
            let p2 = (cx + 500.0 * ang.cos(), cy - 500.0 * ang.sin());
            card.line_a((255, 255, 255), p1, p2, 1.0, 14);
        }
        Some(card.pm)
    });
    drop(g);
    if let Some(p) = img {
        c.copy_at(&p, r.x, r.y);
    }
}

/// Makes the start screen's pictures and loads the lettering ahead, on another core while the
/// screen is being opened: the first picture comes sooner.
pub fn prepare() {
    std::thread::Builder::new().name("prepare".into()).spawn(|| {
        let fonts = std::thread::spawn(|| {
            for w in [M, SB, B, D] {
                gfx::measure_px("0", 20, w);
            }
        });
        background();
        let mut c = Canvas::new(1, 1);
        hero(&mut c, Rect::new(16, 16, 616, 568), 22);
        let _ = fonts.join();
    }).ok();
}

/// A surface on the background: filled, with a hairline edge.
pub fn card(c: &mut Canvas, r: Rect, radius: i32) {
    let t = theme::t();
    c.round_rect(t.panel, r, radius, 0);
    c.round_rect(t.card_edge, r, radius, 1);
}

/// Wi-Fi arcs filled by signal strength, a cable symbol, or a crossed-out Wi-Fi when there is no network.
pub fn network_icon(c: &mut Canvas, center: (i32, i32), reading: (&str, i32), bg: Rgb) {
    let t = theme::t();
    let (kind, level) = reading;
    let (x, y) = center;
    if kind == "unknown" {
        return;
    }
    if kind == "wired" {
        c.round_rect(t.dim, Rect::new(x - 13, y - 12, 26, 18), 3, 0);
        c.rect(bg, Rect::new(x - 7, y - 6, 14, 8));
        c.rect(t.dim, Rect::new(x - 3, y + 6, 6, 8));
        return;
    }
    let bars = if kind == "none" { 0 } else if level >= 70 { 3 } else if level >= 40 { 2 } else { 1 };
    let base = (x as f32, (y + 12) as f32);
    c.circle(if bars > 0 { t.text } else { t.faint }, base, 4.0);
    for (i, r) in [13.0, 22.0, 31.0].into_iter().enumerate() {
        c.arc(if i < bars { t.text } else { t.faint }, base, r, 50f32.to_radians(), 130f32.to_radians(), 4.0);
    }
    if kind == "none" {
        c.line(t.red, ((x - 16) as f32, (y - 16) as f32), ((x + 16) as f32, (y + 14) as f32), 4.0);
    }
}

/// Red Wi-Fi with a line through it: no internet.
pub fn no_signal_icon(c: &mut Canvas, center: (i32, i32)) {
    let red = theme::t().red;
    let (x, y) = (center.0 as f32, center.1 as f32);
    let base = (x, y + 12.0);
    c.circle(red, base, 4.0);
    for r in [13.0, 22.0, 31.0] {
        c.arc(red, base, r, 50f32.to_radians(), 130f32.to_radians(), 4.0);
    }
    c.line(red, (x - 18.0, y - 16.0), (x + 18.0, y + 16.0), 5.0);
}

/// A cog: 8 teeth around a ring; `hole` is the colour that shows through the middle.
pub fn gear_icon(c: &mut Canvas, center: (i32, i32), r: i32, color: Rgb, hole: Rgb) {
    let (x, y, rr) = (center.0 as f32, center.1 as f32, r as f32);
    for t in 0..8 {
        let a = (t as f32 * 45.0).to_radians();
        let (ca, sa) = (a.cos(), a.sin());
        let pts: Vec<(f32, f32)> = [(0.55, -0.22), (1.0, -0.17), (1.0, 0.17), (0.55, 0.22)].iter()
            .map(|(dr, dt)| (x + rr * (dr * ca - dt * sa), y + rr * (dr * sa + dt * ca))).collect();
        c.polygon(color, &pts, 0.0);
    }
    c.circle(color, (x, y), (rr * 0.75).floor());
    c.circle(hole, (x, y), (rr * 0.32).floor());
}

/// Shift arrow, backspace, tick and the back chevron, in a 40 x 40 box around center.
pub fn key_icon(c: &mut Canvas, kind: &str, center: (i32, i32), color: Rgb, filled: bool) {
    let (ox, oy) = ((center.0 - 20) as f32, (center.1 - 20) as f32);
    let p = |pts: &[(f32, f32)]| -> Vec<(f32, f32)> { pts.iter().map(|(x, y)| (ox + x, oy + y)).collect() };
    match kind {
        "shift" => {
            let pts = p(&[(20.0, 5.0), (35.0, 21.0), (27.0, 21.0), (27.0, 33.0), (13.0, 33.0), (13.0, 21.0), (5.0, 21.0)]);
            c.polygon(color, &pts, if filled { 0.0 } else { 3.0 });
        }
        "back" => {
            c.polygon(color, &p(&[(2.0, 20.0), (13.0, 8.0), (37.0, 8.0), (37.0, 32.0), (13.0, 32.0)]), 3.0);
            c.line(color, (ox + 18.0, oy + 14.0), (ox + 29.0, oy + 26.0), 3.0);
            c.line(color, (ox + 29.0, oy + 14.0), (ox + 18.0, oy + 26.0), 3.0);
        }
        "ok" => c.polyline(color, &p(&[(8.0, 21.0), (16.0, 29.0), (32.0, 11.0)]), 4.0),
        _ => c.polyline(color, &p(&[(25.0, 8.0), (13.0, 20.0), (25.0, 32.0)]), 4.0),
    }
}

pub fn lock_icon(c: &mut Canvas, center: (i32, i32), color: Rgb) {
    let (x, y) = center;
    c.round_rect(color, Rect::new(x - 9, y - 2, 18, 14), 3, 0);
    // the shackle: half an ellipse 14 wide, 20 tall, 3 px thick
    let pts: Vec<(f32, f32)> = (0..=16).map(|i| {
        let a = PI * i as f32 / 16.0;
        (x as f32 + 5.5 * a.cos(), (y - 3) as f32 - 8.5 * a.sin())
    }).collect();
    c.polyline(color, &pts, 3.0);
}

/// A ring of dots, one bright, going round: something is on its way.
pub fn spinner(c: &mut Canvas, center: (i32, i32), r: i32, now: f64) {
    let t = theme::t();
    let n = 10;
    let lead = ((now * 12.0) as i64).rem_euclid(n);
    for i in 0..n {
        let a = 2.0 * std::f64::consts::PI * i as f64 / n as f64 - std::f64::consts::PI / 2.0;
        let fade = ((i - lead).rem_euclid(n)) as f64 / n as f64;
        let col = mix(t.select, t.bg, fade.min(0.85));
        let p = ((center.0 as f64 + r as f64 * a.cos()) as i32, (center.1 as f64 + r as f64 * a.sin()) as i32);
        c.circle(col, (p.0 as f32, p.1 as f32), (3).max(r / 6) as f32);
    }
}

/// A shading over everything (menus, pop-ups).
pub fn shade(c: &mut Canvas, alpha: u8) {
    c.rect_a((0, 0, 0), Rect::new(0, 0, W, H), alpha);
}

// --- buttons ------------------------------------------------------------------------------------------

/// What a button does when tapped (the closures of scoreboard.py).
#[derive(Clone, Debug, PartialEq)]
pub enum Act {
    Nothing,
    OpenSetup,
    OpenRules,
    CloseRules,
    CloseView,
    OpenSettings,
    SettingsBack,
    ShowLogin,
    HideLogin,
    RetryNow,
    SignInAgain,
    SignOut,
    OpenMenu,
    MenuNewMatch,
    EndMatch,
    EndNow,
    OpenBoards,
    PickBoard(String),
    Quit,
    SetOption(String, Value),
    Step(String, i64, i64),
    EditPlayer(usize),
    AddMe,
    AddBot,
    NewPlayer,
    PlayerAction(&'static str),
    Key(String),
    KeySpecial(&'static str),
    UseName(String),
    AddRecent(String),
    StartMatch,
    Undo,
    NextPlayer,
    ResetBoard,
    Calibrate,
    KeepControls(Box<Act>),
    TapTwice(&'static str, Box<Act>),
    OpenFix(usize, Vec<String>),
    FixPick(String),
    CloseFix,
    SetMode(String),
    SetLook(String),
    SetLanguage(String),
    OpenEnergy,
    EnergyOption(String, Value),
    IdleNow,
    OpenSoftware,
    SoftwareBack,
    SoftwareDo(&'static str),
    Power(&'static str, &'static str),
    OpenWifi,
    WifiBack,
    PickNetwork(String),
    Scan,
    Disconnect,
    SyncTime,
    OpenAccountLogin,
    OpenPasswordLogin,
}

#[derive(Clone, Debug)]
pub struct Button {
    pub rect: Rect,
    pub label: String,
    pub act: Act,
    pub color: Rgb,
    pub text_color: Rgb,
    pub size: i32,
    pub wheel: bool,
}

impl Button {
    pub fn new(rect: Rect, label: &str, act: Act) -> Button {
        let t = theme::t();
        Button { rect, label: label.to_string(), act, color: t.btn, text_color: t.text, size: 40, wheel: false }
    }
    pub fn color(mut self, c: Rgb) -> Self {
        self.color = c;
        self
    }
    pub fn fg(mut self, c: Rgb) -> Self {
        self.text_color = c;
        self
    }
    pub fn size(mut self, s: i32) -> Self {
        self.size = s;
        self
    }
    pub fn same(&self, o: &Button) -> bool {
        self.rect == o.rect && self.label == o.label
    }

    pub fn draw(&self, c: &mut Canvas, pressed: bool) {
        let t = theme::t();
        if self.color == t.primary && !pressed {
            c.gradient(self.rect, t.primary_grad.0, t.primary_grad.1, 14);
        } else {
            c.round_rect(if pressed { t.btn_down } else { self.color }, self.rect, 14, 0);
        }
        if !self.label.is_empty() {
            let mut fg = self.text_color;
            if fg == t.text {
                fg = readable(if pressed { t.btn_down } else { self.color });
            }
            text(c, &self.label, self.size, fg, self.rect.center(), "center", self.rect.w - 20, SB);
        }
    }
}

// --- players and darts ---------------------------------------------------------------------------------
pub fn bot_average(level: i64) -> i64 {
    10 + 10 * level
}

pub fn kind(p: &Value) -> &str {
    p.get("kind").and_then(|k| k.as_str()).unwrap_or("guest")
}

pub fn level(p: &Value) -> i64 {
    p.get("level").and_then(|l| l.as_i64()).unwrap_or(5)
}

pub fn player_label(p: &Value, me: &str) -> String {
    match kind(p) {
        "me" => me.to_string(),
        "bot" => format!("Bot {}{}", level(p), if p.get("speed").and_then(|s| s.as_str()) == Some("fast") { "  >>" } else { "" }),
        _ => p.get("name").and_then(|n| n.as_str()).unwrap_or("").to_string(),
    }
}

/// T20, S5, D16, 25, Bull or Miss, however the dart was written; "" for no dart.
pub fn field_name(label: &str) -> String {
    match crate::segments::parse(label) {
        None => String::new(),
        Some((0, _)) => if label.trim().is_empty() { String::new() } else { "Miss".into() },
        Some((25, m)) => if m == 2 { "Bull".into() } else { "25".into() },
        Some((n, m)) => format!("{}{}", ["S", "D", "T"][(m.clamp(1, 3) - 1) as usize], n),
    }
}

/// A QR code, size x size, black on white (nearest-neighbour, sharp).
pub fn qr(data: &str, size: i32) -> Option<Arc<Pixmap>> {
    if data.is_empty() {
        return None;
    }
    cached(format!("qr{size}:{data}"), || {
        let code = qrcode::QrCode::with_error_correction_level(data.as_bytes(), qrcode::EcLevel::M).ok()?;
        let n = code.width();
        let colors = code.to_colors();
        let mut pm = Pixmap::new(size as u32, size as u32)?;
        let s = size as usize;
        let d = pm.data_mut();
        for y in 0..s {
            for x in 0..s {
                let dark = colors[(y * n / s) * n + x * n / s] == qrcode::Color::Dark;
                let v = if dark { 0 } else { 255 };
                d[(y * s + x) * 4..(y * s + x) * 4 + 4].copy_from_slice(&[v, v, v, 255]);
            }
        }
        Some(pm)
    })
}

/// Drop the pictures made in the old look.
pub fn clear_cache() {
    cache().lock().unwrap().clear();
}
