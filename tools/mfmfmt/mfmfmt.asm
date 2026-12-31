; SPDX-License-Identifier: MIT
; MFMFMT.COM - low-level format for MFM hard disks that Atlas 286 (0.95 or later) drives itself. Own code. DOS 2 or later, 80286, from a floppy.
; It touches the disk only through INT 13h: 05h writes a track, 04h reads it back. Everything on the disk is lost, and nothing is written before the words
; FORMAT 0 (or FORMAT 1) are typed on the keyboard; a redirected input or a batch file cannot type them.
; A disk is taken only if all of this holds (chk):
;   - the ROM at F000h is an Atlas 286 BIOS, and INT 13h counts the disk (40:75)
;   - the last byte of its INT 41h / 46h table is a drive type. Atlas puts it there for its MFM disks only (src/storage/mfm.inc, mf_tables); it is 0 for an IDE
;     disk, and a controller card with its own ROM brings a table of its own
;   - for a type up to 23, cylinders, heads and sectors are those of the ROM's type table at F000:E401
;   - AH=08h reports the same geometry, and AH=41h is refused (every IDE disk of Atlas has it)
;   - after the words, just before the first track: AH=05h with a table that cannot be meant is refused with 01h, before any command. An IDE disk says 0Ch
; Order: heads 0-7 on all cylinders, then heads 8 up, because the controller wants a Restore between the two groups (Atlas does it).
; Interleave is the order of the sector numbers on the track (IBM Fixed Disk and Diskette Drive Adapter, page 9). 3:1 is the default: the WD1003-WA2 manual
; gives 2:1 as the closest its hardware takes (page 2-2), and one step more leaves a slow 80286 time. Too close costs a whole turn per sector.
; Exit code: 0 done, 1 nothing was written, 2 stopped after the first track.
; Build: nasm -f bin mfmfmt.asm -o MFMFMT.COM
        cpu 286
        bits 16
        org 0x100

GAVE_UP equ 8                   ; so many bad tracks in a row are not the disk's surface

start:  cld
        mov dx, s_title
        call say
        cmp byte [0x80], 0      ; any argument: only the text
        je .go
        mov si, 0x81
.a:     lodsb
        cmp al, ' '
        je .a
        cmp al, 13
        je .go
        mov dx, s_help
        call say
        jmp quit1
.go:    mov ah, 0x19            ; from a floppy: the DOS that runs must not come from a disk that is being formatted
        int 0x21
        cmp al, 2
        jb .fl
        mov dx, s_floppy
        call say
        jmp quit1
.fl:    call atlas
        jnc .at
        mov dx, s_noatlas
        call say
        jmp quit1
.at:    xor dl, dl              ; the list
        xor bx, bx              ; BL = how many can be formatted
.l:     mov [unit], dl
        push bx
        call chk
        pop bx
        pushf
        jc .l1
        inc bx
.l1:    mov dx, s_drive
        call say
        mov al, [unit]
        add al, '0'
        call ch1
        popf
        jc .l2
        call show
        jmp short .l3
.l2:    mov dx, s_not
        call say
.l3:    mov dl, [unit]
        inc dx
        cmp dl, 2
        jb .l
        test bx, bx
        jnz .ask
        mov dx, s_none
        call say
        jmp quit1

.ask:   mov dx, s_which
        call line
        cmp byte [buf + 1], 0
        jne .ask
        mov al, [buf]
        sub al, '0'
        cmp al, 1
        ja .ask
        mov [unit], al
        call chk
        jnc .il
        mov dx, s_refused
        call say
        jmp short .ask

.il:    mov dx, s_il
        call line
        mov byte [inter], 3
        cmp byte [buf], 0
        je .bt
        cmp byte [buf + 1], 0
        jne .il
        mov al, [buf]
        sub al, '1'
        cmp al, 4
        ja .il
        inc ax
        mov [inter], al

.bt:    xor ax, ax              ; the two lists: one bit for each cylinder * 16 + head
        mov di, typed
        mov cx, 2048
        rep stosw
        mov dx, s_bad
        call say
.b1:    mov dx, s_track
        call line
        mov si, buf
        cmp byte [si], 0
        je .word
        call dec1               ; cylinder
        jc .b9
        cmp ax, [cyls]
        jae .b9
        mov di, ax
        lodsb
        cmp al, ','
        je .b2
        cmp al, ' '
        jne .b9
