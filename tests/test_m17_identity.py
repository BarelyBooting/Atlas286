# SPDX-License-Identifier: MIT
"""M17 identity, the differential contract (D122 item 3): python tests/test_m17_identity.py [--fast]

M17 may differ from M16 only where an approved M17 change requires it.  Each approved byte-changing change has a fallback switch M17_NO_<NAME> in src/ or
boards/ that builds exactly the M16 code for it; tools/m17_changes.json lists them (commit, review item, decision, reason).  Every M17_NO_* defined is the
M16 CONFIGURATION (tools/m17cfg.py), and it must build the stored M15/M16 images of <private work folder> (tools/m16_identity.py, the same mask).

  (i)   the manifest and the switch population of src/boards agree, both directions; the population is not empty
  (ii)  the M16 configuration is IDENTICAL to the reference set: every variant (--fast: development and release of each board)
  (iii) RED: an unapproved one-byte code change, made in a private clone outside every M17_NO_* block (subject derived: the first `mov al, 0xNN` at %if depth 0
        of src/core/post.asm), makes the M16 configuration DIFFERENT; the unmodified tree is (ii)
  (iv)  RED: in a private copy, a switch in the source missing from the manifest, a manifest entry with no switch, an empty manifest, a manifest with every
        switch gone from the source and a switch that is only a comment are each refused by tools/m17cfg.py, and a refused tree makes tools/m16_identity.py
        exit 2 (could-not-run, never a pass); the unmodified copy is accepted
        D178 (M18): the same for the M18_NO_* family and tools/m18_changes.json (a missing entry, a ghost entry), and a listed M18_NO_* switch joins
        the M16 configuration
  (v)   each M17_NO_* alone builds (development, both boards); and with every OTHER switch defined but this one, the development image of at least one board is
        DIFFERENT from the reference (each switch is needed: none is dead, none is covered by another)
Evidence: NASM builds compared byte for byte outside the stamp mask.  No emulator, no iron.  Nothing here edits this tree: changes are made in clones/copies.
Exit 1 on a FAIL or RED-MISSED; exit 2 if it could not run (no reference, no NASM, a refused tree, a build that could not be made)."""
import sys, os, json, pathlib, re, shutil, subprocess, tempfile, stat, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import m16_identity as m
import m17cfg
import treesnap

FAST = '--fast' in sys.argv[1:]
JOBS = int(os.environ.get('M17_IDENT_JOBS', '4'))
tally = collections.Counter()


def good(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:400])


def red(name, ok, msg=''):
    tally['RED-CAUGHT' if ok else 'RED-MISSED'] += 1
    print('PASS RED' if ok else 'FAIL RED', name, '|', str(msg)[:400])


def cnr(why):
    print('COULD-NOT-RUN', why)
    sys.exit(2)


REF = pathlib.Path(m.DEFAULT_REF)
if not (REF / 'manifest.json').is_file():
    cnr('no reference manifest at %s' % REF)
WORK = pathlib.Path(tempfile.mkdtemp(prefix='m17t', dir=os.environ.get('M16_WORK') or tempfile.gettempdir()))


def rm(f, p, e):
    os.chmod(p, stat.S_IWRITE); f(p)


def subject_line(text):
    """(index, line) of the first `mov al, 0xNN` at %if depth 0 (assembled in every configuration, so outside every M17_NO_* block), or None"""
    depth = 0
    for i, ln in enumerate(text.split('\n')):
        s = ln.split(';')[0].strip()
        if re.match(r'%(if|ifn?def|ifidni?|ifmacro)\b', s) or re.match(r'%i?macro\b', s):
            depth += 1; continue
        if re.match(r'%(endif|endmacro)\b', s):
            depth -= 1; continue
        if depth == 0 and re.match(r'mov\s+al,\s*0x[0-9A-Fa-f]{2}\s*$', s):
            return i, ln
    return None


