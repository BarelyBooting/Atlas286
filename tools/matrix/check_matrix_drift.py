#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M16 matrix drift check: three kinds of drift in docs/matrix/contract.json, nothing else (no prose checking).

    python tools/matrix/check_matrix_drift.py [--root DIR] [--data FILE]     exit 0 = no drift, 1 = drift, 2 = a check could not run

  A  function answers: for each dispatch table whose dispatch is a run of `cmp REG, K` / `je|jne TARGET` lines, the answer is derived from the
     source (real handler / success stub / refusal / not dispatched at all) and compared with the row's status: `implemented` needs a real
     handler, `partial` allows a real handler or a success stub, `not implemented` needs a refusal or no dispatch.  Lines under a BUG_*, *NO_*
     or TRACE/DBG condition are skipped (the default build); ATLAS_* conditions are taken as defined.  A function the parser cannot classify
     (hand-declared in the table with `add`) is listed as UNCHECKED, never counted as a pass.  The UNCHECKED rows are capped (D120 (6), 2026-10-21): each must
     be listed with a reason in tools/matrix/unchecked.json; a new one is UNCHECKED-NEW and a listed one that is checked again is UNCHECKED-STALE (both drift).
  B  evidence: every cited test file exists, and a cited id occurs in it as a string argument or table element outside comments (a name in a
     docstring or comment is not an assertion); a file cited without an id must contain an assertion call or a non-zero exit (a test that can fail).  Smoke rows, e1 stages,
     evidence files and iron anchors are checked by tools/matrix/mkmatrix.py validate(), which this script runs first.
  C  board capability: every `board_caps` entry names a board, a define and whether the matrix claims it; boards/<board>/profile.inc (M16 K0a: the defines moved there from board.asm) must (not)
     define it at top level.  `board_json` entries are compared with boards/<board>/board.json.  A row citing an unknown cap id is drift.

