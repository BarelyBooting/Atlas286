; SPDX-License-Identifier: MIT
; Atlas 286 (universal) - the ROM image, one ordered list for every board (M16 K0a; was repeated in each boards/<b>/board.asm).
; The board file includes its boards/<b>/profile.inc (capability flags, ATLAS_HELP_INC, ATLAS_CHIPSET_BODY, the chipset ops) and then this file.
; %fatal, not %error: NASM prints %error only on its last pass, and the missing body or ops stop it earlier with a less clear error.
; Order is layout: services fill from offset 0, POST is padded up to the reset entry at E05B. The chipset body sits at the slot the board files used.
%ifndef ATLAS_CHIPSET_BODY
%fatal "M16 K0a: the board profile names no chipset body (ATLAS_CHIPSET_BODY in boards/<b>/profile.inc)"
%endif
%ifndef ATLAS_CHIPSET_OPS
%fatal "M16 K0a: no chipset ops loaded (the board profile must include src/chipset/<chipset>/ops.inc)"
%endif
%ifdef E1DIAG
%ifndef NO_C1_GFX
%define NO_C1_GFX                  ; D235 (AR-54): the E1 diagnostic draws no graphics characters; leaving them out makes room below E05B for its TT and TC2 code
%endif
%ifndef NO_C1_VIDEO
%define NO_C1_VIDEO                ; D235: the built-in MDA/CGA video is left out too (the pre-C1 INT 10h stays; the PB686's VGA ROM owns the display anyway). Every E1DIAG
%endif                             ; build since D238 (the POST checks took the room); the E1D_BANKS build since D235
%endif
; 0.94: the POST report, the boot menu's box and the marked error lines (src/core/postscr.asm). It names POST's lines by their labels, so a build that takes
; one of the old line sets back (the identity and L0 configurations) has the plain log. -DM20_NO_UI: the 0.93 screens of POST; Setup is not a switch.
%ifndef M20_NO_UI
%ifndef M15_NO_UXP
%ifndef M15_NO_UXP2
%ifndef M17_NO_KBRLINE
%ifndef M17_NO_FPS1
%ifndef M17_NO_BOUNDED
%ifndef M18_NO_UX08
%ifndef M18_NO_FD11
%ifndef M18_NO_RELABEL
%ifndef M18_NO_FSER1
%ifndef M19_NO_ABSWAP
%ifndef E1DIAG
%ifndef NO_C1_VIDEO
%define POST_SCREEN
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%ifndef M19_NO_POSTWORDS       ; 0.95: the words of the start screen (banner, title, processor, memory test, ports, key line) and of its Setup rows
%define POSTWORDS_ON
%endif
; v0.95 (tools/m19_changes.json): each change with what it stands on. V095_NEEDS in tools/uxpbranch.py repeats these rules for the Setup rows and their help.
%ifndef M19_NO_BBOOT            ; start from B:, needs the drive exchange, the boot menu's choice and the floppy retries of INT 19h
%ifndef M19_NO_ABSWAP
%ifndef M18_NO_FD11
%ifndef M14_NO_G3
%define BBOOT_ON
%endif
%endif
%endif
%endif
%ifndef M19_NO_PARTGEO          ; the geometry a disk was partitioned with: for units addressed by LBA, on the CMOS shadow FD-06 loads
%ifndef M19_NO_GEOPACK
%ifndef M18_NO_FD01
%ifndef M18_NO_FD06
%ifndef M18_NO_FD13
%ifndef M14_NO_A15
%define PARTGEO_ON
%endif
%endif
%endif
%endif
%endif
%endif
%ifndef M20_NO_MULT             ; 0.96: Setup's "Fast disk transfers", CMOS 3Ch bit 5: in every build with block mode (HD_MUL, priv.inc: the same names), on the CMOS shadow FD-06 loads
%ifndef M18_NO_FD06
%ifndef M19_NO_SMALLHD
%ifndef M19_NO_ENTRYSEG
%ifndef M19_NO_PVONCE
%ifndef M19_NO_ATAWT
%ifndef M18_NO_FD13
%ifndef M14_NO_A15
%ifndef M14_NO_A16
%define BLKSET_ON
BLK_OFF equ 0x20                ; of CMOS 3Ch: set = Off, clear = Auto, as every CMOS saved before has it
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%endif
%ifndef M20_NO_SET97            ; 0.96: keyboard repeat, drive write cache, the pause on the report, the boot sector write warning. On top of both changes named below
%ifndef M17_NO_S2MARK
%ifndef M15_NO_KBR
%ifdef BLKSET_ON
%ifdef POST_SCREEN
%define SET97_ON
; CMOS 3Ch bit 4 = keyboard repeat Fast, bit 3 = boot sector write warning On; 38h bit 4 = drive write cache Off, bit 3 = pause On. All clear = as before. 3Dh bits 1-0
; are free as well and are NOT used: until 0.95 they were the ROM monitor and console redirection, so they can hold anything. No older version wrote 38h (the
; signature, A2h or A3h) with bits 4-3 set; one that finds them set takes its settings for invalid and loads the defaults.
S97_KBD equ 0x10                ; of 3Ch
S97_BSW equ 0x08
S97_WC  equ 0x10                ; of 38h
S97_PAU equ 0x08
S97_SIG equ 0xE6                ; what is left of 38h to compare with A2h: without bits 4-3 and bit 0 (a development build's save)
HO_WC   equ 0x0F                ; of the private byte HD_OPT: units 0-3 whose write cache is to be off,
HO_WCO  equ 0x80                ; but only with this bit, set when POST has judged the CMOS: before that a reset must send a drive nothing,
HO_BSW  equ 0x10                ; and the other three
HO_KBD  equ 0x20
HO_PAU  equ 0x40
%endif
%endif
%endif
%endif
%endif
%ifndef M19_NO_SETUPPW          ; the Setup password. On top of BBOOT_ON: its bits share 39h with the boot order, whose readers mask since then
%ifdef BBOOT_ON
%define SETUPPW_ON
PW_BITS equ 0x3EFC              ; of the word at CMOS 39h: 39h bits 7-2 and 3Ah bits 5-1. All 0 = no password
%endif
%endif
%include "src/core/priv.inc"        ; M9d: every private BDA byte, one table
%include "src/storage/geometry.inc"
%include "src/storage/ata.inc"
%include "src/core/int13.asm"
%ifdef SHADOW_ON
%ifndef M19_NO_SPINUP
%include "src/storage/spinup.inc"      ; a shadow board: the gap at E831 has the chipset's lines (entries.asm)
%endif
%endif
%include "src/storage/floppy.inc"
%include "src/storage/atapi.inc"
%include "src/storage/eltorito.inc"
%include "src/core/svc.asm"
%include "src/core/at.asm"        ; M9a: shutdown dispatch, INT 15h 87h/89h/83h/86h, IRQ8
%include "src/core/m9b.asm"       ; M9b: A20 handshake + INT 15h 24xx, 80287, NMI, INT 17h, equipment word
%include "src/core/video.asm"
%include "src/core/int10.asm"
%include "src/core/int10c1.asm"   ; C1 (D18 V1+V2): built-in MDA/CGA INT 10h + original font; inert while a video ROM owns the display (VID_BI)
%include "src/core/cmos.asm"
%include "src/core/postcodes.asm"   ; B3: the POST error table, post_say, the beeper
%include "src/core/exc.asm"         ; M17 T1-1 (D121): INT 00h / INT 06h report-and-halt handlers
%include "src/core/memtest.asm"   ; B1: RAM test engine (Quick / Thorough, base + extended memory)
%include "src/core/hwchk.asm"     ; M18 (D238, AR-56 item 3): the warn-and-continue POST checks: refresh, IRQ 0, counters 0 and 2, ROM checksum, RTC, CMOS size
%include "src/core/serial.asm"
%include "src/setup/setup.asm"
%include "src/core/postscr.asm"     ; 0.94: no byte without POST_SCREEN
%include "src/storage/bswarn.inc"   ; 0.96: the boot sector write warning, and what POST does with the four settings
%include "src/core/ivt.asm"         ; M12 (D42): POST stack out of the IVT, IVT settled before the option-ROM scan (lands in the free space after setup, not in post.asm's E05B region)
%include "src/core/basemem.asm"     ; M19: the block's locator and its ROM fallback (ATLAS_BASE_LOCATE: every board since v0.95), in the same free space
%include "src/core/post.asm"
%ifdef E1DIAG
%include "src/core/e1diag.asm"     ; D232 (AR-52): the E1 diagnostic, test build only
%endif
%include ATLAS_CHIPSET_BODY      ; M16 K0a: the board's chipset_init (boards/<b>/profile.inc names it)
%include "src/core/entries.asm"      ; M9d: IBM-address entry points (F065 VIDEO_IO etc.)
%include "src/core/reset.asm"
