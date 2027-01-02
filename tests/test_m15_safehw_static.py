# SPDX-License-Identifier: MIT
"""M15 SAFEHW gate, static part (D88, spec docs/M15-SAFEHW-SPEC-2026-10-14.md): SH-2 (sensitive I/O ownership as a capability map) and SH-4 (board-specific writes stay with their board).
python tests/test_m15_safehw_static.py        (needs NASM only for the second, listing-based check and the REDs' builds; without it those lines are COULD-NOT-RUN, never PASS)
Tests and records only: reads src/ boards/ tools/, builds in a scratch copy, writes nothing under src/ or boards/.  The last line is `SAFEHW-STATIC {json}` for tools/safehw-report.py.

SH-2, check (a), SOURCE: tools/safehw_scan.py parses each board's NASM source (the %include tree, equ/%define constants, %ifdef switches of THAT board, macros) and finds every OUT; it
resolves the port (immediate, or the DX load found by a backward walk across labels and jumps, following inc/dec/add dx) and the byte written (the AL load), and names the enclosing routine
(nearest global label).  Every emitter to a sensitive port is checked against tests/safehw-ledger.json, both ways (unledgered = FAIL, denied command byte = FAIL, stale ledger entry = FAIL).
It is caller-specific, not grep: callers of each sink are compared with the ledger, and reachability inside int13/flop13 (jumps and fall-through from the `cmp al, N / je` AH dispatch)
shows which AH values can reach a WRITE mode, a FORMAT TRACK or a WRITE DATA store.
SH-2, check (b), BINARY: a -DSYMMAP build (tools/build.py, in a scratch copy) gives listing.txt and symbols.map; out opcodes (EEh EFh E6h E7h) are found in the BYTES, DX/AL loads are read from
the bytes (BAh, B0h, B8h), routines come from the symbols.map address ranges.  The set found there must match (a): per-routine out totals, and the sensitive emitters in both directions.
SH-4: the PB686 profile (derived: defines in boards/pb686/ (board.asm + profile.inc since M16 K0a) not in boards/86box-neat/, files only pb686 includes, global labels only pb686 has) must be absent from the neat build:
its modules not in the neat include tree or listing, its labels not in the neat symbols.map or listing, no neat instruction referencing them, no pb686-only emitter in the neat view.
REDs (each in a scratch copy, never in src/): see RED_* below.  Counts are derived from the source, never typed."""
import sys, os, re, json, shutil, subprocess, pathlib, tempfile, collections, concurrent.futures
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import safehw_scan as S
sys.path.insert(0, str(ROOT / 'tools'))
try:
    import toolpaths
    NASM = toolpaths.nasm()
except Exception:
    NASM = None
LEDGER_PATH = ROOT / 'tests' / 'safehw-ledger.json'
LEDGER = json.loads(LEDGER_PATH.read_text())
BOARDS = sorted(p.name for p in (ROOT / 'boards').iterdir() if (p / 'board.json').exists())      # derived from the tree
PB, NEAT = 'pb686', '86box-neat'

tally = collections.Counter()
results = collections.OrderedDict()       # gate -> list of (name, status)
facts = {}


def H(s): return int(s, 16)


def check(gate, name, ok, msg='', cnr=False):
    """ok True = PASS, False = FAIL; cnr=True = COULD-NOT-RUN (a third state: never counted as PASS)"""
    st = 'COULD-NOT-RUN' if cnr else ('PASS' if ok else 'FAIL')
    tally[st] += 1
    results.setdefault(gate, []).append((name, st))
    print(st, name, '|', str(msg)[:400])
    return st == 'PASS'


# ------------------------------------------------------------------------------------------------------------------------------------------ SH-2 (a): rules on one board's source
def routine_of(e): return e['routine']


def for_build(L, scan):
    """the ledger as it applies to this build: where the board defines ata.mfm.define (0.95, the MFM driver) that section's capabilities and callers are merged in;
    0.96: where the build defines monitor.define (the ROM monitor, off unless named) its CMOS caller and its unresolved-DX routine are.
    -> (ledger, {(routine, byte)} that may emit a denied byte: the pairs the section names, and only there)"""
    mon = L.get('monitor')
    if mon and mon['define'] in scan.defs:
        L = json.loads(json.dumps(L))
        for hname, byr in mon['helper_callers'].items(): L['cmos']['helper_callers'][hname].update(byr)
        L['unresolved_dx_emitters']['routines'].update(mon['unresolved_dx_routines'])
    m = L['ata'].get('mfm')
    base = {(r, H(b)) for r, b in L['ata'].get('denied_allowed', [])}
    if not m or m['define'] not in scan.defs: return L, base
    L = json.loads(json.dumps(L))
    for cap in L['ata']['capabilities']:
        for sink in cap.get('callers', {}):
            if sink in m['callers']: cap['callers'][sink] = m['callers'][sink]
    L['ata']['capabilities'] += m['capabilities']
    return L, base | {(r, H(b)) for r, b in m['denied_allowed']}


