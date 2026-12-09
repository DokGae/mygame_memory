pub const MAX_READ: usize = 4 * 1024 * 1024;
pub type Result<T> = std::result::Result<T, String>;
pub trait Reader {
    fn hud_layout_supported(&self) -> bool {
        false
    }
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
