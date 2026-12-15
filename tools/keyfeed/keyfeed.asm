; SPDX-License-Identifier: MIT
; KEYFEED.COM - scripted keystroke feeder TSR for testing the Atlas 286 BIOS (own code, D2).
;   KEYFEED script.key
; Loads the script, hooks INT 08h (timer, chained first) and INT 16h (chained, steps the feeder on
; AH=00/01/10/11), logs to KEYFEED.LOG in the current directory, goes resident.
; Keys are written into the BIOS keyboard ring (40:1A head, 40:1C tail, 40:80/82 bounds) only when it is
; empty, one key per timer tick at most. Shift-state bits in 40:17 are set while a modified key is pending.
; Build: nasm -f bin -o KEYFEED.COM keyfeed.asm      (286 instructions only)
cpu 286
bits 16
org 0x100

OPS_SIZE equ 6144
LOGMAX   equ 4000
FILEMAX  equ 15000
OP_END    equ 0
OP_KEY    equ 1
OP_WAIT   equ 2
OP_WS     equ 3
OP_LOG    equ 4
OP_REBOOT equ 5
OP_STATE  equ 6
OP_KEYHW  equ 7
OP_DUMP   equ 8

start:
    jmp loader

; ------------------------------------------------------------------ resident data
old08       dd 0
old16       dd 0
old28       dd 0
idle        db 0
indos       dd 0
psp         dw 0
handle      dw 0xFFFF
busy        db 0
done        db 0
holding     db 0
shift_save  db 0
opstate     db 0
pc          dw ops
t_start     dw 0
t_scan      dw 0
t_lastkey   dw 0xFFFF
fails       dw 0
logn        dw 0
saved_ss    dw 0
saved_sp    dw 0
saved_fl    dw 0
s_failws    db 'FAIL WAITSCREEN timeout: ', 0
s_okws      db 'ok WAITSCREEN: ', 0
s_endpass   db 'END PASS', 0
s_endfail   db 'END FAIL count=', 0
s_reboot    db 'REBOOT', 0
hwn         dw 0
hwi         dw 0
hwq         times 12 db 0
s_dump      db 'screen:', 0
s_state     db 'state shift/head/tail: ', 0
logbuf      times LOGMAX+8 db 0
            times 512 db 0
stack_top:
ops         times OPS_SIZE db 0

; ------------------------------------------------------------------ interrupt handlers
int08:
    pushf
    call far [cs:old08]
    pusha
    push ds
    push es
    push cs
    pop ds
    call step_wrap
    pop es
    pop ds
    popa
    iret

int16:
    cmp ah,1
    jbe .feed
    cmp ah,0x10
    je .feed
    cmp ah,0x11
    jne .pass
.feed:
    pusha
    push ds
    push es
    push cs
    pop ds
    call step_wrap
    pop es
    pop ds
    popa
.pass:
    jmp far [cs:old16]

; INT 28h: DOS idle (e.g. COMMAND.COM waiting for a line): InDOS is 1 but DOS calls are safe, so flush here
int28:
    pusha
    push ds
    push es
    push cs
    pop ds
    mov byte [idle],1
    call step_wrap
    mov byte [idle],0
    pop es
    pop ds
    popa
    jmp far [cs:old28]

step_wrap:
    cmp byte [busy],0
    jne .r
    mov byte [busy],1
    pushf
    pop word [saved_fl]
    mov [saved_ss],ss
    mov [saved_sp],sp
    cli
    cld                         ; the interrupted program may have DF set
    mov ax,cs
    mov ss,ax
    mov sp,stack_top
    call step
    cli
    mov ss,[saved_ss]
    mov sp,[saved_sp]
    push word [saved_fl]
    popf
    mov byte [busy],0
.r: ret

; ------------------------------------------------------------------ the feeder
step:
    call try_flush
    cmp byte [done],0
    jne .ret
    mov ax,0x40
    mov es,ax
.loop:
    call hold_check
    jc .ret
    mov bx,[pc]
    mov al,[bx]
    cmp al,OP_KEY
    jne .n1
    call op_key
    jmp .res
.n1:
    cmp al,OP_WAIT
    jne .n2
    call op_wait
    jmp .res
.n2:
    cmp al,OP_WS
    jne .n3
    call op_ws
    jmp .res