.b2:    call dec1               ; head
        jc .b9
        cmp byte [si], 0
        jne .b9
        cmp ax, [heads]
        jae .b9
        mov dx, ax
        mov ax, di
        mov di, typed
        call mark
        jmp short .b1
.b9:    mov dx, s_badno
        call say
        jmp short .b1

.word:  mov dx, s_erase
        call say
        mov al, [unit]
        add al, '0'
        mov [want + 7], al
        call ch1
        call show
        mov dx, s_type
        call say
        mov al, [unit]
        add al, '0'
        call ch1
        mov dx, s_type2
        call line
        mov si, buf
        mov di, want
        mov cx, 9               ; with the 0 at the end
        repe cmpsb
        je .sure
        mov dx, s_nothing
        call say
        jmp quit1
.sure:  call chk                ; once more, then the last question to the BIOS itself
        jc .no
        mov di, table
        mov ax, 0xFF20
        mov cx, 256
        rep stosw
        xor ax, ax
        mov [cyl], ax
        mov [head], al
        mov ax, 0x0501
        call i13
        jnc .no
        cmp ah, 0x01
        je .fmt
.no:    mov dx, s_refused
        call say
        jmp quit1

.fmt:   mov dx, s_go
        call say
        mov byte [first], 0
        mov byte [inrow], 0
.grp:   mov word [cyl], 0
.c:     mov al, [first]
        mov [head], al
        mov dx, s_cyl
        call say
        mov ax, [cyl]
        call num
        mov dx, s_sp
        call say
        mov ah, 1               ; Esc between two cylinders
        int 0x16
        jz .h
        xor ah, ah
        int 0x16
        cmp al, 27
        jne .h
        mov dx, s_esc
        jmp stop
.h:     call track
        inc byte [head]
        mov al, [head]
        test al, 7
        jz .hx
        cmp al, [heads]
        jb .h
.hx:    inc word [cyl]
        mov ax, [cyl]
        cmp ax, [cyls]
        jb .c
        add byte [first], 8
        mov al, [first]
        cmp al, [heads]
        jb .grp

        mov dx, s_done
        call say
        call list
        mov dx, s_next
        call say
        mov ax, 0x4C00
        int 0x21

stop:   call say                ; DX = why
        call list
        mov dx, s_half
        call say
        mov ax, 0x4C02
        int 0x21
quit1:  mov ax, 0x4C01
        int 0x21

; ---- the disk
track:                          ; format and read back [cyl], [head]; a track that does not read back is written again with every sector marked bad
        xor bl, bl              ; the flag byte: 00h good, 80h bad
        mov di, typed
        call marked
        jz .w
        mov bl, 0x80
.w:     mov [flag], bl
        call order
        mov ax, 0x0501
        call i13
        jc fail
        cmp byte [flag], 0
        jne .x
        mov ax, [spt]
        mov ah, 0x04
        call i13
        jc .bad
        mov byte [inrow], 0
.x:     ret
.bad:   mov cx, N_MED           ; an error of the surface? anything else (a drive that is not ready, a write fault, a time-out) ends the work
        mov di, media
        mov al, ah
        repne scasb
        jne fail
        inc byte [inrow]
        cmp byte [inrow], GAVE_UP
        mov dx, s_row
        je stop
        mov di, found
        mov ax, [cyl]
        mov dl, [head]
        call mark
        mov bl, 0x80
        jmp short .w
fail:   push ax
        mov dx, s_fail
        call say
        pop ax
        mov al, ah
        call hex2
        mov dx, s_at
        call say
        mov ax, [cyl]
        mov dl, [head]
        call pair
        mov dx, s_crlf
        jmp stop
media:  db 0x02, 0x04, 0x0A, 0x0B, 0x10, 0x11   ; no ID field, sector not found, bad sector, bad track, bad data, corrected data
N_MED   equ $ - media

i13:                            ; INT 13h AX at [cyl], [head], sector 1 of the drive -> CF, AH. ES:BX = the table
        pusha
        mov cx, [cyl]
        xchg cl, ch
        shl cl, 6
        inc cx
        mov dh, [head]
        mov dl, [unit]
        or dl, 0x80
        mov bx, table
        int 0x13
        mov [stat], ah
        popa
        mov ah, [stat]
        ret

