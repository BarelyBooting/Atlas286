; SPDX-License-Identifier: MIT
; FPUID.COM - identify the math coprocessor, try the 387-only instructions, time it, and
; test the BIOS coprocessor-error path (IRQ13 -> INT 75h -> INT 02h). Own code (D2).
; Output to the screen and to FPUID.LOG (current directory); the log is flushed before the
; IRQ13 test, so a hang there leaves "ATTEMPT IRQ13" as the last line.
; Build: nasm -f bin -o FPUID.COM fpuid.asm
; M12-BENCHKIT 2026-10-09: `cpu 286` added.  Without it NASM silently encoded the far "jne nofpu" as the 386-only near Jcc (0F 85 rel16); the 286 raises #UD on 0F 85 whatever the
; flags say, so FPUID stopped right after its banner on any 286 (found in 86Box with and without a configured 287, bisected with tools/bench/fpuid_marked.py; the
; 2026-10-07 PB686 hang, put down to FNINIT/FNSTSW timing, needs re-reading in this light).  The four 387-only instructions cannot be assembled at cpu 286, so they are
; written as their opcode bytes (they are executed only after the infinity test proved a 387-class core).
        cpu 286
        bits 16
        org 0x100
%idefine FSIN    db 0xD9, 0xFE
%idefine FCOS    db 0xD9, 0xFF
%idefine FSINCOS db 0xD9, 0xFB
%idefine FPREM1  db 0xD9, 0xF5

start:  mov si, s_banner
        call out
        ; ---- 1. presence (FNINIT / FNSTSW / FNSTCW, no WAIT so no hang without a chip)
        fninit
        mov cx, 200             ; settle: FNSTSW is a no-wait instruction, and asking a busy
.settle: loop .settle           ; 287 for its status can lock the bus (found on the PB686, 2026-10-07)
        mov word [sw], 0x5A5A
        fnstsw [sw]
        cmp byte [sw], 0
        jne nofpu
        fnstcw [cw]
        mov ax, [cw]
        and ax, 0x103F
        cmp ax, 0x003F
        jne nofpu
        mov si, s_present
        call out
        ; ---- 2. infinity test: a 287 compares +inf = -inf (projective); a 387 core does not
        finit
        fld1
        fldz
        fdivp st1, st0          ; +inf (zero-divide masked after FINIT)
        fld st0
        fchs                    ; -inf
        fcompp
        fstsw [sw]
        fwait
        mov ax, [sw]
        sahf
        jne .is387
        mov si, s_287
        call out
        jmp speed
.is387: mov byte [c387], 1
        mov si, s_387
        call out
        ; ---- 3. the 387-only instructions (only on a 387-class core)
        finit
        fldpi
        fdiv qword [six]        ; pi/6
        fsin                    ; 0.5
        call near_half
        mov si, s_fsin
        call passfail
        finit
        fldpi
        fdiv qword [three]      ; pi/3
        fcos                    ; 0.5
        call near_half
        mov si, s_fcos
        call passfail
        finit
        fldpi
        fdiv qword [six]
        fsincos                 ; st0 = cos(pi/6) = 0.866..., st1 = sin(pi/6) = 0.5
        fstp st0
        call near_half
        mov si, s_fsincos
        call passfail
        finit
        fld qword [seven]
        fld qword [three]
        fxch
        fprem1                  ; IEEE remainder of 7 / 3 = 1
        fstp st1
        fld1
        fsubp st1, st0
        fabs
        fcomp qword [eps]
        fstsw [sw]
        fwait
        mov ax, [sw]
        sahf
        mov al, 0
        jae .pr
        mov al, 1
.pr:    mov si, s_fprem1
        call passfail_al

        ; ---- 4. speed: FSQRT + FMUL loop for 18 timer ticks (about one second)
speed:  mov si, s_speed
        call out
        finit
        xor ax, ax
        mov es, ax
        mov bx, [es:0x46C]
.w0:    cmp bx, [es:0x46C]      ; wait for a tick edge
        je .w0
        mov bx, [es:0x46C]
        add bx, 18
        xor cx, cx
        xor dx, dx
        fld qword [two]
.loop:  fld st0
        fsqrt
        fmul st0, st0
        fstp st0
        add cx, 1
        adc dx, 0
        cmp bx, [es:0x46C]
        jne .loop
        fstp st0
        fwait
        mov ax, cx
        call pdec32             ; DX:AX
        mov si, s_persec
        call out

        ; ---- 5. IRQ13 error path through the BIOS
        mov si, s_attempt
        call out
        call flush
        cli
        xor ax, ax
        mov es, ax
        mov ax, [es:8]
        mov [old02], ax
        mov ax, [es:10]
        mov [old02 + 2], ax
        mov word [es:8], int02
        mov [es:10], cs
        in al, 0xA1
        mov [mask2], al
        and al, 0xDF            ; unmask IRQ13 for the test (restored after)
        out 0xA1, al
        in al, 0x21
        mov [mask1], al
        and al, 0xFB            ; cascade IRQ2
        out 0x21, al
        sti
        mov byte [hit], 0
        finit
        fldcw [cw_zm]           ; unmask zero-divide
        fld1
        fldz
        fdivp st1, st0          ; raises the error -> ERROR# -> IRQ13
        mov bx, [es:0x46C]
        add bx, 6
.wt:    cmp byte [hit], 0
        jne .got
        cmp bx, [es:0x46C]
        jne .wt
