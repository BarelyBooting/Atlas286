; SPDX-License-Identifier: MIT
; PB686 (TI TACT82301/82302/82303): NO chipset programming. Source: private research notes (not published) and
; PB686-HARDWARE-AND-BIOS sect. 3.2/11: no software-visible chipset register has been found by four instruments
; (every port the stock Phoenix BIOS touches is a standard AT port). [U] whether the TACT parts have registers at all.
; Memory (640 KB base, extended RAM) is left exactly as the board powers up. Deliberately empty: never write a guess.
chipset_init:
        ret
