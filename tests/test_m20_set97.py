# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Tony Atkins
"""0.96: four Setup settings, each Off or as before unless somebody sets it (switch M20_NO_SET97 = the code of before).
  Keyboard repeat (CMOS 3Ch bit 4), Boot sector write warning (3Ch bit 3), Drive write cache (38h bit 4), Pause on the start-up report (38h bit 3).
Why 38h: 3Dh bits 1-0 were the ROM monitor and console redirection up to 0.95, so an older machine arrives with any value there; they stay unused. 38h is the signature,
A2h or A3h, which no older version wrote with bits 4-3 set. An older version that finds one of them set takes its own settings for invalid and loads its defaults.
Modelled machine and drives (tests/harness.py, ata_model.py, wd1003_model.py). Evidence label U: nothing here has run on a real drive or keyboard.
Rows: U upgrade and downgrade, S Setup, K keyboard, C write cache, P pause, W write warning, WM the same on an MFM disk, T what the disk path costs."""
import sys, struct
from concurrent.futures import ProcessPoolExecutor
sys.path[:0] = [__file__.replace('\\', '/').rsplit('/', 1)[0], __file__.replace('\\', '/').rsplit('/', 2)[0] + '/tools']
from test_m12_storage import build, disk, MultiIde, Machine, cmos_default, fix_sums
from ata_model import AtaDev
from atapi_model import Dev
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import UC_X86_REG_IP, UC_X86_REG_CS, UC_X86_REG_EFLAGS
import test_setup as TS
import test_mfm as MF
from wd1003_model import Wd1003
from setupnav import SetupNav
from screen import Screen, setup_any
from priv import P, PRIV_PHYS

OLD = ('-DM20_NO_SET97',)
IMG = {}                                                # (board, defs) -> (image, symbols), built by the parent
NEAT = '86box-neat'                                     # own CMOS and MFM disks; the PB686 has neither
KBD, WARN = 0x10, 0x08                                  # of CMOS 3Ch
CACHE, PAUSE = 0x10, 0x08                               # of CMOS 38h
NEW = {'Keyboard repeat': (0x3C, KBD, 'Normal', 'Fast'), 'Boot sector write warning': (0x3C, WARN, 'Off', 'On'),
       'Drive write cache': (0x38, CACHE, "Drive's default", 'Off'), 'Pause on the start-up report': (0x38, PAUSE, 'Off', 'On')}
TEXT = ' Change boot sector of hard disk %d? Y/N '
Y, N, ESC, A = 0x1579, 0x316E, 0x011B, 0x1E61


def take(images):
    IMG.update(images)


class Kbd(Machine):
    """keeps what goes to the keyboard; mode: 'ok' takes F3h and its byte, 'nof3' does not answer F3h, 'none' answers nothing"""
    mode = 'ok'
    f3 = False

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sent = []

    def _out(self, uc, port, size, val, ud):
        if port == 0x60 and self.kbd_cmd is None:
            self.sent.append(val & 255)
            if self.mode == 'ok' and (val == 0xF3 or self.f3):
                self.f3 = val == 0xF3
                self.scan_q.append(0xFA)
                return
        super()._out(uc, port, size, val, ud)


def cmos(x38=0, x3c=0, x3d=0x41, sig=0xA2, **kw):
    c = cmos_default()
    c[0x38], c[0x39], c[0x3C], c[0x3D] = sig | x38, 0, x3c, x3d
    c[0x10] = 0x40
    for r, v in kw.items():
        c[int(r[1:], 16)] = v
    fix_sums(c)
    return c


def boot(img, c, ide=None, mode='ok', until='post_setup_hook', ram=640):
    m = Kbd(*img, c, ram_kb=ram)
    m.mode, m.kbd_ack = mode, mode != 'none'
    m.ide = ide
    m.add_card(0x3D4)
    m.boot(0xF0000 + img[1][until], max_insn=60_000_000)
    return m


def opt(m):
    return m.mem(PRIV_PHYS + P['HD_OPT'], 1)[0] if 'HD_OPT' in P else -1


def push(m, k):
    t = int.from_bytes(m.mem(0x41C, 2), 'little')
    m.uc.mem_write(0x400 + t, k.to_bytes(2, 'little'))
    m.uc.mem_write(0x41C, (t + 2 if t + 2 < 0x3E else 0x1E).to_bytes(2, 'little'))


def empty(m):
    return m.mem(0x41A, 2) == m.mem(0x41C, 2)


def ide2(a=None, b=None):
    x = MultiIde(a or disk(4096, 3, mult=16), ())
    x.dev[1] = b
    return x


def wcd(**k):
    return disk(4096, 3, mult=16, **{**dict(wcache=True), **k})


def ef(ide):
    return [(x[1], x[4]) for x in ide.log if x[0] == 'ata-cmd' and x[2] == 0xEF]


