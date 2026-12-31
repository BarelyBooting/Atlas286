; SPDX-License-Identifier: MIT
; Atlas 286 (universal): the fixed F000 region E05B-FFEF. M9d entry points; M15 L0 (docs/M15-L0-CONTRACT.md): the WHOLE classic fixed-address inventory.
; Own code (D2); the addresses are the public, long-standing IBM AT / clone convention (video, disk and network option ROMs and some programs chain to them or read them).
; Each ENTRY is a near JMP to our handler; the handlers end in IRET / RETF 2 as an interrupt handler must, so both "INT n" and "PUSHF + CALL FAR F000:xxxx" reach them.
;
; Finding (M9d, 86Box, the F2 investigation): the video BIOS of a VGA card passes the INT 10h functions it does not implement on to the system board handler at
; F000:F065. Our ROM had nothing there (FFh fill = the 286 opcode FF FF = invalid), so MS-DOS EDIT and Fractint hung (silent invalid-opcode loop).
;
; M15 L0 rules (D79 M15Q-04/-05/-06): (1) this region holds ONLY the items below and FFh fill: the POST body (`entry`, src/core/post.asm) lives below E05B and is reached through `reset_entry`;
; (2) an item that cannot be placed at its address is a BUILD ERROR in every build (the M9d macro silently left it out, which is how E6F2, E739, E82E and E987
; went missing in M9d-M14); (3) every address is one kind: ENTRY (near JMP), TABLE (the table the service hands out), IRET_AT (CFh) or DEVIATION (Atlas has no
; such table or service here: FFh fill, recorded in the matrix). 0.95 (D434, the owner, 2026-12-28) changes rule (1): the gaps between the items may also hold
; declared blocks. BLOCK address, limit, name ... BLOCK_END name: the block starts at its address, and a block that passes its limit stops the build. A board or
; switch without the block leaves FFh there. tools/fixedmap.py holds the list of blocks and the gaps on offer; any other byte or symbol here still fails
; tests/test_m15_entries.py. tools/fixedmap.py parses these lines for tests/test_m15_entries.py, the iron check R03 and the matrix.
%macro FIXED_AT 1               ; pad with FFh to address %1, or stop the build
%if ($ - $$) > %1
%error L0: the fixed address %1 cannot be placed: the code before it has passed it (docs/M15-L0-CONTRACT.md rule 2)
%endif
        times %1 - ($ - $$) db 0xFF
%endmacro
%macro ENTRY 2-3                ; address, handler [, label defined at the address]
%ifdef BUG_NO_ENTRIES           ; RED fixture: no entry points (M9c2 behaviour: F000:F065 is FFh fill)
%else
        FIXED_AT %1
%if %0 > 2
%3:
%endif
        jmp near %2
%endif
%endmacro
%macro TABLE 2                  ; address, label; the table's bytes follow the macro line
        FIXED_AT %1
%2:
%endmacro
%macro IRET_AT 1-2             ; address [, label defined at the address; none in an M17_NO_FF53 build, where the unused vectors point at the IRET in the POST body]
        FIXED_AT %1
%ifndef M17_NO_FF53
%if %0 > 1
%2:
%endif
%endif
        iret
%endmacro
%macro BLOCK 3                  ; address, limit (first byte that is not its own), name; the block's bytes follow the macro line
        FIXED_AT %1
%3:
%endmacro
%macro BLOCK_END 2              ; the same name and limit again
%2_end:
%if ($ - $$) > %1
%error GAP: the block %2 has passed its limit %1 (src/core/entries.asm)
%endif
%endmacro
%macro DEVIATION 2+              ; address, reason: emits nothing (the address stays FFh fill), keeps the inventory in one place
%endmacro

        ENTRY 0xE05B, entry, reset_entry  ; RESET: F000:FFF0 jumps here; the POST body `entry` (src/core/post.asm) runs from below E05B
%ifdef MFMSET_ON
        BLOCK 0xE05E, 0xE2C3, mfm_set   ; 0.95: the Setup panel of the MFM hard disks
%define MFS_PART1
%include "src/setup/mfmset.inc"
%undef MFS_PART1
        BLOCK_END 0xE2C3, mfm_set
%endif
        ENTRY 0xE2C3, nmi_int           ; NMI_INT (INT 02h)