.n3:
    cmp al,OP_LOG
    jne .n4
    call op_log
    jmp .res
.n4:
    cmp al,OP_REBOOT
    jne .n5
    call op_reboot
    jmp .res
.n5:
    cmp al,OP_STATE
    jne .n6
    call op_state
    jmp .res
.n6:
    cmp al,OP_KEYHW
    jne .n7
    call op_keyhw
    jmp .res
.n7:
    cmp al,OP_DUMP
    jne .n8
    call op_dump
    jmp .res
.n8:
    call op_end
.res:
    jc .loop
.ret:
    ret

; CF=1: a key with shift bits is still pending, stop
hold_check:
    cmp byte [holding],0
    je .ok
    mov ax,[es:0x1A]
    cmp ax,[es:0x1C]
    jne .stop
    mov al,[shift_save]
    not al
    and [es:0x17],al
    mov byte [holding],0
.ok:
    clc
    ret
.stop:
    stc
    ret

; each op: BX = op pointer, ES = 40h. Returns CF=1 to go on with the next op, CF=0 to stop for now.
op_key:
    mov ax,[es:0x1A]
    cmp ax,[es:0x1C]
    jne .no
    mov dx,[es:0x6C]
    cmp dx,[t_lastkey]
    je .no
    mov [t_lastkey],dx
    mov cl,[bx+3]
    mov al,[es:0x17]
    not al
    and al,cl
    mov [shift_save],al
    or [es:0x17],cl
    or al,al
    jz .nh
    mov byte [holding],1
.nh:
    mov al,[bx+2]
    mov ah,[bx+1]
    mov di,[es:0x1C]
    mov [es:di],ax
    add di,2
    cmp di,[es:0x82]
    jb .nw
    mov di,[es:0x80]
.nw:
    mov [es:0x1C],di
    add word [pc],4
.no:
    clc
    ret

op_wait:
    mov dx,[es:0x6C]
    cmp byte [opstate],0
    jne .s
    mov [t_start],dx
    mov byte [opstate],1
.s: mov ax,dx
    sub ax,[t_start]
    cmp ax,[bx+1]
    jb .stop
    mov byte [opstate],0
    add word [pc],3
    stc
    ret
.stop:
    clc
    ret

; [OP_WS][timeout lo][hi][len][text]
op_ws:
    mov dx,[es:0x6C]
    cmp byte [opstate],0
    jne .s
    mov [t_start],dx
    mov byte [opstate],1
    mov ax,dx
    dec ax
    mov [t_scan],ax
.s: cmp dx,[t_scan]
    je .stop
    mov [t_scan],dx
    push dx
    call scan_screen
    pop dx
    jc .found
    mov ax,dx
    sub ax,[t_start]
    cmp ax,[bx+1]
    jb .stop
    inc word [fails]
    call log_start
    mov si,s_failws
    call log_asciiz
    jmp .txt
.found:
    call log_start
    mov si,s_okws
    call log_asciiz
.txt:
    lea si,[bx+4]
    xor ch,ch
    mov cl,[bx+3]
    call log_mem
    call log_crlf
    mov byte [opstate],0
    xor ah,ah
    mov al,[bx+3]
    add ax,4
    add [pc],ax
    stc
    ret
.stop:
    clc
    ret

op_log:
    call log_start
    lea si,[bx+2]
    xor ch,ch
    mov cl,[bx+1]
    call log_mem
    call log_crlf
    xor ah,ah
    mov al,[bx+1]
    add ax,2
    add [pc],ax
    stc
    ret

; hardware-path key: [OP_KEYHW][raw scan][flags: 2 shift, 4 ctrl, 8 alt, 80h E0-extended].
; Sends make/break codes through the 8042 (command D2h = write output buffer): raises IRQ1 and the
; byte appears at port 60h, so INT 09h handlers, port-60h pollers and the BIOS itself all see it.
op_keyhw:
    mov dx,[es:0x6C]
    cmp byte [opstate],0
    jne .send
    mov byte [opstate],1
    mov cl,[bx+2]
    mov di,hwq
    test cl,4
    jz .a
    mov byte [di],0x1D
    inc di
.a: test cl,8
    jz .b
    mov byte [di],0x38
    inc di
.b: test cl,2
    jz .c
    mov byte [di],0x2A
    inc di
