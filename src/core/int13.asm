; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M2: INT 13h fixed disk (own code) on top of the carried ATA/geometry modules.
; Primary AT IDE 1F0h/3F6h, master, LBA28 always (carried ata.inc is LBA-only); logical CHS is translated by the
; carried m3a_translate. Floppy (DL<80h): "no drive". Status returned by LIVE flags (retf 2), so the
; CF-on-IRET trap that handler.inc documents cannot occur here; exits go through .ok / .fail / .out only.
; Private-block scratch (priv.inc G_*): cyl, heads(word), spt, total sectors lo/hi.
; G_*, HD_PRES, T41: src/core/priv.inc

%ifndef M15_NO_STOR
; M15 STOR (G03): INT 40h, the diskette handler an AT keeps for a fixed-disk front end to chain to. Interrupts on (as int13; a hardware INT enters with IF clear and
; fd_wait needs IRQ 0 and 6), then int13's own diskette path: DL < 80h answers exactly as INT 13h does (El Torito emulation included); DL >= 80h is no diskette there.
int40:
%ifndef BUG_M15_STOR_NOSTI
        sti
%endif
        jmp int13.flop
%endif
; 0.95: a look-up of the private block costs about 40 instructions, and the hard disk dispatch made one for every field. It now makes one, at .hd, and keeps the
; block in ES: the checks, mf_int, hd_sel, the parameters and the disk type are read through it. -DM19_NO_ENTRYSEG: a look-up for each, as before.
%macro HDV 1+                   ; a private field in the hard disk dispatch; the operand is written [HDO field]
%ifdef M19_NO_ENTRYSEG
        PV %1
%else
        %1
%endif
%endmacro
%ifdef M19_NO_ENTRYSEG
%define HDO
%else
%define HDO es:
%endif
; 0.95: AH=0Ch and 47h send SEEK (70h), AH=11h sends RECALIBRATE (10h), and each waits for the heads (DSC). Before, only the range and the drive's status
; were looked at, so a seek benchmark timed nothing and a head-parking program parked nothing. -DM19_NO_SEEKCMD: as before. M14_NO_A15 has no hd_tf.
%ifndef M19_NO_SEEKCMD
%ifndef M14_NO_A15
%define HD_SEEKCMD
; The wait for DSC ends after 9 wraps of the counter (27.46 ms each, the first one partial: about 0.2-0.25 s), and ends as success: a full stroke of a
; disk of the time is under 0.1 s, and a drive or card that never sets DSC must not be an error. HD_DSC_POLLS bounds it when the PIT stands still.
%ifdef BUG_SEEK_LONG
HD_DSC_WRAPS    equ 40          ; RED fixture: a bound of over a second
%else
HD_DSC_WRAPS    equ 9
%endif
%endif
%endif
int13:
        sti
%ifdef ATLAS_ATAPI
        cmp ah, 0x4B            ; M8: El Torito terminate/status
        je el13
%endif
        cmp dl, 0x80
%ifdef BUG_M15_STOR_R3
        jb .nodrv               ; RED (M15 STOR ST-R3): DL < 80h never reaches the diskette path
%else
        jb .flop
%endif
        jmp .hd                 ; M8/M12: every drive >= 80h enters .hd, where the ATAPI drives (Zip, E0h) and the ATA fixed disks (80h, 81h) are told apart
.nodrv: mov ah, 0x01
        stc
        retf 2
.flop:
%ifdef ATLAS_ATAPI
        push ds                 ; M8: El Torito floppy emulation active: drive 00h is the CD image, real drives shift up
        push bx
        mov bx, 0x40
        mov ds, bx
        PV cmp byte [EM_ACT], 1
        pop bx
        pop ds
        jne .realf
%ifdef BUG_NOREDIRECT
        jmp .realf              ; RED (M8): emulation never redirects drive 00h
%endif
        or dl, dl
        jz emu13
        dec dl
        pushf
        call 0xF000:int13.realf
        inc dl
        retf 2
%endif
.realf:
%ifdef ATLAS_FLOPPY
        cmp dl, 2               ; M6: drives 00h/01h that CMOS 10h says exist go to the FDC driver; "no drive" otherwise
        jae .flnone
        push ds
        push bx
        mov bx, 0x40
        mov ds, bx
        mov bl, dl
        xor bh, bh
        PV cmp byte [bx + FD_TYPEA], 0
        pop bx
        pop ds
        jne flop13
.flnone:
%endif
        cmp ah, 0x15            ; M5b: no floppy hardware is driven. AH=15h: type 0 = no such drive, CF clear
        je .flok                ; (the documented answer, so probes conclude "no A:" and move on); everything else,
        mov ah, 0x80            ; including reset, fails with 80h (not ready) and CF set: never a fake success.
%ifdef BUG_FLOPCLR
        clc                     ; RED (M6): right status, wrong flag
%else
        stc
%endif
        retf 2
.flok:  xor ah, ah
%ifdef BUG_FLOPSET
        stc                     ; RED (M6): right status, wrong flag
%else
        clc
%endif
        retf 2
.hd:    push ds                 ; frame after pusha, from BP: DI 0, SI 2, BP 4, [6]=CF scratch (SP slot),
        push es                 ; BX 8, DX 10, CX 12, AX 14 (AL, AH at 15), ES 16, DS 18
        pusha
        mov bp, sp
%ifdef HD_SMALL
%ifdef M19_PACKNS
%define HD_FIND                 ; the look-up itself, without the register keeping of priv_loc: all of them are in the frame
        mov bx, .loc
        jmp priv_loc.find       ; (as PSEG_DS_NS, priv.inc)
.loc:   mov es, ax
%endif
%endif
        mov bx, 0x40
        mov ds, bx
%ifdef HD_FIND
%elifndef M19_NO_ENTRYSEG
        PSEGA                   ; the one look-up of this call: ES = the private block (AX is in the frame)
        mov es, ax
%endif
%ifdef ATLAS_ATAPI
        cmp dl, 0xE0            ; M8: the first CD-ROM, or the Zip drive (80h, or 81h behind an ATA disk)
        je atp13
        HDV cmp dl, [HDO ZIP_DRV]
        je atp13
%endif
        mov al, dl              ; M12 (D45): fixed disk number 80h + i, i < HD_PRES (ATA disks that fail closed are not counted); hd_sel loads its geometry and unit
        sub al, 0x80
%ifdef BUG_ONEDISK
        jnz .bad                ; RED (M12): only drive 80h exists
%endif
%ifdef BUG_GETST_FIRST          ; RED fixture: get status answered before the drive number is checked
        cmp byte [bp+15], 0x01
        jne .nbad
        jmp .getst
.nbad:
%endif
        HDV cmp al, [HDO HD_PRES]
%ifdef M19_NO_DISK4
        jae .bad                ; M19_NO_DISK4: the M18.1 code, AH=15h on an absent disk too (CF, 01h)
%else
        jae .hdnone
%endif
%ifdef HD_SMALL
        cmp byte [bp+15], 0x01  ; get status: the last status, whatever the disk. Answered before hd_sel, so HD_CUR is still at rest and the exit writes nothing
        jne .sel
        mov al, [0x74]
        mov [bp+15], al
        mov byte [bp+6], 0
        jmp .out2
.sel:
%endif
%ifdef MFM_ON
        jmp mf_int              ; 0.95: an MFM disk is served there (src/storage/mfm.inc); any other comes straight back, AL kept
.mfb:
%endif
%ifdef M19_BASEMEM
%ifndef M19_NO_EARLYUNSUP      ; its own switch. WHAT IT DOES: on a base-locate board INT 13h AH=05h-07h is refused before hd_sel, and leaves through .fail0.
                               ; WHY (as the code stands on 2026-12-21): on this board every private-field access is a call (priv_ds), and SAFEHW S4 requires that a
                               ; refused format call makes NO call and no OUT on its way out. The generic exit (.fail) resets HD_CUR, a block access, so refused after
                               ; hd_sel the refusal would make that call (tests/test_m15_safehw_static.py R4b shows S4 catching it with -DM19_NO_EARLYUNSUP).
                               ; NOT the reason any more: a port 70h write. Since F-5170-PRIVLOC (2026-11-07) no block access touches port 70h; the earlier
                               ; wording here said it did (superseded 2026-12-21).
%ifndef NO_F1_13H09
%ifdef HD_SMALL
        mov ah, [bp+15]         ; 05h-07h, as below; AL keeps the drive index for hd_sel
        cmp ah, 0x05
        jb .nfmt
        cmp ah, 0x07
        jbe .unsup
.nfmt:
%else
        cmp byte [bp+15], 0x05  ; M19 (SAFEHW S4): format track / bad track / drive (05h-07h) are refused here, before hd_sel moves HD_CUR, so the
        je .unsup               ; refusal needs no block access (a priv_ds call on this board) on its way out.
        cmp byte [bp+15], 0x06  ; The caller's AH is compared on the stack: AL must still hold the drive index for hd_sel. F-5170-HDSEL (2026-11-06): the
        je .unsup               ; first version loaded AH into AL here, so every fixed-disk call loaded the wrong disk's geometry
        cmp byte [bp+15], 0x07  ; (tests/test_f1.py H1, H4, H5)
        je .unsup
%endif
%endif
%endif                          ; M19_NO_EARLYUNSUP
%endif
%ifdef HD_SMALL
%elifndef M19_NO_ENTRYSEG
        cmp byte [bp+15], 0x01  ; get status: the last status, no geometry. Answered here, before hd_sel, so HD_CUR is still at rest and the exit writes nothing
        jne .sel
        mov al, [0x74]
        mov [bp+15], al
        mov byte [bp+6], 0
        jmp .out2
.sel:
%endif
%ifdef BUG_M19_HDSEL_AL         ; RED fixture (F-5170-HDSEL): AL = the caller's AH on entry to hd_sel, as the first version left it on ibm5170 (here on every board)
        mov al, [bp+15]
%endif
        call hd_sel
        mov al, [bp+15]
%ifdef BUG_NOOPSUCCESS         ; RED (M12 G12): the pre-M12 behaviour, success without any device action
        cmp al, 0x09
        je .ok
        cmp al, 0x0C
        je .ok
        cmp al, 0x0D
        je .ok
        cmp al, 0x10
        je .ok
        cmp al, 0x11
        je .ok
        cmp al, 0x14
        je .ok
        cmp al, 0x47
        je .ok
        or al, al
        jz .ok
%endif
        or al, al
%ifndef M17_NO_STOR1
        jz .reset0              ; M17 B2-02 (STOR-1): AH=00h on a fixed disk resets the diskette first, as the AT does
%else
        jz .reset
%endif
%ifdef M19_NO_ENTRYSEG
        cmp al, 1
        je .getst
%endif
        cmp al, 2
        je .read
        cmp al, 3
        je .write
        cmp al, 4
        je .verify
        cmp al, 8
        je .params
        cmp al, 0x15
        je .type
        cmp al, 0x41
        je .x41
        cmp al, 0x42
        je .x42
        cmp al, 0x43
        je .x43
        cmp al, 0x44
        je .xvfy
        cmp al, 0x47            ; M12 (G12): extended seek (EDD 1.1; part of the fixed-disk-access subset AH=41h reports)
        je .x47
        cmp al, 0x48
        je .x48
        cmp al, 0x0C            ; M12 (G12): seek -> range check, then the drive's status
        je .seek
        cmp al, 0x0D            ; alternate reset = reset
%ifdef BUG_M17_STOR1_0D
        je .reset0              ; RED (M17 STOR-1): AH=0Dh resets the diskette too
%else
        je .reset
%endif
        cmp al, 0x10            ; test ready -> the drive's status
        je .rdy
        cmp al, 0x11            ; recalibrate
%ifdef HD_SEEKCMD
        je .sk70                ; (no position needed: told apart below)
%else
        je .rdy                 ; -> the drive's status
%endif
        cmp al, 0x14            ; controller diagnostic -> EXECUTE DEVICE DIAGNOSTIC
        je .diag
%ifndef NO_F1_13H09
        cmp al, 0x09            ; M12 (G12): initialise drive parameters -> the INT 41h/46h table must still describe the geometry Atlas gave; drive ready
        je .p09
        cmp al, 0x05            ; F1: format track / bad track / drive on an ATA disk: not supported, status 0Ch (unsupported track or invalid media), CF set
        je .unsup
        cmp al, 0x06
        je .unsup
        cmp al, 0x07
        je .unsup
%endif
%ifndef M19_NO_DISK4
.hdnone: cmp byte [bp+15], 0x15 ; M19 F-DISK-4: a fixed-disk number with no disk behind it. AH=15h answers AH = 00h (no such drive), CF clear, as the
        jne .bad                ; diskette path does (.flnone): probes count drives with it. 40:74 is left alone, as AH=15h on a present disk leaves it
        mov byte [bp+15], 0
        mov byte [bp+6], 0
        jmp .out
%endif
.bad:   mov ah, 0x01
        jmp .fail
%ifndef M17_NO_STOR1
.reset0: push ax                ; M17 B2-02: the diskette reset runs first through the diskette path (drive 0 of the real drives, fd_reset resets the controller);
        push dx                 ; its status is discarded, the fixed-disk reset below answers. No floppy fitted: .realf fails or succeeds, either way ignored.
        xor ax, ax
        xor dx, dx
        pushf
        call 0xF000:int13.realf
        pop dx
        pop ax
%endif
.reset: call hd_reset           ; M12 (G12): AH=00h / 0Dh: reset the channel once (SRST), both units must come back
        jc .fail
        jmp .ok
.rdy:   call hd_ready
        jc .fail
        jmp .ok
.seek:
%ifdef HD_SMALL
        push es                 ; chs2lba wants DS on the block
        pop ds
