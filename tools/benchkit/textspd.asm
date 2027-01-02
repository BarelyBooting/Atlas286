; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Tony Atkins
; TEXTSPD.COM: text output speed under DOS.   nasm -f bin textspd.asm -o TEXTSPD.COM   (NASM 3.02; tests/test_m20_textspd.py checks that the .COM is this source)
; Six tests of about 2 s each on the BIOS tick (40:6C), in 80x25 text (mode 3, or 7 on a monochrome adapter), page 0:
;   tty     INT 10h AH=0Eh, lines of 79 characters + CR LF from the bottom line, so every line scrolls     characters a second
;   scroll  INT 10h AH=06h AL=1, the whole screen                                                           scrolls a second
;   clear   INT 10h AH=06h AL=0, the whole screen                                                           clears a second
;   int29   INT 29h, the same lines                                                                         characters a second
;   doscon  DOS AH=40h, the same lines, to the device CON opened by name (so CTTY does not move it)          characters a second
;   direct  REP STOSW into video memory, no retrace wait (a CGA shows snow during this one)                  characters a second
; The results go to standard output, one "name=value" line each, after the video mode is back.  Nothing stays resident, no vector is changed, no file is written.
; Before the results: the adapter and where INT 10h points.  A program or driver that hooks INT 10h (ANSI.SYS does) changes what "int10" shows and what is measured.
; Exit code: 0 done, 1 CON could not be opened.
        bits 16
        cpu 286
        org 0x100

TICKS   equ 36                  ; about 2 s
TESTS   equ 6
COLS    equ 80

start:  cld
        mov ax, 0x40
        mov es, ax
        mov al, [es:0x49]
        mov [old_mode], al
        mov byte [mode], 3
        mov word [vseg], 0xB800
        cmp word [es:0x63], 0x3B4
        jne .col
        mov byte [mode], 7
        mov word [vseg], 0xB000
.col:   xor ax, ax              ; adapter: VGA answers AH=1Ah with AL=1Ah; an EGA or later changes BL in AH=12h BL=10h; else by the CRTC port
        mov es, ax
        mov ax, [es:0x10 * 4]
        mov [vec_off], ax
        mov ax, [es:0x10 * 4 + 2]
        mov [vec_seg], ax
        mov ax, 0x1A00
        xor bx, bx
        int 0x10
        mov word [adapter], a_vga
        cmp al, 0x1A
        jne .ega
        cmp bl, 7               ; display codes 07h/08h are VGA; anything else is sorted out below
        je .ad
        cmp bl, 8
        je .ad
.ega:   mov ah, 0x12
        mov bl, 0x10
        int 0x10
        mov word [adapter], a_ega
        cmp bl, 0x10
        jne .ad
        mov word [adapter], a_cga
        cmp byte [mode], 7
        jne .ad
        mov word [adapter], a_mda
.ad:    mov ax, 0x3D00 + 1      ; CON, write only
        mov dx, con
        int 0x21
        jnc .open
        mov dx, m_nocon
        mov ah, 9
        int 0x21
        mov ax, 0x4C01
        int 0x21
.open:  mov [hcon], ax
        xor ah, ah
        mov al, [mode]
        int 0x10

        mov di, line            ; 79 printable characters, CR, LF
        mov cx, COLS - 1
        mov al, '!'
.f:     mov [di], al
        inc di
        inc al
        loop .f
        mov word [di], 0x0A0D

        xor bp, bp              ; BP = test number * 2
.next:  call bottom
        call run
        add bp, 2
        cmp bp, TESTS * 2
        jb .next

        xor ah, ah              ; the mode as it was (bit 7 clear: the screen is cleared)
        mov al, [old_mode]
        int 0x10
        mov bx, [hcon]
        mov ah, 0x3E
        int 0x21
        call report
        mov ax, 0x4C00
        int 0x21

bottom: mov ah, 2               ; cursor to the start of the last row
        xor bh, bh
        mov dx, 0x1800
        int 0x10
        ret

tick:   push es                 ; -> AX = the low word of the BIOS tick count
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        pop es
        ret

run:    mov word [count], 0
        mov word [count + 2], 0
        call tick               ; start on a tick edge
        mov bx, ax
.edge:  call tick
        cmp ax, bx
        je .edge
        mov [t0], ax
.loop:  call [work + bp]        ; -> AX = what one batch counts
        add [count], ax
        adc word [count + 2], 0
        call tick
        sub ax, [t0]
        cmp ax, TICKS
        jb .loop
        mov [elapsed + bp], ax
        mov si, bp
        add si, si
        mov ax, [count]
        mov [result + si], ax
        mov ax, [count + 2]
        mov [result + si + 2], ax
        ret

w_tty:  push bp
        mov si, line
        mov di, COLS + 1
.l:     lodsb
        mov ah, 0x0E
        mov bx, 7
        int 0x10
        dec di
        jnz .l
        pop bp
        mov ax, COLS + 1
        ret

w_scroll:
        mov ax, 0x0601
        jmp short w_win
w_clear:
        mov ax, 0x0600
w_win:  push bp
        mov bh, 7
        xor cx, cx
        mov dx, 0x184F
        int 0x10
        pop bp
        mov ax, 1
        ret

