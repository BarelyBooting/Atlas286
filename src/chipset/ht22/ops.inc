; SPDX-License-Identifier: MIT
; The Headland HT22 ops (single-chip 386SX/286 AT controller), macros only. Register facts: Headland Technology "HT22 386SX/286 Single Chip", 751-0080-01 Rev. 1, 9/91,
; cited by page (p. nn). The set of op names and their parameter counts is the shared interface. No physical board and no emulator has run this: a CPU model
; only (tests/test_ht22.py). The register set is not the HT12's: only the two port numbers and port 92h are the same.

; Control registers CR0-CR6 (p. 75, p. 83): index at 1EDh, data at 1EFh, both read/write; no unlock and no delay is described. Index bits 7-3 are written as zero.

; HT22_ID: ZF set = an HT22. CR4 bits 7-4 are the chip identification, 0001 (p. 79), and the index register reads back what was written (p. 75), which an empty bus does
; not. Asking takes one write, to the index register, which is put back as it was. No stack, no RAM. Changes AX, DX.
%macro HT22_ID 0
        mov dx, 0x1ED
        in al, dx
        mov ah, al
        mov al, 4
        out dx, al
        in al, dx
        and al, 7               ; the reserved bits may read as anything
        xor al, 4
        jnz %%n
        mov dx, 0x1EF
        in al, dx
        and al, 0xF0
        xor al, 0x10
%%n:    xchg al, ah
        mov dx, 0x1ED
        out dx, al
        test ah, ah
%endmacro

; CS_EARLY: first in POST, on every pass through the reset entry, resumes included; no stack, no RAM (docs/CHIPSET-EARLY-OP.md).
; Port 92h bit 0 starts a CPU reset when it goes to 1 and stays set through it (p. 31, p. 65): it is cleared, so that the next reset through that port works. Bit 1 (A20) is kept.
; CR3 is the start of memory that is not on the board, in 64 KB steps, and it is 0 after the hardware reset: all board memory disabled (p. 79, p. 71). CR3 = 0 therefore means a
; power-on, and only then are registers written: CR2 = CCh, bits 7-6 "must be set to 1 in order to execute operations properly" and the rest the book's value for
; one wait state with a 286 (p. 78); CR3 = 08h, the 512 KB that the power-on setting of CR0 stands for, one bank of 256K parts (p. 74). A bigger part answers there too: it has two or
; four times the cells, and the pins it has more are 0 or follow higher addresses (p. 73). NMI is not masked here: POST does it on both ways on from here (post.asm, 8Fh to port 70h)
; before it reads RAM. On any other pass the chip is not written and the index is put back.
%macro CS_EARLY 0
        HT22_ID
        jne %%x
        in al, 0x92
        test al, 1
        jz %%r
        and al, 0xFE
        out 0x92, al
%%r:
        mov dx, 0x1ED
        in al, dx
        mov bl, al
        mov al, 3
        out dx, al
        mov dx, 0x1EF
        in al, dx
        test al, al
        jnz %%k
        mov dx, 0x1ED
        mov al, 2
        out dx, al
        mov dx, 0x1EF
        mov al, 0xCC
        out dx, al
        mov dx, 0x1ED
        mov al, 3
        out dx, al
        mov dx, 0x1EF
        mov al, 0x08
        out dx, al
%%k:
        mov dx, 0x1ED
        mov al, bl
        out dx, al
%%x:
%endmacro

; CS_QUIET: once per normal POST, cold or warm, never on a resume. EMS, shadow RAM and sleep mode that earlier software left on go off, and the end of board memory is set again.
%macro CS_QUIET 0
        call ht22_quiet
%endmacro

; CS_SIZE: once on a cold start. Finds the fitted DRAM banks and programs the memory layout.
%macro CS_SIZE 0
        call ht22_size
%endmacro

; CS_A20_PRE: in kbc_a20 (m9b.asm), BL = 2 open, 0 close. Port 92h bit 1 opens A20 whatever the keyboard controller says (p. 15, p. 31, p. 65), so an open needs nothing here; a
; close must clear it too. Changes AX.
%macro CS_A20_PRE 0
        test bl, bl
        jnz %%o
        push dx
        HT22_ID
        pop dx
        jne %%o
        in al, 0x92
        test al, 2
        jz %%o
        and al, 0xFC
        out 0x92, al
%%o:
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm). The ROM answers at 0E0000-0FFFFF and FE0000-FFFFFF (p. 14, p. 88). With A20 forced low the reset vector FFFFF0 would be EFFFF0, where
; the book has no ROM. INFERRED: the book does not say whether the ROM select sees A20 before or after the gate. Opening it does no harm: POST closes it. Changes AX, CX.
%macro CS_RESET_PRE 0
        mov cx, dx
        HT22_ID
        mov dx, cx
        jne %%x
        in al, 0x92
        and al, 0xFE
        or al, 2
        out 0x92, al
%%x:
%endmacro

; CS_MEM_RETRY retry, done: in ext_probe (cmos.asm). Empty: CS_SIZE has already put the 384 KB of a 1 MB board above 1 MB (p. 76).
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses AX, DX, SI.
%macro CS_REPORT 0
        call ht22_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
