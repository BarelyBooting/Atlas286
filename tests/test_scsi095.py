# SPDX-License-Identifier: MIT
"""Version 0.95: disk cards that bring their own boot ROM (SCSI host adapters such as the ST01/ST02 and the AHA-1540 family).  Atlas has no SCSI driver: the card's
ROM serves the disk through INT 13h.  This suite checks Atlas's side of that bargain with a small option ROM written here, for a card that exists only here.
Unicorn: the CPU, the 8259 masks, the 8237 masks and modes, the diskette controller, the IDE channel and the card are MODELS.  Nothing here ran on a real card, and no
card maker's ROM was read or run.

THE CARD (class Card): four ports.  A command names a sector, a count and a buffer.  With a DMA channel the card is a bus master: the transfer happens only while that
channel is unmasked in cascade mode (otherwise the bus is never granted and the command never ends).  Then it raises its interrupt line, which reaches the CPU only
when the line, the cascade (for IRQ 8-15) and IF allow it.  THE ROM: at its init it takes the next free drive number (80h + 40:75), adds one to 40:75, hooks INT 13h,
passes on every other drive, hooks its interrupt, opens its line and its channel; options below.  It waits for the interrupt with a bound, so a closed line is 80h.

    python tests/test_scsi095.py [pb686|86box-neat|ibm5170 ...] [row ...]        (default: pb686, every row; about 6 minutes)

Every row runs on the current build and must PASS, then with each planted fault it names and must FAIL there (PASS RED).  A fault is one of
  -DXXX   a build with that switch (a fallback M..._NO_ or a BUG_ fixture of src/)
  rom:X   the test ROM built with that mistake: the row notices a card that does not work
  bios:X  a wrong act of the BIOS, done to memory by the model at the end of POST (see PLANTS)
Exit 1 on a FAIL or a fault not caught, else 2 on any COULD-NOT-RUN."""
import sys, os, collections, pathlib, subprocess, tempfile, traceback
ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT); sys.path.insert(0, 'tests')
_argv = sys.argv; sys.argv = sys.argv[:1]
_src = open('tests/test_floppy_m9f.py', encoding='utf-8').read().split('# ======================= A.')[0]
exec(compile(_src, 'test_floppy_m9f.py[model]', 'exec'))                 # RF: the harness Machine with a strict diskette controller (one model for all suites)
sys.argv = _argv
from ata_model import AtaDev, AtaIde
from screen import Screen

BOARDS = ('pb686', '86box-neat', 'ibm5170')
args = [a for a in sys.argv[1:] if not a.startswith('-')]
boards = [a for a in args if a in BOARDS] or ['pb686']
T = collections.Counter()
WAIT = 0x40                       # the ROM's wait loop, at a fixed offset: where the model delivers the interrupt
VARS = 0x1010                     # the card's own RAM, behind its 4 KB ROM image


def disk_pat(name, s):
    """sector s of the disk `name`; sector 0 is a boot sector (it loops on itself)"""
    b = bytearray((s * 7 + i * 3 + sum(name.encode()) + 1) & 255 for i in range(512))
    b[2:2 + 12] = ('%s-%04d' % (name, s)).ljust(12).encode()[:12]
    if s == 0: b[0:2] = b'\xEB\xFE'; b[510:512] = b'\x55\xAA'
    return bytes(b)


