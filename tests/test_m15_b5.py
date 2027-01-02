# SPDX-License-Identifier: MIT
"""M15 B5 (D77: a VERIFICATION row, not a fix): on a cold POST every sized byte of base and extended memory is WRITTEN before the I/O channel check and the RAM parity check are
armed (port 61h enable bits 3 and 2 clear), and no read of RAM that was not written first happens while either check is armed. Evidence label U (Unicorn): a trace of every memory read and write
of the POST run on a model of the PB686 bank (tests/memmodel.B1M: poisoned RAM, port 61h with an I/O channel latch). It has never run on iron.
Usage: python tests/test_m15_b5.py     (builds pb686, then the REDs; `PASS RED` = the RED made the named check fail, as it must)

The method (the task text, 2026-10-13): trace reads and writes during the POST run in the harness and assert
  (a) no read of an address precedes the first write to that address in the checked ranges,
  (b) the arming write to 61h happens after the last memory initialisation write (the last FIRST write to a byte of the checked ranges).
THE FINDING (printed, not hidden): (a) AS LITERALLY WRITTEN DOES NOT HOLD, by design: POST reads a few locations before it writes them (the 1 KB self test at .ram1 in post.asm and the probe's own
read of the first word of each 64 KB block in ext_probe, cmos.asm; the saved word is put back). They are made while port 61h bits 2 and 3 are SET (both checks off and the latches held clear,
M13 RD1, post.asm "BUG_NO_P61_CLEAR"), so no latch is set and nothing is asserted: the PB686 RAMBANK asserts IOCHK on a read of never-written RAM only when the check is enabled. The test therefore
checks (a) in the form that matters, (a2): no read of a never-written byte while a check is enabled, and lists the literal violations (a1) with the exact addresses and instructions, asserting that
every one of them is made with both checks off (the known set). NOTHING IS CHANGED in the ROM for this finding; it waits for the owner's word (the brief: B5 stays a verification row).

checks (pb686):
  B5a1 FINDING (not a pass): the literal check (a): number of reads of a never-written byte, the distinct instructions and the first addresses
  B5a2 (a2) no read of a never-written byte happens while 61h bit 2 or bit 3 is clear (a check enabled)                           RED: -DBUG_NO_P61_CLEAR (checks armed from power-on in the model)
  B5a3 every literal violation of (a) is made with both checks off (the finding is the known by-design set)                         RED: -DBUG_NO_P61_CLEAR
  B5b1 at the first write to 61h that enables a check (the arming), every byte of base memory (0 to 9FFFFh) and of the sized extended memory (1 MB to the top) has been written
                                                                                                                               RED: model drops the writes to one 64 KB chunk; RED: the model arms at checkpoint 08h
  B5b2 no byte of the checked ranges is written for the FIRST time after the arming write, up to INT 19h                         RED: model arms at checkpoint 08h
  B5c  controls: the model can see what it claims to: the trace saw the .ram1 reads and the probe reads (a1 > 0), the arming write exists, and the sized top equals the RAM bank size
M15 B5-EXT (contracts section 20 bullet 1; ledger finding PARCLN-1), the 61h writers added after B5: B3 b3_arm and PARCLN pm87.par (names from the symbol map):
  B5d1 neither runs during POST before the arming write                                                    RED: the model CALLs b3_arm at memtest_post
  B5d2 every enabling 61h write before INT 19h comes from one POST site (the arming one)
  B5e1 b3_arm after POST enables a check only with every checked byte written, no armed read of an unwritten byte   RED: the model drops a 64 KB chunk
  B5e2 an 87h move with a latch while the caller holds both checks off: no OUT 61h of the call enables a check     RED: tests/memmodel.py WIDE61 off (the shared
       default, IN 61h bits 0-3 read 0: the restore looks like an arming; PARCLN-1). This suite turns WIDE61 on; the shared default stays off (see memmodel.py)
  B5e3 the same with the checks as POST left them: the enables come back as found, every checked byte written
"""
import sys, collections, bisect
sys.path.insert(0, 'tests')
from harness import *
from memmodel import B1M, cmos_b1
import memmodel
memmodel.WIDE61[0] = True        # M15 B5-EXT: this suite judges port 61h writers that restore from a read, so it needs the AT readback (PARCLN-1; tests/memmodel.py)

