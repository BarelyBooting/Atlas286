; SPDX-License-Identifier: MIT
; FPUID.COM - identify the math coprocessor, try the 387-only instructions, time it, and
; test the BIOS coprocessor-error path (IRQ13 -> INT 75h -> INT 02h). Own code (D2).
; Output to the screen and to FPUID.LOG (current directory, made new by every run; no log if the current drive is a floppy); the log is flushed before the
; IRQ13 test, so a hang there leaves "ATTEMPT IRQ13" as the last line. The text starts with START OF RUN <date time> and ends with END OF RUN <the same>.
; Six rows are judged: FSIN, FCOS, FSINCOS, FPREM1, the two interrupt masks, IRQ13. On an 80287 the first four are SKIP (the chip does not have them).
; Exit code: 0 = all six passed; 1 = a row FAILED; 2 = nothing failed, but rows were skipped or there is no coprocessor; 3 = the run or its log is not complete.
; What this does not show: that the BIOS clears the BUSY latch by itself, and the rest of the arithmetic. NPXTEST does.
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
%ifdef BUG_FPREM                ; RED build: the 8087's FPREM in place of FPREM1
FPREM1_OP equ 0xF8
%else
FPREM1_OP equ 0xF5
%endif

start:  cld
        mov dx, int23h          ; Ctrl-C must not end the run with exit code 0; DOS puts both vectors back at the end
        mov ax, 0x2523
        int 0x21
        mov dx, int24h          ; no "Abort, Retry, Fail?" in an unattended run
        mov ax, 0x2524
        int 0x21
        call newlog
        call mkstamp
        mov si, s_banner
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
        mov ah, [sw + 1]
        and ah, 0x45            ; C3, C2, C0
        cmp ah, 0x45            ; unordered: not two infinities at all (after SAHF alone this looked like "equal", an 80287)
        je .badinf
        cmp ah, 0x40
        jne .is387
        mov si, s_287
        call out
        mov word [n_skip], 4
        jmp speed
.badinf: mov si, s_badinf
        call out
        inc word [n_fail]
        jmp speed
.is387: mov si, s_387
        call out
        ; ---- 3. the 387-only instructions (only on a 387-class core)
        finit
        fldpi
        fdiv qword [six]        ; pi/6
        fsin                    ; 0.5
%ifdef BUG_NAN                  ; RED build: the result is not a number
        fstp st0
        fldz
        fdiv st0, st0
%endif
        mov bx, half
        call nearto
        mov si, s_fsin
        call passfail
        finit
        fldpi
        fdiv qword [three]      ; pi/3
        fcos                    ; 0.5
        mov bx, half
        call nearto
        mov si, s_fcos
        call passfail
        finit
        fldpi
        fdiv qword [six]
        fsincos                 ; st0 = cos(pi/6) = 0.866..., st1 = sin(pi/6) = 0.5
%ifdef BUG_COS                  ; RED build: the cosine is wrong
        fadd st0, st0
%endif
        mov bx, cos30
        call nearto
        push ax
        mov bx, half
        call nearto
        pop bx
        and al, bl              ; both
        mov si, s_fsincos
        call passfail
        finit
        fld qword [two]
        fld qword [seven]
        db 0xD9, FPREM1_OP      ; IEEE remainder of 7 / 2: 7 - 4 * 2 = -1 (the quotient 3.5 goes to the even 4). FPREM gives 7 - 3 * 2 = +1
        fstsw [sw]
        fwait
        mov bx, minus1
        call nearto
        fstp st0
        test byte [sw + 1], 4   ; C2: the reduction is not finished
        jz .pr
        mov al, 0
.pr:    mov si, s_fprem1
        call passfail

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
%ifdef BUG_MASKED               ; RED build: IRQ13 found masked
        or al, 0x20
%endif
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
        ; no FWAIT here: on a PC whose IRQ13 is dead it would hang. 86Box gives the error only at the next instruction that waits for the chip, so this row FAILs
        ; there (seen on 2027-01-01; with an FWAIT it passes there). Judge it on a real PC.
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
        xor al, al
        out 0xF0, al            ; if no interrupt came, BUSY is still latched and the next program to use the chip would hang
        fninit
        mov si, s_maskstate
        call out
        mov al, [mask1]
        call hex8
        mov si, s_slash
        call out
        mov al, [mask2]
        call hex8
        mov si, s_unmasked
        inc word [n_pass]
        test byte [mask2], 0x20
        jnz .ms
        test byte [mask1], 0x04
        jz .mp
.ms:    mov si, s_wasmasked
        dec word [n_pass]
        inc word [n_fail]
.mp:    call out
        mov si, s_irqfail
        cmp byte [hit], 0
        je .miss
        mov si, s_irqnmi
        cmp byte [hit], 1
        jne .miss
        mov si, s_irqpass
        inc word [n_pass]
        call out
        jmp done
