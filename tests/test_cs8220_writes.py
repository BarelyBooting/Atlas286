# SPDX-License-Identifier: MIT
"""tests/cs8220_writes.py finds what a ROM writes on a CS8220 board: python tests/test_cs8220_writes.py   (NASM and Unicorn only; about 90 s)
W1 the cs8220-untested image writes no port that the board does not have and leaves the 82C206's register alone, whatever an unanswered port reads; Setup saves and resets
W2 the same with a flat battery and wrong checksums
RED (scratch copies): R1 one write to port 22h; R2 the 82C206's register changed; R3 no A20 step before the reset; R4 a byte written into the ROM's addresses
Exit 0 all PASS, 1 any FAIL, 2 could not run. Evidence label U: a model, not iron."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import cs8220_writes as c
import test_strapped as t

BD, BODY = 'cs8220-untested', 'src/chipset/strapped/strapped.asm'


def clean(m):
    return m.reached and m.setup == 'saved and reset' and m.boot19 and not c.others(m) and m.cfg == 0xC0 and all(v == o for _, _, _, v, o, _ in m.mlog)


def say(m):
    return 'reached=%s setup=%s int19=%s other=%s 82C206=%02X rom writes=%s' % (m.reached, m.setup, m.boot19, dict(list(c.others(m).items())[:3]), m.cfg, m.mlog[:2])


def main():
    plant = lambda code: (BODY, (r'^chipset_init:\n', 'chipset_init:\n' + code))
    B = t.build_all(BD, dict(shipped=(), r1=plant('        mov al, 0x40\n        out 0x22, al\n'), r2=plant('        mov al, 1\n        out 0x22, al\n        mov al, 0\n        out 0x23, al\n'),
                             r3=('src/core/at.asm', (r'^        CS_RESET_PRE\b[^\n]*\n', '')), r4=plant('        push word 0xF000\n        pop ds\n        not byte [0xFF00]\n')))
    if B:
        for prof in c.PROFILES:
            m = c.run(B['shipped'], prof=prof)
            t.check('W1 unanswered ports read %s: no write outside the board\'s own devices' % prof, clean(m), say(m))
        m = c.run(B['shipped'], lost=True)
        t.check('W2 flat battery: the same', clean(m), say(m))
        m = c.run(B['r1']); t.check('RED R1 a write to port 22h is listed', not clean(m) and any(p == 0x22 for _, p, _ in c.others(m)), say(m))
        m = c.run(B['r2']); t.check('RED R2 the 82C206 register changed is seen', not clean(m) and m.cfg == 0, say(m))
        m = c.run(B['r3']); t.check('RED R3 a reset with A20 closed is seen', not clean(m) and bool(m.hang), say(m))
        m = c.run(B['r4']); t.check('RED R4 a changed byte written into the ROM addresses is seen', any(a == 0xFFF00 and v != o for _, a, _, v, o, _ in m.mlog), say(m))
    t.finish()


if __name__ == '__main__':
    main()
