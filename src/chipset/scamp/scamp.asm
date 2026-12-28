; SPDX-License-Identifier: MIT
; VLSI SCAMP bring-up (VL82C310, VL82C311, VL82C311L), written from the VLSI data book of January 1992 (page numbers below). Atlas's own code.
; Left as the board's straps or the chip set them, because the right value depends on the board: 05h DRAM waits, page mode and parity (p. 24), 06h refresh (p. 25: the type
; must not change while running), 07h clocks (p. 44), 13h sleep and 14h miscellaneous (p. 69), 15h ROM and DMA waits (p. 69), 16h ROM width and slot timing (p. 49).

; chipset_init: called on a cold start and after each of POST's own protected-mode returns. Nothing to do: CS_QUIET and CS_SIZE set the chip once, and only
; POWERGOOD resets the configuration registers (p. 63).
chipset_init:
        ret

; scamp_id: ZF set = a SCAMP. A locked chip ignores the index port too, so the dummy write to FBh that lifts the lock comes first (p. 60). Version register 00h, bits 7-2 = the part (p. 70): D0h-D3h is the 310, D4h-D7h the 311 and 311L. Clobbers AL.
scamp_id:
        out 0xFB, al
        SCAMP_RD 0x00
        and al, 0xF8
        cmp al, 0xD0
        ret

; scamp_quiet: EMS page and backfill registers off (0Bh, 0Ch, p. 33), A0000-FFFFF back to slots and ROM (0Eh-11h = 00, p. 29). All registers but AX and the flags kept.
scamp_quiet:
        call scamp_id
        jne .x
        SCAMP 0x0B, 0x00
        SCAMP 0x0C, 0x00
        SCAMP 0x0E, 0x00
        SCAMP 0x0F, 0x00
        SCAMP 0x10, 0x00
        SCAMP 0x11, 0x00
.x:     ret

