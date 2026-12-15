; SPDX-License-Identifier: MIT
; Atlas 286 (universal) bench helper: FDTEST.COM, a direct INT 13h floppy exerciser (own code, D2).   nasm -f bin fdtest.asm -o FDTEST.COM
; usage: FDTEST A | FDTEST B   [/N] [/M] [/I] | [/V] | [/W]       (run it from the hard disk, not from the floppy under test)
;   (none)  FORMAT test: for cylinders 0-2, both heads: AH=05h format track, AH=03h write a pattern, AH=02h read back + compare, AH=04h verify;
;           ERASES those tracks.
;   /N      NO-FORMAT test (M9f): skips AH=05h; write, read-back compare and verify on the LAST cylinder only (79 on a 1.44 MB disk), both heads.
;           For an already formatted disk; it overwrites that one cylinder (warns, asks Y/N).
;   /M      (M9f) waits about 1 second (19 timer ticks, never less than 986 ms) before every FORMAT call, so the drive motor has certainly reached
;           speed and the head has settled: tests the "format starts too early" hypothesis on iron without a new ROM.
;   (always) after the first failed track READ: a SECTOR MAP, every sector of that track read alone (S01=.. S12=..): all missing, or only some?
;   /I      (M9f) READ ID (cmd 4Ah) issued straight at the FDC (polled, bounded) before the test (what IDs does the track hold?), after every FORMAT, and after every failed READ:
;           shows whether the FDC finds ANY sector header on the track, and which C,H,R,N (valid ids / Missing Address Mark / no answer). This is the one place FDTEST writes to ports.
;   /V      (cross-machine kit) READ-ONLY VERIFY of the WHOLE disk against the pattern below: AH=02h per track (up to 3 tries, each logged), compare, one line per bad track
;           (AH, ST0/ST1/ST2 decoded, count of differing bytes, first differing offset), summary "N of T tracks identical" (T = 160 on a 1.44 MB disk);
;           stops after 3 consecutive AH=80h; the log is flushed before every retry and every 10 tracks. Nothing is written.
;   /V /I   (M14 T1) the /V pass also asks the FDC for ONE sector header per track side (READ ID, polled, bounded) and prints a compact cylinder list line
;           `ID cc/h: C= H= R= N=`; a header whose C or H differs from the track side being read is marked SHIFTED, and a side with no answer or no readable header is marked NOID;
;           a summary line counts both. The id is read right after the first read try, before the failure reset, so it is the track the BIOS had just seeked to. Nothing extra is written.
;   /W      (cross-machine kit) WRITES the whole disk: warns, Y/N, then every track AH=05h format + AH=03h write of the pattern (every non-zero AH logged, log flushed before
;           every FORMAT), then runs the /V pass automatically. The PC side is tools/benchkit/floppyx.py (mkimage/check use the same pattern; tests/test_floppyx.py proves it).
; PATTERN (single definition, mirrored by floppyx.py PATTERN SPEC): a track = spt sectors x 512 bytes (1.44 MB: 18 x 512 = 9216); byte i of the track =
;   (cyl*31 + head*17 + (i and 255)*7 + (i shr 8)) mod 256;  tracks in order cylinder 0..maxcyl, head 0 then 1 (disk offset = (cyl*2 + head) * spt * 512 + i).
; Before anything is written (M9f) a PRE-READ shows whether the disk was readable at all: AH=02h of cylinder 0 head 0 (the whole track), then of
; the boot sector alone, which is decoded (jump, OEM name, media byte, bytes/sector, sectors/track, 55AAh signature). With /N the target cylinder is pre-read too.
; EVERY call is reported with its input registers, the AH status and CF it returned, BDA 40:41 (last status), 40:90 (drive A media state; 40:91 for B)
; and the ticks it took (t=, 18.2 per second); then on a second line the FDC result bytes the BIOS stored at BDA 40:42-48 (ST0 ST1 ST2 C H R N), with the
; ST0/ST1/ST2 bits in words (No Data, Missing Address Mark, Not Writable, CRC error, Overrun ...). 40:42-48 are set to FFh before each call, so "untouched"
; means the call never completed an FDC command. The log (FDTEST.LOG, current drive) is flushed before every FORMAT / WRITE track and before the read pass.
; The full-disk read pass (AH=02h per track, read-only) stops after 3 consecutive AH=80h (timeout) results instead of scanning all 160 tracks.
; It WARNS that it erases and asks Y/N first. Interrupts, DMA and the FDC are used only through INT 13h, except /I (READ ID) and the read-only 8237 channel 2 readback.
        cpu 286
        bits 16
        org 0x100
LOGSZ   equ 44000
start:  mov sp, 0xFFF0
        mov bx, 0x1000                  ; shrink to 64 KB so a DMA-clean work area can be allocated
        mov ah, 0x4A
        int 0x21
        mov byte [drive], 0xFF
        mov si, 0x81
.sk:    lodsb
        cmp al, ' '
        je .sk
        cmp al, 13
        je .args_done
        cmp al, '/'
        je .opt
        or al, 0x20
        cmp al, 'a'
        je .a
        cmp al, 'b'
        jne usage
        mov byte [drive], 1
        jmp short .sk
.a:     mov byte [drive], 0
        jmp short .sk
.opt:   lodsb
        or al, 0x20
        cmp al, 'n'
        je .on
        cmp al, 'i'
        je .oi
        cmp al, 'm'
        je .om
        cmp al, 'v'
        je .ov
        cmp al, 'w'
        je .ow
        jmp usage
.on:    mov byte [opt_n], 1
        jmp .sk
.om:    mov byte [opt_m], 1
        jmp .sk
.oi:    mov byte [opt_i], 1
        jmp .sk
.ov:    mov byte [opt_v], 1
        jmp .sk
.ow:    mov byte [opt_w], 1
        jmp .sk
.args_done:
        cmp byte [drive], 0xFF
        je usage
.got:   mov bx, 0x2000                  ; 128 KB work area; use the 64 KB window that starts on a 64 KB physical boundary
        mov ah, 0x48
        int 0x21
        jc nomem
        add ax, 0x0FFF
        and ax, 0xF000
        mov [segA], ax                  ; buffer A (write data / read pass), up to 18 KB
        add ax, 0x500
        mov [segB], ax                  ; buffer B (read-back / pre-read), up to 18 KB
        add ax, 0x500
        mov [segL], ax                  ; format address list (4 bytes per sector)
        mov dl, [drive]
        mov ax, 0x0800
        int 0x13
        jc .bad8
        mov [dtype], bl
        mov [maxcyl], ch
        and cl, 0x3F
        mov [spt], cl
        mov al, bl
        or al, al
        jnz .have
