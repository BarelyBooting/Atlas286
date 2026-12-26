; SPDX-License-Identifier: MIT
; BK.COM - Atlas 286 bench kit helper for the M12 RUNALL card run. Own code (D2). Build: nasm -f bin bk.asm -o BK.COM   (cpu 286)
; One tiny program so the batch files never depend on ECHO > COM1 (which can block with no receiver) or on FIND/CHOICE.
;   BK M boot att id event verdict text...   write one framed line to STDOUT (so ">> SUMMARY.TXT" works) and to COM1 (direct port I/O, bounded, never blocks)
;   BK G file text...                        ERRORLEVEL 0 = text found in file (case-sensitive), 1 = not found, 2 = file missing/unreadable
;   BK W n                                   wait n seconds (timer ticks); ERRORLEVEL 1 = a key was pressed (consumed), 0 = timed out
;   BK C boot tag file                       hash line: CRC-32 + size + name of one file, framed, to STDOUT and COM1 (MANIFEST / KIT.CRC / <step>.CRC)
;   BK R boot [crc8hex]                      ROM provenance frame (CRC-32 of F000:0000-FFFF read directly, model byte, date, Atlas stamp text);
;                                            ERRORLEVEL 0 = equals the expected CRC, 1 = differs, 2 = none given
;   BK S                                     flush DOS disk buffers (INT 21h AH=0Dh)
; Frame:  @@M12|boot|att|id|event|verdict|text*XX   XX = 8-bit sum (hex) of every byte after "@@" up to the "*".  COM1 is programmed 9600 8N1 (divisor 12).
; CRC-32 = CRC-32/ISO-HDLC (zlib), bitwise, init FFFFFFFF, reflected 0EDB88320, xorout FFFFFFFF.  It detects accidental change, it is not a cryptographic hash.
; ERRORLEVEL 9 = usage error.  COM1 absent (BDA 40:00 = 0 or LSR reads FFh) or not draining (no THRE within 3 ticks) = silently dropped, exit code unaffected.
        cpu 286
        bits 16
        org 0x100
FBMAX   equ 200
start:  cld
        mov si, 0x81
        call skipsp
        lodsb
        and al, 0xDF
        cmp al, 'M'
        je cmd_m
        cmp al, 'G'
        je cmd_g
        cmp al, 'W'
        je cmd_w
        cmp al, 'C'
        je cmd_c
        cmp al, 'R'
        je cmd_r
        cmp al, 'S'
        je cmd_s
usage:  mov dx, s_usage
        mov ah, 9
        int 0x21
        mov al, 9
quit:   mov ah, 0x4C
        int 0x21

skipsp: cmp byte [si], ' '
        jne .r
        inc si
        jmp skipsp
.r:     ret

; ---- frame buffer helpers (DI = write pointer into fb)
fbinit: mov di, fb
        mov ax, '@@'
        stosw
        mov al, 'M'
        stosb
        mov ax, '12'
        stosw
        mov al, '|'
        stosb
        ret
; gettok: copy token at SI (to space/CR) to fb, advance SI past it and following spaces
gettok: lodsb
        cmp al, 13
        je .e
        cmp al, ' '
        je .e
        stosb
        jmp gettok
.e:     dec si
        jmp skipsp
bar:    mov al, '|'
        stosb
        ret
getrest:
.l:     lodsb
        cmp al, 13
        je .e
        cmp di, fb + FBMAX
        jae .e
        stosb
        jmp .l
.e:     ret
hexb:   push ax              ; AL -> 2 hex digits
        shr al, 4
        call hexn
        pop ax
        and al, 15
hexn:   add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     stosb
        ret
hex32:  push ax              ; DX:AX -> 8 digits
        mov al, dh
        call hexb
        mov al, dl
        call hexb
        pop ax
        push ax
        mov al, ah
        call hexb
        pop ax
        call hexb
        ret
addz:   lodsb
        or al, al
        jz .r
        stosb
        jmp addz
.r:     ret
; emit: seal the frame in fb (DI = end), write to stdout; always also to COM1 (bounded)
emit:   mov si, fb + 2
        xor bl, bl
.s:     cmp si, di
        jae .d
        lodsb
        add bl, al
        jmp .s
.d:     mov al, '*'
        stosb
        mov al, bl
        call hexb
        mov ax, 0x0A0D
        stosw
        mov cx, di
        sub cx, fb
        mov [flen], cx
        mov dx, fb
        mov bx, 1
        mov ah, 0x40
        int 0x21
        call com_send
        ret

; ---- COM1, direct and bounded
com_send:
        push es
        mov ax, 0x40
        mov es, ax
        mov dx, [es:0]
        pop es
        or dx, dx
        jz .out
        mov [cbase], dx
        add dx, 5
        in al, dx
        cmp al, 0xFF
        je .out
        mov dx, [cbase]
        add dx, 3
        mov al, 0x80
        out dx, al
        mov dx, [cbase]
        mov al, 12
        out dx, al
        inc dx
        xor al, al
        out dx, al
        mov dx, [cbase]
        add dx, 3
        mov al, 3
        out dx, al
        mov dx, [cbase]
        add dx, 2
        mov al, 7
        out dx, al
        mov dx, [cbase]
        add dx, 4
        mov al, 3
        out dx, al
        mov dx, [cbase]
        add dx, 1
        xor al, al
        out dx, al
        mov si, fb
        mov cx, [flen]
