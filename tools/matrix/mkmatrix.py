#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M12-MATRIX (D48): generate and validate the PC/AT firmware contract matrix.

    python tools/matrix/mkmatrix.py                  validate, then write docs/PC-AT-CONTRACT-MATRIX.md   (exit 1 on any validation error, nothing written)
    python tools/matrix/mkmatrix.py --check          validate only
    python tools/matrix/mkmatrix.py --dispatch       print the function constants DERIVED from each dispatch routine (use it to update the data file)
    python tools/matrix/mkmatrix.py --data F --out F2

Input: docs/matrix/contract.json (the maintained claims).  Output: docs/PC-AT-CONTRACT-MATRIX.md (generated; do not edit).
What is derived from the tree rather than typed: the function numbers each INT handler dispatches on (cmp ah/al constants), the fixed
F000 entry points (tools of entries.asm), the vectors POST installs, BDA/CMOS ownership counts (tools/f3/ibm_maps.py), every U/E
evidence status (results/**/report.json, results/e1/ladder.json) with a flag saying whether the run's src/ and boards/ tree equals the
checked-out one, and whether a run is a full one.

What is VALIDATED (any failure = exit 1, see tests/test_m12_matrix.py for the RED partner of each):
  - a cited source symbol (file:symbol) exists in the named file (label, equ, %macro, %define, or local label under its parent);
  - a cited test file exists and contains the cited test id as the start of a quoted string (check('ID ...')); a file with no id must exist;
  - smoke rows (smoke:ROW) exist in `tools/smoke.py --list`; E1 stages (e1:STAGE) exist in results/e1/ladder.json; every cited result/doc
    path exists, and an `anchor` text is found in it (an iron claim whose log does not say it is rejected);
  - statuses are from the closed set; implemented/partial rows have a source; a row with no test says why (u_none), no E says why (e_none);
  - the function list claimed for each dispatch equals the constants derived from the source (nothing claimed that is not dispatched,
    nothing dispatched that is not claimed);
  - the fixed entry points claimed present are exactly those entries.asm emits; claimed-absent ones are not;
  - the vectors claimed installed equal the vec_table of svc.asm (+ declared extras, each pattern-checked);
  - every area the D48 dispatch lists has at least one row; row ids are unique; every gap id a row cites has a heading in docs/M12-matrix-gaps.md.
