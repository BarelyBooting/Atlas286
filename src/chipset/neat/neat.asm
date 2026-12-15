; SPDX-License-Identifier: MIT
; C&T NEAT (CS8221) bring-up, kb/chipsets/neat-cs8221/bring-up.md steps 1-9. M1: 640 KB, no shadow, no EMS.
; The NEAT index/value macro lives in src/chipset/neat/ops.inc (M16 K0a), included by the board before any code.

; chipset_init runs on every cold POST (post.asm .cold), again in probe_resume after the ext_probe 8042 reset (so twice on a cold boot that probes),
; and in memtest.asm mt_resume after each memtest protected-mode return. Clobbers AX, BX, DI and flags; keeps ES; calls cmos_rd.
; (Corrected 2026-10-19, M16 K0a. Superseded text: "cold start only; clobbers AX".)
chipset_init:
        NEAT 0x01, 0xC0         ; step 4: 82C206 wait states (not modelled in 86Box, harmless)
        NEAT 0x60, 0x00         ; step 5: conservative AT-bus timing
        NEAT 0x61, 0x45
        NEAT 0x62, 0x3C
        NEAT 0x66, 0x80         ; step 6: 512-640 KB is local RAM
        NEAT 0x65, 0x0E         ; step 7: shadow/ROM map to reset state
        NEAT 0x67, 0x00
        NEAT 0x68, 0x00
        NEAT 0x69, 0x00
        NEAT 0x6A, 0xE0         ; M4 step 8: widest geometry (DB Table 2.1 row 14, 1M x4 = 8 MB) so extended RAM is
        NEAT 0x6C, 0xE0         ; mapped; ext_probe then finds the real top.
        mov al, 0x31            ; CMOS ext = 384 KB (30h/31h = 80h/01h) means the 1 MB relocation case: keep it on
        call cmos_rd
        cmp al, 1
        mov ah, 0x23
        jne .r
        mov al, 0x30
        call cmos_rd
        cmp al, 0x80
        jne .r
        mov ah, 0x63
.r:     mov al, 0x6B
        out 0x22, al
        jmp short $+2
        mov al, ah
        out 0x23, al
        jmp short $+2
        NEAT 0x6D, 0x40         ; step 9
        NEAT 0x6E, 0x00
        NEAT 0x6F, 0x04
        push es                 ; M4: read-back of 6Ah, 6Bh, 6Ch kept at 0000:0600 for the POST line
        xor ax, ax
        mov es, ax
        mov di, 0x600
        mov bx, 0x6A
.rb:    mov al, bl
        out 0x22, al
        jmp short $+2
        in al, 0x23
        jmp short $+2
        mov [es:di], al
        inc di
        inc bl
        cmp bl, 0x6D
        jb .rb
        pop es
        ret
