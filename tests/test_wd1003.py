# SPDX-License-Identifier: MIT
"""The WD1003 model itself (tests/wd1003_model.py), driven port by port with no ROM: python tests/test_wd1003.py   (no build, a second)
M rows: the model does what the manual pages say.  V rows: each violation it watches for can be made to fire, and the right way of doing the same thing leaves
the list empty.  A suite that relies on "no violations" (tests/test_mfm.py) relies on these rows.  Exit 1 on a FAIL."""
import collections, sys
sys.path.insert(0, 'tests')
from wd1003_model import Drive, Wd1003, correct, ecc, pat

tally = collections.Counter()


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:200])


class Host:
    """a careful user of the ports; `sloppy` names the one rule to break"""
    def __init__(self, c, sloppy=None):
        self.c, self.s = c, sloppy
        self.wait()

    def wait(self, sc=False):
        for _ in range(4000):
            v = self.c.rd(0x1F7, 1)
            if not v & 0x80 and (not sc or v & 0x10): return v
        return v

    def go(self, code, unit=0, c=0, h=0, s=1, n=1, wait=True):
        d = self.c.d[unit]
        self.c.wr(0x1F6, 0xA0 | unit << 4 | h, 1)
        big = bool(d and d.heads > 8)
        self.c.wr(0x3F6, 2 | ((big ^ (self.s == 'hs3')) << 3), 1)
        if wait: self.wait(True)
        for p, v in ((0x1F2, n & 255), (0x1F3, s), (0x1F4, c & 255), (0x1F5, c >> 8)): self.c.wr(p, v, 1)
        self.c.wr(0x1F7, code, 1)
        if self.s == 'nowait': return 0
        return self.wait()

    def params(self, unit=0):
        d = self.c.d[unit]
        self.go(0x91, unit, h=d.heads - 1, n=d.spt)

    def read(self, n=1, long=False):
        out = bytearray()
        for _ in range(n):
            v = self.wait()
            if not v & 8: break
            for _ in range(256):
                w = self.c.rd(0x1F0, 2); out += bytes([w & 255, w >> 8])
            for _ in range(4 if long else 0):
                if self.s != 'eccpoll': self.wait()
                out.append(self.c.rd(0x1F0, 1))
            if v & 1: break
        return bytes(out)

    def write(self, data, long=False):
        for i in range(0, 512, 2): self.c.wr(0x1F0, data[i] | data[i + 1] << 8, 2)
        for b in data[512:516] if long else b'':
            if self.s != 'eccpoll': self.wait()
            self.c.wr(0x1F0, b, 1)
        return self.wait()


def new(d1=None, sloppy=None, par=True, **k):
    c = Wd1003(Drive(**k), d1, allow_format=sloppy != 'format')
    h = Host(c, sloppy)
    if par: h.params()
    return c, h


def table(n=17, bad=()):
    t = bytearray(512)
    for i in range(n): t[2 * i], t[2 * i + 1] = 0x80 if i + 1 in bad else 0, i + 1
    return t


