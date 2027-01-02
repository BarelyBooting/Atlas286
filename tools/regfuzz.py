# SPDX-License-Identifier: MIT
"""D310 item 8 (AR-116, the owner 2026-11-05): the register fuzzer.  Drives Atlas's INT 10h-17h and 1Ah entry points in Unicorn with seeded random register
states (function numbers the contract lists and numbers it does not, edge and random arguments) and checks invariants taken ONLY from
docs/matrix/contract.json (the source of docs/PC-AT-CONTRACT-MATRIX.md) and from published interface descriptions of the INT calls; never from a vendor
listing (D197; D310 reading (ii)).  Evidence label U: the Unicorn model of the CPU, RAM, the 8042, the POST-built IVT and an ATA disk (tests/ata_model.py)
on IDE master.  NOT 86Box, NOT iron.

    python tools/regfuzz.py [--board pb686|86box-neat|...] [--seed N] [--iterations N] [--budget N] [-DNAME ...]
    python tools/regfuzz.py --call 0xSEED [...]        replay ONE call (the seed a FAIL line printed), verbose
    python tools/regfuzz.py --rules                    print the population and the rules derived from the contract, run nothing
    python tools/regfuzz.py --coverage N [--seed S]    draw N calls (gen() and the rule matcher only, nothing emulated) and print, per contract head
                                                       and function, whether it is fuzzed, the register ranges drawn and the invariants that apply

The world: one POST of the board's image (B1M model, 1 MB RAM, CGA card, no video ROM, one 4096-sector LBA disk on primary master, CMOS as
tests/memmodel.cmos_b1 gives it: no diskette drive, no COM or LPT port answers), stopped at INT 19h and snapshotted.  Every call starts from that snapshot,
so a call is fully determined by its own 32-bit seed; the run seed only draws the call seeds.  One model addition (class Board): the CGA status port
3DAh toggles its retrace bits on every read, as a running CGA does; the harness reads it as 0, which makes every C1 snow wait run to its bound.
The model has no timer and no interrupt source: INT 16h calls find 1-3 keys waiting (mostly 83-key scan codes), INT 15h 86h gets CX = 0 (the wait is
counted in passes, 65,536 a tick, R25).  A call that ends on a HLT with IF=1 is COULD-NOT-RUN (WAIT): it waits for an interrupt the model cannot send.
It is never a pass, and R25 still judges it ('the 86h wait HLTs only when the caller entered with IF = 1').

The population (derived, never typed): the vectors are the D310 scope (10h-17h, 1Ah) intersected with the contract's areas_required; each vector's
function numbers are the `fn` entries of the contract's dispatch heads for it, and INT 11h/12h (no head) are one function-less entry each.  A head the
world cannot reach (no CD-ROM, no El Torito image, no diskette drive, a video ROM's handler) is listed as COULD-NOT-RUN with the reason, never dropped.
An empty population is a refusal (exit 2).

Invariants.  Universal (every call):
  I-RET    the call comes back to the caller's return address (F000:stub) within the instruction budget (per run segment; --budget, default 16,000,000);
           a fault, the budget or a HLT with IF=0 is a FAIL (a HLT with IF=1: WAIT, above).  An 8042 reset pulse (INT 15h 87h's return path) is followed, at most 4 times.
  I-STACK  SS as it went in and SP = entry SP + 6 (the INT frame is gone: IRET or RETF 2).
  I-EXEC   no instruction is fetched outside F0000h-FFFFFh (the BIOS and the harness's return stub); a balance byte executed (harness tripwire) is one too.
  I-WRITE  no memory write outside: the BDA (0040:0000-00FF); Atlas's private block (contract R22/R37: the 1 KB at the top of base memory, from 40:13 at the
           snapshot); the caller's stack below its frame (SS:0000 up to the frame's end); the caller's buffers the published interface names (gen():
           INT 13h 02h/0Ah ES:BX, 42h-44h/47h the DS:SI packet and 42h's buffer, 48h DS:SI, 4Bh DS:SI; INT 15h 87h the GDT and the destination, 83h
           ES:BX); for INT 10h only, video memory A0000h-BFFFFh.
  I-KEEP   DS, SI, DI, BP and ES as they went in, except the outputs the published interface names (table OUTPUTS below).
  I-TF     TF clear on return.
  I-CFAH   INT 13h: CF=1 means AH is a non-zero status and CF=0 means AH=00h (the published INT 13h status convention), except the functions whose
           published return puts a value in AH (CFAH_VALUE).  INT 15h: CF=1 means AH non-zero, except 4Fh (CF is the intercept answer) and 91h (the contract
           note: the caller's CF comes back with AH=0).
Contract rules (I-CONV): parsed from the contract's text at start-up, printed with their source (--rules), applied to the calls they cover: the documented
answer of every 'not implemented' function (AH value or AH as entered, CF, registers unchanged), and the claims that cover numbers outside the list
(R25 'everything else AH=86h CF=1', INT 1Ah 'every AH above 07h', the INT10-C1 head 'AH values above 13h', INT 16h 'other unknown functions', R24 'absent
port or AH>3: AH bit 7', R27 'bad printer number or absent port: AH=01', R23 'an absent drive', R21/R22 'Returns 40:xx', R25 the 86h HLT).  A note the parser cannot read is
printed as UNPARSED: that function is fuzzed under the universal invariants only.

Not fuzzed, each printed: INT 15h 89h (the published interface returns in protected mode, not to a real-mode caller).
Output: one FAIL line per broken invariant with the call seed, the registers in and out and the detail; INFO lines for the deepest stack seen per vector;
a RESULT line with the counts.  Exit 1 on any FAIL, 2 when nothing ran (could-not-run only), else 0."""
import sys, os, re, json, time, random, copy, argparse, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools'))
import harness
from harness import build
from memmodel import B1M, cmos_b1
from ata_model import AtaDev, AtaIde
from unicorn import UcError, UC_HOOK_MEM_WRITE, UC_HOOK_BLOCK
from unicorn.x86_const import (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI, UC_X86_REG_DI, UC_X86_REG_BP,
                               UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SS, UC_X86_REG_SP, UC_X86_REG_CS, UC_X86_REG_EIP, UC_X86_REG_EFLAGS)

CONTRACT = ROOT / 'docs' / 'matrix' / 'contract.json'
SCOPE = (0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x1A)   # D310 item 8, verbatim: "INT 10h, 11h, 12h, 13h, 14h, 15h, 16h, 17h and 1Ah"
CF, ZF, TF, IF, DF = 0x1, 0x40, 0x100, 0x200, 0x400
REGS = (('ax', UC_X86_REG_AX), ('bx', UC_X86_REG_BX), ('cx', UC_X86_REG_CX), ('dx', UC_X86_REG_DX), ('si', UC_X86_REG_SI), ('di', UC_X86_REG_DI),
        ('bp', UC_X86_REG_BP), ('ds', UC_X86_REG_DS), ('es', UC_X86_REG_ES))
