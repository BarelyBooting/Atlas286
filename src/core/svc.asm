; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M2: BIOS services other than INT 13h/10h (own code, from public AT conventions).
; INT 08 tick, 09 keyboard, 11, 12, 14, 15, 16, 17, 18, 19, 1A and vector installation.
%macro VEC 2
        dw %1 * 4, %2
%endmacro
vec_table:
        VEC 0x08, int08
        VEC 0x09, int09
        VEC 0x10, int10
        VEC 0x11, int11
        VEC 0x12, int12
        VEC 0x13, int13
%ifndef M15_NO_STOR
        VEC 0x40, int40         ; M15 STOR (G03): the diskette entry, stored with the combined INT 13h and before either scan phase, so a ROM that hooks INT 13h finds it valid
%endif
        VEC 0x14, int14
        VEC 0x15, int15
        VEC 0x16, int16
        VEC 0x17, int17
        VEC 0x02, nmi_int
        VEC 0x75, int75
        VEC 0x18, int18
        VEC 0x19, int19
        VEC 0x1A, int1a
        VEC 0x70, int70
        VEC 0x71, int71         ; F1: IRQ9 -> INT 0Ah, the AT's redirect of the cascaded IRQ2
        VEC 0x0A, irq_master    ; F1: IRQ2 default: end of interrupt for the master only (the slave was ended by INT 71h)
%ifdef ATLAS_FLOPPY
        VEC 0x0E, int0e
%endif
%ifndef M17_NO_PRTSC
        VEC 0x05, int05         ; M17 B2-04 (D143 T-08): Print Screen; the handler, like every vector here (F000:FF54 is its fixed near JMP, src/core/entries.asm); M16 left INT 05h at the IRET at FF53
%endif
%ifndef NO_EXC_HANDLERS
%ifndef M17_NO_EXC              ; M16 configuration (tools/m17_changes.json): both vectors stay dummy_int
        VEC 0x00, exc00         ; M17 T1-1 (D121): divide error and invalid opcode report the faulting CS:IP and halt (src/core/exc.asm); was dummy_int, which re-ran the fault for ever
        VEC 0x06, exc06
%endif
%endif
VEC_N   equ ($ - vec_table) / 4

install_vectors:
        push es
        xor ax, ax
        mov es, ax
        mov si, vec_table
        mov cx, VEC_N
        cld
.l:     cs lodsw
        mov di, ax
        cs lodsw
        stosw
        mov ax, 0xF000
        stosw
        loop .l
        pop es
        ret

; F1: IRQ9 (the AT's IRQ2 pin, on the slave) arrives as INT 71h; the BIOS ends it on the slave and calls INT 0Ah, which a DOS driver for an IRQ2 card hooks. That handler ends the interrupt on the master (or chains
; to the default irq_master below, which does).
int71:  push ax
        mov al, 0x20
        out 0xA0, al
%ifndef M18_NO_IS15
        push ds                 ; M18 IS-15 (D176, tools/m18_changes.json): an IRQ9 nobody claimed (INT 0Ah is still F000:irq_master) is masked on the slave, as
        xor ax, ax              ; the AT masks an unexpected interrupt, so a card that holds IRQ2/9 cannot storm once M17 opened it at POST (D145). irq_master
        mov ds, ax              ; still sends the master's EOI below; a driver that hooked INT 0Ah keeps its line open
        cmp word [0x0A * 4], irq_master
        jne .h
        cmp word [0x0A * 4 + 2], 0xF000
        jne .h
        in al, 0xA1
        or al, 0x02
        out 0xA1, al
.h:     pop ds
%endif
        pop ax
        int 0x0A
        iret
irq_master:
        push ax
        mov al, 0x20
        out 0x20, al
        pop ax
        iret

int08:
        push ds
        push ax
        push dx
        mov ax, 0x40
        mov ds, ax
        inc word [0x6C]
        jnz .n
        inc word [0x6E]
.n:
%ifdef ATLAS_FLOPPY
        cmp byte [0x40], 0      ; M6: floppy motor timeout
        je .nm
        dec byte [0x40]
        jnz .nm
        and byte [0x3F], 0xF0
        mov dx, 0x3F2
%ifndef M18_NO_FL10
        mov al, [0x3F]          ; M18 FL-10 (D176, tools/m18_changes.json): motors off, the drive select kept (40:3F bits 4-5, the shadow of the write-only
        shr al, 4               ; DOR), DMA/IRQ and the controller left enabled, so a program that owns the controller (floppy tape) keeps its selection
        and al, 3
        or al, 0x0C
%else
        mov al, 0x0C
%endif
%ifdef BUG_M19_MOTOR_TMO
        or al, 0x20             ; RED (tests/test_floppy_motor.py): the time-out leaves drive B's motor on
%endif
        out dx, al
.nm:
%endif
%ifndef BUG_NOLEDTMO
        call led_tick           ; M9e (F6): LED command timeout
%endif
        cmp word [0x6E], 0x18
        jne .e
        cmp word [0x6C], 0xB0
        jne .e
        xor ax, ax
        mov [0x6C], ax
        mov [0x6E], ax
        mov byte [0x70], 1
.e:     int 0x1C
        mov al, 0x20
        out 0x20, al
        pop dx
        pop ax
        pop ds
        iret

; ---- INT 09h keyboard (own code from the public IBM AT convention; M2, M6, M9e, M9g, F1). Input: set-1 scan codes (the 8042 translates), E0 / E1 prefixes.
; BDA bits used: 40:17 shift flags (7 Ins on, 6 Caps, 5 Num, 4 Scroll, 3 Alt, 2 Ctrl, 1 LShift, 0 RShift); 40:18 held / state (7 Ins held, 6 Caps held, 5 Num held, 4 Scroll held, 3 Pause (hold) active,
; 2 SysRq held, 1 left Alt, 0 left Ctrl); 40:19 Alt+keypad accumulator; 40:96 (1 = E0 pending, 0 = E1 pending, 2 right Ctrl, 3 right Alt, 4 = an enhanced keyboard has been heard);
; 40:97 LEDs (M9e). Every path that has consumed a key byte ends in .done (clears the E0/E1 pending bits); .eoi is the end of the interrupt, .out the exit when the EOI was already given.
; Key words stored: (scan, ASCII) for characters, (scan, 00h) for function/Alt keys, (scan, E0h) for the gray keys (INT 16h AH=00h/01h turn E0h into 00h, AH=10h/11h show it).
; KB_INS toggle for the Ins key (keypad 0 as cursor key, or gray): once per press, 40:17 bit 7, held bit 40:18.7
%macro INS_TOGGLE 0
%ifndef NO_F1_INS
        cmp ah, 0x52
        jne %%n
%ifndef M19_NO_KBD5
        test byte [0x17], 0x0C  ; KBD-5 (issue 11): Ctrl+Insert and Alt+Insert are key words of their own, not the insert toggle
        jnz %%n
%endif
        test byte [0x18], 0x80
        jnz %%n
        or byte [0x18], 0x80
        xor byte [0x17], 0x80
%%n:
%endif
%endmacro

int09:  push ds
        pusha
        mov ax, 0x40
        mov ds, ax
        in al, 0x60
%ifdef BUG_SMOKE_DEAD09         ; RED fixture for tools/smoke.py (never a candidate): INT 09h reads the byte, ends the interrupt and does nothing else (no key ever reaches INT 16h)
        jmp .eoi
%endif
%ifndef BUG_NOLEDACK
        call led_ack            ; M9e (F6): an ACK/resend answering our LED / typematic command is consumed here (CF set), never a key
        jc .eoi
%endif
        mov ah, 0x4F            ; M9a: keyboard intercept; CF clear on return = key consumed
        stc
        int 0x15
%ifndef BUG_M15_C_IGN4F
        jnc .done               ; (M15 A1: the speed chord comes AFTER this, so a hook that swallows 4Ah swallows the chord)
%endif
        cmp al, 0xE0            ; F1: prefixes. E0 = gray key follows, E1 = the Pause sequence (E1 1D 45, E1 9D C5)
        jne .n0
%ifndef NO_F1_GRAY
        or byte [0x96], 0x12
%endif
        jmp .eoi
.n0:    cmp al, 0xE1
        jne .n1
%ifndef NO_F1_GRAY
        or byte [0x96], 0x11
%endif
        jmp .eoi
.n1:    test al, al             ; 00h / FFh: keyboard buffer overrun / error. Beep, no key
        jz .kerr
        cmp al, 0xFF
        jne .n2
.kerr:  call kb_beep
        jmp .done
.n2:    mov ah, al
        and ah, 0x7F            ; AH = scan code, AL bit 7 = break
        test byte [0x96], 0x01  ; E1 sequence: 1D is skipped, 45 (make) is Pause, everything else dropped
        jz .ne1
        cmp ah, 0x1D
        je .eoi
        cmp ah, 0x45
        jne .done
        test al, al
        js .done
%ifndef NO_F1_PAUSE
        jmp .pause
%else
        jmp .done
%endif
.ne1:   test byte [0x96], 0x02  ; E0 2A / E0 AA / E0 36 / E0 B6 are the "fake shifts" a 101-key keyboard wraps round Print Screen and the gray cursor keys with Num Lock: ignored
        jz .ne0
        cmp ah, 0x2A
        je .done
        cmp ah, 0x36
        je .done
.ne0:   cmp ah, 0x54            ; SysRq (make and break); M9a INT 15h 85h hook, F1: EOI first, 40:18 bit 2 while held
        jne .nsq
        test al, al
        js .sqb
        test byte [0x18], 0x04
%ifndef NO_F1_SYSRQ
        jnz .done               ; typematic repeat of the make: once only
        or byte [0x18], 0x04
%else
        nop
%endif
        mov ax, 0x8500
        jmp short .sqc
.sqb:   and byte [0x18], 0xFB
        mov ax, 0x8501
.sqc:   and byte [0x96], 0xFC
        push ax
        mov al, 0x20
        out 0x20, al
        pop ax
        sti
        int 0x15
        jmp .out