.c: test cl,0x80
    jz .d
    mov byte [di],0xE0
    inc di
.d: mov al,[bx+1]
    mov [di],al
    inc di
    test cl,0x80
    jz .e
    mov byte [di],0xE0
    inc di
.e: or al,0x80
    mov [di],al
    inc di
    test cl,2
    jz .f
    mov byte [di],0xAA
    inc di
.f: test cl,8
    jz .g
    mov byte [di],0xB8
    inc di
.g: test cl,4
    jz .h
    mov byte [di],0x9D
    inc di
.h: sub di,hwq
    mov [hwn],di
    mov word [hwi],0
.send:
    cmp dx,[t_lastkey]
    je .stop
    in al,0x64
    test al,3
    jnz .stop
    mov [t_lastkey],dx
    mov al,0xD2
    out 0x64,al
    mov cx,0xFFFF
.w1: in al,0x64
    test al,2
    loopnz .w1
    mov si,[hwi]
    mov al,[hwq+si]
    out 0x60,al
    mov cx,0xFFFF
.w2: in al,0x64
    test al,2
    loopnz .w2
    inc word [hwi]
    mov ax,[hwi]
    cmp ax,[hwn]
    jb .stop
    mov byte [opstate],0
    add word [pc],3
.stop:
    clc
    ret

; DUMP: log the text screen (B800, page offset from 40:4E), trailing blanks trimmed, empty rows skipped
op_dump:
    call log_start
    mov si,s_dump
    call log_asciiz
    call log_crlf
    push es
    mov ax,0x40
    mov es,ax
    mov dx,[es:0x4E]
    mov ax,0xB800
    mov es,ax
    mov bp,25
.row:
    mov si,dx
    add si,158
    mov cx,80
.trim:
    mov al,[es:si]
    cmp al,' '
    ja .got
    sub si,2
    loop .trim
    jmp .next
.got:
    mov si,dx
.out:
    mov al,[es:si]
    cmp al,0x20
    jae .p
    mov al,'.'
.p: call logput
    add si,2
    loop .out
    call log_crlf
.next:
    add dx,160
    dec bp
    jnz .row
    pop es
    inc word [pc]
    stc
    ret

; LOGSTATE: log 40:17 shift flags, 40:1A head, 40:1C tail, 40:18 (diagnostic)
op_state:
    call log_start
    mov si,s_state
    call log_asciiz
    mov ax,[es:0x16]
    mov al,ah
    xor ah,ah
    call log_hex16
    mov al,' '
    call logput
    mov ax,[es:0x1A]
    call log_hex16
    mov al,' '
    call logput
    mov ax,[es:0x1C]
    call log_hex16
    call log_crlf
    inc word [pc]
    stc
    ret

op_end:
    call log_start
    cmp word [fails],0
    jne .f
    mov si,s_endpass
    call log_asciiz
    jmp .e
.f: mov si,s_endfail
    call log_asciiz
    mov ax,[fails]
    call log_hex16
.e: call log_crlf
    mov byte [done],1
    clc
    ret

op_reboot:
    mov dx,[es:0x6C]
    cmp byte [opstate],0
    jne .w
    mov byte [opstate],1
    mov [t_start],dx
    call log_start
    mov si,s_reboot
    call log_asciiz
    call log_crlf
.w: cmp word [logn],0
    je .go
    mov ax,dx
    sub ax,[t_start]
    cmp ax,36
    jb .stop
.go:
    cli
    mov ax,0x40
    mov ds,ax
    mov word [0x72],0x1234
    jmp 0xF000:0xFFF0
.stop:
    clc
    ret

; CF=1 if the BX op's text is on screen (B800 from the page offset in 40:4E, then B000)
scan_screen:
    push es
    mov ax,0x40
    mov es,ax
    mov di,[es:0x4E]
    mov ax,0xB800
    mov es,ax
    call scan_seg
    jc .r
    xor di,di
    mov ax,0xB000
    mov es,ax
    call scan_seg
.r: pop es
    ret

scan_seg:
    mov bp,2000
    mov ch,[bx+3]
.pos:
    lea si,[bx+4]
    mov dx,di
    mov cl,ch
.c: mov al,[si]
    cmp al,[es:di]
    jne .no
    inc si
    add di,2
    dec cl
    jnz .c
    stc
    ret
