# SPDX-License-Identifier: MIT
"""M17 B2-03 (D143 T-08, finding B2-1): the master 8237's channels 0-3 are MASKED when POST hands over to INT 19h.  Evidence label U: models of the CPU, RAM, the
8237 mask registers (replayed from the OUT log) and, for the floppy rows, the strict fake FDC of tests/test_floppy_m9f.py; nothing here ran on iron or in 86Box.
    python tests/test_m17_dmamask.py        (from the worktree root; builds pb686 and 86box-neat, then the REDs)

Why: every vendor image read (kb/bios-anatomy/prior-art-m17-dma-end-masks.md) leaves channels 0, 1 and 3 masked at INT 19h and unmasks channel 2 only in its
floppy DMA setup.  Atlas's POST ends with `out 0Fh, 0` (all four unmasked, src/core/post.asm), so a stray DREQ on an unmasked channel could start a transfer with the
address and count registers POST left.  The change masks the four master channels at the hand-off, in the one place that runs before INT 19h on a cold POST and in the
one place that runs before INT 19h after shutdown 04h.  It does not touch the slave controller (channel 4 stays the unmasked cascade, 5-7 masked) or the PIC masks.

The mask state is replayed from the OUT log of the machine (master: 0Dh master clear = all four masked, 0Ah single, 0Eh clear-all, 0Fh write-all; slave: DAh, D4h,
DCh, DEh), so the check reads what the BIOS wrote, in order, never a typed constant.

Rows (each on pb686 and 86box-neat unless noted):
  DM1  cold POST, at INT 19h's entry: master mask register = 0Fh (channels 0-3 all masked)
  DM2  the same moment: slave mask register = 0Eh (channel 4 cascade unmasked, 5-7 masked) -- the slave is as POST (M15 B2) left it
  DM3  shutdown 04h after a session that left every DMA channel unmasked (both controllers' masks start at 00h in the replay): at INT 19h's entry the master mask is 0Fh
  DM4  the PIC is not touched by the new code: the OUT log of a cold POST, with the DMA-controller ports removed, is the same sequence on this build as on the
       -DM17_NO_DMAMASK build of the same board (the new code adds DMA-port writes only)
  DM5  floppy, strict fake FDC (pb686 and 86box-neat), POST run to INT 19h's entry with the FDC model attached:
       a  the model's channel 2 is masked at the hand-off (and the replayed master mask is 0Fh)
       b  INT 13h AH=02h reads boot sector (cyl 0, head 0, sector 1) of a pre-formatted 1.44 MB disk after POST: AH = 0 and the 512 bytes equal the sector
       c  after that read the replayed master mask is 0Bh: channel 2 unmasked by the floppy path, channels 0, 1 and 3 still masked, as in the vendor images
  DM5R control for DM5b: the same read on an image whose fd_dma ends with `mov al, 6` (mask channel 2) instead of `mov al, 2` fails (AH != 0), so DM5b is able to
       see a channel left masked
REDs (each build must FAIL the rows named; each is both a switch and a mutant kind):
  M17_NO_DMAMASK        the M16 configuration (tools/m17_changes.json): DM1, DM3, DM5a
  BUG_M17_DMA_ONE       only channel 0 is masked (single-mask write): DM1, DM3, DM5a
  BUG_M17_DMA_SLAVE     the slave is masked as well (write-all DEh, 0Fh): DM2
  BUG_M17_DMA_NO04      the mask is missing from the shutdown 04h path: DM3
  BUG_M17_DMA_PIC       a PIC mask write is added next to the DMA write: DM4
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, os, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
_argv = sys.argv; sys.argv = [_argv[0]]
import test_m14_g2 as G2                         # G2M (Machine + 8259 models + OUT log), cold_post, the 04h session helpers
from harness import *
# the strict fake FDC (RF) of test_floppy_m9f.py, executed up to its section A as test_floppy_m9g.py does (one model); it builds pb686 once at import
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))
sys.argv = _argv

tally = collections.Counter()
RES = {}
QUIET = [False]            # the base (-DM17_NO_DMAMASK) build is run only to derive DM4's expected log: its own DM1/DM3 failures are not rows of this run
def row(name, ok, msg=''):
    ok = bool(ok)
    RES[name] = ok
    if QUIET[0]: return ok
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])
    return ok
def info(name, msg=''): print('INFO', name, '|', str(msg)[:300])

PORTS_M = dict(clear=0x0D, single=0x0A, clrall=0x0E, wrall=0x0F)
PORTS_S = dict(clear=0xDA, single=0xD4, clrall=0xDC, wrall=0xDE)
def replay(pw, m0=0x0F, s0=0x0F):
    """-> (master mask, slave mask) after the OUT log `pw`, [(index, port, value)] of the master-mask writes; the 8237A mask registers are write-only, so the model is the log"""
    st = {'m': m0, 's': s0}; wrote = []
    for i, (p, v) in enumerate(pw):
        for k, P_ in (('m', PORTS_M), ('s', PORTS_S)):
            if p == P_['clear']: st[k] = 0x0F
            elif p == P_['clrall']: st[k] = 0x00
            elif p == P_['wrall']: st[k] = v & 0x0F
            elif p == P_['single']: st[k] = (st[k] | 1 << (v & 3)) if v & 4 else (st[k] & ~(1 << (v & 3)) & 0x0F)
            else: continue
            if k == 'm': wrote.append((i, p, v))
    return st['m'], st['s'], wrote

def dma_port(p): return p in (0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F) or p in range(0xC0, 0xE0) or 0x81 <= p <= 0x8F

# ---------------------------------------------------------------------------------------------------------- DM1-DM4 (the hand-off)
def handoff_rows(B, tag):
    img, syms = B
    m = G2.cold_post(B)
    row(f'DM0 [{tag}] precondition: the cold POST reached INT 19h', m.reached, f'reached={m.reached}')
    mm, sm, wrote = replay(m.pw)
    last = f'last master mask write: port {wrote[-1][1]:02X}h value {wrote[-1][2]:02X}h' if wrote else 'no master mask write'
    row(f'DM1 [{tag}] at INT 19h entry the master mask register is 0Fh (channels 0-3 masked)', mm == 0x0F, f'master={mm:02X}h; {last}')
    row(f'DM2 [{tag}] at INT 19h entry the slave mask register is 0Eh (channel 4 cascade open, 5-7 masked)', sm == 0x0E, f'slave={sm:02X}h')
    cold_pw = list(m.pw)
    # shutdown 04h: the dead session left both controllers fully unmasked
    G2.program_pics(m, misr=0x01, sisr=0x01)
    G2.wr(m, 0x19 * 4, 0x5100); G2.wr(m, 0x19 * 4 + 2, 0)
    m.uc.mem_write(0x5100, bytes([0x2E, 0xD9, 0x3E, 0x00, 0x52, 0xEB, 0xFE]))
    G2.wr(m, 0x5200, 0xDEAD)
    m.uc.reg_write(UC_X86_REG_FPCW, 0x0272)
    m.cmos[0x0F] = 4; m.kbc_status |= 4; m.pw = []; m.f1 = 0; m.cmos_writes = []
    cs, ip = m.boot(0x5105, max_insn=3_000_000)
    at = (cs << 4) + ip
    mm4, sm4, wrote4 = replay(m.pw, m0=0x00, s0=0x00)
    row(f'DM3 [{tag}] shutdown 04h after a session that left DMA unmasked: at INT 19h entry the master mask is 0Fh', at == 0x5105 and mm4 == 0x0F, f'at={at:X} master={mm4:02X}h (log has {len(wrote4)} master mask writes)')
    return [(p, v) for p, v in cold_pw if not dma_port(p)]

# ---------------------------------------------------------------------------------------------------------- DM5 (the floppy path after the hand-off)
SECTOR = bytes((i * 7 + 3) & 255 for i in range(512))
class RFL(RF):
    """the strict fake FDC with an OUT log (the master mask is replayed from it, next to the model's own channel 2 mask)"""
    def __init__(s, *a, **k):
        s.pw = []
        super().__init__(*a, **k)
    def _out(s, uc, port, size, val, ud):
        s.pw.append((port, val & 255))
        super()._out(uc, port, size, val, ud)

def floppy_post(image, sy):
    global syms
    keep = syms
    syms = sy
    try:
        c = cmos_default(); c[0x10] = 4 << 4; fix_sums(c)
        m = RFL(image, sy, c, ram_kb=640)
        if 'mon_window' in sy: m.uc.mem_write(0xF0000 + sy['mon_window'], bytes([0xC3]))
        m.uc.mem_write(0xF0000 + sy['post_setup_hook'], bytes([0xC3]))
        m.add_card(0x3D4)
        cs, ip = m.boot(0xF0000 + sy['int19'], max_insn=60_000_000)
        m.reached = (cs << 4) + ip == 0xF0000 + sy['int19']
        m.preformat(boot=SECTOR)
        return m
    finally:
        syms = keep

def floppy_read(m):
    t0 = m.tick()
    r = m.int(0x13, ax=0x0201, cx=0x0001, dx=0x0000, bx=0x7C00, es=0, max_insn=40_000_000)
    return r['ax'] >> 8, bytes(m.mem(0x7C00, 512))

def floppy_rows(B, tag, image_override=None, control=False):
    img_, sy = B
    image = image_override or img_
    m = floppy_post(image, sy)
    mm0, _, _ = replay(m.pw)
    if not control:
        row(f'DM5a [{tag}] floppy model after POST: channel 2 masked at the hand-off (model mask {m.dma["mask"]}, replayed master {mm0:02X}h)', m.reached and m.dma['mask'] == 1 and mm0 == 0x0F, f'reached={m.reached}')
    ah, data = floppy_read(m)
    mm1, _, _ = replay(m.pw)
    if control:
        row(f'DM5R [{tag}] control: fd_dma left masking channel 2 -> the read after POST fails (AH={ah:02X})', m.reached and ah != 0, f'AH={ah:02X}')
        return
    row(f'DM5b [{tag}] INT 13h AH=02h after POST reads boot sector 1 of the pre-formatted disk: AH=0 and the 512 bytes match', m.reached and ah == 0 and data == SECTOR, f'AH={ah:02X} match={data == SECTOR}')
    row(f'DM5c [{tag}] after the read the master mask is 0Bh (channel 2 unmasked by the floppy path; 0, 1, 3 still masked)', mm1 == 0x0B and m.dma['mask'] == 0, f'replayed master={mm1:02X}h model ch2 mask={m.dma["mask"]}')

def mask_ch2_image(B):
    """a copy of the built image whose fd_dma ends `mov al, 6 / out 0Ah, al` (mask channel 2) where it has `mov al, 2 / out 0Ah, al` (unmask); one site, inside fd_dma"""
    img_, sy = B
    b = bytearray(img_); lo = sy['fd_dma']; seg = bytes(b[lo:lo + 80])
    old = bytes.fromhex('b002e60a'); i = seg.rfind(old)
    if i < 0 or seg.find(old) != i: return None
    b[lo + i + 1] = 6
    return bytes(b)

# ---------------------------------------------------------------------------------------------------------- driver
cache = {}
def B(defs, board):
    k = (tuple(defs), board)
    if k not in cache: cache[k] = build(tuple(defs), board=board)
    return cache[k]

def run_all(defs, label):
    out = {}
    for bd in ('pb686', '86box-neat'):
        tag = f'{label} {bd}'
        out[bd] = handoff_rows(B(defs, bd), tag)
        floppy_rows(B(defs, bd), tag)
    return out

REDS = (((('-DM17_NO_DMAMASK',), ('DM1', 'DM3', 'DM5a')), 'the M16 configuration: the four channels stay unmasked'),
        ((('-DBUG_M17_DMA_ONE',), ('DM1', 'DM3', 'DM5a')), 'only channel 0 masked'),
        ((('-DBUG_M17_DMA_SLAVE',), ('DM2',)), 'the slave masked too (cascade closed)'),
        ((('-DBUG_M17_DMA_NO04',), ('DM3',)), 'the shutdown 04h path left out'),
        ((('-DBUG_M17_DMA_PIC',), ('DM4',)), 'a PIC mask write added beside the DMA write'))

if __name__ == '__main__':
    good = run_all((), 'good')
    # DM4: PIC writes unchanged by the new code, derived from the no-change build of the same board
    QUIET[0] = True
    base = {bd: handoff_rows(B(('-DM17_NO_DMAMASK',), bd), 'base ' + bd) for bd in ('pb686', '86box-neat')}
    QUIET[0] = False
    for bd in ('pb686', '86box-neat'):
        row(f'DM4 [good {bd}] the cold-POST OUT log without DMA-controller ports equals the -DM17_NO_DMAMASK build\'s', good[bd] == base[bd], f'{len(good[bd])} vs {len(base[bd])} non-DMA writes')
    # control: the floppy read fails when fd_dma leaves channel 2 masked
    for bd in ('pb686', '86box-neat'):
        bb = B((), bd); alt = mask_ch2_image(bb)
        if alt is None: print('COULD-NOT-RUN DM5R', bd, 'the fd_dma unmask site was not found exactly once'); tally['CNR'] += 1
        else: floppy_rows(bb, f'good {bd}', image_override=alt, control=True)
    good_fails = tally['FAIL']
    missed = []
    for (defs, names), why in REDS:
        RES.clear()
        saved = tally.copy()
        res_by_board = {}
        for bd in ('pb686', '86box-neat'):
            handoff_pf = handoff_rows(B(defs, bd), f'RED {bd} ' + ' '.join(d[2:] for d in defs))
            floppy_rows(B(defs, bd), f'RED {bd} ' + ' '.join(d[2:] for d in defs))
            res_by_board[bd] = dict(RES)
            if 'DM4' in names:
                base_ = base[bd]
                row(f'DM4 [RED {bd} {defs[0][2:]}] the cold-POST OUT log without DMA ports equals the base build\'s', handoff_pf == base_, f'{len(handoff_pf)} vs {len(base_)}')
                res_by_board[bd] = dict(RES)
        for n in names:
            for bd, res in res_by_board.items():
                hit = [k for k, v in res.items() if k.startswith(n + ' ') and not v]
                print(('PASS RED' if hit else 'FAIL RED'), ' '.join(defs), bd, ('caught by ' if hit else 'NOT CAUGHT by ') + n, '|', why)
                if not hit: missed.append(f'{" ".join(defs)}/{bd}:{n}')
        # the RED runs' own FAIL lines are expected: they do not count as good-build failures
        tally.clear(); tally.update(saved)
    # leave build/ holding the good images (build() overwrites the board's output)
    for bd in ('pb686', '86box-neat'): build((), board=bd)
    print(f"RESULT good builds {good_fails} FAIL, {tally['PASS']} PASS; REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else (2 if tally['CNR'] and not tally['PASS'] else 0))