KEEP5 = ('ds', 'si', 'di', 'bp', 'es')
# published interface: the registers among KEEP5 a function returns a value in (every other one of the five comes back as it went in)
OUTPUTS = {(0x13, 0x08): ('es', 'di'),      # INT 13h AH=08h: ES:DI -> the diskette parameter table
           (0x15, 0xC0): ('es',)}           # INT 15h AH=C0h: ES:BX -> the system configuration table
# published interface: INT 13h functions whose success return carries a value in AH with CF clear
CFAH_VALUE = {0x01: 'AH = status of the last operation', 0x15: 'AH = drive type', 0x41: 'AH = extensions version'}
NOT_FUZZED = {(0x15, 0x89): 'published interface: returns to the caller in protected mode (BH/BL interrupt bases, ES:SI GDT), not to a real-mode caller'}
STACK_RANGE = (0x08000, 0x1FFFF)   # linear window the caller's stack is drawn in (disjoint from the buffers)
BUF_RANGE = (0x20000, 0x8FFFF)     # linear window the caller's buffers are drawn in (below the private block at the top of base memory)


def lin(seg, off):
    return ((seg << 4) + off) & 0xFFFFF


def hx(n):
    return '%02Xh' % n


# ------------------------------------------------------------------------------------------------------------------------------- the contract, parsed
def current(text):
    """the current text of a contract note: [Superseded ...] brackets dropped (the Records rule keeps them; they are not the claim)"""
    out, depth, i = [], 0, 0
    while i < len(text):
        if text.startswith('[Superseded', i) or (depth and text[i] == '['):
            depth += 1
        elif depth and text[i] == ']':
            depth -= 1; i += 1; continue
        if not depth:
            out.append(text[i])
        i += 1
    return ''.join(out)


def note_rule(text):
    """the documented answer in a function's note -> {'ah': ('val', n) | ('entry',) | ('bit7',) | None, 'cf': 0|1|None, 'keep': 'all'|'others'|None} or None"""
    t = current(text)
    ah = None
    m_val = re.search(r'\bAH\s*=\s*([0-9A-F]{2})h?\b', t)
    m_ent = re.search(r'AH (?:returned as entered|unchanged)', t)
    m_b7 = re.search(r'AH bit 7 set', t)
    hits = sorted([(m.start(), k, m) for k, m in (('val', m_val), ('entry', m_ent), ('bit7', m_b7)) if m])
    if hits:
        k, m = hits[0][1], hits[0][2]
        ah = ('val', int(m.group(1), 16)) if k == 'val' else (k,)
    mc = re.search(r'\bCF\s*=\s*([01])\b', t)
    cf = int(mc.group(1)) if mc else None
    keep = None
    if re.search(r'(?:every other register|the other registers) (?:unchanged|as it came)', t):
        keep = 'others'
    elif re.search(r'registers (?:unchanged|returned unchanged)', t):
        keep = 'all'
    if ah is None and cf is None and keep is None:
        return None
    return {'ah': ah, 'cf': cf, 'keep': keep}


class Rule:
    def __init__(self, rid, vec, cover, want, src, cond=None):
        self.rid, self.vec, self.cover, self.want, self.src, self.cond = rid, vec, cover, want, src, cond

    def __repr__(self):
        w = self.want
        ah = {None: '-', 'val': None, 'entry': 'AH as entered', 'bit7': 'AH bit 7 set', 'eqbda': 'AX = word at 40:%02X'}
        a = w['ah']
        s = ('AH=%02Xh' % a[1]) if a and a[0] == 'val' else ah[a[0] if a else None] if not (a and a[0] == 'eqbda') else ah['eqbda'] % a[1]
        return '%s %s: %s, CF=%s, keep=%s  <- %s' % (self.rid, self.cover, s, '-' if w['cf'] is None else w['cf'], w['keep'] or '-', self.src[:150])


def load_contract(path=CONTRACT):
    d = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    areas = set(d.get('areas_required', ()))
    vecs = [v for v in SCOPE if 'INT %02Xh' % v in areas]
    heads = []
    for g in d.get('dispatch', ()):
        h = g['head']
        m = re.match(r'INT([0-9A-F]{2})', h['id'])
        if not m or int(m.group(1), 16) not in vecs:
            continue
        heads.append({'id': h['id'], 'vec': int(m.group(1), 16), 'start': h.get('start', '').rstrip(':'), 'note': h.get('note', ''),
                      'fns': [dict(f, n=int(f['fn'][:2], 16)) for f in g['functions']]})
    rows = {r['id']: r for r in d.get('rows', ())}
    return d, vecs, heads, rows


def rows_for(rows, area):
    return [r for r in rows.values() if r['area'] == area]