.bad8:  mov si, m_nodrv
        call puts
        jmp done
.have:  mov si, m_title
        call puts
        mov al, [drive]
        add al, 'A'
        call putc
        mov si, m_type
        call puts
        mov al, [dtype]
        call phex8
        mov si, m_geo
        call puts
        mov al, [maxcyl]
        call phex8
        mov si, m_geo2
        call puts
        mov al, [spt]
        call phex8
        call crlf
        mov si, m_mode
        call puts
        mov si, m_modev                 ; M13 (iron 2026-10-10): the header names the mode actually run; /V printed "FORMAT test" although it formats nothing
        cmp byte [opt_v], 0
        jne .m1
        mov si, m_modew
        cmp byte [opt_w], 0
        jne .m1
        mov si, m_modef
        cmp byte [opt_n], 0
        je .m1
        mov si, m_moden
.m1:    call puts
        mov si, m_modem0
        cmp byte [opt_m], 0
        je .m2
        mov si, m_modem1
.m2:    call puts
        ; ---- 1. reset, change line, set media (no writes)
        mov si, n_reset
        xor ax, ax
        xor cx, cx
        call call13
        mov si, n_chg
        mov ah, 0x16
        xor cx, cx
        call call13
        mov si, n_setm
        mov ah, 0x18
        mov ch, [maxcyl]
        mov cl, [spt]
        xor dh, dh
        call call13
        cmp byte [opt_v], 0
        je .nov
        call vall                       ; /V: whole-disk read-only verify, then done
        jmp done
.nov:   cmp byte [opt_w], 0
        je .now
        mov si, m_warnw
        call puts
        mov si, m_ask
        call puts
.askw:  mov ah, 8
        int 0x21
        or al, 0x20
        cmp al, 'y'
        je .gow
        cmp al, 'n'
        jne .askw
        mov si, m_no
        call puts
        jmp done
.gow:   mov si, m_yes
        call puts
        call wall                       ; /W: format + write every track, then the /V pass
        call vall
        jmp done
.now:
        ; ---- 2. PRE-READ: was the disk readable BEFORE anything is erased?
        mov si, m_prehdr
        call puts
        mov byte [preok], 1
        mov byte [inpre], 1
        mov byte [cyl], 0
        mov byte [head], 0
        call preread_track
        cmp byte [opt_i], 0
        je .nri0
        call readid
.nri0:  mov si, n_pbs
        mov ah, 2
        mov al, 1
        xor ch, ch
        mov cl, 1
        xor dh, dh
        mov es, [segB]
        xor bx, bx
        call call13
        jc .pbsfail
        call show_boot
        jmp short .pbsdone
.pbsfail: mov byte [preok], 0
        mov si, m_pbsfail
        call puts
.pbsdone:
        cmp byte [opt_n], 0
        je .warn
        mov al, [maxcyl]
        mov [cyl], al
        mov byte [head], 0
        call preread_track
        mov byte [head], 1
        call preread_track
.warn:  mov byte [inpre], 0
        cmp byte [preok], 0
        jne .w1
        mov si, m_prebad
        call puts
.w1:    mov si, m_warn
        call puts
        cmp byte [opt_n], 0
        je .w2
        mov si, m_warnn
        call puts
.w2:    mov si, m_ask
        call puts
.ask:   mov ah, 8
        int 0x21
        or al, 0x20
        cmp al, 'y'
        je .go
        cmp al, 'n'
        jne .ask
        mov si, m_no
        call puts
        jmp done
.go:    mov si, m_yes
        call puts
        ; ---- 3. format (unless /N), write, read back + compare, verify
        mov byte [cstart], 0
        mov byte [cend], 3
        mov byte [dofmt], 1
        cmp byte [opt_n], 0
        je .loops
        mov al, [maxcyl]
        mov [cstart], al
        inc al
        mov [cend], al
        mov byte [dofmt], 0
.loops: mov al, [cstart]
        mov [cyl], al
.cy:    mov byte [head], 0
.hd:    call flush_log                  ; the log on disk shows the last step before a risky one
        cmp byte [dofmt], 0
        je .nof
        cmp byte [opt_m], 0
        je .nm
        call wait1s
.nm:    call mklist
        mov si, n_fmt
        mov ah, 5
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov es, [segL]
        xor bx, bx
        call call13
        cmp byte [opt_i], 0
        je .nof
        call readid
.nof:   call fillpat
        mov si, n_wr
        mov ah, 3
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov es, [segA]
        xor bx, bx
        call call13
        mov si, n_rd
        mov ah, 2
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov es, [segB]
        xor bx, bx
        call call13
        jnc .rok
        cmp byte [opt_i], 0
        je .nri1
        call readid
.nri1:  cmp byte [mapped], 0            ; once per run, after the first failed track READ: which sectors of that track can be read one by one?
        jne .rok
        mov byte [mapped], 1
        call secmap
.rok:   call compare
        mov si, n_vf
        mov ah, 4
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        xor bx, bx
        call call13
        inc byte [head]
        cmp byte [head], 2
        jb .hd
        inc byte [cyl]
        mov al, [cyl]
        cmp al, [cend]
        jb .cy
        call flush_log
        ; ---- 4. full-disk read pass, bounded: 3 consecutive AH=80h end it
        mov si, m_pass
        call puts
        mov word [rp_n], 0
        mov word [rp_e], 0
        mov byte [rp_first], 0xFF
        mov byte [rp_c80], 0
        mov byte [rp_abort], 0
        mov byte [cyl], 0
.rc:    mov byte [head], 0
.rh:    mov byte [in_ax + 1], 2
        mov ah, 2
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov dl, [drive]
        mov es, [segB]
        xor bx, bx
        call fillbda
        int 0x13
        inc word [rp_n]
        mov al, 0
        jnc .ok
        mov al, ah
        or al, al
        jnz .er
        mov al, 0xFF
.er:    inc word [rp_e]
        mov [rp_last], al
        cmp byte [rp_first], 0xFF
        jne .nf
        mov [rp_first], al
        mov bl, [cyl]
        mov [rp_fc], bl
        mov bl, [head]
        mov [rp_fh], bl
.nf:    cmp al, 0x80
        jne .n80
        inc byte [rp_c80]
        jmp short .c80
