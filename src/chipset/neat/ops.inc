; SPDX-License-Identifier: MIT
; C&T CS8221 NEAT chipset ops (written 2026-12-26 from the data book; body and page cites in neat.asm). Macros only: this file emits no bytes where it
; is included. Every chipset dir defines the same ops with the same parameter counts.

; CS_EARLY: empty. RAM works at power-on: bank 0 is on as 256K parts (data book, both editions, p. 49).
%macro CS_EARLY 0
%endmacro

; CS_QUIET: shadow RAM, EMS off, the 8042 in charge of A20, on a warm start too, where chipset_init does not run. A CPU reset leaves them on (p. 18-19).
%macro CS_QUIET 0
        call chipset_init
%endmacro

; CS_SIZE: cold start only. Measures banks 0 and 1 and gives 80000h-9FFFFh to the system board. Keeps every register.
%macro CS_SIZE 0
        call neat_size
%endmacro

; CS_A20_PRE: empty. chipset_init has measured index 6Fh bit 1 and left it where the 8042 alone opens and closes A20 (p. 15, 41, 52). So nothing has to know
; at run time whether the chip was identified, and programs that drive the 8042 themselves work too.
%macro CS_A20_PRE 0
%endmacro

; CS_MEM_RETRY retry, giveup: protected mode, nothing answered at 1 MB. Banks 2 and 3, or relocation in a 1 MB system (p. 43, 46, 50). At most one retry.
%macro CS_MEM_RETRY 2
        call neat_ext
        jc %2
        jmp %1
%endmacro

%macro CS_REPORT 0
        call neat_report
%endmacro

; CS_READBACK_SAVE / CS_READBACK_RESTORE: empty, nothing is kept in low RAM.
%macro CS_READBACK_SAVE 0
%endmacro
%macro CS_READBACK_RESTORE 0
%endmacro

; CS_RESET_PRE: opens A20 through the 8042, so that the CPU's first fetch at FFFFF0h reaches the ROM. With A20 low it would go to EFFFF0h, and ROM at E0000h is
; off (p. 47). The books do not mention it: this is inferred from the decode. It writes no chipset register and uses AX and CX, no stack.
%macro CS_RESET_PRE 0
        xor cx, cx
%%a:    in al, 0x64
        test al, 2
        loopnz %%a
        mov al, 0xD1
        out 0x64, al
        xor cx, cx
%%b:    in al, 0x64
        test al, 2
        loopnz %%b
        mov al, 0xDF            ; the value kbc_a20 sends for "open"
        out 0x60, al
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
