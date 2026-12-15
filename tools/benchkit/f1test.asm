; SPDX-License-Identifier: MIT
; F1TEST.COM - Atlas 286 F1 keyboard / interrupt-plumbing test for DOS. Own code (D2). Build: nasm -f bin f1test.asm -o F1TEST.COM   (cpu 286)
; Usage: F1TEST        automatic: scan codes are injected through the 8042 (command D2h "write output buffer", then the byte on port 60h) so that IRQ1 runs the BIOS's REAL INT 09h; the
;                      results are read back through INT 16h and the BDA. Prints PASS / FAIL / SKIP and writes F1TEST.LOG on the current drive.
;        F1TEST /C     injects Ctrl-Alt-Del and waits; the machine must reset (see runcad.sh)
;        F1TEST /K     interactive: every key is echoed as the INT 16h AH=10h word with 40:17, 40:18, 40:96; Ctrl-Break (INT 1Bh), Print Screen (INT 05h) and SysRq (INT 15h AX=8500h)
;                      are announced by hooks; Esc leaves. For a person at the keyboard (iron spot check).
; An 8042 that ignores D2h (the original AT 8042 had no such command) makes every injected test SKIP with the reason: could-not-run, never a pass.
        cpu 286
        bits 16
        org 0x100
LOGSZ   equ 7000
start:  cld
        mov si, 0x81
.cl:    lodsb
        cmp al, 13
        je .go
        cmp al, '/'
        jne .cl
        lodsb
        or al, 0x20
        cmp al, 'k'
        jne .ck
        jmp keys
.ck:    cmp al, 'c'
        jne .cl
        jmp cad
.go:    mov si, s_banner
        call puts
        mov ax, 0x40
        mov es, ax
        mov al, [es:0x17]
        mov [sv17], al
        mov al, [es:0x96]
        mov [sv96], al
        call drain
        ; ---- probe: does the 8042 take D2h? inject 'a' make and break, expect 1E61
        mov al, 0x1E
        call inject
        mov al, 0x9E
        call inject
        call settle
        mov ah, 0x11
        int 0x16
        jz .nod2
        call drain
        mov byte [d2ok], 1
        jmp short .run
.nod2:  mov si, s_nod2
        call puts
.run:   mov word [rp], rectab
.next:  mov bx, [rp]
        cmp word [bx], 0
        je .specials
        call runrec
        jmp .next
.specials:
        call t_break
        call t_dosbrk
        call t_prtsc
        call t_sysrq
        call t_pause
        call t_full
        call t_typem
        call t_irq9
        call t_int13
        call t_store
        mov al, [sv17]
        mov [es:0x17], al
        mov al, [sv96]
        mov [es:0x96], al
        call drain
        mov si, s_sum
        call puts
        mov ax, [npass]
        call pdec
        mov si, s_sum2
        call puts
        mov ax, [nfail]
        call pdec
        mov si, s_sum3
        call puts
        mov ax, [nskip]
        call pdec
        call crlf
        call flush
        mov ax, 0x4C00
        cmp word [nfail], 0
        je .ex
        mov al, 1
.ex:    int 0x21

; ----------------------------------------------------------------------------------------------------- output
putc:   push ax
        push bx
        push dx
        mov bx, [logp]
        cmp bx, logbuf + LOGSZ - 1
        jae .nolog
        mov [bx], al
        inc word [logp]
.nolog: mov dl, al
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
phex8:  push ax
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     jmp putc
phex16: push ax
        mov al, ah
        call phex8
        pop ax
        jmp phex8
pdec:   xor dx, dx
        mov cx, 10
        div cx
        push dx
        test ax, ax
        jz .l
        call pdec
.l:     pop ax
        add al, '0'
        jmp putc
flush:  mov dx, s_logname
        xor cx, cx
        mov ah, 0x3C
        int 0x21
        jc .r
        mov bx, ax
        mov cx, [logp]
        sub cx, logbuf
        mov dx, logbuf
        mov ah, 0x40
        int 0x21
        mov ah, 0x3E
        int 0x21
.r:     ret
; head_*: "PASS name" / "FAIL name" / "SKIP name" (SI = name); callers print details after
head_pass:
        inc word [npass]
        push si
        mov si, s_pass
        jmp short head
head_fail:
        inc word [nfail]
        push si
        mov si, s_fail
        jmp short head
head_skip:
        inc word [nskip]
        push si
        mov si, s_skip
head:   call puts
        pop si
        jmp puts

; ----------------------------------------------------------------------------------------------------- keyboard helpers
; inject: AL = scan byte -> 8042 output buffer (as if the keyboard sent it) -> IRQ1. Bounded waits; CF set = the controller did not take it.
inject: push ax
        push cx
        mov ah, al
        xor cx, cx
.a:     in al, 0x64
        test al, 2
        loopnz .a
        jnz .bad
        mov al, 0xD2
        out 0x64, al
        xor cx, cx
.b:     in al, 0x64
        test al, 2
        loopnz .b
        jnz .bad
        mov al, ah
        out 0x60, al
        xor cx, cx
.c:     in al, 0x64             ; wait for the BIOS to take it (OBF clear), bounded
        test al, 1
        loopnz .c
        pop cx
        pop ax
        clc
        ret
.bad:   pop cx
        pop ax
        stc
        ret
injs:   lodsb                   ; inject CX bytes from DS:SI
        call inject
        loop injs
        ret
settle: push ax                 ; about 3 ticks: the BIOS has long finished
        push bx
        mov ax, 0x40
        mov es, ax
        mov bx, [es:0x6C]
        add bx, 3
