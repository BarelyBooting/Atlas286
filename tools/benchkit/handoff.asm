; SPDX-License-Identifier: MIT
; HANDOFF.COM - Atlas 286 bench tool: audit the hardware state the BIOS left at the hand-off to the OS (M17 B3-11, the A1 test of the
; software evidence, section 0.4). Own code (D2), written from the M17 contract and public 8259A/8254/8237A/8042/MC146818 documentation.
; Build: nasm -f bin handoff.asm -o HANDOFF.COM   (cpu 286). Built and staged by tools/benchkit/mkcard.py; run by hand, never by RUNALL.
; The checks, the expected values and where each value comes from: docs/M17-B3-11-AUDITOR.md.
;
; Method: ports and memory only. No BIOS service is used to MEASURE anything; INT 11h and INT 12h are called only to compare the services' answers
; with the BDA words they report (the services are the thing under test there). Output is DOS write to STDOUT (redirect it: HANDOFF > A:\HO.TXT).
; Run it from a bare DOS boot: no CONFIG.SYS drivers, STACKS=0,0, no HIMEM, no TSR. DOS owns some vectors (INT 08h, 09h, 13h, 1Eh, 21h-2Fh, ...),
; so the IVT is classified and reported, and only the slave-PIC vectors (70h-77h), which a bare DOS with STACKS=0,0 leaves alone, are judged.
;
; One line per item:   <VERDICT> <ID> <details>      VERDICT is PASS, FAIL, INFO (reported, not judged) or NOMEAS (could not be measured;
; never a pass). Last line: RESULT FAIL <n>   or   RESULT NOFAIL, <n> NOMEAS  (NOFAIL is not PASS while anything was not measured).
; Exit code (ERRORLEVEL): 1 if any FAIL, else 0.
;
; What it changes, and puts back: the PIC OCW3 read selection (left on IRR, the state after initialisation); IRQ1's mask bit while the 8042
; command byte is read (restored to what was found); the CMOS index (left at 0Dh, NMI bit clear, as POST's nmi_rest leaves it); the byte
; 0000:04F0 (restored). With A20 open, the byte at FFFF:0500 (linear 1004F0h, the HMA) is overwritten: nothing above 1 MB is ever READ, so a
; parity-checked RAM card cannot raise IOCHK on an unwritten location. Never: a write to a DMA port, 60h, 61h, 71h, a PIT counter, an EOI.
;
; Test builds only: -DBUG_AUD_PICM judges the master IMR against itself (the RED drive of tests/test_m17_handoff.py: the planted mask
; must then go unreported).
        cpu 286
        bits 16
        org 0x100

%define IODELAY jmp short $+2

V_PASS      equ 0
V_FAIL      equ 1
V_INFO      equ 2
V_NOMEAS    equ 3

; ---- the contract (docs/M17-B3-11-AUDITOR.md gives the source of each)
EXP_PIC_M   equ 0xB8        ; master IMR: IRQ0, 1, 2 (cascade), 6 open; D143 T-04, D145 item 1, M17_NO_IRQ2CASCADE (floppy builds: both Atlas boards)
EXP_PIC_S0  equ 0xFD        ; slave IMR without a 287: IRQ9 open (INT 71h redirect), D145 item 1
EXP_PIC_S1  equ 0xDD        ; slave IMR with a 287: IRQ9 and IRQ13 open, D145 item 1
EXP_PIT0    equ 0x36        ; 8254 ch0 status bits 5-0: LSB then MSB, mode 3, binary (POST step 03h writes 36h)
EXP_PIT1    equ 0x14        ; 8254 ch1 status bits 5-0: LSB only, mode 2, binary (POST writes 54h, the refresh channel)
EXP_KBCCMD  equ 0x45        ; 8042 command byte: IRQ1 on, system flag, translate (POST M14 B5 writes 45h before the first key window)
EXP_RTCA    equ 0x26        ; RTC A without UIP: 32.768 kHz base, 1024 Hz rate (cmos.asm)
EXP_RTCB    equ 0x02        ; RTC B: BCD, 24 h, no interrupt enabled, no square wave, no DST (cmos.asm)

start:  cld
        mov si, s_banner
        call w_str
        call t_cpu
        call t_pic
        call t_pit
        call t_dma
        call t_kbc
        call t_a20
        call t_p61
        call t_rtc
        call t_bda
        call t_ivt
        ; ---- result
        mov di, lbuf
        mov si, s_result
        call l_str
        mov ax, [cnt + 2 * V_FAIL]
        or ax, ax
        jz .nofail
        mov si, s_rfail
        call l_str
        call l_dec
        jmp short .wr
.nofail:
        mov si, s_rnofail
        call l_str
        mov ax, [cnt + 2 * V_NOMEAS]
        call l_dec
        mov si, s_rnomeas
        call l_str
.wr:    call l_crlf_write
        xor al, al
        cmp word [cnt + 2 * V_FAIL], 0
        je .x
        mov al, 1
.x:     mov ah, 0x4C
        int 0x21

; =============================================================================================================== the items
; ---- CPU: real mode
t_cpu:  smsw ax
        mov bl, 0x01
        mov ah, 0x00
        mov si, id_msw
        mov dx, n_msw
        jmp chk                 ; AL = MSW low byte; PE (bit 0) must be clear

; ---- 8259A pair: IMR, ISR, IRR
t_pic:  cli
        in al, 0x21
        mov [m_imr], al
        in al, 0xA1
        mov [s_imr], al
        mov al, 0x0B            ; OCW3: read ISR
        out 0x20, al
        IODELAY
        in al, 0x20
        mov [m_isr], al
        mov al, 0x0B
        out 0xA0, al
        IODELAY
        in al, 0xA0
        mov [s_isr], al
        mov al, 0x0A            ; OCW3: read IRR (and leave it selected, the state after initialisation)
        out 0x20, al
        IODELAY
        in al, 0x20
        mov [m_irr], al
        mov al, 0x0A
        out 0xA0, al
        IODELAY
        in al, 0xA0
        mov [s_irr], al
        sti
        mov al, [m_imr]
%ifdef BUG_AUD_PICM
        mov ah, al              ; RED drive only: the master mask judged against itself
%else
        mov ah, EXP_PIC_M
%endif
        mov bl, 0xFF
        mov si, id_picm
        mov dx, n_picm
        call chk
        mov bx, 0x10            ; the slave's expectation follows the BIOS's own claim of a 287 (equipment word bit 1)
        call bda_w
        mov ah, EXP_PIC_S0
        mov dx, n_pics0
        test al, 2
        jz .nf
        mov ah, EXP_PIC_S1
        mov dx, n_pics1
.nf:    mov al, [s_imr]
        mov bl, 0xFF
        mov si, id_pics
        call chk
        mov al, [m_isr]
        xor ah, ah
        mov bl, 0xFF
        mov si, id_misr
        mov dx, n_isr
        call chk
        mov al, [s_isr]
        xor ah, ah
        mov bl, 0xFF
        mov si, id_sisr
        mov dx, n_isr
        call chk
        mov si, id_irr
        call l_new
        mov si, s_mst
        call l_str
        mov al, [m_irr]
        call l_hex8
        mov si, s_slv
        call l_str
        mov al, [s_irr]
        call l_hex8
        mov al, V_INFO
        jmp l_end

; ---- 8254: read-back status of the three counters (count latches are never touched)
t_pit:  cli
        mov al, 0xE2            ; read-back: latch status (bit 4 = 0), not count (bit 5 = 1), counter 0
        out 0x43, al
        IODELAY
        in al, 0x40
        mov [pit0], al
        mov al, 0xE4            ; counter 1
        out 0x43, al
        IODELAY
        in al, 0x41
        mov [pit1], al
        mov al, 0xE8            ; counter 2
        out 0x43, al
        IODELAY
        in al, 0x42
        mov [pit2], al
        sti
        mov al, [pit0]
        mov ah, EXP_PIT0
        mov bl, 0x3F
        mov si, id_pit0
        mov dx, n_pit0
        call chk
        mov al, [pit1]
        mov ah, EXP_PIT1
        mov bl, 0x3F
        mov si, id_pit1
        mov dx, n_pit1
        call chk
        mov si, id_pit2
        call l_new
        mov si, s_st
        call l_str
        mov al, [pit2]
        call l_hex8
        mov si, n_pit2
        call l_str
        mov al, V_INFO
        jmp l_end

; ---- 8237A pair: status (requests pending), page registers; the masks are write-only
t_dma:  in al, 0x08
        mov [d1st], al
        in al, 0xD0
        mov [d2st], al
        mov al, [d1st]
        xor ah, ah
        mov bl, 0xF0
        mov si, id_dma1
        mov dx, n_dmareq
        call chk
        mov al, [d2st]
        xor ah, ah
        mov bl, 0xF0
        mov si, id_dma2
        mov dx, n_dmareq
        call chk
        mov si, id_dmam
        call l_new
        mov si, n_dmam
        call l_str
        mov al, V_NOMEAS
        call l_end
        mov si, id_dmap
        call l_new
        mov si, s_pages
        call l_str
        mov si, pg_ports
.pg:    lodsb
        or al, al
        jz .pgd
        mov dl, al
        xor dh, dh
        in al, dx
        call l_hex8
        mov al, ' '
        stosb
        jmp short .pg
.pgd:   mov al, V_INFO
        jmp l_end

; ---- 8042: status, then the command byte (20h) with IRQ1 masked and interrupts off for the read
t_kbc:  in al, 0x64
        mov [kst], al
        mov ah, 0x04
        mov bl, 0x04
        mov si, id_kst
        mov dx, n_kst
        call chk
        mov al, [kst]
        xor ah, ah
        mov bl, 0x03
        mov si, id_kbuf
        mov dx, n_kbuf
        call chk
        test byte [kst], 1
        jnz .busy
        cli
        in al, 0x21
        mov [sav21], al
        or al, 0x02
        out 0x21, al
        mov cx, 0xFFFF
.w1:    in al, 0x64
        test al, 2
        jz .i0
        loop .w1
        jmp short .to
.i0:    mov al, 0x20
        out 0x64, al
        mov cx, 0xFFFF
.w2:    in al, 0x64
        test al, 1
        jnz .got
        loop .w2
.to:    mov al, [sav21]
        out 0x21, al
        sti
        mov si, id_kcmd
        call l_new
        mov si, n_kto
        call l_str
        mov al, V_NOMEAS
        jmp l_end
.got:   in al, 0x60
        mov [kcmd], al
        mov al, [sav21]
        out 0x21, al
        sti
        mov al, [kcmd]
        mov ah, EXP_KBCCMD
        mov bl, 0xFF
        mov si, id_kcmd
        mov dx, n_kcmd
        jmp chk
.busy:  mov si, id_kcmd
        call l_new
        mov si, n_kobf
        call l_str
        mov al, V_NOMEAS
        jmp l_end

; ---- A20: write the complement of 0000:04F0 at FFFF:0500 (the same address with A20 closed), then read 0000:04F0 back
t_a20:  push ds
        push es
        xor ax, ax
        mov ds, ax
        dec ax
        mov es, ax              ; ES = FFFFh
        cli
        mov bl, [0x04F0]
        mov bh, bl
        not bh
        mov [es:0x0500], bh     ; written, never read: nothing above 1 MB is read
        mov al, [0x04F0]
        mov [0x04F0], bl        ; put the low byte back whatever happened
        sti
        pop es
        pop ds
        mov si, id_a20
        call l_new
        cmp al, bh
        jne .open
        mov si, n_a20c
        call l_str
        mov al, V_PASS
        jmp l_end
.open:  mov si, n_a20o
        call l_str
        mov al, V_FAIL
        jmp l_end

; ---- port 61h: speaker off, IOCHK enabled, no latch set, refresh toggling; parity enable reported
t_p61:  in al, 0x61
        mov [p61], al
        xor ah, ah
        mov bl, 0x0B
        mov si, id_p61
        mov dx, n_p61
        call chk
        mov al, [p61]
        xor ah, ah
        mov bl, 0xC0
        mov si, id_p61l
        mov dx, n_p61l
        call chk
        mov si, id_p61p
        call l_new
        mov si, n_p61p
        test byte [p61], 4
        jnz .poff
        mov si, n_p61pon
.poff:  call l_str
        mov al, V_INFO
        call l_end
        mov ah, [p61]
        and ah, 0x10
        mov cx, 0xFFFF
.r:     in al, 0x61
        and al, 0x10
        cmp al, ah
        jne .tog
        loop .r
        mov si, id_p61r
        call l_new
        mov si, n_refno
        call l_str
        mov al, V_FAIL
        jmp l_end
.tog:   mov si, id_p61r
        call l_new
        mov si, n_refok
        call l_str
        mov al, V_PASS
        jmp l_end

; ---- RTC / CMOS: status A, B, C (reported), D, shutdown byte 0Fh; read only, index left at 0Dh
t_rtc:  mov al, 0x0A
        call rd_cmos
        mov ah, EXP_RTCA
        mov bl, 0x7F
        mov si, id_rtca
        mov dx, n_rtca
        call chk
        mov al, 0x0B
        call rd_cmos
        mov ah, EXP_RTCB
        mov bl, 0xFF
        mov si, id_rtcb
        mov dx, n_rtcb
        call chk
        mov al, 0x0F
        call rd_cmos
        xor ah, ah
        mov bl, 0xFF
        mov si, id_c0f
        mov dx, n_c0f
        call chk
        mov al, 0x0C
        call rd_cmos
        push ax
        mov si, id_rtcc
        call l_new
        mov si, s_val
        call l_str
        pop ax
        call l_hex8
        mov si, n_rtcc
        call l_str
        mov al, V_INFO
        call l_end
        mov al, 0x0D            ; last: the index stays at 0Dh
        call rd_cmos
        mov ah, 0x80
        mov bl, 0x80
        mov si, id_rtcd
        mov dx, n_rtcd
        jmp chk

; ---- BDA: equipment word against INT 11h and against the port tables; 40:13 against INT 12h; the tick
t_bda:  mov bx, 0x10
        call bda_w
        mov [equip], ax
        int 0x11                ; the service under test (not a measurement)
        mov [svc], ax
        mov si, id_equ
        call l_new
        mov si, s_bda10
        call l_str
        mov ax, [equip]
        call l_hex16
        mov si, s_int11
        call l_str
        mov ax, [svc]
        call l_hex16
        mov al, V_PASS
        mov dx, [svc]
        cmp dx, [equip]
        je .e1
        mov al, V_FAIL
.e1:    call l_end
        ; COM count: equipment bits 11-9 against the non-zero words at 40:00-40:06
        xor bx, bx
        mov cx, 4
        call cnt_nz
        mov ah, al              ; expected (the table)
        mov al, [equip + 1]
        shr al, 1
        and al, 7               ; got (the word)
        mov bl, 0xFF
        mov si, id_eqc
        mov dx, n_eqc
        call chk
        ; LPT count: bits 15-14 against 40:08-40:0C
        mov bx, 8
        mov cx, 3
        call cnt_nz
        mov ah, al
        mov al, [equip + 1]
        shr al, 6
        mov bl, 0xFF
        mov si, id_eql
        mov dx, n_eql
        call chk
        ; base memory
        mov bx, 0x13
        call bda_w
        mov [bmem], ax
        int 0x12                ; the service under test
        mov [svc], ax
        mov si, id_mem
        call l_new
        mov si, s_bda13
        call l_str
        mov ax, [bmem]
        call l_dec
        mov si, s_int12
        call l_str
        mov ax, [svc]
        call l_dec
        mov al, V_FAIL
        mov dx, [svc]
        cmp dx, [bmem]
        jne .m1
        cmp dx, 640
        ja .m1
        mov al, V_PASS
.m1:    call l_end
        ; the tick advances (IRQ0 alive, INT 08h running), bounded: 8 x 65,535 reads
        sti
        mov bx, 0x6C
        call bda_w
        mov dx, ax
        mov si, 8
.t0:    mov cx, 0xFFFF
.t1:    call bda_w
        cmp ax, dx
        jne .tok
        loop .t1
        dec si
        jnz .t0
        mov si, id_tick
        call l_new
        mov si, n_tickno
        call l_str
        mov al, V_FAIL
        jmp short .t2
.tok:   mov si, id_tick
        call l_new
        mov si, n_tickok
        call l_str
        mov al, V_PASS
.t2:    call l_end
        ; reported only: floppy and FPU bits of the word, CMOS 10h, the HD count, the reset flag, the key buffer
        mov si, id_binfo
        call l_new
        mov si, s_c10
        call l_str
        mov al, 0x10
        call rd_cmos
        call l_hex8
        mov al, 0x0D
        call rd_cmos            ; index back to 0Dh
        mov si, s_hd
        call l_str
        mov bx, 0x75
        call bda_w
        call l_hex8
        mov si, s_rst
        call l_str
        mov bx, 0x72
        call bda_w
        call l_hex16
        mov si, s_kbh
        call l_str
        mov bx, 0x1A
        call bda_w
        call l_hex16
        mov al, '/'
        stosb
        mov bx, 0x1C
        call bda_w
        call l_hex16
        mov al, V_INFO
        jmp l_end

; ---- IVT: a copy of 0:0-0:3FF, every vector classified; the slave-PIC vectors judged
t_ivt:  push ds
        xor si, si
        mov ds, si
        mov di, ivtc
        mov cx, 512
        cli
        rep movsw
        sti
        pop ds
        ; class counts
        xor bx, bx
        mov si, ivtc
        mov cx, 256
.c:     mov ax, [si + 2]
        mov dx, [si]
        add si, 4
        or dx, ax
        jnz .c1
        inc word [k_null]
        jmp short .cn
.c1:    cmp ax, 0xF000
        jne .c2
        inc word [k_f000]
        jmp short .cn
.c2:    cmp ax, 0xC000
        jb .c3
        inc word [k_rom]
        jmp short .cn
.c3:    cmp ax, 0xA000
        jb .c4
        inc word [k_vid]
        jmp short .cn
.c4:    inc word [k_ram]
.cn:    loop .c
        mov si, id_ivtk
        call l_new
        mov si, s_kf
        call l_str
        mov ax, [k_f000]
        call l_dec
        mov si, s_kr
        call l_str
        mov ax, [k_rom]
        call l_dec
        mov si, s_kv
        call l_str
        mov ax, [k_vid]
        call l_dec
        mov si, s_kram
        call l_str
        mov ax, [k_ram]
        call l_dec
        mov si, s_kn
        call l_str
        mov ax, [k_null]
        call l_dec
        mov al, V_INFO
        call l_end
        ; the RAM vectors by number (at most 32 listed)
        mov si, id_ivtr
        call l_new
        xor bx, bx
        xor dx, dx              ; DX = listed
.r:     mov ax, [ivtc + bx + 2]
        cmp ax, 0xA000
        jae .rn
        mov cx, [ivtc + bx]
        or cx, ax
        jz .rn
        cmp dx, 32
        jae .rn
        inc dx
        mov ax, bx
        shr ax, 2
        call l_hex8
        mov al, ' '
        stosb
.rn:    add bx, 4
        cmp bx, 0x400
        jb .r
        mov al, V_INFO
        call l_end
        ; INT 70h-77h: none into RAM or video memory (segment C000h or above)
        mov si, id_ivts
        call l_new
        mov si, s_bad
        call l_str
        xor dx, dx
        mov bx, 0x70 * 4
.s:     cmp word [ivtc + bx + 2], 0xC000
        jae .sn
        inc dx
        mov ax, bx
        shr ax, 2
        call l_hex8
        mov al, ' '
        stosb
.sn:    add bx, 4
        cmp bx, 0x78 * 4
        jb .s
        mov si, n_ivts
        call l_str
        mov al, V_PASS
        or dx, dx
        jz .s1
        mov al, V_FAIL
.s1:    call l_end
        ; INT 71h and 75h are the BIOS's own (F000): the IRQ9 redirect (D145) and the IRQ13 path (M9b)
        mov bx, 0x71 * 4
        mov si, id_iv71
        mov dx, n_iv71
        call vec_f000
        mov bx, 0x75 * 4
        mov si, id_iv75
        mov dx, n_iv75
        call vec_f000
        ; the disk parameter tables, reported
        mov si, id_ivtd
        call l_new
        mov si, s_v1e
        call l_str
        mov bx, 0x1E * 4
        call l_vec
        mov si, s_v41
        call l_str
        mov bx, 0x41 * 4
        call l_vec
        mov si, s_v46
        call l_str
        mov bx, 0x46 * 4
        call l_vec
        mov al, V_INFO
        jmp l_end

vec_f000:                       ; BX = vector * 4, SI = id, DX = note: PASS when the vector's segment is F000h
        call l_new
        call l_vec
        mov si, dx
        call l_str
        mov al, V_PASS
        cmp word [ivtc + bx + 2], 0xF000
        je .y
        mov al, V_FAIL
.y:     jmp l_end

l_vec:  mov ax, [ivtc + bx + 2] ; appends SSSS:OOOO of the copied vector at BX
        call l_hex16
        mov al, ':'
        stosb
        mov ax, [ivtc + bx]
        jmp l_hex16

; =============================================================================================================== helpers
; chk: AL = got, AH = expected, BL = mask, SI = id, DX = note (0 = none).  PASS when ((AL xor AH) and BL) = 0.
chk:    push ax
        call l_new
        mov si, s_got
        call l_str
        pop ax
        push ax
        call l_hex8
        mov si, s_exp
        call l_str
        mov al, ah
        call l_hex8
        cmp bl, 0xFF
        je .nm
        mov si, s_mask
        call l_str
        mov al, bl
        call l_hex8
.nm:    or dx, dx
        jz .nn
        mov si, dx
        call l_str
.nn:    pop ax
        xor al, ah
        and al, bl
        mov al, V_PASS
        jz .p
        mov al, V_FAIL
.p:     jmp l_end

rd_cmos:                        ; AL = index (NMI bit clear) -> AL = the register; IF as found
        pushf
        cli
        out 0x70, al
        IODELAY
        in al, 0x71
        popf
        ret

bda_w:  push es                 ; BX = offset in segment 40h -> AX = the word there
        mov ax, 0x40
        mov es, ax
        mov ax, [es:bx]
        pop es
        ret

cnt_nz: push bx                 ; BX = BDA offset, CX = words -> AL = how many are non-zero
        xor dl, dl
.l:     push dx
        call bda_w
        pop dx
        or ax, ax
        jz .z
        inc dl
.z:     add bx, 2
        loop .l
        mov al, dl
        pop bx
        ret

l_new:  push ax                 ; SI = id: DI = the line, verdict field reserved
        mov di, lbuf
        mov ax, '??'
        stosw
        stosw
        stosw
        mov al, ' '
        stosb
        call l_str
        mov al, ' '
        stosb
        pop ax
        ret

l_str:  push ax                 ; appends the zero-terminated string at SI
.l:     lodsb
        or al, al
        jz .d
        stosb
        jmp short .l
.d:     pop ax
        ret

l_hex8: push ax
        push ax
        shr al, 4
        call .nib
        pop ax
        call .nib
        pop ax
        ret
.nib:   and al, 0x0F
        add al, '0'
        cmp al, '9'
        jbe .s
        add al, 7
.s:     stosb
        ret

l_hex16:
        xchg al, ah
        call l_hex8
        xchg al, ah
        jmp l_hex8

l_dec:  push ax
        push bx
        push cx
        push dx
        mov bx, 10
        xor cx, cx
.d1:    xor dx, dx
        div bx
        push dx
        inc cx
        or ax, ax
        jnz .d1
.d2:    pop ax
        add al, '0'
        stosb
        loop .d2
        pop dx
        pop cx
        pop bx
        pop ax
        ret

l_end:  push ax                 ; AL = verdict: fills the field, counts it, writes the line
        push bx
        push cx
        push si
        mov bl, al
        xor bh, bh
        shl bx, 1
        inc word [cnt + bx]
        mov si, [vtab + bx]
        push di
        mov di, lbuf
        mov cx, 6
        rep movsb
        pop di
        pop si
        pop cx
        pop bx
        pop ax
l_crlf_write:
        push ax
        push bx
        push cx
        push dx
        mov ax, 0x0A0D
        stosw
        mov cx, di
        sub cx, lbuf
        mov dx, lbuf
        mov bx, 1
        mov ah, 0x40
        int 0x21
        pop dx
        pop cx
        pop bx
        pop ax
        ret

w_str:  mov dx, si              ; writes the zero-terminated string at SI to STDOUT
        xor cx, cx
.l:     lodsb
        or al, al
        jz .w
        inc cx
        jmp short .l
.w:     mov bx, 1
        mov ah, 0x40
        int 0x21
        ret

; =============================================================================================================== data
s_banner:   db 'HANDOFF 1.0  Atlas 286 hand-off state auditor (M17 B3-11). Ports and memory only; expected values: docs/M17-B3-11-AUDITOR.md', 13, 10, 0
s_result:   db 'RESULT ', 0
s_rfail:    db 'FAIL ', 0
s_rnofail:  db 'NOFAIL, ', 0
s_rnomeas:  db ' NOMEAS', 0
vtab:       dw v_pass, v_fail, v_info, v_nomeas
v_pass:     db 'PASS  '
v_fail:     db 'FAIL  '
v_info:     db 'INFO  '
v_nomeas:   db 'NOMEAS'
s_got:      db 'got=', 0
s_exp:      db ' exp=', 0
s_mask:     db ' mask=', 0
s_val:      db 'val=', 0
s_st:       db 'status=', 0
s_mst:      db 'master=', 0
s_slv:      db ' slave=', 0
id_msw:     db 'CPU-MSW', 0
n_msw:      db ' (PE clear: real mode)', 0
id_picm:    db 'PIC-M-IMR', 0
n_picm:     db ' (IRQ0,1,2,6 open: D143 T-04, D145)', 0
id_pics:    db 'PIC-S-IMR', 0
n_pics0:    db ' (no 287 per 40:10 bit 1: IRQ9 open, D145)', 0
n_pics1:    db ' (287 per 40:10 bit 1: IRQ9 and IRQ13 open, D145)', 0
id_misr:    db 'PIC-M-ISR', 0
id_sisr:    db 'PIC-S-ISR', 0
n_isr:      db ' (nothing in service)', 0
id_irr:     db 'PIC-IRR', 0
id_pit0:    db 'PIT-0', 0
n_pit0:     db ' (mode 3, LSB/MSB, binary)', 0
id_pit1:    db 'PIT-1', 0
n_pit1:     db ' (refresh: mode 2, LSB, binary)', 0
id_pit2:    db 'PIT-2', 0
n_pit2:     db ' (speaker channel, last user decides)', 0
id_dma1:    db 'DMA-1-REQ', 0
id_dma2:    db 'DMA-2-REQ', 0
n_dmareq:   db ' (status 08h/D0h: no request pending)', 0
id_dmam:    db 'DMA-MASK', 0
n_dmam:     db 'mask registers are write-only on the 8237A (contract: ch0,1,3 masked, ch2 per the floppy driver; D143 T-08 B2-1, D145 item 2)', 0
id_dmap:    db 'DMA-PAGE', 0
s_pages:    db '81 82 83 87 89 8A 8B 8F = ', 0
pg_ports:   db 0x81, 0x82, 0x83, 0x87, 0x89, 0x8A, 0x8B, 0x8F, 0
id_kst:     db 'KBC-SYS', 0
n_kst:      db ' (64h bit 2: system flag set by POST)', 0
id_kbuf:    db 'KBC-BUF', 0
n_kbuf:     db ' (64h bits 1-0: both buffers empty at an idle prompt)', 0
id_kcmd:    db 'KBC-CMD', 0
n_kcmd:     db ' (command byte: IRQ1, system flag, translate)', 0
n_kto:      db 'no answer to 20h within the bound', 0
n_kobf:     db 'output buffer full: reading would take a byte that is not ours', 0
id_a20:     db 'A20', 0
n_a20c:     db 'closed (a write at FFFF:0500 lands on 0000:04F0)', 0
n_a20o:     db 'OPEN (a write at FFFF:0500 does not land on 0000:04F0)', 0
id_p61:     db 'P61', 0
n_p61:      db ' (speaker gate and data off, IOCHK enabled)', 0
id_p61l:    db 'P61-LATCH', 0
n_p61l:     db ' (no parity or IOCHK latch set)', 0
id_p61p:    db 'P61-PARITY', 0
n_p61p:     db 'parity check disabled (bit 2 set; On only with Setup 3Dh bit 7 and a clean full test)', 0
n_p61pon:   db 'parity check ENABLED (bit 2 clear)', 0
id_p61r:    db 'P61-REFRESH', 0
n_refok:    db 'bit 4 toggles', 0
n_refno:    db 'bit 4 never changed in 65,535 reads', 0
id_rtca:    db 'RTC-A', 0
n_rtca:     db ' (32.768 kHz, 1024 Hz)', 0
id_rtcb:    db 'RTC-B', 0
n_rtcb:     db ' (BCD, 24 h, no interrupt enabled)', 0
id_rtcc:    db 'RTC-C', 0
n_rtcc:     db ' (flags; this read clears them)', 0
id_rtcd:    db 'RTC-D', 0
n_rtcd:     db ' (VRT: battery good)', 0
id_c0f:     db 'CMOS-0F', 0
n_c0f:      db ' (shutdown byte: 00h after a cold or Ctrl-Alt-Del boot)', 0
id_equ:     db 'BDA-EQUIP', 0
s_bda10:    db '40:10=', 0
s_int11:    db ' INT11=', 0
id_eqc:     db 'BDA-EQ-COM', 0
n_eqc:      db ' (bits 11-9 = non-zero words at 40:00-40:06)', 0
id_eql:     db 'BDA-EQ-LPT', 0
n_eql:      db ' (bits 15-14 = non-zero words at 40:08-40:0C)', 0
id_mem:     db 'BDA-MEM', 0
s_bda13:    db '40:13=', 0
s_int12:    db ' INT12=', 0
id_tick:    db 'BDA-TICK', 0
n_tickok:   db '40:6C advances', 0
n_tickno:   db '40:6C did not change in 8 x 65,535 reads (IRQ0 or INT 08h dead)', 0
id_binfo:   db 'BDA-INFO', 0
s_c10:      db 'cmos10=', 0
s_hd:       db ' hd(40:75)=', 0
s_rst:      db ' reset(40:72)=', 0
s_kbh:      db ' kbhead/tail=', 0
id_ivtk:    db 'IVT-CLASS', 0
s_kf:       db 'F000=', 0
s_kr:       db ' C000-EFFF=', 0
s_kv:       db ' A000-BFFF=', 0
s_kram:     db ' RAM=', 0
s_kn:       db ' null=', 0
id_ivtr:    db 'IVT-RAM', 0
id_ivts:    db 'IVT-SLAVE', 0
s_bad:      db 'into RAM: ', 0
n_ivts:     db '(INT 70h-77h, none expected)', 0
id_iv71:    db 'IVT-71', 0
n_iv71:     db ' (IRQ9 redirect to INT 0Ah, D145)', 0
id_iv75:    db 'IVT-75', 0
n_iv75:     db ' (IRQ13 coprocessor path)', 0
id_ivtd:    db 'IVT-DPT', 0
s_v1e:      db '1E=', 0
s_v41:      db ' 41=', 0
s_v46:      db ' 46=', 0

            align 2
cnt:        dw 0, 0, 0, 0
k_f000:     dw 0
k_rom:      dw 0
k_vid:      dw 0
k_ram:      dw 0
k_null:     dw 0
equip:      dw 0
svc:        dw 0
bmem:       dw 0
m_imr:      db 0
s_imr:      db 0
m_isr:      db 0
s_isr:      db 0
m_irr:      db 0
s_irr:      db 0
pit0:       db 0
pit1:       db 0
pit2:       db 0
d1st:       db 0
d2st:       db 0
kst:        db 0
kcmd:       db 0
sav21:      db 0
p61:        db 0
            section .bss            ; not in the file: DOS gives a COM program the rest of its 64 KB
            alignb 2
lbuf:       resb 256
ivtc:       resb 1024