ROM = r'''
bits 16
cpu 286
org 0
        db 0x55, 0xAA, 8
        jmp near init
        times 0x40 - ($ - $$) db 0
wloop:  test byte [cs:V_DONE], 1        ; 0040h: the wait loop (CX = passes)
        jnz .ok
        loop wloop
        stc
        ret
.ok:    clc
        ret

V_OLD13 equ VARS
V_OLD19 equ VARS + 4
V_DRV   equ VARS + 8
V_DONE  equ VARS + 9
V_SEG   equ VARS + 10                   ; the segment of the KB kept at the top of base memory, 0 = none
V_IN    equ VARS + 12                   ; 1 = the inquiry during the init was answered
V_N19   equ VARS + 13
V_N18   equ VARS + 14
V_FWD   equ VARS + 15                   ; calls passed on (low byte)

init:   push ds
        push es
        pusha
        xor ax, ax
        mov ds, ax
        mov byte [cs:V_IN], 0
        mov byte [cs:V_N19], 0
        mov byte [cs:V_N18], 0
%ifdef H18
        mov word [0x18 * 4], h18
        mov [0x18 * 4 + 2], cs
        jmp .x
%endif
%ifdef LATE
        mov bx, [0x46C]                 ; a slow start: LATE ticks pass before the card's disk is ready
        add bx, LATE
.late:  int 8
        mov ax, [0x46C]
        sub ax, bx
        js .late
%endif
%ifdef H19
        mov ax, [0x19 * 4]
        mov [cs:V_OLD19], ax
        mov ax, [0x19 * 4 + 2]
        mov [cs:V_OLD19 + 2], ax
        mov word [0x19 * 4], h19
        mov [0x19 * 4 + 2], cs
%endif
%ifndef DEFER
        call setup
%endif
.x:     popa
        pop es
        pop ds
        retf

h18:    inc byte [cs:V_N18]
        jmp $

h19:    inc byte [cs:V_N19]
        cli
        xor ax, ax
        mov ds, ax
        mov ss, ax
        mov sp, 0x7C00
%ifdef DEFER
        mov ax, [cs:V_OLD19]            ; the whole installation now; INT 19h goes back to what it was
        mov [0x19 * 4], ax
        mov ax, [cs:V_OLD19 + 2]
        mov [0x19 * 4 + 2], ax
        call setup
%endif
        jmp far [cs:V_OLD19]

setup:                                  ; DS = 0
        mov word [cs:V_SEG], 0
%ifdef RESV
        sub word [0x413], RESV          ; memory for the card at the top of what INT 12h reports
        mov ax, [0x413]
        shl ax, 6
        mov [cs:V_SEG], ax
        mov es, ax
        xor di, di
        mov cx, 256
        mov ax, 0x5C00
        cld
.f:     stosw
        inc ax
        loop .f
%endif
        mov al, [0x475]
        or al, 0x80
        mov [cs:V_DRV], al
%ifndef BAD_NOCOUNT
        inc byte [0x475]
%endif
        cli
        mov ax, [0x13 * 4]
        mov [cs:V_OLD13], ax
        mov ax, [0x13 * 4 + 2]
        mov [cs:V_OLD13 + 2], ax
        mov word [0x13 * 4], h13
        mov [0x13 * 4 + 2], cs
%if IRQ >= 8
        mov word [(0x70 + IRQ - 8) * 4], isr
        mov [(0x70 + IRQ - 8) * 4 + 2], cs
%ifndef BAD_NOLINE
        in al, 0xA1                     ; only its own line: the cascade (IRQ 2) is the BIOS's
        and al, ~(1 << (IRQ - 8)) & 0xFF
        out 0xA1, al
%endif
%else
        mov word [(8 + IRQ) * 4], isr
        mov [(8 + IRQ) * 4 + 2], cs
%ifndef BAD_NOLINE
        in al, 0x21
        and al, ~(1 << IRQ) & 0xFF
        out 0x21, al
%endif
%endif
%ifdef DMA
%if DMA >= 4
        mov al, 0xC0 | (DMA & 3)        ; cascade mode, then unmask: a bus master
        out 0xD6, al
        mov al, DMA & 3
        out 0xD4, al
%else
        mov al, 0xC0 | DMA
        out 0x0B, al
        mov al, DMA
        out 0x0A, al
%endif
%endif
        sti
%ifdef INQ
        push cs                         ; the card looks for its disk now, by interrupt: sector 1 into its own RAM
        pop es
        mov bx, 0x1100
        mov dx, 1
        mov al, 1
        call xfer
        jc .n
        inc byte [cs:V_IN]
.n:
%endif
%ifdef SIGN
        mov si, s_sign
.p:     cs lodsb
        test al, al
        jz .pd
        mov ah, 0x0E
        mov bx, 7
        int 0x10
        jmp .p
.pd:
%endif
        ret
s_sign: db 'Test card: one disk', 13, 10, 0

; DX = the sector, AL = the count, ES:BX = the buffer -> CF, AH = 80h when the interrupt never came. Keeps every other register
xfer:   push ax
        push cx
        push dx
        push ds
        push ax
        mov cx, dx
        mov byte [cs:V_DONE], 0
        mov dx, PORT
        mov ax, cx
        out dx, ax
        inc dx
        inc dx
        mov ax, es
        out dx, ax
        inc dx
        inc dx
        mov ax, bx
        out dx, ax
        inc dx
        inc dx
        pop ax
        mov ah, 1
        out dx, ax                      ; the count, and go
        mov ax, 0x9000                  ; the wait, as disk code of the AT announces it; CF set = a system above has timed the wait out
        clc
        int 0x15
        jc .to
        sti
        mov cx, 0x2000
        call wloop
        jc .to
        pop ds
        pop dx
        pop cx
        pop ax
        clc
        ret
.to:    pop ds
        pop dx
        pop cx
        pop ax
        mov ah, 0x80
        stc
        ret

isr:    push ax
        push dx
        mov dx, PORT + 8
        in al, dx                       ; the card drops its request
        or byte [cs:V_DONE], 1
        mov al, 0x20
%if IRQ >= 8
        out 0xA0, al
%endif
        out 0x20, al
        mov ax, 0x9100
        int 0x15
        pop dx
        pop ax
        iret

h13:    sti
        cmp dl, [cs:V_DRV]
%ifdef BAD_NOTMINE
        jmp .old
%endif
        je .mine
%ifdef VIA40
        cmp dl, 0x80
        jae .old
        inc byte [cs:V_FWD]
        int 0x40                        ; diskettes through INT 40h, as fixed-disk ROMs of the PC did
        retf 2
%endif
.old:   inc byte [cs:V_FWD]
%ifdef BAD_NOCHAIN
        mov ah, 1
        stc
        retf 2
%endif
        jmp far [cs:V_OLD13]
.mine:  cmp ah, 2
        je .rd
        cmp ah, 8
        je .par
        cmp ah, 0x15
        je .typ
        xor ah, ah                      ; reset, verify, ready ...: done
        clc
        retf 2
.typ:   mov ah, 3
        xor cx, cx
        mov dx, 2048
        clc
        retf 2
.par:   push ds
        push 0x40
        pop ds
        mov dl, [0x75]
        pop ds
        mov dh, 63                      ; 64 heads, 32 sectors, 1 MB to a cylinder
        mov cx, 32
        xor ax, ax
        clc
        retf 2
.rd:    push cx                         ; cylinder 0 only: sector = head * 32 + sector - 1
        push dx
        push ax
        mov al, dh
        xor ah, ah
        shl ax, 5
        and cx, 63
        add ax, cx
        dec ax
        mov dx, ax
        pop ax
        call xfer
        pop dx
        pop cx
        jc .e
        xor ah, ah
        clc
        retf 2
.e:     xor al, al
        stc
        retf 2
        times 0x1000 - 1 - ($ - $$) db 0
        db 0
'''
_rom = {}


