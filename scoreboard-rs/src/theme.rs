//! The looks: three colours, each in dark and light (Settings > Look; light or dark in Settings > Energy).
//! Port of the colour tables in scoreboard.py. t() gives the colours in use.
use crate::gfx::Rgb;
use std::sync::RwLock;

// Same for every look
pub const TAKEOUT_BG: Rgb = (150, 72, 0);
pub const TAKEOUT_EDGE: Rgb = (255, 150, 40);
pub const ON_DARK: Rgb = (240, 244, 250);
pub const INK: Rgb = (16, 20, 30);
pub const BRIGHT_GREEN: Rgb = (18, 207, 129);
pub const BRIGHT_RED: Rgb = (226, 78, 103);
pub const CHECKOUT: Rgb = (247, 212, 88);
pub const BUST_BG: Rgb = (106, 22, 36);
pub const BUST_BOX: Rgb = (70, 12, 24);
pub const BOT_BG: Rgb = (52, 28, 100);
pub const BOT_TEXT: Rgb = (153, 105, 232);
pub const IDLE_CLOCK: Rgb = (120, 130, 150);
pub const IDLE_DATE: Rgb = (70, 78, 94);

pub const THEME_NAMES: [(&str, &str); 3] = [("sapphire", "Sapphire"), ("jade", "Jade"), ("amethyst", "Amethyst")];

#[derive(Clone, Copy, Debug)]
pub struct Theme {
    pub name: &'static str,
    pub mode: &'static str,
    pub bg: Rgb,
    pub bg_glow: Rgb,
    pub panel: Rgb,
    pub card_edge: Rgb,
    pub btn: Rgb,
    pub btn_down: Rgb,
    pub text: Rgb,
    pub dim: Rgb,
    pub faint: Rgb,
    pub select: Rgb,
    pub primary: Rgb,
    pub primary_on: Rgb,
    pub primary_grad: (Rgb, Rgb),
    pub hero: Rgb,
    pub hero_grad: (Rgb, Rgb),
    pub kb_bg: Rgb,
    pub key: Rgb,
    pub key_dark: Rgb,
    pub key_pop: Rgb,
    pub edge_active: Rgb,
    pub score_dim: Rgb,
    pub outline: Rgb,
    pub panel_active: Rgb,
    pub active_sub: Rgb,
    pub dart_box: Rgb,
    pub active_digits: Rgb,
    pub hero_sub: Rgb,
    pub on_card_text: Rgb,
    // signal colours for text on the page (darker in light mode)
    pub green: Rgb,
    pub red: Rgb,
    pub amber: Rgb,
}

struct Deep {
    active: Rgb,
    active_sub: Rgb,
    dart_box: Rgb,
    digits: Rgb,
    hero_sub: Rgb,
    on_card: Rgb,
}

const SAPPHIRE: Deep = Deep { active: (0, 18, 54), active_sub: (177, 201, 245), dart_box: (8, 32, 84),
    digits: (205, 214, 232), hero_sub: (190, 210, 248), on_card: (16, 54, 150) };
const JADE: Deep = Deep { active: (0, 38, 34), active_sub: (160, 226, 208), dart_box: (2, 62, 55),
    digits: (204, 228, 220), hero_sub: (178, 236, 220), on_card: (6, 92, 80) };
const AMETHYST: Deep = Deep { active: (34, 8, 52), active_sub: (222, 190, 245), dart_box: (60, 18, 88),
    digits: (226, 214, 236), hero_sub: (232, 204, 250), on_card: (104, 30, 150) };

#[allow(clippy::too_many_arguments)]
fn look(name: &'static str, mode: &'static str, accent: Rgb, grad: (Rgb, Rgb), hero: Rgb, hero_grad: (Rgb, Rgb),
        edge: Rgb, bg: Rgb, glow: Rgb, panel: Rgb, card_edge: Rgb, btn: Rgb, btn_down: Rgb, text: Rgb, dim: Rgb,
        faint: Rgb, kb: Rgb, key: Rgb, key_dark: Rgb, key_pop: Rgb, score: Rgb, outline: Rgb, d: &Deep) -> Theme {
    let (green, red, amber) = if mode == "dark" {
        ((18, 207, 129), (226, 78, 103), (247, 212, 88))
    } else {
        ((6, 140, 88), (196, 38, 70), (166, 112, 0))
    };
    Theme {
        name, mode, bg, bg_glow: glow, panel, card_edge, btn, btn_down, text, dim, faint, select: accent,
        primary: accent, primary_on: (255, 255, 255), primary_grad: grad, hero, hero_grad, kb_bg: kb, key, key_dark,
        key_pop, edge_active: edge, score_dim: score, outline, panel_active: d.active, active_sub: d.active_sub,
        dart_box: d.dart_box, active_digits: d.digits, hero_sub: d.hero_sub, on_card_text: d.on_card, green, red, amber,
    }
}