.w:     mov ax, [es:0x6C]
        sub ax, bx
        js .w
        pop bx
        pop ax
        ret
drain:  mov ah, 0x11
        int 0x16
        jz .r
        mov ah, 0x10
        int 0x16
        jmp drain
.r:     ret

; ----------------------------------------------------------------------------------------------------- table-driven records
; record: dw name | db readmode (0 = AH 00h, 1 = AH 10h), db 40:17 before | db n, bytes injected | db nwords, dw words | db nchecks, (db bda offset, db mask, db value)*
runrec: mov bx, [rp]
        mov ax, [bx]
        mov [curname], ax
        mov al, [bx + 2]
        mov [rmode], al
        mov al, [bx + 3]
        mov [es:0x17], al
        mov byte [es:0x18], 0
        and byte [es:0x96], 0xE0
        mov byte [es:0x19], 0
        mov cl, [bx + 4]
        xor ch, ch
        lea si, [bx + 5]
        mov dx, si
        add dx, cx
        mov [pexp], dx                  ; -> the word-count byte
        mov di, dx
        mov al, [di]
        xor ah, ah
        shl ax, 1
        inc di
        add di, ax
        mov [pchk], di                  ; -> the check-count byte
        mov al, [di]
        xor ah, ah
        mov dx, ax
        shl ax, 1
        add ax, dx
        inc di
        add di, ax
        mov [rnext], di                 ; -> the next record
        cmp byte [d2ok], 0
        jne .inj
        mov si, [curname]
        call head_skip
        mov si, s_skip_nod2
        call puts
        call crlf
        jmp .fin
.inj:   call injs
        call settle
        mov si, [pexp]
        mov al, [si]
        xor ah, ah
        mov [exp_n], ax
        inc si
        mov byte [bad], 0
        xor di, di                      ; words seen
.rd:    mov ah, 0x11
        cmp byte [rmode], 0
        jne .pk
        mov ah, 1
.pk:    int 0x16
        jz .rdone
        mov ah, 0x10
        cmp byte [rmode], 0
        jne .rw
        xor ah, ah
.rw:    int 0x16
        cmp di, [exp_n]
        jae .extra
        mov bx, di
        shl bx, 1
        cmp ax, [si + bx]
        je .okw
        mov [got_w], ax
        mov ax, [si + bx]
        mov [want_w], ax
        mov byte [bad], 1
.okw:   inc di
        jmp .rd
.extra: mov [got_w], ax
        mov word [want_w], 0
        mov byte [bad], 2
        inc di
        jmp .rd
.rdone: cmp di, [exp_n]
        jae .cnt
        mov byte [bad], 3
.cnt:   mov si, [pchk]
        lodsb
        mov cl, al
        xor ch, ch
        jcxz .rep
.chk:   lodsb
        mov bl, al
        xor bh, bh
        mov ah, [es:bx]                 ; BDA 40:xx
        lodsb
        and ah, al
        lodsb
        cmp ah, al
        je .cn
        cmp byte [bad], 0
        jne .cn
        mov byte [bad], 4
        mov [got_w], bx
        mov al, ah
        xor ah, ah
        mov [want_w], ax
.cn:    loop .chk
.rep:   mov si, [curname]
        cmp byte [bad], 0
        jne .fail
        call head_pass
        call crlf
        jmp .fin
.fail:  call head_fail
        mov si, s_det
        call puts
        mov al, [bad]
        add al, '0'
        call putc
        mov al, ' '
        call putc
        mov ax, [got_w]
        call phex16
        mov al, '/'
        call putc
        mov ax, [want_w]
        call phex16
        mov si, s_nseen
        call puts
        mov ax, di
        call phex8
        call crlf
.fin:   mov bx, [rnext]
        mov [rp], bx
        mov byte [es:0x17], 0
        mov byte [es:0x18], 0
        and byte [es:0x96], 0xE0
        mov byte [es:0x19], 0
        call drain
        ret

; Records. Scan codes: 1D Ctrl, 2A Shift, 38 Alt, 45 NumLock, 4F/50/51 keypad 1/2/3, 4B keypad 4, 52 keypad 0.
%macro BY 1+
        db %%e - %%s
%%s:    db %1
%%e:
%endmacro
%macro WD 1+
        db (%%e - %%s) / 2
