#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""F3: BDA and CMOS audit (roadmap F3). A mechanical diff in place of "audit by reading".

    python tools/f3/audit.py [-DBUG_...] [--board pb686|86box-neat] [--out DIR]     exit 0 = zero unexplained, 1 = unexplained accesses, 2 = could not run

What it does (Unicorn, logic only; not iron, not a real video BIOS): boots the ROM through a cold POST (the extended-memory probe resets included) to INT 19h, then drives a script of
INT calls (timer ticks, keys through INT 09h/16h, INT 10h/11h/12h/13h/14h/15h/16h/17h/1Ah and Setup load/save), with a memory hook on the whole BDA (physical 0400h-04FFh, i.e. 40:00-FF) and port hooks on
the CMOS index/data ports (70h/71h). Every access made by BIOS code (CS in the ROM segment) is attributed to the nearest preceding ROM symbol (the nasm symbol map), so "who touched it" is a name, not an address.
Then it compares what was seen with two tables written from public references (the IBM AT BIOS data area and CMOS maps, each field with its owner; own words, no vendor bytes):
  IBM_BDA / IBM_CMOS   what every byte IS and who owns it;
  RULES_BDA / RULES_CMOS   what Atlas is ALLOWED to write, each with a reason (the explanation of every write).
A write by a symbol that no rule covers is UNEXPLAINED (the gate); so is any access to a byte the IBM map does not list. Reads are listed with their readers; a read of a byte nobody owns is also flagged.
The D18 guard (no non-zero byte at 40:A1-FF, nothing at 40:0E-0F) is the special case "no rule covers it". RED: `-DBUG_WRITE_BDA_B0`, `-DBUG_WRITE_0E` must make this tool exit 1 (tests/test_f3.py requires it).
Output: DIR/bda.md, DIR/cmos.md (per-byte tables), DIR/audit.json. Counts in the summary are derived from the run."""
import sys, os, re, json, bisect, pathlib, argparse, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools' / 'f3'))
from harness import *
from ibm_maps import IBM_BDA, IBM_CMOS, RULES_BDA, RULES_CMOS, OWNER_NOTE, IBM_IVT, RULES_IVT


class Audit(Machine):
    """Machine + the keyboard 8042 answers a real one gives to the LED/typematic commands + recording hooks."""
    def __init__(self, img, syms, cmos, **kw):
        self.imr = {0x21: 0xFF, 0xA1: 0xFF}
        self.bda = collections.defaultdict(lambda: collections.defaultdict(int))   # (op, byte offset) -> {(symbol, phase): count}
        self.bdaval = collections.defaultdict(set)                                 # ('w', off) -> {(symbol, nonzero?)}
        self.cm = collections.defaultdict(lambda: collections.defaultdict(int))    # (op, index) -> {(symbol, phase): count}
        self.cmval = collections.defaultdict(set)
        self.cmchg = collections.defaultdict(bool)                                 # (index, symbol) -> some write changed the byte
        self.phase = 'post'
        self.syms_sorted = sorted((v, k) for k, v in syms.items())
        self.sym_addr = [a for a, _ in self.syms_sorted]
        super().__init__(img, syms, cmos, ram_kb=kw.pop('ram_kb', 3072))
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._mw, None, 0x400, 0x4FF)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._mr, None, 0x400, 0x4FF)
        self.opt_rom = collections.defaultdict(int)
        self.ivt = collections.defaultdict(lambda: collections.defaultdict(int))   # M12: vector -> {(symbol, ivt phase): count}
        self.ivt_phase = 'early'                                                   # 'early' until ivt_settle has moved the stack (install_vectors runs next); then the BDA phase names
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._iw, None, 0x000, 0x3FF)
        a = 0xF0000 + syms['install_vectors']
        self.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(self, 'ivt_phase', None), None, a, a)

    def who(self, uc):
        cs = uc.reg_read(UC_X86_REG_CS); ip = uc.reg_read(UC_X86_REG_EIP)
        lin = (cs << 4) + ip
        if uc.reg_read(UC_X86_REG_CR0) & 1 and cs in (0x18, 0x20, 0x38):   # M12: Atlas's protected-mode code selectors (probe / B1 sessions / INT 15h 87h) are based at F0000h: IP is the F000 offset
            lin = 0xF0000 + ip
        if lin < 0xF0000:
            return 'EXTERNAL@%04X' % cs, False                    # option ROM / test stub: not BIOS code, exempt (named)
        off = lin - 0xF0000
        i = bisect.bisect_right(self.sym_addr, off) - 1
        return (self.syms_sorted[i][1] if i >= 0 else 'F000:%04X' % off), True

    LEAF = ('cmos_wr', 'cmos_wr_off', 'cmos_wr_rt', 'cmos_rd')      # tiny helpers: who is named is their caller, from the return word on the stack

    def _word(self, uc, k):
        return int.from_bytes(uc.mem_read((uc.reg_read(UC_X86_REG_SS) << 4) + uc.reg_read(UC_X86_REG_SP) + k, 2), 'little')

    def _sym(self, off):
        i = bisect.bisect_right(self.sym_addr, off) - 1
        return self.syms_sorted[i][1] if i >= 0 else None

    def who_cmos(self, uc):
        s, bios = self.who(uc); h = s.split('.')[0]
        if h in self.LEAF:
            # issue 12: cmos_rd holds the caller's flags on the stack at its port access (OR AL,80h; PUSHF), and cmos_wr pushes them and calls cmos_wr_off
            k = 2 if h == 'cmos_rd' and bytes(uc.mem_read(0xF0000 + self.syms['cmos_rd'] + 2, 1)) == b'\x9C' else 0
            n = self._sym(self._word(uc, k))
            if h == 'cmos_wr_off' and n and n.split('.')[0] == 'cmos_wr': n = self._sym(self._word(uc, 4))
            if n: return n, True
        return s, bios

    def _mw(self, uc, access, addr, size, value, ud):
        s, bios = self.who(uc)
        for k in range(size):
            b = (value >> (8 * k)) & 255
            o = addr - 0x400 + k
            self.bda[('w', o)][(s, self.phase)] += 1
            self.bdaval[('w', o)].add((s, b != 0))

    def _iw(self, uc, access, addr, size, value, ud):
        s, bios = self.who(uc)
        for v in sorted({(addr + k) // 4 for k in range(size)}):
            self.ivt[v][(s, self.ivt_phase or self.phase)] += 1

    # M12: the services / Setup script runs on POST's own stack (0000:1000), not on 0030:0100, so that the script's own INT frames are not IVT writes
    STK = (0x0000, 0x1000)
    def call(self, sym, max_insn=500_000, ret=None):
        ret = self.stub if ret is None else ret
        uc = self.uc
        uc.reg_write(UC_X86_REG_SS, self.STK[0]); uc.reg_write(UC_X86_REG_SP, self.STK[1] - 2)
        uc.mem_write((self.STK[0] << 4) + self.STK[1] - 2, ret.to_bytes(2, 'little'))
        uc.reg_write(UC_X86_REG_CS, 0xF000)
        self.reset_req = False
        uc.emu_start(0xF0000 + self.syms[sym], 0xF0000 + ret, 0, max_insn)

    def int(self, n, ax=0, bx=0, cx=0, dx=0, bp=0, es=0, max_insn=2_000_000, ds=0x40, si=0):
        uc = self.uc
        stub = self.stub
        for r, v in ((UC_X86_REG_AX, ax), (UC_X86_REG_BX, bx), (UC_X86_REG_CX, cx), (UC_X86_REG_DX, dx), (UC_X86_REG_BP, bp), (UC_X86_REG_ES, es),
                     (UC_X86_REG_DS, ds), (UC_X86_REG_SS, self.STK[0]), (UC_X86_REG_SP, self.STK[1] - 6), (UC_X86_REG_SI, si), (UC_X86_REG_DI, 0)):
            uc.reg_write(r, v)
        uc.mem_write((self.STK[0] << 4) + self.STK[1] - 6, stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (0x0002).to_bytes(2, 'little'))
        off, seg = int.from_bytes(uc.mem_read(n * 4, 2), 'little'), int.from_bytes(uc.mem_read(n * 4 + 2, 2), 'little')
        uc.reg_write(UC_X86_REG_CS, seg)
        uc.emu_start((seg << 4) + off, 0xF0000 + stub, 0, max_insn)
        return {k: uc.reg_read(v) for k, v in (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('fl', UC_X86_REG_EFLAGS))}

    def _mr(self, uc, access, addr, size, value, ud):
        s, bios = self.who(uc)
        for k in range(size):
            self.bda[('r', addr - 0x400 + k)][(s, self.phase)] += 1

    # the ports the CMOS uses
    def _out(self, uc, port, size, val, ud):
        if port == 0x70:
            self.cidx = val & 0x7F
        elif port == 0x71:
            s, _ = self.who_cmos(uc)
            self.cm[('w', self.cidx & 0x7F)][(s, self.phase)] += 1
            self.cmval[('w', self.cidx & 0x7F)].add(s)
            if (val & 255) != self.cmos[self.cidx & 0x7F]: self.cmchg[(self.cidx & 0x7F, s)] = True
        if port == 0x20 and val == 0x20: pass
        if port in self.imr: self.imr[port] = val & 255
        if port == 0x64 and val == 0xAA: self.scan_q.append(0x55)
        if port == 0x64 and val == 0xD0:
            super()._out(uc, port, size, val, ud); self.d0 = False; self.scan_q.append(self.kbc_out if self.kbc_out is not None else 0x55); return
        super()._out(uc, port, size, val, ud)

    def _in(self, uc, port, size, ud):
        if port == 0x71:
            s, _ = self.who_cmos(uc)
            idx = self.cidx & 0x7F
            self.cm[('r', idx)][(s, self.phase)] += 1
            if idx == 0x0C: v = self.cmos[0x0C]; self.cmos[0x0C] = 0; return v
            if idx == 0x0A: return super()._in(uc, port, size, ud)         # D244: the harness's healthy RTC (UIP set one read in 32), so the M18 RTC check passes
                                                                            # (was: always clear, a stopped RTC, and every boot waited out the check)
        if port == 0x64: return (self.kbc_status & ~1) | (1 if self.scan_q else 0)
        if port == 0x61: return self.rfbit()                                # D244: the refresh toggle inside hw_chk's loop (harness rfbit); elsewhere 0 as before
        if port in self.imr: return self.imr[port]
        return super()._in(uc, port, size, ud)


def audit_cmos():
    c = cmos_default()
    c[0x10] = 0x44; c[0x12] = 0; c[0x14] = 0x00
    fix_sums(c)
    return c


def run(defs, board):
    img, syms = build(tuple(defs), board=board)
    m = Audit(img, syms, audit_cmos())
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=14_000_000, max_resets=6)
    if (cs, ip) != (0xF000, syms['int19']):
        print(f'COULD-NOT-RUN: cold POST did not reach INT 19h (stopped at {cs:04X}:{ip:04X})')
        sys.exit(2)                                                         # D244: exit 2 as the usage line says (SystemExit with a message exited 1)
    m.phase = 'services'

    def go(n, **kw):
        try: return m.int(n, **kw)
        except Exception as e:
            m.errors.append(f'INT {n:02X} {kw}: {e!r}'); return None
    m.errors = []
    def key(sc):
        m.scan_q.append(sc); go(0x09)
    # timer: some ticks through the real INT 08h (counts, motor-off countdown, rollover)
    for _ in range(40): go(0x08)
    # keyboard: letters, shift, caps/num toggles (LED machinery), Ctrl-Break, gray key, F11, then read everything back with INT 16h
    for sc in (0x1E, 0x9E, 0x2A, 0x30, 0xB0, 0xAA, 0x3A, 0xBA, 0x45, 0xC5, 0x46, 0xC6, 0xE0, 0x48, 0xE0, 0xC8, 0x57, 0xD7, 0x38, 0x4F, 0xCF, 0xB8, 0x1D, 0x46, 0xC6, 0x9D):
        key(sc)
        for _ in range(3): go(0x09)                        # the LED command's ACKs arrive as IRQ1 too
    for ah in (0x01, 0x11, 0x00, 0x10, 0x02, 0x12, 0x03, 0x05):
        go(0x16, ax=ah << 8, cx=0x1E61, bx=0x0105)
    # equipment, memory size, video (the BIOS fallback), serial, parallel, time of day, system services
    go(0x11); go(0x12)
    for ax, bx, cx, dx in ((0x0003, 0, 0, 0), (0x0F00, 0, 0, 0), (0x0300, 0, 0, 0), (0x0200, 0, 0, 0x0505), (0x0E41, 7, 0, 0), (0x0500, 0, 0, 0), (0x0600, 0x0700, 0, 0x184F), (0x0900 | 0x41, 7, 1, 0), (0x0800, 0, 0, 0), (0x1A00, 0, 0, 0)):
        go(0x10, ax=ax, bx=bx, cx=cx, dx=dx)
    for ax, dx in ((0x0000, 0), (0x00E3, 0), (0x0100, 0), (0x0200, 0), (0x0300, 0), (0x0000, 1)):
        go(0x14, ax=ax, dx=dx)
    for ax, dx in ((0x0000, 0), (0x0100, 0), (0x0200, 0), (0x4100, 0), (0x0000, 1)):
        go(0x17, ax=ax, dx=dx)
    for ax, cx, dx in ((0x0000, 0, 0), (0x0100, 0, 0x1234), (0x0200, 0, 0), (0x0300, 0x1234, 0x5600), (0x0400, 0, 0), (0x0500, 0x2026, 0x1008), (0x0600, 0x0800, 0x0000), (0x0700, 0, 0)):
        go(0x1A, ax=ax, cx=cx, dx=dx)
    for ax in (0x8800, 0xC000, 0xC100, 0x2400, 0x2401, 0x2402, 0x2403, 0xE801, 0x8000, 0x9000, 0x9100):
        go(0x15, ax=ax)
    # disks: no floppy/ATA answers in this model, so the calls exercise the BIOS bookkeeping and error paths
    for ax, dx, cx in ((0x0000, 0x0000, 1), (0x0100, 0x0000, 1), (0x0800, 0x0000, 1), (0x1500, 0x0000, 1), (0x0000, 0x0080, 1), (0x0100, 0x0080, 1), (0x0800, 0x0080, 1), (0x1500, 0x0080, 1), (0x0201, 0x0000, 0x0001), (0x0201, 0x0080, 0x0001), (0x4100, 0x0080, 1)):
        go(0x13, ax=ax, dx=dx, cx=cx, bx=0x7C00, es=0x0000)
    # INT 15h block move (87h) and wait (86h) are heavy and need A20/RTC models: left to the test suites; see the deferred list in docs/F3.md
    # Setup: enter, move down, change the field under the cursor with Right, save with F10 (its CMOS writes are real; the 8042 reset pulse ends the call)
    m.phase = 'setup'
    keys = [0x5000, 0x4D00, 0x4400, 0x4800, 0x4800, 0x1C0D]   # Down, Right, F10, then the M11 leave dialog: Up, Up (Save changes and reboot), Enter
    m.uc.mem_write(0x41E, b''.join(k.to_bytes(2, 'little') for k in keys))
    m.uc.mem_write(0x41A, (0x1E).to_bytes(2, 'little')); m.uc.mem_write(0x41C, (0x1E + 2 * len(keys)).to_bytes(2, 'little'))
    try:
        m.call('setup_main', max_insn=4_000_000)
    except Exception as e:
        m.errors.append(f'setup: {e!r}')
    m.setup_saved = bool(m.reset_req)
    return m, img, syms


def sym_group(s):
    return s.split('.')[0]


def classify(m, syms):
    """returns (bda rows, cmos rows, unexplained list)"""
    unexpl = []
    bda_rows = []
    for off in range(0x100):
        ibm = IBM_BDA(off)
        reads = collections.Counter(); writes = collections.Counter()
        for (op, o), d in m.bda.items():
            if o != off: continue
            for (s, ph), n in d.items():
                (reads if op == 'r' else writes)[(s, ph)] += n
        expl = []
        for (s, ph), n in sorted(writes.items()):
            nz = (s, True) in m.bdaval[('w', off)]
            rule = next((r for r in RULES_BDA if r['lo'] <= off <= r['hi'] and re.fullmatch(r['who'], sym_group(s)) and (not r.get('phase') or r['phase'] == ph) and (nz or True) and (not r.get('zero_only') or not nz)), None)
            if s.startswith('EXTERNAL'):
                expl.append((s, ph, n, 'external (option ROM / test stub), not BIOS code: exempt by construction'))
            elif rule is None:
                unexpl.append({'what': 'BDA write', 'byte': f'40:{off:02X}', 'by': s, 'phase': ph, 'count': n, 'nonzero': nz, 'ibm': ibm['name'], 'owner': ibm['owner']})
                expl.append((s, ph, n, 'UNEXPLAINED'))
            else:
                expl.append((s, ph, n, rule['why']))
        for (s, ph), n in reads.items():
            if ibm['owner'] == 'unmapped' and not s.startswith('EXTERNAL'):
                unexpl.append({'what': 'BDA read of an unmapped byte', 'byte': f'40:{off:02X}', 'by': s, 'phase': ph, 'count': n})
        bda_rows.append((off, ibm, sorted(reads.items()), expl))
    cmos_rows = []
    for idx in range(0x80):
        ibm = IBM_CMOS(idx)
        reads = collections.Counter(); writes = collections.Counter()
        for (op, i), d in m.cm.items():
            if i != idx: continue
            for (s, ph), n in d.items():
                (reads if op == 'r' else writes)[(s, ph)] += n
        expl = []
        for (s, ph), n in sorted(writes.items()):
            chg = m.cmchg[(idx, s)]
            rule = next((r for r in RULES_CMOS if r['lo'] <= idx <= r['hi'] and re.fullmatch(r['who'], sym_group(s)) and (not r.get('phase') or r['phase'] == ph) and (not r.get('unchanged_only') or not chg)), None)
            if rule is None:
                unexpl.append({'what': 'CMOS write', 'index': f'{idx:02X}', 'by': s, 'phase': ph, 'count': n, 'changed': chg, 'ibm': ibm['name'], 'owner': ibm['owner']})
                expl.append((s, ph, n, 'UNEXPLAINED'))
            else:
                expl.append((s, ph, n, rule['why']))
        for (s, ph), n in reads.items():
            if ibm['owner'] == 'unmapped':
                unexpl.append({'what': 'CMOS read of an unmapped index', 'index': f'{idx:02X}', 'by': s, 'phase': ph, 'count': n})
        cmos_rows.append((idx, ibm, sorted(reads.items()), expl))
    unexpl += classify_ivt(m)[1]
    return bda_rows, cmos_rows, unexpl


def classify_ivt(m):
    """M12 (D42/D51): every write by ROM code to 0000:0000-03FF, per vector, against RULES_IVT. returns (ivt rows, unexplained list)"""
    rows, unexpl = [], []
    for v in range(256):
        ibm = IBM_IVT(v)
        expl = []
        for (s, ph), n in sorted(getattr(m, 'ivt', {}).get(v, {}).items()):
            rule = next((r for r in RULES_IVT if r['lo'] <= v <= r['hi'] and re.fullmatch(r['who'], sym_group(s)) and (not r.get('phase') or r['phase'] == ph)), None)
            if s.startswith('EXTERNAL'):
                expl.append((s, ph, n, 'external (option ROM / test stub), not BIOS code: exempt by construction'))
            elif rule is None:
                unexpl.append({'what': 'IVT write', 'vector': f'{v:02X}', 'by': s, 'phase': ph, 'count': n, 'ibm': ibm['name'], 'owner': ibm['owner']})
                expl.append((s, ph, n, 'UNEXPLAINED'))
            else:
                expl.append((s, ph, n, rule['why']))
        rows.append((v, ibm, [], expl))
    return rows, unexpl


BIOS_OWNERS = ('POST', 'keyboard', 'floppy', 'fixed disk', 'timer', 'system')


def ranges(xs):
    xs = sorted(xs); out = []
    for x in xs:
        if out and x == out[-1][1] + 1: out[-1][1] = x
        else: out.append([x, x])
    return ' '.join(f'{a:02X}' if a == b else f'{a:02X}-{b:02X}' for a, b in out)


def unexercised(m, bda_rows):
    """BDA bytes whose IBM owner is a BIOS function Atlas implements but that no routine other than the POST entry code (zero-fill, base-memory size, buffer pointers) wrote in this run: the coverage gap, stated instead of hidden"""
    touched = {o for (op, o), d in m.bda.items() if op == 'w' and any(sym_group(s) != 'entry' for (s, ph) in d)}
    return ranges(r[0] for r in bda_rows if r[1]['owner'] in BIOS_OWNERS and r[0] not in touched)


def fmt(rows, kind):
    L = []
    hdr = '| byte | IBM name | owner | reads (who, phase: n) | writes (who, phase: n): explanation |'
    L += [hdr, '|---|---|---|---|---|']
    for key, ibm, reads, expl in rows:
        if not reads and not expl: continue
        b = f'40:{key:02X}' if kind == 'bda' else f'INT {key:02X}h' if kind == 'ivt' else f'{key:02X}h'
        rg = collections.Counter()
        for (s, ph), n in reads: rg[(sym_group(s), ph)] += n
        r = '; '.join(f'{s} ({ph}) x{n}' for (s, ph), n in sorted(rg.items())) or '-'
        wg = collections.OrderedDict()
        for s, ph, n, why in expl:
            k = (sym_group(s), ph, why)
            wg[k] = wg.get(k, 0) + n
        w = '<br>'.join(f'{s} ({ph}) x{n}: {why}' for (s, ph, why), n in wg.items()) or '-'
        L.append(f'| {b} | {ibm["name"]} | {ibm["owner"]} | {r} | {w} |')
    return L


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--board', default='pb686'); ap.add_argument('--out')
    a, rest = ap.parse_known_args(argv)
    a.defs = [d for d in rest if d.startswith('-D')]
    m, img, syms = run(a.defs, a.board)
    bda_rows, cmos_rows, unexpl = classify(m, syms)
    nb_r = sum(1 for r in bda_rows if r[2]); nb_w = sum(1 for r in bda_rows if r[3])
    nc_r = sum(1 for r in cmos_rows if r[2]); nc_w = sum(1 for r in cmos_rows if r[3])
    summary = {'board': a.board, 'defs': a.defs, 'bda_bytes_read': nb_r, 'bda_bytes_written': nb_w, 'cmos_indexes_read': nc_r, 'cmos_indexes_written': nc_w,
               'unexplained': len(unexpl), 'errors': m.errors, 'phases': ['post', 'services', 'setup'], 'bios_owned_bda_bytes_written_by_nothing_but_the_post_entry_code': unexercised(m, bda_rows)}
    print(json.dumps(summary))
    for u in unexpl: print('UNEXPLAINED', json.dumps(u))
    if a.out:
        out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
        (out / 'bda.md').write_text('# BDA (40:00-FF) accesses by ROM code\n\n' + '\n'.join(fmt(bda_rows, 'bda')) + '\n', encoding='utf-8')
        (out / 'ivt.md').write_text('# IVT (0000:0000-03FF) writes by ROM code (M12)\n\n' + '\n'.join(fmt(classify_ivt(m)[0], 'ivt')) + '\n', encoding='utf-8')
        (out / 'cmos.md').write_text('# CMOS accesses by ROM code\n\n' + '\n'.join(fmt(cmos_rows, 'cmos')) + '\n', encoding='utf-8')
        (out / 'audit.json').write_text(json.dumps({'summary': summary, 'unexplained': unexpl}, indent=1), encoding='utf-8')
    return 1 if unexpl else 0


if __name__ == '__main__':
    sys.exit(main())