Output: one line per finding, `DRIFT-A|DRIFT-B|DRIFT-C|MKMATRIX|UNCHECKED|UNCHECKED-NEW|UNCHECKED-STALE|UNCHECKED-REASON|COULD-NOT-RUN`, then a summary of pass / fail / could-not-run per check."""
import argparse, ast, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mkmatrix as M

STUB = {".ok", "int13.ok"}
REFUSE = {".unsup", ".bad", ".bad2", "int13.bad", "int13.unsup"}
ASSERT_CALL = re.compile(r"\b(check|ck|chk|assert\w*|expect|req|line|add)\s*\(|sys\.exit\(|SystemExit|^\s*assert\b", re.M)


# ------------------------------------------------------------------------------------------------------------------------ A
def active_lines(text):
    """Source lines of the default build: BUG_*, *NO_*, TRACE*, DBG* conditions are false, ATLAS_* true; returns [(lineno, stripped)]."""
    out, stack = [], []          # stack of (active_branch, parent_active)
    for no, raw in enumerate(text.splitlines(), 1):
        l = M.strip_comment(raw).strip()
        m = re.match(r"%(ifdef|ifndef|elifdef|elifndef)\s+(\w+)", l)
        if m:
            kind, name = m.groups()
            val = name.startswith("ATLAS_")
            cond = val if kind.endswith("def") and not kind.endswith("ndef") else not val
            parent = all(a for a, _ in stack)
            if kind.startswith("elif") and stack:
                stack[-1] = (cond and not stack[-1][1], stack[-1][1] or cond)       # (active, any branch taken)
            else:
                stack.append((cond, cond))
            continue
        if l.startswith("%else") and stack:
            stack[-1] = (not stack[-1][1], True)
            continue
        if l.startswith("%endif") and stack:
            stack.pop()
            continue
        if re.match(r"%(if|elif)\b", l):          # a numeric %if: not modelled, keep the lines (listed by the caller if it matters)
            stack.append((True, True))
            continue
        if all(a for a, _ in stack) and l:
            out.append((no, l))
    return out


def derive_answers(spec, root):
    """{function number: 'real'|'stub'|'refuse'} for the constants the dispatch compares, plus the set the parser could not classify."""
    text = M.read(root, spec["file"])
    if text is None:
        raise ValueError("dispatch file missing: " + spec["file"])
    lines = active_lines(text)
    s = next((i for i, (_, l) in enumerate(lines) if l.startswith(spec["start"])), None)
    if s is None:
        raise ValueError("start %r not found" % spec["start"])
    e = next((i for i in range(s + 1, len(lines)) if lines[i][1].startswith(spec["end"])), None)
    if e is None:
        raise ValueError("end %r not found" % spec["end"])
    body = [l for _, l in lines[s:e + 1]]
    regs = spec.get("regs", ["ah"])
    ans, tgt = {}, {}

    refuse = REFUSE | set(spec.get("refuse_targets", []))

    def cls(target):
        return "stub" if target in STUB else "refuse" if target in refuse else "real"

    def branches(i):
        """the conditional jumps that follow body[i], up to the first line that is not one"""
        out = []
        for l in body[i + 1:]:
            j = re.match(r"(je|jz|jne|jnz|ja|jae|jb|jbe|jc|jnc)\s+(\S+)", l)
            if not j:
                break
            out.append((j.group(1), j.group(2)))
        return out
    imp = spec.get("implicit_marker")
    for i, l in enumerate(body):
        m = re.match(r"cmp\s+(%s)\s*,\s*(0x[0-9A-Fa-f]+|\d+)\b" % "|".join(regs), l)
        if m:
            k = int(m.group(2), 0)
            br = branches(i)
            eq = next((b for b in br if b[0] in ("je", "jz")), None)
            ne = next((b for b in br if b[0] in ("jne", "jnz")), None)
            if k not in ans:
                if eq:
                    ans[k], tgt[k] = cls(eq[1]), eq[1]
                elif ne:
                    ans[k] = "real"                      # jne T: a match falls through into the handler
                elif br:
                    ans[k] = "range"                     # only ja/jb/jbe...: a range test, not classified
        if imp and l.startswith(imp):
            eq = next((b for b in branches(i) if b[0] in ("je", "jz")), None)
            if eq and 0 not in ans:
                ans[0], tgt[0] = cls(eq[1]), eq[1]
    declared = {M.parse_fn(a) for a in spec.get("add", [])}
    return ans, declared, tgt


def check_a(data, root):
    errs, unchecked, ran = [], [], 0
    for spec in data.get("dispatch", []):
        if spec.get("kind") == "table":
            unchecked.append("%s: table dispatch, not parsed" % spec["id"])
            continue
        try:
            ans, declared, tgt = derive_answers(spec, root)
        except ValueError as ex:
            errs.append(("COULD-NOT-RUN", "%s: %s" % (spec["id"], ex)))
            continue
        if not ans:
            errs.append(("COULD-NOT-RUN", "%s: no compare/branch pairs found, nothing derived" % spec["id"]))
            continue
        ran += 1
        for f in spec.get("functions", []):
            try:
                n = M.parse_fn(f["fn"])
            except Exception:
                continue
            st = f.get("status")
            if st == "UNKNOWN":
                continue
            got = ans.get(n)
            if (got is None and n in declared) or got == "range":
                unchecked.append("%s/%s: reached by a range test or declared by hand in the table, answer not derived" % (spec["id"], f["fn"]))
                continue
            got = got or "absent"
            ok = (st == "implemented" and (got == "real" or (got == "stub" and f.get("stub_ok")))) or (st == "partial" and got in ("real", "stub")) or (st == "not implemented" and got in ("refuse", "absent"))
            cited = {x.split(":", 1)[1] for x in f.get("sources", []) if ":" in x}
            if ok and st in ("implemented", "partial") and got in ("real", "refuse") and cited and cited <= {x.split(".")[-1] for x in STUB} | STUB:
                errs.append(("DRIFT-A", "%s/%s: the row cites only the success label (%s) but the dispatch goes to %s" % (spec["id"], f["fn"], ", ".join(sorted(cited)), tgt.get(n))))
            if not ok:
                errs.append(("DRIFT-A", "%s/%s: row says %s, the source answers %s (%s)" % (spec["id"], f["fn"], st, got, spec["file"])))
    return errs, unchecked, ran


# ------------------------------------------------------------------------------------------------------------------------ B
def strip_comment_lines(text):
    """Blank full-line comments and docstring / bare-string statements (found with ast; a file that does not parse falls back to line starts)."""
    lines = text.splitlines()
    blank = set()
    try:
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                blank.update(range(node.lineno, node.end_lineno + 1))
    except SyntaxError:
        pass
    out = []
    for no, l in enumerate(lines, 1):
        t = l.lstrip()
        out.append("" if (no in blank or t.startswith("#") or t.startswith('"""') or t.startswith("'''")) else l)
    return "\n".join(out)


