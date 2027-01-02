; SPDX-License-Identifier: MIT
; M9a 86Box test program (own code, NASM, booted from a raw 1.44 MB floppy image made by tools/m9a/mkimg.py).
; Real mode, no DOS, DS = ES = 0 throughout (so every variable below is addressed as a plain offset). It exercises the AT reset
; contract through the BIOS the way a DOS extender would:
;  T1 INT 15h 88h   T2 87h round trips above 1 MB with verification, error codes   T3 shutdown 05h / 09h / 0Ah round trips
;  T4 05h / 0Ah EOI behaviour, left from inside an IRQ0 handler   T5 89h entry (registers, PIC remap, masks kept)
;  T6 86h / 83h timing against IRQ0 ticks   T7 INT 15h 4Fh keyboard hook (needs a typed key: run-86box.ps1 -Type)
; Prints a line per check and "RESULT PASS n FAIL m". Nothing here is vendor code.
bits 16
cpu 286
org 0x7C00
NSEC equ 16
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
        mov si, s_title
        call puts
        %ifndef ONLY4
        call t1
        call t2
        call t3
        %endif
        call t4
        call t5
        call t6
        mov si, s_res
        call puts
        mov ax, [pass]
        call pdec
        mov si, s_res2
        call puts
        mov ax, [fail]
        call pdec
        call crlf
        call t7
        jmp $

; ------------------------------------------------------------------ helpers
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
; result line: SI = name, AL = 1 pass / 0 fail
result: pusha
        test al, al
        jz .f
        inc word [pass]
        mov al, 'o'
        call putc
        mov al, 'k'
        call putc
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
crlf:   push ax
        mov al, 13
        call putc
        mov al, 10
        call putc
        pop ax
        ret
tick:   mov ax, [0x46C]
        ret
; wait until the BDA tick changes; CF set if it did not within about 0.3 s measured on PIT channel 0 (5 wraps), so a blocked IRQ0
; cannot make this wait emulator-speed dependent
pit0:   mov al, 0
        out 0x43, al
        in al, 0x40
        mov ah, al
        in al, 0x40
        xchg al, ah
        ret
waittick:
        push ax
        push bx
        push cx
        push dx
        mov dx, [0x46C]
        call pit0
        mov bx, ax
        xor cx, cx
.l:     call pit0
        cmp ax, bx
        jbe .nw
        inc cx
%ifdef DBG4
        push ax
        mov al, '.'
        call putc
        pop ax
%endif
.nw:    mov bx, ax
        mov ax, [0x46C]
        cmp ax, dx
        jne .y
        cmp cx, 5
        jb .l
%ifdef DBG4
        mov al, 'T'
        call putc
%endif
        stc
        jmp short .o
.y:
%ifdef DBG4
        mov al, 'Y'
        call putc
%endif
        clc
.o:     pop dx
        pop cx
        pop bx
        pop ax
        ret
; AL = 1 if A20 is closed (FFFF:0010 reads the same as 0000:0000 for two different patterns)
a20closed:
        push es
        push bx
        push cx
        cli
        mov ax, 0xFFFF
        mov es, ax
        mov bx, [0]
        mov ax, bx
        not ax
        mov [0], ax
        cmp ax, [es:0x10]
        jne .open
        mov ax, bx
        xor ax, 0x5A5A
        mov [0], ax
        cmp ax, [es:0x10]
        jne .open
        mov [0], bx
        mov al, 1
        jmp short .o
.open:  mov [0], bx
        xor al, al
.o:     sti
        pop cx
        pop bx
        pop es
        ret
cmos0f: mov al, 0x0F            ; AL = CMOS 0Fh
        out 0x70, al
        in al, 0x71
        mov ah, al
        mov al, 0x0D
        out 0x70, al
        mov al, ah
        ret
wibf:   push cx
        xor cx, cx
.l:     in al, 0x64
        test al, 2
        loopnz .l
        pop cx
        ret
snap:   in al, 0x21             ; PIC masks and vector 08h, for 'same'
        mov [imr1], al
        in al, 0xA1
        mov [imr2], al
        mov ax, [8 * 4]
        mov [iv8], ax
        mov ax, [8 * 4 + 2]
        mov [iv8 + 2], ax
        ret