.no:
    mov di,dx
    add di,2
    dec bp
    jnz .pos
    clc
    ret

; ------------------------------------------------------------------ log (buffered, DOS-safe flush)
logput:
    mov di,[logn]
    cmp di,LOGMAX
    jae .r
    mov [logbuf+di],al
    inc di
    mov [logn],di
.r: ret

log_asciiz:
.l: lodsb
    or al,al
    jz .r
    call logput
    jmp .l
.r: ret

log_mem:
    jcxz .r
.l: lodsb
    call logput
    loop .l
.r: ret

log_hex16:
    mov cx,4
.d: rol ax,4
    push ax
    and al,0x0F
    add al,'0'
    cmp al,'9'
    jbe .p
    add al,7
.p: call logput
    pop ax
    loop .d
    ret

log_start:
    mov al,'['
    call logput
    push es
    mov ax,0x40
    mov es,ax
    mov ax,[es:0x6C]
    pop es
    call log_hex16
    mov al,']'
    call logput
    mov al,' '
    jmp logput

log_crlf:
    mov al,13
    call logput
    mov al,10
    jmp logput

; write the buffer to the log handle only when DOS is idle (InDOS = 0, critical-error flag = 0)
try_flush:
    cmp word [logn],0
    je .r
    cmp word [handle],0xFFFF
    je .r
    push es
    les di,[indos]
    cmp byte [idle],0
    jne .nd
    cmp byte [es:di],0
    jne .x
.nd:
    cmp byte [es:di-1],0
    jne .x
    sti
    mov ah,0x51
    int 0x21
    push bx
    mov bx,[psp]
    mov ah,0x50
    int 0x21
    mov bx,[handle]
    mov cx,[logn]
    mov dx,logbuf
    mov ah,0x40
    int 0x21
    mov word [logn],0
    mov bx,[handle]
    mov ah,0x68
    int 0x21
    pop bx
    mov ah,0x50
    int 0x21
    cli
.x: pop es
.r: ret

align 16
res_end:

; ------------------------------------------------------------------ transient: loader and script compiler
loader:
    cld
    mov [psp],cs
    mov si,0x81
.sk:
    lodsb
    cmp al,' '
    je .sk
    cmp al,9
    je .sk
    cmp al,13
    je usage
    dec si
    mov di,fname
.cp:
    lodsb
    cmp al,' '
    je .e
    cmp al,9
    je .e
    cmp al,13
    je .e
    stosb
    jmp .cp
.e: xor al,al
    stosb
    mov dx,fname
    mov ax,0x3D00
    int 0x21
    jc .eopen
    mov bx,ax
    mov dx,filebuf
    mov cx,FILEMAX
    mov ah,0x3F
    int 0x21
    jc .eread
    cmp ax,FILEMAX
    jae .ebig
    mov di,filebuf
    add di,ax
    mov byte [di],10
    mov byte [di+1],0
    mov ah,0x3E
    int 0x21
    jmp parse_start
.eopen:
    mov dx,m_open
    jmp fail0
.eread:
    mov dx,m_read
    jmp fail0
.ebig:
    mov dx,m_fbig
    jmp fail0

usage:
    mov dx,m_usage
    call puts
    mov ax,0x4C01
    int 0x21

; ---- parser helpers
skipws:
.l: mov al,[si]
    cmp al,' '
    je .n
    cmp al,9
    jne .r
.n: inc si
    jmp .l
.r: ret

skip1:
    mov al,[si]
    cmp al,' '
    je .n
    cmp al,9
    jne .r
.n: inc si
.r: ret

skipeol:
.l: mov al,[si]
    or al,al
    jz .r
    cmp al,0x1A
    je .r
    inc si
    cmp al,10
    jne .l
    inc word [lineno]
.r: ret

; case-insensitive keyword at SI (upper-case ASCIIZ at DX); ZF=1 and SI advanced when it matches a whole word
kw:
    push si
    mov bx,dx
.l: mov al,[bx]
    or al,al
    jz .end
    mov ah,[si]
    cmp ah,'a'
    jb .u
    cmp ah,'z'
    ja .u
    sub ah,32
.u: cmp al,ah
    jne .no
    inc bx
    inc si
    jmp .l
