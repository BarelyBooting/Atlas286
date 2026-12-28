; SPDX-License-Identifier: MIT
; C&T SCAT (82C235) bring-up, written from the C&T 82C235 data book, revision 1.1, October 30, 1989 (page numbers below). Atlas's own code.
; Left at the power-on value because the right value depends on the board, not on the chip: 01h DMA timing (p. 64), 41h bus clock and refresh pulse (p. 65),
; 44h which peripherals sit on the XD bus (p. 66), 46h processor clock and parity (p. 68). 47h must not be written (p. 68).

; chipset_init: every value below is the chip's own power-on value, written in case something other than a power-on led here. POST calls it with data in RAM too
; (probe_resume, mt_resume), so it never writes the layout in 4Dh; that is scat_size's. Clobbers AX.
chipset_init:
        SCAT_RD 0x40            ; only on an 82C235 (version register, p. 65), as in scat_size: on a PB686 (TI TACT82000) these writes hung POST at the start of the
        test al, 0xF0           ; extended memory test, 2026-12-24; without them the same image booted DOS
        jnz .no
        SCAT 0x48, 0xC0         ; ROM select for F0000-FFFFF only (p. 69, the power-on value); first, so the ROM is there when shadow RAM goes off
        SCAT 0x4A, 0x00         ; no shadow RAM (pp. 71-73)
        SCAT 0x4B, 0x00
        SCAT 0x4C, 0x00
        SCAT 0x49, 0x00         ; nothing write-protected (p. 70)
        SCAT 0x4E, 0x00         ; RAS lines not encoded, 256-640 KB on the local bus, no upper boundary (p. 75)
        SCAT 0x4F, 0x00         ; EMS off, its ports off (p. 76)
.no:    ret

; scat_quiet: chipset_init does not run on a warm start, so what a program may have left on is switched off here. The values are the chip's power-on values, page numbers
; as in chipset_init. The 32 EMS page registers go back to "not EMS" too (p. 42); otherwise an EMS driver that switches mapping on again (4Fh bit 7) would get the pages
; of the driver before it. Only on an 82C235 (version register 40h, p. 65, as in scat_size): another chip may have something else at 208h. RAM above 256 KB must not be in
; use yet. The ROM select goes on before the shadow RAM goes off, because this code runs there; the book does not say what the chip does while both are on. All registers
; but AX and the flags kept.
; A20: a program may have opened it with port 92h bit 1 (p. 78), and that outlasts a warm start. The book says only that this bit and the keyboard controller's gate are
; "combined internally" (p. 38). So the keyboard controller closes its gate first, and only if addresses at 1 MB still do not wrap is port 92h written: 0, which clears bit 1,
; the reserved bits 7-2, and bit 0, whose change from 0 to 1 resets the CPU (p. 78).
scat_quiet:
        SCAT_RD 0x40
        test al, 0xF0
        jnz .off
        push cx
        push dx
        SCAT 0x48, 0xC0         ; ROM select for F0000-FFFFF only
        SCAT 0x4A, 0x00         ; no shadow RAM
        SCAT 0x4B, 0x00
        SCAT 0x4C, 0x00
        SCAT 0x49, 0x00         ; nothing write-protected
        SCAT 0x4E, 0x00         ; 256-640 KB on the local bus
        SCAT 0x4F, 0x40         ; mapping off, the page registers at 208h-20Ah (p. 76)
        mov cx, 32
.p:     mov dx, 0x20A
        mov al, cl
        dec al                  ; index 31 to 0, no auto-increment (p. 42)
        out dx, al
        mov dx, 0x209
        xor al, al
        out dx, al
        loop scat_quiet.p
        SCAT 0x4F, 0x00         ; the ports off
        xor al, al
        call kbc_a20            ; uses AX, CX
        call a20_test           ; IF = 0 here; uses AX, DX
        test al, al
        jz .shut
        xor al, al
        out 0x92, al
.shut:  pop dx
        pop cx
.off:   ret