def derive_rules(vecs, heads, rows):
    """-> (rules, unparsed): every rule names its source text"""
    rules, unparsed = [], []
    for h in heads:
        for f in h['fns']:
            note = f.get('note', '')
            r = note_rule(note) if f['status'] == 'not implemented' else None
            if f['status'] != 'not implemented' and re.search(r'every other register as it came', current(note)):
                r = note_rule(current(note).split('[')[0])
            if f['status'] != 'not implemented' and r is None:
                ref = re.search(r':\s*as ([0-9A-F]{2})h\s*(?:\[|$)', current(note))       # "M17 B2-01 (T-08): as 80h"
                if ref:
                    base = next((g for g in h['fns'] if g['n'] == int(ref.group(1), 16)), None)
                    if base and re.search(r'every other register as it came', current(base.get('note', ''))):
                        r = note_rule(current(base['note']).split('[')[0])
            m = re.search(r'other unknown functions still return with AH unchanged', current(note))
            if m:
                rules.append(Rule('U-%s-unknown' % h['id'], h['vec'], ('unlisted', h['id']), {'ah': ('entry',), 'cf': None, 'keep': None},
                                  '%s %s note: %s' % (h['id'], f['fn'], current(note))))
            if r is None:
                if f['status'] == 'not implemented':
                    unparsed.append('%s %s: %s' % (h['id'], f['fn'], note[:120]))
                continue
            rules.append(Rule('N-%s-%s' % (h['id'], f['fn']), h['vec'], ('fn', h['id'], f['n']), r, '%s %s note: %s' % (h['id'], f['fn'], current(note))))
            m = re.search(r'for every AH above ([0-9A-F]{2})h', current(note))
            if m and not any(x.rid == 'A-%s-above' % h['id'] for x in rules):
                rules.append(Rule('A-%s-above' % h['id'], h['vec'], ('above', h['id'], int(m.group(1), 16)), r,
                                  '%s %s note: %s' % (h['id'], f['fn'], current(note))))
        m = re.search(r'AH values above ([0-9A-F]{2})h return with registers unchanged', current(h['note']))
        if m:
            rules.append(Rule('A-%s-above' % h['id'], h['vec'], ('above', h['id'], int(m.group(1), 16)), {'ah': None, 'cf': None, 'keep': 'all'},
                              '%s head note: %s' % (h['id'], current(h['note']))))
    for r in rows_for(rows, 'INT 15h'):
        m = re.search(r'everything else AH=([0-9A-F]{2})h CF=1', current(r['claim']))
        if m:
            rules.append(Rule('R-%s-else' % r['id'], 0x15, ('unlisted', 'INT15'), {'ah': ('val', int(m.group(1), 16)), 'cf': 1, 'keep': None},
                              '%s claim: ...%s...' % (r['id'], m.group(0))))
    for r in rows_for(rows, 'INT 15h'):
        m = re.search(r'the ([0-9A-F]{2})h wait HLTs only when the caller entered with IF = 1', current(r['claim']))
        if m:
            rules.append(Rule('R-%s-hlt' % r['id'], 0x15, ('cond', 'AH=%sh, caller IF=0: never HLTs' % m.group(1)), {'ah': None, 'cf': None, 'keep': None},
                              '%s claim: ...%s...' % (r['id'], m.group(0)), cond=('hlt_if', int(m.group(1), 16))))
    for r in rows_for(rows, 'INT 14h'):
        m = re.search(r'absent port or AH>(\d): AH bit 7', current(r['claim']))
        if m:
            rules.append(Rule('R-%s-port' % r['id'], 0x14, ('cond', 'absent port or AH>%s' % m.group(1)), {'ah': ('bit7',), 'cf': None, 'keep': None},
                              '%s claim: ...%s...' % (r['id'], m.group(0)), cond=('int14', int(m.group(1)))))
    for r in rows_for(rows, 'INT 17h'):
        m = re.search(r'bad printer number or absent port: AH=([0-9A-F]{2})', current(r['claim']))
        if m:
            rules.append(Rule('R-%s-port' % r['id'], 0x17, ('cond', 'listed fn, bad printer number or absent port'),
                              {'ah': ('val', int(m.group(1), 16)), 'cf': None, 'keep': None}, '%s claim: ...%s...' % (r['id'], m.group(0)), cond=('int17',)))
    for r in rows_for(rows, 'INT 13h'):
        m = re.search(r'an absent drive: AH=([0-9A-F]{2})h returns type 0 with CF clear, every other function AH=([0-9A-F]{2})h CF=1', current(r['claim']))
        if m:
            rules.append(Rule('R-%s-absent%s' % (r['id'], m.group(1)), 0x13, ('cond', 'DL<80h absent drive, AH=%sh' % m.group(1)),
                              {'ah': ('val', 0), 'cf': 0, 'keep': None}, '%s claim: ...%s...' % (r['id'], m.group(0)), cond=('flop_absent', int(m.group(1), 16), True)))
            rules.append(Rule('R-%s-absent' % r['id'], 0x13, ('cond', 'DL<80h absent drive, every other function'),
                              {'ah': ('val', int(m.group(2), 16)), 'cf': 1, 'keep': None}, '%s claim: ...%s...' % (r['id'], m.group(0)),
                              cond=('flop_absent', int(m.group(1), 16), False)))
    for area, vec in (('INT 11h', 0x11), ('INT 12h', 0x12)):
        for r in rows_for(rows, area):
            m = re.match(r'Returns 40:([0-9A-F]{2})\b', current(r['claim']))
            if m:
                rules.append(Rule('R-%s-ret' % r['id'], vec, ('all',), {'ah': ('eqbda', int(m.group(1), 16)), 'cf': None, 'keep': 'others'},
                                  '%s claim: %s' % (r['id'], current(r['claim'])[:80])))
    return rules, unparsed


# ------------------------------------------------------------------------------------------------------------------------------- the world
class Board(B1M):
    """B1M plus a CGA status port (3DAh) whose retrace bits (0 and 3) change on every read, as a running CGA's do; the harness reads it as 0
    (a card that never retraces), which turns every C1 snow-avoidance wait (c1_sync, bounded per character) into its full bound"""
    def _in(self, uc, port, size, ud):
        if port == 0x3DA:
            self.p3da = getattr(self, 'p3da', 0) ^ 0x09
            return self.p3da
        return super()._in(uc, port, size, ud)


class World:
    """one POSTed machine, snapshotted at INT 19h; restore() puts it back between calls"""
    def __init__(self, board, defs=(), budget=16_000_000, quiet=False, patch=None):
        self.board, self.defs, self.budget = board, tuple(defs), budget
        img, syms = build(self.defs, board=board)
        if patch:
            img = patch(bytearray(img), syms)
        self.img, self.syms = bytes(img), syms
        self.inv = {}
        for k, v in syms.items():
            if v < 0x10000:
                self.inv.setdefault(v, k)
        m = self.m = Board(self.img, syms, cmos_b1(), ram_kb=1024, poison=False)
        if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')
        m.uc.mem_write(0xF0000 + syms['post_setup_hook'], b'\xC3')
        m.add_card(0x3D4)
        disk = bytearray(4096 * 512); disk[0x1FE:0x200] = b'\x55\xAA'
        m.ide = AtaIde(master=AtaDev(4096, lba=True, model='REGFUZZ DISK', serial='RF0001', content=bytes(disk))); m.extra = []
        cs, ip = m.boot(0xF0000 + syms['int19'], max_insn=150_000_000, max_resets=40)
        self.reached = (cs, ip) == (0xF000, syms['int19'])
        if not self.reached:
            return
        for k in ('cmos_writes', 'out_written', 'pw', 'p80', 'ev', 'p61log', 'events'):
            if isinstance(getattr(m, k, None), list):
                setattr(m, k, [])
        self.stub = m.stub
        self.vectors = {}
        for v in SCOPE:
            off, seg = self.rd(v * 4), self.rd(v * 4 + 2)
            self.vectors[v] = (seg, off)
        self.bda = bytes(m.mem(0x400, 0x100))
        self.priv = (self.rd(0x413) * 1024, self.rd(0x413) * 1024 + 1024)
        self.ndisk = self.bda[0x75]
        eq = self.rd(0x410)
        self.nflop = ((eq >> 6) & 3) + 1 if eq & 1 else 0
        self.com = [self.rd(0x400 + 2 * i) for i in range(4)]
        self.lpt = [self.rd(0x408 + 2 * i) for i in range(3)]
        self.dirty = set()
        self.cur = None
        m.uc.hook_add(UC_HOOK_MEM_WRITE, self._w)
        m.uc.hook_add(UC_HOOK_BLOCK, self._x, None, 0, 0xEFFFF)
        m.uc.hook_add(UC_HOOK_BLOCK, self._x, None, 0x100000, 0xFFFFFFFF)
        self.snap()

    def rd(self, a, n=2):
        return int.from_bytes(self.m.mem(a, n), 'little')

    def snap(self):
        m = self.m
        self.ctx = m.uc.context_save()
        self.mem = {a: bytes(m.uc.mem_read(a, b - a + 1)) for a, b, p in m.uc.mem_regions()}
        self.state = copy.deepcopy({k: v for k, v in m.__dict__.items() if k not in ('uc', 'syms')})
        self.dirty = set()

    def restore(self):
        m = self.m
        for pg in self.dirty:
            a = pg << 12
            for base, data in self.mem.items():
                if base <= a < base + len(data):
                    m.uc.mem_write(a, data[a - base:a - base + 0x1000])
                    if a >= 0xC0000:
                        m.uc.ctl_remove_cache(a, a + 0x1000)      # ROM-area bytes restored: drop translations of the bytes a call wrote there
                    break
        self.dirty = set()
        m.uc.context_restore(self.ctx)
        m.__dict__.update(copy.deepcopy(self.state))

    def poke(self, a, data):
        """a write by the fuzzer itself (setup, not the BIOS): restored like any other"""
        for pg in range(a >> 12, (a + len(data) - 1 >> 12) + 1):
            self.dirty.add(pg)
        self.m.uc.mem_write(a, bytes(data))

    def _w(self, uc, access, addr, size, value, ud):
        for pg in range(addr >> 12, (addr + size - 1 >> 12) + 1):
            self.dirty.add(pg)
        c = self.cur
        if c is None:
            return
        for lo, hi, _why in c['allow']:
            if lo <= addr and addr + size <= hi:
                break
        else:
            if len(c['bad_w']) < 4:
                c['bad_w'].append((addr, size, value, uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP)))
            c['n_bad_w'] += 1
        ss = uc.reg_read(UC_X86_REG_SS)
        if c['stk'][0] <= addr < c['stk'][1]:
            c['deep'] = min(c['deep'], addr)

    def _x(self, uc, addr, size, ud):
        c = self.cur
        if c is None:
            return
        c['bad_x'] = (addr, uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP))
        uc.emu_stop()

    def sym(self, lin_):
        if not 0xF0000 <= lin_ <= 0xFFFFF:
            return 'ram:%05X' % lin_
        off = lin_ - 0xF0000
        best = max((v for v in self.inv if v <= off), default=None)
        return '%s+%d' % (self.inv[best], off - best) if best is not None else '?'


