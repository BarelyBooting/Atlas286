; SPDX-License-Identifier: MIT
; VLSI TOPCAT 286 bring-up (VL82C320 with VL82C331), written from the VLSI TOPCAT data manual of October 1990 (page numbers 4-nn below). Atlas's own code. CPU model
; only: never run on a board or in an emulator.
; Left as the chip set them, because the right value depends on the board: 06h refresh, 07h-0Ah DRAM timing (4-39, 4-40; the power-on values are the slowest), 13h sleep,
; 14h clocks (4-41), 81h, 82h, 84h of the bus controller (4-134, 4-135). 15h must never be written (4-41).

; chipset_init: called on a cold start and after each of POST's own protected-mode returns. Nothing to do: CS_QUIET and CS_SIZE set the chip once, and only the
; hardware reset (RSTDRV) puts the configuration registers back (4-35).
chipset_init:
        ret

; topcat_id: ZF set = a VL82C320. A locked chip does not answer at ECh/EDh, so the dummy write to FBh that lifts the lock comes first (4-33). Version register 00h: bits 7-2
; are the part, 1-0 its revision (4-39; the 386DX part VL82C330 has F0h-F3h, 4-90). Clobbers AL.
topcat_id:
        out 0xFB, al
        TOPCAT_RD 0x00
        and al, 0xFC
        cmp al, 0xE0
        ret

; topcat_quiet: EMS and backfill off (0Bh, 0Ch), A0000-FFFFF back to slots and ROM (0Dh-12h = 00, 4-40), 512-640 KB on the board (16h bits 5-4 = 00, 4-41; the
; reserved bits 3 and 1 written 0), SLTPTR by the map in use. All registers but AX and the flags kept.
topcat_quiet:
        call topcat_id
        jne .x
        mov ax, 0x000B
.z:     out 0xEC, al
        xchg al, ah
        out 0xED, al
        xchg al, ah
        inc ax
        cmp al, 0x13
        jb .z
        TOPCAT_RD 0x16
        and al, 0xC5
        out 0xED, al
        call topcat_slot
.x:     ret

; topcat_slot: SLTPTR (02h, 4-25): addresses from the end of on-board memory go to the slots. All registers but AX and the flags kept.
topcat_slot:
        push bx
        TOPCAT_RD 0x03
        and al, 0x1F
        mov bx, .end
        cs xlatb
        mov ah, al
        mov al, 0x02
        out 0xEC, al
        mov al, ah
        out 0xED, al
        pop bx
        ret
; the end in 64 KB units for map codes 00h-1Fh (Table 1, 4-13). 16 MB and more: FFh, no slot memory; the CPU reaches 16 MB less the ROM at FE0000h (4-25). Codes the
; table does not list: FFh, the power-on value.
.end:   db 0x08, 0x10, 0x18, 0x20, 0x20, 0x28, 0x30, 0x40, 0x48, 0x50, 0x60, 0x80, 0x80, 0x88, 0x90, 0xA0
        db 0xC0, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x26, 0x16

