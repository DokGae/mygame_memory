"""Verified client item cooldown groups, read without packet-use estimates."""
import struct


def item_cooldowns(live, context):
    from distance_target_memory import _effect_clock
    read = live.read_va
    def pointer(address):return struct.unpack('<Q', read(address, 8))[0]
    try:
        system = pointer(context + 0xA0)
        address = system + 0x110
        header = read(address, 0x50)
        entries, size, capacity = struct.unpack_from('<Qii', header)
        flags = struct.unpack_from('<Q', header, 0x20)[0]
        if not 0 <= size <= capacity <= 256 or (size and not entries) or (size > 128 and not flags):return None
        bits = read(flags, (size + 31)//32*4) if flags and size else header[16:32]
        rows = read(entries, size*32) if size else b''
        groups = {}
        ticks, observed = _effect_clock(live)
        for index in range(size):
            if not bits[index//8] & (1 << (index%8)):continue
            row = rows[index*32:(index+1)*32]
            key = row[0]
            expiry, total = struct.unpack_from('<qq', row, 8)
            if not key or key in groups or not 0 <= total <= 864000000000:return None
            groups[key] = observed + max(0, expiry-ticks)/10000000
        # Item metadata singleton used by the game's quickslot cooldown getter.
        table = live.base + 0x1026A600
        table_header = read(table+0x60, 0x60)
        data, count = struct.unpack_from('<Qi', table_header)
        mappings = struct.unpack_from('<Q', table_header, 0x10)[0]
        bucket_count = struct.unpack_from('<i', table_header, 0x58)[0]
        buckets = struct.unpack_from('<Q', table_header, 0x50)[0] or table+0xA8
        if not 0 < count <= 1000000 or not 0 < bucket_count <= 1000000 or bucket_count & (bucket_count-1):return None
        from packetcore.consumables import ITEMS, ALIASES
        ends = {}
        for code in set(ITEMS)|set(ALIASES):
            slot = struct.unpack('<i', read(buckets+4*(code&(bucket_count-1)), 4))[0]
            seen = set()
            while slot != -1:
                if slot in seen or not 0 <= slot < count:return None
                seen.add(slot)
                if len(seen)>1024:return None
                raw = read(mappings+slot*16, 16)
                current, index, slot = struct.unpack_from('<Iii', raw)
                if current != code:continue
                if not 0 <= index < count:return None
                metadata = pointer(data+index*16)
                if not metadata:break
                detail = pointer(metadata+0xD8)
                group = read(detail+0x18, 1)[0] if detail else 0
                ends[code] = groups.get(group, observed)
                break
        if (header != read(address, 0x50) or (flags and size and bits != read(flags, len(bits)))
                or system != pointer(context+0xA0) or table_header != read(table+0x60, 0x60)):
            return None
        return ends
    except (OSError, ValueError, struct.error):return None
