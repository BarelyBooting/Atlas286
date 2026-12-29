#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Split a 64 KB BIOS image into the two 32 KB files for a board with an even and an odd ROM.

    python tools/romsplit.py IMAGE.BIN OUTDIR [--manifest IMAGE.manifest.json]
    python tools/romsplit.py --check EVEN.BIN ODD.BIN IMAGE.BIN

Writes OUTDIR/<image name>-LOW-EVEN.BIN (bytes 0, 2, 4 ...) and -HIGH-ODD.BIN (bytes 1, 3, 5 ...), reads them back, puts them together again and compares.
A file is never overwritten. With --manifest the image must have the SHA-256 the manifest gives for it.
Refused (exit 2, nothing written): not 65536 bytes, no far jump at FFF0h (not a BIOS, or a file already split), byte sum not 0 (damaged), a file that exists.
Exit 0 done, 1 the check failed, 2 refused."""
import argparse, hashlib, json, pathlib, sys


def refuse(why):
    print('REFUSED: ' + why)
    sys.exit(2)


def load(path, size):
    p = pathlib.Path(path)
    if not p.is_file():
        refuse('no such file: %s' % p)
    b = p.read_bytes()
    if len(b) != size:
        refuse('%s is %d bytes, not %d' % (p, len(b), size))
    return b


def join(even, odd):
    out = bytearray(2 * len(even))
    out[0::2], out[1::2] = even, odd
    return bytes(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--check', action='store_true')
    ap.add_argument('--manifest')
    a = ap.parse_args(argv)
    if a.check:
        if len(a.files) != 3:
            refuse('--check takes EVEN ODD IMAGE')
        ok = join(load(a.files[0], 32768), load(a.files[1], 32768)) == load(a.files[2], 65536)
        print('PASS the pair makes the image' if ok else 'FAIL the pair does not make the image')
        return 0 if ok else 1
    if len(a.files) != 2:
        refuse('give IMAGE and OUTDIR')
    src = pathlib.Path(a.files[0])
    img = load(src, 65536)
    if img[0xFFF0] != 0xEA:
        refuse('no far jump at FFF0h: not a whole BIOS image')
    if sum(img) & 255:
        refuse('the bytes do not sum to 0: the file is damaged')
    digest = hashlib.sha256(img).hexdigest()
    if a.manifest:
        want = [f['sha256'] for f in json.loads(pathlib.Path(a.manifest).read_text())['files'] if f['name'] == src.name]
        if want != [digest]:
            refuse('%s does not have the SHA-256 of the manifest' % src.name)
    out = pathlib.Path(a.files[1])
    out.mkdir(parents=True, exist_ok=True)
    parts = [(out / ('%s-%s.BIN' % (src.stem, lane)), img[i::2]) for i, lane in enumerate(('LOW-EVEN', 'HIGH-ODD'))]
    for p, _ in parts:
        if p.exists():
            refuse('%s exists' % p)
    for p, b in parts:
        p.write_bytes(b)
    if join(parts[0][0].read_bytes(), parts[1][0].read_bytes()) != img:
        print('FAIL the files read back do not make the image')
        return 1
    print('%s  %s' % (digest, src.name))
    for p, b in parts:
        print('%s  %s' % (hashlib.sha256(p.read_bytes()).hexdigest(), p.name))
    return 0


if __name__ == '__main__':
    sys.exit(main())
