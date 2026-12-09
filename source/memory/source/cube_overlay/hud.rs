//! Read-only, exact-build HUD geometry and map projection. See HUD_AUTOMATIC.md.
use crate::memory::{Reader, Result, f64_at, i32_at, u32_at, u64_at};
use serde::Serialize;
use std::time::{Duration, Instant};

const HUD_VTABLE: u64 = 0xecbc220;
const MAP_VTABLE: u64 = 0xed6e110;

#[derive(Clone, Debug, Serialize)]
pub struct HudGeometry {
    pub rect: [i32; 4],
    pub center: [f64; 2],
    pub scale: Option<f64>,
    pub viewport: [f64; 2],
}

#[derive(Clone, Copy)]
struct Handle {
    entry: u64,
    object: u64,
    serial: i32,
}

#[derive(Default)]
pub struct HudReader {
    cached: Option<Handle>,
    retry: Option<Instant>,
}

impl HudReader {
    pub fn poll(&mut self, r: &impl Reader) -> Result<HudGeometry> {
        if !r.hud_layout_supported() {
            return Err("현재 게임 빌드의 HUD 구조 미확인".into());
        }
        if self.cached.is_none() {
            if self.retry.is_some_and(|at| Instant::now() < at) {
                return Err("미니맵 HUD 탐색 대기".into());
            }
            self.retry = Some(Instant::now() + Duration::from_secs(2));
            self.cached = Some(find(r)?);
        }
        let handle = self.cached.unwrap();
        let result = read(r, handle);
        if result.is_err() {
            // A hidden HUD can keep its handle; replaced/retired objects must be rediscovered.
            if validate(r, handle, HUD_VTABLE).is_err() {
                self.cached = None;
            }
        }
        result
    }
}

fn validate(r: &impl Reader, h: Handle, vtable: u64) -> Result<()> {
    let row = r.read(h.entry, 24)?;
    if u64_at(&row, 0)? != h.object
        || i32_at(&row, 16)? != h.serial
        || u32_at(&row, 8)? & 0x70200000 != 0
        || r.pointer(h.object)? != r.address(vtable)
    {
        return Err("미니맵 HUD 객체가 교체됨".into());
    }
    Ok(())
}

fn find(r: &impl Reader) -> Result<Handle> {
    let chunks = u64_at(&r.at(0xfbea850, 8)?, 0)?;
    let count = i32_at(&r.at(0xfbea864, 4)?, 0)?;
    if !(1..=2_000_000).contains(&count) {
        return Err("HUD 객체 목록 대기".into());
    }
    let mut found = None;
    for first in (0..count as usize).step_by(65536) {
        let chunk = r.pointer(chunks + (first as u64 >> 16) * 8)?;
        let rows = r.read(chunk, (count as usize - first).min(65536) * 24)?;
        for (index, row) in rows.chunks_exact(24).enumerate() {
            let object = u64_at(row, 0)?;
            let serial = i32_at(row, 16)?;
            if object == 0 || serial <= 0 || u32_at(row, 8)? & 0x70200000 != 0 {
                continue;
            }
            let Ok(header) = r.read(object, 16) else {
                continue;
            };
            if u64_at(&header, 0)? != r.address(HUD_VTABLE) || u32_at(&header, 8)? & 0x30 != 0 {
                continue;
            }
            let h = Handle {
                entry: chunk + index as u64 * 24,
                object,
                serial,
            };
            if read(r, h).is_ok() {
                if found.is_some() {
                    return Err("미니맵 HUD가 여러 개라 자동 적용 보류".into());
                }
                found = Some(h);
            }
        }
    }
    found.ok_or_else(|| "표시 중인 미니맵 HUD를 찾지 못함".into())
}

fn float(b: &[u8], offset: usize) -> Result<f64> {
    let n = f32::from_bits(u32_at(b, offset)?) as f64;
    if !n.is_finite() {
        return Err("HUD 좌표가 유효하지 않음".into());
    }
    Ok(n)
}

// SWidget cached paint geometry: local size, layout transform, render transform.
fn geometry(r: &impl Reader, widget: u64) -> Result<(u64, Vec<u8>)> {
    if ![0, 3, 4].contains(&r.read(widget + 0xe4, 1)?[0]) {
        return Err("미니맵 HUD 숨김".into());
    }
    let slate = r.pointer(widget + 0x100)?;
    let bytes = r.read(slate + 0x98, 128)?;
    if r.pointer(widget + 0x100)? != slate {
        return Err("HUD 갱신 중".into());
    }
    Ok((slate, bytes))
}

