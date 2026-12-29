# SPDX-License-Identifier: MIT
"""tools/romsplit.py. No NASM, no Unicorn. python tests/test_romsplit.py   Exit 0 all PASS, 1 any FAIL.
The pair of a board that tools/build.py splits itself is not needed: P2 states the rule on known bytes (offset 0 goes to EVEN)."""
import hashlib, json, pathlib, random, subprocess, sys, tempfile

TOOL = pathlib.Path(__file__).resolve().parent.parent / 'tools' / 'romsplit.py'
bad = 0


def check(name, ok, msg=''):
    global bad
    bad += not ok
    print('PASS' if ok else 'FAIL', name, '|', msg)


def tool(*a):
    r = subprocess.run([sys.executable, str(TOOL), *map(str, a)], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


with tempfile.TemporaryDirectory(prefix='romsplit-') as t:
    t = pathlib.Path(t)
    img = bytearray(random.Random(286).randbytes(65536))
    img[0:4], img[0xFFF0] = b'\x10\x21\x32\x43', 0xEA
    img[0xFFFF] = (img[0xFFFF] - sum(img)) & 255
    src = t / 'ROM.BIN'; src.write_bytes(img)
    man = t / 'ROM.manifest.json'
    man.write_text(json.dumps(dict(files=[dict(name='ROM.BIN', sha256=hashlib.sha256(img).hexdigest())])))
    rc, out = tool(src, t / 'o', '--manifest', man)
    ev, od = t / 'o' / 'ROM-LOW-EVEN.BIN', t / 'o' / 'ROM-HIGH-ODD.BIN'
    e, o = (p.read_bytes() if p.exists() else b'' for p in (ev, od))
    check('P1 a good image is split', rc == 0 and len(e) == len(o) == 32768, out)
    check('P2 even bytes to EVEN, odd bytes to ODD, jump byte in EVEN', e[:2] == b'\x10\x32' and o[:2] == b'\x21\x43' and e[0x7FF8:0x7FF9] == b'\xEA', '%s %s' % (e[:2].hex(), o[:2].hex()))
    check('P3 --check accepts the pair', tool('--check', ev, od, src)[0] == 0)
    check('R1 --check fails a swapped pair', tool('--check', od, ev, src)[0] == 1)
    check('R2 an existing file is not overwritten', tool(src, t / 'o')[0] == 2)
    d = bytearray(img); d[100] ^= 1
    n = bytearray(img); n[0xFFF0] = 0x90; n[1] = (n[1] + 0xEA - 0x90) & 255
    for name, b, extra in (('R3 a damaged image', d, ()), ('R4 no jump at FFF0h', n, ()), ('R5 a 32 KB file', img[0::2], ()), ('R6 another file than the manifest names', None, ('--manifest', man))):
        f = t / 'ROM.BIN' if b is None else t / 'X.BIN'
        if b is None:
            b = bytearray(img); b[10] = (b[10] + 1) & 255; b[11] = (b[11] - 1) & 255
        f.write_bytes(b)
        rc, out = tool(f, t / 'bad', *extra)
        check(name + ' is refused, nothing written', rc == 2 and out.startswith('REFUSED') and not list((t / 'bad').glob('*') if (t / 'bad').exists() else []), out)
    check('R7 a missing file is refused', tool(t / 'none.bin', t / 'bad')[0] == 2)
sys.exit(1 if bad else 0)
