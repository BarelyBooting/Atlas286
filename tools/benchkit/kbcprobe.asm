; SPDX-License-Identifier: MIT
; KBCPROBE.COM - Atlas 286 bench tool for command discovery on the PB686's real 8042 (plan docs\PB686-SPEED-SOFTSWITCH-PLAN.md section 7). Own code (D2).
; Build: nasm -f bin kbcprobe.asm -o KBCPROBE.COM   (cpu 286).   Written from the plan and the own-words notes, never from vendor code.
;
;   KBCPROBE <tier> <step> [CONFIRM]       tier 0..5; one step per run; any tier >= 2 needs the literal word CONFIRM
;   no arguments or bad arguments: print the usage, exit 9, touch no port.
;
; Exit: 0 PASS (the step ran, its records were written; NOT "it worked": read eff=)   1 FINDING (before/after differ in an unexpected way, a stray byte, ABh nonzero)
;       2 ERROR (the 8042 gave no answer where one was required: could-not-run, never a pass)   3 REFUSED (decided before any port access, or by the runtime guard)   9 usage
; If a step both has a FINDING and an ERROR the exit is 2 (the record is incomplete); the why= field lists both.
;
; Every step: window open (IRQ1 masked at the PIC, ADh, drain), BEFORE record, [the step], bounded stray-byte wait, AFTER record, window close (AEh, IRQ1 mask as found).
; Each record is one frame, the BK.COM format, to STDOUT and COM1:   @@M12|00|0|T<tier>-<STEP>|KBCP|<BEFORE|AFTER|PASS|FINDING|ERROR>|text*XX
; Record fields: st= status 64h as found; c0= input port; e0= test inputs; d0= output port through the window (ADh, drain, D0h, AEh at close), accepted only with bits 0,6,7
; set, else NOANSWER[:raw]; b5= BDA 40:B5; cm= CMOS 34h (read only, index written with NMI bit clear, index left at 0Dh as nmi_rest does); lp= the fixed timing loop in
; BDA ticks (4 hex digits); a20= ALIAS (FFFF:0010 equals 0000:0000, read only) or DIFF; ab= ABh interface test; dr= bytes drained at window open; sent= every byte
; this run wrote (port:value); stray= every byte seen in the output buffer in the bounded wait after the step.
; Never: AAh; CMOS write; port 61h; a pulse command or D1h outside the step that names it; a half-sent D1h (FFh cancels it on any abort).
        cpu 286
        bits 16
        org 0x100

F_EN        equ 1                    ; step is enabled in this build
F_FORBID    equ 2                    ; never sent, by rule
F_RESP      equ 4                    ; the command is expected to return a byte (so a byte is not a stray)
F_DATA      equ 8                    ; c2 is a data byte written to 60h after c1
F_HANDS     equ 16                   ; needs the owner's hands

K_REST      equ 0
K_CHORD     equ 1
K_RD20      equ 2
K_AB        equ 3
K_T2A       equ 4
K_T2B       equ 5
K_T2C       equ 6
K_T2D       equ 7
K_CMD       equ 8
K_WATCH     equ 9
K_UNDEF     equ 10

STEPSZ      equ 14
S_TIER      equ 8
S_FLAGS     equ 9
S_KIND      equ 10
S_C1        equ 11
S_C2        equ 12
S_C3        equ 13

; record layout
R_ST        equ 0
R_C0        equ 1
R_E0        equ 2
R_D0        equ 3
R_D0R       equ 4
R_FL        equ 5
R_B5        equ 6
R_CM        equ 7
R_LP        equ 8                    ; word
R_A20       equ 10
R_AB        equ 11
R_NDR       equ 12
R_DR        equ 13                   ; 16 bytes
R_SIZE      equ 32
FL_C0       equ 1
FL_E0       equ 2
FL_D0ANY    equ 4
FL_D0OK     equ 8
FL_AB       equ 16
FL_D0HI     equ 32

; err bits (could-not-run)
E_NOC0      equ 0x0001
E_NOE0      equ 0x0002
E_NOD0      equ 0x0004
E_NOAB      equ 0x0008
E_NOCB      equ 0x0010
E_IBF       equ 0x0020
E_D1ABORT   equ 0x0040
; finding bits
X_STRAY     equ 0x0001
X_ABNZ      equ 0x0002
X_DIN       equ 0x0004
X_DD0       equ 0x0008
X_DCM       equ 0x0010
X_DB5       equ 0x0020
X_DA20      equ 0x0040
X_DLP       equ 0x0080
X_D0ODD     equ 0x0100
X_IBFSTK    equ 0x0200
; effect bits
EF_BIT2     equ 1
EF_LOOP     equ 2
EF_B5       equ 4

LPOUTER     equ 32                   ; timing loop: 32 x 65536 LOOP iterations (about 25 ticks fast, 39 slow if the PB686 ratio of 1.55 holds); NOT the PBDIAG loop
FBMAX       equ 440
SWMAX       equ 8

start:  cld
        mov si, 0x81
        call skipsp
        lodsb
        cmp al, '0'
        jb usage
        cmp al, '5'
        ja usage
        sub al, '0'
        mov [ptier], al
        cmp byte [si], ' '
        jne usage
        call skipsp
        xor bx, bx
.s1:    mov al, [si]
        cmp al, ' '
        je .sd
        cmp al, 13
        je .sd
        cmp al, 'a'
        jb .nc
        cmp al, 'z'
        ja .nc
        and al, 0xDF
.nc:    cmp bx, 8
        jae .ov
        mov [stepname + bx], al
        jmp short .nx
.ov:    mov byte [overlong], 1
.nx:    inc bx
        inc si
        jmp .s1
