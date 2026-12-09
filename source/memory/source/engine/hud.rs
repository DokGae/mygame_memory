//! Cached read-only HUD traversal. Values are accepted only after object handle,
//! vtable, visibility and owner checks. It never invokes a game function.
use crate::memory::{Reader, Result, Sparse, i32_at, u32_at, u64_at};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};
const HUD: u64 = 0xe880f48;
const USER: u64 = 0xe887470;
const SKILL: u64 = 0xe902f00;
const DEATH: u64 = 0xe945e80;
#[derive(Clone)]
struct Widget {
    entry: u64,
    actor: u64,
    serial: i32,
    vtable: u64,
}
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct Hud {
    pub owner_handle: Vec<u8>,
    pub observed_at: f64,
    pub preset: Option<u8>,
    pub shield: Option<i64>,
    pub toggles: BTreeMap<u32, bool>,
    pub levels: Option<BTreeMap<u32, u8>>,
    #[serde(default)]
    pub resurrection_window_visible: Option<bool>,
}
pub struct Cache {
    widgets: Vec<Widget>,
    owner: Vec<u8>,
    next_scan: f64,
}
impl Default for Cache {
    fn default() -> Self {
        Self {
            widgets: vec![],
            owner: vec![],
            next_scan: 0.,
        }
    }
}
fn visible(r: &impl Reader, address: u64) -> Result<bool> {
    Ok(matches!(r.read(address + 0xe4, 1)?[0], 0 | 3 | 4))
}
fn valid(r: &impl Reader, w: &Widget) -> Result<bool> {
    let row = r.read(w.entry, 24)?;
    Ok(u64_at(&row, 0)? == w.actor
        && i32_at(&row, 16)? == w.serial
        && u32_at(&row, 8)? & 0x70200000 == 0
        && r.pointer(w.actor)? == r.address(w.vtable))
}
fn text(r: &impl Reader, widget: u64, max: i32) -> Result<String> {
    let data = r.pointer(widget + 0x1b0)?;
    let h = r.read(data + 0x10, 16)?;
    let address = u64_at(&h, 0)?;
    let len = i32_at(&h, 8)?;
    let cap = i32_at(&h, 12)?;
    if len < 2 || cap < len || cap > max {
        return Err("invalid HUD text".into());
    }
    let raw = r.read(address, len as usize * 2)?;
    let words: Vec<_> = raw
        .chunks_exact(2)
        .map(|b| u16::from_le_bytes([b[0], b[1]]))
        .collect();
    if words.last() != Some(&0) || h != r.read(data + 0x10, 16)? {
        return Err("HUD text changed".into());
    }
    String::from_utf16(&words[..words.len() - 1]).map_err(|_| "invalid HUD UTF16".into())
}
impl Cache {
    fn scan(&mut self, r: &impl Reader) -> Result<()> {
        let chunks = u64_at(&r.at(0xfbea850, 8)?, 0)?;
        let count = i32_at(&r.at(0xfbea864, 4)?, 0)?;
        if !(1..=2000000).contains(&count) {
            return Err("invalid object count".into());
        }
        let mut out = vec![];
        for first in (0..count as usize).step_by(65536) {
            let chunk = r.pointer(chunks + (first as u64 >> 16) * 8)?;
            let rows = r.read(chunk, (count as usize - first).min(65536) * 24)?;
            for (i, row) in rows.chunks_exact(24).enumerate() {
                let actor = u64_at(row, 0)?;
                let serial = i32_at(row, 16)?;
                if actor == 0 || serial <= 0 || u32_at(row, 8)? & 0x70200000 != 0 {
                    continue;
                }
                if let Ok(vtable) = r.pointer(actor) {
                    let vtable = [HUD, USER, SKILL, DEATH]
                        .into_iter()
                        .filter(|old| *old != DEATH || r.resurrection_ui_supported())
                        .find(|old| r.address(*old) == vtable);
                    if let Some(vtable) = vtable {
                        if vtable == DEATH && u32_at(&r.read(actor + 8, 4)?, 0)? & 0x10 != 0 {
                            continue;
                        }
                        out.push(Widget {
                            entry: chunk + i as u64 * 24,
                            actor,
                            serial,
                            vtable,
                        });
                    }
                }
            }
        }
        self.widgets = out;
        Ok(())
    }
    pub fn sample(&mut self, r: &impl Reader, owner: &[u8], context: u64) -> Result<Hud> {
        let now = r.now();
        if self.owner != owner {
            self.owner = owner.to_vec();
            self.widgets.clear();
            self.next_scan = 0.;
        }
        if now >= self.next_scan {
            self.scan(r)?;
            self.next_scan = r.now() + 5.;
        }
        let mut presets = BTreeSet::new();
        let mut shields = BTreeSet::new();
        let mut death_visible = r.resurrection_ui_supported().then_some(false);
        let mut toggles: BTreeMap<u32, BTreeSet<bool>> = BTreeMap::new();
        for item in &self.widgets {
            // Branches isolate stale widgets.
            if !valid(r, item).unwrap_or(false) {
                if item.vtable == DEATH {
                    death_visible = None;
                }
                continue;
            }
            if !visible(r, item.actor).unwrap_or(false) {
                if item.vtable == DEATH
                    && !matches!(
                        r.read(item.actor + 0xe4, 1)
                            .ok()
                            .and_then(|v| v.first().copied()),
                        Some(1 | 2)
                    )
                {
                    death_visible = None;
                }
                continue;
            }
            match item.vtable {
                DEATH => {
                    death_visible = Some(true);
                }
                HUD => {
                    if let Ok(widget) = r.pointer(item.actor + 0x410)
                        && let Ok(label) = text(r, widget, 16)
                        && label.len() == 1
                        && let Ok(n) = label.parse::<u8>()
                        && (1..=5).contains(&n)
                    {
                        presets.insert(n);
                    }
                }
                USER => {
                    let get = || -> Result<i64> {
                        let raw = r.read(item.actor + 0x658, 48)?;
                        let label = u64_at(&raw, 0)?;
                        let bar = u64_at(&raw, 40)?;
                        if label == 0 || bar == 0 {
                            return Err("shield widgets missing".into());
                        }
                        let a = r.read(label + 0xe4, 1)?[0];
                        let b = r.read(bar + 0xe4, 1)?[0];
                        if matches!(a, 1 | 2) && matches!(b, 1 | 2) {
                            return Ok(0);
                        }
                        if !matches!(a, 0 | 3 | 4) || !matches!(b, 0 | 3 | 4) {
                            return Err("shield visibility unknown".into());
                        }
                        let value = text(r, label, 128)?;
                        let content = value
                            .strip_prefix("(+")
                            .and_then(|s| s.strip_suffix(')'))
                            .ok_or("invalid shield label")?;
                        let digits = content.replace(',', "");
                        if digits.is_empty() || !digits.bytes().all(|c| c.is_ascii_digit()) {
                            return Err("invalid shield amount".into());
                        }
                        let amount = digits.parse::<i64>().map_err(|_| "shield overflow")?;
                        if r.read(label + 0xe4, 1)?[0] != a || r.read(bar + 0xe4, 1)?[0] != b {
                            return Err("shield visibility changed".into());
                        }
                        Ok(amount)
                    };
                    if let Ok(n) = get() {
                        shields.insert(n);
                    }
                }
                SKILL => {
                    let get = || -> Result<(u32, bool)> {
                        let identity = r.read(item.actor + 0x430, 4)?;
                        let code = u32_at(&identity, 0)?;
                        let active = r.read(item.actor + 0x8fb, 1)?[0];
                        if active > 1 || identity != r.read(item.actor + 0x430, 4)? {
                            return Err("toggle changed".into());
                        }
                        Ok((code, active != 0))
                    };
                    if let Ok((code, value)) = get()
                        && [17410000, 18190000].contains(&code)
                    {
                        toggles.entry(code).or_default().insert(value);
                    }
                }
                _ => {}
            }
        }
        let levels = || -> Result<BTreeMap<u32, u8>> {
            let map = Sparse::read(r, context + 0xe48, 0x30, 32, 128)?;
            let mut out = BTreeMap::new();
            for row in map.active() {
                let code = u32_at(row, 0)?;
                let value = u64_at(row, 8)?;
                if value == 0 {
                    continue;
                }
                let raw = r.read(value, 5)?;
                if u32_at(&raw, 0)? == code && (1..=100).contains(&raw[4]) {
                    out.insert(code, raw[4]);
                }
            }
            map.validate(r)?;
            Ok(out)
        };
        Ok(Hud {
            owner_handle: owner.to_vec(),
            observed_at: r.now(),
            preset: if presets.len() == 1 {
                presets.first().copied()
            } else {
                None
            },
            shield: if shields.len() == 1 {
                shields.first().copied()
            } else {
                None
            },
            toggles: toggles
                .into_iter()
                .filter_map(|(k, v)| {
                    if v.len() == 1 {
                        Some((k, *v.first()?))
                    } else {
                        None
                    }
                })
                .collect(),
            levels: levels().ok(),
            resurrection_window_visible: death_visible,
        })
    }
}
