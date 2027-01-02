# SPDX-License-Identifier: MIT
"""M12-D59 under Unicorn (U): POST order and option-ROM lifecycle (docs/M12-d59.md).
Usage: python tests/test_m12_d59.py      (builds pb686 and 86box-neat; then one RED build per switch on pb686; `PASS RED ...` = the broken build failed the named guards)

THE ORDER TESTED (D59): video ROMs C000-C7FF; built-in video if needed; Atlas's base-memory validation (F7h minimum, B1 RAM test), floppy / fixed-disk init, CMOS,
equipment word; THEN the general option ROMs C800-DFFF; after that point 40:13 is externally mutable (never F7h, INT 12h returns the BDA value), 40:75 and the
INT 13h/1Eh/41h/46h a ROM changed are preserved, no RAM test runs again, nothing is written back over a ROM's reserved memory.
Model: tests/memmodel.B1M (poisoned RAM: a never-written cell reads a nonzero poison, 640 KB, no extended memory), an optional modelled ATA channel (tests/ata_model.py),
option ROMs that are test models. Evidence label U (a model of the CPU and of RAM; no timing except in G1; not iron, not 86Box).
Every check derives its expectations from the built image, its symbol map, or the model ROM's own text; none is typed.

checks and the RED switch that must make each one FAIL (pb686):
  R1 a ROM at C800 lowers 40:13 by 1 KB: POST reaches INT 19h (no F7h), 40:13 and INT 12h = the lowered value      BUG_D59_INSIST, BUG_D59_RESTORE_KB, BUG_D59_ONESCAN
  R2 the data the ROM left in the reserved KB is intact at INT 19h and no BIOS code wrote there after the ROM returned  BUG_D59_RAM_LATE, BUG_D59_ONESCAN
  R3 nothing after the late scan writes 40:13, 40:75 or the vectors 13h/1Eh/41h/46h (the ROM's values survive)          BUG_D59_RESTORE_KB, BUG_D59_HD_LATE, BUG_D59_ONESCAN
  D1 a disk ROM adds a disk (inc 40:75) after Atlas counted its own: the count is Atlas's + 1 at INT 19h; no Atlas disk: the ROM's 1   BUG_D59_HD_LATE, BUG_D59_ONESCAN
  O1 the order of events (derived from hooks on the image's own symbols)                                               BUG_D59_ONESCAN, BUG_D59_RAM_LATE, BUG_D59_HD_LATE, BUG_D59_VIDLATE
  O2 INT 1Dh/1Fh hold Atlas's built-in tables when the first C800 ROM starts (and a ROM's own survive)                BUG_D59_ONESCAN
  O3 a video ROM that is bigger than C000-C7FF: its inner bytes past C800 are not scanned a second time              BUG_D59_RESCAN
  V1 no-ROM and video-ROM-only configurations end in the same state as the pre-D59 order (BUG_D59_ONESCAN build = the old order; screen text, IVT, BDA,
     private block, CMOS writes)                                                                                      BUG_D59_VIDLATE (video-only), BUG_D59_HD_LATE (the line order with a disk)
  G1 a hung ROM at C800 is still abandoned by the watchdog (phase 2 abort path): POST reaches INT 19h, OPT_WD = 1, OPT_SEG = C800   (no RED: the abort path is shared with
     the T3 of test_m12_ivt_timer; this is the phase-2 twin, driven red below with BUG_WD_OFF)                         BUG_WD_OFF
"""
import sys, re, pathlib, subprocess, tempfile, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/m9e')
from harness import *
from memmodel import B1M, cmos_b1
from priv import P, PH, PRIV_SEG, PRIV_PHYS
from screen import Screen, CLEAR
from ata_model import AtaDev, AtaIde

ROOT = pathlib.Path(__file__).resolve().parent.parent
tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
def info(name, msg=''): print('INFO', name, '|', msg)
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')
def vec(m, v): return (rd(m, 4 * v + 2), rd(m, 4 * v))

def asm(src):
    d = tempfile.mkdtemp()
    p = pathlib.Path(d) / 's.asm'; p.write_text('bits 16\ncpu 286\norg 0\n' + src)
    subprocess.run([NASM, '-f', 'bin', '-o', d + '/s.bin', str(p)], check=True)
    return (pathlib.Path(d) / 's.bin').read_bytes()

def rom(body, blocks=8):
    b = bytearray(asm('db 0x55, 0xAA, %d\n' % blocks + body).ljust(blocks * 512, b'\0'))
    b[-1] = 0; b[-1] = (-sum(b)) & 255
    return bytes(b)

