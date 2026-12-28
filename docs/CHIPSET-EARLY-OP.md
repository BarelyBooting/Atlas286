<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# The early chipset op, CS_EARLY

`CS_EARLY` is one of the ops every `src/chipset/<chipset>/ops.inc` must define. POST invokes it once, directly after `cli` and `cld` at `entry`
(`src/core/post.asm`), before anything reads or writes RAM. An empty macro adds no byte to the image. A missing one stops the assembler.

It is for chipsets that must be programmed before their RAM can be used. Everything else belongs in `chipset_init`, which runs later, has a stack, and
runs on cold starts and after POST's own protected-mode returns.

## When it runs

On every pass through the reset entry. POST cannot tell the cases apart first, because the evidence (the probe's magic at 0000:0580, the warm flag at
0040:0072) is itself in RAM.

| Case | RAM contents |
|---|---|
| Power-on | nothing worth keeping |
| Warm start | 0040:0072 is still needed |
| Return from protected mode through a CPU reset (CMOS 0Fh) | belongs to a running program: must survive |
| Jump to F000:E05B or FFFF:0000 without a reset | 0040:0072 is still needed |

## Rules

1. No stack, no `call`, no `int`, no interrupts on. SS:SP mean nothing here.
2. No RAM access, unless the op itself has established that this is a power-on start.
3. The result must be the same configuration as before the reset. Writing the values already in the registers must be harmless.
4. Never size or test RAM by writing on a pass that could be a resume. Sizing belongs in `chipset_init`.
5. AX, BX, CX, DX, SI, DI, BP, DS and ES are free. Leave DF clear.
6. NMI is not masked yet. An op that makes RAM readable should first write 8Fh to port 70h.
7. Refresh (timer channel 1) is not programmed yet on a power-on start; POST does that at checkpoint 03h.
8. Chipset ports only, never through a DX the scanner cannot resolve (`tests/test_m16_arch.py`).

## The cold-only sizing op, CS_SIZE

`CS_SIZE` is a second op every `ops.inc` must define. POST invokes it once at `.cold`, after `chipset_init` and before the extended-memory probe.
`chipset_init` cannot size memory itself, because POST calls it again after each of its own protected-mode returns.

- It runs only on a cold start, when RAM holds nothing worth keeping. It never runs on a resume or a warm start.
- It has a stack at 0030:0100. That stack, 0000:0588 and 0000:058A-058D must survive, so the lowest RAM must not move while the layout changes.
- Save every register; BH is the warm flag.
- NMI is masked and the parity and channel checks are off, so reading RAM nobody has written is safe.

## CS_QUIET and CS_RESET_PRE

Two more ops every `ops.inc` must define. They are empty for discrete and TACT82000, and add no byte there. SCAT and HT12 have `CS_QUIET` only. NEAT, TOPCAT, FE3600, HT22 and the VLSI VL82C200 series have both.

`CS_QUIET` runs once per normal POST, cold or warm, as soon as the stack exists. It never runs on a resume. It is where a chipset turns off mapping that
earlier software left on: EMS pages over 40000h-9FFFFh, shadow RAM. `chipset_init` and `CS_SIZE` do not run on a warm start, so without this op POST tests
and uses the wrong RAM. It may use the stack and AX.

`CS_RESET_PRE` runs at the top of `cpu_reset_post`, the CPU reset that ends in a normal POST (Setup's save) or in one of POST's own resumes. It is for a chipset
that has to be prepared before a CPU reset. The VLSI SCAMP hangs if A20 is closed at that moment (data book p. 59), and so does the VLSI TOPCAT (data manual p. 4-32). On the WD FE3600 the same is inferred from its ROM decode (manual p. 5.15, FE3021 data sheet p. 16), and on the Headland HT22 (data sheet p. 14, 88) and the VLSI VL82C200 series (data manual p. 4-118). It may use AX and CX. It is not used by the
INT 15h AH=87h return, which goes back to a program that owns the A20 state.

## Tests

`tests/test_early_hook.py` checks this in a CPU model with RAM that does not answer until the op has run. It has not been shown on any real chipset.
`tests/test_scamp.py` shows the fault that `CS_EARLY`, `CS_QUIET`, `CS_A20_PRE` and `CS_RESET_PRE` each prevent on a model of the SCAMP.
`tests/test_scat.py` does the same for the `CS_QUIET` of the SCAT, and `tests/test_topcat.py` for all four on a model of the TOPCAT, a chipset no board or
emulator has run Atlas on. `tests/test_ht12.py` does the same for `CS_EARLY`, `CS_QUIET`, `CS_A20_PRE` and `CS_RESET_PRE` on a model of the Headland HT12, under the same limit,
and `tests/test_fe3600.py` for `CS_QUIET` and `CS_RESET_PRE` on a model of the Western Digital FE3600 with each of the three known versions of its FE3021.
`tests/test_ht22.py` covers all five on a model of the Headland HT22, the one chipset here whose `CS_EARLY` has to switch the RAM on.

`tests/test_vl82c200.py` covers `CS_EARLY`, `CS_QUIET`, `CS_A20_PRE` and `CS_RESET_PRE` on a model of the VL82C200 series.

`tests/test_suntac.py` covers `CS_EARLY` on a model of the Suntac ST62C00x. That op is an exception to how the others work: it writes one register without first
identifying the chip, because the chip can only be read after the write. It is why Suntac has one board per EMS port, and why its images are for that chipset only.
