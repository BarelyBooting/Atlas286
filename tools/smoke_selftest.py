# SPDX-License-Identifier: MIT
"""A3: the smoke harness tested in BOTH directions with fixture suites (no emulator, about 10 seconds): python tools/smoke.py --selftest
Each case builds a tiny directory of test_*.py, runs the real harness on it (tools/smoke.py --s0 --tests-dir DIR --baseline FILE) and reads report.json.
The cases that must come out RED / REFUSED / COULD-NOT-RUN / flagged are as load-bearing as the green one: a harness that cannot say any of them would pass everything."""
import json, pathlib, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent

def run(smoke):
    tmp = pathlib.Path(tempfile.mkdtemp(prefix='smoke-selftest-'))
    results = []
    def case(name, files, baseline, want_status, want_code, want_flag=None, row='s0/test_x', want_detail=None, want_metrics=None, want_info=None, want_verdict=None, want_out=(), want_not_out=()):
        d = tmp / name; d.mkdir()
        for fn, body in files.items(): (d / fn).write_text(body, encoding='utf-8')
        bf = tmp / (name + '.json')
        if baseline is not None: bf.write_text(json.dumps({'schema': 1, 'frozen': {}, 'rows': baseline, 'history': []}), encoding='utf-8')
        out = tmp / ('out-' + name)
        r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'smoke.py'), '--only', r'^s0/test_|^s0/suites', '--tests-dir', str(d), '--baseline', str(bf), '--out-dir', str(out)], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
        rep = None
        for p in out.glob('*/report.json'): rep = json.loads(p.read_text(encoding='utf-8'))
        st = {x['id']: x for x in rep['rows']} if rep else {}
        got = st.get(row, {}).get('status')
        flags = [f[1] for f in rep['count_changes']] if rep else []
        x = st.get(row, {})
        ok = got == want_status and r.returncode == want_code and (want_flag is None or any(want_flag in f for f in flags)) and (want_detail is None or want_detail in x.get('detail', ''))
        ok = ok and all(x.get('metrics', {}).get(k) == v for k, v in (want_metrics or {}).items()) and all(x.get('info', {}).get(k) == v for k, v in (want_info or {}).items())
        ok = ok and (want_verdict is None or (rep or {}).get('verdict') == want_verdict)
        miss_out = [s for s in want_out if s not in r.stdout] + [f'NOT {s}' for s in want_not_out if s in r.stdout]
        ok = ok and not miss_out
        results.append((ok, name, f'row {row} -> {got} (wanted {want_status}), exit {r.returncode} (wanted {want_code}), flags {flags}'
                        + (f', console lacks {miss_out}: {r.stdout.strip()[-400:]!r}' if miss_out else '')
                        + (f', verdict {(rep or {}).get("verdict")} (wanted {want_verdict})' if want_verdict else '')
                        + (f', metrics {x.get("metrics")} (wanted {want_metrics})' if want_metrics else '') + (f', info {x.get("info")} (wanted {want_info})' if want_info else '')
                        + (f', detail {x.get("detail", "")[:160]!r} (wanted to contain {want_detail!r})' if want_detail else '')))
    green = {'test_x.py': "print('PASS a'); print('PASS b')\n"}
    case('green', green, {'s0/test_x': {'passed': 2, 'failed': 0, 'rc': 0}}, 'PASS', 2)          # exit 2: a fixture run is a partial run and can never be GREEN
    case('red-fail-line-exit1', {'test_x.py': "import sys\nprint('PASS a'); print('FAIL b'); sys.exit(1)\n"}, {'s0/test_x': {'passed': 1, 'failed': 1, 'rc': 1}}, 'FAIL', 1)
    case('red-pass-lines-but-exit1', {'test_x.py': "import sys\nprint('PASS a'); sys.exit(1)\n"}, None, 'FAIL', 1)
    case('empty-population-zero-tests', {'test_x.py': "print('nothing to see here')\n"}, None, 'REFUSED', 3)
    case('crash-before-any-pass-is-a-fail-not-a-refusal', {'test_x.py': "import sys\nprint('Traceback: the build under test killed this suite')\nsys.exit(1)\n"}, None, 'FAIL', 1)
    case('empty-population-no-suites', {'readme.txt': 'no tests in this directory\n'}, None, 'REFUSED', 3, row='s0/suites')
    case('could-not-run-missing-module', {'test_x.py': "import module_that_does_not_exist_anywhere\nprint('PASS a')\n"}, None, 'COULD-NOT-RUN', 2)
    case('count-changed-fewer', green, {'s0/test_x': {'passed': 3, 'failed': 0, 'rc': 0}}, 'FAIL', 1, want_flag='COUNT-CHANGED passed: baseline 3, now 2')
    case('count-changed-more', {'test_x.py': "for i in range(5): print('PASS', i)\n"}, {'s0/test_x': {'passed': 2, 'failed': 0, 'rc': 0}}, 'FAIL', 1, want_flag='COUNT-CHANGED passed: baseline 2, now 5')
    case('new-suite-not-in-baseline', green, {}, 'FAIL', 1, want_flag='NEW-ROW')
    case('deliberate-fail-lines-are-baselined', {'test_x.py': "print('PASS a'); print('FAIL deliberate RED line')\n"}, {'s0/test_x': {'passed': 1, 'failed': 1, 'rc': 0}}, 'PASS', 2)
    case('deliberate-fail-lines-changed', {'test_x.py': "print('PASS a'); print('FAIL deliberate RED line'); print('FAIL another')\n"}, {'s0/test_x': {'passed': 1, 'failed': 1, 'rc': 0}}, 'FAIL', 1, want_flag='COUNT-CHANGED failed')
    # UXP2 FRZ-6 (UX-T-03, UX-X-01, UX-X-02): the suite's own COULD-NOT-RUN lines are counted (metric cnr). Before the fix only ^PASS / ^FAIL were counted, so (a) was a PASS row.
    b1 = {'s0/test_x': {'passed': 1, 'failed': 0, 'rc': 0}}
    case('cnr-line-exit0-is-not-a-pass', {'test_x.py': "print('PASS a'); print('COULD-NOT-RUN b | the instrument is absent')\n"}, b1, 'COULD-NOT-RUN', 2,
         want_detail='1 COULD-NOT-RUN line(s) in the suite', want_metrics={'cnr': 1}, want_verdict='INCOMPLETE')
    case('cnr-line-exit2-no-fail-line', {'test_x.py': "import sys\nprint('PASS a'); print('COULD-NOT-RUN b | the instrument is absent'); sys.exit(2)\n"}, None, 'COULD-NOT-RUN', 2,
         want_detail='the suite exited 2 with 0 FAIL lines and 1 COULD-NOT-RUN line(s)', want_metrics={'cnr': 1}, want_verdict='INCOMPLETE')
    case('cnr-line-exit1-no-fail-line', {'test_x.py': "import sys\nprint('PASS a'); print('COULD-NOT-RUN b | why'); print('COULD-NOT-RUN c | why'); sys.exit(1)\n"}, None, 'COULD-NOT-RUN', 2,
         want_detail='the suite exited 1 with 0 FAIL lines and 2 COULD-NOT-RUN line(s)', want_metrics={'cnr': 2})
    case('fail-line-wins-over-cnr', {'test_x.py': "import sys\nprint('PASS a'); print('FAIL b'); print('COULD-NOT-RUN c | why'); sys.exit(1)\n"}, None, 'FAIL', 1, want_metrics={'cnr': 1, 'failed': 1})
    case('cnr-hides-no-change-in-deliberate-fail-lines', {'test_x.py': "print('PASS a'); print('FAIL deliberate RED line'); print('FAIL another'); print('COULD-NOT-RUN c | why')\n"},
         {'s0/test_x': {'passed': 1, 'failed': 1, 'rc': 0}}, 'FAIL', 1, want_flag='COUNT-CHANGED failed')
    case('cnr-with-unchanged-deliberate-fail-lines', {'test_x.py': "print('PASS a'); print('FAIL deliberate RED line'); print('COULD-NOT-RUN c | why')\n"},
         {'s0/test_x': {'passed': 1, 'failed': 1, 'rc': 0}}, 'COULD-NOT-RUN', 2)
    case('only-cnr-lines-is-cnr-not-refused', {'test_x.py': "print('COULD-NOT-RUN everything | no instrument on this machine')\n"}, None, 'COULD-NOT-RUN', 2, want_metrics={'cnr': 1})
    case('info-could-not-run-scope-note-is-not-counted', {'test_x.py': "print('PASS a'); print('INFO  could-not-run in U: iron only')\n"}, b1, 'PASS', 2, want_metrics={'cnr': 0})
    # UX-X-04: REDs caught are counted into info.reds_caught (informational: never in the metrics, so no freeze records it and no verdict depends on it)
    case('reds-caught-is-informational', {'test_x.py': "print('PASS a'); print('PASS RED BUG_X caught'); print('CAUGHT BUG_Y | e'); print('RED-CAUGHT BUG_Z'); print('NOT CAUGHT BUG_W')\n"},
         {'s0/test_x': {'passed': 2, 'failed': 0, 'rc': 0}}, 'PASS', 2, want_info={'reds_caught': 3})
    # UXP2 console (UX-T-06, UX-T-07): a row that is not PASS gets its full reason and its log on indented lines, a "Not PASS:" list comes before the verdict,
    # and the verdict line says why. tools/smoke-red-demo.sh greps ^(VERDICT|EXPECT-RED|REFUSED|  s[01]/...): the new lines must not match it (checked below).
    long_fail = "import sys\nprint('PASS a'); print('FAIL b'); sys.exit(1)\n"
    case('console-fail-row-shows-reason-log-and-not-pass-list', {'test_x.py': long_fail}, {'s0/test_x': {'passed': 1, 'failed': 1, 'rc': 1}}, 'FAIL', 1,
         want_out=('    the suite exited 1 (1 FAIL lines)', '    log: ', 'Not PASS:', '   - s0/test_x: FAIL', 'VERDICT RED (first FAIL: s0/test_x): '))
    case('console-cnr-verdict-says-why', {'test_x.py': "print('PASS a'); print('COULD-NOT-RUN b | why')\n"}, b1, 'COULD-NOT-RUN', 2,
         want_out=('VERDICT INCOMPLETE (1 COULD-NOT-RUN row(s); partial selection: this cannot be GREEN): ', '   - s0/test_x: COULD-NOT-RUN'))
    case('console-partial-green-verdict-says-why', green, {'s0/test_x': {'passed': 2, 'failed': 0, 'rc': 0}}, 'PASS', 2,
         want_out=('VERDICT INCOMPLETE (partial selection: this cannot be GREEN): ',), want_not_out=('    log: ', 'Not PASS:'))
    case('console-refused-verdict-says-why', {'test_x.py': "print('nothing to see here')\n"}, None, 'REFUSED', 3, want_out=('VERDICT REFUSED (first REFUSED: s0/test_x): ',))
    def cli(name, args, want_code, want_out=(), want_first=None):
        r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'smoke.py'), *args], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
        miss = [s for s in want_out if s not in r.stdout]
        first = (r.stdout.strip().splitlines() or [''])[0]
        ok = r.returncode == want_code and not miss and (want_first is None or first.startswith(want_first))
        results.append((ok, name, f'exit {r.returncode} (wanted {want_code}); first line {first[:120]!r}' + (f' (wanted to start {want_first!r})' if want_first else '') + (f'; console lacks {miss}' if miss else '')))
        return r.stdout
    # UX-T-02: a --freeze usage error is a refusal (exit 3, REFUSED), not INCOMPLETE's exit 2. It returns before any row runs.
    cli('freeze-without-reason-is-refused', ['--freeze'], 3, want_first='REFUSED: --freeze needs --reason')
    cli('freeze-partial-is-refused', ['--freeze', '--reason', 'selftest', '--s0'], 3, want_first='REFUSED: --freeze needs --reason')
    # UX-T-01: --help names the exit codes (the same four as tools/smoke.sh, tools/smoke.ps1 and docs/A3.md) and every flag has a line of help
    h = cli('help-names-exit-codes-and-flags', ['--help'], 0, want_out=('Exit codes: 0 GREEN', '1 RED', '2 INCOMPLETE', '3 REFUSED', 'A COULD-NOT-RUN row is never green', 'report.md'))
    import re as _re
    try:
        bare = [x.option_strings for x in smoke.build_parser()._actions if not x.help]
        results.append((not bare, 'help-every-flag-has-help', f'flags with no help text: {bare}'))
    except Exception as e:
        results.append((False, 'help-every-flag-has-help', f'{type(e).__name__}: {e}'))
    # the demo grep of tools/smoke-red-demo.sh sees the same lines as before: row lines, VERDICT, REFUSED; never a continuation line or the Not PASS list
    demo = _re.compile(r'^(VERDICT|EXPECT-RED|REFUSED|  s[01]/.*(FAIL|REFUSED|COULD-NOT-RUN|PASS))')
    d2 = tmp / 'demo-grep'; d2.mkdir(); (d2 / 'test_x.py').write_text(long_fail, encoding='utf-8')
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'smoke.py'), '--only', r'^s0/test_', '--tests-dir', str(d2), '--baseline', str(tmp / 'none.json'), '--out-dir', str(tmp / 'out-demo-grep')], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    hit = [l for l in r.stdout.splitlines() if demo.match(l)]
    want_hit = [l for l in r.stdout.splitlines() if l.startswith('  s0/') or l.startswith('VERDICT')]
    results.append((hit == want_hit and len(hit) == 2 and any(l.startswith('    ') for l in r.stdout.splitlines()), 'red-demo-grep-sees-only-row-and-verdict-lines', f'matched {hit}'))
    # UX-T-02 (refused --freeze: verdict word and exit code agree) and UX-T-05 (the follow-on reason of an S1 row whose image was not built or was refused):
    # both are reached only from a full or an S1 run, which this self-test does not start, so their helpers are driven here in-process
    try:
        v, c, msg = smoke.freeze_refused('RED')
        results.append((v == 'REFUSED' and c == 3 and msg.startswith('REFUSED: ') and 'this run was RED' in msg and 'unchanged' in msg, 'refused-freeze-verdict-is-REFUSED', f'{v} {c} {msg!r}'))
    except Exception as e:
        results.append((False, 'refused-freeze-verdict-is-REFUSED', f'{type(e).__name__}: {e}'))
    try:
        R = {f's1/build/{m}': smoke.Row(f's1/build/{m}', 's1') for m in smoke.BOARD}
        R['s1/build/ami286'].set(smoke.PASS, 'built'); R['s1/build/pb286'].set(smoke.REFUSED, 'frozen image set refused')
        msg = smoke.no_image_reason(R)
        results.append((msg == 'no image under test: s1/build/pb286 is REFUSED, see its entry in this report' and 'did not build' not in msg, 'no-image-reason-names-the-build-row', repr(msg)))
    except Exception as e:
        results.append((False, 'no-image-reason-names-the-build-row', f'{type(e).__name__}: {e}'))
    # M15 SMOKEFIX: exact staging, the staged-hash guard and the frozen-image mode, driven both ways (tools/smoke_stagetest.py; no emulator). A COULD-NOT-RUN line there is reported, never counted as OK.
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'smoke_stagetest.py')], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    last = (r.stdout.strip().splitlines() or [''])[-1]
    results.append((r.returncode == 0 and ' 0 FAIL 0 COULD-NOT-RUN' in last, 'staging-guard-and-frozen-mode (tools/smoke_stagetest.py)', f'exit {r.returncode}, {last}'))
    bad = [r for r in results if not r[0]]
    for ok, name, msg in results: print(('OK   ' if ok else 'BAD  ') + name + ': ' + msg)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"SELFTEST {'PASS' if not bad else 'FAIL'}: {len(results) - len(bad)}/{len(results)} cases behaved as required")
    return 1 if bad else 0
