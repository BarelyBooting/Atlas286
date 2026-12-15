#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""E1: run the whole Windows ladder in 86Box with ONE command (own code; evidence label E = 86Box; nothing touches hardware, COM ports or the CF card).

    python tools/e1/run-ladder.py                      build the ROMs, install what is missing, run every stage (3 VMs at a time), write results/e1/LADDER.md
    python tools/e1/run-ladder.py --jobs 4             more parallel VMs (this PC: 8 threads; each 86Box uses about one)
    python tools/e1/run-ladder.py --stages 'w31-.*-std' only the stages whose id matches
    python tools/e1/run-ladder.py --list               print the stage ids and exit
    python tools/e1/run-ladder.py --reinstall          redo the Setup runs (about 11 min for 3.0, 8 min for 3.1, 15 min for 3.11, 3 min for 2.11) even if the installed image exists
    python tools/e1/run-ladder.py --no-build           reuse the ROMs staged by an earlier run

Steps: (1) build boards/86box-neat and boards/pb686 clean, stage them (WORK/roms/clean-*), build them again with -DCOUNT_SHUT (a diagnostic build that counts shutdown-09h/0Ah/05h returns
in the private block; stage as diag-*), then rebuild clean so build/ is left as a normal candidate; (2) Setup runs (install.py) for every OS whose installed image is missing; (3) the stages
(stage.py): each makes a copy of the installed image, adds KEYFEED + a generated script, runs one 86Box VM, and judges mechanically from KEYFEED.LOG and files pulled off the disk.
WORK = <private work folder> (E1_WORK overrides).  Verdicts: PASS / FAIL / COULD-NOT-RUN; a screenshot alone never makes a PASS."""
import sys, os, re, json, time, shutil, pathlib, argparse, subprocess, concurrent.futures as cf
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e1lib as L
import stages as ST
import stage as SG

INSTALLS = [('w30', 'ami286'), ('w31', 'ami286'), ('w311', 'ami286'), ('w211', 'ami286'), ('w203', 'ami286'), ('w104', 'ami286')]

def build(defs=''):
    env = dict(os.environ, ATLAS_NASM_DEFS=defs)
    out = {}
    for board in ('boards/86box-neat', 'boards/pb686'):
        r = subprocess.run([sys.executable, str(L.ROOT / 'tools' / 'build.py'), board], cwd=L.ROOT, env=env, capture_output=True, text=True)
        if r.returncode: raise SystemExit('build failed: ' + r.stdout + r.stderr)
    return (L.ROOT / 'build' / 'version.inc').read_text().split('ATLAS_BUILD')[1].strip(" '\r\n")

def prepare_roms():
    info = {}
    info['clean_stamp'] = build('')
    L.stage_roms('clean-ami', 'ami286', L.ROOT / 'build' / '86box-neat'); L.stage_roms('clean-pb', 'pb286', L.ROOT / 'build' / 'pb686')
    info['diag_stamp'] = build('-DCOUNT_SHUT')
    L.stage_roms('diag-ami', 'ami286', L.ROOT / 'build' / '86box-neat'); L.stage_roms('diag-pb', 'pb286', L.ROOT / 'build' / 'pb686')
    for name, d in ST.RED.items():
        build(d)
        L.stage_roms(name + '-ami', 'ami286', L.ROOT / 'build' / '86box-neat'); L.stage_roms(name + '-pb', 'pb286', L.ROOT / 'build' / 'pb686')
    build('')                                   # leave build/ as the normal candidate
    info['sha'] = {v: L.rom_sha(v, m) for v, m in [('clean-ami', 'ami286'), ('clean-pb', 'pb286'), ('diag-ami', 'ami286'), ('diag-pb', 'pb286')] + [(n + '-ami', 'ami286') for n in ST.RED]}
    info['src_diff_vs_2761f1b'] = subprocess.run(['git', 'diff', '--stat', '2761f1b', '--', 'src', 'boards'], cwd=L.ROOT, capture_output=True, text=True).stdout.strip() or 'none (src/ and boards/ identical to main 2761f1b)'
    return info

def installed(osid, m):
    return (L.WORK / 'images' / f'{osid}-{m}-installed.img').exists()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stages', default='.*'); ap.add_argument('--jobs', type=int, default=3); ap.add_argument('--list', action='store_true')
    ap.add_argument('--reinstall', action='store_true'); ap.add_argument('--no-build', action='store_true'); ap.add_argument('--skip-install', action='store_true')
    ap.add_argument('--rejudge', action='store_true', help='recompute the verdicts of the selected stages from the evidence already in results/e1 (no VM runs)')
    a = ap.parse_args()
    if a.list:
        for k, v in ST.STAGES.items(): print(k, '|', v['title'])
        return 0
    t0 = time.time()
    if a.rejudge:
        res = json.loads((L.RESULTS / 'ladder.json').read_text())
        for k in [k for k in ST.STAGES if re.fullmatch(a.stages, k)]:
            res[k] = SG.rejudge(k, ST.STAGES[k]); print(f"{res[k]['status']:14} {k} (rejudged)")
        (L.RESULTS / 'ladder.json').write_text(json.dumps(res, indent=1)); return 0
    L.WORK.mkdir(parents=True, exist_ok=True); L.RESULTS.mkdir(parents=True, exist_ok=True)
    import worksetup
    bad = worksetup.ensure()
    if bad:
        print('COULD-NOT-RUN:', *bad, sep=chr(10) + '  '); return 2
    info = {} if a.no_build else prepare_roms()
    if info: (L.RESULTS / 'build-info.json').write_text(json.dumps(info, indent=1)); print('ROMs:', info['clean_stamp'], '| diag', info['diag_stamp'])
    sel = [k for k in ST.STAGES if re.fullmatch(a.stages, k)]
    need = {ST.STAGES[k]['os'] for k in sel}
    todo = [] if a.skip_install else [(o, m) for o, m in INSTALLS if o in need and (a.reinstall or not installed(o, m))]
    if todo:
        print('installs:', todo)
        with cf.ThreadPoolExecutor(a.jobs) as ex:
            list(ex.map(lambda om: subprocess.run([sys.executable, str(L.ROOT / 'tools' / 'e1' / 'install.py'), *om], capture_output=True, text=True), todo))
    results = {}
    def one(k):
        try: r = SG.run_stage(k, ST.STAGES[k])
        except Exception as e: r = dict(id=k, title=ST.STAGES[k]['title'], status=SG.CNR, checks=[f'harness error: {e!r}'], seconds=0)
        print(f"{r['status']:14} {k}  ({r.get('seconds', 0)} s)", flush=True)
        return k, r
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for k, r in ex.map(one, sel): results[k] = r
    prev = {}
    if (L.RESULTS / 'ladder.json').exists():          # a partial run (--stages) updates its own stages and keeps the others
        try: prev = json.loads((L.RESULTS / 'ladder.json').read_text())
        except ValueError: prev = {}
    prev.update(results); results = {k: prev[k] for k in ST.STAGES if k in prev}
    rows = ['| stage | machine | ROM | status | seconds | what the verdict rests on |', '|---|---|---|---|---|---|']
    for k, r in results.items():
        rows.append(f"| {k} | {r.get('machine', '')} {r.get('mem', '')} KB | {r.get('rom', '')} | **{r['status']}** | {r.get('seconds', 0)} | {'; '.join(r.get('checks', []))[:300]} |")
    (L.RESULTS / 'LADDER.md').write_text(f"# E1 ladder run {time.strftime('%Y-%m-%d %H:%M')} ({round((time.time() - t0) / 60, 1)} min wall, {a.jobs} VMs at a time)\n\n" + '\n'.join(rows) + '\n')
    (L.RESULTS / 'ladder.json').write_text(json.dumps(results, indent=1))
    n = {s: sum(1 for r in results.values() if r['status'] == s) for s in (SG.PASS, SG.FAIL, SG.CNR)}
    print(n, round((time.time() - t0) / 60, 1), 'min')
    return 0 if n[SG.FAIL] == 0 and n[SG.CNR] == 0 else 1

if __name__ == '__main__':
    sys.exit(main())