.sd:    or bx, bx
        jz usage
        call skipsp
        cmp byte [si], 13
        je .lk
        mov [t3p], si
        call skiptok
        call skipsp
        cmp byte [si], 13
        je .lk
        mov [t4p], si
        call skiptok
        call skipsp
        cmp byte [si], 13
        jne usage
.lk:    ; ---- every decision below is taken before any port access
        cmp byte [overlong], 0
        jne ref_notfound
        mov bx, steptab
.f:     cmp bx, steptab_end
        jae ref_notfound
        mov si, stepname
        mov di, bx
        mov cx, 8
        repe cmpsb
        je .got
        add bx, STEPSZ
        jmp .f
.got:   mov [stepp], bx
        call do_args
        mov bx, [stepp]
%ifndef BUG_KBCP_AAH
        test byte [bx + S_FLAGS], F_FORBID
        jnz ref_forbid
%endif
%ifndef BUG_KBCP_TIER
        mov al, [bx + S_TIER]
        cmp al, [ptier]
        ja ref_tier
%endif
        cmp byte [ptier], 2
        jb .nc2
        cmp byte [confirm], 0
        je ref_confirm
.nc2:   test byte [bx + S_FLAGS], F_EN
        jz ref_notenabled
        cmp byte [bx + S_KIND], K_UNDEF
        jae ref_notenabled
        jmp run

usage:  mov dx, s_usage
        mov ah, 9
        int 0x21
        mov al, 9
quit:   mov ah, 0x4C
        int 0x21
ref_notfound:   mov dx, s_r_nf
        jmp short refuse
ref_forbid:     mov dx, s_r_fb
        jmp short refuse
ref_tier:       mov dx, s_r_tier
        jmp short refuse
ref_confirm:    mov dx, s_r_cf
        jmp short refuse
ref_notenabled: mov dx, s_r_ne
refuse: mov ah, 9
        int 0x21
        mov al, 3
        jmp quit

skiptok:
.l:     mov al, [si]
        cmp al, ' '
        je .r
        cmp al, 13
        je .r
        inc si
        jmp .l
.r:     ret

; is_confirm: SI = token. ZF=1 if it is exactly CONFIRM
is_confirm:
        push si
        push di
        push cx
        mov di, s_confirm
        mov cx, 7
        repe cmpsb
        jne .n
        mov al, [si]
        cmp al, ' '
        je .y
        cmp al, 13
        je .y
.n:     mov al, 1
        or al, al
        jmp short .x
.y:     xor al, al
.x:     pop cx
        pop di
        pop si
        ret

; parse_num: SI = token of digits -> AX; CF=1 if not a plain decimal number
parse_num:
        xor ax, ax
        xor cx, cx
.l:     mov bl, [si]
        cmp bl, ' '
        je .d
        cmp bl, 13
        je .d
        sub bl, '0'
        cmp bl, 9
        ja .bad
        xor bh, bh
        mov dx, 10
        mul dx
        add ax, bx
        inc cx
        cmp ax, 1000
        ja .bad
        inc si
        jmp .l
.d:     or cx, cx
        jz .bad
        clc
        ret
.bad:   stc
        ret

; do_args: the words after the step. WATCH takes <secs> [CONFIRM]; every other step takes [CONFIRM]. Bad arguments end in usage (exit 9).
do_args:
        mov bx, [stepp]
        cmp byte [bx + S_KIND], K_WATCH
        je .watch
        cmp word [t4p], 0
        jne usage
        mov si, [t3p]
        or si, si
        jz .chk
        call is_confirm
        jne .bad
        mov byte [confirm], 1
        jmp short .chk
.bad:   mov byte [badarg3], 1
        jmp short .chk
.watch: mov si, [t3p]
        or si, si
        jz .chk
        call is_confirm
        jne .num
        cmp word [t4p], 0
        jne usage
        mov byte [confirm], 1
        jmp short .chk
.num:   call parse_num
        jc usage
        cmp ax, 1
        jb usage
        cmp ax, 300
        ja usage
        mov [wsecs], ax
        mov si, [t4p]
        or si, si
        jz .chk
        call is_confirm
        jne .bad
        mov byte [confirm], 1
.chk:   cmp byte [ptier], 2
        jae .r
        cmp byte [badarg3], 0          ; below tier 2 a word other than CONFIRM is a bad argument
        jne usage
.r:     ret

skipsp: cmp byte [si], ' '
        jne .r
        inc si
        jmp skipsp
.r:     ret

; ------------------------------------------------------------------ the run
run:    mov bx, [stepp]
        mov al, [bx + S_KIND]
        mov [kind], al
        cmp al, K_T2A
        jb .m0
        cmp al, K_T2D
        ja .m0
        mov byte [d0mask], 4
        mov byte [lpok], 1
.m0:    cmp al, K_WATCH
        je .m2
        cmp al, K_CHORD
        jne .m1
.m2:
        mov byte [d0mask], 4
        mov byte [b5mask], 4
        mov byte [lpok], 1
.m1:    mov bx, recB
        mov al, 1
        call rec_collect
        mov bx, recB
        mov byte [phase], 'B'
        call emit_rec
%ifdef TEST_GUARD                      ; test fixture build only: this step tries a command that is not on its list; the guard must stop it
        mov al, TEST_GUARD
        call send_cmd
%endif
        ; ---- the step
        mov al, [kind]
        cmp al, K_WATCH
        je act_watch
        cmp al, K_CHORD
        je act_chord
        cmp al, K_RD20
        je act_rd20
        cmp al, K_AB
        je act_ab
        cmp al, K_T2A
        jb .tail
        cmp al, K_T2D
        jbe act_t2
        cmp al, K_CMD
        jne .tail
        call act_cmd
.tail:  call stray_wait
        mov bx, recA
        xor al, al
        call rec_collect
