; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M6: INT 13h floppy (drives 00h/01h) on the 765-compatible FDC at 3F0h-3F7h, DMA channel 2, IRQ 6
; (INT 0Eh sets BDA 40:3E bit 7). Own code from the public AT conventions (BDA layout, 8272/82077 command set).
; Everything is behind ATLAS_FLOPPY. Hardware is touched only by reset/read/write/verify/change-line calls: type, params,
; status and set-media are pure BDA, so a CMOS "no drive" answer never reaches a port.
; Drive types come from CMOS 10h (A = high nibble, B = low): 1 360K, 2 1.2M, 3 720K, 4 1.44M, 5 2.88M; anything else = none.
; Media is detected on first use per drive by READ ID at each candidate rate (see fd_media / fd_cand) and again when the
; disk-change line (3F7 bit 7) is set. 86Box-only evidence until a real PB686 floppy is exercised.
%ifdef ATLAS_FLOPPY
; ---- 0.95 head settle (-DM19_NO_SETTLESKIP rebuilds the older behaviour: every transfer waits for head settle).
; 40:92 is the settle marker, in the BDA's diskette work area: 0 or 1 = the last transfer that completed without error was on that drive, and nothing
; since has put its head in doubt; any other value = nothing is known. A read or verify skips the settle wait only when the marker names its drive AND
; 40:94+drive already holds the cylinder asked for. A write or a format always waits: a program that drives the controller itself can move a head
; without the BIOS knowing, and a write must not start before that head has settled.
;   set      flop13, after a transfer command that ended without error
;   used up  fd_seek, on every call, whatever follows (a failed transfer, a media probe, a format, a disk change: nothing sets it again)
;   cleared  fd_motor when it starts a motor (first use, after a controller reset or a motor time-out, or after the other drive); fd_recal
;   RED knobs, one each (tests/test_floppy_settle.py): BUG_M19_SKIP_CYL, _DRIVE, _WRITE, _USED, _MOTOR, _RECAL, and BUG_M19_SEEK_CX
; ---- 0.95 two motors (-DM19_NO_TWOMOTOR rebuilds the older behaviour: selecting a drive stops the other drive's motor, and going back waits for spin-up).
; fd_motor keeps a running motor on; the INT 08h time-out, a controller reset and fd_init (at its next tick) stop both.
;   RED knobs (tests/test_floppy_motor.py): BUG_M19_MOTOR_SEEN, _BOTH, _WARM here, BUG_M19_MOTOR_TMO in the time-out (src/core/svc.asm);
;   BUG_M19_MOTOR_SEL here (tests/test_abswap.py A13)
%ifndef M19_NO_TWOMOTOR
%ifndef M18_NO_FL10
%define M19_TWOMOTOR
%endif
%endif
; ---- M9g switches. Everything below is ON by default; define the NO_G_* name on the nasm command line (ATLAS_NASM_DEFS="-DNO_G_SPIN") for an A/B build:
;   NO_G_SPIN    spin-up wait 1.0 s (write/format) / 0.625 s (read/verify/media probe), from the motor-start stamp, instead of 10 ticks inside fd_motor
;   NO_G_SETTLE  head settle 15 ms (caller's INT 1Eh table when sane) after a seek AND a recalibrate that moved the head, instead of one tick edge after a seek only
;   NO_G_GAP     1.44 MB format gap 54h (M9e) instead of the consensus 6Ch
;   NO_G_FMTCHK  FORMAT TRACK judged by ST0 only (M6), without ST1/ST2 and the READ ID afterwards
;   NO_G_FMTID   keep the ST0/ST1/ST2 check of FORMAT TRACK but skip the READ ID that proves a header was written
;   NO_G_SPEC    SPECIFY DFh 02h for every drive type (M6), instead of AFh 02h for 3.5" types
;   NO_G_US12    no ~12 us pause between an FDC write and the next status-register read
;   NO_G_UNMASK  IRQ 6 is unmasked once at POST only, not in every interrupt wait
;   NO_G_STSPLIT ST1 Missing Address Mark maps to AH=04 like No Data (M6), instead of AH=02
; ---- M14 group G3 (the floppy INT 13h contract, items A7 to A14). Everything below is ON by default; -DM14_NO_G3 rebuilds the M13 behaviour:
;   A7  one attempt per transfer call (the media is always established by then); no recalibrate or re-SPECIFY after a plain error. -DBUG_FD_RETRY keeps the old three-try loop (RED fixture)
;   A8  FD_RTRY: per-drive count of transfer commands re-issued inside one call, cleared by AH=00h, saturating (only the BUG_FD_RETRY fixture ever re-issues)
;   A9  AH=02h to 05h answer 06h (80h if the line is still set after the step) on a disk change and stop; INT 19h retries a failed floppy read
;   A10 AH=16h on a type 1 drive: 06h, no hardware touched
;   A11 AH=18h hands back the 11-byte table of the MEDIA (fd_mdpt), not of the drive type
;   A12 the boot-time seek (CMOS 3Dh bit 6) steps down from cylinder 10 (8 on type 1) and checks TRK0 with SENSE DRIVE STATUS (fs_trk0)
;   A13 VERSION once before the first PERPENDICULAR MODE; anything but 90h means no 12h and no 2.88 MB candidate (fd_vercheck)
;   A14 2.88 MB gaps 1Bh / 54h (Linux drivers/block/floppy.c, commit d5b6dc381db93ff2d1888f7d99c06e0bd85f4083, line 445, entry E2880)
%ifdef M14_NO_G3
%define FMT288R 0x38
%define FMT288F 0x53
%else
%define FMT288R 0x1B
%define FMT288F 0x54
%endif
; ---- M19 A:/B: swap (Setup "Swap floppy drives", CMOS 3Bh bit 3; -DM19_NO_ABSWAP leaves it out). BL and everything keyed by it (the types, 40:90/91, 40:94/95, the
; motor stamps, the letters on the screen) are the INT 13h drive number. FDPHYS turns that number into the drive's select line at the hardware edges only: the DOR and its
; shadow 40:3F (INT 08h writes the shadow back), the drive field of each FDC command, and the unit number the FDC answers with (fps_step, fps_st3).
; A program that drives the controller itself sees the drives as they are cabled.
%ifndef M19_NO_ABSWAP
%macro FDPHYS 1                 ; %1 = an 8-bit register with the drive in bits 1-0 and 0 or 1 there; its other bits are kept. Changes the flags
        PV xor %1, [FD_SWAP]
%endmacro
%define FD_SEL cl               ; fd_motor: CL = the select line
%else
%macro FDPHYS 1
%endmacro
%define FD_SEL bl
%endif
%macro DPT 4                    ; one 11-byte INT 1Eh style table: SPECIFY byte 1, sectors per track, read gap, format gap (the rest is common to every medium)
        db %1, 0x02, 0x25, 0x02, %2, %3, 0xFF, %4, 0xF6, 0x0F, 0x08
%endmacro
; M14 switch (group G4, floppy timing): -DM14_NO_G4 leaves out B1 (SPECIFY per drive type), B2 (rate written before every step) and B3 (4 ms after a motor start)
; ---- M15 group FDSTATE (docs/M15-GROUP-CONTRACTS-2026-10-13.md section 7). ON by default; -DM15_NO_FDSTATE rebuilds the L0 behaviour:
;   (1) N2-FDS  fd_reset fails unless each of the four SENSE INTERRUPTs after the reset is read in full and is not "invalid command" (ST0 bits 7-6 = 10b)
;   (2)         a failed fd_reset clears FD_INIT (every caller), so the next call resets the controller again
;   (3) N2-SEEK every failure exit of fd_seek marks the cylinder unknown (40:94/95 = FFh): the next call recalibrates
;   (4)         a command block stops at the first byte the controller does not take (fd_ob; DI = 0 primes a block)
;   (5) C2.1    fd_reset keeps the media state 40:90/91 (a mid-request reset and AH=00h); a disk change still clears it (fd_chgchk, AH=16h)
;   RED knobs, one item each: BUG_M15_FDS_SENSE (1), BUG_M15_FDS_INIT (2), BUG_M15_FDS_SEEK (3), BUG_M15_FDS_BLOCK (4), BUG_M15_FDS_WIPE (5)
; ---- M15 group FMT1 (docs/M15-GROUP-CONTRACTS-2026-10-13.md section 26; D97). ON by default; -DM15_NO_FMT1 rebuilds the c8c96c1 behaviour:
;   AH=05h takes N (byte 3), the format gap (byte 7) and the fill byte (byte 8) from the INT 1Eh table at 0:78 at the time of the call, unchecked;
;   sectors per track stay the caller's AL; the 64 KiB check of the AL x 4-byte ID list runs before any FDC command (with FDSTATE: fd_dmachk).
;   A table inside this ROM's segment (POST default, AH=18h answer) is not the caller's: the established medium's fd_mdpt row is used (= the c8c96c1 bytes).
;   RED knobs: BUG_M15_FMT1_GAP5 (byte 5 read as the format gap), BUG_M15_FMT1_PRE (no early 64 KiB check), BUG_M15_FMT1_ROMTBL (ROM tables used as found)
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_BLOCK
%define FD_OB fd_ob
%else
%define FD_OB fd_out
%endif
%else
%define FD_OB fd_out
%endif
%macro FD_BLK 0                 ; M15 FDSTATE (4): prime a command block for fd_ob (no bytes in a -DM15_NO_FDSTATE build)
%ifndef M15_NO_FDSTATE
        xor di, di
%endif
%endmacro
%ifdef M15_NO_FDSTATE
%define FD_WIPES                ; fd_reset clears 40:90/91, so a caller that must keep them saves and restores them around it
%elifdef BUG_M15_FDS_WIPE
%define FD_WIPES
%endif
%macro FD_BLSI 0                ; SI = the drive in BL (0 or 1), AH = 0
        mov al, bl
%ifdef M19_NO_SETTLESKIP
        xor ah, ah
%else
        cbw                     ; 0.95: one byte less (the flags are not used after it at any of its places)
%endif
        mov si, ax
%endmacro
%macro FD_SAVE90 0
%ifdef FD_WIPES
        push word [0x90]
%endif
%endmacro
%macro FD_REST90 0
%ifdef FD_WIPES
        pop word [0x90]
%endif
%endmacro
%ifdef NO_G_GAP
%define FMT144G 0x54
%else
%define FMT144G 0x6C            ; M9g: consensus (survey: 506 of 506 images carry a 1.44 MB entry, 6Ch in ~96-97 %); M9e had 54h
%endif
%ifdef NO_G_SPEC
%define SPEC35 0xDF
%else
%define SPEC35 0xAF             ; M9g: 3.5" entries (720 KB, 1.44 MB, 2.88 MB) carry AFh in every mature BIOS image of the survey
%endif
; FD_TYPEA, FD_INIT, FD_MST: private bytes, src/core/priv.inc
; standard BDA fields used: 3E recal/irq (bit 7 = IRQ6 seen), 3F motor, 40 motor timeout, 41 last status, 42-48 FDC result,
; 90/91 media state (bit 4 = established, bits 2-0 = fd_media index, bits 7-6 rate, bit 5 double step), 94/95 current cyl (FFh unknown)

; fd_media entries: rate (3F7: 0 500k, 1 300k, 2 250k), sectors/track, cylinders, gap length, double-step, pad
fd_media:                       ; last byte = FORMAT gap (GPL)
        db 0, 18, 80, 0x1B, 0, FMT144G    ; 0  1.44 MB (M9e had 54h because 18 x (574 + 108) + 146 = 12,422 of 12,500 bytes leaves under 1 % margin; M9g returns to 6Ch, see docs/M9g.md C)
        db 2, 9, 80, 0x2A, 0, 0x50     ; 1  720 KB
        db 0, 15, 80, 0x1B, 0, 0x54    ; 2  1.2 MB
        db 1, 9, 40, 0x23, 1, 0x50     ; 3  360 KB in a 1.2 MB drive (300k, double step)
        db 2, 9, 40, 0x2A, 0, 0x50     ; 4  360 KB
        db 3, 36, 80, FMT288R, 0, FMT288F    ; 5  2.88 MB (1 Mbps, perpendicular mode)
fd_cand: db 0xFF, 0xFF, 0xFF, 0xFF     ; candidates per drive type (4 bytes, FFh ends)
        db 4, 0xFF, 0xFF, 0xFF
        db 2, 3, 0xFF, 0xFF
        db 1, 0xFF, 0xFF, 0xFF
        db 0, 1, 0xFF, 0xFF
        db 5, 0, 1, 0xFF
fd_tcyl: db 0, 39, 79, 79, 79, 79      ; max cylinder by drive type
%ifndef M18_NO_FL07
fd_ibmst: db 7, 7, 5, 4, 3, 7          ; M18 FL-07 (D176; tools/m18_changes.json): IBM state (40:90 bits 2-0, established) of each fd_media index
fd_8f:  db 0, 4, 7, 5, 7, 7             ; M18 FL-07: 40:8F nibble by drive type: bit 2 type known, bit 1 more than one rate, bit 0 change line
%endif
fd_tspt: db 0, 9, 15, 9, 18, 36
fd_dpt:                                 ; INT 1Eh diskette parameter tables, 11 bytes per drive type (0 = 1.44 MB defaults)
        DPT SPEC35, 18, 0x1B, FMT144G
        DPT 0xDF, 9, 0x2A, 0x50       ; 1  360 KB
        DPT 0xDF, 15, 0x1B, 0x54      ; 2  1.2 MB
        DPT SPEC35, 9, 0x2A, 0x50     ; 3  720 KB
        DPT SPEC35, 18, 0x1B, FMT144G ; 4  1.44 MB
        DPT SPEC35, 36, FMT288R, FMT288F ; 5  2.88 MB
%ifndef M14_NO_G3
fd_mdpt:                                ; M14 (A11): the table of each MEDIUM, indexed like fd_media. AH=18h returns one of these. A native pairing is byte-identical to fd_dpt's row for the drive type
        DPT SPEC35, 18, 0x1B, FMT144G   ; 0  1.44 MB
        DPT SPEC35, 9, 0x2A, 0x50       ; 1  720 KB (also the 720 KB disk in a 1.44 MB drive)
        DPT 0xDF, 15, 0x1B, 0x54        ; 2  1.2 MB
        DPT 0xDF, 9, 0x2A, 0x50         ; 3  360 KB in a 1.2 MB drive: table gap 2Ah, format gap 50h (the internal read gap 23h in fd_media is not part of the table)
        DPT 0xDF, 9, 0x2A, 0x50         ; 4  360 KB
        DPT SPEC35, 36, FMT288R, FMT288F ; 5 2.88 MB
%endif

fd_init:                                ; POST: types from CMOS 10h, INT 1Eh, BDA state. Touches no FDC port.
%ifdef BBOOT_ON
        xor cx, cx
.o:                                     ; v0.95: from fd_once (svc.asm, INT 19h) with CL = 1: the two drives exchanged once more, for this start only
%endif
        mov al, 0x10
        call cmos_rd
%ifdef BUG_FDSWAP
        rol al, 4               ; RED (M6): A and B swapped
%endif
%ifndef M19_NO_ABSWAP
        mov dl, al              ; M19 A:/B: swap: each drive number takes the type of the drive it now stands for
        mov al, 0x3B
        call cmos_rd
        mov ah, al
        mov al, dl
        call fd_swapt
        mov dl, 0
        adc dl, dl
%ifdef BBOOT_ON
        xor dl, cl
        shl cl, 2
        rol al, cl
%endif
        PV mov [FD_SWAP], dl
%endif
        mov ah, al
        shr ah, 4
        and al, 0x0F
        mov bx, 0x40
        mov ds, bx
        cmp ah, 6
        jb .a
        xor ah, ah
.a:     cmp al, 6
        jb .b
        xor al, al
.b:     PV mov [FD_TYPEA], ah
        PV mov [FD_TYPEA + 1], al
%ifndef M18_NO_FL07
        mov bx, fd_8f           ; M18 FL-07: 40:8F, drive A in bits 0-2, drive B in bits 4-6
        cs xlatb
        shl al, 4
        xchg al, ah
        cs xlatb
        or al, ah
        mov [0x8F], al
%endif
        PV mov byte [FD_INIT], 0
        mov byte [0x3E], 0
        mov byte [0x3F], 0
%ifndef M19_TWOMOTOR
        mov byte [0x40], 0
%elifdef BUG_M19_MOTOR_WARM
        mov byte [0x40], 0      ; RED: a motor a warm start left running is never switched off
%else
        mov byte [0x40], 1      ; 0.95: a warm start can leave motors running and nothing here writes the DOR: the next tick switches them off
%endif
        mov byte [0x90], 0
        mov byte [0x91], 0
        mov word [0x94], 0xFFFF
        xor ax, ax
        mov es, ax
        PV mov al, [FD_TYPEA]      ; INT 1Eh = the table of drive A (B if A is absent)
        test al, al
        jnz .t
        PV mov al, [FD_TYPEA + 1]
.t:     mov ah, 11
        mul ah
        add ax, fd_dpt
%ifndef BUG_FD1E_LATE                   ; RED fixture (M12): the pre-M12 unconditional write (it overwrites a floppy ROM's INT 1Eh)
        cmp word [es:0x1E * 4], fd_dpt_def  ; M15 L0: the default is F000:EFC7. M12 (D42): only while INT 1Eh is still the default ivt_settle installed before the option-ROM scan
        jne .own
        cmp word [es:0x1E * 4 + 2], 0xF000
        jne .own
%endif
        mov word [es:0x1E * 4], ax
        mov word [es:0x1E * 4 + 2], 0xF000
.own:   ret

%ifndef M19_NO_ABSWAP
fd_swapt:                       ; M19: AL = CMOS 10h, AH = CMOS 3Bh -> CF set and AL's nibbles exchanged when the swap is on: 3Bh bit 3 set and BOTH nibbles a drive type (1-5).
        test ah, 0x08           ; CF clear, AL as it was: bit clear, or a drive missing or unknown (with one drive the swap would leave nothing to answer as A:).
        jz .n                   ; Also Setup's Drives page (ro_fda), so the screen and the driver cannot disagree. Clobbers AH
        mov ah, al
        and ah, 0x0F
        dec ah
        cmp ah, 5
        jae .n
        mov ah, al
        shr ah, 4
        dec ah
        cmp ah, 5
        jae .n
        rol al, 4
        stc
        ret
.n:     clc
        ret
%endif

int0e:  push ax
        push ds
        mov ax, 0x40
        mov ds, ax
        or byte [0x3E], 0x80
        mov al, 0x20
        out 0x20, al
%ifndef M15_NO_OSH
        mov al, OSH_FD          ; M15 OSH: after the EOI, close an open diskette wait (INT 15h 9101h, interrupts on; no 91h when no wait is open)
        call osh_end
%endif
        pop ds
        pop ax
        iret

; ---- low level. Helpers clobber AX, CX, DX, SI, DI unless noted; BL = drive, BH = head where stated. DS = 40h.
fd_out:                         ; AL -> FDC data register; CF = timeout
        mov ah, al
        xor cx, cx
        mov dx, 0x3F4
.w:     in al, dx
        and al, 0xC0
        cmp al, 0x80
        je .go
        loop .w
        stc
        ret
.go:    inc dx
        mov al, ah
        out dx, al
%ifndef NO_G_US12
        mov cx, 40              ; M9g: ~12 us before the next status-register read (the 765 datasheet asks for about 12 us after a command byte). LOOP is 8 clocks on a 286:
.us:    loop .us                ; 40 passes = 320 clocks = 12 us at 26 MHz, 53 us at 6 MHz (never shorter than 12 us on any 286)
%endif
        clc
        ret
%ifndef M15_NO_FDSTATE
fd_ob:                          ; M15 FDSTATE (4): one byte of a command block (FD_BLK primes DI = 0). After the first byte the FDC does not take, DI = FFFFh
        test di, di             ; and no later byte of the block reaches the port; CF stays set to the end of the block, so one jc after its last byte still answers
        jnz .x
        call fd_out
        sbb di, di
        ret
.x:     stc
        ret
%endif
fd_in:                          ; FDC data register -> AL; CF = timeout
        xor cx, cx
        mov dx, 0x3F4
.w:     in al, dx
        and al, 0xC0
        cmp al, 0xC0
        je .go
        loop .w
        stc
        ret
.go:    inc dx
        in al, dx
%ifndef BUG_FD_IN_NODELAY
        mov cx, 40              ; M13 (RD2): the same ~12 us after a data-register READ as after a write (fd_out) before the next status-register read:
.us:    loop .us                ; a uPD765A / 8272A-class core shows stale RQM/DIO right after either access (AL, the byte read, is kept)
%endif
        clc
        ret
fd_wait:                       ; CX ticks for IRQ 6 (40:3E bit 7); CF = timeout. Interrupts must be on.
%ifndef NO_G_UNMASK
        in al, 0x21             ; M9g: a DOS program or driver that touched the mask must not leave IRQ 6 masked under us
        and al, 0xBF
        out 0x21, al
%endif
%ifndef BUG_FD_NOCAP
        push dx                 ; M13 (tier B, M12 gate chunk 2 M2): a second, independent bound as ata.inc section 5 asks: at most (CX + 1) x 65536 passes
        push si                 ; (a pass is >= 30 clocks: 65536 passes >= 78 ms > one tick on any 286 up to 25 MHz), so a dead IRQ 0 cannot hang the call
        mov dx, cx
        inc dx
        xor si, si
%endif
%ifndef M15_NO_OSH
        call osh_fdw            ; M15 OSH: announce the wait (INT 15h 9001h) unless IRQ 6 already came; interrupts on after it
%endif
        mov ax, [0x6C]
        add cx, ax
.l:     test byte [0x3E], 0x80
        jnz .got
%ifndef BUG_FD_NOCAP
        inc si
        jnz .nc
        dec dx
        jz .to
.nc:
%endif
        mov ax, [0x6C]
        sub ax, cx
        js .l
.to:
%ifndef BUG_FD_NOCAP
        pop si
        pop dx
%endif
%ifndef M15_NO_OSH
%ifdef BUG_M15_OSH_REG
        PV and byte [OSH_OPEN], ~OSH_FD
        mov ax, 0x9101
        stc                     ; RED fixture (OSH R3): the time-out answer (CF) is set before an inline completion call and kept across it
        int 0x15
        ret
%elifndef BUG_M15_OSH_TONO
        mov al, OSH_FD          ; M15 OSH: the wait ends without IRQ 6: close it here (INT 15h 9101h), so no 90h is left open
        call osh_end
%endif
%endif
        stc
        ret
.got:   and byte [0x3E], 0x7F
%ifdef BUG_M15_OSH_TOX
        mov ax, 0x9101          ; RED fixture (OSH R4): the completion made here, unconditionally, after IRQ 6 already made it (an extra 91h, no open 90h)
        int 0x15
%endif
%ifndef BUG_FD_NOCAP
        pop si
        pop dx
%endif
        clc
        ret
fd_delay:                       ; CX ticks (M13: also bounded by (CX + 1) x 65536 passes, as fd_wait; DX and SI kept)
%ifndef BUG_FD_NOCAP
        push dx
        push si
        mov dx, cx
        inc dx
        xor si, si
%endif
        mov ax, [0x6C]
        add cx, ax
.l:
%ifndef BUG_FD_NOCAP
        inc si
        jnz .nc
        dec dx
        jz .x
.nc:
%endif
        mov ax, [0x6C]
        sub ax, cx
        js .l
.x:
%ifndef BUG_FD_NOCAP
        pop si
        pop dx
%endif
        ret
fd_sense:                       ; SENSE INTERRUPT -> 40:42 (ST0), 40:43 (PCN unless invalid); CF = timeout
        mov al, 8
        call fd_out
        jc .r
        call fd_in
        jc .r
        mov [0x42], al
        and al, 0xC0
        cmp al, 0x80
        je .ok
        call fd_in
        jc .r
        mov [0x43], al
.ok:    clc
.r:     ret
fd_reset:                       ; CF = failed
%ifndef M17_NO_FPS1
        xor di, di              ; M17 FPS-1 (D153 A4): DI = 0, the runtime rule of M15 FDSTATE (1) below (four statuses, each one valid)
fd_reset_di:                    ; DI <> 0 (the POST step test): up to four statuses, the first 80h (nothing pending) ends the drain as a success
%endif
        mov dx, 0x3F2
        xor al, al
        out dx, al
        mov byte [0x3F], 0
        mov cx, 0x100
.d:     loop .d
        mov byte [0x3E], 0
        mov al, 0x0C
        out dx, al              ; reset released: the FDC raises IRQ 6 and queues four interrupt statuses
        mov cx, 18
        call fd_wait
        jc .f
        mov cx, 4
.s:     push cx
        call fd_sense
        pop cx
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_SENSE
        jc .f                   ; M15 FDSTATE (1): a status that was not read in full, or one the FDC answers "invalid command" (no interrupt pending: the
        mov al, [0x42]          ; reset did not queue it), is not a reset
        and al, 0xC0
        cmp al, 0x80
%ifndef M17_NO_FPS1
        jne .sv
%ifdef M19_NO_FLOP3
        test di, di
        jnz .sd                 ; FPS-1 (D153 A4): POST stops at the first 80h; a 765 with one status, an 82077 whose fourth comes late
        jmp short .f
%else
        jmp short .sd           ; M19 F-FLOP-3: every caller (INT 13h's DI = 0 too) stops at the first 80h as POST does (FPS-1, D153 A4): a 765 with one
%endif                          ; status, an 82077 whose fourth comes late. M18.1 failed the INT 13h reset there (20h), so such a controller never booted
.sv:
%else
        je .f
%endif
%endif
%endif
        loop .s
%ifndef M17_NO_FPS1
.sd:
%endif
%ifdef NO_G_SPEC
        FD_BLK
        mov al, 3               ; SPECIFY from the INT 1Eh table: step rate/unload, load time + DMA mode
        call FD_OB
        mov al, [cs:fd_dpt]
        call FD_OB
        mov al, [cs:fd_dpt + 1]
        call FD_OB
%else
        call fd_specify         ; M9g: the table entry of the primary drive type (AFh 02h for 3.5", DFh 02h for 5.25")
%endif
        jc .f
        mov word [0x94], 0xFFFF
%ifndef M15_NO_FDSTATE
%ifdef BUG_M15_FDS_WIPE
        mov word [0x90], 0
%endif
%else
        mov byte [0x90], 0
        mov byte [0x91], 0
%endif
        PV mov byte [FD_INIT], 1
        clc
        ret
.f:
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_INIT
        PV mov byte [FD_INIT], 0 ; M15 FDSTATE (2): the controller is in no known state: the next call resets it again
%endif
%endif
        stc
        ret
%ifndef NO_G_SPEC
fd_specify:                     ; SPECIFY (03h) with bytes 0/1 of the INT 1Eh entry of drive A's type (drive B's when A is absent); CF = timeout
        PV mov al, [FD_TYPEA]
        test al, al
        jnz .t
        PV mov al, [FD_TYPEA + 1]
.t:     mov ah, 11
        mul ah
        add ax, fd_dpt
        mov si, ax
        FD_BLK
        mov al, 3
        call FD_OB
        mov al, [cs:si]
        call FD_OB
        mov al, [cs:si + 1]
        call FD_OB
        ret
%endif
%ifndef M18_NO_FL09
fd_cyl:                         ; M18 FL-09 (D176, tools/m18_changes.json): AL = physical cylinder, SI = fd_media entry -> CF set = usable. The entry's cylinder count,
        push ax                 ; except that 80-track media take cylinders 80-83 too (FDFORMAT's 1.72 MB and 820 KB disks; the Linux format table lists
        mov ah, [cs:si + 2]     ; 82- and 83-cylinder formats). The entry itself stays 80: AH=18h matches media on it
        cmp ah, 80
        jne .c
        mov ah, 84
.c:     cmp al, ah
        pop ax
        ret
%endif
fd_rate:                        ; AL = 3F7 rate value -> port, and BDA 40:8B (last rate in bits 7-6)
        mov dx, 0x3F7
        out dx, al
        ror al, 2
        and al, 0xC0
        mov [0x8B], al
        ret
%ifndef M14_NO_G4
fd_spec_bl:                     ; M14 B1: BL drive -> SPECIFY with bytes 0/1 of the entry of THAT drive's type (a 3.5" type AFh 02h, a 5.25" type DFh 02h; type 0 reads entry 0, AFh). CF = timeout
        mov al, bl
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        mov ah, 11
        mul ah
        add ax, fd_dpt
        mov si, ax
        mov al, 3
        call fd_out
        jc .r
        mov al, [cs:si]
        call fd_out
        jc .r
        mov al, [cs:si + 1]
        call fd_out
.r:     ret
fd_steprate:                    ; M14 B2: BL drive -> AL = the 3F7 value for a step: the established media's rate, else the first candidate rate of the drive's type
        mov al, bl
        xor ah, ah
        mov si, ax
        test byte [si + 0x90], 0x10
        jz .f
        call fd_mptr
        jmp short .g
.f:     PV mov al, [si + FD_TYPEA]
        xor ah, ah
        shl ax, 2
        add ax, fd_cand
        mov si, ax
        mov al, [cs:si]
        cmp al, 0xFF
        jne .m
        xor al, al
.m:     mov ah, 6
        mul ah
        add ax, fd_media
        mov si, ax
.g:     mov al, [cs:si]
        ret
fd_prestep:                     ; M14 B1 + B2: before any step command (07h/0Fh), unconditionally: the media rate, then SPECIFY for the drive (M18 FL-14). Keeps BX and DI.
        push di
%ifdef M18_NO_FL14
        call fd_spec_bl         ; a timeout here is not reported: the step command that follows meets the same dead controller and fails the usual way
        call fd_steprate
        call fd_rate
%else
        call fd_steprate        ; M18 FL-14 (D176, tools/m18_changes.json): the data rate before SPECIFY, as docs/FPS-1-SPEC.md requires; M18_NO_FL14 = the M17 order
        call fd_rate
        call fd_spec_bl         ; a timeout here is not reported: the step command that follows meets the same dead controller and fails the usual way
%endif
        pop di
        ret
%endif
fd_perp:                        ; BL drive, SI media entry: a 2.88 drive gets PERPENDICULAR MODE (on for 1 Mbps media, off otherwise)
        push si
        mov al, bl
        xor ah, ah
        mov si, ax
        PV cmp byte [si + FD_TYPEA], 5
        pop si
        jne .np
%ifndef M14_NO_G3
        PV cmp byte [FD_VER], 1 ; M14 (A13): PERPENDICULAR MODE only after the controller said VERSION 90h
        jne .np
%endif
        mov al, 0x12
        call fd_out
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_BLOCK
        jc .np                  ; M15 FDSTATE (4)
%endif
%endif
        mov al, 0x80
        cmp byte [cs:si], 3
        jne .pp
        or al, 3
.pp:    call fd_out
.np:    ret
%ifndef M14_NO_G3
fd_vercheck:                    ; M14 (A13): when a type 5 drive exists and the controller has not been asked yet, send VERSION (10h) once and keep the verdict in FD_VER:
        PV cmp byte [FD_VER], 0 ; 1 = answered 90h (enhanced, PERPENDICULAR MODE allowed), 2 = anything else or no answer (plain 765 class: no 12h, no 2.88 MB candidate).
        jne .r                  ; Called with no seek or recalibrate interrupt outstanding (right after a reset, or between finished commands). Keeps BX, returns CF clear.
        PV cmp byte [FD_TYPEA], 5
        je .ask
        PV cmp byte [FD_TYPEA + 1], 5
        jne .r
.ask:   push bx
        and byte [0x3E], 0x7F
        mov al, 0x10
        call fd_out
        jc .tmo
        call fd_in
        jc .tmo
        mov bl, 2
        cmp al, 0x90
        jne .st
        mov bl, 1
        jmp short .st
.tmo:   FD_SAVE90               ; the answer never came: the controller is left busy, so reset it, keep both drives' media bytes, and count it as "not enhanced"
        call fd_reset
        FD_REST90
        mov bl, 2
.st:    PV mov [FD_VER], bl
        cmp bl, 1
        je .dn
        xor si, si              ; a plain controller cannot be running 2.88 MB media: forget any drive that was set to it (AH=17h/18h)
.dl:    mov al, [si + 0x90]
        and al, 0x17
        cmp al, 0x15
        jne .nx
        mov byte [si + 0x90], 0
.nx:    inc si
        cmp si, 2
        jb .dl
.dn:    pop bx
.r:     clc
        ret
fd_candok:                      ; AL = fd_media index: CF set when that medium cannot be used now (2.88 MB on a controller that did not answer VERSION 90h). Keeps everything else.
        cmp al, 5
        jne .y
        PV cmp byte [FD_VER], 2
        jne .y
        stc
        ret
.y:     clc
        ret
fd_rtry:                        ; M14 (A8): BL drive: one more transfer command re-issued inside this call; saturates at FFh
        push ax
        push si
        mov al, bl
        xor ah, ah
        mov si, ax
        PV cmp byte [si + FD_RTRY], 0xFF
        je .x
        PV inc byte [si + FD_RTRY]
.x:     pop si
        pop ax
        ret
%endif
fd_mptr:                        ; BL -> SI = fd_media entry of the drive's established media
        mov al, bl
        xor ah, ah
        mov si, ax
        mov al, [si + 0x90]
        and al, 7
        mov ah, 6
        mul ah
        add ax, fd_media
        mov si, ax
        ret
%ifndef M18_NO_FL01
fd_utbl:                        ; M18 FL-01 (D176; tools/m18_changes.json): ES:SI = the INT 1Eh table (0:78) as it is now. ZF set: it lies in this ROM's
        xor si, si              ; segment (POST's default, fd_dpt, an AH=18h answer), so the established medium's fd_media bytes are used, as before FL-01
        mov es, si
        les si, [es:0x78]
        push ax
        push dx
        mov ax, es
        mov dx, cs
        cmp ax, dx
        pop dx
        pop ax
        ret
fd_nshift:                      ; M18 FL-01: CL = log2 of the sector size: 7 + the caller's size code (byte 3, taken mod 8), 9 for Atlas's own table
        push es
        push si
        mov cl, 9
        call fd_utbl
        je .r
        mov cl, [es:si + 3]
        and cl, 7
        add cl, 7
.r:     pop si
        pop es
        ret
fd_secb:                        ; M18 FL-01: AX sectors -> AX bytes, 128 << N each. Keeps CX. FD_DMACHK calls it in place of SHL AX,9: the same
        push cx                 ; 3 bytes, so the JMP SHORT of its FORMAT branch is unchanged
        call fd_nshift
        shl ax, cl
        pop cx
        ret
fd_spt:                        ; M18 FL-01: BL drive, run locals -> AL = the last sector a transfer may use on this track. Atlas's own table: the medium's
        push es                 ; sectors per track. A caller's: max(its EOT, the medium's), or, for a run that starts past that, the last sector the
        push si                 ; request reaches (21-sector media on a 1.44 MB disk type with DOS's EOT 9 in the table). Keeps SI
        call fd_mptr
        mov al, [cs:si + 1]
        call fd_utbl
        je .r
        cmp al, [es:si + 4]
        jae .s
        mov al, [es:si + 4]
.s:     cmp al, [bp - 8]
        jae .r
        mov al, [bp + 14]
        sub al, [bp - 4]
        dec al
        add al, [bp - 8]
        jnc .r
        mov al, 0xFF
.r:     pop si
        pop es
        ret
%endif
; 0.95 (-DM19_NO_TWOMOTOR rebuilds the older behaviour: selecting a drive stops the other drive's motor, and going back to it waits for spin-up again).
fd_motor:                       ; motor on + drive select + DMA/IRQ enable; waits for spin-up if it was off. 40:40 = FFh until the caller ends.
        push bx
        mov cl, bl
        FDPHYS cl
        mov ah, 1
        shl ah, cl
        mov byte [0x40], 0xFF
        mov al, [0x3F]
%ifdef M19_TWOMOTOR
        mov bh, al
%ifndef BUG_M19_MOTOR_SEEN
        and bh, ah              ; BH <> 0: THIS drive's motor is already running
%else
        and bh, 3               ; RED: any running motor counts as this one (no spin-up wait for the second drive)
%endif
%ifndef BUG_M19_MOTOR_BOTH
        or al, ah               ; 0.95: this drive's motor, and the other one stays on if it runs (the INT 08h time-out stops both)
%else
        or al, 3                ; RED: both motors start
%endif
        and al, 3
        mov ah, FD_SEL
        shl ah, 4
        or al, ah
        mov [0x3F], al          ; 40:3F = the motor bits, and in bits 4-5 the selected drive
        ror al, 4               ; the same as the DOR has them: motors in bits 4-5, the select in bits 0-1
        or al, 0x0C
%ifdef BUG_M19_MOTOR_SEL
        cmp al, 0x3C            ; RED (tests/test_abswap.py A13): with both motors on, the DOR selects the other drive
        jb .sel
        xor al, 1
.sel:
%endif
        mov dx, 0x3F2
        out dx, al
%else
        and al, ah
        mov bh, al              ; BH <> 0: already running
%ifndef M18_NO_FL10
        mov al, FD_SEL          ; M18 FL-10: 40:3F = this drive's motor bit and, in bits 4-5, the selected drive (the INT 08h motor-off keeps it)
        shl al, 4
        or al, ah
        mov [0x3F], al
%else
        mov [0x3F], ah
%endif
        mov al, 0x10
        shl al, cl
        or al, 0x0C
        or al, FD_SEL
        mov dx, 0x3F2
        out dx, al
%endif                          ; M19_TWOMOTOR
        test bh, bh
        jnz .on
%ifndef M19_NO_SETTLESKIP
%ifndef BUG_M19_SKIP_MOTOR
        mov [0x92], al          ; 0.95: a motor starts: forget the settle marker (AL = the DOR byte just written, 1Ch or 2Dh: never a drive number)
%endif
%endif
%ifdef NO_G_SPIN
        mov cx, 10
        call fd_delay
%else
        FD_BLSI                 ; M9g: remember WHEN this drive's motor started (BDA tick count, one word per drive); fd_spin waits just before the data command
        shl si, 1
        mov ax, [0x6C]
        PV mov [si + FD_MST], ax
%ifndef M14_NO_G4
        mov cx, 2               ; M14 B3: at least 4 ms between this motor start and the first step. Atlas steps BEFORE fd_spin's wait, so a pause is needed here;
        call fd_delay           ; two tick edges = one whole tick (54.9 ms) at least, the cheapest wait that is surely over 4 ms (the first edge can come at once)
%endif
%endif
.on:
%ifdef BUG_G4_PAUSE_ALWAYS
        mov cx, 2               ; RED fixture (M14 B3): the pause also when the motor was already running
        call fd_delay
%endif
        pop bx
        ret

; ---- M9g: INT 1Eh table fields of the CALLER's table (vector at 0:78), used only when sane; else the consensus defaults.
fd_tbl:                         ; -> AL = head settle in ms (table byte 9; 0 means 20), AH = motor start in 1/8 s (table byte 10). Sane = settle <= 100 and 1 <= start <= 40, else AL = 15, AH = 8
        push es
        push si
        xor ax, ax
        mov es, ax
        les si, [es:0x78]
        mov al, [es:si + 9]
        mov ah, [es:si + 10]
        cmp al, 100
        ja .d
        cmp ah, 1
        jb .d
        cmp ah, 40
        ja .d
        test al, al
        jnz .x
        mov al, 20
        jmp short .x
.d:     mov ax, 0x080F
.x:     pop si
        pop es
        ret
%ifndef NO_G_SETTLE
fd_settle:                      ; wait at least the table's head-settle time: ticks = ceil(ms / 54.925) + 1 (the +1: the first tick edge can come at once). Keeps BX, SI, DI.
        call fd_tbl
        xor ah, ah
        mov cx, 5
        mul cx                  ; ms * 5 / 256 >= ms / 54.925
        add ax, 255
        mov al, ah
        xor ah, ah
        inc ax
        mov cx, ax
        jmp fd_delay
%endif
fd_spin:                        ; BL drive, AL = minimum motor run time in 1/8 s (5 read/verify/probe = 0.625 s, 8 write/format = 1.0 s). Waits until
%ifndef NO_G_SPIN
        mov dl, al              ; the motor must have run this long: write class = max(table, 8); read class = 5, raised only by a table value ABOVE 8 (the standard
        call fd_tbl             ; table says 8 = 1.0 s and a read is specified at 0.625 s). ticks = ceil(units x 125 ms / 54.925) + 1, counted from the fd_motor stamp
        cmp ah, dl
        jbe .u
        cmp dl, 8
        jae .t
        cmp ah, 8
        jbe .u
.t:     mov dl, ah
.u:     mov al, dl
        xor ah, ah
        mov cx, 73
        mul cx
        add ax, 31
        mov cl, 5
        shr ax, cl              ; units x 73 / 32 >= units x 125 / 54.925
        inc ax
        mov di, ax
        mov al, bl
        xor ah, ah
        mov si, ax
        shl si, 1
        PV mov dx, [si + FD_MST]
.l:     mov ax, [0x6C]
        sub ax, dx
        cmp ax, di
        jae .d
%ifndef M17_NO_BOUNDED
        push word [0x6C]        ; M17 B1-11: the tick before this one-tick delay
%endif
        mov cx, 1
        call fd_delay
%ifndef M17_NO_BOUNDED
        pop ax
        cmp ax, [0x6C]
%ifdef BUG_M17_BOUNDED_TINY
        jmp short .d            ; RED fixture: gives up after the first delay whatever the tick did
%else
        je .d                   ; fd_delay returned at its pass cap (2 x 65,536 passes, over 78 ms) with the tick unmoved: IRQ 0 is dead, stop waiting; the command that follows meets its own bounds
%endif
%endif
        jmp .l
.d:
%endif
        ret
fd_recal:                       ; BL; CF = failed (two tries: the FDC gives up after 79 steps)
        push bx
%ifndef M17_NO_FPS1
        mov bh, 4               ; M17 FPS-1 (spec 5.4, D153 A7): four tries at runtime, 4 x 77 = 308 pulses reach an emulator left at cylinder 255
%else
        mov bh, 2
%endif
%ifndef M19_NO_SETTLESKIP
%ifndef BUG_M19_SKIP_RECAL
        mov [0x92], bh          ; 0.95: a recalibrate forgets the settle marker (BH = 4 or 2: never a drive number)
%endif
%endif
.t:
%ifndef M14_NO_G4
        call fd_prestep         ; M14 B1/B2: SPECIFY, rate, then the step
%endif
        and byte [0x3E], 0x7F
        mov al, 7
        call fd_out
        jc .f
        mov al, bl
        FDPHYS al
        call fd_out
        mov cx, 18
        call fd_wait
        jc .f
        call fd_sense
        jc .f
        mov al, [0x42]
        and al, 0xF0
        cmp al, 0x20
        je .ok
        dec bh
        jnz .t
.f:     pop bx
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_RECAL
        FD_BLSI                 ; M15 FDSTATE (3) F-FDS-1: a failed recalibrate leaves the head where no one knows (fd_clrchg after its seek to 1 left the cache at 1)
        mov byte [si + 0x94], 0xFF
%endif
%endif
        stc
        ret
.ok:    pop bx
        FD_BLSI
%ifndef NO_G_SETTLE
        cmp byte [si + 0x94], 0 ; M9g: the head moved unless it was known to be on track 0 already: settle before the next command
        je .st
        call fd_settle
%ifdef M19_NO_SETTLESKIP
        mov al, bl              ; (not needed: fd_settle keeps SI)
        xor ah, ah
        mov si, ax
%endif
.st:
%endif
        mov byte [si + 0x94], 0
        clc
        ret
fd_seek:                        ; BL drive, BH head, CH physical cylinder; CF = failed. Changes BH
%ifdef M19_NO_SETTLESKIP
        mov al, ch
        xor ah, ah
        mov di, ax
        mov al, bl
        xor ah, ah
        mov si, ax
%else
        FD_BLSI
%endif
        cmp byte [si + 0x94], 0xFF
        jne .k
%ifdef M19_NO_SETTLESKIP
        call fd_recal           ; (leaves SI = the drive)
%else
%ifndef BUG_M19_SEEK_CX
        push cx                 ; 0.95: CH still holds the cylinder, and fd_recal uses CX
%endif
        call fd_recal           ; (leaves SI = the drive)
%ifndef BUG_M19_SEEK_CX
        pop cx                  ; (the flags stay)
%endif
%endif
        jc .r
.k:
%ifdef M19_NO_SETTLESKIP
        mov al, bl
        xor ah, ah
        mov si, ax
        mov ax, di
%else
        mov al, ch
        mov ah, 0x80
%ifdef BUG_M19_SKIP_USED
        mov ah, [0x92]          ; RED: the marker is read and left, so a failed transfer keeps it
%else
        xchg ah, [0x92]         ; 0.95: use the settle marker up: only a transfer that completes without error sets it again
%endif
%ifndef BUG_M19_SKIP_DRIVE
        xor ah, bl
%else
        and ah, 0xFE            ; RED: either drive's transfer counts
%endif
        mov di, ax              ; DI = the cylinder; high byte 0 when the marker names this drive
%endif
%ifdef M18_NO_FL15
        cmp [si + 0x94], al
        je .ok
%endif                          ; M18 FL-15 (D176, tools/m18_changes.json): always SEEK. 40:94 is the BIOS's belief, not proof: a program that moved the head through
                                ; the FDC directly would otherwise get one read of the wrong track. A SEEK to the cylinder the FDC already holds sends no step pulse
%ifndef M14_NO_G4
        call fd_prestep         ; M14 B1/B2 (M18 FL-14): the rate, SPECIFY, then the step
%endif
        and byte [0x3E], 0x7F
        mov al, 0x0F
        call fd_out
        jc .r
        mov al, bh
        shl al, 2
        or al, bl
        FDPHYS al
        call fd_out
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_BLOCK
        jc .r                   ; M15 FDSTATE (4): DI holds the cylinder here, so this block tests each byte instead of using fd_ob
%endif
%endif
        mov ax, di
        call fd_out
        jc .r
        mov cx, 18
        call fd_wait
        jc .r
        call fd_sense
        jc .r
        mov al, [0x42]
        and al, 0xF8
        cmp al, 0x20
        jne .bad
        mov ax, di
        cmp [0x43], al
        jne .bad
%ifdef M19_NO_SETTLESKIP
        mov ah, al
        mov al, bl
        mov dl, ah
        xor ah, ah
        mov si, ax
        mov [si + 0x94], dl
%else
        mov bh, 0               ; BX = the drive
        xchg al, [bx + 0x94]    ; store the cylinder, AL = the one before
%ifndef BUG_M19_SKIP_CYL
        sub al, [bx + 0x94]     ; 0: the head did not move
%else
        xor al, al              ; RED: the cylinder is not compared
%endif
%endif
%ifdef NO_G_SETTLE
        mov cx, 1               ; head settle (M6: one tick edge, 0 to 55 ms)
        call fd_delay
%else
%ifndef M19_NO_SETTLESKIP
        or al, ah               ; 0: and the last transfer that completed was on this drive
        jnz .st
%ifndef BUG_M19_SKIP_WRITE
        test byte [bp - 1], 1   ; 0.95: the command of this request: 45h write and 4Dh format always wait, 46h read and verify may skip
        jz .ok
%else
        jmp short .ok           ; RED: a write skips too
%endif
.st:
%endif
        call fd_settle          ; M9g: at least the table's settle time (15 ms)
%endif
.ok:    clc
        ret
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_SEEK
.r:                             ; M15 FDSTATE (3) N2-SEEK: every failure exit (recalibrate failed, a byte refused, no interrupt, no SENSE) leaves the head where no one knows
%endif
%endif
.bad:
%ifdef M19_NO_SETTLESKIP
        mov al, bl
        xor ah, ah
        mov si, ax
        mov byte [si + 0x94], 0xFF
%else
        mov bh, 0
        mov byte [bx + 0x94], 0xFF
%endif
%ifdef M15_NO_FDSTATE
.r:
%elifdef BUG_M15_FDS_SEEK
.r:
%endif
        stc
        ret
fd_clrchg:                      ; BL: step the head so the disk-change line drops (seek to 1, back to 0)
        mov ch, 1
        xor bh, bh
        call fd_seek
        call fd_recal
        ret
%macro FD_DMACHK 0              ; DX:SI = the linear address of [bp-12]:[bp-10], DI = bytes - 1 of [bp-5] sectors (4 per sector for FORMAT); CF = the run crosses a 64 KB page
        mov ax, [bp - 12]
        mov dx, ax
        shr dx, 12
        shl ax, 4
        add ax, [bp - 10]
        adc dx, 0
        mov si, ax
        mov al, [bp - 5]
        xor ah, ah
        cmp byte [bp - 1], 0x4D         ; FORMAT: 4 bytes per sector
        jne .big
        shl ax, 2
        jmp short .gl
%ifndef M18_NO_FL01
.big:   call fd_secb            ; M18 FL-01: 128 << N bytes per sector
%else
.big:   shl ax, 9
%endif
.gl:    dec ax
        mov di, ax
        mov ax, si
        add ax, di
%endmacro
fd_dma:                         ; channel 2 from [bp-12]:[bp-10], [bp-5] sectors, mode [bp-2]; CF = crosses a 64 KB page (AH=09h)
%ifndef M15_NO_FDSTATE
        call fd_dmachk          ; M15 SH3-FD-1: the very check the preflight ran on this chunk
        jc .r
%else
        FD_DMACHK
        jc .b
%endif
%ifndef M19_NO_FLOP4
        pushf                   ; rc1 FLOP-4: the 8237's byte flip-flop is shared by all its channels; an ISR that clears it (every DMA driver's first step)
        cli                     ; between the two address bytes (or the two count bytes) sends the high byte into the low one: the sector lands at the
%endif                          ; wrong address with AH=00h. Programmed with interrupts off, the caller's IF restored after.
        mov al, 6
        out 0x0A, al
        out 0x0C, al
        mov al, [bp - 2]
        out 0x0B, al
        mov ax, si
        out 0x04, al
        mov al, ah
        out 0x04, al
        mov al, dl
        out 0x81, al
        mov ax, di
        out 0x05, al
        mov al, ah
        out 0x05, al
        mov al, 2
        out 0x0A, al
%ifndef M19_NO_FLOP4
        POPF_I
%endif
        clc
.r:     ret
%ifndef M15_NO_FDSTATE
fd_dmachk:                      ; M15 SH3-FD-1: fd_dma's page check alone, no port (the preflight runs it on every chunk); CF + AH=09h = crosses; DX, SI, DI as FD_DMACHK
        FD_DMACHK
        jc .b
%ifndef M19_NO_HMA
        cmp dx, 0x10            ; rc1 R-1: the run is inside one 64 KB page (just checked): page 10h or above is the HMA. The 8237 would reach real memory
        jb .hok                 ; there whatever the CPU's address bit 20 does, so with the gate shut (FFFF:xxxx would wrap to low memory on the CPU side)
        push dx                 ; the buffer is not honoured: AH=09h, nothing programmed. a20_test wants IF = 0.
        pushf
        cli
        call a20_test
        POPF_I
        pop dx
        test al, al
        jnz .hok
        mov ah, 9
        stc
        ret
.hok:   clc
%endif
        ret
%endif
.b:     mov ah, 9
        stc
        ret
fd_results:                     ; read the 7 result bytes into 40:42..48; CF = timeout
        mov bh, 7
        mov di, 0x42
.r:     call fd_in
        jc .e
        mov [di], al
        inc di
        dec bh
        jnz .r
.e:     ret
fd_status:                      ; map ST0/ST1/ST2 of the last transfer to a BIOS status: AH, CF set on error (success = ST0 bits 7-6 clear)
        mov al, [0x42]
        and al, 0xC0
        jz .good
.map:   mov al, [0x43]          ; ST1: Not Writable 03, No Data 04, Missing Address Mark 02 (M9g: was 04 too), Overrun 08, CRC 10
        mov ah, 3
        test al, 0x02
        jnz .e
%ifdef NO_G_STSPLIT
        mov ah, 4
        test al, 0x05
        jnz .e
%else
        mov ah, 4
        test al, 0x04
        jnz .e
        mov ah, 2
        test al, 0x01
        jnz .e
%endif
        mov ah, 8
        test al, 0x10
        jnz .e
        mov ah, 0x10
        test al, 0x20
        jnz .e
%ifndef NO_G_STSPLIT
        mov al, [0x44]          ; ST2: Missing Address Mark in Data Field 02, CRC in data 10, Wrong/Bad Cylinder 04
        mov ah, 2
        test al, 0x01
        jnz .e
        mov ah, 0x10
        test al, 0x20
        jnz .e
        mov ah, 4
        test al, 0x12
        jnz .e
%endif
        mov ah, 0x20
.e:     stc
        ret
.good:  xor ah, ah
        clc
        ret
fd_status_fmt:                  ; FORMAT TRACK / READ ID: M9g, success needs ST0 bits 7-6 clear AND ST1 = ST2 = 0 (a result that is "normal" by ST0 alone but carries an ST1/ST2 flag is an error)
%ifdef NO_G_FMTCHK
        jmp fd_status
%else
        mov al, [0x42]
        and al, 0xC0
        jnz fd_status.map
        mov al, [0x43]
        or al, [0x44]
        jnz fd_status.map
        jmp fd_status.good
%endif
fd_attempt:                     ; one try of the run described by the locals; AH/CF
        call fd_motor
%ifndef M14_NO_G4
%ifdef M18_NO_FL14
        call fd_spec_bl         ; M14 B1: the FDC holds one SPECIFY for both drives: this drive's, at every operation, so a drive switch re-sends it
%endif
%endif
        call fd_mptr
        mov al, [cs:si]
        call fd_rate
%ifndef M14_NO_G4
%ifndef M18_NO_FL14
        push si                 ; M18 FL-14 (D176): M14 B1's SPECIFY after the rate write (the data rate before SPECIFY); fd_spec_bl uses SI, fd_perp needs it
        call fd_spec_bl
        pop si
%endif
%endif
        call fd_perp
        mov al, [bp - 7]
%ifdef BUG_NODS
        jmp short .ns                   ; RED (M6b): no double-stepping
%endif
        cmp byte [cs:si + 4], 0
        je .ns
        shl al, 1
.ns:    mov ch, al
        mov bh, [bp - 6]
        call fd_seek
        jc .seek
%ifndef NO_G_SPIN
        mov al, 5               ; M9g: read/verify want the motor 0.625 s old, write 1.0 s (INT 1Eh motor start if longer)
        cmp byte [bp - 1], 0x45
        jne .sp
        mov al, 8
.sp:    call fd_spin
%endif
        call fd_dma
        jc .e
        call fd_mptr
        and byte [0x3E], 0x7F
        FD_BLK
        mov al, [bp - 1]
        call FD_OB
        mov al, [bp - 6]
        shl al, 2
        or al, bl
        FDPHYS al
        call FD_OB
        mov al, [bp - 7]
        call FD_OB
        mov al, [bp - 6]
        call FD_OB
        mov al, [bp - 8]
        call FD_OB
%ifndef M18_NO_FL01
        push es
        call fd_utbl            ; M18 FL-01: a caller's table gives N, GPL and DTL as it is at this call, and EOT = max(its EOT, the last sector of this run)
        je .own                 ; (DOS leaves EOT 9 after its I/O; a direct read of sector 18 or 21 still needs EOT to reach it)
        mov al, [es:si + 3]
        call FD_OB
        mov al, [bp - 8]
        add al, [bp - 5]
        dec al
        cmp al, [es:si + 4]
        jae .eot
        mov al, [es:si + 4]
.eot:   call FD_OB
        mov al, [es:si + 5]
        call FD_OB
        mov al, [es:si + 6]
        jmp short .dtl
.own:   mov al, 2               ; Atlas's own table: the medium's bytes, as before FL-01
        call FD_OB
        call fd_mptr
        mov al, [cs:si + 1]
        call FD_OB
        mov al, [cs:si + 3]
        call FD_OB
        mov al, 0xFF
.dtl:   call FD_OB
        pop es                  ; (keeps CF)
%else
        mov al, 2
        call FD_OB
        call fd_mptr
        mov al, [cs:si + 1]
        call FD_OB
        mov al, [cs:si + 3]
        call FD_OB
        mov al, 0xFF
        call FD_OB
%endif
        jc .to
        mov cx, 37
        call fd_wait
        jc .to
        call fd_results
        jc .to
        jmp fd_status
.seek:  mov ah, 0x40
        stc
        ret
.to:
%ifndef BUG_NO_TO_RESET
        call fd_reset           ; M9e (F8): a command that never finished leaves the FDC busy: reset it so the retry and every later call find a live controller
%endif
        mov ah, 0x80
.e:     stc
        ret
fd_fmt:                         ; FORMAT TRACK, one try: BL drive, locals as in fd_attempt; AH/CF
        call fd_motor
%ifndef M14_NO_G3
%ifdef M19_NO_FLOP1
        call fd_chgchk          ; M14 (A9): a format also reports a disk change (06h, or 80h while the line stays set) and stops before any command
%else
        call fd_chgfmt          ; M19 F-FLOP-1: as fd_chgchk, but the media type AH=17h/18h set for this format survives the report
%endif
        jc .e
%endif
%ifndef M14_NO_G4
%ifdef M18_NO_FL14
        call fd_spec_bl         ; M14 B1: as in fd_attempt
%endif
%endif
        call fd_mptr
        mov al, [cs:si]
        call fd_rate
%ifndef M14_NO_G4
%ifndef M18_NO_FL14
        push si                 ; M18 FL-14: as in fd_attempt
        call fd_spec_bl
        pop si
%endif
%endif
        call fd_perp
        mov al, [bp - 7]
        cmp byte [cs:si + 4], 0
        je .ns
        shl al, 1
.ns:    mov ch, al
        mov bh, [bp - 6]
        call fd_seek
        jc .seek
%ifndef NO_G_SPIN
        mov al, 8               ; M9g: a format is a write: 1.0 s
        call fd_spin
%endif
        call fd_dma
        jc .e
%ifndef M15_NO_FMT1
        push es                 ; M15 FMT1: N, format gap and fill come from the caller's INT 1Eh table (0:78) as it is at THIS call (IBM, Phoenix, AMI, Award all do)
        xor ax, ax
        mov es, ax
        les si, [es:0x78]       ; ES:SI = the active table. Its values are passed through unchecked (as the four do): no clamp of N, no substitute for a gap of 0
%ifndef M14_NO_G3
%ifndef BUG_M15_FMT1_ROMTBL     ; RED fixture: a table in this ROM is used as found (the POST default is the DRIVE's table: 6Ch for a 720 KB disk in a 1.44 MB drive)
        mov ax, es              ; a table in this ROM (the POST default, or the one AH=18h handed back) was not built by the caller: use the established
        mov dx, cs              ; MEDIUM's own table (fd_mdpt), whose N, format gap and fill are fd_media's, so such a caller formats exactly as before FMT1
        cmp ax, dx
        jne .tb
        mov al, bl
        cbw
        mov si, ax
        mov al, [si + 0x90]
        and al, 7
        mov ah, 11
        mul ah
        add ax, fd_mdpt
        xchg si, ax
.tb:
%endif
%endif
%else
        call fd_mptr
%endif
        and byte [0x3E], 0x7F
        FD_BLK
        mov al, 0x4D
        call FD_OB
        mov al, [bp - 6]
        shl al, 2
        or al, bl
        FDPHYS al
        call FD_OB
%ifndef M15_NO_FMT1
        mov al, [es:si + 3]     ; table byte 3: N (the DMA count stays AL x 4: FORMAT TRACK takes 4 ID bytes per sector whatever N is)
%else
        mov al, 2
%endif
        call FD_OB
        mov al, [bp - 5]
        call FD_OB
%ifndef M15_NO_FMT1
%ifdef BUG_M15_FMT1_GAP5
        mov al, [es:si + 5]     ; RED fixture: the read/write gap (byte 5) taken for the format gap
%else
        mov al, [es:si + 7]     ; table byte 7: the format gap
%endif
        call FD_OB
        mov al, [es:si + 8]     ; table byte 8: the fill byte
        call FD_OB
        pop es                  ; (keeps CF)
%else
        call fd_mptr
        mov al, [cs:si + 5]
        call FD_OB
        mov al, 0xF6
        call FD_OB
%endif
        jc .to
        mov cx, 91
        call fd_wait
        jc .to
        call fd_results
        jc .to
%ifdef NO_G_FMTCHK
        jmp fd_status
%else
        call fd_status_fmt      ; M9g: ST0, ST1 and ST2 all judged
        jc .e
%ifndef NO_G_FMTID
        call fd_fmtid           ; M9g: and a header must be findable on the track just formatted (a format that wrote nothing is an error)
%endif
        ret
%endif
.seek:  mov ah, 0x40
        stc
        ret
.to:
%ifndef BUG_NO_TO_RESET
        call fd_reset           ; M9e (F8): as in fd_attempt
%endif
        mov ah, 0x80
.e:     stc
        ret
%ifndef NO_G_FMTCHK
%ifndef NO_G_FMTID
fd_fmtid:                       ; READ ID on the head just formatted: ST0 IC 00 and ST1 = ST2 = 0, else the status map (Missing Address Mark 02, No Data 04, ...); BL drive, [bp-6] head
        and byte [0x3E], 0x7F
        FD_BLK
        mov al, 0x4A
        call FD_OB
        mov al, [bp - 6]
        shl al, 2
        or al, bl
        FDPHYS al
        call FD_OB
        jc .to
        mov cx, 18
        call fd_wait
        jc .to
        call fd_results
        jc .to
        jmp fd_status_fmt
.to:
%ifndef BUG_NO_TO_RESET
        call fd_reset
%endif
        mov ah, 0x80
        stc
        ret
%endif
%endif
fd_run:                         ; M14 (A7): one fd_attempt. The media is established by now (fd_media_ok probed it), so an error is final: DOS retries and calls AH=00h between its tries,
%ifndef M14_NO_G3
%ifndef BUG_FD_RETRY
        jmp fd_attempt          ; and the cylinder cache stays as the failed attempt left it (a seek failure already marks it unknown). -DBUG_FD_RETRY brings back the M13 loop below, counting each re-issue in FD_RTRY
%define FD_RUN_ONE
%endif
%endif
%ifndef FD_RUN_ONE
        mov byte [bp - 3], 3   ; M13: fd_attempt with up to 3 tries; write-protect and DMA-boundary are final
.t:     call fd_attempt
        jnc .ok
        cmp ah, 3
        je .f
        cmp ah, 9
        je .f
        dec byte [bp - 3]
        jz .f
%ifndef M14_NO_G3
        call fd_rtry
%endif
        push ax
        mov al, bl
        xor ah, ah
        mov si, ax
        mov byte [si + 0x94], 0xFF      ; recalibrate before the retry
        pop ax
        jmp .t
.f:     stc
.ok:    ret
%endif
%ifndef M14_NO_G3
%ifndef M19_NO_FLOP1
fd_chgfmt:                      ; M19 F-FLOP-1 (AH=05h): fd_chgchk, then, when it reports a change, the drive's 40:90 byte as it was before. That byte is the
        mov al, bl              ; media type AH=17h/18h set for the format (or the one the last access established): forgetting it made the caller's retry
        xor ah, ah              ; (AH=00h, AH=05h again, the usual answer to 06h) format at the drive type's first density instead. The change is still
        mov si, ax              ; reported (06h, or 80h), the line cleared, the spin-up stamp and the cylinder cache forgotten, as fd_chgchk does.
        mov al, [si + 0x90]     ; Clobbers AL, DX, SI (as fd_chgchk); AH and CF are fd_chgchk's
        push ax
        call fd_chgchk
        pop dx                  ; DL = the byte (POP leaves the flags alone)
        jnc .r
        push bx
        xor bh, bh
        mov [bx + 0x90], dl
        pop bx
        stc
.r:     ret
%endif
fd_chgchk:                      ; M14 (A9): BL drive. CF clear: no change to report (type 1 never reads the line). CF set: the disk changed since the line was last cleared; AH = 06h once the
        mov al, bl              ; step has cleared it, 80h if it is still set afterwards (no disk, or a drive that does not turn). The established media, the spin-up stamp and
        xor ah, ah              ; (through fd_clrchg) the cylinder cache are forgotten, and the caller aborts without a transfer. Needs the drive selected (fd_motor).
        mov si, ax
        PV cmp byte [si + FD_TYPEA], 1
        jbe .no
        mov dx, 0x3F7
        in al, dx
        test al, 0x80
        jz .no
        mov byte [si + 0x90], 0
        shl si, 1
        mov ax, [0x6C]
        PV mov [si + FD_MST], ax
        call fd_clrchg
        mov dx, 0x3F7
        in al, dx
        mov ah, 6
        test al, 0x80
        jz .yes
        mov ah, 0x80
.yes:   stc
        ret
.no:    clc
        ret
%endif
fd_media_ok:                    ; BL: media established (detect if not); AH/CF on failure
        call fd_motor
%ifndef M14_NO_G3
        call fd_chgchk
        jnc .nochg
        ret
%else
        mov al, bl
        xor ah, ah
        mov si, ax
        PV cmp byte [si + FD_TYPEA], 1
        jbe .nochg                      ; 360K drives have no change line
        mov dx, 0x3F7
        in al, dx
        test al, 0x80
        jz .nochg
        mov byte [si + 0x90], 0
        call fd_clrchg
%endif
.nochg: mov al, bl
        xor ah, ah
        mov si, ax
        test byte [si + 0x90], 0x10
        jnz .ok
        PV mov al, [si + FD_TYPEA]
        xor ah, ah
        shl ax, 2
        add ax, fd_cand
        push ax
.c:     pop di
        mov al, [cs:di]
        cmp al, 0xFF
        je .none
        inc di
        push di
%ifndef M14_NO_G3
        call fd_candok                  ; M14 (A13): the 2.88 MB candidate is out on a plain controller
        jc .c
%endif
        mov dl, al                      ; candidate index
        mov al, bl
        xor ah, ah
        mov si, ax
        mov [si + 0x90], dl
        or byte [si + 0x90], 0x10
        call fd_mptr
        mov al, [cs:si]
        call fd_rate
        call fd_perp
        xor bh, bh
        xor ch, ch
        call fd_seek
%ifndef M14_NO_G3
        jc .sk                          ; M14 (A7): a failed seek (40h) answers at once, it does not try the next rate
%else
        jc .no
%endif
%ifndef NO_G_SPIN
        mov al, 5                       ; M9g: the probe reads headers: 0.625 s
        call fd_spin
%endif
        and byte [0x3E], 0x7F
        FD_BLK
        mov al, 0x4A                    ; READ ID, head 0
        call FD_OB
        mov al, bl
        FDPHYS al
        call FD_OB
%ifndef M14_NO_G3
%ifndef BUG_FD_PROBE_NORESET
        jc .tmo                         ; M14 (A7): a controller that stops taking command bytes is a time-out (80h), not a rate question
%else
        jc .no
%endif
%else
        jc .no
%endif
        mov cx, 9
        call fd_wait
%ifdef BUG_FD_PROBE_NORESET
        jc .no
%else
        jc .tmo
%endif
        call fd_results
%ifndef M14_NO_G3
%ifndef BUG_FD_PROBE_NORESET
        jc .tmo
%else
        jc .no
%endif
%else
        jc .no
%endif
        mov al, [0x42]
        and al, 0xC0
        jnz .no
        call fd_mptr                    ; found: remember rate/double-step bits too
        mov al, bl
        xor ah, ah
        mov di, ax
        mov al, [cs:si]
        ror al, 2
        and al, 0xC0
        mov ah, [cs:si + 4]
        shl ah, 5
        or al, ah
        or [di + 0x90], al
        pop ax                          ; drop the candidate pointer
.ok:    clc
        ret
.no:    mov al, bl
        xor ah, ah
        mov si, ax
        mov byte [si + 0x90], 0
        jmp .c
.none:
%ifndef M19_NO_FLOP5
        mov al, bl              ; a 360K drive (type 1) has no change line: what bit 7 reads there means nothing (as fd_chgchk)
        xor ah, ah
        mov si, ax
        PV cmp byte [si + FD_TYPEA], 1
        jbe fd_status.map
        mov dx, 0x3F7           ; FLOP-5 (issue 11): every READ ID ended by itself, so the disk turns: the answer is what the controller found (no address
        in al, dx               ; mark 02h, no such sector 04h), not a time-out. A change line still set after the step means no disk in the drive: 80h, as
        test al, 0x80           ; fd_chgchk answers
        jz fd_status.map
%endif
        mov ah, 0x80
        stc
        ret
%ifndef M14_NO_G3
.sk:    mov al, bl              ; M14: forget this drive's candidate, drop the pointer, answer 40h
        xor ah, ah
        mov si, ax
        mov byte [si + 0x90], 0
        pop ax
        mov ah, 0x40
        stc
        ret
%endif
%ifndef BUG_FD_PROBE_NORESET
.tmo:   FD_SAVE90               ; M13 (tier B, M12 gate chunk 2 M3): a READ ID that never ended (no index pulses: no disk, or it does not turn) leaves the
        call fd_reset           ; FDC busy, and every later call would fail at fd_out until an AH=00h: reset it now, keep both drives' media bytes across the
        FD_REST90               ; reset (fd_reset clears 40:90/91 under -DM15_NO_FDSTATE), forget this drive's candidate, and answer 80h (time-out) without trying the other
        mov al, bl              ; candidates (a rate mismatch ends READ ID with an error, it does not hang: a hang is not a candidate question)
        xor ah, ah
        mov si, ax
        mov byte [si + 0x90], 0
        pop ax                  ; drop the candidate pointer
        mov ah, 0x80
        stc
        ret
%endif

; ---- INT 13h entry for drives 00h/01h that CMOS says exist (called from int13 .flop; same frame layout as the hard-disk path)
flop13:
        push ds
        push es
        pusha
        mov bp, sp
        sub sp, 12
        mov bx, 0x40
        mov ds, bx
%ifndef M18_NO_FL07
        mov bx, 1               ; M18 FL-07: 40:90/91 come in IBM form (a caller may have written them: DOS DRIVPARM /I); make them Atlas's
.in:    call fd_in90
        dec bx
        jns .in
%endif
        mov bl, [bp + 10]
        mov al, [bp + 15]
        or al, al
        jz .reset
        cmp al, 1
        je .getst
        cmp al, 2
        je .read
        cmp al, 3
        je .write
        cmp al, 4
        je .verify
        cmp al, 5
        je .format
        cmp al, 8
        je .params
        cmp al, 0x15
        je .type
        cmp al, 0x16
        je .chg
        cmp al, 0x17
        je .setdasd
        cmp al, 0x18
        je .setmedia
.bad:   mov ah, 1
        jmp .fail
.getst: mov al, [0x41]
        mov [bp + 15], al
        mov byte [bp + 6], 0
        jmp .out
.reset: call fd_reset
        jc .rfail
%ifndef M14_NO_G3
        PV mov word [FD_RTRY], 0        ; M14 (A8): AH=00h clears both drives' re-issue counters
%endif
        jmp .ok
.rfail: mov ah, 0x20
        jmp .fail
.type:  mov al, bl
        xor ah, ah
        mov si, ax
        mov al, 2               ; 360K drives have no change line
        PV cmp byte [si + FD_TYPEA], 1
        jne .t2
        dec al
.t2:    mov [bp + 15], al
        mov byte [bp + 6], 0
        jmp .out
.params: mov al, bl
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        mov [bp + 8], al        ; BL = drive type
        xor ah, ah
        mov si, ax
        mov al, [cs:si + fd_tcyl]
        mov [bp + 13], al       ; CH
        mov al, [cs:si + fd_tspt]
        mov [bp + 12], al       ; CL
        mov byte [bp + 11], 1   ; DH = max head
        mov al, 1
        PV cmp byte [FD_TYPEA + 1], 0
        je .p1
        PV cmp byte [FD_TYPEA], 0
        je .p1
        inc al
.p1:    mov [bp + 10], al       ; DL = drives present
        mov al, bl              ; ES:DI = INT 1Eh table of this drive type
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        mov ah, 11
        mul ah
        add ax, fd_dpt
        mov [bp], ax
        mov word [bp + 16], 0xF000
        mov byte [bp + 9], 0
%ifndef M18_NO_FL02
        mov byte [bp + 14], 0   ; M18 FL-02 (D176, tools/m18_changes.json): AL = 00h on return, as the AT and RBIL give it; M17 left the caller's AL
%endif
        jmp .ok
.chg:
%ifndef M14_NO_G3
        mov al, bl              ; M14 (A10): a 360 KB drive has no change line: always "changed", without touching the controller
        xor ah, ah
        mov si, ax
        PV cmp byte [si + FD_TYPEA], 1
        jne .chg2
        mov ah, 6
        jmp .fail
.chg2:
%endif
        call fd_init_hw
        jc .rfail
        call fd_motor
        mov al, bl
        xor ah, ah
        mov si, ax
        PV cmp byte [si + FD_TYPEA], 1
        jbe .okc
        mov dx, 0x3F7
        in al, dx
        test al, 0x80
        jz .okc
        mov byte [si + 0x90], 0
        call fd_clrchg
        mov ah, 6
        jmp .fail
.okc:   jmp .ok
.setdasd: mov al, [bp + 14]     ; AL = 1: 360K in 360K, 2: 360K in 1.2M, 3: 1.2M in 1.2M, 4: 720K
        mov ah, 4
        cmp al, 1
        je .sd
        mov ah, 3
        cmp al, 2
        je .sd
        mov ah, 2
        cmp al, 3
        je .sd
        mov ah, 1
        cmp al, 4
        jne .bad
.sd:    mov al, ah
        call fd_setstate
        jc .bad
        jmp .ok
.setmedia: mov al, bl           ; CH = max cylinder, CL = sectors/track: find it among this drive's candidates
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        xor ah, ah
        shl ax, 2
        add ax, fd_cand
        mov di, ax
.sm:    mov al, [cs:di]
        cmp al, 0xFF
        je .nomed
        inc di
%ifndef M14_NO_G3
        call fd_candok          ; M14 (A13): no 2.88 MB match on a plain controller
        jc .sm
%endif
        mov ah, 6
        mov dl, al
        mul ah
        add ax, fd_media
        mov si, ax
        mov al, [cs:si + 2]
        dec al
        cmp al, [bp + 13]
        jne .sm
        mov al, [bp + 12]
        and al, 0x3F
        cmp al, [cs:si + 1]
        jne .sm
        mov al, dl
        call fd_setstate
%ifndef M14_NO_G3
        mov al, dl              ; M14 (A11): ES:DI = the table of the matched MEDIUM (fd_setstate leaves its index in DL)
        mov ah, 11
        mul ah
        add ax, fd_mdpt
%else
        mov al, bl
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        mov ah, 11
        mul ah
        add ax, fd_dpt
%endif
        mov [bp], ax
        mov word [bp + 16], 0xF000
        jmp .ok
.nomed: mov ah, 0x0C
        jmp .fail
.format: call fd_init_hw                ; FORMAT TRACK: AL sectors, CH cyl, DH head, ES:BX = 4-byte C,H,R,N per sector
        jc .rfail
        mov byte [bp - 4], 0
        mov al, [bp + 11]
        cmp al, 1
        ja .bad
        mov [bp - 6], al
        mov al, [bp + 13]
        mov [bp - 7], al
        mov al, [bp + 14]
        test al, al
        jz .bad
        mov [bp - 5], al
        mov ax, [bp + 8]
        mov [bp - 10], ax
        mov ax, [bp + 16]
        mov [bp - 12], ax
        mov byte [bp - 1], 0x4D
        mov byte [bp - 2], 0x4A
        mov al, bl
        xor ah, ah
        mov si, ax
        test byte [si + 0x90], 0x10     ; no media set (AH=17/18) and none detected: use the first format of this drive type
        jnz .fm
        PV mov al, [si + FD_TYPEA]
        xor ah, ah
        shl ax, 2
        add ax, fd_cand
        mov di, ax
%ifndef M14_NO_G3
.fc:    mov al, [cs:di]         ; M14 (A13): the first candidate that the controller can run
        call fd_candok
        jnc .fc2
        inc di
        jmp .fc
.fc2:
%else
        mov al, [cs:di]
%endif
        call fd_setstate
.fm:    call fd_mptr
        mov al, [bp - 5]
%ifndef M18_NO_FL01
        push es                 ; M18 FL-01: with a caller's INT 1Eh table the sector count is the caller's (21 on a 1.72 MB format); the track judges it
        push si
        call fd_utbl
        pop si
        pop es
        jne .fsc
%endif
        cmp al, [cs:si + 1]
        ja .bad
%ifndef M18_NO_FL01
.fsc:
%endif
        mov al, [bp - 7]
%ifndef M18_NO_FL09
        call fd_cyl             ; M18 FL-09: cylinders 80-83 on 80-track media
%else
        cmp al, [cs:si + 2]
%endif
        jae .bad
%ifndef M15_NO_FMT1
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FMT1_PRE        ; RED fixture: no early check (the 64 KiB refusal comes from fd_dma, after SPECIFY, the seek and the spin-up)
        call fd_dmachk          ; M15 FMT1 (SH3-FD-1 rules): the AL x 4-byte ID list's 64 KiB page, before any FDC command (the size FORMAT TRACK transfers for every N)
        jc .fail
%endif
%endif
%endif
        call fd_fmt
        jc .fail
        jmp .ok
.read:  mov byte [bp - 1], 0x46         ; READ DATA, MFM
        mov byte [bp - 2], 0x46         ; DMA: to memory
        jmp .xfer
.write: mov byte [bp - 1], 0x45         ; WRITE DATA, MFM
        mov byte [bp - 2], 0x4A         ; DMA: from memory
        jmp .xfer
.verify: mov byte [bp - 1], 0x46
        mov byte [bp - 2], 0x42         ; DMA verify: no memory write
.xfer:
%ifndef M15_NO_FDSTATE
        push word 0             ; M15 SH3-FD-1: [bp-14] = the pass. 0: the preflight, a dry run of the very loop below with no port touched after the media check
%endif                          ; (every chunk's CHS against the geometry, its 64 KiB page, the ES:BX advance); 1: the transfer. A refusal therefore comes before any command
        call fd_init_hw
        jc .rfail
.xpass: mov byte [bp - 4], 0
        cmp byte [bp + 14], 0
        je .bad
        mov al, [bp + 11]
        cmp al, 1
        ja .bad
        mov [bp - 6], al
        mov al, [bp + 13]
        mov [bp - 7], al
        mov al, [bp + 12]
        and al, 0x3F
        jz .nf
        mov [bp - 8], al
        mov ax, [bp + 8]
        mov [bp - 10], ax
        mov ax, [bp + 16]
        mov [bp - 12], ax
%ifndef M15_NO_FDSTATE
        cmp byte [bp - 14], 0
        jne .run                ; the transfer pass: the media was established by the preflight, and nothing has touched the drive since
%endif
        call fd_media_ok
        jc .xfail
%ifdef BUG_M15_FDS_PRE
        inc byte [bp - 14]      ; RED fixture: no preflight (each chunk is validated only when it is reached: the L0 loop)
%endif
.run:   call fd_mptr
%ifndef M18_NO_FL01
        call fd_spt             ; M18 FL-01: the track's last usable sector (the caller's INT 1Eh EOT counts)
%else
        mov al, [cs:si + 1]
%endif
        cmp [bp - 8], al
%ifdef M19_NO_SETTLESKIP
        ja .nf
%else
        ja short .nf            ; 0.95: it reaches; left to itself NASM keeps the 5-byte form once the marker write below is in the loop
%endif
        mov cl, al
        sub cl, [bp - 8]
        inc cl                  ; sectors left on this track
        mov ah, [bp + 14]
        sub ah, [bp - 4]
        cmp cl, ah
        jbe .n1
        mov cl, ah
.n1:    mov al, [bp - 7]
%ifndef M18_NO_FL09
        call fd_cyl             ; M18 FL-09: as FORMAT above
%else
        cmp al, [cs:si + 2]
%endif
        jae .nf
        mov [bp - 5], cl
%ifndef M15_NO_FDSTATE
        cmp byte [bp - 14], 0
        jne .go
%ifndef BUG_M15_FDS_PREDMA      ; RED fixture: the preflight skips the 64 KiB check
        call fd_dmachk          ; the preflight: this chunk's page check (fd_dma runs the same routine before it programs the 8237)
        jc .xfail
%endif
        jmp short .adv
.go:
%endif
        call fd_run
        jc .xfail
%ifndef M19_NO_SETTLESKIP
        mov [0x92], bl          ; 0.95: the settle marker: this drive's last transfer completed without error
%endif
.adv:   mov al, [bp - 5]
        add [bp - 4], al
        xor ah, ah
%ifndef M18_NO_FL01
        call fd_secb            ; M18 FL-01: the buffer advances 128 << N bytes per sector
%else
        shl ax, 9
%endif
        add [bp - 10], ax
        jnc .nc
        add word [bp - 12], 0x1000
%ifndef M15_NO_FDSTATE
%ifndef BUG_M15_FDS_SEGWRAP     ; RED fixture: the segment may wrap past FFFFh (the next chunk would go to the bottom of memory)
        jnc .nc
        mov ah, 9               ; ES:BX wrapped: refused as a DMA-boundary error if any sector remains
        mov al, [bp + 14]
        cmp al, [bp - 4]
        ja .xfail
%endif
%endif
.nc:    mov byte [bp - 8], 1
        xor byte [bp - 6], 1
        jnz .nh
        inc byte [bp - 7]
.nh:    mov al, [bp + 14]
        cmp al, [bp - 4]
        ja .run
%ifndef M15_NO_FDSTATE
        inc byte [bp - 14]
        cmp byte [bp - 14], 1
        jne .xdone
        jmp .xpass              ; the preflight passed: the same loop again, for real
.xdone:
%endif
        mov al, [bp - 4]
        mov [bp + 14], al
        jmp .ok
.nf:    mov ah, 4
.xfail:
%ifndef M15_NO_FDSTATE
        cmp byte [bp - 14], 0
        jne .xf1
        mov byte [bp - 4], 0    ; refused by the preflight: nothing was transferred
.xf1:
%endif
        mov al, [bp - 4]
        mov [bp + 14], al
.fail:  mov [bp + 15], ah
        mov [0x41], ah
        mov byte [bp + 6], 1
        jmp .out
.ok:    mov byte [bp + 15], 0
        mov byte [0x41], 0
        mov byte [bp + 6], 0
.out:
%ifndef M18_NO_FL07
        call fd_out90           ; M18 FL-07: and leave them in IBM form
%endif
%ifdef M19_NO_FLOP2
        cmp byte [0x40], 0xFF   ; M19_NO_FLOP2: the M18.1 code, which reloads only a count INT 08h has not yet touched
        jne .e
%endif
        mov byte [0x40], 0x25   ; motor off after about 2 s (INT 08h counts it down). M19 F-FLOP-2: at the end of every call, whatever INT 08h did to
                                ; the FFh fd_motor set (a call that spans a tick left FDh..F2h, about 14 s of motor)
.e:     mov sp, bp
        shr byte [bp + 6], 1    ; CF := 0/1, survives popa and the pops
        popa
        pop es
        pop ds
        retf 2

fd_init_hw:                     ; first hardware use: reset the FDC once; CF = failed
%ifndef M14_NO_G3
        call fd_init_hw1
        jc .f
        jmp fd_vercheck         ; M14 (A13): and, with a type 5 drive fitted, ask VERSION once (no interrupt is outstanding here)
.f:     ret
fd_init_hw1:
%endif
        PV cmp byte [FD_INIT], 0
        jne .ok
%ifndef BUG_INITWIPE
        FD_SAVE90               ; M9e (F8): the first hardware use must not forget a media type the caller set with AH=17h/18h before it (M15 FDSTATE: fd_reset keeps them)
        call fd_reset
        FD_REST90
        ret
%else
        call fd_reset
%ifndef FD_WIPES
        mov word [0x90], 0      ; the RED keeps forgetting them when fd_reset no longer does (M15 FDSTATE)
%endif
        ret
%endif
.ok:    clc
        ret
fd_setstate:                    ; AL = fd_media index for drive BL: stores the state byte; CF if the drive type cannot take it
        push ax
        mov al, bl
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        xor ah, ah
        shl ax, 2
        add ax, fd_cand
        mov di, ax
        pop ax
.f:     cmp byte [cs:di], 0xFF
        je .no
        cmp [cs:di], al
        je .yes
        inc di
        jmp .f
.yes:
%ifndef M14_NO_G3
        call fd_candok          ; M14 (A13)
        jc .no
%endif
        mov dl, al
        mov ah, 6
        mul ah
        add ax, fd_media
        mov di, ax
        mov al, [cs:di]
        ror al, 2
        and al, 0xC0
        mov ah, [cs:di + 4]
        shl ah, 5
        or al, ah
        or al, dl
        or al, 0x10
        mov [si + 0x90], al
        clc
        ret
.no:    stc
        ret
%ifndef M18_NO_FL07
fd_in90:                        ; M18 FL-07: BL drive. An established IBM byte in 40:90+BL becomes the fd_media index of this drive type with the same
        mov al, bl              ; data rate (93h, 720 KB style, in a 1.44 MB drive: 720 KB); no such medium: 0, detect again. Not established: left as it is.
        cbw                     ; Keeps BX
        mov si, ax
        mov dh, [si + 0x90]
        test dh, 0x10
        jz .r
        and dh, 0xC0
        mov cx, 6
.l:     mov al, cl
        dec ax
        call fd_setstate        ; refuses a medium the drive type (or the controller) cannot take; SI = the drive after it
        jc .n
        mov al, [si + 0x90]
        and al, 0xC0
        cmp al, dh
        je .r
.n:     loop .l
        mov byte [si + 0x90], 0
.r:     ret
fd_out90:                       ; M18 FL-07: both drives' 40:90/91 to IBM form: bits 2-0 = the IBM state of the fd_media index (rate, double step,
        mov si, 1               ; established kept; a byte not established is left as it is). Clobbers AL, BX, SI
.l:     mov al, [si + 0x90]
        test al, 0x10
        jz .n
        mov bl, al
        and bx, 7
        and al, 0xF0
        or al, [cs:bx + fd_ibmst]
        mov [si + 0x90], al
.n:     dec si
        jns .l
        ret
%endif

%ifdef M17_NO_FPS1
; ---- M9d (N1): "Floppy seek at boot" (Setup > Advanced, CMOS 3Dh bit 6, default Off). At POST, for each configured drive: recalibrate, seek to
; cylinder 1 (and 2 on an 80-track type), the SENSE INTERRUPT STATUS the seek returns (ST0, PCN) is checked, recalibrate back; one line per drive.
; Every wait is bounded (fd_out/fd_in 65536 polls, fd_wait 18 ticks, recalibrate two tries), so it cannot hang the boot. Needs interrupts on and IRQ6
; unmasked (POST calls it right after STI). The FDC cannot tell an absent drive from a stuck track-0 sensor (both end a recalibrate with the
; equipment-check bit): "no drive" is reported only when the FDC says NOT READY (ST0 bit 3), otherwise "track 0 not found (no drive, or drive fault)".
fs_one:                         ; BL = drive, DS = 40h -> SI = result text (cs), CF set on a failure
        push bp
        mov bp, sp
        mov al, bl
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        xor ah, ah
        push ax                 ; [bp-2] = drive type
        PV cmp byte [FD_INIT], 0
        jne .ri0
        call fd_reset           ; first: the reset leaves the DOR with every motor OFF, so the motor goes on after it (a drive with its motor off never finds track 0)
        jc .tmo
.ri0:   call fd_motor
        mov byte [0x42], 0xFF
        call fd_recal
        jc .rf
%ifndef M14_NO_G3
        call fs_trk0            ; M14 (A12): step down from cylinder 10 (8 on a 40-track type) and ask the drive for TRK0 at every cylinder
        jc .tk
        mov si, s_fsok
        clc
        jmp short .x
.tk:    test al, al             ; AL = 0 a seek failed (ST0 is in 40:42), 1 the sensor disagrees with the position, 2 SENSE DRIVE STATUS timed out
        jz .sf
        cmp al, 2
        je .tmo
        mov si, s_fst0
        jmp short .bad
%else
        mov cl, 1
.sk:    mov byte [0x42], 0xFF
        xor bh, bh
        mov ch, cl
        push cx
        call fd_seek
        pop cx
        jc .sf
        mov si, [bp - 2]
        cmp byte [cs:si + fd_tcyl], 79
        jne .back               ; a 40-track type: cylinder 1 only
        cmp cl, 2
        je .back
        mov cl, 2
        jmp .sk
.back:  mov byte [0x42], 0xFF
        call fd_recal
        jc .rf
        mov si, s_fsok
        clc
        jmp short .x
%endif
.sf:    mov si, s_fssk
        jmp short .chk
.rf:    mov si, s_fst0
.chk:   mov al, [0x42]
        cmp al, 0xFF
        je .tmo
%ifndef BUG_FS_NO_NR
        test al, 8              ; ST0 NOT READY
        jz .bad
        mov si, s_fsnd
%endif
.bad:   stc
        jmp short .x
.tmo:   mov si, s_fstmo
        stc
.x:     mov sp, bp
        pop bp
        ret

%ifndef M14_NO_G3
fs_trk0:                        ; M14 (A12): BL drive, just recalibrated. Seek out to cylinder 10 (8 on a type 1 drive), then step down one cylinder at a time; after each step SENSE DRIVE STATUS must show
        push bp                 ; TRK0 clear above cylinder 0 and set at cylinder 0. The rate of the type's first medium is written before every seek, and fd_seek waits the table's head settle.
        mov bp, sp              ; The prior-art discriminator "seek to 48 first" is not copied. CF clear: all agrees. CF set: AL = 0 a seek failed, 1 TRK0 disagrees, 2 SENSE DRIVE STATUS timed out.
        sub sp, 4               ; [bp-2] = current cylinder, [bp-4] = rate
        mov al, bl
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        mov ah, 4
        mul ah
        add ax, fd_cand
        mov si, ax
        mov al, [cs:si]         ; first candidate medium of this drive type
        mov ah, 6
        mul ah
        add ax, fd_media
        mov si, ax
        mov al, [cs:si]
        mov [bp - 4], al
        mov al, bl
        xor ah, ah
        mov si, ax
        PV mov al, [si + FD_TYPEA]
        mov ah, 10
        cmp al, 1
        jne .go
        mov ah, 8
.go:    mov [bp - 2], ah        ; start cylinder: reached by a plain seek, TRK0 is not asked there
        call .seek
        jc .sf
.step:  dec byte [bp - 2]
        call .seek
        jc .sf
        mov al, 4               ; SENSE DRIVE STATUS, head 0, this drive
        call fd_out
        jc .to
        mov al, bl
        FDPHYS al
        call fd_out
        jc .to
        call fd_in
        jc .to
        test al, 0x10           ; ST3 bit 4 = TRK0
        jz .clr
        cmp byte [bp - 2], 0
        jne .bad                ; TRK0 true above cylinder 0
        jmp short .ok
.clr:   cmp byte [bp - 2], 0
        je .bad                 ; TRK0 false at cylinder 0
        jmp .step
.ok:    xor ax, ax
        clc
        jmp short .x
.sf:    xor al, al
        stc
        jmp short .x
.bad:   mov al, 1
        stc
        jmp short .x
.to:    mov al, 2
        stc
.x:     mov sp, bp
        pop bp
        ret
.seek:  mov al, [bp - 4]        ; media rate first (B2 for this path), then the seek; 40:42 = FFh marks "no SENSE INTERRUPT answered" for fs_one's text choice
        call fd_rate
        mov byte [0x42], 0xFF
        xor bh, bh
        mov ch, [bp - 2]
        jmp fd_seek
%endif
fd_boot_seek:
        pusha
        push ds
        push es
        mov al, 0x3D
        call cmos_rd
%ifndef BUG_FS_ALWAYS
        test al, 0x40
        jz .done
%endif
        mov ax, 0x40
        mov ds, ax
        xor bl, bl
.d:     mov al, bl
        xor ah, ah
        mov si, ax
        PV cmp byte [si + FD_TYPEA], 0
        je .n
        push bx
        mov si, s_fs0
        call puts
        pop bx
        push bx
        mov al, 'A'
        add al, bl
        call putc
        mov si, s_fs1
        call puts
        pop bx
        push bx
        call fs_one
        call post_say           ; B3: FD-TMO / FD-NRD / FD-TK0 / FD-SEK are table conditions (non-fatal); 'seek OK' is not
        mov si, s_crlf
        call puts
        pop bx
.n:     inc bl
        cmp bl, 2
        jb .d
%ifdef M19_NO_FLOP2
        cmp byte [0x40], 0xFF   ; the motor timeout was left at "until the caller ends": let INT 08h switch the motor off
        jne .done
%else
        cmp byte [0x40], 0      ; M19 F-FLOP-2: any count still running (INT 08h counts the FFh down while the test runs); 0 = no motor ran (or it is
        je .done                ; off already), and arming it would have INT 08h write the DOR of a controller this test never touched
%endif
        mov byte [0x40], 0x25
.done:  pop es
        pop ds
        popa
        ret
s_fs0:  db 'Floppy ', 0
s_fs1:  db ': ', 0
%ifndef M14_NO_G3
s_fsok: db 'seek OK, TRK0 checked', 0
%else
s_fsok: db 'seek OK', 0
%endif
s_fstmo: db 'seek FAILED: controller timeout', 0
s_fsnd: db 'seek FAILED: no drive (not ready)', 0
s_fst0: db 'seek FAILED: track 0 not found (no drive, or drive fault)', 0
s_fssk: db 'seek FAILED: seek error', 0
%else
; ---- M17 FPS-1 phase 1 (D152 directive, D153 amendments; docs/FPS-1-SPEC.md): the cold-boot floppy step test (CMOS 3Dh bit 6, Setup "Floppy seek at boot").
; For each drive CMOS 10h configures with a known type (1-5), in turn: recalibrate (two tries), settle, a fresh SENSE DRIVE STATUS must show TRK0;
; seek out to cylinder N (10, 8 on type 1), then down one cylinder at a time to 0, with a settle and a fresh ST3 at every cylinder: TRK0 must be clear above
; 0 and set at 0. Rate 250 kbps written to 3F7h (never 3F4h, D153 A3) before every step command, SPECIFY AFh 02h (SRT 12 ms at 250 kbps on a part that
; scales SRT, 6 ms on one that does not) inside the test only; on exit the normal rate of drive A's type and the normal SPECIFY (D153 A6).
; A completion counts only when ST0 has IC 00b, SE 1, EC 0, the unit commanded and PCN = the cylinder commanded (D153 A2); IC 11b and other statuses
; without Seek End are discarded by content, so the reset's polling statuses (one on a 765, four on an 82077, one of them late) need no part
; identification (D153 A4). Every wait is bounded: the reset 1 s (fd_reset), each step command 3 s and at most 6 interrupts, each settle two tick edges.
; Warm POST, option Off and type 0: no FDC access and no line (D154-delegated, Fable review 1 I-b I4; INT 13h resets the controller on first use, as
; before). The test verifies TRK0 relative to the drive's own track-0 point, never alignment: the passing line says so.
fd_boot_seek:
        pusha
        push ds
        push es
        mov ax, 0x40
        mov ds, ax
        PV cmp byte [WARM_FLG], 0
        jne .done               ; warm: never stepped; fd_init left 40:90/91 = 0 (media unknown), 40:94/95 = FFh (recalibrate on first use)
        mov al, 0x3D
        call cmos_rd
%ifndef BUG_FS_ALWAYS           ; M9d RED (docs/M9d.md N1): the option bit ignored, so test_m9d N1d (option Off: no FDC access, no line) must FAIL
        test al, 0x40
        jz .done                ; option Off: no FDC access and no line (D154-delegated, Fable review 1 I-b I4)
%endif
        mov bp, sp
        mov al, 0x10
        call cmos_rd            ; the raw nibbles: fd_init folds an unknown type into 0, this test must tell them apart
        push ax                 ; [bp-2] = CMOS 10h
        push ax                 ; [bp-4] = 0 below: the controller not set up yet
        mov byte [bp-4], 0
        xor bl, bl
.d:     mov al, [bp-2]
        test bl, bl
        jnz .lo
        shr al, 4
.lo:    and al, 0x0F
        jz .n                   ; not configured: never touched, no line
        mov si, s_fpu
        cmp al, 6
        jae .say
        cmp byte [bp-4], 0
        jne .up
        inc byte [bp-4]
        call fps_init
        jc .tmo
.up:    call fps_drive          ; SI = result text, AL = its number
        cmp si, s_fptmo
        je .tmo
.say:
%ifdef POST_SCREEN
        call ps_step
%endif
        push si
        push ax
        mov si, s_fs0
        call puts
        mov al, 'A'
        add al, bl
        call putc
        mov si, s_fs1
        call puts
        pop ax
        pop si
        xor di, di
        cmp si, s_fpp1
        jne .t1
        mov di, s_fpp2
.t1:    cmp si, s_fpe1
        jne .t2
        mov di, s_fpe2
.t2:    push ax
        call post_say           ; B3: the FD-xxx failure rows (non-fatal); the passing and skip lines are plain text
        pop ax
        test di, di
        jz .eol
        xor ah, ah
        push bx
        call print_dec
        pop bx
        mov si, di
        call puts
.eol:   mov si, s_crlf
        call puts
.n:     inc bl
        cmp bl, 2
        jb .d
        jmp short .end
.tmo:   PV mov byte [FD_INIT], 0 ; the controller is in no known state: INT 13h resets it on first use
        mov byte [bp-4], 0      ; and no exit SPECIFY to a controller that does not answer
        mov si, s_fs0
        call puts
        mov si, s_fptmo
        call post_say
        mov si, s_crlf
        call puts
.end:   cmp byte [bp-4], 0
        je .mo
        xor bl, bl              ; D153 A6: the normal runtime state: the rate of drive A's type first, then its SPECIFY
%ifndef M14_NO_G4
        call fd_steprate
        call fd_rate
%endif
%ifndef NO_G_SPEC
        call fd_specify
%endif
.mo:
%ifdef M19_NO_FLOP2
        cmp byte [0x40], 0xFF   ; the motor timeout was left at "until the caller ends": let INT 08h switch the motor off
        jne .x
%else
        cmp byte [0x40], 0      ; M19 F-FLOP-2: any count still running, as the seek test above; 0 = no drive was stepped (none configured, or the
        je .x                   ; controller did not answer before a motor went on): nothing to arm
%endif
        mov byte [0x40], 0x25
.x:     mov sp, bp
.done:  pop es
        pop ds
        popa
        ret
fps_init:                       ; the controller for the test: Atlas's reset (draining up to four statuses, D153 A4), then the test's SPECIFY at 250 kbps. CF = no answer
        mov al, 2
        call fd_rate
        mov di, 1
        call fd_reset_di
        jc .r
        mov al, 2
        call fd_rate
%ifdef BUG_M17_FPS1_DSR
        mov dx, 0x3F4           ; RED fixture: the rate also written to 3F4h as an 82077 DSR (D153 A3 forbids it)
        out dx, al
%endif
        FD_BLK
        mov al, 3
        call FD_OB
        mov al, 0xAF            ; SRT Ah (12 ms at 250 kbps), HUT Fh
        call FD_OB
        mov al, 2               ; HLT 1, DMA
        call FD_OB
.r:     ret
fps_drive:                      ; BL = drive (type 1-5), DS = 40h -> SI = result text, AL = its number (PASS: N; EARLY: the cylinder). 40:94 = 0 only on a pass
        push bp
        mov bp, sp
        mov al, bl
        xor ah, ah
        mov si, ax
        mov byte [si + 0x90], 0 ; media unknown (spec 8)
        mov byte [si + 0x94], 0xFF ; recalibrate on first use, unless the test passes (D153 A5)
        PV mov al, [si + FD_TYPEA]
        mov ah, 10
        cmp al, 1
        jne .nn
        mov ah, 8               ; a 40-track type 1 drive
.nn:    mov al, ah
        push ax                 ; [bp-1] = N, [bp-2] = the cylinder now
        call fd_motor           ; select + motor on (no spin-up wait for stepping)
        mov cx, 2               ; two recalibrates at POST (D153 A7)
.rc:    push cx
        xor ch, ch
        mov al, 7
        call fps_step
        pop cx
        jnc .r0
        test si, si
        jnz .x                  ; no completion, or another unit: final
        loop .rc
        mov si, s_fpn0          ; NO_TRK0
        jmp short .x
.r0:    call fps_st3
        jc .x
        test al, 0x10
        mov si, s_fps0          ; STUCK_FALSE_AT_0
        jz .x
.sk:    mov al, 0x0F
        mov ch, [bp-2]
        call fps_step
        jnc .s1
        test si, si
        jnz .x
        mov si, s_fptmo         ; a completion of this unit that is not a success (D153 A2): reported as the controller line
        jmp short .x
.s1:    call fps_st3
        jc .x
        mov ah, [bp-2]
        test al, 0x10
        jz .clr
        test ah, ah
        jz .pass
        mov si, s_fps1          ; STUCK_TRUE: TRK0 at cylinder N
        cmp ah, [bp-1]
        je .cl
        mov si, s_fpe1          ; EARLY_TRK0(c)
        jmp short .cl
.clr:   mov si, s_fpla          ; LATE_TRK0 (the head is at logical 0 already)
        test ah, ah
        jz .x
        dec byte [bp-2]
        jmp .sk
.pass:  mov al, bl
        xor ah, ah
        mov si, ax
        mov byte [si + 0x94], 0 ; recalibrated, then stepped to 0 with every completion meeting the predicate
        mov si, s_fpp1
        mov al, [bp-1]
        jmp short .x
.cl:    push si                 ; the head is off cylinder 0: one bounded recalibrate, its result not used (40:94 stays FFh, D153 A5)
        push ax
        xor ch, ch
        mov al, 7
        call fps_step
        pop ax
        pop si
        mov al, ah
.x:     mov sp, bp
        pop bp
        ret
fps_step:                       ; AL = 07h RECALIBRATE / 0Fh SEEK, BL = drive, CH = cylinder (0 for 07h). CF clear: completed, IC 00b SE 1 EC 0, this unit, PCN = CH.
        push cx                 ; CF set: SI = s_fptmo (a byte not taken, no completion in 3 s), s_fpwd (Seek End of another unit), 0 (this unit, not a success)
        push ax
        mov al, 2
        call fd_rate            ; 250 kbps before every step command (3F7h only)
        and byte [0x3E], 0x7F
        pop ax
        push ax
        call fd_out
        jc .to2
        mov al, bl              ; head 0, this drive
        FDPHYS al
        call fd_out
        jc .to2
        pop ax
        pop cx
        push cx
        cmp al, 7
        je .w
        mov al, ch
        call fd_out
        jc .to1
.w:     mov dx, [0x6C]
        add dx, 55              ; 3 s
        mov di, 6               ; and at most 6 interrupts
.wi:    mov cx, dx
        sub cx, [0x6C]
        jle .to1
        push dx
        call fd_wait
        pop dx
        jc .to1
        mov bh, 4               ; up to four statuses per interrupt (an 82077 raises one for its four polling statuses)
.ws:    push dx
        call fd_sense
        pop dx
        jc .to1
        mov al, [0x42]
        cmp al, 0x80
        je .nx                  ; nothing pending
        test al, 0x20
        jnz .se
        dec bh                  ; IC 11b (polling) or another status without Seek End: discarded
        jnz .ws
.nx:    dec di
        jnz .wi
        jmp short .to1
.se:    mov ah, al
        xor ah, bl
%ifndef BUG_ABSWAP_UNIT         ; RED fixture: the unit the FDC names compared with the drive number, so a swapped drive always fails the test
        FDPHYS ah
%endif
        test ah, 3
        mov si, s_fpwd
        jnz .f1
%ifdef BUG_M17_FPS1_IC01
        and al, 0x30            ; RED fixture: IC ignored, so SE 1 with IC 01b passes (D153 A2)
%elifdef BUG_FS_NO_NR
        and al, 0x30            ; M9d RED (docs/M9d.md N1): a NOT READY completion (IC 01b, SE 1, NR) is not rejected, so test_m9d N1e must FAIL
%else
        and al, 0xF0
%endif
        pop cx
        xor si, si
        cmp al, 0x20            ; IC 00b, SE 1, EC 0
        jne .f
        cmp [0x43], ch          ; PCN = the cylinder commanded
        jne .f
        clc
        ret
.to2:   pop ax
.to1:   mov si, s_fptmo
.f1:    pop cx
.f:     stc
        ret
fps_st3:                        ; settle, then a fresh SENSE DRIVE STATUS (D153 A1). AL = ST3; CF set: SI = s_fptmo (no answer) or s_fpwd (ST3 of another unit)
%ifndef BUG_M17_FPS1_NOSETTLE
%ifdef M19_NO_FPSFAST
        mov cx, 2               ; two tick edges = at least 54.9 ms: >= 20 ms settle, and >= 25 ms on the reversal after cylinder N
%else
        mov ax, [bp - 2]        ; 0.95: AL = the cylinder now, AH = N. After the recalibrate and after the long step out: two tick edges, as before (at least
        cmp al, ah              ; 54.9 ms, so the reversal keeps its 25 ms). Each single step down starts right after the tick edge that ended the wait before
        mov cx, 2               ; it and is over within 12 ms (SRT Ah at 250 kbps), so the next edge is at least 40 ms after the step: one edge is enough there
%ifndef BUG_M19_FPSFAST_ALL
        sbb cl, ch              ; CX = 1 below cylinder N, else 2
%else
        mov cl, 1               ; RED: one edge everywhere, the recalibrate and the long step out included
%endif
%endif
        call fd_delay
%endif
        mov si, s_fptmo
        mov al, 4
        call fd_out
        jc .f
        mov al, bl
        FDPHYS al
        call fd_out
        jc .f
        call fd_in
        jc .f
        mov ah, al
        xor ah, bl
%ifndef BUG_ABSWAP_UNIT         ; RED fixture: the unit the FDC names compared with the drive number, so a swapped drive always fails the test
        FDPHYS ah
%endif
        test ah, 3
        jz .r
        mov si, s_fpwd
.f:     stc
.r:     ret
s_fs0:  db 'Floppy ', 0
s_fs1:  db ': ', 0
s_fpp1: db 'step test passed, TRK0 at cyl 0 only, 0-', 0     ; Fable review 2 section 5b (D154): every POST line at most 79 characters
s_fpp2: db '. Alignment not checked.', 0
s_fpn0: db 'FAILED - no track 0 signal (absent, unpowered, cable or select fault)', 0
s_fps1: db 'FAILED - track 0 signal stuck on (or head not stepping)', 0
s_fps0: db 'FAILED - track 0 signal not held at cyl 0', 0
s_fpe1: db 'FAILED - track 0 seen at cyl ', 0
s_fpe2: db ' (lost step or sensor fault)', 0
s_fpla: db 'FAILED - track 0 not seen at cyl 0 (missed step or sensor fault)', 0
s_fpwd: db 'FAILED - unexpected FDC unit in completion', 0
s_fptmo: db 'controller: FAILED - no response to seek', 0
s_fpu:  db 'type unknown, not tested', 0
%endif
%endif