tally = collections.Counter()
KIND = ['good']
def check(name, ok, msg=''):
    ok = bool(ok)
    if KIND[0] == 'good':
        tally['PASS' if ok else 'FAIL'] += 1
        print('PASS' if ok else 'FAIL', name, '|', str(msg)[:600])
    else:
        print('     (%s) %s' % ('holds' if ok else 'fails', name), '|', str(msg)[:200])
    return ok

BASE = 0xA0000

class TM(B1M):
    """B1M + a trace: a sequence number for every memory access and every write to port 61h; `written` per byte; reads of never-written bytes with the 61h state at the time."""
    def __init__(self, img, syms, cmos, ram_kb=3072, drop=None, early_at=None, inject_call=None, **k):
        self.seq, self.w61, self.first_w, self.rbw, self.written = 0, [], [], [], None
        self.w61pc, self.exec_at, self.inject_call, self.injected = [], {}, inject_call, False
        self.drop, self.early_at, self.early_done = drop, early_at, False
        super().__init__(img, syms, cmos, ram_kb=ram_kb, **k)
        self.top = 0x100000 + max(0, ram_kb - 1024) * 1024
        self.written = bytearray(self.top)
        self.keys = sorted((v, k) for k, v in syms.items() if v < 0x10000)
        self.kv = [v for v, _ in self.keys]
        self.armed_seq = None
        for lo, hi in ((0, BASE - 1), (0x100000, self.top - 1)):
            self.uc.hook_add(UC_HOOK_MEM_WRITE, self._w, None, lo, hi)
        # READ hooks cover everything except 0000:0C00-0FFF, the POST stack page (every pop there reads a word the matching push wrote). A Unicorn read hook on that page makes the
        # emulator host crash (access violation inside uc_emu_start, bisected: any hook range containing 0FF8h-0FFBh does it, with or without a register read in the callback).
        for lo, hi in ((0, 0xBFF), (0x1000, BASE - 1), (0x100000, self.top - 1)):
            self.uc.hook_add(UC_HOOK_MEM_READ, self._r, None, lo, hi)
        # M15 B5-EXT: the later port-61h writers (B3 b3_arm, PARCLN pm87.par), from the symbol map: the trace records when their code runs
        for n in WRITERS:
            if n in syms:
                a = 0xF0000 + syms[n]
                self.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud, n=n: self.exec_at.setdefault(n, []).append(self.seq), None, a, a)
        if inject_call:                                         # RED (model): at the first execution of inject_call[0], the CPU is made to CALL inject_call[1] (a writer run early)
            a = 0xF0000 + syms[inject_call[0]]
            def ic(uc, ad, sz, ud):
                if self.injected: return
                self.injected = True
                sp = (uc.reg_read(UC_X86_REG_SP) - 2) & 0xFFFF; ss = uc.reg_read(UC_X86_REG_SS)
                uc.mem_write((ss << 4) + sp, (ad - 0xF0000).to_bytes(2, 'little')); uc.reg_write(UC_X86_REG_SP, sp)
                uc.reg_write(UC_X86_REG_EIP, syms[inject_call[1]])
            self.uc.hook_add(UC_HOOK_CODE, ic, None, a, a)
    def pc(self):
        return (self.uc.reg_read(UC_X86_REG_CS) << 4) + self.uc.reg_read(UC_X86_REG_EIP)
    def sym(self, lin):
        if not 0xF0000 <= lin < 0x100000: return 'ram:%05X' % lin
        i = bisect.bisect_right(self.kv, lin - 0xF0000) - 1
        return '%s+%d' % (self.keys[i][1], lin - 0xF0000 - self.keys[i][0]) if i >= 0 else '?'
    def _w(self, uc, access, addr, size, value, ud):
        self.seq += 1
        if self.drop and self.drop[0] <= addr < self.drop[1]:
            return                                              # RED: the model "loses" the write (a chunk whose fill was skipped)
        w = self.written
        if 0 in w[addr:addr + size]:
            self.first_w.append(self.seq)
            w[addr:addr + size] = b'\1' * size
    def _r(self, uc, access, addr, size, value, ud):
        self.seq += 1
        if 0 in self.written[addr:addr + size]:
            self.rbw.append((self.seq, addr, size, self.pc(), self.p61w))
    def _out(self, uc, port, size, val, ud):
        if port == 0x61:
            self.w61.append((self.seq, val & 255)); self.w61pc.append(self.pc())
        if port == 0x80 and self.early_at is not None and (val & 255) == self.early_at and not self.early_done:
            self.early_done = True                              # RED: a model of an early arming: a write of 00h to port 61h at this checkpoint
            self.w61.append((self.seq, 0)); self.p61w = 0
        super()._out(uc, port, size, val, ud)