fin2:   mov bx, recA
        mov byte [phase], 'A'
        call emit_rec
        call judge
        call emit_final
        jmp finish

act_chord:
        call win_close
        mov dx, s_chord
        mov ah, 9
        int 0x21
        mov cx, 182                    ; 10 s: the chord is pressed with the interface and IRQ1 as the BIOS has them
        call tick
        mov si, ax
        inc cx
.w:     call tick
        sub ax, si
        cmp ax, cx
        jb .w
        mov bx, recA
        mov al, 1
        call rec_collect
        jmp fin2

act_watch:
        call win_close
        mov dx, s_watch
        mov ah, 9
        int 0x21
        mov word [evp], k_evw
        mov ax, [wsecs]
        mov dx, 182
        mul dx
        mov cx, 10
        div cx
        mov [wtot], ax
        call tick
        mov [w0], ax
        mov [wlast], ax
        mov [whb], ax
        in al, 0x64
        mov [wst], al
        call rd_b5
        mov [wb5], al
.lp:    call tick
        mov bx, ax
        sub bx, [w0]
        cmp bx, [wtot]
        jae .end
        mov bx, ax
        sub bx, [wlast]
        cmp bx, 2                      ; one sample about every 100 ms (2 ticks)
        jb .lp
        mov [wlast], ax
        mov [wnow], ax
        in al, 0x64                    ; only a status read and a BDA read: no command, no read of port 60h
        mov [wst2], al
%ifdef BUG_KBCP_WATCHCMD
        mov al, 0xC0                   ; RED: a command in the loop
        out 0x64, al
%endif
        call rd_b5
        mov [wb52], al
        test byte [wst2], 2
        jz .ibc
        cmp byte [wibfon], 0
        jne .ibt
        mov byte [wibfon], 1
        mov ax, [wnow]
        mov [wibft], ax
        jmp short .chg
.ibt:   mov ax, [wnow]
        sub ax, [wibft]
        cmp ax, 37                     ; IBF set for more than 2 s
        jbe .chg
        or word [fnd], X_IBFSTK
        jmp short .chg
.ibc:   mov byte [wibfon], 0
.chg:   mov bx, v_chg
        mov al, [wst2]
        cmp al, [wst]
        jne .em
        mov al, [wb52]
        cmp al, [wb5]
        jne .em
        mov ax, [wnow]
        sub ax, [whb]
        cmp ax, 182                    ; heartbeat every 10 s
        jb .lp
        mov bx, v_hb
        mov ax, [wnow]
        mov [whb], ax
.em:    mov al, [wst2]
        mov [wst], al
        mov al, [wb52]
        mov [wb5], al
        call emit_w
        jmp .lp
.end:   mov word [evp], k_ev
        mov bx, recA
        mov al, 1
        call rec_collect
        jmp fin2

emit_w: call fbstart
        mov si, k_wt
        call addz
        mov ax, [wnow]
        call hexw
        mov si, k_st
        call addz
        mov al, [wst2]
        call hexb
        mov si, k_b5
        call addz
        mov al, [wb52]
        call hexb
        jmp emit

rd_b5:  push es
        mov ax, 0x40
        mov es, ax
        mov al, [es:0xB5]
        pop es
        ret

act_rd20:
        mov al, 0x20
        call cmd_read
        jc .no
        mov [cbval], al
        mov byte [cbok], 1
        jmp .tl
.no:    or word [err], E_NOCB
.tl:    jmp run.tail

act_ab: mov al, 0xAB
        call cmd_read
        jc .no
        mov [ab2val], al
        mov byte [ab2ok], 1
        jmp .tl
.no:    or word [err], E_NOAB
.tl:    jmp run.tail

; K_CMD: one command, an optional data byte, the answer bytes are collected by stray_wait (a byte is a stray unless the step has F_RESP)
act_cmd:
        mov bx, [stepp]
        mov al, [bx + S_C1]
        call send_cmd
        jc .ib
        mov bx, [stepp]
        test byte [bx + S_FLAGS], F_DATA
        jz .r
        mov al, [bx + S_C2]
        call send_data
        jnc .r
.ib:    or word [err], E_IBF
.r:     ret

; tier 2: A port write with bit 2 changed and no E5h/E8h; B E5h/E8h alone; C both as the original does; D both, E command of the opposite polarity.
; Needs a sane D0h answer from the BEFORE record: no answer = nothing is written (could-not-run).
act_t2: test byte [recB + R_FL], FL_D0ANY
        jnz .go
        or word [err], E_NOD0
        jmp run.tail
.go:    mov al, [recB + R_D0]
        shr al, 2
        and al, 1
        xor al, 1                      ; t = the other arm than the one read (bit 2 = 1 is FAST)
        mov [tbit], al
        mov al, [kind]
        cmp al, K_T2B
        je .eonly
        ; D1h with the output port as read: bit 2 = t, bits 0/4/6/7 forced set, bit 1 (A20) and the rest as read
        mov al, 0xD1
        call send_cmd
        jc .ibf
        mov byte [d1_open], 1
        mov al, [recB + R_D0]
        and al, 0xFB
        mov ah, [tbit]
        shl ah, 2
        or al, ah
        or al, 0xD1                    ; bits 7, 6, 4 and 0 forced set: never the reset line, never the keyboard lines held, never IRQ1 off
        mov [d1val], al
        call send_data
        jc .abort
        mov byte [d1_open], 0
        cmp byte [kind], K_T2A
        je .done
.eonly: mov al, [tbit]
        cmp byte [kind], K_T2D
        jne .pol
        xor al, 1                      ; D: the opposite polarity
.pol:   xor ah, ah
        mov bx, ax
        mov al, [e_cmds + bx]
        call send_cmd
        jnc .done
.ibf:   or word [err], E_IBF
        jmp short .done
.abort: or word [err], E_IBF | E_D1ABORT
        call d1_cancel
