; SPDX-License-Identifier: MIT
; M9c: SHUTCNT.COM - print the diagnostic shutdown counters of a COUNT_SHUT BIOS build (BDA 40:E0..E3): 09h, 0Ah, 05h, other. Own code.
        cpu 286
        org 0x100
        mov ax, 0x40
        mov es, ax
        mov dx, msg
        mov ah, 9
        int 0x21
        mov si, 0xE0
        mov cx, 4
.l:     mov al, [es:si]
        call hex
        mov dl, ' '
        mov ah, 2
        int 0x21
        inc si
        loop .l
        mov dx, crlf
        mov ah, 9
        int 0x21
        ret
hex:    push ax
        shr al, 4
        call nib
        pop ax
        and al, 15
nib:    cmp al, 10
        sbb al, 0x69
        das
        mov dl, al
        mov ah, 2
        int 0x21
        ret
msg:    db 'SHUT 09 0A 05 other: $'
crlf:   db 13, 10, '$'
