; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M4: INT 10h service routines (see video.asm). Own code, public IBM conventions (D2).
; M9d2: no BDA scratch; I10_ATT lives in the private block (priv.inc, tty attribute, FFh = keep). The scroll variables (formerly 40:D0-D7) are a stack frame
; (BP-1 n, -2 attr, -3 r1, -4 c1, -5 r2, -6 c2, -7 dir, -8 move count); the 13h mode is the caller's AL, the saved cursor lives in DI. Frame after pusha: DI 0, SI 2, BP 4, SP 6, BX 8, DX 10, CX 12, AX 14, ES 16.
%ifdef NO_C1_VIDEO
int10:
%else
int10_old:                      ; C1: the pre-C1 handler, kept verbatim for a chained call from a video ROM (VID_BI = 0); int10 itself is in int10c1.asm
%endif
        sti
        cld
        push ds
        push es
        pusha
        mov bp, sp
        push ax
        mov ax, 0x40
        mov ds, ax
        pop ax
        cmp byte [0x49], 0xFF   ; no display
        je i10done
        or ah, ah
        jz f00
        cmp ah, 1
        je f01
        cmp ah, 2
        je f02
        cmp ah, 3
        je f03
%ifndef M19_NO_VID5
        cmp ah, 4
        je f04
%endif
        cmp ah, 5
        je f05
        cmp ah, 6
        je f06
        cmp ah, 7
        je f06
        cmp ah, 8
        je f08
        cmp ah, 9
        je f09
        cmp ah, 0x0A
        je f0a
        cmp ah, 0x0E
        je f0e
        cmp ah, 0x0F
        je f0f
        cmp ah, 0x13
        je f13
i10done:
        popa
        pop es
        pop ds
        iret

f00:    and al, 0x7F
%ifndef M18_NO_IS09
        mov dl, [0x10]          ; M18 IS-09 (D176, tools/m18_changes.json): the adapter from the equipment word (40:10 bits 4-5: 11 = monochrome), not
        and dl, 0x30            ; from 40:63, which a VGA BIOS leaves at 3D4h when it chains a MODE MONO call here through INT 42h. DX is restored by
        cmp dl, 0x30            ; the POPA at i10done
        mov dx, 0x3D4
        jne .cg
        mov dx, 0x3B4
.cg:    mov [0x63], dx
%endif
        cmp word [0x63], 0x3B4
        jne .c
        mov al, 7               ; MDA: mode 7 whatever was asked
.c:     cmp al, 7
        je .ok
        cmp al, 2
        je .ok
        cmp al, 3
        jne i10done             ; graphics and 40-column modes: unsupported
.ok:    call vid_mode
        jmp i10done

f01:    mov [0x60], cx
        mov dx, [0x63]
        mov ah, ch
        mov al, 0x0A
        call crtc_wr
        mov ah, cl
        mov al, 0x0B
        call crtc_wr
        jmp i10done

f02:    mov bl, bh
        xor bh, bh
        shl bx, 1
        and bx, 14
        mov [bx + 0x50], dx
        call curhw
        jmp i10done

f03:    call getpos
        mov [bp + 10], dx
        mov ax, [0x60]
        mov [bp + 12], ax
        jmp i10done

f05:    mov [0x62], al
        xor ah, ah
        mul word [0x4C]
        mov [0x4E], ax
        shr ax, 1
        mov bx, ax
        mov dx, [0x63]
        mov ah, bh
        mov al, 0x0C
        call crtc_wr
        mov ah, bl
        mov al, 0x0D
        call crtc_wr
        call curhw
        jmp i10done

f06:    call scroll
        jmp i10done

f08:    call getpos
        call cellptr
        call vseg
        mov ax, [es:di]
        mov [bp + 14], ax
        jmp i10done

f09:    mov ah, bl
        push ax
        call getpos
        call cellptr
        call vseg
        pop ax
        jcxz .z
        rep stosw
.z:     jmp i10done

f0a:    push ax
        call getpos
        call cellptr
        call vseg
        pop ax
        jcxz .z
.l:     mov [es:di], al
        add di, 2
        loop .l
.z:     jmp i10done

%ifndef M19_NO_VID5
f04:    mov byte [bp + 15], 0   ; VID-5 (issue 11): the light pen was not triggered, as c1_f04
        jmp i10done
%endif

f0e:
%ifndef M19_NO_VID1
        xor ah, ah              ; VID-1 (issue 11): AH = 0: keep the attribute on the screen
%else
        PV mov byte [I10_ATT], 0xFF
%endif
        call tty
        jmp i10done

f0f:    mov al, [0x49]
        mov ah, [0x4A]
        mov [bp + 14], ax
        mov al, [0x62]
        mov [bp + 9], al
        jmp i10done

f13:
        mov bl, [0x62]
        xor bh, bh
        shl bx, 1
        mov ax, [bx + 0x50]
        mov di, ax              ; old cursor (tty preserves DI), restored when AL bit 0 is clear
        mov [bx + 0x50], dx
        mov si, [bp + 4]        ; caller's ES:BP = string
        mov cx, [bp + 12]
        mov dl, [bp + 14]       ; caller's AL = mode (the frame keeps it)
.l:     jcxz .e
        mov ah, [bp + 8]        ; BL attribute for modes 0/1
        push ds
        mov ds, [bp + 16]
        lodsb
        test dl, 2
        jz .a
        mov ah, [si]
        inc si
