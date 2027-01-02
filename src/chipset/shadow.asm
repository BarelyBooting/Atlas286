; SPDX-License-Identifier: MIT
; 0.95: the switch to shadow RAM (Setup's Chipset page), for boards whose profile defines ATLAS_SHADOW. Included by src/core/entries.asm into a gap of the fixed
; region. What is particular to a chipset is in its ops.inc: SH_IX and SH_DA (its index and data ports), SH_LISTS (the register changes), SH_ROOM (can it?).
;
; When: once per start, after the Setup window and before INT 19h. POST and Setup themselves always run at the chip's own values, so DEL at power-on
; is the way past a setting that does not work, and CS_QUIET has put ROM back and shadow RAM off early in every start, warm ones too.
; What can go wrong, and what then happens:
;   the RAM behind the ROM is missing or bad   every byte is compared, twice; a difference puts the ROM back and the start goes on
;   write protection does not work             the same (the second compare comes after a write that must change nothing)
;   the machine hangs in the switch            CMOS 35h was set to SH_MARK before it and is cleared after it: the next start finds it, stays on ROM and says so.
;                                              Saving in Setup clears it (do_save)
; It overwrites 10000h-2FFFFh and leaves zeros there, as POST's clearing of RAM did (M9d F1).
%ifdef SHADOW_TXT
; the lines it prints stand in a gap of their own (src/core/entries.asm, block shadow_c)
s_sh:   db 'Shadow RAM: ', 0
s_shs:  db 'system BIOS', 0
s_shc:  db ', ', 0
s_shv:  db 'video BIOS', 0
s_shon: db ' on', 0
s_shnp: db ' failed', 0
s_shno: db 'no memory for it', 13, 10, 0
s_shst: db 'off, the last start failed', 13, 10, 0
s_shcm: db 'off, CMOS error', 13, 10, 0
%else
SH_MARK equ 0xC5
SH_BUF  equ 0x1000              ; segments: the 64 KB copy, and the routine that runs while the ROM is away
SH_RUN  equ 0x2000

shadow_post:                    ; keeps every register
        pusha
        push ds
        push es
        cld
        PV test byte [CHIP_F], 0x80
        jnz .out                ; INS was held: nothing in this start
        mov al, 0x3A
        call cmos_rd
        and al, 0xC0            ; bit 7 = system BIOS, bit 6 = video BIOS
        jz .out
        mov bl, al              ; BL = wanted, BH = done
        xor bh, bh
        mov si, s_shno
        SH_ROOM
        jc .say
        mov al, 0x35
        call cmos_rd
        mov si, s_shst
%ifndef BUG_SH_NOMARK           ; RED fixture: the mark of a start that hung is not looked at
        cmp al, SH_MARK
        je .say
%endif
        mov ax, SH_MARK << 8 | 0x35
        call cmos_wr
        mov al, 0x35
        call cmos_rd
        mov si, s_shcm
        cmp al, SH_MARK
        jne .say
        cli
        test bl, bl
        jns .v
        mov si, sh_sys
        mov dx, 0xF000
        mov cx, 0x8000
        call sh_copy
        jc .v
        call sh_bm              ; a CPU reset, as INT 15h AH=87h makes one for every caller: does the BIOS come back from it?
        mov si, sh_sys + 2 * SH_LEN
        jc .rom
        or bh, 0x80
        jmp short .v
.rom:   call sh_list            ; ROM again: the same bytes, so it can be done from here
.v:     test bl, 0x40
        jz .d
        call sh_vid
        jc .d
        or bh, 0x40
.d:     mov cx, SH_BUF          ; zeros again in the RAM used
        call sh_zero            ; (it leaves CX = 0)
        mov ch, SH_RUN >> 8
        call sh_zero
        mov ax, 0x0035
        call cmos_wr
        sti
        test bl, bl
        jz .out                 ; only the video BIOS was wanted, and the card has none: no line
        mov si, s_sh
        call puts
        test bl, bl
        jns .o2
        mov si, s_shs
        call puts
        mov ax, bx
        call .res
        cmp bl, 0xC0
        jne .o3
        mov si, s_shc
        call puts
.o2:    mov si, s_shv
        call puts
        mov ax, bx
        shl ah, 1
        call .res
.o3:    mov si, s_crlf
        jmp short .p
.say:   push si                 ; one line and no switch
        mov si, s_sh
        call puts
        pop si
.p:     call puts
.out:   pop es
        pop ds
        popa
        ret
.res:   mov si, s_shon          ; AH bit 7 = it worked
        test ah, ah
        js .rp
        mov si, s_shnp
.rp:    jmp puts

sh_zero:                        ; the 64 KB at segment CX
        mov es, cx
        xor ax, ax
        xor di, di
        mov cx, 0x8000
        rep stosw
        ret

; sh_vid: the video BIOS, a ROM of at most 32 KB at C0000h, in 16 KB blocks. CF = 1: there is none, it is larger, or the rest of its last block does not read FFh
; (another ROM or a card's memory may be there, which must stay on the bus). RAM and ROM from C8000h up are never touched. Keeps BX, but
; clears bit 6 of BL when the card has no ROM (CGA, MDA), so that no line calls that a failure.
sh_vid: mov ax, 0xC000
        mov ds, ax
        mov es, ax
        cmp word [0], 0xAA55
        jne .none
        mov al, [2]             ; its length, in units of 512 bytes
        dec al
        cmp al, 64
        jae .no
        inc ax
        mov si, sh_v16
        mov cx, 0x2000
        cmp al, 32
        jbe .a
        mov si, sh_v32
        mov ch, 0x40
.a:     push cx
        xor ah, ah
        shl ax, 8               ; the same in words
        sub cx, ax
        shl ax, 1
        mov di, ax
        mov ax, 0xFFFF
        cmp ax, ax              ; (a full last block: nothing to compare, equal)
%ifndef BUG_SH_TAIL             ; RED fixture: what shares the last block is not looked at
        repe scasw
%endif
        pop cx
        jne .no
        mov dx, 0xC000
        jmp short sh_copy
.none:  and bl, 0xBF            ; a card without a ROM of its own (CGA, MDA): as if it had not been asked for
.no:    stc
        ret

; sh_copy: DX = segment, CX = words, SI = its three lists. CF = 0: this range now runs from RAM. CF = 1: it is on ROM as before. Keeps BX, CX, DX.
sh_copy:
        push cx
        push si
        mov ds, dx
        push word SH_BUF
        pop es
        xor si, si
        xor di, di
        rep movsw
        pop si
        push cs
        pop ds
        push word SH_RUN
        pop es
        xor di, di
        mov cx, (3 * SH_LEN + 1) / 2
        rep movsw               ; the lists, at offset 0
        mov si, sh_ram
        mov di, SH_RAMO
        mov cx, (sh_rame - sh_ram + 1) / 2
        rep movsw
        pop cx
        call SH_RUN:SH_RAMO
        ret
SH_RAMO equ (3 * SH_LEN + 1) & 0xFFFE

sh_ram:                         ; runs at SH_RUN:SH_RAMO, because the ROM goes away under it. DX = segment, CX = words
        push cx
        xor si, si
        call sh_list            ; ROM off, RAM on
        push word SH_BUF
        pop ds
        mov es, dx
        xor si, si
        xor di, di
        rep movsw
        pop cx
        call .cmp
        jne .bad
        mov si, SH_LEN
        call sh_list            ; no more writes to it
        not word [es:0]
%ifndef BUG_SH_NOWP             ; RED fixture: nobody looks whether that holds
        call .cmp
        jne .bad
%endif
        clc
        retf
.bad:   mov si, 2 * SH_LEN
        call sh_list            ; ROM on, RAM off
        stc
        retf
.cmp:   push cx
        xor si, si
        xor di, di
%ifndef BUG_SH_NOCMP            ; RED fixture: the copy is believed
        repe cmpsw
%else
        cmp si, di
%endif
        pop cx
        ret

sh_list:                        ; CS:SI = the changes, one after the other: index, AND, OR; ended by 0. Uses AX, SI
        push bx
.l:     cs lodsb
        test al, al
        jz .e
        mov bl, al
        out SH_IX, al
        jmp short $+2
        in al, SH_DA
        mov ah, al
        cs lodsb
        and ah, al
        cs lodsb
        or ah, al
        mov al, bl
        out SH_IX, al           ; every access has its own index write (NEAT p. 29, 46)
        jmp short $+2
        mov al, ah
        out SH_DA, al
        jmp .l
.e:     pop bx
        ret
sh_rame:

; sh_bm: one INT 15h AH=87h block move, 10000h to 20800h. CF = 1: it did not move the word. Every register is kept but AX, CX, SI, DI, DS, ES.
sh_bm:  mov cx, SH_RUN
        call sh_zero            ; the table is at SH_RUN:0; what is not set below is 0
        push es
        pop ds
        dec ax
        mov [0x10], ax          ; the source: limit, 10000h, rights
        mov byte [0x14], SH_BUF >> 12
        mov byte [0x15], 0x93
        mov [0x18], ax          ; the target: 20800h
        mov word [0x1A], 0x800
        mov byte [0x1C], SH_RUN >> 12
        mov byte [0x1D], 0x93
        push word SH_BUF
        pop es
        mov word [es:0], 0x5AA5
        push ds
        pop es
        xor si, si
        mov cx, 1
        mov ah, 0x87
        int 0x15
        jc .x
        cmp word [0x800], 0x5AA5
        je .x                   ; (equal: CF = 0)
        stc
.x:     ret

        SH_LISTS                ; sh_sys, sh_v16, sh_v32: three lists each, SH_LEN bytes apart: on, protected, off
%endif
