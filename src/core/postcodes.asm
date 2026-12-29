; SPDX-License-Identifier: MIT
; Atlas 286 (universal) B3: the POST error taxonomy. Own code (D2). ONE table, postcond_tab, names every condition POST (and the INT 19h / NMI paths) can report:
; the port-80h checkpoint code, the class, the beep pattern, the screen text (a string label in the source) and an id. docs/POST-CODES.md is GENERATED from this table
; (tools/b3/gen_postcodes.py) and tests/test_b3.py checks that the document, this table and the call sites agree, so none of them can drift alone.
;
; HOW a failure path uses it: it prints its text through post_say (SI = the message label) instead of puts. post_say looks the label up in the table; a hit does, in this order:
;   1. OUT 80h, code                       (the checkpoint, visible on a POST card)
;   2. the serial line  CRLF "POSTERR <code> <class> <id>" CRLF   to COM1 while the mirror is on (one parseable line per condition; nothing is sent when the mirror is off)
;   3. the screen text, unchanged from before B3 (a caller with a dynamic part prints that part first)
;   4. class F (fatal): the beep pattern, repeated for ever with interrupts off  (post_fatal; the machine is halted)
;      class N (non-fatal): return and carry on
; A miss is a plain puts. A fatal condition that happens before there is a stack, RAM or video (8042 self-test, no RAM at all) enters at post_fatal_early with the code in AL:
; checkpoint + beeps only, no stack used.
;
; BEEP PATTERNS (byte = long << 4 | short): the PIT channel 2 square wave at about 1 kHz through the speaker (port 61h bits 0-1); a short beep about 130 ms, a long one about
; 400 ms at 12 MHz (counted loops, not a clock: slower CPUs are slower), the pattern repeats after about 1.3 s. 00h = silent (still halts).
; HALT POLICY (fixed, table-driven; a Setup "halt on error" option is G2): class F halts after reporting, class N never halts. The only thing that decides is this table.
POSTCOND_LEN equ 12

%macro COND 6                    ; code, class (F fatal / N non-fatal), beeps, flags (bit 0 = happens before stack/RAM/video), text label or 0, id (6 characters)
        db %1, %2, %3, %4
        dw %5
        db %6
%endmacro

postcond_tab:
        COND 0xF2, 'F', 0x12, 1, 0,        'KBC-ST'    ; when: 8042 self-test (command AAh) gave no answer within the wait, twice (an answer other than 55h is a warning line, not F2); before any RAM or video use
        COND 0xF3, 'F', 0x03, 1, 0,        'RAM-NO'    ; when: the very first KB of base memory failed its write / read-back (no RAM, or a dead bank 0)
        COND 0xF4, 'F', 0x13, 0, s_mtfat,  'RAM-BS'    ; when: the RAM test (B1) found a fault below 640 KB
        COND 0xF5, 'N', 0x00, 0, s_mtred,  'RAM-EX'    ; when: the RAM test (B1) found a fault in extended memory; CMOS 30h/31h is shortened to the blocks below it
%ifdef M19_BASEMEM
        COND 0xF6, 'F', 0x24, 1, 0,        'RAM-LO'    ; when: base-locate boards only (ibm5170): fewer than 256 KB of base memory answered the probe (absent, faulty, or the same RAM decoded again); checked before the chipset body, the extended-memory probe and any CMOS write, and again after sizing
%endif
        COND 0xF7, 'F', 0x14, 0, s_small,  'RAM-SM'    ; when: base memory is not 640 KB (Atlas keeps private data in the top KB), or a video card's ROM left less than 128 KB of it (from v0.93 such a ROM may keep some memory for itself); on a base-locate board (ibm5170, 256 to 640 KB legal; the text there is "Memory fault at the top of base memory: system halted. Check the RAM."): the private block was not found in the last KB of the sized memory
        COND 0xF8, 'N', 0x00, 0, s_nokbd,  'KBD-NA'    ; when: the keyboard did not take the LED command in three tries
        COND 0xF9, 'N', 0x00, 0, s_optwd2, 'OPT-WD'    ; when: the POST watchdog gave up on an option ROM after about 60 s and put the IVT back as it was before that ROM (the text follows "Add-in card ROM at <segment>")
        COND 0xFA, 'F', 0x15, 0, s_nmipar, 'NMI-PA'    ; when: NMI with the RAM parity latch (port 61h bit 7) set
        COND 0xFB, 'F', 0x16, 0, s_nmiio,  'NMI-IO'    ; when: NMI with the I/O channel check latch (port 61h bit 6) set
        COND 0xFC, 'N', 0x00, 0, s_cmos_bad, 'CMOS-B'  ; when: the CMOS checksum is wrong; defaults are loaded
