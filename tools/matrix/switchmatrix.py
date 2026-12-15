#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M15 SWITCH-MATRIX gate (contracts section 19, D79 correction 5; pairs: contracts section 21, re-derived here).  Tools only: no ROM byte is changed.

    python tools/matrix/switchmatrix.py [--rev HEAD] [--work DIR] [--board B ...] [--only single|pair|identity ...] [--json OUT]
    python tools/matrix/switchmatrix.py --list          (the switch population, the switch map and the pair list with the reason for each pair; builds nothing)

What is checked (PASS / FAIL / COULD-NOT-RUN kept apart; a could-not-run never counts as a pass):
  MAP    the switch map (tools/matrix/switchmap.json, a declared ledger like tests/priv.py) against the tree, both ways:
         SM-R1 every M15_NO_* in src/ and boards/ (relcheck.switch_population, a grep) belongs to exactly one group; SM-R2 one switch per group, one group per switch;
         no map row for a switch the source no longer has; every group of the contracts' summary table names the same switch the map does;
         pairs: every pair's switches exist; every contracts SWP row is in the map (or retired with a reason); every pair DERIVED from the source (two switches guarding
         code in the same routine, code_pairs()) is in the map; every pair carries a reason.
  LINT   tools/lint_bda.py and the PRIV-MAP ledger checks (tests/priv.py) on the source.  Both read every branch of every %if, so one run covers every build of the matrix.
  BUILD  per board, per configuration (FULL; every single switch off; every map pair off; all post-L0 switches off; every switch off), in a `git archive` export of --rev
         (outside any repository: the banner then says `nogit`, as in the ledger's identity measurements):
         it builds (tools/build.py of that export, ATLAS_BUILD_DATE=2026-10-12); a -DSYMMAP rebuild is byte-identical (so its map describes the bytes);
         verify-build VERIFIED (non-plain builds; a plain build is refused by verify-build by design, so it gets the structural sums instead);
         STAMP (SM-R4): a fallback's banner names every switch it was built with and its file names carry its fallback tag;
         imgmatrix S7 (no fixed entry moved), S8 (a differing JMP target / vec handler is the same handler name), S9 (a one-sided vector is removed by a switch of the build).
  IDENT  identity-neutral (ATLAS_STAMP_PLAIN=1): all post-L0 switches off == L0, and the last group's switch alone == the previous chain tip, both read from the record table
         in docs/M15-UXP-PHASE-P-PLAN.md section 10.5 (never typed here); control: FULL != L0 and a one-byte change of the all-off image != L0 (the compare is not blind).
         M15 FRZFIX (D79 correction 1, stamp-neutral; a tools/matrix change, no ROM build input changed): the recorded image is rebuilt at the revision the table's heading
         names and must reproduce the recorded sha (anchor); the candidate then equals it on every byte outside both builds' stamp maps (tests/stampmap.py: each build's
         own listing + version.inc), and a one-byte change at a functional byte and at every byte bordering a stamp range must be seen.  A raw-sha compare failed after
         the M15 stamp (VERSION M14 -> M15) although only stamp bytes differed.
         M17 (D122 item 3): on a tree with M17_NO_* switches (tools/m17cfg.py, checked against tools/m17_changes.json) the CANDIDATE side of both identity compares is
         built again in the M16 configuration (the row's defines plus every M17_NO_*); the row's other checks keep the build without them.  The reference, the record
         table and the stamp-neutral compare are unchanged.  A tree with no M17 contract builds nothing extra; an inconsistent one makes the identity rows COULD-NOT-RUN.
Test-only hooks (env SWM_RED, tests/test_m15_switchmatrix.py drives each both ways):  buildfail:<A>+<B> (that pair's build gets MKBUILD_BUG=inject_checksum),
  verifyfail:<A>+<B> (one image byte of that pair flipped after the build, before verify-build), fbtokens:<A> (that single build gets MKBUILD_BUG=fbtokens: its banner omits NO_*)."""
import argparse, collections, hashlib, itertools, json, os, re, shutil, subprocess, sys, tarfile, tempfile, io, importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "matrix"))
import relcheck
import m17cfg
import imgmatrix as im
sys.path.append(str(ROOT / "tests"))      # appended: nothing in tests/ may shadow a tools module
import stampmap                 # M15 FRZFIX (D79 correction 1): the one stamp-map derivation, shared with tests/test_m15_a1.py (the build's own listing + version.inc, never typed)

MAP_PATH = ROOT / "tools" / "matrix" / "switchmap.json"
CONTRACTS = "docs/M15-GROUP-CONTRACTS-2026-10-13.md"
ID_DOC = "docs/M15-UXP-PHASE-P-PLAN.md"
DATE = im.MATRIX_DATE


class Refused(Exception):
    pass


# ------------------------------------------------------------------------------------------------ the source: which switch guards which routine
_IF = re.compile(r"^\s*%(ifn?def|if|ifidn|ifnidn|ifmacro|ifctx|ifempty|ifnum|ifstr|ifid|iftoken)\b\s*(\S*)", re.I)
_DEF = re.compile(r"^\s*%define\s+(M15_[A-Z0-9_]+)\b")
_LAB = re.compile(r"^([A-Za-z_$?@][\w$?@]*)\s*:")


def source_texts(root):
    out = {}
    for sub in ("src", "boards"):
        for p in sorted((Path(root) / sub).rglob("*")):
            if p.suffix.lower() in (".asm", ".inc"):
                out[p.relative_to(root).as_posix()] = p.read_text(encoding="utf-8", errors="replace")
    return out


def aliases(texts):
    """{macro: switch}: a `%define M15_X` made only inside `%ifndef M15_NO_Y` is the switch Y's ON-macro (M15_A1, M15_B3, M15_C22), derived from the source"""
    out = {}
    for t in texts.values():
        stack = []
        for ln in t.splitlines():
            code = ln.split(";", 1)[0]
            m = _IF.match(code)
            if m:
                stack.append((m.group(1).lower(), m.group(2))); continue
            if re.match(r"^\s*%endif\b", code, re.I):
                if stack: stack.pop()
                continue
            d = _DEF.match(code)
            if d:
                sw = [s for k, s in stack if k == "ifndef" and s.startswith("M15_NO_")]
                if len(sw) == 1 and not d.group(1).startswith("M15_NO_"):
                    out[d.group(1)] = sw[0]
    return out


def guarded_routines(texts=None, root=None):
    """{switch: {(file, routine)}}: every code line whose assembly depends on the switch (inside an %ifdef/%ifndef of M15_NO_X or of its ON-macro, either branch), keyed by
    the routine it sits in (the nearest global label above it in the same file; `(file top)` before any label)"""
    texts = texts if texts is not None else source_texts(root or ROOT)
    al = aliases(texts)
    out = collections.defaultdict(set)
    for f, t in texts.items():
        stack, routine = [], "(file top)"
        for ln in t.splitlines():
            code = ln.split(";", 1)[0]
            m = _IF.match(code)
            if m:
                s = m.group(2)
                stack.append(s if s.startswith("M15_NO_") else al.get(s)); continue
            if re.match(r"^\s*%endif\b", code, re.I):
                if stack: stack.pop()
                continue
            if re.match(r"^\s*%(else|elif)", code, re.I):
                continue
            lb = _LAB.match(code)
            if lb and not lb.group(1).startswith("."):
                routine = lb.group(1)
            if not code.strip() or code.strip().startswith("%"):      # a preprocessor line (%define, %macro, ...) is not code on a path
                continue
            for s in {x for x in stack if x}:
                out[s].add((f, routine))
    return dict(out)


def code_pairs(texts=None, root=None):
    """{(A, B): [(file, routine), ...]}: two switches are a SOURCE-DERIVED relevant pair when both guard code in one routine (a shared path in the most literal sense)"""
    g = guarded_routines(texts, root)
    out = {}
    for a, b in itertools.combinations(sorted(g), 2):
        common = sorted(g[a] & g[b])
        if common:
            out[(a, b)] = common
    return out


def contract_pairs(text):
    """the SWP rows of the contracts' section 21: [(id, A, B, shared path)]"""
    return [(m.group(1), m.group(2), m.group(3), m.group(4).strip()) for m in re.finditer(r"^\| (SWP-\d+) \| `(M15_NO_\w+)` \| `(M15_NO_\w+)` \| (.*?) \|\s*$", text, re.M)]


def contract_summary(text):
    """{switch: group token} from the contracts' section 1 summary table (`| <GROUP> words | `M15_NO_X` | ...`)"""
    out = {}
    sec = re.search(r"^## 1\. Summary$(.*?)^## 2\.", text, re.M | re.S)
    text = sec.group(1) if sec else ""
    for m in re.finditer(r"^\| ([A-Z0-9-]+)[^|]*\| `(M15_NO_\w+)` \|", text, re.M):
        out.setdefault(m.group(2), []).append(m.group(1))
    return out


def load_map(path=MAP_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def pair_key(a, b):
    return tuple(sorted((a, b)))


def map_problems(smap, population, contracts_text, cpairs, id_doc_text=""):
    """every switch-map rule; [] = all hold.  Each message starts with the rule id the REDs look for."""
    p = []
    groups = smap.get("groups") or []
    if not population:
        p.append("SM-POP the switch population is empty (a grep of src/ and boards/ found no M15_NO_*): a refusal, not a pass")
    if not groups:
        p.append("SM-POP the switch map has no groups: a refusal, not a pass")
    by_sw = collections.defaultdict(list)
    for g in groups:
        sws = g.get("switches") if "switches" in g else [g.get("switch")]
        if len([s for s in sws if s]) != 1:
            p.append("SM-R2 group %s has %d switches %s: one switch per group" % (g.get("group"), len([s for s in sws if s]), sws))
        for s in sws:
            if s: by_sw[s].append(g.get("group"))
    for s, gs in sorted(by_sw.items()):
        if len(gs) > 1:
            p.append("SM-R2 switch %s belongs to %d groups %s: one group per switch" % (s, len(gs), gs))
    names = collections.Counter(g.get("group") for g in groups)
    for n, c in names.items():
        if c > 1: p.append("SM-R2 group %s is listed %d times" % (n, c))
    for s in population:
        if s not in by_sw:
            p.append("SM-R1 source switch %s belongs to no group in the switch map" % s)
    for s, gs in by_sw.items():
        st = next((g.get("status") for g in groups if g.get("switch") == s), "")
        if s not in population and st != "deferred":
            p.append("SM-STALE map switch %s (group %s) is in no source file" % (s, gs))
        if s in population and st == "deferred":
            p.append("SM-STALE map says %s (group %s) is deferred, but the source has it" % (s, gs))
    summ = contract_summary(contracts_text)
    if not summ:
        p.append("SM-DOC the contracts summary table gave no switch rows (cannot cross-check the map): a refusal")
    for s, toks in summ.items():
        g = by_sw.get(s)
        if not g:
            p.append("SM-DOC the contracts summary names %s (%s) but the map has no group for it" % (s, toks))
        elif any(t != g[0] for t in toks):
            p.append("SM-DOC the contracts summary puts %s under %s, the map under %s" % (s, toks, g[0]))
    for g in groups:
        if g.get("switch") in population and g.get("switch") not in summ:
            doc = g.get("contract_doc", "")
            if not doc or (g["switch"] not in id_doc_text if doc == ID_DOC else True):
                p.append("SM-DOC group %s (%s) is not in the contracts summary and its own contract document %r does not name its switch" % (g.get("group"), g.get("switch"), doc))
    # pairs
    pairs = smap.get("pairs") or []
    seen = {}
    for x in pairs:
        k = pair_key(x["a"], x["b"])
        if x["a"] == x["b"]:
            p.append("SM-PAIR %s pairs a switch with itself" % x.get("id"))
        if k in seen:
            p.append("SM-PAIR %s duplicates %s" % (x.get("id"), seen[k]))
        seen[k] = x.get("id")
        for s in k:
            if s not in population:
                p.append("SM-PAIR %s names %s, which is in no source file" % (x.get("id"), s))
        if len((x.get("why") or "").strip()) < 20:
            p.append("SM-PAIR %s carries no reason (why)" % x.get("id"))
    retired = {pair_key(r["a"], r["b"]): r for r in smap.get("retired_pairs") or []}
    for r in retired.values():
        if len((r.get("why") or "").strip()) < 20:
            p.append("SM-PAIR retired %s carries no reason" % r.get("id"))
    cps = contract_pairs(contracts_text)
    if not cps:
        p.append("SM-DOC the contracts section 21 gave no SWP rows: a refusal")
    for sid, a, b, why in cps:
        k = pair_key(a, b)
        if k not in seen and k not in retired:
            p.append("SM-PAIR contracts %s (%s, %s: %s) is neither in the map's pairs nor retired with a reason" % (sid, a, b, why))
    for k, where in sorted(cpairs.items()):
        if k not in seen and k not in retired:
            p.append("SM-PAIR source-derived pair %s + %s (both guard code in %s) is not in the map" % (k[0], k[1], ", ".join("%s %s" % w for w in where[:3])))
    return p


# ------------------------------------------------------------------------------------------------ identity records (read from the tree's own record table, never typed)
def identity_records(text):
    """docs/M15-UXP-PHASE-P-PLAN.md section 10.5: the board columns from the header row; -> {'L0': {board: sha}, 'single': {switch: (label, {board: sha})}}"""
    sec = text.split("### 10.5", 1)
    if len(sec) < 2:
        raise Refused("%s has no section 10.5 identity table" % ID_DOC)
    lines = [l for l in sec[1].splitlines() if l.startswith("|")]
    if len(lines) < 3:
        raise Refused("%s section 10.5: no table rows" % ID_DOC)
    head = [c.strip() for c in lines[0].strip("|").split("|")]
    boards = [h.split()[0] for h in head[1:]]
    out = {"L0": {}, "single": {}, "L0_count": None}
    # M15 FRZFIX (D79 correction 1): the revision the table was MEASURED at, from its own heading, so the recorded images can be rebuilt and compared stamp-neutrally
    rv = re.search(r"git archive` of `([0-9a-f]{7,40})`", sec[1].splitlines()[0] if sec[1].splitlines() else "")
    out["rev"] = rv.group(1) if rv else None
    for l in lines[2:]:
        cells = [c.strip() for c in l.strip("|").split("|")]
        shas = [re.search(r"`([0-9a-f]{64})`\s*=\s*(.*)$", c) for c in cells[1:]]
        if not all(shas):
            continue
        labels = {m.group(2).strip() for m in shas}
        row = {b: m.group(1) for b, m in zip(boards, shas)}
        if labels == {"L0"}:
            out["L0"] = row
            cm = re.fullmatch(r"all (\d+) `M15_NO_\*`", cells[0])
            out["L0_count"] = int(cm.group(1)) if cm else None
        sm = re.fullmatch(r"`-D(M15_NO_\w+)` alone", cells[0])
        if sm:
            out["single"][sm.group(1)] = (labels.pop(), row)
    if not out["L0"]:
        raise Refused("%s section 10.5: no row whose every column says `= L0`" % ID_DOC)
    return out


# ------------------------------------------------------------------------------------------------ builds in a git-archive export
def export(rev, work, root=ROOT):
    """git archive <rev> -> work/<short>/ ; returns the export root.  Outside any repository, as the ledger's identity measurements were."""
    sha = relcheck.head7(root, rev)      # D248
    if not sha:
        raise Refused("git rev-parse %s failed in %s" % (rev, root))
    dst = Path(work) / ("x" + sha)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    tar = subprocess.run(["git", "archive", "--format=tar", rev], cwd=str(root), capture_output=True)
    if tar.returncode:
        raise Refused("git archive %s failed: %s" % (rev, tar.stderr[-300:]))
    with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as tf:
        tf.extractall(dst, filter="data")
    return dst, sha


def _env(defs, plain, bug=None, refver=None):
    e = dict(os.environ)
    for k in ("ATLAS_NASM_DEFS", "MKBUILD_BUG", "ATLAS_STAMP_PLAIN", "MKBUILD_TESTMODE", "ATLAS_HELP_FILE", "ATLAS_IDENTITY_REFVER"):
        e.pop(k, None)
    e["ATLAS_BUILD_DATE"] = DATE
    if plain: e["ATLAS_STAMP_PLAIN"] = "1"
    if plain and refver: e["ATLAS_IDENTITY_REFVER"] = refver      # D231 item 1: an identity candidate built at its reference's VERSION width (tools/build.py honours it beside ATLAS_STAMP_PLAIN)
    if defs: e["ATLAS_NASM_DEFS"] = " ".join(defs)
    if bug: e["MKBUILD_BUG"] = bug
    return e


def version_field(root):
    """the VERSION field (padding included) in <root>/tools/build.py, or None"""
    m = re.search(r'^VERSION = "([^"]*)"', (Path(root) / "tools" / "build.py").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else None


def build_one(xroot, board, defs, plain=False, bug=None, mutate=False, population=None, by_manifest=False, refver=None):
    """one configuration: a build, its verify-build, a -DSYMMAP rebuild.  -> dict(ok, why, img, syms, verify, banner, names)"""
    def located(ds):     # M15 FRZFIX: by_manifest (reference builds of an OLDER revision only): the file name that revision's own build.py wrote, read from its manifest, not re-derived
        if not by_manifest:
            return d / relcheck.output_name(cfg["output"], tuple(ds), population)
        hits = [mm for mm in (json.loads(q.read_text()) for q in d.glob("*.manifest.json")) if [x for x in (mm.get("defs") or []) if x != "-DSYMMAP"] == [x for x in ds if x != "-DSYMMAP"]]
        fs = [f["name"] for mm in hits for f in mm["files"] if f.get("role") in ("combined", "image")] or [f["name"] for mm in hits for f in mm["files"]][:1]
        return d / (fs[0] if len(hits) == 1 and fs else "(%d manifests for %s)" % (len(hits), " ".join(ds)))
    cfg = json.loads((xroot / "boards" / board / "board.json").read_text())
    d = xroot / "build" / cfg["name"]
    r = subprocess.run([sys.executable, str(xroot / "tools" / "build.py"), "boards/" + board], cwd=str(xroot), capture_output=True, text=True, env=_env(defs, plain, bug, refver))
    res = dict(ok=False, defs=list(defs), plain=plain)
    if r.returncode:
        res["why"] = "build failed: " + (r.stdout + r.stderr).strip()[-300:]
        return res
    out = located(defs)
    man = d / (Path(out.name).stem + ".manifest.json")
    if not out.is_file() or not man.is_file():
        res["why"] = "build reported success but %s or its manifest is missing" % out.name
        return res
    img = out.read_bytes()
    if mutate:                                   # SWM_RED verifyfail: one byte of the finished image changed, as a corrupted artefact would be
        b = bytearray(img); b[0x100] ^= 0x01; out.write_bytes(bytes(b)); img = bytes(b)
    vr = subprocess.run([sys.executable, str(xroot / "tools" / "verify-build.py"), str(man), "--root", str(xroot)], cwd=str(xroot), capture_output=True, text=True, env=_env([], False))
    vtxt = " / ".join(l for l in (vr.stdout + vr.stderr).strip().splitlines() if not l.startswith("root:"))
    if plain:          # verify-build refuses a plain image by design (tests-only knob); the structural sums are recomputed here instead, by the verifier's own functions
        vb = _load_verify(xroot)
        vp = (vb.pb686_problems(img) if cfg.get("balance") == "lanes" else vb.sum_problems(img))
        res["verify"] = "structure %s; verify-build exit %d, refused for ATLAS_STAMP_PLAIN as designed: %s" % ("ok" if not vp else vp, vr.returncode, "ATLAS_STAMP_PLAIN" in vtxt)
        vok = not vp and vr.returncode == 1 and "ATLAS_STAMP_PLAIN" in vtxt and "Traceback" not in vtxt
    else:
        res["verify"] = "verify-build exit %d: %s" % (vr.returncode, vtxt[-400:])
        vok = vr.returncode == 0
    m = json.loads(man.read_text())
    st = relcheck.stamp_of(img)
    res["banner"] = st["text"]
    res["names"] = [f["name"] for f in m["files"]]
    toks = relcheck.stamp_tokens(defs)
    tag = relcheck.fallback_tag(defs, population)
    stamp_bad = []
    if not plain:
        miss = [t for t in toks if t not in st["tokens"]]
        if miss: stamp_bad.append("SM-R4 banner %r omits %s" % (st["text"], miss))
        if tag and not all(("-FALLBACK-" + tag) in n for n in res["names"]): stamp_bad.append("SM-R4 file names %s lack the fallback tag %s" % (res["names"], tag))
    # the -DSYMMAP rebuild: its map describes the bytes only if the image is identical
    r2 = subprocess.run([sys.executable, str(xroot / "tools" / "build.py"), "boards/" + board], cwd=str(xroot), capture_output=True, text=True, env=_env(list(defs) + ["-DSYMMAP"], plain, bug, refver))
    if r2.returncode:
        res["why"] = "the -DSYMMAP rebuild failed: " + (r2.stdout + r2.stderr).strip()[-300:]
        return res
    img2 = located(list(defs) + ["-DSYMMAP"]).read_bytes()
    syms = im.read_map(d / "symbols.map")
    res.update(img=img, sha=hashlib.sha256(img).hexdigest(), syms=syms)
    if (plain or not defs) and img2 == img:      # M15 FRZFIX (plain identity builds and FULL): the stamp map of THIS build (its listing describes img2 == img), read before the next build in the export overwrites it
        try:
            res["smap"] = stampmap.of_build(img, xroot, board)
        except stampmap.Refused as e:
            res["smap_err"] = str(e)
    why = []
    if img2 != img and not mutate:
        why.append("the -DSYMMAP image differs from the plain build: the map does not describe the bytes")
    if not vok:
        why.append("verify: " + res["verify"])
    why += stamp_bad
    res["ok"] = not why
    res["why"] = "; ".join(why)
    return res


# ------------------------------------------------------------------------------------------------ M15 FRZFIX: stamp-neutral identity (D79 correction 1)
# The record table holds raw sha256 values measured at its own revision (section 10.5 heading).  A later stamp (VERSION M14 -> M15) changes the version digit and the bytes
# that balance it, so a raw sha can never match again although no functional byte moved.  The recorded image is therefore REBUILT from the record's revision with the
# row's configuration and anchored (its raw sha must equal the recorded sha: the rebuilt image IS the recorded one), and the candidate is compared with it on every byte
# outside the two builds' stamp maps (tests/stampmap.py: derived from each build's own listing and version.inc, never typed), with a control that the compare is not blind.
def reference(ids, row, board, want, work, cache, cand_map):
    """the recorded image of `row` ('L0' or a switch name) for `board`, rebuilt at the record's revision; -> build_one result with smap.  Refused if it cannot be anchored."""
    if not ids.get("rev"):
        raise Refused("the record table's heading names no measured revision (`git archive` of `<rev>`)")
    if "root" not in cache:
        cache["root"], _ = export(ids["rev"], Path(work) / "ref")
        cache["pop"] = relcheck.switch_population(cache["root"])
    xr, pop = cache["root"], cache["pop"]
    if row == "L0":       # the post-L0 switches of the RECORD tree (its own switch map, as configurations() derives them for the candidate)
        mp = xr / "tools" / "matrix" / "switchmap.json"      # the record tree's map if it has one, else the candidate's (which groups were already in L0 is history: it does not change)
        pre = {g["switch"] for g in (load_map(mp) if mp.is_file() else cand_map)["groups"] if g.get("baseline") == "in L0"}
        post = [s for s in pop if s not in pre]
        if ids.get("L0_count") != len(post):
            raise Refused("the L0 row says all %s M15_NO_*, the record revision %s has %d post-L0 switches" % (ids.get("L0_count"), ids["rev"], len(post)))
        defs = ["-D" + s for s in post]
    else:
        defs = ["-D" + row]
    r = build_one(xr, board, defs, plain=True, population=pop, by_manifest=True)
    if not r.get("img"):
        raise Refused("the reference build at %s failed: %s" % (ids["rev"], r.get("why")))
    if r["sha"] != want:
        raise Refused("the reference rebuilt at %s is %s..., the record says %s...: it is not the recorded image" % (ids["rev"], r["sha"][:8], want[:8]))
    if "smap" not in r:
        raise Refused("no stamp map for the reference build: %s" % r.get("smap_err", "the -DSYMMAP rebuild differs"))
    return r


def neutral_ident(ref, res):
    """-> (ok, why): the candidate equals the anchored reference outside both stamp maps, and the compare is not blind (one functional byte, every byte bordering a stamp range)"""
    if "smap" not in res:
        return False, "no stamp map for the candidate build: %s" % res.get("smap_err", "the -DSYMMAP rebuild differs")
    a, b, ma, mb = ref["img"], res["img"], ref["smap"], res["smap"]
    d0 = set(stampmap.sdiff(a, b, ma, mb))
    raw = ma["positions"] | mb["positions"]
    def seen(p):
        h = bytearray(b); h[p] ^= 0x01
        return set(stampmap.sdiff(a, bytes(h), ma, mb)) ^ d0 == {p}
    func = [i for i in range(len(b)) if b[i] != 0xFF and i not in raw]
    border = sorted({q for p in raw for q in (p - 1, p + 1) if 0 <= q < len(b) and q not in raw})
    if not func or not border:
        return False, "control has nothing to drive: no functional or bordering byte (an empty population is a refusal, counted as FAIL here)"
    p1 = func[len(func) // 2]
    blind = [q for q in [p1] + border if not seen(q)]
    rawd = [i for i in range(min(len(a), len(b))) if a[i] != b[i]] if len(a) == len(b) else ["length"]
    why = ("%d bytes differ outside the stamp maps%s; raw differing offsets %s; control (a one-byte change at functional byte %05X and at each of the %d bytes bordering a stamp range is seen): %s"
           % (len(d0), (" (first %s)" % ["%05X" % i for i in sorted(d0)[:6]]) if d0 else "", ["%05X%s" % (i, "" if i in raw else "!") for i in rawd[:8]] if rawd != ["length"] else rawd,
              p1, len(border), "blind at %s" % ["%05X" % q for q in blind] if blind else "ok"))
    return (not d0 and not blind), why


_VB = {}


def _load_verify(xroot):
    if xroot not in _VB:
        sp = importlib.util.spec_from_file_location("verify_build_%d" % len(_VB), str(xroot / "tools" / "verify-build.py"))
        m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
        _VB[xroot] = m
    return _VB[xroot]


def renamed(r):
    """S8 (same predicate as tests/test_m15_imgmatrix.py): aligned rows whose handler NAME differs between FULL and the judged image"""
    return [x for x in r.get("vec_handlers_differ_at", []) + r.get("entry_targets_differ_at", []) if x.get("handler_full") != x.get("handler")]


def unexplained(r, under):
    """S9: a vector in one image only that no switch of this build removes in the source, or that is explained by a switch NOT in this build"""
    return [x for x in r.get("vec_one_sided_at", []) if not x.get("explained_by") or x["explained_by"] not in under]


def judge(full, res, addrs, xroot):
    """imgmatrix S7/S8/S9 for one built configuration against FULL (each judged with its own map; source guards read from the export)"""
    old = im.ROOT
    im.ROOT = xroot
    try:
        ff = im.facts_for_image(full["img"], full["syms"], addrs)
        r = im.moved(ff, full["img"], res["img"], res["syms"], addrs, full["syms"], defs=res["defs"])
    except Exception as e:
        return ["S7-S9 could not judge: %s: %s" % (type(e).__name__, str(e)[:200])], {}
    finally:
        im.ROOT = old
    under = {d[2:] for d in res["defs"] if d.startswith("-DM15_NO_")}
    bad = []
    if r["fixed_entries_moved"]:
        bad.append("S7 fixed entries moved: %s" % [x["addr"] for x in r["fixed_entries_moved_at"]])
    if renamed(r):
        bad.append("S8 renamed: %s" % [(x.get("vec") or x.get("addr"), x.get("handler_full"), x.get("handler")) for x in renamed(r)])
    if unexplained(r, under):
        bad.append("S9 one-sided, unexplained: %s" % [(x["vec"], x["side"], x.get("explained_by")) for x in unexplained(r, under)])
    return bad, r


def configurations(population, smap, only=None):
    """[(kind, label, defs, plain)] in a fixed order.  kind: full | single | pair | alloff | allsw | ident"""
    pre = {g["switch"] for g in smap["groups"] if g.get("baseline") == "in L0"}
    post = [s for s in population if s not in pre]
    cfgs = [("full", "FULL (all on)", [], False)]
    cfgs += [("single", s, ["-D" + s], False) for s in population]
    cfgs += [("pair", "%s %s+%s" % (x["id"], x["a"], x["b"]), ["-D" + x["a"], "-D" + x["b"]], False) for x in smap["pairs"]]
    cfgs += [("alloff", "all %d post-L0 switches off (plain)" % len(post), ["-D" + s for s in post], True)]
    cfgs += [("allsw", "all %d switches off (plain)" % len(population), ["-D" + s for s in population], True)]
    last = smap.get("last_group_switch")
    if last:
        # M15 FMT1: groups that joined the chain AFTER the record table's tip (map flag `after_ident_record`) did not exist in that tip, so they are off too
        later = [g["switch"] for g in smap["groups"] if g.get("after_ident_record") and g["switch"] in population and g["switch"] != last]
        cfgs += [("ident", "%s alone (plain)" % last if not later else "%s (+ %s, after the record) (plain)" % (last, " ".join(later)), ["-D" + last] + ["-D" + s for s in later], True)]
    if only:
        cfgs = [c for c in cfgs if c[0] in only or c[0] == "full"]
    return cfgs


def red_hook(kind, label, defs):
    """SWM_RED: test-only failure injection, so the gate is shown to FAIL and to name the configuration"""
    spec = os.environ.get("SWM_RED", "")
    if not spec:
        return None, False
    what, _, target = spec.partition(":")
    sws = sorted("M15_NO_" + t for t in target.split("+") if t)
    mine = sorted(d[2:] for d in defs)
    if kind not in ("single", "pair") or mine != sws:
        return None, False
    if what == "buildfail": return "inject_checksum", False
    if what == "verifyfail": return None, True
    if what == "fbtokens": return "fbtokens", False
    return None, False


def run(rev="HEAD", work=None, boards=None, only=None, configs=None, log=print, keep=False):
    """the gate.  -> dict(results=[...], counts={PASS, FAIL, COULD-NOT-RUN})"""
    work = Path(work or tempfile.mkdtemp(prefix="swm-"))
    xroot, sha = export(rev, work)
    population = relcheck.switch_population(xroot)
    try:                          # M17 (D122 item 3): the M16 configuration of the candidate export, for its identity compares only
        m16cfg, m16err = list(m17cfg.m16_config_defs(xroot)), None
    except m17cfg.Refused as e:
        m16cfg, m16err = [], "the M16 configuration of the candidate is refused: %s" % e
    texts = source_texts(xroot)
    smap = load_map(xroot / "tools" / "matrix" / "switchmap.json") if (xroot / "tools" / "matrix" / "switchmap.json").is_file() else load_map()
    results = []

    def rec(board, kind, label, verdict, why=""):
        results.append(dict(board=board, kind=kind, config=label, verdict=verdict, why=why))
        log("%-13s %-10s %-7s %s%s" % (verdict, board, kind, label, (" | " + why) if why else ""))

    ctext = (xroot / CONTRACTS).read_text(encoding="utf-8")
    idtext = (xroot / ID_DOC).read_text(encoding="utf-8") if (xroot / ID_DOC).is_file() else ""
    mp = map_problems(smap, population, ctext, code_pairs(texts), idtext)
    rec("-", "map", "switch map: %d switches, %d groups, %d pairs" % (len(population), len(smap["groups"]), len(smap["pairs"])), "FAIL" if mp else "PASS", "; ".join(mp))
    lint = subprocess.run([sys.executable, str(xroot / "tools" / "lint_bda.py")], cwd=str(xroot), capture_output=True, text=True)
    rec("-", "lint", "tools/lint_bda.py (all branches of every %if)", "PASS" if lint.returncode == 0 else "FAIL", lint.stdout.strip().splitlines()[-1] if lint.stdout.strip() else lint.stderr[-200:])
    pv = subprocess.run([sys.executable, str(xroot / "tests" / "test_m15_priv.py")], cwd=str(xroot), capture_output=True, text=True)
    rec("-", "lint", "PRIV-MAP ledger (tests/test_m15_priv.py)", "PASS" if pv.returncode == 0 else "FAIL", pv.stdout.strip().splitlines()[-1] if pv.stdout.strip() else pv.stderr[-200:])
    try:
        ids = identity_records(idtext)
    except Refused as e:
        ids = None
        rec("-", "ident", "identity record table", "COULD-NOT-RUN", str(e))
    contract = json.loads((xroot / "docs" / "matrix" / "contract.json").read_text(encoding="utf-8"))
    addrs = [e["addr"] for e in contract["entry_points"]]
    boards = boards or sorted(p.name for p in (xroot / "boards").iterdir() if (p / "board.json").is_file())
    refcache = {}                 # M15 FRZFIX: per board, the export of the record's revision (reference images rebuilt there)
    for bd in boards:
        full = None
        for kind, label, defs, plain in configurations(population, smap, only):
            if configs and kind in ("single", "pair") and not any(c == label or label.startswith(c + " ") for c in configs):
                continue
            bug, mutate = red_hook(kind, label, defs)
            res = build_one(xroot, bd, defs, plain, bug, mutate, population)
            if kind == "full":
                full = res if res["ok"] else None
            if not res["ok"]:
                rec(bd, kind, label, "FAIL", res["why"]); continue
            if full is None:
                rec(bd, kind, label, "COULD-NOT-RUN", "no FULL image to judge against"); continue
            bad, r = judge(full, res, addrs, xroot) if kind != "full" else ([], {})
            extra = []
            m16tag = " in the M16 configuration (+%d M17_NO_*)" % len(m16cfg) if m16cfg else ""
            def ident_cand(rroot):      # the candidate of an identity compare: this build, or the same row rebuilt with every M17_NO_* defined (M17, D122 item 3)
                rv, cv = version_field(rroot), version_field(xroot)
                if rv and cv and len(rv) != len(cv):      # D231 item 1: a reference with a narrower VERSION field (the 5-character field, D228 item 5): built at its width
                    return build_one(xroot, bd, list(defs) + m16cfg, plain, None, False, population, refver=rv)
                return build_one(xroot, bd, list(defs) + m16cfg, plain, None, False, population) if m16cfg else res
            if kind == "alloff" and ids:
                want = ids["L0"].get(bd)
                if want is None:
                    rec(bd, "ident", "all post-L0 off == L0", "COULD-NOT-RUN", "the record table has no column for %s" % bd)
                else:
                    lab = "all %d post-L0 switches off%s == L0 %s... (stamp-neutral, reference rebuilt at %s)" % (len(defs), m16tag, want[:8], ids.get("rev"))
                    try:
                        if m16err: raise Refused(m16err)
                        ref = reference(ids, "L0", bd, want, work, refcache.setdefault(bd, {}), smap)
                    except Refused as e:
                        rec(bd, "ident", lab, "COULD-NOT-RUN", str(e))
                    else:
                        cand = ident_cand(refcache[bd]["root"])
                        ok, why = neutral_ident(ref, cand) if cand.get("ok") else (False, "the M16-configuration build failed: %s" % cand.get("why"))
                        fctl = bool(full.get("smap")) and bool(stampmap.sdiff(ref["img"], full["img"], ref["smap"], full["smap"]))      # FULL differs from L0 OUTSIDE the stamp maps (a raw sha differs after any stamp: blind)
                        rec(bd, "ident", lab, "PASS" if ok and fctl else "FAIL", "got %s...; %s; FULL != L0: %s" % ((cand.get("sha") or "?")[:8], why, fctl))
            if kind == "ident" and ids and defs:
                sw = defs[0][2:]
                rowl = ids["single"].get(sw)
                if rowl is None:
                    rec(bd, "ident", "%s alone == previous tip" % sw, "COULD-NOT-RUN", "the record table has no `-D%s` alone row" % sw)
                else:
                    want = rowl[1].get(bd)
                    lab = "%s alone%s == %s %s... (stamp-neutral, reference rebuilt at %s)" % (sw, m16tag, rowl[0], (want or "?")[:8], ids.get("rev"))
                    if not want:
                        rec(bd, "ident", lab, "COULD-NOT-RUN", "the record table has no %s column in the `-D%s` alone row" % (bd, sw))
                    else:
                        try:
                            if m16err: raise Refused(m16err)
                            ref = reference(ids, sw, bd, want, work, refcache.setdefault(bd, {}), smap)
                        except Refused as e:
                            rec(bd, "ident", lab, "COULD-NOT-RUN", str(e))
                        else:
                            cand = ident_cand(refcache[bd]["root"])
                            ok, why = neutral_ident(ref, cand) if cand.get("ok") else (False, "the M16-configuration build failed: %s" % cand.get("why"))
                            rec(bd, "ident", lab, "PASS" if ok else "FAIL", "got %s...; %s" % ((cand.get("sha") or "?")[:8], why))
            if kind == "allsw" and ids:
                extra.append("informational: %s L0" % ("==" if res["sha"] == ids["L0"].get(bd) else "!="))
            rec(bd, kind, label, "FAIL" if bad else "PASS", "; ".join(bad + extra + ([] if bad else ["%d B differ, %d targets/%d vec handlers differ, %d one-sided" % (
                im.diff_footprint(full["img"], res["img"])["differing_bytes"], r.get("entry_targets_differ", 0), r.get("vec_handlers_differ", 0), r.get("vec_one_sided", 0))] if r else [])))
    c = collections.Counter(x["verdict"] for x in results)
    if not keep:
        shutil.rmtree(xroot, ignore_errors=True)
    return dict(xroot=str(xroot), rev=rev, commit=sha, population=population, results=results, counts=dict(c))


def summarize(rep, boards=None, only=None, configs=None):
    """UX-T-16: -> (verdict, final line, exit code).  The verdict word comes before the counts.  GREEN needs a FULL selection, no FAIL, no COULD-NOT-RUN and at least one PASS;
    a PARTIAL selection (--board, --only or --config) is INCOMPLETE even when nothing failed.  FAIL outranks both."""
    c = rep["counts"]
    fail, cnr_, ok = c.get("FAIL", 0), c.get("COULD-NOT-RUN", 0), c.get("PASS", 0)
    sel = " ".join(x for x in (("--only " + " ".join(only)) if only else "", ("--board " + " ".join(boards)) if boards else "", ("--config " + " ".join(configs)) if configs else "") if x)
    why = []
    if fail: verdict, rc, why = "RED", 1, ["%d FAIL" % fail]
    else:
        if cnr_: why.append("%d COULD-NOT-RUN" % cnr_)
        if sel: why.append("PARTIAL: %s, cannot be GREEN" % sel)
        if not ok: why.append("no configuration PASSed")
        verdict, rc = ("INCOMPLETE", 2) if why else ("GREEN", 0)
        if not why: why = ["FULL"]
    return verdict, "SWITCH-MATRIX %s %s (%s): PASS %d, FAIL %d, COULD-NOT-RUN %d" % (rep["commit"], verdict, "; ".join(why), ok, fail, cnr_), rc


def recap(results):
    """UX-T-17: the non-PASS rows again, so a single FAIL is not lost among a hundred lines"""
    bad = [x for x in results if x["verdict"] != "PASS"]
    if not bad: return ["Not PASS: none"]
    return ["Not PASS:"] + ["  %-13s %-10s %-7s %s%s" % (x["verdict"], x["board"], x["kind"], x["config"], (" | " + x["why"]) if x["why"] else "") for x in bad]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 epilog="Exit: 0 every configuration PASS and the run was FULL; 1 at least one FAIL; 2 no FAIL but a COULD-NOT-RUN or a PARTIAL selection (--board, --only or --config). "
                                        "The last line starts SWITCH-MATRIX <commit> GREEN, RED or INCOMPLETE.")
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--work")
    ap.add_argument("--board", action="append")
    ap.add_argument("--only", action="append", choices=["single", "pair", "alloff", "allsw", "ident"])
    ap.add_argument("--json")
    ap.add_argument("--config", action="append", help="only this configuration (its label, e.g. SWP-11 or M15_NO_KBR); FULL is always built")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--keep", action="store_true", help="keep the git-archive export of --rev and print its path (default: delete it)")
    a = ap.parse_args(argv)
    if a.list:
        pop = relcheck.switch_population(ROOT)
        smap = load_map()
        print("switches (%d, relcheck.switch_population: grep of src/ and boards/): %s" % (len(pop), " ".join(pop)))
        for g in smap["groups"]:
            print("  group %-8s %-16s %s" % (g["group"], g["switch"], g.get("baseline", "")))
        cp = code_pairs(root=ROOT)
        print("pairs (%d):" % len(smap["pairs"]))
        for x in smap["pairs"]:
            k = pair_key(x["a"], x["b"])
            print("  %s %s + %s [%s]%s: %s" % (x["id"], x["a"], x["b"], x.get("source", ""), " (code: %s)" % ", ".join("%s %s" % w for w in cp[k][:2]) if k in cp else "", x["why"]))
        print("source-derived pairs (%d): %s" % (len(cp), ", ".join("%s+%s" % k for k in sorted(cp))))
        mp = map_problems(smap, pop, (ROOT / CONTRACTS).read_text(encoding="utf-8"), cp, (ROOT / ID_DOC).read_text(encoding="utf-8"))
        print("map problems: %s" % (mp or "none"))
        return 1 if mp else 0
    rep = run(a.rev, a.work, a.board, a.only, a.config, keep=a.keep)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
    print(chr(10).join(recap(rep["results"])))
    if a.keep: print("export kept: %s" % rep["xroot"])
    verdict, line, rc = summarize(rep, a.board, a.only, a.config)
    print(line)
    return rc


if __name__ == "__main__":
    sys.exit(main())
