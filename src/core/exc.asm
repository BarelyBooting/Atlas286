; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M17 T1-1 (D121): a report-and-halt handler for the two CPU exceptions a real-mode 286 program can raise by accident. Own code (D2), written from the
; Intel 80286 documentation: interrupt 0 (divide error: DIV / IDIV by zero or a quotient too large) and interrupt 6 (invalid opcode) are FAULTS, so the CS:IP the CPU pushes is
; the address of the faulting instruction itself, not of the next one. Before T1-1 both vectors held dummy_int (IRET), which went straight back to that instruction: a
; silent loop for ever (M15 iron T1, the FDSWEEP hang: a 386 `0F 82` jump on the PB686; docs/M15-IRON-2026-10-18.md in the M15 records).
;
; WHAT IT DOES, once, with interrupts off, no recovery and no retry:
;   1. ser_init again (the POST serial set-up): COM1 at the Setup rate (CMOS 3Ch; 5 = mirror off: screen only), 8N1, and the POST mirror on, because a program may have
;      changed the UART and the mirror is off once POST is over (the same reason as nmi_report, M14 E1). Then NMI is masked at port 70h for the halt.
;   2. one line, on the screen and on COM1 (putc: INT 10h teletype + the POST mirror):  "CPU exception vvh at ssss:oooo"  (vv = 00 or 06, ssss:oooo = the faulting instruction)
;   3. what post_say does for the B3 table row (src/core/postcodes.asm), here, without its last jump: checkpoint EBh (EXC-00) or ECh (EXC-06) to port 80h, the line
;      "POSTERR EB F EXC-00" / "POSTERR EC F EXC-06" to COM1 (post_ser), the text (puts).
;   4. M17 (D129, 2026-10-22): the row's beep pattern EXACTLY EXC_BEEPS = 3 times (EXC-00 21h: 9 speaker-on writes; EXC-06 22h: 12), NMI masked again, CLI, then
;      exc_halt: HLT / JMP exc_halt, for ever. A program's INT 10h may return with IF set (RETF 2), so the CLI here is needed, not only the CPU's at the exception.
;      Until D129 step 3 was post_say itself, which as class F ended in the shared post_fatal: the pattern for ever. post_fatal and the table are unchanged; D129
;      leaves bounding every class F to its own decision. The rows stay class F (docs/POST-CODES.md: they halt).
; The stack is the faulting program's (a few dozen bytes). Nothing here returns.
;
; ORDER. install_vectors (POST 08, src/core/svc.asm vec_table) stores 00h and 06h with the other owned vectors, before the option-ROM scan; Atlas never writes them again, so an
; option ROM, DOS, HIMEM or any program that hooks INT 00h or INT 06h later replaces these handlers as before (DOS installs its own INT 00h).
; LOADALL: 0F 05 is a valid 286 instruction (HIMEM 2.06 and OS/2 1.x execute it directly), so it never raises INT 06h and needs no special case here.
; NOT DONE: INT 0Dh (segment overrun / general protection in real mode) keeps dummy_int; the T1-1 plan names 00h and 06h only.
; RED: -DNO_EXC_HANDLERS builds the old behaviour (both vectors dummy_int, no rows EBh / ECh, none of the bytes below). tests/test_t1_exc.py drives both.
; M17_NO_EXC (M16 configuration, tools/m17_changes.json) removes the same three pieces, here, in postcodes.asm and in svc.asm: the M16 code.
%ifndef NO_EXC_HANDLERS
%ifndef M17_NO_EXC
exc00:  mov bl, 0x00
        mov si, s_exc00
        jmp short exc_go
exc06:                          ; D141 (the owner, 2026-10-23; finding M17-R1, measured on the PB686): a program's shutdown reset (8042 FEh, CMOS 0Fh 05h/0Ah) taken with
                                ; A20 closed fetches its first instruction at EFFFF0h (FFFFF0h with address line 20 masked), which reads FFh on the PB686: the CPU takes
                                ; INT 06h with F000:FFF0 saved. M16's dummy_int returned there and the reset went on through the ROM's jump; so does this, for that one
                                ; frame only. F000:FFF0 holds a valid jump, so no genuine invalid opcode is ever reported at exactly that CS:IP.
