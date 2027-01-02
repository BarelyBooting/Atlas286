; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M19: the private block below a base memory of less than 640 KB. Atlas's own code.
; Assembled only with M19_BASEMEM (priv.inc: the board's ATLAS_BASE_LOCATE and not -DM19_NO_5170MEM); every other build gets no byte from this file.
;
; The top of base memory is one of seven 64 KB steps, 256 to 640 KB. POST writes code c = (top - 192) / 64 (1 to 7) into CMOS 3Bh bits 6-4 on every boot
; (top_put); code 0 means not written. The block is the last KB below the top, at segment (192 + 64c - 1) * 64 = 2FC0h + 1000h * c.
; Readers (priv_loc) check the code AND the block's own header ('ATLP' and its complement, written by priv_create): with 3 bits, 7 of the 8 values are legal,
; so a corrupted value can still be legal. A bad code or header gives the zero block in ROM below: writes to it vanish, reads give 0 (idle, off, empty), so
; a corrupt CMOS can never make the BIOS write into memory DOS owns.
; F-5170-PRIVLOC: POST keeps the code in the RAM home 40:PRIV_HOME (priv_home); from then on priv_loc reads the home, not CMOS, with the same checks, so no
; block access touches port 70h/71h at run time. F-5170-HOMEDIRECT (2026-12-21): priv_home takes the code from the top POST sized, not from a CMOS read-back,
; so finding the block no longer depends on CMOS holding a value (superseded: "POST reads the code back from CMOS once").
%ifdef M19_BASEMEM

; priv_loc: AX = the private block's segment (or the zero block's); every other register and the flags preserved.
; F-5170-PRIVLOC (provisional name, 2026-11-07): the code comes from the RAM home 40:PRIV_HOME (priv.inc), where POST's priv_home put the
; code of the top it sized. No port is touched, so an interrupt that reaches the block leaves a program's CMOS index and NMI mask as they were (port 70h cannot
; be read back on an AT). The validation stays: a byte with a bit outside 6-4, code 0, or no header at the segment gives the zero block.
; -DM19_NO_PRIVLOC builds the locator of before: CMOS 3Bh on every access, with the NMI convention of cmos_rd + nmi_rest (the read masks NMI; NMI is unmasked
; again only if POST is over, the block's NMI_FLG = 1; on the zero block NMI stays masked until the next CMOS read that finds the real block).
priv_loc:
%ifndef M19_NO_PRIVLOC
        pushf
        push ds
%ifdef M19_PACK
        push bx
        mov bx, .r
.find:                          ; the lookup alone, without a stack: BX = where to go on. AX = the segment; DS and the flags change. The resume path comes
        mov ax, 0x40            ; in here (PSEG_DS_NS, priv.inc)
        mov ds, ax
%else
        push word 0x40
        pop ds
%endif
        mov al, [PRIV_HOME]
%ifndef BUG_M19_NOVALIDATE      ; RED fixture: the home's bits trusted alone (no junk-bit test, no header: a legal but wrong code is followed into DOS memory)
        test al, HOME_JUNK      ; a bit outside 6-4 (and the hint, bit 0): not a code POST wrote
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
%ifdef M19_PACK
        jmp bx
.fb:    mov ax, 0xF000 + ((priv_null - $$) >> 4)
        jmp bx
.r:     pop bx
%endif
%ifdef BUG_M19_PRIVLOC_IRQ70    ; RED fixture: every block access writes port 70h again (RTC index 0Dh, NMI open), as the CMOS locator did after POST
        push ax
        mov al, 0x0D
        out 0x70, al
        pop ax
%endif
.x:     pop ds
        POPF_I
        ret
%ifndef M19_PACK
.fb:    mov ax, 0xF000 + ((priv_null - $$) >> 4)
        jmp short .x
%endif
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
        POPF_I
        ret
.fb:    mov ax, 0xF000 + ((priv_null - $$) >> 4)
        jmp short .x
%endif

%ifdef M19_PVCALL
; priv_pv: what PV and ATP call (priv.inc) instead of `push ds / call priv_ds`: DS = the private block, and the caller's DS left on the stack for the `pop ds`
; that follows. The return address is moved down a word to make the room. MOV leaves the flags alone and priv_loc keeps them, so they and all else are kept.
priv_pv:
        push ax
        push ax                 ; room: the return address goes here
        push bp
        mov bp, sp              ; [bp+2] = AX, [bp+4] = the room, [bp+6] = the return address
        mov ax, [bp + 6]
        mov [bp + 4], ax
        mov [bp + 6], ds
        call priv_loc
        mov ds, ax
        pop bp
        pop ax
        ret
%endif

priv_ds:                        ; DS = the private block (priv_loc); flags and every other register preserved
        push ax
        call priv_loc
        mov ds, ax
        pop ax
        ret

; top_put (POST, NMI masked; only with M19_TOPCODE, priv.inc): AX = the top of base memory in KB (256 to 640, a 64 KB step). CMOS 3Bh bits 6-4 = the code; the other bits of 3Bh kept.
; In this build nothing reads those bits back to find the block (priv_home); only the -DM19_NO_PRIVLOC locator does.
; The Atlas range checksum (3Eh/3Fh over 38h-3Dh) is recomputed only if the range was valid before (signature A2h/A3h and the stored sum right): an invalid
; range stays invalid, so cmos_post still resets it (and the reset keeps bits 6-4: cmos.asm). Every register and the flags preserved.
%ifdef M19_TOPCODE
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
%ifndef BUG_M20_TOPPUT_BLIND    ; RED fixture: the sum is made for the value sent, as before 2026-12-21
        mov al, 0xBB            ; F-5170-HOMEDIRECT (2026-12-21): 3Bh as the chip gives it back now. The sum below is made for what CMOS really holds:
        out 0x70, al            ; until then a cell that did not take the code left the Atlas range with a sum for a value that was not there, POST
        jmp short $+2           ; found the range invalid and loaded the defaults, on every boot, whatever Setup had saved
        in al, 0x71
        mov bh, al
%endif
%ifdef SET97_ON
        and dh, S97_SIG | 1     ; 0.96: bits 4-3 are settings
%endif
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
        POPF_I
        ret
%endif

%ifndef M19_NO_PRIVLOC
; priv_home (POST only, right after top_put; F-5170-PRIVLOC): AX = the top POST just sized (256 to 640 KB, a 64 KB step). Its code, at bits 6-4, goes into
; the RAM home 40:PRIV_HOME, where priv_loc and PSEG_DS_NS read it for the rest of the boot. F-5170-HOMEDIRECT (2026-12-21): the code is computed from
; the sized top, not read back from CMOS. Until then it was CMOS 3Bh bits 6-4 as read back after top_put, so a CMOS cell that did not return what POST had
; just written (a stuck bit, a chip that takes no writes) gave a wrong or zero code and a board with good RAM halted at the RAM-SM check. Nothing in this
; build reads CMOS 3Bh bits 6-4 any more; top_put still writes them (the -DM19_NO_PRIVLOC locator reads them). No port is touched here. A base below
; 256 KB never calls it, so the home stays 0 from the BDA clear and every access finds the zero block. Every register and the flags preserved.
priv_home:
        pushf
        push ax
        push ds
%ifdef BUG_M20_HOME_CMOS        ; RED fixture: the code read back from CMOS, as before F-5170-HOMEDIRECT (tests/test_m20_cmosfault.py)
        mov al, 0xBB            ; CMOS 3Bh, NMI masked
        out 0x70, al
        jmp short $+2
        in al, 0x71
        and al, 0x70            ; the code, at bits 6-4
%else
        sub ax, 192
        shr ax, 2               ; (top - 192) / 64 is the code; * 16 puts it at bits 6-4: 10h (256 KB) to 70h (640 KB)
%endif
        push word 0x40
        pop ds
        mov [PRIV_HOME], al
        pop ds
        pop ax
        POPF_I
        ret
%endif

%ifdef M19_PACK
; base_probe: BP = the KB of base memory found from 0 up, CX = where to stop. AX, DX, SI, DI, DS and ES are used, every probed word is put back. One copy of
; the loop for POST 07h and base_early (BASE_SIZE, src/core/priv.inc). It needs the stack at 0030:0100.
base_probe:
        BASE_SIZE cx
        ret

; base_early (v0.95; POST, as soon as the stack exists, cold and warm): base_floor's check for the boards with ATLAS_BASE_PACKED, and the private block made at
; once, at the top of the memory that answers now. On the PB686 POST stores in it before anything has been sized: the copy of the 8042 output port (its bit 2 is
; the CPU speed line), read once and used by every A20 write, and the speed shadow. Until v0.95 the block was at a fixed address, so those stores simply
; landed. Found through 40:PRIV_HOME, which holds junk at power-on, they would go to the zero block in ROM. Then every A20 call of POST would find no copy and
; ask the 8042 again (kbc_a20), each time with the keyboard off and its bytes thrown away. tests/test_lowmem.py G1 counts the reads: one.
; A warm start finds its old block, header and all, and leaves it alone (MT_SAFE is read from it later). Anything else is made new, so a stale MT_SAFE cannot
; pass for this machine's. POST 07h sizes again after the chipset body and the probe (a NEAT may have more by then), POST 08h writes the home again and
; priv_create makes the final block; until then the 40:13 written here is only priv_create's pointer. Fewer than 256 KB: F6h, as in base_floor.
; Every register is kept.
base_early:
        pusha
        push ds
        push es
%ifdef M19_NO_EARLYBLK
        mov cx, 256
        call base_probe
        cmp bp, 256
        jb .lo
%else
        mov cx, 640
        call base_probe
        cmp bp, 256
        jb .lo
        mov ax, bp
        and ax, 0xFFC0          ; a whole 64 KB step, as POST 08h does
%ifndef M19_NO_PRIVLOC
        call priv_home
%else
        call top_put
%endif
        dec ax
        push word 0x40
        pop ds
        mov [0x13], ax
        call priv_loc
        cmp ah, 0xA0            ; at or above A000h: the zero block in ROM, so there is no header yet
        jb .ok
        call priv_create
.ok:
%endif
        pop es
        pop ds
        popa
        ret
.lo:    mov al, 0xF6
        jmp post_fatal_early
%else
; base_floor (POST, as soon as the stack exists; F-5170-FLOOR, 2026-12-21): are the first 256 KB RAM? 256 KB is the least this board runs on. The probe is
; the one POST's sizing loop uses (two patterns at the first word of each KB, another word driven on the bus before each read-back, and from KB 1 up KB 0
; compared after a write of its complement, so a KB that is KB 0 seen again is not counted), stopped at 256 KB. Every probed word is put back, so a warm
; start keeps its memory. Fewer than 256 KB: checkpoint F6h (RAM-LO) and its beeps through post_fatal_early, and nothing else has happened yet: no CMOS
; write, no protected mode, no IVT or BDA build, no memory fill, no private block (which, that small, would sit on open bus or on the IVT). There is no
; video yet and there will be none: the display and the serial mirror both need the private block. Every register preserved when it returns.
base_floor:
        pusha
        push ds
        push es
        xor bp, bp
        xor dx, dx
        mov es, dx
