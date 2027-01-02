#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M15 desk-b (plan V2 0.3 item 7): read the contract-matrix FACTS from BUILT IMAGE BYTES, not from source text.

    python tools/matrix/imgmatrix.py --board pb686 [--board 86box-neat] [--switches] [--json OUT] [--md OUT]
    python tools/matrix/imgmatrix.py --image F.BIN --map symbols.map          (one image, no build)

What is read from the image bytes (tools/matrix/mkmatrix.py reads the same facts from src/core/entries.asm and svc.asm text, and stays as it is):
  entry points   for every fixed F000 address the data file docs/matrix/contract.json lists: the bytes there (E9 = near JMP, its target, FFh fill, other),
                 the target resolved to a handler NAME through the build's own symbols.map (a build output of the same assembly, not a source file).
  ROM id         the one "Atlas 286 ..." banner string (tools/relcheck.stamp_of), BIOS date at F000:FFF5, model byte at FFFE, size, sum16, sha256.
  tables         the vector table (`vec_table`): its location from symbols.map, its length from the map constant VEC_N, its content (vector, handler) from the image words.
  switches       (--switches) one extra build per M15_NO_* name found in src/ and boards/ (the NAMES come from a grep; the IDENTITY is measured): an image that is
                 byte-identical to the FULL image means the switch changes nothing in that image; the differing byte count and span is the switch's footprint.
Not read from bytes (NOT MEASURED here): the dispatch function lists of INT handlers (need a disassembler; mkmatrix.py still derives them from source text).

Output is written BESIDE the maintained matrix under new names (never over docs/matrix/contract.json or docs/PC-AT-CONTRACT-MATRIX.md):
  docs/matrix/contract-from-image.json   the facts, machine readable
  docs/M15-MATRIX-A0.md                  (--md) the informal pass A0 report: the facts compared with contract.json, row by row
