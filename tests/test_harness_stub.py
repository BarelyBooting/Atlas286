# SPDX-License-Identifier: MIT
"""M12 integration: the harness return stub (evidence semantics). Unicorn tests return from called ROM routines / INT calls to a stub and stop
emulation when the PC reaches it. That stub used to be the fixed F000:8000; as M12 grew the ROM it became LIVE CODE on both boards, so a routine whose
path crossed it was cut off early and the test read half-run state (a false PASS or FAIL). harness.free_stub(img) now picks the middle of the first
run of >= 16 FFh bytes (free ROM, never executed); Machine.stub carries it.
Usage: python tests/test_harness_stub.py
  H1  the old stub address holds ROM code on BOTH boards (the hazard is real; the bytes and the owning symbol are printed)
  H2  Machine.stub lies inside a run of >= 16 FFh bytes on BOTH boards
  H3  RED: free_stub forced back to the old fixed address makes H2's predicate FAIL (the guard can fail)
  H4  no test or tool under tests/ or tools/ contains a fixed old-stub stop pattern (RED: a temp fixture that does is flagged)
Label U (a model); it proves the harness no longer stops on ROM code, not that any routine is right."""
import sys, re, bisect, pathlib, tempfile; sys.path.insert(0, 'tests')
import harness
from harness import *

ROOT = pathlib.Path(__file__).resolve().parent.parent
BOARDS = ('86box-neat', 'pb686')
OLD = 0x8000
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

IMG = {}
for b in BOARDS:
    IMG[b] = build((), board=b)

def owner(syms, off):
    items = sorted((v, k) for k, v in syms.items() if v <= off and v < 0x10000)
    return '%s+%d' % (items[-1][1], off - items[-1][0]) if items else '?'

# ---- H1: the hazard
for b in BOARDS:
    img, syms = IMG[b]
    blob = img[OLD:OLD + 16]
    check(f'H1 [{b}] the old fixed stub F000:8000 is ROM code, not free space (hazard real)', blob != b'\xFF' * 16, f'F000:8000 = {blob.hex(" ")}  inside {owner(syms, OLD)}')

# ---- H2 / H3: the fix, and its RED
def run_len(img, off):
    lo = off
    while lo > 0 and img[lo - 1] == 0xFF: lo -= 1
    hi = off
    while hi < len(img) and img[hi] == 0xFF: hi += 1
    return hi - lo
def stub_ok(b):
    """True when the machine's stub (as harness.free_stub chose it, through the real Machine constructor) lies inside >= 16 FFh bytes."""
    img, syms = IMG[b]
    m = Machine(img, syms, cmos_default())
    return run_len(img, m.stub) >= 16 and 0 <= m.stub < 0x10000, m.stub, run_len(img, m.stub)

for b in BOARDS:
    ok, st, n = stub_ok(b)
    check(f'H2 [{b}] Machine.stub is inside a run of >= 16 FFh bytes', ok, f'stub=F000:{st:04X} run={n} bytes')

real = harness.free_stub
try:
    harness.free_stub = lambda img, need=16: OLD            # the old behaviour
    for b in BOARDS:
        ok, st, n = stub_ok(b)
        check(f'H3 RED [{b}] with free_stub forced back to F000:8000 the H2 predicate FAILS (guard can fail)', not ok, f'stub=F000:{st:04X} run={n} bytes')
finally:
    harness.free_stub = real
check('H3b the monkeypatch was undone (free_stub is the real one again)', harness.free_stub is real and all(stub_ok(b)[0] for b in BOARDS), '')

# ---- H4: grep guard
_P = [r'0xF800[02]\b', r'\(0x800[02]\)\s*\.to_bytes', r'\b(?:stub|ret|ip|until)\s*(?:=|==)\s*0x800[02]\b']
PATS = [re.compile(p) for p in _P]
def scan(dirs, skip=()):
    hits = []
    for d in dirs:
        for f in sorted(pathlib.Path(d).rglob('*.py')):
            if f.name in skip or f.name == pathlib.Path(__file__).name: continue
            for i, line in enumerate(f.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
                if any(p.search(line) for p in PATS): hits.append(f'{f}:{i}')
    return hits
files = [f for d in ('tests', 'tools') for f in (ROOT / d).rglob('*.py')]
hits = scan([ROOT / 'tests', ROOT / 'tools'])
check(f'H4 no fixed old-stub stop pattern in {len(files)} .py files under tests/ and tools/', not hits, ', '.join(hits[:5]))
with tempfile.TemporaryDirectory() as td:
    fx = pathlib.Path(td) / 'test_fixture_old_stub.py'
    for k, bad in enumerate(('uc.emu_start(pc, ' + '0xF' + '8000, 0, n)', 'ret = ' + '0x80' + '00', 'x((' + '0x80' + '00).to_bytes(2, "little"))', 'if ip == ' + '0x80' + '02: pass')):
        fx.write_text(bad + '\n', encoding='utf-8')
        check(f'H4 RED the guard flags a reintroduced pattern (#{k})', len(scan([td])) == 1, bad)
    fx.write_text('uc.mem_write(0xB8000, b"")\nz = m.stub\nx(0x8000 + 4)\n', encoding='utf-8')
    check('H4b the guard does not flag B8000 / m.stub / unrelated 0x8000 operands', scan([td]) == [], '')

# ---- H5: the STUBTRACE crossing counter is env-gated (OFF in normal runs) and works when on
import os
img, syms = IMG['pb686']
os.environ.pop('STUBTRACE', None)
m = Machine(img, syms, cmos_default())
check('H5a STUBTRACE unset: Machine.uc.emu_start is not wrapped and no fetch counter exists', 'emu_start' not in vars(m.uc) and not harness._TRACE, '')
os.environ['STUBTRACE'] = '1'
try:
    m = Machine(img, syms, cmos_default())
    m.uc.reg_write(UC_X86_REG_CS, 0xF000)
    try: m.uc.emu_start(harness.OLD_STUB, 0, 0, 1)
    except UcError: pass
    check('H5b STUBTRACE=1: one instruction fetched at the old stub address is counted (positive control)', sum(harness._TRACE.values()) == 1, str(dict(harness._TRACE)))
finally:
    os.environ.pop('STUBTRACE', None); harness._TRACE.clear()

print(f'RESULT {tally["PASS"]} PASS, {tally["FAIL"]} FAIL')
sys.exit(1 if tally['FAIL'] else 0)
