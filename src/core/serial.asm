; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M7 (D13): serial. INT 14h, COM port detect, POST mirror to COM1. Break-in window, ROM monitor and console redirection: only in a -DATLAS_MONITOR build.
%include "build/version.inc"
; Own code from public 16550/INT 14h conventions. BDA: 40:00-07 COM1-4, 40:7C-7F timeouts, SER_MIR = POST mirror active (in the private block, priv.inc).
; CMOS 3Ch bits 2-0 = mirror rate (0 9600, 1 19200, 2 38400, 3 57600, 4 115200, 5 off).
; 0.96: the ROM monitor on COM1 and the console redirection are not in any ROM image. -DATLAS_MONITOR puts both back (never a release: a release takes no define).
; Without it CMOS 3Dh bits 0 and 1 and the private byte CON_RED are reserved: nothing acts on them, Setup keeps the bits, they stay inside the checksum.
; With it: CON_RED = console redirection (INT 10h out / INT 16h in), 3Dh bit 0 = monitor OFF, bit 1 = console redirection ON; zero = monitor on, redirect off.
%ifdef ATLAS_MONITOR
; Monitor RAM (segment 0): MB_BUF 0A00h.. (line), 0A48h.. vars; its stack is 0000:6F00 down. Loads are refused below 7000h.
MB_BUF  equ 0x0A00
MB_NTOK equ 0x0A48
MB_BAD  equ 0x0A49              ; 1 = last load not verified: go refused
MB_SS   equ 0x0A4A
MB_SP   equ 0x0A4C
MB_ADDR equ 0x0A4E              ; off, seg
MB_LEN  equ 0x0A52
MB_TOK  equ 0x0A54              ; 6 words
MB_STK  equ 0x6F00
HS_LEN  equ 6
s_hs:   db 'ATLAS!'
%endif
ser_ports: dw 0x3F8, 0x2F8, 0x3E8, 0x2E8
ser_div: dw 12, 6, 3, 2, 1
; bauddiv (INT 14h divisors) is at F000:E729 since M15 L0: src/core/entries.asm

ser_tx:                         ; AL = byte. Preserves everything but flags. CF = 1: absent or THR never emptied (bounded)
        push ds
        push dx
        push cx
        push ax
        mov ax, 0x40
        mov ds, ax
        mov dx, [0]
        test dx, dx
        jz .f
        add dx, 5
        xor cx, cx
.w:     in al, dx
        test al, 0x20
        jnz .g
        loop .w
.f:     stc
        jmp short .x
.g:     pop ax
        push ax
        sub dx, 5
        out dx, al
        clc
.x:     pop ax
        pop cx
        pop dx
        pop ds
        ret

; con_red: ZF clear = the console is redirected to COM1. DS = 40h; keeps every register.
%ifdef RED_HINT
con_red:
        test byte [PRIV_HOME], 1        ; the hint (priv.inc): clear = off, and nothing is looked up
        jz .r
%ifndef BUG_RED_TRUST           ; RED fixture: the hint is believed alone, so junk in 40:12 starts a redirection
        PV cmp byte [CON_RED], 0
%endif
.r:     ret
%endif

post_mirror:                    ; from POST putc: AL = char
        push ds
        push ax
        mov ax, 0x40
        mov ds, ax
%ifdef ATLAS_MONITOR
        CON_RED_Q
        je .m
        push ds
        xor ax, ax
        mov ds, ax
        cmp word [0x42], 0xF000
        pop ds
        jne .m
