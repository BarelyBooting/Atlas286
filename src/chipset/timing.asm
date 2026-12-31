; SPDX-License-Identifier: MIT
; 0.95: chipset settings in force from the start on, and the key that leaves them all out. Included by src/core/entries.asm once per part (CHIP_PART), each part in a gap
; between the fixed entry points. SHADOW_ON boards have chip_pre and the key; TIMING_ON boards (their ops.inc defines TM_REGS) also wait states and the bus clock.
;
; CMOS 36h and 37h hold, bit for bit, the DIFFERENCE between the wanted field of a register and the chip's own (power-on) value, so 0 = Auto everywhere.
; CMOS 34h says how far they are, with s = 36h + 37h:   s ^ TM_NEW saved in Setup, never tried;   s ^ TM_TRY in force, the start has not got through POST yet;
; s ^ TM_GOOD a start got through POST with them.   0 = Auto all along: such a board never sees a write here.   Anything else counts as Auto.
;
; One start: CS_QUIET puts the chip's own values back (tm_quiet; a CPU reset leaves the registers as they were), chip_pre puts the settings in force just before the
; memory test, and that test, the usual one, runs under them before any disk is touched. The first start with a new value tests every cell, holds a pattern in each 64 KB
; for about 0.1 s and cannot be cut short with Esc.
;   the test finds an error, or the ROM no longer reads the same   the chip's own values, the settings cleared, a line, and the test again (tm_fail)
;   the start stops anywhere before the Setup window               the next one finds TM_TRY: Auto, the settings cleared, a line
;   INS held at power-on                                           nothing is used in this start, shadow RAM included; nothing is cleared
TM_LOW  equ 0xA00               ; low RAM for tm_ram and its values: above Setup's bytes (900h on), far below POST's stack

%ifdef CHIP_PART_1
; chip_pre: just before the RAM test. Keeps every register.
chip_pre:
        pusha
        push ds
        push es
        cld
        SH_ID
        jc .out
        xor dx, dx              ; the Atlas range of the CMOS must be sound (38h-3Dh against 3Eh/3Fh); if not, POST loads the defaults later
        mov bl, 0x38
.c:     mov al, bl
        call cmos_rd
        xor ah, ah
        add dx, ax
        inc bx
        cmp bl, 0x3E
        jne .c
        mov al, bl
        call cmos_rd
        xor dh, al
        mov al, 0x3F
        call cmos_rd
        xor dl, al
        mov al, 0x3A
        call cmos_rd
        and al, 0xC0
        mov cl, al              ; CL = anything wanted
%ifdef TIMING_ON
        call tm_get             ; BX = the settings, AL = the state, CH = s
        or cl, ch
%endif
        test dx, dx
        jnz .out
        test cl, cl
        jz .none
        call chip_key
        jnc .nk
        mov si, s_chkey
        call puts
        mov ah, 0x80
.set:   PV mov [CHIP_F], ah
        jmp short .out
.nk:
%ifdef TIMING_ON
        test bx, bx
        jz .none
        call tm_get
        xor al, ch
        mov ah, 7               ; every cell, with the hold; in force
        cmp al, TM_NEW
        je .try
        mov ah, 4
        cmp al, TM_GOOD
        je .try
        cmp al, TM_TRY
        jne .auto               ; no state of ours: Auto
%ifdef BUG_TM_NOMARK            ; RED fixture: the mark of a start that stopped is not looked at
        je .try
%endif
        mov si, s_tmst
.clr:   call tm_say
        jmp short .auto
.try:   push ax
        push bx                 ; tm_mark uses it: the settings
        mov al, TM_TRY
        call tm_mark
        pop bx
        pop ax
        jne .out                ; the CMOS does not hold it: nothing would catch a stop
        call tm_apply
        mov si, s_tmbad
        jc .clr
        mov si, s_tmon
        call tm_say
        jmp short .set
.none:  call tm_get
        test al, al
        jz .out
