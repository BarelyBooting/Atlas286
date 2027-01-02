# SPDX-License-Identifier: MIT
"""M15 desk-b: tools/matrix/imgmatrix.py (matrix facts read from BUILT IMAGE BYTES), driven in BOTH directions.  Usage: python tests/test_m15_imgmatrix.py [--part I/N] [--list-boards]  (exit 1 on FAIL, 2 on COULD-NOT-RUN)
--part I/N runs every Nth board of the sorted live board list, from the Ith on; no argument runs all. GitHub's extended run lists parts 1/3 to 3/3, because all boards
on one runner take more than an hour; tests/test_ci_suites.py fails unless the listed parts hold every board exactly once. --list-boards prints the boards of this run and builds nothing.

GREEN: both boards build; the ROM id parses once; every entry row of the maintained data file gets a verdict; the vector table has VEC_N entries and every handler is named;
an independent second reading of the same bytes (raw `img[off] == 0xE9`, no classifier) agrees with the tool on which claimed-present rows are near JMPs.
RED (each on a mutated COPY of the live image or data; each asserts the unmutated baseline did NOT already show the error, so the verdict is attributable to the mutation):
  R1 an entry's E9 overwritten with FFh            -> that row DISAGREE
  R2 the burned-image pattern 03 30 FF E9 written there (what R03 once accepted as code) -> DISAGREE
  R3 an entry's JMP target moved off every symbol  -> DISAGREE
  R4 a vec_table handler word pointed at no symbol -> the table row is unnamed;  R5 a vector number changed -> the set comparison reports disagreement
  R6 a second banner string in the image           -> Refused
  R7 the data file says `absent` for a live JMP    -> DISAGREE;  R8 empty entry_points       -> Refused (an empty population is a refusal, not a pass)
M15 tools11 (vec_table paired BY VECTOR NUMBER, not by position): V1 two rows' vector numbers swapped -> S8 sees both renamed;  V2 a row renumbered to an unused vector
  -> 2 unexplained one-sided vectors (with no switch, and with every switch name);  S9 every one-sided vector in a switch image is removed by that switch in the source;
  S10 the real switch image that drops a vector PASSes with its own switch and FAILs judged with none or with another switch.
Instrument checks: two builds of the same tree are byte-identical (so a nonzero switch footprint means something); diff_footprint sees a one-byte change.
Subjects are derived from the live population (the first AGREE row), never typed."""
import sys, json, copy, pathlib, re
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "matrix"))
import imgmatrix as im

fails = cnr = 0


def check(name, ok, msg=""):
    global fails
    fails += not ok
    print("PASS" if ok else "FAIL", name, "|", msg)


def cannot(name, why):
    global cnr
    cnr += 1
    print("COULD-NOT-RUN", name, "|", why)


contract = json.loads((ROOT / "docs" / "matrix" / "contract.json").read_text(encoding="utf-8"))
addrs = [e["addr"] for e in contract["entry_points"]]
shape_of = {e["addr"]: im.row_shape(e) for e in contract["entry_points"]}
if not addrs:
    cannot("setup", "empty entry_points population")
    sys.exit(2)
BOARDS = sorted(p.name for p in (ROOT / "boards").iterdir() if (p / "board.json").is_file())
if not BOARDS:
    cannot("setup", "no boards")
    sys.exit(2)
ARGS = [x for x in sys.argv[1:] if x != "--list-boards"]
if ARGS:                                        # an argument that is not understood must not run something else than was asked for
    spec = re.fullmatch(r"([1-9]\d*)/([1-9]\d*)", ARGS[1]) if len(ARGS) == 2 and ARGS[0] == "--part" else None
    if not spec or int(spec[1]) > int(spec[2]):
        cannot("setup", "bad arguments %s: use --part I/N with 1 <= I <= N" % ARGS)
        sys.exit(2)
    every = len(BOARDS)
    BOARDS = BOARDS[int(spec[1]) - 1::int(spec[2])]
    if not BOARDS:
        cannot("setup", "no board in part %s" % ARGS[1])
        sys.exit(2)
    print("INFO part %s: %d of %d boards: %s" % (ARGS[1], len(BOARDS), every, " ".join(BOARDS)), flush=True)