def mkrom(card, bad=()):
    d = dict(card['rom'], IRQ=card['irq'], PORT=card['port'], VARS=VARS)
    if card.get('dma') is not None: d['DMA'] = card['dma']
    for b in bad: d['BAD_' + b] = 1
    k = tuple(sorted(d.items()))
    if k not in _rom:
        t = pathlib.Path(tempfile.mkdtemp()); (t / 'r.asm').write_text(ROM)
        subprocess.run([NASM, '-f', 'bin', '-o', str(t / 'r.bin')] + ['-D%s=%s' % kv for kv in k] + [str(t / 'r.asm')], check=True)
        b = bytearray((t / 'r.bin').read_bytes()); assert len(b) == 4096
        b[-1] = (-sum(b)) & 255
        _rom[k] = bytes(b)
    b = bytearray(_rom[k])
    if card.get('badsum'): b[0x800] ^= 1
    return bytes(b)


def card(name='SCSI', seg=0xC800, port=0x330, irq=11, dma=5, badsum=False, **rom):
    return dict(name=name, seg=seg, port=port, irq=irq, dma=dma, badsum=badsum, rom=rom)


class SCM(RF):
    """RF + an IDE channel + the 8259 slave mask + the masks and modes of both 8237s + the cards"""
    def __init__(s, image, sy, cards, bad, *a, **k):
        s.simr, s.dm, s.dmode = 0xFF, [0x0F, 0x0F], {}
        s.cs_, s.req, s.go_n, s.ungranted, s.idew = cards, {}, [], 0, 0
        super().__init__(image, sy, *a, **k)
        for c in cards:
            s.extra.append((c['seg'] << 4, mkrom(c, bad)))
            c['pend'] = False
            w = (c['seg'] << 4) + WAIT
            s.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud, c=c: s._irq(c), None, w, w)

    def _irq(s, c):
        n, uc = c['irq'], s.uc
        if not c['pend'] or not uc.reg_read(UC_X86_REG_EFLAGS) & 0x200: return
        if (s.imr >> n & 1) if n < 8 else (s.imr >> 2 & 1 or s.simr >> (n - 8) & 1): return
        c['pend'] = False
        s._intr(uc, 8 + n if n < 8 else 0x70 + n - 8, None)

    def granted(s, ch):                                                   # channels 0-3 reach the CPU through channel 4
        return (ch > 3 or not s.dm[1] & 1) and not s.dm[ch >> 2] >> (ch & 3) & 1 and s.dmode.get(ch, 0) & 0xC0 == 0xC0

    def _in(s, uc, port, size, ud):
        if port == 0xA1: return s.simr
        for c in s.cs_:
            if port == c['port'] + 8: c['pend'] = False; return 0
        return super()._in(uc, port, size, ud)

    def _out(s, uc, port, size, val, ud):
        if port == 0xA1: s.simr = val & 255; return
        if 0x1F0 <= port <= 0x1F7 or port == 0x3F6: s.idew += 1
        for i, base, st in ((0, 0, 1), (1, 0xC0, 2)):
            r = (port - base) // st
            if port < base or (port - base) % st or not 8 <= r <= 15 or port > base + 15 * st: continue
            if r == 10: s.dm[i] = s.dm[i] & ~(1 << (val & 3)) | (val >> 2 & 1) << (val & 3)
            elif r == 11: s.dmode[i * 4 + (val & 3)] = val & 0xFC
            elif r == 13: s.dm[i] = 0x0F
            elif r == 14: s.dm[i] = 0
            elif r == 15: s.dm[i] = val & 15
        for c in s.cs_:
            if c['port'] <= port < c['port'] + 8:
                c[port - c['port']] = val & 0xFFFF
                if port == c['port'] + 6: s._go(c, val & 255)
                return
        super()._out(uc, port, size, val, ud)

    def _go(s, c, n):
        s.go_n.append(c['name'])
        if c['dma'] is not None and not s.granted(c['dma']): s.ungranted += 1; return
        for i in range(n): s.uc.mem_write((c[2] << 4) + c[4] + 512 * i, disk_pat(c['name'], c[0] + i))
        c['pend'] = True


