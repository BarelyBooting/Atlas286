; SPDX-License-Identifier: MIT
; 0.95: wait for a disk that is still spinning up. POST only. In the gap at E831 (D434, src/core/entries.asm), on a shadow board after int13.asm; -DM19_NO_SPINUP takes it out.
;
; A drive can read status 00h, or DRDY clear with BSY and ERR clear, for many seconds after power-on while its task file shows the ATA signature (1F2h = 01h,
; 1F3h = 01h, 1F4h = 1F5h = 00h). A 1991 WD drive did, and "Hard disk 0: none" was the result: status 00h was taken for "no drive" before any command. Such a
; unit is now waited for, on the one probe budget (hd_bwait), until DRDY or ERR. No wait for: an empty channel (hd_chreset), a packet device (signature 14h
; EBh), a drive that is ready, and a unit whose partner on the channel is ready. The last rule is for a unit that is not there: the other drive answers for it
; with status 00h and may show the same registers (a drive alone on its cable does, ATA "single device configurations"; a slave without a master too).
; WHAT STAYS AMBIGUOUS, and is a known limitation (docs/KNOWN-LIMITATIONS.md): the registers cannot tell a missing drive from a second one that is slower to
; spin up. With two slow drives the one that is ready second may be taken as absent at a cold start; a restart, with both spinning, finds it.
;
; hd_first: what hd_unit calls in place of m3a_ata_present, with the same answer (CF set = no drive). A 00h is waited out first. Clobbers AX.
hd_first:
        call m3a_ata_present    ; selects the unit
        jnc .st
        neg al                  ; CF clear only for 00h: FFh and 7Fh are nothing there
        jc .r
        call hd_bwait           ; BSY is clear: hd_spin holds it while the drive spins up. (A unit that turns BSY and stays so passes the test below and times out in hd_unit)
        call m3a_ata_present
        jc .r
.st:    call hd_float
        clc
        jnz .r
        stc
.r:     ret

; hd_float: ZF set = status AL says that nothing drives the bus for this unit, and its partner is ready: this unit is not there. Clobbers AX.
; Beside one WD WDAC280 alone (PB686, traced 2026-12-30) the missing slave read FDh, CDh, DDh, EDh and FFh, by the code that did the reading: BSY, DRQ and
; ERR all set. Taken for a busy drive, that cost every start the whole budget, 20 s, and "IDE slave: no answer (timed out)". A drive that is busy
; after a reset has no error and no data to give. The partner's test keeps a drive alone in this state waited for.
hd_float:
%ifdef BUG_SPIN_NOFLOAT         ; RED fixture: the values above are a busy drive
        or al, 1
        ret
%endif
        call hd_undrv
        je hd_oth
        ret
; hd_undrv: the same without the partner, for atapi_init: by then a unit that is there has left BSY (hd_unit waited for it) or timed out.
hd_undrv:
        and al, M3A_ST_BSY | M3A_ST_DRQ | M3A_ST_ERR
        cmp al, M3A_ST_BSY | M3A_ST_DRQ | M3A_ST_ERR
        ret

; hd_spin: from hd_bwait, AL = a status with BSY clear. CF set = this unit is still spinning up, hd_bwait goes on. Keeps BX (0 when the budget is spent here),
; CX (cut to 256, see below), DX, SI, DI. DS = 40h.
hd_spin:
        test al, M3A_ST_DRDY | M3A_ST_ERR
        jnz .r                  ; ready, or it has something to say (CF clear, as from every TEST and XOR below)
        push dx
%ifndef BUG_SPIN_NOSIG          ; RED fixture: any unit that is not ready is waited for, a packet device included
        ATP SECCNT
        in al, dx
        mov ah, al
        inc dx
        in al, dx
        xor ax, 0x0101
        jnz .no
        inc dx
        in al, dx
        mov ah, al
        inc dx
        in al, dx
        or al, ah
        jnz .no
%endif
%ifndef BUG_SPIN_NOOTHER        ; RED fixture: the partner is not looked at, so a missing unit is waited for as long as the budget lasts
        call hd_oth
        jz .no                  ; ready: this one is not coming
%endif
        mov cx, 256             ; a turn here is long, so the pass is shortened: the pass count stays a bound if the PIT stands still (16384 x 256 turns)
%ifndef BUG_SPIN_NOBUDGET       ; RED fixture: the wait never charges the budget
        call m3a_pit_charge     ; CF set = the time is up
        cmc
        jc .no                  ; time left: CF set, wait on
        xor bx, bx              ; spent: hd_bwait stores it, and CF is clear
%else
        stc
%endif
.no:    pop dx
.r:     ret

; hd_oth: ZF set (CF clear) = the partner of this unit is a ready drive. This unit is selected again. Clobbers AX.
hd_oth:
        call .sel               ; select the partner, AL = its status
        push ax
        call .sel               ; and this unit again
        pop ax
%ifdef BUG_SPIN_ERRBUSY         ; RED fixture: a partner whose last command failed (status 51h) is not taken for ready
        and al, 0xE9
%else
        and al, 0xE8            ; BSY, DRDY, DF, DRQ. Not ERR: a ready drive whose last command failed (a refused IDENTIFY, a read past the end) reads 51h
%endif
        xor al, M3A_ST_DRDY     ; ZF set = ready
        ret
.sel:   PV xor byte [HD_CUR], 1
        jmp m3a_ata_present     ; keeps DX
