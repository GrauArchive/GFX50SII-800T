"""Offline 51MP tests. Requires a POSIX host, Python 3.9+ and a C11 compiler.
Build only the scalar C reference. Expected hashes came from the ARM test bench.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
W, H, PITCH = 8256, 6192, 16576
MAX_SIZE = H*PITCH
PAD = b'\xa5'*64
HOT = bytes([255,255,128,128])
COLD = bytes([29,32,174,91])
BG = bytes([22,22,128,128])


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def generate(name, y):
    if name.startswith('late'):
        hits = max(0,min(172,int(name[4:])-(y//48)*172))
        tile = COLD*23 + HOT if y % 48 == 46 else HOT*24 if y % 8 == 1 else COLD*24
        return tile*hits + COLD*24*(172-hits) + PAD
    dark=COLD*24
    if name == 'maxhalo':
        return (dark*24+(HOT+COLD*3)*(6*28)+dark*120 if 30<=y//48<50 else dark*172)+PAD
    if name == 'gap':
        return (dark*159+HOT*24+dark*12 if 48*110<=y<48*111 else dark*172)+PAD
    if name == 'fourlights':
        return (dark*12+(HOT*24+dark*47)*3+HOT*24+dark*15 if y//48 in (12,112) else dark*172)+PAD
    if name == 'spaced':
        return (dark*10+(HOT*24+dark*24)*6+dark*12 if y//48 in (9,31,54,76,101) else dark*172)+PAD
    if name == 'slats':
        return (HOT*4128 if y%8==2 else COLD*4128)+PAD
    if name == 'inverted':
        return (HOT*(24*150)+dark*2+HOT*(24*20) if 112*48<=y<114*48 else HOT*4128)+PAD
    if name == 'wall':
        return HOT*2064 + COLD*2064 + PAD
    if name == 'split':
        return (HOT if y < 3096 else COLD)*4128 + PAD
    if name == 'lasttile':
        return (COLD*4128 if y < 6184 else COLD*4124+HOT*4) + PAD
    if name == 'dense':
        return ((HOT*4+bytes([16,16,128,128])*4)*516 if y % 16 < 8 else BG*4128) + PAD
    if name in ('dark','white'):
        return (BG if name == 'dark' else HOT)*4128 + PAD
    row = bytearray(BG*4128+PAD)
    if name in ('cap','cap1'):
        start = 24*48*2
        if 30*48 <= y < 52*48:
            row[start:start+2880] = (bytes([255,245,128,128])*2 + bytes([10,14,128,128])*2)*180
        elif name == 'cap1' and 52*48 <= y < 52*48+8:
            row[start:start+16] = HOT*4
    else:
        check(name in ('off','weak','medium','strong'), 'unknown input '+name)
        for x,top in ((0,0),(W//2,H//2),(W-8,0),(0,H-8),(W-8,H-8)):
            if top <= y < top+8:
                row[2*x:2*x+16] = HOT*4
    return row


def run(entry, executable, temporary):
    src = hashlib.sha256()
    output = hashlib.sha256()
    name = entry['name']
    with temporary.open('w+b') as f:
        for y in range(H):
            row = generate(name,y)
            check(len(row) == PITCH, 'wrong pitch')
            f.write(row)
            src.update(row)
        check(src.hexdigest() == entry['input'], 'wrong input '+name)
        f.seek(0)
        cmd = [str(executable),str((0,28,68,176)[entry['level']])]
        with subprocess.Popen(cmd, stdin=f, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            for y in range(H):
                row = p.stdout.read(PITCH)
                check(len(row) == PITCH and row[-64:] == PAD, 'padding or short frame '+name)
                output.update(row)
            check(not p.stdout.read(1), 'long frame')
            status = p.stderr.read()
            check(p.wait() == 0, 'reference failed '+name)
        check(list(map(int,status.split())) == [entry['observed_hot'],entry['allowed']], 'admission '+name)
    check(output.hexdigest() == entry['output'], 'ARM/scalar mismatch '+name)
    print('OK',name,output.hexdigest()[:16],flush=True)


def main():
    cases = json.loads((ROOT/'tests/vectors.json').read_text())
    check(len(cases) == len({s['name'] for s in cases}) == 24, 'case list')
    with tempfile.TemporaryDirectory() as folder:
        exe = Path(folder)/'oracle'
        subprocess.run([os.environ.get('CC','cc'),'-std=c11','-O2','-Wall','-Werror',
                        str(ROOT/'src/oracle.c'),'-o',str(exe)],check=True)
        for bad in ([],['17'],['176X'],['176']):
            proc = subprocess.run([str(exe)]+bad,input=b'bad',capture_output=True)
            check(proc.returncode != 0 and not proc.stdout, 'malformed input')
        for test in cases:
            run(test,exe,Path(folder)/'frame.bin')
    print('PASS:',len(cases),'synthetic cases,',MAX_SIZE,'bytes per frame including padding.')


if __name__ == '__main__':
    main()
