; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M8 (D14): El Torito CD boot, floppy emulation INT 13h, INT 13h AH=4Bh, extra-device boot order.
; Own code, from the public El Torito 1.0 specification. Needs atapi.inc.
;
; Boot mapping chosen in M8 (documented in docs/M8.md):
;   no emulation:      the image (sector count x 512 bytes) is loaded at the catalog's segment (default 07C0h) and entered
;                      at segment:0 with DL = E0h. E0h answers INT 13h AH=00/01/10/41/42/44/45/46/48/49 with 2048-byte
;                      sectors (first CD-ROM on the channel), independent of El Torito.
;   floppy emulation:  1.2 / 1.44 / 2.88 MB images; INT 13h drive 00h is the CD image, read-only (write and format give
;                      AH=03 write protected). The REAL floppy drives shift up: real A: = 01h, real B: = 02h.
;   hard-disk emulation (media type 4) is refused ("No bootable CD").
;   Zip: a fixed disk, 80h when there is no ATA disk, 81h behind one; booted through INT 13h CHS read of sector 0.
emu_spt: db 0, 15, 18, 36               ; sectors per track by El Torito media type (heads 2, cylinders 80)
emu_bl:  db 0, 2, 4, 5                  ; AH=08 BL drive type (CMOS 10h numbering used by floppy.inc)
s_cd001: db 'CD001'
s_eltor: db 'EL TORITO SPECIFICATION'
s_cdnr:  db 'CD: not ready or no disc', 13, 10, 0
%ifdef M15_NO_UXP
s_cdnb:  db 'CD: no bootable CD (El Torito)', 13, 10, 0
%else
s_cdnb:  db 'CD: no bootable CD', 13, 10, 0
%endif
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_cdbt:  db 'Booting from CD...', 13, 10, 0
%else
s_cdbt:  db 'Starting the CD boot image', 13, 10, 0
%endif
s_zipnb: db 'Zip: not ready or not bootable', 13, 10, 0
s_zipbt: db 'Booting from Zip...', 13, 10, 0

; cmp_rom: compare CX bytes at ROM (CS:SI) with ES:DI. ZF set = equal.
cmp_rom:
.l:     cs lodsb
        scasb
        jne .x
        loop .l
.x:     ret

; boot_extra: CL = 1 (before the A:/C: order) or 2 (after it). Tries the CD and the Zip drive whose Setup mode equals CL
; (CMOS 3Dh bits 3-2 CD, 5-4 Zip: 0 off, 1 first, 2 last). DS = ES = 0. Returns only if nothing booted.
boot_extra:
        push cx
        PV mov al, [BOOT_EXT]
        and al, 0x0C
        shr al, 2
        cmp al, cl
        jne .nocd
        call cd_boot
.nocd:  pop cx
        push cx
        xor ax, ax
        mov es, ax
        PV mov al, [BOOT_EXT]
        and al, 0x30
        shr al, 4
        cmp al, cl
        jne .noz
        call zip_boot
.noz:   pop cx
        ret

zip_boot:
        PV mov dl, [ZIP_DRV]
        test dl, dl
        jz .r
        xor ax, ax
        mov es, ax
        mov ax, 0x0201
        mov bx, 0x7C00
        mov cx, 1
        xor dh, dh
        int 0x13
        jc .f
        cmp word [0x7DFE], 0xAA55
        jne .f
        mov si, s_zipbt
        call puts
        PV mov dl, [ZIP_DRV]
        jmp 0x0000:0x7C00
.f:     mov si, s_zipnb
        call post_say           ; B3: ZIP-NB
        xor ax, ax
        mov es, ax
.r:     ret

; cd_boot: each CD-ROM found at POST, master then slave. Returns only on failure.
cd_boot:
        xor dl, dl
.d:     xor bh, bh
        mov bl, dl
        PV cmp byte [bx + AT_T0], 0x01
        jne .n
        push dx
        call cd_try
        pop dx
.n:     inc dl
        cmp dl, 2
        jb .d
        ret

