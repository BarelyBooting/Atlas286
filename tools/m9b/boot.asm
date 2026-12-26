; SPDX-License-Identifier: MIT
; M9b 86Box test program (own code, NASM, raw 1.44 MB floppy built by tools/m9b/mkimg.py). Real mode, no DOS, DS = ES = 0.
; Checks the M9b BIOS from a client's point of view and prints one line per check and "RESULT PASS n FAIL m CNR k" (CNR = could not run:
; a precondition of the check did not hold on this emulated machine, never counted as a pass).
;  A  CMOS 0Fh consumed, POST gate result, gate closed at boot, 2403, INT 15h 2401/2400 x1000 with an independent wraparound test,
;     the same with our own 8042 commands (second differently shaped measurement), NEAT 6Fh bit 1 (NEAT only)
;  E  equipment word fields, INT 11h = BDA, COM / LPT counts, 287 flag
;  F  80287: own FNINIT probe agrees with 40:A7; a deliberate divide-by-zero with the exception unmasked must reach INT 02h via IRQ13/INT 75h
;  P  INT 17h status of whatever LPT 86Box gives us
bits 16
cpu 286
org 0x7C00
NSEC equ 8
boot:   jmp short s1
        nop
s1:     cli
        xor ax, ax
        mov ds, ax
        mov es, ax
        mov ss, ax
        mov sp, 0x7C00
        sti
        mov ax, 0x0200 + NSEC
        mov cx, 2
        xor dh, dh
        mov bx, 0x7E00
        int 0x13
        jc .f
        jmp 0:start
.f:     mov ax, 0x0E45
        int 0x10
        jmp $
        times 510 - ($ - $$) db 0
        dw 0xAA55

start:  mov ax, 0x0003
        int 0x10
        mov ax, 0x1112          ; 8x8 font: 50 lines so the whole report fits one screenshot
        xor bl, bl
        int 0x10
        mov si, s_title
        call puts
        call ta
        call te
        call tf
        call tp
        mov si, s_res
        call puts
        mov ax, [pass]
        call pdec
        mov si, s_res2
        call puts
        mov ax, [fail]
        call pdec
        mov si, s_res3
        call puts
        mov ax, [cnr]
        call pdec
        call crlf
        jmp $

puts:   lodsb
        test al, al
        jz .r
        call putc
        jmp puts
.r:     ret
putc:   push ax
        push bx
        mov ah, 0x0E
        mov bx, 7
        int 0x10
        pop bx
        pop ax
        ret
crlf:   push ax
        mov al, 13
        call putc
        mov al, 10
        call putc
        pop ax
        ret
pdec:   pusha
        xor cx, cx
        mov bx, 10
.d:     xor dx, dx
        div bx
        push dx
        inc cx
        test ax, ax
        jnz .d
.p:     pop ax
        add al, '0'
        call putc
        loop .p
        popa
        ret
phex:   push ax                 ; AL as two hex digits
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp putc
phexw:  push ax
        mov al, ah
        call phex
        pop ax
        jmp phex
; result: SI = name, AL = 1 pass, 0 fail, 2 could-not-run
result: pusha
        cmp al, 2
        je .c
        test al, al
        jz .f
        inc word [pass]
        mov al, 'o'
        call putc
        mov al, 'k'
        call putc
        jmp .n
.c:     inc word [cnr]
        mov si, s_cnr
        call puts
        jmp .n
.f:     inc word [fail]
        mov si, s_fail
        call puts
.n:     mov al, ' '
        call putc
        popa
        pusha
        call puts
        call crlf
        popa
        ret
; diag line: SI = text, AX = value (hex word)
diag:   pusha
        push ax
        call puts
        pop ax
        call phexw
        call crlf
        popa
        ret

wibf:   push cx
        xor cx, cx
.l:     in al, 0x64
        test al, 2
        loopnz .l
        pop cx
        ret
; AL = 1 if A20 is closed. Own code, own addresses (0:0600 against FFFF:0610), two patterns.
closed: push es
        push bx
        cli
        mov ax, 0xFFFF
        mov es, ax
        mov bx, [0x600]
        mov word [0x600], 0x1234
        cmp word [es:0x610], 0x1234
        jne .open
        mov word [0x600], 0xEDCB
        cmp word [es:0x610], 0xEDCB
        jne .open
        mov [0x600], bx
        mov al, 1
        jmp short .o
.open:  mov [0x600], bx
        xor al, al
.o:     sti
        pop bx
        pop es
        ret
