; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M8 (D14, D15): ATAPI on the primary IDE channel, master and slave. Own code.
; Packet commands, PIO only, 12-byte packets, byte-count driven data phases. Serves CD-ROM (El Torito boot,
; eltorito.inc) and Zip-class removable disks (usable as a BIOS fixed disk, 512-byte sectors).
; Reuses the carried m3a_ata_wait / m3a_ata_settle (ALT STATUS polls, two independent bounds).
; Data moves with `rep insw` / `rep outsw` (186+; the target is a 286), as in ata.inc: at most 256 words (512 bytes) with interrupts off, a longer
; DRQ block in several bursts. Words that are discarded or zero-filled, and the last odd byte, go one at a time.
; Every DRQ phase (the packet, each data block, the completion) reads Status (1F7h) once before Alternate Status is polled: an old drive holds its
; next phase until that read. M19_NO_ATPSTR: the word-at-a-time loops. M19_NO_ATP1F7: no such read (the end of a successful command only).
; M19_NO_ATPPACK (size only, pays for both): one select routine and shared exit paths.
;
; BDA scratch used (segment 40h; BDA 00-FFh is zeroed at POST):
; AT_CUR, AT_SHIFT, ZIP_*, AT_T0/1, EM_*, AT_CHG: private bytes, src/core/priv.inc (M9d)
; HD_PRES (private block, priv.inc: the number of ATA hard disks exposed as fixed disks, 0-2); 40:75 is the COUNT of fixed disks, HD + Zip

%ifdef BUG_M17_BOUNDED_TINY
ATP_PHASES equ 4                ; RED fixture: a phase bound far too small, a long READ fails
%else
ATP_PHASES equ 4096             ; M17 B1-11: DRQ phases one packet command may go through. A READ(10) of 32 sectors is 2 to 32 (the chunk limit of the callers), so this is over 100 times the work
%endif                          ; a real command needs, and a device that never ends its data phase costs about 4096 x 25 reads
%macro PKT 6                    ; push a 12-byte packet (words w0..w5) on the stack; SI = SP is the caller's job
        push word %6
        push word %5
        push word %4
        push word %3
        push word %2
        push word %1
%endmacro

%macro ATP_SEL 0                ; select ATAPI device AL (0/1) and let the status settle. Clobbers AL, DX
%ifndef M19_NO_ATPPACK
        call atp_sel
%else
        shl al, 4
        or al, 0xA0
        mov dx, M3A_ATA_DRVHEAD
        out dx, al
        call m3a_ata_settle
%endif
%endmacro

%macro ATP_ACK 1                ; after a command byte, or before the wait for the next phase. %1 = the site's RED switch. Clobbers AL, DX
%ifdef M19_NO_ATP1F7
        call m3a_ata_settle
%elifdef %1
        call m3a_ata_settle
%else
        call atp_ack
%endif
%endmacro

%ifndef M19_NO_ATP1F7
atp_ack:                        ; settle, read Status (1F7h) once, settle again before anyone polls
        call m3a_ata_settle
        mov dx, M3A_ATA_STATUS
%ifndef BUG_ATP_NOACK
        in al, dx
%endif
        jmp m3a_ata_settle
%endif

%ifndef M19_NO_ATPPACK
atp_sel:
        shl al, 4
        or al, 0xA0
atp_selb:                       ; AL = the drive/head register value
        mov dx, M3A_ATA_DRVHEAD
        out dx, al
        jmp m3a_ata_settle
%endif

%ifndef M19_NO_ATPSTR
; atp_burst: the next burst of a data phase: as many whole words as CX bytes hold, at most 256 (one 512-byte burst, interrupts off) and at most
; the BP words the device still offers or wants. out CX = the words (0 when CX < 2), AX = the bytes left after them; BP reduced.
atp_burst:
        mov ax, cx
        shr ax, 1
%ifdef BUG_ATP_OVER
        inc ax                          ; RED fixture: one word more than the caller's bytes hold
%endif
%ifndef BUG_ATP_BURST
        or ah, ah
        jz .le
        mov ax, 256
.le:
%endif
%ifndef BUG_ATP_PHASE                   ; RED fixture: the DRQ block's word count does not limit a burst
        cmp ax, bp
        jb .n
        mov ax, bp
%endif
.n:     sub bp, ax
        sub cx, ax
        sub cx, ax
        xchg ax, cx
        ret
%endif

