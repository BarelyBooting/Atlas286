<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# MEMSOAK v2

A DOS tool (own code, MIT), separate from v1 (`memsoak.asm`, which is unchanged). It soaks extended memory with March C- under five data backgrounds plus a
hold-and-recheck (retention) element, and appends one result record per run to a file. M15 item B1; spec sources: internal engineering record, not published Q4
(claims 4.1 to 4.5, DOCUMENTED there) and the v1 tool (commit 93d9bcb).

Build: `"C:\Program Files\NASM\nasm.exe" -f bin tools\memsoak\memsoak2.asm -o MEMSOAK2.COM` (cpu 286).
Test: `python tests\test_m15_memsoak2.py` (Unicorn only: nothing touches hardware, a card, a COM port or 86Box). The built file for the evidence is `build\memsoak2\MEMSOAK2.COM`.

## Command line

    MEMSOAK2 [hold-seconds [passes [outfile [tag]]]]

| Argument | Range | Default |
|---|---|---|
| hold-seconds | 1..60 | 4 |
| passes | 1..255 | 1 |
| outfile | up to 79 characters, appended to, created if missing | `C:\MSRES2.TXT` |
| tag | up to 8 characters, no blanks, logged as `tag=` | `-` |

Use `tag` to record which speed the run was made at (for example `MEMSOAK2 4 1 C:\MSRES2.TXT FAST`), because the tool does not read it (below).

## What a pass does

For each background pair V0/V1 in 0000/FFFF, 5555/AAAA, 3333/CCCC, 0F0F/F0F0, 00FF/FF00 (every pair of bit positions differs in at least one of them; claim 4.5):

| id | element |
|---|---|
| M0 | up: write V0 |
| M1 | up: read V0, write V1 |
| M2 | up: read V1, write V0 |
| M3 | down: read V0, write V1 |
| M4 | down: read V1, write V0 |
| M5 | up: read V0 |
| RA | write V0 everywhere, hold, read V0 |
| RB | write V1 everywhere, hold, read V1 |

M0 to M5 are March C- (claim 4.1). RA and RB are the retention element: the cells sit unrefreshed-by-software for `hold-seconds` between write and read (claim 4.3). The hold
is measured in BDA ticks, so it is the same wall-clock time at 8 and 12 MHz. Extended memory is reached only through INT 15h AH=88h and AH=87h in 32 KB chunks,
exactly as v1 does, and the tool refuses (exit 3) when an XMS driver answers INT 2Fh AX=4300h with AL=80h.

## Output

    MEMSOAK2 v2 date=2026-10-13 time=12:34:56 ext=2048 passes=1 secs=190 bytes=... fails=0 hold=4 speed=not-read tag=- result=PASS
    MEMSOAK2 v2 FAIL addr=108122 exp=0000 got=0800 xor=0800 pass=1 bg=0 elem=M1
    MEMSOAK2 v2 ERR int15h-87h ah=02 op=R addr=1F8000 pass=1 bg=2 elem=M4

`fails` counts mismatching words; the first 16 are listed with the linear address, expected, found, xor, pass, background index (0..4) and element. `bytes` is the number of
bytes compared. The record goes to STDOUT and is appended to the outfile (closed, then INT 21h AH=0Dh), so a run needs no network. Exit: 0 PASS, 1 FAIL, 2 ERROR
(87h failed or no extended memory), 3 REFUSED, 9 usage (nothing written).

## Boot hook

