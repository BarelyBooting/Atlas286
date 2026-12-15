# SPDX-License-Identifier: MIT
"""M17 T-02 (D143, D144 item 4): tools/wdread_compare.py, the host side of the WD AC280 read-only session.
Evidence label: E (WDREAD.COM runs in Unicorn against a fake INT 13h over a SYNTHETIC disk; the images here are generated, each sector holding its LBA; the real
WDAC280_MASTER.img is private data, is never read by this suite and nothing from it is in any fixture).
Usage: python tests/test_m17_wdread_compare.py      (needs tests/test_m17_wdread.py beside it for the Unicorn harness and the NASM build)

The contract:
  K1  a log from a real WDREAD run over a synthetic disk compared with an image of the same content: exit 0, every cylinder MATCH, whole-drive MATCH.
  K2  the same image with ONE byte of one sector corrupted in a copy: exit 1, exactly that cylinder is MISMATCH, no other.
  K3  a run with unreadable sectors (E lines, zero-filled by the tool) against an image that holds real data there: exit 3 MATCH-ZERO-FILL, those cylinders EXPLAINED.
  K4  the same log against an image with an extra corrupted sector in a cylinder with no E line: exit 1, that cylinder MISMATCH (the E lines do not excuse it).
  K5  COULD-NOT-RUN is never a pass: no T line, a missing cylinder, no G line, image size not fitting the geometry, image absent: each exit 2.
  K6  the image is only ever opened read-only: the source has no write mode; an image set read-only on disk (which makes any write-mode open fail) is compared fine;
      its bytes are identical before and after (RED: opening that file for write really fails here).
  K7  --print-expected gives the same C lines the tool prints (every cylinder, derived from the run) and the whole-drive CRC zlib gives.
  K8  console noise (CRLF, COM1 garbage, a stale earlier run before the last START) does not change the verdict.
"""
import sys, os, re, io, stat, zlib, tempfile, pathlib, shutil, contextlib, hashlib
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'tools'))
import test_m17_wdread as W
try:
    import wdread_compare as WC
except ImportError:
    WC = None
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])

def write_image(path, disk):
    with open(path, 'wb') as f:
        for l in range(disk.total()): f.write(disk.sector(l))

def run_compare(log, image):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code, verdict = WC.compare(log, image, None, out=print)
    return code, verdict, buf.getvalue()

