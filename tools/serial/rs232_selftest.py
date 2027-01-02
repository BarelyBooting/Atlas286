# SPDX-License-Identifier: MIT
"""Self-test for tools/serial/rs232-suite.py (called by `rs232-suite.py --selftest`; not a separate command).

Three kinds of evidence, each printed with its verdict:
  A. the parsers against the RECORDED real captures under results\\pb686-iron-*\\ (derived by glob; an empty population is could-not-run, never a pass),
  B. the whole runner against FakeAtlas, a Python class that speaks the monitor protocol exactly as src/core/serial.asm prints it (virtual clock, 9600-baud pacing,
     the ATLAS! rolling matcher, line editing, echo, prompt, every command's reply format),
  C. RED cases: deliberately corrupted captures and a deliberately broken fake machine, each of which must make the suite FAIL (exit 1) or REFUSE/COULD-NOT-RUN (exit 2) --
     and the unbroken twin of each must pass the same check, so the guard is driven in both directions.
Exit 0 only if every case behaved as expected.
"""
import re, struct, glob, pathlib, tempfile, collections, datetime

B64 = 10.0 / 9600.0


def h2(v): return '%02X' % (v & 0xFF)
def h4(v): return '%04X' % (v & 0xFFFF)


class FakeAtlas:
    """Speaks the Atlas ROM monitor. `flags` selects a defect (see DEFECTS) or none."""
    paced = True
    name = 'fake-atlas'

    def __init__(self, clk, mod, flags=(), boot_delay=2.0, stamp=('0.91', 'fake000')):
        self.clk, self.mod, self.flags = clk, mod, set(flags)
        self.PRIV = mod.PRIV
        self.mem = bytearray(0x110000)
        self.a20 = False; self.kbc_cmd = None
        self.out = collections.deque(); self.last = 0.0
        self.fifo = []; self.fifo_done = False
        self.state = 'post'      # post -> window -> monitor | booted
        self.line = bytearray(); self.mb_bad = False
        self.t_boot = clk.now() + boot_delay
        self.ticks_per_s = 10.0 if 'tick_slow' in self.flags else 18.2065
        self.match = 0
        self.ver = stamp[0] if ' ' in stamp[1] else 'v%s%s' % (stamp[0], ' test ' + stamp[1] if stamp[1] else '')      # the monitor banner carries the same VERSION field as the POST banner (serial.asm s_mbanner)
        self._build_machine()
        self._schedule_post(stamp)

    # ---- machine image
    def _build_machine(self):
        m = self.mem; P = self.PRIV
        def w16(a, v): m[a] = v & 255; m[a + 1] = (v >> 8) & 255
        for i in range(256):
            w16(4 * i, 0xFF53); w16(4 * i + 2, 0xF000)
        for i, off in ((0x08, 0xFEA5), (0x09, 0xE987), (0x13, 0xEC59), (0x14, 0xE739), (0x16, 0xE82E), (0x19, 0xE6F2), (0x1A, 0xFE6E), (0x11, 0xF84D), (0x12, 0xF841), (0x15, 0xF859), (0x17, 0xEFD2)):
            w16(4 * i, off)
        for i in (0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x18, 0x1B, 0x1C, 0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x77):
            w16(4 * i, 0xFF53)
        w16(4 * 0x10, 0x1234); w16(4 * 0x10 + 2, 0xC000)        # a video option ROM owns INT 10h
        w16(4 * 0x41, 0x40); w16(4 * 0x41 + 2, P['PRIV_SEG'])
        for i, (o, sg) in zip(range(0xE7, 0xEC), ((0xE6A5, 0x29E1), (0x29E1, 0x29E1), (0x0001, 0x0342), (0x29BA, 0x0007), (0x1F50, 0x1F4C))): w16(4 * i, o); w16(4 * i + 2, sg)    # stack residue below ECh, as seen on 86Box (M11): unowned storage, characterisation (D51)
        w16(4 * 0x42, 0xF065); w16(4 * 0x42 + 2, 0xF000)      # M12: what a VGA BIOS leaves: the old INT 10h relocated to 42h, its font pointer at 43h, its internal INT 6Dh
        w16(4 * 0x43, 0x5000); w16(4 * 0x43 + 2, 0xC000)
        w16(4 * 0x6D, 0x0100); w16(4 * 0x6D + 2, 0xC000)
        if 'residue_all' in self.flags:                       # M12 (D51): stack-shaped bytes in ALL of the unowned C0h-FFh (the IBM AT's POST stack area): not judged, must still pass
            for i in range(0xC0, 0x100): w16(4 * i, 0x1000 + i); w16(4 * i + 2, 0x0030 + i)
        if 'ivt_null' in self.flags: w16(4 * 0x08, 0); w16(4 * 0x08 + 2, 0)
        if 'ivt_user' in self.flags: w16(4 * 0x60, 0x1234); w16(4 * 0x60 + 2, 0x0800)      # M12: an OWNED slot (60h) that is not the default handler: a RAM value
        if 'ivt_stray' in self.flags: w16(4 * 0x4A, 0x1234)                                # M12: an owned slot (4Ah) holding an F000 value that is not the default (stack-shaped: a return address)
        b = 0x400
        w16(b + 0, 0x3F8); w16(b + 2, 0x2F8); w16(b + 8, 0x378)
        w16(b + 0x10, 0x4443); w16(b + 0x13, 639)
        w16(b + 0x1A, 0x1E); w16(b + 0x1C, 0x1E); w16(b + 0x80, 0x1E); w16(b + 0x82, 0x3E)
        m[b + 0x49] = 3; w16(b + 0x4A, 80); w16(b + 0x63, 0x3D4); m[b + 0x75] = 1
        for i in range(4): m[b + 0x7C + i] = 1
        if 'b0_write' in self.flags: m[b + 0xB0] = 0x5A
        if 'ebda' in self.flags: w16(b + 0x0E, 0xC000)
        if 'fpu_mismatch' in self.flags: m[b + 0x10] &= ~2
        pb = P['PRIV_SEG'] * 16
        m[pb:pb + 4] = b'ATLP'
        m[pb + 4:pb + 8] = bytes(x ^ 0xFF for x in b'ATLP')
        if 'priv_sig' in self.flags: m[pb + 1] = 0
        m[pb + P.get('SPD_CUR', 0x144)] = 0x80        # M15: the runtime zone 140-1FF is in use on the chain tip (SPD_CUR valid bit): Q02 must not call it reserved
        if 'priv_resv' in self.flags: m[pb + 0x3F0] = 0x5A
        m[pb + P['SER_MIR']] = 1; m[pb + P['FPU_FLG']] = 1; m[pb + P['HD_PRES']] = 1; m[pb + P['SYSF_REC']] = 1; m[pb + P['A20_RES']] = 0
        rom = 0xF0000
        m[rom:rom + 0x10000] = b'\xff' * 0x10000
        for a in self.mod.ENTRY_STUBS:
            m[rom + a:rom + a + 3] = b'\xcf\xcf\xff' if a in self.mod.R03_IRET else b'\xe9\x10\x00'      # M15 L0: the IRET addresses (FF53, FF54) hold CFh
        if 'stub_ff' in self.flags: m[rom + 0xF065:rom + 0xF068] = b'\xff\xff\xff'
        if 'stub_other' in self.flags: m[rom + 0xE739:rom + 0xE73C] = b'\x03\x30\xff'     # M15 tooling: the burned M14 bytes at E739 (another routine's code; the old R03 accepted this)
        if 'stub_self' in self.flags: m[rom + 0xEC59:rom + 0xEC5C] = b'\xe9\xff\xff'      # M15 tooling: E9 whose target is inside the stub itself
        # M17 B2-04 (D143 T-08): INT 05h is the Print Screen service when F000:FF54 is its E9 entry; the vector is DERIVED from those bytes (the fixture held the M16 default before)
        k5, want5, _ = self.mod.v05_int05_expect(bytes(m[rom + 0xFF54:rom + 0xFF57]))
        if k5 == 'handler' and 'prtsc_default' not in self.flags: w16(4 * 0x05, want5[1]); w16(4 * 0x05 + 2, want5[0])
        if 'prtsc_wrong' in self.flags: w16(4 * 0x05, 0x4111 if k5 != 'handler' or want5[1] != 0x4111 else 0x4112); w16(4 * 0x05 + 2, 0xF000)   # an F000 address that is not the handler
        m[rom + 0xFFF0:rom + 0xFFF5] = bytes([0xEA, 0x5B, 0xE0, 0x00, 0xF0])
        m[rom + 0xFFF5:rom + 0xFFFD] = b'10/08/26'; m[rom + 0xFFFE] = 0xFC
        cm = bytearray(128)
        cm[0x0A], cm[0x0B], cm[0x0D] = 0x26, 0x02, 0x80
        cm[0x10], cm[0x14] = 0x42, 0x41
        cm[0x15], cm[0x16] = 640 & 255, 640 >> 8
        ext = 2048
        cm[0x17], cm[0x18] = ext & 255, ext >> 8
        cm[0x30], cm[0x31] = (ext & 255, ext >> 8) if 'ext_mismatch' not in self.flags else (0, 4)
        cm[0x32] = 0x20
        cm[0x38], cm[0x3A], cm[0x3B] = 0xA2, 1, 1
        s = sum(cm[0x10:0x2E]) & 0xFFFF; cm[0x2E], cm[0x2F] = s >> 8, s & 255
        s = sum(cm[0x38:0x3E]) & 0xFFFF; cm[0x3E], cm[0x3F] = s >> 8, s & 255
        if 'cmos_sum' in self.flags: cm[0x20] ^= 0x10
        self.cmos = cm
        self.ports = {0x64: 0x1C, 0x21: 0xB8, 0xA1: 0xFF, 0x61: 0x0C, 0x3FB: 3, 0x3FC: 3, 0x3F9: 0, 0x3FD: 0x60}

    def _bcd(self, v): return ((v // 10) << 4) | (v % 10)

    def _cmos_now(self):
        cm = bytearray(self.cmos)
        t = self.clk.wall() if self.clk.wall().year >= 2026 else datetime.datetime(2026, 10, 8, 12, 0, 0)
        cm[0], cm[2], cm[4] = self._bcd(t.second), self._bcd(t.minute), self._bcd(t.hour)
        cm[6], cm[7], cm[8], cm[9] = self._bcd(t.isoweekday() % 7 + 1), self._bcd(t.day), self._bcd(t.month), self._bcd(t.year % 100)
        cm[0x40:0x80] = cm[0:0x40]
        return cm

    # ---- memory / ports
    def rd(self, seg, off):
        lin = ((seg << 4) + (off & 0xFFFF))
        if not self.a20: lin &= 0xFFFFF
        if 0x46C <= lin < 0x470:
            t = int(max(0.0, self.clk.now() - self.t_boot) * self.ticks_per_s) & 0xFFFFFFFF
            return (t >> (8 * (lin - 0x46C))) & 255
        return self.mem[lin] if lin < len(self.mem) else 0xFF

    def wr(self, seg, off, v):
        lin = ((seg << 4) + (off & 0xFFFF))
        if not self.a20: lin &= 0xFFFFF
        if 0xF0000 <= lin < 0x100000: return           # ROM
        if lin < len(self.mem): self.mem[lin] = v & 255

    def port_in(self, p):
        if p == 0x64 and 'stuck_ibf' in self.flags: return 0x1E
        return self.ports.get(p, 0xFF)

    def port_out(self, p, v):
        if p == 0x64: self.kbc_cmd = v
        elif p == 0x60 and self.kbc_cmd == 0xD1:
            self.a20 = bool(v & 2); self.kbc_cmd = None
        else: self.ports[p] = v

    # ---- output side (the UART shift register: 10 bits per byte at 9600)
    def queue(self, data, not_before=None):
        if isinstance(data, str): data = data.encode('latin1')
        t = max(self.last, self.clk.now() if not_before is None else not_before)
        for b in data:
            t += B64
            self.out.append((t, b))
        self.last = t
        return t

    def _schedule_post(self, stamp):
        if 'silent' in self.flags: self.t_post_end = self.t_boot; self.t_win0 = self.t_boot + 1e9; return
        self.last = self.t_boot
        ver, build = stamp
        ban = 'Atlas 286 (universal) %s (%s)' % (ver, build) if ' ' in build else 'Atlas 286 BIOS v%s%s' % (ver, '-test (%s)' % build if build else '')      # before 0.91 / since (the brackets: 0.95)
        lines = [(' ' if 'lead_space' in self.flags else '') + ban, 'Base memory: 639 KB', 'Chipset: none (discrete board)',
                 'Memory test (Quick): 0 KB\rMemory test (Quick): 64 KB\rMemory test (Quick): 2687 KB OK', 'Fixed disk 0: 488 MB', 'CMOS checksum OK', 'Extended memory (sized): 2048 KB', 'Extended memory initialised: 2048 KB',
                 'A20 gate: 8042 ok, 16 cycles verified, closed', '8042 system flag: held', '[DEL] Enter Setup      [F10] Boot Menu']
        lines = [l.strip() if l.startswith(' ') and 'lead_space' not in self.flags else l for l in lines]
        if 'post_garbage' in self.flags: lines[1] = 'Base me\x9fory: 639 KB'
        if 'post_error' in self.flags: lines.insert(8, 'A20 gate: WILL NOT OPEN through the 8042')
        if 'old_post' in self.flags:
            lines = [l for l in lines if 'initialised' not in l]
        for l in lines: self.queue(l + '\r\n', self.t_boot + (0.0 if l is lines[0] else 0.0))
        self.t_post_end = self.last
        self.t_win0 = self.t_post_end + 0.2
        self.t_win1 = self.t_win0 + (0.3 if 'quick' in self.flags else 1.0)

    # ---- time driven transitions
    def _service(self):
        now = self.clk.now()
        if self.state == 'post' and now >= self.t_win0:
            self.state = 'window'
            if 'mon_off' not in self.flags:
                for c in self.fifo: self._window_byte(c, self.t_win0)
            self.fifo = []
        if self.state == 'window' and now > self.t_win1:
            self.state = 'booted'
            self.queue('No bootable disk. Insert a boot disk and press Ctrl-Alt-Del.\r\n', self.t_win1 + 0.1)

    def _window_byte(self, c, t):
        hs = self.mod.HS
        if self.state != 'window': return
        if c == hs[self.match]:
            self.match += 1
            if self.match == len(hs): self._enter_monitor(t)
        else:
            self.match = 1 if c == hs[0] else 0

    def _enter_monitor(self, t):
        self.state = 'monitor'
        self.line = bytearray()
        self.queue('Serial monitor: handshake received on COM1\r\n', t)
        self.queue('\r\nAtlas monitor %s (help for commands)\r\n' % self.ver)
        self.queue('> ')

    # ---- endpoint API
    def write(self, data):
        self._service()
        now = self.clk.now()
        for c in data:
            if self.state == 'post':
                if len(self.fifo) < 16: self.fifo.append(c)
            elif self.state == 'window':
                if 'mon_off' not in self.flags: self._window_byte(c, now)
            elif self.state == 'monitor':
                self._mon_byte(c)
        self._service()

    def read(self, timeout):
        self._service()
        now = self.clk.now()
        end = now + timeout
        if self.out and self.out[0][0] <= now:
            pass
        elif self.out and self.out[0][0] <= end:
            self.clk.t = self.out[0][0]
        else:
            nxt = None
            for ev in (self.t_win0 if self.state == 'post' else None, self.t_win1 if self.state == 'window' else None):
                if ev is not None and now < ev <= end: nxt = ev if nxt is None else min(nxt, ev)
            self.clk.t = nxt if nxt is not None else end
            self._service()
            if not (self.out and self.out[0][0] <= self.clk.now()): return b''
        got = bytearray()
        while self.out and self.out[0][0] <= self.clk.now():
            got.append(self.out.popleft()[1])
        return bytes(got)

    def close(self): pass

    # ---- the monitor itself (src/core/serial.asm)
    def _mon_byte(self, c):
        if c == 0x0A: return
        if c == 0x0D:
            self.queue('\r\n')
            line = self.line.decode('latin1'); self.line = bytearray()
            self._command(line)
            return
        if c in (8, 0x7F):
            if self.line:
                self.line.pop(); self.queue(b'\x08 \x08')
            return
        if c < 0x20: return
        if len(self.line) >= 60: return
        self.line.append(c); self.queue(bytes([c]))

    def _command(self, line):
        # strip a leading run of handshake characters up to the last '!'
        i, bang = 0, 0
        while i < len(line) and line[i] in 'ATLS!':
            i += 1
            if line[i - 1] == '!': bang = i
        if bang: line = line[bang:]
        toks = line.split(' ')
        toks = [t for t in toks if t][:6]
        toks = [t.lower() for t in toks]
        if not toks:
            self.queue('> '); return
        cmd = toks[0]
        out = self._exec(cmd, toks)
        if out is None:                       # boot
            self.queue('booting\r\n'); self.state = 'booted'
            self.queue('No bootable disk. Insert a boot disk and press Ctrl-Alt-Del.\r\n'); return
        self.queue(out + '> ')

    def _addr(self, tok):
        m = re.match(r'^([0-9a-f]+)(?::([0-9a-f]+))?', tok)
        if not m: return None
        if m.group(2) is None: return 0, int(m.group(1), 16) & 0xFFFF
        return int(m.group(1), 16) & 0xFFFF, int(m.group(2), 16) & 0xFFFF

    def _hex(self, tok):
        m = re.match(r'^[0-9a-f]+', tok)
        return int(m.group(0), 16) & 0xFFFF if m else None

    def _exec(self, cmd, t):
        ERR = 'ERR usage (help)\r\n'
        if cmd in ('help', '?'):
            if 'old_help' in self.flags: return '? (help)\r\n'
            return ''.join(l + '\r\n' for l in HELP_LINES)
        if cmd in ('db', 'dw'):
            if len(t) < 2: return ERR
            a = self._addr(t[1])
            if a is None: return ERR
            seg, off = a
            n = 0x40 if cmd == 'db' else 0x20
            if len(t) > 2:
                v = self._hex(t[2])
                if v is not None: n = v
            out = ''
            per = 16 if cmd == 'db' else 8
            while n > 0:
                out += h4(seg) + ':' + h4(off)
                for _ in range(per):
                    if n == 0: break
                    if cmd == 'db':
                        out += ' ' + h2(self.rd(seg, off)); off = (off + 1) & 0xFFFF
                    else:
                        out += ' ' + h4(self.rd(seg, off) | (self.rd(seg, off + 1) << 8)); off = (off + 2) & 0xFFFF
                    n -= 1
                out += '\r\n'
            if 'garble_dump' in self.flags and cmd == 'db' and len(out) > 80:
                out = out[:70] + 'Z' + out[71:]
            return out
        if cmd in ('eb', 'ew'):
            if len(t) < 3: return ERR
            a = self._addr(t[1])
            if a is None: return ERR
            seg, off = a; out = ''
            for tok in t[2:]:
                v = self._hex(tok)
                if v is None: break
                out += h4(seg) + ':' + h4(off) + ' <= '
                if cmd == 'eb':
                    self.wr(seg, off, v); out += h2(v) + ' (now ' + h2(self.rd(seg, off)) + ')'; off += 1
                else:
                    self.wr(seg, off, v); self.wr(seg, off + 1, v >> 8); out += h4(v) + ' (now ' + h4(self.rd(seg, off) | (self.rd(seg, off + 1) << 8)) + ')'; off += 2
                out += '\r\n'
            return out
        if cmd in ('i', 'ib', 'iw'):
            if len(t) < 2: return ERR
            p = self._hex(t[1])
            if p is None: return ERR
            if cmd == 'iw': return 'in ' + h4(p) + ' = ' + h4(self.port_in(p) | (self.port_in(p + 1) << 8)) + '\r\n'
            return 'in ' + h4(p) + ' = ' + h2(self.port_in(p)) + '\r\n'
        if cmd in ('o', 'ob', 'ow'):
            if len(t) < 3: return ERR
            p, v = self._hex(t[1]), self._hex(t[2])
            if p is None or v is None: return ERR
            self.port_out(p, v & 255)
            return 'out ' + h4(p) + ' <= ' + (h4(v) if cmd == 'ow' else h2(v)) + '\r\n'
        if cmd == 'cmos':
            cm = self._cmos_now()
            if len(t) > 1 and t[1] == 'set':
                return ERR
            return ''.join(h2(r) + ':' + ''.join(' ' + h2(cm[r + k]) for k in range(16)) + '\r\n' for r in range(0, 128, 16))
        if cmd in ('regs', 'bda'):
            m = self.mem
            w = lambda a: m[0x400 + a] | (m[0x400 + a + 1] << 8)
            P = self.PRIV; pb = P['PRIV_SEG'] * 16
            ticks = self.rd(0x40, 0x6C) | (self.rd(0x40, 0x6D) << 8)
            return ('CS=F000 DS=0000 ES=0000 SP=6EFE\r\nCOM1 = %s\r\nCOM2 = %s\r\nCOM3 = %s\r\nCOM4 = %s\r\nequipment = %s\r\nbase KB = %s\r\nkbd flags = %s\r\nvideo mode = %s\r\n'
                    'ticks (low) = %s\r\nhard disks = %s\r\nwarm flag (private block) = %s\r\nPOST mirror (private block) = %s\r\nconsole redirect (private block) = %s\r\n') % (
                h4(w(0)), h4(w(2)), h4(w(4)), h4(w(6)), h4(w(0x10)), h4(w(0x13)), h2(m[0x417]), h2(m[0x449]), h4(ticks), h2(m[0x475]),
                h2(m[pb + P['WARM_FLG']]), h2(m[pb + P['SER_MIR']]), h2(m[pb + P['CON_RED']]))
        if cmd == 'sum':
            s = sum(self.mem[0xF0000:0x100000]) & 0xFFFF
            if 'sum_wrong' in self.flags: s = (s + 1) & 0xFFFF
            return 'sum F000:0000-FFFF (65536 bytes, plain 16-bit byte sum) = ' + h4(s) + '\r\n'
        if cmd == 'crc32':    # M12-CRC begin
            import zlib
            c = zlib.crc32(bytes(self.mem[0xF0000:0x100000])) & 0xFFFFFFFF
            if 'crc_wrong' in self.flags: c ^= 1
            if 'crc_short' in self.flags: c = zlib.crc32(bytes(self.mem[0xF0000:0xFFFFF])) & 0xFFFFFFFF      # a ROM that stops one byte short
            hd = 'crc32 F000:0000-FFFF (65536 bytes, CRC-32/ISO-HDLC) = '
            if 'crc_garbage' in self.flags: return hd + h4(c >> 16) + 'ZZ' + h2(c & 255) + '\r\n'
            if 'crc_lower' in self.flags: return hd + ('%08x' % c) + '\r\n'
            if 'crc_text' in self.flags: return 'crc32 F000:0000-FFFF (65536 bytes, plain) = ' + h4(c >> 16) + h4(c & 0xFFFF) + '\r\n'
            return hd + h4(c >> 16) + h4(c & 0xFFFF) + '\r\n'    # M12-CRC end
        if cmd == 'boot': return None
        if cmd in ('load', 'go', 'reset'):
            return ERR
        return '? (help)\r\n'


HELP_LINES = ['help | ?                  this list', 'db seg:off [n]            dump n bytes (hex; a bare offset = segment 0)', 'dw seg:off [n]            dump n words',
              'eb seg:off v [v..]        write bytes, echo the read-back', 'ew seg:off v [v..]        write words, echo the read-back', 'i | ib port               read a byte from an I/O port',
              'iw port                   read a word from an I/O port', 'o | ob port v             write a byte to an I/O port', 'ow port v                 write a word to an I/O port',
              'cmos [dump]               dump CMOS 00-7F', 'cmos set reg val          write one CMOS byte (checksum NOT updated)', 'regs | bda                CS DS ES SP and a BDA summary',
              'load seg:off len          then len bytes + checksum (-sum); not below 7000h', 'go seg:off                far call the loaded program (it returns with retf)',
              'sum                       16-bit byte sum of F000:0000-FFFF (the ROM image)', 'crc32                     CRC-32 of F000:0000-FFFF (takes a while)', 'boot                      leave the monitor, continue to INT 19h', 'reset                     warm reset (as Ctrl-Alt-Del)']

# defect -> (what it breaks, the check id that must catch it, expected exit code)
DEFECTS = collections.OrderedDict([
    ('b0_write', ('a private byte written at 40:B0 (the M9d2 D18 fixture)', 'B03', 1)),
    ('ebda', ('an EBDA segment published at 40:0E', 'B02', 1)),
    ('cmos_sum', ('CMOS byte changed without fixing the checksum', 'C01', 1)),
    ('ext_mismatch', ('CMOS 30/31 disagrees with the POST extended-memory line', 'C05', 1)),
    ('tick_slow', ('timer ticks at 10 Hz instead of 18.2 Hz', 'B12', 1)),
    ('ivt_null', ('INT 08h vector null', 'V02', 1)),
    ('stub_ff', ('F000:F065 is FFh fill (the M9d video-chain hang)', 'R03', 1)),
    ('stub_other', ('F000:E739 holds 03 30 FF, the burned M14 bytes (not an E9 jump)', 'R03', 1)),
    ('stub_self', ('F000:EC59 is E9 FF FF (a jump into itself)', 'R03', 1)),
    ('ivt_user', ('INT 60h (owned, no service) points into RAM instead of the default handler', 'V05', 1)),
    ('ivt_stray', ('INT 4Ah (owned) holds an F000 value that is not the default (a stray return address)', 'V05', 1)),
    ('prtsc_default', ('INT 05h left at the default F000:FF53 while F000:FF54 is the Print Screen entry (M17 B2-04)', 'V05', 1)),
    ('prtsc_wrong', ('INT 05h holds an F000 address that is not the handler F000:FF54 jumps to (M17 B2-04)', 'V05', 1)),
    ('priv_sig', ('private-block header corrupted', 'Q01', 1)),
    ('priv_resv', ('a byte written in the reserved private zone (3F0h)', 'Q02', 1)),
    ('fpu_mismatch', ('equipment bit 1 clear while the private FPU flag is set', 'Q05', 1)),
    ('stuck_ibf', ('8042 status shows input buffer full / output full', 'I01', 1)),
    ('post_garbage', ('a garbage byte inside a POST line (wrong baud / framing)', 'P06', 1)),
    ('post_error', ('an A20 error line in the POST text', 'P05', 1)),
    ('old_help', ('help answers "? (help)" (M9c2 behaviour)', 'M04', 1)),
    ('garble_dump', ('one corrupted character in every dump reply', 'M04', 1)),
    ('mon_off', ('monitor disabled (no answer to ATLAS!)', 'M01', 2)),
    ('silent', ('no serial output at all', 'P00', 2)),
    ('sum_wrong', ('the monitor `sum` answers one too high (M11: the ROM image check)', 'R05', 1)),
    # M12-CRC begin
    ('crc_wrong', ('the monitor `crc32` answers with one bit wrong', 'R06', 1)),
    ('crc_short', ('the monitor `crc32` covers one byte too few', 'R06', 1)),
    ('crc_garbage', ('the monitor `crc32` reply has a non-hex character in the value (the parser must refuse it)', 'M04', 1)),
    ('crc_lower', ('the monitor `crc32` reply in lower-case hex (exact format only)', 'M04', 1)),
    ('crc_text', ('the monitor `crc32` reply names another variant (exact text only)', 'M04', 1)),
    # M12-CRC end
])


_IMG = {}


def fake_image(mod):
    """the 64 KB COMBINED image the fake machine holds, as a file (what the suite is given with --rom-image)"""
    if 'p' not in _IMG:
        f = pathlib.Path(tempfile.mkdtemp(prefix='rs232-image-')) / 'COMBINED.BIN'
        f.write_bytes(bytes(FakeAtlas(mod.VClock(), mod).mem[0xF0000:0x100000]))
        _IMG['p'] = f
    return _IMG['p']


def make_args(mod, extra=(), image=True):
    extra = list(extra)
    if image and '--rom-image' not in extra:
        extra += ['--rom-image', str(fake_image(mod))]
    a = mod.make_parser().parse_args(['--no-save', '--wait', '30'] + extra)
    a.link_paced = True
    return a


def run_fake(mod, flags=(), extra=(), stamp=('0.91', 'fake000'), image=True):
    clk = mod.VClock()
    ep = FakeAtlas(clk, mod, flags, stamp=stamp)
    args = make_args(mod, extra, image)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='rs232-selftest-'))
    code, run_dir, ck = mod.run_suite(args, ep, clk, tmp, quiet=True, announce=False)
    return code, ck