.done:  jmp run.tail

; D1h half sent: FFh (pulses nothing, and a command, so the controller drops the waiting D1h)
d1_cancel:
        cmp byte [d1_open], 0
        je .r
%ifndef BUG_KBCP_HALFD1
        mov cx, 18
        call wait_ibf                  ; written even if IBF never cleared: it is the only way out
        mov al, 0xFF
        out 0x64, al
        call logsent
%endif
        mov byte [d1_open], 0
.r:     ret

; ------------------------------------------------------------------ end of run
finish: call cleanup
        mov al, [rcode]
        jmp quit

cleanup:
        call d1_cancel
        call win_close
        ret

refuse_runtime:
        mov dx, s_r_rt
        mov ah, 9
        int 0x21
        mov byte [rcode], 3
        mov sp, 0xFFFE
        jmp finish

; ------------------------------------------------------------------ the 8042 window
win_open:
        cmp byte [win], 0
        jne .r
        in al, 0x21
        mov ah, al
        and ah, 2
        mov [pic1], ah                 ; IRQ1 mask bit as found
        or al, 2
        out 0x21, al
        mov byte [win], 1
        mov al, 0xAD
        call send_cmd
        jnc .d
        or word [err], E_IBF
.d:     call drain_rec
.r:     ret

win_close:
        cmp byte [win], 0
        je .r
        mov cx, 4
        call wait_ibf
%ifdef BUG_KBCP_NOAE
        cmp byte [rcode], 0            ; RED: no AEh on an error or refused exit
        jne .noae
%endif
        mov al, 0xAE                   ; written even if IBF never cleared: the keyboard interface must not be left off, on EVERY exit path
        out 0x64, al
        call logsent
.noae:  in al, 0x21
        and al, 0xFD
        or al, [pic1]
        out 0x21, al
        mov byte [win], 0
.r:     ret

; drain the output buffer into the record at [recp]: until 2 quiet ticks, at most 9 ticks
drain_rec:
        call tick
        mov si, ax
        mov di, ax
.l:     in al, 0x64
        test al, 1
        jz .q
        in al, 0x60
        mov bx, [recp]
        xor cx, cx
        mov cl, [bx + R_NDR]
        cmp cl, 16
        jae .nl
        push bx
        add bx, cx
        mov [bx + R_DR], al
        pop bx
        inc byte [bx + R_NDR]
.nl:    call tick
        mov di, ax
.q:     call tick
        mov bx, ax
        sub bx, di
        cmp bx, 2
        jae .d
        sub ax, si
        cmp ax, 9
        jb .l
.d:     ret

; stray_wait: poll OBF for 19 ticks (>= 1 s) and log every byte
stray_wait:
        call tick
        mov si, ax
.l:     in al, 0x64
        test al, 1
        jz .n
        in al, 0x60
        mov bx, [nsw]
        cmp bx, SWMAX
        jae .s
        mov [sw + bx], al
.s:     inc word [nsw]
.n:     call tick
        sub ax, si
        cmp ax, 19
        jb .l
        ret

; send_cmd: AL = command. The allowlist guard runs first. CF=1: input buffer never emptied, nothing written.
send_cmd:
        mov [curcmd], al
        call guard
        mov cx, 4
        call wait_ibf
        jc .r
        mov al, [curcmd]
        out 0x64, al
        call logsent
        clc
.r:     ret

send_data:
        mov [curdat], al
        mov cx, 4
        call wait_ibf
        jc .r
        mov al, [curdat]
        out 0x60, al
        mov ah, 0x60
        call logsent2
        clc
.r:     ret

logsent:
        mov ah, 0x64
logsent2:
        mov bx, [nsent]
        cmp bx, 12
        jae .r
        shl bx, 1
        mov [sentl + bx], ah
        mov [sentl + bx + 1], al
        shr bx, 1
.r:     inc word [nsent]
        ret

; guard: AL = the command about to be written to 64h. A byte that is not on the allowlist for this step ends the run (exit 3) before it is written.
guard:
%ifdef BUG_KBCP_GUARD
        ret
%endif
        push bx
        push cx
%ifndef BUG_KBCP_AAH
        cmp al, 0xAA
        je refuse_runtime
%endif
        mov bx, ak_tab
        mov cx, AKN
.a:     cmp al, [bx]
        je .ok
        inc bx
        loop .a
        cmp al, 0xFF
        jne .st
        cmp byte [d1_open], 0
        jne .ok
        jmp refuse_runtime
.st:    mov bx, [stepp]
        cmp al, [bx + S_C1]
        je .ok
        test byte [bx + S_FLAGS], F_DATA
        jnz .no
        cmp al, [bx + S_C2]
        je .ok
        cmp al, [bx + S_C3]
        je .ok
.no:    jmp refuse_runtime
.ok:    pop cx
        pop bx
        ret

; cmd_read: AL = command, answer in AL. CF=1 no answer (or IBF stuck: E_IBF set)
cmd_read:
        push ax
        call flush_pre
        pop ax
        call send_cmd
        jc .ib
        mov cx, 18
        call wait_obf
        jc .no
        in al, 0x60
        clc
        ret
.ib:    or word [err], E_IBF
.no:    stc
        ret

; flush_pre: a byte already in the output buffer before a command is written is not the answer to it: read, logged as a stray (bounded)
flush_pre:
        mov cx, 32
.l:     in al, 0x64
        test al, 1
        jz .r
        in al, 0x60
        mov bx, [nsw]
        cmp bx, SWMAX
        jae .s
        mov [sw + bx], al
.s:     inc word [nsw]
        loop .l
.r:     ret

wait_ibf:                              ; CX = ticks (at least), CF=1 timeout. IBF = status bit 1
        push si
        push di
        call tick
        mov di, ax
        mov si, cx
        inc si