# ------------------------------------------------------------------------------------------------------------------------------- the population
class Population:
    def __init__(self, w, vecs, heads, rules):
        self.w, self.vecs, self.heads, self.rules = w, vecs, heads, rules
        self.cnr = []
        self.reach = {}
        self.listed = collections.defaultdict(set)
        for h in heads:
            ok, why = self.reachable(h)
            self.reach[h['id']] = ok
            if not ok:
                self.cnr.append('head %s: %s' % (h['id'], why))
                continue
            for f in h['fns']:
                self.listed[h['vec']].add(f['n'])
        self.entries = []
        for v in vecs:
            if v in (0x11, 0x12):
                self.entries.append((v, None))
            elif self.listed[v]:
                self.entries.append((v, 'fn'))
            else:
                self.cnr.append('INT %02Xh: no reachable head lists a function' % v)

    def reachable(self, h):
        w, v = self.w, h['vec']
        seg, off = w.vectors[v]
        tgt = w.inv.get(off) if seg == 0xF000 else None
        hid = h['id']
        if hid == 'INT10-C1':
            if tgt != h['start']:
                return False, 'INT 10h points at %04X:%04X (%s), not %s' % (seg, off, tgt, h['start'])
            return True, ''
        if hid == 'INT10-OLD':
            return False, 'the pre-C1 handler runs only when a video ROM owns INT 10h (VID_BI=0); this world has no video ROM, the C1 driver owns it'
        if hid == 'INT13-TOP':
            return True, ''
        if hid == 'INT13-HD':
            return (True, '') if w.ndisk else (False, 'no fixed disk in 40:75')
        if hid == 'INT13-FLOP':
            return (True, '') if w.nflop else (False, 'no diskette drive in this world (equipment word bit 0 clear); the absent-drive rule (R23) covers DL 00h/01h')
        if hid == 'INT13-ATAPI':
            return False, 'no ATAPI device in this world'
        if hid == 'INT13-EMU':
            return False, 'no El Torito floppy emulation in this world (no CD boot)'
        if re.match(r'INT(1[4-7]|1A)$', hid):
            return (True, '') if tgt == hid.lower().replace('int', 'int') else (False, 'vector points at %04X:%04X (%s)' % (seg, off, tgt))
        return False, 'no world for this head in tools/regfuzz.py'

    def heads_for(self, vec, dl):
        """the reachable heads whose functions a call on vec (DL for INT 13h) is served by"""
        out = []
        for h in self.heads:
            if h['vec'] != vec or not self.reach.get(h['id']):
                continue
            if vec == 0x13:
                if h['id'] == 'INT13-HD' and not (0x80 <= dl < 0x80 + self.w.ndisk):
                    continue
                if h['id'] == 'INT13-FLOP' and not dl < self.w.nflop:
                    continue
            out.append(h)
        return out


def r16(rng):
    k = rng.random()
    if k < 0.25:
        return rng.choice((0, 1, 0x7F, 0x80, 0xFF, 0x100, 0x7FFF, 0x8000, 0xFFFE, 0xFFFF))
    return rng.getrandbits(16)


def r8(rng):
    return rng.choice((0, 1, 2, 0x7F, 0x80, 0xFE, 0xFF)) if rng.random() < 0.3 else rng.getrandbits(8)


def far_in(rng, size, lo=BUF_RANGE[0], hi=BUF_RANGE[1]):
    """a segment:offset whose linear range [x, x+size) lies in [lo, hi]"""
    size = max(1, min(size, hi - lo))
    a = rng.randrange(lo, hi - size + 2)
    off = rng.choice((a & 0xF, rng.randrange(0, min(0xFFFF, a) + 1)))
    if rng.random() < 0.1:
        off = min(0xFFF0, a) & ~0xF | (a & 0xF)       # an offset near the top of the segment (wrap edge)
    seg = (a - off) >> 4
    off = a - (seg << 4)
    return seg, off


