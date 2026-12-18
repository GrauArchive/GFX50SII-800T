"""Construct an XP4 application plan from local, hash-pinned inputs. No device I/O.
The session does not execute an SD loader, ROM, update or physical flash operation.
"""
from pathlib import Path
import hashlib
import io
import json
import stat
import struct
import zipfile

HERE=Path(__file__).resolve().parent
DAT_HASH='550b683473d6d6d54b18bd7c8c94aaa022bc6dda99c451ad790e1c211a104c29'
ZIP_HASH='cc7dc8d13b5ce8aa595e994d3461afb90dbc6b92d3e5eacf9790ce2cdc463392'
RAM_HASH='bf1c80a0698d992d88fd650aa41ad493d7a87bd522a24e9d11a7d830a19df49d'
FLASH_HASH='58232956f4790af8a0918fca72678af102bd0013196d2a058264b80a8baaaebb'
CATALOG='catalog/firmware/gfx50s2/2.12/application-startup.generated.json'
def need(ok,reason):
    if not ok:
        raise ValueError(reason)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def local(path):
    p=path.expanduser().resolve()
    need(not any(p.is_relative_to(x) for x in ('/dev','/Volumes','/mnt','/media','/run/media')),
         'Please use local copies in a Mac project directory.')
    return p

def checked_file(path,n,digest):
    p=local(path)
    meta=p.stat()
    need(stat.S_ISREG(meta.st_mode) and meta.st_size==n,'Unexpected file type or size for '+p.name)
    with p.open('rb') as f:
        data=f.read(n+1)
    need(len(data)==n and sha(data)==digest,'Wrong input checksum for '+p.name)
    return data

def read_method4(buf,offset,expected):
    length,packed,_,unit,_=struct.unpack_from('<5I',buf,offset)
    end=offset+packed
    need(length==expected and 20<packed<length and end<=len(buf) and unit==16384,'Invalid segment header')
    pos=offset+20
    out=bytearray()
    while pos<end:
        tag=buf[pos]
        pos+=1
        if tag<128:
            need(pos+tag<=end and len(out)+tag<=expected,'Invalid literal')
            out.extend(buf[pos:pos+tag])
            pos+=tag
        else:
            need(pos<end,'Truncated run')
            b=buf[pos]
            pos+=1
            count=b&15
            if count:
                distance=((tag&127)<<4)|(b>>4)
                need(0<distance<=len(out) and len(out)+count<=expected,'Invalid run')
                for _ in range(count):
                    out.append(out[-distance])
    need(len(out)==expected,'Unexpected segment size')
    return out

def lz4(block,total):
    need(0<total<=304988,'Unexpected block size')
    out=bytearray()
    i=0
    def length(n):
        nonlocal i
        if n==15:
            while True:
                need(i<len(block),'Truncated length')
                b=block[i]
                i+=1
                n+=b
                if b!=255:break
        return n
    while i<len(block):
        token=block[i]
        i+=1
        n=length(token>>4)
        need(i+n<=len(block) and len(out)+n<=total,'Literal outside block')
        out.extend(block[i:i+n])
        i+=n
        if i==len(block):break
        need(i+2<=len(block),'Truncated reference')
        off=block[i] | block[i+1]<<8
        i+=2
        n=length(token&15)+4
        need(0<off<=len(out) and len(out)+n<=total,'Reference outside block')
        for _ in range(n):
            out.append(out[-off])
    need(len(out)==total,'Truncated block')
    return out

def apply_rc1(ram,path):
    data=checked_file(path,274078,ZIP_HASH)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        boot=z.read('FFBOOT.BIN')
        cfg=z.read('FFMOD.CFG')
    # Recreate the checked application RAM only. No loader code is executed.
    first,n,delta,size,length=struct.unpack_from('<5I',boot,0xc00)
    need((first,n,delta,size,length)==(0x5001000,0x725a,0x500825c,0x2ffed,304988),'Unexpected R23 layout')
    code=lz4(boot[0x1000:0x1000+n],0xd000)
    struct.pack_into('<I',code,0x598,0xe30b3394)
    ram[:len(code)]=code
    raw=lz4(boot[0x825c:0x825c+size],length)
    i,end=0,0x20000
    for _ in range(827):
        a,n=struct.unpack_from('<II',raw,i)
        i+=8
        need(n>0 and end<=a<=len(ram)-n and i+n<=length,'Invalid application span')
        ram[a:a+n]=raw[i:i+n]
        end=a+n
        i=(i+n+3)&~3
    need(raw[i:]==bytes(8) and sha(ram)==RAM_HASH,'Unexpected R23 application')
    return cfg

