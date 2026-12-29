; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M9d2: the ONE place that owns every private byte the BIOS keeps. Own code (D2). Included first by both boards.
;
; D18 (the owner, 2026-10-06, binding): NO Atlas private data anywhere in the BDA 40:A1-40:FF, NO EBDA published at 40:0E (on an AT that word is the LPT4 port),
; equipment video bits 00b with EGA/VGA. M9d (be473d6) had put the private scratch in 40:AC-AF, 40:B0-CD, 40:D0-EF; M9d2 moves all of it into ONE private block.
;
; THE BLOCK: the top 1 KB of the 640 KB conventional memory, segment PRIV_SEG = 9FC0h (physical 9FC00h-9FFFFh). POST lowers 40:13 (and so INT 12h, the
; "Base memory" line and the CMOS base-memory bytes) from 640 to PRIV_KB = 639 and does NOT write 40:0E (it stays 0). Nothing is stored in the IVT or the BDA.
; HOW HANDLERS FIND IT: the segment is a build-time constant of the board (PRIV_KB below; both boards: 640 KB base RAM). It never changes, so other software
; that lowers 40:13 later (DOS drivers, XENIX, boot-sector code) cannot move it or make it undiscoverable; POST refuses a machine with less than 640 KB
; of base RAM (message + halt) rather than guess. Why not a CMOS byte / a derived value: docs/M9d2.md "Design choice".
; Every access to a field goes through the PV macro below (DS is switched to the block for exactly one instruction, flags survive).
;
; BLOCK LAYOUT (offsets from PRIV_SEG:0000):
;   00-0F  header: the ASCII bytes 'ATLP' at 00, their bitwise complement at 04, block length (0400h) at 08, layout version at 0A.
;          Written by every POST (cold or warm) after memory initialisation; a shutdown resume (05h/09h/0Ah) never touches it.
;   10-FF  runtime state, class (b)/(c) in docs/M9d2.md, plus two bench-evidence records (SYSF_REC, A20_RES) the BIOS itself reads only inside POST.
;   100-13F POST scratch, class (a): live only until INT 19h; ser_post_end / post_scratch_clear zero it just before the boot.
;   140-1FF runtime state (b), M14 extension (the 10-FF zone is full): same rules as 10-FF; priv_create zeroes the whole 1 KB every POST.
;   200-3FF zero, reserved. M15 B3 (PB686 only, src/core/m9b.asm nmi_scan) uses 200-33F as scratch AFTER the NMI that halts the machine (the 87h table and a 256-byte buffer); nothing else does.
; tests/test_m9d.py F2a and tests/priv.py parse this file: no overlaps, every field inside its zone.

; M15 A1 (D77): ATLAS_SPEED_CTL (set by the board file: the PB686 only) says the board has a CPU speed line on the 8042 output port; M15_A1 is that AND not -DM15_NO_A1 (the fallback image
; without the whole speed group). Every speed-control byte of code is under M15_A1, so a board without the line assembles exactly as in M14.
%ifdef ATLAS_SPEED_CTL
%ifndef M15_NO_A1
%define M15_A1
%endif
%endif

; POPF_I: load the flags on the stack, as POPF does, through an IRET (popf_i, svc.asm). Intel's 80286 B-2/B-3 information sheet (21 November 1984, item 4):
; a POPF executed with interrupts off can let a pending interrupt in, even when the flags it loads have IF = 0. IRET does not. Real mode only: in protected
; mode IRET loads CS as a selector, and ext_probe runs with F000h still in it (it uses cmos_wr_off). Four bytes of stack more than POPF.
; tests/test_popf.py; -DM19_NO_POPF gives the POPF back.
%macro POPF_I 0
%ifndef M19_NO_POPF
        push cs
        call popf_i
%else
        popf
%endif
%endmacro

PRIV_KB  equ 639                ; board constant: the block starts at this KB boundary (top of 640 KB). Boards with less base RAM would need the CMOS scheme (docs/M9d2.md)
PRIV_SEG equ PRIV_KB * 64
PRIV_PHYS equ PRIV_SEG * 16
PRIV_SIG_LO equ 0x5441          ; bytes 'A' 'T' (offset 0)
PRIV_SIG_HI equ 0x504C          ; bytes 'L' 'P' (offset 2): the header reads 'ATLP'
PRIV_HOME equ 0x12              ; F-5170-PRIVLOC: M19_BASEMEM boards keep the block's code ((top - 192) / 64, in bits 6-4, from the top POST sized) at 40:12, the BDA byte the
                                ; IBM map calls reserved (manufacturing test), outside the 40:A1-40:FF range named above. The choice of this byte is provisional (review pending). No byte elsewhere

