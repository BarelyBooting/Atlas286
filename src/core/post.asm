; SPDX-License-Identifier: MIT
; Atlas 286 (universal) POST. Own code. Registers: BH = warm flag (04h) until BDA exists, BP = base KB.
%include "build/version.inc"   ; written by tools/build.py: ATLAS_VERSION, ATLAS_BUILD
%macro POST 1
        mov al, %1
        out 0x80, al
%endmacro
%macro WAIT_IBF 0
        xor cx, cx
%%l:    in al, 0x64
        test al, 2
        loopnz %%l
%endmacro
%macro WAIT_OBF 0
        xor cx, cx
%%l:    in al, 0x64
        test al, 1
        loopz %%l
%endmacro

%macro MARK 2
%endmacro
; M9c2 probe-resume magic: 0000:0580 dword PM_LO:PM_HI, 0000:0584 its complement, 0000:0588 record byte (0 unknown, 1 flag held, 2 NOT held).
; Why 0:0580 is safe: above the BDA (0:0400-04FF), inside the DOS/BASIC scratch area that nothing runs in yet during POST; POST itself uses only
; 0:05F0-05F5 (option ROM scan state; in the private block since M15 OROMCLN, here only with -DM15_NO_OROMCLN), 0:0600 (NEAT read-back) and 0:0700 (probe GDT); the base-memory sizing touches only offset 0 of each 1 KB.
; M15 KBR adds the word 0:058A: the 8042 interface-test result from the stackless self-test block, read back (with 0:0588) before base_init wipes it.
; DRAM keeps it across a CPU reset (8042 FEh), not across power-off (a stale one would also need CMOS 0Fh = 0Ah and an exact 64-bit match).
KBC_ST_SETTLE equ 10000         ; M14 A5: status reads between the two self-test attempts, about 10 ms at roughly 1 us per ISA read (int13.asm's figure)
PM_LO equ 0x5C02
PM_HI equ 0xA7A1
%macro PROBE_MAGIC_TEST 1       ; DS=0 afterwards; AL kept; jumps to %1 unless magic and complement both match
        xor bx, bx
        mov ds, bx
        mov dx, [0x580]
        mov si, [0x582]
        mov cx, [0x584]
        not cx
        cmp dx, cx
        jne %1
        mov cx, [0x586]
        not cx
        cmp si, cx
        jne %1
        cmp dx, PM_LO
        jne %1
        cmp si, PM_HI
        jne %1
%endmacro
%macro PROBE_MAGIC_CLEAR 0      ; DS must be 0
%ifndef BUG_MAGIC_NOT_CLEARED
        mov word [0x580], 0
        mov word [0x582], 0
        mov word [0x584], 0
        mov word [0x586], 0
%endif
%endmacro
; M15 L0: the POST body is no longer padded up to E05B; it lands in the general space below it and F000:E05B holds `reset_entry: jmp near entry`
; (src/core/entries.asm), so nothing movable sits in the fixed region and later POST growth cannot reach a fixed address.
entry:                          ; the POST body, reached from F000:E05B (reset_entry)
        cli
        cld
        CS_EARLY                ; the chipset's early op (src/chipset/<chipset>/ops.inc): before the first RAM access of every pass through here, cold, warm or resume
%ifndef BUG_NO_SYSFLAG_GUARD
        in al, 0x64             ; M9b stale-shutdown guard: 8042 system flag (bit 2) clear = power-on, not a warm reset.
        test al, 4              ; Reading 64h changes nothing. A code left in CMOS 0Fh from an earlier session is cleared and ignored.
        jnz .warm0
        mov al, 0x8F            ; flag clear: power-on, OR our own probe resuming on a board whose 8042 drops the flag (M9c2)
        out 0x70, al
        jmp short $+2
        in al, 0x71
%ifndef BUG_NO_PROBE_MAGIC
        cmp al, 0x0A            ; M9c2: 0Ah + the probe's magic and its complement in RAM = our own resume, never a stale code
        jne .pw1
        PROBE_MAGIC_TEST .pw1
        mov byte [0x588], 2     ; record: 8042 system flag NOT held across the reset
        PROBE_MAGIC_CLEAR
        jmp shut_dispatch
%endif
.pw1:   xor bx, bx
        mov ds, bx
        mov byte [0x588], 0     ; a real power-on: no earlier session's record
        test al, al
        jz .norm
        xor al, al
        out 0x71, al
        jmp .norm
.warm0:
%endif
        mov al, 0x8F            ; M9a: NMI off, CMOS shutdown byte first: nothing may disturb a resume path (R 48.1, 48.2)
        out 0x70, al
        jmp short $+2
        in al, 0x71
%ifndef BUG_NO_PROBE_MAGIC
        cmp al, 0x0A            ; M9c2: the probe's own resume with the flag HELD: record it, clear the magic
        jne .pw2
        PROBE_MAGIC_TEST .pw2
        mov byte [0x588], 1
        PROBE_MAGIC_CLEAR
.pw2:
%endif
        test al, al
        jnz shut_dispatch
.norm:
        xor bx, bx              ; M9c2: every normal POST clears a magic that may linger
        mov ds, bx
        PROBE_MAGIC_CLEAR
        mov al, 0x80            ; NMI off
        out 0x70, al
        POST 0x01               ; reset entry: NMI off, 8042 system flag latched (warm or cold)
        in al, 0x64             ; warm start: 8042 system flag
        and al, 0x04
        mov bh, al
        POST 0x02               ; 8042 self-test
%ifndef M14_NO_G2
%ifndef M18_NO_IS17
%define IS17_ON
%endif
%endif
%ifdef IS17_ON
        mov dl, 2               ; M18 IS-17 (the owner's AR-36, D210; tools/m18_changes.json): two attempts as M14 A5. Each waits up to 20 x 65536 status reads
        xor bp, bp              ; (at least 1.2 s, the I/O floor; 3.5 to 4.9 s at 8 MHz, as the KBR wait W56 of the A4 table) for a slow 8042. No answer on the last attempt: the fatal F2, as B3. A wrong value on the last attempt:
.st:                            ; POST goes on, BP = 01xxh carries the value (parked at 0:058C, reported by kbr_post), BP = 0 when 55h came
%ifndef BUG_KBC_ST_NODRAIN
        mov cx, 16              ; the M13 drain, as below
.sd0:   in al, 0x64
        test al, 1
        jz .sd1
        in al, 0x60
        loop .sd0
.sd1:
%endif
        WAIT_IBF
        mov al, 0xAA
        out 0x64, al
        mov si, 20
.sw:    xor cx, cx
.swl:   in al, 0x64
        test al, 1
        loopz .swl
        jnz .sg
        dec si
        jnz .sw
        dec dl                  ; no answer
        jz .stf
        jmp short .sr
.sg:    in al, 0x60
        cmp al, 0x55
%ifdef BUG_KBC_ST_IGNORE
        jmp .kbc_ok             ; RED fixture (A5 guard): the answer is ignored
%endif
        jne .sbad
        xor bp, bp              ; 55h: a wrong value on an earlier attempt is forgotten
        jmp .kbc_ok
.sbad:  mov ah, 1
        mov bp, ax              ; 01xxh: the value received
        dec dl
        jz .kbc_ok              ; the last attempt answered, wrongly: warn later, go on
.sr:    mov cx, KBC_ST_SETTLE
.sst:   in al, 0x64
        loop .sst
        jmp .st
%else
%ifndef M14_NO_G2
        mov dl, 2               ; M14 A5 (P2-1): two self-test attempts before the fatal F2 (a stale byte or a late answer costs one retry, not a halt)
.st:
%endif
%ifndef BUG_KBC_ST_NODRAIN
        mov cx, 16              ; M13 (tier B, M12 gate chunk 1 M3): drain what waits in the output buffer (a key on a warm start, a late BAT AAh), bounded,
.st0:   in al, 0x64             ; so the next byte read is the answer to AAh (a stale byte read as the answer halted POST at F2h)
        test al, 1
        jz .st1
        in al, 0x60
        loop .st0
.st1:
%endif
        WAIT_IBF
        mov al, 0xAA
        out 0x64, al
        WAIT_OBF
        in al, 0x60
        cmp al, 0x55
%ifdef BUG_KBC_ST_IGNORE
        jmp .kbc_ok             ; RED fixture (A5 guard): the answer is ignored, a dead self-test never halts
%endif
        je .kbc_ok
%ifndef M14_NO_G2
        dec dl                  ; A5: not 55h, or nothing came (WAIT_OBF ran out): settle about 10 ms with status reads only (nothing is written, so no
        jz .stf                 ; output-port side effect runs twice), then the drain above and AAh once more. The second failure is the fatal F2, as before.
        mov cx, KBC_ST_SETTLE
.sts:   in al, 0x64
        loop .sts
        jmp .st
.stf:
%endif
%endif
%ifdef IS17_ON
.stf:
%endif
        mov al, 0xF2            ; B3: KBC-ST, fatal, before any stack: checkpoint F2h and the table's beeps (1 long, 2 short)
        jmp post_fatal_early
.kbc_ok:
%ifndef M15_NO_KBR
%ifndef BUG_M15_KBR_LATE_IFTEST
        mov cx, 16              ; M15 KBR (G08, contract 1): the 8042 interface test (ABh) here, in the self-test block: before kbc_rdout and long before spd_apply, so no 8042
.ab0:   in al, 0x64             ; command that might move the output port runs after the saved speed is applied (whether ABh does on the PB686 8042 is NOT MEASURED).
        test al, 1              ; Bounded drain first (a stale byte is not the answer), then ABh and one bounded wait. DX = the result (DH 1 = answered, DL = the byte;
        jz .ab1                 ; 0 = no answer), parked at 0:058A once there is a stack and reported by kbr_post. Nothing here halts.
        in al, 0x60
        loop .ab0
.ab1:   WAIT_IBF
        mov al, 0xAB
        out 0x64, al
        xor dx, dx
        WAIT_OBF
        jz .ab2
        in al, 0x60
        mov dl, al
        inc dh
.ab2:
%endif
%endif
        WAIT_IBF
        mov al, 0x60            ; write command byte
        out 0x64, al
        WAIT_IBF
%ifdef M14_NO_G2
        mov al, 0x45            ; irq on, sys flag, translate
%else
        mov al, 0x5D            ; M14 B5: as 45h plus bit 4 (keyboard interface off) and bit 3: no scan code reaches the output buffer until POST
%endif                          ; writes 45h just before the first key window (after the A20 test, before the LEDs, Setup and the monitor)
        out 0x60, al
        WAIT_IBF
        POST 0x03               ; PIT: ch1 refresh first, ch0 18.2 Hz
%ifdef BUG_PIT_CH1              ; M12-PIC RED: channel 1 in mode 3
        mov al, 0x56
%else
        mov al, 0x54
%endif
        out 0x43, al
        mov al, 18
        out 0x41, al
        mov al, 0x36
        out 0x43, al
%ifdef BUG_PIT_DIV             ; M12-PIC RED: channel 0 divisor 8000h (36.4 Hz)
        mov al, 0x00
        out 0x40, al
        mov al, 0x80
        out 0x40, al
%else
        xor al, al
        out 0x40, al
        out 0x40, al
%endif
%ifdef BUG_PIT_CH2              ; M12-PIC RED: channel 2 programmed (mode 0) and the speaker gate/data bits set at POST
        mov al, 0xB0
        out 0x43, al
        mov al, 1
        out 0x42, al
        out 0x42, al
        mov al, 3
        out 0x61, al
%endif
%ifndef BUG_NO_P61_CLEAR
        in al, 0x61             ; M13 (RD1): RAM parity and I/O channel checks OFF and both latches cleared for the whole of POST (bits 2 and 3 held set).
        or al, 0x0C             ; POST reads RAM before writing it (.ram1, base sizing, ext_probe; the PB686 RAMBANK asserts IOCHK on such a read), so a latch
        out 0x61, al            ; left armed would turn the first option-ROM CMOS access with port 70h bit 7 clear into a false FBh. nmi_enable re-arms IOCHK at the end.
%endif
        xor ax, ax              ; B3: the stack is about to live at 0000:0300 (and chipset_init is the first call): if the first KB of RAM cannot hold a word, say RAM-NO with the stackless beeper
        mov ds, ax
        xor di, di              ; word 0 and word 0300h (the stack); the old contents are put back (a warm start keeps its vectors). BH (the warm flag) is not touched.
.ram1:  mov si, [di]
        mov word [di], 0xA55A
        cmp word [di], 0xA55A
        jne .ramno
        mov word [di], 0x5AA5
        cmp word [di], 0x5AA5
        jne .ramno
        mov [di], si
        add di, 0x300
        cmp di, 0x600
        jb .ram1
        jmp short .ramok
.ramno: mov al, 0xF3
        jmp post_fatal_early
.ramok: mov ax, 0x0030          ; stack 0030:0100
        mov ss, ax
        mov sp, 0x0100
        xor ax, ax              ; M9b: NMI stays masked (no CMOS access may unmask it) until the end of POST
        mov ds, ax
%ifndef M15_NO_KBR
%ifndef BUG_M15_KBR_LATE_IFTEST
        mov [0x58A], dx         ; M15 KBR: the ABh result, next to the probe record (0:0588); read back before base_init, like it
%endif
%endif
%ifdef IS17_ON
        mov [0x58C], bp         ; M18 IS-17: the self-test outcome (01xxh = answered xxh, not 55h), carried like the ABh result
%endif
        CS_QUIET                ; the chipset's EMS and shadow RAM off (src/chipset/<chipset>/ops.inc): cold and warm, never a resume, before RAM above 256 KB is touched
%ifdef M19_BASEMEM
%ifndef BUG_M20_NO_FLOOR        ; RED fixture: no floor check, here or after sizing (a base below 256 KB runs on to the RAM-SM check, as before F-5170-FLOOR)
%ifdef M19_PACK
        call base_early         ; v0.95: the same floor, and the private block made here, at the top of the memory found (src/core/basemem.asm)
%else
        call base_floor         ; F-5170-FLOOR (2026-12-21): fewer than 256 KB of base RAM halts HERE (checkpoint F6h, RAM-LO, beeps), before the
%endif                          ; chipset body, the extended-memory probe, any CMOS write, the IVT/BDA build and any block access (src/core/basemem.asm)
%endif
%endif
        PV mov byte [NMI_FLG], 0
%ifdef ATLAS_KBC_RMW
%ifndef BUG_KBC_RMW_RUNTIME
%ifndef M14_NO_G2
        PV mov byte [KBC_OUT], 0        ; M14 A25 (C4.2): KBC_OUT and KBC_ST (8Ah, 8Eh) start from "no copy, nothing wrong" on every POST: before this the
        PV mov byte [KBC_ST], 0         ; block held the last session's values on a warm start and RAM garbage on a cold one, and a failed read kept them.
%endif                                  ; Two byte stores: the fields are not adjacent since the integration move (a word store left KBC_ST as RAM garbage)
%ifdef M15_A1
%ifndef BUG_M15_SPD_NOINIT
        PV mov byte [SPD_CUR], 0        ; M15 A1 (review A-B1): the speed shadow and its status start from "none set, nothing wrong" on every POST, BEFORE the extended-memory probe and
        PV mov byte [SPD_ST], 0         ; probe_resume call kbc_a20 (which reads SPD_CUR): priv_create runs far later, so on a cold boot they held RAM garbage (bit 7 set = a wrong speed bit in the probe's writes)
%endif
%endif
        call kbc_rdout          ; M13 (RD3, D67(3)): the 8042 output port, read ONCE per POST in a controlled window (cold and warm), kept in KBC_OUT
%ifndef M14_NO_G2
        WAIT_IBF                ; M14 B5 (dec 9, the implementer's choice): kbc_rdout ends with AEh, which turns the keyboard interface back on;
        mov al, 0x60            ; POST writes 5Dh again right after it, so the window keeps its own AEh (test_m13_kbc K1 is unchanged) and POST keeps the
        out 0x64, al            ; keyboard off. kbc_rdout is not given a POST entry.
        WAIT_IBF
        mov al, 0x5D
        out 0x60, al
%endif
%endif
%endif
        MARK 0, 'A'
        POST 0x04               ; chipset (cold only)
        test bh, bh             ; warm needs 8042 sys flag AND 0040:0072 = 1234h (86Box sets the flag at power-on)
        jz .cold
        mov ax, 0x40
        mov ds, ax
        cmp word [0x72], 0x1234
        je .warm
        xor bh, bh
.cold:  call chipset_init
        CS_SIZE                 ; the chipset's cold-only memory sizing (src/chipset/<chipset>/ops.inc): the resumes and the warm start never come through here
%ifdef ATLAS_EXT_PROBE
        MARK 1, 'P'
        call ext_probe          ; M3: board feature, sizes ext memory via PM, resets the CPU, resumes above
%endif
.warm:
        MARK 3, 'W'
        POST 0x05               ; PICs
        PIC_INIT                ; M14 (G2): the ICW sequence lives in at.asm as one macro (POST, shutdown 05h and 04h expand the same text)
        POST 0x06               ; DMA
%ifndef BUG_DMA_NOCLEAR         ; M12-PIC RED: no master clear
        out 0x0D, al            ; master clear
        out 0xDA, al            ; slave clear
%endif
        xor al, al
%ifdef BUG_DMA_CMD              ; M12-PIC RED: controllers disabled in the command register
        mov al, 0x04
%endif
        out 0x08, al
        out 0xD0, al
%ifdef BUG_DMA_MODE             ; M12-PIC RED: master channel modes 44h-47h (auto-init)
        mov al, 0x44
%else
        mov al, 0x40
%endif
        out 0x0B, al
        inc al
        out 0x0B, al
        inc al
        out 0x0B, al
        inc al
        out 0x0B, al
%ifdef BUG_DMA_CASCADE          ; M12-PIC RED: slave channel 0 left in single mode, not cascade
        mov al, 0x40
%else
        mov al, 0xC0
%endif
        out 0xD6, al            ; slave ch0 = cascade
%ifndef M15_NO_B2               ; M15 B2 (M15Q-10, D79): channels 5-7 get the master's idle mode (single, verify, increment), selectors 1-3; masked
%ifdef BUG_M15_B2_SEL           ; RED fixture: the first slave byte keeps the master's selector 0 (lands on channel 4, channel 7 never written)
        mov al, 0x40
%else
        mov al, 0x41
%endif
%ifndef BUG_M15_B2_NO5          ; RED fixture: channel 5 omitted
        out 0xD6, al
%endif
%ifdef BUG_M15_B2_MASTER        ; RED fixture: the byte also goes to the master mode port (master trace changes, its end state does not)
        out 0x0B, al
%endif
        inc al
%ifndef BUG_M15_B2_NO6          ; RED fixture: channel 6 omitted
        out 0xD6, al
%endif
        inc al
%ifndef BUG_M15_B2_NO7          ; RED fixture: channel 7 omitted
        out 0xD6, al
%endif
%ifdef BUG_M15_B2_UNMASK        ; RED fixture: all four slave channels unmasked
        mov al, 0x00
%else
        mov al, 0x0E            ; write-all mask: channel 4 (cascade) clear, 5-7 set, whatever the clear left
%endif
        out 0xDE, al
%endif
        xor al, al
%ifdef BUG_DMA_NOUNMASK         ; M12-PIC RED: master channels left masked
        mov al, 0x0F
%endif
        out 0x0F, al            ; unmask master
        out 0xD4, al            ; unmask cascade
%ifdef BUG_DMA_PAGE             ; M12-PIC RED: page registers not zeroed
        mov al, 0x0F
%endif
        out 0x81, al            ; page registers
        out 0x82, al
        out 0x83, al
        out 0x87, al
        out 0x89, al
        out 0x8A, al
        out 0x8B, al
        out 0x8F, al
        POST 0x07               ; size base memory by probe, 1 KB steps to 640
%ifdef M19_PACK
.size:  mov cx, 640             ; the loop is a routine on these boards (src/core/basemem.asm base_probe): base_early runs it too
        call base_probe
.sized:
%else
        BASE_SIZE 640           ; the loop itself: src/core/priv.inc. Labels .size and .sized
%endif
%ifdef M19_BASEMEM
%ifndef BUG_M20_NO_FLOOR
        cmp bp, 256             ; F-5170-FLOOR: the floor again on the size POST will use (base_floor ran before the chipset body and the probe's reset)
        jae .floorok
        mov al, 0xF6
        jmp post_fatal_early
.floorok:
%endif
%endif
        MARK 4, 'S'
        POST 0x08               ; IVT + BDA
        xor ax, ax
        mov es, ax
        mov ds, ax
        xor di, di
        mov cx, 256
.ivt:   mov ax, dummy_int
        stosw
        mov ax, 0xF000
        stosw
        loop .ivt
        mov di, 0x08 * 4
        mov cx, 8
.irq1:  mov ax, dummy_irq
        stosw
        mov ax, 0xF000
        stosw
        loop .irq1
        mov di, 0x70 * 4
        mov cx, 8
.irq2:  mov ax, dummy_irq
        stosw
        mov ax, 0xF000
        stosw
        loop .irq2
        ; M12-PIC (G09): IRQ7 and IRQ15 get their own spurious-aware entries
        mov word [0x0F * 4], dummy_irq7
        mov word [0x77 * 4], dummy_irq15
        mov ax, 0x40
        mov es, ax
        mov ds, ax
        xor di, di
        mov cx, 0x80
        xor ax, ax
        rep stosw               ; zero 0040:0000-00FF
        mov ax, bp              ; M9d2 (D18): the top 1 KB of 640 KB is the Atlas private block: 40:13 (= INT 12h, the "Base memory" line) is one KB lower; CMOS 15h/16h keep the installed size.
%ifdef M19_BASEMEM
        cmp ax, 256             ; M19: any 64 KB step from 256 to 640 KB. Below 256 KB POST has already halted (F-5170-FLOOR, RAM-LO, after .sized);
        jb .keepsz              ; this branch is what a build without that check takes (the measured size; .privok then finds no block)
        and ax, 0xFFC0          ; a size between two steps rounds down to the step below
%ifdef M19_TOPCODE
        call top_put            ; CMOS 3Bh bits 6-4 = the top, on every boot (cold and warm)
%endif
%ifndef M19_NO_PRIVLOC
        call priv_home          ; F-5170-PRIVLOC: the code of this top into the RAM home 40:PRIV_HOME (F-5170-HOMEDIRECT: from AX, not a CMOS read-back); below 256 KB the home stays 0 (BDA clear above)
%endif
        dec ax                  ; 40:13 = the top - 1: the block is the last KB
%else
        cmp ax, PRIV_KB + 1     ; 40:0E (EBDA segment = LPT4 on an AT) is NOT written. A board with less than 640 KB gets its measured size and POST halts after the banner.
        jb .keepsz
%ifndef BUG_NO_PRIV_LOWER
        mov ax, PRIV_KB
%endif
%endif
.keepsz: mov [0x13], ax
%ifdef BUG_WRITE_0E
        mov word [0x0E], PRIV_SEG   ; RED fixture: publish an EBDA   ; RED-FIXTURE
%endif
%ifdef BUG_F3_CMOS_RESERVED
        push ax                     ; RED fixture for tools/f3/audit.py (never a candidate): POST writes a CMOS byte IBM lists as reserved
        mov al, 0x1B
        mov ah, 0x77
        call cmos_wr
        pop ax
%endif
%ifdef BUG_WRITE_BDA_B0
        mov byte [0xB0], 0x5A       ; RED fixture: Atlas private byte in the BDA (D18 forbids 40:A1-FF)   ; RED-FIXTURE
%endif
        mov word [0x1A], 0x1E
        mov word [0x1C], 0x1E
        mov word [0x80], 0x1E
        mov word [0x82], 0x3E
        xor ax, ax              ; M9c2: the probe's 8042 system flag record (0:0588) must be read BEFORE base_init wipes 0:0500 and up
        mov es, ax
        mov al, [es:0x588]
%ifdef ATLAS_KBC_RMW
%ifndef BUG_KBC_NOCARRY
        PV mov ah, [KBC_OUT]    ; M13 (RD3): the output-port copy read at POST is carried across base_init / priv_create (both wipe the block)
%endif
%endif
        push ax
%ifdef ATLAS_KBC_RMW
%ifndef M14_NO_G2
        PV mov al, [KBC_ST]     ; M14 (A25, A27): ... and so is what went wrong in that read
        push ax
%endif
%endif
%ifdef IS17_ON
        push word [es:0x58C]    ; M18 IS-17: the self-test outcome, across base_init / priv_create
%endif
%ifndef M15_NO_KBR
        push word [es:0x58A]    ; M15 KBR: ... and so is the ABh result parked at 0:058A (base_init wipes 0:0500 and up)
%endif
%ifdef BUG_BLOCK_BEFORE_INIT
        call priv_create        ; RED fixture: block created BEFORE the memory initialisation (which then wipes it)
%endif
%ifndef BUG_NO_MEMINIT
%ifndef BUG_B4_WARM_FILL
        test bh, bh             ; M9d (F1): a cold POST (the probe ran) writes all of base memory above the BDA once: valid parity everywhere
        jnz .nobase             ; B4: a WARM POST (bh <> 0) never gets here: the fill would destroy what a warm start keeps (docs/B1-B4.md section B4)
%endif
        call base_init          ; (this writes the private block's KB too: the block is created AFTER it, never before)
.nobase:
%endif
        xor dl, dl              ; B2: the verdict "memory filled and tested without a fault" (MT_SAFE) of the last COLD boot is carried over a warm POST (priv_create wipes the block). A cold POST starts from 0.
%ifndef BUG_B2_NOCARRY
        test bh, bh
        jz .nocarry
        push ds
        PSEG_POST                       ; AX = the block POST just sized (PRIV_SEG on a fixed board)
        mov ds, ax
        cmp word [0], PRIV_SIG_LO       ; only from a block that is still intact (signature and complement)
        jne .nc
        cmp word [2], PRIV_SIG_HI
        jne .nc
        cmp word [4], ~PRIV_SIG_LO & 0xFFFF
        jne .nc
        cmp word [6], ~PRIV_SIG_HI & 0xFFFF
        jne .nc
        mov dl, [MT_SAFE]
        and dl, 1
.nc:    pop ds
.nocarry:
%endif
%ifndef BUG_BLOCK_BEFORE_INIT
        call priv_create        ; M9d2: zero the private block, write its signature (every POST, cold and warm)
%endif
%ifndef M15_NO_KBR
        pop ax                  ; M15 KBR: the ABh result into the POST scratch (KBR_IF), for kbr_post
        PV mov [KBR_IF], ax
%endif
%ifdef IS17_ON
        pop ax
        PV mov [KBC_STW], ax    ; M18 IS-17
%endif
        PV mov [WARM_FLG], bh
        PV mov [MT_SAFE], dl
%ifdef ATLAS_KBC_RMW
%ifndef M14_NO_G2
        pop ax
        PV mov [KBC_ST], al
%endif
%endif
        pop ax                  ; ... and stored in the private block (SYSF_REC)
        PV mov [SYSF_REC], al
%ifdef ATLAS_KBC_RMW
%ifndef BUG_KBC_NOCARRY
        PV mov [KBC_OUT], ah
%endif
%endif
        call ivt_settle         ; M12 (D42): the stack leaves the IVT (0030:0100 -> 0000:1000), C0h-FFh rewritten, 1Eh/41h/46h defaults (src/core/ivt.asm)
        mov ax, 0x40
        mov es, ax
        call install_vectors
        call ser_init           ; M7: COM1-4 detect, COM1 setup, mirror/redirect flags
        call lpt_init           ; M9b: LPT1-3 at 3BCh / 378h / 278h
        call fpu_init           ; M9b: 80287 probe
        MARK 5, 'B'
        POST 0x09               ; option ROM scan C0000-DFFFF, 2 KB steps, checksum verified, watchdog'd
                                ; (M12 D59: this is phase 1, C0000-C7FFF video ROMs; phase 2, C8000-DFFFF, runs later under checkpoint 0Ah, the last one emitted)
%ifndef M19_NO_POST1
        mov ax, 0x40            ; POST-1 (issue 11): the size a ROM of phase 1 finds; it may lower it to keep memory for itself
        mov ds, ax
        mov ax, [0x13]
        PV mov [KB_POST], ax
%endif
        xor ax, ax
        mov ds, ax
%ifndef M19_NO_CARDDMA          ; 0.95: before the card ROMs, not after them: a bus master on channel 0-3 (the AHA-1540B's jumpers offer 0) opens its own
        DMA_END_MASK            ; channel once, in its ROM's init. Nothing in POST uses these channels from here on, or opens them again
%endif
        mov al, 1
        call scan_begin         ; M12: INT 08h = the watchdog, OPT_RUN = 1 (phase 1; phase 2 sets 2) (src/core/ivt.asm)
%ifdef BUG_D59_ONESCAN          ; RED fixture (D59): the pre-D59 order, one scan of C000-DFFF before video, RAM test and disks
        SCV mov word [SC_END], 0xE000
%elifdef BUG_D59_VIDLATE        ; RED fixture (D59): no video-ROM phase; the video ROMs run in phase 2, after Atlas's own video was initialised
        SCV mov word [SC_END], 0xC000
%else
        SCV mov word [SC_END], 0xC800   ; D59: the end of this phase (phase 2 sets 0E000h); read at every step, also by the watchdog abort path
%endif
        mov dx, 0xC000
.scan:  SC_SEGAX                ; M9e: the scan state (SC_WD / SC_CUR / SC_END, src/core/priv.inc; M15 OROMCLN: in the private block, it was 0:05F0-05F5, which a ROM can overwrite);
        mov es, ax              ; DS is still the PREVIOUS ROM's segment here (this store used to land in option-ROM space: a no-op on a ROM, a corruption on shadow RAM)
%ifdef BUG_SCAN_STORE
        mov [SC_CUR], dx
%else
        mov [es:SC_CUR], dx     ; current segment, for the watchdog abort (and, at the end of a phase, where the next phase starts: a ROM that ran past C800 is not scanned again)
%endif
        cmp dx, [es:SC_END]     ; D59: the phase is over
        jae .scdone
%ifndef M15_NO_OROMCLN
%ifndef BUG_M17_SCANBOUND       ; RED fixture (M17, review #12): no bound of its own, the phase ends only on the private-block SC_END
%ifndef M17_NO_SCANBOUND        ; M16 configuration (tools/m17_changes.json): the M16 code, no bound of its own
        cmp dx, 0xE000          ; M17 (review #12): below 640 KB the private block (and SC_END, OPT_NXT in it) is open bus, FFFFh; without this the scan of
        jae .scdone             ; an empty C000-DFFF wrapped at FF80h and never ended (silent at 09h). E000h is the top of the scan on every phase
%endif
%endif
%endif
%ifdef M14_NO_G5
        mov ds, dx
        cmp word [0], 0xAA55
        jne .next
        xor ch, ch
        mov cl, [2]
        shl cx, 9               ; length in bytes
        jz .next
        xor si, si
        xor al, al
.sum:   add al, [si]
        inc si
        loop .sum
%ifndef BUG_NOSCANSUM
        test al, al
        jnz .next               ; bad checksum: skipped
%endif
%ifndef M15_NO_OROMCLN
        mov word [es:SC_WD], 0  ; watchdog count (ES = the private block since .scan)
        xor ax, ax
        mov es, ax
%else
        xor ax, ax
        mov es, ax
        mov word [es:SC_WD], 0  ; watchdog count
%endif
%ifdef M18_NO_IS03
        mov al, 0xFE
        out 0x21, al            ; IRQ0 only
%else
        mov al, 0xFC            ; M18 IS-03 (D171): IRQ0 and IRQ1, so a ROM that asks for a key (INT 16h) gets one through INT 09h
        out 0x21, al
%endif
        push cs                 ; far call to ROM:0003, IF on so the watchdog can fire
        mov ax, .back
        push ax
        push ds
        mov ax, 3
        push ax
        sti
        retf
.back:  cli
        cld
        mov ax, POST_SS         ; M12: POST's stack (0000:1000 since ivt_settle), whatever the ROM left in SS:SP
        mov ss, ax
        mov sp, POST_SP
        SC_SEGAX
        mov ds, ax
        mov dx, [SC_CUR]
        mov ds, dx
        mov al, [2]
        xor ah, ah
        add ax, 3
        shr ax, 2               ; length in 2 KB units
        shl ax, 7
        add dx, ax
        jmp .scan
.next:  add dx, 0x80
        jmp .scan
%else
        mov ds, dx
        cmp word [0], 0xAA55
        jne .next
        xor bh, bh
        mov bl, [2]             ; M14 (A22): the length byte in 512-byte units, 1..255 (0 stays skipped); read ONCE here, before the ROM runs (A21)
%ifndef BUG_M15_OROMCLN_ZLEN    ; RED fixture (M15 OROMCLN R5): no zero-length guard (a length byte 0 sums 64 KB and, if that sum is 0, resumes at its own start forever)
        test bl, bl
        jz .next                ; zero length: skipped with the 2 KB step, in both phases (tests/test_m15_oromcln.py R5a/R5b)
%endif
        mov ax, bx
        shl ax, 5               ; paragraphs the declared span covers (at most 1FE0h)
        add ax, dx
%ifndef BUG_G5_NOREFUSE         ; RED fixture (A22): no refusal of a span that passes E0000
        jc .big
        cmp ax, 0xE000
        ja .big                 ; start + span passes E0000: refused (Atlas policy; no image of the period does this), reported after the scan
%endif
        xor si, si
        xor al, al
        mov cx, bx
        shl cx, 9
        cmp bx, 128
        jb .s1
        xor cx, cx              ; 80h and above: the first chunk is a full 64 KB (LOOP with CX = 0 counts 65,536)
.s1:    call opt_sum
        cmp bx, 128
        jbe .s2
%ifdef BUG_G5_SUM16             ; RED fixture (A22): the sum stops at 64 KB
        jmp short .s2
%endif
        mov cx, bx
        sub cx, 128
        shl cx, 9               ; the rest, at most 65,024 bytes, from the segment 64 KB further on
        mov di, ds
        add di, 0x1000
        mov ds, di
        xor si, si
        call opt_sum
        mov ds, dx
.s2:
%ifndef BUG_NOSCANSUM
        test al, al
        jnz .next               ; bad checksum: skipped, 2 KB step
%endif
        mov ax, bx              ; A21: where a normal return AND a watchdog abort resume: the start plus the length rounded up to 2 KB, kept in the private block
        add ax, 3               ; (not in 0:05F0-05F4, which a ROM can overwrite)
        shr ax, 2
        shl ax, 7
        add ax, dx
        PV mov [OPT_NXT], ax
        PV mov [OPT_CUR], dx
%ifndef M15_NO_OROMCLN
        mov word [es:SC_WD], 0  ; watchdog count (ES = the private block since .scan); then ES = 0 at the ROM's entry, as before
        xor ax, ax
        mov es, ax
%else
        xor ax, ax
        mov es, ax
        mov word [es:SC_WD], 0  ; watchdog count
%endif
%ifdef IS04_ON
%ifndef BUG_IS04_WARMSNAP       ; RED fixture (test_b4): the snapshot on a warm POST too
        PV cmp byte [WARM_FLG], 0       ; D230 item 1: a warm POST keeps 0:1000-13FF (B4), so no snapshot, no phase-end zeroing and no restore
        jne .is04ns                     ; on abandon (src/core/ivt.asm): the pre-IS-04 warm behaviour
%endif
        push ds                 ; M18 IS-04 (D176, AR-11; tools/m18_changes.json): the IVT before this ROM's init, to 0:1000 (IS04_SNAP); the watchdog
        mov ds, ax              ; abort puts it back (src/core/ivt.asm). AX = ES = 0 here; the ROM still gets CX = 0
        xor si, si
        mov di, IS04_SNAP
        mov cx, 512
        cld
        rep movsw
        pop ds
.is04ns:
%endif
%ifdef M18_NO_IS03
        mov al, 0xFE
        out 0x21, al            ; IRQ0 only
%else
%ifdef M19_NO_SCANIRQ2
        mov al, 0xFC            ; M18 IS-03 (D171): IRQ0 and IRQ1, so a ROM that asks for a key (INT 16h) gets one through INT 09h
%else
        mov al, 0xF8            ; 0.95: and the cascade (IRQ 2), so a card's ROM on IRQ 8-15 that opens only its own line in A1h is heard in its init. A1h is FFh here
%endif
        out 0x21, al
%endif
        push cs                 ; far call to ROM:0003, IF on so the watchdog can fire
        mov ax, .back
        push ax
        push ds
        mov ax, 3
        push ax
%ifndef BUG_M15_OROMCLN_NOSTI   ; RED fixture (M15 OROMCLN R6b): the ROM is entered with the IF the previous one returned with
        sti
%endif
        retf
.back:                          ; M15 OROMCLN (edge case 61): whatever IF the ROM returned with, POST's own state is IF = 0 from here; the next ROM is entered with IF = 1 again
%ifndef BUG_M15_OROMCLN_NOCLI   ; RED fixture (M15 OROMCLN R6a): IF left as the ROM left it
        cli
%endif
        cld
        mov ax, POST_SS         ; M12: POST's stack (0000:1000 since ivt_settle), whatever the ROM left in SS:SP
        mov ss, ax
        mov sp, POST_SP
%ifdef POST4_ON
        call opt_irq_note       ; POST-4 (issue 11): before the next ROM's call writes the master mask (an abort has masked both)
%endif
.resume: xor ax, ax
        mov ds, ax
        PV mov dx, [OPT_NXT]    ; the same code for a normal return and for the watchdog abort
        jmp .scan
.big:   PV inc byte [OPT_BIG]
        PV mov [OPT_BSEG], dx
.next:  add dx, 0x80
        jmp .scan
%endif
.scdone:                        ; M15 OROMCLN: the end of each phase puts both interrupt controllers back to POST's state, whatever a ROM wrote to them (edge cases 62, 64)
        mov al, 0xFF
%ifndef BUG_M15_OROMCLN_NOMASTER ; RED fixture (M15 OROMCLN R2c): the master mask left as the last ROM left it
        out 0x21, al            ; master: all masked, POST's value until POST_END_MASKS (at.asm)
%endif
%ifndef M15_NO_OROMCLN
%ifndef BUG_M15_OROMCLN_NOSLAVE ; RED fixture (M15 OROMCLN R2a/R2b): a slave IRQ a ROM unmasked stays open into DOS
        out 0xA1, al            ; slave: all masked too (POST_END_MASKS writes the whole master byte but only ANDs the slave: fpu_unmask re-opens IRQ13, with a 287 only)
%endif
%endif
        xor ax, ax
        mov ds, ax
%ifndef M15_NO_OROMCLN
        mov es, ax              ; ES = 0 at the phase end, as the group-off loop left it (the FULL loop points ES at the private block)
%endif
%ifdef IS04_ON
%ifndef BUG_IS04_NOCLEAR        ; RED fixture: the snapshot stays in 0:1000-13FF
%ifndef BUG_IS04_WARMSNAP
        PV cmp byte [WARM_FLG], 0       ; D230 item 1: warm, no snapshot was taken and 0:1000 is kept memory
        jne .is04nz
%endif
        mov di, IS04_SNAP       ; M18 IS-04: the snapshot area zeroed at the end of each phase (AX = ES = 0): the B1 RAM test after phase 1 expects
        mov cx, 512             ; 0:1000 up still zero, as the F1 fill left it
        cld
        rep stosw
.is04nz:
%endif
%endif
        PV mov bl, [OPT_RUN]    ; D59: which phase just ended
        call scan_end           ; M12: back to the real timer handler unless an option ROM hooked INT 08h on top of the watchdog; OPT_RUN = 0
        cmp bl, 2
        je .late
        cmp word [0x42], 0xF000 ; INT 10h still ours: no video ROM took it (D59 step 3: built-in video, so 1Dh/1Fh exist before the late scan)
%ifndef BUG_C1_FORCE_INIT
        jne .video
%endif
        call vid_init           ; M4: built-in MDA/CGA
.video:
        cli
        cld
        mov ax, POST_SS         ; M12: POST's stack again after the video ROM (0000:1000)
        mov ss, ax
        mov sp, POST_SP
%ifndef M15_NO_UXP
        xor ax, ax              ; M15 UXP (UX-01): DS = 0 for the vector test
        mov ds, ax
%ifndef BUG_M15_UXP_ALWAYS_MSET ; RED fixture (U3a): the mode set runs whatever the ROM left (the L0 behaviour)
        cmp word [0x42], 0xF000 ; INT 10h still ours (built-in video, or no video ROM): the mode set as before
        je .mset
        mov ah, 0x0F            ; a video ROM took INT 10h: what did it leave?
        int 0x10
%ifndef BUG_M15_UXP_NOPAGE      ; RED fixture (U3c): page 1 is kept too
        test bh, bh
        jnz .mset
%endif
%ifndef BUG_M15_UXP_ANYMODE     ; RED fixture (U3b): any mode is kept, graphics too
        cmp al, 7
        je .mkeep
        and al, 0xFE
        cmp al, 2
        jne .mset               ; only 80x25 text (2, 3, 7) is kept
%endif
.mkeep: mov ax, cs
        mov ds, ax
        jmp short .mok          ; the ROM's sign-on stays on screen: the banner prints at its cursor
%endif
.mset:
%endif
        mov ax, cs
        mov ds, ax
        mov ax, 0x0003
        int 0x10
%ifndef M15_NO_UXP
.mok:
%endif
        POST 0x0A               ; video mode set (unless a ROM's text screen is kept), banner, base memory line
%ifdef CAL_SCREEN
        jmp cal_screen          ; M18 AR-32 (D202): TEST-ONLY build, never a release (tools/build.py refuses it); does not return
%endif
%ifdef POST_SCREEN
        call ps_open            ; 0.94: the POST report, the banner line in its title (src/core/postscr.asm)
%else
        mov si, s_banner
        call puts
%endif
        mov si, s_base
        call puts
        mov ax, 0x40
        mov ds, ax
        mov ax, [0x13]
        mov bx, cs
        mov ds, bx
        push ax
        call print_dec
        mov si, s_kb
        call puts
        pop ax
%ifndef M19_NO_POST1
        PV mov dx, [KB_POST]    ; POST-1: a video ROM may have lowered 40:13. The check below is on POST's own number; the ROM's may only be smaller, and
        cmp ax, dx              ; not below 128 KB (POST itself needs the low part)
        ja .privbad
        cmp ax, 128
        jb .privbad
        mov ax, dx
%endif
%ifdef M19_BASEMEM
        mov dx, ax              ; M19: the block must be where 40:13 says (40:13 * 64), found by the locator (code AND header): a measured size below 256 KB,
        mov cl, 6               ; or one with no RAM under the block, finds the zero block instead, so no private block, no boot
        shl dx, cl
        PSEGA
        cmp ax, dx
        je .privok
%else
        cmp ax, PRIV_KB         ; M9d2: not the board's 640 KB (minus the private block): no private block, no boot
        je .privok
%endif
.privbad:
        mov si, s_small         ; B3: RAM-SM, fatal (post_say: checkpoint F7h, serial line, text, beeps)
        call post_say
        POST 0xF7
        jmp halt
.privok:                        ; D59 step 4: the Atlas minimum (40:13 = PRIV_KB) is checked HERE, before the late scan; nothing checks it afterwards
%ifdef POST_SCREEN
        call ps_cs
%endif
        CS_REPORT               ; M16 K0a: the chipset's POST line (src/chipset/<chipset>/ops.inc; NEAT: cold/warm and the 6A/6B/6C read-back; TACT82000: "Chipset: none")
%ifdef POST_SCREEN
        PV mov byte [PS_F], 0
%endif
%ifdef SHADOW_ON
        call chip_pre           ; 0.95: the INS key; wait states and bus clock from Setup, in force from here on, so that the RAM test runs under them (src/chipset/timing.asm)
%endif
%ifndef BUG_D59_RAM_LATE
        call memtest_post       ; B1: RAM test (cold POST only; Setup Quick / Thorough); a base-memory fault halts, an extended one shortens CMOS 30h/31h. D59 step 4: before the late scan
%endif
%ifndef BUG_D59_HD_LATE
        call hd_init            ; D59 steps 5-6: Atlas's own fixed-disk hardware init, count (40:75) and INT 41h/46h tables, before the late scan
%endif
%ifdef ATLAS_ATAPI
        call atapi_init         ; M8: ATAPI CD-ROM / Zip on the primary channel
%endif
        call cmos_post          ; M3: RTC init, checksum check, defaults, measured values
%ifdef SET97_ON
        call set97_post         ; 0.96: the four settings, from the shadow cmos_post has just judged; the write cache (src/storage/bswarn.inc)
%endif
%ifndef BUG_NO_DOW
        call dow_fix            ; M9d: CMOS day of week from the date (F5)
%endif
        call rtc_ticks_init     ; M9d: BDA tick count from the RTC, as every AT BIOS does (F3)
%ifdef ATLAS_FLOPPY
        call fd_init            ; M6: drive types from CMOS 10h, INT 1Eh (no FDC access)
%endif
        call cmos_apply         ; equipment word, NUM LOCK
%ifdef BUG_M15_P_EARLY
        call spd_apply          ; RED fixture (M15 A1): the speed applied BEFORE the general option ROMs (phase 2) have run
%endif
%ifndef BUG_D59_ONESCAN
%ifndef M14_NO_G2
%ifndef M18_NO_IS03
        call kb_on45            ; M18 IS-03 (D171, the owner's AR-6): the keyboard interface on (45h) for the general option ROMs of phase 2 (XUB hotkeys, Ctrl-A
%endif                          ; prompts, NIC prompts); after the memory test, which M14 B5 keeps it off for. kb_off5d turns it off again at .late, before
%endif                          ; the A20 test (also B5); B5's own 45h after the A20 test stays
        xor ax, ax              ; D59 step 7: phase 2 of the scan, C8000-DFFFF (general option ROMs), from where phase 1 stopped (a ROM that ran past C800 is not scanned again).
        mov ds, ax              ; From here the machine belongs to the ROMs' modifications: nothing below tests, corrects or re-derives 40:13, 40:75 or the INT 13h/1Eh/41h/46h vectors
        mov al, 2               ; (no new checkpoint: the POST code sequence 01..0C is pinned by test_b3 R0a / test_b4 W6a and docs/POST-CODES.md; a hang in a late ROM shows 0Ah)
        call scan_begin
        SCV mov word [SC_END], 0xE000
%ifdef BUG_D59_RESCAN           ; RED fixture (D59): phase 2 always starts at C800, so a ROM that ran past C800 in phase 1 is scanned (and its inner bytes executed) again
        mov dx, 0xC800
%else
        SCV mov dx, [SC_CUR]    ; M15 OROMCLN: from the private block (a video ROM's INT 10h ran between the phases and could write 0:05F2)
%endif
        jmp .scan
%endif
.late:
%ifndef M14_NO_G2
%ifndef M18_NO_IS03
        call kb_off5d           ; M18 IS-03: the keyboard interface off again (5Dh) after the option ROMs, for the A20 test (M14 B5)
%endif
%endif
%ifdef BUG_D59_RAM_LATE
        call memtest_post       ; RED fixture: the pre-D59 order for the RAM test alone (after the late ROMs: it tests and faults on the RAM a ROM reserved)
%endif
%ifdef BUG_D59_HD_LATE
        call hd_init            ; RED fixture: the pre-D59 order for fixed-disk init alone (it overwrites a disk ROM's 40:75 count)
%endif
%ifdef BUG_D59_INSIST
        mov ax, 0x40            ; RED fixture: the pre-D59 insistence on the original 40:13 after the ROMs ran (RAM-SM, F7h)
        mov ds, ax
        cmp word [0x13], PRIV_KB
        je .insok
        mov ax, cs
        mov ds, ax
        mov si, s_small
        call post_say
        POST 0xF7
        jmp halt
.insok:
%endif
%ifdef BUG_D59_RESTORE_KB
        mov ax, 0x40            ; RED fixture: Atlas corrects a ROM's reserved-memory result back to 639 KB
        mov ds, ax
        mov word [0x13], PRIV_KB
%endif
        xor ax, ax
        mov ds, ax
        PV cmp byte [OPT_WD], 0 ; M9e (F7): say so when the watchdog gave up on an option ROM (its init is then incomplete); both phases
        je .nowd
        PV mov bx, [OPT_SEG]
        mov ax, cs
        mov ds, ax
        mov si, s_optwd1
        call puts
        mov al, bh
        call print_hex
        mov al, bl
        call print_hex
        mov si, s_optwd2
        call post_say           ; B3: OPT-WD, non-fatal
.nowd:
%ifndef M14_NO_G5
        PV cmp byte [OPT_BIG], 0   ; M14 (A22): a ROM whose declared length would run past E0000 was refused (Atlas policy), not run; one line, the last such ROM
        je .nobig
        PV mov bx, [OPT_BSEG]
        mov ax, cs
        mov ds, ax
        mov si, s_optbig1
        call puts
        mov al, bh
        call print_hex
        mov al, bl
        call print_hex
        mov si, s_optbig2
%ifdef POST_SCREEN
        call put_warn
%else
        call puts
%endif
.nobig:
%endif
%ifdef M15_A1
%ifndef BUG_M15_P_NOAPPLY
%ifndef BUG_M15_P_EARLY
        call spd_apply          ; M15 A1 (D77 R2): the saved CPU speed (CMOS 34h bit 0), after the last AAh, kbc_rdout and the option-ROM scans
%endif
%endif
%endif
        call a20_post           ; M9b: A20 gate test (R 4.4), gate left closed
        call sysflag_report     ; M9c2: "8042 system flag: held / NOT held"
%ifndef M14_NO_G2
%ifdef ATLAS_KBC_RMW
        call kbc_report         ; M14 (A25, A27): a line only when the output-port read at POST went wrong
%endif
%ifdef BUG_M15_KBR_ORDER
        call kbr_post           ; RED fixture (M15 KBR R8): the keyboard reset BEFORE the B5 45h re-enable (keyboard interface still off)
%endif
%ifdef M18_NO_IS03
        mov cx, 16              ; M14 B5: the keyboard on again (command byte 45h) here, after the A20 test and before the LEDs, Setup and the monitor
.kb45d: in al, 0x64             ; window. First a bounded drain of what reached the output buffer while it was off (a byte already on the wire when 5Dh
        test al, 1              ; was taken, a late BAT); IRQ 1 is still masked, so nothing else reads it.
        jz .kb45
        in al, 0x60
        loop .kb45d
.kb45:
%ifndef BUG_B5_NO45
        WAIT_IBF
        mov al, 0x60
        out 0x64, al
        WAIT_IBF
        mov al, 0x45
        out 0x60, al
        WAIT_IBF
%endif
%else
        call kb_on45            ; M14 B5 (M18 IS-03: now a routine, also called before the scan): drain and 45h again, after the scan, before the LEDs
%endif
%endif
%ifndef M15_NO_KBR
%ifndef BUG_M15_KBR_ORDER
        call kbr_post           ; M15 KBR (G08): the ABh line, then the keyboard reset and BAT (cold only) and the enable (F4h), after the 45h re-enable, before the LEDs
%endif
%endif
        mov ax, 0x40
        mov ds, ax
%ifndef BUG_NO_LEDPOST
        call led_post           ; M9e (F6): keyboard LEDs from 40:17 (NUM LOCK per Setup), polled, bounded
%endif
%ifdef SET97_ON
        call set97_kbd          ; 0.96: keyboard repeat Fast; nothing is sent for Normal
%endif
%ifndef NO_F1_KBDMSG
        test byte [0x97], 0x80  ; F1: the keyboard did not take the LED command (3 tries each): say so, go on (no halt: a headless AT is legal; Setup's halt-on-error is G2)
        jz .kbok
        mov si, s_nokbd
        call post_say           ; B3: KBD-NA, non-fatal
.kbok:
%endif
        POST_END_MASKS          ; M14 (G2): IRQ0, IRQ1 (+IRQ6), then IRQ13 with a 287; one macro in at.asm, also expanded by shutdown 04h
%ifdef POST4_ON
        call opt_irq_open       ; POST-4 (issue 11): the lines a card ROM opened for a vector it hooked
%endif
        sti
%ifdef HWCHK_ON
        call hw_chk             ; M18 (D238, AR-56 item 3): refresh, IRQ 0, counter 0, ROM checksum, RTC armed (D242); cold POST only, each warns and goes on
%endif
%ifdef ATLAS_FLOPPY
        call fd_boot_seek       ; M9d (N1), M17 FPS-1: the cold-boot floppy step test, Setup option (default On since FPS-1, Off with -DM17_NO_FPS1)
%endif
%ifdef BUG_M17_BEEP_EARLY
        call post_beep          ; RED fixture (B2-16): the beep before the Setup window, not at the hand-off
%endif
        POST 0x0B               ; Setup hook (Del key window)
%ifdef TIMING_ON
        call tm_good            ; 0.95: POST is through with the chipset settings in force
%endif
        call post_setup_hook    ; D12: Setup on Del (M3)
%ifdef SHADOW_ON
        call shadow_post        ; 0.95: shadow RAM as Setup's Chipset page says. After the Setup window, so that DEL comes before it; before the tick count is set below
%endif
%ifndef M18_NO_RTCRUN
        call rtc_fin            ; M18 D242: the RTC check ends here, its warning before the boot; a wait only if the Del window did not see the update
%endif
%ifndef M18_NO_TICKCHK
        call rtc_ticks_init     ; M18 D244 (the owner's AR-62): 40:6C/6E set from the RTC again after the POST checks and the Del window, so a cold POST
                                ; (whose tick check waits for IRQ 0) and a warm one (which skips it) both hand INT 19h the RTC time
%endif
        POST 0x0C               ; Setup window passed, boot next (with -DATLAS_MONITOR: the serial monitor's break-in window)
%ifdef ATLAS_MONITOR
        call mon_window         ; M7: ~1 s break-in window (handshake only)
%endif
%ifndef M15_NO_PMCLN
        call a20_final          ; M9b: A20 closed before the boot. M15 PMCLN: before ser_post_end, so a failed close's POST line reaches COM1 as well as the screen
%endif
        call ser_post_end
        call post_scratch_clear ; M9d2: POST scratch (class a) zeroed before the boot
%ifdef M15_NO_PMCLN
        call a20_final          ; M9b: A20 closed before the boot
%endif
%ifndef M17_NO_POSTBEEP
%ifndef BUG_M17_BEEP_EARLY
        call post_beep          ; M17 B2-16 (D151): one short beep, the last audible act of a successful POST (m9b.asm); Setup "Beep after POST" = Off silences it
%endif
%endif
        call nmi_enable         ; M9b: NMI on, I/O channel check on
%ifdef BUG_M18_HWCHK_LATE61     ; RED fixture (D240 item 3): a check run after nmi_enable that writes a fixed 61h value (0Ch: both checks off again); tests/test_m13_iochk.py I3
        mov al, 0x0C            ; must fail. The D238 checks all run before nmi_enable (hw_chk above, cmos_szchk inside cmos_post) and none writes 61h
        out 0x61, al
%endif
%ifdef M19_NO_CARDDMA           ; 0.95: masked before the card ROMs run instead (POST 09h)
        DMA_END_MASK           ; M17 B2-03 (T-08): master DMA channels 0-3 masked for the hand-off (at.asm)
%endif
%ifdef E1DIAG
        jmp e1diag              ; D232 (AR-52): TEST BUILD ONLY, never a release: the E1 diagnostic runs instead of the boot (src/core/e1diag.asm)
%endif
        int 0x19
        POST 0x99               ; INT 19h returned (no boot): halted
halt:   cli
        hlt
        jmp halt

; M9a: the extended-memory probe (cmos.asm ext_probe) now returns the way any 286 client does: CMOS 0Fh = 0Ah and a jump
; through 40:67 (shut_dispatch). Same resume work as before M9a: POST's stack, A20 back off, chipset re-init, carry on as cold.
; M9d (F1): write zeros over base memory from 0:0500 to the sized top (BP KB), 64 KB at a time. The IVT, BDA (0:0000-04FF) and POST's stack
; (0030:0100 = 0:0300-03FF) are below the start; the NEAT read-back at 0:0600-0602 is kept (printed later); everything else POST uses is written
; after this point (option ROM watchdog 5F0/5F2, the CMOS shadow at 0:0800) or was consumed before it (probe magic, GDT). BX, BP kept; ES, AX, CX, DX, DI clobbered.
base_init:
        push bx
        xor ax, ax
        mov es, ax
        CS_READBACK_SAVE        ; M16 K0a: keeps the chipset's read-back at 0:0600 across the clear (src/chipset/<chipset>/ops.inc; TACT82000: none)
        mov di, 0x500
        mov cx, 0x7D80          ; (0x10000 - 0x500) / 2 words
        xor ax, ax
        cld
        rep stosw
        mov bx, bp
        mov cl, 6
        shl bx, cl              ; top paragraph = KB * 64
        mov dx, 0x1000
.n:     cmp dx, bx
        jae .d
        mov es, dx
        xor di, di
        mov ax, bx
        sub ax, dx              ; paragraphs left
        mov cx, 0x1000
        cmp ax, cx
        jae .full
        mov cx, ax
.full:  shl cx, 3               ; words = paragraphs * 8
        xor ax, ax
        rep stosw
        add dx, 0x1000
        jmp .n
.d:
        CS_READBACK_RESTORE     ; M16 K0a: puts back what CS_READBACK_SAVE kept (src/chipset/<chipset>/ops.inc; TACT82000: none)
        pop bx
        ret

; M9d2: the private block (priv.inc). Both clobber AX, CX, DI; ES and DS are kept.
priv_create:
        push es
        cld
        PSEG_POST               ; M19: the block POST sized (40:13 * 64); PRIV_SEG on a fixed board
%ifdef M19_BASEMEM
%ifndef M19_NO_ALIAS128FIX      ; DEFENSIVE HARDENING ONLY since F-5170-FLOOR (2026-12-21): POST now halts below 256 KB before it gets here, so in the default build this guard
                                ; is never the thing that decides (tests/test_m20_floor.py P1 cannot tell the two builds apart); it is kept so that no build of this board, whatever
                                ; else is compiled out, makes a block below 256 KB. No board that decodes its base RAM modulo 128 KB is on record; the case is modelled, not observed.
                                ; F-5170-ALIAS128 (provisional name, 2026-11-06): below 256 KB, 40:13 is the measured size and POST halts at .privok. No block then:
        cmp ax, (256 - 1) * 64  ; 40:13 * 64 is the KB just above the RAM, which on a board decoded modulo that size is physical 0 (the IVT and POST's stack).
        jb .none                ; Without the block every access finds the zero block in ROM, as it already did, and .privok halts (RAM-SM, F7h) as on pb686.
%ifndef M19_NO_PRIVLOC
        push ds                 ; a measured 255 KB leaves 40:13 = 255, the same as a legal 256 KB top, so the compare above lets it through and the
        push word 0x40          ; block would go into the KB the probe just failed (or open bus). Only a top that went through top_put and priv_home has a code in
        pop ds                  ; the RAM home: home 0 means no legal top this boot, so no block. Shares M19_NO_ALIAS128FIX (provisional)
        cmp byte [PRIV_HOME], 0
        pop ds
        je .none
%endif
%endif
%endif
        mov es, ax
        xor di, di
        mov cx, 0x200
        xor ax, ax
        rep stosw
%ifndef BUG_NO_PRIV_SIG
        mov word [es:0], PRIV_SIG_LO
        mov word [es:2], PRIV_SIG_HI
        mov word [es:4], ~PRIV_SIG_LO & 0xFFFF
        mov word [es:6], ~PRIV_SIG_HI & 0xFFFF
        mov word [es:8], 0x400
        mov word [es:10], 1
%endif
%ifdef M19_BASEMEM
.none:
%endif
        pop es
        ret
post_scratch_clear:
        push es
        cld
        PSEGA
        mov es, ax
        mov di, PS_LO
        mov cx, (PS_HI - PS_LO + 1) / 2
        xor ax, ax
%ifndef BUG_SCRATCH_KEPT
        rep stosw
%endif
        pop es
        ret

probe_resume:
        mov ax, 0x30
        mov ss, ax
        mov sp, 0x100
        xor al, al
        call kbc_a20
        call chipset_init
        xor bh, bh
        jmp entry.warm

%ifndef M15_NO_KBR
; ---- M15 KBR (G08; D79, M15Q-11 YES; contract: docs/M15-GROUP-CONTRACTS-2026-10-13.md section 5). POST brings the keyboard to a known state without ever halting:
; the 8042 interface test (ABh) result taken in the self-test block is reported when it is not 00h; on a COLD POST the keyboard is reset (FFh) and its self-test (BAT)
; awaited; then, cold and warm, it is enabled (F4h). A warm POST (40:72 = 1234h) does not reset it: it passed its BAT at power-on and a key may be held (case 14).
; Accepted answers to FFh: FAh then AAh, or AAh alone (pass, silent); FEh = resend, FFh again, KBR_SENDS sends in all; FCh / FDh (BAT failed), any other byte, or nothing
; within the bound: ONE line with the raw bytes (the last two), through puts, so on screen and on the COM1 mirror; POST goes on. A bounded drain comes before each command
; (a stale or late byte is never taken as an answer, cases 8 and 19). Called after the B5 45h re-enable and before led_post; IRQ 1 is still masked, so polling is safe.
; Bound: one BAT budget shared by every send, KBR_BAT_N x 65536 status reads, plus one 65536-read restart per byte taken (KBR_BYTES per send), plus led_out / led_poll
; waits: an absent keyboard costs about (KBR_BAT_N + 1 + 6) x 65536 reads, about 1.8 s at roughly 1 us per ISA read (INFERRED; the bench sheet states the measured time).
KBR_BAT_N equ 20                ; BAT wait budget, in 65536-read units. IBM gives 600 to 900 ms for the BAT; 20 clocks a pass is 1.05 s at 25 MHz (test_m21_kbdlate.py W)
KBR_SENDS equ 3                 ; FFh sends at most (the first, plus two answers to resend requests)
KBR_BYTES equ 4                 ; bytes taken as one send's answer before it is reported (a chattering keyboard cannot hold the wait open)
kbr_post:
        pusha
%ifdef BUG_M15_KBR_LATE_IFTEST
        call kbr_drain          ; RED fixture (M15 KBR R8/R10): the interface test sent here, AFTER spd_apply
        xor cx, cx
.lw:    in al, 0x64
        test al, 2
        loopnz .lw
        mov al, 0xAB
        out 0x64, al
        xor dx, dx
        xor cx, cx
.lr:    in al, 0x64
        test al, 1
        loopz .lr
        jz .ln
        in al, 0x60
        mov dl, al
        inc dh
.ln:    PV mov [KBR_IF], dx
%endif
%ifndef BUG_M15_KBR_IFIGNORE
        PV mov ax, [KBR_IF]     ; the ABh result: AH 1 = answered, AL = the byte; 0 = no answer
        cmp ax, 0x0100
%ifndef KBR_SHOW
        je .ifok                ; 00h: the interface is good, nothing to say
%endif                          ; (KBR_SHOW: a diagnostic build, never a candidate: every KBR answer is printed, so an emulator run shows the path ran and what it got)
        mov bh, ah
        mov di, ax
        mov si, s_kbrif
        call kbr_line
.ifok:
%endif
%ifdef IS17_ON
        PV mov ax, [KBC_STW]    ; M18 IS-17: the self-test answered something other than 55h: '8042 self-test (AAh): xx, continuing'
        test ah, ah
        jz .stok
        mov bh, 1
        mov di, ax
        mov si, s_kbcst
        call kbr_line
.stok:
%endif
%ifndef M15_NO_UXP
        mov bh, 1               ; M15 UXP (UX-35): BH = 0 at .en only after a reset that got no byte
%endif
%ifndef BUG_M15_KBR_WARMRESET
        PV cmp byte [WARM_FLG], 0
        jne .en                 ; warm: no reset (only the enable and, after this, the LEDs)
%endif
        mov bl, KBR_SENDS
        mov dx, KBR_BAT_N
.rs:    call kbr_drain
        xor bh, bh              ; BH = bytes taken for this send, DI = the last two (low = the last)
        xor di, di
%ifdef BUG_M15_KBR_UNBOUNDED
.ub:    in al, 0x64             ; RED fixture (M15 KBR R1): an input-buffer wait with no bound
        test al, 2
        jnz .ub
        mov al, 0xFF
        out 0x60, al
%else
        mov al, 0xFF
        call led_out            ; bounded input-buffer wait; CF = the 8042 never took it
        jc .none
%endif
.w0:    xor cx, cx
.w:     in al, 0x64
        test al, 1
        jnz .got
        loop .w
%ifdef BUG_M15_KBR_UNBOUNDED
        jmp short .w0           ; RED fixture (M15 KBR R1/R2): the BAT wait with no bound
%else
        dec dx
        jnz .w0
%endif
.none:
%ifdef BUG_M15_KBR_HALT
        jmp halt                ; RED fixture (M15 KBR R2): a keyboard that does not answer halts POST
%endif
        jmp short .rep
.got:   in al, 0x60
        mov cx, di
        mov ch, cl
        mov cl, al
        mov di, cx
        inc bh
        cmp al, 0xAA
%ifdef KBR_SHOW
        je .rep                 ; diagnostic build: the passing answer is printed too
%else
%ifndef M17_NO_KBRLINE
        je .okl                 ; M17 B1-13: BAT passed (with or without the FAh before it): say so
%else
        je .en                  ; BAT passed (with or without the FAh before it)
%endif
%endif
        cmp al, 0xFE
        je .fe
        cmp al, 0xFA
        jne .rep                ; FCh / FDh (BAT failed) or anything else: reported raw
        cmp bh, KBR_BYTES
        jb .w0
        jmp short .rep
.fe:
%ifdef BUG_M15_KBR_RESEND_UNBOUNDED
        jmp short .rs           ; RED fixture (M15 KBR R4): every resend request answered with another FFh
%else
        dec bl
        jnz .rs
%endif
.rep:   mov si, s_kbrrs
%ifndef M17_NO_KBRLINE
%ifdef BUG_M17_KBRLINE_OKFAIL
        push si                 ; RED fixture (M17 B1-13): 'reset OK' printed on a failed reset as well
        mov si, s_kbrok
        call puts
        pop si
%endif
        test bh, bh
        jnz .oldl
        mov si, s_kbrnr         ; M17 B1-13 (D143 1D): no byte came back: the owner's wording replaces 'Keyboard reset (FFh): no answer, continuing'
%ifdef POST_SCREEN
        call put_warn
%else
        call puts
%endif
%ifdef BUG_M17_KBRLINE_BOTH
        mov si, s_kbrrs         ; RED fixture (M17 B1-13): the old no-answer line kept as well (two lines for one fact)
%else
        jmp short .en
%endif
.oldl:
%endif
        call kbr_line
%ifndef M17_NO_KBRLINE
        jmp short .en
.okl:   mov si, s_kbrok         ; M17 B1-13 (D143 1D): the reset answered (BAT passed): 'Keyboard: reset OK'
        call puts
%endif
.en:
%ifndef BUG_M15_KBR_NOENABLE
        call kbr_drain
        mov al, 0xF4            ; enable: FAh within led_poll's 3 sends (FEh resends), bounded
        call led_poll
        jnc .r
%ifdef M15_NO_UXP
        mov si, s_kbren
        call puts
%else
%ifndef BUG_M15_UXP_ENDUP       ; RED fixture (U10a): the enable line follows a reset that got nothing (three lines for one fact)
        test bh, bh             ; M15 UXP (UX-35): the reset line already said 'no answer'
%ifdef BUG_M15_UXP_ENSILENT     ; RED fixture (U10b): the enable line is never printed
        jmp .r
%endif
        jz .r
%endif
        mov si, s_kbren
        xor bh, bh
        call kbr_line           ; 'Keyboard enable (F4h): no answer, continuing'
%endif
%endif
.r:
%ifndef M18_NO_SV03
        call kb_id              ; M18 SV-03 (D176): the keyboard ID; 40:96 bit 4 for a 101/102-key keyboard
%endif
        popa
        ret

%ifndef M18_NO_SV03
kb_id:                          ; M18 SV-03 (D176, tools/m18_changes.json): F2h (read ID) after the enable, IRQ 1 still masked so INT 09h never sees the answer.
        call kbr_drain          ; FAh, then ABh 83h (a 101/102-key keyboard; 41h for 83h through the 8042's translation) sets 40:96 bit 4 (enhanced
        mov al, 0xF2            ; keyboard present). No FAh (an 84-key or XT keyboard ignores F2h), another ID, or no ID bytes: the bit is left as it
        call led_poll           ; was. Bounded: led_poll's sends, then 2 x 65536 status reads.
        jc .x
        call .byte
        cmp al, 0xAB
        jne .x
        call .byte
        cmp al, 0x41
        je .mf2
        cmp al, 0x83
        jne .x
.mf2:   push ds
        mov ax, 0x40
        mov ds, ax
        or byte [0x96], 0x10
        pop ds
.x:     ret
.byte:  xor cx, cx              ; AL = the next byte, or 00h after 65536 empty status reads
.bw:    in al, 0x64
        test al, 1
        jnz .bg
        loop .bw
        xor al, al
        ret
.bg:    in al, 0x60
        ret
%endif

; SI = the line head. BH = bytes (0 = 'no answer'), DI = the last two (low = the last). Clobbers AX, SI.
kbr_line:
        call puts
        mov si, s_kbrna
        test bh, bh
        jz .t
        cmp bh, 1
        je .one
        mov ax, di
        mov al, ah
        call print_hex
        mov al, ' '
        call putc
.one:   mov ax, di
        call print_hex
        mov si, s_kbrcr
.t:
%ifdef POST_SCREEN
put_warn:                       ; a line that ends here and is a warning without a row in the condition table: in the warnings' colour (0.94)
        call puts
        mov al, 3
        jmp ps_mark
%else
        jmp puts
%endif

kbr_drain:                      ; the output buffer emptied, 16 bytes at most. Clobbers AL, CX.
%ifdef BUG_M15_KBR_NODRAIN
        ret                     ; RED fixture (M15 KBR R3/R6): no drain before a command
%endif
        mov cx, 16
.d:     in al, 0x64
        test al, 1
        jz .r
        in al, 0x60
        loop .d
.r:     ret

kbr_cmd1:                       ; AL = a keyboard command: ONE send (led_out), then its answer taken within one bounded wait so it never reaches INT 09h. Clobbers AL.
        call led_out
        jc .r
        push cx
        xor cx, cx
.w:     in al, 0x64
        test al, 1
        loopz .w
        jz .n
        in al, 0x60
.n:     pop cx
.r:     ret

s_kbrif: db '8042 interface test (ABh): ', 0
%ifdef IS17_ON
s_kbcst: db 'Keyboard controller self-test returned ', 0    ; M18 IS-17 (D210); wording D225 (AR-46 item 3). Before D225: '8042 self-test (AAh): '
%endif
s_kbrrs: db 'Keyboard reset (FFh): ', 0
s_kbrna: db 'no answer'
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_kbrcr: db ', continuing', 13, 10, 0
%else
s_kbrcr: db ', carrying on', 13, 10, 0
%endif
%ifndef M17_NO_KBRLINE
s_kbrok: db 'Keyboard: reset OK', 13, 10, 0                                   ; M17 B1-13: the owner's wording, D143 1D (exact)
%ifdef BUG_M17_KBRLINE_COMMA
s_kbrnr: db 'Keyboard: no answer to reset carrying on', 13, 10, 0             ; RED fixture: the comma dropped (from the AR-96 D281 text; before 2026-10-31 'reset continuing')
%else
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-96 D281): the M18 text
s_kbrnr: db 'Keyboard: no answer to reset, continuing', 13, 10, 0             ; M17 B1-13: the owner's wording, D143 1D (exact); replaces the old no-answer reset line
%else
s_kbrnr: db 'Keyboard: no answer to reset, carrying on', 13, 10, 0            ; the owner's wording since AR-96 (D281), superseding D143 1D's ', continuing'
%endif
%endif
%endif
%ifdef M15_NO_UXP
s_kbren: db 'Keyboard enable (F4h): no acknowledge, continuing', 13, 10, 0
%else
s_kbren: db 'Keyboard enable (F4h): ', 0
%endif
%else
%ifdef POST_SCREEN
put_warn:                       ; (M15_NO_KBR leaves out the block above; the option-ROM line still needs this)
        call puts
        mov al, 3
        jmp ps_mark
%endif
%endif

putc:
%ifndef BUG_M20_HUSH            ; RED fixture: what the report takes never reaches COM1
        call post_mirror        ; M7: POST text also to COM1
%endif
%ifdef POST_SCREEN
        call ps_ch              ; 0.94: does it belong in the report?
        jc puts.e
%endif
%ifdef BUG_M20_HUSH
        call post_mirror
%endif
        push bx
        mov ah, 0x0E
        mov bx, 0x0007
        int 0x10
        pop bx
        ret
%ifdef CAL_SCREEN
cal_screen:                     ; M18 AR-32 (D202): the calibration screen of tools/smoke_screen.py. Mode 3 (80x25), cursor hidden, every other cell blank:
        mov ax, 0x0003          ; the rows of cal_rows (D268, 2026-10-31: 01h-FEh; superseded: rows 2-3 only, 20h-7Eh), each from column 0. Then the CPU stops.
        int 0x10
        mov ah, 0x01
        mov cx, 0x2000          ; no cursor: it would blink in a blank cell
        int 0x10
        mov si, cal_rows
.row:   cs lodsb                ; screen row, FFh ends the table
        cmp al, 0xFF
        je .stop
        mov dh, al
        xor dl, dl
        cs lodsb
        mov bl, al              ; first code
        cs lodsb
        xor ah, ah
        mov bp, ax              ; last code
.ch:    mov ah, 0x02
        push bx
        xor bh, bh
        int 0x10                ; cursor to DH:DL
        mov al, bl
        mov ah, 0x0A            ; write the character at the cursor, attribute kept (07h after the mode set); the cursor does not move
        mov cx, 1
        int 0x10
        pop bx
        inc dl
        mov al, bl
        inc bl
        xor ah, ah
        cmp ax, bp
        jne .ch
        jmp .row
.stop:  cli
.hl:    hlt
        jmp .hl
cal_rows: db 2, 0x20, 0x4F, 3, 0x50, 0x7E, 4, 0x01, 0x1F, 5, 0x7F, 0xCE, 6, 0xCF, 0xFE, 0xFF   ; = CAL_ROWS in tools/smoke_screen.py (00h, FFh draw blank)
%endif
puts:
%ifdef POST_SCREEN
        call ps_line            ; 0.94: a line with a place in the report?
%endif
.l:     cs lodsb
        test al, al
        jz .e
        call putc
        jmp .l
.e:     ret
print_hex:                      ; AL as two hex digits (putc clobbers AH)
        push ax
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp putc
%ifndef M18_NO_IS03
%define KB45_SUBS
%endif
%ifndef M18_NO_UX08
%define KB45_SUBS               ; M18 UX-08 calls them too, so they stay with IS-03 off (each M18_NO_* switch on its own, test_m17_identity (v))
%endif
%ifndef M14_NO_G2
%ifdef KB45_SUBS
kb_on45:                        ; M14 B5 / M18 IS-03: a bounded drain of what reached the 8042 output buffer while the keyboard was off (a byte already on the wire when
        mov cx, 16              ; 5Dh was taken, a late BAT), then command byte 45h (keyboard on, IRQ 1 enabled, translation). IRQ 1 is masked at the master while it runs
.d:     in al, 0x64             ; (POST's own mask, or the scan's end), so nothing else reads the buffer. Uses AX, CX
        test al, 1
        jz .w
        in al, 0x60
        loop .d
.w:
%ifndef BUG_B5_NO45
        WAIT_IBF
        mov al, 0x60
        out 0x64, al
        WAIT_IBF
        mov al, 0x45
        out 0x60, al
        WAIT_IBF
%endif
        ret
kb_off5d:                       ; M18 IS-03: command byte 5Dh (as 45h plus the keyboard interface off, bit 4), as M14 B5 writes it at POST start
        WAIT_IBF
        mov al, 0x60
        out 0x64, al
        WAIT_IBF
        mov al, 0x5D
        out 0x60, al
        WAIT_IBF
        ret
%endif
%endif
print_dec:                      ; AX unsigned
%ifdef M19_NO_DISKMB
        xor cx, cx
        mov bx, 10
.d:     xor dx, dx
        div bx
        push dx
        inc cx
%else
        xor dx, dx
print_decl:                     ; DX:AX unsigned, DX below 10 (the quotient must fit in AX)
        xor cx, cx
        mov bx, 10
print_dec.d:
        div bx
        push dx
        inc cx
        xor dx, dx
%endif
        test ax, ax
        jnz print_dec.d
print_dec.p:
        pop ax
        add al, '0'
        call putc
        loop print_dec.p
        ret
; M12: wd_int08 (the option-ROM watchdog) moved to src/core/ivt.asm
%ifndef M14_NO_G5
opt_sum:                        ; M14 (A22): AL += the CX bytes at DS:SI (CX = 0 counts 65,536); the option-ROM checksum is summed in up to two such chunks
.l:     add al, [si]
        inc si
        loop .l
        ret
%endif
; ---- M12-PIC (D53/G09) begin: unclaimed hardware interrupts, AT discipline ----
; Reads the In-Service Register (OCW3 0Bh) of the PIC concerned before any EOI. 40:6B (INTR_FLAG) = the in-service bit that was
; masked and acknowledged, or FFh when the interrupt was spurious / unattributable (then NO EOI, except the master cascade for IRQ15).
; INT 0Fh / INT 77h get their own entry: with another interrupt in service the ISR is non-zero, so only bit 7 tells a spurious IRQ7/15,
; and a genuine one is acknowledged with a SPECIFIC EOI (a non-specific EOI would clear a higher-priority bit that is still being served).
%ifdef BUG_PIC_ALWAYS_EOI
dummy_irq7  equ dummy_irq
dummy_irq15 equ dummy_irq
dummy_irq:
        push ax
        mov al, 0x20
        out 0xA0, al
        out 0x20, al
%else
dummy_irq7:
        push ax
        push ds
        mov al, 0x0B
        out 0x20, al
        jmp short $+2
        in al, 0x20
        mov ah, al
        mov al, 0x0A
        out 0x20, al
        test ah, 0x80
%ifdef BUG_PIC_SPUR7_MASK               ; M12-PIC RED (D54): a spurious IRQ7 masks IRQ7
        jnz .g7
        in al, 0x21
        or al, 0x80
        out 0x21, al
        jmp dummy_irq_sp
.g7:
%else
        jz dummy_irq_sp                 ; spurious IRQ7: no EOI at all
%endif
        mov ah, 0x80
        jmp short dummy_irq_mk
dummy_irq15:
        push ax
        push ds
        mov al, 0x0B
        out 0xA0, al
        jmp short $+2
        in al, 0xA0
        mov ah, al
        mov al, 0x0A
        out 0xA0, al
        test ah, 0x80
        jz .sp15
        mov ah, 0x80
        jmp short dummy_irq_sl
.sp15:
%ifndef BUG_PIC_SW77_EOI                ; M12-PIC (D54): a real spurious IRQ15 has the master cascade bit (ISR bit 2) set; a software INT 77h does not: then no EOI at all
        mov al, 0x0B                    ; (residual edge case: a software INT 77h from inside another slave IRQ's handler looks spurious and EOIs IRQ2 early)
        out 0x20, al
        jmp short $+2
        in al, 0x20
        mov ah, al
        mov al, 0x0A
        out 0x20, al
        test ah, 4
        jz dummy_irq_sp
%endif
%ifdef BUG_PIC_SPUR15_MASK              ; M12-PIC RED (D54): a spurious IRQ15 masks slave IRQ15
        in al, 0xA1
        or al, 0x80
        out 0xA1, al
%endif
        mov al, 0x62
        out 0x20, al                    ; spurious IRQ15: specific EOI of the master cascade (IRQ2) only, the slave ISR is untouched
dummy_irq_sp:
        mov ah, 0xFF
        jmp short dummy_irq_st
dummy_irq:
        push ax
        push ds
        mov al, 0x0B
        out 0x20, al
        jmp short $+2
        in al, 0x20
        mov ah, al
        mov al, 0x0A
        out 0x20, al
        or ah, ah
%ifdef BUG_PIC_SW_MASK                  ; M12-PIC RED (D54): a software INT with nothing in service masks a line
        jnz .hw
        in al, 0x21
        or al, 0x08
        out 0x21, al
        jmp dummy_irq_sp
.hw:
%else
        jz dummy_irq_sp                 ; nothing in service (a software INT 08h-0Fh): no EOI
%endif
        mov al, ah
        neg al
        and ah, al                      ; ah = the interrupt being served (highest priority = lowest set bit)
        cmp ah, 4
        je dummy_irq_sv
dummy_irq_mk:
%ifndef BUG_PIC_NOMASK                  ; M12-PIC RED (D54): a genuine unclaimed line is not masked
        in al, 0x21
        or al, ah
        out 0x21, al                    ; mask it (the AT does, so an unclaimed source cannot storm)
%endif
        cmp ah, 0x80
        mov al, 0x20                    ; IRQ0-6: the lowest set bit is the one served, non-specific EOI is exact
        jne .meoi
        mov al, 0x67                    ; IRQ7: specific, other bits may be in service
.meoi:  out 0x20, al
        jmp short dummy_irq_st
dummy_irq_sv:
        mov al, 0x0B
        out 0xA0, al
        jmp short $+2
        in al, 0xA0
        mov ah, al
        mov al, 0x0A
        out 0xA0, al
        or ah, ah
        jz dummy_irq_sp                 ; cascade in service but the slave has nothing: do not EOI the cascade
        mov al, ah
        neg al
        and ah, al
dummy_irq_sl:
        mov al, 0x20
        cmp ah, 0x80
        jne .seoi
        mov al, 0x67
.seoi:  out 0xA0, al                    ; slave first (specific for IRQ15), then the master cascade
%ifndef BUG_PIC_NOMASK
        in al, 0xA1
%ifdef BUG_PIC_SLAVE_MASKALL            ; M12-PIC RED (D54): one unclaimed slave IRQ masks the whole slave
        or al, 0xFF
%else
        or al, ah
%endif
        out 0xA1, al
%endif
        mov al, 0x62
        out 0x20, al
%ifdef BUG_PIC_MASK_CASCADE             ; M12-PIC RED (D54): one unclaimed slave IRQ masks IRQ2 (cascade) on the master
        in al, 0x21
        or al, 0x04
        out 0x21, al
%endif
dummy_irq_st:
        push ax
        mov ax, 0x40
        mov ds, ax
        pop ax
        mov [0x6B], ah
        pop ds
%endif
        pop ax
; ---- M12-PIC end ----
; The stray IRQ handlers above end here, on this IRET, in every build (D155 C). M17_NO_FF53 only decides whether it also carries the label dummy_int.
%ifdef M17_NO_FF53              ; M16 configuration (tools/m17_changes.json): the unused vectors point at this IRET, here in the POST body
dummy_int:
        iret
%elifndef BUG_M17_SPUR_NOIRET   ; M17 B2-05 (D143 T-08): dummy_int is the IRET at F000:FF53 (IRET_AT in src/core/entries.asm); this IRET stays for the stray handlers
        iret                    ; (RED fixture BUG_M17_SPUR_NOIRET drops it: the 52acb2a bytes, where the handlers ran on into s_optwd1; tests/test_m17_spurious.py)
%endif
%ifdef BUG_L0_BIGPOST
        times 0x4000 db 0x90    ; RED fixture (L0-R1): the POST body grown past E05B must stop the build
%endif

%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_optwd1: db 'Option ROM at ', 0
%else
s_optwd1: db 'Add-in card ROM at ', 0
%endif
%ifdef M15_NO_UXP2             ; M15 UXP2 UX-P-04 (D98): the ROM ran for about 30 s and was abandoned part-way, so it was stopped, not skipped
s_optwd2: db 'h did not finish in time (POST watchdog): skipped', 13, 10, 0
%else
s_optwd2: db 'h did not finish in time (POST watchdog): stopped', 13, 10, 0
%endif
%ifdef M15_NO_UXP
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_optbig1: db 'Option ROM at ', 0
%else
s_optbig1: db 'Add-in card ROM at ', 0
%endif
%else
s_optbig1 equ s_optwd1         ; M15 UXP (UX-19): the same text as s_optwd1
%endif
s_optbig2: db 'h is longer than the option ROM area allows: skipped', 13, 10, 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-96 D281 follow-up): the M18 text
s_nokbd: db 'Keyboard: no answer (not connected, or not responding): continuing', 13, 10, 0
%else
s_nokbd: db 'Keyboard: no answer (not connected, or not responding): carrying on', 13, 10, 0
%endif
%ifdef ATLAS_OLD_BANNER            ; tests only: a byte compare with an image from before 0.91 (tools/build.py)
s_banner: db 'Atlas 286 (universal) ', ATLAS_VERSION, ' (', ATLAS_BUILD, ')', 13, 10, 0
%elifdef ATLAS_BUILD               ; a test build names its commit and switches; a release has no ATLAS_BUILD (D426)
%ifndef POSTWORDS_ON
s_banner: db 'Atlas 286 BIOS v', ATLAS_VERSION, ' test ', ATLAS_BUILD, 13, 10, 0
%else
s_banner: db 'Atlas 286 BIOS v', ATLAS_VERSION, '-test (', ATLAS_BUILD, ')', 13, 10, 0
%endif
%else
s_banner: db 'Atlas 286 BIOS v', ATLAS_VERSION, 13, 10, 0
%endif
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_base:   db 'Base memory: ', 0
%else
s_base:   db 'Conventional memory: ', 0
%endif
s_kb:     db ' KB', 13, 10, 0
%ifdef M15_NO_UXP
%ifndef M18_NO_RELABEL          ; D426 item 11 (2026-12-26): no internal codes on the screen; the identity builds (every M18_NO_* defined) keep the old bytes
s_small:  db 'Atlas needs 640 KB of base memory. System halted.', 13, 10, 0
%else
s_small:  db 'Atlas needs 640 KB of base memory for its private block (D18): halted', 13, 10, 0
%endif
%else
%ifdef M15_NO_UXP2             ; M15 UXP2 UX-P-05: the halt first, then the remedy, as the other fatal RAM lines (memtest.asm, the parity NMI)
s_small:  db 'Base memory is not 640 KB: check the RAM. System halted.', 13, 10, 0
%else
%ifndef M19_BASEMEM            ; a build without the locator (-DM19_NO_LOWMEM: the pb686 and the 86box-neat until v0.94) needs 640 KB
s_small:  db 'Base memory is not 640 KB: system halted. Check the RAM.', 13, 10, 0
%else                           ; F-5170-FLOOR (2026-12-21): 256 to 640 KB is legal and a smaller base halts at F6h before video, so RAM-SM (F7h) means that the
                                ; block was not found in the last KB of the sized memory, or that a video ROM left too little. Last of the texts here: docs/POST-CODES.md shows it
s_small:  db 'Memory fault at the top of base memory: system halted. Check the RAM.', 13, 10, 0
%endif
%endif
%endif
%ifdef M15_NO_UXP
s_nochip: db 'Chipset: none software-visible (discrete board, nothing programmed)', 13, 10, 0
%elifdef BUG_M20_NOCHIP         ; RED fixture: every board without readable chipset registers is a discrete board, as before 0.94
s_nochip: db 'Chipset: none (discrete board)', 13, 10, 0
%elifdef ATLAS_CHIPSET_FIXED
s_nochip: db 'Chipset: ', ATLAS_CHIPSET_FIXED, 13, 10, 0      ; 0.94: a chipset with nothing a program can read or set: what the ROM was built for (the profile)
%else
s_nochip: db 'Chipset: none (discrete board)', 13, 10, 0
%endif
%ifdef M15_NO_UXP
s_rb:     db 'NEAT read-back 6A/6B/6C: ', 0
%else
%endif
s_crlf:   db 13, 10, 0
%ifdef M15_NO_UXP
s_cold:   db 'NEAT chipset: cold init done', 13, 10, 0
%else
s_cold:   db 'NEAT chipset: cold init, 6A/6B/6C = ', 0
%endif
%ifdef M15_NO_UXP
s_warm:   db 'NEAT chipset: warm start, init skipped', 13, 10, 0
%else
s_warm:   db 'NEAT chipset: warm, kept, 6A/6B/6C = ', 0
%endif
