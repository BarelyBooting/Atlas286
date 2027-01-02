; SPDX-License-Identifier: MIT
; CARRIED OVER from Atlas286 setup/wip-f2-m4 @ 590a9d2, src/m3a/ata.inc (our own code; checked for vendor ROM text 2026-10-04: none, Phoenix is named in comments only).
; Copyright (c) 2026 Tony Atkins. First written in the owner's earlier private Atlas286 project, MIT licensed there under
; BarelyBooting.com, the owner's own project identity (owner confirmation 2026-12-13).
; ============================================================================
; ata.inc -- the ATA task-file layer for the M3a handler.
;
; WRITTEN UNDER ROM CONSTRAINTS FROM THE FIRST LINE, per M3A-SCOPE.md section 3:
; no writable memory is touched except the CALLER'S buffer and the stack. There
; is no bounce buffer and no scratch variable, so nothing here stops working
; when this code executes out of an EPROM.
;
; THIS IS NOT `ATAPROBE.ASM` MOVED. `M3A-HANDLER.md` §2 records four specific
; ways the inherited primitives do not survive the move; each is addressed here
; rather than inherited:
;
;   2.1  ata_read forced ES = DS. INT 13h AH=02h transfers to the CALLER'S
;        ES:BX, so the destination is a parameter here. This is also why no
;        bounce buffer is needed, which is what makes the 18-byte state budget
;        possible at all.
;   2.2  ata_setup_lba was 16-bit -- 65,536 sectors is 32 MB. The frozen ceiling
;        is 16,450,560 sectors, so the full 28-bit LBA is loaded across four
;        task-file registers plus the low nibble of the drive/head byte.
;   2.3  Both inherited wait loops polled 1F7h. READING 1F7h CLEARS A PENDING
;        INTERRUPT. Harmless in a standalone diagnostic; in a handler that
;        chains to Phoenix it silently eats an acknowledgement Phoenix is
;        waiting on. Every poll here reads ALT STATUS (3F6h), which does not.
;        Exactly one deliberate 1F7h read remains, at end-of-command, which is
;        the read that is *supposed* to clear it.
;   2.4  The inherited loop collapsed timeout and ERR into one `stc`, so a
;        caller could not tell "never answered" from "answered and refused".
;        Acceptance items 12 and 14 require those to return DIFFERENT INT 13h
;        codes, so every wait here returns a REASON, not just CF.
;
; §5: TWO INDEPENDENT BOUNDS, AND NEITHER IS TRUSTED ALONE.
;   The iteration counter is CPU-speed dependent -- the same count is a
;   different wall-clock timeout on a 6 MHz 286 than on a 12 MHz one, and we do
;   not control this board's clock. The PIT bound is speed-independent and has
;   the opposite failure: IF THE PIT IS DEAD OR NOT YET INITIALISED A PIT-ONLY
;   BOUND NEVER EXPIRES, and the handler hangs at POST -- which bricks the
;   machine until the EPROMs are swapped. Whichever expires first wins.
;
;   The float test for FFh BEFORE ANYTHING IS WRITTEN is not one of the two
;   bounds. It is what stops an absent drive from ever entering a loop at all.
; ============================================================================

; --- task file. These addresses are ASSUMED, not discovered, and that is a
; --- deliberate limit: this is an option ROM, not a PnP enumerator.
; --- DOSBox-X's `io`/`altio` can move the controller, but its own schema says
; --- "setting the I/O port to non-standard values will not work unless the
; --- guest OS is using the ISA PnP BIOS to detect the IDE controller". So a
; --- relocated controller is a NEGATIVE fixture only -- it proves this code
; --- fails closed when nothing answers at 1F0h. It CANNOT prove the code
; --- discovers a controller elsewhere, because it never looks elsewhere.
M3A_ATA_DATA        equ 0x1F0
M3A_ATA_ERROR       equ 0x1F1
M3A_ATA_SECCNT      equ 0x1F2
M3A_ATA_LBA0        equ 0x1F3
M3A_ATA_LBA1        equ 0x1F4
M3A_ATA_LBA2        equ 0x1F5
M3A_ATA_DRVHEAD     equ 0x1F6
M3A_ATA_STATUS      equ 0x1F7          ; reading this CLEARS a pending interrupt
M3A_ATA_CMD         equ 0x1F7
M3A_ATA_STAT        equ 0x3F6          ; reading this does NOT. All polls use it, but an MFM controller's are at 1F7h (ATP STAT)
M3A_ATA_ALTSTAT     equ 0x3F6          ; the same port, to write

M3A_ST_ERR          equ 0x01
M3A_ST_DRQ          equ 0x08
M3A_ST_DSC          equ 0x10
M3A_ST_DRDY         equ 0x40
M3A_ST_BSY          equ 0x80

M3A_CMD_READ        equ 0x20
M3A_CMD_IDENTIFY    equ 0xEC

M3A_TMO_OUTER       equ 30
M3A_TMO_INNER       equ 0xFFFF
; NOW (2026-12-28): m3a_ata_wait is bounded by ATAW_WRAPS / ATAW_OUTER below, 10 s at every CPU speed. The two paragraphs that follow are the history
; of the older bound, which only -DM19_NO_ATAWT still uses.
; PIT channel 0 free-runs at 1.193182 MHz with a 65536 divisor, so it wraps
; every ~54.925 ms. 20 wraps is ~1.1 s: long enough that a healthy drive never
; reaches it, short enough that POST does not appear to have hung.
;
; CORRECTED 2026-09-28 (DISPATCH m3b-storage-001 Lane C, from M3B-STORAGE-
; ROM.md s4.5). The paragraph above is kept; its figure and its claim are
; WRONG. m3a_pit_charge samples the PIT once per inner pass, and one inner
; pass (65,535 x 21 clocks = 1,376,235 clocks, before I/O wait states) is
; 178.5 ms at 7.71 MHz and 229.4 ms at 6 MHz -- more than three PIT periods,
; so each sample sees a "wrap" with probability about one half, the 20-wrap
; budget needs about 40 passes, and the 30-pass outer cap (M3A_TMO_OUTER) ends
; the wait first. THE BOUND IS EFFECTIVELY 20-30 PASSES: 3.6-5.4 s at 7.71 MHz,
; 4.6-6.9 s at 6 MHz, longer on iron by the unmeasured I/O wait states. It is
; NOT speed-independent. It is accepted for run-time waits (design s4.5); the
; install-time ready wait after POST's reset does not use it (atlas_install).
M3A_PIT_WRAPS       equ 20
%ifndef M19_NO_ATAWT
; 2026-12-28 (v0.94): the bound above was 2.7 s on a 25 MHz model and 5 s at 6 MHz, so a disk whose motor stood still, or that was retrying a sector, got
; 80h (and a channel reset) on the faster board only, a write included. m3a_ata_wait now samples the PIT every 2,048 reads, as the POST probe does
; (a read-out wrap is 27.46 ms, HD_POST_WRAPS in int13.asm): 365 wraps are 10 s at every CPU speed. ATAW_OUTER bounds it when the PIT stands still (10.9 M
; reads, 10 s at 0.92 us a read). ATAW_MIN: a program may run channel 0 faster; the wraps do not end the wait before the old bound's 30 x 65,536 reads.
ATAW_INNER          equ 2048
ATAW_WRAPS          equ 365
ATAW_OUTER          equ 5308
ATAW_MIN            equ 960
%endif