.miss:  inc word [n_fail]
        call out
        jmp done

nofpu:  mov si, s_none
        call out
        mov word [n_skip], N_ROWS
done:   mov si, s_result
        call out
        mov ax, [n_pass]
        xor dx, dx
        call pdec32
        mov si, s_rp
        call out
        mov ax, [n_fail]
        xor dx, dx
        call pdec32
        mov si, s_rf
        call out
        mov ax, [n_skip]
        xor dx, dx
        call pdec32
        mov si, s_rs
        call out
        call flush
        mov cl, '1'
        cmp word [n_fail], 0
        jne .ec
        mov cl, '3'
        mov ax, [n_pass]
        add ax, [n_skip]
        cmp ax, N_ROWS
        jne .ec
        cmp byte [log_st], 1
        je .ec
        mov cl, '2'
        cmp word [n_skip], 0
        jne .ec
        mov cl, '0'
.ec:    mov [s_xc], cl
        mov si, s_end
        call out
        call flush
        cmp byte [log_st], 1
        jne .x
        mov si, s_logbad        ; the log is not the whole run: never exit code 0 or 2
        call out
        cmp byte [s_xc], '1'
        je .x
        mov byte [s_xc], '3'
.x:     mov al, [s_xc]
        sub al, '0'
        mov ah, 0x4C
        int 0x21

int23h: cld
        push cs
        pop ds
        sti
        mov si, s_abort
        call out
        call flush
        mov ax, 0x4C03
        int 0x21
int24h: mov al, 3
        iret

int02:  push ax                 ; reached through the BIOS INT 75h handler
        in al, 0x61             ; a memory or card parity NMI comes here too: that is not the coprocessor
        test al, 0xC0
        mov al, 1
        jz .n
        inc ax
.n:     mov [cs:hit], al
        xor al, al
        out 0xF0, al            ; this program clears BUSY itself, so that a BIOS that does not cannot hang it (NPXTEST shows what the BIOS does)
        fnclex
        pop ax
        iret

nearto:                         ; ST0 vs the double at BX within eps -> AL = 1 pass, 0 fail; pops ST0. Only "below" passes: a NaN or an empty register answers
        fsub qword [bx]         ; "unordered" (C3, C2 and C0 all set), which SAHF and JB took for "below"
        fabs
        fcomp qword [eps]
        fstsw [swn]
        fwait
        mov ah, [swn + 1]
        and ah, 0x45
        mov al, 1
        cmp ah, 0x01
        je .r
        mov al, 0
.r:     ret
passfail:                       ; SI = label, AL = 1 pass
        push ax
        call out
        pop ax
        mov si, s_pass
        cmp al, 1
        jne .f
        inc word [n_pass]
        jmp out
.f:     inc word [n_fail]
        mov si, s_fail
        jmp out

out:    lodsb                   ; print ASCIIZ at SI and copy it to the log buffer
        or al, al
        jz .e
        mov dl, al
        mov di, [lp]
        mov [di], dl
        inc di
        mov [lp], di
        cmp di, logend
        jb .p
        push dx
        call flush
        pop dx
.p:     mov ah, 2
        int 0x21
        jmp out
.e:     ret
hex8:   aam 16
        add ax, 0x3030
        cmp al, '9'
        jbe .l
        add al, 7
.l:     cmp ah, '9'
        jbe .h
        add ah, 7
.h:     xchg al, ah
        mov [numbuf], ax
        mov byte [numbuf + 2], 0
        mov si, numbuf
        jmp out
mkstamp:                        ; the DOS date and time into the START and END lines
        mov di, s_st1
        mov ah, 0x2A
        int 0x21
        push dx
        mov ax, cx
        mov bl, 100
        div bl
        push ax
        call .p2
        pop ax
        mov al, ah
        call .p2
        pop dx
        inc di
        mov al, dh
        call .p2
        inc di
        mov al, dl
        call .p2
        inc di
        mov ah, 0x2C
        int 0x21
        mov al, ch
        call .p2
        inc di
        mov al, cl
        call .p2
        inc di
        mov al, dh
        call .p2
        mov si, s_st1
        mov di, s_st2
        mov cx, 19
        push ds
        pop es
        rep movsb
        ret
.p2:    aam
        add ax, 0x3030
        xchg al, ah
        mov [di], ax
        add di, 2
        ret
newlog: mov ah, 0x19            ; a new log, and never one on a floppy
        int 0x21
        mov byte [log_st], 2
        cmp al, 2
        jb .x
        mov byte [log_st], 1
        mov dx, s_logname
        xor cx, cx
        mov ah, 0x3C
        int 0x21
        jc .x
        mov bx, ax
        mov ah, 0x3E
        int 0x21
        jc .x
        mov byte [log_st], 0
