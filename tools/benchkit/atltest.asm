; SPDX-License-Identifier: MIT
; ATLTEST.COM - Atlas 286 bench test for a real AT-class machine under plain MS-DOS. Own code (D2). Build: nasm -f bin atltest.asm -o ATLTEST.COM
; Prints PASS / FAIL / SKIP (with reason) for 18 rows, T1-T11 and T13-T19 (T12, Ctrl-Alt-Del, is done by hand), and writes the same text to ATLTEST.LOG on the current drive.
; Usage: ATLTEST [/R] [/K]   /R = skip the three real CPU-reset tests (05h, 09h, 0Ah). Without /R they run after a warning and a 5 s countdown (ESC skips them).
;                            /K = no keyboard is plugged in: skip T18.
; Exit code: 0 = every row ran and passed; 1 = a row FAILED; 2 = nothing failed, but a row was SKIPped; 3 = the run or its log is not complete (Ctrl-C, log not written), or a
; wrong switch and nothing ran. A SKIP is never counted as a pass.
; The text starts with START OF RUN <date time> and ends with END OF RUN <the same date time>. Without that last line the run did not finish.
; The log is made new by every run. It is flushed after every row, and before every test that resets the CPU, so a machine that cold-boots or hangs leaves "ATTEMPT" as the last
; line = FAIL. If the current drive is a floppy no log is written: nothing in this program writes to a floppy or moves one.
; Tolerates HIMEM.SYS: when HIMEM is loaded the tests that would fight it (88h size, 87h moves, A20 toggling, all resets) are SKIPped and say so.
; Writes: ATLTEST.LOG; 1 KB at 101000h and at the top of extended memory (T2); the clock (T15: 5 s ahead and back, one other day and back). The hard disk is only read (T19).
; The timer (ports 40h-43h) is not touched.
        cpu 286
        bits 16
        org 0x100
LOGSZ   equ 6000
N_ROWS  equ 18                          ; T1-T11, T13-T19
start:
        cld
        mov dx, int23h                  ; Ctrl-C (or a stray 03h on a serial console) must not end the run with exit code 0
        mov ax, 0x2523                  ; DOS puts this vector and the next one back from the PSP when the program ends
        int 0x21
        mov dx, int24h                  ; no "Abort, Retry, Fail?" in an unattended run
        mov ax, 0x2524
        int 0x21
        mov si, 0x81                    ; command tail
.cl:    lodsb
        cmp al, 13
        je .cd
        cmp al, ' '
        je .cl
        cmp al, 9
        je .cl
        cmp al, '/'
        jne .usage
        lodsb
        or al, 0x20
        cmp al, 'r'
        jne .k
        mov byte [skipreset], 1
        jmp .cl
.k:     cmp al, 'k'
        jne .usage
        mov byte [nokbd], 1
        jmp .cl
.usage: mov dx, s_usage
        mov ah, 9
        int 0x21
        mov ax, 0x4C03
        int 0x21
.cd:    mov ah, 0x19                    ; the log: never on a floppy (drive 0 or 1)
        int 0x21
        cmp al, 2
        jae .hd
        mov byte [log_st], 2
        jmp short .logd
.hd:    mov dx, s_logname               ; fresh log
        xor cx, cx
        mov ah, 0x3C
        int 0x21
        jc .lbad
        mov bx, ax
        mov ah, 0x3E
        int 0x21
        jnc .logd
.lbad:  mov byte [log_st], 1
.logd:  call mkstamp
        mov si, s_banner
        call puts
        mov si, s_start
        call puts
        mov si, stamp
        call puts
        call crlf
        mov si, s_lognone
        cmp byte [log_st], 2
        je .lmsg
        mov si, s_logbad
        cmp byte [log_st], 1
        jne .lok
.lmsg:  call puts
.lok:   mov ah, 0x30
        int 0x21
        push ax
        mov si, s_dos
        call puts
        pop ax
        push ax
        xor ah, ah
        call pdec
        mov al, '.'
        call putc
        pop ax
        mov al, ah
        xor ah, ah
        call pdec
        call crlf
        mov ax, 0x4300                  ; XMS driver (HIMEM) installed?
        int 0x2F
        mov byte [himem], 0
        cmp al, 0x80
        jne .nh
        mov byte [himem], 1
        mov si, s_himem
        call puts
.nh:    call find_atlas
%macro ROW 1                            ; one test; its line is on disk before the next one starts
        call %1
        call flush_log
%endmacro
        ROW t_88
        ROW t_87
        ROW t_a20
        ROW t_sysflag
        ROW t_equip
        ROW t_287
        ROW t_lpt
        ROW t_c0
        ROW t_vid               ; M9d: T13-T16, before the reset tests
        ROW t_led               ; M9e: T18, keyboard LED update
        ROW t_bda
%ifndef BUG_ROW_LOST                    ; RED build: a row that never reports
        ROW t_clock
%endif
        ROW t_disk              ; T19, runs of sectors against single sectors (read only)
        ROW t_extinit
        ROW t_resets
        ROW t_blk               ; M9d2: T17, the private block after the shutdown resumes
        call t_ctrlaltdel
        call summary
        call flush_log
        mov ax, [n_pass]                ; the exit code. A row that printed nothing must show: the three counts have to add up to N_ROWS
        add ax, [n_fail]
        add ax, [n_skip]
        mov [n_rows], ax
        mov cl, 1
        mov si, e_1
        cmp word [n_fail], 0
        jne .ec
        mov cl, 3
        mov si, e_3
        cmp ax, N_ROWS
        jne .ec
        cmp byte [log_st], 1
        je .ec
        mov cl, 2
        mov si, e_2
        cmp word [n_skip], 0
        jne .ec
        mov cl, 0
        mov si, e_0
.ec:    mov [xcode], cl
        push si
        mov si, s_end
        call puts
        mov si, stamp
        call puts
        mov al, ':'
        call putc
        mov al, ' '
        call putc
        mov ax, [n_rows]
        call pdec
        mov si, s_of
        call puts
        mov ax, N_ROWS
        call pdec
        mov si, s_rows
        call puts
        mov al, [xcode]
        xor ah, ah
        call pdec
        pop si
        call puts
        call flush_log
        cmp byte [log_st], 1
        jne .x
        mov si, s_logbad                ; the log is not the whole run: said on the screen, and never exit code 0 or 2
        call puts
        cmp byte [xcode], 1
        je .x
        mov byte [xcode], 3
.x:     mov al, [xcode]
        mov ah, 0x4C
        int 0x21

int23h: cld                             ; DOS calls this only from its own functions, and no test calls DOS with A20, the clock or a vector changed
        push cs
        pop ds
        sti
        mov si, s_abort
        call puts
        call flush_log
        mov ax, 0x4C03
        int 0x21
int24h: mov al, 3                       ; fail the call: the program sees CF
        iret
mkstamp:                                ; stamp = the DOS date and time at the start
        mov di, stamp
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
.p2:    aam
        add ax, 0x3030
        xchg al, ah
        mov [di], ax
        add di, 2
        ret
dl_set:                                 ; AX = a time limit in timer ticks
        mov [dl_left], ax
        mov word [dl_spin], 0
        push es
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        mov [dl_last], ax
        pop es
        ret
dl_chk:                                 ; CF = the time is up. Keeps the registers; any DS. 65,536 looks at a tick that stands still count as a tick, so a dead timer is no hang
        push ax
        push es
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        cmp ax, [cs:dl_last]
        jne .t
        inc word [cs:dl_spin]
        jnz .ok
.t:     mov [cs:dl_last], ax
        mov word [cs:dl_spin], 0
        dec word [cs:dl_left]
        jnz .ok
        stc
        jmp short .x
.ok:    clc
.x:     pop es
        pop ax
        ret
attempt:                                ; SI = the test's name: "ATTEMPT name" is on disk before the test touches anything that could stop the machine. Keeps SI
        push si
        mov si, s_attempt
        call puts
        pop si
        push si
        call puts
        call crlf
        call flush_log
        pop si
        ret

; ----------------------------------------------------------------------------------------- output
putc:   push ax
        push bx
        push dx
        mov bx, [logp]
        mov [bx], al
        inc bx
        mov [logp], bx
        cmp bx, logbuf + LOGSZ
        jb .ok
        push ax
        call flush_log
        pop ax
.ok:    mov dl, al
        mov ah, 2
        int 0x21
        pop dx
        pop bx
        pop ax
        ret
puts:   lodsb
        test al, al
        jz .e
        call putc
        jmp puts
.e:     ret
crlf:   mov al, 13
        call putc
        mov al, 10
        jmp putc
pdec:   push ax                         ; AX unsigned decimal
        push bx
        push cx
        push dx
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
        pop dx
        pop cx
        pop bx
        pop ax
        ret
phex8:  push ax
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp putc
phex16: push ax
        mov al, ah
        call phex8
        pop ax
        jmp phex8
flush_log:                              ; append logbuf to ATLTEST.LOG, close it (so a reset cannot lose it). A failure sets log_st = 1 and the text stays on the screen only
        pusha
        mov cx, [logp]
        sub cx, logbuf
        jz .done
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
        mov cx, [logp]
        sub cx, logbuf
        mov dx, logbuf
        mov ah, 0x40
        int 0x21
        jc .errc
        cmp ax, cx                      ; a full disk: fewer bytes, no CF
        jne .errc
        mov ah, 0x3E
        int 0x21
        jnc .drop
        jmp short .err
.errc:  mov ah, 0x3E
        int 0x21
.err:   mov byte [log_st], 1
.drop:  mov word [logp], logbuf         ; always: a log that cannot be written must not run over the end of the buffer
.done:  popa
        ret
; verdict heads: SI = test name; prints "PASS  name: " etc; caller prints the detail then crlf
head_pass: inc word [n_pass]
        push si
        mov si, s_pass
        jmp short head
head_fail: inc word [n_fail]
        push si
        mov si, s_fail
        jmp short head
head_skip: inc word [n_skip]
        push si
        mov si, s_skip
head:   call puts
        pop si
        call puts
        mov al, ':'
        call putc
        mov al, ' '
        jmp putc
summary:
        call crlf
        mov si, s_sum
        call puts
        mov ax, [n_pass]
        call pdec
        mov si, s_sump
        call puts
        mov ax, [n_fail]
        call pdec
        mov si, s_sumf
        call puts
        mov ax, [n_skip]
        call pdec
        mov si, s_sums
        call puts
        ret

; ----------------------------------------------------------------------------------------- helpers
find_atlas:                             ; sets atlas = 1 if "Atlas 286 B" (or "Atlas 286 (", before 0.91) is in the F000 segment; prints the banner line
        push es
        mov ax, 0xF000
        mov es, ax
        xor di, di
        mov byte [atlas], 0
.s:     mov si, s_atlasid
        mov cx, 10
        push di
        repe cmpsb
        mov al, [es:di]
        pop di
        jne .n
        cmp al, 'B'
        je .f
        cmp al, '('
        je .f
.n:     inc di
        cmp di, 0xFF00
        jb .s
        pop es
        mov si, s_noatlas
        jmp puts
.f:     mov byte [atlas], 1
        mov si, s_atlasbios
        call puts
.p:     mov al, [es:di]
        inc di
        cmp al, 32
        jb .e
        call putc
        jmp .p
.e:     call crlf
        pop es
        ret