def check_b(data, root):
    errs, cites = [], []
    for r in data.get("rows", []):
        for t in r.get("tests", []) or []:
            cites.append((r["id"], t))
    for d in data.get("dispatch", []):
        for f in d.get("functions", []):
            for t in f.get("tests", []) or []:
                cites.append(("%s/%s" % (d["id"], f["fn"]), t))
    cache = {}
    for where, t in cites:
        path, _, tid = t.partition(":")
        if path not in cache:
            raw = M.read(root, path)
            cache[path] = None if raw is None else strip_comment_lines(raw)
        text = cache[path]
        if text is None:
            errs.append(("DRIFT-B", "%s: cited test file missing: %s" % (where, path)))
        elif tid:
            if re.search(r"""(?:[(\[{,]|^)\s*[fFbBrR]?["']%s(?=[\s:"'|)%%-])""" % re.escape(tid), text, re.M) is None:
                errs.append(("DRIFT-B", "%s: id %r is not an argument or table element in %s (a name in a comment or docstring is not an assertion)" % (where, tid, path)))
        elif ASSERT_CALL.search(text) is None:
            errs.append(("DRIFT-B", "%s: %s is cited without an id and contains no assertion call or non-zero exit" % (where, path)))
    return errs, len(cites)


# ------------------------------------------------------------------------------------------------------------------------ C
def board_defines(root, board):
    """(set of names %define'd at top level, set of names %define'd under a condition) of boards/<board>/profile.inc, or None (M16 K0a moved the defines out of board.asm)."""
    text = M.read(root, "boards/%s/profile.inc" % board)
    if text is None:
        return None
    top, cond, depth = set(), set(), 0
    for raw in text.splitlines():
        l = M.strip_comment(raw).strip()
        if re.match(r"%if", l):
            depth += 1
        elif l.startswith("%endif"):
            depth = max(0, depth - 1)
        m = re.match(r"%define\s+(\w+)", l)
        if m:
            (top if depth == 0 else cond).add(m.group(1))
    return top, cond


def check_c(data, root):
    errs, ids = [], set()
    for c in data.get("board_caps", []):
        ids.add(c["id"])
        bd = board_defines(root, c["board"])
        if bd is None:
            errs.append(("DRIFT-C", "%s: boards/%s/profile.inc missing" % (c["id"], c["board"])))
            continue
        top, cond = bd
        if c["define"] in cond and c["define"] not in top:
            errs.append(("COULD-NOT-RUN", "%s: %s is defined only under a condition in boards/%s/profile.inc" % (c["id"], c["define"], c["board"])))
            continue
        if (c["define"] in top) != bool(c["expect"]):
            errs.append(("DRIFT-C", "%s: matrix claims %s %s %s, boards/%s/profile.inc %s" % (c["id"], c["board"], "has" if c["expect"] else "lacks", c["define"], c["board"],
                                                                                   "does not define it" if c["expect"] else "defines it")))
    for b in data.get("board_json", []):
        p = M.read(root, "boards/%s/board.json" % b["board"])
        if p is None:
            errs.append(("DRIFT-C", "boards/%s/board.json missing" % b["board"]))
        elif json.loads(p).get(b["key"]) != b["value"]:
            errs.append(("DRIFT-C", "boards/%s/board.json %s is %r, the matrix says %r" % (b["board"], b["key"], json.loads(p).get(b["key"]), b["value"])))
    for r in data.get("rows", []):
        for cid in r.get("board_caps", []) or []:
            if cid not in ids:
                errs.append(("DRIFT-C", "%s: cites board cap %s which is not defined" % (r["id"], cid)))
    if not data.get("board_caps"):
        errs.append(("COULD-NOT-RUN", "no board_caps in the data file: nothing to compare"))
    return errs