%ifdef MFM_ON
        BLOCK 0xE2C6, 0xE401, mfm_text  ; 0.95: the MFM hard disk driver, POST's texts and the drive's name
%define MF_PART3
%include "src/storage/mfm.inc"
%undef MF_PART3
%ifdef MFMSET_ON
%define MFS_PART2
%include "src/setup/mfmset.inc"
%undef MFS_PART2
%endif
        BLOCK_END 0xE401, mfm_text
%endif
%ifdef HDT_ON
        BLOCK 0xE401, 0xE6F2, hd_types  ; 0.95: the fixed-disk type table (INT 41h still points at T41 in the private block, which holds the numbers in use)
%include "src/storage/hdtypes.inc"
%ifdef BUG_GAP_GROW
        times 2 db 0                    ; RED fixture: one byte more than the gap holds
%endif
        BLOCK_END 0xE6F2, hd_types
%endif
        ENTRY 0xE6F2, int19             ; BOOT_STRAP
        TABLE 0xE6F5, cfg_table         ; INT 15h C0h configuration table (ES:BX = F000:E6F5); was in svc.asm
        dw 8
        db 0xFC, 0x01, 0, 0x70, 0, 0, 0, 0    ; M9a: model FC (AT), submodel 01, rev 0; feature 1: 2nd 8259, RTC, INT 15h/4Fh called
        TABLE 0xE729, bauddiv           ; INT 14h AH=00h divisors: 110, 150, 300, 600, 1200, 2400, 4800, 9600 baud (src/core/serial.asm); was in serial.asm
        dw 1047, 768, 384, 192, 96, 48, 24, 12
%ifdef BUG_L0_GROW
        db 0                            ; RED fixture (L0-R1): one byte pushed into the E739 window must stop the build
%endif
        ENTRY 0xE739, int14             ; RS232_IO
%ifdef PARTGEO_ON
        BLOCK 0xE73C, 0xE82E, part_geo  ; 0.95: the geometry a disk was partitioned with
%include "src/storage/partgeo.inc"
%ifdef BUG_GAP_GROW
        times 0xE82F - ($ - $$) db 0    ; RED fixture: one byte more than the gap holds
%endif
        BLOCK_END 0xE82E, part_geo
%endif
        ENTRY 0xE82E, int16             ; KEYBOARD_IO
%ifdef SHADOW_ON
%define E831_USED
%elifndef M19_NO_SPINUP
%define E831_USED
%endif
%ifdef E831_USED
        ; 0.95: a shadow board has the lines the switch prints here; every other board the wait for a disk that is still spinning up
        ; (src/storage/spinup.inc; a shadow board has that after int13.asm, src/core/rom.asm). One block, one name.
        BLOCK 0xE831, 0xE987, shadow_c
%ifdef SHADOW_ON
%define SHADOW_TXT
%include "src/chipset/shadow.asm"
%undef SHADOW_TXT
%define CHIP_PART_6
%include "src/chipset/timing.asm"
%undef CHIP_PART_6
%ifdef TIMING_ON
%define CHIP_PART_4
%include "src/chipset/timing.asm"
%undef CHIP_PART_4
%define CHIP_PART_5
%include "src/chipset/timing.asm"
%undef CHIP_PART_5
%define CHIP_PART_9
%include "src/chipset/timing.asm"
%undef CHIP_PART_9
%endif
%else
%include "src/storage/spinup.inc"
%endif
        BLOCK_END 0xE987, shadow_c
%endif
        ENTRY 0xE987, int09             ; KB_INT
%ifdef SHADOW_ON
        BLOCK 0xE98A, 0xEC59, shadow_a  ; 0.95: the switch to shadow RAM, at the end of POST
%include "src/chipset/shadow.asm"
%ifdef TIMING_ON
%define CHIP_PART_2
%include "src/chipset/timing.asm"
%undef CHIP_PART_2
%endif
%ifdef BUG_SH_GROW
        times 0xEC5A - ($ - $$) db 0    ; RED fixture: one byte more than the gap holds
%endif
        BLOCK_END 0xEC59, shadow_a
%endif
        ENTRY 0xEC59, int13             ; DISKETTE_IO