; own 8042 gate command: AL = 2 open, 0 closed
kset:   mov bl, al
        call wibf
        mov al, 0xD1
        out 0x64, al
        call wibf
        mov al, 0xDD
        or al, bl
        out 0x60, al
        call wibf
        ret

; ------------------------------------------------------------------ A
ta:     mov al, 0x0F
        out 0x70, al
        in al, 0x71
        mov [c0f], al
        mov si, s_c0f
        xor ah, ah
        call diag
        mov si, n_c0f
        mov al, 1
        cmp byte [c0f], 0
        je .a
        xor al, al
.a:     call result
        mov al, [0x4A6]
        xor ah, ah
        mov si, s_a6
        call diag
        call closed
        mov [c0], al
        xor ah, ah
        mov si, s_closed0
        call diag
        mov al, [c0]
        mov [c1b], al
        mov ax, 0x2403
        int 0x15
        mov si, n_2403
        mov al, 0
        cmp ax, 0
        jne .b
        cmp bx, 1
        jne .b
        mov al, 1
.b:     call result
        ; 1000 x (open, verify open, 2402, close, verify closed, 2402) through the BIOS
        mov word [errO], 0
        mov word [errC], 0
        mov cx, 1000
.l:     push cx
        mov ax, 0x2401
        int 0x15
        call closed
        test al, al
        jz .o1
        inc word [errO]
.o1:    mov ax, 0x2402
        int 0x15
        cmp al, 1
        je .o2
        inc word [errO]
.o2:    mov ax, 0x2400
        int 0x15
        call closed
        test al, al
        jnz .c1
        inc word [errC]
.c1:    mov ax, 0x2402
        int 0x15
        test al, al
        jz .c2
        inc word [errC]
.c2:    pop cx
        loop .l
        mov si, s_errO
        mov ax, [errO]
        call diag
        mov si, s_errC
        mov ax, [errC]
        call diag
        mov si, n_open
        mov al, 1
        cmp word [errO], 0
        je .r1
        xor al, al
.r1:    call result
        mov ax, [errC]
        mov [berrC], ax
        mov ax, 0x2400
        int 0x15
        ; second measurement: our own 8042 sequence, 1000 times, count how often the gate follows
        mov word [errO], 0
        mov word [errC], 0
        mov cx, 1000
.m:     push cx
        mov al, 2
        call kset
        call closed
        test al, al
        jz .m1
        inc word [errO]
.m1:    xor al, al
        call kset
        call closed
        test al, al
        jnz .m2
        inc word [errC]
.m2:    pop cx
        loop .m
        mov si, s_kerrO
        mov ax, [errO]
        call diag
        mov si, s_kerrC
        mov ax, [errC]
        call diag
        mov byte [pre], 1       ; precondition for the 'closed' checks: our own 8042 sequence can close the gate on this machine at least half the time
        cmp word [errC], 500
        jb .pre
        mov byte [pre], 0
.pre:   mov si, n_closed0
        mov al, [c1b]
        cmp byte [pre], 0
        jne .j1
        mov al, 2
.j1:    call result
        mov si, n_close
        mov al, 1
        cmp word [berrC], 0
        je .j2
        mov al, 0
        cmp byte [pre], 0
        jne .j2
        mov al, 2
.j2:    call result
        ; experiments for the record (diag only): which command shapes close the gate on this machine?
        mov al, 2
        call kset
        call wibf
        mov al, 0xDD            ; AMI controller command DDh: disable A20 (a vendor command, not part of the generic AT contract)
        out 0x64, al
        call wibf
        call closed
        mov ah, al
        mov al, 0xDD
        mov si, s_x1
        call diag
        mov al, 2
        call kset
        call wibf
        mov al, 0xD1
        out 0x64, al
        call wibf
        mov al, 0xFD            ; output port value with bit 1 clear and every other bit set
        out 0x60, al
        call wibf
        call closed
        mov ah, al
        mov al, 0xFD
        mov si, s_x2
        call diag
        mov al, 2
        call kset
        call wibf
        mov al, 0xD1
        out 0x64, al
        call wibf
        mov al, 0x01            ; bit 1 clear, only the reset line (bit 0) high
        out 0x60, al
        call wibf
        call closed
        mov ah, al
        mov al, 0x01
        mov si, s_x3
        call diag
%ifdef NEAT
        ; NEAT 6Fh bit 1: does the chipset hold the gate low whatever the 8042 says?
        mov al, 2
        call kset
        call closed
        mov [c0], al
        mov al, 0x6F
        out 0x22, al
        in al, 0x23
        mov [r6f], al
        mov si, s_6f
        xor ah, ah
        mov ah, [c0]
        mov al, [r6f]
        call diag
        mov al, 0x6F
        out 0x22, al
        mov al, 0x06
        out 0x23, al
        call closed
        mov ah, al
        mov al, 0x6F
        out 0x22, al
        in al, 0x23
        mov si, s_6f2
        call diag
        mov byte [swi], 0        ; sweep 6Fh with the 8042 asking for CLOSED: does any value close the gate?
