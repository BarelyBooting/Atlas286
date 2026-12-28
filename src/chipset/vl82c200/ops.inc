; SPDX-License-Identifier: MIT
; The VLSI VL82C200 series ops (VL82C201 system controller, VL82C202 memory controller, VL82C203 and VL82C204 buffers), macros only. Register facts: the VLSI Technology
; data manual, cited by its printed page (p. 4-nn). The set of op names and their parameter counts is the shared interface. No physical board and no emulator has run
; this: a CPU model only (tests/test_vl82c200.py).
; Port A, 92h (p. 4-118): bit 0 "when set high, causes output SWRST to go high", bit 1 is a second A20 gate; both are cleared on reset, bits 7-2
; read low. The manual gives no identification register. A read of FFh means that nothing answers there, and then nothing is written.
; 9Fh (p. 4-118, 4-119) holds the two shadow RAM registers, one bit for each 64 KB block from A0000h (bit 0) to F0000h (bit 5): read enable and write protect. RESET
; clears both. CS_QUIET writes them; Atlas never turns shadow RAM on.

; CS_EARLY: first in POST, on every pass through the reset entry, resumes included; no stack, no RAM (docs/CHIPSET-EARLY-OP.md). RAM needs nothing here: straps set it.
; SWRST is bit 0 ORed with the inverted reset line of the keyboard controller (p. 4-115, 4-116), and the VL82C201 resets the CPU on its low to high transition (p. 4-94).
; INFERRED: while a program's bit 0 is still set there is no such transition, and the keyboard controller cannot reset the CPU. Atlas's memory probe and many programs
; use that reset (Atlas falls back to a CPU shutdown, p. 4-94; a program may not). So bit 0 is cleared. Bit 1 (A20) is kept: a resume belongs to a program. Changes AX.
%macro CS_EARLY 0
        in al, 0x92
        cmp al, 0xFF
        je %%x
        test al, 1
        jz %%x
        and al, 0xFE
        out 0x92, al
%%x:
%endmacro

; CS_A20_PRE: in kbc_a20 (m9b.asm), BL = 2 open, 0 close. A20 passes "if A20GATE is high or Port A bit 1 is high" (p. 4-115): an open needs nothing here, a close must
; clear the second gate too. Changes AX.
%macro CS_A20_PRE 0
        test bl, bl
        jnz %%o
        in al, 0x92
        cmp al, 0xFF
        je %%o
        test al, 2
        jz %%o
        and al, 0xFC
        out 0x92, al
%%o:
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm), the CPU reset that POST follows (Setup's save, POST's own resumes). The CPU starts at FFFFF0. With A20 held low that
; is EFFFF0, where no ROM answers. INFERRED, no book says it hangs: it follows from the forced-low A20 and the ROM decode at FE0000-FFFFFF (p. 4-118).
; So A20 is opened first, through the keyboard controller, the way every Atlas A20 step goes; POST closes it again. Uses AX, CX.
%macro CS_RESET_PRE 0
        mov al, 2
        call kbc_a20
%endmacro

; CS_QUIET: once per normal POST, cold or warm, never on a resume. Shadow RAM that a program left on goes off: over a CPU reset it would stay on, because the registers
; clear on RESET alone (p. 4-119), and RESET comes from POWERGOOD (p. 4-115). "Eight consecutive I/O writes to 09Fh are required to unlock"; the ninth sets the read
; enables, the tenth the write protects, and any I/O read or a write to another port in between starts the count again (p. 4-119). So: ten writes of 0, nothing between,
; interrupts off as POST runs here. That is the state after power-on; with the SHDWRAMMAP pin low there is no shadow RAM and it changes nothing.
; Reading 92h first starts the count at 0, and FFh there means no VL82C202: then nothing is written. The VL82C100 decodes 80h-9Fh as DMA page registers (its p. 4-7); no
; book says which chip answers at 9Fh. If its page register does too, 0 is what POST puts in those registers anyway. Uses AX.
%macro CS_QUIET 0
        in al, 0x92
        cmp al, 0xFF
        je %%x
        push cx
        mov cx, 10
        xor al, al
%%w:                            ; on a line of its own: tools/safehw_scan.py does not see an instruction after a %% label
        out 0x9F, al
        loop %%w
        pop cx
%%x:
%endmacro

; CS_SIZE: empty. The straps chose the memory layout; the shared probe finds the top.
%macro CS_SIZE 0
%endmacro

; CS_MEM_RETRY retry, done: in ext_probe (cmos.asm). Empty: no memory relocation to retry.
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses SI.
%macro CS_REPORT 0
        mov si, s_vl200
        call puts
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