same:   in al, 0x21             ; AL = 1 if masks and vector 08h are as in the last snap
        cmp al, [imr1]
        jne .n
        in al, 0xA1
        cmp al, [imr2]
        jne .n
        mov ax, [8 * 4]
        cmp ax, [iv8]
        jne .n
        mov ax, [8 * 4 + 2]
        cmp ax, [iv8 + 2]
        jne .n
        mov al, 1
        ret
.n:     xor al, al
        ret

; ------------------------------------------------------------------ own protected mode entry (flat, base 0) and the CPU reset
gdt:    dq 0
        dw 0xFFFF, 0, 0x9A00, 0         ; 08 code
        dw 0xFFFF, 0, 0x9200, 0         ; 10 data
gdtr:   dw 0x17
        dd gdt
; AL = shutdown code for CMOS 0Fh; 40:67 is prepared by the caller. Does not return.
pm_leave:
        cli
        mov ah, al
        mov al, 0x8F
        out 0x70, al
        mov al, ah
        out 0x71, al
        lgdt [gdtr]
        smsw ax
        or al, 1
        lmsw ax
        jmp 0x08:.pm
.pm:    mov ax, 0x10
        mov ds, ax
        mov es, ax
        mov ss, ax
        mov word [marker], 0xA55A
        call wibf
        mov al, 0xFE
        out 0x64, al
.h:     hlt
        jmp .h

; ------------------------------------------------------------------ T1, T2: 88h and 87h
t1:     mov ah, 0x88
        int 0x15
        mov [extkb], ax
        mov si, s_t1
        call puts
        mov ax, [extkb]
        call pdec
        mov si, s_kb
        call puts
        mov si, s_t1n
        xor al, al
        cmp word [extkb], 384
        jb .r
        inc al
.r:     jmp result

do87:   mov di, tbl             ; [nw] words, [s_lo]/[s_hi] source, [d_lo]/[d_hi] destination, [acc_s]/[acc_d]. Returns AH, CF.
        mov cx, 0x18
        xor ax, ax
        rep stosw
        mov cx, [nw]
        mov ax, cx
        shl ax, 1
        dec ax
        mov [tbl + 0x10], ax
        mov [tbl + 0x18], ax
        mov ax, [s_lo]
        mov [tbl + 0x12], ax
        mov al, [s_hi]
        mov [tbl + 0x14], al
        mov al, [acc_s]
        mov [tbl + 0x15], al
        mov ax, [d_lo]
        mov [tbl + 0x1A], ax
        mov al, [d_hi]
        mov [tbl + 0x1C], al
        mov al, [acc_d]
        mov [tbl + 0x1D], al
        mov cx, [nw]
        mov si, tbl
        mov ax, 0x8700
        int 0x15
        ret
call87: call do87               ; AL = 1 if AH = 0 and CF = 0
        jc .b
        test ah, ah
        jnz .b
        mov al, 1
        ret
.b:     xor al, al
        ret
fillA:  mov ax, 0x2000          ; [nw] words at 2000:0, word i = DX + 7 * i
        mov es, ax
        xor di, di
        mov cx, [nw]
        mov ax, dx
.l:     stosw
        add ax, 7
        loop .l
        xor ax, ax
        mov es, ax
        ret
zeroB:  mov ax, 0x3000
        mov es, ax
        xor di, di
        mov cx, [nw]
        xor ax, ax
        rep stosw
        mov es, ax
        ret
cmpAB:  mov cx, [nw]            ; AL = 1 if 2000:0 and 3000:0 hold the same [nw] words
        push ds
        push es
        mov ax, 0x2000
        mov ds, ax
        mov ax, 0x3000
        mov es, ax
        xor si, si
        xor di, di
        repe cmpsw
        mov al, 1
        je .e
        xor al, al
.e:     pop es
        pop ds
        ret

; A20 gate through the 8042 (own code): AL = 2 open, 0 closed
a20set: mov bl, al
        call wibf
        mov al, 0xD1
        out 0x64, al
        call wibf
        mov al, 0xDD
        or al, bl
        out 0x60, al
        call wibf
        ret
; A20 results are counted only when the precondition held (this emulator/machine can close the gate through the 8042)
a20pre_res:
        test al, al
        jnz result
        mov si, s_a20cnr
        jmp skipline
a20res: cmp byte [a20pre], 1
        jne skipline
        push si
        call a20closed
        pop si
        jmp result
skipline:
        pusha
        mov si, s_skip
        call puts
        popa
        call puts
        jmp crlf