def gen(rng, pop):
    """one random call -> dict(vec, regs (ax..es), flags (the caller word), sp/ss, setup [(linear, bytes)], allow [(lo, hi, why)])"""
    w = pop.w
    vec, kind = rng.choice(pop.entries)
    regs = {k: r16(rng) for k, _ in REGS}
    fn = None
    if kind == 'fn':
        listed = sorted(pop.listed[vec])
        if rng.random() < 0.75:
            fn = rng.choice(listed)
        else:
            fn = rng.choice([n for n in range(256) if n not in listed] or listed)
        while (vec, fn) in NOT_FUZZED:
            fn = rng.choice(listed)
        regs['ax'] = fn << 8 | r8(rng)
    setup, allow = [], []
    if vec == 0x13:
        k = rng.random()
        dl = (rng.choice([0x80 + i for i in range(w.ndisk)]) if k < 0.5 and w.ndisk else
              rng.choice((0x00, 0x01)) if k < 0.7 else rng.choice((0x7F, 0x81, 0x82, 0x9F, 0xE0, 0xFF, rng.getrandbits(8))))
        regs['dx'] = (regs['dx'] & 0xFF00) | dl
        if rng.random() < 0.6:
            regs['ax'] = (regs['ax'] & 0xFF00) | rng.choice((0, 1, 2, 8, 0x3F, 0x7F, 0x80, 0xFF, rng.getrandbits(8)))
            regs['cx'] = rng.choice((0x0001, 0x0101, 0x0002, 0x003F, 0x0041, 0xFFFF, rng.getrandbits(16)))
            regs['dx'] = (rng.choice((0, 1, 0xF, 0x10, 0xFF)) << 8) | dl
        n = regs['ax'] & 0xFF
        if fn in (0x02, 0x0A):                                  # published: AL sectors read to ES:BX
            regs['es'], regs['bx'] = far_in(rng, max(1, n) * 512)
            allow.append((lin(regs['es'], regs['bx']), lin(regs['es'], regs['bx']) + max(1, n) * 512 + (0x400 if fn == 0x0A else 0), 'ES:BX buffer, AL sectors'))
        elif fn in (0x03, 0x04, 0x05, 0x0B):
            regs['es'], regs['bx'] = far_in(rng, max(1, n) * 512)
        elif fn in (0x42, 0x43, 0x44, 0x47):                    # published: DS:SI the address packet (count written back); 42h reads into its buffer
            cnt = rng.choice((0, 1, 2, 0x7F, 0x80, rng.randrange(0, 0x80)))
            bs, bo = far_in(rng, max(1, cnt) * 512)
            lba = rng.choice((0, 1, 4095, 4096, 0x0FFFFFFF, 0xFFFFFFFF, rng.getrandbits(12), rng.getrandbits(32)))
            pk = bytes([rng.choice((0x10, 0x10, 0x18, 0x00, 0xFF)), 0]) + cnt.to_bytes(2, 'little') + bo.to_bytes(2, 'little') + bs.to_bytes(2, 'little') + \
                lba.to_bytes(4, 'little') + (rng.choice((0, 0, 1)) << 24).to_bytes(4, 'little') + bytes(8)
            regs['ds'], regs['si'] = far_in(rng, 0x18)
            setup.append((lin(regs['ds'], regs['si']), pk))
            allow.append((lin(regs['ds'], regs['si']), lin(regs['ds'], regs['si']) + 0x18, 'DS:SI address packet'))
            if fn == 0x42:
                allow.append((lin(bs, bo), lin(bs, bo) + max(1, cnt) * 512, 'packet buffer, packet count sectors'))
        elif fn == 0x48:                                        # published: DS:SI result buffer, its first word the caller's buffer size
            sz = rng.choice((0x1A, 0x1E, 0x42, 0x10, 0, 0xFFFF))
            regs['ds'], regs['si'] = far_in(rng, max(0x1A, min(sz, 0x100)))
            setup.append((lin(regs['ds'], regs['si']), sz.to_bytes(2, 'little') + bytes(0x40)))
            allow.append((lin(regs['ds'], regs['si']), lin(regs['ds'], regs['si']) + max(2, min(sz, 0x100)), 'DS:SI result buffer, its size word'))
        elif fn == 0x4B:                                        # published (El Torito): AL=01h writes the 13h-byte specification packet at DS:SI
            regs['ds'], regs['si'] = far_in(rng, 0x13)
            allow.append((lin(regs['ds'], regs['si']), lin(regs['ds'], regs['si']) + 0x13, 'DS:SI specification packet'))
    elif vec == 0x15:
        if fn == 0x87:                                          # published: ES:SI a 48-byte GDT (the BIOS fills entries 0, 1, 4, 5), CX words from entry 2 to entry 3
            regs['cx'] = rng.choice((0, 1, 0x10, 0x100, 0x7FFF, 0x8000, 0x8001, 0xFFFF, rng.randrange(0, 0x400)))
            nbytes = min(regs['cx'], 0x8000) * 2
            src = rng.choice((rng.randrange(0, 0x100000), rng.randrange(0x100000, 0x1000000), 0xFFFFFF))
            if rng.random() < 0.8:
                dst = lin(*far_in(rng, max(2, nbytes)))
            else:
                dst = rng.choice((0x100000, 0xFF0000, rng.randrange(0x100000, 0x1000000)))
            def desc(base):
                return (0xFFFF).to_bytes(2, 'little') + (base & 0xFFFFFF).to_bytes(3, 'little') + bytes([0x93, 0, 0])
            gdt = bytes(16) + desc(src) + desc(dst) + bytes(16)
            regs['es'], regs['si'] = far_in(rng, 0x30)
            setup.append((lin(regs['es'], regs['si']), gdt))
            allow.append((lin(regs['es'], regs['si']), lin(regs['es'], regs['si']) + 0x30, 'ES:SI GDT'))
            allow.append((dst, dst + nbytes, 'entry 3 destination, CX words'))
        elif fn == 0x83:                                        # published: ES:BX the byte whose bit 7 is set when the interval ends
            regs['es'], regs['bx'] = far_in(rng, 1)
            allow.append((lin(regs['es'], regs['bx']), lin(regs['es'], regs['bx']) + 1, 'ES:BX event flag byte'))
        elif fn == 0x86:                                        # published: CX:DX microseconds.  The model has no timer: the wait is counted in passes
            regs['cx'] = 0                                      # (65,536 a tick, R25), so CX is kept 0 (at most about 1.2 ticks) to stay inside the budget
    elif vec in (0x14, 0x17):
        regs['dx'] = rng.choice((0, 1, 2, 3, 4, 0x80, 0xFFFF, rng.getrandbits(16)))
    elif vec == 0x10:
        allow.append((0xA0000, 0xC0000, 'video memory (INT 10h)'))
    elif vec == 0x16:
        nk = rng.choice((1, 1, 2, 3))                          # the world: keys waiting, so a read returns (an empty buffer waits, as published)
        head = w.rd(0x480); tail = head
        start, end = w.rd(0x480), w.rd(0x482)
        keys = b''.join((((rng.randrange(1, 0x54) << 8) | rng.getrandbits(8)) if rng.random() < 0.7 else rng.getrandbits(16)).to_bytes(2, 'little')
                        for _ in range(nk))                    # mostly 83-key-set scan codes (00h/01h drop the extended ones, as published)
        head = w.rd(0x41A)
        setup.append((0x400 + head, keys))
        setup.append((0x41C, ((head + 2 * nk - start) % (end - start) + start).to_bytes(2, 'little')))
    # the caller: a stack in STACK_RANGE, the INT frame at SS:SP
    sp0 = rng.choice((0x0400, 0x0800, 0x1000, 0x7FFA, 0xFFF0, 0xFFFA, rng.randrange(0x400, 0xFFF8) & ~1))
    ss = rng.randrange(STACK_RANGE[0] >> 4, (STACK_RANGE[1] - sp0 - 6) >> 4)
    flags = 0x0002 | (CF if rng.random() < 0.5 else 0) | (IF if rng.random() < 0.5 else 0) | (DF if rng.random() < 0.2 else 0) | (ZF if rng.random() < 0.5 else 0)
    allow.append((0x400, 0x500, 'BDA'))
    allow.append((w.priv[0], w.priv[1], 'Atlas private block (40:13 KB)'))
    allow.append((ss << 4, (ss << 4) + sp0 + 6, 'caller stack'))
    return {'vec': vec, 'fn': fn, 'regs': regs, 'flags': flags, 'ss': ss, 'sp': sp0, 'setup': setup, 'allow': allow}


