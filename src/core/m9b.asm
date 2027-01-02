; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M9b: A20 at HIMEM grade, INT 15h 2400h-2403h, 80287 (IRQ13 -> INT 75h), NMI, INT 17h printer, equipment word.
; Own code from the public AT conventions and docs/research/windows-1-to-3.11-bios-requirements.md (R) sections 4, 10, 11, 18, 24, 25, 26.
; No vendor bytes (D2). BDA scratch (segment 40h, zeroed at POST): A5h = 1 once POST is over (NMI may be unmasked), A6h = A20 gate
; test result of POST (0 ok, 1 will not open, 2 will not close, 3 8042 timeout), A7h = 1 if an 80287 answered.

; ---- 8042 handshake. CF set = no answer within 65536 polls. Clobbers AL, CX.
kb_wibf:                        ; wait for the input buffer to empty (the controller took the last byte)
        xor cx, cx
.l:     in al, 0x64
        test al, 2
        jz .r                   ; TEST cleared CF
        loop .l
        stc
.r:     ret
kb_wobf:                        ; wait for the output buffer to fill (an answer is there)
        xor cx, cx
.l:     in al, 0x64
        test al, 1
        jnz .r
        loop .l
        stc
.r:     ret

; A20 gate through the 8042 output port, the AT / HIMEM handler-1 sequence. AL = 2 open, 0 close.
; Every byte waits for IBF clear first, the data byte is followed by IBF wait, the null pulse command FFh and a second IBF wait (the
; controller has finished with the output-port write when it accepts a new command). Interrupts are off for the sequence and the caller's
; IF comes back. CF set = the 8042 did not answer in time (A20 state unknown). Clobbers AX, CX.
; Default (NEAT/86Box): constant DDh/DFh. ATLAS_KBC_RMW (PB686; bit 2 is the CPU speed line on the D8742): M13 (RD3, D67(3); design after the PB686 Phoenix
; and IBM AT practice, written from notes): the output port is read ONCE at POST in a controlled window (kbc_rdout) and kept in the private block (KBC_OUT); every call writes (KBC_OUT & ~2) | want
; with no D0h and reads nothing, so a keyboard byte on the wire can never be taken as the port, and a waiting key is never dropped. No copy (the POST read got
; no answer, or other software wiped the top KB): kbc_rdout is run here, in the same window; no answer to D0h: nothing is written (as M12).
kbc_a20:
        push bx
        pushf
        cli
        mov bl, al
        CS_A20_PRE              ; M16 K0a: the chipset's own A20 step (src/chipset/<chipset>/ops.inc; NEAT: 6Fh bit 1 RMW, TACT82000: none)
%ifndef BUG_A20_NO_HANDSHAKE
%ifdef M14_NO_G2
        call kb_wibf            ; M13: a wait here and another just before D1h
        jc .x
%elifdef BUG_KBC_RMW_RUNTIME
        call kb_wibf            ; (RED fixture path: it writes D0h next, so it needs its own wait)
        jc .x
%endif
%endif
%ifdef ATLAS_KBC_RMW
%ifdef BUG_KBC_RMW_RUNTIME
        in al, 0x64             ; RED fixture (M13 RD3): the M12 read-modify-write at every call
        test al, 1
        jz .nd
        in al, 0x60             ; drop a stale byte so the D0h answer is the next one
.nd:    mov al, 0xD0
        out 0x64, al
%ifndef BUG_A20_NO_HANDSHAKE
        call kb_wobf
        jc .x
%endif
        in al, 0x60
%else
        PV mov al, [KBC_OUT]    ; M13 (RD3): the copy POST read; bit 0 is forced set in every copy, so bit 0 clear = no copy
        test al, 1
        jnz .have
        call kbc_rdout          ; no copy: read it now in the controlled window (CF = no answer: nothing is written)
        jc .x
.have:
%endif
%ifdef M15_A1
%ifndef BUG_M15_NOSHADOW
        PV mov ah, [SPD_CUR]    ; M15 A1 (D77): bit 2 (the CPU speed line) comes from the CURRENT speed shadow once a speed was set this boot (bit 7 = valid), not from the copy POST took:
        test ah, 0x80           ; every A20 write then re-asserts the speed in force instead of reverting it (H-9, iron 2026-10-12: a D1h write from the POST copy put the machine back to fast)
        jz .nosp
        and ah, 4
        and al, 0xFB
        or al, ah
.nosp:
%endif
%endif
        and al, 0xFD
        or al, bl
        mov bh, al
%else
        mov bh, 0xDD
        or bh, bl
%endif
%ifndef BUG_A20_NO_HANDSHAKE
%ifndef BUG_A26_NOWAIT                  ; RED fixture (A26 guard): no wait at all before D1h
        call kb_wibf            ; M14 A26 (D71): the one wait before D1h. It follows everything above that may have written to the 8042 (the fallback
        jc .x                   ; window ends with AEh), and on the other paths nothing was written since entry; empty input buffer here or nothing is sent
%endif
%endif
        mov al, 0xD1
        out 0x64, al
%ifndef BUG_A20_NO_HANDSHAKE
        call kb_wibf
%ifdef M19_NO_KBD8
        jc .x                   ; M19_NO_KBD8: the M18.1 code, which gave up with D1h accepted and no data byte sent
%else
        sbb ah, ah              ; M19 F-KBD-8 (as kbc_speed, review A-S1): D1h is out, so the 8042 takes the NEXT write to 60h as the output port, whoever
%endif                          ; writes it. The data byte goes whatever the wait said (AH = FFh: it stalled); the stall is reported at the end, CF set
%endif
        mov al, bh
        out 0x60, al
%ifndef BUG_A20_NO_HANDSHAKE
        call kb_wibf
        jc .x
        mov al, 0xFF            ; null pulse: accepted only after the output-port write is done
        out 0x64, al
        call kb_wibf