To compare: `python tools/matrix/imgmatrix.py --board pb686 --board 86box-neat --switches --json docs/matrix/contract-from-image.json --md docs/M15-MATRIX-A0.md`
re-runs the whole comparison; or by hand `python -c "import json;a=json.load(open('docs/matrix/contract.json'));b=json.load(open('docs/matrix/contract-from-image.json'));..."`
(entry_points[i].addr in a == entry_points[addr] in b['boards'][board]).  The comparison table inside the A0 report is the same data."""
import argparse, json, os, re, subprocess, sys, hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import relcheck, fixedmap


class Refused(Exception):
    pass


# ---------------------------------------------------------------------------------------------------------------- the build's symbol map
class SymMap(dict):
    """{name: addr} as read_map returns it, plus `equ`: the names the map lists as constants (the one-column "No Section" lines), not labels"""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.equ = set()


def read_map(path):
    """NASM map: lines '  <real hex> <virtual hex> <name>'.  Returns {name: addr} (a SymMap: .equ names the constants)."""
    syms = SymMap()
    for ln in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^\s*([0-9A-Fa-f]{3,8})\s+([0-9A-Fa-f]{3,8})\s+(\S+)\s*$", ln)        # label: real + virtual
        e = None if m else re.match(r"^\s*([0-9A-Fa-f]{8})\s+()(\S+)\s*$", ln)               # equ: one column
        if m or e:
            syms[(m or e).group(3)] = int((m or e).group(1), 16)
            if e:
                syms.equ.add(e.group(3))
    return syms


def by_addr(syms, local=False):
    """addr -> [names]; at one address the labels come before the constants (2026-10-24: an equ whose VALUE equals a code address, such as TRC_CNT
    equ 0x3FF0 and int18 at F000:3FF0 in the pb686 M15_NO_A1+M15_NO_KBR build, used to name the handler, because the map lists constants first)"""
    out = {}
    equ = getattr(syms, "equ", ())
    for n, a in syms.items():
        if "." in n and not local:
            continue
        out.setdefault(a, []).append(n)
    for a in out:
        out[a].sort(key=lambda n: n in equ)          # stable: map order kept within labels and within constants
    return out


# ---------------------------------------------------------------------------------------------------------------- facts
SKEW_MAX = 16


def below(syms, tgt):
    """nearest global symbol at or below tgt within SKEW_MAX bytes: (name, delta) or None.  Used only to name a target the map has no exact symbol for.
    A constant (SymMap.equ) is never a code location, so it never names a target here."""
    best = None
    equ = getattr(syms, "equ", ())
    for n, a in syms.items():
        if "." in n or n in equ or a > tgt or tgt - a > SKEW_MAX:
            continue
        if best is None or a > best[1] or (a == best[1] and n < best[0]):
            best = (n, a)
    return (best[0], tgt - best[1]) if best else None


def in_block(syms, off):
    """The declared block of entries.asm (tools/fixedmap.py BLOCKS, D434) whose code covers `off` in this image, else None: its start symbol is at the declared address and its end
    symbol is past `off` and inside the limit.  The same rule as tests/test_m15_entries.py (DEVIATION)."""
    for a, (lim, n) in fixedmap.BLOCKS.items():
        if a < off < lim and syms.get(n) == a and off < (syms.get(n + "_end") or 0) <= lim:
            return n
    return None


def classify_entry(img, off, names_at, syms=None):
    """What the bytes at image offset `off` are.  kind: jmp (E9 to a named handler), jmp-unnamed (E9, target is no symbol), fill (FFh), other."""
    b = img[off:off + 3]
    if len(b) == 3 and b[0] == 0xE9:
        tgt = (off + 3 + int.from_bytes(b[1:3], "little", signed=True)) & 0xFFFF
        nm = names_at.get(tgt)
        if not nm and syms is not None:                 # the map's address for a symbol can differ from where the bytes really are (M15 A0 finding): name it, flag it
            bl = below(syms, tgt)
            if bl:
                return dict(kind="jmp-skew", target="F000:%04X" % tgt, handler=bl[0], skew=bl[1], handlers=[bl[0]], bytes=img[off:off + 4].hex(" ").upper())
        return dict(kind="jmp" if nm else "jmp-unnamed", target="F000:%04X" % tgt, handler=nm[0] if nm else None, handlers=nm or [],
                    bytes=img[off:off + 4].hex(" ").upper())
    if len(img) > off and img[off] == 0xFF and img[off:off + 4] == b"\xFF\xFF\xFF\xFF":
        return dict(kind="fill", bytes=img[off:off + 4].hex(" ").upper())
    if len(img) > off and img[off] == 0xCF:                   # M15Q-45 (d): an IRET (FF53, FF54)
        return dict(kind="iret", bytes=img[off:off + 4].hex(" ").upper())
    return dict(kind="other", bytes=img[off:off + 4].hex(" ").upper())


def parse_addr(s):
    m = re.fullmatch(r"F000:([0-9A-Fa-f]{4})", s)
    return int(m.group(1), 16) if m else None


def bios_date_of(banner_date):
    """'2026-10-12' -> '10/12/26' (the form at F000:FFF5)"""
    return "%s/%s/%s" % (banner_date[5:7], banner_date[8:10], banner_date[2:4])


def entry_facts(img, syms, claimed_addrs):
    names_at = by_addr(syms)
    relcheck.stamp_of(img)                                  # raises Refused unless exactly one banner
    out = {}
    for a in claimed_addrs:
        off = parse_addr(a)
        if off is None:
            continue
        f = classify_entry(img, off, names_at, syms)
        f["symbols"] = names_at.get(off, [])
        if in_block(syms, off):
            f["block"] = in_block(syms, off)
        if off == 0xFFF0:                                   # the reset vector is a far JMP (EA off seg), not a near one
            if img[off] == 0xEA:
                tgt = int.from_bytes(img[off + 1:off + 3], "little")
                seg = int.from_bytes(img[off + 3:off + 5], "little")
                nm = names_at.get(tgt) if seg == 0xF000 else None
                f = dict(kind="farjmp", target="%04X:%04X" % (seg, tgt), handler=nm[0] if nm else None, handlers=nm or [], bytes=img[off:off + 5].hex(" ").upper())
        elif off == 0xE05B:                                 # the POST entry is code: check a symbol sits exactly here
            nm = names_at.get(off)
            f = dict(kind="code", handler=nm[0] if nm else None, handlers=nm or [], bytes=img[off:off + 4].hex(" ").upper())
        elif off == 0xFFF5:                                 # M15Q-45 (a): the date is the one the build was pinned to (the banner has carried no date since 0.91)
            txt = img[off:off + 8].decode("latin-1")
            f = dict(kind="ascii", text=txt, expect=bios_date_of(MATRIX_DATE), ok=txt == bios_date_of(MATRIX_DATE), bytes=img[off:off + 4].hex(" ").upper())
        elif off == 0xFFFE:
            f = dict(kind="byte", ok=img[off] == 0xFC, bytes="%02X" % img[off])
        elif off == 0xFFFF:                                 # tools/build.py: every board's image sums to 0 mod 256 (86box-neat patches FFFF for it; the lane-balanced pb686 also balances its halves with pads, so the byte at FFFF need not be the patch)
            f = dict(kind="byte", ok=sum(img) % 256 == 0, bytes="%02X" % img[off])
        out[a] = f
    return out


def vector_table(img, syms):
    if "vec_table" not in syms or "VEC_N" not in syms:
        raise Refused("symbols.map lacks vec_table or VEC_N")
    base, n = syms["vec_table"], syms["VEC_N"]
    names_at = by_addr(syms)
    rows = []
    for i in range(n):
        o = base + 4 * i
        vo, h = int.from_bytes(img[o:o + 2], "little"), int.from_bytes(img[o + 2:o + 4], "little")
        nm = names_at.get(h)
        sk = None if nm else below(syms, h)              # same map-skew fallback as the entries (see classify_entry)
        rows.append(dict(vec="%02Xh" % (vo // 4), vec_off_ok=(vo % 4 == 0 and vo < 0x400), handler=nm[0] if nm else (sk[0] if sk else None), skew=sk[1] if sk else 0, handler_addr="F000:%04X" % h))
    return dict(offset="F000:%04X" % base, count=n, rows=rows)


def rom_id(img):
    st = relcheck.stamp_of(img)
    return dict(banner=st["text"], version=st["version"], date=st["date"], commit=st["commit"], tokens=st["tokens"], banner_len=st["banner_len"],
                bios_date=img[0xFFF5:0xFFFD].decode("latin-1"), model_byte="%02X" % img[0xFFFE], size=len(img), sum16="%04X" % relcheck.sum16(img),
                sha256=relcheck.sha256(img))


def facts_for_image(img, syms, entry_addrs):
    return dict(rom=rom_id(img), entries=entry_facts(img, syms, entry_addrs), vec_table=vector_table(img, syms), stores=store_facts(img, syms))


# ---------------------------------------------------------------------------------------------------------------- builds and switches
def board_outputs(board):
    cfg = json.loads((ROOT / "boards" / board / "board.json").read_text())
    d = ROOT / "build" / cfg["name"]
    return d, d / cfg["output"] if "output" in cfg else None, cfg


MATRIX_DATE = "2026-10-12"        # M15 tools7 (M15Q-46): the matrix is judged on images built with ATLAS_BUILD_DATE pinned, so the date at FFF5 is a known 10/12/26 and two runs compare


def _run_build(board, defs, extra_env, plain=False):
    env = dict(os.environ)
    for k in ("ATLAS_NASM_DEFS", "MKBUILD_BUG", "ATLAS_STAMP_PLAIN"):
        env.pop(k, None)
    env["ATLAS_BUILD_DATE"] = MATRIX_DATE
    if plain:
        env["ATLAS_STAMP_PLAIN"] = "1"      # M15 tools9 (D79 correction 1, identity-neutral): the banner names no switch, so a many-switch build is not refused at the 79-column banner limit and a compare sees ROM bytes, not stamp text
    ds = list(defs) + list(extra_env)
    if ds:
        env["ATLAS_NASM_DEFS"] = " ".join(ds)
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "build.py"), "boards/" + board], cwd=str(ROOT), capture_output=True, text=True, env=env)
    if r.returncode:
        raise Refused("build of %s %s failed: %s" % (board, ds, (r.stdout + r.stderr)[-600:]))
    d, out, cfg = board_outputs(board)
    if out is None:
        return None
    out = out.with_name(relcheck.output_name(out.name, tuple(ds)))      # M15 tools9: a fallback build writes <stem>-FALLBACK-<tag>; reading the FULL file name returned a stale FULL image for every switch (all footprints 0, vacuous)
    return out.read_bytes()


def build(board, defs=(), plain=False):
    """Build `board` from the tree with ATLAS_BUILD_DATE=MATRIX_DATE and return the PLAIN image bytes.  A second build with -DSYMMAP leaves build/<name>/symbols.map; it must be
    byte-identical to the plain image (tests/test_m15_entries.py E1), else the map does not describe the bytes judged and this is a Refused, never a pass."""
    plain_img = _run_build(board, defs, (), plain)
    symmap = _run_build(board, defs, ("-DSYMMAP",), plain)
    if plain_img != symmap:
        raise Refused("the -DSYMMAP image of %s differs from the plain image: symbols.map does not describe the bytes judged" % board)
    return plain_img


def switch_names():
    return relcheck.switch_population(ROOT)      # M15 tools11: one grep, shared with the fallback file names (relcheck.fallback_tag)


def diff_footprint(a, b):
    idx = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
    return dict(differing_bytes=len(idx), first=("%04X" % idx[0]) if idx else None, last=("%04X" % idx[-1]) if idx else None, identical=not idx and len(a) == len(b))


def build_with_map(board, defs=(), plain=False):
    """build() and the symbols.map of THAT build, read at once (M15 tools10: a map read later from the shared build/<name>/ path can belong to another build)"""
    img = build(board, defs, plain)
    return img, read_map(board_outputs(board)[0] / "symbols.map")


def jump_target(img, off):
    """the target of the JMP at `off`, read from the bytes alone: E9 near (F000:tgt) or EA far (seg:off); None if no JMP is there"""
    if img[off] == 0xE9:
        return "F000:%04X" % ((off + 3 + int.from_bytes(img[off + 1:off + 3], "little", signed=True)) & 0xFFFF)
    if img[off] == 0xEA:
        return "%04X:%04X" % (int.from_bytes(img[off + 3:off + 5], "little"), int.from_bytes(img[off + 1:off + 3], "little"))
    return None


def _body(img, syms, addr):
    """the bytes of the routine at F000:addr: up to the next global symbol of the same map (the map that describes `img`)"""
    nxt = min((a for n, a in syms.items() if "." not in n and addr < a <= 0xFFFF), default=min(addr + 16, len(img)))
    return img[addr:nxt]


def body_status(full_img, full_syms, a_full, img, syms, a_this):
    """'unchanged' (same address, same bytes) | 'moved, same bytes' | 'moved, different bytes' | 'in place, different bytes' | 'not comparable' (target outside F000)"""
    pf, pt = parse_addr(a_full or ""), parse_addr(a_this or "")
    if pf is None or pt is None:
        return "not comparable"
    same = _body(full_img, full_syms, pf) == _body(img, syms, pt)
    return ("unchanged" if same else "in place, different bytes") if pf == pt else ("moved, same bytes" if same else "moved, different bytes")


def name_of(syms, target):
    """the map's name for a F000:xxxx target (exact symbol, else the nearest one below within SKEW_MAX, marked +n); None if none"""
    a = parse_addr(target or "")
    if a is None:
        return None
    nm = by_addr(syms).get(a)
    if nm:
        return nm[0]
    bl = below(syms, a)
    return ("%s+%d" % bl) if bl else None