.a:     pop ds
%ifndef M19_NO_VID1
        mov bl, ah
        mov ah, 1
%else
        PV mov [I10_ATT], ah
%endif
        call tty
        dec cx
        jmp .l
.e:     test byte [bp + 14], 1
        jnz i10done
        mov bl, [0x62]
        xor bh, bh
        shl bx, 1
        mov [bx + 0x50], di
        call curhw
        jmp i10done

getpos: push bx                 ; BH page -> DX row/col
        mov bl, bh
        xor bh, bh
        shl bx, 1
        and bx, 14
        mov dx, [bx + 0x50]
        pop bx
        ret

cellptr:                        ; BH page, DH row, DL col -> DI byte offset in the buffer
        push ax
        push dx
        mov al, 80
        mul dh
        xor dh, dh
        add ax, dx
        shl ax, 1
        mov di, ax
        mov al, bh
        xor ah, ah
        mul word [0x4C]
        add di, ax
        pop dx
        pop ax
        ret

curhw:  pusha                   ; hardware cursor from the active page's BDA position
        mov bh, [0x62]
        call getpos
        call cellptr
        shr di, 1
        mov bx, di
        mov dx, [0x63]
        mov ah, bh
        mov al, 0x0E
        call crtc_wr
        mov ah, bl
        mov al, 0x0F
        call crtc_wr
        popa
        ret

rowp:   push ax                 ; AL row -> DI = active page offset + (row*80 + c1)*2
        push dx
        mov dl, 80
        mul dl
        mov dl, [bp - 4]        ; c1 (scroll's frame)
        xor dh, dh
        add ax, dx
        shl ax, 1
        add ax, [0x4E]
        mov di, ax
        pop dx
        pop ax
        ret

scroll:                         ; AH 06/07, AL lines (0 = clear), BH attr, CX upper-left, DX lower-right
        push bp                 ; M9d: scratch is a stack frame, not the BDA
        mov bp, sp
        sub sp, 8
        mov [bp - 1], al
        mov [bp - 2], bh
        mov [bp - 3], ch
        mov [bp - 4], cl
        mov [bp - 5], dh
        mov [bp - 6], dl
        mov [bp - 7], ah
        mov al, dh
        sub al, ch
        inc al                  ; AL = height
        mov bl, [bp - 1]
        test bl, bl
        jz .clr
        cmp bl, al
        jb .mv
.clr:   mov bl, al
        mov [bp - 1], al
.mv:    sub al, bl
        mov [bp - 8], al          ; rows to move
        call vseg
        mov bl, [bp - 3]          ; up: dst = r1, src = r1 + n
        mov bh, bl
        add bh, [bp - 1]
        mov dl, 1
        cmp byte [bp - 7], 7
        jne .go
        mov bl, [bp - 5]          ; down: dst = r2, src = r2 - n
        mov bh, bl
        sub bh, [bp - 1]
        mov dl, 0xFF
.go:    cmp byte [bp - 8], 0
        je .fill
.row:   mov al, bh
        call rowp
        mov si, di
        mov al, bl
        call rowp
        mov cl, [bp - 6]
        sub cl, [bp - 4]
        inc cl
        xor ch, ch
        db 0xF3, 0x26, 0xA5     ; rep es movsw (source ES:SI)
        add bl, dl
        add bh, dl
        dec byte [bp - 8]
        jnz .row
.fill:  mov bh, [bp - 5]          ; blank rows: up = last n rows, down = first n rows
        sub bh, [bp - 1]
        inc bh
        cmp byte [bp - 7], 7
        jne .f2
        mov bh, [bp - 3]
.f2:    mov bl, [bp - 1]
.fr:    mov al, bh
        call rowp
        mov al, 0x20
        mov ah, [bp - 2]
        mov cl, [bp - 6]
        sub cl, [bp - 4]
        inc cl
        xor ch, ch
        rep stosw
        inc bh
        dec bl
        jnz .fr
        mov sp, bp
        pop bp
        ret

tty:    pusha                   ; AL char; AH = 0: keep the attribute, else BL = the attribute (VID-1/VID-6, issue 11; -DM19_NO_VID1: from [I10_ATT], FFh = keep)
%ifdef ATLAS_MONITOR
        CON_RED_Q      ; M7: console redirection mirrors to COM1
        je .nm
        call ser_tx
        jnc .nm
        PV mov byte [CON_RED], 0
.nm:
%endif
        mov bh, [0x62]
        call getpos
        cmp al, 7
        je .set
        cmp al, 8
        je .bs
        cmp al, 0x0A
        je .lf
        cmp al, 0x0D
        je .cr
        call cellptr
        call vseg
        mov [es:di], al
%ifndef M19_NO_VID1
        test ah, ah
        jz .n
        mov [es:di + 1], bl
%else
        PV mov ah, [I10_ATT]
        cmp ah, 0xFF
        je .n
        mov [es:di + 1], ah
%endif
.n:     inc dl
        cmp dl, 80
        jb .set
.cr:    xor dl, dl
        cmp al, 0x0D
        je .set
.lf:    inc dh
        cmp dh, 25
        jb .set
        dec dh
        push dx
        mov ax, 0x0601
        mov bh, 7
        xor cx, cx
        mov dx, 0x184F
        call scroll
        pop dx
        jmp short .set
.bs:    test dl, dl
        jz .set
        dec dl
.set:   mov bl, [0x62]
        xor bh, bh
        shl bx, 1
        mov [bx + 0x50], dx
        call curhw
        popa
        ret