; M19: ATLAS_BASE_LOCATE (set by a board file: the ibm5170 only) says base memory may be any 64 KB step from
; 256 to 640 KB, so the block's segment is not a constant: every access finds the block through priv_loc (src/core/basemem.asm), which checks the code of the
; top and the block's header and falls back to a 1 KB zero block in ROM. M19_NO_5170MEM folds it back.
; F-5170-PRIVLOC: POST keeps the code of the top it sized at 40:PRIV_HOME (priv_home); priv_loc reads that byte, so no block access touches port 70h/71h.
; F-5170-HOMEDIRECT (2026-12-21): the code comes from the sized top itself; POST still writes it into CMOS 3Bh bits 6-4 (top_put), which this build never reads
; back to find the block. M19_NO_PRIVLOC folds PRIVLOC back (priv_loc reads CMOS 3Bh on every access, as before).
; Every macro below emits exactly the bytes it always did when the capability is off, so the other boards stay byte-identical.
%ifdef ATLAS_BASE_LOCATE
%ifndef M19_NO_5170MEM
%define M19_BASEMEM
%endif
%endif
%ifdef M19_BASEMEM
%ifdef ATLAS_NMI_LOCALISE
%error "M19_BASEMEM: M15 B3 (ATLAS_NMI_LOCALISE) is not built with the base-memory locator: it tracks what port 70h holds across block accesses (B3_M70), and the M19_NO_PRIVLOC locator writes 70h on every access. The combination has never been built or tested"
%endif
%ifdef COUNT_SHUT
%error "M19_BASEMEM: COUNT_SHUT counts in the block from the stackless shutdown path; not built with the locator"
%endif
%macro PV 1+                    ; one instruction on a private field: DS = the private block (located) for that instruction only; flags are preserved
        push ds
        call priv_ds
        %1
        pop ds
%endmacro
%macro PDS 0                    ; DS = the private block (the caller pushed DS); flags and every other register preserved
        call priv_ds
%endmacro
%macro PSEGA 0                  ; AX = the private block's segment; flags and every other register preserved
        call priv_loc
%endmacro
%macro PSEG 1                   ; %1 (a general register other than AX) = the private block's segment; flags and every other register preserved
        push ax
        call priv_loc
        mov %1, ax
        pop ax
%endmacro
%macro PSEGM 1                  ; the word at %1 (no AX in the address) = the private block's segment; flags and every register preserved
        push ax
        call priv_loc
        mov word %1, ax
        pop ax
%endmacro
%macro PSEG_DS_NS 0             ; DS = the private block WITHOUT a stack (the shutdown resume: SS:SP may be 0000:0000, see B4 in at.asm). AX and the flags change.
%ifndef M19_NO_PRIVLOC
        mov ax, 0x40            ; F-5170-PRIVLOC: priv_loc's lookup written out (no call, no push, no port): the code in the RAM home 40:PRIV_HOME,
        mov ds, ax              ; then the block's header
        mov al, [PRIV_HOME]
%ifndef BUG_M19_NOVALIDATE
        test al, 0x8F           ; a bit outside 6-4: not a code POST wrote
        jnz %%fb
%endif
        and al, 0x70
        jz %%fb
%else
        mov al, 0xBB            ; priv_loc's lookup written out (no call, no push): the code in 3Bh bits 6-4, then the block's header
        out 0x70, al            ; (NMI stays masked: the caller turns it back on from NMI_FLG itself)
        jmp short $+2
        in al, 0x71
        and al, 0x70
        jz %%fb
%endif
        mov ah, al
        xor al, al
        add ax, 0x2FC0
        mov ds, ax
%ifndef BUG_M19_NOVALIDATE
        cmp word [0], PRIV_SIG_LO
        jne %%fb
        cmp word [2], PRIV_SIG_HI
        jne %%fb
        cmp word [4], ~PRIV_SIG_LO & 0xFFFF
        jne %%fb
        cmp word [6], ~PRIV_SIG_HI & 0xFFFF
        jne %%fb
