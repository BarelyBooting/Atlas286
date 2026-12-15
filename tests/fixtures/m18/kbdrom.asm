; SPDX-License-Identifier: MIT
; M18 IS-03 RED fixture (tests/test_m18_86box.py): an 8 KB option ROM whose init waits for a key with INT 16h AH=00h, as an Adaptec Ctrl-A prompt, an XUB
; hotkey or a NIC boot prompt does. It injects the key itself through the 8042 (command D2h, "write keyboard output buffer"), so no host keystroke is needed:
; the byte only reaches INT 16h if the BIOS left IRQ 1 unmasked and INT 09h installed for the option-ROM scan. Progress goes straight to COM1 (3F8h), which the
; BIOS set up before the scan: "KTEST WAIT" before the INT 16h call, "KTEST GOT hhhh" (AX) after it. Own code (D2). Build: nasm -f bin kbdrom.asm
        cpu 286
        bits 16
        org 0
        db 0x55, 0xAA, 16               ; 16 x 512 = 8 KB
        jmp init
init:   pusha
        push ds
        push cs
        pop ds
        mov si, s_wait
        call puts
        call ibf
        mov al, 0xD2                    ; write the 8042 output buffer as if the keyboard had sent it
        out 0x64, al
        call ibf
        mov al, 0x1C                    ; Enter make (scan code set 1: the output buffer holds the translated code)
        out 0x60, al
        xor ah, ah
        int 0x16                        ; wait for a key
        push ax
        mov si, s_got
        call puts
        pop ax
        call hex4
        mov si, s_crlf
        call puts
        pop ds
        popa
        retf
ibf:    xor cx, cx
.l:     in al, 0x64
        test al, 2
        loopnz .l
        ret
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
.h:     rol ax, 4
        push ax
        and al, 0x0F
        add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     call putc
        pop ax
        loop .h
        ret
s_wait: db 13, 10, 'KTEST WAIT', 13, 10, 0
s_got:  db 'KTEST GOT ', 0
s_crlf: db 13, 10, 0
        times 8191 - ($ - $$) db 0
        db 0                            ; checksum byte, set by the test