# ------------------------------------------------------------------------------------------------------------------------ main
UNCHECKED_FILE = Path(__file__).resolve().parent / "unchecked.json"


def check_unchecked(unchecked, path=None):
    """D120 (6): the UNCHECKED rows are capped by tools/matrix/unchecked.json (id + reason each).  -> findings: UNCHECKED-NEW / UNCHECKED-STALE / UNCHECKED-REASON
    (drift), or COULD-NOT-RUN when the list is missing or unreadable (a missing cap is never a pass)."""
    p = Path(path) if path else UNCHECKED_FILE
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))["rows"]
        listed = {r["id"]: (r.get("reason") or "").strip() for r in rows}
    except (OSError, ValueError, KeyError, TypeError) as ex:
        return [("COULD-NOT-RUN", "the UNCHECKED cap %s cannot be read: %s" % (p, ex))]
    have = {u.split(":", 1)[0] for u in unchecked}
    out = [("UNCHECKED-NEW", "%s is UNCHECKED but not listed with a reason in %s" % (i, p.name)) for i in sorted(have - set(listed))]
    out += [("UNCHECKED-STALE", "%s is listed in %s but is no longer UNCHECKED: remove the row" % (i, p.name)) for i in sorted(set(listed) - have)]
    out += [("UNCHECKED-REASON", "%s is listed in %s without a reason" % (i, p.name)) for i in sorted(i for i, r in listed.items() if not r)]
    return out


def run(data, root, with_mkmatrix=True, unchecked_file=None):
    findings = []
    if with_mkmatrix:
        findings += [("MKMATRIX", e) for e in M.validate(data, root)]
    ea, unchecked, ran = check_a(data, root)
    eb, ncites = check_b(data, root)
    ec = check_c(data, root)
    findings += ea + eb + ec + [("UNCHECKED", u) for u in unchecked] + check_unchecked(unchecked, unchecked_file)
    return findings, ran, ncites


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(M.ROOT))
    ap.add_argument("--data", default=None)
    a = ap.parse_args(argv)
    root = Path(a.root)
    data = M.load_data(a.data or str(root / "docs" / "matrix" / "contract.json"))
    findings, ran, ncites = run(data, root)
    for kind, msg in findings:
        print("%-13s %s" % (kind, msg))
    drift = [f for f in findings if f[0].startswith("DRIFT") or f[0] == "MKMATRIX" or f[0].startswith("UNCHECKED-")]
    cnr = [f for f in findings if f[0] == "COULD-NOT-RUN"]
    print("A answers: %d dispatch tables parsed; B evidence: %d test citations; C board caps: %d + %d board.json" %
          (ran, ncites, len(data.get("board_caps", [])), len(data.get("board_json", []))))
    print("RESULT: %s (%d drift, %d could-not-run, %d unchecked)" % ("DRIFT" if drift else ("COULD-NOT-RUN" if cnr else "CLEAN"), len(drift), len(cnr),
                                                                  sum(1 for f in findings if f[0] == "UNCHECKED")))
    return 1 if drift else (2 if cnr else 0)


if __name__ == "__main__":
    sys.exit(main())
