#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""M17 differential identity (D122 item 3): the M16 CONFIGURATION of a tree, derived, never typed.

    python tools/m17cfg.py [--root DIR]        prints the switch population, the manifest check and the M16-configuration defines
                                               exit 0 = consistent (or a tree with neither, see below), 2 = refused

M17 may differ from M16 only where an approved M17 change requires it (the owner, D122 item 3).  Each approved byte-changing M17 change has a fallback switch
M17_NO_<NAME> in src/ or boards/: defining it builds exactly the M16 code for that change.  tools/m17_changes.json lists every switch with its commit(s),
review item, decision and reason.  "Every M17_NO_* defined" is the M16 configuration; the old rulers (tools/m16_identity.py, tests/test_m15_a1.py N,
tests/test_m15_b3.py N, tools/matrix/switchmatrix.py identity rows) build their candidate side in it and still demand the exact M15/M16 bytes.

The population is a grep of src/ and boards/ (.asm/.inc) for M17_NO_* (as tools/relcheck.switch_population does for M15_NO_*).  m16_config() refuses
(raises Refused) when:
  - tools/m17_changes.json exists but the population is empty, or the manifest lists no switch (an empty population on an M17 tree is a refusal);
  - the population is not empty but there is no manifest;
  - a switch in the source is not in the manifest, or a manifest entry has no switch in the source;
  - a name is in the source only in comments: no %ifdef / %ifndef / %elifdef / %elifndef tests it (a dead or misspelt switch);
  - a manifest entry lacks a field or names a switch twice.
