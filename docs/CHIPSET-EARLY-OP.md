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

`tests/test_early_hook.py` checks this in a CPU model with RAM that does not answer until the op has run. It has not been shown on any real chipset.
