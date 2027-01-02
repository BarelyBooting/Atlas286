; SPDX-License-Identifier: MIT
; Atlas 286, 0.95: the Setup panel "MFM hard disks" (Drives page, line 10). Own code. It edits the types the MFM driver uses (src/storage/mfm.inc) in the CMOS
; shadow: 3Ch bits 7 and 6 = set by hand, 12h, 19h, 1Ah = the type, 1Bh-23h and 24h-2Ch = the user type's numbers. Nothing here talks to a drive, and nothing
; is saved before F10. DS = 0; the page is drawn with Setup's own helpers (src/setup/setup.asm), the box like the leave dialog.
%ifdef MFS_PART1               ; in the gap at F000:E05E (src/core/entries.asm)
V_MTY   equ 0x917               ; 1 = digits are being typed into the chosen number
V_MU    equ 0x918               ; the disk being drawn
V_MI    equ 0x919               ; the cell being drawn (V_DSEL is the chosen one: disk * 5 + line)
V_MV    equ 0x91A               ; five words: type (0 = Auto), cylinders, heads, sectors, precompensation
MP_ROW  equ 8                   ; the line of "Type"

mf_set: mov byte [V_DSEL], 0    ; from setup_main.en
.d0:    mov byte [V_MTY], 0
.d:     mov byte [V_MSG], 6
        call draw
        xor ah, ah
        int 0x16
        mov byte [V_MSG], 0
        mov dl, 1
        cmp ah, 0x4D
        je .ed
        neg dl
        cmp ah, 0x4B
        je .ed
        cmp ah, 0x01
        jne .k
        jmp setup_main.draw
.k:     mov bl, [V_DSEL]
        cmp ah, 0x48
        je .up
        cmp ah, 0x50
        je .dn
        sub al, '0'
        cmp al, 9
        ja .d
        xchg dx, ax             ; DL = the digit
        call mf_fld
        jbe .d                  ; the type, or a number that is fixed
        cmp byte [V_MTY], 0
        jne .g
        mov byte [V_MTY], 1     ; the first digit begins the number anew
        xor ax, ax
.g:     push dx
        mov cx, 10
        mul cx
        pop dx
        xor dh, dh
        add ax, dx
        cmp ax, [cs:bx + 3]
        jbe .g1
        mov ax, dx              ; too big: this digit is the first of a new number
.g1:    cmp ax, [cs:bx + 1]
        jge .st
        mov ax, [cs:bx + 1]
        mov byte [V_MTY], 0     ; below the smallest: the next digit starts anew
.st:    mov [si], al
        cmp byte [cs:bx + 4], 0
        je .st1
        mov [si + 1], ah
.st1:   mov byte [V_DIRTY], 1
        jmp .d
.up:    dec bx
        test bl, bl
        jns .sel
        mov bl, 9
        jmp short .sel
.dn:    inc bx
        cmp bl, 10
        jb .sel
        xor bl, bl
.sel:   mov [V_DSEL], bl
        jmp .d0
.ed:    mov byte [V_MTY], 0
        call mf_fld
        jz .ty
        jc .d
        xchg ax, dx
        cbw
        add ax, dx              ; the value plus or minus one, round at both ends
        cmp ax, [cs:bx + 1]
        jge .e1
        mov ax, [cs:bx + 3]
.e1:    cmp ax, [cs:bx + 3]
        jle .st
        mov ax, [cs:bx + 1]
        jmp short .st
.ty:
%ifdef MFM_OLDTYPE
        call mf_oldt
%endif
        add al, dl              ; the type: Auto, 1-14, 16-23, User, round at both ends
        cmp al, 15
        jne .t0
        add al, dl
.t0:    mov si, mf_tyw
.t1:    cmp al, [cs:si]
        je .t2
        add si, 2
        cmp si, mf_tyw + 8
        jb .t1
        jmp short .t3
.t2:    mov al, [cs:si + 1]
.t3:    mov dx, 0x800F          ; CL = the disk: DH = its bit of 3Ch, DL = the other disk's nibble of 12h
        test cl, cl
        jz .t4
        mov dx, 0x40F0
.t4:    not dh
        and [SHB + 0x3C], dh
        not dh
        test al, al
        jz .t5
        or [SHB + 0x3C], dh
.t5:    mov si, cx              ; (CH = 0)
        mov ah, al
        cmp al, 15
        jb .t6
        mov ah, 15
        mov [si + SHB + 0x19], al
        jmp short .t7