%%s:    dw %1
%%e:
%endmacro
rectab:
        dw n_a
        db 0, 0x00
        BY 0x1E, 0x9E
        WD 0x1E61
        db 0
        dw n_kp0
        db 0, 0x00
        BY 0x4B, 0xCB, 0x4A, 0xCA, 0x4E, 0xCE
        WD 0x4B00, 0x4A2D, 0x4E2B
        db 0
        dw n_kp1
        db 0, 0x20
        BY 0x4B, 0xCB, 0x4F, 0xCF, 0x52, 0xD2, 0x53, 0xD3
        WD 0x4B34, 0x4F31, 0x5230, 0x532E
        db 0
        dw n_kp2
        db 0, 0x20
        BY 0x2A, 0x4B, 0xCB, 0xAA
        WD 0x4B00
        db 0
        dw n_kp3
        db 0, 0x00
        BY 0x2A, 0x4B, 0xCB, 0xAA
        WD 0x4B34
        db 0
        dw n_kp4
        db 0, 0x00
        BY 0x1D, 0x4B, 0xCB, 0x4D, 0xCD, 0x4F, 0xCF, 0x51, 0xD1, 0x47, 0xC7, 0x49, 0xC9, 0x9D
        WD 0x7300, 0x7400, 0x7500, 0x7600, 0x7700, 0x8400
        db 0
        dw n_gray1
        db 1, 0x20
        BY 0xE0, 0x4B, 0xE0, 0xCB, 0xE0, 0x2A, 0xE0, 0x48, 0xE0, 0xC8, 0xE0, 0xAA
        WD 0x4BE0, 0x48E0
        db 0
        dw n_gray2
        db 0, 0x20
        BY 0xE0, 0x4B, 0xE0, 0xCB, 0xE0, 0x1C, 0xE0, 0x9C, 0xE0, 0x35, 0xE0, 0xB5
        WD 0x4B00, 0x1C0D, 0x352F
        db 0
        dw n_gray3
        db 1, 0x00
        BY 0xE0, 0x1C, 0xE0, 0x9C, 0xE0, 0x35, 0xE0, 0xB5
        WD 0xE00D, 0xE02F
        db 0
        dw n_f1
        db 1, 0x00
        BY 0x3B, 0xBB, 0x2A, 0x3B, 0xBB, 0xAA, 0x1D, 0x3B, 0xBB, 0x9D, 0x38, 0x3B, 0xBB, 0xB8, 0x44, 0xC4, 0x2A, 0x44, 0xC4, 0xAA
        WD 0x3B00, 0x5400, 0x5E00, 0x6800, 0x4400, 0x5D00
        db 0
        dw n_f11
        db 1, 0x00
        BY 0x57, 0xD7, 0x58, 0xD8, 0x2A, 0x57, 0xD7, 0x58, 0xD8, 0xAA, 0x1D, 0x57, 0xD7, 0x58, 0xD8, 0x9D, 0x38, 0x57, 0xD7, 0x58, 0xD8, 0xB8
        WD 0x8500, 0x8600, 0x8700, 0x8800, 0x8900, 0x8A00, 0x8B00, 0x8C00
        db 0
        dw n_f11b
        db 0, 0x00
        BY 0x57, 0xD7, 0x1E, 0x9E, 0x58, 0xD8
        WD 0x1E61
        db 0
        dw n_altnum
        db 0, 0x00
        BY 0x38, 0x4F, 0xCF, 0x50, 0xD0, 0x51, 0xD1, 0xB8
        WD 0x007B
        db 0
        dw n_altnum2
        db 1, 0x00
        BY 0x38, 0x4B, 0xCB, 0x4B, 0xCB, 0xB8, 0x38, 0xE0, 0x4B, 0xE0, 0xCB, 0xB8
        WD 0x002C, 0x9B00
        db 0
        dw n_ins
        db 0, 0x00
        BY 0x52, 0xD2
        WD 0x5200
        db 1, 0x17, 0x80, 0x80
        dw n_rt
        db 0, 0x00
        BY 0xE0, 0x38, 0x38
        db 0
        db 3, 0x17, 0x08, 0x08, 0x96, 0x08, 0x08, 0x18, 0x02, 0x02
        dw n_rt2
        db 0, 0x00
        BY 0xE0, 0x38, 0x38, 0xB8
        db 0
        db 3, 0x17, 0x08, 0x08, 0x96, 0x08, 0x08, 0x18, 0x02, 0x00
        dw n_rt3
        db 0, 0x00
        BY 0xE0, 0x38, 0x38, 0xB8, 0xE0, 0xB8
        db 0
        db 3, 0x17, 0x08, 0x00, 0x96, 0x08, 0x00, 0x18, 0x02, 0x00
        dw n_ctl
        db 0, 0x00
        BY 0xE0, 0x1D, 0x1D
        db 0
        db 3, 0x17, 0x04, 0x04, 0x96, 0x04, 0x04, 0x18, 0x01, 0x01
        dw n_ctl2
        db 0, 0x00
        BY 0xE0, 0x1D, 0x1D, 0x9D
        db 0
        db 3, 0x17, 0x04, 0x04, 0x96, 0x04, 0x04, 0x18, 0x01, 0x00
        dw n_ctl3
        db 0, 0x00
        BY 0xE0, 0x1D, 0x1D, 0x9D, 0xE0, 0x9D
        db 0
        db 3, 0x17, 0x04, 0x00, 0x96, 0x04, 0x00, 0x18, 0x01, 0x00
        dw n_enh
        db 0, 0x00
        BY 0xE0, 0x4B, 0xE0, 0xCB
        WD 0x4B00
        db 1, 0x96, 0x10, 0x10
        dw n_win
        db 0, 0x00
        BY 0xE0, 0x5B, 0xE0, 0xDB, 0xE0, 0x10, 0xE0, 0x90
        db 0
        db 0
        dw n_b1
        db 0, 0x00
        BY 0x2A, 0x0F, 0x8F, 0xAA
        WD 0x0F00
        db 0
        dw n_b2
        db 0, 0x00
        BY 0x1D, 0x0E, 0x8E, 0x9D, 0x1D, 0x1C, 0x9C, 0x9D
        WD 0x0E7F, 0x1C0A
        db 0
        dw n_b3
        db 0, 0x00
        BY 0x1D, 0x03, 0x83, 0x9D, 0x1D, 0x1A, 0x9A, 0x9D, 0x1D, 0x2B, 0xAB, 0x9D
        WD 0x0300, 0x1A1B, 0x2B1C
        db 0
        dw n_b4
        db 1, 0x00
        BY 0x38, 0x01, 0x81, 0xB8, 0x38, 0x0E, 0x8E, 0xB8, 0x38, 0x1C, 0x9C, 0xB8, 0x38, 0x0F, 0x8F, 0xB8
        WD 0x0100, 0x0E00, 0x1C00, 0xA500
        db 0
        dw n_b5
        db 0, 0x00
        BY 0x38, 0x02, 0x82, 0xB8, 0x38, 0x0B, 0x8B, 0xB8, 0x38, 0x0C, 0x8C, 0xB8, 0x38, 0x0D, 0x8D, 0xB8
        WD 0x7800, 0x8100, 0x8200, 0x8300
        db 0
        dw n_b6
        db 0, 0x00
        BY 0x38, 0x27, 0xA7, 0xB8, 0x38, 0x35, 0xB5, 0xB8, 0x38, 0x1A, 0x9A, 0xB8, 0x38, 0x2B, 0xAB, 0xB8
        WD 0x2700, 0x3500, 0x1A00, 0x2B00
        db 0
        dw n_b7
        db 0, 0x00
        BY 0x38, 0x0F, 0x8F, 0xB8, 0x1D, 0x0F, 0x8F, 0x9D, 0x1E, 0x9E
        WD 0x1E61
        db 0
        dw 0