; --- ATA-layer reasons. These are NOT INT 13h codes. Binding reason to
; --- returned code is the handler's job, and M3A-HANDLER.md §4.4 records that
; --- binding as PROPOSED, NOT SETTLED.
M3A_RSN_OK          equ 0x00
M3A_RSN_NODRIVE     equ 0x01           ; float test: the bus reads FFh or 00h
M3A_RSN_TIMEOUT     equ 0x02           ; a bound expired
M3A_RSN_ERR         equ 0x03           ; drive asserted ERR; Error register in AL
M3A_RSN_NODRQ       equ 0x04           ; command accepted, no data phase
M3A_RSN_BADCOUNT    equ 0x05           ; caller asked for 0 or >128 sectors
M3A_RSN_DF          equ 0x06           ; 2026-09-28: DEVICE FAULT (status 20h)
                                       ; at the end of a write -> 20h
M3A_RSN_ABORT       equ 0x07           ; 2026-09-28: the drive ABORTED the
                                       ; command (Error bit 2) -> BADCMD
M3A_RSN_MISMATCH    equ 0x08           ; 2026-09-29 (P5-04): a sector read back
                                       ; different from what was written -> 20h

; M18 FD-13 (D177, D222, D223; tools/m18_changes.json): ATP X loads DX with the task-file port M3A_ATA_X of the channel of the unit HD_CUR (bit 1 set,
; units 2-3: the secondary, 170h-177h / 376h; else the primary). ATP ALTSTAT is for writing 3F6h, ATP STAT for reading the status there (0.95: an MFM
; controller may have nothing to read at 3F6h; ata_pSTAT, src/storage/mfm.inc, gives 1F7h for it). With -DM18_NO_FD13 it is the M17 `mov dx, M3A_ATA_X`. The ATAPI code (atapi.inc)
; keeps its own primary-only loads; it shares settle and wait, so HD_CUR is 0 whenever it runs (hd_init ends with 0, INT 13h sets it back on exit).
%macro ATP 1
%ifdef M18_NO_FD13
        mov dx, M3A_ATA_%1
%elifdef M19_BASEMEM            ; base-locate boards (ibm5170): the channel tail below reads HD_CUR through DS, and DS is pointed at the private block HERE,
%ifdef M19_PVCALL
        call priv_pv            ; as below, with the push inside priv_pv
%else
        push ds                 ; at the call site. On this board the block is found by a call (priv_ds), and a call inside the channel tail is what the
        call priv_ds            ; SAFEHW channel-tail rule (tools/safehw_scan.py chan_tail) does not allow: with the call out here the tail is the same
%endif
        call ata_p%1            ; bare test as on every other board and the scanner resolves every task-file port (2026-12-21; until then the tail
        pop ds                  ; called priv_ds itself and the scanner rule had been relaxed to let it)
%else
        call ata_p%1
