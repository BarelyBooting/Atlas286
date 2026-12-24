; SPDX-License-Identifier: MIT
; Discrete AT logic (IBM 5170): NO chipset programming. The board is built from discrete AT parts and TTL decode (U82 82284, U83 82288, by visual
; inspection of one board) with no software-visible chipset register to set. Memory (base and any extended RAM on
; cards) is left exactly as the board powers up. Deliberately empty: never write a guess. (M19, 2026-11-04; the same shape as src/chipset/tact82000/.)
chipset_init:
        ret
