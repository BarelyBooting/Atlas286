# SPDX-License-Identifier: MIT
"""A modelled WD1003-class MFM hard disk controller for the Unicorn harness (Atlas 0.95), written from hardware manuals only:
  [IBM] AT Fixed Disk and Diskette Drive Adapter (1984), [WA2] WD1003-WA2 OEM manual (1986), [MMx] WD1003V-MM1/MM2 (1989), [WAH] WD1006-WAH (1987), [ST225] ST-225 OEM manual.
It is a model of those pages, not of a real card (evidence label U). No driver or BIOS source was read for it.

    Drive(cyl, heads, spt)      one ST-506 drive: a dict of tracks, each a list of Sector records with their own ID field, data and ECC; no IDs until formatted
    Wd1003(d0, d1)              the controller: rd(port, size) / wr(port, val, size), the interface of tests/ata_model.AtaIde
    c.log                       every command as it was taken: ('cmd', unit, code, cyl, head, sector, count), and 'step', 'write', 'format', 'reset'
    c.bad                       VIOLATIONS: things a BIOS must never do. A good run leaves this list empty; tests/test_wd1003.py shows that each one can fill it
Step rates [WA2 5-3, IBM 8, ST225 17]: a drive with a step buffer follows steps 5-200 us or at least 3 ms apart and loses some in between; one without a buffer
needs 3 ms. A lost step leaves the heads short of where the controller thinks they are; only the ID field tells it. Codes 1h-5h, Eh and Fh are a violation.
card='wah': write fault and seek complete in the status are those of the last command's end, not live [WD1006-WAH engineering specification, 15].
Time is counted in status reads (1F7h and 3F6h): c.t.
3F6h, read: FFh by default, an empty bus, as on IBM's adapter, whose 3F6h is "a four bit write only register" [IBM 15, 36]. alt=True (or Wd1003.ALT = True): the status, as on
later cards [WA2 6-4, MMx 11, WAH 5.3.1]. Until 2026-12-29 the model always answered there, which hid that Atlas asked for the status at 3F6h only.
fmt88: after 50h the status is 88h, busy and DRQ together, against [IBM 6]: 'stay' = until the table has come, as 86Box's controller was measured to do on 2026-12-29; a
number = for that many status reads, then 58h; a table sent before that is a violation (a real card's bits mean nothing while it is busy);
'never' = 80h, busy alone, until a reset. Default 0: none of this.
c.irq: interrupt request 14 is waiting. A command and each block of data raise it; only a status read at 1F7h, a reset or the next command takes it back [IBM 5].

What the pages say and this model does: eight commands, anything else aborts [IBM 7]; a command aborts when the drive is not ready, a seek is not complete
or a write fault is on [IBM 6-7]; ready, write fault, seek complete and index are live lines of the selected drive; Error reads 01h after a reset or a
diagnose [IBM 4]; a reset loses step rate and drive parameters; heads 8-15 need 3F6h bit 3 [IBM 5]; an uncorrectable sector is still transferred, then the
command ends [IBM 8]; a corrected one goes on, status bit 2; a long transfer adds 4 ECC bytes moved as bytes [IBM 9]; Format reports no errors [IBM 10]."""

POLY = 0x140A0445               # x32+x28+x26+x19+x17+x10+x6+x2+1 [MMx 26]


def _table():
    out = []
    for b in range(256):
        r = b << 24
        for _ in range(8):
            r = (r << 1 ^ (POLY if r & 0x80000000 else 0)) & 0xFFFFFFFF
        out.append(r)
    return out


_T = _table()


def ecc(data):
    """the 4 ECC bytes of a data field: preset to ones, from the address mark on"""
    r = 0xFFFFFFFF
    for b in b'\xA1\xF8' + bytes(data):
        r = (r << 8 & 0xFFFFFFFF) ^ _T[r >> 24 ^ b]
    return r.to_bytes(4, 'big')


