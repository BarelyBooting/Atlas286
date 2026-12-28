# SPDX-License-Identifier: MIT
"""M18 user-visible strings as the owner ruled them (D225, AR-46 item 3).  Static: each image is built and its bytes searched.  The runtime lines are pinned by
their own suites (test_m18_kbc, test_m18_mem, test_m18_disk, test_m12_storage, test_m14_g1); this suite pins the ruling itself in one place.
  S1  every ruled or kept string is in the image, byte for byte
  S2  the old words are gone: no "ATA" as a word (ATAPI is a device class and stays), no "8042 self-test", no "KB, skipped", and (D228 item 11, the final
      strings pass) no "8042" in the two lines a healthy POST prints: "A20 gate: 8042 ok" and "8042 system flag: held".  "8042" stays in the fault and
      diagnostic lines.
  S3  (D230 item 2, 2026-10-28) the other half of the rule: every "8042" line of the M17 wording (the -DM18_NO_KBCW image) that S2 does not retire is
      still in the image unchanged, the "NOT held" line among them.  The population comes from that image; empty is a refusal.  RED: the same check on
      a copy of the image whose "NOT held" line reads "KBC " for "8042".
      Named exception (D231 item 3): s_kbcst keeps the D225 (AR-46 item 3) wording "Keyboard controller self-test returned ", although it prints on a
      fault: it was ruled on its own, and it prints on a machine that keeps booting.  Its "8042" wording never reached an image (D210 to D225), so it
      is not in S3's population; S3 checks that the ruled wording is in the image.  RED: a copy of the image with that wording changed.
  REDs: each switch that owns a ruled string, switched off, must fail S1 or S2:
        -DM18_NO_IDEW (the M17 "ATA" words), -DM18_NO_IS17, -DM18_NO_UX08, -DM18_NO_FD06, -DM18_NO_FD11, -DM18_NO_KBCW (the M17 "8042" POST lines),
        -DM18_NO_RELABEL (the M18 boot menu title; every relabelled string is pinned by tests/test_m18_relabel.py).
Usage: python tests/test_m18_strings.py [pb686|86box-neat]     exit 1 on a FAIL or a RED not caught."""
import sys, re, collections
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools')
from harness import build
import mkhelp

BOARDS = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
tally = collections.Counter()

# D225 item 3, as ruled.  "returned xx" and "at N KB" are printed around these fixed parts at run time.
RULED = {
    'IS-17': ['Keyboard controller self-test returned '],
    'UX-08': ['Memory test skipped at '],
    'IDE': ['IDE master', 'IDE slave', ': unsupported, IDE LBA unavailable: ', 'IDE channel: no device (bus reads ', 'CHS (the disk has no IDE LBA)'],
    'FD-06': ["None: leave this channel to a card's own ROM (XT-IDE, SCSI).", 'Auto: the BIOS uses the disks, CD-ROM and Zip on this channel.'],
    'KBC': ['A20 gate: keyboard controller ok, 16 cycles verified, closed', 'Keyboard controller system flag: held'],      # D228 item 11
    'RELABEL': ['One-time boot: choose a device'],      # M18.1 relabel (AR-79 D262, wording AR-85 D266): s_bmt; D225 had kept 'Boot menu (this boot only)'
    'kept': ['Press DEL to enter Setup, F10 for the boot menu', 'Choose 1-', ', or Esc for the normal boot order: ',
             ' Floppy A:', ' Floppy B:', ' Hard disk C:', ' CD-ROM', ' Zip', 'No bootable disk. Insert a boot disk and press a key.'],
}
GONE = [(re.compile(rb'(?<![A-Za-z])ATA(?![A-Za-z])'), '"ATA" as a word'), (re.compile(rb'8042 self-test'), '"8042 self-test"'), (re.compile(rb'KB, skipped'), '"KB, skipped"'),
        (re.compile(rb'A20 gate: 8042 ok'), '"A20 gate: 8042 ok"'), (re.compile(rb'8042 system flag: held'), '"8042 system flag: held"')]


