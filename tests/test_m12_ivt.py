# SPDX-License-Identifier: MIT
"""M12-IVT (D42 as revised by D51) under Unicorn (U): IVT ownership, POST-stack lifetime, option-ROM hook survival.
Usage: python tests/test_m12_ivt.py      (builds both boards, then one RED build per guard on pb686; `PASS RED ...` = the broken build failed the guard, as required)

THE CONTRACT TESTED (D51): (1) every vector Atlas owns (00h-77h, the range the IBM AT BIOS initialises: handlers, IRQ defaults, data pointers, IRET defaults)
holds its expected value, derived from the built image and its symbol map, before the option-ROM scan and again at INT 19h; the owned list of the contract matrix
(docs/matrix/contract.json, branch m12/matrix) is cross-checked against it when that file is reachable (COULD-NOT-RUN otherwise); (2) the upper-IVT storage
0300h-03FFh (vectors C0h-FFh, POST's first stack, as on the IBM AT) is written by BIOS code only before ivt_settle, i.e. never during or after the option-ROM scan,
and POST's stack after that point is 0000:1000, bounded above the monitor's variables (0A60h); (3) a test option ROM's sentinel hooks survive unchanged to INT 19h,
on every vector it may legally hook (all but the video domain 10h/1Dh/1Fh, see docs/M12-ivt.md), and a ROM that chains INT 08h keeps a working timer.
Residue in the unowned upper vectors is printed as INFO (characterisation, D51), never judged.
Evidence label U: a Python model of the CPU; the option ROMs are test models (their chain table lives in their own segment, which the model maps as RAM).
REDs (each must make the named checks FAIL): BUG_IVT_NOMOVE (pre-M12 stack lifetime) L1 H1; BUG_IVT_STACKLOW (a stack over live owned vectors) O1 L1; BUG_IVT_LATE
(a blanket C0h-FFh cleanup after the scan) H1; BUG_IVT_CLOBBER (an owned vector, 4Ah, corrupted after its final installation) O1 M1; BUG_WD_OFS (pre-M12 INT 08h restore) H1;
BUG_WD_NOPASS (watchdog without pass-through) H2; BUG_HD41_LATE (pre-M12 41h/46h writes after the scan) H1 L2; BUG_FD1E_LATE (pre-M12 1Eh write) H1 (fd_init is an allowed 1Eh writer for L2, so only the hook test can see it)."""
import sys, os, re, json, pathlib, subprocess, tempfile, importlib.util, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/f3')
from harness import *
from memmodel import B1M, cmos_b1
from priv import P, PRIV_SEG, PRIV_PHYS
import ibm_maps

ROOT = pathlib.Path(__file__).resolve().parent.parent
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
def info(name, msg=''): print('INFO', name, '|', msg)
def cnr(name, why): tally['CNR'] += 1; print('COULD-NOT-RUN', name, '|', why)
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def vec(mem, v): return (int.from_bytes(mem[4 * v + 2:4 * v + 4], 'little'), int.from_bytes(mem[4 * v:4 * v + 2], 'little'))

def consts(board):
    k = {}
    for line in (ROOT / 'build' / board / 'symbols.map').read_text().splitlines():
        mm = re.match(r'^([0-9A-Fa-f]{8})\s+(\S+)\s*$', line)
        if mm: k[mm.group(2)] = int(mm.group(1), 16)
    return k

def asm(src):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()

def get_build(defs, board):
    img, syms = build(tuple(defs), board=board)
    return dict(img=img, syms=syms, k=consts(board), board=board, defs=tuple(defs))

CMOS10 = 0x40      # drive A: 1.44 MB (type 4), B: none