fn visible_ancestors(r: &impl Reader, mut widget: u64) -> Result<()> {
    let mut seen = Vec::new();
    for _ in 0..32 {
        if seen.contains(&widget) {
            return Err("HUD 부모 위젯 순환".into());
        }
        seen.push(widget);
        if ![0, 3, 4].contains(&r.read(widget + 0xe4, 1)?[0]) {
            return Err("미니맵 HUD 또는 부모 숨김".into());
        }
        let slot = r.pointer(widget + 0x30)?;
        if slot == 0 {
            return Ok(());
        }
        // Reflected PanelSlot.Parent +0x28, Content +0x30.
        if r.pointer(slot + 0x30)? != widget {
            return Err("HUD 부모 갱신 중".into());
        }
        widget = r.pointer(slot + 0x28)?;
        if widget == 0 {
            return Ok(());
        }
    }
    Err("HUD 부모 경로 한도 초과".into())
}

fn decode(
    map: &[u8],
    player: &[u8],
    root: &[u8],
    span: [f64; 2],
    tile: [f64; 2],
) -> Result<HudGeometry> {
    // Clip rect is at SWidget+0x108, i.e. geometry buffer+0x70.
    let origin = [float(root, 0x70)?, float(root, 0x74)?];
    let viewport = [
        float(root, 0x78)? - origin[0],
        float(root, 0x7c)? - origin[1],
    ];
    if viewport.iter().any(|v| !(320. ..=32768.).contains(v)) {
        return Err("HUD 화면 크기 미확인".into());
    }
    let size = [float(map, 0)?, float(map, 4)?];
    let matrix = [
        float(map, 0x1c)?,
        float(map, 0x20)?,
        float(map, 0x24)?,
        float(map, 0x28)?,
    ];
    if matrix[1].abs() > 0.00001
        || matrix[2].abs() > 0.00001
        || matrix[0] <= 0.
        || (matrix[0] - matrix[3]).abs() > 0.00001
    {
        return Err("회전·비균등 미니맵 변환 미지원".into());
    }
    let left = float(map, 0x2c)? - origin[0];
    let top = float(map, 0x30)? - origin[1];
    let right = left + size[0] * matrix[0];
    let bottom = top + size[1] * matrix[3];
    if right - left < 16.
        || bottom - top < 16.
        || left < -1.
        || top < -1.
        || right > viewport[0] + 1.
        || bottom > viewport[1] + 1.
    {
        return Err("미니맵 영역이 게임 화면 밖임".into());
    }
    let p = [float(player, 0)? / 2., float(player, 4)? / 2.];
    let center = [
        p[0] * float(player, 0x1c)? + p[1] * float(player, 0x24)? + float(player, 0x2c)?
            - origin[0],
        p[0] * float(player, 0x20)? + p[1] * float(player, 0x28)? + float(player, 0x30)?
            - origin[1],
    ];
    if center[0] < left || center[0] > right || center[1] < top || center[1] > bottom {
        return Err("플레이어 중심이 미니맵 밖임".into());
    }
    let sx = tile[0] / span[0] * matrix[0];
    let sy = tile[1] / span[1] * matrix[3];
    if !span
        .into_iter()
        .chain(tile)
        .all(|x| x.is_finite() && x > 0.)
        || !(0.000001..=10.).contains(&sx)
        || !(0.000001..=10.).contains(&sy)
        || (sx - sy).abs() > sx * 0.001
    {
        return Err("미니맵 축척 미확인".into());
    }
    Ok(HudGeometry {
        rect: [
            left.floor() as i32,
            top.floor() as i32,
            right.ceil() as i32,
            bottom.ceil() as i32,
        ],
        // Icon rotation produces subpixel floating-point noise around its pivot.
        // Quantize below 1/64 pixel so it does not reset marker hysteresis every tick.
        center: center.map(|v| (v * 64.).round() / 64.),
        scale: Some((sx + sy) / 2.),
        viewport,
    })
}

