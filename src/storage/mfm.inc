; SPDX-License-Identifier: MIT
; Atlas 286, 0.95: ST-506/412 (MFM) hard disks on a 16-bit AT controller of the WD1003 class, 1F0h-1F7h / 3F6h, polled, primary channel only.
; Own code, written from hardware manuals: IBM's AT Fixed Disk and Diskette Drive Adapter reference (1984), Western Digital's WD1003-WA2, WD1003V-MM1/MM2 and
; WD1006-WAH OEM manuals, Seagate's ST-225 OEM manual. First target: the WD1003-WA2. Design: a drive is used only when Setup has its type set by hand; nothing here guesses a geometry.
;
; Three blocks in the gaps of the fixed region: MF_PART1 = the driver, MF_PART2 = what only POST runs, MF_PART3 = POST's texts and names (src/core/entries.asm includes this file three times).
; How it hangs on the IDE code (src/core/int13.asm), so that code stays as it was for every IDE disk:
;   hd_unit      a unit that reads status 00h goes to mf_abs, one that refuses IDENTIFY to mf_abo; without a type set by hand both end where they did before
;   int13        every fixed-disk call passes mf_int: a disk with an MFM row in use is answered here, any other goes back (int13.mfb)
;   hd_reset     sends 91h through mf_idp, which adds a Restore for an MFM drive (the reset loses its step rate)
;   hd_init      builds the INT 41h/46h tables through mf_tables, which puts the drive's own row there
; Rows: MF_ROW in the private block (src/core/priv.inc), 16 bytes for unit 0 and unit 1, the layout of the INT 41h table; the last byte (0 in that table) holds
; the type number and is 0 when the unit is not an MFM drive in use.
; STEP RATE. Codes 0h-Dh mean the same on every card (0h = 35 us, then 0.5 ms a code: 6h = 3.0 ms, 7h = 3.5 ms); Eh and Fh are 7.0 and 7.5 ms on IBM's card but
; 3.2 and 16 us on Western Digital's, so they are never sent. An ST-225 takes steps 5 to 200 us apart (it buffers them) or 3 ms and more apart and may lose steps
; in between (OEM manual, page 17), so 1h-5h are never sent either. Older drives have no buffer and need the slow kind. So: 35 us, but only when each drive has
; shown at POST that it arrives where it should (mf_try, a Verify, which reads); else 3.5 ms, which every drive takes (MF_SR = 7). A lost step cannot damage data
; in a read or a write: the controller compares the cylinder in the ID field first. Format does not, so mf_track always steps at 3.5 ms. A Restore waits for
; the drive's seek complete between steps, at any code.
; STATUS. Only busy, ready and DRQ are taken as the present state. Write fault, seek complete and "corrected" are the drive's live lines on some cards but on the
; WD1006-WAH they are set by its processor when a sector is transferred (engineering specification, page 15), so they are read at the end of a command only,
; and a missing seek complete costs a second and is no error: the command itself aborts when the drive cannot do it.
; STATUS PORT. On IBM's adapter 3F6h is "a four bit write only register" (page 15; the table on page 36 leaves its Read column empty) and the status is at 1F7h
; alone; a status to read at 3F6h came with later cards (WD1003-WA2 6-4, WD1003V 11, WD1006-WAH 5.3.1). 1F7h is on all of them, so with a type set by hand every
; status is read there: here, and in the routines of ata.inc and int13.asm that this driver shares with IDE (ATP STAT, ata_pSTAT). "A read of the status register
; clears interrupt request 14" (IBM page 5): nobody waits for one, every command is polled with 3F6h bit 1 set, and a request left behind would come through when
; a program sets that bit to 0 (WD1003V 15). The four reads after a command (m3a_ata_settle) are the same time at either port.
; An IDE disk without a type set by hand is read at 3F6h as before, the same reads in the same order.
; Register rule: DS = the private block in every mf_ routine that is not a hook. ATP (ata.inc) changes only DX.
%ifndef MF_CYL
MF_CYL  equ 0
MF_HDS  equ 2
MF_PRE  equ 5
MF_CTL  equ 8
MF_SPT  equ 14
MF_TYP  equ 15
MF_S1   equ 37                  ; PIT wraps of 27.46 ms: 1 s,
MF_S20  equ 730                 ; 20 s: one command; the controller's own retries can run through a whole recalibration
MF_S45  equ 1639                ; 45 s: a Restore, 1023 steps of up to 40 ms
%endif

%ifdef MF_PART1
; ---- INT 13h -------------------------------------------------------------------------------------------------------------------------------------------
mf_int: push ds                 ; from int13.hd: AL = the fixed disk's index, DS = 40h, BP = the frame. AL is kept for int13.mfb
%ifdef M19_NO_ENTRYSEG
        PDS
%else
        push es                 ; int13.hd has ES on the private block
        pop ds
%endif
        xor ah, ah
        mov bx, ax
        mov bl, [bx + HD_UNIT]
        cmp bl, 2
        jae .no
        shl bx, 4
        cmp byte [bx + MF_ROW + MF_TYP], 0
        jne .mf
.no:    pop ds
        jmp int13.mfb
.mf:    pop cx                  ; DS stays on the private block from here
        call hd_sel
        add bx, MF_ROW          ; BX = the drive's row
%ifdef HD_SMALL
%ifndef BUG_SMALL_MFMCUR        ; RED fixture: without it
        mov [bp + 7], bl        ; not 0 (60h, 70h): int13.out puts HD_CUR back, which Diagnose moves
%else
        mov byte [bp + 7], 0
%endif
%endif
        mov al, [MF_FK]         ; the last formatted drive and head group: another drive in between means a Restore before the next Format (IBM manual, page 10)
        shr al, 1
        cmp al, [HD_CUR]
        je .k
        mov byte [MF_FK], 0xFF
.k:     mov al, [bp + 15]
        cmp al, 0x15
        ja .bad                 ; no EDD (41h-48h): the AT disk calls only
        cbw
        mov si, ax
        add si, si
        jmp [cs:si + .tab]
%ifdef SET97_ON
%define MF_WR bs_mfwr
%define MF_WRL bs_mfwrl
%else
%define MF_WR .wr
%define MF_WRL .wrl
%endif
.tab:   dw .rst, .st, .rd, MF_WR, .vf, .fmt, .bad, .bad, .par, .idp, .rdl, MF_WRL, .sk, .rst0, .bad, .bad, .rdy, .rcl, .bad, .bad, .dgn, .typ
.bda:   push 0x40
        pop ds
        ret
.rst:   call .bda
        jmp int13.reset0
.rst0:  jmp int13.reset
.st:    call .bda
        jmp int13.getst
.par:   dec word [GW_CYL]       ; the last cylinder is kept back for diagnostics, as an AT does; it can still be addressed
        call .bda
        jmp int13.params
.typ:   mov ax, [GW_HDS]        ; the same for the sector count
        mul word [GW_SPT]
        sub [GW_TOTLO], ax
        sbb [GW_TOTHI], dx
        jmp int13.type
%ifndef SET97_ON                ; 0.96: writes enter at bs_mfwr and bs_mfwrl (src/storage/bswarn.inc): this block is full
.wrl:   mov dl, 5
        jmp short .io
%endif
.rdl:   mov dl, 4
        jmp short .io
%ifndef SET97_ON
.wr:    mov dl, 1
        jmp short .io
%endif
.vf:    mov dl, 2
        jmp short .io
.bad:   mov ah, 0x01
.fail:  jmp int13.fail
.e09:   mov ah, 0x09
.e0:    mov byte [bp + 14], 0   ; refused before any command: no sector done
        jmp short .fail
.rd:    xor dl, dl
.io:    mov al, [bp + 14]       ; DL = mode: bit 0 write, bit 1 verify, bit 2 with the 4 ECC bytes. AL = count
        test al, al
        jz .bad
        cmp al, 128
        ja .e09
        xor ah, ah
        mov cx, ax
        test dl, 2
        jnz .pos
        push dx
        push cx
        mov bx, 512
        test dl, 4
        jz .z
        mov bl, 4
        inc cx                  ; (for bufchk: 516 * n is below 512 * (n + 1))
.z:     mul bx
        mov bx, [bp + 8]
        and bx, 15
        dec bx
        add ax, bx
        adc dx, 0
        test bx, bx
        jns .z1
        dec dx                  ; (BX was -1)
.z1:    test dx, dx             ; the bytes must fit one segment once ES:BX is normalised
        jnz .z9
        call mf_buf
        jnc .z2
.z9:    stc
.z2:    pop cx
        pop dx
        jc .e09
.pos:   push bx
        push cx
        push dx
        call chs2lba            ; SI:DI
        pop dx
        pop cx
        pop bx
        mov ah, 0x04
        jc .e4
        push dx
        mov ax, di
        mov dx, si
        add ax, cx
        adc dx, 0
        sub ax, [GW_TOTLO]
        sbb dx, [GW_TOTHI]
        jc .in
        or ax, dx
.in:    pop dx
        jz .in1
        mov ah, 0x04
        jnc .e4
.in1:   push dx
        call mf_xf
        pop dx
        test dl, 2
        jnz .vx                 ; a verify leaves AL alone
        sub [bp + 14], cl
.vx:    test ah, ah
        jnz .fail
.ok:    jmp int13.ok
.e4:    test dl, 2
        jnz .fail
        jmp .e0
.sk:    call mf_cyl
        jc .f40
        mov cl, [MF_SR]
        call mf_seek
        jmp short .r
.rdy:   call mf_sel
        jc .f1
        ATP STAT
        in al, dx
        test al, M3A_ST_DF
        jz .ok
        mov ah, 0xCC
        jmp short .f1
.rcl:   call mf_sel
        jc .fail
        call mf_rcal
.r:     jnc .ok
.f1:    jmp .fail
.f40:   mov ah, 0x40
        jmp short .f1
.dgn:   call mf_sel
        jc .f1
        call hd_edd
        jc .f20
        mov byte [HD_CUR], 0    ; Diagnose loses both drives' parameters
.d1:    call mf_row
        cmp byte [bx + MF_TYP], 0
        je .d2
        call mf_par
        jc .f20
.d2:    inc byte [HD_CUR]
        cmp byte [HD_CUR], 2
        jb .d1
        jmp .ok
.f20:   mov ah, 0x20
        jmp short .f1
.idp:   xor ax, ax              ; 09h: the numbers in the INT 41h / 46h table the caller left become the drive's
        mov es, ax
        mov si, 0x41 * 4
        test byte [bp + 10], 1
        jz .p1
        mov si, 0x46 * 4
.p1:    les di, [es:si]
        mov cx, [es:di + MF_CYL]
        mov dl, [es:di + MF_HDS]
        mov dh, [es:di + MF_SPT]
        call mf_geok
        jc .f07
        mov [bx + MF_CYL], cx
        mov [bx + MF_HDS], dl
        mov [bx + MF_SPT], dh
        mov ax, [es:di + MF_PRE]
        mov [bx + MF_PRE], ax
        mov di, G_CYL
        test byte [bp + 10], 1
        jz .p2
        mov di, G1_CYL
