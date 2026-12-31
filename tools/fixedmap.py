# SPDX-License-Identifier: MIT
"""M15 L0: the fixed F000 address inventory, parsed from src/core/entries.asm (one parser for the desk test, the iron check R03 and the matrix).

Kinds (docs/M15-L0-CONTRACT.md section 1):
  ENTRY 0xADDR, handler[, label]   a near JMP (E9 rel16) to handler; label, if given, is defined at ADDR (E05B: `reset_entry`; the POST body itself is `entry`)
  TABLE 0xADDR, label              the table the service uses starts at ADDR (label defined there)
  IRET_AT 0xADDR                   one IRET byte (CFh) at ADDR
  DEVIATION 0xADDR, "reason"       Atlas does not implement it here: FFh fill, recorded
  BLOCK 0xADDR, 0xLIMIT, name      0.95 (D434): a declared block in a gap, from label `name` at ADDR to label `name_end`, at most LIMIT; absent on some boards (FFh)
CONTRACT is the L0 contract's inventory (the plan's V1 list plus E05B), typed once here from docs/M15-L0-CONTRACT.md section 2; the source must declare exactly
it (tests/test_m15_entries.py checks both directions).  FFF0 (the reset vector) is owned by src/core/reset.asm and is judged separately."""
import re, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
RESET = 0xFFF0
CONTRACT = {
    0xE05B: ('ENTRY', 'entry'), 0xE2C3: ('ENTRY', 'nmi_int'), 0xE401: ('BLOCK', 'hd_types'), 0xE6F2: ('ENTRY', 'int19'), 0xE6F5: ('TABLE', 'cfg_table'),
    0xE729: ('TABLE', 'bauddiv'), 0xE739: ('ENTRY', 'int14'), 0xE82E: ('ENTRY', 'int16'), 0xE987: ('ENTRY', 'int09'), 0xEC59: ('ENTRY', 'int13'),
    0xEF57: ('ENTRY', 'int0e'), 0xEFC7: ('TABLE', 'fd_dpt_def'), 0xEFD2: ('ENTRY', 'int17'), 0xF045: ('DEVIATION', None), 0xF065: ('ENTRY', 'int10'),
    0xF0A4: ('TABLE', 'c1_vpt_tab'), 0xF841: ('ENTRY', 'int12'), 0xF84D: ('ENTRY', 'int11'), 0xF859: ('ENTRY', 'int15'), 0xFA6E: ('TABLE', 'c1_font'),
    0xFE6E: ('ENTRY', 'int1a'), 0xFEA5: ('ENTRY', 'int08'), 0xFEF3: ('DEVIATION', None), 0xFF53: ('IRET', None), 0xFF54: ('ENTRY', 'int05'),
}
# D434 (the owner, 2026-12-28): the gaps between the fixed addresses, open to declared blocks. {first byte: (first byte after it)}. FFD9-FFEF is not on offer:
# programs read FFD9h (EISA) and FFE0h-FFEFh (Compaq), and the lane balance bytes (FFECh/FFEDh) are there. FF57h-FFD8h is on offer (2026-12-30; before, all of FF57-FFEF was held back). Who has what: the "ROM gaps" table of the 0.95 claims file.
GAPS = {0xE05E: 0xE2C3, 0xE2C6: 0xE6F2, 0xE73C: 0xE82E, 0xE831: 0xE987, 0xE98A: 0xEC59, 0xEC5C: 0xEF57, 0xEF5A: 0xEFC7, 0xEFD5: 0xF065, 0xF068: 0xF0A4,
        0xF0FC: 0xF841, 0xF85C: 0xFA6E, 0xFE71: 0xFEA5, 0xFEA8: 0xFF53,
        0xFF57: 0xFFD9}
BLOCKS = {0xE05E: (0xE2C3, 'mfm_set'), 0xE2C6: (0xE401, 'mfm_text'), 0xE401: (0xE6F2, 'hd_types'), 0xE73C: (0xE82E, 'part_geo'),
          0xE831: (0xE987, 'shadow_c'), 0xE98A: (0xEC59, 'shadow_a'), 0xEC5C: (0xEF57, 'mfm_post'), 0xEF5A: (0xEFC7, 'chip_b'), 0xEFD5: (0xF065, 'bboot'),
          0xF068: (0xF0A4, 'mfm_str'), 0xF0FC: (0xF841, 'mfm_drv'), 0xF85C: (0xFA6E, 'shadow_b'), 0xFE71: (0xFEA5, 'chip_a'),
          0xFEA8: (0xFF53, 'chip_d'),
          0xFF57: (0xFFD9, 'alarm_rtc')}    # every declared block: address -> (limit, name)
_LINE = re.compile(r'^\s*(ENTRY|TABLE|IRET_AT|DEVIATION|BLOCK)\s+0x([0-9A-Fa-f]+)\b\s*(?:,\s*([^;\n]*?))?\s*(?:;.*)?$', re.M)


SWITCHED = ('M17_NO_PRTSC',)      # `%ifndef <name> ... %else ... %endif` blocks in entries.asm: the default build (switch not defined) is the %ifndef branch (M17 B2-04: FF54 is ENTRY int05; the %else branch is the M16 IRET)