fn read(r: &impl Reader, h: Handle) -> Result<HudGeometry> {
    validate(r, h, HUD_VTABLE)?;
    visible_ancestors(r, h.object)?;
    let map = r.pointer(h.object + 0x4f8)?;
    let player = r.pointer(h.object + 0x590)?;
    if r.pointer(map)? != r.address(MAP_VTABLE) {
        return Err("미니맵 지도 위젯 불일치".into());
    }
    if r.pointer(player)? != r.address(0xeb17790) {
        return Err("미니맵 플레이어 위젯 불일치".into());
    }
    let (root_slate, root) = geometry(r, h.object)?;
    let (map_slate, map_geo) = geometry(r, map)?;
    let (player_slate, player_geo) = geometry(r, player)?;
    let projection = r.read(map + 0x4c0, 56)?;
    let span = [f64_at(&projection, 0)?, f64_at(&projection, 8)?];
    let tile = [f64_at(&projection, 40)?, f64_at(&projection, 48)?];
    let result = decode(&map_geo, &player_geo, &root, span, tile)?;
    // Reject mixed-frame geometry, replacement and zoom updates; retry on next poll.
    if r.read(map_slate + 0x98, 52)? != map_geo[..52]
        || r.read(root_slate + 0x108, 16)? != root[0x70..0x80]
        || r.read(player_slate + 0x98, 52)? != player_geo[..52]
        || r.read(map + 0x4c0, 56)? != projection
        || r.pointer(h.object + 0x4f8)? != map
        || r.pointer(h.object + 0x590)? != player
    {
        return Err("미니맵 HUD 갱신 중".into());
    }
    validate(r, h, HUD_VTABLE)?;
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn f(b: &mut [u8], at: usize, n: f32) {
        b[at..at + 4].copy_from_slice(&n.to_le_bytes());
    }
    fn fixture() -> (Vec<u8>, Vec<u8>, Vec<u8>) {
        let mut map = vec![0; 128];
        let mut player = vec![0; 128];
        let mut root = vec![0; 128];
        for (at, n) in [
            (0, 390.),
            (4, 260.),
            (0x1c, 0.5625),
            (0x28, 0.5625),
            (0x2c, 2321.5),
            (0x30, 87.75),
        ] {
            f(&mut map, at, n);
        }
        for (at, n) in [
            (0, 39.),
            (4, 36.),
            (0x1c, 0.5625),
            (0x28, 0.5625),
            (0x2c, 2420.2188),
            (0x30, 150.75),
        ] {
            f(&mut player, at, n);
        }
        f(&mut root, 0x78, 2560.);
        f(&mut root, 0x7c, 1080.);
        (map, player, root)
    }
    #[test]
    fn captured_geometry_converts_scale_center_and_viewport_origin() {
        let (mut map, mut p, mut root) = fixture();
        let g = decode(&map, &p, &root, [102000.; 2], [1989.; 2]).unwrap();
        assert_eq!(g.rect, [2321, 87, 2541, 234]);
        assert!((g.center[0] - 2431.1875).abs() < 0.001);
        assert_eq!(g.center[1], 160.875);
        assert!((g.scale.unwrap() - 0.01096875).abs() < 1e-10);
        for b in [&mut map, &mut p] {
            let x = float(b, 0x2c).unwrap() as f32;
            let y = float(b, 0x30).unwrap() as f32;
            f(b, 0x2c, x + 100.);
            f(b, 0x30, y + 50.);
        }
        for (at, n) in [(0x70, 100.), (0x74, 50.), (0x78, 2660.), (0x7c, 1130.)] {
            f(&mut root, at, n);
        }
        let moved = decode(&map, &p, &root, [102000.; 2], [1989.; 2]).unwrap();
        assert_eq!(g.rect, moved.rect);
        assert_eq!(g.center, moved.center);
    }
    #[test]
    fn rejects_partial_zoom_invalid_geometry_and_nonuniform_projection() {
        let (mut map, p, root) = fixture();
        assert!(decode(&map, &p, &root, [102000., 0.], [1989.; 2]).is_err());
        assert!(decode(&map, &p, &root, [102000.; 2], [1989., 3980.]).is_err());
        f(&mut map, 0x20, 0.2);
        assert!(decode(&map, &p, &root, [102000.; 2], [1989.; 2]).is_err());
    }
}
