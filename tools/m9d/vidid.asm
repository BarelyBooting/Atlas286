; SPDX-License-Identifier: MIT
; VIDID.COM (M9d diagnostic, own code): prints what the F2 finding needs, one line each, to the screen and to VIDID.LOG.
;   INT 10h AX=1A00h (AL, BL, BH), the dword at 40:A8 (EGA/VGA Video Save Pointer Table) and the 16 bytes it points at the DCC offset,
;   INT 11h, INT 12h, 40:0E, DOS time (INT 21h 2Ch), RTC time (INT 1Ah 02h), BDA tick count.
; Build: nasm -f bin vidid.asm -o VIDID.COM
        cpu 286
        bits 16
        org 0x100
start:  mov si, s_a
        call puts
        mov ax, 0x1A00
        xor bx, bx
        int 0x10
        push bx
        push ax
        call hexal
        mov al, ' '
        call putc
        pop ax
        pop bx
        push bx
        mov al, bl
        call hexal
        mov al, ' '
        call putc
        pop bx
        mov al, bh
        call hexal
        call crlf
        mov si, s_b
        call puts
        push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0xA8]
        mov dx, [0xAA]
        mov bx, [0x0E]
        mov cx, [0x13]
        pop ds
        push cx
        push bx
        push ax
        mov ax, dx
        call hexax
        pop ax
        call hexax
        call crlf
        mov si, s_c
        call puts
        int 0x11
        call hexax
        mov al, ' '
        call putc
        pop bx                  ; 40:0E
        mov ax, bx
        call hexax
        mov al, ' '
        call putc
        int 0x12
        call hexax
        pop cx
        mov al, ' '
        call putc
        mov ax, cx
        call hexax
        call crlf
        mov si, s_d
        call puts
        mov ah, 0x2C
        int 0x21
        push dx
        push cx
        mov al, ch
        call hexal
        mov al, ':'
        call putc
        pop cx
        mov al, cl
        call hexal
        mov al, ':'
        call putc
        pop dx
        mov al, dh
        call hexal
        mov si, s_e
        call puts
        mov ah, 2
        int 0x1A
        push dx
        push cx
        mov al, ch
        call hexal
        mov al, ':'
        call putc
        pop cx
        mov al, cl
        call hexal
        mov al, ':'
        call putc
        pop dx
        mov al, dh
        call hexal
        mov si, s_f
        call puts
        xor ax, ax
        int 0x1A
        mov ax, cx
        call hexax
        mov ax, dx
        call hexax
        call crlf
        ; log
        mov dx, s_log
        xor cx, cx
        mov ah, 0x3C
        int 0x21
        jc .x
        mov bx, ax
        mov cx, [lp]
        mov dx, lbuf
        mov ah, 0x40
        int 0x21
        mov ah, 0x3E
        int 0x21
.x:     mov ax, 0x4C00
        int 0x21

putc:   push ax
        push bx
        push dx
        mov dl, al
        mov ah, 2
        int 0x21
        pop dx
        pop bx
        pop ax
        mov bx, [lp]
        mov [lbuf + bx], al
        inc word [lp]
        ret
puts:   lodsb
        test al, al
        jz .e
        call putc
        jmp puts
.e:     ret
crlf:   mov al, 13
        call putc
        mov al, 10
        jmp putc
hexax:  push ax
        mov al, ah
        call hexal
        pop ax
hexal:  push ax
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp putc
lp      dw 0
s_a     db 'VID 1A00 AL BL BH: ', 0
s_b     db 'VID 40:A8 dword (hi lo): ', 0
s_c     db 'INT11 40:0E INT12 40:13: ', 0
s_d     db 'TIME dos ', 0
s_e     db ' rtc ', 0
s_f     db ' ticks(cx dx) ', 0
s_log   db 'VIDID.LOG', 0
lbuf:
