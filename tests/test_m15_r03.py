# SPDX-License-Identifier: MIT
"""M15 tooling task 4 (D80: "tighten R03 driven both ways on the M14 logs"; D70 class 1: tools and tests, no ROM source).  python tests/test_m15_r03.py
R03 of tools/serial/rs232-suite.py (IBM entry-point stubs) used to reject only `FF FF`.  It is now judge_stubs(): an `E9` first byte and a target outside the stub's own instruction.
Evidence, both directions, on the RECORDED M14 iron run (the burned M14 image, db6be01, 2026-10-12): the four monitor transcripts
  <repo>\\results\\pb686-iron-2026-10-12\\host\\bench-20261012-115703\\suite-boot0N\\*\\monitor-transcript.txt   (`db f000:XXXX 3` replies for the 13 stubs)
  OLD   a frozen copy of the old judgement (`data[:2] == FF FF` is the only failure) PASSes every one of them (the recorded R03 status in each parsed.json is PASS: the miss)
  NEW   judge_stubs() FAILs on them, at exactly the stubs whose first byte is not E9 (derived from the transcript bytes, never typed); the E9 stubs on the same logs pass individually
  SAME  all four boots give the same verdict (a stub that changes between boots would be a different finding)
Synthetic pass/fail pairs for the function itself (E9 with a sane target passes; FF FF FF, 03 30 FF, E9 FF FF, a short read fail) and the suite's own --selftest defects stub_ff,
stub_other and stub_self (tools/serial/rs232_selftest.py) cover the check inside the suite.  If the M14 logs are not on this machine the M14 rows are COULD-NOT-RUN (exit 2), never a pass."""
import sys, re, glob, json, pathlib, importlib.util
ROOT = pathlib.Path(__file__).resolve().parent.parent
M14 = r'<repo>\results\pb686-iron-2026-10-12\host\bench-20261012-115703'
spec = importlib.util.spec_from_file_location('rs232suite', ROOT / 'tools' / 'serial' / 'rs232-suite.py')
suite = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(ROOT / 'tools' / 'serial')); sys.path.insert(0, str(ROOT / 'tools'))
spec.loader.exec_module(suite)
tally = {'PASS': 0, 'FAIL': 0, 'CNR': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])
def cnr(name, why):
    tally['CNR'] += 1
    print('could-not-run', name, '|', why)

def old_judge(stubs):
    """frozen copy of the pre-M15 R03 verdict: the problem list is the stubs reading FF FF"""
    return ['F000:%04X' % a for a, d in stubs if bytes(d)[:2] == b'\xff\xff']

# ---- synthetic pairs, both directions
good_s = [(0xE6F2, b'\xe9\x10\x00'), (0xF065, b'\xe9\x00\x01'), (0xFF53, b'\xe9\xf0\xff')]
check('judge_stubs: three E9 stubs with sane targets pass', suite.judge_stubs(good_s) == [], suite.judge_stubs(good_s))
for name, data in (('FF FF FF fill', b'\xff\xff\xff'), ('03 30 FF (M14 E739)', b'\x03\x30\xff'), ('26 C7 06 (M14 E6F2)', b'\x26\xc7\x06'), ('E9 FF FF (jump into itself)', b'\xe9\xff\xff'),
                   ('E9 FD FF (jump to its own first byte)', b'\xe9\xfd\xff'), ('short read', b'\xe9\x10')):
    r = suite.judge_stubs([(0xE739, data)])
    check('judge_stubs FAILS %s' % name, len(r) == 1 and 'E739' in r[0], r)
check('judge_stubs: only the bad one of a mixed list is named', [x[:10] for x in suite.judge_stubs(good_s + [(0xE739, b'\x03\x30\xff')])] == ['F000:E739 '], suite.judge_stubs(good_s + [(0xE739, b'\x03\x30\xff')]))
check('old judgement would have PASSed 03 30 FF and E9 FF FF (the miss this closes)', old_judge([(0xE739, b'\x03\x30\xff'), (0xEC59, b'\xe9\xff\xff')]) == [])

# ---- the recorded M14 run
def transcript_asked(t):
    """the stub addresses the recorded run itself queried (`send: db f000:XXXX 3`): each transcript is judged on its own
    historical scope (D86), never on stubs added to ENTRY_STUBS after it was recorded (L0 derives 17; the M14 run asked 13)"""
    return sorted({int(m, 16) for m in re.findall(r'send: db f000:([0-9a-fA-F]{4}) 3\b', t)})