def rules(scan, board, L):
    """-> (findings, info).  findings: list of (CODE, message); info: derived facts and counts for this board"""
    F, info = [], {}
    L, den_ok = for_build(L, scan)
    em = scan.emitters()
    info['out_total'] = len(em)
    errs = [e for e in scan.errors if not e.startswith('include not found: build/')]       # build/version.inc and build/<board>/help.inc are written by tools/build.py
    if errs: F.append(('PREPROC', '; '.join(errs[:3])))
    if len(em) < 100: F.append(('POPULATION', 'only %d OUT sites found: an empty or tiny population is a refusal, not a pass' % len(em)))
    sens = {H(p): k for k, v in L['ports'].items() for p in v}
    ata_ports = {H(p) for p in L['ports']['ata_cmd']}

    # ---- ledger self-consistency (a ledger that lists a denied byte is refused)
    denied = {H(k): v for k, v in L['ata']['denied_command_bytes'].items()}
    allowed = {}
    for cap in L['ata']['capabilities']:
        b = H(cap['byte'])
        if b in denied and not all((r, b) in den_ok for r in cap['emitters']): F.append(('LEDGER-SELF', 'capability %s lists denied command byte %02Xh (%s)' % (cap['name'], b, denied[b])))
        for r in cap['emitters']: allowed[(r, b)] = cap
    # ---- ATA command register
    ata_em = [e for e in em if e['port'] in ata_ports]
    seen = set()
    fam = collections.Counter()
    for e in ata_em:
        r, b = routine_of(e), e['byte']
        if b is None:
            F.append(('ATA-UNRESOLVED', 'OUT to the ATA command register in %s (%s:%d): command byte not resolvable (%s)' % (r, e['file'], e['line'], e['byte_kind'])))
        elif b in denied and (r, b) not in den_ok:
            F.append(('ATA-DENIED', 'ATA command %02Xh (%s) emitted in %s (%s:%d)' % (b, denied[b], r, e['file'], e['line'])))
        elif (r, b) not in allowed:
            F.append(('ATA-UNLEDGERED', 'ATA command %02Xh emitted in %s (%s:%d) is not in the ledger' % (b, r, e['file'], e['line'])))
        else:
            seen.add((r, b))
            fam['disk' if r in L['ata']['disk_family_emitters_expected'] else ('atapi' if r in L['ata']['atapi_family_emitters_expected'] else 'mfm' if r.startswith('mf_') else 'other')] += 1
    for (r, b), cap in allowed.items():
        if (r, b) not in seen: F.append(('STALE', 'ledger lists %s %02Xh in %s but no such emitter exists in the %s build' % (cap['name'], b, r, board)))
    info['ata_emitters'] = len(ata_em)
    info['ata_disk'] = fam['disk']; info['ata_atapi'] = fam['atapi']; info['ata_other'] = fam['other']
    info['ata_commands'] = sorted({e['byte'] for e in ata_em if e['byte'] is not None})
    # callers of each sink, both ways
    for cap in L['ata']['capabilities']:
        for sink, allowed_callers in cap.get('callers', {}).items():
            actual = {c['routine'] for c in scan.call_sites(sink)}
            extra = actual - set(allowed_callers)
            miss = set(allowed_callers) - actual
            if extra: F.append(('CALLER-UNLEDGERED', '%s (%s) is called from %s, not in the ledger %s' % (sink, cap['name'], sorted(extra), allowed_callers)))
            if miss: F.append(('STALE', 'ledger lists %s as a caller of %s but it is not (%s)' % (sorted(miss), sink, board)))
    # M15 tools10 (F-3): routines kept in the ROM as dead code must stay unreachable: no reference by code, data, register load, alias or fall-through (scan.references)
    dead = L['ata'].get('dead_code_asserted', {})
    info['dead_code'] = {}
    for dn in sorted(dead):
        refs = scan.references(dn)
        info['dead_code'][dn] = len(refs)
        for rf in refs:
            if rf['kind'] == 'missing':
                F.append(('STALE', 'ledger asserts %s is dead code but the %s build has no such routine (an empty population is a refusal)' % (dn, board)))
            else:
                F.append(('DEAD-REFERENCED', 'dead routine %s is referenced (%s) in %s at %s:%s: %s' % (dn, rf['kind'], rf['routine'], rf['file'], rf['line'], rf['text'])))
    # 0.95: every routine that sends an ATA command must be reachable. Until then one dead one was kept and asserted; now none is, and this finds a new one
    info['emitter_routines'] = sorted({routine_of(e) for e in ata_em})
    info['unreachable_emitters'] = [r for r in info['emitter_routines'] if not scan.references(r)]
    known = {} if 'ATLAS_ATAPI' in scan.defs else L['ata'].get('unreachable_without_atapi', {})
    info['known_unreachable'] = sorted(known)
    for r in known:
        if r not in info['unreachable_emitters']:
            F.append(('STALE', 'ledger says dead code %s is not reached without ATAPI, but in the %s build it is reached, or sends no command' % (r, board)))
    for r in info['unreachable_emitters']:
        if r not in dead and r not in known:
            F.append(('DEAD-EMITTER', 'routine %s sends an ATA command and nothing reaches it (no call, jump, table word, register load, alias or fall-through) in the %s build' % (r, board)))
    # a jump into the middle of an emitter routine from another routine bypasses its entry checks
    em_routines = {r for r, _ in allowed}
    scan._index()
    for full, srcs in scan.jumps_to.items():
        base = full.split('.')[0]
        if base in em_routines:
            for si in srcs:
                if scan.ins[si].routine != base:
                    F.append(('JUMP-INTO-SINK', '%s jumps to %s (%s:%d)' % (scan.ins[si].routine, full, scan.ins[si].file, scan.ins[si].no)))
    # AH dispatch reachability in int13 (caller-specific)
    cd = L['ata']['caller_dispatch']; rt = cd['routine']
    xc = scan.find(lambda x: x.mn == 'call' and x.ops[:1] == ['xfer'])
    ahs = set()
    for i in xc: ahs |= scan.ah_set(rt, i)
    bad = {a for a in ahs if '0x%02X' % a not in cd['xfer_call_ah_allowed']}
    info['xfer_ah'] = sorted(ahs)
    if not xc: F.append(('POPULATION', 'no call xfer found in %s' % rt))
    if bad: F.append(('DISPATCH', 'xfer (the ATA transfer routine, mode DL decides READ/WRITE/VERIFY) is reachable from INT 13h AH=%s, not in the ledger set %s' % (sorted(hex(a) for a in bad), cd['xfer_call_ah_allowed'])))
    wsites = scan.find(lambda x: x.routine == rt and x.mn == 'mov' and x.ops[:1] == ['dl'] and len(x.ops) == 2 and scan.imm(x.ops[1]) == 1)
    wah = set()
    for i in wsites: wah |= scan.ah_set(rt, i)
    info['write_mode_ah'] = sorted(wah)
    if not wsites: F.append(('POPULATION', 'no `mov dl, 1` (xfer write mode) found in %s: the WRITE-mode rule has no subject' % rt))
    if wah - {H(a) for a in cd['write_mode_setter_ah_allowed']}:
        F.append(('DISPATCH', 'xfer WRITE mode (DL=1) is set on a path reachable from AH=%s, allowed only %s' % (sorted(hex(a) for a in wah), cd['write_mode_setter_ah_allowed'])))
    if {H(a) for a in cd['write_mode_setter_ah_allowed']} - wah: F.append(('STALE', 'a write-mode setter AH value in the ledger is not reachable: %s' % (sorted(hex(a) for a in wah))))
    # the ATA AH=05h refusal is pinned: it must stay a refusal with no call and no OUT behind it
    disp = scan.dispatch(rt)
    labs = {disp.get(H(a)) for a in cd['format_refusal_ah']}
    if len(labs) != 1 or None in labs:
        F.append(('FORMAT-REFUSAL', 'AH=05h/06h/07h no longer share one refusal label in %s (%s)' % (rt, labs)))
    else:
        lab = labs.pop()
        cl = scan.reach(lab)
        callout = [scan.ins[i].text.strip() for i in cl if scan.ins[i].kind == 'ins' and (scan.ins[i].mn in ('call', 'out', 'outsb', 'outsw') or scan.ins[i].mn.startswith('int'))]
        first = scan.ins[lab + 1].text.replace(' ', '').lower() if lab + 1 < len(scan.ins) else ''
        want = 'movah,0x%02x' % H(cd['format_refusal_status'])
        if callout: F.append(('FORMAT-REFUSAL', 'ATA INT 13h AH=05h refusal path now contains %s' % callout[:4]))
        if first != want: F.append(('FORMAT-REFUSAL', 'ATA INT 13h AH=05h no longer answers status %s first (found %r)' % (cd['format_refusal_status'], first)))
        info['format_refusal_closure'] = len(cl)

    # ---- ATAPI CDB opcodes (PACKET carries a SCSI CDB)
    ac = L['atapi_cdb']
    groups = collections.OrderedDict()
    for x in scan.ins:
        if x.kind == 'ins' and x.via and x.mn == 'push' and x.file.endswith('atapi.inc'):
            groups.setdefault(x.via, []).append(x)
    ops = set()
    for v, xs in groups.items():
        if len(xs) == 6:
            w0 = scan.imm(xs[-1].ops[0])          # PKT pushes w5..w0: w0 last
            if w0 is None: F.append(('ATAPI-CDB', 'PKT at %s: opcode word not literal' % v))
            else: ops.add(w0 & 0xFF)
    info['pkt_opcodes'] = sorted(ops)
    for o in ops:
        if '0x%02X' % o not in ac['pkt_macro_opcodes_allowed']: F.append(('ATAPI-CDB', 'PKT macro sends CDB opcode %02Xh, not in the ledger' % o))
    for o in ac['pkt_macro_opcodes_allowed']:
        if H(o) not in ops: F.append(('STALE', 'ledger lists PKT opcode %s but no PKT sends it' % o))
    scan._index()
    st = scan.label_at.get('blk_xfer.st')
    cm_ = [i for i in scan.find(lambda x: x.routine == 'blk_xfer' and x.mn == 'call' and x.ops[:1] == ['atapi_cmd'])]
    if st is None or not cm_: F.append(('ATAPI-CDB', 'blk_xfer packet-building label .st or its call atapi_cmd not found: the CDB rule has no subject'))
    bx = [i for i in scan.find(lambda x: x.routine == 'blk_xfer' and x.mn == 'mov' and x.ops[:1] in (['ax'], ['al']) and len(x.ops) == 2 and scan.imm(x.ops[1]) is not None)
          if st is not None and cm_ and st < i < cm_[0]]
    bops = {scan.imm(scan.ins[i].ops[1]) & 0xFF for i in bx}
    info['blk_xfer_opcodes'] = sorted(bops)
    if bops != {H(o) for o in ac['blk_xfer_opcodes']}: F.append(('ATAPI-CDB', 'blk_xfer CDB opcodes %s differ from the ledger %s' % (sorted(hex(b) for b in bops), sorted(ac['blk_xfer_opcodes']))))
    for i in bx:
        if scan.imm(scan.ins[i].ops[1]) & 0xFF == 0x2A:       # WRITE(10): only straight after `test byte [bp - 12], 1 / jz` (mode bit 0)
            p = [scan.ins[k].text.replace(' ', '').lower() for k in range(i - 2, i)]
            if p != ['testbyte[bp-12],1', 'jz.op']: F.append(('ATAPI-CDB', 'WRITE(10) (2Ah) in blk_xfer is no longer guarded by the mode-bit-0 test (preceded by %s)' % p))
    cs = scan.call_sites('blk_xfer')
    allowed_cs = set(ac['blk_xfer_literal_callers_mode_bit0_clear']) | set(ac['blk_xfer_computed_mode_callers'])
    if {c['routine'] for c in cs} != allowed_cs: F.append(('ATAPI-CDB', 'blk_xfer callers %s differ from the ledger %s' % (sorted({c['routine'] for c in cs}), sorted(allowed_cs))))
    for c in cs:
        if c['routine'] in ac['blk_xfer_literal_callers_mode_bit0_clear'] and (c['byte'] is None or c['byte'] & 1): F.append(('ATAPI-CDB', 'blk_xfer called from %s (%s:%d) with a mode that is not a literal with bit 0 (write) clear: %s' % (c['routine'], c['file'], c['line'], c['byte_kind'])))

    # ---- FDC
    fc = L['fdc']
    f_em = [e for e in em if e['port'] == H(L['ports']['fdc_data'][0])]
    info['fdc_out_sites'] = len(f_em)
    if {e['routine'] for e in f_em} != {'fd_out'}: F.append(('FDC-NEW-OUT', 'OUT to the FDC data register outside fd_out: %s' % sorted({e['routine'] for e in f_em})))
    dlow = {H(x) for x in fc['destructive_low5']}
    dcmds = {H(d['byte']): d for d in fc['destructive_commands']}
    # fd_out wrappers (M15 FDSTATE fd_ob): NOT a blind pass-through.  The wrapper's own `call fd_out` must carry AL unchanged from the wrapper's entry
    # (the back-walk reaches the routine entry with no AL load: else FDC-WRAPPER), and every call site of the wrapper is judged exactly like a direct
    # fd_out call site below (literal destructive bytes, the [bp-1] command variable, ledgered parameter routines).
    wraps = fc.get('fd_out_wrappers', {})
    direct = scan.call_sites('fd_out')
    scan._index()
    sites = [c for c in direct if c['routine'] not in wraps]
    for w in sorted(wraps):
        inner = [c for c in direct if c['routine'] == w]
        if not inner and w not in scan.label_at:
            F.append(('STALE', 'ledger lists fd_out wrapper %s but the %s build has no such routine' % (w, board))); continue
        for c in inner:
            if c['byte'] is not None or not (c['byte_kind'] or '').startswith('unres:entry %s:' % w):
                F.append(('FDC-WRAPPER', 'wrapper %s (%s:%d) does not pass its caller\'s AL to fd_out unchanged: %s %s' % (w, c['file'], c['line'], c['byte_kind'], c['src'])))
        sites += scan.call_sites(w)
    info['fd_out_call_sites'] = len(sites)
    info['fd_out_wrapped_sites'] = len(sites) - len([c for c in direct if c['routine'] not in wraps])
    # B2-18 (added 2026-10-25): a site whose AL the plain walk leaves unresolved is walked again through push/pop pairs (scan.back_reg stack=True).  If the AL then
    # resolves, the literal is judged below like any other.  If it reaches the entry of the site's own routine, that routine passes its caller's AL to fd_out
    # (FPS-1's fps_step: push ax ... pop ax / call fd_out), and every call site of it is judged in turn, as a site of the caller (depth-bounded, cycle-safe).
    # Ledgered parameter routines stay ledgered for their parameter sends; this only adds the command bytes their callers pass in.
    traced = collections.defaultdict(set)
    todo = [(c, ('fd_out',)) for c in sites]
    judged = []
    while todo:
        c, chain = todo.pop(0)
        if c['byte'] is None and not '[bp-1]' in (c['src'] or '').replace(' ', '').lower():
            bk, byte, bins = scan.back_reg(c['idx'], 'al', stack=True)
            if byte is not None:
                c = dict(c, byte=byte, byte_kind=bk, src=bins.text.strip() if bins is not None else None)
            elif (bk or '').startswith('unres:entry %s:' % c['routine']) and c['routine'] not in wraps:
                r = c['routine']
                if r in chain or len(chain) > 6:
                    F.append(('FDC-TRACE', 'fd_out AL trace through %s loops or is too deep: %s' % (r, ' -> '.join((r,) + chain)))); continue
                for cc in scan.call_sites(r, stack=True):
                    todo.append((cc, (r,) + chain))
                traced[r]                                   # a pass-through routine, even before any of its callers is judged
                judged.append((c, chain, 'pass-through'))
                continue
        if len(chain) > 1:
            traced[chain[0]].add(c['byte'])
        judged.append((c, chain, None))
    info['fd_out_passthrough'] = {r: sorted('%02Xh' % b if b is not None else 'var' for b in v) for r, v in sorted(traced.items())}
    destr_seen = set()
    for c, chain, kind in judged:
        if kind == 'pass-through':
            continue
        via = (' through %s' % ' -> '.join(chain)) if len(chain) > 1 else ''
        if c['byte'] is not None:
            if (c['byte'] & 0x1F) in dlow:
                d = dcmds.get(c['byte'])
                if d is None or d.get('literal_emitter_routine') != c['routine'] or via:
                    F.append(('FDC-UNLEDGERED', 'destructive FDC command %02Xh sent from %s (%s:%d)%s, not in the ledger for that routine' % (c['byte'], c['routine'], c['file'], c['line'], via)))
                else: destr_seen.add(c['byte'])
        else:
            src = (c['src'] or '').replace(' ', '').lower()
            if '[bp-1]' in src:
                if c['routine'] != fc['command_variable_fd_out_routine'] or via: F.append(('FDC-NEW-CALLER', '[bp-1] (the command variable) is sent from %s (%s:%d)%s' % (c['routine'], c['file'], c['line'], via)))
            elif c['routine'] not in fc['fd_out_param_routines'] or via:
                F.append(('FDC-NEW-CALLER', 'fd_out called from %s (%s:%d)%s with AL = %r: not a ledgered routine; read it and add it' % (c['routine'], c['file'], c['line'], via, c['src'])))
    stores = scan.find(lambda x: x.file in fc['command_variable_files'] and x.ops and x.ops[0].replace(' ', '').lower().replace('byte', '').replace('word', '') == '[bp-1]' and x.mn not in ('cmp', 'test', 'push'))
    nd = {H(x) for x in fc['command_variable_stores_nondestructive']}
    for i in stores:
        x = scan.ins[i]
        v = scan.imm(x.ops[1]) if (x.mn == 'mov' and len(x.ops) == 2) else None
        if v is None:
            F.append(('FDC-VAR-UNRESOLVED', 'the FDC command variable [bp-1] is written by a non-literal instruction %r (%s:%d)' % (x.text.strip(), x.file, x.no)))
        elif (v & 0x1F) in dlow:
            d = dcmds.get(v)
            ahs = scan.ah_set(x.routine, i)
            if d is None or d.get('variable_store', {}).get('routine') != x.routine or d['variable_store']['local'] != x.local:
                F.append(('FDC-UNLEDGERED', 'destructive FDC command %02Xh stored in %s%s (%s:%d), not in the ledger' % (v, x.routine, x.local, x.file, x.no)))
            elif ahs != {H(d['call_ah'])}:
                F.append(('FDC-DISPATCH', 'FDC command %02Xh (%s) stored at %s%s is reachable from INT 13h AH=%s, the ledger says only %s' % (v, d['name'], x.routine, x.local, sorted(hex(a) for a in ahs), d['call_ah']))); destr_seen.add(v)
            else: destr_seen.add(v)
        elif v not in nd:
            F.append(('FDC-UNLEDGERED', 'command variable stored with %02Xh at %s%s (%s:%d), not in the ledger' % (v, x.routine, x.local, x.file, x.no)))
    for b, d in dcmds.items():
        if b not in destr_seen: F.append(('STALE', 'ledger lists FDC %s %02Xh but the %s build has no such command site' % (d['name'], b, board)))
        for caller in d.get('fd_fmt_callers', []):
            fcs = scan.call_sites('fd_fmt')
            if {c['routine'] for c in fcs} != set(d['fd_fmt_callers']): F.append(('FDC-DISPATCH', 'fd_fmt (FORMAT TRACK) callers %s differ from the ledger %s' % (sorted({c['routine'] for c in fcs}), d['fd_fmt_callers'])))
            for c in fcs:
                a = scan.ah_set(c['routine'], c['idx'])
                if a != {H(d['call_ah'])}: F.append(('FDC-DISPATCH', 'fd_fmt called at %s%s is reachable from INT 13h AH=%s, the ledger says only %s' % (c['routine'], c['local'], sorted(hex(x) for x in a), d['call_ah'])))
    info['fdc_destructive_seen'] = sorted('%02Xh' % b for b in destr_seen)

    # ---- CMOS 70h/71h
    cm = L['cmos']
    idx_port, dat_port = H(cm['index_port']), H(cm['data_port'])
    cm_em = sorted([e for e in em if e['port'] in (idx_port, dat_port)], key=lambda e: e['idx'])
    direct_ok = set(cm['direct_writers']) | set(cm['helper_internal_emitters'])
    last70 = {}
    cm_direct_seen = collections.defaultdict(set)
    for e in cm_em:
        r = e['routine']
        if e['port'] == idx_port:
            last70[r] = e['byte']
            continue
        if r not in direct_ok:
            F.append(('CMOS-UNLEDGERED', 'OUT 71h (CMOS data write) in %s (%s:%d), not a ledgered CMOS writer' % (r, e['file'], e['line']))); continue
        if r in cm['direct_writers']:
            ix = last70.get(r)
            if ix is None and r in cm.get('inherited_index', {}):
                srcs = scan.jumps_to.get(r, []) + [c['idx'] for c in scan.call_sites(r)]
                ent = cm['inherited_index'][r]['entered_from']
                ok_in = srcs and all(scan.ins[i].routine == ent for i in srcs) and any(q['routine'] == ent and q['port'] == idx_port and q['byte'] is not None and (q['byte'] & 0x7F) == H(cm['inherited_index'][r]['index']) for q in cm_em)
                if ok_in: ix = H(cm['inherited_index'][r]['index'])
                else: F.append(('CMOS-UNLEDGERED', '%s writes CMOS inheriting the index selected by its caller, but it is entered from %s, not only %s' % (r, sorted({scan.ins[i].routine for i in srcs}), ent)))
            if ix is None or (ix & 0x7F) not in {H(a) for a in cm['direct_writers'][r]}:
                F.append(('CMOS-UNLEDGERED', 'OUT 71h in %s (%s:%d) writes CMOS index %s, ledger allows %s' % (r, e['file'], e['line'], None if ix is None else '%02Xh' % (ix & 0x7F), cm['direct_writers'][r])))
            else: cm_direct_seen[r].add(ix & 0x7F)
    for r, lst in cm['direct_writers'].items():
        if not cm_direct_seen[r] and r not in {e['routine'] for e in cm_em}: F.append(('STALE', 'ledger lists %s as a direct CMOS writer; no OUT 71h there (%s)' % (r, board)))
    helper_seen = collections.defaultdict(lambda: collections.defaultdict(set))
    for hname in cm['write_helpers']:
        for c in scan.call_sites(hname):
            lit = c['byte']
            tag = 'var' if lit is None else '0x%02X' % lit
            allowed_idx = cm['helper_callers'].get(hname, {}).get(c['routine'])
            bo_ = [q for q in cm.get('helper_callers_board_only', []) if q['helper'] == hname and q['routine'] == c['routine'] and q['index'] == tag]
            if bo_ and board not in {q['board'] for q in bo_}: F.append(('BOARD-LEAK', '%s calls %s with index %s: ledgered for the %s build(s) only' % (c['routine'], hname, tag, ', '.join(sorted(q['board'] for q in bo_)))))      # M19 (2026-11-04): any matching entry for this board (was bo_[0] only: two own-CMOS boards)
            if allowed_idx is None or tag not in allowed_idx:
                F.append(('CMOS-UNLEDGERED', '%s called from %s (%s:%d) with index %s; ledger allows %s' % (hname, c['routine'], c['file'], c['line'], tag, allowed_idx)))
            if lit is not None and lit > H(cm['max_literal_index']):
                F.append(('CMOS-HIIDX', '%s writes CMOS index %02Xh (> %s) from %s' % (hname, lit, cm['max_literal_index'], c['routine'])))
            helper_seen[hname][c['routine']].add(tag)
    for hname, byr in cm['helper_callers'].items():
        for r, tags in byr.items():
            for t in tags:
                if any(q['helper'] == hname and q['routine'] == r and q['index'] == t and q['board'] != board for q in cm.get('helper_callers_board_only', [])): continue
                if t not in helper_seen[hname].get(r, set()): F.append(('STALE', 'ledger lists %s calling %s with %s; not found (%s)' % (r, hname, t, board)))
    info['cmos_writers'] = sorted({e['routine'] for e in cm_em if e['port'] == dat_port} | {c['routine'] for h in cm['write_helpers'] for c in scan.call_sites(h)})

    # ---- 8042
    kb = L['kbc']
    cmd_port, kdat = H(kb['cmd_port']), H(kb['data_port'])
    kmap = {(d['routine'], H(d['byte'])): d for d in kb['cmd_emitters']}
    kseen = set()
    for e in em:
        if e['port'] == cmd_port:
            r, b = e['routine'], e['byte']
            if b is None: F.append(('KBC-UNRESOLVED', 'OUT 64h in %s (%s:%d): command byte not resolvable' % (r, e['file'], e['line']))); continue
            d = kmap.get((r, b))
            if d is None: F.append(('KBC-UNLEDGERED', '8042 command %02Xh in %s (%s:%d), not in the ledger' % (b, r, e['file'], e['line']))); continue
            if d['boards'] != 'all' and d['boards'] != board: F.append(('BOARD-LEAK', '8042 command %02Xh in %s belongs to the %s profile only; it is in the %s build' % (b, r, d['boards'], board)))
            if b == 0xD1 and r not in kb['d1h_routines']: F.append(('KBC-UNLEDGERED', '8042 D1h in %s, not a board-profiled routine' % r))
            kseen.add((r, b))
        elif e['port'] == kdat and e['routine'] not in kb['data_emitters']:
            F.append(('KBC-UNLEDGERED', 'OUT 60h in %s (%s:%d), not a ledgered routine' % (e['routine'], e['file'], e['line'])))
    for (r, b), d in kmap.items():
        should = d['boards'] in ('all', board)
        if should and (r, b) not in kseen: F.append(('STALE', 'ledger lists 8042 %02Xh in %s for the %s build; no such emitter' % (b, r, board)))
    info['d1h_routines'] = sorted({r for (r, b) in kseen if b == 0xD1})

    # ---- unresolved ports: pinned by routine
    un = L['unresolved_dx_emitters']['routines']
    sens_imm = {0x1F7, 0x177, 0x3F5}
    for e in em:
        if e['port'] is None and e['routine'] not in un:
            F.append(('PORT-UNRESOLVED', 'OUT in %s (%s:%d) with a DX the walk cannot resolve (%s); not in the ledger' % (e['routine'], e['file'], e['line'], e['port_kind'])))
    for r in un:
        body = [x for x in scan.ins if x.routine == r and x.kind == 'ins']
        if not body: F.append(('STALE', 'ledger lists unresolved-DX routine %s: not in the %s build' % (r, board))); continue
        for x in body:
            for o in x.ops:
                v = scan.imm(o)
                if v in sens_imm and x.mn not in ('in',):
                    F.append(('UNRES-MENTIONS-SENSITIVE', 'routine %s (unresolved DX) names sensitive port %Xh at %s:%d' % (r, v, x.file, x.no)))
    info['unresolved_emitters'] = sum(1 for e in em if e['port'] is None)
    return F, info