# ---- wrong acts of the BIOS, done by the model when POST clears its scratch area, after the last card ROM and just before INT 19h (bios:X)
def _vec(m, n, off): m.uc.mem_write(n * 4, off.to_bytes(2, 'little') + b'\x00\xF0')
def _p15(m):
    m.uc.mem_write(0xF0000 + m.stub + 1, b'\xF9\xCA\x02\x00')            # INT 15h answers CF = 1
    _vec(m, 0x15, m.stub + 1)
PLANTS = {'vec13': lambda m: _vec(m, 0x13, m.syms['int13']),             # a vector a card hooked is written again
          'vec19': lambda m: _vec(m, 0x19, m.syms['int19']),
          'vec18': lambda m: _vec(m, 0x18, m.syms['int18']),
          'int15': _p15,
          'dma': lambda m: m.dm.__setitem__(1, 0x0E),                    # channels 5-7 closed again
          'mem': lambda m: m.uc.mem_write((int.from_bytes(m.mem(0x413, 2), 'little') << 10) + 64, b'\0' * 8)}   # the card's memory is written to
IRQ2 = 'bios:cascade'                     # IRQ 2 closed at every card ROM's entry (Run)
_B = {}


def get(board, defs):
    k = (board, defs)
    if k not in _B: _B[k] = build(defs, board=board)
    return _B[k]