.x:     ret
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
flush:  mov cx, [lp]            ; append the log buffer to FPUID.LOG. A failure sets log_st = 1; the text then stays on the screen only
        sub cx, logbuf
        jz .x
        cmp byte [log_st], 0
        jne .drop
        mov dx, s_logname
        mov ax, 0x3D01
        int 0x21
        jc .err
        mov bx, ax
        mov ax, 0x4202
        xor cx, cx
        xor dx, dx
        int 0x21
        jc .errc
        mov cx, [lp]
        sub cx, logbuf
        mov dx, logbuf
        mov ah, 0x40
        int 0x21
        jc .errc
        cmp ax, cx              ; a full disk: fewer bytes, no CF
        jne .errc
        mov ah, 0x3E
        int 0x21
        jnc .drop
        jmp short .err
.errc:  mov ah, 0x3E
        int 0x21
.err:   mov byte [log_st], 1
.drop:  mov word [lp], logbuf
.x:     ret

N_ROWS  equ 6
half    dq 0.5
two     dq 2.0
three   dq 3.0
six     dq 6.0
seven   dq 7.0
minus1  dq -1.0
cos30   dq 0.86602540378443865
eps     dq 1.0e-9
cw_zm   dw 0x037B               ; all exceptions masked except zero-divide (bit 2 clear)
sw      dw 0
swn     dw 0
cw      dw 0
n_pass  dw 0
n_fail  dw 0
n_skip  dw 0
log_st  db 0                    ; 0 = the log is good, 1 = it could not be written, 2 = none (floppy)
hit     db 0
mask1   db 0
mask2   db 0
old02   dd 0
lp      dw logbuf
s_logname db 'FPUID.LOG', 0
s_banner db 13, 10, 'FPUID - Atlas 286 coprocessor test', 13, 10, 'START OF RUN '
s_st1   db '0000-00-00 00:00:00', 13, 10, 0
s_end   db 'END OF RUN '
s_st2   db '0000-00-00 00:00:00, exit code '
s_xc    db '3', 13, 10, 0
s_result db 'RESULT: ', 0
s_rp    db ' passed, ', 0
s_rf    db ' failed, ', 0
s_rs    db ' skipped (not tested)', 13, 10, 0
s_logbad db 'LOG ERROR: FPUID.LOG could not be written. An FPUID.LOG on this disk is old or ends too early: do not use it. Exit code 3, or 1 if a row failed.', 13, 10, 0
s_abort db 13, 10, 'STOPPED by Ctrl-C: this run is not complete. Exit code 3', 13, 10, 0
s_badinf db 'FAIL  infinity test: 1/0 did not give an infinity; the four 387-only rows were not run', 13, 10, 0
s_present db 'Coprocessor: present (FNINIT/FNSTSW/FNSTCW)', 13, 10, 0
s_none  db 'Coprocessor: NONE found.', 13, 10, 0
s_287   db 'Infinity test: projective (+inf = -inf) -> original 80287 (or 8087-class)', 13, 10
        db 'SKIP  FSIN, FCOS, FSINCOS, FPREM1: this chip does not have them', 13, 10, 0
s_387   db 'Infinity test: affine (+inf <> -inf) -> 387-class core (80287XL, or a 387)', 13, 10, 0
s_fsin  db '  FSIN    (387-only) sin(pi/6) = 0.5 : ', 0
s_fcos  db '  FCOS    (387-only) cos(pi/3) = 0.5 : ', 0
s_fsincos db '  FSINCOS (387-only) sin(pi/6) = 0.5, cos(pi/6) = 0.866 : ', 0
s_fprem1 db '  FPREM1  (387-only) rem(7,2)  = -1  : ', 0
s_pass  db 'PASS', 13, 10, 0
s_fail  db 'FAIL', 13, 10, 0
s_speed db 'Speed: FLD + FSQRT + FMUL + FSTP loops in 18 ticks (about 1 s): ', 0
s_persec db 13, 10, 0
s_attempt db 'ATTEMPT IRQ13: unmasked divide-by-zero -> ERROR# -> IRQ13 -> BIOS INT 75h -> INT 02h', 13, 10, 0
s_maskstate db '  interrupt masks as found, master/slave: ', 0
s_slash db '/', 0
s_unmasked db ' : PASS, IRQ2 and IRQ13 are open', 13, 10, 0
s_wasmasked db ' : FAIL, IRQ2 or IRQ13 is MASKED (opened for the next test, then put back)', 13, 10, 0
s_irqpass db 'PASS  IRQ13: the error reached INT 02h through the BIOS (BUSY was cleared by this program; NPXTEST shows that the BIOS clears it)', 13, 10, 0
s_irqfail db 'FAIL  IRQ13: no INT 02h within 6 ticks', 13, 10, 0
s_irqnmi db 'FAIL  IRQ13: INT 02h came with a parity or card error in port 61h, not from the coprocessor', 13, 10, 0
numbuf  times 12 db 0
logbuf  times 1500 db 0
logend:
