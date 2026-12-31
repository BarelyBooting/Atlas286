; SPDX-License-Identifier: MIT
; Chips and Technologies CS8221 NEAT (82C211 bus controller, 82C212 memory controller, 82C215 buffer, 82C206 IPC): the chipset body.
; Written 2026-12-26 from the two editions of the data book, and nothing else about the chipset:
;   R0 = CS8221 data book, 1987 edition      R2 = the 1988 edition.      Printed page numbers.
; Registers are reached by an index in port 22h and data in port 23h; every data access needs its own index write (R0/R2 p. 29, 46).
; NMI is masked and interrupts are off at every call here, so nothing can come between the two.
;
; Policy
;   - No write until neat_det has accepted the chip.
;   - Reserved bits go back as they were read. Both editions say they must keep their power-on value (p. 29, 46). R2's footnotes also "recommend" 1
;     (p. 31, 52). Keeping what the chip powered up with is the one choice neither edition calls wrong.
;   - The 82C211 (indexes 60h-62h) is never written: its power-on clocks, delays and wait states are the slow, safe ones (R0/R2 p. 25, 30, 31), and a
;     careless write to index 60h bit 5 resets the CPU (p. 30).
;   - RAM layout registers (6Ah, 6Ch, 6Bh bits 6-7, 66h) are written by the cold-only code (neat_size, neat_ext) and never by chipset_init, which
;     POST repeats while RAM is in use.

NEAT_VER   equ 0x64             ; 82C212 RB0, version             (R0/R2 p. 47)
NEAT_ROM   equ 0x65             ; RB1, ROM decode, write protect  (p. 47)
NEAT_MID   equ 0x66             ; RB2, 80000h-9FFFFh              (p. 48)
NEAT_SHA   equ 0x67             ; RB3, shadow A0000h-BFFFFh       (p. 48)
NEAT_SHC   equ 0x68             ; RB4, shadow C0000h-DFFFFh       (p. 48-49)
NEAT_SHE   equ 0x69             ; RB5, shadow E0000h-FFFFFh       (p. 49)
NEAT_B01   equ 0x6A             ; RB6, banks 0 and 1              (p. 49)
NEAT_CFG   equ 0x6B             ; RB7, DRAM configuration         (p. 50)
NEAT_B23   equ 0x6C             ; RB8, banks 2 and 3              (p. 50)
NEAT_MISC  equ 0x6F             ; index 6Fh, miscellaneous        (p. 52)

; Bank fields, bits 7-5 of RB6 and RB8 (R0/R2 p. 49, 50): bits 7-6 the DRAM type, bit 5 set = two banks.
NB_1M2     equ 0xE0             ; two banks of 1M
NB_1M1     equ 0xC0             ; one bank of 1M
NB_256K2   equ 0xA0             ; two banks of 256K
NB_256K1   equ 0x80             ; one bank of 256K: RB6 at power-on
NB_640K    equ 0x60             ; 256K in bank 0, 64K in bank 1: RB6 only
NEAT_DLY   equ 1000             ; turns of LOOP after banks are switched on, at least 0.3 ms at 25 MHz: about 20 refresh cycles. DRAM wants a few RAS cycles
                                ; before it is used. This is general DRAM practice, not from the data book.

%macro NEAT_OUT 2               ; index, value (an 8-bit register other than AL, or a number). Uses AL, no stack.
        mov al, %1
        out 0x22, al
        mov al, %2
        out 0x23, al
%endmacro

; neat_rd: AL = index -> AL = value.   neat_wr: AL = index, AH = value; AL is lost.
neat_rd:
        out 0x22, al
        jmp short $+2
        in al, 0x23
        ret
neat_wr:
        out 0x22, al
        mov al, ah
        out 0x23, al
        ret