.l:     in al, 0x64
        test al, 2
        jz .ok
        call tick
        sub ax, di
        cmp ax, si
        jb .l
        stc
        jmp short .x
.ok:    clc
.x:     pop di
        pop si
        ret

wait_obf:                              ; CX = ticks, CF=1 timeout. OBF = status bit 0
        push si
        push di
        call tick
        mov di, ax
        mov si, cx
        inc si
.l:     in al, 0x64
        test al, 1
        jnz .ok
        call tick
        sub ax, di
        cmp ax, si
        jb .l
        stc
        jmp short .x
.ok:    clc
.x:     pop di
        pop si
        ret

; ------------------------------------------------------------------ one record. BX = record, AL = 1: open the window first
rec_collect:
        mov [recp], bx
        push ax
        in al, 0x64
        mov [bx + R_ST], al
        pop ax
        or al, al
        jz .w
        call win_open
.w:     mov al, 0xC0
        call cmd_read
        mov bx, [recp]
        jc .c0n
        mov [bx + R_C0], al
        or byte [bx + R_FL], FL_C0
        jmp short .e0
.c0n:   or word [err], E_NOC0
.e0:    mov al, 0xE0
        call cmd_read
        mov bx, [recp]
        jc .e0n
        mov [bx + R_E0], al
        or byte [bx + R_FL], FL_E0
        jmp short .d0
.e0n:   or word [err], E_NOE0
.d0:    mov al, 0xD0
        call cmd_read
        mov bx, [recp]
        jc .d0n
        mov [bx + R_D0], al            ; the raw byte is always the record: a probe must not hide what the chip says
        or byte [bx + R_FL], FL_D0ANY
%ifdef BUG_KBCP_D0STRICT
        mov ah, al                     ; RED: the literal C1h rule (bits 0, 6 and 7 all set or no answer), which refuses every real answer taken under ADh
        and ah, 0xC1
        cmp ah, 0xC1
        jne .strict
%endif
        mov ah, al
        and ah, 0xC0
        cmp ah, 0xC0
        jne .nh
        or byte [bx + R_FL], FL_D0HI   ; d0hi=1: bits 6 and 7 also set (informational only: under ADh they may read low, M14 A25 / D72)
.nh:    test al, 1                     ; dp=1: the M14 kbc_rdout acceptance rule (bit 0 set: the reset line cannot read low on a running CPU)
        jz .odd
        or byte [bx + R_FL], FL_D0OK
        jmp short .b5
.odd:   or word [fnd], X_D0ODD         ; bit 0 clear: not an output-port answer; a finding, the byte is still recorded
        jmp short .b5
%ifdef BUG_KBCP_D0STRICT
.strict: and byte [bx + R_FL], 0xFF - FL_D0ANY
%endif
.d0n:   or word [err], E_NOD0
.b5:    mov bx, [recp]
        push es
        mov ax, 0x40
        mov es, ax
        mov al, [es:0xB5]
        pop es
        mov [bx + R_B5], al
        pushf                          ; CMOS 34h, read only. NMI bit left clear (NMI on, as DOS and nmi_rest leave it); the index is put back to 0Dh.
        cli
        mov al, 0x34
        out 0x70, al
        jmp short $ + 2
        in al, 0x71
        mov ah, al
        mov al, 0x0D
        out 0x70, al
        popf
        mov [bx + R_CM], ah
        call timing
        mov bx, [recp]
        mov [bx + R_LP], ax
        ; A20 aliasing: 64 bytes at FFFF:0010 against 0000:0000, read only
        push ds
        push es
        xor ax, ax
        mov es, ax
        mov ax, 0xFFFF
        mov ds, ax
        mov si, 0x10
        xor di, di
        mov cx, 32
        repe cmpsw
        pop es
        pop ds
        mov al, 0
        je .al
        mov al, 1
.al:    mov bx, [recp]
        mov [bx + R_A20], al
%ifdef BUG_KBCP_NOALIVE
        mov byte [bx + R_AB], 0
        or byte [bx + R_FL], FL_AB
%else
        mov al, 0xAB
        call cmd_read
        mov bx, [recp]
        jc .abn
        mov [bx + R_AB], al
        or byte [bx + R_FL], FL_AB
        ret
.abn:   or word [err], E_NOAB
%endif
        ret

; the fixed timing loop, in BDA ticks (AX)
timing: call tick
        mov si, ax
timing_entry:
        mov bx, LPOUTER
.o:     xor cx, cx
.i:     loop .i
        dec bx
        jnz .o
        call tick
        sub ax, si
        ret

tick:   push es
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        pop es
        ret

; ------------------------------------------------------------------ judgement
judge:  mov bx, [stepp]
        cmp word [nsw], 0
        je .ns
        test byte [bx + S_FLAGS], F_RESP
        jnz .ns
        or word [fnd], X_STRAY
.ns:    test byte [recB + R_FL], FL_AB
        jz .a1
        cmp byte [recB + R_AB], 0
        jne .abz
.a1:    test byte [recA + R_FL], FL_AB
        jz .a2
        cmp byte [recA + R_AB], 0
        jne .abz
.a2:    cmp byte [ab2ok], 0
        je .c0
        cmp byte [ab2val], 0
        je .c0
.abz:   or word [fnd], X_ABNZ
.c0:    mov al, [recB + R_FL]
        and al, [recA + R_FL]
        test al, FL_C0
        jz .e0
        mov ah, [recB + R_C0]
        cmp ah, [recA + R_C0]
        jne .din
.e0:    test al, FL_E0
        jz .d0
        mov ah, [recB + R_E0]
        cmp ah, [recA + R_E0]
        je .d0
