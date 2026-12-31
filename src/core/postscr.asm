; SPDX-License-Identifier: MIT
; Atlas 286, 0.94: the POST report, the boot menu's box and the marked error lines. Grown from Option D, the "Atlas compact POST report" the owner chose
; (D366; Datum RESEARCH/ATLAS286-POST-DESIGN-BRIEF-OPTION-D-2026-11-26.md). Atlas's own design for an 80x25 code page 437 text screen; no other BIOS's
; screen or layout was looked at (D197, D345). Assembled only with POST_SCREEN (src/core/rom.asm); -DM20_NO_UI builds POST without a byte of it.
;
; THE REPORT is PS_ROWS rows in four groups with a blank row between them (system, memory, drives, ports and settings), under a title bar and over a rule.
; Every row uses the same columns: a label and a value from the left edge, a second pair from the middle. The first three groups' names are drawn when POST
; has a screen; the last group is drawn when POST is done, under as many drives as there are, so no name ever moves. The values come in as POST finds them:
;   - most of them ARE POST's own lines. puts looks its string up in ps_lines; a line that has a place in the report goes there instead of to the cursor, less
;     the words the report already says, up to its line feed. The memory test's counter counts in the report that way. COM1 gets every character of every
;     line, in the old order: putc sends it there first, and ps_ch only decides where the screen copy goes;
;   - a few lines that only say a check of the board's own logic passed (A20 gate, keyboard controller) go to COM1 only;
;   - what no line says (processor, drive types, ports, boot order) is read by ps_fin from what POST already holds, just before the DEL window.
; EVERY OTHER LINE, so every warning, fault and new message, is printed under the report as before: a line is only taken off the screen by being named
; in ps_lines. A line post_say knows (src/core/postcodes.asm) is also marked: yellow for a warning, a red bar when the machine stops; without colour
; bright, and a reverse bar.
; The report is ordinary text above the cursor: it stays when the boot begins and scrolls up with what DOS prints (D362).
;
; The report needs 80-column text on page 0 (modes 2, 3, 7). If the text already there (a video card's sign-on) leaves too few rows, the screen scrolls up
; just enough. An add-in card's ROM may scroll the screen, clear it or change the mode: each time a line is to be placed the title is looked for, upward from
; where it was; when it is gone, the report is over (PS_ON = 0) and POST's lines are printed as plain lines again.
; Mode 7 and mode 2 (80x25 with the colour signal off) use normal, bright and reverse only.
; State: PS_* in the private block's POST scratch (priv.inc), zero again before the boot. A machine without the block reads FFh there: no report.
%ifdef POST_SCREEN
%ifndef ATLAS_BOARD
%fatal "the board profile names no ATLAS_BOARD (boards/<b>/profile.inc)"
%endif
PSC_L   equ 0                   ; label column, the one POST's lines and DOS start in; the right half is 40 columns on
%ifndef POSTWORDS_ON
PSC_V   equ 17                  ; value column
%else
PSC_V   equ 18                  ; value column: one blank after the longest label, "Quick memory test"
%endif
%ifdef ATLAS_ATAPI
PS_FREE equ 8                   ; rows kept free under the report: up to three more drives, the key line, the cursor and room for a warning or two
%else
PS_FREE equ 6                   ; (one more drive)
%endif
; rows
PSR_CPU equ 3
PSR_CS  equ 4
PSR_MEM equ 6
PSR_MT  equ 7
PSR_FA  equ 9                   ; A: and B:
PSR_HD  equ 10                  ; hard disk 1 and the ATAPI devices get a row under it when POST finds one (ps_line), and what is below, still empty, moves down
PSR_IO  equ 12
PSR_BO  equ 13
PS_ROWS equ 15                  ; the last one is the rule
PSR_AT  equ 25                  ; no row of the screen: "an ATAPI device" in ps_lines
; a place = row * 2, + 1 for the right half
%define PSP(r, h) ((r) * 2 + (h))
PS_NONE equ 0xFF                ; COM1 only
PS_NOWH equ 0xFFFF              ; PS_DI: no cell, the characters go to COM1 only (0 is the screen's first cell)
PS_WID  equ 62                  ; the longest value shown

; attributes: 0 title, 1 label, 2 value, 3 warning and keys, 4 stop, 5 box, 6 its choice, 7 a key's name in it
ps_acol: db 0x1F, 0x0B, 0x0F, 0x0E, 0x4F, 0x70, 0x1F, 0x71
%ifdef POSTWORDS_ON
        db 0x0F                 ; 8: the words of the key line
%endif
ps_amon: db 0x70, 0x07, 0x0F, 0x0F, 0x70, 0x07, 0x70, 0x0F
%ifdef POSTWORDS_ON
        db 0x07
%endif

ps_in:                          ; -> DS = 0, ES = text segment, CS:BX = the attributes, DI = column 0 of the cursor's row; ZF set = 80-column text on page 0. Uses AX
        cld
        xor ax, ax
        mov ds, ax
        mov ax, 0xB800
        mov bx, ps_amon
        cmp byte [0x449], 7
        jne .c
        mov ah, 0xB0
        jmp short .m
.c:     cmp byte [0x449], 2
        je .m
        mov bx, ps_acol
        cmp byte [0x449], 3
        jne .x
.m:     mov es, ax
        mov al, 160
        mul byte [0x451]
        mov di, ax
        cmp byte [0x462], 0
.x:     ret

ps_off: push si                 ; display off / on around a bulk write to a CGA's memory, under Setup's rule (only while Atlas's own INT 10h drives the card)
        mov si, c1_snow_off
        jmp short ps_onx
ps_on:  push si
        mov si, c1_snow_on
ps_onx: push ds
        push word 0
        pop ds
        cmp word [0x42], 0xF000
        jne .z
        push word 0x40
        pop ds
        call si
.z:     pop ds
        pop si
        ret

ps_at5: mov al, 5               ; the attribute of a box
        jmp short ps_attr
ps_at2: mov al, 2               ; the attribute of a value
ps_attr:                        ; AL = index -> AL = the attribute, also V_ATTR (DS = 0)
        cs xlatb
        mov [V_ATTR], al
        ret

ps_loc:                         ; the report on the screen -> as ps_in, but DI = its first cell; CF set = there is none
        push dx
        PV cmp byte [PS_ON], 0xA5
        jne .no
        call ps_in
        jne .gone
        PV mov dl, [PS_ROW]
        mov al, 160
        mul dl
        mov di, ax
%ifdef BUG_M20_NOLOOK           ; RED fixture: the title is not looked for, so values land on whatever is there now
        jmp short .f
%endif
.l:     mov ax, [es:di]
        cmp ax, 'A' | 0x7000
        je .f
        cmp ax, 'A' | 0x1F00
        je .f
        sub di, 160
        dec dl
        jns .l
.gone:  PV mov byte [PS_ON], 0
.no:    stc
        pop dx
        ret
.f:     PV mov [PS_ROW], dl
        clc
        pop dx
        ret

ps_open:                        ; in place of printing the banner line: the report's frame, with the banner as its title. Uses AX, SI
        pusha
        push ds
        push es
        call ps_in
        jne .old
        mov dh, [0x451]
        cmp byte [0x450], 1     ; a line left unfinished stays above
        cmc
        adc dh, 0
        mov al, dh
        sub al, 25 - PS_ROWS - PS_FREE
        jbe .fit
        mov dh, 25 - PS_ROWS - PS_FREE
        pusha
        mov ah, 0x06            ; too few rows under what is there: scroll it up, just enough
        mov bh, 0x07
        xor cx, cx
        mov dx, 0x184F
        int 0x10
        popa
.fit:   PV mov byte [PS_ON], 0xA5
        PV mov [PS_ROW], dh
        PV cmp byte [PS_ON], 0xA5
        jne .old                ; no private block (base memory under 640 KB): the report could not be filled in, so plain lines
        mov al, 160
        mul dh
        mov di, ax
        add dh, PS_ROWS
        xor dl, dl
        push bx
        call ps_cur             ; the cursor under the report
        pop bx
        call ps_off
        push di
        mov al, 0
        call ps_attr
        mov cx, 80
        call vblank
        sub di, PS_BDL * 2      ; the title's right end: what the ROM is for
        mov si, s_psbd
        call vstr
        call ps_at2
        mov cx, (PS_ROWS - 2) * 80
        call vblank
        mov al, 1
        call ps_attr
        mov cx, 80
        mov al, 0xC4
        call vfill
        pop di
        mov bp, ps_tab          ; the labels of the first three groups
.l:     call ps_lab
        add bp, 5
        cmp bp, ps_tab2
        jb .l
        push di
        add di, 160 + PSC_L * 2 ; under the title, who it is
        mov si, s_pstag
        call vstr
        pop di
        call ps_on
        mov cx, PS_WID << 8
        call ps_fld
.old:   mov si, s_banner
        call puts
ps_out: pop es
        pop ds
        popa
        ret

ps_lab: mov al, 1               ; the label of the entry BP of ps_tab, DI = the report's first cell (kept). Uses AX, SI
        call ps_attr
        push di
        mov al, [cs:bp]
        call ps_place
        mov si, [cs:bp + 1]
        call vstr
        pop di
        ret

ps_rule:                        ; DI = the report's first cell -> the first cell of its rule; CF set = it is gone
        add di, (PS_ROWS - 1) * 160
.r:     cmp byte [es:di], 0xC4
        je .x                   ; (CF clear)
        add di, 160
        cmp di, 4000
        jb .r
        stc
.x:     ret

ps_val: call ps_place           ; the same -> DI = the cell of its value
ps_vc:  add di, (PSC_V - PSC_L) * 2
        ret
ps_place:                       ; AL = place, DI = the report's first cell -> DI = the cell of its label (PSC_L = 0). Uses AX
        mov ah, 80
        mul ah
        add di, ax
        ret

ps_fld:                         ; the next line goes to cell DI (PS_NOWH = nowhere): skip its first CL characters, show CH at most. Keeps every register
        PV mov byte [PS_F], 0xA1
ps_fl2: push ds
        push cx
        PDS
        neg ch
        mov [PS_W], ch
        mov [PS_SK], cl
        mov [PS_DI], di
        mov word [PS_SUF], 0
        pop cx
        pop ds
        ret

ps_line:                        ; from puts, SI = the string: is it a line with a place in the report? Keeps every register
        pusha
        push ds
        push es
        mov bp, ps_lines
.l:     cmp si, [cs:bp]
        je .f
        add bp, 4
        cmp bp, ps_linese
        jb .l
        jmp ps_out
.f:     mov dh, bl              ; DL = the hard disk's number (s_hd), DH = the ATAPI device's (s_atp)
        push dx
        call ps_loc
        pop dx
        jc .out
        mov cl, [cs:bp + 3]
        mov ch, PS_WID
        mov al, [cs:bp + 2]
        push ax
        cmp al, PS_NONE
        jne .p
        mov di, PS_NOWH
        jmp short .o
.p:
%ifdef ATLAS_ATAPI
        cmp al, PSP(PSR_AT, 0)
        jne .p1
        mov bp, s_psat0
        test dh, dh
        jz .new
        mov bp, s_psat1
        jmp short .new
.p1:
%endif
        cmp al, PSP(PSR_HD, 0)
        jne .q
        test dl, dl
        jz .q
        mov bp, s_pshd1
.new:                           ; a drive most machines do not have, BP = its label: a new row under the drives so far
        cmp byte [0x451], 24
        jae .pl                 ; no room: an ordinary line
        call ps_rule
        jnc .g
.pl:    pop ax
        jmp .out
.g:     sub di, (PS_ROWS - 1 - PSR_HD - 1) * 160
        push cx
        push bp
        push di
        mov ax, di
        mov bl, 160
        div bl
        call ps_dn
        call ps_in
        pop di
        pop si
        mov al, 1
        call ps_attr
        push di
        call vstr
        pop di
        pop cx
        call ps_vc
        jmp short .o
.q:     call ps_val
.o:     call ps_fld
        pop ax
%ifndef POSTWORDS_ON
        cmp al, PSP(PSR_MT, 0)  ; the memory test: which one, behind the result
        jne .nm
        mov ax, s_psqk
        cmp si, s_mtq
        je .sf
        mov ax, s_psth
        cmp si, s_mtt
        jne .out
.sf:    PV mov [PS_SUF], ax
        jmp short .out
.nm:
%else
        cmp al, PSP(PSR_MT, 0)  ; the memory test: which one, in the label
        jne .nm
        mov bp, s_psqk
        cmp si, s_mtq
        je .lb
        mov bp, s_psth
        cmp si, s_mtt
        jne .out                ; "Skipped at": the label the count before it left
.lb:    mov al, 1
        call ps_attr
        sub di, (PSC_V - PSC_L) * 2
        mov si, bp
        call vstr
        jmp short .out
.nm:
%endif
        cmp al, PSP(PSR_HD, 0)
        jne .out
%ifndef POSTWORDS_ON
        mov ax, 1               ; a hard disk: its name behind the size
        jmp short .sf
%else
        PV mov word [PS_SUF], 1 ; a hard disk: its name behind the size
%endif
.out:   jmp ps_out
%ifndef POSTWORDS_ON
ps_name:                        ; the end of a line: the text SI, or SI = 1: two blanks and the disk's name, from the IDENTIFY data the driver has just read (words 27-46, byte-swapped)
        dec si
        jz .n
        inc si
        jmp vstr
.n:     add di, 4
%else
ps_name:                        ; the end of a hard disk's line: two blanks and the disk's name, from the IDENTIFY data the driver has just read (words 27-46, byte-swapped)
        add di, 4
%endif
        mov si, 0x600 + 54
        mov cx, 20
.m:     lodsw
        call ro_hdu.p
        loop .m
        ret

ps_cs:                          ; the chipset's own line comes next. Keeps every register
        pusha
        push ds
        push es
        call ps_loc
        jc ps_line.out
        mov al, PSP(PSR_CS, 0)
        mov cx, PS_WID << 8 | 9 ; less "Chipset: "
        call ps_val
ps_flo: call ps_fld
        jmp ps_out

ps_ch:                          ; from putc, AL = the character: CF set = it is part of a line the report has taken (and is on the screen now, if it belongs there)
        push ds
        pusha
        PDS
        mov ah, [PS_F]          ; A1h = up to the next line feed, A2h = until the boot menu closes; 0, or FFh without a private block = nothing taken
        cmp ah, 0xA1
        jb .n
        cmp ah, 0xA2
        ja .n
        cmp al, 10
        jne .c
        cmp ah, 0xA2
        je .t
        mov byte [PS_F], 0
        mov si, [PS_SUF]
        mov di, [PS_DI]
        test si, si
        jz .t
        push es
        push di
        call ps_in
        call ps_at2
        pop di
        call ps_name
        pop es
.c:     cmp al, ' '
        jb .t
%ifdef POSTWORDS_ON
        cmp al, ','             ; a hard disk's "81 MB, CHS" reads "81 MB  CHS" here; COM1 keeps the comma
        jne .nk
        cmp word [PS_SUF], 1
        jne .nk
        mov al, ' '
.nk:
%endif
        dec byte [PS_SK]
        mov cl, [PS_SK]
        cmp cl, [PS_W]
        jb .t
        cmp cl, 0xFF            ; a value starts with a capital
        jne .nc
        cmp al, 'a'             ; (a letter or a digit)
        jb .nc
        sub al, 32
.nc:
        mov di, [PS_DI]
        cmp di, PS_NOWH
        je .t
        add word [PS_DI], 2
        push es
        push di
        push ax
        call ps_in
        pop ax
        pop di
        pushf
        cmp word [0x42], 0xF000
        jne .s
        push word 0x40
        pop ds
        call c1_sync
.s:     stosb                   ; the character only: the cell has its attribute
        POPF_I
        pop es
.t:     stc
        jmp short .x
.n:     clc
.x:     popa
        pop ds
        ret

ps_step:                        ; floppy step test, SI = the result, BL = the drive. A pass: the drive moved its head and found track 0, so "OK" beside its
        cmp si, s_fpp1          ; type, and the test's own line goes to COM1. Keeps every register
        jne .x
        pusha
        push ds
        push es
        push bx
        call ps_loc
        pop cx                  ; CL = the drive
        jc ps_out
        call ps_at2
        mov al, cl
        add al, PSP(PSR_FA, 0)
        call ps_val
        test cl, cl
        jnz .b
        call pv_fa
        jmp short .k
.b:     call pv_fb
.k:     mov si, s_psok
        call vstr
        mov di, PS_NOWH
        jmp ps_flo
.x:     ret

ps_fin:                         ; just before the key line: the values no line of POST gives, and a word where nothing came. Keeps every register
        pusha
        push ds
        push es
        call ps_loc
        jc ps_out
        call ps_off
        mov bp, ps_tab
.l:     cmp bp, ps_tab2
%ifdef POSTWORDS_ON
%ifndef BUG_M20_RELABEL          ; RED fixture: the last pass writes the first names again, "Memory test" over the longer label ("Memory testy test")
        jb .nl                  ; the first three groups' names are on the screen already, and the memory test's by now says which test ran
%endif
%endif
        jne .g
        call ps_rule            ; the last group: right above the rule, wherever the drives have put it
        jc .e
        sub di, (PS_ROWS - 1) * 160
.g:     call ps_lab
.nl:    pusha
        call ps_at2
        mov al, [cs:bp]
        call ps_val
        cmp byte [es:di], ' '
        jne .k                  ; POST's own line is there
        mov si, u_none
        call [cs:bp + 3]
.k:     popa
        add bp, 5
        cmp bp, ps_tabe
        jb .l
.e:
%ifdef BUG_M20_JUMP             ; RED fixture: a row goes when POST ends, and what is under it moves up
        mov al, PSR_FA
        call ps_up
%endif
        call ps_on
        jmp ps_out

; ---- value routines: DS = 0, ES = video, DI at the value, attribute set, SI = "None"; any register may change ----
pv_cpu: pushf                   ; a 286 keeps FLAGS bits 14-12 at 0 in real mode, a 386 and later lets them be set
        pop ax
        push ax
        or ah, 0x70
        push ax
        POPF_I
        pushf
        pop ax
        POPF_I
        mov si, s_ps386
        test ah, 0x70
        jnz pv_none
        mov si, s_ps286
        call vstr
%ifdef M15_A1
        PV mov al, [SPD_CUR]    ; the speed line as POST set it this boot (bit 7 valid, bit 2 set = fast), in Setup's words
        test al, 0x80
        jz pv_x
        add di, 4
        mov si, u_spdslow
        test al, 4
        jz pv_none
        mov si, u_spdfast
%else
        ret
%endif
pv_none: jmp vstr
pv_fpu: PV cmp byte [FPU_FLG], 0
        je pv_none
        mov si, s_ps287
        jmp short pv_none
pv_cm:  mov si, s_pssee
        PV test byte [CMOS_ST], 0xF7    ; what cmos_post had to do; bit 3 is the monitor turned off, not a fault of the settings
        jnz .s
        mov si, s_psval
.s:     jmp short pv_none
pv_nr:  mov si, s_psnr
        jmp short pv_none
pv_fa:  PV mov al, [FD_TYPEA]   ; the types fd_init took from CMOS 10h, named from Setup's list
        jmp short pv_fd
pv_fb:  PV mov al, [FD_TYPEA + 1]
pv_fd:  mov bx, en_flop
        jmp vval.en
pv_boot: mov al, 0x39           ; Setup's "Boot order" item as CMOS holds it
        call cmos_rd
%ifdef BBOOT_ON
        and al, 3
%endif
        mov bx, en_boot
        jmp vval.en
pv_ser: mov si, 0x400           ; the port bases POST left in the BDA: 40:00 COM, 40:08 LPT
        mov cx, 4
        jmp short pv_pt
pv_par: mov si, 0x408
        mov cx, 3
pv_pt:  mov bx, di
.l:     lodsw
        test ax, ax
        jz .n
        mov dx, ax
        shl dx, 4
        push cx
        mov cx, 3               ; three hex digits
.h:     rol dx, 4
        mov al, dl
        and al, 0x0F
        cmp al, 10
        sbb al, 0x69
        das
        call vch
        loop .h
        pop cx
%ifdef POSTWORDS_ON
        mov al, 'h'
        call vch
        inc di                  ; two blanks, one with four serial ports: the fourth has no room for a second
        inc di
        cmp word [0x406], 0
        jne .n
%endif
        inc di
        inc di
.n:     loop .l
        mov si, u_none
        cmp bx, di
        je pv_none
pv_x:   ret

ps_say:                         ; from post_say, BX = the condition's row, AL = 3 (a warning) or 4 (a halt): the line in its colour, and what to try. Uses AX, SI
        call ps_mark
        mov si, [cs:bx + 4]
                                ; falls into ps_hint
ps_hint:                        ; from post_say, SI = the text just printed: what to try, on the next line. On the screen only. Keeps every register
        pusha
        push ds
        push es
        mov bp, ps_hints - 4
.l:     add bp, 4
        cmp bp, ps_hintse
        jae .x
        cmp si, [cs:bp]
        jne .l
        call ps_in
        jne .x
        cmp byte [0x451], 24    ; on the last row: make room
        jb .r
        push bx
        mov al, 0
        call ps_up
        pop bx
        sub di, 160
.r:     call ps_at2
        mov si, [cs:bp + 2]
        call vstr
        mov dx, [0x450]
        inc dh
        call ps_cur
.x:     jmp ps_out
ps_dn:  mov ah, 0x07            ; the rows from AL down move down one, and the cursor with them; the new row is for bright values. Uses AX, BX, CX, DX
        mov bx, 0x0F01
        jmp short ps_sc
ps_up:  mov ah, 0x06            ; the same, up
        mov bx, 0x07FF
ps_sc:  mov ch, al
        xor cl, cl
        mov dx, 0x184F
        mov al, 1
        push bx
        int 0x10
        pop bx
        mov dx, [0x450]
        add dh, bl
ps_cur: mov bh, 0               ; the cursor to DH, DL
        mov ah, 0x02
        int 0x10
        ret

ps_mark:                        ; AL = attribute index: colour the line just printed. Text modes only. Keeps every register
        pusha
        push ds
        push es
        push ax
        call ps_in
        pop ax
        jne .x
        cs xlatb
        cmp byte [0x450], 0     ; not 0: the line is not finished yet, its end keeps the colour
        jne .r
        sub di, 160
        jb .x
.r:
        call ps_off
        mov cx, 80
.l:     inc di
        stosb
        loop .l
        call ps_on
.x:     jmp ps_out

ps_keys:                        ; the key line has just been printed: DEL and F10 marked in it, and how to hold the screen beside it. Keeps every register
        pusha
        push ds
        push es
%ifdef POSTWORDS_ON
        mov al, 8               ; the key line: its words white, then its keys yellow (without colour: normal and bright)
        call ps_mark
%endif
        call ps_in
        jne .x
        call ps_at2
        sub di, PS_HL * 2
        mov si, s_pshold
        call vstr
        mov al, 3
        call ps_attr
%ifndef POSTWORDS_ON
        sub di, 160 - 13    ; the attributes of "DEL" at column 6
        call .a
        add di, (26 - 9) * 2    ; "F10" at column 26
        call .a
.x:     jmp ps_out
.a:     mov cx, 3
%else
        sub di, 160 - 1         ; the attributes of "[DEL]" at column 0
        call .a
        add di, (23 - 5) * 2    ; "[F10]" at column 23
        call .a
.x:     jmp ps_out
.a:     mov cx, 5
%endif
.a1:    stosb
        inc di
        loop .a1
        ret
ps_unh:                         ; the DEL window is over: Shift holds nothing any more, so the hint goes. Keeps every register
        pusha
        push ds
        push es
        call ps_in
        jne .x
        sub di, PS_HL * 2
        mov cx, PS_HL
        mov ax, 0x0720
        rep stosw
.x:     jmp ps_out

; ---- the screen kept and put back (Setup, boot menu), at 0:7C00, where nothing lives until INT 19h ----
scr_save:                       ; Keeps every register
        pusha
        push ds
        push es
        call ps_in
        call ps_off
        push es
        push ds
        pop es
        pop ds
        xor si, si
        mov di, 0x7C00
        jmp short scr_cp
scr_rest:
        pusha
        push ds
        push es
        call ps_in
        call ps_off
        mov si, 0x7C00
        xor di, di
scr_cp: mov cx, 2000
        rep movsw
        call ps_on
        jmp ps_out

; ---- the boot menu's box. The menu's lines are the ones COM1 gets; the report's line taker puts them in the box ----
MN_L    equ 14                  ; left edge and inner width: every value of the right-hand column is under it
MN_W    equ 51
%strlen U_MNSL 'Seconds left: '
MN_T    equ 6                   ; the box's first row
mn_open:                        ; BL = the devices present (boot_menu). DS = 40h. Keeps every register
        pusha
        push ds
        push es
        push bx
        call ps_in
        pop bx
        jne .x
        test bl, bl
        jz .x                   ; nothing to choose
        call scr_save
        xor cx, cx              ; CL = how many
.n:     shr bl, 1
        adc cl, 0
        test bl, bl
        jnz .n
        mov [V_NF], cl
        mov byte [V_SEL], 1
        call ps_in
        call ps_off
        call ps_at5
        mov ch, [V_NF]
        add ch, 5
        mov cl, MN_W
        mov dx, MN_T << 8 | MN_L
        call ubox
        mov al, [V_NF]
        add al, MN_T + 4
        mov ah, MN_L + 2
        call vat
        mov si, u_mnk
        push di
        call vstr
        pop di
        mov al, 7
        call ps_attr
        mov cx, MN_W - 1
        call vkeys
        call ps_at5
        mov al, [V_NF]
        add al, MN_T + 5
        mov ah, MN_L + 2
        call vat
        mov si, u_mns
        call vstr
        call ps_on
        PV mov byte [PS_F], 0xA2
        mov al, 0               ; the title line
        call mn_at
.x:     jmp ps_out
mn_ok:  PV cmp byte [PS_F], 0xA2        ; ZF set = the box is up
        ret
mn_at:                          ; the next characters go to line AL of the box (0 title, 1.. items). Nothing without a box. Keeps every register
        pusha
        push ds
        push es
        call mn_ok
        jne .x
        cmp al, 1
        cmc
        adc al, MN_T + 1
        mov ah, MN_L + 2
        call vat
.d:     mov cx, MN_W << 8
        call ps_fl2
.x:     jmp ps_out
mn_off: pusha                   ; the next characters go to COM1 only
        push ds
        push es
        mov di, PS_NOWH
        jmp short mn_at.d

mn_sel:                         ; the chosen item marked, and the seconds left: AX = ticks to go
        pusha
        push ds
        push es
        call mn_ok
        jne .x
        push ax
%ifndef BUG_M20_MNSNOW          ; RED fixture: the repaint of every tick lands in the picture, which snows on a CGA
        mov dx, [0x63]          ; wait for the start of a vertical retrace: this runs at every tick. Bounded: a card that never says so costs a few ms
        add dl, 6
        mov cx, 0x3000
.v0:    in al, dx
        test al, 8
        loopnz .v0              ; one already running is let go
        jcxz .vd
.v1:    in al, dx
        test al, 8
        loopz .v1
.vd:
%endif
        call ps_in
        call ps_at5
        mov al, [V_NF]
        add al, MN_T + 5
        mov ah, MN_L + 2 + U_MNSL
        call vat
        pop ax
        mov cl, 18
        div cl
        xor ah, ah
        push bx
        call vdec
        pop bx
        mov al, ' '
        call vch
        mov cl, [V_NF]
.l:     mov al, 5
        cmp cl, [V_SEL]
        jne .a
        inc ax
.a:     cs xlatb
        push ax
        mov al, cl
        add al, MN_T + 2
        mov ah, MN_L + 1
        call vat
        pop ax
        push cx
        mov cx, MN_W
.c:     inc di
        stosb
        loop .c
        pop cx
        dec cl
        jnz .l
.x:     jmp ps_out
mn_close:                       ; the screen as it was
        call mn_ok
        jne ps_step.x
        PV mov byte [PS_F], 0
%ifdef BUG_M20_NOREST           ; RED fixture: the box stays on the screen
        ret
%else
        jmp scr_rest
%endif

; ---- data ----
%macro PSE 4                    ; row, half, label, value routine (only when no POST line has filled the value)
        db PSP(%1, %2)
        dw %3, %4
%endmacro
%macro PSL 3                    ; a POST line that belongs in the report: its (first) string, its place, the characters the label says already
        dw %1
        db %2, %3
%endmacro
ps_tab: PSE PSR_CPU, 0, s_pscpu, pv_cpu
        PSE PSR_CPU, 1, s_psfpu, pv_fpu
        PSE PSR_CS, 0, s_pscs, pv_none
        PSE PSR_MEM, 0, s_psbase, pv_none
        PSE PSR_MEM, 1, s_psext, pv_none
        PSE PSR_MT, 0, u_post, pv_nr
        PSE PSR_FA, 0, s_psfa, pv_fa
        PSE PSR_FA, 1, s_psfb, pv_fb
        PSE PSR_HD, 0, s_pshd0, pv_none
ps_tab2: PSE PSR_IO, 0, s_psser, pv_ser          ; drawn by ps_fin
        PSE PSR_IO, 1, s_pspar, pv_par
        PSE PSR_BO, 0, u_boot, pv_boot
        PSE PSR_BO, 1, s_pscmos, pv_cm
ps_tabe:
ps_lines:
%ifdef BUG_M20_HIDE             ; RED fixture: a warning named here is off the screen
        PSL s_cmos_bad, PS_NONE, 0
%endif
        PSL s_base, PSP(PSR_MEM, 0), 21
        PSL s_ext, PSP(PSR_MEM, 1), 25
        PSL s_mtq, PSP(PSR_MT, 0), 21
        PSL s_mtt, PSP(PSR_MT, 0), 24
%ifdef UX08_ON
        PSL s_mtsp, PSP(PSR_MT, 0), 12
%endif
        PSL s_hd, PSP(PSR_HD, 0), 13
%ifdef ATLAS_ATAPI
        PSL s_atp, PSP(PSR_AT, 0), 9
%endif
        PSL s_cmos_ok, PS_NONE, 0       ; ps_fin says it
        PSL s_hd0, PS_NONE, 0
%ifndef M14_NO_G1               ; (the switched builds without the empty-channel test have no such text)
%ifndef BUG_G1_M13
        PSL s_flt, PS_NONE, 0
%endif
%endif
        PSL s_extinit, PS_NONE, 0
        PSL s_a20ok, PS_NONE, 0
        PSL s_sfheld, PS_NONE, 0
%ifndef M15_NO_KBR
%ifndef M17_NO_KBRLINE
        PSL s_kbrok, PS_NONE, 0
%endif
%endif
%ifdef M15_A1
        PSL s_spdslow, PS_NONE, 0       ; the speed is beside the processor
        PSL s_spdfast, PS_NONE, 0
        PSL s_spdlost, PS_NONE, 0       ; (the warning about the settings has its own line)
%endif
ps_linese:
%ifndef POSTWORDS_ON
s_psbd: db 'ROM for ', ATLAS_BOARD, 0
%else
s_psbd: db ATLAS_BOARD, 0
%endif
PS_BDL  equ $ - s_psbd - 1
        USTR s_pstag, 'Open-source PC/AT-compatible BIOS, written from scratch'
        USTR s_pscpu, 'Processor'
        USTR s_ps286, '80286'
        USTR s_ps386, '386 or later'
%ifndef POSTWORDS_ON
        USTR s_psfpu, 'Coprocessor'
%else
        USTR s_psfpu, 'Math coprocessor'
%endif
        USTR s_ps287, '80287'
        USTR s_pscs, 'Chipset'
        USTR s_psbase, 'Base memory'
        USTR s_psext, 'Extended memory'
        USTR s_psnr, 'Not run on a warm start'
        USTR s_psfa, 'Floppy A'
        USTR s_psfb, 'Floppy B'
        USTR s_pshd0, 'Hard disk 0'
        USTR s_pshd1, 'Hard disk 1'
%ifdef ATLAS_ATAPI
        USTR s_psat0, 'CD/Zip master'
        USTR s_psat1, 'CD/Zip slave'
%endif
        USTR s_psser, 'Serial ports'
        USTR s_pspar, 'Parallel ports'
        USTR s_pscmos, 'CMOS settings'
        USTR s_pssee, 'See below'
        USTR s_psval, 'Valid'
        USTR s_psok, ', OK'
%ifndef POSTWORDS_ON
        USTR s_psqk, ' (quick)'
        USTR s_psth, ' (thorough)'
%else
        USTR s_psqk, 'Quick memory test'
        USTR s_psth, 'Thorough test'       ; Setup's word; "Thorough memory test" does not fit the label column
%endif
        USTR s_htram, 'Switch off, reseat the memory, then try one bank at a time.'
        USTR s_htio, 'Switch off, then take out the cards one at a time.'
%ifndef NO_EXC_HANDLERS
%ifndef M17_NO_EXC
        USTR s_ht386, 'That program may need a 386. Restart without it.'
        USTR s_htdiv, 'If it happens again, restart without that program.'
%endif
%endif
        USTR s_htnb, 'Or restart, press DEL and check the boot settings.'
ps_hints:
        dw s_mtfat, s_htram, s_small, s_htram, s_nmipar, s_htram, s_nmiio, s_htio, s_nobootdev, s_htnb
%ifndef NO_EXC_HANDLERS
%ifndef M17_NO_EXC
        dw s_exc06, s_ht386, s_exc00, s_htdiv
%endif
%endif
ps_hintse:
        USTR s_pshold, 'Shift holds this screen'
PS_HL   equ 23                  ; its length
        USTR u_mnk, '\u\d Choose   Enter Boot   Esc Normal order'
        USTR u_mns, 'Seconds left: '
%endif