t2:     call a20closed
        mov [a20start_unused], al
        mov si, s_a20s
        call puts
        add al, '0'
        call putc
        call crlf
        mov al, 2                       ; diagnostic: does the gate follow the 8042 at all?
        call a20set
        call a20closed
        mov si, s_a20d
        call puts
        add al, '0'
        call putc
        call crlf
        mov al, 0                       ; force the gate closed, the state 87h must restore
        call a20set
        call a20closed
        mov [a20pre], al
        mov si, s_a20f
        call a20pre_res
        call snap
        mov byte [acc_s], 0x93
        mov byte [acc_d], 0x93
        mov word [okc], 0
        mov word [k], 0
.l:     mov bx, [k]
        shl bx, 1
        mov ax, [wl + bx]
        mov [nw], ax
        mov ax, [k]
        xor dx, dx
        mov bx, 6                       ; 384 KB above 1 MB is all pb286 offers: 6 slots of 64 KB
        div bx
        add dl, 0x10
        mov [hhi], dl
        call zeroB                      ; clear H through 87h (B -> H)
        mov word [s_lo], 0
        mov byte [s_hi], 3
        mov word [d_lo], 0
        mov al, [hhi]
        mov [d_hi], al
        call call87
        mov [r1], al
        mov ax, [k]
        mov dx, 0x1357
        mul dx
        add ax, 0x5A5A
        mov dx, ax
        call fillA                      ; A -> H
        mov byte [s_hi], 2
        call call87
        mov [r2], al
        call zeroB                      ; H -> B
        mov byte [s_hi], 3
        mov al, [hhi]
        mov [s_hi], al
        mov word [d_lo], 0
        mov byte [d_hi], 3
        call call87
        mov [r3], al
        call cmpAB
        and al, [r1]
        and al, [r2]
        and al, [r3]
        xor ah, ah
        add [okc], ax
        inc word [k]
        cmp word [k], WLN
        jb .l
        mov si, s_t2
        call puts
        mov ax, [okc]
        call pdec
        mov al, '/'
        call putc
        mov ax, WLN
        call pdec
        mov al, ' '
        call putc
        xor al, al
        cmp word [okc], WLN
        jne .f
        inc al
.f:     mov si, s_t2n
        call result
        mov si, s_a20
        call a20res
        call cmos0f
        mov ah, al
        mov al, 1
        test ah, ah
        jz .c
        xor al, al
.c:     mov si, s_cm
        call result
        call same
        mov si, s_same
        call result
        mov word [nw], 0x8001           ; too long
        call do87
        mov al, 0
        jnc .n1
        cmp ah, 2
        jne .n1
        inc al
.n1:    mov si, s_neg1
        call result
        mov word [nw], 0x100            ; destination read-only
        mov byte [acc_d], 0x91
        call do87
        mov byte [acc_d], 0x93
        mov al, 0
        jnc .n2
        cmp ah, 2
        jne .n2
        inc al
.n2:    mov si, s_neg2
        call result
        mov si, s_a20b
        jmp a20res

; ------------------------------------------------------------------ T3: round trips through 05h / 09h / 0Ah
; AL = code. Returns AL = 1 if the PM entry ran, the BIOS came back to us, nothing it must not touch changed, IRQ0 still ticks.
trip:   mov [code], al
        mov word [marker], 0
        call snap
        mov bx, 0x1234
        mov dx, 0x5678
        mov si, 0x9ABC
        mov di, 0xDEF0
        cmp byte [code], 9
        je .t9
        mov word [0x467], .back
        mov word [0x469], 0
        mov [sv_sp], sp
        mov [sv_ss], ss
        cmp byte [code], 5
        jne .go
        cli                             ; M14 (A3, brief 86Box RED): before a 05h trip the bases move to 20h/28h, as a protected-mode client leaves them;
        mov al, 0x11                    ; the BIOS must put them back to 08h/70h (masks kept as they were here; they are put back below after the return)
        out 0x20, al
        out 0xA0, al
        mov al, 0x20
        out 0x21, al
        mov al, 0x28
        out 0xA1, al
        mov al, 4
        out 0x21, al
        mov al, 2
        out 0xA1, al
        mov al, 1
        out 0x21, al
        out 0xA1, al
        mov al, [imr1]
        out 0x21, al
        mov al, [imr2]
        out 0xA1, al
.go:    mov al, [code]
        jmp pm_leave