.t6:    mov byte [si + SHB + 0x19], 0
.t7:    and [SHB + 0x12], dl
        test cl, cl
        jnz .t8
        shl ah, 4
.t8:    or [SHB + 0x12], ah
        cmp al, 47
        jne .st1
        mov di, SHB + 0x1B      ; the user type begins as type 2 with every number open to change, never as what an IDE disk left here
        test cl, cl
        jz .t9
        add di, 9
.t9:    mov si, mf_udef
        push es
        push ds
        pop es
        mov cx, 9
        cld
        cs rep movsb
        pop es
        jmp .st1

%ifndef MFM_OLDTYPE             ; (with the old type the main block has it: this gap is full)
%define MFS_FLD
%endif
mf_pan2: mov word [V_MU], 0     ; and V_MI
.u:     mov al, MP_ROW - 1
        call mf_at
        mov si, s_mpd
        call vstr
        mov al, [V_MU]
        add al, '0'
        call vch
        mov cl, [V_MU]
        xor ch, ch
        call mf_ct0
        jnc .t
        xor ax, ax
.t:     xor ah, ah
        mov bx, V_MV
        mov [bx], ax
        mov [bx + 2], dx
        mov al, cl
        mov [bx + 4], ax
        mov al, ch
        mov [bx + 6], ax
        mov [bx + 8], di
        xor dx, dx              ; DL = the line, BX = its value
.l:     mov al, [V_MI]
        inc byte [V_MI]
        cmp al, [V_DSEL]
        mov al, [V_AD]
        jne .a
        mov al, [V_ADS]
.a:     mov [V_ATTR], al
        mov al, dl
        add al, MP_ROW
        call mf_at
        push di
        mov cx, 10
        call vblank
        pop di
        inc di
        inc di
        mov ax, [bx]
        mov si, u_auto
        cmp byte [V_MV], 0
        jne .s
        test dl, dl
        jz .p
        mov si, s_mpn
        jmp short .p
.s:     test dl, dl
        jnz .n
        mov si, s_mpu
        cmp al, 47
        je .p
.n:     mov si, u_none
        cmp ax, 0xFFFF
        je .p
        call vdec
        jmp short .x
.p:     call vstr
.x:     inc bx
        inc bx
        inc dx
        cmp dl, 5
        jb .l
        mov al, [V_AD]
        mov [V_ATTR], al
        cmp byte [V_MV], 0
        je .c
        call mf_cap
.c:     inc byte [V_MU]
        cmp byte [V_MU], 2
        jb .u
        mov si, s_mpk
        jmp draw.key3
%elifdef MFS_PART2             ; what is left of the text block, F000:E2C6
mf_ft:  db 0                    ; the four numbers: place in the user type's nine bytes, smallest, largest (a largest below 256: one byte)
        dw 1, 1024
        db 2
        dw 1, 16
        db 8
        dw 1, 63
        db 3
        dw -1, 1023             ; -1 = no precompensation
s_mpd:  db 'Disk ', 0
%elifdef MFS_PART3             ; of the POST block, F000:EC5C
s_mp:   db 'Type', 0, 'Cylinders', 0, 'Heads', 0, 'Sectors per track', 0, 'Write precompensation from', 0, 'Capacity', 0
mf_tyw: db 0xFF, 47, 46, 23, 24, 47, 48, 0      ; a type out of range -> the one that comes there
mf_udef: dw 615
        db 4
        dw 300
        db 0, 0, 0, 17
%elifdef MFS_PART4             ; of the driver block, F000:F0FC
mf_ct0: push es                 ; mf_ctyp with ES = DS = 0
        push ds
        pop es
        call mf_ctyp
        pop es
        ret
mf_at:  mov ah, 36              ; AL = row -> DI, in the column of the disk
        cmp byte [V_MU], 0
        je .0
        mov ah, 56
.0:     jmp vat
%ifndef MFM_OLDTYPE
%define MFS_MB
%endif
%ifndef M19_BASEMEM            ; a build that does not search for its base memory has a shorter driver (ATP): the panel's head fits behind it
%define MFS_HEAD
%endif
%ifdef MFS_LABEL               ; and on the 86box-neat the row's name
        USTR u_mfm, 'MFM hard disks'
%endif
%elifdef MFS_PART6             ; F000:EFD5, behind the start from drive B: (the block bboot)
%ifdef M19_BASEMEM
%define MFS_HEAD
%endif
%elifdef MFS_PART5             ; F000:F068
s_mpk:  db 0x18, 0x19, ' Select   ', 0x1B, 0x1A, ' Change   0-9 Type a number   Esc Back', 0
s_mpu:  db 'User', 0
s_mpn:  db '-', 0
%else                          ; the main block (src/setup/setup.asm)
%ifdef MFM_OLDTYPE
%define MFS_FLD
%define MFS_MB

