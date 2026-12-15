//! Autodarts scoreboard for the 7" BTT touchscreen (1024 x 600), drawn straight to the screen: no
//! desktop, no browser. Rust version of scoreboard/scoreboard.py (same screens, same files).
//!
//!   scoreboard                 live (signs in to Autodarts on first start)
//!   scoreboard --demo          a simulated match, no Autodarts needed
//!   scoreboard --match <link>  follow one match
//!   scoreboard --snapshot out.png --after 3   save the picture and quit (works on a PC)
//!   testing on a PC: --view setup|rules|settings|energy|software|wifi|keyboard, --tap x,y,seconds,
//!   --lang de, --look jade|amethyst|sapphire[:light]
mod app;
mod boot;
mod checkout;
mod demo;
mod fb;
mod gfx;
mod lang;
mod lang_de;
mod model;
mod net;
mod segments;
mod system;
mod theme;
mod ui;
mod wifi;

use std::path::PathBuf;

fn font_dir() -> PathBuf {
    if let Some(d) = std::env::var_os("SCOREBOARD_FONTS") {
        return PathBuf::from(d);
    }
    let exe = program_dir();
    for d in [exe.join("../scoreboard/fonts"), exe.join("fonts"), PathBuf::from("../scoreboard/fonts"), PathBuf::from("fonts")] {
        if d.join("Inter-Medium.otf").exists() {
            return d;
        }
    }
    PathBuf::from("fonts")
}

/// The folder this program is in. At boot (init.sh) /proc is not there yet, so current_exe() fails:
/// then the path it was started with (run.sh gives the full one), else where the updater installs it.
pub fn program_dir() -> PathBuf {
    let exe = std::env::current_exe().ok()
        .or_else(|| std::env::args_os().next().map(PathBuf::from).filter(|p| p.is_absolute()))
        .unwrap_or_else(|| PathBuf::from("/opt/autodarts-btt/current/scoreboard-rs/scoreboard"));
    exe.parent().map(|d| d.to_path_buf()).unwrap_or_default()
}

fn main() {
    boot::hand_over();
    let mut args = app::Args { after: 3.0, ..Default::default() };
    let mut it = std::env::args().skip(1);
    while let Some(a) = it.next() {
        match a.as_str() {
            "--demo" => args.demo = true,
            "--log" => args.log = true,
            "--offline" => args.offline = true,
            "--snapshot" => args.snapshot = it.next(),
            "--after" => args.after = it.next().and_then(|v| v.parse().ok()).unwrap_or(3.0),
            "--match" => args.follow = it.next(),
            "--view" => args.view = it.next(),
            "--lang" => args.lang = it.next(),
            "--look" => args.look = it.next(),
            "--tap" => {
                let v: Vec<f64> = it.next().unwrap_or_default().split(',').filter_map(|x| x.trim().parse().ok()).collect();
                if v.len() == 3 {
                    args.taps.push((v[0] as i32, v[1] as i32, v[2]));
                }
            }
            "--window" => {}
            other => {
                eprintln!("unknown option {other}");
                std::process::exit(2);
            }
        }
    }
    gfx::set_font_dir(font_dir());
    let mut a = app::App::new(args);
    a.run();
    boot::release_held();
}
