; SPDX-License-Identifier: MIT
; Headland HT12 bring-up, written from the Headland data sheet "HT12 Single 286 AT Chip" (footer 8-90, "Preliminary"; page numbers p. nn below). Atlas's own code.
; CPU model only: never run on a board or in an emulator.
; The straps set the memory at power-on (DACK and TC pins, p. 10), so there is no memory setup here. Never written: 10h (RAM layout, wait states, bus speed: the straps),
; 11h (reserved), 20h-23h (EMS pages, dead while EMS is off). In 14h these bits stay as found: 5 parity, 4 the 64 KB BIOS window, 2 relocation, 0 quiet bus.
;   Relocation (p. 6: on a 1 MB board the 384 KB from A0000 can appear above 1 MB) is left off. The book gives no address for the moved memory beyond "above 1M", and
;   nobody can test it. A 1 MB board therefore shows no extended memory.
;   18h, the top of extended memory: the book says the BIOS "should" set it to the actual top (p. 15). It is left at its power-on value 3Fh, which the same page calls
;   "No EMS memory": the page does not say whether the 64 KB step named is the last one of extended memory or the first one after it.

; ht12_rmw: AL = index, BL = AND mask, BH = OR mask. Reads the register, and writes it only when a bit has to change. Changes AX, DX.
ht12_rmw:
        mov dx, 0x1ED
        out dx, al
        mov dx, 0x1EF
        in al, dx
        mov ah, al
        and al, bl
        or al, bh
        cmp al, ah
        je .x
        out dx, al
.x:     ret

; chipset_init: called on a cold start and after each of POST's own protected-mode returns, never on a warm start. 14h bits 7-6 "must be set to 0 by BIOS on power up"
; (p. 13). All registers but AX and the flags kept.
chipset_init:
        push bx
        push dx
        HT12_ID
        jne .x
        mov bx, 0x003F
        mov al, 0x14
        call ht12_rmw
.x:     pop dx
        pop bx
        ret

; ht12_quiet: back to the power-on state of what a program may have changed (cold and warm starts). All registers but AX and the flags kept.
ht12_quiet:
        push bx
        push dx
        HT12_ID
        jne .x
        mov bx, 0x007F          ; 19h bit 7 = 0: all four EMS pages off, whatever their own enable bits say (p. 16)
        mov al, 0x19
        call ht12_rmw
        mov bx, 0x08FD          ; 14h bit 1 = 0: shadow RAM is no longer read (p. 13); bit 3 = 1: 40000-9FFFF on the board (p. 13)
        mov al, 0x14
        call ht12_rmw
        xor bx, bx              ; 12h, 13h = 0: no block selected; a selected block takes writes even with bit 1 off (p. 6, p. 11, p. 12)
        mov al, 0x12
        call ht12_rmw
        mov al, 0x13
        call ht12_rmw
        mov bx, 0x3FFF          ; 18h bits 5-0 = 3Fh: no memory held back for EMS (p. 15); bits 7-6 are reserved and kept
        mov al, 0x18
        call ht12_rmw
.x:     pop dx
        pop bx
        ret

; ht12_report: DS = CS. One line: identification register and the strapped RAM code (p. 10) as the chip gives them back. Uses AX, DX, SI.
ht12_report:
        HT12_ID
        mov si, s_ht12no
        jne .p
        mov si, s_ht12
        call puts
        mov dx, 0x1ED
        mov al, 0x17
        out dx, al
        mov dx, 0x1EF
        in al, dx
        call print_hex
        mov si, s_ht12r
        call puts
        mov dx, 0x1ED
        mov al, 0x10
        out dx, al
        mov dx, 0x1EF
        in al, dx
        and al, 7
        call print_hex
        mov si, s_crlf
.p:     jmp puts
s_ht12: db 'Chipset: Headland HT12 (untested), ID ', 0
s_ht12r: db ', RAM setting ', 0
s_ht12no: db 'Chipset: no HT12 found, nothing programmed', 13, 10, 0
