; SPDX-License-Identifier: MIT
; C&T CS8221 NEAT chipset ops (written 2026-12-26 from the data book; body and page cites in neat.asm). Macros only: this file emits no bytes where it
; is included. Every chipset dir defines the same ops with the same parameter counts.

; CS_EARLY: empty. RAM works at power-on: bank 0 is on as 256K parts (data book, both editions, p. 49).
%macro CS_EARLY 0
%endmacro

; CS_QUIET: shadow RAM, EMS and the chipset's own A20 hold off, on a warm start too, where chipset_init does not run. A CPU reset leaves them on (p. 18-19).
%macro CS_QUIET 0
        call chipset_init
%endmacro

; CS_SIZE: cold start only. Measures banks 0 and 1 and gives 80000h-9FFFFh to the system board. Keeps every register.
%macro CS_SIZE 0
        call neat_size
%endmacro

; CS_A20_PRE: empty. chipset_init has cleared index 6Fh bit 1, so the 8042 gate alone decides (p. 15, 52), and nothing in Atlas sets it again.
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

; CS_RESET_PRE: empty. The data book asks for nothing before a CPU reset (p. 18-19), and chipset_init has left the ROM at F0000h.
%macro CS_RESET_PRE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