def default_build(text):
    """drop the %else branch of every `%ifndef <SWITCHED name>` block (and the %ifndef/%else/%endif lines themselves); every other %if line is left alone, as before"""
    out, stack = [], []         # stack: one entry per open %if: None (not ours) or 'if' / 'else' for ours
    for line in text.splitlines(True):
        s = line.strip().split(';')[0].strip().split()
        d = s[0] if s else ''
        if d in ('%if', '%ifdef', '%ifndef', '%ifidn', '%ifnum', '%ifstr', '%ifctx', '%ifmacro', '%ifenv'):
            ours = d == '%ifndef' and len(s) > 1 and s[1] in SWITCHED
            stack.append('if' if ours else None)
            if not ours and all(x != 'else' for x in stack): out.append(line)
            continue
        if d in ('%else', '%elif') and stack:
            if stack[-1] is not None: stack[-1] = 'else'; continue
        if d == '%endif' and stack:
            top = stack.pop()
            if top is not None: continue
        if any(x == 'else' for x in stack): continue
        out.append(line)
    return ''.join(out)


def inventory(text=None):
    """-> ({addr: dict(kind, name, label, reason)}, [problems]) from the macro CALL lines of entries.asm (the %macro definitions carry no 0x address)."""
    if text is None: text = (ROOT / 'src/core/entries.asm').read_text()
    text = default_build(text)
    inv, prob = {}, []
    for kind, a, rest in _LINE.findall(text):
        a = int(a, 16); rest = (rest or '').strip()
        kind = 'IRET' if kind == 'IRET_AT' else kind
        if a in inv: prob.append('%04X declared twice' % a); continue
        d = dict(kind=kind, name=None, label=None, reason=None)
        if kind in ('ENTRY', 'TABLE'):
            parts = [p.strip() for p in rest.split(',')]
            d['name'] = parts[0] or None
            if kind == 'ENTRY' and len(parts) > 1: d['label'] = parts[1] or None
        elif kind == 'DEVIATION':
            d['reason'] = rest.strip('"') or None
            if not d['reason']: prob.append('DEVIATION %04X has no reason' % a)
        elif kind == 'BLOCK':
            lim, d['name'] = [p.strip() for p in rest.split(',')][:2]
            d['limit'] = int(lim, 16)
            if not any(g <= a < d['limit'] <= e for g, e in GAPS.items()): prob.append('BLOCK %04X-%04X is not inside one of the offered gaps' % (a, d['limit']))
        inv[a] = d
    return inv, prob


def contract_problems(inv):
    """the source inventory against CONTRACT, both directions"""
    out = []
    if not inv: return ['REFUSED: no inventory lines parsed from entries.asm (an empty population is a refusal, not a pass)']
    for a, (k, n) in sorted(CONTRACT.items()):
        d = inv.get(a)
        if d is None: out.append('%04X: the contract says %s %s, entries.asm does not declare it' % (a, k, n or '')); continue
        if d['kind'] != k or (n is not None and d['name'] != n): out.append('%04X: the contract says %s %s, entries.asm says %s %s' % (a, k, n or '', d['kind'], d['name'] or ''))
    got = {a: (d['limit'], d['name']) for a, d in inv.items() if d['kind'] == 'BLOCK'}
    for a in sorted(set(got) | set(BLOCKS)):
        if got.get(a) != BLOCKS.get(a): out.append('%04X: BLOCKS says %s, entries.asm says %s' % (a, BLOCKS.get(a), got.get(a)))
    ends = sorted((a, l) for a, (l, _) in got.items())
    out += ['blocks at %04X and %04X overlap' % (a, b) for (a, l), (b, _) in zip(ends, ends[1:]) if l > b]
    for a in sorted(set(inv) - set(CONTRACT) - set(got)): out.append('%04X: declared in entries.asm but not in the L0 contract inventory' % a)
    return out


def gap_use(image):
    """[(first, bytes, used, largest free run)] per offered gap, from the image's bytes"""
    out = []
    for a, e in sorted(GAPS.items()):
        g = image[a:e]
        out.append((a, e - a, len(g) - g.count(0xFF), max(len(r) for r in re.findall(rb'\xff*', g))))
    return out


def r03_stubs(inv):
    """the addresses the iron check dumps (3 bytes each): every ENTRY and every IRET"""
    return sorted(a for a, d in inv.items() if d['kind'] in ('ENTRY', 'IRET'))


def r03_problems(dumps, inv, image=None):
    """dumps {addr: bytes or None}.  -> (problems, missing).  ENTRY: first byte E9; IRET: CFh; with the COMBINED image: the dumped bytes equal the image's.
    A definite wrong byte is a FAIL even when other dumps are missing; missing alone is COULD-NOT-RUN (the caller decides)."""
    prob, miss = [], []
    for a in r03_stubs(inv):
        b = dumps.get(a)
        if not b: miss.append(a); continue
        k = inv[a]['kind']
        if k == 'ENTRY' and b[0] != 0xE9: prob.append('%04X %s: %s, not E9 (near JMP to %s)' % (a, k, b.hex(), inv[a]['name']))
        if k == 'IRET' and b[0] != 0xCF: prob.append('%04X %s: %s, not CF (IRET)' % (a, k, b.hex()))
        if image is not None and len(image) == 0x10000 and image[a:a + len(b)] != b: prob.append('%04X: ROM %s, image %s' % (a, b.hex(), image[a:a + len(b)].hex()))
    return prob, miss