# ---- the write warning
def ask(m, keys, video=0xB8000):
    """answer the question with `keys`, one each time the ring is empty; -> the list of (text on the line, attributes) seen"""
    seen, keys, s = [], list(keys), m.syms
    if 'bs_ask.w' not in s:
        return seen

    def poll(uc, a, n, ud):
        if not m.polls:
            r = bytes(uc.mem_read(video, 4000)); off = 2 * ((int.from_bytes(uc.mem_read(0x44A, 2), 'little') - 40) // 2)
            seen.append((r[off:off + 80:2].decode('cp437'), set(r[off + 1:off + 80:2])))
        m.polls += 1
        if keys and empty(m):
            push(m, keys.pop(0))

    def start(uc, a, n, ud):
        m.polls = 0
    m.polls = 0
    m.uc.hook_add(UC_HOOK_CODE, start, None, 0xF0000 + s['bs_ask'], 0xF0000 + s['bs_ask'])
    m.uc.hook_add(UC_HOOK_CODE, poll, None, 0xF0000 + s['bs_ask.w'], 0xF0000 + s['bs_ask.w'])
    return seen


def wr(m, how, n=1, c=0, h=0, s=1, dl=0x80, ah=None, lba=0, al=0):
    """a write: 'chs' (AH=03h) or 'edd' (AH=43h)"""
    m.uc.mem_write(0x20000, bytes((i * 7 + (i >> 9) * 3 + 11) & 255 for i in range(min(n, 127) * 512 or 512)))
    if how == 'edd':
        m.uc.mem_write(0x600, struct.pack('<BBHHHQ', 0x10, 0, n, 0, 0x2000, lba))
        r = m.int(0x13, ax=(ah or 0x43) << 8 | al, dx=dl, ds=0, si=0x600, max_insn=30_000_000)
        r['n'] = int.from_bytes(m.mem(0x602, 2), 'little')
    else:
        r = m.int(0x13, ax=(ah or 3) << 8 | n & 255, bx=0, cx=(c & 255) << 8 | (c >> 8) << 6 | s, dx=h << 8 | dl, es=0x2000, max_insn=30_000_000)
        r['n'] = r['ax'] & 255
    r['ah'], r['cf'] = r['ax'] >> 8 & 255, r['fl'] & 1
    return r


def warm(defs, x3c=WARN, a=None, b=None, mode=3, cols=80):
    """a booted PB686 with the warning on; the text screen is filled, so a change that stays shows"""
    ide = ide2(a, b)
    m = boot(IMG['pb686', defs], cmos(x3c=x3c), ide)
    m.uc.mem_write(0x449, bytes([mode, cols, 0]))
    m.uc.mem_write(0x44E, b'\0\0')
    m.uc.mem_write(0xB0000, bytes(i * 3 & 255 for i in range(0x1000)))
    m.uc.mem_write(0xB8000, bytes(i * 5 & 255 for i in range(0x4000)))
    return m, ide


def vid(m):
    return m.mem(0xB0000, 0x1000) + m.mem(0xB8000, 0x4000)


def nwr(ide):
    return sum(x[0] == 'ata-write' for x in ide.log)


def row_w(a, defs):
    k = a[0]
    YES, NO = (0, 0), (3, 1)
    # name: (what is called, keys, asked, result (AH, CF), sectors done)
    CASE = {'chsy': (dict(how='chs'), [Y], 1, YES, 1), 'chsn': (dict(how='chs'), [N], 1, NO, 0), 'esc': (dict(how='chs'), [ESC], 1, NO, 0), 'other': (dict(how='chs'), [A, 0x1C0D, Y], 1, YES, 1),
            'late': (dict(how='chs'), [], 1, NO, 0), 'eddy': (dict(how='edd'), [Y], 1, YES, 1), 'eddn': (dict(how='edd'), [N], 1, NO, 0), 'eddv': (dict(how='edd', al=1), [N], 1, NO, 0),
            'manyn': (dict(how='chs', n=17), [N], 1, NO, 0), 'manyy': (dict(how='chs', n=17), [Y], 1, YES, 17), 'emanyn': (dict(how='edd', n=64), [N], 1, NO, 0), 'upper': (dict(how='chs'), [0x1559], 1, YES, 1),
            'sec2': (dict(how='chs', s=2), [], 0, YES, 1), 'head1': (dict(how='chs', h=1), [], 0, YES, 1), 'cyl1': (dict(how='chs', c=1), [], 0, YES, 1), 'lba1': (dict(how='edd', lba=1), [], 0, YES, 1),
            'zero': (dict(how='chs', n=0), [], 0, (1, 1), None), 'big': (dict(how='chs', n=200), [], 0, (9, 1), 0), 'ezero': (dict(how='edd', n=0), [], 0, YES, 0), 'ebig': (dict(how='edd', n=128), [], 0, (1, 1), 128),
            'ehi': (dict(how='edd', lba=1 << 32), [], 0, (1, 1), None), 'fmt': (dict(how='chs', ah=5), [], 0, (0x0C, 1), None)}
    if k in CASE:
        kw, keys, asked, want, done = CASE[k]
        m, ide = warm(defs)
        v0, d0, w0 = vid(m), bytes(ide.dev[0].media[:0x10000]), nwr(ide)
        seen = ask(m, keys)
        r = wr(m, **kw)
        ok = [s[0] for s in seen] == [TEXT % 0] * asked and (r['ah'], r['cf']) == want and (done is None or r['n'] == done) and vid(m) == v0 and r['fl'] & 0x200
        ok = ok and (nwr(ide) - w0 == (done if want == YES else 0)) and (want == YES or bytes(ide.dev[0].media[:0x10000]) == d0) and (not asked or seen[0][1] == {0x4F})
        return ok, f'asked {seen} ah={r["ah"]:02X} cf={r["cf"]} done={r["n"]} screen {"kept" if vid(m) == v0 else "CHANGED"} sectors written {nwr(ide) - w0}'
    if k == 'cyl256':                                   # cylinder 256 has CH = 0: bits 7-6 of CL tell it from cylinder 0
        m, ide = warm(defs, a=AtaDev(400000, mult=16, sparse=True))
        seen = ask(m, [])
        r = wr(m, 'chs', c=256)
        return not seen and (r['ah'], r['cf']) == YES, (seen, r)
    if k == 'two':                                      # the second disk, by its own number; both ways, both calls
        m, ide = warm(defs, b=disk(4096, 5))
        seen = ask(m, [N, N, Y])
        rs = [wr(m, 'chs', dl=0x81), wr(m, 'edd', dl=0x81), wr(m, 'chs', dl=0x81)]
        return [s[0] for s in seen] == [TEXT % 1] * 3 and [(r['ah'], r['n']) for r in rs] == [(3, 0), (3, 0), (0, 1)], (seen, [(r['ah'], r['n']) for r in rs])
    if k == 'read':                                     # reads and verifies are never asked about
        m, ide = warm(defs)
        seen = ask(m, [])
        rs = [wr(m, 'chs', ah=2), wr(m, 'chs', ah=4), wr(m, 'edd', ah=0x42), wr(m, 'edd', ah=0x44)]
        return not seen and [r['ah'] for r in rs] == [0] * 4, (seen, rs)
    if k == 'off':                                      # Off: nothing is asked, in any mode
        m, ide = warm(defs, x3c=0)
        seen = ask(m, [N])
        rs = [wr(m, 'chs'), wr(m, 'edd')]
        return not seen and [r['ah'] for r in rs] == [0, 0], (seen, rs)
    if k == 'ahead':                                    # a Y typed before the question does not answer it
        m, ide = warm(defs)
        push(m, Y)
        push(m, Y)
        seen = ask(m, [])
        r = wr(m, 'chs')
        return len(seen) == 1 and r['ah'] == 3 and nwr(ide) == 0, (seen, r)
    if k == 'mode':                                     # MDA text, 40 columns; graphics modes: refused without a question, the picture untouched
        mode = int(a[1], 16)
        m, ide = warm(defs, mode=mode, cols=40 if mode in (1, 4) else 80)
        v0 = vid(m)
        seen = ask(m, [Y], 0xB0000 if mode == 7 else 0xB8000)
        r = wr(m, 'chs')
        text = mode in (1, 2, 7)
        return [s[0] for s in seen] == [TEXT % 0] * text and vid(m) == v0 and (r['ah'], nwr(ide)) == ((0, 1) if text else (3, 0)) and (not text or seen[0][1] == {0x70 if mode == 7 else 0x4F}), \
            f'mode {mode:02X}h asked {seen} ah={r["ah"]:02X} written {nwr(ide)} screen kept {vid(m) == v0}'
    if k == 'page':                                     # a program shows page 1
        m, ide = warm(defs)
        m.uc.mem_write(0x44E, b'\0\x10')
        seen = ask(m, [Y], 0xB9000)
        v0 = vid(m)
        r = wr(m, 'chs')
        return [s[0] for s in seen] == [TEXT % 0] and vid(m) == v0 and r['ah'] == 0, (seen, r)
    if k == 'regs':                                     # what the caller gets back is what it gets without the warning
        out = []
        for x in (WARN, 0):
            m, ide = warm(defs, x3c=x)
            ask(m, [Y, Y])
            for how in ('chs', 'edd'):
                r = wr(m, how)
                out.append({q: r[q] for q in ('ax', 'bx', 'cx', 'dx', 'n')})
        return out[:2] == out[2:], out
    raise KeyError(k)


def row_wm(a, defs):                                    # MFM: write, write long, format of the first track
    w = Wd1003(MF.ST225())
    MF._img[NEAT, defs] = IMG[NEAT, defs]
    c = MF.cmos(2)
    c[0x3C] |= WARN if a[0] != 'off' else 0
    fix_sums(c)
    m = MF.mach(NEAT, w, c, defs)
    keys = {'y': [Y], 'n': [N], 'off': [], 'not': [], 'fmty': [Y], 'fmtn': [N], 'fmt1': []}[a[0]]
    m.uc.mem_write(0x449, b'\x03\x50\0')
    seen = ask(m, keys * 2)
    w0 = len(w.cmds(0x30, 0x32, 0x50))
    if a[0].startswith('fmt'):
        m.uc.mem_write(MF.BUF, bytes(x for s in range(1, 18) for x in (0, s)) + bytes(478))
        r = [MF.i13(m, 5, 17, 0, 1 if a[0] == 'fmt1' else 0, 1)]
    else:
        s = 2 if a[0] == 'not' else 1
        m.uc.mem_write(MF.BUF, bytes(0x420))
        r = [MF.i13(m, 3, 1, 0, 0, s), MF.i13(m, 0x0B, 1, 0, 0, s)]
    ah = [x['ax'] >> 8 & 255 for x in r]
    sent = len(w.cmds(0x30, 0x32, 0x50)) - w0
    no = a[0] in ('n', 'fmtn')
    asked = len(r) if a[0] in ('y', 'n', 'fmty', 'fmtn') else 0
    return len(seen) == asked and ah == [3 if no else 0] * len(r) and (sent == 0) == no, f'asked {len(seen)} ah={ah} commands sent {sent}'


def row_c(a, defs):                                     # the write cache
    k = a[0]
    img = IMG['pb686', defs]
    if k == 'dflt':                                     # the drive's default: nothing is sent, whatever the drive has
        ide = ide2(wcd(), wcd())
        m = boot(img, cmos(x3c=KBD | WARN, x38=PAUSE), ide)
        m.int(0x13, ax=0, dx=0x80, max_insn=80_000_000)
        return not ef(ide) and ide.dev[0].wc and ide.dev[1].wc, ef(ide)
    if k == 'early':                                    # a disk reset in POST before the CMOS has been judged: nothing is sent at the default, and with Off it is sent later
        out = []
        for x in (0, CACHE):
            ide = ide2(wcd(), wcd())
            m = boot(img, cmos(x38=x), ide, until='cmos_post')
            m.uc.reg_write(UC_X86_REG_EFLAGS, 2)
            save = m.uc.context_save()
            n = len(ide.cmd_log)
            m.call('hd_reset', max_insn=80_000_000)
            out.append((len(ide.cmd_log) > n, ef(ide)))
            m.uc.context_restore(save)
        return out == [(True, [])] * 2, out
    if k == 'on':
        ide = ide2(wcd(), wcd())
        m = boot(img, cmos(x38=CACHE), ide)
        return ef(ide) == [(0, 0x82), (1, 0x82)] and not ide.dev[0].wc and not ide.dev[1].wc, ef(ide)
    if k == 'one':                                      # only the disk that has one
        ide = ide2(disk(4096, 3), wcd())
        boot(img, cmos(x38=CACHE), ide)
        return ef(ide) == [(1, 0x82)], ef(ide)
    if k in ('w83', 'cdrom'):                           # IDENTIFY words 82-83 that say nothing (an old drive); a CD-ROM beside the disk
        ide = ide2(disk(4096, 3, w83=int(a[1], 16))) if k == 'w83' else ide2(wcd(), Dev('cd', bytes(8192)))
        boot(img, cmos(x38=CACHE), ide)
        sent = [x for x in ide.cmd_log if x == 0xEF]
        return len(sent) == (k == 'cdrom') and len(ef(ide)) == len(sent), (sent, ef(ide))
    if k == 'rst':                                      # INT 13h AH=a clears the setting in the drive: it is sent again, to both
        ide = ide2(wcd(), wcd())
        m = boot(img, cmos(x38=CACHE), ide)
        n = len(ef(ide))
        if a[1] == '14': ide.dev[0].wc = ide.dev[1].wc = True          # (the model's 90h leaves the cache alone)
        r = m.int(0x13, ax=int(a[1], 16) << 8, dx=0x80, max_insn=80_000_000)
        return r['ax'] >> 8 == 0 and ef(ide)[n:] == [(0, 0x82), (1, 0x82)] and not ide.dev[0].wc and not ide.dev[1].wc, (r['ax'] >> 8, ef(ide))
    if k == 'abrt':                                     # refused: asked once and never again, the disk works
        ide = ide2(wcd(refuse_wc='abrt'), None)
        m = boot(img, cmos(x38=CACHE), ide)
        m.int(0x13, ax=0, dx=0x80, max_insn=80_000_000)
        r = [wr(m, 'edd', n=4, lba=9), wr(m, 'edd', n=4, lba=9, ah=0x42)]
        return ef(ide) == [(0, 0x82)] and [x['ah'] for x in r] == [0, 0], (ef(ide), r)
    if k == 'hang':                                     # it goes busy and stays busy: POST goes on, and the first call gets it back with a reset
        ide = ide2(wcd(refuse_wc='hang'), None)
        m = boot(img, cmos(x38=CACHE), ide)
        m.int(0x13, ax=0, dx=0x80, max_insn=80_000_000)
        r = [wr(m, 'edd', n=4, lba=9), wr(m, 'edd', n=4, lba=9, ah=0x42)]
        return ef(ide) == [(0, 0x82)] and [x['ah'] for x in r] == [0, 0], (ef(ide), r)
    if k == 'same':                                     # commands beside EFh, and the data, are what they are without it
        out = []
        for x in (0, CACHE):
            ide = ide2(wcd())
            m = boot(img, cmos(x38=x), ide)
            r = [wr(m, 'edd', n=20, lba=9)['ah'], wr(m, 'edd', n=20, lba=9, ah=0x42)['ah']]
            out.append((r, m.mem(0x20000, 20 * 512), bytes(ide.dev[0].media[:40 * 512]), [q for q in ide.log if not (q[0] == 'ata-cmd' and q[2] == 0xEF)]))
        return out[0] == out[1] and out[0][0] == [0, 0], [o[0] for o in out]
    if k == 'badsum':                                   # the settings are not valid: nothing of them is used
        ide = ide2(wcd())
        c = cmos(x38=CACHE | PAUSE, x3c=KBD | WARN)
        c[0x3F] ^= 1
        m = boot(img, c, ide)
        return not ef(ide) and 0xF3 not in m.sent and opt(m) == 0 and c[0x38] & 0x18 == 0 and c[0x3C] == 0, (ef(ide), opt(m), c[0x38:0x3E].hex())
    if k == 'mfm':
        w = Wd1003(MF.ST225())
        MF._img[NEAT, defs] = IMG[NEAT, defs]
        c = MF.cmos(2)
        c[0x38] |= CACHE
        fix_sums(c)
        m = MF.mach(NEAT, w, c, defs)
        r = MF.i13(m, 0)
        return m.mem(0x475, 1) == b'\1' and not w.cmds(0xEF) and not w.bad and r['ax'] >> 8 == 0 and opt(m) & 0x0F == 0, (w.cmds(0xEF), w.bad[:3], opt(m))
    raise KeyError(k)


def row_k(a, defs):                                     # the keyboard
    img, old = IMG['pb686', defs], IMG['pb686', OLD]
    mode = a[1] if len(a) > 1 else 'ok'
    base = boot(old, cmos(), ide2(), mode).sent
    m = boot(img, cmos(x3c=KBD if a[0] == 'fast' else 0), ide2(), mode)
    x = m.sent
    if a[0] == 'normal' or mode == 'none': return x == base and len(base) > 3, (bytes(x).hex(), bytes(base).hex())
    i = len(base) - next(i for i in range(len(base)) if base[-1 - i] == 0xED) + 1          # behind EDh and its byte
    extra = [0xF3, 0x00] if mode == 'ok' else [0xF3] * 3 + [0xF4]
    return x == base[:i] + extra + base[i:], (bytes(x).hex(), bytes(base).hex())


def row_p(a, defs):                                     # the pause: post_setup_hook from its entry to its end, with a clock that runs
    k = a[0]
    img = IMG['pb686', defs]
    s = img[1]
    c = cmos(x38=PAUSE if k != 'off' else 0)
    m = boot(img, c, ide2(), 'none' if k == 'nokbd' else 'ok')
    if k == 'warm': m.uc.mem_write(PRIV_PHYS + P['WARM_FLG'], b'\x04')
    n0, st = len(m.post_com), dict(n=0, t=0, end=None, at=None)
    keys = {'a': [A], 'del': [0x53E0], 'f10': [0x4400], 'warm': [A]}.get(k, [])
    if k in ('ahead', 'aheaddel'): push(m, A if k == 'ahead' else 0x5300)
    if k == 'ahead': keys = []

    def tick(uc, ad, sz, ud):
        st['n'] += 1
        if st['n'] % 4 == 0:
            st['t'] += 1
            t = int.from_bytes(uc.mem_read(0x46C, 2), 'little')
            uc.mem_write(0x46C, ((t + 1) & 0xFFFF).to_bytes(2, 'little'))
        if st['t'] == 200 and keys: push(m, keys.pop(0))
        if st['t'] > 400 or k == 'dead' and st['n'] > 70000:
            st['end'] = 'waiting'
            uc.emu_stop()
    if k == 'dead':                                     # no timer tick: a key still ends the pause
        old = tick

        def tick(uc, ad, sz, ud):
            st['n'] += 1
            if st['n'] == 69000: push(m, A)
            if st['n'] > 75000:
                st['end'] = 'waiting'
                uc.emu_stop()
    for name in ('setup_main', 'boot_menu'):
        m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, nm: (st.update(end=nm), uc.emu_stop()), name, 0xF0000 + s[name], 0xF0000 + s[name])
    m.uc.hook_add(UC_HOOK_CODE, tick, None, 0xF0000 + s['post_setup_hook.w'], 0xF0000 + s['post_setup_hook.w'])
    m.call('post_setup_hook', max_insn=60_000_000)
    end = st['end'] or 'went on'
    said = b'Paused: press any other key to start the PC' in bytes(m.post_com[n0:])
    want = {'off': ('went on', False), 'on': ('waiting', True), 'a': ('went on', True), 'warm': ('went on', True), 'del': ('setup_main', True), 'f10': ('boot_menu', True), 'nokbd': ('went on', False),
            'ahead': ('waiting', True), 'aheaddel': ('setup_main', True), 'dead': ('went on', True)}[k]
    ok = (end, said) == want and (k not in ('a', 'warm') or 200 <= st['t'] < 215) and (k not in ('off', 'nokbd') or 25 <= st['t'] <= 30)
    return ok, (end, said, st['t'], st['n'])