Put the line in `AUTOEXEC.BAT` (the target machine's own boot file; this repository never writes it to a card):

    C:\MEMSOAK2.COM 4 1 C:\MSRES2.TXT SLOW

and read `C:\MSRES2.TXT` afterwards. Run it once at each speed with a different tag. If a run is cut short by a reset or an NMI, no record is written for that run:
absence of a record is not a pass.

## Speed

The tool performs no port I/O at all (the test executes the real binary and fails if any IN or OUT runs). The CPU speed is therefore NOT READ and every record says
`speed=not-read`. v1 does not read it either, so there was no existing read-only access to reuse and none was added. Reading the 8042 output port is a separate decision.

## Limits

- Order is honoured per 32 KB chunk, not per word: a chunk is read by one block move, compared, then written by one block move, and chunks are visited in the element's
  direction. Inside a chunk the BIOS copies ascending. A coupling fault between two cells of the SAME chunk, with the victim at a higher address than the aggressor, is therefore
  not sensitised (test L1 characterises this: it is NOT detected). Coupling across chunks, in either direction, and between bits of one word is detected (F3 to F5).
  The research answer's preferred protected-mode loop would remove this limit; v2 keeps the INT 15h 87h approach by instruction.
- The retention element finds a cell only if it leaks within `hold-seconds`; a hold shorter than the cell's retention time sees nothing (test L2). Refresh keeps running.
- It tests what AH=87h reaches (extended memory from 100000h, clamped to 15 MB), through the BIOS copy path at 16-bit width; the conventional 640 KB is not tested.
- Anything else that owns extended memory through INT 15h (a RAM disk, a cache) would be overwritten.
- Each 87h call runs with interrupts off; the hold waits with interrupts on.
- **Run time, CURRENT (2026-10-15):** `MEMSOAK2 4 1` (the pinned QUICK line, `tools\benchkit\m12plan.py` `MEMSOAK_QUICK`) took `secs=173` at `ext=2048` in 86Box 6.0
  (EMULATOR, NEAT machine `ami286`, chain-tip neat image at 026522d, guest BDA-tick clock) and `secs=65` at `ext=384` in 86Box's `pb286` machine with the chain-tip pb686
  image (86Box caps that machine at 1 MB, so it cannot hold 2 MB of extended memory). Iron datum already on record, not re-measured here: PB686, 2026-10-13, M14-FULL image,
  fast arm, `MSOAK2 4 1` = `secs=132` at `ext=2048`, PASS (`results\pb686-iron-2026-10-12\m15-b1-memsoak2-iron-2026-10-13\README.txt` in `<repo>`).
  Both fit the 600 s bench-daemon watchdog with margin; the RUNALL step MSQ has a 480 s host limit. Raw 86Box records: `results\m15-k2-rehearsal\ms-quick-time\`.
- **SOAK line, CURRENT (2026-10-15):** `MEMSOAK2 60 10 C:\MSSOAK.TXT SOAK` (`m12plan.py` `MEMSOAK_SOAK`; `\SOAK.BAT` on the card, never run by RUNALL), sized to the owner's
  "Short, about 2 h". From the cost model above and the fast-arm iron datum (132 s = 40 s of holds + 92 s of transfers at 2048 KB): one pass at hold 60 is
  600 + 92 = 692 s fast, so 10 passes are about 1 h 55 min on the fast arm (INFERRED); slow arm, transfers taken as x 12/8 (a CPU-bound copy, not measured),
  600 + 138 = 738 s per pass, about 2 h 03 min (INFERRED). The 60 s hold is kept: SOAK is the long-retention instrument and QUICK already covers 4 s holds.
  *Superseded (same day):* the plan's example `MEMSOAK2 60 255 ... SOAK`, about 49 h.
  *Superseded (written 2026-10-13, before the iron day):* "Run time is NOT MEASURED on iron or in 86Box." Derived from the element table: one background moves the whole range 14 times (7 element reads, 7 element writes) and holds twice, so a pass is 70 range transfers plus 10 holds.
- NMI (parity or IOCHK) halts the machine in the BIOS; the tool does not touch port 61h or the NMI mask.

## Evidence

Everything above that says "detected" is EMULATOR evidence (a Python model of memory behind INT 15h AH=87h, test file header). **CURRENT (2026-10-15):** the tool has since run
once on the PB686 (2026-10-13, one PASS pass, "Limits" above) and in 86Box (timing runs above, PASS records); neither run injected a fault, so detection is still model evidence only.
*Superseded (2026-10-13):* "Nothing has been run on the PB686 or in 86Box."
