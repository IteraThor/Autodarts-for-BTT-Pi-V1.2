//! Drawing: the canvas (tiny-skia), lettering (Inter via ab_glyph) and the shapes the scoreboard is
//! made of. Port of the drawing helpers in scoreboard.py; sizes and positions mean the same.
use ab_glyph::{Font, FontVec, GlyphId, PxScale, ScaleFont, point};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use tiny_skia::{
    FillRule, FilterQuality, GradientStop, LinearGradient, Mask, Paint, PathBuilder, Pixmap, PixmapPaint,
    Point, Rect as SkRect, Shader, SpreadMode, Stroke, Transform,
};

pub type Rgb = (u8, u8, u8);

pub const W: i32 = 1024;
pub const H: i32 = 600;

// --- rectangles (like pygame.Rect) -----------------------------------------------------------------
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl Rect {
    pub const fn new(x: i32, y: i32, w: i32, h: i32) -> Self {
        Rect { x, y, w, h }
    }
    pub fn right(&self) -> i32 {
        self.x + self.w
    }
    pub fn bottom(&self) -> i32 {
        self.y + self.h
    }
    pub fn centerx(&self) -> i32 {
        self.x + self.w / 2
    }
    pub fn centery(&self) -> i32 {
        self.y + self.h / 2
    }
    pub fn center(&self) -> (i32, i32) {
        (self.centerx(), self.centery())
    }
    pub fn contains(&self, p: (i32, i32)) -> bool {
        p.0 >= self.x && p.0 < self.right() && p.1 >= self.y && p.1 < self.bottom()
    }
    pub fn inflate(&self, dw: i32, dh: i32) -> Rect {
        Rect::new(self.x - dw / 2, self.y - dh / 2, self.w + dw, self.h + dh)
    }
    pub fn moved(&self, dx: i32, dy: i32) -> Rect {
        Rect::new(self.x + dx, self.y + dy, self.w, self.h)
    }
    /// A rect of size (w, h) placed so that its `anchor` point is at `pos` (pygame's get_rect(**{anchor: pos})).
    pub fn anchored(w: i32, h: i32, pos: (i32, i32), anchor: &str) -> Rect {
        let (x, y) = pos;
        let (rx, ry) = match anchor {
            "topleft" => (x, y),
            "topright" => (x - w, y),
            "bottomleft" => (x, y - h),
            "bottomright" => (x - w, y - h),
            "midleft" => (x, y - h / 2),
            "midright" => (x - w, y - h / 2),
            "midtop" => (x - w / 2, y),
            "midbottom" => (x - w / 2, y - h),
            "center" => (x - w / 2, y - h / 2),
            _ => (x, y),
        };
        Rect::new(rx, ry, w, h)
    }
    fn sk(&self) -> Option<SkRect> {
        SkRect::from_xywh(self.x as f32, self.y as f32, self.w as f32, self.h as f32)
    }
}

pub fn mix(a: Rgb, b: Rgb, t: f64) -> Rgb {
    let m = |x: u8, y: u8| (x as f64 + (y as f64 - x as f64) * t).round_ties_even().clamp(0.0, 255.0) as u8;
    (m(a.0, b.0), m(a.1, b.1), m(a.2, b.2))
}

fn paint(c: Rgb, alpha: u8) -> Paint<'static> {
    let mut p = Paint::default();
    p.set_color_rgba8(c.0, c.1, c.2, alpha);
    p.anti_alias = true;
    p
}

fn rrect_path(r: Rect, radius: f32) -> Option<tiny_skia::Path> {
    let rad = radius.min(r.w as f32 / 2.0).min(r.h as f32 / 2.0).max(0.0);
    let (x, y, w, h) = (r.x as f32, r.y as f32, r.w as f32, r.h as f32);
    let mut pb = PathBuilder::new();
    if rad < 0.5 {
        pb.push_rect(SkRect::from_xywh(x, y, w, h)?);
        return pb.finish();
    }
    push_rrect(&mut pb, x, y, w, h, rad);
    pb.finish()
}