; ----------------------------------------------------------------------------------------------------- hook-based tests
t_break:                                ; Ctrl + ScrollLock: INT 1Bh once, 40:71 bit 7, buffer = 0000
        mov si, n_brk
        cmp byte [d2ok], 0
        jne .go
        jmp skipnod2
.go:    call flush
        call hook1b
        call drain
        mov byte [es:0x71], 0
        mov byte [es:0x17], 0
        mov word [cnt1b], 0
        mov al, 0x1E
        call inject
        mov al, 0x9E
        call inject
        mov al, 0x1D
        call inject
        mov al, 0x46
        call inject
        mov al, 0xC6
        call inject
        mov al, 0x9D
        call inject
        call settle
        call unhook1b
        mov word [got_w], 0xFFFF        ; (nothing in the buffer at all)
        mov ah, 0x11
        int 0x16
        jz .nw
        mov ah, 0x10
        int 0x16
        mov [got_w], ax                 ; the flush removed the 'a': the first word must be 0000
.nw:    call drain
        mov si, n_brk
        cmp word [cnt1b], 1
        jne .bad
        test byte [es:0x71], 0x80
        jz .bad
        cmp word [got_w], 0
        jne .bad
        test byte [es:0x17], 0x10
        jnz .bad
        call head_pass
        jmp crlf
.bad:   call head_fail
        mov si, s_det
        call puts
        mov ax, [cnt1b]
        call phex16
        mov al, '/'
        call putc
        mov ax, [got_w]
        call phex16
        jmp crlf
t_dosbrk:                               ; the DOS side of Ctrl-Break: DOS's own INT 1Bh handler (not hooked here) must turn the BIOS's INT 1Bh into INT 23h at the next DOS call; our INT 23h handler counts and returns
        mov si, n_dbrk
        cmp byte [d2ok], 0
        jne .go
        jmp skipnod2
.go:    call drain
        mov word [cnt23], 0
        push es
        mov ax, 0x3523
        int 0x21
        mov [old23], bx
        mov [old23 + 2], es
        pop es
        mov dx, h23
        mov ax, 0x2523
        int 0x21
        mov al, 0x1D
        call inject
        mov al, 0x46
        call inject
        mov al, 0xC6
        call inject
        mov al, 0x9D
        call inject
        call settle
        mov cx, 20
.l:     mov ah, 0x0B                    ; a DOS character-I/O call: the place DOS looks at its break flag
        int 0x21
        loop .l
        push ds
        lds dx, [old23]
        mov ax, 0x2523
        int 0x21
        pop ds
        call drain
        mov si, n_dbrk
        cmp word [cnt23], 1
        jb .bad
        call head_pass
        mov si, s_dbrk_ok
        call puts
        jmp crlf
.bad:   call head_fail
        mov si, s_det
        call puts
        mov ax, [cnt23]
        call phex16
        jmp crlf
h23:    inc word [cs:cnt23]
        iret
old23:  dd 0
t_prtsc:                                ; E0 2A E0 37 ... : INT 05h once, interrupts on in it, 50:00 = 0 inside and 0 after (M17 B2-04: the key never touches 50:00; D146/D144: fixture invalidated by an intentional contract change (D143 T-08, D154-delegated 4b); semantic assertion retained; no acceptance threshold relaxed. Through M16 (and for a -DM17_NO_PRTSC image) the expectation was 1 inside, 0 after; this tool cannot tell the image, so it states the M17 one, 2026-10-24)
        mov si, n_prt
        cmp byte [d2ok], 0
        jne .go
        jmp skipnod2
.go:    call drain
        mov word [cnt05], 0
        call hook05
        mov ax, 0x50
        mov es, ax
        mov byte [es:0], 0
        mov ax, 0x40
        mov es, ax
        mov si, prtseq
        mov cx, 8
        call injs
        call settle
        call unhook05
        mov ax, 0x50
        mov es, ax
        mov al, [es:0]
        mov [after05], al
        mov ax, 0x40
        mov es, ax
        mov ah, 0x11
        int 0x16
        pushf
        call drain
        popf
        mov si, n_prt
        jnz .bad                        ; nothing may be stored
        cmp word [cnt05], 1
        jne .bad
        test byte [in05], 0x02          ; IF was set when INT 05h was entered
        jz .bad
        cmp byte [st05], 0
        jne .bad
        cmp byte [after05], 0
        jne .bad
        call head_pass
        jmp crlf
