; SPDX-License-Identifier: MIT
; WDREAD.COM - Atlas 286 bench tool for the D143 T-02 session: read EVERY sector of BIOS drive 81h (the WD AC280, CHS-only, 980/10/17) through INT 13h CHS and print
; per-cylinder CRC-32 lines that the host compares with WDAC280_MASTER.img (tools/wdread_compare.py).  Own code (D2).
; Build: nasm -f bin wdread.asm -o WDREAD.COM   (cpu 286; mkcard.py builds it with NASM 3.02 by full path)
;
;   WDREAD         read drive 81h; refuses (no read at all) if INT 13h AH=08h fails, drive 81h is absent, or the geometry is not 980 cylinders / 10 heads / 17 sectors
;   WDREAD /G      geometry override: read whatever AH=08h reports (cylinders 1..1024, heads 1..256, sectors 1..63); the absent-drive refusal stays
; Exit (ERRORLEVEL): 0 every sector read   1 finished, one or more sectors unreadable   2 refused, nothing read   9 usage (nothing read)
;
; READ ONLY BY CONSTRUCTION (D72 (b): "AC280 only, one power-up, reads only, no INT 13h write, no format, no boot from it"):
;   * the ONLY INT 13h calls are AH=08h (get parameters), AH=02h (read) and AH=00h (reset, issued only after a read error, between retries and after a failed single sector);
;     every call goes through the DISKCALL macro, which refuses to assemble any other AH, and the macro puts "mov ah, imm8" directly before "int 13h";
;   * no port I/O (no IN, OUT, INS, OUTS), no INT 25h/26h, no INT 21h file call: the only INT 21h functions are AH=40h (write to handle 1, the console) and AH=4Ch (exit);
;   * no indirect or far jump or call, no IRET, no RETF.
;   tests/test_m17_wdread.py disassembles the assembled WDREAD.COM and FAILS if any of that is not so (it is driven with a deliberately bad variant).
;
; Output (stdout; the bench captures the console over COM1):
;   WDREAD ... header lines; the geometry line   G drive=81h cyl=980 heads=10 spt=17 sectors=166600 drives=N override=no
;   C <cyl> crc=<CRC-32, 8 lowercase hex> err=<unreadable sectors in this cylinder>        one line per cylinder, CRC over the cylinder in LBA order (head 0 sector 1 first)
;   R <cyl>/<head> retries=<n>                                                              a track that read only after n retries (information only)
;   E <cyl>/<head>/<sec> ah=<hex status>                                                    a sector that could not be read; sec is the BIOS sector number, 1-based
;   T sectors=<n> errors=<n> crc=<whole-drive CRC-32> ticks=<n> secs=<n>                    the last line
; CRC-32 = CRC-32/ISO-HDLC (zlib).  A sector that fails contributes 512 ZERO BYTES to its cylinder CRC and to the whole-drive CRC.
; Read policy per track (one call, spt sectors): on an error up to 3 retries (INT 13h AH=00h reset before each); if the 4th try fails the track is read sector by sector
; (one try each, AH=00h after a failure), each failing sector is reported with E and counted.
; The whole-drive CRC is the zlib crc32_combine of the cylinder CRCs (all cylinders have the same length), so each byte is run through the CRC table once.
; The buffer is one track at the start of a 64 KB aligned segment above this program (no DMA/segment boundary can be crossed).
        cpu 286
        bits 16
        org 0x100

DRV     equ 0x81
RETRY   equ 3
WANT_C  equ 980
WANT_H  equ 10
WANT_S  equ 17
TICKS_DAY equ 0x1800B0

; the only way this program reaches the disk: AH must be a constant 0 (reset), 2 (read) or 8 (get parameters), else the build fails
%macro DISKCALL 1
 %if (%1 != 0) && (%1 != 2) && (%1 != 8)
  %error "WDREAD: INT 13h with this AH is forbidden (read-only tool)"
 %endif
        mov ah, %1
        int 0x13
%endmacro

start:  cld
        push cs
        pop es
        mov di, bss_beg         ; a .COM starts with whatever was in memory: clear every variable
        mov cx, (bss_clr_end - bss_beg + 1) / 2
        xor ax, ax
        rep stosw
        mov word [lp], lbuf
        mov si, 0x81
.p1:    lodsb
        cmp al, 13
        je .pdone
        cmp al, ' '
        je .p1
        cmp al, 9
        je .p1
        cmp al, '/'
        jne usage
        lodsb
        and al, 0xDF
        cmp al, 'G'
        jne usage
        mov byte [fl_g], 1
        jmp .p1
.pdone: mov si, m_banner
        call puts
        mov si, m_calls
        call puts
        mov si, m_format
        call puts
        call flush
        ; ---- geometry (INT 13h AH=08h)
        mov dl, DRV
        DISKCALL 8
        jnc .g1
        mov [stat], ah
        mov si, m_r_08
        call puts
        mov al, [stat]
        call phex8
        mov si, m_r_08b
        call puts
        jmp refuse
.g1:    mov [drives], dl
        mov al, cl
        and al, 0x3F
        xor ah, ah
        mov [spt], ax
        mov al, cl
        shr al, 6
        mov ah, al
        mov al, ch
        inc ax                  ; cylinders = max cylinder + 1
        mov [cyls], ax
        mov al, dh
        xor ah, ah
        inc ax                  ; heads = max head + 1
        mov [heads], ax
        mov ax, [spt]
        mul word [heads]        ; sectors per cylinder (<= 16128)
        mov [spc], ax
        mul word [cyls]         ; DX:AX = sectors on the drive
        mov [tot_lo], ax
        mov [tot_hi], dx
        mov si, m_g
        call puts
        mov ax, [cyls]
        xor dx, dx
        call pdec32
        mov si, m_g_h
        call puts
        mov ax, [heads]
        xor dx, dx
        call pdec32
        mov si, m_g_s
        call puts
        mov ax, [spt]
        xor dx, dx
        call pdec32
        mov si, m_g_t
        call puts
        mov ax, [tot_lo]
        mov dx, [tot_hi]
        call pdec32
        mov si, m_g_d
        call puts
        xor ah, ah
        mov al, [drives]
        xor dx, dx
        call pdec32
        mov si, m_g_o
        call puts
        mov si, m_no
        cmp byte [fl_g], 0
        je .g2
        mov si, m_yes
.g2:    call puts
        call nl
        cmp byte [drives], 2
        jae .g3
        mov si, m_r_abs
        call puts
        jmp refuse
.g3:    cmp word [cyls], WANT_C
        jne .geo
        cmp word [heads], WANT_H
        jne .geo
        cmp word [spt], WANT_S
        je .gok
.geo:   cmp byte [fl_g], 0
        jne .gov
        mov si, m_r_geo
        call puts
        jmp refuse
.gov:   mov ax, [spt]           ; /G: still refuse what the buffer and the registers cannot hold
        or ax, ax
        jz .bad
        cmp ax, 63
        ja .bad
        mov ax, [cyls]
        cmp ax, 1024
        ja .bad
        jmp .gok
.bad:   mov si, m_r_bad
        call puts
        jmp refuse
.gok:   ; ---- buffer: one track at the start of a 64 KB aligned segment above this program, inside the memory DOS gave us
        mov ax, cs
        add ax, 0x1FFF
        jc .nomem
        and ax, 0xF000
        mov [bufseg], ax
        add ax, 0x0800          ; 32 KB (>= 63 sectors)
        jc .nomem
        cmp ax, [2]             ; PSP: segment of the end of memory
        ja .nomem
        mov ax, [spt]
        shl ax, 9
        mov [trkbytes], ax
        jmp .mem
.nomem: mov si, m_r_mem
        call puts
        jmp refuse
.mem:   call mk_table
        mov ax, [spc]           ; bytes per cylinder -> the zero-extension operator for the whole-drive CRC
        mov bx, 512
        mul bx
        mov [chunk_lo], ax
        mov [chunk_hi], dx
        call calc_op
        mov si, m_start
        call puts
        call nl
        call get_ticks
        mov [t0_lo], ax
        mov [t0_hi], dx
        ; ---- every cylinder
        mov word [cyl], 0
.cyl:   mov word [crc_lo], 0xFFFF
        mov word [crc_hi], 0xFFFF
        mov word [errs_cyl], 0
        mov word [head], 0