.auto:  call tm_clear           ; (after Auto was saved: the registers have had their own values since CS_QUIET)
%else
.none:
%endif
.out:   pop es
        pop ds
        popa
        ret

%endif

%ifdef CHIP_PART_7
; chip_key: CF = 1 when INS is held (or pressed within about half a second). The keyboard is on for that time only, as in the RAM test. Keeps BX, CX, DX.
chip_key:
        push cx
        call kb_on45
        mov al, 0xFD
        out 0x21, al
        sti
        push 0x40
        pop ds
        mov cx, 0x50            ; 80 turns of about 6 ms at 12 MHz
.l:     push cx
        mov cx, 0x2000
        loop $
        pop cx
        test byte [0x18], 0x80  ; INT 09h: INS is down
        loopz .l
        pushf
        cli
        mov al, 0xFF
        out 0x21, al
        call kb_off5d
        POPF_I
        cli
        pop cx
        jz .no
%ifndef BUG_TM_NOKEY            ; RED fixture: the key is looked at and changes nothing
        stc
        ret
%endif
.no:    clc
        ret
%endif

%ifdef CHIP_PART_2
; tm_get: BL = CMOS 36h, BH = 37h, AL = 34h, CH = BL + BH. A bit that no setting has, or the bus clock code the book calls reserved: BX and CH = 0. Uses AX.
tm_get: mov al, 0x36
        call cmos_rd
        mov bl, al
        mov al, 0x37
        call cmos_rd
        mov bh, al
        test bx, ~TM_BITS & 0xFFFF
        jnz .bad
        TM_LEGAL
        jnc .ok
.bad:   xor bx, bx
.ok:    mov ch, bl
        add ch, bh
        mov al, 0x34
        jmp cmos_rd

; tm_mark: state AL ^ s into 34h. ZF = 1 when it reads back. Uses AX, BX, CH.
tm_mark:
        push ax
        call tm_get
        pop ax
        xor al, ch
        mov ah, al
        push ax
        mov al, 0x34
        call cmos_wr
        mov al, 0x34
        call cmos_rd
        pop bx
        cmp al, bl
        ret

; tm_clear: Auto from now on. Uses AX.
tm_clear:
        mov ax, 0x0034
        call cmos_wr
        mov al, 0x36
        call cmos_wr
        mov al, 0x37
        jmp cmos_wr

; tm_good: just before the Setup window, the disks are up. This start got through POST: the settings are good for the next one. Keeps every register.
tm_good:
        pusha
        PV test byte [CHIP_F], 4
        jz .x
        call tm_disk
        mov al, TM_GOOD
        call tm_mark
.x:     popa
        ret

%endif

%ifdef CHIP_PART_5
; tm_quiet: the chip's own values back, at the start of POST. Nothing is written on a board that never had a setting. Keeps every register.
tm_quiet:
        pusha
        mov al, 0x34
        call cmos_rd
        test al, al
%ifndef BUG_TM_NOQUIET          ; RED fixture: a warm start keeps the settings of the last one
        jz .x
        SH_ID
        jc .x
        call tm_auto
%endif
.x:     popa
        ret

; tm_regs: BX = the settings -> AX = the two register values, everything else in them as it is now. Uses CX.
tm_regs:
        TM_REGS
        ret
%endif

%ifdef CHIP_PART_8
; tm_fail: from the RAM test: it found an error under the settings. DS = the private block. The caller tests again, every cell. Uses AX, SI.
tm_fail:
        cli
        mov byte [CHIP_F], 1
        call tm_auto
        call tm_clear
        mov si, s_tmbad
tm_say: push ax                 ; "Chipset timing: " and the text at CS:SI. Keeps AX (putc changes AH)
        push si
        mov si, s_tm
        call puts
        pop si
        call puts
        pop ax
        ret

; tm_auto: the chip's own values into the registers. Uses AX.
tm_auto:
        push bx
        xor bx, bx
        call tm_regs
        pop bx
        TM_SET
        ret
%endif