order:                          ; the format table: for each place on the track the flag and the sector number, [inter] places from one number to the next
        mov di, table
        xor ax, ax
        mov cx, 256
        rep stosw
        mov cx, [spt]
        xor bx, bx              ; the place
        mov al, 1               ; the sector
.n:     push bx
        add bx, bx
        cmp byte [table + bx + 1], 0
        pop bx
        je .p
        call .s                 ; taken: the next one
        jmp short .n
.p:     mov ah, al
        mov al, [flag]
        push bx
        add bx, bx
        mov [table + bx], ax
        pop bx
        mov al, ah
        inc ax
        mov dl, [inter]
.f:     call .s
        dec dl
        jnz .f
        loop .n
        ret
.s:     inc bx                  ; one place on, round at the end
        cmp bx, [spt]
        jb .s1
        xor bx, bx
.s1:    ret

atlas:                          ; CF clear = the ROM at F000h says "Atlas 286 BIOS"
        push es
        push 0xF000
        pop es
        xor di, di
.n:     mov cx, di
        neg cx                  ; to the end of the segment (0 = all of it)
        jnz .s
        dec cx
.s:     mov al, 'A'
        repne scasb
        jne .no
        push di
        mov si, s_atl
        mov cx, L_ATL
        repe cmpsb
        pop di
        jne .n
        pop es
        clc
        ret
.no:    pop es
        stc
        ret
s_atl:  db 'tlas 286 BIOS'
L_ATL   equ $ - s_atl

chk:                            ; [unit]: CF clear = an MFM disk under Atlas; [type], [cyls], [heads], [spt] are set
        push es
        push 0
        pop es
        mov al, [unit]
        cmp al, [es:0x475]
        jae .no
        mov bx, 0x41 * 4
        test al, al
        jz .t
        mov bx, 0x46 * 4
.t:     les bx, [es:bx]
        mov cl, [es:bx + 15]
        mov [type], cl
        mov ax, [es:bx]
        mov [cyls], ax
        mov dl, [es:bx + 2]
        xor dh, dh
        mov [heads], dx
        mov dl, [es:bx + 14]
        mov [spt], dx
        cmp cl, 47
        je .g
        dec cl                  ; (0 becomes 255)
        cmp cl, 23
        jae .no
        mov al, 16
        mul cl
        add ax, 0xE401
        mov bx, ax
        push 0xF000
        pop es
        mov ax, [es:bx]
        cmp ax, [cyls]
        jne .no
        mov al, [es:bx + 2]
        cmp al, [heads]
        jne .no
        mov al, [es:bx + 14]
        cmp al, [spt]
        jne .no
.g:     mov ax, [cyls]
        cmp ax, 2
        jb .no
        cmp ax, 1024
        ja .no
        mov ax, [heads]
        dec ax
        cmp ax, 16
        jae .no
        mov ax, [spt]
        dec ax
        cmp ax, 63
        jae .no
        mov ah, 0x08
        mov dl, [unit]
        or dl, 0x80
        push ds
        int 0x13
        pop ds
        jc .no
        mov al, dh              ; heads less one
        inc ax
        cmp al, [heads]
        jne .no
        mov al, cl
        and al, 63
        cmp al, [spt]
        jne .no
        mov ax, cx              ; the last cylinder for programs: one less than the drive's last, which is kept for diagnostics
        xchg al, ah
        shr ah, 6
        inc ax
        inc ax
        cmp ax, [cyls]
        jne .no
        mov ah, 0x41
        mov bx, 0x55AA
        mov dl, [unit]
        or dl, 0x80
        push ds
        int 0x13
        pop ds
        jnc .no
        pop es
        clc
        ret
.no:    pop es
        stc
        ret

mark:                           ; DI = a list: set the bit of cylinder AX, head DL
        call .at
        or [di], al
        ret
.at:    shl ax, 4
        mov cl, dl
        and cl, 15
        or al, cl
        mov cl, al
        and cl, 7
        shr ax, 3
        add di, ax
        mov al, 1
        shl al, cl
        ret
marked: mov ax, [cyl]           ; ZF clear = [cyl], [head] is on the list DI
        mov dl, [head]
marked2: call mark.at
        test [di], al
        ret

list:                           ; the bad tracks, typed and found
        mov word [count], 0
        mov si, typed
        mov dx, s_ltyped
        call .one
        mov si, found
        mov dx, s_lfound
        call .one
        cmp word [count], 0
        jne .t0
        mov dx, s_lnone
        jmp say