a20open:                                ; AL = 1 if A20 is open (wraparound test, two patterns), 0 if closed. Interrupts off inside.
        pushf
        cli
        push ds
        push es
        push si
        xor ax, ax
        mov ds, ax
        dec ax
        mov es, ax
        mov si, [0]
        mov al, 0
        mov word [0], 0xA5A5
        mov word [cs:a20flt], 0x5A5A    ; with no memory at 1 MB the read floats: the last word on the bus must not be the one looked for
        cmp word [es:0x10], 0xA5A5
        jne .open
        mov word [0], 0x5A5A
        mov word [cs:a20flt], 0xA5A5
        cmp word [es:0x10], 0x5A5A
        jne .open
        jmp short .done
.open:  mov al, 1
.done:  mov [0], si
        pop si
        pop es
        pop ds
        popf
        ret
cmos_rd:                                ; AL = index -> AL (NMI left masked, then index 0Dh restored with NMI on)
        or al, 0x80
        out 0x70, al
        jmp short $+2
        in al, 0x71
        push ax
        mov al, 0x0D
        out 0x70, al
        pop ax
        ret
setdesc:                                ; DI = descriptor, DX:AX = 24-bit base, CX = limit
        mov [di], cx
        mov [di + 2], ax
        mov [di + 4], dl
        mov byte [di + 5], 0x93
        mov word [di + 6], 0
        ret
lin:                                    ; BX = offset in this segment -> DX:AX linear
        mov ax, cs
        mov dx, ax
        shl ax, 4
        shr dx, 12
        add ax, bx
        adc dx, 0
        ret
mv87:                                   ; move 1 KB: source linear in [srcl], dest linear in [dstl] (dwords); returns AH (0 = good)
        push es
        push si
        push di
        push bx
        push cx
        push dx
        mov ax, cs
        mov es, ax
        mov di, gdt87
        mov cx, 24
        xor ax, ax
        push di
.z:     stosw
        loop .z
        pop di
        mov cx, 0xFFFF
        mov ax, gdt87
        mov bx, ax
        mov dx, cs
        mov ax, dx
        shl ax, 4
        shr dx, 12
        add ax, bx
        adc dx, 0
        mov di, gdt87 + 8
        mov cx, 47
        call setdesc
        mov di, gdt87 + 16
        mov ax, [srcl]
        mov dx, [srcl + 2]
        mov cx, 1023
        call setdesc
        mov di, gdt87 + 24
        mov ax, [dstl]
        mov dx, [dstl + 2]
        mov cx, 1023
        call setdesc
        mov si, gdt87
        mov cx, 512
        mov ah, 0x87
        clc
        int 0x15
        jnc .ok                         ; CF with AH = 0 is an error too
        or ah, ah
        jnz .ok
        mov ah, 0xFF
.ok:
        pop dx
        pop cx
        pop bx
        pop di
        pop si
        pop es
        ret
fillpat:                                ; fill buf_a with a word pattern derived from AX seed
        push es
        mov bx, cs
        mov es, bx
        mov di, buf_a
        mov cx, 512
.f:     mov [di], ax
        add di, 2
        add ax, 0x9E37
        loop .f
        pop es
        ret
cmpbuf:                                 ; ZF = buf_a equals buf_b
        push es
        push si
        push di
        mov ax, cs
        mov es, ax
        mov si, buf_a
        mov di, buf_b
        mov cx, 512
        repe cmpsw
        pop di
        pop si
        pop es
        ret
clrb:   push es                         ; buf_b = EEEEh
        mov ax, cs
        mov es, ax
        mov di, buf_b
        mov cx, 512
        mov ax, 0xEEEE
        rep stosw
        pop es
        ret

; ----------------------------------------------------------------------------------------- tests
t_88:   mov si, n_88
        cmp byte [himem], 1
        jne .call
        call head_skip
        mov si, r_himem88
        call puts
        mov word [ext_kb], 0
        jmp crlf
.call:  mov ah, 0x88
        int 0x15
        mov [ext_kb], ax
        jc .cf
        mov al, 0x18
        call cmos_rd
        mov ah, al
        push ax
        mov al, 0x17
        call cmos_rd
        pop bx
        mov ah, bh
        mov [cmos_kb], ax
        mov ax, [ext_kb]
        cmp ax, [cmos_kb]
        mov si, n_88
        jne .bad
        call head_pass
        jmp short .pr
.bad:   call head_fail
.pr:    mov ax, [ext_kb]
        call pdec
        mov si, s_kbcmos
        call puts
        mov ax, [cmos_kb]
        call pdec
        mov si, s_kb
        call puts
        mov ax, [ext_kb]
        cmp ax, [cmos_kb]
        je .x
        mov si, s_mismatch
        call puts
.x:     jmp crlf
.cf:    mov word [ext_kb], 0
        mov si, n_88
        call head_fail
        mov si, s_cf
        call puts
        jmp crlf

t_87:   mov si, n_87
        cmp byte [himem], 1
        jne .h
        call head_skip
        mov si, r_himem87
        call puts
        jmp crlf
.h:     cmp word [ext_kb], 0
        jne .go
        call head_skip
        mov si, r_noext
        call puts
        jmp crlf
.go:    call attempt                    ; every 87h call is a real CPU reset
        mov word [t87_bad], 0
        mov bx, buf_a
        call lin
        ; (buf_a linear for the source/destination of the two directions)
        mov [bufal], ax
        mov [bufal + 2], dx
        mov bx, buf_b
        call lin
        mov [bufbl], ax
        mov [bufbl + 2], dx
        ; A: 101000h
        mov word [xl], 0x1000
        mov word [xl + 2], 0x10
        mov bx, 0
        call .one
        ; B: top of extended memory - 1 KB
        mov ax, [ext_kb]
        mov bx, 1024
        mul bx                          ; DX:AX = bytes
        add dx, 0x10
        sub ax, 1024
        sbb dx, 0
        mov [xl], ax
        mov [xl + 2], dx
        mov bx, 1
        call .one
        mov si, n_87
        cmp word [t87_bad], 0
        jne .f
        call head_pass
        mov si, s_87ok
        call puts
        jmp crlf
.f:     call head_fail
        mov si, s_87bad
        call puts
        mov ax, [t87_bad]
        call phex16
        jmp crlf
.one:                                   ; BX = which (bit set in t87_bad on failure: 1 = 101000h, 2 = top)
        push bx
        mov ax, 0x1357
        add ax, bx
        call fillpat
        call clrb
        mov ax, [bufal]
        mov [srcl], ax
        mov ax, [bufal + 2]
        mov [srcl + 2], ax
        mov ax, [xl]
        mov [dstl], ax
        mov ax, [xl + 2]
        mov [dstl + 2], ax
        call mv87
        or ah, ah
        jnz .e1
        mov ax, [xl]                    ; back
        mov [srcl], ax
        mov ax, [xl + 2]
        mov [srcl + 2], ax
        mov ax, [bufbl]
        mov [dstl], ax
        mov ax, [bufbl + 2]
        mov [dstl + 2], ax
        call mv87
        or ah, ah
        jnz .e1
        call cmpbuf
        je .o1
.e1:    pop bx
        mov ax, 1
        or bx, bx
        jz .s
        mov ax, 2
.s:     or [t87_bad], ax
        ret
.o1:    pop bx
        ret

t_a20:  mov si, n_a20
        cmp byte [himem], 1
        jne .h
        call head_skip
        mov si, r_himemA
        call puts
        jmp crlf
.h:     mov ax, 0x2403                  ; supported?
        int 0x15
        jc .ns
        or ah, ah
        jnz .ns
        mov si, n_a20
        call attempt
        call a20open
        mov [a20init], al
        xor si, si
        mov word [a20bad], 0
        mov word [a20first], 0
        mov di, 1000
.l:     mov ax, 0x2401
        int 0x15
        jc .b1
        or ah, ah
        jnz .b1
        call a20open
        test al, al
        jz .b1
        mov ax, 0x2402
        int 0x15
        jc .b1
        or ah, ah
        jnz .b1
        cmp al, 1
        jne .b1
        mov ax, 0x2400
        int 0x15
        jc .b2
        or ah, ah
        jnz .b2
        call a20open
        test al, al
        jnz .b2
        mov ax, 0x2402
        int 0x15
        jc .b2
        or ah, ah
        jnz .b2
        test al, al
        jnz .b2
        jmp short .nx
.b1:    mov bx, 1
        jmp short .bad
.b2:    mov bx, 2
.bad:   inc word [a20bad]
        cmp word [a20first], 0
        jne .nx
        mov ax, 1000
        sub ax, di
        inc ax
        mov [a20first], ax
        mov [a20why], bx
.nx:    dec di
        jnz .l
        cmp byte [a20init], 1           ; put the gate back the way it was
        jne .c
        mov ax, 0x2401
        int 0x15
        jmp short .rep
.c:     mov ax, 0x2400
        int 0x15
.rep:   mov si, n_a20
        cmp word [a20bad], 0
        jne .f
        call head_pass
        mov si, s_a20ok
        call puts
        jmp crlf
.f:     call head_fail
        mov ax, [a20bad]
        call pdec
        mov si, s_a20bad
        call puts
        mov ax, [a20first]
        call pdec
        mov si, s_a20why
        call puts
        mov ax, [a20why]
        call pdec
        mov al, ')'
        call putc
        jmp crlf
.ns:    mov si, n_a20
        cmp byte [atlas], 1             ; every Atlas ROM has 2403h: here it is a fault, not a reason to skip
        jne .ns1
        call head_fail
        mov si, r_no2403
        call puts
        jmp crlf
.ns1:   call head_skip
        mov si, r_no2403
        call puts
        jmp crlf

t_sysflag:
        mov si, n_sf
        in al, 0x64
        mov [sf64], al
        test al, 4
        jz .clr
        mov byte [sf_bad], 0
        jmp short .rec
.clr:   mov byte [sf_bad], 1
.rec:   cmp byte [atlas], 1
        jne .noat
        call find_priv          ; M9d2: SYSF_REC lives in the Atlas private block (top 1 KB of conventional memory, src/core/priv.inc), offset 50h; nothing in the BDA
        xor al, al
        mov bx, [priv_seg]
        test bx, bx
        jz .nb
        push ds
        mov ds, bx
        mov al, [0x50]
        pop ds
.nb:    mov [sf_rec], al
        cmp al, 2
        jne .nr
        mov byte [sf_bad], 1
.nr:    cmp byte [sf_bad], 0
        jne .f
        call head_pass
        jmp short .pd
.f:     call head_fail
.pd:    call .det
        mov si, s_rec
        call puts
        mov al, [sf_rec]
        mov si, s_rec1
        cmp al, 1
        je .pp
        mov si, s_rec2
        cmp al, 2
        je .pp
        mov si, s_rec0
.pp:    call puts
        jmp crlf
.noat:  cmp byte [sf_bad], 0
        jne .f2
        call head_pass
        jmp short .p2
.f2:    call head_fail
.p2:    call .det
        mov si, s_norec
        call puts
        jmp crlf
.det:   mov si, s_64
        call puts
        mov al, [sf64]
        call phex8
        mov si, s_bit2
        call puts
        test byte [sf64], 4
        mov si, s_set
        jnz .q
        mov si, s_clear
.q:     jmp puts