%ifdef ATLAS_CMOS_VERIFY
pc_rtclp:                       ; cmos_post also reports this row itself when the settings were kept (F-5170-LOSTPWR)
%endif
        COND 0xFD, 'N', 0x00, 0, s_rtc_bad, 'RTC-LP'   ; when: the RTC lost power (CMOS 0Dh bit 7 clear); defaults loaded and the clock reset
        COND 0xFE, 'N', 0x00, 0, s_a20no,  'A20-NO'    ; when: the A20 gate would not open through the 8042
        COND 0xE1, 'N', 0x00, 0, s_a20st,  'A20-ST'    ; when: the A20 gate stayed open after the close command
        COND 0xE2, 'N', 0x00, 0, s_a20to,  'A20-TO'    ; when: the 8042 timed out during the A20 test, or during the end-of-POST close (a20_final)
%ifdef M17_NO_FPS1              ; M16 configuration (tools/m17_changes.json): rows E3h-E6h, the M16 boot-time seek; FPS-1 replaces them with D1h-D7h
        COND 0xE3, 'N', 0x00, 0, s_fstmo,  'FD-TMO'    ; when: M16 configuration only (-DM17_NO_FPS1): boot-time floppy seek (Setup option): the controller never raised its interrupt (text follows "Floppy X: ")
        COND 0xE4, 'N', 0x00, 0, s_fsnd,   'FD-NRD'    ; when: M16 configuration only (-DM17_NO_FPS1): boot-time floppy seek: the drive answered NOT READY
        COND 0xE5, 'N', 0x00, 0, s_fst0,   'FD-TK0'    ; when: M16 configuration only (-DM17_NO_FPS1): boot-time floppy seek: track 0 not found
        COND 0xE6, 'N', 0x00, 0, s_fssk,   'FD-SEK'    ; when: M16 configuration only (-DM17_NO_FPS1): boot-time floppy seek: a seek ended in error
%else
        COND 0xD1, 'N', 0x00, 0, s_fptmo,  'FD-CTL'    ; when: cold-boot floppy step test (Setup option): the controller did not answer, or a step command did not complete within 3 s (text follows "Floppy ")
        COND 0xD2, 'N', 0x00, 0, s_fpn0,   'FD-NT0'    ; when: floppy step test: both recalibrates ended without track 0 (drive absent, unpowered, cable or select fault; text follows "Floppy X: ")
        COND 0xD3, 'N', 0x00, 0, s_fps1,   'FD-ST1'    ; when: floppy step test: TRK0 still set at cylinder N (sensor stuck on, or the head does not step)
        COND 0xD4, 'N', 0x00, 0, s_fps0,   'FD-ST0'    ; when: floppy step test: the recalibrate ended, but the drive does not show TRK0 at cylinder 0
        COND 0xD5, 'N', 0x00, 0, s_fpe1,   'FD-ERL'    ; when: floppy step test: TRK0 set above cylinder 0 on the way down (lost step or sensor fault; the cylinder follows the text)
        COND 0xD6, 'N', 0x00, 0, s_fpla,   'FD-LAT'    ; when: floppy step test: TRK0 clear at cylinder 0 after the step-down (missed step or sensor fault)
        COND 0xD7, 'N', 0x00, 0, s_fpwd,   'FD-UNT'    ; when: floppy step test: a Seek End status or an ST3 named another FDC unit
%endif
        COND 0xE7, 'N', 0x00, 0, s_cdnr,   'CD-NRD'    ; when: INT 19h: the CD-ROM is not ready or has no disc; the next boot device is tried
        COND 0xE8, 'N', 0x00, 0, s_cdnb,   'CD-NBT'    ; when: INT 19h: the CD is not bootable (no El Torito); the next boot device is tried
        COND 0xE9, 'N', 0x00, 0, s_zipnb,  'ZIP-NB'    ; when: INT 19h: the Zip disk is not ready or not bootable; the next boot device is tried
        COND 0xEA, 'N', 0x00, 0, s_nobootdev, 'NOBOOT' ; when: INT 18h: no boot device; the machine waits for a key and runs the boot list again through INT 19h (interrupts stay on, so class N: it is not halted by POST)
%ifndef NO_EXC_HANDLERS
%ifndef M17_NO_EXC              ; M16 configuration (tools/m17_changes.json): no rows EBh / ECh
        COND 0xEB, 'F', 0x21, 0, s_exc00,  'EXC-00'    ; when: CPU exception: INT 00h, divide error (DIV / IDIV by zero or quotient too large); the line before it names the faulting CS:IP (src/core/exc.asm)
        COND 0xEC, 'F', 0x22, 0, s_exc06,  'EXC-06'    ; when: CPU exception: INT 06h, invalid opcode (not a 286 instruction, for example a 386 one); the line before it names the faulting CS:IP
%endif
%endif
%ifndef M17_NO_A20CHK           ; M16 configuration (tools/m17_changes.json): no row EDh
        COND 0xED, 'N', 0x00, 0, s_mta20,  'A20-MT'    ; when: the RAM test (B1) found the A20 gate shut before its protected-mode session (it had opened for the probe); CMOS 30h/31h = 0 KB, extended memory not used
%endif
%ifndef M18_NO_RFCHK
        COND 0xD8, 'N', 0x00, 0, s_rfno,   'RFS-NO'    ; when: cold POST: port 61h bit 4 (the refresh request toggle) did not change in 512 reads, about 1 ms (src/core/hwchk.asm)
%endif
%ifndef M18_NO_TICKCHK
        COND 0xD9, 'N', 0x00, 0, s_tickno, 'TICKNO'    ; when: cold POST: the BDA tick (IRQ 0) did not move in about a quarter of a second after the masks opened
%endif
%ifndef M18_NO_PITCHK
        COND 0xDA, 'N', 0x00, 0, s_pit0no, 'PIT-C0'    ; when: cold POST: two latched counts of timer counter 0 about 64 us apart were equal
%endif
%ifndef M18_NO_ROMCS
        COND 0xDC, 'N', 0x00, 0, s_romcs,  'ROM-CS'    ; when: cold POST: the 64 KB at F000:0000 do not sum to 0
%endif
%ifndef M18_NO_CMSZ
        COND 0xDD, 'N', 0x00, 0, s_cmsz,   'CMOSSZ'    ; when: POST: the extended size stored in CMOS 17h/18h differs from the size found (30h/31h); the line gives both and CMOS is updated
%endif
%ifndef M18_NO_RTCRUN
        COND 0xDE, 'N', 0x00, 0, s_rtcst,  'RTC-ST'    ; when: cold POST: the RTC's update-in-progress flag was not seen in over a second (clock stopped)