%endif
        jmp short %%ok
%%fb:   mov ax, 0xF000 + ((priv_null - $$) >> 4)
        mov ds, ax
%%ok:
%endmacro
%macro PSEG_POST 0              ; POST only, before priv_create and any option ROM: AX = 40:13 * 64, the segment POST sized (flags changed, CX kept)
        push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x13]
        pop ds
        push cx
        mov cl, 6
        shl ax, cl
        pop cx
%endmacro
%else
%macro PV 1+                    ; one instruction on a private field: DS = the private block for that instruction only; flags are preserved
        push ds
        push word PRIV_SEG
        pop ds
        %1
        pop ds
%endmacro
%macro PDS 0
        push word PRIV_SEG
        pop ds
%endmacro
%macro PSEGA 0
        mov ax, PRIV_SEG
%endmacro
%macro PSEG 1
        mov %1, PRIV_SEG
%endmacro
%macro PSEGM 1
        mov word %1, PRIV_SEG
%endmacro
%macro PSEG_POST 0
        mov ax, PRIV_SEG
%endmacro
%macro PSEG_DS_NS 0
        mov ax, PRIV_SEG
        mov ds, ax
%endmacro
%endif

; M17 B1-11: the stall counter of a tick-only wait (post_setup_hook, mon_window, mgetc_t). CX counts passes in which the BDA tick (40:6C) did not move; LOOP takes it
; to zero after 65,536 (CX = 0 on entry) and the wait ends as a timeout: a stopped IRQ 0 can no longer hold it. Every pass of those loops is at least 40 clocks, so 65,536
; passes are at least 105 ms on a 25 MHz 286, twice the 54.9 ms between two ticks of a live IRQ 0 (the argument of fd_wait, floppy.inc). Emits no bytes by itself.
%macro B111_RELOAD 0
%ifdef BUG_M17_BOUNDED_TINY
        mov cx, 8               ; RED fixture: a bound far too small, the live waits are cut short
%else
        xor cx, cx
%endif
%endmacro