t_equip:
        mov si, n_eq
        int 0x11
        mov [eqw], ax
        push ds
        mov bx, 0x40
        mov ds, bx
        mov bx, [0x10]
        mov cx, [0x00]
        mov dx, [0x08]
        mov di, 0                       ; counts: serial in DI? keep separately
        xor si, si
        mov [cs:bda_com], cx
        mov cx, [0x02]
        mov [cs:bda_com + 2], cx
        mov cx, [0x04]
        mov [cs:bda_com + 4], cx
        mov cx, [0x06]
        mov [cs:bda_com + 6], cx
        mov cx, [0x08]
        mov [cs:bda_lpt], cx
        mov cx, [0x0A]
        mov [cs:bda_lpt + 2], cx
        mov cx, [0x0C]
        mov [cs:bda_lpt + 4], cx
        pop ds
        mov [bda10], bx
        xor cx, cx                      ; serial ports in BDA
        mov si, bda_com
        mov dx, 4
.c:     cmp word [si], 0
        je .c1
        inc cx
.c1:    add si, 2
        dec dx
        jnz .c
        mov [nbcom], cl
        xor cx, cx
        mov si, bda_lpt
        mov dx, 3
.l:     cmp word [si], 0
        je .l1
        inc cx
.l1:    add si, 2
        dec dx
        jnz .l
        mov [nblpt], cl
        mov ax, [eqw]
        mov bx, ax
        shr bx, 9
        and bx, 7                       ; serial count
        mov cx, ax
        shr cx, 14                      ; parallel count
        mov byte [eq_bad], 0
        cmp ax, [bda10]
        jne .bad
        cmp bl, [nbcom]
        jne .bad
        cmp cl, [nblpt]
        jne .bad
        jmp short .pr
.bad:   mov byte [eq_bad], 1
.pr:    mov si, n_eq
        cmp byte [eq_bad], 0
        jne .f
        call head_pass
        jmp short .d
.f:     call head_fail
.d:     mov si, s_eqw
        call puts
        mov ax, [eqw]
        call phex16
        mov si, s_eqbda
        call puts
        mov ax, [bda10]
        call phex16
        call crlf
        mov si, s_eqfl
        call puts
        mov ax, [eqw]
        test al, 1
        jz .nf
        mov bx, ax
        shr bx, 6
        and bx, 3
        inc bx
        mov ax, bx
        call pdec
        mov si, s_eqfl2
        call puts
        jmp short .fd
.nf:    mov si, s_eqnofl
        call puts
.fd:    mov si, s_eq287
        call puts
        test word [eqw], 2
        mov si, s_yes
        jnz .y
        mov si, s_no
.y:     call puts
        mov si, s_eqvid
        call puts
        mov ax, [eqw]
        shr ax, 4
        and ax, 3
        mov si, v0
        jz .vv
        mov si, v1
        cmp al, 1
        je .vv
        mov si, v2
        cmp al, 2
        je .vv
        mov si, v3
.vv:    call puts
        call crlf
        mov si, s_eqser
        call puts
        mov ax, [eqw]
        shr ax, 9
        and ax, 7
        call pdec
        mov si, s_eqlpt
        call puts
        mov ax, [eqw]
        shr ax, 14
        call pdec
        mov si, s_eqbdac
        call puts
        xor ax, ax
        mov al, [nbcom]
        call pdec
        mov al, '/'
        call putc
        mov al, [nblpt]
        xor ah, ah
        call pdec
        mov al, ')'
        call putc
        jmp crlf

t_287:  mov si, n_287
        mov word [fsw], 0x55AA
        mov word [fcw], 0
        fninit
        mov cx, 100
.w:     loop .w                         ; settle, no WAIT (would hang with no 287)
        fnstsw [fsw]
        cmp word [fsw], 0
        jne .no
        fnstcw [fcw]
        mov ax, [fcw]
        and ax, 0x103F
        cmp ax, 0x003F
        jne .no
        mov byte [fpu], 1
        jmp short .r
.no:    mov byte [fpu], 0
.r:     mov ax, [eqw]
        shr ax, 1
        and al, 1
        cmp al, [fpu]
        mov si, n_287
        jne .bad
        cmp byte [fpu], 1
        je .have
        call head_skip                  ; no chip and INT 11h says so: nothing was tested, and a dead or badly seated chip looks the same. Never a pass
        mov si, s_287n
        call puts
        mov si, s_287sk
        call puts
        jmp crlf
.have:  call head_pass
        jmp short .p
.bad:   call head_fail
.p:     cmp byte [fpu], 1
        mov si, s_287y
        je .q
        mov si, s_287n
.q:     call puts
        cmp byte [fpu], 0
        jne .e
        mov ax, [eqw]
        test al, 2
        jz .e
        mov si, s_287mis
        call puts
        jmp short .e2
.e:     mov ax, [eqw]
        test al, 2
        jnz .e2
        cmp byte [fpu], 1
        jne .e2
        mov si, s_287mis2
        call puts
.e2:    jmp crlf

t_lpt:  xor di, di                      ; number of BDA ports tested
        mov word [lpt_bad], 0
        mov word [lpt_miss], 0
        mov bx, bda_lpt
        mov cx, 3
.l:     mov dx, [bx]
        test dx, dx
        jz .nx
        inc di
        call latch
        je .nx
        inc word [lpt_bad]
.nx:    add bx, 2
        loop .l
        mov si, lptlist                 ; the other way round: a data latch at a standard address that the BIOS data area does not list
        mov bx, lptfnd
        mov cx, 3
.q:     mov dx, [si]
        mov word [bx], 0
        call latch
        jne .qn
        mov [bx], dx
        cmp dx, [bda_lpt]
        je .qn
        cmp dx, [bda_lpt + 2]
        je .qn
        cmp dx, [bda_lpt + 4]
        je .qn
        inc word [lpt_miss]
.qn:    add si, 2
        add bx, 2
        loop .q
        mov si, n_lpt
        cmp word [lpt_bad], 0
        jne .f
        cmp byte [atlas], 1             ; another BIOS may look at fewer ports: shown, not judged
        jne .nj
        cmp word [lpt_miss], 0
        jne .f
.nj:    test di, di
        jnz .p
        call head_skip
        mov si, r_nolpt
        call puts
        jmp short .probe
.p:     call head_pass
        jmp short .pl
.f:     call head_fail
.pl:    mov si, s_lptbda
        call puts
        mov bx, bda_lpt
        call plist
        cmp word [lpt_bad], 0
        je .probe
        mov si, s_lptbad
        call puts
.probe: cmp word [lpt_miss], 0
        je .pr2
        mov si, s_lptmiss
        call puts
.pr2:   call crlf
        mov si, s_lptprobe
        call puts
        mov bx, lptfnd
        call plist
        jmp crlf
plist:  mov cx, 3                       ; BX = three port numbers, 0 = none
.pp:    mov ax, [bx]
        test ax, ax
        jz .pn
        call phex16
        mov al, ' '
        call putc
.pn:    add bx, 2
        loop .pp
        ret
latch:                                  ; ZF = port DX keeps what is written to it. Two patterns, and the opposite one goes over the bus (port 80h) before each read:
        push ax                         ; an empty port gives back the last byte on the bus. Nothing is strobed, and the old byte goes back. Keeps the registers
        in al, dx
        push ax
        mov al, 0xAA
        out dx, al
        mov al, 0x55
        out 0x80, al
        in al, dx
        cmp al, 0xAA
        jne .x
        mov al, 0x55
        out dx, al
        mov al, 0xAA
        out 0x80, al
        in al, dx
        cmp al, 0x55
.x:     pop ax
        out dx, al                      ; (OUT and POP leave the flags alone)
        pop ax
        ret

t_c0:   mov si, n_c0
        push es
        mov ah, 0xC0
        stc
        int 0x15
        jc .bad
        or ah, ah
        jnz .bad
        mov ax, [es:bx]
        cmp ax, 8
        jb .bad
        mov [c0len], ax
        mov al, [es:bx + 2]
        mov [c0m], al
        mov al, [es:bx + 3]
        mov [c0s], al
        mov al, [es:bx + 4]
        mov [c0r], al
        mov al, [es:bx + 5]
        mov [c0f1], al
        mov al, [es:bx + 6]
        mov [c0f2], al
        pop es
        mov si, n_c0
        call head_pass
        mov si, s_c0m
        call puts
        mov al, [c0m]
        call phex8
        mov si, s_c0s
        call puts
        mov al, [c0s]
        call phex8
        mov si, s_c0r
        call puts
        mov al, [c0r]
        call phex8
        mov si, s_c0f
        call puts
        mov al, [c0f1]
        call phex8
        mov al, ' '
        call putc
        mov al, [c0f2]
        call phex8
        mov si, s_c0pic
        call puts
        mov al, [c0f1]
        test al, 0x40
        mov si, s_yes
        jnz .a
        mov si, s_no
.a:     call puts
        mov si, s_c0rtc
        call puts
        test byte [c0f1], 0x20
        mov si, s_yes
        jnz .b
        mov si, s_no
.b:     call puts
        mov si, s_c0kb
        call puts
        test byte [c0f1], 0x10
        mov si, s_yes
        jnz .c
        mov si, s_no
.c:     call puts
        jmp crlf
.bad:   pop es
        mov si, n_c0
        call head_fail
        mov si, s_c0bad
        call puts
        jmp crlf


; ---- M9d T13: video BIOS identity. INT 10h AX=1A00h: AL = 1Ah and BL (active display code) non-zero; 40:A8 (EGA/VGA Video Save Pointer Table) non-zero.
; Iron 2026-10-06 (M9c2): AL=1Ah but BX=0000. No VGA (AL <> 1Ah): SKIP. Prints what the next iron run needs to see: BL BH, 40:A8, 40:8A (DCC index), the INT 10h vector,
; INT 11h bits 5-4, 40:84, 40:87, 40:89. (FORCE_FAIL_T13 build: pretends BX = 0000, to show the test can fail.)
t_vid:  mov ax, 0x1A00
        xor bx, bx
        int 0x10
%ifdef FORCE_FAIL_T13
        xor bx, bx
        mov al, 0x1A
%endif
        mov [vid_al], al
        mov [vid_bx], bx
        push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0xA8]
        mov [cs:vid_a8], ax
        mov ax, [0xAA]
        mov [cs:vid_a8 + 2], ax
        mov al, [0x8A]
        mov [cs:vid_dcc], al
        mov ax, [0x10]
        mov [cs:vid_eq], ax
        mov ax, [0x84]
        mov [cs:vid_84], ax
        mov ax, [0x87]
        mov [cs:vid_87], ax
        mov al, [0x89]
        mov [cs:vid_89], al
        pop ds
        push es
        xor ax, ax
        mov es, ax
        mov ax, [es:0x40]
        mov [vid_v10], ax
        mov ax, [es:0x42]
        mov [vid_v10 + 2], ax
        pop es
        cmp byte [vid_al], 0x1A
        jne .skip
        cmp byte [vid_bx], 0
        je .bad
        mov ax, [vid_a8]
        or ax, [vid_a8 + 2]
        jz .bad
        mov si, n_vid
        call head_pass
        mov si, s_vid_ok
        call puts
        jmp short .det
.bad:   mov si, n_vid
        call head_fail
        mov si, s_vid_bad
        call puts
        jmp short .det
.skip:  mov si, n_vid
        call head_skip
        mov si, s_vid_no
        call puts
