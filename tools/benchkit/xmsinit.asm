; SPDX-License-Identifier: MIT
; XMSINIT.COM - write every byte of extended memory once, through INT 15h 87h (own code).
; Purpose (PB686 bench 2026-10-06): HIMEM halts with "I/O channel check". Hypothesis: the
; RAMBANK's parity bits are random until written, so the first read of an unwritten location
; raises IOCHK. Run this under plain DOS (no HIMEM), then Ctrl-Alt-Del (the warm path keeps
; memory), then load HIMEM. HIMEM loading = hypothesis confirmed. Data written is whatever is
; in conventional memory at 1000:0000; only the act of writing matters (parity is set on write).
; Build: nasm -f bin -o XMSINIT.COM xmsinit.asm
        cpu 286
        org 0x100
        mov dx, s_hello
        call puts
        mov ah, 0x88                    ; extended memory size in KB
        int 0x15
        jc fail88
        mov [kb], ax
        call pdec
        mov dx, s_kb
        call puts
        mov ax, [kb]
        mov cl, 6
        shr ax, cl                      ; number of 64 KB chunks
        mov [left], ax
        or ax, ax
        jz none
.next:  mov byte [dst_hi], 0            ; dst base bits 16-23 = 10h + chunk index (set below)
        mov al, [chunk]
        add al, 0x10
        mov [dst_hi], al
        push cs
        pop es
        mov si, gdt
        mov cx, 0x8000                  ; 32768 words = 64 KB
        mov ah, 0x87
        int 0x15
        jc fail87
        mov dl, '.'
        mov ah, 2
        int 0x21
        inc byte [chunk]
        dec word [left]
        jnz .next
        mov dx, s_done
        call puts
        mov ax, 0x4C00
        int 0x21
none:   mov dx, s_none
        call puts
        mov ax, 0x4C01
        int 0x21
fail88: mov dx, s_f88
        call puts
        mov ax, 0x4C02
        int 0x21
fail87: push ax
        mov dx, s_f87
        call puts
        pop ax
        mov al, ah
        call phex
        mov dx, s_at
        call puts
        mov al, [chunk]
        call phex
        mov dx, s_crlf
        call puts
        mov ax, 0x4C03
        int 0x21

puts:   mov ah, 9
        int 0x21
        ret
phex:   push ax                         ; AL as two hex digits
        mov cl, 4
        shr al, cl
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     mov dl, al
        mov ah, 2
        int 0x21
        ret
pdec:   xor cx, cx                      ; AX in decimal
        mov bx, 10
.d:     xor dx, dx
        div bx
        push dx
        inc cx
        or ax, ax
        jnz .d
.p:     pop dx
        add dl, '0'
        mov ah, 2
        int 0x21
        loop .p
        ret

kb      dw 0
left    dw 0
chunk   db 0
; INT 15h 87h GDT: null, GDT (BIOS fills), source, destination, BIOS CS, BIOS SS
gdt:    times 16 db 0
        dw 0xFFFF, 0x0000               ; source: limit 64 KB, base 010000h (conventional 1000:0000)
        db 0x01, 0x93
        dw 0
        dw 0xFFFF, 0x0000               ; destination: limit 64 KB, base (dst_hi):0000
dst_hi  db 0x10
        db 0x93
        dw 0
        times 16 db 0

s_hello db 'XMSINIT - write all extended memory once (INT 15h 87h)', 13, 10, 'Extended memory: $'
s_kb    db ' KB', 13, 10, 'Writing 64 KB chunks: $'
s_done  db 13, 10, 'Done. Now Ctrl-Alt-Del (warm boot keeps memory) and pick choice 2 or 3.', 13, 10, '$'
s_none  db 'No extended memory reported; nothing to do.', 13, 10, '$'
s_f88   db 'FAIL: INT 15h 88h returned carry.', 13, 10, '$'
s_f87   db 13, 10, 'FAIL: INT 15h 87h AH=$'
s_at    db ' at chunk $'
s_crlf  db 13, 10, '$'