; topcat_size: cold start only. The chip does not say what is fitted, so each bank is asked. Map 0Ch is one bank of 4M parts at address 0 (4-13), and RAMMOV (04h) decides
; which socket that bank is (Table 2, 4-14): codes 0, 4, 1, 0Bh put logical bank 0 on physical bank 0, 1, 2, 3. Smaller parts lack MA10, or MA10 and MA9, so two addresses that differ only
; on such a pin are one cell. In map 0Ch the column half of MA9 is A10 and that of MA10 is A11 (Table 6, 4-18, no interleave). Then the first row of .tab that some RAMMOV
; code can serve is taken; the part in each socket must be exactly the one the map wants.
;   Page mode is off while the sockets are switched, so that every access starts with a new row strobe; the value found comes back at the end (RAMSET 05h, 4-15).
;   The power-on interleave is on address bit 1 (4-15): with two like banks the stack would be torn apart. Interleave on bit 10 is chosen instead. Then 0000-03FF is in logical bank 0,
;   on the same pins in every map (Tables 4-6, 4-16 to 4-18: A1-A9 are columns, the rest is 0). When logical bank 0 becomes another socket, 0200-03FF is carried
;   over word by word through a register. 0580-058F (POST's notes) has bit 10 set, so those 16 bytes ride on the stack.
;   While the sockets are asked there is no stack: registers only.
; Nothing is done unless the chip still has the power-on map: a map in use was set by an earlier pass and only the hardware reset takes it away (4-35).
; Memory above 16 MB is reachable through EMS only (4-16), so the larger maps 12h-17h are not chosen.
; Every register and the flags kept.
%macro TOPCAT_AT 1              ; AL = value: write the register. Changes AX
        mov ah, al
        mov al, %1
        out 0xEC, al
        mov al, ah
        out 0xED, al
%endmacro
%macro TOPCAT_BANK 2            ; RAMMOV code, shift: the socket's part goes into BL
        mov al, 0xF0 | (%1)     ; bits 7-4 read 1 and are to be written 1 (4-42)
        mov si, %%r
        jmp topcat_size.type
%%r:    shl cl, %2
        or bl, cl
%endmacro
topcat_size:
        pushf
        pusha
        push ds
        push es
        cli
        call topcat_id
        jne .x
        TOPCAT_RD 0x04
        test al, 0x0F
        jnz .x
        TOPCAT_RD 0x03
        test al, 0x1F
        jnz .x
        and al, 0x80            ; the E0000 ROM bit (4-39) as it is
        or al, 0x60             ; bits 6-5 read 1 (4-42)
        mov dh, al
        TOPCAT_RD 0x05
        mov dl, al
        xor ax, ax
        mov ds, ax
        mov cx, 8
        mov bx, 0x580
.sv:    push word [bx]
        inc bx
        inc bx
        loop .sv
        mov al, dl
        and al, 0xF3            ; page mode off
        or al, 0x03             ; interleave on bit 10
        TOPCAT_AT 0x05
        mov al, dh
        or al, 0x0C
        TOPCAT_AT 0x03
        xor bx, bx              ; BL = the parts, two bits a socket, socket 0 lowest: 0 none, 1 256K, 2 1M, 3 4M
        TOPCAT_BANK 0x04, 2
        TOPCAT_BANK 0x01, 4
        TOPCAT_BANK 0x0B, 6
        TOPCAT_BANK 0x00, 0     ; last: socket 0 is back at address 0, and the stack with it

        mov si, .tab
.row:   xor di, di
.pm:    mov al, [cs:di + .mv]   ; for sockets 0 to 3: is the part in it the one its logical bank wants?
        mov ah, bl
        mov bp, 4
.c:     mov cl, al
        and cl, 3
        add cl, cl
        mov ch, [cs:si + 1]
        shr ch, cl
        and ch, 3
        jz .ok                  ; that logical bank is not used
        mov cl, ah
        and cl, 3
        cmp ch, cl
        jne .no
.ok:    shr al, 2
        shr ah, 2
        dec bp
        jnz .c
        jmp short .take
.no:    inc di
        cmp di, 16
        jb .pm
        add si, 2
        jmp short .row          ; the last row wants nothing and always fits

.take:  mov bl, [cs:si]
        or bl, dh               ; BL = RAMMAP
        mov cx, di
        or cl, 0xF0             ; CL = RAMMOV
        mov si, 0x200           ; from here to .new no stack
.cp:    mov al, 0xF0
        TOPCAT_AT 0x04
        mov di, [si]
        mov al, cl
        TOPCAT_AT 0x04
        mov [si], di
        inc si
        inc si
        cmp si, 0x400
        jb .cp
        mov al, bl
        TOPCAT_AT 0x03
        mov al, dl
        or al, 0x13
        TOPCAT_AT 0x05
        mov ax, [0x6000]        ; page mode is on again: one access to another row before the stack is used
.new:   call topcat_slot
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

; .type: AL = RAMMOV, SI = where to go on. CX = the part. No stack, no other RAM. The write to 6000h and up (another row) leaves a different word on the data lines, so an
; empty socket cannot answer with what was just written.
.type:  TOPCAT_AT 0x04
        xor cx, cx
        mov word [0x2000], 0x5A31
        mov word [0x6000], 0xA5CE
        cmp word [0x2000], 0x5A31
        jne .t                  ; nothing there
        inc cx
        mov word [0x2400], 0x3C69
        mov word [0x6400], 0xC396
        cmp word [0x2400], 0x3C69
        jne .t
        cmp word [0x2000], 0x5A31
        jne .t                  ; no MA9: 256K
        inc cx
        mov word [0x2800], 0x9617
        mov word [0x6800], 0x69E8
        cmp word [0x2800], 0x9617
        jne .t
        cmp word [0x2000], 0x5A31
        jne .t                  ; no MA10: 1M
        inc cx
.t:     jmp si

; Table 2 (4-14), RAMMOV codes 0 to 0Fh: which logical bank sockets 3, 2, 1, 0 are, two bits each.
%define MV(a, b, c, d) (a) << 6 | (b) << 4 | (c) << 2 | (d)
.mv:    db MV(3,2,1,0), MV(3,0,2,1), MV(3,1,2,0), MV(3,0,1,2), MV(3,1,0,2), MV(2,3,0,1), MV(2,1,0,3), MV(2,0,1,3)
        db MV(1,3,2,0), MV(1,2,3,0), MV(1,0,2,3), MV(0,3,2,1), MV(0,2,3,1), MV(0,2,1,3), MV(0,1,3,2), MV(0,1,2,3)
; Table 1 (4-13), largest first: map code; the part each logical bank must have, as in BL. 1Eh and 1Fh show the 384 KB above 640 KB as extended memory.
.tab:   db 0x11, 0x0F           ; 16 MB    4M 4M
        db 0x10, 0x3A           ; 12 MB    1M 1M 4M
        db 0x0F, 0x0E           ; 10 MB    1M 4M
        db 0x0E, 0x35           ; 9 MB     256K 256K 4M
        db 0x0D, 0x0D           ; 8.5 MB   256K 4M
        db 0x0C, 0x03           ; 8 MB     4M
        db 0x0B, 0xAA           ; 8 MB     1M 1M 1M 1M
        db 0x0A, 0x2A           ; 6 MB     1M 1M 1M
        db 0x09, 0xA5           ; 5 MB     256K 256K 1M 1M
        db 0x08, 0x1A           ; 4.5 MB   1M 1M 256K
        db 0x07, 0x0A           ; 4 MB     1M 1M
        db 0x06, 0x25           ; 3 MB     256K 256K 1M
        db 0x05, 0x09           ; 2.5 MB   256K 1M
        db 0x1E, 0x02           ; 2 MB     1M
        db 0x03, 0x55           ; 2 MB     256K 256K 256K 256K
        db 0x02, 0x15           ; 1.5 MB   256K 256K 256K
        db 0x1F, 0x05           ; 1 MB     256K 256K
        db 0x00, 0x00           ; 512 KB   256K, and the power-on map when nothing fits

; topcat_report: DS = CS. One line: version, RAMMAP code and RAMMOV code as the chip gives them back. Uses AX, SI.
topcat_report:
        mov si, s_topcat
        call puts
        TOPCAT_RD 0x00
        call print_hex
        mov si, s_topcatm
        call puts
        TOPCAT_RD 0x03
        and al, 0x1F
        call print_hex
        mov si, s_topcatb
        call puts
        TOPCAT_RD 0x04
        and al, 0x0F
        call print_hex
        mov si, s_crlf
        jmp puts
s_topcat: db 'Chipset: VLSI TOPCAT (untested), version ', 0
s_topcatm: db ', memory map ', 0
s_topcatb: db ', bank order ', 0