.det:   mov si, s_vid_1a
        call puts
        mov al, [vid_al]
        call phex8
        mov si, s_vid_bl
        call puts
        mov al, [vid_bx]
        call phex8
        mov si, s_vid_bh
        call puts
        mov al, [vid_bx + 1]
        call phex8
        mov si, s_vid_a8
        call puts
        mov ax, [vid_a8 + 2]
        call phex16
        mov al, ':'
        call putc
        mov ax, [vid_a8]
        call phex16
        mov si, s_vid_dcc
        call puts
        mov al, [vid_dcc]
        call phex8
        mov si, s_vid_v10
        call puts
        mov ax, [vid_v10 + 2]
        call phex16
        mov al, ':'
        call putc
        mov ax, [vid_v10]
        call phex16
        mov si, s_vid_eq
        call puts
        mov ax, [vid_eq]
        mov cl, 4
        shr ax, cl
        and al, 3
        call phex8
        mov si, s_vid_b84
        call puts
        mov al, [vid_84]
        call phex8
        mov al, ' '
        call putc
        mov al, [vid_87]
        call phex8
        mov al, ' '
        call putc
        mov al, [vid_89]
        call phex8
        call crlf
        cmp byte [atlas], 1             ; M9e (F7): say what is known about WHY, from the Atlas private block (OPT_WD at 55h, OPT_SEG at 56h: POST's option-ROM watchdog record)
        jne .nocause
        cmp byte [vid_bx], 0
        jne .nocause
        call find_priv
        mov bx, [priv_seg]
        test bx, bx
        jz .nocause
        push ds
        mov ds, bx
        mov al, [0x55]
        mov dx, [0x56]
        pop ds
        test al, al
        jz .nowd
        mov [vid_wdseg], dx
        mov si, s_vid_wd1
        call puts
        mov ax, [vid_wdseg]
        call phex16
        mov si, s_vid_wd2
        jmp puts
.nowd:  mov si, s_vid_nowd
        jmp puts
.nocause: ret

; ---- M9e T18 (F6): keyboard LED update. The BIOS-visible route is the AT keyboard protocol itself: set the "LED update in progress" bit (40:97 bit 6) and send EDh to port 60h;
; the BIOS's INT 09h consumes the keyboard's ACK, sends the mask built from the lock state in 40:17 (Scroll bit 4 -> bit 0, Num bit 5 -> bit 1, Caps bit 6 -> bit 2), consumes the
; second ACK and leaves 40:97 bits 0-2 = the mask with bits 6 and 7 clear. PASS = within about 3 s the update ends, no error bit, bits 0-2 = what 40:17 says. FAIL = the keyboard
; never answered, an error bit, or a mismatch. (FORCE_FAIL_T18 build: expects bit 0 inverted.) Does not change any lock state, so the LEDs show what they showed.
t_led:  cmp byte [nokbd], 1
        jne .go
        mov si, n_led
        call head_skip
        mov si, r_nokbd
        call puts
        jmp crlf
.go:    push ds
        mov ax, 0x40
        mov ds, ax
        mov al, [0x17]
        mov cl, 4
        shr al, cl
        and al, 7
%ifdef FORCE_FAIL_T18
        xor al, 1
%endif
        mov [cs:led_want], al
        mov al, [0x97]
        mov [cs:led_before], al
        cli
        and byte [0x97], 0x07           ; clear a stale error bit
        or byte [0x97], 0x40            ; update in progress: INT 09h now treats the next FAh as the ACK of EDh
        xor cx, cx
.w1:    in al, 0x64
        test al, 2
        loopnz .w1
        mov al, 0xED
        out 0x60, al
        sti
        push ds
        push cs
        pop ds
        mov ax, 55                      ; about 3 s
        call dl_set
        pop ds
.w2:    test byte [0x97], 0x40
        jz .done
        call dl_chk
        jnc .w2
.done:  mov al, [0x97]
        mov [cs:led_after], al
        test al, 0x40                   ; nobody answered: do not leave the "in progress" bit for the next interrupt
        jz .ud
        and byte [0x97], 0x07
.ud:
        pop ds
        mov si, n_led
        mov al, [led_after]
        test al, 0xC0
        jnz .bad
        and al, 7
        cmp al, [led_want]
        jne .bad
        call head_pass
        mov si, s_led_ok
        jmp short .det
.bad:   call head_fail
        mov si, s_led_bad
.det:   call puts
        mov si, s_led_1
        call puts
        mov al, [led_before]
        call phex8
        mov si, s_led_2
        call puts
        mov al, [led_after]
        call phex8
        mov si, s_led_3
        call puts
        mov al, [led_want]
        call phex8
        jmp crlf

; ---- M9d2 T14: no Atlas-private data in the BDA, no EBDA, the private block (D18). Contract on an Atlas BIOS: the private block (signature 'ATLP' + complement at its offset 0,
; length 0400h at 8) sits in the top KB of conventional memory (found by scanning 639 KB down to 512 KB, so it does not depend on 40:13); INT 12h = 40:13 <= the block's KB
; (= measured base - 1 KB unless a driver lowered it further); 40:0E (EBDA segment / LPT4) = 0; every byte of 40:A1-FF is zero except the video BIOS's own Save Pointer 40:A8-AB;
; the block's POST scratch (100h-13Fh) is zero (POST cleared it before the boot). On another BIOS only INT 12h = 40:13 and the EBDA consistency are judged.
; (FORCE_FAIL_T14 build: pretends a stray byte at 40:B0.)
find_priv:                              ; sets [priv_seg] = block segment (0 = none), [priv_k] = its KB position
        mov word [priv_seg], 0
        mov bx, 639
.n:     mov ax, bx
        mov cl, 6
        shl ax, cl
        mov es, ax
        cmp word [es:0], 0x5441
        jne .nx
        cmp word [es:2], 0x504C
        jne .nx
        cmp word [es:4], 0xABBE
        jne .nx
        cmp word [es:6], 0xAFB3
        jne .nx
        cmp word [es:8], 0x400
        jne .nx
        mov [priv_seg], ax
        mov [priv_k], bx
        ret
.nx:    dec bx
        cmp bx, 512
        jae .n
        ret
t_bda:  int 0x12
        mov [bda_12], ax
        call find_priv
        cmp byte [atlas], 1             ; T17 sentinel: eight bytes in the block's reserved zone (offset 3F0h; the BIOS never uses 140h-3FFh)
        jne .nosent
        mov ax, [priv_seg]
        test ax, ax
        jz .nosent
        push es
        mov es, ax
        mov di, 0x3F0
        mov si, s_sentinel
        mov cx, 4
        cld
        rep movsw
        pop es
.nosent:
        push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x13]
        mov [cs:bda_13], ax
        mov ax, [0x0E]
        mov [cs:bda_0e], ax
        xor bx, bx                      ; BL = nonzero bytes in 40:A1-FF outside the video Save Pointer 40:A8-AB
        mov si, 0xA1
        mov cx, 0x5F
.i:     cmp si, 0xA8
        jb .c
        cmp si, 0xAB
        jbe .i2
.c:     cmp byte [si], 0
        je .i2
        inc bl
.i2:    inc si
        loop .i
        pop ds
        mov [bda_ica], bl
        xor bl, bl                      ; BL = nonzero bytes in the block's POST scratch 100h-13Fh
        mov ax, [priv_seg]
        test ax, ax
        jz .noscr
        push ds
        mov ds, ax
        mov si, 0x100
        mov cx, 0x40
.s:     cmp byte [si], 0
        je .s2
        inc bl
.s2:    inc si
        loop .s
        pop ds
.noscr: mov [bda_a1], bl
%ifdef FORCE_FAIL_T14
        mov byte [bda_ica], 1
%endif
        mov ax, [bda_12]
        cmp ax, [bda_13]
        jne .bad
        cmp word [bda_0e], 0
        je .noebda
        cmp word [bda_12], 640          ; an EBDA is present: INT 12h must be smaller than 640 KB
        jae .bad
.noebda: cmp byte [atlas], 1
        jne .ok
        cmp word [bda_0e], 0            ; Atlas publishes no EBDA (40:0E is LPT4)
        jne .bad
        cmp word [priv_seg], 0          ; the block must exist
        je .bad
        mov ax, [bda_12]
        cmp ax, [priv_k]                ; INT 12h must not include the block
        ja .bad
        cmp byte [bda_ica], 0
        jne .bad
        cmp byte [bda_a1], 0
        jne .bad
.ok:    mov si, n_bda
        call head_pass
        jmp short .det
.bad:   mov si, n_bda
        call head_fail
.det:   mov si, s_bda12
        call puts
        mov ax, [bda_12]
        call pdec
        mov si, s_bda13
        call puts
        mov ax, [bda_13]
        call pdec
        mov si, s_bda0e
        call puts
        mov ax, [bda_0e]
        call phex16
        mov si, s_bdaica
        call puts
        mov al, [bda_ica]
        call phex8
        mov si, s_bdaa1
        call puts
        mov al, [bda_a1]
        call phex8
        mov si, s_bdablk
        call puts
        mov ax, [priv_seg]
        call phex16
        mov si, s_bdakb
        call puts
        mov ax, [priv_k]
        call pdec
        cmp byte [atlas], 1
        je .x
        mov si, s_bdaforeign
        call puts
.x:     jmp crlf

; ---- M9d2 T17: the private block survived the shutdown resumes (T9-T11 are real CPU resets that run no POST): signature, length and the T14 sentinel still in place.
; If none of T9-T11 ran, this row is a SKIP (until 2027-01 it said PASS).
; (A warm boot Ctrl-Alt-Del re-creates the block like the BDA - same place, same signature, zeroed state; that is T12, manual: run ATLTEST again and T14/T17 must still pass.)
t_blk:  mov si, n_blk
        cmp byte [atlas], 1
        jne .sk
        call find_priv
        mov ax, [priv_seg]
        test ax, ax
        jz .bad
        push ds
        mov ds, ax
        mov si, 0x3F0
        mov di, s_sentinel
        push cs
        pop es
        mov cx, 4
        cld
        repe cmpsw
        pop ds
        jne .bad
        mov si, n_blk
        cmp word [resets], 0            ; no resume in this run (/R, ESC, HIMEM): there is nothing it could have survived
        jne .p
        call head_skip
        mov si, s_blknone
        call puts
        jmp crlf
.p:     call head_pass
        mov si, s_blkok
        call puts
        jmp crlf
.bad:   mov si, n_blk
        call head_fail
        mov si, s_blkbad
        call puts
        jmp crlf
.sk:    call head_skip
        mov si, s_blksk
        call puts
        jmp crlf

; ---- M9d T15: the DOS clock. RTC (INT 1Ah AH=02h) against DOS (INT 21h AH=2Ch) within 2 s, then the AH=03h / 05h round trip: set the time 5 s ahead and read it
; back, set the time that was read first and read it back (within 2 s); the same with another day of the month. NOTE: this writes the RTC (the clock can lose up to
; a second). Until 2027-01 it wrote back only the values it had just read, so 03h / 05h calls that did nothing passed.
; (FORCE_FAIL_T15 build: pretends DOS is 10 s off. The BIOS-side RED is a BIOS built with -DBUG_NO_TICK_INIT: DOS then starts at 00:00 and this test FAILs.)
t_clock: mov byte [clk_bad], 0
        call rtc_sec                    ; DX:AX = RTC seconds of day, CF = RTC not readable
        jc .nortc
        mov [clk_r1], ax
        mov [clk_r1 + 2], dx
        mov ah, 0x2C
        int 0x21
        call dos_sec                    ; DX:AX from CH/CL/DH
