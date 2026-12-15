#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""SAFEHW report (M15 gate, D88): python tools/safehw-report.py --out DIR [--root DIR] [--bench-doc FILE] [--static-output FILE] [--dyn-output FILE]
Runs tests/test_m15_safehw_static.py and tests/test_m15_safehw_dyn.py (the dyn file may be absent: SH-1, SH-3 and SH-5 are then COULD-NOT-RUN), reads the final line each prints
(`SAFEHW-STATIC {json}`, `SAFEHW-DYN {json}`) and writes SAFEHW-REPORT.md and SAFEHW-REPORT.json into DIR.  One line per SH-1..SH-5 and SH-B: PASS / FAIL / COULD-NOT-RUN, kept apart.
A test that is missing, crashed, timed out or printed no final line is COULD-NOT-RUN, never PASS.  The verdict is GREEN only when every line is PASS; COULD-NOT-RUN never contributes to GREEN.
--static-output / --dyn-output take the captured stdout of a run instead of running it (used by tests/test_m15_safehw_report.py to drive the verdict logic both ways).
Exit status: 0 = GREEN, 1 = not GREEN (RED or INCOMPLETE; the console Verdict line says which).  This report authorises nothing: no burn, no bench act, no release (R-STANDING-1)."""
import sys, os, re, json, hashlib, pathlib, subprocess, datetime, argparse
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent)); import relcheck      # D248: the one stamp-width helper

GATES = ['SH-1', 'SH-2', 'SH-3', 'SH-4', 'SH-5', 'SH-B']
PASS, FAIL, CNR = 'PASS', 'FAIL', 'COULD-NOT-RUN'
SHB_HEADING = re.compile(r'^#{1,4}\s+.*\bSH-B\b.*$', re.M)
# every SH-B rule, checked by content in the section that follows the heading (spec gate SH-B)
SHB_RULES = [
    ('valuable floppies physically write-protected', r'(?is)floppies.{0,60}physically\s+write-protected'),
    ('sacrificial disks labelled ATLAS TEST MEDIA / DATA MAY BE DESTROYED', r'ATLAS TEST MEDIA / DATA MAY BE DESTROYED'),
    ('historically valuable hard disks disconnected', r'(?is)historically\s+valuable\s+hard\s+disks.{0,40}disconnected'),
    ('first storage-write testing on disposable media', r'(?is)first\s+storage-write\s+testing.{0,60}disposable\s+media'),
    ('no "this drive has a backup" exception', r'(?is)no\s+.{0,3}this\s+drive\s+has\s+a\s+backup.{0,3}\s+exception'),
    ('rules hold until SH-1 to SH-3 are GREEN', r'(?is)until\s+SH-1.{0,40}SH-3.{0,40}GREEN'),
    ('IBM 5170 first boot with the original hard disk disconnected', r'(?is)IBM\s+5170.{0,200}original\s+hard\s+disk\s+disconnected'),
]


def norm(v):
    """a status from a test's JSON -> PASS / FAIL / COULD-NOT-RUN (anything unrecognised is COULD-NOT-RUN)"""
    if isinstance(v, dict):
        v = v.get('status', v.get('result', v.get('verdict')))
    if isinstance(v, bool):
        return PASS if v else FAIL
    if isinstance(v, str):
        u = v.strip().upper().replace('_', '-').replace(' ', '-')
        if u in (PASS, FAIL, CNR): return u
        if u in ('OK', 'GREEN'): return PASS
        if u in ('RED',): return FAIL
        if u in ('CNR', 'COULD-NOT-RUN', 'COULDNOTRUN', 'SKIP', 'SKIPPED', 'NOT-RUN'): return CNR
    return CNR


def gate_value(d, gate):
    """find a gate's value in a test's JSON: top level, or under gates/results/status; key spellings SH-1 / SH1 / sh_1"""
    if not isinstance(d, dict): return None
    want = re.sub(r'[^A-Z0-9]', '', gate.upper())
    for scope in (d, d.get('gates'), d.get('results'), d.get('status')):
        if isinstance(scope, dict):
            for k, v in scope.items():
                if re.sub(r'[^A-Z0-9]', '', str(k).upper()) == want: return v
    return None