.back:  xor ax, ax                      ; 05h / 0Ah: only CS:IP is defined
        mov ds, ax
        mov es, ax
        mov ss, [sv_ss]
        mov sp, [sv_sp]
        jmp .verify
.t9:    pushf
        push cs
        push word .back9
        pusha
        push es                         ; DS is the lowest word (0.96, src/core/at.asm S09_POP)
        push ds
        mov [0x467], sp
        mov [0x469], ss
        mov al, 9
        jmp pm_leave
.back9: cmp bx, 0x1234                  ; POPA restored them
        jne .bad
        cmp dx, 0x5678
        jne .bad
        cmp si, 0x9ABC
        jne .bad
        cmp di, 0xDEF0
        jne .bad
.verify:
        cmp word [marker], 0xA55A
        jne .bad
        call cmos0f
        test al, al
        jnz .bad
        cmp byte [code], 5
        jne .vs
        in al, 0x21                     ; M14 (A3, D69): 05h comes back with every IRQ masked; a client of the IBM contract puts its own masks back
        mov ah, al
        in al, 0xA1
        and ah, al
        mov [fmask], ah                 ; FFh only if both were FFh
        mov al, [imr2]
        out 0xA1, al
        mov al, [imr1]
        out 0x21, al
        sti
        call waittick                   ; IRQ0 on vector 08h (the bases are 08h/70h again): an M13 05h leaves the master at 20h and fails here
        jc .bad
        cmp byte [fmask], 0xFF
        jne .bad
.vs:    call same
        test al, al
        jz .bad
        sti
        call waittick                   ; IRQ0 still delivered on vector 08h: PIC and PIT were not re-initialised
        jc .bad
        mov al, 1
        ret
.bad:   xor al, al
        ret
t3:     mov si, s_t3
        call puts
        mov word [k], 0
.cl:    mov bx, [k]
        mov al, [codes + bx]
        mov [cur], al
        mov word [okc], 0
        mov word [kk], 0
.tl:    mov al, [cur]
        call trip
        xor ah, ah
        add [okc], ax
        inc word [kk]
        cmp word [kk], NTRIP
        jb .tl
        mov al, [cur]
        cmp al, 10
        jb .d
        mov al, 'A'
        call putc
        jmp short .e
.d:     add al, '0'
        call putc
.e:     mov al, ':'
        call putc
        mov ax, [okc]
        call pdec
        mov al, '/'
        call putc
        mov ax, NTRIP
        call pdec
        mov al, ' '
        call putc
        mov ax, [okc]
        cmp ax, NTRIP
        mov al, 0
        jne .nf
        inc al
.nf:    mov bx, [k]
        mov [oks + bx], al
        inc word [k]
        cmp word [k], 3
        jb .cl
        call crlf
        mov si, s_t3a
        mov al, [oks]
        call result
        mov si, s_t3b
        mov al, [oks + 1]
        call result
        mov si, s_t3c
        mov al, [oks + 2]
        jmp result

; ------------------------------------------------------------------ T4: EOI (or none) when the reset is taken inside an IRQ0 handler
t4:     mov byte [code], 0x0A           ; 0Ah first: it leaves IRQ0 in service
        call t4one
        mov [r_0a], al
        mov byte [code], 5
        call t4one
        mov [r_05], al
        mov si, s_t4b
        mov al, [r_0a]
        call result
        mov si, s_t4a
        mov al, [r_05]
        jmp result
; returns AL = 1 if: code 05h -> IRQ0 keeps ticking by itself; code 0Ah -> IRQ0 is silent until we send the EOI, then ticks
t4one:  call snap
        mov word [marker], 0
        mov [main_sp], sp
        mov [main_ss], ss
        cli                             ; the vector is written in two halves: no IRQ0 in between
        mov ax, [8 * 4]
        mov [iv8], ax
        mov word [8 * 4], h08r
        mov word [8 * 4 + 2], 0
        mov byte [armed], 1
%ifdef DBG4
        mov al, 'S'
        call putc
%endif
        sti
.w:     jmp .w                          ; the next IRQ0 never returns here
h08r:
%ifdef DBG4
        mov ax, 0x0E48
        mov bx, 7
        int 0x10
%endif
        cmp byte [armed], 0
        je .dead
        mov byte [armed], 0
        mov word [0x467], t4back
        mov word [0x469], 0
        mov al, [code]
        jmp pm_leave
.dead:  jmp $
t4back:
%ifdef DBG4
        mov ax, 0x0E52
        mov bx, 7
        int 0x10