%endif
%endmacro
; v0.95: one look-up per entry. The INT 13h data path found the private block again at every access (38 times for one sector,
; about two thirds of the BIOS's own time in the call, counted on the CPU model). Now a routine marked ONCE finds it at its public
; entry and keeps DS on it for its whole body. Its body (label .bdy) assumes DS = the private block: inside it the ports are loaded
; with ATPD and private fields are touched with PVD (no look-up), and it calls other such bodies as INNER(name). The public names
; work from any DS as before. m3a_ata_read, _write and _verify and hd_tf have no public wrapper: their callers (xfer,
; part_geo) hold DS on the block already. M19_NO_PVONCE: a look-up at every access, the code of before.
%ifdef M19_NO_PVONCE
%define INNER(x) x
%define SETTLE_BODY m3a_ata_settle
%define DEVSEL_BODY m3a_ata_devsel
%else
%define INNER(x) x %+ .bdy
%define SETTLE_BODY m3a_ata_settle_body
%define DEVSEL_BODY m3a_ata_devsel_body
%endif
; The argument is the body's label. m3a_ata_settle and m3a_ata_devsel name a global one: hd_srst keeps DX across a call to it, and tools/safehw_scan.py can prove that only
; through calls to global routines (the bytes are the same either way).
%macro ONCE 0-1 .bdy
%ifndef M19_NO_PVONCE
        push ds
%ifndef BUG_PVONCE_NODS          ; RED fixture: the body runs on the caller's DS
        PDS
%endif
        call %1
        pop ds
        ret
%1:
%endif
%endmacro
%macro ATPD 1                   ; ATP with DS = the private block already
%ifdef M19_NO_PVONCE
        ATP %1
%elifdef M18_NO_FD13
        ATP %1
%else
        call ata_p%1
%endif
%endmacro
%macro ATA_BEGIN 0              ; the unit selected and ready for a command, or .fail with the reason (DS = the private block)
%ifdef HD_SMALL
        call    INNER(ata_begin)
%else
        call    INNER(m3a_ata_present)
        jc      .fail
        call    INNER(m3a_ata_select)
%endif
        jc      .fail
%endmacro
%macro PVD 1+                   ; PV with DS = the private block already
%ifdef M19_NO_PVONCE
        PV %1
%else
        %1
%endif
%endmacro

%ifndef M18_NO_FD13
; ata_pX: DX := port X of the channel of HD_CUR. Each loads the primary port, then ata_pch moves it to the secondary for units 2-3. Flags and all else kept.
; Reached only through ATP (on a base-locate board they need DS = the private block, which ATP sets).
ata_pDATA:
        mov dx, M3A_ATA_DATA
        jmp short ata_pch
ata_pERROR:
        mov dx, M3A_ATA_ERROR
        jmp short ata_pch
ata_pSECCNT:
        mov dx, M3A_ATA_SECCNT
        jmp short ata_pch
ata_pLBA0:
        mov dx, M3A_ATA_LBA0
        jmp short ata_pch
ata_pLBA1:
        mov dx, M3A_ATA_LBA1
        jmp short ata_pch
ata_pLBA2:
        mov dx, M3A_ATA_LBA2
        jmp short ata_pch
ata_pDRVHEAD:
        mov dx, M3A_ATA_DRVHEAD
        jmp short ata_pch
%ifndef MFM_ON
ata_pSTAT:
%endif
ata_pALTSTAT:
        mov dx, M3A_ATA_ALTSTAT
        jmp short ata_pch
ata_pCMD:
ata_pSTATUS:
        mov dx, M3A_ATA_STATUS
ata_pch:
        pushf
%ifdef M19_BASEMEM
        test byte [HD_CUR], 2   ; DS = the private block: ATP set it (above)
%else
        PV test byte [HD_CUR], 2
%endif
        jz .p
        xor dl, 0x80            ; 1F0h-1F7h -> 170h-177h, 3F6h -> 376h
.p:     popf
        ret
%endif

; ---------------------------------------------------------------------------
; m3a_pit_read -- current PIT channel 0 count.
;   out  AX = counter value.  Clobbers AX only.
;
; A COUNTER-LATCH IS NOT A MODE WRITE. Port 43h receives 00h, which latches
; counter 0 for reading and does NOT reprogram it. Called out explicitly
; because an unpublished sibling project's fault-injection suite carries an invariant that a healthy
; build writes no CONTROL WORD to counter 0; a reader who greps `out 0x43`
; should be able to tell which of the two this is without disassembling it.
;
; The latch and its two reads are indivisible -- an interrupt landing between
; them returns half of one sample and half of the next -- so the caller's
; interrupt state is saved and restored rather than assumed.
; ---------------------------------------------------------------------------
m3a_pit_read:
        pushf
        cli
        xor     al, al                  ; latch counter 0
        out     0x43, al
        in      al, 0x40                ; LSB first
        mov     ah, al
        in      al, 0x40                ; then MSB
        xchg    al, ah                  ; AX = MSB:LSB
        POPF_I
        ret

; ---------------------------------------------------------------------------
; m3a_pit_charge -- charge elapsed PIT time against the wrap budget.
;   in   DI = previous sample, SI = wraps remaining
;   out  DI = new sample, SI = updated budget
;        CF set = the PIT bound is exhausted
;
; Counter 0 counts DOWN, so a new sample GREATER than the previous one means it
; wrapped through zero. That is the entire mechanism, and it needs no memory --
; both values live in registers the caller already owns.
;
; A DEAD PIT READS CONSTANT: `new > old` is never true, SI never decrements,
; and this bound never fires. THAT IS PRECISELY WHY IT IS NOT THE ONLY BOUND.
; ---------------------------------------------------------------------------
m3a_pit_charge:
        push    ax
        call    m3a_pit_read
        cmp     ax, di
        mov     di, ax                  ; adopt the new sample either way
        jbe     .no_wrap                ; still counting down: no wrap yet
        dec     si
        jz      .exhausted
.no_wrap:
        pop     ax
        clc
        ret
.exhausted:
        pop     ax
        stc
        ret

; ---------------------------------------------------------------------------
; m3a_ata_wait -- wait for BSY to clear, then require a mask of status bits.
;   in   AH = status bits that must ALL be set once BSY clears (0 = demand none)
;   out  CF clear -> ready; AL = the Alt Status that satisfied it
;        CF set   -> AH = reason; for M3A_RSN_ERR, AL = the ATA Error register
;
; THE MASK ARRIVES IN AH, NOT BL, because every caller here holds the caller's
; buffer pointer in BX. Only AX is clobbered, which is what lets the transfer
; loop keep its pointer and its counter in registers across the wait.
; ---------------------------------------------------------------------------
m3a_ata_wait:
        ONCE
%ifdef HD_SMALL
; 0.95: the first look at the status comes before anything else. The registers and the PIT baseline (four port accesses) are for a unit that is BSY.
        push    dx
        ATPD    STAT
        in      al, dx
        test    al, al                  ; BSY is bit 7
        js      .slow
.nb:    test    al, M3A_ST_ERR          ; BSY is clear, so ERR is meaningful now and not before
        jnz     .err
        push    ax
        and     al, ah
        cmp     al, ah
        pop     ax
        je      .x                      ; every bit demanded is there (CF clear), AL = the status
        mov     ah, M3A_RSN_NODRQ       ; accepted, no error and no data phase: not a timeout
        jmp     short .f
.slow:  push    cx
        push    si
        push    di
        push    bp
        mov     di, ax
        call    m3a_pit_read
        xchg    ax, di                  ; DI = PIT baseline, AH = the bits again
        mov     si, ATAW_WRAPS          ; SI = wrap budget
        mov     bp, ATAW_OUTER          ; BP = outer iteration budget
.outer: mov     cx, ATAW_INNER
.inner: in      al, dx
        test    al, al
        jns     .rdy
        loop    .inner
        call    m3a_pit_charge          ; charge BOTH bounds; either may end this
        jnc     .nx
        cmp     bp, ATAW_OUTER - ATAW_MIN
        jbe     .to
        inc     si                      ; the wraps are spent, the least number of reads is not
.nx:    dec     bp
        jnz     .outer
.to:    stc
.rdy:   pop     bp                      ; (CF clear from the TEST)
        pop     di
        pop     si
        pop     cx
        jnc     .nb
        mov     ah, M3A_RSN_TIMEOUT
        jmp     short .f
.err:   ATPD    ERROR
        in      al, dx                  ; the REASON, not merely the fact
        mov     ah, M3A_RSN_ERR
.f:     stc
.x:     pop     dx
        ret
%else
        push    bx
        push    cx
        push    dx
        push    si
        push    di

        mov     bl, ah                  ; BL = demanded bits
        call    m3a_pit_read
        mov     di, ax                  ; DI = PIT baseline
%ifndef M19_NO_ATAWT
        push    bp
        mov     si, ATAW_WRAPS          ; SI = wrap budget
        mov     bp, ATAW_OUTER          ; BP = outer iteration budget
%else
        mov     si, M3A_PIT_WRAPS       ; SI = wrap budget
        mov     bh, M3A_TMO_OUTER       ; BH = outer iteration budget
%endif
%ifdef M18_NO_FD13
.outer:
%ifndef M19_NO_ATAWT
        mov     cx, ATAW_INNER
%else
        mov     cx, M3A_TMO_INNER
%endif
.inner:
        ATPD     STAT
%else
        ATPD     STAT                 ; M18 FD-13: the channel's Alternate Status, loaded once (m3a_pit_charge keeps DX)
.outer:
%ifndef M19_NO_ATAWT
        mov     cx, ATAW_INNER
%else
        mov     cx, M3A_TMO_INNER
%endif
.inner:
%endif
        in      al, dx
        test    al, M3A_ST_BSY
        jz      .not_busy
        loop    .inner

        ; The inner budget expired. Charge BOTH bounds; either may end this.
        call    m3a_pit_charge
%ifndef M19_NO_ATAWT
        jnc     .nx
        cmp     bp, ATAW_OUTER - ATAW_MIN
        jbe     .timeout
        inc     si                      ; the wraps are spent, the least number of reads is not
.nx:    dec     bp
        jnz     .outer
%else
        jc      .timeout
        dec     bh
        jnz     .outer
%endif
        jmp     .timeout

.not_busy:
        ; BSY is clear, so ERR is meaningful now and not before.
        test    al, M3A_ST_ERR
        jnz     .err
        or      bl, bl
        jz      .ready                  ; nothing demanded
        mov     ah, al
        and     ah, bl
        cmp     ah, bl
        je      .ready
        ; Not busy, no error, but the demanded bit never appeared. The command
        ; was accepted and produced no data phase -- a DIFFERENT condition from
        ; a timeout, which the acceptance list requires us to distinguish.
        mov     ah, M3A_RSN_NODRQ
        jmp     .fail
.err:
        ATPD     ERROR
        in      al, dx                  ; the REASON, not merely the fact
        mov     ah, M3A_RSN_ERR
        jmp     .fail
.timeout:
        mov     ah, M3A_RSN_TIMEOUT
.fail:
%ifndef M19_NO_ATAWT
        pop     bp
%endif
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        stc
        ret
.ready:
%ifndef M19_NO_ATAWT
        pop     bp
%endif
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        clc
        ret

%endif

; ---------------------------------------------------------------------------
; m3a_ata_present -- the float test. MUST run before anything is written.
;   out  CF clear = something is answering
;        CF set   -> AH = M3A_RSN_NODRIVE
;
; An absent controller floats the bus high, so Status reads FFh; a dead one
; reads 00h -- no BSY, no DRDY, nothing. Writing the task file first and only
; then waiting is how an absent drive turns every call into a full timeout;
; this turns it into an immediate answer.
; ---------------------------------------------------------------------------
m3a_ata_present:
        ONCE
        push    dx
        call    DEVSEL_BODY          ; M12 (D45): the unit under test is selected FIRST, so the status read below is ITS status
        ATPD     DRVHEAD                 ; (a slave-only channel has nothing at the master's address; the old code read whatever was selected last)
        out     dx, al
%ifdef HD_SMALL
        ATPD    STAT
        in      al, dx                  ; the 400 ns, four reads as in m3a_ata_settle, written out (one after the other they are 800 ns on a 25 MHz 286
        in      al, dx                  ; with no wait state at all); the fifth counts
        in      al, dx
        in      al, dx
%else
        call    SETTLE_BODY
        ATPD     STAT
%endif
        in      al, dx
        pop     dx
        cmp     al, 0xFF
        je      .absent
%ifndef M15_NO_STOR
        cmp     al, 0x7F                ; M15 STOR (7F-RT): no device reports 7Fh (BSY clear, every other bit set); absent at run time as hd_chreset rules at POST (D69)
        je      .absent
%endif
        or      al, al
        jz      .absent
        clc
        ret
.absent:
        mov     ah, M3A_RSN_NODRIVE
        stc
        ret

; ---------------------------------------------------------------------------
; m3a_ata_devsel -- M12 (D45): the drive/head register value for the ATA unit HD_CUR (private block): E0h | unit << 4
;   (LBA mode, LBA[27:24] = 0). out AL.  Clobbers AL only.  HD_CUR is 0 (master) at rest; hd_init and INT 13h (hd_sel) set it.
; ---------------------------------------------------------------------------
m3a_ata_devsel:
        ONCE m3a_ata_devsel_body
%ifndef M14_NO_A15
        ; M14 A15: bit 6 (LBA) only for a unit POST exposed as an LBA disk (HD_ST 1, PH_HDS 0). Every other select, IDENTIFY and the probe
        ; included, is A0h | unit << 4, so a drive without LBA never sees bit 6.
        push    bx
        PVD      mov bl, [HD_CUR]
        xor     bh, bh
%ifdef BUG_UNIT0
        xor     bl, bl                  ; RED (M12): every command goes to the master
%endif
        mov     al, bl
        shl     al, 4
        or      al, 0xA0
        PVD      cmp byte [bx + HD_ST], 1
        jne     .chs
        PVD      cmp byte [bx + PH_HDS], 0
        jne     .chs
%ifndef BUG_A15_NOBIT6
        or      al, 0x40
%endif
.chs:
%ifdef BUG_A15_BIT6
        or      al, 0x40                ; RED (A15 R4): bit 6 on every select, the M13 constant
%endif
        pop     bx
        ret
%else
        PVD      mov al, [HD_CUR]
%ifdef BUG_UNIT0
        xor     al, al                  ; RED (M12): every command goes to the master
%endif
        shl     al, 4
        or      al, 0xE0
        ret
%endif

; ---------------------------------------------------------------------------
; m3a_ata_select -- select the master, re-checking BSY AFTER selection.
;   out  CF set -> AH = reason.  Clobbers AX.
;
; Re-checking after selection is inherited deliberately (§2.5): it is cheap,
; and it stops correctness resting on there never being a second device.
; ---------------------------------------------------------------------------
;
; CORRECTED 2026-09-28 (DISPATCH m3b-storage-001 Lane C, found by the unit
; fixtures, test/m3b-storage-unit.py). ATA clears ERR only when the NEXT
; COMMAND IS WRITTEN. The two waits here run BEFORE any command, so a set ERR
; is the PREVIOUS command's, and m3a_ata_wait reported it as this call's
; failure. The effect was not one spurious error: every later call -- AH=00h
; reset included, which also selects -- failed the same way, because nothing
; ever wrote the command that would clear it. The disk was lost until reboot
; after any single failed command. Selection needs BSY clear and nothing
; else, so a stale ERR is now accepted here; a TIMEOUT still fails. The ERR
; test inside m3a_ata_wait is unchanged, and it is right for the waits that
; follow a command.
;
; 0.95, ata_begin: m3a_ata_present and this in one, what every data command starts with. present has selected the unit, waited its 400 ns and read its status:
; BSY clear and DRDY set there is all that the waits below could find, so the unit is not selected a second time. Anything else goes the whole way. AX clobbered.
%ifdef HD_SMALL
ata_begin:
        ONCE
        call    INNER(m3a_ata_present)
        jc      .out
%ifndef BUG_SMALL_NOBSY                 ; RED fixture: a unit that is still BSY is taken for ready
        and     al, M3A_ST_BSY | M3A_ST_DRDY
        cmp     al, M3A_ST_DRDY
        je      .out                    ; (CF clear)
%else
        clc
        jmp     short .out
%endif
        xor     ah, ah
        call    INNER(m3a_ata_wait)     ; BSY clear BEFORE we select
        jnc     .c1
        cmp     ah, M3A_RSN_ERR         ; a stale ERR, as above
        jne     .fail
.c1:    call    DEVSEL_BODY
        ATPD    DRVHEAD
        out     dx, al
        call    SETTLE_BODY
        xor     ah, ah
        call    INNER(m3a_ata_wait)     ; and again AFTER
        jnc     .out
        cmp     ah, M3A_RSN_ERR
        je      .out
.fail:  stc
.out:   ret
%else
m3a_ata_select:
        ONCE
        push    cx
        push    dx
        xor     ah, ah
        call    INNER(m3a_ata_wait)            ; BSY clear BEFORE we select
        jnc     .clear1
        cmp     ah, M3A_RSN_ERR         ; a stale ERR: BSY is clear, which
        jne     .fail                   ; is all this wait is for
.clear1:
        call    DEVSEL_BODY          ; M12: LBA mode, the unit HD_CUR, LBA[27:24] = 0 (was the constant E0h = master)
        ATPD     DRVHEAD
        out     dx, al
        call    SETTLE_BODY
        xor     ah, ah
        call    INNER(m3a_ata_wait)            ; and again AFTER
        jnc     .out
        cmp     ah, M3A_RSN_ERR
        jne     .fail
        clc
.out:
        pop     dx
        pop     cx
        ret
.fail:
        stc
        pop     dx
        pop     cx
        ret

%endif

; ---------------------------------------------------------------------------
; m3a_ata_settle -- the mandatory 400 ns delay, as four Alt Status reads.
;   Clobbers AL only.
;
; REQUIRED AFTER EVERY COMMAND WRITE, not merely after device selection. The
; status register is not valid for 400 ns after a command is written, and a
; drive that has not yet raised BSY reads as "not busy, no DRQ" -- which this
; layer would correctly-but-wrongly report as M3A_RSN_NODRQ.
;
; That failure is INTERMITTENT AND FAST-MACHINE-BIASED: the quicker the host
; issues the poll after the OUT, the likelier it is to win the race. It would
; therefore appear on real hardware and hide in an emulator, which is the worst
; direction for a defect to point.
;
; Four reads of Alt Status is the canonical form; it is used rather than a
; counted delay because it costs the same at any CPU clock, and Alt Status is
; the one status port that does not clear a pending interrupt (see the header).
; ---------------------------------------------------------------------------
m3a_ata_settle:
        ONCE m3a_ata_settle_body
        push    cx
        push    dx
        mov     cx, 4
        ATPD     STAT
.spin:
        in      al, dx
        loop    .spin
        pop     dx
        pop     cx
        ret

%ifndef M19_NO_MULTI
; ---------------------------------------------------------------------------
; ata_ack -- v0.95: one read of the STATUS register (1F7h / 177h), then DX = the data port. Clobbers AL, DX.
; A WD WDAC280 (1991) sends the first sector of a READ of several and holds the next one until the STATUS register is read, which
; acknowledges its interrupt; Alternate Status does not release it (measured on the drive, 2026-12-29). The standard asks the same of a
; host for every data block. BUG_MULTI_NOACK: without the read.
; ---------------------------------------------------------------------------
ata_ack:
        ATPD     STATUS
%ifndef BUG_MULTI_NOACK
        in      al, dx
%endif
        and     dl, 0xF8                ; 1F7h -> 1F0h, 177h -> 170h
        ret
%endif

%ifdef HD_MUL
; ---------------------------------------------------------------------------
; 0.96 block mode. A drive that took SET MULTIPLE MODE (C6h, hd_mult) gives or takes HD_BLK sectors per DRQ under C4h / C5h. A single sector keeps 20h / 30h:
; it gains nothing, and the one-at-a-time redo in xfer then never depends on the block size.
;   ata_blk     in  CL = sectors, DS = the private block.  out  CF set = send the block command, BL = sectors a DRQ. Clobbers BH.
;   ata_blkend  after the last sector of a block read: BSY clear, no ERR, DRQ clear. CF set, AH = the reason, if not. Another program may have given the drive
;               another block size; then the counts do not meet, DRQ is still up here (or never came), and xfer resets the drive and reads the run again.
; ---------------------------------------------------------------------------
M3A_CMD_READMUL  equ 0xC4
M3A_CMD_WRITEMUL equ 0xC5
M3A_CMD_SETFEA   equ 0xEF               ; 0.96: SET FEATURES; hd_ncmd sends it with 82h only
M3A_CMD_SETMUL   equ 0xC6
ata_blk:
        mov     bl, 1
        cmp     cl, bl
        je      .x                      ; (CF clear)
        PVD     mov bl, [HD_CUR]
        xor     bh, bh
        PVD     mov bl, [bx + HD_BLK]
        cmp     bl, 2
        cmc                             ; CF set: 2 or more, the block command
        jc      .x
        mov     bl, 1
.x:     ret
ata_blkend:
        xor     ah, ah
        call    INNER(m3a_ata_wait)
        jc      .x
        test    al, M3A_ST_DRQ          ; (CF clear)
        jz      .x
        mov     ah, M3A_RSN_NODRQ
        stc
.x:     ret
%endif

; ---------------------------------------------------------------------------
; m3a_ata_read -- READ SECTORS into the CALLER'S buffer.
;   in   AL    = sector count, 1..128. Zero is REJECTED, not read as 256.
;        SI:DI = 28-bit LBA (SI = high word, DI = low word)
;        ES:BX = destination -- the caller's, per INT 13h AH=02h
;   out  CF clear -> AH = 0, every sector transferred
;        CF set   -> AH = reason; ES:BX MAY BE PARTIALLY WRITTEN
;
; The partial-write statement is deliberate. INT 13h has no way to say "three
; of five sectors arrived", so a caller that retries must reissue the whole
; request. Recording that here is cheaper than a caller discovering it.
; ---------------------------------------------------------------------------
m3a_ata_read:
        push    bx
        push    cx
        push    dx
        push    si
        push    di

        or      al, al
        jz      .badcount
        cmp     al, 128
        ja      .badcount
        mov     cl, al                  ; CL = count; survives every OUT below

        ATA_BEGIN

%ifndef M14_NO_A15
        call    hd_tf                   ; M14 A15: the task file by the unit's mode (LBA28, or physical CHS)
%else
        ; --- the task file: 28 bits across four registers plus a nibble.
        ATPD     SECCNT
        mov     al, cl
        out     dx, al                  ; sector count

        mov     ax, di
        ATPD     LBA0
        out     dx, al                  ; LBA[7:0]  = DI low

        mov     ax, di
        mov     al, ah
        ATPD     LBA1
        out     dx, al                  ; LBA[15:8] = DI high

        mov     ax, si
        ATPD     LBA2
        out     dx, al                  ; LBA[23:16] = SI low

        mov     ax, si
        mov     al, ah
        and     al, 0x0F                ; LBA[27:24] only -- 28-bit, not 32
        mov     ah, al
        call    DEVSEL_BODY          ; M12: LBA mode and the unit HD_CUR (was the constant E0h = master)
        or      al, ah
        ATPD     DRVHEAD
        out     dx, al
%endif

        ; SI and DI have delivered the LBA and are now free.
        xor     ch, ch
        mov     si, cx                  ; SI = sectors remaining
        mov     di, bx                  ; ES:DI = the caller's buffer

%ifdef HD_MUL
        call    ata_blk                 ; AL = the command, BL = sectors a DRQ
%endif
%ifdef HD_MUL
        jc      .mult                   ; each command byte stands at its own OUT: tests/test_m15_safehw_static.py proves every byte sent, in the source and in the image
%endif
        ATPD     CMD
        mov     al, M3A_CMD_READ
        out     dx, al
%ifdef HD_MUL
        jmp     short .sent
.mult:  ATPD     CMD
        mov     al, M3A_CMD_READMUL
        out     dx, al
.sent:
%endif
        call    SETTLE_BODY          ; status is not valid for 400 ns

.sector_loop:
        mov     ah, M3A_ST_DRQ
        call    INNER(m3a_ata_wait)            ; preserves SI and DI
%ifndef M14_NO_A15
        jc      .drain
%else
        jc      .fail
%endif

        ; Interrupts off ACROSS THE TRANSFER ONLY, with the caller's flag state
        ; saved and restored rather than assumed. A 256-word burst interrupted
        ; halfway leaves the drive mid-data-phase with no way to resynchronise.
        pushf
        cli
        mov     cx, 256
%ifdef M19_NO_MULTI
        ATPD     DATA
%else
        call    ata_ack                 ; v0.95: STATUS once a sector, after DRQ and before the data; DX = the data port
%endif
%ifdef HD_MUL
        mov     bh, bl
.blk:   cld                             ; for every sector: POPF_I below restores the flags of before
        rep     insw
        POPF_I                          ; interrupts get their turn after every sector, inside a block too
        dec     si
        jz      .last
        dec     bh
        jz      .sector_loop
        pushf
        cli
        mov     cx, 256                 ; the next sector of the block: DX is still the data port, no DRQ to wait for
        jmp     short .blk
.last:  cmp     bl, 1
        je      .one
%ifndef BUG_MULT_NOENDCHK       ; RED fixture: the end of a block read is not checked
        call    ata_blkend              ; the block size is a setting in the drive: a block command must end with DRQ clear
        jc      .fail
%endif
.one:
%else
        cld
        rep     insw                    ; 186+ block input; the target is a 286
        POPF_I                          ; DI has advanced by 512

        dec     si
        jnz     .sector_loop
%endif

        ; The ONE deliberate 1F7h read: end-of-command, the read that is
        ; supposed to clear a pending interrupt.
%ifdef HD_SMALL
        or      dl, 7                   ; the data port -> STATUS (1F7h, 177h)
%else
        ATPD     STATUS
%endif
        in      al, dx

        xor     ah, ah
        jmp     .done
%ifndef M14_NO_A15
.drain:                                 ; M14 A15: a drive that reports an error (UNC) may still offer the data block (DRQ). Read it out, one block at
        cmp     ah, M3A_RSN_ERR         ; most, into nothing, so the next command does not meet a drive still in its data phase. The reason (AH)
        jne     .fail                   ; and the Error register (AL) are what the caller gets.
%ifndef BUG_A15_NODRAIN
        push    ax
        ATPD     STAT
        in      al, dx
        test    al, M3A_ST_DRQ
        jz      .dr1
%ifdef HD_MUL
        mov     ch, bl                  ; a whole block may be waiting
        xor     cl, cl
%else
        mov     cx, 256
%endif
        ATPD     DATA
.drw:   in      ax, dx
        loop    .drw
        ATPD     STATUS
        in      al, dx                  ; end of the command
.dr1:   pop     ax
%endif
        jmp     .fail
%endif
.badcount:
        mov     ah, M3A_RSN_BADCOUNT
.fail:
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        stc
        ret
.done:
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        clc
        ret

; ---------------------------------------------------------------------------
; m3a_ata_identify -- IDENTIFY DEVICE, STREAMED into the caller's buffer.
;   in   ES:BX = 512-byte destination, the caller's
;   out  CF clear -> AH = 0
;        CF set   -> AH = reason
;
; STREAMED rather than buffered: the handler has no 512 bytes of its own to put
; this in (§3), so IDENTIFY lands in the caller's buffer exactly as a sector
; read does. The two words this project actually wants are 60-61, the 28-bit
; LBA sector count -- the input the frozen translation consumes.
; ---------------------------------------------------------------------------
m3a_ata_identify:
        push    bx
        push    cx
        push    dx
        push    si
        push    di

%ifdef HD_SMALL
        call    ata_begin
%else
        call    m3a_ata_present
        jc      .fail
        call    m3a_ata_select
%endif
        jc      .fail

        ATP     CMD
        mov     al, M3A_CMD_IDENTIFY
        out     dx, al
        call    m3a_ata_settle          ; status is not valid for 400 ns

        mov     ah, M3A_ST_DRQ
        call    m3a_ata_wait
        jc      .fail

        mov     di, bx
        pushf
        cli
        mov     cx, 256
        ATP     DATA
        cld
        rep     insw
        POPF_I

        ATP     STATUS
        in      al, dx                  ; the deliberate end-of-command read
        xor     ah, ah
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        clc
        ret
.fail:
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        stc
        ret

%ifdef ATLAS_M3B_WRITEPATH
; ===========================================================================
; THE WRITE PATH. Assembled ONLY with -DATLAS_M3B_WRITEPATH, added 2026-09-28
; (M3B-STORAGE-ROM.md s7). OFF BY DEFAULT, AND OFF FOR IRON UNTIL Q1 HAS AN
; IRON RESULT (docs/OPEN-QUESTIONS.md:18): a write failure on this board
; cannot be attributed until the direct-ATA vs INT 13h comparison (F139) has
; one. Emulator scratch copies only, M3A-SCOPE.md s4.4's pattern.
; ===========================================================================
M3A_CMD_WRITE       equ 0x30
M3A_CMD_VERIFY      equ 0x40
M3A_ST_DF           equ 0x20            ; DEVICE FAULT, in the status register
M3A_ERR_ABRT        equ 0x04            ; ABORTED COMMAND, in the Error register

; ---------------------------------------------------------------------------
; m3a_ata_taskfile -- the 28-bit task file, shared by write and verify.
;   in   CL = count (1..128), SI:DI = LBA.   Clobbers AX, DX.
; The READ path keeps its own copy, unchanged, so the executed M3a read is
; not re-plumbed by a build parameter it does not use.
; ---------------------------------------------------------------------------
m3a_ata_taskfile:
%ifndef M14_NO_A15
        jmp     hd_tf                   ; M14 A15: by the unit's mode (LBA28, or physical CHS)
%endif
        ATPD     SECCNT
        mov     al, cl
        out     dx, al
        mov     ax, di
        ATPD     LBA0
        out     dx, al
        mov     al, ah
        ATPD     LBA1
        out     dx, al
        mov     ax, si
        ATPD     LBA2
        out     dx, al
        mov     al, ah
        and     al, 0x0F
        mov     ah, al
        call    DEVSEL_BODY          ; M12: the unit HD_CUR
        or      al, ah
        ATPD     DRVHEAD
        out     dx, al
        ret

; ---------------------------------------------------------------------------
; m3a_ata_write -- WRITE SECTORS (30h) from the CALLER'S buffer.
;   in   AL = count 1..128; SI:DI = LBA; ES:BX = source (already normalised
;        by m3a_norm64k, so BX + count x 512 <= 10000h)
;   out  CF clear -> AH = 0.  CF set -> AH = reason; some sectors MAY have
;        been written (INT 13h cannot say which).
;
; ONE SECTOR PER DRQ, no multi-sector command: CF cards commonly advertise a
; multiple of 1 (M3A-SCOPE "CF-specific").
; ---------------------------------------------------------------------------
m3a_ata_write:
        push    bx
        push    cx
        push    dx
        push    si
        push    di

        or      al, al
        jz      .badcount
        cmp     al, 128
        ja      .badcount
        mov     cl, al

        ATA_BEGIN
        call    m3a_ata_taskfile        ; CL, SI:DI -> the task file

        xor     ch, ch
        mov     di, cx                  ; DI = sectors remaining
        mov     si, bx                  ; SI = source offset in ES

%ifdef HD_MUL
        call    ata_blk
%endif
%ifdef HD_MUL
        jc      .mult                   ; each command byte stands at its own OUT: tests/test_m15_safehw_static.py proves every byte sent, in the source and in the image
%endif
        ATPD     CMD
        mov     al, M3A_CMD_WRITE
        out     dx, al
%ifdef HD_MUL
        jmp     short .sent
.mult:  ATPD     CMD
        mov     al, M3A_CMD_WRITEMUL
        out     dx, al
.sent:
%endif
        call    SETTLE_BODY

.sector_loop:
        mov     ah, M3A_ST_DRQ
        call    INNER(m3a_ata_wait)            ; preserves SI and DI
        jc      .fail

        ; `rep outsw` reads DS:SI, so DS IS THE CALLER'S BUFFER SEGMENT for
        ; exactly this burst. NOTHING that touches the state block may sit
        ; between the `pop ds` that sets it and the `pop ds` that restores
        ; it (design s6/s7). Interrupts off across the burst only.
        pushf
        cli
%ifndef M19_NO_PVONCE           ; DX first: the port load reads the private block, so it comes before DS leaves it
%ifdef M19_NO_MULTI
        ATPD    DATA
%else
        call    ata_ack
%endif
%endif
%ifdef HD_MUL
        mov     bh, bl
.blk:
%endif
        push    ds
        push    es
        pop     ds
        mov     cx, 256
%ifdef M19_NO_PVONCE
%ifdef M19_NO_MULTI
        ATP     DATA
%else
        call    ata_ack
%endif
%endif
        cld
        rep     outsw                   ; gate: ds-is-caller-buffer
        pop     ds
        POPF_I                          ; SI has advanced by 512

        dec     di
%ifdef HD_MUL
        jz      .last
        dec     bh
        jz      .sector_loop
        pushf
        cli
        jmp     short .blk              ; the next sector of the block (DX = the data port)
.last:
%else
        jnz     .sector_loop
%endif

        ; After the last sector: BSY clear, then ERR (via the wait) or DF.
        xor     ah, ah
        call    INNER(m3a_ata_wait)
        jc      .fail
        test    al, M3A_ST_DF
        jnz     .df
%ifdef HD_MUL
        test    al, M3A_ST_DRQ          ; it still wants data after a block command: its block is not the size we think
        jz      .ended
        cmp     bl, 1                   ; without the block command there is no size to get wrong: a write that took its data is good, as before 0.96
        mov     ah, M3A_RSN_NODRQ
        jne     .fail
.ended:
%endif
        ATPD     STATUS                  ; the one deliberate 1F7h read
        in      al, dx
        xor     ah, ah
        jmp     .done
.df:
        mov     ah, M3A_RSN_DF
        jmp     .fail
.badcount:
        mov     ah, M3A_RSN_BADCOUNT
.fail:
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        stc
        ret
.done:
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        clc
        ret

; ---------------------------------------------------------------------------
; m3a_ata_verify -- READ VERIFY SECTORS (40h), no buffer. PROVISIONAL (A14,
; R53.17): it becomes the ruled behaviour only in the maintainer's words.
;   in   AL = count 1..128; SI:DI = LBA
;   out  CF clear -> AH = 0.  CF set -> AH = reason; M3A_RSN_ABORT (-> BADCMD)
;        only when the drive aborted 40h.
; ---------------------------------------------------------------------------
m3a_ata_verify:
        push    cx
        push    dx
        or      al, al
        jz      .badcount
        cmp     al, 128
        ja      .badcount
        mov     cl, al
        ATA_BEGIN
        call    m3a_ata_taskfile
        ATPD     CMD
        mov     al, M3A_CMD_VERIFY
        out     dx, al
        call    SETTLE_BODY
        xor     ah, ah
        call    INNER(m3a_ata_wait)            ; BSY clear; ERR -> AL = Error reg
        jc      .err
        ATPD     STATUS
        in      al, dx
        xor     ah, ah
        pop     dx
        pop     cx
        clc
        ret
.err:
        cmp     ah, M3A_RSN_ERR
        jne     .fail
        test    al, M3A_ERR_ABRT
        jz      .fail
        mov     ah, M3A_RSN_ABORT
        jmp     .fail
.badcount:
        mov     ah, M3A_RSN_BADCOUNT
.fail:
        pop     dx
        pop     cx
        stc
        ret

; ---------------------------------------------------------------------------
; m3a_ata_readcmp -- READ SECTORS and COMPARE against the caller's buffer.
; Added 2026-09-29 (dispatch atlas286-finish-001 P5-04, PLAN.md:1132).
;   in   AL = count 1..128; SI:DI = LBA; ES:BX = the buffer just written
;   out  CF clear -> AH = 0, every word read equals the buffer
;        CF set   -> AH = reason; M3A_RSN_MISMATCH when the drive delivered
;                    the data and it differs. BX, CX, DX, SI, DI preserved.
; No second buffer: each word is read from the data port and XORed with the
; source word, the differences ORed into one accumulator, so a mismatch
; anywhere in the request is seen and nothing but the caller's buffer is
; touched. Interrupts off across each 256-word burst only, as the read.
; 0.95: m3a_ata_readcmp (read and compare, never called) is no longer assembled. M19_NO_DEADCMP puts it back.
%ifdef M19_NO_DEADCMP
; ---------------------------------------------------------------------------
m3a_ata_readcmp:
        push    bx
        push    cx
        push    dx
        push    si
        push    di
        or      al, al
        jz      .badcount
        cmp     al, 128
        ja      .badcount
        mov     cl, al
        ATA_BEGIN
        call    m3a_ata_taskfile        ; CL, SI:DI -> the task file
        xor     ch, ch
        mov     di, cx                  ; DI = sectors remaining
        mov     si, bx                  ; SI = source offset in ES
        xor     bx, bx                  ; BX = the accumulated difference
        ATPD     CMD
        mov     al, M3A_CMD_READ
        out     dx, al
        call    SETTLE_BODY
.sector_loop:
        mov     ah, M3A_ST_DRQ
        call    INNER(m3a_ata_wait)            ; preserves SI and DI (and BX)
        jc      .fail
        pushf
        cli
        mov     cx, 256
%ifdef M19_NO_MULTI
        ATPD     DATA
%else
        call    ata_ack
%endif
.word:
        in      ax, dx
        xor     ax, [es:si]
        or      bx, ax
        add     si, 2
        loop    .word
        POPF_I
        dec     di
        jnz     .sector_loop
        ATPD     STATUS                  ; the one deliberate 1F7h read
        in      al, dx
        or      bx, bx
        jnz     .mismatch
        xor     ah, ah
        jmp     .done
.mismatch:
        mov     ah, M3A_RSN_MISMATCH
        jmp     .fail
.badcount:
        mov     ah, M3A_RSN_BADCOUNT
.fail:
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        stc
        ret
.done:
        pop     di
        pop     si
        pop     dx
        pop     cx
        pop     bx
        clc
        ret
%endif
%endif ; ATLAS_M3B_WRITEPATH