%ifndef M19_NO_KBD8
        jc .x
        add ah, ah              ; M19 F-KBD-8: CF = the wait after D1h had stalled (the sequence was completed, but the gate's state is not known)
%endif
%else
        clc
%endif
.x:     sbb ah, ah              ; AH = FFh if CF
        pop cx
        pop bx
        test ch, 2              ; caller's IF
        jz .n
        sti
.n:     add ah, ah              ; CF back
        ret

%ifdef M15_A1
; M15 A1 (D77 ruling 2): set the CPU speed line, bit 2 of the 8042 output port (set = fast 12 MHz, clear = slow 8 MHz; MEASURED on the PB686, results\pb686-iron-2026-10-12\speed\tier-2\README.md).
; In: AL bit 2 = the speed wanted (the other bits are ignored). Out: CF clear = the write went through and the shadow (SPD_CUR) now says so; CF set = it did not (no POST copy in KBC_OUT, or
; the 8042 did not take a byte in time): the shadow is NOT changed, SPD_ST bit 1 records it, and what the line is doing is unknown (as after a failed kbc_a20). Clobbers AX, CX; DX and BX are kept.
; The sequence is kbc_a20's: IBF wait, D1h, IBF wait, the data byte, IBF wait, the null pulse FFh, IBF wait, interrupts off for the whole of it and the caller's IF back. NEVER E5h / E8h (they changed
; nothing on the PB686) and never AAh. The data byte is KBC_OUT with bits 0, 4, 6, 7 forced set, bit 2 as asked and bit 1 (A20) as the gate IS now (a20_test, not a shadow: HIMEM opens and closes the
; gate behind Atlas's back and a data byte with bit 1 clear would close the HMA under DOS). Every wait is bounded (SPD_POLLS status reads, a few ms): this runs in IRQ1 for the chord.
SPD_POLLS equ 4096
spd_wibf:                       ; CF set = the input buffer did not empty within SPD_POLLS reads. Clobbers AL, CX
        mov cx, SPD_POLLS
.l:     in al, 0x64
        test al, 2
        jz .r                   ; TEST cleared CF
%ifdef BUG_M15_SPD_UNBOUNDED
        jmp .l                  ; RED fixture: an unbounded wait
%else
        loop .l
%endif
        stc
.r:     ret
kbc_speed:
        push bx
        push dx
        pushf
        cli
        mov bl, al
        and bl, 4
%ifdef BUG_M15_SPD_SHADOW_FIRST
        or bl, 0x80             ; RED fixture: the shadow is changed before the 8042 has taken anything
        PV mov [SPD_CUR], bl
        and bl, 4
%endif
        PV mov al, [KBC_OUT]    ; the copy POST read (bit 0 forced set in every copy, so bit 0 clear = no copy): no copy, nothing is written
%ifndef BUG_M15_SPD_NOCOPYGUARD
        test al, 1
        jz .f
%endif
%ifdef BUG_M15_SPD_NOBITS
        and al, 0xFB            ; RED fixture: bits 0, 4, 6, 7 are taken as the copy has them (bit 4 is clear in a real read with the output buffer empty)
%else
        and al, 0xFB
        or al, 0xD1
%endif
        or al, bl
        mov bh, al
%ifndef BUG_M15_SPD_NOA20
        call a20_test           ; AL = 1 when the gate is open now (IF is 0): bit 1 stays as it is
        add al, al
        or bh, al
%endif
        call spd_wibf
        jc .f
        mov al, 0xD1
        out 0x64, al
%ifdef BUG_M15_SPD_ABORT_D1
        call spd_wibf           ; RED fixture: give up while the 8042 is waiting for the data byte of D1h
        jc .f
%else
        xor dl, dl              ; Review A-S1: D1h is out, so the 8042 now takes the NEXT write to 60h as the output port (a half-sent D1h would turn the keyboard's next LED byte
        call kb_wibf            ; into the port value: A20 closed, or a CPU reset). Wait with the FULL bound (kbc_a20's), then send the data byte whatever the wait said; a stalled wait is
        sbb dl, dl              ; reported at the end (CF, shadow unchanged), but the sequence is completed. Only a stall BEFORE D1h (the first wait above) abandons cleanly.
%endif
        mov al, bh
        out 0x60, al
        call spd_wibf
        jc .f
%ifdef BUG_M15_SPD_E5E8
        mov al, 0xE8            ; RED fixture: the OEM command the original sends after the port write (changed nothing on the PB686)
        test bh, 4
        jz .e8
        mov al, 0xE5
.e8:    out 0x64, al
        call spd_wibf
        jc .f
%endif
        mov al, 0xFF            ; null pulse: accepted only after the output-port write is done
        out 0x64, al
        call spd_wibf
        jc .f
%ifndef BUG_M15_SPD_ABORT_D1
        test dl, dl
        jnz .f                  ; the wait after D1h had stalled: the sequence was completed, but the line's state is not known: no success
%endif
        or bl, 0x80
        PV mov [SPD_CUR], bl
        PV and byte [SPD_ST], 0xFD
        clc
        jmp short .x
.f:
%ifndef BUG_M15_SPD_NOSTATUS
        PV or byte [SPD_ST], 2
%endif
        stc
.x:     sbb ah, ah              ; AH = FFh if CF
        pop cx                  ; the caller's flags
        pop dx
        pop bx
%ifdef BUG_M15_SPD_NOSTI
        nop                     ; RED fixture: the caller's IF is never given back
%elifdef BUG_M15_SPD_ALWAYSTI
        sti                     ; RED fixture: interrupts are switched on whatever the caller had
%else
        test ch, 2              ; caller's IF
        jz .n
        sti
%endif
.n:     add ah, ah              ; CF back
        ret

; M15 A1 (D77 ruling 3): the chord Ctrl+Alt+keypad minus, called by INT 09h (svc.asm .key) on the FIRST make code of scan code 4Ah with both Ctrl and Alt held, interrupts off, DS = 40h.
; Toggles the speed once: the new speed is the opposite of the shadow (SPD_CUR when valid, else the speed bit of the POST copy KBC_OUT). Typematic repeats of the held key do nothing: SPD_ST bit 0
; is the key-held flag, cleared by the break code of 4Ah (svc.asm .nolk). The 8042 work is kbc_speed's, bounded to a few ms; if it cannot complete the toggle is ABANDONED (kbc_speed leaves the
; shadow alone and records SPD_ST bit 1) and the key is consumed all the same. Never touches CMOS 34h (the saved speed is Setup's alone). Clobbers AX, CX, DX.
spd_chord:
%ifndef BUG_M15_C_NOREPEAT
        PV test byte [SPD_ST], 1
        jnz .r                  ; a typematic repeat of the same press
%endif
        PV or byte [SPD_ST], 1
        PV mov al, [SPD_CUR]
        test al, 0x80
        jnz .have
        PV mov al, [KBC_OUT]    ; no speed set this boot: the speed POST read from the port
.have:  and al, 4
%ifndef M17_NO_S1REREAD         ; M16 configuration (tools/m17_changes.json): the M16 code, the toggle from the saved shadow
%ifdef ATLAS_KBC_RMW
; M17 S1 (IRON-M15-S1; D122 item 6, D126, D127): under HIMEM the line was fast while SPD_CUR said slow (HIMEM writes the output port itself), so the saved speed is a
; cache, not an oracle. On this first make (a typematic repeat returned above) and only once POST is over with a healthy 8042 (NMI_FLG = 1, POST's A20 test passed),
; the live port is read through kbc_rdout, the existing bounded window (ADh, drain, D0h, AEh; one timeout contract). Its copy replaces KBC_OUT whole and its speed bit
; replaces SPD_CUR; a saved-vs-live disagreement sets SPD_ST bit 2, which only POST clears. No answer, a refused answer, or the gate not passed: the toggle is
; abandoned, nothing is written, SPD_ST bit 1 records it (the chord's own failure policy), and no value is invented. Accepted (D127): the drain drops a keyboard
; byte that lands in its window of about 5 ms. kbc_a20 still never sends D0h at run time (BUG_KBC_RMW_RUNTIME stays a RED).
        mov dl, al              ; DL = the saved speed (the shadow, else the POST copy)
%ifndef BUG_M17_S1_NOGATE       ; RED fixture: the re-read runs whether or not POST has shown the 8042 healthy
        PV cmp byte [NMI_FLG], 1
        jne .bad
        PV cmp byte [A20_RES], 0
        jne .bad
%endif
        call kbc_rdout          ; AL = the live copy (bits 0, 6, 7 set, bit 1 clear), KBC_OUT replaced; CF = no answer, refused, or AEh not taken
        jc .bad
        and al, 4
        cmp al, dl
        je .agree
        PV or byte [SPD_ST], 4  ; the line was moved behind Atlas's back (sticky until POST)
%ifdef BUG_M17_S1_UNSTICKY
        jmp short .agr2
%endif
.agree:
%ifdef BUG_M17_S1_UNSTICKY
        PV and byte [SPD_ST], 0xFB      ; RED fixture: an agreeing read clears the disagreement bit
.agr2:
%endif
%ifdef BUG_M17_S1_STALE
        mov al, dl              ; RED fixture: the port is read, but the toggle is computed from the saved speed
%endif
        mov ah, al
        or ah, 0x80
        PV mov [SPD_CUR], ah    ; the shadow now says what the line says
%endif
%endif
        xor al, 4
        call kbc_speed
.r:     ret
%ifndef M17_NO_S1REREAD
%ifdef ATLAS_KBC_RMW
.bad:   PV or byte [SPD_ST], 2  ; the re-read did not happen or did not answer: no toggle, no write
        ret
%endif
%endif

; M15 A1 (D77 ruling 4, R2): POST applies the saved speed, CMOS 34h bit 0 (set = fast), once per boot, cold and warm alike (a warm reset puts the port back to fast, MEASURED
; tier 2). Called after the last 8042 self-test (AAh), after kbc_rdout and after the option-ROM scan (post.asm), before the A20 test, so the A20 writes after it carry the speed
; (SPD_CUR). Only when the CMOS power was kept (CMOS_ST bits 0 and 1 both clear: the standard checksum good AND 0Dh bit 7 set; D78 decision 1): 34h is outside both checksums, so after a power loss it is raw garbage; then the
; speed is FAST (the serial console drops characters at 8 MHz) and a POST line says so. kbc_speed failing (no POST copy, or the 8042 stopped taking bytes) leaves the speed as POST
; found it and says so. Never writes CMOS. Clobbers nothing (pusha / popa).
spd_apply:
        pusha
%ifdef BUG_M15_P_NOWARM
        PV cmp byte [WARM_FLG], 0
        jne .r                  ; RED fixture: a warm boot does not re-apply the saved speed
%endif
        mov bl, 4               ; the default: fast
        xor bh, bh              ; BH = 1 once the lost-power line has been printed
%ifndef BUG_M15_P_IGNLOST
%ifdef BUG_M15_P_VRTONLY
        PV test byte [CMOS_ST], 2       ; RED fixture: the valid-RAM bit alone (the A1 first cut)
%else
        PV test byte [CMOS_ST], 3       ; D78 decision 1: CMOS power counts as kept only if BOTH the RTC valid-RAM bit (bit 1) and the standard checksum (bit 0) were good
%endif
        jnz .lost
%endif
        mov al, 0x34
        call cmos_rd
%ifdef BUG_M15_P_FULLBYTE
        test al, al             ; RED fixture: the whole byte, not bit 0 (any set bit means fast)
        jz .sl
        mov al, 1
        jmp short .bit
.sl:
%endif
.bit:   and al, 1
        add al, al              ; bit 0 -> bit 2
        add al, al
        mov bl, al
        jmp short .go
.lost:  mov si, s_spdlost
        call puts
        inc bh
.go:    mov al, bl
        call kbc_speed
        jnc .ok
        mov si, s_spdfail
        call puts
        jmp short .r
.ok:    test bh, bh
        jnz .r                  ; the lost-power line already said what was applied
%ifndef BUG_M15_P_SILENTFAST
        mov si, s_spdfast       ; D78 decision 2: a line for EVERY outcome, so a silent screen can only mean "spd_apply never ran" (absence is not a pass)
        test bl, bl
        jnz .pl
%else
        test bl, bl             ; RED fixture: the A1 first cut, nothing printed for fast
        jnz .r
%endif
        mov si, s_spdslow
.pl:    call puts
.r:     popa
        ret
s_spdlost: db 'CPU speed: fast (12 MHz, default: CMOS power lost or checksum bad)', 13, 10, 0
s_spdfail: db 'CPU speed: not set (the 8042 did not take it)', 13, 10, 0
s_spdslow: db 'CPU speed: slow (8 MHz, saved in CMOS)', 13, 10, 0
s_spdfast: db 'CPU speed: fast (12 MHz, saved in CMOS)', 13, 10, 0
%endif

%ifdef ATLAS_KBC_RMW
; M13 (RD3, D67(3)): read the 8042 output port ONCE, in a controlled window, into KBC_OUT. Keyboard interface off (ADh), then the output buffer drained for a
; bounded time (a byte already on the wire when ADh was taken still lands; at POST nothing reads keys yet, so it is dropped), D0h, the answer, keyboard on (AEh).
; The copy keeps bit 2 (speed) and the other bits as read, with bit 0 (reset line) and bits 6/7 (keyboard clock/data; the M13 model reads them LOW while the interface
; is off, the PB686 measured them HIGH: D0h = EDh under ADh, M14 iron, D72 note) forced set and bit 1 (A20) clear. Out: AL = the copy, CF clear; CF set = the 8042 did not answer (KBC_OUT unchanged). Interrupts must be off. Clobbers AL, CX.
; M14: CF is also set when the answer is refused (A25, KBC_ST bit 1, KBC_OUT unchanged) and when the AEh cleanup could not be written (A27, KBC_ST bit 0;
; a good copy is still stored).
KBC_AE_TRIES equ 3             ; M14 A27: full input-buffer waits (65536 polls each) before the AEh cleanup is given up and recorded
KBC_DRAIN equ 4096              ; status polls of the drain: ~5 ms of ISA I/O at least; one keyboard byte takes ~1 ms on the wire
kbc_rdout:
        call kb_wibf
        jc .x
        mov al, 0xAD            ; keyboard interface off: no new byte can start
        out 0x64, al
        call kb_wibf
        jc .on
%ifndef BUG_KBC_NODRAIN
        mov cx, KBC_DRAIN
.d:     in al, 0x64
        test al, 1
        jz .e
        in al, 0x60             ; a byte that was already in flight when ADh was taken
.e:     loop .d
%endif
        mov al, 0xD0
        out 0x64, al
        call kb_wobf
        jc .on
        in al, 0x60
%ifndef M14_NO_G2
%ifdef BUG_A25_C1H
        push ax                 ; RED fixture (A25 guard): the literal (v & C1h) == C1h test. In the synthetic low-bits-6/7 world it refuses every
                                ; true answer: it shows why an over-constrained test is unsafe. On the measured PB686 (D0h = EDh, EDh & C1h = C1h) it
                                ; does not reject the board, so it is not evidence for the premise once attached to it (D72 note, D82 1b).
        and al, 0xC1
        cmp al, 0xC1
        pop ax
        je .ok
%else
        test al, 1              ; M14 A25 (dec 19, the second filter after the drain and the OBF wait): on a running CPU the reset line reads high, so an
        jnz .ok                 ; answer with bit 0 clear is not the output port (a stray byte): refused, KBC_OUT left as it was, KBC_ST bit 1 set.
%endif
        PV or byte [KBC_ST], 2  ; Bits 6 and 7 are NOT tested (D72: bit 0 only): their level in the ADh window is board-specific (the M13 model reads
        stc                     ; them low; the PB686 read EDh, high), and no rule may depend on either; see the BUG_A25_C1H fixture above.
        jmp short .on
.ok:
%endif
        or al, 0xC1             ; never the reset line low, never the keyboard lines held low
        and al, 0xFD            ; A20 is ORed in per call
        PV mov [KBC_OUT], al
        clc
.on:    pushf                   ; CF = the answer (or its absence); the keyboard goes back on either way
        push ax
%ifdef M14_NO_G2
        call kb_wibf            ; M13: the wait's CF was ignored and AEh written anyway (A27)
        mov al, 0xAE
        out 0x64, al
        pop ax
        POPF_I
%else
; M14 A27 (M14 brief 4.7): the cleanup is part of the result. AEh is written only into an empty input buffer, after up to KBC_AE_TRIES full waits; if the
; controller never empties it, AEh is not written (a byte into a full buffer is lost), KBC_ST bit 0 records it, and CF is set even when the D0h answer
; was good: the valid copy already in KBC_OUT is kept, but the call does not report success with the keyboard interface left off. POST prints the record
; (kbc_report); at run time the A20 call that came here fails as it would have at its own wait before D1h.
        mov ah, KBC_AE_TRIES
.aw:    call kb_wibf
        jnc .ae
        dec ah
        jnz .aw
        PV or byte [KBC_ST], 1
        pop ax
        POPF_I
        stc
        ret
.ae:    mov al, 0xAE
        out 0x64, al
        pop ax
        POPF_I
%endif
.x:     ret
%endif

; Wait until the gate reads as wanted (AL = 1 open, 0 closed) by the wraparound test; CF set if it never does. Clobbers AX, DX. IF must be 0.
a20_wait:
        push bx
        push cx
        mov bl, al
        mov cx, 0x100
.l:     call a20_test
        cmp al, bl
        je .ok
        loop .l
        stc
        jmp short .r
.ok:    clc
.r:     pop cx
        pop bx
        ret

; POST: R 4.4 gate test, 16 times open / verify / close / verify through the wraparound memory test (interrupts are still off here).
; Result in A20_RES (private block; 0 ok, 1 will not open, 2 will not close, 3 timeout) and one POST line. Leaves the gate closed if it can.
a20_post:
%ifdef COUNT_SHUT
        push ds
        push ax
        PSEGA
        mov ds, ax
        mov word [0x200], 0             ; M9d2: COUNT_SHUT counters in the private block
        mov word [0x202], 0
        pop ax
        pop ds
%endif
        push si
        mov si, 16
.l:     mov al, 2
        call kbc_a20
        jc .to
        mov al, 1
        call a20_wait
        mov bl, 1
        jc .res
        xor al, al
        call kbc_a20
        jc .to
        xor al, al
        call a20_wait
        mov bl, 2
        jc .res
        dec si
        jnz .l
        xor bl, bl
        jmp short .res
.to:    mov bl, 3
.res:   mov ax, 0x40
        mov ds, ax
        PV mov [A20_RES], bl
        mov si, s_a20ok
        test bl, bl
        jz .p
        mov si, s_a20no
        cmp bl, 1
        je .p
        mov si, s_a20st
        cmp bl, 2
        je .p
        mov si, s_a20to
.p:     mov ax, cs
        mov ds, ax
        call post_say           ; B3: A20-NO / A20-ST / A20-TO are table conditions (non-fatal); the OK text is not
        pop si
        ret
a20_final:                      ; end of POST, before INT 19h: DOS expects the gate closed (R 4)
%ifdef BUG_A20_LEFT_ON
        mov al, 2
%else
        xor al, al
%endif
%ifndef M15_NO_PMCLN
        call kbc_a20            ; M15 PMCLN (contract section 8 (3)): a close the 8042 did not take is one non-fatal POST line (A20-TO: checkpoint, COM1 line, text)
        jnc .r
        mov si, s_a20to
        call post_say
.r:     ret
%else
        jmp kbc_a20
%endif

sysflag_report:                 ; M9c2: one line on screen and COM1 from the record the probe's resume left in the private block (SYSF_REC)
        push ds
        mov ax, 0x40
        mov ds, ax
        PV mov al, [SYSF_REC]
        pop ds
        mov si, s_sfheld
        cmp al, 1
        je .p
        mov si, s_sfnot
        cmp al, 2
        jne .n
.p:     call puts
.n:     ret
%ifdef ATLAS_KBC_RMW
%ifndef M14_NO_G2
; M14 (A25 C4.2, dec 20; A27): one line when the POST read of the 8042 output port went wrong. Nothing is retried here. DS = CS on entry. Clobbers AX, SI.
kbc_report:
        push ds
        xor ax, ax
        mov ds, ax
        PV mov al, [KBC_OUT]
        PV mov ah, [KBC_ST]
        pop ds
        test al, 1
        jnz .ae
        mov si, s_kbcno         ; no copy: A20 calls will read the port themselves, each in the same window
        test ah, 2
        jz .p1
        mov si, s_kbcbad
.p1:    call puts
.ae:    test ah, 1
        jz .r
        mov si, s_kbcae
        call puts
.r:     ret
%ifdef M15_NO_UXP
s_kbcno:  db '8042 output port: no answer to D0h at POST; A20 changes will read it each time', 13, 10, 0
%else
s_kbcno:  db '8042 output port: no answer to D0h; A20 will read it each time', 13, 10, 0
%endif
%ifdef M15_NO_UXP
s_kbcbad: db '8042 output port: D0h answer refused (reset line read low); A20 changes will read it each time', 13, 10, 0
%else
s_kbcbad: db '8042 output port: D0h answer refused; A20 will read it each time', 13, 10, 0
%endif
%ifdef M15_NO_UXP
s_kbcae:  db '8042: the keyboard interface did not take its enable command after the output-port read', 13, 10, 0
%else
s_kbcae:  db '8042: enable command not taken after the output-port read', 13, 10, 0
%endif
%endif
%endif
%ifdef M18_NO_KBCW             ; M18 D228 item 11 (final strings pass): "keyboard controller" in the lines a healthy POST prints; M18_NO_KBCW keeps the M17 "8042"
s_sfheld: db '8042 system flag: held', 13, 10, 0
%else
s_sfheld: db 'Keyboard controller system flag: held', 13, 10, 0
%endif
%ifdef M15_NO_UXP2             ; M15 UXP2 UX-P-02 (D98): "warm resumes" is bench vocabulary
s_sfnot:  db '8042 system flag: NOT held (warm resumes for DOS programs will cold-boot)', 13, 10, 0
%else
s_sfnot:  db '8042 system flag: NOT held (286 programs that reset the CPU will reboot)', 13, 10, 0
%endif
%ifdef M15_NO_UXP
s_a20ok: db 'A20 gate: 8042 ok, 16 open/close cycles verified, closed', 13, 10, 0
%elifdef M18_NO_KBCW
s_a20ok: db 'A20 gate: 8042 ok, 16 cycles verified, closed', 13, 10, 0
%else
s_a20ok: db 'A20 gate: keyboard controller ok, 16 cycles verified, closed', 13, 10, 0      ; M18 D228 item 11
%endif
s_a20no: db 'A20 gate: WILL NOT OPEN through the 8042', 13, 10, 0
s_a20st: db 'A20 gate: STUCK OPEN, ignores the 8042 close command', 13, 10, 0
s_a20to: db 'A20 gate: 8042 timeout', 13, 10, 0

; ---- INT 15h AX=2400h disable, 2401h enable, 2402h status (AL = 0 / 1), 2403h methods (BX bit 0 = 8042; bit 1 = port 92h, no board has it).
; AH = 0 / CF clear ok; AH = 01 (controller did not answer, or the gate did not follow) / 86h (other function), CF set. IRET: caller's IF back.
a20api:
        push bp
        mov bp, sp
        push bx
        push cx
        push dx
        and word [bp + 6], 0xFFFE
        cmp al, 3
        je .s3
        cmp al, 2
        je .s2
        cmp al, 1
        ja .bad
        shl al, 1
        mov bl, al              ; 0 or 2
        call kbc_a20
        jc .err
        mov al, bl
        shr al, 1
        call a20_wait
        jc .err
        xor ax, ax
        jmp short .ret
.s2:    call a20_test
        xor ah, ah
        jmp short .ret
.s3:    mov word [bp - 2], 1
        xor ax, ax
        jmp short .ret
.err:   mov ah, 1
        jmp short .fail
.bad:   mov ah, 0x86
.fail:  or word [bp + 6], 1
.ret:   pop dx
        pop cx
        pop bx
        pop bp
        iret

; M14 (E1) build switch: M14_E1_FIX defaults to 1 (nmi_report below is in). -DM14_E1_FIX=0 builds the M13 NMI handler (image M14-E1OFF).
%ifndef M14_E1_FIX
%define M14_E1_FIX 1
%endif
; M15 (B3, D77/D78: report-only IOCHK / parity fault localisation): M15_B3 is a board that enables NMI fault localisation (today the PB686) with the M14 E1 report in and
; not -DM15_NO_B3 (the fallback image without the group). The 86box-neat image does not enable it, so it assembles exactly as in M14 whatever the switches are; with
; -DM15_NO_B3 the pb686 image is the M14 one. (Reworded 2026-10-19, M16 K0a: the board test below becomes the capability flag ATLAS_NMI_LOCALISE.)
%ifdef ATLAS_NMI_LOCALISE
%ifndef M15_NO_B3
%if M14_E1_FIX
%define M15_B3
%endif
%endif
%endif
; ---- NMI (R 26). nmi_rest: after a CMOS access, NMI back on (index 0Dh, bit 7 clear) once POST is over; during POST, and on the
; 87h/89h paths, it stays masked. Preserves all registers and flags.
nmi_rest:
%ifdef BUG_NMI_STAY_MASKED
        ret
%endif
        pushf
        push ax
        push ds
        xor ax, ax
        mov ds, ax
        PV cmp byte [NMI_FLG], 1
        jne .x
        mov al, 0x0D
        out 0x70, al
.x:     pop ds
        pop ax
        POPF_I
        ret
nmi_enable:                     ; last act of POST: NMI on, I/O channel check on (RAM parity stays off until RAM is initialised: open item)
        mov ax, 0x40
        mov ds, ax
        PV mov byte [NMI_FLG], 1
        in al, 0x61
        or al, 0x0C             ; clear both latches
        out 0x61, al
        and al, 0xF7            ; I/O channel check enabled
%ifndef BUG_B2_NOOPT
        mov ah, al              ; B2: RAM parity check (bit 2) only when Setup says On (CMOS 3Dh bit 7, default Off) AND the last cold boot filled and tested all memory without a fault (MT_SAFE).
        mov al, 0xBD            ; The option is read with NMI still masked (index bit 7 set): nmi_rest would unmask it before the 61h writes are done.
%ifndef M19_NO_CMOSIF
        pushf                   ; issue 12: as cmos_rd
        cli
%endif
        out 0x70, al
        jmp short $+2
        in al, 0x71
%ifndef M19_NO_CMOSIF
        POPF_I
%endif
        test al, 0x80
        jz .nopar
%ifndef BUG_B2_NOVERDICT
        PV cmp byte [MT_SAFE], 1
        jne .nopar
%endif
        and ah, 0xFB            ; parity check enabled: a bad bit now stops the machine with a message instead of corrupting data (nmi_int says which: parity or I/O channel)
.nopar: mov al, ah
%endif
%ifdef BUG_B2_NOOPT
        and al, 0xFB            ; RED fixture: parity armed whatever the option says
%endif
        out 0x61, al
        mov al, 0x0D
        out 0x70, al
        ret
%ifndef M17_NO_POSTBEEP
; M17 B2-16 (D151, D154-1 section B): one short beep at the end of a successful POST. Called once, at the INT 19h hand-off (after the last POST line and any keyboard-prompt beep, before
; nmi_enable), cold and warm; a halted POST never gets here. CMOS 3Bh bit 1 = 1 turns it off (existing CMOS, 3Bh = 01h or 00h, beeps). 896 Hz (PIT count 0533h, the divisor c1_beep uses) for
; PB_TICKS BDA ticks (about 250 ms), ended by the tick moving that far; 65,536 passes with the tick unmoved (IRQ 0 dead) end it too (the M17 B1-11 pattern). Every 61h write keeps
; bits 2 and 3 set as POST has them until nmi_enable, so the beep never enables a check and reads nothing back that matters. Preserves all registers; leaves the speaker off.
PB_TICKS equ 5
%ifdef BUG_M17_BEEP_SHORT
%define PB_N 1                  ; RED fixture: one tick, not five
%else
%define PB_N PB_TICKS
%endif
post_beep:
        push ax
        push bx
        push cx
        push dx
        push di
        push ds
%ifndef BUG_M17_BEEP_ALWAYS     ; RED fixture: the CMOS bit is ignored
        mov al, 0x3B
        call cmos_rd
        test al, 2
        jnz .x
%endif
        mov ax, 0x40
        mov ds, ax
        mov al, 0xB6
        out 0x43, al
        mov al, 0x33
        out 0x42, al
        mov al, 0x05
        out 0x42, al
        in al, 0x61
        or al, 0x0C
        mov dl, al              ; the value to come back to: checks as POST has them, speaker bits clear
        or al, 3
        out 0x61, al
        mov di, [0x6C]
        mov bx, di
        xor cx, cx
.w:     mov ax, [0x6C]
        cmp ax, di
        je .st
        mov di, ax
        xor cx, cx
        sub ax, bx
        cmp ax, PB_N
        jae .e
        jmp short .w
.st:
%ifdef BUG_M17_BEEP_NOBOUND
        jmp short .w            ; RED fixture: a dead IRQ 0 holds the speaker on for ever
%else
        loop .w
%endif
.e:     mov al, dl
%ifdef BUG_M17_BEEP_ENABLE
        and al, 0xF0            ; RED fixture: the restore clears the check enables
%else
        and al, 0xFC
%endif
%ifndef BUG_M17_BEEP_NORESTORE  ; RED fixture: the speaker is left on
        out 0x61, al
%endif
.x:     pop ds
        pop di
        pop dx
        pop cx
        pop bx
        pop ax
        ret
%endif
; INT 02h. No parity / I/O channel latch in port 61h = not ours (the IRQ13 path calls us as the AT does): return.
nmi_int:
        push ax
        in al, 0x61
%ifndef BUG_NMI_NO_TEST
        test al, 0xC0
        jz .r
%endif
        mov ah, al
        or al, 0x0C             ; disable both checks, drops the latches: no second NMI while we print
        out 0x61, al
%if M14_E1_FIX
        call nmi_report         ; M14 (E1): the detail line, on screen and on COM1, before the condition text
%endif
%ifdef BUG_M15_B3_CONTINUE
        jmp .r                  ; RED fixture (M15 B3): the report and then CONTINUE (D77: the halt stays; the continue option is a Setup item after E1 is understood)
%endif
        push bx
        push si
        push ds
        mov bl, ah
        mov ax, cs
        mov ds, ax
        test bl, 0x80
        jz .n1
        test bl, 0x40
        jz .p1
        mov si, s_nmiio         ; both latched: the I/O channel text as plain text first, then the parity condition (which halts)
        call puts
.p1:    mov si, s_nmipar
        call post_say           ; B3: NMI-PA, fatal: checkpoint FAh, text, beeps (never returns)
.n1:    test bl, 0x40
        jz .h
        mov si, s_nmiio
        call post_say           ; B3: NMI-IO, fatal
.h:     cli
        hlt
        jmp .h
.r:     pop ax
        iret
%ifdef M15_NO_UXP
s_nmipar: db 13, 10, 'Parity error - RAM parity check, address not available - system halted', 13, 10, 0
%else
s_nmipar: db 13, 10, 'Parity error in RAM - system halted. Power off and check the RAM.', 13, 10, 0
%endif
%ifdef M15_NO_UXP
s_nmiio:  db 13, 10, 'I/O channel check - an adapter card signalled IOCHK - system halted', 13, 10, 0
%else
s_nmiio:  db 13, 10, 'I/O channel check (IOCHK) - system halted. Power off; check cards and RAM.', 13, 10, 0
%endif
%if M14_E1_FIX
; M14 (E1, docs/M14-E1.md). On iron (M13, 2026-10-11) an IOCHK NMI at run time halted the PB686 with nothing on COM1: the POST mirror is off once POST
; is over, so the bench host saw ten minutes of silence, and the screen said nothing about where the machine was or whether the line was still held.
; nmi_report runs before the condition text and writes ONE line, to the screen and to COM1:  "NMI: 61h=xx re-armed=yy at ssss:oooo tick hhhhllll"
;   xx  port 61h as the NMI found it (bit 7 parity latch, bit 6 I/O channel check latch)
;   yy  port 61h read about 10 us after I/O channel check is enabled again with both latches clear (RAM parity stays off): bit 6 set = the IOCHK
;       line is still held (a card holding it); clear = it was one event (for example a parity error on one read). Both checks are off again after.
;   ssss:oooo  the instruction the NMI interrupted (from the NMI frame), and the BDA tick count (40:6C) at that moment.
; For COM1 the mirror is switched back on here, at the rate Setup gives it (CMOS 3Ch, read with NMI still masked; 5 = mirror off, then screen only),
; and the UART is set to that rate, 8N1, because a program may have changed it; the condition's own POSTERR line follows through post_say. The halt
; policy is unchanged (class F: FAh / FBh, beeps, halt). Every wait is bounded (ser_tx). In: AH = 61h on entry. Keeps every register.
; Stack on entry: return address, the AX nmi_int pushed, then the NMI frame (IP, CS, FLAGS).
nmi_report:
        push bp
        mov bp, sp
        pusha
        push ds
        mov bl, ah              ; BL = 61h on entry
%ifdef M15_B3
        PV mov byte [B3_M70], 0 ; M15 B3: 70h as this routine leaves it (set below when the mirror-rate read masks NMI)
%endif
        in al, 0x61
        and al, 0xF7            ; I/O channel check on for a moment, parity check still off, latches were cleared by nmi_int
        out 0x61, al
        mov cx, 10
.dl:    in al, 0x61             ; about 1 us per ISA read
        loop .dl
        mov bh, al              ; BH = 61h with the check re-armed
        or al, 0x0C
        out 0x61, al            ; both checks off again: the latch drops
        mov ax, 0x40
        mov ds, ax
        mov dx, [0]             ; COM1 base (0 = none: screen only)
        test dx, dx
        jz .txt
        mov al, 0xBC            ; CMOS 3Ch, the mirror rate; index bit 7 keeps NMI masked
        out 0x70, al
%ifdef M15_B3
        PV mov byte [B3_M70], 1 ; 70h now holds BCh (NMI masked, index 3Ch) whatever the rate says
%endif
        jmp short $+2
        in al, 0x71
%ifdef RATE_MASK
%ifndef BUG_RATE_NOMASK_NMI     ; RED fixture: the same here
        and al, 0x07            ; 0.96: bits 7-5 are disk settings (priv.inc). 0.95 took a disk type set by hand for a wrong rate: 9600, and never off
%endif
%endif
        cmp al, 5
        je .txt                 ; mirror off in Setup: screen only
        jb .rt
        xor al, al              ; not a valid rate (blank NVR): 9600, as ser_init
.rt:    xor ah, ah
        mov si, ax
        shl si, 1
        mov cx, [cs:si + ser_div]
        add dx, 3
        mov al, 0x80            ; LCR: divisor latch
        out dx, al
        sub dx, 3
        mov al, cl
        out dx, al
        inc dx
        mov al, ch
        out dx, al
        add dx, 2
        mov al, 3               ; LCR: 8N1, divisor latch off
        out dx, al
        PV mov byte [SER_MIR], 1        ; post_mirror sends again (POST scratch: nothing else uses it after POST)
.txt:   push cs
        pop ds
        mov si, s_nr1
        call puts
        mov al, bl
        call print_hex
        mov si, s_nr2
        call puts
        mov al, bh
        call print_hex
        mov si, s_nr3
        call puts
        mov ax, [ss:bp + 8]     ; CS of the interrupted code
        call print_hex_w
        mov al, ':'
        call putc
        mov ax, [ss:bp + 6]     ; IP
        call print_hex_w
        mov si, s_nr4
        call puts
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x6E]
        mov cx, [0x6C]
        push cs
        pop ds
        call print_hex_w
        mov ax, cx
        call print_hex_w
%ifdef M15_B3
        call nmi_scan           ; M15 (B3): the second line, report-only (BL = 61h as found, BH = re-armed; DS = CS)
%endif
        pop ds
        popa
        pop bp
        ret
s_nr1:  db 13, 10, 'NMI: 61h=', 0
s_nr2:  db ' re-armed=', 0
s_nr3:  db ' at ', 0
s_nr4:  db ' tick ', 0
%ifdef M15_B3
; ---- M15 (B3, D77 / D78: REPORT-ONLY; the halt of M14 is unchanged). docs/M15-B3-B5.md. nmi_report ends with a SECOND line that says which latch fired and, by reading memory, in
; which 64 KB block the fault sits (the behaviour the IBM AT NMI handler and Phoenix showed: a message and the segment of the fault; own code, D2):
;     NMI: IOCHK, scan at 0x1000:0000 (block 1) +0400h        block < 16: segment:0000; a 1 KB sub-block offset when a second read of the block set the latch again
;     NMI: PARITY+IOCHK, scan at 0x100000 (block 16)           block >= 16 (extended memory): the physical address, 24 bits
;     NMI: PARITY, scan not localised                          no block set a latch (an intermittent fault; the IBM handler printed question marks)
;     NMI: IOCHK, scan not localised (line held)               a latch is set again as soon as the checks are enabled: a card holds the line, nothing to find by reading
;     NMI: IOCHK, scan not localised (87h AH=02 at block 17)   the extended read was refused by INT 15h 87h (AH = 02 or 03): the scan stops, nothing hangs
; HOW: NMI masked at port 70h bit 7 for the whole scan; before every read the latches are cleared and both checks enabled (61h bits 2 and 3 set, then clear: the re-arm
; nmi_report does); after it the latches are read (61h bits 7 and 6). Conventional memory: 10 blocks of 64 KB (0 to 9FFFFh, the private block included), read in place with
; REP LODSW; on a hit, up to 64 reads of 1 KB narrow it. Extended memory: up to the size Atlas holds (CMOS 30h / 31h, the value INT 15h AH=88h returns), at most B3_XMAX blocks,
; through the existing INT 15h 87h routine (bm87) in 256-byte pieces into a scratch area of the private block (AH = 01 is its "a latch was set during the move"). NO memory under test
; is written. What the scan does write: the private block 200h-33Fh (the 87h table and its 256-byte destination), the BDA words 40:67 and 40:69 and CMOS 0Fh (the shutdown byte, 09h and
; cleared again) which every 87h call uses to come back, the IVT word 0:0 for two instructions (a20_test), the stack. No other CMOS byte is touched except two reads (30h, 31h).
; At the end 61h bits 2 and 3 are set again (both checks off, as nmi_report left them), the speaker bits are as found, NMI_FLG has its value back and port 70h is BCh (what
; nmi_report left when it read the mirror rate) or 0Dh (it did not touch 70h). The total is bounded: 10 + 64 conventional reads, at most B3_XMAX * 256 + 4 extended 87h calls.
B3_TBL  equ 0x200               ; private block, zone 200h-3FFh (zero, reserved; NOT in priv.inc: the parser there lists the runtime fields only): the 30h-byte 87h table
B3_NMIF equ 0x230               ; NMI_FLG as found (87h's return unmasks NMI when it is 1: it is held at 0 for the scan)
B3_M70  equ 0x231               ; 1 = nmi_report left port 70h at BCh
B3_SPK  equ 0x232               ; port 61h bits 1:0 (speaker) as found
B3_NB   equ 0x234               ; word: extended blocks to read
B3_BUF  equ 0x240               ; 256-byte destination of the 87h pieces (to 33Fh)
B3_CONV equ 10                  ; conventional 64 KB blocks (0 to 9FFFFh)
B3_XMAX equ 240                 ; extended blocks at most: 15 MB, the INT 15h 88h limit (CMOS 30h/31h cannot say more)
%ifdef M19_BASEMEM
%ifndef M19_NO_SCANTOP         ; tools/m19_changes.json: the conventional blocks end at the top of base memory POST found, not at 640 KB
%define B3_TOP
%endif
%endif
%ifndef BUG_M15_B3_NOCAP
%define B3_CAP 1
%endif
b3_arm:                         ; both latches cleared (checks off) and both checks on again; AL clobbered
        PV mov al, [B3_SPK]
        or al, 0x0C
        out 0x61, al
        PV mov al, [B3_SPK]
        out 0x61, al
        ret
nmi_scan:
        mov si, s_ns1
        call puts
        mov al, bl
        mov cl, 6
        shr al, cl
        and al, 3
        mov si, s_nsi
        cmp al, 1
        je .nm
        mov si, s_nsp
        cmp al, 2
        je .nm
        mov si, s_nspi
        cmp al, 3
        je .nm
        mov si, s_nsn
.nm:
%ifdef BUG_M15_B3_SWAP
        mov si, s_nsp           ; RED fixture: always says PARITY
%endif
        call puts
        mov si, s_ns2
        call puts
        in al, 0x61
        and al, 3
        PV mov [B3_SPK], al
%ifndef BUG_M15_B3_NOMASK
        mov al, 0x8D            ; NMI masked (bit 7) for the whole scan; the index is the idle one
        out 0x70, al
%endif
        PV mov al, [NMI_FLG]
        PV mov [B3_NMIF], al
        PV mov byte [NMI_FLG], 0        ; the 87h return must not unmask NMI (at.asm .s9)
%ifndef BUG_M15_B3_NOARM
        call b3_arm
%endif
        mov cx, 10
.hd:    in al, 0x61             ; about 10 us with the checks enabled and nothing read: a latch now means the line is held
        loop .hd
%ifndef BUG_M15_B3_NOHELD
        test al, 0xC0
        jz .c0
        mov si, s_nsh
        call puts
        jmp .done
%endif
.c0:
%ifdef B3_TOP
        PSEGA                   ; v0.95: the block is the last KB of base memory, so its segment says how many 64 KB blocks there are
        mov dx, ax
        shr dx, 12
        inc dx                  ; DX = 4 (256 KB) to 10 (640 KB); b3_arm keeps it
        cmp dx, B3_CONV
        jbe .cn
        mov dx, B3_CONV         ; the zero block in ROM (the home was written over): all of 0-9FFFFh, as before v0.95
.cn:
%endif
        xor bx, bx              ; ---- conventional memory: BX = block
.cb:
%ifndef BUG_M15_B3_NOARM
        call b3_arm
%endif
        mov ax, bx
        mov cl, 12
        shl ax, cl
        mov ds, ax
        xor si, si
        mov cx, 0x8000
        cld
%ifdef BUG_M15_B3_WRITES
        mov es, ax
        xor di, di
        rep movsw               ; RED fixture: the scan "reads" by copying the block onto itself, i.e. it writes memory
%else
        rep lodsw
%endif
        push cs
        pop ds
        in al, 0x61
        test al, 0xC0
        jnz .cf
        inc bx
%ifdef B3_TOP
        cmp bx, dx              ; no reads above the top: nothing answers there, and the PB686's RAM card raises IOCHK on such a read
%else
        cmp bx, B3_CONV
%endif
        jb .cb
        jmp .ext
.cf:    xor di, di              ; a hit in block BX: narrow it, 64 reads of 1 KB
.sb:
%ifndef BUG_M15_B3_NOARM
        call b3_arm
%endif
        mov ax, bx
        mov cl, 12
        shl ax, cl
        mov ds, ax
        mov si, di
        mov cl, 10
        shl si, cl
        mov cx, 512
        rep lodsw
        push cs
        pop ds
        in al, 0x61
        test al, 0xC0
        jnz .fs
        inc di
        cmp di, 64
        jb .sb
        mov dx, 0xFFFF          ; the second read did not repeat it: the block only
        jmp .found
.fs:    mov dx, di
        mov cl, 10
        shl dx, cl
        jmp .found
.ext:   mov al, 0xB0            ; ---- extended memory: CMOS 30h / 31h (index bit 7 keeps NMI masked)
        out 0x70, al
        jmp short $+2
        in al, 0x71
        mov cl, al
        mov al, 0xB1
        out 0x70, al
        jmp short $+2
        in al, 0x71
        mov ch, al
        mov ax, cx              ; KB
        shr ax, 6
        test cl, 0x3F
        jz .nr
        inc ax
.nr:
%ifdef B3_CAP
        cmp ax, B3_XMAX
        jbe .nc
        mov ax, B3_XMAX
.nc:
%endif
        test ax, ax
        jz .none
        PV mov [B3_NB], ax
        PSEGA
        mov es, ax
%ifdef M19_BASEMEM
        mov dx, ax              ; the physical address of B3_BUF in the block found
        shl dx, 4
        shr ax, 12
        add dx, B3_BUF          ; no carry: the block's address ends in FC00h, the zero block's is far below that
        mov bl, al
%endif
        mov di, B3_TBL          ; the 87h table: zero, then the two data descriptors (limit 255, present data segment); the source base is set per piece
        mov cx, 24
        xor ax, ax
        rep stosw
        mov word [es:B3_TBL + 0x10], 0xFF
        mov byte [es:B3_TBL + 0x15], 0x93
        mov word [es:B3_TBL + 0x18], 0xFF
%ifdef M19_BASEMEM
%ifndef BUG_M19_SCANPHYS       ; RED fixture: the pieces go to the block's old fixed address whatever the memory size
        mov [es:B3_TBL + 0x1A], dx
        mov [es:B3_TBL + 0x1C], bl
%else
        mov word [es:B3_TBL + 0x1A], (PRIV_PHYS + B3_BUF) & 0xFFFF
        mov byte [es:B3_TBL + 0x1C], (PRIV_PHYS + B3_BUF) >> 16
%endif
%else
        mov word [es:B3_TBL + 0x1A], (PRIV_PHYS + B3_BUF) & 0xFFFF
        mov byte [es:B3_TBL + 0x1C], (PRIV_PHYS + B3_BUF) >> 16
%endif
        mov byte [es:B3_TBL + 0x1D], 0x93
        mov bx, 16              ; BX = block (physical address = BX * 10000h), DI = piece
.xb:    xor di, di
.xc:
%ifndef BUG_M15_B3_NOARM
        call b3_arm
%endif
        mov ax, di
        mov ah, al              ; piece * 256: the low word of the source base
        xor al, al
        mov [es:B3_TBL + 0x12], ax
        mov [es:B3_TBL + 0x14], bl
        mov si, B3_TBL
        mov cx, 128
        mov ah, 0x87
        pushf
        push cs
        call bm87               ; ES:SI = table, CX = words: AH = 0 done, 1 a latch was set during the move, 2 / 3 refused; registers kept
        test ah, ah
        jz .xn
        cmp ah, 1
        je .xh
        push ax                 ; refused (bad descriptor, A20 would not open): not localised, and the scan stops
        mov si, s_nsr1
        call puts
        pop ax
        mov al, ah
        call print_hex
        mov si, s_nsr2
        call puts
        mov ax, bx
        call b3_dec
        mov si, s_nsr3
        call puts
        jmp .done
.xn:    inc di
        cmp di, 256
        jb .xc
        inc bx
        PV mov ax, [B3_NB]
        add ax, 16
        cmp bx, ax
        jb .xb
.none:
%ifdef BUG_M15_B3_CLAIM
        xor bx, bx
        mov dx, 0xFFFF
        jmp .found              ; RED fixture: names block 0 although no read set a latch
%endif
        mov si, s_nsx
        call puts
        jmp .done
.xh:    mov dx, di              ; piece * 256, rounded down to 1 KB
        mov cl, 8
        shl dx, cl
        and dx, 0xFC00
.found: mov si, s_nsat          ; BX = block, DX = offset in the block (FFFFh = not narrowed)
        call puts
        cmp bx, 16
        jae .hi
        mov ax, bx
        mov cl, 12
        shl ax, cl
        call print_hex_w
        mov si, s_nsc0
        jmp short .pc
.hi:    mov al, bl
        call print_hex
        mov si, s_nsc1
.pc:    call puts
        mov ax, bx
        call b3_dec
        mov al, ')'
        call putc
        cmp dx, 0xFFFF
        je .done
        mov al, ' '
        call putc
        mov al, '+'
        call putc
        mov ax, dx
        call print_hex_w
        mov al, 'h'
        call putc
.done:  PV mov al, [B3_NMIF]    ; everything as nmi_report left it
        PV mov [NMI_FLG], al
%ifndef BUG_M15_B3_NORESTORE
        PV mov al, [B3_SPK]
        or al, 0x0C
        out 0x61, al
%endif
        mov al, 0xBC
        PV cmp byte [B3_M70], 0
        jne .m
        mov al, 0x0D
.m:     out 0x70, al
        ret
b3_dec:                         ; AX in decimal; BX, DX kept
        push bx
        push dx
        call print_dec
        pop dx
        pop bx
        ret
s_ns1:  db 13, 10, 'NMI: ', 0
s_nsi:  db 'IOCHK', 0
s_nsp:  db 'PARITY', 0
s_nspi: db 'PARITY+IOCHK', 0
s_nsn:  db 'no latch', 0
s_ns2:  db ', scan ', 0
s_nsat: db 'at 0x', 0
s_nsc0: db ':0000 (block ', 0
s_nsc1: db '0000 (block ', 0
s_nsx:  db 'not localised', 0
s_nsh:  db 'not localised (line held)', 0
s_nsr1: db 'not localised (87h AH=', 0
s_nsr2: db ' at block ', 0
s_nsr3: db ')', 0
%endif
%endif

; ---- 80287 (R 25). Probe, M9g order (behaviour notes in kb/bios-anatomy/inspiration-287.md; switch: define NO_G_287 for the M9b probe): interrupts off and IRQ13 masked on the
; slave 8259 for the whole probe; OUT F1h (the 287 reset, data irrelevant) and a delay, OUT F0h (clear BUSY); FNINIT; a settle delay; the CONTROL word first (FNSTCW, must read
; x03Fh under mask 103Fh), a short delay, the STATUS word last (FNSTSW, exception bits must be 0). Both words are pre-set to 55AAh so a missing chip fails. No WAIT is used
; (it would hang with no 287 in the socket). Result FPU_FLG (private block), INT 11h bit 1 (equip_fix): identical to the M9b probe.
%ifndef M15_NO_A4W
; M15 A4W (D80): the four settle delays (A4 table docs/M15-A4-WAIT-TABLE-2026-10-13.md rows W20-W23) are PIT minimums, never shorter than their 8 MHz LOOP duration in
; that table (256 us, 256 us, 32 us, 32 us), whatever the CPU clock. A4W_U(us) = PIT channel 0 count units for at least `us`: POST programs channel 0 mode 3 (36h), whose
; count drops by 2 per 1.193182 MHz clock, so units = 2 x (clocks rounded up + 1 for the clock edge the first latch may straddle). Any other mode counts no faster, so
; the wait can only be longer.
%ifdef BUG_M15_A4W_SHORT
%define A4W_U(us) 2             ; RED (A4-R1): one PIT clock, whatever the table says
%else
%ifdef M19_NO_A4WHI
%define A4W_U(us) (2 * (((us) * 1193182 + 999999) / 1000000 + 1))
%else                           ; v0.95: + 257. A PB686 returns the high byte of the count twice (pitlab, 2026-12-29), so the count read there moves in steps of 257 and the first
%define A4W_U(us) (2 * (((us) * 1193182 + 999999) / 1000000 + 1) + 257)  ; step can come at once: "at least 32 us" could end after almost nothing. 0.1 ms more a wait
%endif
%endif
%endif
fpu_init:
        push ds
        push bp
        sub sp, 4
        mov bp, sp
        mov ax, 0x40
        mov ds, ax
%ifndef NO_G_287
        pushf
        cli
        xor al, al
        out 0xF1, al            ; reset the coprocessor (a write to F1h does it, whatever the data) ...
%ifndef M15_NO_A4W
        mov ax, A4W_U(256)      ; ... and let it leave reset: at least 256 us (A4 table W20), cap 256 passes
        mov cx, 0x100
        call fpu_wt
%ifndef BUG_M15_A4W_NOAL0
        xor al, al
%endif
%else
        mov cx, 0x100
.rd:    loop .rd                ; ... and let it leave reset
%endif
        out 0xF0, al            ; clear a latched BUSY / error
        in al, 0xA1
        mov dl, al              ; the slave mask as it was: restored below
        or al, 0x20
        out 0xA1, al            ; IRQ13 masked during the probe
        mov word [bp], 0x55AA
        mov word [bp + 2], 0x55AA
        fninit
%ifndef M15_NO_A4W
        mov ax, A4W_U(256)      ; settle (W21): at least 256 us; FNINIT runs asynchronously and a status read too soon can lock the bus (PB686, 2026-10-07)
        mov cx, 0x100
        call fpu_wt
%else
        mov cx, 0x100
.d:     loop .d                 ; settle: FNINIT runs asynchronously and a status read too soon can lock the bus (PB686, 2026-10-07)
%endif
        fnstcw [bp + 2]         ; the control word first ...
%ifndef M15_NO_A4W
        mov ax, A4W_U(32)       ; W22: at least 32 us
        mov cx, 0x20
        call fpu_wt
%else
        mov cx, 0x20
.d2:    loop .d2
%endif
fpu_chk:
        mov ax, [bp + 2]
        and ax, 0x103F
        cmp ax, 0x003F
        jne .no
        fnstsw [bp]             ; ... the status word last
%ifndef M15_NO_A4W
        mov ax, A4W_U(32)       ; W23: at least 32 us
        mov cx, 0x20
        call fpu_wt
%else
        mov cx, 0x20
.d3:    loop .d3
%endif
        cmp byte [bp], 0
        jne .no
        PV mov byte [FPU_FLG], 1
        xor al, al
        out 0xF0, al
.no:    mov al, dl
        out 0xA1, al            ; slave mask restored (fpu_unmask opens IRQ13 later, only with a 287)
        POPF_I
%else
        fninit
        mov cx, 0x100
.d:     loop .d                 ; let the 287 finish
        mov word [bp], 0x55AA
        fnstsw [bp]
fpu_chk:
        cmp byte [bp], 0
        jne .no
        fnstcw [bp + 2]
        mov ax, [bp + 2]
        and ax, 0x103F
        cmp ax, 0x003F
        jne .no
        PV mov byte [FPU_FLG], 1
        xor al, al
        out 0xF0, al            ; clear a latched BUSY / error (port F1h, the 287 reset, is left alone)
.no:
%endif
        add sp, 4
        pop bp
        pop ds
        ret
%ifndef M15_NO_A4W
; fpu_wt: fpu_init's settle wait (A4W), nothing else calls it. AX = minimum in PIT channel 0 count units (A4W_U), CX = pass cap = the LOOP count the wait had before
; A4W. Ends when the latched count has dropped by AX since entry, or after CX passes: each pass makes three port accesses and a call, so CX passes are never shorter
; than the CX-pass LOOP they replace, and a dead timer still ends (A4-R2). The count runs down; the 16-bit difference is right across a reload (a period is 27.46 ms).
; The latch is m3a_pit_read's (43h = 00h: a counter latch, not a mode write; port 61h is not touched). Clobbers AX, CX.
fpu_wt:
        push bx
        push di
        xchg bx, ax
%ifdef BUG_M15_A4W_SMALLCAP
        shr cx, 3               ; RED (A4-R2): a cap shorter than today's loop
%endif
        call m3a_pit_read
        xchg di, ax             ; DI = the count at entry
.w:     call m3a_pit_read
        sub ax, di
        neg ax                  ; AX = units elapsed
        cmp ax, bx
        jae .x
%ifdef BUG_M15_A4W_NOCAP
        jmp short .w            ; RED (A4-R2): no cap, a dead timer hangs POST
%else
        loop .w
%endif
.x:     pop di
        pop bx
        ret
%endif
%ifndef M17_NO_IRQ2CASCADE
fpu_unmask:                     ; M17 B1-04 (T-04, D145): the slave lines POST opens: IRQ9 always (the INT 71h redirect to INT 0Ah, the AT's IRQ2 pin), IRQ13 only with a 287
        push ds                 ; (the cascade IRQ2 on the master is POST_END_MASKS's, 287 or not; the other slave lines stay masked until their claimant opens them)
        push ax
        mov ax, 0x40
        mov ds, ax
        in al, 0xA1
        and al, 0xFD
        PV cmp byte [FPU_FLG], 0
        je .w
        and al, 0xDF
.w:     out 0xA1, al
        pop ax
        pop ds
        ret
%else
fpu_unmask:                     ; with a 287: IRQ13 on the slave (cascade IRQ2 on the master)
        push ds
        push ax
        mov ax, 0x40
        mov ds, ax
        PV cmp byte [FPU_FLG], 0
        je .x
        in al, 0x21
        and al, 0xFB
        out 0x21, al
        in al, 0xA1
        and al, 0xDF
        out 0xA1, al
.x:     pop ax
        pop ds
        ret
%endif
; IRQ13 -> INT 75h, the AT convention: clear the busy latch, EOI both 8259s, INT 02h, return.
int75:  push ax
        xor al, al
        out 0xF0, al
        mov al, 0x20
%ifndef BUG_287_NO_EOI
        out 0xA0, al
        out 0x20, al
%endif
        pop ax
        int 2
        iret

; ---- INT 17h printer (R 24). BDA 40:08-0D = LPT1-3 base, 40:78-7B = time-out (M14: units of about 1 s counted in BDA ticks; M13: units of 65536 polls).
lpt_init:
        push ds
        pusha
        mov ax, 0x40
        mov ds, ax
        mov si, 8
        mov bx, lpt_ports
        mov cx, 3
.l:     mov dx, [cs:bx]
        mov al, 0xAA
        out dx, al
        jmp short $+2
        in al, dx
        cmp al, 0xAA
        jne .n
        mov [si], dx
        add si, 2
.n:     add bx, 2
        loop .l
        mov word [0x78], 0x1414
        mov word [0x7A], 0x1414
        popa
        pop ds
        ret
lpt_ports: dw 0x3BC, 0x378, 0x278

; AH = 0 print AL, 1 initialise, 2 status. DX = printer 0-2. Returns AH = status: bit 7 not busy, 6 acknowledge, 5 out of paper, 4 selected,
; 3 I/O error, 0 time-out. The port reads busy-low as 1 and ACK#/ERROR# low-active: bits 6 and 3 are inverted (XOR 48h).
int17:  sti
        push ds
        push bx
        push cx
        push dx
        push bp
        push ax
        mov bp, sp
        mov bx, 0x40
        mov ds, bx
        mov bx, dx
        cmp bx, 3
        jae .bad
        shl bx, 1
        mov dx, [bx + 8]
        shr bx, 1
        test dx, dx
        jz .bad
        mov al, [bp + 1]
        test al, al
        jz .out
        cmp al, 1
        je .init
        cmp al, 2
        jne .bad
.st:    inc dx
        call prn_st
.set:   mov [bp + 1], al
        pop ax
        pop bp
        pop dx
        pop cx
        pop bx
        pop ds
        iret
.bad:   mov al, 1
        jmp short .set
.init:  add dx, 2
        mov al, 0x08            ; INIT# low
        out dx, al
        mov cx, 0x400
.i:     loop .i
        mov al, 0x0C
        out dx, al
        sub dx, 2
        jmp short .st
.out:
%ifdef M14_NO_G5
        mov bl, [bx + 0x78]
        inc dx                  ; status port
.w:     xor cx, cx
.w2:    in al, dx
        test al, 0x80
        jnz .rdy
        loop .w2
        dec bl
        jnz .w
        call prn_st
        or al, 1
        jmp short .set
%else
        mov cl, [bx + 0x78]     ; M14 (A18): the time-out byte is in units of about 1 s counted in BDA ticks (tk_poll in serial.asm); 0 = one look, no wait
        inc dx                  ; status port
        mov bh, 0x80            ; not busy
        push cx
        call tk_poll
        pop cx
        jnc .rdy
        call prn_st
        or al, 1
        jmp short .set
%endif
.rdy:   dec dx
        mov al, [bp]
        out dx, al
        add dx, 2
        mov al, 0x0D            ; strobe
        out dx, al
        jmp short $+2
        mov al, 0x0C
        out dx, al
        sub dx, 2
        jmp short .st
prn_st: in al, dx
        and al, 0xF8
%ifndef BUG_LPT_NO_INVERT
        xor al, 0x48
%endif
        ret

; ---- INT 11h equipment word from what POST found (R 10, 11, 18). Bit 1 coprocessor, bits 11-9 COM count, bits 15-14 LPT count,
; bits 5-4 initial video (built-in card: 10 colour 80x25 / 11 mono; option ROM: left as CMOS 14h says). Floppy bits come from cmos_apply.
equip_fix:
        push ds
        push es
        push bx
        push cx
        push si
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x10]
        and ax, 0x31FD
        xor bx, bx
        xor si, si
        mov cx, 4
.c:     cmp word [si], 1
        cmc
        adc bx, 0
        add si, 2
        loop .c
        mov cl, 9
        shl bx, cl
        or ax, bx
        xor bx, bx
        mov si, 8
        mov cx, 3
.p:     cmp word [si], 1
        cmc
        adc bx, 0
        add si, 2
        loop .p
        mov cl, 14
        shl bx, cl
        or ax, bx
        PV cmp byte [FPU_FLG], 0
        je .nf
        or al, 2
.nf:    xor bx, bx
        mov es, bx
        cmp word [es:0x42], 0xF000
%ifdef BUG_INT11_VIDEO
        jne .vd
%else
        jne .vd0
%endif
        cmp byte [0x49], 0xFF
        je .vd
        and ax, 0xFFCF
        mov bx, 0x20
        cmp word [0x63], 0x3B4
        jne .vs
        mov bx, 0x30
.vs:    or ax, bx
        jmp short .vd
.vd0:   and ax, 0xFFCF          ; M9d (F5): an EGA/VGA option ROM took INT 10h: initial video = 00 (IBM convention for EGA/VGA)
.vd:    mov [0x10], ax
        pop si
        pop cx
        pop bx
        pop es
        pop ds
        ret




