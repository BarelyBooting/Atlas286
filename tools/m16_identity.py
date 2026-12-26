#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M16 identity checker (D112 exit 1): proves a tree builds the same BIOS images as the M15 reference set, and can say when it does not.

    python tools/m16_identity.py [--fast] [--jobs N] [--rev REV] [--ref DIR] [--board B ...] [--work DIR] [--keep] [--config auto|default|m16]
        builds the WORKING TREE of --src by default (D120 (2): tools/treesnap.py, a commit object of the uncommitted changes; HEAD itself when clean); --rev REV builds that commit
    python tools/m16_identity.py --make-reference --out DIR [--rev REV] [--src REPO]      (writes the reference set; done once from 68be871)

What it does.  The variant list is DERIVED from the tree being built (never typed): every board dir with a board.json x { development, release, and one fallback per
switch name found by a grep of src/ and boards/ }.  The fallback switches are the three families the project already treats as historical variants:
M15_NO_* (tools/relcheck.switch_population, the set tools/matrix/switchmatrix.py builds), M14_NO_* and NO_F1_*.  Each variant is built by the tree's own
tools/build.py in a private copy of the tree (own build/ directory, so variants can run in parallel and never touch the repo's build/): development = no flag,
release = --release, fallback = ATLAS_NASM_DEFS=-D<switch> (the way tools/matrix/switchmatrix.py and tools/smoke.py build one).
Each built image is compared with the reference image of the same variant on every byte outside the PERMITTED STAMP MASK and nowhere else.
The mask is derived from the build's own listing and version.inc (tests/stampmap.py: no typed offsets) and is narrower than that module's stamp map:
  commit   the short commit text of ATLAS_BUILD (not the '+' of a dirty tree: that changes the length and shows as a difference)
  date     the YYYY-MM-DD of ATLAS_BUILD (banners from before 0.91; later ones carry no date, and a release no commit either)
  bios     ATLAS_BIOS_DATE (MM/DD/YY at F000:FFF5, derived from the date)
  balance  the checksum byte(s) the build patched after the assembler (1 byte; the 4 lane pads on a "lanes" board), which compensate for the stamp
  version  (D159, 2026-10-25) the ATLAS_VERSION text at each place the build's listing reports it (stampmap), and only under all of these conditions:
           the candidate's VERSION (build/version.inc ATLAS_VERSION) differs from the reference's (the reference image's own banner), both are the same
           length, the listing reports exactly VERSION_SITES places, every one holds the candidate's ATLAS_VERSION in the candidate image and the
           reference's VERSION in the reference image.  If any condition fails there is no version allowance and each reported place whose bytes break
           the contract is reported as a difference.  A candidate with the reference's VERSION has every version byte compared.
Everything else stays compared, including the fallback tokens, the release marker and every code byte.
[Superseded 2026-10-25 by D159: "Everything else stays compared, including the version digit (ATLAS_VERSION), the fallback tokens, the release marker
and every code byte."  That held while every tree carried the reference's VERSION.]
The mask of a pair is the union of the reference's and the candidate's masks (the stamp moves between commits); the version allowance is the candidate's alone.
The reference's VERSION is read from the reference image's own banner.  That is safe only because compare_variant checks the stored image against its
recorded sha256 before anything is compared (review of lane/idver, finding 3).  compare_variant also refuses a candidate whose VERSION differs from the
reference's when the listing reports any number of version locations other than VERSION_SITES, zero included (review finding 1).

Output: one line per variant (IDENTICAL / DIFFERENT / COULD-NOT-BUILD / NO BASELINE) and a summary `N of M identical`.
NO BASELINE: a board that tools/new_boards.json lists AND that has no row at all in the reference set (it did not exist when the set was made) has nothing
to be compared with here.  Each of its variants that BUILDS, with every file its manifest lists present and matching, is reported NO BASELINE and counted in a
tally of its own: never in N, never in M, never as identical.  Nothing else becomes NO BASELINE: a variant of such a board that does not build is
COULD-NOT-BUILD; a listed board that the reference set does contain is compared like any other board (a variant of it missing from the set is DIFFERENT); an
unlisted board missing from the set is DIFFERENT; a listed board that is not in the tree is DIFFERENT.  A run in which nothing was compared (only NO BASELINE
rows) exits 2, never 0.  The new board's own checks (its pin, two independent clean builds, the even/odd pair) are tests/test_newboard_identity.py.
Retired switches (D113): tools/m16_retired.json lists M14_NO_* / NO_F1_* switches deleted from the source.  Their reference rows print as RETIRED (not counted
in N of M, never a pass); the run refuses (exit 2) if a listed switch is still in the source, has no reference variant, or its evidence file's sha256 changed.
Exit 0 only if every compared variant is identical and at least one was compared; 1 if any differs; 2 if it could not run (no reference, empty population,
a variant that could not be built and none differs, nothing compared).
A reference set made from a commit of this repository (a public clone has no other: --make-reference --rev <base commit> --config default, compared with
--config default) is checked against the retired list by the rule the M17 tag reference already had: a switch that tools/m16_retired.json ALREADY listed at
the reference's own commit was retired before the set was made and has no variant in it.  A retired name that is neither in the set nor in that commit's
list is still refused; a reference whose commit this repository does not have gets the plain rule.

M17 (D122 item 3, the differential contract): --config auto (the default) builds every variant of a tree that has M17_NO_* switches in its M16 CONFIGURATION,
every M17_NO_* defined (tools/m17cfg.py derives them from src/boards and checks them against tools/m17_changes.json; an inconsistent tree is refused, exit 2).
What is demanded does not change: the same reference set, the same mask.  The defines go to NASM through its NASMENV variable, so build.py sees each variant
exactly as before (development stays development, a release takes no ATLAS_NASM_DEFS, the banner and file names are those of the variant itself).
A tree with no M17 contract (M16 and earlier) has no M16 configuration: auto builds it as before.  --config default never adds the switches (the M17 bytes
themselves, e.g. against a reference made with --make-reference from an M17 commit); --config m16 requires them (refused when the tree has none).
NASMENV is removed from every build's environment otherwise, so an ambient value can never change a variant.

M18 (D164 item 3, D228 item 5): --config m17 builds every variant with every M18_NO_* defined and nothing else (tools/m17cfg.py m17_config), the bytes of
the M17 tag.  Its reference set is M17_REF, made once with --make-reference --rev refs/tags/m17-release --config default (D230 item 4, 2026-10-28: the
tag is m17-release, so the name cannot be read as the branch m17; it was m17 from D228 item 5 to D230).  check() refuses (exit 2) an m17 run whose
reference manifest is not pinned to the tag M17_TAG (tag_pin).  The M16 configuration and m15ref stay as they are.
VERSION width (D164 item 3, D228 item 5): tools/build.py carries a 5-character field ("M18  " until rc1, "0.9r1" from rc1, 2026-12-13; in this test mode it carries IDENT_TEXT "M18" when VERSION is longer than the reference's field); both references have a 3-character one.  Every configured build
(identity test mode) is made at the reference's width through ATLAS_IDENTITY_REFVER, so the D159 allowance still compares the version locations; a candidate
whose VERSION width is not the reference's is COULD-NOT-BUILD, never DIFFERENT, so no RED can pass on a shifted layout."""
import argparse, concurrent.futures, hashlib, stat, zlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import relcheck, toolpaths, treesnap, m17cfg  # noqa: E402
import stampmap  # noqa: E402

DEFAULT_REF = os.environ.get("M16_IDENTITY_REF", "<set M16_IDENTITY_REF: the M15 reference set is not published>")
M17_REF = os.environ.get("M17_IDENTITY_REF", "<set M17_IDENTITY_REF: the M17 reference set is not published>")      # D228 item 5: the reference set made from the M17 tag
M17_TAG = "m17-release"             # the annotated tag (D228 item 5: "Atlas 286 M17, confirmed on One ROMs, CRC 8A139DDA (AR-48)"), on 75589f8; named m17-release by D230 item 4 (was m17)
FAMILIES = (("M15_NO_", r"\bM15_NO_[A-Z0-9_]+\b"), ("M14_NO_", r"\bM14_NO_[A-Z0-9_]+\b"), ("NO_F1_", r"\bNO_F1_[A-Z0-9_]+\b"))
FAST_LABELS = ("development", "release")
COPY_IGNORE = shutil.ignore_patterns("docs", "kb", "results", "build", "__pycache__")
BUILD_TIMEOUT = 600
VERSION_SITES = 2      # D159: the expected number of version locations (s_banner in src/core/post.asm, s_mbanner in src/core/serial.asm;
                       # `grep -rn ATLAS_VERSION src boards`).  A constant on purpose: an extra place in the source must fail until this is changed with a ruling.
                       # tests/test_m16_identity.py (g) checks it against the source's placements.


class Refused(Exception):
    pass


def _rmtree(p):
    """rmtree that also removes read-only files (git writes its objects read-only: a copied .git with loose objects left v00N behind, 2026-10-21)"""
    def onerr(fn, path, exc):
        os.chmod(path, stat.S_IWRITE)
        fn(path)
    shutil.rmtree(p, onerror=onerr)


# ------------------------------------------------------------------------------------------------ the variant population (derived)
def switch_names(root):
    """{family prefix: sorted names} from a grep of root/src and root/boards (.asm/.inc)"""
    root = pathlib.Path(root)
    found = {p: set() for p, _ in FAMILIES}
    for sub in ("src", "boards"):
        for f in (root / sub).rglob("*"):
            if f.suffix.lower() in (".asm", ".inc"):
                t = f.read_text(encoding="utf-8", errors="replace")
                for p, rx in FAMILIES:
                    found[p].update(re.findall(rx, t))
    return {p: sorted(v) for p, v in found.items()}


def config_defs(root, config="auto"):
    """the NASM defines of the build configuration: auto = the tree's M16 configuration if it has one (tools/m17cfg.py), default = none, m16 = required"""
    if config == "default":
        return []
    if config == "m17":      # D228 item 5: every M18_NO_* and nothing else, the bytes of the M17 tag
        try:
            return list(m17cfg.m17_config(root)["defs"])
        except m17cfg.Refused as e:
            raise Refused("M17 configuration: %s" % e)
    try:
        c = m17cfg.m16_config(root)
    except m17cfg.Refused as e:
        raise Refused("M16 configuration: %s" % e)
    if config == "m16" and not c["defs"]:
        raise Refused("--config m16: the tree has no M17_NO_* switch (no M16 configuration to build)")
    if config not in ("auto", "m16"):
        raise Refused("unknown --config %r" % config)
    return list(c["defs"])


def ref_field(man):
    """D228 item 5: the reference's VERSION field (padding included) from its first built row's banner, or None"""
    for r in man.get("variants", []):
        mm = re.match(r"(\S+ *) \(", r.get("banner") or "")
        if r.get("status") == "built" and mm:
            return mm.group(1)
    return None


def default_ref_field(config):
    """the VERSION field of the reference that goes with `config` (M17_REF for m17, else DEFAULT_REF); None when that reference is not on this machine"""
    try:
        return ref_field(load_reference(M17_REF if config == "m17" else DEFAULT_REF))
    except (Refused, OSError, ValueError):
        return None


def derive_variants(root, fast=False, boards=None, config="auto", refver="auto"):
    """[dict(id, board, label, mode, defs, cfg, refver)] for the tree at root, in a fixed order.  An empty population is a refusal.
    cfg = the configuration defines (config_defs) every variant is built with, through NASMENV; [] = the tree as it is.
    refver = the reference's VERSION field the configured builds take their width from (D228 item 5); "auto" = the one of the reference that goes with config."""
    root = pathlib.Path(root)
    cfg = config_defs(root, config)
    if refver == "auto":
        refver = default_ref_field(config)
    bd = sorted(p.name for p in (root / "boards").iterdir() if (p / "board.json").is_file()) if (root / "boards").is_dir() else []
    if boards:
        bd = [b for b in bd if b in boards]
    sw = switch_names(root)
    out = []
    for b in bd:
        out.append(dict(id=b + ":development", board=b, label="development", mode="development", defs=[], cfg=cfg, refver=refver))
        out.append(dict(id=b + ":release", board=b, label="release", mode="release", defs=[], cfg=cfg, refver=refver))
        if not fast:
            for p, _ in FAMILIES:
                for n in sw[p]:
                    out.append(dict(id="%s:%s" % (b, n), board=b, label=n, mode="fallback", defs=["-D" + n], cfg=cfg, refver=refver))
    if not out or not bd:
        raise Refused("empty population: no board with a board.json under %s/boards (or none selected)" % root)
    return out


# ------------------------------------------------------------------------------------------------ the permitted mask
def mask_ranges(img, listing_text, version_text, lanes):
    """-> dict(ranges=[[start, end, kind]], balance=[offsets]).  Derived from the build's listing + version.inc; refuses anything it cannot place exactly."""
    sm = stampmap.derive(img, listing_text, version_text, lanes)
    vals = stampmap.version_defines(version_text)
    ranges, version = [], []
    for s, e, name in sm["text"]:
        if name == "ATLAS_VERSION":
            version.append([s, e])
        elif name == "ATLAS_BUILD":
            v = vals[name].decode("latin-1")
            m = re.fullmatch(r"(?:(\d{4}-\d\d-\d\d) )?([0-9a-f]{4,40})(\+?)( .*)?", v)      # no date in the banner since 0.91 (D426): it is at FFF5 alone
            if not m:
                raise Refused("ATLAS_BUILD %r is not '[<date> ]<commit>[+] [tokens]'" % v)
            if m.group(1): ranges.append([s, s + 10, "date"])
            ranges.append([s + m.start(2), s + m.end(2), "commit"])
        elif name == "ATLAS_BIOS_DATE":
            ranges.append([s, e, "bios"])
    if not any(r[2] == "bios" for r in ranges) or ("ATLAS_BUILD" in vals and not any(r[2] == "commit" for r in ranges)):      # a release from 0.91 on has no ATLAS_BUILD: its banner is the version alone
        raise Refused("the build's listing places no BIOS date, or no ATLAS_BUILD commit text (an empty stamp mask is a refusal)")
    vv = vals.get("ATLAS_VERSION")
    return dict(ranges=sorted(ranges), balance=list(sm["balance"]), version=sorted(version), version_value=None if vv is None else vv.decode("latin-1"))


def positions(mask):
    pos = set(mask["balance"])
    for s, e, _ in mask["ranges"]:
        pos.update(range(s, e))
    return pos


def masked_sha256(img, mask):
    b = bytearray(img)
    for p in positions(mask):
        b[p] = 0
    return hashlib.sha256(bytes(b)).hexdigest()


def ref_version_of(ref_img):
    """the reference image's VERSION, from its own POST banner (relcheck.stamp_of); None when it has no single banner"""
    try:
        return relcheck.stamp_of(ref_img)["version"]
    except relcheck.Refused:
        return None


def version_allowance(ref_img, cur_img, cur_mask, ref_version):
    """D159 -> (exempt positions, offsets that break the contract).  See the module text, 'version'."""
    cv, sites = cur_mask.get("version_value"), [tuple(x) for x in cur_mask.get("version", [])]
    if cv is None or ref_version is None or cv == ref_version:
        return set(), []      # the reference's VERSION (or one that cannot be read): every byte compared
    cvb, rvb = cv.encode("latin-1"), ref_version.encode("latin-1")
    bad = [s for s, e in sites if e - s != len(cvb) or cur_img[s:e] != cvb or ref_img[s:e] != rvb]
    if len(cvb) != len(rvb) or len(sites) != VERSION_SITES:
        bad = sorted(set(bad) | {s for s, _ in sites})
    if bad:
        return set(), bad
    return {i for s, e in sites for i in range(s, e)}, []


def diff_offsets(ref_img, ref_mask, cur_img, cur_mask, ref_version=None):
    """offsets that differ outside the union of both masks and the version allowance, plus the start of every version location that breaks the D159
    contract; a length difference is a difference everywhere.  Byte level only: with no version location reported there is no offset to name,
    so the count rule at zero is enforced by compare_variant, the verdict path.  ref_version: the reference's VERSION (default: read from ref_img's banner)."""
    if len(ref_img) != len(cur_img):
        return list(range(max(len(ref_img), len(cur_img))))
    if ref_version is None:
        ref_version = ref_version_of(ref_img)
    vex, vbad = version_allowance(ref_img, cur_img, cur_mask, ref_version)
    ex = positions(ref_mask) | positions(cur_mask) | vex
    return sorted(set(vbad) | {i for i in range(len(cur_img)) if ref_img[i] != cur_img[i] and i not in ex})


# ------------------------------------------------------------------------------------------------ isolated builds
def _git(root, *a):
    r = subprocess.run(["git", *a], cwd=str(root), capture_output=True, text=True)
    if r.returncode:
        raise Refused("git %s failed in %s: %s" % (" ".join(a), root, (r.stdout + r.stderr).strip()[-300:]))
    return r.stdout.strip()


def make_base(src_repo, rev, work, name="base"):
    """a clean clone of src_repo at rev (detached) under work/base; -> (path, full sha).  Nothing in src_repo is touched."""
    sha = _git(src_repo, "rev-parse", "--verify", rev + "^{commit}")
    base = pathlib.Path(work) / name
    if base.exists():
        _rmtree(base)
    _git(work, "clone", "-q", "-s", "-n", str(pathlib.Path(src_repo).resolve()), str(base))
    _git(base, "checkout", "-q", "--detach", sha)
    return base, sha


def _env(defs, cfg=(), refver=None):
    e = dict(os.environ)
    for k in set(relcheck.test_knobs()) | {"ATLAS_NASM_DEFS", "MKBUILD_BUG", "MKBUILD_TESTMODE", "ATLAS_STAMP_PLAIN", "ATLAS_BUILD_DATE", "ATLAS_HELP_FILE", "NASMENV", "ATLAS_NASMENV_TESTMODE", "ATLAS_IDENTITY_REFVER"}:
        e.pop(k, None)
    if defs:
        e["ATLAS_NASM_DEFS"] = " ".join(defs)
    if cfg:
        e["NASMENV"] = " ".join(cfg)      # M17 (D122 item 3): the M16 configuration, to NASM itself (see the module text)
        e["ATLAS_NASMENV_TESTMODE"] = "1"  # D132: the release variants take it too; their manifests record NASMENV (identity compares images, not manifests)
        if refver:
            e["ATLAS_IDENTITY_REFVER"] = refver      # D228 item 5: build at the reference's VERSION width (tools/build.py honours it only in this test mode)
    return e


def build_variant(base, v, work, idx):
    """build variant v in its own copy of the tree -> dict(status 'built'|'could-not-build', why, img, mask, banner)"""
    vroot = pathlib.Path(work) / ("v%03d" % idx)
    try:
        if vroot.exists():
            _rmtree(vroot)
        shutil.copytree(base, vroot, ignore=COPY_IGNORE)
        cfg = json.loads((vroot / "boards" / v["board"] / "board.json").read_text())
        cmd = [sys.executable, str(vroot / "tools" / "build.py"), "boards/" + v["board"]] + (["--release"] if v["mode"] == "release" else [])
        r = subprocess.run(cmd, cwd=str(vroot), capture_output=True, text=True, env=_env(v["defs"], v.get("cfg") or (), v.get("refver")), timeout=BUILD_TIMEOUT)
        if r.returncode:
            return dict(status="could-not-build", why="build.py exit %d: %s" % (r.returncode, (r.stdout + r.stderr).strip()[-300:]))
        bdir = vroot / "build" / cfg["name"]
        if v["mode"] == "release" and (bdir / "release").is_dir():      # since v0.91 a release has a folder of its own; an older tree keeps it in build/<board>/
            bdir = bdir / "release"
        mans = sorted(bdir.glob("*.manifest.json"))
        if len(mans) != 1:
            return dict(status="could-not-build", why="%d manifests in %s, exactly 1 expected" % (len(mans), bdir))
        man = json.loads(mans[0].read_text())
        comb = [f for f in man["files"] if f.get("role") == "combined"]
        if len(comb) != 1:
            return dict(status="could-not-build", why="manifest lists %d combined images" % len(comb))
        bad = artifact_problems(bdir, man, cfg)
        if bad:
            return dict(status="could-not-build", why="artifact: " + "; ".join(bad[:4]))
        img = (bdir / comb[0]["name"]).read_bytes()
        lst = vroot / "build" / cfg["name"] / ("listing-release.txt" if v["mode"] == "release" else "listing.txt")
        mask = mask_ranges(img, lst.read_text(errors="replace"), (vroot / "build" / "version.inc").read_text(errors="replace"), cfg.get("balance") == "lanes")
        st = relcheck.stamp_of(img)
        return dict(status="built", img=img, mask=mask, banner=st["text"], file=comb[0]["name"], commit=man.get("commit"))
    except (stampmap.Refused, Refused, relcheck.Refused, OSError, subprocess.TimeoutExpired, ValueError, KeyError) as e:
        return dict(status="could-not-build", why="%s: %s" % (type(e).__name__, str(e)[:300]))
    finally:
        if vroot.exists() and not os.environ.get("M16_KEEP"):
            try:
                _rmtree(vroot)
            except OSError:
                pass


def artifact_problems(bdir, man, cfg):
    """the files a build's manifest lists, checked on disk: each present with its recorded size and sha256; on a board whose board.json says split_even_odd,
    exactly one even and one odd file, which interleaved (even first) give the combined image.  -> list of problems; any one makes the variant COULD-NOT-BUILD,
    so an incomplete build is never compared and never NO BASELINE."""
    bad, got = [], {}
    for f in man.get("files") or []:
        p = pathlib.Path(bdir) / f["name"]
        if not p.is_file():
            bad.append("%s (%s) is listed in the manifest but missing" % (f["name"], f.get("role")))
            continue
        b = p.read_bytes()
        if len(b) != f.get("size") or hashlib.sha256(b).hexdigest() != f.get("sha256"):
            bad.append("%s (%s) does not match the manifest's size/sha256" % (f["name"], f.get("role")))
        got.setdefault(f.get("role"), []).append(b)
    if cfg.get("split_even_odd"):
        for role in ("even", "odd"):
            if len(got.get(role, [])) != 1:
                bad.append("%d %s file(s) listed and present, exactly 1 expected (board.json split_even_odd)" % (len(got.get(role, [])), role))
        if not bad and len(got.get("combined", [])) == 1:
            if interleave(got["even"][0], got["odd"][0]) != got["combined"][0]:
                bad.append("the even and odd files do not interleave to the combined image")
    return bad


def interleave(even, odd):
    """even bytes at 0, 2, 4, ...; odd bytes at 1, 3, 5, ...; None when the two lengths differ"""
    if len(even) != len(odd):
        return None
    out = bytearray(2 * len(even))
    out[0::2], out[1::2] = even, odd
    return bytes(out)


def build_all(base, variants, work, jobs):
    res = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        futs = {ex.submit(build_variant, base, v, work, i): v for i, v in enumerate(variants)}
        for f in concurrent.futures.as_completed(futs):
            res[futs[f]["id"]] = f.result()
    return res


# ------------------------------------------------------------------------------------------------ reference set
def safe_name(vid):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", vid)


def excluded_defines(root):
    """the -D names the tests and tools use that are NOT shipped fallbacks (derived by grep of tests/ and tools/ *.py minus the three families): RED/test fixtures such as
    -DATLAS_PB686 / -DATLAS_NEAT (force one board's code onto the other), -DBUG_*, -DATLAS_EXT_PROBE, -DSYMMAP.  They are not variants of the shipped BIOS and stay out of the set."""
    names = set()
    for sub in ("tests", "tools"):
        for f in (pathlib.Path(root) / sub).rglob("*.py"):
            names.update(re.findall(r"-D([A-Z][A-Z0-9_]+)", f.read_text(encoding="utf-8", errors="replace")))
    return sorted(n for n in names if not any(re.fullmatch(rx, n) for _, rx in FAMILIES))


EXCLUDE_WHY = "test-only RED/fixture defines, not shipped fallbacks (K0a review sec. 7); the three real families M15_NO_*, M14_NO_*, NO_F1_* are the whole variant set"


def write_reference(out, rev, sha, variants, res, src_repo):
    out = pathlib.Path(out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    rows = []
    for v in variants:
        r = res[v["id"]]
        row = dict(id=v["id"], board=v["board"], mode=v["mode"], label=v["label"], defs=v["defs"], status=r["status"])
        if v.get("cfg"):
            row["cfg"] = v["cfg"]
        if r["status"] == "built":
            fn = "images/" + safe_name(v["id"]) + ".BIN"
            (out / fn).write_bytes(r["img"])
            os.chmod(out / fn, stat.S_IREAD)      # the reference is immutable: read-only (attrib +R)
            row.update(file=fn, size=len(r["img"]), crc32="%08X" % (zlib.crc32(r["img"]) & 0xFFFFFFFF), sha256=hashlib.sha256(r["img"]).hexdigest(), masked_sha256=masked_sha256(r["img"], r["mask"]), mask=r["mask"], banner=r["banner"])
        else:
            row["why"] = r["why"]
        rows.append(row)
    pop = {}
    for v in variants:
        if v["mode"] == "fallback":
            p = next(p for p, _ in FAMILIES if v["label"].startswith(p))
            pop.setdefault(v["board"], {}).setdefault(p, 0)
            pop[v["board"]][p] += 1
    nv = subprocess.run([toolpaths.nasm(), "-v"], capture_output=True, text=True).stdout.strip()
    man = dict(schema=1, rev=rev, commit=sha, nasm=nv, made=time.strftime("%Y-%m-%d"), src=str(src_repo), tool="tools/m16_identity.py --make-reference",
               fallback_counts_per_board=pop, excluded_test_only_defines=excluded_defines(src_repo), excluded_why=EXCLUDE_WHY,
               mask_note="derived per image from the build listing + version.inc; the lane-balance/checksum pad offsets are listed in each row mask.balance", variants=rows)
    (out / "manifest.json").write_text(json.dumps(man, indent=1) + "\n")
    return man


def load_reference(ref):
    ref = pathlib.Path(ref)
    p = ref / "manifest.json"
    if not p.is_file():
        raise Refused("no reference manifest at %s" % p)
    man = json.loads(p.read_text())
    if not man.get("variants"):
        raise Refused("the reference manifest lists no variants (empty population)")
    return man


def verify_reference(ref, man):
    """the stored side must be intact BEFORE anything is built: every built row's image present with its recorded size, sha256 and crc32.  -> list of problems (any = exit 2)"""
    bad = []
    for r in man["variants"]:
        if r["status"] != "built":
            continue
        p = pathlib.Path(ref) / r["file"]
        if not p.is_file():
            bad.append("%s: image %s missing" % (r["id"], r["file"]))
            continue
        b = p.read_bytes()
        if len(b) != r["size"] or hashlib.sha256(b).hexdigest() != r["sha256"] or "%08X" % (zlib.crc32(b) & 0xFFFFFFFF) != r["crc32"]:
            bad.append("%s: %s does not match the manifest's size/sha256/crc32" % (r["id"], r["file"]))
    return bad


def compare_variant(row, cur, ref_dir):
    """-> (verdict, detail) for one reference row against one fresh build result"""
    if row is None:
        return "DIFFERENT", NOT_IN_REF
    if row["status"] != "built":
        return "COULD-NOT-BUILD", "reference could not build it: " + row.get("why", "")
    if cur["status"] != "built":
        return "COULD-NOT-BUILD", cur["why"]
    ref_img = (pathlib.Path(ref_dir) / row["file"]).read_bytes()
    if hashlib.sha256(ref_img).hexdigest() != row["sha256"]:
        return "COULD-NOT-BUILD", "reference image %s no longer matches its recorded sha256 (reference set damaged)" % row["file"]
    rv = ref_version_of(ref_img)
    cv = cur["mask"].get("version_value")
    if rv is not None and cv is not None and len(cv) != len(rv):      # D228 item 5: a shifted layout says nothing about the code; never a verdict
        return "COULD-NOT-BUILD", "VERSION field %r is not the reference's width (%r): the candidate was not built at the reference's width (ATLAS_IDENTITY_REFVER)" % (cv, rv)
    if rv is not None and cv not in (None, rv) and len(cur["mask"].get("version", [])) != VERSION_SITES:      # D159: the count holds at zero too
        return "DIFFERENT", "%d version location(s) reported, %d expected (VERSION %s vs reference %s)" % (len(cur["mask"].get("version", [])), VERSION_SITES, cv, rv)
    d = diff_offsets(ref_img, row["mask"], cur["img"], cur["mask"], ref_version=rv)
    vex, vbad = version_allowance(ref_img, cur["img"], cur["mask"], rv)
    if d:
        why = "; version contract broken at %s (VERSION %s vs reference %s, %d location(s), %d expected)" % (
            " ".join("%05X" % i for i in vbad[:6]), cur["mask"].get("version_value"), rv, len(cur["mask"].get("version", [])), VERSION_SITES) if vbad else ""
        return "DIFFERENT", "%d byte(s) differ outside the stamp mask, first at %s%s" % (len(d), " ".join("%05X" % i for i in d[:6]), why)
    vs = ", VERSION %s vs reference %s at %d version location(s)" % (cur["mask"].get("version_value"), rv, len(cur["mask"]["version"])) if vex else ""
    return "IDENTICAL", "%d bytes, %d masked%s" % (len(cur["img"]), len(positions(cur["mask"]) | positions(row["mask"]) | vex), vs)


# ------------------------------------------------------------------------------------------------ retired switches (D113)
RETIRED_FILE = "tools/m16_retired.json"


def load_retired(root):
    """root/tools/m16_retired.json -> dict(switches=[...], evidence=path, sha256=hex, ruling=text).  No file = nothing retired.
    D113 (the owner, 2026-10-20) retires M14_NO_* and NO_F1_* fallbacks; their final evidence is the 84/84 M15-to-M16 equivalence report named in the file."""
    p = pathlib.Path(root) / RETIRED_FILE
    if not p.is_file():
        return dict(switches=[], evidence=None, sha256=None, ruling=None)
    d = json.loads(p.read_text())
    sw = d.get("switches")
    if not isinstance(sw, list) or len(set(sw)) != len(sw) or not all(isinstance(s, str) for s in sw):
        raise Refused("%s: 'switches' must be a list of distinct names" % RETIRED_FILE)
    if sw and not (d.get("evidence") and d.get("sha256")):
        raise Refused("%s: a retired switch needs the evidence path and its sha256" % RETIRED_FILE)
    return dict(switches=sw, evidence=d.get("evidence"), sha256=d.get("sha256"), ruling=d.get("ruling"))


def check_retired(ret, present, ref_labels):
    """refuses a retired list that does not match the tree and the reference: a retired switch still in the tree's source, a name with no
    reference variant (a typo would hide nothing, but it is still wrong), or an evidence file whose sha256 changed.  -> one line for the log."""
    sw = set(ret["switches"])
    still = sorted(sw & set(present))
    if still:
        raise Refused("retired switch(es) still in the tree's source: %s (%s)" % (" ".join(still), RETIRED_FILE))
    unknown = sorted(sw - set(ref_labels))
    if unknown:
        raise Refused("retired switch(es) with no variant in the reference set: %s (%s)" % (" ".join(unknown), RETIRED_FILE))
    if not sw:
        return "retired (%s): 0 switches" % RETIRED_FILE
    ev = pathlib.Path(ret["evidence"])
    if ev.is_file():
        h = hashlib.sha256(ev.read_bytes()).hexdigest()
        if h != ret["sha256"]:
            raise Refused("final evidence %s has sha256 %s, %s records %s" % (ev, h, RETIRED_FILE, ret["sha256"]))
        evs = "sha256 verified"
    else:
        evs = "file not present on this machine, sha256 NOT verified"
    return "retired (%s): %d switches, final evidence %s (%s)" % (RETIRED_FILE, len(sw), ret["evidence"], evs)


def retired_at(repo, commit):
    """D228 item 5: the switches RETIRED_FILE already listed at `commit` (the reference's own commit): retired before the reference was made, so they have no
    variant in it.  A missing file at that commit = none.  Used for the M17 tag reference only; m15ref keeps the plain rule."""
    r = subprocess.run(["git", "show", "%s:%s" % (commit, RETIRED_FILE)], cwd=str(repo), capture_output=True, text=True)
    if r.returncode:
        return set()
    try:
        return set(json.loads(r.stdout).get("switches") or [])
    except ValueError:
        raise Refused("%s at %s is not valid JSON" % (RETIRED_FILE, str(commit)[:12]))


def missing_rows(rows, sel, retired, fast, boards):
    """reference rows the current tree does not produce: RETIRED when the row's switch is in the retired list, else DIFFERENT"""
    out = []
    for rid, r in rows.items():
        if rid not in sel and (not fast or r["label"] in FAST_LABELS) and (not boards or r["board"] in boards):
            if r["mode"] == "fallback" and r["label"] in retired:
                out.append((rid, "RETIRED", "switch retired under D113; final evidence in " + RETIRED_FILE))
            else:
                out.append((rid, "DIFFERENT", "variant is in the reference set but not in the current tree"))
    return out


def tag_pin(man, repo, tag=M17_TAG):
    """D228 item 5: None when the reference manifest's commit is the commit of the annotated tag `tag` in repo, else the problem (a refusal, never a pass)"""
    r = subprocess.run(["git", "cat-file", "-t", "refs/tags/" + tag], cwd=str(repo), capture_output=True, text=True)
    if r.returncode or r.stdout.strip() != "tag":
        return "refs/tags/%s is not an annotated tag in %s" % (tag, repo)
    r = subprocess.run(["git", "rev-parse", "--verify", "refs/tags/%s^{commit}" % tag], cwd=str(repo), capture_output=True, text=True)
    sha = r.stdout.strip()
    if r.returncode or not sha:
        return "refs/tags/%s names no commit in %s" % (tag, repo)
    if man.get("commit") != sha:
        return "the reference was made from %s, not from the tag %s (%s)" % (str(man.get("commit"))[:12], tag, sha[:12])
    return None


NEW_BOARDS = "tools/new_boards.json"
NOT_IN_REF = "variant is not in the reference set"
NO_BASELINE = "NO BASELINE"


def new_boards(root):
    """{board: entry} from tools/new_boards.json of the tree at root; {} when the file is absent.  A board listed there that the reference set does not
    contain has no baseline here (NO BASELINE); its own checks are tests/test_newboard_identity.py."""
    p = pathlib.Path(root) / NEW_BOARDS
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise Refused("%s is not JSON: %s" % (NEW_BOARDS, e))
    ents = d.get("boards") if isinstance(d, dict) else None
    if not isinstance(ents, list) or not ents:
        raise Refused("%s: 'boards' must be a non-empty list (an empty population is a refusal)" % NEW_BOARDS)
    out = {}
    for e in ents:
        if not isinstance(e, dict) or not e.get("board") or not e.get("pin") or not e.get("decision"):
            raise Refused("%s: every entry needs board, pin and decision: %r" % (NEW_BOARDS, e))
        if e["board"] in out:
            raise Refused("%s: board %s is listed twice" % (NEW_BOARDS, e["board"]))
        for d in e.get("declared") or []:      # a declared change says which commit, when and why, or it is not a declaration
            if not isinstance(d, dict) or not all(isinstance(d.get(k), str) and d[k].strip() for k in ("commit", "date", "reason")):
                raise Refused("%s: board %s: every 'declared' entry needs commit, date and reason: %r" % (NEW_BOARDS, e["board"], d))
        out[e["board"]] = e
    return out


def pin_of(e):
    """the commit a listed board is compared with today: its newest declared commit, or its first pin when nothing was declared since"""
    return ([d["commit"] for d in e.get("declared") or []] or [e["pin"]])[-1]


def declared_lines(nb, boards=None):
    """one line per declared change of the listed boards (all of them, or those in `boards`), for a tool's output: a declared change is never silent"""
    out = []
    for b, e in sorted(nb.items()):
        ds = e.get("declared") or []
        if boards is not None and b not in boards:
            continue
        for i, d in enumerate(ds):
            out.append("DECLARED CHANGE %s %d of %d: its bytes changed at commit %s (%s), compared since then with %s, before that with %s: %s" % (
                b, i + 1, len(ds), d["commit"], d["date"], d["commit"], ds[i - 1]["commit"] if i else e["pin"], d["reason"]))
    return out


def no_baseline_boards(nb, ref_boards):
    """the listed boards that have NO row in the reference set.  A listed board the set does contain has a baseline and is compared like any other."""
    return {b for b in nb if b not in set(ref_boards)}


def judge_variant(v, row, cur, ref_dir, nobase, nb):
    """-> (verdict, detail) for one variant of the tree.  NO BASELINE only for a variant with no reference row, of a board in `nobase`, that built
    (build_variant has then checked every file of its manifest); everything else is compare_variant's verdict, so a build error stays COULD-NOT-BUILD and
    a variant missing from a set that has the board stays DIFFERENT."""
    if row is None and v["board"] in nobase:
        if cur["status"] != "built":
            return "COULD-NOT-BUILD", "%s (a board with no baseline must still build)" % cur["why"]
        e = nb[v["board"]]
        return NO_BASELINE, "board %s has no row in this reference set and is listed in %s: built, %d bytes, sha256 %s; not compared here, not counted as identical (its pin %s, %d declared change(s) since its first pin %s: tests/test_newboard_identity.py)" % (
            v["board"], NEW_BOARDS, len(cur["img"]), hashlib.sha256(cur["img"]).hexdigest(), pin_of(e), len(e.get("declared") or []), e["pin"])
    return compare_variant(row, cur, ref_dir)


def listed_but_absent(nb, tree_boards, boards):
    """a board tools/new_boards.json lists that the tree does not have (and that --board did not leave out) is a difference, not a silence"""
    return [(b + ":*", "DIFFERENT", "board %s is listed in %s but the tree has no boards/%s/board.json" % (b, NEW_BOARDS, b))
            for b in sorted(nb) if b not in tree_boards and (not boards or b in boards)]


def check(ref, base, work, fast, jobs, boards=None, log=print, config="auto"):
    """-> (exit code, [(id, verdict, detail)]); RETIRED and NO BASELINE rows are listed but are neither identical nor different"""
    man = load_reference(ref)
    bad = verify_reference(ref, man)
    if bad:
        raise Refused("reference set damaged, nothing built: " + "; ".join(bad[:10]))
    if config == "m17":
        pin = tag_pin(man, base)
        if pin:
            raise Refused("--config m17: " + pin)
    log("reference: commit %s, %s, made %s, manifest sha256 %s" % (man["commit"][:7], man["nasm"], man["made"], hashlib.sha256((pathlib.Path(ref) / "manifest.json").read_bytes()).hexdigest()))
    ret = load_retired(base)
    present = [n for names in switch_names(base).values() for n in names]
    prior = retired_at(base, man["commit"])      # retired before the reference was made (its own commit already lists them), so absent from it.  D228 item 5 gave the
    #                                              M17 tag reference this rule; any reference made from a commit of this repository now has it (a public clone has no
    #                                              other kind).  68be871, the M15 set's commit, lists none, so for that set this is the plain rule as before.
    log(check_retired(ret, present, {r["label"] for r in man["variants"] if r["mode"] == "fallback"} | prior))
    variants = derive_variants(base, fast=fast, boards=boards, config=config, refver=ref_field(man))
    cfg = variants[0].get("cfg") or []
    if cfg:      # printed only when the tree has an M16 configuration: on an M16 tree the output is as before
        log("configuration: %s, %d switch(es) defined in every variant (tools/m17cfg.py): %s" % ("M17 configuration (every M18_NO_*)" if config == "m17" else "M16 configuration", len(cfg), " ".join(cfg)))
    rows = {r["id"]: r for r in man["variants"]}
    sel = {v["id"] for v in variants}
    res = build_all(base, variants, work, jobs)
    out = []
    nb = new_boards(base)
    nobase = no_baseline_boards(nb, {r["board"] for r in man["variants"]})
    for v in variants:
        verdict, detail = judge_variant(v, rows.get(v["id"]), res[v["id"]], ref, nobase, nb)
        out.append((v["id"], verdict, detail))
    out += missing_rows(rows, sel, set(ret["switches"]), fast, boards)   # a reference variant the tree no longer produces is a difference unless retired
    out += listed_but_absent(nb, {v["board"] for v in variants}, boards)
    for vid, verdict, detail in out:
        log("%-16s %-22s %s" % (verdict, vid, detail))
    n = sum(1 for _, v, _ in out if v == "IDENTICAL")
    nr = sum(1 for _, v, _ in out if v == "RETIRED")
    nbt = {}
    for vid, v, _ in out:
        if v == NO_BASELINE:
            nbt[vid.split(":")[0]] = nbt.get(vid.split(":")[0], 0) + 1
    nn = sum(nbt.values())
    compared = len(out) - nr - nn
    log("%d of %d identical; %d reference variant(s) RETIRED in this selection" % (n, compared, nr))
    if nn:
        log("%d variant(s) NO BASELINE (%s): built, not compared, not counted in the line above" % (nn, ", ".join("%s %d" % kv for kv in sorted(nbt.items()))))
        for line in declared_lines(nb, set(nbt)):
            log(line)
    if any(v == "DIFFERENT" for _, v, _ in out):
        return 1, out
    if any(v == "COULD-NOT-BUILD" for _, v, _ in out) or not out:
        return 2, out
    if not compared:
        log("COULD NOT RUN: no variant was compared with the reference set (NO BASELINE is not a pass)")
        return 2, out
    return 0, out


def main(argv=None):
    ap = argparse.ArgumentParser(description="M16 identity checker: does this tree build the M15 images?")
    ap.add_argument("--fast", action="store_true", help="only the development and release images of each board")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--rev", default=None, help="the commit of --src to build (default: the working tree of --src, uncommitted changes included, via tools/treesnap.py)")
    ap.add_argument("--src", default=str(ROOT), help="the repository to build from (default: this one)")
    ap.add_argument("--ref", default=None, help="the reference set (default: %s; with --config m17: %s)" % (DEFAULT_REF, M17_REF))
    ap.add_argument("--board", action="append")
    ap.add_argument("--work", default=None)
    ap.add_argument("--keep", action="store_true", help="keep the work directory")
    ap.add_argument("--make-reference", action="store_true")
    ap.add_argument("--config", choices=("auto", "default", "m16", "m17"), default="auto", help="auto (default): the M16 configuration of a tree with M17_NO_* switches, else the tree as it is; default: never add them; m16: require them; m17: every M18_NO_* only, against the M17 tag reference (D228)")
    ap.add_argument("--out", default=None, help="with --make-reference: the reference set directory")
    a = ap.parse_args(argv)
    if a.ref is None:
        a.ref = M17_REF if a.config == "m17" else DEFAULT_REF
    try:
        if not pathlib.Path(toolpaths.nasm()).is_file():
            raise Refused("NASM not found at %s" % toolpaths.nasm())
        wbase = a.work or os.environ.get("M16_WORK") or tempfile.gettempdir()
        pathlib.Path(wbase).mkdir(parents=True, exist_ok=True)
        work = tempfile.mkdtemp(prefix="m16i", dir=wbase)
    except (Refused, OSError) as e:
        print("COULD NOT RUN:", e)
        return 2
    try:
        if a.make_reference:
            if not a.out:
                print("COULD NOT RUN: --make-reference needs --out")
                return 2
            base, sha = make_base(a.src, a.rev or "HEAD", work)
            variants = derive_variants(base, fast=a.fast, boards=a.board, config=a.config)
            res = build_all(base, variants, work, a.jobs)
            man = write_reference(a.out, a.rev or "HEAD", sha, variants, res, a.src)
            built = sum(1 for r in man["variants"] if r["status"] == "built")
            for r in man["variants"]:
                if r["status"] != "built":
                    print("COULD-NOT-BUILD %s: %s" % (r["id"], r["why"]))
            print("reference set: %d of %d variants built from %s, written to %s" % (built, len(man["variants"]), sha, a.out))
            return 0 if built == len(man["variants"]) else 2
        rev, what = a.rev, a.rev
        if rev is None:
            rev, was_dirty = treesnap.snapshot(a.src)
            what = "working tree snapshot, uncommitted changes included" if was_dirty else "HEAD, clean tree"
        base, sha = make_base(a.src, rev, work)
        print("tree %s (%s), reference %s" % (sha[:7], what, a.ref))
        code, _ = check(a.ref, base, work, a.fast, a.jobs, a.board, config=a.config)
        return code
    except Refused as e:
        print("COULD NOT RUN:", e)
        return 2
    finally:
        if not a.keep:
            try:
                _rmtree(work)
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