.t0:    test byte [typed], 1
        jnz .t1
        test byte [found], 1
        jz .x
.t1:    mov dx, s_zero
        call say
.x:     ret
.one:   mov [why], dx
        xor bx, bx              ; cylinder * 16 + head
.n:     mov ax, bx
        shr ax, 4
        mov dl, bl
        and dl, 15
        mov di, si
        push ax
        push dx
        call marked2
        pop dx
        pop ax
        jz .s
        push ax
        push dx
        inc word [count]
        mov dx, [why]
        call say
        pop dx
        pop ax
        call pair
.s:     inc bx
        cmp bx, 16384
        jb .n
        ret

; ---- screen and keyboard
show:                           ; ": type 2, 615 cylinders, 4 heads, 17 sectors, 20 MB"
        mov dx, s_type0
        call say
        mov al, [type]
        cmp al, 47
        jne .n
        mov dx, s_user
        call say
        jmp short .c
.n:     xor ah, ah
        call num
.c:     mov dx, s_comma
        call say
        mov ax, [cyls]
        call num
        mov dx, s_cyls
        call say
        mov ax, [heads]
        call num
        mov dx, s_heads
        call say
        mov ax, [spt]
        call num
        mov dx, s_spt
        call say
        mov ax, [cyls]
        mul word [heads]
        mul word [spt]
        mov cx, 2048
        div cx
        call num
        mov dx, s_mb
        jmp say
pair:   push dx                 ; AX, DL: "123,4 "
        call num
        mov al, ','
        call ch1
        pop ax
        xor ah, ah
num:    push bx                 ; AX in decimal
        push cx
        mov bx, 10
        xor cx, cx
.d:     xor dx, dx
        div bx
        push dx
        inc cx
        test ax, ax
        jnz .d
.p:     pop ax
        add al, '0'
        call ch1
        loop .p
        pop cx
        pop bx
        ret
hex2:   push ax
        shr al, 4
        call .n
        pop ax
        and al, 15
.n:     add al, '0'
        cmp al, '9'
        jbe ch1
        add al, 7
ch1:    pusha
        mov dl, al
        mov ah, 0x02
        int 0x21
        popa
        ret
say:    pusha
        mov ah, 0x09
        int 0x21
        popa
        ret
dec1:                           ; SI = digits -> AX, SI behind them; CF set = no number, or above 9999
        xor ax, ax
        xor cx, cx
.n:     mov bl, [si]
        sub bl, '0'
        cmp bl, 9
        ja .e
        inc si
        inc cx
        cmp cx, 4
        ja .bad
        mov dx, 10
        mul dx
        xor bh, bh
        add ax, bx
        jmp short .n
.e:     cmp cx, 1               ; CF set when there was no digit
        ret
.bad:   stc
        ret

line:                           ; say DX, then one line from the keyboard itself (INT 16h) -> buf, capitals, 0 at the end. Keys typed before the question do not count; Esc leaves
        call say
.dr:    mov ah, 1
        int 0x16
        jz .st
        xor ah, ah
        int 0x16
        jmp short .dr
.st:    xor bx, bx
.k:     xor ah, ah
        int 0x16
        cmp al, 13
        je .e
        cmp al, 27
        je .q
        cmp al, 8
        je .b
        cmp al, ' '
        jb .k
        cmp al, '~'
        ja .k
        cmp bx, L_BUF
        jae .k
        cmp al, 'a'
        jb .c
        cmp al, 'z'
        ja .c
        sub al, 32
.c:     mov [buf + bx], al
        inc bx
        call ch1
        jmp short .k
.b:     test bx, bx
        jz .k
        dec bx
        mov dx, s_bs
        call say
        jmp short .k
.e:     mov byte [buf + bx], 0
        mov dx, s_crlf
        jmp say
.q:     mov dx, s_nothing
        call say
        jmp quit1