.end:
    mov al,[si]
    or al,al
    jz .yes
    cmp al,' '
    je .yes
    cmp al,9
    je .yes
    cmp al,13
    je .yes
    cmp al,10
    je .yes
    cmp al,0x1A
    je .yes
.no:
    pop si
    mov al,1
    test al,al
    ret
.yes:
    add sp,2
    xor ax,ax
    ret

; BX = text (ASCIIZ), DX = upper-case constant; ZF=1 if equal (ignoring case). Preserves SI, BX.
ieq:
    push si
    push bx
    mov si,dx
.l: mov al,[bx]
    cmp al,'a'
    jb .u
    cmp al,'z'
    ja .u
    sub al,32
.u: cmp al,[si]
    jne .no
    or al,al
    jz .yes
    inc bx
    inc si
    jmp .l
.no:
    mov al,1
    test al,al
.yes:
    pop bx
    pop si
    ret

; decimal number at SI -> AX (CF=1 if none or overflow)
getnum:
    xor cx,cx
    xor dx,dx
    mov byte [ngot],0
.l: mov al,[si]
    sub al,'0'
    cmp al,9
    ja .end
    mov dl,al
    mov ax,cx
    mov bx,10
    push dx
    mul bx
    pop dx
    jc .bad
    add ax,dx
    jc .bad
    mov cx,ax
    inc si
    mov byte [ngot],1
    jmp .l
.end:
    cmp byte [ngot],1
    jne .bad
    mov ax,cx
    clc
    ret
.bad:
    stc
    ret

; AL = ASCII 20h..7Eh -> AL scan, AH ascii, DL shift mask; CF=1 if not typeable
char_to_key:
    cmp al,0x20
    jb .bad
    cmp al,0x7E
    ja .bad
    mov ah,al
    sub al,0x20
    mov bx,asc_tab
    xlatb
    xor dl,dl
    test al,0x80
    jz .ok
    and al,0x7F
    mov dl,2
.ok:
    clc
    ret
.bad:
    stc
    ret

emit_key:
    cmp byte [curmode],0
    jne .hw
    mov byte [di],OP_KEY
    mov [di+1],al
    mov [di+2],ah
    mov [di+3],dl
    add di,4
    ret
.hw:
    mov byte [di],OP_KEYHW
    mov [di+1],al
    mov [di+2],dl
    add di,3
    ret

; ---- the compiler
%macro KW 2
    mov dx,%1
    call kw
    jne %%n
    jmp %2
%%n:
%endmacro

parse_start:
    mov si,filebuf
    mov di,ops
    mov word [lineno],1
    mov word [defto],1092
    mov byte [curmode],0
parse_line:
    call skipws
    mov al,[si]
    or al,al
    jnz .a
    jmp parse_done
.a: cmp al,0x1A
    jne .b
    jmp parse_done
.b: cmp al,13
    je .eol
    cmp al,10
    je .eol
    cmp al,';'
    je .eol
    cmp al,'#'
    je .eol
    cmp di,ops+OPS_SIZE-300
    jb .ok
    jmp err_big
.ok:
    KW k_text, do_text
    KW k_key, do_key
    KW k_wscreen, do_ws
    KW k_wait, do_wait
    KW k_log, do_log
    KW k_timeout, do_timeout
    KW k_reboot, do_reboot
    KW k_end, do_end
    KW k_rem, do_rem
    KW k_state, do_state
    KW k_mode, do_mode
    KW k_dump, do_dump
    jmp err_cmd
.eol:
    call skipeol
    jmp parse_line

do_mode:
    call skipws
    mov dx,k_hw
    call kw
    jne .b
    mov byte [curmode],1
    jmp .d
.b: mov dx,k_buf
    call kw
    jne .bad
    mov byte [curmode],0
.d: call skipeol
    jmp parse_line
.bad:
    jmp err_cmd

do_dump:
    mov byte [di],OP_DUMP
    inc di
    call skipeol
    jmp parse_line

do_state:
    mov byte [di],OP_STATE
    inc di
    call skipeol
    jmp parse_line

do_rem:
    call skipeol
    jmp parse_line

do_text:
    call skip1