.din:   or word [fnd], X_DIN
.d0:    test al, FL_D0ANY
        jz .cm
        mov ah, [recB + R_D0]
        xor ah, [recA + R_D0]
        mov dl, ah                     ; DL = changed bits
        mov dh, [d0mask]
        not dh
        and ah, dh
        jz .d0e
        or word [fnd], X_DD0
.d0e:   test dl, 4
        jz .cm
        or word [eff], EF_BIT2
.cm:    mov ah, [recB + R_CM]
        cmp ah, [recA + R_CM]
        je .b5
        or word [fnd], X_DCM
.b5:    mov ah, [recB + R_B5]
        xor ah, [recA + R_B5]
        mov dl, ah
        mov dh, [b5mask]
        not dh
        and ah, dh
        jz .b5e
        or word [fnd], X_DB5
.b5e:   test dl, 4
        jz .a20
        or word [eff], EF_B5
.a20:   mov ah, [recB + R_A20]
        cmp ah, [recA + R_A20]
        je .lp
        or word [fnd], X_DA20
.lp:    mov ax, [recB + R_LP]
        sub ax, [recA + R_LP]
        jns .ab
        neg ax
.ab:    cmp ax, 3
        jbe .rc
        or word [eff], EF_LOOP
        cmp byte [lpok], 0
        jne .rc
        or word [fnd], X_DLP
.rc:    mov al, 0
        cmp word [fnd], 0
        je .e
        mov al, 1
.e:     cmp word [err], 0
        je .st
        mov al, 2
.st:    mov [rcode], al
        ret

; ------------------------------------------------------------------ framing (the BK.COM frame)
; fbstart: BX = verdict string
fbstart:
        mov di, fb
        mov ax, '@@'
        stosw
        mov si, k_hdr
        call addz
        mov al, [ptier]
        add al, '0'
        stosb
        mov al, '-'
        stosb
        mov si, stepname
        call addz
        mov si, [evp]
        call addz
        mov si, bx
        call addz
        mov al, '|'
        stosb
        ret

emit_rec:
        mov [recp], bx
        mov bx, v_before
        cmp byte [phase], 'B'
        je .v
        mov bx, v_after
.v:     call fbstart
        mov bx, [recp]
        mov si, k_ph
        call addz
        mov al, [phase]
        stosb
        mov si, k_st
        call addz
        mov al, [bx + R_ST]
        call hexb
        mov si, k_c0
        call addz
        mov al, [bx + R_C0]
        mov ah, FL_C0
        call addopt
        mov si, k_e0
        call addz
        mov al, [bx + R_E0]
        mov ah, FL_E0
        call addopt
        mov si, k_d0
        call addz
        mov al, [bx + R_FL]
        test al, FL_D0ANY
        jz .d0n
        mov al, [bx + R_D0]
        call hexb
        mov si, k_dp
        call addz
        mov al, '1'
        test byte [bx + R_FL], FL_D0OK
        jnz .dpo
        mov al, '0'
.dpo:   stosb
        mov si, k_hi
        call addz
        mov al, '1'
        test byte [bx + R_FL], FL_D0HI
        jnz .hio
        mov al, '0'
.hio:   stosb
        jmp short .b5
.d0n:   mov si, k_noans
        call addz
        mov si, k_dp
        call addz
        mov al, '-'
        stosb
        mov si, k_hi
        call addz
        mov al, '-'
        stosb
.b5:    mov si, k_b5
        call addz
        mov al, [bx + R_B5]
        call hexb
        mov si, k_cm
        call addz
        mov al, [bx + R_CM]
        call hexb
        mov si, k_lp
        call addz
        mov ax, [bx + R_LP]
        call hexw
        mov si, k_a20
        call addz
        mov si, k_alias
        cmp byte [bx + R_A20], 0
        je .a
        mov si, k_diff
.a:     call addz
        mov si, k_ab
        call addz
        mov al, [bx + R_AB]
        mov ah, FL_AB
        call addopt
        mov si, k_dr
        call addz
        xor cx, cx
        mov cl, [bx + R_NDR]
        cmp cx, 16
        jbe .dc
        mov cx, 16
.dc:    lea si, [bx + R_DR]
        call addlist
        cmp byte [phase], 'A'
        jne .go
        cmp byte [kind], K_RD20
        jne .nocb
        mov si, k_cb
        call addz
        mov al, [cbval]
        mov ah, [cbok]
        or ah, ah
        jz .cbn
        call hexb
        jmp short .nocb
.cbn:   mov al, '-'
        stosb
        stosb
.nocb:  cmp byte [kind], K_AB
        jne .nab
        mov si, k_ab2
        call addz
        cmp byte [ab2ok], 0
        je .abn
        mov al, [ab2val]
        call hexb
        jmp short .nab
.abn:   mov al, '-'
        stosb
        stosb
.nab:   mov si, k_sent
        call addz
        mov cx, [nsent]
        cmp cx, 12
        jbe .sc
        mov cx, 12
.sc:    jcxz .s0
        mov bx, sentl
.sl:    mov al, [bx]
        call hexb
        mov al, ':'
        stosb
        mov al, [bx + 1]
        call hexb
        add bx, 2
        dec cx
        jz .sd
        mov al, ','
        stosb
        jmp .sl
.s0:    mov al, '-'
        stosb
.sd:    mov si, k_stray
        call addz
        mov cx, [nsw]
        cmp cx, SWMAX
        jbe .wc
        mov cx, SWMAX
.wc:    mov si, sw
        call addlist
.go:    jmp emit

; addopt: AL = value, AH = flag bit, BX = record: hex if the flag is set, else --
addopt: test [bx + R_FL], ah
        jnz hexb
        mov al, '-'
        stosb
        stosb
        ret

; addlist: SI = bytes, CX = count: hex joined by '.', or '-' when none
addlist:
        jcxz .none