.n80:   mov byte [rp_c80], 0
.c80:   mov si, m_rerr
        call puts
        mov al, [cyl]
        call phex8
        mov al, '/'
        call putc
        mov al, [head]
        call phex8
        mov si, m_ah
        call puts
        mov al, [rp_last]
        call phex8
        call crlf
        call show_fdc
        call show_dma
        xor ax, ax
        int 0x13                        ; reset after an error so the next track gets a clean controller
        cmp byte [rp_c80], 3
        jb .ok
        mov byte [rp_abort], 1
        jmp short .sum
.ok:    inc byte [head]
        cmp byte [head], 2
        jb .rh
        mov al, [cyl]
        inc byte [cyl]
        cmp al, [maxcyl]
        jb .rc
.sum:   cmp byte [rp_abort], 0
        je .noab
        mov si, m_abort
        call puts
        mov al, [cyl]
        call phex8
        mov al, '/'
        call putc
        mov al, [head]
        call phex8
        call crlf
.noab:  mov si, m_sum
        call puts
        mov ax, [rp_n]
        call pdec
        mov si, m_sum2
        call puts
        mov ax, [rp_e]
        call pdec
        call crlf
        mov si, m_end
        call puts
        cmp word [rp_e], 0
        jne .rf
        cmp byte [anyfail], 0
        jne .rf
        mov si, m_allok
        call puts
        jmp short done
.rf:    mov si, m_somebad
        call puts
done:   call flush_log
        mov ax, 0x4C00
        int 0x21
usage:  mov si, m_usage
        call puts
        jmp done
nomem:  mov si, m_nomem
        call puts
        jmp done

; ---- pre-read one track: [cyl], [head] (whole track, AH=02h into buffer B); a failure clears [preok]
preread_track:
        mov si, n_pre
        mov ah, 2
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov es, [segB]
        xor bx, bx
        call call13
        jnc .r
        mov byte [preok], 0
.r:     ret

; ---- show_boot: decode the boot sector just read into buffer B
show_boot:
        push es
        mov es, [segB]
        mov si, m_bs0
        call puts
        xor di, di
        mov cx, 3
.j:     mov al, [es:di]
        call phex8
        mov al, ' '
        call putc
        inc di
        loop .j
        mov si, m_bs1
        call puts
        mov di, 3
        mov cx, 8
.o:     mov al, [es:di]
        cmp al, 0x20
        jb .dot
        cmp al, 0x7E
        jbe .pc
.dot:   mov al, '.'
.pc:    call putc
        inc di
        loop .o
        mov si, m_bs2
        call puts
        mov al, [es:0x15]
        call phex8
        mov si, m_bs3
        call puts
        mov ax, [es:0x0B]
        call phex16
        mov si, m_bs4
        call puts
        mov ax, [es:0x18]
        call phex16
        mov si, m_bs5
        call puts
        mov al, [es:0x1FE]
        call phex8
        mov al, ' '
        call putc
        mov al, [es:0x1FF]
        call phex8
        mov si, m_bsok
        cmp word [es:0x1FE], 0xAA55
        je .s
        mov si, m_bsbad
.s:     call puts
        mov si, m_bs6
        call puts
        mov cx, 16
        xor di, di
.h:     mov al, [es:di]
        call phex8
        mov al, ' '
        call putc
        inc di
        loop .h
        call crlf
        pop es
        ret

; ---- wait1s: 19 timer ticks (BDA 40:6C), at least 18 whole periods = 986 ms
wait1s: push es
        mov si, m_wait
        call puts
        mov ax, 0x40
        mov es, ax
        mov bx, [es:0x6C]
        xor dx, dx                      ; safety: gives up after about 20 s of polling if the timer is dead
.l:     mov ax, [es:0x6C]
        sub ax, bx
        cmp ax, 19
        jae .d
        inc dx
        jnz .l
        mov si, m_waitto
        call puts
.d:     pop es
        ret

; ---- fillbda: set BDA 40:42-48 to FFh so a call that never reached the FDC is recognisable
fillbda:push ds
        push ax
        mov ax, 0x40
        mov ds, ax
        mov byte [0x42], 0xFF
        mov byte [0x43], 0xFF
        mov byte [0x44], 0xFF
        mov byte [0x45], 0xFF
        mov byte [0x46], 0xFF
        mov byte [0x47], 0xFF
        mov byte [0x48], 0xFF
        pop ax
        pop ds
        ret

; ---- show_fdc: second line, the FDC result bytes at 40:42-48 decoded (ST0 ST1 ST2 C H R N)
show_fdc:
        push ax
        push bx
        push cx
        push dx
        push si
        push di
        push es
        cmp byte [idmode], 0            ; idmode: fdcbuf was filled by readid, do not overwrite it from the BDA
        jne .nocopy
        push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, cs
        mov es, ax
        mov si, 0x42
        mov di, fdcbuf
        mov cx, 7
        rep movsb
        pop ds
.nocopy: mov si, [lblp]
        call puts
        mov bx, fdcbuf
        mov cx, 7
        mov al, 0xFF
.chk:   and al, [bx]
        inc bx
        loop .chk
        cmp al, 0xFF
        jne .have
        mov si, m_fnone
        call puts
        jmp .out
.have:  cmp byte [dodec], 0
        jne .named
        mov si, m_fraw                  ; not a transfer call: 40:42 = ST0 and 40:43 = PCN of a SENSE INTERRUPT, the rest is not an FDC result
        call puts
        mov bx, fdcbuf
        mov cx, 7
.raw:   mov al, [bx]
        call phex8
        mov al, ' '
        call putc
        inc bx
        loop .raw
        jmp .out
.named: mov si, m_fst0
        call puts
        mov al, [fdcbuf]
        call phex8
        mov si, m_fst1
        call puts
        mov al, [fdcbuf + 1]
        call phex8
        mov si, m_fst2
        call puts
        mov al, [fdcbuf + 2]
        call phex8
        mov si, m_fc
        call puts
        mov al, [fdcbuf + 3]
        call phex8
        mov si, m_fh
        call puts
        mov al, [fdcbuf + 4]
        call phex8
        mov si, m_fr
        call puts
        mov al, [fdcbuf + 5]
        call phex8
        mov si, m_fn
        call puts
        mov al, [fdcbuf + 6]
        call phex8
        cmp byte [dodec], 0
        je .out
        mov al, [fdcbuf]
        and al, 0xF8                    ; head/drive bits (2-0) are not errors
        jz .s1
        mov si, m_dst0
        call puts
        mov al, [fdcbuf]
        mov si, t_st0
        call decode