.b:     lodsb
        mov bl, al
        call tick
        mov bp, ax
.w:     mov dx, [cbase]
        add dx, 5
        in al, dx
        test al, 0x20
        jnz .t
        call tick
        sub ax, bp
        cmp ax, 3
        jb .w
        jmp .out                 ; not draining: drop the rest, never block
.t:     mov dx, [cbase]
        mov al, bl
        out dx, al
        loop .b
        call tick                ; let the last byte leave the shifter (TEMT) before a reboot can cut it
        mov bp, ax
.e:     mov dx, [cbase]
        add dx, 5
        in al, dx
        test al, 0x40
        jnz .out
        call tick
        sub ax, bp
        cmp ax, 3
        jb .e
.out:   ret
tick:   push es
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        pop es
        ret

; ---- M
cmd_m:  call skipsp
        cmp byte [si], 13
        je usage
        call fbinit
        mov cx, 5
.t:     call gettok
        call bar
        loop .t
        call getrest
        call emit
        xor al, al
        jmp quit

; ---- S
cmd_s:  mov ah, 0x0D
        int 0x21
        xor al, al
        jmp quit

; ---- file name token at SI -> fname (ASCIIZ), SI after it
getname:
        call skipsp
        mov di, fname
.l:     lodsb
        cmp al, 13
        je .e
        cmp al, ' '
        je .e
        stosb
        jmp .l
.e:     dec si
        xor al, al
        stosb
        jmp skipsp

; ---- G
cmd_g:  call getname
        mov di, pat
.p:     lodsb
        cmp al, 13
        je .pe
        stosb
        jmp .p
.pe:    mov ax, di
        sub ax, pat
        jz usage
        mov [plen], ax
        mov dx, fname
        mov ax, 0x3D00
        int 0x21
        jc .nofile
        mov [fh], ax
        mov word [carry], 0
.rd:    mov bx, [fh]
        mov dx, iobuf
        add dx, [carry]
        mov cx, 8192
        mov ah, 0x3F
        int 0x21
        jc .nofile
        mov [got], ax
        add ax, [carry]
        mov [n], ax
        mov cx, ax
        sub cx, [plen]
        jb .more
        inc cx                         ; number of start positions
        mov bx, iobuf
.pos:   mov si, bx
        mov di, pat
        push cx
        mov cx, [plen]
        repe cmpsb
        pop cx
        je .found
        inc bx
        loop .pos
.more:  cmp word [got], 0
        je .nf
        mov cx, [plen]
        dec cx
        cmp cx, [n]
        jbe .cp
        mov cx, [n]
.cp:    mov [carry], cx
        mov si, iobuf
        add si, [n]
        sub si, cx
        mov di, iobuf
        rep movsb
        jmp .rd
.found: call closefh
        xor al, al
        jmp quit
.nf:    call closefh
        mov al, 1
        jmp quit
.nofile:
        mov al, 2
        jmp quit
closefh:
        mov bx, [fh]
        mov ah, 0x3E
        int 0x21
        ret

; ---- W
cmd_w:  call skipsp
        xor ax, ax
.n:     mov bl, [si]
        xor bh, bh
        sub bl, '0'
        cmp bl, 9
        ja .nd
        mov cx, 10
        mul cx
        add ax, bx
        inc si
        jmp .n
.nd:    mov cx, 18
        mul cx
        mov [ticks], ax
        call tick
        mov [last], ax
.lp:    mov ah, 1
        int 0x16
        jz .nk
        xor ah, ah
        int 0x16
        mov al, 1
        jmp quit
.nk:    call tick
        cmp ax, [last]
        je .lp
        mov [last], ax
        dec word [ticks]
        jnz .lp
        xor al, al
        jmp quit

; ---- C boot tag file
cmd_c:  call skipsp
        mov di, bootb                  ; boot token
.b:     lodsb
        cmp al, ' '
        je .bd
        cmp al, 13
        je usage
        stosb
        jmp .b
.bd:    xor al, al
        stosb
        call skipsp
        mov di, tagb
.g:     lodsb
        cmp al, ' '
        je .gd
        cmp al, 13
        je usage
        stosb
        jmp .g
.gd:    xor al, al
        stosb
        call getname
        mov dx, fname
        mov ax, 0x3D00
        int 0x21
        jc .nofile
        mov [fh], ax
        mov ax, 0xFFFF
        mov dx, ax
        mov word [sz], 0
        mov word [sz+2], 0
