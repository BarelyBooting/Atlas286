# SPDX-License-Identifier: MIT
"""M17 B2-05 / M15Q-40 (D143 T-08, T-11): the unused interrupt vectors point at the IRET at F000:FF53 (evidence label U: a model of the CPU, RAM and the 8042; not 86Box, not iron).
    python tests/test_m17_ff53.py [pb686|86box-neat|both]

Before: POST filled every vector 00h-FFh with dummy_int, an IRET in the POST body, and the IBM AT's IRET at F000:FF53 (IRET_AT 0xFF53, src/core/entries.asm)
was pointed at by nothing. After: the fill is F000:FF53 (the label dummy_int moves to that byte; the IRET in the POST body is gone). The vectors Atlas owns are
untouched. Prior art, in our own words: kb/bios-anatomy/prior-art-m17-vector-fill.md.

"Unused" is derived, never typed: all of 00h-FFh minus (the vec_table rows read from the built image + the IRQ vectors 08h-0Fh and 70h-77h, which keep their stray-interrupt
handlers that end the interrupt + the data pointers 1Dh, 1Eh, 1Fh, 41h, 46h that POST installs). An empty population is a refusal.

Rows (each board; POST run to INT 19h in the Unicorn model, no option ROM):
  F1  the byte at F000:FF53 is CFh (IRET) and FF52 is FFh (nothing else moved in front of it); FF54 is E9h (the near JMP of the Print Screen service, M17 B2-04) on the default
      build and CFh under -DM17_NO_PRTSC (was: CFh, the Print Screen address keeping its own IRET). D146/D144: fixture invalidated by an intentional contract change (D143 T-08, B2-04 Print Screen service); semantic assertion retained; no acceptance threshold relaxed
  F2  every unused vector is F000:FF53 after POST
  F3  the unused population is not empty, and the owned population is not empty
  F4  the owned vectors are unchanged: each points at the same symbol(s) as in the -DM17_NO_FF53 build, and none is FF53
  F5  the fixed region E05B-FFEF is byte-identical to the -DM17_NO_FF53 build except the two operand bytes of each near-JMP entry (the handlers behind them moved by the
      byte the IRET in the POST body no longer takes) and the two PB686 lane-parity pad bytes FFECh/FFEDh
  F0  (instrument check, on the -DM17_NO_FF53 build) the derived unused population holds the old fill dummy_int in every vector except stack residue: the derivation is
      complete. D51: 0000:0300-03FF (vectors C0h-FFh) is POST's first stack until ivt_settle, so a few of those vectors hold residue (measured: FDh-FFh); that residue is
      characterisation, not judged, and F2 requires the set of unused vectors that are not FF53 after POST to be exactly that residue (nothing else missed, nothing new)
REDs (each must make the named row FAIL; pb686 unless noted):
  -DM17_NO_FF53                   the old fill:                                         F2 (and F0 holds)
  image copy, fill immediate FF53 -> FF54 (the Print Screen IRET: also a bare IRET)   F2 (the value is exact)
  image copy, the byte at FF53 -> 90h                                                  F1
  image copy, the INT 1Ah row of vec_table -> FF53 (an owned vector overwritten)       F4 (F2 still holds)
Exit 1 on a FAIL or a RED not caught; 2 on COULD-NOT-RUN only."""
import sys, re, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools'))
from harness import *
from memmodel import B1M, cmos_b1
import fixedmap

BOARDS = ('pb686', '86box-neat')
args = sys.argv[1:]
boards = [a for a in args if a in BOARDS] or list(BOARDS)
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600])
def red(name, failed, msg=''):
    tally['PASS' if failed else 'FAIL'] += 1
    print('PASS RED' if failed else 'FAIL RED NOT CAUGHT', name, '|', str(msg)[:600])
def cnr(name, why):
    tally['CNR'] += 1
    print('COULD-NOT-RUN', name, '|', why)
def info(name, msg=''): print('INFO', name, '|', str(msg)[:600])

FF53 = 0xFF53
IRQ_VECS = set(range(0x08, 0x10)) | set(range(0x70, 0x78))
DATA_VECS = {0x1D, 0x1E, 0x1F, 0x41, 0x46}


def consts(board):
    k = {}
    for line in (ROOT / 'build' / board / 'symbols.map').read_text().splitlines():
        mm = re.match(r'^([0-9A-Fa-f]{8})\s+(\S+)\s*$', line)
        if mm: k[mm.group(2)] = int(mm.group(1), 16)
    return k


def get_build(defs, board):
    img, syms = build(tuple(defs), board=board)
    return dict(img=img, syms=syms, k=consts(board), board=board, prtsc='-DM17_NO_PRTSC' not in defs, sv18='-DM18_NO_SV18' not in defs)


