"""Build-bound local-player reads only; independent of selected combat targets."""
import math
import struct
from .memory_config import EXPECTED
from .memory_config import PLAYER_OFFSETS

def player_state(live):
    if live.sha!=EXPECTED:raise ValueError('지원하지 않는 게임 빌드')
    o=PLAYER_OFFSETS
    read=live.read_va;ptr=lambda a:struct.unpack('<Q',read(a,8))[0]
    chunks=struct.unpack('<Q',live.read(0xfbea850,8))[0]
    count=struct.unpack('<i',live.read(0xfbea864,4))[0]
    if not 0<count<=2000000:raise ValueError('플레이어 객체 목록 오류')
    def resolve(handle):
        index,serial=struct.unpack('<ii',handle)
        if not 0<=index<count or serial<=0:raise ValueError('플레이어 핸들 변경')
        row=read(ptr(chunks+(index>>16)*8)+(index&65535)*24,24)
        actor,flags,actual=struct.unpack('<QI4xi4x',row)
        if not actor or serial!=actual or flags&0x30200000:raise ValueError('플레이어 객체 변경')
        return actor
    root_handle=live.read(0x102b5b10,8);root=resolve(root_handle)
    context=ptr(root+o['context']);manager=ptr(context+o['manager'])
    own_handle=read(manager+o['own_handle'],8);own=resolve(own_handle);component=ptr(own+o['component']);controller=ptr(own+o['controller'])
    head=read(controller,0x20);vtable,flags,index=struct.unpack_from('<QIi',head)
    controller_vtable=int((getattr(live,'layout',None) or {}).get('controller_vtable','0xeb61878'),16)
    if vtable!=live.base+controller_vtable or flags&0x70200010 or not 0<=index<count:raise ValueError('플레이어 컨트롤러 변경')
    entry=ptr(chunks+(index>>16)*8)+(index&65535)*24;row=read(entry,24)
    if struct.unpack_from('<Q',row)[0]!=controller or struct.unpack_from('<i',row,16)[0]<=0 or struct.unpack_from('<I',row,8)[0]&0x70200000:raise ValueError('플레이어 컨트롤러 객체 변경')
    position=struct.unpack('<ddd',read(component+o['position'],24))
    camera=ptr(controller+o['camera']);yaw=struct.unpack('<d',read(camera+o['yaw'],8))[0]
    pitch=struct.unpack('<d',read(camera+o['pitch'],8))[0]
    cursor=bool(read(controller+o['cursor'],1)[0]&1)
    mounted=None;mount_detail='탑승 레이아웃 없음'
    mount_layout=(getattr(live,'layout',None) or {}).get('mount')
    if mount_layout:
        try:
            mesh=ptr(own+int(mount_layout['ride_mesh_offset'],16))
            mesh_header=read(mesh,16);mesh_vtable,mesh_flags,mesh_index=struct.unpack('<QIi',mesh_header)
            if mesh_vtable!=live.base+int(mount_layout['ride_mesh_vtable'],16) or mesh_flags&0x70200010 or not 0<=mesh_index<count:
                raise ValueError('탑승 메쉬 객체 변경')
            mesh_entry=ptr(chunks+(mesh_index>>16)*8)+(mesh_index&65535)*24
            mesh_row=read(mesh_entry,24)
            if struct.unpack_from('<Q',mesh_row)[0]!=mesh or struct.unpack_from('<i',mesh_row,16)[0]<=0 or struct.unpack_from('<I',mesh_row,8)[0]&0x70200000:
                raise ValueError('탑승 메쉬 등록 변경')
            active=read(own+int(mount_layout['active_offset'],16),1)[0]
            hidden=bool(read(mesh+int(mount_layout['hidden_offset'],16),1)[0]&mount_layout['hidden_mask'])
            mount_detail=f'active={active}, hidden={hidden}'
            if active in (0,1) and bool(active)!=hidden:
                if (mesh==ptr(own+int(mount_layout['ride_mesh_offset'],16)) and mesh_header==read(mesh,16)
                        and mesh_row==read(mesh_entry,24) and active==read(own+int(mount_layout['active_offset'],16),1)[0]
                        and hidden==bool(read(mesh+int(mount_layout['hidden_offset'],16),1)[0]&mount_layout['hidden_mask'])):
                    mounted=bool(active)
        except (OSError,ValueError,struct.error) as exc:mount_detail=str(exc)
    if not all(math.isfinite(v) for v in (*position,yaw,pitch)) or max(abs(yaw),abs(pitch))>36000:raise ValueError('좌표/카메라 값 오류')
    if (root_handle!=live.read(0x102b5b10,8) or context!=ptr(root+o['context']) or manager!=ptr(context+o['manager'])
            or own_handle!=read(manager+o['own_handle'],8) or own!=resolve(own_handle)
            or component!=ptr(own+o['component']) or controller!=ptr(own+o['controller']) or row!=read(entry,24)):
        raise ValueError('플레이어 상태 변경 중')
    return {'owner':{'actor':hex(own),'position':position},'yaw':yaw,'pitch':pitch,'cursor':cursor,'mounted':mounted,'mount_detail':mount_detail}
