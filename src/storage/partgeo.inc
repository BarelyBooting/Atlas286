; SPDX-License-Identifier: MIT
; Included once, by src/core/entries.asm, inside its block (label part_geo) in the gap at F000:E73C.
; v0.95: part_geo -- the geometry a disk was partitioned with under another BIOS. POST only (hd_unit), for a unit addressed by LBA. Reads two sectors, writes none.
;   in   SI:DI = N, BP = C, DL = H, DH = S: the geometry Atlas gives this disk. ES = SS = 0. The unit is HD_CUR
;   out  the same, or BP, DL, DH = the geometry the disk was partitioned with and PH_SPT = 1 for the unit. Clobbers AX, BX, CX
; It is taken only when it is CERTAIN and differs from H, S. S and H come from the boot sector of the first used partition (its BIOS parameter block, which must
; also name the partition's start), and every used entry of the MBR must prove them: it ends with sector S and head H - 1, past cylinder 0, and that end, turned
; into an LBA with S and H, is the entry's start + size - 1. Then no other pair fits: one that has the end's head and sector in range is at least as large in
; both, and past cylinder 0 the end's LBA grows with either. A disk partitioned elsewhere but formatted here, or not with FAT, stays as it is. An end beyond
; cylinder 1023 is cut off in the entry, so it does not fit its LBA. Setup: Drives page, CMOS 3Bh bit 7 = off.
        test    byte [es:SHB + 0x3B], 0x80
        jnz     .r
        push    ds
        PDS
        mov     bl, [HD_CUR]
        xor     bh, bh
        pusha
        mov     byte [bx + HD_ST], 1    ; the unit takes LBA commands from here on (m3a_ata_devsel); hd_unit exposes it in a moment
        xor     si, si
        mov     di, si
        mov     bx, 0x7C00              ; the MBR, where nothing lives until INT 19h
        call    .rd
        jc      .no
        mov     bp, 0x7DAE
.f:     add     bp, 16                  ; the first entry in use. BP addresses through SS = 0
        cmp     bp, 0x7DFE
        jae     .no
        cmp     byte [bp + 4], 0        ; its type
        je      .f
        mov     di, [bp + 8]
        mov     si, [bp + 10]
        mov     bh, 0x7E                ; its boot sector, behind the MBR
        call    .rd
        jc      .no
        cmp     di, [es:0x7E1C]         ; "hidden sectors" (the low word: DOS 3 has no more)
        jne     .no
        mov     word [GW_CYL], M3A_MAX_CYL
        mov     ax, [es:0x7E18]
        mov     [GW_SPT], ax
        mov     ax, [es:0x7E1A]
        mov     [GW_HDS], ax
.e:     cmp     byte [bp + 4], 0
        je      .nx
        mov     al, [bp + 5]            ; the end's head. FFh: 256 heads, which no DOS starts from, become 0 and match nothing
        inc     al
        xor     ah, ah
        cmp     ax, [GW_HDS]
        jne     .no
        mov     ax, [bp + 6]            ; its sector and cylinder
%ifndef BUG_PGEO_CYL0                   ; RED fixture: an end in cylinder 0 is believed, which any number of heads fits
        test    ax, 0xFFC0
        jz      .no
%endif
        and     ax, 0x3F
        cmp     ax, [GW_SPT]
        jne     .no
        sub     bp, 6                   ; chs2lba (int13.asm) reads head, sector, cylinder at BP + 11, as INT 13h's frame has them
        call    chs2lba
        lea     bp, [bp + 6]
        jc      .no
%ifndef BUG_PGEO_NOLBA                  ; RED fixture: the end's CHS believed without its LBA
        sub     di, [bp + 8]
        sbb     si, [bp + 10]
        inc     di
        jnz     .z
        inc     si
.z:
        cmp     di, [bp + 12]
        jne     .no
        cmp     si, [bp + 14]
        jne     .no
%endif
.nx:    add     bp, 16
        cmp     bp, 0x7DFE
        jb      .e
        popa
        mov     cl, [GW_HDS]
        mov     ch, [GW_SPT]
        cmp     cx, dx
        je      .ds                     ; Atlas's own: the disk was set up here, or by a BIOS of the same mind
        mov     byte [bx + PH_SPT], 1
        mov     al, ch
        mul     cl
        xchg    ax, bp
        call    m3a_cyls
        mov     bp, bx
        mov     dx, cx
        jmp     short .ds
.no:    popa
.ds:    pop     ds
.r:     ret
.rd:    mov     al, 1                   ; sector SI:DI to 0:BX. CF set: not read, or no 55AAh
        call    m3a_ata_read
        jc      .x
        cmp     word [es:bx + 510], 0xAA55
        je      .x
        stc
.x:     ret
