; SPDX-License-Identifier: MIT
; M8 CD test boot code (our own, 86Box evidence tool). Used as the El Torito boot image in BOTH modes:
;   no emulation (loaded at 07C0:0, DL = E0h)  and  1.44 MB floppy emulation (boot sector at 0:7C00, DL = 00h).
; Prints DL and the INT 13h AH=4Bh/01h specification packet (media, drive, LBA); then reads ITS OWN sector back through
; INT 13h (floppy emulation: AH=02 CHS 0/0/1 and a tagged sector, then DL=01h = the real A:; no emulation: AH=42h of the
; image's first CD sector, and AH=48h bytes per sector) and compares it with the running copy. Prints RESULT PASS / FAIL.
bits 16
cpu 286
org 0x7C00
start:  cli
        xor ax, ax
        mov ds, ax
        mov es, ax
        mov ss, ax
        mov sp, 0x7C00
        sti
        mov [drv], dl
        cmp dl, 0xE0
        jne .flo
        jmp stage2                      ; no emulation: the whole 2048-byte image is already loaded
.flo:
        mov ax, 0x0203                  ; floppy emulation: stage 2 = virtual sectors 2-4 (also tests a multi-sector read)
        mov cx, 2
        xor dh, dh
        mov bx, 0x7E00
        int 0x13
        jc .e1
        jmp stage2
.e1:
        mov ax, 0x0E45
        int 0x10
        jmp $
times 510 - ($ - $$) db 0
dw 0xAA55
stage2: mov si, s_hd
        call puts
        mov al, [drv]
        call hexb
        mov byte [bad], 0
        mov si, s_pk
        call puts
        mov di, pkt
        mov cx, 24
        xor al, al
        rep stosb
        mov ax, 0x4B01
        mov dl, [drv]
        mov si, pkt
        int 0x13
        jc .pkf
        mov al, [pkt + 1]               ; media type
        call hexb
        mov al, ' '
        call putc
        mov al, [pkt + 2]               ; drive
        call hexb
        mov al, ' '
        call putc
        mov al, [pkt + 5]
        call hexb
        mov al, [pkt + 4]
        call hexb
        jmp short .pkd
.pkf:   mov si, s_f
        call puts
        inc byte [bad]
.pkd:   mov si, s_nl
        call puts
        cmp byte [drv], 0xE0
        jne .fl
        jmp .cd
        ; --- floppy emulation: AH=08, then read 0/0/1 and compare with the running boot sector
.fl:    mov si, s_g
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
        jmp short .rd1
.gf:    mov si, s_f
        call puts
        inc byte [bad]
.rd1:   mov si, s_nl
        call puts
        mov si, s_r
        call puts
        mov ax, 0x0201
        mov cx, 1
        xor dh, dh
        mov dl, [drv]
        mov bx, 0x9000
        int 0x13
        jc .rf
        mov si, 0x7C00
        mov di, 0x9000
        mov cx, 256
        repe cmpsw
        jne .rm
        mov si, s_ok
        call puts
        jmp short .rd2
.rm:    mov si, s_mm
        call puts
        inc byte [bad]
        jmp short .rd2
.rf:    mov al, ah
        call hexb
        mov si, s_f
        call puts
        inc byte [bad]
.rd2:   mov si, s_nl
        call puts
        mov si, s_t
        call puts
        mov ax, 0x0201                  ; tagged sector C0 H1 S18 (virtual sector 35)
        mov cx, 18
        mov dh, 1
        mov dl, [drv]
        mov bx, 0x9000
        int 0x13
        jc .tf
        mov si, 0x9000
        mov di, tag
        mov cx, 8
        repe cmpsb
        jne .tm
        mov si, s_ok
        call puts
        jmp short .a1
.tm:    mov si, s_mm
        call puts
        inc byte [bad]
        jmp short .a1
.tf:    mov al, ah
        call hexb
        mov si, s_f
        call puts
        inc byte [bad]
.a1:    mov si, s_nl
        call puts
        mov si, s_a
        call puts
        mov ax, 0x0201                  ; DL=01h: the real A: (informational: AH only)
        mov cx, 1
        xor dh, dh
        mov dl, 1
        mov bx, 0x9000
        int 0x13
        mov al, ah
        call hexb
        mov si, s_nl
        call puts
        jmp .end
        ; --- no emulation: AH=42h the image's first sector (2048 bytes), compare 512 bytes with the running copy
.cd:    mov si, s_r
        call puts
        mov word [dap], 0x0010
        mov word [dap + 2], 1
        mov word [dap + 4], 0x9000
        mov word [dap + 6], 0
        mov ax, [pkt + 4]
        mov [dap + 8], ax
        mov ax, [pkt + 6]
        mov [dap + 10], ax
        mov ah, 0x42
        mov dl, [drv]
        mov si, dap
        int 0x13
        jc .rf2
        mov si, 0x7C00
        mov di, 0x9000
        mov cx, 256
        repe cmpsw
        jne .rm2
        mov si, s_ok
        call puts
        jmp short .c2
.rm2:   mov si, s_mm
        call puts
        inc byte [bad]
        jmp short .c2
.rf2:   mov al, ah
        call hexb
        mov si, s_f
        call puts
        inc byte [bad]
.c2:    mov si, s_nl
        call puts
        mov si, s_x
        call puts
        mov word [dap2], 0x1A
        mov ah, 0x48
        mov dl, [drv]
        mov si, dap2
        int 0x13
        jc .xf
        mov ax, [dap2 + 24]
        push ax
        mov al, ah
        call hexb
        pop ax
        call hexb
        jmp short .xd
.xf:    mov si, s_f
        call puts
        inc byte [bad]
.xd:    mov si, s_nl
        call puts
.end:   mov si, s_pass
        cmp byte [bad], 0
        je .pr
        mov si, s_fail
.pr:    call puts
        cli
        hlt
        jmp $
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
bad     equ 0x8900
drv     equ 0x8901
s_hd:   db 'M8 boot code, DL=', 0
s_pk:   db ' 4B01 media/drive/lba: ', 0
s_g:    db 'AH=08 spt/cyl/head: ', 0
s_r:    db 'read own sector: ', 0
s_t:    db 'tagged sector C0H1S18: ', 0
s_a:    db 'DL=01h (real A:) AH=', 0
s_x:    db 'AH=48h bytes/sector: ', 0
s_ok:   db 'ok', 0
s_mm:   db 'MISMATCH', 0
s_f:    db ' FAILED', 0
s_nl:   db 13, 10, 0
s_pass: db 'RESULT PASS', 0
s_fail: db 'RESULT FAIL', 0
tag:    db 'M8 SEC35'
pkt     equ 0x8800                      ; scratch buffers outside the image (the floppy boot sector is 512 bytes)
dap     equ 0x8820
dap2    equ 0x8840
times 2048 - ($ - $$) db 0
