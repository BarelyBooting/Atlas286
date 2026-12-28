; SPDX-License-Identifier: MIT
; Western Digital FE3600 (FE3001, FE3010B, FE3021, FE3031), written from the "FE3600 Chip Set, Preliminary Technical Manual", WD1879 6-88 (page numbers p. s.nn below).
; Atlas's own code. CPU model only: never run on a board or in an emulator.
; The FE3021 registers are 4 bits wide (p. 5.4) and lie in ROM space, FFF01-FFFFE. Eight writes to FFF00 open them, any memory access outside the ROM before the eighth
; starts the count again, and a read of FFFFF closes them (p. 5.5). While they are open those addresses do not read as ROM: nothing there may run, so interrupts stay off.
;
; The power-on map is used as it is: 256K chips assumed, bank 1 at 000000-07FFFF, bank 0 at 080000-09FFFF, banks 2 and 3 off (p. 5.17 to 5.24). Another RAM fit may show
; less memory or none, and no board shows extended memory.
; Left on by a warm start, because the manual does not say how to switch it off:
;   EMS. The text gives the on/off switch to FFF79 (p. 5.25); the figure of FFF79 has no such bit and puts it in an "EMS I/O control port" with no address (p. 5.26).
;   fe_report says so when the EMS boundary FFF76-FFF77 is not at its power-on value (p. 5.27).
;   Interleave and the split mode bit. Their register is printed under the address and the figure of FFF51 (p. 5.22, p. 5.15), so its own address is not known (p. 5.11
;   calls FFF57 "the RAM configuration register"; p. 5.17 has a bank boundary there).
; Never written: the bank windows, RAM sizes and timing (FFF50, FFF56-FFF59, FFF62-FFF73), the I/O selects (FFF06-FFF49), and in the FE3001 the ports 63h, 72h and 73h
; (speed and bus timing). A CPU reset keeps speed and timing (p. 3.7), and they belong together.

; fe_unlock: IF must be 0. AL = 1: an FE3021 of the version the manual describes, registers open. AL = 2: a chip with the turning bit but another version; closed again.
; AL = 0: none. The version register FFF01 is there to show that the registers are open: bit 0 turns over at every read, and bits 3-1 are 000 with it 0 and 111 with it 1
; in the initial version (p. 5.6). ROM and RAM give the same byte every time. The eight writes put back the byte that is already at FFF00, so on another board they change
; neither ROM nor shadow RAM. No stack between the first write and the last. Four tries: the manual does not say whether a refresh cycle counts as an access outside
; the ROM. Changes AX, DX and the flags.
fe_unlock:
        push bx
        push cx
        mov bx, 0xFF00
        mov cx, 4
.t:     mov al, [cs:bx]
%rep 8
        mov [cs:bx], al
%endrep
        mov ah, [cs:bx + 1]
        mov al, [cs:bx + 1]
        mov dh, [cs:bx + 1]
        mov dl, [cs:bx + 1]
        and ax, 0x0F0F
        and dx, 0x0F0F
        cmp ax, dx              ; the third and fourth read as the first and second
        jne .n
        xor ah, al
        test ah, 1              ; and bit 0 not the same in the first and the second
        jnz .y
.n:     FE_LOCK
        loop .t
        xor al, al
        jmp short .x
.y:     cmp ah, 0x0F            ; bits 3-0 all turn over
        jne .o
        inc al                  ; and are 0h or Fh
        test al, 0x0E
        jnz .o
        mov al, 1
        jmp short .x
.o:     FE_LOCK
        mov al, 2
.x:     pop cx
        pop bx
        ret

; chipset_init: called on a cold start and after each of POST's own protected-mode returns, never on a warm start. The manual asks for nothing at power-on.
chipset_init:
        ret

; fe_quiet: back to the power-on state of what a program may have changed (cold and warm starts, IF = 0). A register is written only when a bit has to change.
; All registers but AX and the flags kept.
fe_quiet:
        push bx
        push dx
        push si
        call fe_unlock
        dec al
        jnz .x
        mov si, fe_qt
        mov bh, 0xFF
        test byte [cs:0xFF5C], 0x0F     ; the upper split of bank 0 starts at or above 1 MB: extended or EMS memory, or off. Not a copy of ROM: left alone
        jz .r
        mov si, fe_qt.mid
.r:     mov bl, [cs:si]
        test bl, bl
        jz .x
        mov ax, [cs:si + 1]     ; AL = AND mask, AH = OR mask
        add si, 3
        mov dl, [cs:bx]
        mov dh, dl
        and dl, al
        or dl, ah
        cmp dl, dh
        je .r
        mov [cs:bx], dl
        jmp short .r
.x:     FE_LOCK                 ; always, also when they were open before POST
        pop si
        pop dx
        pop bx
        ret
; register, AND, OR: the values after a master reset. A split is off when its upper end is below its lower end; every write here makes it smaller, never larger.
fe_qt:  db 0x5A, 0xF0, 0x00     ; bank 0 upper split, end: 00xxxx (p. 5.17)
        db 0x5B, 0xF1, 0x00
        db 0x5C, 0xFF, 0x0F     ; and start: FFxxxx
        db 0x5D, 0xFF, 0x0E
.mid:   db 0x5E, 0xF0, 0x00     ; bank 0 middle split, C0000-DFFFF, end: 00xxxx (p. 5.18)
        db 0x5F, 0xF3, 0x00
        db 0x60, 0xFF, 0x0F     ; and start: FFxxxx
        db 0x61, 0xFF, 0x0C
        db 0x53, 0xF0, 0x00     ; write protection, end 0 and start F: off (p. 5.15, p. 5.16)
        db 0x55, 0xFF, 0x0F
        db 0x51, 0xF2, 0x00     ; ROM at F0000 only, no video ROM taken from it (p. 5.15)
        db 0

; fe_report: DS = CS. One line, and a second one when EMS may still be on. Uses AX, DX, SI.
fe_report:
        pushf
        cli
        call fe_unlock
        mov dx, [cs:0xFF76]     ; DL = FFF76, DH = FFF77 (with the registers closed: ROM, not used)
        FE_LOCK
        POPF_I
        mov si, s_fe
        dec al
        jz .y
        mov si, s_feno
        js .p
        mov si, s_feold
.p:     jmp puts
.y:     push dx
        call puts
        pop dx
        and dx, 0x0E0F
        cmp dx, 0x0E0F          ; both are all ones after a master reset (p. 5.27)
        je .r
        mov si, s_feems
        jmp puts
.r:     ret
s_fe:   db 'Chipset: Western Digital FE3600 (untested)', 13, 10, 0
s_feno: db 'Chipset: no FE3600 found, nothing programmed', 13, 10, 0
s_feold: db 'Chipset: unknown FE3021 version, nothing programmed', 13, 10, 0
s_feems: db 'EMS memory may still be on: switch the power off and on', 13, 10, 0