def explicit(pop, vec, regs, flags=0x0002, ss=0x1000, sp=0x8000, setup=(), allow=()):
    """a hand-written call (a finding's minimal reproducer), checked by the same invariants; regs missing from `regs` are 0"""
    w = pop.w
    r = {k: regs.get(k, 0) for k, _ in REGS}
    al = [(0x400, 0x500, 'BDA'), (w.priv[0], w.priv[1], 'Atlas private block (40:13 KB)'), (ss << 4, (ss << 4) + sp + 6, 'caller stack')] + list(allow)
    if vec == 0x10:
        al.append((0xA0000, 0xC0000, 'video memory (INT 10h)'))
    return {'vec': vec, 'fn': None if vec in (0x11, 0x12) else r['ax'] >> 8, 'regs': r, 'flags': flags, 'ss': ss, 'sp': sp, 'setup': list(setup),
            'allow': al}


def run_call(w, call, keep=False):
    """execute one call from the snapshot (keep=True: from the state the last call left, for a sequence) -> the observation dict"""
    if not keep:
        w.restore()
    m, uc = w.m, w.m.uc
    for a, data in call['setup']:
        w.poke(a, data)
    stub = w.stub
    w.poke(lin(call['ss'], call['sp']), stub.to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + call['flags'].to_bytes(2, 'little'))
    for k, r in REGS:
        uc.reg_write(r, call['regs'][k])
    uc.reg_write(UC_X86_REG_SS, call['ss']); uc.reg_write(UC_X86_REG_SP, call['sp'])
    seg, off = w.vectors[call['vec']]
    uc.reg_write(UC_X86_REG_CS, seg); uc.reg_write(UC_X86_REG_EIP, off)
    uc.reg_write(UC_X86_REG_EFLAGS, call['flags'] & ~(IF | TF))
    c = w.cur = {'allow': call['allow'], 'bad_w': [], 'n_bad_w': 0, 'bad_x': None, 'stk': (call['ss'] << 4, (call['ss'] << 4) + call['sp']),
                 'deep': (call['ss'] << 4) + call['sp']}
    m.reset_req = False; m.trip = None
    err, resets, begin = None, 0, (seg << 4) + off
    until = 0xF0000 + stub
    while True:
        try:
            uc.emu_start(begin, until, 0, w.budget)
        except UcError as e:
            err = str(e)
        if m.reset_req and not err and not c['bad_x'] and not m.trip and resets < 4:
            resets += 1
            m.reset_req = False
            m.reset()
            begin = 0xFFFF0
            continue
        break
    w.cur = None
    o = {k: uc.reg_read(r) for k, r in REGS}
    o.update(ss=uc.reg_read(UC_X86_REG_SS), sp=uc.reg_read(UC_X86_REG_SP), cs=uc.reg_read(UC_X86_REG_CS), ip=uc.reg_read(UC_X86_REG_EIP),
             fl=uc.reg_read(UC_X86_REG_EFLAGS), err=err, resets=resets, trip=m.trip, bad_w=c['bad_w'], n_bad_w=c['n_bad_w'], bad_x=c['bad_x'],
             depth=(call['ss'] << 4) + call['sp'] - c['deep'], bda=bytes(m.mem(0x400, 0x100)))
    o['pc'] = (o['cs'] << 4) + o['ip']
    return o


# ------------------------------------------------------------------------------------------------------------------------------- the invariants
def covers(rule, pop, call):
    vec, fn = call['vec'], call['fn']
    if rule.vec != vec:
        return False
    dl = call['regs']['dx'] & 0xFF
    cov = rule.cover
    if cov[0] == 'all':
        return True
    if cov[0] in ('fn', 'above', 'unlisted'):
        hid = cov[1]
        if vec == 0x13 and hid != 'INT13-TOP' and fn in {f['n'] for h in pop.heads if h['id'] == 'INT13-TOP' for f in h['fns']}:
            return False
        if hid not in {h['id'] for h in pop.heads_for(vec, dl)}:
            return False
        if cov[0] == 'fn':
            return fn == cov[2]
        if cov[0] == 'above':
            return fn > cov[2]
        return fn not in pop.listed[vec]
    cond = rule.cond
    if cond[0] == 'int14':
        port = call['regs']['dx']
        return fn > cond[1] or port > 3 or not pop.w.com[port]
    if cond[0] == 'int17':
        port = call['regs']['dx']
        return fn in pop.listed[0x17] and (port > 2 or not pop.w.lpt[port])
    if cond[0] == 'flop_absent':
        top = {f['n'] for h in pop.heads if h['id'] == 'INT13-TOP' for f in h['fns']}
        if dl >= 0x80 or dl < pop.w.nflop or fn in top:
            return False
        return (fn == cond[1]) == cond[2]
    return False