def owned_map(B, video_rom=False, prescan=False):
    """vector -> expected (segment, offset) for 00h-77h, derived from the image and its symbols (never typed)"""
    img, s, k = B['img'], B['syms'], B['k']
    own = {v: (0xF000, s['dummy_int']) for v in range(0x78)}
    for v in list(range(0x08, 0x10)) + list(range(0x70, 0x78)):
        own[v] = (0xF000, s['dummy_irq'])
    # M12-PIC (D53/G09, D54): INT 0Fh / INT 77h have their own spurious-aware entries (equal to dummy_irq in a -DBUG_PIC_ALWAYS_EOI build)
    own[0x0F] = (0xF000, s.get('dummy_irq7', s['dummy_irq'])); own[0x77] = (0xF000, s.get('dummy_irq15', s['dummy_irq']))
    vt = s['vec_table']
    for i in range(k['VEC_N']):
        a = int.from_bytes(img[vt + 4 * i:vt + 4 * i + 2], 'little'); h = int.from_bytes(img[vt + 4 * i + 2:vt + 4 * i + 4], 'little')
        assert a % 4 == 0 and a < 0x1E0, a
        own[a // 4] = (0xF000, h)
    own[0x41] = (PRIV_SEG, k['T41']); own[0x46] = (0xF000, s['t46_rom'])
    ta = CMOS10 >> 4
    own[0x1E] = (0xF000, s['fd_dpt_def'] if prescan else s['fd_dpt'] + 11 * (ta if 0 < ta < 6 else 0))   # before the scan: the default ivt_settle installs (F000:EFC7 since M15 L0, fd_dpt_def); fd_init refines it after
    if '-DM18_NO_SV18' not in B.get('defs', ()):                                               # M18 SV-18 (D173, AR-8): the user vectors 60h-67h are 0000:0000, as on the IBM AT
        for v in range(0x60, 0x68):
            own[v] = (0, 0)
    if not video_rom and not prescan:                                                          # vid_init (after the scan, only without a video ROM) sets the C1 tables
        own[0x1D] = (0xF000, s['c1_vpt_tab']); own[0x1F] = (0xF000, s['c1_1f_empty'])
    if '-DM18_NO_IS09' not in B.get('defs', ()) and 'c1_vpt_tab' in s:                         # M18 IS-09 (D176): ivt_settle points 1Dh at the built-in table
        own[0x1D] = (0xF000, s['c1_vpt_tab'])                                                  # before the scan, video ROM or not
    return own

class M12(B1M):
    """B1M + IVT write log with phases + a tick for the Setup window + snapshots at scan_begin and at INT 19h."""
    def __init__(self, B, cmos, **kw):
        super().__init__(B['img'], B['syms'], cmos, ram_kb=kw.pop('ram_kb', 1280), **kw)
        s = B['syms']; self.B = B
        self.add_card(0x3D4)
        self.phase = 'early'; self.log = []; self.snap = {}; self.stk = []
        if 'mon_window' in s: self.uc.mem_write(0xF0000 + s['mon_window'], bytes([0xC3]))
        for name, ph in (('install_vectors', 'post'), ('scan_begin', 'scan'), ('scan_end', 'after')):
            a = 0xF0000 + s[name]
            self.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud, ph=ph, n=name: self._phase(ph, n), None, a, a)
        a = 0xF0000 + s['post_setup_hook.n']
        self.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: uc.mem_write(0x46C, ((rd(self, 0x46C) + 1) & 0xFFFF).to_bytes(2, 'little')), None, a, a)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._w, None, 0, 0xFFF)
        self.syms_sorted = sorted((v, k_) for k_, v in s.items())
    def _phase(self, ph, name):
        if name == 'install_vectors':
            if self.phase == 'early': self.phase = 'post'
            return
        if name == 'scan_begin' and 'pre' not in self.snap:
            self.snap['pre'] = bytes(self.uc.mem_read(0, 0x400)); self.snap['pre_sssp'] = (self.uc.reg_read(UC_X86_REG_SS), self.uc.reg_read(UC_X86_REG_SP))
        self.phase = ph
    def who(self):
        cs = self.uc.reg_read(UC_X86_REG_CS); ip = self.uc.reg_read(UC_X86_REG_EIP)
        if self.uc.reg_read(UC_X86_REG_CR0) & 1 and cs in (0x18, 0x20, 0x38): cs = 0xF000
        if cs != 0xF000: return 'EXTERNAL@%04X' % cs
        import bisect
        i = bisect.bisect_right([a for a, _ in self.syms_sorted], ip) - 1
        return self.syms_sorted[i][1].split('.')[0] if i >= 0 else '?'
    def _w(self, uc, access, a, size, value, ud):
        w = self.who()
        if a < 0x400: self.log.append((a, size, w, self.phase))
        elif self.phase != 'early' and not w.startswith('EXTERNAL'):
            ss, sp = uc.reg_read(UC_X86_REG_SS), uc.reg_read(UC_X86_REG_SP)
            if ss == 0 and a < 0x1000 and abs(a - sp) < 0x40: self.stk.append(a)