.c: mov al,[si]
    cmp al,13
    je .d
    cmp al,10
    je .d
    or al,al
    je .d
    cmp al,0x1A
    je .d
    inc si
    call char_to_key
    jc .bad
    call emit_key
    jmp .c
.d: call skipeol
    jmp parse_line
.bad:
    jmp err_char

do_wait:
    call skipws
    call getnum
    jc .bad
    mov byte [di],OP_WAIT
    mov [di+1],ax
    add di,3
    call skipeol
    jmp parse_line
.bad:
    jmp err_num

do_timeout:
    call skipws
    call getnum
    jc .bad
    mov [defto],ax
    call skipeol
    jmp parse_line
.bad:
    jmp err_num

do_reboot:
    mov byte [di],OP_REBOOT
    inc di
    call skipeol
    jmp parse_line

do_end:
    mov byte [di],OP_END
    inc di
    call skipeol
    jmp parse_line

; CX = length of the rest of the line at SI (to CR/LF/0/1A)
linelen:
    xor cx,cx
    mov bx,si
.l: mov al,[bx]
    cmp al,13
    je .r
    cmp al,10
    je .r
    or al,al
    je .r
    cmp al,0x1A
    je .r
    inc bx
    inc cx
    jmp .l
.r: ret

do_ws:
    call skip1
    call linelen
    jcxz .bad
    cmp cx,200
    ja .bad
    mov byte [di],OP_WS
    mov ax,[defto]
    mov [di+1],ax
    mov [di+3],cl
    add di,4
    rep movsb
    call skipeol
    jmp parse_line
.bad:
    jmp err_text

do_log:
    call skip1
    call linelen
    cmp cx,200
    ja .bad
    mov byte [di],OP_LOG
    mov [di+1],cl
    add di,2
    rep movsb
    call skipeol
    jmp parse_line
.bad:
    jmp err_text

; KEY [Alt+|Ctrl+|Shift+]...name
do_key:
    call skipws
    mov bx,tokbuf
    xor cx,cx
.t: mov al,[si]
    cmp al,' '
    je .te
    cmp al,9
    je .te
    cmp al,13
    je .te
    cmp al,10
    je .te
    or al,al
    je .te
    cmp al,0x1A
    je .te
    cmp cx,30
    jae .bad
    mov [bx],al
    inc bx
    inc si
    inc cx
    jmp .t
.te:
    mov byte [bx],0
    or cx,cx
    jz .bad
    call skipeol
    mov byte [modmask],0
    mov bx,tokbuf
.m: mov bp,bx
.f: mov al,[bp]
    or al,al
    jz .nomod
    cmp al,'+'
    jne .fn
    cmp bp,bx
    je .fn
    cmp byte [bp+1],0
    je .fn
    jmp .plus
.fn:
    inc bp
    jmp .f
.plus:
    mov byte [bp],0
    mov dx,k_alt
    call ieq
    jne .a1
    or byte [modmask],8
    jmp .nx
.a1:
    mov dx,k_ctrl
    call ieq
    jne .a2
    or byte [modmask],4
    jmp .nx
.a2:
    mov dx,k_shift
    call ieq
    jne .bad
    or byte [modmask],2
.nx:
    lea bx,[bp+1]
    jmp .m
.nomod:
    ; BX = key name
    cmp byte [bx+1],0
    jne .named
    mov al,[bx]                 ; single character
    cmp byte [modmask],0
    je .sc
    cmp al,'A'
    jb .sc
    cmp al,'Z'
    ja .sc
    or al,0x20                  ; modified letter: look the lower-case one up
.sc:
    call char_to_key
    jc .bad
    mov [kr],al
    mov [ka0],ah
    mov [ks],al
    mov [ka],ah
    mov [km],dl
    jmp .apply
.named:
    mov bp,keytab
.k: cmp byte [bp],0
    je .bad
    mov dx,bp
    call ieq
    je .kf
.sn:
    inc bp
    cmp byte [bp-1],0
    jne .sn
    add bp,2
    jmp .k
.kf:
.sf:
    inc bp
    cmp byte [bp-1],0
    jne .sf
    mov al,[bp]
    mov [kr],al
    mov [ks],al
    mov al,[bp+1]
    mov [ka],al
    mov [ka0],al
    mov byte [km],0
