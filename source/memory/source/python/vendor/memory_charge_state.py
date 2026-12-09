"""Direct owner charge snapshots from the verified client skill system.

HUD getters RVA 0x999E920 and 0x999E9A0 read this sparse map. Live
17122350 validation observed 2 -> 1 -> 2 and an 8.1-second recovery.
No use events or serial recovery queue are inferred from polling.
"""
import struct


def _charge_map_offset(live):
    """Prefer feature code evidence; a changed file hash alone is allowed."""
    feature = (getattr(live, 'layout', None) or {}).get('features', {}).get('charges')
    if feature is not None:
        signatures = feature.get('signatures', [])
        if not signatures or not all(live.read(int(a, 16), len(bytes.fromhex(s))) == bytes.fromhex(s)
                                     for a, s in signatures):
            return None
        offset = feature.get('charge_map_offset')
        return int(offset, 16) if offset else None
    return None


class MemoryChargeUses:
    """Count observed decreases only; this is not a game lifetime use counter.

    First samples, variant changes, invalid reads and observation gaps establish
    a new baseline. Recovery and repeated UI snapshots never add a use.
    """
    def __init__(self):
        self.owner = None
        self.previous = {}
        self.uses = {}
        self.stamp = None

    def observe(self, owner, groups, stamp):
        from packetcore.skill_charges import charge_families
        if owner != self.owner:
            self.owner = owner
            self.previous = {}
            self.uses = {}
            self.stamp = None
        if owner is None or groups is None or stamp is None:
            self.previous = {}
            self.stamp = None
            return dict(self.uses)
        if self.stamp is not None and stamp <= self.stamp:
            return dict(self.uses)
        continuous = self.stamp is not None and 0 < stamp-self.stamp <= .35
        current = {}
        families = charge_families()
        for skill, sample in groups.items():
            base = skill // 10000 * 10000
            if base not in families:
                continue
            current[skill] = dict(sample)
            prior = self.previous.get(skill) if continuous else None
            if (prior is not None and sample['charges'] < prior['charges']
                    and sample['remaining_ms'] > 0):
                previous = self.uses.get(base, {})
                self.uses[base] = dict(sequence=previous.get('sequence', 0)
                    + prior['charges']-sample['charges'], used_at=stamp,
                    source='memory_observed', observed_only=True)
        self.previous = current
        self.stamp = stamp
        return {base:dict(use) for base,use in self.uses.items()}


def read_memory_charges(live, context):
    """Return {skill: {charges,total_ms,remaining_ms}}, or None on bad reads."""
    read = live.read_va
    try:
        map_offset = _charge_map_offset(live)
        if map_offset is None:
            return None
        system_raw = read(context + 0xA8, 8)
        system, = struct.unpack('<Q', system_raw)
        if not system:
            return None
        address = system + map_offset
        header = read(address, 0x50)
        entries, size, capacity = struct.unpack_from('<Qii', header)
        flags, = struct.unpack_from('<Q', header, 0x20)
        if not 0 <= size <= capacity <= 4096 or (size and not entries) or (size > 128 and not flags):
            return None
        bits = read(flags, (size + 31) // 32 * 4) if flags and size else header[16:32]
        rows = read(entries, size * 56) if size else b''
        result = {}
        for index in range(size):
            if not bits[index // 8] & (1 << (index % 8)):
                continue
            offset = index * 56
            skill, = struct.unpack_from('<I', rows, offset)
            count = rows[offset + 8]
            total, remaining = struct.unpack_from('<qq', rows, offset + 0x10)
            if not skill or skill in result or not 0 <= remaining <= total <= 0xFFFFFFFF * 10000:
                return None
            result[skill] = dict(charges=count, total_ms=total / 10000,
                                 remaining_ms=remaining / 10000)
        if (header != read(address, 0x50)
                or flags and size and bits != read(flags, len(bits))
                or system_raw != read(context + 0xA8, 8)):
            return None
        return result
    except (OSError, ValueError, struct.error, IndexError):
        return None


def project_memory_charges(actor, groups, stamp):
    """Replace charge timer families from direct observations; preserve extras."""
    from packetcore.skill_charges import maximum_charges

    if groups is None:
        return
    for skill, sample in groups.items():
        base = skill // 10000 * 10000
        aliases = [raw for raw in actor.skill_cooldowns if raw // 10000 * 10000 == base]
        previous = max((actor.skill_cooldowns[raw] for raw in aliases),
                       key=lambda timer: timer.get('observed_at', 0), default={})
        if previous.get('observed_at', 0) > stamp:
            continue
        count = sample['charges']
        total, remaining = sample['total_ms'], sample['remaining_ms']
        maximum = maximum_charges(skill)
        maximum_source = 'catalog' if maximum is not None else 'unknown'
        if previous.get('maximum_source') in ('packet_full', 'memory_full'):
            maximum = previous.get('max_charges')
            maximum_source = previous['maximum_source']
        if remaining == 0 and count > 0:
            maximum, maximum_source = count, 'memory_full'
        elif maximum is not None and count > maximum:
            maximum, maximum_source = None, 'unknown'
        timer = dict(previous, charges=count, max_charges=maximum,
                     maximum_source=maximum_source, expires_at=stamp + remaining / 1000,
                     started_at=stamp + (remaining - total) / 1000,
                     duration_ms=total, observed_at=stamp, timer_policy='charge',
                     recharge_pending=remaining > 0, recharge_period_ms=None,
                     source='memory')
        if remaining == 0:
            timer['confirmed_ready_at'] = stamp
        else:
            timer.pop('confirmed_ready_at', None)
        for raw in aliases:
            actor.skill_cooldowns.pop(raw, None)
        actor.skill_cooldowns[skill] = timer
