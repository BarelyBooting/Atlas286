; SPDX-License-Identifier: MIT
; E1: E1MARK.COM - a DOS program that writes C:\E1CHILD.TXT ("E1 child ran") and exits: proof that a DOS child launched from Windows really executed.  Own code, D2.
        cpu 286
        org 0x100
        mov dx, fname
        xor cx, cx
        mov ah, 0x3C
        int 0x21
        jc .out
        mov bx, ax
        mov dx, text
        mov cx, tlen
        mov ah, 0x40
        int 0x21
        mov ah, 0x3E
        int 0x21
.out:   mov ax, 0x4C00
        int 0x21
fname:  db 'C:', 92, 'E1CHILD.TXT', 0
text:   db 'E1 child ran', 13, 10
tlen    equ $ - text
