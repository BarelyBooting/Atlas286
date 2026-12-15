; SPDX-License-Identifier: MIT
; KEYLOG.COM - reads N keys through INT 16h AH=10h (the enhanced read: gray keys show AL=E0h, F11/F12 show) and writes them as hex words to KEYLOG.TXT. Own code (D2). Build: nasm -f bin keylog.asm -o KEYLOG.COM
; Usage: KEYLOG [n]   n = number of keys to wait for (default 19; a decimal number). Gives up after about 60 s without reaching n. Used with KEYFEED (scripted keys) in 86Box, F1 evidence.
        cpu 286
        bits 16
        org 0x100
start:  mov byte [want], 19
        mov si, 0x81
.sk:    lodsb
        cmp al, 13
        je .go
        cmp al, '0'
        jb .sk
        cmp al, '9'
        ja .sk
        xor bx, bx
.dg:    sub al, '0'
        mov cl, al
        xor ch, ch
        mov ax, bx
        mov dx, 10
        mul dx
        add ax, cx
        mov bx, ax
        lodsb
        cmp al, '0'
        jb .dn
        cmp al, '9'
        jbe .dg
.dn:    mov [want], bl
.go:    call ticks
        mov bx, ax
        add bx, 1100                    ; about 60 s
        mov [limit], bx
        mov di, out
        mov byte [got], 0
.lp:    mov ah, 0x11
        int 0x16
        jnz .key
        call ticks
        sub ax, [limit]
        js .lp
        jmp .done
.key:   mov ah, 0x10
        int 0x16
        call hex16
        mov al, ' '
        stosb
        inc byte [got]
        mov al, [got]
        cmp al, [want]
        jb .lp
.done:  mov al, 13
        stosb
        mov al, 10
        stosb
        mov dx, name
        xor cx, cx
        mov ah, 0x3C
        int 0x21
        jc .x
        mov bx, ax
        mov cx, di
        sub cx, out
        mov dx, out
        mov ah, 0x40
        int 0x21
        mov ah, 0x3E
        int 0x21
.x:     mov dx, msg
        mov ah, 9
        int 0x21
        mov ax, 0x4C00
        int 0x21
ticks:  push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x6C]
        pop ds
        ret
hex16:  push ax
        mov al, ah
        call hex8
        pop ax
hex8:   push ax
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     stosb
        ret
name:   db 'KEYLOG.TXT', 0
msg:    db 'KEYLOG done', 13, 10, '$'
want:   db 19
got:    db 0
limit:  dw 0
out:    times 600 db 0
