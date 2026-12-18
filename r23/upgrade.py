"""Offline upgrade from an exact, previously obtained GFX50S II 2.12 base.
No network, shell calls, device discovery, downloads or device programming.
Builds a single, hash-checked ZIP in the current directory. Python 3.9+.
"""
import argparse
import hashlib
import io
from pathlib import Path
import stat
import struct
import sys
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
OUT = 'GFX50SII-2.12-R23-800T-RC1.zip'
BASES = {
    'R19S': (226304, '325e42f99ec729be6cca17ccaefced204a1c9a6a99012bd56e0b09d674c48588',
             'a07089ebae617629c677fc1d26d6fefeb43796abb645eb111be3cdcf64665b16'),
    'R20': (226816, '1c28a2e82a72c529e8e9b99fade46061491d50747178c54203541c51f849baf0',
            '2c8b0a3e3f512c04029796d8ca9bb5581dd9af13c50711940b8d206d8625c68c'),
    'R21': (226816, '80717cf430ca11cc40711edb9e07ba38c9a5c640073f628af8d4fe919a26b2b0',
            '2583b6f5ffe5edc5212e18ba7376afa5ec8f85e431a770c8ccc2c7ecb70b8b84'),
    'R22': (227840, 'f2bac9ebfbaf2004be6c73896fa3d09b89fed8c4bf2339fd02ccbfca8be5d4d7',
            'cfe09c66c0b0ff71c7f9099fa55d9c645f626dc2006efed6a19dfc7c15a8026b'),
}
# Known stock settings for each version. Custom settings are never overwritten.
R22_CFG = '3cb671cbd404e2e969fce4e0f64e167f836f103280a46d651cf560ed236f986d'
OLD_CFG = '5ac27e0ed1090bbf9ee76be672a0a9015453a7ba95fee752af586df162ae74a8'
TARGET = {
    'FFINIT.BIN': '065879ba0e6a04d76d4c41367d4e00f9a772808361ca4c5d17905ffbea602000',
    'FFBOOT.BIN': 'c0dcce845067f9c14be702a9e9d5e0e056588eb925e1b43829c5890ca10c07a2',
    'FFMOD.CFG': 'bbfc65b4f327493d80a508da99215d6ea8f4618cc269d7c3a7ef1f8d914cb6ed',
}
KERNEL = '0d44dd1d68f1224e0d71a77e333530a3e4fad795319adc1c98b0fd19bdded597'
LAYOUT = '103dbb9d29acbc7da5efc19d3fd820a1fae718d5e01051728b503774fbe85d34'
OUTPUT_SHA = 'cc7dc8d13b5ce8aa595e994d3461afb90dbc6b92d3e5eacf9790ce2cdc463392'
SIZE = 230400
OLD_TEXT, TEXT = 0x893000, 0x892400
CALL = 0x8920c8
MEMORY_END = 0x895000
CODE_LEN = 10852
ENTRY_ORDER = ('FFINIT.BIN','FFBOOT.BIN','FFMOD.CFG')
RECORDS = 827
START = 33372


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, limit):
    meta = path.lstat()
    require(stat.S_ISREG(meta.st_mode) and 0 < meta.st_size <= limit, 'Not a regular file of expected size: '+path.name)
    with path.open('rb') as src:
        data = src.read(limit + 1)
    require(len(data) == meta.st_size, 'File changed while reading')
    return data


def read_base(directory):
    require(directory.is_dir() and not directory.is_symlink(), 'Pass a local folder containing the two existing BIN files')
    init = read_regular(directory / 'FFINIT.BIN', 43112)
    boot = read_regular(directory / 'FFBOOT.BIN', max(x[0] for x in BASES.values()))
    tag = next((n for n, sig in BASES.items() if sig == (len(boot), sha(init), sha(boot))), None)
    require(tag is not None, 'Unknown, modified or mismatched files. Need matching R19S, R20, R21 or R22')
    cfg = directory / 'FFMOD.CFG'
    if cfg.exists() or cfg.is_symlink():
        require(sha(read_regular(cfg, 4092)) == (R22_CFG if tag == 'R22' else OLD_CFG), 'Custom settings detected. Use only the two original BIN files in a new local input directory')
    require(struct.unpack_from('<II', init, 0x4784) == (len(boot), zlib.crc32(boot)), 'Wrong length or CRC')
    return tag, init, boot