.sw:    xor al, al
        call kset
        xor bh, bh
        mov bl, [swi]
        mov al, 0x6F
        out 0x22, al
        mov al, [sweep + bx]
        out 0x23, al
        call closed
        mov [c0], al
        mov al, 0x6F
        out 0x22, al
        in al, 0x23
        mov [r6f], al
        xor bh, bh
        mov bl, [swi]
        mov ah, [sweep + bx]    ; AH = written, AL = read-back
        mov al, [r6f]
        mov si, s_6f3
        call diag
        mov ah, [c0]
        mov al, 0
        mov si, s_6f4
        call diag
        inc byte [swi]
        cmp byte [swi], 5
        jb .sw
        mov al, 0x6F
        out 0x22, al
        mov al, 0x04
        out 0x23, al
%endif
        xor al, al
        call kset
        ret

; ------------------------------------------------------------------ E
te:     int 0x11
        mov [eq], ax
        mov si, s_eq
        call diag
        mov ax, [0x410]
        mov si, s_eqb
        call diag
        mov si, n_eq11
        mov al, 1
        mov bx, [eq]
        cmp bx, [0x410]
        je .a
        xor al, al
.a:     call result
        mov ax, [0x400]
        mov si, s_com1
        call diag
        mov ax, [0x402]
        mov si, s_com2
        call diag
        mov ax, [0x408]
        mov si, s_lpt1
        call diag
        mov ax, [0x40A]
        mov si, s_lpt2
        call diag
        mov ax, [0x478]
        mov si, s_tmo
        call diag
        ; COM count in the word = number of non-zero BDA entries
        xor bx, bx
        mov cx, 4
        mov si, 0x400
.c:     cmp word [si], 1
        cmc
        adc bx, 0
        add si, 2
        loop .c
        mov ax, [eq]
        shr ax, 9
        and ax, 7
        mov si, n_ecom
        mov dl, 1
        cmp ax, bx
        je .d
        xor dl, dl
.d:     mov al, dl
        call result
        xor bx, bx
        mov cx, 3
        mov si, 0x408
.p:     cmp word [si], 1
        cmc
        adc bx, 0
        add si, 2
        loop .p
        mov ax, [eq]
        mov cl, 14
        shr ax, cl
        mov si, n_elpt
        mov dl, 1
        cmp ax, bx
        je .q
        xor dl, dl
.q:     mov al, dl
        call result
        mov al, [0x4A7]
        xor ah, ah
        mov si, s_a7
        call diag
        ret

; ------------------------------------------------------------------ F
tf:     mov byte [fp], 0
        mov word [fsw], 0x55AA
        fninit
        mov cx, 0x100
.d:     loop .d
        fnstsw [fsw]
        cmp byte [fsw], 0
        jne .no
        fnstcw [fcw]
        mov ax, [fcw]
        and ax, 0x103F
        cmp ax, 0x003F
        jne .no
        mov byte [fp], 1
.no:    mov al, [fp]
        xor ah, ah
        mov si, s_fp
        call diag
        mov si, n_fpagree
        mov al, 1
        mov ah, [0x4A7]
        cmp ah, [fp]
        je .a
        xor al, al
.a:     call result
        mov ax, [eq]
        and ax, 2
        shr ax, 1
        mov si, n_fpeq
        mov dl, 1
        cmp al, [fp]
        je .b
        xor dl, dl
.b:     mov al, dl
        call result
        cmp byte [fp], 0
        jne .have
        mov si, n_irq13
        mov al, 2
        call result
        ret
.have:  ; IRQ13: hook INT 02h (count), unmask divide-by-zero, divide 1 by 0
        cli
        mov word [2 * 4], nmi_hook
        mov word [2 * 4 + 2], 0
        mov word [nmic], 0
        mov word [cw], 0x037B           ; ZM (bit 2) unmasked
        mov byte [reps], 2               ; twice: a missing EOI would block the second IRQ13
.again: fninit
        fldcw [cw]
        sti
        fld1
        fldz
        fdivp st1, st0
        mov cx, 0xFFFF
        mov ax, [nmic]
        inc ax
        mov [nmic_want], ax
.w:     mov ax, [nmic]
        cmp ax, [nmic_want]
        jae .got
        loop .w
