import json
import math
from pathlib import Path
import struct
import time

from .client import Live

from .kinds import CUBE_KINDS, cube_appearance, is_hidden_cube

class CubeSource:
    def __init__(self, catalogue=None, *, required_name=None):
        self.required_names = ((required_name,) if isinstance(required_name, str)
                               else tuple(required_name or ()))
        self.live = Live()
        self.cube_scan = None
        self.scanned_cubes = False
        self.camera_handle = None
        self.camera_retry_at = 0
        try:
            for address, signature in self.live.layout['signatures']:
                address=int(address,16)
                expected = bytes.fromhex(signature)
                if self.live.read(address, len(expected)) != expected:
                    raise ValueError("클라이언트 버전 확인 실패")
            if catalogue is None:
                catalogue = json.loads(Path(__file__).with_name("catalogue.json").read_text(encoding="utf-8"))
            if catalogue["disk_sha256"] not in {self.live.sha,"c997a92eda3e4281a8fdd7a6a007b99da96d1869af52b5a657a36bc0ec8e7988"}:
                raise ValueError("큐브 목록 버전 불일치")
            self.types = {row["table_id"]: row for row in catalogue["rows"]
                          if is_hidden_cube(row)}
        except Exception:
            self.close()
            raise

    def close(self):
        self.live.close()

    def actor_name(self, actor):
        read = self.live.read_va
        try:
            identity, = struct.unpack('<Q', read(actor + 0x2728, 8))
            record, = struct.unpack('<Q', read(identity, 8))
            field = record + 0x28
            header = read(field, 16)
            data, length, capacity = struct.unpack('<Qii', header)
            if not 2 <= length <= capacity <= 128:
                return None
            raw = read(data, length * 2)
            text = raw.decode('utf-16le')
            if (text[-1] != '\0' or not text[:-1].isprintable() or header != read(field, 16)
                    or read(identity, 8) != struct.pack('<Q', record)
                    or read(actor + 0x2728, 8) != struct.pack('<Q', identity)):
                return None
            return text[:-1]
        except (OSError, ValueError):
            return None

    def camera_heading(self):
        live = self.live
        vtable = live.base + live.rva(0xE401060)
        try:
            chunks = struct.unpack("<Q", live.read(0xFBEA850, 8))[0]
            count = struct.unpack("<i", live.read(0xFBEA864, 4))[0]
            if not 0 < count <= 2_000_000:
                return None

            def chunk(index):
                return struct.unpack("<Q", live.read_va(chunks + (index >> 16) * 8, 8))[0]

            def read_heading(actor):
                table, flags = struct.unpack("<QI", live.read_va(actor, 12))
                if table != vtable or flags & 0x10:
                    return None
                pitch, yaw, roll = struct.unpack("<ddd", live.read_va(actor + 0x238, 24))
                if all(math.isfinite(v) and abs(v) <= 360 for v in (pitch, yaw, roll)):
                    return (yaw + 90) % 360
                return None

            if self.camera_handle:
                index, serial = self.camera_handle
                if index < count:
                    entry = chunk(index) + (index & 65535) * 24
                    actor, flags, actual = struct.unpack("<QI4xi4x", live.read_va(entry, 24))
                    if actor and actual == serial and not flags & 0x30200000:
                        heading = read_heading(actor)
                        if heading is not None:
                            return heading
                self.camera_handle = None

            now = time.monotonic()
            if now < self.camera_retry_at:
                return None
            self.camera_retry_at = now + 5
            for first in range(0, count, 65536):
                entries = live.read_va(chunk(first), min(65536, count-first) * 24)
                for offset, (actor, flags, serial) in enumerate(struct.iter_unpack("<QI4xi4x", entries)):
                    if not actor or flags & 0x30200000:
                        continue
                    try:
                        heading = read_heading(actor)
                    except (OSError, ValueError):
                        continue
                    if heading is not None:
                        self.camera_handle = first + offset, serial
                        return heading
        except (OSError, ValueError):
            self.camera_handle = None
        return None

    def sample(self):
        self.scanned_cubes = False
        try:
            return self._sample()
        except (OSError, ValueError, RuntimeError):
            self.cube_scan = None
            raise

    def _sample(self):
        live = self.live
        read = live.read_va

        def pointer(address):
            return struct.unpack("<Q", read(address, 8))[0]

        chunks = pointer(live.base + 0xFBEA850)
        number = struct.unpack("<i", live.read(0xFBEA864, 4))[0]

        def resolve(handle):
            index, serial = struct.unpack("<ii", handle)
            if not 0 <= index < number or serial <= 0:
                return None
            item = pointer(chunks + (index >> 16) * 8) + (index & 65535) * 24
            actor, flags, actual = struct.unpack("<QI4xi4x", read(item, 24))
            return actor if serial == actual and not flags & 0x30200000 else None

        def point(address):
            xyz = struct.unpack("<ddd", read(address, 24))
            if not all(math.isfinite(value) for value in xyz):
                raise ValueError("좌표 형식 오류")
            return tuple(value / 100 for value in xyz)

        root_handle = live.read(0x102B5B10, 8)
        root = resolve(root_handle)
        if not root:
            raise ValueError("지역 입장 대기")
        context = pointer(root + 0x430)
        manager = pointer(context + 0x88)
        own_handle = read(manager + 0x48, 8)
        own = resolve(own_handle)
        if not own:
            raise ValueError("캐릭터 입장 대기")
        if self.required_names:
            actor_name = self.actor_name(own)
            if actor_name not in self.required_names:
                names = "/".join(self.required_names)
                raise PermissionError(f"{names} 캐릭터 접속 대기")
        position = point(pointer(own + 0x1C0) + 0x290)
        zone = struct.unpack("<i", read(context + 0x708, 4))[0]
        world = (root_handle, context, manager, own_handle, zone)
        now = time.monotonic()
        cached = self.cube_scan
        if cached is not None and cached[0] == world and now < cached[1]:
            return zone, position, cached[2]

        cubes = self._scan_cubes(manager, read, pointer, resolve, point)
        if (live.read(0x102B5B10, 8) != root_handle
                or pointer(root + 0x430) != context
                or pointer(context + 0x88) != manager
                or read(manager + 0x48, 8) != own_handle
                or struct.unpack("<i", read(context + 0x708, 4))[0] != zone):
            raise ValueError("지역 전환 중")
        self.cube_scan = (world, time.monotonic() + 0.5, cubes)
        self.scanned_cubes = True
        return zone, position, cubes

    def _scan_cubes(self, manager, read, pointer, resolve, point):
        header = read(manager + 0x190, 0x30)
        data, count, capacity = struct.unpack_from("<Qii", header)
        bit_pointer = struct.unpack_from("<Q", header, 0x20)[0]
        if not 0 <= count <= capacity <= 100000 or (not bit_pointer and count > 128):
            raise ValueError("큐브 목록 갱신 중")
        if not count:
            return []
        flags = read(bit_pointer, (count + 31) // 32 * 4) if bit_pointer else header[16:32]
        entries = read(data, count * 0x28)
        cubes = []
        for index in range(count):
            if not flags[index // 8] & (1 << (index % 8)):
                continue
            offset = index * 0x28 + 0x18
            try:
                actor = resolve(entries[offset:offset + 8])
                if not actor:
                    continue
                info = pointer(actor + 0x590)
                instance_id, table_id = struct.unpack("<I36xI", read(info, 44))
                row = self.types.get(table_id)
                if row is None:
                    continue
                label, color = cube_appearance(row)
                cubes.append((instance_id, label, color, point(pointer(actor + 0x580) + 0x20)))
            except (OSError, ValueError):
                continue
        return cubes
