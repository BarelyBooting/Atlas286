; SPDX-License-Identifier: MIT
; Atlas 286, 0.96: what POST does with the settings of SET97_ON (src/core/rom.asm), and the boot sector write warning. Own code.
%ifdef SET97_ON
; set97_post: right after cmos_post, whose shadow at 0:0800 now holds valid settings or the defaults. Fills HD_OPT and turns write caches off. Keeps every register.
set97_post:
        pusha
        push ds
        xor ax, ax
        mov ds, ax
        mov ah, [SHB + 0x38]
%ifdef BUG_S97_3D               ; RED fixture: the two settings in 3Dh bits 1-0, where an older version's can be
        mov ah, [SHB + 0x3D]
        and ah, 3
        shl ah, 3
%endif
        mov al, [SHB + 0x3C]
        PDS
        mov bl, [HD_OPT]        ; the disks with a write cache (hd_unit)
        test ah, S97_WC
        mov bh, HO_WCO
        jnz .c
        mov bx, 0
.c:     or bl, bh
        and al, S97_KBD | S97_BSW
        shl al, 1               ; -> HO_KBD, HO_BSW
        or bl, al
        and ah, S97_PAU
        shl ah, 3               ; -> HO_PAU
        or bl, ah
        mov [HD_OPT], bl
        test bl, HO_WC
        jz .x
        mov byte [HD_CUR], 2
        call hd_wcch
        mov byte [HD_CUR], 0    ; (at rest: the primary channel)
        call hd_wcch
.x:     pop ds
        popa
        ret

; set97_kbd: right after led_post, under its rules (interrupts off, IRQ 1 masked, polled and bounded): F3h and 00h = 250 ms, 30 characters a second. DS = 40h.
set97_kbd:
%ifndef BUG_KBF_ALWAYS          ; RED fixture: sent for Normal too
        PV test byte [HD_OPT], HO_KBD
        jz .x
%endif
        test byte [0x97], 0x80  ; no answer to the LED command: no keyboard
        jnz .x
        push ax
        mov al, 0xF3
        call led_poll
        jc .bad
        mov al, 0
        call led_poll
        jnc .ok
.bad:
%ifndef BUG_KBF_NORESYNC        ; RED fixture: a keyboard that may still wait for the second byte is left so
        mov al, 0xF4            ; as led_post does: an enable command ends that wait
        call kbr_cmd1
%endif
.ok:    pop ax
.x:     ret

; bs_ask: a program wants to write a range that starts at the first sector of a hard disk. CF clear = the user said yes. CF set = no, or there was no answer in
; 30 s, or the screen shows graphics (or a mode number above 3 that is not 7), where the question could not be read: then only two low beeps are given.
; BP = int13's frame (the drive number). Interrupts are on (int13 and its callers' STI). Keeps every register but the flags.
; The question stands on the first line of the page on show and is written straight to video memory, so the cursor, INT 10h and whatever hooks it are left alone;
; the 40 cells under it are kept in the private block. Keys come through Atlas's own INT 16h code: a program that keeps INT 09h for itself lets none through,
; and the 30 s end that. They are counted on the 8254 itself, so a dead or busy timer interrupt does not matter, and counted in passes if that stands still too.
BS_SAV  equ 0x340               ; 80 bytes
BS_LEN  equ 40
BS_WR   equ 1093                ; 30 s in wraps of 27.46 ms
bs_ask:
        pusha
        push ds
        push es
        cld
        push 0x40
        pop ds
        mov ax, 0xB000
        mov bh, 0x70            ; black on white
        mov bl, [0x49]
        cmp bl, 7
        je .t
%ifndef BUG_BSW_GFX             ; RED fixture: the question is written into a picture
        cmp bl, 3
        ja .gfx
%endif
        mov ah, 0xB8
        mov bh, 0x4F            ; white on red
.t:     mov di, [0x4A]
        sub di, BS_LEN
        jb .gfx
        and di, ~1              ; the middle of the line: half the cells left over, two bytes each
        add di, [0x4E]
        mov ds, ax              ; DS:DI = the cells
        PSEGA
        mov es, ax              ; ES = the private block
        mov si, di
        push di
        mov di, BS_SAV
        mov cx, BS_LEN
        rep movsw
        pop di
        push ds
        pop es                  ; ES:DI = the cells
        push di
        mov ah, bh
        mov si, s_bsask
        mov cl, BS_LEN
