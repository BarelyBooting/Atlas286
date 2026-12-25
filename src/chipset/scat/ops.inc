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

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
