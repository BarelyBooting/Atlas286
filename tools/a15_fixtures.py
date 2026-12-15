# SPDX-License-Identifier: MIT
"""M14 A15 (RECONCILIATION decision 26): IDENTIFY fixtures from three real CHS-only drives on record in an unpublished sibling project.

Reads ONLY the 512-byte IDENTIFY dumps named in docs/research/m14-specs/SPEC-chs-real-drives.md (never a sector image, never a
listing), and writes a fixture copy of each with words 10-19 (the drive serial) zeroed and word 255 re-summed when the dump carries
the A5h signature. Beside the fixtures, MANIFEST.json records the source path, the source sha256 and the fixture sha256. The serial
is never printed, logged or kept.

    python tools/a15_fixtures.py            write tests/fixtures/m14-a15/*.ident and MANIFEST.json
    python tools/a15_fixtures.py --check    re-derive from the sources and compare (exit 1 on any difference); COULD-NOT-RUN if a source is absent
"""
import hashlib, json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / 'tests/fixtures/m14-a15'
SOURCES = {
    'wdac280': r'<private drive records>/WDAC280\identify-2026-09-24.bin',
    'st3250a': r'<private drive records>/ST3250A\rig-2026-09-25\identify.bin',
    'wdac2120': r'<private drive records>/WDAC2120\rig-2026-09-25\identify.bin',
}


def blank(raw):
    """words 10-19 zeroed; word 255 checksum (high byte) re-derived when its low byte is the A5h signature"""
    b = bytearray(raw)
    if len(b) != 512:
        raise SystemExit('an IDENTIFY dump is 512 bytes; got %d' % len(b))
    b[20:40] = bytes(20)
    if b[510] == 0xA5:
        b[511] = (-sum(b[:511])) & 0xFF
    return bytes(b)


def main():
    check = '--check' in sys.argv
    man, bad = {}, []
    for name, src in SOURCES.items():
        p = pathlib.Path(src)
        if not p.exists():
            print('COULD-NOT-RUN', name, 'source absent:', src)
            if check:
                sys.exit(2)
            continue
        raw = p.read_bytes()
        fx = blank(raw)
        man[name] = {'source': src, 'source_sha256': hashlib.sha256(raw).hexdigest(), 'fixture': name + '.ident',
                     'fixture_sha256': hashlib.sha256(fx).hexdigest(), 'blanked_words': '10-19', 'word255_resummed': raw[510] == 0xA5}
        if check:
            have = (OUT / (name + '.ident')).read_bytes() if (OUT / (name + '.ident')).exists() else None
            if have != fx:
                bad.append(name)
        else:
            OUT.mkdir(parents=True, exist_ok=True)
            (OUT / (name + '.ident')).write_bytes(fx)
    if check:
        old = json.loads((OUT / 'MANIFEST.json').read_text())
        if old != man:
            bad.append('MANIFEST.json')
        print('FAIL' if bad else 'PASS', 'fixtures re-derived from the sources', bad or '')
        sys.exit(1 if bad else 0)
    (OUT / 'MANIFEST.json').write_text(json.dumps(man, indent=1, sort_keys=True) + '\n')
    for k, v in man.items():
        print(k, 'fixture', v['fixture_sha256'][:16], 'word255 re-summed' if v['word255_resummed'] else 'no word 255 signature')


if __name__ == '__main__':
    main()