.s1:    mov al, [fdcbuf + 1]
        test al, al
        jz .s2
        mov si, m_dst1
        call puts
        mov al, [fdcbuf + 1]
        mov si, t_st1
        call decode
.s2:    mov al, [fdcbuf + 2]
        test al, al
        jz .out
        mov si, m_dst2
        call puts
        mov al, [fdcbuf + 2]
        mov si, t_st2
        call decode
.out:   call crlf
        pop es
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret

; ---- readid (/I): READ ID (cmd 4Ah) straight at the FDC for [drive], [head], polled and bounded (~2 s on the timer ticks); prints ST0 ST1 ST2 C H R N like a transfer call.
; The BIOS has left the motor on, the data rate set and the head where its last call put it. It tells what the FDC finds on the track: valid IDs (e.g. C=00 H=00 R=01 N=02) or
; Missing Address Mark (nothing readable on the track) or no answer at all. IRQ 6 fires at the end; the BIOS clears its flag before its next command.
readid: push ax
        push bx
        push cx
        push dx
        push si
        push di
        call rdid_raw
        jc .to
        mov byte [idmode], 1
        mov byte [dodec], 1
        mov word [lblp], m_f0b
        call show_fdc
        mov byte [idmode], 0
        mov word [lblp], m_f0
        jmp short .x
.to:    mov si, m_ridto
        call puts
.x:     pop di
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret
; ---- rdid_raw: the READ ID command itself for [drive], [head]; the 7 result bytes go to fdcbuf; CF = the FDC did not answer in time. Registers are the caller's to save.
rdid_raw:
        mov bl, 0x80
        call fdc_wait
        jc .to
        mov dx, 0x3F5
        mov al, 0x4A
        out dx, al
        mov bl, 0x80
        call fdc_wait
        jc .to
        mov al, [head]
        shl al, 2
        or al, [drive]
        mov dx, 0x3F5
        out dx, al
        mov di, fdcbuf
        mov cx, 7
.r:     mov bl, 0xC0
        call fdc_wait
        jc .to
        mov dx, 0x3F5
        in al, dx
        mov [di], al
        inc di
        loop .r
        clc
        ret
.to:    stc
        ret

; ---- vid (/V /I): one READ ID for the track side [cyl]/[head] just read, printed as a compact cylinder-list line; counts headers that name another cylinder/head (vi_shift) and sides with no readable header (vi_none)
vid:    cmp byte [opt_i], 0
        je .ret
        push ax
        push bx
        push cx
        push dx
        push si
        push di
        inc word [vi_n]
        mov si, m_vid
        call puts
        call put_ch
        mov si, m_vid2
        call puts
        call rdid_raw
        jc .none
        mov al, [fdcbuf]
        and al, 0xC0
        jnz .none                       ; ST0 interrupt-code bits set: abnormal termination, no header came back
        mov si, m_vidc
        call puts
        mov al, [fdcbuf + 3]
        call phex8
        mov si, m_vidh
        call puts
        mov al, [fdcbuf + 4]
        call phex8
        mov si, m_vidr
        call puts
        mov al, [fdcbuf + 5]
        call phex8
        mov si, m_vidn
        call puts
        mov al, [fdcbuf + 6]
        call phex8
        mov al, [fdcbuf + 3]
        cmp al, [cyl]
        jne .sh
        mov al, [fdcbuf + 4]
        cmp al, [head]
        je .eol
.sh:    inc word [vi_shift]
        mov si, m_vids
        call puts
        jmp short .eol
.none:  inc word [vi_none]
        mov si, m_vidx
        call puts
.eol:   call crlf
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
.ret:   ret

fdc_wait:                               ; BL = wanted MSR & C0h (80h: ready for a byte to the FDC, C0h: result byte waiting); CF = not within 37 ticks
        push ax
        push cx
        push dx
        push es
        mov ax, 0x40
        mov es, ax
        mov cx, [es:0x6C]
.l:     mov dx, 0x3F4
        in al, dx
        and al, 0xC0
        cmp al, bl
        je .ok
        mov ax, [es:0x6C]
        sub ax, cx
        cmp ax, 37
        jb .l
        stc
        jmp short .r
.ok:    clc
.r:     pop es
        pop dx
        pop cx
        pop ax
        ret

; ---- secmap: after the first failed track READ, read sector 1..spt of [cyl]/[head] one at a time (AH=02h AL=1) and print each AH: is EVERY sector missing, or only some (e.g. only sector 1)?
; Stops after 3 consecutive AH=80h. A failed track READ only says that the FIRST sector it needed (R=1) was not found.
secmap: push ax
        push bx
        push cx
        push dx
        push si
        push es
        mov si, m_map0
        call puts
        mov al, [cyl]
        call phex8
        mov al, '/'
        call putc
        mov al, [head]
        call phex8
        call crlf
        mov byte [mr], 1
        mov byte [m80], 0
.l:     call fillbda
        mov ah, 2
        mov al, 1
        mov ch, [cyl]
        mov cl, [mr]
        mov dh, [head]
        mov dl, [drive]
        mov es, [segB]
        xor bx, bx
        int 0x13
        mov al, 0
        jnc .ok
        mov al, ah
.ok:    mov [mrah], al
        cmp al, 0x80
        jne .n80
        inc byte [m80]
        jmp short .p
.n80:   mov byte [m80], 0
.p:     mov si, m_maps
        call puts
        mov al, [mr]
        call phex8
        mov al, '='
        call putc
        mov al, [mrah]
        call phex8
        cmp byte [m80], 3
        jae .stop
        mov al, [mr]
        inc al
        mov [mr], al
        cmp al, [spt]
        jbe .l
        jmp short .e
.stop:  mov si, m_mapstop
        call puts
.e:     call crlf
        pop es
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret

; ---- show_dma: third line after a transfer call: the 8237 channel 2 registers read back. After a complete transfer the count has wrapped to FFFF and the address has
; advanced by the bytes moved (FORMAT of 18 sectors = 72 = 0048h, READ/WRITE/VERIFY of 18 sectors = 9216 = 2400h). A count that did NOT wrap means the FDC asked for fewer bytes than the BIOS programmed.
show_dma:
        push ax
        push bx
        push cx
        push dx
        push si
        cmp byte [dodec], 0
        je .r
        out 0x0C, al                    ; clear the byte-pointer flip-flop (value irrelevant)
        in al, 0x04
        mov bl, al
        in al, 0x04
        mov bh, al
        in al, 0x05
        mov cl, al
        in al, 0x05
        mov ch, al
        in al, 0x81
        mov dl, al
        mov si, m_dma0
        call puts
        mov ax, bx
        call phex16
        mov si, m_dma1
        call puts
        mov ax, cx
        call phex16
        mov si, m_dma2
        call puts
        mov al, dl
        call phex8
        call crlf