fn push_rrect(pb: &mut PathBuilder, x: f32, y: f32, w: f32, h: f32, r: f32) {
    let k = 0.552_284_8 * r; // circle by four cubic curves
    pb.move_to(x + r, y);
    pb.line_to(x + w - r, y);
    pb.cubic_to(x + w - r + k, y, x + w, y + r - k, x + w, y + r);
    pb.line_to(x + w, y + h - r);
    pb.cubic_to(x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h);
    pb.line_to(x + r, y + h);
    pb.cubic_to(x + r - k, y + h, x, y + h - r + k, x, y + h - r);
    pb.line_to(x, y + r);
    pb.cubic_to(x, y + r - k, x + r - k, y, x + r, y);
    pb.close();
}

// --- the canvas --------------------------------------------------------------------------------------
pub struct Canvas {
    pub pm: Pixmap,
    clip: Option<Mask>,
}

impl Canvas {
    pub fn new(w: i32, h: i32) -> Canvas {
        Canvas { pm: Pixmap::new(w as u32, h as u32).expect("canvas"), clip: None }
    }
    pub fn width(&self) -> i32 {
        self.pm.width() as i32
    }
    pub fn height(&self) -> i32 {
        self.pm.height() as i32
    }

    pub fn fill(&mut self, c: Rgb) {
        self.pm.fill(tiny_skia::Color::from_rgba8(c.0, c.1, c.2, 255));
    }

    /// Everything drawn until clear_clip() only lands inside r (rounded by radius).
    pub fn set_clip(&mut self, r: Rect, radius: f32) {
        let mut m = Mask::new(self.pm.width(), self.pm.height()).unwrap();
        if let Some(p) = rrect_path(r, radius) {
            m.fill_path(&p, FillRule::Winding, true, Transform::identity());
        }
        self.clip = Some(m);
    }
    pub fn clear_clip(&mut self) {
        self.clip = None;
    }

    pub fn rect(&mut self, c: Rgb, r: Rect) {
        self.rect_a(c, r, 255);
    }
    pub fn rect_a(&mut self, c: Rgb, r: Rect, alpha: u8) {
        if let Some(sk) = r.sk() {
            let mut p = paint(c, alpha);
            p.anti_alias = false;
            self.pm.fill_rect(sk, &p, Transform::identity(), self.clip.as_ref());
        }
    }

    /// A rounded rectangle, filled (width 0) or an outline of `width` (drawn inside the rectangle).
    pub fn round_rect(&mut self, c: Rgb, r: Rect, radius: i32, width: i32) {
        self.round_rect_a(c, r, radius, width, 255);
    }
    pub fn round_rect_a(&mut self, c: Rgb, r: Rect, radius: i32, width: i32, alpha: u8) {
        let rad = radius.min(r.w / 2).min(r.h / 2) as f32;
        if r.w <= 0 || r.h <= 0 {
            return;
        }
        if width <= 0 {
            if let Some(p) = rrect_path(r, rad) {
                self.pm.fill_path(&p, &paint(c, alpha), FillRule::Winding, Transform::identity(), self.clip.as_ref());
            }
            return;
        }
        let mut pb = PathBuilder::new();
        let (x, y, w, h) = (r.x as f32, r.y as f32, r.w as f32, r.h as f32);
        push_rrect(&mut pb, x, y, w, h, rad.max(0.01));
        let wf = width as f32;
        if w > 2.0 * wf && h > 2.0 * wf {
            push_rrect(&mut pb, x + wf, y + wf, w - 2.0 * wf, h - 2.0 * wf, (rad - wf).max(0.01));
        }
        if let Some(p) = pb.finish() {
            self.pm.fill_path(&p, &paint(c, alpha), FillRule::EvenOdd, Transform::identity(), self.clip.as_ref());
        }
    }