.head:  call read_track
        mov ax, [bufseg]
        mov ds, ax
        xor si, si
        mov di, [cs:trkbytes]
        call crc_buf
        push cs
        pop ds
        inc word [head]
        mov ax, [head]
        cmp ax, [heads]
        jb .head
        mov ax, [crc_lo]
        not ax
        mov [cf_lo], ax
        mov ax, [crc_hi]
        not ax
        mov [cf_hi], ax
        mov si, m_c
        call puts
        mov ax, [cyl]
        xor dx, dx
        call pdec32
        mov si, m_c_crc
        call puts
        mov ax, [cf_lo]
        mov dx, [cf_hi]
        call phex32
        mov si, m_c_err
        call puts
        mov ax, [errs_cyl]
        xor dx, dx
        call pdec32
        call nl
        mov ax, [op_lo]         ; whole drive: all = x^(8*len) * all  xor  this cylinder's CRC
        mov dx, [op_hi]
        mov bx, [all_lo]
        mov cx, [all_hi]
        call multmodp
        xor ax, [cf_lo]
        xor dx, [cf_hi]
        mov [all_lo], ax
        mov [all_hi], dx
        mov ax, [errs_cyl]
        add [errs_lo], ax
        adc word [errs_hi], 0
        inc word [cyl]
        mov ax, [cyl]
        cmp ax, [cyls]
        jb .cyl
        ; ---- totals
        call get_ticks
        sub ax, [t0_lo]
        sbb dx, [t0_hi]
        jnc .tk
        add ax, TICKS_DAY & 0xFFFF      ; the tick counter wrapped at midnight
        adc dx, TICKS_DAY >> 16
.tk:    mov [el_lo], ax
        mov [el_hi], dx
        mov si, m_t
        call puts
        mov ax, [tot_lo]
        mov dx, [tot_hi]
        call pdec32
        mov si, m_t_err
        call puts
        mov ax, [errs_lo]
        mov dx, [errs_hi]
        call pdec32
        mov si, m_c_crc
        call puts
        mov ax, [all_lo]
        mov dx, [all_hi]
        call phex32
        mov si, m_t_tk
        call puts
        mov ax, [el_lo]
        mov dx, [el_hi]
        call pdec32
        mov si, m_t_sec
        call puts
        mov ax, [el_lo]         ; seconds = ticks * 10 / 182 (18.2 ticks/s)
        mul word [ten]
        mov [sec_lo], ax
        mov [sec_hi], dx
        mov ax, [el_hi]
        mul word [ten]
        add [sec_hi], ax
        mov ax, [sec_lo]
        mov dx, [sec_hi]
        mov bx, 182
        call divmod32
        call pdec32
        call nl
        mov ax, [errs_lo]
        or ax, [errs_hi]
        mov al, 0
        jz quit
        mov al, 1
quit:   mov ah, 0x4C
        int 0x21
usage:  mov si, m_usage
        call puts
        call flush
        mov al, 9
        jmp quit
refuse: call nl
        mov si, m_refused
        call puts
        call flush
        mov al, 2
        jmp quit

; ---- read one track ([cyl],[head]) into the buffer; every sector ends up as data or as 512 zero bytes
read_track:
        mov byte [tries], 0
.try:   mov byte [rd_s], 1
        mov al, [spt]
        mov [rd_n], al
        xor bx, bx
        call rd_sectors
        jnc .ok
        cmp byte [tries], RETRY
        jae .persec
        inc byte [tries]
        call do_reset
        jmp .try
.ok:    cmp byte [tries], 0
        je .ret
        mov si, m_r
        call puts
        mov ax, [cyl]
        xor dx, dx
        call pdec32
        mov al, '/'
        call putc
        mov ax, [head]
        xor dx, dx
        call pdec32
        mov si, m_r_n
        call puts
        mov al, [tries]
        xor ah, ah
        xor dx, dx
        call pdec32
        call nl
.ret:   ret
.persec: mov byte [rd_s], 1
        mov byte [rd_n], 1
.sl:    mov al, [rd_s]
        dec al
        xor ah, ah
        shl ax, 9
        mov bx, ax
        call rd_sectors
        jnc .sok
        mov [stat], ah
        mov si, m_e
        call puts
        mov ax, [cyl]
        xor dx, dx
        call pdec32
        mov al, '/'
        call putc
        mov ax, [head]
        xor dx, dx
        call pdec32
        mov al, '/'
        call putc
        mov al, [rd_s]
        xor ah, ah
        xor dx, dx
        call pdec32
        mov si, m_e_ah
        call puts
        mov al, [stat]
        call phex8
        call nl
        mov ax, [bufseg]        ; a failed sector counts as 512 zero bytes
        mov es, ax
        mov al, [rd_s]
        dec al
        xor ah, ah
        shl ax, 9
        mov di, ax
        xor ax, ax
        mov cx, 256
        cld
        rep stosw
        inc word [errs_cyl]
        call do_reset
.sok:   inc byte [rd_s]
        mov al, [rd_s]
        cmp al, [spt]
        jbe .sl
        ret