%ifdef CHIP_PART_3
; tm_apply: BX = the settings. Writes the registers from low RAM and reads the whole ROM four times. CF = 1: it read differently, the values are back. Keeps AX, BX.
tm_apply:
        pusha
        call tm_regs
        push 0
        pop es
        push ax
        xor bx, bx
        call tm_regs
        mov [es:TM_LOW + 2], ax         ; the way back
        pop ax
        mov [es:TM_LOW], ax
        push cs
        pop ds
        mov si, tm_ram
        mov di, TM_LOW + 4
        mov cx, tm_rame - tm_ram
        rep movsb
        cli
        push ds
        call 0:TM_LOW + 4
        pop ds
        popa
        ret
%endif

%ifdef CHIP_PART_9
tm_ram: push cs
        pop ds
        push word 0xF000
        pop es
        call .sum
        mov bp, dx
        mov si, TM_LOW
        call .out
        mov bl, 4
.l:     call .sum
        cmp dx, bp
        jne .bad
        dec bl
        jnz .l
        retf                    ; (equal: CF = 0)
.bad:   mov si, TM_LOW + 2
        call .out
        stc
        retf
.sum:   xor dx, dx
        xor si, si
        mov cx, 0x8000
.s:     rol dx, 1
        es lodsw
        add dx, ax
        loop .s
        ret
.out:   TM_OUT                  ; the two bytes at DS:SI into the two registers
        ret
tm_rame:

%endif

%ifdef CHIP_PART_10
; tm_disk: the RAM test cannot see a card that is too slow. With a changed bus clock or card wait state in force, sector 1 of the first fixed disk is read twice, with the
; setting and with the chip's own values, and compared; nothing is written. Then the setting comes back. An error or a difference restarts the PC with TM_TRY still in the
; CMOS, so that the next start is Auto from the beginning, disk included, and says so. No fixed disk: no check. Keeps DS, ES.
tm_disk:
        push ds
        push es
        call tm_get
%ifndef BUG_TM_NODISK           ; RED fixture: nobody reads the disk
        test bl, bl             ; 36h: bus clock and wait states of the cards
        jz .x
        push 0x40
        pop ds
        cmp byte [0x75], 0
        je .x
        push bx
        push word SH_BUF
        pop es
        mov bx, 0x200
        call .rd
        jc .bad
        call tm_auto
        xor bx, bx
        call .rd
        jc .bad
        push es
        pop ds
        xor si, si
        mov di, 0x200
        mov cx, 0x100
        repe cmpsw
        jne .bad
        mov cx, SH_BUF
        call sh_zero            ; zeros again, as POST left it
        pop bx
        call tm_apply
        sti
        jnc .x
.bad:   jmp cpu_reset_post
.rd:    mov ax, 0x0201
        mov cx, 1
        mov dx, 0x80
        int 0x13
        ret
%endif
.x:     pop es
        pop ds
        ret
%endif

%ifdef CHIP_PART_6
s_chkey: db 'INS: chipset settings off', 13, 10, 0
%endif

%ifdef CHIP_PART_4
s_tm:   db 13, 'Chipset timing: ', 0
s_tmst: db 'Auto, the last start failed', 13, 10, 0
s_tmbad: db 'Auto, memory errors', 13, 10, 0
s_tmon: db 'changed', 13, 10, 0
%endif

%ifdef CHIP_PART_11
; tm_save: Setup's save. AH = CMOS 36h + 37h as they are saved, ES = 0. Gives 34h its new value in the shadow. Uses AX, BX
tm_save:
        mov al, 0x34
        push ax
        call cmos_rd            ; what the CMOS holds, not the shadow: Load defaults has cleared that
        pop bx
        test bh, bh
        jz .ts                  ; Auto: the old state stays, so that the next start puts the registers back and clears it
        xor al, bh
        cmp al, TM_GOOD         ; the same settings as in this start: no new trial
        mov al, bh
        je .tg
        xor al, TM_GOOD ^ TM_NEW
.tg:    xor al, TM_GOOD
.ts:    mov [es:SHB + 0x34], al
        ret
%endif
