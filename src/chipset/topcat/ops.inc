; SPDX-License-Identifier: MIT
; The VLSI TOPCAT 286 ops (VL82C286-SET: VL82C320 system controller and VL82C331 bus controller), macros only. Register facts: VLSI TOPCAT data manual, October 1990,
; "Advance Information", cited by page (4-nn); "sheet" is the separate VL82C320 data sheet, a later text with its own page numbers. The set of op names and their
; parameter counts is the shared interface. No physical board and no emulator has run this: a CPU model only (tests/test_topcat.py).

; Configuration registers (4-39): index at ECh, data at EDh. Both chips latch the index; the VL82C331 has its own at 80h and up and follows writes to 03h, 06h, 13h, 14h
; (4-134 to 4-136). The book asks for no delay.
; TOPCAT index, value: write one register. Uses AX.
%macro TOPCAT 2
        mov ax, (%2) << 8 | (%1)
        out 0xEC, al
        mov al, ah
        out 0xED, al
%endmacro
; TOPCAT_RD index: AL = the register.
%macro TOPCAT_RD 1
        mov al, %1
        out 0xEC, al
        in al, 0xED
%endmacro

; CS_EARLY: first in POST, on every pass through the reset entry, resumes included; no stack, no RAM (docs/CHIPSET-EARLY-OP.md). RAM needs nothing here: one 256K
; bank answers at power-on (4-24). Port 92h bit 0 stays set until it is written again and is ORed with the keyboard controller's reset (4-32), which Atlas uses: a
; program that reset the CPU through port 92h would block the next one. So bit 0 is cleared; bit 1 (A20) is kept.
%macro CS_EARLY 0
        in al, 0x92
        and al, 0xFE
        out 0x92, al
%endmacro

; CS_QUIET: once per normal POST, cold or warm, never on a resume. EMS, backfill, shadow RAM and the 512-640 KB slot window that earlier software left on go off, and the
; end of on-board memory is set again.
%macro CS_QUIET 0
        call topcat_quiet
%endmacro

; CS_SIZE: once on a cold start. Finds the fitted DRAM banks and programs the memory map.
%macro CS_SIZE 0
        call topcat_size
%endmacro

; CS_A20_PRE: in kbc_a20 (m9b.asm), BL = 2 open, 0 close. Port 92h bit 1 and port EEh are one latch, ORed with the keyboard controller's A20 (4-31): a close must
; clear it too. Uses AL.
%macro CS_A20_PRE 0
        test bl, bl
        jnz %%o
        in al, 0x92
        and al, 0xFC
        out 0x92, al
%%o:
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm). With A20 held low the reset vector is not fetched and the system hangs (4-32): open it the way that page gives. Uses AL.
%macro CS_RESET_PRE 0
        in al, 0x92
        and al, 0xFE
        or al, 2
        out 0x92, al
%endmacro

; CS_MEM_RETRY retry, done: in ext_probe (cmos.asm). CS_SIZE has already chosen the map that gives the 384 KB back, where there is one (4-13).
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses AX, SI.
%macro CS_REPORT 0
        call topcat_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