class Run:
    """one POST and boot.  fault: (defs, bad, plant)"""
    def __init__(s, board, fault, cards=(), ide=None, ide_none=False, floppy=False, order=0, keys=None, until='7C00'):
        defs, bad, plant = fault
        img_, s.sy = get(board, defs)
        c = cmos_default()
        c[0x39], c[0x3D] = order, 1                                      # 3Dh bit 0: no monitor window; CD-ROM and Zip boot off
        c[0x12] = c[0x19] = 0                                            # no hard disk types
        if floppy: c[0x10] = 0x40
        if ide_none: c[0x3B] |= 4                                        # Setup "Primary IDE channel": None
        fix_sums(c)
        s.m = m = _mk(img_, s.sy, list(cards), bad, c)
        s.cards = m.cs_
        if ide: m.ide = AtaIde(AtaDev(4096, model='IDE TEST DISK', content=b''.join(disk_pat(ide, i) for i in range(64)) + bytes((4096 - 64) * 512)))
        m.add_card(0x3D4)
        if floppy == 'boot' or floppy == 'data':
            m.preformat(boot=None)
            for i in range(18): m.trk[(0, 0)]['data'][i + 1][:] = disk_pat('FLOP', i)
            if floppy == 'data': m.trk[(0, 0)]['data'][1][510:512] = b'\0\0'
        if 'mon_window' in s.sy: m.uc.mem_write(0xF0000 + s.sy['mon_window'], b'\xC3')
        s.n18 = 0; s.at19 = None
        hk = lambda sym, f: m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: f(), None, 0xF0000 + s.sy[sym], 0xF0000 + s.sy[sym])
        if plant == 'cascade':                                           # IRQ 2 is closed while the ROMs run
            for x in m.cs_: m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: setattr(m, 'imr', m.imr | 4), None, (x['seg'] << 4) + 3, (x['seg'] << 4) + 3)
        elif plant == 'warm75': hk('hd_init', lambda: m.uc.mem_write(0x475, b'\1'))
        elif plant: hk('post_scratch_clear', lambda: PLANTS[plant](m))
        def no_boot(): s.n18 += 1; m.uc.emu_stop()
        hk('int18', no_boot)
        def early():
            if s.at19 is None: s.at19 = (m.imr | m.simr << 8, m.mem(0x475, 1)[0], int.from_bytes(m.mem(0x413, 2), 'little'))
        hk('int19', early)
        s.keys = list(keys or [])
        if keys is not None:
            m.uc.hook_add(UC_HOOK_CODE, lambda uc, a, sz, ud: s._keys(), None, 0xF0000 + s.sy['post_setup_hook'], 0xF0000 + s.sy['post_setup_hook'])
            s.menu = ''
            if 'mn_sel' in s.sy: hk('mn_sel', lambda: setattr(s, 'menu', '\n'.join(Screen.read(m).rows_noattr('the boot menu: located by its text'))))
        else: m.uc.mem_write(0xF0000 + s.sy['post_setup_hook'], b'\xC3')
        s.boot()

    def boot(s):
        cs, ip = s.m.boot(0x7C00, max_insn=150_000_000, max_resets=40)
        s.look(cs, ip)

    def look(s, cs, ip):
        m = s.m
        s.reached = (cs << 4) + ip == 0x7C00
        s.dl = m.uc.reg_read(UC_X86_REG_DX) & 255
        s.sec = m.mem(0x7C02, 9).decode('latin1')
        s.n75, s.kb = m.mem(0x475, 1)[0], int.from_bytes(m.mem(0x413, 2), 'little')

    def _keys(s):
        m = s.m
        for w in s.keys:
            t = int.from_bytes(m.mem(0x41C, 2), 'little')
            m.uc.mem_write(0x400 + t, w.to_bytes(2, 'little')); m.uc.mem_write(0x41C, (t + 2).to_bytes(2, 'little'))
        s.keys = []

    def booted(s): return '%s DL=%02X %s' % (s.sec, s.dl, '40:75=%d' % s.n75) if s.reached else 'no boot (INT 18h %d times)' % s.n18
    def var(s, i, off, n=1): return int.from_bytes(s.m.mem((s.cards[i]['seg'] << 4) + VARS + off, n), 'little')

    def i13(s, ax, dx, cx=1):
        """INT 13h with interrupts on -> (AH, CF, registers)"""
        r = s.m.int(0x13, ax=ax, cx=cx, dx=dx, bx=0x3000, es=0, max_insn=60_000_000)
        return r['ax'] >> 8, r['fl'] & 1, r

    def read(s, dl, sec=2):
        """-> the name in sector `sec` of cylinder 0, head 0, when all 512 bytes are that disk's, else the status"""
        s.m.uc.mem_write(0x3000, bytes(512))
        ah, cf, _ = s.i13(0x0201, dl, sec)
        d = s.m.mem(0x3000, 512); n = d[2:14].decode('latin1').split('-')[0]
        return n if not cf and ah == 0 and d == disk_pat(n, sec - 1) else 'error AH=%02X CF=%d' % (ah, cf)


def _mk(img_, sy, cards, bad, c):
    global syms
    keep, syms = syms, sy                                                # RF finds its loops through the global symbol table
    try: return SCM(img_, sy, cards, bad, c, ram_kb=640, spin_ms=None, settle_ms=None)
    finally: syms = keep


# ================================================================================================ the rows: (board, fault) -> (ok, evidence)
def only_none(b, f):
    r = Run(b, f, [card()], ide_none=True)
    w = r.m.idew
    return r.reached and (r.sec, r.dl, r.n75) == ('SCSI-0000', 0x80, 1) and w == 0 and r.read(0x80) == 'SCSI', '%s, writes to the IDE ports %d' % (r.booted(), w)

def only_auto(b, f):
    r = Run(b, f, [card()])
    return r.reached and (r.sec, r.dl, r.n75) == ('SCSI-0000', 0x80, 1) and r.read(0x80) == 'SCSI', r.booted()

def beside_ide(b, f):
    r = Run(b, f, [card()], ide='IDE0')
    a = [r.read(0x80), r.read(0x81), r.read(0x82)]
    n = [r.i13(0x0800, d)[2]['dx'] & 255 for d in (0x80, 0x81)]
    t = [r.i13(0x1500, d)[0] for d in (0x80, 0x81, 0x82)]
    ok = r.reached and (r.sec, r.dl, r.n75) == ('IDE0-0000', 0x80, 2) and a[:2] == ['IDE0', 'SCSI'] and a[2].startswith('error') and n == [2, 2] and t == [3, 3, 0]
    return ok, '%s; 80h, 81h, 82h read %s; drives reported %s; types %s' % (r.booted(), a, n, t)

def two_cards(b, f):
    r = Run(b, f, [card('CRDA', 0xC800, 0x330, 11, 5), card('CRDB', 0xD000, 0x340, 5, 7)], ide_none=True)
    a = [r.read(0x80), r.read(0x81)]
    return r.reached and (r.sec, r.dl, r.n75) == ('CRDA-0000', 0x80, 2) and a == ['CRDA', 'CRDB'], '%s; 80h, 81h read %s' % (r.booted(), a)

