; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M9e bench helper: FCMP.COM, byte-for-byte compare of two files (own code, D2).   nasm -f bin fcmp.asm -o FCMP.COM
; usage: FCMP file1 file2      prints "FCMP OK n bytes", "FCMP DIFF at offset n" or "FCMP error ..." ; ERRORLEVEL 0 equal, 1 differ, 2 error
        org 0x100
        cpu 286
start:  mov si, 0x81
        call skipsp
        mov dx, si
        call word_end                   ; name 1 -> ASCIIZ
        mov di, si
        call skipsp
        mov bp, si
        call word_end
        cmp byte [bp], 13
        je usage
        mov ax, 0x3D00
        int 0x21                        ; DX = name 1 (still)
        jc operr
        mov [h1], ax
        mov dx, bp
        mov ax, 0x3D00
        int 0x21
        jc operr
        mov [h2], ax
        xor ax, ax
        mov [pos], ax
        mov [pos + 2], ax
.blk:   mov bx, [h1]
        mov dx, buf1
        mov cx, 4096
        mov ah, 0x3F
        int 0x21
        jc rderr
        mov [n1], ax
        mov bx, [h2]
        mov dx, buf2
        mov cx, 4096
        mov ah, 0x3F
        int 0x21
        jc rderr
        mov cx, [n1]
        cmp ax, cx
        jne .len
        jcxz .same
        mov si, buf1
        mov di, buf2
        xor bx, bx
.c:     mov al, [si + bx]
        cmp al, [di + bx]
        jne .diff
        inc bx
        loop .c
        add [pos], bx
        adc word [pos + 2], 0
        cmp word [n1], 4096
        je .blk
.same:  mov dx, m_ok
        call puts
        mov ax, [pos]
        mov dx, [pos + 2]
        call pdec
        mov dx, m_by
        call puts
        mov ax, 0x4C00
        int 0x21
.len:   mov dx, m_len
        call puts
        mov ax, 0x4C01
        int 0x21
.diff:  add [pos], bx
        adc word [pos + 2], 0
        mov dx, m_df
        call puts
        mov ax, [pos]
        mov dx, [pos + 2]
        call pdec
        mov dx, m_nl
        call puts
        mov ax, 0x4C01
        int 0x21
usage:  mov dx, m_us
        call puts
        mov ax, 0x4C02
        int 0x21
operr:  mov dx, m_oe
        call puts
        mov ax, 0x4C02
        int 0x21
rderr:  mov dx, m_re
        call puts
        mov ax, 0x4C02
        int 0x21

skipsp: cmp byte [si], ' '
        jne .r
        inc si
        jmp skipsp
.r:     ret
word_end:                               ; SI at a word: terminate it with 0, SI just after (at the next char)
.l:     cmp byte [si], ' '
        je .t
        cmp byte [si], 13
        je .e
        inc si
        jmp .l
.t:     mov byte [si], 0
        inc si
        ret
.e:     mov byte [si], 0
        ret
puts:   mov ah, 9
        int 0x21
        ret
pdec:                                   ; DX:AX unsigned
        mov bx, 10
        xor cx, cx
.d:     mov [t], ax
        mov ax, dx
        xor dx, dx
        div bx
        mov si, ax
        mov ax, [t]
        div bx
        push dx
        inc cx
        mov dx, si
        or si, ax
        jnz .d
.p:     pop dx
        add dl, '0'
        mov ah, 2
        int 0x21
        loop .p
        ret
m_ok:   db 'FCMP OK $'
m_by:   db ' bytes', 13, 10, '$'
m_df:   db 'FCMP DIFF at offset $'
m_nl:   db 13, 10, '$'
m_len:  db 'FCMP DIFF: lengths differ', 13, 10, '$'
m_us:   db 'usage: FCMP file1 file2', 13, 10, '$'
m_oe:   db 'FCMP error: cannot open a file', 13, 10, '$'
m_re:   db 'FCMP error: read failed', 13, 10, '$'
h1:     dw 0
h2:     dw 0
n1:     dw 0
t:      dw 0
pos:    dw 0, 0
buf1    equ 0x2000
buf2    equ 0x3000
