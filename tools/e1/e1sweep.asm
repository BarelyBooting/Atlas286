; SPDX-License-Identifier: MIT
; E1SWEEP.COM (D229, the owner's AR-49 step 2): a read-only sweep of extended memory, for the E1 investigation (IOCHK on the first HIMEM boot after a
; power-off).  Run it first after a cold boot WITHOUT HIMEM.  It asks INT 15h AH=88h for the extended size, then for each 64 KB block from 1 MB up it
; prints "E1SWEEP block hhhhhh" (the block's physical address) on the console BEFORE it reads the block, and reads the block with INT 15h AH=87h into a
; 64 KB buffer in conventional memory, just above this program.  It never writes extended memory: every 87h call has extended memory as the SOURCE
; and the buffer as the destination.  If a parity error fires (NMI, IOCHK halt), the last block printed is the block being read.  At the end it
; prints "E1SWEEP full sweep clean, n blocks", or "E1SWEEP 87h error AH=hh at block hhhhhh" and stops.
; Build: nasm -f bin tools/e1/e1sweep.asm -o E1SWEEP.COM
        cpu 286
        org 0x100
start:
        mov ah, 0x88
        int 0x15                ; AX = KB of extended memory (no HIMEM loaded)
        mov [ext_kb], ax
        mov dx, s_start
        call puts
        mov ax, [ext_kb]
        call hex4
        mov dx, s_kb
        call puts
        mov ax, [ext_kb]
        add ax, 63
        mov cl, 6
        shr ax, cl              ; 64 KB blocks, a part block rounds up
        mov [nblk], ax
        mov ax, cs              ; the buffer: the 64 KB segment after this program's own (COM programs own all free memory)
        add ax, 0x1000
        mov [bufseg], ax
        xor dx, dx
        mov cx, 16
        mul cx                  ; DX:AX = the buffer's physical address
        mov [gdt + 0x18 + 2], ax    ; destination descriptor base 15-0
        mov [gdt + 0x18 + 4], dl    ; base 23-16
        mov word [gdt + 0x18], 0xFFFF
        mov byte [gdt + 0x18 + 5], 0x93
        mov word [gdt + 0x10], 0xFFFF   ; source descriptor: limit, access; its base is set per block
        mov byte [gdt + 0x10 + 5], 0x93
        mov byte [blkhi], 0x10      ; the first block: 100000h
        xor bp, bp              ; BP = blocks read
.next:  cmp bp, [nblk]
        jae .done
        mov dx, s_blk           ; print the address BEFORE the read
        call puts
        mov al, [blkhi]
        call hex2
        mov ax, 0
        call hex4
        mov dx, s_crlf
        call puts
        mov word [gdt + 0x10 + 2], 0    ; source base 15-0 = 0000h (64 KB aligned)
        mov al, [blkhi]
        mov [gdt + 0x10 + 4], al        ; source base 23-16
        mov ax, cs
        mov es, ax
        mov si, gdt
        mov cx, 0x8000          ; 32768 words = 64 KB; a part block at the top reads only what exists
        mov ax, bp
        mov dx, 64
        mul dx                  ; AX = KB below this block (within extended memory)
        mov dx, [ext_kb]
        sub dx, ax              ; DX = KB from this block to the top
        cmp dx, 64
        jae .full
        mov cl, 9
        shl dx, cl              ; KB -> words (x 512)
        mov cx, dx
.full:  mov ah, 0x87
        int 0x15
        jc .err
        test ah, ah
        jnz .err
        inc bp
        inc byte [blkhi]
        jmp .next
.err:   mov [err_ah], ah
        mov dx, s_err
        call puts
        mov al, [err_ah]
        call hex2
        mov dx, s_at
        call puts
        mov al, [blkhi]
        call hex2
        mov ax, 0
        call hex4
        mov dx, s_crlf
        call puts
        mov ax, 0x4C01
        int 0x21
.done:  mov dx, s_clean
        call puts
        mov ax, bp
        call hex4
        mov dx, s_blocks
        call puts
        mov ax, 0x4C00
        int 0x21

puts:   mov ah, 9               ; DS:DX, '$'-terminated
        int 0x21
        ret
hex4:   push ax                 ; AX as 4 hex digits
        mov al, ah
        call hex2
        pop ax
hex2:   push ax                 ; AL as 2 hex digits
        shr al, 4
        call hex1
        pop ax
hex1:   and al, 0x0F
        add al, '0'
        cmp al, '9'
        jbe .p
        add al, 7
.p:     mov dl, al
        mov ah, 2
        int 0x21
        ret

s_start db 'E1SWEEP (read-only, INT 15h 87h): extended memory $'
s_kb    db 'h KB', 13, 10, '$'
s_blk   db 'E1SWEEP block $'
s_crlf  db 13, 10, '$'
s_err   db 'E1SWEEP 87h error AH=$'
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_at    db 'h at block $'
%else
s_at    db 'h in block $'
%endif
s_clean db 'E1SWEEP full sweep clean, $'
s_blocks db 'h blocks', 13, 10, '$'
ext_kb  dw 0
nblk    dw 0
bufseg  dw 0
blkhi   db 0
err_ah  db 0
        align 16
gdt     times 48 db 0       ; INT 15h 87h: 0 null, 8 GDT alias, 10h source, 18h destination, 20h/28h BIOS code/stack (BIOS fills 8, 20h, 28h)
