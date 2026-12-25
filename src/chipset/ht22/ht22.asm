; SPDX-License-Identifier: MIT
; Headland HT22 bring-up, written from the Headland data sheet "HT22 386SX/286 Single Chip", 751-0080-01 Rev. 1, 9/91 (page numbers p. nn below). Atlas's own code.
; CPU model only: never run on a board or in an emulator.
; Left as the chip set them, because the right value depends on the board: CR1 page mode and RAS timing (p. 77; the power-on values are the slowest, page mode off), CR4 I/O speed,
; coprocessor, RAS time-out and the E0000 ROM select (p. 79), CR5 CAS sharing and parity (p. 80; Atlas has the parity check off through port 61h unless Setup turns it on), CR6 refresh and
; master speed (p. 81).

; chipset_init: called on a cold start and after each of POST's own protected-mode returns. Nothing to do: CS_EARLY, CS_QUIET and CS_SIZE set the chip once, and the registers go back
; at the hardware reset only (INFERRED: p. 79 names RESET*, which p. 15 has at power-up or low voltage, not RESETCPU).
chipset_init:
        ret

; ht22_id: ZF set = an HT22. CR4 bits 7-4 are the chip identification, 0001 (p. 79), and the index register reads back what was written (p. 75), which an empty bus does not. Asking takes
; one write, to the index register, which is put back as it was. Changes AX, DX.
ht22_id:
        mov dx, 0x1ED
        in al, dx
        mov ah, al
        mov al, 4
        out dx, al
        in al, dx
        and al, 7               ; the reserved bits may read as anything
        cmp al, 4
        jne .n
        mov dx, 0x1EF
        in al, dx
        and al, 0xF0
        cmp al, 0x10
.n:     mov al, ah
        mov dx, 0x1ED
        out dx, al
        ret

; ht22_rd: AL = control register AL. Changes DX.
ht22_rd:
        mov dx, 0x1ED
        out dx, al
        mov dx, 0x1EF
        in al, dx
        ret

; ht22_quiet: EMS and shadow RAM off (CR0 bits 1, 3, 4) and the standard map set chosen (bit 0) (p. 76); all 64 map registers "not mapped" (p. 85, p. 87), because they are RAM (p. 83) and
; must be set before EMS goes on (p. 76); sleep mode off (CR5 bit 7, p. 80); then the end of board memory. RAM above 256 KB must not be in use yet. Registers but AX kept.
ht22_quiet:
        pusha
        call ht22_id
        jne .x
        mov bx, 0x00E4
        call ht22_rmw0
        mov cx, 64
        xor bx, bx
.m:     mov al, cl
        dec ax
        call ht22_map
        loop .m
        mov bl, 0x7F            ; BH = 0
        mov al, 5
        call ht22_rmw
        call ht22_top
.x:     popa
        ret

; ht22_map: AL = page, BX = map register. Changes AX, DX.
ht22_map:
        mov dx, 0x1EE           ; map address register: no auto-increment, no write protection
        out dx, al
        mov dx, 0x1EC           ; map register: word access (p. 83)
        mov ax, bx
        out dx, ax
        ret

; ht22_code: AL = the memory layout in use, bit 4 = CR1 bit 6, bit 3 = CR6 bit 0, bits 2-0 = CR0 bits 7-5: the register columns of the table on p. 74. Changes AH, DX.
ht22_code:
        mov al, 1
        call ht22_rd
        and ax, 0x0040          ; AH = 0
        shr al, 2
        mov ah, al
        mov al, 6
        call ht22_rd
        and al, 1
        shl al, 3
        or ah, al
        xor al, al
        call ht22_rd
        shr al, 5
        or al, ah
        ret

; ht22_top: for the layout in use, CR3 = the end of board memory, and CR0 bit 2 = 1 but for the 1 MB and 512 KB layouts. Bit 2 = 0 moves A0000-FFFFF of the DRAM "upward by 384K" (p. 76, p. 89), to
; 100000-15FFFF. On a 1 MB board that is extended memory. What it does to a board that has memory at 100000 already is not said, so there it is off and 384 KB stay unused. A layout
; that is not in the table is left alone. Changes AX, BX, DX.
ht22_top:
        call ht22_code
        mov bx, ht22_size.tab - 3
.f:     add bx, 3
        cmp al, [cs:bx]
        je .g
        cmp byte [cs:bx], 0     ; code 0 is the last row
        jne .f
        ret
.g:     mov bh, [cs:bx + 2]
        xor bl, bl
        mov al, 3
        call ht22_rmw
        mov bl, 0xFB
        cmp bh, 0x17
        mov bh, 0
        jb ht22_rmw0
        mov bh, 0x04