def unpack(data, raw_size):
    """Bounded LZ4 block reader plus an ordered list of sequence lengths."""
    require(0 < raw_size <= 304988, 'Invalid record pool size')
    i = 0
    out = bytearray()
    layout = []

    def read_len(v):
        nonlocal i
        if v == 15:
            while True:
                require(i < len(data), 'Truncated length')
                k = data[i]
                i += 1
                v += k
                if k < 255:
                    break
        return v

    while i < len(data):
        tok = data[i]
        i += 1
        lit = read_len(tok >> 4)
        require(i + lit <= len(data) and len(out) + lit <= raw_size, 'Invalid literal')
        out.extend(data[i:i + lit])
        i += lit
        if i == len(data):
            layout.append((lit, 0, 0))
            break
        require(i + 2 <= len(data), 'Truncated reference')
        dist, = struct.unpack_from('<H', data, i)
        i += 2
        size = read_len(tok & 15) + 4
        require(0 < dist <= len(out) and len(out) + size <= raw_size, 'Invalid reference')
        for _ in range(size):
            out.append(out[-dist])
        layout.append((lit, dist, size))
    require(len(out) == raw_size and i == len(data), 'Short data stream')
    return bytes(out), layout


def branch(target):
    """A32 BL to the locally compiled entry in the same executable bank."""
    delta = target - (CALL + 8)
    require(delta % 4 == 0 and -(1 << 25) <= delta < (1 << 25), 'Branch range')
    return 0xeb000000 | ((delta // 4) & 0x00ffffff)


def record_bounds(raw, expected=OLD_TEXT):
    """Validate both the call in the shim and the bounded function record."""
    require(expected in (OLD_TEXT, TEXT), 'Unknown function location')
    i = count = 0
    end = 0x20000
    slot = span = None
    while i + 8 <= len(raw):
        address, length = struct.unpack_from('<II', raw, i)
        i += 8
        if length == 0:
            require(address == 0 and i == len(raw) and count == RECORDS
                    and slot is not None and span and slot + 4 <= span[0]-8, 'Bad record terminator')
            return slot, span[0], span[1]
        require(end <= address <= 0x0423c000 - length and i+length <= len(raw), 'Invalid record range')
        end = address + length
        if address == 0x892000:
            require(length == 216, 'Invalid call record')
            slot = i + CALL - address
            require(struct.unpack_from('<I', raw, slot)[0] == branch(expected), 'Wrong branch')
        if address in (OLD_TEXT, TEXT):
            require(address == expected and not span and length % 4 == 0 and end <= MEMORY_END, 'Invalid code range')
            if expected == TEXT:
                require(length == CODE_LEN, 'Invalid R23 kernel size')
            span = i, i+length
        i = (i+length+3) & ~3
        count += 1
    raise ValueError('Missing record terminator')


def replace_kernel(raw, code):
    slot, start, end = record_bounds(raw)
    require(len(code) == CODE_LEN and sha(code) == KERNEL, 'Kernel checksum failed')
    buf = bytearray(raw)
    struct.pack_into('<I', buf, slot, branch(TEXT))
    struct.pack_into('<II', buf, start-8, TEXT, len(code))
    buf[start:end] = code
    require(len(buf) == 304988 and record_bounds(buf, TEXT) == (slot, start, start+len(code)),
            'Unexpected record change')
    require(buf[:slot] == raw[:slot] and buf[slot+4:start-8] == raw[slot+4:start-8]
            and buf[start+len(code):] == raw[end:], 'Unrelated record changed')
    return bytes(buf)


def assemble(raw, layout):
    """Reconstruct the exact block using lengths only. All literal bytes come
    from the user's input records or the updated function, branch and record fields."""
    out = bytearray()
    i = 0

    def excess(length):
        if length >= 15:
            q, r = divmod(length-15, 255)
            out.extend(b'\xff'*q)
            out.append(r)

    for j, (lit, dist, match) in enumerate(layout):
        require(0 <= lit <= len(raw)-i, 'Bad literal length')
        last = j == len(layout)-1
        require((last and dist == match == 0) or (not last and match >= 4), 'Invalid last record')
        out.append((min(lit, 15) << 4) | min(15, max(0, match-4)))
        excess(lit)
        out.extend(raw[i:i+lit])
        i += lit
        if not last:
            require(1 <= dist <= min(i, 65535) and i+match <= len(raw), 'Bad back-reference')
            require(raw[i:i+match] == raw[i-dist:i-dist+match], 'Incompatible LZ4 reference')
            out.extend(struct.pack('<H', dist))
            excess(match-4)
            i += match
    require(i == len(raw) and len(out) == 196589, 'Encoding length mismatch')
    require(unpack(out, len(raw))[0] == raw, 'Encoded data did not round trip')
    return bytes(out)


def build(base):
    tag, init, boot = read_base(base)
    addr, size, raw_len = struct.unpack_from('<III', boot, 0xc08)
    require(addr == 0x05000000 + START and START+size <= len(boot) and not any(boot[START+size:]), 'Different layout')
    raw, old_layout = unpack(boot[START:START+size], raw_len)
    code = bytes.fromhex(read_regular(HERE/'format/halation.hex', 24000).decode('ascii'))
    updated = replace_kernel(raw, code)
    tail = read_regular(HERE/'format/lz4.csv', 40000).decode('ascii').replace('\r\n', '\n')
    require(sha(tail.encode('ascii')) == LAYOUT, 'Layout checksum failed')
    layout = old_layout[:23778] + [tuple(map(int, row.split(','))) for row in tail.splitlines()]
    require(len(layout) == 27601, 'Layout length mismatch')
    payload = assemble(updated, layout)
    revised = bytearray(boot[:START])
    struct.pack_into('<II', revised, 0xc0c, len(payload), len(updated))
    revised.extend(payload)
    require(len(revised) <= SIZE, 'Invalid output size')
    revised.extend(bytes(SIZE-len(revised)))
    require(zlib.crc32(revised) == 0xc89bc10c, 'CRC failed')
    header = bytearray(init)
    struct.pack_into('<II', header, 0x4784, SIZE, zlib.crc32(revised))
    cfg = ('# GFX50S II 2.12 R23  /  22 film simulations. 800T is built in.\r\n'
           '# Choose CineStill 800T in Film Simulation. No external LUT needed.\r\n'
           '# The 4 Screen Set-Up controls apply in RAM. Load this file first.\r\n'
           'OSD=1\r\nGUIDE=0\r\nMATTE=0\r\nMATTE_ALPHA=152\r\nHUD_ALPHA=16\r\n')
    files = {'FFINIT.BIN': bytes(header), 'FFBOOT.BIN': bytes(revised), 'FFMOD.CFG': cfg.encode('ascii')}
    require({key:sha(val) for key,val in files.items()} == TARGET, 'Wrong output checksum')
    return tag, files


def package(files):
    dest = io.BytesIO()
    with zipfile.ZipFile(dest, 'w', compression=zipfile.ZIP_STORED) as arc:
        for name in ENTRY_ORDER:
            entry = zipfile.ZipInfo(name, date_time=(2026,12,18,0,0,0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            arc.writestr(entry, files[name])
    data = dest.getvalue()
    with zipfile.ZipFile(io.BytesIO(data)) as arc:
        require(arc.namelist() == list(ENTRY_ORDER) and arc.testzip() is None, 'Bad archive')
        require({n:sha(arc.read(n)) for n in TARGET} == TARGET, 'ZIP member mismatch')
    require(sha(data) == OUTPUT_SHA, 'Final archive checksum mismatch')
    return data


def main():
    parser = argparse.ArgumentParser(description='GFX50S II v2.12 R23 offline builder. Use a local copy, never a live SD card.')
    parser.add_argument('base', type=Path, help='Local R19S, R20, R21 or R22 directory')
    parser.add_argument('--check', action='store_true', help='Verify in memory without creating a ZIP')
    args = parser.parse_args()
    for directory in (args.base.resolve(), Path.cwd().resolve()):
        require(not any(directory.is_relative_to(p) for p in map(Path, ('/Volumes','/media','/run/media','/mnt','/dev'))),
                'Use an ordinary folder on the computer')
    tag, files = build(args.base)
    data = package(files)
    print('Validated', tag, '-> R23 RC1')
    for name, h in TARGET.items():
        print(h, name)
    print(sha(data), OUT)
    if args.check:
        print('Check only. No output written.')
        return
    target = Path.cwd() / OUT
    require(target.parent.resolve() != args.base.resolve(), 'Run outside the input directory')
    require(not any(target.is_relative_to(root) for root in map(Path, ('/Volumes','/media','/run/media','/mnt'))), 'Use a local working directory')
    with target.open('xb') as out:
        out.write(data)
    require(read_regular(target, len(data)) == data, 'Read-back failed. Do not use this ZIP')
    print('Local ZIP verified. Input files are unchanged.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, struct.error, zipfile.BadZipFile) as exc:
        sys.exit('FAIL: ' + str(exc))
