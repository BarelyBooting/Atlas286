; SPDX-License-Identifier: MIT
; MEMSOAK2.COM - MEMSOAK v2: March C- soak of extended memory, five data backgrounds, a hold-and-recheck (retention) element.  Own code (MIT).  v1 (memsoak.asm) is untouched.
; Build: nasm -f bin memsoak2.asm -o MEMSOAK2.COM   (cpu 286)
;   MEMSOAK2 [hold-seconds [passes [outfile [tag]]]]    defaults: hold 4 s (1..60), 1 pass (1..255), outfile C:\MSRES2.TXT (APPENDED to; created if missing), tag "-"
; Method: extended memory is reached ONLY through INT 15h AH=88h (size) and INT 15h AH=87h (the BIOS block move), 32 KB per call, through a buffer in conventional
; memory, exactly as v1 does.  No port I/O of any kind (no 8042, no port 61h, no NMI mask): the CPU speed is therefore NOT READ and the log says speed=not-read.
; One PASS = for each of five data backgrounds B (word pairs V0/V1 = 0000/FFFF, 5555/AAAA, 3333/CCCC, 0F0F/F0F0, 00FF/FF00):
;   March C-  M0 up w0; M1 up r0 w1; M2 up r1 w0; M3 down r0 w1; M4 down r1 w0; M5 up r0        (elem ids 0..5)
;   retention RA: write V0 everywhere, HOLD, read V0; RB: write V1 everywhere, HOLD, read V1      (elem ids 6, 7)
; Order is honoured per 32 KB CHUNK: a chunk is read by one block move, compared, then written by one block move, and chunks are visited in the element's direction.
; Inside a chunk the BIOS copies ascending, so a coupling fault between two cells of the SAME chunk is not sensitised in march order (documented limit; README).
; Time is the BDA tick (40:6C), so the hold is the same wall-clock time at either CPU speed.
; Output: one summary line then one line per recorded failure (first 16), to STDOUT and appended to the outfile (closed, then INT 21h AH=0Dh):
;   MEMSOAK2 v2 date=YYYY-MM-DD time=HH:MM:SS ext=<KB> passes=<n> secs=<n> bytes=<compared> fails=<mismatching words> hold=<s> speed=not-read tag=<tag> result=PASS|FAIL|ERROR|REFUSED
;   MEMSOAK2 v2 FAIL addr=<hex> exp=<hex> got=<hex> xor=<hex> pass=<n> bg=<0..4> elem=M0..M5|RA|RB
; Exit: 0 PASS, 1 FAIL, 2 ERROR (87h failed / no extended memory), 3 REFUSED (an XMS driver answers INT 2Fh AX=4300h with AL=80h), 9 usage.
        cpu 286
        bits 16
        org 0x100
CHUNKKB equ 32                  ; KB per INT 15h AH=87h call; the chunk index maths below (shl 15, shr 5) assumes 32
NFAILM  equ 16
NBG     equ 5
NELEM   equ 12
EXTMAX  equ 15360
DEFHOLD equ 4
start:  cld
        mov di, vars
        mov cx, vars_end - vars
        xor al, al
        rep stosb
        mov word [v_hold], DEFHOLD
        mov word [v_pass], 1
        mov byte [tagbuf], '-'
        mov si, d_name
        mov di, fname
.dn:    lodsb
        stosb
        or al, al
        jnz .dn
        mov word [gdt + 0x10], 0xFFFF
        mov word [gdt + 0x18], 0xFFFF
        mov byte [gdt + 0x15], 0x93
        mov byte [gdt + 0x1D], 0x93
        ; ---- command line: [hold [passes [outfile [tag]]]]
        mov si, 0x81
        call skipsp
        cmp byte [si], 13
        je .args_done
        call getnum
        jc usage
        or ax, ax
        jz usage
        cmp ax, 60
        ja usage
        mov [v_hold], ax
        call skipsp
        cmp byte [si], 13
        je .args_done
        call getnum
        jc usage
        or ax, ax
        jz usage
        cmp ax, 255
        ja usage
        mov [v_pass], ax
        call skipsp
        cmp byte [si], 13
        je .args_done
        mov di, fname
        mov cx, 79
        call copytok
        jc usage
        call skipsp
        cmp byte [si], 13
        je .args_done
        mov di, tagbuf
        mov cx, 8
        call copytok
        jc usage
        call skipsp
        cmp byte [si], 13
        jne usage
