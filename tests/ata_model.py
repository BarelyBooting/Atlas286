# SPDX-License-Identifier: MIT
"""M12 (D43, D45): a modelled primary IDE channel that can carry ATA FIXED DISKS (master and/or slave) next to the ATAPI devices of
tests/atapi_model.py, port by port, for the Unicorn harness. Logic only: it is written from the public ATA description, it is NOT a real
drive, and it proves nothing about timing or about how a particular controller or drive behaves on iron (evidence label U).

    AtaDev(sectors, lba=True, model=..., serial=..., chs=(c, h, s))
        lba=False  : a CHS-only disk. IDENTIFY word 49 bit 9 and words 60-61 are ZERO; it answers a CHS command (drive/head bit 6 clear) and
                     ANSWERS ERR (abort) to an LBA data command. Every data command it receives is logged, so a test can assert that an
                     unsupported disk was never sent one.
    AtaIde(master, slave, ghost=False)
        a Dev of atapi_model.py (CD-ROM, Zip) or an AtaDev may sit on either unit.
        ghost=True : there is NO slave, but the channel answers for it as some bridges do: status, commands and the data port are those
                     of the master, only the task-file registers 1F2-1F5 do not latch (reads give the master's values, writes are dropped).
                     The register read-back test is what tells this from a real slave.
    SEEK (70h) and RECALIBRATE (10h) are recorded in ide.seeks as (unit, cmd, address as the drive reads it, drive/head with DEV); after BSY the status reads
    with DSC (bit 4) clear for seek_us of ide.clock() (inf: DSC never comes). seek_err: the Error register the command ends with (04h = aborted, a drive
    without it); seek_hang: BSY never ends (until a reset). d.acked: the STATUS register (1F7h, not 3F6h) was read after the drive had finished.
    ide.cmd_log: every byte written to 1F7h, whatever sits there.
    ide.log  : ('ata-cmd', unit, cmd, lba, count)  for every command written to an ATA disk (cmd 20h/30h/40h = data commands, ECh = IDENTIFY)
               ('ata-chs-only-lba', unit, cmd)     an LBA data command arrived at a CHS-only disk (it answers ERR)
    ide.data_cmds: (unit, cmd, lba, count) of every 20h/30h/40h that reached an ATA disk
    ide.polls: number of status reads (a bound on how much the BIOS polled).
    AtaIde(..., float_value=v)   M14 G1: NO device drives the bus: every read of 1F1h-1F7h and 3F6h returns v (float_regs may give one port another
               value). Writes change nothing on a channel with no device; a software reset is still COUNTED (srst_count), since that is the BIOS's act.
               float_end (model time, microseconds of ide.clock()) ends the float: from then on the devices behind it answer as usual (a device that
               reads like a float while it starts up). The writes reach those devices throughout; only reads are covered."""
import struct
from atapi_model import Ide, Dev