def two_cards_ide(b, f):
    r = Run(b, f, [card('CRDA', 0xC800, 0x330, 10, 6), card('CRDB', 0xDC00, 0x340, 12, 5)], ide='IDE0')
    a = [r.read(0x80), r.read(0x81), r.read(0x82)]
    return r.reached and (r.sec, r.dl, r.n75) == ('IDE0-0000', 0x80, 3) and a == ['IDE0', 'CRDA', 'CRDB'], '%s; 80h, 81h, 82h read %s' % (r.booted(), a)

def bad_sum(b, f):
    r = Run(b, f, [card('CRDA', 0xC800, 0x330, 11, 5, badsum=True), card('CRDB', 0xD000, 0x340, 5, 7)], ide_none=True)
    return r.reached and (r.sec, r.dl, r.n75) == ('CRDB-0000', 0x80, 1), r.booted() + ' (the first card\'s ROM has a wrong checksum: it must be left out, the second one runs)'

def pio_card(b, f):
    r = Run(b, f, [card(irq=5, dma=None)], ide_none=True)
    return r.reached and r.sec == 'SCSI-0000' and r.read(0x80, 9) == 'SCSI', '%s, masks at INT 19h %04X' % (r.booted(), r.at19[0] if r.at19 else 0xFFFF)

def dma_ch(ch):
    def go(b, f):
        r = Run(b, f, [card(dma=ch)], ide_none=True)
        return r.reached and r.sec == 'SCSI-0000' and r.m.ungranted == 0, '%s; requests on channel %d not granted: %d; masks of the 8237s %X %X' % (r.booted(), ch, r.m.ungranted, *r.m.dm)
    return go

def init_irq(b, f):
    r = Run(b, f, [card(INQ=1)], ide_none=True)
    v = r.var(0, 12)
    return r.reached and v == 1, '%s; the ROM\'s own command during its init %s' % (r.booted(), 'was answered' if v == 1 else 'timed out')

def init_irq_low(b, f):
    r = Run(b, f, [card(INQ=1, irq=5)], ide_none=True)
    v = r.var(0, 12)
    return r.reached and v == 1, '%s; the ROM\'s own command during its init %s' % (r.booted(), 'was answered' if v == 1 else 'timed out')

def reserve(b, f):
    r = Run(b, f, [card(RESV=2)], ide='IDE0')
    seg = r.var(0, 10, 2)
    want = b''.join((0x5C00 + i).to_bytes(2, 'little') for i in range(256))
    kept = r.m.mem(seg << 4, 512) == want
    i12 = r.m.int(0x12)['ax']
    base = Run(b, ((), (), None), [], ide='IDE0').kb
    a = [r.read(0x80), r.read(0x81)]
    kept2 = r.m.mem(seg << 4, 512) == want
    return r.reached and r.kb == i12 == base - 2 and seg == i12 * 64 and kept and kept2 and a == ['IDE0', 'SCSI'], 'INT 12h %d KB (%d without the card), its memory at %04Xh kept %s, after reads %s; 80h, 81h read %s' % (i12, base, seg, kept, kept2, a)

def hook19(b, f):
    r = Run(b, f, [card(H19=1)], ide_none=True)
    return r.reached and r.sec == 'SCSI-0000' and r.var(0, 13) == 1, '%s; INT 19h reached the card %d times' % (r.booted(), r.var(0, 13))

def defer19(b, f):
    r = Run(b, f, [card(H19=1, DEFER=1)], ide_none=True)
    return r.reached and (r.sec, r.dl, r.n75) == ('SCSI-0000', 0x80, 1) and r.read(0x80) == 'SCSI', r.booted() + ' (the ROM installs itself at INT 19h)'

def hook18(b, f):
    r = Run(b, f, [card(H18=1)], ide_none=True, until='18')
    return r.var(0, 14) == 1 and r.n18 == 0, 'INT 18h with nothing to boot reached the card %d times, Atlas %d times' % (r.var(0, 14), r.n18)

def late(b, f):
    r = Run(b, f, [card(LATE=600)], ide_none=True)
    return r.reached and r.sec == 'SCSI-0000', r.booted() + ' (the ROM returned after 600 ticks, 33 s)'

def order(o, floppy, want):
    def go(b, f):
        r = Run(b, f, [card()], ide_none=True, floppy=floppy, order=o)
        return r.reached and (r.sec, r.dl) == want, r.booted()
    return go