# ---- the option ROMs (test models) ------------------------------------------------------------------------------------------------------------------
PAT0 = 0x1000                                          # the reserved KB holds the words PAT0 + i (never zero, never the poison)
RESERVE = rom(f'''
        push ds
        push es
        pusha
        mov ax, 0x40
        mov ds, ax
        dec word [0x13]                 ; a ROM reserves the top KB of base memory, as XTIDE's full mode does
        mov ax, [0x13]
        mov cl, 6
        shl ax, cl
        mov es, ax                      ; ES = the reserved KB
        xor di, di
        mov cx, 512
        mov ax, {PAT0}
        cld
.l:     stosw
        inc ax
        loop .l
        popa
        pop es
        pop ds
        retf
''')

DISKROM = rom('''
        push ds
        pusha
        xor ax, ax
        mov ds, ax
        mov ax, [0x13 * 4]
        mov [chain], ax
        mov ax, [0x13 * 4 + 2]
        mov [chain + 2], ax
        mov word [0x13 * 4], h13
        mov [0x13 * 4 + 2], cs
        mov word [0x41 * 4], tab
        mov [0x41 * 4 + 2], cs
        mov word [0x46 * 4], tab
        mov [0x46 * 4 + 2], cs
        mov word [0x1E * 4], tab
        mov [0x1E * 4 + 2], cs
        mov word [0x1D * 4], tab        ; a ROM may also replace the video tables
        mov [0x1D * 4 + 2], cs
        mov ax, 0x40
        mov ds, ax
        inc byte [0x75]                 ; the ROM's disk, numbered after the system BIOS's
        popa
        pop ds
        retf
h13:    jmp far [cs:chain]
chain:  dd 0
tab:    times 16 db 0
''')
def big_video():
    """a 40 KB video ROM at C000 that contains a complete, valid ROM image at C800"""
    inner = rom('''
        push ds
        xor ax, ax
        mov ds, ax
        inc byte [0x4F1]                ; the inner image's counter: must stay 0
        pop ds
        retf
''', blocks=1)
    outer_body = '''
        push ds
        xor ax, ax
        mov ds, ax
        inc byte [0x4F0]                ; the outer (video) ROM's init ran
        pop ds
        retf
'''
    b = bytearray(asm('db 0x55, 0xAA, 80\n' + outer_body).ljust(80 * 512, b'\0'))     # 40 KB: C000-C9FFF
    b[0x8000:0x8000 + len(inner)] = inner              # at C800 (32 KB into the ROM)
    b[-1] = 0; b[-1] = (-sum(b)) & 255
    return bytes(b)

HUNG = rom('''
        sti
.h:     jmp .h
''', blocks=4)
RETROM = rom('        retf\n', blocks=1)

def video_rom_model():
    """an EGA/VGA-shaped video ROM at C000: moves INT 10h to 42h, owns INT 10h (an IRET handler), sets 43h (a font) and 6Dh"""
    return rom('''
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
''', blocks=4)

# ---- the machine ----------------------------------------------------------------------------------------------------------------------------------
def disk(sectors=4096):
    b = bytearray(sectors * 512); b[0:8] = b'D59DISK0'; b[510:512] = b'\x55\xAA'
    return AtaDev(sectors, lba=True, model='D59 TEST DISK', serial='D590001', content=bytes(b))

