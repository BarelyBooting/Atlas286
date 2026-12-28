; SPDX-License-Identifier: MIT
; VLSI VL82C200 series: straps set the memory (data manual p. 4-118, 4-120), so there is nothing to program here. Ports 92h and 9Fh are handled in ops.inc.
; CPU model only: never run on a board or in an emulator.
chipset_init:
        ret
s_vl200: db 'Chipset: VLSI VL82C200 series (untested), set by board straps', 13, 10, 0