.got:   fnclex
        dec byte [reps]
        jnz .again
        fninit
        mov al, [nmic]
        xor ah, ah
        mov si, s_nmic
        call diag
        mov si, n_irq13
        mov al, 1
        cmp word [nmic], 2
        jae .z
        mov al, 0
.z:     call result
        ret
nmi_hook:
        inc word [nmic]
        iret

; ------------------------------------------------------------------ P
tp:     mov dx, 0
        mov ah, 2
        int 0x17
        mov al, ah
        mov si, s_st
        mov ah, al
        xor al, al
        call diag
        mov si, n_lptst
        mov al, 2
        cmp word [0x408], 0
        je .c
        mov al, 1
        test ah, 0x80
        jnz .c
        mov al, 0
.c:     call result
        ret

s_title: db 'Atlas286 86Box test', 13, 10, 0
s_res:   db 'RESULT PASS ', 0
s_res2:  db ' FAIL ', 0
s_res3:  db ' CNR ', 0
s_fail:  db 'FAIL ', 0
s_cnr:   db 'CNR ', 0
s_c0f:   db 'CMOS 0Fh at test start: ', 0
n_c0f:   db 'CMOS 0Fh consumed (00)', 0
s_a6:    db 'POST gate test result 40:A6 (0 ok 1 no open 2 no close 3 timeout): ', 0
s_closed0: db 'A20 closed at boot (1 = closed): ', 0
n_closed0: db 'A20 closed when the BIOS hands over', 0
n_2403:  db 'INT 15h 2403: AX=0 BX=1', 0
s_errO:  db 'diag BIOS 2401: failures of 1000 (open verify + 2402): ', 0
s_errC:  db 'diag BIOS 2400: failures of 1000 (close verify + 2402): ', 0
n_open:  db 'INT 15h 2401 x1000: gate open each time (wraparound + 2402)', 0
n_close: db 'INT 15h 2400 x1000: gate closed each time (wraparound + 2402)', 0
s_kerrO: db 'diag own 8042 open: failures of 1000: ', 0
s_kerrC: db 'diag own 8042 close: failures of 1000: ', 0
s_x1:    db 'diag after 64h <- DDh (AMI disable-A20): AH = A20 closed, AL = byte: ', 0
s_x2:    db 'diag after D1h,FDh: AH = A20 closed, AL = byte: ', 0
s_x3:    db 'diag after D1h,01h: AH = A20 closed, AL = byte: ', 0
s_6f3:   db '  NEAT 6Fh sweep, 8042 says closed: written/read-back ', 0
s_6f4:   db '    ...AH = A20 closed: ', 0
sweep:   db 0x00, 0x02, 0x04, 0x06, 0x0E
s_6f:    db 'diag NEAT 6Fh as found (AH = A20 closed after 8042 open, AL = 6Fh): ', 0
s_6f2:   db 'diag NEAT 6Fh=06: (AH = A20 closed, AL = read-back): ', 0
s_eq:    db 'INT 11h equipment word: ', 0
s_eqb:   db 'BDA 40:10 (read by us): ', 0
n_eq11:  db 'INT 11h = BDA 40:10', 0
s_com1:  db 'COM1 ', 0
s_com2:  db 'COM2 ', 0
s_lpt1:  db 'LPT1 ', 0
s_lpt2:  db 'LPT2 ', 0
s_tmo:   db 'LPT time-outs 40:78/79: ', 0
n_ecom:  db 'equipment COM count = BDA COM entries', 0
n_elpt:  db 'equipment LPT count = BDA LPT entries', 0
s_a7:    db 'BDA 40:A7 (287 found): ', 0
s_fp:    db 'own FNINIT probe: ', 0
n_fpagree: db 'own 287 probe agrees with the BIOS (40:A7)', 0
n_fpeq:  db 'equipment bit 1 = probe', 0
s_nmic:  db 'diag INT 02h calls after 1/0 with ZM unmasked: ', 0
n_irq13: db '287 error x2 -> IRQ13 -> INT 75h -> INT 02h reached twice', 0
s_st:    db 'INT 17h AH=2 on LPT1, status: ', 0
n_lptst: db 'INT 17h status: not busy bit set (LPT present)', 0
pass:   dw 0
fail:   dw 0
cnr:    dw 0
errO:   dw 0
errC:   dw 0
eq:     dw 0
fsw:    dw 0
fcw:    dw 0
cw:     dw 0
nmic:   dw 0
nmic_want: dw 0
reps:   db 0
c0f:    db 0
c0:     db 0
c1b:    db 0
pre:    db 0
berrC:  dw 0
r6f:    db 0
swi:    db 0
fp:     db 0