DIG = lambda n: (n + 1) << 8 | 0x30 + n
def menu(ide, pick, want):
    def go(b, f):
        r = Run(b, f, [card()], ide=ide, ide_none=not ide, floppy='boot', order=1 if pick == 2 else 2, keys=[0x4400, DIG(pick)])
        names = '1 Floppy A:' in r.menu and '2 Hard disk C:' in r.menu and '3 ' not in r.menu.split('One-time boot')[-1].split('Choose')[0]
        return r.reached and names and (r.sec, r.dl) == want, '%s; the menu shows A: and C: and nothing else %s' % (r.booted(), names)
    return go

def flop(via40):
    def go(b, f):
        r = Run(b, f, [card(**({'VIA40': 1} if via40 else {}))], ide_none=True, floppy='data')
        n = r.var(0, 15)
        a = [r.read(0), r.read(0x80), r.read(0, 18)]
        st = r.m.mem(0x441, 1)[0]
        t = r.i13(0x1500, 0)[0]
        bad = r.i13(0x0201, 1)                                           # no B: here
        ok = r.reached and a == ['FLOP', 'SCSI', 'FLOP'] and st == 0 and t in (1, 2) and bad[1] == 1 and r.var(0, 15) - n & 255 >= 3
        return ok, '%s; A: sector 2, disk, A: sector 18 read %s; 40:41=%02X, AH=15h type %d, B: CF=%d, calls passed on %d' % (r.booted(), a, st, t, bad[1], r.var(0, 15) - n & 255)
    return go

def warm(b, f):
    r = Run(b, f, [card(RESV=1)], ide='IDE0')
    a = (r.reached, r.sec, r.dl, r.n75, r.kb)
    r.m.uc.mem_write(0x472, b'\x34\x12'); r.at19 = None                  # Ctrl-Alt-Del
    r.boot()
    z = (r.reached, r.sec, r.dl, r.n75, r.kb)
    rd_ = [r.read(0x80), r.read(0x81)]
    return a == z and z[:4] == (True, 'IDE0-0000', 0x80, 2) and rd_ == ['IDE0', 'SCSI'], 'cold %s, warm %s; 80h, 81h read %s' % (a, z, rd_)

def shut04(b, f):
    r = Run(b, f, [card()], ide_none=True)
    a = (r.reached, r.sec, r.dl)
    r.m.cmos[0x0F] = 4; r.boot()                                         # a program resets the CPU with shutdown code 04h: INT 19h again, no POST
    z = (r.reached, r.sec, r.dl)
    return a == z == (True, 'SCSI-0000', 0x80) and r.n75 == 1, 'first %s, after code 04h %s, masks %02X %02X' % (a, z, r.m.imr, r.m.simr)

def sign(b, f):
    r = Run(b, f, [card(SIGN=1)], ide_none=True)
    n = sum('Test card: one disk' in l for l in Screen.read(r.m).rows_noattr('the sign-on: located by its text'))
    return r.reached and r.sec == 'SCSI-0000' and n == 1, '%s; the card\'s own line is on the screen %d times' % (r.booted(), n)


D = lambda *x: (tuple('-D' + i for i in x), (), None)
def fault(s):
    if s.startswith('rom:'): return ((), (s[4:],), None)
    if s.startswith('bios:'): return ((), (), s[5:])
    return ((s,), (), None)