def row_u(a, defs):                                     # from and to older versions
    k, out = a[0], []
    board = {'pb': 'pb686', 'neat': NEAT}[a[1]]
    if k == 'up':                                       # every value 0.94 to 0.96 can leave in 3Dh bits 1-0, under both signatures: all four settings at their defaults, the bits kept
        for sig in (0xA2, 0xA3):
            for lo in range(4):
                c, ide = cmos(sig=sig, x3d=0x40 | lo, x3c=0x25), ide2(wcd())
                m = boot(IMG[board, defs], c, ide)
                seen = ask(m, [N])
                r = wr(m, 'chs')
                nav = SetupNav(board)
                sh = {l: nav.value(Screen.read(TS.run(*IMG[board, defs], bytearray(c), nav.keys(l))[0]), l, setup_any()) for l in NEW} if sig == 0xA2 else {}
                if opt(m) or ef(ide) or 0xF3 in m.sent or seen or r['ah'] or c[0x3D] != 0x40 | lo or c[0x3C] != 0x25 or c[0x38] & 0xFE != 0xA2 or any(sh[l] != NEW[l][2] for l in sh): out.append((hex(sig), lo, opt(m), ef(ide), seen, c[0x38:0x3E].hex(), sh))
        return not out, out
    if k == 'keep':                                     # a start keeps what is set
        for x38 in (0, CACHE, PAUSE, CACHE | PAUSE):
            for x3c in (0x25, 0x25 | KBD, 0x25 | WARN):
                c = cmos(x38=x38, x3c=x3c)
                m = boot(IMG[board, defs], c, ide2())
                if c[0x38] & 0x18 != x38 or c[0x3C] != x3c or c[0x39:0x3C] != bytes([0]) * 2 + bytes([c[0x3B]]) or not TS.sums_ok(c) or b'invalid' in m.post_com: out.append((hex(x38), hex(x3c), c[0x38:0x40].hex()))
        return not out, out
    if k == 'hd':                                       # hd_init reads the CMOS by itself: "Primary IDE channel" None still counts beside the two settings in 38h
        for x38 in (0, CACHE, PAUSE, CACHE | PAUSE):
            for x3b in (0, 4):
                m = boot(IMG[board, defs], cmos(x38=x38, x3b=x3b), ide2(wcd()))
                if m.mem(0x475, 1)[0] != (x3b == 0): out.append((hex(x38), x3b, m.mem(0x475, 1)[0]))
        return not out, out
    if k == 'down':                                     # the code of before finds our settings
        for x38, x3c in ((0, KBD | WARN), (CACHE, 0), (PAUSE, 0), (CACHE | PAUSE, KBD | WARN)):
            c = cmos(x38=x38, x3c=5 | x3c, x3d=0xC0, x39=1, x10=0x24)
            m = boot(IMG[board, OLD], c, ide2(wcd()))
            said = b'Atlas options invalid, defaults loaded' in m.post_com if board == 'pb686' else b'CMOS check failed: defaults restored' in m.post_com
            if not x38: ok = not said and c[0x39] == 1 and c[0x3C] == 5 | x3c and c[0x3D] == 0xC0 and c[0x10] == 0x24
            else: ok = said and c[0x39] == 0 and c[0x3C] == 0 and c[0x3D] & 0xBE == 0 and c[0x38] & 0x18 == 0 and c[0x10] == (0x24 if board == 'pb686' else 0x40)
            if not ok or not TS.sums_ok(c): out.append((hex(x38), hex(x3c), said, c[0x10], c[0x38:0x40].hex()))
        return not out, out
    raise KeyError(k)