.r:     pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret

; decode: AL = value, SI = table (db mask, asciiz text; ends with a 0 mask); prints [text, text] for each set bit
decode: mov bl, al
        xor bh, bh
.n:     lodsb
        test al, al
        jz .end
        test al, bl
        jz .skip
        push ax
        test bh, bh
        jnz .sep
        mov al, '['
        call putc
        jmp short .pr
.sep:   mov al, ','
        call putc
        mov al, ' '
        call putc
.pr:    pop ax
        mov bh, 1
        call puts
        jmp short .n
.skip:  lodsb
        test al, al
        jnz .skip
        jmp short .n
.end:   test bh, bh
        jz .r
        mov al, ']'
        call putc
.r:     ret

t_st0:  db 0x40, 'abnormal termination', 0
        db 0x80, 'invalid command / ready changed', 0
        db 0x10, 'equipment check', 0
        db 0x08, 'Not Ready', 0
        db 0
t_st1:  db 0x80, 'End of Cylinder', 0
        db 0x20, 'CRC error', 0
        db 0x10, 'Overrun', 0
        db 0x04, 'No Data', 0
        db 0x02, 'Not Writable', 0
        db 0x01, 'Missing Address Mark', 0
        db 0
t_st2:  db 0x40, 'Control Mark', 0
        db 0x20, 'Data CRC error', 0
        db 0x10, 'Wrong Cylinder', 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
        db 0x02, 'Bad Cylinder', 0
%else
        db 0x02, 'bad track (cyl FFh)', 0
%endif
        db 0x01, 'Missing Data Address Mark', 0
        db 0

; ---- call13: SI = name; AX CX DX(DH) ES:BX already set (DL is forced to the drive); prints input regs, result AH, CF, 40:41, 40:90/91, ticks, then the FDC bytes
call13: mov dl, [drive]
        mov [in_ax], ax
        mov [in_cx], cx
        mov [in_dx], dx
        mov [in_bx], bx
        mov [in_es], es
        call puts
        mov al, ' '
        call putc
        mov al, [cyl]
        call phex8
        mov al, '/'
        call putc
        mov al, [head]
        call phex8
        mov si, m_in
        call puts
        mov ax, [in_ax]
        call phex16
        mov si, m_cx
        call puts
        mov ax, [in_cx]
        call phex16
        mov si, m_dx
        call puts
        mov ax, [in_dx]
        call phex16
        call fillbda
        mov byte [dodec], 0             ; ST1/ST2 are decoded only for AH=02h-05h (other calls leave SENSE INTERRUPT data: ST0, PCN)
        mov al, [in_ax + 1]
        cmp al, 2
        jb .nd
        cmp al, 5
        ja .nd
        mov byte [dodec], 1
.nd:    push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x6C]
        pop ds
        mov [t0], ax
        mov ax, [in_ax]
        mov cx, [in_cx]
        mov dx, [in_dx]
        mov bx, [in_bx]
        mov es, [in_es]
        int 0x13
        pushf
        mov [out_ax], ax
        push ds
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x6C]
        pop ds
        sub ax, [t0]
        mov [tdiff], ax
        pop ax
        and ax, 1
        mov [out_cf], al
        mov si, m_out
        call puts
        mov al, [out_ax + 1]
        call phex8
        mov si, m_cf
        call puts
        mov al, [out_cf]
        add al, '0'
        call putc
        push ds
        mov ax, 0x40
        mov ds, ax
        mov al, [0x41]
        mov bl, [0x90]
        cmp byte [cs:drive], 0
        je .a
        mov bl, [0x91]
.a:     pop ds
        push bx
        mov si, m_41
        call puts
        call phex8
        mov si, m_90
        call puts
        pop bx
        mov al, bl
        call phex8
        mov si, m_t
        call puts
        mov ax, [tdiff]
        call pdec
        call crlf
        call show_fdc
        call show_dma
        cmp byte [out_cf], 0
        je .good
        cmp byte [inpre], 0             ; a failed PRE-READ is reported (NOTE line), not counted as a test failure: a blank disk may be formatted next
        jne .good
        cmp byte [out_ax + 1], 6        ; AH=06 from the change-line call is the expected "disk changed" answer
        je .good
        mov byte [anyfail], 1
.good:  mov ax, [out_ax]
        clc
        cmp byte [out_cf], 0
        je .r
        stc
.r:     ret

; format address list: spt entries of C, H, R, N=2
mklist: push es
        mov es, [segL]
        xor di, di
        mov cl, [spt]
        mov bl, 1
.l:     mov al, [cyl]
        stosb
        mov al, [head]
        stosb
        mov al, bl
        stosb
        mov al, 2
        stosb
        inc bl
        dec cl
        jnz .l
        pop es
        ret
; pattern for the current track in buffer A: byte i = cyl*31 + head*17 + (i & 255)*7 + (i >> 8)
fillpat:push es
        mov es, [segA]
        xor di, di
        mov al, [cyl]
        mov ah, 31
        mul ah
        mov bl, al
        mov al, [head]
        mov ah, 17
        mul ah
        add bl, al
        mov al, [spt]
        xor ah, ah
        mov cx, 512
        mul cx
        mov cx, ax
        xor si, si
.f:     mov ax, si
        mov dh, ah
        mov dl, 7
        mul dl
        add al, bl
        add al, dh
        stosb
        inc si
        loop .f
        pop es
        ret
compare_q:
        push ds
        push es
        mov al, [spt]
        xor ah, ah
        mov cx, 512
        mul cx
        mov cx, ax
        mov es, [segB]
        mov ds, [segA]
        ; (ES first: after DS changes, [segB] would be read through the new DS)
        xor si, si
        xor di, di
        xor bx, bx                      ; mismatch count
        mov dx, 0xFFFF                  ; first mismatch offset
.c:     mov al, [si]
        cmp al, [es:di]
        je .s
        inc bx
        cmp dx, 0xFFFF
        jne .s
        mov dx, si
.s:     inc si
        inc di
        loop .c
        pop es
        pop ds
        mov [cmp_n], bx
        mov [cmp_f], dx
        ret
compare:call compare_q
        mov bx, [cmp_n]
        mov si, m_cmp
        call puts
        test bx, bx
        jnz .bad
        mov si, m_cmpok
        call puts
        ret