%ifdef ATLAS_FLOPPY
%ifdef MFM_ON
        BLOCK 0xEC5C, 0xEF57, mfm_post  ; 0.95: the MFM hard disk driver, the part POST runs
%define MF_PART2
%include "src/storage/mfm.inc"
%undef MF_PART2
%ifdef MFMSET_ON
%define MFS_PART3
%include "src/setup/mfmset.inc"
%undef MFS_PART3
%endif
        BLOCK_END 0xEF57, mfm_post
%endif
        ENTRY 0xEF57, int0e             ; DISK_INT
%ifdef SHADOW_ON
        BLOCK 0xEF5A, 0xEFC7, chip_b    ; 0.95: the INS key that leaves the chipset settings out
%define CHIP_PART_7
%include "src/chipset/timing.asm"
%undef CHIP_PART_7
%ifdef TIMING_ON
%define CHIP_PART_8
%include "src/chipset/timing.asm"
%undef CHIP_PART_8
%endif
        BLOCK_END 0xEFC7, chip_b
%endif
        TABLE 0xEFC7, fd_dpt_def        ; INT 1Eh default (ivt_settle installs F000:EFC7 before the option-ROM scan; fd_init replaces it only while it is still this):
        DPT SPEC35, 18, 0x1B, FMT144G   ;   a copy of fd_dpt row 0 (1.44 MB defaults); fd_dpt keeps all six rows for the per-type choice (src/storage/floppy.inc)
%endif
        ENTRY 0xEFD2, int17             ; PRINTER_IO
%ifdef BBOOT_ON
        BLOCK 0xEFD5, 0xF065, bboot     ; 0.95: start from drive B:. Only the 86box-neat goes past F045 (tests/test_m15_entries.py: a block may cover a recorded address)
        BBOOT_CODE                      ; the macro is in src/core/svc.asm, beside INT 19h
%ifdef MFMSET_ON
%define MFS_PART6
%include "src/setup/mfmset.inc"         ; and the head of the MFM Setup panel
%undef MFS_PART6
%endif
%ifdef TIMING_ON
%define CHIP_PART_11
%include "src/chipset/timing.asm"       ; and Setup's save of the chipset timing
%undef CHIP_PART_11
%endif
        BLOCK_END 0xF065, bboot
%endif
        DEVIATION 0xF045, "no table of Atlas is on record for this address"
        ENTRY 0xF065, int10             ; VIDEO_IO  <- the one a VGA BIOS chains to
%ifdef MFMSET_ON
        BLOCK 0xF068, 0xF0A4, mfm_str   ; 0.95: two strings of the MFM Setup panel
%define MFS_PART5
%include "src/setup/mfmset.inc"
%undef MFS_PART5
        BLOCK_END 0xF0A4, mfm_str
%endif
%ifndef NO_C1_VIDEO
        TABLE 0xF0A4, c1_vpt_tab        ; the 88-byte INT 1Dh video parameter table (vid_init points INT 1Dh here); was in src/core/int10c1.asm
        db 0x38, 0x28, 0x2D, 0x0A, 0x1F, 0x06, 0x19, 0x1C, 0x02, 0x07, 0x06, 0x07, 0, 0, 0, 0   ; 00h: modes 0,1 (40x25)
        db 0x71, 0x50, 0x5A, 0x0A, 0x1F, 0x06, 0x19, 0x1C, 0x02, 0x07, 0x06, 0x07, 0, 0, 0, 0   ; 10h: modes 2,3 (80x25)
%ifdef BUG_C1_CRTC
        db 0x38, 0x28, 0x2D, 0x0A, 0x7E, 0x06, 0x64, 0x70, 0x02, 0x01, 0x06, 0x07, 0, 0, 0, 0   ; RED fixture: R4 = 7Eh
%else
        db 0x38, 0x28, 0x2D, 0x0A, 0x7F, 0x06, 0x64, 0x70, 0x02, 0x01, 0x06, 0x07, 0, 0, 0, 0   ; 20h: modes 4,5,6 (graphics)