.nsq:   test al, al             ; Pause is active: the next make ends it and is dropped (a modifier is processed too, so Ctrl-Alt-Del still works from a pause)
        js .nhold
        test byte [0x18], 0x08
        jz .nhold
%ifndef M19_NO_KBD6
        cmp ah, 0x45            ; KBD-6 (issue 11): the repeat of the Num Lock key that started the pause (Ctrl+Num Lock held) does not end it
        je .done
%endif
        and byte [0x18], 0xF7
        cmp ah, 0x2A
        je .nhold
        cmp ah, 0x36
        je .nhold
        cmp ah, 0x1D
        je .nhold
        cmp ah, 0x38
        jne .done
.nhold: mov bl, 0x02            ; modifier mask for this key, if any
        cmp ah, 0x2A
        je .mod
        mov bl, 0x01
        cmp ah, 0x36
        je .mod
        mov bl, 0x04            ; F1: Ctrl and Alt exist twice (left in 40:18 bits 0/1, right in 40:96 bits 2/3): 40:17 is their OR
        mov dl, 0x01
        cmp ah, 0x1D
        je .lr
        mov bl, 0x08
        mov dl, 0x02
        cmp ah, 0x38
        je .lr
        mov bl, 0x40            ; M9e (F6): lock keys. 40:17 bits 6/5/4 = Caps/Num/Scroll state, 40:18 the same bits = key held (typematic must not re-toggle)
        cmp ah, 0x3A
        je .lock
        mov bl, 0x20
        cmp ah, 0x45
        je .lck2
        mov bl, 0x10
        cmp ah, 0x46
        jne .nolk
.lck2:  test byte [0x17], 0x04  ; Ctrl-NumLock = Pause, Ctrl-ScrollLock = Break (not lock toggles)
        jz .lock
        test al, al
        js .done
        cmp ah, 0x46
        je .brk
%ifndef NO_F1_PAUSE
        jmp .pause
%else
        jmp .done
%endif
.lock:  test al, al
        js .lbrk
%ifndef BUG_NOLEDHELD
        test [0x18], bl
        jnz .done               ; held down: typematic repeat
%endif
        or [0x18], bl
        xor [0x17], bl
%ifndef BUG_NOLED
        call led_kick
%endif
        jmp .done
.lbrk:  not bl
        and [0x18], bl
        jmp .done
.nolk:  test al, al
        jns .key
%ifdef M15_A1
%ifndef BUG_M15_C_NOBREAK
        cmp ah, 0x4A            ; M15 A1: keypad minus released: the next press with Ctrl+Alt toggles the speed again
        jne .nob4a
        PV and byte [SPD_ST], 0xFE
.nob4a:
%endif
%endif
        cmp ah, 0x52            ; Ins released (keypad 0 or gray): the next make toggles again
        jne .done
        and byte [0x18], 0x7F
        jmp .done
.mod:   test al, al
        js .clr
        or [0x17], bl
        jmp .done
.clr:   not bl
        and [0x17], bl
        jmp .done
.lr:    call mod_lr
%ifndef NO_F1_ALTNUM
        cmp ah, 0x38            ; Alt released with a number typed on the keypad: the character
        jne .done
        test al, al
        jns .done
        test byte [0x17], 0x08
        jnz .done
        mov al, [0x19]
        test al, al
        jz .done
        mov byte [0x19], 0
        xor ah, ah
        jmp .push
%else
        jmp .done
%endif

.brk:                           ; Ctrl-Break: flush the buffer, 40:71 bit 7, end the interrupt, INT 1Bh, then the word 0000h
%ifndef NO_F1_BREAK
        mov ax, [0x80]
        mov [0x1A], ax
        mov [0x1C], ax
        or byte [0x71], 0x80
        and byte [0x96], 0xFC
        mov al, 0x20
        out 0x20, al
        int 0x1B
        mov ax, 0x40
        mov ds, ax
        xor ax, ax
        call kb_put
%ifdef BUG_F1_EOI2
        jmp .eoi                ; RED fixture (F1 B2): a second EOI for the same key
%endif
%ifndef M15_NO_OSH
        jc .bfull
        mov al, OSH_KB          ; M15 OSH: the 0000h word is a key the reader gets: close an open keyboard wait (the EOI is already given)
        call osh_end
        jmp .out
.bfull:
%else
        jnc .out
%endif
        call kb_beep
        jmp .out
%else
        jmp .done
%endif

.pause:                         ; Pause: hold state in 40:18 bit 3; the interrupt is ended, then waits with interrupts on until another key (the nested INT 09h) clears it. A second Pause also clears it.
        test byte [0x18], 0x08
        jz .p1
        and byte [0x18], 0xF7
        jmp .done
.p1:    or byte [0x18], 0x08
        and byte [0x96], 0xFC
        mov al, 0x20
        out 0x20, al
        sti
.pw:    test byte [0x18], 0x08
        jnz .pw
        jmp .out

.key:
%ifndef BUG_NOCHORD
        cmp ah, 0x53            ; M6: Ctrl-Alt-Del (also E0 53): warm reset, no 8042 pulse
        jne .nochord
        mov bl, [0x17]
        and bl, 0x0C
        cmp bl, 0x0C
        jne .nochord
        mov word [0x72], 0x1234
        mov al, 0x20
        out 0x20, al
        xor al, al              ; A20 off, as the 8042 reset would leave it (gate command only, not a pulse)
        call kbc_a20
        jmp 0xF000:entry        ; POST sees 40:72 = 1234h plus the 8042 system flag: warm path, CMOS kept
.nochord:
%endif
%ifdef M15_A1
        cmp ah, 0x4A            ; M15 A1 (D77 ruling 3): Ctrl+Alt+keypad minus (a make code; 4Ah with E0 pending is not the keypad key) toggles the CPU speed once and is consumed:
        jne .nospk              ; nothing reaches the key buffer. Keypad plus (4Eh) with Ctrl+Alt is not a speed key and takes its old path.
%ifndef BUG_M15_C_NOE0
        test byte [0x96], 0x02
        jnz .nospd
%endif
%ifndef BUG_M15_C_NOMOD
        mov bl, [0x17]
        and bl, 0x0C
        cmp bl, 0x0C
        jne .nospd
%endif
        call spd_chord
%ifdef BUG_M15_C_BUFFER
        jmp short .nospd        ; RED fixture: the key is also stored (4A00)
%else
        jmp .done
%endif
.nospk:                         ; any other make code: only the last key pressed repeats, so 4Ah is not repeating any more (review A-S2: a lost break, or one swallowed by an INT 15h 4Fh hook,
%ifndef BUG_M15_C_NOKEYCLR      ; must not leave the chord dead)
        PV and byte [SPD_ST], 0xFE
%endif
.nospd:
%endif
        test byte [0x96], 0x02
        jz .plain
%ifndef NO_F1_GRAY
        cmp ah, 0x1C            ; gray Enter: E00Dh, Ctrl E00Ah, Alt A600h
        jne .g1
        mov ax, 0xE00D
        mov bx, 0xE00A
        mov dx, 0xA600
        jmp short .ggs
.g1:    cmp ah, 0x35            ; gray /: E02Fh, Ctrl 9500h, Alt A400h
        jne .g2
        mov ax, 0xE02F
        mov bx, 0x9500
        mov dx, 0xA400
.ggs:   test byte [0x17], 0x08
        jz .g3
        mov ax, dx
        jmp .push
.g3:    test byte [0x17], 0x04
        jz .push
        mov ax, bx
        jmp .push
.g2:    cmp ah, 0x37            ; gray Print Screen (with Ctrl: 7200h)
        jne .g4
        test byte [0x17], 0x04
        jz .print
        mov ax, 0x7200
        jmp .push
.g4:    cmp ah, 0x47            ; gray cursor block: the keypad codes with E0h, Ctrl / Alt words
        jb .done
        cmp ah, 0x53
        ja .done
        cmp ah, 0x4A
        je .done
        cmp ah, 0x4E
        je .done
        INS_TOGGLE
        mov bl, ah
        xor bh, bh
        test byte [0x17], 0x08
        jz .g5
        add ah, 0x50            ; Alt: 97h-A3h, AL = 0
        xor al, al
        jmp .push
.g5:    mov al, 0xE0
        test byte [0x17], 0x04
        jz .push
        mov ah, [cs:kb_ctlkp + bx - 0x47]
        cmp ah, 0x85            ; the codes that existed before the 101-key keyboard keep E0h, the new ones (8Dh...) are plain 00h
        jb .push
        xor al, al
        jmp .push
%else
        jmp .done
%endif
.plain: cmp ah, 0x39
        ja .hi
        cmp ah, 0x37
        jne .tbl
        test byte [0x17], 0x04  ; keypad * or Print Screen: Ctrl = 7200h (9600h once an enhanced keyboard is heard), Shift = print on an 83/84-key keyboard
        jz .k37s
        mov ax, 0x7200
        test byte [0x96], 0x10
        jz .push
        mov ax, 0x9600
        jmp .push
.k37s:  test byte [0x17], 0x03
        jz .tbl
        test byte [0x96], 0x10
        jnz .tbl
        jmp short .print
.hi:    cmp ah, 0x44
        jbe .fk
        cmp ah, 0x47
        jb .chk
        cmp ah, 0x53
        jbe .kp
.chk:   cmp ah, 0x57            ; F11 / F12
        je .f12
        cmp ah, 0x58
        je .f12
        jmp .done
.print:                         ; Print Screen: end the interrupt, then INT 05h with interrupts on. M17: the handler owns 50:00; M16 (M17_NO_PRTSC): 50:00 = 1 while it runs, so a repeat meanwhile is ignored
%ifndef NO_F1_PRTSC
        and byte [0x96], 0xFC
        mov al, 0x20
        out 0x20, al
