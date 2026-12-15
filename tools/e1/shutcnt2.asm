; SPDX-License-Identifier: MIT
; E1: SHUTCNT2.COM - print the shutdown-dispatch counters of a -DCOUNT_SHUT BIOS build, decimal.
; The counters are bytes at PRIV_SEG:0200..0203 (PRIV_SEG = 9FC0h, src/core/priv.inc): 09h, 0Ah, 05h, any other shutdown code.
; (tools/m9c/shutcnt.asm reads the old BDA place 40:E0 and is stale since M9d2; this one reads the private block.) Own code, D2. 286 instructions only.
; nasm -f bin -o SHUTCNT2.COM shutcnt2.asm
        cpu 286
        org 0x100
        mov ax, 0x9FC0
        mov es, ax
        mov dx, msg
        mov ah, 9
        int 0x21
        mov si, 0x200
        mov cx, 4
.l:     mov al, [es:si]
        xor ah, ah
        call dec3
        mov dl, ' '
        mov ah, 2
        int 0x21
        inc si
        loop .l
        mov dx, crlf
        mov ah, 9
        int 0x21
        ret
dec3:   mov bl, 100
        div bl                  ; al = hundreds, ah = rest
        mov bh, ah
        add al, '0'
        mov dl, al
        mov ah, 2
        int 0x21
        mov al, bh
        xor ah, ah
        mov bl, 10
        div bl
        mov bh, ah
        add al, '0'
        mov dl, al
        mov ah, 2
        int 0x21
        mov dl, bh
        add dl, '0'
        mov ah, 2
        int 0x21
        ret
msg:    db 'SHUTCNT 09h 0Ah 05h other = $'
crlf:   db 13, 10, '$'
