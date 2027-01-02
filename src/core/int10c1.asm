; SPDX-License-Identifier: MIT
; Atlas 286 (universal) C1 (D18 V1 + V2): the complete built-in INT 10h for adapters WITHOUT their own ROM (MDA, CGA, Hercules treated as MDA), the 88-byte INT 1Dh
; table and the original 8x8 font.  Own code written from the public IBM interface (modes, 6845 values, BDA fields: docs/research/answers-video-2026-10-06/SYNTHESIS.md);
; the font is src/core/font/font8x8.txt (docs/FONT-PROVENANCE.md).  Nothing here is vendor code (D2).
;
; WHEN IT IS ACTIVE.  vid_init (called by POST only when INT 10h is still ours after the option-ROM scan) sets the private byte VID_BI = 1.  INT 10h is this code only
; while VID_BI = 1; with VID_BI = 0 (a video option ROM took the display; the PB686's ATI VGA) the entry jumps straight to int10_old, the pre-C1 handler, unchanged: that
; is the path the VGA BIOS chains into at F000:F065, and it is byte-for-byte the proven iron behaviour.  vid_init is not called then, so no 6845 register, no 3B8/3D8/3D9
; port, no INT 1Dh/1Fh vector and no BDA video byte is written by C1.  Switches: -DNO_C1_VIDEO (whole file out: the M4 handler alone), -DNO_C1_GFX (modes 4-6, 0Ch/0Dh,
; graphics text/scroll and the font out), -DNO_C1_FONT (graphics text draws blanks), -DNO_C1_SNOW (no CGA snow handling), -DNO_C1_BELL (BEL is silent), -DNO_C1_1F (INT 1Fh left alone).
; -DM20_NO_VIDEO: the 0.95 code (0.96 made text scroll, clear, teletype and write string shorter; tests/test_m20_video.py compares the two).
;
; CONVENTIONS.  Registers: every register is preserved except a function's documented outputs (the 1984 AT rule); handlers run with DS = 0040h, BP = the frame of the
; saved registers (pusha order: DI 0, SI 2, BP 4, SP 6, BX 8, DX 10, CX 12, AX 14, ES 16, DS 18).  AL bit 7 of AH=00h is ignored (masked; the screen is cleared as on a 1984 AT).
; The adapter is chosen by 40:10 bits 5-4 (11 = MDA/Hercules at 3B4h, anything else = CGA at 3D4h), never by AL (dual display: MODE MONO / MODE CO80 change those bits and call AH=00h).
; Unsupported (modes 8-0Eh and above, 10h-12h, 1Ah, a mode 7 request on a colour adapter): the call returns with the registers unchanged and nothing written.

%ifndef NO_C1_VIDEO

%ifndef M20_NO_VIDEO
%ifndef M19_NO_VID1
%define M20_TTY                 ; (-DM19_NO_VID1 hands the graphics colour to the teletype through [I10_ATT]: it needs the mode look)
%endif
%endif

; ---------------------------------------------------------------------------------------------------------------------------------------------------------------
; the 88-byte video parameter table c1_vpt_tab (INT 1Dh points there after vid_init) is at F000:F0A4 since M15 L0: src/core/entries.asm

c1_tab: dw c1_f00, c1_f01, c1_f02, c1_f03, c1_f04, c1_f05, c1_f06, c1_f06, c1_f08, c1_f09, c1_f0a, c1_f0b, c1_f0c, c1_f0d, c1_f0e, c1_f0f
        dw c1_ret, c1_ret, c1_ret, c1_f13               ; AH 10h-12h: EGA/VGA only (unchanged); 13h write string

; ---------------------------------------------------------------------------------------------------------------------------------------------------------------
int10:
        push ds                 ; VID_BI = 0: a video option ROM owns the display and this is only a chained call: the pre-C1 handler, untouched
        PDS
        cmp byte [VID_BI], 0
        pop ds
        je int10_old
        sti
        cld
        push ds
        push es
        pusha
        mov bp, sp
        mov si, 0x40
        mov ds, si
        cmp byte [0x49], 0xFF   ; no display
        je c1_ret
        mov si, ax
        shr si, 8
        cmp si, 0x13
        ja c1_ret
        shl si, 1
        jmp word [cs:c1_tab + si]
c1_ret:
%ifdef BUG_C1_PRESERVE
        mov word [bp + 4], 0x1234       ; RED fixture: damages the caller's BP
%endif
        popa
        pop es
        pop ds
        iret

; ---- AH=00h set mode ------------------------------------------------------------------------------------------------------------------------------------------
c1_f00: call c1_setmode
        jmp c1_ret

c1_setmode:                     ; AL = mode, DS = 40h.  CF set = unsupported (nothing was written).  Clobbers everything except DS/BP.
%ifndef BUG_C1_NOMASK7
        and al, 0x7F
%endif
        cmp al, 8
        jae .bad
        mov ah, [0x10]
        and ah, 0x30
        mov dx, 0x3D4
        cmp ah, 0x30
        jne .col
        mov dx, 0x3B4           ; monochrome equipment: mode 7 whatever was asked
        mov al, 7
        jmp short .go
.col:
%ifdef BUG_C1_AL7
        cmp al, 7               ; RED fixture: the adapter is chosen by AL
        jne .c7
        mov dx, 0x3B4
        jmp short .go
.c7:
%else
        cmp al, 7               ; a colour adapter has no mode 7
        je .bad
%endif
%ifdef NO_C1_GFX
        cmp al, 4
        jae .bad
%endif
.go:    xor bh, bh
        mov bl, al
        mov [0x49], al
        mov [0x63], dx
        mov byte [0x62], 0
        mov word [0x4E], 0
        call c1_vpt             ; ES:SI = the table INT 1Dh points at
        xor ah, ah
        mov al, [es:bx + si + 0x48]
        mov [0x4A], ax          ; columns
        mov cl, [es:bx + si + 0x50]
        mov [0x65], cl          ; mode control value
        mov di, bx
        and di, 6
        add di, si
        mov ax, [es:di + 0x40]
        mov [0x4C], ax          ; regen length (table, indexed by mode >> 1)
        mov byte [0x66], 0x30   ; CGA colour select value: 30h, 3Fh for mode 6
        cmp bl, 6
        jne .p6
        mov byte [0x66], 0x3F
.p6:    mov al, bl              ; which 16-byte CRTC set: 0,1 -> 0; 2,3 -> 1; 4,5,6 -> 2; 7 -> 3
        shr al, 1
        cmp bl, 6
        jne .s1
        mov al, 2
.s1:    shl al, 4
        xor ah, ah
        add si, ax
        mov ax, [es:si + 10]    ; cursor start / end from R10, R11
        xchg al, ah
        mov [0x60], ax
        add dx, 4               ; 3x8h: video off while the 6845 is loaded (MDA: 01h first)
        mov al, 1
        cmp bl, 7
        je .m1
        mov al, cl
        and al, 0xF7
.m1:    out dx, al
        sub dx, 4
        xor al, al
.t:     mov ah, [es:si]
        call crtc_wr
        inc si
        inc al
        cmp al, 16
        jb .t
%ifdef BUG_C1_3BF
        cmp bl, 7
        jne .nb3
        push dx
        mov dx, 0x3BF           ; RED fixture: writes the Hercules configuration port
        mov al, 3
        out dx, al
        pop dx
.nb3:
%endif
        cmp bl, 7
        je .nocs
        add dx, 5               ; 3D9h colour select
        mov al, [0x66]
        out dx, al
        sub dx, 5
.nocs:  push ds
        pop es
        mov di, 0x50            ; all eight cursors home
        mov cx, 8
        xor ax, ax
        rep stosw
        mov dx, 0xB800          ; clear the regen buffer: text = 0720h, graphics = 0
        mov ax, 0x0720
        mov cx, 0x2000
        cmp bl, 7
        jne .nm
        mov dx, 0xB000
%ifdef BUG_C1_CLRMDA
        mov cx, 0x2000          ; RED fixture: clears 16 KB on an MDA
%else
        mov cx, 0x800           ; the MDA has 4 KB, not the table's 16 KB
%endif
        jmp short .cl
.nm:    cmp bl, 4
        jb .cl
        xor ax, ax
.cl:    mov es, dx
        xor di, di
        rep stosw
        mov dx, [0x63]
        add dx, 4
        mov al, [0x65]
        out dx, al              ; video on
        clc
        ret
.bad:   stc
        ret

c1_vpt:                         ; -> ES:SI = the video parameter table (INT 1Dh; our own if the vector is 0:0).  Preserves everything else.
        push ax
        xor ax, ax
        mov es, ax
        mov si, [es:0x74]
        mov ax, [es:0x76]
        or ax, si
%ifdef BUG_C1_VPT_NOVEC
        jmp short .own          ; RED fixture: the INT 1Dh vector is ignored
%endif
        jnz .u
.own:
        mov si, c1_vpt_tab
        mov ax, cs
        jmp short .s
.u:     mov ax, [es:0x76]
.s:     mov es, ax
        pop ax
        ret

; ---- small helpers ----------------------------------------------------------------------------------------------------------------------------------------------
c1_getpos:                      ; BH page -> DX row/col (preserves BX)
        push bx
        mov bl, bh
        xor bh, bh
        and bl, 7
        shl bx, 1
        mov dx, [bx + 0x50]
        pop bx
        ret

c1_setpos:                      ; BH page, DX row/col -> BDA
        push bx
        mov bl, bh
        xor bh, bh
        and bl, 7
        shl bx, 1
        mov [bx + 0x50], dx
        pop bx
        ret

%ifndef M19_NO_VID2
c1_pgofs:                       ; AL page -> AX = its first byte (low word); clobbers DX.  VID-2 (issue 11): mode 7 has page 0 only: 40:4C is 4000h there (the table's
%ifndef M20_NO_VIDEO
%ifdef BUG_M20V_PAGE
        xor ax, ax              ; RED fixture: every page is page 0
%else
        and ax, 7               ; number), so another page number was an address in the colour card's memory at B800h
%endif
        jz .r                   ; page 0, nearly every call: no MUL
        cmp byte [0x49], 7
        jne .m
        xor al, al
.m:     mul word [0x4C]
.r:     ret
%else
        and al, 7               ; number), so another page number was an address in the colour card's memory at B800h
        cmp byte [0x49], 7
        jne .m
        xor al, al
