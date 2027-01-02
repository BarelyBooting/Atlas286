# SPDX-License-Identifier: MIT
"""A modelled primary IDE channel with ATAPI devices (CD-ROM 2048 B, Zip 512 B) for the Unicorn harness (M8).
Logic only, port by port: task file, signature, IDENTIFY PACKET DEVICE, PACKET with a 12-byte packet,
byte-count driven PIO data phases (blocks of `maxblk` bytes), CHECK CONDITION with sense data, soft reset.
It is a model written from the ATAPI/ATA public descriptions; it is NOT a real drive and proves nothing about timing.
String I/O: Unicorn hands `rep insw` / `rep outsw` to the port hooks one word at a time, so rd/wr see the same calls as for single IN/OUT. A block with
an odd byte count gives or takes one byte with its last word (the other byte is padding). bad_data counts data port accesses that a drive would not
answer: while BSY, or with no data phase (a burst that runs past its DRQ block).
hold_1f7 (per device) models a drive that waits for a read of the MAIN status register between phases; `held` is True while it waits."""
import struct


class Dev:
    def __init__(self, kind, media, ident_model='MODEL', maxblk=0xFFFE, becoming=0, attention=False, hang=False, pkt16=False, diag_fail=False, reset_lose_sig=False, reset_hang=False, sig_clobber=False, reset_status=0x00, hold_1f7=False):
        self.hold_1f7 = hold_1f7       # an old drive: each phase it has ready (packet, data block, completion) stays hidden (Alternate Status BSY) until Status (1F7h) is read
        self.kind, self.media = kind, bytearray(media) if media is not None else None
        self.bs = 2048 if kind == 'cd' else 512
        self.model = ident_model
        self.maxblk = maxblk
        self.becoming = becoming       # this many TEST UNIT READYs answer NOT READY / BECOMING READY
        self.attention = attention     # next command answers UNIT ATTENTION once (media changed)
        self.hang = hang               # PACKET never completes (BSY stays set)
        self.pkt16 = pkt16
        self.reset_lose_sig, self.reset_hang = reset_lose_sig, reset_hang   # DEVICE RESET (08h): the signature is not restored / BSY never clears
        self.reset_status = reset_status   # status an ATAPI device shows after a reset: 00h or 10h (ATAPI reference, documented not measured)
        self.sig_clobber = sig_clobber   # a host write to Sector Count / Sector Number overwrites the packet signature (documented for some devices; the ATAPI reference says it persists only until host writes)
        self.diag_fail = diag_fail     # EXECUTE DEVICE DIAGNOSTIC (90h) leaves Error = 05h instead of 01h (M12, D60 Q2)
        self.sense = (0, 0, 0)
        self.bad = set()               # M14 A16: sectors (LBA, device units) whose READ(10) ends in CHECK CONDITION, medium error (the whole command fails)


