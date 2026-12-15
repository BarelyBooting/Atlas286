<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# How Atlas 286 was developed, and what that means for trust

Atlas 286 was written with heavy AI assistance. Nearly all of the source, the tests and the research notes in `kb/` were produced by AI coding sessions (Claude, from Anthropic) working under the direction of the repository owner. The owner set the goals, decided scope, and was present for the hand-operated hardware steps. The owner is not a professional BIOS developer, and this is a hobby project. You should know this before you flash it.

Some numbers, taken from the private development history (this public repository starts from a single commit, so the commands below only reproduce them there): the history has 1422 commits (`git log --oneline | wc -l`, 2026-10-04 to 2026-12-13), all under the owner's git identity. 1205 of them carry a `Co-Authored-By: Claude` line (`git log --format=%B | grep -c "^Co-Authored-By: Claude"`). The trailer was not added to every commit, so the other 217 are not a record of human-written code. The private tree has 173 test scripts (`ls tests/test_*.py | wc -l`); the public export carries a subset of them.

## What checked the code

| Kind of check | What it covers | Evidence class |
|---|---|---|
| Automated tests on a CPU model | The scripts in `tests/` run the BIOS on a 286 model built on the Unicorn emulator, with models of the IDE controller, floppy controller, keyboard controller, CMOS and so on. Many have a deliberate "red build" with a known bug switched on, to show the test notices it. | [U] |
| Static scans | A scan that the ROM contains no 386 instruction, an image layout and free-space check, build identity and reproducibility checks. | [S], [U] |
| Register fuzzing | `tools/regfuzz.py` and `tools/regfuzz2.py` call the BIOS services with seeded random register values and check the results against the project's own contract matrix. | [U] |
| 86Box | Boots and runs DOS and test programs on an emulated 286 board. ATAPI, El Torito and the second IDE channel have been tried only here. | [E] |
| Real hardware | One Packard Bell PB686 with One ROM devices in place of the BIOS chips. Sessions are recorded in internal engineering record, not published and `docs/QUALIFICATION-0.9.md`. Some steps were run by AI sessions through bench scripts under the owner's authorization, others by hand with the owner there. | [I] |
| Review by other AI sessions | Design, security and code reviews are recorded in `docs/`. Their authors were AI, so they are another look from the same kind of reviewer, not an independent one. | [S] |

The model and the emulator checks were written by the same kind of author as the code, so they can share a misreading with the code they test. Real hardware is the check that does not share it, and it is the thinnest one here.

## What was not done

- No independent human code review. This repository records none. If a person reviews it, that will be recorded here.
- Real hardware coverage is one machine, running from One ROM devices. The burned-EPROM path has not been qualified. Anything that passed only on the model or in 86Box is a model or emulator result, not a hardware result.
- The test machine has open faults (E1, an intermittent I/O channel check halt, and P1, a RAM parity fault). The owner accepts E1 as a known issue; its cause is suspected to be the hardware but has not been shown. Hardware results come with that caveat. See `docs/KNOWN-LIMITATIONS.md`.
- Provenance is not settled. See `docs/PROVENANCE.md` for what is and is not claimed. The public description is only that Atlas is an open-source PC/AT-compatible BIOS, written from scratch.

## Licensing

The project was developed with substantial AI assistance. The stated licenses apply to rights held by the copyright holder. No exclusive copyright is asserted over material that is not independently eligible for copyright protection. This is not a legal determination that AI-generated material is copyrightable. AI provider terms do not establish copyrightability or guarantee that nothing infringes. Questions about who holds rights in AI-assisted work, and about the project's provenance, stay open; see `docs/PROVENANCE.md`.

## Before you fit it

If you are going to fit it, treat it as a preview of a hobby project: keep your original chips, follow `docs/INSTALL-AND-RECOVERY.md`, and prefer a machine you can afford to have down. If you read code, reports of anything you find are welcome (`CONTRIBUTING.md`).
