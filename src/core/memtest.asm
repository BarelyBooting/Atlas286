; SPDX-License-Identifier: MIT
; Atlas 286 (universal) B1: the RAM test engine. Own code (D2); behaviour from kb/bios-anatomy/inspiration-meminit.md (walking data bit, pattern + complement, power-of-two
; address probes, zero again at the end) and the roadmap B1 text; no vendor bytes. Design and evidence: docs/B1-B4.md.
;
; WHEN: cold POST only, after the "Base memory" line, before hd_init (video exists, so progress can be shown). A warm POST never gets here (B4: MT_STAT = 3).
; WHAT: base memory 0000:1000 .. PRIV_SEG:0000 (4 KB up to the private block; the IVT, BDA, POST stack, CMOS shadow and the probe scratch sit below 4 KB, the
;       private block at 9FC0:0000 is never touched) and the extended memory the probe found (CMOS 30h/31h), 64 KB window by window.
; HOW:  mt_win tests ONE window (ES:0000, CX words) and is the same code in real mode (base memory) and in protected mode (extended memory: selector 08h, base moved
;       per window, exactly the window ext_probe uses for the F1 fill). The extended windows are tested in sessions of MT_SESS windows (1 MB): enter protected
;       mode, test, return through an 8042 reset that resumes at mt_resume (CMOS 0Fh = 0Ah + the probe's magic, so it works whether or not the 8042 holds the
;       system flag, M9c2). One session = one CPU reset, about a millisecond.
; Every window is left ALL ZERO, test passed or not: the F1 fill (valid parity everywhere) is the end state of Quick and of Thorough alike.
; Reads only locations the F1 fill (or this test) has written, so a RAMBANK that raises IOCHK on an unwritten read stays quiet.
;
; QUICK    per window: (1) sampled march: the first 8 words of every 64-word group (1/8 of the window) read as zero (checks the F1 fill), written FFFFh, read back
;              as FFFFh, written zero; (2) address-in-address: a distinct value at word 0, 1, 2, 4 ... 4000h and the last word, read back, then cleared (an address line
;              stuck or open aliases two of these); (3) walking 1 / walking 0 at the first, middle and last-but-one word with another word written in between
;              (the data bus holds the last value, a naive write-then-read tests the bus, not the cell). After all windows: a window tag at word 0 of every window,
;              read back after all of them were tagged (a window-select line that aliases two windows).
; THOROUGH adds, before those, per window: pattern 5555h, AAAAh, FFFFh over the WHOLE window (write, then compare every word), and a whole-window
;              address-derived pattern (word i = 1357h + i).  Every cell sees both polarities.
; Limits (stated, not hidden): Quick samples 1/8 of the cells, so it finds a dead chip, bank, data line or address line but can miss one weak cell;
;              nothing here is a retention / refresh / pattern-sensitivity test; marginal RAM at 12 MHz is not exercised at speed.

MT_SESS   equ 16                ; 64 KB windows per protected-mode session
BASE_SEG0 equ 0x0100            ; first tested base paragraph (0000:1000)
%ifdef BUG_B1_LOWSTART
%define MT_BASE0 0              ; RED fixture: the test starts at 0000:0000 and tramples the IVT, the BDA and POST's stack
%else
%define MT_BASE0 BASE_SEG0
%endif
%ifdef BUG_B1_TOP
%define MT_BASETOP 0xA000       ; RED fixture: the test runs through the private block
%else
%define MT_BASETOP PRIV_SEG
%endif
%ifndef M18_NO_UX08
%ifndef M14_NO_G2
%define UX08_ON                 ; M18 UX-08 (D176, AR-11; tools/m18_changes.json): Esc skips the rest of the test. Uses kb_on45 / kb_off5d (post.asm keeps them for UX-08 with IS-03 off)
%endif
%endif

; ---- the engine -------------------------------------------------------------------------------------------------------------------------------------
; mt_win: test one window. In: ES = window (segment or selector), CX = words (a multiple of 64, at most 8000h), BL = 0 Quick / 1 Thorough, DF any.
; Out: CF clear = passed. CF set = a fault: DI = byte offset, DX = the differing bits, AL = kind (1 data / pattern, 2 address). The window is zero either way.
; Clobbers AX, BX, CX, DX, SI, DI, DS (left = ES). Uses only its stack and constants: runs unchanged in protected mode with CS = a code segment based at F0000h.
mt_win:
        push bp
        mov bp, cx
        cld
        mov ax, es
        mov ds, ax
%ifndef NO_B1_THOROUGH
        test bl, bl
        jz .quick
        mov dx, 0x5555
        call mt_pat
        jc .fail
        mov dx, 0xAAAA
        call mt_pat
        jc .fail
        mov dx, 0xFFFF
        call mt_pat
        jc .fail
        call mt_afull
        jc .fail
        xor ax, ax
        xor di, di
        mov cx, bp
        rep stosw               ; back to zero before the Quick part reads zero
.quick:
%endif
%ifndef NO_B1_MARCH
        call mt_march
        jc .fail
%endif
%ifndef NO_B1_ADDR
        call mt_addr
        jc .fail
