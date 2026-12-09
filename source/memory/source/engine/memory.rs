use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const MAX_READ: usize = 4 * 1024 * 1024;
pub type Result<T> = std::result::Result<T, String>;
pub trait Reader {
    fn read(&self, address: u64, size: usize) -> Result<Vec<u8>>;
    fn base(&self) -> u64;
    fn counter(&self) -> Result<i64>;
    fn now(&self) -> f64;
    fn mouse_controller_vtable(&self) -> Option<u64> {
        None
    }
    fn resurrection_ui_supported(&self) -> bool {
        false
    }
    fn charge_map_offset(&self) -> Result<u64> {
        Ok(0xc20)
    }
    fn rva(&self, old: u64) -> u64 {
        old
    }
    fn address(&self, old: u64) -> u64 {
        self.base() + self.rva(old)
    }
    fn at(&self, rva: u64, size: usize) -> Result<Vec<u8>> {
        self.read(
            self.base()
                .checked_add(self.rva(rva))
                .ok_or("address overflow")?,
            size,
        )
    }
    fn pointer(&self, address: u64) -> Result<u64> {
        u64_at(&self.read(address, 8)?, 0)
    }
}
pub fn u32_at(b: &[u8], at: usize) -> Result<u32> {
    Ok(u32::from_le_bytes(
        b.get(at..at + 4)
            .ok_or("short u32")?
            .try_into()
            .map_err(|_| "u32")?,
    ))
}
pub fn i32_at(b: &[u8], at: usize) -> Result<i32> {
    Ok(u32_at(b, at)? as i32)
}
pub fn u64_at(b: &[u8], at: usize) -> Result<u64> {
    Ok(u64::from_le_bytes(
        b.get(at..at + 8)
            .ok_or("short u64")?
            .try_into()
            .map_err(|_| "u64")?,
    ))
}
pub fn i64_at(b: &[u8], at: usize) -> Result<i64> {
    Ok(u64_at(b, at)? as i64)
}
pub fn f64_at(b: &[u8], at: usize) -> Result<f64> {
    Ok(f64::from_bits(u64_at(b, at)?))
}