.bad:   call head_fail
        mov si, s_det
        call puts
        mov ax, [cnt05]
        call phex16
        mov al, ' '
        call putc
        mov al, [in05]
        xor ah, ah
        call phex16
        mov al, ' '
        call putc
        mov al, [st05]
        xor ah, ah
        call phex16
        mov al, ' '
        call putc
        mov al, [after05]
        xor ah, ah
        call phex16
        jmp crlf
prtseq: db 0xE0, 0x2A, 0xE0, 0x37, 0xE0, 0xB7, 0xE0, 0xAA
t_sysrq:                                ; 54h make + repeat + break: INT 15h AX=8500h once, 8501h once; nothing stored
        mov si, n_sq
        cmp byte [d2ok], 0
        jne .go
        jmp skipnod2
.go:    call drain
        mov word [cnt85], 0
        call hook15
        mov al, 0x54
        call inject
        mov al, 0x54
        call inject
        mov al, 0xD4
        call inject
        call settle
        call unhook15
        mov ah, 0x11
        int 0x16
        pushf
        call drain
        popf
        mov si, n_sq
        jnz .bad
        cmp word [cnt85], 0x0101        ; low byte = number of 8500h calls, high byte = number of 8501h calls
        jne .bad
        call head_pass
        jmp crlf
.bad:   call head_fail
        mov si, s_det
        call puts
        mov ax, [cnt85]
        call phex16
        jmp crlf
t_pause:                                ; Ctrl-NumLock: the BIOS waits INSIDE INT 09h until another key; INT 1Ch injects that key on tick 6 (and its break on tick 8)
        mov si, n_pause
        cmp byte [d2ok], 0
        jne .go
        jmp skipnod2
.go:    call flush                      ; (the log is on disk before a test that could hang)
        call drain
        mov byte [es:0x17], 0
        mov byte [es:0x18], 0
        mov word [tick1c], 0
        mov byte [relsent], 0
        mov byte [heldseen], 0
        call hook1c
        mov bx, [es:0x6C]
        mov [t_before], bx
        mov al, 0x1D
        call inject
        mov al, 0x45
        call inject                     ; IRQ1 here (86Box delivers it a little later than the OUT): INT 09h spins until the hook releases it
        call settle                     ; (this loop is where the machine stalls; the hook looks at 40:18 on tick 5 and injects on tick 6)
        call settle
        mov bx, [es:0x6C]
        sub bx, [t_before]
        mov [t_waited], bx
        mov al, [es:0x18]
        mov [bdav], al
        call settle
        mov al, 0x9D
        call inject
        mov al, 0xC5
        call inject
        call settle
        call unhook1c
        mov ah, 0x11
        int 0x16
        pushf
        call drain
        popf
        mov si, n_pause
        jnz .bad                        ; the releasing key must not be stored
        cmp byte [heldseen], 0
        je .bad                         ; on tick 5 the hold bit (40:18.3) was NOT set: the BIOS was not waiting
        test byte [bdav], 0x08
        jnz .bad                        ; still held
        cmp byte [relsent], 0
        je .bad
        call head_pass
        mov si, s_pause_ok
        call puts
        mov ax, [t_waited]
        call phex16
        jmp crlf
.bad:   call head_fail
        mov si, s_det
        call puts
        mov ax, [t_waited]
        call phex16
        mov al, ' '
        call putc
        mov al, [bdav]
        mov ah, 0
        call phex16
        mov al, ' '
        call putc
        mov ax, [tick1c]
        call phex16
        mov al, ' '
        call putc
        mov al, [relsent]
        xor ah, ah
        call phex16
        mov al, ' '
        call putc
        mov al, [heldseen]
        xor ah, ah
        call phex16
        mov al, ' '
        call putc
        mov al, [es:0x17]
        xor ah, ah
        call phex16
        jmp crlf
t_full:                                 ; 16 'a' with nothing reading: the ring keeps 15 (the 16th is dropped with a beep, which is for the ear: not judged here)
        mov si, n_full
        cmp byte [d2ok], 0
        jne .go
        jmp skipnod2
.go:    call drain
        mov cx, 16
.l:     mov al, 0x1E
        call inject
        mov al, 0x9E
        call inject
        loop .l
        call settle
        xor di, di
.c:     mov ah, 0x11
        int 0x16
        jz .d
        mov ah, 0x10
        int 0x16
        cmp ax, 0x1E61
        jne .bad
        inc di
        jmp .c
.d:     mov si, n_full
        cmp di, 15
        jne .bad
        call head_pass
        mov si, s_full_ear
        call puts
        jmp crlf
.bad:   call drain
        mov si, n_full
        call head_fail
        mov al, ' '
        call putc
        mov ax, di
        call phex16
        jmp crlf
t_typem:                                ; INT 16h AH=03h: the keyboard command F3h + data byte through the BIOS's ACK-driven exchange; ends within 3 s without an error bit; nothing in the buffer
        mov si, n_typ
        call drain
        mov byte [es:0x97], 0
        mov ax, 0x0305
        mov bx, 0x010C
        int 0x16
        mov bx, [es:0x6C]
        add bx, 55
.w:     test byte [es:0x97], 0x40
        jz .d
        mov ax, [es:0x6C]
        sub ax, bx
        js .w
