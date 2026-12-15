; SPDX-License-Identifier: MIT
; E1: FAKEVER.COM - a tiny TSR that makes INT 21h AH=30h report DOS 3.30 (AL=3, AH=30).  Own code, D2.
; Variants: default 3.30 (AX=1E03h: AL = major, AH = minor); nasm -DFAKEAX=0x0104 gives 4.01 (FAKEV401.COM, needed by Windows/286 2.11: with 3.30 it stalls on its logo, with 5.00 it refuses to start).
; Why: Windows/286 2.x and 2.03 refuse to start on MS-DOS 6.22 ("Incorrect DOS version"); MS-DOS 6.22's own SETVER would do the same job (media/config issue,
; not a BIOS matter).  Only AH=30h is changed; AX=3306h (true version) and everything else pass through.   nasm -f bin -o FAKEVER.COM fakever.asm
%ifndef FAKEAX
%define FAKEAX 0x1E03
%endif
        cpu 286
        org 0x100
        jmp init
old:    dd 0
new:    cmp ah, 0x30
        jne .pass
        mov ax, FAKEAX          ; AL = 3 (major), AH = 30 (minor) -> 3.30
        xor bx, bx
        iret
.pass:  jmp far [cs:old]
init:   mov ax, 0x3521
        int 0x21
        mov [old], bx
        mov [old + 2], es
        mov dx, new
        mov ax, 0x2521
        int 0x21
        mov dx, msg
        mov ah, 9
        int 0x21
        mov dx, init
        int 0x27
msg:    db 'FAKEVER: INT 21h AH=30h reports 3.30', 13, 10, '$'