; neat_det: CF = 0 when a NEAT answers, AL = its version register. CF = 1 otherwise. Only the index port is written. Every other register is kept.
; Version register: bit 7 = 0 means 82C212, bits 6-5 are the revision (R0/R2 p. 47), bits 4-0 are reserved and 0 (R2 p. 47; the rule on p. 46).
; That rejects a floating bus (FFh) and a port that echoes the index. A port with one fixed value could still pass, so one of 61h, 62h and 65h has to
; differ from it. At power-on they are 45h, 3Ch and 0Eh (p. 30, 31, 47).
; On a board that decodes like the IBM AT, 22h and 23h are images of the first interrupt controller's ports 20h and 21h. Indexes 60h-67h are then a
; harmless specific EOI with nothing in service, while 68h-6Fh would switch on special mask mode. So only 60h-67h are used before the chip is accepted.
; There, 23h reads the interrupt mask every time, which the second check turns down.
neat_det:
        push bx
        mov al, NEAT_VER
        call neat_rd
        mov bl, al
        test al, 0x9F
        jnz .no
        mov al, 0x61            ; 82C211 RA1 (p. 30)
        call neat_rd
        cmp al, bl
        jne .yes
        mov al, 0x62            ; 82C211 RA2 (p. 31)
        call neat_rd
        cmp al, bl
        jne .yes
        mov al, NEAT_ROM
        call neat_rd
        cmp al, bl
        jne .yes
.no:    mov al, bl
        pop bx
        stc
        ret
.yes:   mov al, bl
        pop bx
        clc
        ret

; chipset_init: cold starts and resumes. A label of its own: a warm start runs neat_quiet (CS_QUIET) and never this one.
chipset_init:
        jmp short neat_quiet

; neat_quiet: the work of both. Puts the memory map of A0000h-FFFFFh and the A20 gate in the state POST needs. No RAM is moved, so it can be
; repeated at any point of POST. Every register is preserved. It writes back power-on values, and
; changes the A20 bit only when the 8042 does not control A20 with the value found. The words at 0 and 2 are used for a moment and put back.
neat_quiet:
        push ax
        call neat_det
        jc .x
        ; ROM at F0000h on, no ROM chip select at C0000h-EFFFFh, no write protection: 0Eh, the power-on value (R0/R2 p. 47). It comes first: if software left
        ; the BIOS running from shadow RAM, the ROM must answer at F0000h before that RAM is taken away.
        mov ax, 0x0E00 | NEAT_ROM
        call neat_wr
        ; EMS off, bit 4 = 0, the power-on value (p. 50): no page over C0000h-EFFFFh.
        mov al, NEAT_CFG
        call neat_rd
        mov ah, al
        and ah, 0xEF
        mov al, NEAT_CFG
        call neat_wr
        ; Shadow RAM off everywhere, so video and option ROMs answer from the bus (p. 48-49, 0 = disable). R0 and R2 order the A and B segment bits of 67h
        ; differently (p. 48). All zeros means the same in both.
        mov ax, NEAT_SHA
        call neat_wr
        mov ax, NEAT_SHC
        call neat_wr
        mov ax, NEAT_SHE
        call neat_wr
        call neat_a20
.x:     pop ax
        ret

; neat_a20: leaves index 6Fh bit 1 at the value with which the 8042 alone both opens and closes A20, and leaves A20 closed. Every register is kept.
; The books allow two readings (both editions p. 15, 41, 52):
;   1 holds A20 low whatever the 8042 does, 0 leaves it to the 8042:     the right value is 0, R0's power-on value.
;   0 passes the CPU's A20 whatever the 8042 does, 1 leaves it to the 8042: the right value is 1, R2's power-on value. 86Box 6.0 acts like this for 0.
; So it is measured. The value found is tried first and kept if it works, then the other one. If neither works the bit ends as 0: memory above 1 MB
; stays usable, and POST's own A20 test reports the fault.
; Afterwards the bit itself holds the answer. BIOS services and programs that drive the 8042 directly need nothing else, so CS_A20_PRE is empty.
neat_a20:
        pusha
        push ds
        push es
        call neat_gate
        jnc .x
        mov al, NEAT_MISC
        call neat_rd
        mov ah, al
        xor ah, 2
        mov al, NEAT_MISC
        call neat_wr
        call neat_gate
        jnc .x
        mov al, NEAT_MISC
        call neat_rd
        mov ah, al
        and ah, 0xFD
        mov al, NEAT_MISC
        call neat_wr
.x:     pop es
        pop ds
        popa
        ret

; neat_gate: CF = 0 when the 8042 opens A20 and then closes it. The 8042 gate is left closed. AX, CX, DS, ES are used.
neat_gate:
        call neat_open
        jnc .open
        xor al, al
        call kbc_a20
.bad:   stc
        ret
.open:  xor al, al
        call kbc_a20
        mov cx, 0x100
.c:     call neat_shut
        jc .ok
        loop .c
        jmp short .bad
.ok:    clc
        ret

; neat_open: opens A20 through the 8042 and waits for it, 256 looks at most. CF = 1 when it stays closed. AX, CX, DS, ES are used.
neat_open:
        mov al, 2
        call kbc_a20
        mov cx, 0x100
.o:     call neat_shut
        jnc .x
        loop .o
        stc
.x:     ret

; neat_shut: CF = 1 when A20 is closed: 100000h shows what is at 0, for two patterns. The words at 0 and 2 are put back. Word 2 takes the complement just
; before the look at 100000h, so an empty 100000h that shows the last value on the bus is not taken for a copy.
neat_shut:
        xor ax, ax
        mov ds, ax
        dec ax
        mov es, ax
        push word [0]
        push word [2]
        mov ax, 0x5AA5
        call .look
        jne .no
        not ax
        call .look
        jne .no
        stc
        jmp short .x
.no:    clc
.x:     pop word [2]
        pop word [0]
        ret
.look:  mov [0], ax
        not ax
        mov [2], ax
        not ax
        cmp [es:0x10], ax
        ret

; neat_size: the CS_SIZE op. Cold start only. Finds out what is in banks 0 and 1 and sets them up. The data book leaves this to settings in CMOS (p. 49),
; which Atlas does not have, so the RAM is measured.
;
; Changing the DRAM type may change which cell an address reaches (the book gives no address multiplexing table), so the stack can move away. While
; a trial layout is set there is no stack use, and each test puts back the two words it used, in the order that is right even when they are one cell.
; Going back to the first layout therefore finds everything where it was. The final layout gets a copy of 0300h-058Fh (POST's stack and its
; notes at 0588h-058Dh).
;
; The test: a word at the base against words 2, 4, 8 ... bytes above it. A 1M part has ten address pins and a 256K part nine, so with the type set to 1M
; a 256K part loses two of the twenty word-address bits A1-A20. One of those two is A19 or lower, so two of the tested words, all below 640 KB, must be
; the same cell, whatever the multiplexing. The same argument finds 64K parts in bank 1.
;
; Then: 1M  -> E0h or C0h.   256K -> A0h.   256K + 64K -> 60h.   One bank of 256K -> 80h, with 80000h-9FFFFh given back to the I/O channel.
; Banks 2 and 3 behind 4 MB can only be 1M parts (Table 2.1 rows 9 and 14, p. 46), so finding them is enough. Behind 1 MB, neat_ext does it.
; Page/interleaved mode ends up off, the power-on value (p. 50).
NSZ_LO     equ 0x300
NSZ_HI     equ 0x590

%macro NEAT_TRY 3               ; base segment, high byte of the last distance (as a segment), where to go when it fails. No stack.
        mov ax, %1
        mov ds, ax
        mov ah, %2
        mov bp, %%r
        jmp neat_try
%%r:    jc %3
%endmacro

%macro NEAT_LAY_OLD 0           ; the layout found at entry: one bank of 256K
        mov al, NEAT_B01
        out 0x22, al
        mov al, bh
        or al, NB_256K1
        out 0x23, al
%endmacro
%macro NEAT_LAY_NEW 0           ; the layout chosen: the field in BL
        mov al, NEAT_B01
        out 0x22, al
        mov al, bl
        and al, 0xE0
        or al, bh
        out 0x23, al
%endmacro
%macro NEAT_SUM 1               ; %1 = the sum of the words at DS:0300h-058Fh. Uses SI.
        xor %1, %1
        mov si, NSZ_LO
%%s:    add %1, [si]
        add si, 2
        cmp si, NSZ_HI
        jb %%s
%endmacro

