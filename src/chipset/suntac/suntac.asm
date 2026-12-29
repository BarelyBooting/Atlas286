; SPDX-License-Identifier: MIT
; Suntac ST62C00x / ST62BC00x (five-chip 286 AT set). Atlas's own code, written from two documents: the G S Technology data sheets (book pages 9-43, cited "sheet p. nn")
; and the "HT-286 Installation Manual" (cited "manual p. nn"). The Magitronic B233 manual (pp. 17-20) has the same registers and values. CPU model only: never run on a board.
; Both boards can wire the CPU speed to the keyboard controller's output port bit 2 (HT-286 p. 4, JP7). Atlas writes that bit as 1 with every A20 change, so the speed may change.
; What the software may set is one thing, EMS register R0 (ops.inc). Memory size, ROM type and EMS port come from pins (sheet p. 20, p. 22, p. 40).
;
; This chip cannot be recognised before it is written to: no identification register is described, and R0 can be read only after a write has set its bit 7 (manual p. 17).
; So this body breaks the usual rule, that an unknown chip is not written to. The person who fits the ROM vouches for the chipset and for the EMS port. That is why there
; are two images, and why neither is for any other board.
;
; Not done, because the documents leave it open: EMS pages (R4-R7) and a lowered system memory size (R2) that a program left on are not put back on a warm start. Power off instead.
; In memory modes 3, 5 and 7 everything above 640 KB is EMS only (sheet p. 20): Atlas reports no extended memory there, and it has no EMS driver.

; chipset_init: nothing to do here. The one write must come before refresh starts, so it is in CS_EARLY.
chipset_init:
        ret

; suntac_report: DS = CS. One line with R0 as it reads now. Bit 7 reads 1 while the write has not been passed on to the ST62BC002, 0 once it has (manual p. 14, p. 17);
; bits 6-0 are A9-A3 of the port (p. 17), taken here to read back as written. A read of FFh (nothing there), or of the byte as it was written (plain storage), is therefore not
; a confirmation. POST goes on in every case. Uses AX, SI.
suntac_report:
        mov si, s_suntac
        call puts
        SUNTAC_R0_IN
        push ax
        call print_hex
        pop ax
        mov si, s_suntacok
        cmp al, SUNTAC_R0 & 0x7F
        je .p
        mov si, s_suntacno
%ifdef POST_SCREEN
        PV mov byte [PS_F], 0   ; 0.94: too long for the report's line, and a warning: under the report
%endif
.p:     jmp puts
s_suntac: db 'Chipset: Suntac (untested), EMS port ', SUNTAC_PORT_TEXT, 'h, R0 reads ', 0
s_suntacok: db ' (confirmed)', 13, 10, 0
s_suntacno: db ' (NOT confirmed: other port or chipset?)', 13, 10, 0
