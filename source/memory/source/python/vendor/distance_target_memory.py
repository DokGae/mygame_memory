"""Read the live selected target and local actor geometry."""
import math
import struct
import ctypes
import time
from functools import lru_cache

from hidden_cube_radar.cube_source import CubeSource
from packetcore.distance_geometry import display_meters, surface_distance


@lru_cache(maxsize=1)
def _qpc_function():
    query = ctypes.WinDLL('kernel32', use_last_error=True).QueryPerformanceCounter
    query.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
    query.restype = ctypes.c_int
    return query


def _counter_ticks():
    value = ctypes.c_longlong()
    if not _qpc_function()(ctypes.byref(value)):
        raise ctypes.WinError(ctypes.get_last_error())
    return value.value


def _effect_clock(live):
    """Mirror this verified build's HUD clock (RVA 0x9CC9710).

    The game maps QPC to server ticks; its clock is not PC UTC. Keep tick
    subtraction integral, then map remaining seconds onto our display clock.
    Evidence: build/buff-memory-clock/evidence.json and manifest.json.
    """
    mode = live.read(0x102B7440, 1)
    state = live.read(0x10062970, 0x88)
    offset = struct.unpack_from('<q', state)[0]
    last = struct.unpack_from('<q', state, 0x80)[0]
    scale_raw = live.read(0x10158778, 8)
    scale, = struct.unpack('<d', scale_raw)
    if not offset or not math.isfinite(scale) or not 0 < scale <= 1:
        raise ValueError('버프 게임 시각 동기화 대기')
    counter = _counter_ticks()
    observed = time.time()
    ticks = math.floor((counter * scale + 16777216.0) * 10000000.0 + .5) + offset
    if mode != b'\0':
        ticks = max(ticks, last)
    if (live.read(0x10062970, 8) != state[:8]
            or live.read(0x102B7440, 1) != mode
            or live.read(0x10158778, 8) != scale_raw):
        raise ValueError('버프 게임 시각 변경 중')
    if not 631355968000000000 <= ticks <= 721355968000000000:
        raise ValueError('버프 게임 시각 형식 오류')
    return ticks, observed