; ---- runtime state (b)/(c): 10h-FFh ----------------------------------------------------------------------------------------------------------------
ZIP_TOT   equ 0x10              ; dword (10-13): sectors of the Zip medium (0 = unknown)
G_CYL     equ 0x14              ; 14-1D: geometry of the ATA disk: cyl(w), heads(w), spt(w), total sectors lo(w), hi(w)
G_HDS     equ 0x16
G_SPT     equ 0x18
G_TOTLO   equ 0x1A
G_TOTHI   equ 0x1C
BOOT_EXT  equ 0x1E              ; INT 19h: CMOS 3Dh (CD-ROM / Zip boot positions)
BOOT_ORD  equ 0x1F              ; INT 19h: CMOS 39h (boot order)
FD_TYPEA  equ 0x20              ; 20/21 = floppy drive types A/B
FD_INIT   equ 0x22              ; FDC initialised
A20_FLG   equ 0x23              ; 1 when INT 15h 87h turned A20 on and the 09h return must turn it off
AT_SHIFT  equ 0x24              ; ATAPI sector size shift of the INT 13h call in progress (0 = 512 B Zip, 2 = 2048 B CD)
HD_PRES   equ 0x25              ; M12 (D43, D45): number of ATA hard disks EXPOSED as INT 13h fixed disks 80h.. (0, 1 or 2; was 0/1). 40:75 counts fixed disks, HD + Zip
NMI_FLG   equ 0x26              ; 1 once POST is over (NMI may be unmasked)
AT_CUR    equ 0x27              ; ATAPI device index (0 master, 1 slave) of the INT 13h call in progress
CON_RED   equ 0x28              ; serial: INT 10h console redirected to COM1
AT_T0     equ 0x29              ; type of ATAPI device 0: 0 none, 1 CD-ROM, 2 Zip-class
AT_T1     equ 0x2A              ; ... device 1
AT_CHG    equ 0x2B              ; bit n = device n reported UNIT ATTENTION since last consumed
ZIP_CYL   equ 0x2C              ; word: cylinders of the 64 head x 32 sector translation of the Zip
EM_ACT    equ 0x2E              ; El Torito state: 0 none, 1 floppy emulation active, 2 no-emulation boot
EM_MT     equ 0x2F              ; El Torito media type (0 none, 1 1.2M, 2 1.44M, 3 2.88M)
EM_DEV    equ 0x30              ; device index the image was booted from
EM_LBA    equ 0x31              ; dword (31-34): first CD sector of the image
EM_SEG    equ 0x35              ; word: load segment
EM_CNT    equ 0x37              ; word: number of 512-byte virtual sectors
ZIP_DRV   equ 0x39              ; INT 13h number of the Zip drive (80h + the number of exposed ATA disks: 80h, 81h or 82h), 0 = none
I10_ATT   equ 0x3A              ; INT 10h teletype: attribute for the character being written (FFh = keep)
OPT_RUN   equ 0x7F              ; M12 (D42; 7Fh at integration: 3Bh went to HD_UNIT; D59: 1 = scan phase 1 (video ROMs C000-C7FF), 2 = phase 2 (C800-DFFF)): nonzero while the option-ROM scan runs ROM inits (wd_int08 counts only then; afterwards it passes ticks on to int08), 0 otherwise
HD_UNIT   equ 0x3B              ; M12 (D45): two bytes (3B, 3C): the ATA unit (0 master, 1 slave) behind INT 13h fixed disk 80h + i
HD_CUR    equ 0x3D              ; M12: the ATA unit the task-file layer (ata.inc) addresses: set by hd_init while probing, by INT 13h (hd_sel) per call; 0 at rest
%ifdef M18_NO_FD13
HD_ST     equ 0x3E              ; M12 (D43): two bytes (3E master, 3F slave): what hd_init found. 0 nothing / ATAPI / no answer, 1 ATA disk, exposed as a fixed disk, 2 ATA disk NOT exposed (no ATA LBA), 3 the unit timed out in hd_init (BSY stuck; ends the probe and the ATAPI search)
%endif
T41       equ 0x40              ; 40-4F: INT 41h fixed-disk parameter table (16 bytes). INT 41h points at PRIV_SEG:0040; INT 46h at T46 when a second disk exists, else at a ROM table of zeros.
; M12 (D45): the second fixed disk and the per-call working copy of the geometry (same five-word layout as G_CYL..G_TOTHI)
G1_CYL    equ 0x80              ; 80-89: geometry of fixed disk 81h: cyl, heads, spt, total sectors lo, hi (words)
G1_HDS    equ 0x82
G1_SPT    equ 0x84
G1_TOTLO  equ 0x86
G1_TOTHI  equ 0x88
KBC_OUT   equ 0x8A              ; M13 (RD3, D67(3)): ATLAS_KBC_RMW boards (PB686): the 8042 output port as POST read it ONCE (kbc_rdout), bits 0/6/7 forced set, bit 1 (A20) clear; 0 = no copy yet. Carried across base_init / priv_create
KBC_ST    equ 0x8E              ; (moved from 8Bh at integration: 8B-8D belong to G5) M14 (G2, A25 and A27): ATLAS_KBC_RMW boards: what went wrong in kbc_rdout. Bit 0 = the AEh cleanup was never taken (the keyboard interface may be off),
                                ; bit 1 = a D0h answer was refused (bit 0 clear: not the output port). Set by kbc_rdout, cleared by POST before its call, carried like KBC_OUT