%endif
%ifndef NO_B1_WALK
        call mt_walk
        jc .fail
%endif
        clc
        pop bp
        ret
.fail:  push ax                 ; a fault: leave the window zero (valid parity) and report it
        push dx
        push di
        xor ax, ax
        xor di, di
        mov cx, bp
        rep stosw
        pop di
        pop dx
        pop ax
        stc
        pop bp
        ret

; Whole-window pattern DX: write it, compare every word.
mt_pat:
        mov ax, dx
        xor di, di
        mov cx, bp
        rep stosw
        xor si, si
        mov cx, bp
        shr cx, 3
.l:
%rep 8
        lodsw
        cmp ax, dx
        jne .bad
%endrep
        loop .l
        clc
        ret
.bad:   lea di, [si - 2]
        xor ax, dx
        mov dx, ax
        mov al, 1
        stc
        ret

; Whole-window address-derived pattern: word i = 1357h + i (every word differs from every other in the window, so any aliasing inside it shows).
mt_afull:
        xor di, di
        mov cx, bp
        mov ax, 0x1357
.w:     stosw
        inc ax
        loop .w
%ifdef TIMING_ON
%ifndef BUG_TM_NOHOLD           ; RED fixture: the pattern is read back at once
        test bl, 2              ; 0.95, the first start with a new chipset setting: only the refresh keeps this window for about 0.1 s (2 x 65536 LOOPs)
        jz .nh
        loop $                  ; (CX = 0)
        loop $
.nh:
%endif
%endif
        xor si, si
        mov cx, bp
        mov dx, 0x1357
.v:     lodsw
        cmp ax, dx
        jne .bad
        inc dx
        loop .v
        clc
        ret
.bad:   lea di, [si - 2]
        xor ax, dx
        mov dx, ax
        mov al, 2
        stc
        ret

; Quick part 1: the sampled march (see the header). Groups of 64 words (128 bytes); the first 8 words of each group are the sample.
mt_march:
        mov cx, bp
        shr cx, 6
        xor si, si
.g1:    xor ax, ax
%assign MT_K 0
%rep 8
        or ax, [si + MT_K]
%assign MT_K MT_K + 2
%endrep
        test ax, ax
        jnz .b1
%assign MT_K 0
%rep 8
        mov word [si + MT_K], 0xFFFF
%assign MT_K MT_K + 2
%endrep
        add si, 128
        loop .g1
        mov cx, bp
        shr cx, 6
        xor si, si
.g2:    mov dx, 0xFFFF
%assign MT_K 0
%rep 8
        and dx, [si + MT_K]
%assign MT_K MT_K + 2
%endrep
        cmp dx, 0xFFFF
        jne .b2
%assign MT_K 0
%rep 8
        mov word [si + MT_K], 0
%assign MT_K MT_K + 2
%endrep
        add si, 128
        loop .g2
        clc
        ret
.b1:    mov cx, 8               ; a sample word was not zero: find it (the group has not been written yet)
.l1:    lodsw
        test ax, ax
        jnz .f1
        loop .l1
.f1:    lea di, [si - 2]
        mov dx, ax
        mov al, 1
        stc
        ret
.b2:    mov cx, 8               ; a sample word did not read back FFFFh
.l2:    lodsw
        cmp ax, 0xFFFF
        jne .f2
        loop .l2
.f2:    lea di, [si - 2]
        mov dx, ax
        not dx
        mov al, 1
        stc
        ret

; Quick part 2: address-in-address. Word indexes 0, 1, 2, 4 ... (powers of two below the window) and the last word; value = index xor 5AA5h.
; Phase 0 writes them all, phase 1 reads them all, phase 2 clears them.
mt_addr:
        xor dl, dl
.ph:    xor bx, bx
        xor dh, dh
.ix:    mov di, bx
        shl di, 1
        mov ax, bx
        xor ax, 0x5AA5
        cmp dl, 1
        je .vf
        ja .cl
        mov [di], ax
        jmp short .nx
.cl:    mov word [di], 0
        jmp short .nx
.vf:    mov cx, [di]
        cmp cx, ax
        jne .bad
.nx:    test bx, bx
        jz .one
        shl bx, 1
        jmp short .ck
.one:   inc bx
.ck:    cmp bx, bp
        jb .ix
        test dh, dh
        jnz .pd
        inc dh
        mov bx, bp
        dec bx
        jmp short .ix
.pd:    inc dl
        cmp dl, 3
        jb .ph
        clc
        ret
.bad:   mov dx, cx
        xor dx, ax
        mov al, 2
        stc
        ret

; Quick part 3: walking data bit at three words (1, middle, last but one), true and complement, another word written in between.
mt_walk:
        mov bx, 2
        call .loc
        jc .r
        mov bx, bp
        call .loc
        jc .r
        mov bx, bp
        shl bx, 1
        sub bx, 4