.d:     mov al, [es:0x97]
        mov [bdav], al
        mov ah, 0x11
        int 0x16
        pushf
        call drain
        popf
        mov si, n_typ
        jnz .bad
        test byte [bdav], 0xC0
        jnz .bad
        call head_pass
        mov si, s_typ_ok
        call puts
        jmp crlf
.bad:   call head_fail
        mov si, s_det
        call puts
        mov al, [bdav]
        mov ah, 0
        call phex16
        jmp crlf
t_irq9: mov si, n_irq9                  ; software INT 71h (there is no IRQ9 source here): the BIOS must end it on the slave and call INT 0Ah
        mov word [cnt0a], 0
        call hook0a
        mov ax, 0x1234
        mov bx, 0x5678
        int 0x71
        mov [got_w], ax
        mov [want_w], bx
        call unhook0a
        mov si, n_irq9
        cmp word [cnt0a], 1
        jne .bad
        cmp word [got_w], 0x1234
        jne .bad
        cmp word [want_w], 0x5678
        jne .bad
        call head_pass
        mov si, s_irq9_ok
        call puts
        jmp crlf
.bad:   call head_fail
        mov si, s_det
        call puts
        mov ax, [cnt0a]
        call phex16
        jmp crlf
t_int13:                                ; INT 13h AH=09h on the first hard disk: success; AH=05h: 0Ch, CF set (needs an ATA disk: SKIP without one)
        mov si, n_13
        cmp byte [es:0x75], 0
        jne .go
        call head_skip
        mov si, s_nohd
        call puts
        jmp crlf
.go:    mov ax, 0x0900
        mov dx, 0x0080
        stc
        int 0x13
        mov bl, ah
        mov bh, 0
        jc .bad
        test bl, bl
        jnz .bad
        mov ax, 0x0500
        mov dx, 0x0080
        mov cx, 1
        mov bx, 0
        mov es, bx
        clc
        int 0x13
        mov bx, 0x40
        mov es, bx
        jnc .bad
        cmp ah, 0x0C
        jne .bad
        mov si, n_13
        call head_pass
        jmp crlf
.bad:   mov si, n_13
        call head_fail
        mov si, s_det
        call puts
        mov al, ah
        mov ah, 0
        call phex16
        mov ax, 0x40
        mov es, ax
        jmp crlf
t_store:                                ; INT 16h AH=05h CX = key word: stored (AL=0) and read back by AH=10h; AH=12h shows 40:17 in AL
        mov si, n_st
        call drain
        mov ax, 0x0500
        mov cx, 0x1E61
        int 0x16
        mov bl, al
        mov ah, 0x11                    ; peek first: a BIOS without AH=05h leaves the ring empty and AH=10h would wait for ever
        int 0x16
        jz .bad
        mov ah, 0x10
        int 0x16
        mov si, n_st
        test bl, bl
        jnz .bad
        cmp ax, 0x1E61
        jne .bad
        mov byte [es:0x17], 0x2A
        mov ah, 0x12
        int 0x16
        cmp al, 0x2A
        jne .bad
        mov byte [es:0x17], 0
        call head_pass
        jmp crlf
.bad:   mov byte [es:0x17], 0
        call head_fail
        jmp crlf
skipnod2:
        call head_skip
        push si
        mov si, s_skip_nod2
        call puts
        pop si
        jmp crlf

; ----------------------------------------------------------------------------------------------------- hooks (installed for one test, restored after)
%macro HOOK 3                           ; name, vector, handler
hook%1: push es
        xor ax, ax
        mov es, ax
        mov ax, [es:%2 * 4]
        mov [old%1], ax
        mov ax, [es:%2 * 4 + 2]
        mov [old%1 + 2], ax
        cli
        mov word [es:%2 * 4], %3
        mov [es:%2 * 4 + 2], cs
        sti
        pop es
        ret
unhook%1:
        push es
        xor ax, ax
        mov es, ax
        cli
        mov ax, [old%1]
        mov [es:%2 * 4], ax
        mov ax, [old%1 + 2]
        mov [es:%2 * 4 + 2], ax
        sti
        pop es
        ret
old%1:  dd 0
%endmacro
        HOOK 1b, 0x1B, h1b
        HOOK 05, 0x05, h05
        HOOK 15, 0x15, h15
        HOOK 1c, 0x1C, h1c
        HOOK 0a, 0x0A, h0a
h1b:    inc word [cs:cnt1b]
        iret
h05:    inc word [cs:cnt05]
        push bp
        mov bp, sp
        mov ax, [bp + 6]                ; the flags INT 05h was entered with: IF = bit 9 -> bit 1 of the high byte
        mov [cs:in05], ah
        pop bp
        push ds
        push ax
        mov ax, 0x50
        mov ds, ax
        mov al, [0]
        mov [cs:st05], al
        pop ax
        pop ds
        iret
h15:    cmp ax, 0x8500
        je .a
        cmp ax, 0x8501
        je .b
        jmp far [cs:old15]
.a:     inc byte [cs:cnt85]
        xor ah, ah
        clc
        retf 2
.b:     inc byte [cs:cnt85 + 1]
        xor ah, ah
        clc
        retf 2
h0a:    inc word [cs:cnt0a]
        iret
h1c:    pushf
        push ax
        push cx
        inc word [cs:tick1c]
        cmp word [cs:tick1c], 6
        jne .n5
        mov al, 0x1E                    ; the releasing key (make)
        call h1c_inj
        mov byte [cs:relsent], 1
        jmp short .x
.n5:    cmp word [cs:tick1c], 5
        jne .n8
        push es
        mov ax, 0x40
        mov es, ax
        mov al, [es:0x18]
        and al, 8
        mov [cs:heldseen], al
        pop es
        jmp short .x
.n8:    cmp word [cs:tick1c], 8
        jne .x
        mov al, 0x9E                    ; ... and its break
        call h1c_inj
.x:     pop cx
        pop ax
        popf
        jmp far [cs:old1c]
h1c_inj:
        push ax
        xor cx, cx
.a:     in al, 0x64
        test al, 2
        loopnz .a
        mov al, 0xD2
        out 0x64, al
        xor cx, cx
.b:     in al, 0x64
        test al, 2
        loopnz .b
        pop ax
        out 0x60, al
        ret

; ----------------------------------------------------------------------------------------------------- /C Ctrl-Alt-Del
; Injects Ctrl, Alt, Del (E0 53) through the 8042 and waits about 4 s. If the BIOS's chord works the machine resets and this program never gets past the wait; AUTOEXEC.BAT (tools/benchkit/runcad.sh) records the reset
; with a flag file. If control comes back the chord did NOT reset: prints FAIL.
cad:    mov ax, 0x40
        mov es, ax
        mov si, s_cad
        call puts
        mov al, 0x1D
        call inject
        mov al, 0x38
        call inject
        mov al, 0xE0
        call inject
        mov al, 0x53
        call inject
        mov bx, [es:0x6C]
        add bx, 80
.w:     mov ax, [es:0x6C]
        sub ax, bx
        js .w
        mov si, s_cadno
        call puts
        mov ax, 0x4C01
        int 0x21

; ----------------------------------------------------------------------------------------------------- /K interactive
keys:   mov si, s_kbanner
        call puts
        call hook1b
        call hook05
        call hook15
        mov ax, 0x40
        mov es, ax
        mov word [cnt1b], 0
        mov word [cnt05], 0
        mov word [cnt85], 0
        mov bx, 0xFFFF
.k:     mov ax, [cnt1b]
        cmp ax, [seen1b]
        je .n1
        mov [seen1b], ax
        mov si, s_kbrk
        call puts
.n1:    mov ax, [cnt05]
        cmp ax, [seen05]
        je .n2
        mov [seen05], ax
        mov si, s_kprt
        call puts
.n2:    mov al, [cnt85]
        cmp al, [seen85]
        je .n3
        mov [seen85], al
        mov si, s_ksq
        call puts
.n3:    mov ah, 0x11
        int 0x16
        jz .k
        mov ah, 0x10
        int 0x16
        mov [got_w], ax
        mov si, s_kw
        call puts
        mov ax, [got_w]
        call phex16
        mov si, s_k17
        call puts
        mov al, [es:0x17]
        mov ah, 0
        call phex8
        mov si, s_k18
        call puts
        mov al, [es:0x18]
        call phex8
        mov si, s_k96
        call puts
        mov al, [es:0x96]
        call phex8
        mov si, s_k97
        call puts
        mov al, [es:0x97]
        call phex8
        mov si, s_k71
        call puts
        mov al, [es:0x71]
        call phex8
        call crlf
        cmp word [got_w], 0x011B
        jne .k
        call unhook1b
        call unhook05
        call unhook15
        mov ax, 0x4C00
        int 0x21

