; SPDX-License-Identifier: MIT
; M6b floppy test boot sector (86Box evidence tool, our own code). tools/mkfloppy.py patches the BPB, name, and the test table.
; Prints the drive geometry from INT 13h AH=08, reads each test point through INT 13h AH=02 and compares 8 tag bytes,
; sets media (AH=18h), formats cylinder 2 head 0 (AH=05h), reads the track back (86Box leaves raw .img data unchanged by a format: only AH=0 and a good read-back are checked), then prints PASS or FAIL.
        cpu 286
bits 16
org 0x7C00
        jmp short s1
        nop
        times 0x3E - 3 db 0             ; BPB 03h..3Dh (patched)
s1:     cli
        xor ax, ax
        mov ds, ax
        mov es, ax
        mov ss, ax
        mov sp, 0x7C00
        sti
        mov [drv], dl
        mov ax, 0x0E31
        int 0x10
        mov ax, 0x0202                  ; stage 2 = sectors 2-3 (reserved sectors = 3)
        mov cx, 2
        xor dh, dh
        mov bx, 0x7E00
        int 0x13
        jc .f
        mov ax, 0x0E32
        int 0x10
        jmp 0x0000:start
.f:     mov ax, 0x0E45
        int 0x10
        jmp $
drv:    db 0
times 510 - ($ - $$) db 0
dw 0xAA55
tname:  times 12 db 0                   ; 200h
ntests: db 0                            ; 20Ch
mcyl:   db 0                            ; 20Dh media max cylinder
mspt:   db 0                            ; 20Eh media sectors per track
table:  times 6 * 11 db 0               ; 20Fh: cyl, head, sec, tag[8]
%if $ - $$ != 0x200 + 81
%error layout
%endif
start:  mov byte [bad], 0
        mov si, tname
        call puts
        mov ah, 8
        mov dl, [drv]
        int 0x13
        xor ax, ax
        mov es, ax
        jc .n8
        push cx
        push cx
        push bx
        mov si, s_t
        call puts
        pop ax
        call hexb
        mov si, s_c
        call puts
        pop ax
        mov al, ah
        call hexb
        mov si, s_s
        call puts
        pop ax
        and al, 0x3F
        call hexb
        jmp short .tests
.n8:    mov si, s_f
        call puts
        inc byte [bad]
.tests: mov si, s_nl
        call puts
        mov di, table
        xor cx, cx
        mov cl, [ntests]
.t:     push cx
        push di
        mov al, [di]
        call hexb
        mov al, [di + 1]
        call hexb
        mov al, [di + 2]
        call hexb
        mov ch, [di]
        mov dh, [di + 1]
        mov cl, [di + 2]
        call rd
        pop di
        jc .tf
        push di
        add di, 3
        mov si, di
        mov di, 0x8400
        mov cx, 8
        repe cmpsb
        pop di
        jne .tm
        mov si, s_ok
        call puts
        jmp short .tn
.tm:    mov si, s_mm
        call puts
        inc byte [bad]
        jmp short .tn
.tf:    mov al, ah
        call hexb
        mov si, s_f
        call puts
        inc byte [bad]
.tn:    mov si, s_nl
        call puts
        add di, 11
        pop cx
        loop .t
        ; set media, format cyl 2 head 0, read back
        mov ah, 0x18
        mov ch, [mcyl]
        mov cl, [mspt]
        mov dl, [drv]
        int 0x13
        xor ax, ax
        mov es, ax
        mov si, s_fm
        call puts
        xor cx, cx
        mov cl, [mspt]
        mov di, 0x8800
        mov bl, 1
.l:     mov byte [di], 2
        mov byte [di + 1], 0
        mov [di + 2], bl
        mov byte [di + 3], 2
        add di, 4
        inc bl
        loop .l
        mov ah, 5
        mov al, [mspt]
        mov ch, 2
        mov dh, 0
        mov dl, [drv]
        mov bx, 0x8800
        int 0x13
        xor ax, ax
        mov es, ax
        jc .ff
        mov ch, 2
        xor dh, dh
        mov cl, 1
        call rd
        jc .ff
.fmok:  mov al, [0x8400]
        call hexb
        mov si, s_ok
        call puts
        jmp short .end
.ff:    mov al, ah
        call hexb
        mov si, s_f
        call puts
        inc byte [bad]
.end:   mov si, s_nl
        call puts
        mov si, s_pass
        cmp byte [bad], 0
        je .pr
        mov si, s_fail
.pr:    call puts
        cli
        hlt
        jmp $
rd:                                     ; CH, DH, CL set: read 1 sector to 0:7E00, AH/CF out
        mov dl, [drv]
        mov bx, 0x8400
        mov ax, 0x0201
        int 0x13
        ret
puts:   lodsb
        or al, al
        jz .r
        mov ah, 0x0E
        mov bx, 7
        int 0x10
        jmp puts
.r:     ret
hexb:   push ax
        shr al, 4
        call hexn
        pop ax
hexn:   and al, 15
        add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     mov ah, 0x0E
        mov bx, 7
        int 0x10
        ret
bad:    db 0
s_t:    db ' T=', 0
s_c:    db ' C=', 0
s_s:    db ' S=', 0
s_ok:   db ' ok', 0
s_mm:   db ' MISMATCH', 0
s_f:    db ' FAIL', 0
s_fm:   db 'format c2h0:', 0
s_pass: db 'RESULT PASS', 0
s_fail: db 'RESULT FAIL', 0
s_nl:   db 13, 10, 0
times 1536 - ($ - $$) db 0
