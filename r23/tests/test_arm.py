"""Optional execution of only the freestanding R23 function.
Fully synthetic descriptors, scratch and images. No firmware or physical I/O.
Run with Unicorn 2.1.4 (Python bindings) on a local computer.
"""
import hashlib
import json
from pathlib import Path
import runpy
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_A7, UC_ARM_REG_PC, UC_ARM_REG_SP,
    UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4)

test = runpy.run_path(str(Path(__file__).with_name('test_vectors.py')))
check, generate = test['check'], test['generate']
ROOT, N, PITCH = test['ROOT'], test['MAX_SIZE'], test['PITCH']
PC, STOP, REC = 0x892400, 0x900000, 0x5000000
FB, CTRL, SP = 0x20000000, 0x895000, 0x1000000
WORK, USED = 0x896000, 20252
sha = lambda b: hashlib.sha256(b).hexdigest()


def words(*ns):
    return struct.pack('<'+'I'*len(ns), *ns)


def main():
    code = bytes.fromhex((ROOT/'format/halation.hex').read_text(encoding='ascii'))
    check(sha(code) == '0d44dd1d68f1224e0d71a77e333530a3e4fad795319adc1c98b0fd19bdded597', 'kernel SHA-256')
    m = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    m.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A7)
    for a, n, flags in [(PC & ~4095,12288,5),(STOP,4096,5),(CTRL,24576,3),
                        (REC,20480,1),(0x120000,4096,1),(SP-4096,4096,3)]:
        m.mem_map(a,n,flags)
    m.mem_write(PC,code)
    m.mem_write(0x120800,words(*(0x20056c16+((j>>4)<<24) for j in range(98))))
    m.mem_write(REC+296,words(1,FB,FB,0,FB,0,N,PITCH,16512,6192,0x01000002,0))
    m.mem_write(REC+2252,bytes([31]))
    protected = bytes([0x71])*228
    low = bytes([0x5d])*3584
    m.mem_write(WORK+USED,protected)
    m.mem_write(SP-4096,low)

    def call(mode, level, expected):
        saved = [0x12341000+4*i for i in range(8)]
        for i, value in enumerate(saved):
            m.reg_write(UC_ARM_REG_R4+i,value)
        m.mem_write(REC+2272,bytes([mode]))
        m.mem_write(CTRL,words(level,0,0,0))
        for reg,val in [(UC_ARM_REG_SP,SP),(UC_ARM_REG_LR,STOP),
                        (UC_ARM_REG_R0,REC),(UC_ARM_REG_R1,REC+296)]:
            m.reg_write(reg,val)
        m.emu_start(PC,STOP,timeout=60_000_000)
        check(m.reg_read(UC_ARM_REG_PC)==STOP and m.reg_read(UC_ARM_REG_SP)==SP,'return / stack')
        check(m.reg_read(UC_ARM_REG_R0)==expected, 'return status')
        check([m.reg_read(UC_ARM_REG_R4+i) for i in range(8)]==saved,'callee-saved registers')
        check(bytes(m.mem_read(SP-4096,len(low)))==low,'stack boundary')
        check(bytes(m.mem_read(WORK+USED,228))==protected,'workspace boundary')
        check(bytes(m.mem_read(CTRL,16))==words(level,0,int(expected==8),2 if expected==7 else 0),'control')

    # A mistaken frame access faults here: the image has not been mapped yet.
    for mode in range(256):
        if mode != 6:
            call(mode,3,1)
    call(6,0,0)
    print('OK: 255 other film codes and off state returned with unmapped image.')
    tail = bytes([0xcd])*(-N%4096)
    m.mem_map(FB,N+len(tail),3)
    m.mem_write(FB+N,tail)
    rows = json.loads((ROOT/'tests/vectors.json').read_text())
    check(len(rows)==len({t['name'] for t in rows})==24,'case list')
    for case in rows:
        name = case['name']
        raw = b''.join(generate(name,y) for y in range(6192))
        check(len(raw)==N and sha(raw)==case['input'],'wrong input '+name)
        m.mem_write(FB,raw)
        del raw
        expected = 0 if case['level']==0 else 7 if name in ('white','dark') else 8
        call(6,case['level'],expected)
        check(bytes(m.mem_read(FB+N,len(tail)))==tail,'buffer end')
        check(sha(m.mem_read(FB,N))==case['output'],'ARM digest '+name)
        if expected:
            bits = bytes(m.mem_read(WORK,24*129))
            masks = [int.from_bytes(bits[i:i+24],'little') for i in range(0,len(bits),24)]
            check(not any(x>>172 for x in masks),'tile bounds')
            cost = 0
            for y in range(129):
                v = masks[y] | masks[max(0,y-1)] | masks[min(128,y+1)]
                if case['level'] == 3:
                    v |= masks[max(0,y-2)] | masks[min(128,y+2)]
                zone = v | v<<1 | v>>1
                if case['level'] == 3:
                    zone |= v<<2 | v>>2
                cost += bin(zone & ((1<<172)-1)).count('1')
            check(cost == case['support_tiles'] <= case['allowed'], 'tile budget')
        print('OK',name,flush=True)
    print('PASS: 24 synthetic frames in ARM emulation. No camera or firmware used.')


if __name__ == '__main__':
    main()