def vec_rows(B):
    """{vector: handler offset} from the vec_table rows of the built image"""
    img, s, k = B['img'], B['syms'], B['k']
    vt = s['vec_table']; rows = {}
    for i in range(k['VEC_N']):
        a = int.from_bytes(img[vt + 4 * i:vt + 4 * i + 2], 'little')
        assert a % 4 == 0 and a < 0x400, a
        rows[a // 4] = int.from_bytes(img[vt + 4 * i + 2:vt + 4 * i + 4], 'little')
    return rows


SV18_ZERO = set(range(0x60, 0x68)) | set(range(0x80, 0x100))      # M18 SV-18 (D173, AR-8): 0000:0000 at INT 19h, judged by tests/test_m18_irq.py SV18


def populations(B):
    own = set(vec_rows(B)) | IRQ_VECS | DATA_VECS
    zero = SV18_ZERO if B['sv18'] else set()
    return sorted(own), [v for v in range(256) if v not in own and v not in zero]


def post(img, syms):
    """POST to INT 19h; -> (IVT 0000-03FF, the ROM bytes F000:FF50-FF57, reached)"""
    m = B1M(img, syms, cmos_b1(), ram_kb=640, poison=False)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
    m.add_card(0x3D4)
    a = 0xF0000 + syms['int19']
    cs, ip = m.boot(a, max_insn=150_000_000, max_resets=40)
    return bytes(m.mem(0, 0x400)), bytes(m.mem(0xF0000 + 0xFF50, 8)), (cs << 4) + ip == a


def vec(ivt, v): return (int.from_bytes(ivt[4 * v + 2:4 * v + 4], 'little'), int.from_bytes(ivt[4 * v:4 * v + 2], 'little'))


def names_at(syms, off):
    return frozenset(n for n, a in syms.items() if a == off and '.' not in n)


def rows(B, ivt, rom, resid, other=None):
    """-> {row: (ok, evidence)}; `resid` = the unused vectors POST's own early stack leaves written (D51, below); `other` is the (-DM17_NO_FF53) build and its IVT for F4"""
    own, unused = populations(B)
    r = {}
    r['F1'] = (rom[3] == 0xCF and rom[4] == (0xE9 if B['prtsc'] else 0xCF) and rom[2] == 0xFF, 'F000:FF52..FF54 = %s (FF54 wants %s)' % (rom[2:5].hex(), 'E9' if B['prtsc'] else 'CF'))   # D146/D144: FF54 was CFh unconditionally
    bad = [v for v in unused if vec(ivt, v) != (0xF000, FF53)]
    r['F2'] = (set(bad) == set(resid) and len(unused) > len(resid), '%d unused vectors, %d of them stack residue %s; not FF53 besides that residue: %s' % (
        len(unused), len(resid), ' '.join('%02X' % v for v in sorted(resid)), ' '.join('%02X=%04X:%04X' % ((v,) + vec(ivt, v)) for v in bad if v not in resid)[:300] or 'none') + ('; residue that is not residue: %s' % sorted(set(resid) - set(bad)) if set(resid) - set(bad) else ''))
    r['F3'] = (len(unused) > 0 and len(own) > 0, 'owned %d, unused %d' % (len(own), len(unused)))
    if other is not None:
        OB, oivt = other
        diff = []
        for v in own:
            a, b = vec(ivt, v), vec(oivt, v)
            if a[0] != b[0] or a == (0xF000, FF53) or (a[0] == 0xF000 and (names_at(B['syms'], a[1]) != names_at(OB['syms'], b[1]) or not names_at(B['syms'], a[1]))) or (a[0] != 0xF000 and a != b):
                diff.append('%02X new %04X:%04X (%s) old %04X:%04X (%s)' % (v, a[0], a[1], sorted(names_at(B['syms'], a[1])), b[0], b[1], sorted(names_at(OB['syms'], b[1]))))
        r['F4'] = (not diff, '%d owned vectors compared with the M17_NO_FF53 build; differing: %s' % (len(own), diff[:3]))
    return r


def fixed_region_diff(img_new, img_old):
    """bytes of E05B-FFEF that differ, other than the two operand bytes of each near-JMP entry -> list of offsets"""
    inv, prob = fixedmap.inventory()
    skip = {0xFFEC, 0xFFED}                 # the PB686 lane-parity pad bytes (tools/relcheck.py LANE_PADS): the build sets them so each EPROM lane sums as before, so they follow the image
    for a, d in inv.items():
        if d['kind'] == 'ENTRY': skip |= {a + 1, a + 2}
    return [o for o in range(0xE05B, 0xFFF0) if o not in skip and img_new[o] != img_old[o]], (len(skip) - 2) // 2


def patched(img, off, new):
    b = bytearray(img); b[off:off + len(new)] = new; return bytes(b)


def fill_imm(img):
    """the offset of the 16-bit immediate of the POST 08 fill `mov ax, FF53`, or None when the pattern is not unique below E05B"""
    pat = bytes([0xB8, 0x53, 0xFF]); hits = []; i = img.find(pat, 0, 0xE05B)
    while i >= 0: hits.append(i); i = img.find(pat, i + 1, 0xE05B)
    return hits[0] + 1 if len(hits) == 1 else None


for board in boards:
    try:
        B = get_build((), board)
        O = get_build(('-DM17_NO_FF53',), board)
    except SystemExit as e:
        cnr('[%s] build' % board, str(e)[:300]); continue
    own, unused = populations(B)
    info('[%s] population' % board, 'owned %d: %s' % (len(own), ' '.join('%02X' % v for v in own)))
    info('[%s] unused (these change from F000:%04X, the old dummy_int, to F000:FF53)' % (board, O['syms']['dummy_int']), '%d: %s' % (len(unused), ' '.join('%02X' % v for v in unused)))
    ivt, rom, ok = post(B['img'], B['syms'])
    oivt, orom, ook = post(O['img'], O['syms'])
    if not (ok and ook):
        cnr('[%s] POST reached INT 19h' % board, 'new %s old %s' % (ok, ook)); continue
    resid = [v for v in unused if vec(oivt, v) != (0xF000, O['syms']['dummy_int'])]
    res = rows(B, ivt, rom, resid, other=(O, oivt))
    for k_, (okk, ev) in sorted(res.items()):
        check('%s [%s] %s' % (k_, board, {'F1': 'F000:FF53 is CFh (IRET), FF54 is E9h (the Print Screen JMP), FF52 is FFh', 'F2': 'every unused vector is F000:FF53 after POST',
                                           'F3': 'the owned and the unused populations are not empty', 'F4': 'the owned vectors are unchanged (same symbols as the M17_NO_FF53 build, none is FF53)'}[k_]), okk, ev)
    d, n = fixed_region_diff(B['img'], O['img'])
    check('F5 [%s] the fixed region E05B-FFEF equals the M17_NO_FF53 build except the %d entry JMP operands' % (board, n), not d and n > 10, '%d differing bytes: %s' % (len(d), ' '.join('%04X' % o for o in d[:8])))
    check('F0 [%s] instrument: in the M17_NO_FF53 build every derived unused vector holds the old fill dummy_int, except stack residue inside C0h-FFh (D51: 0000:0300-03FF is the first stack of POST)' % board,
          bool(unused) and all(v >= 0xC0 for v in resid), 'residue (%d): %s' % (len(resid), ' '.join('%02X=%04X:%04X' % ((v,) + vec(oivt, v)) for v in sorted(resid))))
    # the RED builds
    ores = rows(O, oivt, orom, resid)
    red('F2-R [%s] -DM17_NO_FF53 (the old fill): F2 fails' % board, not ores['F2'][0], ores['F2'][1])
    check('F1-P [%s] the -DM17_NO_PRTSC build keeps the bare IRET at FF54 (CFh), FF53 CFh, FF52 FFh (D146/D144: the old F1 expectation, kept as its own case)' % board,
          get_build(('-DM17_NO_PRTSC',), board)['img'][0xFF52:0xFF55] == bytes([0xFF, 0xCF, 0xCF]), 'built from the same source')
    check('F1-O [%s] the old build keeps CFh at FF53 (the byte was already there since D11)' % board, ores['F1'][0], ores['F1'][1])
    if board != 'pb686': continue
    imm = fill_imm(B['img'])
    if imm is None:
        cnr('F2-R2 [pb686] fill immediate FF53 -> FF54', 'the `mov ax, 0FF53h` pattern is not unique below E05B'); continue
    for nm, img2, want in (('F2-R2 image copy, the fill immediate FF53 -> FF54 (the Print Screen entry; a vector there is no longer a bare IRET target, retitled only: D146/D144)', patched(B['img'], imm, bytes([0x54, 0xFF])), 'F2'),
                           ('F1-R image copy, the byte at FF53 -> 90h', patched(B['img'], FF53, b'\x90'), 'F1'),
                           ('F4-R image copy, the INT 1Ah row of vec_table -> FF53', None, 'F4')):
        if img2 is None:
            vt = B['syms']['vec_table']; vr = [vt + 4 * i for i in range(B['k']['VEC_N']) if int.from_bytes(B['img'][vt + 4 * i:vt + 4 * i + 2], 'little') == 0x1A * 4]
            if len(vr) != 1: cnr(nm, 'the INT 1Ah row of vec_table is not unique'); continue
            img2 = patched(B['img'], vr[0] + 2, bytes([0x53, 0xFF]))
        ivt2, rom2, ok2 = post(img2, B['syms'])
        if not ok2: cnr(nm, 'POST did not reach INT 19h'); continue
        r2 = rows(B, ivt2, rom2, resid, other=(O, oivt))
        red('%s [pb686]: %s fails' % (nm, want), not r2[want][0], r2[want][1])
        if want == 'F4': check('F4-R2 [pb686] in that copy F2 still holds (the rows are independent)', r2['F2'][0], r2['F2'][1])

print('\nTOTAL', dict(tally))
sys.exit(1 if tally['FAIL'] else 2 if tally['CNR'] and not tally['PASS'] else 0)