%ifdef FORCE_FAIL_T15
        add ax, 10
        adc dx, 0
%endif
        mov [clk_d], ax
        mov [clk_d + 2], dx
        call rtc_sec
        mov [clk_r2], ax
        mov [clk_r2 + 2], dx
        mov ax, [clk_d]
        mov dx, [clk_d + 2]
        mov bx, [clk_r1]
        mov cx, [clk_r1 + 2]
        call sdiff                      ; AX = |DOS - RTC| (mod a day)
        mov [clk_df1], ax
        mov ax, [clk_d]
        mov dx, [clk_d + 2]
        mov bx, [clk_r2]
        mov cx, [clk_r2 + 2]
        call sdiff
        cmp ax, [clk_df1]
        jbe .m
        mov ax, [clk_df1]
.m:     mov [clk_df], ax
        cmp ax, 2
        jbe .t1
        or byte [clk_bad], 1
.t1:    mov ax, 300                     ; round trip: time. Wait for second 00-50, so that neither the 5 s ahead nor midnight can fall inside it
        call dl_set
.rw:    mov ah, 0x02
        int 0x1A
        jc .rtbad
        cmp dh, 0x50
        jbe .rok
        call dl_chk
        jnc .rw
        jmp short .rtbad
.rok:   mov [rt_ch], ch
        mov [rt_cl], cl
        mov [rt_dh], dh
        mov [rt_dl], dl
        call bcd_sec
        mov [clk_r1], ax
        mov [clk_r1 + 2], dx
        mov al, [rt_dh]                 ; 5 s ahead and read back: a BIOS call that does nothing must not look like a round trip
        add al, 5
        daa
        call .set
        jc .rt0
        call rtc_sec
        jc .rt0
        mov bx, [clk_r1]
        mov cx, [clk_r1 + 2]
        call sdiff
        mov [clk_fw], ax
        cmp ax, 5
        jb .rt0
        cmp ax, 7
        jbe .rt1
.rt0:   or byte [clk_bad], 2
.rt1:   mov al, [rt_dh]                 ; and back, whatever happened
        call .set
        jc .rtbad
        call rtc_sec
        jc .rtbad
        mov bx, [clk_r1]
        mov cx, [clk_r1 + 2]
        call sdiff
        mov [clk_rt], ax
        cmp ax, 2
        jbe .d1
.rtbad: or byte [clk_bad], 2
.d1:    mov ah, 0x04                    ; round trip: date, the same way: day 01 (02 on the 1st), read back, then the real date
        int 0x1A
        jc .dbad
        mov [rd_cx], cx
        mov [rd_dx], dx
        mov al, 1
        cmp dl, al
        jne .d2
        inc ax
.d2:    mov dl, al
        mov [rd_ot], dx
        mov ah, 0x05
        int 0x1A
        jc .d3
        mov ah, 0x04
        int 0x1A
        jc .d3
        cmp cx, [rd_cx]
        jne .d3
        cmp dx, [rd_ot]
        je .d4
.d3:    or byte [clk_bad], 4
.d4:    mov cx, [rd_cx]
        mov dx, [rd_dx]
        mov ah, 0x05
        int 0x1A
        jc .dbad
        mov ah, 0x04
        int 0x1A
        jc .dbad
        cmp cx, [rd_cx]
        jne .dbad
        cmp dx, [rd_dx]
        je .dok
.dbad:  or byte [clk_bad], 4
.dok:   cmp byte [clk_bad], 0
        jne .f
        mov si, n_clk
        call head_pass
        jmp short .det
.f:     mov si, n_clk
        call head_fail
.det:   mov si, s_clk_dos
        call puts
        mov ax, [clk_df]
        call pdec
        mov si, s_clk_fw
        call puts
        mov ax, [clk_fw]
        call pdec
        mov si, s_clk_rt
        call puts
        mov ax, [clk_rt]
        call pdec
        mov si, s_clk_date
        call puts
        mov ax, [rd_cx]
        call phex16
        mov al, '-'
        call putc
        mov ax, [rd_dx]
        call phex16
        mov si, s_clk_bad
        call puts
        mov al, [clk_bad]
        call phex8
        jmp crlf
.set:   mov dh, al                      ; AL = the second (BCD); hour, minute and daylight flag as read
        mov ch, [rt_ch]
        mov cl, [rt_cl]
        mov dl, [rt_dl]
        mov ah, 0x03
        int 0x1A
        ret
.nortc: mov si, n_clk
        call head_fail
        mov si, s_clk_nortc
        call puts
        jmp crlf
bcdbin: mov ah, al                      ; AL packed BCD -> AL binary
        and al, 0x0F
        mov cl, 4
        shr ah, cl
        aad
        ret
tod_calc:                               ; ts_h, ts_m, ts_s (binary) -> DX:AX seconds of the day; clobbers BX, CX
        mov al, [ts_h]
        xor ah, ah
        mov bx, 3600
        mul bx
        mov cx, ax
        mov bx, dx
        mov al, [ts_m]
        xor ah, ah
        mov dx, 60
        mul dx
        add cx, ax
        adc bx, 0
        mov al, [ts_s]
        xor ah, ah
        add cx, ax
        adc bx, 0
        mov ax, cx
        mov dx, bx
        ret
dos_sec:                                ; INT 21h AH=2Ch result in CH/CL/DH (binary) -> DX:AX
        mov [ts_h], ch
        mov [ts_m], cl
        mov [ts_s], dh
        jmp tod_calc
rtc_sec:                                ; INT 1Ah AH=02h -> DX:AX = seconds of day; CF set if the RTC cannot be read
        mov ah, 0x02
        int 0x1A
        jc .x
        call bcd_sec
        clc
        ret
.x:     stc
        ret
bcd_sec:                                ; CH:CL:DH in BCD -> DX:AX = seconds of day
        push cx
        push dx
        mov al, ch
        call bcdbin
        mov [ts_h], al
        pop dx
        pop cx
        push dx
        push cx
        mov al, cl
        call bcdbin
        mov [ts_m], al
        pop cx
        pop dx
        mov al, dh
        call bcdbin
        mov [ts_s], al
        jmp tod_calc
sdiff:                                  ; DX:AX - CX:BX, as the distance on a 24-hour clock (0..43200) -> AX
        sub ax, bx
        sbb dx, cx
        jns .pos
        neg dx
        neg ax
        sbb dx, 0
.pos:   or dx, dx
        jnz .wrap
        cmp ax, 43200
        jbe .done
.wrap:  mov bx, 0x5180
        mov cx, 1
        sub bx, ax
        sbb cx, dx
        mov ax, bx
.done:  ret

; ---- M9d T16: extended memory initialised (parity valid): the first KB of every 64 KB chunk of extended memory is read through INT 15h 87h; the BIOS checks the I/O channel
; check / parity latch after each move and answers AH=01 if it was set. SKIP under HIMEM. (FORCE_FAIL_T16 build: pretends chunk 0 answered AH=01. 86Box has no parity: only the build
; flag can show the FAIL there; the BIOS-side RED, -DBUG_NO_MEMINIT, is shown in Unicorn on a parity model, tests/test_m9d.py F1.)
t_extinit: mov si, n_ei
        cmp byte [himem], 1
        jne .h
        call head_skip
        mov si, r_himemEI
        call puts
        jmp crlf
.h:     mov al, 0x31
        call cmos_rd
        mov ah, al
        push ax
        mov al, 0x30
        call cmos_rd
        pop bx
        mov ah, bh
        mov cl, 6
        shr ax, cl                      ; KB / 64 = chunks
        cmp ax, 240
        jbe .c
        mov ax, 240
.c:     mov [ei_n], ax
        test ax, ax
        jnz .go
        mov si, n_ei
        call head_skip
        mov si, r_noext
        call puts
        jmp crlf
.go:    mov word [ei_bad], 0
        mov word [ei_first], 0xFFFF
        mov bx, buf_b
        call lin
        mov [dstl], ax
        mov [dstl + 2], dx
        xor di, di                      ; chunk number
.l:     mov ax, di
        mov dx, ax
        add dx, 0x10                    ; 100000h + chunk * 10000h
        xor ax, ax
        mov [srcl], ax
        mov [srcl + 2], dx
        call mv87
%ifdef FORCE_FAIL_T16
        test di, di
        jnz .nf
        mov ah, 1
.nf:
%endif
        or ah, ah
        jz .ok
        mov [ei_ah], ah
        cmp word [ei_first], 0xFFFF
        jne .nb
        mov [ei_first], di
.nb:    inc word [ei_bad]
.ok:    inc di
        cmp di, [ei_n]
        jb .l
        cmp word [ei_bad], 0
        jne .f
        mov si, n_ei
        call head_pass
        mov si, s_ei_ok
        call puts
        mov ax, [ei_n]
        call pdec
        mov si, s_ei_ok2
        call puts
        jmp crlf
.f:     mov si, n_ei
        call head_fail
        mov ax, [ei_bad]
        call pdec
        mov si, s_ei_bad
        call puts
        mov ax, [ei_n]
        call pdec
        mov si, s_ei_first
        call puts
        mov ax, [ei_first]
        call pdec
        mov si, s_ei_ah
        call puts
        mov al, [ei_ah]
        call phex8
        jmp crlf

; ---- T19: a run of sectors in one INT 13h call against the same sectors read one by one. Version 0.95 sends the drive one command for up to 127 sectors and moves each
; sector with one string instruction, where 0.94 sent a command for each sector; if that goes wrong, files change and nothing says so. Drive 80h, READ ONLY. The runs: 128
; sectors from the start of the first partition (two commands, several heads), 17 over the end of a cylinder to an odd address, the last 31 sectors that cylinder, head and
; sector can reach, and through AH=42h, if the BIOS has it, 127 sectors to an odd address and the last 64 of the disk.
; FAIL: an error, a byte that differs, or a write past the end of the buffer. The run buffer starts as EEh and the single one as 11h, so a sector nobody wrote is seen.
; SKIP: no hard disk, under 128 KB of free memory, or all sectors alike (then sectors in the wrong place could not be told). (FORCE_FAIL_T19: one bit of a run is changed.)
%macro DISKCALL 1                       ; the only way to the disk in this program: get parameters, read, and the two extension checks. Any other function does not assemble
%if (%1 != 0x02) && (%1 != 0x08) && (%1 != 0x41) && (%1 != 0x42) && (%1 != 0x48)
%error "ATLTEST: this INT 13h function is not allowed here"
%endif
        mov ah, %1
        int 0x13
%endmacro
t_disk: push es
        mov dl, 0x80
        DISKCALL 0x08
        pop es
        sti
        cld
        jc .none
        test dl, dl
        jz .none
        mov al, cl
        and ax, 63
        jz .geo
        mov [dk_spt], ax
        mov al, dh
        xor ah, ah
        inc ax
        mov [dk_hds], ax
        mov al, ch
        mov ah, cl
        shr ah, 6
        inc ax
        mul word [dk_hds]               ; the sectors that cylinder, head and sector can reach
        mov cx, [dk_spt]
        call mul3216
        mov [dk_tot], ax
        mov [dk_tot + 2], dx
        mov ax, [2]                     ; the PSP: first segment past our memory. The run buffer is the 64 KB behind this segment
        mov bx, cs
        add bh, 0x20
        cmp ax, bx
        jae .mem
        mov si, r_dkmem
        jmp short .skip
