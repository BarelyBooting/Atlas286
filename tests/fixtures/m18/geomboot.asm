; SPDX-License-Identifier: MIT
; M18 FD-01 RED fixture (tests/test_m18_86box.py): a boot sector that asks INT 13h AH=08h for fixed disk 80h and writes the answer to COM1 (3F8h, set up by the
; BIOS): "GEOM AX=hhhh CX=hhhh DX=hhhh CF=c", then halts. CH/CL give the maximum cylinder and sectors, DH the maximum head. Own code (D2).
; Build: nasm -f bin geomboot.asm  (512 bytes, 55AAh at the end)
        cpu 286
        bits 16
        org 0x7C00
        cli
        xor ax, ax
        mov ds, ax
        mov ss, ax
        mov sp, 0x7C00
        sti
        mov ah, 0x08
        mov dl, 0x80
        int 0x13
        pushf
        push dx
        push cx
        push ax
        mov si, s_geom
        call puts
        pop ax
        call hex4
        mov si, s_cx
        call puts
        pop ax
        call hex4
        mov si, s_dx
        call puts
        pop ax
        call hex4
        mov si, s_cf
        call puts
        pop ax
        and al, 1
        add al, '0'
        call putc
        mov si, s_crlf
        call puts
.h:     hlt
        jmp .h
puts:   lodsb
        test al, al
        jz .r
        call putc
        jmp puts
.r:     ret
putc:   push dx
        push ax
        mov dx, 0x3FD
.w:     in al, dx
        test al, 0x20
        jz .w
        pop ax
        mov dx, 0x3F8
        out dx, al
        pop dx
        ret
hex4:   mov cx, 4
.l:     rol ax, 4
        push ax
        and al, 0x0F
        add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     call putc
        pop ax
        loop .l
        ret
s_geom: db 13, 10, 'GEOM AX=', 0
s_cx:   db ' CX=', 0
s_dx:   db ' DX=', 0
s_cf:   db ' CF=', 0
s_crlf: db 13, 10, 0
        times 510 - ($ - $$) db 0
        dw 0xAA55