.bad:   mov byte [anyfail], 1
        mov si, m_cmpbad
        call puts
        mov ax, bx
        call pdec
        mov si, m_cmpat
        call puts
        mov ax, [cmp_f]
        call phex16
        call crlf
        ret


; ---- rawcall: AX CX DH ES:BX set by the caller; DL forced to the drive; 40:42-48 pre-filled with FFh; returns CF and AH like INT 13h
rawcall:mov dl, [drive]
        call fillbda
        int 0x13
        ret

; ---- put_ch: print [cyl]/[head] as two hex bytes
put_ch: mov al, [cyl]
        call phex8
        mov al, '/'
        call putc
        mov al, [head]
        jmp phex8

; ---- track_count: ([maxcyl]+1) cylinders x 2 heads -> AX
track_count:
        mov al, [maxcyl]
        xor ah, ah
        inc ax
        shl ax, 1
        ret

; ---- vtrack: verify [cyl]/[head]: up to 3 tries of AH=02h into buffer B, compare with the pattern; CF clear = identical; prints the BAD/DIFF lines
vtrack: call fillpat
        mov byte [vt_tries], 0
.try:   inc byte [vt_tries]
        cmp byte [vt_tries], 1
        je .nofl
        call flush_log                  ; before a retry
.nofl:  mov ah, 2
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov es, [segB]
        xor bx, bx
        call rawcall
        jnc .got
        mov al, ah
        or al, al
        jnz .e1
        mov al, 0xFF
.e1:    mov [vt_last], al
        cmp al, 0x80
        jne .n80
        inc byte [vt_c80]
        jmp short .p
.n80:   mov byte [vt_c80], 0
.p:     mov si, m_vbad
        call puts
        call put_ch
        mov si, m_vtry
        call puts
        mov al, [vt_tries]
        add al, '0'
        call putc
        mov si, m_ah
        call puts
        mov al, [vt_last]
        call phex8
        call crlf
        mov byte [dodec], 1
        call show_fdc                   ; ST0/ST1/ST2 decoded, before the reset below can touch the BDA
        cmp byte [vt_tries], 1
        jne .noid
        call vid                        ; T1: the header the FDC sees on this track, before the reset below moves the head
.noid:  xor ax, ax
        call rawcall                    ; reset so the next try starts on a clean controller
        cmp byte [vt_c80], 3
        jae .abort
        cmp byte [vt_tries], 3
        jb .try
        stc
        ret
.abort: mov byte [vt_ab], 1
        stc
        ret
.got:   mov byte [vt_c80], 0
        cmp byte [vt_tries], 1
        jne .noid2
        call vid                        ; T1: a track that read fine on the first try
.noid2: call compare_q
        cmp word [cmp_n], 0
        jne .dif
        cmp byte [vt_tries], 1
        je .same
        mov si, m_vokr
        call puts
        mov al, [vt_tries]
        add al, '0'
        call putc
        mov al, ' '
        call putc
        call put_ch
        call crlf
.same:  clc
        ret
.dif:   mov si, m_vdif
        call puts
        call put_ch
        mov al, ' '
        call putc
        mov ax, [cmp_n]
        call pdec
        mov si, m_cmpat
        call puts
        mov ax, [cmp_f]
        call phex16
        call crlf
        stc
        ret

; ---- vall: the /V pass over the whole disk, then the summary
vall:   mov si, m_vhdr
        call puts
        call track_count
        mov [vt_tot], ax
        mov word [vt_ok], 0
        mov word [vt_n], 0
        mov byte [vt_c80], 0
        mov byte [vt_ab], 0
        mov byte [vt_cnt], 0
        mov byte [cyl], 0
.cy:    mov byte [head], 0
.hd:    call flush_log_10
        call vtrack
        inc word [vt_n]
        jc .bad
        inc word [vt_ok]
.bad:   cmp byte [vt_ab], 0
        jne .stop
        inc byte [head]
        cmp byte [head], 2
        jb .hd
        mov al, [cyl]
        inc byte [cyl]
        cmp al, [maxcyl]
        jb .cy
        jmp short .sum
.stop:  mov si, m_vab
        call puts
        call put_ch
        call crlf
.sum:   cmp byte [opt_i], 0
        je .nosum
        mov si, m_visum
        call puts
        mov ax, [vi_n]
        call pdec
        mov si, m_visum2
        call puts
        mov ax, [vi_shift]
        call pdec
        mov si, m_visum3
        call puts
        mov ax, [vi_none]
        call pdec
        mov si, m_visum4
        call puts
.nosum: mov si, m_vsum
        call puts
        mov ax, [vt_ok]
        call pdec
        mov si, m_vsum2
        call puts
        mov ax, [vt_tot]
        call pdec
        mov si, m_vsum3
        call puts
        mov si, m_vall
        mov ax, [vt_ok]
        cmp ax, [vt_tot]
        je .pr
        mov si, m_vnot
.pr:    call puts
        call flush_log
        ret

; ---- flush_log_10: flush the log on every 10th call
flush_log_10:
        inc byte [vt_cnt]
        cmp byte [vt_cnt], 10
        jb .r
        mov byte [vt_cnt], 0
        call flush_log
.r:     ret

; ---- wcall: one raw FORMAT/WRITE call (AX CX DH ES:BX set, SI = name); a non-zero AH is logged with the decoded FDC bytes; CF set on error; w_c80 counts consecutive AH=80h
wcall:  push si
        call rawcall
        pop si
        jnc .ok
        mov al, ah
        or al, al
        jnz .e1
        mov al, 0xFF
.e1:    push ax
        inc word [w_err]
        cmp al, 0x80
        jne .n80
        inc byte [w_c80]
        jmp short .p
.n80:   mov byte [w_c80], 0
.p:     call puts
        call put_ch
        mov si, m_ah
        call puts
        pop ax
        call phex8
        call crlf
        mov byte [dodec], 1
        call show_fdc
        xor ax, ax
        call rawcall
        stc
        ret
.ok:    mov byte [w_c80], 0
        clc
        ret

; ---- wall: the /W pass: for every track AH=05h format, then AH=03h write of the pattern
wall:   mov si, m_whdr
        call puts
        mov word [w_err], 0
        mov byte [w_c80], 0
        mov byte [vt_cnt], 0
        mov byte [cyl], 0