%ifndef M17_NO_PRTSC            ; B2-04 (D154-delegated 4b): the IBM key path is EOI, STI, INT 05h and nothing else; the handler owns 50:00 (00h idle, 01h printing, FFh error), so a chaining hook finds 00h and a repeat reaches the handler, which returns at once
        sti
        int 0x05
        cli
        jmp .out
%else
        mov ax, 0x50
        mov ds, ax
        cmp byte [0], 1
        je .out
        mov byte [0], 1
        sti
        int 0x05
        cli
        mov ax, 0x50
        mov ds, ax
        cmp byte [0], 1
        jne .out
        mov byte [0], 0
        jmp .out
%endif
%else
        jmp .done
%endif
.fk:                            ; F1-F10: plain scan, Shift +19h, Ctrl +23h, Alt +2Dh; AL = 0
        xor bx, bx
        jmp short .fkm
.f12:   mov bx, 4               ; F11 / F12: 85h/86h, Shift 87h/88h, Ctrl 89h/8Ah, Alt 8Bh/8Ch
%ifdef NO_F1_FKEYS
        jmp .done
%endif
.fkm:
%ifndef NO_F1_FKEYS
        test byte [0x17], 0x08
        jz .fa
        add bl, 3
        jmp short .fb
.fa:    test byte [0x17], 0x04
        jz .fc
        add bl, 2
        jmp short .fb
.fc:    test byte [0x17], 0x03
        jz .fb
        inc bx
.fb:    add ah, [cs:kb_fdelta + bx]
%endif
        xor al, al
        jmp .push
.kp:                            ; keypad 47h-53h (no E0): Alt = number entry, Ctrl = the Ctrl words, otherwise digits when Num Lock xor Shift, else cursor codes (scan, 00h); 4Ah / 4Eh are - and +
        test byte [0x17], 0x08
        jnz .kpa
        test byte [0x17], 0x04
        jnz .kpc
        cmp ah, 0x4A
        je .kd
        cmp ah, 0x4E
        je .kd
%ifndef NO_F1_KEYPAD
        test byte [0x17], 0x03
        jz .k1
        test byte [0x17], 0x20
        jz .kd
        jmp short .kn
.k1:    test byte [0x17], 0x20
        jnz .kd
%endif
.kn:    INS_TOGGLE
        xor al, al
        jmp .push
.kd:    mov bl, ah
        xor bh, bh
        mov al, [cs:kb_kp + bx - 0x47]
        jmp .push
.kpc:
%ifndef NO_F1_KEYPAD
        mov bl, ah
        xor bh, bh
        mov ah, [cs:kb_ctlkp + bx - 0x47]
%endif
        xor al, al
        jmp .push
.kpa:
%ifndef NO_F1_ALTNUM
        cmp ah, 0x4A
        je .kn
        cmp ah, 0x4E
        je .kn
        cmp ah, 0x53
        je .kn
        mov bl, ah
        xor bh, bh
        mov al, [cs:kb_kp + bx - 0x47]
        sub al, '0'
        mov bl, al
        mov al, [0x19]
        mov dl, 10
        mul dl
        add al, bl
        mov [0x19], al
        jmp .done
%else
        jmp .kn
%endif
.tbl:   xor bh, bh
        mov bl, ah              ; BX = scan
%ifndef NO_F1B_ALT
%ifndef NO_G_ALT
        test byte [0x17], 0x08  ; F1b: Alt with any other key of the main block is (scan, 00h) (Alt+Esc 0100h, Alt+Backspace 0E00h, Alt+Enter 1C00h, punctuation: 1A00h 1B00h 2700h 2800h 2900h 2B00h 3300h 3400h 3500h 3700h),
        jz .n1b                 ; the digit row 02h-0Dh is 7800h-8300h, Alt+Tab A500h (enhanced-only word); Alt+Space stays 3920h (falls through to the table)
        cmp ah, 0x39
        je .n1b
        cmp ah, 0x0F
        jne .a1
        mov ah, 0xA5
        jmp short .a2
.a1:    cmp ah, 0x02
        jb .a2
        cmp ah, 0x0D
        ja .a2
%ifndef NO_F1B_ALTDIG
        add ah, 0x76
%endif
.a2:    xor al, al
        jmp .push
%endif
%endif
.n1b:
%ifndef NO_F1B_CTRL
        test byte [0x17], 0x04  ; F1b: Ctrl words that are not "ASCII & 1Fh" (Ctrl wins over Shift): Ctrl+2 0300h, Ctrl+6 071Eh, Ctrl+- 0C1Fh, Ctrl+Backspace 0E7Fh, Ctrl+Tab 9400h, Ctrl+[ 1A1Bh, Ctrl+] 1B1Dh, Ctrl+Enter 1C0Ah, Ctrl+\ 2B1Ch
        jz .nc1
        mov si, kb_cw
        mov cx, 9
.c1:    cmp ah, [cs:si]
        je .c2
        add si, 3
        loop .c1
        jmp short .nc1
.c2:    mov ax, [cs:si + 1]
        jmp .push
.nc1:
%endif
%ifndef NO_F1B_SHTAB
        cmp ah, 0x0F            ; F1b: Shift+Tab (back tab) is 0F00h
        jne .nt1
        test byte [0x17], 0x03
        jz .nt1
        xor al, al
        jmp .push
.nt1:
%endif
%ifndef NO_G_ALT
        test byte [0x17], 0x08  ; M9g (F10): with Alt held a letter or a digit-row key (02h-0Dh) is (scan, 00h), the IBM Alt-table miss; the ASCII only without Alt
        jz .na
        cmp ah, 0x02
        jb .na
        cmp ah, 0x0D
        jbe .alt
        mov al, [cs:kb_lo + bx]
        cmp al, 'a'
        jb .na
        cmp al, 'z'
        ja .na
.alt:   xor al, al
        jmp .push
.na:
%endif
        mov al, [0x17]
        test al, 0x03
        jnz .sh
        mov al, [cs:kb_lo + bx]
        jmp .got
.sh:    mov al, [cs:kb_hi + bx]
.got:   test al, al
        jz .done
        cmp al, 'a'
        jb .nl
        cmp al, 'z'
        ja .nl
        test byte [0x17], 0x04  ; ctrl
        jz .cap
        and al, 0x1F
        jmp .push
.cap:   test byte [0x17], 0x40
        jz .nl
        xor al, 0x20            ; caps flips letter case
.nl:
%ifndef M19_NO_KBD4
        test byte [0x17], 0x04  ; KBD-4 (issue 11): Ctrl with a digit or punctuation key outside kb_cw has no key word: nothing is stored. Space (3920h) and
        jz .push                ; Esc (011Bh) keep theirs
        cmp ah, 0x39
        je .push
        cmp ah, 0x01
        je .push
        cmp al, 'A'             ; Ctrl+Shift+letter: the control code, as Ctrl+letter
        jb .done
        cmp al, 'Z'
        ja .done
        and al, 0x1F
%else
        nop
%endif
.push:  call kb_put
%ifndef M15_NO_OSH
        jnc .pst
%else
        jnc .done
%endif
        call kb_beep            ; F1: buffer full
.done:
%ifdef BUG_M15_OSH_DONE
        jmp .pst                ; RED fixture (OSH R6): a consumed key (Shift, the A1 speed chord) also closes an open wait
%endif
        and byte [0x96], 0xFC
.eoi:   mov al, 0x20
        out 0x20, al
.out:   popa
        pop ds
        iret
%ifndef M15_NO_OSH
.pst:   and byte [0x96], 0xFC   ; M15 OSH: a key word was stored. End the interrupt first, then close an open keyboard wait (INT 15h 9102h, interrupts on):
        mov al, 0x20            ; a key consumed here (modifiers, the A1 chord, Pause, SysRq, Print Screen) never comes this way, so it owes no 91h, and a key
        out 0x20, al            ; stored with no wait open owes none either (contract (d); ibm85, pb686 and award303b post one per stored key, prior-art-osh.md 2.2: finding OSH-F1)
%ifdef BUG_M15_OSH_ALW
        mov ax, 0x9102          ; RED fixture (OSH R7): a 91h for every stored key (prior-art-osh.md 2.2)
        int 0x15
%else
        mov al, OSH_KB
        call osh_end
%endif
        jmp .out
%endif

; kb_put: AX -> the keyboard ring (DS = 40h). CF set = full (nothing stored). Clobbers BX, DX.
kb_put: mov bx, [0x1C]
        mov dx, bx
        add bx, 2
        cmp bx, [0x82]
        jb .nw
        mov bx, [0x80]
.nw:    cmp bx, [0x1A]
        je .full
        xchg bx, dx             ; BX = old tail, DX = new tail
        mov [bx], ax
        mov [0x1C], dx
        clc
        ret
.full:  stc
        ret

; kb_next: AX = the word at the head of the ring, head advanced (DS = 40h; the ring must not be empty). Clobbers BX.
kb_next:
        mov bx, [0x1A]
        mov ax, [bx]
        add bx, 2
        cmp bx, [0x82]
        jb .s
        mov bx, [0x80]
.s:     mov [0x1A], bx
        ret

; kb_std: AX = key word -> what INT 16h AH=00h/01h callers get: gray keys appear as the keypad keys (AL = E0h -> 00h; gray Enter / gray / -> 1Ch / 35h); CF set = an enhanced-only key (AH >= 85h: F11, F12 ...), to be skipped.
kb_std: cmp al, 0xE0
        jne .a
%ifndef M19_NO_KBD1
        test ah, ah             ; M19 F-KBD-1: AH = 0 with AL = E0h is Alt + keypad 224, a character (code page 437 alpha), not a gray key: it passes as
        jz .b                   ; 00E0h (as F0h does for SV-02). Turned into 00h it became 0000h, the Ctrl-Break word
%endif
        xor al, al
%ifdef BUG_F1_STDAH
        xor ah, ah              ; RED fixture (F1 U1): the gray keys reach old programs (Setup) without their scan code
%endif
        jmp short .b
.a:     cmp ah, 0xE0
        jne .b
        mov ah, 0x1C
        cmp al, 0x2F
        jne .b
        mov ah, 0x35