.args_done:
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
        call gett
        mov [t0], ax
        mov [t0 + 2], dx
        ; ---- hold in ticks = hold*18 + ceil(hold/4): a hair OVER 18.2065 Hz, so the hold is never shorter than asked
        mov ax, [v_hold]
        mov cx, 18
        mul cx
        mov bx, ax
        mov ax, [v_hold]
        add ax, 3
        shr ax, 2
        add bx, ax
        mov [hold_t], bx
        ; ---- size extended memory
        mov ah, 0x88
        int 0x15
        jnc .sz
        xor ax, ax
.sz:    cmp ax, EXTMAX
        jbe .szo
        mov ax, EXTMAX
.szo:   mov [extkb], ax
        mov ax, 0x4300
        int 0x2F
        cmp al, 0x80
        jne .noxms
        mov byte [kind], 3
        jmp finish
.noxms: cmp word [extkb], 0
        jne .have
        mov byte [kind], 2
        jmp finish
.have:  mov ax, cs
        mov dx, ax
        shl ax, 4
        shr dx, 12
        add ax, buf
        adc dx, 0
        mov [buf_lo], ax
        mov [buf_hi], dx
        mov ax, [extkb]                 ; chunks = ceil(ext / 32)
        add ax, CHUNKKB - 1
        shr ax, 5
        mov [nch], ax
; ---- pass loop: passes x backgrounds x elements
passloop:
        mov ax, [passes]
        cmp ax, [v_pass]
        jae .done
        inc ax
        mov [passn], ax
        mov byte [bg], 0
.bgl:   mov bl, [bg]
        xor bh, bh
        shl bx, 1
        mov ax, [bgtab + bx]
        mov [val0], ax
        not ax
        mov [val1], ax
        mov byte [ei], 0
.el:    mov bl, [ei]
        xor bh, bh
        shl bx, 2
        add bx, etab
        mov al, [bx]
        mov [elem], al
        cmp byte [bx + 1], 2
        je .hold
        mov al, [bx + 1]
        mov [e_dir], al
        mov al, [bx + 2]
        mov [e_rd], al
        mov al, [bx + 3]
        mov [e_wr], al
        call runelem
        jc ioerr
.next:  inc byte [ei]
        cmp byte [ei], NELEM
        jb .el
        inc byte [bg]
        cmp byte [bg], NBG
        jb .bgl
        inc word [passes]
        jmp passloop
.hold:  call dohold
        jmp .next
.done:  jmp finish
ioerr:  mov byte [kind], 1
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

; decimal token at SI -> AX; CF set if it is not all digits, overflows, or is not followed by a blank / CR
getnum: xor bx, bx
        mov di, si
.dg:    mov cl, [si]
        sub cl, '0'
        cmp cl, 9
        ja .dd
        mov ax, bx
        mov dx, 10
        mul dx
        jc .bad
        xor ch, ch
        add ax, cx
        jc .bad
        mov bx, ax
        inc si
        jmp .dg
.dd:    cmp si, di
        je .bad
        cmp byte [si], ' '
        ja .bad
        mov ax, bx
        clc
        ret
.bad:   stc
        ret
; token at SI copied to DI (ASCIIZ), at most CX characters; CF set if longer
copytok: lodsb
        cmp al, ' '
        jbe .e
        stosb
        loop copytok
        stc
        ret
