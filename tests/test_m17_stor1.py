# SPDX-License-Identifier: MIT
"""M17 B2-02 (D143 T-08, finding STOR-1): INT 13h AH=00h with DL >= 80h also resets the diskette controller, as every vendor image does
(kb/bios-anatomy/prior-art-stor.md section 2: the diskette reset runs first, its status is discarded).  Evidence label U: the strict fake FDC and the
ATA model of tests/test_m15_stor.py (imported, not edited); nothing here ran on iron or in 86Box.
    python tests/test_m17_stor1.py        (from the worktree root; builds pb686 and 86box-neat)

Rows (each on both boards):
  S1  AH=00h DL=80h after POST, with 40:3Eh preset to 0Fh (drives recalibrated): AH=0 CF=0, a DOR reset pulse on 3F2h, 40:3Eh = 0 (recalibrate needed), SRST pulse on the disk
  S2  AH=00h DL=00h (regression): DOR pulse, 40:3Eh = 0, no SRST
  S3  AH=0Dh DL=80h (alternate reset, not part of STOR-1): no FDC write at all, 40:3Eh keeps 0Fh, SRST pulse
  S4  AH=01h DL=80h (status): no FDC write, no ATA command
  S5  AH=00h DL=82h (no such disk): AH=01h CF=1 as before, no FDC write
REDs (each build must FAIL the rows named):
  M17_NO_STOR1        the M16 configuration: S1
  BUG_M17_STOR1_0D    AH=0Dh also resets the diskette: S3
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, os, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
_argv = sys.argv; sys.argv = [_argv[0]]
import test_m15_stor as S
sys.argv = _argv

tally = collections.Counter()
RES = {}
def row(name, res):
    if res is None or isinstance(res, S.Refused):
        tally['CNR'] += 1; RES[name] = None; print('COULD-NOT-RUN', name, '|', res or 'build/POST failed'); return
    ok, msg = res
    RES[name] = bool(ok); tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])

def call(board, defs, ax, dl, pre3e=0x0F):
    m = S.mk(board, defs)
    if m is None: return None
    if dl >= 0x80 and m.mem(0x475, 1)[0] < 1: return S.Refused('POST found no fixed disk (40:75 = 0)')
    m.uc.mem_write(0x43E, bytes([pre3e]))
    f0, a0 = len(m.fdc), len(m.ataw)
    ah, cf = m.intr(0x13, ax=ax, dx=dl)
    return ah, cf, m.fdc[f0:], m.ataw[a0:], m.mem(0x43E, 1)[0]

def s1(b, d):
    r = call(b, d, 0x0000, 0x80)
    if r is None or isinstance(r, S.Refused): return r
    ah, cf, fdc, ata, r3e = r
    return (ah == 0 and cf == 0 and S.dor_pulse(fdc) and r3e == 0 and S.srst_pulse(ata)), f'AH={ah:02X} CF={cf} DOR pulse {S.dor_pulse(fdc)} 40:3E={r3e:02X} SRST {S.srst_pulse(ata)}'
def s2(b, d):
    r = call(b, d, 0x0000, 0x00)
    if r is None or isinstance(r, S.Refused): return r
    ah, cf, fdc, ata, r3e = r
    return (ah == 0 and cf == 0 and S.dor_pulse(fdc) and r3e == 0 and not S.srst_pulse(ata)), f'AH={ah:02X} CF={cf} DOR pulse {S.dor_pulse(fdc)} 40:3E={r3e:02X} SRST {S.srst_pulse(ata)}'
def s3(b, d):
    r = call(b, d, 0x0D00, 0x80)
    if r is None or isinstance(r, S.Refused): return r
    ah, cf, fdc, ata, r3e = r
    return (ah == 0 and cf == 0 and not fdc and r3e == 0x0F and S.srst_pulse(ata)), f'AH={ah:02X} CF={cf} FDC writes {len(fdc)} 40:3E={r3e:02X} SRST {S.srst_pulse(ata)}'
def s4(b, d):
    r = call(b, d, 0x0100, 0x80)
    if r is None or isinstance(r, S.Refused): return r
    ah, cf, fdc, ata, r3e = r
    return (not fdc and not ata and r3e == 0x0F), f'AH={ah:02X} CF={cf} FDC writes {len(fdc)} ATA writes {len(ata)} 40:3E={r3e:02X}'
def s5(b, d):
    r = call(b, d, 0x0000, 0x82)
    if r is None or isinstance(r, S.Refused): return r
    ah, cf, fdc, ata, r3e = r
    return (ah == 1 and cf == 1 and not fdc), f'AH={ah:02X} CF={cf} FDC writes {len(fdc)}'

ROWS = (('S1', s1), ('S2', s2), ('S3', s3), ('S4', s4), ('S5', s5))
REDS = ((('-DM17_NO_STOR1',), ('S1',)), (('-DBUG_M17_STOR1_0D',), ('S3',)))

if __name__ == '__main__':
    for bd in ('pb686', '86box-neat'):
        for n, f in ROWS: row(f'{n} [good {bd}]', f(bd, ()))
    good_fails = tally['FAIL']; missed = []
    for defs, names in REDS:
        for bd in ('pb686', '86box-neat'):
            for n, f in ROWS:
                if n not in names: continue
                r = f(bd, defs)
                if r is None or isinstance(r, S.Refused): print('COULD-NOT-RUN RED', ' '.join(defs), bd, n); tally['CNR'] += 1; missed.append(f'{defs}/{bd}:{n}(cnr)'); continue
                print('PASS RED' if not r[0] else 'FAIL RED', ' '.join(defs), bd, ('caught by ' if not r[0] else 'NOT CAUGHT by ') + n, '|', r[1])
                if r[0]: missed.append(f'{defs}/{bd}:{n}')
    for bd in ('pb686', '86box-neat'): S.build((), board=bd)
    print(f"RESULT good builds {good_fails} FAIL, {tally['PASS']} PASS; REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else (2 if tally['CNR'] and not tally['PASS'] else 0))
