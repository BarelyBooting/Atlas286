; SPDX-License-Identifier: MIT
; VLSI SCAMP bring-up (VL82C310, VL82C311, VL82C311L), written from the VLSI data book of January 1992 (page numbers below). Atlas's own code.
; Left as the board's straps or the chip set them, because the right value depends on the board: 05h DRAM waits, page mode and parity (p. 24), 06h refresh (p. 25: the type
; must not change while running), 07h clocks (p. 44), 13h sleep and 14h miscellaneous (p. 69), 15h ROM and DMA waits (p. 69), 16h ROM width and slot timing (p. 49).

; chipset_init: called on a cold start and after each of POST's own protected-mode returns. Nothing to do: CS_QUIET and CS_SIZE set the chip once, and only
; POWERGOOD resets the configuration registers (p. 63).
chipset_init:
        ret

; scamp_id: ZF set = a SCAMP. Version register 00h, bits 7-2 = the part (p. 70): D0h-D3h is the 310, D4h-D7h the 311 and 311L. Clobbers AL.
scamp_id:
        SCAMP_RD 0x00
        and al, 0xF8
        cmp al, 0xD0
        ret

; scamp_quiet: EMS page and backfill registers off (0Bh, 0Ch, p. 33), A0000-FFFFF back to slots and ROM (0Eh-11h = 00, p. 29). The dummy write to FBh lifts a
; configuration lock (p. 60). All registers but AX and the flags kept.
scamp_quiet:
        call scamp_id
        jne .x
        out 0xFB, al
        SCAMP 0x0B, 0x00
        SCAMP 0x0C, 0x00
        SCAMP 0x0E, 0x00
        SCAMP 0x0F, 0x00
        SCAMP 0x10, 0x00
        SCAMP 0x11, 0x00
.x:     ret

; scamp_size: cold start only. The chip does not say what is fitted, so the maps of Tables 1 and 2 (p. 19) are tried from the largest down, and the first one
; that every bank it names can really hold is kept.
;   Cells are reached through the backfill window at 4000:0000 (EMS register 0Ch, pp. 31, 33), so no protected mode is needed.
;   A bank holds its part if two cells that differ only on the part's highest address pin are different cells. That pin carries (Tables 5-7, pp. 21, 22, column
;   half): 1M part MA9 = A10 alone, A11 when two like banks interleave; 4M part MA10 = A11 alone. 256K is the smallest part, any other bit does. In an interleaved
;   pair A10 picks the bank. The interleaved column of Table 7 (4M) has A12 twice and A22 nowhere, a misprint, so the 16 MB row also uses cells with A22 and A23
;   set: whichever way the book is read, a 1M part then folds two of them together.
; A map change moves RAM: only CPU address bits 1-9 stay on the same pins in every map, so 0000-03FF (the vectors and POST's stack) stays and 0580-058F (POST's
; notes, bit 10 set) does not. Those 16 bytes ride on the stack.
; Maps 1010 and 1011 (4M parts in banks 2 and 3, moved down, p. 19) are never chosen, and are left alone when the board's straps chose them.
; Every register and the flags kept.
SCAMP_PG_A equ 0x14             ; 16 KB page of the cells in banks 0 and 1: 50000h, clear of everything POST has in RAM
scamp_size:
        pushf
        pusha
        push ds
        push es
        cld
        call scamp_id
        jne .x
        SCAMP_RD 0x03
        mov dh, al
        and al, 0x0E
        cmp al, 0x0A
        je .x
        and dh, 0x60            ; DH = the ROM move bits (p. 27), kept as they are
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
        out 0xFB, al
        SCAMP 0x02, 0xFF        ; SLTPTR at 1 MB or above, or the backfill registers stay off (p. 26)
        SCAMP 0x0C, 0x00
        SCAMP 0x0B, 0xC0        ; EMS and backfill on, no page register
        mov si, .tab
.next:  mov al, [cs:si]
        and al, 0x0F            ; no 384 KB remap while measuring: it takes the EMS away on a 1 MB board (p. 27)
        call .map
        test al, 0x0F
        jz .found               ; 0000, one 256K bank: the last row, not tested
        call .fits
        jnc .found
        mov al, [cs:si + 4]
        xor ah, ah
        add si, ax
        add si, 5
        jmp .next
