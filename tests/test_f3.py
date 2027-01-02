# SPDX-License-Identifier: MIT
"""F3 under Unicorn: the BDA / CMOS audit (tools/f3/audit.py) as a gated suite. Usage: python tests/test_f3.py [-DBUG_...]      exit 1 on FAIL (a -D switch is applied to the build under audit: the clean checks must then FAIL).   F3_BOARD=86box-neat for the NEAT image (default pb686).
The audit is a mechanical diff: every BDA (40:00-FF) and CMOS byte that ROM code reads or writes during a cold POST, a script of INT calls and one Setup save, attributed to a ROM symbol, against the IBM map and
a list of explained writes (tools/f3/ibm_maps.py). The gate is "zero unexplained". Checks A* = the clean build; N* = the gate must RESPOND (rules removed, so the same observations become unexplained);
R* = RED builds (an extra BDA / EBDA / CMOS-reserved write) must be caught; the population (bytes touched) must be non-empty, an empty audit is a refusal, not a pass.
The IBM map is written from public references, not re-read from IBM originals (M9d said so for the BDA): the audit proves the BIOS agrees with THAT table, nothing more. Logic only, not iron."""
import sys, os, re, json, subprocess, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools/f3')
import audit, ibm_maps
board = os.environ.get('F3_BOARD', 'pb686')
defs = tuple(a for a in sys.argv[1:] if a.startswith('-D'))        # a RED switch given on the command line (tools/smoke.py --red) is applied to the build under audit
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)

def run_classify(defs=()):
    m, img, syms = audit.run(list(defs), board)
    return m, audit.classify(m, syms)

m, (bda_rows, cmos_rows, unexpl) = run_classify(defs)
nbw = sum(1 for r in bda_rows if r[3]); nbr = sum(1 for r in bda_rows if r[2]); ncw = sum(1 for r in cmos_rows if r[3]); ncr = sum(1 for r in cmos_rows if r[2])
check('A1 the audit has a population: BDA bytes read and written, CMOS indexes read and written are all non-zero (an empty audit would be a refusal)', min(nbw, nbr, ncw, ncr) > 0, f'BDA read {nbr} written {nbw}; CMOS read {ncr} written {ncw}')
check('A2 the clean build runs the whole script: cold POST reached INT 19h, no INT call raised, Setup saved (the 8042 reset pulse ended it)', not m.errors and getattr(m, 'setup_saved', False), f'errors={m.errors} saved={getattr(m, "setup_saved", None)}')
check('A3 ZERO unexplained accesses (BDA writes, CMOS writes, reads of unmapped bytes)', not unexpl, f'{len(unexpl)} unexplained; first {unexpl[:2]}')
check('A4 the IBM tables list every BDA byte 40:00-FF and every CMOS index 00-7F (no "unmapped" owner)', all(ibm_maps.IBM_BDA(o)['owner'] != 'unmapped' for o in range(0x100)) and all(ibm_maps.IBM_CMOS(i)['owner'] != 'unmapped' for i in range(0x80)), '')
bad = []
for kind, rules, ibm, top in (('BDA', ibm_maps.RULES_BDA, ibm_maps.IBM_BDA, 0x100), ('CMOS', ibm_maps.RULES_CMOS, ibm_maps.IBM_CMOS, 0x80)):
    for r in rules:
        for o in range(r['lo'], r['hi'] + 1):
            ow = ibm(o)['owner']
            if (kind, o, r.get('ruling')) == ('BDA', 0x12, 'D320'): continue      # the one accepted exception: 40:12 holds the private block's home (N5 shows the gate still sees it)
            if ow in ('reserved', 'LAN', 'DOS/applications', 'unmapped', 'model-specific') and not (r.get('zero_only') or r.get('unchanged_only')):
                bad.append((kind, hex(o), ow, r['why'][:40]))
check('A5 rule sanity: no explanation authorises a CHANGING write to a byte IBM lists as reserved / LAN / application-owned (only zero writes or unchanged write-backs may touch those)', not bad, str(bad[:3]))
wr = [(o, s) for (op, o), d in m.bda.items() if op == 'w' for (s, ph) in d if not s.startswith('EXTERNAL') and (s, True) in m.bdaval[('w', o)]]
viol = [(hex(o), s) for o, s in wr if (0xA1 <= o <= 0xFF) or o in (0x0E, 0x0F)]
check('A6 D18 as the special case, read from the raw log and NOT from the rule table: no ROM code wrote a non-zero byte to 40:A1-FF or 40:0E-0F', not viol and len(wr) > 10, f'{len(wr)} non-zero BDA writes seen; violations {viol[:3]}')
names = {s for d in list(m.bda.values()) + list(m.cm.values()) for (s, ph) in d}
raw = sorted(n for n in names if n.startswith('F000:'))
check('A7 every ROM accessor of the BDA / CMOS is a named symbol (attribution works; no bare addresses)', not raw and len(names) > 20, f'{len(names)} accessors; unnamed {raw[:3]}')