def post(B, rom=None, video_rom=None, warm=False, until='int19', rom_c0=None):
    m = M12(B, cmos_b1(False))
    m.cmos[0x10] = CMOS10; fix_sums(m.cmos)
    if video_rom is not None:
        m.fake_vga = lambda: m.uc.mem_write(0xC0000, video_rom)
    if rom is not None: m.extra = [(0xC8000, rom)]
    if rom_c0 is not None: m.fake_vga = lambda: m.uc.mem_write(0xC0000, rom_c0)      # D59: a ROM in the video window (scan phase 1), i.e. one that runs BEFORE Atlas's disk and floppy init
    cs, ip = m.boot(0xF0000 + B['syms'][until], max_insn=150_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == 0xF0000 + B['syms'][until]
    m.snap['end'] = bytes(m.mem(0, 0x400))
    if warm:                                    # Ctrl-Alt-Del: 40:72 = 1234h, 8042 system flag set; the upper IVT filled with junk an OS might have left
        m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little')); m.kbc_status |= 4
        m.uc.mem_write(0x300, bytes((i * 37 + 11) & 255 for i in range(0x100)))
        m.phase = 'early'; m.log.clear(); m.stk.clear(); m.snap = {}
        cs, ip = m.boot(0xF0000 + B['syms'][until], max_insn=150_000_000, max_resets=40)
        m.reached = (cs << 4) + ip == 0xF0000 + B['syms'][until]
        m.snap['end'] = bytes(m.mem(0, 0x400))
    return m

def owned_bad(mem, own, rom_owned=()):
    return ['%02X=%04X:%04X want %04X:%04X' % ((v,) + vec(mem, v) + own[v]) for v in range(0x78) if v not in rom_owned and vec(mem, v) != own[v]]

# ---- the sentinel option ROM: hooks every vector in HOOK at init (chain stubs for code vectors, its own tables for data vectors)
DATA = {0x1E: 11, 0x41: 16, 0x46: 16}
HOOK = [v for v in range(256) if v not in (0x10, 0x1D, 0x1F)]
def sentinel_rom(B, hook=HOOK):
    img, s = B['img'], B['syms']
    lst = ''.join('dw %d, %s\n' % (4 * v, ('tab%02X' % v) if v in DATA else 'stub + %d' % (5 * v)) for v in hook)
    def tab(v): return img[s['fd_dpt']:s['fd_dpt'] + 11] if v == 0x1E else bytes(16)
    tabs = ''.join('tab%02X: db %s\n' % (v, ', '.join(str(b) for b in tab(v))) for v in DATA)
    body = asm('''org 0
        db 0x55, 0xAA, 16
        push ds
        push es
        pusha
        cld
        xor ax, ax
        mov ds, ax
        push cs
        pop es
        xor si, si
        mov di, chain
        mov cx, 0x200
        rep movsw               ; the old IVT, for the chain stubs
        mov si, list
.l:     cs lodsw
        cmp ax, 0xFFFF
        je .d
        mov di, ax
        cs lodsw
        mov [di], ax
        mov [di + 2], cs
        jmp .l
.d:     popa
        pop es
        pop ds
        retf
        times 0x100 - ($ - $$) db 0
list:
''' + lst + '''dw 0xFFFF
''' + tabs + '''times 0x800 - ($ - $$) db 0
stub:
%assign i 0
%rep 256
        jmp far [cs:chain + 4 * i]
%assign i i + 1
%endrep
chain:  times 1024 db 0
        times 0x2000 - ($ - $$) db 0
''')
    r = bytearray(body)
    r[-1] = 0; r[-1] = (-sum(r)) & 255
    want = {}
    for v in hook:
        want[v] = (0xC800, None)
    return bytes(r), want

def sentinel_values(B, rom, seg=0xC800):
    """the (segment, offset) the ROM installs, read back from its list (so the test never retypes them)"""
    out = {}
    j = 0x100                                               # the list is at offset 100h of the ROM
    while True:
        a = int.from_bytes(rom[j:j + 2], 'little')
        if a == 0xFFFF: break
        out[a // 4] = (seg, int.from_bytes(rom[j + 2:j + 4], 'little')); j += 4
    return out

def video_rom_model():
    """an EGA/VGA-shaped option ROM at C000: moves INT 10h to 42h, owns INT 10h (an IRET handler), sets 43h (a font) and 6Dh"""
    b = asm('''org 0
        db 0x55, 0xAA, 4
        push ds
        xor ax, ax
        mov ds, ax
        mov ax, [0x40]
        mov [0x108], ax
        mov ax, [0x42]
        mov [0x10A], ax
        mov word [0x40], h10
        mov [0x42], cs
        mov word [0x10C], font
        mov [0x10E], cs
        mov word [0x1B4], h10
        mov [0x1B6], cs
        pop ds
        retf
h10:    iret
font:   times 64 db 0
        times 0x800 - ($ - $$) db 0
''')
    r = bytearray(b); r[-1] = 0; r[-1] = (-sum(r)) & 255
    return bytes(r)

def load_suite():
    spec = importlib.util.spec_from_file_location('rs232suite', ROOT / 'tools' / 'serial' / 'rs232-suite.py')
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod

def matrix_ivt():
    p = ROOT / 'docs' / 'matrix' / 'contract.json'
    if p.exists(): return json.loads(p.read_text())['ivt'], str(p.relative_to(ROOT))
    r = subprocess.run(['git', 'show', 'm12/matrix:docs/matrix/contract.json'], cwd=ROOT, capture_output=True, text=True)
    if r.returncode == 0: return json.loads(r.stdout)['ivt'], 'git show m12/matrix:docs/matrix/contract.json'
    return None, 'docs/matrix/contract.json not in this tree and branch m12/matrix not reachable'

# ======================================================================================================================== the checks, per build
def ownership(B, tag):
    m = post(B)
    own = owned_map(B)
    ok = m.reached and 'pre' in m.snap
    bp, be = owned_bad(m.snap.get('pre', bytes(0x400)), owned_map(B, prescan=True)), owned_bad(m.snap['end'], own)
    check(f'O1 [{tag}] all 120 owned vectors 00h-77h hold the values derived from the image (vec_table, IRQ defaults, data pointers 1Dh/1Eh/1Fh/41h/46h, IRET default) before the option-ROM scan AND at INT 19h',
          ok and not bp and not be, f'reached={m.reached} pre-scan wrong: {bp[:4]} at INT 19h wrong: {be[:4]}')
    return m, own

def lifetime(m, tag):
    up = [(hex(a), w, ph) for a, sz, w, ph in m.log if a >= 0x300 and ph != 'early' and not w.startswith('EXTERNAL')]
    sssp = m.snap.get('pre_sssp')
    low = min(m.stk) if m.stk else None
    check(f'L1 [{tag}] POST stack lifetime: BIOS code writes the upper-IVT storage 0300h-03FFh only before ivt_settle (phase early); none during or after the option-ROM scan; at the scan SS:SP = 0000:0FFE (the call into scan_begin) and the deepest POST push after the move stays at or above 0A60h (above the monitor variables)',
          m.reached and not up and sssp == (0, 0x0FFE) and low is not None and low >= 0xA60, f'late upper writes {len(up)} {up[:3]}; SS:SP at scan {sssp}; deepest stack byte {hex(low) if low else None}')
    return low

def late_writers(m, tag):
    allowed = {('scan_end', 0x08), ('fd_init', 0x1E), ('vid_init', 0x1D), ('vid_init', 0x1F), ('a20_test', 0x00)}
    bad = sorted({(w, hex(a // 4)) for a, sz, w, ph in m.log if ph == 'after' and a < 0x1E0 and not w.startswith('EXTERNAL') and (w, a // 4) not in allowed})
    check(f'L2 [{tag}] after the option-ROM scan BIOS code writes owned vectors only through the ownership-checked writers (scan_end 08h, fd_init 1Eh, vid_init 1Dh/1Fh while INT 10h is Atlas\'s, a20_test\'s restored probe of 0000:0000)',
          m.reached and not bad, f'other writers: {bad[:6]}')

def hooks(B, tag, early=False):
    """early=True (D59): the sentinel ROM sits at C000 (scan phase 1) instead of C800, so it hooks BEFORE hd_tables / fd_init run: the only place a late Atlas write to
    41h/46h/1Eh can still be seen (a ROM at C800 now runs after all of Atlas's own init, which is what D59 is for)"""
    rom, _ = sentinel_rom(B)
    want = sentinel_values(B, rom, 0xC000 if early else 0xC800)
    m = post(B, rom_c0=rom) if early else post(B, rom=rom)
    lost = ['%02X now %04X:%04X' % ((v,) + vec(m.snap['end'], v)) for v, val in want.items() if vec(m.snap['end'], v) != val]
    check(f'H1 [{tag}] a sentinel option ROM at C800 hooks {len(want)} vectors (every one but the video domain 10h/1Dh/1Fh; chain stubs, own 1Eh/41h/46h tables): every hook is unchanged at INT 19h',
          m.reached and len(want) == len(HOOK) and not lost, f'reached={m.reached} lost {len(lost)}: {lost[:6]}')
    return m, want

def timer_chain(m, tag):
    WDC = PRIV_PHYS + P['OPT_WDC']                                      # M15 OROMCLN: the watchdog count is in the private block (it was 0:05F0)
    t0 = rd(m, 0x46C); w0 = rd(m, WDC)
    for _ in range(5):
        try: m.int(0x08)
        except UcError as e: print('ERR', e); break
    t1 = rd(m, 0x46C); w1 = rd(m, WDC)
    check(f'H2 [{tag}] after POST the ROM\'s INT 08h hook chains to the watchdog and the watchdog passes each tick on to int08: 5 ticks through the vector advance 40:6C by 5 and leave the watchdog count alone',
          (t1 - t0) & 0xFFFF == 5 and w1 == w0, f'40:6C {t0}->{t1}, watchdog count {w0}->{w1}, INT 08h {vec(m.mem(0, 0x400), 8)}')

def monitor_v05(B, tag, suite):
    sys.path.insert(0, str(ROOT / 'tests'))
    import test_m11_serial as T
    u = T.Uart(0x3F8, '8250')
    m = T.M11(B['img'], B['syms'], cmos_default(), ram_kb=640, uarts=[u])
    m.add_card(0x3D4)
    m.boot(0xF0000 + B['syms']['post_setup_hook'])
    u.tx.clear(); u.rx[:] = list(b'ATLAS!' + b'db 0:0 400\r' + b'db f000:ff54 3\r' + b'boot\r')     # M17 B2-04: FF54 read as the live suite reads it (its R03 stub list)
    try: m.call('mon_window', max_insn=60_000_000)
    except UcError as e: print('ERR', e)
    t = bytes(u.tx).decode('latin1')
    lines = t.replace(chr(13), '').split(chr(10))
    def dump(cmd, seg, off, n):
        i = next((k for k, l in enumerate(lines) if l.strip().endswith(cmd)), None)
        body = []
        for l in (lines[i + 1:] if i is not None else []):
            if not suite.DUMP_RE.match(l): break
            body.append(l)
        return suite.parse_dump(body, seg, off, n) if body else (None, 'no dump lines')
    data, why = dump('db 0:0 400', 0, 0, 0x400)
    if data is None:
        cnr(f'M1 [{tag}] V05 through the monitor', f'the monitor dump of 0:0-3FF did not parse: {why}; tail {t[-200:]!r}'); return None
    ff54, why54 = dump('db f000:ff54 3', 0xF000, 0xFF54, 3)
    img = B['img'][-0x10000:]
    i05 = B['syms'].get('int05')
    # M17 B2-04: the FF54 bytes the monitor read are the image's, and the rule's derived handler is the int05 symbol (absent under -DM17_NO_PRTSC: then FF54 is an IRET)
    k5, want5, txt5 = suite.v05_int05_expect(ff54)
    check(f'M1b [{tag}] F000:FF54 through the monitor equals the image ({img[0xFF54:0xFF57].hex(" ")}) and the INT 05h expectation it derives matches the symbol map (int05 {"%04X" % i05 if i05 is not None else "absent"})',
          ff54 is not None and bytes(ff54) == img[0xFF54:0xFF57] and ((k5 == 'handler' and want5 == (0xF000, i05)) if i05 is not None else k5 == 'default'), f'{why54 if ff54 is None else txt5}')
    v = [vec(data, i) for i in range(256)]
    ok, det, why = suite.v05_owned_defaults(v, ff54)
    check(f'M1 [{tag}] the serial suite\'s V05 rule (rs232-suite.v05_owned_defaults), applied to the IVT this ROM\'s own monitor dumps (db 0:0 400) during POST, passes', ok, why)
    if tag != 'RED':      # M17 B2-04 both ways on this board's real dump: 05h moved to the other form, or to a wrong F000 address, must FAIL the same rule
        others = [v[x] for x in suite.V05_OWNED if x != 0x05]; dflt = max(set(others), key=others.count)
        wrong = (0xF000, ((want5[1] if k5 == 'handler' else dflt[1]) + 1) & 0xFFFF)
        for what, val in ((('05h left at the default %04X:%04X' % dflt) if k5 == 'handler' else '05h set to F000:%04X (as if a handler)' % ((i05 or 0x4111)), dflt if k5 == 'handler' else (0xF000, i05 or 0x4111)),
                          ('05h set to a wrong F000 address %04X:%04X' % wrong, wrong)):
            vm = list(v); vm[0x05] = val
            okm, _, whym = suite.v05_owned_defaults(vm, ff54)
            check(f'M1x [{tag}] fixture: the dumped IVT with {what} FAILS the V05 rule', not okm, whym)
        okn, _, whyn = suite.v05_owned_defaults(v, None)
        check(f'M1n [{tag}] fixture: the V05 rule given no F000:FF54 bytes does not pass (05h cannot be judged)', not okn, whyn)
        if all(v[x] == (0, 0) for x in suite.V05_USER):      # M18 SV-18 (D173): the user vectors are zero; the rule takes all eight zero or all eight the default
            vp = list(v); vp[0x60] = dflt
            okp, _, whyp = suite.v05_owned_defaults(vp, ff54)
            check(f'M1z [{tag}] fixture: 60h set back to the default while 61h-67h stay 0000:0000 FAILS the V05 rule (all eight or none)', not okp, whyp)
            vd = list(v)
            for x in suite.V05_USER: vd[x] = dflt
            okd, _, whyd = suite.v05_owned_defaults(vd, ff54)
            check(f'M1z [{tag}] fixture: all of 60h-67h at the default (the M17 form) passes the V05 rule', okd, whyd)
    return ok

def probe_restores(board):
    """A1b: the probe the A1 rule names puts back every word it writes (first call of a cold POST). RED: its two `mov [0], si` NOPed in a copy of the image."""
    B = get_build((), board)
    if 'base_probe' not in B['syms']:
        cnr(f'A1b [{board}] base_probe puts back every word it probes', 'no base_probe symbol in this build'); return
    lo, ret = B['syms']['base_probe'], B['syms']['base_probe.sized'] + 4
    at = [i for i in range(lo, ret) if B['img'][-0x10000:][i:i + 4] == bytes([0x89, 0x36, 0, 0])]
    def changed(img):
        m = M12(dict(B, img=img), cmos_default())
        before = []
        read = lambda: [bytes(m.uc.mem_read(k * 1024, 2)) for k in range(640)]
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: before or before.append(read()), None, 0xF0000 + lo, 0xF0000 + lo)
        m.boot(0xF0000 + ret)
        return [k for k, (a, b) in enumerate(zip(before[0], read())) if a != b] if before else None
    good = changed(B['img'])
    check(f'A1b [{board}] base_probe puts back every word it probes, 0 to 639 KB', len(at) == 2 and good == [], f'restores found {len(at)}; KB changed: {good if good is None else good[:6]}')
    bad = bytearray(B['img'])
    for i in at: bad[len(bad) - 0x10000 + i:len(bad) - 0x10000 + i + 4] = b'\x90' * 4
    red = changed(bytes(bad))
    check(f'A1bx [{board}] fixture: with the restores NOPed the same check sees changed words', bool(red), f'KB changed: {red and red[:6]} ({red and len(red)} in all)')

def audit_ivt(defs, tag):
    import audit
    m, img, syms = audit.run(list(defs), 'pb686')
    rows, un = audit.classify_ivt(m)
    written = sum(1 for r in rows if r[3])
    check(f'A1 [{tag}] the F3 audit (tools/f3/audit.py, RULES_IVT) of a cold POST, its INT script and a Setup save: {written} vectors written by ROM code, ZERO unexplained IVT writes (a push into 0300h-03FFh after ivt_settle has no rule)',
          written > 20 and not un, f'{len(un)} unexplained: {[(u["vector"], u["by"], u["phase"]) for u in un[:4]]}')

# ======================================================================================================================== run
suite = load_suite()
audit_ivt((), 'pb686')
for b_ in ('pb686', '86box-neat'): probe_restores(b_)
mtx, mtx_src = matrix_ivt()
for board in ('pb686', '86box-neat'):
    B = get_build((), board)
    m, own = ownership(B, board)
    if mtx is None:
        cnr(f'O2 [{board}] contract-matrix cross-check', mtx_src)
    else:
        names = {v: k for k, v in B['syms'].items()}
        bad = []
        for row in mtx:
            v = int(row['vec'].rstrip('h'), 16)
            sym = re.search(r'Atlas ROM: (\w+)', row['owner'])
            if v not in own: bad.append((row['vec'], 'not in 00h-77h')); continue
            if row['how'] == 'vec_table' and sym and own[v] != (0xF000, B['syms'][sym.group(1)]): bad.append((row['vec'], row['owner'], own[v]))
            if row['how'] == 'default' and own[v][1] not in (B['syms']['dummy_int'], B['syms']['dummy_irq'], B['syms'].get('dummy_irq7'), B['syms'].get('dummy_irq15')): bad.append((row['vec'], 'default?', own[v]))
        check(f'O2 [{board}] every vector the contract matrix lists ({len(mtx)} rows, {mtx_src}) is inside the owned set and agrees with it (vec_table handler / IRET default)', not bad and len(mtx) > 20, str(bad[:4]))
    lifetime(m, board); late_writers(m, board)
    res = [v for v in range(0xC0, 0x100) if vec(m.snap['end'], v) != (0xF000, B['syms']['dummy_int'])]
    info(f'C1 [{board}] characterisation (D51, not judged): unowned upper vectors C0h-FFh holding something other than the POST 08 fill at INT 19h', f'{len(res)}: {" ".join("%02X" % v for v in res[:16])}')
    mh, want = hooks(B, board)
    timer_chain(mh, board)
    mv = post(B, video_rom=video_rom_model())
    ownv = owned_map(B, video_rom=True)
    rom_owned = {0x10, 0x42, 0x43, 0x6D}
    exp = {0x10: (0xC000, None), 0x42: (0xF000, B['syms']['int10']), 0x43: (0xC000, None), 0x6D: (0xC000, None)}
    vb = owned_bad(mv.snap['end'], ownv, rom_owned) + ['%02X=%04X:%04X' % ((v,) + vec(mv.snap['end'], v)) for v, (sg, of) in exp.items() if vec(mv.snap['end'], v)[0] != sg or (of is not None and vec(mv.snap['end'], v)[1] != of)]
    check(f'O3 [{board}] with an EGA/VGA-shaped video ROM (10h -> C000, old 10h -> 42h, 43h font, 6Dh): the ROM\'s four vectors survive and every other owned vector is as derived (1Dh/1Fh stay the IRET default: C1 does not run)', mv.reached and not vb, str(vb[:5]))
    mw = post(B, warm=True)
    bw = owned_bad(mw.snap['end'], own)
    upw = [(hex(a), w) for a, sz, w, ph in mw.log if a >= 0x300 and ph != 'early' and not w.startswith('EXTERNAL')]
    check(f'W1 [{board}] warm POST (Ctrl-Alt-Del, upper IVT pre-filled with junk): owned vectors as derived at INT 19h, no upper-IVT write after ivt_settle', mw.reached and not bw and not upw, f'wrong {bw[:4]} late upper writes {upw[:3]}')
    monitor_v05(get_build(('-DATLAS_MONITOR',), board), board, suite)      # 0.96: V05 is read through the monitor, a build option
    monitor_v05(get_build(('-DATLAS_MONITOR', '-DM17_NO_PRTSC'), board), board + ' -DM17_NO_PRTSC', suite)      # M17 B2-04: the switch restores the M16 IVT; 05h is the default again and V05 must pass

# the hook test's population: an empty hook list would be a refusal, not a pass
check('P1 the sentinel ROM\'s hook list is the whole IVT minus the video domain (derived: 253 vectors)', len(HOOK) == 253, str(len(HOOK)))

good_fails = tally['FAIL']
# ---- RED builds (pb686): each must FAIL the guard it targets
missed = []
def red(d, fn):
    B = get_build((d,) + RED_EXTRA.get(d, ()), 'pb686')
    TRIP_RED[0] = True          # M18 AR-25 (D194): a balance-byte trip inside a deliberate RED build is an INFO line
    try:
        caught = fn(B)
    finally:
        TRIP_RED[0] = False
    print('PASS RED' if caught else 'FAIL RED', d, 'caught' if caught else 'NOT CAUGHT')
    if not caught: missed.append(d)
def guard_fails(before):
    return tally['FAIL'] > before
def r_lifetime_hooks(B):
    f0 = tally['FAIL']; m = post(B); lifetime(m, 'RED'); f1 = tally['FAIL']; hooks(B, 'RED'); f2 = tally['FAIL']; audit_ivt(B['defs'], 'RED'); return f1 > f0 and f2 > f1 and tally['FAIL'] > f2
def r_owned_lifetime(B):
    f0 = tally['FAIL']; m, _ = ownership(B, 'RED'); f1 = tally['FAIL']; lifetime(m, 'RED'); return f1 > f0 and tally['FAIL'] > f1
def r_hooks(B):
    f0 = tally['FAIL']; hooks(B, 'RED'); return tally['FAIL'] > f0
def r_clobber(B):
    f0 = tally['FAIL']; ownership(B, 'RED'); f1 = tally['FAIL']; monitor_v05(get_build(B['defs'] + ('-DATLAS_MONITOR',), B['board']), 'RED', suite); return f1 > f0 and tally['FAIL'] > f1
def r_timer(B):
    f0 = tally['FAIL']; m, _ = hooks(B, 'RED'); f1 = tally['FAIL']; timer_chain(m, 'RED'); return tally['FAIL'] > f1
def r_hooks_late(B):
    f0 = tally['FAIL']; hooks(B, 'RED', early=True); f1 = tally['FAIL']; m = post(B); late_writers(m, 'RED'); return f1 > f0 and tally['FAIL'] > f1
def r_hooks_early(B):
    f0 = tally['FAIL']; hooks(B, 'RED', early=True); return tally['FAIL'] > f0
RED_EXTRA = {'-DBUG_IVT_NOMOVE': ('-DM18_NO_SV18',)}      # M18 SV-18 (D173): this fixture keeps POST's stack in 0300h-03FFh; SV-18's zeroing of 80h-FFh would wipe it and stop POST before the lifetime rows judge
for d, fn in (('-DBUG_IVT_NOMOVE', r_lifetime_hooks), ('-DBUG_IVT_STACKLOW', r_owned_lifetime), ('-DBUG_IVT_LATE', r_hooks), ('-DBUG_IVT_CLOBBER', r_clobber),
              ('-DBUG_WD_OFS', r_hooks), ('-DBUG_WD_NOPASS', r_timer), ('-DBUG_HD41_LATE', r_hooks_late), ('-DBUG_FD1E_LATE', r_hooks_early)):
    red(d, fn)
print(f"RESULT good builds: {tally['PASS']} PASS lines so far, {good_fails} FAIL; REDs missed: {missed or 'none'}; could-not-run {tally['CNR']}")
sys.exit(1 if good_fails or missed else (2 if tally['CNR'] else 0))      # UXP2 UX-X-01: a could-not-run check exits 2, never 0
