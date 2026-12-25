; SPDX-License-Identifier: MIT
; Ops for the 286 chipsets that board straps set up and that look like a plain AT to the BIOS: C&T CS8220, G-2 GC101/GC102, Headland GC103, UMC UM82C230, VLSI VL82C100
; series, ZyMOS POACH (Intel 82230/82231), WD/Faraday FE3400. Macros only. The set of op names and their parameter counts is the shared interface. No port of any of these chipsets is read or written; the page references
; are in each boards/<b>/profile.inc. As src/chipset/discrete/, but for the POST line and CS_RESET_PRE.

; CS_EARLY: empty. Memory needs nothing before its first use, and none of the books describes a port 92h.
%macro CS_EARLY 0
%endmacro

; CS_A20_PRE: empty. A20 is the keyboard controller's output alone.
%macro CS_A20_PRE 0
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm), the CPU reset that POST follows (Setup's save, POST's own resumes). The CPU starts at FFFFF0. With A20 held low that
; is EFFFF0, where no ROM answers. INFERRED, no book says it hangs: it follows from the forced-low A20 (C&T p. 15, UMC p. 6-93, VLSI p. 4-54; the G-2 and Headland sheets do
; not describe the gate) and the ROM decode at FE0000-FFFFFF.
; So A20 is opened first, through the keyboard controller, the way every Atlas A20 step goes; POST closes it again. Uses AX, CX.
%macro CS_RESET_PRE 0
        mov al, 2
        call kbc_a20
%endmacro

; CS_QUIET: empty. Nothing to switch off, except on the GC103: EMS and shadow RAM that a program left on there
; (1EFh, p. 5-7) stay on over a warm start. That chip has no identification register, so Atlas could not know that it writes to a GC103.
%macro CS_QUIET 0
%endmacro

; CS_SIZE: empty. The straps chose the memory layout; the shared probe finds the top.
%macro CS_SIZE 0
%endmacro

; CS_MEM_RETRY retry, done: in ext_probe (cmos.asm). Empty: no memory relocation to retry.
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses SI.
%macro CS_REPORT 0
        mov si, s_strap
        call puts
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