; The old type (IBM 5170). An AT's own BIOS leaves its drive type in 12h, 19h and 1Ah, and the standard checksum survives the change to Atlas. mf_old (from
; mf_meas) keeps such a number, 1-14 or 16-23, for a unit where POST found no disk; it is not used while 3Ch says Auto. mf_oldt: Right on "Auto" goes to it
; instead of 1. Only F10 makes it the drive's type.
mf_old: push ax                 ; SS:BP = the bytes 12h-2Ch before cmos_measured, BL = the unit, BH = its nibble of 12h, ES = 0. Uses CX, SI
        test [es:SHB + 0x12], bh
        jnz .x                  ; a disk is there
        mov ah, [bp]
        and ah, bh
        jz .x
        xor cx, cx
        mov cl, bl
        mov si, cx
        mov al, [bp + si + 7]
        cmp ah, bh
        jne .k
        cmp al, 16              ; 15 = the number is at 19h + unit
        jb .x
        cmp al, HDT_MAX
        ja .x
        mov [es:si + SHB + 0x19], al
.k:     or [es:SHB + 0x12], ah
.x:     pop ax
        ret
mf_oldt: test al, al            ; AL = the type, DL = 1 or -1, CX = the unit -> AL = the old type less one, when there is one
        jnz .x
        cmp dl, 1
        jne .x
        mov al, [SHB + 0x12]
        test cl, cl
        jnz .1
        shr al, 4
.1:     and al, 0x0F
        jz .x
        cmp al, 0x0F
        jne .2
        mov si, cx
        mov al, [si + SHB + 0x19]
        cmp al, 16
        jb .no
        cmp al, HDT_MAX
        ja .no
.2:     dec ax
.x:     ret
.no:    xor al, al
        ret
%endif
%ifndef BBOOT_ON
%ifdef M19_BASEMEM
%define MFS_HEAD
%endif
%endif
%endif

%ifdef MFS_HEAD
mf_pan:                         ; from draw, V_MSG = 6: the box
        mov al, [V_AD]
        mov [V_ATTR], al
        mov dx, 6 << 8 | 1
        mov cx, 7 << 8 | 76
        call ubox
        mov si, s_mp
        mov al, MP_ROW
.r:     push ax
        call prow
        pop ax
        inc ax
        cmp al, MP_ROW + 6
        jb .r
        jmp mf_pan2

mf_cap: mov al, MP_ROW + 5
        call mf_at
        inc di
        inc di
        mov ax, [V_MV + 2]      ; cylinders * heads * sectors / 2048 = MB (at most 504)
        mul word [V_MV + 4]
        mul word [V_MV + 6]
        jmp mf_mb
%undef MFS_HEAD
%endif

%ifdef MFS_FLD
; mf_fld: the chosen cell. CL = the disk (CH = 0). ZF set = the type, AL = it (0 Auto). Else BX = its row of mf_ft, SI = the number's place in the shadow, AX =
; the number; CF set = it cannot be changed (not a user type). Keeps DX
mf_fld: push dx
        mov al, [V_DSEL]
        aam 5                   ; AH = the disk, AL = the line
        mov cl, ah
        xor ch, ch
        xor ah, ah
        push ax
        push cx
        call mf_ct0
        jnc .c
        xor ax, ax
.c:     pop cx
        pop bx                  ; BX = the line
        pop dx
        test bx, bx
        jz .x
        cmp al, 47
        stc
        jne .n
        mov ax, bx
        shl bx, 2
        add bx, ax
        add bx, mf_ft - 5
        mov si, SHB + 0x1B
        test cl, cl
        jz .f
        add si, 9
.f:     xor ax, ax
        mov al, [cs:bx]
        add si, ax
        mov ax, [si]
        cmp byte [cs:bx + 4], 0
        jne .w
        xor ah, ah
.w:     or bx, bx               ; ZF and CF clear
.x:     ret
.n:     inc bx                  ; ZF clear (BX = 1-4 before), CF still set
        ret
%undef MFS_FLD
%endif

%ifdef MFS_MB
mf_mb:  mov al, ah              ; DX:AX sectors, below 2^20: / 2048
        mov ah, dl
        shr ax, 3
        call vdec
        mov si, u_mb
        jmp vstr
%undef MFS_MB
%endif