    /// A top-to-bottom colour blend, optionally with rounded corners.
    pub fn gradient(&mut self, r: Rect, top: Rgb, bottom: Rgb, radius: i32) {
        let Some(p) = rrect_path(r, radius as f32) else { return };
        let shader = LinearGradient::new(
            Point::from_xy(0.0, r.y as f32),
            Point::from_xy(0.0, (r.bottom() - 1).max(r.y + 1) as f32),
            vec![
                GradientStop::new(0.0, tiny_skia::Color::from_rgba8(top.0, top.1, top.2, 255)),
                GradientStop::new(1.0, tiny_skia::Color::from_rgba8(bottom.0, bottom.1, bottom.2, 255)),
            ],
            SpreadMode::Pad,
            Transform::identity(),
        );
        let mut pt = Paint::default();
        pt.anti_alias = true;
        pt.shader = shader.unwrap_or(Shader::SolidColor(tiny_skia::Color::from_rgba8(top.0, top.1, top.2, 255)));
        self.pm.fill_path(&p, &pt, FillRule::Winding, Transform::identity(), self.clip.as_ref());
    }

    pub fn circle(&mut self, c: Rgb, center: (f32, f32), r: f32) {
        self.circle_a(c, center, r, 255);
    }
    pub fn circle_a(&mut self, c: Rgb, center: (f32, f32), r: f32, alpha: u8) {
        if let Some(p) = PathBuilder::from_circle(center.0, center.1, r.max(0.1)) {
            self.pm.fill_path(&p, &paint(c, alpha), FillRule::Winding, Transform::identity(), self.clip.as_ref());
        }
    }
    /// A ring of `width` inside radius r.
    pub fn ring(&mut self, c: Rgb, center: (f32, f32), r: f32, width: f32, alpha: u8) {
        let mut pb = PathBuilder::new();
        pb.push_circle(center.0, center.1, r);
        if r - width > 0.1 {
            pb.push_circle(center.0, center.1, r - width);
        }
        if let Some(p) = pb.finish() {
            self.pm.fill_path(&p, &paint(c, alpha), FillRule::EvenOdd, Transform::identity(), self.clip.as_ref());
        }
    }

    /// pygame.draw.arc of a circle: angles in radians, counter-clockwise from 3 o'clock, `width` inward.
    pub fn arc(&mut self, c: Rgb, center: (f32, f32), r: f32, start: f32, stop: f32, width: f32) {
        let rr = r - width / 2.0;
        let steps = 24;
        let mut pb = PathBuilder::new();
        for i in 0..=steps {
            let a = start + (stop - start) * i as f32 / steps as f32;
            let (x, y) = (center.0 + rr * a.cos(), center.1 - rr * a.sin());
            if i == 0 { pb.move_to(x, y) } else { pb.line_to(x, y) }
        }
        if let Some(p) = pb.finish() {
            let st = Stroke { width, ..Stroke::default() };
            self.pm.stroke_path(&p, &paint(c, 255), &st, Transform::identity(), self.clip.as_ref());
        }
    }

    pub fn line(&mut self, c: Rgb, a: (f32, f32), b: (f32, f32), width: f32) {
        self.line_a(c, a, b, width, 255);
    }
    pub fn line_a(&mut self, c: Rgb, a: (f32, f32), b: (f32, f32), width: f32, alpha: u8) {
        let mut pb = PathBuilder::new();
        pb.move_to(a.0, a.1);
        pb.line_to(b.0, b.1);
        if let Some(p) = pb.finish() {
            let st = Stroke { width, ..Stroke::default() };
            self.pm.stroke_path(&p, &paint(c, alpha), &st, Transform::identity(), self.clip.as_ref());
        }
    }

    /// Connected lines with round joints and ends (the keyboard's tick, the back chevron).
    pub fn polyline(&mut self, c: Rgb, pts: &[(f32, f32)], width: f32) {
        let mut pb = PathBuilder::new();
        for (i, p) in pts.iter().enumerate() {
            if i == 0 { pb.move_to(p.0, p.1) } else { pb.line_to(p.0, p.1) }
        }
        if let Some(p) = pb.finish() {
            let st = Stroke {
                width,
                line_cap: tiny_skia::LineCap::Round,
                line_join: tiny_skia::LineJoin::Round,
                ..Stroke::default()
            };
            self.pm.stroke_path(&p, &paint(c, 255), &st, Transform::identity(), self.clip.as_ref());
        }
    }

