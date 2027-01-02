# SPDX-License-Identifier: MIT
"""M18 boot-path items of the 1.0rc gap audit (D176 Tier 1), each with its M18_NO_* switch as its RED (D178).  Unicorn, both boards.  Nothing here ran on iron.

  IS01  bench IS-01: Atlas's default INT 18h (every boot attempt failed) prints its message, waits for a key (INT 16h AH=00h) and issues INT 19h again
        through the vector, so a boot ROM or a disk inserted afterwards gets its chance.  Model: after a POST, INT 16h points at a RAM stub that records AH
        and returns a key, INT 19h at a RAM trap; INT 18h is entered through its vector and must reach the trap with AH=00h recorded and the message on
        screen.  RED: -DM18_NO_IS01 (the M17 idle loop, which never reads a key) fails.
  FD11  gap audit FD-11 / UX-06 (D176, D212, D223 items 1 and 2): the POST boot menu.  Model: a real POST of a rig (CMOS 10h floppies, a modelled IDE channel
        with an ATA disk, CD-ROM and/or Zip) stopped at post_setup_hook; keys are put in the BDA buffer (no IRQ 1 in the harness), INT 13h is replaced by a
        RAM stub that answers every read with a bootable sector and logs the drive (the CD boots from the modelled drive itself), and POST runs on from
        there to 0:7C00 (or INT 18h, or Setup).  The BDA tick is frozen unless a row says it lives.
        L1  F10 in the Del window opens the menu: the hint reads "[DEL] Enter Setup      [F10] Boot Menu" and the menu lists exactly the devices of
            the rig (A:, B:, C: = 80h if a fixed disk that is not the Zip, CD-ROM, Zip; B: since v0.95, D228 item 11 had taken it out), numbered 1-n, then the prompt
            the keys (a box since 0.94); three rigs                                                RED -DM19_NO_BBOOT (B: not offered)
        K12 F12 (86h, 101-key only) opens it too                                         RED -DM18_NO_FD11, -DBUG_M18_FD11_NOF12
        B1  each listed device, chosen, boots: the first read is that drive and 0:7C00 is reached with its DL (A: 00h, B: 00h too, it starts as A: (tests/test_fdboot095.py), C: 80h, CD-ROM E0h, Zip its
            drive), the normal order of the case boots something else
        C1  ... and, the choice booted, CMOS 39h / 3Dh are unchanged, no OUT 71h to them after the menu   RED -DBUG_M18_FD11_CMOS
        O1  once: the next INT 19h (an INT 18h retry) boots in the normal order          RED -DBUG_M18_FD11_STICKY
        E1  Esc leaves the menu at once (within a few polls) and boots in the normal order RED -DBUG_M18_FD11_NOESC
        R1  other keys are ignored: an F10 repeat before the digit does not end the menu RED -DBUG_M18_FD11_ANYKEY
        T1  the timeout, IRQ 0 dead: the menu ends (B1-11 stall bound) and the normal order boots   RED -DBUG_M18_FD11_NOBOUND
        T2  the timeout, a living tick: the menu lasts 182 ticks (about 10 s), no choice  RED -DBUG_M17_BOUNDED_TINY
        S1  the COM1 mirror shows the menu, and with console redirection (CMOS 3Dh bit 1) a digit typed on COM1 chooses
        N1  no key: the same boot as -DM18_NO_FD11 (INT 13h reads, DL, CMOS writes, every screen row) apart from the hint line, which is the new one
        D1  control: Del still opens Setup (both builds)
        Every row but D1 is also run with -DM18_NO_FD11 and must fail there.

Usage: python tests/test_m18_boot.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, os, collections
sys.path.insert(0, 'tests')
from harness import *
from screen import Screen, CLEAR, LOG, post_attrs

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', ' / '.join(str(msg).splitlines())[:300])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', ' / '.join(str(msg).splitlines())[:300])


K16, T19, MARK = 0x5000, 0x5100, 0x5200       # RAM: the INT 16h stub, the INT 19h trap, where the stub records AH


def sc_is01(board, defs):
    img, syms = build(defs, board=board)
    m = Machine(img, syms, cmos_default(), ram_kb=640)
    m.add_card(0x3D4)
    m.boot(0xF0000 + syms['post_setup_hook'], max_insn=40_000_000)
    uc = m.uc
    # INT 16h stub: mov [cs:MARK], ah ; mov ax, 1C0Dh ; iret        INT 19h trap: jmp $
    uc.mem_write(K16, bytes([0x2E, 0x88, 0x26]) + MARK.to_bytes(2, 'little') + bytes([0xB8, 0x0D, 0x1C, 0xCF]))
    uc.mem_write(T19, bytes([0xEB, 0xFE]))
    uc.mem_write(MARK, b'\xEE')
    uc.mem_write(0x16 * 4, K16.to_bytes(2, 'little') + b'\0\0')
    uc.mem_write(0x19 * 4, T19.to_bytes(2, 'little') + b'\0\0')
    off, seg = int.from_bytes(m.mem(0x18 * 4, 2), 'little'), int.from_bytes(m.mem(0x18 * 4 + 2, 2), 'little')
    for r, v in ((UC_X86_REG_SS, 0x30), (UC_X86_REG_SP, 0x100 - 6), (UC_X86_REG_CS, seg), (UC_X86_REG_DS, 0), (UC_X86_REG_ES, 0)):
        uc.reg_write(r, v)
    uc.mem_write(0x300 + 0x100 - 6, (0x9999).to_bytes(2, 'little') + (0x9999).to_bytes(2, 'little') + (0x0202).to_bytes(2, 'little'))
    try:
        uc.emu_start((seg << 4) + off, T19, 0, 3_000_000)
    except UcError as e:
        pass
    at = (uc.reg_read(UC_X86_REG_CS) << 4) + uc.reg_read(UC_X86_REG_EIP)
    ah = m.mem(MARK, 1)[0]
    shown = Screen.read(m).has(b'No bootable disk', LOG)        # characters AND the screen's own attribute (tests/screen.py)
    ok = at == T19 and ah == 0x00 and shown
    return ok, f'stopped at {at:05X} (trap {T19:05X}), INT 16h AH recorded {ah:02X} (EEh = never called), message on screen {shown}'


for board in BOARDS:
    ok, msg = sc_is01(board, ())
    check(f'IS01 [{board}] INT 18h prints "No bootable disk", reads a key with INT 16h AH=00h, then issues INT 19h through the vector (bench IS-01)', ok, msg)
    ok, msg = sc_is01(board, ('-DM18_NO_IS01',))
    red(f'IS01 [{board}] -- fails with -DM18_NO_IS01 (the M17 INT 18h idles in HLT and never re-issues INT 19h)', not ok, msg)

# ---------------------------------------------------------------------------------------------------- FD11, the boot menu
from priv import PH
from atapi_model import Ide, Dev
from ata_model import AtaDev, AtaIde
from test_m11b import cd_iso
import test_m11_serial as S

F10, F12, ESC, DEL = 0x4400, 0x8600, 0x011B, 0x5300
def DIG(n): return (n + 1) << 8 | (0x30 + n)            # '1'-'9': scan 02h-0Ah
STUB13 = 0x4F0                                            # 40:F0, the inter-application area: the INT 13h stub (IRET)
HINT_NEW, HINT_OLD = '[DEL] Enter Setup      [F10] Boot Menu', 'Press DEL to enter Setup'      # HINT_OLD: the -DM18_NO_FD11 build's
TITLE = 'One-time boot: choose a device'      # M18.1 relabel (AR-85 D266): s_bmt; 'Boot menu (this boot only)' before (D225 kept it)
NAME = {'A': 'Floppy A:', 'B': 'Floppy B: (starts as A:)', 'C': 'Hard disk C:', 'CD': 'CD-ROM', 'Z': 'Zip'}
B_IN_MENU = True       # v0.95: B: is offered again and starts as A:. (D228 item 11 had taken it out: a DOS boot sector on B: reads drive 0, and the drives were not exchanged)
# the rigs: CMOS 10h, the IDE channel, and the devices the menu must list for them (derived again from the POSTed fields, see population())
RIGS = {
    'A+B+C+CD': (0x44, lambda: AtaIde(AtaDev(4096), Dev('cd', cd_iso('boot')))),
    'A+CD+Zip': (0x40, lambda: Ide(Dev('cd', cd_iso('boot')), Dev('zip', bytes(8192 * 512)))),
    'A+C+Zip':  (0x40, lambda: AtaIde(AtaDev(4096), Dev('zip', bytes(8192 * 512)))),
}
_img = {}
def image(board, defs):
    k = (board, defs)
    if k not in _img: _img[k] = build(defs, board=board)
    return _img[k]


class Rig:
    """one POST of a rig to post_setup_hook; then keys, the INT 13h stub, and the rest of POST + INT 19h"""
    def __init__(s, board, defs, rig, order=2, ext=0x01, cls=Machine, uarts=None, rx=b'', live=False):
        img, syms = image(board, defs)
        s.syms = syms
        c = cmos_default()
        c[0x10] = RIGS[rig][0]
        c[0x39], c[0x3D] = order, ext                     # 3Dh bit 0 = 1: the ROM monitor off (no break-in wait); CD / Zip boot off unless ext says so
        fix_sums(c)
        kw = {'uarts': uarts} if uarts is not None else {}
        s.m = m = cls(img, syms, c, ram_kb=640, **kw)
        m.ide = RIGS[rig][1]()
        m.add_card(0x3D4)
        s.hook_at = 0xF0000 + syms['post_setup_hook']
        cs, ip = m.boot(s.hook_at, max_insn=60_000_000)
        s.posted = (cs << 4) + ip == s.hook_at
        if uarts and rx: uarts[0].rx[:] = list(rx)
        s.tl, s.live, s.polls = [], live, 0
        uc = m.uc
        uc.mem_write(STUB13, b'\xCF')
        uc.mem_write(0x13 * 4, STUB13.to_bytes(2, 'little') + b'\0\0')
        uc.hook_add(UC_HOOK_CODE, s._int13, begin=STUB13, end=STUB13)
        s.cmos_n = len(m.cmos_writes)

    def _int13(s, uc, addr, size, ud):
        ax = uc.reg_read(UC_X86_REG_AX); dl = uc.reg_read(UC_X86_REG_DX) & 255
        flo = uc.reg_read(UC_X86_REG_SS) * 16 + uc.reg_read(UC_X86_REG_SP) + 4
        fl = int.from_bytes(uc.mem_read(flo, 2), 'little')
        if ax >> 8 == 2:
            s.tl.append(dl)
            sec = bytearray(512); sec[2] = dl; sec[510:512] = b'\x55\xAA'
            uc.mem_write(0x7C00, bytes(sec))
            ax, fl = 0x0001, fl & ~1
        else:
            ax, fl = ax & 0xFF, fl & ~1
        uc.reg_write(UC_X86_REG_AX, ax)
        uc.mem_write(flo, (fl & 0xFFFF).to_bytes(2, 'little'))

    def population(s):
        """what POST found, from its own fields: the devices INT 19h can boot this time, in menu order"""
        m = s.m
        ta, tb = m.mem(PH('FD_TYPEA'), 2)
        t0, t1 = m.mem(PH('AT_T0'), 2)
        zip_drv = m.mem(PH('ZIP_DRV'), 1)[0]
        fixed = m.mem(0x475, 1)[0] - (1 if zip_drv else 0)
        out = []
        if ta: out.append('A')
        if tb and B_IN_MENU: out.append('B')
        if fixed > 0: out.append('C')
        if 1 in (t0, t1): out.append('CD')
        if zip_drv: out.append('Z')
        return out, zip_drv

    def keys(s, words):
        m = s.m
        rd = lambda a: int.from_bytes(m.mem(a, 2), 'little')
        tail, start, end = rd(0x41C), rd(0x480), rd(0x482)
        for w in words:
            m.uc.mem_write(0x400 + tail, w.to_bytes(2, 'little'))
            tail += 2
            if tail >= end: tail = start
        m.uc.mem_write(0x41C, tail.to_bytes(2, 'little'))

    def go(s, words, budget=80_000_000):
        """keys, then POST on from post_setup_hook. -> ('7C00', DL) | ('INT18', None) | ('SETUP', None) | ('HUNG', None)"""
        m, uc, syms = s.m, s.m.uc, s.syms
        s.keys(words)
        s.k16 = 0
        def i16(uc_, a, sz, ud):
            s.k16 += 1
            if s.live and s.k16 % 100 == 0:
                uc_.mem_write(0x46C, ((int.from_bytes(m.mem(0x46C, 2), 'little') + 1) & 0xFFFF).to_bytes(2, 'little'))
        o16 = int.from_bytes(m.mem(0x16 * 4, 2), 'little')
        res = {}
        def stop(name):
            def f(uc_, a, sz, ud):
                res['at'] = name; res['dl'] = uc_.reg_read(UC_X86_REG_DX) & 255
                uc_.emu_stop()
            return f
        hs = [uc.hook_add(UC_HOOK_CODE, stop('7C00'), None, 0x7C00, 0x7C00),
              uc.hook_add(UC_HOOK_CODE, stop('INT18'), None, 0xF0000 + syms['int18'], 0xF0000 + syms['int18']),
              uc.hook_add(UC_HOOK_CODE, stop('SETUP'), None, 0xF0000 + syms['setup_main'], 0xF0000 + syms['setup_main']),
              uc.hook_add(UC_HOOK_CODE, i16, None, 0xF0000 + o16, 0xF0000 + o16)]
        if 'boot_menu' in syms:
            s.at_menu = None
            def mon(uc_, a, sz, ud): s.at_menu = s.k16
            hs.append(uc.hook_add(UC_HOOK_CODE, mon, None, 0xF0000 + syms['boot_menu'], 0xF0000 + syms['boot_menu']))
        s.menu = None                                     # 0.94: the menu is a box that goes again, so it is read while it is up (at every marking of the choice)
        if 'mn_sel' in syms:
            def up(uc_, a, sz, ud): s.menu = s.screen_rows()
            hs.append(uc.hook_add(UC_HOOK_CODE, up, None, 0xF0000 + syms['mn_sel'], 0xF0000 + syms['mn_sel']))
        uc.reg_write(UC_X86_REG_CS, 0xF000)
        try:
            uc.emu_start(s.hook_at, 0x100000, 0, budget)
        except UcError as e:
            res['at'] = 'ERR ' + str(e)
        for h in hs: uc.hook_del(h)
        return res.get('at', 'HUNG'), res.get('dl')

    def int19_again(s, budget=20_000_000):
        """an INT 18h retry: INT 19h through the vector once more, the reads logged afresh"""
        m, uc = s.m, s.m.uc
        s.tl.clear(); uc.mem_write(0x7C00, bytes(512))
        res = {}
        def f(uc_, a, sz, ud):
            res['dl'] = uc_.reg_read(UC_X86_REG_DX) & 255; uc_.emu_stop()
        h = uc.hook_add(UC_HOOK_CODE, f, None, 0x7C00, 0x7C00)
        try:
            m.int(0x19, max_insn=budget)
        except UcError:
            pass
        uc.hook_del(h)
        return res.get('dl')

    def cmos_kept(s, order, ext):
        w = [r for r, v in s.m.cmos_writes[s.cmos_n:] if r in (0x39, 0x3D)]
        return s.m.cmos[0x39] == order and s.m.cmos[0x3D] == ext and not w, f'39h={s.m.cmos[0x39]:02X} 3Dh={s.m.cmos[0x3D]:02X} writes to them after the menu={w}'

    def screen_rows(s):
        return [r.rstrip() for r in Screen.read(s.m).rows_noattr('FD11: the menu rows are located by text; the hint row is also checked with has(..., LOG)')]


def menu_shown(rig, want):
    """the hint on the screen; in the box: the title, a blank line, exactly the numbered devices `want`, a blank line, the keys"""
    rows = [r[r.index('\xb3') + 1:r.rindex('\xb3')].strip() if r.count('\xb3') > 1 else '' for r in rig.menu or []]
    hint = Screen.read(rig.m).has(HINT_NEW, LOG)
    if TITLE not in rows:
        return False, f'hint={hint} no "{TITLE}" row'
    i = rows.index(TITLE)
    got = rows[i + 2:i + 2 + len(want)]
    exp = [f'{n} {NAME[d]}' for n, d in enumerate(want, 1)]
    prm = rows[i + 3 + len(want)] if i + 3 + len(want) < len(rows) and not rows[i + 1] and not rows[i + 2 + len(want)] else ''
    ok = hint and got == exp and prm.endswith('Choose   Enter Boot   Esc Normal order')
    return ok, f'hint={hint} rows={got} want={exp} prompt={prm!r}'


def normal_of(order, pop, zip_drv):
    """the drive the normal order boots in these rigs (CD / Zip boot off, every disk bootable): order 1 = A: first, 2 = C: only (80h)"""
    return 0x00 if order == 1 else 0x80


def drive_of(d, zip_drv):
    return {'A': 0x00, 'B': 0x00, 'C': 0x80, 'CD': 0xE0, 'Z': zip_drv}[d]


def fd11_l1(board, defs, key=F10):
    out, oks = [], True
    for rig in RIGS:
        r = Rig(board, defs, rig)
        pop, zd = r.population()
        at, dl = r.go([key, ESC])
        ok, msg = menu_shown(r, pop)
        oks &= ok and r.posted
        out.append(f'{rig}: {msg}')
    return oks, ' ; '.join(out)


def fd11_boot_each(board, defs):
    """B1, C1: every device of every rig, chosen once. -> (b1 ok, c1 ok, msg)"""
    b1 = c1 = True; out = []
    for rig in RIGS:
        pop, zd = Rig(board, defs, rig).population()
        for n, d in enumerate(pop, 1):
            want = drive_of(d, zd)
            order = 1 if want == 0x80 else 2              # the normal order of the case boots something else
            r = Rig(board, defs, rig, order=order)
            at, dl = r.go([F10, DIG(n)])
            first = r.tl[0] if r.tl else None
            ok = at == '7C00' and dl == want and (not r.tl if d == 'CD' else first == want) and want != normal_of(order, pop, zd)
            ck, cmsg = r.cmos_kept(order, 0x01)
            b1 &= ok; c1 &= ok and ck                     # C1 counts only a case that booted the choice
            out.append(f'{rig}/{n} {d}: {at} DL={dl if dl is None else hex(dl)} want {want:02X} reads={[hex(x) for x in r.tl[:3]]}' + ('' if ck else ' CMOS ' + cmsg))
    return b1, c1, ' ; '.join(out)


def fd11_once(board, defs):
    r = Rig(board, defs, 'A+B+C+CD', order=2)
    at, dl = r.go([F10, DIG(1)])                          # 1 = A:; the normal order (C: only) boots 80h
    dl2 = r.int19_again()
    ok = at == '7C00' and dl == 0x00 and dl2 == 0x80
    return ok, f'first boot {at} DL={dl}; INT 19h again: DL={dl2} (want 80h, the normal order)'


def fd11_esc(board, defs):
    r = Rig(board, defs, 'A+B+C+CD', order=2)
    at, dl = r.go([F10, ESC])
    shown, smsg = menu_shown(r, r.population()[0])
    polls = None if getattr(r, 'at_menu', None) is None else r.k16 - r.at_menu
    ok = shown and at == '7C00' and dl == 0x80 and polls is not None and polls < 50
    return ok, f'{at} DL={dl} INT 16h calls from the menu to the boot={polls} menu: {smsg}'


def fd11_repeat(board, defs):
    r = Rig(board, defs, 'A+B+C+CD', order=2)
    at, dl = r.go([F10, F10, F10, DIG(1)])                # 1 = A:
    return at == '7C00' and dl == 0x00, f'{at} DL={dl} (want 00h, A:)'


def fd11_timeout_dead(board, defs):
    r = Rig(board, defs, 'A+B+C+CD', order=2)
    at, dl = r.go([F10], budget=60_000_000)
    shown, smsg = menu_shown(r, r.population()[0])
    return shown and at == '7C00' and dl == 0x80, f'{at} DL={dl} (want 80h, the normal order) menu: {smsg}'


def fd11_timeout_live(board, defs):
    r = Rig(board, defs, 'A+B+C+CD', order=2)
    m, syms = r.m, r.syms
    if 'boot_menu' not in syms:
        return False, 'no boot_menu in this build'
    k = [0]
    def i16(uc_, a, sz, ud):
        k[0] += 1
        if k[0] % 100 == 0:
            uc_.mem_write(0x46C, ((int.from_bytes(m.mem(0x46C, 2), 'little') + 1) & 0xFFFF).to_bytes(2, 'little'))
    o16 = int.from_bytes(m.mem(0x16 * 4, 2), 'little')
    h = m.uc.hook_add(UC_HOOK_CODE, i16, None, 0xF0000 + o16, 0xF0000 + o16)
    t0 = int.from_bytes(m.mem(0x46C, 2), 'little')
    m.uc.reg_write(UC_X86_REG_DS, 0x40)
    try:
        m.call('boot_menu', max_insn=40_000_000)
    except UcError as e:
        return False, str(e)
    m.uc.hook_del(h)
    back = (m.uc.reg_read(UC_X86_REG_CS) << 4) + m.uc.reg_read(UC_X86_REG_EIP) == 0xF0000 + m.stub
    dt = (int.from_bytes(m.mem(0x46C, 2), 'little') - t0) & 0xFFFF
    sel = m.mem(PH('BOOT_SEL'), 1)[0]
    return back and 182 <= dt <= 184 and sel == 0, f'returned={back} ticks={dt} (want 182-184) BOOT_SEL={sel}'


def fd11_serial(board, defs):
    u = S.Uart(0x3F8, '16550')
    r = Rig(board, defs + ('-DATLAS_MONITOR',), 'A+B+C+CD', order=2, ext=0x03, cls=S.M11, uarts=[u], rx=b'1')      # 0.96: console redirection is a build option
    u.tx.clear()
    at, dl = r.go([F10])
    tx = bytes(u.tx).decode('latin1')
    ok = TITLE in tx and '1 Floppy A:' in tx and at == '7C00' and dl == 0x00
    return ok, f'COM1 has the title={TITLE in tx} the first item={"1 Floppy A:" in tx}; {at} DL={dl} (want 00h: "1" typed on COM1)'


def fd11_nokey(board):
    def one(defs):
        r = Rig(board, defs, 'A+B+C+CD', order=0)
        at, dl = r.go([])
        rows = r.screen_rows()
        return r, at, dl, list(r.tl), [w for w in r.m.cmos_writes], rows
    n = one(())                                           # the 0.94 report needs the menu in the build, so the rows are compared between two plain logs, the rest with the default build too
    a = one(('-DM20_NO_UI',))
    b = one(('-DM18_NO_FD11',))
    hint_a = [i for i, x in enumerate(a[5]) if x.startswith(HINT_NEW)]
    hint_b = [i for i, x in enumerate(b[5]) if x.startswith(HINT_OLD)]
    rest_a = [x for i, x in enumerate(a[5]) if i not in hint_a]
    rest_b = [x for i, x in enumerate(b[5]) if i not in hint_b]
    new_hint = len(hint_a) == 1 and a[5][hint_a[0]] == HINT_NEW and Screen.read(a[0].m).has(HINT_NEW, LOG)
    new_hint = new_hint and Screen.read(n[0].m).has(HINT_NEW, set(post_attrs()[2:4]))      # 0.95: the report's build colours the line: words white, keys yellow
    same = n[1:5] == a[1:5] == b[1:5] and rest_a == rest_b and hint_a == hint_b
    return new_hint and same, (f'boot {a[1]} DL={a[2]} vs {b[1]} DL={b[2]}; reads {[hex(x) for x in a[3]]} vs {[hex(x) for x in b[3]]}; CMOS writes equal={a[4] == b[4]}; '
                               f'other rows equal={rest_a == rest_b}; hint row {hint_a} {a[5][hint_a[0]] if hint_a else None!r}')


def fd11_del(board, defs):
    r = Rig(board, defs, 'A+B+C+CD', order=2)
    at, dl = r.go([DEL])
    return at == 'SETUP', f'stopped at {at}'


NO = ('-DM18_NO_FD11',)
for board in BOARDS:
    ok, msg = fd11_l1(board, ())
    check(f'FD11 L1 [{board}] F10 in the Del window: the hint "{HINT_NEW}", the menu lists exactly the devices POST found, numbered 1-n, then the prompt', ok, msg)
    ok, msg = fd11_l1(board, NO)
    red(f'FD11 L1 [{board}] -- fails with -DM18_NO_FD11', not ok, msg)
    ok, msg = fd11_l1(board, ('-DM19_NO_BBOOT',))
    red(f'FD11 L1 [{board}] -- fails with -DM19_NO_BBOOT (B: not offered)', not ok, msg)
    for defs, rd in (((), False), (NO, True), (('-DBUG_M18_FD11_NOF12',), True)):
        ok, msg = fd11_l1(board, defs, key=F12)
        (red if rd else check)(f'FD11 K12 [{board}{" " + defs[0] if defs else ""}] F12 opens the menu too (D223 item 2)' + (' -- must fail' if rd else ''), (not ok) if rd else ok, msg)
    b1, c1, msg = fd11_boot_each(board, ())
    check(f'FD11 B1 [{board}] each listed device, chosen, boots: first read = that drive, 0:7C00 with its DL', b1, msg)
    check(f'FD11 C1 [{board}] ... and with the choice booted, CMOS 39h / 3Dh are unchanged and never written after the menu', c1, '(the B1 runs)')
    b1n, c1n, msg = fd11_boot_each(board, NO)
    red(f'FD11 B1 [{board}] -- fails with -DM18_NO_FD11', not b1n, msg)
    b1n, c1n, msg = fd11_boot_each(board, ('-DM19_NO_BBOOT', '-DBUG_M18_FD11_BMENU'))
    red(f'FD11 B1 [{board}] -- fails with -DM19_NO_BBOOT -DBUG_M18_FD11_BMENU (B: offered and started with DL = 01h)', not b1n, msg)
    b1b, c1b, msg = fd11_boot_each(board, ('-DBUG_M18_FD11_CMOS',))
    red(f'FD11 C1 [{board}] -- fails with -DBUG_M18_FD11_CMOS (the choice written to 39h)', not c1b, msg)
    for fn, tag, what, bug in ((fd11_once, 'O1', 'the choice is taken once: the next INT 19h boots in the normal order', 'BUG_M18_FD11_STICKY'),
                               (fd11_esc, 'E1', 'Esc leaves the menu at once and the normal order boots', 'BUG_M18_FD11_NOESC'),
                               (fd11_repeat, 'R1', 'an F10 repeat in the menu is ignored, the digit after it still chooses', 'BUG_M18_FD11_ANYKEY'),
                               (fd11_timeout_dead, 'T1', 'IRQ 0 dead, no choice: the menu ends (B1-11 bound) and the normal order boots', 'BUG_M18_FD11_NOBOUND'),
                               (fd11_timeout_live, 'T2', 'a living tick, no choice: the menu waits 182 ticks (about 10 s) and leaves BOOT_SEL 0', 'BUG_M17_BOUNDED_TINY'),
                               (fd11_serial, 'S1', 'the COM1 mirror shows the menu; with redirection a digit typed on COM1 chooses', None)):
        ok, msg = fn(board, ())
        check(f'FD11 {tag} [{board}] {what}', ok, msg)
        ok, msg = fn(board, NO)
        red(f'FD11 {tag} [{board}] -- fails with -DM18_NO_FD11', not ok, msg)
        if bug:
            ok, msg = fn(board, ('-D' + bug,))
            red(f'FD11 {tag} [{board}] -- fails with -D{bug}', not ok, msg)
    ok, msg = fd11_nokey(board)
    check(f'FD11 N1 [{board}] no key: the boot path of -DM18_NO_FD11 (reads, DL, CMOS writes, screen) apart from the hint line, which is the new one', ok, msg)
    for defs in ((), NO):
        ok, msg = fd11_del(board, defs)
        check(f'FD11 D1 [{board} {" ".join(defs) or "default"}] control: Del still opens Setup', ok, msg)

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
