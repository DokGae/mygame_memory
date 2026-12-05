"""Read-only client access for the verified build."""
import ctypes as C
from ctypes import wintypes as W
import hashlib
import pathlib
import json
import struct

c, w = C, W

class PROCESSENTRY32(C.Structure):
    _fields_ = [('dwSize', W.DWORD), ('cntUsage', W.DWORD), ('th32ProcessID', W.DWORD),
                ('th32DefaultHeapID', C.c_size_t), ('th32ModuleID', W.DWORD),
                ('cntThreads', W.DWORD), ('th32ParentProcessID', W.DWORD),
                ('pcPriClassBase', W.LONG), ('dwFlags', W.DWORD), ('szExeFile', W.WCHAR * 260)]


class MODULEINFO(C.Structure):
    _fields_ = [('base', C.c_void_p), ('size', W.DWORD), ('entry', C.c_void_p)]


class MBI(C.Structure):
    _fields_ = [('BaseAddress', C.c_void_p), ('AllocationBase', C.c_void_p),
                ('AllocationProtect', W.DWORD), ('RegionSize', C.c_size_t),
                ('State', W.DWORD), ('Protect', W.DWORD), ('Type', W.DWORD)]


def api():
    k = C.WinDLL('kernel32', use_last_error=True)
    declarations = {
        'OpenProcess': ([W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
        'CloseHandle': ([W.HANDLE], W.BOOL),
        'CreateToolhelp32Snapshot': ([W.DWORD, W.DWORD], W.HANDLE),
        'Process32FirstW': ([W.HANDLE, C.POINTER(PROCESSENTRY32)], W.BOOL),
        'Process32NextW': ([W.HANDLE, C.POINTER(PROCESSENTRY32)], W.BOOL),
        'QueryFullProcessImageNameW': ([W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)], W.BOOL),
        'K32EnumProcessModules': ([W.HANDLE, C.POINTER(W.HMODULE), W.DWORD, C.POINTER(W.DWORD)], W.BOOL),
        'K32GetModuleInformation': ([W.HANDLE, W.HMODULE, C.POINTER(MODULEINFO), W.DWORD], W.BOOL),
        'K32GetModuleFileNameExW': ([W.HANDLE, W.HMODULE, W.LPWSTR, W.DWORD], W.DWORD),
        'VirtualQueryEx': ([W.HANDLE, C.c_void_p, C.POINTER(MBI), C.c_size_t], C.c_size_t),
        'ReadProcessMemory': ([W.HANDLE, C.c_void_p, C.c_void_p, C.c_size_t, C.POINTER(C.c_size_t)], W.BOOL),
    }
    for name, (args, result) in declarations.items():
        getattr(k, name).argtypes = args
        getattr(k, name).restype = result
    return k


def discover(k):
    handle = k.CreateToolhelp32Snapshot(2, 0)
    if handle == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    found = []
    try:
        entry = PROCESSENTRY32()
        entry.dwSize = C.sizeof(entry)
        ok = k.Process32FirstW(handle, C.byref(entry))
        while ok:
            if entry.szExeFile.casefold() == 'aion2.exe':
                found.append(entry.th32ProcessID)
            ok = k.Process32NextW(handle, C.byref(entry))
    finally:
        k.CloseHandle(handle)
    if len(found) != 1:
        raise RuntimeError('Aion2.exe 프로세스 1개가 필요합니다')
    return found[0]


from .memory_config import EXPECTED, LAYOUTS

def select_layout(digest,read,base=None):
    for layout in sorted(LAYOUTS,key=lambda row:row['sha256']!=digest):
        if not layout.get('controller_vtable') or not layout.get('signatures'):continue
        try:
            if all(read(int(address,16),len(bytes.fromhex(signature)))==bytes.fromhex(signature)
                   for address,signature in layout['signatures']):
                tables=layout.get('module_vtables',[])
                if tables and base is None:continue
                if not all(functions and read(int(address,16),len(functions)*8)==b''.join(struct.pack('<Q',base+int(function,16)) for function in functions) for address,functions in tables):continue
                return layout
        except (OSError,ValueError):continue
    raise ValueError('게임 패치로 메모리 주소 확인 필요 · 기존 주소 배치 불일치 ('+digest[:12]+')')

class Live:
    def __init__(self):
        self.layout_verified=False
        self.k=api(); self.pid=discover(self.k); self.h=self.k.OpenProcess(0x410,False,self.pid)
        if not self.h: raise c.WinError(c.get_last_error())
        try:
            mods=(w.HMODULE*1024)(); n=w.DWORD(); mi=MODULEINFO()
            if not self.k.K32EnumProcessModules(self.h,mods,c.sizeof(mods),c.byref(n)): raise c.WinError(c.get_last_error())
            if not self.k.K32GetModuleInformation(self.h,mods[0],c.byref(mi),c.sizeof(mi)): raise c.WinError(c.get_last_error())
            name=c.create_unicode_buffer(32768)
            self.k.K32GetModuleFileNameExW(self.h,mods[0],name,len(name))
            self.path=pathlib.Path(name.value); self.base=mi.base; self.size=mi.size
            if self.path.name.casefold() != 'aion2.exe': raise ValueError('Unexpected target')
            with self.path.open("rb") as executable:
                self.sha = hashlib.file_digest(executable, "sha256").hexdigest()
            self.layout = None
            self.layout=select_layout(self.sha,self.read,self.base)
            self.player_offsets=self.layout['player_offsets']
            self.layout_verified=True
            self.known_hash=self.layout['sha256']==self.sha
        except Exception:
            self.close()
            raise
    def read(self,rva,n):
        if rva<0 or n<0 or n>4*1024*1024 or rva+n>self.size: raise ValueError('Read outside module')
        return self.read_va(self.base+rva,n)
    def read_va(self,va,n):
        # Only registered module fields are translated; heap objects and their
        # member offsets remain untouched. The item singleton includes a header.
        if getattr(self,'layout',None):
            rva=va-self.base
            for old,new in self.layout['rvas'].items():
                old=int(old,16);width=0x100 if old==0x1026a600 else 1
                if old<=rva<old+width:
                    va=self.base+int(new,16)+(rva-old);break
        if not 0x10000<=va<va+n<0x800000000000 or not 0<n<=4*1024*1024:raise ValueError('Invalid memory range')
        b=c.create_string_buffer(n); got=c.c_size_t()
        if not self.k.ReadProcessMemory(self.h,va,b,n,c.byref(got)) or got.value!=n: raise c.WinError(c.get_last_error())
        return b.raw

    def rva(self,old):
        return int(self.layout['rvas'].get(hex(old),hex(old)),16)

    def close(self):
        self.k.CloseHandle(self.h)