cd_try:
        push dx
        mov bp, sp
        call atapi_ready
        jc .nr
        xor ax, ax
        mov es, ax
        mov bx, 0x1000                  ; scratch: 0000:1000, 2 KB
        xor si, si
        mov di, 17                      ; Boot Record Volume Descriptor
        mov cx, 1
        mov ax, 0x0200
        mov dl, [bp]
        xor dh, dh
        call blk_xfer
        jc .nb
        xor ax, ax
        mov es, ax
        cmp byte [0x1000], 0
        jne .nb
        cmp byte [0x1006], 1
        jne .nb
        mov di, 0x1001
        mov si, s_cd001
        mov cx, 5
        call cmp_rom
        jne .nb
        mov di, 0x1007
        mov si, s_eltor
        mov cx, 23
        call cmp_rom
        jne .nb
        mov di, [0x1047]                ; boot catalog LBA
        mov si, [0x1049]
        mov bx, 0x1000
        mov cx, 1
        mov ax, 0x0200
        mov dl, [bp]
        xor dh, dh
        call blk_xfer
        jc .nb
        xor ax, ax
        mov es, ax
        cmp byte [0x1000], 1            ; validation entry: header ID 01h, platform 0 (80x86), key bytes 55h AAh
        jne .nb
        cmp byte [0x1001], 0
        jne .nb
%ifndef BUG_NO55AA
        cmp word [0x101E], 0xAA55
        jne .nb
%endif
        xor bx, bx                      ; all 16 words sum to zero
        mov cx, 16
.sum:   add ax, [bx + 0x1000]
        add bx, 2
        loop .sum
%ifndef BUG_NOCSUM
        test ax, ax
        jnz .nb
%endif
        cmp byte [0x1020], 0x88         ; initial/default entry must be bootable
        jne .nb
        mov al, [0x1021]
        and al, 0x0F
        cmp al, 3                       ; 0 no emulation, 1-3 floppy; 4 hard disk is refused
        ja .nb
        PV mov [EM_MT], al
        mov al, [bp]
        PV mov [EM_DEV], al
        mov ax, [0x1028]
        PV mov [EM_LBA], ax
        mov ax, [0x102A]
        PV mov [EM_LBA + 2], ax
        mov ax, [0x1022]
        test ax, ax
        jnz .sg
        mov ax, 0x07C0
.sg:    PV mov [EM_SEG], ax
        mov ax, [0x1026]
        test ax, ax
        jnz .ct
        inc ax
.ct:    PV mov [EM_CNT], ax
        PV mov di, [EM_LBA]
        PV mov si, [EM_LBA + 2]
        mov dl, [bp]
        PV cmp byte [EM_MT], 0
        jne .fl
        PV mov es, [EM_SEG]      ; no emulation: count x 512 bytes at seg:0
        mov cx, ax
        call cd_load
        jc .nb
        PV mov byte [EM_ACT], 2
        mov si, s_cdbt
        call puts
        mov dl, 0xE0
        PV mov ax, [EM_SEG]
        push ax
        push word 0
        retf
.fl:    xor ax, ax                      ; floppy emulation: the image's first sector to 0000:7C00
        mov es, ax
        mov bx, 0x7C00
        mov cx, 1
        mov ax, 0x0204
        xor dh, dh
        call blk_xfer
        jc .nb
        PV mov byte [EM_ACT], 1
        mov si, s_cdbt
        call puts
        xor dl, dl
        jmp 0x0000:0x7C00
.nr:    mov si, s_cdnr
        jmp short .pr
.nb:    mov si, s_cdnb
.pr:    call post_say           ; B3: CD-NRD / CD-NBT
        xor ax, ax
        mov es, ax
        PV mov byte [EM_ACT], 0
        pop dx
        ret

; cd_load: ES:0 <- CX x 512 bytes from CD sector SI:DI of device DL (whole 2048-byte sectors, then single quarters).
cd_load:
        push bp
        mov bp, sp
        sub sp, 12
        mov [bp - 2], es
        mov [bp - 4], cx
        mov [bp - 6], si
        mov [bp - 8], di
        mov [bp - 10], dx
        mov word [bp - 12], 0
        mov cx, [bp - 4]
        shr cx, 2
        jz .tail
        xor bx, bx
        xor dh, dh
        mov ax, 0x0200
        call blk_xfer
        jc .x
        mov cx, [bp - 4]
        shr cx, 2
        add [bp - 8], cx
        adc word [bp - 6], 0
        shl cx, 7                       ; q x 2048 / 16 paragraphs
        add [bp - 2], cx
.tail:  and word [bp - 4], 3
.t:     cmp word [bp - 4], 0
        je .ok
        mov es, [bp - 2]
        xor bx, bx
        mov si, [bp - 6]
        mov di, [bp - 8]
        mov dx, [bp - 10]
        mov dh, [bp - 12]
        mov cx, 1
        mov ax, 0x0204
        call blk_xfer
        jc .x
        add word [bp - 2], 0x20
        inc word [bp - 12]
        dec word [bp - 4]
        jmp .t
.ok:    clc
.x:     mov sp, bp
        pop bp
        ret