def prepare(dat,zip_path,tree,d):
    """Write only to a caller-created private, temporary directory."""
    pin=json.loads((HERE/'pin.json').read_bytes())
    meta=(tree/CATALOG).read_bytes()
    need(sha(meta)==pin['files'][CATALOG],'Use the pinned GFX50S II catalog')
    desc=json.loads(meta)
    raw=checked_file(dat,50197040,DAT_HASH).translate(bytes(range(255,-1,-1)))
    flash=bytearray(b'\xff'*0x4000000)
    flash[:len(raw)-0x274]=raw[0x274:]
    flash[0x03500000:0x03572000]=raw[0xc0274:0x132274]
    flash[0x03572000:0x03d40000]=bytes(0x7ce000)
    need(len(flash)==0x4000000 and sha(flash)==FLASH_HASH,'Unexpected synthetic flash seed')
    (d/'virtual.flash').write_bytes(flash)
    del flash
    ram=bytearray(0x423c000)
    for dst,start,n in [(0,0x20274,0xd000),(0x20000,0x40274,0x3c000),
                        (0xe20400,0x160274,0x24c00),(0xf20400,0x1e0274,0x24c00)]:
        ram[dst:dst+n]=raw[start:start+n]
    spans={}
    for row in desc['images']:
        off,a,n=row['dat_offset'],row['address'],row['size']
        need(row['encoding'] in ('method4','raw') and 0<=a<=len(ram)-n,'Unknown segment')
        block=read_method4(raw,off,n) if row['encoding']=='method4' else raw[off:off+n]
        need(sha(block)==row['sha256'],'Unexpected decoded image')
        ram[a:a+n]=block
        spans[a]=n
    files={}
    if zip_path is not None:
        # The aligned flash read copies 67 bytes of extra padding after the font.
        ram[0x983ebd:0x983f00]=raw[0x1dc0274+0xa3ebd:0x1dc0274+0xa3f00]
        cfg=apply_rc1(ram,zip_path)
        (d/'controls.cfg').write_bytes(cfg)
        files={'FFMOD.CFG':{'source':str(d/'controls.cfg')}}
        spans[0x823000]=0x78000
    need(len(spans)==9+int(zip_path is not None),'Missing image')
    images=[]
    def add(a,data):
        name='block-%08x.bin'%a
        (d/name).write_bytes(data)
        images.append(dict(address=a,file=name,sha256=sha(data)))
    for a,n in sorted(spans.items()):
        add(a,ram[a:a+n])
    # Same synthetic GPIO levels and startup parameters used by the menu test.
    handoff=bytearray(1492)
    for off,value in [(0,24579),(8,8196),(24,22),(28,8800),(36,124),(60,3),
                      (320,16),(1472,1),(1476,94),(1484,263),(1488,44)]:
        struct.pack_into('<I',handoff,off,value)
    add(0x1046c,handoff)
    plan=dict(configuration_id='gfx50s2-212',flash='virtual.flash',images=images,card_files={},
              board=dict(kind='xp4',registers=[desc['registers']]*4,labels=desc['labels']))
    (d/'plan.json').write_text(json.dumps(plan),encoding='utf-8')
    cam=dict(body='gfx50s2',firmware='2.12',picture='bars',application_plan=str(d/'plan.json'),
             firmware_files={'update':str(local(dat))},sd_card=dict(present=True,write_protected=False,files=files))
    (d/'camera.json').write_text(json.dumps(cam),encoding='utf-8')
    return {row['address']:row['sha256'] for row in images}