%endif
        call chs2lba            ; CHS must lie inside the geometry given; else 40h seek failed (AT status)
        mov ah, 0x40
%ifndef BUG_SEEK_RANGE
        jc .fail
%endif
.sk70:  call hd_ready           ; SI:DI = the position (AH=0Ch, 47h)
        jc .fail
%ifndef HD_SEEKCMD
        jmp .ok
%else
%ifdef M19_NO_ENTRYSEG
        PDS                     ; (.ok and .fail load DS again)
%else
        push es
        pop ds
%endif
        call hd_seek            ; CF set: AH = the reason, as for a transfer
        jmp .res
%endif
.diag:  call hd_diag
        jc .fail
        jmp .ok
.p09:   call hd_ready
        jc .fail
%ifndef M14_NO_A15
        PV mov bl, [HD_CUR]     ; M14 A15: a CHS-mode unit is given its geometry again (91h); refused: 07h
        xor bh, bh
        PV mov al, [bx + PH_HDS]
        test al, al
        jz .p9l
        PV mov ah, [bx + PH_SPT]
        call hd_idp
        jc .e07
.p9l:
%endif
        xor bx, bx
        mov es, bx
        mov bx, 0x41 * 4
        cmp byte [bp+10], 0x80
        je .t09
        mov bx, 0x46 * 4
.t09:   les di, [es:bx]         ; the drive-parameter table the caller (or an option ROM) left at INT 41h / 46h
        mov ax, [es:di]
        PV cmp ax, [GW_CYL]
        jne .e07
        mov al, [es:di+2]
        xor ah, ah
        PV cmp ax, [GW_HDS]
        jne .e07
        mov al, [es:di+0x0E]
        PV cmp al, [GW_SPT]
        je .ok
.e07:   mov ah, 0x07            ; drive parameter activity failed
        jmp .fail
.x47:   mov ds, [bp+18]         ; EDD 1.1 extended seek: packet size, LBA28 inside the capacity, then the drive's status
        mov si, [bp+2]
        cmp byte [si], 0x10
        jb .bad
        cmp word [si+12], 0
        jne .bad
        cmp word [si+14], 0
        jne .bad
        mov ax, [si+8]
        mov dx, [si+10]
        mov bx, 0x40
        mov ds, bx
        PV cmp dx, [GW_TOTHI]
        ja .e47
        jb .s47
        PV cmp ax, [GW_TOTLO]
        jae .e47
.s47:
%ifdef HD_SEEKCMD
        xchg di, ax             ; SI:DI = the LBA
        mov si, dx
        jmp .sk70
%else
        call hd_ready
        jc .fail
        jmp .ok
%endif
.e47:
%ifdef BUG_SEEK04
        mov ah, 0x04            ; RED (D60 Q3 audit): the pre-audit status, sector not found
%else
        mov ah, 0x40            ; D60 Q3: a seek to an LBA the disk does not have is a SEEK failure (40h), the same operation and the same status as AH=0Ch out of range
%endif
        jmp .fail
.unsup: mov ah, 0x0C
%ifdef M19_BASEMEM
%ifndef M19_NO_EARLYUNSUP
        jmp .fail0              ; M19 (SAFEHW S4): the refusal's own exit, with no block access
%else
        jmp .fail               ; M19_NO_EARLYUNSUP: hd_sel ran before this refusal and moved HD_CUR, so the exit must reset it (.fail0 would not)
%endif
%else
        jmp .fail
%endif
.getst: mov al, [0x74]
        mov [bp+15], al
        mov byte [bp+6], 0
        jmp .out
.read:  xor dl, dl
        jmp .chs
.write:
%ifdef SET97_ON
        test byte [es:HD_OPT], HO_BSW   ; 0.96: the boot sector write warning. ES = the private block
        jnz .wbs
.wb1:
%endif
        mov dl, 1
        jmp .chs
.verify: mov dl, 2
.chs:   mov al, [bp+14]         ; count
        or al, al
        jz .bad
