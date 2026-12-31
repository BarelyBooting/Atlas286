; SPDX-License-Identifier: MIT
; C&T CS8221 NEAT chipset ops (written 2026-12-26 from the data book; body and page cites in neat.asm). Macros only: this file emits no bytes where it
; is included. Every chipset dir defines the same ops with the same parameter counts.

; CS_EARLY: empty. RAM works at power-on: bank 0 is on as 256K parts (data book, both editions, p. 49).
%macro CS_EARLY 0
%endmacro

; CS_QUIET: shadow RAM, EMS off, the 8042 in charge of A20, on a warm start too, where chipset_init does not run and must not. A CPU reset leaves them on (p. 18-19).
%macro CS_QUIET 0
        call neat_quiet
%ifdef TIMING_ON
        call tm_quiet           ; 0.95: the chip's own wait states and bus clock; not in neat_quiet, which the resumes run too
%endif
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
; off (p. 47). The books do not mention it: this is inferred from the decode. It writes no chipset register and uses AX and CX.
; Every caller of cpu_reset_post has a stack: ext_probe (protected mode, SS still the real-mode 0030h), mt_pm_code (SS = 20h, set over POST's stack) and
; Setup's do_save (real mode).
%macro CS_RESET_PRE 0
        mov al, 2
        call kbc_a20
%endmacro

; 0.95, shadow RAM and Setup's Chipset page (src/chipset/shadow.asm, src/setup/setup.asm CHIPSET_PAGE).
; 65h bit 0 = 1: no ROM at F0000h; bits 4 and 7 = 1: F0000h and C0000h protected (p. 47). 68h bits 0, 1: RAM at C0000h, C4000h (p. 48). 69h bits 4-7: RAM at
; F0000h-FFFFFh (p. 49). ROM goes first and comes back first: the routine runs in low RAM meanwhile. The book gives no order.
%define SH_IX 0x22
%define SH_DA 0x23
SH_LEN  equ 7                ; bytes of one list: index, AND, OR per register, and a 0
%define SH_NAME 'C&T NEAT (82C212)'
%macro SH_ID 0                  ; CF = 1: this chip did not answer. Uses AX
        call neat_det
%endmacro
%macro SH_ROOM 0                ; CF = 1: no RAM behind A0000h-FFFFFh to use. Uses AX
        SH_ID
        jc %%x
        mov al, 0x6B            ; bit 6: A0000h-FFFFFh has been moved to 1 MB (p. 50)
        call neat_rd
        test al, 0x40
        stc
        jnz %%x
        mov al, 0x6A            ; bits 7-5: 60h = 640 KB, 80h = 512 KB, less = nothing in banks 0 and 1 (p. 49)
        call neat_rd
        and al, 0xE0
        cmp al, 0x81            ; CF = 1 for all of these
%%x:
%endmacro
%macro SH_WAIT 0                ; AL = the wait states of a RAM access. Uses AX
        mov al, 0x6B            ; bit 5 (p. 50)
        call neat_rd
        shr al, 5
        and al, 1
%endmacro
%macro SH_LISTS 0
sh_sys: db 0x65, 0xEE, 0x01, 0x69, 0x0F, 0xF0, 0
        db 0x65, 0xFF, 0x10, 0
        times 3 db 0
        db 0x65, 0xEE, 0x00, 0x69, 0x0F, 0x00, 0
sh_v16: db 0x68, 0xFC, 0x01, 0
        times 3 db 0
        db 0x65, 0xFF, 0x80, 0
        times 3 db 0
        db 0x68, 0xFC, 0x00, 0x65, 0x7F, 0x00, 0
sh_v32: db 0x68, 0xFC, 0x03, 0
        times 3 db 0
        db 0x65, 0xFF, 0x80, 0
        times 3 db 0
        db 0x68, 0xFC, 0x00, 0x65, 0x7F, 0x00, 0
%endmacro

; 0.95, wait states and the bus clock (src/chipset/timing.asm). CMOS 36h = 62h bits 5-0 and 37h = 6Bh bits 5, 1, 0, each XOR the power-on value.
;   62h (p. 31)  1-0 bus clock: 00 = CLK2IN/2 (power-on), 01 = CLK2IN, 10 = ATCLK, 11 reserved.  3-2 wait states of an 8-bit bus cycle: 2 to 5 (5).  5-4 of a 16-bit
;                bus cycle: 0 to 3 (3).  7-6 reserved, kept as found.
;   6Bh (p. 50)  1-0 wait states of the ROM: 0 to 3 (3).  5 of the RAM: 0 or 1 (1).
; The bus clock goes into 62h first and the CPU clock into 60h after it (p. 20); 60h is never written, so the CPU stays on CLK2IN.
%define TM_BITS 0x233F
%define TM_REG1 0x62
%define TM_REG2 0x6B
%macro TM_LEGAL 0               ; CF = 1: BL has the reserved bus clock code. Uses AL
        mov al, bl
        and al, 3
        cmp al, 3
        cmc
%endmacro
%macro TM_REGS 0                ; BL, BH -> AL = 62h, AH = 6Bh
        mov al, TM_REG2
        call neat_rd
        and al, 0xDC
        or al, 0x23
        xor al, bh
        mov ah, al
        mov al, TM_REG1
        call neat_rd
        and al, 0xC0
        or al, 0x3C
        xor al, bl
%endmacro
%macro TM_SET 0                 ; AL -> 62h, AH -> 6Bh, from ROM. Uses AX
        push ax
        mov al, TM_REG2
        call neat_wr
        pop ax
        mov ah, al
        mov al, TM_REG1
        call neat_wr
%endmacro
%macro TM_OUT 0                 ; the bytes at DS:SI. Uses AL, SI
        mov al, TM_REG1
        out 0x22, al
        lodsb
        out 0x23, al
        mov al, TM_REG2
        out 0x22, al
        lodsb
        out 0x23, al
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
