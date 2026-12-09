//! Independent, bounded read-only cube scanner. Never runs on the Qt thread.
use crate::memory::{Reader, Result, Sparse, f64_at, i32_at, u32_at, u64_at};

use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, Ordering},
};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

pub fn appearance(row: &Value) -> Option<(&'static str, &'static str)> {
    let key = row["resource_key"].as_str()?;
    let name = row["row_name"].as_str()?;
    let id = row["table_id"].as_u64()?;
    if !key.starts_with("HiddenCube")
        || !((name.contains("HiddenCube") && !name.starts_with("Basic_"))
            || [1300081, 1301199].contains(&id))
    {
        return None;
    }
    Some(if id == 1300081 {
        ("희귀", "#ff9dbb")
    } else if name.contains("Abyss_HiddenCube") {
        ("어비스", "#bda1ff")
    } else if key.contains("HiddenCube_Big") {
        ("대형", "#ffc76b")
    } else {
        ("일반", "#54dfba")
    })
}
fn position(r: &impl Reader, actor: u64, offset: u64, field: u64) -> Result<[f64; 3]> {
    let bytes = r.read(r.pointer(actor + offset)? + field, 24)?;
    let p = [
        f64_at(&bytes, 0)? / 100.,
        f64_at(&bytes, 8)? / 100.,
        f64_at(&bytes, 16)? / 100.,
    ];
    if p.iter().all(|v| v.is_finite()) {
        Ok(p)
    } else {
        Err("invalid cube position".into())
    }
}
#[cfg(any(feature = "tpm-restricted", test))]
const ALLOWED_NAMES: &[&str] = &["암극", "혈극", "DKP"];
#[cfg(any(feature = "tpm-restricted", test))]
fn authorize(r: &impl Reader, actor: u64) -> Result<()> {
    let identity = r.pointer(actor + 0x2728)?;
    let record = r.pointer(identity)?;
    let field = record + 0x28;
    let header = r.read(field, 16)?;
    let data = u64_at(&header, 0)?;
    let length = i32_at(&header, 8)?;
    let capacity = i32_at(&header, 12)?;
    if !(2..=128).contains(&length) || capacity < length || capacity > 128 {
        return Err("암극/혈극/DKP 캐릭터 접속 대기".into());
    }
    let raw = r.read(data, length as usize * 2)?;
    let units: Vec<u16> = raw.chunks_exact(2).map(|b| u16::from_le_bytes([b[0], b[1]])).collect();
    if units.last() != Some(&0) || header != r.read(field, 16)?
        || record != r.pointer(identity)? || identity != r.pointer(actor + 0x2728)? {
        return Err("캐릭터 확인 중".into());
    }
    let name = String::from_utf16(&units[..units.len()-1]).map_err(|_| "캐릭터 이름 확인 실패")?;
    if !ALLOWED_NAMES.contains(&name.as_str()) {
        return Err("암극/혈극/DKP 캐릭터 접속 대기".into());
    }
    Ok(())
}
pub fn scan(
    r: &impl Reader,
    catalog: &BTreeMap<u32, (String, String)>,
) -> Result<(Vec<u8>, [f64; 3], Vec<Value>)> {
    let chunks = u64_at(&r.at(0xfbea850, 8)?, 0)?;
    let count = i32_at(&r.at(0xfbea864, 4)?, 0)?;
    if !(1..=2000000).contains(&count) {
        return Err("object table unavailable".into());
    }
    let resolve = |h: &[u8]| -> Result<u64> {
        let i = i32_at(h, 0)?;
        let serial = i32_at(h, 4)?;
        if i < 0 || i >= count || serial <= 0 {
            return Err("invalid handle".into());
        }
        let chunk = r.pointer(chunks + (i as u64 >> 16) * 8)?;
        let row = r.read(chunk + (i as u64 & 65535) * 24, 24)?;
        let ptr = u64_at(&row, 0)?;
        if ptr == 0 || i32_at(&row, 16)? != serial || u32_at(&row, 8)? & 0x30200000 != 0 {
            return Err("retired actor".into());
        }
        Ok(ptr)
    };
    let root_handle = r.at(0x102b5b10, 8)?;
    let root = resolve(&root_handle)?;
    let ctx = r.pointer(root + 0x430)?;
    let manager = r.pointer(ctx + 0x88)?;
    let own_handle = r.read(manager + 0x48, 8)?;
    let own = resolve(&own_handle)?;
    #[cfg(feature = "tpm-restricted")]
    authorize(r, own)?;
    let zone = r.read(ctx + 0x708, 4)?;
    let player = position(r, own, 0x1c0, 0x290)?;
    let map = Sparse::read(r, manager + 0x190, 0x30, 40, 100000)?;
    let mut cubes = Vec::new();
    for row in map.active() {
        let cube = (|| -> Result<Option<Value>> {
            let actor = resolve(&row[24..32])?;
            let info = r.read(r.pointer(actor + 0x590)?, 44)?;
            let Some((kind, color)) = catalog.get(&u32_at(&info, 40)?) else {
                return Ok(None);
            };
            let p = position(r, actor, 0x580, 0x20)?;
            Ok(Some(
                json!({"id":u32_at(&info,0)?,"kind":kind,"color":color,"position":p}),
            ))
        })();
        if let Ok(Some(cube)) = cube {
            cubes.push(cube);
        }
    }
    map.validate(r)?;
    #[cfg(feature = "tpm-restricted")]
    authorize(r, own)?;
    if root_handle != r.at(0x102b5b10, 8)?
        || ctx != r.pointer(root + 0x430)?
        || manager != r.pointer(ctx + 0x88)?
        || own_handle != r.read(manager + 0x48, 8)?
        || zone != r.read(ctx + 0x708, 4)?
    {
        return Err("world changed during cube scan".into());
    }
    let mut identity = root_handle;
    identity.extend(ctx.to_le_bytes());
    identity.extend(manager.to_le_bytes());
    identity.extend(own_handle);
    identity.extend(zone);
    Ok((identity, player, cubes))
}

#[cfg(test)]
mod authorization_tests {
    use super::*;
    struct Fake { memory: BTreeMap<u64, Vec<u8>>, changed: bool }
    impl Reader for Fake {
        fn read(&self, at: u64, n: usize) -> Result<Vec<u8>> {
            if self.changed && at == 0x3000 { return Ok(0x9999u64.to_le_bytes().to_vec()); }
            self.memory.get(&at).filter(|b| b.len()==n).cloned().ok_or("unreadable".into())
        }
        fn base(&self) -> u64 { 0 }
        fn counter(&self) -> Result<i64> { Ok(0) }
        fn now(&self) -> f64 { 0. }
    }
    fn player(name: &str) -> Fake {
        let units: Vec<u16> = name.encode_utf16().chain(Some(0)).collect();
        let mut header = 0x5000u64.to_le_bytes().to_vec();
        header.extend((units.len() as i32).to_le_bytes());
        header.extend((units.len() as i32).to_le_bytes());
        Fake { memory: BTreeMap::from([
            (0x1000+0x2728, 0x3000u64.to_le_bytes().to_vec()),
            (0x3000, 0x4000u64.to_le_bytes().to_vec()),
            (0x4028, header),
            (0x5000, units.iter().flat_map(|u|u.to_le_bytes()).collect())
        ]), changed: false }
    }
    #[test]
    fn accepts_only_three_exact_names() {
        for name in ["암극", "혈극", "DKP"] { assert!(authorize(&player(name),0x1000).is_ok()); }
        for name in ["dkp", "DKP1", "다른캐릭터", "혈극 ", ""] { assert!(authorize(&player(name),0x1000).is_err()); }
    }
    #[test]
    fn rejects_unreadable_malformed_and_changed_identity() {
        let mut p=player("DKP"); p.memory.remove(&0x5000);
        assert!(authorize(&p,0x1000).is_err());
        let mut p=player("DKP"); p.memory.get_mut(&0x5000).unwrap()[6]=1;
        assert!(authorize(&p,0x1000).is_err());
        let mut p=player("DKP"); p.changed=true;
        assert!(authorize(&p,0x1000).is_err());
    }
}