.l:     lodsb
        call hexb
        dec cx
        jz .r
        mov al, '.'
        stosb
        jmp .l
.none:  mov al, '-'
        stosb
.r:     ret

emit_final:
        mov bx, v_pass
        cmp byte [rcode], 0
        je .v
        mov bx, v_find
        cmp byte [rcode], 1
        je .v
        mov bx, v_err
.v:     call fbstart
        mov si, k_rc
        call addz
        mov al, [rcode]
        add al, '0'
        stosb
        mov si, k_why
        call addz
        mov ax, [err]
        mov si, n_err
        mov cx, 7
        mov dl, 0
        call addbits
        mov ax, [fnd]
        mov si, n_fnd
        mov cx, 10
        call addbits
        call adddash
        mov si, k_eff
        call addz
        mov ax, [eff]
        mov si, n_eff
        mov cx, 3
        mov dl, 0
        call addbits
        call adddash
        jmp emit

adddash:
        or dl, dl
        jnz .r
        mov al, '-'
        stosb
.r:     ret

; addbits: AX = mask, SI = names (asciiz list), CX = count, DL = 1 if something was already written by an earlier call in this field
addbits:
        mov bp, ax
.n:     test bp, 1
        jz .skip
        or dl, dl
        jz .f
        mov al, ','
        stosb
.f:     mov dl, 1
        call addz
        jmp short .adv
.skip:  lodsb
        or al, al
        jnz .skip
.adv:   shr bp, 1
        loop .n
        ret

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
addz:   lodsb
        or al, al
        jz .r
        stosb
        jmp addz
.r:     ret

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

