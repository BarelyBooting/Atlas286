; SPDX-License-Identifier: MIT
; Western Digital FE3600 (FE3001, FE3010B, FE3021, FE3031), written from two Western Digital books: the "FE3600 Chip Set, Preliminary Technical Manual", WD1879 6-88
; (p. s.nn below) and the later data sheet "FE3021 Address Buffer and Memory Controller", 4/89 (sheet p. nn below). Where they differ the chip version decides.
; Atlas's own code. CPU model only: never run on a board or in an emulator.
; The FE3021 registers are 4 bits wide (p. 5.4, sheet p. 5) and lie in ROM space, FFF01-FFFFE. Eight writes to FFF00 open them, any memory access outside the ROM before
; the eighth starts the count again, and a read of FFFFF closes them (p. 5.5, sheet p. 5, 6). While they are open those addresses do not read as ROM: nothing there may
; run, so interrupts stay off. The sheet's "hot" reset pin must be pulled up on the board, or the registers never open (sheet p. 8).
;
; Three versions, by what FFF01 gives in turn: 0h and Fh the initial one (p. 5.6), 0h and Bh early production, 0h and 9h production (sheet p. 7). The differences that count here:
;   the middle split of bank 0, FFF5E-FFF61: not in the production version (sheet p. 17, 19).
;   the upper split of bank 0, FFF5A-FFF5D: 64 KB steps in the production version, 128 KB in the others (sheet p. 18, p. 5.17).
;   FFF07 (second A20 gate, "hot" reset, sheet p. 8) and the EMS switch in FFF79 (sheet p. 25, 26): not in the book of the initial version.
;
; The power-on map is used as it is: 256K chips assumed, bank 1 at 000000-07FFFF, bank 0 at 080000-09FFFF, banks 2 and 3 off (p. 5.17 to 5.24, sheet p. 18 to 24).
; Another RAM fit may show less memory or none, and no board shows extended memory.
; Left alone on a warm start:
;   Interleave, FFF6F (sheet p. 21). It goes with the bank windows: for banks 0 and 1 interleaved, bank 1 is off and bank 0 covers both (sheet p. 22). Independent banks under those
;   windows would leave half of low memory without RAM, POST's stack and the warm flag with it. In the initial version its address is not known (p. 5.22 prints it as FFF51).
;   The EMS boundary, FFF76 and FFF77. Board memory above it is not used as normal memory, and a memory card may answer at those addresses (sheet p. 26, 27): moving it up
;   could put both there.
;   EMS in the initial version. The text gives the switch to FFF79 (p. 5.25), the figure of FFF79 has no such bit (p. 5.26). fe_report says so when the boundary is not at its
;   power-on value (p. 5.27).
; Never written: the bank windows, RAM sizes and timing (FFF50, FFF52, FFF56-FFF59, FFF62-FFF73), the I/O selects (FFF06, FFF08-FFF49), and in the FE3001 the ports 63h, 72h and
; 73h (speed and bus timing). A CPU reset keeps speed and timing (p. 3.7), and they belong together.

; fe_unlock: IF must be 0. AL = 1: an FE3021 of a version the books describe, registers open, AH = 0Fh initial, 0Bh early production, 09h production. AL = 2: a chip with the
; turning bit but another version; closed again. AL = 0: none. The version register FFF01 is there to show that the registers are open: bit 0 turns over at every read, bits 3-1
; are 000 with it 0 and give the version with it 1 (p. 5.6, sheet p. 7). ROM and RAM give the same byte every time. The eight writes put back the byte that is already at FFF00,
; so on another board they change neither ROM nor shadow RAM. No stack between the first write and the last. Four tries: the books do not say whether a refresh cycle counts as an
; access outside the ROM. Changes AX, DX and the flags.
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
.y:     test al, al             ; one of the two reads is 0h, so AH is the other one
        jz .v
        cmp al, ah
        jne .o
.v:     cmp ah, 0x0F            ; initial version (p. 5.6)
        je .k
        cmp ah, 0x0B            ; early production (sheet p. 7)
        je .k
        cmp ah, 0x09            ; production (sheet p. 7)
        jne .o
.k:     mov al, 1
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
; All registers but AX and the flags kept. The stack is in the first 64 KB, where EMS has no pages (sheet p. 30).
fe_quiet:
        push bx
        push cx
        push dx
        push si
        call fe_unlock
        mov ch, ah              ; the version
        dec al
        jnz .x
        mov bh, 0xFF
        test byte [cs:0xFF5C], 0x0F     ; the upper split of bank 0 starts at or above 1 MB: extended or EMS memory, or off. Not a copy of ROM: left alone
        jnz .m
        mov si, fe_qt
        call fe_set