.k:     mov ds, dx
        mov si, [0]
        mov word [0], 0xA55A
        push bp
        pop bp
        cmp word [0], 0xA55A
        jne .end
        mov word [0], 0x5AA5
        push bp
        pop bp
        cmp word [0], 0x5AA5
        jne .end
        test dx, dx
        jnz .a
        mov di, si              ; KB 0: remember what it held
        jmp short .n
.a:     mov ax, di
        not ax
        mov [0], ax
        cmp [es:0], di          ; KB 0 moved: this KB is KB 0 again (a decoder that ignores the upper address lines)
        jne .end
.n:     mov [0], si
        inc bp
        add dx, 0x40
        cmp bp, 256
        jb .k
.end:   mov [0], si
        cmp bp, 256             ; the pops below leave the flags alone
        pop es
        pop ds
        popa
        jb .lo
        ret
.lo:    mov al, 0xF6
        jmp post_fatal_early
%endif

        align 16, db 0
priv_null:                      ; the fallback block: 1 KB of zeros in ROM (no 'ATLP' header, so nothing takes it for a live block)
%ifdef M19_PACK
        times PRIV_NULLSZ db 0  ; only the fields that exist (priv.inc PRIV_NULLSZ); the rest as below. Reads of 200h-33Fh (nmi_scan) find the zeros of the glyphs
%else
        times 0x200 db 0        ; the fields (priv.inc: all below 200h). Code that gets this block writes them too; where F0000h is RAM that takes writes, they stay
%endif
%ifndef NO_C1_VIDEO
%ifndef NO_C1_1F
c1_1f_empty:                    ; 0.94: the blank INT 1Fh glyphs (int10c1.asm) start at the reserved half, which no code writes on a locator board, and end 512
        times 0x200 db 0        ; bytes behind the block (tests/test_m19_privloc.py J8)
%endif
%endif
        times 0x200 db 0
%endif
