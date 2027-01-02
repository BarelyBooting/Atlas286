; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M9a: the AT reset contract. Own code, written from the public AT conventions and docs/research
; windows-1-to-3.11-bios-requirements.md (R) sections 3, 6, 7, 36, 37, 48. No vendor bytes (D2).
;  - shut_dispatch: CMOS shutdown byte 0Fh, consumed at the very first instruction of POST (R 3.2, 37, 48.1, 48.2)
;  - cpu_reset: 8042 FEh pulse, fallback = shutdown by triple fault (null IDT); never touches A20 (R 36)
;  - INT 15h 87h block move, 89h switch to protected mode, 83h/86h RTC waits, IRQ8 handler, 4Fh default hook
; BDA scratch (segment 40h, zeroed at POST): 98h dword user-flag pointer, 9Ch dword microseconds left, A0h wait flag
; (bit 0 = armed, bit 7 = elapsed), A1h = 1 when 87h turned A20 on and must turn it off again on the 09h return.
; 40:67 (word) / 40:69 (word) are SP / SS for shutdown 09h and, as one dword, the jump target for 05h/06h-08h/0Ah.
RTC_PTR equ 0x98
RTC_CNT equ 0x9C
RTC_FLG equ 0xA0
; A20_FLG, NMI_FLG, A20_RES, SYSF_REC, FPU_FLG: private bytes, all in src/core/priv.inc (M9d2: in the private block at the top of conventional memory, never in the BDA)

; M17 B2-03 (D143 T-08, finding B2-1): DMA_END_MASK masks the master 8237's channels 0-3 at the hand-off to INT 19h (every vendor image read leaves 0, 1 and 3 masked
; at that point; POST's own `out 0Fh, 0` leaves all four open). One write-all-masks to port 0Fh; the slave (channel 4 cascade open, 5-7 masked) and the PIC masks are not
; touched. Channel 2 is unmasked again by the floppy path's own setup (fd_dma) for each transfer. Expanded once by POST before INT 19h and once by shutdown 04h before its
; INT 19h. Uses AL only; needs no stack. -DM17_NO_DMAMASK restores the M16 bytes.
%macro DMA_END_MASK 0
%ifndef M17_NO_DMAMASK
%ifdef BUG_M17_DMA_ONE          ; M17 RED: channel 0 only (single-mask write)
        mov al, 0x04
        out 0x0A, al
%elifdef BUG_M17_DMA_SLAVE      ; M17 RED: the slave is written too (its channel 4, the cascade, ends masked)
        mov al, 0x0F
        out 0x0F, al
        out 0xDE, al
%elifdef BUG_M17_DMA_PIC        ; M17 RED: a PIC mask write rides along
        mov al, 0x0F
        out 0x0F, al
        out 0x21, al
%else
        mov al, 0x0F            ; masks 0-3 (write-all-masks; bit set = masked)
        out 0x0F, al
%endif
%endif
%endmacro

; M14 (G2): POST's 8259 programming as two macros, defined here because this file is assembled before post.asm. POST expands both where it always
; ran them (same bytes as M13); shutdown 05h (A3) expands PIC_INIT and shutdown 04h (A24) expands both, so the three copies come from one text.
; PIC_INIT: ICW1-ICW4 on both chips (bases 08h/70h, cascade on IRQ2, 8086 mode), then every IRQ masked. Uses AL only; needs no stack.
%macro PIC_INIT 0
%ifdef BUG_PIC_ICW1             ; M12-PIC RED: ICW1 = level-triggered
        mov al, 0x19
%else
        mov al, 0x11
%endif
        out 0x20, al
%ifndef BUG_PIC_NOSLAVE         ; M12-PIC RED: slave 8259 never initialised
        out 0xA0, al
%endif
%ifdef BUG_PIC_BASE             ; M12-PIC RED (tests/test_m12_pic.py): master vector base 09h
        mov al, 0x09
%else
        mov al, 0x08
%endif
        out 0x21, al
        mov al, 0x70
        out 0xA1, al
        mov al, 0x04
        out 0x21, al
%ifdef BUG_PIC_ICW3             ; M12-PIC RED: slave cascade identity 3
        mov al, 0x03
%else
        mov al, 0x02
%endif
        out 0xA1, al
%ifdef BUG_PIC_ICW4             ; M12-PIC RED: ICW4 without 8086 mode
        mov al, 0x00
%else
        mov al, 0x01
%endif
        out 0x21, al
        out 0xA1, al
        mov al, 0xFF
        out 0x21, al
        out 0xA1, al
%endmacro
; POST_END_MASKS: the masks POST opens at its end: IRQ0 (tick), IRQ1 (keyboard), IRQ6 (floppy builds), the cascade IRQ2 (M17 B1-04, T-04: whenever the slave exists,
; which on every Atlas board is always: PIC_INIT programs it), then fpu_unmask (slave: IRQ9 always, D145, the INT 71h redirect; IRQ13 only when FPU_FLG says a 287 answered). Every other slave line stays masked:
; each is opened by whoever claims it (RTC waits open IRQ8, drivers theirs). Needs a stack (fpu_unmask is a call). Clobbers AL.
%macro POST_END_MASKS 0
%ifndef M17_NO_IRQ2CASCADE
%ifdef ATLAS_FLOPPY
        mov al, 0xB8            ; unmask IRQ0 (tick), IRQ1 (keyboard), IRQ2 (cascade), IRQ6 (floppy)
%else
        mov al, 0xF8            ; unmask IRQ0 (tick), IRQ1 (keyboard), IRQ2 (cascade)
%endif
%else
%ifdef ATLAS_FLOPPY
        mov al, 0xBC            ; unmask IRQ0 (tick), IRQ1 (keyboard), IRQ6 (floppy)
%else
        mov al, 0xFC            ; unmask IRQ0 (tick), IRQ1 (keyboard)
%endif
%endif
%ifdef BUG_PIC_MASK             ; M12-PIC RED: timer left masked after POST (keyboard open)
        mov al, 0xFE
%endif
        out 0x21, al
        call fpu_unmask         ; M9b: IRQ13 with a 287; M17 B1-04: IRQ9 always