.p2:    mov [di], cx
        xor ax, ax
        mov al, dl
        mov [di + 2], ax
        mov dl, dh
        xor dh, dh
        mov [di + 4], dx
        push dx
        mul cx                  ; at most 1024 * 16: one word
        pop dx
        mul dx
        mov [di + 6], ax
        mov [di + 8], dx
        call mf_par
        jc .f07
        jmp .ok
.f07:   mov ah, 0x07
        jmp .f1
%ifdef M19_NO_MFMFMT
.fmt:   mov ah, 0x0C            ; as an IDE disk answers
        jmp .f1
%else
.fmt:   call mf_cyl             ; 05h: the caller's table, ES:BX = a flag (00h good, 80h bad) and a sector number for each sector of the track
        jc .fb
        push ax
        mov cx, 1
        call mf_buf
        pop ax
        jc .fmt9
        mov si, bx
        call mf_row
        push si
        mov cl, [bx + MF_SPT]
        xor ch, ch
.f2:    mov dx, [es:si]
        add si, 2
        test dl, 0x7F
        jnz .f3
        dec dh
        cmp dh, [bx + MF_SPT]
        jae .f3
        loop .f2
.f3:    pop si
        test cx, cx
        jnz .fb                 ; an entry that is not in the manual: nothing is sent
%ifdef SET97_ON
        call bs_mfmt            ; 0.96: the boot sector write warning; DH = the head
        jc .f1
%else
        mov dh, [bp + 11]
%endif
        call mf_track
        jmp .r
.fmt9:  mov ah, 0x09
        jmp .fail
.fb:    jmp .bad
%endif

mf_cyl:                         ; the frame's cylinder and head: AX = cylinder, DH = head; CF set = not on this drive. BX = row
        mov al, [bp + 13]
        mov ah, [bp + 12]
        shr ah, 6
        mov dh, [bp + 11]
        cmp ax, [bx + MF_CYL]
        cmc
        jc .x
        cmp dh, [bx + MF_HDS]
        cmc
.x:     ret

mf_buf:                         ; the frame's ES:BX, normalised (BX below 16, or a segment of FFFFh for the HMA); CX = its length in 512 bytes. CF set = refused. Uses AX, DX
        mov es, [bp + 16]
        mov bx, [bp + 8]
        call bufchk
        jc .x
        mov ax, es
        mov dx, bx
        shr dx, 4
        and bx, 15
        add ax, dx
        jnc .s
        inc ax
        shl ax, 4
        or bx, ax
        mov ax, 0xFFFF
.s:     mov es, ax
        clc
.x:     ret

mf_geok:                        ; CX = cylinders, DL = heads, DH = sectors: CF set = outside 1-1024, 1-16, 1-63. Uses AX
        mov ax, cx
        dec ax
        cmp ax, 1024
        cmc
        jc .x
        mov al, dl
        dec al
        cmp al, 16
        cmc
        jc .x
        mov al, dh
        dec al
        cmp al, 63
        cmc
.x:     ret

; ---- the controller ------------------------------------------------------------------------------------------------------------------------------------
mf_row: xor bx, bx              ; BX = the row of unit HD_CUR (0 or 1)
        mov bl, [HD_CUR]
        shl bx, 4
        add bx, MF_ROW
        ret

