# SPDX-License-Identifier: MIT
"""M9e F7: run the ATI VGA Wonder-16 V5-1.00 option ROM init under Unicorn, offline (D2: nothing of the ROM is copied into this repository; this
file holds only OUR port model and driver).  The ROM is a third-party test payload (D197): executed only, never disassembled, dumped or printed,
loaded by tools/payloads.py from <payload folder> by its sha256 (ROM_SHA below); a missing or mismatched file is refused.
The VGA/ATI register model is MINIMAL and ours (read back what was written; retrace/vsync bits toggle; DAC sense configurable; the 93C46 EEPROM
answers from a list of words). It exists to let the ROM's init code run to its end and to count instructions / ROM bytes fetched; it is not a VGA.
Usage as a module: see tests/test_m9e_ati.py."""
import os, sys, pathlib, hashlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import payloads
from unicorn import *
from unicorn.x86_const import *

ROM_SHA = 'cd3f22c14ffa67adc1f3aed7a335957958d8847f00be6ed8f2db31c4ff8eb5fa'      # ATI VGA Wonder-16 V5-1.00, C000-C7FF


def load_rom():
    return payloads.load(ROM_SHA)      # raises payloads.Refused: missing, not listed once in SHA256SUMS, or a hash mismatch


class AtiPorts:
    """Port model. attach(m): m is a harness Machine; the model wraps m._in/_out so other devices (CMOS, 8042, PIC) keep working.
    cfg: dac_sense = value returned in 3C2 bit 4 for the three DAC sense probes (default: cycle so a colour monitor is seen),
         eeprom = list of 16-bit words (None = erased, FFFFh), retrace period in reads."""
    def __init__(self, eeprom=None, mono_bit=False):
        self.reg = {}                 # last written byte per port
        self.sr = [0] * 256; self.gc = [0] * 256; self.ext = [0] * 256; self.crtc = {0x3B4: [0] * 32, 0x3D4: [0] * 32}
        self.sridx = self.gcidx = self.extidx = 0; self.crtcidx = {0x3B4: 0, 0x3D4: 0}
        self.ac = [0] * 32; self.acff = 0; self.acidx = 0
        self.dac = [0] * 768; self.dacrd = 0; self.dacwr = 0; self.dacseq = 0
        self.misc = 0x00
        self.stat = 0
        self.unknown = {}
        self.eeprom = eeprom or [0xFFFF] * 64
        self.ee_bits = []             # clocked-in command bits
        self.ee_out = []
        self.log = []
        self.reads3da = 0

    # ---- reads
    def decoded(self, port):
        """A VGA answers at 3Bx only when Misc Output bit 0 (I/OAS) = 0 and at 3Dx only when it is 1; a second display adapter is modelled by second_mono / second_color."""
        colour = bool(self.misc & 1)
        if 0x3B0 <= port <= 0x3BF: return (not colour) or self.second_mono
        return colour or self.second_color

    second_mono = False
    second_color = False

    def rd(self, port, size):
        if port in (0x3DA, 0x3BA):
            self.reads3da += 1
            self.acff = 0
            # bit0 display-enable (low = active), bit3 vertical retrace: both toggle with period so every wait loop ends
            n = self.reads3da
            return ((n // 3) & 1) | (((n // 7) & 1) << 3)
        if port == 0x3C2:
            return 0x10 if self.sense() else 0x00
        if port == 0x3CC: return self.misc
        if port in (0x3C4,): return self.sridx
        if port == 0x3C5: return self.sr[self.sridx]
        if port == 0x3CE: return self.gcidx
        if port == 0x3CF: return self.gc[self.gcidx]
        if port == 0x3CA or port == 0x3C8 and False: return 0
        if port == 0x1CF:
            return self.ext_read(self.extidx)
        if port in (0x3B4, 0x3B5, 0x3D4, 0x3D5, 0x3BA, 0x3DA) and not self.decoded(port):
            self.open_reads = getattr(self, 'open_reads', 0) + 1
            return 0xFF                                  # nothing answers at this address: ISA floats high
        if port in (0x3B5, 0x3D5):
            b = port - 1
            return self.crtc[b][self.crtcidx[b]]
        if port in (0x3B4, 0x3D4): return self.crtcidx[port]
        if port == 0x3C0: return self.acidx
        if port == 0x3C1: return self.ac[self.acidx & 31]
        if port == 0x3C6: return self.reg.get(0x3C6, 0xFF)
        if port == 0x3C7: return 0x00 if self.dacseq == 0 else 0x03
        if port == 0x3C9:
            v = self.dac[self.dacrd % 768]; self.dacrd += 1; return v
        if port == 0x1CE: return self.extidx
        if port in (0x46E8, 0x102, 0x4AE8): return self.reg.get(port, 0)
        if 0x3B0 <= port <= 0x3DF:
            self.unknown[port] = self.unknown.get(port, 0) + 1
            return self.reg.get(port, 0)
        return None

    def sense(self):
        # DAC monitor sense: a colour monitor pulls the comparator low for all three guns (bit 4 = 1 means "no load" on real VGA; polarity is
        # not needed for the 40:8A question, only that the code runs on). Alternate values so both branches of a probe loop terminate.
        # the DAC sense test of the ROM writes a level triple to DAC entry 0 and reads Input Status 0 bit 4: a colour analog monitor (75 ohm terminations on all
        # three guns) reads 1 while every gun level is low and 0 once any gun is driven higher (the ROM's own colour table expects 1,1,0,0,0,0 for six triples)
        if self.monitor == 'colour': return max(self.dac[0:3]) < 0x20
        if self.monitor == 'none': return False
        return self.m_sense

    monitor = 'colour'
    m_sense = False

    def ext_read(self, i):
        if i == 0xB7:                     # bit 3 = EEPROM data out
            return (self.ext[0xB7] & ~8) | (8 if self.ee_do() else 0)
        return self.ext[i]

    # ---- the 93C46-class serial EEPROM on B3 / B7 (clock/select/data lines): modelled only as "returns word N when asked"; see ee_do
    def ee_do(self):
        return self.ee_dout

    ee_dout = 1
    ee_cs = 0; ee_sk = 0; ee_n = 0; ee_cmd = 0; ee_shift = 0
    ee_words = None                      # dict BL-index -> 16-bit word (what the ROM asks for as BL); None = erased (FFFFh)

    def ee_b3(self, old, new):
        """B3 lines as the ROM drives them: bit0 DI, bit1 SK, bit2 CS. 11 clocks of command (0, start 1, opcode 1 0, addr 0 0 a0 a1 a2 a3 as sent, dummy 0), then
        16 data bits MSB first, one per clock (the ROM samples DO before clocking each)."""
        cs, sk, di = (new >> 2) & 1, (new >> 1) & 1, new & 1
        if not cs:
            self.ee_n = 0; self.ee_cmd = 0; self.ee_dout = 1; self.ee_cs = 0; self.ee_sk = sk; return
        if not self.ee_cs:
            self.ee_n = 0; self.ee_cmd = 0
        self.ee_cs = 1
        if sk and not self.ee_sk:                       # rising edge: sample DI / advance DO
            n = self.ee_n
            if n < 10:
                self.ee_cmd = (self.ee_cmd << 1) | di
                if n == 9:
                    addr = self.ee_cmd & 0xF      # the last four bits sent are a0..a3 of BL, LSB first
                    idx = int('{:04b}'.format(self.ee_cmd & 0xF)[::-1], 2)   # BL as the ROM meant it
                    w = 0xFFFF if self.ee_words is None else self.ee_words.get(idx, 0xFFFF)
                    self.ee_shift = w
                    self.ee_idx = idx; self.ee_reads = getattr(self, 'ee_reads', []) + [idx]
            elif n == 10:
                self.ee_dout = (self.ee_shift >> 15) & 1
                self.ee_shift = (self.ee_shift << 1) & 0xFFFF
            else:
                self.ee_dout = (self.ee_shift >> 15) & 1
                self.ee_shift = (self.ee_shift << 1) & 0xFFFF
            self.ee_n += 1
        self.ee_sk = sk

    # ---- writes
    imr = 0xFF
    def wr(self, port, size, val):
        if port == 0x21: self.imr = val & 255
        if port in (0x3B4, 0x3B5, 0x3D4, 0x3D5, 0x3BA, 0x3DA) and size == 1 and not self.decoded(port): return True
        if size == 2 and port in (0x3B4, 0x3D4) and not self.decoded(port): return True
        if size == 2:                                   # OUT DX,AX = index (low port) + data (high port)
            lo, hi = val & 255, val >> 8
            if port in (0x3C4, 0x3CE, 0x1CE, 0x3B4, 0x3D4, 0x3C0):
                self.wr(port, 1, lo); self.wr(port + 1, 1, hi); return True
            if port in (0x46E8, 0x4AE8): self.reg[port] = val; return True
            return False
        self.reg[port] = val
        if port == 0x3C2: self.misc = val
        elif port == 0x3C4: self.sridx = val
        elif port == 0x3C5: self.sr[self.sridx] = val
        elif port == 0x3CE: self.gcidx = val
        elif port == 0x3CF:
            if self.gcidx == 0x50: self.ext_en = val
            self.gc[self.gcidx] = val
        elif port == 0x1CE: self.extidx = val
        elif port == 0x1CF:
            if self.extidx == 0xB3: self.ee_b3(self.ext[0xB3], val)
            self.ext[self.extidx] = val
        elif port in (0x3B4, 0x3D4): self.crtcidx[port] = val & 31
        elif port in (0x3B5, 0x3D5):
            b = port - 1
            i = self.crtcidx[b]
            self.crtc[b][i] = val
        elif port == 0x3C0:
            if self.acff == 0: self.acidx = val
            else: self.ac[self.acidx & 31] = val
            self.acff ^= 1
        elif port == 0x3C7: self.dacrd = val * 3; self.dacseq = 0
        elif port == 0x3C8: self.dacwr = val * 3
        elif port == 0x3C9:
            self.dac[self.dacwr % 768] = val; self.dacwr += 1
        elif port in (0x3C6, 0x3BA, 0x3DA, 0x102, 0x46E8, 0x4AE8, 0x3CD, 0x3CB, 0x3C3): pass
        elif 0x3B0 <= port <= 0x3DF:
            self.unknown[port] = self.unknown.get(port, 0) + 1
        else:
            return False
        return True


def make_machine(Machine, img, syms, cmos, ports, rom, ram_kb=1024):
    ports.port_r = {}; ports.port_w = {}
    """A harness Machine whose I/O goes through `ports` first and whose option ROM area holds the real ATI image at C000."""
    class AM(Machine):
        def _in(self, uc, port, size, ud):
            if uc.reg_read(UC_X86_REG_CS) == 0xC000: ports.port_r[port] = ports.port_r.get(port, 0) + 1
            v = ports.rd(port, size)
            return super()._in(uc, port, size, ud) if v is None else v
        def _out(self, uc, port, size, val, ud):
            if uc.reg_read(UC_X86_REG_CS) == 0xC000: ports.port_w[port] = ports.port_w.get(port, 0) + 1
            if not ports.wr(port, size, val):
                super()._out(uc, port, size, val, ud)
        def fake_vga(self):
            self.uc.mem_write(0xC0000, rom)
    m = AM(img, syms, cmos, ram_kb=ram_kb)
    ports.m = m
    return m


class NullPorts(AtiPorts):
    """No video hardware model at all (for fake option ROMs): every port falls through to the harness models."""
    def rd(self, port, size): return None
    def wr(self, port, size, val):
        if port == 0x21: self.imr = val & 255
        return False
