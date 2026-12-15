# SPDX-License-Identifier: MIT
"""D134 live proof of tools/mutscore.py on real suites (the owner, 2026-10-23).  Evidence label: U (Unicorn and tool level; no iron).
Usage: python tests/mutscore_live.py [--work <work folder>]     (about 10 min; takes one run slot like mutscore; run by hand, the output kept as evidence)
Not a test_*.py: premerge and the mutscore S0 set do not run it.  tests/test_mutscore.py holds the cheap checks; this one runs the runner itself.
  L1  fix 1: the FULL run of test_m13_iochk, whose only FAIL lines are its 3 deliberate RED lines, is PASS (the ec9b45d baseline scored it FAIL).
  L2  fix 2: the FULL run of test_m12_release gets no NASMENV and is PASS, not contaminated (the ec9b45d baseline: FAIL, its releases refused under NASMENV).
  L3  the release-mutant RED: test_m12_release under BUG_REL_NODEF reaches the suite through the committed source define and is scored from the suite's own
      verdict: FAIL lines of its own, applied, not contaminated, and classify() makes the switch KILLED by test_m12_release.
  L4  the old way, for contrast: the same suite on FULL with the pre-D134 environment (NASMENV -MD, ATLAS_NASMENV_TESTMODE=1) meets the D124-F1 refusal, as the
      ec9b45d baseline did: contaminated() is True, so no switch it judges could score.
  L5  the two mechanisms build the same mutant: for BUG_PIC_BASE and BUG_REL_NODEF, the comparison pair (source define and NASMENV, both stamped <base>+ on
      one date) is byte-identical on every board; BUG_PIC_BASE's differs from FULL stamped the same way (the comparison can fail).  The first run of this
      script (2026-10-23) compared the committed mutant with the base build and failed on the commit stamp: that is why the pair exists.
  L6  the working copy is back at its base commit, clean, after all of it."""
import sys, os, pathlib, subprocess, argparse, types, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import mutscore as M

tally = collections.Counter()
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300], flush=True)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--work', default=os.path.join(__import__('tempfile').gettempdir(), 'atlas286-mutscore-live')); a = ap.parse_args()
    slot = None
    if os.environ.get('MUTSCORE_SLOT_HELD') != '1':
        slot = M.take_slot()
        if not slot: print('COULD-NOT-RUN: no run slot free under %s' % M.SLOTS); return 2
        print('[live] holding run slot %s' % slot, flush=True)
    try:
        R = M.Runner(types.SimpleNamespace(work=a.work, timeout=None))
        wd = R.m16.make_workdir(pathlib.Path(a.work) / 'dw' / 'k0')
        base = M.git('rev-parse', 'HEAD', cwd=wd)
        print('[live] working copy %s at %s; release-capable: %s' % (wd, base[:7], ' '.join(sorted(R.release))), flush=True)
        try:
            r1 = R.run_suite(wd, 0, 'test_m13_iochk', None)
            check('L1 FULL test_m13_iochk: PASS with its deliberate FAIL lines (%d expected)' % R.expect.get('test_m13_iochk', 0),
                  r1['status'] == M.PASS and r1['metrics'].get('failed') == R.expect.get('test_m13_iochk') and r1['mechanism'] == 'NASMENV' and r1['applied'], r1)
            r2 = R.run_suite(wd, 0, 'test_m12_release', None)
            check('L2 FULL test_m12_release: release-capable, no NASMENV, PASS, not contaminated', 'test_m12_release' in R.release and r2['status'] == M.PASS and r2['mechanism'] == 'source' and not r2['contaminated'], r2)
            r3 = R.run_suite(wd, 0, 'test_m12_release', 'BUG_REL_NODEF')
            check('L3 test_m12_release under BUG_REL_NODEF: the suite\'s own FAIL lines, applied, not contaminated',
                  r3['status'] == M.FAIL and r3['metrics'].get('failed', 0) >= 1 and r3['applied'] and not r3['contaminated'] and M.is_kill(r3), r3)
            nb = R.build_boards(wd, 0, 'BUG_REL_NODEF'); fb = R.build_boards(wd, 0, None)
            sb = R.build_boards(wd, 0, 'BUG_REL_NODEF', mode='source'); cb = R.build_boards(wd, 0, 'BUG_REL_NODEF', mode='nasmenv-dirty')
            builds = {b: dict(nb[b], full_sha256=fb[b]['sha256'], source_sha256=sb[b]['sha256'], nasmenv_cmp_sha256=cb[b]['sha256']) for b in nb}
            c = M.classify(builds, [r3], {'test_m12_release': {'status': r2['status'], 'assembles': True}}, True, 'name+contract')
            check('L3 classify: BUG_REL_NODEF KILLED by test_m12_release, scored from its behaviour', c['cls'] == M.KILLED and c['killers'] == ['test_m12_release'], c)
            e, _ = R.env(0, None); e['ATLAS_NASMENV_TESTMODE'] = '1'      # the ec9b45d FULL baseline's environment (with a define, the release-defaults guard refuses first)
            p = subprocess.run([sys.executable, str(wd / 'tests' / 'test_m12_release.py')], cwd=wd, env=e, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=1800)
            out4 = p.stdout + p.stderr
            (pathlib.Path(a.work) / 'L4-old-way.log').write_text(out4, encoding='utf-8')
            check('L4 the pre-D134 environment on the same suite, FULL, meets the D124-F1 refusal (contaminated)', M.contaminated(out4), [l for l in out4.splitlines() if 'NASMENV' in l][:2])
            fd = R.build_boards(wd, 0, None, mode='nasmenv-dirty')      # FULL, stamped like the comparison pair
            for sw, must_differ in (('BUG_PIC_BASE', True), ('BUG_REL_NODEF', False)):
                c_ = R.build_boards(wd, 0, sw, mode='nasmenv-dirty') if sw != 'BUG_REL_NODEF' else cb
                s_ = R.build_boards(wd, 0, sw, mode='source') if sw != 'BUG_REL_NODEF' else sb
                same = all(c_[b]['sha256'] and c_[b]['sha256'] == s_[b]['sha256'] for b in c_)
                differs = any(c_[b]['sha256'] != fd[b]['sha256'] for b in c_)
                check('L5 %s: the comparison pair (both stamped <base>+) is byte-identical on every board%s' % (sw, ', and differs from FULL stamped the same way somewhere' if must_differ else ''),
                      same and (differs or not must_differ), {b: (c_[b]['sha256'] or '')[:12] + '/' + (s_[b]['sha256'] or '')[:12] + ' full ' + (fd[b]['sha256'] or '')[:12] for b in c_})
        finally:
            check('L6 the working copy is back at its base commit with a clean tree', M.git('rev-parse', 'HEAD', cwd=wd) == base and not M.git('status', '--porcelain', '--', 'src', 'boards', 'tools', 'tests', cwd=wd),
                  M.git('rev-parse', 'HEAD', cwd=wd)[:7])
            R.m16.rmtree(wd)
    finally:
        if slot:
            try: os.rmdir(slot)
            except OSError: pass
    print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
    return 1 if tally['FAIL'] else 0

if __name__ == '__main__':
    sys.exit(main())
