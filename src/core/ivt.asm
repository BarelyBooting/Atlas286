; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M12 (D42 as revised by D51): POST's stack lifetime in the IVT is bounded, and no vector an option ROM hooked is overwritten afterwards.
; Own code (D2). Design and evidence: docs/M12-ivt.md.
;
; THE CONTRACT (D51). Atlas initialises every vector it owns (00h-77h, the range the IBM AT BIOS initialises; Atlas also gives 78h-FFh its IRET at POST 08, as before).
; 0000:0300-03FF (the storage of vectors C0h-FFh) may serve as POST's temporary stack, as on the IBM AT (Technical Reference: "0300h-03FFh is used as a stack area
; during power-on initialization and bootstrap"), but Atlas must stop writing it before a later owner can rely on it: at the latest before the option-ROM scan.
; Bytes left there by that bounded early use are characterisation, not a defect, and are NOT cleaned up (a cleanup would be cosmetic; one after the scan would destroy hooks).
; THE DEFECT THIS FIXES (measured, U: docs/M12-ivt.md section 2). Before M12 the 0030:0100 stack stayed in use for ALL of POST: the option-ROM inits, then video,
; the B1 RAM test (its progress line, memtest_post -> mt_prog -> print_dec -> putc -> INT 10h teletype, reached 0000:038A = INT E2h), disks, Setup, the monitor
; window and the INT 19h frame. A test option ROM that hooked every vector lost 30 of its hooks (E2h-FFh) to those later pushes, and the scan's INT 08h restore
; (offset only) left a ROM that hooked INT 08h with a corrupt vector (ROM segment, Atlas offset).
; WHAT. Once base memory is sized and initialised (POST 08, before install_vectors and long before the scan), ivt_settle moves the stack to POST_SS:POST_SP = 0000:1000
; (it grows down through 0A60h-0FFFh: above the monitor's variables at 0A00h-0A5Fh, below the B1 RAM test window and the ATAPI IDENTIFY buffer, both at 0000:1000) and
; installs the data-pointer defaults 1Eh, 41h, 46h. From there on Atlas writes the IVT only to install what it owns. M13: this paragraph is restated for the D59
; order (docs/M12-d59.md; it described the pre-D59 one-scan order until M12): the scan runs in two phases. Phase 1 (C000-C7FF, video ROMs), then vid_init
; (1Dh/1Fh only when INT 10h is still Atlas's: no video ROM, C1's rule), the RAM test, hd_init (40:75, hd_tables: the INT 41h/46h tables), atapi_init,
; cmos_post, fd_init (refines 1Eh only while it is still Atlas's default) and cmos_apply, all BEFORE phase 2 (C800-DFFF). After phase 2 nothing writes
; 40:13, 40:75 or the vectors 13h/1Eh/41h/46h (D59 item 8); scan_end (after each phase) puts INT 08h back only if it is still the watchdog (wd_int08 passes
; ticks on to int08 after the scan, so a ROM that chained to it keeps a working timer).
; NOT MOVED (deliberately): the stack of the shutdown-04h path (at.asm .s4: an INT 19h without POST requested by software that owns the machine by then; its 6-byte frame
; at 0000:03FA is IBM's bootstrap stack) and the probe resume (before the IVT fill).

%ifdef BUG_IVT_NOMOVE                   ; RED fixture (never a candidate): the pre-M12 lifetime, POST keeps the IBM stack 0030:0100 (inside the IVT) through the scan and after it
POST_SS equ 0x0030
POST_SP equ 0x0100
%elifdef BUG_IVT_STACKLOW               ; RED fixture: a stack that overlaps live owned vectors (0000:0200 grows down over INT 7Fh..00h)
POST_SS equ 0x0000
POST_SP equ 0x0200
%else
POST_SS equ 0x0000
POST_SP equ 0x1000
%endif

; ivt_settle: near call from POST with interrupts off and nothing else on POST's stack. Returns on the new stack. Keeps every register but AX, DX and the flags.
ivt_settle:
        pop dx                          ; the return address, still on the old stack
%ifndef BUG_IVT_NOMOVE
        mov ax, POST_SS
        mov ss, ax                      ; (a MOV to SS holds off interrupts for the next instruction; they are off anyway)
        mov sp, POST_SP
%endif
        push dx
        push es
        xor ax, ax
        mov es, ax
        mov word [es:0x41 * 4], T41     ; data pointers, installed before the scan (an option ROM may replace them; Atlas never writes these vectors again):
        PSEGM [es:0x41 * 4 + 2]   ;   INT 41h -> the fixed-disk table in the private block (hd_tables fills its contents after the scan)
        mov word [es:0x46 * 4], t46_rom        ;   INT 46h -> a ROM table of zeros (no drive 1)
        mov word [es:0x46 * 4 + 2], 0xF000
%ifdef ATLAS_FLOPPY
        mov word [es:0x1E * 4], fd_dpt_def  ;   INT 1Eh -> F000:EFC7, the 1.44 MB (type 0) parameters (M15 L0, src/core/entries.asm); fd_init picks drive A's type after the scan, only while INT 1Eh is still this
        mov word [es:0x1E * 4 + 2], 0xF000
%endif
%ifndef NO_C1_VIDEO
%ifndef M18_NO_IS09
        mov word [es:0x1D * 4], c1_vpt_tab      ; M18 IS-09 (D176): INT 1Dh -> the built-in video parameter table (F000:F0A4) before the option-ROM scan, as
        mov word [es:0x1D * 4 + 2], 0xF000      ; the IBM AT POST sets it, so a video ROM that runs first (and an MDA or CGA it leaves to INT 42h) finds it
%endif
%endif
%ifndef M18_NO_SV18
        push di                         ; M18 SV-18 (D173, the owner's AR-8, amending D51; tools/m18_changes.json): 60h-67h (user vectors) and 80h-FFh (DOS, BASIC and
        push cx                         ; applications) become 0000:0000, as the IBM AT leaves them, so a program that looks for a free vector (Lotus 1-2-3 R3) finds
        xor ax, ax                      ; one. This also clears the POST-stack residue in FEh-FFh: the stack has just left the IVT. Before the scan, so a ROM's hooks
        mov di, 0x60 * 4                ; stay (D51). 68h-6Fh and 78h-7Fh keep the IRET. No Atlas service lives in either range (vec_table)
        mov cx, 8 * 2
        cld
        rep stosw
        mov di, 0x80 * 4
        mov cx, 0x80 * 2
        rep stosw
        pop cx
        pop di
%endif
        pop es
        ret

%ifdef BUG_IVT_LATE
ivt_fill_hi:                            ; RED fixture only: a blanket cleanup of INT C0h-FFh (= F000:dummy_int) run AFTER the scan. Keeps all but AX, flags.
        push es
        push di
        push cx
        xor ax, ax
        mov es, ax
        mov di, 0xC0 * 4
        mov cx, 0x40
        cld
.f:     mov ax, dummy_int
        stosw
        mov ax, 0xF000
        stosw
        loop .f
        pop cx
        pop di
        pop es
        ret
%endif

%ifdef POST4_ON
; POST-4 (issue 11). opt_irq_note: after a ROM's init returned, note the lines that are open and whose vector no longer points into F000h.
; opt_irq_open: after POST_END_MASKS, open those of them whose vector still points outside F000h.
; Lines Atlas owns are never touched: IRQ0-2, IRQ8, IRQ9, IRQ13. A ROM the watchdog abandoned is not noted.
; Both run with interrupts off and keep every register but the flags.
OPT_IRQ_M equ 0xF8              ; IRQ3-7
%ifdef BUG_POST4_ANYVEC         ; RED fixture: a line is kept whether or not anything hooked its vector
%define OPT_IRQ_CHECK 0
%else
%define OPT_IRQ_CHECK 1
%endif
OPT_IRQ_S equ 0xDC              ; IRQ10, 11, 12, 14, 15
opt_irq_note:
        push ax
        in al, 0x21
        not al
        mov ah, al
        in al, 0xA1
        not al
        xchg al, ah             ; AL = the open master lines, AH = the open slave lines
        and ax, OPT_IRQ_S << 8 | OPT_IRQ_M
        call opt_irq_hooked
        PV or [OPT_IRQ], ax
        pop ax
        ret
opt_irq_open:
        push ax
        PV mov ax, [OPT_IRQ]
        call opt_irq_hooked
        not ax
        push ax
        mov ah, al
        in al, 0x21
        and al, ah
        out 0x21, al
        pop ax
        in al, 0xA1
        and al, ah
        out 0xA1, al
        pop ax
        ret
; AL = master lines, AH = slave lines -> the same, less every line whose vector is 0000:0000 or in segment F000h
opt_irq_hooked:
%if OPT_IRQ_CHECK
        push bx
        push cx
        push dx
        push si
        push ds
        xor si, si
        mov ds, si
        mov dx, ax
        mov si, 0x08 * 4
        mov bx, 1               ; the bit of the line looked at, DL first, then DH
        mov cx, 16
.l:     cmp cx, 8
        jne .v
        mov si, 0x70 * 4
.v:     cmp word [si + 2], 0xF000
        je .no
        cmp word [si + 2], 0
        jne .next
        cmp word [si], 0
        jne .next
.no:    not bx
        and dx, bx
        not bx
.next:  add si, 4
        shl bx, 1
        loop .l
        mov ax, dx
        pop ds
        pop si
        pop dx
        pop cx
        pop bx
%endif
        ret
%endif

; scan_begin / scan_end: DS = 0, interrupts off. The scan's INT 08h is the watchdog (wd_int08); OPT_RUN says whether a ROM init is in progress.
scan_begin:                             ; AL = the phase (D59): 1 = C000-C7FF video ROMs, 2 = C800-DFFF general option ROMs
        PV mov [OPT_RUN], al
        cmp word [8 * 4 + 2], 0xF000    ; D59: only while INT 08h is still Atlas's: a video ROM that hooked it in phase 1 (and chains to wd_int08) keeps its vector in phase 2
        jne .k
        mov word [8 * 4], wd_int08
.k:     ret
scan_end:
%ifdef BUG_IVT_LATE                     ; RED fixture: a blanket C0h-FFh cleanup AFTER the option ROMs (it overwrites what they hooked there)
        call ivt_fill_hi
%endif
%ifdef BUG_IVT_CLOBBER                  ; RED fixture: an owned vector (INT 4Ah, the RTC alarm hook: IRET default) corrupted after its final installation
        mov word [0x4A * 4], 0
%endif
%ifdef BUG_WD_OFS                       ; RED fixture: the pre-M12 restore (offset only, unconditional): a ROM that hooked INT 08h is left with ITS segment and OUR offset
        mov word [8 * 4], int08
%else
        cmp word [8 * 4], wd_int08      ; still the watchdog: back to the real timer handler. Hooked by an option ROM: leave the ROM's vector (it chains to wd_int08)
        jne .hooked
        cmp word [8 * 4 + 2], 0xF000
        jne .hooked
        mov word [8 * 4], int08
.hooked:
%endif
        PV mov byte [OPT_RUN], 0
        ret

%ifndef M14_NO_G5
%ifndef M18_NO_IS04
%define IS04_ON
%endif
%endif
%ifdef IS04_ON
IS04_SNAP equ 0x1000            ; M18 IS-04 (D176, AR-11; tools/m18_changes.json): 0000:1000-13FF holds the IVT as it was before the ROM now running
%ifndef WD_TICKS                ; was called (POST scratch: above POST's stack, which grows down from 1000h; the ATAPI IDENTIFY and the RAM test use it
%define WD_TICKS 1093           ; only between the phases). 1093 ticks = 60.0 s: Atlas's own ATA detection allows a drive 31 s to spin up, a ROM waiting
%endif                          ; for the same drive needs at least that
%endif
%ifndef WD_TICKS
%define WD_TICKS 546            ; M9e (F7): 546 ticks = about 30 s (was 40 = 2.2 s: it aborted a slow VGA ROM's init, docs/M9e.md); only IRQ0 ticks that arrive with IF=1 count
%endif
; M15 OROMCLN (contract section 11, C1.8-D; documented, not fixed). What Atlas does: before each far call it leaves a defined state for the ROM (the watchdog count
; zeroed, the master mask with IRQ0 alone open, IF = 1, DF = 0, POST's stack), and after the ROM returns or is abandoned it re-establishes its own (IF = 0, DF = 0,
; POST's stack; at the end of each phase both masks all off). Atlas makes no claim about what the ROM does in between. In particular the watchdog only counts IRQ0
; ticks that reach this handler: a ROM that runs CLI, masks IRQ0, reprograms the PIT or the 8259, or replaces INT 08h without chaining here, and then never returns,
; is never abandoned (POST stays in that ROM; the last checkpoint shows 09h in phase 1, 0Ah in phase 2). The scan's own state (count, cursor, phase end, resume point)
; is in the private block, out of reach of a ROM that writes low memory.
wd_int08:                       ; option ROM watchdog during the scan: WD_TICKS of IRQ0 ticks (1093, 60 s; 546, about 30 s, in an M18_NO_IS04 build), then skip that ROM. Each tick is ALSO a real AT timer tick (M12, D55 item 3).
%ifndef BUG_WD_NOPASS           ; RED fixture: no pass-through (a ROM that chained to the watchdog stops the clock after POST)
        PV cmp byte [OPT_RUN], 0
        jne .on
        jmp int08               ; the scan is over: an option ROM that hooked INT 08h during its init chains here; the tick is the real timer's
.on:
%endif
        push ax
        push ds
        SC_SEGAX                ; M15 OROMCLN: the count is in the private block (SC_WD, src/core/priv.inc), not at 0:05F0 where the ROM being timed could write it
        mov ds, ax
%ifndef BUG_WD_OFF              ; RED fixture: the watchdog never fires
        inc word [SC_WD]
        cmp word [SC_WD], WD_TICKS
        jae .abort
%endif
%ifdef BUG_WD_FROZEN            ; RED fixture: the pre-M12 tick (EOI only): 40:6C stands still while a ROM initialises, a ROM that waits on it runs into the watchdog
        mov al, 0x20
        out 0x20, al
        pop ds
        pop ax
        iret
%elifdef BUG_WD_NO1C            ; RED fixture: the BDA count advances but INT 1Ch is never called during the scan
        mov ax, 0x40
        mov ds, ax
        inc word [0x6C]
        jnz .z
        inc word [0x6E]
.z:     mov al, 0x20
        out 0x20, al
        pop ds
        pop ax
        iret
%else
        pop ds                  ; D55 (3): a ROM's init sees AT timer semantics: int08 advances 40:6C/6E, rolls over at 1800B0h (40:70 = 1), runs the floppy motor
        pop ax                  ; and LED timeouts, calls INT 1Ch and ends the interrupt (EOI), exactly as after POST
        jmp int08
%endif
.abort: mov al, 0x20
        out 0x20, al
%ifdef M14_NO_G5
        mov dx, [SC_CUR]        ; (DS = the scan state's segment, set above)
        PV inc byte [OPT_WD]    ; M9e: the record ATLTEST T13 and the POST line read (the stack is still the ROM's here)
        PV mov [OPT_SEG], dx
        mov ax, POST_SS
        mov ss, ax
        mov sp, POST_SP
        jmp entry.next
%else
        PV mov dx, [OPT_CUR]    ; M14 (A21): the ROM's start as POST captured it before the call (0:05F2 is the ROM's to overwrite)
        PV inc byte [OPT_WD]    ; M9e: the record ATLTEST T13 and the POST line read (the stack is still the ROM's here)
        PV mov [OPT_SEG], dx
        mov ax, POST_SS
        mov ss, ax
        mov sp, POST_SP
%ifdef IS04_ON
%ifndef BUG_IS04_WARMSNAP
        PV cmp byte [WARM_FLG], 0       ; D230 item 1: a warm POST took no snapshot (src/core/post.asm), so there is nothing to put back
        jne .is04nr
%endif
        xor ax, ax              ; M18 IS-04: the IVT back to the snapshot taken before this ROM was called, so a vector it hooked before hanging
        mov ds, ax              ; (INT 13h, 19h ...) does not point into a handler it never finished. All 256: INT 08h goes back to the watchdog
        mov es, ax              ; (or a phase-1 video ROM's hook on it, D59); interrupts are off here
        mov si, IS04_SNAP
        xor di, di
        mov cx, 512
        cld
        rep movsw
.is04nr:
%endif
%ifdef BUG_WD_RESUME_2K         ; RED fixture (A21, G1b/G1c): the M13 resume, 2 KB past the start as the scan cursor (0:05F2 until M15 OROMCLN) says
        mov dx, [SC_CUR]
        jmp entry.next
%endif
%ifdef POST4_ON
        mov al, 0xFF            ; POST-4: the lines an abandoned ROM opened are not noted (opt_irq_note runs after entry.back). The next call rewrites
        out 0x21, al            ; the master mask, and the end of the phase masks both
        out 0xA1, al
%endif
        jmp entry.back          ; M14 fix: through the same cli/cld as a normal return (a hung ROM can leave DF=1); then resumes where a normal return would: the start plus the length rounded up to 2 KB
%endif