def _norm_kind(k):
    return "jmp" if k in ("jmp", "jmp-skew", "jmp-unnamed") else k


# ---------------------------------------------------------------------------------------------------------------- which switch removes a vector (from the SOURCE, never a typed list)
_VEC_ROW = re.compile(r"^\s*VEC\s+(0x[0-9A-Fa-f]+|[0-9][0-9A-Fa-f]*h|\d+)\s*,\s*([A-Za-z_.$?@][\w.$?@]*)", re.I)
_LABEL = re.compile(r"^\s*([A-Za-z_$?@][\w$?@]*)\s*:")


def _vec_num(tok):
    t = tok.lower()
    return int(t, 16) if t.startswith("0x") else int(t[:-1], 16) if t.endswith("h") else int(t)


def source_guards(roots=None):
    """M15 tools11 (item 1): every `VEC <n>, <handler>` row and every label definition in src/ and boards/, each with the M15_NO_* switches that REMOVE it: the switches whose
    `%ifndef M15_NO_<G>` (or the %else of an `%ifdef M15_NO_<G>`) encloses the line.  Returns (vec_rows {vector: [(handler, removed_by, where)]}, labels {name: [(removed_by, where)]}).
    A line in the %else of an %ifndef, or under an %elif, is NOT counted as removed by that switch (it is assembled only WITH the switch, or under another condition)."""
    vec_rows, labels = {}, {}
    for sub in (roots or (ROOT / "src", ROOT / "boards")):
        for p in sorted(Path(sub).rglob("*")):
            if p.suffix.lower() not in (".asm", ".inc"):
                continue
            stack = []                                   # [directive, symbol, in_else]
            for i, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                code = ln.split(";", 1)[0]
                m = re.match(r"^\s*%(if\w*)\b\s*(\S*)", code, re.I)
                if m:
                    stack.append([m.group(1).lower(), m.group(2), False]); continue
                if re.match(r"^\s*%elif", code, re.I):
                    if stack: stack[-1] = ["elif", "", True]
                    continue
                if re.match(r"^\s*%else\b", code, re.I):
                    if stack: stack[-1][2] = True
                    continue
                if re.match(r"^\s*%endif\b", code, re.I):
                    if stack: stack.pop()
                    continue
                rem = sorted({s for d, s, e in stack if s.startswith("M15_NO_") and ((d == "ifndef" and not e) or (d == "ifdef" and e))})
                where = "%s:%d" % (p.relative_to(ROOT).as_posix() if ROOT in p.parents else p.name, i)
                v = _VEC_ROW.match(code)
                if v:
                    vec_rows.setdefault(_vec_num(v.group(1)), []).append((v.group(2), rem, where)); continue
                lb = _LABEL.match(code)
                if lb and not lb.group(1).startswith("."):
                    labels.setdefault(lb.group(1), []).append((rem, where))
    return vec_rows, labels