.none:  push es
        mov ax, 0x40
        mov es, ax
        cmp byte [es:0x75], 0
        pop es
        mov si, r_nodisk
        je .skip
.geo:   mov si, n_dsk                   ; 40:75 counts a hard disk and AH=08h does not describe it
        call head_fail
        mov si, s_dkgeo
        call puts
        jmp crlf
.skip:  push si
        mov si, n_dsk
        call head_skip
        pop si
        call puts
        jmp crlf
.mem:   mov si, n_dsk
        call attempt
        push ds
        pop es
        xor ax, ax                      ; where the first partition starts (its first sectors, boot sector and FAT, differ from each other); 0 if there is none
        mov [dk_lba], ax
        mov [dk_lba + 2], ax
        mov [dk_base], ax
        mov [dk_base + 2], ax
        mov bx, buf_a
        mov al, 1
        call dk_read
        mov [dk_ah], ah
        mov byte [dk_bad], 2
        jc .rep
        mov byte [dk_bad], 0
        cmp word [buf_a + 510], 0xAA55
        jne .r1
        mov ax, [buf_a + 0x1C6]
        mov dx, [buf_a + 0x1C8]
        mov bx, ax                      ; only if the first run fits behind it
        mov cx, dx
        add bx, 128
        adc cx, 0
        cmp cx, [dk_tot + 2]
        ja .r1
        jb .b
        cmp bx, [dk_tot]
        ja .r1
.b:     mov [dk_base], ax
        mov [dk_base + 2], dx
.r1:    call .base
        mov word [dk_cnt], 128
        mov word [dk_off], 0
        call dk_run
        jc .rep
        mov ax, [dk_spt]                ; over the end of the cylinder the partition starts in
        mul word [dk_hds]
        mov bx, ax                      ; sectors in a cylinder (16,128 at most)
        mov ax, [dk_base + 2]
        xor dx, dx
        div bx
        mov ax, [dk_base]
        div bx                          ; DX = sectors into the cylinder
        sub bx, dx
        sub bx, 5
        mov ax, [dk_base]
        mov dx, [dk_base + 2]
        test bx, bx
        js .r2
        add ax, bx
        adc dx, 0
        mov [dk_lba], ax
        mov [dk_lba + 2], dx
        mov word [dk_cnt], 17
        mov word [dk_off], 1
        call dk_run
        jc .rep
.r2:    mov word [dk_cnt], 31
        mov word [dk_off], 2
        call .last
        call dk_run
        jc .rep
        mov bx, 0x55AA                  ; the extensions: AH=42h
        mov dl, 0x80
        DISKCALL 0x41
        jc .rep
        cmp bx, 0xAA55
        jne .rep
        test cl, 1
        jz .rep
        mov si, dk_par                  ; the size of the whole disk
        mov word [si], 26
        mov dl, 0x80
        DISKCALL 0x48
        mov byte [dk_bad], 1
        jc .rep
        mov byte [dk_bad], 0
        mov ax, [dk_par + 16]
        mov [dk_tot], ax
        mov ax, [dk_par + 18]
        mov [dk_tot + 2], ax
        mov byte [dk_edd], 1
        call .base
        mov word [dk_cnt], 127
        mov word [dk_off], 3
        call dk_run
        jc .rep
        mov word [dk_cnt], 64
        mov word [dk_off], 0
        call .last
        call dk_run
.rep:   mov si, n_dsk
        cmp byte [dk_bad], 0
        jne .f
        cmp word [dk_diff], 0           ; a PASS needs sectors that can be told apart
        jne .p
        call head_skip
        mov si, r_dksame
        call puts
        jmp short .det
.p:     call head_pass
        mov si, s_dkok
        call puts
        jmp short .det
.f:     call head_fail
        mov bl, [dk_bad]
        xor bh, bh
        shl bx, 1
        mov si, [bx + dk_msg - 2]
        call puts
        mov si, s_dkrun
        call puts
        mov ax, [dk_nrun]
        call pdec
        mov si, s_dksec
        call puts
        mov ax, [dk_i]
        call pdec
        mov si, s_dkah
        call puts
        mov al, [dk_ah]
        call phex8
.det:   mov si, s_dk1
        call puts
        mov ax, [dk_nrun]
        call pdec
        mov si, s_dk2
        call puts
        mov ax, [dk_nsec]
        call pdec
        mov si, s_dk3
        call puts
        mov ax, [dk_diff]
        call pdec
        mov si, s_dk4
        call puts
        mov ax, [dk_trun]
        call pdec
        mov si, s_dk5
        call puts
        mov ax, [dk_tone]
        call pdec
        mov si, s_dk6
        call puts
        cmp byte [dk_edd], 1
        mov si, s_yes
        je .y
        mov si, s_no
.y:     call puts
        jmp crlf
.base:  mov ax, [dk_base]
        mov [dk_lba], ax
        mov ax, [dk_base + 2]
        mov [dk_lba + 2], ax
        ret
.last:  mov ax, [dk_tot]
        mov dx, [dk_tot + 2]
        sub ax, [dk_cnt]
        sbb dx, 0
        mov [dk_lba], ax
        mov [dk_lba + 2], dx
        ret
mul3216:                                ; DX:AX = DX:AX * CX
        push bx
        push ax
        mov ax, dx
        mul cx
        mov bx, ax
        pop ax
        mul cx
        add dx, bx
        pop bx
        ret
dk_read:                                ; AL = sectors, ES:BX = buffer, [dk_lba] = the first one. CF, AH = status
        cmp byte [dk_edd], 1
        je .e
        push ax
        push bx
        mov ax, [dk_lba + 2]
        xor dx, dx
        div word [dk_spt]
        mov bx, ax
        mov ax, [dk_lba]
        div word [dk_spt]               ; BX:AX = track, DX = sector - 1
        inc dx
        push dx
        push ax
        mov ax, bx
        xor dx, dx
        div word [dk_hds]
        pop ax
        div word [dk_hds]               ; AX = cylinder, DX = head
        pop cx                          ; CL = sector
        mov dh, dl
        mov dl, 0x80
        mov ch, al
        shl ah, 6
        or cl, ah
        pop bx
        pop ax
        DISKCALL 0x02
        ret
.e:     xor ah, ah
        mov [dk_pkt + 2], ax
        mov [dk_pkt + 4], bx
        mov [dk_pkt + 6], es
        mov ax, [dk_lba]
        mov [dk_pkt + 8], ax
        mov ax, [dk_lba + 2]
        mov [dk_pkt + 10], ax
        mov si, dk_pkt
        mov dl, 0x80
        DISKCALL 0x42
        ret
dk_tick:                                ; AX = the timer tick
        push es
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        pop es
        ret
dk_run:                                 ; [dk_cnt] sectors from [dk_lba] to run buffer + [dk_off], then one by one. CF set and [dk_bad] on the first thing wrong. ES = DS on exit
        inc word [dk_nrun]
        mov word [dk_i], 0
        mov ax, cs
        add ah, 0x10
        mov es, ax
        xor di, di
        mov cx, 0x8000
        mov ax, 0xEEEE
        rep stosw
        call dk_tick
        mov [dk_t], ax
        mov bx, [dk_off]
        mov al, [dk_cnt]
        call dk_read
        sti
        cld
        mov [dk_ah], ah
        mov byte [dk_bad], 1
        jc .no
        call dk_tick
        sub ax, [dk_t]
        add [dk_trun], ax
%ifdef FORCE_FAIL_T19
        xor byte [es:700h], 1
%endif
        call dk_tick
        mov [dk_t], ax
.l:     push ds
        pop es
        mov di, [dk_cur]
        mov bx, di
        mov cx, 256
        mov ax, 0x1111
        rep stosw
        mov al, 1
        call dk_read
        sti
        cld
        mov [dk_ah], ah
        mov byte [dk_bad], 2
        jc .no
        mov di, buf_a                   ; does it differ from the one before? (the other buffer)
        add di, buf_b
        sub di, [dk_cur]
        cmp word [dk_i], 0
        je .c
        mov si, [dk_cur]
        push di
        mov cx, 256
        repe cmpsw
        pop di
        je .c
        inc word [dk_diff]
.c:     mov si, [dk_cur]
        mov [dk_cur], di
        mov di, [dk_i]
        shl di, 9
        add di, [dk_off]
        mov ax, cs
        add ah, 0x10
        mov es, ax
        mov cx, 256
        repe cmpsw
        mov byte [dk_bad], 3
        jne .no
        add word [dk_lba], 1
        adc word [dk_lba + 2], 0
        inc word [dk_nsec]
        inc word [dk_i]
        mov ax, [dk_i]
        cmp ax, [dk_cnt]
        jb .l
        call dk_tick
        sub ax, [dk_t]
        add [dk_tone], ax
        mov byte [dk_bad], 4            ; the bytes around the run: still EEh
        xor di, di
        mov cx, [dk_off]
        mov al, 0xEE
        jcxz .a
        repe scasb
        jne .no
.a:     mov di, [dk_cnt]
        shl di, 9
        jz .ok                          ; 128 sectors fill the 64 KB
        add di, [dk_off]
        mov cx, 16
        repe scasb
        jne .no
.ok:    mov byte [dk_bad], 0
        push ds
        pop es
        clc
        ret
.no:    push ds
        pop es
        stc
        ret

t_ctrlaltdel:
        call crlf
        mov si, s_cad
        jmp puts

; ---- the three real CPU-reset tests: 05h, 09h (87h), 0Ah
t_resets:
        mov si, n_r05
        cmp byte [skipreset], 1
        jne .a
        call head_skip
        mov si, r_opt
        call puts
        call crlf
        mov si, n_r09
        call head_skip
        mov si, r_opt
        call puts
        call crlf
        mov si, n_r0a
        call head_skip
        mov si, r_opt
        call puts
        jmp crlf
.a:     cmp byte [himem], 1
        jne .b
        call head_skip
        mov si, r_himemR
        call puts
        call crlf
        mov si, n_r09
        call head_skip
        mov si, r_himemR
        call puts
        call crlf
        mov si, n_r0a
        call head_skip
        mov si, r_himemR
        call puts
        jmp crlf
.b:     call crlf
        mov si, s_warn
        call puts
        call flush_log
        mov cx, 5                       ; countdown, ESC skips
.cd:    mov al, cl
        add al, '0'
        call putc
        mov al, ' '
        call putc
        mov di, 18
.tk:    call wait_tick
        jc .skipall
        dec di
        jnz .tk
        loop .cd
        call crlf
        mov al, 5
        mov si, n_r05
        call reset_test
        call t_09
        mov al, 0x0A
        mov si, n_r0a
        call reset_test
        ret
.skipall:
        call crlf
        mov si, n_r05
        call head_skip
        mov si, r_esc
        call puts
        call crlf
        mov si, n_r09
        call head_skip
        mov si, r_esc
        call puts
        call crlf
        mov si, n_r0a
        call head_skip
        mov si, r_esc
        call puts
        jmp crlf
wait_tick:                              ; wait for the BDA tick to change; CF = ESC pressed
        mov ax, 1
        call dl_set
        mov word [dl_spin], 0xF000      ; (INT 16h below is slow: fewer looks stand for a tick that never comes)
.w:     call dl_chk
        jc .t
        mov ah, 1
        int 0x16
        jz .w
        mov ah, 0
        int 0x16
        cmp al, 27
        jne .w
        stc
        ret