; ---------------------------------------------------------------------------------------------------------------
; atapi_cmd: run one packet command.
;   in   DL = device (0/1), DH = bytes to discard first, in units of 512 (0..3), SS:SI = 12-byte packet,
;        ES:DI = buffer, CX = bytes to STORE (device to host) or to SEND (host to device, direction taken from
;        the device's interrupt-reason register); the rest of a longer data phase is discarded / zero-filled.
;   out  CF clear: done. CF set: AH = 80h (timeout; the device was soft-reset) or 20h (CHECK CONDITION),
;        AL = sense key from the Error register (CHECK CONDITION only).
;        Preserves BX, CX, DX, SI, DI, BP, DS, ES.
; ---------------------------------------------------------------------------------------------------------------
atapi_cmd:
        push bx
        push cx
        push dx
        push si
        push di
        push bp
        mov bl, dh
        mov al, dl
        ATP_SEL
        xor ah, ah
        call m3a_ata_wait               ; BSY clear (a stale ERR is the previous command's)
        jnc .sel
        cmp ah, M3A_RSN_ERR
        jne .fail
.sel:   mov dx, M3A_ATA_ERROR           ; features = 0: PIO
        xor al, al
        out dx, al
        mov dx, 0x1F4                   ; byte count limit FFFEh
        mov al, 0xFE
        out dx, al
        inc dx
        mov al, 0xFF
        out dx, al
        mov dx, M3A_ATA_CMD
        mov al, 0xA0                    ; PACKET
        out dx, al
        ATP_ACK BUG_ATP_NOACK_PK
        mov ah, M3A_ST_DRQ
        call m3a_ata_wait
        jc .fail
        push cx
        push ds
        push ss
        pop ds
        mov cx, 6
        mov dx, M3A_ATA_DATA
        cld
%ifndef M19_NO_ATPSTR
        rep outsw                       ; DS:SI = the packet on the stack
%else
.pk:    lodsw
        out dx, ax
        loop .pk
%endif
        pop ds
        pop cx
%ifndef M19_NO_ATPPACK
        mov ah, bl                      ; words to discard = BL * 256
        mov al, 0
%else
        mov al, bl                      ; words to discard = BL * 256
        xor ah, ah
        xchg al, ah
%endif
        mov si, ax
%ifndef M17_NO_BOUNDED
        mov bx, ATP_PHASES              ; M17 B1-11: BX = DRQ phases left (BL was the discard count, consumed above)
%endif
.phase:
%ifndef M17_NO_BOUNDED
        dec bx
        jz .pto                         ; a device that keeps asking for data phases: a timeout like any other, the device is reset
%endif
        ATP_ACK BUG_ATP_NOACK_PH
        xor ah, ah
        call m3a_ata_wait               ; BSY clear; ERR -> fail
        jc .fail
        test al, M3A_ST_DRQ
        jz .done
        mov dx, 0x1F5                   ; byte count of this DRQ block
        in al, dx
        mov ah, al
        dec dx
        in al, dx
        inc ax
        shr ax, 1
        mov bp, ax                      ; words
        mov dx, M3A_ATA_SECCNT
        in al, dx
        test al, 2                      ; IO = 1: device to host
        mov dx, M3A_ATA_DATA
        jz .wr
%ifndef M19_NO_ATPSTR
.rd:    test bp, bp
        jz .phase
        test si, si
        jnz .drop
        cmp cx, 2
        jb .one
        call atp_burst
        pushf
        cli
        rep insw                        ; ES:DI = the buffer (cld above)
%ifndef BUG_ATP_IFOFF
        POPF_I
%else
        add sp, 2                       ; RED fixture: the caller's interrupt flag is not given back
%endif
        xchg cx, ax                     ; CX = bytes left
        jmp .rd
.drop:  dec si                          ; a word in front of the wanted bytes
        in ax, dx
        dec bp
        jmp .rd
.one:   in ax, dx                       ; 0 or 1 bytes left: the device's excess is read away
        dec bp
%ifndef BUG_ATP_ODD
        jcxz .rd
        stosb
        dec cx
%endif
        jmp .rd
.wr:    test bp, bp
        jz .phase
        cmp cx, 2
        jb .wz
        call atp_burst
        xchg si, di                     ; SI = the buffer for the burst; the discard count waits in DI
        pushf
        cli
        push ds
        push es
        pop ds                          ; DS is the caller's buffer segment for exactly this burst
        rep outsw                       ; gate: ds-is-caller-buffer
        pop ds
        POPF_I
        xchg si, di
        xchg cx, ax
        jmp .wr
.wz:    xor ax, ax                      ; past the caller's bytes: zero-filled
        out dx, ax
        dec bp
        jmp .wr
%else
.rd:    test bp, bp
        jz .phase
        in ax, dx
        dec bp
        test si, si
        jz .st
        dec si
        jmp .rd
.st:    cmp cx, 2
        jb .one
        stosw
        sub cx, 2
        jmp .rd
.one:   jcxz .rd
        stosb
        dec cx
        jmp .rd
.wr:    test bp, bp
        jz .phase
        xor ax, ax
        cmp cx, 2
        jb .wz
        mov ax, [es:di]
        add di, 2
        sub cx, 2
.wz:    out dx, ax
        dec bp
        jmp .wr
%endif
.done:
%ifdef M19_NO_ATP1F7
        mov dx, M3A_ATA_STATUS          ; the end-of-command read that clears the interrupt
        in al, dx
%endif
%ifndef M19_NO_ATPPACK
        cbw                             ; AH = 0: AL is a status with BSY (bit 7) clear
        jmp short .out
%else
        call atapi_unsel
        pop bp
        pop di
        pop si
        pop dx
        pop cx
        pop bx
        xor ah, ah
        clc
        ret
%endif
%ifndef M17_NO_BOUNDED
.pto:   mov ah, M3A_RSN_TIMEOUT
%endif
.fail:  cmp ah, M3A_RSN_ERR
        jne .nerr
        shr al, 4                       ; sense key
        mov ah, 0x20
        jmp .out
.nerr:  mov bp, sp
        mov dl, [bp + 6]                ; the caller's DL, saved above
        call atapi_reset
        mov ax, 0x8000
.out:   call atapi_unsel
        pop bp
        pop di
        pop si
        pop dx
        pop cx
        pop bx
%ifndef M19_NO_ATPPACK
        cmp ah, 1                       ; CF set exactly when AH = 0 ...
        cmc                             ; ... so CF clear = done, CF set = AH holds the reason
%else
        stc
%endif
        ret

; atapi_unsel: leave the channel with the MASTER selected, as the ATA hard-disk path expects (its float test reads the
; selected device's status BEFORE it selects anything: a left-over absent slave would read as "no drive"). Preserves all.
atapi_unsel:
%ifndef BUG_NOUNSEL
        push ax
        push dx
%ifndef M19_NO_ATP1F7
        mov dx, M3A_ATA_STATUS          ; the end-of-command read that clears the interrupt, after a failed command too
        in al, dx
%endif
%ifdef M19_NO_ATPPACK
        mov dx, M3A_ATA_DRVHEAD
%endif
        mov al, HD_SELM                 ; M14 A15: A0h (the master without bit 6), unless M14_NO_A15
%ifndef M19_NO_ATPPACK
        call atp_selb
%else
        out dx, al
        call m3a_ata_settle
%endif
        pop dx
        pop ax
%endif
        ret

; atapi_reset: ATAPI soft reset (08h) of device DL; waits (bounded) for BSY to clear. Preserves all.
atapi_reset:
        push ax
        push dx
        mov al, dl
        ATP_SEL
        mov dx, M3A_ATA_CMD
        mov al, 0x08
        out dx, al
        call m3a_ata_settle
        xor ah, ah
        call m3a_ata_wait
        pop dx
        pop ax
        ret

; atp_delay: about a quarter of a second, ticks if they run, with a hard iteration bound if they do not.
atp_delay:
        push ax
        push cx
        push dx
        push ds
        mov ax, 0x40
        mov ds, ax
        mov dx, [0x6C]
        mov cx, 0xFFFF
.l:     mov ax, [0x6C]
        sub ax, dx
        cmp ax, 4
        jae .e
        loop .l
.e:     pop ds
        pop dx
        pop cx
        pop ax
        ret

; atapi_ready: wait for the medium of device DL to be usable. TEST UNIT READY, and on CHECK CONDITION REQUEST SENSE:
;   UNIT ATTENTION: note the media change (AT_CHG) and retry; NOT READY / becoming ready: wait and retry (about 10 s);
;   NOT READY / medium not present: fail at once.
;   out  CF clear = ready. CF set: AH = 31h no medium, AAh not ready, 80h timeout, 20h other.
;   Preserves everything but AX.
atapi_ready:
        push bx
        push cx
        push si
        push di
        push bp
        push es
        mov bp, sp
        mov bx, 48
.try:   xor ax, ax
        push ax
        push ax
        push ax
        push ax
        push ax
        push ax
        mov si, sp
        xor cx, cx
        xor dh, dh
        call atapi_cmd
        mov sp, bp
        jnc .ok
        cmp ah, 0x80
        je .bad
        sub sp, 18
        mov di, sp
        push ss
        pop es
        PKT 0x0003, 0, 0x0012, 0, 0, 0
        mov si, sp
        mov cx, 18
        xor dh, dh
        call atapi_cmd
        mov sp, di                      ; drop the packet, keep the sense buffer (an IRQ must not land on it)
        mov al, 0x02                    ; request sense itself failed: treat as not ready
        mov ah, 0x04
        jc .sense
        mov al, [es:di + 2]
        and al, 0x0F
        mov ah, [es:di + 12]
.sense: mov sp, bp
        cmp al, 6
        je .ua
        cmp al, 2
        jne .nr
        cmp ah, 0x3A
        je .nomed
        call atp_delay
        jmp .again
.ua:    push ds
        mov cx, 0x40
        mov ds, cx
        mov cl, dl
        mov ch, 1
        shl ch, cl
        PV or [AT_CHG], ch
        PV mov word [ZIP_TOT], 0      ; a changed medium: the Zip capacity cache is stale
        PV mov word [ZIP_TOT + 2], 0
        pop ds
.again: dec bx
        jnz .try
.nr:    mov ah, 0xAA
        jmp .bad
.nomed: mov ah, 0x31
.bad:   stc
        jmp .no
.ok:    xor ah, ah
        clc
.no:    mov sp, bp
        pop es
        pop bp
        pop di
        pop si
        pop cx
        pop bx
        ret

; atapi_cap: READ CAPACITY of device DL. out CF clear: SI:AX = number of blocks, CX = block size (low word).
atapi_cap:
        push bp
        push di
        push es
        mov bp, sp
        sub sp, 8
        mov di, sp
        push ss
        pop es
        PKT 0x0025, 0, 0, 0, 0, 0
        mov si, sp
        mov cx, 8
        xor dh, dh
        call atapi_cmd
        jc .x
        mov ax, [es:di]                 ; last LBA, big endian: bytes 0,1 = high word, 2,3 = low word
        xchg al, ah
        mov si, ax
        mov ax, [es:di + 2]
        xchg al, ah
        mov cx, [es:di + 6]
        xchg cl, ch
        add ax, 1
        adc si, 0
        clc
.x:     mov sp, bp
        pop es
        pop di
        pop bp
        ret

; atapi_eject: START STOP UNIT, LoEj = 1, Start = 0, on device DL.
atapi_eject:
        push bp
        mov bp, sp
        PKT 0x001B, 0, 0x0002, 0, 0, 0
        mov si, sp
        xor cx, cx
        xor dh, dh
        call atapi_cmd
        mov sp, bp
        pop bp
        ret

; blk_xfer: sector transfer on an ATAPI device in chunks of at most 16 KB.
;   in   DL = device, AL = mode (bit 0 write, bit 1 verify = read and discard, bit 2 PARTIAL: one 512-byte quarter
;        of one 2048-byte sector, quarter number in DH), AH = sector size shift (0 = 512, 2 = 2048),
;        SI:DI = LBA, CX = sector count, ES:BX = buffer (renormalised per chunk)
;   out  CF as atapi_cmd (AH/AL likewise); CX = the sectors not done (M14 A16). Clobbers AX, BX, DX, SI, DI, ES. BP preserved.
blk_xfer:
        push bp
        mov bp, sp
        sub sp, 14
        mov [bp - 2], bx
        mov [bp - 4], cx
        mov [bp - 6], dx                ; [bp-6] DL device, [bp-5] DH quarter
        mov [bp - 8], si
        mov [bp - 10], di
        mov [bp - 12], ax               ; [bp-12] mode, [bp-11] shift
%ifndef M19_NO_HMA
        test byte [bp - 12], 2          ; verify: nothing is stored
        jnz .bc
        mov cl, [bp - 11]               ; rc1 R-1: the whole buffer (count << shift 512-byte units, an upper bound for a partial read) is checked before any
        mov ax, [bp - 4]                ; command: AH=09h, CF, nothing written, CX = all the sectors not done
        shl ax, cl
        mov cx, ax
        call bufchk
        jnc .bc
        mov ah, 0x09
        stc
        jmp .x
.bc:
%endif
.chunk: mov cx, [bp - 4]
        test cx, cx
        jnz .go0
        jmp .ok
.go0:
        mov cl, [bp - 11]
        mov ax, 32
        shr ax, cl                      ; chunk limit in sectors
        mov cx, [bp - 4]
        cmp cx, ax
        jb .n1
        mov cx, ax
.n1:    mov [bp - 14], cx               ; n
        mov bx, [bp - 2]                ; renormalise ES:BX
        mov ax, bx
        shr ax, 4
        mov dx, es
        add dx, ax
%ifndef M19_NO_HMA
        jnc .nrm                        ; rc1 R-1: ES + BX>>4 passes FFFFh: the chunk lies at or above 100000h (HMA buffer, A20 open), no segment names it.
        inc dx                          ; The entry check (bufchk) has shown the request ends at or below 10FFF0h, so ES := FFFFh, BX := linear - FFFF0h
        shl dx, 4                       ; = (ES + BX>>4 - 0FFFFh) * 16 + BX mod 16
        and bx, 15
        or bx, dx
        mov dx, 0xFFFF
        mov es, dx
        jmp short .kp
.nrm:
%endif
        mov es, dx
        and bx, 15
.kp:
        mov [bp - 2], bx
        mov ax, cx                      ; bytes = n << (9 + shift)
        mov cl, [bp - 11]
        add cl, 9
        shl ax, cl
        mov dh, 0
        test byte [bp - 12], 4          ; partial: 512 bytes of quarter DH
        jz .nopart
        mov ax, 512
%ifndef BUG_NOSKIP
        mov dh, [bp - 5]
%endif
.nopart: test byte [bp - 12], 2         ; verify: store nothing
        jz .st
        xor ax, ax
.st:    push ax                         ; CX for atapi_cmd, via the stack
        mov ax, 0x0028                  ; packet: opcode, LBA (big endian), count
        test byte [bp - 12], 1
        jz .op
        mov al, 0x2A
.op:    mov si, [bp - 14]
        push word 0                     ; w5
        push si                         ; w4 = count (n <= 32)
        push word 0                     ; w3
        mov cx, [bp - 10]
        xchg cl, ch
        push cx                         ; w2 = LBA low word, byte-swapped
        mov cx, [bp - 8]
        xchg cl, ch
        push cx                         ; w1 = LBA high word, byte-swapped
        push ax                         ; w0
        mov si, sp
        mov di, bx
        mov dl, [bp - 6]
        mov cx, [bp - 16]               ; the pushed byte count (SS, not DS)
        call atapi_cmd
        lea sp, [bp - 14]
        jc .x
        mov ax, [bp - 14]               ; n
        add [bp - 10], ax               ; LBA += n
        adc word [bp - 8], 0
        sub [bp - 4], ax
        mov cl, [bp - 11]
        add cl, 9
        shl ax, cl
        add [bp - 2], ax                ; buffer += bytes
        jmp .chunk
.ok:    xor ax, ax
        clc
.x:     mov cx, [bp - 4]                ; M14 A16: CX = the sectors not done (0 on success; a failed chunk counts as not done)
        mov sp, bp
        pop bp
        ret

; atp_cls: classify the INT 13h drive number in the frame ([bp+10]): E0h = first CD-ROM, else the first Zip-class device.
;   out  AT_CUR, AT_SHIFT set; CF set if there is no such device. DS = 40h.
atp_cls:
        mov al, 2
        xor ah, ah
        cmp byte [bp + 10], 0xE0
        jne .z
        mov al, 1
        mov ah, 2
.z:     PV mov [AT_SHIFT], ah
        PV cmp [AT_T0], al
        jne .t1
        PV mov byte [AT_CUR], 0
        clc
        ret
.t1:    PV cmp [AT_T1], al
        jne .no
        PV mov byte [AT_CUR], 1
        clc
        ret
.no:    stc
        ret

atp_ready:                              ; DL := current device, atapi_ready
        PV mov dl, [AT_CUR]
        jmp atapi_ready

; atp_prep (Zip): ready, and the capacity cache valid. CF set + AH on failure.
atp_prep:
        call atp_ready
        jc .r
        PV mov ax, [ZIP_TOT]
        PV or ax, [ZIP_TOT + 2]
        jnz .ok
.cap:   call atapi_cap
        jc .r
        PV mov [ZIP_TOT], ax
        PV mov [ZIP_TOT + 2], si
        shr ax, 11
        mov cx, si
        shl cx, 5
        or ax, cx
        cmp ax, 1024
        jbe .c
        mov ax, 1024
.c:     PV mov [ZIP_CYL], ax
.ok:    clc
.r:     ret

; atp_reset: INT 13h AH=00h / 0Dh on the ATAPI device AT_CUR: ATAPI DEVICE RESET (08h) of that device only, then BSY must clear (bounded) and the packet signature
; 14h/EBh must read again. CF + AH=05h (reset failed) otherwise. The device reports UNIT ATTENTION afterwards; atapi_ready absorbs that. Clobbers AX, DX.
atp_reset:
        PV mov al, [AT_CUR]
        ATP_SEL
        mov dx, M3A_ATA_CMD
        mov al, 0x08
        out dx, al
        call m3a_ata_settle
        xor ah, ah
        call m3a_ata_wait
        jnc .sg
        cmp ah, M3A_RSN_ERR     ; (a stale ERR is not a failure to come back)
        jne .f
.sg:    call atp_sig
%ifndef M19_NO_ATPPACK
        je atp_diag.ok
%else
        jne .f
        call atapi_unsel
        xor ah, ah
        clc
        ret
%endif
.f:
%ifdef M19_NO_ATPPACK
        call atapi_unsel
%endif
        mov ah, 0x05
%ifndef M19_NO_ATPPACK
        jmp short atp_diag.end
%else
        stc
        ret
%endif

; atp_sig: ZF set when the selected device shows the ATAPI signature 14h/EBh (byte count registers). Clobbers AX, DX.
atp_sig:
        mov dx, 0x1F4
        in al, dx
        mov ah, al
        inc dx
        in al, dx
        cmp ax, 0x14EB
        ret

; atp_diag: INT 13h AH=14h on the ATAPI device AT_CUR: select it, EXECUTE DEVICE DIAGNOSTIC (hd_edd: BSY wait, command, Error register = 01h), and the packet signature must
; still read 14h/EBh. CF + AH=20h (generic controller failure) otherwise. Clobbers AX, DX.
atp_diag:
        PV mov al, [AT_CUR]
        ATP_SEL
        call hd_edd
        jc .f
        call atp_sig
        jne .f
%ifdef HD_MUL
        call hd_multch          ; 0.96: a hard disk on this channel ran the diagnostic too
%endif
%ifdef SET97_ON
        call hd_wcch
%endif
%ifndef M19_NO_ATPPACK
.ok:    xor ah, ah
        jmp short .end
%else
        call atapi_unsel
        xor ah, ah
        clc
        ret
%endif
.f:
%ifdef M19_NO_ATPPACK
        call atapi_unsel
%endif
        mov ah, 0x20
%ifndef M19_NO_ATPPACK
.end:   call atapi_unsel
        cmp ah, 1                       ; CF set exactly when AH = 0 ...
        cmc                             ; ... so CF clear = done, CF set = AH holds the reason
        ret
%else
        stc
        ret
%endif

; INT 13h for an ATAPI drive: entered by JMP from int13 .hd with the frame set up and DS = 40h; ends in int13.ok/fail/out.
atp13:
%ifndef M19_NO_ENTRYSEG
        mov es, [bp+16]         ; int13.hd came here with ES on the private block
%endif
        call atp_cls
        jc int13.bad
        mov al, [bp + 15]
        or al, al
        jz .rst
        cmp al, 1
        je int13.getst
        cmp al, 0x10
        je .rdy
%ifdef BUG_ATP_STUB
        cmp al, 0x0C            ; RED (D60 Q2): the pre-D60 stub success
        je int13.ok
        cmp al, 0x0D
        je int13.ok
        cmp al, 0x11
        je int13.ok
        cmp al, 0x14
        je int13.ok
%else
        cmp al, 0x0D
        je .rst                 ; D60 Q2: AH=00h/0Dh = reset of THIS device (see docs/M12-storage2.md section 2)
        cmp al, 0x0C
        je .seek
        cmp al, 0x11
        je .recal
        cmp al, 0x14
        je .diag
%endif
        cmp al, 0x45                    ; lock/unlock: accepted, not enforced
        je int13.ok
        cmp al, 0x46
        je .eject
        cmp al, 0x41
        je .x41
        cmp al, 0x42
        je .ext
        cmp al, 0x43
        je .ext
        cmp al, 0x44
        je .ext
%ifndef M19_NO_DISK3
        cmp al, 0x47
        je .x47
%endif
        cmp al, 0x48
        je .x48
        cmp al, 0x49
        je .x49
%ifndef M19_NO_DISK2
        cmp al, 3                       ; M19 F-DISK-2: AH=03h on the CD-ROM (2048-byte sectors, AT_SHIFT not 0) is write protected, not 01h
        jne .nw3
        PV cmp byte [AT_SHIFT], 0
        jne .cdwp3
.nw3:
%endif
        PV cmp byte [AT_SHIFT], 0      ; CHS services: Zip only
        jne int13.bad
        cmp al, 2
        jb int13.bad
        cmp al, 4
        jbe .chs
        cmp al, 8
        je .params
        cmp al, 0x15
        je .type
        jmp int13.bad
.rdy:   call atp_ready
        jc int13.fail
        jmp int13.ok
%ifndef BUG_ATP_STUB
.rst:   call atp_reset          ; D60 Q2: ATAPI DEVICE RESET of this device (not the channel: an ATA disk beside it is left alone); CF + 05h if it does not come back
        jc int13.fail
        jmp int13.ok
.diag:  call atp_diag           ; D60 Q2: EXECUTE DEVICE DIAGNOSTIC, which ATAPI devices run too; CF + 20h if the Error register is not 01h or the signature is lost
        jc int13.fail
        jmp int13.ok
.recal: PV cmp byte [AT_SHIFT], 0       ; CHS positioning is a Zip-as-fixed-disk notion only; the CD-ROM facade has none: honest 01h (like AH=02h-08h on E0h)
        jne int13.bad
        jmp .rdy                ; Zip: the same post-condition as an LBA fixed disk (no head position to restore): the medium is present and ready (31h/AAh otherwise)
.seek:  PV cmp byte [AT_SHIFT], 0
        jne int13.bad
        call atp_prep           ; ready, capacity known (ZIP_CYL)
        jc int13.fail
        mov cl, [bp + 12]       ; the destination must exist in the 64 x 32 translation the transfers use (same limits as .chs); else 40h seek failed
        mov ch, [bp + 13]
        mov al, cl
        and al, 0x3F
        jz .sk40
        cmp al, 32
        ja .sk40
        cmp byte [bp + 11], 64
        jae .sk40
        mov al, ch
        mov ah, cl
        shr ah, 6
        PV cmp ax, [ZIP_CYL]
        jae .sk40
        jmp int13.ok
.sk40:  mov ah, 0x40
        jmp int13.fail
%else
.rst:   jmp int13.ok            ; RED (D60 Q2): the pre-D60 stub success
%endif
.eject: call atp_ready                  ; (a UNIT ATTENTION would otherwise fail the START STOP)
        PV mov dl, [AT_CUR]
        call atapi_eject
        jc int13.fail
        jmp int13.ok
.x41:   cmp word [bp + 8], 0x55AA
        jne int13.bad
        mov word [bp + 8], 0xAA55
        mov byte [bp + 15], 0x21
        mov word [bp + 12], 3           ; extended access + removable media support
        mov byte [bp + 6], 0
        jmp int13.out
%ifndef M19_NO_DISK3
.x47:   mov ds, [bp + 18]               ; DISK-3 (issue 11): AH=41h reports the fixed-disk access subset (CX bit 0), and AH=47h, extended seek, is part of
        mov si, [bp + 2]                ; it. As on a fixed disk (int13 .x47): the packet's size and block number are checked; no head moves
        cmp byte [si], 0x10
        jb int13.bad
        cmp word [si + 12], 0
        jne int13.bad
        cmp word [si + 14], 0
        jne int13.bad
        mov bx, 0x40
        mov ds, bx
        call atp_ready
        jc int13.fail
        PV mov dl, [AT_CUR]
        call atapi_cap                  ; SI:AX = the number of blocks
        jc int13.fail
        mov ds, [bp + 18]
        mov bx, [bp + 2]
        cmp [bx + 10], si
        jb int13.ok
        ja .e47
        cmp [bx + 8], ax
        jb int13.ok
.e47:   mov ah, 0x40
        jmp int13.fail
%endif
.x49:   PV mov cl, [AT_CUR]
        mov al, 1
        shl al, cl
        PV test [AT_CHG], al
        jz int13.ok
        not al
        PV and [AT_CHG], al
        mov ah, 0x06
        jmp int13.fail
%ifndef M19_NO_DISK2
%ifndef M14_NO_A16              ; (the AH=43h check below is in the A16 packet path; -DM14_NO_A16 has neither it nor edd_zero)
.cdwp43: call edd_zero           ; M19 F-DISK-2: a write to the CD-ROM is write protected (03h), as the matrix rows INT13-ATAPI 03h and 43h claim, and
        jmp short .cdwp1        ; nothing reaches the drive. AH=43h: the packet was accepted, its count := 0 sectors done
%endif
.cdwp3: mov byte [bp + 14], 0   ; AH=03h: AL = 0 sectors written
.cdwp1: mov ah, 0x03
        jmp int13.fail
%endif
.ext:
%ifndef M14_NO_A16
        call edd_pkt                    ; M14 A16: the packet is checked first (01h, untouched); a count of 0 is a success with no I/O
        jc int13.fail
        jz int13.ok
%ifndef M19_NO_DISK2
        cmp byte [bp + 15], 0x43        ; M19 F-DISK-2: AH=43h on the CD-ROM: write protected (03h) before any command, so no WRITE(10) is sent
        jne .ex0
        PV cmp byte [AT_SHIFT], 0
        jne .cdwp43
.ex0:
%endif
        call atp_ready
        jnc .ex1
        call edd_zero                   ; not ready after the packet was accepted: 0 sectors done
        jmp int13.fail
.ex1:
%else
        call atp_ready
        jc int13.fail
%endif
        mov al, [bp + 15]
        sub al, 0x42                    ; 42h read 0, 43h write 1, 44h verify 2
        PV mov ah, [AT_SHIFT]
        PV mov dl, [AT_CUR]
        push ax
        push dx
        mov ds, [bp + 18]
        mov si, [bp + 2]
        mov cx, [si + 2]
        mov bx, [si + 4]
        mov ax, [si + 6]
        mov es, ax
        mov di, [si + 8]
        mov ax, [si + 10]
        cmp word [si + 12], 0
        jne .extbad
        cmp word [si + 14], 0
        jne .extbad
        mov si, ax
        pop dx
        pop ax
        call blk_xfer
%ifndef M14_NO_A16
        call edd_back                   ; A16: the count word := the sectors done (whole chunks; blk_xfer leaves CX = the sectors not done)
%endif
        jc int13.fail
        jmp int13.ok
.extbad: add sp, 4
        jmp int13.bad
.chs:   call atp_prep
%ifndef M19_NO_ALATP
        jc .none
%else
        jc int13.fail
%endif
        mov cl, [bp + 12]
        mov ch, [bp + 13]
        mov dh, [bp + 11]
        mov al, cl
        and al, 0x3F
        jz .bad2
        cmp al, 32
        ja .bad2
        dec al
        xor ah, ah
        mov di, ax                      ; S-1
        mov al, dh
        cmp al, 64
        jae .bad2
        xor ah, ah
        shl ax, 5
        add di, ax                      ; + H * 32
        mov al, ch
        mov ah, cl
        shr ah, 6                       ; AX = C
        PV cmp ax, [ZIP_CYL]
        jae .bad2
        mov si, ax
        shr si, 5                       ; LBA high word = C >> 5
        and ax, 31
        shl ax, 11
        add di, ax                      ; low word = (C & 31) << 11 + H * 32 + S - 1
        mov cl, [bp + 14]
        xor ch, ch
        test cx, cx
        jnz .cok
        jmp int13.bad
.cok:
        mov al, [bp + 15]
        sub al, 2                       ; 02h read 0, 03h write 1, 04h verify 2
        xor ah, ah
        PV mov dl, [AT_CUR]
        mov bx, [bp + 8]
        mov es, [bp + 16]
        call blk_xfer
%ifndef M19_NO_ALATP
        jnc .okz
        cmp byte [bp + 15], 4           ; AH=02h/03h return AL = the sectors done, as on an ATA disk (blk_xfer leaves CX = the sectors not done); a verify
        je .fz                          ; keeps its AL
        sub [bp + 14], cl
.fz:    jmp int13.fail
.okz:   jmp int13.ok
%elifndef M19_NO_HMA
        jnc .okz
        cmp ah, 0x09                    ; rc1 R-1: a buffer that cannot be honoured: AL = 0 sectors done
        jne .fz
        mov byte [bp + 14], 0
.fz:    jmp int13.fail
.okz:   jmp int13.ok
%else
        jc int13.fail
        jmp int13.ok
%endif
.bad2:  mov ah, 0x04
%ifndef M19_NO_ALATP
.none:  cmp byte [bp + 15], 4           ; refused, or not ready, before any sector: AL = 0
        je .nv
        mov byte [bp + 14], 0
.nv:
%endif
        jmp int13.fail
.params: call atp_prep
        jc int13.fail
        PV mov ax, [ZIP_CYL]
        dec ax
        mov [bp + 13], al
        mov cl, ah
        shl cl, 6
        or cl, 32
        mov [bp + 12], cl
        mov byte [bp + 11], 63
        mov al, [0x75]
        mov [bp + 10], al
        jmp int13.ok
.type:  call atp_prep
        jc int13.fail
        mov byte [bp + 15], 3
        PV mov ax, [ZIP_TOT + 2]
        mov [bp + 12], ax
        PV mov ax, [ZIP_TOT]
        mov [bp + 10], ax
        mov byte [bp + 6], 0
        jmp int13.out
.x48:
%ifndef M14_NO_A16
        mov es, [bp + 18]               ; M14 A16: the caller's size word first: below 26 gives 01h with nothing written and no device action
        mov di, [bp + 2]
        call edd_sz
        jc int13.fail
%endif
        call atp_ready
        jc int13.fail
        PV mov dl, [AT_CUR]
        call atapi_cap
        jc int13.fail
        mov bx, ax                      ; SI:BX = sectors
        mov es, [bp + 18]
        mov di, [bp + 2]
        cld
%ifdef M14_NO_A16
        mov ax, 0x1A
%else
        call edd_sz                     ; DX = 26 or 30 again (atapi_cap used DX)
        mov ax, dx
%endif
        stosw
        PV cmp byte [AT_SHIFT], 0
        jne .cd
%ifdef M14_NO_A16
        mov ax, 6                       ; CHS valid | removable
%else
        mov ax, 7                       ; CHS valid | removable | DMA boundary errors handled (PIO)
%endif
        stosw
        mov ax, bx
        shr ax, 11
        mov cx, si
        shl cx, 5
        or ax, cx
        cmp ax, 1024
        jbe .k
        mov ax, 1024
.k:     stosw
        xor ax, ax
        stosw
        mov ax, 64
        stosw
        xor ax, ax
        stosw
        mov ax, 32
        stosw
        xor ax, ax
        stosw
        jmp .tot
.cd:
%ifdef M14_NO_A16
        mov ax, 4                       ; removable; CHS not valid
%else
        mov ax, 5                       ; removable, DMA boundary errors handled; CHS not valid
%endif
        stosw
        mov ax, 0xFFFF
        mov cx, 6
        rep stosw
.tot:   mov ax, bx
        stosw
        mov ax, si
        stosw
        xor ax, ax
        stosw
        stosw
        mov ax, 512
        PV cmp byte [AT_SHIFT], 0
        je .bs
        mov ax, 2048
.bs:    stosw
%ifndef M14_NO_A16
        call edd_dpte
%endif
        jmp int13.ok

; POST: probe the primary channel for ATAPI devices (signature 14h/EBh), IDENTIFY PACKET DEVICE, print one line each.
; Absent channel (status FFh/00h): nothing, no delay. Never touches an ATA disk's data. IDENTIFY lands at 0000:1000.
atapi_init:
        pusha
        push ds
        push es
        mov dx, M3A_ATA_ALTSTAT         ; NOT m3a_ata_present: a powered-up ATAPI device reads status 00h (no DRDY)
        in al, dx
        cmp al, 0xFF                    ; floating bus: no channel
        je .done
%ifndef BUG_G1_M13
        PV cmp byte [HD_FLT], 0         ; M14 G1: hd_init found the channel empty (before any SRST): no search for packet devices
        jne .done
%endif
%ifndef BUG_NOBUDGET
        PV cmp byte [HD_ST], 3          ; M12 (D51): hd_init's probe timed out on a unit: the channel's one time budget is spent, no second search for packet devices
        je .done
        PV cmp byte [HD_ST + 1], 3
        je .done
%endif
%ifdef BUG_NOATAPI_AFTER_ATA
        PV cmp byte [HD_PRES], 0        ; RED (M12): a channel with an ATA disk on it is not searched for packet devices
        jne .done
%endif
        xor bx, bx                      ; BL = device index
.dev:   mov al, bl
        ATP_SEL
%ifndef M19_NO_SPINUP
%ifndef BUG_SPIN_ATPFLOAT       ; RED fixture: this search waits for a unit that is not there
        mov dx, M3A_ATA_ALTSTAT
        in al, dx
        call hd_undrv           ; 0.95: nothing drives the bus (src/storage/spinup.inc): no such unit
        je .next
%endif
%endif
        xor ah, ah
        call m3a_ata_wait
        jnc .bs
        cmp ah, M3A_RSN_ERR             ; stale ERR from the aborted ATA IDENTIFY: BSY is clear, go on
        jne .next
.bs:
        mov dx, 0x1F4
        in al, dx
        cmp al, 0x14
        jne .next
        inc dx
        in al, dx
        cmp al, 0xEB
        jne .next
        mov dx, M3A_ATA_CMD
        mov al, 0xA1                    ; IDENTIFY PACKET DEVICE
        out dx, al
        ATP_ACK BUG_ATP_NOACK_ID
        mov ah, M3A_ST_DRQ
        call m3a_ata_wait
        jc .next
        xor ax, ax
        mov es, ax
        mov di, 0x1000
        mov cx, 256
        mov dx, M3A_ATA_DATA
        cld
%ifndef M19_NO_ATPSTR
        rep insw                        ; 256 words: one 512-byte burst, the interrupt flag left as it is
%else
.rw:    in ax, dx
        stosw
        loop .rw
%endif
        mov dx, M3A_ATA_STATUS
        in al, dx
        mov ax, [es:0x1000]             ; word 0
        test al, 3                      ; 12-byte packets only
        jnz .next
        and ah, 0x1F                    ; device type
        mov si, s_atcd
        mov dl, 1
        cmp ah, 5
        je .typ
        mov si, s_atzip
        mov dl, 2
        test al, 0x80                   ; removable direct-access = Zip class
        jz .next
        or ah, ah
        jnz .next
.typ:   mov ax, 0x40
        mov ds, ax
        PV mov [bx + AT_T0], dl
        cmp dl, 2
        jne .pl
        PV cmp byte [ZIP_DRV], 0
        jne .pl
        mov ah, 0x80
%ifdef BUG_ZIP81
        PV cmp byte [HD_PRES], 0        ; RED (M12): the pre-M12 rule, 81h behind any number of ATA disks
        je .z1
        inc ah
%else
        PV add ah, [HD_PRES]            ; M12 (D45): the Zip comes after the ATA fixed disks: 80h with none, 81h behind one, 82h behind two
%endif
.z1:    PV mov [ZIP_DRV], ah
        inc byte [0x75]
.pl:    push si
        mov si, s_atp
        call puts
        mov al, bl
        add al, '0'
        call putc
        mov si, s_atcol
        call puts
        pop si
        call puts
        xor ax, ax
        mov ds, ax
        mov si, 0x1036                  ; words 27-46: model, byte-swapped pairs; first 24 characters
        mov cx, 12
.m:     lodsw
        xchg al, ah
        push ax
        call hd_putm
        pop ax
        mov al, ah
        call hd_putm
        loop .m
        mov si, s_crlf
        call puts
.next:  inc bl
        cmp bl, 2
        jb .dev
        call atapi_unsel
.done:  pop es
        pop ds
        popa
        ret
s_atp:   db 'ATAPI ', 0
s_atcol: db ': ', 0
s_atcd:  db 'CD-ROM ', 0
s_atzip: db 'Zip/removable ', 0