T46       equ 0x90              ; 90-9F: INT 46h fixed-disk parameter table (16 bytes), built only when a second fixed disk exists
GW_CYL    equ 0xA0              ; A0-A9: working copy of the geometry of the fixed disk the INT 13h call in progress addresses (hd_sel loads it)
GW_HDS    equ 0xA2
GW_SPT    equ 0xA4
GW_TOTLO  equ 0xA6
GW_TOTHI  equ 0xA8
FD_RTRY   equ 0xAA              ; M14 (A8): two bytes (AA drive A, AB drive B): transfer commands re-issued inside one floppy INT 13h call; cleared by AH=00h, saturates at FFh. Read by FDTEST /V and ATLTEST
FD_VER    equ 0xAC              ; M14 (A13): the FDC's answer to VERSION, asked once when a type 5 drive is fitted: 0 not asked, 1 enhanced (90h), 2 plain 765 class (anything else, or no answer)
HD_MOD0   equ 0xB0              ; B0-D7: IDENTIFY words 27-46 (model, byte-swapped pairs, 40 bytes) of the ATA master, kept for Setup and diagnostics (also when the disk is not exposed)
HD_MOD1   equ 0xD8              ; D8-FF: the same for the ATA slave
; bench-evidence records written inside POST (the BIOS reads them back only inside POST; ATLTEST T4 shows SYSF_REC afterwards):
SYSF_REC  equ 0x50              ; 1 = the 8042 kept its system flag across the probe's reset, 2 = NOT held, 0 = no probe record
A20_RES   equ 0x51              ; POST's A20 gate test (0 ok, 1 will not open, 2 will not close, 3 8042 timeout)
LED_SNT   equ 0x52              ; M9e (F6): the LED mask byte last sent to the keyboard (for a resend request and the final 40:97 bits)
LED_TMO   equ 0x53              ; M9e: ticks left before an unanswered LED update is given up (error bit 40:97.7)
LED_RTY   equ 0x54              ; M9e: resend requests (FEh) still tolerated for the byte in flight
OPT_WD    equ 0x55              ; M9e (F7): number of option ROMs the POST watchdog gave up on (0 = none); bench evidence for ATLTEST T13, never cleared after POST
OPT_SEG   equ 0x56              ; M9e: word (56-57): segment of the LAST option ROM the watchdog gave up on
OPT_BSEG  equ 0x8B              ; M14 (A22): word (8B-8C): segment of the LAST option ROM refused because its declared length would pass E0000 (read by POST after the scans)
OPT_BIG   equ 0x8D              ; M14 (A22): number of option ROMs refused for that reason (0 = none)
RTC_BND   equ 0xAE              ; M14 (A23): byte: bit 0 = the INT 15h 86h wait ended on its tick bound (IRQ8 never finished it); cleared at the start of every 86h wait, so it reports the LAST wait; bench evidence, the BIOS never reads it back
FD_MST    equ 0x58              ; M9g: two words (58-59 drive A, 5A-5B drive B): BDA tick count (40:6C) when that drive's floppy motor was last started; fd_spin measures the spin-up from it
KB_OP     equ 0x5C              ; F1: keyboard command in progress: 0 = LED update (EDh + mask), 1 = typematic (F3h + KB_TM)
KB_TM     equ 0x5D              ; F1: typematic data byte (bits 0-4 rate, 5-6 delay) for the exchange in progress or waiting
KB_PEND   equ 0x5E              ; F1: 1 = a typematic request is waiting for the LED update that is running
VID_BI    equ 0x5F              ; C1: 1 = the built-in video handler (int10c1.asm) owns INT 10h (set by vid_init only when no video option ROM took the display); 0 = a video ROM owns it, F000:F065 stays the pre-C1 handler

; B1 (RAM test engine, docs/B1-B4.md): the verdict of this boot's memory test. Written by memtest_post (cold POST only); a warm POST leaves MT_STAT = 3.
MT_MODE   equ 0x60              ; 0 = Quick, 1 = Thorough (Setup, CMOS 3Ah)
MT_STAT   equ 0x61              ; 0 = never ran (RED/old), 1 = passed, 2 = faults found, 3 = skipped (warm boot; M18 UX-08: also Esc during the test with no fault found before it), 4 = the A20 gate would not open for the extended test (M17 D150, M17_NO_A20CHK: never 4)
MT_KB     equ 0x62              ; word (62-63): KB tested, base + extended
MT_BADN   equ 0x64              ; number of faults found (saturates at 255)
MT_SAFE   equ 0x7E              ; B2: 1 = the last COLD boot filled and tested all memory without a fault: RAM parity may be armed. Carried over a warm POST (priv_create wipes the block, post.asm copies it across)
MT_FAIL   equ 0x66              ; 66-7D: the first four faults, 6 bytes each: physical address low word, high byte, kind (1 data/pattern, 2 address, 3 window alias, 4 test aborted, 5 A20 gate not open: M17 B1-01), differing-bit mask word

; ---- POST scratch (a): 100h-13Fh, zeroed before INT 19h ---------------------------------------------------------------------------------------------
PS_LO     equ 0x100
WARM_FLG  equ 0x100             ; POST started warm (04h) or cold (0)
SER_MIR   equ 0x101             ; serial: POST text mirrored to COM1
FPU_FLG   equ 0x102             ; 1 = an 80287 answered the probe (POST builds the equipment word and the IRQ13 mask from it; 40:10 bit 1 keeps the answer)
I13_FLG   equ 0x103             ; reserved, unused (was the INT 13h debug-build flag; that build was deleted 2026-10-25, D164)
MT_CUR    equ 0x104             ; B1 scratch: segment of the base-memory window being tested
MT_LEFT   equ 0x106             ; paragraphs of base memory still to test
MT_WRD    equ 0x108             ; words in the current window
MT_WIN    equ 0x10A             ; base windows done
MT_I      equ 0x10B             ; loop counter
MT_XT     equ 0x10C             ; extended 64 KB windows in total
MT_XL     equ 0x10D             ; ... still to test
MT_XB     equ 0x10E             ; next extended block number (10h = 1 MB)
CMOS_ST   equ 0x10F             ; M11: what cmos_post had to do (BP): bit0 standard checksum bad (defaults loaded and committed), bit1 RTC lost power, bit2 only the Atlas range 38h-3Dh reset (PB686); Setup shows a notice (bits 0-2). M17 S2 (D128): bit3 a release POST turned the ROM monitor Off (38h = A3h, a development build's save). Zeroed with the rest of the scratch before INT 19h
HD_BO     equ 0x110             ; WORD (110-111): M12 (D60 Q4, D62-1): POST's ONE channel-level time budget for the ATA probe: outer passes left (hd_bwait); set by hd_init, spent by every BSY wait of the probe
HD_BW     equ 0x112             ; WORD (112-113): ... and the PIT wraps left (the two independent bounds, shared by the whole probe)
HD_FLT    equ 0x114             ; M14 G1 (A1/A2): 1 = hd_chreset found the primary channel empty before any SRST (hd_init probes no unit, atapi_init skips the channel)
                                ; M18 FD-06: 2 = Setup's Primary IDE channel is None (the same two effects; hd_init makes no port access)
OPT_CUR   equ 0x116              ; M14 (A21): word (116-117): segment of the option ROM now running, captured by POST before the far call (the watchdog abort reads it, not 0:05F2) (moved to the POST scratch at integration: AA-AD collided with G3's FD_RTRY/FD_VER; the scan and its watchdog run only inside POST)
OPT_NXT   equ 0x118              ; M14 (A21): word (118-119): where the scan resumes after that ROM, a normal return or a watchdog abort alike: start + length rounded up to 2 KB
KBR_IF    equ 0x11A              ; M15 KBR: word (11A-11B): the 8042 interface test (ABh) of this POST: high byte 1 = answered, low byte = the answer; 0 = no answer. Taken in the stackless
                                 ; self-test block, parked at 0:058A, carried across base_init / priv_create; kbr_post reports it (unused with -DM15_NO_KBR)
KBC_STW   equ 0x11E              ; M18 IS-17 (D210): word (11E-11F): 01xxh = the 8042 self-test answered xxh, not 55h, and POST went on; 0 = 55h. From
                                 ; 0:058C (the self-test block, before any stack), carried across base_init / priv_create; kbr_post prints it
RTC_PEND  equ 0x127              ; M18 D242: 1 = the RTC check is armed (hw_chk, cold POST) and has not yet seen register 0Ah bit 7; rtc_poll (the Del window) and rtc_fin clear it. POST scratch
MT_ESC    equ 0x126              ; M18 UX-08: 1 = Esc was taken out of the key ring during the RAM test (mt_esc): the windows after it are not tested. Moved from 11Dh on 2026-10-27: that is the byte after MIR_DRP, which test_m15_mir's BUG_M15_MIR_SPILL RED must see untouched
MIR_DRP   equ 0x11C              ; M15 MIR: byte: 1 = the POST serial mirror switched itself off because COM1 stopped taking characters (post_mirror, a ser_tx timeout);
                                 ; 0 = it did not (also: no COM1, or mirror Off in Setup). Owner serial.asm. Lifetime: POST scratch (priv_create zeroes it, ser_init runs after,
                                 ; post_scratch_clear zeroes it after the monitor window, which shows it in `bda`). Unused with -DM15_NO_MIR
%ifndef M15_NO_OROMCLN
OPT_WDC   equ 0x120              ; M15 OROMCLN: word (120-121): the watchdog's tick count for the option-ROM init now running (POST zeroes it before each far call, wd_int08 counts)
OPT_SCS   equ 0x122              ; M15 OROMCLN: word (122-123): the scan cursor, the segment under test; at the end of phase 1 it is where phase 2 starts
OPT_END   equ 0x124              ; M15 OROMCLN: word (124-125): the end of the phase now running (C800h phase 1, E000h phase 2), read at every step
                                 ; The three lived at 0:05F0 / 05F2 / 05F4 (low memory an option ROM, or its INT 10h handler between the phases, may write). Owners post.asm
                                 ; (the scan loop) and ivt.asm (wd_int08); lifetime: POST scratch, the scan runs only inside POST. With -DM15_NO_OROMCLN: 0:05F0-05F5, as before.
%define SC_WD  OPT_WDC          ; the scan code names the three through SC_*: private-block offsets here, the old 0000h offsets with the group off
%define SC_CUR OPT_SCS
%define SC_END OPT_END
%else
%define SC_WD  0x5F0
%define SC_CUR 0x5F2
%define SC_END 0x5F4
%endif
%macro SC_SEGAX 0               ; AX = the segment of the scan state (the private block; 0000h with the group off)
%ifdef M15_NO_OROMCLN
        xor ax, ax
%else
        PSEGA
%endif
%endmacro
%macro SCV 1+                   ; one instruction on a scan-state word from code that runs with DS = 0 (with the group off, the instruction as it was)
%ifdef M15_NO_OROMCLN
        %1
%else
        PV %1
%endif
%endmacro
%ifdef BUG_D59_ONESCAN          ; RED fixture (D59, tests/test_m12_d59.py R1): the pre-D59 order came with the pre-D59 insistence on 40:13, so POST-1 is off in it
%ifndef M19_NO_POST1
%define M19_NO_POST1
%endif
%endif
%ifndef M19_NO_POST1
KB_POST   equ 0x128             ; POST-1 (issue 11): word (128-129): 40:13 as POST set it, before the first option ROM ran (post.asm: the F7h check after phase 1)
%endif
PS_ON     equ 0x12A             ; 0.94 (src/core/postscr.asm; also 12B-133 below): A5h = the POST report is on the screen
PS_ROW    equ 0x12B             ; its first row
PS_F      equ 0x12C             ; where POST's characters go: 0 the cursor, A1h the report up to the next line feed, A2h the boot menu's box
PS_SK     equ 0x12D             ; characters still to skip
PS_W      equ 0x12E             ; the most to show, negated
PS_DI     equ 0x130             ; word: the next cell, FFFFh = none (COM1 only)
PS_SUF    equ 0x132             ; word: a text to put behind the line when it ends, 0 = none
; POST-4 (issue 11): a card ROM that hooks its interrupt's vector and opens the line in the 8259 finds it open at INT 19h.
%ifndef M19_NO_POST4
%ifndef M15_NO_OROMCLN
%define POST4_ON
OPT_IRQ   equ 0x134             ; word (134-135): the lines to open again after POST_END_MASKS: low byte = master bits, high byte = slave bits
%endif
%endif
PS_HI     equ 0x13F

; ---- runtime state (b), M14 extension: 140h-1FFh (the 10h-FFh zone is full; same rules: zeroed by priv_create at every POST) ----------------------
%ifdef M18_NO_FD13
PH_HDS    equ 0x140             ; M14 A15: two bytes (140 master, 141 slave): the PHYSICAL heads a CHS-mode unit was set to with 91h (IDENTIFY word 3); 0 = the unit is addressed by LBA (moved from AAh at integration: AA-AC belong to G3)
PH_SPT    equ 0x142             ; M14 A15: two bytes (142, 143): the physical sectors per track of a CHS-mode unit (IDENTIFY word 6)
%endif
SPD_CUR   equ 0x144             ; M15 A1 (D77): boards with a CPU speed line (ATLAS_SPEED_CTL, the PB686): the CURRENT speed shadow. Bit 7 = valid (a speed was set this boot), bit 2 = the speed as the
                                ; 8042 output-port bit (set = fast, 12 MHz; clear = slow, 8 MHz). kbc_a20 takes bit 2 of its write from here, not from the POST copy KBC_OUT, so an A20 call re-asserts the speed
SPD_ST    equ 0x145             ; M15 A1: speed-control status. Bit 0 = the chord key (keypad minus) is held: its typematic repeats do not toggle again (cleared by the break code); bit 1 = the last
                                ; speed write could not complete in its bounded wait (the shadow was NOT changed); cleared by the next successful write
                                ; M17 S1 (D127): bit 1 also records a chord whose re-read of the port could not run or got no answer (no toggle); bit 2 = a chord's re-read found
                                ; the line's speed different from the saved one (something else moved it, as HIMEM does): sticky, cleared only by POST (post.asm zeroes SPD_ST)
; M15 RTCCLN: the record of the caller's RTC/PIC state an Atlas wait (INT 15h 83h/86h) took over. rtc_arm (src/core/at.asm) writes it when it arms a wait and no record
; is live; rtc_off restores the four bits from it and clears it; with no live record rtc_off changes nothing (so int70 and a cancel never touch a PIE Atlas did not set).
; Each byte holds its bit at the hardware position. Zeroed by priv_create at every POST; a shutdown resume does not touch it. Unused with -DM15_NO_RTCCLN
RTC_SVA   equ 0x146             ; M15 RTCCLN: Register A bits 3-0 (periodic rate) as found; bit 7 = 1 while the record is live (0 = no record)
RTC_SVB   equ 0x147             ; M15 RTCCLN: Register B bit 6 (PIE) as found (40h or 0)
RTC_SV8   equ 0x148             ; M15 RTCCLN: slave 8259 mask bit 0 (IRQ8) as found (01h or 0)
RTC_SV2   equ 0x149             ; M15 RTCCLN: master 8259 mask bit 2 (IRQ2, the cascade) as found (04h or 0)
%ifndef M18_NO_FD13
; M18 FD-13 (D177, D222; tools/m18_changes.json): the ATA unit numbers run 0-3 (bit 1 = channel: 0-1 the primary's master/slave, 2-3 the secondary's), so the three per-unit
; arrays above have four entries here; with -DM18_NO_FD13 they stay where they were (3Eh, 140h, 142h). HD_UNIT and HD_CUR hold a unit 0-3; HD_CUR is 0 at rest (INT 13h sets it back).
HD_ST     equ 0x150             ; M18 FD-13: 4 bytes (150-153): HD_ST (M12, D43; meanings as above) of units 0-3
PH_HDS    equ 0x154             ; M18 FD-13: 4 bytes (154-157): PH_HDS (M14 A15) of units 0-3
PH_SPT    equ 0x158             ; M18 FD-13: 4 bytes (158-15B): PH_SPT (M14 A15) of units 0-3
%endif
%ifndef M18_NO_FD11
BOOT_SEL  equ 0x14B             ; M18 FD-11 (D176, D223; tools/m18_changes.json): the boot menu's choice, 0 none, 1 A:, 2 B:, 3 C: (80h), 4 CD-ROM, 5 Zip. INT 19h takes it once
%endif
OSH_OPEN  equ 0x14A             ; M15 OSH: the INT 15h 90h waits now open, one bit per device, the bit = the device type (01h diskette, 02h keyboard). Set (with IF = 0) just
                                ; before the 90h call, cleared (with IF = 0) just before the matching 91h; owner svc.asm (osh_beg / osh_end). Zeroed by priv_create. Unused with -DM15_NO_OSH

%ifndef M19_NO_ABSWAP
FD_SWAP   equ 0x15C             ; M19 A:/B: swap (tools/m19_changes.json): 1 = INT 13h floppy drive N is the drive on select line N XOR 1, 0 = straight. Set by fd_init at every
                                ; POST from CMOS 3Bh bit 3 (fd_swapt); read by FDPHYS (src/storage/floppy.inc). 1 only with both drives set in CMOS 10h
%endif

; The old M9d offsets in the BDA are gone. Diagnostic counters (COUNT_SHUT) live in video RAM, never in the BDA.
TRC_CNT   equ 0x3FF0            ; diagnostic builds only: counters live in video RAM B800:3FF0 / 3FF2, never in the BDA
TRC_CNT2  equ 0x3FF2
