# SPDX-License-Identifier: MIT
"""FRZ-4 (evidence tooling, tests only): the `-D<NAME>` items of a suite's command line are BUILD DEFINES, applied to every image the suite builds and judges.

tools/smoke.py --red X appends -DX to every S0 suite's argv; test_c1, test_f3, the floppy suites, test_m4 ... test_m9e already build with those items.  Suites with an
argv meaning of their own (an item filter, a board, options) take the -D items out with split() and route every build through Applied.defs(), which also records the
identity of every image built: its sha256 and its banner.  tools/build.py names every NO_ / BUG_ / M15_ define in the banner (relcheck.stamp_tokens), so a judged image
whose banner lacks a requested token was NOT built with that define.  Applied.verdict() is that check; with no -D item there is nothing to check and it prints no
PASS/FAIL line (the FULL counts stay as they were).

RED knob (test-only, this file only): ATLAS_ARGV_BUG=drop builds WITHOUT the command-line defines while still reporting them as applied (the FRZ-4 defect: a fallback
run that measures FULL).  verdict() must FAIL under it."""
import os, sys, hashlib, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import relcheck


def split(argv):
    """-> (the -D items in order, de-duplicated; every other item, in order)"""
    defs = []
    for a in argv:
        if a.startswith('-D') and a not in defs:
            defs.append(a)
    return tuple(defs), [a for a in argv if not a.startswith('-D')]


class Applied:
    def __init__(self, defs, suite):
        self.argv_defs = tuple(defs)
        self.suite = suite
        self.drop = os.environ.get('ATLAS_ARGV_BUG') == 'drop'
        self.want = relcheck.stamp_tokens(self.argv_defs)
        self.seen = {}                       # sha256 -> (board, defs asked for, banner tokens or None, banner text)
        print('IDENT %s argv build defines: %s%s' % (suite, ' '.join(self.argv_defs) or 'none (FULL)',
                                                     ' [ATLAS_ARGV_BUG=drop: NOT applied]' if self.drop and self.argv_defs else ''), flush=True)

    def defs(self, extra=()):
        """the defines for one build: the command line's, then the suite's own (a RED's BUG_ switch), without duplicates"""
        base = () if self.drop else self.argv_defs
        out = list(base)
        for d in extra:
            if d not in out:
                out.append(d)
        return tuple(out)

    def note(self, img, board, defs, base=False):
        """record one built image; base=True also prints its identity line (sha256 and banner)"""
        h = hashlib.sha256(bytes(img)).hexdigest()
        try:
            st = relcheck.stamp_of(bytes(img))
            toks, text = st['tokens'], st['text']
        except relcheck.Refused as e:
            toks, text = None, 'NO BANNER (%s)' % e
        self.seen.setdefault(h, (board, tuple(defs), toks, text))
        if base:
            print('IDENT %s image %s defines [%s] sha256 %s banner "%s"' % (self.suite, board, ' '.join(defs) or 'none', h[:16], text), flush=True)
        return h

    def verdict(self):
        """None when the command line gave no define (nothing to check, no line printed); else (ok, message): every image recorded carries every requested token"""
        if not self.argv_defs:
            return None
        bad = ['%s %s [%s]: banner tokens %s' % (b, h[:12], ' '.join(d) or 'none', t) for h, (b, d, t, _) in self.seen.items() if t is None or not set(self.want) <= set(t)]
        n = len(self.seen)
        ok = n > 0 and not bad
        msg = ('argv defines %s applied to every image this suite built and judged: %d of %d images name %s in their banner%s'
               % (' '.join(self.argv_defs), n - len(bad), n, ' '.join(self.want) or '(no stamped token)', ('; NOT applied: ' + '; '.join(bad[:6])) if bad else ''))
        if n == 0:
            msg += ' (no image recorded: an empty population is a refusal)'
        if not self.want:
            ok, msg = False, msg + ' -- none of these defines is a stamped NO_/BUG_/M15_ name, so the banner cannot prove it was applied'
        return ok, msg