# ---- M: what the pages say
c, h = new()
check('M1 any other command aborts: IDENTIFY (ECh) gives ERR and Error 04h', h.go(0xEC) & 1 and c.rd(0x1F1, 1) == 4 and not c.touched())
h.go(0x20, c=100, h=2, s=5, n=20)
got = h.read(20)
want = b''.join(pat(100 + (i + 4 + 34) // 68, (2 + (i + 4) // 17) % 4, (i + 4) % 17 + 1) for i in range(20))
check('M2 a 20-sector read goes over the end of a track to the next head', got == want and not c.bad, c.bad)
h.go(0x20, c=614, h=3, s=17, n=1); check('M3 the last sector of the disk', h.read() == pat(614, 3, 17) and c.d[0].pos == 614)
check('M4 sector 18 of 17: ID not found', h.go(0x20, s=18) & 1 and c.rd(0x1F1, 1) == 0x10)
d = c.d[0]
x = d.sec(3, 1, 4); good = x.data; x.data = bytes([good[0] ^ 0x1C]) + good[1:]
v = h.go(0x20, c=3, h=1, s=4); check('M5 a 3-bit burst is corrected and reported (status 04h, no ERR)', v & 0x0D == 0x0C and h.read() == good, hex(v))
x.data = bytes([good[0] ^ 0xFF, good[1] ^ 1]) + good[2:]
v = h.go(0x20, c=3, h=1, s=4, n=3); r = h.read(3)
check('M6 a longer one: ERR, Error 40h, the sector is still transferred and the command ends there', v & 9 == 9 and c.rd(0x1F1, 1) == 0x40 and len(r) == 512 and r != good, hex(v))
n = sum(correct(bytes(512), (int.from_bytes(ecc(bytes(512)), 'big') ^ b << i).to_bytes(4, 'big'))[0] == 'corrected' for b in (1, 0x1F) for i in range(27))
check('M7 bursts inside the ECC bytes are corrected too', n == 54, n)
h.go(0x22, c=9, s=3); r = h.read(long=True); check('M8 a long read gives the data and its 4 ECC bytes', r == pat(9, 0, 3) + ecc(pat(9, 0, 3)))
h.go(0x32, c=9, s=3); h.write(bytes(516), True)
v = h.go(0x20, c=9, s=3); check('M9 a long write stores the ECC it was given (wrong on purpose here): the next read fails', v & 1 and c.rd(0x1F1, 1) == 0x40); h.read()
h.go(0x30, c=9, s=3); h.write(good); h.go(0x20, c=9, s=3); check('M10 a plain write repairs it', h.read() == good)
h.go(0x10); h.go(0x50, c=7, h=2, n=17); h.write(table(bad=(4,)))
v = h.go(0x40, c=7, h=2, s=1, n=3); w = h.go(0x40, c=7, h=2, s=4)
check('M11 Format writes ID fields and zeroes data; a sector marked 80h answers bad block', not v & 1 and w & 1 and c.rd(0x1F1, 1) == 0x80 and d.sec(7, 2, 1).data == bytes(512))
d.no_index = True; v = h.go(0x50, c=8, h=0, n=17); v = h.write(table()); check('M12 Format reports no error, even with no index pulse', not v & 1); d.no_index = False
check('M13 no violation in all of that', not c.bad, c.bad)
c, h = new(); c.d[0].ready_at = c.t + 500; v = h.go(0x10, wait=False); check('M14 not ready: the command aborts', v & 1 and c.rd(0x1F1, 1) == 4 and not v & 0x40)
c, h = new(); c.d[0].no_track0 = True; v = h.go(0x10); check('M15 Restore with no track 0 signal: Error 02h', v & 1 and c.rd(0x1F1, 1) == 2)
for kind, after in (('plain', True), ('latched', False)):
    c, h = new(); c.d[0].wf_on_write = kind; h.go(0x30); v = h.write(good); a = v & 0x21
    c.wr(0x3F6, 6, 1); c.wr(0x3F6, 2, 1); v = h.wait()
    check('M16 write fault, %s: ERR and status 20h; %s after a reset' % (kind, 'still there' if after else 'gone'), a == 0x21 and bool(v & 0x20) == after)
c, h = new(); c.wr(0x1F6, 0xB0, 1); check('M17 the second drive absent: its status is 00h', h.wait() == 0)
c.wr(0x1F6, 0xA0, 1); c.stuck = True; check('M18 a stuck controller stays busy', h.wait() == 0x80)
c, h = new(cyl=918, heads=15); h.go(0x20, c=1, h=12, s=2); check('M19 heads above 7 with 3F6h bit 3', h.read() == pat(1, 12, 2) and not c.bad, c.bad)
c, h = new(formatted=False); check('M20 an unformatted disk: ID not found', h.go(0x20) & 1 and c.rd(0x1F1, 1) == 0x10)

for k, buf, card, ok in ((0, 1, 'wa2', 1), (0, 0, 'wa2', 0), (3, 1, 'wa2', 0), (6, 1, 'wa2', 1), (7, 0, 'wa2', 1), (14, 1, 'wa2', 0), (14, 1, 'ibm', 1), (14, 0, 'ibm', 1)):
    c = Wd1003(Drive(buffered=bool(buf)), card=card); h = Host(c); h.params(); h.go(0x10 | k); v = h.go(0x20, c=200)
    check('M21 step code %Xh, drive %s a buffer, card %s: %s' % (k, 'with' if buf else 'without', card, 'read' if ok else 'steps lost, ID not found'), bool(v & 1) != bool(ok), hex(v))
c = Wd1003(Drive(), card='wah'); h = Host(c); a = h.wait(); h.go(0x10); check("M22 WD1006-WAH: seek complete shows only after a command", not a & 0x10 and h.wait() & 0x10, hex(a))


for alt in (False, True):
    c = Wd1003(Drive(), alt=alt); h = Host(c); h.params(); v = c.rd(0x3F6, 1)
    check('M23 3F6h read, alt=%s: %s' % (alt, 'the status' if alt else 'FFh, an empty bus'), v == (0x50 if alt else 0xFF) and c.rd(0x1F7, 1) & 0x50 == 0x50, hex(v))
    h.go(0x10); c.wr(0x1F7, 0x10, 1); a = c.irq; [c.rd(0x3F6, 1) for _ in range(20)]; b = c.irq; h.wait()
    check('M24 interrupt request 14, alt=%s: up after a command, still up after reads of 3F6h, gone after one of 1F7h' % alt, a and b and not c.irq, (a, b, c.irq))

for q, early in (('stay', False), (50, False), (50, True)):
    c = Wd1003(Drive(), fmt88=q, allow_format=True); h = Host(c); h.params(); h.go(0x10); h.go(0x70, c=3); c.wr(0x1F2, 17, 1); c.wr(0x1F7, 0x50, 1); [c.rd(0x1F7, 1) for _ in range(5)]; a = c.rd(0x1F7, 1)
    if not early and q != 'stay': h.wait()
    t = table()
    for i in range(0, 512, 2): c.wr(0x1F0, t[i] | t[i + 1] << 8, 2)
    v = h.wait(); check('M25 Format on a controller that is busy with DRQ (%s), table %s' % (q, 'at once' if early else 'in time'), a == 0x88 and not v & 0x88 and len([x for x in c.log if x[0] == 'format']) == 1
                        and [x[0] for x in c.bad] == (['table-while-busy'] * 256 if early else []), (hex(a), hex(v), c.bad[:1]))


# ---- V: each violation fires for the sloppy host and not for the careful one
def two_drives(c, h): h.go(0x10, 0); h.go(0x50, 0, n=17); h.write(table()); (h.go(0x10, 1) if h.s != 'restore' else 0); h.go(0x50, 1, n=17); h.write(table())
def upper(c, h): h.go(0x10); h.go(0x50, h=7, n=17); h.write(table()); (h.go(0x10) if h.s != 'restore' else 0); h.go(0x50, h=8, n=17); h.write(table())
def rd2(c, h): h.go(0x20, s=17, n=2); h.read(2)
def rdhs(c, h): h.go(0x20); h.read()
def rdlong(c, h): h.go(0x22); h.read(long=True)
def fmt(c, h): h.go(0x10); h.go(0x50, n=16 if h.s == 'shape' else 17); h.write(table())
def nowait(c, h):
    h.go(0x20)
    if h.s == 'nowait': c.wr(0x1F7, 0x20, 1); c.rd(0x1F0, 2)
def step(c, h): h.go(0x13 if h.s == 'step' else 0x17)
def nobuf(c, h): h.go(0x10 if h.s == 'nobuf' else 0x17); h.go(0x70 if h.s == 'nobuf' else 0x77, c=40); h.go(0x50, c=40, n=17); h.write(table())
def past(c, h): h.go(0x70, c=614 if h.s != 'past' else 615)
for name, fn, k, wants in (
        ('hs3', rdhs, dict(heads=9), 'hs3-missing'), ('hs3', rdhs, {}, 'hs3-on-small-drive'), ('params', rd2, {}, 'multi-sector-without-parameters'),
        ('eccpoll', rdlong, {}, 'ecc-byte-without-drq-check'), ('format', fmt, {}, 'format'), ('shape', fmt, {}, 'format-shape'),
        ('restore', two_drives, dict(d1=Drive()), 'format-without-restore'), ('restore', upper, dict(heads=9), 'format-without-restore'),
        ('nowait', nowait, {}, 'command-while-busy'), ('nowait', nowait, {}, 'data-read-without-drq'), ('past', past, {}, 'overtravel'), ('step', step, {}, 'step-code'), ('nobuf', nobuf, dict(buffered=False), 'format-off-cylinder')):
    res = []
    for s in (None, name):
        k = dict(k)
        if 'd1' in k: k['d1'] = Drive()
        c, h = new(sloppy=s, par=s != 'params', **k)
        if s != 'params' and 'd1' in k: h.params(1)
        fn(c, h); res.append({x[0] for x in c.bad})
    check('V %s: careful host clean, sloppy host caught' % wants, not res[0] and wants in res[1], res)
print('PASS %d FAIL %d' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