def row_s(a, defs):                                     # Setup
    board = {'pb': 'pb686', 'neat': NEAT}[a[1]]
    img, nav, out = IMG[board, defs], SetupNav(board), []
    if a[0] == 'v':                                     # the two pages as text
        for l in ('Keyboard repeat', 'Pause on the start-up report', 'Drive write cache', 'Boot sector write warning'):
            s = Screen.read(TS.run(*img, cmos(), nav.keys(l))[0])
            print('\n'.join(s.row_text(r, setup_any()).rstrip() for r in range(25)), flush=True)
        return True, ''
    if not set(NEW) <= {i[2].strip() for i in nav.items}: return False, 'Setup has no such rows'
    base = dict(x38=0, x3c=0x25, x3d=0x43)
    if a[0] == 'row':                                   # each row shows and changes its own bit and nothing else
        for l, (reg, bit, v0, v1) in NEW.items():
            for hi in (0, 0x18):                        # the neighbours clear and set
                for on in (0, bit):
                    c = cmos(**base)
                    for r, b, *_ in NEW.values(): c[r] |= b & hi
                    c[reg] = c[reg] & ~bit | on
                    fix_sums(c)
                    c0 = bytes(c)
                    v = nav.value(Screen.read(TS.run(*img, bytearray(c), nav.keys(l))[0]), l, setup_any())
                    m, how = TS.run(*img, c, nav.keys(l) + [TS.RT] + TS.SAVE)
                    diff = {(i, c0[i] ^ c[i]) for i in range(0x10, 0x40) if c0[i] != c[i] and i not in (0x2E, 0x2F, 0x3E, 0x3F)} ^ ({(0x38, 1)} if (c0[0x38] ^ c[0x38]) == 1 else set())
                    diff = {(i, b & ~1 if i == 0x38 else b) for i, b in diff}
                    if v != (v1 if on else v0) or how != 'save-reset' or diff != {(reg, bit)} or not TS.sums_ok(c): out.append((l, hex(hi), on, v, how, diff))
        return not out, out
    if a[0] == 'defl':                                  # "Restore all defaults" puts all four back
        c = cmos(x38=0x18, x3c=0x3D)
        m, how = TS.run(*img, c, nav.keys('Restore all defaults') + [TS.ENT, TS.KY] + TS.SAVE)
        return how == 'save-reset' and c[0x38] & 0x18 == 0 and c[0x3C] == 0 and TS.sums_ok(c), (how, c[0x38:0x40].hex())
    if a[0] == 'gap':                                   # no two items on one line, all inside the page, help for each
        for p in range(len(nav.pages)):
            rows = [r for _, r in nav.labels(p)]
            if p in (1, 2) and (len(rows) != len(set(rows)) or max(rows) > 17): out.append((nav.pages[p], rows))
        for l in NEW:
            s = Screen.read(TS.run(*img, cmos(), nav.keys(l))[0])
            if not s.row_text(nav.HELP, setup_any()).strip() or l not in s.row_text(nav.row(l), setup_any()): out.append(l)
        return not out, out
    raise KeyError(a[0])