.cy:    mov byte [head], 0
.hd:    call flush_log                  ; the log on disk shows the last step before a risky one
        call mklist
        mov si, m_wfmt
        mov ah, 5
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov es, [segL]
        xor bx, bx
        call wcall
        cmp byte [w_c80], 3
        jae .ab
        call fillpat
        mov si, m_wwr
        mov ah, 3
        mov al, [spt]
        mov ch, [cyl]
        mov cl, 1
        mov dh, [head]
        mov es, [segA]
        xor bx, bx
        call wcall
        jnc .good
        cmp byte [w_c80], 3
        jae .ab
        jmp short .nodot
.good:  mov al, '.'
        call putc
        inc byte [vt_cnt]
        cmp byte [vt_cnt], 20
        jb .nodot
        mov byte [vt_cnt], 0
        call crlf
.nodot: inc byte [head]
        cmp byte [head], 2
        jb .hd
        mov al, [cyl]
        inc byte [cyl]
        cmp al, [maxcyl]
        jb .cy
        jmp short .sum
.ab:    mov si, m_wab
        call puts
        call put_ch
        call crlf
.sum:   call crlf
        mov si, m_wsum
        call puts
        mov ax, [w_err]
        call pdec
        call crlf
        call flush_log
        mov si, m_wnext
        call puts
        ret

; ---- output (screen + log)
putc:   push ax
        push bx
        push dx
        mov bx, [logp]
        cmp bx, logbuf + LOGSZ - 2
        jae .nolog
        mov [bx], al
        inc bx
        mov [logp], bx
.nolog: mov dl, al
        mov ah, 2
        int 0x21
        pop dx
        pop bx
        pop ax
        ret
puts:   push ax
.l:     lodsb
        test al, al
        jz .e
        call putc
        jmp .l
.e:     pop ax
        ret
crlf:   mov al, 13
        call putc
        mov al, 10
        jmp putc
phex8:  push ax
        push cx
        mov cl, 4
        shr al, cl
        call .n
        pop cx
        pop ax
        push ax
        and al, 15
        call .n
        pop ax
        ret
.n:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp putc
phex16: push ax
        mov al, ah
        call phex8
        pop ax
        jmp phex8
pdec:   push ax
        push bx
        push cx
        push dx
        xor cx, cx
        mov bx, 10
.d:     xor dx, dx
        div bx
        push dx
        inc cx
        test ax, ax
        jnz .d
.p:     pop ax
        add al, '0'
        call putc
        loop .p
        pop dx
        pop cx
        pop bx
        pop ax
        ret
flush_log:
        push ax
        push bx
        push cx
        push dx
        mov dx, s_logname
        xor cx, cx
        mov ah, 0x3C
        int 0x21
        jc .r
        mov bx, ax
        mov cx, [logp]
        sub cx, logbuf
        mov dx, logbuf
        mov ah, 0x40
        int 0x21
        mov ah, 0x3E
        int 0x21
.r:     pop dx
        pop cx
        pop bx
        pop ax
        ret