; INT 13h drive 00h while floppy emulation is active: entered by JMP from int13 .flop (DL = 0). Read-only image.
%ifndef M19_NO_DISK6
%define E13_OK    emu13.eok
%define E13_FAIL  emu13.efail
%define E13_BAD   emu13.ebad
%define E13_GETST emu13.egs
%else
%define E13_OK    int13.ok
%define E13_FAIL  int13.fail
%define E13_BAD   int13.bad
%define E13_GETST int13.getst
%endif
emu13:
        push ds
        push es
        pusha
        mov bp, sp
        mov bx, 0x40
        mov ds, bx
        mov al, [bp + 15]
        or al, al
        jz E13_OK
        cmp al, 1
        je E13_GETST
        cmp al, 2
        je .rd
        cmp al, 3
        je .wp
        cmp al, 4
        je E13_OK
        cmp al, 5
        je .wp
        cmp al, 8
        je .par
        cmp al, 0x15
        je .typ
        cmp al, 0x16
        je E13_OK
        cmp al, 0x17
        je E13_OK
        jmp E13_BAD
.wp:    mov ah, 0x03
        jmp E13_FAIL
.typ:   mov byte [bp + 15], 1           ; floppy, no change line
        mov byte [bp + 6], 0
        jmp int13.out
.par:   PV mov bl, [EM_MT]
        xor bh, bh
        mov al, [cs:bx + emu_spt]
        mov [bp + 12], al               ; CL = sectors per track, cylinder high bits 0
        mov byte [bp + 13], 79          ; CH
        mov byte [bp + 11], 1           ; DH = heads - 1
        mov al, [cs:bx + emu_bl]
        mov [bp + 8], al                ; BL = drive type
        mov al, 1
%ifdef ATLAS_FLOPPY
        PV cmp byte [FD_TYPEA], 0
        je .nd
        inc al
%endif
.nd:    mov [bp + 10], al               ; DL = drives
        xor ax, ax
        mov es, ax
        mov ax, [es:0x78]
        mov [bp], ax                    ; DI, ES = INT 1Eh table
        mov ax, [es:0x7A]
        mov [bp + 16], ax
        jmp E13_OK
.rd:    PV mov bl, [EM_MT]
        xor bh, bh
        mov bl, [cs:bx + emu_spt]       ; BL = spt
        mov cl, [bp + 12]
        mov ch, [bp + 13]
        mov al, cl
        and al, 0x3F
        jz .bad2
        cmp al, bl
        ja .bad2
        dec al
        xor ah, ah
        push ax                         ; [bp-2] = S-1
        mov al, ch
        mov ah, cl
        shr ah, 6                       ; AX = C
        cmp ax, 80
        jae .bad3
        shl ax, 1
        mov dl, [bp + 11]               ; DH is [bp+11]
        cmp dl, 2
        jae .bad3
        xor dh, dh
        add ax, dx                      ; C*2 + H
        xor bh, bh
        mul bx                          ; x spt
        pop cx
        add ax, cx                      ; lba512
        push ax                         ; [bp-2]
        mov cl, [bp + 14]
        or cl, cl
        jz .bad3
        push cx                         ; [bp-4] sectors left
%ifndef M19_NO_DISK1
        push word [bp + 8]              ; M19 F-DISK-1: [bp-6] = BX, [bp-8] = ES, a local copy the loop advances; the caller's saved BX and ES
        push word [bp + 16]             ; (the frame) come back as passed, as every other INT 13h read returns them
%endif
%ifndef M19_NO_HMA
        mov es, [bp + 16]               ; rc1 R-1: the whole buffer (CX sectors of 512) is checked before any command: AH=09h, AL=0, nothing written
        mov bx, [bp + 8]
        call bufchk
        jnc .l
        mov byte [bp + 14], 0
        mov ah, 0x09
        mov sp, bp
        jmp E13_FAIL
%endif
.l:     mov ax, [bp - 2]
        mov dh, al
        and dh, 3                       ; quarter
        shr ax, 2
        PV mov di, [EM_LBA]
        PV mov si, [EM_LBA + 2]
        add di, ax
        adc si, 0
        PV mov dl, [EM_DEV]
%ifdef M19_NO_DISK1
        mov es, [bp + 16]               ; M19_NO_DISK1: the M18.1 code, which advanced the caller's saved BX and ES
        mov bx, [bp + 8]
%else
        mov es, [bp - 8]
        mov bx, [bp - 6]
%endif
        mov cx, 1
        mov ax, 0x0204
        call blk_xfer
        jc .rf
%ifdef M19_NO_DISK1
        add word [bp + 8], 512
        jnc .nc
        add word [bp + 16], 0x1000
%else
        add word [bp - 6], 512
        jnc .nc