def row_t(a, defs):                                     # instructions of one call, warning Off and On, against the code of before
    op, n = a[0], int(a[1])
    got = []
    for d, x in ((OLD, 0), (defs, 0), (defs, WARN)):
        ide = ide2()
        m = boot(IMG['pb686', d], cmos(x3c=x), ide)
        cnt = [0]

        def one(uc, ad, sz, ud):
            cnt[0] += 1
        h = m.uc.hook_add(UC_HOOK_CODE, one)
        r = wr(m, 'edd' if op[0] == 'e' else 'chs', n=n, s=5, lba=100, ah={'r': 2, 'w': 3, 'v': 4, 'er': 0x42, 'ew': 0x43}[op])
        m.uc.hook_del(h)
        got.append((cnt[0], r['ah']))
    d = [g[0] - got[0][0] for g in got]
    return all(g[1] == 0 for g in got) and (d[1] == 0 if op in ('r', 'v', 'er') else 0 <= d[1] <= 2) and d[2] <= 13, f'{got[0][0]} instructions before; now Off {d[1]:+d}, On {d[2]:+d}'


def row(name, defs):
    k, *a = name.split('-')
    return dict(W=row_w, WM=row_wm, C=row_c, K=row_k, P=row_p, U=row_u, S=row_s, T=row_t)[k](a, defs)


