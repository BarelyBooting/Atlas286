; SPDX-License-Identifier: MIT
; e1diag.asm: the E1 diagnostic TEST BUILD (D232, AR-52). Assembled only with -DE1DIAG: tools/build.py refuses any define in a release, relcheck names E1DIAG in the
; banner, and tools/verify-build.py reports such an image as a FIXTURE, never a deliverable. Atlas's own code only; no vendor material.
; post.asm jumps here at the INT 19h hand-off, after the whole of POST (nmi_enable included). It never boots: it runs the tests below until power-off.
;   T1  NMI path: port 61h check bits (2 parity, 3 IOCHK) set and clear as written and the latches (6, 7) drop; the handler logs and RESUMES, driven by INT 2 with an
;       injected latch value (software cannot raise a real IOCHK or parity error; E1's own halts show the IOCHK NMI reaches vector 2 on the PB686).
;   T2  data lines (walking 1s and 0s on 16 bits, a different word written between write and read) and address lines (5555h at offset 0 and every power-of-two
;       offset; AAAAh at each in turn, every other one must still read 5555h), per region.
;   T3  March C- per region: 0000h/FFFFh, then 55AAh/AA55h.
;   T4  retention per region: 0000h, FFFFh, 55AAh, AA55h written, 1 s, 10 s and 60 s of nothing but refresh, read back; the refresh toggles of 61h bit 4 counted
;       over the 1 s wait.
;   T5  A20 and the HMA: E1D_A20N times kbc_a20 open (Atlas's own routine), write and read 8 words at 10FC00h at once, kbc_a20 close, 0000:FC00 seen through FFFF:FC10.
;   T5b (D233, AR-53) A20 opened aggressively: the 8042 output port is read once (D0h) per variant; then each loop: IBF wait, D1h, IBF wait, the data byte
;       (the port with bit 1 set), and NO wait after it, no null pulse, no settle; 0, 1 or 2 reads of port 61h (the variant, R=0-2); at once a read, a write
;       and a read-back at FFFF:FC10 (10FC00h). A write that landed at 0000:FC00 is EARLY (the gate was not open yet: counted, not a mismatch); a wrong
;       read-back with no wrap is a mismatch. Then kbc_a20 closes the gate (Atlas's own, with its waits) and the wrap must be back. E1D_A20N loops per variant.
;   TT  (D235 item 2, every cycle, before T2) the 8254 against the RTC's 1 s update for 60 s: counter 0 by the BDA tick, counter 1 by the refresh toggle, counter 2
;       programmed to 1000 Hz with its OUT read on 61h bit 5; then TC2, counter 2's gate and output checked 1,000 times (OUT low after a mode 0 control word, no
;       counting with the gate low, OUT high and counting with the gate high, no stuck bit in the count's low byte). Counted as test 7 ("TT").
;   then again from T2, the cycle counter up by one.
; -DE1D_BANKS (D233 item 2, a follow-up build): no T2 or T3; T4 is replaced by T4K: bank 0 (20000h-3FFFFh, R=0) and bank 1 (40000h-7FFFFh, R=1), patterns
; 0000h and 0101h (each byte of 0000h has an even number of 1 bits and each of 0101h an odd number, so the stored parity bit takes both values), waits
; E1D_KW1/2/3 ticks (1, 5 and 10 minutes), the refresh count once per cycle. During each read pass every NMI that returns into e1d_el's base read loop is
; put in a table by the offset of ES:DI in its 512-byte block; the pass ends with one "T4K" line per bank: the NMIs in the loop, the others, and each offset
; that had any, then one "T4K-MAP" line per such offset with the 512-byte blocks (linear SHR 9) it failed in, as runs (D235 item 2: which rows decay). Only the
; first E1D_KLOG NMI lines of a pass are printed (every NMI is counted). For the D235 sweep, -DE1D_KW1=5461 -DE1D_KW2=0: one 5-minute wait per pattern.
; Regions: B = 20000h up to the base size POST set (40:13); 0-1FFFFh holds the IVT, the BDA, this test's variables (0:0600), stack (0:7C00) and its 64 KB
; buffer (10000h). X = 100000h up to the size INT 15h 88h gives (POST's sizing), reached through Atlas's INT 15h 87h in 64 KB chunks (NMI is masked inside each
; move by design; 87h answers AH = 01h if a latch was set during the move, and in this build only it also returns port 61h as it read it, in AL). A latch on
; an extended read is localised by reading that chunk again in 1 KB pieces. Parity and I/O channel check are both enabled throughout.
; Output: COM1 (ser_tx), every line "E1D hh:mm:ss c=<cycle> ..."; the last screen row shows a running summary.
; RED fixtures: BUG_E1D_CORRUPT (one read-back word flipped once, T3 base), BUG_E1D_NOA20 (T5 without the A20 open), BUG_E1D_ALIAS (T2 writes at offset
; 1000h go to offset 0), BUG_E1D_NOA20B (T5b without the open: every loop must be EARLY), BUG_E1D_FAKEPAR (with E1D_BANKS: an injected parity NMI at offset
; 7Ch of every 512-byte block of bank 1 during each T4K read pass; the T4K lines must show 07C in bank 1 only, the map blocks 200-3FF), BUG_E1D_C2GATE (counter
; 2's gate never opened: TT and TC2 must FAIL), BUG_E1D_C2STUCK (bit 3 of counter 2's count always read 0: TC2 must name it stuck).
%ifndef E1D_A20N
%define E1D_A20N 100000
%endif
%ifndef E1D_KW1
%define E1D_KW1 1092            ; 1 minute in BDA ticks (18.2 per second)
%endif
%ifndef E1D_KW2
%define E1D_KW2 5461            ; 5 minutes
%endif
%ifndef E1D_KW3
%define E1D_KW3 10922           ; 10 minutes
%endif
E1D_KLOG equ 32                 ; NMI lines printed per T4K read pass
E1D_MAXLOG equ 16               ; detail lines per test, region and cycle (every event is counted)
E1V     equ 0x600               ; variables, DS = 0
V_CYC   equ E1V + 0x00          ; dword: cycle
V_TEST  equ E1V + 0x04          ; byte: 1-5
V_REG   equ E1V + 0x05          ; byte: 0 = B, 1 = X
V_PAT   equ E1V + 0x06          ; word: pattern in use
V_EL    equ E1V + 0x08          ; byte: element / phase character
V_INJ   equ E1V + 0x09          ; byte: T1 injected 61h value
V_HELD  equ E1V + 0x0A          ; byte: 1 = a latch came back at once (line held): IOCHK left off
V_CORR  equ E1V + 0x0B          ; byte: BUG_E1D_CORRUPT done
V_LOGN  equ E1V + 0x0C          ; word: detail lines this test/region/cycle
V_XKB   equ E1V + 0x0E          ; word: extended KB (INT 15h 88h)
V_BTOP  equ E1V + 0x10          ; word: base top segment
V_LIN   equ E1V + 0x12          ; dword: linear address of the event
V_EXP   equ E1V + 0x16          ; word
V_GOT   equ E1V + 0x18          ; word
V_ITER  equ E1V + 0x1A          ; dword: loop / pass inside the test
V_OUT   equ E1V + 0x1E          ; byte: bit 0 COM1, bit 1 screen
V_COL   equ E1V + 0x1F          ; byte: screen column
V_MS    equ E1V + 0x20          ; dword: move source (87h)
V_MD    equ E1V + 0x24          ; dword: move destination
V_TMP   equ E1V + 0x28          ; dword
V_NCH   equ E1V + 0x2C          ; word: extended 64 KB chunks
V_A20W  equ E1V + 0x2E          ; word: T5 base pattern
V_RTT   equ E1V + 0x30          ; dword: refresh toggles
V_RTK   equ E1V + 0x34          ; word: ticks of that count
V_L61   equ E1V + 0x36          ; byte: 61h from the last 87h
V_LAH   equ E1V + 0x37          ; byte: AH from the last 87h
V_KB    equ E1V + 0x38          ; byte: 1 = T4K (E1D_BANKS): e1d_el takes the base path for R=1 too, between V_BLO and V_BHI
V_HIST  equ E1V + 0x39          ; byte: 1 = a T4K read pass: the NMI handler fills E1HIST
V_BLO   equ E1V + 0x3A          ; word: T4K bank start segment
V_BHI   equ E1V + 0x3C          ; word: T4K bank end segment
V_NLOG  equ E1V + 0x3E          ; word: NMI lines printed in this T4K pass
E1CNT   equ E1V + 0x40          ; counters: (test 1-5, region 0-1; then T5b as test 6, variants 0-2; then TT as test 7, region 1) x (iterations, mismatches, NMIs or latches) dwords = 168 bytes, to 6E7h
E1TBL   equ 0x6F0               ; 30h-byte INT 15h 87h table, to 71Fh
E1SMB   equ 0x720               ; 16-byte small buffer, to 72Fh
E1T5E   equ 0x730               ; T5b EARLY counts, variants 0-2, dwords, to 73Bh
V_OPB   equ 0x73C               ; byte: T5b data byte (the 8042 output port with bit 1 set)
V_KN    equ 0x73E               ; word: T4K NMIs in the read loop this pass
V_OTH   equ 0x740               ; word: T4K NMIs elsewhere this pass
V_LN    equ 0x742               ; word: T4K entries in E1LIST this pass
V_TT61  equ 0x744               ; byte: TT/TC2 port 61h base (checks as they were, speaker data off)
V_TSEC  equ 0x745               ; byte: TT last RTC seconds
V_TS    equ 0x746               ; byte: TT seconds done
V_TBAD  equ 0x748               ; word: TT seconds out of band
V_TTK0  equ 0x74A               ; word: TT BDA tick at the second's start
V_TTKS  equ 0x74C               ; word: TT ticks over all seconds
V_TTDK  equ 0x74E               ; word: TT ticks this second
V_TR    equ 0x750               ; dword: TT refresh toggles this second
V_TRMN  equ 0x754               ; dword: TT least
V_TRMX  equ 0x758               ; dword: TT most
V_TC2   equ 0x75C               ; word: TT counter 2 OUT transitions this second
V_TC2MN equ 0x75E               ; word
V_TC2MX equ 0x760               ; word
V_TL61  equ 0x762               ; byte: TT last 61h read
V_C2OR  equ 0x763               ; byte: TC2 OR of the low count bytes read while counting
V_C2AND equ 0x764               ; byte: TC2 AND of them
V_C2RUN equ 0x766               ; word: TC2 runs done
V_C2F   equ 0x768               ; 4 words: TC2 failures by check A, B, C, D, to 76Fh
V_C2NMN equ 0x770               ; word: TC2 least port reads from gate on to OUT high
V_C2NMX equ 0x772               ; word: TC2 most
V_C2C1  equ 0x774               ; word: TC2 first latched count of a pair
E1T5L   equ 0x776               ; T5b after an EARLY touch, per variant 0-2: (least, most polls until the gate was open, times it never opened) words, to 787h
E1D_LATN equ 4000               ; T5b: polls (a write at 10FC00h and the wrap check, a few us each) before "never"
E1VEND  equ 0x790               ; 600h up to here is zeroed at entry
E1HIST  equ 0x800               ; T4K: 256 words, NMIs by (DI AND 1FEh), to 9FFh
E1LIST  equ 0xA00               ; T4K: the read-loop NMIs of a pass in order, (block = linear SHR 9, offset AND 1FEh) word pairs, E1D_LMAX of them, to 21FFh
E1D_LMAX equ 1536
E1D_TTS equ 60                  ; TT: RTC seconds measured
E1D_C2N equ 1000                ; TC2: runs
E1BUF   equ 0x1000              ; buffer segment: linear 10000h, 64 KB
E1BSEG  equ 0x2000              ; region B start segment

e1diag:
        cli
        xor ax, ax
        mov ss, ax
        mov sp, 0x7C00
        mov ds, ax
        mov es, ax
        cld
        mov di, E1V
        mov cx, (E1VEND - E1V) / 2
        rep stosw
        mov word [0x08], e1d_nmi        ; INT 2: this build's handler, which logs and resumes
        mov [0x0A], cs
        mov ax, [0x413]
        mov cl, 6
        shl ax, cl
        mov [V_BTOP], ax
%ifdef E1D_BANKS
        mov [V_BHI], ax
        mov word [V_BLO], E1BSEG
%endif
        mov ax, 0x0003
        int 0x10
        mov byte [V_OUT], 1
        sti
        mov ah, 0x88
        int 0x15
        jnc .xk
        xor ax, ax
.xk:    mov [V_XKB], ax
        mov cl, 6
        shr ax, cl
        mov [V_NCH], ax
        in al, 0x61                     ; both latches cleared, then parity AND I/O channel check enabled
        or al, 0x0C
        out 0x61, al
        and al, 0xF3
        out 0x61, al
        mov al, 0x0D                    ; NMI unmasked (port 70h bit 7 clear)
        out 0x70, al
        call e1d_hdr
        mov si, e1s_start
        call e1d_s
        mov ax, [V_BTOP]
        xor dx, dx
        mov cx, 4
.sh:    shl ax, 1
        rcl dx, 1
        loop .sh
        call e1d_h6
        mov si, e1s_start2
        call e1d_s
        mov ax, [V_XKB]
        xor dx, dx
        call e1d_d32
        mov si, e1s_start3
        call e1d_s
        call e1d_nl
        call e1d_t1
.cyc:   add word [V_CYC], 1
        adc word [V_CYC + 2], 0
        in al, 0x61                     ; every cycle: latches cleared, both checks on again (a held line turned them off: V_HELD stays set, the screen says HELD)
        or al, 0x0C
        out 0x61, al
        and al, 0xF3
        out 0x61, al
        call e1d_tt                     ; TT and TC2, the timer against the RTC (D235 item 2), every cycle
        mov byte [V_REG], 0
%ifdef E1D_BANKS
        call e1d_t4k                    ; the follow-up build: T4K, then T5 and T5b
%else
.rg:    call e1d_t2
        call e1d_t3
        inc byte [V_REG]
        cmp byte [V_REG], 2
        jb .rg
        call e1d_t4
%endif
        call e1d_t5
        call e1d_t5b
        call e1d_sum
        jmp .cyc

; ---------------------------------------------------------------- output
e1d_c:  push ax                         ; AL to COM1 and/or the screen (V_OUT)
        push bx
        push ds
        push ax
        xor bx, bx
        mov ds, bx
        pop ax
        test byte [V_OUT], 1
        jz .s
        call ser_tx
.s:     test byte [V_OUT], 2
        jz .x
        cmp al, 13
        je .x
        cmp al, 10
        je .x
        cmp byte [V_COL], 78
        jae .x
        inc byte [V_COL]
        mov ah, 0x0E
        mov bx, 0x0007
        int 0x10
.x:     pop ds
        pop bx
        pop ax
        ret
e1d_s:  push ax                         ; CS:SI string
        push si
.l:     cs lodsb
        test al, al
        jz .e
        call e1d_c
        jmp .l
.e:     pop si
        pop ax
        ret
e1d_nl: push ax
        mov al, 13
        call e1d_c
        mov al, 10
        call e1d_c
        pop ax
        ret
e1d_h1: push ax                         ; AL low nibble
        and al, 0x0F
        add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     call e1d_c
        pop ax
        ret
e1d_h2: push ax                         ; AL
        push ax
        shr al, 4
        call e1d_h1
        pop ax
        call e1d_h1
        pop ax
        ret
e1d_h4: push ax                         ; AX
        xchg al, ah
        call e1d_h2
        xchg al, ah
        call e1d_h2
        pop ax
        ret
e1d_h6: push ax                         ; DL:AX, 24 bits
        mov al, dl
        call e1d_h2
        pop ax
        call e1d_h4
        ret
e1d_d32: push ax                        ; DX:AX unsigned decimal
        push bx
        push cx
        push dx
        push si
        xor cx, cx
        mov si, 10
.l:     mov bx, ax
        mov ax, dx
        xor dx, dx
        div si
        xchg ax, bx
        div si
        push dx
        inc cx
        mov dx, bx
        or bx, ax
        jnz .l
.p:     pop ax
        add al, '0'
        call e1d_c
        loop .p
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret
e1d_hdr: push ax                        ; "E1D hh:mm:ss c=N "
        push cx
        push dx
        push si
        mov si, e1s_hdr
        call e1d_s
        mov ah, 2
        int 0x1A
        jnc .t
        xor cx, cx
        xor dx, dx
.t:     mov al, ch
        call e1d_h2
        mov al, ':'
        call e1d_c
        mov al, cl
        call e1d_h2
        mov al, ':'
        call e1d_c
        mov al, dh
        call e1d_h2
        mov si, e1s_cyc
        call e1d_s
        push ds
        xor ax, ax
        mov ds, ax
        mov ax, [V_CYC]
        mov dx, [V_CYC + 2]
        pop ds
        call e1d_d32
        mov al, ' '
        call e1d_c
        pop si
        pop dx
        pop cx
        pop ax
        ret
e1d_ctx: push ax                        ; " T=t R=r pat=pppp el=e"
        push si
        mov si, e1s_ctt
        call e1d_s
        mov al, [V_TEST]
        mov si, e1s_t5b                 ; test 6 is T5b, test 7 is TT
        cmp al, 6
        je .tn
        mov si, e1s_ttn
        cmp al, 7
        jne .t
.tn:    call e1d_s
        jmp short .tr
.t:     call e1d_h1
.tr:    mov si, e1s_ctr
        call e1d_s
        mov al, [V_REG]
        cmp byte [V_TEST], 6
        jae .dg                         ; T5b: R = the variant (0, 1 or 2 port reads); TT: R = 1
%ifdef E1D_BANKS
        cmp byte [V_KB], 0
        jne .dg                         ; T4K: R = the bank
%endif
        mov al, 'B'
        cmp byte [V_REG], 0
        je .r
        mov al, 'X'
        jmp short .r
.dg:    add al, '0'
.r:     call e1d_c
        mov si, e1s_ctp
        call e1d_s
        mov ax, [V_PAT]
        call e1d_h4
        mov si, e1s_cte
        call e1d_s
        mov al, [V_EL]
        call e1d_c
        pop si
        pop ax
        ret

; ---------------------------------------------------------------- counters (DS = 0)
e1d_cnt: push ax                        ; BX = field (0 iterations, 4 mismatches, 8 NMIs/latches): that dword of the current test/region + 1
        push bx
        push di
        mov di, bx
        mov al, [V_TEST]
        dec al
        shl al, 1
        add al, [V_REG]
        mov ah, 12
        mul ah
        add di, ax
        add word [E1CNT + di], 1
        adc word [E1CNT + di + 2], 0
        pop di
        pop bx
        pop ax
        ret
e1d_begin: mov [V_TEST], al             ; AL = test: the detail-line budget starts again
        mov word [V_LOGN], 0
        ret
e1d_room: cmp word [V_LOGN], E1D_MAXLOG ; ZF clear and CF clear = no more detail lines; CF set = print (counted)
        jae .n
        inc word [V_LOGN]
        stc
        ret
.n:     clc
        ret

; ---------------------------------------------------------------- the mismatch line: V_LIN, V_EXP, V_GOT; counts, prints within the budget
e1d_mis: push ax
        push bx
        push dx
        push si
        mov bx, 4
        call e1d_cnt
        call e1d_room
        jnc .x
        call e1d_hdr
        mov si, e1s_mis
        call e1d_s
        call e1d_ctx
        mov si, e1s_lin
        call e1d_s
        mov ax, [V_LIN]
        mov dl, [V_LIN + 2]
        call e1d_h6
        mov si, e1s_exp
        call e1d_s
        mov ax, [V_EXP]
        call e1d_h4
        mov si, e1s_got
        call e1d_s
        mov ax, [V_GOT]
        call e1d_h4
        mov si, e1s_xor
        call e1d_s
        xor ax, [V_EXP]
        call e1d_h4
        call e1d_nl
.x:     pop si
        pop dx
        pop bx
        pop ax
        ret

; ---------------------------------------------------------------- NMI handler: log, clear, re-arm (unless the line is held), resume
e1d_nmi: push ax
        push bx
        push cx
        push dx
        push si
        push bp
        push ds
        mov bp, sp
        xor ax, ax
        mov ds, ax
        in al, 0x61
        test al, 0xC0
        jnz .real
        mov al, [V_INJ]                 ; T1 only: a value put there before INT 2
        test al, al
        jz .out                         ; no latch, nothing injected: not ours
        mov byte [V_INJ], 0
        mov bl, al
        mov bh, 0xEE                    ; "re-armed" not measured for an injected value
        jmp short .log
.real:  mov bl, al
        or al, 0x0C                     ; both checks off: the latches drop
        out 0x61, al
        and al, 0xF3                    ; both on again
        out 0x61, al
        mov cx, 10
.d:     in al, 0x61                     ; about 10 us
        loop .d
        mov bh, al
        test al, 0xC0
        jz .log
        or al, 0x0C                     ; still latched: the line is held; both checks stay off (no NMI storm), said once per event
        out 0x61, al
        mov byte [V_HELD], 1
.log:   push bx
        mov bx, 8
        call e1d_cnt
        pop bx
%ifdef E1D_BANKS
        cmp byte [V_HIST], 0            ; a T4K read pass: table the NMI by its offset, print only the first E1D_KLOG lines
        je .lg
        mov ax, cs
        cmp [bp + 16], ax
        jne .ot
        mov ax, [bp + 14]
        cmp ax, e1d_el.bw               ; returned into the base read loop: ES:DI is the word read
        jb .ot
        cmp ax, e1d_el.bst
        ja .ot
        mov si, di
        and si, 0x1FE
        inc word [E1HIST + si]
        inc word [V_KN]
        mov ax, [V_LN]                  ; and the (block, offset) pair in E1LIST, while there is room
        cmp ax, E1D_LMAX
        jae .lc
        inc word [V_LN]
        shl ax, 1
        shl ax, 1
        push bx
        mov bx, ax
        mov [E1LIST + bx + 2], si
        mov ax, es                      ; block = (ES * 16 + DI) SHR 9 = (ES + DI SHR 4) SHR 5
        mov dx, di
        mov cl, 4
        shr dx, cl
        add ax, dx
        rcr ax, 1                       ; the carry of that add is bit 16 of the paragraph number
        mov cl, 4
        shr ax, cl
        mov [E1LIST + bx], ax
        pop bx
        jmp short .lc
.ot:    inc word [V_OTH]
.lc:    cmp word [V_NLOG], E1D_KLOG
        jb .lp
        jmp .out
.lp:    inc word [V_NLOG]
.lg:
%endif
        mov si, e1s_hdr
        call e1d_s
        mov si, e1s_nmi
        call e1d_s
        mov al, bl
        call e1d_h2
        mov si, e1s_rearm
        call e1d_s
        mov al, bh
        call e1d_h2
        call e1d_ctx
        mov si, e1s_at
        call e1d_s
        mov ax, [bp + 16]               ; CS of the interrupted code
        call e1d_h4
        mov al, ':'
        call e1d_c
        mov ax, [bp + 14]               ; IP
        call e1d_h4
        mov si, e1s_esdi
        call e1d_s
        mov ax, es
        call e1d_h4
        mov al, ':'
        call e1d_c
        mov ax, di
        call e1d_h4
        mov si, e1s_tick
        call e1d_s
        mov ax, [0x46E]
        call e1d_h4
        mov ax, [0x46C]
        call e1d_h4
        call e1d_nl
.out:   pop ds
        pop bp
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        iret

; ---------------------------------------------------------------- INT 15h 87h move: V_MS -> V_MD, CX words. Out: AH (00 ok, 01 latch, 02/03 error), AL = 61h after the move, CF
e1d_mv: push bx
        push cx
        push si
        push di
        push es
        xor bx, bx
        mov es, bx
        push cx
        mov di, E1TBL
        mov cx, 0x18
        xor ax, ax
        rep stosw
        pop cx
        mov word [E1TBL + 0x10], 0xFFFF
        mov ax, [V_MS]
        mov [E1TBL + 0x12], ax
        mov al, [V_MS + 2]
        mov [E1TBL + 0x14], al
        mov byte [E1TBL + 0x15], 0x93
        mov word [E1TBL + 0x18], 0xFFFF
        mov ax, [V_MD]
        mov [E1TBL + 0x1A], ax
        mov al, [V_MD + 2]
        mov [E1TBL + 0x1C], al
        mov byte [E1TBL + 0x1D], 0x93
        mov si, E1TBL
        mov ah, 0x87
        xor al, al
        int 0x15
        mov [V_LAH], ah
        mov [V_L61], al
        pop es
        pop di
        pop si
        pop cx
        pop bx
        ret
; a latch or an error on an extended move: counted (NMI/latch column) and printed. V_LIN = the extended address, AL = 1 read / 0 write
e1d_xev: push ax
        push bx
        push dx
        push si
        mov bx, 8
        call e1d_cnt
        call e1d_room
        jnc .x
        call e1d_hdr
        mov si, e1s_xr
        test al, al
        jnz .p
        mov si, e1s_xw
.p:     call e1d_s
        mov al, [V_LAH]
        call e1d_h2
        mov si, e1s_61
        call e1d_s
        mov al, [V_L61]
        call e1d_h2
        call e1d_ctx
        mov si, e1s_lin
        call e1d_s
        mov ax, [V_LIN]
        mov dl, [V_LIN + 2]
        call e1d_h6
        call e1d_nl
.x:     pop si
        pop dx
        pop bx
        pop ax
        ret
; read extended chunk DL (64 KB units from 0 = 100000h) into the buffer; a latch is localised in 1 KB pieces. CF set = the move failed (buffer not valid)
e1d_xrd: push ax
        push cx
        push dx
        mov word [V_MS], 0
        mov al, dl
        add al, 0x10
        mov [V_MS + 2], al
        mov word [V_MD], 0
        mov byte [V_MD + 2], 0x01
        mov cx, 0x8000
        call e1d_mv
        mov ax, [V_MS]
        mov [V_LIN], ax
        mov al, [V_MS + 2]
        mov [V_LIN + 2], al
        mov ah, [V_LAH]
        test ah, ah
        jz .ok
        mov al, 1
        call e1d_xev
        cmp byte [V_LAH], 1
        jne .bad
        call e1d_loc                    ; the data did arrive (AH = 01 is the latch only): localise, then use the buffer
.ok:    clc
        jmp short .x
.bad:   stc
.x:     pop dx
        pop cx
        pop ax
        ret
e1d_loc: push ax                        ; read V_LIN's chunk again in 64 pieces of 1 KB into the small buffer area of the 64 KB buffer's top 1 KB; say each piece that latches
        push bx
        push cx
        push dx
        push si
        mov bx, 0
.l:     mov ax, [V_LIN]
        add ax, bx
        mov [V_MS], ax
        mov al, [V_LIN + 2]
        mov [V_MS + 2], al
        mov word [V_MD], 0xFC00
        mov byte [V_MD + 2], 0x01       ; 1FC00h: the top KB of the buffer (its data is re-read by the caller's chunk move only if needed)
        mov cx, 0x200
        call e1d_mv
        cmp byte [V_LAH], 1
        jne .n
        call e1d_hdr
        mov si, e1s_loc
        call e1d_s
        mov al, [V_L61]
        call e1d_h2
        mov si, e1s_lin
        call e1d_s
        mov ax, [V_MS]
        mov dl, [V_MS + 2]
        call e1d_h6
        call e1d_nl
.n:     add bx, 0x400
        jnz .l
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret
e1d_xwr: push ax                        ; write the buffer to extended chunk DL
        push cx
        mov word [V_MS], 0
        mov byte [V_MS + 2], 0x01
        mov word [V_MD], 0
        mov al, dl
        add al, 0x10
        mov [V_MD + 2], al
        mov cx, 0x8000
        call e1d_mv
        cmp byte [V_LAH], 0
        je .x
        mov ax, [V_MD]
        mov [V_LIN], ax
        mov al, [V_MD + 2]
        mov [V_LIN + 2], al
        xor al, al
        call e1d_xev
.x:     pop cx
        pop ax
        ret
e1d_xw1: push ax                        ; one word AX to extended linear DL:BX (T2)
        push cx
        mov [E1SMB], ax
        mov word [V_MS], E1SMB
        mov byte [V_MS + 2], 0
        mov [V_MD], bx
        mov [V_MD + 2], dl
        mov cx, 1
        call e1d_mv
        cmp byte [V_LAH], 0
        je .x
        mov [V_LIN], bx
        mov [V_LIN + 2], dl
        xor al, al
        call e1d_xev
.x:     pop cx
        pop ax
        ret
e1d_xr1: push cx                        ; AX = one word from extended linear DL:BX (T2)
        mov [V_MS], bx
        mov [V_MS + 2], dl
        mov word [V_MD], E1SMB + 2
        mov byte [V_MD + 2], 0
        mov cx, 1
        call e1d_mv
        cmp byte [V_LAH], 0
        je .x
        mov [V_LIN], bx
        mov [V_LIN + 2], dl
        mov al, 1
        call e1d_xev
.x:     mov ax, [E1SMB + 2]
        pop cx
        ret
; base word access at linear DL:BX (T2): ES:DI from it
e1d_b2es: push ax
        push cx
        push dx
        mov di, bx
        and di, 0x0F
        mov ax, bx
        mov cl, 4
        shr ax, cl
        xor dh, dh
        mov cl, 12
        shl dx, cl
        or ax, dx
        mov es, ax
        pop dx
        pop cx
        pop ax
        ret
e1d_w1: push es                         ; AX to region linear DL:BX
        push di
        cmp byte [V_REG], 0
        jne .x
        call e1d_b2es
        mov [es:di], ax
        pop di
        pop es
        ret
.x:     pop di
        pop es
        jmp e1d_xw1
e1d_r1: push es                         ; AX from region linear DL:BX
        push di
        cmp byte [V_REG], 0
        jne .x
        call e1d_b2es
        mov ax, [es:di]
        pop di
        pop es
        ret
.x:     pop di
        pop es
        jmp e1d_xr1
e1d_rstart: xor bx, bx                  ; DL:BX = the region's first byte (B 020000h, X 100000h); nothing else changed
        mov dl, 0x02
        cmp byte [V_REG], 0
        je .r
        mov dl, 0x10
.r:     ret
e1d_rsize: push ax                      ; CX:SI = the region's size in bytes (CX the high word)
        cmp byte [V_REG], 0
        jne .x
        mov ax, [V_BTOP]
        sub ax, E1BSEG                  ; paragraphs
        mov si, ax
        mov cl, 4
        shl si, cl
        mov cl, 12
        shr ax, cl
        mov cx, ax                      ; CX:SI = (BTOP - 2000h) * 16
        pop ax
        ret
.x:     mov cx, [V_NCH]                 ; CX:SI = chunks * 64 KB
        xor si, si
        pop ax
        ret

; ---------------------------------------------------------------- T1 NMI path
e1d_t1: mov al, 1
        call e1d_begin
        mov byte [V_REG], 0
        mov byte [V_EL], '1'
        in al, 0x61
        mov bl, al
        or al, 0x0C
        out 0x61, al
        jmp short $+2
        in al, 0x61
        mov bh, al                      ; checks off: bits 2, 3 set, latches 6, 7 clear
        and al, 0xF3
        out 0x61, al
        jmp short $+2
        in al, 0x61
        mov ch, al                      ; checks on: bits 2, 3 clear
        call e1d_hdr
        mov si, e1s_t1a
        call e1d_s
        mov al, bl
        call e1d_h2
        mov si, e1s_t1b
        call e1d_s
        mov al, bh
        call e1d_h2
        mov si, e1s_t1c
        call e1d_s
        mov al, ch
        call e1d_h2
        mov al, bh
        and al, 0xCC
        cmp al, 0x0C
        jne .f1
        test ch, 0x0C
        jnz .f1
        mov si, e1s_pass
        jmp short .p1
.f1:    mov si, e1s_fail
        mov bx, 4
        call e1d_cnt
.p1:    call e1d_s
        call e1d_nl
        mov al, [V_TEST]                ; ---- the handler: INT 2 with an injected IOCHK, then a parity latch, then nothing
        mov si, E1CNT + 8               ; T1/B NMI counter (test 1, region 0, field 8)
        mov bx, [si]
        mov byte [V_INJ], 0x40
        int 2
        mov byte [V_INJ], 0x80
        int 2
        mov byte [V_INJ], 0
        int 2
        mov ax, [si]
        sub ax, bx
        call e1d_hdr
        mov si, e1s_t1d
        call e1d_s
        push ax
        xor dx, dx
        call e1d_d32
        pop ax
        cmp ax, 2
        jne .f2
        mov si, e1s_pass
        jmp short .p2
.f2:    mov si, e1s_fail
        mov bx, 4
        call e1d_cnt
.p2:    call e1d_s
        call e1d_nl
        mov byte [V_EL], '-'
        ret

; ---------------------------------------------------------------- T2 data and address lines (region V_REG)
e1d_t2: mov al, 2
        call e1d_begin
        cmp byte [V_REG], 0
        je .go
        cmp word [V_NCH], 0
        jne .go
        ret
.go:    mov bx, 0
        call e1d_cnt
        call e1d_rstart                 ; DL:BX = first byte
        mov byte [V_EL], 'D'
        mov cx, 16
        mov si, 1
.dl:    mov ax, si                      ; walking 1
        call .one
        not ax                          ; walking 0
        call .one
        shl si, 1
        loop .dl
        mov byte [V_EL], 'A'            ; ---- address lines
        call e1d_rsize                  ; CX:SI size
        mov [V_TMP], si
        mov [V_TMP + 2], cx
        mov word [V_PAT], 0x5555
        xor bp, bp                      ; BP = k: offset 0 for k = 0, else 2^k
.w0:    call .addr
        jc .w0e
        mov ax, 0x5555
        call e1d_w1
        inc bp
        jmp .w0
.w0e:   xor bp, bp
.wi:    call .addr                      ; offset k: AAAAh, all others 5555h
        jc .done
        push dx
        push bx
%ifdef BUG_E1D_ALIAS
        cmp bp, 12                      ; RED fixture: address line 12 lost on the writes of this test (offset 1000h lands on offset 0)
        jne .na
        sub bx, 0x1000
        sbb dl, 0
.na:
%endif
        mov ax, 0xAAAA
        call e1d_w1
        pop bx
        pop dx
        push bp
        mov [V_LIN], bx
        mov [V_LIN + 2], dl
        call e1d_r1
        cmp ax, 0xAAAA
        je .own
        mov word [V_EXP], 0xAAAA
        mov [V_GOT], ax
        mov byte [V_EL], 'S'            ; the offset itself does not hold its own value
        call e1d_mis
        mov byte [V_EL], 'A'
.own:   mov si, bp                      ; every other offset j must still read 5555h
        xor bp, bp
.wj:    cmp bp, si
        je .nj
        push dx
        push bx
        call .addr
        jc .ej
        mov [V_LIN], bx
        mov [V_LIN + 2], dl
        call e1d_r1
        cmp ax, 0x5555
        je .ok
        mov word [V_EXP], 0x5555
        mov [V_GOT], ax
        call e1d_mis                    ; alias: writing offset 2^i changed offset 2^j
.ok:    pop bx
        pop dx
.nj:    inc bp
        jmp .wj
.ej:    pop bx
        pop dx
        pop bp
        push dx
        push bx
        call .addr
        mov ax, 0x5555
        call e1d_w1
        pop bx
        pop dx
        inc bp
        jmp .wi
.done:  mov byte [V_EL], '-'
        ret
.one:   push ax                         ; AX at the first word, its complement at the next, then read the first back
        push bx
        mov [V_PAT], ax
        call e1d_w1
        not ax
        add bx, 2
        call e1d_w1
        sub bx, 2
        not ax
        mov [V_EXP], ax
        mov [V_LIN], bx
        mov [V_LIN + 2], dl
        call e1d_r1
        cmp ax, [V_EXP]
        je .oe
        mov [V_GOT], ax
        call e1d_mis
.oe:    pop bx
        pop ax
        ret
.addr:  push ax                         ; BP = k -> DL:BX = region start + (k ? 2^k : 0); CF set when that is past the region (V_TMP = size)
        push cx
        call e1d_rstart
        mov word [V_ITER], 0
        mov word [V_ITER + 2], 0
        test bp, bp
        jz .a0
        mov cx, bp
        mov word [V_ITER], 1
.as:    shl word [V_ITER], 1
        rcl word [V_ITER + 2], 1
        loop .as
.a0:    mov ax, [V_ITER + 2]            ; past the end?
        cmp ax, [V_TMP + 2]
        ja .past
        jb .in
        mov ax, [V_ITER]
        cmp ax, [V_TMP]
        jae .past
.in:    add bx, [V_ITER]
        adc dl, [V_ITER + 2]
        clc
        jmp short .ax
.past:  stc
.ax:    pop cx
        pop ax
        ret

; ---------------------------------------------------------------- T3 March C- (region V_REG)
e1d_t3: mov al, 3
        call e1d_begin
        cmp byte [V_REG], 0
        je .go
        cmp word [V_NCH], 0
        jne .go
        ret
.go:    mov ax, 0x0000
        mov bx, 0xFFFF
        call .pair
        mov ax, 0x55AA
        mov bx, 0xAA55
        call .pair
        mov byte [V_EL], '-'
        ret
.pair:  mov [V_PAT], ax                 ; AX = p0, BX = p1
        push bx
        mov bx, 0
        call e1d_cnt
        pop bx
        mov byte [V_EL], '0'            ; M0 up: w p0
        mov cx, 0x0100                  ; CL = 0 up, CH = 1 write only (bit 0 read, bit 1 write: CH = 02h write, 01h read, 03h both)
        mov ch, 2
        mov dx, ax
        call e1d_el
        mov byte [V_EL], '1'            ; M1 up: r p0, w p1
        mov cx, 0x0300
        push ax
        mov dx, bx
        call e1d_el
        pop ax
        mov byte [V_EL], '2'            ; M2 up: r p1, w p0
        mov cx, 0x0300
        xchg ax, bx
        mov dx, bx
        call e1d_el
        xchg ax, bx
        mov byte [V_EL], '3'            ; M3 down: r p0, w p1
        mov cx, 0x0301
        mov dx, bx
        call e1d_el
        mov byte [V_EL], '4'            ; M4 down: r p1, w p0
        mov cx, 0x0301
        xchg ax, bx
        mov dx, bx
        call e1d_el
        xchg ax, bx
        mov byte [V_EL], '5'            ; M5: r p0
        mov cx, 0x0100
        call e1d_el
        ret

; one March element over the region. AX = value to read, DX = value to write, CH bit 0 read, bit 1 write; CL = 0 up, 1 down. Keeps AX, BX, CX, DX.
e1d_el: push ax
        push bx
        push cx
        push dx
        push si
        push di
        push bp
        push es
        mov [V_EXP], ax
        mov [V_TMP], dx
        mov [V_TMP + 2], cx
        cmp byte [V_REG], 0
%ifdef E1D_BANKS
        je .b0
        cmp byte [V_KB], 0              ; T4K: bank 1 is base memory too
        jne .b0
        jmp .x
.b0:    mov bp, [V_BHI]                 ; ---- base: 64 KB blocks from V_BLO up to V_BHI (down: from the last)
        mov si, [V_BLO]
        test cl, cl
        jz .bnext
        mov si, bp
        dec si
        and si, 0xF000
        cmp si, [V_BLO]
        jae .bnext
        mov si, [V_BLO]
%else
        jne .x
        mov bp, [V_BTOP]                ; ---- base: 64 KB blocks from 2000h up to the top (down: from the last)
        mov si, E1BSEG
        test cl, cl
        jz .bnext
        mov si, bp                      ; last block start: the highest multiple of 1000h below the top
        dec si
        and si, 0xF000
        cmp si, E1BSEG
        jae .bnext
        mov si, E1BSEG
%endif
.bnext: mov es, si
        mov ax, bp                      ; words in this block: min(8000h, (top - seg) * 8)
        sub ax, si
        cmp ax, 0x1000
        jb .bpart
        mov cx, 0x8000
        jmp short .bgo
.bpart: mov cl, 3
        shl ax, cl
        mov cx, ax
.bgo:   mov ax, [V_EXP]
        mov dx, [V_TMP]
        mov bl, [V_TMP + 3]             ; mode
        xor di, di
        cmp byte [V_TMP + 2], 0
        je .bw
        mov di, cx                      ; down: from the last word of the block
        dec di
        shl di, 1
.bw:    test bl, 1
        jz .bwr
        mov bx, [es:di]
%ifdef BUG_E1D_CORRUPT
        cmp byte [V_CORR], 0            ; RED fixture: the first word read in this build is taken with bit 0 flipped, once
        jne .nc
        mov byte [V_CORR], 1
        xor bx, 1
.nc:
%endif
%ifdef BUG_E1D_FAKEPAR
        cmp byte [V_HIST], 0            ; RED fixture (with E1D_BANKS): a parity NMI injected at offset 7Ch of every 512-byte block of bank 1, in each read pass
        je .nf
        push ax
        mov ax, es
        cmp ax, 0x4000
        jb .nf0
        mov ax, di
        and ax, 0x1FF
        cmp ax, 0x7C
        jne .nf0
        mov byte [V_INJ], 0x80
        int 2
.nf0:   pop ax
.nf:
%endif
        cmp bx, ax
        je .bwr0
        call .bmis
.bwr0:  mov bl, [V_TMP + 3]
.bwr:   test bl, 2
        jz .bst
        mov [es:di], dx
.bst:   cmp byte [V_TMP + 2], 0
        jne .bdn
        add di, 2
        jmp short .bl
.bdn:   sub di, 2
.bl:    loop .bw
        mov cx, [V_TMP + 2]
        test cl, cl
        jnz .bprev
        add si, 0x1000
        cmp si, bp
        jb .bnext
        jmp .done
%ifdef E1D_BANKS
.bprev: cmp si, [V_BLO]
%else
.bprev: cmp si, E1BSEG
%endif
        je .done
        sub si, 0x1000
        jmp .bnext
.bmis:  push ax                         ; base mismatch at ES:DI: BX read, AX expected
        push dx
        mov [V_GOT], bx
        mov [V_EXP], ax
        mov ax, es
        xor dx, dx
        push cx
        mov cx, 4
.bm4:   shl ax, 1
        rcl dx, 1
        loop .bm4
        pop cx
        add ax, di
        adc dx, 0
        mov [V_LIN], ax
        mov [V_LIN + 2], dl
        call e1d_mis
        pop dx
        pop ax
        ret
.x:     mov si, 0                       ; ---- extended: 64 KB chunks through 87h; SI = chunk
        cmp byte [V_TMP + 2], 0
        je .xnext
        mov si, [V_NCH]
        dec si
.xnext: mov dx, si
        test byte [V_TMP + 3], 1
        jz .xw
        call e1d_xrd                    ; read the chunk into the buffer
        jc .xskip
        mov ax, E1BUF
        mov es, ax
        xor di, di
        mov cx, 0x8000
        mov ax, [V_EXP]
.xc:    mov bx, [es:di]
        cmp bx, ax
        je .xc1
        push ax
        push dx
        mov [V_GOT], bx
        mov ax, si
        add ax, 0x10
        mov [V_LIN + 2], al
        mov [V_LIN], di
        call e1d_mis
        pop dx
        pop ax
.xc1:   add di, 2
        loop .xc
.xw:    test byte [V_TMP + 3], 2
        jz .xskip
        mov ax, E1BUF
        mov es, ax
        xor di, di
        mov cx, 0x8000
        mov ax, [V_TMP]
        rep stosw
        mov dx, si
        call e1d_xwr
.xskip: cmp byte [V_TMP + 2], 0
        jne .xdn
        inc si
        cmp si, [V_NCH]
        jb .xnext
        jmp short .done
.xdn:   test si, si
        jz .done
        dec si
        jmp .xnext
.done:  pop es
        pop bp
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret

; ---------------------------------------------------------------- T4 retention (both regions written, one wait, both read)
e1d_t4: mov al, 4
        call e1d_begin
        mov si, e1d_rtp
.pl:    cs lodsw
        cmp ax, 0x1234                  ; end mark (never a pattern here)
        je .end
        push si
        mov [V_PAT], ax
        mov bp, e1d_rtw
.wl:    mov cx, [cs:bp]
        test cx, cx
        jz .wd
        mov byte [V_REG], 0
        mov byte [V_EL], 'W'
        mov cx, 0x0200                  ; write only, up
        mov dx, [V_PAT]
        call e1d_el
        cmp word [V_NCH], 0
        je .nx1
        mov byte [V_REG], 1
        call e1d_el
.nx1:   mov cx, [cs:bp]
        call e1d_wait                   ; CX ticks of nothing but refresh (and the timer interrupt)
        mov byte [V_EL], 'R'
        mov byte [V_REG], 0
        mov bx, 0
        call e1d_cnt
        mov ax, [V_PAT]
        mov cx, 0x0100                  ; read only
        call e1d_el
        cmp word [V_NCH], 0
        je .nx2
        mov byte [V_REG], 1
        mov bx, 0
        call e1d_cnt
        mov ax, [V_PAT]
        call e1d_el
.nx2:   add bp, 2
        jmp .wl
.wd:    pop si
        jmp .pl
.end:   mov byte [V_REG], 0
        mov byte [V_EL], '-'
        ret
e1d_rtp: dw 0x0000, 0xFFFF, 0x55AA, 0xAA55, 0x1234
e1d_rtw: dw 18, 182, 1092, 0            ; 1 s, 10 s, 60 s in BDA ticks (18.2 per second)
e1d_wait: push ax                       ; CX ticks; the 61h bit 4 toggles counted during the first 18-tick wait of each cycle
        push bx
        push dx
        push si
        push ds
        xor ax, ax
        mov ds, ax
        mov word [V_RTT], 0
        mov word [V_RTT + 2], 0
        mov si, [0x46C]
        in al, 0x61
        and al, 0x10
        mov bl, al
.l:     in al, 0x61
        and al, 0x10
        cmp al, bl
        je .s
        mov bl, al
        add word [V_RTT], 1
        adc word [V_RTT + 2], 0
.s:     mov ax, [0x46C]
        sub ax, si
        cmp ax, cx
        jb .l
        cmp cx, 18
        jne .x
        mov [V_RTK], ax
        call e1d_hdr
        mov si, e1s_ref
        call e1d_s
        mov ax, [V_RTT]
        mov dx, [V_RTT + 2]
        call e1d_d32
        mov si, e1s_ref2
        call e1d_s
        mov ax, [V_RTK]
        xor dx, dx
        call e1d_d32
        mov si, e1s_ref3
        call e1d_s
        call e1d_nl
.x:     pop ds
        pop si
        pop dx
        pop bx
        pop ax
        ret

%ifdef E1D_BANKS
; ---------------------------------------------------------------- T4K retention per onboard bank (D233 item 2): both banks written, one wait, each read with the offset table
e1d_t4k: mov al, 4
        call e1d_begin
        mov byte [V_KB], 1
        mov byte [V_REG], 0
        mov cx, 18                      ; the refresh count (an 18-tick wait prints it), once per cycle
        call e1d_wait
        mov si, e1d_ktp
.pl:    cs lodsw
        cmp ax, 0x1234                  ; end mark
        je .end
        push si
        mov [V_PAT], ax
        mov bp, e1d_ktw
.wl:    mov cx, [cs:bp]
        test cx, cx
        jz .wd
        mov byte [V_EL], 'W'
        mov byte [V_REG], 0
.wb:    call e1d_kbank
        mov cx, 0x0200                  ; write only, up
        mov dx, [V_PAT]
        call e1d_el
        inc byte [V_REG]
        cmp byte [V_REG], 2
        jb .wb
        mov cx, [cs:bp]
        call e1d_wait                   ; nothing but refresh (and the timer interrupt)
        mov byte [V_EL], 'R'
        mov byte [V_REG], 0
.rb:    call e1d_kbank
        mov bx, 0
        call e1d_cnt
        call e1d_hclr
        mov byte [V_HIST], 1
        mov ax, [V_PAT]
        mov cx, 0x0100                  ; read only
        call e1d_el
        mov byte [V_HIST], 0
        mov ax, [cs:bp]
        call e1d_hline
        call e1d_kmap
        inc byte [V_REG]
        cmp byte [V_REG], 2
        jb .rb
        add bp, 2
        jmp .wl
.wd:    pop si
        jmp .pl
.end:   mov byte [V_KB], 0
        mov byte [V_REG], 0
        mov byte [V_EL], '-'
        ret
e1d_ktp: dw 0x0000, 0x0101, 0x1234
e1d_ktw: dw E1D_KW1, E1D_KW2, E1D_KW3, 0
e1d_kbank: push ax                      ; V_BLO, V_BHI = bank V_REG: 0 = 2000h-4000h (20000h-3FFFFh), 1 = 4000h-8000h (40000h-7FFFFh)
        mov ax, 0x2000
        cmp byte [V_REG], 0
        je .b
        mov ax, 0x4000
.b:     mov [V_BLO], ax
        shl ax, 1
        mov [V_BHI], ax
        pop ax
        ret
e1d_hclr: push ax                       ; the offset table and the pass counts to zero
        push cx
        push di
        push es
        xor ax, ax
        mov es, ax
        mov di, E1HIST
        mov cx, 256
        rep stosw
        mov [V_KN], ax
        mov [V_OTH], ax
        mov [V_NLOG], ax
        mov [V_LN], ax
        pop es
        pop di
        pop cx
        pop ax
        ret
e1d_hline: push ax                      ; "T4K bank=b pat=pppp wait-ticks=N nmi-in-loop=N other=N offsets: ooo:n ..." (AX = the wait in ticks)
        push bx
        push cx
        push dx
        push si
        mov bx, ax
        call e1d_hdr
        mov si, e1s_k1
        call e1d_s
        mov al, [V_REG]
        call e1d_h1
        mov si, e1s_ctp
        call e1d_s
        mov ax, [V_PAT]
        call e1d_h4
        mov si, e1s_k2
        call e1d_s
        mov ax, bx
        xor dx, dx
        call e1d_d32
        mov si, e1s_k3
        call e1d_s
        mov ax, [V_KN]
        call e1d_d32
        mov si, e1s_k4
        call e1d_s
        mov ax, [V_OTH]
        call e1d_d32
        mov si, e1s_k5
        call e1d_s
        xor bx, bx
        xor cx, cx
.ol:    mov ax, [E1HIST + bx]
        test ax, ax
        jz .on
        push ax
        mov al, ' '
        call e1d_c
        mov al, bh
        call e1d_h1
        mov al, bl
        call e1d_h2
        mov al, ':'
        call e1d_c
        pop ax
        call e1d_d32
        inc cx
.on:    add bx, 2
        cmp bx, 0x200
        jb .ol
        test cx, cx
        jnz .nl
        mov si, e1s_k6
        call e1d_s
.nl:    call e1d_nl
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret
e1d_kmap: push ax                       ; one "T4K-MAP" line per offset that had NMIs this pass: its 512-byte blocks (linear SHR 9) from E1LIST, runs as first-last
        push bx
        push cx
        push dx
        push si
        push di
        xor si, si                      ; SI = the offset (AND 1FEh)
.of:    cmp word [E1HIST + si], 0
        je .on
        call e1d_hdr
        mov di, e1s_k7
        push si
        mov si, di
        call e1d_s
        pop si
        mov al, [V_REG]
        call e1d_h1
        mov di, e1s_k8
        push si
        mov si, di
        call e1d_s
        pop si
        mov ax, si
        mov al, ah
        call e1d_h1
        mov ax, si
        call e1d_h2
        mov di, e1s_k9
        push si
        mov si, di
        call e1d_s
        pop si
        mov dx, 0xFFFF                  ; DX = the run's last block (none yet)
        xor bx, bx
        mov cx, [V_LN]
        jcxz .end
.le:    cmp [E1LIST + bx + 2], si
        jne .ln
        mov ax, [E1LIST + bx]
        cmp dx, 0xFFFF
        je .new
        inc dx
        cmp ax, dx
        je .ln0                         ; the run goes on
        dec dx
        call .close
.new:   mov al, ' '
        push ax
        call e1d_c
        pop ax
        mov ax, [E1LIST + bx]
        call .blk
        mov di, ax                      ; DI = the run's first block
.ln0:   mov dx, [E1LIST + bx]
.ln:    add bx, 4
        loop .le
.end:   cmp dx, 0xFFFF
        je .e2
        call .close
.e2:    cmp word [V_LN], E1D_LMAX
        jb .e3
        push si
        mov si, e1s_k10
        call e1d_s
        pop si
.e3:    call e1d_nl
.on:    add si, 2
        cmp si, 0x200
        jb .of
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        pop ax
        ret
.close: cmp dx, di                      ; a run of more than one block: "-last"
        je .c1
        mov al, '-'
        call e1d_c
        mov ax, dx
        call .blk
.c1:    ret
.blk:   push ax                         ; AX = a block number, three hex digits
        mov al, ah
        call e1d_h1
        pop ax
        call e1d_h2
        ret
%endif

; ---------------------------------------------------------------- TT (D235 item 2): the 8254's three counters against the RTC's own 1 s update, E1D_TTS seconds.
; Counter 0 by the BDA tick (IRQ 0), counter 1 by the refresh toggle (61h bit 4, polled: a lower bound), counter 2 programmed here (mode 3, 1193: 1000 Hz, its OUT on
; 61h bit 5 toggles 2000 times a second; gate on, speaker data off). A second is out of band if its ticks are not 17-20, its refresh toggles under E1D_TRLO, or its
; counter 2 toggles outside 1950-2050. Then TC2. Counted as test 7 ("TT"), region 1.
E1D_TRLO equ 50000
e1d_tt: mov al, 7
        call e1d_begin
        mov byte [V_REG], 1
        mov byte [V_EL], 'T'
        mov bx, 0
        call e1d_cnt
        in al, 0x61
        and al, 0x0C                    ; the checks as they are, speaker data off
        mov [V_TT61], al
        mov al, 0xB6                    ; counter 2: mode 3, count 1193
        out 0x43, al
        mov al, 0xA9
        out 0x42, al
        mov al, 0x04
        out 0x42, al
        mov al, [V_TT61]
%ifndef BUG_E1D_C2GATE                  ; RED fixture: counter 2's gate is never opened
        or al, 1
%endif
        out 0x61, al
        call .edge                      ; start on an RTC second boundary
        jnc .go
        jmp .dead
.go:    mov word [V_TTKS], 0
        mov word [V_TBAD], 0
        mov word [V_TC2MN], 0xFFFF
        mov word [V_TC2MX], 0
        mov word [V_TRMN], 0xFFFF
        mov word [V_TRMN + 2], 0xFFFF
        mov word [V_TRMX], 0
        mov word [V_TRMX + 2], 0
        mov byte [V_TS], 0
.sec:   mov word [V_TR], 0
        mov word [V_TR + 2], 0
        mov word [V_TC2], 0
        mov ax, [0x46C]
        mov [V_TTK0], ax
        in al, 0x61
        mov [V_TL61], al
        xor si, si                      ; passes since the last RTC read
        xor bp, bp                      ; RTC reads this second (the backstop)
.lp:    in al, 0x61
        mov ah, al
        xor al, [V_TL61]
        mov [V_TL61], ah
        test al, 0x10
        jz .n1
        add word [V_TR], 1
        adc word [V_TR + 2], 0
.n1:    test al, 0x20
        jz .n2
        inc word [V_TC2]
.n2:    inc si
        test si, 0x3F
        jnz .lp
        call e1d_rtcs
        cmp al, [V_TSEC]
        jne .tick
        inc bp
        cmp bp, 0x8000                  ; 32,768 RTC reads (2 M passes, seconds at any speed) and no update: the RTC has stopped
        jb .lp
        jmp .dead
.tick:  mov [V_TSEC], al
        mov ax, [0x46C]
        sub ax, [V_TTK0]
        mov [V_TTDK], ax
        add [V_TTKS], ax
        mov ax, [V_TR]                  ; refresh least and most (dwords)
        mov dx, [V_TR + 2]
        cmp dx, [V_TRMN + 2]
        ja .r1
        jb .r0
        cmp ax, [V_TRMN]
        jae .r1
.r0:    mov [V_TRMN], ax
        mov [V_TRMN + 2], dx
.r1:    cmp dx, [V_TRMX + 2]
        jb .r3
        ja .r2
        cmp ax, [V_TRMX]
        jbe .r3
.r2:    mov [V_TRMX], ax
        mov [V_TRMX + 2], dx
.r3:    mov ax, [V_TC2]
        cmp ax, [V_TC2MN]
        jae .c1
        mov [V_TC2MN], ax
.c1:    cmp ax, [V_TC2MX]
        jbe .c2
        mov [V_TC2MX], ax
.c2:    mov ax, [V_TTDK]                ; the bands
        cmp ax, 17
        jb .bad
        cmp ax, 20
        ja .bad
        cmp word [V_TR + 2], 0
        jne .rb
        cmp word [V_TR], E1D_TRLO
        jb .bad
.rb:    mov ax, [V_TC2]
        cmp ax, 1950
        jb .bad
        cmp ax, 2050
        ja .bad
        jmp short .nx
.bad:   inc word [V_TBAD]
        call e1d_room
        jnc .nx
        call e1d_hdr                    ; "TT s=n ticks=t refresh=r c2-out=c OUT-OF-BAND"
        mov si, e1s_tt1
        call e1d_s
        mov al, [V_TS]
        xor ah, ah
        xor dx, dx
        call e1d_d32
        mov si, e1s_tt2
        call e1d_s
        mov ax, [V_TTDK]
        call e1d_d32
        mov si, e1s_tt3
        call e1d_s
        mov ax, [V_TR]
        mov dx, [V_TR + 2]
        call e1d_d32
        mov si, e1s_tt4
        call e1d_s
        mov ax, [V_TC2]
        xor dx, dx
        call e1d_d32
        mov si, e1s_tt5
        call e1d_s
        call e1d_nl
        call .edge                      ; D239: the line took serial time; measure the next second from its own boundary, not from mid-second
        jnc .nx
        jmp .dead
.nx:    inc byte [V_TS]
        cmp byte [V_TS], E1D_TTS
        jae .sum
        jmp .sec
.sum:   call e1d_hdr                    ; "TT 60 s: c0 ticks=N (expected 1092) c1 refresh/s least=a most=b c2 out/s least=c most=d seconds out of band=k PASS"
        mov si, e1s_tt6
        call e1d_s
        mov ax, [V_TTKS]
        xor dx, dx
        call e1d_d32
        mov si, e1s_tt7
        call e1d_s
        mov ax, [V_TRMN]
        mov dx, [V_TRMN + 2]
        call e1d_d32
        mov si, e1s_tt8
        call e1d_s
        mov ax, [V_TRMX]
        mov dx, [V_TRMX + 2]
        call e1d_d32
        mov si, e1s_tt9
        call e1d_s
        mov ax, [V_TC2MN]
        xor dx, dx
        call e1d_d32
        mov si, e1s_tt8
        call e1d_s
        mov ax, [V_TC2MX]
        call e1d_d32
        mov si, e1s_tt10
        call e1d_s
        mov ax, [V_TBAD]
        call e1d_d32
        mov ax, [V_TTKS]                ; 60 RTC seconds = 1,092.4 ticks: PASS needs 1,088-1,097 and no second out of band
        cmp ax, (E1D_TTS * 182 / 10) - 4
        jb .f
        cmp ax, (E1D_TTS * 182 / 10) + 5
        ja .f
        cmp word [V_TBAD], 0
        jne .f
        mov si, e1s_pass
        jmp short .p
.f:     mov si, e1s_fail
        mov bx, 4
        call e1d_cnt
.p:     call e1d_s
        call e1d_nl
        jmp short .tc2
.dead:  call e1d_hdr                    ; the RTC never updated: no timer result
        mov si, e1s_tt11
        call e1d_s
        call e1d_nl
        mov bx, 4
        call e1d_cnt
.tc2:   call e1d_tc2
        mov al, [V_TT61]                ; counter 2 gate off, speaker off
        out 0x61, al
        mov byte [V_EL], '-'
        mov byte [V_REG], 0
        ret
.edge:  call e1d_rtcs                   ; CF clear = an RTC seconds change was seen (V_TSEC = the new value); CF set = none in 32 x 65,536 reads
        mov [V_TSEC], al
        mov dx, 32
        xor cx, cx
.e1:    call e1d_rtcs
        cmp al, [V_TSEC]
        jne .e2
        loop .e1
        dec dx
        jnz .e1
        stc
        ret
.e2:    mov [V_TSEC], al
        clc
        ret
e1d_rtcs: push bx                       ; AL = RTC seconds (index 00h, NMI left enabled: bit 7 clear), read once register 0Ah bit 7 (update in progress) is clear, until
.r:     mov al, 0x0A                    ; two reads agree. D239 (2026-10-28, AR-54 boot 1 on iron): without the UIP wait a read during the update gave a transient
        out 0x70, al                    ; value twice, which TT took as a second boundary about 1 ms before the real one (86Box updates at once, so it never showed)
        in al, 0x71
        test al, 0x80
        jnz .r
        mov al, 0x00
        out 0x70, al
        in al, 0x71
        mov bl, al
        mov al, 0x00
        out 0x70, al
        in al, 0x71
        cmp al, bl
        jne .r
        pop bx
        ret

; ---------------------------------------------------------------- TC2 (D235 item 2): counter 2's gate and output, E1D_C2N runs, each from a fresh mode 0 count of 0100h:
;   A  OUT (61h bit 5) is low after the control word (mode 0)           B  two latched counts with the gate low (61h bit 0 clear) are equal: no counting
;   C  with the gate high OUT goes high within 3,000 port reads           D  two latched counts with the gate high differ: counting
; and over all runs every bit of the count's low byte, read while counting after a delay that moves with the run number, is seen both 0 and 1 (a stuck read path).
e1d_tc2: push es
        mov word [V_C2RUN], 0
        xor ax, ax
        mov [V_C2F], ax
        mov [V_C2F + 2], ax
        mov [V_C2F + 4], ax
        mov [V_C2F + 6], ax
        mov word [V_C2NMN], 0xFFFF
        mov word [V_C2NMX], 0
        mov byte [V_C2OR], 0
        mov byte [V_C2AND], 0xFF
.run:   mov al, [V_TT61]
        out 0x61, al                    ; gate off
        mov al, 0xB0                    ; counter 2: mode 0, count 0100h
        out 0x43, al
        xor al, al
        out 0x42, al
        mov al, 1
        out 0x42, al
        mov cx, 4
.d1:    in al, 0x61
        loop .d1
        test al, 0x20
        jz .a
        mov bx, 0
        call .fail
.a:     call .latch
        mov [V_C2C1], ax
        mov cx, 20
.d2:    in al, 0x61
        loop .d2
        call .latch
        cmp ax, [V_C2C1]
        je .b
        mov bx, 2
        call .fail
.b:     mov al, [V_TT61]
%ifndef BUG_E1D_C2GATE
        or al, 1
%endif
        out 0x61, al                    ; gate on
        mov cx, 3000
.d3:    in al, 0x61
        test al, 0x20
        jnz .hi
        loop .d3
        mov bx, 4
        call .fail
        jmp short .cnt
.hi:    mov ax, 3000
        sub ax, cx
        cmp ax, [V_C2NMN]
        jae .h1
        mov [V_C2NMN], ax
.h1:    cmp ax, [V_C2NMX]
        jbe .cnt
        mov [V_C2NMX], ax
.cnt:   mov cx, [V_C2RUN]               ; a delay of (run AND FFh) reads, so the counts read below sweep the low byte
        and cx, 0xFF
        jcxz .d5
.d4:    in al, 0x61
        loop .d4
.d5:    call .latch
        mov [V_C2C1], ax
        call .orand
        mov cx, 20
.d6:    in al, 0x61
        loop .d6
        call .latch
        call .orand
        cmp ax, [V_C2C1]
        jne .dd
        mov bx, 6
        call .fail
.dd:    mov al, [V_TT61]
        out 0x61, al                    ; gate off
        inc word [V_C2RUN]
        cmp word [V_C2RUN], E1D_C2N
        jae .sum
        jmp .run
.sum:   mov al, 0xB6                    ; counter 2 back to mode 3 (the beeper's), gate off
        out 0x43, al
        mov al, 0x33
        out 0x42, al
        mov al, 0x05
        out 0x42, al
        call e1d_hdr                    ; "TC2 1000 runs: A=a B=b C=c D=d reads-to-high least-most low-byte OR/AND stuck=... PASS"
        mov si, e1s_c21
        call e1d_s
        xor bx, bx
.sl:    mov al, ' '
        call e1d_c
        mov al, 'A'
        add al, bl
        call e1d_c
        mov al, '='
        call e1d_c
        push bx
        shl bx, 1
        mov ax, [V_C2F + bx]
        pop bx
        xor dx, dx
        call e1d_d32
        inc bx
        cmp bx, 4
        jb .sl
        mov si, e1s_c22
        call e1d_s
        mov ax, [V_C2NMN]
        call e1d_d32
        mov al, '-'
        call e1d_c
        mov ax, [V_C2NMX]
        call e1d_d32
        mov si, e1s_c23
        call e1d_s
        mov al, [V_C2OR]
        call e1d_h2
        mov al, '/'
        call e1d_c
        mov al, [V_C2AND]
        call e1d_h2
        mov si, e1s_c24
        call e1d_s
        mov ah, [V_C2OR]                ; stuck bits: never 1 (OR clear) or never 0 (AND set)
        not ah
        or ah, [V_C2AND]
        mov al, ah
        call e1d_h2
        mov ax, [V_C2F]
        or ax, [V_C2F + 2]
        or ax, [V_C2F + 4]
        or ax, [V_C2F + 6]
        or al, ah
        mov ah, [V_C2OR]
        not ah
        or ah, [V_C2AND]
        or al, ah
        jnz .f
        mov si, e1s_pass
        jmp short .p
.f:     mov si, e1s_fail
        mov bx, 4
        call e1d_cnt
.p:     call e1d_s
        call e1d_nl
        pop es
        ret
.latch: mov al, 0x80                    ; AX = counter 2's count, latched
        out 0x43, al
        in al, 0x42
        mov ah, al
        in al, 0x42
        xchg al, ah
%ifdef BUG_E1D_C2STUCK
        and al, 0xF7                    ; RED fixture: bit 3 of the count always reads 0
%endif
        ret
.orand: or [V_C2OR], al
        and [V_C2AND], al
        ret
.fail:  inc word [V_C2F + bx]           ; BX = 0, 2, 4, 6 for A-D; AX = the count read last; a line within the budget
        call e1d_room
        jnc .fx
        push ax
        call e1d_hdr
        mov si, e1s_c25
        call e1d_s
        mov ax, [V_C2RUN]
        xor dx, dx
        call e1d_d32
        mov si, e1s_c26
        call e1d_s
        mov al, bl
        shr al, 1
        add al, 'A'
        call e1d_c
        mov si, e1s_c27
        call e1d_s
        mov ax, [V_C2C1]
        call e1d_h4
        mov al, '/'
        call e1d_c
        pop ax
        call e1d_h4
        call e1d_nl
.fx:    ret

; ---------------------------------------------------------------- T5 A20 and the HMA
e1d_t5: mov al, 5
        call e1d_begin
        mov byte [V_REG], 1
        mov byte [V_EL], 'H'
        mov word [V_ITER], 0
        mov word [V_ITER + 2], 0
        mov ax, 0xC3C3                  ; 0000:FC00-FC0F: the wrap reference
        mov di, 0xFC00
        mov cx, 8
.wr:    mov [di], ax
        add ax, 0x1111
        add di, 2
        loop .wr
.lp:    add word [V_ITER], 1
        adc word [V_ITER + 2], 0
        mov bx, 0
        call e1d_cnt
%ifndef BUG_E1D_NOA20                   ; RED fixture: the open is skipped, so FFFF:FC10 wraps to 0000:FC00
        mov al, 2
        call kbc_a20                    ; Atlas's A20 open (the INT 15h 2401h / 87h path)
        jnc .op
        mov byte [V_EL], 'K'            ; the 8042 did not take it
        mov word [V_LIN], 0
        mov byte [V_LIN + 2], 0
        mov word [V_EXP], 2
        mov word [V_GOT], 0
        call e1d_mis
        mov byte [V_EL], 'H'
.op:
%endif
        mov ax, 0xFFFF                  ; at once: 8 words at FFFF:FC10 (10FC00h)
        mov es, ax
        mov ax, [V_ITER]
        mov [V_PAT], ax
        mov di, 0xFC10
        mov cx, 8
.hw:    mov [es:di], ax
        add ax, 0x0101
        add di, 2
        loop .hw
        mov ax, [V_ITER]
        mov di, 0xFC10
        mov cx, 8
.hr:    mov bx, [es:di]
        cmp bx, ax
        je .hr1
        mov byte [V_EL], 'H'
        call .mis
.hr1:   add ax, 0x0101
        add di, 2
        loop .hr
        mov ax, 0xC3C3                  ; open: 0000:FC00 untouched
        mov di, 0xFC00
        mov cx, 8
.wo:    mov bx, [di]
        cmp bx, ax
        je .wo1
        push es
        push di
        push ax
        xor ax, ax
        mov es, ax
        pop ax
        mov byte [V_EL], 'O'            ; the write went to 0000:FC00: the gate was not open (a wrap)
        call .mis
        mov [di], ax                    ; put the reference back
        pop di
        pop es
.wo1:   add ax, 0x1111
        add di, 2
        loop .wo
        mov al, 0
        call kbc_a20                    ; Atlas's A20 close
        mov ax, 0xC3C3                  ; closed: FFFF:FC10 must show 0000:FC00
        mov di, 0xFC10
        mov cx, 8
.cl:    mov bx, [es:di]
        cmp bx, ax
        je .cl1
        mov byte [V_EL], 'C'            ; no wrap after the close
        call .mis
.cl1:   add ax, 0x1111
        add di, 2
        loop .cl
        mov byte [V_EL], 'H'
        cmp word [V_ITER + 2], E1D_A20N >> 16
        jb .lp
        cmp word [V_ITER], E1D_A20N & 0xFFFF
        jb .lp
        mov byte [V_EL], '-'
        mov byte [V_REG], 0
        ret
.mis:   push ax                         ; ES:DI read BX, AX expected
        push dx
        mov [V_EXP], ax
        mov [V_GOT], bx
        mov ax, es
        xor dx, dx
        push cx
        mov cx, 4
.m4:    shl ax, 1
        rcl dx, 1
        loop .m4
        pop cx
        add ax, di
        adc dx, 0
        mov [V_LIN], ax
        mov [V_LIN + 2], dl
        call e1d_mis
        pop dx
        pop ax
        ret

; ---------------------------------------------------------------- T5b A20 opened aggressively (D233 item 3): counted as test 6, R = 0, 1 or 2 port reads
e1d_t5b: mov byte [V_REG], 0
.var:   mov al, 6
        call e1d_begin                  ; the detail-line budget per variant
        mov byte [V_EL], 'H'
        mov word [V_ITER], 0
        mov word [V_ITER + 2], 0
        mov word [0xFC00], 0xC3C2       ; the wrap reference at 0000:FC00 (even; every value written below is odd)
%ifndef BUG_E1D_NOA20B
        call e1d_t5po
        jnc .lp
        mov byte [V_EL], 'K'            ; no output port from the 8042: this variant is not run
        mov word [V_LIN], 0
        mov byte [V_LIN + 2], 0
        mov word [V_EXP], 0xD0
        mov word [V_GOT], 0
        call e1d_mis
        jmp .nv
%endif
.lp:    add word [V_ITER], 1
        adc word [V_ITER + 2], 0
        mov bx, 0
        call e1d_cnt
        mov ax, 0xFFFF
        mov es, ax
        mov di, 0xFC10
        pushf
        cli
%ifndef BUG_E1D_NOA20B                  ; RED fixture: no open at all, so every loop must be EARLY
        call kb_wibf
        jc .k
        mov al, 0xD1
        out 0x64, al
        call kb_wibf
        jc .k
        mov al, [V_OPB]
        out 0x60, al                    ; the data byte: no IBF wait after it, no null pulse, no settle
%endif
        mov cl, [V_REG]                 ; 0, 1 or 2 port reads
        xor ch, ch
        jcxz .now
.dl:    in al, 0x61
        loop .dl
.now:   mov bx, [es:di]                 ; at once: a read at 10FC00h, a write, the read-back
        mov ax, [V_ITER]
        or al, 1
        mov [V_PAT], ax
        mov [es:di], ax
        mov bx, [es:di]
        popf
        cmp word [0xFC00], 0xC3C2
        je .nw
        mov word [0xFC00], 0xC3C2       ; the write went through the wrap: EARLY (counted), the reference put back
        call .early
        call .lat                       ; then how long until the gate is open
        jmp short .cls
.nw:    cmp bx, ax
        je .cls
        mov byte [V_EL], 'H'
        call e1d_t5.mis
        jmp short .cls
.k:     popf
        mov byte [V_EL], 'K'            ; the 8042 did not take a byte in time
        mov word [V_LIN], 0
        mov byte [V_LIN + 2], 0
        mov word [V_EXP], 0xD1
        mov word [V_GOT], 0
        call e1d_mis
.cls:   mov byte [V_EL], 'H'
        mov al, 0
        call kbc_a20                    ; Atlas's A20 close, with all its waits
        mov ax, 0xFFFF
        mov es, ax
        mov di, 0xFC10
        mov bx, [es:di]
        mov ax, 0xC3C2
        cmp bx, ax
        je .cl1
        mov byte [V_EL], 'C'            ; no wrap after the close
        call e1d_t5.mis
        mov byte [V_EL], 'H'
.cl1:   cmp word [V_ITER + 2], E1D_A20N >> 16
        jb .lp
        cmp word [V_ITER], E1D_A20N & 0xFFFF
        jb .lp
.nv:    inc byte [V_REG]
        cmp byte [V_REG], 3
        jae .end
        jmp .var
.end:   mov byte [V_REG], 0
        mov byte [V_EL], '-'
        ret
.early: push ax                         ; EARLY: counted for the variant; a line within the budget (AX = the value written)
        push bx
        push dx
        push si
        mov bl, [V_REG]
        xor bh, bh
        shl bx, 1
        shl bx, 1
        add word [E1T5E + bx], 1
        adc word [E1T5E + bx + 2], 0
        mov [V_EXP], ax
        call e1d_room
        jnc .ex
        call e1d_hdr
        mov si, e1s_early
        call e1d_s
        mov byte [V_EL], 'E'
        call e1d_ctx
        mov byte [V_EL], 'H'
        mov si, e1s_lin
        call e1d_s
        xor dl, dl
        mov ax, 0xFC00
        call e1d_h6
        mov si, e1s_got
        call e1d_s
        mov ax, [V_EXP]
        call e1d_h4
        call e1d_nl
.ex:    pop si
        pop dx
        pop bx
        pop ax
        ret
.lat:   push ax                         ; ES:DI = FFFF:FC10: poll (write there, check the wrap reference) until the gate is open, at most E1D_LATN times
        push bx
        push cx
        push dx
        mov bl, [V_REG]
        xor bh, bh
        mov ax, 6
        mul bx
        mov bx, ax                      ; BX = the variant's entry in E1T5L
        mov dx, [V_PAT]
        xor dx, 0x0100                  ; another odd value
        mov cx, E1D_LATN
.lq:    mov [es:di], dx
        cmp word [0xFC00], 0xC3C2
        jne .lr                         ; it wrapped: not open yet
        cmp [es:di], dx
        je .lo
.lr:    mov word [0xFC00], 0xC3C2
        loop .lq
        inc word [E1T5L + bx + 4]       ; never open within E1D_LATN polls
        jmp short .lx
.lo:    mov ax, E1D_LATN + 1
        sub ax, cx                      ; polls until open (1 = the first poll saw it open)
        cmp word [E1T5L + bx], 0
        je .l0
        cmp ax, [E1T5L + bx]
        jae .l1
.l0:    mov [E1T5L + bx], ax
.l1:    cmp ax, [E1T5L + bx + 2]
        jbe .lx
        mov [E1T5L + bx + 2], ax
.lx:    pop dx
        pop cx
        pop bx
        pop ax
        ret
e1d_t5po: pushf                         ; [V_OPB] = the 8042 output port (D0h) with bit 1 (A20) set; CF set = no answer, or bit 0 (reset) read clear
        cli
        call kb_wibf
        jc .f
        in al, 0x64                     ; a stale byte in the output buffer is dropped first
        test al, 1
        jz .n
        in al, 0x60
.n:     mov al, 0xD0
        out 0x64, al
        call kb_wobf
        jc .f
        in al, 0x60
        test al, 1
        jz .f
        or al, 2
        mov [V_OPB], al
        popf
        clc
        ret
.f:     popf
        stc
        ret

; ---------------------------------------------------------------- the cycle summary: COM1, every test and region; the screen, one line
e1d_sum: mov si, E1CNT + 12             ; T2 onwards (T1 once, at the start: its line stays in the log)
        mov byte [V_TEST], 2
.t:     mov byte [V_REG], 0
.r:     call e1d_hdr
        mov si, e1s_sum
        call e1d_s
        mov al, [V_TEST]
        call e1d_h1
        mov al, 'B'
        cmp byte [V_REG], 0
        je .rb
        mov al, 'X'
.rb:
%ifdef E1D_BANKS
        cmp byte [V_TEST], 4            ; T4K: SUM T4B is bank 0 and T4X bank 1; say so
        jne .rk
        call e1d_c
        mov si, e1s_kb
        call e1d_s
        mov al, [V_REG]
        add al, '0'
.rk:
%endif
        call e1d_c
        mov al, [V_TEST]
        dec al
        shl al, 1
        add al, [V_REG]
        mov ah, 12
        mul ah
        mov si, ax
        add si, E1CNT
        push si
        mov si, e1s_it
        call e1d_s
        pop si
        mov ax, [si]
        mov dx, [si + 2]
        call e1d_d32
        push si
        mov si, e1s_mi
        call e1d_s
        pop si
        mov ax, [si + 4]
        mov dx, [si + 6]
        call e1d_d32
        push si
        mov si, e1s_nm
        call e1d_s
        pop si
        mov ax, [si + 8]
        mov dx, [si + 10]
        call e1d_d32
        call e1d_nl
        inc byte [V_REG]
        cmp byte [V_REG], 2
        jb .r
        inc byte [V_TEST]
        cmp byte [V_TEST], 6
        jae .t5b
        jmp .t
.t5b:   mov byte [V_REG], 0             ; ---- T5b: "SUM T5b d=v it= early= mis= nmi/latch="
.r5:    call e1d_hdr
        mov si, e1s_s5b
        call e1d_s
        mov al, [V_REG]
        call e1d_h1
        mov al, [V_REG]
        add al, 10                      ; counter entry 10 + variant (test 6)
        mov ah, 12
        mul ah
        mov si, ax
        add si, E1CNT
        push si
        mov si, e1s_it
        call e1d_s
        pop si
        mov ax, [si]
        mov dx, [si + 2]
        call e1d_d32
        push si
        mov si, e1s_ea
        call e1d_s
        mov bl, [V_REG]
        xor bh, bh
        shl bx, 1
        shl bx, 1
        mov ax, [E1T5E + bx]
        mov dx, [E1T5E + bx + 2]
        call e1d_d32
        mov al, [V_REG]                 ; " open-polls=least-most never=n" (after an EARLY touch)
        mov ah, 6
        mul ah
        mov bx, ax
        mov si, e1s_op1
        call e1d_s
        mov ax, [E1T5L + bx]
        xor dx, dx
        call e1d_d32
        mov al, '-'
        call e1d_c
        mov ax, [E1T5L + bx + 2]
        call e1d_d32
        mov si, e1s_op2
        call e1d_s
        mov ax, [E1T5L + bx + 4]
        call e1d_d32
        mov si, e1s_mi
        call e1d_s
        pop si
        mov ax, [si + 4]
        mov dx, [si + 6]
        call e1d_d32
        push si
        mov si, e1s_nm
        call e1d_s
        pop si
        mov ax, [si + 8]
        mov dx, [si + 10]
        call e1d_d32
        call e1d_nl
        inc byte [V_REG]
        cmp byte [V_REG], 3
        jb .r5
        mov byte [V_REG], 0
        mov ah, 2                       ; ---- the screen: row 24
        mov bh, 0
        mov dx, 0x1800
        int 0x10
        mov byte [V_COL], 0
        mov byte [V_OUT], 2
        call e1d_hdr
        mov si, e1s_scr
        call e1d_s
        xor ax, ax                      ; total mismatches and total NMIs/latches, T2-T5 both regions and T5b's three variants (T1's injected events are not counted here)
        xor dx, dx
        xor bx, bx
        xor cx, cx
        mov si, E1CNT + 24
        mov di, 11
.tt:    add ax, [si + 4]
        adc dx, [si + 6]
        add bx, [si + 8]
        adc cx, [si + 10]
        add si, 12
        dec di
        jnz .tt
        call e1d_d32
        mov si, e1s_scr2
        call e1d_s
        mov ax, bx
        mov dx, cx
        call e1d_d32
        cmp byte [V_HELD], 0
        je .nh
        mov si, e1s_held
        call e1d_s
.nh:    mov al, ' '                     ; pad the row
.pad:   cmp byte [V_COL], 78
        jae .pe
        call e1d_c
        jmp .pad
.pe:    mov byte [V_OUT], 1
        ret

e1s_hdr:   db 'E1D ', 0
e1s_cyc:   db ' c=', 0
e1s_start: db 'E1DIAG TEST BUILD (D232), not a release: Atlas POST done, no boot. Regions B 020000-', 0
e1s_start2: db ' X 100000-(INT 15h 88h ', 0
e1s_start3: db ' KB). Parity and IOCHK on.', 0
e1s_ctt:   db ' T=', 0
e1s_ctr:   db ' R=', 0
e1s_ctp:   db ' pat=', 0
e1s_cte:   db ' el=', 0
e1s_mis:   db 'MISMATCH', 0
e1s_lin:   db ' lin=', 0
e1s_exp:   db ' exp=', 0
e1s_got:   db ' got=', 0
e1s_xor:   db ' xor=', 0
e1s_nmi:   db 'NMI 61h=', 0
e1s_rearm: db ' rearm=', 0
e1s_at:    db ' at ', 0
e1s_esdi:  db ' es:di=', 0
e1s_tick:  db ' tick=', 0
e1s_xr:    db 'LATCH-87READ AH=', 0
e1s_xw:    db 'LATCH-87WRITE AH=', 0
e1s_61:    db ' 61h=', 0
e1s_loc:   db 'LATCH-1KB 61h=', 0
e1s_t1a:   db 'T1 61h found=', 0
e1s_t1b:   db ' checks-off=', 0
e1s_t1c:   db ' checks-on=', 0
e1s_t1d:   db 'T1 handler: INT 2 with IOCHK, parity, nothing injected: logged and resumed, counted ', 0
e1s_pass:  db ' PASS', 0
e1s_fail:  db ' FAIL', 0
e1s_ref:   db 'REFRESH 61h bit 4 toggles=', 0
e1s_ref2:  db ' in ticks=', 0
e1s_ref3:  db ' (18.2 ticks per second)', 0
e1s_sum:   db 'SUM T', 0
e1s_it:    db ' it=', 0
e1s_mi:    db ' mis=', 0
e1s_nm:    db ' nmi/latch=', 0
e1s_scr:   db 'E1DIAG mis=', 0
e1s_scr2:  db ' nmi/latch=', 0
e1s_held:  db ' HELD', 0
e1s_t5b:   db '5b', 0
e1s_ttn:   db 'TT', 0
e1s_tt1:   db 'TT s=', 0
e1s_tt2:   db ' ticks=', 0
e1s_tt3:   db ' refresh=', 0
e1s_tt4:   db ' c2-out=', 0
e1s_tt5:   db ' OUT-OF-BAND', 0
e1s_tt6:   db 'TT 60 RTC s: c0 ticks=', 0
e1s_tt7:   db ' (expected 1092) c1 refresh/s least=', 0
e1s_tt8:   db ' most=', 0
e1s_tt9:   db ' c2 out/s least=', 0
e1s_tt10:  db ' seconds out of band=', 0
e1s_tt11:  db 'TT RTC never updated: no timer result FAIL', 0
e1s_c21:   db 'TC2 1000 runs, failures:', 0
e1s_c22:   db ' reads-to-high=', 0
e1s_c23:   db ' low-byte OR/AND=', 0
e1s_c24:   db ' stuck-bits=', 0
e1s_c25:   db 'TC2 run=', 0
e1s_c26:   db ' check=', 0
e1s_c27:   db ' counts=', 0
e1s_early: db 'EARLY', 0
e1s_s5b:   db 'SUM T5b d=', 0
e1s_ea:    db ' early=', 0
e1s_op1:   db ' open-polls=', 0
e1s_op2:   db ' never=', 0
%ifdef E1D_BANKS
e1s_kb:    db ' bank=', 0
e1s_k1:    db 'T4K bank=', 0
e1s_k2:    db ' wait-ticks=', 0
e1s_k3:    db ' nmi-in-loop=', 0
e1s_k4:    db ' other=', 0
e1s_k5:    db ' offsets(byte:count):', 0
e1s_k6:    db ' none', 0
e1s_k7:    db 'T4K-MAP bank=', 0
e1s_k8:    db ' off=', 0
e1s_k9:    db ' blocks:', 0
e1s_k10:   db ' (list full: later NMIs counted, not mapped)', 0
%endif