def explain_one_sided(vec, handler, defs, guards=None):
    """the switch (one of `defs`, the -D defines of the build under test) that removes vector `vec` (handler `handler`, named in the FULL image) according to the source, with the
    evidence; or None.  Explained only if EVERY VEC row for that vector, or EVERY definition of the handler label, is enclosed by `%ifndef M15_NO_<G>` for a G under test."""
    vec_rows, labels = guards or source_guards()
    under = {d[2:].split("=")[0] for d in defs if d.startswith("-DM15_NO_")}
    rows = vec_rows.get(vec, [])
    for name, sites in (("VEC row", [(r, w) for h, r, w in rows]), ("handler %s defined" % handler, labels.get(handler or "", []))):
        if not sites:
            continue
        common = set.intersection(*(set(r) for r, w in sites)) & under
        if common:
            g = sorted(common)[0]
            return dict(switch=g, evidence="%s only under %%ifndef %s (%s)" % (name, g, ", ".join(w for r, w in sites)))
    return None


def moved(full_facts, full_img, img, syms, addrs, full_syms=None, defs=None):
    """M15 tools10 (F-MATRIX-1): what changed between the FULL image and `img` (judged with `syms`, the map of the build that made `img`), in two classes kept apart:
      fixed_entries_moved   (L0 contract, MUST be 0): a fixed address no longer holds what it held in FULL: its kind (JMP / table / IRET / date / byte ...), the symbol(s) at
                            the address, or its own check (date, model, checksum) changed.  The fixed address is the contract; a move is a defect.
      entry_targets_differ  (informational): the JMP at a fixed address still sits there but points elsewhere;  vec_handlers_differ (informational): a vec_table handler word
                            differs.  Each row names the handler in both images, both addresses, and whether its body moved with the same bytes or with different bytes.
                            M15 tools11: vec_table rows are paired BY VECTOR NUMBER.  vec_one_sided_at: a vector in one image only; `explained_by` names the switch in `defs`
                            (the -D defines of the build that made `img`) whose %ifndef encloses its VEC row or its handler in the source, else None (vec_one_sided_unexplained).
    An image byte-identical to FULL must report 0 everywhere; if it does not, the map handed in does not describe the bytes and this is Refused (never a count)."""
    full_syms = syms if full_syms is None else full_syms
    f = facts_for_image(img, syms, addrs)
    fe, ft, fv = [], [], []
    for a in addrs:
        x, y, off = f["entries"][a], full_facts["entries"][a], parse_addr(a)
        if off is None:
            continue
        if (x.get("block") or x["kind"] == "fill") and (y.get("block") or y["kind"] == "fill"):      # nothing of Atlas is promised here: a block that covers the address may shift or end before it
            continue
        why = [w for w, c in (("kind %s -> %s" % (y["kind"], x["kind"]), _norm_kind(x["kind"]) != _norm_kind(y["kind"])),
                              ("symbols at the address %s -> %s" % (y.get("symbols"), x.get("symbols")), x.get("symbols") is not None and y.get("symbols") is not None and x["symbols"] != y["symbols"]),
                              ("own check %s -> %s" % (y.get("ok"), x.get("ok")), "ok" in y and x.get("ok") != y.get("ok"))) if c]
        if why:
            fe.append(dict(addr=a, why="; ".join(why), contract="DEFECT: fixed entry address moved"))
            continue
        tf, tt = jump_target(full_img, off), jump_target(img, off)
        if tf and tt and tf != tt:
            ft.append(dict(addr=a, handler_full=name_of(full_syms, tf), target_full=tf, handler=name_of(syms, tt), target=tt,
                           body=body_status(full_img, full_syms, tf, img, syms, tt), contract="informational: fixed entry in place, only its target moved"))
    # M15 tools11 (item 1): the vector table is aligned BY VECTOR NUMBER, never by position (a switch that drops one VEC row, e.g. M15_NO_STOR's 40h, shifted every later row and
    # paired FULL's 40h with the switch image's 14h; zip() also dropped FULL's last row unseen).  A vector in one image only is a separate class: explained (the switch under
    # test removes it, read from the source) or unexplained (a FAIL for the caller).  A vector listed twice in one table cannot be aligned: Refused.
    def by_vec(rows, what):
        d = {}
        for r in rows:
            if r["vec"] in d:
                raise Refused("vector %s appears twice in the %s vec_table: rows cannot be aligned by vector number" % (r["vec"], what))
            d[r["vec"]] = r
        return d
    tv, fv_full = by_vec(f["vec_table"]["rows"], "judged"), by_vec(full_facts["vec_table"]["rows"], "FULL")
    for v, y in fv_full.items():
        x = tv.get(v)
        if x is not None and x["handler_addr"] != y["handler_addr"]:
            fv.append(dict(vec=v, vec_this=v, handler_full=y["handler"], target_full=y["handler_addr"], handler=x["handler"], target=x["handler_addr"],
                           body=body_status(full_img, full_syms, y["handler_addr"], img, syms, x["handler_addr"]), contract="informational: handler placement (the vector table is not at a fixed address)"))
    guards = source_guards() if set(tv) != set(fv_full) else None
    one = []
    for v in sorted(set(fv_full) | set(tv)):
        if v in tv and v in fv_full:
            continue
        side, r = ("FULL only", fv_full[v]) if v in fv_full else ("this image only", tv[v])
        ex = explain_one_sided(int(v[:-1], 16), r["handler"], defs or (), guards) if side == "FULL only" else None      # only a REMOVAL by the switch under test is explained
        one.append(dict(vec=v, side=side, handler=r["handler"], target=r["handler_addr"], explained_by=ex["switch"] if ex else None, evidence=ex["evidence"] if ex else None,
                        contract=("informational: removed by %s (source)" % ex["switch"]) if ex else "DEFECT: vector in one image only, not explained by the switch under test"))
    if img == full_img and (fe or ft or fv or one):
        raise Refused("an image byte-identical to FULL reports %d fixed / %d target / %d vector / %d one-sided differences: the symbols.map handed in (vec_table F000:%04X, VEC_N %s) "
                      "does not describe these bytes (stale or mismatched map)" % (len(fe), len(ft), len(fv), len(one), syms.get("vec_table", -1), syms.get("VEC_N")))
    return dict(fixed_entries_moved=len(fe), fixed_entries_moved_at=fe, entry_targets_differ=len(ft), entry_targets_differ_at=ft, vec_handlers_differ=len(fv), vec_handlers_differ_at=fv,
                vec_one_sided=len(one), vec_one_sided_at=one, vec_one_sided_unexplained=sum(1 for x in one if not x["explained_by"]),
                banner_same=f["rom"]["banner"] == full_facts["rom"]["banner"])