ROWS = ['U-up-pb', 'U-up-neat', 'U-keep-pb', 'U-keep-neat', 'U-hd-pb', 'U-down-pb', 'U-down-neat', 'S-row-pb', 'S-row-neat', 'S-defl-pb', 'S-defl-neat', 'S-gap-pb', 'S-gap-neat',
        'K-normal', 'K-fast', 'K-fast-nof3', 'K-normal-none', 'K-fast-none',
        'C-dflt', 'C-early', 'C-on', 'C-one', 'C-w83-0000', 'C-w83-FFFF', 'C-cdrom', 'C-rst-0', 'C-rst-D', 'C-rst-14', 'C-abrt', 'C-hang', 'C-same', 'C-badsum', 'C-mfm',
        'P-off', 'P-on', 'P-a', 'P-warm', 'P-del', 'P-f10', 'P-nokbd', 'P-ahead', 'P-aheaddel', 'P-dead'] + \
       ['W-' + x for x in ('chsy chsn esc other late upper eddy eddn eddv manyn manyy emanyn sec2 head1 cyl1 lba1 zero big ezero ebig ehi fmt cyl256 two read off ahead '
                           'mode-1 mode-2 mode-7 mode-4 mode-6 mode-12 mode-54 page regs').split()] + \
       ['WM-' + x for x in 'y n off not fmty fmtn fmt1'.split()] + ['T-%s-%d' % (o, n) for o in ('r', 'w', 'v', 'er', 'ew') for n in (1, 17)]