.d:     cs lodsb
        cmp al, '#'
        jne .d1
        mov al, [bp + 10]       ; the disk's number, as POST names it
        and al, 1
        or al, '0'
.d1:    stosw
        loop .d
        mov si, 8
        call bs_beep
%ifndef BUG_BSW_AHEAD           ; RED fixture: a key typed earlier answers
.drain: call bs_key
        jnz .drain
%endif
        call m3a_pit_read
        mov di, ax
        mov si, BS_WR
        mov dx, 64
        xor cx, cx
        mov bl, 1               ; BL = 1: no
.w:     call bs_key
        jz .nk
        or al, 0x20
        cmp al, 'y'
        je .yes
        cmp al, 'n'
        je .end
        cmp al, 0x1B | 0x20     ; Esc
        je .end
.nk:    call m3a_pit_charge
        jc .late
        loop .w
        dec dx
        jnz .w
.late:
%ifndef BUG_BSW_LATE            ; RED fixture: no answer is taken for a yes
        jmp short .end
%endif
.yes:   dec bx
.end:   pop di
%ifndef BUG_BSW_KEEP            ; RED fixture: the question stays on the screen
        PSEGA
        mov ds, ax
        mov si, BS_SAV
        mov cx, BS_LEN
        rep movsw
%endif
        cmp bl, 1
        cmc                     ; BL = 1: CF set
.x:     pop es
        pop ds
        popa
        ret
.gfx:   mov si, 8
        call bs_beep
        mov si, 5
        call bs_wait
        mov si, 8
        call bs_beep
        stc
        jmp short .x

%ifdef MFM_ON
; The MFM driver's AH=03h, 0Bh and 05h (src/storage/mfm.inc, whose own block is full). DS = the private block, BP = int13's frame.
bs_mfwrl:
        mov dl, 5
        jmp short bs_mfwr.c
bs_mfwr:
        mov dl, 1
.c:     test byte [HD_OPT], HO_BSW
        jz .go
        cmp word [bp + 12], 1   ; cylinder 0, sector 1
        jne .go
        cmp byte [bp + 11], 0   ; head 0
        jne .go
        mov al, [bp + 14]
        dec al
        js .go                  ; a count that is refused anyway
%ifndef BUG_BSW_NOMFM           ; RED fixture: no warning on an MFM disk
        call bs_ask
        jc .no
%endif
.go:    jmp mf_int.io
.no:    mov ah, 0x03
        jmp mf_int.e0
bs_mfmt:                        ; AH=05h: DH = the head; CF set = the user said no, AH = 03h
        mov dh, [bp + 11]
%ifndef BUG_BSW_NOMFM
        test byte [HD_OPT], HO_BSW
        jz .x                   ; (TEST leaves CF clear)
        test word [bp + 12], 0xFFC0     ; cylinder 0; the sector field means nothing here
        jnz .x
        test dh, dh
        jnz .x
        call bs_ask
        mov ah, 0x03
.x:     ret
%else
        clc
        ret
%endif
%endif

; (bs_ask's own routines)
bs_key: mov ah, 1               ; a key from the buffer: ZF set = none, else AL = its character. Uses AX
        pushf
        push cs
        call int16
        jz bs_r
        mov ah, 0
        pushf
        push cs
        call int16
        or ah, 1                ; ZF clear
bs_r:   ret

bs_beep:
        mov al, 0xB6            ; SI = its length in wraps: about 440 Hz. Uses AX, CX, SI, DI
        out 0x43, al
        mov al, 0x98
        out 0x42, al
        mov al, 0x0A
        out 0x42, al
        in al, 0x61
        push ax
        or al, 3
        out 0x61, al
        call bs_wait
        pop ax
        out 0x61, al            ; speaker and check bits as they were
        ret
bs_wait:
        call m3a_pit_read
        mov di, ax
        xor cx, cx
.b:     call m3a_pit_charge
        jc bs_r
        loop .b
        ret
s_bsask: db ' Change boot sector of hard disk #? Y/N '
        times -($ - s_bsask - BS_LEN != 0) db 0         ; exactly the 40 cells
%endif