.rd:    push ax
        push dx
        mov bx, [fh]
        mov dx, iobuf
        mov cx, 8192
        mov ah, 0x3F
        int 0x21
        mov cx, ax
        pop dx
        pop ax
        jc .nofile
        jcxz .done
        add [sz], cx
        adc word [sz+2], 0
        mov si, iobuf
.by:    push cx
        xor bh, bh
        mov bl, [si]
        inc si
        xor al, bl
        mov cx, 8
.bit:   shr dx, 1
        rcr ax, 1
        jnc .nx
        xor dx, 0xEDB8
        xor ax, 0x8320
.nx:    loop .bit
        pop cx
        loop .by
        jmp .rd
.done:  not ax
        not dx
        push dx
        push ax
        call closefh
        call fbinit
        mov si, bootb
        call addz
        mov si, k_c1
        call addz
        mov si, tagb
        call addz
        mov si, k_c2
        call addz
        pop ax
        pop dx
        call hex32
        mov si, k_size
        call addz
        mov dx, [sz+2]
        mov ax, [sz]
        call hex32
        mov al, ' '
        stosb
        mov si, fname
        call addz
        call emit
        xor al, al
        jmp quit
.nofile:
        mov al, 2
        jmp quit

; ---- R
cmd_r:  call skipsp
        cmp byte [si], 13
        je usage
        call fbinit
        call gettok                    ; boot
        mov [expp], si                 ; the optional expected CRC starts here
        mov si, k_rom
        call addz
        push ds
        mov ax, 0xF000
        mov ds, ax
        xor si, si
        mov ax, 0xFFFF
        mov dx, ax
.by:    xor bh, bh
        mov bl, [si]
        xor al, bl
        mov cx, 8
.bit:   shr dx, 1
        rcr ax, 1
        jnc .nx
        xor dx, 0xEDB8
        xor ax, 0x8320
.nx:    loop .bit
        inc si
        jnz .by
        pop ds
        not ax
        not dx
        mov [crc], ax
        mov [crc+2], dx
        call hex32
        mov si, k_model
        call addz
        push es
        mov ax, 0xF000
        mov es, ax
        mov al, [es:0xFFFE]
        pop es
        call hexb
        mov si, k_date
        call addz
        push ds
        mov ax, 0xF000
        mov ds, ax
        mov si, 0xFFF5
        mov cx, 8
        rep movsb
        pop ds
        mov si, k_stamp
        call addz
        push ds
        mov ax, 0xF000
        mov ds, ax                      ; DS:SI = ROM, ES:DI = pattern (ES = CS = our segment)
        xor bx, bx
.sp:    mov si, bx
        push di
        mov di, s_atlas
        mov cx, 10
        repe cmpsb
        pop di
        jne .sn
        cmp byte [si], 'B'              ; "Atlas 286 BIOS v0.91 ..."
        je .fs
        cmp byte [si], '('              ; "Atlas 286 (universal) ...", the form before 0.91
        je .fs
.sn:    inc bx
        cmp bx, 0xFFE0
        jb .sp
        pop ds
        mov si, k_none
        call addz
        jmp short .en
.fs:    mov si, bx
        mov cx, 60
.cp:    lodsb
        cmp al, 0x20
        jb .ce
        cmp al, 0x7E
        ja .ce
        stosb
        loop .cp
.ce:    pop ds
.en:    call emit
        mov si, [expp]
        call skipsp
        cmp byte [si], 13
        jne .ex
        mov al, 2
        jmp quit
.ex:    xor dx, dx
        xor ax, ax
.hx:    mov cl, [si]
        xor ch, ch
        cmp cl, '9'
        jbe .dg
        and cl, 0xDF
        sub cl, 7
.dg:    sub cl, '0'
        cmp cl, 15
        ja .hd
        mov bx, 4
.sh:    shl ax, 1
        rcl dx, 1
        dec bx
        jnz .sh
        or al, cl
        inc si
        jmp .hx
.hd:    cmp ax, [crc]
        jne .df
        cmp dx, [crc+2]
        jne .df
        xor al, al
        jmp quit
.df:    mov al, 1
        jmp quit

s_usage db 'BK M boot att id event verdict text | G file text | W sec | C boot tag file | R boot [crc] | S', 13, 10, '$'
k_c1    db '|0|', 0
k_c2    db '|FILE|-|crc=', 0
k_size  db ' size=', 0
k_rom   db '|0|BOOT|ROM|-|crc=', 0
k_model db ' model=', 0
k_date  db ' date=', 0
k_stamp db ' stamp=', 0
k_none  db '(not found)', 0
s_atlas db 'Atlas 286 '
flen    dw 0
expp    dw 0
cbase   dw 0
fh      dw 0
plen    dw 0
carry   dw 0
got     dw 0
n       dw 0
ticks   dw 0
last    dw 0
crc     dw 0, 0
sz      dw 0, 0
bootb   times 12 db 0
tagb    times 12 db 0
fname   times 80 db 0
pat     times 80 db 0
fb      times FBMAX + 16 db 0
iobuf   times 8192 + 64 db 0
