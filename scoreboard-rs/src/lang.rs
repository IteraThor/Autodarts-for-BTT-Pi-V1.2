//! Screen language. Every text on screen passes through tr(); English is the source. Port of sb/lang.py
//! (the German table itself is generated from it: tools/gen_lang.py -> lang_de.rs).
use crate::lang_de;
use regex::{Captures, Regex};
use std::collections::HashMap;
use std::sync::{Mutex, OnceLock, RwLock};

pub const LANGUAGES: [(&str, &str); 2] = [("en", "English"), ("de", "Deutsch")];

static CURRENT: RwLock<&'static str> = RwLock::new("en");

pub fn set_language(code: &str) {
    let c = LANGUAGES.iter().find(|l| l.0 == code).map(|l| l.0).unwrap_or("en");
    *CURRENT.write().unwrap() = c;
}

pub fn current() -> &'static str {
    *CURRENT.read().unwrap()
}

fn table() -> &'static HashMap<&'static str, &'static str> {
    static T: OnceLock<HashMap<&str, &str>> = OnceLock::new();
    T.get_or_init(|| lang_de::DE.iter().copied().collect())
}

type Rep = Box<dyn Fn(&Captures) -> String + Send + Sync>;

fn patterns() -> &'static Vec<(Regex, Rep)> {
    static P: OnceLock<Vec<(Regex, Rep)>> = OnceLock::new();
    P.get_or_init(|| {
        let days: HashMap<&str, &str> = lang_de::DAYS.iter().copied().collect();
        let months: HashMap<&str, &str> = lang_de::MONTHS.iter().copied().collect();
        let cap = |w: &str| {
            let mut c = w.chars();
            c.next().map(|f| f.to_uppercase().collect::<String>() + c.as_str()).unwrap_or_default()
        };
        let mut v: Vec<(&str, Rep)> = vec![
            (r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), (\d+) (\w+)", Box::new(move |m: &Captures| {
                let n: i64 = m[2].parse().unwrap_or(0);
                format!("{}, {}. {}", days.get(&m[1]).copied().unwrap_or(&m[1]), n,
                        months.get(&m[3]).copied().unwrap_or(&m[3]))
            })),
            (r"First to (\d+) (leg|set)s?", Box::new(|m: &Captures| {
                let one = &m[1] == "1";
                if &m[2] == "leg" { format!("First to {} {}", &m[1], if one { "Leg" } else { "Legs" }) }
                else { format!("First to {} {}", &m[1], if one { "Set" } else { "Sets" }) }
            })),
            (r"(\d+) (leg|set)s?", Box::new(move |m: &Captures| {
                format!("{} {}{}", &m[1], cap(&m[2]), if &m[1] == "1" { "" } else { "s" })
            })),
            (r"(Legs|Sets|Leg|Set|Round) (\d+)", Box::new(|m: &Captures| {
                format!("{} {}", if &m[1] == "Round" { "Runde" } else { &m[1] }, &m[2])
            })),
            (r"(Straight|Double|Master) (in|out)", Box::new(move |m: &Captures| format!("{} {}", &m[1], cap(&m[2])))),
        ];
        // plain replacements: (pattern, template with $1, $2)
        let plain: &[(&str, &str)] = &[
            (r"(\d+) rounds", "$1 Runden"),
            (r"Bull (\S+)", "Bull $1"),
            (r"Bot (\d+)", "Bot $1"),
            (r"Bot Level (\d+)", "Bot Level $1"),
            (r"average (\d+)", "Schnitt $1"),
            (r"Player (\d+)", "Spieler $1"),
            (r"Version (\S+) needs a newer SD card image\.?", "Version $1 braucht ein neueres SD-Karten-Image."),
            (r"Updated to (\S+)\.", "Auf $1 aktualisiert."),
            (r"Update to (\S+) did not work: back on (\S+)\.", "Update auf $1 hat nicht geklappt: zurück auf $2."),
            (r"Update to (\S+) did not work\.", "Update auf $1 hat nicht geklappt."),
            (r"Reason: the scoreboard did not start\.", "Grund: das Scoreboard ist nicht gestartet."),
            (r"Reason: the setup portal did not start\.", "Grund: die Einrichtungsseite ist nicht gestartet."),
            (r"Reason: (.*)", "Grund: $1"),
            (r"The update server answered with error (\d+)\.", "Der Update-Server meldet Fehler $1."),
            (r"Could not check \((.*)\)\.?", "Konnte nicht prüfen ($1)."),
            (r"Connected to (.+)", "Verbunden mit $1"),
            (r"Could not connect to (.+)", "Keine Verbindung zu $1"),
            (r"Forgot (.+)", "$1 vergessen"),
            (r"Failed: (.+)", "Fehlgeschlagen: $1"),
            (r"Correction failed: (.+)", "Korrektur fehlgeschlagen: $1"),
            (r"Could not start: (.+)", "Start fehlgeschlagen: $1"),
            (r"Could not start the updater: (.+)", "Update konnte nicht starten: $1"),
            (r"Could not end the match: (.+)", "Match konnte nicht beendet werden: $1"),
            (r"Sign-in failed \((.+)\)", "Anmeldung fehlgeschlagen ($1)"),
            (r"(.+) failed: (.+)", "$1 fehlgeschlagen: $2"),
        ];
        for (p, t) in plain {
            let t = t.to_string();
            v.push((p, Box::new(move |m: &Captures| {
                let mut out = String::new();
                m.expand(&t.replace("$1", "${1}").replace("$2", "${2}"), &mut out);
                out
            })));
        }
        v.into_iter().map(|(p, r)| (Regex::new(&format!("^(?:{p})$")).unwrap(), r)).collect()
    })
}

fn translate(s: &str) -> String {
    if let Some(t) = table().get(s) {
        return t.to_string();
    }
    if s.contains("  ·  ") {
        return s.split("  ·  ").map(translate).collect::<Vec<_>>().join("  ·  ");
    }
    for (rx, rep) in patterns() {
        if let Some(m) = rx.captures(s) {
            return rep(&m);
        }
    }
    s.to_string()
}

/// The text in the current language.
pub fn tr(s: &str) -> String {
    if current() == "en" || s.is_empty() {
        return s.to_string();
    }
    static CACHE: OnceLock<Mutex<HashMap<String, String>>> = OnceLock::new();
    let cache = CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(t) = cache.lock().unwrap().get(s) {
        return t.clone();
    }
    let out = translate(s);
    let mut c = cache.lock().unwrap();
    if c.len() < 2000 {
        c.insert(s.to_string(), out.clone());
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn german() {
        set_language("de");
        assert_eq!(tr("New match"), "Neues Match");
        assert_eq!(tr("501  ·  Double out  ·  First to 3 legs"), "501  ·  Double Out  ·  First to 3 Legs");
        assert_eq!(tr("Round 4"), "Runde 4");
        assert_eq!(tr("Undo failed: Timeout"), "Undo fehlgeschlagen: Timeout");
        set_language("en");
    }
}