if "--list-boards" in sys.argv[1:]:
    print("BOARDS", *BOARDS)
    sys.exit(0)


def facts(img, syms):
    f = im.facts_for_image(img, syms, addrs)
    f["cmp"] = im.compare_entries(contract, f["entries"])
    f["vcmp"] = im.compare_vectors(contract, f["vec_table"])
    return f


def verdict(f, addr):
    return next(x["verdict"] for x in f["cmp"] if x["addr"] == addr)


# M15 tools11 (item 1): the S8 / S9 predicates, one definition each, so the gate and its REDs judge with the same code
def renamed(r):
    """S8: aligned (same vector / same fixed address) rows whose handler NAME differs between FULL and the judged image"""
    return [x for x in r.get("vec_handlers_differ_at", []) + r.get("entry_targets_differ_at", []) if x.get("handler_full") != x.get("handler")]


def unexplained(r):
    """S9: vectors in one image only that the switch under test does not remove in the source"""
    return [x for x in r.get("vec_one_sided_at", []) if not x.get("explained_by")]


for bd in BOARDS:
    try:
        img = im.build(bd)
    except im.Refused as e:
        cannot("G0 %s build" % bd, str(e)[:200]); continue
    d, out, cfg = im.board_outputs(bd)
    syms = im.read_map(d / "symbols.map")
    base = facts(img, syms)
    check("G1 %s: ROM id parsed once, size %d == board.json image_bytes %d" % (bd, base["rom"]["size"], cfg["image_bytes"]), base["rom"]["size"] == cfg["image_bytes"] and bool(base["rom"]["banner"]), base["rom"]["banner"])
    check("G2 %s: every one of the %d entry rows has a verdict" % (bd, len(contract["entry_points"])), len(base["cmp"]) == len(contract["entry_points"]) and all(x["verdict"] for x in base["cmp"]), "len(contract['entry_points'])")
    n = base["vec_table"]["count"]
    check("G3 %s: vec_table has VEC_N (%d) entries, every handler named, vector numbers sane" % (bd, n), n == syms["VEC_N"] == len(base["vec_table"]["rows"]) and n > 0
          and all(r["handler"] and r["vec_off_ok"] for r in base["vec_table"]["rows"]), "unnamed: %s" % [r["vec"] for r in base["vec_table"]["rows"] if not r["handler"]])
    check("G4 %s: vec_table vector set equals the data file's `vec_table` rows" % bd, base["vcmp"]["agree"], "only data: %s only image: %s" % (base["vcmp"]["only_claimed"], base["vcmp"]["only_image"]))
    # independent second reading: raw E9 at the address, for every claimed-present row that has a near-JMP shape in the data file
    second = {a: img[im.parse_addr(a)] == 0xE9 for a in addrs if im.parse_addr(a) is not None and shape_of[a] == "jmp"}
    tool = {x["addr"]: x for x in base["cmp"]}
    mism = [a for a, e9 in second.items() if tool[a]["claimed"] == "present" and (tool[a]["verdict"] == "AGREE") != (e9 and base["entries"][a]["kind"] in ("jmp", "jmp-skew"))]
    check("G5 %s: the tool's AGREE for claimed-present JMP rows equals a raw E9 read of the same bytes (second, differently shaped measurement)" % bd, not mism, "mismatch %s" % mism)
    live = [a for a, x in tool.items() if x["verdict"] == "AGREE" and base["entries"].get(a, {}).get("kind") in ("jmp", "jmp-skew") and tool[a]["claimed"] == "present"]
    if not live:
        cannot("R* %s" % bd, "no live AGREE near-JMP entry to mutate: population empty"); continue
    a = live[0]; off = im.parse_addr(a)
    # R1
    m = bytearray(img); m[off] = 0xFF
    check("R1 %s: E9 at %s overwritten with FFh -> DISAGREE (baseline %s)" % (bd, a, verdict(base, a)), verdict(base, a) == "AGREE" and verdict(facts(bytes(m), syms), a) == "DISAGREE")
    # R2
    m = bytearray(img); m[off:off + 4] = bytes([0x03, 0x30, 0xFF, 0xE9])
    check("R2 %s: the burned-image pattern 03 30 FF E9 at %s -> DISAGREE" % (bd, a), verdict(facts(bytes(m), syms), a) == "DISAGREE")
    # R3: move the target to an address more than SKEW_MAX from any symbol: scan for one
    names = sorted(v for k, v in syms.items() if "." not in k)
    gap = next((hi - 64 for lo, hi in zip(names, names[1:]) if hi - lo > 200), None)
    if gap is None:
        cannot("R3 %s" % bd, "no 200-byte symbol-free gap found")
    else:
        rel = (gap - (off + 3)) & 0xFFFF
        m = bytearray(img); m[off + 1:off + 3] = rel.to_bytes(2, "little")
        check("R3 %s: JMP at %s retargeted to F000:%04X (no symbol within %d bytes) -> DISAGREE" % (bd, a, gap, im.SKEW_MAX), verdict(facts(bytes(m), syms), a) == "DISAGREE", verdict(facts(bytes(m), syms), a))
    # R4 / R5
    vt = syms["vec_table"]
    m = bytearray(img); m[vt + 2:vt + 4] = (gap or 0x0001).to_bytes(2, "little")
    f4 = facts(bytes(m), syms)
    check("R4 %s: first vec_table handler word -> F000:%04X (no symbol near) gives an unnamed row (baseline named)" % (bd, gap or 1), base["vec_table"]["rows"][0]["handler"] and f4["vec_table"]["rows"][0]["handler"] is None)
    m = bytearray(img); m[vt:vt + 2] = (0x7F * 4).to_bytes(2, "little")
    f5 = facts(bytes(m), syms)
    check("R5 %s: first vec_table vector number changed to 7Fh -> set comparison disagrees (baseline agrees)" % bd, base["vcmp"]["agree"] and not f5["vcmp"]["agree"], "only image %s" % f5["vcmp"]["only_image"])
    # R6
    try:
        b6 = im.relcheck.BANNER.search(img).group(0) + b"\r\n\0"; m = bytearray(img); o6 = bytes(m).index(b"\xff" * (len(b6) + 2)); m[o6:o6 + len(b6)] = b6      # into free space: the size and the date at FFF5 stay
        im.rom_id(bytes(m))
        check("R6 %s: a second banner string is refused" % bd, False, "accepted")
    except Exception as e:
        check("R6 %s: a second banner string is refused (%s)" % (bd, type(e).__name__), type(e).__name__ == "Refused" and "holds 2" in str(e), str(e)[:80])
    # R7
    c2 = copy.deepcopy(contract)
    for e in c2["entry_points"]:
        if e["addr"] == a: e["status"] = "absent"
    rows = im.compare_entries(c2, base["entries"])
    check("R7 %s: data file says absent for the live JMP at %s -> DISAGREE (unmutated data: AGREE)" % (bd, a), verdict(base, a) == "AGREE" and next(x for x in rows if x["addr"] == a)["verdict"] == "DISAGREE")
    # R8
    c3 = copy.deepcopy(contract); c3["entry_points"] = []
    try:
        im.compare_entries(c3, base["entries"]); check("R8 %s: empty entry_points refused" % bd, False, "accepted")
    except im.Refused:
        check("R8 %s: empty entry_points is a refusal, not a pass" % bd, True)
    # M15Q-46 / M15Q-45: the baseline is all-AGREE (the maintained rows match the bytes), then each fact class is mutated on a COPY of the image and must turn its row DISAGREE
    check("G6 %s: every one of the %d maintained entry rows AGREEs with the bytes (%d shape classes)" % (bd, len(base["cmp"]), len(set(x.split(":")[0] for x in shape_of.values()))), all(x["verdict"] == "AGREE" for x in base["cmp"]), "not AGREE: %s" % [(x["addr"], x["image"]) for x in base["cmp"] if x["verdict"] != "AGREE"])
    check("G7 %s: ROM id: one banner, dated %s (the pinned build date), FFF5 reads %s, model byte FC, size/sum from the bytes; INT 1Dh/1Eh default stores equal the table symbols' map addresses %s" % (bd, im.MATRIX_DATE, im.bios_date_of(im.MATRIX_DATE), {k: v["immediates"] for k, v in base["stores"].items()}),
          base["rom"]["date"] == im.MATRIX_DATE and base["rom"]["bios_date"] == im.bios_date_of(im.MATRIX_DATE) and base["rom"]["model_byte"] == "FC" and all(v["ok"] for v in base["stores"].values()))

    def first_of(shape_prefix, claimed="present"):
        return next((a2 for a2 in addrs if shape_of[a2].split(":")[0] == shape_prefix and tool[a2]["claimed"] == claimed), None)

    def mutate_row(tag, shape, claimed, edit, why):
        a2 = first_of(shape, claimed)
        if a2 is None:
            cannot("%s %s" % (tag, bd), "no live %s row claimed %s: population empty" % (shape, claimed)); return
        o2 = im.parse_addr(a2)
        mm = bytearray(img); edit(mm, o2)
        f2 = facts(bytes(mm), syms)
        check("%s %s: %s at %s -> DISAGREE (baseline %s)" % (tag, bd, why, a2, verdict(base, a2)), verdict(base, a2) == "AGREE" and verdict(f2, a2) == "DISAGREE", "image: %s" % next(x["image"] for x in f2["cmp"] if x["addr"] == a2))

    def flip(m2, o2): m2[o2] = m2[o2] ^ 0x5A
    def fill(m2, o2): m2[o2:o2 + 8] = bytes([255]) * 8
    mutate_row("R9", "date", "present", lambda m2, o2: m2.__setitem__(o2, ord("9")), "BIOS date byte changed")
    mutate_row("R10", "table", "present", fill, "a table overwritten with FFh")
    mutate_row("R11", "iret", "present", lambda m2, o2: m2.__setitem__(o2, 0x90), "IRET byte replaced")
    mutate_row("R12", "model", "present", flip, "model byte changed")
    mutate_row("R13", "checksum", "present", flip, "checksum byte changed (whole image no longer sums to 0)")
    none = [a2 for a2 in addrs if shape_of[a2] == "none"]
    free, cov = [a2 for a2 in none if base["entries"][a2]["kind"] == "fill"], [a2 for a2 in none if base["entries"][a2].get("block")]
    if not free and not cov: cannot("R14 " + bd, "no row claimed absent is free or inside a block")
    for a2 in free[:1]:
        mm = bytearray(img); mm[im.parse_addr(a2)] = 0xE9; f2 = facts(bytes(mm), syms)
        check("R14 %s: a byte appears where the data file says nothing is at %s -> DISAGREE (baseline %s)" % (bd, a2, verdict(base, a2)), verdict(base, a2) == "AGREE" and verdict(f2, a2) == "DISAGREE", "image: %s" % next(x["image"] for x in f2["cmp"] if x["addr"] == a2))
    for a2 in cov:                                          # 0.95: the address lies inside a declared block (D434). Without that block's end in the map the same bytes are unexplained
        s2 = copy.deepcopy(syms); n2 = base["entries"][a2]["block"]; s2[n2 + "_end"] = im.parse_addr(a2); f2 = facts(img, s2)
        check("R14b %s: %s is covered by block %s; with a block that ends before it -> DISAGREE (baseline %s)" % (bd, a2, n2, verdict(base, a2)), verdict(base, a2) == "AGREE" and verdict(f2, a2) == "DISAGREE", "image: %s" % next(x["image"] for x in f2["cmp"] if x["addr"] == a2))
    blk = [a2 for a2 in addrs if shape_of[a2].startswith("block:")]
    if not blk: cannot("R18 " + bd, "no block row in the data file")
    for a2 in blk:                                          # the block row, both ways: a block wiped out, or bytes where the build has no block
        o2 = im.parse_addr(a2); had = base["entries"][a2]["kind"] != "fill"; mm = bytearray(img); mm[o2:o2 + 8] = (b"\xff" if had else b"\x01") * 8; f2 = facts(bytes(mm), syms)
        check("R18 %s: %s, %s -> DISAGREE (baseline %s)" % (bd, a2, "its block overwritten with FFh" if had else "bytes appear in a build without the block", verdict(base, a2)), verdict(base, a2) == "AGREE" and verdict(f2, a2) == "DISAGREE", "image: %s" % next(x["image"] for x in f2["cmp"] if x["addr"] == a2))
    # the stale rows this task fixed, driven the other way: the data file says the opposite of the bytes
    for tag, shape, claimed_now, claimed_wrong in (("R15", "iret", "present", "absent"),):
        c4 = copy.deepcopy(contract)
        for e in c4["entry_points"]:
            if shape_of[e["addr"]] == shape and e["status"] == claimed_now: e["status"] = claimed_wrong
        rows = im.compare_entries(c4, base["entries"])
        bad = [x["addr"] for x in rows if x["verdict"] == "DISAGREE"]
        n_iret = sum(1 for e in contract["entry_points"] if shape_of[e["addr"]] == shape)
        check("%s %s: data file says `%s` for every IRET row (the FF54 staleness) -> DISAGREE on all %d" % (tag, bd, claimed_wrong, n_iret), n_iret > 0 and len(bad) == n_iret, "DISAGREE rows %s" % bad)
    m = bytearray(img); st1e = syms["fd_dpt_def"]
    pat = im.STORES["1Eh"][0]
    k = bytes(m).find(pat); m[k + 5] ^= 0x10
    check("R16 %s: the INT 1Eh default store immediate changed -> store check fails (baseline ok)" % bd, base["stores"]["1Eh"]["ok"] and not im.store_facts(bytes(m), syms)["1Eh"]["ok"])
    m = bytearray(img); m[0xFFF5 + 3] = ord("9")
    check("R17 %s: BIOS date edited in place (10/12/26 -> 10/92/26 style) is caught against the pinned build date" % bd, verdict(facts(bytes(m), syms), "F000:FFF5") == "DISAGREE")
    # M15 tools10 (F-MATRIX-1 open item): moved() separates a FIXED ENTRY that moved off its address (L0 contract, must be 0) from a JMP target or vec_table handler
    # address that differs (informational: non-fixed handler code legitimately sits elsewhere in a fallback image).  Each mutation is on a COPY of the live FULL image.
    def mv(i2, s2=None, defs=None):
        if i2 != img:                                   # a mutated copy is rebalanced at F000:FFFF so the image still sums to 0 mod 256: only the intended row changes
            i2 = bytearray(i2); i2[0xFFFF] = (i2[0xFFFF] - sum(i2)) % 256; i2 = bytes(i2)
        try:
            return im.moved(base, img, i2, syms if s2 is None else s2, addrs, defs=defs)
        except Exception as e:
            return dict(error="%s: %s" % (type(e).__name__, str(e)[:160]))
    r0 = mv(img)
    check("M1 %s: FULL judged against itself: 0 fixed entries moved, 0 JMP targets differ, 0 vec handlers differ" % bd,
          (r0.get("fixed_entries_moved"), r0.get("entry_targets_differ"), r0.get("vec_handlers_differ")) == (0, 0, 0), json.dumps(r0)[:300])
    tgt = (off + 3 + int.from_bytes(img[off + 1:off + 3], "little", signed=True)) & 0xFFFF
    m = bytearray(img); m[off:off + 3] = b"\xFF\xFF\xFF"; m[off + 3] = 0xE9; m[off + 4:off + 6] = ((tgt - (off + 6)) & 0xFFFF).to_bytes(2, "little")
    r1 = mv(bytes(m))
    check("M2 %s: RED the JMP stub at the fixed entry %s shifted 3 bytes up (same handler, FFh at the fixed address) -> fixed_entries_moved 1, naming %s (old tool: only an ambiguous entries_moved)" % (bd, a, a),
          r1.get("fixed_entries_moved") == 1 and [x["addr"] for x in r1.get("fixed_entries_moved_at", [])] == [a], json.dumps(r1)[:300])
    m = bytearray(img); m[off + 1:off + 3] = ((tgt + 1 - (off + 3)) & 0xFFFF).to_bytes(2, "little")
    hv = next((i for i, r in enumerate(base["vec_table"]["rows"]) if r["handler_addr"] == "F000:%04X" % tgt), None)
    if hv is not None:
        o = syms["vec_table"] + 4 * hv + 2; m[o:o + 2] = (tgt + 1).to_bytes(2, "little")
    r2 = mv(bytes(m))
    check("M3 %s: RED the handler behind %s relocated (JMP target and its vec_table word +1, the stub still at its fixed address) -> fixed 0, targets differ 1, vec handlers differ %d" % (bd, a, hv is not None),
          r2.get("fixed_entries_moved") == 0 and r2.get("entry_targets_differ") == 1 and r2.get("vec_handlers_differ") == (hv is not None), json.dumps(r2)[:300])
    r3 = mv(img, dict(syms, vec_table=syms["vec_table"] + 4))
    check("M4 %s: RED an image byte-identical to FULL judged with a map from a different layout (vec_table 4 bytes off) is Refused, never a count of moves (the F-MATRIX-1 'moves where bytes were identical' class)" % bd,
          r3.get("error", "").startswith("Refused"), json.dumps(r3)[:300])
    # M15 tools11 (item 1): vec_table rows are paired by VECTOR NUMBER.  Baseline r0 (FULL against itself) has no renamed and no one-sided rows; each fixture is a COPY of FULL.
    vrows = base["vec_table"]["rows"]
    pair = next(((i, j) for i in range(len(vrows)) for j in range(i + 1, len(vrows)) if vrows[i]["handler"] != vrows[j]["handler"]), None)
    if pair is None:
        cannot("V1 %s" % bd, "no two vec_table rows with different handlers: population empty")
    else:
        i, j = pair; vt0 = syms["vec_table"]
        m = bytearray(img)
        m[vt0 + 4 * i:vt0 + 4 * i + 2], m[vt0 + 4 * j:vt0 + 4 * j + 2] = img[vt0 + 4 * j:vt0 + 4 * j + 2], img[vt0 + 4 * i:vt0 + 4 * i + 2]
        rv = mv(bytes(m))
        check("V1 %s: RED vector numbers of rows %d and %d swapped (%s<->%s; the handler words stay, so %s now runs %s) -> S8 sees both vectors renamed (FULL itself: %d renamed)" % (
              bd, i, j, vrows[i]["vec"], vrows[j]["vec"], vrows[i]["vec"], vrows[j]["handler"], len(renamed(r0))),
              not renamed(r0) and sorted(x["vec"] for x in renamed(rv)) == sorted([vrows[i]["vec"], vrows[j]["vec"]]) and not rv.get("vec_one_sided"), json.dumps(rv.get("vec_handlers_differ_at", rv))[:300])
    used = {int(r["vec"][:-1], 16) for r in vrows}
    spare = next((v for v in range(0xFF, 0x1F, -1) if v not in used), None)
    k0 = len(vrows) - 1; vt0 = syms["vec_table"]
    m = bytearray(img); m[vt0 + 4 * k0:vt0 + 4 * k0 + 2] = (spare * 4).to_bytes(2, "little")
    gone = vrows[k0]["vec"]
    for tag, defs in (("no switch", None), ("every switch name", ["-D" + n for n in im.switch_names()])):
        ru = mv(bytes(m), defs=defs)
        check("V2 %s: RED the last vec_table row renumbered %s -> %02Xh (no switch removes %s in the source), judged with %s -> 2 unexplained one-sided vectors (FULL itself: %d)" % (bd, gone, spare, gone, tag, len(unexplained(r0))),
              not unexplained(r0) and r0.get("vec_one_sided") == 0 and sorted((x["vec"], x["side"]) for x in unexplained(ru)) == sorted([(gone, "FULL only"), ("%02Xh" % spare, "this image only")]),
              json.dumps(ru.get("vec_one_sided_at", ru))[:300])
    # instrument: determinism and footprint
    img2 = im.build(bd)
    check("I1 %s: a second build of the same tree is byte-identical (a nonzero switch footprint is therefore a real difference)" % bd, img2 == img and im.diff_footprint(img, img2)["identical"])
    m = bytearray(img); m[0x1234] ^= 1
    check("I2 %s: diff_footprint sees a one-byte change" % bd, im.diff_footprint(img, bytes(m))["differing_bytes"] == 1 and not im.diff_footprint(img, bytes(m))["identical"])
