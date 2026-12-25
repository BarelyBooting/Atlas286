; SPDX-License-Identifier: MIT
; The Suntac ST62C00x / ST62BC00x ops, macros only. Included by port-e8.inc or port-98.inc, which name the EMS port; a board profile includes one of those two, never this
; file. Sources and page numbers: suntac.asm. No physical board has run this: a CPU model (tests/test_suntac.py) only.

; CS_EARLY: first in POST, before any RAM access and before POST starts refresh (checkpoint 03h). "After power is turned on, and before DRAM begins refreshing, an initial
; value needs to be written in EMS Register R0 (This writing to be done within BIOS ROM)" (manual p. 14). The manual does not say what goes wrong without it.
; It runs on every pass through the reset entry, so also while refresh is running, with the value R0 already has. The manual describes writes to R0-R7 in normal use, with
; R0 bit 7 to be polled afterwards (p. 14, item 2). If a program has moved the port (R0 sets its own address, p. 17), the write misses the chip. Changes AL.
%macro CS_EARLY 0
        SUNTAC_R0_OUT
%endmacro

; CS_QUIET, CS_SIZE, CS_A20_PRE, CS_RESET_PRE, CS_MEM_RETRY: empty. The pins set the memory (sheet p. 20); A20 is the keyboard controller's alone (A20GATE, sheet p. 22).
%macro CS_QUIET 0
%endmacro
%macro CS_SIZE 0
%endmacro
%macro CS_A20_PRE 0
%endmacro
%macro CS_RESET_PRE 0
%endmacro
%macro CS_MEM_RETRY 2
%endmacro

; CS_REPORT: at .privok (post.asm), DS = CS. Uses AX, SI.
%macro CS_REPORT 0
        call suntac_report
%endmacro

; CS_READBACK_RESTORE / CS_READBACK_SAVE: in base_init (post.asm). Nothing is kept in RAM.
%macro CS_READBACK_RESTORE 0
%endmacro
%macro CS_READBACK_SAVE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