def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)


def red(name, caught, msg=''):
    tally['RED-CAUGHT' if caught else 'RED-NOT-CAUGHT'] += 1
    print('PASS RED' if caught else 'FAIL RED NOT CAUGHT', name, '|', msg)


def s1(img):
    img = mkhelp.expand(img)                 # the help texts are packed in the image
    missing = [s for group in RULED.values() for s in group if s.encode('latin1') not in img]
    return not missing, 'missing: %s' % missing


def s2(img):
    img = mkhelp.expand(img)
    hits = ['%s at %05Xh' % (why, m.start()) for rx, why in GONE for m in rx.finditer(img)]
    return not hits, 'found: %s' % hits[:6]


def lines8042(img):
    return sorted({m.group(0) for m in re.finditer(rb'[ -~]*8042[ -~]*', img)})


# D231 item 3: named exceptions to the D230 fault-line rule: fault lines that keep their ruled wording without "8042".  (ruled wording in the image, why)
S3_EXCEPT = [(b'Keyboard controller self-test returned ', 's_kbcst keeps the D225 (AR-46 item 3) wording: ruled on its own, and it prints on a machine that keeps booting')]


def s3(img, m17img):
    pop = [s for s in lines8042(m17img) if not any(rx.search(s) for rx, _ in GONE)]
    if not pop:
        return False, 'no "8042" line in the M17-wording image: an empty population is a refusal'
    lost = [s.decode('latin1') for s in pop if s not in img]
    noruled = [ruled.decode('latin1') for ruled, _ in S3_EXCEPT if ruled not in img]
    ok = not lost and not noruled and any(b'NOT held' in s for s in pop)
    return ok, 'population %d; lost: %s; named exceptions %d, ruled wording missing: %s' % (len(pop), lost[:4], len(S3_EXCEPT), noruled)


for board in BOARDS:
    img, _ = build((), board=board)
    ok, msg = s1(img)
    check(f'S1 [{board}] every string D225 rules or keeps is in the image', ok, msg)
    ok, msg = s2(img)
    check(f'S2 [{board}] no "ATA" word, no "8042 self-test", no "KB, skipped", no "8042" in the healthy-POST lines in the image', ok, msg)
    m17img, _ = build(('-DM18_NO_KBCW',), board=board)
    ok, msg = s3(img, m17img)
    check(f'S3 [{board}] D230 item 2: every fault/diagnostic "8042" line of the M17 wording, and the "NOT held" line, is still in the image unchanged', ok, msg)
    i = img.find(b'8042 system flag: NOT held')
    mut = img[:i] + b'KBC  system flag: NOT held' + img[i + 26:] if i >= 0 else img
    ok, msg = s3(mut, m17img)
    red(f'S3 [{board}] -- fails when the "NOT held" line loses "8042" (image copy edited in memory)', i >= 0 and not ok, msg)
    j = img.find(b'Keyboard controller self-test returned ')
    mut = img[:j] + b'Keyboard kontroller self-test returned ' + img[j + 39:] if j >= 0 else img
    ok, msg = s3(mut, m17img)
    red(f'S3 [{board}] -- fails when the s_kbcst exception\'s ruled wording is not in the image (image copy edited in memory)', j >= 0 and not ok, msg)
    for sw in ('M18_NO_IDEW', 'M18_NO_IS17', 'M18_NO_UX08', 'M18_NO_FD06', 'M18_NO_FD11', 'M18_NO_KBCW', 'M18_NO_RELABEL'):
        img, _ = build(('-D' + sw,), board=board)
        (a, ma), (b, mb) = s1(img), s2(img)
        red(f'S1/S2 [{board}] -- fails with -D{sw}', not (a and b), f'S1 {ma} | S2 {mb}')

print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-NOT-CAUGHT'] else 0)
