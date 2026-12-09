"""Read the preset number displayed by the current client HUD."""
import re
import struct
import time

from hidden_cube_radar.client import Live


BUILD = "c997a92eda3e4281a8fdd7a6a007b99da96d1869af52b5a657a36bc0ec8e7988"
HUD_VTABLE = 0xE880F48
USER_INFO_VTABLE = 0xE887470
QUICKSLOT_SKILL_VTABLE = 0xE902F00
OBJECT_CHUNKS = 0xFBEA850
OBJECT_COUNT = 0xFBEA864
OBJECT = struct.Struct("<QI4xi4x")
EFFECT_LIST = 0xE72FA00
EFFECT_ICON = 0xE72ED60
VISIBLE = (0, 3, 4)


class PresetHUDSource:
    def __init__(self):
        self.live = Live()
        if not self.live.layout:
            self.live.close()
            raise ValueError("프리셋 HUD 지원 빌드 불일치")
        self.handles = []
        self.preset_search_at = 0
        self.shield_handles = []
        self.shield_search_at = 0
        self.toggle_handles = []
        self.toggle_owner = None
        self.toggle_search_at = 0

    def skill_toggles(self, owner):
        from packetcore.skill_toggles import SKILLS

        if self.own_handle() != owner:
            return {}
        if owner != self.toggle_owner:
            self.toggle_owner = owner
            self.toggle_handles = []
            self.toggle_search_at = 0
        now = time.monotonic()
        if not self.toggle_handles and now >= self.toggle_search_at:
            self.toggle_search_at = now + 2
            self.toggle_handles = list(self.widgets(QUICKSLOT_SKILL_VTABLE))
        read = self.live.read_va
        found = {}
        valid = []
        for handle in self.toggle_handles:
            try:
                slot = self.widget(handle, QUICKSLOT_SKILL_VTABLE)
                if not slot:
                    continue
                valid.append(handle)
                if not self.visible(slot):
                    continue
                identity = read(slot + 0x430, 4)
                code, = struct.unpack('<I', identity)
                if code not in SKILLS:
                    continue
                value = read(slot + 0x8FB, 1)[0]
                if value in (0, 1) and identity == read(slot + 0x430, 4):
                    found.setdefault(code, set()).add(bool(value))
            except (OSError, ValueError):
                continue
        self.toggle_handles = valid
        if self.own_handle() != owner:
            return {}
        return {code: next(iter(values)) for code, values in found.items() if len(values) == 1}

    def pointer(self, address):
        return struct.unpack("<Q", self.live.read_va(address, 8))[0]

    def close(self):
        self.live.close()

    def widgets(self, vtable=HUD_VTABLE):
        live = self.live
        chunks = self.pointer(live.base + OBJECT_CHUNKS)
        count = struct.unpack("<i", live.read(OBJECT_COUNT, 4))[0]
        if not 0 < count < 2_000_000:
            raise ValueError("클라이언트 객체 목록 대기")
        for i in range(0, count, 65536):
            start = self.pointer(chunks + 8 * (i >> 16))
            rows = live.read_va(start, min(count - i, 65536) * OBJECT.size)
            for j, (actor, flags, serial) in enumerate(OBJECT.iter_unpack(rows)):
                if not actor or serial <= 0 or flags & 0x70200000:
                    continue
                try:
                    if self.pointer(actor) == live.base + live.rva(vtable):
                        yield start + j * OBJECT.size, actor, serial
                except OSError:
                    continue

    def own_handle(self):
        live = self.live
        handle = live.read(0x102B5B10, 8)
        index, serial = struct.unpack("<ii", handle)
        count = struct.unpack("<i", live.read(0xFBEA864, 4))[0]
        if not 0 <= index < count or serial <= 0:
            raise ValueError("캐릭터 입장 대기")
        chunks = self.pointer(live.base + 0xFBEA850)
        chunk = self.pointer(chunks + 8 * (index >> 16))
        ptr, flags, actual = OBJECT.unpack(live.read_va(chunk + (index & 65535)*24, 24))
        if not ptr or flags & 0x30200000 or actual != serial:
            raise ValueError("캐릭터 입장 대기")
        context = self.pointer(ptr + 0x430)
        manager = self.pointer(context + 0x88)
        own = live.read_va(manager + 0x48, 8)
        if struct.unpack_from("<i", own, 4)[0] <= 0:
            raise ValueError("캐릭터 입장 대기")
        return own

    def widget(self, handle, vtable):
        entry, actor, serial = handle
        current, flags, actual = OBJECT.unpack(self.live.read_va(entry, OBJECT.size))
        if current == actor and actual == serial and not flags & 0x70200000:
            if self.pointer(actor) == self.live.base + self.live.rva(vtable):
                return actor
        return None

    def visible(self, obj):
        return self.live.read_va(obj + 0xE4, 1)[0] in VISIBLE

    def read_list(self, obj):
        if not obj or self.pointer(obj) != self.live.base + self.live.rva(EFFECT_LIST):
            return None
        if not self.visible(obj):
            return ()
        tree = self.pointer(obj + 0x268)
        panel = self.pointer(tree + 0x30) if tree else None
        if not panel:
            return None
        if not self.visible(panel):
            return ()
        read = self.live.read_va
        ptr, count, capacity = struct.unpack("<Qii", read(panel + 0x188, 16))
        if not 0 <= count <= capacity <= 128 or (count and not ptr):
            return None
        if not count:
            return ()
        slots = read(ptr, count * 8)
        codes = []
        for slot, in struct.iter_unpack("<Q", slots):
            parent, icon = struct.unpack("<QQ", read(slot + 0x28, 16))
            if parent != panel or not icon:
                return None
            if not self.visible(icon):
                continue
            if self.pointer(icon) != self.live.base + self.live.rva(EFFECT_ICON):
                return None
            data = self.pointer(icon + 0x3C8)
            code = struct.unpack("<I", read(data + 0x20, 4))[0] if data else 0
            if not code:
                return None
            codes.append(code)
        if read(panel + 0x188, 16) != struct.pack("<Qii", ptr, count, capacity) or slots != read(ptr, count * 8):
            return None
        return tuple(codes)

    def read_widget(self, handle):
        live = self.live
        entry, actor, serial = handle
        current, flags, actual = OBJECT.unpack(live.read_va(entry, OBJECT.size))
        if current != actor or actual != serial or flags & 0x70200000:
            return None
        if self.pointer(actor) != live.base + live.rva(HUD_VTABLE):
            return None
        widget = self.pointer(actor + 0x410)
        if not widget:
            return None
        text_data = self.pointer(widget + 0x1B0)
        if not text_data:
            return None
        data, length, capacity = struct.unpack("<Qii", live.read_va(text_data + 0x10, 16))
        if length != 2 or not 2 <= capacity <= 16:
            return None
        text = live.read_va(data, 4).decode("utf-16-le")
        if text[0] not in "12345" or text[1] != "\0":
            return None
        return int(text[0])

    def sample(self):
        for search in (False, True):
            if search:
                if time.monotonic() < self.preset_search_at:
                    break
                self.handles = list(self.widgets())
                self.preset_search_at = time.monotonic() + 2
            values = set()
            for handle in self.handles:
                try:
                    value = self.read_widget(handle)
                    if value is not None:
                        values.add(value)
                except (OSError, UnicodeError):
                    continue
            if len(values) == 1:
                return values.pop()
            if values:
                break
        raise ValueError("활성 프리셋 HUD 번호 확인 대기")


    def own_shield(self):
        read = self.live.read_va
        for search in (False, True):
            if search:
                now = time.monotonic()
                if now < self.shield_search_at:
                    break
                self.shield_search_at = now + 2
                self.shield_handles = list(self.widgets(USER_INFO_VTABLE))
            amounts = set()
            for entry, actor, serial in self.shield_handles:
                try:
                    current, flags, actual = OBJECT.unpack(read(entry, OBJECT.size))
                    if current != actor or serial != actual or flags & 0x70200000:
                        continue
                    if self.pointer(actor) != self.live.base + self.live.rva(USER_INFO_VTABLE):
                        continue
                    text, _, _, _, _, bar = struct.unpack("<6Q", read(actor + 0x658, 48))
                    if not text or not bar:
                        continue
                    visibility = (read(text + 0xE4, 1), read(bar + 0xE4, 1))
                    if all(value in (b"\x01", b"\x02") for value in visibility):
                        amounts.add(0)
                        continue
                    if not all(value in (b"\x00", b"\x03", b"\x04") for value in visibility):
                        continue
                    data = self.pointer(text + 0x1B0)
                    if not data:
                        continue
                    ptr, length, capacity = struct.unpack("<Qii", read(data + 0x10, 16))
                    if not 1 < length <= capacity <= 128:
                        continue
                    label = read(ptr, length * 2).decode("utf-16-le").rstrip("\0")
                    match = re.fullmatch(r"\(\+([0-9,]+)\)", label)
                    if match and visibility == (read(text + 0xE4, 1), read(bar + 0xE4, 1)):
                        amounts.add(int(match[1].replace(",", "")))
                except (OSError, UnicodeError, ValueError):
                    continue
            if len(amounts) == 1:
                return amounts.pop()
            if amounts:
                break
        return None

    def quickslots(self):
        slots, _, _ = self.slot_snapshot()
        return slots

    def slot_snapshot(self):
        """Read registered skills and items from the same client context."""
        from packetcore.consumables import SLOT_IDS as ITEM_SLOTS
        live = self.live
        read = live.read_va
        chunks = self.pointer(live.base + OBJECT_CHUNKS)
        count = struct.unpack("<i", live.read(OBJECT_COUNT, 4))[0]
        root_handle = live.read(0x102B5B10, 8)
        index, serial = struct.unpack("<ii", root_handle)
        if not 0 <= index < count < 2_000_000 or serial <= 0:
            raise ValueError("캐릭터 입장 대기")
        chunk = self.pointer(chunks + 8 * (index >> 16))
        root, flags, actual = OBJECT.unpack(read(chunk + (index & 65535) * OBJECT.size, OBJECT.size))
        if not root or serial != actual or flags & 0x30200000:
            raise ValueError("캐릭터 입장 대기")
        context = self.pointer(root + 0x430)
        manager = self.pointer(context + 0x88)
        own_handle = read(manager + 0x48, 8)
        if struct.unpack_from("<i", own_handle, 4)[0] <= 0:
            raise ValueError("캐릭터 입장 대기")
        def read_map(offset, stride, key, decode, allowed):
            address = context + offset
            header = read(address, 0x30)
            entries, size, capacity = struct.unpack_from("<Qii", header)
            bits = struct.unpack_from("<Q", header, 0x20)[0]
            if not entries or not 0 < size <= capacity <= 128:
                raise ValueError("퀵슬롯 배치 갱신 중")
            valid = read(bits, (size + 31) // 32 * 4) if bits else header[16:32]
            rows = read(entries, size * stride)
            slots = {}
            for index in range(size):
                if not valid[index // 8] & (1 << (index % 8)):
                    continue
                row = index * stride
                slot = key(rows, row)
                if allowed is not None and slot not in allowed:
                    continue
                if slot in slots:
                    raise ValueError("퀵슬롯 배치 갱신 중")
                slots[slot] = decode(rows, row)
            if (header != read(address, 0x30) or rows != read(entries, size * stride)
                    or (bits and valid != read(bits, len(valid)))):
                raise ValueError("퀵슬롯 배치 갱신 중")
            return slots

        skills = read_map(0x1238, 56, lambda rows, row: rows[row],
                          lambda rows, row: struct.unpack_from("<4I", rows, row + 16), None)
        items = read_map(0x1148, 56, lambda rows, row: rows[row],
                         lambda rows, row: struct.unpack_from("<I", rows, row + 24)[0], ITEM_SLOTS)
        from packetcore.skill_inventory import canonical
        registered = {canonical(code) for codes in skills.values() for code in codes if code}
        def read_level(rows, row):
            code, value = struct.unpack_from("<I4xQ", rows, row)
            if not value:
                return 0
            current, level = struct.unpack("<IB", read(value, 5))
            return level if current == code else 0

        try:
            levels = read_map(0xE48, 32, lambda rows, row: struct.unpack_from("<I", rows, row)[0],
                              read_level, registered)
        except (OSError, ValueError):
            levels = None
        if levels is not None:
            levels = {code: level for code, level in levels.items() if 0 < level <= 100}
        if (not skills or root_handle != live.read(0x102B5B10, 8)
                or context != self.pointer(root + 0x430)
                or manager != self.pointer(context + 0x88)
                or own_handle != read(manager + 0x48, 8)):
            raise ValueError("퀵슬롯 배치 갱신 중")
        return skills, {slot: items.get(slot, 0) for slot in ITEM_SLOTS}, levels


if __name__ == "__main__":
    source = PresetHUDSource()
    try:
        print("HUD preset:", source.sample())
        print("Own HUD shield:", source.own_shield())
        skills, items, levels = source.slot_snapshot()
        print("Skill slots:", skills)
        print("Consumable slots:", items)
        print("Registered skill levels:", levels)
    finally:
        source.close()