def switch_identity(board, full_img, full_facts, addrs, full_syms=None):
    if full_syms is None:                               # the caller's FULL map: re-derive it from a fresh FULL build rather than trust whatever map is on disk now
        full_img2, full_syms = build_with_map(board)
        if full_img2 != full_img:
            raise Refused("the FULL image handed to switch_identity is not what the tree builds now")
    out = {}
    names = switch_names()
    for n in names:
        img, syms = build_with_map(board, ["-D" + n])
        out[n] = dict(diff_footprint(full_img, img), **moved(full_facts, full_img, img, syms, addrs, full_syms, defs=["-D" + n]))
    if names:
        allimg, syms = build_with_map(board, ["-D" + n for n in names], plain=True)      # all switches off: STAMP_PLAIN (the banner would name every switch and exceed the banner limit)
        out["(all defined)"] = dict(diff_footprint(full_img, allimg), **moved(full_facts, full_img, allimg, syms, addrs, full_syms, defs=["-D" + n for n in names]))
    else:
        out["(all defined)"] = dict(diff_footprint(full_img, full_img), **moved(full_facts, full_img, full_img, full_syms, addrs, full_syms))
    build(board)                                        # leave build/<board>/ holding the FULL image again
    return out


# ---------------------------------------------------------------------------------------------------------------- comparison with the maintained data
def row_shape(e):
    """What the data file says is at the address, from the row's own source tag (never typed per address): jmp | table:<name> | iret | none | farjmp | code | date | model | checksum"""
    off = parse_addr(e["addr"])
    src = " ".join(e.get("sources", []))
    m = re.search(r"::TABLE 0x[0-9A-Fa-f]+,\s*(\w+)", src)
    if m:
        return "table:" + m.group(1)
    if "::BLOCK" in src:
        return "block:" + fixedmap.BLOCKS[off][1]
    return ("iret" if "::IRET_AT" in src else "none" if "::DEVIATION" in src else {0xFFF0: "farjmp", 0xE05B: "code", 0xFFF5: "date", 0xFFFE: "model", 0xFFFF: "checksum"}.get(off, "jmp"))


