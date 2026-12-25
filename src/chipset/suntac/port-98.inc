; SPDX-License-Identifier: MIT
; Suntac: the EMS port at 98h, pin 28 (EMS98/E8) of the ST62C005 high (sheet p. 40, manual p. 17). R0 gets 93h, the value the manual gives for this port (p. 14):
; bit 7 lets R0 be read, bits 6-0 are A9-A3 of 98h (p. 17). The DMA page registers cannot be reached at 98-9Fh then (p. 17).
; On the HT-286 and the Magitronic B233 that is DIP switch 4 OFF (HT-286 schematic sheet 2/3 and layout; Magitronic p. 11). The text on HT-286 p. 8 has it the other way round.
%define SUNTAC_R0 0x93
%define SUNTAC_PORT_TEXT '98'
%macro SUNTAC_R0_OUT 0
        mov al, SUNTAC_R0
        out 0x98, al
%endmacro
%macro SUNTAC_R0_IN 0
        in al, 0x98
%endmacro
%include "src/chipset/suntac/ops.inc"