# switch identity, one real build per switch name found by grep, on every board; the population must be non-empty
sw = im.switch_names()
if not sw:
    cannot("S1 switch names", "no M15_NO_* name found in src/ or boards/: empty population")
else:
  for bd in BOARDS:   # M15 tools9: every board (the neat board takes none of the switches, pb686 does: S4/S5 are only non-vacuous where a switch changes bytes)
      img = im.build(bd); d, out, cfg = im.board_outputs(bd)
      full = im.facts_for_image(img, im.read_map(d / "symbols.map"), addrs)
      res = im.switch_identity(bd, img, full, addrs)
      check("S1 %s: a footprint is measured for each of the %d switch names (len(im.switch_names())) plus the all-defined image" % (bd, len(sw)), set(res) == set(sw) | {"(all defined)"}, json.dumps({k: v["differing_bytes"] for k, v in res.items()}))
      check("S2 %s: the FULL image is restored after the switch builds" % bd, im.build(bd) == img)
      # M15 tools9: the all-off image is built identity-neutral (ATLAS_STAMP_PLAIN); each check below is derived from the live switch population
      allr = res["(all defined)"]
      check("S3 %s: all-off image (%d switches) built with STAMP_PLAIN, not refused at the banner limit; its banner equals the FULL banner (names no switch)" % (bd, len(sw)), allr["banner_same"], json.dumps(allr))
      try:
          im.build(bd, ["-D" + n for n in sw]); nonplain_ok = True
      except im.Refused as e:
          nonplain_ok = False
      one = next(n for n in sw if res[n]["differing_bytes"] > 0) if any(res[n]["differing_bytes"] > 0 for n in sw) else None
      check("S4 %s: RED a single-switch (non-plain) build names its switch (banner differs from FULL), so STAMP_PLAIN is what makes S3 true (non-plain all-off build accepted: %s)" % (bd, nonplain_ok), one is None or not res[one]["banner_same"], "switch %s" % one)
      anydiff = [n for n in sw if res[n]["differing_bytes"] > 0]
      check("S5 %s: RED the comparison still sees a real difference: %d switch(es) change bytes singly, so the all-off image must differ from FULL (%s bytes)" % (bd, len(anydiff), allr["differing_bytes"]), not anydiff or allr["differing_bytes"] > 0, anydiff)
      pa = im.build(bd, ["-D" + n for n in sw], plain=True)
      pb = im.build(bd, ["-D" + n for n in sw], plain=True)
      mm = bytearray(pa); mm[0x1234] ^= 1
      check("S6 %s: all-off plain image is deterministic (two builds identical) and diff_footprint vs a one-byte-mutated copy sees it" % bd, pa == pb and im.diff_footprint(pa, pb)["identical"] and im.diff_footprint(pa, bytes(mm))["differing_bytes"] == 1)
      # M15 tools10: the L0 contract across every fallback image: no fixed entry leaves its address; what differs is handler placement, each the SAME handler name at another address
      bad = {n: [x["addr"] for x in r.get("fixed_entries_moved_at", [])] for n, r in res.items() if r.get("fixed_entries_moved") != 0}
      check("S7 %s: every switch image and the all-off image keep every fixed entry at its address (fixed_entries_moved 0 in all %d rows)" % (bd, len(res)), not bad, json.dumps(bad))
      ren = {n: renamed(r) for n, r in res.items()}
      ren = {n: v for n, v in ren.items() if v}
      check("S8 %s: every differing JMP target / vec handler (vec_table paired by vector number) is the same handler name at another address (all-off: %s targets, %s vec handlers differ, informational)" % (bd, allr.get("entry_targets_differ"), allr.get("vec_handlers_differ")),
            all("vec_handlers_differ_at" in r for r in res.values()) and not ren, json.dumps(ren)[:400])
      # M15 tools11 (item 1): a vector in one image only is allowed only when the switch under test removes it in the source (its %ifndef M15_NO_<G> encloses the VEC row or the handler)
      une = {n: unexplained(r) for n, r in res.items()}
      une = {n: v for n, v in une.items() if v}
      wrong = {n: [x["vec"] for x in r.get("vec_one_sided_at", []) if x.get("explained_by") and (x["explained_by"] not in sw if n == "(all defined)" else x["explained_by"] != n)] for n, r in res.items()}
      wrong = {n: v for n, v in wrong.items() if v}
      osd = {n: ["%s %s by %s" % (x["vec"], x["side"], x["explained_by"]) for x in r["vec_one_sided_at"]] for n, r in res.items() if r.get("vec_one_sided_at")}
      check("S9 %s: every vector present in one image only is removed, in the source, by the switch under test (one-sided: %s)" % (bd, json.dumps(osd)), all("vec_one_sided_at" in r for r in res.values()) and not une and not wrong, json.dumps([une, wrong])[:400])
      # S10: the real switch that removes a vector (derived from the live results, never named here), re-judged both ways on its own image and map
      remover = next((n for n in sw if any(x.get("explained_by") == n for x in res[n].get("vec_one_sided_at", []))), None)
      other = next((n for n in sw if n != remover), None)
      if remover is None or other is None:
          cannot("S10 %s" % bd, "no live switch removes a vector (or no second switch to judge it with): population empty")
      else:
          rimg, rsyms = im.build_with_map(bd, ["-D" + remover])
          fimg, fsyms = im.build_with_map(bd)
          ffacts = im.facts_for_image(fimg, fsyms, addrs)
          ok_own = im.moved(ffacts, fimg, rimg, rsyms, addrs, fsyms, defs=["-D" + remover])
          ok_none = im.moved(ffacts, fimg, rimg, rsyms, addrs, fsyms, defs=None)
          ok_oth = im.moved(ffacts, fimg, rimg, rsyms, addrs, fsyms, defs=["-D" + other])
          check("S10 %s: the real %s image judged with its own switch PASSes (0 renamed, 0 unexplained, %d one-sided explained); the SAME image judged with no switch, or with %s, FAILs (unexplained %d / %d)" % (
                bd, remover, ok_own["vec_one_sided"], other, len(unexplained(ok_none)), len(unexplained(ok_oth))),
                ok_own["vec_one_sided"] > 0 and not renamed(ok_own) and not unexplained(ok_own) and unexplained(ok_none) and unexplained(ok_oth) and not renamed(ok_none),
                json.dumps(ok_own["vec_one_sided_at"])[:300])
      im.build(bd)

