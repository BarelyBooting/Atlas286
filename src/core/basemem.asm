; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M19: the private block below a base memory of less than 640 KB. Atlas's own code.
; Assembled only with M19_BASEMEM (priv.inc: the board's ATLAS_BASE_LOCATE and not -DM19_NO_5170MEM); every other build gets no byte from this file.
;
; The top of base memory is one of seven 64 KB steps, 256 to 640 KB. POST writes code c = (top - 192) / 64 (1 to 7) into CMOS 3Bh bits 6-4 on every boot
; (top_put); code 0 means not written. The block is the last KB below the top, at segment (192 + 64c - 1) * 64 = 2FC0h + 1000h * c.
; Readers (priv_loc) check the code AND the block's own header ('ATLP' and its complement, written by priv_create): with 3 bits, 7 of the 8 values are legal,
; so a corrupted value can still be legal. A bad code or header gives the zero block in ROM below: writes to it vanish, reads give 0 (idle, off, empty), so
; a corrupt CMOS can never make the BIOS write into memory DOS owns.
; F-5170-PRIVLOC: after top_put, POST reads the code back from CMOS once (priv_home) and keeps it in the RAM home 40:PRIV_HOME; from then on
; priv_loc reads the home, not CMOS, with the same checks, so no block access touches port 70h/71h at run time.
%ifdef M19_BASEMEM

; priv_loc: AX = the private block's segment (or the zero block's); every other register and the flags preserved.
; F-5170-PRIVLOC (provisional name, 2026-11-07): the code comes from the RAM home 40:PRIV_HOME (priv.inc), where POST's priv_home put the
; CMOS bits it read once. No port is touched, so an interrupt that reaches the block leaves a program's CMOS index and NMI mask as they were (port 70h cannot
; be read back on an AT). The validation stays: a byte with a bit outside 6-4, code 0, or no header at the segment gives the zero block.
; -DM19_NO_PRIVLOC builds the locator of before: CMOS 3Bh on every access, with the NMI convention of cmos_rd + nmi_rest (the read masks NMI; NMI is unmasked
; again only if POST is over, the block's NMI_FLG = 1; on the zero block NMI stays masked until the next CMOS read that finds the real block).
priv_loc:
%ifndef M19_NO_PRIVLOC
        pushf
        push ds
        push word 0x40
        pop ds
        mov al, [PRIV_HOME]
%ifndef BUG_M19_NOVALIDATE      ; RED fixture: the home's bits trusted alone (no junk-bit test, no header: a legal but wrong code is followed into DOS memory)
        test al, 0x8F           ; a bit outside 6-4: not a code POST wrote
        jnz .fb
%endif
        and al, 0x70            ; bits 6-4: the code, still shifted left by 4
        jz .fb                  ; 0: not written this boot
        mov ah, al
        xor al, al              ; AX = code * 1000h
        add ax, 0x2FC0          ; the block of a top of 192 + 64 * code KB
        mov ds, ax
%ifndef BUG_M19_NOVALIDATE
        cmp word [0], PRIV_SIG_LO
        jne .fb
        cmp word [2], PRIV_SIG_HI
        jne .fb
        cmp word [4], ~PRIV_SIG_LO & 0xFFFF
        jne .fb
        cmp word [6], ~PRIV_SIG_HI & 0xFFFF
        jne .fb
%endif
%ifdef BUG_M19_PRIVLOC_IRQ70    ; RED fixture: every block access writes port 70h again (RTC index 0Dh, NMI open), as the CMOS locator did after POST
        push ax
        mov al, 0x0D
        out 0x70, al
        pop ax
%endif
.x:     pop ds
        popf
        ret
.fb:    mov ax, 0xF000 + ((priv_null - $$) >> 4)
        jmp short .x
%else
        pushf
        cli
        push ds
        mov al, 0xBB            ; CMOS 3Bh, NMI masked (index bit 7)
        out 0x70, al
        jmp short $+2
        in al, 0x71
        and al, 0x70            ; bits 6-4: the code, still shifted left by 4
        jz .fb                  ; 0: not written
        mov ah, al
        xor al, al              ; AX = code * 1000h
        add ax, 0x2FC0          ; the block of a top of 192 + 64 * code KB
        mov ds, ax
%ifndef BUG_M19_NOVALIDATE      ; RED fixture: the 3 bits trusted alone (a legal but wrong code is followed into DOS memory)
        cmp word [0], PRIV_SIG_LO
        jne .fb
        cmp word [2], PRIV_SIG_HI
        jne .fb
        cmp word [4], ~PRIV_SIG_LO & 0xFFFF
        jne .fb
        cmp word [6], ~PRIV_SIG_HI & 0xFFFF
        jne .fb
%endif
        cmp byte [NMI_FLG], 1
%ifdef BUG_M19_NMI_KEEPMASK          ; RED fixture: NMI left masked after every block access
        jmp short .x
%endif
        jne .x
        push ax
        mov al, 0x0D            ; POST is over: NMI back on, RTC index at 0Dh (as nmi_rest)
        out 0x70, al
        pop ax
.x:     pop ds
        popf
        ret
.fb:    mov ax, 0xF000 + ((priv_null - $$) >> 4)
        jmp short .x
%endif

priv_ds:                        ; DS = the private block (priv_loc); flags and every other register preserved
        push ax
        call priv_loc
        mov ds, ax
        pop ax
        ret

; top_put (POST, NMI masked): AX = the top of base memory in KB (256 to 640, a 64 KB step). CMOS 3Bh bits 6-4 = the code; the other bits of 3Bh kept.
; The Atlas range checksum (3Eh/3Fh over 38h-3Dh) is recomputed only if the range was valid before (signature A2h/A3h and the stored sum right): an invalid
; range stays invalid, so cmos_post still resets it (and the reset keeps bits 6-4: cmos.asm). Every register and the flags preserved.
top_put:
        pushf
        pusha
        sub ax, 192
        mov cl, 6
        shr ax, cl              ; AL = code
        mov cl, 4
        shl al, cl
        mov bl, al              ; BL = code << 4
        xor si, si              ; SI = sum of 38h-3Dh as they are now
        mov ah, 0x38
.s:     mov al, ah
        or al, 0x80
        out 0x70, al
        jmp short $+2
        in al, 0x71
        cmp ah, 0x38
        jne .a
        mov dh, al              ; DH = the range signature
.a:     cmp ah, 0x3B
        jne .b
        mov dl, al              ; DL = 3Bh as it was
.b:     xor ch, ch
        mov cl, al
        add si, cx
        inc ah
        cmp ah, 0x3E
        jb .s
        mov al, 0xBE
        out 0x70, al
        jmp short $+2
        in al, 0x71
        mov ch, al
        mov al, 0xBF
        out 0x70, al
        jmp short $+2
        in al, 0x71
        mov cl, al              ; CX = the stored sum (3Eh high, 3Fh low)
        mov al, dl
        and al, 0x8F
        or al, bl
        mov bh, al              ; BH = the new 3Bh
        mov al, 0x3B
        mov ah, bh
        call cmos_wr
        cmp dh, 0xA2
        je .v
        cmp dh, 0xA3
        jne .x
.v:     cmp cx, si
        jne .x
        xor ax, ax
        mov al, dl
        sub si, ax
        mov al, bh
        add si, ax              ; SI = the sum with the new 3Bh
        mov cx, si
        mov al, 0x3E
        mov ah, ch
        call cmos_wr
        mov al, 0x3F
        mov ah, cl
        call cmos_wr
.x:     popa
        popf
        ret

%ifndef M19_NO_PRIVLOC
; priv_home (POST only, right after top_put; F-5170-PRIVLOC): CMOS 3Bh bits 6-4 read ONCE and kept in the RAM home 40:PRIV_HOME, where priv_loc and PSEG_DS_NS
; read them for the rest of the boot. The read masks NMI (index bit 7), as priv_loc's did; POST runs with NMI masked. A base below 256 KB never calls it, so the
; home stays 0 from the BDA clear and every access finds the zero block. Every register and the flags preserved.
priv_home:
        pushf
        push ax
        push ds
        mov al, 0xBB            ; CMOS 3Bh, NMI masked
        out 0x70, al
        jmp short $+2
        in al, 0x71
        and al, 0x70            ; the code, at bits 6-4
        push word 0x40
        pop ds
        mov [PRIV_HOME], al
        pop ds
        pop ax
        popf
        ret
%endif

        align 16, db 0
priv_null:                      ; the fallback block: 1 KB of zeros in ROM (no 'ATLP' header, so nothing takes it for a live block)
        times 0x400 db 0
%endif
