# SPDX-License-Identifier: MIT
"""M16 identity checker (D112 exit 1): python tests/test_m16_identity.py
tools/m16_identity.py compares the current tree's builds with the stored, immutable M15 reference set (<private work folder>, or M16_IDENTITY_REF).
Here the checker is driven both ways: (a) the unmodified tree is IDENTICAL on the fast set; (b) RED: one code byte changed in a COPY of a built image is DIFFERENT;
(c) RED: bytes inside the permitted stamp mask are not flagged, and the byte just outside each mask range IS flagged (the mask is exact, derived, no wider than the stamp);
(d) RED: a changed fallback image, a fallback compared with another fallback's reference, and a real one-line source change committed in a private clone are all DIFFERENT;
(d3) RED (D120 (2)): the same one-byte edit left UNCOMMITTED in a private clone is DIFFERENT too: the checker builds the working tree (tools/treesnap.py), not HEAD;
(e) the stored side: a missing or altered reference image makes the checker refuse (exit 2), never pass;
(f) D113 retired switches (tools/m16_retired.json): a retired row is RETIRED, an unlisted missing row stays DIFFERENT, a stale or wrong list is refused.
M17 (D122 item 3): this stays an M16 test.  On a tree with M17_NO_* switches tools/m16_identity.py (--config auto, used by every call here) builds the M16
configuration, every M17_NO_* defined (tools/m17cfg.py); what is demanded (the stored M15 images, the exact mask) does not change.  On a tree with no M17
contract nothing is added.  The M17 contract itself is tests/test_m17_identity.py.
Nothing here edits this tree: images are changed as copies, the source change is made in a clone under the work directory.
Exit 1 on a FAIL or RED-MISSED; exit 2 if the reference set or NASM is missing (could-not-run)."""
import sys, os, json, pathlib, shutil, subprocess, tempfile, stat, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import m16_identity as m
import treesnap

tally = collections.Counter()
def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', (str(msg)[:300] if (not ok or len(str(msg)) < 100) else '(detail omitted on PASS)'))
def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:300])

REF = pathlib.Path(m.DEFAULT_REF)
if not (REF / 'manifest.json').is_file():
    print('COULD-NOT-RUN no reference manifest at', REF); sys.exit(2)
