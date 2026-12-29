; SPDX-License-Identifier: MIT
; The Headland HT12 ops (single-chip 286 AT controller), macros only. Register facts: Headland Technology "HT12 Single 286 AT Chip", footer 8-90, "Preliminary",
; cited by page (p. nn). The set of op names and their parameter counts is the shared interface. No physical board and no emulator has run this: a CPU model
; only (tests/test_ht12.py).

; Configuration registers (p. 9): index at 1EDh, data at 1EFh, both read/write; no unlock and no delay is described. "Always read the configuration register first.
; Change only the bits that must be changed, then write the data back" (p. 9).

; HT12_ID: ZF set = an HT12. Register 17h, read only: bits 7-4 are the identification number, 1; bits 3-0 the revision, 0 = Rev. A (p. 14). Asking takes one write, to
; the index register, which is put back as it was. (The book's "Default 1" is the value of the field: Headland's HT22 book prints its own as 0001, 9/91, p. 79.) No stack, no RAM. Changes AX, DX.
; Exactly 17h is refused: it is the index just written. INFERRED: no HT12 of revision 7 exists; the book names only revision 0, and one would be left alone.
%macro HT12_ID 0
        mov dx, 0x1ED
        in al, dx
        mov ah, al
        mov al, 0x17
        out dx, al
        mov dx, 0x1EF
        in al, dx
        xchg al, ah
        mov dx, 0x1ED
        out dx, al
        cmp ah, 0x17            ; with no HT12 a floating bus can give back the last byte written, the index: not an answer
        jne %%c
        mov ah, 0
%%c:    and ah, 0xF0
        cmp ah, 0x10
%endmacro

; CS_EARLY: first in POST, on every pass through the reset entry, resumes included; no stack, no RAM (docs/CHIPSET-EARLY-OP.md). RAM needs nothing here: the
; board's straps set it at power-on (p. 6, p. 10). Port 92h bit 0 starts a CPU reset when it goes to 1 and then "remains set until cleared by the BIOS" (p. 17):
; it is cleared, so that the next reset through that port works. Bit 1 (A20) is kept: a resume belongs to a program.
%macro CS_EARLY 0
        HT12_ID
        jne %%x
        in al, 0x92
        test al, 1
        jz %%x
        and al, 0xFE
        out 0x92, al
%%x:
%endmacro

; CS_QUIET: once per normal POST, cold or warm, never on a resume. EMS and shadow RAM that earlier software left on go off, and the memory windows it narrowed come back.
%macro CS_QUIET 0
        call ht12_quiet
%endmacro

; CS_SIZE: empty. The straps chose the memory layout (p. 6, p. 10) and it is not changed; the shared probe finds the top.
%macro CS_SIZE 0
%endmacro

; CS_A20_PRE: in kbc_a20 (m9b.asm), BL = 2 open, 0 close. Port 92h bit 1 is a second A20 gate (p. 17), used "in conjunction with the keyboard controller functions"
; (p. 7). The keyboard controller's gate, when high, passes A20 by itself (p. 19), so an open needs nothing here; a close must clear the second gate too. Changes AX.
%macro CS_A20_PRE 0
        test bl, bl
        jnz %%o
        push dx
        HT12_ID
        pop dx
        jne %%o
        in al, 0x92
        test al, 2
        jz %%o
        and al, 0xFC
        out 0x92, al
%%o:
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm). The CPU starts at FFFFF0. With the gate low A20 is "forced low regardless" (p. 19), so that would be EFFFF0, where the book has no
; ROM. INFERRED: it does not say that a reset is an exception. Opening port 92h's gate (p. 17) does no harm: POST closes it. Bit 0 stays 0. Changes AX, DX.
%macro CS_RESET_PRE 0
        HT12_ID
        jne %%x
        in al, 0x92
        or al, 3
        dec ax                  ; bit 1 on, bit 0 off
        out 0x92, al
%%x:
%endmacro

; CS_MEM_RETRY retry, done: in ext_probe (cmos.asm). Empty: moving A0000-FFFFF above 1 MB (14h bit 2, p. 13) is not used (ht12.asm).
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses AX, DX, SI.
%macro CS_REPORT 0
        call ht12_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