A tree with NEITHER a manifest NOR a switch (M16 and earlier) has no M16 configuration to build: m16_config() returns state 'none' and no defines,
so the old rulers behave exactly as before there.
0.96: a tree where the ROM monitor and console redirection are an option (`%ifdef ATLAS_MONITOR`, off unless named) also gets -DATLAS_MONITOR in both
configurations: the old bytes have them in."""
import argparse, json, pathlib, re, sys

PREFIX = "M17_NO_"
NAME_RX = re.compile(r"\bM17_NO_[A-Z0-9_]*[A-Z0-9]\b")
DIRECTIVE_RX = re.compile(r"(?im)^\s*%(?:ifn?def|elifn?def)\s+(M17_NO_[A-Z0-9_]*[A-Z0-9])\b")
MANIFEST = "tools/m17_changes.json"
FIELDS = ("switch", "commits", "review", "decision", "reason")
# M18 (D178, the owner's AR-13): the byte-changing M18 items have their own family, M18_NO_* listed in tools/m18_changes.json, checked by the same rules.
# The M16 configuration is EVERY switch of both families defined, and it still builds the M15/M16 bytes of m15ref.  A tree with no M18 manifest and no
# M18_NO_* switch (M17 and the start of M18) simply has no M18 family.
# M19 (AR-112 item 2, D305): M19_NO_* in tools/m19_changes.json, the same rules. Every switch of every family defined is still the M16 configuration;
# with every M19_NO_* defined a board builds the M18.1 bytes (b6093b21), checked by tests/test_m19_identity.py.
FAMILIES = (("M17_NO_", MANIFEST), ("M18_NO_", "tools/m18_changes.json"), ("M19_NO_", "tools/m19_changes.json"))


def _rxs(prefix):
    if prefix == PREFIX:
        return NAME_RX, DIRECTIVE_RX
    return (re.compile(r"\b%s[A-Z0-9_]*[A-Z0-9]\b" % prefix),
            re.compile(r"(?im)^\s*%%(?:ifn?def|elifn?def)\s+(%s[A-Z0-9_]*[A-Z0-9])\b" % prefix))


class Refused(Exception):
    pass


def option_defs(root):
    """0.96: the OFF-by-default options of the tree at root that the old images have in"""
    rx = re.compile(r"(?m)^\s*%ifdef\s+ATLAS_MONITOR\b")
    return ["-DATLAS_MONITOR"] if any(rx.search(t) for _, t in _texts(root)) else []


def _texts(root):
    root = pathlib.Path(root)
    for sub in ("src", "boards"):
        d = root / sub
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if f.suffix.lower() in (".asm", ".inc"):
                yield f, f.read_text(encoding="utf-8", errors="replace")


def switch_population(root, prefix=PREFIX):
    """{name: {'files': [...], 'directive': bool}} for every <prefix>* name (default M17_NO_*) in root/src and root/boards"""
    name_rx, dir_rx = _rxs(prefix)
    out = {}
    for f, t in _texts(root):
        names = set(name_rx.findall(t))
        dirs = set(dir_rx.findall(t))
        for n in names:
            e = out.setdefault(n, dict(files=[], directive=False))
            e["files"].append(str(f.relative_to(root)).replace("\\", "/"))
            e["directive"] |= n in dirs
    return out


def load_manifest(root, manifest=MANIFEST, prefix=PREFIX):
    """-> list of entries, or None when there is no manifest file.  Malformed = Refused."""
    name_rx = _rxs(prefix)[0]
    p = pathlib.Path(root) / manifest
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise Refused("%s is not JSON: %s" % (manifest, e))
    ents = d.get("switches") if isinstance(d, dict) else None
    if not isinstance(ents, list):
        raise Refused("%s: 'switches' must be a list" % manifest)
    seen = set()
    for i, e in enumerate(ents):
        if not isinstance(e, dict):
            raise Refused("%s: entry %d is not an object" % (manifest, i))
        miss = [k for k in FIELDS if not e.get(k)]
        if miss:
            raise Refused("%s: entry %d (%s) lacks %s" % (manifest, i, e.get("switch"), ", ".join(miss)))
        if not name_rx.fullmatch(e["switch"]):
            raise Refused("%s: entry %d: %r is not an %s* name" % (manifest, i, e["switch"], prefix))
        if e["switch"] in seen:
            raise Refused("%s: %s is listed twice" % (manifest, e["switch"]))
        if not isinstance(e["commits"], list) or not all(isinstance(c, str) and re.fullmatch(r"[0-9a-f]{7,40}", c) for c in e["commits"]):
            raise Refused("%s: %s: 'commits' must be a list of commit ids" % (manifest, e["switch"]))
        seen.add(e["switch"])
    return ents


def check_family(root, prefix=PREFIX, manifest=MANIFEST):
    """-> (problems, population, manifest entries or None) for one switch family.  problems = [] means consistent."""
    pop = switch_population(root, prefix)
    ents = load_manifest(root, manifest, prefix)
    probs = []
    if ents is None:
        if pop:
            probs.append("%d %s* switch(es) in src/boards but no %s: %s" % (len(pop), prefix, manifest, " ".join(sorted(pop))))
        return probs, pop, ents
    if not ents:
        probs.append("%s lists no switch (an empty population is a refusal)" % manifest)
    if not pop:
        probs.append("%s exists but a grep of src/ and boards/ finds no %s* switch (an empty population is a refusal)" % (manifest, prefix))
    man = {e["switch"] for e in ents}
    for n in sorted(set(pop) - man):
        probs.append("switch %s is in %s but not in %s" % (n, ", ".join(pop[n]["files"]), manifest))
    for n in sorted(man - set(pop)):
        probs.append("%s lists %s, which no file in src/ or boards/ has" % (manifest, n))
    for n in sorted(pop):
        if not pop[n]["directive"]:
            probs.append("%s appears in %s but no %%ifdef/%%ifndef/%%elifdef/%%elifndef tests it (a dead or misspelt switch)" % (n, ", ".join(pop[n]["files"])))
    return probs, pop, ents


def check(root):
    """-> (problems, population, manifest entries or None) over every family (FAMILIES): the M17_NO_* family as before, plus the M18_NO_* family when
    the tree has one.  An M18 family on a tree without the M17 manifest is a problem (the M16 configuration is defined by the M17 contract)."""
    probs, pop, ents = check_family(root, PREFIX, MANIFEST)
    pop, ents = dict(pop), (list(ents) if ents is not None else None)
    for prefix, manifest in FAMILIES[1:]:
        p2, pop2, ents2 = check_family(root, prefix, manifest)
        probs += p2
        if ents2 is None and not pop2:
            continue
        if ents is None:
            probs.append("%s (or a %s* switch) on a tree with no %s: there is no M16 configuration to extend" % (manifest, prefix, MANIFEST))
            continue
        pop.update(pop2)
        ents += list(ents2 or [])
    return probs, pop, ents


def m16_config(root):
    """-> dict(state='m17'|'none', switches=[...], defs=['-DM17_NO_X', ...]) (every M17_NO_* and, since D178, every M18_NO_*).  Refused on any inconsistency (see the module text)."""
    probs, pop, ents = check(root)
    if probs:
        raise Refused("; ".join(probs))
    if ents is None:
        return dict(state="none", switches=[], defs=[])
    sw = sorted(pop)
    return dict(state="m17", switches=sw, defs=["-D" + n for n in sw] + option_defs(root))


def m17_config(root):
    """D228 item 5 (D164 item 3): -> dict(state='m18', switches=[...], defs=['-DM18_NO_X', ...]), every M18_NO_* switch and nothing else.  Built with these
    defines the tree must give the bytes of the M17 tag (tools/m16_identity.py --config m17, against the reference set made from refs/tags/m17-release, D230 item 4).  Refused on
    any inconsistency, and on a tree with no M18_NO_* switch (an empty population is a refusal, never a pass)."""
    probs, pop, ents = check(root)
    if probs:
        raise Refused("; ".join(probs))
    pfx = FAMILIES[1][0]
    # M19 (D305): the M17 configuration is every switch from M18 on (M18_NO_* and every later family), so later code is folded back too
    sw = sorted(n for n in pop if not n.startswith(PREFIX))
    if not [n for n in sw if n.startswith(pfx)]:
        raise Refused("no %s* switch in src/boards: there is no M17 configuration to build" % pfx)
    return dict(state="m18", switches=sw, defs=["-D" + n for n in sw] + option_defs(root))


def m16_config_defs(root):
    """the M16-configuration defines of the tree at root: () on a tree with no M17 contract (M16 and earlier); Refused on an inconsistent tree"""
    return tuple(m16_config(root)["defs"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="the M16 configuration (every M17_NO_* defined) of a tree")
    ap.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    a = ap.parse_args(argv)
    try:
        c = m16_config(a.root)
    except Refused as e:
        print("REFUSED:", e)
        return 2
    if c["state"] == "none":
        print("no %s and no M17_NO_* switch in src/boards: no M16 configuration (an M16 or earlier tree)" % MANIFEST)
        return 0
    print("M16 configuration: %d switch(es), manifest and source agree" % len(c["switches"]))
    print(" ".join(c["defs"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