.loc:   mov ax, 1
.l:     mov dx, ax
        not dx
        mov [bx + 2], dx        ; the neighbour takes the complement, so the bus no longer holds the pattern
        mov [bx], ax
        mov cx, [bx]
        cmp cx, ax
        jne .bad
        not ax                  ; the same bit as a walking 0
        mov dx, ax
        not dx
        mov [bx + 2], dx
        mov [bx], ax
        mov cx, [bx]
        cmp cx, ax
        jne .bad
        not ax
        shl ax, 1
        jnz .l
        mov word [bx], 0
        mov word [bx + 2], 0
        clc
.r:     ret
.bad:   mov di, bx
        mov dx, cx
        xor dx, ax
        mov al, 1
        stc
        ret
%ifdef BUG_B1_WALK_WRAP
%endif
%ifdef UX08_ON
; M18 UX-08: INT 09h is live during the real-mode parts of the test and fills the BDA ring. Esc (011Bh) at the head of the ring is taken out and
; MT_ESC set; any other key stays for whoever reads keys next, as in M17. No wait. DS = PRIV_SEG. ZF clear = Esc seen (now or before). Uses AX, BX
mt_esc:
%ifdef TIMING_ON
        test byte [CHIP_F], 2   ; 0.95: the first test of a chipset setting is not cut short
        jz .go
        cmp al, al              ; ZF = 1: no Esc
        ret
.go:
%endif
        xor ax, ax
        push ds
        push 0x40
        pop ds
        mov bx, [0x1A]
        cmp bx, [0x1C]
        je .n
        cmp word [bx], 0x011B
        jne .n
        call kb_next
        mov al, 1
.n:     pop ds
        or [MT_ESC], al
        ret
%endif

; ---- the protected-mode session (extended memory) ---------------------------------------------------------------------------------------------------
; Low-memory record 0000:0590 (above the probe magic 0580-0588, below the watchdog scratch 05F0; POST scratch, nothing in it matters after POST):
;   590 w windows done   592 b faults seen (saturating)   594.. four faults x 6 bytes (block, kind, offset w, mask w)
;   5B0 b first block   5B1 b windows   5B2 b mode   5B3 b bit 0 = last session (verify the window tags)   5B4 b total windows   5B6 w SP  5B8 w SS
;   5BA b current block   5BB b windows left   5BC b 1 = mt_pm found the A20 gate shut and entered no protected mode (M17 B1-01; memtest_post: kind 5)
; mt_pm: real mode, interrupts off, near call from POST (POST stack). Registers and flags preserved except AX, which is not.
mt_pm:
        pusha
        push ds
        push es
        xor ax, ax
        mov es, ax
        mov [es:0x5B6], sp
        mov [es:0x5B8], ss
        mov word [es:0x590], 0
        mov byte [es:0x592], 0
%ifndef M17_NO_A20CHK
        mov [es:0x5BC], al      ; M17 B1-01: 5BC = 0, the gate not yet found shut (AL = 0 here)
%endif
        mov al, [es:0x5B0]
        mov [es:0x5BA], al
        mov al, [es:0x5B1]
        mov [es:0x5BB], al
        mov al, 0x80            ; NMI off (POST has it off; stated again, a CMOS read must not turn it on)
        out 0x70, al
        mov al, 2               ; A20 on
        call kbc_a20