class Ide:
    def __init__(self, master=None, slave=None, busy_reads=2):
        self.dev = [master, slave]
        self.sel = 0
        self.saved = [None, (0x00, 0x01, 1, 0x14, 0xEB, 'idle', bytearray(), 0)]
        self.busy_reads = busy_reads
        self.busy = 0
        self.status, self.error = 0x00, 0x01      # ATAPI power-on/reset state: status 00h (no DRDY)
        self.feat = 0
        self.seccnt = 1
        self.bcl, self.bch = 0x14, 0xEB
        self.state = 'idle'
        self.pk = []
        self.out = bytearray()
        self.inbuf = bytearray()
        self.blk_left = 0
        self.log = []                  # (event, detail) in order
        self.bad_data = 0              # data port accesses while BSY or outside a data phase (see above); a read then gives FFFFh, a write is lost
        self.wr_pending = None
        self.hung = False
        self.held = False              # a hold_1f7 device has a phase ready and Status (1F7h) has not been read
        self._srst_on = False           # M12 (D60 Q4): software reset (3F6h bit 2, rising edge) resets EVERY device on the channel, ATAPI ones here (AtaIde adds its ATA disks)
        self.srst_count = 0
        self.srst_busy = 3              # status reads a device stays BSY for after a reset
        self.srst_ua = False            # True: an ATAPI device answers its first command after a reset with UNIT ATTENTION (as real ones do); off by default so the M8 wire sequences stay as they were
        self.srst_log = []              # (len(self.log) when it happened, 'srst') / (.., 'srst-atapi', unit): kept OUT of self.log, which tests compare as exact wire sequences

    def _srst(self):
        self.srst_count += 1
        self.srst_log.append((len(self.log), 'srst'))
        self.pk, self.hung, self.held = [], False, False
        for i, dv in enumerate(self.dev):
            if isinstance(dv, Dev):
                st = (dv.reset_status, 0x01, 1, 0x14, 0xEB, 'idle', bytearray(), self.srst_busy)
                if i == self.sel:
                    self.status, self.error, self.seccnt, self.bcl, self.bch, self.state, self.out, self.busy = st
                else:
                    self.saved[i] = st
                dv.sense = (0, 0, 0)
                dv.attention = dv.attention or self.srst_ua
                self.srst_log.append((len(self.log), 'srst-atapi', i))

    # -- helpers
    def d(self):
        return self.dev[self.sel]

    def _hold(self):                            # a new phase is ready: a hold_1f7 device waits for Status to be read
        self.held = bool(self.d() and self.d().hold_1f7)

    def _cc(self, key, asc, ascq=0):            # CHECK CONDITION
        dv = self.d()
        dv.sense = (key, asc, ascq)
        self._hold()
        self.status, self.error = 0x51, key << 4
        self.state = 'idle'
        self.seccnt = 3

    def _data(self, buf, to_host=True):
        self.out = bytearray(buf)
        self._block()

    def _block(self):
        dv = self.d()
        self._hold()
        if not self.out:
            self.status, self.state, self.seccnt = 0x50, 'idle', 3
            return
        n = min(len(self.out), dv.maxblk)
        self.blk_left = n
        self.bcl, self.bch = n & 255, n >> 8
        self.status, self.state, self.seccnt = 0x58, 'dout', 2
        self.busy = self.busy_reads

    def _done(self):
        self._hold()
        self.status, self.state, self.seccnt = 0x50, 'idle', 3

    def _exec(self):
        dv = self.d()
        p = bytes(self.pk)
        op = p[0]
        self.log.append(('pkt', op, p))
        if dv.attention and op != 0x03:
            dv.attention = False
            return self._cc(6, 0x28)
        if op == 0x03:                           # REQUEST SENSE
            k, a, q = dv.sense
            dv.sense = (0, 0, 0)
            buf = bytearray(18)
            buf[0], buf[2], buf[7], buf[12], buf[13] = 0x70, k, 10, a, q
            return self._data(buf[:min(p[4], 18)])
        if op == 0x00:                           # TEST UNIT READY
            if dv.media is None:
                return self._cc(2, 0x3A)
            if dv.becoming:
                dv.becoming -= 1
                return self._cc(2, 0x04, 1)
            return self._done()
        if op == 0x1B:                           # START STOP UNIT
            if p[4] & 2 and not p[4] & 1:
                dv.media = None
                self.log.append(('eject',))
            return self._done()
        if dv.media is None:
            return self._cc(2, 0x3A)
        if dv.becoming:
            return self._cc(2, 0x04, 1)
        if op == 0x25:                           # READ CAPACITY
            return self._data(struct.pack('>II', len(dv.media) // dv.bs - 1, dv.bs))
        if op in (0x28, 0x2A):
            lba = struct.unpack('>I', p[2:6])[0]
            n = struct.unpack('>H', p[7:9])[0]
            if (lba + n) * dv.bs > len(dv.media):
                return self._cc(5, 0x21)
            if op == 0x28:
                if dv.bad & set(range(lba, lba + n)):
                    return self._cc(3, 0x11)
                return self._data(dv.media[lba * dv.bs:(lba + n) * dv.bs])
            self.wr_pending = (lba, n)
            self.inbuf = bytearray()
            self.blk_left = min(n * dv.bs, dv.maxblk)
            self.bcl, self.bch = self.blk_left & 255, self.blk_left >> 8
            self.status, self.state, self.seccnt = 0x58, 'din', 0
            return
        return self._cc(5, 0x20)

    def _ident(self):
        dv = self.d()
        w = [0] * 256
        w[0] = (0x8000 | (5 << 8) | 0x80) if dv.kind == 'cd' else (0x8000 | 0x80)
        if dv.pkt16:
            w[0] |= 1
        name = dv.model.ljust(40)[:40].encode()
        for i in range(20):
            w[27 + i] = name[2 * i] << 8 | name[2 * i + 1]
        self._data(struct.pack('<256H', *w))

    # -- ports
    def rd(self, port, size):
        dv = self.d()
        if port in (0x1F7, 0x3F6):
            if not any(self.dev):
                return 0xFF
            if dv is None:
                return 0
            if self.hung:
                return 0x80
            if self.held:
                if port == 0x3F6:
                    return 0x80
                self.held = False           # the read of Status releases it
            if self.busy:
                self.busy -= 1
                return 0x80
            return self.status
        if dv is None:
            return 0 if any(self.dev) else 0xFF
        if port == 0x1F0:
            if self.busy or self.held:
                self.bad_data += 1
                return 0xFFFF
            if self.state != 'dout' or not self.out:
                self.bad_data += 1
                return 0
            n = 1 if self.blk_left == 1 else 2
            v = self.out[0] | (self.out[1] << 8 if n == 2 and len(self.out) > 1 else 0)
            del self.out[:n]
            self.blk_left -= 2
            if self.blk_left <= 0:
                self.log.append(('blk',))
                self._block()
            return v if size == 2 else v & 255
        if port == 0x1F1:
            return self.error
        if port == 0x1F2:
            return self.seccnt
        if port == 0x1F4:
            return self.bcl
        if port == 0x1F5:
            return self.bch
        if port == 0x1F6:
            return 0xA0 | self.sel << 4
        return 0

    def wr(self, port, val, size):
        if port == 0x1F6:
            new = val >> 4 & 1
            if new != self.sel:                    # each device has its own task-file state
                self.saved[self.sel] = (self.status, self.error, self.seccnt, self.bcl, self.bch, self.state, self.out, self.busy)
                self.sel = new
                self.status, self.error, self.seccnt, self.bcl, self.bch, self.state, self.out, self.busy = self.saved[new]
                self.held = False
            return
        if port == 0x3F6:
            if val & 4 and not self._srst_on:
                self._srst()
            self._srst_on = bool(val & 4)
            return
        dv = self.d()
        if dv is None:
            return
        if port in (0x1F2, 0x1F3) and dv.sig_clobber:
            self.bcl, self.bch = 0, 0
            return
        if port == 0x1F1:
            self.feat = val
        elif port == 0x1F4:
            self.bcl = val
        elif port == 0x1F5:
            self.bch = val
        elif port == 0x1F0:
            if self.busy or self.held or self.state not in ('pkt', 'din'):
                self.bad_data += 1
                return
            if self.state == 'pkt':
                self.pk += [val & 255, val >> 8 & 255]
                if len(self.pk) >= 12:
                    self.pk = self.pk[:12]
                    self.busy = self.busy_reads
                    if dv.hang:
                        self.hung = True
                        self.log.append(('hang', self.pk[0]))
                        return
                    self._exec()
                    self._hold()
            elif self.state == 'din':
                self.inbuf += bytes([val & 255, val >> 8 & 255])[:1 if self.blk_left == 1 else 2]
                self.blk_left -= 2
                if self.blk_left <= 0:
                    lba, n = self.wr_pending
                    need = n * dv.bs
                    if len(self.inbuf) >= need:
                        dv.media[lba * dv.bs:lba * dv.bs + need] = self.inbuf[:need]
                        self.log.append(('write', lba, n))
                        self._done()
                    else:
                        self.blk_left = min(need - len(self.inbuf), dv.maxblk)
                        self.bcl, self.bch = self.blk_left & 255, self.blk_left >> 8      # each DRQ block announces its own size
                        self.busy = self.busy_reads
                        self._hold()
        elif port == 0x1F7:
            self.busy = self.busy_reads
            if val == 0xA0:
                self.log.append(('PACKET',))
                self.pk, self.state, self.status, self.seccnt = [], 'pkt', 0x58, 1
                self._hold()
            elif val == 0xA1:
                self.log.append(('IDENTIFY PACKET',))
                self._ident()
            elif val == 0xEC:                      # ATA IDENTIFY on an ATAPI device: aborted, signature kept
                self.log.append(('ATA IDENTIFY aborted',))
                self.status, self.error, self.state = 0x51, 0x04, 'idle'
                self.bcl, self.bch = 0x14, 0xEB
            elif val == 0x90:                      # EXECUTE DEVICE DIAGNOSTIC (ATAPI devices run it too): signature, Error = diagnostic code
                self.log.append(('edd-atapi', self.sel))
                self.state, self.status, self.error = 'idle', 0x00, 0x05 if dv.diag_fail else 0x01
                self.bcl, self.bch, self.seccnt = 0x14, 0xEB, 1
                if dv.diag_fail:
                    self.status = 0x51
            elif val == 0x08:
                self.log.append(('reset', self.sel))
                dv.attention = dv.attention or self.srst_ua
                self.hung = self.held = False
                self.state, self.status, self.error = 'idle', 0x00, 0x01
                self.bcl, self.bch, self.seccnt = 0x14, 0xEB, 1
                self.out = bytearray()
                if dv.reset_lose_sig:
                    self.bcl, self.bch = 0, 0
                if dv.reset_hang:
                    self.hung = True
            else:
                self.status, self.error = 0x51, 0x04
