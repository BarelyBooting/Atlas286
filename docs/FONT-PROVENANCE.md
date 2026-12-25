<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Atlas 286 original 8x8 font: provenance record (C1, D18 V2)

**What.** 128 glyphs, character codes 00h-7Fh, 8x8 pixels each (1,024 bytes in the ROM), used by the built-in INT 10h when text is drawn in the CGA graphics modes (4, 5, 6). Characters 80h-FFh come from the table INT 1Fh points at (empty after POST, or what GRAFTABL / a program installs), exactly as on a 1984 AT.

**Source of truth.** `src/core/font/font8x8.txt`: one readable ASCII-art block per glyph (`#` pixel, `.` clear, 8 rows of 8, the first column is the leftmost pixel). `tools/c1/mkfont.py` validates it (exactly 00h-7Fh once each, in order; 8 rows; 8 columns; only `.` and `#`; anything else is an error and stops the build) and generates `build/font8x8.inc`, which `tools/build.py` regenerates on **every** build and which is never committed. There is no other font anywhere in the repository and no font bytes in any script.

## Policy (the owner, 2026-10-12, decision D74)

This is Atlas's font, kept as drawn. The owner, in chat, 2026-10-12: "Keep the custom Atlas 8x8 font. Don't replace it with Dominus. Don't expand it to CP437 just because you can. Don't add 8x14/8x16 fonts unless an actual BIOS hardware/compatibility requirement appears that needs them. The elegance here is that Atlas contains only the 1 KB it actually needs, and uses the historical mechanism for everything else." If Atlas later supports a video setup where the BIOS truly must supply an 8x14 or 8x16 character generator because the adapter doesn't, that question is revisited, and the preference recorded now is Atlas 8x14/8x16 siblings drawn in this same style, not a font imported from anyone else.

## Character sheet

All 128 glyphs of the Atlas 8x8 font, 00h-7Fh, with their hex codes (internal engineering record, not published)

A text sample drawn with the Atlas 8x8 font (internal engineering record, not published)

Both pictures are generated from `src/core/font/font8x8.txt` by `python tools/c1/fontsheet.py`, which uses the Atlas font for every pixel, the hex labels included, and writes the PNG bytes itself. `python tools/c1/fontsheet.py --check` regenerates them in memory and fails if either committed picture differs from the source; driven both ways on 2026-10-12 (absent pictures FAIL, a one-pixel change to 41h in a copy of the source FAILs, the committed pictures PASS). Re-run the generator in the same commit as any change to the source.

## Statement

- **Drawn from scratch.** Every glyph was drawn by hand, as ASCII art, on **2026-10-08**, by the Atlas author (Claude Sonnet 5.5, working for the owner), from the identity of the character (what the letter, digit, punctuation mark or symbol is), in a deliberately different construction from the common PC fonts: letters and digits are a **5-wide dot-matrix design in columns 0-4** (M, W, m, w use column 5), cap height 7 rows, descenders on row 7; the symbols for codes 01h-1Fh use all 8 columns and are my own shapes (a smiley is a ring with two eyes and a mouth, the arrows have open heads, and so on).
- **What was open while drawing:** nothing but the text file being written. No ROM image, no screenshot, no font file, no BIOS listing, no open-source font. Nothing was traced, converted or copied.
- **The honest limit.** The author is a language model and has certainly *seen* common PC fonts in training. Drawing "from character identity" therefore cannot be proved clean by introspection. That is why the drawing was **checked against real fonts after the fact**, and why the check is a gate (below), not a formality. The first draft **failed** it.

## The non-copying check (the evidence)

The comparison recorded below was run outside this public tree. The comparison tool (`fontcheck.py`) and vendor BIOS corpus are not included here; the public test file `tests/test_c1_font.py` records the comparison checks in rows F7-F9. The recorded run compared the font with every 128 x 8 character table found in the private corpus. **It printed counts and glyph codes only; no corpus byte was stored, printed or kept, and no 8-byte search key from any vendor font was embedded** (tables are found by structure: blank glyphs 00h and 20h, every capital and digit non-blank with an empty bottom row). It is a *negative* check ("is not identical"), never a source.