.apply:
    mov al,[modmask]
    or [km],al
    cmp byte [ka],0
    jne .nf
    mov al,[ks]
    cmp al,0x3B
    jb .fin
    cmp al,0x44
    ja .fin
    test byte [modmask],8
    jz .c1
    add al,0x2D
    jmp .sv
.c1:
    test byte [modmask],4
    jz .c2
    add al,0x23
    jmp .sv
.c2:
    test byte [modmask],2
    jz .fin
    add al,0x19
.sv:
    mov [ks],al
    jmp .fin
.nf:
    mov al,[ka]
    or al,0x20
    cmp al,'a'
    jb .nl
    cmp al,'z'
    ja .nl
    test byte [modmask],8
    jz .l1
    mov byte [ka],0
    jmp .fin
.l1:
    test byte [modmask],4
    jz .l2
    and byte [ka],0x1F
    jmp .fin
.l2:
    test byte [modmask],2
    jz .fin
    and byte [ka],0xDF
    jmp .fin
.nl:
    cmp byte [ks],0x0F
    jne .fin
    test byte [modmask],2
    jz .fin
    mov byte [ka],0
.fin:
    mov al,[ks]
    mov ah,[ka]
    mov dl,[km]
    cmp byte [curmode],0
    je .em
    mov al,[kr]
    cmp byte [ka0],0
    jne .em
    cmp al,0x47
    jb .em
    cmp al,0x53
    ja .em
    or dl,0x80
.em:
    call emit_key
    jmp parse_line
.bad:
    jmp err_key

; ---- errors
err_cmd:  mov dx,m_cmd
    jmp fail
err_char: mov dx,m_char
    jmp fail
err_num:  mov dx,m_num
    jmp fail
err_key:  mov dx,m_key
    jmp fail
err_text: mov dx,m_text
    jmp fail
err_big:  mov dx,m_big
    jmp fail

fail:
    push dx
    mov dx,m_pre
    call puts
    pop dx
    call puts
    mov dx,m_line
    call puts
    mov ax,[lineno]
    call putdec
    mov dx,m_crlf
    call puts
    mov ax,0x4C01
    int 0x21
fail0:
    push dx
    mov dx,m_pre
    call puts
    pop dx
    call puts
    mov dx,fname
    call putz
    mov dx,m_crlf
    call puts
    mov ax,0x4C01
    int 0x21

puts:
    mov ah,9
    int 0x21
    ret

putz:
    mov si,dx
.l: lodsb
    or al,al
    jz .r
    mov dl,al
    mov ah,2
    int 0x21
    jmp .l
.r: ret

putdec:
    xor cx,cx
    mov bx,10
.d: xor dx,dx
    div bx
    push dx
    inc cx
    or ax,ax
    jnz .d
.p: pop dx
    add dl,'0'
    mov ah,2
    int 0x21
    loop .p
    ret

; ---- install
parse_done:
    mov byte [di],OP_END
    inc di
    mov [opsend],di
    mov ah,0x34
    int 0x21
    mov [indos],bx
    mov [indos+2],es
    push cs
    pop es
    mov dx,logname
    mov ax,0x3D01
    int 0x21
    jnc .have
    mov dx,logname
    xor cx,cx
    mov ah,0x3C
    int 0x21
    jc .nolog
    jmp .set
.have:
    mov bx,ax
    mov ax,0x4202
    xor cx,cx
    xor dx,dx
    int 0x21
    mov ax,bx
.set:
    mov [handle],ax
.nolog:
    call log_start
    mov si,s_load
    call log_asciiz
    mov si,fname
    call log_asciiz
    call log_crlf
    call try_flush
    mov ax,0x3508
    int 0x21
    mov [old08],bx
    mov [old08+2],es
    mov ax,0x3516
    int 0x21
    mov [old16],bx
    mov [old16+2],es
    push cs
    pop es
    mov ax,0x3528
    int 0x21
    mov [old28],bx
    mov [old28+2],es
    push cs
    pop es
    mov ax,0x2528
    mov dx,int28
    int 0x21
    mov ax,0x2508
    mov dx,int08
    int 0x21
    mov ax,0x2516
    mov dx,int16
    int 0x21
    mov dx,m_ok
    call puts
    mov ax,[opsend]
    sub ax,ops
    call putdec
    mov dx,m_ok2
    call puts
    mov dx,res_end+15
    mov cl,4
    shr dx,cl
    mov ax,0x3100
    int 0x21

