"""Owner recovery-passive activation markers, not actual reuse cooldowns.

Verified group setter RVA 0x999E0E0 stores local civil date ticks at row+24
even for a zero-duration update. Two Sorcerer procs matched 5793 HP recovery.
Never infer activation from HP increase or treat a login baseline as a proc.
"""
import datetime
import struct
import time


def _local_clock():
    now=datetime.datetime.now()
    delta=now-datetime.datetime.min
    ticks=(delta.days*86400+delta.seconds)*10000000+delta.microseconds*10
    return ticks,time.time()


def read_recovery_updates(live,context):
    from packetcore.passive_cooldowns import DEFINITIONS
    groups={skill for skill,buff,heal in DEFINITIONS.values() if heal}
    read=live.read_va
    try:
        system_raw=read(context+0xA8,8)
        system,=struct.unpack('<Q',system_raw)
        header=read(system+0x1B8,0x38)
        entries,size,capacity=struct.unpack_from('<Qii',header)
        flags,=struct.unpack_from('<Q',header,0x20)
        if not 0<=size<=capacity<=4096 or (size and not entries) or (size>128 and not flags):return None
        bits=read(flags,(size+31)//32*4) if flags and size else header[16:32]
        rows=read(entries,size*40) if size else b''
        local_ticks,observed=_local_clock()
        result={}
        for index in range(size):
            if not bits[index//8]&(1<<(index%8)):continue
            skill,total,remaining,updated=struct.unpack_from('<I4xqqq',rows,index*40)
            if skill not in groups:continue
            if skill in result:return None
            if total or remaining or updated<=0:continue
            age=(local_ticks-updated)/10000000
            result[skill]=dict(updated_ticks=updated,age=age,observed_at=observed-age)
        if (header!=read(system+0x1B8,0x38)
                or flags and size and bits!=read(flags,len(bits))
                or system_raw!=read(context+0xA8,8)):
            return None
        return result
    except (OSError,ValueError,struct.error,IndexError):return None


class MemoryRecoveryProcs:
    def __init__(self):
        self.owner=None
        self.previous={}
        self.procs={}
        self.stamp=None
        self.hp=None
        self.pending={}

    def observe(self,owner,updates,stamp,hp=None):
        from packetcore.passive_cooldowns import DEFINITIONS
        if owner!=self.owner:
            self.owner=owner;self.previous={};self.procs={};self.stamp=None
            self.hp=None;self.pending={}
        if owner is None or updates is None or stamp is None:
            self.stamp=None
            self.hp=None;self.pending={}
            return {code:dict(proc) for code,proc in self.procs.items()}
        if self.stamp is not None and stamp<=self.stamp:
            return {code:dict(proc) for code,proc in self.procs.items()}
        continuous=self.stamp is not None and 0<stamp-self.stamp<=.35
        valid_hp=(hp is not None and len(hp)==2 and 0<=hp[0]<=hp[1] and hp[1]>0)
        if not continuous:self.pending={}
        codes={skill:code for code,(skill,buff,heal) in DEFINITIONS.items() if heal}
        for skill,update in updates.items():
            if skill not in codes:continue
            ticks=update['updated_ticks'];prior=self.previous.get(skill)
            if (continuous and (prior is None or ticks>prior)
                    and 0<=update['age']<=2):
                # A zero-duration status reset can also write this field. Require
                # the paired low-HP recovery, including a one-read skew between
                # the marker and HP update. HP increase by itself is insufficient.
                lows=[value for value in (self.hp,hp if valid_hp else None)
                      if value is not None and value[1]>0 and 0<value[0]<=value[1]*.1]
                if lows:
                    low=min(lows,key=lambda value:value[0])
                    self.pending[skill]=(dict(update),tuple(low))
            self.previous[skill]=ticks
        for skill,(update,low) in tuple(self.pending.items()):
            age=stamp-update['observed_at']
            if age> .5 or age<0:
                self.pending.pop(skill,None);continue
            if valid_hp and hp[1]==low[1] and hp[0]>low[0]:
                code=codes[skill];previous=self.procs.get(code)
                if previous is None or update['observed_at']>previous['observed_at']+.25:
                    self.procs[code]=dict(observed_at=update['observed_at'],record_id=None,
                        instance_id=None,source='memory_recovery_update',estimated=True)
                self.pending.pop(skill,None)
        self.hp=tuple(hp) if valid_hp else None
        self.stamp=stamp
        return {code:dict(proc) for code,proc in self.procs.items()}
