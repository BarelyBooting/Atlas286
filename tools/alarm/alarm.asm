; SPDX-License-Identifier: MIT
; ALARM.COM - check of the real-time clock alarm on a PC/AT: INT 1Ah AH=06h / 07h and INT 4Ah. Own code. DOS 2 or later, 80286.
; It sets an alarm two seconds ahead, waits up to five seconds, and prints PASS or FAIL lines. Then it sets a second one and switches it off again with 07h.
; Afterwards it puts back the INT 4Ah vector, the three alarm registers (CMOS 01h, 03h, 05h), the IRQ 2 and IRQ 8 mask bits and leaves the alarm off.
; An alarm that is already on is left alone: AH=06h then answers CF = 1 and nothing is changed. The date and time are not written.
; Takes about 11 seconds. Exit code 0 = every line passed, 1 = a line failed.
; Build: nasm -f bin alarm.asm -o ALARM.COM
        cpu 286
        bits 16
        org 0x100

start:  cld
        mov dx, s_title
        call say
        mov ax, 0x354A
        int 0x21
        mov [old4a], bx
        mov [old4a + 2], es
        push ds
        pop es
        mov si, regs            ; the alarm registers and the two masks as found
        mov di, saved
        mov cx, 3
.sv:    lodsb
        call cmos_in
        stosb
        loop .sv
        in al, 0x21
        mov [mask1], al
        in al, 0xA1
        mov [mask2], al
        mov dx, hook
        mov ax, 0x254A
        int 0x21

        call ahead              ; CH:CL:DH = two seconds after a second that has just begun
        jc .noclk
        mov [want], cx
        mov [want + 2], dh
        mov ax, 0x0600
        int 0x1A
        mov dx, s_set
        call verdict_nc
        jc .rest                ; no alarm function, or somebody's alarm is on: nothing to switch off
        mov byte [ours], 1
        mov cx, [want]
        mov dh, [want + 2]
        mov ax, 0x0600
        int 0x1A
        mov dx, s_twice
        call verdict_c

        mov bx, 91              ; five seconds of timer ticks
        call wait_first
        mov ax, 0x0200
        int 0x1A                ; the time as soon as the first INT 4Ah has been seen
        jc .late
        cmp cx, [want]
        jne .late
        cmp dh, [want + 2]
.late:  pushf
        cmp byte [count], 0
        jne .came
        popf
        mov dx, s_came
        call fail
        jmp short .once
.came:  mov dx, s_came
        call pass
        popf
        mov dx, s_time
        call verdict_z
.once:  call wait_all           ; the rest of the five seconds
        cmp byte [count], 1
        mov dx, s_once
        call verdict_z

        mov ax, 0x0700
        int 0x1A
        mov dx, s_off
        call verdict_nc
        call ahead
        jc .rest
        mov ax, 0x0600
        int 0x1A
        mov dx, s_again
        call verdict_nc
        jc .rest
        mov ax, 0x0700
        int 0x1A
        mov al, [count]
        mov [before], al
        mov bx, 91
        call wait_ticks
        mov al, [count]
        cmp al, [before]
        mov dx, s_quiet
        call verdict_z
        jmp short .rest
.noclk: mov dx, s_clk
        call fail

.rest:  cmp byte [ours], 0
        je .nooff
        mov ax, 0x0700
        int 0x1A
        mov si, regs
        mov di, saved
        mov cx, 3
.rs:    mov ah, [di]
        inc di
        lodsb
        call cmos_out
        loop .rs
.nooff: cli
        in al, 0x21             ; only the cascade bit and the IRQ 8 bit go back
        and al, 0xFB
        mov ah, [mask1]
        and ah, 4
        or al, ah
        out 0x21, al
        in al, 0xA1
        and al, 0xFE
        mov ah, [mask2]
        and ah, 1
        or al, ah
        out 0xA1, al
        sti
        push ds
        lds dx, [old4a]
        mov ax, 0x254A
        int 0x21
        pop ds
        mov dx, s_pass
        cmp byte [failed], 0
        je .end
        mov dx, s_fail
.end:   call say
        mov al, [failed]
        mov ah, 0x4C
        int 0x21