def scan_board(root, board, extra_defs=()):
    return S.Scan(root, 'boards/%s/board.asm' % board, extra_defs)


# ------------------------------------------------------------------------------------------------------------------------------------------ SH-2 (b): the binary's own view
def listing_check(scan, lst, L, board):
    F = []
    L, den_ok = for_build(L, scan)
    ata_ports = {H(p) for p in L['ports']['ata_cmd']}
    sens = {H(p) for v in L['ports'].values() for p in v}
    bo = lst.outs()
    ao = scan.emitters()
    ca = collections.Counter(e['routine'] for e in ao)
    cb = collections.Counter(e['routine_lst'] for e in bo)
    diff = {r: (ca.get(r, 0), cb.get(r, 0)) for r in set(ca) | set(cb) if ca.get(r, 0) != cb.get(r, 0)}
    if diff: F.append(('LST-OUTCOUNT', 'OUT instruction totals differ between the source scan and the assembled listing in %d routines: %s' % (len(diff), dict(list(diff.items())[:6]))))
    if len(bo) < 100: F.append(('POPULATION', 'only %d out opcodes in the listing' % len(bo)))
    # attribution by symbols.map must agree with the listing's own labels
    for e in bo:
        if e['port'] in sens and e['routine_map'] != e['routine_lst']:
            F.append(('LST-ATTRIB', 'out at address %X: symbols.map says %s, the listing labels say %s' % (e['addr'], e['routine_map'], e['routine_lst'])))
    # the ATA command register, by bytes: the SAME ledger
    denied = {H(k) for k in L['ata']['denied_command_bytes']}
    allowed = {(r, H(c['byte'])) for c in L['ata']['capabilities'] for r in c['emitters']}
    b_ata = [e for e in bo if e['port'] in ata_ports]
    for e in b_ata:
        k = (e['routine_map'], e['byte'])
        if e['byte'] is None: F.append(('LST-ATA-UNRESOLVED', 'binary OUT to the ATA command register in %s (listing line %d): byte not resolvable' % (e['routine_map'], e['line'])))
        elif e['byte'] in denied and k not in den_ok: F.append(('LST-ATA-DENIED', 'binary emits ATA command %02Xh in %s (listing line %d)' % (e['byte'], e['routine_map'], e['line'])))
        elif k not in allowed: F.append(('LST-ATA-UNLEDGERED', 'binary emits ATA command %02Xh in %s (listing line %d), not in the ledger' % (e['byte'], e['routine_map'], e['line'])))
    a_ata = {(e['routine'], e['byte']) for e in ao if e['port'] in ata_ports}
    bb_ata = {(e['routine_map'], e['byte']) for e in b_ata}
    if a_ata != bb_ata: F.append(('LST-MISMATCH', 'ATA command emitters: source scan %s vs binary %s' % (sorted(a_ata - bb_ata), sorted(bb_ata - a_ata))))
    if len(b_ata) != sum(1 for e in ao if e['port'] in ata_ports): F.append(('LST-MISMATCH', 'ATA emitter count: source %d, binary %d' % (sum(1 for e in ao if e['port'] in ata_ports), len(b_ata))))
    # the other sensitive ports, both directions, modulo what the byte walk cannot resolve
    A = {(e['routine'], e['port']) for e in ao if e['port'] in sens}
    B = {(e['routine_map'], e['port']) for e in bo if e['port'] in sens}
    Bun = {e['routine_map'] for e in bo if e['port'] is None}
    if B - A: F.append(('LST-MISMATCH', 'sensitive OUTs in the binary the source scan did not find: %s' % sorted(B - A)))
    miss = {(r, p) for (r, p) in A - B if r not in Bun}
    if miss: F.append(('LST-MISMATCH', 'sensitive OUTs in the source scan not found in the binary: %s' % sorted(miss)))
    # M15 tools10 (F-3), the bytes' view: no rel8/rel16 call or jump lands in a dead routine's range (exact); equal 16-bit words are advisory (see safehw_scan.Listing.refs_to)
    dead_bin = {}
    for dn in sorted(L['ata'].get('dead_code_asserted', {})):
        a0, rr = lst.refs_to(dn)
        if a0 is None:
            F.append(('LST-STALE', 'dead routine %s is not in the %s symbols.map' % (dn, board))); continue
        dead_bin[dn] = dict(addr='%04X' % a0, transfers=len([x for x in rr if x['kind'] == 'transfer']), words_advisory=['%04X %s: %s' % (x['addr'], x['routine_map'], x['text']) for x in rr if x['kind'] == 'word'])
        for x in rr:
            if x['kind'] == 'transfer':
                F.append(('LST-DEAD-REFERENCED', 'binary: %s at %04X (%s, listing line %d) reaches dead routine %s at %04X: %s' % (x['why'], x['addr'], x['routine_map'], x['line'], dn, a0, x['text'])))
    # 0.95, the bytes' view of DEAD-EMITTER: every routine that sends an ATA command has a call or jump into it, or its address somewhere
    looked = sorted({e['routine_map'] for e in b_ata})
    for r in looked:
        a0, rr = lst.refs_to(r)
        known = {} if 'ATLAS_ATAPI' in scan.defs else L['ata'].get('unreachable_without_atapi', {})
        if a0 is not None and not rr and r not in L['ata'].get('dead_code_asserted', {}) and r not in known:
            F.append(('LST-DEAD-EMITTER', 'binary: nothing reaches %s at %04X, which sends an ATA command' % (r, a0)))
    return F, dict(listing_outs=len(bo), listing_ata=len(b_ata), listing_sensitive=len(B), dead_bin=dead_bin, emitters_looked=looked)