WRITERS = ('b3_arm', 'pm87.par')        # M15 B5-EXT (contracts section 20 bullet 1): the 61h writers added after B5 (B3, PARCLN)

def run_post(defs=(), ram_kb=3072, drop=None, early_at=None, inject_call=None):
    img, syms = build(tuple(defs), board='pb686')
    fin = 0xF0000 + syms['int19']
    m = TM(img, syms, cmos_b1(False), ram_kb=ram_kb, drop=drop, early_at=early_at, inject_call=inject_call)
    if 'BUG_NO_P61_CLEAR' in ' '.join(defs): m.p61w = 0        # power-on state of the model: both checks armed (the model's reset value); the RD1 write is what the RED removes
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    cs, ip = m.boot(fin, max_insn=150_000_000, max_resets=40)
    m.at = (cs << 4) + ip
    m.reached = m.at == fin
    return m

def evaluate(m, tag):
    """returns a dict of the verdicts; prints the finding"""
    r = {}
    top = m.top
    ext_kb = m.cmos[0x30] | m.cmos[0x31] << 8
    arm = next(((s, v) for s, v in m.w61 if v & 0x0C != 0x0C), None)
    # replay the 61h state at each read: p61 as of the last write before the read's sequence number
    ws = [s for s, _ in m.w61]
    def state(seq):
        i = bisect.bisect_right(ws, seq) - 1
        return m.w61[i][1] if i >= 0 else 0
    lit = m.rbw
    armed_reads = [x for x in lit if state(x[0]) & 0x0C != 0x0C]
    by_pc = collections.OrderedDict()
    for seq, a, sz, pc, _ in lit:
        by_pc.setdefault(pc, []).append(a)
    r['a1'] = len(lit)
    r['a2'] = not armed_reads
    r['a3'] = not armed_reads                                   # every literal violation was made with both checks off (the same set, stated for the finding)
    done = m.written
    unw_base = sum(1 for i in range(0, BASE) if not done[i])
    unw_ext = sum(1 for i in range(0x100000, top) if not done[i]) if top > 0x100000 else 0
    last_first = m.first_w[-1] if m.first_w else 0
    # (b): bytes written by the time of the arming write
    ok_b = None
    if arm:
        s_arm = arm[0]
        n_late = sum(1 for s in m.first_w if s > s_arm)
        r['b2'] = n_late == 0
        r['b1'] = n_late == 0 and unw_base == 0 and unw_ext == 0
        r['n_late'] = n_late
    else:
        r['b1'] = r['b2'] = False; r['n_late'] = None
    r.update(arm=arm, unw_base=unw_base, unw_ext=unw_ext, ext_kb=ext_kb, by_pc=by_pc, armed_reads=armed_reads)
    return r

def report(m, r, tag):
    print('B5a1 FINDING [%s] literal check (a): %d reads of a never-written byte in %d instruction(s); all made with port 61h bits 2 and 3 set (checks off): %s'
          % (tag, r['a1'], len(r['by_pc']), r['a2']))
    for pc, addrs in r['by_pc'].items():
        print('        at %s : %d read(s), first %s, last %s' % (m.sym(pc), len(addrs), ['%06X' % a for a in addrs[:3]], '%06X' % addrs[-1]))

def checks(m, r, tag):
    check('B5a2 [%s] no read of a never-written byte while a check is enabled (61h bit 2 or 3 clear)' % tag, r['a2'], 'armed reads %d, first %s' % (len(r['armed_reads']), [(hex(x[1]), m.sym(x[3])) for x in r['armed_reads'][:2]]))
    check('B5a3 [%s] every literal violation of (a) is made with both checks off' % tag, r['a3'], '')
    check('B5b1 [%s] at the arming write all of base memory 0-9FFFFh and the sized extended memory (%d KB, top %X) were written' % (tag, r['ext_kb'], m.top),
          r['b1'], 'unwritten at INT 19h: base %d, ext %d; first writes after the arming: %s; arming at seq %s value %s' % (r['unw_base'], r['unw_ext'], r['n_late'], r['arm'] and r['arm'][0], r['arm'] and hex(r['arm'][1])))
    check('B5b2 [%s] no byte of the checked ranges is first written after the arming write' % tag, r['b2'], 'late first writes: %s' % r['n_late'])
    return r

