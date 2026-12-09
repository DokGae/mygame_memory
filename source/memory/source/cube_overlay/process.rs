//! Windows process access is confined to read/query handles. No write/injection API.
use crate::memory::{MAX_READ, Reader, Result};
use sha2::{Digest, Sha256};
use std::io::Read;
use std::time::{SystemTime, UNIX_EPOCH};
use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE};
use windows_sys::Win32::System::Diagnostics::Debug::ReadProcessMemory;
use windows_sys::Win32::System::Diagnostics::ToolHelp::*;
use windows_sys::Win32::System::Performance::QueryPerformanceCounter;
use windows_sys::Win32::System::ProcessStatus::{
    K32EnumProcessModules, K32GetModuleInformation, MODULEINFO,
};
use windows_sys::Win32::System::Threading::{
    OpenProcess, PROCESS_QUERY_INFORMATION, PROCESS_VM_READ, QueryFullProcessImageNameW,
};

pub struct Process {
    handle: usize,
    base: u64,
    size: u64,
    pub pid: u32,
    layout: Option<&'static crate::build_layout::Layout>,
    digest: String,
    features: std::collections::BTreeMap<String, bool>,
}
impl Drop for Process {
    fn drop(&mut self) {
        unsafe {
            CloseHandle(self.handle as HANDLE);
        }
    }
}
fn os_error() -> String {
    std::io::Error::last_os_error().to_string()
}
impl Process {
    pub fn layout_name(&self) -> &str {
        self.layout.map(|p| p.name.as_str()).unwrap_or("확인 중")
    }
    pub fn diagnostic_identity(&self) -> serde_json::Value {
        serde_json::json!({"pid":self.pid,"sha256":self.digest,"layout":self.layout_name(),
            "compatible":self.layout.is_some(),"known_hash":self.layout.is_some_and(|p|p.sha256==self.digest),
            "feature_signatures":self.features,"compatibility_policy":"code_signatures_and_validated_reads"})
    }
    pub fn has_layout(&self) -> bool {
        self.layout.is_some()
    }
    pub fn attach() -> Result<Self> {
        Self::attach_checked(true)
    }
    pub fn attach_for_diagnostic() -> Result<Self> {
        Self::attach_checked(false)
    }
    fn attach_checked(require_layout: bool) -> Result<Self> {
        unsafe {
            let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
            if snapshot == INVALID_HANDLE_VALUE {
                return Err(os_error());
            }
            let mut entry: PROCESSENTRY32W = std::mem::zeroed();
            entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
            let mut found = Vec::new();
            let mut ok = Process32FirstW(snapshot, &mut entry);
            while ok != 0 {
                let n = entry
                    .szExeFile
                    .iter()
                    .position(|c| *c == 0)
                    .unwrap_or(entry.szExeFile.len());
                if String::from_utf16_lossy(&entry.szExeFile[..n]).eq_ignore_ascii_case("Aion2.exe")
                {
                    found.push(entry.th32ProcessID)
                }
                ok = Process32NextW(snapshot, &mut entry);
            }
            CloseHandle(snapshot);
            if found.len() != 1 {
                return Err("Aion2.exe 프로세스 1개가 필요합니다".into());
            }
            Self::open(found[0], require_layout)
        }
    }
    fn open(pid: u32, require_layout: bool) -> Result<Self> {
        unsafe {
            let handle = OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, 0, pid);
            if handle.is_null() {
                return Err(os_error());
            }
            let mut result = Self {
                handle: handle as usize,
                base: 0,
                size: 0,
                pid,
                layout: None,
                digest: String::new(),
                features: Default::default(),
            };
            let mut modules = [std::ptr::null_mut(); 1024];
            let mut needed = 0;
            if K32EnumProcessModules(
                handle,
                modules.as_mut_ptr(),
                std::mem::size_of_val(&modules) as u32,
                &mut needed,
            ) == 0
                || needed == 0
            {
                return Err(os_error());
            }
            let mut info: MODULEINFO = std::mem::zeroed();
            if K32GetModuleInformation(
                handle,
                modules[0],
                &mut info,
                std::mem::size_of::<MODULEINFO>() as u32,
            ) == 0
            {
                return Err(os_error());
            }
            result.base = info.lpBaseOfDll as u64;
            result.size = info.SizeOfImage as u64;
            let mut path = vec![0u16; 32768];
            let mut n = path.len() as u32;
            if QueryFullProcessImageNameW(handle, 0, path.as_mut_ptr(), &mut n) == 0 {
                return Err(os_error());
            }
            let path = std::path::PathBuf::from(String::from_utf16_lossy(&path[..n as usize]));
            if !path
                .file_name()
                .is_some_and(|s| s.to_string_lossy().eq_ignore_ascii_case("Aion2.exe"))
            {
                return Err("unexpected process".into());
            }
            let mut file = std::fs::File::open(&path).map_err(|e| e.to_string())?;
            let mut hash = Sha256::new();
            let mut buffer = vec![0u8; 1024 * 1024];
            loop {
                let n = file.read(&mut buffer).map_err(|e| e.to_string())?;
                if n == 0 {
                    break;
                }
                hash.update(&buffer[..n]);
            }
            let digest = format!("{:x}", hash.finalize());
            let profiles = crate::build_layout::layouts();
            let profile = profiles
                .iter()
                .filter(|p| p.sha256 == digest)
                .chain(profiles.iter().filter(|p| p.sha256 != digest))
                .find(|p| p.matches(|a, n| result.at(a, n)));
            result.layout = profile;
            result.digest = digest;
            if let Some(layout) = profile {
                result.features = layout
                    .features
                    .iter()
                    .map(|(name, feature)| {
                        (
                            name.clone(),
                            feature.matches(result.base, |rva, n| {
                                if rva
                                    .checked_add(n as u64)
                                    .is_none_or(|end| end > result.size)
                                {
                                    return Err("feature outside game module".into());
                                }
                                result.read(result.base + rva, n)
                            }),
                        )
                    })
                    .collect();
            }
            if require_layout && !result.has_layout() {
                return Err(format!(
                    "게임 패치로 메모리 주소 확인 필요 · 기존 주소 배치와 일치하지 않습니다 ({})",
                    result.digest
                ));
            }
            Ok(result)
        }
    }
}
impl Reader for Process {
    fn hud_layout_supported(&self) -> bool {
        self.features.get("minimap") == Some(&true)
    }
    fn charge_map_offset(&self) -> Result<u64> {
        if let Some(feature) = self.layout.and_then(|p| p.features.get("charges")) {
            return if self.features.get("charges") == Some(&true) {
                feature
                    .charge_offset()
                    .ok_or_else(|| "charge map offset unverified".into())
            } else {
                Err("charge getter signature changed".into())
            };
        }
        Err("charge map layout unverified".into())
    }
    fn resurrection_ui_supported(&self) -> bool {
        self.features.get("resurrection") == Some(&true)
    }
    fn mouse_controller_vtable(&self) -> Option<u64> {
        (self.features.get("mouse") == Some(&true)).then_some(self.base + self.rva(0xeb61878))
    }
    fn rva(&self, old: u64) -> u64 {
        self.layout.map(|p| p.rva(old)).unwrap_or(old)
    }
    fn base(&self) -> u64 {
        self.base
    }
    fn read(&self, address: u64, size: usize) -> Result<Vec<u8>> {
        let end = address.checked_add(size as u64).ok_or("address overflow")?;
        if address < 0x10000 || size == 0 || size > MAX_READ || end >= 0x800000000000 {
            return Err("invalid read range".into());
        }
        let mut bytes = vec![0u8; size];
        let mut got = 0;
        let ok = unsafe {
            ReadProcessMemory(
                self.handle as HANDLE,
                address as *const _,
                bytes.as_mut_ptr() as *mut _,
                size,
                &mut got,
            )
        };
        if ok == 0 || got != size {
            return Err(os_error());
        }
        Ok(bytes)
    }
    fn at(&self, rva: u64, size: usize) -> Result<Vec<u8>> {
        let rva = self.rva(rva);
        if rva
            .checked_add(size as u64)
            .is_none_or(|end| end > self.size)
        {
            return Err("read outside game module".into());
        }
        self.read(self.base + rva, size)
    }
    fn counter(&self) -> Result<i64> {
        let mut value = 0;
        if unsafe { QueryPerformanceCounter(&mut value) } == 0 {
            return Err(os_error());
        }
        Ok(value)
    }
    fn now(&self) -> f64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|t| t.as_secs_f64())
            .unwrap_or(0.)
    }
}