# ------------------------------------------------------------------------------------------------------------------------------------------ scratch trees and builds
def scratch_copy(mutations=()):
    d = pathlib.Path(tempfile.mkdtemp(prefix='safehw-'))
    for sub in ('src', 'boards', 'tools'):
        shutil.copytree(ROOT / sub, d / sub, ignore=shutil.ignore_patterns('__pycache__'))
    for rel, old, new in mutations:
        p = d / rel
        t = p.read_text()
        if old is None:                       # append
            t += new
        else:
            assert t.count(old) == 1, 'RED mutation anchor not unique/absent in %s: %r (%d)' % (rel, old, t.count(old))
            t = t.replace(old, new)
        p.write_text(t)
    return d


def build(tree, board, defs='-DSYMMAP'):
    """-> (ok, text).  Builds in the scratch tree only."""
    env = dict(os.environ, ATLAS_BUILD_DATE='2026-03-04', ATLAS_NASM_DEFS=defs)
    r = subprocess.run([sys.executable, str(tree / 'tools' / 'build.py'), 'boards/' + board], env=env, capture_output=True, text=True, cwd=tree)
    return r.returncode == 0, (r.stdout[-300:] + r.stderr[-300:])


def nasm_ok():
    return NASM is not None and pathlib.Path(NASM).is_file()


def full_run(tree, with_build=True, boards=BOARDS, ledger=None, scan_defs=None):
    """The whole of SH-2 + SH-4 against a tree.  -> dict(findings=[(code,msg)], info, built: {board: bool|None}, scans)"""
    L = ledger or LEDGER
    out = dict(findings=[], info={}, built={}, scans={}, lst={})
    for b in boards:
        sc = scan_board(tree, b, (scan_defs or {}).get(b, ()))
        out['scans'][b] = sc
        F, info = rules(sc, b, L)
        out['findings'] += [(c, '[%s] %s' % (b, m)) for c, m in F]
        out['info'][b] = info
        if with_build:
            if not nasm_ok():
                out['built'][b] = None; continue
            ok, txt = build(tree, b)
            out['built'][b] = ok
            if not ok:
                out['findings'].append(('BUILD', '[%s] build failed: %s' % (b, txt[-200:]))); continue
            lst = S.Listing(tree / 'build' / b / 'listing.txt', tree / 'build' / b / 'symbols.map')
            out['lst'][b] = lst
            F2, i2 = listing_check(sc, lst, L, b)
            out['findings'] += [(c, '[%s] %s' % (b, m)) for c, m in F2]
            out['info'][b].update(i2)
    if PB in boards and NEAT in boards:
        F3, i3 = sh4(tree, out, L)
        out['findings'] += F3
        out['sh4'] = i3
    if len(boards) >= 2 and sorted(boards) == BOARDS:      # M16 K0a: the profile compare runs over every derived board (it ran when both PB and NEAT were scanned; today the same condition)
        F4 = board_profile_diff(out, L)
        out['findings'] += F4
    return out


# ------------------------------------------------------------------------------------------------------------------------------------------ SH-4
def top_defines(tree, board):
    """the %defines of the board's own files (M16 K0a: they moved from board.asm to boards/<b>/profile.inc): the scanner's active define sites under boards/<b>/"""
    sc = S.Scan(tree, 'boards/%s/board.asm' % board)
    return {n for f, no, k, n, v in sc.alias_sites if k == 'define' and f.startswith('boards/%s/' % board)}


def operands_tokens(x):
    return set(re.findall(r'[A-Za-z_][\w.]*', ' '.join(x.ops)))


def board_profile_diff(out, L):
    """M16 K0a: N boards (was PB/NEAT typed).  profile(b) = b's (routine, port) emitters minus those every board has; the ledger's board_profiles must name every
    derived board (a missing key is a refusal) and equal profile(b) as a set.  Leak, every ordered pair (a, b): a routine whose emitters are ALL a-specific (none in
    the all-board intersection) and that is not in profile(b) must not emit in b at all.  With two boards the (pb686, 86box-neat) pair is exactly the old rule
    (routines of the pb686 ledger profile emitting in neat); the reverse pair is new (today it covers neat's chipset_init; ext_probe and kbc_a20 also emit common
    ports, so they are not board-specific routines).  Derived sets are kept in out['profile_sets'] for the record."""
    F = []
    def key(sc): return {(e['routine'], e['port']) for e in sc.emitters() if e['port'] is not None}
    bs = sorted(out['scans'])
    K = {b: key(out['scans'][b]) for b in bs}
    common = set.intersection(*K.values())
    prof = {b: K[b] - common for b in bs}
    def tolist(p): return {(r, H(x)) for r, ps in p['routine_ports'].items() for x in ps}
    missing = [b for b in bs if b not in L['board_profiles']]
    if missing: F.append(('PROFILE', 'the ledger board_profiles has no entry for derived board(s) %s: a refusal' % missing))
    led = {b: tolist(L['board_profiles'][b]) for b in bs if b not in missing}
    m = L['ata'].get('mfm')          # 0.95: the MFM driver's ports, for the boards that have it and for no other
    for b in led:
        if m and m['define'] in out['scans'][b].defs: led[b] |= tolist(m)
    bad = 0
    for b in bs:
        if b in missing: continue
        if prof[b] != led[b]:
            F.append(('PROFILE', '%s-only emitters (routine, port) differ from the ledger: derived-only %s, ledger-only %s' % (b, sorted((r, hex(p)) for r, p in prof[b] - led[b]), sorted((r, hex(p)) for r, p in led[b] - prof[b]))))
        bad += len(prof[b] ^ led[b])
    common_r = {r for r, _ in common}
    leaks = {}
    for a in bs:
        if a in missing: continue
        own = {r for r, _ in led[a]} - common_r
        for b in bs:
            if b == a or b in missing: continue
            subj = own - {r for r, _ in led[b]}
            leak = {e['routine'] for e in out['scans'][b].emitters()} & subj
            leaks[(a, b)] = dict(subjects=sorted(subj), leak=sorted(leak))
            if leak: F.append(('BOARD-LEAK', '%s-profile routines emit in the %s build: %s' % (a, b, sorted(leak))))
            bad += len(leak)
    out['profile_sets'] = dict(profile={b: sorted(prof[b]) for b in bs}, pairs=leaks)
    out.setdefault('counts', {})['board_specific_unapproved'] = bad
    return F