    pub fn polygon(&mut self, c: Rgb, pts: &[(f32, f32)], width: f32) {
        let mut pb = PathBuilder::new();
        for (i, p) in pts.iter().enumerate() {
            if i == 0 { pb.move_to(p.0, p.1) } else { pb.line_to(p.0, p.1) }
        }
        pb.close();
        let Some(p) = pb.finish() else { return };
        if width <= 0.0 {
            self.pm.fill_path(&p, &paint(c, 255), FillRule::Winding, Transform::identity(), self.clip.as_ref());
        } else {
            let st = Stroke { width, line_join: tiny_skia::LineJoin::Miter, ..Stroke::default() };
            self.pm.stroke_path(&p, &paint(c, 255), &st, Transform::identity(), self.clip.as_ref());
        }
    }

    /// Another picture on this one, its top left at (x, y).
    pub fn blit(&mut self, img: &Pixmap, x: i32, y: i32) {
        self.pm.draw_pixmap(x, y, img.as_ref(), &PixmapPaint::default(), Transform::identity(), self.clip.as_ref());
    }
    pub fn blit_alpha(&mut self, img: &Pixmap, x: i32, y: i32, opacity: f32) {
        let p = PixmapPaint { opacity, ..PixmapPaint::default() };
        self.pm.draw_pixmap(x, y, img.as_ref(), &p, Transform::identity(), self.clip.as_ref());
    }
    /// img scaled smoothly into r.
    pub fn blit_scaled(&mut self, img: &Pixmap, r: Rect) {
        let sx = r.w as f32 / img.width() as f32;
        let sy = r.h as f32 / img.height() as f32;
        let p = PixmapPaint { quality: FilterQuality::Bicubic, ..PixmapPaint::default() };
        self.pm.draw_pixmap(0, 0, img.as_ref(), &p,
                            Transform::from_row(sx, 0.0, 0.0, sy, r.x as f32, r.y as f32), self.clip.as_ref());
    }

    /// img copied in at (x, y) as it is, no blending (an opaque picture, quickly).
    pub fn copy_at(&mut self, img: &Pixmap, x: i32, y: i32) {
        if self.clip.is_some() {
            return self.blit(img, x, y);
        }
        let (cw, ch) = (self.width(), self.height());
        let (iw, ih) = (img.width() as i32, img.height() as i32);
        let (x0, x1) = (x.max(0), (x + iw).min(cw));
        if x1 <= x0 {
            return;
        }
        let src = img.data();
        let dst = self.pm.data_mut();
        for row in y.max(0)..(y + ih).min(ch) {
            let s = (((row - y) * iw + (x0 - x)) * 4) as usize;
            let d = ((row * cw + x0) * 4) as usize;
            let n = ((x1 - x0) * 4) as usize;
            dst[d..d + n].copy_from_slice(&src[s..s + n]);
        }
    }

    /// Replaces the whole picture with img (same size): the background, quickly.
    pub fn copy_from(&mut self, img: &Pixmap) {
        if img.width() == self.pm.width() && img.height() == self.pm.height() {
            self.pm.data_mut().copy_from_slice(img.data());
        }
    }

    /// Darkens (or lightens) everything: each channel times level/255 (the dimmed idle picture).
    pub fn scale_brightness(&mut self, level: u8) {
        for px in self.pm.data_mut().chunks_exact_mut(4) {
            for c in &mut px[..3] {
                *c = ((*c as u32 * level as u32) / 255) as u8;
            }
        }
    }

    /// Blends `color` into the canvas through a coverage map (0-255), its top left at (x, y).
    pub fn blend_coverage(&mut self, cov: &[u8], cw: i32, ch: i32, x: i32, y: i32, color: Rgb, opacity: f32) {
        let (pw, ph) = (self.width(), self.height());
        let clip = self.clip.as_ref().map(|m| m.data());
        let data = self.pm.data_mut();
        for j in 0..ch {
            let py = y + j;
            if py < 0 || py >= ph {
                continue;
            }
            for i in 0..cw {
                let px = x + i;
                if px < 0 || px >= pw {
                    continue;
                }
                let mut a = cov[(j * cw + i) as usize] as f32 / 255.0 * opacity;
                if let Some(m) = clip {
                    a *= m[(py * pw + px) as usize] as f32 / 255.0; // only inside the clip area
                }
                if a <= 0.0 {
                    continue;
                }
                let k = ((py * pw + px) * 4) as usize;
                let d = &mut data[k..k + 4];
                d[0] = (d[0] as f32 + (color.0 as f32 - d[0] as f32) * a).round() as u8;
                d[1] = (d[1] as f32 + (color.1 as f32 - d[1] as f32) * a).round() as u8;
                d[2] = (d[2] as f32 + (color.2 as f32 - d[2] as f32) * a).round() as u8;
                d[3] = 255;
            }
        }
    }