; reads [rd_n] sectors starting at sector [rd_s] of ([cyl],[head]) to [bufseg]:BX.  CF = error, AH = status
rd_sectors:
        mov ax, [bufseg]
        mov es, ax
        mov ax, [cyl]
        mov ch, al
        mov cl, ah
        ror cl, 2               ; cylinder bits 9-8 -> CL bits 7-6
        or cl, [rd_s]
        mov dh, [head]
        mov dl, DRV
        mov al, [rd_n]
        DISKCALL 2
        ret

do_reset:
        mov dl, DRV
        DISKCALL 0
        ret

; ---- CRC-32 over DS:SI, DI bytes (DS = buffer segment), state in [cs:crc_lo/hi]; the table is in the program segment
crc_buf:
        mov dx, [cs:crc_lo]
        mov cx, [cs:crc_hi]
.l:     lodsb
        xor al, dl
        mov bl, al
        xor bh, bh              ; (BH holds the high byte of the previous index * 4)
        add bx, bx
        add bx, bx
        mov dl, dh
        mov dh, cl
        mov cl, ch
        xor ch, ch
        xor dx, [cs:bx + crctab]
        xor cx, [cs:bx + crctab + 2]
        dec di
        jnz .l
        mov [cs:crc_lo], dx
        mov [cs:crc_hi], cx
        ret

mk_table:
        xor di, di
        mov bx, crctab
.t:     mov ax, di
        xor dx, dx
        mov cx, 8
.b:     shr dx, 1
        rcr ax, 1
        jnc .n
        xor dx, 0xEDB8
        xor ax, 0x8320
.n:     loop .b
        mov [bx], ax
        mov [bx + 2], dx
        add bx, 4
        inc di
        cmp di, 256
        jb .t
        ret

; zlib multmodp: DX:AX = a, CX:BX = b -> DX:AX = a*b mod the CRC-32 polynomial (reflected).  Clobbers CX, BX.
multmodp:
        push si
        push di
        push bp
        xor si, si
        xor di, di
        mov bp, 32
.l:     shl ax, 1
        rcl dx, 1
        jnc .nb
        xor si, bx
        xor di, cx
.nb:    shr cx, 1
        rcr bx, 1
        jnc .nx
        xor cx, 0xEDB8
        xor bx, 0x8320
.nx:    dec bp
        jnz .l
        mov ax, si
        mov dx, di
        pop bp
        pop di
        pop si
        ret

; op = x^(8*chunk) mod P   (zlib x2nmodp(len, 3))
calc_op:
        mov word [sq_lo], 0
        mov word [sq_hi], 0x4000        ; x^1
        mov cx, 3
.s3:    push cx
        call sq_sq
        pop cx
        loop .s3                        ; x^8 = one byte
        mov word [op_lo], 0
        mov word [op_hi], 0x8000        ; x^0
        mov si, [chunk_lo]
        mov di, [chunk_hi]
.nl:    mov ax, si
        or ax, di
        jz .done
        test si, 1
        jz .ns
        mov ax, [sq_lo]
        mov dx, [sq_hi]
        mov bx, [op_lo]
        mov cx, [op_hi]
        call multmodp
        mov [op_lo], ax
        mov [op_hi], dx
.ns:    shr di, 1
        rcr si, 1
        call sq_sq
        jmp .nl
.done:  ret
sq_sq:  mov ax, [sq_lo]                 ; sq = sq * sq
        mov dx, [sq_hi]
        mov bx, ax
        mov cx, dx
        call multmodp
        mov [sq_lo], ax
        mov [sq_hi], dx
        ret

get_ticks:                              ; DX:AX = BDA 40:6C
        push es
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        mov dx, [es:0x6E]
        pop es
        ret

; DX:AX / BX -> DX:AX quotient, CX remainder
divmod32:
        push si
        mov si, ax
        mov ax, dx
        xor dx, dx
        div bx
        xchg ax, si
        div bx
        mov cx, dx
        mov dx, si
        pop si
        ret

; ---- output: lines are built in lbuf and written to handle 1 (the console) by flush
putc:   push bx
        mov bx, [lp]
        mov [bx], al
        inc bx
        mov [lp], bx
        pop bx
        ret
puts:   push ax                         ; SI -> zero-terminated string
.l:     lodsb
        or al, al
        jz .d
        call putc
        jmp .l
.d:     pop ax
        ret
nl:     push ax
        mov al, 13
        call putc
        mov al, 10
        call putc
        pop ax
        call flush
        ret
