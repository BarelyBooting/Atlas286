; SPDX-License-Identifier: MIT
; hwchk.asm: M18 POST hardware checks (D238, the owner's AR-56 item 3, a feature-freeze exception; D239: one shared message format). Atlas's own code; described by
; behaviour only. hw_chk runs on a cold POST only (WARM_FLG = 0), after POST_END_MASKS and STI, so IRQ 0 is open. A check that fails prints
; "POST check: <name> failed, continuing" through post_say (its B3 row: checkpoint, serial POSTERR line, text) and POST carries on: none of them halts.
; Each has its own M18_NO_ switch (tools/m18_changes.json), which is also its RED (tests/test_m18_postchk.py):
; No check writes port 61h or touches counter 2 (D240 items 1 and 3): refresh and timer tick only READ 61h.
;   M18_NO_RFCHK    refresh: port 61h bit 4 (the refresh request toggle) changes within 512 reads of 61h (about 1 ms; it changes every 15 us)    D8h RFS-NO
;                   D243 item 1 (the owner's AR-61): was 4,096 reads (about 4 ms at 1 us a read, 10 ms on a 12 MHz 286); now about 1.3 ms there, 0.5 ms at the
;                   1 us I/O floor (30 toggles or more). BUG_M18_RF_LONG is the RED (65,536 reads)
;   M18_NO_TICKCHK  timer tick: 40:6Ch moves within 4 x 65,536 passes, each with a read of port 61h (an ISA cycle: at least about 260 ms on any CPU)  D9h TICKNO
;   M18_NO_PITCHK   timer 0: latched twice 1,024 port reads apart (0.95; 64 before), the counts must differ. Counter 1 is the refresh check; counter 2 drives only the
;                   speaker and is not checked at POST (D240 item 1, the owner's AR-58; E1DIAG's TC2 covers it on the bench)                 DAh PIT-C0
;   M18_NO_ROMCS    ROM checksum: the 65,536 bytes at F000:0000 sum to 0 (tools/build.py makes every image so)                            DCh ROM-CS
;   M18_NO_RTCRUN   RTC: register 0Ah bit 7 (update in progress, 244 us once a second) seen within 8 x 65,536 reads (over 1 s on any CPU) DEh RTC-ST
;                   D242 item 2 (the owner's AR-60): hw_chk only arms it (RTC_PEND = 1); the Del window reads 0Ah on every pass (rtc_poll, setup.asm), and
;                   rtc_fin, after the window (post.asm) or before Setup in an AUTO_SETUP build, runs the bounded wait only if the window did not see it
; The memory size check (M18_NO_CMSZ, DDh CMOSSZ) is cmos_szchk, called from cmos_post (cmos.asm) before cmos_measured rewrites 17h/18h.
%ifndef M18_NO_RFCHK
%define HWCHK_ON
%endif
%ifndef M18_NO_TICKCHK
%define HWCHK_ON
%endif
%ifndef M18_NO_PITCHK
%define HWCHK_ON
%endif
%ifndef M18_NO_ROMCS
%define HWCHK_ON
%endif
%ifndef M18_NO_RTCRUN
%define HWCHK_ON
%endif
%ifndef M18_NO_CMSZ
%define HWMSG_ON
%endif
%ifdef HWCHK_ON
%define HWMSG_ON
%endif

%ifdef HWMSG_ON
%ifndef M18_NO_FSER1            ; F-SER-1 (D293 item 2): COM1 gets the POSTERR line, then "POST check: <name> failed" as one line
hw_fail: push di                        ; SI = the check's name (its B3 table label): "POST check: <name> failed" (the caller ends the line). DI kept
        mov di, s_pchk
        call post_sayp                  ; B3: the row of that name, non-fatal: checkpoint, serial line, then "POST check: " and the name
        pop di
        mov si, s_pfail
        jmp puts
%else                           ; M18: the prefix went out before post_say's serial line, splitting the COM1 line in three
hw_fail: push si                        ; SI = the check's name (its B3 table label): "POST check: <name> failed" (the caller ends the line)
        mov si, s_pchk
        call puts
        pop si
        call post_say                   ; B3: the row of that name, non-fatal: checkpoint, serial line, the name
        mov si, s_pfail
        jmp puts
%endif
hw_failc: call hw_fail                  ; the same, then ", continuing" and the line end
        mov si, s_pcont
        jmp puts
s_pchk:  db 'POST check: ', 0
s_pfail: db ' failed', 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_pcont: db ', continuing', 13, 10, 0
%else
s_pcont: db ', carrying on', 13, 10, 0
%endif
%endif

%ifdef HWCHK_ON
hw_chk: pusha
        push ds
        PV cmp byte [WARM_FLG], 0
        je .cold
        jmp .x
.cold:  mov ax, 0x40
        mov ds, ax
%ifndef M18_NO_RFCHK
        in al, 0x61
        and al, 0x10
        mov ah, al
%ifdef BUG_M18_RF_LONG
        xor cx, cx              ; RED (D243): 65,536 reads
%else
        mov cx, 512             ; D243: about 1 ms
%endif
.rf:    in al, 0x61
        and al, 0x10
        cmp al, ah
        jne .rfok
        loop .rf
        mov si, s_rfno
        call hw_failc
.rfok:
%endif
%ifndef M18_NO_TICKCHK
        mov bx, [0x6C]
        mov dx, 4
        xor cx, cx
.tw:    in al, 0x61             ; an ISA cycle a pass: the bound is I/O time, not CPU speed
        cmp bx, [0x6C]
        jne .tok
        loop .tw
        dec dx
        jnz .tw
        mov si, s_tickno
        call hw_failc
.tok:
%endif
%ifndef M18_NO_PITCHK
        call .lat0              ; timer 0: latch, read, wait, latch, read
        mov bx, ax
        call .gap
        call .lat0
        cmp ax, bx
        jne .c0ok
        mov si, s_pit0no
        call hw_failc
.c0ok:
%endif
%ifndef M18_NO_ROMCS
        push ds
        mov ax, 0xF000
        mov ds, ax
        xor si, si
        xor cx, cx              ; 65,536 bytes
        xor ah, ah
        cld
.cs:    lodsb
        add ah, al
        loop .cs
        pop ds
        test ah, ah
        jz .csok
        mov si, s_romcs
        call hw_failc
.csok:
%endif
%ifndef M18_NO_RTCRUN
        PV mov byte [RTC_PEND], 1       ; D242: the RTC check is armed here and finished by the Del window (rtc_poll) or rtc_fin
%endif
.x:     pop ds
        popa
        ret
%ifndef M18_NO_PITCHK
.lat0:  mov al, 0x00            ; AX = counter 0's count, latched
        out 0x43, al
        in al, 0x40
        mov ah, al
        in al, 0x40
        xchg al, ah
        ret
.gap:   push cx                 ; 1,024 reads of port 61h, about 1 ms: mode 3 counts down by about 2,400, so the high byte moves too. A timer that
        push ax                 ; returns the high byte twice (seen on one PB686, 2026-12-29) still counts and is not reported
%ifdef M19_NO_PITGAP
        mov cx, 64              ; 0.94: about 64 us, about 150 counts: the high byte mostly stays
%else
        mov cx, 1024
%endif
.g:     in al, 0x61
        loop .g
        pop ax
        pop cx
        ret
%endif
%ifndef M18_NO_RFCHK
s_rfno:   db 'refresh', 0
%endif
%ifndef M18_NO_TICKCHK
s_tickno: db 'timer tick', 0
%endif
%ifndef M18_NO_PITCHK
s_pit0no: db 'timer 0', 0
%endif
%ifndef M18_NO_ROMCS
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_romcs:  db 'ROM checksum', 0
%else
s_romcs:  db 'BIOS image checksum', 0
%endif
%endif
%ifndef M18_NO_RTCRUN
s_rtcst:  db 'RTC', 0
%endif
%endif

%ifndef M18_NO_RTCRUN
rtc_poll:                       ; D242: one read of register 0Ah while the check is armed; bit 7 seen: RTC_PEND = 0. AL clobbered, flags too
        PV cmp byte [RTC_PEND], 0
        je .x
        call rtc_rd
        jz .x
        PV mov byte [RTC_PEND], 0
.x:     ret
rtc_rd: mov al, 0x8A            ; register 0Ah, NMI kept masked (POST runs with it masked); NZ = update in progress
%ifndef M19_NO_CMOSIF
        pushf                   ; issue 12: as cmos_rd
        cli
%endif
        out 0x70, al
        in al, 0x71
%ifndef M19_NO_CMOSIF
        POPF_I
%endif
        test al, 0x80
        ret
rtc_fin:                        ; D242: the check's end, before the boot hand-off. Still armed (the window did not see bit 7, or there was no window):
        pusha                   ; the bounded wait of D238, 8 x 65,536 reads, then the warning
        push ds
        PV cmp byte [RTC_PEND], 0
        je .x
        mov ax, 0x40
        mov ds, ax
        mov dx, 8
        xor cx, cx
.rt:    call rtc_rd
        jnz .ok
        loop .rt
        dec dx
        jnz .rt
        mov si, s_rtcst
        call hw_failc
.ok:    PV mov byte [RTC_PEND], 0
.x:     pop ds
        popa
        ret
%endif

%ifndef M18_NO_CMSZ
cmos_szchk:                     ; ES = 0: the extended size the last boot stored (shadow 17h/18h, as cmos_load read it) against the value cmos_measured is about
        pusha                   ; to write (30h/31h, the probe and RAM test's count; 0 when unset). Different: "POST check: memory size failed (CMOS n KB,
        mov ax, [es:SHB + 0x30] ; found m KB), continuing", then POST goes on and writes the new value as before. Read only: no CMOS byte is written here
        cmp ax, 0x3C00          ; (D38/C22 ownership unchanged). Base memory is not compared: POST writes what it sized (15h/16h:
        jbe .a                  ; the installed size, 640 on a full board)
        xor ax, ax
.a:     mov dx, [es:SHB + 0x17]
        test dx, dx             ; 0 stored: this CMOS never recorded a size (fresh defaults, another BIOS's blank): not a change
        jz .x
        cmp ax, dx
        je .x
        push ax                 ; the size found
        mov si, s_cmsz
        call hw_fail            ; "POST check: memory size failed" through post_say (B3 row CMOSSZ)
        mov ax, dx
        mov si, s_cmsz2
        call .pn                ; " (CMOS n"
        pop ax
        mov si, s_cmsz3
        call .pn                ; " KB, found m"
        mov si, s_cmsz4
        call puts               ; " KB), continuing"
.x:     popa
        ret
.pn:    push ax                 ; the text at SI, then AX in decimal
        call puts
        pop ax
        jmp print_dec
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_cmsz:  db 'memory size', 0
%else
s_cmsz:  db 'extended RAM count', 0
%endif
s_cmsz2: db ' (CMOS ', 0
s_cmsz3: db ' KB, found ', 0
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-96 D281): the M18 text
s_cmsz4: db ' KB), continuing', 13, 10, 0
%else
s_cmsz4: db ' KB), carrying on', 13, 10, 0
%endif
%endif