pub fn make(name: &str, mode: &str) -> Theme {
    let dark = mode != "light";
    match (name, dark) {
        ("jade", true) => look("jade", "dark", (12, 150, 132), ((30, 196, 168), (10, 128, 114)), (8, 110, 98),
            ((16, 152, 132), (4, 48, 44)), (44, 212, 180), (3, 13, 12), (10, 60, 52), (10, 27, 25), (22, 54, 49),
            (17, 43, 40), (34, 72, 66), (234, 247, 243), (136, 176, 166), (64, 100, 92), (5, 19, 18), (20, 50, 46),
            (12, 34, 31), (36, 80, 72), (190, 214, 207), (30, 70, 63), &JADE),
        ("jade", false) => look("jade", "light", (10, 138, 122), ((26, 182, 158), (10, 124, 112)), (10, 128, 114),
            ((22, 168, 146), (6, 90, 82)), (10, 138, 122), (230, 244, 240), (192, 234, 222), (255, 255, 255),
            (202, 228, 221), (220, 239, 234), (190, 222, 213), (10, 36, 32), (70, 106, 97), (138, 170, 161),
            (214, 235, 229), (255, 255, 255), (196, 222, 214), (176, 210, 200), (56, 90, 82), (188, 218, 210), &JADE),
        ("amethyst", true) => look("amethyst", "dark", (164, 72, 218), ((200, 102, 244), (136, 50, 194)),
            (116, 40, 166), ((158, 60, 210), (52, 16, 86)), (206, 122, 255), (12, 6, 19), (56, 20, 78), (26, 14, 37),
            (55, 32, 73), (43, 24, 59), (72, 44, 94), (246, 238, 250), (176, 154, 194), (96, 76, 116), (17, 9, 26),
            (47, 28, 65), (31, 18, 45), (78, 50, 104), (216, 200, 226), (70, 44, 92), &AMETHYST),
        ("amethyst", false) => look("amethyst", "light", (146, 58, 200), ((180, 90, 234), (128, 46, 184)),
            (128, 46, 182), ((166, 78, 224), (94, 28, 148)), (146, 58, 200), (244, 238, 250), (230, 210, 248),
            (255, 255, 255), (228, 214, 240), (238, 228, 248), (218, 200, 236), (34, 14, 48), (108, 84, 128),
            (174, 156, 190), (232, 222, 244), (255, 255, 255), (220, 206, 236), (204, 184, 226), (84, 60, 104),
            (218, 202, 234), &AMETHYST),
        (_, false) => look("sapphire", "light", (32, 98, 226), ((52, 124, 248), (28, 86, 212)), (24, 80, 200),
            ((40, 104, 236), (18, 56, 160)), (32, 98, 226), (232, 238, 248), (204, 220, 250), (255, 255, 255),
            (212, 222, 240), (224, 232, 246), (196, 210, 234), (14, 24, 44), (80, 94, 122), (148, 160, 184),
            (220, 228, 242), (255, 255, 255), (204, 214, 232), (186, 202, 228), (64, 78, 104), (198, 210, 232),
            &SAPPHIRE),
        _ => look("sapphire", "dark", (38, 108, 238), ((58, 132, 255), (30, 92, 222)), (20, 66, 178),
            ((26, 84, 214), (10, 32, 96)), (70, 136, 255), (4, 8, 19), (17, 38, 88), (12, 20, 38), (27, 40, 70),
            (24, 35, 61), (46, 62, 99), (236, 241, 250), (145, 159, 187), (72, 86, 116), (8, 14, 29), (30, 42, 70),
            (19, 29, 52), (52, 70, 110), (196, 205, 222), (40, 56, 90), &SAPPHIRE),
    }
}

static CURRENT: RwLock<Option<Theme>> = RwLock::new(None);

/// The colours in use.
pub fn t() -> Theme {
    CURRENT.read().unwrap().unwrap_or_else(|| make("sapphire", "dark"))
}

/// Switch the look (and light or dark); older names map to Sapphire.
pub fn set_theme(name: &str, mode: &str) {
    let name = match name {
        "night" | "blue" | "graphite" => "sapphire",
        n if THEME_NAMES.iter().any(|t| t.0 == n) => n,
        _ => "sapphire",
    };
    let mode = if mode == "dark" || mode == "light" { mode } else { t().mode };
    *CURRENT.write().unwrap() = Some(make(name, mode));
    crate::gfx::clear_caches();
}
