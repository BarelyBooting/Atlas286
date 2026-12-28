; SPDX-License-Identifier: MIT
; The Western Digital FE3600 ops (286 AT chip set: FE3001, FE3010B, FE3021, FE3031), macros only. Register facts: Western Digital "FE3600 Chip Set, Preliminary Technical
; Manual", WD1879 6-88, cited by its printed page (p. s.nn), and the data sheet "FE3021 Address Buffer and Memory Controller", 4/89 (sheet p. nn). The set of op names and
; their parameter counts is the shared interface. No physical board and no emulator has run this: a CPU model only (tests/test_fe3600.py).
; How the registers are reached, and what the books leave out: src/chipset/fe3600/fe3600.asm.

; FE_LOCK: a read of FFFFF locks the FE3021 registers (p. 5.5, sheet p. 6). On any other board it is a read of the ROM. Changes the flags only.
%macro FE_LOCK 0
        test al, [cs:0xFFFF]
%endmacro

; CS_EARLY: empty. The memory map after a power-on needs nothing (bank 1 at 0, bank 0 at 512 KB: p. 5.17, p. 5.19), and a resume keeps what the program set.
%macro CS_EARLY 0
%endmacro

; CS_QUIET: once per normal POST, cold or warm, never on a resume. RAM copies of ROM, write protection and ROM mapping that earlier software left on go off. So
; do EMS and the chip's second A20 gate, but not in the initial version of the FE3021 (fe3600.asm).
%macro CS_QUIET 0
        call fe_quiet
%endmacro

; CS_SIZE: empty. The power-on memory map is used as it is (fe3600.asm).
%macro CS_SIZE 0
%endmacro

; CS_A20_PRE: in kbc_a20 (m9b.asm). Empty. The FE3021 has a second A20 gate, FFF07 bit 1, ORed with the keyboard controller's (sheet p. 8). Atlas never opens it and CS_QUIET
; closes it, so in POST the keyboard controller alone decides. If a program opens it later, the BIOS call that closes A20 does not close it.
%macro CS_A20_PRE 0
%endmacro

; CS_RESET_PRE: first in cpu_reset_post (at.asm). The CPU starts at FFFFF0. With A20 held low that is FEFFF0, and the ROM answers at FF0000-FFFFFF only while it is set to
; 64 KB, the power-on setting (p. 5.15). So A20 is opened first; POST closes it again. The books do not say that this reset hangs: it follows from the two facts.
; The later sheet gives the same ROM addresses (sheet p. 16), and one open gate is enough (sheet p. 8), so FFF07 needs nothing here.
; Uses AX, CX.
%macro CS_RESET_PRE 0
        mov al, 2
        call kbc_a20
%endmacro

; CS_MEM_RETRY retry, done: in ext_probe (cmos.asm). Empty: the 384 KB of bank 0 above 640 KB are not used (fe3600.asm).
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses AX, DX, SI.
%macro CS_REPORT 0
        call fe_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