w_int29:
        push bp
        mov si, line
        mov di, COLS + 1
.l:     lodsb
        int 0x29
        dec di
        jnz .l
        pop bp
        mov ax, COLS + 1
        ret

w_dos:  mov ah, 0x40
        mov bx, [hcon]
        mov cx, COLS + 1
        mov dx, line
        int 0x21
        mov ax, COLS + 1
        ret

w_direct:
        push es
        mov es, [vseg]
        xor di, di
        mov cx, COLS * 25
        mov ax, [pattern]
        add word [pattern], 0x0001
        rep stosw
        pop es
        mov ax, COLS * 25
        ret

; ---- the report ------------------------------------------------------------------------------------------------------------------------------------------------
report: mov dx, m_head
        call puts
        mov dx, [adapter]
        call puts
        mov dx, m_mode
        call puts
        xor dx, dx
        mov al, [old_mode]
        xor ah, ah
        call dec32
        mov dx, m_int10
        call puts
        mov ax, [vec_seg]
        call hex16
        mov dl, ':'
        call putc
        mov ax, [vec_off]
        call hex16
        mov dx, m_f000
        call puts
        mov dx, m_no
        cmp word [vec_seg], 0xF000
        jne .nf
        mov dx, m_yes
.nf:    call puts
        call crlf

        xor bp, bp
.r:     mov dx, [names + bp]
        call puts
        ; value in tenths = count * 182.07 / ticks = count * 18207 / (ticks * 100); 18.207 ticks a second
        mov si, bp
        add si, si
        mov ax, [result + si]
        mov bx, 18207
        mul bx
        mov [prod], ax
        mov [prod + 2], dx
        mov ax, [result + si + 2]
        mul bx
        add [prod + 2], ax
        adc dx, 0
        mov [prod + 4], dx
        mov ax, [elapsed + bp]
        mov bx, 100
        mul bx
        mov bx, ax              ; BX = ticks * 100 (under 65536 up to 655 ticks)
        xor dx, dx              ; 48-bit / 16-bit, a word at a time
        mov ax, [prod + 4]
        div bx
        mov ax, [prod + 2]
        div bx
        mov cx, ax              ; CX = high word of the quotient
        mov ax, [prod]
        div bx
        mov dx, cx              ; DX:AX = tenths
        mov bx, 10
        push ax
        mov ax, dx
        xor dx, dx
        div bx
        mov cx, ax
        pop ax
        div bx                  ; CX:AX = whole, DX = tenth
        push dx
        mov dx, cx
        call dec32
        mov dl, '.'
        call putc
        pop dx
        add dl, '0'
        call putc
        call crlf
        add bp, 2
        cmp bp, TESTS * 2
        jb .r
        ret

puts:   mov si, dx              ; DS:DX = an ASCIIZ string, to standard output
.l:     lodsb
        test al, al
        jz .e
        mov dl, al
        call putc
        jmp .l
.e:     ret

putc:   mov ah, 2               ; DL
        int 0x21
        ret

crlf:   mov dl, 13
        call putc
        mov dl, 10
        jmp putc

dec32:  xor cx, cx              ; DX:AX in decimal
        mov bx, 10
.d:     push ax
        mov ax, dx
        xor dx, dx
        div bx
        mov si, ax
        pop ax
        div bx
        push dx
        inc cx
        mov dx, si
        mov si, ax
        or si, dx
        jnz .d
.p:     pop dx
        add dl, '0'
        call putc
        loop .p
        ret

hex16:  mov bx, ax
        mov cx, 4
.h:     rol bx, 4
        mov dl, bl
        and dl, 15
        add dl, '0'
        cmp dl, '9'
        jbe .o
        add dl, 7
.o:     call putc
        loop .h
        ret

work:   dw w_tty, w_scroll, w_clear, w_int29, w_dos, w_direct
names:  dw n_tty, n_scroll, n_clear, n_int29, n_dos, n_direct
n_tty:    db 'tty_scroll_chars_per_s=', 0
n_scroll: db 'scrolls_per_s=', 0
n_clear:  db 'clears_per_s=', 0
n_int29:  db 'int29_chars_per_s=', 0
n_dos:    db 'dos_con_chars_per_s=', 0
n_direct: db 'direct_chars_per_s=', 0
m_head:   db 'TEXTSPD 1.0 adapter=', 0
m_mode:   db ' mode=', 0
m_int10:  db ' int10=', 0
m_f000:   db ' int10_in_F000=', 0
m_yes:    db 'yes', 0
m_no:     db 'no', 0
a_vga:    db 'VGA', 0
a_ega:    db 'EGA', 0
a_cga:    db 'CGA', 0
a_mda:    db 'MDA/Hercules', 0
m_nocon:  db 'TEXTSPD: cannot open CON', 13, 10, '$'
con:      db 'CON', 0
pattern:  dw 0x0741

        section .bss
old_mode: resb 1
mode:     resb 1
vseg:     resw 1
vec_off:  resw 1
vec_seg:  resw 1
adapter:  resw 1
hcon:     resw 1
t0:       resw 1
count:    resd 1
prod:     resw 3
elapsed:  resw TESTS
result:   resd TESTS
line:     resb COLS + 1