REDS = ((OLD[0], ('S-row-pb', 'K-fast', 'C-on', 'P-on', 'W-chsn')), ('-DBUG_S97_3D', ('U-up-pb',)), ('-DBUG_S97_SIGLOST', ('U-keep-pb',)), ('-DBUG_S97_HDSIG', ('U-hd-pb',)), ('-DBUG_KBF_ALWAYS', ('K-normal',)),
        ('-DBUG_KBF_NORESYNC', ('K-fast-nof3',)), ('-DBUG_WC_NORESET', ('C-rst-0', 'C-rst-D')), ('-DBUG_WC_BLIND', ('C-one', 'C-w83-FFFF')), ('-DBUG_WC_AGAIN', ('C-abrt',)), ('-DBUG_WC_EARLY', ('C-early',)),
        ('-DBUG_PAUSE_NOKBD', ('P-nokbd',)), ('-DBUG_PAUSE_AHEAD', ('P-ahead',)), ('-DBUG_BSW_ONE', ('W-manyn',)), ('-DBUG_BSW_NOEDD', ('W-eddn',)), ('-DBUG_BSW_CYL', ('W-cyl256',)),
        ('-DBUG_BSW_AHEAD', ('W-ahead',)), ('-DBUG_BSW_GFX', ('W-mode-6', 'W-mode-12')), ('-DBUG_BSW_LATE', ('W-late',)), ('-DBUG_BSW_KEEP', ('W-chsy',)))