def main():
    if WC is None:
        check('K0 tools/wdread_compare.py exists (RED: the host compare script is not there yet; every K check below needs it)', False, 'ImportError')
        print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
        return 1
    work = pathlib.Path(tempfile.mkdtemp(prefix='m17wdcmp-'))
    try:
        com, clen, err = W.assemble(W.SRC.read_text(encoding='ascii'), work, 'g')
        check('K0 WDREAD.COM assembles for the compare tests', com is not None, err)
        C, H, S = 40, 4, 17
        def lba(c, h, s): return (c * H + h) * S + s - 1
        d = W.FakeDisk(C=C, H=H, S=S)
        img = work / 'synthetic.img'; write_image(img, d)
        r = W.run_com(com, clen, b'/G', d); log = r['out']
        code, verdict, text = run_compare(log, img)
        check('K1 exit 0 MATCH, "40 matched, 0 explained, 0 MISMATCHED, 0 MISSING"', code == 0 and verdict == 'MATCH' and '40 matched, 0 explained' in text and '0 MISMATCHED, 0 MISSING' in text and 'WHOLE-DRIVE VERDICT: MATCH' in text, text[-300:])
        # K2: one byte in one sector of a copy
        img2 = work / 'corrupt.img'; shutil.copyfile(img, img2)
        with open(img2, 'r+b') as f:
            f.seek(lba(17, 2, 9) * 512 + 100); b = f.read(1); f.seek(lba(17, 2, 9) * 512 + 100); f.write(bytes([b[0] ^ 1]))
        code, verdict, text = run_compare(log, img2)
        mm = re.findall(r'MISMATCH cylinder (\d+):', text)
        check('K2 one corrupted byte in cylinder 17 of a copy: exit 1, exactly cylinder 17 reported, 39 matched', code == 1 and mm == ['17'] and '39 matched' in text and 'VERDICT: MISMATCH' in text, (code, mm, text[-250:]))
        # K3/K4: unreadable sectors zero-filled by the tool, the master holds data there
        bad = {lba(3, 1, 5), lba(3, 1, 6), lba(21, 0, 17), lba(39, 3, 1)}
        db = W.FakeDisk(C=C, H=H, S=S, bad=bad)
        rb = W.run_com(com, clen, b'/G', db); logb = rb['out']
        code, verdict, text = run_compare(logb, img)
        ex = sorted(int(x) for x in re.findall(r'EXPLAINED cylinder (\d+):', text))
        check('K3 4 unreadable sectors (E lines) vs the master with data there: exit 3 MATCH-ZERO-FILL, cylinders 3, 21, 39 EXPLAINED, 37 matched, none mismatched',
              code == 3 and verdict == 'MATCH-ZERO-FILL' and ex == [3, 21, 39] and '37 matched, 3 explained' in text and '0 MISMATCHED, 0 MISSING' in text, (code, ex, text[-300:]))
        code, verdict, text = run_compare(logb, img2)
        mm = re.findall(r'MISMATCH cylinder (\d+):', text)
        check('K4 same log, image with a corrupted sector in cylinder 17 (no E line there): exit 1, cylinder 17 MISMATCH while 3, 21, 39 stay explained',
              code == 1 and mm == ['17'] and len(re.findall(r'EXPLAINED cylinder', text)) == 3, (code, mm, text[-250:]))
        # and an E line cannot excuse a different corruption in its OWN cylinder
        img3 = work / 'corrupt3.img'; shutil.copyfile(img, img3)
        with open(img3, 'r+b') as f:
            f.seek(lba(3, 0, 2) * 512); f.write(b'\x55')
        code, verdict, text = run_compare(logb, img3)
        check('K4b a corruption in cylinder 3 outside the E-reported sectors 3/1/5 and 3/1/6 is NOT excused by their E lines: exit 1, cylinder 3 MISMATCH',
              code == 1 and re.findall(r'MISMATCH cylinder (\d+):', text) == ['3'], (code, text[-250:]))
        # K5: could-not-run cases
        lines = log.splitlines()
        no_t = '\n'.join(l for l in lines if not l.startswith('T '))
        no_c9 = '\n'.join(l for l in lines if not l.startswith('C 9 '))
        no_g = '\n'.join(l for l in lines if not l.startswith('G '))
        code1, _, t1 = run_compare(no_t, img); code2, _, t2 = run_compare(no_c9, img); code3, _, t3 = run_compare(no_g, img)
        short = work / 'short.img'; short.write_bytes(img.read_bytes()[:-512])
        code4, _, t4 = run_compare(log, short)
        code5, _, t5 = run_compare(log, work / 'nonexistent.img')
        check('K5 COULD-NOT-RUN is exit 2, never 0: no T line (%s), cylinder 9 missing (%s), no G line (%s), image one sector short (%s), image absent (%s)' % (code1, code2, code3, code4, code5),
              (code1, code2, code3, code4, code5) == (2, 2, 2, 2, 2) and 'no T' in t1 and 'MISSING' in t2 and 'no G' in t3 and 'bytes' in t4 and 'not found' in t5, (t1[-100:], t2[-100:]))
        # K6: read-only opening
        src = (ROOT / 'tools' / 'wdread_compare.py').read_text()
        opens = re.findall(r'open\(([^)]*)\)', src)
        modes_ok = "open(path, 'rb')" in src and not re.search(r"open\([^)]*['\"](?:r\+b|wb|ab|w|a|r\+|x)['\"]", src)
        h0 = hashlib.sha256(img.read_bytes()).hexdigest(); m0 = img.stat().st_mtime_ns
        os.chmod(img, stat.S_IREAD)
        try:
            try:
                open(img, 'r+b'); red = 'write open succeeded'
            except PermissionError:
                red = 'refused'
            code, verdict, text = run_compare(log, img)
        finally:
            os.chmod(img, stat.S_IREAD | stat.S_IWRITE)
        check('K6 image opened read-only: no write mode in the script (%s); a read-only file compares fine (exit 0) and is byte- and mtime-identical after; RED: a write-mode open of that file here is %s' % (opens, red),
              modes_ok and red == 'refused' and code == 0 and hashlib.sha256(img.read_bytes()).hexdigest() == h0 and img.stat().st_mtime_ns == m0, (opens, red, code))
        # K7: --print-expected
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = WC.main(['--image', str(img), '--geometry', '%d/%d/%d' % (C, H, S), '--print-expected'])
        exp_lines = buf.getvalue().strip().splitlines()
        tool_c = {int(m.group(1)): m.group(2) for m in (re.match(r'C (\d+) crc=([0-9a-f]{8}) err=0$', l) for l in lines) if m}
        exp_c = {int(m.group(1)): m.group(2) for m in (re.match(r'C (\d+) crc=([0-9a-f]{8})$', l) for l in exp_lines) if m}
        whole = 0
        for s in d.stream(): whole = zlib.crc32(s, whole)
        check('K7 --print-expected: the 40 C lines equal the tool\'s (derived from the run), and the T line is zlib\'s whole-drive CRC', rc == 0 and tool_c == exp_c and len(exp_c) == C and exp_lines[-1] == 'T crc=%08x' % whole, (rc, exp_lines[-1], whole))
        # K8: noise
        noisy = '\x00\xff~garbage\r\n' + log.replace('\r\n', '\r\n\r\n') + '\r\n\x1b[0m#### '
        stale = 'START\r\nC 0 crc=deadbeef err=0\r\nC 1 crc=deadbeef err=0\r\n(run aborted, power cycled)\r\n'
        pre, post = log.split('START\r\n', 1)
        stale_log = pre + stale + 'START\r\n' + post
        code, _, _ = run_compare(noisy, img); code_s, _, _ = run_compare(stale_log, img)
        stale_nolast = pre + 'START\r\n' + 'C 0 crc=deadbeef err=0\r\n'      # a stale run with no later START must NOT be accepted as the whole run
        code_n, _, tn = run_compare(stale_nolast, img)
        check('K8 noise lines, CRLF doubling and a stale earlier run before the last START do not change the verdict (exit 0 and 0); a log cut short is exit 2 (%s)' % code_n, code == 0 and code_s == 0 and code_n == 2, (code, code_s, code_n))
        # the CLI end to end: a log file and an image path
        lg = work / 'console.log'; lg.write_text(log)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = WC.main([str(lg), '--image', str(img)])
        check('K9 CLI: python wdread_compare.py <log> --image <img> exits 0 and prints the verdict line', rc == 0 and 'WHOLE-DRIVE VERDICT: MATCH' in buf.getvalue(), buf.getvalue()[-200:])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = WC.main([str(work / 'nolog.txt'), '--image', str(img)])
        check('K9b CLI: a missing log is exit 2', rc == 2, rc)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
    return 1 if tally['FAIL'] else 0

if __name__ == '__main__':
    sys.exit(main())