s_logname db 'FDTEST.LOG', 0
m_title db 'FDTEST (Atlas bench, M9f): direct INT 13h exerciser, drive ', 0
m_type  db ': AH=08h type ', 0
m_geo   db 'h, max cylinder ', 0
m_geo2  db 'h, sectors/track ', 0
m_mode  db 'mode: ', 0
m_modef db 'FORMAT test (cylinders 0-2: format, write, read back, verify)', 0
m_moden db 'NO-FORMAT test /N (last cylinder: write, read back, verify; AH=05h is NOT called)', 0
m_modev db 'VERIFY /V (whole disk, read-only: AH=02h only, nothing is formatted or written)', 0
m_modew db 'WRITE /W (whole disk: format + write every track, then the /V pass)', 0
m_modem0 db '; /M settle wait off', 13, 10, 0
m_modem1 db '; /M on: ~1 s wait before every FORMAT', 13, 10, 0
m_prehdr db '---- PRE-READ (reads only; nothing has been written yet) ----', 13, 10, 0
m_pbsfail db '      boot sector NOT readable', 13, 10, 0
m_prebad db 'NOTE: the PRE-READ above FAILED: this disk was not readable BEFORE the test (unformatted or damaged disk, or the read path/drive itself fails).', 13, 10, 0
m_bs0   db '      boot sector: jump ', 0
m_bs1   db ' OEM "', 0
m_bs2   db '" media byte ', 0
m_bs3   db ' bytes/sector ', 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
m_bs4   db ' sectors/track ', 0
%else
m_bs4   db ' sectors per track ', 0
%endif
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
m_bs5   db ' signature bytes ', 0
%else
m_bs5   db ' boot marker (1FEh) ', 0
%endif
m_bsok  db ' (55 AA valid)', 13, 10, 0
m_bsbad db ' (55 AA MISSING: not a DOS boot sector)', 13, 10, 0
m_bs6   db '      first 16 bytes: ', 0
m_warn  db 'WARNING: this ERASES cylinders 0-2 of the disk in the drive (format + write). Use a scratch disk of the native type of the drive.', 13, 10, 0
m_warnn db 'With /N it does NOT format, but it OVERWRITES the last cylinder (both heads) of the disk in the drive.', 13, 10, 0
m_ask   db 'Continue? (Y/N) ', 0
m_no    db 'N', 13, 10, 'Nothing was touched.', 13, 10, 0
m_yes   db 'Y', 13, 10, 0
m_wait  db '      /M: waiting about 1 s (19 ticks) before the FORMAT', 13, 10, 0
m_waitto db '      /M: timer does not tick, wait abandoned', 13, 10, 0
m_usage db 'usage: FDTEST A [/N] [/M] [/I] | /V | /W   or   FDTEST B ...  (/N no format, last cylinder only; /M ~1 s wait before each FORMAT; /I READ ID; /V verify whole disk, read-only; /W write whole disk then /V)', 13, 10, 0
m_nodrv db 'AH=08h says there is no such drive.', 13, 10, 0
m_nomem db 'not enough memory for the work area.', 13, 10, 0
m_in    db '  in AX=', 0
m_cx    db ' CX=', 0
m_dx    db ' DX=', 0
m_out   db '  -> AH=', 0
m_cf    db ' CF=', 0
m_41    db '  40:41=', 0
m_90    db ' media(40:90/91)=', 0
m_t     db ' t=', 0
m_dma0 db '         DMA ch2 after the call: address=', 0
m_dma1 db ' count=', 0
m_dma2 db ' page=', 0
m_map0  db '      SECTOR MAP of the failed track (AH=02h, one call per sector: S<R>=<AH>; 00 = readable) cyl/head ', 0
m_maps  db ' S', 0
m_mapstop db '  (stopped: 3 consecutive AH=80h)', 0
m_f0b   db '         READ ID direct to the FDC (cmd 4Ah): ', 0
m_ridto db '         READ ID direct to the FDC: no answer within ~2 s', 13, 10, 0
m_f0    db '         FDC 40:42-48: ', 0
m_fraw  db 'raw (not a transfer call: 42=ST0, 43=PCN from SENSE INTERRUPT) ', 0
m_fnone db 'untouched by this call (no FDC command completed)', 0
m_fst0  db 'ST0=', 0
m_fst1  db ' ST1=', 0
m_fst2  db ' ST2=', 0
m_fc    db ' C=', 0
m_fh    db ' H=', 0
m_fr    db ' R=', 0
m_fn    db ' N=', 0
m_dst0  db '  ST0', 0
m_dst1  db '  ST1', 0
m_dst2  db '  ST2', 0
m_cmp   db '      compare read-back with pattern: ', 0
m_cmpok db 'EQUAL', 13, 10, 0
m_cmpbad db 'DIFFERENT, ', 0
m_cmpat db ' bytes differ, first at offset ', 0
m_pass  db '---- full-disk read pass (AH=02h, one call per track, read-only; stops after 3 consecutive AH=80h) ----', 13, 10, 0
m_rerr  db 'read error at cyl/head ', 0
m_ah    db ' AH=', 0
m_abort db 'read pass ABORTED: 3 consecutive AH=80h (timeout) results, last at cyl/head ', 0
m_sum   db 'read pass: ', 0
m_sum2  db ' track reads, errors: ', 0
m_end   db 'RESULT: ', 0
m_allok db 'every test call above shows AH=00 and every compare EQUAL, and the read pass was clean = this INT 13h formats (unless /N), writes, reads, verifies on this drive; any DOS FORMAT failure is then DOS-side or timing', 13, 10, 0
m_somebad db 'at least one call failed: the AH codes above are the answers of INT 13h itself (01 bad command, 02 no address mark, 03 write protect, 04 sector not found, 08 DMA overrun, 09 64K boundary, 0C media unsupported, 10 CRC, 20 controller, 40 seek, 80 timeout; M9g BIOS: a FORMAT answers 02 or 04 by itself when ST1/ST2 are flagged or the READ ID it issues after the format finds no header, the M9f BIOS answered 00 there); the FDC lines show ST0/ST1/ST2', 13, 10, 0
m_warnw db 'WARNING: /W ERASES THE WHOLE DISK in the drive (format + write every track with the pattern). Use a scratch disk of the native type of the drive.', 13, 10, 0
m_vhdr  db '---- /V whole-disk VERIFY against the pattern (AH=02h per track, up to 3 tries, read-only) ----', 13, 10, 0
m_whdr  db '---- /W whole-disk WRITE (AH=05h format + AH=03h write per track; one dot per good track, 20 per row) ----', 13, 10, 0
m_vbad  db 'BAD  ', 0
m_vdif  db 'DIFF ', 0
m_vtry  db ' try ', 0
m_vokr  db '  note: read OK only on try ', 0
m_vab   db 'VERIFY ABORTED: 3 consecutive AH=80h (timeout), last at cyl/head ', 0
m_vid   db '  ID ', 0
m_vid2  db ': ', 0
m_vidc  db 'C=', 0
m_vidh  db ' H=', 0
m_vidr  db ' R=', 0
m_vidn  db ' N=', 0
m_vids  db '  SHIFTED (the header names another cylinder or head than the track side read)', 0
m_vidx  db 'NOID (no answer, or no readable header)', 0
m_visum db 'READ ID cylinder list: ', 0
m_visum2 db ' track sides, ', 0
m_visum3 db ' with a header naming another cylinder or head, ', 0
m_visum4 db ' with no readable header', 13, 10, 0
m_vsum  db 'RESULT /V: ', 0
m_vsum2 db ' of ', 0
m_vsum3 db ' tracks identical', 13, 10, 0
m_wfmt  db 'FORMAT ', 0
m_wwr   db 'WRITE  ', 0
m_wab   db 'WRITE PASS ABORTED: 3 consecutive AH=80h (timeout), last at cyl/head ', 0
m_wsum  db 'RESULT /W: non-zero AH from FORMAT/WRITE calls: ', 0
m_wnext db 'now the /V pass over the same disk:', 13, 10, 0
m_vall  db 'ALL TRACKS IDENTICAL: this drive reads (and for /W: formats and writes) the pattern byte for byte through INT 13h', 13, 10, 0
m_vnot  db 'NOT ALL IDENTICAL: see the BAD/DIFF lines above (AH = answer of INT 13h; ST0/ST1/ST2 from the FDC)', 13, 10, 0
n_reset db 'RESET   ', 0
n_chg   db 'CHGLINE ', 0
n_setm  db 'SETMEDIA', 0
n_pre   db 'PRE-READ', 0
n_pbs   db 'BOOTSECT', 0
n_fmt   db 'FORMAT  ', 0
n_wr    db 'WRITE   ', 0
n_rd    db 'READ    ', 0
n_vf    db 'VERIFY  ', 0
drive   db 0
opt_n   db 0
opt_m   db 0
dtype   db 0
maxcyl  db 0
spt     db 0
cyl     db 0
head    db 0
cstart  db 0
cend    db 0
dofmt   db 0
preok   db 1
anyfail db 0
inpre   db 0
dodec   db 0
rp_first db 0xFF
rp_fc   db 0
rp_fh   db 0
rp_last db 0
rp_c80  db 0
rp_abort db 0
rp_n    dw 0
rp_e    dw 0
in_ax   dw 0
in_cx   dw 0
in_dx   dw 0
in_bx   dw 0
in_es   dw 0
out_ax  dw 0
out_cf  db 0
t0      dw 0
tdiff   dw 0
cmp_n   dw 0
cmp_f   dw 0
segA    dw 0
segB    dw 0
segL    dw 0
fdcbuf  times 8 db 0
idmode  db 0
mapped  db 0
mr      db 0
m80     db 0
mrah    db 0
opt_i   db 0
opt_v   db 0
opt_w   db 0
vt_ok   dw 0
vt_n    dw 0
vt_tot  dw 0
vt_tries db 0
vt_c80  db 0
vt_ab   db 0
vt_last db 0
vt_cnt  db 0
vi_n    dw 0
vi_shift dw 0
vi_none dw 0
w_err   dw 0
w_c80   db 0
lblp    dw m_f0
logp    dw logbuf
logbuf:
