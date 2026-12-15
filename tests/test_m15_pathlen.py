# SPDX-License-Identifier: MIT
"""M15 tools11 item 2 (TOOL-PATH-1): fallback builds and the Windows path limit.  Usage: python tests/test_m15_pathlen.py  (exit 1 on FAIL, 2 on COULD-NOT-RUN)

The incident: from a deep folder tools/build.py handed NASM a staging path over 260 characters and NASM failed ('unable to open output file').  This machine has
LongPathsEnabled, so Python writes such paths and only the assembler (and every non-long-path-aware consumer: 86Box, programmer software) fails.  The design:
  (1) tools/build.py PREFLIGHT: before any tool runs or any file is written, every path the build opens or creates (relcheck.build_paths) is held to MAX_PATH
      (relcheck.PATH_MAX_FILE / PATH_MAX_DIR); over it = BUILD REFUSED, exit non-zero, the limit and the path named, nothing written.
  (2) the stage directory has a fixed-width name, so the budget does not depend on the process id.
  (3) the fallback tag is the shorter of the explicit list (M15-NO-A4W-B2-...) and the complement against the tree's switch population (M15-NO-ALL, M15-NO-ALL-BUT-A1-B3).
  (4) after the final renames build.py checks that every file the manifest lists is present with its size and sha256 (relcheck.manifest_missing), else it removes them.
Checks (each guard driven both ways):
  N1 every subset of the live switch population gets a distinct file name (uniqueness), whatever the define order;  N2 forms: single = explicit (unchanged), all = ALL,
     all-but-k = ALL-BUT-<k>, a define outside the population forces the explicit form, BUG_ tokens appended in both;  N3 the chosen tag is never longer than the explicit one.
  B1 every build the matrices and smokes need (FULL, each single switch, every set of n-2 or more switches: all-off, the L0 set) fits the budget from every git worktree of
     this repository and from C:\\work\\<x>;  B2 RED the same check with a 300-character root reports problems.
  D1 a real all-off pb686 build from a directory whose longest path is MAX+1: refused, exit non-zero, message names the limit and the path, no file written in build/;
  D2 RED the same build with the preflight off (MKBUILD_BUG=pathlen): it is the assembler that fails, without the preflight's message;
  D3 the same build with the longest path exactly at the limit: succeeds, COMBINED + U41 + U40 + manifest + listing all present, relcheck.manifest_missing == [];
  D4 RED manifest_missing on that output with one listed file removed, and with a manifest that lists a file never written: both reported;
  D5 RED build.py's own post-move check (MKBUILD_BUG=inject_present removes one image after the move): exit non-zero, no final-named file left."""
import sys, os, json, shutil, subprocess, tempfile, pathlib, itertools, re
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import relcheck

fails = cnr = 0


def check(name, ok, msg=""):
    global fails
    fails += not ok
    print("PASS" if ok else "FAIL", name, "|", msg)


def cannot(name, why):
    global cnr
    cnr += 1
    print("COULD-NOT-RUN", name, "|", why)


POP = relcheck.switch_population(ROOT)
BOARDS = sorted(p.name for p in (ROOT / "boards").iterdir() if (p / "board.json").is_file())
if not POP or not BOARDS:
    cannot("setup", "empty switch population (%s) or no boards (%s)" % (POP, BOARDS))
    sys.exit(2)
D = lambda gs: ["-D" + g for g in gs]
G = [g[len("M15_NO_"):] for g in POP]
n = len(POP)

# ---- N: names
subsets = [c for k in range(1, n + 1) for c in itertools.combinations(POP, k)] if n <= 16 else \
          [c for k in list(range(1, 4)) + list(range(n - 3, n + 1)) for c in itertools.combinations(POP, k)]
tags = [relcheck.fallback_tag(D(c), POP) for c in subsets]
rev = [relcheck.fallback_tag(D(reversed(c)), POP) for c in subsets]
check("N1 %d define sets over the %d-switch population (relcheck.switch_population) give %d distinct tags, independent of define order" % (len(subsets), n, len(set(tags))),
      len(set(tags)) == len(subsets) and tags == rev and all(tags), "duplicates: %s" % [t for t in set(tags) if tags.count(t) > 1][:5])
expl = lambda gs: "-".join(["M15-NO"] + sorted(g[len("M15_NO_"):].replace("_", "-") for g in gs))
one = POP[0]
allbut = [g for g in POP if g != one]
forms = [("single %s" % one, relcheck.fallback_tag(D([one]), POP), expl([one])),
         ("all %d" % n, relcheck.fallback_tag(D(POP), POP), "M15-NO-ALL"),
         ("all but %s" % one, relcheck.fallback_tag(D(allbut), POP), "M15-NO-ALL-BUT-" + G[0].replace("_", "-") if n > 2 else expl(allbut)),
         ("all + a define outside the population", relcheck.fallback_tag(D(POP) + ["-DM15_NO_ZZOUTSIDE"], POP), expl(POP + ["M15_NO_ZZOUTSIDE"])),
         ("all + BUG_X", relcheck.fallback_tag(D(POP) + ["-DBUG_X"], POP), "M15-NO-ALL-BUG-X"),
         ("no M15_NO_ define", relcheck.fallback_tag(["-DBUG_X"], POP), "")]
bad = [(w, got, want) for w, got, want in forms if got != want]
check("N2 tag forms (single explicit and unchanged, all = ALL, all-but-one = ALL-BUT-<x>, an unknown switch forces the explicit form, BUG_ appended)", not bad, bad)
longer = [(c, t) for c, t in zip(subsets, tags) if len(t) > len(expl(c))]
check("N3 the chosen tag is never longer than the explicit list; the all-off tag is %d characters instead of %d" % (len(relcheck.fallback_tag(D(POP), POP)), len(expl(POP))),
      not longer and len(relcheck.fallback_tag(D(POP), POP)) < len(expl(POP)), longer[:3])


# ---- B: budget for the builds the matrices and smokes need, from the standard roots
def longest(root, board, defs, listing="listing.txt"):
    cfg = json.loads((ROOT / "boards" / board / "board.json").read_text())
    names = [relcheck.output_name(cfg[k], defs, POP) for k in ("output", "even_name", "odd_name") if k == "output" or cfg.get("split_even_odd")]
    dirs, files = relcheck.build_paths(root, cfg, names, listing, ROOT)
    return dirs, files


wt = [pathlib.PureWindowsPath(l[len("worktree "):]) for l in subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines() if l.startswith("worktree ")]
m15v = pathlib.Path("C:/work")
exp = [pathlib.PureWindowsPath(str(p)) for p in m15v.iterdir() if p.is_dir()] if m15v.is_dir() else []
exp.append(pathlib.PureWindowsPath("C:/work/" + "x" * 24))          # a longer export name than any seen, so the check does not depend on today's folders
roots = wt + exp
needed = [()] + [(g,) for g in POP] + [c for k in range(max(1, n - 2), n + 1) for c in itertools.combinations(POP, k)]
if not wt:
    cannot("B1", "git worktree list gave no paths")
else:
    over = []
    worst = (0, "")
    for r in roots:
        for bd in BOARDS:
            for c in needed:
                ds, fs = longest(r, bd, D(c))
                pr = relcheck.path_problems(ds, fs)
                if pr: over.append((str(r), bd, c, pr[0][:120]))
                w = max((len(str(f)), str(f)) for f in fs)
                worst = max(worst, w)
    check("B1 %d builds (FULL, %d singles, every set of %d+ switches incl. all-off and the L0 set) x %d boards fit MAX_PATH from %d worktree roots and %d C:\\work exports; worst %d chars: %s" % (
          len(needed), n, max(1, n - 2), len(BOARDS), len(wt), len(exp), worst[0], worst[1]), not over, over[:3])
    ds, fs = longest(pathlib.PureWindowsPath("D:/" + "\\".join(["p" * 99] * 3)), BOARDS[0], D(POP))
    check("B2 RED the same budget check from a 300-character root reports the over-long paths", bool(relcheck.path_problems(ds, fs)), relcheck.path_problems(ds, fs)[:1])


# ---- D: real builds from deep directories (pb686: COMBINED + U41 + U40; or the first split board)
SPLIT = [b for b in BOARDS if json.loads((ROOT / "boards" / b / "board.json").read_text()).get("split_even_odd")]
if not SPLIT:
    cannot("D*", "no board writes even/odd images")
    print("RESULT %d FAIL, %d COULD-NOT-RUN" % (fails, cnr)); sys.exit(1 if fails else 2)
BD = SPLIT[0]
CFG = json.loads((ROOT / "boards" / BD / "board.json").read_text())
base = pathlib.Path(tempfile.mkdtemp(prefix="pathlen-"))
ENV = {k: v for k, v in os.environ.items() if k not in ("ATLAS_NASM_DEFS", "MKBUILD_BUG", "ATLAS_STAMP_PLAIN", "MKBUILD_TESTMODE")}
ENV.update(ATLAS_NASM_DEFS=" ".join(D(POP)), ATLAS_STAMP_PLAIN="1", ATLAS_BUILD_DATE="2026-10-12")


def nasm_out(root):
    """the path NASM itself opens for writing the image: the staged combined image (tools/build.py `-o`)"""
    return pathlib.PureWindowsPath(str(root)) / "build" / CFG["name"] / (relcheck.STAGE_FMT % 0) / relcheck.output_name(CFG["output"], D(POP), POP)