    /// The picture as the framebuffer holds it: 3 bytes a pixel, blue, green, red (24 bpp, R at 0xFF0000).
    pub fn to_bgr(&self) -> Vec<u8> {
        let mut out = Vec::with_capacity((self.width() * self.height() * 3) as usize);
        for px in self.pm.data().chunks_exact(4) {
            out.extend_from_slice(&[px[2], px[1], px[0]]);
        }
        out
    }
}

// --- lettering ---------------------------------------------------------------------------------------
pub const SCALE: f64 = 0.70;

#[derive(Clone, Copy, PartialEq, Eq, Hash, Debug)]
pub enum Weight {
    Medium,
    Semibold,
    Bold,
    Display,
}

impl Weight {
    fn file(self) -> &'static str {
        match self {
            Weight::Medium => "Inter-Medium.otf",
            Weight::Semibold => "Inter-SemiBold.otf",
            Weight::Bold => "Inter-Bold.otf",
            Weight::Display => "InterDisplay-SemiBold.otf",
        }
    }
}

static FONT_DIR: OnceLock<PathBuf> = OnceLock::new();

pub fn set_font_dir(p: PathBuf) {
    let _ = FONT_DIR.set(p);
}

fn fonts() -> &'static Mutex<HashMap<Weight, &'static FontVec>> {
    static F: OnceLock<Mutex<HashMap<Weight, &'static FontVec>>> = OnceLock::new();
    F.get_or_init(|| Mutex::new(HashMap::new()))
}

fn font(w: Weight) -> &'static FontVec {
    let mut m = fonts().lock().unwrap();
    if let Some(f) = m.get(&w) {
        return f;
    }
    let dir = FONT_DIR.get().cloned().unwrap_or_else(|| PathBuf::from("fonts"));
    let data = std::fs::read(dir.join(w.file()))
        .or_else(|_| std::fs::read(dir.join(Weight::Medium.file())))
        .unwrap_or_else(|e| panic!("font {} missing in {}: {e}", w.file(), dir.display()));
    let f: &'static FontVec = Box::leak(Box::new(FontVec::try_from_vec(data).expect("font file")));
    m.insert(w, f);
    f
}

/// The pixel size (em) for a size in the units of pygame's old built-in font, as font() in scoreboard.py.
pub fn px_for(size: i32) -> i32 {
    (8.0f64).max(2.0 * (size as f64 * SCALE / 2.0).round_ties_even()) as i32
}

/// A rasterised glyph: coverage map and its offset from the pen position on the baseline.
struct Glyph {
    cov: Vec<u8>,
    w: i32,
    h: i32,
    dx: i32,
    dy: i32,
}

type GlyphKey = (Weight, i32, u16, u8);

fn glyph_cache() -> &'static Mutex<HashMap<GlyphKey, std::sync::Arc<Glyph>>> {
    static G: OnceLock<Mutex<HashMap<GlyphKey, std::sync::Arc<Glyph>>>> = OnceLock::new();
    G.get_or_init(|| Mutex::new(HashMap::new()))
}

fn scale_for(f: &FontVec, px: f32) -> PxScale {
    let upem = f.units_per_em().unwrap_or(1000.0);
    PxScale::from(px * f.height_unscaled() / upem)
}