; scamp_size: cold start only. The chip does not say what is fitted, so each bank is asked. Maps 1000 and 1001 (p. 19) put bank 0, or banks 0 and 1 in turns, at
; address 0 as 4M parts; maps 1010 and 1011 do the same with banks 2 and 3. A smaller part has no MA10, or no MA10 and MA9, so two addresses that differ only
; on such a pin are one cell. The column half of that pin carries (Table 7, p. 22): MA9 = A10 for one bank, A11 for two; MA10 = A11 for one bank, A12 for two.
; With two banks A10 picks the bank. Then the largest map of Tables 1 and 2 (p. 19) whose banks are all there is taken.
;   The two-bank column of Table 7 has A12 twice and A22 nowhere, a misprint. If A12 is really on the row, the test takes a 1M part in bank 1 for a 4M part. That
;   matters for the 16 MB map only, so there bank 1 is asked again through the backfill window at 4000:0000 (EMS register 0Ch, pp. 31-33) with A22 and A23.
;   A map change moves RAM: CPU address bits 1-9 and 12-18 stay on the same pins in the maps used here but bits 10 and 11 do not. 0000-03FF (vectors and POST's
;   stack) stays while bank 0 is at address 0; 0580-058F (POST's notes) does not, so those 16 bytes ride on the stack. Under maps 1010 and 1011 there is no
;   stack: the bank tests use registers only. The cells have address bit 13 set, a row bit in every map, so they never hit the stack.
; Maps 1010 and 1011 are never chosen, and nothing is done when the board's straps chose one of them.
; Every register and the flags kept.
%macro SCAMP_MAP 0              ; AL = map code and remap bit, DH = the bits to keep: write RAMMAP (03h, p. 23). AX changed
        or al, dh
        mov ah, al
        mov al, 0x03
        out 0xEC, al
        mov al, ah
        out 0xED, al
%endmacro
%macro SCAMP_BANK 4             ; map, first cell, the address bit on MA9, shift: the bank's part goes into BL
        mov al, %1
        mov di, %2
        mov bp, %3
        mov si, %%r
        jmp scamp_size.type
%%r:    shl cl, %4
        or bl, cl
%endmacro
scamp_size:
        pushf
        pusha
        push ds
        push es
        cli
        call scamp_id
        jne .x
        SCAMP_RD 0x03
        mov dh, al
        and al, 0x0E
        cmp al, 0x0A
        je .x
        and dh, 0x60            ; DH = the ROM move bits (p. 27), kept as they are
        or dh, 0x80             ; and bit 7, which always reads 1 (p. 23)
        xor ax, ax
        mov ds, ax
        mov cx, 8
        mov bx, 0x580
.sv:    push word [bx]
        inc bx
        inc bx
        loop .sv
        push word 0x4000
        pop es
        SCAMP 0x02, 0xFF        ; SLTPTR: all of it on board while measuring; the backfill window needs it at 1 MB or above (p. 26)
        xor bx, bx              ; BL = the parts, two bits a bank, bank 0 lowest: 0 none, 1 256K, 2 1M, 3 4M
        SCAMP_BANK 0x08, 0x2000, 0x0400, 0
        SCAMP_BANK 0x09, 0x2400, 0x0800, 2
        SCAMP_BANK 0x0A, 0x2000, 0x0400, 4
        SCAMP_BANK 0x0B, 0x2400, 0x0800, 6
        mov al, 0x09
        SCAMP_MAP               ; bank 0 is back at address 0, and the stack with it
        mov al, bl
        and al, 0x0F
        cmp al, 0x0F
        jne .pick
        SCAMP 0x0C, 0x00
        SCAMP 0x0B, 0xC0        ; EMS and backfill on, no page register
        mov ax, 0x0014          ; 050400h, bank 1
        call .win
        mov word [es:0x400], 0x5A31
        mov ax, 0x0314          ; C50400h: A22 and A23 set; a 1M part has neither pin that could tell the two apart
        call .win
        mov word [es:0x400], 0x3C69
        mov ax, 0x0014
        call .win
        cmp word [es:0x400], 0x5A31
        je .big
        and bl, 0xFB            ; 1M parts in bank 1
.big:   SCAMP 0x0B, 0x00
.pick:  mov si, .tab
.row:   mov al, [cs:si + 2]
        mov ah, bl
        mov cl, 4
.c:     mov ch, al
        and ch, 3
        mov dl, ah
        and dl, 3
        cmp dl, ch
        jb .no
        shr al, 2
        shr ah, 2
        dec cl
        jnz .c
        mov al, [cs:si]
        SCAMP_MAP
        mov al, 0x02            ; SLTPTR: addresses from the end of on-board memory go to the slots (p. 25)
        out 0xEC, al
        mov al, [cs:si + 1]
        out 0xED, al
        mov cx, 8
        mov bx, 0x590
.rs:    dec bx
        dec bx
        pop word [bx]
        loop .rs
.x:     pop es
        pop ds
        popa
        POPF_I
        ret
.no:    add si, 3
        jmp .row

.win:   push ax                 ; AX = 16 KB page: into the window's register, no auto-increment (p. 31)
        mov al, 0x0C
        out 0xE8, al
        pop ax
        out 0xEA, al            ; A21-A14 first, then A23, A22 (p. 32)
        mov al, ah
        out 0xEB, al
        ret

; .type: AL = map, DI = cell, BP = the address bit on MA9 (twice that is the bit on MA10), SI = where to go on. CX = the part. No stack, no other RAM.
; The write to DI + 4000h (another row) leaves a different word on the data lines, so an empty bank cannot answer with what was just written.
.type:  SCAMP_MAP
        xor cx, cx
        mov word [di], 0x5A31
        mov word [di + 0x4000], 0xA5CE
        cmp word [di], 0x5A31
        jne .t                  ; nothing there
        inc cx
        mov word [ds:bp + di], 0x3C69
        mov word [di + 0x4000], 0xC396
        cmp word [ds:bp + di], 0x3C69
        jne .t
        cmp word [di], 0x5A31
        jne .t                  ; no MA9: 256K
        inc cx
        add bp, bp
        mov word [ds:bp + di], 0x9617
        mov word [di + 0x4000], 0x69E8
        cmp word [ds:bp + di], 0x9617
        jne .t
        cmp word [di], 0x5A31
        jne .t                  ; no MA10: 1M
        inc cx
.t:     jmp si

; A row: map code, + 10h where the 384 KB under the video and ROM space can be moved to the top (Table 1, p. 27); SLTPTR, the end in 64 KB units, those 384 KB
; counted; the least part each bank must hold, as in BL.
.tab:   db 0x09, 0xFF, 0x0F     ; 16 MB   4M 4M
        db 0x0E, 0xC0, 0x3A     ; 12 MB   1M 1M 4M
        db 0x08, 0x80, 0x03     ; 8 MB    4M
        db 0x07, 0x80, 0xAA     ; 8 MB    1M 1M 1M 1M
        db 0x06, 0x60, 0x2A     ; 6 MB    1M 1M 1M
        db 0x0D, 0x50, 0xA5     ; 5 MB    256K 256K 1M 1M
        db 0x15, 0x46, 0x0A     ; 4 MB    1M 1M
        db 0x1C, 0x36, 0x25     ; 3 MB    256K 256K 1M
        db 0x14, 0x26, 0x02     ; 2 MB    1M
        db 0x13, 0x26, 0x55     ; 2 MB    256K 256K 256K 256K
        db 0x02, 0x18, 0x15     ; 1.5 MB  256K 256K 256K
        db 0x11, 0x16, 0x05     ; 1 MB    256K 256K
        db 0x00, 0x08, 0x00     ; 512 KB  256K

; scamp_report: DS = CS. One line: the version and RAMMAP as the chip gives them back. Uses AX, SI.
scamp_report:
        mov si, s_scamp
        call puts
        SCAMP_RD 0x00
        call print_hex
        mov si, s_scampm
        call puts
        SCAMP_RD 0x03
        and al, 0x1F
        call print_hex
        mov si, s_crlf
        jmp puts
s_scamp: db 'Chipset: VLSI SCAMP, version ', 0
s_scampm: db ', memory map ', 0