def final_json(text, tag):
    """the LAST line `TAG {json}` of a test's output -> (dict|None, why)"""
    last = None
    for ln in text.splitlines():
        if ln.startswith(tag + ' '): last = ln[len(tag) + 1:]
    if last is None: return None, 'no `%s {json}` line in the output' % tag
    try: return json.loads(last), ''
    except Exception as e: return None, 'unparseable `%s` line: %s' % (tag, e)


def run_test(root, rel, timeout=1500):
    p = root / rel
    if not p.is_file(): return None, 'test file absent: %s' % rel
    try:
        r = subprocess.run([sys.executable, str(p)], cwd=root, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, '%s timed out after %ds' % (rel, timeout)
    return r.stdout + ('\n' + r.stderr if r.returncode and not r.stdout.strip() else ''), 'exit %d' % r.returncode


def shb_check(doc):
    """SH-B is PASS only if the bench sheet has an SH-B section whose CONTENT states every rule.  -> (status, detail)"""
    if not doc.is_file(): return CNR, 'bench sheet not found: %s' % doc
    t = doc.read_text(encoding='utf-8', errors='replace')
    m = SHB_HEADING.search(t)
    if not m: return FAIL, 'no section headed SH-B in %s' % doc.name
    nxt = re.search(r'^## ', t[m.end():], re.M)
    sec = t[m.start(): m.end() + (nxt.start() if nxt else len(t) - m.end())]
    miss = [name for name, rx in SHB_RULES if not re.search(rx, sec)]
    if miss: return FAIL, 'SH-B section present but missing rule(s): ' + '; '.join(miss)
    return PASS, 'SH-B section "%s" states all %d rules' % (m.group(0).strip('# ').strip(), len(SHB_RULES))


def git(root, *a):
    try:
        r = subprocess.run(['git', *a], cwd=root, capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ''
    except Exception:
        return ''


def build_report(root, static_text, dyn_text, bench_doc, notes_in=None, base='a152740'):
    lines = {}                 # gate -> dict(status, detail)
    notes = list(notes_in or [])
    sj, swhy = (None, '')
    if static_text is None: swhy = 'static test did not run'
    else: sj, swhy = final_json(static_text, 'SAFEHW-STATIC')
    dj, dwhy = (None, '')
    if dyn_text is None: dwhy = 'dynamic test did not run'
    else: dj, dwhy = final_json(dyn_text, 'SAFEHW-DYN')
    for g in GATES:
        if g == 'SH-B':
            st, det = shb_check(bench_doc)
        elif g in ('SH-2', 'SH-4'):
            v = gate_value(sj, g) if sj else None
            st, det = (norm(v), 'tests/test_m15_safehw_static.py') if v is not None else (CNR, swhy or 'gate missing from the static output')
            if g == 'SH-4' and st == PASS:
                # the spec's third SH-4 evidence item is a behaviour trace of the neat image; the static test does not run one.  It comes from the dyn test under SH-4 (or SH-4-TRACE), else the line is not PASS.
                tv = gate_value(dj, 'SH-4') if dj else None
                tt = gate_value(dj, 'SH-4-TRACE') if dj else None
                tr = tt if tt is not None else tv
                if tr is None: st, det = CNR, 'static evidence PASS (link exclusion, no references, absent from neat symbols/listing); the behaviour-trace item (no PB686-specific I/O at run time) was not reported by the dynamic test'
                else:
                    ts = norm(tr)
                    st = ts if ts != PASS else PASS
                    det = 'static evidence PASS; behaviour trace %s (dynamic test)' % ts
        else:
            v = gate_value(dj, g) if dj else None
            st, det = (norm(v), 'tests/test_m15_safehw_dyn.py') if v is not None else (CNR, dwhy or 'gate missing from the dynamic output')
        lines[g] = dict(status=st, detail=det)
    counts = {}
    cs = (sj or {}).get('counts', {}) if sj else {}
    cd = (dj or {}).get('counts', {}) if isinstance(dj, dict) and isinstance(dj.get('counts', {}), dict) else {}
    def cnt(key, *alts):
        for k in (key,) + alts:
            if k in cs: return cs[k]
        return CNR
    counts['ATA command emitters (source scan, per board)'] = cnt('ata_command_emitters')
    counts['  of which disk family / ATAPI family'] = '%s / %s' % (cnt('ata_command_emitters_disk_family'), cnt('ata_command_emitters_atapi_family'))
    counts['ATA command bytes sent'] = cnt('ata_commands_sent')
    counts['unapproved ATA commands (static)'] = cnt('unapproved_ata_commands')
    counts['unapproved FDC destructive commands (static)'] = cnt('unapproved_fdc_destructive_commands')
    counts['unapproved board-specific writes (static)'] = cnt('unapproved_board_specific_writes')
    counts['FDC destructive commands present (static)'] = cnt('fdc_destructive_commands_sent')
    for k in ('unapproved_ata_commands', 'unapproved_fdc_destructive_commands', 'unapproved_board_specific_writes'):
        counts['%s (dynamic trace)' % k.replace('_', ' ')] = cd.get(k, CNR if dj is None else 'not reported')
    statuses = [lines[g]['status'] for g in GATES]
    if FAIL in statuses: verdict, vwhy = 'RED', 'at least one gate FAILed'
    elif CNR in statuses: verdict, vwhy = 'INCOMPLETE', 'no gate FAILed but %d line(s) COULD-NOT-RUN; COULD-NOT-RUN never contributes to GREEN' % statuses.count(CNR)
    else: verdict, vwhy = 'GREEN', 'every line PASS'
    # ROM-changing fixes: YES when a gate FAILed (a defect is claimed and a src/ change may be needed); NO when none did.  The src/boards diff vs the base is reported as a fact beside it.
    changed = git(root, 'diff', '--stat', base, 'HEAD', '--', 'src', 'boards') if git(root, 'rev-parse', '--verify', '-q', base) else None
    rom_fix = 'YES' if FAIL in statuses else 'NO'
    rom_basis = ('a gate FAILed: triage whether the cause is in src/ (a real defect, fixed under RED-first) or in a test' if rom_fix == 'YES'
                 else 'no gate FAILed' + ('' if CNR not in statuses else ' (%d line(s) COULD-NOT-RUN, so this says nothing about them)' % statuses.count(CNR)))
    return dict(generated=datetime.datetime.now().isoformat(timespec='seconds'), head=relcheck.head7(root) or 'nogit', base=base,
                src_boards_diff_vs_base=('none' if changed == '' else (changed if changed is not None else 'base not found')),
                ledger_sha256=hashlib.sha256((root / 'tests' / 'safehw-ledger.json').read_bytes()).hexdigest() if (root / 'tests' / 'safehw-ledger.json').is_file() else None,
                lines=lines, counts=counts, rom_changing_fixes_required=rom_fix, rom_basis=rom_basis, verdict=verdict, verdict_why=vwhy,
                open_findings=(sj or {}).get('findings_open', []), reds_static=(sj or {}).get('reds', {}), notes=notes)


def render_md(r):
    o = ['# SAFEHW report (M15 gate, D88)', '',      # UX-T-15: the verdict is the question the report answers, so it comes first
         '## Verdict: %s' % r['verdict'], '', r['verdict_why'] + '.', '',
         'Generated %s from commit %s (base %s). Authorises nothing: no burn, no bench act, no release.' % (r['generated'], r['head'], r['base']),
         'Ledger `tests/safehw-ledger.json` sha256 %s.' % r['ledger_sha256'], '',
         '## Gates', '']
    for g in GATES:
        o.append('* **%s: %s** - %s' % (g, r['lines'][g]['status'], r['lines'][g]['detail']))
    o += ['', '## Derived counts', '']
    for k, v in r['counts'].items():
        o.append('* %s: %s' % (k, json.dumps(v) if not isinstance(v, str) else v))
    o += ['', 'ROM-changing fixes required: %s' % r['rom_changing_fixes_required'], '', 'Basis: %s. Changes under src/ and boards/ since base: %s.' % (r['rom_basis'], r['src_boards_diff_vs_base'].replace('\n', ' | '))]
    if r['open_findings']:
        o += ['', '## Open findings (for the owner; none of them is a FAIL by itself)', ''] + ['* ' + f for f in r['open_findings']]
    if r['reds_static']:
        o += ['', '## RED fixtures of the static test', ''] + ['* %s: %s' % (k, 'caught' if v else 'NOT CAUGHT') for k, v in r['reds_static'].items()]
    if r['notes']:
        o += ['', '## Notes', ''] + ['* ' + n for n in r['notes']]
    return '\n'.join(o) + '\n'


def console_lines(r, out):
    """UX-T-13/14: the console lines.  A non-PASS gate shows its reason; the ROM-changing line never reads as a bare NO unless the verdict is GREEN"""
    o = []
    for g in GATES:
        s = r['lines'][g]['status']
        o.append('%s: %s' % (g, s) if s == PASS else '%s: %s - %s' % (g, s, ' '.join(str(r['lines'][g]['detail']).split())[:100]))
    n = [r['lines'][g]['status'] for g in GATES].count(CNR)
    fix = r['rom_changing_fixes_required']
    if fix == 'NO' and r['verdict'] != 'GREEN' and n:
        fix = 'NO FAIL SEEN (%d line(s) COULD-NOT-RUN say nothing about it)' % n
    o.append('ROM-changing fixes required: %s' % fix)
    o.append('Report: %s' % (pathlib.Path(out) / 'SAFEHW-REPORT.md'))
    o.append('Verdict: %s (%s)' % (r['verdict'], r['verdict_why']))
    return o


def main(argv=None):
    ap = argparse.ArgumentParser(description='SAFEHW report (M15 gate, D88): runs the SAFEHW static and dynamic tests (or reads their captured output) and writes SAFEHW-REPORT.md and SAFEHW-REPORT.json. '
                                 'This report authorises nothing: no burn, no bench act, no release.',
                                 epilog='Exit: 0 GREEN; 1 RED or INCOMPLETE (the console Verdict line and the first lines of SAFEHW-REPORT.md say which); this report authorises nothing.')
    ap.add_argument('--out', required=True, help='directory for SAFEHW-REPORT.md and SAFEHW-REPORT.json (created if missing)')
    ap.add_argument('--root', default=str(pathlib.Path(__file__).resolve().parent.parent), help='the repository to judge (default: the tree this tool is in)')
    ap.add_argument('--bench-doc', default=None, help='the bench sheet checked for the SH-B rules (default: docs/M15-BENCH-SHEET-2026-10-13.md, else docs/M15-SAFEHW-BENCH-RULES.md)')
    ap.add_argument('--static-output', default=None, help='captured stdout of the static test, used instead of running it')
    ap.add_argument('--dyn-output', default=None, help='captured stdout of the dynamic test, used instead of running it')
    ap.add_argument('--base', default='a152740', help='commit the src/ and boards/ diff is counted against (default: %(default)s)')
    a = ap.parse_args(argv)
    root = pathlib.Path(a.root)
    notes = []
    if a.static_output: st = pathlib.Path(a.static_output).read_text(errors='replace')
    else:
        st, why = run_test(root, 'tests/test_m15_safehw_static.py'); notes.append('static test: ' + why)
    if a.dyn_output: dy = pathlib.Path(a.dyn_output).read_text(errors='replace')
    else:
        dy, why = run_test(root, 'tests/test_m15_safehw_dyn.py'); notes.append('dynamic test: ' + why)
    doc = pathlib.Path(a.bench_doc) if a.bench_doc else root / 'docs' / 'M15-BENCH-SHEET-2026-10-13.md'
    if not doc.is_file() and not a.bench_doc: doc = root / 'docs' / 'M15-SAFEHW-BENCH-RULES.md'
    r = build_report(root, st, dy, doc, notes, a.base)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'SAFEHW-REPORT.md').write_text(render_md(r), encoding='utf-8')
    (out / 'SAFEHW-REPORT.json').write_text(json.dumps(r, indent=1, sort_keys=True), encoding='utf-8')
    print('\n'.join(console_lines(r, out)))
    return 0 if r['verdict'] == 'GREEN' else 1


if __name__ == '__main__':
    sys.exit(main())