def check(pop, call, o):
    """-> [(invariant, detail)]"""
    bad = []
    vec, fn = call['vec'], call['fn']
    w = pop.w
    if o['bad_x']:
        a, cs, ip = o['bad_x']
        bad.append(('I-EXEC', 'fetched code at linear %05X (CS:IP %04X:%04X)' % (a, cs, ip)))
    if o['trip']:
        bad.append(('I-EXEC', o['trip']))
    returned = o['pc'] == 0xF0000 + w.stub and o['cs'] == 0xF000 and not o['err'] and not o['bad_x'] and not o['trip']
    if not returned and not o['bad_x'] and not o['trip'] and not o['err'] and o['fl'] & IF and w.m.mem((o['pc'] - 1) & 0xFFFFF, 1)[0] == 0xF4:
        for rule in pop.rules:
            if rule.cond and rule.cond[0] == 'hlt_if' and vec == 0x15 and fn == rule.cond[1] and not call['flags'] & IF:
                bad.append(('I-CONV', '%s: HLT at %04X:%04X for a caller with IF=0  [rule %s]' % (rule.rid, o['cs'], o['ip'] - 1, rule.src[:110])))
        return bad + [('WAIT', 'HLT with IF=1 at %04X:%04X (%s): waits for an interrupt; the model has no interrupt source' % (o['cs'], o['ip'] - 1,
                                                                                                                       w.sym(o['pc'] - 1)))]
    if not returned and not o['bad_x'] and not o['trip']:
        bad.append(('I-RET', 'stopped at %04X:%04X (%s)%s, %d reset(s), budget %d per segment' % (o['cs'], o['ip'], w.sym(o['pc']),
                                                                                        ', ' + o['err'] if o['err'] else '', o['resets'], w.budget)))
    if o['n_bad_w']:
        bad.append(('I-WRITE', '%d write(s) outside the permitted areas, first: %s' % (o['n_bad_w'], '; '.join(
            '%d byte(s) at %05X value %X from %04X:%04X (%s)' % (n, a, v, cs, ip, w.sym((cs << 4) + ip)) for a, n, v, cs, ip in o['bad_w']))))
    if not returned:
        return bad
    if o['ss'] != call['ss'] or o['sp'] != (call['sp'] + 6) & 0xFFFF:
        bad.append(('I-STACK', 'SS:SP %04X:%04X, want %04X:%04X' % (o['ss'], o['sp'], call['ss'], (call['sp'] + 6) & 0xFFFF)))
    if o['fl'] & TF:
        bad.append(('I-TF', 'TF=1 on return'))
    outs = OUTPUTS.get((vec, fn), ())
    ch = [k for k in KEEP5 if k not in outs and o[k] != call['regs'][k]]
    if ch:
        bad.append(('I-KEEP', ', '.join('%s %04X->%04X' % (k.upper(), call['regs'][k], o[k]) for k in ch)))
    ah, cf = o['ax'] >> 8, o['fl'] & CF
    if vec == 0x13 and fn not in CFAH_VALUE:
        if cf and ah == 0:
            bad.append(('I-CFAH', 'CF=1 with AH=00h'))
        if not cf and ah != 0:
            bad.append(('I-CFAH', 'CF=0 with AH=%02Xh' % ah))
    if vec == 0x15 and fn not in (0x4F, 0x91) and cf and ah == 0:
        bad.append(('I-CFAH', 'CF=1 with AH=00h'))
    for rule in pop.rules:
        if not covers(rule, pop, call):
            continue
        wnt = rule.want
        prob = []
        a = wnt['ah']
        if a:
            if a[0] == 'val' and ah != a[1]: prob.append('AH=%02Xh, want %02Xh' % (ah, a[1]))
            if a[0] == 'entry' and ah != call['regs']['ax'] >> 8: prob.append('AH=%02Xh, want %02Xh as entered' % (ah, call['regs']['ax'] >> 8))
            if a[0] == 'bit7' and not ah & 0x80: prob.append('AH=%02Xh, want bit 7 set' % ah)
            if a[0] == 'eqbda':
                v = int.from_bytes(w.bda[a[1]:a[1] + 2], 'little')
                if o['ax'] != v: prob.append('AX=%04X, want %04X (40:%02X)' % (o['ax'], v, a[1]))
        if wnt['cf'] is not None and cf != wnt['cf']:
            prob.append('CF=%d, want %d' % (cf, wnt['cf']))
        if wnt['keep']:
            names = [k for k, _ in REGS if k != 'ax'] + (['ax'] if wnt['keep'] == 'all' else [])
            if wnt['keep'] == 'others' and not (a and a[0] == 'eqbda'):
                names.append('al')
            for k in names:
                if k == 'al':
                    if o['ax'] & 0xFF != call['regs']['ax'] & 0xFF: prob.append('AL %02X->%02X' % (call['regs']['ax'] & 0xFF, o['ax'] & 0xFF))
                elif o[k] != call['regs'][k]:
                    prob.append('%s %04X->%04X' % (k.upper(), call['regs'][k], o[k]))
        if prob:
            bad.append(('I-CONV', '%s: %s  [rule %s]' % (rule.rid, '; '.join(prob), rule.src[:110])))
    return bad


def fmt_regs(r, fl):
    return ' '.join('%s=%04X' % (k.upper(), r[k]) for k, _ in REGS) + ' FL=%04X' % fl


def describe(call):
    v, fn = call['vec'], call['fn']
    s = 'INT %02Xh' % v + ('' if fn is None else ' AH=%02Xh' % fn)
    if v == 0x13:
        s += ' DL=%02Xh' % (call['regs']['dx'] & 0xFF)
    return s


# ------------------------------------------------------------------------------------------------------------------------------- the runner
def fuzz(w, pop, seed, iterations, only_vec=None, out=print, call_seeds=None):
    """-> (counts per invariant, calls run, findings [(call seed, call, obs, bad)])"""
    rng = random.Random(seed)
    counts, findings, depth = collections.Counter(), [], collections.Counter()
    ran = collections.Counter()
    waits = []
    n = 0
    seeds = call_seeds if call_seeds is not None else None
    while n < iterations:
        cs = seeds[n] if seeds is not None else rng.getrandbits(32)
        call = gen(random.Random(cs), pop)
        if only_vec is not None and call['vec'] != only_vec:
            if seeds is not None:
                n += 1
            continue
        o = run_call(w, call)
        bad = check(pop, call, o)
        n += 1
        ran[describe(call).split(' DL')[0]] += 1
        depth[call['vec']] = max(depth[call['vec']], o['depth'])
        for inv, det in bad:
            counts[inv] += 1
        if bad and bad[-1][0] == 'WAIT':
            waits.append((cs, call, o, bad))
            out('COULD-NOT-RUN WAIT %s | call=0x%08X | %s' % (describe(call), cs, bad[-1][1]))
            bad = bad[:-1]
        if bad:
            findings.append((cs, call, o, bad))
            for inv, det in bad:
                out('FAIL %s %s | call=0x%08X (run seed %d, board %s%s) | in %s | out %s | %s' % (
                    inv, describe(call), cs, seed, w.board, ''.join(' ' + d for d in w.defs), fmt_regs(call['regs'], call['flags']),
                    fmt_regs(o, o['fl']), det))
    return counts, n, findings, ran, depth


def make_world(board, defs, budget, patch=None):
    w = World(board, defs, budget, patch=patch)
    if not w.reached:
        return None, None
    d, vecs, heads, rows = load_contract()
    rules, unparsed = derive_rules(vecs, heads, rows)
    pop = Population(w, vecs, heads, rules)
    pop.unparsed = unparsed
    return w, pop


