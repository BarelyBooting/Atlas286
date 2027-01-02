#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""CI suite runner: runs the suites named in a list file and classifies each one with tools/m16_test.py's own rules (PASS lines, FAIL lines,
COULD-NOT-RUN lines, exit code, the deliberate-RED counts in tools/smoke-baseline.json).  It adds no rule of its own.

    python tools/ci_suites.py .github/ci-suites.txt --shard 2 [--log-dir DIR] [--timeout SECONDS]

The list file has one suite name per line (tests/<name>.py), '#' comments, and `[shard N]` headings; a line before any heading belongs to every shard.
Words after the name are handed to the suite as its arguments (`test_m15_imgmatrix --part 1/2`).
A line `<name> cnr: <text>` declares the one case of that suite that cannot run in this repository: its COULD-NOT-RUN line begins `COULD-NOT-RUN <text>`.
When that is the only thing wrong (exit 2, some PASS lines, no other COULD-NOT-RUN line, no unexpected FAIL) the suite is reported as COULD-NOT-RUN
(declared), counted apart and never as a PASS, and it does not turn the job red. Anything else in that suite is judged as without the declaration.
Exit codes: 0 every suite PASS, declared cases aside | 1 some FAIL | 2 no FAIL but some undeclared COULD-NOT-RUN (a suite that could not run, or a name that
is not in tests/, or an empty population, is never a pass; nor is a list with no PASS at all) | 3 usage.  Prints one line per suite and a summary table; writes each suite's full output to DIR/<name>.log."""
import argparse, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import m16_test as m  # noqa: E402


def read_list(path, shard):
    """-> [(suite, with its arguments if it has any, declared COULD-NOT-RUN text or None)]"""
    names, cur = [], None
    for raw in pathlib.Path(path).read_text(encoding='utf-8').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        h = re.fullmatch(r'\[shard (\d+)\]', line)
        if h:
            cur = int(h.group(1))
        elif cur is None or shard is None or cur == shard:
            name, _, text = line.partition(' cnr:')
            if ' cnr:' in line and not text.strip():
                sys.exit('%s: %s: an empty cnr: text would match every line' % (path, name))
            names.append((name.strip(), text.strip() or None))
    return names


def declared_only(r, text):
    """True when the declared case is the only thing that kept this result from PASS"""
    lines, g = m.CNR_LINE.findall(r['log']), r['metrics']
    return bool(text) and r['status'] == m.CNR and g.get('rc') == 2 and g.get('passed', 0) > 0 and len(lines) == 1 and lines[0].startswith('COULD-NOT-RUN ' + text)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('list')
    ap.add_argument('--shard', type=int)
    ap.add_argument('--log-dir', default='ci-logs')
    ap.add_argument('--timeout', type=int, default=900)
    a = ap.parse_args(argv)
    names = read_list(a.list, a.shard)
    if not names:
        print('COULD-NOT-RUN empty suite list (an empty population is not a pass)')
        return 2
    logs = pathlib.Path(a.log_dir)
    logs.mkdir(parents=True, exist_ok=True)
    expect = m.load_expected_fail()
    rows = []
    ndecl = nplanted = 0
    for entry, text in names:
        n, *args = entry.split()
        label = ' '.join([n, *args])
        p = ROOT / 'tests' / (n + '.py')
        if not p.exists():
            rows.append((label, m.CNR, 0.0, 'no such suite: tests/%s.py' % n))
            print('%-13s %s  %s' % (m.CNR, label, rows[-1][3]), flush=True)
            continue
        r = m.run_one(ROOT, p, a.timeout, defs=args, expect_fail=expect.get(n, 0))
        planted = r['metrics'].get('planted', 0)      # set only when the FAIL lines are the recorded deliberate ones and the suite exited 0
        nplanted += planted
        head = 'NOTE %d %s; the count matches tools/smoke-baseline.json.\n' % (planted, m.PLANTED) if planted else ''
        log = n + ''.join('_' + re.sub(r'[^\w-]', '-', x.lstrip('-')) for x in args) + '.log'      # two parts of one suite: two logs
        (logs / log).write_text(head + r['log'], encoding='utf-8', errors='replace')
        if declared_only(r, text):
            ndecl += 1
            r['detail'] = 'DECLARED, the rest passed (%d PASS): %s' % (r['metrics']['passed'], r['detail'])
        rows.append((label, r['status'], r['seconds'], r['detail']))
        print('%-13s %-24s %7.1f s  %s' % (r['status'], label, r['seconds'], r['detail']), flush=True)
    npass = sum(1 for r in rows if r[1] == m.PASS)
    print('\nSUMMARY %d suites: %d PASS, %d FAIL, %d COULD-NOT-RUN (%d of them declared in the list), %.0f s' % (
        len(rows), npass, sum(1 for r in rows if r[1] == m.FAIL), sum(1 for r in rows if r[1] == m.CNR), ndecl, sum(r[2] for r in rows)))
    if nplanted:
        print('NOTE %d %s. A real failure shows as a suite marked FAIL above.' % (nplanted, m.PLANTED))
    # a FAIL outranks a COULD-NOT-RUN
    return 1 if any(r[1] == m.FAIL for r in rows) else (2 if sum(1 for r in rows if r[1] == m.CNR) > ndecl or not npass else 0)


if __name__ == '__main__':
    sys.exit(main())