class DistanceSource(CubeSource):
    def sample(self, expected_target=None):
        own, target, _, _, _, _ = self._sample(expected_target)
        if target is None:
            raise ValueError("선택 대상 동기화 대기")
        return own, target

    def sample_status(self, expected_target=None):
        return self._sample(expected_target, include_hp=True)

    def sample_world(self):
        return self._sample(None, include_hp=True, include_identity=True)

    def _sample(self, expected_target, include_hp=False, include_identity=False):
        live = self.live
        read = live.read_va

        def pointer(address):
            return struct.unpack("<Q", read(address, 8))[0]

        chunks = pointer(live.base + 0xFBEA850)
        count = struct.unpack("<i", live.read(0xFBEA864, 4))[0]

        def resolve(handle):
            index, serial = struct.unpack("<ii", handle)
            if not 0 <= index < count or serial <= 0:
                return None
            chunk = pointer(chunks + 8 * (index >> 16))
            actor, flags, actual = struct.unpack("<QI4xi4x", read(chunk + 24 * (index & 65535), 24))
            return actor if actor and serial == actual and not flags & 0x30200000 else None

        def position(actor):
            values = struct.unpack("<ddd", read(pointer(actor + 0x1C0) + 0x290, 24))
            if not all(math.isfinite(value) for value in values):
                raise ValueError("좌표 형식 오류")
            return values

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
        descriptor = read(context + 0xF38, 24)
        actor_id = struct.unpack_from("<I", descriptor, 8)[0]
        target_handle = None
        target = None
        allow_target = actor_id and (include_identity or actor_id == expected_target
                                     or (expected_target is None and not include_hp))
        if allow_target:
            entries, size = struct.unpack("<Qi", read(manager + 0x2D0, 12))
            if entries and 0 < size <= 100000:
                rows = read(entries, size * 40)
                targets = {}
                for offset in range(0, len(rows), 40):
                    row = rows[offset:offset + 40]
                    if row[0] == descriptor[0] and row[8:17] == descriptor[8:17]:
                        actor = resolve(row[24:32])
                        if actor and actor != own:
                            targets[actor] = row[24:32]
                if len(targets) == 1:
                    target, target_handle = next(iter(targets.items()))
        own_hp = self.actor_hp(own) if include_hp else None
        target_hp = self.actor_hp(target) if include_hp and target else None
        own_effects = self.actor_effects(own) if include_hp else None
        target_effects = self.actor_effects(target) if include_hp and target else None
        target_mob = self.actor_mob_code(target, actor_id) if include_identity and target else None
        own_cooldowns = self.skill_cooldowns(context) if include_identity else None
        darkstrike = self.darkstrike_active(own_effects) if include_identity else None
        own_name = self.actor_name(own) if include_identity else None
        if include_identity:
            from memory_consumables import item_cooldowns
            from memory_charge_state import read_memory_charges
            from memory_recovery_state import read_recovery_updates
            self.memory_item_ends = item_cooldowns(live, context)
            self.memory_charges = read_memory_charges(live, context)
            self.memory_recovery_updates = read_recovery_updates(live, context)
        try:
            own_xyz = position(own)
            target_xyz = position(target) if target else None
        except (OSError, ValueError):
            if not include_hp:
                raise
            own_xyz = target_xyz = None
        if (root_handle != live.read(0x102B5B10, 8)
                or context != pointer(root + 0x430)
                or manager != pointer(context + 0x88)
                or own_handle != read(manager + 0x48, 8)
                or resolve(own_handle) != own):
            raise ValueError("캐릭터 또는 지역 변경 중")
        if (descriptor != read(context + 0xF38, 24)
                or (target_handle is not None and resolve(target_handle) != target)):
            if include_identity:
                return own_xyz, None, own_hp, None, own_effects, None, own_handle, None, own_cooldowns, darkstrike, own_name, None
            if include_hp:
                return own_xyz, None, own_hp, None, own_effects, None
            raise ValueError("선택 대상 또는 지역 변경 중")
        if include_identity:
            return (own_xyz, target_xyz, own_hp, target_hp, own_effects, target_effects,
                    own_handle, (actor_id, target_handle) if target else None, own_cooldowns, darkstrike, own_name, target_mob)
        return own_xyz, target_xyz, own_hp, target_hp, own_effects, target_effects

    def actor_mob_code(self, actor, expected_id):
        read = self.live.read_va
        try:
            descriptor, = struct.unpack('<Q', read(actor + 0x2748, 8))
            actor_id, mob_code = struct.unpack('<II', read(descriptor, 8))
            if actor_id == expected_id and mob_code:
                return mob_code
        except (OSError, ValueError):
            pass
        return None

    @staticmethod
    def darkstrike_active(effects):
        if effects is None:
            return None
        ends = [e.get('buff_expires_at') for e in effects.values() if e['code'] == 183300071]
        if any(end is None or not math.isfinite(end) for end in ends):
            return None
        return any(end > time.time() for end in ends)

    def skill_cooldowns(self, context):
        """Read the local skill system's group durations and remaining ticks."""
        read = self.live.read_va
        try:
            system, = struct.unpack('<Q', read(context + 0xA8, 8))
            address = system + 0x1B8
            header = read(address, 0x38)
            entries, size, capacity = struct.unpack_from('<Qii', header)
            flags, = struct.unpack_from('<Q', header, 0x20)
            if not 0 <= size <= capacity <= 4096 or (size and not entries) or (size > 128 and not flags):
                return None
            if not size:
                return {}
            flags_size = (size + 31) // 32 * 4
            bits = read(flags, flags_size) if flags else header[16:32]
            rows = read(entries, size * 40)
            cooldowns = {}
            for index in range(size):
                if not bits[index // 8] & (1 << (index % 8)):
                    continue
                group, total, remaining = struct.unpack_from('<I4xqq', rows, index * 40)
                if not group or group in cooldowns or not 0 <= remaining <= total <= 0xFFFFFFFF * 10000:
                    return None
                cooldowns[group] = (total / 10000, remaining / 10000)
            if (header != read(address, 0x38) or (flags and bits != read(flags, flags_size))
                    or system != struct.unpack('<Q', read(context + 0xA8, 8))[0]):
                return None
            return cooldowns
        except (OSError, ValueError):
            return None


    def actor_effects(self, actor):
        """Read active instances using the same remaining-time clock as the HUD."""
        read = self.live.read_va
        address = actor + 0x2928
        try:
            header = read(address, 0x50)
            entries, size, capacity = struct.unpack_from("<Qii", header)
            flags = struct.unpack_from("<Q", header, 0x20)[0]
            if not 0 <= size <= capacity <= 2048 or (size and not entries) or (not flags and size > 128):
                return None
            bits = read(flags, (size + 31) // 32 * 4) if flags and size else header[16:32]
            rows = read(entries, size * 64) if size else b""
            effects = {}
            clock = None
            for index in range(size):
                if not bits[index // 8] & (1 << (index % 8)):
                    continue
                key, value = struct.unpack_from("<I4xQ", rows, index * 64 + 32)
                if not value or not key:
                    return None
                raw = read(value + 0x20, 0x2C)
                instance, _, code, _, duration, expiry = struct.unpack_from("<IIIIqq", raw)
                if key != instance or not code or duration < -1 or key in effects:
                    return None
                raw_end = (expiry - 621355968000000000) / 10000000 if duration > 0 else None
                if raw_end is not None and not 1_000_000_000 <= raw_end <= 10_000_000_000:
                    return None
                end = None
                if duration > 0:
                    if clock is None:
                        clock = _effect_clock(self.live)
                    game_ticks, observed = clock
                    end = observed + max(0, expiry - game_ticks) / 10000000
                effects[key] = dict(instance_id=key, code=code, duration_ms=duration,
                                    expires_at_ms=round(raw_end * 1000) if raw_end is not None else 0,
                                    buff_expires_at=end,
                                    buff_started_at=end - duration / 1000 if end is not None else None)
            if header != read(address, 0x50) or (flags and size and bits != read(flags, len(bits))):
                return None
            return effects
        except (OSError, ValueError):
            return None


    def actor_hp(self, actor):
        read = self.live.read_va

        def pointer(address):
            return struct.unpack("<Q", read(address, 8))[0]

        try:
            resource = pointer(actor + 0x2738)
            if not resource:
                return None
            address = resource + 0xB0
            header = read(address, 0x54)
            entries, size = struct.unpack_from("<Qi", header, 8)
            free = struct.unpack_from("<i", header, 0x3C)[0]
            bucket_count = struct.unpack_from("<i", header, 0x50)[0]
            if (not entries or not 0 <= free < size <= 256
                    or not 0 < bucket_count <= 256 or bucket_count & (bucket_count - 1)):
                return None
            buckets = struct.unpack_from("<Q", header, 0x48)[0] or address + 0x40
            table = read(buckets, bucket_count * 4)
            rows = read(entries, size * 24)
            values = {}
            for key in (1, 9):
                index = struct.unpack_from("<i", table, 4 * (key & (bucket_count - 1)))[0]
                for _ in range(size):
                    if not 0 <= index < size:
                        break
                    offset = index * 24
                    if rows[offset] == key:
                        values[key] = struct.unpack_from("<q", rows, offset + 8)[0]
                        break
                    index = struct.unpack_from("<i", rows, offset + 16)[0]
            hp, maximum = values.get(1), values.get(9)
            if (hp is not None and maximum is not None and 0 <= hp <= maximum <= 10**12 and maximum
                    and header == read(address, 0x54) and resource == pointer(actor + 0x2738)):
                return hp, maximum
        except (OSError, ValueError):
            return None
        return None


if __name__ == "__main__":
    source = DistanceSource()
    try:
        own, target = source.sample()
        print("Center distance:", round(math.dist(own, target) / 100, 2))
        gap, _ = surface_distance(own, target, 40, 110, 40, 110)
        print("Standard player display:", display_meters(gap))
    finally:
        source.close()