; ht22_rmw0: ht22_rmw for CR0. ht22_rmw: AL = index, BL = AND mask, BH = OR mask. Reads the register, and writes it only when a bit has to change. Changes AX, DX.
ht22_rmw0:
        xor al, al
ht22_rmw:
        call ht22_rd
        mov ah, al
        and al, bl
        or al, bh
        cmp al, ah
        je .x
        mov dx, 0x1EF
        out dx, al
.x:     ret

; ht22_size: cold start only. The chip does not say what is fitted, so each bank is asked, through EMS, which selects a bank by number in real mode (p. 87).
;   The question is put in the layout of four 1M banks (code 07h). There the bank is A11 and the higher bank bit; the column half of MA9 is A10 and that of MA10 is address bit 21 (p. 73).
;   256K parts lack MA9 and MA10, 1M parts lack MA10, so two addresses that differ only on such a pin are one cell. Then the first row of .tab that the parts can serve is taken.
;   In every layout 0000-03FF is the same cells of bank 0: A1-A9 are MA0-MA8 of the column and every other pin is 0 (p. 73). The stack is there and stays. 0580-058F (POST's notes)
;   has A10 set and moves, so those 16 bytes ride on the stack. That bank 0 is at address 0 in the layouts with mixed parts is not printed, so it is checked with a word at 0200 before the stack is
;   used again; if the word is gone, the power-on layout comes back, and with it 512 KB.
; Nothing is done unless the chip still has the power-on layout: a layout in use was set by an earlier pass.
; Memory above 16 MB is reachable through EMS only (p. 74): the end is then FE0000h, where the ROM begins (p. 70).
; Every register kept.
ht22_size:
        pusha
        push ds
        push es
        call ht22_id
        jne .x
        call ht22_code
        test al, al
        jnz .x
        mov ds, ax              ; AX = 0: ht22_code leaves only layout bits in AH
        push word 0x4000
        pop es
        mov cx, 8
        mov bx, 0x580
.sv:    push word [bx]
        inc bx
        inc bx
        loop .sv

        mov bl, 0x07
        mov bp, .in
        jmp .lay
.in:    jne .none
        mov bx, 0x02FF          ; EMS on: every map register is "not mapped" since ht22_quiet
        call ht22_rmw0
        xor si, si              ; SI = the parts, two bits a bank, bank 0 lowest: 0 none, 1 256K, 2 1M, 3 4M
        mov di, 3
.bk:    mov bx, di
        and bx, 2
        shl bx, 7               ; map bit 8: the higher bank bit
        or bh, 0x02             ; map bit 9: mapped
        xor al, al              ; the page at 40000
        call ht22_map
        or bh, 0x04             ; map bit 10: address bit 21
        mov al, 1               ; the page at 44000
        call ht22_map
        mov bx, di
        and bx, 1
        shl bx, 11              ; A11: the lower bank bit
        or bh, 0x20             ; a row that nobody uses
        mov bp, 0x5A31
        call .ask
        push cx
        not bp                  ; again with every bit the other way
        call .ask
        pop ax
        cmp ax, cx
        jae .mn
        mov cx, ax              ; the smaller answer counts
.mn:    shl si, 2
        or si, cx
        dec di
        jns .bk
        call ht22_quiet         ; EMS off, and the two pages not mapped

        mov di, .tab - 3
.row:   add di, 3
        mov al, [cs:di + 1]     ; AL = the parts the row wants, from bank 0 up without a gap; AH = where the parts there are differ
        mov cx, si
        mov ah, cl
        xor ah, al
.c:     test al, al
        jz .take                ; nothing more wanted: banks the layout does not use may hold anything. The last row wants nothing and always fits
        test ah, 3
        jnz .row
        shr ax, 2               ; the two bits that come down from AH are 0
        jmp short .c
.take:  mov bl, [cs:di]
        mov bp, .got
        jmp .lay
.got:   je .ok
.none:  xor bl, bl
        mov bp, .ok
        jmp .lay
.ok:    mov cx, 8
        mov bx, 0x590
.rs:    dec bx
        dec bx
        pop word [bx]
        loop .rs
        call ht22_top
.x:     pop es
        pop ds
        popa
        ret

; .lay: BL = layout code. Sets it with the 384 KB kept low (EMS then reaches all of the DRAM, p. 76) and checks that address 0200 is still the same cell: ZF set = yes. DS = 0.
; No stack; goes on at BP. Changes AX, BL, CL, DX, DI.
.lay:   mov word [0x200], 0x9C63
        or bl, 0x20             ; becomes CR0 bit 2
        mov di, .reg
.l:     mov cl, [cs:di + 2]
        ror bl, cl
        mov dx, 0x1ED
        mov al, [cs:di]
        out dx, al
        mov dx, 0x1EF
        in al, dx
        mov ah, [cs:di + 1]
        and al, ah
        not ah
        and ah, bl
        or al, ah
        out dx, al
        add di, 3
        cmp di, .tab
        jne .l
        cmp word [0x200], 0x9C63
        jmp bp

; .ask: BX = offset in the page at 40000, BP = the pattern. CX = the part. The last write goes to another row (A12) and leaves a different word on the data lines, so an empty bank cannot
; answer with what was just written. Changes AX.
.ask:   xor cx, cx
        mov ax, bp
        mov [es:bx + 0x4000], ax
        rol ax, 1
        mov [es:bx + 0x400], ax
        rol ax, 1
        mov [es:bx], ax
        mov word [es:bx + 0x1000], 0x0FF0
        cmp [es:bx], ax
        jne .a                  ; nothing there
        inc cx
        ror ax, 1
        cmp [es:bx + 0x400], ax
        jne .a                  ; no MA9: 256K
        inc cx
        ror ax, 1
        cmp [es:bx + 0x4000], ax
        jne .a                  ; no MA10: 1M
        inc cx
.a:     ret

; .lay's registers: index, the bits to keep, and how far the layout code turns right first: bit 3 is CR6 bit 0, bits 2-0 are CR0 bits 7-5, bit 4 is CR1 bit 6 (p. 74).
.reg:   db 6, 0xFE, 3
        db 0, 0x1B, 0
        db 1, 0xBF, 3
; The table on p. 74, largest first: layout code; the part in each bank (bank 1 of the book, RAS0, is number 0 here), as in SI; the end of board memory in 64 KB steps, 16h for 1 MB with the 384 KB above it.
%define P(a, b, c, d) (d) << 6 | (c) << 4 | (b) << 2 | (a)
.tab:   db 0x1F, P(2,2,3,3), 0xFE       ; 20 MB    1M 1M 4M 4M
        db 0x0E, P(2,3,3,0), 0xFE       ; 18 MB    1M 4M 4M
        db 0x1B, P(1,1,3,3), 0xFE       ; 17 MB    256K 256K 4M 4M
        db 0x09, P(3,3,0,0), 0xFE       ; 16 MB    4M 4M
        db 0x1E, P(2,2,3,0), 0xC0       ; 12 MB    1M 1M 4M
        db 0x0D, P(2,3,0,0), 0xA0       ; 10 MB    1M 4M
        db 0x1A, P(1,1,3,0), 0x90       ; 9 MB     256K 256K 4M
        db 0x08, P(3,0,0,0), 0x80       ; 8 MB     4M
        db 0x07, P(2,2,2,2), 0x80       ; 8 MB     1M 1M 1M 1M
        db 0x06, P(2,2,2,0), 0x60       ; 6 MB     1M 1M 1M
        db 0x13, P(1,1,2,2), 0x50       ; 5 MB     256K 256K 1M 1M
        db 0x17, P(2,2,1,1), 0x50       ; 5 MB     1M 1M 256K 256K
        db 0x16, P(2,2,1,0), 0x48       ; 4.5 MB   1M 1M 256K
        db 0x05, P(2,2,0,0), 0x40       ; 4 MB     1M 1M
        db 0x12, P(1,1,2,0), 0x30       ; 3 MB     256K 256K 1M
        db 0x04, P(2,0,0,0), 0x20       ; 2 MB     1M
        db 0x03, P(1,1,1,1), 0x20       ; 2 MB     256K 256K 256K 256K
        db 0x02, P(1,1,1,0), 0x18       ; 1.5 MB   256K 256K 256K
        db 0x01, P(1,1,0,0), 0x16       ; 1 MB     256K 256K
        db 0x00, 0x00, 0x08             ; 512 KB   256K, and the power-on layout when nothing fits
%undef P

; ht22_report: DS = CS. One line: the layout code (p. 74) and the end of board memory (CR3), two hex digits each, as the chip gives them back. Uses AX, DX, SI.
ht22_report:
        call ht22_id
        mov si, s_ht22no
        jne .p
        mov si, s_ht22
        call puts
        call ht22_code
        call print_hex
        mov al, 3
        call ht22_rd
        call print_hex
        mov si, s_crlf
.p:     jmp puts
s_ht22: db 'Chipset: HT22 (untested), layout ', 0
s_ht22no: db 'Chipset: no HT22 found', 13, 10, 0