%ifndef M17_NO_A20CHK
%ifndef BUG_M17_A20CHK_MT      ; RED fixture: the session trusts the open command
        jc .na                  ; M17 B1-01 (D143 1A): no protected mode unless the gate is seen open (closed, every window is 0-64 KB:
%ifdef BUG_M17_A20CHK_CF      ; RED fixture: CF only, the gate itself never tested
        jmp short .go
%else
        call a20_wopen          ; the patterns would land on the IVT, the BDA, this GDT and POST's stack). Write-first (D143 1A item 3)
        jnc .go
%endif
.na:    inc byte [es:0x5BC]     ; not open: mark it (memtest_post records kind 5, D143 1A item 2), close the gate again (as mt_resume does) and return
        xor al, al              ; with 0590h = 0 windows done
        call kbc_a20
        pop es
        pop ds
        popa
        ret
.go:
%endif
%endif
        xor ax, ax
        mov es, ax
        mov di, 0x700           ; GDT at 0000:0700: 08 window (base 1 MB.. set per window), 10 low memory, 18 code F0000h, 20 stack = POST's
        mov cx, 20
        cld
        rep stosw
        mov word [es:0x708], 0xFFFF
        mov byte [es:0x70D], 0x93
        mov word [es:0x710], 0xFFFF
        mov byte [es:0x715], 0x93
        mov word [es:0x718], 0xFFFF
        mov byte [es:0x71C], 0x0F
        mov byte [es:0x71D], 0x9B
        mov word [es:0x720], 0xFFFF
        mov byte [es:0x725], 0x93
        mov ax, ss
        call seg2lin
        mov [es:0x722], ax
        mov [es:0x724], dl
        mov word [es:0x467], mt_resume          ; 40:67 = where the shutdown 0Ah resume jumps
        mov word [es:0x469], 0xF000
        mov word [es:0x580], PM_LO              ; the M9c2 probe magic: a resume with CMOS 0Fh = 0Ah is ours, never a stale code
        mov word [es:0x582], PM_HI
        mov word [es:0x584], ~PM_LO & 0xFFFF
        mov word [es:0x586], ~PM_HI & 0xFFFF
        mov ah, 0x0A
        mov al, 0x0F
        call cmos_wr
%ifndef M19_NO_DEADCMOS
        mov al, 0x0F                            ; the session comes back through a CPU reset that needs this 0Ah, as ext_probe does. A CMOS chip that keeps its old
        call cmos_rd                            ; contents (an extended size too) but takes no write turned that reset into a cold POST, for ever. So the byte is
        cmp al, 0x0A                            ; read back first: when it does not hold, no protected mode, and memtest_post leaves extended memory untested
        jne .nhold
%endif
        lgdt [cs:mt_gdtr]
        lidt [cs:null_idt]
        smsw ax
        or al, 1
        lmsw ax
        jmp 0x18:mt_pm_code
%ifndef M19_NO_DEADCMOS
.nhold:
        mov ax, 0x000F
        call cmos_wr
        mov byte [es:0x5BC], 0x80
        xor ax, ax
        mov [es:0x580], ax                      ; no session: no magic
        call kbc_a20                            ; and the gate closed again
        pop es
        pop ds
        popa
        ret
%endif
mt_gdtr: dw 0x27, 0x700, 0

; Protected mode, CS = 18h (base F0000h: offsets as in real mode), SS = 20h (POST's stack, SP unchanged), DS = 10h (low memory, base 0).
mt_pm_code:
        mov ax, 0x20
        mov ss, ax
        mov ax, 0x10
        mov ds, ax
.w:     cmp byte [0x5BB], 0
        je .tags
        mov bl, [0x5BA]
        mov [0x70C], bl                         ; window selector 08h = this 64 KB block
        mov ax, 0x08
        mov es, ax
        mov cx, 0x8000
        mov bl, [0x5B2]
        call mt_win
        mov bx, 0x10
        mov ds, bx
        jc .bad
%ifndef NO_B1_TAGS
        mov ax, 0x08                            ; passed: leave the window tag (the block number) at word 0
        mov es, ax
        xor bx, bx
        mov bl, [0x5BA]
        mov [es:0], bx
%endif
        jmp short .nx
.bad:   call mt_logpm
.nx:    inc byte [0x5BA]
        dec byte [0x5BB]
        inc word [0x590]
        jmp .w
.tags:
%ifdef NO_B1_TAGS
        jmp .fin
%endif
        test byte [0x5B3], 1
        jz .fin
        mov byte [0x5BA], 0x10
        mov al, [0x5B4]
        mov [0x5BB], al
.tv:    cmp byte [0x5BB], 0
        je .fin
        mov bl, [0x5BA]
        mov [0x70C], bl
        mov ax, 0x08
        mov es, ax
        mov ax, [es:0]
        test ax, ax
        jz .tz                                  ; 0 = never tagged (that window failed)
        xor bx, bx
        mov bl, [0x5BA]
        cmp ax, bx
        je .tc
        mov dx, ax                              ; the tag of another window is here: two windows are one
        xor dx, bx
        xor di, di
        mov al, 3
        call mt_logpm
.tc:    mov word [es:0], 0
.tz:    inc byte [0x5BA]
        dec byte [0x5BB]
        jmp .tv
.fin:   jmp cpu_reset_post   ; M13: the POST variant of the shared 8042 pulse

; AL kind, DI offset, DX mask, [0x5BA] block; DS = 10h. Keeps the first four faults, counts all.
mt_logpm:
        push cx
        push bx
        mov cl, [0x592]
        cmp cl, 255
        je .nc
        inc byte [0x592]
.nc:    cmp cl, 4
        jae .x
        xor ch, ch
        mov bx, cx
        shl bx, 1
        add bx, cx
        shl bx, 1
        mov cl, [0x5BA]
        mov [bx + 0x594], cl
        mov [bx + 0x595], al
        mov [bx + 0x596], di
        mov [bx + 0x598], dx
.x:     pop bx
        pop cx
        ret

; The 8042 reset lands here (shutdown 0Ah, jump through 40:67): real mode, registers cleared, SS:SP unusable until restored.
mt_resume:
        cli
        cld
        xor ax, ax
        mov ds, ax
        mov ss, [0x5B8]
        mov sp, [0x5B6]
        xor al, al                              ; A20 closed again
        call kbc_a20
        call chipset_init
        xor ax, ax
        mov ds, ax
        mov [0x467], ax
        mov [0x469], ax
        pop es
        pop ds
        popa
        ret

; ---- the driver ------------------------------------------------------------------------------------------------------------------------------------
; memtest_post: from POST on a cold boot only. All registers kept. A fault in base memory halts; one in extended memory shortens the extended size.
memtest_post:
        pusha
        push ds
        push es
        cld
        PSEGA
        mov ds, ax
        mov byte [MT_STAT], 3                   ; skipped, until proved otherwise (a warm boot stays here)
%ifdef TIMING_ON
        test byte [CHIP_F], 2                   ; 0.95: a chipset setting nobody has tried is tested on a warm start too
        jnz .tmgo
%endif
%ifndef BUG_B1_WARM_TEST
        cmp byte [WARM_FLG], 0
        jne .out
%endif
%ifdef TIMING_ON
.tmgo:
%endif
%ifdef NO_B1_TEST
        jmp .out
%endif
        xor ax, ax
        mov [MT_KB], ax
        mov [MT_BADN], al
        mov [MT_WIN], al
%ifdef UX08_ON
        mov [MT_ESC], al
%endif
        mov al, 0x38                            ; the Atlas range is ours only with its signature (first boot / foreign CMOS: Quick)
        call cmos_rd
%ifdef SET97_ON
        and al, S97_SIG | 1     ; 0.96: bits 4-3 are settings
%endif
        cmp al, 0xA2
%ifndef M17_NO_S2MARK
%ifndef BUG_M17_S2_MTSIG       ; RED fixture: the release signature only
        je .msig
        cmp al, 0xA3                            ; M17 S2 (D128): a development build's signature is the range's too
.msig:
%endif
%endif
        mov al, 0
        jne .md
        mov al, 0x3A
        call cmos_rd
        and al, 1
.md:
%ifdef TIMING_ON
        mov ah, [CHIP_F]
        and ah, 3
        or al, ah
%endif
        mov [MT_MODE], al
%ifdef UX08_ON
        call kb_on45                            ; M18 UX-08: keyboard interface on (drain, 45h), IRQ 1 alone open, IF = 1: INT 09h keeps every key
        mov al, 0xFD
        out 0x21, al
        sti
%endif
        call mt_prog
        ; ---- base memory, window by window
        mov word [MT_CUR], MT_BASE0
%ifdef M19_BASEMEM
%ifndef BUG_B1_TOP
        push ax                                 ; M19: the base windows end at the block POST found (its segment), not at a constant 9FC0h
        PSEGA
        sub ax, MT_BASE0
        mov [MT_LEFT], ax
        pop ax
%else
        mov word [MT_LEFT], MT_BASETOP - MT_BASE0
%endif
%else
        mov word [MT_LEFT], MT_BASETOP - MT_BASE0
%endif
%ifndef M19_NO_POST1
%ifndef BUG_D59_RAM_LATE
%ifndef BUG_B1_TOP
        push ds                                 ; POST-1 (issue 11): the windows end at 40:13 when a video ROM lowered it: what it keeps there is not tested
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x13]
        pop ds
        shl ax, 6
        sub ax, MT_BASE0
        cmp ax, [MT_LEFT]
        jae .bw
        mov [MT_LEFT], ax
%endif
%endif
%endif
.bw:
%ifdef UX08_ON
        call mt_esc                             ; M18 UX-08: Esc: no more base windows (those done keep their tag check)
        jnz .bt
%endif
        mov ax, [MT_LEFT]
        test ax, ax
        jz .bt
        cmp ax, 0x1000
        jbe .b1
        mov ax, 0x1000
.b1:    sub [MT_LEFT], ax
        mov cl, 3
        shl ax, cl
        mov [MT_WRD], ax
        mov cx, ax
        mov es, [MT_CUR]
        mov bl, [MT_MODE]
        call mt_win
        PSEG bx
        mov ds, bx
        jnc .bok
        mov si, [MT_CUR]                        ; physical = segment * 16 + offset (24 bits)
        mov bx, si
        shl si, 4
        mov cl, 12
        shr bx, cl
        add si, di
        adc bl, 0
        call mt_rec
        jmp short .bn
.bok:
%ifndef NO_B1_TAGS
        mov es, [MT_CUR]                        ; tag word 0 of the window with its number + 1
        mov al, [MT_WIN]
        inc al
        xor ah, ah
        mov [es:0], ax
%endif
.bn:    mov ax, [MT_WRD]
        mov cl, 9
        shr ax, cl
        add [MT_KB], ax
        add word [MT_CUR], 0x1000
        inc byte [MT_WIN]
        call mt_prog
        jmp .bw
        ; ---- base memory window tags: two windows that are one show as the wrong tag
.bt:
%ifdef NO_B1_TAGS
        jmp .ex
%endif
        mov byte [MT_I], 0
.bv:    mov al, [MT_I]
        cmp al, [MT_WIN]
        jae .ex
        xor ah, ah
        mov cl, 12
        shl ax, cl
        add ax, MT_BASE0
        mov es, ax
        mov bx, [es:0]
        test bx, bx
        jz .bz
        mov al, [MT_I]
        inc al
        xor ah, ah
        cmp bx, ax
        je .bc
        xor bx, ax                              ; mask = the two tags xor
        mov dx, bx
        mov si, es
        mov bx, si
        shl si, 4
        mov cl, 12
        shr bx, cl
        mov al, 3
        call mt_rec
.bc:    mov word [es:0], 0
.bz:    inc byte [MT_I]
        jmp .bv
        ; ---- extended memory, sessions of MT_SESS windows
.ex:    mov al, 0x30
        call cmos_rd
        mov bl, al
        mov al, 0x31
        call cmos_rd
        mov bh, al
        cmp bx, 0x3C00                          ; unset NVR reads FFFFh: none
        ja .fin
        mov cl, 6
        shr bx, cl                              ; 64 KB windows
        jz .fin
        mov [MT_XT], bl
        mov [MT_XL], bl
        mov byte [MT_XB], 0x10
.xs:    mov al, [MT_XL]
        test al, al
        jz .fin
%ifdef UX08_ON
        call mt_esc                             ; M18 UX-08: Esc (now or in the base windows): one last session of no windows, which only checks
        jz .xg                                  ; and clears the tags of the sessions done
        mov byte [MT_XL], 0
.xg:    mov al, [MT_XL]
%endif
        cmp al, MT_SESS
        jbe .x1
        mov al, MT_SESS
.x1:    sub [MT_XL], al
        xor cx, cx
        mov es, cx
        mov [es:0x5B1], al
        mov bl, al                              ; BL = windows in this session
        mov al, [MT_XB]
        mov [es:0x5B0], al
        mov al, [MT_MODE]
        mov [es:0x5B2], al
        xor al, al
        cmp byte [MT_XL], 0
        jne .x2
        inc al                                  ; the last session also verifies every window tag
.x2:    mov [es:0x5B3], al
        mov al, [MT_XT]
        mov [es:0x5B4], al
%ifdef UX08_ON
        cli                                     ; M18 UX-08: no key may wait in the 8042 when the session's reset drains it: interface off for it
        call kb_off5d
%endif
        push bx
        call mt_pm
        pop bx
%ifdef UX08_ON
        call kb_on45
        sti
%endif
        PSEGA                        ; mt_pm restored DS/ES to ours; reload anyway
        mov ds, ax
        xor cx, cx
        mov es, cx
%ifndef M19_NO_DEADCMOS
        cmp byte [es:0x5BC], 0x80               ; mt_pm: the shutdown byte does not hold, so nothing above 1 MB was tested: "skipped", as after Esc, which also
        jne .xh                                 ; leaves MT_SAFE 0 (no RAM parity: that memory was not filled this boot)
%ifdef UX08_ON
        mov byte [MT_ESC], 1
%endif
        jmp .fin
.xh:
%endif
        xor bh, bh                              ; BX = windows asked for
        mov ax, [es:0x590]                      ; windows done
        mov [MT_WRD], ax
        cmp ax, bx
        jae .xd
        mov al, [MT_XB]                         ; the session stopped early (a fault in protected mode reset the CPU): record it, stop testing extended memory
        add al, [MT_WRD]
        xor bx, bx
        mov bl, al
        xor si, si
        mov al, 4
%ifndef M17_NO_A20CHK
%ifndef BUG_M17_A20CHK_KIND4    ; RED fixture: the mark ignored, the gate fault is reported as kind 4 ("RAM fault at ... test aborted", RAM-EX)
        add al, [es:0x5BC]      ; kind 5: mt_pm found the A20 gate shut and tested nothing (M17 B1-01, D143 1A item 2)
%endif
%endif
        xor dx, dx
        call mt_rec
        mov byte [MT_XL], 0
.xd:    mov ax, [MT_WRD]
        mov cl, 6
        shl ax, cl                              ; KB done: windows * 64
        add [MT_KB], ax
        mov cl, [es:0x592]                      ; faults the session saw (the first four are in the record)
        xor ch, ch
        xor di, di
.xc:    cmp di, cx
        jae .xe
        cmp di, 4
        jae .xe
        mov ax, di
        shl ax, 1
        add ax, di
        shl ax, 1
        mov bx, ax
        mov al, [es:bx + 0x595]
        mov dx, [es:bx + 0x598]
        mov si, [es:bx + 0x596]
        mov bl, [es:bx + 0x594]
        call mt_rec
        inc di
        jmp .xc
.xe:    cmp cx, 4                               ; more than four: the count still has to be right
        jbe .xm
        sub cx, 4
.xf:    cmp byte [MT_BADN], 255
        je .xm
        inc byte [MT_BADN]
        loop .xf
.xm:    mov al, [MT_XB]
        add al, [MT_WRD]
        mov [MT_XB], al
        call mt_prog
        jmp .xs
        ; ---- the verdict
.fin:
%ifdef TIMING_ON
        test byte [CHIP_F], 4                   ; 0.95: an error with a chipset setting in force: the chip's own values, then the whole test again
        jz .tmok
        cmp byte [MT_BADN], 0
        je .tmok
%ifndef BUG_TM_NOBACK           ; RED fixture: the error is reported and the setting stays
        call tm_fail
        jmp .tmgo
%endif
.tmok:
%endif
%ifdef UX08_ON
        cli                                     ; M18 UX-08: POST's state again: IF = 0, every IRQ masked, the keyboard interface off (M14 B5)
        mov al, 0xFF
        out 0x21, al
        call kb_off5d
        mov al, [MT_ESC]                        ; 1 = passed, 3 = Esc with no fault before it (skipped: MT_SAFE stays 0)
        add al, al
        inc ax
%else
        mov al, 1
%endif
        cmp byte [MT_BADN], 0
        je .v
        mov al, 2
%ifndef M17_NO_A20CHK
%ifndef BUG_M17_A20CHK_FAULTV   ; RED fixture (D150): the stuck gate is reported as a FAULT verdict again
        cmp byte [MT_BADN], 1   ; D150: the one entry is kind 5 (mt_pm found the A20 gate shut, nothing above 1 MB was tested): its own outcome,
        jne .v                  ; MT_STAT 4, not a RAM fault. With any RAM fault beside it the verdict stays 2 (FAULT). MT_SAFE stays 0 (only 1 sets it)
        cmp byte [MT_FAIL + 3], 5
        jne .v
        mov al, 4
%endif
%endif
%ifndef BUG_B2_NOVERDICT_SET
.v:     mov [MT_STAT], al
%ifdef BUG_M17_A20CHK_SAFE      ; RED fixture (D150): the stuck-gate verdict lets parity be armed
        cmp al, 4
        je .vk
%endif
        cmp al, 1
        jne .vs
.vk:    mov byte [MT_SAFE], 1                   ; B2: all memory filled (F1) and tested without a fault: RAM parity may be armed at the end of POST if Setup asks for it
.vs:
%else
.v:     mov [MT_STAT], al
%endif
        mov al, 13
        call putc
%ifdef UX08_ON
        mov si, s_mtsp                          ; M18 UX-08, wording D225: "Memory test skipped at <n> KB" replaces the whole line
        cmp byte [MT_STAT], 3
        je .vh
%endif
        mov si, s_mtq
        cmp byte [MT_MODE], 0
        je .vh
        mov si, s_mtt
.vh:    call puts
        mov ax, [MT_KB]
        call print_dec
        cmp byte [MT_STAT], 1
        jne .vf
        mov si, s_mtok
        call puts
        jmp short .out
.vf:    mov si, s_mtbad
%ifndef M17_NO_A20CHK
        cmp byte [MT_STAT], 4
        jne .vg
        mov si, s_mtxa          ; D150: "<n> KB tested, extended not tested (A20)"; mt_report then prints the A20 line (kind 5) and sets 0 KB, no RAM-EX
.vg:
%endif
%ifdef UX08_ON
        cmp byte [MT_STAT], 3
        jne .vx
        mov si, s_mtsk                          ; M18 UX-08: "<n> KB, skipped"; mt_report finds no fault and changes nothing
.vx:
%endif
        call puts
        call mt_report
.out:   pop es
        pop ds
        popa
        ret

; AL = kind, BL = physical address bits 16-23, SI = bits 0-15, DX = mask; DS = PRIV_SEG. Keeps the first four, counts all.
mt_rec:
        push cx
        push di
        mov cl, [MT_BADN]
        cmp cl, 4
        jae .cnt
        xor ch, ch
        mov di, cx
        shl di, 1
        add di, cx
        shl di, 1
        mov [di + MT_FAIL], si
        mov [di + MT_FAIL + 2], bl
        mov [di + MT_FAIL + 3], al
        mov [di + MT_FAIL + 4], dx
.cnt:   cmp byte [MT_BADN], 255
        je .x
        inc byte [MT_BADN]
.x:     pop di
        pop cx
        ret

; Progress: CR, header, KB so far. DS = PRIV_SEG.
mt_prog:
        pusha
%ifndef M15_NO_UXP
%ifndef BUG_M15_UXP_PROGMIR     ; RED fixture (U5): every redraw is mirrored to COM1 again
        push word [SER_MIR]     ; M15 UXP (UX-07): the redraws go to the screen only; the final line (.v above) still reaches COM1
        mov byte [SER_MIR], 0
%endif
%endif
        mov al, 13
        call putc
        mov si, s_mtq
        cmp byte [MT_MODE], 0
        je .h
        mov si, s_mtt
.h:     call puts
        mov ax, [MT_KB]
        call print_dec
        mov si, s_mtkb
        call puts
%ifndef M15_NO_UXP
%ifndef BUG_M15_UXP_PROGMIR
%ifdef BUG_M15_UXP_MIRLOST      ; RED fixture (U5): the mirror is not put back (POST's later lines never reach COM1)
        pop ax
%else
        pop word [SER_MIR]
%endif
%endif
%endif
        popa
        ret

; The faults, one line each, then the policy. DS = PRIV_SEG. State lives in memory (a BIOS INT 10h may clobber BP): MT_WIN = entry index, MT_I = lowest failing extended block.
mt_report:
        mov byte [MT_WIN], 0
        mov byte [MT_I], 0xFF
        mov byte [MT_XL], 0                     ; 1 once a fault below 1 MB was seen
.l:     mov al, [MT_BADN]
        cmp al, 4
        jbe .c
        mov al, 4
.c:     cmp [MT_WIN], al
        jae .pol
        call mt_ent                             ; DI = offset of this entry
%ifndef M17_NO_A20CHK
        cmp byte [di + MT_FAIL + 3], 5          ; kind 5: the A20 gate would not open for the RAM test (M17 B1-01): its own line, not a RAM fault line
        je .a20
%endif
        mov si, s_mtf1
        call puts
        mov al, [di + MT_FAIL + 2]
        call print_hex
        call mt_ent
        mov ax, [di + MT_FAIL]
        call print_hex_w
        mov si, s_mtf2
        call puts
        call mt_ent
        mov ax, [di + MT_FAIL + 4]
        call print_hex_w
        mov si, s_mtf3
        call puts
        call mt_ent
        mov al, [di + MT_FAIL + 3]
        mov si, s_mtk1
        cmp al, 1
        je .k
        mov si, s_mtk2
        cmp al, 2
        je .k
        mov si, s_mtk3
        cmp al, 3
        je .k
        mov si, s_mtk4
.k:     call puts
        call mt_ent
        mov al, [di + MT_FAIL + 2]
        cmp al, 0x10
        jb .base
        cmp al, [MT_I]
        jae .n
        mov [MT_I], al
        jmp short .n
.base:  mov byte [MT_XL], 1
.n:     inc byte [MT_WIN]
        jmp .l
%ifndef M17_NO_A20CHK
.a20:   mov si, s_mta20                         ; D143 1A item 2: "A20 gate: not open, extended memory not used" in place of "RAM fault at ... test aborted"
        call post_say                           ; A20-MT, class N (non-fatal)
        cmp byte [MT_XL], 0                     ; a fault below 1 MB came first: still fatal
        jne .fatal
        mov ax, 0x0030                          ; CMOS 30h/31h = 0 KB (D143 1A item 1). No RAM-EX: no RAM was found faulty. Kind 5 is the last entry (that
        call cmos_wr                            ; session tested nothing and stopped the extended test), so the report ends here
        mov al, 0x31
        jmp cmos_wr
%endif
.pol:   cmp byte [MT_XL], 0                     ; a fault below 1 MB is fatal: base memory cannot be trusted with DOS
        jne .fatal
        cmp byte [MT_I], 0xFF                   ; extended only: the size shrinks to the blocks below the first fault
        je .done
        mov al, [MT_I]
        sub al, 0x10
        xor ah, ah
        mov cl, 6
        shl ax, cl
        mov [MT_WRD], ax
        mov ah, [MT_WRD]
        mov al, 0x30
        call cmos_wr
        mov ah, [MT_WRD + 1]
        mov al, 0x31
        call cmos_wr
        mov si, s_mtred
        call post_say           ; B3: RAM-EX, non-fatal
        mov ax, [MT_WRD]
        call print_dec
        mov si, s_kb
        call puts
.done:  ret
.fatal: mov si, s_mtfat
        call post_say           ; B3: RAM-BS, fatal: checkpoint F4h, serial line, text, beeps, never returns
.h:     cli
        hlt
        jmp .h
mt_ent:                                         ; DI = 6 * MT_WIN
        xor ah, ah
        mov al, [MT_WIN]
        mov di, ax
        shl di, 1
        add di, ax
        shl di, 1
        ret

print_hex_w:                    ; AX as four hex digits
        push ax
        mov al, ah
        call print_hex
        pop ax
        jmp print_hex

s_mtq:   db 'Memory test (Quick): ', 0
s_mtt:   db 'Memory test (Thorough): ', 0
s_mtkb:  db ' KB', 0
s_mtok:  db ' KB OK', 13, 10, 0
%ifdef UX08_ON
s_mtsp:  db 'Memory test skipped at ', 0                          ; M18 UX-08, wording D225 (AR-46 item 3). Before D225: '<prefix><n> KB, skipped'
s_mtsk:  db ' KB ', 13, 10, 0                                     ; the trailing space covers the last column of a longer Thorough count line
%endif
s_mtbad: db ' KB tested, FAULT', 13, 10, 0
%ifndef M17_NO_A20CHK
s_mtxa:  db ' KB tested, extended not tested (A20)', 13, 10, 0      ; D150, the owner's wording
%endif
s_mtf1:  db '  RAM fault at ', 0
s_mtf2:  db 'h, differing bits ', 0
s_mtf3:  db 'h: ', 0
s_mtk1:  db 'data / pattern', 13, 10, 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_mtk2:  db 'address line', 13, 10, 0
%else
s_mtk2:  db 'an address bit does not reach memory', 13, 10, 0
%endif
%ifdef M15_NO_UXP
s_mtk3:  db 'two windows are one', 13, 10, 0
%else
s_mtk3:  db 'address alias (two windows are one)', 13, 10, 0
%endif
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_mtk4:  db 'test aborted', 13, 10, 0
%else
s_mtk4:  db 'test stopped by a key', 13, 10, 0
%endif
%ifndef M17_NO_A20CHK
s_mta20: db 'A20 gate: not open, extended memory not used', 13, 10, 0
%endif
s_mtred: db 'Extended memory reduced to ', 0
%ifdef M15_NO_UXP
s_mtfat: db 'Base memory fault: system halted', 13, 10, 0
%else
s_mtfat: db 'Base memory fault: system halted. Check the RAM.', 13, 10, 0
%endif