.m:     xor ah, ah
        mul word [0x4C]
        ret
%endif
%endif

c1_cell:                        ; BH page, DH row, DL col -> DI byte offset of the text cell (preserves AX, DX)
        push ax
        push dx
        mov al, dh
        mul byte [0x4A]
        xor dh, dh
        add ax, dx
        shl ax, 1
        mov di, ax
        mov al, bh
%ifndef M19_NO_VID2
        call c1_pgofs
%else
        and al, 7
        xor ah, ah
        mul word [0x4C]
%endif
        add di, ax
        pop dx
        pop ax
        ret

c1_curhw:                       ; hardware cursor from the active page's BDA position (preserves everything)
        pusha
        mov bh, [0x62]
        call c1_getpos
        call c1_cell
        shr di, 1
        mov bx, di
        mov dx, [0x63]
        mov ah, bh
        mov al, 0x0E
        call crtc_wr
        mov ah, bl
        mov al, 0x0F
        call crtc_wr
        popa
        ret

c1_isgfx:                       ; CF set = BDA mode is 4, 5 or 6
        cmp byte [0x49], 4
        jb .n
        cmp byte [0x49], 7
        jae .n
        stc
        ret
.n:     clc
        ret

c1_sync:                        ; CGA text modes: before touching the regen buffer, wait for horizontal retrace (snow).  Polls with IF on, then CLI for the short critical
                                ; store; the caller does STI after its store.  Bounded: a card that never toggles costs about a millisecond, not a hang.  Preserves everything.
%ifndef NO_C1_SNOW
        cmp word [0x63], 0x3D4
        jne .x
        cmp byte [0x49], 4
        jae .x
        push ax
        push cx
        push dx
        mov dx, 0x3DA
        mov cx, 0x400