%endif
%ifdef ATLAS_CMOS_VERIFY
pc_cmosw:                       ; cmos_post reports this row itself (checkpoint, serial line, then its own text): the text is not in the table because
                                ; docs/POST-CODES.md is one table for every board and each text in it must be in every board's image (tests/test_m15_uxp2.py X4b)
        COND 0xDF, 'N', 0x00, 0, 0, 'CMOS-W'   ; when: boards that read CMOS writes back (ibm5170) only, and there WITH a screen line, "CMOS fault: a value just written did not read back. Check the clock chip." (this table's text column cannot carry a text only one board has): after POST wrote its settings, a register in 10h-3Fh (or the top-of-memory code in 3Bh) did not read back as written: the clock chip is failing and a setting may not be kept
%endif
postcond_end:
POSTCOND_N equ (postcond_end - postcond_tab) / POSTCOND_LEN

%ifndef M18_NO_FSER1            ; F-SER-1 (D293 item 2): post_sayp, so a caller's prefix comes after the serial line, not before it
; post_say: SI = message (CS-relative). Prints it; if it is the text of a table condition, does the rest of the list above. Registers kept except AX, SI (as puts); a fatal condition never returns.
post_say:
        push di
        xor di, di              ; no prefix
        call post_sayp
        pop di
        ret

; post_sayp: post_say with DI = a prefix (CS-relative, 0-terminated; 0 = none). Checkpoint, then the serial line, then the prefix and the message on one
; text line, so the POSTERR line never splits the COM1 copy of that line (F-SER-1). Registers kept except AX, SI (as puts); a fatal condition never returns.
post_sayp:
        push bx
        push cx
%ifdef NO_B3_TABLE
        jmp .txt                ; RED: the table is bypassed, every failure path is a plain message again
%endif
        mov bx, postcond_tab
        mov cx, POSTCOND_N
.f:     cmp [cs:bx + 4], si
        je .hit
        add bx, POSTCOND_LEN
        loop .f
.txt:   call .say
        pop cx
        pop bx
        ret
.hit:
%ifndef BUG_B3_NOCP
        mov al, [cs:bx]
        out 0x80, al
%endif
%ifndef BUG_B3_NOSER
        call post_ser
%endif
        call .say
%ifdef POST_SCREEN
        mov al, 3
        cmp byte [cs:bx + 1], 'F'
        jne .mk
        inc ax
.mk:    call ps_say             ; 0.94: the line in its colour, and what to try
%endif
        cmp byte [cs:bx + 1], 'F'
        jne .nf
%ifndef BUG_B3_FATAL_RETURNS
        mov al, [cs:bx + 2]
        jmp post_fatal
%endif
.nf:    pop cx
        pop bx
        ret
.say:   test di, di             ; the prefix (if any), then the message, both through puts
        jz .m
        push si
        mov si, di
        call puts
        pop si
.m:     jmp puts
%else
; post_say: SI = message (CS-relative). Prints it; if it is the text of a table condition, does the rest of the list above. Registers kept except AX, SI (as puts); a fatal condition never returns.
post_say:
%ifdef NO_B3_TABLE
        jmp puts                ; RED: the table is bypassed, every failure path is a plain message again
%endif
        push bx
        push cx
        mov bx, postcond_tab
        mov cx, POSTCOND_N
.f:     cmp [cs:bx + 4], si
        je .hit
        add bx, POSTCOND_LEN
        loop .f
        pop cx
        pop bx
        jmp puts
.hit:
%ifndef BUG_B3_NOCP
        mov al, [cs:bx]
        out 0x80, al
%endif
%ifndef BUG_B3_NOSER
        call post_ser
%endif
        call puts
        cmp byte [cs:bx + 1], 'F'
        jne .nf
%ifndef BUG_B3_FATAL_RETURNS
        mov al, [cs:bx + 2]
        jmp post_fatal
%endif
.nf:    pop cx
        pop bx
        ret
%endif

; The serial line: CRLF "POSTERR " code " " class " " id CRLF, through the POST mirror (silent when the mirror is off). BX = table entry. Keeps everything.
post_ser:
        pusha
        mov al, 13
        call post_mirror
        mov al, 10
        call post_mirror
        mov si, s_posterr
        call .s
        mov al, [cs:bx]
        mov ah, al
        shr al, 4
        call .h
        mov al, ah
        and al, 15
        call .h
        mov al, ' '
        call post_mirror
        mov al, [cs:bx + 1]
        call post_mirror
        mov al, ' '
        call post_mirror
        lea si, [bx + 6]
        mov cx, 6
.i:     mov al, [cs:si]
        call post_mirror
        inc si
        loop .i
        mov al, 13
        call post_mirror
        mov al, 10
        call post_mirror
        popa
        ret
.s:     cs lodsb
        test al, al
        jz .r
        call post_mirror
        jmp .s
.r:     ret
.h:     add al, '0'
        cmp al, '9'
        jbe .o
        add al, 7
.o:     jmp post_mirror
s_posterr: db 'POSTERR ', 0

; post_fatal_early: AL = condition code; no stack, RAM or video is assumed. Checkpoint, then the beeps of that table entry. Never returns.
post_fatal_early:
        mov ah, al
        mov bx, postcond_tab
.l:     cmp [cs:bx], ah
        je .h
        add bx, POSTCOND_LEN
        cmp bx, postcond_end
        jb .l
        mov al, 0x11            ; not in the table (cannot happen; the test checks every caller): 1 long, 1 short
        jmp post_fatal
.h:
%ifndef BUG_B3_NOCP
        mov al, ah
        out 0x80, al
%endif
        mov al, [cs:bx + 2]
        jmp post_fatal

; Counted delay of AX... no stack, no call: BX = units of about 44 ms at 12 MHz (65536 iterations of LOOP).
%macro DLY 1
        mov bx, %1
%%o:    xor cx, cx
%%i:    loop %%i
        dec bx
        jnz %%o
%endmacro
%macro SPK 1
        in al, 0x61
%if %1
        or al, 3
%else
        and al, 0xFC
%endif
        out 0x61, al
%endmacro
; post_fatal: AL = (long << 4) | short. Interrupts off, no stack, never returns: the pattern, a pause, the pattern ...
post_fatal:
        cli
        mov ah, al
.cycle:
%ifndef BUG_B3_NOBEEP
        mov al, 0xB6            ; PIT channel 2, mode 3, 1193 = about 1 kHz
        out 0x43, al
        mov al, 0xA9
        out 0x42, al
        mov al, 0x04
        out 0x42, al
%endif
        mov dh, ah
        shr dh, 4
.lg:    test dh, dh
        jz .sh0
%ifndef BUG_B3_NOBEEP
        SPK 1
%endif
        DLY 9
        SPK 0
        DLY 3
        dec dh
        jmp .lg
.sh0:   mov dl, ah
        and dl, 15
.sh:    test dl, dl
        jz .gap
%ifndef BUG_B3_NOBEEP
        SPK 1
%endif
        DLY 3
        SPK 0
        DLY 3
        dec dl
        jmp .sh
.gap:   DLY 30
        jmp .cycle