%ifndef M14_NO_A15
        cmp al, 128             ; M14 A15 (decision 13): above 128 sectors 09h; 128 only from a normalised offset of 0 (the transfer must fit the
        ja .e09                 ; segment after ES:BX is normalised, IBM's rule); a verify moves no data and has no segment to fit
        jb .cnt
        cmp dl, 2
        je .cnt
        test byte [bp+8], 0x0F
        jnz .e09
.cnt:
%endif
        push dx                 ; DL = mode; chs2lba clobbers DX and CX
%ifdef HD_SMALL
        push es                 ; DS = the block for chs2lba and xfer
        pop ds
%endif
        call chs2lba            ; SI:DI
        pop dx
%ifdef BUG_CHS_XOR
        jnc .cx                 ; (the refused call reaches xfer as sector 0, as it did while SI:DI still were the caller's here)
        xor si, si
        xor di, di
.cx:
        mov cl, [bp+14]         ; RED (D64 d): the pre-D60 order, XOR cleared the carry chs2lba returned: an out-of-geometry CHS was never rejected
        xor ch, ch
        jc .bad2
%else
%ifndef M14_NO_A15
        jc .lb2
%else
        jc .bad2                ; D64 d: a CHS outside the geometry is refused BEFORE any ATA command (the old order cleared this carry with the XOR below it)
%endif
        mov cl, [bp+14]         ; count (reload)
        xor ch, ch
%endif
        mov bx, [bp+8]
        mov es, [bp+16]
        call xfer
%ifndef M14_NO_A15
        jnc .ok
        cmp dl, 2
        je .rsv
%ifndef BUG_A15_ALKEEP
        sub [bp+14], cl         ; M14 A15 (decision 14): AH=02h/03h return AL = the sectors done (xfer leaves CX = the sectors not done)
%endif
.rsv:   stc
%endif
.res:   jc .rsn
        jmp .ok
%ifndef M14_NO_A15
.lb2:   cmp dl, 2               ; refused before any command: 0 sectors done (AH=02h/03h)
        je .bad2
        mov byte [bp+14], 0
        jmp .bad2
.e09:
%ifndef M19_NO_DISK7
        cmp dl, 2               ; rc1 DISK-7: refused before any command: AH=02h/03h return AL = 0 sectors done, as .lb2 does (a verify keeps its AL)
        je .e9v
        mov byte [bp+14], 0
.e9v:
%endif
        mov ah, 0x09            ; data boundary error
        jmp .fail
%endif
.bad2:  mov ah, 0x04            ; sector not found
        jmp .fail
.rsn:   cmp ah, M3A_RSN_TIMEOUT ; M12 (G12): a transfer that timed out gets a real recovery: reset the channel once (the status stays 80h)
        jne .rs1
        push ax
        call hd_reset
        pop ax
.rs1:   call map_reason
        jmp .fail
.x42:   xor dl, dl
        jmp .ext
.x43:
%ifdef SET97_ON
%ifndef BUG_BSW_NOEDD           ; RED fixture: AH=43h is not looked at
        test byte [es:HD_OPT], HO_BSW
        jnz .xbs
%endif
.xb1:
%endif
        mov dl, 1
        jmp .ext
.xvfy:  mov dl, 2
.ext:
%ifndef M14_NO_A16
        call edd_pkt            ; M14 A16: the packet is checked before anything else (01h, packet untouched); a count of 0 is a success with no I/O
        jc .fail
        jz .ok
%endif
        mov ds, [bp+18]         ; caller DS:SI -> disk address packet
        mov si, [bp+2]
        mov cx, [si+2]
        mov bx, [si+4]
        mov ax, [si+6]
        mov es, ax
        mov di, [si+8]
        mov ax, [si+10]
        cmp word [si+12], 0
        jne .bad
        cmp word [si+14], 0
        jne .bad
        cmp ax, 0x1000          ; LBA28 only
%ifdef M14_NO_A16
        jae .bad2
%else
        jae .x04
%endif
        mov si, ax
%ifdef HD_SMALL
        PDS
%endif
        call xfer
%ifndef M14_NO_A16
        call edd_back           ; A16: the count word := the sectors done, success or not (xfer leaves CX = the sectors not done)
%endif
        jc .rsn
        jmp .ok
%ifndef M14_NO_A16
.x04:   call edd_zero           ; A16: refused on range before any command: 0 sectors done
        jmp .bad2
%endif
.x41:   cmp word [bp+8], 0x55AA
        jne .bad
        mov word [bp+8], 0xAA55
        mov byte [bp+15], 0x21
        mov word [bp+12], 1     ; extended access supported
        mov byte [bp+6], 0
        jmp .out
.x48:   mov es, [bp+18]
        mov di, [bp+2]
%ifdef M14_NO_A16
        mov ax, 0x1A
%else
        call edd_sz             ; A16: the caller's size word decides: below 26 01h and nothing written, 26-29 gives 26 bytes, 30 or more gives 30
        jc .fail
        mov ax, dx
%endif
        cld
        stosw
%ifdef M14_NO_A16
        mov ax, 2               ; CHS fields valid
%else
        mov ax, 3               ; CHS fields valid, and DMA boundary errors are handled here (PIO: there are none to report)
%endif
        stosw
        PV mov ax, [GW_CYL]
        stosw
        xor ax, ax
        stosw
        PV mov ax, [GW_HDS]
        stosw
        xor ax, ax
        stosw
        PV mov al, [GW_SPT]
        xor ah, ah
        stosw
        xor ax, ax
        stosw
        PV mov ax, [GW_TOTLO]
        stosw
        PV mov ax, [GW_TOTHI]
        stosw
        xor ax, ax
        stosw
        stosw
        mov ax, 512
        stosw
%ifndef M14_NO_A16
        call edd_dpte
%endif
        jmp .ok
.params: HDV mov ax, [HDO GW_CYL]
        dec ax
        mov [bp+13], al         ; CH
        mov cl, ah
        shl cl, 6
        HDV or cl, [HDO GW_SPT]
        mov [bp+12], cl         ; CL
        HDV mov ax, [HDO GW_HDS]
        dec al
        mov [bp+11], al         ; DH
        mov al, [0x75]
        mov [bp+10], al         ; DL = drive count (HD + Zip)
        jmp .ok
.type:  mov byte [bp+15], 3
        HDV mov ax, [HDO GW_TOTHI]
        mov [bp+12], ax         ; CX:DX = sectors
        HDV mov ax, [HDO GW_TOTLO]
        mov [bp+10], ax
        mov byte [bp+6], 0
        jmp .out
.ok:
        mov bx, 0x40
        mov ds, bx
        mov byte [bp+15], 0
        mov byte [0x74], 0
        mov byte [bp+6], 0
        jmp .out
.fail:  mov bx, 0x40
        mov ds, bx
        mov [bp+15], ah
        mov [0x74], ah
        mov byte [bp+6], 1
.out:
%ifndef M18_NO_FD13
%ifdef HD_SMALL
        cmp byte [bp+7], 0      ; hd_sel left the unit here (mf_int: not 0). Unit 0: HD_CUR is 0 already. A call that never reached hd_sel has any value here
        je .out2                ; and HD_CUR at rest, so both ways are right for it
%endif
%ifndef BUG_FD13_KEEPCUR        ; RED fixture: HD_CUR left on the unit of the last call (an ATAPI call after a secondary disk's waits on the wrong channel)
        PV mov byte [HD_CUR], 0 ; M18 FD-13: at rest the ATA layer addresses the primary (atapi.inc shares its settle and wait)
%endif
%endif
.out2:
        shr byte [bp+6], 1      ; CF := 0/1, survives popa and the pops
        popa
        pop es
        pop ds
        retf 2
%ifdef SET97_ON
; 0.96, the warning is on. A range holds sector 0 only if it starts there. A call that is refused anyway (a count of 0 or too high, a bad packet) goes on without a question
.wbs:
%ifdef BUG_BSW_CYL              ; RED fixture: bits 7-6 of CL, the cylinder's high bits, left out
        mov ax, [bp+12]
        and al, 0x3F
        cmp ax, 1
%else
        cmp word [bp+12], 1     ; cylinder 0, sector 1
%endif
        jne .wb1
        cmp byte [bp+11], 0     ; head 0
        jne .wb1
        mov al, [bp+14]
%ifdef BUG_BSW_ONE              ; RED fixture: only a write of exactly one sector
        cmp al, 1
        jne .wb1
%endif
        dec al
        js .wb1                 ; 0, or more than 128
        call bs_ask
        jnc .wb1
        mov byte [bp+14], 0     ; no sector done
.wb3:   mov ah, 0x03            ; write protected
        jmp .fail
.xbs:   push ds
        mov ds, [bp+18]
        mov si, [bp+2]
        mov ax, [si+8]
        or ax, [si+10]
        or ax, [si+12]
        or ax, [si+14]
        pop ds
        jnz .xb1                ; not sector 0
        call edd_pkt
        jbe .xb1                ; refused (CF), or nothing to do (ZF)
        call bs_ask
        jnc .xb1
        call edd_zero
        jmp short .wb3
%endif
%ifdef M19_BASEMEM
.fail0: mov bx, 0x40            ; M19 (SAFEHW S4): .fail and .out for the 05h-07h refusal, without HD_CUR := 0: hd_sel never ran, so HD_CUR is as at rest
        mov ds, bx
        mov [bp+15], ah
        mov [0x74], ah
        mov byte [bp+6], 1
%ifdef HD_SMALL
        jmp .out2
%else
        shr byte [bp+6], 1
        popa
        pop es
        pop ds
        retf 2
%endif
%endif

; CH/CL/DH from the frame -> SI:DI = LBA, CF set if outside the translated geometry. HD_SMALL: DS = the private block on entry (every caller has it).
chs2lba:
%ifndef HD_SMALL
        ONCE
%endif
        mov cl, [bp+12]
        mov ch, [bp+13]
        mov dh, [bp+11]
        mov al, cl
        and ax, 0x3F
        jz .bad
        PVD cmp al, [GW_SPT]
        ja .bad
        dec ax
        push ax                 ; S-1
        mov al, ch
        mov ah, cl
        shr ah, 6               ; AX = C
        PVD cmp ax, [GW_CYL]
        jae .badp
        PVD mul word [GW_HDS]      ; DX:AX = C*heads
        xor bx, bx
        mov bl, [bp+11]         ; DH (reload: MUL clobbered DX)
%ifdef BUG_A15_DHMASK
        and bl, 0x0F            ; RED (A15 R7): the head masked to 4 bits instead of refused
%else
        PVD cmp bx, [GW_HDS]
        jae .badp
%endif
        add ax, bx
        adc dx, 0
        mov si, dx
        xor cx, cx
        PVD mov cl, [GW_SPT]
        mul cx                  ; (low) * spt
        mov di, ax
        mov bx, dx
        mov ax, si
        mul cx
        add ax, bx
        mov si, ax
        pop ax
        add di, ax
        adc si, 0
        clc
        ret
.badp:  pop ax
.bad:   stc
        ret

%ifndef M19_NO_HMA
; rc1 R-1 (release-blocking, owner 2026-12-13): bufchk, the one rule for every transfer that stores into the caller's buffer (INT 13h fixed disk and ATAPI/Zip
; here, the emulated floppy in eltorito.inc, the diskette DMA in floppy.inc). ES:BX = the buffer, CX = its length in 512-byte units (0 is fine).
; CF clear: the buffer lies below 100000h, or it lies in the HMA (it ends at or below 10FFF0h, i.e. FFFF:FFFF is not passed) AND address bit 20 is open
; (a20_test: a read-only compare, and a write only when the two words match). CF set: the buffer passes 10FFEFh (no segment:offset names the rest), or it
; reaches 100000h with the gate shut (on a 286 the address would wrap to low memory, the caller's buffer would be the vector table: Atlas does not guess
; and does not write there). The caller answers AH=09h (data boundary error), AL=0, and has written nothing. Keeps every register.
bufchk:
        push ax
        push dx
        push bx
        push cx
        mov ax, es
        mov dx, ax
        shr dx, 12
        shl ax, 4
        add ax, bx
        adc dx, 0               ; DX:AX = the first linear address
        mov bx, cx
        shl bx, 9
        shr cx, 7
        add ax, bx
        adc dx, cx              ; DX:AX = one past the last byte
        cmp dx, 0x10
        jb .ok
        ja .bad
        test ax, ax
        jz .ok                  ; exactly 100000h: the last byte is FFFFFh
        cmp ax, 0xFFF1          ; one past the last byte may be 10FFF0h at most
        jae .bad
        pushf
        cli                     ; a20_test wants IF = 0 (it may touch 0000:0000 for two instructions, as 87h and the 8042 helpers do)
        call a20_test
        POPF_I
        test al, al
        jz .bad
.ok:    clc
        jmp short .x
.bad:   stc
.x:     pop cx
        pop bx
        pop dx
        pop ax
        ret
%endif

; DL = 0 read, 1 write, 2 verify. SI:DI = LBA, CX = sectors, ES:BX = buffer. v0.95: one command for a run of up to 127 sectors (one DRQ a sector, as before).
; The buffer is renormalised before each command, so BX < 16 and a run cannot cross the 64 KB segment; a buffer in the HMA keeps a larger BX, and there bufchk
; has bounded the whole request. A drive with no write cache that is sent one sector per command waits about a revolution for each. A run of two or more that
; fails is done again one sector a command from its start, so the sectors done, the status and the buffer before the bad sector are what they were.
; M19_NO_MULTI: one command a sector. HD_SMALL: DS = the private block on entry.
xfer:
%ifndef HD_SMALL
        ONCE
%endif
%ifndef BUG_NORANGE
        push si                 ; D64 d: LBA + count must not pass the end of THIS disk: refused before any ATA command (AH=04h through map_reason), the read/write
        push di                 ; that straddles the end is not issued sector by sector until the drive objects
        add di, cx
        adc si, 0
%ifdef HD_SMALL
        cmp si, [GW_TOTHI]
        jne .rc
        cmp di, [GW_TOTLO]
.rc:    pop di                  ; (the flags of the word that decided)
        pop si
        jbe .rok
%else
        PVD cmp si, [GW_TOTHI]
        ja .range
        jb .inr
        PVD cmp di, [GW_TOTLO]
        ja .range
.inr:   pop di
        pop si
        jmp .rok
.range: pop di
        pop si
%endif
        mov ax, (M3A_RSN_ERR << 8) | 0x10      ; ERR with IDNF in the error register -> 04h
        stc
        ret
.rok:
%endif
        jcxz .done
%ifndef M19_NO_HMA
        cmp dl, 2               ; a verify stores nothing: its ES:BX is not a buffer (DOS passes whatever it has)
        je .bc
%ifdef HD_SMALL
        mov ax, es              ; below E000h it plainly ends below 100000h: ES * 16 + FFFFh and at most 128 sectors (AH=02h-04h and the packet both say so)
        cmp ah, 0xE0
%ifndef BUG_SMALL_HIBUF         ; RED fixture: no buffer is checked at all
        jb .bc
%else
        jmp short .bc
%endif
%endif
        call bufchk             ; rc1 R-1: the whole buffer is checked before any command: AH=09h, CF, nothing written, CX = all the sectors not done
        jnc .bc
        mov ah, 0x09
        stc
        ret
.bc:
%endif
%ifndef M19_NO_MULTI
        mov dh, 127             ; the most sectors one command takes; 1 after a run has failed
%endif
.lp:    mov ax, bx
        shr ax, 4
        push dx
        mov dx, es
        add dx, ax
%ifndef M19_NO_HMA
        jnc .nrm                ; rc1 R-1: ES + BX>>4 passes FFFFh: the sector lies at or above 100000h (a buffer in the HMA, A20 open) and no segment names
        inc dx                  ; it; the 16-bit add used to wrap to 0000h and the sector went into the vector table, the call said success. bufchk (above) has
        shl dx, 4               ; shown the whole request fits below 10FFF0h, so ES := FFFFh and BX := linear - FFFF0h = (ES + BX>>4 - 0FFFFh) * 16 + BX mod 16
        and bx, 0x000F
        or bx, dx
        mov dx, 0xFFFF
        mov es, dx
        pop dx
        jmp short .go
.nrm:
%endif
        mov es, dx
        pop dx
        and bx, 0x000F
.go:
%ifdef M19_NO_MULTI
        mov al, 1
%else
        mov al, cl              ; AL = this run: the sectors left, DH at most
        cmp al, dh
        jbe .n
        mov al, dh
.n:
%ifdef M14_NO_A16
        or ch, ch               ; without the A16 packet checks a count can pass 255
        jz .n2
        mov al, dh
.n2:
%endif
        push ax
%ifdef BUG_XFER_SHORT           ; RED fixture: a run of two or more is moved one sector short and reported whole
        cmp al, 1
        je .bs
        dec al
.bs:
%endif
%endif
        test dl, dl
        jz .r
        cmp dl, 1
        je .w
        call m3a_ata_verify
        jmp .c
.r:     call m3a_ata_read
        jmp .c
.w:     call m3a_ata_write
.c:
        jc .f
%ifdef M19_NO_MULTI
        add di, 1
        adc si, 0
        add bx, 512
        loop .lp
%else
        pop ax
        cbw                     ; AX = the run (127 at most)
        add di, ax
        adc si, 0
%ifndef BUG_MULTI_NOADV
        add bh, al              ; BX += run * 512
        add bh, al
%endif
        sub cx, ax
        jnz .lp
%endif
.done:
        xor ah, ah
        clc
        ret
.f:
%ifndef M19_NO_MULTI
        add sp, 2
%ifndef BUG_MULTI_NOREDO
        cmp cx, 1               ; one sector: it was not a run
        je .e
        shr dh, 6               ; 127 -> 1: again, one at a time; 1 -> 0: that was already the one-at-a-time pass
        jz .e
        cmp ah, M3A_RSN_ERR     ; the drive ended the command itself (ERR): it takes the next one
%ifdef HD_MUL
        jne .rs
%ifndef BUG_MULT_NORESEND       ; RED fixture: block mode switched off by another program stays off
        call hd_multch          ; 0.96: it may have refused C4h/C5h because another program changed the block size: give it ours again, for the next call
%endif
        jmp .lp
.rs:
%else
        je .lp
%endif
%ifndef BUG_MULTI_NORESET
        push ax                 ; a run that stalled: the drive may still be in its data phase, where it takes no command. Reset first (hd_reset sends a
        push dx                 ; CHS disk its geometry again). It did not come back: no redo, so a dead drive is not waited for twice more
        call hd_reset
        pop dx
        pop ax
        jc .e
%endif
        jmp .lp
.e:
%endif
%endif
        stc
        ret

%ifndef M14_NO_A16
; M14 A16 (EDD 42h-44h and 48h, shared by the ATA fixed disks here and the ATAPI devices in atapi.inc). Frame as in int13 .hd (BP).
; edd_pkt: the caller's packet (DS:SI of the frame) before any device action. 01h (CF, AH) for: a packet shorter than 16 bytes; a block count word
; above 127 (so a nonzero byte 3 is refused too, never read as a small count); the buffer FFFF:FFFF (the flat-pointer form, which is not served);
; AH=43h with AL 2 or more. A refused packet is left as it was. Otherwise CF clear, CX = the count, ZF set when it is 0. Clobbers AX, CX.
edd_pkt:
        push ds
        push si
        mov ds, [bp+18]
        mov si, [bp+2]
        cmp byte [si], 0x10
        jb .bad
        mov cx, [si+2]
%ifdef BUG_A16_BYTECOUNT
        xor ch, ch              ; RED (A16, decision 15): the count read as a byte, so 0100h passes as 0
%endif
        cmp cx, 0x7F
        ja .bad
        mov ax, [si+4]
        and ax, [si+6]
        inc ax                  ; FFFF:FFFF -> 0
        jz .bad
        cmp byte [bp+15], 0x43
        jne .ok
        cmp byte [bp+14], 2
        jae .bad
.ok:    test cx, cx             ; (CF clear)
        jmp .x
.bad:   mov ah, 0x01
        stc
.x:     pop si
        pop ds
        ret

; edd_back: the packet's count word := its request minus CX (the sectors NOT done); edd_zero: := 0. AX and the flags are kept for the caller's exit.
edd_zero:
        pushf
        push ds
        push si
        mov ds, [bp+18]
        mov si, [bp+2]
        mov word [si+2], 0
        jmp edd_back.x
edd_back:
        pushf
        push ds
        push si
        mov ds, [bp+18]
        mov si, [bp+2]
        sub [si+2], cx
.x:     pop si
        pop ds
        POPF_I
        ret

; edd_sz: AH=48h, ES:DI = the caller's buffer. DX = the bytes to return: 26 for a size word of 26-29, 30 for 30 or more (never more, whatever the
; caller offers). Below 26: CF, AH = 01h, and nothing is written. edd_dpte: after the first 26 bytes (ES:DI at offset 26), a 30-byte answer ends
; with the device parameter table pointer FFFF:FFFF (no table). Clobbers DX (edd_sz), AX (edd_dpte).
edd_sz: mov dx, [es:di]
        cmp dx, 26
        jb .bad
        cmp dx, 30
        mov dx, 26
        jb .r
        mov dx, 30
.r:     clc
        ret
.bad:   mov ah, 0x01
        stc
        ret
edd_dpte:
        cmp dx, 30
        jne .r
        mov ax, 0xFFFF
        stosw
        stosw
.r:     ret
%endif

%ifndef M14_NO_A15
; M14 A15: hd_tf -- the task file of a data command for the unit HD_CUR (CL = count, SI:DI = LBA). An LBA unit gets LBA28 under E0h/F0h as
; before; a CHS unit (PH_HDS nonzero) gets the PHYSICAL address of that LBA: sector = LBA mod S + 1, head = (LBA / S) mod H, cylinder =
; LBA / (S x H), select A0h/B0h plus the head, bit 6 clear. This is the last step of the one mapping layer (INT 13h CHS -> LBA by the logical
; geometry in chs2lba, then LBA -> physical CHS here), so the head that reaches 1F6h always comes from a division by the drive's own head
; count and never from the caller's DH. Two divisions per command (one sector per command in xfer); the cost is small beside 256 word reads.
; Clobbers AX, DX.
hd_tf:  ATPD SECCNT
        mov al, cl
        out dx, al
        push bx
        push cx
        push si
        PVD mov bl, [HD_CUR]
        xor bh, bh
        PVD mov ch, [bx + PH_HDS]
        test ch, ch
        jnz .chs
        mov ax, di
%ifdef HD_SMALL
        inc dx                  ; 1F2h -> 1F3h
%else
        ATPD LBA0
%endif
        out dx, al
        mov al, ah
        inc dx
        out dx, al
        mov ax, si
        inc dx
        out dx, al
%ifdef HD_SMALL
        and ah, 0x0F            ; a unit without PH_HDS is an LBA disk by now (hd_unit), so bit 6 needs no second look at HD_ST
%ifndef BUG_A15_NOBIT6
        or ah, 0x40
%endif
        mov cl, ah
        jmp short .sel
%else
        mov al, ah
        and al, 0x0F
        mov ah, al
        call DEVSEL_BODY
        or al, ah
        jmp .dh
%endif
%ifdef M19_NO_ENTRYSEG
.chs:   PV mov cl, [bx + PH_SPT]
%else
.chs:   PVD mov cl, [bx + PH_SPT]
%endif
        mov bl, ch              ; BL = H
        xor ch, ch              ; CX = S
        mov ax, si              ; SI:DI / S, in two steps (the track number can pass 16 bits)
        xor dx, dx
        div cx
        mov si, ax
        mov ax, di
        div cx                  ; SI:AX = track, DX = sector - 1
        inc dx
        push dx
        mov cl, bl              ; CX = H
        mov dx, si
        div cx                  ; AX = cylinder (below 16384: the request was range-checked first), DX = head (below H, so below 16)
        mov bx, ax
        mov cl, dl              ; CL = head
        pop ax                  ; AL = sector
        ATPD LBA0
        out dx, al
        mov al, bl              ; cylinder low
        inc dx
        out dx, al
        mov al, bh              ; cylinder high
        inc dx
        out dx, al
.sel:   PVD mov al, [HD_CUR]     ; select: A0h | unit << 4 | head
%ifdef HD_SMALL
%ifdef BUG_UNIT0
        xor al, al              ; RED (M12): every command goes to the master
%endif
%endif
        shl al, 4
        or al, 0xA0
        or al, cl
%ifdef HD_SMALL
        inc dx                  ; 1F5h -> 1F6h, both ways here
%elifdef M19_NO_ENTRYSEG
.dh:    ATP DRVHEAD
%else
.dh:    ATPD DRVHEAD
%endif
        out dx, al
        pop si
        pop cx
        pop bx
        ret

; M14 A15: hd_idp -- INITIALIZE DEVICE PARAMETERS (91h) for a CHS-mode unit: BL = unit (0/1), AL = physical heads, AH = physical sectors per
; track. Select A0h/B0h with heads - 1 in the low nibble, BSY clear, the count register = sectors, 91h, BSY clear again. CF set: the drive refused
; it (ERR) or did not finish within the run-time bound. A real CHS drive forgets this on every reset and power loss, so it is sent after IDENTIFY,
; after every SRST (hd_reset: AH=00h/0Dh and the timeout recovery) and at AH=09h. Clobbers AX, DX.
%ifdef HD_MUL
hd_idp: push cx
        mov cx, ax
        mov al, bl
        shl al, 4
        or al, 0xA0
        dec cl
        or al, cl               ; heads - 1
        mov cl, 0x91
        call hd_ncmd
        pop cx
        ret
; 0.96: hd_ncmd -- a command without data: AL = drive/head, CL = the command (C6h, 0.96 EFh with 82h, else 91h is sent: nothing else can be), CH = the count register. CF set: refused (ERR) or not finished in time. Clobbers AX, DX.
hd_ncmd:
        ATP DRVHEAD
        out dx, al
        call .w                 ; BSY clear before the command; a stale ERR is the previous command's
        jnc .go
        cmp ah, M3A_RSN_ERR
        jne .f
.go:    ATP SECCNT
        mov al, ch
        out dx, al
        cmp cl, M3A_CMD_SETMUL
        je .mul
%ifdef SET97_ON
        cmp cl, M3A_CMD_SETFEA
        je .fea
%endif
        ATP CMD
        mov al, 0x91
        out dx, al
        jmp short .sent
%ifdef SET97_ON
.fea:   ATP ERROR               ; (written, this port is the Features register)
        mov al, 0x82            ; "disable write cache", the one subcommand there is here
        out dx, al
        ATP CMD
        mov al, M3A_CMD_SETFEA
        out dx, al
        jmp short .sent
%endif
.mul:   ATP CMD
        mov al, M3A_CMD_SETMUL
        out dx, al
.sent:
        call .w                 ; ERR (ABRT) = refused
        jc .f
        ATP STATUS              ; end of the command
        in al, dx
        clc
        ret
.f:     stc
        ret
.w:     call m3a_ata_settle
        xor ah, ah
        jmp m3a_ata_wait
%else
hd_idp: push cx
        mov cx, ax
        mov al, bl
        shl al, 4
        or al, 0xA0
        dec cl
        or al, cl               ; heads - 1
        ATP DRVHEAD
        out dx, al
        call m3a_ata_settle
        xor ah, ah
        call m3a_ata_wait       ; BSY clear before the command; a stale ERR is the previous command's
        jnc .go
        cmp ah, M3A_RSN_ERR
        jne .f
.go:    ATP SECCNT
        mov al, ch
        out dx, al
        ATP CMD
        mov al, 0x91
        out dx, al
        call m3a_ata_settle
        xor ah, ah
        call m3a_ata_wait       ; ERR (ABRT) = refused
        jc .f
        ATP STATUS              ; end of the command
        in al, dx
        clc
        jmp .x
.f:     stc
.x:     pop cx
        ret
%endif
%endif

%ifdef HD_MUL
; 0.96: hd_mult -- SET MULTIPLE MODE (C6h) for unit BL with the block size HD_BLK holds (0 or 1: nothing is sent). A drive that refuses it, or does not finish,
; gets HD_BLK = 0 and is served one sector per DRQ as before: never an error for the caller. The setting is in the drive and a reset clears it, so it is sent
; after IDENTIFY, after every SRST (hd_reset) and after EXECUTE DEVICE DIAGNOSTIC. Leaves unit BL selected. Preserves all registers.
; hd_multch -- the same for both units of the channel HD_CUR is on.
hd_multch:
        push bx
        PV mov bl, [HD_CUR]
        and bl, 2
        call hd_mult
        inc bx
        call hd_mult
        pop bx
        ret
hd_mult:
        pusha
        xor bh, bh
        PV mov ch, [bx + HD_BLK]
        cmp ch, 2
        jb .x
        mov al, bl
        shl al, 4
        or al, 0xA0
        mov cl, M3A_CMD_SETMUL
        call hd_ncmd
        jnc .x
        PV mov byte [bx + HD_BLK], 0
.x:     popa
        ret
%endif

%ifdef SET97_ON
; 0.96: hd_wcoff -- the write cache of unit BL off (SET FEATURES EFh, 82h), if its HD_OPT bit says so and the disk is in use. A drive that refuses it, or does not
; finish, loses the bit: it is asked once and never an error for the caller. A reset can turn the cache on again, so this is sent after every SRST (hd_reset) and after
; EXECUTE DEVICE DIAGNOSTIC, and by set97_post for the first time. Leaves unit BL selected. Preserves all registers. hd_wcch -- both units of the channel HD_CUR is on.
hd_wcch:
        push bx
        PV mov bl, [HD_CUR]
        and bl, 2
        call hd_wcoff
        inc bx
        call hd_wcoff
        pop bx
        ret
hd_wcoff:
%ifndef BUG_WC_EARLY            ; RED fixture: a reset before set97_post sends it whatever the setting is
        PV test byte [HD_OPT], HO_WCO
        jz .r
%endif
        pusha
        xor bh, bh
        mov cl, bl
        mov ah, 1
        shl ah, cl
        PV test [HD_OPT], ah
        jz .x
        PV cmp byte [bx + HD_ST], 1
        jne .x
        push ax
        mov al, bl
        shl al, 4
        or al, 0xA0
        mov cx, M3A_CMD_SETFEA
        call hd_ncmd
        pop ax
%ifndef BUG_WC_AGAIN            ; RED fixture: a drive that refuses is asked after every reset
        jnc .x
        not ah
        PV and [HD_OPT], ah
%endif
.x:     popa
.r:     ret
%endif

map_reason:                     ; AH = M3A_RSN_*, AL = ATA error reg (for ERR) -> AH = INT 13h status
%ifndef M19_NO_HMA
        cmp ah, 0x09            ; rc1 R-1: xfer's own 09h (data boundary error) is already an INT 13h status
        jne .nb9
        ret
.nb9:
%endif
%ifdef M14_NO_G5
        cmp ah, M3A_RSN_NODRIVE
        je .nd
        cmp ah, M3A_RSN_TIMEOUT
        je .to
        cmp ah, M3A_RSN_ERR
        je .er
        cmp ah, M3A_RSN_BADCOUNT
        je .bc
        cmp ah, M3A_RSN_ABORT
        je .bc
        mov ah, 0x20
        ret
.nd:    mov ah, 0xAA
        ret
.to:    mov ah, 0x80
        ret
.bc:    mov ah, 0x01
        ret
.er:    test al, 0x10           ; IDNF
        mov ah, 0x04
        jnz .x
        mov ah, 0x20
.x:     ret
%else
        cmp ah, M3A_RSN_NODRIVE
        je .nd
        cmp ah, M3A_RSN_TIMEOUT
        je .to
        cmp ah, M3A_RSN_ERR
        je .er
        cmp ah, M3A_RSN_BADCOUNT
        je .bc
        cmp ah, M3A_RSN_ABORT
        je .abrt
        mov ah, 0x20
        ret
.nd:    mov ah, 0xAA
        ret
.to:    mov ah, 0x80
        ret
.bc:    mov ah, 0x01
        ret
; M14 (A4, P4-1): the Error register to an AT status. The bits are scanned highest first, so with several set the highest mapped one wins (BBK, UNC, IDNF, ABRT,
; TK0NF, AMNF; the order is Atlas's own pick, pinned by tests/test_m14_g5.py). Bits 5 and 3 have no AT code and fall to 20h as before.
%ifdef BUG_G5_LOWFIRST          ; RED fixture (A4): the scan runs lowest bit first (the order of one prior-art implementation), not highest first
.er:    mov ah, 0x02
        test al, 0x01
        jnz .x
        mov ah, 0x40
        test al, 0x02
        jnz .x
        test al, M3A_ERR_ABRT
        jnz .abrt
        mov ah, 0x04
        test al, 0x10
        jnz .x
        mov ah, 0x10
        test al, 0x40
        jnz .x
        mov ah, 0x0A
        test al, 0x80
        jnz .x
        mov ah, 0x20
        ret
%else
.er:    mov ah, 0x0A            ; BBK, bad block (bit 7)
        test al, 0x80
        jnz .x
        mov ah, 0x10            ; UNC, uncorrectable data (bit 6)
        test al, 0x40
        jnz .x
        mov ah, 0x04            ; IDNF (bit 4)
        test al, 0x10
        jnz .x
        test al, M3A_ERR_ABRT   ; ABRT (bit 2): decoded from the status register below
        jnz .abrt
        mov ah, 0x40            ; TK0NF (bit 1)
        test al, 0x02
        jnz .x
        mov ah, 0x02            ; AMNF (bit 0)
        test al, 0x01
        jnz .x
        mov ah, 0x20
%endif
.x:     ret
; ABRT (an Error-register ABRT, or the verify path's M3A_RSN_ABORT): DRDY clear gives AAh (not ready) first, then DF gives CCh (write fault), else 01h (bad command).
; The status is read from Alt Status (no interrupt side effect) while the failed unit is still the selected one.
.abrt:  push dx
        ATP STAT
        in al, dx
        pop dx
%ifdef BUG_G5_DF_FIRST          ; RED fixture (A4): DF is tested before DRDY (the IBM and AMI order)
        mov ah, 0xCC
        test al, M3A_ST_DF
        jnz .x
        mov ah, 0xAA
        test al, M3A_ST_DRDY
        jz .x
%else
        mov ah, 0xAA
        test al, M3A_ST_DRDY
        jz .x
        mov ah, 0xCC
        test al, M3A_ST_DF
        jnz .x
%endif
        mov ah, 0x01
        ret
%endif

%ifdef HD_SEEKCMD
; 0.95: hd_seek -- SEEK to SI:DI, or RECALIBRATE when the frame's AH is 11h, on the unit HD_CUR (selected and ready: hd_ready), and the wait for the heads.
; DS = the private block, BP = int13's frame. CF clear: done, or the drive aborted the command, or DSC did not come in time. CF set: AH = M3A_RSN_*, AL = the
; Error register for ERR, for .rsn (TIMEOUT: BSY stayed set to the end of the run-time bound). STATUS is read at the end, which drops a pending interrupt
; (nIEN is set on these channels). Clobbers AX, CX (CH), DX, SI, DI.
hd_seek:
        cmp byte [bp+15], 0x11  ; (two OUT sites: tools/safehw_scan.py wants each command byte written after its port is loaded)
        jne .sk
        ATPD CMD
        mov al, 0x10            ; RECALIBRATE
        out dx, al
        je .sent                ; always: the flags are still those of the CMP
.sk:    call hd_tf              ; the position, as a read writes it (the sector count is not used by SEEK)
        ATPD CMD
        mov al, 0x70            ; SEEK
        out dx, al
.sent:
        call SETTLE_BODY
        mov si, HD_DSC_WRAPS    ; (DI is not set: at worst the first sample counts one wrap too many)
        mov ch, 0x80            ; 32,513-32,768 polls (CL is left as it is)
.dsc:   mov ah, M3A_ST_DSC
%ifdef BUG_SEEK_NODSC
        xor ah, ah              ; RED fixture: BSY clear taken for the end of the seek
%endif
        call INNER(m3a_ata_wait)
        jnc .done
        cmp ah, M3A_RSN_NODRQ   ; BSY clear, no DSC yet
        jne .bad
        call m3a_pit_charge
        jc .done
%ifdef BUG_SEEK_NOPOLL
        jmp .dsc                ; RED fixture: only the timer bounds the wait
%else
        loop .dsc
%endif
.done:  in al, dx               ; DX is still the command port, so this reads STATUS
        clc
        ret
.bad:   cmp ah, M3A_RSN_ERR
        jne .ret                ; TIMEOUT (2 is below 3: CF is set)
%ifndef BUG_SEEK_ABRT
        test al, M3A_ERR_ABRT   ; a drive or card without the command (obsolete since ATA-7): success
        jnz .done
%endif
        stc
.ret:   ret
%endif

; M12 (G12): hd_ready -- the selected unit (HD_CUR) answers, is not BSY and is DRDY. CF + AH=AAh (drive not ready) otherwise. Clobbers AX, DX.
hd_ready:
        call m3a_ata_present
        jc .nr
        test al, M3A_ST_BSY
        jnz .nr
        test al, M3A_ST_DRDY
        jz .nr
        ret
.nr:    mov ah, 0xAA
        stc
        ret

; hd_srst: pulse the channel's software reset (3F6h bit 2; nIEN kept), then the >= 2 ms settle. Both units reset. Clobbers AX, CX, DX.
hd_srst:
        ATP ALTSTAT
        mov al, 0x06
        out dx, al
        call m3a_ata_settle
%ifdef MFM_ON
        call mf_hold            ; 0.95: >= 10 us asserted, for the WD1006-WAH
%else
        call m3a_ata_settle     ; (>= 5 us asserted)
%endif
        mov al, 0x02
        out dx, al
%ifndef BUG_NOSETTLE
        mov cx, HD_POST_SETTLE  ; ATA: >= 2 ms after SRST negation before the first status read (a counted Alt-Status loop; D62-1 PROVISIONAL)
.st:    in al, dx
        loop .st
%endif
        ret

; M12 (D60 Q4, D51): hd_chreset -- POST's ONE shared reset of the primary channel. SRST (3F6h bit 2) resets BOTH devices at once (and any ATAPI device: a channel
; reset is a channel reset), so it happens ONCE here, never per drive (XTIDE changeset 520). The reset itself is not waited for here: each unit's own bounded wait
; (hd_bwait in hd_unit) is the recovery wait, all of them drawing on the ONE budget set by hd_init, so an absent Device 0 (status 00h: not BSY) costs nothing and
; Device 1 is then selected and classified on its own. A channel that floats high (FFh with either unit selected) has nothing to reset and gets no SRST.
; Clobbers AX, DX.
;
; M14 G1 (D69 item 1: A1 and A2 of the M14 brief; RECONCILIATION decisions 1 and 24). Before any SRST each select (E0h, F0h) is read on Alternate Status and
; sorted into one of three classes. FFh or 7Fh: empty at once. 00h, or BSY together with any of ERR, CORR, DRQ, DF (mask 2Dh): empty only if every task-file
; register 1F1h-1F7h reads that same value (decision 1 keeps this clause; it also keeps an ATAPI device, which idles at 00h with its 14h/EBh signature, out of
; the class) and both values then hold unchanged for HD_FLT_WRAPS PIT wraps (about 1 s); any change, BSY clearing included, ends the watch. Anything else (BSY
; alone, a ready device, a stale ERR beside DRDY) is a device: the SRST and the one 31 s budget below, as before. The channel is empty only when BOTH selects
; are; then there is no SRST, HD_ST = 0 for both units, HD_FLT tells hd_init and atapi_init to probe nothing, and ONE POST line names the value(s) read.
; Pinned limitation: a bus that floats at 80h (BSY alone) is a device by this rule and still costs the full budget. Clobbers AX, BX, CX, DX, SI, DI, BP (hd_init saved them all).
%ifdef M14_NO_G1
%define BUG_G1_M13              ; the group switch: the M13 rule (FFh on both selects is the only empty channel), no window, no POST line
%endif
%ifdef BUG_G1_SHORTWIN
HD_FLT_WRAPS    equ 1           ; RED (g2): a window of one wrap at most (under 27.5 ms, the MR-class few milliseconds)
%else
HD_FLT_WRAPS    equ 37          ; the window: 37 wraps x 27.46 ms = 1.02 s of unchanged values (the first wrap is partial: 0.99-1.02 s)
%endif
HD_FLT_INNER    equ 256         ; re-reads of both selects per pass: 12 port accesses each, 2.8-6.1 ms a pass at 0.92-2.0 us an access, so under one wrap
HD_FLT_OUTER    equ 512         ; dead-PIT backstop: 512 passes are 1.45 s at 0.92 us an access, 3.1 s at 2.0 us
%ifdef M14_NO_A15
HD_SELM equ 0xE0
%else
HD_SELM equ 0xA0            ; M14 A15: the probe selects without bit 6 (a drive without LBA must never see it)
%endif
hd_chreset:
%ifdef BUG_G1_M13
        mov al, HD_SELM        ; M14 A15: A0h (no LBA bit) unless M14_NO_A15
        call .rd
        jne hd_srst             ; something answers as unit 0: reset the channel
        mov al, HD_SELM | 0x10
        call .rd
        jne hd_srst             ; ... or as unit 1 (a slave-only channel)
        ret
.rd:    ATP DRVHEAD
        out dx, al
        call m3a_ata_settle
        ATP STAT
        in al, dx
        cmp al, 0xFF
        ret
%else
        mov al, HD_SELM
        call .cls               ; the master's select: AH = what it reads, AL = 0 empty at once, 1 empty if it holds; CF = a device answers
        jc hd_srst
        mov bh, ah
        mov cl, al
        mov al, HD_SELM | 0x10
        call .cls               ; the slave's select
        jc hd_srst
        mov bl, ah              ; BH, BL = the two values
        or cl, al
        jz .abs                 ; FFh / 7Fh on both selects: no window
        call m3a_pit_read
        mov di, ax
        mov si, HD_FLT_WRAPS
        mov bp, HD_FLT_OUTER
.wo:    mov cx, HD_FLT_INNER
.wi:    mov al, HD_SELM
        call .rd
        cmp al, bh
        jne hd_srst             ; the value moved: something is driving the bus, the D62-1 path
        mov al, HD_SELM | 0x10
        call .rd
        cmp al, bl
        jne hd_srst
        loop .wi
        call m3a_pit_charge
        jc .abs
        dec bp
        jnz .wo
%ifdef M18_NO_FD13
.abs:   PV mov word [HD_ST], 0
        PV mov byte [HD_FLT], 1
%else
.abs:
%ifdef MFM_ON
        call mf_alt             ; 0.95: an MFM controller with its status at 1F7h only? Then it does not come back here but looks again, there
%endif
        PV mov byte [HD_FLT], 1 ; M18 FD-13: (HD_ST is 0 from priv_create; the word write would reach the other channel's units)
        PV test byte [HD_CUR], 2
        jz .abm
        ret                     ; an empty secondary channel (most machines have none) gets no POST line
.abm:
%endif
        mov si, s_flt
        call puts
        mov al, bh
        call print_hex
        cmp bl, bh
        je .one
        mov si, s_fltc
        call puts
        mov al, bl
        call print_hex
.one:   mov si, s_flte
        jmp puts
.cls:   call .rd
        mov ah, al
%ifndef BUG_G1_FFWAIT
        cmp al, 0xFF
        je .now
        cmp al, 0x7F
        je .now
%endif
        test al, al
%ifdef BUG_G1_ANY00
        jz .now                 ; RED (A2): 00h empty at once, without the window
%else
        jz .eq
%endif
%ifdef BUG_G1_ERRABS
        and al, M3A_ST_BSY | M3A_ST_ERR
        cmp al, M3A_ST_ERR
        je .now                 ; RED: a stale ERR with BSY clear taken for an empty channel
        mov al, ah
%endif
        test al, M3A_ST_BSY
        jz .dev
%ifndef BUG_G1_BSYONLY
        test al, 0x2D           ; ERR, CORR, DRQ or DF beside BSY; BSY alone may be a device starting up
        jz .dev
%endif
.eq:
%ifndef BUG_G1_NOEQ
        ATP ERROR
.e1:    in al, dx               ; (1F7h is read too: harmless under nIEN)
        cmp al, ah
        jne .dev
        inc dx
%ifdef M18_NO_FD13
        cmp dx, M3A_ATA_STATUS
        jbe .e1
%else
        test dl, 8              ; M18 FD-13: x1h-x7h of either channel
        jz .e1
%endif
%endif
        mov al, 1
        clc
        ret
.now:   xor al, al              ; (CF clear)
        ret
.dev:   stc
        ret
.rd:    ATP DRVHEAD
        out dx, al
        call m3a_ata_settle
        ATP STAT
        in al, dx
        ret
%endif

; M12 (D60 Q4): hd_bwait -- wait for BSY clear on the SELECTED unit, drawing on the probe's one shared budget (HD_BO = outer passes, HD_BW = PIT wraps left; the two
; independent bounds of m3a_ata_wait, with the sizes HD_POST_OUTER / HD_POST_WRAPS give). CF clear: BSY is clear. CF set: the budget
; is spent (it stays spent: a later call reads the status once and fails if the unit is still BSY). Stale ERR is not looked at (BSY is all this waits for). Clobbers AX.
; 0.95: BSY clear alone does not end the wait for a drive that is still spinning up (hd_spin, src/storage/spinup.inc). When the budget runs out CF then says BSY, as it always did.
hd_bwait:
        push bx
        push cx
        push dx
        push si
        push di
        call m3a_pit_read
        mov di, ax
        PV mov bx, [HD_BO]      ; BX = outer passes left
        PV mov si, [HD_BW]      ; SI = PIT wraps left
        ATP STAT
        test bx, bx
        jz .once                ; budget already spent: one status read, no waiting
.outer: mov cx, HD_POST_INNER
.inner: in al, dx
        test al, M3A_ST_BSY
%ifdef M19_NO_SPINUP
        jz .ok
%else
        jnz .nx
        call hd_spin            ; 0.95: CF set = BSY is clear but the drive is still spinning up (src/storage/spinup.inc)
        jnc .ok
.nx:
%endif
        loop .inner
%ifndef M19_NO_SPINUP
        call hd_float           ; BSY to the end of this pass: a drive, or a bus that nobody drives?
        jz .ok                  ; not there: the slave's register test in hd_unit says so
%endif
%ifdef BUG_UNBOUNDED_WAIT
        jmp .outer              ; RED (D60 Q4): no bound at all, a unit that never leaves BSY hangs POST
%endif
        call m3a_pit_charge     ; charge BOTH bounds; either ends the wait
        jc .tmo
        dec bx
        jnz .outer
%ifdef M19_NO_SPINUP
        jmp .tmo
.once:  in al, dx
        test al, M3A_ST_BSY
        jz .ok
.tmo:   xor bx, bx              ; spent
        stc
        jmp .st
.ok:    clc
.st:    PV mov [HD_BO], bx
%else
.tmo:   xor bx, bx              ; spent
.once:  in al, dx
        test al, M3A_ST_BSY     ; (CF clear)
        jz .ok
        stc
.ok:    PV mov [HD_BO], bx
%endif
        PV mov [HD_BW], si
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        ret

; M12 (G12): hd_reset -- INT 13h AH=00h/0Dh and the recovery after a timed-out transfer. ONE channel reset (SRST), then every unit that is exposed as a
; fixed disk is selected in turn and waited for (BSY clear, the usual bound). CF + AH=05h (reset failed) when a unit does not come back. The ATAPI
; devices on the channel are reset too (that is what a channel reset is); they report UNIT ATTENTION afterwards, which atapi_ready already absorbs.
; Atlas relies on no per-device mode (LBA only: no INITIALIZE DEVICE PARAMETERS, no SET FEATURES), so there is nothing to restore.
; *Superseded by M14 A15:* a CHS-mode unit has a per-device mode, its 91h geometry, which the reset clears; it is sent again here (hd_idp), and a
; unit that refuses it fails the reset (05h). An LBA unit still has nothing to restore.
hd_reset:
        push bx
        push cx
%ifndef BUG_NORESET
        call hd_srst
%endif
%ifdef M18_NO_FD13
        xor cx, cx
%else
        PV mov cl, [HD_CUR]     ; M18 FD-13: the units of this disk's channel (hd_srst reset that channel only)
        and cx, 2
%endif
.u:     mov bl, cl
        xor bh, bh
        PV cmp byte [bx + HD_ST], 1
        jne .nx
        mov al, cl
        shl al, 4
        or al, 0xA0
        ATP DRVHEAD
        out dx, al
        call m3a_ata_settle
        xor ah, ah
        call m3a_ata_wait
%ifdef M14_NO_A15
        jnc .nx
%else
        jnc .ip
%endif
        cmp ah, M3A_RSN_ERR     ; (a stale ERR is not a failure to come back)
        jne .f
%ifndef M14_NO_A15
.ip:    PV mov al, [bx + PH_HDS] ; M14 A15: the reset put a CHS unit back to its power-up translation: set its geometry again (91h)
        test al, al
%ifdef HD_MUL
        jz .mu
%else
        jz .nx
%endif
%ifndef BUG_A15_NO91RESET
        PV mov ah, [bx + PH_SPT]
%ifdef MFM_ON
        call mf_idp             ; 0.95: the same; an MFM drive gets a Restore too
%else
        call hd_idp
%endif
        jc .f
%endif
%endif
%ifdef HD_MUL
.mu:
%ifndef BUG_MULT_NORESET        ; RED fixture: the block size is not sent again after a reset
        call hd_mult            ; 0.96: and to its power-up block size
%endif
%ifdef SET97_ON
%ifndef BUG_WC_NORESET          ; RED fixture: the write cache stays as the reset left it
        call hd_wcoff
%endif
%endif
%endif
.nx:    inc cl
%ifdef M18_NO_FD13
        cmp cl, 2
        jb .u
%else
        test cl, 1
        jnz .u
%endif
        pop cx
        pop bx
        clc
        ret
.f:     mov ah, 0x05
        pop cx
        pop bx
        stc
        ret

; M12 (G12, D60 F12): hd_diag -- INT 13h AH=14h on an ATA fixed disk: EXECUTE DEVICE DIAGNOSTIC (90h). m3a_ata_present SELECTS the unit HD_CUR first and reads ITS status
; (a floating bus fails here); hd_edd then waits for BSY clear BEFORE the command is written. Both units run the command; the Error register of the selected unit must
; read 01h (bit 7 set = unit 1 failed, as seen from unit 0). CF + AH=20h (generic controller failure) otherwise. Clobbers AX, DX.
hd_diag:
        call m3a_ata_present
        jc .f
%ifdef BUG_DIAGNOBSY
        jmp hd_edd.go           ; RED (F12): 90h is written without the BSY wait
%endif
        call hd_edd
        jc .f
%ifdef HD_MUL
        call hd_multch          ; both units ran the diagnostic
%ifdef SET97_ON
        call hd_wcch
%endif
        clc
%endif
        ret
.f:     mov ah, 0x20
        stc
        ret

; hd_edd: the selected unit is not BSY (waited for, stale ERR is not a failure), then EXECUTE DEVICE DIAGNOSTIC, then its Error register must read 01h. CF set = failed.
; Shared by hd_diag (ATA fixed disks) and atp_diag (ATAPI devices, which also execute 90h). Clobbers AX, DX.
hd_edd:
        xor ah, ah
        call m3a_ata_wait
        jnc .go
        cmp ah, M3A_RSN_ERR
        jne .f
.go:    ATP CMD
        mov al, 0x90
        out dx, al
        call m3a_ata_settle
        xor ah, ah
        call m3a_ata_wait
        jnc .rd
        cmp ah, M3A_RSN_ERR
        jne .f
.rd:    ATP ERROR
        in al, dx
        cmp al, 0x01
        jne .f
        ATP STATUS
        in al, dx
        clc
        ret
.f:     stc
        ret

; M12 (D45): hd_sel -- INT 13h on the ATA fixed disk number AL (0 = 80h, 1 = 81h; the caller has range-checked it against HD_PRES): load the
; working copy of that disk's geometry (GW_*) and make its ATA unit the one the task-file layer addresses (HD_CUR). The geometry lives per disk
; (G_* = 80h, G1_* = 81h, the same five-word layout), the INT 13h code above reads only GW_*. Preserves all but AX.
hd_sel:
%ifdef HD_SMALL
        push bx                 ; clobbers AH, CX, SI, DI: both callers have them in the frame
        push ds
        push es
        pop ds
        xor ah, ah
        mov bx, ax
        mov bl, [bx + HD_UNIT]
        mov [HD_CUR], bl
%ifndef BUG_SMALL_NOUNIT        ; RED fixture: int13.out never puts HD_CUR back
        mov [bp+7], bl          ; for int13.out
%else
        mov byte [bp+7], 0
%endif
        mov si, G_CYL
        test al, al
        jz .g
%ifndef BUG_GEO0
        mov si, G1_CYL
%endif
.g:     mov di, GW_CYL
        mov cx, 5
        cld
        rep movsw
        pop ds
        pop bx
        ret
%else
        push bx
        push cx
        push si
        push di
        push ds
        push es
%ifdef M19_NO_ENTRYSEG
        PSEG bx
        mov ds, bx
        mov es, bx
%else
        push es                 ; both callers (int13.hd, mf_int) have ES on the block
        pop ds
%endif
        xor ah, ah
        mov bx, ax
        mov bl, [bx + HD_UNIT]
        mov [HD_CUR], bl
        mov si, G_CYL
        test al, al
        jz .g
%ifndef BUG_GEO0
        mov si, G1_CYL
%endif
.g:     mov di, GW_CYL
        mov cx, 5
        cld
        rep movsw
        pop es
        pop ds
        pop di
        pop si
        pop cx
        pop bx
        ret
%endif

; M12 (D60 Q4, D64 a, D62-1 PROVISIONAL (Fable 5.1, D62; not signed)): the ONE named place for the POST probe's time policy. Every wait of the probe (hd_bwait) draws on ONE budget
; of HD_POST_OUTER passes of HD_POST_INNER Alt-Status reads, ended earlier by HD_POST_WRAPS wraps of the PIT latch count (m3a_pit_charge). PIT channel 0 is programmed mode 3 (36h, post.asm):
; the count runs 0..65534 twice per 54.925 ms period, so a latch-read wrap is every 32,768 clocks / 1.193182 MHz = 27.46 ms and 31 s / 27.46 ms = 1128.8 -> 1129 wraps = the 31 s the ATA
; specification allows a device after SRST. HD_POST_OUTER is only the backstop for a dead PIT. A pass must be shorter than one wrap (27 ms): 2048 reads are about 2-4 ms. NOT VERIFIED ON IRON
; (docs/M12-storage2.md section 6, bench observations 1 and 2). HD_POST_SETTLE = the counted Alt-Status loop after SRST negation (ATA: >= 2 ms before the first status read).
HD_POST_WRAPS   equ 1129
HD_POST_INNER   equ 2048
HD_POST_OUTER   equ 16384          ; M13 (tier B, M12 gate chunk 2 M1): 2048 x 16384 = 33.5 M reads, >= 31 s down to 0.92 us per read (8192 gave 16.4-31 s at the 0.98-1.95 us estimate)
HD_POST_SETTLE  equ 4096
%ifndef M18_NO_FD13
%ifdef BUG_FD13_SEC31
HD_SEC_WRAPS    equ HD_POST_WRAPS  ; RED fixture: the secondary channel gets the primary's 31 s
HD_SEC_OUTER    equ HD_POST_OUTER
%else
HD_SEC_WRAPS    equ 365            ; M18 FD-13 (D223 item 1): the secondary channel's probe limit, 10 s: 10 s / 27.46 ms = 364.1 -> 365 wraps
HD_SEC_OUTER    equ 5308           ; its dead-PIT backstop: 2048 x 5308 = 10.9 M reads, >= 10 s down to 0.92 us per read (as HD_POST_OUTER is for 31 s)
%endif
%endif
%macro HD_POST_BUDGET_SET 0
        PV mov word [HD_BO], HD_POST_OUTER
        PV mov word [HD_BW], HD_POST_WRAPS
%endmacro

; hd_putm: putc for a character of an IDENTIFY string: NUL padding (seen on real drives) and any other control character print as a space, never as a raw byte. Preserves all.
hd_putm:
%ifndef BUG_RAWMODEL
        cmp al, 0x20
        jae .p
        mov al, ' '
%endif
.p:     jmp putc

; POST-time drive probe: both units of the primary channel (master, then slave). An ATA disk that reports ATA LBA is exposed as the next INT 13h
; fixed disk (80h, then 81h; a slave with no master is 80h: AT drive numbers are contiguous); an ATA disk that does not (word 49 bit 9 clear, or
; words 60-61 zero) FAILS CLOSED (M12, D43): it is identified and kept for Setup (HD_ST = 2, HD_MOD*), one POST line says why, and it is NOT given a
; drive number, so no INT 13h call, no INT 19h attempt and no LBA data command can ever reach it. Sets 40:75, HD_PRES, the geometry (G_*, G1_*),
; HD_UNIT, HD_ST, HD_MOD*, prints one line per disk and builds the INT 41h / 46h tables. ATAPI devices abort ECh and are left to atapi_init.
hd_init:
        pusha
        push ds
        push es
        mov ax, 0x40
        mov ds, ax
%ifndef M18_NO_FD06
        xor ax, ax              ; M18 FD-06 (D176, D223; tools/m18_changes.json): Setup "Primary IDE channel" None is CMOS 3Bh bit 2, trusted only when both
        mov es, ax              ; checksums and the Atlas range signature are valid, as cmos_post judges them, so the boot that resets a bad CMOS probes the
%ifdef M19_NO_RTC1              ; disks too. None: no port access, no fixed disk, 40:75 left as it is, and HD_FLT = 2 makes atapi_init skip the channel.
        call cmos_load          ; M19_NO_RTC1: the M18.1 code, every index 00h-7Fh (0Dh and its 64-byte alias 4Dh included) read before cmos_post
%else
        mov di, SHB + 0x10      ; M19 F-RTC-1: only 10h-3Fh into the shadow, all this block uses (the two checksum ranges, 38h, 3Bh). A read of register D
        mov cl, 0x10            ; sets VRT on an MC146818, so cmos_post (after hd_init) must make the first read of 0Dh in POST, or it never sees a power loss
        cld
.f6l:   mov al, cl
        call cmos_rd
        stosb
        inc cl
        cmp cl, 0x40
        jb .f6l
%endif
%ifndef BUG_FD06_NOSUM          ; RED fixture: the bit trusted without the checksums (the reset boot skips the disks)
        mov si, SHB + 0x10
        mov cx, 0x1E
        call sum_range          ; SI ends on the checksum: 2Eh/2Fh (hi, lo), then 3Eh/3Fh
        xchg al, ah
        cmp ax, [es:si]
        jne .f6a
        mov si, SHB + 0x38
        mov cl, 6
        call sum_range
        xchg al, ah
        cmp ax, [es:si]
        jne .f6a
%endif
        mov al, [es:SHB + 0x38]
%ifndef BUG_FD06_NOSIG          ; RED fixture: 3Bh read without the signature (a CMOS that never held the Atlas range can turn the disks off)
%ifdef SET97_ON
%ifndef BUG_S97_HDSIG           ; RED fixture: 38h with a setting of 0.96 in it is taken for invalid here: no setting for the hard disks counts, no MFM disk is found
        and al, S97_SIG         ; A2h or A3h, with or without the two settings of 0.96
%else
        and al, 0xFE
%endif
%elifndef M17_NO_S2MARK
        and al, 0xFE            ; A2h, or A3h (a development build's save)
%endif
        cmp al, 0xA2
        jne .f6a
%endif
%ifdef MFM_ON
        call mf_port            ; 0.95: the CMOS is good: is a type set by hand? Then the same test
%else
        test byte [es:SHB + 0x3B], 4
%endif
        jz .f6a
        PV mov byte [HD_FLT], 2
%ifdef M18_NO_FD13
        mov si, s_hd0
        call puts
        mov si, s_none
        call puts
%endif
%ifdef BUG_FD06_NOPOP
        ret                     ; RED fixture: an early exit that skips hd_init's register restore
%elifdef M18_NO_FD13
        jmp .tab
%else
        jmp .f6b                ; M18 FD-13: None names the primary only; the secondary is still auto-detected ("Fixed disk 0: none" comes from its end)
%endif
.f6a:
%endif
%ifdef M18_NO_FD13
        ATP ALTSTAT
        mov al, 2               ; nIEN: we poll
        out dx, al
        PV mov byte [HD_CUR], 0
        HD_POST_BUDGET_SET      ; M12 (D60 Q4): the probe's ONE time budget, spent by hd_bwait
%ifndef BUG_G1_M13
        PV mov byte [HD_FLT], 0
%endif
%ifndef BUG_NOCHRESET
        call hd_chreset         ; M12 (D60 Q4, D51): ONE shared channel reset (SRST) for the whole channel, here, before either device is selected or classified
%endif
%ifndef BUG_G1_M13
        PV cmp byte [HD_FLT], 0
        jne .endu               ; M14 G1: hd_chreset found the channel empty, no unit is probed
%endif
.unit:  call hd_unit
        PV inc byte [HD_CUR]
%ifdef BUG_SKIP1
        PV cmp byte [HD_ST], 0  ; RED: no look at the slave when the master is not an ATA disk
        je .endu
%endif
%ifdef BUG_ONLYDEV0
        jmp .endu               ; RED: only device 0 is probed
%endif
        PV cmp byte [HD_CUR], 2
        jb .unit
.endu:
        PV mov byte [HD_CUR], 0 ; at rest the task-file layer addresses the master
        PV mov al, [HD_PRES]
%ifdef M18_NO_FD18
        mov [0x75], al          ; 40:75 = fixed disks so far (atapi_init adds the Zip)
%else
        add [0x75], al          ; M18 FD-18 (D176, tools/m18_changes.json): 40:75 += Atlas's fixed disks, so a disk ROM of the first scan phase (C000-C7FF, run before
%endif                          ; this) keeps its count. POST zeroed the BDA, so without one this is the old value. atapi_init adds the Zip. Both still number from 80h
        test al, al
        jnz .sel
        mov si, s_hd0
        call puts
        mov si, s_none
        call puts
.sel:   ATP DRVHEAD             ; leave the channel with the MASTER selected, as before the slave was probed (atapi_init starts by reading its status)
        mov al, HD_SELM
        out dx, al
        call m3a_ata_settle
%else
        PV mov byte [HD_CUR], 0
        HD_POST_BUDGET_SET      ; M12 (D60 Q4): the primary probe's ONE time budget, spent by hd_bwait
%ifndef BUG_G1_M13
        PV mov byte [HD_FLT], 0
%endif
        call .chan              ; M18 FD-13 (D177, D222, D223; tools/m18_changes.json): the primary channel as before, then the secondary with the same code
.f6b:   push ds                 ; The secondary (170h-177h, 376h; polled, IRQ 15 stays masked): auto-detect only, no Setup row, its own budget (10 s),
        PDS      ; its disks numbered after the primary's. HD_FLT is the primary's for atapi_init: kept aside, 0 for this channel's own check
        xor al, al
        xchg al, [HD_FLT]
        mov byte [HD_CUR], 2
        mov word [HD_BO], HD_SEC_OUTER
        mov word [HD_BW], HD_SEC_WRAPS
        pop ds
        push ax
        call .chan
        pop ax
        PV mov [HD_FLT], al
        PV mov byte [HD_CUR], 0 ; at rest the task-file layer addresses the primary master
        PV mov al, [HD_PRES]
%ifdef M18_NO_FD18
        mov [0x75], al          ; 40:75 = fixed disks so far (atapi_init adds the Zip)
%else
        add [0x75], al          ; M18 FD-18: 40:75 += Atlas's fixed disks
%endif
        test al, al
        jnz .tab
        mov si, s_hd0
        call puts
        mov si, s_none
        call puts
        jmp .tab
; .chan: the channel of unit HD_CUR (0 or 2): nIEN, the one channel reset, then master and slave while fewer than two fixed disks are exposed (INT 41h / 46h
; describe two: a third disk is not probed), then the master selected again (atapi_init starts by reading the primary's status). DS = 40h.
.chan:  ATP ALTSTAT
        mov al, 2               ; nIEN: we poll
        out dx, al
%ifndef BUG_NOCHRESET
        call hd_chreset
%endif
%ifndef BUG_G1_M13
        PV cmp byte [HD_FLT], 0
        jne .sel                ; hd_chreset found the channel empty
%endif
.unit:  PV cmp byte [HD_PRES], 2
        jae .sel
        call hd_unit
%ifdef BUG_SKIP1
        PV cmp byte [HD_ST], 0  ; RED: no look at the slave when the master is not an ATA disk
        je .sel
%endif
%ifdef BUG_ONLYDEV0
        jmp .sel                ; RED: only device 0 is probed
%endif
        PV test byte [HD_CUR], 1
        jnz .sel                ; the slave is done, or the probe timed out (hd_unit sets bit 0)
        PV inc byte [HD_CUR]
        jmp .unit
.sel:   ATP DRVHEAD
        mov al, HD_SELM
        out dx, al
        jmp m3a_ata_settle
%endif
%ifndef M18_NO_FD06
.tab:
%elifndef M18_NO_FD13
.tab:
%endif
%ifdef MFM_ON
        call mf_tables          ; 0.95: hd_tables, then an MFM disk's own row
%else
        call hd_tables
%endif
        pop es
        pop ds
        popa
        ret

; hd_unit: probe ATA unit HD_CUR (private block). DS = 40h. Clobbers everything (hd_init saved it).
hd_unit:
%ifndef M14_NO_A15
        PV mov bl, [HD_CUR]     ; M14 A15: LBA mode until this probe finds a CHS unit
        xor bh, bh
        PV mov byte [bx + PH_HDS], 0
        PV mov byte [bx + PH_SPT], 0
%endif
%ifdef BUG_BUDGET_PER_UNIT
        HD_POST_BUDGET_SET      ; RED (D60 Q4): a fresh budget for every unit (waits stack per device)
%endif
%ifdef BUG_RESET_PER_DRIVE
        call hd_srst            ; RED (M12): a channel reset before every unit
%endif
%ifdef M19_NO_SPINUP
        call m3a_ata_present    ; selects the unit first; a floating or dead bus, or no device behind this unit: CF
%elifdef BUG_ABSENT_WAITS
        call m3a_ata_present    ; (the RED fixture below is about CF at once, for 00h too)
%else
        call hd_first           ; selects the unit first; a floating or dead bus, or no device behind this unit: CF. 0.95: a drive still spinning up is waited for (src/storage/spinup.inc)
%endif
%ifdef BUG_ABSENT_WAITS
        jnc .pw
        PV cmp byte [HD_CUR], 0 ; RED (D60 Q4): an absent Device 0 still spends a full pass of status reads (the time a wait for a master that never comes would cost)
        jne .r
        mov cx, 0xFFFF
        ATP STAT
.aw:    in al, dx
        loop .aw
        jmp .r
.pw:
%elifdef MFM_ON
        jc mf_abs               ; 0.95: a drive with a type set by hand may only be starting up
%else
        jc .r
%endif
%ifndef BUG_LATCHFIRST
        call hd_bwait           ; F2: a unit that is still BSY (a slow slave after the shared SRST) is WAITED FOR before anything else is read from it, drawing on the ONE
        jnc .bwok               ; channel budget (HD_BO/HD_BW); a unit that never leaves BSY times the probe out, recorded below (HD_ST = 3)
        jmp .tmo
.bwok:
%endif
.sg:
%ifndef BUG_ATAPI_AS_ATA
%ifndef BUG_SIGLAST
        ATP LBA1                ; D64 b: the packet signature (14h/EBh) is read FIRST, right after BSY clears and before any register write other than the device select
        in al, dx               ; (ATAPI reference: it persists until a DRDY-setting command and host writes can overwrite it); D51: classify by signature first
        mov ah, al
        inc dx
        in al, dx
        cmp ax, 0x14EB
        je .r
%endif
%endif
%ifndef BUG_NODEVCHK
%ifdef M18_NO_FD13
        PV cmp byte [HD_CUR], 1
        jb .ident
%else
        PV test byte [HD_CUR], 1        ; M18 FD-13: a slave of either channel
        jz .ident
%endif
        ATP SECCNT              ; the slave: its own task-file registers must hold what is written. Some bridges answer for an ABSENT slave
        mov al, 0xAA            ; with the master's status, and then the master's IDENTIFY: those do not latch these registers
        out dx, al
        ATP LBA0
        mov al, 0x55
        out dx, al
        ATP SECCNT
        mov al, 0x55
        out dx, al
        ATP LBA0
        mov al, 0xAA
        out dx, al
        ATP SECCNT
        in al, dx
        cmp al, 0x55
        jne .r
        ATP LBA0
        in al, dx
        cmp al, 0xAA
        jne .r
%endif
.ident:
%ifdef BUG_LATCHFIRST
        xor ah, ah              ; RED (F2): the pre-D60 order, the task-file latch test above ran before this wait
        call m3a_ata_wait
        jnc .sg2
        cmp ah, M3A_RSN_ERR
        jne .tmo
%endif
.sg2:
%ifndef BUG_ATAPI_AS_ATA
%ifdef BUG_SIGLAST
        ATP LBA1                ; RED (D64 b): the signature read after the slave latch test's writes
        in al, dx
        mov ah, al
        inc dx
        in al, dx
        cmp ax, 0x14EB
        je .r
%endif
%endif
        xor ax, ax
        mov es, ax
        mov bx, 0x600
        call m3a_ata_identify   ; an ATAPI device aborts ECh (ERR): not an ATA disk
%ifdef BUG_IDENT_NOCHECK
        jmp .idok               ; RED (D64 e): a failed IDENTIFY is parsed anyway (whatever is in the buffer becomes the identity)
%endif
        jnc .idok
        cmp ah, M3A_RSN_TIMEOUT
%ifdef MFM_ON
        jne mf_abo              ; 0.95: refused: an MFM drive with a type set by hand, or as before
%else
        jne .r
%endif
.tmo:
%ifndef BUG_NOBUDGET
        PV mov bl, [HD_CUR]     ; ONE channel-level time budget for POST: a unit that times out (BSY stuck) is recorded (HD_ST = 3), ends this probe
        xor bh, bh              ; (HD_CUR := 1, hd_init increments it to 2) and makes atapi_init skip the channel: the waits never stack
        PV mov byte [bx + HD_ST], 3
%ifdef M18_NO_FD13
        PV mov byte [HD_CUR], 1
        mov si, s_atam          ; D62-1: ONE POST line naming the unit ("ATA master: not ready ..."); the probe ends here, Device 1 is skipped, atapi_init skips the channel
        test bl, bl
        jz .p3
        mov si, s_atas
.p3:    call puts
%else
        PV or byte [HD_CUR], 1  ; M18 FD-13: the slave of either channel: its probe ends
        call hd_unm             ; D62-1: ONE POST line naming the unit
%endif
        mov si, s_nrdy
        call puts
%endif
        ret
.idok:
%ifndef BUG_ATAPI_AS_ATA
%ifndef BUG_CFA_BIT15
        mov ax, [es:bx]                 ; M13 (RD4): IDENTIFY word 0 = 848Ah or 844Ah is the CompactFlash (CFA) value: an ATA device although bit 15 is set
        cmp ax, 0x848A                  ; (ATA/ATAPI standards list 848Ah for CFA devices; Linux ata_id_is_cfa). Exact values only: the I4 ATAPI cases stay refused
        je .ata
        cmp ax, 0x844A
        je .ata
%endif
        test byte [es:bx+1], 0x80       ; word 0 bit 15: an ATAPI device that answered ECh anyway is not an ATA disk either
%ifdef BUG_CFA_BIT15
        jnz .r
%else
        jz .ata
        PV mov bl, [HD_CUR]             ; M13 (RD4): ONE POST line names the unit refused on bit 15 (M12 refused it silently: only "Fixed disk 0: none")
%ifdef M18_NO_FD13
        mov si, s_atam
        test bl, bl
        jz .p15
        mov si, s_atas
.p15:   call puts
%else
        call hd_unm
%endif
        mov si, s_b15
        jmp puts
.ata:
%endif
%endif
%ifndef M18_NO_FD13
        PV test byte [HD_CUR], 2        ; M18 FD-13: Setup shows the primary's units only; no copy for the secondary's
        jnz .nomod
%endif
        PSEGA        ; keep the model (words 27-46) for Setup, whether or not the disk is exposed
        mov es, ax
        mov di, HD_MOD0
        PV cmp byte [HD_CUR], 1
        jb .m0
        mov di, HD_MOD1
.m0:    push ds
        xor ax, ax
        mov ds, ax
        mov si, 0x600 + 54
        mov cx, 20
        cld
        rep movsw
        pop ds
%ifndef M18_NO_FD13
.nomod:
%endif
        xor ax, ax
        mov es, ax
%ifdef HD_MUL
        PV mov bl, [HD_CUR]     ; 0.96: IDENTIFY word 47, low byte: the most sectors a block. The largest power of two in it, 16 at most (drives of the time know
        xor bh, bh              ; 2, 4, 8, 16; more than 16 gains nothing measurable at 286 speeds)
        mov ah, [es:0x600+94]
%ifdef BLKSET_ON
%ifndef BUG_BLKSET_IGNORED      ; RED fixture: block mode whatever Setup says
        test byte [es:SHB + 0x3C], BLK_OFF      ; Setup, Drives page: "Fast disk transfers" Off: no block size, so no C6h is ever sent and every run uses 20h / 30h,
        jz .bka                 ; which a drive still in multiple mode takes as it always does. The shadow is hd_init's
        xor ah, ah
.bka:
%endif
%endif
        mov al, 16
.bk:    cmp al, ah
        jbe .bks
        shr al, 1
        jnz .bk
.bks:   PV mov [bx + HD_BLK], al
%endif
%ifdef SET97_ON
%ifndef BUG_WC_BLIND            ; RED fixture: every disk is taken to have a write cache
        mov al, [es:0x600+167]          ; word 83: bits 15-14 = 01b say that words 82 and 83 mean something (an old drive has 0000h or FFFFh there)
        and al, 0xC0
        cmp al, 0x40
        jne .nwc
        test byte [es:0x600+164], 0x20  ; word 82 bit 5: a write cache
        jz .nwc
%endif
        mov cl, bl
        mov al, 1
        shl al, cl
        PV or [HD_OPT], al
.nwc:
%endif
        mov bx, 0x600
%ifdef BUG_CHSLBA
        jmp .have               ; RED (M12): the pre-M12 behaviour: any disk that answers IDENTIFY is used, LBA or not (capacity from the CHS words below)
%endif
        test word [es:bx+98], 0x0200    ; word 49 bit 9 = LBA
        jz .nolba
.have:  mov di, [es:bx+120]             ; words 60-61
        mov si, [es:bx+122]
        mov ax, di
        or ax, si
        jnz .lba
%ifdef BUG_CHSLBA
        mov ax, [es:bx+2]       ; RED (M12): capacity from cylinders x heads x sectors
        mul word [es:bx+6]
        mov si, dx
        mov di, ax
        mov cx, [es:bx+12]
        mov ax, di
        mul cx
        mov di, ax
        mov bp, dx
        mov ax, si
        mul cx
        add ax, bp
        mov si, ax
        jmp .lba
%endif
.nolba:
%ifndef M14_NO_A15
%ifndef BUG_A15_REFUSE
        jmp .chs                ; M14 A15: no ATA LBA (word 49 bit 9 clear, or words 60-61 zero): CHS mode
%endif
%endif
        mov si, s_nolba
.refuse: push si                ; SI = the reason. ATA, but not served: say so and expose nothing.
        PV mov bl, [HD_CUR]
        xor bh, bh
%ifdef BUG_COUNT_REFUSED
        PV inc byte [HD_PRES]   ; RED (M12): the refused disk is counted as a fixed disk
%endif
        PV mov byte [bx + HD_ST], 2
%ifdef M18_NO_FD13
        mov si, s_atam
        test bl, bl
        jz .p1
        mov si, s_atas
.p1:    call puts
        pop si
        call puts
        mov di, HD_MOD0
        test bl, bl
        jz .p2
        mov di, HD_MOD1
.p2:    mov cx, 12
        push ds
        PSEGA
        mov ds, ax
        mov si, di
%else
        call hd_unm
        pop si
        call puts
        mov cx, 12              ; M18 FD-13: the model from the IDENTIFY data at 0:0600 (still there), for a unit of either channel
        push ds
        xor ax, ax
        mov ds, ax
        mov si, 0x600 + 54
%endif
.pm:    lodsw                   ; model, byte-swapped pairs; the first 24 characters
        xchg al, ah
        push ax
        call hd_putm
        pop ax
        mov al, ah
        call hd_putm
        loop .pm
        pop ds
        mov si, s_crlf
        jmp puts
%ifndef M14_NO_A15
; M14 A15: a CHS-mode unit. ES = 0, the IDENTIFY data at 0000:0600. Words 1, 3, 6 must be 1-16383, 1-16, 1-63 (a head count above 16 is refused,
; never wrapped). The logical geometry (decision 11, R-ATLAS-4 amended for units without LBA) is the drive's own at 1024 cylinders or fewer; above
; that the cylinders are halved and the heads doubled, at most three times (heads at most 128), and a unit still above 1024 is refused. Then 91h
; with the physical heads and sectors; a refusal refuses the unit, except (the owner, M14 brief 4.4 item 6) when word 53 bit 0 is set and words 54-56
; equal exactly words 1, 3, 6, the geometry the 91h asked for. Total = logical C x H x S; INT 13h, AH=08h/15h/48h and the tables use it.
.chs:   mov ax, [es:0x600+2]
        dec ax
        cmp ax, 16383
        jae .cbad
        mov ax, [es:0x600+6]
        dec ax
        cmp ax, 16
        jae .cbad
        mov ax, [es:0x600+12]
        dec ax
        cmp ax, 63
        jae .cbad
        mov cx, [es:0x600+2]    ; CX = logical cylinders, DX = logical heads
        mov dx, [es:0x600+6]
        mov ah, 3
.lg:    cmp cx, 1024
        jbe .lgok
        dec ah
        js .cbad
        shr cx, 1
        shl dx, 1
        jmp .lg
.cbad:  mov si, s_cgeo
        jmp .refuse
.lgok:  push cx
        push dx
        mov al, [es:0x600+6]    ; AL = physical heads, AH = physical sectors
        mov ah, [es:0x600+12]
        push ax
        PV mov bl, [HD_CUR]
        xor bh, bh
%ifdef BUG_A15_NO91
        clc                     ; RED (A15 R3): no 91h at all
%else
        call hd_idp
%endif
        pop ax
        jnc .c91
%ifndef BUG_A15_NOEXC
        test byte [es:0x600+106], 1     ; word 53 bit 0: words 54-58 are valid
        jz .c91x
        mov dx, [es:0x600+108]
        cmp dx, [es:0x600+2]
        jne .c91x
        mov dx, [es:0x600+110]
        cmp dx, [es:0x600+6]
        jne .c91x
        mov dx, [es:0x600+112]
        cmp dx, [es:0x600+12]
        je .c91
%endif
.c91x:  pop dx
        pop cx
        mov si, s_c91
        jmp .refuse
.c91:   PV mov [bx + PH_HDS], al
        PV mov [bx + PH_SPT], ah
        pop dx                  ; DX = logical heads
        pop cx                  ; CX = logical cylinders
        mov bp, cx              ; BP = logical cylinders (nonzero: the geometry is CHS mode's, not the pin)
        push dx
        mov ax, cx
        mul dx                  ; DX:AX = C x H
        mov si, dx
        xor ch, ch
        mov cl, [es:0x600+12]   ; CX = S
        mul cx
        mov di, ax
        mov bx, dx
        mov ax, si
        mul cx
        add ax, bx
        mov si, ax              ; SI:DI = C x H x S
        pop dx                  ; DL = logical heads
        mov dh, [es:0x600+12]   ; DH = sectors
        jmp .lbx
%endif
.lba:
%ifndef M14_NO_A15
        xor bp, bp              ; an LBA unit: the pin of words 60-61 (R-ATLAS-4, decision 12)
%ifndef M18_NO_FD01
%ifdef PARTGEO_ON
%define LBX .lbg
%else
%define LBX .lbx
%endif
; M18 FD-01 (D169 amending R-ATLAS-4, scoped by D179; tools/m18_changes.json): an LBA unit whose own geometry (words 1, 3, 6) has 1-1024 cylinders, 1-16
; heads and 1-63 sectors, and C x H x S <= N (words 60-61), keeps that geometry, as a unit without LBA does under decision 11. Its transfers stay LBA and its
; total stays N (AH=15h/48h). Anything else (above 1024 cylinders, above 16 heads, a geometry larger than the unit) keeps the frozen derivation below.
        mov ax, [es:0x600+6]    ; heads 1-16
        dec ax
        cmp ax, 16
        jae LBX
        mov ax, [es:0x600+12]   ; sectors 1-63
        dec ax
        cmp ax, 63
        jae LBX
        mov ax, [es:0x600+2]    ; cylinders 1-1024
        dec ax
        cmp ax, 1024
        jae LBX
        inc ax
        mul word [es:0x600+6]   ; DX:AX = C x H (at most 16,384: DX = 0)
        mul word [es:0x600+12]  ; DX:AX = C x H x S
        cmp dx, si
        ja LBX
        jb .fd1
        cmp ax, di
        ja LBX
.fd1:   mov bp, [es:0x600+2]    ; BP = C, DL = H, DH = S: the CHS-mode hand-over below (SI:DI keeps N)
        mov dl, [es:0x600+6]
        mov dh, [es:0x600+12]
%endif
%ifdef PARTGEO_ON
.lbg:   test bp, bp             ; v0.95: Atlas's geometry for this unit first, its own or the pin's, then the partition table's if that is certain and another
        jnz .lbh
        call m3a_translate
        mov bp, bx
        mov dx, cx
%ifndef BUG_LBX_ORDER
.lbh:   call part_geo
%endif
%endif
.lbx:
%ifdef PARTGEO_ON
%ifdef BUG_LBX_ORDER            ; RED fixture: the call comes behind .lbx
.lbh:   call part_geo
%endif
        times -(.lbh >= .lbx) db 0      ; 0.95: MFM disks enter at .lbx (mf_abo) and must not pass part_geo: if the call comes behind .lbx, the build stops here
%endif
%endif
        push di                 ; SI:DI = sectors. The capacity in MB for the line below
        push si
%ifdef M19_NO_DISKMB
        mov ax, di
        shr ax, 11
        mov cx, si
        shl cx, 5
        or ax, cx
        push ax
%endif
%ifndef M14_NO_A15
        test bp, bp
        jz .pin
        mov bx, bp              ; CHS mode: BX = C, CL = H, CH = S, the logical geometry found above
        mov cx, dx
        jmp .geo
.pin:
%endif
        call m3a_translate      ; BX = C, CL = H, CH = S
.geo:   push ds
        PSEGA
        mov ds, ax
        mov dl, [HD_PRES]       ; DL = the INT 13h index of this disk (0 = 80h)
        mov bp, G_CYL
        test dl, dl
        jz .g
        mov bp, G1_CYL
.g:     mov [ds:bp], bx         ; (BP addresses SS by default: the segment override is needed)
        xor ax, ax
        mov al, cl
        mov [ds:bp + 2], ax
        mov al, ch
        mov [ds:bp + 4], ax
        mov [ds:bp + 6], di
        mov [ds:bp + 8], si
        mov al, [HD_CUR]
        xor dh, dh
        mov bx, dx
        mov [bx + HD_UNIT], al  ; fixed disk 80h + DL is this unit
        mov bl, al
        xor bh, bh
        mov byte [bx + HD_ST], 1
        inc byte [HD_PRES]
        pop ds
%ifdef HD_MUL
        call hd_mult            ; 0.96: BL = the unit. (An MFM unit comes here without IDENTIFY data: its HD_BLK is 0 and nothing is sent)
%endif
        mov al, dl
        add al, '0'
        push ax
        mov si, s_hd
        call puts
        pop ax
        call putc
        mov si, s_hdc
        call puts
%ifdef M19_NO_DISKMB
        pop ax
        call print_dec
        pop si
        pop di
%else
        pop dx                  ; v0.95: DX:AX = sectors / 2048, 17 bits: from 64 GB up the MB don't fit in AX (80 GB read as 10783 MB)
        pop ax
        mov cx, dx
        shr ax, 11
        shl cx, 5
        or ax, cx
        shr dx, 11
        call print_decl
%endif
        mov si, s_mb
%ifndef M14_NO_A15
        PV mov bl, [HD_CUR]     ; M14 A15: the D43 line says when the disk is served in CHS mode
        xor bh, bh
        PV cmp byte [bx + PH_HDS], 0
        je .mbl
        mov si, s_mbc
.mbl:
%endif
        jmp puts
.r:     ret

; M5b: INT 41h (drive 0) and INT 46h (drive 1) fixed-disk parameter tables, standard 16-byte AT format, built from the
; auto-detected geometry. M9d: the INT 41h table is in RAM (private block PRIV_SEG:T41, priv.inc: the geometry is detected at POST, so a ROM
; table cannot hold it; it used to be at C0h, whose last two bytes sat on the standard day counter 40:CE). M12 (D45): the INT 46h table is built the
; same way (PRIV_SEG:T46) from the geometry of fixed disk 81h when there is one; with a single disk INT 46h still points at a table of zeros in ROM.
; Vectors are set at every POST, disk or no disk (a disk-less table is all zeros: cylinders 0). Layout: 00 cyl(w) 02 heads
; 03 res(w) 05 write-precomp(w, FFFFh = none) 07 ECC 08 control (bit 3 set when heads > 8) 09-0B timeouts 0C landing
; zone(w, = cylinders) 0E sectors/track 0F res.
t46_rom: times 16 db 0
hd_tables:
        push ax
        push cx
        push si
        push di
        push es
        push ds
        PSEGA        ; M9d2: the INT 41h table lives in the private block (PRIV_SEG:T41), not in the BDA
        mov es, ax
        mov ds, ax
        cld
        mov di, T41
        mov cx, 8
        xor ax, ax
        rep stosw               ; zero the INT 41h table (16 bytes)
        mov di, T46
        mov cx, 8
        rep stosw               ; ... and the INT 46h one
%ifndef BUG_NOHDTAB
        mov di, T41
        mov si, G_CYL
        call .one
        cmp byte [HD_PRES], 2
        jb .v
        mov di, T46
        mov si, G1_CYL
        call .one
.v:     xor ax, ax
        mov es, ax
%ifdef BUG_HD41_LATE                    ; RED fixture (M12): the pre-M12 vector writes after the option-ROM scan (they overwrite a disk ROM's INT 41h / 46h)
        mov word [es:0x41 * 4], T41
        PSEGM [es:0x41 * 4 + 2]
        mov word [es:0x46 * 4], t46_rom
        mov word [es:0x46 * 4 + 2], 0xF000
%endif                                  ; M12 (D42): INT 41h / 46h are installed before the scan (ivt.asm ivt_settle); this routine fills the tables
%ifndef BUG_NOT46
        cmp byte [HD_PRES], 2           ; M12 (D45 + D42 ownership, at integration): a second fixed disk repoints INT 46h at its private table,
        jb .done                        ; but only while INT 46h still holds Atlas's own default (a disk ROM's INT 46h survives; D59 moves disk init
        cmp word [es:0x46 * 4 + 2], 0xF000 ; before the late scan, after which this check is a no-op guard)
        jne .done
        cmp word [es:0x46 * 4], t46_rom
        jne .done
        mov word [es:0x46 * 4], T46
        PSEGM [es:0x46 * 4 + 2]
%endif
%endif
.done:  pop ds
        pop es
        pop di
        pop si
        pop cx
        pop ax
        ret
%ifndef BUG_NOHDTAB
.one:   mov ax, [si]            ; DS = ES = PRIV_SEG; SI = geometry (cyl, heads, spt), DI = the 16-byte table
        mov [di], ax
        mov [di + 0x0C], ax     ; landing zone = last cylinder count
        mov ax, [si + 2]
        mov [di + 2], al
        mov word [di + 5], 0xFFFF
        cmp al, 8
        jbe .nc
        mov byte [di + 8], 0x08
.nc:    mov al, [si + 4]
        mov [di + 0x0E], al
        ret
%endif
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-96 D281): the M18 text
s_hd:   db 'Fixed disk ', 0
%else
s_hd:   db 'Hard disk ', 0
%endif
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_hd0:  db 'Fixed disk 0: ', 0
%else
s_hd0:  db 'Hard disk 0: ', 0
%endif
s_hdc:  db ': ', 0
s_mb:   db ' MB', 13, 10, 0
s_none: db 'none', 13, 10, 0
%ifndef M18_NO_FD13
; hd_unm: M18 FD-13: the unit BL (0-3) in a POST line: "Secondary " for units 2-3, then "ATA master" or "ATA slave". Clobbers AL, SI.
hd_unm: test bl, 2
        jz .m
        mov si, s_sec
        call puts
.m:     mov si, s_atam
        test bl, 1
        jz .p
        mov si, s_atas
.p:     jmp puts
s_sec:  db 'Secondary ', 0
%endif
%ifdef M18_NO_IDEW
s_atam: db 'ATA master', 0
s_atas: db 'ATA slave', 0
s_nolba: db ': unsupported, ATA LBA unavailable: ', 0
%else
s_atam: db 'IDE master', 0             ; M18 D225 (AR-46 item 3): "IDE" in user-visible text; -DM18_NO_IDEW keeps the M17 "ATA" words
s_atas: db 'IDE slave', 0
s_nolba: db ': unsupported, IDE LBA unavailable: ', 0
%endif
%ifndef M14_NO_A15
s_mbc:   db ' MB, CHS', 13, 10, 0
s_cgeo:  db ': unsupported, CHS geometry out of range: ', 0
s_c91:   db ': unsupported, INITIALIZE (91h) refused: ', 0
%endif
%ifdef M15_NO_UXP
s_nrdy:  db ': not ready (no answer within the POST limit)', 13, 10, 0
%else
s_nrdy:  db ': no answer (timed out)', 13, 10, 0
%endif
%ifdef M15_NO_UXP2             ; M15 UXP2 UX-P-03 (D98): plain words for the packet-device refusal (it follows "ATA master" / "ATA slave")
s_b15:   db ': IDENTIFY word 0 bit 15 set (packet device), not a fixed disk', 13, 10, 0
%else
s_b15:   db ': packet (ATAPI) device, not a fixed disk', 13, 10, 0
%endif
%ifndef BUG_G1_M13
%ifdef M18_NO_IDEW
s_flt:   db 'ATA channel: no device (bus reads ', 0
%else
s_flt:   db 'IDE channel: no device (bus reads ', 0     ; M18 D225 (AR-46 item 3): "IDE" in user-visible text; -DM18_NO_IDEW keeps the M17 "ATA" words
%endif
s_fltc:  db 'h, ', 0
s_flte:  db 'h)', 13, 10, 0
%endif