%endif
        xor ax, ax
        mov ds, ax
        mov es, ax
        mov ss, [main_ss]
        mov sp, [main_sp]
        mov ax, [iv8]
        mov [8 * 4], ax
        mov ax, [iv8 + 2]
        mov [8 * 4 + 2], ax
        mov bx, [marker]
        mov byte [t4ok], 1
        cmp bx, 0xA55A
        je .m
        mov byte [t4ok], 0
.m:     mov al, [imr2]                  ; M14 (A3): 05h leaves every IRQ masked; put this program's masks back (no-op after 0Ah, which touches none)
        out 0xA1, al
        mov al, [imr1]
        out 0x21, al
        sti
        call waittick
        mov bl, 0                       ; BL = 1 if no tick came (CF would not survive the CMP below)
        adc bl, 0
        cmp byte [code], 5
        jne .a
        test bl, bl                     ; 05h: EOI was sent, ticks must come
        jnz .bad
        jmp short .ok
.a:     test bl, bl                     ; 0Ah: no EOI, IRQ0 still in service: no ticks
        jz .bad
        mov al, 0x20
        out 0x20, al
        call waittick
        jc .bad
.ok:    mov al, [t4ok]
        ret
.bad:   xor al, al
        ret

; ------------------------------------------------------------------ T5: 89h
t5:     mov si, s_t5
        call puts
        call snap
        mov word [h20c], 0
        mov word [0x20 * 4], h20
        mov word [0x20 * 4 + 2], 0
        mov di, t89
        mov si, t89tpl
        mov cx, 0x40
        rep movsb
        call tick
        mov [tk0], ax
        mov [sv_sp], sp
        mov [sv_ss], ss
        mov bx, 0x2028
        mov si, t89
        mov ax, 0x8900
        int 0x15
        mov [r_ax], ax                  ; protected mode from here on, CS = 30h
        pushf
        pop ax
        mov [r_fl], ax
        mov ax, ds
        mov [r_ds], ax
        mov ax, es
        mov [r_es], ax
        mov ax, ss
        mov [r_ss], ax
        mov ax, cs
        mov [r_cs], ax
        mov word [0x467], t5back
        mov word [0x469], 0
        mov al, 0x8F
        out 0x70, al
        mov al, 0x0A
        out 0x71, al
        call wibf
        mov al, 0xFE
        out 0x64, al
.h:     hlt
        jmp .h
t5back: xor ax, ax
        mov ds, ax
        mov es, ax
        mov ss, [sv_ss]
        mov sp, [sv_sp]
        sti
        mov cx, 0x3000
.w:     push cx
        mov cx, 0x80
.s:     loop .s
        pop cx
        cmp word [h20c], 0
        jne .got
        loop .w
.got:   cli
        mov ax, [h20c]
        mov [r_h20], ax
        call tick
        sub ax, [tk0]
        mov [r_dt], ax
        in al, 0x21                     ; masks must still be the old ones with the remapped controller
        mov [r_m1], al
        in al, 0xA1
        mov [r_m2], al
        mov al, 0x11                    ; put the PICs back to 08h / 70h
        out 0x20, al
        out 0xA0, al
        mov al, 0x08
        out 0x21, al
        mov al, 0x70
        out 0xA1, al
        mov al, 4
        out 0x21, al
        mov al, 2
        out 0xA1, al
        mov al, 1
        out 0x21, al
        out 0xA1, al
        mov al, [imr2]
        out 0xA1, al
        mov al, [imr1]
        out 0x21, al
        mov al, 0x20
        out 0x20, al
        out 0xA0, al
        sti
        mov al, 1
        cmp word [r_ax], 0
        jne .s1
        cmp word [r_ds], 0x18
        jne .s1
        cmp word [r_es], 0x20
        jne .s1
        cmp word [r_ss], 0x28
        jne .s1
        cmp word [r_cs], 0x30
        jne .s1
        test word [r_fl], 0x201
        jz .s2
.s1:    xor al, al
.s2:    mov si, s_t5a
        call result
        mov al, 0
        cmp word [r_h20], 0
        je .p1
        cmp word [r_dt], 1
        ja .p1
        inc al
.p1:    mov si, s_t5b
        call result
        mov al, [imr1]
        cmp al, [r_m1]
        mov al, 0
        jne .p2
        mov al, [imr2]
        cmp al, [r_m2]
        mov al, 0
        jne .p2
        inc al