class AtaDev:
    kind = 'ata'

    def __init__(self, sectors=2048, lba=True, model='ATA DISK MODEL', serial='SER0001', chs=None, content=None, ident_fail=False,
                 stuck_busy=False, not_ready=False, diag_fail=False, reset_busy=3, word0=0x0040, w49=None, ident_silent=False, reset_float=0,
                 bad=(), unc_drq=False, ident=None, power_hs=None, refuse91=False, strict6=False, strict_drq=False, sparse=False, power_dh=0xE0,
                 mult=0, refuse_mult=False, wcache=False, refuse_wc=None, w83=0x4000):
        self.mult_max, self.refuse_mult = mult, refuse_mult    # 0.96: IDENTIFY word 47 (0 = no block mode); C6h is aborted
        self.wcache, self.refuse_wc, self.w83 = wcache, refuse_wc, w83      # 0.96: IDENTIFY words 82 bit 5 (there is a write cache) and 83; SET FEATURES (EFh) is refused:
        self.wc, self.feat = wcache, 0       # None no, 'abrt', 'hang' (BSY until a channel reset). wc = the cache as it is: a reset turns it on again
        self.mult = 0                        # the block size in effect (SET MULTIPLE MODE; a reset and 90h clear it). A test may change it behind the BIOS's back
        self.sectors = sectors
        self.ident = ident                   # M14 A15: a raw 512-byte IDENTIFY (a blanked fixture of a real drive) answered instead of the built one
        self.power_hs = power_hs             # (heads, sectors) the drive translates CHS with after a reset or power-up, until 91h sets another (default: words 3/6)
        self.refuse91 = refuse91             # INITIALIZE DEVICE PARAMETERS (91h) is aborted (ERR, ABRT)
        self.strict6 = strict6               # a CHS-only drive that must never see drive/head bit 6: a select with it is counted (bit6), a command under it aborts
        self.strict_drq = strict_drq         # a command written while a data block is still offered is ignored and logged (cmd-while-drq)
        self.power_dh = power_dh             # drive/head register after a reset (a real CHS drive's power-up task file read DH 00h)
        self.bit6 = 0
        self.seek_us, self.seek_err, self.seek_hang = 0, None, False
        self.dsc_at, self.acked = 0.0, False
        self.bad = set(bad)                  # M14 A16/A15: sectors (LBA) whose read answers UNC (ERR, Error 40h)
        self.unc_drq = unc_drq               # ... and still offers the data block (status 59h, DRQ set), as a real CHS drive was recorded doing
        self.lba = lba
        self.model, self.serial = model, serial
        if chs is None:
            spt, hds = 63, 16
            chs = (max(1, min(16383, sectors // (spt * hds))), hds, spt)
        self.chs = chs
        self.media = SparseMedia(sectors, self.pat) if sparse else bytearray(content) if content is not None else bytearray(
            b''.join(self.pat(s) for s in range(min(sectors, 4096))) + bytes(max(0, sectors - 4096) * 512))
        self.ident_fail = ident_fail
        self.stuck_busy, self.not_ready, self.diag_fail = stuck_busy, not_ready, diag_fail
        self.word0, self.w49 = word0, w49     # IDENTIFY word 0 (default 0040h; a measured CF reads 044Ah) and word 49 (default 0200h = LBA, or 0 for a CHS-only disk)
        self.ident_silent = ident_silent       # ECh is accepted but never raises DRQ (a device that answers nothing)
        self.reset_float = reset_float       # channel reads after a software reset for which the unit still reads FFh (an interface that is not driven yet: the transient a too-early status read would call 'absent')
        self.float_until = 0
        self.busy_until = 0                  # global poll count (AtaIde.polls) until which the unit is BSY after a software reset: the units reset CONCURRENTLY
        self.reset_busy = reset_busy         # status reads the unit stays BSY for after a software reset (a slow-starting unit: large)
        self.reset()

    @staticmethod
    def pat(s, n=512):
        return bytes((s * 13 + i * 5 + (s >> 8) + 1) & 255 for i in range(n))

    def reset(self):
        self.regs = {1: 0, 2: 1, 3: 1, 4: 0, 5: 0}      # error, seccnt, lba0, lba1, lba2
        self.head = self.power_dh
        self.cur = self.power_hs or (self.chs[1], self.chs[2])
        self.status = 0x10 if self.not_ready else 0x50
        self.out = bytearray()
        self.inbuf = bytearray()
        self.state = 'idle'
        self.pend = None
        self.busy = 0
        self.mult, self.blk, self.left = 0, 1, 0
        self.wc, self.feat = self.wcache, 0

    def identify(self):
        if self.ident is not None:
            return bytes(self.ident)
        w = [0] * 256
        w[0] = self.word0
        w[1], w[3], w[6] = self.chs
        w[47] = 0x8000 | self.mult_max if self.mult_max else 0
        if self.wcache or self.w83 != 0x4000:
            w[82], w[83] = 0x20, self.w83
        ser = self.serial.ljust(20)[:20].encode()
        for i in range(10):
            w[10 + i] = ser[2 * i] << 8 | ser[2 * i + 1]
        name = self.model.ljust(40)[:40].encode()
        for i in range(20):
            w[27 + i] = name[2 * i] << 8 | name[2 * i + 1]
        if self.lba:
            w[49] = 0x0200 if self.w49 is None else self.w49
            w[60], w[61] = self.sectors & 0xFFFF, self.sectors >> 16
        elif self.w49 is not None:
            w[49] = self.w49                 # M14 A15 R9: the LBA bit without a sector count (words 60-61 stay 0)
        return struct.pack('<256H', *w)


class SparseMedia:
    """M14 A15: a medium of `n` sectors whose content is generated (sector s = pat(s) with its first four bytes the LBA) and only written
    sectors are kept, so a real drive's capacity (hundreds of MB) costs nothing. Supports len() and the 512-aligned slices the model uses."""
    def __init__(self, n, pat):
        self.n, self.pat, self.w = n, pat, {}

    def sec(self, s):
        return self.w.get(s) or (s.to_bytes(4, 'little') + self.pat(s)[4:])

    def __len__(self):
        return self.n * 512

    def __getitem__(self, sl):
        return bytearray(b''.join(self.sec(s) for s in range(sl.start // 512, sl.stop // 512)))

    def __setitem__(self, sl, data):
        for i in range(len(data) // 512):
            self.w[sl.start // 512 + i] = bytes(data[i * 512:(i + 1) * 512])


class AtaIde(Ide):
    def __init__(self, master=None, slave=None, busy_reads=2, ghost=False, float_value=None, float_regs=None, float_end=None):
        super().__init__(master, slave, busy_reads)
        self.ghost = ghost
        self.float_value, self.float_regs, self.float_end = float_value, dict(float_regs or {}), float_end
        self.clock = lambda: 0.0                 # model time in microseconds; a test with a clock replaces it
        self.polls = 0
        self.busy_cmds = []                 # (unit, cmd) of every command written while that unit was still BSY (M12, D60 F12)
        self.data_cmds = []
        self.seeks, self.cmd_log = [], []
        self.wire = []                      # (unit, cmd, drive/head register as written incl. the DEV bit) of every data command
        self.atapi_ec = None                # None; 'sig' = an ATAPI device that ANSWERS ECh with ATA-looking IDENTIFY data (word 0 bit 15 clear, LBA);
                                            # 'w0' = the same with word 0 bit 15 set. In both the 14h/EBh signature stays.
        self.diag_log = []
        self.tf = []                        # M14 A15: (unit, cmd, 1F2, 1F3, 1F4, 1F5, 1F6) of every data command
        self.sel_log = []                   # M14 A15: every value written to 1F6h, in order

    def _ata(self):
        """the AtaDev the port access goes to (the ghost slave is the master), or None"""
        d = self.dev[self.sel]
        if d is None and self.ghost and self.sel == 1 and isinstance(self.dev[0], AtaDev):
            return self.dev[0]
        return d if isinstance(d, AtaDev) else None

    def _lba(self, d):
        r = d.regs
        if d.head & 0x40:
            return ((d.head & 15) << 24) | (r[5] << 16) | (r[4] << 8) | r[3]
        c = r[4] | r[5] << 8
        h, s = d.cur                         # M14 A15: the translation in effect (power-up default, or what the last 91h set), not the IDENTIFY words
        if (d.head & 15) >= h or not 1 <= r[3] <= s:
            return -1                        # an address the current translation does not have: ID not found
        return ((c * h + (d.head & 15)) * s) + (r[3] - 1)

    def _more(self, d):
        if d.pend and d.pend[1] > 0:
            lba, n = d.pend
            if lba in d.bad:
                self.log.append(('ata-unc', 0 if d is self.dev[0] else 1, lba))
                d.regs[1], d.pend = 0x40, None
                if d.unc_drq:
                    d.out, d.status, d.state, d.busy = bytearray(512), 0x59, 'dout', self.busy_reads
                else:
                    d.status, d.state = 0x51, 'idle'
                return
            d.out =bytearray(d.media[lba * 512:(lba + 1) * 512]) if (lba + 1) * 512 <= len(d.media) else bytearray(512)
            d.pend = (lba + 1, n - 1)
            if d.left <= 0:                                         # a new DRQ block: BSY first. Inside a block the next sector is there at once
                d.left, d.busy = d.blk, self.busy_reads
                self.log.append(('ata-drq', 0 if d is self.dev[0] else 1, lba, min(d.blk, n)))
            d.left -= 1
            d.status, d.state = 0x58, 'dout'
        else:
            d.pend, d.state, d.status = None, 'idle', 0x50

    def _cmd(self, d, cmd):
        unit = 0 if d is self.dev[0] else 1
        if d.busy > 0 or d.stuck_busy or self.polls <= d.busy_until:
            self.busy_cmds.append((unit, cmd))
        if d.strict_drq and d.state == 'dout' and d.out:
            self.log.append(('cmd-while-drq', unit, cmd))           # M14 A15 L4: the drive still offers a block; the new command is not taken
            return
        if d.strict6 and d.head & 0x40:
            self.log.append(('bit6-cmd', unit, cmd))                # M14 A15 R4: a CHS-only drive refuses anything under bit 6
            d.regs[1], d.status, d.state = 0x04, 0x51, 'idle'
            return
        if cmd == 0x91:                                             # M14 A15: INITIALIZE DEVICE PARAMETERS: heads - 1 in DH bits 3-0, sectors in the count register
            hs = ((d.head & 15) + 1, d.regs[2])
            self.log.append(('ata-cmd', unit, 0x91, hs[0], hs[1]))
            d.busy = self.busy_reads
            if d.refuse91 or hs[1] == 0:
                d.regs[1], d.status, d.state = 0x04, 0x51, 'idle'
            else:
                d.cur, d.regs[1], d.status, d.state = hs, 0, 0x50, 'idle'
            return
        d.regs[1] = 0
        d.dsc_at, d.acked = 0.0, False
        n = d.regs[2] or 256
        d.busy = self.busy_reads
        if cmd == 0x90:                                         # EXECUTE DEVICE DIAGNOSTIC: both devices run it
            self.log.append(('ata-cmd', unit, cmd, 0, 0))
            for dd in self.dev:
                if isinstance(dd, AtaDev):
                    dd.regs.update({2: 1, 3: 1, 4: 0, 5: 0})
                    dd.mult = 0
            peer = self.dev[1 - unit]
            code = 0x05 if d.diag_fail else 0x01
            if unit == 0 and isinstance(peer, AtaDev) and peer.diag_fail:
                code |= 0x80
            d.regs[1], d.status, d.state = code, 0x50, 'idle'
            self.diag_log.append((unit, code))
            return
        if cmd == 0xEC:
            self.log.append(('ata-cmd', unit, cmd, 0, 0))
            if d.ident_silent:
                d.status, d.state = 0x50, 'idle'
                return
            if d.ident_fail:
                d.status, d.regs[1], d.state = 0x51, 0x04, 'idle'
                return
            d.out, d.state, d.status = bytearray(d.identify()), 'dout', 0x58
            d.pend = None
        elif cmd in (0x70, 0x10):
            self.log.append(('ata-cmd', unit, cmd, 0, 0))
            self.seeks.append((unit, cmd, self._lba(d) if cmd == 0x70 else None, d.head | (0x10 if unit else 0)))
            d.pend, d.state = None, 'idle'
            if d.seek_hang:
                d.stuck_busy = d.hang_till_srst = True
            elif d.seek_err is not None:
                d.status, d.regs[1] = 0x51, d.seek_err
            else:
                d.status, d.dsc_at = 0x50, self.clock() + d.seek_us
        elif cmd == 0xEF and d.wcache:                          # 0.96: SET FEATURES; 82h turns the write cache off
            self.log.append(('ata-cmd', unit, cmd, 0, d.feat))
            if d.refuse_wc == 'hang':
                d.stuck_busy = d.hang_till_srst = True
            elif d.refuse_wc or d.feat != 0x82:
                d.status, d.regs[1], d.state = 0x51, 0x04, 'idle'
            else:
                d.wc, d.status, d.state = False, 0x50, 'idle'
        elif cmd == 0xC6 and d.mult_max:                        # SET MULTIPLE MODE
            self.log.append(('ata-cmd', unit, cmd, 0, d.regs[2]))
            if d.refuse_mult or d.regs[2] not in (1, 2, 4, 8, 16) or d.regs[2] > d.mult_max:
                d.mult, d.status, d.regs[1], d.state = 0, 0x51, 0x04, 'idle'
            else:
                d.mult, d.status, d.state = d.regs[2], 0x50, 'idle'
        elif cmd in (0x20, 0x30, 0x40) or cmd in (0xC4, 0xC5) and d.mult:
            d.blk, d.left = (d.mult if cmd >= 0xC4 else 1), 0
            lbamode = bool(d.head & 0x40)
            lba = self._lba(d)
            self.log.append(('ata-cmd', unit, cmd, lba, n))
            self.tf.append((unit, cmd, d.regs[2], d.regs[3], d.regs[4], d.regs[5], d.head | (0x10 if unit else 0)))   # M14 A15: 1F2-1F6 as the command found them
            self.data_cmds.append((unit, cmd, lba, n))
            self.wire.append((unit, cmd, d.head | (0x10 if unit else 0)))
            if lbamode and not d.lba:
                self.log.append(('ata-chs-only-lba', unit, cmd))
                d.status, d.regs[1], d.state = 0x51, 0x04, 'idle'
                return
            if lba + n > d.sectors or lba < 0:
                d.status, d.regs[1], d.state = 0x51, 0x10, 'idle'
                return
            if cmd in (0x20, 0xC4):
                d.pend = (lba, n)
                self._more(d)
            elif cmd in (0x30, 0xC5):
                d.left = d.blk
                d.pend, d.inbuf = (lba, n), bytearray()
                d.status, d.state = 0x58, 'din'
            else:
                d.state, d.status = 'idle', 0x50
        else:
            self.log.append(('ata-cmd', unit, cmd, 0, 0))
            d.status, d.regs[1], d.state = 0x51, 0x04, 'idle'

    # ---- ports
    def floating(self):
        return self.float_value is not None and (self.float_end is None or self.clock() < self.float_end)

    def rd(self, port, size):
        if (0x1F1 <= port <= 0x1F7 or port == 0x3F6) and self.floating():
            if port in (0x1F7, 0x3F6):
                self.polls += 1
            return self.float_regs.get(port, self.float_value)
        d = self._ata()
        if d is None:
            v = super().rd(port, size)
            if port in (0x1F7, 0x3F6):
                self.polls += 1
                if self.atapi_ec and v == 0 and isinstance(self.dev[self.sel], Dev):
                    return 0x50                 # a packet device that idles with DRDY set (so the ATA presence test does not rule it out)
            return v
        if port in (0x1F7, 0x3F6):
            self.polls += 1
            if self.polls <= d.float_until:
                return 0xFF
            if d.stuck_busy or self.polls <= d.busy_until:
                return 0x80
            if d.busy:
                d.busy -= 1
                return 0x80
            done = not (d.status == 0x50 and self.clock() < d.dsc_at)
            if done and port == 0x1F7:
                d.acked = True
            return d.status if done else 0x40
        if port == 0x1F0:
            if d.busy and d.blk > 1:
                self.log.append(('data-while-busy', 0 if d is self.dev[0] else 1))     # read past a block's end without waiting for DRQ
                return 0xDEAD
            if d.state != 'dout' or not d.out:
                return 0
            v = d.out[0] | (d.out[1] << 8)
            del d.out[:2]
            if not d.out:
                self._more(d)
            return v if size == 2 else v & 255
        if port == 0x1F6:
            return d.head | (0x10 if self.sel else 0)
        if 0x1F1 <= port <= 0x1F5:
            return d.regs[port - 0x1F0]
        return 0

    def _srst(self):
        super()._srst()                     # the ATAPI devices (and the count)
        for dd in self.dev:
            if isinstance(dd, AtaDev):
                if getattr(dd, 'hang_till_srst', False):
                    dd.stuck_busy = dd.hang_till_srst = False     # M14 A15: a unit hung in BSY that a channel reset brings back
                dd.reset()
                dd.busy_until = self.polls + dd.reset_busy
                dd.float_until = self.polls + dd.reset_float

    def wr(self, port, val, size):
        if port == 0x3F6:
            return super().wr(port, val, size)
        if port == 0x1F7:
            self.cmd_log.append(val & 255)
        if port == 0x1F7 and val == 0xEC and self.atapi_ec and isinstance(self.dev[self.sel], Dev):
            import struct as _s
            w = [0] * 256
            w[0] = 0x8040 if self.atapi_ec == 'w0' else 0x0040
            w[49], w[60], w[61] = 0x0200, 8192, 0
            self.busy = self.busy_reads
            return self._data(_s.pack('<256H', *w))
        if port == 0x1F6:
            self.sel_log.append(val & 255)
            super().wr(port, val, size)             # selection: the ATAPI devices keep their own state
            d = self._ata()
            if d is not None:
                d.head = val & 0xEF
                if val & 0x40 and not d.lba:
                    d.bit6 += 1                     # M14 A15 R4: a select with bit 6 reached a drive without LBA
            return
        d = self._ata()
        if d is None:
            return super().wr(port, val, size)
        ghost = self.dev[self.sel] is None
        if port == 0x1F1 and not ghost:
            d.feat = val & 255
        if port == 0x3F6 or port == 0x1F1:
            return
        if 0x1F2 <= port <= 0x1F5:
            if not ghost and self.polls > d.busy_until:      # a unit that is BSY ignores task-file writes
                d.regs[port - 0x1F0] = val & 255
            return
        if port == 0x1F7:
            self._cmd(d, val & 255)
            return
        if port == 0x1F0 and d.state == 'din' and d.busy and d.blk > 1:
            self.log.append(('data-while-busy', 0 if d is self.dev[0] else 1))
            return
        if port == 0x1F0 and d.state == 'din':
            d.inbuf += bytes([val & 255, val >> 8 & 255])
            if len(d.inbuf) >= 512:
                lba, n = d.pend
                if (lba + 1) * 512 <= len(d.media):
                    d.media[lba * 512:(lba + 1) * 512] = d.inbuf[:512]
                self.log.append(('ata-write', 0 if d is self.dev[0] else 1, lba))
                d.inbuf = bytearray()
                d.pend = (lba + 1, n - 1)
                d.left -= 1
                if d.left <= 0 or n - 1 <= 0:
                    d.left, d.busy = d.blk, self.busy_reads
                if n - 1 <= 0:
                    d.pend, d.state, d.status = None, 'idle', 0x50
