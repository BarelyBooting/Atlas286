<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# POST codes, beep patterns and the error policy (B3)

**Status 2026-10-08. Source + Unicorn model (U) + 86Box (E); nothing here has run on the PB686 (I).** Serves the approved goal (a universal 286 BIOS that tells the truth about a machine that is not healthy). Own code (D2).
The two tables below are **generated from the ROM source** by `python tools/b3/gen_postcodes.py --write` (conditions from the `COND` table in `src/core/postcodes.asm`, checkpoints from the `POST 0xNN ; comment` lines of `src/core/post.asm`, message texts from the `s_...: db '...'` lines they point at). `tests/test_b3.py` regenerates them and fails if this file differs, so **do not edit the generated blocks by hand**; edit the source and regenerate. The prose outside the markers is hand-written.

## 1. How a failure is reported
Every failure path prints its message through `post_say` (SI = the message label). If the label is in the table, in this order:
1. **Checkpoint:** `OUT 80h, code` (a POST card shows the last code; after a fatal error it stays).
2. **Serial line** (only while the COM1 POST mirror is on, i.e. Setup "Serial mirror" not Off, before the break-in window ends): an empty line, then `POSTERR <code hex> <class F|N> <id>` and CR LF. One parseable line per condition; the human text follows on the next line, as before B3. Conditions that happen before the serial port is set up send nothing (the beeps and the checkpoint are all there is).
3. **Screen text:** unchanged from before B3 (a caller with a dynamic part prints that part first: "Option ROM at C800" + the OPT-WD text, "Floppy A: " + the FD-xxx text, the KB figure after "Extended memory reduced to ").
4. **Class F (fatal):** the Class column of the table says how each row ends; it is generated from the source. The usual ending is `post_fatal`: the beep pattern for ever (or silence for a pattern of 00h), interrupts off. Since M17 (D129) the two CPU-exception rows EBh and ECh end differently, in `src/core/exc.asm`: the pattern exactly EXC_BEEPS times (3), then NMI masked, CLI, and `exc_halt: HLT / JMP exc_halt`. Neither the table nor `post_fatal` changed. *Superseded 2026-10-23 (D130), kept: "the beep pattern, repeated for ever, interrupts off (`post_fatal`)."* **Class N (non-fatal):** POST goes on; **no beeps** (a headless, keyboard-less machine must not shriek; a Setup "halt on error" policy of All / All but keyboard / No errors is G2 and is not built).
A fatal condition that happens **before there is a stack, RAM or video** (8042 self-test, not even the first KB of RAM) enters at `post_fatal_early`: checkpoint and beeps only, no stack used.

**Beep pattern** (one byte in the table: long << 4 | short): about 1 kHz from PIT channel 2 through the speaker (port 61h bits 0-1). Short ~130 ms, long ~400 ms, 130 ms between beeps, ~1.3 s between repeats **at 12 MHz**: the delays are counted loops, not a clock, so a slower CPU gives slower beeps. Read "1 long, 3 short" as one long beep, then three short ones, pause, again.