def tree_at(total, nasm=False):
    """a copy of src/ boards/ tools/ at a root chosen so that the build's longest path (or, nasm=True, NASM's output path) is exactly `total` characters
    (the stage name is fixed width, so this is exact)"""
    ds, fs = longest(pathlib.PureWindowsPath(str(base)), BD, D(POP))
    const = (len(str(nasm_out(base))) if nasm else max(len(str(f)) for f in fs)) - len(str(base))
    pad = total - const - len(str(base)) - 1
    if pad < 1:
        return None
    parts, rem = [], pad + 1                         # characters after `base`, each component with its leading separator; components stay under the 255 limit
    while rem > 201:
        parts.append("d" * 150); rem -= 151
    parts.append("d" * (rem - 1))
    r = base.joinpath(*parts)
    assert len(str(r)) == len(str(base)) + 1 + pad, (len(str(r)), pad)
    for sub in ("src", "boards", "tools"):
        shutil.copytree(ROOT / sub, r / sub, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return r


def rmtree(p):
    """remove a copied tree: copytree keeps the read-only attribute some source directories carry (boards/*), and a plain rmtree then fails with Access denied"""
    import stat
    def again(fn, path, exc):
        os.chmod(path, stat.S_IWRITE); fn(path)
    if pathlib.Path(p).exists():
        shutil.rmtree(p, onerror=again)


def run(r, bug=None):
    e = dict(ENV)
    if bug: e["MKBUILD_BUG"] = bug
    p = subprocess.run([sys.executable, str(r / "tools" / "build.py"), "boards/" + BD], cwd=str(r), capture_output=True, text=True, env=e)
    return p.returncode, p.stdout + p.stderr


def outputs(r):
    d = r / "build" / CFG["name"]
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


try:
    MAX = relcheck.PATH_MAX_FILE
    unstage = lambda s: re.sub(r"\.stage-\d{10}", ".stage-#", s)
    r1 = tree_at(MAX + 1)
    if r1 is None:
        cannot("D1", "the temp directory is already too deep for a MAX+1 root")
    else:
        rc, out = run(r1)
        ds, fs = longest(pathlib.PureWindowsPath(str(r1)), BD, D(POP))
        lp = max((len(str(f)), str(f)) for f in fs)
        check("D1 longest path %d (MAX_PATH budget %d): all-off %s build REFUSED, exit %d, names the limit and the path; nothing written under build/ %s" % (lp[0], MAX, BD, rc, outputs(r1)),
              rc != 0 and "BUILD REFUSED" in out and str(MAX) in out and unstage(lp[1]) in unstage(out) and not (r1 / "build").exists(), out[-400:])
        rc1b, out1b = run(r1, "pathlen")
        check("D1b RED the same build with the preflight off (MKBUILD_BUG=pathlen) is NOT refused for its path (exit %d): the refusal in D1 is the preflight's" % rc1b,
              "path too long" not in out1b, out1b[-200:])
        rmtree(base / r1.relative_to(base).parts[0])
    # NASM's own limit, measured (the instrument the preflight protects): its output path at MAX+1 and at MAX, preflight off
    r2 = tree_at(MAX + 1, nasm=True)
    if r2 is None:
        cannot("D2", "the temp directory is already too deep")
    else:
        rc2, out2 = run(r2, "pathlen")
        finals = [x for x in outputs(r2) if x.endswith((".BIN", ".json", ".txt"))]
        check("D2 RED preflight off, NASM's output path %d characters: the ASSEMBLER fails (exit %d, its own message, not the preflight's) and no final-named file is left %s" % (len(str(nasm_out(r2))), rc2, finals),
              rc2 != 0 and "path too long" not in out2 and "unable to open output file" in out2 and not finals, out2[-300:])
        rc2b, out2b = run(r2)
        check("D2b the same tree with the preflight on: refused before NASM runs (exit %d), the preflight's message" % rc2b, rc2b != 0 and "path too long" in out2b and "unable to open" not in out2b, out2b[-200:])
        rmtree(base / r2.relative_to(base).parts[0])
    r2c = tree_at(MAX, nasm=True)
    if r2c is not None:
        rc2c, out2c = run(r2c, "pathlen")
        print("INFO I1 NASM's output path at exactly %d characters, preflight off: exit %d (%s); MAX_PATH is NASM's real limit if D2 failed and this did not" % (
              len(str(nasm_out(r2c))), rc2c, "assembled" if "unable to open output file" not in out2c else "NASM could not open it"))
        rmtree(base / r2c.relative_to(base).parts[0])
    r3 = tree_at(MAX)
    if r3 is None:
        cannot("D3/D4/D5", "the temp directory is already too deep for a MAX root")
    else:
        rc, out = run(r3)
        names = [relcheck.output_name(CFG[k], D(POP), POP) for k in ("output", "even_name", "odd_name")]
        man = r3 / "build" / CFG["name"] / (pathlib.Path(names[0]).stem + ".manifest.json")
        want = set(names) | {man.name, "listing.txt"}
        got = set(outputs(r3))
        ds, fs = longest(pathlib.PureWindowsPath(str(r3)), BD, D(POP))
        check("D3 longest path exactly %d: the all-off %s build succeeds (exit %d) with COMBINED, U41, U40, manifest and listing, and every manifest file is present (manifest_missing %s)" % (
              max(len(str(f)) for f in fs), BD, rc, relcheck.manifest_missing(man) if man.is_file() else "no manifest"),
              rc == 0 and want <= got and man.is_file() and relcheck.manifest_missing(man) == [], (rc, sorted(want - got), out[-300:]))
        if rc == 0 and man.is_file():
            u40 = r3 / "build" / CFG["name"] / names[2]
            keep = u40.read_bytes(); u40.unlink()
            miss = relcheck.manifest_missing(man)
            u40.write_bytes(keep)
            m2 = json.loads(man.read_text()); m2["files"].append(dict(name="NEVER-WRITTEN.BIN", role="even", size=1, sum16="0000", sha256="0" * 64))
            fake = man.with_name("fake.manifest.json"); fake.write_text(json.dumps(m2))
            miss2 = relcheck.manifest_missing(fake); fake.unlink()
            check("D4 RED manifest_missing reports a listed image that was removed (%s) and a listed file never written (%s); restored: %s" % (miss[:1], miss2[:1], relcheck.manifest_missing(man)),
                  any(names[2] in x for x in miss) and any("NEVER-WRITTEN" in x for x in miss2) and relcheck.manifest_missing(man) == [])
        rc5, out5 = run(r3, "inject_present")
        finals = [x for x in outputs(r3) if x.endswith((".BIN", ".manifest.json"))]
        check("D5 RED build.py's post-move check: one image removed after the move (MKBUILD_BUG=inject_present) -> exit %d, no final-named image or manifest left %s" % (rc5, finals),
              rc5 != 0 and "BUILD REFUSED" in out5 and not finals, out5[-300:])
finally:
    rmtree(base)
print("RESULT %d FAIL, %d COULD-NOT-RUN" % (fails, cnr))
sys.exit(1 if fails else (2 if cnr else 0))