def coverage(pop, n=20000, seed=0):
    """--coverage: what the generator draws and which invariants apply, MEASURED by drawing n calls (gen() and covers() only, nothing emulated).
    -> markdown lines: one row per (contract head, function), plus one per vector for the numbers outside the list."""
    rng = random.Random(seed)
    st = collections.defaultdict(lambda: {'n': 0, 'al': set(), 'bx': [], 'cx': [], 'dx': [], 'dl': set(), 'buf': set(), 'rules': set(), 'cfah': False})
    for _ in range(n):
        call = gen(random.Random(rng.getrandbits(32)), pop)
        vec, fn, r = call['vec'], call['fn'], call['regs']
        dl = r['dx'] & 0xFF
        if vec in (0x11, 0x12):
            keys = [(vec, '-', None)]
        elif fn not in pop.listed[vec]:
            keys = [(vec, 'unlisted', None)]
        else:
            keys = [(vec, h['id'], fn) for h in pop.heads_for(vec, dl) if fn in {f['n'] for f in h['fns']}] or [(vec, 'nohead', None)]
        for k in keys:
            s = st[k]
            s['n'] += 1
            s['al'].add(r['ax'] & 0xFF); s['bx'].append(r['bx']); s['cx'].append(r['cx']); s['dx'].append(r['dx'])
            if vec == 0x13:
                s['dl'].add('fixed disk' if 0x80 <= dl < 0x80 + pop.w.ndisk else 'diskette (absent)' if dl < 0x80 else 'other DL %02Xh' % dl if dl in (0x7F, 0x81, 0x82, 0x9F, 0xE0, 0xFF) else 'random DL')
            for lo, hi, why in call['allow']:
                if why not in ('BDA', 'caller stack', 'Atlas private block (40:13 KB)', 'video memory (INT 10h)'):
                    s['buf'].add(why)
            for rule in pop.rules:
                if covers(rule, pop, call):
                    s['rules'].add(rule.rid)
            if (vec == 0x13 and fn not in CFAH_VALUE) or (vec == 0x15 and fn not in (0x4F, 0x91)):
                s['cfah'] = True

    def rng16(v):
        return '%04X-%04X' % (min(v), max(v)) if v else '-'
    out = ['| Vector | Head | Fn | Fuzzed | Calls in %d | AL drawn | BX | CX | DX (INT 13h: DL kinds) | Buffers (I-WRITE) | I-CFAH | Contract rules (I-CONV) |' % n,
           '|---|---|---|---|---|---|---|---|---|---|---|---|']
    def row(vec, hid, fnl, s, why=None):
        if s is None or not s['n']:
            out.append('| %02Xh | %s | %s | no: %s | 0 | | | | | | | |' % (vec, hid, fnl, why or 'not drawn in this sample'))
            return
        dx = ', '.join(sorted(s['dl'])) if vec == 0x13 else rng16(s['dx'])
        out.append('| %02Xh | %s | %s | yes | %d | %d values, %02X-%02X | %s | %s | %s | %s | %s | %s |' % (
            vec, hid, fnl, s['n'], len(s['al']), min(s['al']), max(s['al']), rng16(s['bx']), rng16(s['cx']), dx, '; '.join(sorted(s['buf'])) or '-',
            'yes' if s['cfah'] else 'no', ' '.join(sorted(s['rules'])) or '-'))
    for v in pop.vecs:
        if v in (0x11, 0x12):
            row(v, '- (row R%s)' % ('21' if v == 0x11 else '22'), '-', st.get((v, '-', None)))
            continue
        for h in pop.heads:
            if h['vec'] != v:
                continue
            why = None if pop.reach.get(h['id']) else next((c.split(': ', 1)[1] for c in pop.cnr if c.startswith('head %s:' % h['id'])), 'unreachable')
            for f in h['fns']:
                if (v, f['n']) in NOT_FUZZED:
                    row(v, h['id'], f['fn'], None, NOT_FUZZED[(v, f['n'])])
                elif why:
                    row(v, h['id'], f['fn'], None, 'COULD-NOT-RUN: ' + why.split(';')[0].split(' (')[0])
                else:
                    row(v, h['id'], f['fn'], st.get((v, h['id'], f['n'])))
        if v == 0x13:
            row(v, 'none reachable for the DL (absent diskette, absent or unknown drive numbers)', 'any listed AH', st.get((v, 'nohead', None)))
        s = st.get((v, 'unlisted', None))
        row(v, 'unlisted', 'any AH not listed', s)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--board', default='pb686')
    ap.add_argument('--seed', type=int, default=None, help='run seed (default: from the clock, printed)')
    ap.add_argument("--iterations", type=int, default=400)
    ap.add_argument('--budget', type=int, default=16_000_000)
    ap.add_argument('--call', default=None, help='replay one call seed (hex 0x... or decimal)')
    ap.add_argument('--rules', action='store_true')
    ap.add_argument('--coverage', type=int, default=None, metavar='N', help='draw N calls (no emulation) and print the coverage table')
    a, rest = ap.parse_known_args(argv)
    defs = tuple(x for x in rest if x.startswith('-D'))
    if [x for x in rest if not x.startswith('-D')]:
        ap.error('unknown arguments: %s' % ' '.join(x for x in rest if not x.startswith('-D')))
    seed = a.seed if a.seed is not None else int(time.time() * 1000) & 0x7FFFFFFF
    t0 = time.time()
    w, pop = make_world(a.board, defs, a.budget)
    if w is None:
        print('COULD-NOT-RUN regfuzz %s: POST did not reach INT 19h' % a.board)
        return 2
    print('INFO regfuzz board %s defs %s, contract %s, world: %d fixed disk(s), %d diskette drive(s), COM %s, LPT %s, private block %05X-%05X, POST %.1fs' % (
        a.board, ' '.join(defs) or 'none', CONTRACT.relative_to(ROOT).as_posix(), w.ndisk, w.nflop, ['%X' % p for p in w.com], ['%X' % p for p in w.lpt],
        w.priv[0], w.priv[1] - 1, time.time() - t0))
    for line in pop.cnr:
        print('COULD-NOT-RUN', line)
    for line in pop.unparsed:
        print('UNPARSED', line)
    for k, why in sorted(NOT_FUZZED.items()):
        print('NOT-FUZZED INT %02Xh AH=%02Xh: %s' % (k[0], k[1], why))
    nfn = sum(len(pop.listed[v]) for v in pop.vecs) + sum(1 for v, k in pop.entries if k is None)
    print('INFO population: %d vector(s) %s, %d listed function(s) reachable, %d contract rule(s)' % (
        len(pop.entries), ' '.join('%02Xh' % v for v, _ in pop.entries), nfn, len(pop.rules)))
    if a.rules:
        for r in pop.rules:
            print('RULE', r)
        return 0
    if a.coverage:
        for l in coverage(pop, a.coverage, seed):
            print(l)
        return 0
    if not pop.entries:
        print('COULD-NOT-RUN regfuzz: empty population (no vector of the D310 scope has a reachable head in the contract): a refusal, not a pass')
        return 2
    if a.call is not None:
        cs = int(a.call, 0)
        call = gen(random.Random(cs), pop)
        o = run_call(w, call)
        bad = check(pop, call, o)
        print('CALL 0x%08X %s\n  in  %s SS:SP=%04X:%04X\n  out %s SS:SP=%04X:%04X at %04X:%04X resets=%d err=%s\n  setup %s\n  allow %s' % (
            cs, describe(call), fmt_regs(call['regs'], call['flags']), call['ss'], call['sp'], fmt_regs(o, o['fl']), o['ss'], o['sp'], o['cs'], o['ip'],
            o['resets'], o['err'], [(hex(x), d.hex()) for x, d in call['setup']], [(hex(x), hex(y), z) for x, y, z in call['allow']]))
        for inv, det in bad:
            print('COULD-NOT-RUN' if inv == 'WAIT' else 'FAIL', inv, det)
        print('RESULT call 0x%08X: %s' % (cs, 'PASS' if not [b for b in bad if b[0] != 'WAIT'] else '%d invariant(s) broken' % len(bad)))
        return 1 if [b for b in bad if b[0] != 'WAIT'] else (2 if bad else 0)
    t1 = time.time()
    counts, n, findings, ran, depth = fuzz(w, pop, seed, a.iterations)
    for v in sorted(depth):
        print('INFO deepest stack use INT %02Xh: %d bytes below the caller frame' % (v, depth[v]))
    print('INFO calls per function: ' + ', '.join('%s x%d' % (k, v) for k, v in sorted(ran.items())))
    print('RESULT regfuzz board %s seed %d: %d call(s) in %.1fs, %d failing call(s), %s' % (
        a.board, seed, n, time.time() - t1, len(findings), ', '.join('%s %d' % kv for kv in sorted(counts.items())) or 'no invariant broken'))
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
