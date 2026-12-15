; SPDX-License-Identifier: MIT
; FPUPROBE.COM - find WHICH instruction of FPUID's presence test stops the machine when there is no (or a different) 287 (own code, diagnosis only).
; Markers are lower case, hex digits upper case, '.' = finished. Every step is announced on COM1 by direct port I/O (bounded, never blocks), so a host reading COM1 sees the last letter before a stop.
;   a start   m<4 hex> = MSW (smsw)   b after FNINIT   c after the 200-pass settle loop   d after FNSTSW   e after FNSTCW
;   s<4 hex> = status word read (pre-set 5A5A so an empty socket shows as 5A5A)   w<4 hex> = control word (pre-set 5A5A)   . finished
; Build: nasm -f bin -o FPUPROBE.COM fpuprobe.asm       (-DDOSOUT: print a banner through INT 21h before FNINIT, as FPUID does)      Run from DOS; read COM1 at 9600 8N1.  Does not touch the disk.
        cpu 286
        bits 16
        org 0x100
start:  call com_init
        mov al, 'a'
        call tx
        mov al, 'm'
        call tx
        smsw ax
        call hex16
%ifdef DOSOUT
        mov dx, ban
        mov ah, 9
        int 0x21
%endif
        fninit
        mov al, 'b'
        call tx
        mov cx, 200
.settle: loop .settle
        mov al, 'c'
        call tx
        mov word [sw], 0x5A5A
        mov word [cw], 0x5A5A
        fnstsw [sw]
        mov al, 'd'
        call tx
        fnstcw [cw]
        mov al, 'e'
        call tx
        mov al, 's'
        call tx
        mov ax, [sw]
        call hex16
        mov al, 'w'
        call tx
        mov ax, [cw]
        call hex16
        mov al, '.'
        call tx
        mov ax, 0x4C00
        int 0x21

com_init:
        mov dx, 0x3FB
        mov al, 0x80
        out dx, al
        mov dx, 0x3F8
        mov al, 12
        out dx, al
        inc dx
        xor al, al
        out dx, al
        mov dx, 0x3FB
        mov al, 3
        out dx, al
        ret
tx:     mov [txb], al
        push dx
        push cx
        mov cx, 0xFFFF
.w:     mov dx, 0x3FD
        in al, dx
        test al, 0x20
        jnz .go
        loop .w
        pop cx
        pop dx
        ret
.go:    pop cx
        pop dx
        push dx
        mov dx, 0x3F8
        mov al, [txb]
        out dx, al
        pop dx
        ret
hex16:  push ax
        mov al, ah
        call hex8
        pop ax
hex8:   push ax
        shr al, 4
        call nib
        pop ax
        and al, 15
nib:    add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp tx
%ifdef DOSOUT
ban     db 13, 10, 'FPUPROBE banner via DOS', 13, 10, '$'
%endif
txb     db 0
sw      dw 0
cw      dw 0
