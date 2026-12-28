; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M4: built-in INT 10h for MDA and CGA text modes (used only when no video option ROM took
; INT 10h). Own code from the public IBM 6845 / BDA conventions (D2). 80x25 only; modes 2, 3 (CGA) and 7 (MDA).
; AH: 00 mode set, 01 cursor shape, 02 set cursor, 03 get cursor, 05 page, 06/07 scroll, 08 read, 09/0A write,
; 0E TTY, 0F get mode, 13 write string. Graphics modes are unsupported (the call is ignored). BDA fields set:
; 49 mode, 4A cols, 4C page size, 4E page offset, 50 cursors, 60 cursor shape, 62 page, 63 CRTC port, 65 mode reg,
; 66 colour reg (plus 84 rows-1). No retrace sync on CGA (snow is cosmetic).

; 6845 register tables, 14 bytes each (public IBM values)
crt_mda: db 0x61,0x50,0x52,0x0F,0x19,0x06,0x19,0x19,0x02,0x0D,0x0B,0x0C,0,0
crt_cga: db 0x71,0x50,0x5A,0x0A,0x1F,0x06,0x19,0x1C,0x02,0x07,0x06,0x07,0,0

crtc_wr:                        ; DX = base port, AL = index, AH = data
        out dx, al
        inc dx
        xchg al, ah
        out dx, al
        xchg al, ah
        dec dx
        ret

crtc_probe:                     ; DX = base port; ZF set if a 6845 answers (register 0Fh reads back two patterns)
        mov al, 0x0F
        out dx, al
        inc dx
        in al, dx
        mov bl, al
        mov bh, 2
        mov ah, 0x5A
.l:     mov al, ah
        out dx, al
        jmp short $+2
        in al, dx
        cmp al, ah
        jne .x
        mov ah, 0xA5
        dec bh
        jnz .l
.x:     pushf
        mov al, bl
        out dx, al
        dec dx
        POPF_I
        ret

%ifdef NO_C1_VIDEO
vid_init:                       ; AX/BX/CX/DX/SI/DI clobbered; DS=40h on exit. Sets BDA video fields, programs the card.
        mov ax, 0x40
        mov ds, ax
        mov dx, 0x3B4
        call crtc_probe
        mov cl, 0
        jne .nm
        or cl, 1                ; MDA found
.nm:    mov dx, 0x3D4
        call crtc_probe
        jne .nc
        or cl, 2                ; CGA found
.nc:    mov al, 0x14            ; CMOS equipment says mono (11) and both answer: mono wins; else colour first
        call cmos_rd
        and al, 0x30
        cmp al, 0x30
        jne .col
        test cl, 1
        jnz .mono
.col:   test cl, 2
        jnz .cga
        test cl, 1
        jnz .mono
        mov byte [0x49], 0xFF   ; no display: BDA marks it, INT 10h ignores everything
        ret
.mono:  mov word [0x63], 0x3B4
        mov byte [0x65], 0x29
        jmp short .go
.cga:   mov word [0x63], 0x3D4
        mov byte [0x65], 0x29
.go:    mov ax, 3
        cmp word [0x63], 0x3B4
        jne vid_mode
        mov al, 7
; fall into vid_mode
%endif

vid_mode:                       ; AL = mode (2/3/7); DS=40h; clears the screen, programs the 6845
        push ax
        mov [0x49], al
        mov word [0x4A], 80
        mov byte [0x84], 24
        mov word [0x4C], 0x1000
        cmp al, 7
        jne .c
%ifdef NO_C1_VIDEO
        mov word [0x4C], 0x0800
%elifdef M19_NO_VID4
        mov word [0x4C], 0x0800
%endif                          ; VID-4 (issue 11): mode 7 keeps 1000h: 0800h is less than its 4000-byte screen
.c:     mov word [0x4E], 0
        mov byte [0x62], 0
        mov word [0x60], 0x0607
        mov di, 0x50
        mov cx, 8
        push ds
        pop es
        xor ax, ax
        rep stosw               ; cursors home
        mov si, crt_cga
        mov byte [0x66], 0x30
        mov bl, 0x29
        mov dx, [0x63]
        pop ax
        cmp al, 7
        jne .p
        mov si, crt_mda
        mov word [0x60], 0x0B0C
        jmp short .m
.p:     cmp al, 2
        jne .m
        mov bl, 0x2D
.m:     add dl, 4               ; mode control port 3x8
        mov al, bl
        and al, 0xF7            ; display off while programming
        out dx, al
        mov [0x65], bl
        sub dl, 4
        xor al, al
.t:     mov ah, [cs:si]
        call crtc_wr
        inc si
        inc al
        cmp al, 14
        jb .t
        mov ax, 0x0720          ; blank the whole 16 KB (CGA) / 4 KB (MDA) buffer
        call vseg
        xor di, di
        mov cx, 0x2000
        cmp byte [0x49], 7
        jne .w
        mov cx, 0x800
.w:     rep stosw
        mov dx, [0x63]
        add dl, 4
        mov al, [0x65]
        out dx, al
        ret

vseg:                           ; ES = B000h (MDA) or B800h (CGA) from the CRTC port in the BDA
        mov es, [cs:v_seg]
        cmp word [0x63], 0x3B4
        jne .e
        mov es, [cs:v_seg + 2]
.e:      ret
v_seg: dw 0xB800, 0xB000