.found: SCAMP 0x0B, 0x00
        mov al, [cs:si]
        call .map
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
        popf
        ret

.map:   or al, dh               ; AL = map code and remap bit: write RAMMAP (03h, p. 23). AL kept with the ROM move bits, AH clobbered
        mov ah, al
        mov al, 0x03
        out 0xEC, al
        mov al, ah
        out 0xED, al
        ret

; .fits: CF clear = all cells of the row at SI are different pieces of RAM. All are written before any is read, twice, the second time with the complement, so
; aliases, empty banks and a bus that keeps its last value fail. AX, BX, CX, DI, BP clobbered.
.fits:  xor bp, bp
.f1:    call .list
.w:     call .cell
        mov [es:di], ax
        loop .w
        call .list
.r:     call .cell
        cmp [es:di], ax
        jne .bad
        loop .r
        not bp
        test bp, bp
        jnz .f1                 ; CF clear from TEST when it falls through
        ret
.bad:   stc
        ret
.list:  mov cl, [cs:si + 4]
        xor ch, ch
        lea bx, [si + 5]
        ret
.cell:  mov al, 0x0C            ; the window's register, no auto-increment (p. 31)
        out 0xE8, al
        mov ax, SCAMP_PG_A
        test byte [cs:bx], 0x80
        jz .pa
        mov ax, [cs:si + 2]
.pa:    out 0xEA, al            ; A21-A14 first, then A23, A22 (p. 32)
        mov al, ah
        out 0xEB, al
        mov al, [cs:bx]
        inc bx
        mov ah, al
        mov di, ax
        and di, 0x0F00
        shl di, 2               ; DI = the offset: the cell's low digit * 400h
        xor ax, 0x5A31          ; AX = the cell's own pattern
        xor ax, bp
        ret

; A row: map code, + 10h where the 384 KB under the video and ROM space can be moved to the top (Table 1); SLTPTR, the end in 64 KB units, those 384 KB counted;
; the 16 KB page of the cells with bit 7 set (banks 2 and 3; in the 16 MB row the same banks with A23 and A22 set); the number of cells; the cells: bit 7 = that page, low digit = offset / 400h.
%macro SCAMP_ROW 3+
        db %1, %2
        SCAMP_ROW2 %3
%endmacro
%macro SCAMP_ROW2 1-*
        dw %1
        db %0 - 1
%rep %0 - 1
%rotate 1
        db %1
%endrep
%endmacro
.tab:
        SCAMP_ROW 0x09, 0xFF, 0x314, 0, 4, 1, 5, 0x80, 0x81              ; 16 MB   4M 4M
        SCAMP_ROW 0x0E, 0xC0, 0x114, 0, 2, 1, 3, 0x80, 0x82              ; 12 MB   1M 1M 4M
        SCAMP_ROW 0x08, 0x80, 0x000, 0, 2                                ; 8 MB    4M
        SCAMP_ROW 0x07, 0x80, 0x114, 0, 2, 1, 3, 0x80, 0x82, 0x81, 0x83  ; 8 MB    1M 1M 1M 1M
        SCAMP_ROW 0x06, 0x60, 0x114, 0, 2, 1, 3, 0x80, 0x81              ; 6 MB    1M 1M 1M
        SCAMP_ROW 0x0D, 0x50, 0x054, 0, 8, 1, 9, 0x80, 0x82, 0x81, 0x83  ; 5 MB    256K 256K 1M 1M
        SCAMP_ROW 0x15, 0x46, 0x000, 0, 2, 1, 3                          ; 4 MB    1M 1M
        SCAMP_ROW 0x1C, 0x36, 0x054, 0, 8, 1, 9, 0x80, 0x81              ; 3 MB    256K 256K 1M
        SCAMP_ROW 0x14, 0x26, 0x000, 0, 1                                ; 2 MB    1M
        SCAMP_ROW 0x13, 0x26, 0x054, 0, 8, 1, 9, 0x80, 0x88, 0x81, 0x89  ; 2 MB    256K 256K 256K 256K
        SCAMP_ROW 0x02, 0x18, 0x054, 0, 8, 1, 9, 0x80, 0x88              ; 1.5 MB  256K 256K 256K
        SCAMP_ROW 0x11, 0x16, 0x000, 0, 8, 1, 9                          ; 1 MB    256K 256K
        db 0x00, 0x08                                                    ; 512 KB  256K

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
