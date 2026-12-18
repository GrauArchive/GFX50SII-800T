"""Compile from source and compare .text with the shipped kernel. No execution."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import argparse

D = Path(__file__).resolve().parents[1]
FLAGS = """--target=armv7a-none-eabi -marm -mcpu=cortex-a7 -mfloat-abi=soft
-fno-tree-vectorize -fno-slp-vectorize -fno-stack-protector -O2
-ffreestanding -fno-builtin -fno-unwind-tables -fno-jump-tables
-mno-unaligned-access -fno-unroll-loops -Werror -Wall""".split()
SHA = '0d44dd1d68f1224e0d71a77e333530a3e4fad795319adc1c98b0fd19bdded597'


def check(ok, why):
    if not ok:
        raise SystemExit('FAIL: '+why)


def extract(obj):
    check(obj[:6] == b'\x7fELF\x01\x01' and struct.unpack_from('<H', obj, 18)[0] == 40, 'expected ARM ELF32')
    offset, = struct.unpack_from('<I', obj, 32)
    stride, count, string_table = struct.unpack_from('<HHH', obj, 46)
    table = [struct.unpack_from('<10I', obj, offset+stride*i) for i in range(count)]

    def name(start):
        return obj[start:obj.index(b'\0', start)].decode('ascii')

    sect = {name(table[string_table][4]+r[0]): r for r in table}
    section = sect['.text']
    check(not any(r[1] in (4, 9) and table[r[7]] == section for r in table), 'relocation in .text')
    sym = sect['.symtab']
    for pos in range(sym[4], sym[4]+sym[5], sym[9]):
        ident, value, size, _, _, index = struct.unpack_from('<IIIBBH', obj, pos)
        if name(table[sym[6]][4]+ident) == 'halation':
            check(table[index] == section and value == 0 and size > 0, 'wrong entry')
            return obj[section[4]:section[4]+section[5]]
    raise SystemExit('FAIL: missing halation entry')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clang', help='clang executable. Exact toolchain needed for a byte match.')
    arg = parser.parse_args()
    cc = [arg.clang] if arg.clang else ['xcrun', 'clang'] if sys.platform == 'darwin' else ['clang']
    print(subprocess.check_output(cc+['--version'], text=True).splitlines()[0])
    src = '\n'.join((D/'src'/f).read_text(encoding='ascii') for f in ['sparse.c','gate19.c'])
    obj = subprocess.run(cc+FLAGS+['-x','c','-c','-','-o','-'], check=True,
                         input=src.encode('ascii'), stdout=subprocess.PIPE).stdout
    code = extract(obj)
    print(len(code), hashlib.sha256(code).hexdigest())
    expected = bytes.fromhex((D/'format/halation.hex').read_text(encoding='ascii'))
    check(len(expected) == 10852 and hashlib.sha256(expected).hexdigest() == SHA, 'kernel file changed')
    check(expected == code, 'not byte-identical. Check clang version and flags. No output generated.')
    print('OK: entry at offset zero, no .text relocations, all ARM bytes match.')


if __name__ == '__main__':
    main()