; ---- COM1, direct and bounded (BK.COM's routine): absent port, no THRE within 3 ticks: dropped, never blocks, exit code unaffected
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
        jmp .out
.t:     mov dx, [cbase]
        mov al, bl
        out dx, al
        loop .b
        call tick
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

; ------------------------------------------------------------------ data
%ifdef TEST_ENABLE_ALL                 ; test fixture build only: every defined step runs (the Unicorn test drives the generic command path with it)
NEN     equ F_EN
%else
NEN     equ 0
%endif

%macro STEP 7
%%s:    db %1
        times 8 - ($ - %%s) db 0
        db %2, %3, %4, %5, %6, %7
%endmacro

steptab:
        STEP 'REST', 0, F_EN, K_REST, 0, 0, 0
        STEP 'WATCH', 0, F_EN | F_HANDS, K_WATCH, 0, 0, 0
        STEP 'CHORD', 0, F_EN | F_HANDS, K_CHORD, 0, 0, 0
        STEP '20', 1, F_EN | F_RESP, K_RD20, 0x20, 0, 0
        STEP 'AB', 1, F_EN | F_RESP, K_AB, 0xAB, 0, 0
        STEP 'AA', 1, F_EN | F_FORBID, K_CMD, 0xAA, 0, 0          ; never. Enabled so the rule, not the table, is what refuses it (RED BUG_KBCP_AAH)
        STEP 'A', 2, F_EN, K_T2A, 0xD1, 0, 0
        STEP 'B', 2, F_EN, K_T2B, 0xE5, 0xE8, 0
        STEP 'C', 2, F_EN, K_T2C, 0xD1, 0xE5, 0xE8
        STEP 'D', 2, F_EN, K_T2D, 0xD1, 0xE5, 0xE8
        STEP 'A0', 3, NEN | F_RESP, K_CMD, 0xA0, 0, 0
        STEP 'A1', 3, NEN | F_RESP, K_CMD, 0xA1, 0, 0
        STEP 'A6', 3, NEN | F_RESP, K_CMD, 0xA6, 0, 0
        STEP 'A9', 3, NEN | F_RESP, K_CMD, 0xA9, 0, 0
        STEP 'A2', 4, NEN, K_CMD, 0xA2, 0, 0
        STEP 'A3', 4, NEN, K_CMD, 0xA3, 0, 0
        STEP 'P22', 4, NEN, K_CMD, 0xFB, 0, 0                   ; pulse P22 only (bit 2 of the command low)
        STEP 'P23', 4, NEN, K_CMD, 0xF7, 0, 0                   ; pulse P23 only
        STEP 'FE', 4, NEN, K_CMD, 0xFE, 0, 0                    ; the CPU reset pulse, deliberately, in its own step: no AFTER record can follow it
        STEP 'E7', 4, NEN, K_CMD, 0xE7, 0, 0
        STEP 'EA', 4, NEN, K_CMD, 0xEA, 0, 0
        STEP 'CT00', 4, NEN | F_RESP | F_DATA, K_CMD, 0xA1, 0x00, 0   ; C&T A1h prefix, sub-command 00h (reads an id)
        STEP 'CT04', 4, F_FORBID, K_UNDEF, 0xA1, 0x04, 0        ; never: selects pins
        STEP 'CT05', 4, F_FORBID, K_UNDEF, 0xA1, 0x05, 0        ; never: selects pins
        STEP 'A4', 4, NEN, K_CMD, 0xA4, 0, 0
        STEP 'A5', 4, NEN, K_CMD, 0xA5, 0, 0
        STEP 'B1', 4, NEN, K_CMD, 0xB1, 0, 0
        STEP 'B2', 4, NEN, K_CMD, 0xB2, 0, 0
        STEP 'B3', 4, NEN, K_CMD, 0xB3, 0, 0
        STEP 'B4', 4, NEN, K_CMD, 0xB4, 0, 0
        STEP 'B5', 4, NEN, K_CMD, 0xB5, 0, 0
        STEP 'B6', 4, NEN, K_CMD, 0xB6, 0, 0
        STEP 'B7', 4, NEN, K_CMD, 0xB7, 0, 0
        STEP 'B8', 4, NEN, K_CMD, 0xB8, 0, 0
        STEP 'B9', 4, NEN, K_CMD, 0xB9, 0, 0
        STEP 'BA', 4, NEN, K_CMD, 0xBA, 0, 0
        STEP 'BB', 4, NEN, K_CMD, 0xBB, 0, 0
        STEP 'BC', 4, NEN, K_CMD, 0xBC, 0, 0
        STEP 'BD', 4, NEN, K_CMD, 0xBD, 0, 0
        STEP 'WARM', 5, NEN | F_HANDS, K_REST, 0, 0, 0
        STEP 'PLUG', 5, NEN | F_HANDS, K_REST, 0, 0, 0
        STEP 'A20LOOP', 5, NEN, K_UNDEF, 0, 0, 0
        STEP 'LOAD', 5, NEN | F_HANDS, K_UNDEF, 0, 0, 0
steptab_end:

ak_tab  db 0xAD, 0xAE, 0xC0, 0xE0, 0xD0, 0xAB          ; commands every record uses
AKN     equ $ - ak_tab
e_cmds  db 0xE8, 0xE5                                   ; indexed by the target bit: 0 = slow (E8h), 1 = fast (E5h)

s_confirm   db 'CONFIRM'
s_usage db 'KBCPROBE <tier 0-5> <step> [CONFIRM]   exit 0 PASS 1 FINDING 2 ERROR 3 REFUSED 9 usage', 13, 10
        db 'tier 0: REST CHORD WATCH [secs]   tier 1: 20 AB   tier 2 (needs CONFIRM): A B C D   tiers 3-5: defined, not enabled (see docs\M15-KBCPROBE.md)', 13, 10
        db 'no port was touched', 13, 10, '$'
s_r_nf  db 'KBCPROBE: REFUSED: step not on the allowlist. No port was touched.', 13, 10, '$'
s_r_fb  db 'KBCPROBE: REFUSED: this step is never allowed (AAh, C&T 04h/05h). No port was touched.', 13, 10, '$'
s_r_tier db 'KBCPROBE: REFUSED: the step is above the tier given. No port was touched.', 13, 10, '$'
s_r_cf  db 'KBCPROBE: REFUSED: tier 2 and above needs the word CONFIRM. No port was touched.', 13, 10, '$'
s_r_ne  db 'KBCPROBE: REFUSED: DEFINED, NOT ENABLED in this build. No port was touched.', 13, 10, '$'
s_r_rt  db 'KBCPROBE: REFUSED: a command not on this step', 39, 's allowlist was stopped before it was written.', 13, 10, '$'
s_watch db 'KBCPROBE: watching (keyboard interface on, no command sent); press the chord.', 13, 10, '$'
s_chord db 'KBCPROBE: press and release the chord now: 10 s.', 13, 10, '$'

k_hdr   db 'M12|00|0|T', 0
k_ev    db '|KBCP|', 0
v_before db 'BEFORE', 0
v_after db 'AFTER', 0
v_pass  db 'PASS', 0
v_find  db 'FINDING', 0
v_err   db 'ERROR', 0
k_ph    db 'ph=', 0
k_st    db ' st=', 0
k_c0    db ' c0=', 0
k_e0    db ' e0=', 0
k_d0    db ' d0=', 0
k_noans db 'NOANSWER', 0
k_dp    db ' dp=', 0
k_hi    db ' d0hi=', 0
k_evw   db '|KBCW|', 0
v_chg   db 'CHG', 0
v_hb    db 'HB', 0
k_wt    db 'ph=W t=', 0
k_b5    db ' b5=', 0
k_cm    db ' cm=', 0
k_lp    db ' lp=', 0
k_a20   db ' a20=', 0
k_alias db 'ALIAS', 0
k_diff  db 'DIFF', 0
k_ab    db ' ab=', 0
k_dr    db ' dr=', 0
k_cb    db ' cb=', 0
k_ab2   db ' ab2=', 0
k_sent  db ' sent=', 0
k_stray db ' stray=', 0
k_rc    db 'rc=', 0
k_why   db ' why=', 0
k_eff   db ' eff=', 0
n_err   db 'NOC0', 0, 'NOE0', 0, 'NOD0', 0, 'NOAB', 0, 'NOCB', 0, 'IBFTO', 0, 'D1ABORT', 0
n_fnd   db 'STRAY', 0, 'ABNZ', 0, 'DIN', 0, 'DD0', 0, 'DCM', 0, 'DB5', 0, 'DA20', 0, 'DLP', 0, 'D0ODD', 0, 'IBFSTK', 0
n_eff   db 'BIT2', 0, 'LOOP', 0, 'B5', 0

; state
ptier   db 0
confirm db 0
badarg3 db 0
overlong db 0
kind    db 0
d0mask  db 0
b5mask  db 0
lpok    db 0
win     db 0
pic1    db 0
d1_open db 0
tbit    db 0
d1val   db 0
cbval   db 0
cbok    db 0
ab2val  db 0
ab2ok   db 0
phase   db 0
rcode   db 0
curcmd  db 0
curdat  db 0
stepp   dw 0
t3p     dw 0
t4p     dw 0
wsecs   dw 60
wtot    dw 0
w0      dw 0
wlast   dw 0
whb     dw 0
wnow    dw 0
wibft   dw 0
evp     dw k_ev
wst     db 0
wb5     db 0
wst2    db 0
wb52    db 0
wibfon  db 0
recp    dw 0
err     dw 0
fnd     dw 0
eff     dw 0
nsw     dw 0
nsent   dw 0
flen    dw 0
cbase   dw 0
stepname times 10 db 0
sw      times SWMAX db 0
sentl   times 28 db 0
recB    times R_SIZE db 0
recA    times R_SIZE db 0
fb      times FBMAX + 16 db 0