hook:   inc byte [cs:count]     ; INT 4Ah
        iret

ahead:  mov ah, 2               ; wait for the seconds to change, then add two. CF: the clock cannot be read or does not run
        int 0x1A
        jc .x
        mov bl, dh
        mov si, 40              ; ticks: about two seconds
        call tick
.w:     mov ah, 2
        int 0x1A
        jc .x
        cmp dh, bl
        jne .new
        call tick_seen
        jne .w
        dec si
        jnz .w
        stc
        ret
.new:   mov al, dh
        add al, 2
        daa
        cmp al, 0x60
        jb .s
        sub al, 0x60
        xchg al, cl
        add al, 1
        daa
        cmp al, 0x60
        jb .m
        xor al, al
        xchg al, ch
        add al, 1
        daa
        cmp al, 0x24
        jb .h
        xor al, al
.h:     xchg al, ch
.m:     xchg al, cl
.s:     mov dh, al
        xor dl, dl
        clc
.x:     ret

tick:   push es                 ; note the timer count
        push ax
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        mov [last], ax
        pop ax
        pop es
        ret
tick_seen:                      ; ZF set once for every change of the timer count
        push es
        push ax
        mov ax, 0x40
        mov es, ax
        mov ax, [es:0x6C]
        cmp ax, [last]
        je .same
        mov [last], ax
        xor ax, ax
        jmp short .x
.same:  or al, 1
.x:     pop ax
        pop es
        ret
wait_first:                     ; BX ticks, or less if an INT 4Ah comes; BX keeps what is left
        call tick
.w:     cmp byte [count], 0
        jne .x
        call tick_seen
        jne .w
        dec bx
        jnz .w
.x:     ret
wait_all:
        test bx, bx
        jz wait_first.x
wait_ticks:
        call tick
.w:     call tick_seen
        jne .w
        dec bx
        jnz .w
        ret

cmos_in:                        ; AL = register -> AL = value; the index is left at 0Dh, NMI on
        cli
        out 0x70, al
        jmp short $+2
        in al, 0x71
        jmp short cmos_end
cmos_out:                       ; AL = register, AH = value
        cli
        out 0x70, al
        jmp short $+2
        xchg al, ah
        out 0x71, al
cmos_end:
        push ax
        mov al, 0x0D
        out 0x70, al
        pop ax
        sti
        ret

verdict_nc:                     ; pass if CF clear; CF is returned
        jc .f
        call pass
        clc
        ret
.f:     call fail
        stc
        ret
verdict_c:
        jc pass
        jmp short fail
verdict_z:
        jnz fail
pass:   push dx
        mov dx, s_p
        call say
        pop dx
        jmp short say
fail:   mov byte [failed], 1
        push dx
        mov dx, s_f
        call say
        pop dx
say:    push ax
        mov ah, 9
        int 0x21
        pop ax
        ret

regs:   db 1, 3, 5
s_title: db 'ALARM: real-time clock alarm check', 13, 10, '$'
s_p:    db 'PASS  $'
s_f:    db 'FAIL  $'
s_clk:  db 'INT 1Ah AH=02h reads a running clock', 13, 10, '$'
s_set:  db 'AH=06h sets an alarm two seconds ahead', 13, 10, '$'
s_twice: db 'a second AH=06h is refused while it is on', 13, 10, '$'
s_came: db 'INT 4Ah came within five seconds', 13, 10, '$'
s_time: db 'it came at the time that was set', 13, 10, '$'
s_once: db 'INT 4Ah came exactly once', 13, 10, '$'
s_off:  db 'AH=07h is accepted', 13, 10, '$'
s_again: db 'after AH=07h a new alarm is accepted', 13, 10, '$'
s_quiet: db 'an alarm switched off with AH=07h does not come', 13, 10, '$'
s_pass: db 'ALARM: PASS', 13, 10, '$'
s_fail: db 'ALARM: FAIL', 13, 10, '$'
count:  db 0
before: db 0
failed: db 0
ours:   db 0
want:   times 3 db 0            ; CL, CH (the word CX), DH
last:   dw 0
old4a:  dd 0
saved:  times 3 db 0
mask1:  db 0
mask2:  db 0