def compare_entries(contract, facts_entries):
    """Per claimed row: what the data file says, what the bytes say, AGREE / DISAGREE / NOT-COMPARABLE.  `present` must be the row's own shape in the bytes (JMP, table at its symbol, IRET, date, ...);
    `absent` must NOT be (a DEVIATION row: nothing there)."""
    rows = []
    if not contract.get("entry_points"):
        raise Refused("the data file has no entry_points: an empty population is a refusal, not a pass")
    for e in contract["entry_points"]:
        a, st = e["addr"], e["status"]
        f = facts_entries.get(a)
        if f is None:
            rows.append(dict(addr=a, what=e["what"], claimed=st, image="(no fixed address in the data row)", verdict="NOT-COMPARABLE"))
            continue
        k, sh = f["kind"], row_shape(e)
        if sh.startswith("table:"):
            has = k != "fill" and sh[6:] in f.get("symbols", [])
            txt = "%s at the address, symbol(s) here: %s (%s)" % ("data" if k != "fill" else "FFh fill", ", ".join(f.get("symbols", [])) or "none", f["bytes"])
        elif sh.startswith("block:"):                       # 0.95 (D434): code or data some boards have here; a board without the block must show FFh
            here = sh[6:] in f.get("symbols", [])
            has = here == (k != "fill")
            txt = "%s (%s)" % ("block %s" % sh[6:] if here and has else "no block %s in this build, FFh fill" % sh[6:] if has else "block %s and the bytes do not agree" % sh[6:], f["bytes"])
        elif sh == "iret":
            has, txt = k == "iret", "%s (%s)" % ("IRET (CFh)" if k == "iret" else k, f["bytes"])
        elif sh == "none":
            has, txt = k != "fill" and not f.get("block"), ("FFh fill (%s)" % f["bytes"]) if k == "fill" else ("nothing of its own, inside block %s (%s)" % (f["block"], f["bytes"])) if f.get("block") else "%s (%s)" % (k, f["bytes"])
        elif sh in ("date", "model", "checksum"):
            has = bool(f.get("ok"))
            txt = {"date": "%r, the pinned date gives %r" % (f.get("text"), f.get("expect")), "model": "byte %s" % f["bytes"], "checksum": "byte %s, whole image sums to 0 mod 256: %s" % (f["bytes"], f.get("ok"))}[sh]
        else:
            has = f.get("handler") is not None and k in ("jmp", "jmp-skew", "farjmp", "code")
            desc = {"jmp": "E9 JMP -> %s (%s)", "jmp-skew": "E9 JMP -> %s (%s; the map puts the symbol %d bytes lower than the bytes do)", "farjmp": "EA FAR JMP -> %s (%s)", "code": "symbol %s at the address (%s)"}.get(k)
            if desc:
                txt = desc % ((f.get("handler") or "no symbol", f.get("target", f["bytes"]), f["skew"]) if k == "jmp-skew" else (f.get("handler") or "no symbol", f.get("target", f["bytes"])))
            else:
                txt = "%s: %s" % (k, f["bytes"])
            if k == "jmp-unnamed":
                txt = "E9 JMP -> %s, target is no symbol" % f["target"]
        if st == "present":
            v = "AGREE" if has else "DISAGREE"
        elif st == "absent":
            v = "AGREE" if (not has) else "DISAGREE"
        else:
            v = "UNKNOWN-NOW-MEASURED: %s" % ("present" if has else "absent")
        rows.append(dict(addr=a, what=e["what"], claimed=st, shape=sh, image=txt, verdict=v))
    return rows


STORES = {"1Dh": (b"\x26\xc7\x06\x74\x00", "c1_vpt_tab"), "1Eh": (b"\x26\xc7\x06\x78\x00", "fd_dpt_def")}      # mov word [es:IVT slot], imm16: the DEFAULT stores (ivt_settle, vid_init)


def store_facts(img, syms):
    """M15Q-45 (c): the INT 1Dh / 1Eh default vectors, read from the immediates after the store opcode in the image; the table address is the map's address of the table symbol"""
    out = {}
    for vec, (pat, sym) in STORES.items():
        imms = [int.from_bytes(img[m.end():m.end() + 2], "little") for m in re.finditer(re.escape(pat), img)]
        out[vec] = dict(symbol=sym, symbol_addr=syms.get(sym), immediates=["%04X" % i for i in imms], ok=bool(imms) and syms.get(sym) is not None and all(i == syms[sym] for i in imms))
    return out