%ifndef BUG_M17_EXC_NORESET    ; RED fixture: no reset-vector check (exc06 as at 708cf3e)
        push bp
        mov bp, sp              ; SS:BP+2 -> IP, CS, FLAGS of the fault
        cmp word [bp + 2], 0xFFF0
        jne .ud
%ifndef BUG_M17_EXC_IPONLY     ; RED fixture: the IP alone decides
        cmp word [bp + 4], 0xF000
        jne .ud
%endif
        pop bp
        iret                    ; the reset vector: back to F000:FFF0 with a real-mode CS, where the ROM's jump runs
.ud:    pop bp
%endif
        mov bl, 0x06
        mov si, s_exc06
exc_go: cli
        cld
        mov bp, sp              ; SS:BP -> IP, CS, FLAGS of the faulting instruction
        call ser_init
%ifndef BUG_M17_EXC_NONMI      ; RED fixture: no NMI masking (ser_init's CMOS reads end in nmi_rest, which unmasks NMI after POST)
%ifdef M19_BASEMEM
        PV mov byte [NMI_FLG], 0        ; M19: this handler never returns, so the flag says masked: nmi_rest (the end of every CMOS read) unmasks NMI when NMI_FLG = 1.
                                        ; With -DM19_NO_PRIVLOC every block access is such a CMOS read; the default locator (F-5170-PRIVLOC) touches no port
%endif
        mov al, 0x8D            ; NMI masked (index bit 7), RTC index back at 0Dh: nothing interrupts the halt
        out 0x70, al
%endif
        push si
        mov si, s_exc1
        call puts
        mov al, bl
        call print_hex
        mov si, s_exc2
        call puts
        mov ax, [ss:bp + 2]     ; CS
        call print_hex_w
        mov al, ':'
        call putc
        mov ax, [ss:bp]         ; IP
        call print_hex_w
        pop si
        mov bx, postcond_tab    ; D129: post_say's table hit, without its jump to post_fatal
.f:     cmp [cs:bx + 4], si
        je .hit
        add bx, POSTCOND_LEN
        cmp bx, postcond_end
        jb .f
        jmp post_say            ; no row (cannot happen: test_b3 S6 checks the wiring): the B3 path as before
.hit:   mov al, [cs:bx]
        out 0x80, al
        call post_ser
        call puts
%ifdef POST_SCREEN
        mov al, 4
        call ps_say
%endif
        mov ah, [cs:bx + 2]     ; the pattern: long << 4 | short
        mov di, EXC_BEEPS
        mov al, 0xB6            ; PIT channel 2, mode 3, 1193 = about 1 kHz (as post_fatal)
        out 0x43, al
        mov al, 0xA9
        out 0x42, al
        mov al, 0x04
        out 0x42, al
.cyc:   mov dh, ah
        shr dh, 4
.lg:    test dh, dh
        jz .sh0
        SPK 1
        DLY 9
        SPK 0
        DLY 3
        dec dh
        jmp .lg
.sh0:   mov dl, ah
        and dl, 15
.sh:    test dl, dl
        jz .gap
        SPK 1
        DLY 3
        SPK 0
        DLY 3
        dec dl
        jmp .sh
.gap:
%ifdef BUG_M17_EXC_BEEPFOREVER  ; RED fixture: the shared post_fatal after the report, the pattern for ever (the code before D129)
        mov al, ah
        jmp post_fatal
%endif
        dec di
        jz .done
        DLY 30
        jmp .cyc
.done:
%ifndef BUG_M17_EXC_NONMI
        mov al, 0x8D            ; NMI masked again just before the halt (nothing after it writes port 70h)
        out 0x70, al
%endif
%ifndef BUG_M17_EXC_NOCLI      ; RED fixture: no CLI before the HLT
        cli
%endif
exc_halt:                       ; the terminal state: tests/test_m17_exc.py stops here and checks that nothing else ever runs
        hlt
%ifdef BUG_M17_EXC_RETURN      ; RED fixture: IRET after the HLT, back to the faulting instruction
        iret
%else
        jmp short exc_halt
%endif
EXC_BEEPS equ 3                 ; D129: the pattern exactly three times
s_exc1: db 13, 10, 'CPU exception ', 0
s_exc2: db 'h at ', 0
s_exc00: db 13, 10, 'Divide error - system halted. Restart the machine.', 13, 10, 0
s_exc06: db 13, 10, 'Invalid opcode (not a 286 instruction) - system halted. Restart the machine.', 13, 10, 0
%endif
%endif