neat_size:
        pusha
        call neat_det
        jnc .go
        popa
        ret
.go:
        push ds
        push es
        cld
        ; Banks 0-3 already set up, or page mode on: an earlier POST or a program did it before a CPU reset, which leaves the 82C212 alone (p. 18-19).
        ; Then the layout stays. Only a power-on layout is measured.
        mov al, NEAT_CFG
        call neat_rd
        test al, 0x80
        jnz .kept
        mov al, NEAT_B23
        call neat_rd
        test al, 0xE0
        jnz .kept
        mov al, NEAT_B01
        call neat_rd
        mov bh, al
        and al, 0xE0
        cmp al, NB_256K1
        jne .kept
        and bh, 0x1F            ; BH = the reserved bits of RB6 from here on
        ; 80000h-9FFFFh is on the I/O channel at power-on. Bit 7 = 1 gives it to the system board (R0/R2 p. 48).
        mov ah, 0x80
        call neat_mid
        ; Bit 6 = 0: no relocation of RAM to 1 MB while measuring (p. 50; R0 and R2 disagree on what is moved). Bit 7, page mode, is 0 already.
        xor ah, ah
        call neat_rel
        call neat_open          ; for the look at 1 MB. If it fails, 1 MB reads as 0 and bank 2 counts as absent
        jmp short .a

.kept:  ; Relocation off again: neat_ext switches it on after its checks, as on the first start. This is a cold start, so RAM above 1 MB holds nothing.
        xor ah, ah
        call neat_rel
        ; Then only make sure that 80000h-9FFFFh has RAM: leave it if it is on the system board, else try it there.
        mov al, NEAT_MID
        call neat_rd
        test al, 0x80
        jnz .out
        mov ah, 0x80
        call neat_mid
        NEAT_TRY 0, 0x80, .kbad
        jmp short .out
.kbad:  xor ah, ah
        call neat_mid
.out:   pop es
        pop ds
        popa
        ret

; From here to .same there is no stack. BL collects: bit 0 = bank 1 is there, bit 1 = bank 2, bit 2 = 1M parts, bit 3 = bank 3.
.a:     xor bl, bl
        mov ah, bh
        or ah, NB_256K2
        NEAT_OUT NEAT_B01, ah
        NEAT_TRY 0, 0x80, .c
        NEAT_TRY 0x8000, 0x10, .c
        or bl, 1
        mov al, NEAT_B23        ; bank 2 as one bank of 256K: right behind 1 MB (Table 2.1 row 7, p. 46)
        out 0x22, al
        in al, 0x23
        and al, 0x1F
        or al, NB_256K1
        mov ah, al
        NEAT_OUT NEAT_B23, ah
        xor ax, ax
        mov ds, ax
        dec ax
        mov es, ax
        mov cx, NEAT_DLY
.w2:    loop .w2
        mov si, [0]
        mov dx, [es:0x10]       ; 100000h
        mov word [0], 0x5AA5
        mov word [es:0x10], 0xA55A
        cmp word [0], 0x5AA5
        jne .n2
        cmp word [es:0x10], 0xA55A
        jne .n2
        or bl, 2
.n2:    mov [es:0x10], dx
        mov [0], si
        test bl, 2
        jz .n3
        mov al, NEAT_B23
        out 0x22, al
        in al, 0x23
        mov dh, al
        ; Bank 3. It starts out of reach of real mode, but page/interleaved mode deals out small blocks of banks 2 and 3 in turn (1 KB with 256K parts, p. 41;
        ; pairs only, p. 44). So with both banks on, some word 2, 4, 8 ... bytes above 1 MB is in bank 3. Two-way for this: RB8 bit 4 = 0, which is also what
        ; R0 asks of a reserved bit (p. 50). Low RAM may look moved meanwhile; only words at 1 MB are touched, and they are put back.
        NEAT_OUT NEAT_B23, NB_256K2
        mov al, NEAT_CFG        ; bit 7 = 1: page/interleaved mode, for this test only (p. 50)
        out 0x22, al
        in al, 0x23
        or al, 0x80
        mov ah, al
        NEAT_OUT NEAT_CFG, ah
        mov cx, NEAT_DLY