%endif
        db 0x61, 0x50, 0x52, 0x0F, 0x19, 0x06, 0x19, 0x19, 0x02, 0x0D, 0x0B, 0x0C, 0, 0, 0, 0   ; 30h: mode 7 (MDA)
        dw 0x0800, 0x1000, 0x4000, 0x4000                                                       ; 40h: regen lengths, indexed by mode >> 1
        db 40, 40, 80, 80, 40, 40, 80, 80                                                       ; 48h: columns, modes 0-7
        db 0x2C, 0x28, 0x2D, 0x29, 0x2A, 0x2E, 0x1E, 0x29                                       ; 50h: mode control (3x8h) values, modes 0-7
%endif
%ifdef MFM_ON
        BLOCK 0xF0FC, 0xF841, mfm_drv   ; 0.95: the MFM hard disk driver
%define MF_PART1
%include "src/storage/mfm.inc"
%undef MF_PART1
%ifdef MFMSET_ON
%define MFS_PART4
%include "src/setup/mfmset.inc"
%undef MFS_PART4
%endif
        BLOCK_END 0xF841, mfm_drv
%endif
        ENTRY 0xF841, int12             ; MEMORY_SIZE_DET
        ENTRY 0xF84D, int11             ; EQUIPMENT
        ENTRY 0xF859, int15             ; SYSTEM SERVICES (CASSETTE_IO on a PC)
%ifdef SHADOW_ON
        BLOCK 0xF85C, 0xFA6E, shadow_b  ; 0.95: Setup's Chipset page (the macro is in src/setup/setup.asm, beside the other pages)
        CHIPSET_PAGE
        HELP_CHIPSET            ; some of its help texts (tools/mkhelp.py CHIP_ROOM)
        BLOCK_END 0xFA6E, shadow_b
%endif
%ifndef NO_C1_VIDEO
%ifndef NO_C1_FONT
        TABLE 0xFA6E, c1_font           ; the 8x8 font, codes 00h-7Fh (1024 bytes, exactly FA6E-FE6D); was in src/core/int10c1.asm (the low half)
%include "build/font8x8.inc"   ; GENERATED from src/core/font/font8x8.txt by tools/c1/mkfont.py on every build (1024 bytes: codes 00h-7Fh, 8 bytes each)
%endif
%endif
        ENTRY 0xFE6E, int1a             ; TIME_OF_DAY
%ifdef TIMING_ON
        BLOCK 0xFE71, 0xFEA5, chip_a    ; 0.95: the chipset timing put in force
%define CHIP_PART_3
%include "src/chipset/timing.asm"
%undef CHIP_PART_3
        BLOCK_END 0xFEA5, chip_a
%endif
        ENTRY 0xFEA5, int08             ; TIMER_INT
%ifdef SHADOW_ON
        BLOCK 0xFEA8, 0xFF53, chip_d    ; 0.95: the chipset settings before the RAM test
%define CHIP_PART_1
%include "src/chipset/timing.asm"
%undef CHIP_PART_1
        BLOCK_END 0xFF53, chip_d
%endif
        DEVIATION 0xFEF3, "vector offset table: Atlas's vec_table (src/core/svc.asm) is a different form, no known caller reads this address"
        IRET_AT 0xFF53, dummy_int       ; D11: the IRET every unused vector points at on an IBM BIOS (was a 3-byte JMP to dummy_int, so FF54 was mid-instruction). M17 B2-05 (D143 T-08): POST's fill now points there (label dummy_int; before, at an IRET in the POST body)
%ifndef M17_NO_PRTSC
        ENTRY 0xFF54, int05, int05_ent  ; M17 B2-04 (D143 T-08): INT 05h Print Screen; the vector points here (src/core/svc.asm int05). Before: an IRET (the M16 line below)
%else
        IRET_AT 0xFF54                  ; INT 05h Print Screen address: DEVIATION in the matrix (Atlas has no print-screen service; INT 05h is the default IRET too): a direct far call gets a clean IRET
%endif
%ifndef M19_NO_ALARM
        BLOCK 0xFF57, 0xFFD9, alarm_rtc ; 0.95: the RTC alarm; FFD9h-FFEFh stays closed (programs read it, and the lane balance bytes are there)
%include "src/core/alarm.inc"
%ifdef BUG_ALARM_GROW           ; RED fixture: one byte more than the block may hold
        times 0xFFDA - ($ - $$) db 0
%endif
        BLOCK_END 0xFFD9, alarm_rtc
%endif
