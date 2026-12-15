//! Checkout suggestions for X01 double-out, e.g. 121 -> T20 T11 D14 (fewest darts first).
//! Port of sb/checkout.py: same order of preference, so the same routes.
use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

type Dart = (String, i32);

fn doubles() -> &'static Vec<Dart> {
    static D: OnceLock<Vec<Dart>> = OnceLock::new();
    D.get_or_init(|| {
        let order = [20, 16, 18, 12, 10, 8, 19, 17, 14, 15, 13, 11, 9, 6, 4, 7, 5, 3, 2, 1];
        let mut v: Vec<Dart> = order.iter().map(|n| (format!("D{n}"), 2 * n)).collect();
        v.push(("Bull".into(), 50));
        v
    })
}

fn setup() -> &'static Vec<Dart> {
    static S: OnceLock<Vec<Dart>> = OnceLock::new();
    S.get_or_init(|| {
        let mut v: Vec<Dart> = (10..=20).rev().map(|n| (format!("T{n}"), 3 * n)).collect();
        v.extend((1..=20).rev().map(|n| (n.to_string(), n)));
        v.push(("25".into(), 25));
        v.push(("Bull".into(), 50));
        v.extend((1..=9).rev().map(|n| (format!("T{n}"), 3 * n)));
        v.extend((1..=20).rev().map(|n| (format!("D{n}"), 2 * n)));
        v
    })
}

/// The preferred way to finish `score` on a double with at most `darts_left` darts.
pub fn checkout(score: i32, darts_left: i32) -> Option<Vec<String>> {
    static CACHE: OnceLock<Mutex<HashMap<(i32, i32), Option<Vec<String>>>>> = OnceLock::new();
    let cache = CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(r) = cache.lock().unwrap().get(&(score, darts_left)) {
        return r.clone();
    }
    let r = compute(score, darts_left);
    cache.lock().unwrap().insert((score, darts_left), r.clone());
    r
}

fn compute(score: i32, darts_left: i32) -> Option<Vec<String>> {
    if !(2..=170).contains(&score) || darts_left < 1 {
        return None;
    }
    let (dbl, set) = (doubles(), setup());
    let mut best: Option<(usize, Vec<String>)> = None;
    fn consider(best: &mut Option<(usize, Vec<String>)>, cost: usize, route: Vec<String>) {
        if best.as_ref().is_none_or(|b| cost < b.0) {
            *best = Some((cost, route));
        }
    }
    for (dr, (dl, dp)) in dbl.iter().enumerate() {
        if *dp == score {
            consider(&mut best, dr, vec![dl.clone()]);
        }
    }
    if best.is_none() && darts_left >= 2 {
        for (sr, (sl, sp)) in set.iter().enumerate() {
            for (dr, (dl, dp)) in dbl.iter().enumerate() {
                if sp + dp == score {
                    consider(&mut best, 100 + sr + dr, vec![sl.clone(), dl.clone()]);
                }
            }
        }
    }
    if best.is_none() && darts_left >= 3 {
        for (ar, (al, ap)) in set.iter().enumerate() {
            for (br, (bl, bp)) in set.iter().enumerate() {
                let rest = score - ap - bp;
                for (dr, (dl, dp)) in dbl.iter().enumerate() {
                    if *dp == rest {
                        consider(&mut best, 200 + ar + br + dr, vec![al.clone(), bl.clone(), dl.clone()]);
                    }
                }
            }
        }
    }
    best.map(|b| b.1)
}

#[cfg(test)]
mod tests {
    use super::checkout;
    #[test]
    fn routes() {
        assert_eq!(checkout(170, 3).unwrap(), ["T20", "T20", "Bull"]);
        assert_eq!(checkout(40, 3).unwrap(), ["D20"]);
        assert_eq!(checkout(121, 3).unwrap().len(), 3);
        assert!(checkout(169, 3).is_none());
        assert!(checkout(1, 3).is_none());
    }
}