.a:     in al, dx
        test al, 1
        jz .b                   ; in display time: the next retrace is at most one line away
        loop .a
.b:     cli
        mov cx, 0x400
.c:     in al, dx
        test al, 1
        jnz .d
        loop .c
.d:     pop dx
        pop cx
        pop ax
.x:
%endif
        ret

; M17 (review #11): modes 2/3 only. 25h has bit 0 set (the 80-column character clock); written in 40-column modes 0/1 it doubles the horizontal rate
; for the length of the move. 40-column text does not snow, so there is nothing to blank there (docs/research/answers-video-2026-10-06 answer A).
%ifndef M20_NO_VIDEO
c1_snow_off:                    ; CGA 80-column text: blank the display (3D8h = 25h) around a bulk move instead of waiting for retrace per word
        push ax
        mov al, 0x25
        jmp short c1_snow
c1_snow_on:
        push ax
        mov al, [0x65]
c1_snow:                        ; AL -> 3D8h, on a CGA in an 80-column text mode only
%ifndef NO_C1_SNOW
        cmp word [0x63], 0x3D4
        jne .x
        cmp byte [0x49], 4
        jae .x
%ifndef BUG_C1_SNOW40           ; RED fixture (M17 review #11): blank in modes 0/1 as well
%ifndef M17_NO_SNOW40           ; M16 configuration (tools/m17_changes.json): the M16 code, blank in modes 0-3
        cmp byte [0x49], 2
        jb .x
%endif
%endif
        push dx
        mov dx, 0x3D8
        out dx, al
        pop dx
.x:
%endif
        pop ax
        ret
%else
c1_snow_off:                    ; CGA 80-column text: blank the display (3D8h = 25h) around a bulk move instead of waiting for retrace per word
%ifndef NO_C1_SNOW
        cmp word [0x63], 0x3D4
        jne .x
        cmp byte [0x49], 4
        jae .x
%ifndef BUG_C1_SNOW40           ; RED fixture (M17 review #11): blank in modes 0/1 as well
%ifndef M17_NO_SNOW40           ; M16 configuration (tools/m17_changes.json): the M16 code, blank in modes 0-3
        cmp byte [0x49], 2
        jb .x
%endif
%endif
        push ax
        push dx
        mov dx, 0x3D8
        mov al, 0x25
        out dx, al
        pop dx
        pop ax
.x:
%endif
        ret

c1_snow_on:
%ifndef NO_C1_SNOW
        cmp word [0x63], 0x3D4
        jne .x
        cmp byte [0x49], 4
        jae .x
%ifndef BUG_C1_SNOW40
%ifndef M17_NO_SNOW40
        cmp byte [0x49], 2
        jb .x
%endif
%endif
        push ax
        push dx
        mov dx, 0x3D8
        mov al, [0x65]
        out dx, al
        pop dx
        pop ax
.x:
%endif
        ret
%endif

; ---- AH=01h cursor type, 02h set cursor, 03h get cursor, 04h light pen ---------------------------------------------------------------------------------------
c1_f01: mov [0x60], cx
        mov dx, [0x63]
        mov ah, ch
        mov al, 0x0A
        call crtc_wr
        mov ah, cl
        mov al, 0x0B
        call crtc_wr
        jmp c1_ret

c1_f02: call c1_setpos
        and bh, 7
        cmp bh, [0x62]
        jne c1_ret
        call c1_curhw
        jmp c1_ret

c1_f03: call c1_getpos
        mov [bp + 10], dx
        mov ax, [0x60]
        mov [bp + 12], ax
        jmp c1_ret

c1_f04: mov byte [bp + 15], 0   ; no light pen ever triggers: AH = 0, nothing else changed
        jmp c1_ret

; ---- AH=05h select page ---------------------------------------------------------------------------------------------------------------------------------------
c1_f05: mov bl, [0x49]
        cmp bl, 4
        jb .txt
        or al, al               ; graphics and mode 7 have page 0 only
        jnz c1_ret
        jmp short .ok
.txt:   mov ah, 8               ; modes 0,1: pages 0-7
        cmp bl, 2
        jb .lim
        mov ah, 4               ; modes 2,3: pages 0-3
.lim:
%ifndef BUG_C1_PAGE
        cmp al, ah
        jae c1_ret
%endif
.ok:    mov [0x62], al
        xor ah, ah
        mul word [0x4C]
        mov [0x4E], ax
        shr ax, 1
        mov bx, ax
        mov dx, [0x63]
        mov ah, bh
        mov al, 0x0C
        call crtc_wr
        mov ah, bl
        mov al, 0x0D
        call crtc_wr
        call c1_curhw
        jmp c1_ret

; ---- AH=06h / 07h scroll --------------------------------------------------------------------------------------------------------------------------------------
c1_f06: mov si, [0x4E]
        call c1_scroll
        jmp c1_ret

c1_rowp:                        ; AL row -> DI = page offset + (row * cols + c1) * 2 (scroll frame: c1 at BP-4, page offset at BP-10)
        push ax
        push dx
        mul byte [0x4A]
        mov dl, [bp - 4]
        xor dh, dh
        add ax, dx
        shl ax, 1
        add ax, [bp - 10]
        mov di, ax
        pop dx
        pop ax
        ret

c1_scroll:                      ; AH 06h/07h, AL lines (0 = clear), BH fill attribute, CX upper-left, DX lower-right, SI = byte offset of the page.  Clobbers everything.
        push bp                 ; frame: -1 n, -2 attr, -3 r1, -4 c1, -5 r2, -6 c2, -7 dir, -8 rows to move, -10 page offset, -12 width bytes, -14 x byte offset, -16 line delta
        mov bp, sp
        sub sp, 16
        mov [bp - 1], al
        mov [bp - 2], bh
        mov [bp - 3], ch
        mov [bp - 4], cl
        mov [bp - 5], dh
        mov [bp - 6], dl
        mov [bp - 7], ah
        mov [bp - 10], si
        cmp byte [bp - 5], 24   ; clamp to the 25-row screen and to the mode's columns (a wild window must not run through memory)
        jbe .r2
        mov byte [bp - 5], 24
.r2:    mov al, [0x4A]
        dec al
        cmp [bp - 6], al
        jbe .c2
        mov [bp - 6], al
.c2:    mov al, [bp - 3]
        cmp al, [bp - 5]
        ja .done                ; empty window
        mov al, [bp - 4]
        cmp al, [bp - 6]
        ja .done
        mov al, [bp - 5]
        sub al, [bp - 3]
        inc al                  ; height
        mov bl, [bp - 1]
        test bl, bl
        jz .clr
        cmp bl, al
        jb .mv
.clr:   mov bl, al
        mov [bp - 1], al
.mv:    sub al, bl
        mov [bp - 8], al        ; rows to move
%ifndef NO_C1_GFX
        call c1_isgfx
        jc .gfx
%endif
        call c1_snow_off
        call vseg
        mov bl, [bp - 3]        ; up: dst = r1, src = r1 + n
        mov bh, bl
        add bh, [bp - 1]
        mov dl, 1
        cmp byte [bp - 7], 7
        jne .go
        mov bl, [bp - 5]        ; down: dst = r2, src = r2 - n
        mov bh, bl
        sub bh, [bp - 1]
        mov dl, 0xFF
%ifndef M20_NO_VIDEO
.go:    mov cl, [bp - 6]        ; CX = words in one row of the window, DX keeps it
        sub cl, [bp - 4]
        inc cl
        xor ch, ch
        mov dx, cx
        mov al, [0x4A]
        xor ah, ah
        sub ax, cx
        add ax, ax              ; bytes from the end of a window row to the start of the row below
        mov [bp - 12], ax
        cmp byte [bp - 8], 0
        je .fill
        mov al, bh              ; SI and DI are worked out once; after that each row adds the same step
        call c1_rowp
        mov si, di
        mov al, bl
        call c1_rowp
        mov ax, [bp - 12]
        cmp byte [bp - 7], 7
        jne .up
%ifndef BUG_M20V_DOWN           ; RED fixture: AH=07h steps downwards like AH=06h
        shl cx, 2               ; down: the next row is above: -(row) - (width) = -(gap + 4 * words)
        add ax, cx
        neg ax
%endif
.up:    mov bl, [bp - 8]
%ifdef BUG_M20V_CLI             ; RED fixture: interrupts off for the whole move
        cli
%endif
        push ds
        push es
        pop ds
.row:   mov cx, dx
        rep movsw
        add si, ax
        add di, ax
        dec bl
        jnz .row
        pop ds
%ifdef BUG_M20V_CLI
        sti
%endif
.fill:  mov bh, [bp - 5]        ; blank rows: up = last n rows, down = first n rows
        sub bh, [bp - 1]
        inc bh
        cmp byte [bp - 7], 7
        jne .f2
        mov bh, [bp - 3]
.f2:    mov al, bh
        call c1_rowp
        mov si, [bp - 12]
        mov bl, [bp - 1]
        mov al, 0x20
        mov ah, [bp - 2]
.fr:    mov cx, dx
        rep stosw
%ifndef BUG_M20V_GAP            ; RED fixture: the fill does not step over the cells left and right of the window
        add di, si
%endif
        dec bl
        jnz .fr
%else
.go:    cmp byte [bp - 8], 0
        je .fill
.row:   mov al, bh
        call c1_rowp
        mov si, di
        mov al, bl
        call c1_rowp
        mov cl, [bp - 6]
        sub cl, [bp - 4]
        inc cl
        xor ch, ch
        push ds
        push es
        pop ds
        rep movsw
        pop ds
        add bl, dl
        add bh, dl
        dec byte [bp - 8]
        jnz .row
.fill:  mov bh, [bp - 5]        ; blank rows: up = last n rows, down = first n rows
        sub bh, [bp - 1]
        inc bh
        cmp byte [bp - 7], 7
        jne .f2
        mov bh, [bp - 3]
.f2:    mov bl, [bp - 1]
.fr:    mov al, bh
        call c1_rowp
        mov al, 0x20
        mov ah, [bp - 2]
        mov cl, [bp - 6]
        sub cl, [bp - 4]
        inc cl
        xor ch, ch
        rep stosw
        inc bh
        dec bl
        jnz .fr
%endif
        call c1_snow_on
.done:  mov sp, bp
        pop bp
        ret

%ifndef NO_C1_GFX
.gfx:   mov bl, 1               ; graphics: character rows are 8 scan lines; bytes per column 1 (mode 6) or 2 (modes 4, 5)
        cmp byte [0x49], 6
        je .bpc
        mov bl, 2
.bpc:   mov al, [bp - 4]
        xor ah, ah
        mul bl
        mov [bp - 14], ax
        mov al, [bp - 6]
        sub al, [bp - 4]
        inc al
        mul bl
        mov [bp - 12], ax       ; width in bytes
        mov al, [bp - 1]
        xor ah, ah
        mov cx, 320
        mul cx
        mov [bp - 16], ax       ; n * 8 scan lines * 40 bytes per scan line in a bank = n * 320 (source = destination + delta, same bank)
        mov dx, 1
        mov al, [bp - 3]
        cmp byte [bp - 7], 7
        jne .gs
        neg word [bp - 16]
        mov dx, 0xFFFF
        mov al, [bp - 5]
        inc al                  ; first line of the last row, from the bottom: (r2 + 1) * 8 - 1
.gs:    xor ah, ah
        shl ax, 3
        cmp byte [bp - 7], 7
        jne .gs2
        dec ax
.gs2:   mov bx, ax              ; BX = first destination scan line
        mov al, [bp - 8]
        xor ah, ah
        shl ax, 3
        mov cx, ax              ; scan lines to move
        mov ax, 0xB800
        mov es, ax
        jcxz .gfill
.gl:    mov ax, bx
        call c1_gaddr
        mov si, di
        add si, [bp - 16]
        push cx
        mov cx, [bp - 12]
        push ds
        push es
        pop ds
        rep movsb
        pop ds
        pop cx
        add bx, dx
        loop .gl
.gfill: mov al, [bp - 5]        ; blank lines are zero pixels (the 1984 AT clears vacated graphics to colour 0, not BH)
        sub al, [bp - 1]
        inc al
        cmp byte [bp - 7], 7
        jne .gf2
        mov al, [bp - 3]
.gf2:   xor ah, ah
        shl ax, 3
        mov bx, ax
        mov al, [bp - 1]
        xor ah, ah
        shl ax, 3
        mov cx, ax
.gfl:   mov ax, bx
        call c1_gaddr
        push cx
        mov cx, [bp - 12]
%ifdef BUG_C1_SCROLLFILL
        mov ax, 0xFFFF          ; RED fixture: vacated graphics lines filled with ones
%else
        xor ax, ax
%endif
        rep stosb
        pop cx
        inc bx
        loop .gfl
        jmp .done

c1_gaddr:                       ; AX = scan line y -> DI = byte address of (y, x byte offset [BP-14]) in the interleaved CGA buffer (scroll frame); preserves AX, DX
        push ax
        push dx
        mov di, ax
        and di, 1
        shl di, 13
        shr ax, 1
        mov dx, 80
        mul dx
        add di, ax
        add di, [bp - 14]
        pop dx
        pop ax
        ret
%endif

; ---- AH=08h read, 09h/0Ah write character --------------------------------------------------------------------------------------------------------------------
c1_f08:
%ifndef NO_C1_GFX
        call c1_isgfx
        jc .g
%endif
        call c1_getpos
        call c1_cell
        call vseg
        call c1_sync
        mov ax, [es:di]
        sti
        mov [bp + 14], ax
        jmp c1_ret
%ifndef NO_C1_GFX
.g:     call c1_getpos
        call c1_gread
        mov [bp + 14], al
        jmp c1_ret
%endif

c1_f09: mov ah, bl
%ifndef NO_C1_GFX
        call c1_isgfx
        jc c1_fgw
%endif
        push ax
        call c1_getpos
        call c1_cell
%ifndef M19_NO_RF1
        call c1_clamp           ; F-RF1 (AR-134 item 1): no more cells than are left in page BH
%endif
        call vseg
        pop ax
        jcxz .z
.l:     call c1_sync
        stosw
        sti
        loop .l
.z:     jmp c1_ret

c1_f0a:
%ifndef NO_C1_GFX
        call c1_isgfx
        jc c1_fgw
%endif
        push ax
        call c1_getpos
        call c1_cell
%ifndef M19_NO_RF1
        call c1_clamp           ; F-RF1 (AR-134 item 1): no more cells than are left in page BH
%endif
        call vseg
        pop ax
        jcxz .z
.l:     call c1_sync
        mov [es:di], al
        sti
        add di, 2
        loop .l
.z:     jmp c1_ret

%ifndef M19_NO_RF1
c1_clamp:                       ; text 09h/0Ah.  BH page, DI = the cursor's cell (c1_cell), CX = count -> CX = min(CX, cells from DI to the end of page BH); 0 when DI is
                                ; not inside the page.  The page is (BH and 7) * [40:4C] to that plus [40:4C], 40:4C being the regen length the mode set took from the
                                ; INT 1Dh table (c1_vpt_tab 40h: 0800h modes 0-1, 1000h modes 2-3, 4000h mode 7), computed as c1_cell computes it.  F-RF1: a count past
                                ; the page ran off video memory into C0000h.  The published interface sets no limit on CX; the clamp is Atlas's choice (the owner, AR-134
                                ; item 1).  -DM19_NO_RF1: the M18.1 code (no clamp).  Preserves everything but CX.
        push ax
        push dx
        mov al, bh
%ifndef M19_NO_VID2
        call c1_pgofs           ; AX = the page's first byte (low word, as in c1_cell)
%else
        and al, 7
        xor ah, ah
        mul word [0x4C]
%endif
        mov dx, di
        sub dx, ax              ; DX = the cell's byte offset inside the page
        jb .none
        mov ax, [0x4C]
        sub ax, dx              ; AX = bytes left in the page
        jbe .none
        shr ax, 1               ; cells left
        cmp cx, ax
        jbe .ok
        mov cx, ax
        jmp short .ok
.none:  xor cx, cx
.ok:    pop dx
        pop ax
        ret
%endif

%ifndef NO_C1_GFX
c1_fgw: call c1_getpos          ; graphics 09h/0Ah: AL char, BL colour (bit 7 = XOR), CX copies along the row; stops at the last column
        jcxz .z
.l:     call c1_gdraw
        inc dl
        cmp dl, [0x4A]
        jae .z
        loop .l
.z:     jmp c1_ret
%endif

; ---- AH=0Bh palette / border -----------------------------------------------------------------------------------------------------------------------------------
c1_f0b: cmp word [0x63], 0x3D4  ; colour adapter only (MDA/Hercules have no 3D9h; never write 3B9h/3BFh)
        jne c1_ret
        mov al, [0x66]
        or bh, bh
        jnz .pal
        and al, 0xE0            ; BH = 0: background / border colour, low five bits
        and bl, 0x1F
        or al, bl
        jmp short .w
.pal:   and al, 0xDF            ; BH = 1: palette select, bit 0 of BL -> colour select bit 5
        shr bl, 1
        jnc .w
        or al, 0x20
.w:
%ifndef BUG_C1_NO66
        mov [0x66], al
%endif
        mov dx, 0x3D9
        out dx, al
        jmp c1_ret

; ---- AH=0Ch / 0Dh pixels (modes 4, 5, 6) ---------------------------------------------------------------------------------------------------------------------
%ifndef NO_C1_GFX
c1_pixchk:                      ; BL = mode, CX = x, DX = y -> CF set = out of range or not a graphics mode: ignore the call
        cmp bl, 4
        jb .no
        cmp bl, 6
        ja .no
        cmp dx, 200
        jae .no
        cmp bl, 6
        je .w6
        cmp cx, 320
        jae .no
        clc
        ret
.w6:    cmp cx, 640
        jae .no
        clc
        ret
.no:    stc
        ret

c1_pixaddr:                     ; CX = x, DX = y -> ES:DI = byte, AH = mask in place, CL = left shift of a colour value.  Clobbers AX, DX, CX.
        mov ax, dx
        mov di, ax
        and di, 1
%ifdef BUG_C1_BANK
        shl di, 12              ; RED fixture: the odd bank at +1000h
%else
        shl di, 13
%endif
        shr ax, 1
        mov dx, 80
        mul dx
        add di, ax
        mov ax, 0xB800
        mov es, ax
        cmp byte [0x49], 6
        je .hi
        mov ax, cx
        shr ax, 2
        add di, ax
        and cl, 3
        xor cl, 3
        shl cl, 1
        mov ah, 3
        shl ah, cl
        ret
.hi:    mov ax, cx
        shr ax, 3
        add di, ax
        and cl, 7
        xor cl, 7
        mov ah, 1
        shl ah, cl
        ret
%endif

c1_f0c:
%ifndef NO_C1_GFX
        mov bh, al              ; colour (bit 7 = XOR with the pixel there)
        mov bl, [0x49]
        call c1_pixchk
        jc c1_ret
        call c1_pixaddr
        mov al, bh
        and al, 3
        shl al, cl
        and al, ah
        test bh, 0x80
        jnz .x
        mov bl, ah
        not bl
%ifdef BUG_C1_PIXKEEP
        or [es:di], al          ; RED fixture: ORs instead of replacing the pixel field
%else
        and bl, [es:di]
        or bl, al
        mov [es:di], bl
%endif
        jmp c1_ret
.x:
%ifdef BUG_C1_NOXOR
        or [es:di], al          ; RED fixture: bit 7 does not XOR
%else
        xor [es:di], al
%endif
%endif
        jmp c1_ret

c1_f0d:
%ifndef NO_C1_GFX
        mov bl, [0x49]
        call c1_pixchk
        jc c1_ret
        call c1_pixaddr
        mov al, [es:di]
        and al, ah
        shr al, cl
        mov [bp + 14], al
%endif
        jmp c1_ret

; ---- AH=0Eh teletype, 0Fh get mode, 13h write string -------------------------------------------------------------------------------------------------------
c1_f0e:
%ifndef M19_NO_VID1
        xor ah, ah              ; text: keep the attribute under the character
%else
        PV mov byte [I10_ATT], 0xFF     ; text: keep the attribute under the character
%endif
%ifndef NO_C1_GFX
%ifdef M20_TTY
%ifndef BUG_M20V_TTYXOR         ; RED fixture: teletype in graphics keeps the XOR bit of BL
        and bl, 0x7F            ; graphics: BL = foreground colour; text does not use BL here, so no look at the mode
%endif
%else
        call c1_isgfx
        jnc .t
        and bl, 0x7F                    ; graphics: BL = foreground colour
%ifdef M19_NO_VID1
        PV mov [I10_ATT], bl
%endif
.t:
%endif
%endif
        mov bh, [0x62]
        call c1_tty
        jmp c1_ret

c1_f0f: mov al, [0x49]
        mov ah, [0x4A]
        mov [bp + 14], ax
        mov al, [0x62]
        mov [bp + 9], al
        jmp c1_ret

c1_f13: cmp al, 3
        ja c1_ret
        and bh, 7
        call c1_getpos
        mov di, dx              ; the cursor of that page before the call
        mov dx, [bp + 10]
        call c1_setpos
        mov si, [bp + 4]        ; the caller's ES:BP is the string
        mov cx, [bp + 12]
        mov dl, [bp + 14]       ; caller's AL = mode (bit 1: characters are followed by attributes; bit 0: cursor moves)
.l:     jcxz .e
        mov ah, [bp + 8]        ; BL attribute for modes 0 and 1
        push ds
        mov ds, [bp + 16]
        lodsb
        test dl, 2
        jz .a
        mov ah, [si]
        inc si
.a:     pop ds
%ifndef M19_NO_VID1
        mov bl, ah
        mov ah, 1
%else
        PV mov [I10_ATT], ah
%endif
        call c1_tty
        dec cx
        jmp .l
.e:     test byte [bp + 14], 1
%ifndef M20_NO_VIDEO
        jz .back
%ifndef BUG_M20V_CUR0           ; RED fixture: the 6845 cursor is written even when no character was
        cmp word [bp + 12], 0   ; the caller's CX: nothing written, the 6845 cursor stays
        je c1_ret
%endif
        jmp short .cur
.back:  mov dx, di
        call c1_setpos
.cur:
%else
        jnz c1_ret
        mov dx, di
        call c1_setpos
%endif
        cmp bh, [0x62]
        jne c1_ret
%ifndef BUG_M20V_NOCUR          ; RED fixture: the 6845 cursor is not written after the string
        call c1_curhw
%endif
        jmp c1_ret

c1_tty:                         ; AL char, BH page, BL = attribute (text; AH = 0: not used, keep the one on the screen) or colour (graphics).  Preserves everything.
                                ; VID-1 and VID-6 (issue 11): FFh is an attribute like any other, and a call from an interrupt cannot change ours: it was the private
                                ; byte I10_ATT with FFh = keep (-DM19_NO_VID1)
        pusha
%ifdef ATLAS_MONITOR
        CON_RED_Q        ; M7: console redirection mirrors to COM1
        je .nm
        call ser_tx
        jnc .nm
        PV mov byte [CON_RED], 0
.nm:
%endif
        and bh, 7
        call c1_getpos
        cmp al, 7
        je .bel
        cmp al, 8
        je .bs
        cmp al, 0x0A
        je .lf
        cmp al, 0x0D
        je .cr
        call c1_wrchar
        inc dl
        cmp dl, [0x4A]
        jb .set
.cr:    xor dl, dl
        cmp al, 0x0D
        je .set
.lf:    inc dh
        cmp dh, 25
        jb .set
        dec dh
        call c1_tscroll
        jmp short .set
.bs:    test dl, dl
        jz .set
        dec dl
        jmp short .set
.bel:
%ifndef NO_C1_BELL
        call c1_beep
%endif
.set:   call c1_setpos
        cmp bh, [0x62]
        jne .x
%ifndef M20_NO_VIDEO
        cmp byte [bp + 15], 0x13 ; BP is still the INT 10h frame: AH=13h writes the 6845 cursor once, after its last character
        je .x
%endif
        call c1_curhw
.x:     popa
        ret

c1_wrchar:                      ; AL char, BH page, DX row/col.  Text: the character (and the attribute unless FFh); graphics: the glyph in colour [I10_ATT].
%ifndef NO_C1_GFX
        call c1_isgfx
        jnc .t
%ifdef M19_NO_VID1
        PV mov bl, [I10_ATT]
%endif
        call c1_gdraw
        ret
%endif
.t:     push ax
        call c1_cell
%ifndef M19_NO_RF2
        call c1_inpage          ; F-RF2/F-RF3 (D329 item 6): a cell outside page BH (a row or column past the screen, from AH=13h or a
        jnc .in                 ; cursor AH=02h stored off the screen) is not written: it lay outside video memory
        pop ax
        ret
.in:
%endif
        call vseg
        pop ax
%ifdef M19_NO_VID1
        PV mov ah, [I10_ATT]
%endif
        call c1_sync
%ifdef BUG_C1_TTYATTR
        mov ah, 0x07            ; RED fixture: the teletype always rewrites the attribute
        mov [es:di], ax
        jmp short .x
%endif
%ifndef M19_NO_VID1
        test ah, ah
        jz .co
        mov ah, bl
%else
        cmp ah, 0xFF
        je .co
%endif
        mov [es:di], ax
        jmp short .x
.co:    mov [es:di], al
.x:     sti
        ret

%ifndef M19_NO_RF2
c1_inpage:                      ; BH page, DI = a cell (c1_cell) -> CF clear when the cell lies inside page BH, set when not.  The page is
                                ; (BH and 7) * [40:4C] to that plus [40:4C], the low word as c1_cell and c1_clamp compute it.  F-RF2 (INT 10h
                                ; AH=13h) and F-RF3 (AH=02h off the screen, then 0Eh) wrote past the page into C0000h.  -DM19_NO_RF2: the code
                                ; before this fix (no check).  Preserves every register.
        push ax
        push dx
        mov al, bh
%ifndef M19_NO_VID2
        call c1_pgofs           ; AX = the page's first byte
%else
        and al, 7
        xor ah, ah
        mul word [0x4C]
%endif
        mov dx, di
        sub dx, ax              ; DX = the cell's byte offset inside the page (CF: below the page)
        jb .out
        cmp dx, [0x4C]          ; at or past the page's end: outside (CF clear from CMP here means outside)
        cmc                     ; CF set when DX >= [40:4C]
.out:   pop dx
        pop ax
        ret
%endif

c1_tscroll:                     ; BH page: scroll the whole page up one line, filling with the attribute under the cursor's column on row 24 (graphics: zero pixels)
        push dx
        push bx
        mov dh, 24
        call c1_cell
        call vseg
        call c1_sync
        mov bl, [es:di + 1]
        sti
        mov al, bh
%ifndef M19_NO_VID2
        call c1_pgofs
%else
        and al, 7
        xor ah, ah
        mul word [0x4C]
%endif
        mov si, ax
        mov bh, bl
        mov ax, 0x0601
        xor cx, cx
        mov dh, 24
        mov dl, [0x4A]
        dec dl
        call c1_scroll
        pop bx
        pop dx
        ret

%ifndef NO_C1_BELL
c1_beep:                        ; 896 Hz for roughly a fifth of a second (CPU-speed dependent busy loop, bounded); the speaker bits of port 61h are restored
        push ax
        push cx
        mov al, 0xB6
        out 0x43, al
        mov ax, 0x0533
        out 0x42, al
        mov al, ah
        out 0x42, al
        in al, 0x61
        push ax
        or al, 3
        out 0x61, al
        mov cx, 4
.o:     push cx
        xor cx, cx
.i:     loop .i
        pop cx
        loop .o
        pop ax
        out 0x61, al
        pop cx
        pop ax
        ret
%endif

; ---- graphics characters --------------------------------------------------------------------------------------------------------------------------------------
%ifndef NO_C1_GFX
c1_glyph:                       ; AL = character code, ES:DI = 8-byte destination.  Codes 00h-7Fh: the built-in font; 80h-FFh: the table INT 1Fh points at (no vector: blank).
        push ds                 ; Clobbers AX, BX, CX, SI, DI (DS preserved).
        xor ah, ah
        mov si, ax
        cmp al, 0x80
        jae .hi
%ifdef NO_C1_FONT
        jmp short .blank
%else
        shl si, 3
        add si, c1_font
        push cs
        pop ds
        jmp short .cp
%endif
.hi:
%ifdef BUG_C1_FONT_ALIAS
        and si, 0x7F            ; RED fixture: 80h-FFh silently aliased to the built-in font instead of INT 1Fh
        shl si, 3
        add si, c1_font
        push cs
        pop ds
        jmp short .cp
%else
        sub si, 0x80
        shl si, 3
        xor ax, ax
        mov ds, ax
        lds bx, [0x7C]          ; INT 1Fh
        mov ax, ds
        or ax, bx
        jz .blank
        add si, bx
        jmp short .cp
%endif
.blank: push cs
        pop ds
        mov si, c1_zero8
.cp:    mov cx, 4
        rep movsw
        pop ds
        ret

c1_gbase:                       ; DX = row/col -> SI = byte offset of the character cell's first scan line (row * 320 + col * bytes per column)
        push ax
        mov al, dh
        xor ah, ah
        mov si, ax
        shl si, 8
        shl ax, 6
        add si, ax
        mov al, dl
        xor ah, ah
        cmp byte [0x49], 6
        je .b
        shl ax, 1
.b:     add si, ax
        pop ax
        ret

c1_gdraw:                       ; AL char, BL colour (bit 7 = XOR), DH row, DL col; modes 4-6.  Preserves everything.
        pusha
        push es
        mov bp, sp
        sub sp, 8
        push bx
        push dx
        push ss
        pop es
        lea di, [bp - 8]
        call c1_glyph
        pop dx
        pop bx
        call c1_gbase           ; SI = cell origin
        mov di, si
        mov bh, bl
        and bh, 0x80            ; BH = XOR flag
        and bl, 3
        cmp byte [0x49], 6
        jne .c
        and bl, 1
.c:     mov ax, 0xB800
        mov es, ax
        xor si, si              ; SI = scan line within the cell
.ln:    mov al, [bp + si - 8]
        cmp byte [0x49], 6
        je .m6
        xor dx, dx              ; two bits per pixel: bit set -> colour, clear -> 0
        mov cx, 8
.ex:    shl al, 1
        sbb ah, ah
        and ah, bl
        shl dx, 2
        or dl, ah
        loop .ex
        mov ax, dx
        xchg al, ah             ; leftmost four pixels first
%ifdef BUG_C1_GLYPH_BYTE_ORDER
        xchg al, ah             ; RED fixture: the two bytes of a mode 4/5 glyph row swapped
%endif
        or bh, bh
        jnz .x4
        mov [es:di], ax
        jmp short .nx
.x4:    xor [es:di], ax
        jmp short .nx
.m6:    test bl, bl
        jnz .m6a
        xor al, al
.m6a:   or bh, bh
        jnz .x6
        mov [es:di], al
        jmp short .nx
.x6:    xor [es:di], al
.nx:    test si, 1              ; even scan line -> odd bank (+2000h); odd -> next even line (-2000h + 80)
        jnz .odd
        add di, 0x2000
        jmp short .nl
.odd:   add di, 0xE050
.nl:    inc si
        cmp si, 8
        jb .ln
        mov sp, bp
        pop es
        popa
        ret

c1_gread:                       ; DX = row/col -> AL = the character whose 8x8 pattern matches the cell (0 if none).  Clobbers all but BP/DS.
        push bp
        mov bp, sp
        sub sp, 16
        call c1_gbase
        mov di, si
        mov ax, 0xB800
        mov es, ax
        xor si, si
.rl:    cmp byte [0x49], 6
        je .r6
        mov ax, [es:di]
        xchg al, ah
        mov dx, ax
        xor al, al
        mov cx, 8
.cp:    rol dx, 2               ; top pixel pair -> bits 1-0; any non-zero pixel sets the glyph bit
        mov ah, dl
        and ah, 3
        cmp ah, 1
        cmc
        rcl al, 1
        loop .cp
        jmp short .rs
.r6:    mov al, [es:di]
.rs:    mov [bp + si - 8], al
        test si, 1
        jnz .odd
        add di, 0x2000
        jmp short .nl
.odd:   add di, 0xE050
.nl:    inc si
        cmp si, 8
        jb .rl
        xor dl, dl              ; candidate code
.m:     mov al, dl
        push ss
        pop es
        lea di, [bp - 16]
        call c1_glyph
        push ss
        pop ds
        lea si, [bp - 16]
        lea di, [bp - 8]
        mov cx, 4
        repe cmpsw
        mov ax, 0x40
        mov ds, ax              ; (MOV leaves the flags alone)
        je .found
        inc dl
        jnz .m
        xor dl, dl
.found: mov al, dl
        mov sp, bp
        pop bp
        ret

; c1_font (the 8x8 font, codes 00h-7Fh) is at F000:FA6E since M15 L0: src/core/entries.asm
c1_zero8: times 8 db 0
%endif

%ifndef NO_C1_1F                ; the INT 1Fh table: 128 blank glyphs for 80h-FFh until GRAFTABL or a program installs its own
%ifdef M19_BASEMEM
; c1_1f_empty is in src/core/basemem.asm: its first 512 bytes are the reserved half of the zero block there (0.94)
%else
c1_1f_empty:
        times 1024 db 0
%endif
%endif

; ---------------------------------------------------------------------------------------------------------------------------------------------------------------
vid_init:                       ; POST, only when INT 10h is still ours: find the adapter, point INT 1Dh/1Fh at our tables, set VID_BI, set the first mode (3, or 7 on an MDA)
        mov ax, 0x40
        mov ds, ax
        mov dx, 0x3B4
        call crtc_probe
        mov cl, 0
        jne .nm
        or cl, 1                ; MDA found
.nm:    mov dx, 0x3D4
        call crtc_probe
        jne .nc
        or cl, 2                ; CGA found
.nc:    mov al, 0x14            ; CMOS equipment says mono (11) and both answer: mono wins; else colour first
        call cmos_rd
        and al, 0x30
        cmp al, 0x30
        jne .col
        test cl, 1
        jnz .mono
.col:   test cl, 2
        jnz .cga
        test cl, 1
        jnz .mono
        mov byte [0x49], 0xFF   ; no display: BDA marks it, INT 10h ignores everything
        ret
.mono:
%ifndef BUG_C1_NOEQ
        or byte [0x10], 0x30    ; 40:10 bits 5-4 = 11: the mode set picks the MDA from them (cmos_apply rewrites the word later from the same facts)
%endif
        mov al, 7
        jmp short .go
.cga:   mov al, [0x10]
        and al, 0xCF
        or al, 0x20             ; 10: 80x25 colour
        mov [0x10], al
        mov al, 3
.go:    PV mov byte [VID_BI], 1
        push ax
        xor bx, bx
        mov es, bx
        mov word [es:0x74], c1_vpt_tab
        mov word [es:0x76], 0xF000
%ifndef NO_C1_1F
        mov word [es:0x7C], c1_1f_empty
        mov word [es:0x7E], 0xF000
%endif
        pop ax
%ifndef M17_NO_PRTSC
        mov byte [0x84], 24     ; M17 B2-04 (prior-art trap 5): 40:84 = rows - 1, as the AT POST leaves it; INT 05h prints 40:84 + 1 rows. Only here (POST, built-in video): a video ROM sets its own
%endif
        call c1_setmode
        ret

%endif