.w3:    loop .w3
        mov di, 2
.l3:    mov si, [es:0x10]
        mov cx, [es:di + 0x10]
        mov word [es:0x10], 0x5AA5
        mov word [es:di + 0x10], 0xA55A
        cmp word [es:0x10], 0x5AA5
        jne .b3
        cmp word [es:di + 0x10], 0xA55A
        jne .b3
        mov [es:di + 0x10], cx
        mov [es:0x10], si
        shl di, 1
        jnz .l3
        or bl, 8
        jmp short .r3
.b3:    mov [es:di + 0x10], cx
        mov [es:0x10], si
.r3:    and ah, 0x7F
        NEAT_OUT NEAT_CFG, ah
        NEAT_OUT NEAT_B23, dh   ; the reserved bits of RB8 as they were
.n3:    mov al, NEAT_B23        ; banks 2 and 3 off again, "none" as at power-on (p. 50)
        out 0x22, al
        in al, 0x23
        and al, 0x1F
        mov ah, al
        NEAT_OUT NEAT_B23, ah

.c:     mov ah, bh
        or ah, NB_1M1
        NEAT_OUT NEAT_B01, ah
        NEAT_TRY 0, 0x80, .small
        or bl, 4
        mov ah, NB_1M1
        test bl, 1
        jz .pick
        mov ah, NB_1M2
        jmp short .pick
.small: mov ah, NB_256K2
        test bl, 1
        jnz .pick
        mov ah, bh
        or ah, NB_640K
        NEAT_OUT NEAT_B01, ah
        NEAT_TRY 0, 0x80, .one
        NEAT_TRY 0x8000, 0x10, .one
        mov ah, NB_640K
        jmp short .pick
.one:   mov ah, NB_256K1
.pick:  or bl, ah               ; BL = the field chosen (bits 7-5) and the notes (bits 3-0)
        cmp ah, NB_256K1
        je .old
        NEAT_LAY_NEW
        NEAT_TRY 0, 0x80, .giveup       ; the whole layout once more
        ; Copy 0300h-058Fh from the old layout to the new one. First find a buffer (segments 1000h-8000h) whose cells, in the new layout, are not cells of the
        ; block in the old layout: turn over one buffer word at a time and see whether the block's sum moves (~w - w is odd, so it always would).
        xor ax, ax
        mov ds, ax
        NEAT_LAY_OLD
        NEAT_SUM dx
        mov cx, 0x1000
.t:     mov es, cx
        mov di, NSZ_LO
.j:     NEAT_LAY_NEW
        not word [es:di]
        NEAT_LAY_OLD
        NEAT_SUM bp
        NEAT_LAY_NEW
        not word [es:di]
        cmp bp, dx
        jne .nt
        add di, 2
        cmp di, NSZ_HI
        jb .j
        mov di, NSZ_LO
.cp:    NEAT_LAY_OLD
        mov cx, [di]
        NEAT_LAY_NEW
        mov [es:di], cx
        add di, 2
        cmp di, NSZ_HI
        jb .cp
        mov ax, es
        mov ds, ax
        xor ax, ax
        mov es, ax
        mov si, NSZ_LO
        mov di, si
        mov cx, (NSZ_HI - NSZ_LO) / 2
        rep movsw
        jmp short .same
.nt:    add cx, 0x1000
        cmp cx, 0x8000
        jbe .t
.giveup:                        ; no layout or no buffer: keep the power-on layout
        and bl, 0x0F
        or bl, NB_256K1
.old:   NEAT_LAY_OLD
.same:  ; The stack is good again, in the final layout.
        mov cl, bl
        and cl, 0xE0
        cmp cl, NB_256K1
        jne .s1
        xor ah, ah              ; one bank of 256K: 80000h-9FFFFh back to the I/O channel, the power-on value (p. 48). A memory card may be there
        call neat_mid