.e:     dec si
        xor al, al
        stosb
        clc
        ret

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

; ---- hold: wait hold_t ticks (BDA), interrupts ON so the timer runs
dohold: call gett
        mov [h0], ax
        mov [h0 + 2], dx
.w:     call gett
        sub ax, [h0]
        sbb dx, [h0 + 2]
        jnc .c
        add ax, 0xB0
        adc dx, 0x18
.c:     or dx, dx
        jnz .d
        cmp ax, [hold_t]
        jb .w
.d:     ret

; AL = 0 or 1 -> AX = val0 / val1 (BX clobbered)
getval: mov bl, al
        xor bh, bh
        shl bx, 1
        mov ax, [val0 + bx]
        ret

; ---- one element over every chunk, in the element's direction.  CF set = INT 15h AH=87h failed.
runelem:
        cmp byte [e_dir], 0
        je .up
        mov ax, [nch]
        dec ax
        mov [ci], ax
        jmp .loop
.up:    mov word [ci], 0
.loop:  mov ax, [ci]
        mov dx, ax
        shl ax, 15
        shr dx, 1
        add dx, 0x10
        mov [cur_lo], ax
        mov [cur_hi], dx
        mov ax, [ci]
        shl ax, 5
        mov bx, [extkb]
        sub bx, ax
        cmp bx, CHUNKKB
        jbe .ck
        mov bx, CHUNKKB
.ck:    mov [ckb], bx
        cmp byte [e_rd], 0xFF
        je .nord
        mov ax, [cur_lo]                ; read the chunk into buf, compare with V[e_rd]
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
        call cmpbuf
.nord:  cmp byte [e_wr], 0xFF
        je .nowr
        mov al, [e_wr]
        call getval
        mov di, buf
        mov cx, [ckb]
        shl cx, 9
        rep stosw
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
.nowr:  cmp byte [e_dir], 0
        je .inc
        cmp word [ci], 0
        je .done
        dec word [ci]
        jmp .loop
.inc:   inc word [ci]
        mov ax, [ci]
        cmp ax, [nch]
        jb .loop
.done:  clc
        ret
.bad:   stc
        ret

; ---- compare buf (ckb KB, read from cur) against V[e_rd]; record each mismatching word, carry on
cmpbuf: mov ax, [ckb]
        shl ax, 10
        add [bytes], ax
        adc word [bytes + 2], 0
        mov al, [e_rd]
        call getval
        mov cx, [ckb]
        shl cx, 9
        mov di, buf
.c:     repe scasw
        je .done
        mov dx, [di - 2]
        mov bx, di
        sub bx, buf + 2
        call record
        jcxz .done
        jmp .c
.done:  ret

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
        mov al, [elem]
        mov ah, [bg]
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

; element id AL (0..5 = M0..M5, 6 = RA, 7 = RB) -> text at DI
putelem: cmp al, 6
        jae .r
        mov ah, al
        mov al, 'M'
        stosb
        mov al, ah
        add al, '0'
        stosb
        ret
.r:     mov ah, al
        mov al, 'R'
        stosb
        mov al, 'A'
        cmp ah, 6
        je .o
        mov al, 'B'
.o:     stosb
        ret

; ---- finish: build the lines in ob, write them, exit with the code for kind (0 normal run, 1 87h ERROR, 2 no ext mem, 3 REFUSED)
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
        call elapsed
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
        mov si, k_hold
        call puts
        mov ax, [v_hold]
        call putdec
        mov si, k_speed
        call puts
        mov si, tagbuf
        call puts
        mov si, k_result
        call puts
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
.rs:    call puts
        call crlf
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
        mov si, k_bg
        call puts
        mov bx, [entp]
        mov al, [bx + 11]
        add al, '0'
        stosb
        mov si, k_elem
        call puts
        mov bx, [entp]
        mov al, [bx + 10]
        call putelem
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
        mov si, k_bg
        call puts
        mov al, [bg]
        add al, '0'
        stosb
        mov si, k_elem
        call puts
        mov al, [elem]
        call putelem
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
        int 0x21
        mov dx, fname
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

s_usage db 'MEMSOAK2 [hold-seconds 1..60 [passes 1..255 [outfile [tag]]]]  default hold 4, 1 pass, C:\MSRES2.TXT (appended). Exit 0 PASS 1 FAIL 2 ERROR 3 REFUSED 9 usage', 13, 10, '$'
s_nofile db 'MEMSOAK2 v2 note=outfile-not-written', 13, 10, '$'
d_name  db 'C:\MSRES2.TXT', 0
k_head  db 'MEMSOAK2 v2 date=', 0
k_time  db ' time=', 0
k_ext   db ' ext=', 0
k_passes db ' passes=', 0
k_secs  db ' secs=', 0
k_bytes db ' bytes=', 0
k_fails db ' fails=', 0
k_hold  db ' hold=', 0
k_speed db ' speed=not-read tag=', 0
k_result db ' result=', 0
k_fail  db 'MEMSOAK2 v2 FAIL addr=', 0
k_exp   db ' exp=', 0
k_got   db ' got=', 0
k_xor   db ' xor=', 0
k_pass  db ' pass=', 0
k_bg    db ' bg=', 0
k_elem  db ' elem=', 0
k_err87 db 'MEMSOAK2 v2 ERR int15h-87h ah=', 0
k_op    db ' op=', 0
k_addr  db ' addr=', 0
k_errmem db 'MEMSOAK2 v2 ERR no-extended-memory (INT 15h AH=88h returned 0)', 0
r_pass  db 'PASS', 0
r_fail  db 'FAIL', 0
r_error db 'ERROR', 0
r_refused db 'REFUSED', 0
bgtab   dw 0x0000, 0x5555, 0x3333, 0x0F0F, 0x00FF
; element table, 4 bytes each: id, dir (0 up, 1 down, 2 = HOLD), read-expects (0 = V0, 1 = V1, FFh = no read), write (0 = V0, 1 = V1, FFh = no write)
etab    db 0, 0, 0xFF, 0                ; M0  up w0
        db 1, 0, 0, 1                   ; M1  up r0 w1
        db 2, 0, 1, 0                   ; M2  up r1 w0
        db 3, 1, 0, 1                   ; M3  down r0 w1
        db 4, 1, 1, 0                   ; M4  down r1 w0
        db 5, 0, 0, 0xFF                ; M5  up r0
        db 6, 0, 0xFF, 0                ; RA  write V0 (id 6 only matters for reads, which are the rows below)
        db 0xFF, 2, 0, 0                ; hold
        db 6, 0, 0, 0xFF                ; RA  read V0
        db 7, 0, 0xFF, 1                ; RB  write V1
        db 0xFF, 2, 0, 0                ; hold
        db 7, 0, 1, 0xFF                ; RB  read V1
; ---- uninitialised data and buffers: not part of the .COM file
        absolute $
vars:
v_hold  resw 1
v_pass  resw 1
gdt     resb 48
fname   resb 80
tagbuf  resb 9
yr      resw 1
mo      resb 1
dday    resb 1
hh      resb 1
mi      resb 1
ss_     resb 1
kind    resb 1
rc      resb 1
bg      resb 1
ei      resb 1
elem    resb 1
e_dir   resb 1
e_rd    resb 1
e_wr    resb 1
e_op    resb 1
e_ah    resb 1
extkb   resw 1
nch     resw 1
ci      resw 1
passes  resw 1
passn   resw 1
ckb     resw 1
val0    resw 1
val1    resw 1
hold_t  resw 1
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
t0      resw 2
h0      resw 2
fl      resb 12 * NFAILM
vars_end:
ob      resb 2560
        alignb 16
buf     resb CHUNKKB * 1024