"""
import argparse, json, re, subprocess, sys, glob, os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
STATUSES = ("implemented", "partial", "not implemented", "UNKNOWN")
REQUIRED = ("required", "optional", "conditional", "n/a")
_git_cache = {}


def git(*a, root=None):
    r = subprocess.run(["git", *a], cwd=str(root or ROOT), capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


# ---------------------------------------------------------------------------------------------------------------- source scanning
def read(root, rel):
    p = Path(root) / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None


def strip_comment(line):
    """Drop a ';' comment unless the ';' is inside a quoted string (NASM)."""
    q = None
    for i, c in enumerate(line):
        if q:
            if c == q:
                q = None
        elif c in "'\"":
            q = c
        elif c == ";":
            return line[:i]
    return line


def symbol_exists(text, sym):
    """NASM label (global or .local), equ, %macro, %define; or a python def/class/assignment.  A dotted name 'parent.local' needs the parent first."""
    if "." in sym and not sym.startswith("."):
        parent, local = sym.split(".", 1)
        m = re.search(r"^\s*%s\s*:" % re.escape(parent), text, re.M)
        if not m:
            return False
        return re.search(r"^\s*\.%s\s*:" % re.escape(local), text[m.end():], re.M) is not None
    e = re.escape(sym)
    pats = [r"^\s*%s\s*:" % e, r"^\s*%s\s+equ\b" % e, r"^\s*%%macro\s+%s\b" % e, r"^\s*%%define\s+%s\b" % e,
            r"^\s*(def|class)\s+%s\b" % e, r"^%s\s*=" % e,
            r"^\s*TABLE\s+0x[0-9A-Fa-f]+\s*,\s*%s\b" % e, r"^\s*ENTRY\s+0x[0-9A-Fa-f]+\s*,\s*\w+\s*,\s*%s\b" % e,      # M15 L0: labels the TABLE / ENTRY macros of src/core/entries.asm define
            r"^\s*IRET_AT\s+0x[0-9A-Fa-f]+\s*,\s*%s\b" % e]      # M18 (D176): and the label an IRET_AT line defines (M17 B2-05: dummy_int at F000:FF53)
    return any(re.search(p, text, re.M) for p in pats)


def test_id_exists(text, tid):
    return re.search(r"""["'](?:RED\s+)?%s(?=[\s:"'|)])""" % re.escape(tid), text) is not None


def derive_dispatch(spec, root=ROOT):
    """Constants compared with the dispatch register inside spec['start'] .. spec['end'] (line starts, comments stripped).  Returns (set of ints, notes)."""
    text = read(root, spec["file"])
    if text is None:
        raise ValueError("dispatch file missing: " + spec["file"])
    lines = [strip_comment(l).strip() for l in text.splitlines()]
    s = next((i for i, l in enumerate(lines) if l.startswith(spec["start"])), None)
    if s is None:
        raise ValueError("dispatch start %r not found in %s" % (spec["start"], spec["file"]))
    e = next((i for i in range(s + 1, len(lines)) if lines[i].startswith(spec["end"])), None)
    if e is None:
        raise ValueError("dispatch end %r not found after start in %s" % (spec["end"], spec["file"]))
    body = lines[s:e + 1]
    out, notes = set(), []
    if spec.get("kind") == "table":                       # a dw table indexed by the function number
        tl = next((i for i, l in enumerate(lines) if l.startswith(spec["table"])), None)
        if tl is None:
            raise ValueError("table %r not found" % spec["table"])
        toks, k = [], tl
        while k < len(lines) and (k == tl or lines[k].startswith("dw")):
            toks += [t.strip() for t in lines[k].split("dw", 1)[1].split(",")] if "dw" in lines[k] else []
            k += 1
        nop = spec.get("noop_handler")
        for idx, t in enumerate(toks):
            if t != nop:
                out.add(idx)
        return out, ["table %s: %d entries, %d no-op (%s)" % (spec["table"], len(toks), sum(1 for t in toks if t == nop), nop)]
    regs = spec.get("regs", ["ah"])
    for l in body:
        m = re.match(r"cmp\s+(%s)\s*,\s*(0x[0-9A-Fa-f]+|\d+)\b" % "|".join(regs), l)
        if m:
            out.add(int(m.group(2), 0))
    imp = spec.get("implicit_marker")
    if imp:
        if any(l.startswith(imp) for l in body):
            out.add(0)
            notes.append("00h implicit via '%s'" % imp)
        else:
            raise ValueError("implicit marker %r not found in range" % imp)
    for ad in spec.get("add", []):
        out.add(parse_fn(ad))
        notes.append("%s declared by hand (%s)" % (ad, spec.get("add_why", "no literal compare in the source")))
    for ig in spec.get("ignore", []):
        out.discard(int(ig, 16))
    return out, notes


def hexs(v):
    return "%02Xh" % v


def parse_fn(fn):
    m = re.fullmatch(r"([0-9A-Fa-f]{2,4})h", fn)
    if not m:
        raise ValueError("bad function number %r" % fn)
    return int(m.group(1), 16)


def derive_entries(root=ROOT):
    """ENTRY 0xADDR, handler lines of src/core/entries.asm -> {addr: (handler, ifdef or None)}."""
    text = read(root, "src/core/entries.asm") or ""
    out, cond = {}, None
    for raw in text.splitlines():
        l = strip_comment(raw).strip()
        m = re.match(r"%ifdef\s+(\w+)", l)
        if m:
            cond = m.group(1)
            continue
        if l.startswith("%endif"):
            cond = None
            continue
        m = re.match(r"ENTRY\s+0x([0-9A-Fa-f]+)\s*,\s*(\w+)", l)
        if m:
            out[int(m.group(1), 16)] = (m.group(2), cond)
    return out


def derive_vectors(root=ROOT):
    """VEC 0xNN, handler lines of the vec_table in svc.asm."""
    text = read(root, "src/core/svc.asm") or ""
    out, cond, inside = {}, None, False
    for raw in text.splitlines():
        l = strip_comment(raw).strip()
        if l.startswith("vec_table:"):
            inside = True
            continue
        if not inside:
            continue
        if l.startswith("VEC_N"):
            break
        m = re.match(r"%ifn?def\s+(\w+)", l)
        if m:
            cond = ("not " if l.startswith("%ifndef") else "") + m.group(1)
            continue
        if l.startswith("%endif"):
            cond = None
            continue
        m = re.match(r"VEC\s+0x([0-9A-Fa-f]+)\s*,\s*(\w+)", l)
        if m:
            out[int(m.group(1), 16)] = (m.group(2), cond)
    return out


# ---------------------------------------------------------------------------------------------------------------- evidence
def src_state(commit, root=ROOT):
    """'same' if src/ and boards/ at `commit` equal the working HEAD tree, 'differs', or 'unknown' (commit not in this repository)."""
    if not commit:
        return "unknown"
    if commit in _git_cache:
        return _git_cache[commit]
    rc, _ = git("cat-file", "-e", commit + "^{commit}", root=root)
    if rc != 0:
        r = "unknown"
    else:
        rc2, _ = git("diff", "--quiet", commit, "HEAD", "--", "src", "boards", root=root)
        r = "same" if rc2 == 0 else "differs"
    _git_cache[commit] = r
    return r


def collect_runs(root=ROOT):
    """Every normal-mode smoke report under results/: list of dicts, oldest first.  RED-mode reports are not evidence for a PASS claim."""
    runs = []
    for p in sorted(glob.glob(str(Path(root) / "results" / "**" / "report.json"), recursive=True)):
        try:
            d = json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("mode") != "normal" or "-RED-" in p or "rows" not in d:
            continue
        runs.append({"path": Path(p).relative_to(root).as_posix(), "commit": d.get("commit", ""), "started": d.get("started", ""),
                     "verdict": d.get("verdict", "?"), "dirty": bool(d.get("dirty")), "counts": d.get("counts", {}),
                     "rows": {r["id"]: r["status"] for r in d["rows"] if r["status"] != "NOT-SELECTED"},      # a row the run did not select says nothing
                     "info": {r["id"]: ((("; ".join(r.get("flags") or []) + " | ") if r.get("flags") else "") + str(r.get("detail", ""))[:90]) for r in d["rows"]}})
    runs.sort(key=lambda r: r["started"])
    return runs


def row_evidence(rowid, runs, root=ROOT):
    """(current, history, lastpass): newest result at the same src tree as HEAD (or None), newest result at any tree, newest plain PASS at any tree."""
    cur = hist = lastpass = None
    for r in runs:
        if rowid in r["rows"]:
            ent = (r["rows"][rowid], r["commit"][:7], src_state(r["commit"], root), r["verdict"], r["path"], r["info"].get(rowid, ""))
            hist = ent
            if ent[2] == "same":
                cur = ent
            if ent[0] == "PASS" and "NEW-ROW" not in ent[5]:
                lastpass = ent
    return cur, hist, lastpass


def fmt_ev(rowid, runs, root=ROOT):
    cur, hist, lp = row_evidence(rowid, runs, root)
    show = cur or hist
    if not show:
        return "%s: no run recorded" % rowid
    plain = show[0] == "PASS" and "NEW-ROW" not in show[5]
    where = "src+boards = HEAD" if show[2] == "same" else ("src+boards differ from HEAD: history, not current" if show[2] == "differs" else "commit not in this repository: relation to HEAD UNKNOWN")
    s = "%s: %s%s%s @%s (%s; run verdict %s)" % (rowid, "**" if show[2] == "same" else "", show[0], "**" if show[2] == "same" else "", show[1], where, show[3])
    if not plain:
        s += " [%s]" % show[5]
        if lp:
            s += "; last plain PASS @%s (%s, run verdict %s)" % (lp[1], "src = HEAD" if lp[2] == "same" else "src differs", lp[3])
    return s


def smoke_rows(root=ROOT):
    r = subprocess.run([sys.executable, str(Path(root) / "tools" / "smoke.py"), "--list"], cwd=str(root), capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return {l.strip() for l in r.stdout.splitlines() if re.match(r"^s[01]/", l.strip())}


def e1_stages(root=ROOT):
    p = Path(root) / "results" / "e1" / "ladder.json"
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def gap_ids(root=ROOT):
    t = read(root, "docs/M12-matrix-gaps.md")
    if t is None:
        return None
    ids = set()
    for m in re.finditer(r"^#{2,4}\s+(.*)$", t, re.M):          # a heading may carry several ids: "### G17, G18, G19  ..."
        ids.update(re.findall(r"\bG\d+\b", m.group(1).split("  ")[0]))
    return ids


# ---------------------------------------------------------------------------------------------------------------- validation
def validate(data, root=ROOT, smoke=None, e1=None, gaps=None):
    """Returns a list of error strings (empty = valid).  Pure function of its arguments and the tree under root."""
    errs = []
    E = errs.append
    if smoke is None:
        smoke = smoke_rows(root)
    if e1 is None:
        e1 = e1_stages(root)
    if gaps is None:
        gaps = gap_ids(root)
    if smoke is None:
        E("COULD-NOT-RUN: `tools/smoke.py --list` failed, smoke row citations cannot be checked")
        smoke = set()
    if e1 is None:
        E("COULD-NOT-RUN: results/e1/ladder.json missing, e1: citations cannot be checked")
        e1 = {}
    if gaps is None:
        E("docs/M12-matrix-gaps.md missing: gap citations cannot be checked")
        gaps = set()
    rows = data.get("rows") or []
    if not rows:
        E("empty population: the data file has no rows (a refusal, not a pass)")
    seen = set()
    areas = set()

    def check_source(where, s):
        if ":" not in s:
            E("%s: source %r is not path:symbol" % (where, s))
            return
        if "::" in s:
            path, pat = s.split("::", 1)
            text = read(root, path)
            if text is None:
                E("%s: source file missing: %s" % (where, path))
            elif re.search(pat, text) is None:
                E("%s: pattern %r not found in %s" % (where, pat, path))
            return
        path, sym = s.split(":", 1)
        if not (path.startswith("src/") or path.startswith("boards/") or path.startswith("tools/")):
            E("%s: source %r must live under src/, boards/ or tools/" % (where, s))
        text = read(root, path)
        if text is None:
            E("%s: source file missing: %s" % (where, path))
        elif not symbol_exists(text, sym):
            E("%s: symbol %r not found in %s" % (where, sym, path))

    def check_test(where, s):
        path, _, tid = s.partition(":")
        if not path.startswith("tests/"):
            E("%s: test %r must live under tests/" % (where, s))
        text = read(root, path)
        if text is None:
            E("%s: test file missing: %s" % (where, path))
        elif tid and not test_id_exists(text, tid):
            E("%s: test id %r not found in %s" % (where, tid, path))

    def check_e(where, s):
        kind, _, val = s.partition(":")
        if kind == "smoke":
            if val not in smoke:
                E("%s: smoke row %r not in `tools/smoke.py --list`" % (where, val))
        elif kind == "e1":
            if val not in e1:
                E("%s: e1 stage %r not in results/e1/ladder.json" % (where, val))
        elif kind == "file":
            if not (Path(root) / val).exists():
                E("%s: evidence file missing: %s" % (where, val))
        else:
            E("%s: evidence %r must be smoke:ROW, e1:STAGE or file:PATH" % (where, s))

    def check_i(where, it):
        if not isinstance(it, dict) or not it.get("path") or not it.get("image") or not it.get("what"):
            E("%s: iron entry needs path, image and what" % where)
            return
        text = read(root, it["path"])
        if text is None:
            E("%s: iron evidence file missing: %s" % (where, it["path"]))
            return
        for a in it.get("anchors", []) or []:
            if a not in text:
                E("%s: iron anchor %r not found in %s" % (where, a, it["path"]))
        if not it.get("anchors"):
            E("%s: iron entry %s has no anchor text (a log must say it)" % (where, it["path"]))

    def check_common(where, r):
        if r.get("status") not in STATUSES:
            E("%s: status %r not in %s" % (where, r.get("status"), STATUSES))
        if r.get("required") not in REQUIRED:
            E("%s: required %r not in %s" % (where, r.get("required"), REQUIRED))
        st = r.get("status")
        if st in ("implemented", "partial") and not r.get("sources"):
            E("%s: status %s with no source citation" % (where, st))
        for s in r.get("sources", []) or []:
            check_source(where, s)
        for s in r.get("tests", []) or []:
            check_test(where, s)
        if not r.get("tests") and not r.get("u_none"):
            E("%s: no test cited and no u_none reason" % where)
        for s in r.get("e", []) or []:
            check_e(where, s)
        if not r.get("e") and not r.get("e_none"):
            E("%s: no E evidence cited and no e_none reason" % where)
        for it in r.get("i", []) or []:
            check_i(where, it)
        for g in r.get("gaps", []) or []:
            if g not in gaps:
                E("%s: gap %s has no heading in docs/M12-matrix-gaps.md" % (where, g))

    def check_fn(where, f):
        if f.get("status") not in STATUSES:
            E("%s: status %r invalid" % (where, f.get("status")))
        if f.get("status") in ("implemented", "partial") and not f.get("sources"):
            E("%s: status %s with no source citation" % (where, f.get("status")))
        for s in f.get("sources", []) or []:
            check_source(where, s)
        for s in f.get("tests", []) or []:
            check_test(where, s)
        for s in f.get("e", []) or []:
            check_e(where, s)
        if f.get("status") in ("implemented", "partial") and not f.get("tests") and not f.get("u_none"):
            E("%s: implemented/partial function with no test and no u_none reason" % where)

    for r in rows:
        rid = r.get("id", "?")
        if rid in seen:
            E("duplicate row id %s" % rid)
        seen.add(rid)
        areas.add(r.get("area"))
        for f in ("id", "area", "title", "required", "status"):
            if not r.get(f):
                E("%s: missing field %s" % (rid, f))
        check_common(rid, r)

    for a in data.get("areas_required", []):
        if a not in areas:
            E("area %r is required by the D48 list but has no row" % a)

    # ---- dispatch tables: claimed == derived
    for d in data.get("dispatch", []):
        did = d.get("id", "?")
        try:
            derived, _ = derive_dispatch(d, root)
        except ValueError as ex:
            E("%s: %s" % (did, ex))
            continue
        claimed_yes, claimed_no, refusal = set(), set(), set()
        for f in d.get("functions", []):
            where = "%s/%s" % (did, f.get("fn"))
            try:
                n = parse_fn(f["fn"])
            except Exception as ex:
                E("%s: %s" % (where, ex))
                continue
            check_fn(where, f)
            if f.get("status") in ("implemented", "partial"):
                claimed_yes.add(n)
            else:
                claimed_no.add(n)
                if f.get("refusal"):
                    refusal.add(n)
            if f.get("status") == "not implemented" and not f.get("note"):
                E("%s: a not-implemented function needs a note (what the caller gets)" % where)
        for n in sorted(claimed_yes - derived):
            E("%s: claims %s implemented/partial but the source does not dispatch it" % (did, hexs(n)))
        for n in sorted(derived - claimed_yes - claimed_no):
            E("%s: source dispatches %s but the data file does not mention it (matrix is stale)" % (did, hexs(n)))
        for n in sorted(claimed_no & derived - refusal):
            E("%s: claims %s not implemented but the source dispatches it (set refusal:true if it is an explicit error path)" % (did, hexs(n)))
        for n in sorted(refusal - derived):
            E("%s: %s marked refusal but the source does not dispatch it" % (did, hexs(n)))

    # ---- fixed entry points
    ent = derive_entries(root)
    claimed_present = set()
    for e in data.get("entry_points", []):
        try:
            a = int(e["addr"].split(":")[1], 16)
        except Exception:
            if e.get("status") == "UNKNOWN" and "not verified" in e["addr"]:
                continue                       # an address nobody has verified is not invented: the row records that the research check is open
            E("entry %r: bad addr" % e.get("addr"))
            continue
        if e.get("status") not in ("present", "absent", "UNKNOWN"):
            E("entry %s: status must be present/absent/UNKNOWN" % e["addr"])
        if e.get("status") == "present":
            if e.get("derive") == "entries.asm":
                claimed_present.add(a)
                if a not in ent:
                    E("entry %s: claimed present but entries.asm does not emit it" % e["addr"])
            for s in e.get("sources", []) or []:
                check_source("entry " + e["addr"], s)
            if not e.get("sources"):
                E("entry %s: present without a source" % e["addr"])
        elif a in ent:
            E("entry %s: claimed %s but entries.asm emits it" % (e["addr"], e.get("status")))
    for a in sorted(set(ent) - claimed_present):
        E("entries.asm emits %04X which the data file does not list as present (matrix is stale)" % a)

    # ---- vectors
    vt = derive_vectors(root)
    claimed_vec = set()
    for v in data.get("ivt", []):
        try:
            n = parse_fn(v["vec"])
        except Exception as ex:
            E("ivt %r: %s" % (v.get("vec"), ex))
            continue
        if v.get("how") == "vec_table":
            claimed_vec.add(n)
            if n not in vt:
                E("ivt %s: claimed in vec_table but svc.asm does not install it" % v["vec"])
        elif v.get("how") == "explicit":
            t = read(root, v.get("file", ""))
            if t is None or not re.search(v.get("pattern", "\0"), t):
                E("ivt %s: explicit store pattern %r not found in %s" % (v["vec"], v.get("pattern"), v.get("file")))
        elif v.get("how") not in ("default", "none"):
            E("ivt %s: how must be vec_table, explicit, default or none" % v["vec"])
        if v.get("how") in ("default", "none") and n in vt:
            E("ivt %s: claimed %s but vec_table installs it" % (v["vec"], v.get("how")))
    for n in sorted(set(vt) - claimed_vec):
        E("svc.asm vec_table installs %s which the data file does not list (matrix is stale)" % hexs(n))

    # ---- data-file hygiene on known fixed fields
    for t in data.get("planned_docs", []):
        if not t.get("path") or not t.get("branch"):
            E("planned doc needs path and branch")
    return errs


# ---------------------------------------------------------------------------------------------------------------- rendering
def esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


CODE = r"(?:(?:D[1-9][0-9]{1,2}|AR-[0-9]+|IS-[0-9]+|UX-[0-9]+|M15Q-[0-9]+(?:/-[0-9]+)*|SV-[0-9]+|T-[0-9]{2}|T1-[0-9]+|B[0-9]-[0-9]{2}|FPS-[0-9]|M(?:[4-9]|1[0-9])[a-z]?(?:\.[0-9]+)?)(?: (?:V[0-9]|item [0-9]+|Tier [0-9]|[A-Z][A-Z0-9]{2,}[0-9-]*|[ABG][0-9]{1,2}(?:-[0-9]+)?|IS-[0-9]+|T-[0-9]{2}|T1-[0-9]+|FPS-[0-9]))*)"


def plain(text):
    """D426 item 11: the generated page carries no ruling, milestone or review numbers.  Code spans, file names and switch names are left alone"""
    lst = CODE + r"(?:(?:, | / | and |; )" + CODE + r")*"
    def prose(s):
        s = re.sub(r" ?\((?:since |from |new in )?" + lst + r"\)", "", s)             # (M18, D238)
        s = re.sub(r"\((?:" + lst + r")[:;,] ", "(", s)                                  # (M18, D176; text) -> (text)
        s = re.sub(r"(?:, |; )" + lst + r"\)", ")", s)                                   # (text, D18) -> (text)
        s = re.sub(r",? (?:since|by|in|per|of|under) " + lst + r"(?![\w./-])", "", s)
        s = re.sub(r"(?<![\w./-])" + lst + r":? ", "", s)
        s = re.sub(r"(?<![\w./-])" + lst + r"(?![\w./-])", "", s)
        s = re.sub(r"\(A[0-9]{2}(?:, A[0-9]{2})*\):? |\bIN M12: ", "", s)
        s = re.sub(r"\((?:[,;] )+", "(", re.sub(r"(?:, ){2,}", ", ", s)).replace("wording ;", ";").replace(" ()", "")
        return s
    return "".join(x if i % 2 else prose(x) for i, x in enumerate(re.split(r"(`[^`]*`|[-\w./]*(?:tests|tools|docs|src|boards|results)/[^ |)\]]*|-D[A-Z0-9_]+)", text)))


def tree_ids(root=ROOT):
    rc, a = git("rev-parse", "HEAD:src", root=root)
    rc, b = git("rev-parse", "HEAD:boards", root=root)
    return a[:12], b[:12]


def render(data, root=ROOT):
    runs = collect_runs(root)
    e1 = e1_stages(root) or {}
    e1info = {}
    p = Path(root) / "results" / "e1" / "build-info.json"
    if p.is_file():
        e1info = json.loads(p.read_text(encoding="utf-8"))
    version = re.search(r'^VERSION\s*=\s*"([^"]+)"', read(root, "tools/build.py") or "", re.M)
    version = version.group(1) if version else "?"
    st, bt = tree_ids(root)
    rows = data["rows"]
    L = []
    A = L.append
    A("<!-- SPDX-License-Identifier: CC-BY-4.0 -->")  # D73: this generated document carries its licence line through the generator
    A("# PC/AT firmware contract matrix (D48)")
    A("")
    A("**GENERATED by `python tools/matrix/mkmatrix.py` from `docs/matrix/contract.json`. Do not edit this file; edit the data and regenerate.** "
      "The generator refuses (exit 1, nothing written) when a cited symbol, test id, evidence row or file does not exist, or when the claimed function lists differ from what the source dispatches; see `docs/M12-matrix.md`.")
    A("")
    A("Question answered: *what does Atlas claim to implement as a PC/AT BIOS, and what evidence is there for each claim?* Labels: **U** Unicorn model (tests/), **E** 86Box (smoke S1 rows, the E1 Windows ladder), **I** iron (the PB686 bench logs, which are not in this repository). "
      "PASS, FAIL and COULD-NOT-RUN are distinct and a could-not-run never supports a claim. Status values are `implemented`, `partial`, `not implemented`, `UNKNOWN`; "
      "`UNKNOWN` and `partial` are valid answers and nothing here is called complete.")
    A("")
    A("Generated against: src tree `%s`, boards tree `%s` (git tree ids of HEAD; they change only when ROM source changes), tools/build.py VERSION `%s`." % (st, bt, version))
    A("")
    A("**How to read the evidence cells.** A smoke or test result is shown as `PASS @commit` with `(src+boards = HEAD)` only when that run's ROM source tree is byte-identical to the checked-out one; "
      "otherwise it is labelled history. A full run from another commit is history, not certification of this tree. "
      "**Iron (I) evidence is only what a bench log under results/ or docs/ shows, each entry names the image it ran on. Most entries are from images OLDER than this tree (M5b, M9c2, M9d2, M9e, M14) and certify nothing about the current build; only an entry naming the M15 release image (68be871) ran on these bytes (corrected 2026-10-19, M16: the earlier text said no image was newer).** "
      "Anchors quoted for I evidence were found in the named file by the generator.")
    A("")
    # ---- counts (derived)
    cnt = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    A("## 0. Summary (derived from the data file)")
    A("")
    A("| | rows |")
    A("|---|---|")
    A("| area rows in total | %d |" % len(rows))
    for s in STATUSES:
        A("| %s | %d |" % (s, cnt[s]))
    nd = sum(len(d["functions"]) for d in data["dispatch"])
    A("| per-function rows (section 3) | %d, across %d dispatch tables |" % (nd, len(data["dispatch"])))
    fc = {s: sum(1 for d in data["dispatch"] for f in d["functions"] if f["status"] == s) for s in STATUSES}
    A("| per-function status | " + ", ".join("%s %d" % (s, fc[s]) for s in STATUSES) + " |")
    A("| rows with a U test cited | %d of %d |" % (sum(1 for r in rows if r.get("tests")), len(rows)))
    A("| rows with E evidence cited | %d of %d |" % (sum(1 for r in rows if r.get("e")), len(rows)))
    A("| rows with I evidence cited (older images) | %d of %d |" % (sum(1 for r in rows if r.get("i")), len(rows)))
    A("| rows citing a gap in `docs/M12-matrix-gaps.md` | %d of %d |" % (sum(1 for r in rows if r.get("gaps")), len(rows)))
    A("")
    if data.get("planned_docs"):
        A("Linked documents written on other branches (not in this tree; the links are planned, not checked): " +
          "; ".join("`%s` (branch `%s`): %s" % (t["path"], t["branch"], t["what"]) for t in data["planned_docs"]))
        A("")
    # ---- index
    A("## 1. Area index")
    A("")
    A("| id | area | item | required | status | U tests | E | I | gaps |")
    A("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        A("| %s | %s | %s | %s | **%s** | %d | %d | %d | %s |" % (r["id"], esc(r["area"]), esc(r["title"]), r["required"], r["status"], len(r.get("tests", [])),
                                                                len(r.get("e", [])), len(r.get("i", [])), ", ".join(r.get("gaps", [])) or ""))
    A("")
    # ---- details
    A("## 2. Area rows in detail")
    A("")
    for r in rows:
        A("### %s  %s" % (r["id"], r["title"]))
        A("")
        A("- **Area / required / status:** %s / %s / **%s**" % (r["area"], r["required"], r["status"]))
        if r.get("claim"):
            A("- **What Atlas does (claim):** %s" % r["claim"])
        if r.get("expect"):
            A("- **What software expects / the AT contract:** %s" % r["expect"])
        A("- **Source:** " + ("; ".join("`%s`" % s for s in r.get("sources", [])) or "none"))
        ts = r.get("tests", [])
        A("- **U (Unicorn):** " + (("; ".join("`%s`" % t for t in ts)) if ts else "none (%s)" % r.get("u_none", "")))
        if ts:
            files = sorted({t.split(":")[0] for t in ts})
            ev = [fmt_ev("s0/" + Path(f).stem, runs, root) for f in files if "s0/" + Path(f).stem in {x for run in runs for x in run["rows"]}]
            if ev:
                A("  - suite results (smoke S0): " + "; ".join(ev))
        es = r.get("e", [])
        if es:
            parts = []
            for x in es:
                k, _, v = x.partition(":")
                if k == "smoke":
                    parts.append(fmt_ev(v, runs, root))
                elif k == "e1":
                    stg = e1.get(v, {})
                    cs = e1info.get("clean_stamp", "?")
                    parts.append("E1 %s: %s (build stamp %s)" % (v, stg.get("status", "?"), cs))
                else:
                    parts.append("`%s`" % v)
            A("- **E (86Box):** " + "; ".join(parts))
        else:
            A("- **E (86Box):** none (%s)" % r.get("e_none", ""))
        ii = r.get("i", [])
        if ii:
            A("- **I (iron, older image only):** " + "; ".join("%s [image %s%s, `%s`]" % (i["what"], i["image"], "" if i["image"].startswith(version) else ", OLDER than this tree", i["path"]) for i in ii))
        else:
            A("- **I (iron):** none")
        if r.get("deviation"):
            A("- **Intentional deviation / unsupported:** %s" % r["deviation"])
        if r.get("note"):
            A("- **Note / remaining blocker:** %s" % r["note"])
        if r.get("gaps"):
            A("- **Gaps:** " + ", ".join(r["gaps"]) + " (docs/M12-matrix-gaps.md)")
        A("")
    # ---- dispatch tables
    A("## 3. Function-level rows (the function lists are DERIVED from the dispatch source and compared with the claims)")
    A("")
    for d in data["dispatch"]:
        derived, notes = derive_dispatch(d, root)
        A("### %s  %s" % (d["id"], d["title"]))
        A("")
        A("Dispatch source: `%s` from `%s` to `%s`; constants found: %s%s." % (d["file"], d["start"], d["end"],
          " ".join(hexs(n) for n in sorted(derived)) or "(none)", ("; " + "; ".join(notes)) if notes else ""))
        if d.get("note"):
            A("")
            A(d["note"])
        A("")
        A("| fn | name | status | source | U tests | E | note |")
        A("|---|---|---|---|---|---|---|")
        for f in d["functions"]:
            es = [x.split(":", 1)[1] if x.startswith("smoke:") else x for x in f.get("e", [])]
            A("| %s | %s | **%s** | %s | %s | %s | %s |" % (f["fn"], esc(f.get("name", "")), f["status"], esc("; ".join("`%s`" % s for s in f.get("sources", []))) or "",
                                                           esc("; ".join("`%s`" % t for t in f.get("tests", []))) or "none", esc("; ".join(es)) or "", esc(f.get("note", ""))))
        A("")
    # ---- entry points
    A("## 4. Fixed F000 entry points and tables")
    A("")
    ent = derive_entries(root)
    A("Derived from `src/core/entries.asm`: %d entry points are emitted (%s). Since M15 L0 `F000:E05B` is the first of them (a near JMP to the POST body, which lives below E05B); the TABLE, IRET_AT and DEVIATION lines of the same file are the rest of the L0 inventory (docs/M15-L0-CONTRACT.md), judged from the image bytes by `tests/test_m15_entries.py`; the reset vector `F000:FFF0` is placed by `reset.asm`. "
      "The decision is D18 V3; the roadmap (F2) says **only the addresses D18 names were verified, the remaining list needs a research check that has not been done**, so every address below the first block is a candidate with its basis stated, not a requirement." % (len(ent), ", ".join("%04X" % a for a in sorted(ent))))
    A("")
    A("| address | what | status | basis | source |")
    A("|---|---|---|---|---|")
    for e in data["entry_points"]:
        A("| `%s` | %s | **%s** | %s | %s |" % (e["addr"], esc(e["what"]), e["status"], esc(e.get("basis", "")), esc("; ".join("`%s`" % s for s in e.get("sources", [])))))
    A("")
    # ---- IVT
    A("## 5. Interrupt vector ownership at the end of POST (derived from svc.asm vec_table and post.asm)")
    A("")
    vt = derive_vectors(root)
    A("POST fills all 256 vectors with `dummy_int` (an IRET) and IRQ0-7 / IRQ8-15 (INT 08h-0Fh, 70h-77h) with `dummy_irq` (EOI both PICs, IRET), then `install_vectors` writes %d vectors from `vec_table` (%s), "
      "then individual drivers install the explicit ones below. **The upper-IVT stack-residue question (vectors ECh-FFh) is owned by decision D42 on branch m12/ivt and is not re-stated here.**" % (len(vt), " ".join("%02X" % n for n in sorted(vt))))
    A("")
    A("| vec | how | owner / state | note |")
    A("|---|---|---|---|")
    for v in data["ivt"]:
        A("| %s | %s | %s | %s |" % (v["vec"], v["how"], esc(v.get("owner", "")), esc(v.get("note", ""))))
    A("")
    # ---- BDA
    A("## 6. BDA and CMOS ownership (derived from tools/f3/ibm_maps.py; the F3 audit result is read from results/f3/audit.json)")
    A("")
    try:
        sys.path.insert(0, str(Path(root) / "tools" / "f3"))
        import importlib
        ibm = importlib.import_module("ibm_maps")
        owners = {}
        for off in range(256):
            owners.setdefault(ibm.IBM_BDA(off)["owner"], 0)
            owners[ibm.IBM_BDA(off)["owner"]] += 1
        cm = {}
        for idx in range(128):
            cm[ibm.IBM_CMOS(idx)["owner"]] = cm.get(ibm.IBM_CMOS(idx)["owner"], 0) + 1
        A("BDA 40:00-FF by IBM-map owner (bytes): " + ", ".join("%s %d" % (k, v) for k, v in sorted(owners.items())) + ". CMOS 00-7F by owner (bytes): " + ", ".join("%s %d" % (k, v) for k, v in sorted(cm.items())) + ".")
    except Exception as ex:
        A("(ibm_maps could not be loaded: %s)" % ex)
    ap = Path(root) / "results" / "f3" / "audit.json"
    if ap.is_file():
        s = json.loads(ap.read_text(encoding="utf-8"))["summary"]
        A("")
        A("Committed F3 audit sample `results/f3/audit.json` (board %s): BDA bytes read %s, written %s; CMOS indexes read %s, written %s; **unexplained %s**. "
          "`tests/test_f3.py` re-runs it (smoke row `s0/test_f3`). Rule set and IBM map: `tools/f3/ibm_maps.py`; the IBM map is cited from research notes, not from an IBM original (docs/F3.md)." %
          (s.get("board"), s.get("bda_bytes_read"), s.get("bda_bytes_written"), s.get("cmos_indexes_read"), s.get("cmos_indexes_written"), s.get("unexplained")))
        if s.get("bios_owned_bda_bytes_written_by_nothing_but_the_post_entry_code"):
            A("")
            A("BIOS-owned BDA bytes the audit script never exercised (so 'not shown dirty', not 'shown clean'): `%s`." % s["bios_owned_bda_bytes_written_by_nothing_but_the_post_entry_code"])
    A("")
    # ---- evidence runs
    A("## 7. Evidence runs consulted (derived from results/**/report.json, normal mode only)")
    A("")
    A("| report | commit | verdict | rows | src+boards vs HEAD | dirty |")
    A("|---|---|---|---|---|---|")
    for r in runs:
        A("| `%s` | %s | %s | %d | %s | %s |" % (r["path"], r["commit"][:7], r["verdict"], len(r["rows"]), src_state(r["commit"], root), "yes" if r["dirty"] else "no"))
    if e1info:
        A("")
        A("E1 Windows ladder (`results/e1/ladder.json`): %d stages, build stamp `%s`; statuses: %s." % (len(e1), e1info.get("clean_stamp", "?"),
          ", ".join("%s %d" % (s, sum(1 for v in e1.values() if v.get("status") == s)) for s in sorted({v.get("status") for v in e1.values()}))))
    A("")
    # ---- board capabilities (M16): the claims tools/matrix/check_matrix_drift.py checks against boards/*/profile.inc and board.json
    if data.get("board_caps"):
        A("## 8. Board capability claims (checked against boards/*/profile.inc and board.json by tools/matrix/check_matrix_drift.py)")
        A("")
        A("| id | board | define | claimed | in profile.inc now | claim |")
        A("|---|---|---|---|---|---|")
        for c in data["board_caps"]:
            txt = read(root, "boards/%s/profile.inc" % c["board"]) or ""
            now = any(re.match(r"\s*%%define\s+%s\b" % re.escape(c["define"]), strip_comment(l)) for l in txt.splitlines())
            A("| %s | %s | `%s` | %s | %s | %s |" % (c["id"], c["board"], c["define"], "defined" if c["expect"] else "not defined", "defined" if now else "not defined", esc(c["claim"])))
        for b in data.get("board_json", []):
            A("")
            A("`boards/%s/board.json` `%s` = `%s`: %s" % (b["board"], b["key"], b["value"], b["claim"]))
        A("")
    A("RED partners of this generator: `tests/test_m12_matrix.py` (each validation rule is driven to fail on a mutated copy of the data).")
    A("")
    return plain("\n".join(L))


def dumps_canonical(data):
    """The data file's canonical layout: one top-level key per block, one row / function / entry per line (small diffs when a claim changes)."""
    out = ["{"]
    keys = list(data)
    for ki, k in enumerate(keys):
        v = data[k]
        comma = "," if ki < len(keys) - 1 else ""
        if isinstance(v, list):
            out.append(' %s: [' % json.dumps(k))
            for i, item in enumerate(v):
                if k == "dispatch":                       # a table: header on one line, each function on its own
                    fn = item.get("functions", [])
                    head = {a: b for a, b in item.items() if a != "functions"}
                    out.append('  {"head": %s,' % json.dumps(head, ensure_ascii=False))
                    out.append('   "functions": [')
                    for j, f in enumerate(fn):
                        out.append('    %s%s' % (json.dumps(f, ensure_ascii=False), "," if j < len(fn) - 1 else ""))
                    out.append('   ]}%s' % ("," if i < len(v) - 1 else ""))
                else:
                    out.append('  %s%s' % (json.dumps(item, ensure_ascii=False), "," if i < len(v) - 1 else ""))
            out.append(' ]%s' % comma)
        else:
            out.append(' %s: %s%s' % (json.dumps(k), json.dumps(v, ensure_ascii=False), comma))
    out.append("}")
    return "\n".join(out) + "\n"


def load_data(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    for tbl in d.get("dispatch", []):                      # canonical layout stores a table as {"head": {...}, "functions": [...]}
        if "head" in tbl:
            head = tbl.pop("head")
            tbl.update(head)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", default=str(ROOT / "docs" / "matrix" / "contract.json"))
    ap.add_argument("--out", default=str(ROOT / "docs" / "PC-AT-CONTRACT-MATRIX.md"))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dispatch", action="store_true")
    ap.add_argument("--format", action="store_true", help="rewrite the data file in its canonical layout")
    a = ap.parse_args(argv)
    data = load_data(a.data)
    if a.format:
        Path(a.data).write_text(dumps_canonical(data), encoding="utf-8", newline="\n")
        print("rewrote %s in canonical layout" % a.data)
        return 0
    if a.dispatch:
        for d in data["dispatch"]:
            try:
                s, notes = derive_dispatch(d)
                print("%-14s %s %s" % (d["id"], " ".join(hexs(n) for n in sorted(s)), "; ".join(notes)))
            except ValueError as ex:
                print("%-14s ERROR %s" % (d["id"], ex))
        return 0
    errs = validate(data)
    if errs:
        print("MATRIX VALIDATION FAILED: %d error(s)" % len(errs))
        for e in errs:
            print("  - " + e)
        return 1
    if a.check:
        print("matrix data valid: %d area rows, %d dispatch tables" % (len(data["rows"]), len(data["dispatch"])))
        return 0
    text = render(data)
    Path(a.out).write_text(text, encoding="utf-8", newline="\n")
    print("wrote %s (%d lines)" % (a.out, text.count("\n") + 1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