%ifndef M19_NO_HMA
        mov ax, [bp - 8]                ; rc1 R-1: ES + 1000h passes FFFFh: the next sector is at or above 100000h: ES := FFFFh, BX += (ES + 1) * 16
        add ax, 0x1000
        jc .hma
        mov [bp - 8], ax
        jmp short .nc
.hma:   mov ax, [bp - 8]
        inc ax
        shl ax, 4
        add [bp - 6], ax
        mov word [bp - 8], 0xFFFF
%else
        add word [bp - 8], 0x1000
%endif
%endif
.nc:    inc word [bp - 2]
        dec word [bp - 4]
        jnz .l
        mov sp, bp
        jmp E13_OK
.rf:
%ifndef M19_NO_ALATP
        mov al, [bp - 4]                ; AL = the sectors done
        sub [bp + 14], al
%endif
        mov sp, bp
        jmp E13_FAIL
.bad3:  mov sp, bp
.bad2:  mov ah, 0x04
%ifndef M19_NO_ALATP
        mov byte [bp + 14], 0
%endif
        jmp E13_FAIL
%ifndef M19_NO_DISK6
.eok:   xor ah, ah              ; DISK-6 (issue 11): drive 00h is a diskette to the caller: its status byte is 40:41, not the fixed disks' 40:74
        jmp short .est
.ebad:  mov ah, 0x01
.efail: stc
.est:   mov bx, 0x40
        mov ds, bx
        mov [0x41], ah
.eah:   mov [bp + 15], ah
        mov byte [bp + 6], 0
        adc byte [bp + 6], 0    ; the frame's CF for int13.out
        jmp int13.out
.egs:   mov ah, [0x41]
        clc
        jmp short .eah
%endif

; INT 13h AH=4Bh (El Torito): AL=00 terminate emulation, AL=01 status. DS:SI = 13h-byte specification packet, laid out
; as El Torito 1.0 Figure 9 (M17, review #9): 0Ah buffer segment, 0Ch load segment, 0Eh count, 10h-12h geometry.
; M17_NO_ELTORITO (M16 configuration, tools/m17_changes.json): the M16 layout, 0Ah load segment, 0Ch count, 0Eh-10h geometry, 0Ah never written.
%ifndef M17_NO_ELTORITO
EL_SEG  equ 0x0C
EL_CNT  equ 0x0E
EL_CYL  equ 0x10
%else
EL_SEG  equ 10
EL_CNT  equ 12
EL_CYL  equ 14
%endif
el13:   cmp al, 1
        ja .bad
        push es
        push bx
        push ax
        mov bx, 0x40
        mov es, bx
        PV mov bl, [EM_ACT]
        test bl, bl
        jz .none
        mov byte [si], 0x13
        PV mov al, [EM_MT]
        mov [si + 1], al
        mov al, 0                       ; drive number: 00h emulated floppy, E0h no emulation
        cmp bl, 2
        jne .dn
        mov al, 0xE0
.dn:    mov [si + 2], al
        mov byte [si + 3], 0            ; controller index
        PV mov ax, [EM_LBA]
        mov [si + 4], ax
        PV mov ax, [EM_LBA + 2]
        mov [si + 6], ax
        PV mov al, [EM_DEV]      ; device spec: bit 0 = slave on the (primary) channel
        mov ah, 0
        mov [si + 8], ax
%ifndef M17_NO_ELTORITO
        mov word [si + 0x0A], 0         ; 0Ah: segment of a 3 KB user buffer (none)
%endif
        PV mov ax, [EM_SEG]
        mov [si + EL_SEG], ax           ; 0Ch: load segment
        PV mov ax, [EM_CNT]
        mov [si + EL_CNT], ax           ; 0Eh: sector count
        xor ax, ax
        PV cmp byte [EM_ACT], 1
        jne .geo
        PV mov bl, [EM_MT]
        xor bh, bh
        mov al, [cs:bx + emu_spt]
        mov ah, 2
.geo:   mov byte [si + EL_CYL], 79      ; 10h: cylinders low (0 when not emulating a floppy)
        test al, al
        jnz .g1
        mov byte [si + EL_CYL], 0
.g1:    mov [si + EL_CYL + 1], al       ; 11h: sectors per track (cylinder high bits 0)
        mov [si + EL_CYL + 2], ah       ; 12h: head count
        pop ax
        test al, al
        jnz .ok
        PV mov byte [EM_ACT], 0      ; 4B00: terminate emulation (drive 00h is the real floppy again)
.ok:    pop bx
        pop es
        xor ah, ah
        clc
        retf 2
.none:  pop ax
        pop bx
        pop es
.bad:   mov ah, 0x01
        stc
        retf 2
