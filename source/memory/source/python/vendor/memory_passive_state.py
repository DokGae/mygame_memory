"""Memory activation evidence for the existing estimated passive timers.

This reads buff onset, not a replicated passive reuse deadline. Duration of the
activation buff must never be treated as the passive's cooldown duration.
"""
import math
from collections import OrderedDict


class MemoryTargetPassiveProcs:
    """Bounded per-handle cache; actor serial and world prevent target mixing."""
    def __init__(self):
        self.world=None
        self.targets=OrderedDict()

    def observe(self,world,target,effects,stamp):
        if world!=self.world:
            self.world=world;self.targets.clear()
        if world is None or target is None:return {}
        identity=(target[0],bytes(target[1]))
        tracker=self.targets.get(identity)
        if tracker is None:
            tracker=MemoryPassiveProcs();self.targets[identity]=tracker
        self.targets.move_to_end(identity)
        while len(self.targets)>128:self.targets.popitem(last=False)
        return tracker.observe(identity,effects,stamp)


class MemoryPassiveProcs:
    def __init__(self):
        self.owner = None
        self.procs = {}

    def observe(self, owner, effects, stamp):
        from packetcore.passive_cooldowns import DEFINITIONS
        if owner != self.owner:
            self.owner = owner
            self.procs = {}
        if owner is None or effects is None or not isinstance(stamp,(int,float)):
            return {code:dict(proc) for code,proc in self.procs.items()}
        triggers = {buff:code for code,(_,buff,_) in DEFINITIONS.items() if buff}
        for instance,effect in effects.items():
            code = triggers.get(effect.get('code'))
            if code is None:
                continue
            start = effect.get('buff_started_at')
            end = effect.get('buff_expires_at')
            if (not isinstance(start,(int,float)) or not math.isfinite(start)
                    or not isinstance(end,(int,float)) or not math.isfinite(end)
                    or not start <= stamp < end or start >= end):
                continue
            previous = self.procs.get(code)
            # Deadline normalization has tiny read-time jitter. Repeated polls,
            # late first observations and duplicate instances never restart it.
            if previous and start <= previous['observed_at'] + .25:
                continue
            self.procs[code] = dict(observed_at=start,instance_id=instance,
                record_id=None,source='memory_buff',estimated=True)
        return {code:dict(proc) for code,proc in self.procs.items()}