.p2:    mov si, s_t5c
        jmp result
h20:    inc word [h20c]
        push ax
        mov al, 0x20
        out 0x20, al
        pop ax
        iret
t89tpl: dq 0
        dw 0x3F, t89, 0x9300, 0         ; 08 GDT (base = this table, 24-bit)
        dw 0x07, idt89, 0x9300, 0       ; 10 IDT
        dw 0xFFFF, 0, 0x9300, 0         ; 18 DS
        dw 0xFFFF, 0, 0x9300, 0         ; 20 ES
        dw 0xFFFF, 0, 0x9300, 0         ; 28 SS
        dw 0xFFFF, 0, 0x9B00, 0         ; 30 CS
        dq 0                            ; 38 BIOS fills
idt89:  dq 0

; ------------------------------------------------------------------ T6: 86h and 83h against the BDA tick (IRQ0)
t6:     mov si, s_t6a
        call puts
        sti
        call tick
        mov [tk0], ax
        mov ax, 0x8600
        mov cx, 7
        mov dx, 0xA120                  ; 500000 us = 9.1 ticks
        int 0x15
        pushf
        call tick
        sub ax, [tk0]
        mov [r_dt], ax
        popf
        mov al, 0
        jc .a
        cmp word [r_dt], 8
        jb .a
        cmp word [r_dt], 11
        ja .a
        inc al
.a:     mov si, s_t6an
        call result
        mov si, s_t6b
        call puts
        mov byte [evflag], 0x55
        call tick
        mov [tk0], ax
        mov ax, 0x8300
        mov bx, evflag
        mov cx, 4
        mov dx, 0x93E0                  ; 300000 us = 5.5 ticks
        int 0x15
        jc .bad
        test byte [evflag], 0x80
        jnz .bad                        ; must not be set already
        mov word [r_dt], 0xFFFF
        mov cx, 0x6000
.p:     test byte [evflag], 0x80
        jnz .done
        push cx
        mov cx, 0x40
.s:     loop .s
        pop cx
        loop .p
        jmp short .bad
.done:  call tick
        sub ax, [tk0]
        mov [r_dt], ax
        mov al, 0
        cmp word [r_dt], 4
        jb .b
        cmp word [r_dt], 8
        ja .b
        inc al
.b:     mov si, s_t6bn
        jmp result
.bad:   xor al, al
        jmp .b

; ------------------------------------------------------------------ T7: INT 15h 4Fh from INT 09h (a key must be typed)
t7:     mov si, s_t7
        call puts
        mov ax, [0x15 * 4]
        mov [old15], ax
        mov ax, [0x15 * 4 + 2]
        mov [old15 + 2], ax
        cli
        mov word [0x15 * 4], hook
        mov word [0x15 * 4 + 2], 0
        sti
        mov al, 0x1E                    ; 8042 command D2h: the byte is treated as coming from the keyboard (IRQ1): 'a' make, 'a' break
        call kbinj
        mov al, 0x9E
        call kbinj
        mov cx, 0x2000
.w:     push cx
        mov cx, 0x40
.s:     loop .s
        pop cx
        loop .w
        mov ax, [h4f]
        call pdec
        mov si, s_t7b
        call puts
        mov ah, 1
        int 0x16
        jz .nokey
        xor ax, ax
        int 0x16
        mov [t7key], al
        mov al, 0
        cmp word [h4f], 2
        jb .r
        cmp byte [t7key], 'a'
        jne .r
        inc al
.r:     mov si, s_t7n
        jmp result
.nokey: cmp word [h4f], 0
        je .cnr
        xor al, al
        jmp .r
.cnr:   mov si, s_skip
        call puts
        mov si, s_t7n
        call puts
        jmp crlf
kbinj:  mov [t7key], al
        call wibf
        mov al, 0xD2
        out 0x64, al
        call wibf
        mov al, [t7key]
        out 0x60, al
        call wibf
        mov cx, 0x3000
.d:     loop .d
        ret
hook:   cmp ah, 0x4F
        jne .c
        inc word [cs:h4f]
        stc
        retf 2
.c:     jmp far [cs:old15]