.t:     clc
        ret
t_09:   mov si, n_r09
        call attempt                    ; 87h five times, low to low: every call is a real 286 CPU reset through the 8042 (shutdown byte 09h)
        mov word [r09_bad], 0
        mov bx, buf_a
        call lin
        mov [srcl], ax
        mov [srcl + 2], dx
        mov bx, buf_b
        call lin
        mov [dstl], ax
        mov [dstl + 2], dx
        mov word [r09_n], 5
.l:     mov ax, [r09_n]
        shl ax, 8
        call fillpat
        call clrb
        call mv87
        or ah, ah
        jnz .b
        call cmpbuf
        jne .b
        jmp short .n
.b:     inc word [r09_bad]
.n:     dec word [r09_n]
        jnz .l
        mov si, n_r09
        cmp word [r09_bad], 0
        jne .f
        add word [resets], 5
        call head_pass
        mov si, s_r09ok
        call puts
        in al, 0x64
        mov si, s_flagafter
        call flag_after
        jmp crlf
.f:     call head_fail
        mov ax, [r09_bad]
        call pdec
        mov si, s_r09bad
        call puts
        jmp crlf
flag_after:                             ; print "8042 system flag after reset: set/clear" (AL = 64h value)
        push ax
        call puts
        pop ax
        mov si, s_set
        test al, 4
        jnz .p
        mov si, s_clear
.p:     jmp puts
reset_test:                             ; AL = shutdown code (05h or 0Ah), SI = name
        mov [rcode], al
        mov [rname], si
        mov byte [norst], 0
        call attempt                    ; "ATTEMPT" is on disk before the reset
        cli
        in al, 0x21                     ; M14 (A3, D69): a 05h return leaves every IRQ masked (the IBM contract): a client saves its masks and puts them back
        mov [sv_m21], al
        in al, 0xA1
        mov [sv_mA1], al
        mov [sv_ss], ss
        mov [sv_sp], sp
        xor ax, ax
        mov es, ax
        mov ax, [es:0x467]
        mov [old67], ax
        mov ax, [es:0x469]
        mov [old69], ax
        mov word [es:0x467], resume
        mov [es:0x469], cs
        mov al, 0x8F
        out 0x70, al
        jmp short $+2
        mov al, [rcode]
        out 0x71, al
        jmp short $+2
        xor cx, cx
.ibf:   in al, 0x64
        test al, 2
        loopnz .ibf
%ifndef BUG_NO_PULSE                    ; RED build: the reset never comes
        mov al, 0xFE
        out 0x64, al
%endif
        mov dx, 100                     ; about 4 s at 12 MHz; the reset takes microseconds
.h0:    xor cx, cx
.h:     loop .h
        dec dx
        jnz .h0
        mov al, 0x8F                    ; it never came: take the shutdown code back (the next reset must not be read as this one) and go on with a FAIL
        out 0x70, al
        jmp short $+2
        xor al, al
        out 0x71, al
        mov byte [norst], 1
resume:                                 ; far jump through 40:67 lands here: CS = our segment, IF = 0
        cli
        mov ax, cs
        mov ds, ax
        mov es, ax
        mov ss, [sv_ss]
        mov sp, [sv_sp]
        cld
        xor ax, ax
        mov es, ax
        mov ax, [old67]
        mov [es:0x467], ax
        mov ax, [old69]
        mov [es:0x469], ax
        mov ax, cs
        mov es, ax
        in al, 0x21                     ; M14: the masks the BIOS left (FFh/FFh after 05h on M14; the program's own on M12/M13 and after 0Ah), logged below,
        mov [rs_m21], al                ; then this program's masks restored BEFORE interrupts are on again (the timer and keyboard must run in DOS afterwards)
        in al, 0xA1
        mov [rs_mA1], al
%ifndef BUG_T9_NORESTORE                ; RED build of the kit change: the masks are not put back (the old T9)
        mov al, [sv_mA1]
        out 0xA1, al
        mov al, [sv_m21]
        out 0x21, al
%endif
        in al, 0x64
        mov [sf_after], al
        mov al, 0x0F
        call cmos_rd
        mov [cm0f], al
        sti
        mov byte [notick], 1            ; M14: the timer must tick after the resume (BDA 40:6C moves), bounded by a pass count (about 1 s at 12 MHz, far more
        push ds                         ; than one 55 ms tick): with IRQ0 left masked by the BIOS and not restored, DOS would run on with a dead clock
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x6C]
        mov dx, 16
.tw0:   xor cx, cx
.tw:    cmp ax, [0x6C]
        jne .tk
        loop .tw
        dec dx
        jnz .tw0
        jmp short .tn
.tk:    mov byte [cs:notick], 0
.tn:    pop ds
        mov si, [rname]
        cmp byte [norst], 0
        je .was
        call head_fail
        mov si, s_norst
        call puts
        jmp crlf
.was:   inc word [resets]
        cmp byte [notick], 0
        jne .f
        cmp byte [cm0f], 0
        jne .f
        call head_pass
        mov si, s_rret
        call puts
        jmp short .d
.f:     call head_fail
        mov si, s_rret
        call puts
        cmp byte [notick], 0
        je .f2
        mov si, s_notick
        call puts
.f2:    cmp byte [cm0f], 0
        je .d
        mov si, s_cm0f
        call puts
.d:     mov si, s_cm0fv
        call puts
        mov al, [cm0f]
        call phex8
        mov al, [sf_after]
        mov si, s_flagafter
        call flag_after
        mov si, s_rmask
        call puts
        mov al, [rs_m21]
        call phex8
        mov al, '/'
        call putc
        mov al, [rs_mA1]
        call phex8
        mov si, s_rmask2
        call puts
        jmp crlf

; ----------------------------------------------------------------------------------------- data
s_logname db 'ATLTEST.LOG', 0
s_banner db 'ATLTEST - Atlas 286 bench test. PASS / FAIL / SKIP per test; log in ATLTEST.LOG', 13, 10, 0
s_usage db 'ATLTEST: nothing was run. Usage: ATLTEST [/R] [/K]   /R = no CPU reset tests, /K = no keyboard is plugged in', 13, 10, '$'
s_start db 'START OF RUN ', 0
stamp   db '0000-00-00 00:00:00', 0
s_lognone db 'NO LOG: the current drive is a floppy. This program never writes to one; the result is on the screen only.', 13, 10, 0
s_logbad db 'LOG ERROR: ATLTEST.LOG could not be written. An ATLTEST.LOG on this disk is old or ends too early: do not use it.', 13, 10, 0
s_abort db 13, 10, 'STOPPED by Ctrl-C: this run is not complete. Exit code 3', 13, 10, 0
s_end   db 'END OF RUN ', 0
s_of    db ' of ', 0
s_rows  db ' rows, exit code ', 0
e_0     db ' (every row passed)', 13, 10, 0
e_1     db ' (a row FAILED)', 13, 10, 0
e_2     db ' (nothing failed, but rows were SKIPPED: not tested)', 13, 10, 0
e_3     db ' (NOT COMPLETE: a row is missing or the log could not be written)', 13, 10, 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_dos db 'DOS version ', 0
%else
s_dos db 'DOS release ', 0
%endif
s_himem db 'HIMEM.SYS (XMS) is loaded: tests that would fight it are skipped', 13, 10, 0
s_atlasid db 'Atlas 286 '
s_atlasbios db 'BIOS: ', 0
s_noatlas db 'BIOS: not an Atlas 286 image (no banner string in F000)', 13, 10, 0
s_pass db 'PASS  ', 0
s_fail db 'FAIL  ', 0
s_skip db 'SKIP  ', 0
s_sum db 'RESULT: ', 0
s_sump db ' PASS, ', 0
s_sumf db ' FAIL, ', 0
s_sums db ' SKIP', 13, 10, 0
n_88 db 'T1 INT 15h 88h extended memory', 0
n_87 db 'T2 INT 15h 87h block move above 1 MB, verified', 0
n_a20 db 'T3 A20 INT 15h 2400h/2401h/2402h x1000 with wraparound check', 0
n_sf db 'T4 8042 system flag (64h bit 2) and the BIOS record', 0
n_eq db 'T5 INT 11h equipment word', 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
n_287 db 'T6 80287 coprocessor', 0
%else
n_287 db 'T6 math coprocessor', 0
%endif
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
n_lpt db 'T7 parallel ports', 0
%else
n_lpt db 'T7 printer ports', 0
%endif
n_c0 db 'T8 INT 15h C0h system configuration table', 0
n_r05 db 'T9 shutdown 05h (real CPU reset, resume via 40:67)', 0
n_r09 db 'T10 shutdown 09h (INT 15h 87h x5 = five real CPU resets)', 0
n_r0a db 'T11 shutdown 0Ah (real CPU reset, resume via 40:67)', 0
r_himem88 db 'HIMEM is loaded, it takes over INT 15h 88h (run without HIMEM)', 0
r_himem87 db 'HIMEM is loaded, 87h would move data in memory HIMEM owns (run without HIMEM)', 0
r_himemA db 'HIMEM is loaded and owns the A20 gate (run without HIMEM)', 0
r_himemR db 'HIMEM is loaded: a reset test would risk the HMA/DOS=HIGH (run without HIMEM)', 0
r_noext db '0 KB extended memory (INT 15h 88h), nothing above 1 MB to test', 0
r_no2403 db 'INT 15h 2403h not supported by this BIOS (A20 support absent)', 0
r_nolpt db 'no parallel port in the BIOS data area', 0
r_opt db 'ATLTEST /R given', 0
r_esc db 'ESC pressed in the countdown', 0
s_kbcmos db ' KB (CMOS 17h/18h says ', 0
s_kb db ' KB)', 0
s_mismatch db ' MISMATCH', 0
s_cf db 'INT 15h 88h returned CF (not supported)', 0
s_87ok db 'moved 1 KB to 101000h and to the top of extended memory and back, data identical (every call is a real CPU reset)', 0
s_87bad db 'data or return code wrong, failing spots mask (1 = 101000h, 2 = top) = ', 0
s_a20ok db '1000 x (2401h open, 2402h=1, 2400h close, 2402h=0), the wraparound test agreed every time, 0 failures', 0
s_a20bad db ' of 1000 cycles failed, first at cycle ', 0
s_a20why db ' (1 = open step, 2 = close step; ', 0
s_64 db 'port 64h = ', 0
s_bit2 db 'h, bit 2 (system flag) ', 0
s_set db 'SET', 0
s_clear db 'CLEAR', 0
s_rec db '; BIOS record (Atlas private block offset 50h): ', 0
s_rec1 db '"8042 system flag: held" across the probe reset', 0
s_rec2 db '"NOT held" - the 8042 dropped its system flag across the CPU reset (warm resumes cold-boot)', 0
s_rec0 db 'none (no probe record)', 0
s_norec db '; not an Atlas BIOS, no record to compare', 0
s_eqw db 'equipment word ', 0
s_eqbda db 'h, BDA 40:10 = ', 0
s_eqfl db '  floppies: ', 0
s_eqfl2 db ' drive(s)', 0
s_eqnofl db 'none', 0
s_eq287 db ', 287: ', 0
s_yes db 'yes', 0
s_no db 'no', 0
s_eqvid db ', initial video: ', 0
v0 db 'EGA/VGA', 0
v1 db 'CGA 40x25', 0
v2 db 'CGA 80x25', 0
v3 db 'MDA 80x25', 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_eqser db '  serial ports: ', 0
%else
s_eqser db '  COM ports: ', 0
%endif
s_eqlpt db ', parallel ports: ', 0
s_eqbdac db ' (BDA com/lpt entries: ', 0
s_287y db '80287 present (FNINIT/FNSTSW/FNSTCW probe)', 0
s_287n db 'no 80287', 0
s_287sk db ' answered, and INT 11h says the same: nothing to test. If a chip is fitted, it is dead or badly seated', 0
s_287mis db ' - but INT 11h bit 1 claims one', 0
s_287mis2 db ' - but INT 11h bit 1 does not report it', 0
s_lptbda db 'BDA LPT ports: ', 0
s_lptbad db ' (a port did not keep what was written to it)', 0
s_lptmiss db ' (a port below is not in the BIOS data area)', 0
s_lptprobe db '  probe of 3BCh/378h/278h found data latches at: ', 0
s_c0bad db 'INT 15h AH=C0h failed (CF or table shorter than 8 bytes)', 0
s_c0m db 'model ', 0
s_c0s db 'h submodel ', 0
s_c0r db 'h BIOS revision ', 0
s_c0f db 'h features ', 0
s_c0pic db 'h; 2nd 8259: ', 0
s_c0rtc db ', RTC: ', 0
s_c0kb db ', INT 15h/4Fh keyboard intercept: ', 0
s_cad db 13, 10, 'T12 Ctrl-Alt-Del: MANUAL, not in the count. Press Ctrl+Alt+Del now (or after this program ends) and report whether the machine reboots cleanly to the POST banner.', 13, 10, 0
s_warn db 'WARNING: the next three tests reset the CPU through the 8042 (shutdown 05h, 09h via INT 15h 87h, 0Ah).', 13, 10
       db 'If the BIOS cannot resume, the machine reboots; the log will end with ATTEMPT = FAIL. ESC now skips them. Starting in: ', 0