class M(B1M):
    """B1M (640 KB, poisoned) + an ordered event log (first fetch at each symbol / ROM window) + writers into the watched ranges after the late ROM returned."""
    WATCH = ('memtest_post', 'hd_init', 'atapi_init', 'cmos_post', 'fd_init', 'cmos_apply', 'vid_init', 'a20_post', 'led_post', 'scan_begin', 'scan_end', 'post_scratch_clear')
    def __init__(self, B, ide=None, rom_c0=None, rom_c8=None):
        super().__init__(B['img'], B['syms'], cmos_b1(False), ram_kb=640)
        s = B['syms']; self.B = B
        self.add_card(0x3D4)
        self.ide = ide
        if 'mon_window' in s: self.uc.mem_write(0xF0000 + s['mon_window'], bytes([0xC3]))
        self.uc.mem_write(0xF0000 + s['post_setup_hook'], bytes([0xC3]))
        self.rom_c0 = rom_c0
        if rom_c0 is not None: self.fake_vga = lambda: self.uc.mem_write(0xC0000, rom_c0)
        if rom_c8 is not None: self.extra = [(0xC8000, rom_c8)]
        self.events, self.calls = [], collections.Counter()
        self.seen = set(); self.after_rom = False; self.late_w = []; self.snap = {}
        self.hooked = False
        for n in self.WATCH:
            if n in s:
                a = 0xF0000 + s[n]
                self.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud, n=n: self._ev(n), None, a, a)
        self.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: self._ev('rom1'), None, 0xC0000, 0xC7FFF)
        self.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: self._ev('rom2'), None, 0xC8000, 0xDFFFF)
        b = 0xF0000 + s['entry.back']
        self.uc.hook_add(UC_HOOK_CODE, self._back, None, b, b)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._w, None, 0x400, 0x4FF)           # the BDA
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._w, None, 0x0, 0x3FF)             # the IVT
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._w, None, 0x9F000, 0x9FFFF)       # the top of base memory (the reserved KB, and the private block below PRIV_PHYS is above 0x9FC00)
    def _ev(self, n):
        self.calls[n] += 1
        if n in self.seen: return
        self.seen.add(n); self.events.append(n)
        if n == 'rom2':                                                   # the first fetch from the late window: what the machine looks like as the first C800 ROM starts
            self.snap['rom2_at'] = {v: vec(self, v) for v in (0x10, 0x1D, 0x1F, 0x13, 0x41, 0x46, 0x1E)}
            self.snap['rom2_kb'] = rd(self, 0x413)
    def _back(self, uc, addr, size, ud):
        home = self.mem(0x412, 1)[0] & 0x70                                # the code of the top (priv_home); 0 in a build whose block has the constant place
        blk = (0x2FC0 + (home << 8)) * 16 if home else PH('OPT_CUR') - P['OPT_CUR']
        if rd(self, blk + P['OPT_CUR']) >= 0xC800:                           # a ROM of the late phase just returned (or was abandoned) (M15 OROMCLN: OPT_CUR, the start POST
                                                                        # captured before the call; 0:05F2 is no longer written by the FULL build)
            self.after_rom = True
            self.snap['back_at'] = len(self.events)
    def _w(self, uc, access, a, size, value, ud):
        if not self.after_rom: return
        cs = uc.reg_read(UC_X86_REG_CS)
        if cs == 0xF000 or (uc.reg_read(UC_X86_REG_CR0) & 1):          # BIOS code (or its protected-mode windows), not the ROM
            self.late_w.append((a, size, value & ((1 << 8 * size) - 1), cs))

def post(B, ide=None, rom_c0=None, rom_c8=None, until='int19', max_insn=150_000_000):
    m = M(B, ide=ide, rom_c0=rom_c0, rom_c8=rom_c8)
    cs, ip = m.boot(0xF0000 + B['syms'][until], max_insn=max_insn, max_resets=40)
    m.reached = (cs << 4) + ip == 0xF0000 + B['syms'][until]
    m.last = m.last_post
    m.vecs = {v: vec(m, v) for v in range(256)}
    return m

def get_build(defs, board):
    img, syms = build(tuple(defs), board=board)
    return dict(img=img, syms=syms, board=board, defs=tuple(defs))

def text(m):
    """what POST left on the screen (every cell, whatever its colour: 0.94 draws labels and values in their own) and the lines it wrote to COM1, whose order the report no longer shows"""
    b = m.mem(0xB8000, 4000)[::2].decode('latin1')  # screen-textonly: POST report and notice texts only; no colour is asserted here
    return '\n'.join([re.sub(r' {2,}', '  ', b[r * 80:r * 80 + 80]) for r in range(25)] + bytes(m.post_com).decode('latin1').replace('\r', '').split('\n'))

# ---- the checks -----------------------------------------------------------------------------------------------------------------------------------
def r123(B, tag):
    """R1 R2 R3 with the reserving ROM."""
    m = post(B, rom_c8=RESERVE)
    kb0 = 639
    kb = rd(m, 0x413)
    i12 = None
    try: i12 = m.int(0x12)['ax']
    except UcError as e: print('ERR', e)
    check(f'R1 [{tag}] a ROM at C800 that lowers 40:13 by 1 KB (639 -> 638) and keeps data there: POST reaches INT 19h (never the F7h RAM-SM halt), 40:13 = 638 and INT 12h returns 638',
          m.reached and kb == kb0 - 1 and i12 == kb0 - 1 and m.last != 0xF7, f'reached={m.reached} last POST code {m.last:02X} 40:13={kb} INT 12h={i12}')
    base = (kb0 - 1) * 1024
    want = b''.join(((PAT0 + i) & 0xFFFF).to_bytes(2, 'little') for i in range(512))
    got = m.mem(base, 1024)
    bad = [w for w in m.late_w if base <= w[0] < base + 1024]
    check(f'R2 [{tag}] the KB the ROM reserved (physical {base:05X}h) holds the ROM\'s data unchanged at INT 19h, and no BIOS code wrote into it after the ROM returned (not the B1 RAM test, not a fill)',
          m.reached and got == want and not bad, f'reached={m.reached} intact={got == want} BIOS writes into it after the ROM: {len(bad)} {[(hex(a), hex(v)) for a, sz, v, cs in bad[:3]]}')
    return m

def r3(B, tag):
    """R3 and D1 with the disk ROM; with and without an Atlas disk."""
    out = {}
    for label, ide_f in (('Atlas disk present', lambda: AtaIde(master=disk())), ('no Atlas disk', lambda: None)):
        m0 = post(B, ide=ide_f())                                          # the same machine without the ROM: Atlas's own count
        m = post(B, ide=ide_f(), rom_c8=DISKROM)
        n0, n1 = rd(m0, 0x475, 1), rd(m, 0x475, 1)
        rv = {v: m.vecs[v] for v in (0x13, 0x41, 0x46, 0x1E, 0x1D)}
        ent = {v: m.snap.get('rom2_at', {}).get(v) for v in (0x13, 0x41, 0x46, 0x1E)}
        ours = [v for v in rv if rv[v][0] != 0xC800]
        check(f'D1 [{tag}] a disk ROM at C800 increments 40:75 after Atlas counted its own ({label}): the count at INT 19h is Atlas\'s ({n0}) + 1',
              m0.reached and m.reached and n1 == n0 + 1, f'Atlas alone {n0}, with the ROM {n1}; reached={m0.reached},{m.reached}')
        late = [(hex(a), w) for a, sz, w, cs in m.late_w if a in (0x475,) or 0x4 * 0x13 <= a < 0x4 * 0x13 + 4 or 0x4 * 0x1E <= a < 0x4 * 0x1E + 4 or 0x4 * 0x41 <= a < 0x4 * 0x41 + 4 or 0x4 * 0x46 <= a < 0x4 * 0x46 + 4 or a in (0x413, 0x414)]
        check(f'R3 [{tag}] ({label}) after the late ROM returned nothing writes 40:13, 40:75 or the vectors 13h/1Eh/41h/46h, and the ROM\'s hooks (13h, 1Eh, 41h, 46h, and 1Dh) are all still the ROM\'s at INT 19h',
              m.reached and not late and not ours, f'late BIOS writes {late[:4]}; vectors no longer the ROM\'s: {["%02X" % v for v in ours]}')
        out[label] = (m0, m)
    return out

def order(B, tag):
    m = post(B, ide=AtaIde(master=disk()), rom_c8=RESERVE)
    ev = m.events
    want = ['rom1', 'vid_init', 'memtest_post', 'hd_init', 'atapi_init', 'cmos_post', 'fd_init', 'cmos_apply', 'rom2', 'a20_post', 'led_post']
    want = [w for w in want if w not in ('atapi_init', 'fd_init') or w in B['syms']]    # atapi / floppy are board features: required wherever the image has the routine
    got = [e for e in ev if e in want]
    check(f'O1 [{tag}] the order of events: video ROM (C000-C7FF) -> built-in video -> RAM test -> disk init -> CMOS -> floppy -> equipment word -> first C800 ROM fetch -> A20 test -> LED/keyboard; each exactly once (RAM test and disk init never again)',
          m.reached and got == want and m.calls['memtest_post'] == 1 and m.calls['hd_init'] == 1, f'events {got}; calls memtest={m.calls["memtest_post"]} hd_init={m.calls["hd_init"]}; wanted {want}')
    i1d, i1f = m.snap.get('rom2_at', {}).get(0x1D), m.snap.get('rom2_at', {}).get(0x1F)
    s = B['syms']
    check(f'O2 [{tag}] when the first C800 ROM starts, INT 10h is Atlas\'s and INT 1Dh / 1Fh already hold the built-in tables (c1_vpt_tab, c1_1f_empty): established before the late scan (D55 item 2)',
          m.reached and m.snap.get('rom2_at', {}).get(0x10, (0, 0))[0] == 0xF000 and i1d == (0xF000, s['c1_vpt_tab']) and i1f == (0xF000, s['c1_1f_empty']),
          f'10h={m.snap.get("rom2_at", {}).get(0x10)} 1Dh={i1d} 1Fh={i1f} want {(0xF000, s["c1_vpt_tab"])} {(0xF000, s["c1_1f_empty"])}')
    return m

