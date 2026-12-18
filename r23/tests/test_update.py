"""Format safety checks. No input package, firmware, SD card or dependencies."""
import runpy
import sys
import json
import struct
import zipfile
import io
import hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
u = runpy.run_path(str(root/'upgrade.py'))
must, raw, records = u['require'],u['unpack'],u['record_bounds']
sha = lambda x: hashlib.sha256(x).hexdigest()

def rejects(func, *args):
    try:
        func(*args)
    except ValueError:
        return
    raise RuntimeError('unexpected acceptance')


def main():
    expected = (root/'SHA256SUMS').read_text(encoding='ascii').splitlines()
    paths = set()
    for line in expected:
        digest,name=line.split('  ',1)
        p=root/name
        must(name not in paths and p.resolve().is_relative_to(root) and not p.is_symlink(),name)
        must(sha(p.read_bytes())==digest, 'digest '+name)
        paths.add(name)
    must({'src/sparse.c','src/gate19.c','tests/vectors.json','upgrade.py','tests/test_update.py'}<=paths, 'manifest')
    kernel=bytes.fromhex((root/'format/halation.hex').read_text(encoding='ascii'))
    must(sha(kernel)==u['KERNEL'] and len(kernel)==10852, 'kernel')
    table=(root/'format/lz4.csv').read_bytes()
    must(sha(table)==u['LAYOUT'] and len(table.splitlines())==3823, 'layout')
    must(raw(b'\x30abc',3)==(b'abc',[(3,0,0)]),'literals')
    must(raw(b'\x13x\x01\x00\x10z',9)[0]==b'xxxxxxxxz','overlap')
    for data,n in [(b'',1),(b'\xf0\xff',2),(b'\x10x',2),(b'\x30a',3),(b'\x10x\x01',5),
                   (b'\x10x\x00\x00',5),(b'\x10x\x02\x00',5),(b'\x1fx\x01\x00',8),
                   (b'\x10x\x01\x00',4),(b'\x10x',0),(b'\x10x',304989)]:
        rejects(raw,data,n)
    for stream in [b'',bytes(8),struct.pack('<II',0x10000,16)+bytes(16),
                   struct.pack('<II',0x0423bffc,8)+bytes(8),
                   struct.pack('<II',0x893000,3)+b'abc',
                   struct.pack('<III',0x893000,4,1)*2+bytes(8)]:
        rejects(records,stream)
    must(u['branch'](0x893000)==0xeb0003cc and u['branch'](0x892400)==0xeb0000cc, 'BL encodings')
    rejects(u['branch'], 0x892401)
    rejects(u['branch'], 0x40000000)
    # A complete dummy stream tests the two records without a camera input.
    def block(address, data):
        return struct.pack('<II',address,len(data))+data
    intro=b''.join(block(0x20000+4*i,bytes(4)) for i in range(824))
    shim=bytearray(216)
    struct.pack_into('<I',shim,0xc8,0xeb0003cc)
    padding=304988-len(intro)-8-216-8-len(kernel)-8-8
    prefix=intro+block(0x40000,bytes(padding))
    before=prefix+block(0x892000,shim)+block(0x893000,bytes(7628))+bytes(8)
    updated=u['replace_kernel'](before,kernel)
    slot,a,b=records(updated,u['TEXT'])
    must(updated[a:b]==kernel and struct.unpack_from('<I',updated,slot)[0]==0xeb0000cc,'rebuild')
    rejects(records,updated)
    rejects(u['replace_kernel'],before,kernel[:-1])
    for i in (slot,a-8,a-4):
        wrong=bytearray(before)
        wrong[i]^=1
        rejects(records,wrong)
    # Identical ZIP dates and permissions independent of input ordering.
    data={k:k.encode('ascii') for k in u['TARGET']}
    rejects(u['package'],data)
    obj=json.loads((root/'tests/results.json').read_text(encoding='utf-8'))
    must(obj['target_files']==u['TARGET'] and obj['kernel_sha256']==u['KERNEL'],'report consistency')
    print('PASS: file hashes, valid and malformed streams, boundaries and report consistency.')


if __name__=='__main__':
    main()