MREDS = (('-DBUG_BSW_NOMFM', ('WM-n', 'WM-fmtn')), ('-DBUG_S97_HDSIG', ('C-mfm',)))     # on the board that runs MFM disks


def job(j):
    name, defs = j
    try:
        ok, msg = row(name, defs)
    except Exception as e:                              # a harness fault is not a verdict about the BIOS
        return name, defs, None, repr(e)[:300]
    return name, defs, bool(ok), msg


def main():
    want = [x for x in sys.argv[1:] if not x.startswith('-')]
    for d in [(), OLD] + [(f,) for f, _ in REDS[1:]]:
        IMG['pb686', d] = build(d, board='pb686')
    for d in [(), OLD] + [(f,) for f, _ in MREDS]:
        IMG[NEAT, d] = build(d, board=NEAT)
    jobs = [(r, ()) for r in ROWS] + [(r, (f,)) for f, rs in REDS + MREDS for r in rs]
    if want: jobs = [j for j in jobs if any(j[0].startswith(w) for w in want)]
    bad = cnr = 0
    with ProcessPoolExecutor(4, initializer=take, initargs=(IMG,)) as ex:
        for name, defs, ok, msg in ex.map(job, jobs):
            if ok is None:
                word, cnr = 'COULD-NOT-RUN', cnr + 1
            elif defs:
                word = 'FAIL RED not caught' if ok else 'PASS RED caught'
                bad += ok
            else:
                word = 'PASS' if ok else 'FAIL'
                bad += not ok
            print(word, *defs, name, '|', str(msg)[:400], flush=True)
    print('SUMMARY rows=%d failing=%d could_not_run=%d' % (len(jobs), bad, cnr))
    sys.exit(1 if bad else 2 if cnr or not jobs else 0)


if __name__ == '__main__':
    if sys.argv[1:] == ['--show']:
        for b in ('pb686', NEAT): IMG[b, ()] = build((), board=b)
        row('S-v-pb', ()), row('S-v-neat', ())
        sys.exit(0)
    main()
