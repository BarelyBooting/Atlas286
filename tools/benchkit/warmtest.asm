; SPDX-License-Identifier: MIT
; WARMTEST.COM - M9d2 bench helper (own code, D2). Two modes by command tail:
;   WARMTEST W   write the sentinel 'WARMKEEP' at 3000:0000, set 40:72 = 1234h (the Ctrl-Alt-Del flag) and jump to FFFF:0000 (what Ctrl-Alt-Del does): a warm POST.
;   WARMTEST C   check: print "WARM: sentinel kept (POST ran warm, base memory not re-initialised)" or "COLD: sentinel gone", then the private-block signature state
;                (ATLP + complement + length 0400h found at KB 639..512, same scan as ATLTEST T14) and 40:13.
; Build: nasm -f bin warmtest.asm -o WARMTEST.COM
        cpu 286
        bits 16
        org 0x100
start:  mov si, 0x81
.t:     lodsb
        cmp al, 13
        je .c
        or al, 0x20
        cmp al, 'w'
        jne .t
        cli
        mov ax, 0x3000
        mov ds, ax
        mov es, ax
        xor di, di
        mov si, sent
        push cs
        pop ds                  ; source = CS:sent
        mov ax, 0x3000
        mov es, ax
        mov cx, 4
        cld
        rep movsw
        mov ax, 0x40
        mov ds, ax
        mov word [0x72], 0x1234
        jmp 0xFFFF:0x0000
.c:     push cs
        pop es
        mov ax, 0x3000
        mov ds, ax
        xor si, si
        mov di, sent
        mov cx, 4
        cld
        repe cmpsw
        push cs
        pop ds
        mov dx, s_warm
        je .p1
        mov dx, s_cold
.p1:    mov ah, 9
        int 0x21
        mov bx, 639
.n:     mov ax, bx
        mov cl, 6
        shl ax, cl
        mov es, ax
        cmp word [es:0], 0x5441
        jne .nx
        cmp word [es:2], 0x504C
        jne .nx
        cmp word [es:4], 0xABBE
        jne .nx
        cmp word [es:6], 0xAFB3
        jne .nx
        cmp word [es:8], 0x400
        jne .nx
        mov dx, s_blk
        mov ah, 9
        int 0x21
        jmp short .k
.nx:    dec bx
        cmp bx, 512
        jae .n
        mov dx, s_noblk
        mov ah, 9
        int 0x21
.k:     mov ax, 0x40
        mov ds, ax
        mov ax, [0x13]
        push cs
        pop ds
        call pdec
        mov dx, s_kb
        mov ah, 9
        int 0x21
        mov ax, 0x4C00
        int 0x21
pdec:   mov bx, 10
        xor cx, cx
.d:     xor dx, dx
        div bx
        push dx
        inc cx
        test ax, ax
        jnz .d
.o:     pop dx
        add dl, '0'
        mov ah, 2
        int 0x21
        loop .o
        ret
sent    db 'WARMKEEP'
s_warm  db 'WARM: sentinel kept (POST ran warm, base memory not re-initialised)', 13, 10, '$'
s_cold  db 'COLD: sentinel gone (POST ran cold)', 13, 10, '$'
s_blk   db 'PRIVATE BLOCK: found, signature ATLP + complement + length 0400h valid', 13, 10, '$'
s_noblk db 'PRIVATE BLOCK: NOT FOUND', 13, 10, '$'
s_kb    db ' = 40:13 (KB)', 13, 10, '$'