def compare_vectors(contract, vt):
    claimed = {r["vec"].upper() for r in contract["ivt"] if r.get("how") == "vec_table"}
    got = {r["vec"].upper() for r in vt["rows"]}
    return dict(claimed=sorted(claimed), image=sorted(got), only_claimed=sorted(claimed - got), only_image=sorted(got - claimed), agree=claimed == got)


# ---------------------------------------------------------------------------------------------------------------- rendering
def render_md(report, contract_path):
    L = ["<!-- SPDX-License-Identifier: CC-BY-4.0 -->", "",
         "# M15 matrix pass A0 (INTERNAL / DISCOVERY, informal)", "",
         "Status: INTERNAL / DISCOVERY. Not a gate, not a sign-off, no PASS is claimed for any milestone. Generated by `tools\\matrix\\imgmatrix.py` from BUILT IMAGE BYTES "
         "(plan V2 section 0.3 item 7). It sizes the matrix work for pass A (on L0, after integration); it does not replace `docs\\PC-AT-CONTRACT-MATRIX.md` or `docs\\matrix\\contract.json`, which are untouched.", "",
         "Tree: `%s` at `%s`." % (report["tree"], report["commit"]), "",
         "How to compare with the maintained matrix: re-run `%s`; the machine-readable facts are in `docs\\matrix\\contract-from-image.json` "
         "(`boards.<board>.entries[<addr>]` against `docs\\matrix\\contract.json` `entry_points[].addr`; `boards.<board>.vec_table` against `ivt[]` rows with `how = vec_table`). "
         "Labels: MEASURED = read from the image bytes in this run; DOCUMENTED = the data file's claim; NOT MEASURED = needs something this tool does not do." % report["command"], ""]
    for bd, r in report["boards"].items():
        rm = r["rom"]
        L += ["## Board `%s`" % bd, "",
              "### ROM id (MEASURED from the image)", "",
              "| field | value |", "|---|---|",
              "| banner | `%s` |" % rm["banner"], "| version / date / commit | %s / %s / %s |" % (rm["version"], rm["date"], rm["commit"]),
              "| banner length | %d |" % rm["banner_len"], "| BIOS date F000:FFF5 / model byte F000:FFFE | `%s` / %s |" % (rm["bios_date"], rm["model_byte"]),
              "| size / sum16 | %d / %s |" % (rm["size"], rm["sum16"]), "| sha256 | `%s` |" % rm["sha256"], ""]
        cmp_rows = r["entry_compare"]
        c = {}
        for x in cmp_rows:
            k = x["verdict"].split(":")[0]
            c[k] = c.get(k, 0) + 1
        L += ["### Entry points: data file claim vs image bytes", "",
              "Rows: %d (counted by `len(contract['entry_points'])`); verdicts: %s." % (len(cmp_rows), ", ".join("%s %d" % (k, v) for k, v in sorted(c.items()))), "",
              "| address | what | data file says (DOCUMENTED) | image bytes say (MEASURED) | verdict |", "|---|---|---|---|---|"]
        for x in cmp_rows:
            L.append("| %s | %s | %s | %s | %s |" % (x["addr"], x["what"].replace("|", "/"), x["claimed"], x["image"].replace("|", "/"), x["verdict"]))
        L.append("")
        vc = r["vec_compare"]
        L += ["### Vector table (MEASURED: `vec_table` at %s, %d entries, from the map and the image words)" % (r["vec_table"]["offset"], r["vec_table"]["count"]), "",
              "Data file `ivt` rows with `how = vec_table`: %d. Image entries: %d. Agree as sets: **%s**. Only in the data file: %s. Only in the image: %s." % (
                  len(vc["claimed"]), len(vc["image"]), "yes" if vc["agree"] else "NO", ", ".join(vc["only_claimed"]) or "none", ", ".join(vc["only_image"]) or "none"), "",
              "| vector | handler (named through the map) | handler address |", "|---|---|---|"]
        for v in r["vec_table"]["rows"]:
            L.append("| %s | %s%s | %s |" % (v["vec"], v["handler"] or "(no symbol)", (" (map %d bytes lower than the bytes)" % v["skew"]) if v.get("skew") else "", v["handler_addr"]))
        L.append("")
        if r.get("switches"):
            L += ["### Switch identity (MEASURED: one extra build per `M15_NO_*` name found by grep; the footprint is the byte difference from the FULL image)", "",
                  "| switch | differing bytes | first / last offset | identical to FULL | fixed entry ADDRESSES moved (L0 contract, must be 0) | entry JMP targets differ (informational) | vector handler addresses differ (informational) | banner unchanged |", "|---|---|---|---|---|---|---|---|"]
            for n, s in r["switches"].items():
                L.append("| %s | %d | %s / %s | %s | %d | %d | %d | %s |" % (n, s["differing_bytes"], s["first"] or "-", s["last"] or "-", "yes" if s["identical"] else "no", s["fixed_entries_moved"], s["entry_targets_differ"], s["vec_handlers_differ"], "yes" if s["banner_same"] else "no"))
            L.append("")
            for n, s in r["switches"].items():
                rows = s["fixed_entries_moved_at"] + s["entry_targets_differ_at"] + s["vec_handlers_differ_at"]
                if not rows and not s.get("vec_one_sided_at"):
                    continue
                L += ["#### `%s`: what differs from FULL" % n, "", "| fixed address / vector | handler | target in FULL | target here | body | contractually |", "|---|---|---|---|---|---|"]
                for x in rows:
                    L.append("| %s | %s | %s | %s | %s | %s |" % (x.get("addr") or "vec " + x["vec"], x.get("handler_full") or "-", x.get("target_full") or "-", x.get("target") or "-", x.get("body") or x.get("why"), x["contract"]))
                for x in s.get("vec_one_sided_at", []):         # M15 tools11: a vector in one image only (FULL only = removed by the switch; explained from the source or a DEFECT)
                    L.append("| vec %s (%s) | %s | %s | %s | %s | %s |" % (x["vec"], x["side"], x["handler"] or "-", x["target"] if x["side"] == "FULL only" else "-",
                                                                     "-" if x["side"] == "FULL only" else x["target"], x["evidence"] or "no source guard by the switch under test", x["contract"]))
                L.append("")
    L += ["## Findings of this pass (derived from the tables above by the generator)", ""]
    for bd, r in report["boards"].items():
        dis = [x for x in r["entry_compare"] if x["verdict"] == "DISAGREE"]
        unk = [x for x in r["entry_compare"] if x["verdict"].startswith("UNKNOWN-NOW")]
        skew = [x for x in r["entries"].values() if x["kind"] == "jmp-skew"]
        L.append("* `%s`: %d row(s) the data file claims PRESENT or ABSENT disagree with the bytes: %s." % (bd, len(dis), ", ".join("%s (%s, claimed %s)" % (x["addr"], x["what"].split(" (")[0], x["claimed"]) for x in dis) or "none"))
        L.append("* `%s`: %d row(s) the data file calls UNKNOWN now have a measured answer: %s." % (bd, len(unk), "; ".join("%s %s" % (x["addr"], x["verdict"].split(": ")[1]) for x in unk) or "none"))
        L.append("* `%s`: %d fixed entry JMP(s) land on an address that the build's `symbols.map` places lower than the bytes do (%s). The image bytes are the authority; a tool that trusts the map alone mis-names these targets." % (bd, len(skew), ", ".join("%s +%d" % (x["handler"], x["skew"]) for x in skew) or "none"))
        if r.get("switches"):
            ident = [n for n, x in r["switches"].items() if x["identical"]]
            L.append("* `%s`: switch identity: image identical to FULL for %s; the others change the image (see the table; a large differing-byte count means code moved, not that that many bytes were edited: INFERRED from the moved-entry columns)." % (bd, ", ".join(ident) or "none of the switches"))
    L += ["",
          "Reading the DISAGREE rows: the four rows named above are the ones plan V2 section 0.2 row 3 and review M-1 said the data file still lists as `present` (INFERRED then from the data file and an image read; MEASURED now from the two images built in this run). "
          "No ROM change is made or implied by this pass. Pass A (on L0) decides what to do with them; additions found go to the owner by number.", ""]
    L += ["## What this pass cannot see (NOT MEASURED)", "",
          "* The dispatch function lists of the INT handlers (AH / AL constants): needs a disassembler. `tools\\matrix\\mkmatrix.py` still derives them from source text.",
          "* Anything behavioural. A0 compares fixed facts only.",
          "* The tree is dirty while this is generated before its commit (the banner commit ends in `+`); the sha256 above identifies the generating run, not a release.", ""]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--board", action="append", default=[])
    ap.add_argument("--switches", action="store_true")
    ap.add_argument("--data", default=str(ROOT / "docs" / "matrix" / "contract.json"))
    ap.add_argument("--json")
    ap.add_argument("--md")
    ap.add_argument("--image")
    ap.add_argument("--map")
    a = ap.parse_args(argv)
    contract = json.loads(Path(a.data).read_text(encoding="utf-8"))
    addrs = [e["addr"] for e in contract["entry_points"]]
    rc, head = 0, relcheck.head7(ROOT)
    br = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    boards = {}
    if a.image:
        img, syms = Path(a.image).read_bytes(), read_map(a.map)
        f = facts_for_image(img, syms, addrs)
        f["entry_compare"] = compare_entries(contract, f["entries"]); f["vec_compare"] = compare_vectors(contract, f["vec_table"])
        boards[Path(a.image).name] = f
    for bd in a.board:
        img = build(bd)
        d, out, cfg = board_outputs(bd)
        syms = read_map(d / "symbols.map")
        f = facts_for_image(img, syms, addrs)
        f["entry_compare"] = compare_entries(contract, f["entries"]); f["vec_compare"] = compare_vectors(contract, f["vec_table"])
        if a.switches:
            f["switches"] = switch_identity(bd, img, f, addrs, syms)
        boards[bd] = f
    report = dict(tree=br, commit=head, command=" ".join(["python tools\\matrix\\imgmatrix.py"] + (argv if argv is not None else sys.argv[1:])), boards=boards)
    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    if a.md:
        Path(a.md).write_text(render_md(report, a.data), encoding="utf-8", newline="\n")
    for bd, f in boards.items():
        c = {}
        for x in f["entry_compare"]:
            k = x["verdict"].split(":")[0]; c[k] = c.get(k, 0) + 1
        print("%s: %s; vec_table %d entries, agrees with data file: %s; default INT 1Dh/1Eh stores match the table symbols: %s" % (bd, c, f["vec_table"]["count"], f["vec_compare"]["agree"], all(x["ok"] for x in f["stores"].values())))
    return rc


if __name__ == "__main__":
    sys.exit(main())