def o3(B, tag):
    m = post(B, rom_c0=big_video())
    c0, c1 = rd(m, 0x4F0, 1), rd(m, 0x4F1, 1)
    check(f'O3 [{tag}] a 40 KB video ROM at C000 that contains a complete valid ROM image at C800: the outer ROM runs once, the inner image (inside it, past C800) is NOT scanned and run a second time',
          m.reached and c0 == 1 and c1 == 0, f'reached={m.reached} outer init count {c0}, inner image init count {c1}')

def symname(m, seg, off):
    """a code address as a symbol name (images of different layouts compare by name, not by offset); other segments stay numeric"""
    if seg != 0xF000: return '%04X:%04X' % (seg, off)
    t = [(v, k) for k, v in m.syms.items() if v <= off and v < 0x10000]
    v, k = max(t) if t else (0, '?')
    return '%s+%d' % (k, off - v)

def state(m):
    """everything a configuration leaves behind that this change could move. Names, not offsets, for code addresses; the banner stamp (it names the build's switches) removed"""
    scr = chr(10).join(l.rstrip() for l in re.sub(r' (BUG|NO)_\w+', '', text(m)).split(chr(10)))
    ivt = [symname(m, vec(m, v)[0], vec(m, v)[1]) for v in range(0xC0)]       # C0h-FFh are unowned stack residue (D51), return addresses that move with the layout
    return dict(screen=scr, ivt=ivt, bda=bytearray(m.mem(0x400, 0x100)), priv=bytearray(m.mem(PRIV_PHYS, 0x400)),
                low=m.mem(0x500, 0x560), cmos=bytes(m.cmos), cmosw=list(m.cmos_writes))   # 0500-0A5F: scratch, CMOS shadow, Setup and monitor variables; 0A60-0FFF is POST's stack residue (return addresses = code offsets)

VOL_BDA = range(0x6C, 0x70)                           # the tick count (a model artefact: instruction timing)
def diff_states(a, b):
    out = []
    if a['screen'] != b['screen']: out.append('screen text differs')
    if a['ivt'] != b['ivt']: out.append('IVT differs at %s' % [hex(v) for v in range(0xC0) if a['ivt'][v] != b['ivt'][v]][:6])
    d = [hex(i) for i in range(0x100) if i not in VOL_BDA and a['bda'][i] != b['bda'][i]]
    if d: out.append('BDA differs at 40:%s' % d[:8])
    d = [hex(i) for i in range(0x400) if a['priv'][i] != b['priv'][i]]
    if d: out.append('private block differs at %s' % d[:8])
    d = [hex(0x500 + i) for i in range(0x560) if a['low'][i] != b['low'][i]]
    if d: out.append('0:0500-0A5F differs at %s' % d[:8])
    if a['cmos'] != b['cmos']: out.append('CMOS differs')
    if a['cmosw'] != b['cmosw']: out.append('CMOS write sequence differs')
    return out

def configs():
    return (('no ROM, no disk', lambda: dict()),
            ('no ROM, ATA disk', lambda: dict(ide=AtaIde(master=disk()))),
            ('video ROM only, ATA disk', lambda: dict(ide=AtaIde(master=disk()), rom_c0=video_rom_model())))

def v1(B, ref, tag, only=None):
    res = {}
    for name, mk in configs():
        if only and name not in only: continue
        a = post(B, **mk()); b = post(ref, **mk())
        d = diff_states(state(a), state(b)) if a.reached and b.reached else ['did not reach INT 19h: %s %s' % (a.reached, b.reached)]
        check(f'V1 [{tag}] configuration "{name}": the end state (screen text, IVT by symbol name, BDA but the tick count, private block, 0:0500-0A5F, CMOS and its write sequence) equals the pre-D59 order\'s (BUG_D59_ONESCAN build)',
              not d, '; '.join(d) if d else 'identical')
        res[name] = d
    return res