def sh4(tree, out, L):
    F, info = [], {}
    pb, ne = out['scans'][PB], out['scans'][NEAT]
    # (1) switches: the PB686 profile is what boards/pb686/board.asm switches on.  The ledger names them; the test checks they are really defined there and that no other pb686-only
    #     switch has appeared (derived: defines in the pb686 board file that the neat board file does not have).  Anchored on the pb686 side, so a leak into neat cannot shrink the set.
    #     M16 K0a: N boards.  switches(b) = the defines of b's own files (board.asm + profile.inc) that are not in EVERY other board's; checked for each board whose
    #     ledger entry lists switches (today pb686 only).  With two boards this is exactly the old pb686-minus-neat set.
    prof = set(L['board_profiles'][PB]['switches'])
    tb = sorted(p.name for p in (tree / 'boards').iterdir() if (p / 'board.json').exists())
    D = {b: top_defines(tree, b) for b in tb}
    info['switches_derived'] = {}
    for b in tb:
        if 'switches' not in L['board_profiles'].get(b, {}):
            continue
        sw = set(L['board_profiles'][b]['switches'])
        others = [D[o] for o in tb if o != b]
        only = D[b] - (set.intersection(*others) if others else set())
        info['switches_derived'][b] = sorted(only)
        if sw - D[b]: F.append(('SH4-POPULATION', 'ledger %s switches %s are not defined in boards/%s/' % (b, sorted(sw - D[b]), b)))
        if not sw: F.append(('SH4-POPULATION', 'no %s profile switches in the ledger' % b))
        new_sw = (only - sw) - set(L['board_profiles'][b].get('other_%s_only_defines' % b, []))
        if new_sw: F.append(('SH4-POPULATION', 'boards/%s/ defines %s which not every other board does and the ledger does not name: add them to board_profiles.%s.switches' % (b, sorted(new_sw), b)))
    info['pb686_profile_switches'] = sorted(prof)
    leaked_defs = sorted((prof | {'M15_A1'}) & set(ne.defs))
    if leaked_defs: F.append(('SH4-DEFINE', 'PB686-profile switches are defined in the neat build: %s' % leaked_defs))
    # (2) modules: files only the pb686 include tree has
    pb_files = {f for f in pb.files if f.startswith('src/')} - {f for f in ne.files}
    info['pb686_only_files'] = sorted(pb_files)
    if not pb_files: F.append(('SH4-POPULATION', 'no PB686-only module found in the include trees'))
    # (3) symbols: global labels the pb686 build has because of its profile switches (code and data), speed core named by the D1h emitter
    glob = lambda sc: {x.text[:-1] for x in sc.ins if x.kind == 'label' and not x.text.startswith('.')}
    pbnp = S.Scan(tree, 'boards/%s/board.asm' % PB, (), ignore_defines=prof)
    pb_labels = glob(pb) - glob(pbnp)
    info['pb686_only_labels'] = len(pb_labels)
    speed = {L['board_profiles'][PB]['speed_control_core']}
    d1 = {e['routine'] for e in pb.emitters() if e['port'] == 0x64 and e['byte'] == 0xD1} - {e['routine'] for e in pbnp.emitters() if e['port'] == 0x64 and e['byte'] == 0xD1}
    if d1 != speed: F.append(('SH4-POPULATION', 'speed-control core derived from the pb686-profile D1h emitters %s != ledger %s' % (sorted(d1), sorted(speed))))
    spd = set(d1)
    grew = True
    while grew:
        grew = False
        for r in list(spd):
            for c in pb.call_sites(r):
                if c['routine'] in pb_labels and c['routine'] not in spd: spd.add(c['routine']); grew = True
    spd |= {l for l in pb_labels if re.search(r'spd|speed', l, re.I)}
    info['speed_control_set'] = sorted(spd)
    if not spd or not spd <= pb_labels: F.append(('SH4-POPULATION', 'speed-control set %s is empty or not PB686-profile-only' % sorted(spd)))
    # (4) no instruction in the neat view references any PB686-only label or the speed shadow fields
    neat_defined = glob(ne) | set(ne.equ) | set(ne.defs)
    refs = (pb_labels | {n for n in list(pb.equ) if re.match(r'SPD_', n)}) - neat_defined      # a name the neat build defines for itself (SPD_T/R/M have a neat value) is not a PB686 reference
    for x in ne.ins:
        if x.kind == 'ins':
            hit = operands_tokens(x) & refs
            if hit: F.append(('SH4-REFERENCE', 'neat code %s:%d references PB686-only symbol(s) %s' % (x.file, x.no, sorted(hit))))
    # (5) the neat view has no pb686-only emitter (checked again in board_profile_diff) and no speed routine
    if glob(ne) & spd: F.append(('SH4-SYMBOL', 'speed-control routines exist in the neat view: %s' % sorted(glob(ne) & spd)))
    # (6) the assembler's own output, when built
    if NEAT in out['lst'] and PB in out['lst']:
        def strip(l): return S.strip_comment(l)
        for board, positive in ((PB, True), (NEAT, False)):
            lst = out['lst'][board]
            mapnames = set()
            txt = (tree / 'build' / board / 'symbols.map').read_text(errors='replace')
            for l in txt.split('---- Section .text')[1].splitlines():
                mm = re.match(r'\s*([0-9A-F]+)\s+([0-9A-F]+)\s+(\S+)$', l)
                if mm: mapnames.add(mm.group(3))
            code_labels = {l for l in pb_labels if l in {x.text[:-1] for x in pb.ins if x.kind == 'label'}}
            present = {l for l in pb_labels if l in mapnames}
            body = chr(10).join(strip(t) for (_, bb, t, _) in lst.recs if bb)      # assembled lines only: NASM also lists the text of a false %ifdef branch
            in_lst = {l for l in pb_labels if re.search(r'(?<![\w.])%s(?![\w])' % re.escape(l), body)}
            mod_in_lst = {f for f in pb_files if re.search(re.escape(f), '\n'.join(t for (_, _, t, _) in lst.recs))}
            if positive:
                info['pb686_map_has_pb_labels'] = len(present)
                if not present or L['board_profiles'][PB]['speed_control_core'] not in mapnames:
                    F.append(('SH4-POPULATION', 'the pb686 symbols.map does not show the PB686-only symbols (%d found, core present=%s): the absence check on neat would be vacuous' % (len(present), L['board_profiles'][PB]['speed_control_core'] in mapnames)))
            else:
                info['neat_map_has_pb_labels'] = len(present)
                if present: F.append(('SH4-MAP', 'PB686-only symbols present in the neat symbols.map: %s' % sorted(present)[:8]))
                if in_lst: F.append(('SH4-LISTING', 'PB686-only symbols appear in the neat listing: %s' % sorted(in_lst)[:8]))
                if mod_in_lst: F.append(('SH4-LISTING', 'PB686-only module(s) included in the neat build: %s' % sorted(mod_in_lst)))
                if spd & mapnames: F.append(('SH4-MAP', 'speed-control routines in the neat symbols.map: %s' % sorted(spd & mapnames)))
                # D1h by bytes in the neat binary: only kbc_a20 may carry an 8042 D1h
                d1b = {e['routine_map'] for e in lst.outs() if e['port'] == 0x64 and e['byte'] == 0xD1}
                info['neat_binary_d1h_routines'] = sorted(d1b)
                if d1b - {'kbc_a20'}: F.append(('SH4-BINARY', 'neat binary has an 8042 D1h write outside kbc_a20: %s' % sorted(d1b)))
    return F, info


# ------------------------------------------------------------------------------------------------------------------------------------------ the checks
def codes(findings): return sorted({c for c, _ in findings})


# M18 FD-13 (2026-10-27, lead's request): the LISTING (bytes) view of the channel port helpers, Listing.chan_port / _chan_tail, on SYNTHETIC listing records
# (no build): a caller `call 0100h / mov al, 20h / out dx, al`; at 0100h the helper `mov dx, P` and `jmp short` to a tail at 0110h (pushf, push ds, push imm16,
# pop ds, test byte [m], 2, pop ds, jz, xor dl, 80h, popf, ret).  chan_out_port -> the port the bytes view gives that OUT (None = unresolved).
CHAN_TAIL_OK = [(0x110, b'\x9C', 'pushf'), (0x111, b'\x1E', 'push ds'), (0x112, b'\x68\xC0\x9F', 'push word 0x9FC0'), (0x115, b'\x1F', 'pop ds'),
                (0x116, b'\xF6\x06\x3D\x00\x02', 'test byte [0x3D], 2'), (0x11B, b'\x1F', 'pop ds'), (0x11C, b'\x74\x03', 'jz .p'), (0x11E, b'\x80\xF2\x80', 'xor dl, 0x80'),
                (0x121, b'\x9D', 'popf'), (0x122, b'\xC3', 'ret')]


def chan_helper(port=0x1F7, jmp_to=0x110):
    return [(0x100, b'\xBA' + port.to_bytes(2, 'little'), 'mov dx, 0x%X' % port), (0x103, b'\xEB' + bytes([(jmp_to - 0x105) & 0xFF]), 'jmp short 0x%X' % jmp_to)]


def chan_out_port(helper, tail, weaken=None):
    L = S.Listing.__new__(S.Listing)
    caller = [(0x200, b'\xE8' + ((0x100 - 0x203) & 0xFFFF).to_bytes(2, 'little'), 'call ata_pX'), (0x203, b'\xB0\x20', 'mov al, 0x20'), (0x205, b'\xEE', 'out dx, al')]
    L.recs = [(a, b, t, i + 1) for i, (a, b, t) in enumerate(helper + tail + caller)]
    L.syms = [(0x100, 'ata_pX'), (0x110, 'ata_pch'), (0x130, 'not_tail'), (0x200, 'red_caller')]
    L.symnames = {n for _, n in L.syms}
    if weaken == 'tail':
        L._chan_tail = lambda addr: True                 # the tail's shape check removed
    elif weaken == 'port':
        L.CHAN_PORTS = set(range(0x10000))               # the primary-ATA-port check removed
    o = [e for e in L.outs() if e['routine_map'] == 'red_caller']
    return o[0]['port'] if o else 'no OUT found'


def listing_chan_rows():
    # -> [(name, ok, msg)]: a control (the right shape resolves to 1F7h) and REDs, each unresolved with the shape check and resolved with that check removed
    tail2 = CHAN_TAIL_OK[:-2] + [(0x121, b'\x80\xF2\x80', 'xor dl, 0x80'), (0x124, b'\x9D', 'popf'), (0x125, b'\xC3', 'ret')]
    tail40 = CHAN_TAIL_OK[:7] + [(0x11E, b'\x80\xF2\x40', 'xor dl, 0x40')] + CHAN_TAIL_OK[8:]
    nontail = CHAN_TAIL_OK + [(0x130, b'\xB2\xF7', 'mov dl, 0xF7'), (0x132, b'\xC3', 'ret')]
    p = chan_out_port(chan_helper(), CHAN_TAIL_OK)
    rows = [('R9d-ctl FD-13 bytes view, control: a helper of the right shape (mov dx, 1F7h; jmp short to the tail) resolves to 1F7h', p == 0x1F7, 'port %r' % p)]
    for nm, helper, tail, weaken, want in (
            ('R9d a tail with a second xor dl, 80h', chan_helper(), tail2, 'tail', 0x1F7),
            ('R9e a tail whose xor is xor dl, 40h', chan_helper(), tail40, 'tail', 0x1F7),
            ('R9f a helper that loads a non-ATA port (mov dx, 3F2h)', chan_helper(0x3F2), CHAN_TAIL_OK, 'port', 0x3F2),
            ('R9g a helper whose jmp short lands on code that is not a channel tail (mov dl, F7h / ret)', chan_helper(jmp_to=0x130), nontail, 'tail', 0x1F7)):
        got, weak = chan_out_port(helper, tail), chan_out_port(helper, tail, weaken)
        rows.append(('%s (FD-13, bytes view): the OUT stays unresolved; with the %s check removed it resolves to %Xh, so the RED is real' % (nm, weaken, want),
                     got is None and weak == want, 'with the check %r, without %r' % (got, weak)))
    return rows


def red_job(mutations, with_build, boards, ledger, scan_defs):
    """One RED in its own scratch copy, in a process of its own -> the parts of full_run's answer that can be sent back"""
    tree = scratch_copy(mutations)
    try:
        r = full_run(tree, with_build=with_build, boards=boards, ledger=ledger, scan_defs=scan_defs)
    finally:
        shutil.rmtree(tree, ignore_errors=True)
    return dict(findings=r['findings'], built=r['built'])