mf_hold:                        ; hd_srst's second settle, made longer when an MFM drive is in use: the WD1006-WAH wants its reset held for 10 us, the WD1003-WA2
        call m3a_ata_settle     ; for 6.5. With IDE disks only it stays what it was. Clobbers AX
        PV cmp byte [MF_SP], 0  ; (POST's own reset included)
%ifndef BUG_MFM_HOLD            ; RED fixture: the long reset for every disk
        jz .x
%endif
        call m3a_ata_settle
        call m3a_ata_settle
.x:     ret

; mf_w20, mf_w45, mf_w1, mf_w01: read the status until (status AND AH) = AL, at most 20 s, 45 s, 1 s, 0.1 s. -> AL = the status, CF set = it never was. Keeps the rest.
mf_st:  call m3a_ata_settle     ; after a command: wait for not busy
mf_nb:  mov ax, M3A_ST_BSY << 8
mf_w20: push cx
        mov cx, MF_S20
        jmp short mf_w
mf_w45: push cx
        mov cx, MF_S45
        jmp short mf_w
mf_w01: push cx
        mov cx, 4               ; 0.08-0.11 s
        jmp short mf_w
mf_w1:  push cx
        mov cx, MF_S1
mf_w:   push bx
        push dx
        push si
        push di
        push bp
        mov bx, ax
        mov si, cx              ; SI = wraps, BP = passes of 2048 reads (at 0.92 us a read, longer than the wraps): the bound that needs no timer
        mov bp, cx
        shl bp, 4
        call m3a_pit_read
        mov di, ax
        ATP STAT
.o:     mov cx, 2048
.i:     in al, dx
        mov ah, al
        and ah, bh
        cmp ah, bl
        je .x                   ; (CF clear)
        loop .i
        call m3a_pit_charge
        jc .x
        dec bp
        jnz .o
        stc
.x:     pop bp
        pop di
        pop si
        pop dx
        pop bx
        pop cx
        ret

mf_dh:                          ; select the unit HD_CUR. Bit 3 of 3F6h: 1 = the fourth head line; 0 = on IBM's card and the WD1003-WA2 that wire is reduced write
        call m3a_ata_devsel     ; current (IBM page 5, WA2 page 6-7), so it follows the drive. The WD1006-WAH has a jumper for it and ignores the bit. Keeps AH
        ATP DRVHEAD
        out dx, al
        mov al, 2
        cmp byte [bx + MF_HDS], 8
        jbe .s
%ifndef BUG_MFM_HS3             ; RED fixture: heads 8 up never enabled
        mov al, 0x0A
%endif
.s:     ATP ALTSTAT
        out dx, al
        ret

mf_sel:                         ; BX = row: select the unit and see that it can take a command. CF set = AH = the INT 13h status. Uses AX, DX
        call mf_nb
        jc .to
        call mf_dh
        call mf_st
        jc .to
        test al, M3A_ST_DRDY
        mov ah, 0xAA
        jnz mf_sc
.f:     stc
        ret
.to:    mov ah, 0x80
        stc
        ret
mf_sc:  mov ax, M3A_ST_DSC << 8 | M3A_ST_DSC
        call mf_w1              ; a seek may still be running
        clc
        ret

mf_end: call mf_st              ; the end of a command with no data left: CF set = AH = the INT 13h status
        jc mf_sel.to
        test al, M3A_ST_ERR | M3A_ST_DF
        jnz mf_err
        ret
mf_err: test al, M3A_ST_ERR     ; AL = a status with ERR or write fault: AH = the INT 13h status, CF set (map_reason looks for a write fault behind an abort)
        mov ah, 0xCC
        jz mf_sel.f
        ATP ERROR
        in al, dx
        mov ah, M3A_RSN_ERR
        call map_reason
        stc
        ret

mf_pre:                         ; 1F1h: a quarter of the cylinder where write precompensation starts; FFh = never. BX = row
        mov ax, [bx + MF_PRE]
        shr ax, 2
        cmp ax, 0xFF
%ifdef BUG_MFM_PRE              ; RED fixture: the cylinder itself, not a quarter of it
        mov ax, [bx + MF_PRE]
%endif
        jb .o
        mov al, 0xFF
.o:     ATP ERROR
        out dx, al
        ret

mf_rcal:                        ; the selected unit: Restore, which also sets the step rate for the seeks inside reads and writes. CF set = AH
        ATP CMD
        cmp byte [MF_SR], 0
        jne .s
        mov al, 0x10
        out dx, al
        je .w                   ; always: the flags are still those of CMP. (Here and at the other pairs of commands a plain JMP would hide the
                                ; second OUT from the byte check of tools/safehw_scan.py, which reads backwards from it)
.s:     mov al, 0x17
        out dx, al
.w:     call m3a_ata_settle
        mov ax, M3A_ST_BSY << 8
        call mf_w45
        jc mf_sel.to
        test al, M3A_ST_ERR
        jnz mf_err
        jmp short mf_sc

mf_seek:                        ; AX = cylinder, DH = head, BX = row, CL = 0 for the fast step rate: Seek, and wait for the heads. The task file keeps the cylinder and the head. CF set = AH
        push dx
        push ax
        call mf_sel
        pop di
        pop dx
        jc .x
        push dx
        ATP LBA1
        mov ax, di
        out dx, al
        inc dx
        mov al, ah
        out dx, al
        pop ax
        call m3a_ata_devsel
        or al, ah
        ATP DRVHEAD
        out dx, al
        ATP CMD
        test cl, cl
        jnz .s
        mov al, 0x70
        out dx, al
        jz .w                   ; always, as in mf_rcal
.s:     mov al, 0x77
        out dx, al
.w:     call mf_st
        jc mf_sel.to
        test al, M3A_ST_ERR
        jnz mf_err
        jmp mf_sc
.x:     ret

mf_par:                         ; 91h and a Restore for the unit HD_CUR; BX = row. CF set = no
        call mf_dh
        mov al, [bx + MF_HDS]
        mov ah, [bx + MF_SPT]
        push bx
        mov bl, [HD_CUR]
        xor bh, bh
        mov [bx + PH_HDS], al
        mov [bx + PH_SPT], ah
        call hd_idp
        pop bx
        jc .x
        mov byte [MF_FK], 0xFF
        call mf_sel
        jc .x
        call mf_rcal
.x:     ret

ata_pSTAT:                      ; ATP STAT: DX = where the status of the channel of HD_CUR is read. Keeps the flags and the rest. (With M19_BASEMEM, DS = the private block, as for
        push ax                 ; the other ata_p routines)
        lahf                    ; the flags in AH, not PUSHF and POPF: a POPF with interrupts off is not safe on early 80286 steppings (tests/test_popf.py)
%ifdef M19_BASEMEM
        mov al, [HD_CUR]
        cmp al, [MF_SP]
%else
        PV mov al, [HD_CUR]
        PV cmp al, [MF_SP]
%endif
        mov dx, M3A_ATA_STATUS
%ifndef BUG_MFM_ALTST           ; RED fixture: at 3F6h whatever the card
        jb .s
%endif
        call ata_pALTSTAT
.s:     sahf                    ; (OF is not kept: no caller looks at it)
        pop ax
        ret

mf_idp:                         ; hd_reset's call of hd_idp (BL = unit, AL = heads, AH = sectors): the same for an MFM drive, with its Restore. Clobbers AX, DX as hd_idp does
        push ds
        PDS
        cmp bl, 2
        jae .i
        push bx
        shl bx, 4
        cmp byte [bx + MF_ROW + MF_TYP], 1
        pop bx
        jc .i
        push bx
        push word [HD_CUR]
        mov [HD_CUR], bl
        call mf_row
        call mf_par
        pop bx
        mov [HD_CUR], bl
        pop bx
        pop ds
        ret
.i:     pop ds
        call hd_idp
        ret

; mf_xf: DL = mode (mf_int.io), SI:DI = the first sector's number, CX = sectors (1-128), ES:BX = the buffer, normalised. One command for all of them: the
; controller goes on over the ends of tracks by itself. -> AH = INT 13h status, CX = the sectors not done. A corrected read is complete and answers 11h.
mf_xf:  push bp
        push bx
        push dx
        push cx
        call mf_row
        call mf_sel
        jc .sf
        call mf_pre
        pop cx
        call hd_tf              ; the task file; 1F6h with it
        pop bx
        mov bh, bl              ; BH = mode; BL: bit 0 = a sector has gone out, bit 2 = one was corrected
        xor bl, bl
        pop di
        mov si, di
        test bh, 1
        jnz .w
        test bh, 2
        jnz short .v            ; (short said here: NASM may settle on the long form, and this block is full)
        ATP CMD
        test bh, 4
        jnz .rl
        mov al, 0x20
        out dx, al
        jz .r                   ; always, as in mf_rcal
.rl:    mov al, 0x22
        out dx, al
.r:     call mf_st
        jc .to
        mov bp, ax              ; the status before the transfer
        test al, M3A_ST_DRQ
        jz .rx
        pushf
        cli
        push cx
        mov cx, 256
        ATP DATA
        cld
        rep insw
        pop cx
        POPF_I
        test bh, 4
        jz .rx
        push cx
        mov cx, 4               ; the ECC bytes, one by one, each behind its own look at DRQ
.r4:    call .drq
        jc .rt
        ATP DATA
        in al, dx
        stosb
        loop .r4
        pop cx
.rx:    mov ax, bp
        test al, M3A_ST_ERR
        jnz .er
        test al, M3A_ST_DRQ
        jz .nd
        or bl, al
        loop .r
.ok:    test bl, 4
        mov ah, 0x11
        jnz .x
        xor ah, ah
.x:     pop bp
        ret
.sf:    pop cx                  ; the drive could not take a command: nothing done
        pop dx
        pop bx
        jmp short .x
.nd:    mov ah, 0x20            ; no data and no reason
        jmp .u
.v:     ATP CMD
        mov al, 0x40
        out dx, al
        call mf_st
        jc short .to
        test al, M3A_ST_ERR
        jnz .er
        or bl, al
        xor cx, cx
        jmp short .ok
.w:     ATP CMD
        test bh, 4
        jnz .wl
        mov al, 0x30
        out dx, al
        jz .wn                  ; always, as in mf_rcal
.wl:    mov al, 0x32
        out dx, al
.wn:    call mf_st
        jc .to
        test al, M3A_ST_ERR
        jnz .er
        test bl, 1              ; before the first sector a write fault here may be an old one (see STATUS above); a real one has made the command abort
        jz .w0
        test al, M3A_ST_DF
        jnz .er
.w0:    jcxz .ok1
        test al, M3A_ST_DRQ
        jz .nd
        call mf_out
        test bh, 4
        jz .wx
        push cx
        mov cx, 4
.w4:    call .drq
        jc .rt
        ATP DATA
        mov al, [es:si]
        inc si
        out dx, al
        loop .w4
        pop cx
.wx:    mov bl, 1
        dec cx
        jmp short .wn
.ok1:   xor ah, ah
        jmp .x
.er:    call mf_err
        jmp short .u
.to:    call hd_reset
        mov ah, 0x80
        jmp short .u
.rt:    pop cx
        jmp short .to
.u:     test bl, 1              ; a write is judged one sector late
        jz .x
        inc cx
        jmp .x
.drq:   call m3a_ata_settle
        mov ax, (M3A_ST_BSY | M3A_ST_DRQ) << 8 | M3A_ST_DRQ
        jmp mf_w20

mf_out: push cx                 ; 512 bytes from ES:SI to the controller. SI moves on; keeps CX
        pushf
        cli
        mov cx, 256
        ATP DATA
        cld
        push ds
        push es
        pop ds
        rep outsw
        pop ds
        POPF_I
        pop cx
        ret

%ifndef M19_NO_MFMFMT
mf_track:                       ; format one track: AX = cylinder, DH = head, BX = row, ES:SI = the 512-byte table. The caller has checked all of it. CF set = AH
        push ax
        mov al, dh              ; a Restore first when the drive or the group of heads 0-7 / 8 up is another than last time (IBM manual, page 10)
        shr al, 3
        mov ah, [HD_CUR]
        shl ah, 1
        or al, ah
        cmp al, [MF_FK]
        je .k
        push dx
        push ax
        call mf_sel
        jc .r
        call mf_rcal
.r:     pop dx
        jc .f
        mov [MF_FK], dl
        pop dx
%ifdef BUG_MFM_FMTFAST          ; RED fixture: Format steps as fast as reads do
.k:     pop ax
        xor cl, cl
        jmp short .k1
%else
.k:     pop ax
%endif
        mov cl, 7               ; 3.5 ms a step, whatever the drive has shown: a Format on the wrong cylinder destroys it
.k1:    call mf_seek            ; a drive that cannot move gives its error here: Format itself reports none
        jc .x
        call mf_pre
        ATP SECCNT
        mov al, [bx + MF_SPT]
        out dx, al
        ATP CMD
        mov al, 0x50
        out dx, al
        call m3a_ata_settle
        mov ax, M3A_ST_BSY << 8
        call mf_w01
        jnc .d
%ifndef BUG_MFM_FMTBSY          ; RED fixture: such a controller times out
        test al, M3A_ST_DRQ     ; Still busy after 0.1 s, and DRQ with it: it wants the table and stays busy until it has it. The manuals know no such state ("if this bit is
        jnz .go                 ; set, no other status register bit is valid", IBM page 6); 86Box's WD1003 has it. A real one asks for the table before anything moves
%endif
        call mf_nb              ; (WD1003V page 17), so it is far past this after 0.1 s, and until now this could only end in 80h
        jc .to
.d:     test al, M3A_ST_ERR     ; (a write fault alone may be an old one, see STATUS above)
        jnz mf_err
        test al, M3A_ST_DRQ
        jz .to
.go:    call mf_out
        jmp mf_end
.to:    call hd_reset           ; the controller is stuck: do not leave it with half a Format
        jmp mf_sel.to
.f:     pop dx
        pop dx                  ; (the cylinder; AH = the status)
        stc
.x:     ret
%endif


mf_meas:                        ; cmos_measured writes the disks POST found into the CMOS type bytes; the bytes of a unit whose type was set by hand (3Ch bit 7 =
        pusha                   ; unit 0, bit 6 = unit 1) are put back after it: they are what the user entered, not what was found
        push ds
        push es
        push 0
        pop ds
        push ss
        pop es
        mov si, SHB + 0x12
        sub sp, 28
        mov di, sp
        mov bp, sp
        mov cx, 27              ; 12h-2Ch
        cld
        rep movsb
        call cmos_measured
        push ds
        pop es
        push ss
        pop ds
        mov al, [es:SHB + 0x3C]
%ifdef BUG_MFM_MEAS             ; RED fixture: the types set by hand are overwritten at every start
        xor al, al
%endif
        mov bx, 0xF000          ; BH = the unit's nibble of 12h, BL = the unit
        mov dx, 9               ; its extended type is at 19h + unit, its user table at 1Bh + 9 * unit
.l:     shl al, 1
        jnc .n
        mov ah, [bp]
        and ah, bh
        not bh
        and [es:SHB + 0x12], bh
        not bh
        or [es:SHB + 0x12], ah
        mov si, bp
        xor cx, cx
        mov cl, bl
        add si, cx
        mov ah, [si + 7]
        mov di, cx
        mov [es:di + SHB + 0x19], ah
        mov si, bp
        mov di, SHB + 0x1B
        test bl, bl
        jz .u
        add si, dx
        add di, dx
.u:     add si, dx              ; (1Bh - 12h = 9)
        mov cx, dx
        rep movsb
.n:
%ifdef MFM_OLDTYPE
        call mf_old
%endif
        mov bh, 0x0F
        inc bl
        cmp bl, 2
        jb .l
        add sp, 28
        pop es
        pop ds
        popa
        ret

mf_tables:                      ; hd_init's call of hd_tables: then an MFM disk's own precompensation goes into its INT 41h / 46h table
        call hd_tables
        pusha
        push ds
        push es
        PDS
        push ds
        pop es
        xor bx, bx
.l:     cmp bl, [HD_PRES]
        jae .x
        mov al, [bx + HD_UNIT]
        cmp al, 2
        jae .n
        xor ah, ah
        mov si, ax
        shl si, 4
        add si, MF_ROW
        cmp byte [si + MF_TYP], 0
        je .n
        mov di, T41
        test bl, bl
        jz .c
        mov di, T46
.c:     mov cx, 6               ; up to the landing zone, which stays hd_tables' (no published one for the numbered types); the sector count is there already
        cld
        rep movsw
        mov al, [si + MF_TYP - 12]
        mov [di + MF_TYP - 12], al      ; the last byte, which an AT table keeps 0: the drive type says "an MFM disk of Atlas" (MFMFMT.COM asks for it)
.n:     inc bx
        jmp short .l
.x:     pop es
        pop ds
        popa
        ret
%endif
%ifdef MF_PART3
; ---- used by POST only
mf_line:                        ; BX = row: "Type n, c/h/s" where hd_unit has the IDENTIFY data's model (0:0600 + 54, 40 characters, byte-swapped pairs). Keeps BX
        push es
        xor ax, ax
        mov es, ax
        mov di, 0x600 + 54
        mov cx, 20
        mov ax, '  '
        cld
        rep stosw
        mov di, 0x600 + 54
        mov si, s_mfty
.t:     cs lodsb
        test al, al
        jz .n
        call .c
        jmp short .t
.n:     mov al, [bx + MF_TYP]
        xor ah, ah
        call .d
        mov al, ','
        call .c
        inc di
        mov ax, [bx + MF_CYL]
        call .d
        mov al, '/'
        call .c
        mov al, [bx + MF_HDS]
        xor ah, ah
        call .d
        mov al, '/'
        call .c
        mov al, [bx + MF_SPT]
        xor ah, ah
        call .d
        pop es
        ret
.d:     xor dx, dx              ; AX in decimal
        mov cx, 10
        div cx
        push dx
        test ax, ax
        jz .d1
        call .d
.d1:    pop ax
        add al, '0'
.c:     xor di, 1
        stosb
        dec di
        xor di, 1
        inc di
        ret

mf_port:                        ; hd_init, both checksums and the signature good, ES = 0: a type set by hand for either unit? Then the status is read at 1F7h, unless
        test byte [es:SHB + 0x3C], 0xC0         ; a card's ROM has the disks. Uses AX
        jz .r
        PV mov byte [MF_OK], 1
        call mf_own
        jne .r
        call mf_sp2
.r:     test byte [es:SHB + 0x3B], 4            ; hd_init's own question: "Primary IDE channel: None"?
        ret

s_mfdr: db 'Hard disk controller, drive ', 0
s_mfno: db ': if it is an MFM drive, set its type in Setup', 13, 10, 0
s_mfwt: db ': waiting, Esc skips it', 13, 10, 0
s_mfnr: db ': not ready', 13, 10, 0
s_mferr: db ': track 0 not found', 13, 10, 0
s_mfty: db 'Type ', 0
%endif
%ifdef MF_PART2
; ---- POST ----------------------------------------------------------------------------------------------------------------------------------------------
mf_abs:                         ; hd_unit: m3a_ata_present said no (AL = the status, DS = 40h). 00h on the primary channel, with a type set by hand and a controller
        push ds                 ; that keeps what is written to it: the drive is still starting up (or is not there). Else as before: nothing
        PDS
        test al, al
        jnz .r
        test byte [HD_CUR], 2
        jnz .r
        call mf_cfg
        jc .r
        call mf_row
        mov byte [bx + MF_TYP], 0
        call mf_own
        jne .r                          ; (mf_abo sets it again if the unit then refuses IDENTIFY)
        ATP SECCNT
        mov al, 0x55
        out dx, al
        inc dx
        not al
        out dx, al
        dec dx
        in al, dx
        mov ah, al
        inc dx
        in al, dx
        cmp ax, 0x55AA
        jne .r
        call mf_spin
        jc .r
        pop ds
        jmp hd_unit.sg          ; it is ready now: signature, IDENTIFY and the rest as for any unit
.r:     pop ds
        ret

mf_abo:                         ; hd_unit: IDENTIFY failed (AH = the reason, AL = the Error register, DS = 40h)
        cmp ah, M3A_RSN_ERR
        jne .r0
        test al, M3A_ERR_ABRT
        jz .r0
        push ds
        PDS
        test byte [HD_CUR], 2
        jnz .r
        ATP LBA1                ; a packet device shows its signature again when it refuses IDENTIFY
        in al, dx
        mov ah, al
        inc dx
        in al, dx
        cmp ax, 0x14EB
        je .r
        call mf_cfg
        jnc .t
        ATP STAT
        in al, dx
        and al, M3A_ST_DRDY
        or al, [HD_CUR]
        cmp al, 1
        je .r                   ; no second drive: the controller answers for it, not ready. Nothing to say
        mov si, s_mfno          ; no type: say what is there, use nothing
        mov al, 1
        jmp short .say
.t:     call mf_own
        jne .c                  ; a card's ROM already has INT 13h: the disk is its own affair
        call mf_spin
        jc .c
        call mf_row
        mov dl, [bx + MF_TYP]
        push dx
        call mf_par
        pop dx
        mov si, s_mferr
        jc .bad
%ifndef BUG_MFM_NOTRY           ; RED fixture: 35 us for every drive, unproven
        call mf_try
%endif
        call mf_line            ; the drive's name for the report: "Type 2, 615/4/17"
        mov bp, [bx + MF_CYL]
        mov dl, [bx + MF_HDS]
        mov dh, [bx + MF_SPT]
        xor ax, ax
        mov al, dl
        push dx
        mul bp
        pop dx
        xor cx, cx
        mov cl, dh
        push dx
        mul cx
        mov di, ax
        mov si, dx
        pop dx
        mov bl, [HD_CUR]
        xor bh, bh
        mov byte [bx + PH_HDS], 0       ; hd_unit's line then says "MB", not "MB, CHS"
        pop ds                  ; DS = 40h again
%ifdef BUG_MFM_PGEO             ; RED fixture: the partition table is asked for an MFM disk too
        call hd_unit.lbg
%else
        call hd_unit.lbx        ; the disk's number, geometry, line and state, as for an IDE disk. Not .lbg or .lbh: part_geo is for disks with LBA
%endif
        push ds
        PDS
        call mf_row
        mov al, [bx + MF_HDS]
        mov ah, [bx + MF_SPT]
        mov bl, [HD_CUR]
        xor bh, bh
        mov [bx + PH_HDS], al
        mov [bx + PH_SPT], ah
        mov byte [bx + MF_ST], 3
.r:     pop ds
.r0:    ret
.bad:   mov al, 2
.say:   call mf_say
.c:     call mf_row
        mov byte [bx + MF_TYP], 0
        jmp short .r

mf_alt:                         ; hd_chreset, nothing at 3F6h (BL = what the slave's select read there; it is still selected): does 1F7h say something else? Then this is a
        push ds                 ; controller without an alternate status, with no type set, and it is asked again at 1F7h. The primary channel only, once, and not
        PDS                     ; when a card's ROM has the disks. Uses AX, DX, ES
        mov al, [HD_CUR]
        or al, [MF_SP]
        pop ds
        test al, 2
        jnz mf_sp2.r
        call mf_own
        jne mf_sp2.r
        mov dx, M3A_ATA_STATUS
        in al, dx
        cmp al, bl
        je mf_sp2.r
        pop ax
        push hd_chreset
mf_sp2: PV mov byte [MF_SP], 2
.r:     ret

mf_own:                         ; ZF set = INT 13h is Atlas's. ES = 0 after it
        xor ax, ax
        mov es, ax
        cmp word [es:0x13 * 4 + 2], 0xF000
        ret

mf_try:                         ; BX = row, the heads on cylinder 0: does the drive follow steps of 35 us? Verify (41h, a few turns) one sector a quarter of the way in, on head
        cmp byte [MF_SR], 0     ; 1, then head 0. ID found = yes. A quarter, so that a type with too many cylinders does not drive the heads against the end stop.
        jne .x                  ; No (also an unformatted disk): 3.5 ms from now on, for both drives, since not every manual says the rate is kept per drive
        call mf_sel
        jc .n
        mov cl, 1
.h:     ATP SECCNT
        mov al, 1
        out dx, al
        inc dx
        out dx, al
        mov ax, [bx + MF_CYL]
        shr ax, 2
        inc dx
        out dx, al
        mov al, ah
        inc dx
        out dx, al
        call m3a_ata_devsel
        or al, cl
        inc dx
        out dx, al
        ATP CMD
        mov al, 0x41
        out dx, al
        call mf_st
        jc .n
        test al, M3A_ST_ERR
        jz .x
        ATP ERROR
        in al, dx
        test al, 0x10 | M3A_ERR_ABRT
        jz .x                   ; the cylinder was right, the data was not
        dec cl
        jns .h
.n:     mov byte [MF_SR], 7
        call mf_sel
        jc .x
        call mf_rcal
        ret
.x:     ret

mf_say:                         ; AL = what Setup is to say about the unit (MF_ST), SI = the line's end; "IDE master" / "IDE slave" is not its name: "Drive 0"
        push si
        xor bx, bx
        mov bl, [HD_CUR]
        mov [bx + MF_ST], al
        mov si, s_mfdr
        call puts
        mov al, bl
        add al, '0'
        call putc
        pop si
        jmp puts

mf_spin:                        ; the selected unit has a type set by hand: wait until it is ready, at most 31 s, said after the first; Esc ends it. CF set = not ready
        mov cx, 31
.l:     mov ax, M3A_ST_DRDY << 8 | M3A_ST_DRDY
        call mf_w1
        jnc .x
        cmp cl, 31
        jne .e
        mov al, 2
        mov si, s_mfwt
        call mf_say
.e:     call mt_esc
        test al, al
        jnz .no
        loop .l
.no:    mov al, 2
        mov si, s_mfnr
        call mf_say
        stc
.x:     ret

mf_ctyp:                        ; the type set by hand for unit CL (CH = 0) in the CMOS shadow, ES = 0. CF set = Auto, or a type that is not there. Else AL = the type,
        mov al, [es:SHB + 0x3C] ; DX = cylinders, CL = heads, CH = sectors, DI = precompensation. Uses AX, SI
        shl al, cl              ; bit 7 = unit 0, bit 6 = unit 1
        test al, al
%ifdef BUG_MFM_GUESS            ; RED fixture: no type set by hand, so type 2 is assumed
        mov al, 2
        jns .t
%else
        jns .no
%endif
        mov al, [es:SHB + 0x12]
        test cl, cl
        jnz .n1
        shr al, 4
.n1:    and al, 0x0F
        cmp al, 0x0F
        jne .t
        mov si, cx
        mov al, [es:si + SHB + 0x19]
.t:     mov si, SHB + 0x1B
        cmp al, 47
        je .u
        cmp al, HDT_MAX
        ja .no
        cmp al, 1
        jb .no
        mov ah, 16              ; a numbered type: its row of the ROM table
        push ax
        mul ah
        xchg si, ax
        pop ax
        mov dx, [cs:si + hd_types - 16 + MF_CYL]
        mov cl, [cs:si + hd_types - 16 + MF_HDS]
        mov ch, [cs:si + hd_types - 16 + MF_SPT]
        mov di, [cs:si + hd_types - 16 + MF_PRE]
        clc
        ret
.u:     test cl, cl
        jz .u0
        add si, 9               ; the user type: cylinders (word), heads, precompensation (word), control, landing zone (word), sectors
.u0:    mov dx, [es:si]
        mov cl, [es:si + 2]
        mov di, [es:si + 3]
        mov ch, [es:si + 8]
        clc
        ret
.no:    stc
        ret

mf_cfg:                         ; is a type set by hand for unit HD_CUR, in a CMOS that is good (MF_OK)? CF clear = yes, and its row is filled in. Uses all but BP
        push es
        xor ax, ax
        mov es, ax
%ifndef BUG_MFM_GUESS           ; (the fixture passes this lock and the one in mf_ctyp)
        cmp al, [MF_OK]
        jnc .no
%endif
        mov cl, [HD_CUR]
        xor ch, ch
        call mf_ctyp
        jc .no
        call mf_row
        mov [bx + MF_TYP], al
mov [bx + MF_CYL], dx
        mov [bx + MF_HDS], cl
        mov [bx + MF_SPT], ch
        mov [bx + MF_PRE], di
        xor ax, ax
        mov [bx + 3], ax
        cmp cl, 8
        jbe .f8
        mov al, 8
.f8:    mov [bx + MF_CTL], al
        xchg cx, dx             ; CX = cylinders, DL = heads, DH = sectors
        call mf_geok
        jnc .x
        mov byte [bx + MF_TYP], 0
.no:    stc
.x:     pop es
        ret
%endif