; ----------------------------------------------------------------------------------------------------- data
s_banner: db 'F1TEST: Atlas 286 F1 keyboard / interrupt plumbing, keys injected through the 8042 (D2h) into the real INT 09h', 13, 10, 0
s_nod2: db 'SKIP: the 8042 did not pass an injected scan code (no D2h): every injected test below is could-not-run, not a pass', 13, 10, 0
s_skip_nod2: db ' (8042 takes no D2h: could-not-run)', 0
s_pass: db 'PASS ', 0
s_fail: db 'FAIL ', 0
s_skip: db 'SKIP ', 0
s_det: db ' | ', 0
s_nseen: db ' words seen ', 0
s_sum: db 'F1TEST: ', 0
s_sum2: db ' PASS, ', 0
s_sum3: db ' FAIL; SKIP count ', 0
s_pause_ok: db ' | held for ticks 0x', 0
s_full_ear: db ' | ring kept 15; the beep itself is for the ear (listen for one short tone on iron)', 0
s_typ_ok: db ' | F3h 2Ch exchange finished, no error bit', 0
s_dbrk_ok: db ' | DOS turned the BIOS INT 1Bh into INT 23h', 0
s_irq9_ok: db ' | INT 71h called INT 0Ah once, registers kept', 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_nohd: db ' (no hard disk)', 0
%else
s_nohd: db ' (no disk at 80h)', 0
%endif
s_kbanner: db 'F1TEST /K: press keys (keypad, gray keys, F11/F12 if present, Alt+keypad, Ctrl-Break, Print Screen, Pause, SysRq). Esc leaves.', 13, 10, 0
s_kw: db 'word ', 0
s_k17: db '  40:17 ', 0
s_k18: db ' 40:18 ', 0
s_k96: db ' 40:96 ', 0
s_k97: db ' 40:97 ', 0
s_k71: db ' 40:71 ', 0
s_kbrk: db '  >>> INT 1Bh called (Ctrl-Break)', 13, 10, 0
s_kprt: db '  >>> INT 05h called (Print Screen)', 13, 10, 0
s_ksq: db '  >>> INT 15h AX=8500h/8501h called (SysRq)', 13, 10, 0
s_cad: db 'F1TEST /C: injecting Ctrl-Alt-Del (the machine should reset now)', 13, 10, 0
s_cadno: db 'FAIL F1-31 Ctrl-Alt-Del did not reset', 13, 10, 0
s_logname: db 'F1TEST.LOG', 0
n_a: db 'F1-01 plain key through INT 09h', 0
n_kp0: db 'F1-02 keypad, Num Lock off: cursor codes, - and +', 0
n_kp1: db 'F1-03 keypad, Num Lock on: digits', 0
n_kp2: db 'F1-04 Num Lock on + Shift: cursor codes', 0
n_kp3: db 'F1-05 Num Lock off + Shift: digit', 0
n_kp4: db 'F1-06 Ctrl + keypad: Ctrl words', 0
n_gray1: db 'F1-07 gray cursor keys with fake shifts (AH=10h): scan + E0h', 0
n_gray2: db 'F1-08 gray keys as the 83-key view (AH=00h): 4B00 1C0D 352F', 0
n_gray3: db 'F1-09 gray Enter and gray / (AH=10h): E00D E02F', 0
n_f1: db 'F1-10 F1 / F10 plain, Shift, Ctrl, Alt', 0
n_f11: db 'F1-11 F11 / F12 plain, Shift, Ctrl, Alt (AH=10h)', 0
n_f11b: db 'F1-12 AH=00h skips F11 / F12', 0
n_b1: db 'F1b-01 Shift+Tab is 0F00', 0
n_b2: db 'F1b-02 Ctrl+Backspace 0E7F, Ctrl+Enter 1C0A', 0
n_b3: db 'F1b-03 Ctrl+2 0300, Ctrl+[ 1A1B, Ctrl+backslash 2B1C', 0
n_b4: db 'F1b-04 Alt+Esc 0100, Alt+Backspace 0E00, Alt+Enter 1C00, Alt+Tab A500', 0
n_b5: db 'F1b-05 Alt+1 7800, Alt+0 8100, Alt+- 8200, Alt+= 8300', 0
n_b6: db 'F1b-06 Alt+; 2700, Alt+/ 3500, Alt+[ 1A00, Alt+backslash 2B00', 0
n_b7: db 'F1b-07 AH=00h view skips Alt+Tab and Ctrl+Tab (enhanced-only words)', 0
n_altnum: db 'F1-13 Alt + keypad 1 2 3 = "{"', 0
n_altnum2: db 'F1-14 Alt + keypad 4 4 = ","; Alt + gray Left is 9B00', 0
n_ins: db 'F1-15 Ins (keypad 0): 5200, 40:17 bit 7', 0
n_rt: db 'F1-16 right Alt + left Alt held: 40:17.3, 40:96.3, 40:18.1', 0
n_rt2: db 'F1-17 left Alt released while the right is down: 40:17.3 stays, 40:18.1 clear', 0
n_rt3: db 'F1-17b both Alts released: all clear', 0
n_ctl: db 'F1-18 right Ctrl + left Ctrl held: 40:17.2, 40:96.2, 40:18.0', 0
n_ctl2: db 'F1-19 left Ctrl released while the right is down: 40:17.2 stays', 0
n_ctl3: db 'F1-19b both Ctrls released: all clear', 0
n_enh: db 'F1-20 enhanced keyboard noted (40:96 bit 4) after a gray key', 0
n_win: db 'F1-21 Windows / multimedia gray keys store nothing', 0
n_brk: db 'F1-22 Ctrl-Break: INT 1Bh once, 40:71 bit 7, buffer flushed to 0000', 0
n_dbrk: db 'F1-22b DOS sees Ctrl-Break: INT 23h (the ^C handler) runs at the next DOS call', 0
n_prt: db 'F1-23 Print Screen: INT 05h once, interrupts on in it, 50:00 = 1 inside and 0 after', 0
n_sq: db 'F1-24 SysRq: INT 15h AX=8500h once (repeat ignored), 8501h on release', 0
n_pause: db 'F1-25 Pause (Ctrl-NumLock): the BIOS holds until another key; the key is dropped', 0
n_full: db 'F1-26 buffer full: 15 keys kept, the 16th dropped', 0
n_typ: db 'F1-27 INT 16h AH=03h typematic set: ACK exchange ends, no error', 0
n_irq9: db 'F1-28 INT 71h calls INT 0Ah (software; no IRQ9 source on this machine)', 0
n_13: db 'F1-29 INT 13h AH=09h success, AH=05h = 0Ch on the hard disk', 0
n_st: db 'F1-30 INT 16h AH=05h store + AH=10h read back, AH=12h flags', 0
sv17: db 0
sv96: db 0
d2ok: db 0
rmode: db 0
bad: db 0
bad_i: dw 0
npass: dw 0
nfail: dw 0
nskip: dw 0
curname: dw 0
recnext: dw 0
exp_n: dw 0
got_w: dw 0
want_w: dw 0
chk_off: dw 0
chk_got: dw 0
cnt1b: dw 0
cnt05: dw 0
cnt0a: dw 0
cnt23: dw 0
cnt85: dw 0
in05: db 0
after05: db 0
rp: dw 0
pexp: dw 0
pchk: dw 0
rnext: dw 0
st05: db 0
tick1c: dw 0
relsent: db 0
heldseen: db 0
t_before: dw 0
t_waited: dw 0
bdav: db 0
seen1b: dw 0
seen05: dw 0
seen85: db 0
logp: dw logbuf
logbuf: times LOGSZ db 0