.s1:    ; Relocation stays off. It is meant for a 1 MB system only (p. 50), and with more RAM the part behind 640 KB-1 MB has no address (p. 44, Figure 2.7).
        ; With the bit left on, 86Box 6.0 showed 384 KB more than the book gives. neat_ext switches it on when nothing answers at 1 MB, and checks it.
        cmp cl, NB_1M2
        jne .s3
        test bl, 2
        jz .s3
        mov ah, NB_1M1          ; behind 4 MB: bank 2 alone, or banks 2 and 3, of 1M (Table 2.1 rows 9 and 14, p. 46; field p. 50)
        test bl, 8
        jz .s4
        mov ah, NB_1M2
.s4:
        call neat_b23
.s3:    xor al, al
        call kbc_a20
        jmp .out

; neat_try: DS:0 against DS:0 + 2, 4, 8 ... up to the distance in AH (high byte, as a segment). CF = 1 when a word does not hold or two are the same cell.
; Returns to BP. No stack. Uses AL, CX, DX, SI, DI, ES. Between the write and the read of the far word the near word is read, so a floating bus shows
; the wrong pattern. At most 20 rounds.
neat_try:
        mov cx, NEAT_DLY
.w:     loop .w                 ; leaves CX = 0
        mov di, 2
.l:     mov si, ds
        add si, cx
        mov es, si
        mov si, [0]
        mov dx, [es:di]
        mov word [0], 0x5AA5
        mov word [es:di], 0xA55A
        cmp word [0], 0x5AA5
        jne .bad
        cmp word [es:di], 0xA55A
        jne .bad
        mov [es:di], dx         ; when both are one cell, SI and DX hold the same word
        mov [0], si
        shl di, 1
        jnz .l
        shl cx, 1               ; past 8000h: go on with 10000h, 20000h, 40000h, 80000h
        jc .ok
        jnz .c
        mov cx, 0x1000
.c:     cmp ch, ah
        jbe .l
.ok:    clc
        jmp bp
.bad:   mov [es:di], dx
        mov [0], si
        stc
        jmp bp

; neat_mid: AH = 80h or 0 -> bit 7 of RB2 (R0/R2 p. 48).   neat_rel: AH = 40h or 0 -> bit 6 of RB7 (p. 50).   neat_b23: AH = the field in RB8 (p. 50).
; The other bits go back as read. AX is lost.
neat_mid:
        push cx
        mov cx, 0x7F00 | NEAT_MID
        jmp short neat_fld
neat_rel:
        push cx
        mov cx, 0xBF00 | NEAT_CFG
        jmp short neat_fld
neat_b23:
        push cx
        mov cx, 0x1F00 | NEAT_B23
neat_fld:                       ; CH = the bits to keep, CL = index
        mov al, cl
        call neat_rd
        and al, ch
        or ah, al
        mov al, cl
        call neat_wr
        pop cx
        ret

; neat_ext: the work of CS_MEM_RETRY. 16-bit protected mode, called when nothing answered at 1 MB. DS = low memory, ES = the window whose bits 16-23 of
; the base are at DS:070Ch. RAM below 1 MB stays where it is: only banks 2 and 3 and the relocation bit are touched. CF = 0: try again, once.
; All registers are kept except AX and DH (DH = the "once" mark; core leaves it at 0 for this).
neat_ext:
        test dh, dh
        jnz .no0
        inc dh
        pusha
        call neat_det
        jc .no
        mov al, NEAT_B01
        call neat_rd
        and al, 0xC0
        jz .no                  ; banks 0 and 1 off: RAM is not ours
        mov ah, al
        mov al, NEAT_B23
        call neat_rd
        test al, 0xE0
        jnz .no                 ; already set up, and nothing there
        cmp ah, 0xC0
        je .rel                 ; set as 1M parts, and still nothing at 1 MB: 1 MB in all, on a machine that does not act on the DRAM type
        ; Banks 2 and 3 start at 1 MB (Table 2.1 rows 7, 8, 10-13, p. 46). The same reasoning as neat_size: BL bit 0 = bank 3 is there, then 1M or 256K.
        xor bl, bl
        mov ah, NB_256K2
        call neat_b23
        mov bh, 8               ; up to 80000h away: that is bank 3
        call neat_ptry
        jc .e1
        inc bx
.e1:    mov ah, NB_1M1
        call neat_b23
        call neat_ptry
        jc .e2
        mov ah, NB_1M1
        test bl, bl
        jz .set
        mov ah, NB_1M2
        jmp short .set
.e2:    mov ah, NB_256K2
        test bl, bl
        jnz .set
        mov ah, NB_256K1
        mov bh, 4               ; one bank is 512 KB
.set:   call neat_b23
        call neat_ptry
        jnc .yes
        xor ah, ah              ; nothing in banks 2 and 3: "none", the power-on value (p. 50)
        call neat_b23
        ; Relocation is for a board that has 1 MB: 256K parts in both banks (p. 43, Figure 2.6; p. 50).
        mov al, NEAT_B01
        call neat_rd
        and al, 0xE0
        cmp al, NB_256K2
        jne .no
.rel:   mov ah, 0x40
        call neat_rel
        ; R2 p. 50 and p. 43 of both editions move A0000h-FFFFFh to 100000h. R0 p. 50 says 80000h-9FFFFh is moved. So 100000h must not be the RAM at
        ; 80000h (it is also the same cell when bank 1 holds 64K parts).
        mov bh, 4               ; 384 KB: 100000h + 40000h is inside
        call neat_ptry
        jc .norel
        mov dl, 8
        xor di, di
        call neat_pair
        jnc .yes
.norel: xor ah, ah
        call neat_rel
.no:    popa
.no0:   stc
        ret
.yes:   popa
        clc
        ret

; neat_ptry: 100000h against 0, then against 100000h + 2, 4, 8 ... up to BH * 10000h (BH = 4 or 8). CF = 1 when a word does not hold or is a copy.
neat_ptry:
        mov cx, NEAT_DLY
.w:     loop .w
        xor dx, dx
        xor di, di
        call neat_pair          ; not the RAM at 0
        jc .x
        mov dl, 0x10
        mov di, 2
.l:     call neat_pair
        jc .x
        shl di, 1
        jnz .l
        shl dl, 1               ; 10h -> 11h, 12h, 14h, 18h: count the distance in the low bits
        and dl, 0x1F            ; 18h -> 30h -> 10h, which is past every limit
        jnz .n
        inc dx
.n:     cmp dl, bh
        ja .ok
        or dl, 0x10
        jmp short .l
.ok:    clc
.x:     ret

; neat_pair: 100000h against page DL, offset DI. Both words are put back. CF = 1 when they are the same cell or one does not hold. AX, CX, SI, ES are used.
neat_pair:
        mov al, 0x10
        call neat_pg
        push word [es:0]
        mov word [es:0], 0xA55A
        mov al, dl
        call neat_pg
        mov cx, [es:di]
        mov word [es:di], 0x5AA5
        mov al, 0x10
        call neat_pg
        mov si, [es:0]
        mov al, dl
        call neat_pg
        mov ax, [es:di]
        mov [es:di], cx
        mov cx, ax
        mov al, 0x10
        call neat_pg
        pop word [es:0]
        cmp si, 0xA55A
        jne .bad
        cmp cx, 0x5AA5
        jne .bad
        ret                     ; CF = 0 from the equal compare
.bad:   stc
        ret
neat_pg:
        mov [0x70C], al
        mov ax, 0x08
        mov es, ax
        ret

; neat_report: the CS_REPORT line. SI, AX, BX, CX, DX are used.
neat_report:
        call neat_det
        mov si, s_neat_no
        jc .p
        push ax
        mov si, s_neat_yes
        call puts
        pop ax
        shr al, 5               ; revision, bits 6-5; bit 7 is 0 (R0/R2 p. 47)
        xor ah, ah
        call print_dec
        mov si, s_crlf
.p:     jmp puts
s_neat_yes: db 'Chipset: C&T NEAT, 82C212 revision ', 0
s_neat_no:  db 'Chipset: no NEAT found, chipset registers left alone', 13, 10, 0

; 0.95: the rest of src/chipset/timing.asm, what the gaps between the entry points have no room for
%ifdef TIMING_ON
%define CHIP_PART_10
%include "src/chipset/timing.asm"
%undef CHIP_PART_10
%endif