flush:  pusha
        mov dx, lbuf
        mov cx, [lp]
        sub cx, dx
        jz .e
        mov bx, 1
        mov ah, 0x40
        int 0x21
        mov word [lp], lbuf
.e:     popa
        ret
phex8:  push ax                         ; AL
        shr al, 4
        call hexn
        pop ax
        and al, 15
hexn:   add al, '0'
        cmp al, '9'
        jbe .o
        add al, 'a' - '0' - 10
.o:     call putc
        ret
phex32: push ax                         ; DX:AX
        mov al, dh
        call phex8
        mov al, dl
        call phex8
        pop ax
        push ax
        mov al, ah
        call phex8
        pop ax
        call phex8
        ret
pdec32: pusha                           ; DX:AX
        xor cx, cx
.d:     mov bx, 10
        call divmod32_keep
        push bx
        inc cx
        mov bx, dx
        or bx, ax
        jnz .d
.p:     pop ax
        add al, '0'
        call putc
        loop .p
        popa
        ret
; DX:AX / 10 -> DX:AX, BX = remainder
divmod32_keep:
        push cx
        call divmod32
        mov bx, cx
        pop cx
        ret

code_end:
m_banner db 'WDREAD 1.0 (Atlas 286 bench kit): reads BIOS drive 81h through INT 13h CHS. Nothing is ever written.', 13, 10, 0
m_calls  db 'INT 13h calls in this program: AH=08h get parameters, AH=02h read, AH=00h reset (only after a read error). No write, format or verify call exists.', 13, 10, 0
m_format db 'LINES: C <cyl> crc=<crc32> err=<n> per cylinder; E <cyl>/<head>/<sec> ah=<hex> per unreadable sector (BIOS sector 1-based); a failed sector counts as 512 zero bytes in the CRCs.', 13, 10, 0
m_g      db 'G drive=81h cyl=', 0
m_g_h    db ' heads=', 0
m_g_s    db ' spt=', 0
m_g_t    db ' sectors=', 0
m_g_d    db ' drives=', 0
m_g_o    db ' override=', 0
m_no     db 'no', 0
m_yes    db 'yes', 0
m_r_08   db 'INT 13h AH=08h on drive 81h failed, ah=', 0
m_r_08b  db ' (drive absent?).', 0
m_r_abs  db 'Drive 81h is absent (INT 13h reports fewer than 2 fixed drives).', 0
m_r_geo  db 'Geometry is not 980/10/17 (use /G to override).', 0
m_r_bad  db 'Geometry not usable even with /G (sectors per track 1..63, cylinders 1..1024).', 0
m_r_mem  db 'Not enough memory for the track buffer.', 0
m_refused db 'REFUSED: no sector was read.', 13, 10, 0
m_start  db 'START', 0
m_c      db 'C ', 0
m_c_crc  db ' crc=', 0
m_c_err  db ' err=', 0
m_r      db 'R ', 0
m_r_n    db ' retries=', 0
m_e      db 'E ', 0
m_e_ah   db ' ah=', 0
m_t      db 'T sectors=', 0
m_t_err  db ' errors=', 0
m_t_tk   db ' ticks=', 0
m_t_sec  db ' secs=', 0
m_usage  db 'usage: WDREAD [/G]   reads BIOS drive 81h (expects 980/10/17; /G accepts what INT 13h AH=08h reports). Read only. Exit 0 ok, 1 read errors, 2 refused, 9 usage.', 13, 10, 0
ten      dw 10

        absolute $
        alignb 2
bss_beg:
fl_g     resb 1
tries    resb 1
rd_s     resb 1
rd_n     resb 1
stat     resb 1
drives   resb 1
lp       resw 1
spt      resw 1
cyls     resw 1
heads    resw 1
spc      resw 1
tot_lo   resw 1
tot_hi   resw 1
bufseg   resw 1
trkbytes resw 1
cyl      resw 1
head     resw 1
errs_cyl resw 1
errs_lo  resw 1
errs_hi  resw 1
crc_lo   resw 1
crc_hi   resw 1
cf_lo    resw 1
cf_hi    resw 1
all_lo   resw 1
all_hi   resw 1
op_lo    resw 1
op_hi    resw 1
sq_lo    resw 1
sq_hi    resw 1
chunk_lo resw 1
chunk_hi resw 1
t0_lo    resw 1
t0_hi    resw 1
el_lo    resw 1
el_hi    resw 1
sec_lo   resw 1
sec_hi   resw 1
bss_clr_end:
crctab   resb 1024
lbuf     resb 640