try:
    man = m.load_reference(REF)
    rows = {r['id']: r for r in man['variants']}
    bad = m.verify_reference(REF, man)
    if bad:
        cnr('reference set damaged: %s' % bad[:2])
    snap, was_dirty = treesnap.snapshot(ROOT)
    base, sha = m.make_base(ROOT, snap, WORK)
    print('INFO tree under test: %s (%s); mode %s' % (sha[:7], 'working tree snapshot, uncommitted changes included' if was_dirty else 'HEAD, clean tree', 'FAST' if FAST else 'FULL'))

    # (i) the manifest and the population
    probs, pop, ents = m17cfg.check(base)
    good('(i) tools/m17_changes.json and the M17_NO_* switches of src/boards agree, both directions (%d switches, derived by grep)' % len(pop), not probs and ents is not None and len(pop) > 0, probs or ('no manifest' if ents is None else ''))
    if probs or ents is None or not pop:
        cnr('the tree has no consistent M17 contract: %s' % (probs or 'no tools/m17_changes.json'))
    cfg = m16cfg = m.config_defs(base, 'm16')
    switches = sorted(pop)
    print('INFO the M16 configuration: %s' % ' '.join(cfg))

    # (ii) the M16 configuration is identical to the stored M15/M16 images
    code, out = m.check(REF, base, WORK, FAST, JOBS, log=lambda s: None, config='m16')
    nid = sum(1 for _, v, _ in out if v == 'IDENTICAL'); nret = sum(1 for _, v, _ in out if v == 'RETIRED')
    good('(ii) the M16 configuration is IDENTICAL to %s: %d of %d variants (%s set), %d RETIRED rows' % (REF, nid, len(out) - nret, 'fast' if FAST else 'full', nret),
         code == 0 and nid == len(out) - nret and nid >= 2, [(i, v, d) for i, v, d in out if v not in ('IDENTICAL', 'RETIRED')][:4])
    if code == 2:
        cnr('(ii) could not build: %s' % [(i, d) for i, v, d in out if v == 'COULD-NOT-BUILD'][:3])

    # (iii) RED: an unapproved one-byte code change outside every M17_NO_* block
    clone, _ = m.make_base(ROOT, snap, WORK, 'clone')
    srcf = clone / 'src' / 'core' / 'post.asm'
    raw = srcf.read_bytes().decode('utf-8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    lines = raw.replace('\r\n', '\n').split('\n')
    sub = subject_line('\n'.join(lines))
    if sub is None:
        red('(iii) a subject line exists (first `mov al, 0xNN` at %if depth 0 of src/core/post.asm)', False, 'none found: an empty population is a refusal')
    else:
        i, ln = sub
        mm = re.search(r'0x([0-9A-Fa-f]{2})', ln)
        new = '0x%02X' % ((int(mm.group(1), 16) + 1) & 0xFF)
        lines[i] = ln[:mm.start()] + new + ln[mm.end():]
        srcf.write_bytes(nl.join(lines).encode('utf-8'))
        subprocess.run(['git', '-c', 'gc.auto=0', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-am', 'RED: one unapproved code byte'], cwd=clone, check=True, capture_output=True)
        print('INFO (iii) subject: src/core/post.asm line %d %r -> %s' % (i + 1, ln.strip(), new))
        cv = [v for v in m.derive_variants(clone, fast=True, config='m16')]
        cres = m.build_all(clone, cv, WORK, JOBS)
        for v0 in cv:
            v, det = m.compare_variant(rows[v0['id']], cres[v0['id']], REF)
            red('(iii) one unapproved code byte changed outside every M17_NO_* block (committed in a clone): the M16 configuration of %s is DIFFERENT' % v0['id'], v == 'DIFFERENT', det)

    # (iv) RED: the manifest check, both directions, in private copies of src/, boards/ and the manifest
    def copy_tree(name):
        d = WORK / name
        for sub_ in ('src', 'boards'):
            shutil.copytree(base / sub_, d / sub_)
        (d / 'tools').mkdir(parents=True)
        for _pfx, mf in getattr(m17cfg, 'FAMILIES', (('M17_NO_', m17cfg.MANIFEST),)):      # D178: every family's manifest the tree has (M18 adds tools/m18_changes.json)
            if (base / mf).is_file():
                shutil.copy2(base / mf, d / mf)
        return d
    def manifest(d):
        return json.loads((d / m17cfg.MANIFEST).read_text(encoding='utf-8'))
    def put_manifest(d, j):
        (d / m17cfg.MANIFEST).write_text(json.dumps(j, indent=1), encoding='utf-8')
    def refused(d):
        try:
            m17cfg.m16_config(d); return None
        except m17cfg.Refused as e:
            return str(e)
    first = switches[0]
    d0 = copy_tree('iv0')
    good('(iv) the unmodified copy is accepted (control)', refused(d0) is None, refused(d0))
    d1 = copy_tree('iv1')
    f1 = d1 / 'src' / 'core' / 'post.asm'
    f1.write_bytes(f1.read_bytes() + b'\r\n%ifndef M17_NO_ZZTEST\r\n        nop\r\n%endif\r\n')
    r1 = refused(d1)
    red('(iv) a switch in the source missing from the manifest (M17_NO_ZZTEST) is refused, and named', bool(r1) and 'M17_NO_ZZTEST' in r1, r1)
    d2 = copy_tree('iv2')
    j = manifest(d2); j['switches'] = [e for e in j['switches'] if e['switch'] != first]; put_manifest(d2, j)
    r2 = refused(d2)
    red('(iv) a manifest without the entry for %s (still in the source) is refused, and names it' % first, bool(r2) and first in r2, r2)
    d3 = copy_tree('iv3')
    j = manifest(d3); j['switches'].append(dict(j['switches'][0], switch='M17_NO_ZZGHOST')); put_manifest(d3, j)
    r3 = refused(d3)
    red('(iv) a manifest entry with no switch in the source (M17_NO_ZZGHOST) is refused, and named', bool(r3) and 'M17_NO_ZZGHOST' in r3, r3)
    d4 = copy_tree('iv4')
    j = manifest(d4); j['switches'] = []; put_manifest(d4, j)
    r4 = refused(d4)
    red('(iv) an empty manifest is refused (an empty population is never a pass)', bool(r4) and 'no switch' in r4, r4)
    d5 = copy_tree('iv5')
    for f in list((d5 / 'src').rglob('*')) + list((d5 / 'boards').rglob('*')):
        if f.suffix.lower() in ('.asm', '.inc'):
            t = f.read_bytes().decode('utf-8', 'replace')
            if 'M17_NO_' in t:
                f.write_bytes(t.replace('M17_NO_', 'M17_XX_').encode('utf-8'))
    r5 = refused(d5)
    red('(iv) a manifest whose switches are all gone from the source (empty population) is refused', bool(r5) and 'finds no M17_NO_' in r5, r5)
    d6 = copy_tree('iv6')
    f6 = d6 / 'src' / 'core' / 'post.asm'
    f6.write_bytes(f6.read_bytes() + b'\r\n; M17_NO_ZZCOMMENT is only a comment\r\n')
    j = manifest(d6); j['switches'].append(dict(j['switches'][0], switch='M17_NO_ZZCOMMENT')); put_manifest(d6, j)
    r6 = refused(d6)
    red('(iv) a switch that is only a comment (M17_NO_ZZCOMMENT, listed in the manifest) is refused as dead', bool(r6) and 'M17_NO_ZZCOMMENT' in r6 and 'tests it' in r6, r6)
    # D178 (the owner's AR-13): the M18_NO_* family is checked by the same rules, and its switches join the M16 configuration
    M18MAN = 'tools/m18_changes.json'
    d8 = copy_tree('iv8')
    f8 = d8 / 'src' / 'core' / 'post.asm'
    f8.write_bytes(f8.read_bytes() + b'\r\n%ifndef M18_NO_ZZTEST\r\n        nop\r\n%endif\r\n')
    r8 = refused(d8)
    red('(iv) an M18_NO_* switch in the source (M18_NO_ZZTEST) that tools/m18_changes.json does not list is refused, and named', bool(r8) and 'M18_NO_ZZTEST' in r8, r8)
    d9 = copy_tree('iv9')
    f9 = d9 / 'src' / 'core' / 'post.asm'
    f9.write_bytes(f9.read_bytes() + b'\r\n%ifndef M18_NO_ZZOK\r\n        nop\r\n%endif\r\n')
    j9 = json.loads((d9 / M18MAN).read_text(encoding='utf-8')) if (d9 / M18MAN).is_file() else dict(schema=1, switches=[])
    j9['switches'].append(dict(manifest(d9)['switches'][0], switch='M18_NO_ZZOK'))
    (d9 / M18MAN).write_text(json.dumps(j9, indent=1), encoding='utf-8')
    try:
        c9 = m17cfg.m16_config(d9); r9 = None
    except m17cfg.Refused as e:
        c9, r9 = None, str(e)
    good('(iv) an M18_NO_* switch listed in tools/m18_changes.json is accepted, and the M16 configuration defines it with every M17_NO_*',
         r9 is None and '-DM18_NO_ZZOK' in c9['defs'] and all(('-D' + s_) in c9['defs'] for s_ in switches), r9 or (c9 and c9['defs'][-3:]))
    d10 = copy_tree('iv10')
    j10 = json.loads((d10 / M18MAN).read_text(encoding='utf-8')) if (d10 / M18MAN).is_file() else dict(schema=1, switches=[])
    j10['switches'].append(dict(manifest(d10)['switches'][0], switch='M18_NO_ZZGHOST'))
    (d10 / M18MAN).write_text(json.dumps(j10, indent=1), encoding='utf-8')
    r10 = refused(d10)
    red('(iv) a tools/m18_changes.json entry with no switch in the source (M18_NO_ZZGHOST) is refused, and named', bool(r10) and 'M18_NO_ZZGHOST' in r10, r10)
    try:
        m.derive_variants(d1, fast=True); r7 = None
    except m.Refused as e:
        r7 = str(e)
    red('(iv) tools/m16_identity.py refuses the tree of the first case (no variant is built, so it cannot pass)', bool(r7) and 'M17_NO_ZZTEST' in r7, r7)
    clone8, _ = m.make_base(ROOT, snap, WORK, 'clone8')
    (clone8 / m17cfg.MANIFEST).write_text(json.dumps(dict(manifest(d2)), indent=1), encoding='utf-8')
    subprocess.run(['git', '-c', 'gc.auto=0', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-am', 'RED: a manifest entry dropped'], cwd=clone8, check=True, capture_output=True)
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'm16_identity.py'), '--fast', '--src', str(clone8), '--rev', 'HEAD', '--work', str(WORK)], capture_output=True, text=True)
    red('(iv) tools/m16_identity.py on a clone whose manifest lacks %s exits 2 (could-not-run) and names it' % first, r.returncode == 2 and first in r.stdout, (r.returncode, r.stdout.strip()[-200:]))

    # (v) each switch alone builds; every other switch without this one is DIFFERENT (the switch is needed)
    boards = sorted({r_['board'] for r_ in man['variants']})
    vs = []
    for s in switches:
        for b in boards:
            vs.append(dict(id='%s:alone:%s' % (b, s), board=b, label='development', mode='development', defs=[], cfg=['-D' + s], refver=m.ref_field(man)))      # D228 item 5: built at the reference's VERSION width
            vs.append(dict(id='%s:allbut:%s' % (b, s), board=b, label='development', mode='development', defs=[], cfg=[c for c in cfg if c != '-D' + s], refver=m.ref_field(man)))
    vres = m.build_all(base, vs, WORK, JOBS)
    for s in switches:
        alone = [vres['%s:alone:%s' % (b, s)]['status'] for b in boards]
        good('(v) -D%s alone builds (development, %s)' % (s, ' '.join(boards)), all(x == 'built' for x in alone), [vres['%s:alone:%s' % (b, s)].get('why') for b in boards if vres['%s:alone:%s' % (b, s)]['status'] != 'built'])
        verd = {b: m.compare_variant(rows[b + ':development'], vres['%s:allbut:%s' % (b, s)], REF) for b in boards}
        good('(v) every M17_NO_* but %s: the development image differs from the reference on at least one board (the switch is needed)' % s,
             any(v == 'DIFFERENT' for v, _ in verd.values()) and not any(v == 'COULD-NOT-BUILD' for v, _ in verd.values()), {b: v + ': ' + d[:60] for b, (v, d) in verd.items()})
finally:
    shutil.rmtree(WORK, onerror=rm)
print(dict(tally))
sys.exit(1 if tally['FAIL'] or tally['RED-MISSED'] else 0)