ROWS = (
    ('NONE', 'only the card\'s disk, Setup "Primary IDE channel" None: boots as 80h, the IDE ports are left alone', only_none, ('-DM18_NO_FD06', '-DM19_NO_POST4', 'rom:NOTMINE')),
    ('AUTO', 'only the card\'s disk, IDE on Auto with nothing there: boots as 80h', only_auto, ('bios:vec13', 'rom:NOTMINE')),
    ('IDE', 'an IDE disk as 80h, the card\'s as 81h: the IDE disk boots, both read, both counted', beside_ide, ('-DBUG_D59_HD_LATE', 'rom:NOCOUNT', 'rom:NOCHAIN')),
    ('TWO', 'two cards: 80h and 81h, each on its own line and channel', two_cards, ('-DM19_NO_POST4', 'rom:NOCHAIN')),
    ('TWOIDE', 'an IDE disk and two cards: 80h, 81h, 82h', two_cards_ide, ('-DBUG_D59_HD_LATE', 'rom:NOCHAIN')),
    ('SUM', 'a card ROM with a wrong checksum is not run, the next card is', bad_sum, ('-DBUG_NOSCANSUM',)),
    ('IRQ', 'a card without DMA on IRQ 5: its line is open after POST', pio_card, ('-DM19_NO_POST4', 'rom:NOLINE')),
    ('DMA5', 'a bus master on channel 5 is granted the bus after POST', dma_ch(5), ('bios:dma',)),
    ('DMA0', 'a bus master on channel 0 is granted the bus after POST', dma_ch(0), ('-DM19_NO_CARDDMA', '-DBUG_M17_DMA_SLAVE')),
    ('DMA3', 'a bus master on channel 3 is granted the bus after POST', dma_ch(3), ('-DM19_NO_CARDDMA',)),
    ('INIT5', 'a ROM that uses IRQ 5 during its init', init_irq_low, ('rom:NOLINE',)),
    ('INIT11', 'a ROM that uses IRQ 11 during its init and opens only its own line', init_irq, ('-DM19_NO_SCANIRQ2', IRQ2)),
    ('MEM', 'a card that keeps 2 KB at the top of base memory: INT 12h stays lowered, the memory is left alone', reserve, ('-DBUG_D59_RESTORE_KB', 'bios:mem')),
    ('H19', 'a ROM that hooks INT 19h and passes it on', hook19, ('bios:vec19',)),
    ('DEFER', 'a ROM that installs its disk only at INT 19h', defer19, ('bios:vec19',)),
    ('H18', 'a ROM that hooks INT 18h gets it when nothing boots', hook18, ('bios:vec18',)),
    ('LATE', 'a ROM that returns after 33 s keeps its disk', late, ('-DM18_NO_IS04',)),
    ('WAIT', 'INT 15h AH=90h/91h from the card\'s ROM do no harm', only_none, ('bios:int15',)),
    ('S04', 'a restart through shutdown code 04h boots from the card again', shut04, ('-DM19_NO_CARD04',)),
    ('SIGN', 'the ROM\'s own line stays on the screen', sign, ('rom:NOTMINE',)),
    ('ORDAC', 'boot order A: then C:, no system on the diskette: the card\'s disk boots', order(1, 'data', ('SCSI-0000', 0x80)), ('rom:NOTMINE',)),
    ('ORDA', 'boot order A: then C:, a boot diskette: A: boots through the card\'s INT 13h', order(1, 'boot', ('FLOP-0000', 0)), ('rom:NOCHAIN',)),
    ('ORDC', 'boot order C: only, a boot diskette in A:: the card\'s disk boots', order(2, 'boot', ('SCSI-0000', 0x80)), ('rom:NOTMINE',)),
    ('MENUC', 'boot menu: "Hard disk C:" is the card\'s disk when there is no IDE disk', menu(None, 2, ('SCSI-0000', 0x80)), ('rom:NOCOUNT',)),
    ('MENUA', 'boot menu: "Floppy A:" through the card\'s INT 13h', menu(None, 1, ('FLOP-0000', 0)), ('rom:NOCHAIN',)),
    ('MENUI', 'boot menu: "Hard disk C:" is the IDE disk when there is one', menu('IDE0', 2, ('IDE0-0000', 0x80)), ('-DBUG_D59_HD_LATE',)),
    ('FLOP', 'diskette calls through a hooked INT 13h', flop(False), ('-DBUG_M15_STOR_R3', 'rom:NOCHAIN')),
    ('FLOP40', 'diskette calls a card sends to INT 40h', flop(True), ('-DM15_NO_STOR',)),
    ('WARM', 'Ctrl-Alt-Del: the same drives and memory as the first time', warm, ('bios:warm75',)),
)

if __name__ == '__main__':
    want = [a for a in args if a not in BOARDS]
    for w in want:
        if w not in [r[0] for r in ROWS]: T['CNR'] += 1; print('COULD-NOT-RUN %s | no such row' % w)
    for board in boards:
        for rid, what, fn, faults in ROWS:
            if want and rid not in want: continue
            for x in (None,) + faults:
                tag = '%s [%s] %s' % (rid, board, what if x is None else '-- fails with ' + x)
                try:
                    if x and x.startswith('-DM19_NO_') and not any(x[2:] in p.read_text(encoding='utf-8') for p in (ROOT / 'src').rglob('*.[ai][sn][mc]')):
                        T['CNR'] += 1; print('COULD-NOT-RUN %s | no such switch in src/' % tag, flush=True); continue
                    ok, msg = fn(board, ((), (), None) if x is None else fault(x))
                except (Exception, SystemExit):
                    T['CNR'] += 1; print('COULD-NOT-RUN %s | %s' % (tag, ' / '.join(traceback.format_exc().strip().splitlines()[-2:])[:300]), flush=True); continue
                if x is None: k = 'PASS' if ok else 'FAIL'
                else: k = 'FAIL RED' if ok else 'PASS RED'
                T[k] += 1
                print('%s %s | %s' % (k, tag, msg), flush=True)
    print('RESULT test_scsi095: %d PASS, %d FAIL, %d faults caught, %d not caught, %d COULD-NOT-RUN' % (T['PASS'], T['FAIL'], T['PASS RED'], T['FAIL RED'], T['CNR']))
    sys.exit(1 if T['FAIL'] or T['FAIL RED'] or not T['PASS'] else 2 if T['CNR'] else 0)