fn glyph(w: Weight, px: i32, id: GlyphId, frac: u8) -> std::sync::Arc<Glyph> {
    let key = (w, px, id.0, frac);
    if let Some(g) = glyph_cache().lock().unwrap().get(&key) {
        return g.clone();
    }
    let f = font(w);
    let scale = scale_for(f, px as f32);
    let g = id.with_scale_and_position(scale, point(frac as f32 / 4.0, 0.0));
    let out = match f.outline_glyph(g) {
        Some(og) => {
            let b = og.px_bounds();
            let (gw, gh) = (b.width().ceil() as i32, b.height().ceil() as i32);
            let mut cov = vec![0u8; (gw.max(0) * gh.max(0)) as usize];
            og.draw(|x, y, c| {
                let i = (y as i32 * gw + x as i32) as usize;
                if i < cov.len() {
                    cov[i] = (c.clamp(0.0, 1.0) * 255.0).round() as u8;
                }
            });
            Glyph { cov, w: gw, h: gh, dx: b.min.x.floor() as i32, dy: b.min.y.floor() as i32 }
        }
        None => Glyph { cov: vec![], w: 0, h: 0, dx: 0, dy: 0 },
    };
    let arc = std::sync::Arc::new(out);
    let mut c = glyph_cache().lock().unwrap();
    if c.len() > 6000 {
        c.clear();
    }
    c.insert(key, arc.clone());
    arc
}

/// Width and height of s at px (height as pygame gives it: ascent - descent), and the ascent.
pub fn measure_px(s: &str, px: i32, w: Weight) -> (i32, i32, i32) {
    let f = font(w);
    let sf = f.as_scaled(scale_for(f, px as f32));
    let mut x = 0.0f32;
    let mut prev: Option<GlyphId> = None;
    for c in s.chars() {
        let id = f.glyph_id(c);
        if let Some(p) = prev {
            x += sf.kern(p, id);
        }
        x += sf.h_advance(id);
        prev = Some(id);
    }
    let asc = sf.ascent().ceil() as i32;
    let desc = sf.descent().floor() as i32;
    (x.ceil() as i32, asc - desc, asc)
}

/// Draws s (not translated) with its top left at (x, y); like pygame's Font.render + blit.
pub fn draw_px(c: &mut Canvas, s: &str, px: i32, w: Weight, color: Rgb, x: i32, y: i32, opacity: f32) {
    let f = font(w);
    let sf = f.as_scaled(scale_for(f, px as f32));
    let base = y + sf.ascent().ceil() as i32;
    let mut pen = x as f32;
    let mut prev: Option<GlyphId> = None;
    for ch in s.chars() {
        let id = f.glyph_id(ch);
        if let Some(p) = prev {
            pen += sf.kern(p, id);
        }
        let ix = pen.floor();
        let frac = ((pen - ix) * 4.0).floor() as u8;
        let g = glyph(w, px, id, frac.min(3));
        if g.w > 0 {
            c.blend_coverage(&g.cov, g.w, g.h, ix as i32 + g.dx, base + g.dy, color, opacity);
        }
        pen += sf.h_advance(id);
        prev = Some(id);
    }
}

/// text() of scoreboard.py: translated, shrunk until it fits max_w, placed by anchor. Returns its rect.
#[allow(clippy::too_many_arguments)]
pub fn text(c: &mut Canvas, s: &str, size: i32, color: Rgb, pos: (i32, i32), anchor: &str, max_w: Option<i32>,
            weight: Weight) -> Rect {
    let s = crate::lang::tr(s);
    text_raw(c, &s, size, color, pos, anchor, max_w, weight)
}

#[allow(clippy::too_many_arguments)]
pub fn text_raw(c: &mut Canvas, s: &str, size: i32, color: Rgb, pos: (i32, i32), anchor: &str, max_w: Option<i32>,
                weight: Weight) -> Rect {
    let mut size = size;
    let mut px = px_for(size);
    let (mut tw, mut th, _) = measure_px(s, px, weight);
    if let Some(mw) = max_w.filter(|m| *m > 0) {
        while size > 12 && tw > mw {
            size -= 4;
            px = px_for(size);
            (tw, th, _) = measure_px(s, px, weight);
        }
    }
    let r = Rect::anchored(tw, th, pos, anchor);
    draw_px(c, s, px, weight, color, r.x, r.y, 1.0);
    r
}