.b:
%ifndef M18_NO_SV02
        cmp al, 0xF0            ; M18 SV-02 (D176, tools/m18_changes.json): a packet KEYB tagged F0h (AH not 0) is a key an 83/84-key program does not know:
        jne .c                  ; CF set, skipped like F11/F12. AH = 0 with AL = F0h is Alt + keypad 240, a character, and passes
        test ah, ah
        jz .c
        stc
        ret
.c:
%endif
%ifndef NO_F1_STD16
        cmp ah, 0x85
        cmc
%else
        clc
%endif
        ret
%ifndef M18_NO_SV02
kb_f0:  cmp al, 0xF0            ; M18 SV-02: AH=10h/11h give an F0h packet (AH not 0) with AL = 00h, as the IBM enhanced BIOS does. Flags not kept
        jne .r
        test ah, ah
        jz .r
        xor al, al
.r:     ret
%endif

; mod_lr: Ctrl / Alt make or break with left/right tracking. AL = scan (bit 7 = break), BL = the 40:17 mask, DL = the left key's bit in 40:18 (the right key's is DL << 2 in 40:96, with E0 pending). AX preserved.
mod_lr: mov dh, dl
        shl dh, 2
        test byte [0x96], 0x02
        jnz .rt
        test al, al
        js .lrel
        or [0x18], dl
        or [0x17], bl
        ret
.lrel:  not dl
        and [0x18], dl
        test [0x96], dh
        jnz .keep
        not bl
        and [0x17], bl
.keep:  ret
.rt:    test al, al
        js .rrel
        or [0x96], dh
        or [0x17], bl
        ret
.rrel:  not dh
        and [0x96], dh
        test [0x18], dl
        jnz .keep
        not bl
        and [0x17], bl
        ret

; kb_beep: a short tone (about 890 Hz, 22 ms at 12 MHz: a counted loop, not a clock, so it is longer on a slower CPU) on the speaker: timer 2 mode 3, port 61h bits 0-1 on and back to what they were. Registers preserved.
kb_beep:
%ifndef NO_F1_BEEP
%ifdef M14_NO_G5
        push ax
        push cx
%else
        pushf                   ; M14 (A19): the caller's IF comes back on the way out; for the whole tone interrupts are ON (STI first), so IRQ0 keeps the BDA clock
        push ax                 ; running. The bound is a counted loop of 20,480 passes: 27 ms at 6 MHz, 14 ms at 12 MHz (30 ms or less down to about 5.5 MHz). The wait is not a clock
        push cx                 ; on purpose: port 61h bit 4 is NOT MEASURED on the PB686, and a clock that never moves would hang INT 09h.
%ifndef BUG_G5_BEEP_STI_LATE
        sti
%endif
%endif
        mov al, 0xB6
        out 0x43, al
        mov ax, 1340
        out 0x42, al
        mov al, ah
        out 0x42, al
        in al, 0x61
        mov ah, al
        or al, 0x03
        out 0x61, al
%ifdef M14_NO_G5
        mov cx, 0x8000
%else
        mov cx, 0x5000
%endif
.d:     loop .d
%ifdef BUG_G5_BEEP_STI_LATE     ; RED fixture (A19): the old wait with an STI only after it
        sti
%endif
        mov al, ah
        out 0x61, al
        pop cx
        pop ax
%ifndef M14_NO_G5
        POPF_I
%endif
%endif
        ret

kb_kp:    db '789-456+1230.'                  ; keypad 47h-53h as characters
kb_ctlkp: db 0x77, 0x8D, 0x84, 0x8E, 0x73, 0x8F, 0x74, 0x90, 0x75, 0x91, 0x76, 0x92, 0x93   ; keypad 47h-53h with Ctrl (IBM enhanced-keyboard codes)
kb_cw:    db 0x03, 0x00, 0x03, 0x07, 0x1E, 0x07, 0x0C, 0x1F, 0x0C, 0x0E, 0x7F, 0x0E, 0x0F, 0x00, 0x94, 0x1A, 0x1B, 0x1A, 0x1B, 0x1D, 0x1B, 0x1C, 0x0A, 0x1C, 0x2B, 0x1C, 0x2B   ; F1b: (scan, word low, word high) x 9 for Ctrl
kb_fdelta: db 0x00, 0x19, 0x23, 0x2D, 0x2E, 0x30, 0x32, 0x34   ; F1-F10 (none, Shift, Ctrl, Alt), then F11/F12 (same order), added to the scan code