| run | reference tables | result |
|---|---|---|
| first draft, run 1 (22 tables located by a search key, since removed) | 22 | **FAILED**: 9 glyphs identical at the same code to a reference glyph (07h, 08h, 0Fh, 11h, 12h, 13h, 17h, 1Dh, 5Fh), 6 more within 2 pixels (01h, 02h, 18h, 1Ah, 2Ch, 3Dh): simple symbols that anyone draws the same way |
| after redrawing those, run 2 | 22 | still 2 identical (10h, 11h: stepped triangles), 18h/19h identical to a table's arrows; redrawn again |
| run 3 | 22 | 0 identical at the same code, 0 identical at another code, smallest distance 3 pixels |
| structural search, the final font | **224** distinct tables found in 6,952 corpus files | the 5Fh underscore (full row 6) and the 2 x 2 bullet / thick bar coincided with glyphs of some tables; redrawn (5Fh two thick rows, 07h a 3 x 3 square, 16h a bar of 6 pixels, 27h and 08h adjusted). **Final: 0 glyphs identical to any reference glyph at the same code (non-blank), 0 identical to a glyph at a different code, every glyph at least 3 pixels away from the reference glyph of its own code** (recorded external comparison; see `tests/test_c1_font.py`) |

The two blank glyphs (00h NUL and 20h space) are excluded: an empty cell is an empty cell in every font. The gate in `tests/test_c1_font.py` demonstrates that it **can fail**: an exact copy of a reference table is flagged (126 identical glyphs) and a copy with one pixel changed per glyph is flagged by the distance rule (rows F9); malformed sources are refused by the parser (row F6). If the corpus is absent the rows print COULD-NOT-RUN, never PASS.

**What the check does not prove.** That nobody has ever drawn a similar glyph (single letters of a plain 5 x 7 matrix coincide with many fonts by construction; the 95 printable ASCII glyphs here are close to the ordinary dot-matrix shapes of those letters in places, which is unavoidable and is not a copy of any table), or that the corpus holds every font. A reviewer who wants the look changed can edit the source file; nothing else needs to change.

## Rules that keep it clean

- `src/core/font/font8x8.txt` is the only font input; it is hand-edited. Any change goes through the same two gates: `python tests/test_c1_font.py` and the full `tests/test_c1.py`.
- No font file from any vendor, emulator or open-source project is to be added; "converted" fonts count as copies (SYNTHESIS.md already rejected the font8x8 / VileR / GPL-recreation / Modern DOS families for provenance reasons).
- The ROM bytes are checked against the source in the harness (`C1-20a`), every glyph is drawn through the ROM in all three graphics modes and compared with the source pixel for pixel (`C1-14a`), and read back through AH=08h (`C1-14b`).
- **Now (the owner, 2026-10-12, D74):** the look is settled: this font is kept as Atlas's 8x8 font (see Policy above). *Superseded 2026-10-12:* "the owner may want a say in the look (roadmap C1 item 6): this is the first drawing, not a final design."

## M18.1 redraw (2026-10-31, D266, D267)

Ten glyphs were redrawn on 2026-10-31 from the code point and the CP437 character only, before the current entries for those codes were looked at (AR-85 item 1, D266): 04h, 0Ch, 15h, 16h, 1Eh, 1Fh, 2Ch, 2Dh, 2Eh and 5Fh. The comma (2Ch) was drawn a third time so that it differs from the M18 shape by more than one bit; it differs by 7 (AR-88, D267). Four kept their shapes: 2Bh, 54h, 55h and 5Eh. Their shapes are forced by the 5-wide grid, they were reviewed to B, and they have no RED (AR-88).

The new shapes are the main glyphs of `src/core/font/font8x8.txt`. The M18 shapes of the ten sit in its `%alt M18_NO_RELABEL` section, which only a build with `-DM18_NO_RELABEL` assembles (`tools/c1/mkfont.py`). `tests/test_m18_relabel.py` checks the font bytes of both builds, and `tests/test_c1_font.py` F5a checks the generated include. The non-copying comparison was run outside the public tree (D195, D197), as for the rest of the font.

## RC1 vendor comparison (2026-12-14, D384)

The RC1 release gate compared the release images with a corpus of vendor BIOS images (gate 8, run in a separate session that never writes Atlas code). Its font measurements, for the font as released:

- 4,155 8x8 character tables were located in 1,676 corpus files.
- 8 glyphs are identical at the same code to a glyph in at least one of those tables: 00h and 20h (blank), and 04h, 16h, 1Eh, 1Fh, 2Ch and 5Fh. No single table shares more than 7. One glyph (5Fh) is identical to a glyph at another code.
- The closest whole table still differs from the Atlas font in 1,932 of its 8,192 pixels.
- The comparison's value rule (8 or more equal bytes in a row) found 28 runs in the font region, each in low-detail glyphs and their neighbours (blank cells, simple symbols, punctuation, a few letters). The font is never cleared automatically, so these runs were left for the owner.

**Ruling (the owner, 2026-12-14, D384):** the similarities are incidental for RC1 and the font is kept as drawn, with no redraw. The basis is the creation history above, these measurements, the small 8 x 8 cell (a comma or an underscore has very few sensible shapes in it) and the absence of any close whole-font match. As with the rest of this record, this is technical evidence about one comparison, not a legal determination.