# ---- the gate must respond: the same observations with rules removed
save_b, save_c = audit.RULES_BDA, audit.RULES_CMOS
try:
    audit.RULES_BDA, audit.RULES_CMOS = [], []
    _, _, u_all = audit.classify(m, m.syms)
    check('N1 with every explanation removed the same run is unexplained: at least one unexplained write per BDA byte written and per CMOS index written', len(u_all) >= nbw + ncw, f'{len(u_all)} unexplained vs {nbw} + {ncw} bytes written')
    audit.RULES_BDA = [r for r in save_b if not re.search(r'int09', r['who'])]
    audit.RULES_CMOS = save_c
    _, _, u_kb = audit.classify(m, m.syms)
    bdaw = [u for u in u_kb if u['what'] == 'BDA write']
    check('N2 dropping only the INT 09h rules: 40:17 written by int09 becomes unexplained and every newly unexplained write is a keyboard-owned byte or a keyboard routine', any(u['byte'] == '40:17' and u['by'].startswith('int09') for u in bdaw) and bdaw and all(u['owner'] == 'keyboard' for u in bdaw), f'{len(bdaw)} unexplained, owners {sorted({u["owner"] for u in bdaw})}')
    audit.RULES_BDA = save_b
    audit.RULES_CMOS = [r for r in save_c if not (r['lo'] <= 0x2E <= r['hi'])]
    _, _, u_cm = audit.classify(m, m.syms)
    check('N3 dropping the checksum rule: the CMOS checksum write (2Eh by cmos_commit) becomes unexplained', any(u.get('index') == '2E' and u['by'].startswith('cmos_commit') for u in u_cm), f'{[(u.get("index") or u.get("byte"), u["by"]) for u in u_cm][:3]}')
    audit.RULES_CMOS = save_c
    audit.RULES_BDA = [r for r in save_b if r.get('ruling') != 'D320']
    _, _, u_hm = audit.classify(m, m.syms)
    check('N5 dropping the 40:12 exception (D320): the home of the private block becomes unexplained, and nothing else does', bool(u_hm) and len(save_b) - len(audit.RULES_BDA) == 1 and all(u.get('byte') == '40:12' for u in u_hm), f'{[(u.get("byte") or u.get("index"), u["by"]) for u in u_hm][:4]}')
    audit.RULES_BDA = save_b
    audit.RULES_CMOS = [r for r in save_c if not r.get('unchanged_only')]
    _, _, u_un = audit.classify(m, m.syms)
    rsv = sorted({u['index'] for u in u_un if u.get('owner') == 'reserved' and u['what'] == 'CMOS write'})
    if 'c22_own' in m.syms:
        # M15 C22 (2026-10-14): on a foreign-CMOS image with the masked commit (c22_own present) no reserved byte is written at all, so the unchanged-write-back rules have
        # nothing to explain here; the control that they are load-bearing runs where the commit still writes the whole image (F3_BOARD=86box-neat, or -DM15_NO_C22)
        check('N4 (C22) the masked commit writes no reserved CMOS byte at all, so the unchanged-write-back rules explain nothing on this image', not rsv, f'reserved indexes written: {rsv[:8]}')
    else:
        check('N4 the unchanged-write-back rules are load-bearing: without them the clean run write-back of the reserved CMOS bytes (the commit writes the whole image) is unexplained', len(rsv) > 0 and all(not u.get('changed') for u in u_un if u.get('owner') == 'reserved' and u['what'] == 'CMOS write'), f'reserved indexes written back unchanged: {rsv[:8]}')
finally:
    audit.RULES_BDA, audit.RULES_CMOS = save_b, save_c

# ---- RED builds: each extra write must be caught (exit status 1 from the tool, the named byte unexplained)
for d, what, test in (('-DBUG_WRITE_BDA_B0', 'a private byte at 40:B0 (D18: nothing at 40:A1-FF)', lambda u: any(x.get('byte') == '40:B0' for x in u)),
                      ('-DBUG_WRITE_0E', 'an EBDA segment at 40:0E-0F (D18)', lambda u: any(x.get('byte') in ('40:0E', '40:0F') for x in u)),
                      ('-DBUG_F3_CMOS_RESERVED', 'a CMOS byte IBM lists reserved (1Bh)', lambda u: any(x.get('index') == '1B' and x['what'] == 'CMOS write' for x in u))):
    r = subprocess.run([sys.executable, 'tools/f3/audit.py', d, '--board', board], capture_output=True, text=True, encoding='utf-8', errors='replace', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
    ur = [json.loads(l[len('UNEXPLAINED '):]) for l in r.stdout.splitlines() if l.startswith('UNEXPLAINED ')]
    check(f'R {d}: {what} is caught: tools/f3/audit.py exits 1 and names it unexplained', test(ur) and r.returncode == 1, f'exit {r.returncode}, {len(ur)} unexplained: {[(x.get("byte") or x.get("index"), x["by"]) for x in ur[:3]]}')
print(f"RESULT {tally['PASS']} pass {tally['FAIL']} fail")
sys.exit(1 if tally['FAIL'] else 0)