def main():
    print('SAFEHW static: boards %s; ledger %s; NASM %s' % (BOARDS, LEDGER_PATH.name, 'present' if nasm_ok() else 'ABSENT'))
    check('SH-2', 'S0 boards derived from the tree are exactly the %d this ledger covers (board_profiles)' % len([k for k in LEDGER['board_profiles'] if k != 'note']), BOARDS == sorted(k for k in LEDGER['board_profiles'] if k != 'note'), BOARDS)      # M16 K0a: the ledger's board_profiles keys, not two typed names (same answer today)
    base_tree = scratch_copy()
    base = full_run(base_tree, with_build=True)
    nb = len(base['built'])
    built_all = nb == len(BOARDS) and all(v is True for v in base['built'].values())
    nobuild = not nasm_ok()
    A_findings = [(c, m) for c, m in base['findings'] if not c.startswith('LST-') and c not in ('BUILD', 'SH4-MAP', 'SH4-LISTING', 'SH4-BINARY')]
    B_findings = [(c, m) for c, m in base['findings'] if c.startswith('LST-') or c == 'BUILD']
    sh4_a = [(c, m) for c, m in base['findings'] if c.startswith('SH4-') and c not in ('SH4-MAP', 'SH4-LISTING', 'SH4-BINARY')] + [(c, m) for c, m in base['findings'] if c in ('BOARD-LEAK', 'PROFILE')]
    sh4_b = [(c, m) for c, m in base['findings'] if c in ('SH4-MAP', 'SH4-LISTING', 'SH4-BINARY')]
    # ---- S1.. SH-2 (a) on the real tree
    check('SH-2', 'S1 (a) source scan of both boards: no unledgered, denied, unresolved or stale emitter, no unledgered caller or dispatch (%d findings)' % len(A_findings),
          not [f for f in A_findings if not f[0].startswith('SH4') and f[0] not in ('BOARD-LEAK', 'PROFILE')], [f for f in A_findings if not f[0].startswith('SH4')][:5])
    ip = base['info'][PB]
    # ---- (c) derived counts
    cnt = collections.OrderedDict()
    cnt['ata_command_emitters'] = {b: base['info'][b]['ata_emitters'] for b in BOARDS}
    cnt['ata_command_emitters_disk_family'] = {b: base['info'][b]['ata_disk'] for b in BOARDS}
    cnt['ata_command_emitters_atapi_family'] = {b: base['info'][b]['ata_atapi'] for b in BOARDS}
    cnt['ata_commands_sent'] = ['%02Xh' % c for c in ip['ata_commands']]
    cnt['fdc_destructive_commands_sent'] = ip['fdc_destructive_seen']
    cnt['cmos_writer_routines'] = ip['cmos_writers']
    cnt['d1h_routines'] = {b: base['info'][b]['d1h_routines'] for b in BOARDS}
    cnt['fd_out_call_sites'] = ip['fd_out_call_sites']
    cnt['out_sites_total'] = {b: base['info'][b]['out_total'] for b in BOARDS}
    cnt['unresolved_dx_emitters'] = {b: base['info'][b]['unresolved_emitters'] for b in BOARDS}
    spec_believed_sites = 12                  # the spec fact table said 7; one of them was the never-called compare routine, out of the image since 0.95 (6). 2026-12-30: +2, hd_seek's SEEK and RECALIBRATE (8). 0.96: +3, READ / WRITE / SET MULTIPLE (11). 0.96: +1, SET FEATURES 82h in hd_ncmd (12)
    disk_sites = ip['ata_disk']
    check('SH-2', 'S2 (c) derived: ATA command emitters %s (disk family %s, ATAPI family %s); the spec fact table less the removed dead routine = the disk family (%s): ATAPI adds %d sites, FINDING F-1' % (cnt['ata_command_emitters'], cnt['ata_command_emitters_disk_family'], cnt['ata_command_emitters_atapi_family'], 'agrees' if disk_sites == spec_believed_sites else 'DISAGREES', ip['ata_atapi']),
          disk_sites == spec_believed_sites and ip['ata_other'] == 0, cnt)
    check('SH-2', 'S3 the ATA command bytes sent are exactly the ledger set and none is a security / format / vendor / capacity command: %s' % cnt['ata_commands_sent'],
          not [f for f in A_findings if f[0] in ('ATA-DENIED', 'ATA-UNLEDGERED', 'ATA-UNRESOLVED')], '')
    check('SH-2', 'S4 INT 13h WRITE (xfer) reachable only from AH %s; write mode DL=1 set only on AH %s; ATA AH=05h/06h/07h stays a bare refusal (closure %s instrs, no call/out)' % (ip['xfer_ah'], ip['write_mode_ah'], ip.get('format_refusal_closure')),
          not [f for f in A_findings if f[0] in ('DISPATCH', 'FORMAT-REFUSAL')], '')
    check('SH-2', 'S5 FDC: FORMAT TRACK reachable only from AH=05h and WRITE DATA only from AH=03h; FDC destructive commands sent %s; fd_out call sites %d; AL traced through pass-through routines %s' % (cnt['fdc_destructive_commands_sent'], cnt['fd_out_call_sites'], ip['fd_out_passthrough']),
          not [f for f in A_findings if f[0].startswith('FDC')], '')
    check('SH-2', 'S6 CMOS 70h/71h writers all ledgered (%s) and no literal index above 3Fh' % ', '.join(cnt['cmos_writer_routines']), not [f for f in A_findings if f[0].startswith('CMOS')], '')
    check('SH-2', 'S7 8042: every command byte ledgered, D1h only in %s' % cnt['d1h_routines'], not [f for f in A_findings if f[0].startswith('KBC')], '')
    check('SH-2', 'S8 ATAPI PACKET carries only ledgered CDB opcodes (PKT %s, blk_xfer %s); WRITE(10) 2Ah only behind the mode-bit-0 test' % (['%02X' % o for o in ip['pkt_opcodes']], ['%02X' % o for o in ip['blk_xfer_opcodes']]),
          not [f for f in A_findings if f[0] == 'ATAPI-CDB'], '')
    check('SH-2', 'S9 unresolved-DX emitters (%s) are only in ledgered routines, none names a sensitive port' % cnt['unresolved_dx_emitters'], not [f for f in A_findings if f[0] in ('PORT-UNRESOLVED', 'UNRES-MENTIONS-SENSITIVE')], '')
    # ---- (b)
    if nobuild or not built_all:
        check('SH-2', 'S10 (b) binary cross-check from -DSYMMAP builds', False, 'builds: %s' % base['built'], cnr=True)
    else:
        check('SH-2', 'S10 (b) binary: listing out-opcodes per routine == source scan; ATA emitters by bytes == source == ledger (%s listing OUTs, %s ATA); sensitive ports both ways' % (
              {b: base['info'][b]['listing_outs'] for b in BOARDS}, {b: base['info'][b]['listing_ata'] for b in BOARDS}), not B_findings, B_findings[:4])
    # ---- SH-4
    i4 = base.get('sh4', {})
    check('SH-4', 'S11 PB686 profile derived: defines %s; files %s; %s PB686-only labels, speed set %s' % (i4.get('pb686_profile_switches'), i4.get('pb686_only_files'), i4.get('pb686_only_labels'), i4.get('speed_control_set')),
          not [f for f in base['findings'] if f[0] == 'SH4-POPULATION'], [f for f in base['findings'] if f[0] == 'SH4-POPULATION'][:3])
    check('SH-4', 'S12 neat source view: no PB686 switch defined, no PB686-only module or label, no instruction references one, no PB686-profile emitter',
          not [f for f in base['findings'] if f[0] in ('SH4-DEFINE', 'SH4-REFERENCE', 'SH4-SYMBOL', 'BOARD-LEAK', 'PROFILE')], [f for f in base['findings'] if f[0] in ('SH4-DEFINE', 'SH4-REFERENCE', 'SH4-SYMBOL', 'BOARD-LEAK', 'PROFILE')][:3])
    if nobuild or not built_all:
        check('SH-4', 'S13 neat build: PB686 symbols and modules absent from symbols.map and listing', False, 'builds: %s' % base['built'], cnr=True)
    else:
        check('SH-4', 'S13 neat build: %s PB686-only symbols in neat symbols.map (pb686 map shows %s, so the check can see them); none in the listing; 8042 D1h in the neat binary only in %s' % (i4.get('neat_map_has_pb_labels'), i4.get('pb686_map_has_pb_labels'), i4.get('neat_binary_d1h_routines')), not sh4_b, sh4_b[:3])
    # ---- M15 tools10 (F-3): dead code stays dead
    dead_names = sorted(LEDGER['ata'].get('dead_code_asserted', {}))
    dead_f = [f for f in base['findings'] if f[0] in ('DEAD-REFERENCED', 'LST-DEAD-REFERENCED', 'DEAD-EMITTER', 'LST-DEAD-EMITTER') or (f[0] in ('STALE', 'LST-STALE') and 'dead' in f[1])]
    check('SH-2', 'S14 (a) dead code: ATA command emitters that nothing reaches: %s (ledger asserts %s; %s emitter routines looked at per board); a ledgered dead routine has 0 live references' % (
          sorted({r for b in BOARDS for r in base['info'][b]['unreachable_emitters'] if r not in base['info'][b]['known_unreachable']}) or 'none found beyond %s on boards without ATAPI' % sorted(LEDGER['ata'].get('unreachable_without_atapi', {})), dead_names or 'none', sorted({len(base['info'][b]['emitter_routines']) for b in BOARDS})),
          all(base['info'][b]['emitter_routines'] and base['info'][b]['unreachable_emitters'] == sorted(dead_names + base['info'][b]['known_unreachable']) and all(base['info'][b].get('dead_code', {}).get(n) == 0 for n in dead_names) for b in BOARDS)
          and not [f for f in dead_f if not f[0].startswith('LST-')], dead_f[:3] or {b: base['info'][b]['unreachable_emitters'] for b in BOARDS})
    if nobuild or not built_all:
        check('SH-2', 'S15 (b) dead code in the bytes', False, 'builds: %s' % base['built'], cnr=True)
    else:
        db = {b: base['info'][b].get('dead_bin') for b in BOARDS}
        lk = {b: base['info'][b].get('emitters_looked') for b in BOARDS}
        check('SH-2', 'S15 (b) dead code in the bytes: every routine that sends an ATA command is reached on every board (%s looked at; unreached: %s); ledgered dead routines: %s' % (
              sorted({len(v or []) for v in lk.values()}), [f for f in dead_f if f[0] == 'LST-DEAD-EMITTER'][:3] or 'none found', dead_names or 'none'),
              all(lk[b] and db[b] is not None and all(v['transfers'] == 0 for v in db[b].values()) and set(db[b]) == set(dead_names) for b in BOARDS)
              and not [f for f in dead_f if f[0].startswith('LST-')], dead_f[:3])
    # ---- REDs
    # Each RED scans (and often builds) every board in a scratch copy of its own, so they run side by side (SAFEHW_JOBS processes, at most 4 by default).
    # red() starts one and returns its future; settle() reports them all, in the order in which they were started.
    reds = collections.OrderedDict()
    pool = concurrent.futures.ProcessPoolExecutor(int(os.environ.get('SAFEHW_JOBS') or min(4, os.cpu_count() or 1)))
    pending = []

    def red(gate, name, mutations=(), expect=(), with_build=True, ledger=None, scan_defs=None, boards=BOARDS, note='', must=()):
        """must: substrings that one expected finding's message must all contain (so the RED is caught for the planted reason, not by a neighbour)"""
        fut = pool.submit(red_job, list(mutations), with_build, list(boards), ledger, scan_defs)
        pending.append((fut, gate, name, expect, note, must))
        return fut

    def settle():
        for a in pending:
            red_report(*a)
        pool.shutdown()

    def red_report(fut, gate, name, expect, note, must):
        r = fut.result()                        # an error in the job is raised here: never a quiet pass
        got = codes(r['findings'])
        hit = [c for c in got if any(c == e or c.startswith(e) for e in expect)]
        if must:
            hit = sorted({c for c, m in r['findings'] if c in hit and all(s in m for s in must)})
        a_hit = [c for c in hit if not c.startswith('LST-') and c != 'BUILD']
        b_hit = [c for c in hit if c.startswith('LST-')]
        ok = bool(hit)
        reds[name] = dict(caught=ok, codes=got, built=r['built'])
        cnr = False
        check(gate, 'RED %s: caught by %s%s%s' % (name, ','.join(hit) or 'NOTHING (gate is blind to this)', (' [source]' if a_hit else ''), (' [binary]' if b_hit else '')) + (' ' + note if note else ''), ok,
              [m for c, m in r['findings'] if c in hit][:2] or got)
    CMDOUT = '        mov dx, M3A_ATA_CMD\n        mov al, %s\n        out dx, al\n'
    red('SH-2', 'R1 a new OUT to the ATA command register in an unledgered routine (READ 20h)',
        [('src/storage/ata.inc', None, '\nred_new_ata_cmd:\n' + CMDOUT % '0x20' + '        ret\n')], ['ATA-UNLEDGERED', 'LST-ATA-UNLEDGERED', 'LST-MISMATCH'])
    red('SH-2', 'R2 an ATA security command byte (F4h SECURITY ERASE UNIT) at an existing emitter (m3a_ata_verify)',
        [('src/storage/ata.inc', '        mov     al, M3A_CMD_VERIFY\n        out     dx, al', '        mov     al, 0xF4\n        out     dx, al')], ['ATA-DENIED', 'LST-ATA-DENIED'])
    red('SH-2', 'R2b an ATA security command byte (F4h) at a NEW emitter',
        [('src/storage/ata.inc', None, '\nred_erase:\n' + CMDOUT % '0xF4' + '        ret\n')], ['ATA-DENIED', 'LST-ATA-DENIED'])
    red('SH-2', 'R2c the WRITE command byte moved to an unledgered routine (WRITE 30h in a new routine)',
        [('src/storage/ata.inc', None, '\nred_w:\n' + CMDOUT % 'M3A_CMD_WRITE' + '        ret\n')], ['ATA-UNLEDGERED', 'LST-ATA-UNLEDGERED'])
    red('SH-2', 'R2f 0.96: WRITE MULTIPLE (C5h) sent by the READ routine',
        [('src/storage/ata.inc', 'mov     al, M3A_CMD_READMUL', 'mov     al, M3A_CMD_WRITEMUL')], ['ATA-DENIED', 'LST-ATA-DENIED'], must=('C5h', 'm3a_ata_read'))
    red('SH-2', 'R2g 0.96: SET MULTIPLE MODE (C6h) in a new routine',
        [('src/storage/ata.inc', None, '\nred_setmul:\n' + CMDOUT % 'M3A_CMD_SETMUL' + '        ret\n')], ['ATA-DENIED', 'LST-ATA-DENIED'], must=('C6h', 'red_setmul'))
    red('SH-2', 'R2d 0.95: FORMAT TRACK (50h) in another MFM routine than mf_track (the Verify of mf_try)',
        [('src/storage/mfm.inc', '        mov al, 0x41\n        out dx, al', '        mov al, 0x50\n        out dx, al')], ['ATA-DENIED', 'LST-ATA-DENIED'], must=('mf_try',))
    red('SH-2', 'R2e 0.95: a second caller of mf_track (POST)',
        [('src/storage/mfm.inc', 'mf_own:                         ;', 'mf_red: call mf_track\n        ret\nmf_own:                         ;')], ['CALLER-UNLEDGERED'], with_build=False, must=('mf_track',))
    red('SH-2', 'R3 INT 13h AH=02h (read) can now set the xfer WRITE mode',
        [('src/core/int13.asm', '.read:  xor dl, dl\n        jmp .chs', '.read:  mov dl, 1\n        jmp .chs')], ['DISPATCH'], with_build=False)
    red('SH-2', 'R4 a second ATA WRITE caller: the ATA AH=05h refusal is completed with a write call',
        [('src/core/int13.asm', '.unsup: mov ah, 0x0C\n', '.unsup: call m3a_ata_write\n        mov ah, 0x0C\n')], ['FORMAT-REFUSAL', 'CALLER-UNLEDGERED'], with_build=False)
    # 2026-11-06: the early AH=05h-07h refusal under M19_BASEMEM has its own switch. With it off, hd_sel runs first and the
    # refusal's exit must reset HD_CUR through the locator (call priv_ds; no port since F-5170-PRIVLOC, the 2026-11-06 wording said "a port 70h write"):
    # S4's bare refusal (no call, no OUT) is lost, so the switch is load-bearing for S4.
    red('SH-2', 'R4b ibm5170 built with M19_NO_EARLYUNSUP: the AH=05h-07h refusal decided after hd_sel, its exit now calls the locator',
        [('boards/ibm5170/profile.inc', None, '\n%define M19_NO_EARLYUNSUP\n')], ['FORMAT-REFUSAL'], with_build=False, must=('ibm5170', 'priv_ds'))
    red('SH-2', 'R5 FDC WRITE DATA (45h) becomes reachable from INT 13h AH=04h (verify)',
        [('src/storage/floppy.inc', '.verify: mov byte [bp - 1], 0x46', '.verify: mov byte [bp - 1], 0x45')], ['FDC-DISPATCH', 'FDC-UNLEDGERED'], with_build=False)
    red('SH-2', 'R6 a new routine sends FDC WRITE DATA 45h through fd_out',
        [('src/storage/floppy.inc', None, '\nred_fdw:\n        mov al, 0x45\n        call fd_out\n        ret\n')], ['FDC-UNLEDGERED'], with_build=False)
    red('SH-2', 'R7 a new routine writes CMOS through OUT 71h',
        [('src/core/cmos.asm', None, '\nred_cmos:\n        mov al, 0x80\n        out 0x70, al\n        mov al, 0x55\n        out 0x71, al\n        ret\n')], ['CMOS-UNLEDGERED'], with_build=False)
    red('SH-2', 'R7b cmos_post, a ledgered writer, writes an index the ledger does not give it (the century write moved from 32h to 33h, another BIOS\'s byte on the PB686)',
        [('src/core/cmos.asm', '.cset:  mov ax, 0x2032', '.cset:  mov ax, 0x2033')], ['CMOS-UNLEDGERED'], with_build=False, must=('cmos_post', '0x33'))
    red('SH-2', 'R8 a new routine writes 8042 D1h (board-profiled routines only may)',
        [('src/core/m9b.asm', None, '\nred_d1:\n        mov al, 0xD1\n        out 0x64, al\n        ret\n')], ['KBC-UNLEDGERED'], with_build=False)
    red('SH-2', 'R9 an OUT whose DX the walk cannot resolve appears in an unledgered routine (could be 1F7h)',
        [('src/storage/ata.inc', None, '\nred_dx:\n        mov dx, bx\n        mov al, 0xF4\n        out dx, al\n        ret\n')], ['PORT-UNRESOLVED'], with_build=False)
    # M18 FD-13 (2026-10-27): the channel port helpers (src/storage/ata.inc ata_pX -> ata_pch) resolve, in both views, only while each is exactly a primary
    # port load and the tail changes DX by `xor dl, 0x80` alone; and an OUT after a call to an empty label that falls into something else is not given an earlier DX load
    red('SH-2', 'R9b FD-13: the channel tail changes DX a second way (add dl, 1 after its xor): its helpers no longer resolve, the ATA OUTs are unresolved',
        [('src/storage/ata.inc', '        xor dl, 0x80            ; 1F0h-1F7h -> 170h-177h, 3F6h -> 376h\n', '        xor dl, 0x80            ; 1F0h-1F7h -> 170h-177h, 3F6h -> 376h\n        add dl, 1\n')],
        ['PORT-UNRESOLVED', 'LST-MISMATCH', 'LST-OUTCOUNT'])
    red('SH-2', 'R9c FD-13: ata_pSTATUS stops being a helper (inc dx after its load); an OUT after `mov dx, 3F6h` / `call ata_pCMD` (an empty label falling into it) is not read as 3F6h',
        [('src/storage/ata.inc', 'ata_pSTATUS:\n        mov dx, M3A_ATA_STATUS\n', 'ata_pSTATUS:\n        mov dx, M3A_ATA_STATUS\n        inc dx\n'),
         ('src/storage/ata.inc', None, '\nred_fall:\n        mov dx, 0x3F6\n        call ata_pCMD\n        mov al, 0x20\n        out dx, al\n        ret\n')],
        ['PORT-UNRESOLVED'], with_build=False, must=('red_fall',))
    # M18 FD-13 (2026-10-27): the bytes view of the channel port helpers, on synthetic listing records (listing_chan_rows)
    for nm, ok, msg in listing_chan_rows():
        check('SH-2', nm, ok, msg)
    red('SH-2', 'R10 ATAPI WRITE(10) guard removed: the 2Ah opcode is no longer behind the mode-bit-0 test',
        [('src/storage/atapi.inc', '        test byte [bp - 12], 1\n        jz .op\n        mov al, 0x2A', '        nop\n        jz .op\n        mov al, 0x2A')], ['ATAPI-CDB'], with_build=False)
    red('SH-2', 'R5b a literal CMOS index above 3Fh (41h) written through cmos_wr',
        [('src/core/cmos.asm', None, '\nred_hi:\n        mov al, 0x41\n        call cmos_wr\n        ret\n')], ['CMOS-HIIDX'], with_build=False)
    red('SH-2', 'R5f a new routine reaches cmos_wr by a TAIL JUMP (as C22 cmos_commit does), index 41h',
        [('src/core/cmos.asm', None, '\nred_tj:\n        mov al, 0x41\n        jmp cmos_wr\n')], ['CMOS-HIIDX', 'CMOS-UNLEDGERED'], with_build=False)
    red('SH-2', 'R5c a routine jumps into the middle of the ATA WRITE emitter, past its entry checks',
        [('src/storage/ata.inc', None, '\nred_j:\n        jmp m3a_ata_write.sector_loop\n')], ['JUMP-INTO-SINK'], with_build=False)
    red('SH-2', 'R5d an unresolved-DX routine gains the ATA command port constant',
        [('src/core/serial.asm', 'ser_probe:                      ; DX = base; CF = 1 absent. LCR read-back always; the scratch register when the part has one (16450/16550A); a plain 8250 has none\n', 'ser_probe:                      ; DX = base; CF = 1 absent. LCR read-back always; the scratch register when the part has one (16450/16550A); a plain 8250 has none\n        mov bx, 0x1F7\n')], ['UNRES-MENTIONS-SENSITIVE'], with_build=False)
    red('SH-2', 'R5e a new fd_out caller with a non-literal command byte',
        [('src/storage/floppy.inc', None, '\nred_fdv:\n        mov al, [bp - 3]\n        call fd_out\n        ret\n')], ['FDC-NEW-CALLER'], with_build=False)
    # fd_ob (M15 FDSTATE): reachability is proven THROUGH the wrapper, not assumed
    red('SH-2', 'R6b a new routine sends FDC WRITE DATA 45h through the fd_ob wrapper (via the FD_OB alias)',
        [('src/storage/floppy.inc', None, '\nred_fdw2:\n        FD_BLK\n        mov al, 0x45\n        call FD_OB\n        ret\n')], ['FDC-UNLEDGERED'], with_build=False)
    red('SH-2', 'R6c the FDC command variable [bp-1] is sent through fd_ob from a routine other than fd_attempt',
        [('src/storage/floppy.inc', None, '\nred_fdv2:\n        mov al, [bp - 1]\n        call FD_OB\n        ret\n')], ['FDC-NEW-CALLER'], with_build=False)
    red('SH-2', 'R6d the wrapper stops passing its caller\'s AL through (fd_ob loads its own byte before fd_out)',
        [('src/storage/floppy.inc', '        jnz .x\n        call fd_out\n        sbb di, di', '        jnz .x\n        mov al, 0x45\n        call fd_out\n        sbb di, di')], ['FDC-WRAPPER'], with_build=False)
    red('SH-2', 'R6e FORMAT TRACK 4Dh sent through fd_ob from fd_attempt (the literal is ledgered for fd_fmt only)',
        [('src/storage/floppy.inc', '        call fd_mptr\n        and byte [0x3E], 0x7F\n        FD_BLK\n        mov al, [bp - 1]\n        call FD_OB', '        call fd_mptr\n        and byte [0x3E], 0x7F\n        FD_BLK\n        mov al, 0x4D\n        call FD_OB')], ['FDC-UNLEDGERED'], with_build=False)
    # B2-18 (Datum RESEARCH/ATLAS286-M17-FOLLOWUPS-2026-10-24.md): FPS-1's fps_step sends its caller's AL to fd_out (push ax ... pop ax); the AL must be traced back into fps_drive
    red('SH-2', 'R6f FPS-1: fps_drive passes WRITE DATA 45h (was SEEK 0Fh) to fd_out through fps_step\'s AL',
        [('src/storage/floppy.inc', '.sk:    mov al, 0x0F\n        mov ch, [bp-2]\n        call fps_step', '.sk:    mov al, 0x45\n        mov ch, [bp-2]\n        call fps_step')],
        ['FDC-UNLEDGERED'], with_build=False, must=('45h', 'fps_step', 'fd_out'))
    red('SH-2', 'R8b a new 8042 command byte (ABh) outside the ledgered POST routine',
        [('src/core/m9b.asm', None, '\nred_ab:\n        mov al, 0xAB\n        out 0x64, al\n        ret\n')], ['KBC-UNLEDGERED'], with_build=False)
    # (b) is blind to what (a) mis-evaluates: scan the neat source as if ATLAS_SPEED_CTL were defined while the neat BINARY is the real one
    r = red('SH-2', 'R11 the source scan is fed wrong switches (neat scanned as if ATLAS_SPEED_CTL were defined): only the binary check can notice',
            [], ['LST-OUTCOUNT', 'LST-MISMATCH'], scan_defs={NEAT: ('ATLAS_SPEED_CTL',)}, boards=[NEAT], note='(boards=neat only)') if nasm_ok() else None
    # ledger-side REDs
    bad = json.loads(LEDGER_PATH.read_text())
    bad['ata']['capabilities'].append({"name": "SECURITY ERASE UNIT", "byte": "0xF4", "class": "x", "emitters": ["m3a_ata_verify"]})
    red('SH-2', 'R12 a ledger that lists a denied command byte is refused', [], ['LEDGER-SELF'], with_build=False, ledger=bad, boards=[NEAT])
    stale = json.loads(LEDGER_PATH.read_text())
    stale['ata']['capabilities'].append({"name": "FAKE", "byte": "0x24", "class": "x", "emitters": ["no_such_routine"]})
    red('SH-2', 'R13 a stale ledger entry (no emitter exists) is refused', [], ['STALE'], with_build=False, ledger=stale, boards=[NEAT])
    # SH-4 REDs
    r = red('SH-4', 'R14 a PB686 speed write reachable from neat: neat board file defines ATLAS_SPEED_CTL (+ KBC_RMW)',
            [('boards/86box-neat/profile.inc', '%define ATLAS_OWN_CMOS ', '%define ATLAS_SPEED_CTL\n%define ATLAS_KBC_RMW\n%define ATLAS_OWN_CMOS ')],      # M16 K0a: the defines live in profile.inc (was board.asm, anchor '%define ATLAS_NEAT\n')
            ['SH4-DEFINE', 'SH4-SYMBOL', 'SH4-MAP', 'SH4-LISTING', 'SH4-BINARY', 'BOARD-LEAK', 'PROFILE'])
    red('SH-4', 'R15 neat code calls the PB686 speed routine (spd_apply) unconditionally',
        [('src/chipset/neat/neat.asm', None, '\nred_neat_speed:\n        call spd_apply\n        ret\n')], ['SH4-REFERENCE'], with_build=False)
    red('SH-4', 'R16 neat gains a D1h write outside kbc_a20 (binary view)',
        [('src/core/m9b.asm', None, '\nred_neat_d1:\n        mov al, 0xD1\n        out 0x64, al\n        ret\n')], ['SH4-BINARY', 'KBC-UNLEDGERED'], boards=BOARDS)
    # M15 tools10 (F-3): every way of reaching a routine the ledger calls dead must FAIL.  0.95: the ledger has none left, so one is planted, with its ledger entry.
    ATA = 'src/storage/ata.inc'
    dn = 'red_dead'
    led = json.loads(json.dumps(LEDGER))
    led['ata']['dead_code_asserted'] = {dn: 'planted by the RED fixtures'}
    plant = '\nred_dead:\n.sector_loop:\n        nop\n        ret\n'
    tree = scratch_copy([(ATA, None, plant)])
    try:
        r = full_run(tree, with_build=False, ledger=led)
    finally:
        shutil.rmtree(tree, ignore_errors=True)
    check('SH-2', 'R17 control: the planted dead routine, referenced by nothing, raises no dead-code finding', not [c for c, _ in r['findings'] if 'DEAD' in c], [f for f in r['findings'] if 'DEAD' in f[0]][:3])
    r = red('SH-2', 'R17 a new routine CALLS the dead routine %s (direct call; source and bytes)' % dn,
            [(ATA, None, plant + '\nred_dead_call:\n        call %s\n        ret\n' % dn)], ['DEAD-REFERENCED', 'LST-DEAD-REFERENCED'], ledger=led)
    got = codes(r.result()['findings'])
    if nobuild:
        check('SH-2', 'R17-bin the bytes view catches the call on its own (LST-DEAD-REFERENCED)', False, 'no NASM', cnr=True)
    else:
        check('SH-2', 'R17-bin the bytes view catches the call on its own (LST-DEAD-REFERENCED), as well as the source view (DEAD-REFERENCED)', 'LST-DEAD-REFERENCED' in got and 'DEAD-REFERENCED' in got, got)
    for tag, what, code in (('R17b', 'a TAIL JUMP to %s' % dn, '\nred_dead_tj:\n        jmp %s\n' % dn),
                            ('R17c', 'a TABLE word `dw %s` (a dispatch / jump / vector table entry: reachable through data)' % dn, '\nred_dead_tab:\n        dw m3a_ata_read, %s\n' % dn),
                            ('R17d', 'its address loaded into a register and called indirectly (`mov si, %s` / `call si`)' % dn, '\nred_dead_ptr:\n        mov si, %s\n        call si\n        ret\n' % dn),
                            ('R17e', 'a call through a %%define alias of %s' % dn, '\n%%define RED_DEAD_ALIAS %s\nred_dead_alias:\n        call RED_DEAD_ALIAS\n        ret\n' % dn),
                            ('R17f', 'a jump INTO the middle of %s (its .sector_loop)' % dn, '\nred_dead_mid:\n        jmp %s.sector_loop\n' % dn)):
        red('SH-2', '%s %s' % (tag, what), [(ATA, None, plant + code)], ['DEAD-REFERENCED'], with_build=False, ledger=led)
    red('SH-2', 'R17g the routine before %s does not end in a ret and falls through into it' % dn,
        [(ATA, None, '\nred_before:\n        nop' + plant)], ['DEAD-REFERENCED'], with_build=False, ledger=led)
    # 0.95: an unreachable emitter must be found although the ledger lists it as an emitter (so no other check can be the one that catches it)
    led2 = json.loads(json.dumps(LEDGER))
    for cap in led2['ata']['capabilities']:
        if cap['name'] == 'READ SECTORS':
            cap['emitters'].append('red_dead_emit')
    led2['ata']['disk_family_emitters_expected'].append('red_dead_emit')
    red('SH-2', 'R17h a new routine sends an ATA command and nothing reaches it', [(ATA, None, '\nred_dead_emit:\n' + CMDOUT % 'M3A_CMD_READ' + '        ret\n')],
        ['DEAD-EMITTER', 'LST-DEAD-EMITTER'], ledger=led2, must=('red_dead_emit',))
    red('SH-2', 'R17i the removed compare routine back in the image (-DM19_NO_DEADCMP)', [], ['DEAD-EMITTER', 'LST-DEAD-EMITTER'],
        with_build=False, scan_defs={b: ('M19_NO_DEADCMP',) for b in BOARDS}, must=('m3a_ata_readcmp',))
    settle()
    # ---- RED roll-up per gate
    for gate in ('SH-2', 'SH-4'):
        pass
    print('PASS %(PASS)d FAIL %(FAIL)d COULD-NOT-RUN %(COULD-NOT-RUN)d' % {k: tally[k] for k in ('PASS', 'FAIL', 'COULD-NOT-RUN')})
    def gate_status(g):
        sts = [s for _, s in results.get(g, [])]
        if not sts: return 'COULD-NOT-RUN'
        if 'FAIL' in sts: return 'FAIL'
        if 'COULD-NOT-RUN' in sts: return 'COULD-NOT-RUN'
        return 'PASS'
    unapproved_ata = len([1 for c, _ in A_findings if c in ('ATA-DENIED', 'ATA-UNLEDGERED', 'ATA-UNRESOLVED', 'CALLER-UNLEDGERED')])
    unapproved_fdc = len([1 for c, _ in A_findings if c.startswith('FDC')])
    out = dict(
        gates={'SH-2': gate_status('SH-2'), 'SH-4': gate_status('SH-4')},
        counts=dict(ata_command_emitters=cnt['ata_command_emitters'], ata_command_emitters_disk_family=cnt['ata_command_emitters_disk_family'],
                    ata_command_emitters_atapi_family=cnt['ata_command_emitters_atapi_family'], ata_commands_sent=cnt['ata_commands_sent'],
                    unapproved_ata_commands=unapproved_ata, unapproved_fdc_destructive_commands=unapproved_fdc,
                    unapproved_board_specific_writes=base.get('counts', {}).get('board_specific_unapproved'),
                    fdc_destructive_commands_sent=cnt['fdc_destructive_commands_sent'], out_sites_total=cnt['out_sites_total']),
        reds={k: v['caught'] for k, v in reds.items()},
        checks={g: [list(t) for t in v] for g, v in results.items()},
        sh4_trace='not run here: the behaviour-trace item of SH-4 needs a port-write trace of the neat image (dynamic)',
        findings_open=['F-1 ATAPI PACKET (A0h) sites and SCSI WRITE(10) in blk_xfer are outside the spec fact table (7 ATA sites)',
                       'F-2 CMOS writers beyond cmos_commit/RTC: shutdown byte 0Fh, ext-mem size 30h/31h, POST cmos_post, ROM-monitor c_cmos; c_cmos (serial.asm:990-1008) masks the index with 7Fh, so the monitor cmos-set command can write 40h-7Fh, against the pb686 board.asm comment that Atlas never writes above 3Fh (T8); whether T8 covers the monitor was not checked',
                       'F-3 closed in 0.95: m3a_ata_readcmp is out of the image (M19_NO_DEADCMP puts it back)'],
    )
    print('SAFEHW-STATIC ' + json.dumps(out, sort_keys=True))
    shutil.rmtree(base_tree, ignore_errors=True)
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] else 0))      # UXP2 UX-X-01: a could-not-run check exits 2, never 0


if __name__ == '__main__':
    main()
