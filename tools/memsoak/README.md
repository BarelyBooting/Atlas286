<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# MEMSOAK

A small DOS tool (own code, MIT) that soaks the extended memory of a PB686 (80286, DFI AT-RAMBANK, 2 MB parity at 100000h-2FFFFFh) to hunt a suspected weak DRAM
bit that raises the I/O channel check NMI ("E1"). It is meant to run unattended over serial from a DOS network daemon.

Build: `"C:\Program Files\NASM\nasm.exe" -f bin tools\memsoak\memsoak.asm -o MEMSOAK.COM` (cpu 286, NASM 3.02). `-DBUG_MS_FLIP` builds the RED test variant.
Test: `python tests\test_m14_memsoak.py` (assembler rows, then 86Box rows; see the file header).

## Command line

    MEMSOAK [seconds] [outfile]

Default 420 s (the daemon's EXEC watchdog is 600 s). The outfile defaults to `C:\MSRESULT.TXT` and is appended to (created if missing; the directory must exist).
`seconds` must be 1..65535.

## What it does

1. Refuses (exit 3) if an XMS driver answers INT 2Fh AX=4300h with AL=80h (HIMEM owns the HMA and blocks there).
2. Sizes extended memory with INT 15h AH=88h (clamped to 15 MB) and tests 100000h to 100000h + size*1K - 1 with INT 15h AH=87h block moves, 32 KB per call, through a
   32 KB buffer in conventional memory.
3. One pass is 11 phases. Each phase writes the whole range, then reads it all back and compares, so bits sit for a while between write and read:
   5555h words; AAAAh words; address-in-data (word = low 16 bits of its linear address XOR the pass number); eight walking-ones phases (low byte lane 1<<k, high lane
   the same bit rotated by 4, k = 0..7).
4. Passes repeat until the BDA tick budget (40:6C) is spent. Pass 1 is timed; a further pass starts only if elapsed + the longest pass so far fits the budget.
   Pass 1 itself cannot be predicted: if the budget is gone during pass 1 it stops at the next phase boundary and reports INCOMPLETE.
5. A mismatch is counted (words) and the first 16 are recorded with the linear address, expected word, found word and XOR; the pass runs on to its end.
   An INT 15h AH=87h error (CF set or AH nonzero) stops the run and records AH, the operation (W/R), the address, the pass and the phase.

An NMI (parity or IOCHK) halts the machine in the BIOS, which prints the address; MEMSOAK does not touch port 61h or the NMI mask.

## Output

One summary line, then one line per recorded failure (or the ERR line), to STDOUT and appended to the outfile; the file is closed after the write and DOS buffers are
flushed with INT 21h AH=0Dh. At most about 1.3 KB per run.

    MEMSOAK v1 date=2026-10-12 time=11:40:58 ext=2048 passes=2 secs=98 bytes=46137344 fails=0 result=PASS
    MEMSOAK v1 FAIL addr=108000 exp=5555 got=5455 xor=0100 pass=1 phase=0
    MEMSOAK v1 ERR int15h-87h ah=02 op=R addr=1F8000 pass=1 phase=4

`date` and `time` are the DOS clock at the start. `bytes` is the number of bytes compared. `fails` is the number of mismatching words.

| Exit | result | meaning |
|---|---|---|
| 0 | PASS | at least one full pass, no mismatch |
| 1 | FAIL | a mismatch (also when a later 87h error stopped the run: the finding outranks the stop; the ERR line is still written) |
| 2 | ERROR | INT 15h AH=87h failed, or AH=88h reported no extended memory |
| 3 | REFUSED | an XMS driver is present |
| 4 | INCOMPLETE | pass 1 did not finish within the budget (an addition to the brief: a PASS with passes=0 would be an absence reported as a pass) |
| 9 | (usage) | bad command line; usage text only, nothing written to the outfile |

## Limits

- The test covers what INT 15h AH=87h can reach: the BIOS's own copy path, one word at a time at 16-bit width. It does not test the conventional 640 KB or 100000h-FFFFFFh above 15 MB.
- The address-in-data pattern uses only the low 16 bits of the address, so it does not detect aliasing at multiples of 64 KB (the other patterns do not either).
- Anything else that owns extended memory through INT 15h (a VDISK-style RAM disk, a cache) would be overwritten; only XMS drivers are detected.
- Each INT 15h AH=87h call runs with interrupts off (about 20 ms at 8 MHz for 32 KB); a very slow bus could lose a timer tick, which makes `secs` read short.
- Timing: see the test output. The emulator figure (86Box) is measured; the iron figure is an inference from a clock-count model and is NOT MEASURED.
- Source constants (CHUNKKB, NPHASE, NFAILM) are assembler `equ`s; this README's counts are derived from the test run, not authoritative.
