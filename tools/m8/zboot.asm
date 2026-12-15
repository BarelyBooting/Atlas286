; SPDX-License-Identifier: MIT
; M8 Zip test boot sector (our own, 86Box evidence tool): the MBR slot of a Zip image, booted through INT 13h CHS read of sector 0.
; Prints DL, AH=08 geometry, a CHS read (C1 H0 S1 = LBA 2048, tag ZIPCHS10), an AH=42h read (LBA 1, tag ZIPLBA01),
; a CHS write (C0 H0 S4) with read-back, AH=15h type. Prints RESULT PASS / FAIL.
bits 16
cpu 286
org 0x7C00
BUF     equ 0x8000
bad     equ 0x8300
drv     equ 0x8301
dap     equ 0x8310
start:  cli
        xor ax, ax
        mov ds, ax
        mov es, ax
        mov ss, ax
        mov sp, 0x7C00
        sti
        mov [drv], dl
        mov byte [bad], 0
        mov si, s_dl
        call puts
        mov al, [drv]
        call hexb
        mov si, s_g                     ; AH=08
        call puts
        mov ah, 8
        mov dl, [drv]
        int 0x13
        xor ax, ax
        mov es, ax
        jc .gf
        mov al, cl
        and al, 0x3F
        call hexb
        mov al, '/'
        call putc
        mov al, ch
        call hexb
        mov al, '/'
        call putc
        mov al, dh
        call hexb
        mov al, '/'
        call putc
        mov al, [0x475]                 ; BDA fixed-disk count
        add al, '0'
        call putc
        jmp short .c1
.gf:    call fail
.c1:    mov si, s_c                     ; CHS read C1 H0 S1
        call puts
        mov ax, 0x0201
        mov cx, 0x0101
        xor dh, dh
        mov dl, [drv]
        mov bx, BUF
        int 0x13
        jc .c1f
        mov di, t_chs
        call cmp8
        jmp short .c2
.c1f:   call fail
.c2:    mov si, s_l                     ; AH=42h LBA 1
        call puts
        mov word [dap], 0x0010
        mov word [dap + 2], 1
        mov word [dap + 4], BUF
        mov word [dap + 6], 0
        mov word [dap + 8], 1
        mov word [dap + 10], 0
        mov word [dap + 12], 0
        mov word [dap + 14], 0
        mov ah, 0x42
        mov dl, [drv]
        mov si, dap
        int 0x13
        jc .c2f
        mov di, t_lba
        call cmp8
        jmp short .c3
.c2f:   call fail
.c3:    mov si, s_w                     ; CHS write C0 H0 S4 then read back
        call puts
        mov si, t_wr
        mov di, BUF
        mov cx, 4
        rep movsw
        mov ax, 0x0301
        mov cx, 0x0004
        xor dh, dh
        mov dl, [drv]
        mov bx, BUF
        int 0x13
        jc .c3f
        mov di, BUF                     ; scribble over the buffer, then read it back
        mov cx, 4
        xor ax, ax
        rep stosw
        mov ax, 0x0201
        mov cx, 0x0004
        xor dh, dh
        mov dl, [drv]
        mov bx, BUF
        int 0x13
        jc .c3f
        mov di, t_wr
        call cmp8
        jmp short .c4
.c3f:   call fail
.c4:    mov si, s_t                     ; AH=15h
        call puts
        mov ah, 0x15
        mov dl, [drv]
        int 0x13
        mov al, ah
        call hexb
        mov si, s_pass
        cmp byte [bad], 0
        je .pr
        mov si, s_fail
.pr:    call puts
        cli
        hlt
        jmp $
fail:   inc byte [bad]
        mov si, s_f
        jmp puts
cmp8:   mov si, BUF
        mov cx, 8
        repe cmpsb
        mov si, s_ok
        je puts
        jmp short fail
puts:   lodsb
        or al, al
        jz .r
        call putc
        jmp puts
.r:     ret
putc:   mov ah, 0x0E
        mov bx, 7
        int 0x10
        ret
hexb:   push ax
        shr al, 4
        call hexn
        pop ax
hexn:   and al, 15
        add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     jmp putc
s_dl:   db 'M8 Zip DL=', 0
s_g:    db 13, 10, '08 ', 0
s_c:    db 13, 10, 'CHS ', 0
s_l:    db 13, 10, 'LBA ', 0
s_w:    db 13, 10, 'WR ', 0
s_t:    db 13, 10, '15 ', 0
s_ok:   db 'ok', 0
s_f:    db '!', 0
s_pass: db 13, 10, 'RESULT PASS', 0
s_fail: db 13, 10, 'RESULT FAIL', 0
t_chs:  db 'ZIPCHS10'
t_lba:  db 'ZIPLBA01'
t_wr:   db 'WRITE-OK'
times 510 - ($ - $$) db 0
dw 0xAA55
