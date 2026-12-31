; SPDX-License-Identifier: MIT
; 0.95: the real-time clock alarm (INT 1Ah AH=06h/07h, the INT 4Ah call). One declared block, FF57h up to and including FFD8h (src/core/entries.asm);
; from the public AT contract and the MC146818 data sheet.
alarm_1a:                       ; from int1a: AH = 06h or 07h, IF = 1. Returns to the INT 1Ah caller
        pusha
        cli
        mov al, 0x0B
        call cmos_rd
        mov bl, al              ; BL = status B
        shr ah, 1               ; 06h: CF = 0, 07h: CF = 1 (popa puts AH back)
        jc .aoff
%ifdef BUG_ALARM_TWICE          ; RED fixture: a second AH=06h is taken and changes the alarm
        test al, 0x80
%elifdef BUG_ALARM_HELD         ; RED fixture: a held clock is not looked at
        test al, 0x20
%else
        test al, 0xA0           ; SET (the clock is held) or AIE (an alarm is on already)
%endif
        jnz .abad
%ifndef BUG_ALARM_NODIV         ; RED fixture: a stopped divider is not looked at
        mov al, 0x0A
        call cmos_rd
        and al, 0x70            ; DV2-0: 010 is the running 32.768 kHz clock; 11x holds the divider in reset (MC146818 data sheet)
        cmp al, 0x20
        jne .abad
%endif
        call rtc_uip
%ifndef BUG_ALARM_NOUIP         ; RED fixture: an update that never ends is not an error
        jnz .abad               ; the update never ended
%endif
        mov ah, dh              ; the alarm registers take the caller's bytes as they are, as the time registers of a BCD, 24 h clock hold them
        mov al, 1
        call cmos_wr_rt
        mov ah, cl
        mov al, 3
        call cmos_wr_rt
        mov ah, ch
        mov al, 5
        call cmos_wr_rt
%ifndef BUG_ALARM_STALE         ; RED fixture: an alarm flag left over from before goes off at once
        mov al, 0x0C
        call cmos_rd            ; the alarm flag sets whether or not it is enabled: a stale one must not fire
%endif
        or bl, 0x20
%ifndef BUG_ALARM_NOUNMASK      ; RED fixture: IRQ 8 and the cascade stay as they were
        call irq8_open
%endif
%ifndef BUG_ALARM_NORECORD      ; RED fixture: a running wait's end masks IRQ 8 again
        push ds                 ; a wait that is running must not put the old masks back when it ends
        PDS
        mov word [RTC_SV8], 0
        pop ds
%endif
        jmp short .awb
.aoff:  and bl, 0xDF
.awb:   mov ah, bl
        mov al, 0x0B
        call cmos_wr_rt         ; CF = 0 (its OR), NMI back
        popa
.ret:   sti                     ; 06h/07h ran with interrupts off; RETF 2 keeps the flags as they are here
        retf 2
.abad:  popa
        stc
        jmp short .ret
irq8_open:                      ; unmask the cascade (IRQ 2) and IRQ 8, nothing else; rtc_arm and INT 1Ah AH=06h. Clobbers AL
        in al, 0x21
        and al, 0xFB
        out 0x21, al
        in al, 0xA1
        and al, 0xFE
        out 0xA1, al
        ret
alarm_hook:                     ; from int70, after both EOIs, when register C held AF. Clobbers AX
%ifndef BUG_ALARM_NOAIE          ; RED fixture: the flag alone calls INT 4Ah
        mov al, 0x0B
        call cmos_rd
        test al, 0x20           ; AIE as well
        jz .x
%endif
%ifndef BUG_ALARM_NOSAVE        ; RED fixture: a hook's registers reach the interrupted program
        pusha
%endif
        sti                     ; both controllers have their EOI
        int 0x4A                ; the user's alarm routine (the default is an IRET)
%ifndef BUG_ALARM_NOSAVE
        popa
%endif
.x:     ret
