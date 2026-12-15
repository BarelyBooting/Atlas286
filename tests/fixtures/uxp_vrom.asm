; SPDX-License-Identifier: MIT
; M15 UXP (UX-01) test fixture, our own code: a minimal video option ROM for tests/test_m15_uxp.py U3. Assembled by the test (NASM), never part of an image.
; At init it takes INT 10h, writes the marker UXPVROM at B800:0000 (row 0, its "sign-on"), and leaves BDA 40:49 = VMODE, 40:4A = 80, 40:62 = VPAGE,
; the page-0 cursor on row 1. Its INT 10h: AH=00h clears the screen (a mode set wipes the sign-on, as a real card does), 02h/03h cursor, 0Eh teletype
; (no scrolling: the last row is reused), 0Fh returns 40:49 / 40:4A / 40:62; anything else returns unchanged.
; -DVMODE=n (default 3), -DVPAGE=n (default 0) give the variants: a text mode on page 0 (the sign-on must survive), a graphics mode or page 1 (it must not).
        bits 16
        cpu 286
        org 0
%ifndef VMODE
%define VMODE 3
%endif
%ifndef VPAGE
%define VPAGE 0
%endif
        db 0x55, 0xAA, 4                ; 4 x 512 bytes
        jmp near init
marker: db 'UXPVROM', 0

init:   pusha
        push ds
        push es
        xor ax, ax
        mov ds, ax
        mov word [0x40], handler
        mov word [0x42], cs
        mov ax, 0xB800
        mov es, ax
        xor di, di
        mov si, marker
        cld
.m:     cs lodsb
        test al, al
        jz .md
        mov ah, 0x07
        stosw
        jmp .m
.md:    mov byte [0x449], VMODE
        mov word [0x44A], 80
        mov byte [0x462], VPAGE
        mov word [0x450], 0x0100        ; page 0 cursor: row 1, column 0 (below the sign-on)
        pop es
        pop ds
        popa
        retf

handler:
        cmp ah, 0x0F
        je f0f
        cmp ah, 0x0E
        je f0e
        cmp ah, 0x00
        je f00
        cmp ah, 0x02
        je f02
        cmp ah, 0x03
        je f03
        iret

f0f:    push ds
        push 0
        pop ds
        mov al, [0x449]
        mov ah, [0x44A]
        mov bh, [0x462]
        pop ds
        iret

f02:    push ds
        push 0
        pop ds
        mov [0x450], dx
        pop ds
        iret

f03:    push ds
        push 0
        pop ds
        mov dx, [0x450]
        mov cx, 0x0607
        pop ds
        iret

f00:    pusha
        push ds
        push es
        xor bx, bx
        mov ds, bx
        and al, 0x7F
        mov [0x449], al
        mov word [0x450], 0
        mov byte [0x462], 0
        mov bx, 0xB800
        mov es, bx
        xor di, di
        mov cx, 2000
        mov ax, 0x0720
        cld
        rep stosw
        pop es
        pop ds
        popa
        iret

f0e:    pusha
        push ds
        push es
        xor bx, bx
        mov ds, bx
        mov bx, 0xB800
        mov es, bx
        mov dx, [0x450]                 ; DH = row, DL = column
        cmp al, 13
        jne .n1
        xor dl, dl
        jmp short .st
.n1:    cmp al, 10
        jne .n2
        inc dh
        jmp short .st
.n2:    cmp al, 8
        jne .n3
        test dl, dl
        jz .st
        dec dl
        jmp short .st
.n3:    cmp al, 7
        je .st
        push ax
        mov al, dh
        mov bl, 80
        mul bl
        add al, dl
        adc ah, 0
        shl ax, 1
        mov di, ax
        pop ax
        mov ah, 0x07
        stosw
        inc dl
        cmp dl, 80
        jb .st
        xor dl, dl
        inc dh
.st:    cmp dh, 25
        jb .ok
        mov dh, 24
.ok:    mov [0x450], dx
        pop es
        pop ds
        popa
        iret