%endmacro
SHUT_DRAIN_N equ 16             ; A3: at most this many bytes taken from the 8042 output buffer on 05h
SHUT_QUIET   equ 10000          ; A3: status polls that count as a quiet window, about 10 ms at roughly 1 us per ISA read (int13.asm's own figure)

; The segment registers of a shutdown 09h frame (0.95): DS in the lowest word, ES above it, then POPA and IRET. Measured, not read in a listing: a program that
; resets the CPU itself (OS/2 1.30.1) builds that frame, and a boot-sector probe gets that order from the emulator's stock AT BIOS. Atlas took ES first, so OS/2
; came back from every mode switch with the two exchanged and hung on its install disk. INT 15h 87h returns through the same code and pushes in step. No bytes added.
%macro S09_PUSH 0
%ifndef M19_NO_S09ORDER
        push es
        push ds
%else
        push ds
        push es
%endif
%endmacro
%macro S09_POP 0
%ifndef M19_NO_S09ORDER
        pop ds
        pop es
%else
        pop es
        pop ds
%endif
%endmacro

; Entered from POST with AL = CMOS 0Fh (non-zero), CMOS index 0Fh selected, NMI masked, IF=0, DF=0.
; Nothing here may touch the PIC masks/programming, the 8042, video, or RAM other than what a path names. (M14: the 05h path names the 287 reset, the
; 8259s and a bounded 8042 drain; the 04h path the 287 reset, POST's ICW text and POST's end masks; see .s5 and .s4.)
shut_dispatch:
        mov ah, al
%ifdef COUNT_SHUT                      ; M9c diagnostic build only (not in any candidate): M9d2: private block bytes PRIV_SEG:0200 = count of 09h, 0201 = 0Ah, 0202 = 05h, 0203 = any other code (read by SHUTCNT.COM from 9FC0:0200; DIAGNOSTIC ONLY, never the BDA)
        PSEG bx
        mov ds, bx
        mov bx, 0x203
        cmp ah, 9
        jne .c1
        mov bx, 0x200
.c1:    cmp ah, 0x0A
        jne .c2
        mov bx, 0x201
.c2:    cmp ah, 5
        jne .c3
        mov bx, 0x202
.c3:    inc byte [bx]
%endif
%ifndef BUG_NOCLEAR
        xor al, al
        out 0x71, al            ; consume the code: a later reset must not be read as this one
%endif
        cmp ah, 9
        je .s9
        cmp ah, 4
        je .s4
        cmp ah, 5
        je .s5
        cmp ah, 6
        jb .unk
        cmp ah, 0x0A
        ja .unk                 ; 06h-08h and 0Ah: jump through 40:67, no EOI (06h-08h: our reading, docs/M9a.md)
.jmp40:
%ifdef BUG_EOI_ON_0A
        mov al, 0x20
        out 0x20, al
%endif
%ifdef BUG_B4_SHUTSTACK
        xor ax, ax
        mov ds, ax
        PV cmp byte [NMI_FLG], 1      ; M9b: POST was over: NMI back on (DS = 0). RED fixture: PV pushes, and SS:SP is still 0000:0000 after the CPU reset
        jne .j1
%else
        PSEG_DS_NS                    ; B4: the same test WITHOUT the stack. PV pushes two words with SS:SP = 0000:0000 (the state after an 8042 / triple-fault reset), which leaves
                                      ; 9FC0h and 0 in 0000:FFFC-FFFF, i.e. in a running program's memory: a resume from protected mode (05h, 0Ah) must not write RAM it does not own.
        cmp byte [NMI_FLG], 1         ; M9b: POST was over: NMI back on
        jne .j1
%endif
        mov al, 0x0D
        out 0x70, al
.j1:
%ifndef BUG_B4_SHUTSTACK
        xor ax, ax
        mov ds, ax
%endif
        jmp far [0x467]
.unk:   jmp entry.norm          ; 01h-03h, 0Bh-FFh: not ours, a normal POST (the byte is already clear)
.s5:    mov al, 0x20            ; end of interrupt (slave first, then master), then jump
        out 0xA0, al
        out 0x20, al
%ifndef M14_NO_G2
; M14 A3 (D69 item 2, reverses M9a R1b): the caller gets the PC/AT state back, as the IBM AT does on 05h. Stackless (SS:SP mean nothing after the reset).
; 1. the 287 is reset (OUT F1h, the owner's 4.2 ruling, the D44 path); 2. both 8259s are programmed again with POST's own ICW text (bases 08h/70h) and every
; IRQ is masked: the caller opens what it needs; 3. the 8042 output buffer is emptied, bounded: a byte is taken whenever one waits, a window of
; SHUT_QUIET polls with nothing arriving ends it, and SHUT_DRAIN_N bytes end it whatever happens (a keyboard that never stops cannot hold the resume).
; 09h and 0Ah stay quiet (D69).
; M18 SV-12 (D172, the owner's AR-7, amending D69 item 2; tools/m18_changes.json): step 2 is gone. The 8259s are NOT programmed again: the caller gets its own PIC
; bases and masks back (a caller that remapped the PICs keeps its map), after the EOIs above. -DM18_NO_SV12 builds the D69 item 2 behaviour (PIC_INIT, all masked).
; The guard of D172 found no observed failure behind D69 item 2 (it followed the IBM 15NOV85 and PB686 Phoenix images). E1 runs after M18 take this new path.
        xor al, al
        out 0xF1, al
%ifdef M18_NO_SV12
        PIC_INIT
%endif
        mov dl, SHUT_DRAIN_N
.s5q:   mov cx, SHUT_QUIET
.s5p:   in al, 0x64
        test al, 1
        jnz .s5b
        loop .s5p
        jmp .jmp40              ; a quiet window: the buffer is empty
.s5b:   in al, 0x60
%ifdef BUG_SHUT_DRAIN_UNBOUNDED
        jmp .s5q                ; RED fixture (A3): no byte bound, like the stock PB686 drain: a keyboard that never stops holds the resume for ever
%endif
        dec dl
        jnz .s5q
        jmp .jmp40              ; the bound: SHUT_DRAIN_N bytes taken
%endif
%ifdef BUG_REINIT_PIC_ON_05
        mov al, 0x11
        out 0x20, al
        mov al, 0x08
        out 0x21, al
        mov al, 0x04
        out 0x21, al
        mov al, 0x01
        out 0x21, al
        mov al, 0xFF
        out 0x21, al
%endif
%ifdef M14_NO_G2
        jmp .jmp40              ; reached only without the M14 A3 block above (whose drain ends in its own jumps)
%elifdef M18_NO_SV12
        jmp .jmp40              ; M18 SV-12: unreachable in this build (F000:42DE in 2c4d781); kept only so M18_NO_SV12 builds the M17 bytes
%elifdef BUG_REINIT_PIC_ON_05
        jmp .jmp40              ; the RED fixture above must not fall into .s4
%endif
.s4:    mov ax, 0x30            ; boot straight away: POST's own stack, the IVT and BDA as they are
        mov ss, ax
        mov sp, 0x100
%ifndef M14_NO_G2
; M14 A24 (dec 16): 04h boots, so it leaves the 8259s as POST's end leaves them, not as the dead session did. EOI slave then master (an in-service bit
; of that session would block its line; ICW1 is not trusted to clear it), the 287 reset, POST's ICW text (everything masked), then POST's end-of-POST
; masks. Unlike 05h (D69: all masked, the caller opens what it wants), INT 19h opens no mask, so a DOS booted here would find IRQ0 and IRQ1 closed.
; fpu_unmask reads FPU_FLG, which is POST scratch and was zeroed before the last INT 19h: it is set again for that call from the probe answer POST left
; in the equipment word (40:10 bit 1) and zeroed after it. No port 61h pulse (optional in the spec; the IOCHK path is E1's, not changed here).
        mov al, 0x20
        out 0xA0, al
        out 0x20, al
        xor al, al
        out 0xF1, al
        PIC_INIT
%ifndef BUG_04_NO_MASKS                 ; RED fixture (A24): the re-init without the mask restore
        mov ax, 0x40
        mov ds, ax
        mov al, [0x10]
        shr al, 1
        and al, 1
        PV mov [FPU_FLG], al
        POST_END_MASKS
        PV mov byte [FPU_FLG], 0
%ifdef POST4_ON
%ifndef M19_NO_CARD04
        call opt_irq_open       ; 0.95: a disk card's line too, or INT 19h below cannot read its disk
%endif
%endif
%endif
%endif
%ifndef BUG_M17_DMA_NO04       ; M17 RED: the shutdown 04h path without the DMA mask
        DMA_END_MASK            ; M17 B2-03: INT 19h follows. Known gap (0.95): a bus-master card on channel 0-3 loses its channel here. The 8237's mask cannot
                                ; be read back, so what the card's ROM opened is not known; channels 5-7 are left alone
%endif
        xor ax, ax
        mov ds, ax
        PV cmp byte [NMI_FLG], 1      ; M9b: POST was over: NMI back on (DS = 0)
        jne .j4
        mov al, 0x0D
        out 0x70, al
.j4:    sti
        int 0x19
        jmp halt
.s9:    xor ax, ax              ; return from protected mode: SS:SP from 40:69/67, then DS, ES, POPA, IRET (S09_POP)
        mov ds, ax
        mov ss, [0x469]
        mov sp, [0x467]
; M18 SV-10 (D252, the owner's AR-71, 2026-10-30; recorded, not fixed). The invariant: A20_FLG is set only inside INT 15h 87h (.a20set below) and is 0 on any
; direct shutdown-09h entry (a program that resets the CPU itself, as OS/2 1.0 does, without calling 87h). A direct entry therefore restores its frame and
; leaves A20 as it found it, as the IBM AT's does (tests/test_m9a.py R5d). Only a corrupted private block (A20_FLG reading 1) makes a direct entry close A20:
; a documented deviation for 1.0 (docs/1.0-USER-NOTES-DRAFT.md, beside SV-27).
        PV cmp byte [A20_FLG], 1
%ifndef BUG_M15_PMCLN_CLOSEALL          ; RED fixture (PM-R7): close A20 even when the caller had it open (A20_FLG = 0)
        jne .n9
%endif
        PV mov byte [A20_FLG], 0
%ifndef BUG_87_NO_A20_RESTORE
        xor al, al              ; 87h turned A20 on: turn it off again (A20 only, no 8042 reset)
        call kbc_a20
%ifndef M15_NO_PMCLN
; M15 PMCLN (contract section 8 (1), D72 N2 rule): success only if the cleanup succeeded. A close the 8042 did not take (kbc_a20 CF) is returned in the caller's
; frame (SS:SP = the 87h frame, see bm87): CF = 1, and AH = 03h (the A20 class of this service) unless the move already set an answer (01h latch, 02h fault).
; IF stays the caller's: the IRET below reloads the caller's FLAGS. BP is free: POPA restores it.
        jnc .n9
        mov bp, sp
        or byte [bp + 24], 1
        cmp byte [bp + 19], 0
        jne .n9
        mov byte [bp + 19], 3
%endif
%endif
.n9:
        PV cmp byte [NMI_FLG], 1      ; M9b: POST was over: NMI back on (DS = 0)
        jne .j9
        mov al, 0x0D
        out 0x70, al
.j9:    S09_POP
        popa
        iret

; 8042 pulse reset. Never returns. Waits for the input buffer, then FEh. If the CPU is still running after ~5 ms the 8042 did not pulse:
; shutdown by triple fault instead (a null IDT and an exception; the AT's shutdown cycle also resets the CPU). The 8042 output port (A20) is not written.
; M13 (RD3, D67(3)): two entries. cpu_reset_post (POST: the extended-memory probe, the RAM test; Setup's save) first drains the output buffer (an unread byte
; stalls the pulse on some 8042 models, M4; nothing reads keys there). cpu_reset (the INT 15h 87h return) reads NOTHING from the 8042: a byte waiting there
; is a key for INT 09h (its IRQ 1 stays pending across the CPU reset); dropping it could leave Shift/Ctrl/Alt stuck. If such a byte did stall the pulse,
; the triple-fault fallback resets the CPU ~5 ms later.
cpu_reset_post:
        CS_RESET_PRE            ; the chipset's step before a CPU reset that POST follows (src/chipset/<chipset>/ops.inc); not in cpu_reset: the 87h return belongs to a program
        xor cx, cx
.i:     in al, 0x64
        test al, 2
        loopnz .i
        in al, 0x64
        test al, 1
        jz cpu_reset.f
        in al, 0x60
        jmp short cpu_reset.f
cpu_reset:
        xor cx, cx
.i:     in al, 0x64
        test al, 2
        loopnz .i
%ifdef BUG_KBC_RMW_RUNTIME
        in al, 0x64             ; RED fixture (M13 RD3): the M12 cpu_reset, which dropped a waiting key at every 87h return
        test al, 1
        jz .f
        in al, 0x60
%endif
.f:     mov al, 0xFE
        out 0x64, al
        xor cx, cx
.w:     loop .w
.tf:    lidt [cs:null_idt]      ; (cpu_reset.tf: the fallback; tests/test_m13_tierb.py T2 watches for it)
        int3
.h:     hlt
        jmp .h
null_idt: dw 0, 0, 0

; AL = 1 if A20 is passed, 0 if address bit 20 wraps (FFFF:0010 reads the same as 0000:0000, with the word flipped as well).
; IF must be 0 (touches the INT 0 vector for two instructions). Clobbers AX, DX.
; F-5170-EXTHOLD (2026-12-28): on the discrete board (ATLAS_EXTHOLD, src/chipset/discrete/ops.inc: a 5170) nothing need answer at 1 MB. A data bus that only keeps its last word then gave back the word
; just read from 0000:0000, both compares matched, and POST called a good gate "WILL NOT OPEN" (shown on a CPU model, tests/test_m21_extbus.py; not measured on
; a 5170). So the complement is driven on the bus, by a push and a pop, before each read of FFFF:0010. A closed gate still reads the real word.
%macro A20_DRIVE 0
%ifdef ATLAS_EXTHOLD
%ifndef M19_NO_EXTHOLD          ; tools/m19_changes.json: the word is compared straight away, as before
        not ax
        push ax
        pop ax
        not ax
%endif
%endif
%endmacro
a20_test:
        push ds
        push es
        xor ax, ax
        mov ds, ax
        dec ax
        mov es, ax
        mov ax, [0]
        mov dx, ax
        A20_DRIVE
        cmp ax, [es:0x10]
        jne .on
        not ax
        mov [0], ax
        A20_DRIVE
        cmp ax, [es:0x10]
        mov [0], dx
        jne .on
        xor ax, ax
        jmp short .r
.on:    mov ax, 1
.r:     pop es
        pop ds
        ret

%ifndef M17_NO_A20CHK
; M17 B1-01 (D143 1A item 3; D155 A, 2026-10-24): wait until the gate reads OPEN. CF clear once it does, CF set if it does not in 256 tries.
; Each try first READS 0000:0000 and FFFF:0010 (linear 100000h with the gate open, 000000h with address bit 20 wrapping). They differ: the gate is open
; and nothing is written. They match (the gate wraps, or 100000h happens to hold the vector-0 word): write test on A20W_SCR, never the IVT. X (FFFFh) to
; 0000:A20W_SCR, NOT X (0000h) to FFFF:A20W_SCR+10h; 0000:A20W_SCR then reads X (open) or NOT X (closed), and is put back at once (MOVs keep the flags).
; D155: CLI does not mask NMI, and a fault inside the window would vector through a broken vector 0; the IVT is now never written here.
; A20W_SCR = 0000:0700, the null descriptor of the protected-mode GDT that both callers build at 0000:0700 right after a gate seen open (ext_probe: 12
; words from 0700h zeroed; mt_pm: 20 words), so the word is Atlas's own POST scratch at both sites, below 64 KB, outside the IVT (0-3FFh), the BDA
; (400-4FFh), the 0:05xx RAM-test and parked words, POST's stack and the private block; its value is put back on the shut-gate path (the GDT is never
; built then). IF = 0 and NMI masked at both callers (ext_probe, mt_pm). The read of FFFF:0010 is the same word the probe reads first with NMI masked.
; An open gate seen by the write test leaves 0000h at 100700h. Clobbers AX, DX. a20_test is not changed (INT 15h 87h, kbc_speed and a20_post use it).
%ifdef BUG_M17_A20CHK_IVTPROBE
A20W_SCR equ 0                  ; RED fixture (D155 A): the write test on the INT 0 vector again (the 52acb2a target)
%else
A20W_SCR equ 0x700
%endif
a20_wopen:
        push ds
        push es
        push cx
        xor ax, ax
        mov ds, ax
        dec ax
        mov es, ax              ; ES = FFFFh
        mov dx, [A20W_SCR]
        mov cx, 0x100
.l:
%ifndef BUG_M17_A20CHK_NOREAD   ; RED fixture (D155 A): no read first, the write test runs with the gate open too
        mov ax, [0]
        cmp ax, [es:0x10]       ; read first (D155 A): 0000:0000 against FFFF:0010
%ifdef BUG_M17_A20CHK_WAITCLOSED
        je .op                  ; RED fixture: the sense inverted, it waits for the gate CLOSED
%else
        jne .op                 ; they differ: open, nothing written
%endif
%endif
        mov ax, es              ; X = FFFFh
        mov [A20W_SCR], ax
        mov [es:A20W_SCR + 0x10], ds    ; NOT X (DS = 0000h) at FFFF:A20W_SCR+10h
        cmp [A20W_SCR], ax      ; X: the write went above 1 MB, the gate is open
%ifndef BUG_M17_A20CHK_NORESTORE ; RED fixture: the scratch word stays as the test left it
        mov [A20W_SCR], dx      ; put back at once; MOV keeps the flags
%endif
%ifdef BUG_M17_A20CHK_WAITCLOSED
        jne .op
%else
        je .op
%endif
        loop .l
        stc
        jmp short .r
.op:    clc
.r:     pop cx
        pop es
        pop ds
        ret
%endif

; ES:BX-style linear address helper: AX = seg -> DL:AX = seg * 16 + 0 (AX unchanged high byte folded into DL). In: AX = segment.
seg2lin:
        mov dl, ah
        shr dl, 4
        shl ax, 4
        ret

; ---- INT 15h AH=87h: block move. CX = words (<= 8000h), ES:SI -> 30h-byte table (R 6):
;   00 dummy, 08 GDT image (BIOS fills), 10 source, 18 destination, 20 BIOS code (BIOS fills), 28 BIOS stack (BIOS fills).
; Returns AH = 00 ok, 01 parity error, 02 exception / bad descriptor, 03 A20 would not open (M15 PMCLN: or would not close again on the 09h return); CF = AH != 0.
; Frame at BP: DS(0) ES(2) DI SI BP SP BX DX CX AX(18, AH = 19) IP CS FLAGS(24).
bm87:
        cli
        pusha
        S09_PUSH
        mov bp, sp
%ifndef BUG_87_NO_ERRCODE
        mov byte [bp + 19], 2   ; the answer if anything below goes wrong, including an exception in PM (triple fault -> 09h)
%endif
        or word [bp + 24], 1
        cmp cx, 0x8000
        ja .out
        jcxz .good
        jmp short .go
.good:  mov byte [bp + 19], 0
        and word [bp + 24], 0xFFFE
        jmp .out
.go:    mov ax, cx
        shl ax, 1
        dec ax                  ; last byte offset
        cmp ax, [es:si + 0x10]
        ja .out
        cmp ax, [es:si + 0x18]
        ja .out
        mov al, [es:si + 0x15]  ; source: present, memory (S=1), not code
        and al, 0x98
        cmp al, 0x90
        jne .out
        mov al, [es:si + 0x1D]  ; destination: present, memory, not code, writable
        and al, 0x9A
        cmp al, 0x92
        jne .out
        mov ax, 0x40
        mov ds, ax
        call a20_test
        test al, al
        jnz .a20on
        mov al, 2
        call kbc_a20
        call a20_test
        test al, al
        jnz .a20set
%ifndef BUG_87_NO_ERRCODE
        mov byte [bp + 19], 3
%endif
        jmp .out
.a20set: PV mov byte [A20_FLG], 1
.a20on: mov ax, es              ; GDT image: this table, 30h bytes, data
        call seg2lin
        add ax, si
        adc dl, 0
        mov word [es:si + 0x08], 0x2F
        mov [es:si + 0x0A], ax
        mov [es:si + 0x0C], dl
        mov word [es:si + 0x0D], 0x93
        mov byte [es:si + 0x0F], 0
        mov word [es:si + 0x20], 0xFFFF         ; BIOS code: F0000h, 64 KB
        mov word [es:si + 0x22], 0
        mov word [es:si + 0x24], 0x9B0F
        mov word [es:si + 0x26], 0
        mov ax, ss                              ; BIOS stack: the caller's own stack segment
        call seg2lin
        mov word [es:si + 0x28], 0xFFFF
        mov [es:si + 0x2A], ax
        mov byte [es:si + 0x2C], dl
        mov byte [es:si + 0x2D], 0x93
        mov word [es:si + 0x2E], 0
        mov [0x67], sp                          ; shutdown 09h returns here (R 3.1); DS = 40h
        mov [0x69], ss
        mov al, 0x8F
        out 0x70, al            ; NMI stays masked
        mov al, 9
        out 0x71, al
        mov cx, [bp + 16]                       ; the A20 handshake used CX
        lgdt [es:si + 0x08]
        lidt [cs:null_idt]
        smsw ax
        or al, 1
        lmsw ax
        jmp 0x20:pm87
.out:   S09_POP
        popa
        iret

; Runs in protected mode, CS = selector 20h (base F0000h, so offsets are the same as in real mode).
pm87:   mov ax, 0x28
        mov ss, ax
        mov ax, 0x10
        mov ds, ax
        mov ax, 0x18
        mov es, ax
        xor si, si
        xor di, di
        cld
        rep movsw
        in al, 0x61
        mov bp, sp
%ifdef E1DIAG
        mov [bp + 18], al       ; D232 (AR-52), test build only: port 61h after the move goes back in AL, so the E1 diagnostic can tell IOCHK (bit 6) from parity (bit 7)
%endif
        test al, 0xC0           ; RAM parity / I/O channel check latched?
        jnz .par
%ifdef BUG_M15_PARCLN_ALWAYS            ; RED fixture (PC-R3): the latch cleanup's writes made with no latch
        mov ah, al
        or al, 0x0C
        out 0x61, al
        mov al, ah
        out 0x61, al
%endif
        mov byte [bp + 19], 0
        and word [bp + 24], 0xFFFE
        jmp cpu_reset
.par:   mov byte [bp + 19], 1
%ifndef M15_NO_PARCLN
; M15 PARCLN (contract section 9): clear the latch, then give port 61h back as found. AL is 61h as read after the move; nothing writes 61h between the caller and here
; (IF = 0, NMI masked since the entry), so its bits 2 and 3 are the check enables the caller, Setup or POST left. One write with both set (both checks off: the latches
; drop), then the value read: a check that was off stays off, one that was on is on again. The answer stays AH = 01h. (L0: `or 0Ch` then `and 0F3h`, which armed both.)
        mov ah, al
        or al, 0x0C
        out 0x61, al
%ifndef BUG_M15_PARCLN_KEEPOFF          ; RED fixture (PC-R2): the latch cleared, the enables not given back (both checks left off)
        mov al, ah
        out 0x61, al
%endif
%else
        or al, 0x0C             ; clear the latch (disable then enable the checks)
        out 0x61, al
        and al, 0xF3
        out 0x61, al
%endif
        jmp cpu_reset

; ---- INT 15h AH=89h: enter protected mode. BH / BL = vector bases of the master / slave 8259, ES:SI -> table:
;   00 dummy, 08 GDT, 10 IDT (pseudo-descriptors, caller's), 18 DS, 20 ES, 28 SS, 30 CS (caller's), 38 BIOS code (BIOS fills).
; Returns in protected mode: AX = 0, CF = 0, IF = 0, DS/ES/SS/CS = 18h/20h/28h/30h, execution continues after the INT at
; CS:IP = 30h:(IP of the INT frame), SP = the caller's SP with the INT frame (6 bytes) removed. PIC masks are preserved.
; Error: AH = FFh, CF = 1, real mode (A20 would not open); M15 PMCLN: the caller's own IF (L0: IF = 1).
pm89:
        cli
%ifndef M15_NO_PMCLN
        pusha                   ; M15 PMCLN (F-PMCLN-1): the error exit gives the caller back every register but AH (a20_test / kbc_a20 clobber AX, CX, DX)
%endif
        mov al, 0x80
        out 0x70, al
        push bx
        call a20_test
        test al, al
        jnz .a20
        mov al, 2
        call kbc_a20
        call a20_test
        test al, al
        jnz .a20
        pop bx
%ifndef M15_NO_PMCLN
%ifndef BUG_M15_PMCLN_89NMI             ; RED fixture (F-PMCLN-1): NMI left masked by the entry write
        PV cmp byte [NMI_FLG], 1        ; F-PMCLN-1 (D72 rule, as .s9/.n9): POST was over, so NMI back on. PV sets and restores DS itself: the caller's DS is untouched
        jne .e1
        mov al, 0x0D
        out 0x70, al
.e1:
%endif
        popa
%endif
        mov ah, 0xFF
%ifndef M15_NO_PMCLN
; M15 PMCLN (contract section 8 (2)): the error exit returns the caller's own FLAGS (IF included) with CF set in the frame, by IRET. (L0: STI and RETF 2 forced IF = 1.)
        push bp
        mov bp, sp
        or byte [bp + 6], 1     ; frame: BP(0) IP(2) CS(4) FLAGS(6)
        pop bp
        iret
%else
        stc
        sti
        retf 2
%endif
.a20:   pop bx
%ifndef M15_NO_PMCLN
%ifndef M19_NO_I153
        popa                    ; I15-3 (issue 11): the caller's CX and DX (a20_test / kbc_a20 used them) come back in protected mode too
%else
        add sp, 16              ; F-PMCLN-1: the PUSHA frame is only for the error exit
%endif
%endif
        in al, 0x21
        mov ah, al
        in al, 0xA1
        push ax                 ; the masks
        mov al, 0x11
        out 0x20, al
        out 0xA0, al
        mov al, bh
        out 0x21, al
        mov al, bl
        out 0xA1, al
        mov al, 4
        out 0x21, al
        mov al, 2
        out 0xA1, al
        mov al, 1
        out 0x21, al
        out 0xA1, al
        pop ax
%ifndef BUG_89_NOMASK
        out 0xA1, al
        mov al, ah
        out 0x21, al
%endif
        mov word [es:si + 0x38], 0xFFFF
        mov word [es:si + 0x3A], 0
        mov word [es:si + 0x3C], 0x9B0F
        mov word [es:si + 0x3E], 0
        lgdt [es:si + 0x08]
        lidt [es:si + 0x10]
        smsw ax
        or al, 1
        lmsw ax
        jmp 0x38:.pm
.pm:    mov ax, 0x18
        mov ds, ax
        mov ax, 0x20
        mov es, ax
        mov ax, 0x28
        mov ss, ax
%ifndef M19_NO_I153
        push bp                 ; the INT frame, BP(0) IP(2) CS(4) FLAGS(6), becomes the far return to 30h:IP; no register but AX changes
        mov bp, sp
        mov word [bp + 4], 0x30
        pop bp
        xor ax, ax
        retf 2
%else
        pop dx                  ; IP of the INT frame
        add sp, 4               ; CS, FLAGS
        push word 0x30
        push dx
        xor ax, ax
        retf
%endif

; ---- INT 15h AH=83h event wait (AL=0 set, ES:BX = flag byte, CX:DX = microseconds; AL=1 cancel) and AH=86h wait (CX:DX us).
; The RTC periodic interrupt (IRQ8, 976.5625 us) counts the time down in IRQ8 (int70). A wait finishes after at least the time
; asked for and less than 2 ms (and 0.06%) over. 86h sleeps in HLT, no polling. Busy (a wait already armed): CF = 1, AH = 80h (83h set) / 83h.
ev83:   push ds
        push ax
        mov ax, 0x40
        mov ds, ax
        pop ax
        cmp al, 1
        je .cancel
        test al, al
        jnz .bad
%ifndef BUG_M15_RTCCLN_NOBUSY   ; RED fixture (M15 RTCCLN, RT-R6): no busy test, a second wait is armed over the first
        test byte [RTC_FLG], 1
        jnz .bad
%endif
        cli
        mov [RTC_PTR], bx
        mov [RTC_PTR + 2], es
        mov byte [es:bx], 0
        call rtc_arm
        sti
        jmp short .ok
.cancel: cli
        mov byte [RTC_FLG], 0
        call rtc_off
        sti
; M17 B1-12 (RTC-3, audit 1.23): the INT 15h dispatcher runs STI before it looks at AH and these services leave by RETF 2, which drops the saved FLAGS and keeps the
; live ones, so a caller entered with IF = 0 came back with IF = 1. Every exit (86h and 83h: success, busy, cancel, an AL the service does not take, the 86h bound) now
; goes through .ret, which clears IF again when the caller's FLAGS word on the stack has IF clear. The wait itself still runs with IF = 1 (an IF = 0 caller's wait ends
; on IRQ8 as before). CF is set last, from AH (0 on success, 80h on busy/bad), because TEST clears it. M17_NO_RTC3 (tools/m17_changes.json): the M16 exits.
.ok:    pop ds
        xor ah, ah
%ifndef M17_NO_RTC3
        jmp short .ret
%else
        clc
        retf 2
%endif
.bad:   pop ds
        mov ah, 0x80
%ifndef M17_NO_RTC3
.ret:   push bp
        mov bp, sp
        test byte [bp + 7], 2   ; [bp] = BP, +2 IP, +4 CS, +6 FLAGS: IF is bit 1 of the high byte
        pop bp
        jnz .rif
        cli
.rif:   cmp ah, 1               ; CF = 1 only when AH = 0 ...
        cmc                     ; ... so invert: CF = 0 on success (AH = 0), 1 on busy/bad (AH = 80h)
        retf 2
%else
        stc
        retf 2
%endif
%ifdef M14_NO_G5
wt86:   push ds
        mov ax, 0x40
        mov ds, ax
        test byte [RTC_FLG], 1
        jnz ev83.bad
        cli
        mov word [RTC_PTR], RTC_FLG
        mov word [RTC_PTR + 2], 0x40
        call rtc_arm
.w:     cli
        test byte [RTC_FLG], 0x80
        jnz .d
        sti
        hlt
        jmp .w
.d:     mov byte [RTC_FLG], 0
        sti
        jmp ev83.ok
%else
; M14 (A23): the 86h wait gets the bound it already wakes for. IRQ0 ends every HLT within one tick (54.925 ms), so the loop counts BDA ticks (40:6C changing, which
; also survives the midnight reset to 0) and gives up after ceil(request / 54,925 us) + 3 ticks: periodic interrupt off, flag cleared, CF = 0 (the stock BIOSes
; of the period all end an 86h wait by their own estimate and return CF = 0), and the private "bound fired" bit RTC_BND bit 0 is set. The bit is cleared at the
; start of every 86h wait, so after a wait it says whether THIS wait ended on the bound, i.e. whether IRQ8 failed to finish it. The bench check passes only when the
; bit is clear. 83h is NOT bounded (no image bounds it either). A busy answer stays CF = 1, AH = 80h. If IRQ0 itself is dead the HLT never wakes, as before.
; M17 B1-11b (D150): the wait HLTs only when the caller entered with IF = 1 AND IRQ0 is unmasked in the master PIC (the mask is read before every HLT), so a tick
; always comes to end it. Otherwise it spins (interrupts on, as for the HLT): the same deadline in ticks, where 65,536 passes with the tick unmoved count as one
; tick, and the same bound and bound-fired bit. A pass is at least 45 clocks, so 65,536 of them are at least 118 ms on a 25 MHz 286 (over two ticks): the spin
; never ends before the tick deadline would. It never HLTs for a caller with IF = 0. CX and DX come back as they went in. M17_NO_WT86HLT: the M16 wait.
wt86:   push ds
        mov ax, 0x40
        mov ds, ax
%ifndef BUG_M15_RTCCLN_NOBUSY
        test byte [RTC_FLG], 1
        jnz ev83.bad
%endif
        push bx
        push si
        push di
        push dx
        mov si, dx              ; SI = low word of the request in microseconds, CX = high word
        mov ax, cx
        xor dx, dx
        mov bx, 54925           ; one BDA tick in microseconds
        div bx                  ; AX = 0 or 1 (high word of the quotient), DX = remainder (< BX: the next DIV cannot overflow)
        mov di, ax
        mov ax, si
        div bx                  ; AX = low word of the quotient
        test dx, dx
        jz .nr
        add ax, 1               ; ceil
        adc di, 0
.nr:    add ax, 3
        adc di, 0
        mov si, di              ; SI:DI = ticks the wait may last
        mov di, ax
        mov bx, [0x6C]          ; BX = the tick word last seen
        pop dx                  ; the original CX:DX for rtc_arm
%ifndef BUG_G5_BND_NOCLEAR      ; RED fixture (A23): the bit is not cleared at the start of a wait
        PV and byte [RTC_BND], 0xFE
%endif
        cli
        mov word [RTC_PTR], RTC_FLG
        mov word [RTC_PTR + 2], 0x40
        call rtc_arm
%ifndef M17_NO_WT86HLT
        push cx
        push dx
        push bp
        mov bp, sp
        mov dl, [bp + 19]       ; [bp] BP, +2 DX, +4 CX, +6 DI, +8 SI, +10 BX, +12 DS, +14 IP, +16 CS, +18 FLAGS: DL bit 1 = the caller's IF
        pop bp
        xor cx, cx              ; CX = spin passes left before an unmoved tick counts (65,536)
%endif
.w:     cli
        test byte [RTC_FLG], 0x80
        jnz .d
        mov ax, [0x6C]
        cmp ax, bx
        je .h
        mov bx, ax
%ifndef M17_NO_WT86HLT
        xor cx, cx              ; the tick moved: the pass count starts again
.tk:
%endif
        sub di, 1
        sbb si, 0
        mov ax, si
        or ax, di
        jnz .h
        call rtc_off            ; the bound: IRQ8 did not finish the wait
%ifndef BUG_G5_NOBNDSET         ; RED fixture (A23): the bound ends the wait but leaves no trace
        PV or byte [RTC_BND], 1
%endif
        jmp short .d
.h:
%ifndef M19_NO_RTC4
%ifdef M17_NO_WT86HLT
%define RTC4_OLD                ; the M16 configuration has no tests between the STI and the HLT
%endif
%else
%define RTC4_OLD
%endif
%ifdef RTC4_OLD
%ifndef BUG_M15_RTCCLN_HLTCLI   ; RED fixture (M15 RTCCLN, RT-R12): the wait sleeps with interrupts off (a caller that entered with IF clear never wakes)
        sti
%endif
%endif
%ifndef M17_NO_WT86HLT
%ifdef BUG_M17_WT86_SPIN        ; RED fixture (D150): every caller spins, the HLT is never used
        jmp short .sp
%endif
        test dl, 2              ; the caller entered with IF = 0: never HLT
        jz .sp
%ifndef BUG_M17_WT86_NOMASK     ; RED fixture (D150): the IRQ0 mask is not looked at
        in al, 0x21
        test al, 1              ; IRQ0 masked: no tick could end a HLT
        jnz .sp
%endif
%ifndef M19_NO_ISR86
        mov al, 0x0B            ; rc1 I15-1: IRQ0 in service (the caller is inside the timer interrupt, before its EOI) blocks the tick and IRQ8 as well, so a
        out 0x20, al            ; HLT would never wake: read the master's in-service register (OCW3 0Bh), put the read select back to IRR (0Ah)
        in al, 0x20
        mov ah, al
        mov al, 0x0A
        out 0x20, al
        test ah, 1
        jnz .sp
%endif
%endif
%ifndef RTC4_OLD
%ifndef BUG_M15_RTCCLN_HLTCLI   ; RED fixture (M15 RTCCLN, RT-R12), as above
        sti                     ; RTC-4 (issue 11): interrupts come on only here. No interrupt is taken before the instruction after STI, so the IRQ8 that ends
%endif                          ; the wait cannot be served between the test of 40:A0 at .w and the HLT, which would then sleep to the next timer tick
%endif
        hlt
        jmp .w
%ifndef M17_NO_WT86HLT
.sp:
%ifndef RTC4_OLD
%ifndef BUG_M15_RTCCLN_HLTCLI   ; RED fixture (RT-R12): this path never lets an interrupt in either
        sti                     ; served after the LOOP, before the CLI at .w
%endif
%endif
        loop .w                 ; 65,536 passes with the tick unmoved count as one tick of the deadline
        cli
        jmp short .tk
%endif
.d:     mov byte [RTC_FLG], 0
        sti
%ifndef M17_NO_WT86HLT
        pop dx
        pop cx
%endif
        pop di
        pop si
        pop bx
        jmp ev83.ok
%endif

; CX:DX us -> count (+ one period so the wait is never short), flag = armed, RTC periodic 976 us on, IRQ8 + cascade unmasked.
; M15 RTCCLN (contract section 10; wording rule: Atlas preserves caller-owned RTC and PIC state): before it changes anything rtc_arm records the four bits it is
; about to change (Register A rate, Register B PIE, slave mask bit 0, master mask bit 2) in the private block (RTC_SVA..RTC_SV2, priv.inc), unless a record is
; already live (a wait the caller dropped by clearing 40:A0 itself: the first record is the caller's, a second one would be Atlas's own settings). rtc_off puts
; exactly those four bits back and clears the record, and does nothing at all (no RTC, PIC or NMI write) when no record is live: a cancel with no wait, or an IRQ8
; that int70 takes for nobody's wait, leaves a periodic interrupt the caller set up alone. Both run with interrupts off (every caller does CLI first or is int70).
; M17 (review #10): the pad goes on a copy. The caller's CX:DX come back as they went in (a caller that reuses its registers for the next 83h/86h waits the
; same time again), and a request at the top of the range saturates at FFFF:FFFF instead of wrapping to a wait under one period.
; M17_NO_WAITREGS (M16 configuration, tools/m17_changes.json): the M16 code, the pad added to the caller's CX:DX themselves, no saturation.
rtc_arm:
%ifndef M17_NO_WAITREGS
        push dx
        push cx
%endif
%ifndef BUG_M15_RTCCLN_NOPAD    ; RED fixture (M15 RTCCLN, RT-R10): no extra period, a short wait can end at the first (early) tick
        add dx, 976
        adc cx, 0
%ifndef M17_NO_WAITREGS
        jnc .padok
        mov cx, 0xFFFF
        mov dx, cx
.padok:
%endif
%endif
        mov [RTC_CNT], dx
        mov [RTC_CNT + 2], cx
%ifndef M17_NO_WAITREGS
        pop cx
        pop dx
%endif
        mov byte [RTC_FLG], 1
%ifndef M15_NO_RTCCLN
        push ds
        PDS
%ifndef BUG_M15_RTCCLN_RESAVE   ; RED fixture (M15 RTCCLN, RT-R11): a live record is written over
        test byte [RTC_SVA], 0x80
        jnz .kept
%endif
        in al, 0x21
        and al, 4
        mov [RTC_SV2], al
        in al, 0xA1
        and al, 1
        mov [RTC_SV8], al
        mov al, 0x8B
        out 0x70, al
        in al, 0x71
        and al, 0x40
        mov [RTC_SVB], al
        mov al, 0x8A
        out 0x70, al
        in al, 0x71
        and al, 0x0F
        or al, 0x80             ; the record is live
        mov [RTC_SVA], al
.kept:  pop ds
%endif
%ifndef M19_NO_ALARM
        call irq8_open
%else
        in al, 0x21
        and al, 0xFB
        out 0x21, al
        in al, 0xA1
        and al, 0xFE
        out 0xA1, al
%endif
        mov al, 0x8A
        out 0x70, al
        in al, 0x71
        and al, 0xF0
        or al, 6                ; 1024 Hz, divider bits untouched
        out 0x71, al
        mov al, 0x8B
        out 0x70, al
        in al, 0x71
        or al, 0x40
        out 0x71, al
        mov al, 0x8C
        out 0x70, al
        in al, 0x71             ; clear a stale flag
%ifdef BUG_M15_RTCCLN_NONMI     ; RED fixture (M15 RTCCLN, RT-R9): the helpers end with NMI still masked
        ret
%endif
        jmp nmi_rest
rtc_off:
%ifdef M15_NO_RTCCLN
        mov al, 0x8B
        out 0x70, al
        in al, 0x71
        and al, 0xBF
        out 0x71, al
        in al, 0xA1
        or al, 1
        out 0xA1, al
        jmp nmi_rest
%else
        push ds
        PDS
        mov ah, 0
        xchg ah, [RTC_SVA]      ; take the record and clear it in one step
        test ah, ah
        jns .none               ; no live record: no Atlas wait owns the RTC/PIC state, change nothing
        mov al, 0x8B
        out 0x70, al
        in al, 0x71
        and al, 0xBF
        or al, [RTC_SVB]        ; PIE as found
        out 0x71, al
        mov al, 0x8A
        out 0x70, al
        in al, 0x71
        and al, 0xF0
        xor ah, 0x80
        or al, ah               ; the rate as found, divider bits untouched
        out 0x71, al
%ifndef BUG_M15_RTCCLN_UNMASK8  ; RED fixture (M15 RTCCLN, RT-R3): the IRQ8 mask bit is not put back
        in al, 0xA1
        and al, 0xFE
        or al, [RTC_SV8]        ; IRQ8 mask as found
        out 0xA1, al
%endif
        in al, 0x21
        and al, 0xFB
        or al, [RTC_SV2]        ; IRQ2 (cascade) mask as found
        out 0x21, al
        pop ds
%ifdef BUG_M15_RTCCLN_NONMI
        ret
%endif
        jmp nmi_rest
.none:  pop ds
        ret
%endif

int70:  push ax
        push bx
        push ds
        push es
        mov ax, 0x40
        mov ds, ax
        mov al, 0x8C
        out 0x70, al
        in al, 0x71
%ifndef M19_NO_ALARM
        mov bl, al              ; register C can be read once: keep it for the alarm flag (BX is saved on entry)
%endif
        test al, 0x40
        jz .eoi
        test byte [RTC_FLG], 1
        jnz .run
        call rtc_off            ; nothing armed (cancelled): stop the interrupt
        jmp short .eoi
.run:   sub word [RTC_CNT], 976
        sbb word [RTC_CNT + 2], 0
        jnc .eoi
        call rtc_off
        and byte [RTC_FLG], 0xFE
%ifndef M19_NO_ALARM
        push bx
%endif
        les bx, [RTC_PTR]
        or byte [es:bx], 0x80
%ifndef M19_NO_ALARM
        pop bx
%endif
.eoi:
%ifndef M19_NO_ALARM
        test bl, 0x20           ; AF
%endif
        call nmi_rest           ; (keeps the flags, as the moves and outs below do)
        mov al, 0x20
        out 0xA0, al
        out 0x20, al
%ifndef M19_NO_ALARM
        jz .noalm
        call alarm_hook         ; src/core/alarm.inc
.noalm:
%endif
        pop es
        pop ds
        pop bx
        pop ax
        iret