/// The size s would have with text(): (width, height).
pub fn text_size(s: &str, size: i32, weight: Weight) -> (i32, i32) {
    let s = crate::lang::tr(s);
    let (w, h, _) = measure_px(&s, px_for(size), weight);
    (w, h)
}

/// Font.size() for an exact pixel size, untranslated.
pub fn size_px(s: &str, px: i32, weight: Weight) -> (i32, i32) {
    let (w, h, _) = measure_px(s, px, weight);
    (w, h)
}

/// s rendered at px into its own picture, cropped to the ink: (picture, ink width, ink height).
fn ink_picture(s: &str, px: i32, w: Weight, color: Rgb) -> Option<Pixmap> {
    let (tw, th, _) = measure_px(s, px, w);
    let mut tmp = Canvas::new(tw.max(1) + 4, th.max(1) + 4);
    // draw white-on-transparent: coverage into the alpha channel
    let f = font(w);
    let sf = f.as_scaled(scale_for(f, px as f32));
    let base = 2 + sf.ascent().ceil() as i32;
    let mut pen = 2.0f32;
    let (cw, chh) = (tmp.width(), tmp.height());
    let mut alpha = vec![0u8; (cw * chh) as usize];
    let mut prev: Option<GlyphId> = None;
    for ch in s.chars() {
        let id = f.glyph_id(ch);
        if let Some(p) = prev {
            pen += sf.kern(p, id);
        }
        let ix = pen.floor();
        let g = glyph(w, px, id, (((pen - ix) * 4.0).floor() as u8).min(3));
        for j in 0..g.h {
            for i in 0..g.w {
                let (x, y) = (ix as i32 + g.dx + i, base + g.dy + j);
                if x >= 0 && y >= 0 && x < cw && y < chh {
                    let k = (y * cw + x) as usize;
                    alpha[k] = alpha[k].max(g.cov[(j * g.w + i) as usize]);
                }
            }
        }
        pen += sf.h_advance(id);
        prev = Some(id);
    }
    // crop to the ink
    let (mut x0, mut y0, mut x1, mut y1) = (cw, chh, -1, -1);
    for y in 0..chh {
        for x in 0..cw {
            if alpha[(y * cw + x) as usize] > 0 {
                x0 = x0.min(x);
                y0 = y0.min(y);
                x1 = x1.max(x);
                y1 = y1.max(y);
            }
        }
    }
    if x1 < 0 {
        return None;
    }
    let (iw, ih) = (x1 - x0 + 1, y1 - y0 + 1);
    let mut pm = Pixmap::new(iw as u32, ih as u32)?;
    let data = pm.data_mut();
    for y in 0..ih {
        for x in 0..iw {
            let a = alpha[((y + y0) * cw + x + x0) as usize] as u32;
            let k = ((y * iw + x) * 4) as usize;
            // premultiplied
            data[k] = (color.0 as u32 * a / 255) as u8;
            data[k + 1] = (color.1 as u32 * a / 255) as u8;
            data[k + 2] = (color.2 as u32 * a / 255) as u8;
            data[k + 3] = a as u8;
        }
    }
    drop(tmp);
    Some(pm)
}

type BigKey = (String, i32, i32, Rgb, u32, Weight);

fn big_cache() -> &'static Mutex<HashMap<BigKey, std::sync::Arc<Pixmap>>> {
    static B: OnceLock<Mutex<HashMap<BigKey, std::sync::Arc<Pixmap>>>> = OnceLock::new();
    B.get_or_init(|| Mutex::new(HashMap::new()))
}

