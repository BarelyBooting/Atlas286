; SPDX-License-Identifier: MIT
; Chipsets set by board straps: NO chipset programming (ops.inc). Memory is left exactly as the straps set it at power-on. Deliberately empty: never write a guess.
chipset_init:
        ret
s_strap: db 'Chipset: ', ATLAS_CHIPSET_NAME, ' (untested), set by board straps', 13, 10, 0
