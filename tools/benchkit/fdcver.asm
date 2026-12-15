; SPDX-License-Identifier: MIT
; Atlas 286 bench helper: FDCVER.COM, the FDC VERSION probe (own code, D2).   nasm -f bin fdcver.asm -o FDCVER.COM   (cpu 286; mkcard.py builds it with NASM 3.02 by full path)
; M13 bench sheet step (the owner 2026-10-10): identify the floppy controller from software.  Research result Q4 (results\pb686-iron-2026-10-10\RESEARCH-RESULT-FLOPPY-B-CLAUDE.md):
;   VERSION (command 10h) returns ONE result byte: 90h = enhanced controller (82077AA, FDC37C78 and similar); a plain 765-class part treats 10h as an invalid command and
;   answers ST0 = 80h (nothing hangs).  Safe only with a CLEAN interrupt state: no seek/recalibrate interrupt may be pending (it must be consumed by SENSE INTERRUPT first,
;   or the next command is taken as invalid).  Order here: INT 13h AH=00h on drive A (the BIOS resets the FDC and consumes the four post-reset interrupt statuses), then
;   with interrupts off: wait for RQM with DIO clear (bounded), write 10h, wait for RQM with DIO set (bounded), read the byte, check that no further result byte waits.
; Output (one line each, to standard output, so "FDCVER > FDCVER.LOG" works over CTTY): the raw byte, the verdict, and any anomaly.  Writes nothing to any disk.
; Exit code: 0 = 90h (enhanced), 1 = 80h (765-class), 2 = another value, 3 = no answer (bounded wait expired).
        bits 16
        cpu 286
        org 0x100
start:  mov dx, m_title
        call puts
        xor ax, ax              ; INT 13h AH=00h, drive A: reset; the BIOS consumes the reset's interrupt statuses (clean interrupt state, Q4)
        xor dx, dx
        int 0x13
        mov [rst], ah
        cli                     ; the exchange itself with interrupts off
        mov dx, 0x3F4
        xor cx, cx
.w1:    in al, dx               ; RQM = 1 and DIO = 0: ready to take a command byte
        and al, 0xC0
        cmp al, 0x80
        je .s
        loop .w1
        jmp noans
.s:     inc dx
        mov al, 0x10            ; VERSION
        out dx, al
        dec dx
        mov cx, 40              ; ~12 us before the first status read after a command byte (as the BIOS does)
.d:     loop .d
        xor cx, cx
.w2:    in al, dx               ; RQM = 1 and DIO = 1: a result byte is ready
        and al, 0xC0
        cmp al, 0xC0
        je .r
        loop .w2
        jmp noans
.r:     inc dx
        in al, dx
        mov [res], al
        dec dx
        mov cx, 40
.d2:    loop .d2
        in al, dx               ; a second result byte waiting would be an anomaly (VERSION and the invalid answer are one byte each)
        mov [msr], al
        sti
        mov dx, m_byte
        call puts
        mov al, [res]
        call phex
        mov dx, m_crlf
        call puts
        mov al, [msr]
        and al, 0xC0
        cmp al, 0xC0
        jne .one
        mov dx, m_more
        call puts
.one:   mov al, [res]
        mov bl, 0
        mov dx, m_enh
        cmp al, 0x90
        je .out
        mov bl, 1
        mov dx, m_765
        cmp al, 0x80
        je .out
        mov bl, 2
        mov dx, m_other
.out:   call puts
        mov al, bl
        jmp quit
noans:  sti
        mov dx, m_none
        call puts
        mov al, 3
quit:   push ax
        mov dx, m_rst
        call puts
        mov al, [rst]
        call phex
        mov dx, m_crlf
        call puts
        pop ax
        mov ah, 0x4C
        int 0x21

puts:   mov ah, 9               ; DX -> '$'-terminated
        int 0x21
        ret
phex:   push ax                 ; AL -> two hex digits
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     mov dl, al
        mov ah, 2
        int 0x21
        ret

m_title db 'FDCVER: FDC VERSION probe (command 10h), after INT 13h AH=00h on drive A', 13, 10, '$'
m_byte  db 'VERSION result byte: $'
m_crlf  db 13, 10, '$'
m_enh   db 'RESULT 90h: enhanced controller (82077AA-class)', 13, 10, '$'
m_765   db 'RESULT 80h: plain 765-class controller (VERSION is an invalid command on it)', 13, 10, '$'
m_other db 'RESULT other: not 90h and not 80h (record the chip markings)', 13, 10, '$'
m_more  db 'ANOMALY: a second result byte is waiting after the first', 13, 10, '$'
m_none  db 'RESULT no answer: the FDC did not take the command or gave no result within the bounded wait', 13, 10, '$'
m_rst   db 'INT 13h AH=00h before the probe returned AH=$'
rst     db 0
res     db 0
msr     db 0