pub struct Sparse {
    pub address: u64,
    pub header: Vec<u8>,
    pub flags: u64,
    pub bits: Vec<u8>,
    pub rows: Vec<u8>,
    pub size: usize,
    pub stride: usize,
}
impl Sparse {
    pub fn read(
        r: &impl Reader,
        address: u64,
        header_size: usize,
        stride: usize,
        max: usize,
    ) -> Result<Self> {
        let h = r.read(address, header_size)?;
        let entries = u64_at(&h, 0)?;
        let size = i32_at(&h, 8)?;
        let cap = i32_at(&h, 12)?;
        let flags = u64_at(&h, 32)?;
        if size < 0
            || size > cap
            || cap as usize > max
            || (size > 0 && entries == 0)
            || (size > 128 && flags == 0)
        {
            return Err("invalid sparse map".into());
        }
        let size = size as usize;
        let bits = if flags != 0 && size > 0 {
            r.read(flags, size.div_ceil(32) * 4)?
        } else {
            h[16..32].to_vec()
        };
        let rows = if size > 0 {
            r.read(
                entries,
                size.checked_mul(stride).ok_or("map size overflow")?,
            )?
        } else {
            vec![]
        };
        Ok(Self {
            address,
            header: h,
            flags,
            bits,
            rows,
            size,
            stride,
        })
    }
    pub fn active(&self) -> impl Iterator<Item = &[u8]> {
        (0..self.size)
            .filter(|i| self.bits[i / 8] & (1 << (i % 8)) != 0)
            .map(|i| &self.rows[i * self.stride..(i + 1) * self.stride])
    }
    pub fn validate(&self, r: &impl Reader) -> Result<()> {
        if self.header != r.read(self.address, self.header.len())?
            || (self.flags != 0
                && self.size > 0
                && self.bits != r.read(self.flags, self.bits.len())?)
        {
            return Err("map changed during read".into());
        }
        Ok(())
    }
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Effect {
    pub instance_id: u32,
    pub code: u32,
    /// Applied effect level, distinct from the owner's learned skill level.
    #[serde(default)]
    pub level: Option<u8>,
    pub duration_ms: i64,
    pub expires_at: Option<f64>,
    pub started_at: Option<f64>,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Cooldown {
    pub total_ms: f64,
    pub remaining_ms: f64,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct Charge {
    pub charges: u8,
    pub total_ms: f64,
    pub remaining_ms: f64,
}
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct Actor {
    pub handle: Vec<u8>,
    pub id: Option<u32>,
    pub name: Option<String>,
    pub hp: Option<(i64, i64)>,
    pub position: Option<[f64; 3]>,
    /// World rotation xyzw, read with position from the actor's component.
    pub rotation: Option<[f64; 4]>,
    pub effects: Option<BTreeMap<u32, Effect>>,
    pub mob_code: Option<u32>,
    #[serde(default)]
    pub npc_grade: Option<u8>,
    #[serde(default)]
    pub target_kind: Option<u8>,
    #[serde(default)]
    pub job_code: Option<u8>,
    #[serde(default)]
    pub job_name: Option<String>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct World {
    pub observed_at: f64,
    pub owner: Actor,
    pub target: Option<Actor>,
    #[serde(default)]
    pub selected_target_id: Option<u32>,
    pub cooldowns: Option<BTreeMap<u32, Cooldown>>,
    pub charges: Option<BTreeMap<u32, Charge>>,
    pub item_ends: Option<BTreeMap<u32, f64>>,
    pub slots: Option<BTreeMap<u8, [u32; 4]>>,
    pub items: Option<BTreeMap<u8, u32>>,
    pub darkstrike: Option<bool>,
    #[serde(default)]
    pub mouse_mode: Option<bool>,
    pub hud: Option<crate::hud::Hud>,
}

/// A one-microsecond tolerance absorbs JSON float round trips only. Large
/// clock reversals and stale observations still invalidate the entire sample.
pub(crate) fn fresh(observed: f64, now: f64, max_age: f64) -> bool {
    observed.is_finite()
        && now.is_finite()
        && now + 0.000001 >= observed
        && now - observed <= max_age
}
pub fn game_clock(r: &impl Reader) -> Result<(i64, f64)> {
    let mode = r.at(0x102b7440, 1)?;
    let state = r.at(0x10062970, 0x88)?;
    let offset = i64_at(&state, 0)?;
    let last = i64_at(&state, 0x80)?;
    let raw = r.at(0x10158778, 8)?;
    let scale = f64_at(&raw, 0)?;
    if offset == 0 || !scale.is_finite() || scale <= 0. || scale > 1. {
        return Err("game clock not initialized".into());
    }
    let mut ticks = (((r.counter()? as f64 * scale + 16777216.) * 1e7 + 0.5).floor() as i64)
        .checked_add(offset)
        .ok_or("clock overflow")?;
    let observed = r.now();
    if mode[0] != 0 {
        ticks = ticks.max(last)
    }
    if r.at(0x10062970, 8)? != state[..8]
        || r.at(0x102b7440, 1)? != mode
        || r.at(0x10158778, 8)? != raw
        || !(631355968000000000..=721355968000000000).contains(&ticks)
    {
        return Err("game clock changed or invalid".into());
    }
    Ok((ticks, observed))
}
pub fn effects(r: &impl Reader, actor: u64) -> Result<BTreeMap<u32, Effect>> {
    let map = Sparse::read(r, actor + 0x2928, 0x50, 64, 2048)?;
    let mut out = BTreeMap::new();
    let mut clock = None;
    for row in map.active() {
        let key = u32_at(row, 32)?;
        let value = u64_at(row, 40)?;
        if key == 0 || value == 0 {
            return Err("invalid effect".into());
        }
        let raw = r.read(value + 0x20, 0x51)?;
        let instance = u32_at(&raw, 0)?;
        let code = u32_at(&raw, 8)?;
        let duration = i64_at(&raw, 16)?;
        let expiry = i64_at(&raw, 24)?;
        if instance != key || code == 0 || duration < -1 || out.contains_key(&key) {
            return Err("inconsistent effect".into());
        }
        let end = if duration > 0 {
            let absolute = (expiry as i128 - 621355968000000000i128) as f64 / 1e7;
            if !(1e9..=1e10).contains(&absolute) {
                return Err("invalid expiry".into());
            }
            if clock.is_none() {
                clock = Some(game_clock(r)?)
            }
            let (ticks, observed) = clock.ok_or("clock unavailable")?;
            Some(observed + (expiry as i128 - ticks as i128).max(0) as f64 / 1e7)
        } else {
            None
        };
        out.insert(
            key,
            Effect {
                instance_id: key,
                code,
                level: (raw[0x50] > 0).then_some(raw[0x50]),
                duration_ms: duration,
                expires_at: end,
                started_at: end.map(|e| e - duration as f64 / 1000.),
            },
        );
    }
    map.validate(r)?;
    Ok(out)
}
pub fn hp(r: &impl Reader, actor: u64) -> Result<(i64, i64)> {
    let resource = r.pointer(actor + 0x2738)?;
    if resource == 0 {
        return Err("resource missing".into());
    }
    let address = resource + 0xb0;
    let h = r.read(address, 0x54)?;
    let entries = u64_at(&h, 8)?;
    let size = i32_at(&h, 16)?;
    let free = i32_at(&h, 0x3c)?;
    let buckets = i32_at(&h, 0x50)?;
    if entries == 0
        || free < 0
        || free >= size
        || size > 256
        || buckets <= 0
        || buckets > 256
        || (buckets & (buckets - 1)) != 0
    {
        return Err("invalid HP map".into());
    }
    let bucket_pointer = u64_at(&h, 0x48)?;
    let table = r.read(
        if bucket_pointer == 0 {
            address + 0x40
        } else {
            bucket_pointer
        },
        buckets as usize * 4,
    )?;
    let rows = r.read(entries, size as usize * 24)?;
    let lookup = |key: u8| -> Result<i64> {
        let mut index = i32_at(&table, (key as usize & (buckets as usize - 1)) * 4)?;
        for _ in 0..size {
            if index < 0 || index >= size {
                break;
            }
            let row = &rows[index as usize * 24..index as usize * 24 + 24];
            if row[0] == key {
                return i64_at(row, 8);
            }
            index = i32_at(row, 16)?;
        }
        Err("HP value missing".into())
    };
    let current = lookup(1)?;
    let maximum = lookup(9)?;
    if current < 0
        || maximum <= 0
        || current > maximum
        || maximum > 1_000_000_000_000
        || h != r.read(address, 0x54)?
        || resource != r.pointer(actor + 0x2738)?
    {
        return Err("HP changed or invalid".into());
    }
    Ok((current, maximum))
}
pub fn cooldowns(r: &impl Reader, context: u64) -> Result<BTreeMap<u32, Cooldown>> {
    let system = r.pointer(context + 0xa8)?;
    let map = Sparse::read(r, system + 0x1b8, 0x38, 40, 4096)?;
    let mut out = BTreeMap::new();
    for row in map.active() {
        let code = u32_at(row, 0)?;
        let total = i64_at(row, 8)?;
        let remaining = i64_at(row, 16)?;
        if code == 0
            || remaining < 0
            || remaining > total
            || total > u32::MAX as i64 * 10000
            || out.contains_key(&code)
        {
            return Err("invalid cooldown".into());
        }
        out.insert(
            code,
            Cooldown {
                total_ms: total as f64 / 10000.,
                remaining_ms: remaining as f64 / 10000.,
            },
        );
    }
    map.validate(r)?;
    if system != r.pointer(context + 0xa8)? {
        return Err("skill system changed".into());
    }
    Ok(out)
}
pub fn charges(r: &impl Reader, context: u64) -> Result<BTreeMap<u32, Charge>> {
    let system = r.pointer(context + 0xa8)?;
    let map = Sparse::read(r, system + r.charge_map_offset()?, 0x50, 56, 4096)?;
    let mut out = BTreeMap::new();
    for row in map.active() {
        let code = u32_at(row, 0)?;
        let total = i64_at(row, 16)?;
        let remaining = i64_at(row, 24)?;
        if code == 0
            || remaining < 0
            || remaining > total
            || total > u32::MAX as i64 * 10000
            || out.contains_key(&code)
        {
            return Err("invalid charge".into());
        }
        out.insert(
            code,
            Charge {
                charges: row[8],
                total_ms: total as f64 / 10000.,
                remaining_ms: remaining as f64 / 10000.,
            },
        );
    }
    map.validate(r)?;
    if system != r.pointer(context + 0xa8)? {
        return Err("skill system changed".into());
    }
    Ok(out)
}
fn name(r: &impl Reader, actor: u64) -> Result<String> {
    let identity = r.pointer(actor + 0x2728)?;
    let record = r.pointer(identity)?;
    let h = r.read(record + 0x28, 16)?;
    let data = u64_at(&h, 0)?;
    let len = i32_at(&h, 8)?;
    let cap = i32_at(&h, 12)?;
    if !(2..=128).contains(&len) || cap < len || cap > 128 {
        return Err("invalid name".into());
    }
    let bytes = r.read(data, len as usize * 2)?;
    let words: Vec<u16> = bytes
        .chunks_exact(2)
        .map(|b| u16::from_le_bytes([b[0], b[1]]))
        .collect();
    if words.last() != Some(&0) {
        return Err("name not terminated".into());
    }
    let text = String::from_utf16(&words[..words.len() - 1]).map_err(|_| "invalid UTF16")?;
    if text.chars().any(char::is_control)
        || h != r.read(record + 0x28, 16)?
        || record != r.pointer(identity)?
        || identity != r.pointer(actor + 0x2728)?
    {
        return Err("name changed".into());
    }
    Ok(text)
}
fn geometry(r: &impl Reader, actor: u64) -> Result<([f64; 3], Option<[f64; 4]>)> {
    let component = r.pointer(actor + 0x1c0)?;
    let raw = r.read(component + 0x270, 56)?;
    let p = [f64_at(&raw, 32)?, f64_at(&raw, 40)?, f64_at(&raw, 48)?];
    if p.iter().any(|x| !x.is_finite()) {
        return Err("invalid position".into());
    }
    if component != r.pointer(actor + 0x1c0)? {
        return Err("geometry component changed".into());
    }
    let q = [
        f64_at(&raw, 0)?,
        f64_at(&raw, 8)?,
        f64_at(&raw, 16)?,
        f64_at(&raw, 24)?,
    ];
    Ok((
        p,
        Some(q).filter(|q| {
            q.iter().all(|v| v.is_finite())
                && (q.iter().map(|v| v * v).sum::<f64>() - 1.).abs() < 0.01
        }),
    ))
}
pub fn player_job(code: u8) -> Option<&'static str> {
    // Current game's ECharacterClass enum, not the packet's encoded job IDs.
    match code {
        2 => Some("검성"),
        3 => Some("수호성"),
        4 => Some("궁성"),
        5 => Some("살성"),
        6 => Some("정령성"),
        7 => Some("마도성"),
        8 => Some("치유성"),
        9 => Some("호법성"),
        12 => Some("권성"),
        _ => None,
    }
}
fn actor(r: &impl Reader, address: u64, handle: Vec<u8>, id: Option<u32>) -> Actor {
    let actor_name = name(r, address).ok();
    let npc_pointer = r.pointer(address + 0x2748).ok();
    let npc = (|| -> Result<(u32, u8)> {
        let expected = id.ok_or("owner")?;
        let descriptor = npc_pointer.filter(|p| *p != 0).ok_or("no NPC descriptor")?;
        let raw = r.read(descriptor, 0x1e)?;
        let code = u32_at(&raw, 4)?;
        if u32_at(&raw, 0)? != expected
            || code == 0
            || descriptor != r.pointer(address + 0x2748)?
            || raw != r.read(descriptor, 0x1e)?
        {
            return Err("NPC identity unavailable or changed".into());
        }
        Ok((code, raw[0x1d]))
    })()
    .ok();
    // HUD reads actor+0x2758, then ECharacterClass byte +0x27. Bind the
    // descriptor to this selected actor and reject replacement during sampling.
    let player = (|| -> Result<u8> {
        let expected = id.ok_or("owner identity unavailable")?;
        let descriptor = r.pointer(address + 0x2758)?;
        if descriptor == 0 || npc_pointer != Some(0) {
            return Err("not confirmed player".into());
        }
        let raw = r.read(descriptor, 0x28)?;
        if u32_at(&raw, 0)? != expected
            || descriptor != r.pointer(address + 0x2758)?
            || raw != r.read(descriptor, 0x28)?
        {
            return Err("player identity changed".into());
        }
        Ok(raw[0x27])
    })()
    .ok();
    // A missing/failed NPC read alone never establishes a PC.
    let target_kind = if let Some((_, grade)) = npc {
        match grade {
            1 | 2 => Some(2),
            // Grade 12 is the Abyss boss observed live (mob 2600099).
            3 | 12 => Some(3),
            _ => None,
        }
    } else if player.is_some() {
        Some(1)
    } else {
        None
    };
    let geometry = geometry(r, address).ok();
    Actor {
        handle,
        id,
        name: actor_name,
        hp: hp(r, address).ok(),
        position: geometry.map(|g| g.0),
        rotation: geometry.and_then(|g| g.1),
        effects: effects(r, address).ok(),
        mob_code: npc.map(|v| v.0),
        npc_grade: npc.map(|v| v.1),
        target_kind,
        job_code: player,
        job_name: player.and_then(player_job).map(str::to_string),
    }
}
pub fn darkstrike_remaining(effects: Option<&BTreeMap<u32, Effect>>, now: f64) -> Option<f64> {
    let mut remaining: f64 = 0.;
    for effect in effects?.values().filter(|e| e.code == 183300071) {
        let end = effect.expires_at.filter(|end| end.is_finite())?;
        remaining = remaining.max((end - now).max(0.));
    }
    Some(remaining)
}

type SlotMaps = (BTreeMap<u8, [u32; 4]>, BTreeMap<u8, u32>);
fn slots(r: &impl Reader, ctx: u64) -> Result<SlotMaps> {
    let skills = Sparse::read(r, ctx + 0x1238, 0x30, 56, 128)?;
    let items = Sparse::read(r, ctx + 0x1148, 0x30, 56, 128)?;
    let mut s = BTreeMap::new();
    let mut i = BTreeMap::new();
    for row in skills.active() {
        let v = [
            u32_at(row, 16)?,
            u32_at(row, 20)?,
            u32_at(row, 24)?,
            u32_at(row, 28)?,
        ];
        if s.insert(row[0], v).is_some() {
            return Err("duplicate skill slot".into());
        }
    }
    for row in items.active() {
        if (10..18).contains(&row[0]) && i.insert(row[0], u32_at(row, 24)?).is_some() {
            return Err("duplicate item slot".into());
        }
    }
    skills.validate(r)?;
    items.validate(r)?;
    if s.is_empty() {
        return Err("slots unavailable".into());
    }
    for slot in 10..18 {
        i.entry(slot).or_insert(0);
    }
    Ok((s, i))
}
const ITEM_CODES: [u32; 11] = [
    530116001, 530116010, 530116006, 530116008, 510116005, 510116010, 511490001, 510146002,
    530146001, 510116006, 510116011,
];
pub fn item_ends(r: &impl Reader, context: u64) -> Result<BTreeMap<u32, f64>> {
    let system = r.pointer(context + 0xa0)?;
    let map = Sparse::read(r, system + 0x110, 0x50, 32, 256)?;
    let (ticks, observed) = game_clock(r)?;
    let mut groups = BTreeMap::new();
    for row in map.active() {
        let key = row[0];
        let end = i64_at(row, 8)?;
        let total = i64_at(row, 16)?;
        if key == 0
            || !(0..=864000000000).contains(&total)
            || groups
                .insert(
                    key,
                    observed + (end as i128 - ticks as i128).max(0) as f64 / 1e7,
                )
                .is_some()
        {
            return Err("invalid item cooldown".into());
        }
    }
    let table = r.address(0x1026a600);
    let h = r.read(table + 0x60, 0x60)?;
    let data = u64_at(&h, 0)?;
    let count = i32_at(&h, 8)?;
    let entries = u64_at(&h, 16)?;
    let bucket_n = i32_at(&h, 0x58)?;
    let mut buckets = u64_at(&h, 0x50)?;
    if buckets == 0 {
        buckets = table + 0xa8
    }
    if !(1..=1000000).contains(&count)
        || !(1..=1000000).contains(&bucket_n)
        || (bucket_n & (bucket_n - 1)) != 0
    {
        return Err("invalid item metadata".into());
    }
    let mut out = BTreeMap::new();
    for code in ITEM_CODES {
        let mut index = i32_at(
            &r.read(buckets + 4 * (code as u64 & (bucket_n as u64 - 1)), 4)?,
            0,
        )?;
        let mut seen = std::collections::BTreeSet::new();
        while index != -1 {
            if index < 0 || index >= count || !seen.insert(index) || seen.len() > 1024 {
                return Err("invalid item chain".into());
            }
            let raw = r.read(entries + index as u64 * 16, 16)?;
            let key = u32_at(&raw, 0)?;
            let at = i32_at(&raw, 4)?;
            index = i32_at(&raw, 8)?;
            if key != code {
                continue;
            }
            if at < 0 || at >= count {
                return Err("invalid item index".into());
            }
            let metadata = r.pointer(data + at as u64 * 16)?;
            if metadata != 0 {
                let detail = r.pointer(metadata + 0xd8)?;
                let group = if detail == 0 {
                    0
                } else {
                    r.read(detail + 0x18, 1)?[0]
                };
                out.insert(code, *groups.get(&group).unwrap_or(&observed));
            }
            break;
        }
    }
    map.validate(r)?;
    if system != r.pointer(context + 0xa0)? || h != r.read(table + 0x60, 0x60)? {
        return Err("item system changed".into());
    }
    Ok(out)
}
fn mouse_mode(r: &impl Reader, own: u64) -> Result<bool> {
    let expected = r
        .mouse_controller_vtable()
        .ok_or("mouse mode layout unverified")?;
    let controller = r.pointer(own + 0x370)?;
    let header = r.read(controller, 0x20)?;
    let index = i32_at(&header, 12)?;
    let count = i32_at(&r.at(0xfbea864, 4)?, 0)?;
    if u64_at(&header, 0)? != expected
        || u32_at(&header, 8)? & 0x70200010 != 0
        || count <= 0
        || count > 2000000
        || index < 0
        || index >= count
    {
        return Err("invalid local mouse controller".into());
    }
    let chunks = u64_at(&r.at(0xfbea850, 8)?, 0)?;
    let chunk = r.pointer(chunks + (index as u64 >> 16) * 8)?;
    let entry = chunk + (index as u64 & 65535) * 24;
    let row = r.read(entry, 24)?;
    if u64_at(&row, 0)? != controller
        || i32_at(&row, 16)? <= 0
        || u32_at(&row, 8)? & 0x70200000 != 0
    {
        return Err("mouse controller retired".into());
    }
    let active = r.read(controller + 0x5f4, 1)?[0] & 1 != 0;
    if controller != r.pointer(own + 0x370)?
        || header != r.read(controller, 0x20)?
        || row != r.read(entry, 24)?
    {
        return Err("mouse controller changed".into());
    }
    Ok(active)
}
pub fn sample(r: &impl Reader) -> Result<World> {
    let chunks = u64_at(&r.at(0xfbea850, 8)?, 0)?;
    let count = i32_at(&r.at(0xfbea864, 4)?, 0)?;
    if !(1..=2000000).contains(&count) {
        return Err("object table unavailable".into());
    }
    let resolve = |h: &[u8]| -> Result<u64> {
        let index = i32_at(h, 0)?;
        let serial = i32_at(h, 4)?;
        if index < 0 || index >= count || serial <= 0 {
            return Err("invalid actor handle".into());
        }
        let chunk = r.pointer(chunks + (index as u64 >> 16) * 8)?;
        let row = r.read(chunk + (index as u64 & 65535) * 24, 24)?;
        let ptr = u64_at(&row, 0)?;
        if ptr == 0 || i32_at(&row, 16)? != serial || u32_at(&row, 8)? & 0x30200000 != 0 {
            return Err("actor not available".into());
        }
        Ok(ptr)
    };
    let root_handle = r.at(0x102b5b10, 8)?;
    let root = resolve(&root_handle)?;
    let ctx = r.pointer(root + 0x430)?;
    let manager = r.pointer(ctx + 0x88)?;
    let own_handle = r.read(manager + 0x48, 8)?;
    let own = resolve(&own_handle)?;
    let descriptor = r.read(ctx + 0xf38, 24)?;
    let target_id = u32_at(&descriptor, 8)?;
    let mut targets = BTreeMap::new();
    if target_id != 0 {
        let h = r.read(manager + 0x2d0, 12)?;
        let entries = u64_at(&h, 0)?;
        let n = i32_at(&h, 8)?;
        if entries != 0 && (1..=100000).contains(&n) {
            let rows = r.read(entries, n as usize * 40)?;
            for row in rows.chunks_exact(40) {
                if row[0] == descriptor[0]
                    && row[8..17] == descriptor[8..17]
                    && let Ok(a) = resolve(&row[24..32])
                    && a != own
                {
                    targets.insert(a, row[24..32].to_vec());
                }
            }
        }
    }
    let (target_address, target_handle) = if targets.len() == 1 {
        let (a, h) = targets.into_iter().next().ok_or("target missing")?;
        (Some(a), Some(h))
    } else {
        (None, None)
    };
    let owner = actor(r, own, own_handle.clone(), None);
    let cursor_mode = mouse_mode(r, own).ok();
    let mut target = target_address
        .zip(target_handle.clone())
        .map(|(a, h)| actor(r, a, h, Some(target_id)));
    let cd = cooldowns(r, ctx).ok();
    let ch = charges(r, ctx).ok();
    let ie = item_ends(r, ctx).ok();
    let (sl, it) = match slots(r, ctx) {
        Ok((s, i)) => (Some(s), Some(i)),
        Err(_) => (None, None),
    };
    if root_handle != r.at(0x102b5b10, 8)?
        || ctx != r.pointer(root + 0x430)?
        || manager != r.pointer(ctx + 0x88)?
        || own_handle != r.read(manager + 0x48, 8)?
        || resolve(&own_handle)? != own
    {
        return Err("character/world changed".into());
    }
    let selection_stable = descriptor == r.read(ctx + 0xf38, 24)?;
    if !selection_stable
        || target_handle
            .as_ref()
            .is_some_and(|h| resolve(h).ok() != target_address)
    {
        target = None;
    }
    let darkstrike = darkstrike_remaining(owner.effects.as_ref(), r.now()).map(|v| v > 0.);
    Ok(World {
        observed_at: r.now(),
        owner,
        target,
        selected_target_id: selection_stable.then_some(target_id),
        cooldowns: cd,
        charges: ch,
        item_ends: ie,
        slots: sl,
        items: it,
        darkstrike,
        mouse_mode: cursor_mode,
        hud: None,
    })
}

pub fn owner_context(r: &impl Reader) -> Result<(u64, Vec<u8>)> {
    let chunks = u64_at(&r.at(0xfbea850, 8)?, 0)?;
    let count = i32_at(&r.at(0xfbea864, 4)?, 0)?;
    let h = r.at(0x102b5b10, 8)?;
    let index = i32_at(&h, 0)?;
    let serial = i32_at(&h, 4)?;
    if index < 0 || index >= count || count > 2000000 || serial <= 0 {
        return Err("root unavailable".into());
    }
    let chunk = r.pointer(chunks + (index as u64 >> 16) * 8)?;
    let row = r.read(chunk + (index as u64 & 65535) * 24, 24)?;
    if i32_at(&row, 16)? != serial || u32_at(&row, 8)? & 0x30200000 != 0 {
        return Err("root changed".into());
    }
    let context = r.pointer(u64_at(&row, 0)? + 0x430)?;
    let manager = r.pointer(context + 0x88)?;
    let owner = r.read(manager + 0x48, 8)?;
    if h != r.at(0x102b5b10, 8)? {
        return Err("world changed".into());
    }
    Ok((context, owner))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;
    struct Fake {
        bytes: BTreeMap<u64, Vec<u8>>,
        counter: i64,
        now: f64,
        changed: Cell<bool>,
        charge_offset: u64,
    }
    impl Fake {
        fn new() -> Self {
            Self {
                bytes: BTreeMap::new(),
                counter: 1234567890,
                now: 100.,
                changed: Cell::new(false),
                charge_offset: 0xc20,
            }
        }
        fn put(&mut self, a: u64, b: Vec<u8>) {
            self.bytes.insert(a, b);
        }
    }
    impl Reader for Fake {
        fn charge_map_offset(&self) -> Result<u64> {
            Ok(self.charge_offset)
        }
        fn mouse_controller_vtable(&self) -> Option<u64> {
            Some(self.base() + 0xeb61878)
        }
        fn base(&self) -> u64 {
            0x140000000
        }
        fn read(&self, a: u64, n: usize) -> Result<Vec<u8>> {
            let b = self
                .bytes
                .get(&a)
                .ok_or_else(|| format!("missing fixture {a:x}"))?;
            if self.changed.get() && a == 0x201b8 {
                return Ok(vec![0; n]);
            }
            Ok(b.get(..n).ok_or("short fixture")?.to_vec())
        }
        fn counter(&self) -> Result<i64> {
            Ok(self.counter)
        }
        fn now(&self) -> f64 {
            self.now
        }
    }
    fn put64(b: &mut [u8], at: usize, v: i64) {
        b[at..at + 8].copy_from_slice(&v.to_le_bytes())
    }
    fn put32(b: &mut [u8], at: usize, v: u32) {
        b[at..at + 4].copy_from_slice(&v.to_le_bytes())
    }
    #[test]
    fn mouse_cursor_bit_checks_local_controller_identity_and_ignores_other_bits() {
        let mut f = Fake::new();
        f.put(0x10370, 0x20000u64.to_le_bytes().to_vec());
        let mut h = vec![0; 0x20];
        put64(&mut h, 0, (f.base() + 0xeb61878) as i64);
        put32(&mut h, 12, 1);
        f.put(0x20000, h);
        f.put(f.base() + 0xfbea864, 4i32.to_le_bytes().to_vec());
        f.put(f.base() + 0xfbea850, 0x30000u64.to_le_bytes().to_vec());
        f.put(0x30000, 0x40000u64.to_le_bytes().to_vec());
        let mut row = vec![0; 24];
        put64(&mut row, 0, 0x20000);
        put32(&mut row, 16, 9);
        f.put(0x40018, row.clone());
        for (byte, expected) in [(0xe4, false), (0xe5, true), (0xe6, false), (0xff, true)] {
            f.put(0x205f4, vec![byte]);
            assert_eq!(mouse_mode(&f, 0x10000).unwrap(), expected);
        }
        put32(&mut row, 8, 0x20000000);
        f.put(0x40018, row);
        assert!(mouse_mode(&f, 0x10000).is_err());
    }
    #[test]
    fn target_kind_uses_grade_not_code_and_rejects_invalid_identity() {
        let mut f = Fake::new();
        f.put(0x12748, 0x20000u64.to_le_bytes().to_vec());
        for code in [2301701, 2406036, 2600099, 9999999] {
            for (grade, kind) in [
                (1, Some(2)),
                (2, Some(2)),
                (3, Some(3)),
                (12, Some(3)),
                (0, None),
                (4, None),
            ] {
                let mut raw = vec![0; 0x1e];
                put32(&mut raw, 0, 42);
                put32(&mut raw, 4, code);
                raw[0x1d] = grade;
                f.put(0x20000, raw);
                let a = actor(&f, 0x10000, vec![1; 8], Some(42));
                assert_eq!(a.target_kind, kind);
                assert_eq!(a.npc_grade, Some(grade));
                assert_eq!(actor(&f, 0x10000, vec![1; 8], Some(43)).target_kind, None);
            }
        }
        f.put(0x12748, 0u64.to_le_bytes().to_vec());
        assert_eq!(actor(&f, 0x10000, vec![1; 8], Some(42)).target_kind, None);
        // A name and null NPC pointer alone are insufficient.
        f.put(0x12728, 0x30000u64.to_le_bytes().to_vec());
        f.put(0x30000, 0x40000u64.to_le_bytes().to_vec());
        let mut h = vec![0; 16];
        put64(&mut h, 0, 0x50000);
        put32(&mut h, 8, 3);
        put32(&mut h, 12, 3);
        f.put(0x40028, h);
        f.put(
            0x50000,
            "천생\0".encode_utf16().flat_map(u16::to_le_bytes).collect(),
        );
        assert_eq!(actor(&f, 0x10000, vec![1; 8], Some(42)).target_kind, None);
        f.put(0x12758, 0x60000u64.to_le_bytes().to_vec());
        for (code, label) in [
            (2, "검성"),
            (3, "수호성"),
            (4, "궁성"),
            (5, "살성"),
            (6, "정령성"),
            (7, "마도성"),
            (8, "치유성"),
            (9, "호법성"),
            (12, "권성"),
        ] {
            let mut raw = vec![0; 0x28];
            put32(&mut raw, 0, 42);
            raw[0x27] = code;
            f.put(0x60000, raw);
            let a = actor(&f, 0x10000, vec![1; 8], Some(42));
            assert_eq!(a.target_kind, Some(1));
            assert_eq!(a.job_name.as_deref(), Some(label));
            assert_eq!(actor(&f, 0x10000, vec![1; 8], Some(43)).target_kind, None);
        }
        assert_eq!(player_job(0), None);
        assert_eq!(player_job(10), None);
        assert_eq!(player_job(255), None);
        f.bytes.remove(&0x12748);
        assert_eq!(actor(&f, 0x10000, vec![1; 8], Some(42)).target_kind, None);
    }
    fn header(entries: u64, size: u32, bytes: usize) -> Vec<u8> {
        let mut h = vec![0; bytes];
        put64(&mut h, 0, entries as i64);
        put32(&mut h, 8, size);
        put32(&mut h, 12, size);
        if size > 0 {
            h[16] = 1
        }
        h
    }
    #[test]
    fn relocated_charge_map_does_not_accept_empty_legacy_map() {
        let mut f = Fake::new();
        f.charge_offset = 0xb30;
        f.put(0x100a8, 0x20000u64.to_le_bytes().to_vec());
        f.put(0x20c20, header(0, 0, 0x50));
        f.put(0x20b30, header(0x30000, 1, 0x50));
        for count in [2, 1, 0] {
            let mut row = vec![0; 56];
            put32(&mut row, 0, 17120250);
            row[8] = count;
            put64(&mut row, 16, 81000000);
            put64(&mut row, 24, 31000000);
            f.put(0x30000, row);
            let sample = charges(&f, 0x10000).unwrap();
            assert_eq!(sample[&17120250].charges, count);
            assert_eq!(sample[&17120250].remaining_ms, 3100.);
        }
        f.bytes.remove(&0x20b30);
        assert!(charges(&f, 0x10000).is_err());
    }
    #[test]
    fn charge_count_is_byte_and_invalid_timers_reject() {
        let mut f = Fake::new();
        f.put(0x100a8, 0x20000u64.to_le_bytes().to_vec());
        f.put(0x20c20, header(0x30000, 1, 0x50));
        let mut row = vec![0; 56];
        put32(&mut row, 0, 17122350);
        row[8] = 1;
        row[9..16].fill(255);
        put64(&mut row, 16, 81000000);
        put64(&mut row, 24, 71000000);
        f.put(0x30000, row.clone());
        assert_eq!(charges(&f, 0x10000).unwrap()[&17122350].charges, 1);
        put64(&mut row, 24, 82000000);
        f.put(0x30000, row);
        assert!(charges(&f, 0x10000).is_err());
    }
    #[test]
    fn sparse_empty_is_valid_but_large_inline_bits_are_not() {
        let mut f = Fake::new();
        f.put(0x20000, header(0, 0, 0x50));
        assert_eq!(
            Sparse::read(&f, 0x20000, 0x50, 40, 4096)
                .unwrap()
                .active()
                .count(),
            0
        );
        f.put(0x20000, header(0x30000, 129, 0x50));
        assert!(Sparse::read(&f, 0x20000, 0x50, 40, 4096).is_err());
    }
    #[test]
    fn cooldowns_are_scaled_and_changed_map_rejects() {
        let mut f = Fake::new();
        f.put(0x100a8, 0x20000u64.to_le_bytes().to_vec());
        f.put(0x201b8, header(0x30000, 1, 0x38));
        let mut row = vec![0; 40];
        put32(&mut row, 0, 17120000);
        put64(&mut row, 8, 81000000);
        put64(&mut row, 16, 71000000);
        f.put(0x30000, row);
        let c = cooldowns(&f, 0x10000).unwrap();
        assert_eq!(c[&17120000].remaining_ms, 7100.);
        let map = Sparse::read(&f, 0x201b8, 0x38, 40, 4096).unwrap();
        f.changed.set(true);
        assert!(map.validate(&f).is_err());
    }
    fn clock(f: &mut Fake, game: i64) {
        let offset = game - (((f.counter as f64 * 1e-7 + 16777216.) * 1e7 + 0.5).floor() as i64);
        let base = f.base();
        f.put(base + 0x102b7440, vec![1]);
        let mut state = vec![0; 0x88];
        put64(&mut state, 0, offset);
        put64(&mut state, 0x80, game);
        f.put(base + 0x10062970, state);
        f.put(base + 0x10158778, 1e-7f64.to_le_bytes().to_vec());
    }
    #[test]
    fn effect_deadline_cancels_pc_clock_skew() {
        for now in [100., 98., 101., 220.] {
            let mut f = Fake::new();
            f.now = now;
            let game = 639309000000000000;
            clock(&mut f, game);
            f.put(0x22928, header(0x30000, 1, 0x50));
            let mut row = vec![0; 64];
            put32(&mut row, 32, 7);
            put64(&mut row, 40, 0x40000);
            f.put(0x30000, row);
            let mut raw = vec![0; 0x51];
            put32(&mut raw, 0, 7);
            put32(&mut raw, 8, 177900011);
            raw[0x50] = 25;
            put64(&mut raw, 16, 10000);
            put64(&mut raw, 24, game + 50000000);
            f.put(0x40020, raw);
            let result = effects(&f, 0x20000).unwrap();
            assert_eq!(result[&7].expires_at, Some(now + 5.));
            assert_eq!(result[&7].started_at, Some(now - 5.));
            assert_eq!(result[&7].level, Some(25));
        }
    }
    #[test]
    fn malformed_effect_does_not_panic() {
        let mut f = Fake::new();
        f.put(0x22928, header(0x30000, 1, 0x50));
        let mut row = vec![0; 64];
        put32(&mut row, 32, 7);
        put64(&mut row, 40, 0x40000);
        f.put(0x30000, row);
        let mut raw = vec![0; 0x51];
        put32(&mut raw, 0, 7);
        put32(&mut raw, 8, 123);
        put64(&mut raw, 16, 1);
        put64(&mut raw, 24, i64::MIN);
        f.put(0x40020, raw);
        assert!(effects(&f, 0x20000).is_err());
    }
}
