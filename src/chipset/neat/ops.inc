; SPDX-License-Identifier: MIT
; C&T NEAT (CS8221) chipset ops (M16 K0a). Macros only: this file emits no bytes where it is included.
; Each op is expanded IN PLACE at its call site in core, so the instructions come out exactly where the old board-name test put them.
; Every chipset dir defines the same ops with the same parameter counts (a missing op or a wrong arity is a NASM error).
; Rules for this file: only %ifdef / %ifndef / %if / %elif / %else / %endif (tools/safehw_scan.py follows no others), and no %% labels (they rename symbols.map entries).
; Local labels in an op body (.n6, .pn, .rbl) belong to the routine that invokes the op, as before the move.

; NEAT index/value: index to 22h, value to 23h, an I/O delay after each (moved from neat.asm).
%macro NEAT 2
        mov al, %1
        out 0x22, al
        jmp short $+2
        mov al, %2
        out 0x23, al
        jmp short $+2
%endmacro

; CS_A20_PRE: invoked in kbc_a20 (m9b.asm) after CLI, BL bit 1 = A20 wanted. Uses AL, BH (BX pushed by kbc_a20) and flags. Moved verbatim from m9b.asm (M16 K0a).
%macro CS_A20_PRE 0
%ifndef BUG_NEAT_NO_6F
        mov al, 0x6F            ; M9c: C&T NEAT 6Fh bit 1 = A20 forced low (kb/chipsets/neat-cs8221/registers.md; 0 = CPU A20 onto the bus).
        out 0x22, al            ; Read-modify-write (bits 7-5 EMS size, bit 2 stay), interrupts are off, index/data pairs back to back.
        jmp short $+2
        in al, 0x23
        jmp short $+2
        and al, 0xFD
        test bl, 2
        jnz .n6
        or al, 2                ; closing: force A20 low in the chipset as well as in the 8042
.n6:    mov bh, al
        mov al, 0x6F
        out 0x22, al
        jmp short $+2
        mov al, bh
        out 0x23, al
        jmp short $+2
%endif
%endmacro

; CS_MEM_RETRY retry, done: invoked in ext_probe (cmos.asm, protected mode, DS = 10h) when nothing answered above 1 MB. DH = tried flag (zeroed by ext_probe). Uses AL, DH. Moved from cmos.asm (M16 K0a); .p / .e became the parameters.
%macro CS_MEM_RETRY 2
        test dh, dh
        jnz %2
        inc dh
        mov al, 0x6B
        out 0x22, al
        jmp short $+2
        mov al, 0x63
        out 0x23, al
        jmp short $+2
        jmp %1
%endmacro

; CS_REPORT: invoked in POST at .privok (post.asm), DS = CS. Prints the NEAT chipset line and the read-back chipset_init left at 0:0600. Uses AX, BX, CX, DL, SI; DS = CS at exit. Moved verbatim from post.asm (M16 K0a).
%macro CS_REPORT 0
        mov ax, 0x40
        mov ds, ax
        PV mov dl, [WARM_FLG]
        mov ax, cs
        mov ds, ax
        mov si, s_cold
        test dl, dl
        jz .pn
        mov si, s_warm
.pn:    call puts
%ifdef M15_NO_UXP
        mov si, s_rb
        call puts
        mov bx, 0x600
%else
        mov bx, 0x600           ; M15 UXP (UX-04): the read-back follows on the chipset line
%endif
.rbl:   xor ax, ax
        mov ds, ax
        mov al, [bx]
        mov cx, cs
        mov ds, cx
        call print_hex
        mov al, ' '
        call putc
        inc bx
        cmp bx, 0x603
        jb .rbl
        mov si, s_crlf
        call puts
%endmacro

; CS_READBACK_RESTORE: invoked at the end of base_init (post.asm), same stack frame as CS_READBACK_SAVE. ES = 0 at exit; AX, BX popped. Moved verbatim from post.asm (M16 K0a).
%macro CS_READBACK_RESTORE 0
        xor ax, ax
        mov es, ax
        pop bx
        pop ax
        mov [es:0x600], ax
        mov [es:0x602], bl
%endmacro

; CS_READBACK_SAVE: invoked in base_init (post.asm), ES = 0. Pushes the 3 read-back bytes chipset_init left at 0:0600 (stack +4); CS_READBACK_RESTORE must follow in the same frame. Moved verbatim from post.asm (M16 K0a).
%macro CS_READBACK_SAVE 0
        mov ax, [es:0x600]      ; (only the NEAT board has a read-back there: the three bytes chipset_init wrote; nothing unwritten is read)
        mov bl, [es:0x602]
        push ax
        push bx
%endmacro

; CS_EARLY: invoked first in POST (entry, post.asm), before any RAM access, on EVERY pass through the reset entry: power-on, warm start, and the resumes
; after a CPU reset (CMOS 0Fh), where RAM holds a running program. Contract: docs/CHIPSET-EARLY-OP.md. Empty: chipset_init does all of this chipset's set-up, as before.
%macro CS_EARLY 0
%endmacro

; CS_SIZE: invoked once on a cold start (post.asm .cold), after chipset_init and before ext_probe; never on a resume or a warm start. Contract:
; docs/CHIPSET-EARLY-OP.md. Empty: chipset_init maps the widest geometry and ext_probe finds the top, as before.
%macro CS_SIZE 0
%endmacro

; CS_QUIET and CS_RESET_PRE (docs/CHIPSET-EARLY-OP.md): empty here, no byte.
%macro CS_QUIET 0
%endmacro
%macro CS_RESET_PRE 0
%endmacro

%define ATLAS_CHIPSET_OPS             ; src/core/rom.asm refuses to build without a chipset ops file