def status_of(ck, cid):
    for c in ck.items:
        if c['id'] == cid: return c['status']
    return None


# --------------------------------------------------------------------------------------------------------------------------------------------------
def run(mod, args, results_root=None):
    rows = []
    def case(name, ok, detail=''):
        rows.append((name, ok, detail))
    # ---- A. recorded real captures
    root = pathlib.Path(results_root) if results_root else mod.ROOT   # results_root: test hook (tests/test_m12_selftest.py); default is the repo tree
    logs = sorted(glob.glob(str(root / 'results' / 'pb686-iron-*' / 'serial-COM6.log')))
    bins = []
    if not logs:
        case('A0 recorded captures present (results/pb686-iron-*/serial-COM6.log)', None, 'population is EMPTY: could-not-run, not a pass')
    for lg in logs:
        lines = mod.parse_log_lines(pathlib.Path(lg).read_text(encoding='latin1'))
        recs = mod.parse_post(lines)
        short = pathlib.Path(lg).parent.name
        good = bool(recs) and all(r['stamp'] and r['base_kb'] in (639, 640) and r['ext_kb'] is not None for r in recs if r['ext_kb'] is not None or r['base_kb'] is not None)
        full = [r for r in recs if r['t_del'] is not None]
        case('A1 %s: %d POST records parsed from %d log lines, stamps %s' % (short, len(recs), len(lines), sorted(set(r['stamp'] for r in recs))[:2]), good and len(full) > 0,
             'complete records %d; memory lines parsed in each' % len(full))
        t_ok = all(r['t_del'] >= r['t_banner'] for r in full)
        case('A2 %s: timestamps monotone banner -> Press DEL in every record' % short, t_ok)
    # M12 (selftest evidence semantics): the population of recorded-capture cases is derived from the .log files, NOT from whichever .bin files happen to exist
    # (the .bin files are git-ignored, so a fresh clone/worktree lacks them). A missing .bin turns each case that needs it into an explicit COULD-NOT-RUN row.
    def cnr_bin(label, bn):
        case(label, None, 'COULD-NOT-RUN: required recorded artefact missing: %s (git-ignored; exists only in the tree that recorded it)' % bn)
    for lg in logs:
        bn = str(pathlib.Path(lg).with_suffix('.bin'))
        short = pathlib.Path(lg).parent.name
        # does this capture hold a CMOS dump? derived from the log (always present), so the A4/A5 rows exist with or without the .bin
        log_has_cmos = re.search(rb'^==== send: cmos\s*$', pathlib.Path(lg).read_bytes(), re.M) is not None
        if not pathlib.Path(bn).is_file():
            cnr_bin('A3 %s: raw .bin parsed' % short, bn)
            if log_has_cmos:
                cnr_bin('A4 %s: REAL iron CMOS dump passes C01 (checksum 2E/2F) and C02' % short, bn)
                cnr_bin('A5 %s: RED corrupted CMOS byte (20h: 00 -> FF) in the capture makes C01 FAIL' % short, bn)
            continue
        raw = pathlib.Path(bn).read_bytes()
        a = make_args(mod)
        code, ck, recs, results = mod.analyze_file(bn, a)
        case('A3 %s: raw .bin parsed (%d records)' % (short, len(recs)), bool(recs))
        _, cmds = mod.transcript_from_raw(raw)
        has_cmos = any(c[0].strip() == 'cmos' for c in cmds)
        if has_cmos:
            a.link_paced = False; a._port_tests = mod.port_tests(a.com1_base)
            mod.checks_monitor_partial(ck, results, recs, a)
            c01 = status_of(ck, 'C01'); c02 = status_of(ck, 'C02')
            case('A4 %s: REAL iron CMOS dump passes C01 (checksum 2E/2F) and C02' % short, c01 == mod.PASS and c02 == mod.PASS, 'C01=%s C02=%s (if this were FAIL the check, not the iron, is the first suspect)' % (c01, c02))
            # RED: corrupt one CMOS byte in the raw capture
            bad = bytearray(raw)
            i = bad.find(b'\r\n20: 00 FF')
            if i >= 0:
                bad[i + 6:i + 8] = b'FF'
                tmp = pathlib.Path(tempfile.mkdtemp(prefix='rs232-red-')) / 'corrupt.bin'; tmp.write_bytes(bytes(bad))
                a2 = make_args(mod); a2.link_paced = False; a2._port_tests = mod.port_tests(a2.com1_base)
                code2, ck2, recs2, res2 = mod.analyze_file(str(tmp), a2)
                mod.checks_monitor_partial(ck2, res2, recs2, a2)
                case('A5 %s: RED corrupted CMOS byte (20h: 00 -> FF) in the capture makes C01 FAIL' % short, status_of(ck2, 'C01') == mod.FAIL, 'C01=%s' % status_of(ck2, 'C01'))
    # A6-A10 mutate the FIRST recorded capture (by log order, so the choice does not depend on which .bin files exist)
    first_bin = str(pathlib.Path(logs[0]).with_suffix('.bin')) if logs else None
    if first_bin and not pathlib.Path(first_bin).is_file():
        for lab in ('A6 RED capture with a garbage byte inside the memory line', 'A7 RED capture with the banner removed -> refusal (exit 2)', 'A8 RED capture with base memory 64 KB',
                    'A9 RED empty capture -> refusal (exit 2)', 'A10 the unmodified capture passes the checks the REDs above fail (P02 P03 P06)'):
            cnr_bin(lab, first_bin)
    elif first_bin:
        bins = [first_bin]
    if bins:
        raw = pathlib.Path(bins[0]).read_bytes()
        def red_post(name, mutate, want_fail_ids=(), want_code=None):
            tmp = pathlib.Path(tempfile.mkdtemp(prefix='rs232-red-')) / 'x.bin'; tmp.write_bytes(mutate(raw))
            a = make_args(mod); code, ck, recs, res = mod.analyze_file(str(tmp), a)
            code = ck.exit_code() if code is None else code
            hit = all(status_of(ck, i) in (mod.FAIL, mod.CNR) for i in want_fail_ids) if want_fail_ids else True
            case(name, hit and (want_code is None or code == want_code) and code != 0, 'exit %d; %s' % (code, ' '.join('%s=%s' % (i, status_of(ck, i)) for i in want_fail_ids)))
        red_post('A6 RED capture with a garbage byte inside the memory line', lambda r: r.replace(b'Extended memory (sized)', b'Extended m\x9fmory (sized)', 1).replace(b'Base memory:', b'Base mem\x9f\x01ry:'), ('P02', 'P06'))
        red_post('A7 RED capture with the banner removed -> refusal (exit 2)', lambda r: re.sub(rb'Atlas 286 (?:\(universal\)|BIOS)', b'xxxxx', r), ('P00',), 2)
        red_post('A8 RED capture with base memory 64 KB', lambda r: r.replace(b'Base memory: 640 KB', b'Base memory: 64 KB'), ('P03',))
        red_post('A9 RED empty capture -> refusal (exit 2)', lambda r: b'', ('P00',), 2)
        code, ck, recs, res = mod.analyze_file(bins[0], make_args(mod))
        case('A10 the unmodified capture passes the checks the REDs above fail (P02 P03 P06)', all(status_of(ck, i) == mod.PASS for i in ('P02', 'P03', 'P06')), ' '.join('%s=%s' % (i, status_of(ck, i)) for i in ('P02', 'P03', 'P06')))
    # ---- B. the runner against the fake
    code, ck = run_fake(mod)
    fails = [c for c in ck.items if c['status'] != mod.PASS]
    case('B1 clean fake machine: full run, exit 0, %d checks, none failed or could-not-run' % len(ck.items), code == 0, '; '.join('%s %s: %s' % (c['id'], c['status'], c['detail']) for c in fails[:6]))
    code, ck = run_fake(mod, extra=['--allow-write'])
    fails = [c for c in ck.items if c['status'] != mod.PASS]
    case('B2 clean fake machine with --allow-write: write tests W1-W3 pass and restore (exit 0)', code == 0 and status_of(ck, 'W1') == mod.PASS and status_of(ck, 'W2') == mod.PASS and status_of(ck, 'W3') == mod.PASS,
         'exit %d; %s' % (code, '; '.join('%s %s: %s' % (c['id'], c['status'], c['detail'][:90]) for c in fails[:5])))
    code, ck = run_fake(mod, flags=['quick', 'lead_space'])
    case('B3 POST-quick window (0.3 s) and a leading-space banner (as seen on iron): still enters and passes', code == 0, 'exit %d' % code)
    code, ck = run_fake(mod, stamp=('M18  ', '2026-10-28 fake000'))
    case('B3b the 5-character VERSION field ("M18  ", D228 item 5) in the POST and monitor banners: P01 parses the stamp, M01 reaches the monitor, exit 0',
         code == 0 and status_of(ck, 'P01') == mod.PASS and status_of(ck, 'M01') == mod.PASS, 'exit %d P01=%s M01=%s' % (code, status_of(ck, 'P01'), status_of(ck, 'M01')))
    code, ck = run_fake(mod, stamp=('0.91', ''))
    case('B3c a release banner ("Atlas 286 BIOS v0.91", D426) and monitor banner ("Atlas monitor v0.91"): P01 parses the stamp, M01 reaches the monitor, exit 0',
         code == 0 and status_of(ck, 'P01') == mod.PASS and status_of(ck, 'M01') == mod.PASS, 'exit %d P01=%s M01=%s' % (code, status_of(ck, 'P01'), status_of(ck, 'M01')))
    code, ck = run_fake(mod, flags=['old_post'])
    case('B4 older stamp without "Extended memory initialised": P04 not applicable, exit 0', code == 0 and status_of(ck, 'P04') is None, 'exit %d' % code)
    code, ck = run_fake(mod, flags=['residue_all'])
    case('B6 M12 (D51): stack-shaped bytes in every unowned upper vector C0h-FFh (POST stack area) are characterisation: V05 PASS, exit 0', code == 0 and status_of(ck, 'V05') == mod.PASS, 'exit %d V05=%s' % (code, status_of(ck, 'V05')))
    clk = mod.VClock(); ep = FakeAtlas(clk, mod); a = make_args(mod, ['--post-only'])
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='rs232-selftest-'))
    code, _, ck = mod.run_suite(a, ep, clk, tmp, quiet=True, announce=False)
    case('B5 --post-only sends nothing and the POST checks pass (no monitor checks run)', code == 0 and len(ep.fifo) == 0 and ep.state in ('post', 'window', 'booted') and all(c['id'].startswith('P') for c in ck.items), 'exit %d, state %s' % (code, ep.state))
    # ---- C. RED fake machines (each defect must be caught by the named check; the clean twin B1 passes that check)
    for flag, (what, cid, want) in DEFECTS.items():
        code, ck = run_fake(mod, flags=[flag])
        st = status_of(ck, cid)
        case('C %-13s %s -> %s must be FAIL/CNR, exit %d' % (flag, what, cid, want), code == want and st in (mod.FAIL, mod.CNR) and (st == mod.FAIL if want == 1 else True), 'exit %d, %s=%s' % (code, cid, st))
    # M11: the ROM sum check, driven in every direction
    code, ck = run_fake(mod)
    case('F1 clean fake with the matching image: S01 and R05 PASS', status_of(ck, 'S01') == mod.PASS and status_of(ck, 'R05') == mod.PASS and code == 0, 'S01=%s R05=%s exit %d' % (status_of(ck, 'S01'), status_of(ck, 'R05'), code))
    code, ck = run_fake(mod, image=False)
    case('F2 no --rom-image: R05 is COULD-NOT-RUN (never a pass) and the run cannot exit 0', status_of(ck, 'R05') == mod.CNR and code == 2, 'R05=%s exit %d' % (status_of(ck, 'R05'), code))
    bad = bytearray(fake_image(mod).read_bytes()); bad[0x1234] ^= 0x40
    badf = pathlib.Path(tempfile.mkdtemp(prefix='rs232-image-')) / 'WRONG.BIN'; badf.write_bytes(bytes(bad))
    code, ck = run_fake(mod, extra=['--rom-image', str(badf)])
    case('F3 RED: an image file that differs from the ROM in one byte makes R05 FAIL (exit 1)', status_of(ck, 'R05') == mod.FAIL and code == 1, 'R05=%s exit %d' % (status_of(ck, 'R05'), code))
    half = pathlib.Path(tempfile.mkdtemp(prefix='rs232-image-')) / 'U41.BIN'; half.write_bytes(fake_image(mod).read_bytes()[0::2])
    code, ck = run_fake(mod, extra=['--rom-image', str(half)])
    case('F4 a 32 KB chip file (U41/U40) is not the COMBINED image: R05 COULD-NOT-RUN with the reason', status_of(ck, 'R05') == mod.CNR and code == 2, 'R05=%s exit %d' % (status_of(ck, 'R05'), code))
    code, ck = run_fake(mod, extra=['--rom-image', str(fake_image(mod)) + '.missing'])
    case('F5 an image path that does not exist: R05 COULD-NOT-RUN', status_of(ck, 'R05') == mod.CNR and code == 2, 'R05=%s exit %d' % (status_of(ck, 'R05'), code))
    # M12-CRC begin: the ROM CRC-32 check (R06), driven in every direction.  The defects crc_* are in DEFECTS (class C above); these are the image-side cases.
    code, ck = run_fake(mod)
    case('H1 clean fake with the matching image: S02 and R06 PASS', status_of(ck, 'S02') == mod.PASS and status_of(ck, 'R06') == mod.PASS and code == 0, 'S02=%s R06=%s exit %d' % (status_of(ck, 'S02'), status_of(ck, 'R06'), code))
    code, ck = run_fake(mod, image=False)
    case('H2 no --rom-image: R06 is COULD-NOT-RUN (never a pass) and the run cannot exit 0', status_of(ck, 'R06') == mod.CNR and code == 2, 'R06=%s exit %d' % (status_of(ck, 'R06'), code))
    code, ck = run_fake(mod, extra=['--rom-image', str(badf)])
    case('H3 RED: an image file that differs from the ROM in one byte makes R06 FAIL (exit 1)', status_of(ck, 'R06') == mod.FAIL and code == 1, 'R06=%s exit %d' % (status_of(ck, 'R06'), code))
    code, ck = run_fake(mod, extra=['--rom-image', str(half)])
    case('H4 a 32 KB chip file is not the COMBINED image: R06 COULD-NOT-RUN', status_of(ck, 'R06') == mod.CNR and code == 2, 'R06=%s exit %d' % (status_of(ck, 'R06'), code))
    code, ck = run_fake(mod, extra=['--rom-image', str(fake_image(mod)) + '.missing'])
    case('H5 an image path that does not exist: R06 COULD-NOT-RUN', status_of(ck, 'R06') == mod.CNR and code == 2, 'R06=%s exit %d' % (status_of(ck, 'R06'), code))
    other = bytes(reversed(fake_image(mod).read_bytes()))
    otherf = pathlib.Path(tempfile.mkdtemp(prefix='rs232-image-')) / 'OTHER.BIN'; otherf.write_bytes(other)
    code, ck = run_fake(mod, extra=['--rom-image', str(otherf)])
    case('H6 RED: a completely different 64 KB image makes R06 FAIL (exit 1)', status_of(ck, 'R06') == mod.FAIL and code == 1, 'R06=%s exit %d' % (status_of(ck, 'R06'), code))
    one = bytearray(fake_image(mod).read_bytes()); one[0xFFFF] ^= 1
    onef = pathlib.Path(tempfile.mkdtemp(prefix='rs232-image-')) / 'LASTBYTE.BIN'; onef.write_bytes(bytes(one))
    code, ck = run_fake(mod, extra=['--rom-image', str(onef)])
    case('H7 RED: an image that differs only in its LAST byte makes R06 FAIL', status_of(ck, 'R06') == mod.FAIL and code == 1, 'R06=%s exit %d' % (status_of(ck, 'R06'), code))
    for flag in ('crc_garbage', 'crc_lower', 'crc_text'):
        code, ck = run_fake(mod, flags=[flag])
        case('H8 RED %s: a malformed crc32 reply is refused by the parser: R06 is never PASS (COULD-NOT-RUN) and M04 FAILs (exit 1)' % flag, status_of(ck, 'R06') == mod.CNR and status_of(ck, 'M04') == mod.FAIL and code == 1, 'R06=%s M04=%s exit %d' % (status_of(ck, 'R06'), status_of(ck, 'M04'), code))
    # M12-CRC end
    # golden: freeze, compare, then a deviating machine must fail G-checks
    gd = pathlib.Path(tempfile.mkdtemp(prefix='rs232-golden-'))
    clk = mod.VClock(); ep = FakeAtlas(clk, mod); a = make_args(mod, ['--freeze-golden', '--golden-dir', str(gd)])
    code, _, ck = mod.run_suite(a, ep, clk, gd, quiet=True, announce=False)
    files = list(gd.glob('*.json'))
    case('D1 --freeze-golden after a green run writes exactly one golden file, only on request', code == 0 and len(files) == 1, '%s' % [f.name for f in files])
    clk = mod.VClock(); ep = FakeAtlas(clk, mod); a = make_args(mod, ['--golden-dir', str(gd)])
    code, _, ck = mod.run_suite(a, ep, clk, gd, quiet=True, announce=False)
    case('D2 second run compares with the golden file: G01-G07 pass (volatile bytes masked), exit 0', code == 0 and all(status_of(ck, 'G0%d' % i) == mod.PASS for i in range(1, 8)), 'exit %d' % code)
    clk = mod.VClock(); ep = FakeAtlas(clk, mod, flags=['b0_write']); a = make_args(mod, ['--golden-dir', str(gd)])
    code, _, ck = mod.run_suite(a, ep, clk, gd, quiet=True, announce=False)
    case('D3 RED: a machine that differs from the golden fails G01', status_of(ck, 'G01') == mod.FAIL and code == 1, 'G01=%s exit %d' % (status_of(ck, 'G01'), code))
    clk = mod.VClock(); ep = FakeAtlas(clk, mod); a = make_args(mod, ['--freeze-golden', '--golden-dir', str(gd)])
    code, _, ck = mod.run_suite(a, ep, clk, gd, quiet=True, announce=False)
    case('D4 --freeze-golden does not overwrite an existing golden without --replace-golden', len(list(gd.glob('*.json'))) == 1 and not (gd / 'history').exists(), '')
    clk = mod.VClock(); ep = FakeAtlas(clk, mod, flags=['b0_write']); a = make_args(mod, ['--freeze-golden', '--golden-dir', str(gd) + '-x'])
    code, _, ck = mod.run_suite(a, ep, clk, gd, quiet=True, announce=False)
    case('D5 RED: --freeze-golden refuses a run that has a FAIL (nothing written)', not pathlib.Path(str(gd) + '-x').exists(), 'exit %d' % code)
    # write safety: without --allow-write the transmit log must contain no write command
    clk = mod.VClock(); ep = FakeAtlas(clk, mod); a = make_args(mod)
    txs = []
    orig = ep.write
    ep.write = lambda b: (txs.append(b), orig(b))[1]
    mod.run_suite(a, ep, clk, tmp, quiet=True, announce=False)
    sent = b''.join(txs).decode('latin1')
    bad = [w for w in ('eb ', 'ew ', 'ob ', 'ow ', 'cmos set', 'load ', 'go ', 'reset') if w in sent] + (['o '] if re.search(r'(^|\r)o ', sent) else [])
    case('E1 without --allow-write the bytes sent contain no write command (eb ew o ob ow cmos-set load go reset)', not bad, 'found %s' % bad if bad else 'only read commands and boot')
    # ---- P06. M15 desk-b P06 allowance (review m-5): exactly one leading 00h, boot 1 after a plug-on only.  Fixtures: the REAL M14 iron captures of host boot 1
    # (plug-on; its banner line starts with 00h) and host boot 2 (warm), tests/fixtures/m15-p06/.  The population is derived from the directory, never typed.
    fx_dir = mod.ROOT / 'tests' / 'fixtures' / 'm15-p06'
    plug = sorted(fx_dir.glob('*plugon.log')); warm = sorted(fx_dir.glob('*warm.log'))
    if not plug or not warm:
        case('P06-0 M15 P06 fixtures present (tests/fixtures/m15-p06/*plugon.log, *warm.log)', None, 'COULD-NOT-RUN: population empty (plug-on %d, warm %d)' % (len(plug), len(warm)))
    else:
        def p06(raw, flag):
            tmp = pathlib.Path(tempfile.mkdtemp(prefix='rs232-p06-')) / 'x.log'; tmp.write_bytes(raw)
            a = make_args(mod, ['--after-plug-on'] if flag else []); code, ck, recs, res = mod.analyze_file(str(tmp), a)
            return status_of(ck, 'P06')
        for pf in plug:
            raw = pf.read_bytes(); nn = raw.count(b'\x00'); nm = pf.name
            case('P06-1 %s holds exactly one 00h, and it is the first byte of the banner line (the fixture is what the rule describes)' % nm, nn == 1 and re.search(rb'\]\s?\x00', raw) is not None, '00h count %d' % nn)
            case('P06-2 %s: WITHOUT the plug-on declaration P06 FAILs (the old strict rule, GREEN->RED direction)' % nm, p06(raw, False) == mod.FAIL, 'P06=%s' % p06(raw, False))
            case('P06-3 %s: boot 1 after a plug-on, one leading 00h: P06 PASS' % nm, p06(raw, True) == mod.PASS, 'P06=%s' % p06(raw, True))
            two = raw.replace(b'\x00', b'\x00\x00', 1)
            case('P06-4 RED %s with a SECOND leading 00h, plug-on declared: P06 FAIL' % nm, p06(two, True) == mod.FAIL, 'P06=%s' % p06(two, True))
            mid = raw.replace(b'Base memory:', b'Base\x00 memory:', 1)
            case('P06-5 RED %s with an extra 00h inside the Base memory line, plug-on declared: P06 FAIL' % nm, p06(mid, True) == mod.FAIL, 'P06=%s' % p06(mid, True))
            late = re.sub(rb'(\]\s?)\x00', rb'\1', raw, 1).replace(b'Base memory:', b'Base\x00memory:', 1)
            case('P06-6 RED %s with the 00h moved off the start of the banner line, plug-on declared: P06 FAIL' % nm, p06(late, True) == mod.FAIL, 'P06=%s' % p06(late, True))
            recs2 = raw + raw[raw.find(b'['):]
            case('P06-7 RED %s: the 00h on a LATER record of the same capture (not boot 1), plug-on declared: P06 FAIL' % nm, p06(recs2, True) == mod.FAIL, 'P06=%s' % p06(recs2, True))
        for wf in warm:
            raw = wf.read_bytes()
            case('P06-8 %s (warm boot, no 00h): P06 PASS with and without the declaration' % wf.name, p06(raw, False) == mod.PASS and p06(raw, True) == mod.PASS, 'P06=%s/%s' % (p06(raw, False), p06(raw, True)))
            warm00 = re.sub(rb'(\]\s?)(\S)', lambda m: m.group(1) + b'\x00' + m.group(2), raw, 1)
            case('P06-9 RED %s with a leading 00h on a WARM boot (declaration absent): P06 FAIL' % wf.name, p06(warm00, False) == mod.FAIL, 'P06=%s' % p06(warm00, False))
    # report
    print('rs232-suite selftest')
    nfail = ncnr = 0
    for name, ok, detail in rows:
        st = 'PASS' if ok else ('COULD-NOT-RUN' if ok is None else 'FAIL')
        if ok is None: ncnr += 1
        elif not ok: nfail += 1
        print('%-14s %s%s' % (st, name, ('   [' + detail + ']') if detail and st != 'PASS' else ('   [' + detail + ']' if detail and name.startswith(('A1', 'B1', 'C', 'D')) else '')))
    print('\nselftest: %d cases, %d PASS, %d FAIL, %d COULD-NOT-RUN' % (len(rows), len(rows) - nfail - ncnr, nfail, ncnr))
    return 1 if nfail else (2 if ncnr else 0)