def ext_d(m, r):
    """B5d: when the later writers ran (trace seq) against POST's arming write; the sites (routines) of the enabling 61h writes before INT 19h"""
    arm = r['arm'][0] if r['arm'] else None
    early = {n: [x for x in m.exec_at.get(n, []) if arm is None or x <= arm] for n in WRITERS}
    early = {n: v for n, v in early.items() if v}
    sites = sorted({m.sym(pc).split('+')[0] for (sq, v), pc in zip(m.w61, m.w61pc) if v & 0x0C != 0x0C})
    return dict(early=early, sites=sites)

def unwritten(m):
    w = m.written
    return w[:BASE].count(0) + (w[0x100000:m.top].count(0) if m.top > 0x100000 else 0)

def ext_e(m):
    """B5e: after the cold POST of m: (1) b3_arm called; (2) INT 15h 87h with a latch at pm87 entry, the caller's 61h = both checks off; (3) the same with the checks as POST left them"""
    import test_m13_kbc as K13
    out = {}
    post61 = m.p61w & 0x0F                                      # 61h bits 0-3 as POST left them (before b3_arm, which arms both)
    n0, r0 = len(m.w61), len(m.rbw)
    m.call('b3_arm')
    ws = [v for sq, v in m.w61[n0:]]
    out['b3_en'] = [hex(v) for v in ws if v & 0x0C != 0x0C]
    out['b3_unw'] = unwritten(m)
    out['b3_armed_reads'] = len([x for x in m.rbw[r0:] if x[4] & 0x0C != 0x0C])
    a = 0xF0000 + m.syms['pm87']
    def lat(uc, ad, sz, ud):
        if getattr(m, 'want_latch', False): m.latch = True; m.want_latch = False
    m.uc.hook_add(UC_HOOK_CODE, lat, None, a, a)
    for tag, p61 in (('off', 0x0C), ('on', post61)):
        m.p61w = p61; m.latch = False; m.want_latch = True
        out[tag + '_before'] = p61
        k = len(m.w61); runs = len(m.exec_at.get('pm87.par', []))
        K13.go87(m)
        w = [v for sq, v in m.w61[k:]]
        if tag == 'off':
            out['par_ran'] = len(m.exec_at.get('pm87.par', [])) > runs; out['par_writes'] = w
        else:
            out['par_on_last'] = w[-1] if w else None; out['par_on_unw'] = unwritten(m)
    return out