def correct(data, code):
    """-> (status, data): 'ok', 'corrected' (one error burst of up to 5 bits) or 'bad'"""
    s = int.from_bytes(ecc(data), 'big') ^ int.from_bytes(code, 'big')
    if not s:
        return 'ok', bytes(data)
    word = int.from_bytes(bytes(data) + bytes(code), 'big')
    n = (len(data) + 4) * 8
    for i in range(n):           # the syndrome run backwards: at shift i it is the burst itself when the burst ends i bits from the end
        if s < 32:
            w = (word ^ s << i).to_bytes(n // 8, 'big')
            return ('corrected', w[:len(data)]) if s.bit_length() + i <= n else ('bad', bytes(data))
        s = (s ^ POLY) >> 1 | 0x80000000 if s & 1 else s >> 1
    return 'bad', bytes(data)


class Sector:
    def __init__(self, c, h, s, bad=False, data=None):
        self.c, self.h, self.s, self.flag = c, h, s, bad
        self.data = bytes(data) if data is not None else bytes(512)
        self.ecc = ecc(self.data)
        self.id_ok = self.dam = True


def pat(c, h, s):
    return bytes((c * 7 + h * 31 + s * 13 + i * 5 + (i >> 8)) & 255 for i in range(512))


class Drive:
    def __init__(self, cyl=615, heads=4, spt=17, formatted=True, interleave=3, ready_at=0, fill=pat, id8=False, buffered=True):
        self.buffered = buffered
        self.cyl, self.heads, self.spt = cyl, heads, spt
        self.formatted, self.interleave, self.fill, self.id8 = formatted, interleave, fill, id8
        self.pos, self.ready_at = 5 % cyl, ready_at      # the heads are parked anywhere
        self.tracks = {}
        self.wf = self.wf_latched = self.no_track0 = self.no_index = False
        self.wf_on_write = None      # 'plain' or 'latched': the fault comes up in the middle of the next write
        self.sticky_seek = False     # seek complete never comes back after a step
        self.dead_tracks = set()     # (c, h) the surface keeps no ID or data on, whatever is written

    def track(self, c, h):
        if (c, h) not in self.tracks:
            if not self.formatted:
                return []
            order = [0] * self.spt
            at = 0
            for s in range(1, self.spt + 1):
                while order[at]:
                    at = (at + 1) % self.spt
                order[at] = s
                at = (at + self.interleave) % self.spt
            self.tracks[c, h] = [Sector(c, self.idh(h), s, data=self.fill(c, h, s)) for s in order]
        return self.tracks[c, h]

    def idh(self, h):
        return h if self.id8 else h & 7

    def sec(self, c, h, s):
        return next(x for x in self.track(c, h) if x.s == s)


class Wd1003:
    ALT = False                      # the default of alt

    def __init__(self, d0=None, d1=None, busy=3, allow_format=False, card='wa2', alt=None, fmt88=0):
        self.fmt88, self.fmt, self.st, self.t88 = fmt88, False, 'idle', 0
        self.alt, self.irq = self.ALT if alt is None else alt, False
        self.card, self.lat = card, 0
        self.d, self.busy_reads, self.allow_format = [d0, d1], busy, allow_format
        self.log, self.bad = [], []
        self.t = 0
        self.stuck = False
        self.reg = {1: 1, 2: 1, 3: 1, 4: 0, 5: 0, 6: 0xA0}
        self.wr1 = 32
        self.ctl = 0
        self.err = self.corr = 0
        self.fmt_key = None
        self.srst_count = 0
        self.cmd_hook = None         # test hook: called with (self, code) before a command is taken
        self._reset()
        self.busy_until = -1         # power-on: POST gets here seconds later, with the self-test long over; a reset makes it busy again

    # ---- helpers
    def _reset(self):
        self.par, self.known, self.step = [None, None], [None, None], [13, 13]
        self.wr1, self.lat = 32, 0
        self.reg.update({1: 1, 2: 1, 3: 1, 4: 0, 5: 0, 6: 0})
        self.st = 'idle'
        self.err = self.corr = 0
        self.pend_lat = False
        self.buf = bytearray()
        self.tail = 0
        self.busy_until = self.t + self.busy_reads
        self.seek_until = [0, 0]
        self.ecc_poll = True
        self.fmt_key = None
        for d in self.d:
            if d:
                d.wf_latched = False

    @property
    def unit(self):
        return self.reg[6] >> 4 & 1

    @property
    def drv(self):
        return self.d[self.unit]

    def ready(self):
        return self.drv is not None and self.t >= self.drv.ready_at

    def lines(self):
        d = self.drv
        if d is None:
            return 0
        s = 0x40 if self.ready() else 0
        if self.t >= self.seek_until[self.unit]:
            s |= 0x10
        if d.wf or d.wf_latched:
            s |= 0x20
        if self.ready() and not d.no_index and self.t % 200 == 0:
            s |= 0x02
        return s

    def status(self):
        self.t += 1
        self.ecc_poll = True
        if self.busy88(): return 0x80 if self.fmt88 == 'never' else 0x88
        if self.stuck or self.t <= self.busy_until:
            return 0x80
        ln = self.lines()
        if self.card == 'wah':
            if self.st == 'idle' and self.pend_lat:
                self.lat, self.pend_lat = ln & 0x30, False
            ln = ln & ~0x30 | self.lat
        return ln | (0x08 if self.st in ('out', 'in') else 0) | (4 if self.corr else 0) | (1 if self.err else 0)

    def busy88(self):
        return self.fmt and self.st == 'in' and (self.fmt88 in ('stay', 'never') or self.fmt88 and self.t < self.t88)

    def note(self, what, *a):
        self.bad.append((what,) + a)

    def fail(self, e):
        self.err, self.reg[1] = 1, e
        self.st = 'idle'

    def move(self, c):
        """step the selected drive to cylinder c, as the controller believes the heads are where it left them"""
        u, d = self.unit, self.drv
        if self.known[u] is None:
            self.restore()               # [WA2 5-3]: no step rate set yet: it recalibrates by itself first
        if self.known[u] is None:
            return
        n = c - self.known[u]
        if n:
            k = self.step[u]
            us = 35 if k == 0 else {14: 3.2, 15: 16}[k] if k > 13 and self.card != 'ibm' else 500 * k
            if abs(n) > 1 and us < 3000 and not (d.buffered and 5 <= us <= 200):
                self.log.append(('lost', u, n))
                d.pos += n // 2
            else:
                d.pos += n
            if d.pos >= d.cyl:
                self.note('overtravel', u, d.pos)
                d.pos = d.cyl - 1
            d.pos = max(0, d.pos)
            self.log.append(('step', u, n))
            self.known[u] = c
            self.seek_until[u] = 1 << 60 if d.sticky_seek else self.t + 4

    def restore(self):
        u, d = self.unit, self.drv
        self.log.append(('step', u, -d.pos))
        d.pos = 0                    # paced by seek complete: no step is lost at any rate [IBM 9]
        if d.no_track0:
            self.known[u] = None
            return False
        self.known[u] = 0
        self.seek_until[u] = 1 << 60 if d.sticky_seek else self.t + 4
        return True

    def head(self, h=None):
        """the head the drive sees: 3F6h bit 3 enables the fourth select line [IBM 5]"""
        d = self.drv
        h = self.reg[6] & 15 if h is None else h
        hs3 = self.ctl >> 3 & 1
        if d and d.heads > 8 and not hs3:
            self.note('hs3-missing', self.unit, h)
        if d and d.heads <= 8 and hs3:
            self.note('hs3-on-small-drive', self.unit)
        return h if hs3 else h & 7

    def find(self):
        """the addressed sector of the track under the heads -> Sector or an Error value"""
        d = self.drv
        h = self.head()
        if h >= d.heads or d.no_index or (d.pos, h) in d.dead_tracks:
            return 0x10
        c = self.reg[4] | self.reg[5] << 8
        for x in d.track(d.pos, h):
            if x.id_ok and (x.c, x.h, x.s) == (c, d.idh(h), self.reg[3]):
                return 0x80 if x.flag else x if x.dam else 0x01
        return 0x10

    def advance(self):
        self.reg[2] = self.reg[2] - 1 & 255
        if self.reg[2] == 0:
            return False
        p = self.par[self.unit]
        if p is None:
            self.note('multi-sector-without-parameters', self.unit)
            p = (1, 17)
        self.reg[3] += 1
        if self.reg[3] > p[1]:
            self.reg[3] = 1
            h = (self.reg[6] & 15) + 1
            if h >= p[0]:
                h = 0
                c = (self.reg[4] | self.reg[5] << 8) + 1
                self.reg[4], self.reg[5] = c & 255, c >> 8 & 255
                self.move(c)
            self.reg[6] = self.reg[6] & 0xF0 | h
        return True

    # ---- commands
    def command(self, code):
        if self.cmd_hook:
            self.cmd_hook(self, code)
        u = self.unit
        c = self.reg[4] | self.reg[5] << 8
        if self.stuck or self.t <= self.busy_until:
            self.note('command-while-busy', u, code)
            return
        if self.st != 'idle':
            self.note('command-while-drq', u, code)
        self.log.append(('cmd', u, code, c, self.reg[6] & 15, self.reg[3], self.reg[2]))
        self.err = self.corr = 0
        self.pend_lat = True
        self.reg[1] = 0
        self.st, self.buf, self.tail = 'idle', bytearray(), 0
        self.busy_until = self.t + self.busy_reads
        if code == 0x90:
            self.par, self.wr1 = [None, None], 32
            self.reg[1] = 1
            return
        if code == 0x91:
            self.par[u] = ((self.reg[6] & 15) + 1, self.reg[2])
            return
        k = code & 0xF0
        if k not in (0x10, 0x70) and code not in (0x20, 0x21, 0x22, 0x23, 0x30, 0x31, 0x32, 0x33, 0x40, 0x41, 0x50):
            return self.fail(0x04)
        if k in (0x10, 0x70) and code & 15 in (1, 2, 3, 4, 5, 14, 15):
            self.note('step-code', u, code)
        ln = self.lines()
        if ln & 0x70 != 0x50:
            return self.fail(0x04)
        d = self.drv
        if k == 0x10:
            self.step[u] = code & 15
            if not self.restore():
                return self.fail(0x02)
            self.fmt_key = 'restored', u
            return
        if k == 0x70:
            self.step[u] = code & 15
            return self.move(c)
        self.move(c)
        if self.known[u] is None:
            return self.fail(0x10)
        self.long = code & 0xF2 in (0x22, 0x32)
        if k == 0x20:
            self.load()
        elif k == 0x40:
            while True:
                r = self.find()
                if isinstance(r, int):
                    return self.fail(r)
                how, _ = correct(r.data, r.ecc)
                if how == 'bad':
                    return self.fail(0x40)
                self.corr |= how == 'corrected'
                if not self.advance():
                    return
        elif k == 0x30:
            self.st = 'in'
        elif k == 0x50:
            self.st = 'in'
        self.fmt = k == 0x50
        if self.fmt and self.fmt88 not in (0, 'stay', 'never'): self.t88 = self.t + self.fmt88

    def load(self):
        r = self.find()
        if isinstance(r, int):
            return self.fail(r)
        if self.long:
            self.buf, self.tail = bytearray(r.data), 4
            self.eccb = bytearray(r.ecc)
        else:
            how, data = correct(r.data, r.ecc)
            self.buf = bytearray(data)
            self.corr |= how == 'corrected'
            if how == 'bad':
                self.err, self.reg[1] = 1, 0x40     # still transferred, then the command ends
        self.st = 'out'
        self.busy_until = self.t + self.busy_reads

    def out_done(self):
        self.st = 'idle'
        if not self.err and self.advance():
            self.load()
            self.irq = True          # the next block is ready; none at the end of a read [IBM 9]

    def in_done(self):
        d, u = self.drv, self.unit
        self.irq = True
        self.st = 'idle'
        self.busy_until = self.t + self.busy_reads
        if d.wf_on_write:
            if d.wf_on_write == 'latched':
                d.wf_latched = True
            else:
                d.wf = True
            d.wf_on_write = None
            return self.fail(0x04)
        if self.fmt:
            return self.format(bytes(self.buf[:512]))
        r = self.find()
        if isinstance(r, int):
            return self.fail(r)
        r.data = bytes(self.buf[:512])
        r.ecc = bytes(self.buf[512:516]) if self.long else ecc(r.data)
        self.log.append(('write', u, d.pos, self.head(), self.reg[3]))
        self.buf = bytearray()
        if self.advance():
            self.st = 'in'

    def format(self, table):
        d, u = self.drv, self.unit
        c, h, n = self.reg[4] | self.reg[5] << 8, self.head(), self.reg[2]
        self.log.append(('format', u, c, h, n, table))
        self.buf = bytearray()
        if not self.allow_format:
            self.note('format', u, c, h)
        key = (u, h >> 3)
        if self.fmt_key not in (key, ('restored', u)):
            self.note('format-without-restore', u, c, h, self.fmt_key)       # [IBM 10]: after a change of drive, and between heads 0-7 and 8 up
        self.fmt_key = key
        if d.pos != c:
            self.note('format-off-cylinder', u, c, d.pos)
        if h >= d.heads or n != d.spt:
            self.note('format-shape', u, h, n)
        if d.no_index:
            return                                                         # no error report [IBM 10]
        d.tracks[c, h] = [Sector(c, d.idh(h), table[2 * i + 1], table[2 * i] == 0x80) for i in range(n)]
        if self.reg[3] and any(table[2 * i] not in (0, 0x80) for i in range(n)):
            self.note('format-flag', u, c, h)

    # ---- ports
    def rd(self, port, size):
        r = port - 0x1F0
        if port == 0x3F6 and not self.alt:
            self.t += 1
            return 0xFF
        if port in (0x1F7, 0x3F6):
            v = self.status()
            if port == 0x1F7 and not v & 0x80: self.irq = False
            return v
        if r == 0:
            if self.st != 'out' or self.stuck or self.t <= self.busy_until:
                self.note('data-read-without-drq')
                return 0xFFFF
            if self.buf:
                v = self.buf[0] | self.buf[1] << 8
                del self.buf[:2]
                if size != 2:
                    self.note('byte-read-of-data')
                self.ecc_poll = False
                if not self.buf and not self.tail:
                    self.out_done()
                return v
            if size != 1 or not self.ecc_poll:
                self.note('ecc-byte-without-drq-check')              # [IBM 9]
            self.ecc_poll = False
            v = self.eccb[4 - self.tail]
            self.tail -= 1
            if not self.tail:
                self.out_done()
            return v
        if self.stuck or self.t <= self.busy_until:
            return 0x80                                                  # any register read while busy gives the status [IBM 6]
        return self.reg[r] if r != 6 else self.reg[6] | 0xA0

    def wr(self, port, val, size):
        r = port - 0x1F0
        if port == 0x3F6:
            if self.ctl & 4 and not val & 4:
                self.srst_count += 1
                self.log.append(('reset',))
                self.irq = False
                self._reset()
            self.ctl = val & 255
            return
        if r == 0:
            if self.st != 'in' or self.stuck or self.t <= self.busy_until:
                return self.note('data-write-without-drq')
            if self.busy88() and self.fmt88 != 'stay': self.note('table-while-busy')
            n = len(self.buf)
            self.buf += bytes([val & 255, val >> 8 & 255])[:size]
            if n >= 512 and (size != 1 or not self.ecc_poll):
                self.note('ecc-byte-without-drq-check')
            self.ecc_poll = False
            if len(self.buf) >= (516 if self.long and not self.fmt else 512):
                self.in_done()
            return
        if r == 7:
            self.irq = True
            return self.command(val & 255)
        if self.stuck or self.t <= self.busy_until:
            return self.note('register-write-while-busy', r)
        if r == 1:
            self.wr1 = val & 255
            return
        if r == 6 and (val ^ self.reg[6]) & 0x10:
            self.fmt_key = None
        self.reg[r] = val & 255

    # ---- for the tests
    def cmds(self, *codes):
        """the commands of these kinds (10h = any Restore, 70h = any Seek), all of them without arguments"""
        return [x for x in self.log if x[0] == 'cmd' and (not codes or (x[2] & 0xF0 if x[2] >> 4 in (1, 7) else x[2]) in codes)]

    def touched(self):
        """anything that moved heads or could change the disk"""
        return [x for x in self.log if x[0] in ('step', 'write', 'format')]