s_load  db 'KEYFEED loaded script ', 0
m_pre   db 'KEYFEED: $'
m_line  db ' at line $'
m_crlf  db 13,10,'$'
m_cmd   db 'unknown command$'
m_char  db 'character not typeable$'
m_num   db 'bad number$'
m_key   db 'bad KEY$'
m_text  db 'bad or missing text$'
m_big   db 'script too big$'
m_open  db 'cannot open $'
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
m_read  db 'cannot read $'
%else
m_read  db 'Read error: $'
%endif
m_fbig  db 'script file too big $'
m_usage db 'usage: KEYFEED script.key',13,10,'$'
m_ok    db 'resident, script compiled to $'
m_ok2   db ' bytes of ops, log KEYFEED.LOG',13,10,'$'
logname db 'KEYFEED.LOG',0
k_text    db 'TEXT',0
k_key     db 'KEY',0
k_wscreen db 'WAITSCREEN',0
k_wait    db 'WAIT',0
k_log     db 'LOG',0
k_timeout db 'TIMEOUT',0
k_reboot  db 'REBOOT',0
k_end     db 'END',0
k_rem     db 'REM',0
k_mode    db 'MODE',0
k_hw      db 'HW',0
k_buf     db 'BUF',0
k_dump    db 'DUMP',0
k_state   db 'LOGSTATE',0
k_alt     db 'ALT',0
k_ctrl    db 'CTRL',0
k_shift   db 'SHIFT',0

keytab:
    db 'ENTER',0,0x1C,0x0D
    db 'RETURN',0,0x1C,0x0D
    db 'ESC',0,0x01,0x1B
    db 'ESCAPE',0,0x01,0x1B
    db 'TAB',0,0x0F,0x09
    db 'BACKSPACE',0,0x0E,0x08
    db 'SPACE',0,0x39,0x20
    db 'F1',0,0x3B,0
    db 'F2',0,0x3C,0
    db 'F3',0,0x3D,0
    db 'F4',0,0x3E,0
    db 'F5',0,0x3F,0
    db 'F6',0,0x40,0
    db 'F7',0,0x41,0
    db 'F8',0,0x42,0
    db 'F9',0,0x43,0
    db 'F10',0,0x44,0
    db 'UP',0,0x48,0
    db 'DOWN',0,0x50,0
    db 'LEFT',0,0x4B,0
    db 'RIGHT',0,0x4D,0
    db 'PGUP',0,0x49,0
    db 'PGDN',0,0x51,0
    db 'HOME',0,0x47,0
    db 'END',0,0x4F,0
    db 'INS',0,0x52,0
    db 'DEL',0,0x53,0
    db 0

; ASCII 20h..7Eh -> scan code, bit 7 = needs Shift (US layout)
asc_tab:
    db 0x39,0x82,0xA8,0x84,0x85,0x86,0x88,0x28,0x8A,0x8B,0x89,0x8D,0x33,0x0C,0x34,0x35
    db 0x0B,0x02,0x03,0x04,0x05,0x06,0x07,0x08,0x09,0x0A
    db 0xA7,0x27,0xB3,0x0D,0xB4,0xB5,0x83
    db 0x9E,0xB0,0xAE,0xA0,0x92,0xA1,0xA2,0xA3,0x97,0xA4,0xA5,0xA6,0xB2,0xB1,0x98,0x99,0x90,0x93,0x9F,0x94,0x96,0xAF,0x91,0xAD,0x95,0xAC
    db 0x1A,0x2B,0x1B,0x87,0x8C,0x29
    db 0x1E,0x30,0x2E,0x20,0x12,0x21,0x22,0x23,0x17,0x24,0x25,0x26,0x32,0x31,0x18,0x19,0x10,0x13,0x1F,0x14,0x16,0x2F,0x11,0x2D,0x15,0x2C
    db 0x9A,0xAB,0x9B,0xA9

lineno  dw 0
defto   dw 0
opsend  dw 0
modmask db 0
ngot    db 0
curmode db 0
kr      db 0
ka0     db 0
ks      db 0
ka      db 0
km      db 0
fname   times 80 db 0
tokbuf  times 40 db 0
loader_end:
filebuf equ loader_end