; ---- M9e (F6): keyboard LEDs, the AT protocol (own code, from the public IBM AT convention). Command EDh, then the mask (bit0 Scroll, bit1 Num, bit2 Caps), each answered by FAh
; (FEh = resend). BDA 40:97: bits 0-2 = LED state last set, bit 3/4 unused here, bit 5 = the mask byte has been sent (waiting for its ACK), bit 6 = update in progress,
; bit 7 = error (no ACK in ~4 ticks, or three resend requests). A toggle in INT 09h only STARTS an update (led_kick); the ACKs arrive as INT 09h and are consumed by led_ack
; (never reach the key buffer); the mask is read from 40:17 when the second byte is sent, so a toggle during an update is picked up by one more update. A silent keyboard
; KBD-3 (issue 11): "the mask byte has been sent" is bit 3 (reserved); bit 4 = an acknowledge and bit 5 = a resend request that came with no update of ours in progress,
; for a program that sends the keyboard a command itself (IBM's meaning of the two bits). -DM19_NO_KBD3: bit 5 = the mask byte has been sent, bits 3 and 4 unused.
; costs at most 4 ticks of "in progress" and then the error bit: nothing waits. Private fields: LED_SNT, LED_TMO, LED_RTY (priv.inc). All routines: DS = 40h, registers preserved.
%ifndef M19_NO_KBD3
LED_PH  equ 0x08
%else
LED_PH  equ 0x20
%endif
led_calc:                       ; AL = LED mask from 40:17 (bits 4/5/6 are Scroll/Num/Caps = mask bits 0/1/2)
        mov al, [0x17]
        shr al, 4
        and al, 7
        ret

led_out:                        ; AL -> 8042 input buffer -> keyboard, after a bounded IBF wait. CF set = the 8042 never took it. AL preserved.
        push cx
        push ax
        xor cx, cx
.w:     in al, 0x64
        test al, 2
        loopnz .w
        pop ax
        pop cx
        jnz .to
        out 0x60, al
        clc
        ret
.to:    stc
        ret

led_kick:                       ; start an update unless one is in progress (the ACK handler re-checks the state when it ends)
        push ax
        test byte [0x97], 0x40
        jnz .done
        PV mov byte [KB_OP], 0
        mov al, 0xED
        call kb_go
.done:  pop ax
        ret

; F1: INT 16h AH=03h typematic. The data byte (bits 0-4 rate, 5-6 delay) is in KB_TM; the command F3h and the byte go through the same bounded, ACK-driven exchange as the LEDs (KB_OP = 1).
; If an LED update is running the request waits (KB_PEND) and starts when that update ends. A keyboard that never answers costs 4 ticks of "in progress" and then the error bit 40:97.7.
tm_kick:
        push ax
        test byte [0x97], 0x40
        jz .go
        PV mov byte [KB_PEND], 1
        jmp short .done
.go:    PV mov byte [KB_OP], 1
        mov al, 0xF3
        call kb_go
.done:  pop ax
        ret

kb_go:                          ; AL = command byte (EDh / F3h): mark the update in progress, arm the retry and timeout counters, send. AX preserved by the callers.
        mov ah, [0x97]
        and ah, 0x07
        or ah, 0x40
        mov [0x97], ah
        PV mov byte [LED_RTY], 3
        PV mov byte [LED_TMO], 4
        call led_out
        jnc .ok
        mov al, [0x97]
        and al, 0x07
        or al, 0x80
        mov [0x97], al
.ok:    ret

led_ack:                        ; INT 09h, AL = byte from port 60h. CF set = it was the ACK / resend request of an update in progress (consumed); AL preserved either way
        test byte [0x97], 0x40
        jz .no
        cmp al, 0xFA
        je .ack
        cmp al, 0xFE
        je .rsd
.no:
%ifndef M19_NO_KBD3
        cmp al, 0xFA            ; KBD-3 (issue 11): the answer to a program's own command: noted for it, and passed on as before
        jne .no1
        or byte [0x97], 0x10
.no1:   cmp al, 0xFE
        jne .no2
        or byte [0x97], 0x20
.no2:
%endif
        clc
        ret
.ack:   push ax
        test byte [0x97], LED_PH
        jnz .done
        PV cmp byte [KB_OP], 1
        je .tmd
        call led_calc           ; first ACK (EDh taken): send the mask as 40:17 says now
        jmp short .snd
.tmd:   PV mov al, [KB_TM]      ; F1: first ACK of F3h: send the rate / delay byte
.snd:   PV mov [LED_SNT], al
        call led_out
        jc .err
        or byte [0x97], LED_PH
        PV mov byte [LED_TMO], 4
        PV mov byte [LED_RTY], 3
        jmp short .eat
.done:  PV cmp byte [KB_OP], 1
        je .tmdn
        PV mov al, [LED_SNT]    ; second ACK: the LEDs now show the mask that was sent
        and al, 7
        mov ah, [0x97]
        and ah, 0x80
        or al, ah
        mov [0x97], al          ; bits 3-6 clear (update over), bit 7 as it was, bits 0-2 = the mask
        PV mov al, [LED_SNT]
        mov ah, al
        call led_calc
        cmp al, ah
        je .chk
        call led_kick           ; a lock key changed meanwhile
.chk:   PV cmp byte [KB_PEND], 0
        je .eat
        PV mov byte [KB_PEND], 0
        call tm_kick            ; F1: a typematic request that waited for this update
.eat:   pop ax
        stc
        ret
.tmdn:  mov al, [0x97]          ; F1: second ACK of the typematic exchange: bits 3-6 clear, the LED bits and the error bit as they were
        and al, 0x87
        mov [0x97], al
        call led_calc           ; a lock key changed while the typematic exchange ran
        mov ah, [0x97]
        and ah, 7
        cmp al, ah
        je .chk
        call led_kick
        jmp short .chk
.rsd:   push ax
        PV mov al, [LED_RTY]
        test al, al
        jz .err
        dec al
        PV mov [LED_RTY], al
        mov al, 0xED
        PV cmp byte [KB_OP], 1
        jne .rs0
        mov al, 0xF3
.rs0:   test byte [0x97], LED_PH
        jz .rs1
        PV mov al, [LED_SNT]
.rs1:   call led_out
        jc .err
        PV mov byte [LED_TMO], 4
        jmp short .eat
.err:   mov al, [0x97]
        and al, 0x07
        or al, 0x80
        mov [0x97], al
        jmp short .eat

led_tick:                       ; INT 08h: give up on an update that nobody answers
        test byte [0x97], 0x40
        jz .r
        PV dec byte [LED_TMO]
        jnz .r
        push ax
        mov al, [0x97]
        and al, 0x07
        or al, 0x80
        mov [0x97], al
        pop ax
.r:     ret

; POST: set the LEDs from 40:17 (NUM LOCK per Setup) with interrupts off: poll for the ACKs, discarding anything else the keyboard says (its BAT result AAh). Each byte
; is tried 3 times (silence or FEh), so no keyboard costs well under a second and POST goes on; the result is in 40:97 (bit 7 = failed).
led_post:
        push ax
        push bx
        call led_calc
        mov bl, al
        mov al, 0xED
        call led_poll
        jc .bad
        mov al, bl
        call led_poll
%ifndef M15_NO_KBR
%ifndef BUG_M15_KBR_NORESYNC
        jnc .dok                ; M15 KBR (contract 5, the LED resync): EDh was taken but its data byte was not, three times. The keyboard still waits for a data byte;
        mov al, 0xF4            ; one enable command (a command byte ends that wait), one send and one bounded wait for its answer. The error bit is set below as before.
        call kbr_cmd1
        jmp short .bad
.dok:
%endif
%endif
        jc .bad
        mov al, [0x97]
        and al, 0x80
        or al, bl
        mov [0x97], al
        jmp short .r
.bad:   mov al, [0x97]
        and al, 0x07
        or al, 0x80
        mov [0x97], al
.r:     pop bx
        pop ax
        ret

led_poll:                       ; AL = byte; send and wait for FAh (3 tries). CF set = failed. BX preserved
        push cx
        push dx
        mov dl, al
        mov dh, 3
.try:   mov al, dl
        call led_out
        jc .fail
        xor cx, cx
.w:     in al, 0x64
        test al, 1
        jz .nx
        in al, 0x60
        cmp al, 0xFA
        je .ok
        cmp al, 0xFE
        je .rs
.nx:    loop .w
.rs:    dec dh
        jnz .try
.fail:  stc
        jmp short .r
.ok:    clc
.r:     pop dx
        pop cx
        ret

int16:
        sti
        push ds
        push bx
        mov bx, 0x40
        mov ds, bx
%ifndef M19_NO_KBD2
        push ax                 ; KBD-2 (issue 11; Atlas's own code, from the public meaning of 40:17 and 40:97): a program may write the lock bits of 40:17 itself.
        cli                     ; INT 09h and INT 08h change both bytes. AL = the LEDs 40:17 asks for, AH = the LEDs last set (40:97 bits 0-2) with bits 6 and 7:
        call led_calc           ; equal = nothing to send; an update in progress (bit 6) reads 40:17 again when it ends; a keyboard in error (bit 7: no answer
        mov ah, [0x97]          ; in POST or later) is left alone. Only the EDh is sent here, the rest is led_ack's; nothing waits for the answer.
        and ah, 0xC7
        cmp ah, al
        je .lsm
        test ah, 0xC0
        jnz .lsm
        call led_kick
.lsm:   sti
        pop ax
%endif
%ifdef BUG_M15_OSH_EARLY
        push ax                 ; RED fixture (OSH R5): every call announces a keyboard wait before the buffer is looked at
        mov al, OSH_KB
        cli
        call osh_beg
        pop ax
%endif
        cmp ah, 0x10
        je .rdx
        or ah, ah
        jz .rds
        cmp ah, 0x11
        je .pkx
        cmp ah, 1
        je .pks
        cmp ah, 0x12
        je .fl2
        cmp ah, 2
        je .fl
        cmp ah, 3
        je .tm
        cmp ah, 5
        je .st
%ifndef M18_NO_SV01
        cmp ah, 0x92            ; M18 SV-01 (D176, tools/m18_changes.json): KEYB's probe "are 10h-12h there?" gets AH = 80h, so MS-DOS KEYB runs in extended
        jne .n92                ; mode on a 101-key keyboard (A2h, the 122-key functions Atlas lacks, still comes back unchanged)
        mov ah, 0x80
.n92:
%endif
        pop bx
        pop ds
        iret
.rdx:   ; 10h: every key, gray keys (AL = E0h) and F11/F12 included
%ifdef ATLAS_MONITOR
        call ser_pump
%endif
        cli
        mov bx, [0x1A]
        cmp bx, [0x1C]
        jne .gx
%ifndef M15_NO_OSH
        call osh_kbw            ; M15 OSH: announce the wait once (INT 15h 9002h) and look again, or sleep to the next interrupt
%else
        sti
        hlt
%endif
        jmp .rdx
.gx:
%ifndef M15_NO_OSH
        call osh_kbe            ; M15 OSH: a wait IRQ 1 did not close (the key came another way) is closed here; CF = 1: look again
        jc .rdx
%endif
        call kb_next
%ifndef M18_NO_SV02
        call kb_f0              ; M18 SV-02: an F0h packet comes back with AL = 00h
%endif
        pop bx
        pop ds
        iret
.rds:   ; 00h: the keys an 83/84-key program knows: gray keys as their keypad twins, enhanced-only keys skipped
%ifdef ATLAS_MONITOR
        call ser_pump
%endif
        cli
        mov bx, [0x1A]
        cmp bx, [0x1C]
        jne .gs
%ifndef M15_NO_OSH
        call osh_kbw
%else
        sti
        hlt
%endif
        jmp .rds
.gs:
%ifndef M15_NO_OSH
        call osh_kbe
        jc .rds
%endif
        call kb_next
        call kb_std
        jnc .gok
        sti
        jmp .rds
.gok:   pop bx
        pop ds
        iret
.pkx:
%ifdef ATLAS_MONITOR
        call ser_pump
%endif
        cli
        mov bx, [0x1A]
%ifndef M18_NO_SV02
        mov ax, [bx]
        call kb_f0              ; M18 SV-02: as 10h; before the compare, which sets ZF for the caller
        cmp bx, [0x1C]
%else
        cmp bx, [0x1C]
        mov ax, [bx]            ; MOV leaves ZF alone: ZF set = empty
%endif
        sti
        pop bx
        pop ds
        retf 2
.pks:
%ifdef ATLAS_MONITOR
        call ser_pump
%endif
        cli
        mov bx, [0x1A]
        cmp bx, [0x1C]
        je .pke
        mov ax, [bx]
        call kb_std
        jnc .pko
        call kb_next            ; an enhanced-only key at the head: drop it and look at the next
        sti
        jmp .pks
.pko:   test bx, bx             ; BX = head pointer, never 0: ZF clear = a key is there
        sti
        pop bx
        pop ds
        retf 2
.pke:   mov ax, [bx]            ; ZF still set from the compare
        sti
        pop bx
        pop ds
        retf 2
.fl2:   mov ah, [0x96]          ; 12h: AH = left Ctrl / Alt, Caps / Num / Scroll held (40:18), right Ctrl / Alt (40:96), SysRq (bit 7)
        and ah, 0x0C
        mov bl, [0x18]
        and bl, 0x73
        or ah, bl
        mov bl, [0x18]
        and bl, 0x04
        shl bl, 5
        or ah, bl
.fl:    mov al, [0x17]
        pop bx
        pop ds
        iret
.tm:                            ; 03h: AL = 05h set rate (BH delay 0-3, BL rate 0-1Fh), AL = 00h defaults (10.9 cps, 500 ms). Other AL: nothing. The keyboard command runs from INT 09h (bounded).
        cmp al, 5
        jne .tm0
        push bp                 ; BX was saved on entry and reused: the caller's BH / BL are on the stack
        mov bp, sp
        mov bx, [bp + 2]
        pop bp
        mov al, bh
        and al, 3
        shl al, 5
        mov ah, bl
        and ah, 0x1F
        or al, ah
        jmp short .tm1
.tm0:   test al, al
        jnz .tmx
        mov al, 0x2B
.tm1:   PV mov [KB_TM], al
        cli
        call tm_kick
.tmx:   pop bx
        pop ds
        iret
.st:                            ; 05h: store the key word in CX; AL = 0 stored, 1 buffer full (no beep: a program asked)
        push dx
        mov ax, cx
        cli
        call kb_put
        mov al, 0
        jnc .st1
        mov al, 1
.st1:   pop dx
        pop bx
        pop ds
        iret

; ---- M15 group OSH (docs/M15-GROUP-CONTRACTS-2026-10-13.md section 15). ON by default; -DM15_NO_OSH rebuilds the L0 behaviour (no 90h/91h call at all).
; Before a wait a person can notice Atlas calls INT 15h AH = 90h ("device busy", AL = device type) once, and at its completion AH = 91h ("interrupt complete"):
; the INT 16h AH = 00h/10h keyboard wait (02h) completed by IRQ 1 when it stores a key word, and the diskette IRQ 6 wait fd_wait (01h) completed by IRQ 6.
; Pairing (contract (a), (d)): OSH_OPEN holds one bit per device (bit = the type). It is set before the 90h call, so an interrupt that comes while the hook
; runs (a multitasker that waits inside 90h for the 91h) completes the wait; it is cleared before the 91h call, so no 91h is made without an open 90h. The
; waiter closes a wait the interrupt did not (a key that came another way; a diskette time-out). Both calls are made with interrupts on. Atlas does not act
; on what the hook returns (M15) and relies on nothing the hook may clobber (AX, flags). RED knobs: BUG_M15_OSH_* (tests/test_m15_osh.py).
%ifndef M15_NO_OSH
OSH_FD  equ 0x01
%ifdef BUG_M15_OSH_DEV
OSH_KB  equ 0x80                ; RED fixture (OSH R2): a wrong device type for the keyboard
%else
OSH_KB  equ 0x02
%endif
osh_beg:                        ; AL = device, IF = 0, its wait condition not met: if no wait of the device is open, mark it open and call INT 15h 90h.
        push ds                 ; CF = 1: announced (look again: the event may have come meanwhile), IF as the hook left it. CF = 0: already open, IF = 0 kept. Clobbers AX
        PDS
        test [OSH_OPEN], al     ; (CF = 0)
        jnz .x
        or [OSH_OPEN], al
        pop ds                  ; (the hook sees the caller's DS, never the private block)
        mov ah, 0x90
%ifndef BUG_M15_OSH_CLI
        sti                     ; (the INT is the one instruction after STI: nothing completes the wait before the 90h call is made)
%endif
        int 0x15
%ifndef BUG_M15_OSH_CFQ
        stc
%endif
        ret
.x:     pop ds
        ret
osh_end:                        ; AL = device: if its wait is open, close it and call INT 15h 91h (interrupts on). CF = 1 when it did. IF as on entry. Clobbers AX
        pushf
        push ds
        PDS
        cli
        test [OSH_OPEN], al
        jz .x
        xor [OSH_OPEN], al
        pop ds
        mov ah, 0x91
        sti
        int 0x15
        POPF_I                  ; (the hook may return any IF: the caller gets its own back)
        stc
        ret
.x:     pop ds
        POPF_I
        clc
        ret
osh_kbw:                        ; INT 16h, buffer empty, IF = 0: announce the keyboard wait once (then look again), else sleep to the next interrupt
%ifndef BUG_M15_OSH_NO90K
        mov al, OSH_KB
        call osh_beg
        jc .r
%endif
        sti
        hlt
.r:     ret
osh_kbe:                        ; INT 16h, a key is there, IF = 0: close a keyboard wait IRQ 1 did not close. CF = 1: it did (look again)
%ifdef BUG_M15_OSH_NOWC
        clc                     ; RED fixture (OSH R9): a wait IRQ 1 did not close stays open
        ret
%else
        mov al, OSH_KB
        jmp short osh_end
%endif
osh_fdw:                        ; fd_wait (DS = 40h): announce the diskette wait unless IRQ 6 already came. Returns with interrupts on. Clobbers AX
        cli
        test byte [0x3E], 0x80
        jnz .r
        mov al, OSH_FD
        call osh_beg
%ifdef BUG_M15_OSH_CFQ
        jnc .r                  ; RED fixture (OSH R10): CF = 1 back from the hook abandons the wait (ibm85, ami0605, award303b: prior-art-osh.md 2.4)
        sti
        add sp, 2
        jmp fd_wait.to
%endif
.r:     sti
        ret
%endif

int11:  push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x10]
        pop ds
        iret
int12:  push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x13]
        pop ds
        iret

int15:
        cmp ah, 0x4F            ; M9a: before STI (INT 09h calls this with the keyboard IRQ in service)
        je .k4f
        cmp ah, 0x24            ; M9b: A20 API
        je a20api
        cmp ah, 0x87
        je bm87
        cmp ah, 0x89
        je pm89
%ifndef M14_NO_G2
        cmp ah, 0x91            ; M14 A6 (dec 2): 91h (interrupt complete, called from interrupt handlers) before the STI: IRET gives the caller back its
%ifdef BUG_A6_90_TOO
        je .i91                 ; RED fixture (A6 guard): 90h moved above the STI as well (the over-correction dec 2 rejects)
        cmp ah, 0x90
%endif
        jne .n91                ; whole flags word, so IF and CF are exactly as they came; AH = 0, AL untouched. 90h below still enables interrupts.
.i91:   xor ah, ah
        iret
.n91:
%endif
        sti
        cmp ah, 0x83
        je ev83
        cmp ah, 0x86
        je wt86
        cmp ah, 0x85            ; SysReq: nothing to do by default, report success
        je .ok
        cmp ah, 0x88
        je .m88
        cmp ah, 0xC0
        je .c0
        cmp ah, 0x90
        je .ok
        cmp ah, 0x91
        je .ok
%ifndef M17_NO_INT15_8X
        cmp ah, 0x80            ; M17 B2-01 (T-08): 80h device open, 81h device close, 82h program termination: AH = 0, CF = 0, the rest as it came
        je .ok                  ; (the IBM AT's empty handler, kb/bios-anatomy/prior-art-m17-int15-80h-82h.md; 83h/86h are taken above)
        cmp ah, 0x81            ; three literal compares, not a range test: tools/matrix derives the dispatch from them
        je .ok
        cmp ah, 0x82
        je .ok
%endif
        mov ah, 0x86            ; unsupported
%ifndef M17_NO_INT15IF
        call int15_if           ; M17 B1-15 (D145 item 4, D154-1): every exit below hands back the caller's IF (the call comes first: it changes ZF/CF)
%endif
        stc
        retf 2
.ok:
%ifndef M17_NO_INT15IF
        call int15_if
%endif
        xor ah, ah
        clc
        retf 2
.k4f:
        stc                     ; default hook: scan code in AL unchanged, process it
        retf 2
.m88:
%ifndef M19_NO_CMOS88
        cli                     ; rc1 R-2: the dispatcher ran STI; an IRQ 8 between an index write and its read leaves index 0Dh (int70) and the read returns
%endif                          ; register D, so 88h answered 0 KB. INT 1Ah reads under CLI the same way. STI after nmi_rest (the dispatcher's own).
        mov al, 0xB1            ; CMOS 31h:30h = extended KB
        out 0x70, al
        in al, 0x71
        mov ah, al
        mov al, 0xB0
        out 0x70, al
        in al, 0x71
        call nmi_rest
%ifndef M19_NO_CMOS88
        sti
%endif
        cmp ax, 0x3C00          ; > 15 MB means unset NVR (reads FFh): report none
        jbe .m88ok
        xor ax, ax
.m88ok:
%ifndef M17_NO_INT15IF
        call int15_if
%endif
        clc
        retf 2
.c0:    push cs
        pop es
%ifdef BUG_L0_CFG_STALE
        mov bx, cfg_stale       ; RED fixture (L0-R5): the table moved but the service hands out a stale copy
%else
        mov bx, cfg_table       ; F000:E6F5 (M15 L0: the table is in src/core/entries.asm)
%endif
%ifndef M17_NO_INT15IF
        call int15_if
%endif
        xor ah, ah
        clc
        retf 2
%ifndef M17_NO_INT15IF
; M17 B1-15 (D145 item 4, D154-1): the INT 15h dispatcher runs STI before it looks at AH, and 85h, 88h, C0h, 90h and the unsupported exit leave by RETF 2 (which drops the
; saved FLAGS), so an IF = 0 caller came back with IF = 1. 4Fh leaves before the STI and is not routed here (D154-1). This sets IF as the caller's FLAGS word has it (the
; word at [sp+6] on entry to the call: BP, return, IP, CS, FLAGS). It touches no register but BP and returns with the flags it leaves, so callers set CF/ZF after it.
; M17_NO_INT15IF (tools/m17_changes.json): the M16 exits.  86h/83h keep their own B1-12 tail (at.asm .ret).
int15_if:
        push bp
        mov bp, sp
        test byte [bp + 9], 2   ; [bp] = BP, +2 return, +4 IP, +6 CS, +8 FLAGS: IF is bit 1 of the high byte
        pop bp
        jz .c
        sti
        ret
.c:     cli
        ret
%endif
%ifdef BUG_L0_CFG_STALE
cfg_stale: dw 8
        db 0xFC, 0x01, 0, 0x70, 0, 0, 0, 0
%endif

cmos_rd:                        ; AL = reg -> AL = value; CF = 0; IF and all else as the caller had them
        or al, 0x80
%ifndef M19_NO_CMOSIF
        pushf                   ; issue 12: with interrupts on (INT 19h, the memory test, the monitor) a handler that uses port 70h between the index write and the
        cli                     ; read left its own index there (Atlas's int70: 0Dh), and the caller got that register. tests/test_cmos_irq.py
%endif
        out 0x70, al
        jmp short $+2
        in al, 0x71
%ifndef M19_NO_CMOSIF
        call nmi_rest
        POPF_I
        ret
%else
        jmp nmi_rest
%endif
%ifndef M19_NO_POPF
popf_i: iret                    ; the end of POPF_I (priv.inc)
%endif
int1a:
%ifdef M14_NO_G5
        sti
%endif
        or ah, ah
        jz .tk
        cmp ah, 1
        je .st
%ifndef M14_NO_G5
        sti                     ; M14 (A20): AH=00h/01h run with interrupts OFF (the INT gate cleared IF; the IRET gives the caller's IF back, so a caller with IF=0 keeps it)
%endif
        cmp ah, 2
        je .tm
%ifndef BUG_NO_1A_SET
        cmp ah, 3
        je .st3
%endif
        cmp ah, 4
        je .dt
%ifndef BUG_NO_1A_SET
        cmp ah, 5
        je .st5
%endif
%ifndef M19_NO_ALARM
%ifndef BUG_NO_1A_SET
        cmp ah, 7               ; what is left below 8 is 06h (set the alarm: CH:CL:DH) and 07h (alarm off)
        ja .no
        jmp near alarm_1a       ; in the gap after FF57h (src/core/alarm.inc)
.no:
%endif
%endif
        stc                     ; 08h-0Fh: not supported, CF = 1 (documented in docs/M9d.md)
        retf 2
.st3:   call rtc_settime        ; M9d: set RTC time (CF = bad value)
        retf 2
.st5:   call rtc_setdate        ; M9d: set RTC date and the day of week
        retf 2
.tk:
%ifndef M14_NO_G5
        cli                     ; (a CALL FAR entry arrives with the caller's IF)
%endif
        push ds
        mov ax, 0x40
        mov ds, ax
        mov cx, [0x6E]
        mov dx, [0x6C]
        mov al, [0x70]
        mov byte [0x70], 0
        pop ds
        iret
.st:
%ifndef M14_NO_G5
        cli
%endif
        push ds
        mov ax, 0x40
        mov ds, ax
        mov [0x6E], cx
        mov [0x6C], dx
        mov byte [0x70], 0
        pop ds
        xor ah, ah
        iret

%ifdef M14_NO_G5
.tm:    call rtc_uip           ; M9d: not mid-update
        mov al, 4               ; M5: BCD, 24 h out, whatever mode the RTC is in (status B DM / 24h bits)
        call rtc_get
        mov ch, al
        mov al, 2
        call rtc_get
        mov cl, al
        xor al, al
        call rtc_get
        mov dh, al
        mov al, 0x0B
        call cmos_rd
        and al, 1
        mov dl, al              ; DL = daylight-saving enable
        clc
        retf 2
.dt:    call rtc_uip
        mov al, 0x32
        call cmos_rd
        mov ch, al
        test al, al
        jz .c20
        cmp al, 0xFF
        jne .cy
.c20:   mov ch, 0x20
.cy:    mov al, 9
        call rtc_get
        mov cl, al
        mov al, 8
        call rtc_get
        mov dh, al
        mov al, 7
        call rtc_get
        mov dl, al
        clc
        retf 2
%else
; M14 (A20): AH=02h / 04h. The RTC is polled for update-in-progress with the caller's IF restored between tries (at most 4,096 tries); interrupts go OFF at the
; moment UIP reads clear and stay off while the raw registers are captured twice back to back (new design: no image of the period reads twice; the UIP behaviour of
; the TACT82000 is NOT MEASURED, which is the reason for the second look). Two captures that differ mean an update slipped in: poll again, once. The captured bytes are
; converted after interrupts are back. A UIP that never clears gives CF = 1 (AX = CX = DX = 0). The caller's IF is what the call returns with (RETF 2 does not pop flags).
.tm:    mov al, 2
        jmp short .rd
.dt:    mov al, 4
.rd:    push bx
        push si
        push di
        push bp
        mov bp, sp              ; [bp+12] = the caller's flags
        sub sp, 12              ; two raw captures of 6 bytes: [bp-6] and [bp-12]
        mov bh, al              ; 2 = time, 4 = date
        mov bl, 2               ; capture rounds
        xor ax, ax              ; the unused tail bytes of a capture must compare equal
        mov [bp - 12], ax
        mov [bp - 10], ax
        mov [bp - 8], ax
        mov [bp - 6], ax
        mov [bp - 4], ax
        mov [bp - 2], ax
.again: call rtc_uip_cli        ; CF clear: IF = 0 from the sighting
        jc .rfail
        lea si, [bp - 6]
        call rtc_rawset
%ifdef BUG_G5_RTC_SINGLE        ; RED fixture (A20): one capture only, no second look
        call rtc_if_back
        lea si, [bp - 6]
        jmp short .conv
%else
        lea si, [bp - 12]
        call rtc_rawset
        call rtc_if_back
        mov ax, [bp - 6]
        cmp ax, [bp - 12]
        jne .diff
        mov ax, [bp - 4]
        cmp ax, [bp - 10]
        jne .diff
        mov ax, [bp - 2]
        cmp ax, [bp - 8]
        je .same
.diff:  dec bl
        jnz .again
.same:  lea si, [bp - 12]       ; (after a second disagreement the latest capture is used)
%endif
.conv:  mov dl, [ss:si]
        cmp bh, 2
        jne .cd
        mov al, [ss:si + 1]
        mov bl, 4
        call rtc_cv
        mov ch, al
        mov al, [ss:si + 2]
        mov bl, 2
        call rtc_cv
        mov cl, al
        mov al, [ss:si + 3]
        mov bl, 0
        call rtc_cv
        mov dh, al
        and dl, 1               ; DL = daylight-saving enable
        jmp short .rok
.cd:    mov al, [ss:si + 1]
        mov ch, al
        test al, al
        jz .c20
        cmp al, 0xFF
%ifdef M19_NO_CENTURY           ; M19 (AR-110 item 2, D301; AR-113 D306): the M18.1 code, only 00h and FFh become 20h
        jne .cy
%else                           ; M19: any century byte that is not packed BCD is handed back as 20h too (B-c9 iron 2026-11-03 saw 2Ah)
        je .c20
        call bcd_ok             ; CF set: a digit above 9 (src/core/cmos.asm); AL preserved
        jnc .cy
%endif
.c20:   mov ch, 0x20
.cy:    mov al, [ss:si + 2]
        mov bl, 9
        call rtc_cv
        mov cl, al
        mov al, [ss:si + 3]
        mov bl, 8
        call rtc_cv
        mov dh, al
        mov al, [ss:si + 4]
        mov bl, 7
        call rtc_cv
        mov dl, al
.rok:   mov sp, bp
        pop bp
        pop di
        pop si
        pop bx
        clc
        retf 2
.rfail: mov sp, bp
        pop bp
        pop di
        pop si
        pop bx
        xor ax, ax
        xor cx, cx
        xor dx, dx
        stc
        retf 2

rtc_if_back:                    ; [bp+12] = the caller's flags: sti only if the caller had IF = 1. Preserves everything but flags (CF is not meaningful here)
        test word [bp + 12], 0x200
        jz .x
        sti
.x:     ret
rtc_uip_cli:                    ; wait for the update-in-progress bit to read clear: CF clear with IF = 0 from that sighting, or CF set (4,096 tries) with IF as the caller's
        push ax
        push cx
        mov cx, 4096
.l:     cli
        mov al, 0x0A
        call cmos_rd
        test al, 0x80
        jz .ok
%ifndef BUG_G5_RTC_CLI_ENTRY   ; RED fixture (A20): interrupts stay off through the whole poll (CLI from entry)
        call rtc_if_back
%endif
        loop .l
        pop cx
        pop ax
        stc
        ret
.ok:    pop cx
        pop ax
        clc
        ret
rtc_rawset:                     ; BH = 2 time / 4 date: SS:SI <- six raw bytes: status B, then hour/minute/second or century/year/month/day (nothing else is touched)
        mov al, 0x0B
        call cmos_rd
        mov [ss:si], al
        cmp bh, 2
        jne .d
        mov al, 4
        call cmos_rd
        mov [ss:si + 1], al
        mov al, 2
        call cmos_rd
        mov [ss:si + 2], al
        xor al, al
        call cmos_rd
        mov [ss:si + 3], al
        ret
.d:     mov al, 0x32
        call cmos_rd
        mov [ss:si + 1], al
        mov al, 9
        call cmos_rd
        mov [ss:si + 2], al
        mov al, 8
        call cmos_rd
        mov [ss:si + 3], al
        mov al, 7
        call cmos_rd
        mov [ss:si + 4], al
        ret
rtc_cv:                         ; AL = a raw RTC value, BL = its register, SS:SI -> its capture (status B first) -> AL packed BCD, 24 h for the hour: what rtc_get gives
        push bx
        push cx
        push dx
        mov dl, [ss:si]
%ifdef BUG_IGNORE_DM            ; the RED-case switch of cmos.asm's DMOFF (that macro is defined after this file is assembled)
        and dl, 0xFB
%endif
        cmp bl, 4
        jne .nh
        call hour_in
        jmp short .x
.nh:    test dl, 4
        jz .x
        call bin2bcd
.x:     pop dx
        pop cx
        pop bx
        ret
%endif

int18:  mov ax, cs
        mov ds, ax
        mov si, s_nobootdev
        call post_say           ; B3: NOBOOT (class N: interrupts stay on so Ctrl-Alt-Del works)
%ifdef M18_NO_IS01
.h:     sti
        hlt
        jmp .h
%else
        sti                     ; M18 IS-01 (D176, tools/m18_changes.json): wait for a key, then run the boot list again through the INT 19h VECTOR, so a disk put in
        xor ah, ah              ; meanwhile, or a boot ROM that hooked INT 19h, gets its turn (BBS 6.7: INT 18h is the recovery vector). Ctrl-Alt-Del still works
        int 0x16
        int 0x19
%endif

int19:
%ifdef BUG_SMOKE_NOBOOT         ; RED fixture for tools/smoke.py (never a candidate): INT 19h boots nothing, the machine idles on the POST screen
        sti
        jmp $
%endif
        cli
        xor ax, ax
        mov ds, ax
        mov es, ax
        mov ss, ax
        mov sp, 0x7C00
        sti
        mov al, 0x39            ; Atlas boot order: 0 C: then A:, 1 A: then C:, 2 C: only
        call cmos_rd
%ifdef BBOOT_ON
        and al, 3               ; v0.95: 3 = B: then C:. The other bits of 39h are not the boot order's (cmos.asm, the map)
%endif
        PV mov [BOOT_ORD], al      ; (BX is clobbered by every INT 13h read below, so the order lives in the BDA)
%ifndef M18_NO_FD11
        xor ax, ax              ; M18 FD-11 (D176, D223; tools/m18_changes.json): the boot menu's choice (BOOT_SEL), taken once; CMOS is not touched.
%ifdef BUG_M18_FD11_STICKY      ; If it does not boot, the normal order follows
        PV mov al, [BOOT_SEL]   ; RED fixture: the choice is kept for the next INT 19h
%else
        PV xchg al, [BOOT_SEL]
%endif
%ifdef BBOOT_ON
%ifndef BUG_BBOOT_STAY          ; RED fixture: the drives stay exchanged for a later INT 19h
        test al, al             ; 80h: the last INT 19h started B: as A: (bboot). The drives as Setup has them again, first of all
        jns .bs1
        call fd_straight
        xor ax, ax
.bs1:
%endif
%endif
%ifdef ATLAS_ATAPI
        cmp al, 4
        jb .bsd
        jne .bsz
        call cd_boot
        jmp short .bsx
.bsz:   call zip_boot
        jmp short .bsx
.bsd:
%endif
        dec ax                  ; 0 A:, 1 B:, 2 C:; FFFFh = no choice
        js .bsx
%ifdef BBOOT_ON
        jz .bsf
        cmp al, 1
        mov al, 0x80
        jne .bsf
        call bboot
        jmp short .bsx
.bsf:   xchg ax, dx             ; DX = the drive
        call .try
%else
        cmp al, 2
        jb .bsf
        mov al, 0x80
.bsf:   xchg ax, dx             ; DX = the drive
        push dx
        call .rd
        pop dx
        jc .bsx
        cmp word [0x7DFE], 0xAA55
        jne .bsx
        jmp 0x0000:0x7C00
%endif
.bsx:
%endif
%ifdef ATLAS_ATAPI
        mov al, 0x3D            ; M8: bits 3-2 CD-ROM, 5-4 Zip: 0 off, 1 before A:/C:, 2 after
        call cmos_rd
        PV mov [BOOT_EXT], al
        mov cl, 1
        call boot_extra
%endif
%ifdef BBOOT_ON
; v0.95: the boot order, a list of ATTEMPTS (M11b, D36): what can't be read or has no 55AAh passes on to the next. 0 C: A:, 1 A: C:, 2 C:, 3 B: C:. C: gets three
; reads. The same order of reads as the code below (M19_NO_BBOOT), written once per drive instead of once per case
        PV mov al, [BOOT_ORD]
        cmp al, 3
        jne .o1
        call bboot
        jmp short .hd
.o1:    cmp al, 1
        jne .hd
        call .ta
.hd:    mov si, 3
.c1:    mov dx, 0x0080
        call .try
%ifdef BUG_NOBOOT_NEXT
        jnc .nb
%else
        jnc .c2
%endif
        dec si
        jnz .c1
.c2:    PV cmp byte [BOOT_ORD], 0
        jne .nb
        call .ta
%else
        PV cmp byte [BOOT_ORD], 1
        jne .hd
        xor dx, dx
        call .rd
        jnc .gotA
.hd:    mov si, 3
.try:   mov dx, 0x0080
        call .rd
        jnc .gotC
        dec si
        jnz .try
        PV cmp byte [BOOT_ORD], 0
        jnz .nb
.ta:    xor dx, dx              ; M11b (D36): C: first and C: would not boot (unreadable, or readable with no 55AAh): A: is the next attempt
        call .rd
        jnc .gotA
%endif
.nb:
%ifdef ATLAS_ATAPI
        mov cl, 2
        call boot_extra
%endif
        int 0x18
%ifdef BBOOT_ON
.ta:    xor dx, dx              ; A:
.try:   push dx                 ; start drive DL. Comes back only when it did not: CF set = not read, CF clear = read, but no 55AAh
        call .rd
        pop dx
        jc .tr
        cmp word [0x7DFE], 0xAA55
        jne .tn
        mov sp, 0x7C00
        jmp 0x0000:0x7C00
.tn:    clc
.tr:    ret

%endif
.rd:
%ifndef M14_NO_G3
        test dl, dl             ; M14 (A9): a floppy read is tried up to 4 times with a reset between (stopping at once on 80h, no disk or a dead drive). The first read after power-on may
        js .rd1                 ; answer 06h once (the change line was latched), and without the driver's own retries (A7) a marginal boot sector would otherwise fail on its first error.
        push bp
        mov bp, 4
.rdf:   call .rd1
        jnc .rdx
        cmp ah, 0x80
        je .rde
        dec bp
        jz .rde
        xor ax, ax
        int 0x13
        jmp .rdf
.rde:   stc                     ; CMP may have cleared CF: the last read failed
.rdx:   pop bp
        ret
%endif
.rd1:   mov ax, 0x0201
        mov bx, 0x7C00
        mov cx, 1
        int 0x13
        ret
%ifndef BBOOT_ON
.gotA:  cmp word [0x7DFE], 0xAA55
        jne .abad
        xor dl, dl
        jmp 0x0000:0x7C00
.abad:  PV cmp byte [BOOT_ORD], 1      ; M6: A: first and not bootable: still try C:
        je .hd
        jmp .nb
.gotC:  cmp word [0x7DFE], 0xAA55
        je .bootc
%ifndef BUG_NOBOOT_NEXT
        PV cmp byte [BOOT_ORD], 0      ; M11b (D36): a boot order is a list of ATTEMPTS: C: reads but is not bootable, so the next entry (A: after C:) is tried, as for an unreadable C:
        je .ta
%endif
        jmp .nb
.bootc: mov dl, 0x80
        jmp 0x0000:0x7C00
%else

; bboot: start the disk in drive B:, as drive A: with DL = 0. A DOS boot sector reads drive 0 whatever DL says, and DOS takes drive 0 for its A:, so the two drives
; change places for this start (as Setup's "Swap floppy drives" does for good; on top of it when that is on). CMOS is not written. BOOT_SEL = 80h while it lasts:
; the next INT 19h puts them back, and so does every POST. Comes back when B: did not start, the drives as they were. DS = ES = 0, in and out.
%macro BBOOT_CODE 0             ; in the gap at F000:EFD5 (src/core/entries.asm, which has the label bboot)
        mov cl, 1
        call fd_once
        PV mov byte [BOOT_SEL], 0x80
        call int19.ta
fd_straight:                    ; the drives as Setup has them
        PV mov byte [BOOT_SEL], 0
        xor cx, cx
fd_once:                        ; CL = 1: exchanged against Setup's order; 0: Setup's order
        cmp word [0x1E * 4 + 2], 0xF000 ; INT 1Eh still ours: fd_init picks the table of the new A:
        jne .f
        mov word [0x1E * 4], fd_dpt_def
.f:     call fd_init.o
        xor ax, ax
        mov ds, ax
        mov byte [0x440], 1     ; fd_init forgets a running motor (40:3F, 40:40): the next tick switches it off
        ret
%endmacro
%endif

%ifndef M17_NO_PRTSC
; M17 B2-04 (D143 T-08): INT 05h Print Screen (kb/bios-anatomy/prior-art-m17-print-screen.md). 50:00 = 00h idle / last print ok, 01h printing, FFh last print failed.
; 01h on entry: return at once. Otherwise set 01h, check printer 0 (INT 17h AH=02h: busy or out of paper is an error), then CR LF and every cell of the current page
; (INT 10h AH=0Fh columns and page, 40:84 + 1 rows, AH=08h reads each cell; a 00h cell prints as a space; graphics modes take the same path) with CR LF after each row.
; An INT 17h status with time-out, I/O error or out of paper (29h) ends the print. The cursor is restored; 50:00 = 00h or FFh. All registers kept.
int05:  push ds
        push ax
        push bx
        push cx
        push dx
        mov ax, 0x50
        mov ds, ax
        cli
        cmp byte [0], 1
        je .out
        mov byte [0], 1
        sti
        mov ah, 0x0F
        int 0x10                ; AH = columns, BH = page
        mov bl, ah
        mov ah, 0x03
        int 0x10                ; DX = cursor
        push dx
        push es
        mov ax, 0x40
        mov es, ax
        mov ch, [es:0x84]
        pop es
        inc ch                  ; CH = rows
        mov cl, bl              ; CL = columns
        xor dx, dx
        mov ah, 0x02
        int 0x17
        test ah, 0x20
        jnz .err
        test ah, 0x80
        jz .err
        mov dh, 0xFF            ; enter at the CR LF tail: the AT sends CR LF before the first row too (D154-delegated 4c); DH wraps to row 0
        jmp short .crlf
.row:   xor dl, dl
.col:   mov ah, 0x02
        int 0x10
        mov ah, 0x08
        int 0x10
        test al, al
        jnz .ch
        mov al, ' '
.ch:    call .pc
        jnz .err
        inc dl
        cmp dl, cl
        jb .col
.crlf:  mov al, 13
        call .pc
        jnz .err
        mov al, 10
        call .pc
        jnz .err
        inc dh
        cmp dh, ch
        jb .row
        xor bl, bl
        jmp short .fin
.err:   mov bl, 0xFF
.fin:   pop dx
        mov ah, 0x02
        int 0x10
        cli
        mov [0], bl
.out:   pop dx
        pop cx
        pop bx
        pop ax
        pop ds
        iret
.pc:    push dx                 ; print AL on printer 0; ZF clear = error status
        xor dx, dx
        xor ah, ah
        int 0x17
        pop dx
        test ah, 0x29
        ret
%endif

; Scancode tables (set 1, 0 = no character), index = scancode 00h..39h.
kb_lo:  db 0, 27, "1234567890-=", 8, 9, "qwertyuiop[]", 13, 0, "asdfghjkl;'", "`", 0, "\", "zxcvbnm,./", 0, "*", 0, " "
kb_hi:  db 0, 27, "!@#$%^&*()_+", 8, 9, "QWERTYUIOP{}", 13, 0, 'ASDFGHJKL:"', "~", 0, "|", "ZXCVBNM<>?", 0, "*", 0, " "
%ifdef M15_NO_UXP
s_nobootdev: db 13, 10, 'No bootable disk. Insert a boot disk and reset.', 13, 10, 0
%elifdef M18_NO_IS01
s_nobootdev: db 13, 10, 'No bootable disk. Insert a boot disk and press Ctrl-Alt-Del.', 13, 10, 0
%else
; M18 IS-01: a key retries the boot (int18 above)
s_nobootdev: db 13, 10, 'No bootable disk. Insert a boot disk and press a key.', 13, 10, 0
%endif
