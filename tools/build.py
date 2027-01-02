#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Build a board image: python tools/build.py boards/<name>  ->  build/<name>/<output> (+ .even/.odd if board.json asks).
Assembles with NASM 3.02 (explicit path, not PATH; ATLAS_NASM can name another full path), checks size, patches the last byte so the byte sum is 0 mod 256."""
import json, subprocess, sys, pathlib, datetime

VERSION = "0.95"     # the one version number (D426): 0.91, 0.92 and so on to 1.0. One number is one release; never reuse one. The boot screen shows "Atlas 286 BIOS v0.91"; a test build adds "-test" and its commit: "v0.95-test (ea94571)"
IDENT_TEXT = "M18"     # the text a build carries in identity test mode (ATLAS_IDENTITY_REFVER, tools/m16_identity.py) when VERSION is longer than the reference's 3-character "M15"/"M17" field
root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "tools"))
import os, re, hashlib, shutil, relcheck, toolpaths
if not re.fullmatch(r"\d+\.\d+", VERSION) and not os.environ.get("ATLAS_IDENTITY_REFVER"):      # the identity tests set an old-style VERSION in their clones
    sys.exit("BUILD REFUSED: VERSION %r is not a plain number such as 0.91 (D426)" % VERSION)
_refver = os.environ.get("ATLAS_IDENTITY_REFVER")      # D228 item 5: tools/m16_identity.py builds at its reference's VERSION width (m15ref "M15", the M17 tag "M17"), so the D159 allowance compares the version locations
if _refver is not None:
    if os.environ.get("ATLAS_NASMENV_TESTMODE") != "1" and os.environ.get("ATLAS_STAMP_PLAIN") != "1":      # D231 item 1: also beside ATLAS_STAMP_PLAIN (test_m15_a1, test_m15_b3, switchmatrix ident), a test knob verify-build refuses
        sys.exit("BUILD REFUSED: ATLAS_IDENTITY_REFVER is set without ATLAS_NASMENV_TESTMODE=1 or ATLAS_STAMP_PLAIN=1: only tools/m16_identity.py (D228 item 5) and the stamp-neutral byte compares (D231 item 1) set it, and tools/verify-build.py refuses a build made either way (D132, M15 STAMP)")
    _t = VERSION.rstrip() if len(VERSION.rstrip()) <= len(_refver) else IDENT_TEXT      # a short VERSION (the identity tests' own "M17" clones) is carried as it is; a longer one is replaced by IDENT_TEXT
    if not _refver or len(_t) > len(_refver):
        sys.exit("BUILD REFUSED: VERSION %r does not fit the reference's %d-character field %r (ATLAS_IDENTITY_REFVER)" % (_t, len(_refver), _refver))
    VERSION = _t.ljust(len(_refver))
_oldbanner = not re.fullmatch(r"\d+\.\d+", VERSION)      # only an identity build against a reference from before 0.91: it carries that reference's banner form, so the bytes can be compared
_VNAME = VERSION.rstrip()
NASM = toolpaths.nasm()      # M14 T8: ATLAS_NASM overrides the default C:\Program Files\NASM\nasm.exe (tools/toolpaths.py)
# M12 (D46): `python tools/build.py boards/<name> [--release]`.  No flag = DEVELOPMENT build (monitor default On).  --release = RELEASE build (monitor default Off, D37):
# it refuses (exit 1, nothing written) on a dirty tree or any define/test switch, stamps the version alone, writes its files to build/<name>/release/ under fixed names (D426), and re-derives
# mode / stamp / CMOS default / help text from the finished image before it writes the manifest.  ATLAS_NASM_DEFS=... (tests, RED/A-B builds) = FIXTURE mode, unchanged.
# MKBUILD_BUG=<name[,name]> (tests only) switches one guard or one correct step off so the tests can show each guard can fail:
#   walldate (release takes today instead of the commit date), datelit (BIOS date keeps the old typed literal), dirty (tree check), defs (define/env check), consistency (post-build re-derivation), manifestmark (manifest step's marker check),
#   testname (a test-mode build takes the release names instead of TESTONLY-), namespace (the check of that before anything is written is off), stampmark (a release gets a test stamp), namecommit / oldname (D426 file names: the RELEASE-<version>-<commit>- form from before 0.91, CANDIDATE-NOT-BURNED kept), manifestcommit, nasmdev / helpdev / devdefs (assembler / help generator / both get DEVELOPMENT defaults in a release build), manifestmode (manifest says development)
#   M15 STAMP (review M-5, m-10), each a RED for tests/test_m15_stamp.py: fbtokens (the banner omits the -DM15_NO_* names), fbname (a fallback takes the FULL file names), fbdate (a fallback takes today's date, not the FULL build's),
#   fbguard (a fixture-mode fallback skips the consistency guard again), banner79 (the 79-column banner check is off outside release)
#   M18 SV-19, a RED for tests/test_m15_stamp.py ST7: ibmdate (a build date that gives the BIOS date 01/10/84 is accepted)
#   M15 tools11 (TOOL-PATH-1), each a RED for tests/test_m15_pathlen.py: pathlen (the MAX_PATH preflight is off), inject_present (one image removed after the final rename),
#   stalegen (a build no longer removes the previous build's listing.txt / symbols.map at its start nor after its failure: tests/test_m15_symmap.py M5-M7)
_args = [a for a in sys.argv[1:] if not a.startswith("--")]
_flags = [a for a in sys.argv[1:] if a.startswith("--")]
def _boards():      # UX-T-20: the board directories that have a board.json, derived (never typed)
    return sorted(p.name for p in (root / "boards").iterdir() if (p / "board.json").is_file()) if (root / "boards").is_dir() else []
_USAGE = "usage: python tools/build.py boards/<name> [--release]"
if "--help" in _flags or "-h" in sys.argv[1:]:      # UX-T-20: asking for help is not an error
    print(_USAGE + "   (boards: %s; no flag = development build, --release = release build; output in build/<name>/)" % ", ".join(_boards()))
    sys.exit(0)
if len(_args) != 1 or any(f != "--release" for f in _flags):
    sys.exit(_USAGE)
RELEASE = "--release" in _flags
if not (root / _args[0] / "board.json").is_file():      # UX-T-20: a wrong board name is a refusal that lists the boards, not a traceback
    sys.exit("BUILD REFUSED: %s has no board.json. Boards here: %s" % (root / _args[0], ", ".join(_boards()) or "(none)"))
if not pathlib.Path(NASM).is_file():       # M14 T8: a wrong ATLAS_NASM (or a missing default) stops here, loudly, before anything is written
    sys.exit("BUILD REFUSED: NASM not found at %s (set ATLAS_NASM to the full path of nasm.exe, NASM 3.02)" % NASM)
BUGS = set(filter(None, os.environ.get("MKBUILD_BUG", "").split(",")))
def _bug(n): return n in BUGS
board = root / _args[0]
cfg = json.loads((board / "board.json").read_text())
gen_dir = root / "build" / cfg["name"]
out_dir = gen_dir / "release" if RELEASE else gen_dir      # D426: a release file has the same name in every release, so it gets a folder of its own beside the development files
_defs = os.environ.get("ATLAS_NASM_DEFS", "").split()
_knobs = relcheck.test_knobs()      # F3: derived from the sources, never typed
_testenv = [k for k in _knobs if os.environ.get(k) and k != "MKBUILD_BUG"]
_nasmenv = os.environ.get("NASMENV")      # D124-F1: NASM reads NASMENV on every run, outside the pinned build inputs; a release refuses a non-empty one (empty or absent is allowed)
_nasmenv_tm = os.environ.get("ATLAS_NASMENV_TESTMODE") == "1"   # D132 (the owner, 2026-10-23): the one exemption, set only by tools/m16_identity.py since D134 (2026-10-23; before it, also by tools/mutscore.py, which now gives a release-capable suite no NASMENV); such a release records NASMENV in its manifest and tools/verify-build.py refuses it.  Not a generic test knob (relcheck.test_knobs).  Non-release builds: NASMENV neither refused nor recorded (declared policy, D124-F1)
_testmode = os.environ.get("MKBUILD_TESTMODE") == "1"     # F3: the one explicit, recorded test-only mode under which MKBUILD_BUG may touch a --release build (the test suite's RED builder); the manifest records it and the verifier refuses any such release
MODE = "release" if RELEASE else ("fixture" if (_defs or _testenv) else "development")
def _git(*a):
    r = subprocess.run(["git", *a], cwd=root, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""
_headfull = _git("rev-parse", "--verify", "--quiet", "HEAD^{commit}")
_head = relcheck.head7(root) or "nogit"      # D248 (the owner's AR-66, 2026-10-30): the first 7 characters of the full hash, whatever git's abbreviation would say.  D246 pinned
                                             # `--short=7` (the automatic width grew to 8 at 16,384 objects and moved every string after the banner); D247 refused a build when
                                             # `--short=7` answered longer; D248 removed that refusal on the owner's word: it tested the repository, not the commit (test_m18_version V8')
_dirty = bool(_git("status", "--porcelain", "--", "src", "boards", "tools"))
_dirty_rel = bool(_git("status", "--porcelain", "--", "src", "boards", "tools", "tests"))
if RELEASE:       # ---- release refusals: all BEFORE anything is written
    _why = []
    if _head == "nogit" and not _bug("dirty"): _why.append("no git commit: a release names the commit it was built from")
    if _dirty_rel and not _bug("dirty"): _why.append("uncommitted changes in src/boards/tools/tests (git status --porcelain)")
    if os.environ.get("MKBUILD_BUG") and not _testmode:
        _why.append("test-only environment variable MKBUILD_BUG is set (a release takes no test knob; the suite's RED builder needs MKBUILD_TESTMODE=1)")
    if _testmode and not os.environ.get("MKBUILD_BUG"):
        _why.append("MKBUILD_TESTMODE=1 without MKBUILD_BUG: test mode is only for the RED builder")
    if not _bug("defs"):
        for d in _defs:
            _why.append("%s define %s in ATLAS_NASM_DEFS (a release takes no defines; --release sets the only one)" % ("diagnostic/RED" if d.startswith(("-DBUG_", "-DNO_")) else "test-only/other", d))
        for k in _testenv: _why.append("test-only environment variable %s is set" % k)
    if _nasmenv and not _nasmenv_tm:      # D124-F1: fail closed; the variable is never cleared and the build never goes on
        _why.append("Release build refused: NASMENV is set (%r): NASM reads it on every run, so it can change the image outside the pinned build inputs (D124-F1); unset it" % _nasmenv)
    if _nasmenv_tm and not _nasmenv:
        _why.append("ATLAS_NASMENV_TESTMODE=1 without NASMENV: the D132 exemption is only for a caller that sets NASMENV")
    _nv = subprocess.run([NASM, "-v"], capture_output=True, text=True).stdout
    if "version 3.02" not in _nv: _why.append("NASM at %s says %r: a release is built with NASM 3.02 only" % (NASM, _nv.strip()[:60]))
    if _why:
        sys.exit("RELEASE REFUSED, nothing written:\n  " + "\n  ".join(_why))
_nasm_defs = (["-DRELEASE_BUILD"] if RELEASE and not (_bug("nasmdev") or _bug("devdefs")) else []) + ([] if RELEASE and not _bug("defs") else _defs)
_help_defs = (["-DRELEASE_BUILD"] if RELEASE and not (_bug("helpdev") or _bug("devdefs")) else []) + ([] if RELEASE and not _bug("defs") else _defs)
_commit = _head + ("+" if _dirty else "")
try:      # M9g/A3, M15 STAMP: an A/B, fallback or RED image names its switches in the banner (a candidate defines none): NO_, BUG_ and every M15_ define (M15_NO_x is written NO_x, tools/relcheck.py stamp_tokens)
    _toks = relcheck.stamp_tokens(_defs)
except relcheck.Refused as e:
    sys.exit("BUILD REFUSED: " + str(e))
_plain = os.environ.get("ATLAS_STAMP_PLAIN") == "1"      # tests only (byte-identity compares against an image whose banner names no switch): the banner omits the define names.  Derived as a test knob: it makes the build a fixture and a release refuses it
if _bug("fbtokens"): _toks = [t for t in _toks if not t.startswith("NO_")]
_var = "" if _plain else ' '.join(_toks)
_fbtag = "" if RELEASE else relcheck.fallback_tag(_defs)      # M15 STAMP: non-empty = a FALLBACK build (some -DM15_NO_* define); it gets its own file names, the FULL build's date and the consistency guard in every mode
_commit += (' ' + _var) if _var else ''
_rel = (not RELEASE) and '-DRELEASE_BUILD' in _defs   # M11b (D37), fixtures only: ATLAS_NASM_DEFS=-DRELEASE_BUILD gives release DEFAULTS and the lowercase stamp token `release`; it is a FIXTURE, never a release
_commit += ' release' if _rel else ''
if _plain and _rel and not _oldbanner: _commit = ''      # the release layout with a map (tools/romlint.py): a release banner names no commit, and one here would shift every byte after it
if RELEASE and not _bug("stampmark"):
    _commit = (_commit + ' ' + relcheck.RELEASE_MARK) if _oldbanner else '' if _commit == _head else _commit     # D426: a release banner is the version and nothing else; only `--release` leaves out "test <commit>". A '+' or a switch (possible only with a guard off) keeps it a test banner
# M9c: ATLAS_BUILD_DATE pins the stamp date.  D53: a RELEASE never reads the wall clock: its date is ATLAS_BUILD_DATE if given, else the COMMIT date (git show -s --format=%cs HEAD);
# development/fixture builds default to today as before.  The same date goes into the stamp, the BIOS date at F000:FFF5 (MM/DD/YY) and the manifest.
_pin = os.environ.get('ATLAS_BUILD_DATE')
_cdate = _git("show", "-s", "--format=%cs", "HEAD")
_fb_date, _fb_src = None, None
if _fbtag and not _pin and not _bug("fbdate"):     # M15 STAMP (M-5): a fallback takes the date of the FULL build of the same commit (its manifest), else the commit date; never the wall clock, so a fallback rebuilt on another day keeps its package hashes
    try:
        _fj = json.loads((gen_dir / (pathlib.Path(cfg["output"]).stem + ".manifest.json")).read_text())
        if _fj.get("commit") == _head and re.fullmatch(r"\d{4}-\d\d-\d\d", str(_fj.get("date"))): _fb_date, _fb_src = _fj["date"], "full-manifest"
    except (OSError, ValueError): pass
    if not _fb_date: _fb_date, _fb_src = (_git("show", "-s", "--format=%cs", "HEAD") or None), "commit"
    if not _fb_date:
        sys.exit("BUILD REFUSED: a fallback build takes the FULL build's date (its manifest, or the commit date) and has neither: build the FULL image first, or set ATLAS_BUILD_DATE")
_date_source = "ATLAS_BUILD_DATE" if _pin else ("commit" if RELEASE else (_fb_src or "today"))
_date = _pin or _fb_date or (_cdate if RELEASE and not _bug("walldate") else f"{datetime.date.today():%Y-%m-%d}")
if RELEASE and not _pin and not _cdate:
    sys.exit("RELEASE REFUSED, nothing written: no commit date and no ATLAS_BUILD_DATE; a release does not take the wall clock")
if not re.fullmatch(r"(19[89]\d|20[0-7]\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", _date):
    sys.exit("BUILD REFUSED: build date %r is not YYYY-MM-DD in 1980-2079" % _date)
_bdate = "10/04/26" if _bug("datelit") else "%s/%s/%s" % (_date[5:7], _date[8:10], _date[2:4])
if _bdate == "01/10/84" and not _bug("ibmdate"):      # M18 SV-19 (D176): 01/10/84 is the original IBM AT BIOS date, and MS-DOS installs an INT 13h patch when it sees it
    sys.exit("BUILD REFUSED: build date %s gives the BIOS date 01/10/84 at F000:FFF5, the original IBM AT date (MS-DOS patches INT 13h for it)" % _date)
_postwords = "-DM19_NO_POSTWORDS" not in _defs + os.environ.get("NASMENV", "").split()      # 0.95: the banner of a test build reads "v0.95-test (commit)"
_stamp = f"{VERSION} ({_date} {_commit})" if _oldbanner else f"v{VERSION}" + ((f"-test ({_commit})" if _postwords else f" test {_commit}") if _commit else "")
_btext = ("Atlas 286 (universal) " if _oldbanner else "Atlas 286 BIOS ") + _stamp
if len(_btext) > relcheck.BANNER_MAX and not _bug("banner79"):     # M15 STAMP (m-10): the POST screen is 80 wide; checked in EVERY mode, before anything is written (release also re-checks it from the image below)
    sys.exit("BUILD REFUSED: the banner %r is %d characters, the POST screen allows %d (too many switches in the stamp: %s)" % (_btext, len(_btext), relcheck.BANNER_MAX, _var))
_NS = "TESTONLY" if (RELEASE and _testmode and not _bug("testname")) else ""     # a test-mode build (a fixture) writes TESTONLY-<version>-<commit>-... (testname = RED: it takes the release names)
def _rname(n):     # D426: a release file has the board or role name, the same in every release (ATLAS286-PB686-U41-LOW-EVEN.BIN)
    n = n if _bug("oldname") else relcheck.release_name(n)      # oldname (RED): CANDIDATE-NOT-BURNED stays in a release name
    if _bug("namecommit"): n = "RELEASE-%s-%s-%s" % (_VNAME, _head, n)      # RED: the form before 0.91
    return "%s-%s-%s-%s" % (_NS, _VNAME, _head, n) if _NS else n
_use_rname = RELEASE
def _fbn(n):      # M15 STAMP (M-5): a fallback build writes `<stem>-FALLBACK-M15-NO-<groups><suffix>`, never the FULL names (fbname = RED: it does)
    return relcheck.output_name(n, _defs) if _fbtag and not _bug("fbname") else n
_outname = _rname(cfg["output"]) if _use_rname else _fbn(cfg["output"])
if RELEASE and _testmode and not _outname.startswith(relcheck.TEST_PREFIX + "-") and not _bug("namespace"):     # the release names belong to a genuine --release alone
    sys.exit("BUILD REFUSED: test-mode build would write %s; the release names are reserved for --release" % _outname)
_split = bool(cfg.get("split_even_odd"))
def _nm(key, default):
    n = cfg.get(key, default)
    return _rname(n) if _use_rname else _fbn(n)
_evn, _odn = (_nm("even_name", cfg["output"] + ".even"), _nm("odd_name", cfg["output"] + ".odd")) if _split else (None, None)
_lstn = "listing-release.txt" if RELEASE else "listing.txt"
_stage = out_dir / (relcheck.STAGE_FMT % os.getpid())
# M15 tools11 (TOOL-PATH-1): PATH PREFLIGHT, before any tool runs and before anything is written or removed.  Every path this build opens or creates (sources, generated
# includes, stage, images, manifest, listing, map: relcheck.build_paths) must fit Windows MAX_PATH: Python here is long-path aware, NASM and the image consumers are not, and a
# deep folder made NASM fail half way ('unable to open output file').  pathlen (RED, tests only) switches the preflight off.
_pp = relcheck.path_problems(*relcheck.build_paths(root, cfg, [_outname] + ([_evn, _odn] if _split else []), _lstn, stage=_stage.name, release=RELEASE))
if _pp and not _bug("pathlen"):
    sys.exit("BUILD REFUSED: path too long for this build (Windows MAX_PATH; NASM and the image tools are not long-path aware); nothing was written. "
             "Build from a shorter directory.\n  " + "\n  ".join(_pp[:5]) + ("\n  ... %d more" % (len(_pp) - 5) if len(_pp) > 5 else ""))
out_dir.mkdir(parents=True, exist_ok=True)
out = out_dir / _outname
_manifest = out_dir / (pathlib.Path(_outname).stem + ".manifest.json")
_manifest.unlink(missing_ok=True)      # a manifest never outlives the images it describes
# M15 tools11 (stale generated artefacts): the listing and the symbol map are removed at the START of every build, in every mode, before any generator or the assembler runs.
# The listing used to be removed only before a release, and the map only after a SUCCESSFUL non-SYMMAP build, so a failed build left the previous build's listing.txt /
# symbols.map beside no image, looking current.  The map is written by NASM straight to the path the board's `[map]` directive names (boards/, not ours to change), so it
# cannot be staged; a failed build also removes the map its own NASM run may have written (end of this file).  stalegen (RED, tests only) switches both off.
_gen = [] if _bug("stalegen") else [gen_dir / _lstn] + relcheck.map_paths(root, cfg)
for _f in _gen: _f.unlink(missing_ok=True)
(root / "build" / "version.inc").write_text(f"%define ATLAS_VERSION '{VERSION}'" + "\n" + (("%define ATLAS_OLD_BANNER\n" + f"%define ATLAS_BUILD '{_date} {_commit}'\n") if _oldbanner else f"%define ATLAS_BUILD '{_commit}'\n" if _commit else "") + f"%define ATLAS_BIOS_DATE '{_bdate}'" + "\n")
_f = subprocess.run([sys.executable, str(root / "tools" / "c1" / "mkfont.py"), str(root / "src" / "core" / "font" / "font8x8.txt"), str(root / "build" / "font8x8.inc")], capture_output=True, text=True)   # C1: the generated font table, regenerated from its source on EVERY build (never committed)
if _f.returncode:
    sys.exit(_f.stdout + _f.stderr)
_hf = __import__('os').environ.get('ATLAS_HELP_FILE')    # M11b: tests only, a RED build whose help text differs from src/setup/help.txt
_h = subprocess.run([sys.executable, str(root / "tools" / "mkhelp.py"), "--board", cfg["name"], "--out", str(gen_dir / "help.inc"), *(["--help-file", _hf] if _hf else [])], capture_output=True, text=True,
                   env=dict(os.environ, ATLAS_NASM_DEFS=" ".join(_help_defs)))   # M11/D31: Setup help tables, regenerated from src/setup/help.txt on EVERY build; a missing/over-long/non-ASCII/duplicate record stops the build
sys.stdout.write(_h.stdout + _h.stderr)
if _h.returncode:
    sys.exit(_h.returncode)
# M14 (T6R): NOTHING final-named exists until every check has passed.  The assembler, the balance, the split and the manifest all work in out_dir/.stage-<pid>/ (the final file names inside it, so the independent
# verifier can judge the exact bytes that will be renamed); the stage is renamed into out_dir as the LAST act, images and listing first and the manifest last, and removed on any exit.  Every check is an explicit
# failure (sys.exit, non-zero), never an `assert`: `python -O` strips asserts.  MKBUILD_BUG=inject_<stage> (tests only) fails the build at one stage:
#   asm, length, checksum, lane, split, manifest, final   - each must leave no final-named file.
ev = out_dir / _evn if _split else None
od = out_dir / _odn if _split else None
_files = [out] + ([ev, od] if _split else [])
for _f in _files + [_manifest] + ([gen_dir / _lstn] if RELEASE else []) + _gen:
    _f.unlink(missing_ok=True)       # no stale final-named file can survive a failed build
def _inject(stage):
    if _bug("inject_" + stage):
        sys.exit("BUILD REFUSED (%s): failure injected at stage '%s' (MKBUILD_BUG=inject_%s); no final-named file was written" % (MODE, stage, stage))
def _need(ok, msg):
    if not ok:
        sys.exit("BUILD REFUSED (%s): %s" % (MODE, msg))
def _refuse(msg):
    sys.exit("BUILD REFUSED (%s), release/candidate files removed:\n  %s" % (MODE, msg))
def _sums_bad(img, lanes):
    """names of the zero-mod-256 sums that fail (explicit, recomputed here; tools/verify-build.py recomputes them again on its own)"""
    bad = []
    if sum(img) % 256: bad.append("whole image")
    if lanes:
        if sum(img[:0x8000]) % 256: bad.append("low half 0000-7FFF")
        if sum(img[0x8000:]) % 256: bad.append("high half 8000-FFFF")
    return bad
def _lanes_bad(img):
    bad = []
    if sum(img[0::2]) % 256: bad.append("even lane")
    if sum(img[1::2]) % 256: bad.append("odd lane")
    for a in (0, 0x8000):
        if sum(img[a:a + 0x8000:2]) % 256: bad.append("even lane, half %04X" % a)
        if sum(img[a + 1:a + 0x8000:2]) % 256: bad.append("odd lane, half %04X" % a)
    return bad
def _build():
    s_out = _stage / _outname
    s_lst = _stage / _lstn
    r = subprocess.run([NASM, *_nasm_defs, "-f", "bin", "-I", str(root) + "/", "-o", str(s_out), "-l", str(s_lst),
                        str(root / cfg["top"])], cwd=root, capture_output=True, text=True)
    sys.stdout.write(r.stdout + r.stderr)
    if r.returncode:
        sys.stderr.write("BUILD FAILED (%s): NASM exited %d; the first error is above; no image was written\n" % (MODE, r.returncode))      # UX-T-19: every other failure here says BUILD REFUSED/FAILED; the exit code is unchanged
        sys.exit(r.returncode)
    _inject("asm")
    _need(s_out.is_file(), "the assembler reported success but wrote no image")
    img = bytearray(s_out.read_bytes())
    _need(len(img) == cfg["image_bytes"], "image is %d bytes, board wants %d" % (len(img), cfg["image_bytes"]))
    _inject("length")
    lanes = cfg.get("balance") == "lanes"
    if lanes:
        # PB686: POST sums linear 8000h-FFFFh (PB686-HARDWARE 6.5) and the original sums to 0 every other way too, so make every
        # quadrant (low/high half x even/odd lane) sum to 0: whole image, both linear halves, both chips, both chip halves. M13: tools/relcheck.balance_lanes
        # (a pad must lie in FREE space: M12 overwrote a code byte FFh at a pad address).
        try:
            for _want, _pad in relcheck.balance_lanes(img):
                if _pad != _want:
                    print("balance pad %04X is in use: using %04X (same quadrant)" % (_want, _pad))
        except relcheck.Refused as e:
            _need(False, "lane balance: %s" % e)
    else:
        img[-1] = 0
        img[-1] = (-sum(img)) & 0xFF
    _b = _sums_bad(img, lanes)
    _need(not _b, "byte sum not 0 mod 256: %s" % ", ".join(_b))
    _inject("checksum")
    if lanes:
        _b = _lanes_bad(img)
        _need(not _b, "lane sum not 0 mod 256: %s" % ", ".join(_b))
    _inject("lane")
    s_out.write_bytes(img)
    s_files = [s_out]
    if _split:
        s_ev, s_od = _stage / _evn, _stage / _odn
        s_ev.write_bytes(bytes(img[0::2]))
        s_od.write_bytes(bytes(img[1::2]))
        _reform = bytearray(len(img)); _reform[0::2] = s_ev.read_bytes(); _reform[1::2] = s_od.read_bytes()
        _need(_reform == img, "even/odd halves do not re-form the image")
        print(f"split OK: {_evn} + {_odn} re-form the image")
        s_files += [s_ev, s_od]
    _inject("split")
    # ---- M12 (D46): the consistency guard and the manifest (every build writes one; a release writes it only if the image proves to be what it says)
    _d, _derr = None, None
    try:
        _d = relcheck.derive(bytes(img), cfg["name"], root)
    except relcheck.Refused as e:
        _derr = str(e)
    _guard = MODE in ("release", "development") or (bool(_fbtag) and not _bug("fbguard"))      # M15 STAMP (M-5): a fixture-mode fallback (every fallback is one) used to skip the guard
    if _guard and not _bug("consistency"):
        if _derr:
            _refuse("cannot derive the image's identity: " + _derr)
        _pr = relcheck.image_problems(_d, MODE)
        if _d["stamp"]["text"] != _stamp: _pr.append("stamp in the image %r differs from the stamp this build meant to write %r" % (_d["stamp"]["text"], _stamp))
        _pr += relcheck.name_problems([f.name for f in _files] + [_manifest.name], MODE, _d["stamp"], _head, prefix="TESTONLY" if _testmode else None)
        _bwant = "%s/%s/%s" % (_date[5:7], _date[8:10], _date[2:4])
        if _d["bios_date"] != _bwant: _pr.append("BIOS date at F000:FFF5 is %r, the build date %s gives %r" % (_d["bios_date"], _date, _bwant))
        if MODE == "release" and _date_source == "commit" and _date != _cdate: _pr.append("release date %s is not the commit date %s" % (_date, _cdate))
        if _d["stamp"]["banner_len"] > relcheck.BANNER_MAX and not _bug("banner79"): _pr.append("banner is %d characters, the POST screen is 80 wide" % _d["stamp"]["banner_len"])
        if _pr:
            _refuse("\n  ".join(_pr))
    if RELEASE and not _bug("manifestmark") and not _oldbanner and _commit:     # the release manifest step itself: a test banner, no manifest
        _refuse("release manifest: the stamp %r is a test build's" % _stamp)
    _roles = {str(out): "combined"}
    if _split:
        _roles[str(ev)] = "even"; _roles[str(od)] = "odd"
    _byfinal = {f.name: s for f, s in zip(_files, s_files)}
    _man = dict(schema=1, mode=("development" if _bug("manifestmode") else MODE), board=cfg["name"], version=VERSION, stamp=_stamp, commit=("0000000" if _bug("manifestcommit") else _head), commit_full=_headfull,
                clean=not _dirty_rel, date=_date, date_source=_date_source, bios_date=_bdate, defs=list(_defs), test_knobs=(sorted(BUGS) if _testmode else []), tool="tools/build.py" + (" --release" if RELEASE else ""),
                **({"test_env": {k: os.environ[k] for k in _knobs if os.environ.get(k)}} if any(os.environ.get(k) for k in _knobs) else {}),   # M15 tooling (D80): every test-only knob that is SET is recorded (MKBUILD_BUG, ATLAS_STAMP_PLAIN, ...); the key is absent when none is, so a clean build's manifest stays byte-identical to the M13 one (test_m14_t6r I)
                **({"nasmenv": _nasmenv, "nasmenv_testmode": True} if RELEASE and _nasmenv else {}),   # D132: an exempted release names its NASMENV; the keys are absent otherwise (test_m14_t6r I)
                monitor_default=_d["monitor"] if _d else None, help_default=_d["help"] if _d else None, derive_error=_derr,
                files=[dict(name=f.name, role=_roles[str(f)], size=len(_byfinal[f.name].read_bytes()), sum16="%04X" % relcheck.sum16(_byfinal[f.name].read_bytes()),
                            sha256=relcheck.sha256(_byfinal[f.name].read_bytes())) for f in _files])
    if _guard and not _bug("consistency"):     # D52: the manifest is the third identity: same commit as the stamp and the names
        _pr = relcheck.name_problems([f.name for f in _files] + [_manifest.name], MODE, _d["stamp"], _man["commit"], prefix="TESTONLY" if _testmode else None)
        if (_d["stamp"]["commit"] or MODE != "release") and _man["commit"] != _d["stamp"]["commit"].rstrip("+"): _pr.append("manifest commit %s != stamp commit %s" % (_man["commit"], _d["stamp"]["commit"]))
        if _pr: _refuse("\n  ".join(_pr))
    _inject("manifest")
    s_man = _stage / _manifest.name
    s_man.write_text(json.dumps(_man, indent=2) + "\n")
    # ---- the final verify: the independent verifier (tools/verify-build.py) judges the staged bytes before anything is renamed.  Structure always; the full manifest verification for the
    # modes whose identity this build just derived itself; never for a test-mode artefact or under MKBUILD_BUG=consistency (the RED builders make broken artefacts ON PURPOSE to feed the verifier)
    _inject("final")
    if not _bug("consistency"):
        import importlib.util
        _sp = importlib.util.spec_from_file_location("verify_build_final", str(root / "tools" / "verify-build.py"))
        _vb = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(_vb)
        _vp = _vb.pb686_problems(img) if lanes else _vb.sum_problems(img)
        if MODE in ("release", "development") and not _testmode:
            _cnr = []
            _vp += [x for x in _vb.verify(s_man, root, _cnr) if not (_nasmenv and _nasmenv_tm and x.startswith(_vb.NASMENV_REFUSAL))]   # D132: an exempted release is judged by every other layer; the standalone verifier still refuses it
            _need(not _cnr, "the final verify could not run: " + "; ".join(_cnr))
        _need(not _vp, "the final verify refused the staged files:\n  " + "\n  ".join(_vp))
    # ---- commit: every check passed.  Images and listing first, the manifest last; any failure from here on removes whatever was renamed.
    _moved = []
    try:
        for s in s_files + ([s_lst] if s_lst.is_file() else []) + [s_man]:
            _to = (gen_dir if s == s_lst else out_dir) / s.name
            os.replace(s, _to); _moved.append(_to)
        # M15 tools11: the post-move check: every file the manifest lists is in out_dir with its size and sha256 (relcheck.manifest_missing), and so is the listing.
        # inject_present (RED, tests only) removes the last image after the move.
        if _bug("inject_present"): (out_dir / s_files[-1].name).unlink()
        _miss = relcheck.manifest_missing(_manifest) + ([] if (gen_dir / _lstn).is_file() else ["%s: not present" % _lstn])
        if _miss:
            sys.exit("BUILD REFUSED (%s): after the final rename the artefact set is incomplete, every final-named file removed:\n  %s" % (MODE, "\n  ".join(_miss)))
    except BaseException:
        for f in _moved: f.unlink(missing_ok=True)
        raise
    # M15 tooling (D80, tests/test_m15_symmap.py): symbols.map is written by the assembler only in a -DSYMMAP build, at a fixed path.  A build without -DSYMMAP used to leave the previous build's map beside its own
    # (different) listing and image: the M14 smoke tree's map described a RED variant, not the burned image.  A map on disk now always belongs to the last build, and that build was a -DSYMMAP one.
    if "-DSYMMAP" not in _nasm_defs: (gen_dir / "symbols.map").unlink(missing_ok=True)
    print(f"manifest {_manifest.name}: mode {_man['mode']}, monitor default {_man['monitor_default']}")
    _okmode = ("fixture, " + (("defines " + " ".join(_defs)) if _defs else "test knobs " + " ".join(_testenv)) + ": not a candidate") if MODE == "fixture" else MODE      # UX-T-21: the mode is on the success line itself
    print(f"OK ({_okmode}) {out} {len(img)} bytes, last byte {img[-1]:02X}")
shutil.rmtree(_stage, ignore_errors=True)
_stage.mkdir()
_ok = False
try:
    _build()
    _ok = True
finally:
    shutil.rmtree(_stage, ignore_errors=True)
    if not _ok:
        for _f in _gen: _f.unlink(missing_ok=True)      # a failed build leaves no listing or map, neither the previous build's nor its own half-made one