s_attempt db 'ATTEMPT ', 0
s_norst db 'the 8042 did not reset the CPU within about 4 s', 0
r_nokbd db 'ATLTEST /K given: no keyboard to answer', 0
n_dsk db 'T19 hard disk: runs of sectors against single sectors, INT 13h read only', 0
r_nodisk db 'no hard disk', 0
r_dkmem db 'under 128 KB of free memory', 0
r_dksame db 'every sector read was alike, so sectors in the wrong place could not be seen', 0
s_dkgeo db '40:75 counts a hard disk, but INT 13h AH=08h does not describe it', 0
s_dkok db 'every run is the same as its single sectors', 0
dk_msg dw s_dkb1, s_dkb2, s_dkb3, s_dkb4
s_dkb1 db 'a run ended with an error', 0
s_dkb2 db 'a single sector could not be read', 0
s_dkb3 db 'A RUN DIFFERS FROM ITS SINGLE SECTORS', 0
s_dkb4 db 'a run wrote outside its buffer', 0
s_dkrun db ': run ', 0
s_dksec db ', sector ', 0
s_dkah db ' of it, last AH = ', 0
s_dk1 db '; runs ', 0
s_dk2 db ', sectors ', 0
s_dk3 db ', differing from the one before ', 0
s_dk4 db ', ticks for runs ', 0
s_dk5 db ' and for single sectors ', 0
s_dk6 db ', AH=42h used: ', 0
dk_pkt db 16, 0
       times 14 db 0
dk_par times 30 db 0
dk_cur dw buf_a
dk_spt dw 0
dk_hds dw 0
dk_tot dd 0
dk_base dd 0
dk_lba dd 0
dk_cnt dw 0
dk_off dw 0
dk_i   dw 0
dk_t   dw 0
dk_nrun dw 0
dk_nsec dw 0
dk_diff dw 0
dk_trun dw 0
dk_tone dw 0
dk_edd db 0
dk_bad db 0
dk_ah  db 0
s_rret db 'the CPU reset and the program resumed through 40:67', 0
s_cm0f db ' - CMOS 0Fh was not cleared by the BIOS', 0
s_cm0fv db '; CMOS 0Fh = ', 0
s_flagafter db '; 8042 system flag after the reset: ', 0
s_rmask db '; 8259 masks found on resume ', 0
s_notick db '; BUT the timer did not tick after the resume (IRQ0 masked)', 0
s_rmask2 db ' (master/slave), own masks restored', 0
s_r09ok db 'five INT 15h 87h moves (low to low) returned with the data intact', 0
s_r09bad db ' of 5 87h moves failed', 0
n_vid db 'T13 video BIOS identity (INT 10h AX=1A00h, 40:A8)', 0
n_blk db 'T17 private block intact after the shutdown resumes', 0
n_led db 'T18 keyboard LED update (EDh + mask, 40:97)', 0
s_led_ok db 'the BIOS completed the EDh update and 40:97 bits 0-2 match the lock state', 0
s_led_bad db 'no completed update (40:97 bit 6 still set, or bit 7 error) or bits 0-2 differ from 40:17', 0
s_led_1 db '  40:97 before = ', 0
s_led_2 db 'h, after = ', 0
s_led_3 db 'h, expected bits 0-2 = ', 0
s_vid_wd1 db '  CAUSE FOUND: POST gave up on the option ROM at ', 0
s_vid_wd2 db 'h (its watchdog expired): the video BIOS init was cut off before it set 40:8A', 13, 10, 0
s_vid_nowd db '  POST watchdog recorded nothing (OPT_WD = 0): the ROM was not cut off; cause unknown - a stock-Phoenix control on this card would show whether the ROM itself answers BL=0', 13, 10, 0
s_blkok db 'signature, length and the T14 sentinel are still in place after T9-T11', 0
s_blknone db 'no CPU reset test ran in this run, so this shows nothing about resumes (the block itself is in place)', 0
s_blkbad db 'the private block or its sentinel is gone: something wrote over the top KB of conventional memory or a resume re-created it', 0
s_blksk db 'not an Atlas BIOS: no private block expected', 0
s_sentinel db 'ATLTEST1'
n_bda db 'T14 no private data in BDA 40:A1-FF, no EBDA, private block', 0
n_clk db 'T15 DOS clock: RTC vs DOS time, INT 1Ah 03h/05h round trip', 0
n_ei db 'T16 extended memory initialised (87h reads, no I/O channel check)', 0
r_himemEI db 'HIMEM is loaded and owns extended memory (run without HIMEM)', 0
s_vid_ok db 'a VGA-class BIOS answered with a display code and keeps its Save Pointer Table', 0
s_vid_bad db 'INT 10h AH=1Ah answered AL=1Ah but BL=0 (no display) or 40:A8 is zero', 0
s_vid_no db 'INT 10h AH=1Ah is not supported (no VGA BIOS: CGA, MDA or EGA)', 0
s_vid_1a db '  AL=', 0
s_vid_bl db 'h BL=', 0
s_vid_bh db 'h BH=', 0
s_vid_a8 db 'h; 40:A8 = ', 0
s_vid_dcc db '; 40:8A (DCC index) = ', 0
s_vid_v10 db 'h; INT 10h vector ', 0
s_vid_eq db '; INT 11h video bits 5-4 = ', 0
s_vid_b84 db '; 40:84/87/89 = ', 0
s_bda12 db '  INT 12h = ', 0
s_bda13 db ' KB, 40:13 = ', 0
s_bda0e db ' KB, 40:0E (EBDA segment) = ', 0
s_bdaica db 'h, nonzero bytes in 40:A1-FF outside the video Save Pointer 40:A8-AB = ', 0
s_bdaa1 db 'h, nonzero in the block POST scratch = ', 0
s_bdablk db 'h, private block segment = ', 0
s_bdakb db 'h = KB ', 0
s_bdaforeign db '; (not an Atlas BIOS: block / 40:A1-FF not judged)', 0
s_clk_dos db '  DOS - RTC = ', 0
s_clk_fw db ' s; set 5 s ahead, read back ', 0
s_clk_rt db ' s ahead; put back, off by ', 0
s_clk_date db ' s; date set to another day and back: ', 0
s_clk_bad db 'h; fail mask (1 = DOS/RTC differ, 2 = time round trip, 4 = date round trip) = ', 0
s_clk_nortc db 'INT 1Ah AH=02h returned CF (RTC not readable or not running)', 0
s_ei_ok db 'read the first KB of each of ', 0
s_ei_ok2 db ' chunks of 64 KB through INT 15h 87h, every call AH=0', 0
s_ei_bad db ' of ', 0
s_ei_first db ' chunks failed, the first is chunk ', 0
s_ei_ah db ', INT 15h 87h answered AH=', 0
lptlist dw 0x3BC, 0x378, 0x278
; --- variables
himem db 0
atlas db 0
a20flt dw 0
skipreset db 0
nokbd db 0
log_st db 0                             ; 0 = the log is good, 1 = a write failed, 2 = none (floppy)
xcode db 0
n_rows dw 0
dl_left dw 0
dl_last dw 0
dl_spin dw 0
ext_kb dw 0
cmos_kb dw 0
t87_bad dw 0
a20init db 0
a20bad dw 0
a20first dw 0
a20why dw 0
sf64 db 0
sf_bad db 0
sf_rec db 0
sf_after db 0
cm0f db 0
eqw dw 0
bda10 dw 0
eq_bad db 0
nbcom db 0
nblpt db 0
bda_com dw 0, 0, 0, 0
bda_lpt dw 0, 0, 0
fsw dw 0
fcw dw 0
fpu db 0
lpt_bad dw 0
lpt_miss dw 0
lptfnd dw 0, 0, 0
c0len dw 0
c0m db 0
c0s db 0
c0r db 0
c0f1 db 0
c0f2 db 0
vid_al db 0
vid_bx dw 0
vid_a8 dd 0
vid_dcc db 0
vid_wdseg dw 0
led_want db 0
led_before db 0
led_after db 0
vid_eq dw 0
vid_84 dw 0
vid_87 dw 0
vid_89 db 0
vid_v10 dd 0
bda_12 dw 0
bda_13 dw 0
bda_0e dw 0
bda_ica db 0
bda_a1 db 0
priv_seg dw 0
priv_k dw 0
clk_bad db 0
clk_r1 dd 0
clk_r2 dd 0
clk_d dd 0
clk_df1 dw 0
clk_df dw 0
clk_rt dw 0
clk_fw dw 0
rt_ch db 0
rt_cl db 0
rt_dh db 0
rt_dl db 0
rd_cx dw 0
rd_dx dw 0
rd_ot dw 0
ts_h db 0
ts_m db 0
ts_s db 0
ei_n dw 0
ei_bad dw 0
ei_first dw 0
ei_ah db 0
r09_bad dw 0
r09_n dw 0
rcode db 0
rname dw 0
sv_ss dw 0
sv_sp dw 0
old67 dw 0
old69 dw 0
sv_m21 db 0
sv_mA1 db 0
rs_m21 db 0
rs_mA1 db 0
notick db 0
norst db 0
resets dw 0
n_pass dw 0
n_fail dw 0
n_skip dw 0
logp dw logbuf
srcl dd 0
dstl dd 0
xl dd 0
bufal dd 0
bufbl dd 0
gdt87 times 48 db 0
align 2
buf_a times 1024 db 0
buf_b times 1024 db 0
logbuf times LOGSZ + 16 db 0
