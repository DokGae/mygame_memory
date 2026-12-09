//! Shared, verified address layouts. A changed hash alone is not a rejection:
//! compatible code signatures select a layout; normal reads validate its data.
use serde::Deserialize;
use std::{collections::BTreeMap, sync::OnceLock};
#[derive(Deserialize)]
pub struct Layout {
    pub name: String,
    pub sha256: String,
    pub rvas: BTreeMap<String, String>,
    pub signatures: Vec<(String, String)>,
    #[serde(default)]
    pub features: BTreeMap<String, Feature>,
}
#[derive(Deserialize)]
pub struct Feature {
    pub signatures: Vec<(String, String)>,
    pub vtables: Vec<(String, Vec<String>)>,
    pub charge_map_offset: Option<String>,
}
impl Feature {
    pub fn matches(
        &self,
        base: u64,
        mut read: impl FnMut(u64, usize) -> Result<Vec<u8>, String>,
    ) -> bool {
        !self.signatures.is_empty()
            && self.signatures.iter().all(|(at, hex)| {
                let bytes: Vec<u8> = hex
                    .as_bytes()
                    .chunks_exact(2)
                    .map(|b| u8::from_str_radix(std::str::from_utf8(b).unwrap(), 16).unwrap())
                    .collect();
                read(number(at), bytes.len()).is_ok_and(|v| v == bytes)
            })
            && self.vtables.iter().all(|(at, functions)| {
                !functions.is_empty()
                    && read(number(at), functions.len() * 8).is_ok_and(|bytes| {
                        bytes.len() == functions.len() * 8
                            && bytes.chunks_exact(8).zip(functions).all(|(b, expected)| {
                                u64::from_le_bytes(b.try_into().unwrap()).checked_sub(base)
                                    == Some(number(expected))
                            })
                    })
            })
    }
    pub fn charge_offset(&self) -> Option<u64> {
        self.charge_map_offset.as_deref().map(number)
    }
}
#[derive(Deserialize)]
struct Registry {
    layouts: Vec<Layout>,
}
pub fn layouts() -> &'static [Layout] {
    static REGISTRY: OnceLock<Registry> = OnceLock::new();
    &REGISTRY
        .get_or_init(|| {
            serde_json::from_str(include_str!("../../build_layouts.json"))
                .expect("verified layout registry")
        })
        .layouts
}
impl Layout {
    pub fn rva(&self, old: u64) -> u64 {
        self.rvas
            .get(&format!("{old:#x}"))
            .map(|s| number(s))
            .unwrap_or(old)
    }
    pub fn matches(&self, mut read: impl FnMut(u64, usize) -> Result<Vec<u8>, String>) -> bool {
        !self.signatures.is_empty()
            && self.signatures.iter().all(|(at, hex)| {
                let bytes: Vec<u8> = hex
                    .as_bytes()
                    .chunks_exact(2)
                    .map(|b| u8::from_str_radix(std::str::from_utf8(b).unwrap(), 16).unwrap())
                    .collect();
                read(number(at), bytes.len()).is_ok_and(|v| v == bytes)
            })
    }
}
fn number(s: &str) -> u64 {
    u64::from_str_radix(s.trim_start_matches("0x"), 16).expect("verified RVA")
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn changed_hash_features_require_code_and_aslr_normalized_vtables() {
        let layout = &layouts()[0];
        assert!(layout.sha256.starts_with("e516eb"));
        assert_eq!(layout.rva(0x102b5b10), 0xfdfd508);
        let feature = &layout.features["mouse"];
        let base = 0x180000000u64;
        let read = |at: u64, _n: usize| -> Result<Vec<u8>, String> {
            if let Some((_, functions)) = feature.vtables.iter().find(|(a, _)| number(a) == at) {
                return Ok(functions
                    .iter()
                    .flat_map(|a| (base + number(a)).to_le_bytes())
                    .collect());
            }
            let (_, hex) = feature
                .signatures
                .iter()
                .find(|(a, _)| number(a) == at)
                .ok_or("unmapped")?;
            Ok(hex
                .as_bytes()
                .chunks_exact(2)
                .map(|b| u8::from_str_radix(std::str::from_utf8(b).unwrap(), 16).unwrap())
                .collect())
        };
        assert!(feature.matches(base, read));
        assert!(!feature.matches(base + 0x1000, read));
        assert!(!feature.matches(base, |a, n| {
            let mut bytes = read(a, n)?;
            if a == number(&feature.signatures[0].0) {
                bytes[0] ^= 1;
            }
            Ok(bytes)
        }));
        assert!(!feature.matches(base, |_, _| Err("unreadable".into())));
        assert_eq!(layout.features["charges"].charge_offset(), Some(0xb30));
    }
    #[test]
    fn december_patch_maps_globals_and_direct_hud_addresses() {
        let layout = layouts()
            .iter()
            .find(|p| p.sha256.starts_with("dd8d2e"))
            .unwrap();
        for (old, current) in [
            (0xfbea850, 0xf70eab0),
            (0xfbea864, 0xf70eac4),
            (0x102b5b10, 0xfda6de8),
            (0x1026a600, 0xfd56450),
            (0xeb61878, 0xe1a4850),
            (0xecbc220, 0xe2fbd90),
            (0xed6e110, 0xe3b04e0),
            (0xeb17790, 0xe158410),
        ] {
            assert_eq!(layout.rva(old), current);
        }
        assert_eq!(layout.rva(0x2928), 0x2928);
        assert!(!layout.matches(|_, n| Ok(vec![0; n])));
    }
    #[test]
    fn latest_verified_patch_addresses() {
        let layout = layouts()
            .iter()
            .find(|p| p.sha256.starts_with("0e7ab4"))
            .unwrap();
        assert_eq!(layout.rva(0xfbea850), 0x100eb8d0);
        assert_eq!(layout.rva(0x102b5b10), 0x107bf288);
        assert_eq!(layout.rva(0x10062970), 0x10566988);
        assert_eq!(layout.rva(0x1026a600), 0x10770e40);
        assert_eq!(layout.rva(0xe401060), 0xe8a0cf0);
        assert_eq!(layout.rva(0x2928), 0x2928);
        assert!(!layout.matches(|_, n| Ok(vec![0; n])));
    }
    #[test]
    fn relocated_addresses_and_unchanged_fields() {
        let new = layouts()
            .iter()
            .find(|p| p.sha256.starts_with("b08253"))
            .unwrap();
        assert_eq!(new.rva(0xfbea850), 0x100e58d0);
        assert_eq!(new.rva(0x1026a600), 0x1076ae40);
        assert_eq!(new.rva(0x2928), 0x2928);
        assert_eq!(
            layouts()
                .iter()
                .find(|p| p.sha256.starts_with("c997a9"))
                .unwrap()
                .rva(0xfbea850),
            0xfbea850
        );
        assert!(!new.matches(|_, n| Ok(vec![0; n])));
        assert!(new.matches(|a, _| Ok(if a == 0x9f8b310 {
            vec![0x48, 0x89, 0x5c, 0x24, 8, 0x57, 0x48, 0x83, 0xec, 0x20]
        } else {
            vec![0x44, 0x8b, 0x0d]
        })));
    }
}
