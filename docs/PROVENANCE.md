<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Provenance (2026-12-14)

Public wording: Atlas 286 is an open-source PC/AT-compatible BIOS, written from scratch.

Do not describe its history as clean-room. The facts are in internal engineering record, not published (frozen 2026-10-26). In short: the code was written by AI sessions that also wrote the research notes; private reading of vendor disassembly was allowed as prior art until 2026-10-25 and then stopped; three breaches were reported by the project itself. Licence and legal questions are for counsel and the owner, not for this repository's tooling. The owner authorized publication on 2026-12-13, subject to the release gates, which include a mechanical comparison of the release against vendor BIOS code. That comparison is technical evidence, not legal clearance.

Two storage files, `src/storage/ata.inc` and `src/storage/geometry.inc`, were first written in the owner's earlier private Atlas286 project, where they were MIT licensed under BarelyBooting.com, the owner's own project identity. Copyright in them, as in the rest of Atlas 286, is held by Tony Atkins.

## The RC1 vendor comparison (2026-12-14)

Before RC1 was published, its release images and source were compared mechanically with a corpus of vendor BIOS images and GPL BIOS sources. A separate session that does not write Atlas code ran the comparison. It used six methods: byte runs, strings, source tokens, instruction sequences, data tables and control flow. Each method first had to find a planted match and ignore a planted non-match, and a synthetic negative control produced no matches.

Almost all of the 13,447 findings were standard interface tables or common instruction sequences that any PC BIOS contains. 44 needed a decision, and the owner ruled on them (D384):

- **A POST message** shared a short stock phrase with a vendor message. It was reworded ("CMOS check failed: defaults restored. See Setup."), with no change in behaviour. The reworded message was compared again. Two findings remained where the comparison treats it and the message before it ("CMOS settings valid") as one block; inside them every match is a common word or short phrase, the longest 14 bytes. The owner kept the stricter block reading, recorded the two as incidental and accepted the comparison as complete for RC1 (D385).
- **The 8x8 font** matched runs of a few simple glyphs in some of the 4,155 font tables found. No table is close overall. The owner ruled these incidental and kept the font (details in `docs/FONT-PROVENANCE.md`).
- **The INT 15h C0h configuration table** holds values that IBM's published BIOS interface defines and that software reads to identify an AT. It is now treated as an interface table, and its values are unchanged.

This is technical evidence from one comparison against one corpus. It is not legal clearance, and it does not show that no similarity exists anywhere else.