## 2. Conditions (generated)
<!-- BEGIN GENERATED: conditions -->
| Code | Id | Class | Beeps | Screen text | Serial line | When |
|---|---|---|---|---|---|---|
| FEh | A20-NO | non-fatal (continues) | none (silent) | `A20 gate: WILL NOT OPEN through the 8042` | `POSTERR FE N A20-NO` | the A20 gate would not open through the 8042 |
| FDh | RTC-LP | non-fatal (continues) | none (silent) | `RTC lost power - defaults loaded, clock reset. Check Setup.` | `POSTERR FD N RTC-LP` | the RTC lost power (CMOS 0Dh bit 7 clear); defaults loaded and the clock reset |
| FCh | CMOS-B | non-fatal (continues) | none (silent) | `CMOS check failed: defaults restored. See Setup.` | `POSTERR FC N CMOS-B` | the CMOS checksum is wrong; defaults are loaded |
| FBh | NMI-IO | fatal: the pattern for ever, interrupts off (post_fatal) | 1 long, 6 short | `I/O channel check (IOCHK) - system halted. Power off; check cards and RAM.` | `POSTERR FB F NMI-IO` | NMI with the I/O channel check latch (port 61h bit 6) set |
| FAh | NMI-PA | fatal: the pattern for ever, interrupts off (post_fatal) | 1 long, 5 short | `Parity error in RAM - system halted. Power off and check the RAM.` | `POSTERR FA F NMI-PA` | NMI with the RAM parity latch (port 61h bit 7) set |
| F9h | OPT-WD | non-fatal (continues) | none (silent) | `h did not finish in time (POST watchdog): stopped` | `POSTERR F9 N OPT-WD` | the POST watchdog gave up on an option ROM after about 60 s (M18 IS-04, D176; 30 s with M18_NO_IS04) and put the IVT back as it was before that ROM (the text follows "Option ROM at <segment>") |
| F8h | KBD-NA | non-fatal (continues) | none (silent) | `Keyboard: no answer (not connected, or not responding): carrying on` | `POSTERR F8 N KBD-NA` | the keyboard did not take the LED command in three tries |
| F7h | RAM-SM | fatal: the pattern for ever, interrupts off (post_fatal) | 1 long, 4 short | `Base memory is not 640 KB: system halted. Check the RAM.` | `POSTERR F7 F RAM-SM` | base memory is not 640 KB (the private block needs the top KB, D18); on a base-locate board (ibm5170, 256 to 640 KB legal): the private block was not found in the last KB of the sized memory |
| F6h | RAM-LO | fatal: the pattern for ever, interrupts off (post_fatal) | 2 long, 4 short | (none: no stack, RAM or video yet) | none (before the serial port is set up) | base-locate boards only (ibm5170): fewer than 256 KB of base memory answered the probe (absent, faulty, or the same RAM decoded again); checked before the chipset body, the extended-memory probe and any CMOS write, and again after sizing |
| F5h | RAM-EX | non-fatal (continues) | none (silent) | `Extended memory reduced to ` | `POSTERR F5 N RAM-EX` | the RAM test (B1) found a fault in extended memory; CMOS 30h/31h is shortened to the blocks below it |
| F4h | RAM-BS | fatal: the pattern for ever, interrupts off (post_fatal) | 1 long, 3 short | `Base memory fault: system halted. Check the RAM.` | `POSTERR F4 F RAM-BS` | the RAM test (B1) found a fault below 640 KB |
| F3h | RAM-NO | fatal: the pattern for ever, interrupts off (post_fatal) | 3 short | (none: no stack, RAM or video yet) | none (before the serial port is set up) | the very first KB of base memory failed its write / read-back (no RAM, or a dead bank 0) |
| F2h | KBC-ST | fatal: the pattern for ever, interrupts off (post_fatal) | 1 long, 2 short | (none: no stack, RAM or video yet) | none (before the serial port is set up) | 8042 self-test (command AAh) gave no answer within the wait, twice (M18 IS-17, D210: an answer other than 55h is a warning line, not F2, with M18_NO_IS17 any answer other than 55h); before any RAM or video use |
| EDh | A20-MT | non-fatal (continues) | none (silent) | `A20 gate: not open, extended memory not used` | `POSTERR ED N A20-MT` | the RAM test (B1) found the A20 gate shut before its protected-mode session (it had opened for the probe); CMOS 30h/31h = 0 KB, extended memory not used (M17 B1-01, D143) |
| ECh | EXC-06 | fatal: the pattern 3 times, then NMI masked, CLI, HLT for ever (exc_halt; M17 D129) | 2 long, 2 short | `Invalid opcode (not a 286 instruction) - system halted. Restart the machine.` | `POSTERR EC F EXC-06` | CPU exception: INT 06h, invalid opcode (not a 286 instruction, for example a 386 one); the line before it names the faulting CS:IP (M17 T1-1) |
| EBh | EXC-00 | fatal: the pattern 3 times, then NMI masked, CLI, HLT for ever (exc_halt; M17 D129) | 2 long, 1 short | `Divide error - system halted. Restart the machine.` | `POSTERR EB F EXC-00` | CPU exception: INT 00h, divide error (DIV / IDIV by zero or quotient too large); the line before it names the faulting CS:IP (M17 T1-1, src/core/exc.asm) |
| EAh | NOBOOT | non-fatal (continues) | none (silent) | `No bootable disk. Insert a boot disk and press a key.` | `POSTERR EA N NOBOOT` | INT 18h: no boot device; the machine waits for a key and runs the boot list again through INT 19h (M18 IS-01; -DM18_NO_IS01: it waits for Ctrl-Alt-Del) (interrupts stay on, so class N: it is not halted by POST) |
| E9h | ZIP-NB | non-fatal (continues) | none (silent) | `Zip: not ready or not bootable` | `POSTERR E9 N ZIP-NB` | INT 19h: the Zip disk is not ready or not bootable; the next boot device is tried |
| E8h | CD-NBT | non-fatal (continues) | none (silent) | `CD: no bootable CD` | `POSTERR E8 N CD-NBT` | INT 19h: the CD is not bootable (no El Torito); the next boot device is tried |
| E7h | CD-NRD | non-fatal (continues) | none (silent) | `CD: not ready or no disc` | `POSTERR E7 N CD-NRD` | INT 19h: the CD-ROM is not ready or has no disc; the next boot device is tried |
| E2h | A20-TO | non-fatal (continues) | none (silent) | `A20 gate: 8042 timeout` | `POSTERR E2 N A20-TO` | the 8042 timed out during the A20 test, or during the end-of-POST close (a20_final, M15 PMCLN) |
| E1h | A20-ST | non-fatal (continues) | none (silent) | `A20 gate: STUCK OPEN, ignores the 8042 close command` | `POSTERR E1 N A20-ST` | the A20 gate stayed open after the close command |
| DFh | CMOS-W | non-fatal (continues) | none (silent) | (not in this table: printed by the code that reports it; see When) | `POSTERR DF N CMOS-W` | boards that read CMOS writes back (ibm5170) only, and there WITH a screen line, "CMOS fault: a value just written did not read back. Check the clock chip." (this table's text column cannot carry a text only one board has): after POST wrote its settings, a register in 10h-3Fh (or the top-of-memory code in 3Bh) did not read back as written: the clock chip is failing and a setting may not be kept |
| DEh | RTC-ST | non-fatal (continues) | none (silent) | `RTC` | `POSTERR DE N RTC-ST` | cold POST: the RTC's update-in-progress flag was not seen in over a second (clock stopped) (M18, D238) |
| DDh | CMOSSZ | non-fatal (continues) | none (silent) | `extended RAM count` | `POSTERR DD N CMOSSZ` | POST: the extended size stored in CMOS 17h/18h differs from the size found (30h/31h); the line gives both and CMOS is updated (M18, D238) |
| DCh | ROM-CS | non-fatal (continues) | none (silent) | `BIOS image checksum` | `POSTERR DC N ROM-CS` | cold POST: the 64 KB at F000:0000 do not sum to 0 (M18, D238) |
| DAh | PIT-C0 | non-fatal (continues) | none (silent) | `timer 0` | `POSTERR DA N PIT-C0` | cold POST: two latched counts of timer counter 0 about 64 us apart were equal (M18, D238) |
| D9h | TICKNO | non-fatal (continues) | none (silent) | `timer tick` | `POSTERR D9 N TICKNO` | cold POST: the BDA tick (IRQ 0) did not move in about a quarter of a second after the masks opened (M18, D238) |
| D8h | RFS-NO | non-fatal (continues) | none (silent) | `refresh` | `POSTERR D8 N RFS-NO` | cold POST: port 61h bit 4 (the refresh request toggle) did not change in 512 reads, about 1 ms (M18, D238, D243; src/core/hwchk.asm) |
| D7h | FD-UNT | non-fatal (continues) | none (silent) | `FAILED - unexpected FDC unit in completion` | `POSTERR D7 N FD-UNT` | floppy step test: a Seek End status or an ST3 named another FDC unit |
| D6h | FD-LAT | non-fatal (continues) | none (silent) | `FAILED - track 0 not seen at cyl 0 (missed step or sensor fault)` | `POSTERR D6 N FD-LAT` | floppy step test: TRK0 clear at cylinder 0 after the step-down (missed step or sensor fault) |
| D5h | FD-ERL | non-fatal (continues) | none (silent) | `FAILED - track 0 seen at cyl ` | `POSTERR D5 N FD-ERL` | floppy step test: TRK0 set above cylinder 0 on the way down (lost step or sensor fault; the cylinder follows the text) |
| D4h | FD-ST0 | non-fatal (continues) | none (silent) | `FAILED - track 0 signal not held at cyl 0` | `POSTERR D4 N FD-ST0` | floppy step test: the recalibrate ended, but the drive does not show TRK0 at cylinder 0 |
| D3h | FD-ST1 | non-fatal (continues) | none (silent) | `FAILED - track 0 signal stuck on (or head not stepping)` | `POSTERR D3 N FD-ST1` | floppy step test: TRK0 still set at cylinder N (sensor stuck on, or the head does not step) |
| D2h | FD-NT0 | non-fatal (continues) | none (silent) | `FAILED - no track 0 signal (absent, unpowered, cable or select fault)` | `POSTERR D2 N FD-NT0` | floppy step test: both recalibrates ended without track 0 (drive absent, unpowered, cable or select fault; text follows "Floppy X: ") |
| D1h | FD-CTL | non-fatal (continues) | none (silent) | `controller: FAILED - no response to seek` | `POSTERR D1 N FD-CTL` | cold-boot floppy step test (Setup option, M17 FPS-1): the controller did not answer, or a step command did not complete within 3 s (text follows "Floppy ") |
<!-- END GENERATED: conditions -->

Class N for `NOBOOT` is deliberate: INT 18h must keep interrupts on so Ctrl-Alt-Del works; it waits, it is not halted by POST.

**CPU exceptions (M17 T1-1, D121, added 2026-10-21; evidence U only, `tests/test_m17_exc.py`).** `EXC-00` (INT 00h, divide error) and `EXC-06` (INT 06h, invalid opcode) can happen at any time, usually long after POST, when the mirror is off. So the handler (`src/core/exc.asm`) first runs the POST serial set-up again (COM1 at the Setup rate, the mirror on unless Setup says Off) and masks NMI. Then it prints `CPU exception 00h at ssss:oooo` (or `06h`) on the screen and on COM1, where ssss:oooo is the faulting instruction (a 286 fault pushes its own address), and goes through `post_say` like every other row. Before T1-1 both vectors were the IRET default, which ran the faulting instruction again for ever (M15 iron T1, FDSWEEP). A program, DOS or an option ROM that hooks either vector replaces the handler as before. INT 0Dh is not handled (still the IRET default). `-DNO_EXC_HANDLERS` builds the old behaviour.

## 3. Progress checkpoints (generated) - the codes a healthy POST writes to port 80h
<!-- BEGIN GENERATED: checkpoints -->
| Code | Meaning (comment on the `POST` line in src/core/post.asm) |
|---|---|
| 01h | reset entry: NMI off, 8042 system flag latched (warm or cold) |
| 02h | 8042 self-test |
| 03h | PIT: ch1 refresh first, ch0 18.2 Hz |
| 04h | chipset (cold only) |
| 05h | PICs |
| 06h | DMA |
| 07h | size base memory by probe, 1 KB steps to 640 |
| 08h | IVT + BDA |
| 09h | M4: option ROM scan C0000-DFFFF, 2 KB steps, checksum verified, watchdog'd |
| 0Ah | video mode set (unless a ROM's text screen is kept: M15 UXP), banner, base memory line |
| 0Bh | Setup hook (Del key window) |
| 0Ch | serial monitor break-in window |
| 99h | INT 19h returned (no boot): halted |
<!-- END GENERATED: checkpoints -->

## 4. Not detected today (no detector exists, so no row): honest list
Timer / PIC / DMA self-tests and the refresh-toggle proof, a failing hard disk or floppy at POST (INT 13h reports at use time), a coprocessor error, a CMOS battery that is low but not yet dead (only "RTC lost power" and a bad checksum are seen), a keyboard that is present but stuck, a missing video adapter (no screen text is possible; there is no beep for it either, because a headless machine is legal). Adding any of these is a new table row plus a detector; the test then forces it.
Also not reported by address: **parity NMI**. The fatal line itself names no address (the handler cannot know it); with M15 B3 the `NMI:` line printed just before it names the scan result. (M15 UXP, 2026-10-15, UX-10: the fatal text no longer says "address not available", which contradicted that line. Superseded wording, kept for the record: "parity NMI says \"address not available\" (B2 keeps that; the handler cannot know it)".)

## 5. What to check on iron (all optional and safe)
See internal engineering record, not published section "What the owner should check on iron".

## 6. Reading the POST lines (M15 UXP, 2026-10-15)
- **Why the memory test counts 4 KB less** (UX-06): the test starts at 0000:1000 (`src/core/memtest.asm` `BASE_SEG0`). The first 4 KB hold the IVT, the BDA, POST's stack, the CMOS shadow and the probe scratch, and the private block is never touched. So `Memory test (Quick): N KB OK` reports N = base + extended - 4. For example 639 + 2048 - 4 = 2683 KB, as MEASURED on the PB686 (M12 and M13 photos), and 639 + 384 - 4 = 1019 KB on 86Box. It is not a fault.
- **Style rule for user text** (UX-18). It applies to a line when that line is changed for another reason; nothing is reworded for style alone.
  - Sentence case, no emphasis by capitals. Existing `FAILED`, `NOT` and `STUCK OPEN` stay until their line is touched.
  - One separator ` - ` between a fact and its consequence.
  - A fatal line says the machine is halted, then gives one remedy: `...: system halted. Check the RAM.` (M15 UXP2, 2026-10-17, UX-P-05: the RAM-SM line now has this order, like the RAM-BS, parity and IOCHK lines. Superseded wording, kept for the record: "A fatal line ends `System halted.` plus one remedy (`check the RAM`, `check cards and RAM`).")
  - Units `KB` and `MB` with a space before them; hex as `C800h`.
  - At most 79 columns on the 80-column screen.