; scat_size: cold start only. The chip cannot say what is fitted (p. 74 gives layouts, no status), so the banks are measured through one 16 KB EMS window at
; 4000:0000, which reaches any address in real mode (pp. 41, 42). Bank 0 is at address 0 in every layout, so POST's stack and scratch stay where they are; the
; cells written are at 1000h of a page, which nothing uses this early. Parity and channel checks are off here (post.asm, port 61h) and NMI is masked.
;   1. Layout 1011, four 2 MB banks: A19 and A20 reach the DRAM only as MA9 (Table 1.5, p. 40), a pin that 256K parts do not have. If A19 and A20 make no
;      difference in bank 0, the banks are 512 KB.
;   2. 2 MB banks: count full banks from bank 0 up. Layouts 1000 to 1011.
;   3. 512 KB banks, layout 0110: count full banks from bank 0 up: 0001, 0011 (640 KB low and 384 KB extended), 0101, 0110. If only bank 0 is full and bank 1
;      holds 128 KB: 0010.
; Not found: more than four banks (layouts 0111 and 1100-1111 need an external decoder, pp. 40, 41, 74). A bank of the wrong size ends the count.
; Every register and the flags preserved.
SCAT_WAIT equ 0x10              ; 4Dh bits 6-4 = 001: one wait state, the power-on value (p. 74)
scat_size:
        pushf
        pusha
        push es
        cld
        SCAT_RD 0x40            ; version (p. 65): bits 7-4 are 0 on an 82C235. For another family, or no chip (FFh), leave the memory as it powered up
        test al, 0xF0
        jnz .x
        push word 0x4000
        pop es
        SCAT 0x4F, 0x40         ; the EMS page registers at 208h-20Ah
        mov dx, 0x20A
        xor al, al              ; page register pair 0 = the window at 40000h (p. 42)
        out dx, al
        xor bx, bx
        call .map               ; the window has an address before the mapping goes on
        SCAT 0x4F, 0xC0         ; EMS mapping on
        SCAT 0x4D, SCAT_WAIT | 0x0B
        xor bx, bx              ; step 1: bank 0; pages 0, 20h (A19), 40h (A20)
        mov cx, 0x20
        call .three
        jc .small
        mov si, 1               ; step 2
.b2:    add bx, 0x80            ; the next 2 MB
        call .three
        jc .b2x
        inc si
        cmp si, 4
        jb .b2
.b2x:   mov ax, si
        add al, 7               ; 1 to 4 banks: 1000 to 1011
        jmp short .set
.small: SCAT 0x4D, SCAT_WAIT | 0x06
        mov cx, 0x08            ; step 3: pages 0, 8 (A17), 10h (A18)
        xor si, si
        xor bx, bx
.b5:    call .three
        jc .b5x
        inc si
        add bx, 0x20            ; the next 512 KB
        cmp si, 4
        jb .b5
.b5x:   mov al, [cs:si + .code]
        cmp si, 1
        jne .set
        mov cx, 2               ; bank 1 is not 512 KB: 128 KB? Pages 20h, 22h (A15), 24h (A16)
        call .three
        jc .one
        mov al, 2
        jmp short .set
.one:   mov al, 1
.set:   or al, SCAT_WAIT
        mov ah, al
        mov al, 0x4D            ; the layout is in AH: the SCAT macro with a value found at run time
        out 0x22, al
        xchg al, ah
        out 0x23, al
        mov dx, 0x209           ; page register pair 0 back to "not EMS" (p. 42), then EMS off
        xor al, al
        out dx, al
        SCAT 0x4F, 0x00
.x:     pop es
        popa
        POPF_I
        ret
.code:  db 1, 1, 3, 5, 6        ; full 512 KB banks -> layout (0: bank 0 failed; keep the power-on layout and let POST's own RAM checks speak)

; .map: BX = address bits 23-14 of what the window shows. Clobbers AL, DX.
.map:   mov dx, 0x208
        mov al, bl
        out dx, al
        mov dx, 0x209
        mov al, bh
        and al, 3
        or al, 0x80
        out dx, al
        ret

; .three: are pages BX, BX + CX and BX + 2 CX three different pieces of RAM? CF clear = yes. All three are written before any is read, twice, the second time
; with the complement, so aliases, empty banks and a bus that keeps its last value all fail. BX, CX, SI, ES kept; AX, DX, DI, BP clobbered.
.three: xor bp, bp
.t1:    mov di, 0x5A31
        call .walk_w
        mov di, 0x5A31
        call .walk_r
        jc .tx
        not bp
        test bp, bp
        jnz .t1                 ; CF clear from TEST when it falls through
.tx:    ret
.walk_w:
        push bx
        call .w
        add bx, cx
        call .w
        add bx, cx
        call .w
        pop bx
        ret
.w:     call .map
        mov ax, di
        xor ax, bp
        mov [es:0x1000], ax
        add di, 0x1111
        ret
.walk_r:
        push bx
        call .r
        jc .rx
        add bx, cx
        call .r
        jc .rx
        add bx, cx
        call .r
.rx:    pop bx
        ret
.r:     call .map
        mov ax, di
        xor ax, bp
        add di, 0x1111
        cmp [es:0x1000], ax
        clc
        je .ry
        stc
.ry:    ret

; scat_report: DS = CS. One line: revision (40h) and layout (4Dh bits 3-0) as the chip gives them back. Uses AX, SI.
scat_report:
        mov si, s_scat
        call puts
        SCAT_RD 0x40
        call print_hex
        mov si, s_scatl
        call puts
        SCAT_RD 0x4D
        and al, 0x0F
        call print_hex
        mov si, s_crlf
        jmp puts
s_scat: db 'Chipset: C&T SCAT, revision ', 0
s_scatl: db ', memory layout ', 0