; ------------------------------------------------------------------ data
s_title: db 'Atlas286 AT reset contract, 86Box test', 13, 10, 0
s_fail:  db 'FAIL', 0
s_t1:    db '88h ext = ', 0
s_kb:    db ' KB', 13, 10, 0
s_t1n:   db '88h reports extended memory (>= 384 KB; 86Box pb286 offers only 384)', 0
s_t2:    db '87h round trips (low -> 1 MB+ -> low, compared): ', 0
s_t2n:   db '87h data verified', 0
s_a20s:  db 'A20 closed at start (1 = closed): ', 0
s_a20d:  db 'diag: A20 closed after D1/DF: ', 0
s_skip:  db 'could-not-run ', 0
s_a20cnr: db 'A20 stays open after the 8042 close command here: A20 checks below not run', 0
s_a20f:  db 'own 8042 command closes A20 (precondition)', 0
s_a20:   db 'A20 closed after 87h', 0
s_a20b:  db 'A20 closed after 87h errors', 0
s_cm:    db 'CMOS 0Fh = 0 after 87h', 0
s_same:  db 'PIC masks and IVT 08h unchanged by 87h', 0
s_neg1:  db '87h CX=8001h -> AH=02 CF', 0
s_neg2:  db '87h read-only destination -> AH=02 CF', 0
s_t3:    db 'reset trips (code:ok/of) ', 0
s_t3a:   db 'shutdown 05h trips (bases moved to 20h/28h first; back all masked, own masks restored, IRQ0 on 08h)', 0
s_t3b:   db 'shutdown 09h trips (POPA frame restored)', 0
s_t3c:   db 'shutdown 0Ah trips', 0
s_t4cnr: db '05h/0Ah EOI checks: the emulator cleared the 8259 on the CPU reset (ISR bit 0 gone after 0Ah), not discriminating', 0
s_t4a:   db '05h inside IRQ0: EOI sent, IRQ0 ticks again', 0
s_t4b:   db '0Ah inside IRQ0: no EOI (silent until ours)', 0
s_t5:    db '89h: ', 0
s_t5a:   db '89h PM state DS/ES/SS/CS=18/20/28/30 AX=0 CF=IF=0', 0
s_t5b:   db '89h PIC remapped (IRQ0 on vector 20h, BDA tick idle)', 0
s_t5c:   db '89h PIC masks kept', 0
s_t6a:   db '86h 500 ms: ', 0
s_t6an:  db '86h 500 ms = 8..11 ticks', 0
s_t6b:   db '83h 300 ms: ', 0
s_t6bn:  db '83h 300 ms flag at 4..8 ticks, not before', 0
s_t7:    db '4Fh hook, key injected through 8042 D2h: ', 0
s_t7b:   db ' 4Fh calls', 13, 10, 0
s_t7n:   db '4Fh hook called for make and break, key reached INT 16h', 0
s_res:   db 'RESULT PASS ', 0
s_res2:  db ' FAIL ', 0
wl:      dw 1, 2, 100, 255, 777, 1023, 4096, 0x7000, 0x8000
WLN      equ 9
fmask:   db 0
codes:   db 5, 9, 10
NTRIP    equ 5
pass:    dw 0
fail:    dw 0
marker:  dw 0
okc:     dw 0
k:       dw 0
kk:      dw 0
nw:      dw 0
s_lo:    dw 0
s_hi:    db 0
d_lo:    dw 0
d_hi:    db 0
acc_s:   db 0x93
acc_d:   db 0x93
hhi:     db 0
a20pre:  db 0
isr_kept: db 0
r_0a:    db 0
r_05:    db 0
a20start_unused: db 0
r1:      db 0
r2:      db 0
r3:      db 0
code:    db 0
cur:     db 0
oks:     db 0, 0, 0
armed:   db 0
t4ok:    db 0
t7key:   db 0
imr1:    db 0
imr2:    db 0
iv8:     dw 0, 0
sv_sp:   dw 0
sv_ss:   dw 0
main_sp: dw 0
main_ss: dw 0
extkb:   dw 0
tk0:     dw 0
h20c:    dw 0
h4f:     dw 0
old15:   dw 0, 0
evflag:  db 0
r_ax:    dw 0
r_fl:    dw 0
r_ds:    dw 0
r_es:    dw 0
r_ss:    dw 0
r_cs:    dw 0
r_h20:   dw 0
r_dt:    dw 0
r_m1:    db 0
r_m2:    db 0
tbl:     times 0x30 db 0
t89:     times 0x40 db 0
%if ($ - $$) > NSEC * 512 + 512
%error stage 2 too long
%endif