# E1 (2026-10-24, premerge on 628fea8: switch matrix SWP-02 "S8 renamed: [('18h', 'int18', 'TRC_CNT')]"): a map constant whose VALUE equals a code address never names
# that code. A synthetic map in the NASM layout (constants first, one column; labels after, two columns): TRC_CNT equ 3FF0h and int18 at F000:3FF0, a one-row vec_table.
import tempfile
with tempfile.TemporaryDirectory() as td:
    mp = pathlib.Path(td) / "symbols.map"
    mp.write_text("---- No Section ----\n\nValue     Name\n00003FF0  TRC_CNT\n00003FF2  TRC_CNT2\n00000001  VEC_N\n\n---- Section .text ----\n\n"
                  "Real              Virtual           Name\n            0100              0100  vec_table\n            3FF0              3FF0  int18\n", encoding="utf-8")
    sy = im.read_map(mp)
    img = bytearray(b"\xff" * 0x10000)
    img[0x100:0x104] = (0x18 * 4).to_bytes(2, "little") + (0x3FF0).to_bytes(2, "little")
    vt = im.vector_table(bytes(img), sy)["rows"]
    n_exact, n_skew = im.name_of(sy, "F000:3FF0"), im.name_of(sy, "F000:3FF4")
    check("E1 an equ at a code address (TRC_CNT = 3FF0h, int18 at F000:3FF0) never names it: vec_table row, exact name, and the nearest-below name of F000:3FF4 (TRC_CNT2 = 3FF2h is nearer)",
          [r["handler"] for r in vt] == ["int18"] and n_exact == "int18" and n_skew == "int18+4", "vec_table %s; exact %s; skew %s" % ([r["handler"] for r in vt], n_exact, n_skew))
print("RESULT %d FAIL, %d COULD-NOT-RUN" % (fails, cnr))
sys.exit(1 if fails else (2 if cnr else 0))