.m:     cmp ch, 0x09            ; production: no middle split (sheet p. 17, 19)
        je .n
        mov si, fe_qt.mid
        call fe_set
.n:     mov si, fe_qt.new
        cmp ch, 0x0F            ; initial version: its book does not have the first two
        jne .s
        mov si, fe_qt.all
.s:     call fe_set
.x:     FE_LOCK                 ; always, also when they were open before POST
        pop si
        pop dx
        pop cx
        pop bx
        ret
; fe_set: one part of the table, CS:SI, up to its 0. BH = FFh. Changes AX, BL, DX, SI and the flags.
fe_set: mov bl, [cs:si]
        test bl, bl
        jz .x
        mov ax, [cs:si + 1]     ; AL = AND mask, AH = OR mask
        add si, 3
        mov dl, [cs:bx]
        mov dh, dl
        and dl, al
        or dl, ah
        cmp dl, dh
        je fe_set
        mov [cs:bx], dl
        jmp short fe_set
.x:     ret
; register, AND, OR: the values after a master reset. A split is off when its upper end is below its lower end; every write here makes it smaller, never larger.
; Bit 0 of FFF5B and FFF5D is kept: A16 in the production version, ignored or '0' in the others (sheet p. 18, p. 5.17). Set or not, the split is off: end 00xxxx or 01xxxx,
; start FExxxx or FFxxxx.
fe_qt:  db 0x5A, 0xF0, 0x00     ; bank 0 upper split, end: 00xxxx (p. 5.17, sheet p. 18)
        db 0x5B, 0xF1, 0x00
        db 0x5C, 0xFF, 0x0F     ; and start: FFxxxx
        db 0x5D, 0xFF, 0x0E
        db 0
.mid:   db 0x5E, 0xF0, 0x00     ; bank 0 middle split, C0000-DFFFF, end: 00xxxx (p. 5.18, sheet p. 19)
        db 0x5F, 0xF3, 0x00
        db 0x60, 0xFF, 0x0F     ; and start: FFxxxx
        db 0x61, 0xFF, 0x0C
        db 0
.new:   db 0x79, 0xF7, 0x00     ; EMS master enable, bit 3: off, "as if the EMS hardware had been unplugged" (sheet p. 25, 26)
        db 0x07, 0xFC, 0x00     ; second A20 gate, bit 1: closed, so the keyboard controller alone decides. Bit 0 is H, and H going from 0 to 1 resets the CPU: written as 0,
                                ; whatever it reads (sheet p. 8)
.all:   db 0x53, 0xF0, 0x00     ; write protection, end 0 and start F: off (p. 5.15, p. 5.16, sheet p. 17)
        db 0x55, 0xFF, 0x0F
        db 0x51, 0xF2, 0x00     ; ROM at F0000 only, no video ROM taken from it (p. 5.15, sheet p. 16). Bit 1 chooses where that ROM is taken from: no matter then
        db 0

; fe_report: DS = CS. One line, and a second one when EMS may still be on: in the initial version, when the EMS boundary is not at its power-on value; in the others, when the
; master enable is still set, which means that fe_quiet did not get the registers open. Uses AX, DX, SI.
fe_report:
        pushf
        cli
        call fe_unlock
        mov dx, [cs:0xFF76]     ; DL = FFF76, DH = FFF77 (with the registers closed: ROM, not used)
        and dx, 0x0E0F          ; both are all ones after a master reset (p. 5.27)
        cmp ah, 0x0F
        je .e
        mov dx, 0x0E0F
        test byte [cs:0xFF79], 8        ; EMS master enable (sheet p. 26)
        jz .e
        xor dx, dx
.e:     FE_LOCK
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
        cmp dx, 0x0E0F
        je .r
        mov si, s_feems
        jmp puts
.r:     ret
s_fe:   db 'Chipset: Western Digital FE3600 (untested)', 13, 10, 0
s_feno: db 'Chipset: no FE3600 found, nothing programmed', 13, 10, 0
s_feold: db 'Chipset: unknown FE3021 version, nothing programmed', 13, 10, 0
s_feems: db 'EMS memory may still be on: switch the power off and on', 13, 10, 0
