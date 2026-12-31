; SPDX-License-Identifier: MIT
; The 82C235 (SCAT) ops, macros only. Register facts: C&T 82C235 data book, revision 1.1, October 30, 1989, cited by page. The set of op names and their
; parameter counts is the shared interface; nothing else here follows another chipset's file.

; Configuration register access (p. 63): the index goes to 22h and the data access at 23h follows immediately. The book asks for no delay between the two and
; no unlock step, so there is none.
; SCAT index, value: write one register. Uses AX.
%macro SCAT 2
        mov ax, (%2) << 8 | (%1)
        out 0x22, al
        xchg al, ah
        out 0x23, al
%endmacro
; SCAT_RD index: AL = the register.
%macro SCAT_RD 1
        mov al, %1
        out 0x22, al
        in al, 0x23
%endmacro

; CS_A20_PRE: invoked in kbc_a20 (m9b.asm). A20 is the 8042 output; the chip combines it with its own port 92h bit 1 (pp. 38, 78), which Atlas never sets. A program may:
; CS_QUIET clears it.
%macro CS_A20_PRE 0
%endmacro

; CS_MEM_RETRY retry, done: invoked in ext_probe (cmos.asm). CS_SIZE already chose the layout with 384 KB above 1 MB: nothing to retry.
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: invoked in POST at .privok (post.asm), DS = CS. Prints the chip revision (40h) and the memory layout code (4Dh bits 3-0). Uses AX, SI.
%macro CS_REPORT 0
        call scat_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: invoked in base_init (post.asm). Nothing is kept in RAM: CS_REPORT reads the chip itself.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

; CS_EARLY: invoked first in POST (entry, post.asm), before any RAM access, on EVERY pass through the reset entry: power-on, warm start, and the resumes
; after a CPU reset (CMOS 0Fh), where RAM holds a running program. Contract: docs/CHIPSET-EARLY-OP.md. Empty: after power-on the chip already answers for one
; 512 KB bank at one wait state (p. 74), and POST masks NMI before it touches RAM on that path. NOT enough for a board wired for encoded RAS lines (pp. 40, 41).
%macro CS_EARLY 0
%endmacro

; CS_SIZE: invoked once on a cold start (post.asm .cold), after chipset_init and before ext_probe; never on a resume or a warm start. Contract: docs/CHIPSET-EARLY-OP.md.
; Finds the fitted DRAM banks and programs the layout.
%macro CS_SIZE 0
        call scat_size
%endmacro

; CS_QUIET: once per normal POST, cold or warm, never on a resume. EMS, shadow RAM and write protection that earlier software left on go off, A20 that it opened
; through port 92h is closed, and 256-640 KB is on the local bus again (docs/CHIPSET-EARLY-OP.md). Uses AX.
%macro CS_QUIET 0
        call scat_quiet
%endmacro

; CS_RESET_PRE (docs/CHIPSET-EARLY-OP.md): empty here, no byte.
%macro CS_RESET_PRE 0
%endmacro

; 0.95, shadow RAM and Setup's Chipset page (src/chipset/shadow.asm, src/setup/setup.asm CHIPSET_PAGE).
; 48h bits 7, 6 = 0: no ROM at F0000h-FFFFFh (p. 69). 49h bits 7, 6 and 0 = 1: F0000h-FFFFFh and C0000h-C7FFFh protected (p. 70). 4Bh bits 0, 1: RAM at C0000h,
; C4000h (p. 72). 4Ch bits 4-7: RAM at F0000h-FFFFFh (p. 73). ROM off, RAM on, copy, protect: Procedure 1.1 (p. 39).
%define SH_IX 0x22
%define SH_DA 0x23
SH_LEN  equ 10                ; bytes of one list: index, AND, OR per register, and a 0
%define SH_NAME 'C&T SCAT (82C235)'
%macro SH_ID 0                  ; CF = 1: this chip did not answer. Uses AX
        SCAT_RD 0x40            ; bits 7-4 are 0 on an 82C235 (p. 65)
        cmp al, 0x10
        cmc
%endmacro
%macro SH_ROOM 0                ; CF = 1: no RAM behind A0000h-FFFFFh to use. Uses AX
        SH_ID
        jc %%x
        SCAT_RD 0x4D            ; layouts 0-3 have no RAM left behind A0000h: 0011 gives it to extended memory (p. 74)
        and al, 0x0F
        cmp al, 4
%%x:
%endmacro
%macro SH_WAIT 0                ; AL = the wait states of a RAM access. Uses AX
        SCAT_RD 0x4D            ; bits 6-4: 000 = 0; 001 and 010 = 1 (p. 74)
        and al, 0x70
        cmp al, 1
        sbb al, al
        inc ax
%endmacro
%macro SH_LISTS 0
sh_sys: db 0x48, 0x3F, 0x00, 0x4C, 0x0F, 0xF0, 0
        times 3 db 0
        db 0x49, 0xFF, 0xC0, 0
        times 6 db 0
        db 0x48, 0xFF, 0xC0, 0x4C, 0x0F, 0x00, 0x49, 0x3F, 0x00, 0
sh_v16: db 0x4B, 0xFC, 0x01, 0
        times 6 db 0
        db 0x49, 0xFF, 0x01, 0
        times 6 db 0
        db 0x4B, 0xFC, 0x00, 0x49, 0xFE, 0x00, 0
        times 3 db 0
sh_v32: db 0x4B, 0xFC, 0x03, 0
        times 6 db 0
        db 0x49, 0xFF, 0x01, 0
        times 6 db 0
        db 0x4B, 0xFC, 0x00, 0x49, 0xFE, 0x00, 0
        times 3 db 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