.got:   cli
        mov ax, [old02]
        mov [es:8], ax
        mov ax, [old02 + 2]
        mov [es:10], ax
        mov al, [mask2]
        out 0xA1, al
        mov al, [mask1]
        out 0x21, al
        sti
        fninit
        mov si, s_maskstate
        call out
        mov al, [mask2]
        test al, 0x20
        mov si, s_unmasked
        jz .ms
        mov si, s_wasmasked
.ms:    call out
        cmp byte [hit], 0
        je .miss
        mov si, s_irqpass
        call out
        jmp done
.miss:  mov si, s_irqfail
        call out
        jmp done

nofpu:  mov si, s_none
        call out
done:   call flush
        mov ax, 0x4C00
        int 0x21

int02:  push ax                 ; reached through the BIOS INT 75h handler
        mov byte [cs:hit], 1
        xor al, al
        out 0xF0, al            ; clear BUSY first, so a missing BIOS clear cannot hang the FNCLEX
        fnclex
        pop ax
        iret

near_half:                      ; ST0 vs 0.5 within eps -> AL = 1 pass, 0 fail; pops ST0
        fsub qword [half]
        fabs
        fcomp qword [eps]
        fstsw [sw]
        fwait
        mov ax, [sw]
        sahf
        mov al, 0
        jae .r
        mov al, 1
.r:     ret
passfail:
passfail_al:                    ; SI = label, AL = 1 pass
        push ax
        call out
        pop ax
        mov si, s_pass
        cmp al, 1
        je .p
        mov si, s_fail
.p:     jmp out

out:    lodsb                   ; print ASCIIZ at SI and copy it to the log buffer
        or al, al
        jz .e
        mov dl, al
        mov ah, 2
        int 0x21
        mov di, [lp]
        cmp di, logend
        jae out
        mov [di], dl
        inc word [lp]
        jmp out
.e:     ret
pdec32: mov si, numbuf + 11     ; DX:AX unsigned decimal
        mov byte [si], 0
        mov cx, 10
.d:     push ax
        mov ax, dx
        xor dx, dx
        div cx
        mov bx, ax
        pop ax
        div cx
        dec si
        add dl, '0'
        mov [si], dl
        mov dx, bx
        or bx, ax
        jnz .d
        jmp out
flush:  mov cx, [lp]            ; append the log buffer to FPUID.LOG
        sub cx, logbuf
        jz .x
        mov dx, s_logname
        mov ax, 0x3D01
        int 0x21
        jnc .op
        mov ah, 0x3C
        xor cx, cx
        int 0x21
        jc .x
.op:    mov bx, ax
        mov ax, 0x4202
        xor cx, cx
        xor dx, dx
        int 0x21
        mov cx, [lp]
        sub cx, logbuf
        mov dx, logbuf
        mov ah, 0x40
        int 0x21
        mov ah, 0x3E
        int 0x21
        mov word [lp], logbuf
.x:     ret

half    dq 0.5
two     dq 2.0
three   dq 3.0
six     dq 6.0
seven   dq 7.0
eps     dq 1.0e-9
cw_zm   dw 0x037B               ; all exceptions masked except zero-divide (bit 2 clear)
sw      dw 0
cw      dw 0
c387    db 0
hit     db 0
mask1   db 0
mask2   db 0
old02   dd 0
lp      dw logbuf
s_logname db 'FPUID.LOG', 0
s_banner db 13, 10, 'FPUID - Atlas 286 coprocessor test (own code)', 13, 10, 0
s_present db 'Coprocessor: present (FNINIT/FNSTSW/FNSTCW)', 13, 10, 0
s_none  db 'Coprocessor: NONE found.', 13, 10, 0
s_287   db 'Infinity test: projective (+inf = -inf) -> original 80287 (or 8087-class)', 13, 10, 0
s_387   db 'Infinity test: affine (+inf <> -inf) -> 387-class core (80287XL, or a 387)', 13, 10, 0
s_fsin  db '  FSIN    (387-only) sin(pi/6) = 0.5 : ', 0
s_fcos  db '  FCOS    (387-only) cos(pi/3) = 0.5 : ', 0
s_fsincos db '  FSINCOS (387-only) sin(pi/6) = 0.5 : ', 0
s_fprem1 db '  FPREM1  (387-only) rem(7,3)  = 1   : ', 0
s_pass  db 'PASS', 13, 10, 0
s_fail  db 'FAIL', 13, 10, 0
s_speed db 'Speed: FLD + FSQRT + FMUL + FSTP loops in 18 ticks (about 1 s): ', 0
s_persec db 13, 10, 0
s_attempt db 'ATTEMPT IRQ13: unmasked divide-by-zero -> ERROR# -> IRQ13 -> BIOS INT 75h -> INT 02h', 13, 10, 0
s_maskstate db '  IRQ13 in the slave PIC before the test: ', 0
s_unmasked db 'unmasked (BIOS left it enabled)', 13, 10, 0
s_wasmasked db 'MASKED (the test unmasked it temporarily)', 13, 10, 0
s_irqpass db 'PASS  IRQ13: the error reached INT 02h through the BIOS', 13, 10, 0
s_irqfail db 'FAIL  IRQ13: no INT 02h within 6 ticks', 13, 10, 0
numbuf  times 12 db 0
logbuf  times 1500 db 0
logend:
