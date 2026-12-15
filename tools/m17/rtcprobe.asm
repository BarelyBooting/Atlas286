; SPDX-License-Identifier: MIT
; RTCPROBE.COM (M17 deterministic S1, own code): what the guest clock reads, for tools/smoke.py s1/rtc/* to judge on the host.
; One line each on stdout (the S1 row redirects it to C:\RTC.TXT):
;   RTCPROBE 1
;   I1A04 CF=c CX=cccc DX=dddd      INT 1Ah AH=04h (CH century, CL year, DH month, DL day; BCD as Atlas returns it)
;   I1A02 CF=c CX=cccc DX=dddd      INT 1Ah AH=02h (CH hours, CL minutes, DH seconds, DL DST flag)
;   D2A CX=cccc DX=dddd             INT 21h AH=2Ah, DOS date (CX year, DH month, DL day; binary)
;   D2C CX=cccc DX=dddd             INT 21h AH=2Ch, DOS time (CH hours, CL minutes, DH seconds, DL hundredths; binary)
;   CMOS0 xx xx ... (32 bytes)      CMOS 00h-1Fh, raw, through ports 70h/71h (NMI masked while reading, back on at the end)
;   CMOS2 xx xx ... (32 bytes)      CMOS 20h-3Fh
;   END
; The probe judges nothing; the expectations are derived on the host from the staged NVR fixture (tools/nvrdate.py).
; Build: nasm -f bin tools/m17/rtcprobe.asm -o RTCPROBE.COM
        cpu 286
        bits 16
        org 0x100
start:  mov dx, s_head
        call pstr
        mov ah, 0x04
        mov si, s_i04
        call i1a
        mov ah, 0x02
        mov si, s_i02
        call i1a
        mov ah, 0x2A
        int 0x21
        push dx
        push cx
        mov dx, s_d2a
        call pstr
        pop ax
        call hexw
        mov dx, s_dx
        call pstr
        pop ax
        call hexw
        call crlf
        mov ah, 0x2C
        int 0x21
        push dx
        push cx
        mov dx, s_d2c
        call pstr
        pop ax
        call hexw
        mov dx, s_dx
        call pstr
        pop ax
        call hexw
        call crlf
        xor bl, bl
        mov dx, s_c0
        call dump
        mov bl, 0x20
        mov dx, s_c2
        call dump
        mov al, 0x0D            ; leave the index on 0Dh with bit 7 clear: NMI enabled again
        out 0x70, al
        mov dx, s_end
        call pstr
        mov ax, 0x4C00
        int 0x21

i1a:    push si                 ; AH = function; prints "<si>CF=c CX=cccc DX=dddd"
        xor cx, cx
        xor dx, dx
        clc
        int 0x1A
        pushf
        push dx
        push cx
        mov dx, si
        call pstr
        pop cx
        pop dx
        pop ax
        push dx
        push cx
        and al, 1
        add al, '0'
        call pch
        mov dx, s_cx
        call pstr
        pop ax
        call hexw
        mov dx, s_dx
        call pstr
        pop ax
        call hexw
        call crlf
        pop si
        ret

dump:   call pstr               ; DX = label, BL = first register; 32 bytes
        mov cx, 32
.l:     mov al, ' '
        call pch
        mov al, bl
        or al, 0x80
        cli
        out 0x70, al
        jmp short $+2
        in al, 0x71
        sti
        call hexb
        inc bl
        loop .l
        call crlf
        ret

hexw:   push ax
        mov al, ah
        call hexb
        pop ax
hexb:   push ax
        shr al, 4
        call hexn
        pop ax
hexn:   and al, 0x0F
        add al, '0'
        cmp al, '9'
        jbe pch
        add al, 7
pch:    push ax
        push dx
        mov dl, al
        mov ah, 0x02
        int 0x21
        pop dx
        pop ax
        ret
crlf:   mov dx, s_crlf
pstr:   push ax
        mov ah, 0x09
        int 0x21
        pop ax
        ret

s_head: db 'RTCPROBE 1', 13, 10, '$'
s_i04:  db 'I1A04 CF=$'
s_i02:  db 'I1A02 CF=$'
s_d2a:  db 'D2A CX=$'
s_d2c:  db 'D2C CX=$'
s_cx:   db ' CX=$'
s_dx:   db ' DX=$'
s_c0:   db 'CMOS0$'
s_c2:   db 'CMOS2$'
s_end:  db 'END', 13, 10, '$'
s_crlf: db 13, 10, '$'