def transcript_stubs(path_or_text, asked=None):
    """{address: bytes} for the 3-byte `db f000:XXXX 3` replies of every stub the transcript asked for"""
    t = path_or_text if '\n' in path_or_text else pathlib.Path(path_or_text).read_text(encoding='latin1')
    out = {}
    for a in (transcript_asked(t) if asked is None else asked):
        m = re.search(r'F000:%04X ((?:[0-9A-F]{2} ?){3})' % a, t)
        if m: out[a] = bytes.fromhex(m.group(1))
    return out

# ---- the per-transcript population, driven both ways on synthetic transcripts
_T = '==== t=1 send: db f000:e6f2 3\ndb f000:e6f2 3\nF000:E6F2 26 C7 06\n==== t=2 send: db f000:ec59 3\ndb f000:ec59 3\nF000:EC59 E9 7B 17\n'
check('population: the asked stubs are derived from the transcript (E6F2, EC59)', transcript_asked(_T) == [0xE6F2, 0xEC59], transcript_asked(_T))
check('population: a stub asked for but with no reply leaves the transcript incomplete (RED)',
      len(transcript_stubs(_T + '==== t=3 send: db f000:fe6e 3\ndb f000:fe6e 3\n')) == 2 and len(transcript_asked(_T + '==== t=3 send: db f000:fe6e 3\n')) == 3)
check('population: a transcript that asked for nothing is an empty population (refused, never a pass)', transcript_asked('no queries here\n') == [])
check('population: a stub the transcript asked for that is not in ENTRY_STUBS is caught (RED)', not set(transcript_asked('send: db f000:1234 3\n')) <= set(suite.ENTRY_STUBS))

logs = sorted(glob.glob(M14 + r'\suite-boot0*\*\monitor-transcript.txt'))
if len(logs) == 0:
    cnr('M14 logs', 'no transcripts under %s: the M14 rows could not run' % M14)
else:
    verdicts = []
    for lg in logs:
        t = pathlib.Path(lg).read_text(encoding='latin1')
        asked = transcript_asked(t)
        d = transcript_stubs(t, asked)
        boot = pathlib.Path(lg).parts[-3]
        if not asked:
            check('%s: the transcript asked for at least one stub (empty population refused)' % boot, False, 'no `db f000:XXXX 3` queries')
            continue
        check('%s: every stub it asked for is in ENTRY_STUBS (%d asked of %d listed now)' % (boot, len(asked), len(suite.ENTRY_STUBS)),
              set(asked) <= set(suite.ENTRY_STUBS), sorted('%04X' % a for a in set(asked) - set(suite.ENTRY_STUBS)))
        complete = len(d) == len(asked)
        check('%s: all %d stub replies it asked for are in the transcript' % (boot, len(asked)), complete, '%d found' % len(d))
        if not complete:
            continue
        stubs = sorted(d.items())
        old = old_judge(stubs)
        new = suite.judge_stubs(stubs)
        want = sorted('F000:%04X' % a for a, b in stubs if b[0] != 0xE9)          # derived from the bytes
        got = sorted(x[:9] for x in new)
        pj = pathlib.Path(lg).parent / 'parsed.json'
        rec = [c['status'] for c in json.loads(pj.read_text())['checks'] if c['id'] == 'R03'] if pj.exists() else []
        check('%s OLD: the old judgement passes it (recorded R03 status in parsed.json: %s)' % (boot, rec), old == [] and rec == ['PASS'], old)
        check('%s NEW: judge_stubs FAILs at exactly the non-E9 stubs %s' % (boot, want), bool(want) and got == want, got)
        check('%s NEW: the E9 stubs on the same log pass individually (%d of them)' % (boot, len(stubs) - len(want)), all(suite.judge_stubs([(a, b)]) == [] for a, b in stubs if b[0] == 0xE9), '')
        verdicts.append(got)
    check('SAME verdict on every recorded boot (%d boots)' % len(verdicts), len(verdicts) > 0 and all(v == verdicts[0] for v in verdicts), verdicts[:1])

print('PASS %(PASS)d FAIL %(FAIL)d COULD-NOT-RUN %(CNR)d' % tally)
sys.exit(1 if tally['FAIL'] else 2 if tally['CNR'] else 0)