WORK = pathlib.Path(tempfile.mkdtemp(prefix='m16t', dir=os.environ.get('M16_WORK') or tempfile.gettempdir()))
def rm(f, p, e): os.chmod(p, stat.S_IWRITE); f(p)
try:
    man = m.load_reference(REF)
    rows = {r['id']: r for r in man['variants']}
    snap, was_dirty = treesnap.snapshot(ROOT)      # D120 (2): the working tree, uncommitted changes included (HEAD itself when clean)
    base, sha = m.make_base(ROOT, snap, WORK)
    print('INFO tree under test: %s (%s)' % (sha[:7], 'working tree snapshot, uncommitted changes included' if was_dirty else 'HEAD, clean tree'))
    try:
        _cfg = m.config_defs(base)      # M17 (D122 item 3): refused when the tree's switches and tools/m17_changes.json disagree
    except m.Refused as e:
        print('COULD-NOT-RUN', e); sys.exit(2)
    if _cfg: print('INFO the tree has an M17 contract: every variant is built in its M16 configuration, %d M17_NO_* defined: %s' % (len(_cfg), ' '.join(_cfg)))
    good('reference set intact (size, sha256, crc32 of every stored image)', not m.verify_reference(REF, man), m.verify_reference(REF, man)[:2])

    # (a) the unmodified tree
    code, out = m.check(REF, base, WORK, True, 4, log=lambda s: None)
    good('(a) fast set: unmodified tree, exit 0 and every variant IDENTICAL', code == 0 and len(out) >= 4 and all(v == 'IDENTICAL' for _, v, _ in out), (code, out[:5]))

    fast = m.derive_variants(base, fast=True)
    built = m.build_all(base, fast, WORK, 4)
    good('fast population is derived and non-empty: %d variants (boards x development,release)' % len(fast), len(fast) >= 2 and all(b['status'] == 'built' for b in built.values()), [k for k, b in built.items() if b['status'] != 'built'])
    vid = 'pb686:release'
    cur, row = built[vid], rows[vid]
    ref_img = (REF / row['file']).read_bytes()
    def verdict(img, mask=None, r=row, ref=ref_img):
        return m.diff_offsets(ref, r['mask'], img, mask or cur['mask'])

    # the mask against two real commits: what moved between 68be871 and this tree is inside the mask
    raw = [i for i in range(len(ref_img)) if ref_img[i] != cur['img'][i]]
    pos = m.positions(row['mask']) | m.positions(cur['mask'])
    # D159: a tree whose VERSION differs from the reference's may also differ at the version locations its build reports (each holding its ATLAS_VERSION);
    # a tree with the reference's VERSION gets no such allowance.  Section (g) drives both sides of this.
    import relcheck as _rc
    _same_v = _rc.stamp_of(cur['img'])['version'] == _rc.stamp_of(ref_img)['version']
    vpos = set() if _same_v else {i for s, e in cur['mask'].get('version', []) if cur['img'][s:e] == str(cur['mask'].get('version_value')).encode() for i in range(s, e)}
    good('raw diff M15 release vs this tree is inside the mask (%d bytes differ, mask holds %d, version locations %d)' % (len(raw), len(pos), len(vpos)), set(raw) <= pos | vpos, [hex(i) for i in raw if i not in pos | vpos][:5])
    good('mask kinds are only commit, date, bios (+ balance bytes)', {k for _, _, k in cur['mask']['ranges']} == {'commit', 'date', 'bios'}, cur['mask']['ranges'])

    # (b) a code byte
    free = next(i for i in range(0x100, len(cur['img'])) if i not in pos)
    mut = bytearray(cur['img']); mut[free] ^= 0x01
    d = verdict(bytes(mut))
    red('(b) one code byte (offset %05X) changed in a copy of %s is DIFFERENT' % (free, vid), d == [free], d[:4])
    mut = bytearray(cur['img']); mut[free] ^= 0x01
    cur2 = dict(cur, img=bytes(mut))
    v, _ = m.compare_variant(row, cur2, REF)
    red('(b) compare_variant reports DIFFERENT for it', v == 'DIFFERENT', v)

    # (c) the mask is exact
    kinds = collections.defaultdict(list)
    for s, e, k in cur['mask']['ranges']: kinds[k].append((s, e))
    for k, rs in kinds.items():
        s, e = rs[0]
        for off in (s, e - 1):
            b = bytearray(cur['img']); b[off] ^= 0xFF
            good('(c) a change inside the %s stamp range (offset %05X) is not flagged' % (k, off), verdict(bytes(b)) == [], verdict(bytes(b))[:3])
        for off in (s - 1, e):
            if off in pos: continue      # adjacent to another masked range: nothing to show here
            b = bytearray(cur['img']); b[off] ^= 0xFF
            red('(c) a change one byte outside the %s range (offset %05X) IS flagged' % (k, off), off in verdict(bytes(b)), verdict(bytes(b))[:3])
    for off in cur['mask']['balance']:
        b = bytearray(cur['img']); b[off] ^= 0xFF
        good('(c) the compensating checksum byte %05X is not flagged' % off, verdict(bytes(b)) == [])
    # neighbours of the balance bytes that are not themselves masked must be flagged
    for off in cur['mask']['balance']:
        for n in (off - 1, off + 1):
            if 0 <= n < len(cur['img']) and n not in pos:
                b = bytearray(cur['img']); b[n] ^= 0xFF
                red('(c) the byte next to the checksum byte (%05X) IS flagged' % n, n in verdict(bytes(b)), verdict(bytes(b))[:3])
                break
    # a mask widened by one byte on each side would hide the boundary change: show the control is real
    wide = dict(cur['mask'], ranges=[[s - 1, e + 1, k] for s, e, k in cur['mask']['ranges']])
    s0 = cur['mask']['ranges'][0][0]
    b = bytearray(cur['img']); b[s0 - 1] ^= 0xFF
    red('(c) control: a mask one byte wider would NOT flag the boundary byte (so the exact mask is what catches it)', verdict(bytes(b), wide) == [] and verdict(bytes(b)) != [], '')

    # (d) fallback
    fb = [v for v in m.derive_variants(base, boards=['pb686']) if v['mode'] == 'fallback']
    good('full population is derived: %d fallback switches per board' % len(fb), len(fb) > 0, '')
    fa, fbb = fb[0], fb[1]
    bres = m.build_all(base, [fa, fbb], WORK, 2)
    v, _ = m.compare_variant(rows[fa['id']], bres[fa['id']], REF)
    good('(d) %s fallback built from this tree is IDENTICAL to its reference' % fa['id'], v == 'IDENTICAL', v)
    img = bytearray(bres[fa['id']]['img']); k = next(i for i in range(0x100, len(img)) if i not in m.positions(bres[fa['id']]['mask']) | m.positions(rows[fa['id']]['mask'])); img[k] ^= 0x10
    v, det = m.compare_variant(rows[fa['id']], dict(bres[fa['id']], img=bytes(img)), REF)
    red('(d) a changed byte (%05X) in the %s fallback image is DIFFERENT' % (k, fa['id']), v == 'DIFFERENT', det)
    v, det = m.compare_variant(rows[fa['id']], bres[fbb['id']], REF)
    red('(d) %s compared with the reference of %s is DIFFERENT' % (fbb['id'], fa['id']), v == 'DIFFERENT', det)

    # (d2) a real source change, committed in a private clone: same-length text edit in src/core/m9b.asm
    clone, _ = m.make_base(ROOT, snap, WORK, 'clone')
    src = clone / 'src' / 'core' / 'm9b.asm'
    t = src.read_text(encoding='utf-8'); assert '8042 ok' in t
    src.write_text(t.replace('8042 ok', '8042 OK'), encoding='utf-8', newline='')
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-am', 'RED: one text byte'], cwd=clone, check=True, capture_output=True)
    cv = [v for v in m.derive_variants(clone, fast=True) if v['board'] == 'pb686']
    cres = m.build_all(clone, cv, WORK, 2)
    for v0 in cv:
        r = rows[v0['id']]
        v, det = m.compare_variant(r, cres[v0['id']], REF)
        red('(d) one source text byte changed (committed in a clone): %s is DIFFERENT' % v0['id'], v == 'DIFFERENT', det)

    # (d3) the same edit, NOT committed, in another private clone: the snapshot builds it (before D120 the checker built HEAD and said IDENTICAL)
    clone3, _ = m.make_base(ROOT, snap, WORK, 'clone3')
    src3 = clone3 / 'src' / 'core' / 'm9b.asm'
    t3 = src3.read_text(encoding='utf-8'); assert '8042 ok' in t3
    src3.write_text(t3.replace('8042 ok', '8042 OK'), encoding='utf-8', newline='')
    s3, d3 = treesnap.snapshot(clone3)
    head3 = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=clone3, capture_output=True, text=True).stdout.strip()
    good('(d3) a dirty clone snapshots to a new commit, not its HEAD', d3 and s3 != head3, (d3, s3[:7], head3[:7]))
    snapbase, _ = m.make_base(clone3, s3, WORK, 'snap3')
    cv3 = [v for v in m.derive_variants(snapbase, fast=True) if v['board'] == 'pb686']
    cres3 = m.build_all(snapbase, cv3, WORK, 2)
    for v0 in cv3:
        v, det = m.compare_variant(rows[v0['id']], cres3[v0['id']], REF)
        red('(d3) one source text byte changed and NOT committed (working-tree snapshot of a clone): %s is DIFFERENT' % v0['id'], v == 'DIFFERENT', det)

    # (g) D159, the version stamp.  Allowed differences from the M15 reference: the checksum byte(s) and the version locations the build reports from its listing
    # (stampmap), besides the commit/date/bios ranges.  Each version location must hold the candidate's ATLAS_VERSION, there must be exactly the expected number
    # of them, and a candidate whose VERSION equals the reference's gets no version exemption at all.  The candidates are private clones with tools/build.py
    # VERSION set (committed in the clone, so the stamp carries no '+'): one to a VERSION other than the reference's, one to the reference's own.
    import re, relcheck
    ref_v = relcheck.stamp_of(ref_img)['version']
    cand_v = ref_v[:-1] + str((int(ref_v[-1]) + 2) % 10)      # same length, another digit (M15 -> M17)
    def version_clone(name, ver):
        c, _ = m.make_base(ROOT, snap, WORK, name)
        bp = c / 'tools' / 'build.py'
        t = bp.read_text(encoding='utf-8')
        rx = re.compile(r'^VERSION = "([^"]*)"', re.M)
        assert len(rx.findall(t)) == 1, 'tools/build.py: exactly one VERSION line expected'
        field = ver.ljust(5)      # accepted because the identity tool builds with ATLAS_IDENTITY_REFVER
        if rx.search(t).group(1) != field:
            bp.write_text(rx.sub('VERSION = "%s"' % field, t), encoding='utf-8', newline='')
            subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-am', 'version ' + ver], cwd=c, check=True, capture_output=True)
        return c
    # the expected count, derived independently of the tool: the code lines of src/ and boards/ that place ATLAS_VERSION (not comments, not %define/%include)
    src_sites = set()      # by label: each banner has one line per form (test, release, before 0.91) and one of them is assembled
    for sub in ('src', 'boards'):
        for f in sorted((ROOT / sub).rglob('*')):
            if f.suffix.lower() in ('.asm', '.inc'):
                for ln in f.read_text(encoding='utf-8', errors='replace').splitlines():
                    code = ln.split(';', 1)[0]
                    if re.search(r'\bATLAS_VERSION\b', code) and not re.match(r'\s*%(define|include)\b', code): src_sites.add(code.split(':', 1)[0].strip())
    src_sites = len(src_sites)
    good('(g) the tool\'s expected version-location count equals the source\'s ATLAS_VERSION placements (%d)' % src_sites, src_sites > 0 and getattr(m, 'VERSION_SITES', None) == src_sites, getattr(m, 'VERSION_SITES', None))

    cs = version_clone('vstamp', cand_v)
    sv = m.derive_variants(cs, fast=True)
    sres = m.build_all(cs, sv, WORK, 4)
    for v0 in sv:
        r0 = sres[v0['id']]
        sver = relcheck.stamp_of(r0['img'])['version'] if r0['status'] == 'built' else None
        v, det = m.compare_variant(rows.get(v0['id']), r0, REF)
        good('(g) %s with VERSION %s (reference %s) is IDENTICAL: only the reported version locations, commit/date/bios and checksum bytes differ' % (v0['id'], cand_v, ref_v), sver == cand_v and v == 'IDENTICAL', (sver, v, det))
    s_cur = sres[vid]
    s_mask = s_cur['mask']
    s_img = s_cur['img']
    s_sites = [tuple(x) for x in s_mask.get('version', [])]
    s_pos = m.positions(row['mask']) | m.positions(s_mask)
    dig = [i for i in range(len(s_img)) if ref_img[i] != s_img[i] and i not in s_pos]      # what the stamp changed outside the old mask, measured
    site_pos = {i for s, e in s_sites for i in range(s, e)}
    good('(g) %s: the stamp changed %d byte(s) outside the commit/date/bios/checksum mask, each inside a reported version location; %d location(s) reported, each holding %r'
         % (vid, len(dig), len(s_sites), cand_v),
         len(dig) == src_sites and len(s_sites) == src_sites and set(dig) <= site_pos and all(any(s <= i < e for i in dig) for s, e in s_sites)
         and all(s_img[s:e] == cand_v.encode() for s, e in s_sites) and s_mask.get('version_value') == cand_v, (['%05X' % i for i in dig], s_sites, s_mask.get('version_value')))
    sverdict = lambda img, mask=None, ref=ref_img: m.diff_offsets(ref, row['mask'], img, mask or s_mask)
    other = next(c for c in '0123456789' if c not in (ref_v[-1], cand_v[-1]))
    n_r1 = 0
    for i in dig:      # (r1) right location, wrong digit
        b = bytearray(s_img); b[i] = ord(other)
        d = sverdict(bytes(b))
        n_r1 += 1
        red('(g r1) version location byte %05X set to %r (ATLAS_VERSION is %r): DIFFERENT' % (i, other, cand_v), bool(d) and i in d, d[:4])
    red('(g r1) at least one version location was exercised', n_r1 > 0, n_r1)
    for i in dig:      # one location at a time: the reference's VERSION is read from its own banner, so altering every copy would just make another VERSION
        b = bytearray(ref_img); b[i] = ord(other)
        d = sverdict(s_img, ref=bytes(b))
        red('(g r1) a reference whose version location %05X does not hold the reference VERSION: DIFFERENT' % i, bool(d), d[:4])
    # (r2) a non-version byte changed to the digit value: just outside each version location, and a free byte
    excl = s_pos | site_pos
    r2 = sorted({o for s, e in s_sites for o in (s - 1, e)} | {next(i for i in range(0x100, len(s_img)) if i not in excl and s_img[i] != ord(cand_v[-1]))})
    if not s_sites:
        r2 += [o for i in dig for o in (i - 3, i + 1)]      # no reported locations: the bytes either side of each measured digit
    for o in r2:
        if o in excl or s_img[o] == ord(cand_v[-1]): continue
        b = bytearray(s_img); b[o] = ord(cand_v[-1])
        d = sverdict(bytes(b))
        red('(g r2) non-version byte %05X set to the digit %r: DIFFERENT' % (o, cand_v[-1]), o in d, d[:4])
    # (r3) a third copy of the version text: unreported, and reported as an extra version location
    run = len(cand_v)
    k = next(i for i in range(0x100, len(s_img) - run) if not any(j in excl for j in range(i, i + run)) and s_img[i:i + run] != cand_v.encode())
    b = bytearray(s_img); b[k:k + run] = cand_v.encode()
    d = sverdict(bytes(b))
    red('(g r3) a third copy of %r at %05X, not reported: DIFFERENT' % (cand_v, k), any(j in d for j in range(k, k + run)), d[:4])
    m3 = dict(s_mask, version=[list(x) for x in s_sites] + [[k, k + run]], version_value=cand_v)
    d = sverdict(bytes(b), m3)
    red('(g r3) the same third copy reported as a version location (%d locations, %d expected): DIFFERENT' % (len(s_sites) + 1, src_sites), bool(d), d[:4])
    rb = bytearray(ref_img); rb[k:k + run] = ref_v.encode()      # the reference holds its VERSION there too: only the count can catch it
    d = sverdict(bytes(b), m3, ref=bytes(rb))
    red('(g r3) a third reported location holding %r in the candidate and %r in the reference (%d locations, %d expected): DIFFERENT' % (cand_v, ref_v, len(s_sites) + 1, src_sites), bool(d), d[:4])
    if s_sites:
        m1 = dict(s_mask, version=[list(x) for x in s_sites[:-1]])
        d = sverdict(s_img, m1)
        red('(g r3) one version location fewer than expected (%d of %d): DIFFERENT' % (len(s_sites) - 1, src_sites), bool(d), d[:4])
        b = bytearray(s_img); s, e = s_sites[-1]; b[s:e] = ref_img[s:e]      # the dropped location holds the reference bytes: only the count can catch it
        d = sverdict(bytes(b), m1)
        red('(g r3) one location fewer, the dropped one holding the reference bytes: DIFFERENT', bool(d), d[:4])
    # (r3) zero version locations reported while the VERSIONs differ (e.g. both banners hold literal reference text): the verdict path must refuse it
    m0 = dict(s_mask, version=[], version_value=cand_v)
    v, det = m.compare_variant(row, dict(s_cur, img=ref_img, mask=m0), REF)
    red('(g r3) an image equal to the reference with VERSION %s and 0 version locations reported (%d expected): compare_variant is DIFFERENT' % (cand_v, src_sites), v == 'DIFFERENT', (v, det))
    # (r4) a candidate with the reference's VERSION: every byte is compared, a version location included
    if relcheck.stamp_of(cur['img'])['version'] == ref_v:
        same = cur
    else:
        csame = version_clone('vsame', ref_v)
        same = m.build_all(csame, [v for v in m.derive_variants(csame, fast=True) if v['id'] == vid], WORK, 1)[vid]
    v, det = m.compare_variant(row, same, REF)
    good('(g r4) control: %s with VERSION %s (= the reference\'s) is IDENTICAL' % (vid, ref_v), relcheck.stamp_of(same['img'])['version'] == ref_v and v == 'IDENTICAL', (v, det))
    n_r4 = 0
    for i in dig:
        b = bytearray(same['img']); b[i] = ord(cand_v[-1])
        d = m.diff_offsets(ref_img, row['mask'], bytes(b), same['mask'])
        n_r4 += 1
        red('(g r4) VERSION %s = the reference\'s: version location byte %05X changed to %r is DIFFERENT' % (ref_v, i, cand_v[-1]), i in d, d[:4])
    red('(g r4) at least one version location was exercised', n_r4 > 0, n_r4)

    # (e) the stored side
    tmp = WORK / 'ref2'; shutil.copytree(REF, tmp)
    for p in tmp.rglob('*'): os.chmod(p, stat.S_IWRITE)
    p = tmp / row['file']; b = bytearray(p.read_bytes()); b[free] ^= 1; p.write_bytes(bytes(b))
    red('(e) an altered stored image makes verify_reference report it (checker exits 2, builds nothing)', len(m.verify_reference(tmp, m.load_reference(tmp))) == 1, '')
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'm16_identity.py'), '--fast', '--ref', str(tmp), '--work', str(WORK)], capture_output=True, text=True)
    red('(e) tools/m16_identity.py --ref <altered copy> exits 2', r.returncode == 2 and 'damaged' in r.stdout, (r.returncode, r.stdout[-200:]))
    (tmp / row['file']).unlink()
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'm16_identity.py'), '--fast', '--ref', str(tmp), '--work', str(WORK)], capture_output=True, text=True)
    red('(e) a missing stored image exits 2', r.returncode == 2, (r.returncode, r.stdout[-200:]))
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'm16_identity.py'), '--fast', '--ref', str(WORK / 'nowhere')], capture_output=True, text=True)
    red('(e) a missing manifest exits 2', r.returncode == 2, (r.returncode, r.stdout[-200:]))

    # (f) retired switches (D113): a retired row is RETIRED, an unlisted missing row stays DIFFERENT, and a list that disagrees with the tree is refused
    ret = m.load_retired(base)
    good('(f) the tree\'s retired list loads: %d switch(es)' % len(ret['switches']), isinstance(ret['switches'], list))
    fbrow = next(r for r in man['variants'] if r['mode'] == 'fallback' and r['board'] == 'pb686')
    one = {fbrow['id']: fbrow}
    o = m.missing_rows(one, set(), {fbrow['label']}, False, None)
    good('(f) a reference row whose switch is retired is RETIRED', o == [(fbrow['id'], 'RETIRED', o[0][2])], o)
    o = m.missing_rows(one, set(), set(), False, None)
    red('(f) the same row with no retired list is DIFFERENT (absence is never a pass)', o and o[0][1] == 'DIFFERENT', o)
    devrow = rows['pb686:development']
    o = m.missing_rows({devrow['id']: devrow}, set(), {devrow['label']}, False, None)
    red('(f) a normal image cannot be retired (development listed as retired stays DIFFERENT)', o and o[0][1] == 'DIFFERENT', o)
    labels = {r['label'] for r in man['variants'] if r['mode'] == 'fallback'}
    evp = WORK / 'ev.txt'; evp.write_bytes(b'evidence')
    import hashlib
    evh = hashlib.sha256(b'evidence').hexdigest()
    def refused(retd, present):
        try:
            m.check_retired(retd, present, labels); return False
        except m.Refused:
            return True
    lab = fbrow['label']
    good('(f) a retired switch gone from the source, with a reference variant and intact evidence, is accepted', not refused(dict(switches=[lab], evidence=str(evp), sha256=evh), []))
    red('(f) a retired switch still in the source is refused', refused(dict(switches=[lab], evidence=str(evp), sha256=evh), [lab]))
    red('(f) a retired name with no reference variant is refused', refused(dict(switches=['NO_F1_NOSUCH'], evidence=str(evp), sha256=evh), []))
    red('(f) evidence whose sha256 changed is refused', refused(dict(switches=[lab], evidence=str(evp), sha256='0' * 64), []))
finally:
    shutil.rmtree(WORK, onerror=rm)
print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
