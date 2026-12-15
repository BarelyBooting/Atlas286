#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Our own FAT12/FAT16 file tool for raw disk images (no mtools here). Works on a COPY you name; never run it on an original.
  python tools/fatput.py ls   IMG [DIR]
  python tools/fatput.py get  IMG PATH OUTFILE          (PATH like DOS/HIMEM.SYS; SZDD-compressed files can be expanded with --expand)
  python tools/fatput.py mkdir IMG PATH                  (M9c; sub-directories grow when full)
  python tools/fatput.py put  IMG PATH INFILE           (creates or replaces; directory must exist)
  python tools/fatput.py expand INFILE OUTFILE          (Microsoft COMPRESS/SZDD, e.g. HIMEM.SY_ -> HIMEM.SYS)
A partition table in sector 0 is honoured (first partition of type 01/04/06/0E). Short (8.3) names only, no long names written."""
import sys, struct, pathlib

class Fat:
    def __init__(self, path):
        self.f = open(path, 'r+b' if (len(sys.argv) > 1 and sys.argv[1] in ('put', 'mkdir')) else 'rb')
        mbr = self.rd(0, 512)
        self.base = 0
        if mbr[510:512] == b'\x55\xaa' and mbr[0] not in (0xEB, 0xE9) and mbr[0x1be + 4] in (1, 4, 6, 0xE):
            self.base = struct.unpack_from('<I', mbr, 0x1be + 8)[0] * 512
        b = self.rd(self.base, 512)
        self.bps, self.spc, self.res, self.nfat, self.rootn = struct.unpack_from('<HBHBH', b, 11)
        tot = struct.unpack_from('<H', b, 19)[0] or struct.unpack_from('<I', b, 32)[0]
        self.fatsz = struct.unpack_from('<H', b, 22)[0]
        self.rootsec = (self.rootn * 32 + self.bps - 1) // self.bps
        self.fat0 = self.res
        self.root0 = self.res + self.nfat * self.fatsz
        self.data0 = self.root0 + self.rootsec
        self.nclus = (tot - self.data0) // self.spc
        self.fat16 = self.nclus >= 4085
        self.fat = bytearray(self.rd(self.base + self.fat0 * self.bps, self.fatsz * self.bps))
        self.csz = self.spc * self.bps

    def rd(self, off, n):
        self.f.seek(off); return self.f.read(n)
    def wr(self, off, d):
        self.f.seek(off); self.f.write(d)
    def sec(self, s, n=1): return self.rd(self.base + s * self.bps, n * self.bps)
    def getfat(self, c):
        if self.fat16: return struct.unpack_from('<H', self.fat, c * 2)[0]
        v = struct.unpack_from('<H', self.fat, c * 3 // 2)[0]
        return v >> 4 if c & 1 else v & 0xFFF
    def setfat(self, c, v):
        if self.fat16: struct.pack_into('<H', self.fat, c * 2, v); return
        o = c * 3 // 2
        w = struct.unpack_from('<H', self.fat, o)[0]
        w = (w & 0x000F) | (v << 4) if c & 1 else (w & 0xF000) | (v & 0xFFF)
        struct.pack_into('<H', self.fat, o, w)
    @property
    def eoc(self): return 0xFFF8 if self.fat16 else 0xFF8
    def chain(self, c):
        out = []
        while 2 <= c < self.eoc and len(out) <= self.nclus:
            out.append(c); c = self.getfat(c)
        return out
    def cread(self, c): return self.sec(self.data0 + (c - 2) * self.spc, self.spc)
    def cwrite(self, c, d): self.wr(self.base + (self.data0 + (c - 2) * self.spc) * self.bps, d.ljust(self.csz, b'\0'))
    def dirbytes(self, cl):
        if cl == 0: return bytearray(self.sec(self.root0, self.rootsec))
        return bytearray(b''.join(self.cread(c) for c in self.chain(cl)))
    def dirwrite(self, cl, d):
        if cl == 0: self.wr(self.base + self.root0 * self.bps, bytes(d)); return
        for i, c in enumerate(self.chain(cl)): self.cwrite(c, bytes(d[i * self.csz:(i + 1) * self.csz]))
    @staticmethod
    def n83(name):
        n, _, e = name.upper().partition('.')
        return n.ljust(8)[:8].encode() + e.ljust(3)[:3].encode()
    def find(self, cl, name):
        d = self.dirbytes(cl); want = self.n83(name)
        for i in range(0, len(d), 32):
            if d[i] == 0: break
            if d[i] != 0xE5 and d[i + 11] != 0x0F and d[i:i + 11] == want:
                return i, d
        return None, d
    def walk(self, path):                 # -> (dircluster, filename)
        parts = [p for p in path.replace('\\', '/').split('/') if p]
        cl = 0
        for p in parts[:-1]:
            i, d = self.find(cl, p)
            if i is None: raise SystemExit(f'no such directory: {p}')
            cl = struct.unpack_from('<H', d, i + 26)[0]
        return cl, parts[-1] if parts else ''
    def ls(self, path):
        cl = 0
        for p in [x for x in path.replace('\\', '/').split('/') if x]:
            i, d = self.find(cl, p); cl = struct.unpack_from('<H', d, i + 26)[0]
        d = self.dirbytes(cl)
        for i in range(0, len(d), 32):
            if d[i] == 0: break
            if d[i] == 0xE5 or d[i + 11] == 0x0F or d[i + 11] & 8: continue
            print(f"{d[i:i+8].decode('latin1')}.{d[i+8:i+11].decode('latin1')} {'<DIR>' if d[i+11] & 16 else struct.unpack_from('<I', d, i + 28)[0]}")
    def get(self, path):
        cl, n = self.walk(path); i, d = self.find(cl, n)
        if i is None: raise SystemExit('not found: ' + path)
        c, sz = struct.unpack_from('<H', d, i + 26)[0], struct.unpack_from('<I', d, i + 28)[0]
        return b''.join(self.cread(x) for x in self.chain(c))[:sz]
    def freeslot(self, cl, d):            # M9c: a sub-directory grows by one cluster when full (the root cannot)
        i = next((k for k in range(0, len(d), 32) if d[k] in (0, 0xE5)), None)
        if i is None:
            if cl == 0: raise SystemExit('root directory full')
            c = next((c for c in range(2, self.nclus + 2) if self.getfat(c) == 0), None)
            if c is None: raise SystemExit('disk full')
            self.setfat(self.chain(cl)[-1], c); self.setfat(c, 0xFFFF if self.fat16 else 0xFFF)
            self.cwrite(c, b''); i = len(d); d += bytes(self.csz)
        return i
    def mkdir(self, path):                # M9c: no-op if it exists
        cl, n = self.walk(path); i, d = self.find(cl, n)
        if i is not None: return
        i = self.freeslot(cl, d)
        c = next((c for c in range(2, self.nclus + 2) if self.getfat(c) == 0), None)
        if c is None: raise SystemExit('disk full')
        self.setfat(c, 0xFFFF if self.fat16 else 0xFFF)
        def ent(name, cluster, attr):
            e = bytearray(32); e[0:11] = name; e[11] = attr
            struct.pack_into('<HH', e, 22, 0x6000, 0x2A21); struct.pack_into('<H', e, 26, cluster); return bytes(e)
        self.cwrite(c, ent(b'.          ', c, 0x10) + ent(b'..         ', cl, 0x10))
        d[i:i + 32] = ent(self.n83(n), c, 0x10)
        self.dirwrite(cl, d)
        for k in range(self.nfat): self.wr(self.base + (self.fat0 + k * self.fatsz) * self.bps, bytes(self.fat))
    def put(self, path, data):
        cl, n = self.walk(path); i, d = self.find(cl, n)
        if i is not None:
            for c in self.chain(struct.unpack_from('<H', d, i + 26)[0]): self.setfat(c, 0)
        else:
            i = self.freeslot(cl, d)
        need = (len(data) + self.csz - 1) // self.csz
        free = [c for c in range(2, self.nclus + 2) if self.getfat(c) == 0][:need]
        if len(free) < need: raise SystemExit('disk full')
        for k, c in enumerate(free):
            self.setfat(c, free[k + 1] if k + 1 < need else 0xFFFF if self.fat16 else 0xFFF)
            self.cwrite(c, data[k * self.csz:(k + 1) * self.csz])
        e = bytearray(32); e[0:11] = self.n83(n); e[11] = 0x20
        struct.pack_into('<HH', e, 22, 0x6000, 0x2A21)           # fixed time/date (2021-01-01), no clock dependence
        struct.pack_into('<H', e, 26, free[0] if free else 0); struct.pack_into('<I', e, 28, len(data))
        d[i:i + 32] = e
        if i + 32 < len(d) and d[i + 32] == 0 and False: pass
        self.dirwrite(cl, d)
        for k in range(self.nfat): self.wr(self.base + (self.fat0 + k * self.fatsz) * self.bps, bytes(self.fat))
        self.f.flush()

def expand(b):
    assert b[:8] == b'SZDD\x88\xf0\x27\x33', 'not an SZDD file'
    size = struct.unpack_from('<I', b, 10)[0]
    win = bytearray(b' ' * 4096); pos = 4096 - 16
    out = bytearray(); i = 14
    while len(out) < size and i < len(b):
        fl = b[i]; i += 1
        for bit in range(8):
            if len(out) >= size or i >= len(b): break
            if fl >> bit & 1:
                c = b[i]; i += 1; out.append(c); win[pos] = c; pos = (pos + 1) & 4095
            else:
                lo, hi = b[i], b[i + 1]; i += 2
                p = lo | (hi & 0xF0) << 4; n = (hi & 15) + 3
                for k in range(n):
                    c = win[(p + k) & 4095]; out.append(c); win[pos] = c; pos = (pos + 1) & 4095
    return bytes(out[:size])

if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['expand']:
        pathlib.Path(a[2]).write_bytes(expand(pathlib.Path(a[1]).read_bytes())); sys.exit()
    if a[0] == 'ls': Fat(a[1]).ls(a[2] if len(a) > 2 else '')
    elif a[0] == 'get': pathlib.Path(a[3]).write_bytes(Fat(a[1]).get(a[2]))
    elif a[0] == 'mkdir': Fat(a[1]).mkdir(a[2])
    elif a[0] == 'put': Fat(a[1]).put(a[2], pathlib.Path(a[3]).read_bytes())
    else: raise SystemExit(__doc__)