def main():
    KIND[0] = 'good'
    m = run_post()
    r = evaluate(m, 'pb686')
    report(m, r, 'pb686')
    check('B5c1 POST reached INT 19h', m.reached, 'at %X' % m.at)
    check('B5c2 [pb686] controls: the trace saw the literal reads (a1 > 0), the arming write exists, the sized top equals the bank (CMOS 30h/31h = %d KB, bank 2048 KB)' % r['ext_kb'],
          r['a1'] > 0 and r['arm'] is not None and r['ext_kb'] == 2048, 'a1=%d arm=%s' % (r['a1'], r['arm']))
    checks(m, r, 'pb686')
    good_fail = tally['FAIL']
    missed = []
    def red(label, defs=(), **kw):
        KIND[0] = 'other'
        mm = run_post(defs, **kw)
        rr = evaluate(mm, label)
        out = {}
        for n in ('a2', 'b1', 'b2'):
            out[n] = rr[n]
        KIND[0] = 'good'
        return mm, rr, out
    # RED 1: no 61h clear at the start of POST (the M12 behaviour): the model's reset state has both checks armed, so POST's reads of unwritten bytes happen armed
    mm, rr, o = red('RED BUG_NO_P61_CLEAR', ('-DBUG_NO_P61_CLEAR',))
    c = not o['a2']
    print('PASS RED' if c else 'FAIL RED', '-DBUG_NO_P61_CLEAR', 'caught by B5a2 (armed reads of never-written bytes: %d)' % len(rr['armed_reads']))
    if not c: missed.append('BUG_NO_P61_CLEAR:B5a2')
    # RED 2: a 64 KB chunk of extended memory is never filled (the model drops its writes)
    mm, rr, o = red('RED drop chunk', (), drop=(0x120000, 0x130000))
    c = not o['b1']
    print('PASS RED' if c else 'FAIL RED', 'model drops the writes to 120000h-12FFFFh', 'caught by B5b1 (unwritten ext bytes at INT 19h: %d)' % rr['unw_ext'])
    if not c: missed.append('drop:B5b1')
    # RED 3: arming moved earlier: the model writes 00h to 61h at checkpoint 08h (during POST, before the memory is initialised)
    mm, rr, o = red('RED early arm', (), early_at=0x08)
    c = (not o['b1']) and (not o['b2'] or not o['a2'])
    print('PASS RED' if c else 'FAIL RED', 'model arms both checks at checkpoint 08h', 'caught by B5b1 (b1=%s) and B5b2/B5a2 (b2=%s a2=%s); arming at seq %s, late first writes %s' % (o['b1'], o['b2'], o['a2'], rr['arm'] and rr['arm'][0], rr['n_late']))
    if not c: missed.append('early arm:B5b1')
    # ---- M15 B5-EXT: the later 61h writers (b3_arm, pm87.par), on the GREEN trace m / r, and each check driven the other way
    KIND[0] = 'good'
    d = ext_d(m, r)
    check('B5d1 [pb686] B5-EXT: neither later writer (%s) runs during POST before the arming write (seq %s): runs seen %s' % (', '.join(WRITERS), r['arm'] and r['arm'][0], d['early']),
          all(n in m.syms for n in WRITERS) and not d['early'], d)
    check('B5d2 [pb686] B5-EXT: every write to 61h that enables a check before INT 19h is made by one POST site, the arming one (%s)' % d['sites'], len(d['sites']) == 1, d['sites'])
    e = ext_e(m)
    check('B5e1 [pb686] B5-EXT b3_arm after POST: it enables a check (%s) only with every checked byte written (unwritten %d), and no never-written byte is read while armed in the call (%d)' % (
          e['b3_en'], e['b3_unw'], e['b3_armed_reads']), e['b3_en'] and e['b3_unw'] == 0 and e['b3_armed_reads'] == 0, e)
    check('B5e2 [pb686] B5-EXT pm87.par: an 87h move with a latch, the caller holding both checks OFF (61h = %02X): .par ran %s, no OUT 61h of the call enables a check (writes %s)' % (
          e['off_before'], e['par_ran'], [hex(v) for v in e['par_writes']]), e['par_ran'] and e['par_writes'] and all(v & 0x0C == 0x0C for v in e['par_writes']), e)
    check('B5e3 [pb686] B5-EXT pm87.par: the same with the checks as POST left them (61h = %02X): the enables come back as found (last write %s), with every checked byte written (unwritten %d)' % (
          e['on_before'], e['par_on_last'], e['par_on_unw']), e['par_on_last'] is not None and e['par_on_last'] & 0x0C == e['on_before'] & 0x0C and e['par_on_unw'] == 0, e)
    # REDs of the extension
    KIND[0] = 'other'
    mm = run_post(inject_call=('memtest_post', 'b3_arm')); rr = evaluate(mm, 'inject'); dd = ext_d(mm, rr)
    c = bool(dd['early'])
    print('PASS RED' if c else 'FAIL RED', 'model calls b3_arm at memtest_post (the RAM test entry, before the arming)', 'caught by B5d1 (early runs %s)' % dd['early'])
    if not c: missed.append('inject b3_arm:B5d1')
    mm = run_post(drop=(0x120000, 0x130000)); ee = ext_e(mm)
    c = bool(ee['b3_en']) and ee['b3_unw'] > 0
    print('PASS RED' if c else 'FAIL RED', 'model drops the writes to 120000h-12FFFFh, then b3_arm', "caught by B5e1 (unwritten at b3_arm's arming: %d)" % ee['b3_unw'])
    if not c: missed.append('drop:B5e1')
    memmodel.WIDE61[0] = False
    try:
        mm = run_post(); ee = ext_e(mm)
    finally:
        memmodel.WIDE61[0] = True
    c = ee['par_ran'] and any(v & 0x0C != 0x0C for v in ee['par_writes'])
    print('PASS RED' if c else 'FAIL RED', 'PARCLN-1: the old port model (bits 0-3 of IN 61h read 0)', 'caught by B5e2: .par appears to arm a check the caller had off (writes %s); the old model could not see the restore, hence the widening' % [hex(v) for v in ee['par_writes']])
    if not c: missed.append('narrow61:B5e2')
    KIND[0] = 'good'
    print('RESULT good builds %d PASS, %d FAIL; REDs missed: %s' % (tally['PASS'], tally['FAIL'], missed or 'none'))
    return 1 if tally['FAIL'] or missed else 0

if __name__ == '__main__':
    sys.exit(main())
