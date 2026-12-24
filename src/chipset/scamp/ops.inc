; SPDX-License-Identifier: MIT
; The VLSI SCAMP ops (VL82C310, VL82C311, VL82C311L), macros only. Register facts: VLSI data book VL82C310/VL82C311/VL82C311L, January 1992, "Advance Information",
; cited by page. The set of op names and their parameter counts is the shared interface.

; Configuration registers (p. 58): index at ECh, data at EDh. No delay is asked for.
; SCAMP index, value: write one register. Uses AX.
%macro SCAMP 2
        mov ax, (%2) << 8 | (%1)
        out 0xEC, al
        mov al, ah
        out 0xED, al
%endmacro
; SCAMP_RD index: AL = the register.
%macro SCAMP_RD 1
        mov al, %1
        out 0xEC, al
        in al, 0xED
%endmacro

; CS_EARLY: first in POST, on every pass through the reset entry, resumes included; no stack, no RAM (docs/CHIPSET-EARLY-OP.md). RAM needs nothing here: bank 0 answers
; at power-on (pp. 19, 65). A program that reset the CPU through port 92h leaves bit 0 set until it is written again, and that latch is ORed with the
; keyboard controller's reset (p. 59), which Atlas uses: after such a reset with a shutdown code, the next INT 15h AH=87h would hang in its own reset. So bit 0 is
; cleared; bit 1 (A20) belongs to whoever set it and is kept.
; The second half is for 86Box v6.0 only. Its RAM below 640 KB is folded until RAMMAP is written for the first time, and it shows this by bit 7 of RAMMAP reading 0. On
; the chip that bit always reads 1 (p. 23) and the straps have set the map before the first instruction, so nothing is written there, and nothing on a resume.
%macro CS_EARLY 0
        in al, 0x92
        and al, 0xFE
        out 0x92, al
        SCAMP_RD 0x03
        test al, 0x80
        jnz %%k
        or al, 0x80
        out 0xED, al
%%k:
%endmacro

; CS_QUIET: once per normal POST, cold or warm, never on a resume. EMS, backfill and shadow RAM that earlier software left on go off.
%macro CS_QUIET 0
        call scamp_quiet
%endmacro

; CS_SIZE: once on a cold start. Finds the fitted DRAM banks, programs the memory map and the end of on-board memory.
%macro CS_SIZE 0
        call scamp_size
%endmacro

; CS_A20_PRE: in kbc_a20 (m9b.asm), BL = 2 open, 0 close. Port 92h bit 1 and port EEh are one latch, ORed with the keyboard controller's A20 (p. 58): a close
; must clear it too. Uses AL.
%macro CS_A20_PRE 0
        test bl, bl
        jnz %%o
        in al, 0x92
        and al, 0xFC
        out 0x92, al
%%o:
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm), the CPU reset that ends in a normal POST or in POST's own resumes, all of which close A20 themselves. With A20
; closed the chip does not fetch the reset vector (p. 59), so it is opened the way that page gives. Uses AL.
%macro CS_RESET_PRE 0
        in al, 0x92
        and al, 0xFE
        or al, 2
        out 0x92, al
%endmacro

; CS_MEM_RETRY retry, done: in ext_probe (cmos.asm). CS_SIZE has already moved the 384 KB above the top where the chip can (p. 27).
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses AX, SI.
%macro CS_REPORT 0
        call scamp_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
