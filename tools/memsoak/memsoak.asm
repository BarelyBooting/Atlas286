; SPDX-License-Identifier: MIT
; MEMSOAK.COM - Atlas 286 extended-memory soak for the PB686 (80286 + DFI AT-RAMBANK, 2 MB parity at 100000h-2FFFFFh). Own code (MIT).
; Build: nasm -f bin memsoak.asm -o MEMSOAK.COM   (cpu 286; add -DBUG_MS_FLIP for the RED test build, see below)
; Purpose: hunt a suspected weak DRAM bit that raises the I/O channel check NMI ("E1").  Run unattended, e.g. by a DOS network daemon.
;   MEMSOAK [seconds] [outfile]     default 420 s, outfile C:\MSRESULT.TXT (APPENDED to; created if missing)
; Method: INT 15h AH=88h sizes extended memory; INT 15h AH=87h (the BIOS's own protected-mode block move) copies 32 KB chunks between a buffer in
; conventional memory and 100000h..100000h+size*1K-1.  One PASS = 11 phases, each writes the WHOLE range first and then reads it ALL back and compares:
;   phase 0 = 5555h words, phase 1 = AAAAh words, phase 2 = address-in-data (word = low 16 bits of its linear address XOR pass number),
;   phases 3..10 = walking ones per byte lane (low lane 1<<k, high lane rotated by 4, k=0..7, so every bit of both lanes is 1 once per pass).
; Passes loop until the BDA tick budget (40:6C) is spent.  Pass 1 is timed; a further pass starts only if (elapsed + longest pass so far) fits the budget.
; Pass 1 itself cannot be predicted: if the budget runs out during pass 1 it stops at the next phase boundary (result=INCOMPLETE, exit 4).
; Mismatches: the first 16 are recorded (linear address, expected, found, xor), the pass runs on to its end.  An 87h error (CF or AH<>0) stops the run.
; Output (<= about 2 KB): one summary line, then one line per failure / the error, written to STDOUT and appended to the outfile (file closed, then INT 21h AH=0Dh):
;   MEMSOAK v1 date=YYYY-MM-DD time=HH:MM:SS ext=<KB> passes=<n completed> secs=<n> bytes=<bytes compared> fails=<mismatching words> result=PASS|FAIL|ERROR|REFUSED|INCOMPLETE
; Exit: 0 PASS, 1 FAIL, 2 ERROR (87h failed / no extended memory), 3 REFUSED (an XMS driver answers INT 2Fh AX=4300h with AL=80h), 4 INCOMPLETE, 9 usage.
; A mismatch plus a later 87h error reports FAIL (the finding outranks the stop); the ERR line is still printed.
; An NMI (parity / IOCHK) halts the machine in the BIOS, which prints the address; this program never touches port 61h or the NMI mask.
; -DBUG_MS_FLIP (RED test build only): xor one word of the read-back buffer with 0100h after the SECOND block of pass 1 phase 0 is read (address 108000h,
; expected 5555h, found 5455h).  The normal build must report PASS and the bug build FAIL at that address.
        cpu 286
        bits 16
        org 0x100
CHUNKKB equ 32                  ; KB per INT 15h AH=87h call: ~20 ms of interrupts-off BIOS time at 8 MHz, under one 55 ms timer tick
NFAILM  equ 16
NPHASE  equ 11
EXTMAX  equ 15360               ; 24-bit descriptor bases: 15 MB of extended memory at most
DEFSECS equ 420
start:  cld
        mov di, vars
        mov cx, vars_end - vars
        xor al, al
        rep stosb
        mov word [v_secs], DEFSECS
        mov si, d_name
        mov di, fname
.dn:    lodsb
        stosb
        or al, al
        jnz .dn
        mov word [gdt + 0x10], 0xFFFF   ; source and destination descriptors: limit 64K-1, present data segment (access 93h)
        mov word [gdt + 0x18], 0xFFFF
        mov byte [gdt + 0x15], 0x93
        mov byte [gdt + 0x1D], 0x93
        ; ---- command line
        mov si, 0x81
        call skipsp
        cmp byte [si], 13
        je .args_done
        mov di, si
        xor bx, bx
.dg:    mov cl, [si]
        sub cl, '0'
        cmp cl, 9
        ja .dd
        mov ax, bx
        mov dx, 10
        mul dx
        jc usage
        xor ch, ch
        add ax, cx
        jc usage
        mov bx, ax
        inc si
        jmp .dg
.dd:    cmp si, di
        je usage                        ; first token is not a number (also catches "/?")
        cmp byte [si], ' '
        ja usage
        or bx, bx
        jz usage
        mov [v_secs], bx
        call skipsp
        cmp byte [si], 13
        je .args_done
        mov di, fname
        mov cx, 79
.cn:    lodsb
        cmp al, ' '
        jbe .ce
        stosb
        loop .cn
        jmp usage                       ; name too long
.ce:    dec si
        xor al, al
        stosb
        call skipsp
        cmp byte [si], 13
        jne usage
.args_done:
        ; ---- date and time of the start
        mov ah, 0x2A
        int 0x21
        mov [yr], cx
        mov [mo], dh
        mov [dday], dl
        mov ah, 0x2C
        int 0x21
        mov [hh], ch
        mov [mi], cl
        mov [ss_], dh
        ; ---- size extended memory
        mov ah, 0x88
        int 0x15
        jnc .sz
        xor ax, ax
.sz:    cmp ax, EXTMAX
        jbe .szo
        mov ax, EXTMAX
.szo:   mov [extkb], ax
        ; ---- XMS driver present: refuse (HIMEM owns the HMA and blocks there)
        mov ax, 0x4300
        int 0x2F
        cmp al, 0x80
        jne .noxms
        mov byte [kind], 3              ; REFUSED
        jmp finish
.noxms: cmp word [extkb], 0
        jne .have
        mov byte [kind], 2              ; ERROR, no extended memory
        jmp finish
.have:  ; ---- linear address of the conventional buffer
        mov ax, cs
        mov dx, ax
        shl ax, 4
        shr dx, 12
        add ax, buf
        adc dx, 0
        mov [buf_lo], ax
        mov [buf_hi], dx
        ; ---- budget in ticks = secs*18 + secs/5  (18.2 per second, a hair under the real 18.2065: never overruns)
        mov ax, [v_secs]
        mov cx, 18
        mul cx
        mov bx, ax
        mov si, dx
        mov ax, [v_secs]
        xor dx, dx
        mov cx, 5
        div cx
        add bx, ax
        adc si, 0
        mov [bud], bx
        mov [bud + 2], si
        call gett
        mov [t0], ax
        mov [t0 + 2], dx
; ---- pass loop
passloop:
        cmp word [passes], 0
        je .go
        call elapsed
        add ax, [ptmax]
        adc dx, [ptmax + 2]
        cmp dx, [bud + 2]
        ja .done
        jb .go
        cmp ax, [bud]
        ja .done
.go:    mov ax, [passes]
        inc ax
        mov [passn], ax
        call elapsed
        mov [ps], ax
        mov [ps + 2], dx
        mov byte [phase], 0
.ph:    call dophase
        jc ioerr
        inc byte [phase]
        cmp byte [phase], NPHASE
        jae .pdone
        cmp word [passes], 0
        jne .ph
        call elapsed                    ; pass 1 only: it cannot be predicted, so stop at a phase boundary when the budget is gone
        cmp dx, [bud + 2]
        ja .abort
        jb .ph
        cmp ax, [bud]
        jb .ph
.abort: mov byte [kind], 4              ; INCOMPLETE
        jmp finish
.pdone: call elapsed
        sub ax, [ps]
        sbb dx, [ps + 2]
        jnc .pt
        add ax, 0xB0
        adc dx, 0x18
.pt:    cmp dx, [ptmax + 2]
        jb .pk
        ja .pn
        cmp ax, [ptmax]
        jbe .pk
.pn:    mov [ptmax], ax
        mov [ptmax + 2], dx
.pk:    inc word [passes]
        jmp passloop
.done:  jmp finish
ioerr:  mov byte [kind], 1              ; ERROR, INT 15h AH=87h failed (details in e_ah, e_op, e_lo/e_hi, passn, phase)
        jmp finish

usage:  mov dx, s_usage
        mov ah, 9
        int 0x21
        mov al, 9
quit:   mov ah, 0x4C
        int 0x21

skipsp: cmp byte [si], ' '
        je .s
        cmp byte [si], 9
        jne .r
.s:     inc si
        jmp skipsp
.r:     ret

; ---- timer: DX:AX = BDA ticks (40:6C), read with interrupts off so low and high are consistent
gett:   push es
        pushf
        cli
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        mov dx, [es:0x6E]
        popf
        pop es
        ret
; DX:AX = ticks since t0 (a midnight rollover adds 1800B0h)
elapsed:
        call gett
        sub ax, [t0]
        sbb dx, [t0 + 2]
        jnc .r
        add ax, 0xB0
        adc dx, 0x18
.r:     ret

; ---- one phase: write the whole range, then read it all back and compare.  CF set = INT 15h AH=87h failed.
dophase:
        mov bx, 0x5555
        mov al, [phase]
        cmp al, 0
        je .pv
        mov bx, 0xAAAA
        cmp al, 1
        je .pv
        cmp al, 2
        je .pv                          ; address phase: pv unused
        mov cl, al
        sub cl, 3
        mov al, 1
        shl al, cl
        mov bl, al
        mov bh, al
        ror bh, 4
.pv:    mov [pv], bx
        ; ---- write pass over the range
        mov word [cur_lo], 0
        mov word [cur_hi], 0x10
        mov ax, [extkb]
        mov [remk], ax
.wl:    mov ax, [remk]
        or ax, ax
        jz .wd
        cmp ax, CHUNKKB
        jbe .w1
        mov ax, CHUNKKB
.w1:    mov [ckb], ax
        call fillbuf
        mov ax, [buf_lo]
        mov [xs_lo], ax
        mov ax, [buf_hi]
        mov [xs_hi], ax
        mov ax, [cur_lo]
        mov [xd_lo], ax
        mov ax, [cur_hi]
        mov [xd_hi], ax
        mov cx, [ckb]
        shl cx, 9
        mov byte [e_op], 'W'
        call xfer
        jc .bad
        call advance
        jmp .wl
.wd:    ; ---- read back and compare
        mov word [cur_lo], 0
        mov word [cur_hi], 0x10
        mov ax, [extkb]
        mov [remk], ax
        mov word [cidx], 0
.rl:    mov ax, [remk]
        or ax, ax
        jz .rd
        cmp ax, CHUNKKB
        jbe .r1
        mov ax, CHUNKKB
.r1:    mov [ckb], ax
        mov ax, [cur_lo]
        mov [xs_lo], ax
        mov ax, [cur_hi]
        mov [xs_hi], ax
        mov ax, [buf_lo]
        mov [xd_lo], ax
        mov ax, [buf_hi]
        mov [xd_hi], ax
        mov cx, [ckb]
        shl cx, 9
        mov byte [e_op], 'R'
        call xfer
        jc .bad
%ifdef BUG_MS_FLIP
        cmp word [passn], 1
        jne .nf
        cmp byte [phase], 0
        jne .nf
        cmp word [cidx], 1
        jne .nf
        xor word [buf], 0x0100
.nf:
%endif
        call cmpbuf
        call advance
        inc word [cidx]
        jmp .rl
.rd:    clc
        ret
.bad:   stc
        ret

advance:
        mov ax, [ckb]
        sub [remk], ax
        shl ax, 10
        add [cur_lo], ax
        adc word [cur_hi], 0
        ret

; ---- fill buf with ckb KB of the current phase's pattern for the chunk at cur
fillbuf:
        mov di, buf
        mov cx, [ckb]
        shl cx, 9
        cmp byte [phase], 2
        je .addr
        mov ax, [pv]
        rep stosw
        ret
.addr:  mov bx, [cur_lo]
        mov dx, [passn]
.l:     mov ax, bx
        xor ax, dx
        stosw
        add bx, 2
        loop .l
        ret

; ---- compare buf (ckb KB, read from cur) against the current phase's pattern; record mismatches, carry on
cmpbuf: mov ax, [ckb]
        shl ax, 10
        add [bytes], ax
        adc word [bytes + 2], 0
        mov cx, [ckb]
        shl cx, 9
        cmp byte [phase], 2
        je .addr
        mov di, buf
        mov ax, [pv]
.c:     repe scasw
        je .done
        mov dx, [di - 2]                ; found
        mov bx, di
        sub bx, buf + 2                 ; byte offset of the bad word in the chunk
        call record                     ; AX expected, DX found, BX offset (preserves all)
        jcxz .done
        jmp .c
.done:  ret
.addr:  mov si, buf
        mov bx, [cur_lo]
        mov dx, [passn]
.a:     lodsw
        mov di, bx
        xor di, dx
        cmp ax, di
        jne .m
.n:     add bx, 2
        loop .a
        ret
.m:     pusha
        mov dx, ax
        mov ax, di
        mov bx, si
        sub bx, buf + 2
        call record
        popa
        jmp .n

; ---- record a mismatch: AX expected, DX found, BX byte offset in the chunk.  Preserves every register.
record: pusha
        add word [fails], 1
        adc word [fails + 2], 0
        cmp word [nrec], NFAILM
        jae .out
        mov di, [nrec]
        imul di, di, 12
        add di, fl
        mov [di + 4], ax
        mov [di + 6], dx
        mov ax, [cur_lo]
        add ax, bx
        mov [di], ax
        mov ax, [cur_hi]
        adc ax, 0
        mov [di + 2], ax
        mov ax, [passn]
        mov [di + 8], ax
        mov al, [phase]
        xor ah, ah
        mov [di + 10], ax
        inc word [nrec]
.out:   popa
        ret

; ---- INT 15h AH=87h block move of CX words: source xs_hi:xs_lo, destination xd_hi:xd_lo.  CF set on error (e_ah = AH).
xfer:   mov ax, [xs_lo]
        mov [gdt + 0x12], ax
        mov ax, [xs_hi]
        mov [gdt + 0x14], al
        mov ax, [xd_lo]
        mov [gdt + 0x1A], ax
        mov ax, [xd_hi]
        mov [gdt + 0x1C], al
        mov si, gdt
        mov ah, 0x87
        int 0x15
        jc .bad
        or ah, ah
        jnz .bad
        clc
        ret
.bad:   mov [e_ah], ah
        mov ax, [cur_lo]
        mov [e_lo], ax
        mov ax, [cur_hi]
        mov [e_hi], ax
        stc
        ret

; ---- number formatting into DI
hexb:   push ax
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
hexw:   push ax
        mov al, ah
        call hexb
        pop ax
        jmp hexb
div32:  mov bx, ax                      ; DX:AX / CX -> DX:AX quotient, BX remainder
        mov ax, dx
        xor dx, dx
        div cx
        xchg ax, bx
        div cx
        xchg dx, bx
        ret
dec32:  xor bp, bp                      ; DX:AX -> decimal digits
.l:     mov cx, 10
        call div32
        push bx
        inc bp
        mov cx, ax
        or cx, dx
        jnz .l
.p:     pop ax
        add al, '0'
        stosb
        dec bp
        jnz .p
        ret
dec2:   aam                             ; AL (0..99) -> two digits
        xchg al, ah
        add ax, '00'
        stosb
        mov al, ah
        stosb
        ret
puts:   lodsb                           ; SI -> ASCIIZ copied to DI
        or al, al
        jz .r
        stosb
        jmp puts
.r:     ret
putdec: xor dx, dx                      ; AX -> decimal
        jmp dec32
crlf:   mov ax, 0x0A0D
        stosw
        ret

; ---- finish: build the lines in ob, write them, exit with the code for kind (0 normal run, 1 87h ERROR, 2 no ext mem, 3 REFUSED, 4 INCOMPLETE)
finish: mov di, ob
        mov si, k_head
        call puts
        mov ax, [yr]
        xor dx, dx
        call dec32
        mov al, '-'
        stosb
        mov al, [mo]
        call dec2
        mov al, '-'
        stosb
        mov al, [dday]
        call dec2
        mov si, k_time
        call puts
        mov al, [hh]
        call dec2
        mov al, ':'
        stosb
        mov al, [mi]
        call dec2
        mov al, ':'
        stosb
        mov al, [ss_]
        call dec2
        mov si, k_ext
        call puts
        mov ax, [extkb]
        call putdec
        mov si, k_passes
        call puts
        mov ax, [passes]
        call putdec
        mov si, k_secs
        call puts
        cmp byte [kind], 3
        je .nosecs
        cmp word [bud], 0               ; budget unset when the run never started
        jne .tm
        cmp word [bud + 2], 0
        je .nosecs
.tm:    call elapsed
        mov bx, ax
        mov si, dx
        shl ax, 1                       ; *5 = *4 + *1
        rcl dx, 1
        shl ax, 1
        rcl dx, 1
        add ax, bx
        adc dx, si
        mov cx, 91                      ; ticks*5/91 = ticks/18.2
        call div32
        jmp .sp
.nosecs: xor ax, ax
        xor dx, dx
.sp:    call dec32
        mov si, k_bytes
        call puts
        mov ax, [bytes]
        mov dx, [bytes + 2]
        call dec32
        mov si, k_fails
        call puts
        mov ax, [fails]
        mov dx, [fails + 2]
        call dec32
        mov si, k_result
        call puts
        ; result and exit code
        mov al, [kind]
        cmp al, 3
        je .refused
        cmp word [fails], 0
        jne .fail
        cmp word [fails + 2], 0
        jne .fail
        cmp al, 1
        je .error
        cmp al, 2
        je .error
        cmp al, 4
        je .incomplete
        mov si, r_pass
        mov byte [rc], 0
        jmp .rs
.fail:  mov si, r_fail
        mov byte [rc], 1
        jmp .rs
.error: mov si, r_error
        mov byte [rc], 2
        jmp .rs
.refused: mov si, r_refused
        mov byte [rc], 3
        jmp .rs
.incomplete: mov si, r_incomp
        mov byte [rc], 4
.rs:    call puts
        call crlf
        ; one line per recorded failure
        xor bx, bx
.fl:    cmp bx, [nrec]
        jae .fe
        push bx
        imul bx, bx, 12
        add bx, fl
        mov [entp], bx
        mov si, k_fail
        call puts
        mov ax, [bx + 2]
        call hexb
        mov ax, [bx]
        call hexw
        mov si, k_exp
        call puts
        mov ax, [bx + 4]
        call hexw
        mov si, k_got
        call puts
        mov ax, [bx + 6]
        call hexw
        mov si, k_xor
        call puts
        mov ax, [bx + 4]
        xor ax, [bx + 6]
        call hexw
        mov si, k_pass
        call puts
        mov ax, [bx + 8]
        call putdec
        mov si, k_phase
        call puts
        mov bx, [entp]                  ; putdec (div32) clobbered BX
        mov ax, [bx + 10]
        call putdec
        call crlf
        pop bx
        inc bx
        jmp .fl
.fe:    cmp byte [kind], 1
        jne .e2
        mov si, k_err87
        call puts
        mov al, [e_ah]
        call hexb
        mov si, k_op
        call puts
        mov al, [e_op]
        stosb
        mov si, k_addr
        call puts
        mov ax, [e_hi]
        call hexb
        mov ax, [e_lo]
        call hexw
        mov si, k_pass
        call puts
        mov ax, [passn]
        call putdec
        mov si, k_phase
        call puts
        mov al, [phase]
        xor ah, ah
        call putdec
        call crlf
        jmp .out
.e2:    cmp byte [kind], 2
        jne .out
        mov si, k_errmem
        call puts
        call crlf
.out:   mov cx, di
        sub cx, ob
        mov [olen], cx
        mov dx, ob
        mov bx, 1
        mov ah, 0x40
        int 0x21                        ; STDOUT
        mov dx, fname                   ; the outfile: open for write or create, seek to the end, write, close, flush
        mov ax, 0x3D01
        int 0x21
        jnc .op
        mov ah, 0x3C
        xor cx, cx
        mov dx, fname
        int 0x21
        jc .nofile
.op:    mov bx, ax
        mov ax, 0x4202
        xor cx, cx
        xor dx, dx
        int 0x21
        jc .cl
        mov ah, 0x40
        mov cx, [olen]
        mov dx, ob
        int 0x21
        jc .cl
        cmp ax, [olen]
        jne .cl
        mov ah, 0x3E
        int 0x21
        jc .nofile
        mov ah, 0x0D
        int 0x21
        jmp .ex
.cl:    mov ah, 0x3E
        int 0x21
.nofile: mov dx, s_nofile
        mov ah, 9
        int 0x21
.ex:    mov al, [rc]
        jmp quit

s_usage db 'MEMSOAK [seconds] [outfile]   default 420 s, C:\MSRESULT.TXT (appended). Exit 0 PASS 1 FAIL 2 ERROR 3 REFUSED 4 INCOMPLETE 9 usage', 13, 10, '$'
s_nofile db 'MEMSOAK v1 note=outfile-not-written', 13, 10, '$'
d_name  db 'C:\MSRESULT.TXT', 0
k_head  db 'MEMSOAK v1 date=', 0
k_time  db ' time=', 0
k_ext   db ' ext=', 0
k_passes db ' passes=', 0
k_secs  db ' secs=', 0
k_bytes db ' bytes=', 0
k_fails db ' fails=', 0
k_result db ' result=', 0
k_fail  db 'MEMSOAK v1 FAIL addr=', 0
k_exp   db ' exp=', 0
k_got   db ' got=', 0
k_xor   db ' xor=', 0
k_pass  db ' pass=', 0
k_phase db ' phase=', 0
k_err87 db 'MEMSOAK v1 ERR int15h-87h ah=', 0
k_op    db ' op=', 0
k_addr  db ' addr=', 0
k_errmem db 'MEMSOAK v1 ERR no-extended-memory (INT 15h AH=88h returned 0)', 0
r_pass  db 'PASS', 0
r_fail  db 'FAIL', 0
r_error db 'ERROR', 0
r_refused db 'REFUSED', 0
r_incomp db 'INCOMPLETE', 0
; ---- uninitialised data and buffers: not part of the .COM file
        absolute $
vars:
v_secs  resw 1
gdt     resb 48
fname   resb 80
yr      resw 1
mo      resb 1
dday    resb 1
hh      resb 1
mi      resb 1
ss_     resb 1
kind    resb 1
rc      resb 1
phase   resb 1
e_op    resb 1
e_ah    resb 1
extkb   resw 1
passes  resw 1
passn   resw 1
remk    resw 1
ckb     resw 1
cidx    resw 1
pv      resw 1
cur_lo  resw 1
cur_hi  resw 1
buf_lo  resw 1
buf_hi  resw 1
xs_lo   resw 1
xs_hi   resw 1
xd_lo   resw 1
xd_hi   resw 1
e_lo    resw 1
e_hi    resw 1
olen    resw 1
nrec    resw 1
entp    resw 1
fails   resw 2
bytes   resw 2
bud     resw 2
t0      resw 2
ps      resw 2
ptmax   resw 2
fl      resb 12 * NFAILM
vars_end:
ob      resb 2560
        alignb 16
buf     resb CHUNKKB * 1024