/// big_number() of scoreboard.py: s as large as fits w x h, a little taller than normal (condensed).
pub fn big_number(s: &str, w: i32, h: i32, color: Rgb, stretch: f32, weight: Weight) -> Option<std::sync::Arc<Pixmap>> {
    let key = (s.to_string(), w, h, color, stretch.to_bits(), weight);
    if let Some(p) = big_cache().lock().unwrap().get(&key) {
        return Some(p.clone());
    }
    let mut size = ((h as f64 / 0.72) as i32 / 20 + 1) * 20;
    let mut raw = ink_picture(s, size, weight, color)?;
    if (raw.height() as i32) < h {
        size = ((size as f64 * h as f64 / raw.height() as f64) as i32 / 20 + 1) * 20;
        raw = ink_picture(s, size, weight, color)?;
    }
    let (rw, rh) = (raw.width() as f32, raw.height() as f32);
    let mut th = (h as f32).min(rh);
    let mut tw = rw * th / rh / stretch;
    if tw > w as f32 {
        th = th * w as f32 / tw;
        tw = w as f32;
    }
    let (ow, oh) = ((tw as i32).max(1), (th as i32).max(1));
    let mut out = Pixmap::new(ow as u32, oh as u32)?;
    let p = PixmapPaint { quality: FilterQuality::Bicubic, ..PixmapPaint::default() };
    out.draw_pixmap(0, 0, raw.as_ref(), &p, Transform::from_scale(ow as f32 / rw, oh as f32 / rh), None);
    let arc = std::sync::Arc::new(out);
    let mut c = big_cache().lock().unwrap();
    if c.len() > 80 {
        c.clear();
    }
    c.insert(key, arc.clone());
    Some(arc)
}

/// Drop the pictures made for the old look (set_theme).
pub fn clear_caches() {
    big_cache().lock().unwrap().clear();
}

// --- colour helpers ---------------------------------------------------------------------------------
fn luminance(c: Rgb) -> f64 {
    let ch = |v: u8| {
        let v = v as f64 / 255.0;
        if v <= 0.03928 { v / 12.92 } else { ((v + 0.055) / 1.055).powf(2.4) }
    };
    0.2126 * ch(c.0) + 0.7152 * ch(c.1) + 0.0722 * ch(c.2)
}

pub fn contrast(a: Rgb, b: Rgb) -> f64 {
    let (la, lb) = (luminance(a), luminance(b));
    (la.max(lb) + 0.05) / (la.min(lb) + 0.05)
}

/// Light, dark or the look's text colour, whichever reads best on bg (readable() in scoreboard.py).
pub fn readable(bg: Rgb, text: Rgb, on_dark: Rgb, ink: Rgb) -> Rgb {
    if contrast(on_dark, bg) >= 3.0 {
        return on_dark;
    }
    let mut best = text;
    for c in [text, on_dark, ink] {
        if contrast(c, bg) > contrast(best, bg) {
            best = c;
        }
    }
    best
}

/// An image file (avatar) as a picture.
pub fn decode_image(bytes: &[u8]) -> Option<Pixmap> {
    let img = image::load_from_memory(bytes).ok()?.to_rgba8();
    let (w, h) = img.dimensions();
    let mut pm = Pixmap::new(w, h)?;
    for (k, px) in img.pixels().enumerate() {
        let a = px[3] as u32;
        let d = &mut pm.data_mut()[k * 4..k * 4 + 4];
        d[0] = (px[0] as u32 * a / 255) as u8;
        d[1] = (px[1] as u32 * a / 255) as u8;
        d[2] = (px[2] as u32 * a / 255) as u8;
        d[3] = a as u8;
    }
    Some(pm)
}

/// A circle-shaped cut of img, size x size (the account picture).
pub fn round_picture(img: &Pixmap, size: i32) -> Option<Pixmap> {
    let mut out = Pixmap::new(size as u32, size as u32)?;
    let (iw, ih) = (img.width() as f32, img.height() as f32);
    let s = size as f32 / iw.min(ih); // fill the circle, centred
    let (ox, oy) = ((size as f32 - iw * s) / 2.0, (size as f32 - ih * s) / 2.0);
    let mut mask = Mask::new(size as u32, size as u32)?;
    let half = size as f32 / 2.0;
    mask.fill_path(&PathBuilder::from_circle(half, half, half)?, FillRule::Winding, true, Transform::identity());
    let p = PixmapPaint { quality: FilterQuality::Bicubic, ..PixmapPaint::default() };
    out.draw_pixmap(0, 0, img.as_ref(), &p, Transform::from_row(s, 0.0, 0.0, s, ox, oy), Some(&mask));
    Some(out)
}