s_title: db 13, 10, 'MFMFMT 1.0: low-level format for MFM hard disks under Atlas 286', 13, 10, '$'
s_help: db 13, 10
        db 'Writes new sectors on every track of an MFM hard disk, reads each track back', 13, 10
        db 'and marks the bad ones. EVERYTHING ON THE DISK IS LOST.', 13, 10, 13, 10
        db 'Before you start:', 13, 10
        db ' - Set the drive type in Atlas Setup: Drives page, MFM hard disks.', 13, 10
        db ' - Start DOS from a floppy, without a disk cache such as SMARTDRV.', 13, 10
        db ' - Copy the list of bad tracks from the label on the drive.', 13, 10
        db ' - Let the drive run for half an hour, in the position it will work in.', 13, 10, 13, 10
        db 'Type MFMFMT without anything behind it. It asks for the drive, the', 13, 10
        db 'interleave and the bad tracks, then for the words FORMAT 0 or FORMAT 1.', 13, 10
        db 'IDE disks, and disks run by a card with its own ROM, are refused.', 13, 10, '$'
s_floppy: db 'Start this from a floppy: the current drive must be A: or B:.', 13, 10, '$'
s_noatlas: db 'This PC does not run on an Atlas 286 BIOS. Nothing was written.', 13, 10, '$'
s_drive: db 13, 10, 'Drive $'
s_not:  db ': not an MFM disk under Atlas$'
s_none: db 13, 10, 13, 10, 'There is no disk to format. An MFM disk needs its type set in Atlas Setup:', 13, 10
        db 'Drives page, MFM hard disks. Nothing was written.', 13, 10, '$'
s_which: db 13, 10, 13, 10, 'Which drive, 0 or 1? (Esc leaves) $'
s_refused: db 'That is not an MFM disk under Atlas. Nothing was written.', 13, 10, '$'
s_il:   db 'Interleave, 1 to 5 (Enter = 3): $'
s_bad:  db 13, 10, 'Bad tracks from the label on the drive, one on a line: cylinder,head', 13, 10, 'Enter alone ends the list.', 13, 10, '$'
s_track: db 'Bad track: $'
s_badno: db 'Not a track of this drive. Example: 123,4', 13, 10, '$'
s_erase: db 13, 10, 'An MFM drive has two flat cables, with 34 and 20 wires. A drive with one cable of', 13, 10
        db '40 wires is an IDE drive: a format can ruin it. Press Esc if that is what you have.', 13, 10, 13, 10
        db 'EVERYTHING ON THIS DISK WILL BE LOST:', 13, 10, 'Drive $'
s_type: db 13, 10, 'To go on, type FORMAT $'
s_type2: db ' and press Enter: $'
s_nothing: db 13, 10, 'Nothing was written.', 13, 10, '$'
s_go:   db 13, 10, 'Formatting and checking. Esc stops.', 13, 10, '$'
s_cyl:  db 13, 'Cylinder $'
s_sp:   db '   $'
s_esc:  db 13, 10, 'Stopped.', 13, 10, '$'
s_row:  db 13, 10, 'Eight bad tracks in a row. That is more likely the cables, the controller or', 13, 10, 'the drive type in Setup than the disk itself.', 13, 10, '$'
s_fail: db 13, 10, 'The BIOS reports error $'
s_at:   db 'h at track $'
s_done: db 13, 10, 'Every track has been written.', 13, 10, '$'
s_ltyped: db 13, 10, 'Marked bad, from your list: $'
s_lfound: db 13, 10, 'Marked bad, did not read back: $'
s_lnone: db 'No bad tracks.', 13, 10, '$'
s_zero: db 13, 10, 'Track 0,0 is bad: DOS cannot use this disk.$'
s_next: db 13, 10, 'Now restart the PC from the floppy, then run FDISK and FORMAT.', 13, 10, '$'
s_half: db 13, 10, 'The disk is only partly formatted. Run MFMFMT again before you use it.', 13, 10, '$'
s_type0: db ': type $'
s_user: db 'User$'
s_comma: db ', $'
s_cyls: db ' cylinders, $'
s_heads: db ' heads, $'
s_spt:  db ' sectors, $'
s_mb:   db ' MB$'
s_bs:   db 8, ' ', 8, '$'
s_crlf: db 13, 10, '$'
want:   db 'FORMAT 0', 0

L_BUF   equ 20
        section .bss
unit:   resb 1
type:   resb 1
inter:  resb 1
first:  resb 1
head:   resb 1
flag:   resb 1
inrow:  resb 1
stat:   resb 1
cyls:   resw 1
heads:  resw 1
spt:    resw 1
cyl:    resw 1
count:  resw 1
why:    resw 1
buf:    resb L_BUF + 1
        alignb 2
table:  resb 512
typed:  resb 2048
found:  resb 2048