def g1(B, tag):
    import atiemu, atirun
    Tfast = dict(cpu_mhz=12.0, rom_us=0.0, io_us=0.0, vram_us=0.0, clocks=6, rom_clocks=3000, max_s=120)
    ports = atiemu.NullPorts()
    m = atiemu.make_machine(Machine, B['img'], B['syms'], cmos_default(), ports, RETROM)
    if 'mon_window' in B['syms']: m.uc.mem_write(0xF0000 + B['syms']['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + B['syms']['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.extra = [(0xC8000, HUNG)]
    st = {}
    def late_cost(uc, a, sz, ud): st['t'] += 250.0                      # a fetch from the late window costs what a C000 one does in the T3 model
    m.uc.hook_add(UC_HOOK_CODE, late_cost, None, 0xC8000, 0xDFFFF)
    for a, b in m.extra: m.uc.mem_write(a, b)
    at = atirun.timed_boot(m, ports, st, B['syms'], 0xF0000 + B['syms']['int19'], Tfast)
    wd = m.mem(PH('OPT_WD'), 1)[0]; sg = int.from_bytes(m.mem(PH('OPT_SEG'), 2), 'little')
    ok = at == (0xF000, B['syms']['int19']) and wd == 1 and sg == 0xC800 and 25e6 < st['t'] < 90e6
    check(f'G1 [{tag}] a ROM at C800 that never returns is abandoned by the watchdog after about 30 s (phase 2 abort path): POST reaches INT 19h, OPT_WD = 1, OPT_SEG = C800h, the POST line is printed after the late scan',
          ok, f'reached={at == (0xF000, B["syms"]["int19"])} OPT_WD={wd} OPT_SEG={sg:04X} virtual {st["t"] / 1e6:.1f} s')

# ---- run ------------------------------------------------------------------------------------------------------------------------------------------
if __name__ == '__main__':
    refs = {}
    for board in ('pb686', '86box-neat'):
        B = get_build((), board)
        ref = get_build(('-DBUG_D59_ONESCAN',), board)
        r123(B, board)
        r3(B, board)
        order(B, board)
        o3(B, board)
        v1(B, ref, board)
        if board == 'pb686':
            g1(B, board)
            mv = post(B, rom_c0=RESERVE)       # INFO, not a gate (docs/M12-d59.md, question for the owner): the same reserving ROM in the VIDEO window runs before Atlas's minimum check
            info('I1 [pb686] a ROM in C000-C7FF (phase 1) that lowers 40:13 by 1 KB', 'reached INT 19h = %s, last POST code %02X, 40:13 = %d (F7h = the Atlas minimum, checked after phase 1 and before the RAM test: a video ROM is not given the late-ROM freedom)'
                 % (mv.reached, mv.last, rd(mv, 0x413)))
    good_fails = tally['FAIL']
    # ---- RED builds (pb686): each must FAIL the guards it targets (and the tally of FAIL lines must grow)
    missed = []
    Bg = get_build((), 'pb686')
    def red(d, fns):
        B = get_build((d,), 'pb686')
        caught_all = True
        for name, fn in fns:
            f0 = tally['FAIL']
            fn(B)
            c = tally['FAIL'] > f0
            print('PASS RED' if c else 'FAIL RED', d, ('caught by ' if c else 'NOT CAUGHT by ') + name)
            caught_all &= c
        if not caught_all: missed.append(d)
    ref_pb = get_build(('-DBUG_D59_ONESCAN',), 'pb686')
    R1 = ('R1', lambda B: r123(B, 'RED'))
    R3 = ('R3/D1', lambda B: r3(B, 'RED'))
    O1 = ('O1/O2', lambda B: order(B, 'RED'))
    red('-DBUG_D59_INSIST', [R1])
    red('-DBUG_D59_RESTORE_KB', [R1, R3])
    red('-DBUG_D59_RAM_LATE', [R1, O1])
    red('-DBUG_D59_HD_LATE', [R3, O1, ('V1 (disk line order)', lambda B: v1(B, ref_pb, 'RED', only=('no ROM, ATA disk',)))])
    red('-DBUG_D59_ONESCAN', [R1, R3, O1])
    red('-DBUG_D59_VIDLATE', [O1, ('V1 (video-only)', lambda B: v1(B, ref_pb, 'RED', only=('video ROM only, ATA disk',)))])
    red('-DBUG_D59_RESCAN', [('O3', lambda B: o3(B, 'RED'))])
    red('-DBUG_WD_OFF', [('G1', lambda B: g1(B, 'RED'))])
    print(f"RESULT good builds {good_fails} FAIL, {tally['PASS']} PASS lines in total (good + RED lines); REDs missed: {missed or 'none'}")
    sys.exit(1 if good_fails or missed else 0)