%ifdef POST_SCREEN
        PV mov ah, [PS_F]       ; 0.94: a character for the report or the boot menu's box does not go through INT 10h, so it is sent here, as tty would:
        and ah, 0xFC            ; whatever the mirror says (the memory test's counter too)
        cmp ah, 0xA0
        je .go
%endif
        jmp short .x            ; redirect on and INT 10h is ours: tty mirrors, do not double
.m:
%endif
        PV cmp byte [SER_MIR], 0
        je .x
.go:    pop ax
        push ax
%ifdef BUG_M15_MIR_EARLY
        PV mov byte [MIR_DRP], 1      ; RED fixture: the marker set before anything failed
%endif
        call ser_tx
        jnc .x
%ifdef M15_NO_MIR
        PV mov byte [SER_MIR], 0      ; never retry a dead port
%else
        PDS            ; M15 MIR: DS = the private block for the rest of the routine (.x restores the caller's DS)
%ifndef BUG_M15_MIR_RETRY               ; RED fixture: the mirror is not switched off (every later character waits its full bound again)
        mov byte [SER_MIR], 0         ; never retry a dead port
%endif
%ifndef BUG_M15_MIR_NOFLAG              ; RED fixture: no marker
%ifdef BUG_M15_MIR_SPILL
        mov word [MIR_DRP], 0x0101    ; RED fixture: the marker is right but the store spills into the next byte (only the case-68 block diff can see it)
%else
        mov byte [MIR_DRP], 1         ; ... and record that it went off: the monitor's `bda` list shows it (contract section 14)
%endif
%endif
%endif
.x:     pop ax
        pop ds
        ret

ser_post_end:
        push ds
        push ax
        mov ax, 0x40
        mov ds, ax
        PV mov byte [SER_MIR], 0
        pop ax
        pop ds
        ret

ser_probe:                      ; DX = base; CF = 1 absent. LCR read-back always; the scratch register when the part has one (16450/16550A); a plain 8250 has none
        push ax
        push dx
        xor ah, ah              ; AH = 1 when the scratch register works
        add dx, 7
        mov al, 0xA5
        out dx, al
        in al, dx
        cmp al, 0xA5
        jne .nosc
        mov al, 0x5A
        out dx, al
        in al, dx
        cmp al, 0x5A
        jne .nosc
        inc ah
.nosc:  sub dx, 4               ; LCR
        mov al, 0x1B
        out dx, al
        in al, dx
        cmp al, 0x1B
        jne .no                 ; a floating bus reads 00 or FF; this read-back is what no empty socket can fake
%ifndef BUG_PROBE_NO8250
        test ah, ah
        jnz .live
        dec dx                  ; no scratch register: an 8250 (86Box's COM1). Two more facts a live part guarantees and a bus that merely echoes the last byte does not:
        in al, dx               ; IIR bits 5-4 always read 0 (an echo of 1Bh has bit 4 set) ...
%ifndef BUG_PROBE_NOIIR         ; RED fixture: no IIR plausibility test
        test al, 0x30
        jnz .no
%endif
        add dx, 3
        in al, dx               ; ... and LSR is neither FFh (empty bus) nor has bit 7 set (FIFO error: not an 8250/16450)
%ifndef BUG_PROBE_NOLSR         ; RED fixture: no LSR plausibility test
        cmp al, 0xFF
        je .no
        test al, 0x80
        jnz .no
%endif
        sub dx, 2
%else
        test ah, ah
        jz .no                  ; RED fixture: the pre-M11 rule, a part without a scratch register is absent
%endif
.live:  mov al, 3
        out dx, al
        sub dx, 2
        xor al, al
        out dx, al              ; IER = 0
        inc dx
        mov al, 0xC7            ; FIFO enable + clear, 14-byte trigger
        out dx, al
        in al, dx
        and al, 0xC0
        cmp al, 0xC0
        je .ok                  ; 16550A: FIFO stays on
        xor al, al
        out dx, al
.ok:    pop dx
        pop ax
        clc
        ret
.no:    pop dx
        pop ax
        stc
        ret

ser_init:                       ; POST, after the BDA exists
        pusha
        push ds
        mov ax, 0x40
        mov ds, ax
        xor si, si
        mov bx, ser_ports
        mov cx, 4
.p:     mov dx, [cs:bx]
        call ser_probe
        jc .n
        mov [si], dx
        add si, 2
.n:     add bx, 2
        loop .p
        mov word [0x7C], 0x0101
        mov word [0x7E], 0x0101
%ifdef ATLAS_MONITOR
        mov al, 0x3D
        call cmos_rd
        and al, 2
        shr al, 1
        PV mov [CON_RED], al
%ifdef RED_HINT
%ifndef BUG_RED_NOHINT          ; RED fixture: the hint is never set, so redirection does not work
        or [PRIV_HOME], al      ; DS = 40h, AL = 0 or 1
%endif
%endif
%endif
        mov al, 0x3C
        call cmos_rd
%ifdef RATE_MASK
%ifndef BUG_RATE_NOMASK         ; RED fixture: the rate read with the bits of the other settings
        and al, 0x07            ; 0.95, 0.96: bits 7-5 are disk settings (priv.inc)
%endif
%endif
        cmp al, 5
        jbe .ok
        xor al, al
.ok:    mov bl, al
        mov di, [0]
        test di, di
        jz .done
        cmp bl, 5
        jne .on
        xor bl, bl              ; mirror off: COM1 is still set up, at 9600
        jmp short .cfg
.on:    PV mov byte [SER_MIR], 1
.cfg:   xor bh, bh
        shl bx, 1
        mov bx, [cs:bx + ser_div]
        lea dx, [di + 3]
        mov al, 0x80
        out dx, al
        mov dx, di
        mov al, bl
        out dx, al
        lea dx, [di + 1]
        mov al, bh
        out dx, al
        lea dx, [di + 3]
        mov al, 3               ; 8N1
        out dx, al
        lea dx, [di + 4]
        out dx, al              ; MCR = DTR + RTS
.done:  pop ds
        popa
        ret

%ifdef ATLAS_MONITOR
ser_pump:                       ; DS = 40h. Console redirection: COM1 bytes -> keyboard buffer as (char, 0)
        CON_RED_Q
        je .r
%ifndef M19_NO_KBD7
        cli                     ; KBD-7 (issue 11): a keyboard interrupt between reading and writing the ring's tail lost its key. IF = 1 on return (INT 16h's own state)
%endif
        push ax
        push bx
        push dx
.l:     mov dx, [0]
        test dx, dx
        jz .e
        add dx, 5
        in al, dx
        test al, 1
        jz .e
        mov bx, [0x1C]
        add bx, 2
        cmp bx, [0x82]
        jb .nw
        mov bx, [0x80]
.nw:    cmp bx, [0x1A]
        je .e                   ; buffer full
        sub dx, 5
        in al, dx
        xor ah, ah
        push bx
        mov bx, [0x1C]
        mov [bx], ax
        pop bx
        mov [0x1C], bx
        jmp .l
.e:     pop dx
        pop bx
        pop ax
%ifndef M19_NO_KBD7
        sti
%endif
.r:     ret
%endif

; ---- INT 14h: AH 0 init, 1 send, 2 receive, 3 status. DX = 0-3. AH bit 7 set = timeout / no such port.
int14:  sti
        push ds
        push bx
        push cx
        push dx
        push si
        push di
        push bp
        mov bp, sp
        mov bx, 0x40
        mov ds, bx
        cmp dx, 4
        jae .bad
        mov bx, dx
        shl bx, 1
        mov di, [bx]
        test di, di
        jz .bad
        cmp ah, 3
        ja .bad
        je .stat
        cmp ah, 1
        je .send
        cmp ah, 2
        je .recv
        mov ah, al              ; init: AL = baud(7-5) parity(4-3) stop(2) length(1-0)
        shr al, 5
        xor bh, bh
        mov bl, al
        shl bx, 1
        mov cx, [cs:bx + bauddiv]
        lea dx, [di + 3]
        mov al, 0x80
        out dx, al
        mov dx, di
        mov al, cl
        out dx, al
        lea dx, [di + 1]
        mov al, ch
        out dx, al
        lea dx, [di + 3]
        mov al, ah
        and al, 0x1F
        out dx, al              ; LCR bits 4-0 match the INT 14h parameter layout
        lea dx, [di + 1]
        xor al, al
        out dx, al
        lea dx, [di + 4]
        mov al, 3
        out dx, al
.stat:  lea dx, [di + 5]
        in al, dx
        mov ah, al
        lea dx, [di + 6]
        in al, dx
        jmp short .out
%ifdef M14_NO_G5
.send:  mov si, ax
        mov ah, 0x20
        call .tw
        jc .tmo
        mov dx, di
        mov ax, si
        out dx, al
        lea dx, [di + 5]
        in al, dx
        mov ah, al
        jmp short .out
.recv:  mov ah, 1
        call .tw
        jc .tmo
        lea dx, [di + 5]
        in al, dx
        mov ah, al
        and ah, 0x1E
        mov dx, di
        in al, dx
        jmp short .out
.tmo:   mov ah, 0x80
        jmp short .out
.bad:   mov ah, 0x80
.out:   pop bp
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        pop ds
        iret
.tw:    mov bx, [bp + 6]        ; original DX = port index
        mov bl, [bx + 0x7C]
        mov bh, ah              ; mask
.t1:    xor cx, cx
.t2:    lea dx, [di + 5]
        in al, dx
        test al, bh
        jnz .tok
        loop .t2
        dec bl
        jnz .t1
        stc
        ret
.tok:   clc
        ret

%else
; M14 (A17): send raises DTR and RTS, waits for DSR and CTS, then for THRE, then writes. AL comes back as the character on success AND on every timeout;
; AH is the last line status (bit 7 clear) on success, the last status read from the failing wait with bit 7 set on a timeout. Each wait has its own full
; budget. Nothing is lowered on exit. Receive drops RTS (DTR only), waits for DSR then data-ready, AH is masked to the error bits; a timeout is AH = the last
; status | 80h, AL = 0. A 3-wire cable leaves DSR/CTS undriven, so every send then times out once (docs: bench note).
.send:  mov si, ax
        lea dx, [di + 4]
        mov al, 3
        out dx, al              ; MCR = DTR + RTS
        lea dx, [di + 6]
        mov bl, 0x30            ; MSR bits 5 (DSR) and 4 (CTS), both
        call .tw
        jc .stmo
        lea dx, [di + 5]
        mov bl, 0x20            ; LSR bit 5, THR empty
        call .tw
        jc .stmo
        mov dx, di
        mov ax, si
        out dx, al
        lea dx, [di + 5]
        in al, dx
        mov bl, al
        mov ax, si              ; AL = the character
        mov ah, bl
        and ah, 0x7F
%ifdef BUG_G5_MCR_CLEAR         ; RED fixture (A17): DTR and RTS lowered on the way out
        push ax
        lea dx, [di + 4]
        xor al, al
        out dx, al
        pop ax
%endif
        jmp short .out
.stmo:  mov ax, si              ; AL = the character; AH = the last status of the wait that failed
        mov ah, bl
        or ah, 0x80
        jmp short .out
.recv:  lea dx, [di + 4]
        mov al, 1
        out dx, al              ; MCR = DTR only: RTS dropped to ask the sender for data
        lea dx, [di + 6]
        mov bl, 0x20            ; DSR
        call .tw
        jc .rtmo
        lea dx, [di + 5]
        mov bl, 0x01            ; data ready
        call .tw
        jc .rtmo
        mov ah, bl
        and ah, 0x1E
        mov dx, di
        in al, dx
        jmp short .out
.rtmo:  mov ah, bl
        or ah, 0x80
        xor al, al
        jmp short .out
.bad:   mov ah, 0x80
.out:   pop bp
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        pop ds
        iret
.tw:    mov bh, bl              ; DX = the status port, BL = the bits that must all read 1 -> tk_poll: BL = the last value read, CF = timed out
        push cx
        push bx
        mov bx, [bp + 6]        ; original DX = port index
        mov cl, [bx + 0x7C]
        pop bx
        call tk_poll
        pop cx
        ret

; tk_poll: poll port DX until every bit of BH reads 1, for CL units of about 1 s each (18 BDA ticks per unit, elapsed ticks taken modulo the day), DS = 40h.
; CL = 0 means one look and no wait (not 256). A pass-count cap of 12 x 65,536 passes per unit (three times the classic count) ends the wait if IRQ0 is stopped.
; out: BL = the last value read, CF = 1 timed out. AX and flags clobbered, DX = the port again. New design for the 286 class (no image of the period counts ticks): see docs.
tk_poll:
        push cx
        push si
        push di
        push bp
        mov bp, sp
        sub sp, 8               ; [bp-2] start low, [bp-4] start high, [bp-6] last low word seen, [bp-8] outer passes left
        mov di, dx
        mov al, cl
        mov ah, 12
        mul ah
        mov [bp - 8], ax        ; outer passes left (units x 12)
        mov al, cl
        mov ah, 18
        mul ah
        mov si, ax              ; budget in ticks
        mov dx, di
        in al, dx
        mov bl, al
        and al, bh
        cmp al, bh
        je .ok
        test si, si
        jz .to                  ; 0 units: no wait
        call tk_now
        mov [bp - 2], ax
        mov [bp - 4], dx
        mov [bp - 6], ax
.outer: xor cx, cx
.in:    mov dx, di
        in al, dx
        mov bl, al
        and al, bh
        cmp al, bh
        je .ok
        mov ax, [0x6C]
        cmp ax, [bp - 6]
        je .nc
        mov [bp - 6], ax
        call tk_now
        sub ax, [bp - 2]
        sbb dx, [bp - 4]
        jnb .nb
%ifndef BUG_G5_NOWRAP           ; RED fixture (A18): no midnight adjustment, a rollover during the wait reads as an enormous elapsed time
        add ax, 0xB0            ; the count restarted at midnight: add the day (1800B0h ticks)
        adc dx, 0x18
%endif
.nb:    test dx, dx
        jnz .to
        cmp ax, si
        jae .to
.nc:    loop .in
%ifndef BUG_G5_NOCAP            ; RED fixture (A18): no pass-count cap, a stopped IRQ0 hangs the call
        dec word [bp - 8]
        jnz .outer
%else
        jmp .outer
%endif
.to:    stc
        jmp short .x
.ok:    clc
.x:     mov dx, di              ; fix: DX is the polled port on every exit (the elapsed-ticks high word was left here on a time-out, and INT 17h reads the status from DX next)
        mov sp, bp
        pop bp
        pop di
        pop si
        pop cx
        ret
tk_now:                         ; DX:AX = BDA tick count (40:6E:6C), read until the high word is steady (an IRQ0 between the two reads cannot tear it). DS = 40h
.r:     mov dx, [0x6E]
        mov ax, [0x6C]
        cmp dx, [0x6E]
        jne .r
        ret
%endif

%ifdef ATLAS_MONITOR
; ---- break-in window ----
mon_window:
        pusha
        push ds
        mov ax, 0x40
        mov ds, ax
        cmp word [0], 0
        je .out                 ; no COM1: silently skipped
        mov al, 0x3D
        call cmos_rd
        test al, 1
        jnz .out                ; Setup: Monitor = Off
        mov al, 0x3A
        call cmos_rd
        mov bx, 5               ; POST quick: about 0.3 s
%ifdef SETUPPW_ON
        test al, 1              ; v0.95: 3Ah holds more than the memory test
%elifdef SHADOW_ON
        test al, 1              ; 0.95: bits 7, 6 are the shadow RAM settings
%else
        test al, al
%endif
        jz .t
        mov bx, 18              ; thorough: about 1 s
.t:     add bx, [0x6C]
%ifndef M17_NO_BOUNDED
        mov di, [0x6C]          ; M17 B1-11: DI = the tick last seen, CX = passes since it moved
        B111_RELOAD
%endif
        xor si, si
.w:     mov dx, [0]
        add dx, 5
        in al, dx
        test al, 1
        jz .nb
        sub dx, 5
        in al, dx
%ifdef BUG_ANYBYTE
        jmp short .enter        ; RED: any byte enters the monitor
%endif
        mov ah, [cs:si + s_hs]
        cmp al, ah
        jne .mm
        inc si
        cmp si, HS_LEN
        je .enter
        jmp short .nb
.mm:    xor si, si
        cmp al, [cs:s_hs]
        jne .nb
        inc si
.nb:    mov ax, [0x6C]
%ifndef M17_NO_BOUNDED
        cmp ax, di
        je .st
        mov di, ax
        B111_RELOAD
        jmp short .ck
.st:    loop .ck
        jmp short .out          ; the tick has not moved for 65,536 passes: IRQ 0 is dead, the window ends
.ck:
%endif
        sub ax, bx
        js .w
.out:   pop ds
        popa
        ret
.enter: mov si, s_mvid
        call puts
        call mon_run
        jmp short .out

; ---- monitor ----
mputc:  jmp ser_tx
mputs:  cs lodsb
        test al, al
        jz .e
%ifndef M19_NO_V095PACK
        js .sp
%endif
        call mputc
        jmp mputs
%ifndef M19_NO_V095PACK
.sp:    and ax, 0x7F            ; v0.95: 80h + n = n spaces (s_help's columns)
        push cx
        xchg ax, cx
.s:     mov al, ' '
        call mputc
        loop .s
        pop cx
        jmp mputs
%endif
.e:     ret
mcrlf:  mov al, 13
        call mputc
        mov al, 10
        jmp mputc
mhex4:  push ax
        mov al, ah
        call mhex2
        pop ax
mhex2:  push ax
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp mputc
mgetc:  push dx
        mov dx, [0x400]
        add dx, 5
.l:     in al, dx
        test al, 1
        jz .l
        sub dx, 5
        in al, dx
        pop dx
        ret
mgetc_t:                        ; AL, CF = 1 on a 2 s timeout (M17 B1-11: or on a tick that has not moved for 65,536 passes, a dead IRQ 0). Keeps CX, SI
        push dx
        push bx
%ifndef M17_NO_BOUNDED
        push cx
        push si
%endif
        mov bx, [0x46C]
%ifndef M17_NO_BOUNDED
        mov si, bx              ; SI = the tick last seen, CX = passes since it moved
        B111_RELOAD
%endif
        add bx, 36
        mov dx, [0x400]
        add dx, 5
.l:     in al, dx
        test al, 1
        jnz .g
        mov ax, [0x46C]
%ifndef M17_NO_BOUNDED
        cmp ax, si
        je .st
        mov si, ax
        B111_RELOAD
        jmp short .ck
.st:    loop .ck
        jmp short .to
.ck:
%endif
        sub ax, bx
        js .l
.to:    stc
        jmp short .x
.g:     sub dx, 5
        in al, dx
        clc
.x:
%ifndef M17_NO_BOUNDED
        pop si
        pop cx
%endif
        pop bx
        pop dx
        ret

mon_run:
        push ds
        push es
        xor ax, ax
        mov ds, ax
        mov es, ax
        mov [MB_SS], ss
        mov [MB_SP], sp
        cli
        mov ss, ax
        mov sp, MB_STK
        sti
        mov byte [MB_BAD], 0
        mov si, s_mbanner
        call mputs
mon_prompt:
        xor ax, ax
        mov ds, ax
        mov es, ax
        cld
        mov si, s_prompt
        call mputs
        call mgetline
%ifndef BUG_MON_NOSTRIP
        mov si, MB_BUF          ; M9d (F5): the host repeats the handshake while it waits: the tail of one ("!" or "ATLAS!") that arrives after the
        mov bx, si              ; monitor started would prefix the first command ("!help" -> "? (help)" on iron). Strip a leading run of the handshake
.hs:    mov al, [si]            ; characters (A T L S upper case, !) up to and including its last '!'; a command never starts with one.
        cmp al, '!'
        jne .hn
        inc si
        mov bx, si
        jmp short .hs
.hn:    cmp al, 'A'
        je .ha
        cmp al, 'T'
        je .ha
        cmp al, 'L'
        je .ha
        cmp al, 'S'
        jne .hd
.ha:    inc si
        jmp short .hs
.hd:    cmp bx, MB_BUF
        je .hok
        mov si, bx
        mov di, MB_BUF
.hm:    lodsb
        stosb
        test al, al
        jnz .hm
.hok:
%endif
        call mtok
        cmp byte [MB_NTOK], 0
        je mon_prompt
        mov bx, mon_cmds
.f:     cmp byte [cs:bx], 0
        je .unk
        mov si, [MB_TOK]
        mov di, bx
.c:     mov al, [si]
        mov ah, [cs:di]
        cmp al, ah
        jne .sk
        test al, al
        jz .hit
        inc si
        inc di
        jmp short .c
.sk:    mov al, [cs:bx]
        inc bx
        test al, al
        jnz .sk
        add bx, 2
        jmp short .f
.hit:   call [cs:di + 1]
        jc .exit
        jmp mon_prompt
.unk:   mov si, s_unk
        call mputs
        jmp mon_prompt
.exit:  cli
        mov ax, [MB_SS]
        mov bx, [MB_SP]
        mov ss, ax
        mov sp, bx
        sti
        pop es
        pop ds
        ret

mgetline:
        mov di, MB_BUF
.c:     call mgetc
        cmp al, 0x0A
        je .c
        cmp al, 0x0D
        je .d
        cmp al, 8
        je .bs
        cmp al, 0x7F
        je .bs
        cmp al, 0x20
        jb .c
        cmp di, MB_BUF + 60
        jae .c
        stosb
        call mputc
        jmp .c
.bs:    cmp di, MB_BUF
        je .c
        dec di
        mov al, 8
        call mputc
        mov al, ' '
        call mputc
        mov al, 8
        call mputc
        jmp .c
.d:     mov byte [di], 0
        jmp mcrlf

mtok:   mov si, MB_BUF
        mov di, MB_TOK
        mov byte [MB_NTOK], 0
.s:     mov al, [si]
        test al, al
        jz .e
        cmp al, ' '
        jne .st
        inc si
        jmp .s
.st:    cmp byte [MB_NTOK], 6
        jae .e
        mov [di], si
        add di, 2
        inc byte [MB_NTOK]
.t:     mov al, [si]
        test al, al
        jz .e
        cmp al, ' '
        je .z
        cmp al, 'A'
        jb .n
        cmp al, 'Z'
        ja .n
        or al, 0x20
        mov [si], al
.n:     inc si
        jmp .t
.z:     mov byte [si], 0
        inc si
        jmp .s
.e:     ret

mtokp:                          ; CL = index -> SI; CF = 1 missing
        cmp cl, [MB_NTOK]
        jae .m
        xor ch, ch
        mov si, cx
        shl si, 1
        mov si, [MB_TOK + si]
        clc
        ret
.m:     stc
        ret
mhexp:                          ; SI -> hex number in AX; CF = 1 no digits
        push bx
        xor ax, ax
        xor bh, bh
.l:     mov bl, [si]
        sub bl, '0'
        jb .d
        cmp bl, 9
        jbe .ok
        sub bl, 'a' - '0'
        jb .d
        cmp bl, 5
        ja .d
        add bl, 10
.ok:    shl ax, 4
        or al, bl
        inc si
        inc bh
        jmp .l
.d:     cmp bh, 1
        pop bx
        ret
marg:   call mtokp              ; CL = token index -> AX
        jc .r
        jmp mhexp
.r:     ret
maddr:  call mtokp              ; seg:off or off -> BX = seg, DI = off
        jc .r
        call mhexp
        jc .r
        cmp byte [si], ':'
        jne .ns
        inc si
        mov bx, ax
        call mhexp
        jc .r
        mov di, ax
        clc
        ret
.ns:    xor bx, bx
        mov di, ax
        clc
.r:     ret
merr:   mov si, s_err
        call mputs
        clc
        ret
maddrp: mov ax, bx              ; print BX:DI
        call mhex4
        mov al, ':'
        call mputc
        mov ax, di
        jmp mhex4

c_help: mov si, s_help
        call mputs
        clc
        ret
c_db:   mov dl, 1
        jmp short mdump
c_dw:   mov dl, 2
mdump:  mov cl, 1
        call maddr
        jc merr
        mov bp, 0x40
        cmp dl, 2
        jne .d
        mov bp, 0x20
.d:     mov cl, 2
        call marg
        jc .n
        mov bp, ax
.n:     mov es, bx
.line:  call maddrp
        mov cx, 16
        cmp dl, 2
        jne .b
        mov cx, 8
.b:     test bp, bp
        jz .end
        mov al, ' '
        call mputc
        cmp dl, 2
        je .w
        mov al, [es:di]
        call mhex2
        inc di
        jmp short .nx
.w:     mov ax, [es:di]
        call mhex4
        add di, 2
.nx:    dec bp
        loop .b
.end:   call mcrlf
        test bp, bp
        jnz .line
        clc
        ret
c_eb:   mov dl, 1
        jmp short mwr
c_ew:   mov dl, 2
mwr:    mov cl, 1
        call maddr
        jc merr
        mov es, bx
        mov bp, 2
.v:     mov cx, bp
        call marg
        jc .e
        push ax
        call maddrp
        mov si, s_wr
        call mputs
        pop ax
        push ax
        cmp dl, 2
        je .ww
        mov [es:di], al
        call mhex2
        mov si, s_now
        call mputs
        mov al, [es:di]
        call mhex2
        inc di
        jmp short .cp
.ww:    mov [es:di], ax
        call mhex4
        mov si, s_now
        call mputs
        mov ax, [es:di]
        call mhex4
        add di, 2
.cp:    mov al, ')'
        call mputc
.nx:    pop ax
        call mcrlf
        inc bp
        jmp .v
.e:     cmp bp, 2
        je merr
        clc
        ret
c_ib:   mov cl, 1
        call marg
        jc merr
        mov dx, ax
        in al, dx
        mov bl, al
        mov si, s_in
        call mputs
        mov ax, dx
        call mhex4
        mov si, s_eq
        call mputs
        mov al, bl
        call mhex2
        call mcrlf
        clc
        ret
c_iw:   mov cl, 1
        call marg
        jc merr
        mov dx, ax
        in ax, dx
        mov bx, ax
        mov si, s_in
        call mputs
        mov ax, dx
        call mhex4
        mov si, s_eq
        call mputs
        mov ax, bx
        call mhex4
        call mcrlf
        clc
        ret
c_ob:   mov bp, 1
        jmp short mout
c_ow:   mov bp, 2
mout:   mov cl, 1
        call marg
        jc merr
        mov bx, ax
        mov cl, 2
        call marg
        jc merr
        mov dx, bx
        cmp bp, 2
        je .w
        out dx, al
        jmp short .p
.w:     out dx, ax
.p:     push ax
        mov si, s_out
        call mputs
        mov ax, bx
        call mhex4
        mov si, s_wr
        call mputs
        pop ax
        cmp bp, 2
        je .pw
        call mhex2
        jmp short .c
.pw:    call mhex4
.c:     call mcrlf
        clc
        ret
c_cmos: mov cl, 1
        call mtokp
        jc .dump
        cmp word [si], 'se'
        jne .dump
        cmp byte [si + 2], 't'
        jne .dump
        mov cl, 2
        call marg
        jc merr
        and ax, 0x7F
        mov bx, ax
        mov cl, 3
        call marg
        jc merr
        mov dx, ax
        mov ah, al
        mov al, bl
        call cmos_wr
        mov si, s_cmos
        call mputs
        mov al, bl
        call mhex2
        mov si, s_wr
        call mputs
        mov al, dl
        call mhex2
        mov si, s_now
        call mputs
        mov al, bl
        call cmos_rd
        call mhex2
        mov si, s_nosum
        call mputs
        clc
        ret
.dump:  xor bx, bx
.r:     mov al, bl
        call mhex2
        mov al, ':'
        call mputc
        mov cx, 16
.c:     mov al, ' '
        call mputc
        mov al, bl
        call cmos_rd
        call mhex2
        inc bx
        loop .c
        call mcrlf
        cmp bx, 128
        jb .r
        clc
        ret
c_regs: mov si, s_rg
        call mputs
        mov ax, cs
        call mhex4
        mov si, s_rg2
        call mputs
        mov ax, ds
        call mhex4
        mov si, s_rg3
        call mputs
        mov ax, es
        call mhex4
        mov si, s_rg4
        call mputs
        mov ax, sp
        call mhex4
        call mcrlf
        mov si, bda_tab
.l:     mov al, [cs:si]
        test al, al
        jz .z
        mov dl, al
        mov bx, [cs:si + 1]
        add si, 3
        call mputs
        mov ax, 0x40
        test dl, 0x80           ; M9d2: bit 7 of the width byte = a field of the private block (PRIV_SEG), not the BDA
        jz .bs
        PSEGA
        and dl, 0x7F
.bs:    mov es, ax
        cmp dl, 2
        je .w
        mov al, [es:bx]
        call mhex2
        jmp short .n
.w:     mov ax, [es:bx]
        call mhex4
.n:     call mcrlf
        jmp .l
.z:     clc
        ret
c_load: mov cl, 1
        call maddr
        jc merr
        mov [MB_ADDR], di
        mov [MB_ADDR + 2], bx
        mov cl, 2
        call marg
        jc merr
        test ax, ax
        jz merr
        mov [MB_LEN], ax
        mov ax, bx
        mov dx, ax
        shl ax, 4
        shr dx, 12
        add ax, di
        adc dx, 0
        test dx, dx
        jnz .r1
        cmp ax, 0x7000
        jb .rng
.r1:    add ax, [MB_LEN]
        adc dx, 0
%ifndef BUG_M17_LOADPRIV        ; RED fixture (M17, review s3 #7): the end may reach A0000h, through the BIOS private block
%ifndef M17_NO_LOADPRIV         ; M16 configuration (tools/m17_changes.json): the M16 code, the end may reach A0000h
%ifdef M19_BASEMEM
        push bx                 ; M19: the load must end at or below the block's physical address, the block found (segment * 16)
        push cx
        PSEG bx
        mov cx, bx
        shl cx, 4               ; CX = the low 16 bits
        shr bx, 12              ; BX = bits 19-16
        cmp dx, bx
        jne .m19c
        cmp ax, cx
.m19c:  pop cx
        pop bx
        ja .rng
        jmp .ok
%else
        cmp dx, PRIV_PHYS >> 16 ; M17 (review s3 #7): the load must end at or below PRIV_PHYS (9FC00h), the start of the BIOS private block
        ja .rng
        jb .ok
        cmp ax, PRIV_PHYS & 0xFFFF
        ja .rng
%endif
%else
        cmp dx, 0x0A
        ja .rng
        jb .ok
        test ax, ax
        jnz .rng
%endif
%else
        cmp dx, 0x0A
        ja .rng
        jb .ok
        test ax, ax
        jnz .rng
%endif
.ok:    mov byte [MB_BAD], 1
        mov si, s_ready
        call mputs
        call maddrp
        mov al, ' '
        call mputc
        mov ax, [MB_LEN]
        call mhex4
        call mcrlf
        mov es, bx
        mov cx, [MB_LEN]
        xor bl, bl
.rx:    call mgetc_t
        jc .to
        stosb
        add bl, al
        loop .rx
        call mgetc_t
        jc .to
        mov bh, al
        add al, bl
%ifndef BUG_NOCHKSUM
        jnz .bad
%endif
        mov byte [MB_BAD], 0
        mov si, s_loaded
        call mputs
        mov ax, [MB_LEN]
        call mhex4
        mov si, s_at
        call mputs
        mov di, [MB_ADDR]
        mov bx, [MB_ADDR + 2]
        call maddrp
        mov si, s_ckok
        call mputs
        clc
        ret
.bad:   mov si, s_ckbad
        call mputs
        mov al, bl
        neg al
        call mhex2
        mov si, s_got
        call mputs
        mov al, bh
        call mhex2
        mov si, s_untrust
        call mputs
        clc
        ret
.to:    mov si, s_to
        call mputs
        mov ax, [MB_LEN]
        sub ax, cx
        call mhex4
        call mcrlf
        clc
        ret
.rng:   mov si, s_rng
        call mputs
        clc
        ret
c_go:   mov cl, 1
        call maddr
        jc merr
        cmp byte [MB_BAD], 0
        jne .no
        mov si, s_go
        call mputs
        call maddrp
        call mcrlf
        push cs
        push word .ret
        push bx
        push di
        mov ds, bx
        mov es, bx
        xor ax, ax
        xor bx, bx
        xor cx, cx
        xor dx, dx
        xor si, si
        xor di, di
        retf
.ret:   mov dx, ax
        xor ax, ax
        mov ds, ax
        mov es, ax
        cli
        mov ss, ax
        mov sp, MB_STK
        sti
        cld
        mov si, s_ret
        call mputs
        mov ax, dx
        call mhex4
        call mcrlf
        jmp mon_prompt
.no:    mov si, s_nogo
        call mputs
        clc
        ret
c_sum:  push ds                 ; M11: plain 16-bit sum of the bytes F000:0000-FFFF, the 64 KB window the CPU sees the ROM image in (the whole COMBINED image)
        push cs
        pop ds
        xor bx, bx
%ifdef BUG_SUM_SHORT
        mov si, 1               ; RED fixture: starts at the second byte and stops one short
        mov cx, 0xFFFF
%else
        xor si, si
        xor cx, cx              ; CX = 0: 65536 iterations
%endif
.s:     lodsb
        mov ah, 0
        add bx, ax
        loop .s
        pop ds
        mov si, s_sum
        call mputs
        mov ax, bx
        call mhex4
        call mcrlf
        clc
        ret
c_crc:  push ds                 ; M12 (D47): standard CRC-32 (CRC-32/ISO-HDLC, zlib/PKZIP) of the 65,536 bytes F000:0000-FFFF, the whole COMBINED image as the CPU sees it
        push cs
        pop ds
%ifdef BUG_CRC_LATE
        mov si, 1               ; RED fixture: starts one byte late (and ends at FFFF, so also one byte short)
        mov cx, 0xFFFF
%elifdef BUG_CRC_SHORT
        xor si, si
        mov cx, 0xFFFF          ; RED fixture: one byte short
%else
        xor si, si
        xor cx, cx              ; CX = 0: 65536 bytes
%endif
        call crc32_buf
        pop ds
        push ax                 ; the result survives mputs (it clobbers AX)
        push dx
        mov si, s_crc
        call mputs
        pop ax
        call mhex4              ; high word first
        pop ax
        call mhex4
        call mcrlf
        clc
        ret
; crc32_buf: DS:SI = data, CX = byte count (0 = 65536).  Returns DX:AX = CRC-32 (init FFFFFFFF, reflected, xorout FFFFFFFF); SI advances.  Bitwise, 8 shift/xor
; steps per byte, no table; no port access, no CLI/STI: interrupts keep running, and the loop count is fixed, so it cannot hang.
CRC_POLY_LO equ 0x8320          ; 0EDB88320h, the reflected form of 04C11DB7h
CRC_POLY_HI equ 0xEDB8
%ifdef BUG_CRC_POLY
%define CRC_POLY_HI_USED 0xEDB9 ; RED fixture: wrong polynomial
%else
%define CRC_POLY_HI_USED CRC_POLY_HI
%endif
%macro CRCBIT 0
        shr dx, 1
        rcr ax, 1
        jnc %%n
        xor ax, CRC_POLY_LO
        xor dx, CRC_POLY_HI_USED
%%n:
%endmacro
crc32_buf:
        mov ax, 0xFFFF
        mov dx, ax
.b:     xor al, [si]
        inc si
%ifndef M19_NO_V095PACK
        push cx
        mov cx, 8               ; v0.95: a loop, a little slower than the 8 steps written out
.k:     CRCBIT
        loop .k
        pop cx
%else
%rep 8
        CRCBIT
%endrep
%endif
        loop .b
%ifndef BUG_CRC_NOXOR
        not ax
        not dx
%endif
        ret
c_boot: mov si, s_boot
        call mputs
        stc
        ret
c_reset: mov si, s_reset
        call mputs
        mov word [0x472], 0x1234
        xor al, al
        call kbc_a20
        jmp 0xF000:entry

%macro CMD 2
        db %1, 0
        dw %2
%endmacro
mon_cmds:
        CMD 'help', c_help
        CMD '?', c_help
        CMD 'db', c_db
        CMD 'dw', c_dw
        CMD 'eb', c_eb
        CMD 'ew', c_ew
        CMD 'i', c_ib
        CMD 'ib', c_ib
        CMD 'iw', c_iw
        CMD 'o', c_ob
        CMD 'ob', c_ob
        CMD 'ow', c_ow
        CMD 'cmos', c_cmos
        CMD 'regs', c_regs
        CMD 'bda', c_regs
        CMD 'load', c_load
        CMD 'go', c_go
        CMD 'sum', c_sum
        CMD 'crc32', c_crc
        CMD 'boot', c_boot
        CMD 'reset', c_reset
        db 0
%macro BD 3
        db %1
        dw %2
        db %3, 0
%endmacro
bda_tab:
        BD 2, 0x00, 'COM1 = '
        BD 2, 0x02, 'COM2 = '
        BD 2, 0x04, 'COM3 = '
        BD 2, 0x06, 'COM4 = '
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
        BD 2, 0x10, 'equipment = '
%else
        BD 2, 0x10, 'equip flags = '
%endif
        BD 2, 0x13, 'base KB = '
        BD 1, 0x17, 'kbd flags = '
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
        BD 1, 0x49, 'video mode = '
%else
        BD 1, 0x49, 'display mode = '
%endif
        BD 2, 0x6C, 'ticks (low) = '
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
        BD 1, 0x75, 'hard disks = '
%else
        BD 1, 0x75, 'disk count = '
%endif
        BD 0x81, WARM_FLG, 'warm flag (private block) = '
        BD 0x81, SER_MIR, 'POST mirror (private block) = '
%ifndef M15_NO_MIR
%ifndef BUG_M15_MIR_NOROW               ; RED fixture: the marker is kept but never shown
        BD 0x81, MIR_DRP, 'mirror dropout (private block) = '
%endif
%endif
        BD 0x81, CON_RED, 'console redirect (private block) = '
        db 0
s_mvid:  db 'Serial monitor: handshake received on COM1', 13, 10, 0
%ifdef ATLAS_OLD_BANNER
s_mbanner: db 13, 10, 'Atlas monitor ', ATLAS_VERSION, ' (help for commands)', 13, 10, 0
%elifdef ATLAS_BUILD
s_mbanner: db 13, 10, 'Atlas monitor v', ATLAS_VERSION, ' test ', ATLAS_BUILD, ' (help for commands)', 13, 10, 0
%else
s_mbanner: db 13, 10, 'Atlas monitor v', ATLAS_VERSION, ' (help for commands)', 13, 10, 0
%endif
s_prompt: db '> ', 0
s_unk:   db '? (help)', 13, 10, 0
s_err:   db 'ERR usage (help)', 13, 10, 0
s_wr:    db ' <= ', 0
s_now:   db ' (now ', 0
s_in:    db 'in ', 0
s_out:   db 'out ', 0
s_eq:    db ' = ', 0
s_cmos:  db 'cmos ', 0
s_nosum: db ') (checksum NOT updated)', 13, 10, 0
s_rg:    db 'CS=', 0
s_rg2:   db ' DS=', 0
s_rg3:   db ' ES=', 0
s_rg4:   db ' SP=', 0
s_ready: db 'READY ', 0
s_loaded: db 'loaded ', 0
s_at:    db ' bytes at ', 0
s_ckok:  db ', checksum OK', 13, 10, 0
s_ckbad: db 'ERR checksum: computed ', 0
s_got:   db ' got ', 0
s_untrust: db ' - memory NOT trusted, go disabled until a good load', 13, 10, 0
s_to:    db 'ERR timeout after bytes: ', 0
%ifndef BUG_M17_LOADPRIV
%ifndef M17_NO_LOADPRIV
s_rng:   db 'ERR range (load needs 0000:7000..9FBFF)', 13, 10, 0
%else
s_rng:   db 'ERR range (load needs 0000:7000..9FFFF)', 13, 10, 0
%endif
%else
s_rng:   db 'ERR range (load needs 0000:7000..9FFFF)', 13, 10, 0
%endif
s_go:    db 'go ', 0
s_ret:   db 'returned AX=', 0
s_nogo:  db 'ERR last load failed; go refused', 13, 10, 0
s_boot:  db 'booting', 13, 10, 0
s_sum:   db 'sum F000:0000-FFFF (65536 bytes, plain 16-bit byte sum) = ', 0
s_crc:   db 'crc32 F000:0000-FFFF (65536 bytes, CRC-32/ISO-HDLC) = ', 0
s_reset: db 'resetting', 13, 10, 0
%ifndef M19_NO_V095PACK
%macro HLP 2                    ; a command, its text from column 26: the blanks between them are one byte (mputs)
%strlen %%n %1
        db %1, 0x80 + 26 - %%n, %2, 13, 10
%endmacro
s_help:
        HLP 'help | ?', 'this list'
        HLP 'db seg:off [n]', 'dump n bytes (hex; a bare offset = segment 0)'
        HLP 'dw seg:off [n]', 'dump n words'
        HLP 'eb seg:off v [v..]', 'write bytes, echo the read-back'
        HLP 'ew seg:off v [v..]', 'write words, echo the read-back'
        HLP 'i | ib port', 'read a byte from an I/O port'
        HLP 'iw port', 'read a word from an I/O port'
        HLP 'o | ob port v', 'write a byte to an I/O port'
        HLP 'ow port v', 'write a word to an I/O port'
        HLP 'cmos [dump]', 'dump CMOS 00-7F'
        HLP 'cmos set reg val', 'write one CMOS byte (checksum NOT updated)'
        HLP 'regs | bda', 'CS DS ES SP and a BDA summary'
        HLP 'load seg:off len', 'then len bytes + checksum (-sum); not below 7000h'
        HLP 'go seg:off', 'far call the loaded program (it returns with retf)'
        HLP 'sum', '16-bit byte sum of F000:0000-FFFF (the ROM image)'
        HLP 'crc32', 'CRC-32 of F000:0000-FFFF (takes a while)'
        HLP 'boot', 'leave the monitor, continue to INT 19h'
        HLP 'reset', 'warm reset (as Ctrl-Alt-Del)'
        db 0
%else
s_help:  db 'help | ?                  this list', 13, 10
         db 'db seg:off [n]            dump n bytes (hex; a bare offset = segment 0)', 13, 10
         db 'dw seg:off [n]            dump n words', 13, 10
         db 'eb seg:off v [v..]        write bytes, echo the read-back', 13, 10
         db 'ew seg:off v [v..]        write words, echo the read-back', 13, 10
         db 'i | ib port               read a byte from an I/O port', 13, 10
         db 'iw port                   read a word from an I/O port', 13, 10
         db 'o | ob port v             write a byte to an I/O port', 13, 10
         db 'ow port v                 write a word to an I/O port', 13, 10
         db 'cmos [dump]               dump CMOS 00-7F', 13, 10
         db 'cmos set reg val          write one CMOS byte (checksum NOT updated)', 13, 10
         db 'regs | bda                CS DS ES SP and a BDA summary', 13, 10
         db 'load seg:off len          then len bytes + checksum (-sum); not below 7000h', 13, 10
         db 'go seg:off                far call the loaded program (it returns with retf)', 13, 10
         db 'sum                       16-bit byte sum of F000:0000-FFFF (the ROM image)', 13, 10
         db 'crc32                     CRC-32 of F000:0000-FFFF (takes a while)', 13, 10
         db 'boot                      leave the monitor, continue to INT 19h', 13, 10
         db 'reset                     warm reset (as Ctrl-Alt-Del)', 13, 10, 0
%endif
%endif                              ; ATLAS_MONITOR: the break-in window and the monitor
