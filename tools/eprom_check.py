#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Compare a programmer's read-back of a burned chip with the released ROM file.

    python tools/eprom_check.py --chip 27c256|27c512 RELEASED.BIN DUMP.BIN

RELEASED.BIN is one 32 KB file of a pair (U41-LOW-EVEN, U40-HIGH-ODD, U27-LOW-EVEN, U47-HIGH-ODD). DUMP.BIN is the whole chip as read: 32 KB for a
27C256 or W27E257, 64 KB for a 27C512, which must hold the file twice. The other file of the pair, the COMBINED file and SHA256SUMS are used when they
are in the folder of RELEASED.BIN. Exit 0 the chip is right | 1 it is not | 2 could not check. It reads files only; it drives no programmer."""
import argparse, hashlib, pathlib, re, sys

K32 = 0x8000
CHIPS = {'27c256': K32, '27c512': 2 * K32}
PAIRS = (('U41-LOW-EVEN', 'U40-HIGH-ODD'), ('U27-LOW-EVEN', 'U47-HIGH-ODD'))


def beside(ref):
    """-> (the other file of the pair or None, the COMBINED file or None), each as bytes"""
    for a, b in PAIRS:
        for mine, other in ((a, b), (b, a)):
            if mine in ref.name:
                got = []
                for n in (ref.name.replace(mine, other), ref.name.replace(mine, 'COMBINED')):
                    p = ref.with_name(n)
                    got.append(p.read_bytes() if p.is_file() else None)
                return tuple(got)
    return None, None


def differences(a, b):
    return [i for i in range(len(a)) if a[i] != b[i]]


def judge(chip, ref, dump, partner=None, combined=None):
    """-> (True if the chip is right, one sentence)"""
    size = CHIPS[chip]
    if len(dump) not in CHIPS.values():
        return False, 'WRONG SIZE: the dump is %d bytes; a %s reads as %d. Select the right device and read again.' % (len(dump), chip.upper(), size)
    if dump.count(0xFF) == len(dump):
        return False, 'BLANK: every byte is FFh. The chip was not programmed, or is not making contact.'
    halves = [dump[i:i + K32] for i in range(0, len(dump), K32)]
    if len(dump) != size:
        if chip == '27c256' and halves == [ref, ref]:
            return False, 'DOUBLED IMAGE: the dump holds the file twice in 64 KB. If the chip is a 27C512 this is right: run again with --chip 27c512.'
        return False, 'WRONG SIZE: the dump is %d bytes and a %s reads as %d. Select the right device and read again.' % (len(dump), chip.upper(), size)
    if all(h == ref for h in halves):
        return True, 'RIGHT: the chip holds the released file%s.' % (' in both halves' if len(halves) == 2 else '')
    if partner is not None and all(h == partner for h in halves):
        return False, 'SWAPPED FILES: this chip holds the OTHER file of the pair (even and odd exchanged). Check the labels.'
    want = ref * len(halves)
    d = differences(dump, want)
    bits = sum(bin(dump[i] ^ want[i]).count('1') for i in d)
    if bits == 1:
        i = d[0]
        hint = 'a bit that should be 0 stayed 1: program again' if dump[i] & ~want[i] else 'a bit that should be 1 reads 0: erase, then program again'
        return False, 'ONE BIT WRONG at %04Xh: read %02Xh, expected %02Xh (%s). Read once more first, to rule out contact.' % (i, dump[i], want[i], hint)
    if len(halves) == 2 and ref in halves:
        good = halves.index(ref)
        bad = halves[1 - good]
        what = 'blank' if bad.count(0xFF) == K32 else 'the other file of the pair' if bad == partner else 'different (%d bytes)' % len(differences(bad, ref))
        where = ('0000h-7FFFh', '8000h-FFFFh')
        return False, 'WRONG CHIP HALF: only %s holds the file; %s is %s. Program the file at both 0000h and 8000h.' % (where[good], where[1 - good], what)
    if combined is not None and len(combined) == 2 * K32 and (dump == combined or any(h in (combined[:K32], combined[K32:]) for h in halves)):
        return False, 'COMBINED FILE: the chip holds the 64 KB COMBINED image or half of it. Program the U41/U40 (or U27/U47) file, not COMBINED.'
    q = K32 // 2
    if all(h == ref[q:] + ref[:q] for h in halves):
        return False, 'HALVES SWAPPED: the two 16 KB halves of the file are exchanged (address line A14). Check the device selected in the programmer.'
    if all(h[:q] == h[q:] for h in halves):
        return False, 'DOUBLED 16 KB: each 16 KB repeats, so A14 does nothing. The programmer was probably set to a smaller device.'
    return False, 'DIFFERENT: %d of %d bytes differ, the first at %04Xh. Erase, program and read again.' % (len(d), len(dump), d[0])


def listed_sha(ref):
    s = ref.with_name('SHA256SUMS')
    if not s.is_file():
        return None
    for line in s.read_text(encoding='utf-8', errors='replace').splitlines():
        m = re.fullmatch(r'([0-9a-fA-F]{64}) [ *](.+)', line.strip())
        if m and m.group(2) == ref.name:
            return m.group(1).lower()
    return ''


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--chip', required=True, type=str.lower, choices=sorted(CHIPS))
    ap.add_argument('released')
    ap.add_argument('dump')
    a = ap.parse_args(argv)
    ref_p, dump_p = pathlib.Path(a.released), pathlib.Path(a.dump)
    for p in (ref_p, dump_p):
        if not p.is_file():
            print('COULD NOT CHECK: no file %s' % p)
            return 2
    ref = ref_p.read_bytes()
    if len(ref) != K32:
        print('COULD NOT CHECK: %s is %d bytes; give one 32 KB file of a pair' % (ref_p, len(ref)))
        return 2
    sha, listed = hashlib.sha256(ref).hexdigest(), listed_sha(ref_p)
    if listed is not None and listed != sha:
        print('COULD NOT CHECK: %s does not match its line in SHA256SUMS; download it again' % ref_p.name)
        return 2
    print('released %s sha256 %s (%s)' % (ref_p.name, sha, 'matches SHA256SUMS' if listed else 'no SHA256SUMS beside it'))
    ok, text = judge(a.chip, ref, dump_p.read_bytes(), *beside(ref_p))
    print('%s: %s' % (dump_p.name, text))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
