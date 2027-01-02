; SPDX-License-Identifier: MIT
; Atlas 286 (universal) M3: CMOS/RTC (own code, standard AT map, public conventions).
; Map: 0Eh diag, 0Fh shutdown, 10h floppy A/B nibbles (0 none,1 360K,2 1.2M,3 720K,4 1.44M,5 2.88M), 12h/19h/1Ah HDD type,
; 14h equipment, 15-16h base KB, 17-18h ext KB (config), 1Bh-23h drive-47 table, 2Eh/2Fh checksum (hi,lo) over 10h-2Dh,
; 30-31h ext KB measured by POST (outside checksum), 32h century.
; ATLAS EXTENDED RANGE 38h-3Fh (docs/M3.md): 38h signature A2h, 39h bits 1-0 boot order (0 C:,A: / 1 A:,C: / 2 C: only /
; 3 B:,C:), 3Ah bit 0 POST (0 quick / 1 thorough), 39h bits 7-2 and 3Ah bits 5-1 the Setup password (setup.asm, 0 = none), 3Bh bit 0 NUM LOCK at boot, bit 1 beep,
; bit 2 IDE channel, bit 3 floppy swap, bits 6-4 top of base memory, bit 7 = 1 no geometry from the partition table (partgeo.inc), 3Ch bits 2-0 COM1 rate (serial.asm), bits 4-3 and 38h bits 4-3 the settings of 0.96 (SET97_ON, rom.asm), bit 5 no block mode (int13.asm), bits 7-6 MFM type set by hand (mfm.inc), 3Dh boot and test options (setup.asm), 3Eh/3Fh checksum (hi,lo) over 38h-3Dh.
; All edits go through a RAM shadow of the 128 bytes at 0000:0800 and are written back only by cmos_commit.
SHB     equ 0x800
%macro DMOFF 0                  ; RED-case switch: a build that ignores the RTC data-mode bit
%ifdef BUG_IGNORE_DM
        and dl, 0xFB
%endif
%endmacro

cmos_wr:                        ; AL = reg, AH = value (NMI stays masked: used in POST and Setup; real mode only)
%ifndef M19_NO_CMOSIF
        or al, 0x80
        pushf                   ; issue 12: as cmos_rd (svc.asm). Here the byte went to the wrong register
        cli
        call cmos_wr_off
        POPF_I
        ret
%endif
cmos_wr_off:                    ; the same for a caller with interrupts off: no flags saved or loaded, so it is right in ext_probe's protected-mode window too
        or al, 0x80
        out 0x70, al
        jmp short $+2
        mov al, ah
        out 0x71, al
        ret

cmos_load:                      ; CMOS 00-7F -> shadow; clobbers AX, CX, DI
        push es
        xor ax, ax
        mov es, ax
        mov di, SHB
        xor cx, cx
        cld
.l:     mov al, cl
        call cmos_rd
        stosb
        inc cl
        cmp cl, 0x80
        jb .l
        call rtc_norm
        pop es
        ret

sum_range:                      ; ES=0, SI = start, CX = count -> AX = 16-bit sum
        xor ax, ax
        xor dx, dx
.l:     mov dl, [es:si]
        add ax, dx
        inc si
        loop .l
        ret

cmos_sums:                      ; recompute both checksums in the shadow (ES=0)
%ifndef BUG_NOSUM              ; RED-case switch: a save that skips the checksum
        mov si, SHB + 0x10
%ifdef BUG_M15_C22_SUMDOM      ; RED fixture (tests/test_m15_c22.py K1): the sum runs one byte past its domain 10h-2Dh
        mov cx, 0x1F
%else
        mov cx, 0x1E
%endif
        call sum_range
        mov [es:SHB + 0x2E], ah
        mov [es:SHB + 0x2F], al
        mov si, SHB + 0x38
        mov cx, 6
        call sum_range
        mov [es:SHB + 0x3E], ah
        mov [es:SHB + 0x3F], al
%endif
        ret

; M15 C22 (M15Q-08 YES, D79; switch M15_NO_C22): every board declares a CMOS profile, ATLAS_FOREIGN_CMOS (the CMOS is another BIOS's: Atlas writes only the bits D38 and its
; two amendments give it) or ATLAS_OWN_CMOS (every byte 0Eh, 10h-3Fh is Atlas's). On a foreign board cmos_commit is driven by c22_own, one owned-bit mask per register from 0Eh.
%ifndef M15_NO_C22
%ifdef BUG_M15_C22_NOPROFILE   ; RED fixture (tests/test_m15_c22.py B1): a board directory that declares no profile
%undef ATLAS_FOREIGN_CMOS
%undef ATLAS_OWN_CMOS
%endif
%ifdef ATLAS_FOREIGN_CMOS
%ifdef ATLAS_OWN_CMOS
%error "M15 C22: the board declares both CMOS profiles (ATLAS_FOREIGN_CMOS and ATLAS_OWN_CMOS)"
%endif
%define M15_C22
%elifndef ATLAS_OWN_CMOS
%error "M15 C22: the board declares no CMOS profile (ATLAS_FOREIGN_CMOS or ATLAS_OWN_CMOS in boards/<b>/profile.inc)"
%endif
%endif
; M18 AR-9 (gap audit SV-24, D174; tools/m18_changes.json): on an own-CMOS board POST sets 0Eh bit 7 (RTC lost power) and bit 6 (checksum bad).
; Never on a foreign-CMOS board (the PB686): 0Eh is not Atlas's there (D38/C22). Bits 5-2 are not in 1.0.
%ifdef ATLAS_OWN_CMOS
%ifndef M18_NO_AR9
%define AR9_ON
%endif
%endif

; M17 S2 (D122 item 7, D126, D128; switch M17_NO_S2MARK): the signature 38h names the kind of build that last saved the Atlas range, A2h release, A3h development.
; Both kinds accept both (cmos_post, memtest_post). A release POST that finds A3h with a valid 38h-3Dh sum and the ROM monitor On turns only the monitor Off.
; 0.96: that last step only with -DATLAS_MONITOR. Without the monitor no POST or Setup code acts on 3Dh bits 0 and 1; the defaults still write what they wrote.
%ifndef M17_NO_S2MARK
%ifdef RELEASE_BUILD
ATL_SIG equ 0xA2
%elifdef BUG_M17_S2_DEVSIG
ATL_SIG equ 0xA2                ; RED fixture: the development build saves the release signature
%else
ATL_SIG equ 0xA3
%endif
%endif

cmos_commit:                    ; shadow -> CMOS 0Eh, 10h-3Fh with fresh checksums (never 00-0D, never 0Fh)
        push es
        xor ax, ax
        mov es, ax
%ifdef SET97_ON
%ifndef BUG_S97_SIGLOST         ; RED fixture: a save drops the two settings in 38h
        mov al, [es:SHB + 0x38]
        and al, S97_WC | S97_PAU        ; 0.96: two settings live beside the signature
        or al, ATL_SIG
        mov [es:SHB + 0x38], al
%else
        mov byte [es:SHB + 0x38], ATL_SIG
%endif
%elifndef M17_NO_S2MARK
        mov byte [es:SHB + 0x38], ATL_SIG       ; M17 S2: every save names its build kind (the range is valid on every path that saves: cmos_post sets 38h first)
%endif
%ifdef BUG_COMMIT_FOREIGN
        mov byte [es:SHB + 0x12], 0     ; RED fixture: a save that damages a byte it does not own
%endif
%ifdef M15_C22
; M15 C22. Pass 1: every bit Atlas does not own is taken from CMOS as it is NOW into the shadow (a value read at Setup entry, or a default, never goes back over the board
; BIOS's bits, and the checksums below are summed over the bytes as they really are: 2Eh/2Fh cover foreign bytes, edge case 22). Pass 2, after the sums: only registers with an
; owned bit are written, in ascending order, so each checksum is written after its whole domain (an interrupted save leaves the old settings valid until a domain byte changes,
; and a mixed domain fails the POST check, edge case 25). A partly owned register (34h) is written only when it differs from CMOS.
        mov bx, FIRST_OWN
.r:     mov ah, [cs:bx + c22_own - FIRST_OWN]
        cmp ah, 0xFF
        je .rn
%ifndef BUG_M15_C22_NOREFRESH  ; RED fixture: the sums and the writes take the stale shadow copy of a foreign bit
        mov al, bl
        call cmos_rd            ; AL = the register now
        xor al, [es:bx + SHB]
        not ah
        and al, ah              ; the not-owned bits where the shadow differs
        xor [es:bx + SHB], al
%endif
.rn:    inc bx
        cmp bl, 0x40
        jb .r
%ifdef BUG_M15_C22_SUMFIRST    ; RED fixture: the checksums written before their domains
        call cmos_sums
        mov bl, 0x2E
        call .one
        mov bl, 0x2F
        call .one
        mov bl, 0x3E
        call .one
        mov bl, 0x3F
        call .one
%endif
        call cmos_sums
        mov bx, FIRST_OWN
.w:     mov ah, [cs:bx + c22_own - FIRST_OWN]
        test ah, ah
        jz .nx
        inc ah
        jz .wr                  ; FFh: the whole register is Atlas's
        mov al, bl
        call cmos_rd
%ifndef BUG_M15_U_ALWAYS34
        cmp al, [es:bx + SHB]
        je .nx                  ; partly owned and nothing differs: no write at all
%endif
.wr:    call .one
.nx:    inc bx
%ifdef BUG_CMOS_HIIDX
        cmp bl, 0x41            ; RED fixture (M13 tier B): one register too far (index 40h; c22_own has an entry for it in this build)
%else
        cmp bl, 0x40
%endif
        jb .w
        pop es
        ret
.one:   mov ah, [es:bx + SHB]
        mov al, bl
        jmp cmos_wr
FIRST_OWN equ 0x0E
; c22_own: the owned-bit mask of each CMOS register from 0Eh (docs/ATLAS286-DESIGN-2026-10-09.md section 4 carries the same table; tests/test_m15_c22.py D1 compares them).
; 00h = not Atlas's (never written, read back before the sums), FFh = Atlas's, 01h = 34h, CPU speed bit only (D77 (a), D78 (4); A1 builds only).
%ifdef BUG_M15_U_FULLCOMMIT
%define C22_ALL                 ; RED fixtures: the pre-C2.2 commit (every register written from the shadow)
%endif
%ifdef BUG_FOREIGN_OVERWRITE
%define C22_ALL                 ; the pre-M11b behaviour in full: the defaults overwrite the Phoenix bytes AND the save writes them
%endif
%ifdef BUG_FOREIGN_MEASURED
%define C22_ALL
%endif
%ifdef C22_ALL
c22_own: db 0xFF, 0x00          ; 0Eh written, 0Fh never (as before C2.2)
        times 0x30 db 0xFF
%else
c22_own: db 0x00, 0x00          ; 0Eh diagnostic status, 0Fh shutdown code (a protocol byte written directly by ext_probe, mt_pm and INT 15h 87h, never by a save)
        db 0xFF                 ; 10h floppy types
%ifdef BUG_COMMIT_FOREIGN
        db 0x00, 0xFF, 0x00     ; RED fixture: 12h (the Phoenix hard-disk types) marked Atlas's in source only
%else
        db 0x00, 0x00, 0x00     ; 11h-13h
%endif
        times 5 db 0xFF         ; 14h-18h equipment, base KB, extended KB
        times 0x15 db 0x00      ; 19h-2Dh the board BIOS's hard-disk type and user table
        times 5 db 0xFF         ; 2Eh/2Fh checksum, 30h/31h measured extended KB, 32h century
        db 0x00                 ; 33h
%ifdef M15_A1
%ifdef BUG_M15_U_34WHOLE
        db 0xFF                 ; RED fixture: the whole shadow byte goes back
%else
        db 0x01                 ; 34h bit 0 only
%endif
%else
        db 0x00                 ; 34h: no speed field without A1
%endif
        times 3 db 0x00         ; 35h-37h
        times 8 db 0xFF         ; 38h-3Fh the Atlas range and its checksum
%endif
%ifdef BUG_CMOS_HIIDX
        db 0xFF
%endif
%else
        call cmos_sums
        mov ah, [es:SHB + 0x0E]
        mov al, 0x0E
        call cmos_wr
        mov bl, 0x10
        xor bh, bh
.w:
%ifdef ATLAS_FOREIGN_CMOS      ; M15 L0 (review M-2): no longer under M15_A1, so the A1 fallback keeps it. M15 A1 (D77 R2, the narrow C2.2): on the PB686 33h-37h are the board BIOS's (outside both checksums: nothing in the 10h-2Dh sum is skipped). 33h, 35h, 36h, 37h
%ifndef BUG_M15_U_FULLCOMMIT   ; are never written. 34h is written only when its bit 0 (the CPU speed, Setup's own field) differs from what is in CMOS NOW, and then only that bit: bits 7-1 are
        cmp bl, 0x33           ; taken from the live byte, not from the shadow, so a stale shadow cannot change them.
        jb .wr
        cmp bl, 0x37
        ja .wr
        cmp bl, 0x34
        jne .nx
        push dx
        mov al, 0x34
        call cmos_rd            ; AL = the byte in CMOS now
        mov dl, al
%ifdef BUG_M15_U_34WHOLE
        mov ah, [es:bx + SHB]   ; RED fixture: the whole shadow byte goes back
%else
        and al, 0xFE
        mov ah, [es:bx + SHB]
        and ah, 1
        or ah, al
%endif
%ifndef BUG_M15_U_ALWAYS34
        cmp ah, dl
        je .n34         ; nothing differs: no write at all
%endif
        mov al, 0x34
        call cmos_wr
.n34:   pop dx
        jmp short .nx
.wr:
%endif
%endif
        mov ah, [es:bx + SHB]
        mov al, bl
        call cmos_wr
.nx:    inc bl
%ifdef BUG_CMOS_HIIDX
        cmp bl, 0x41            ; RED fixture (M13 tier B): the commit runs one register too far and writes index 40h (on the PB686 an alias of 00h, the RTC seconds)
%else
        cmp bl, 0x40            ; M13: never past 3Fh. The PB686 RTC has 64 bytes; 40h-7Fh read as 00h-3Fh except 41h (MEASURED on iron 2026-10-10, boards/pb686/profile.inc: not a proven alias)
%endif
        jb .w
        pop es
        ret
%endif

; M11b (D38) CMOS OWNERSHIP RULE. On a board whose CMOS belongs to another BIOS (ATLAS_FOREIGN_CMOS, the PB686) Atlas modifies only the bytes it owns:
; 10h (floppy types), 14h-18h (equipment, base/extended KB), 2Eh/2Fh (its checksum), 30h/31h (measured extended KB), 32h (century) and 38h-3Fh (its own range).
; NOT owned there, and never written by Load defaults or the measured-values path: 0Eh, 11h-13h, 19h-2Dh (the stock Phoenix hard-disk type and user table) and 33h-37h.
; Every other board owns all of 0Eh and 10h-3Fh. docs/M11b.md has the table per byte; tests/test_m11b.py derives it from the running image.
%define DRV_OURS                ; the hard-disk type defaults (def_drv) are written on boards that own those bytes
%ifdef ATLAS_FOREIGN_CMOS
%undef DRV_OURS
%endif
%ifdef BUG_FOREIGN_OVERWRITE    ; RED fixture: the pre-M11b behaviour on a foreign-CMOS board (Load defaults overwrites 0Eh, 11h-13h, 19h-2Dh)
%define DRV_OURS
%endif
cmos_defaults:                  ; shadow 0Eh,10h-3Fh to defaults; keeps the measured fields 14h-18h, 30h, 31h
        push es
        xor ax, ax
        mov es, ax
%ifndef BUG_M17_CENTURY         ; RED fixture (M17, review s7): the century is reset to 20h with the other defaults, although the screen says the clock is kept
%ifndef M17_NO_CENTURY          ; M16 configuration (tools/m17_changes.json): the M16 code, the century reset to 20h, and lost power writes no century of its own
        mov al, [es:SHB + 0x32] ; M17: the century belongs to the clock, which Load defaults and the bad-checksum POST keep. A real century (19h, 20h, 21h) survives
        push ax                 ; the defaults; anything else gets the default 20h. The lost-power path sets its own reset date (2026) and century after this
%endif
%endif
%ifdef BUG_FD06_KEEPDEF
        mov al, [es:SHB + 0x3B]         ; RED fixture (M18 FD-06): 3Bh bit 2 (Primary IDE channel None) kept through the defaults
        push ax
%endif
%ifdef M19_TOPCODE
        mov al, [es:SHB + 0x3B]         ; M19: 3Bh bits 6-4 are the top of base memory, POST's, kept through the defaults
        push ax
%endif
%ifdef DRV_OURS
%ifdef AR9_ON
        and byte [es:SHB + 0x0E], 0xC0  ; M18 AR-9: bits 7-6 are POST's status of this boot, kept by Load defaults; bits 5-0 cleared as before
%else
        mov byte [es:SHB + 0x0E], 0
%endif
%endif
        mov bl, 0x10
        xor bh, bh
.z:
%ifndef DRV_OURS
        cmp bl, 0x10
        je .zero                ; 10h floppy types: ours
        cmp bl, 0x2E
        jb .skip                ; 11h-2Dh: not ours here (14h-18h are kept below on every board)
        cmp bl, 0x30
        jb .zero                ; 2Eh/2Fh: our checksum
%endif
        cmp bl, 0x14
        jb .zero
        cmp bl, 0x18
        jbe .skip
        cmp bl, 0x30
        je .skip
        cmp bl, 0x31
        je .skip
%ifdef ATLAS_FOREIGN_CMOS      ; 33h-37h belong to the board's own BIOS (PB686: 34h bit 0 = CPU speed; M5, unchanged by M11b)
        cmp bl, 0x33
        jb .zero
        cmp bl, 0x37
        jbe .skip
%endif
.zero:  mov byte [es:bx + SHB], 0
.skip:  inc bl
        cmp bl, 0x40
        jb .z
%ifdef M15_A1
%ifdef ATLAS_FOREIGN_CMOS      ; D78 decision 4, the SECOND D38 amendment (the first was the Setup speed field): the defaults, Setup's Load defaults and the POST path that loads defaults (RTC lost power,
%ifndef BUG_M15_U_DEFNOT       ; standard checksum bad), set CMOS 34h bit 0 = FAST. Bit 0 ONLY: bits 7-1 of 34h and 33h, 35h-37h are the board BIOS's and stay as they are. The POST case also makes
%ifdef BUG_M15_U_DEFWHOLE      ; the lost-power default outlive that one boot (both signals are one-shot: cmos_post re-stamps the checksum and a read of register D sets the valid-RAM bit again).
        mov byte [es:SHB + 0x34], 1     ; RED fixture: the whole byte
%else
        or byte [es:SHB + 0x34], 1
%endif
%endif
%endif
%endif
        mov si, def_tab
        call def_apply
%ifdef DRV_OURS
        mov si, def_drv
        call def_apply
%endif
%ifdef RELEASE_BUILD
        mov si, def_rel
        call def_apply
%endif
%ifdef M19_TOPCODE
        pop ax
%ifndef BUG_M19_DEFAULTS_DROP           ; RED fixture: Load defaults clears the top of base memory (3Bh bits 6-4)
        and al, 0x70
        or [es:SHB + 0x3B], al
%endif
%endif
%ifdef BUG_FD06_KEEPDEF
        pop ax
        and al, 4
        or [es:SHB + 0x3B], al
%endif
%ifndef BUG_M17_CENTURY
%ifndef M17_NO_CENTURY
        pop ax
        cmp al, 0x19
        je .cent
        cmp al, 0x20
        je .cent
        cmp al, 0x21
        jne .cdef
.cent:  mov [es:SHB + 0x32], al
.cdef:
%endif
%endif
        pop es
        ret
def_apply:                      ; ES=0, SI = a table of (register, value) pairs ended by FFh -> shadow
        xor bh, bh
.t:     cs lodsb
        cmp al, 0xFF
        je .e
        mov bl, al
        cs lodsb
        mov [es:bx + SHB], al
        jmp .t
.e:     ret
%ifndef BUG_NODEF144
%ifndef M17_NO_FPS1
def_tab: db 0x3D, 0x40, 0x10, 0x40, 0x32, 0x20, 0x38, 0xA2, 0xFF   ; M17 FPS-1 (D154, Fable review 1 I-b I2): 3Dh bit 6 = the floppy step test at cold boot On; the rest as M11 (D33) below
%else
def_tab: db 0x10, 0x40, 0x32, 0x20, 0x38, 0xA2, 0xFF   ; M11 (D33): drive A: 1.44 MB (high nibble 4), drive B: None; 32h century 20h; 38h Atlas range signature
%endif
%else
def_tab: db 0x32, 0x20, 0x38, 0xA2, 0xFF   ; RED fixture: the pre-M11 table (no floppy default) while help.txt still says 1.44 MB
%endif
def_drv: db 0x12, 0xF0, 0x19, 0x2F, 0xFF   ; hard-disk type 47 (user table) in 12h/19h: only boards that own those bytes (not the PB686, M11b D38)
%ifdef RELEASE_BUILD
%ifndef BUG_REL_NODEF
%ifndef M17_NO_FPS1
def_rel: db 0x3D, 0x41, 0xFF               ; M11b (D37) + M17 FPS-1 (D154 I2): the ROM monitor Off (bit 0 = 1) and, because this entry writes the whole byte, the floppy step test On (bit 6)
%else
def_rel: db 0x3D, 0x01, 0xFF               ; M11b (D37): a RELEASE build has the ROM monitor Off (3Dh bit 0 = 1 is Off); a development build leaves it On (bit 0 = 0, no entry)
%endif
%else
def_rel: db 0xFF                           ; RED fixture: a release build whose table lost the entry (tools/mkhelp.py reads the line above, so the help still says Off)
%endif
%else
def_rel: db 0xFF                           ; development build: nothing extra (monitor On); tools/mkhelp.py reads this table only when ATLAS_NASM_DEFS has -DRELEASE_BUILD
%endif

cmos_measured:                  ; fold what POST measured into the shadow (needs the BDA, hd_init done)
        push ds
        push es
        mov ax, 0x40
        mov ds, ax
        xor ax, ax
        mov es, ax
; 15h/16h = the INSTALLED base memory, as on an AT: 640 on a full board, where 40:13 (= INT 12h) is 639 for the private block. Another BIOS compares these
; bytes with what it finds (the IBM and Phoenix BIOS ask for F1 on a difference). Nothing in Atlas takes them as usable memory. The private block is the last
; installed KB, so its place gives the size: a card ROM that keeps memory for itself by lowering 40:13 does not change it.
%ifdef M19_NO_CMOSINST          ; RED fixture: the 0.94 form, 40:13 itself (639)
        mov ax, [0x13]
%elifdef BUG_CMOSINST_BDA       ; RED fixture: from 40:13, rounded up to even: wrong once a card ROM has lowered it
        mov ax, [0x13]
        inc ax
        and al, 0xFE
%else
        PSEGA                   ; AX = the private block's segment
        shr ax, 6               ; its KB (639 on a full board)
        inc ax
%endif
        mov [es:SHB + 0x15], ax
        mov ax, [es:SHB + 0x30]
        cmp ax, 0x3C00          ; unset NVR reads FFFFh
        jbe .ok
        xor ax, ax
        mov [es:SHB + 0x30], ax
.ok:    mov [es:SHB + 0x17], ax
        xor al, al
        mov ah, [es:SHB + 0x10]
        xor dl, dl
        test ah, 0xF0
        jz .a
        inc dl
.a:     test ah, 0x0F
        jz .b
        inc dl
.b:     test dl, dl
        jz .v
        dec dl
        shl dl, 6
        or dl, 1
        mov al, dl
.v:     mov ah, 0x20
        cmp byte [0x49], 7
        jne .c
        mov ah, 0x30
.c:
%ifndef M19_NO_VID3
        cmp word [es:0x10 * 4 + 2], 0xF000      ; VID-3 (issue 11): a video option ROM took INT 10h (EGA/VGA): initial video 00b, as equip_fix puts it in 40:10
        je .vb
        xor ah, ah
.vb:
%endif
        or al, ah
%ifndef BUG_287_NO_CMOS_SYNC   ; M12 (D50): CMOS 14h bit 1 = the POST probe's answer (the same state as INT 11h bit 1), set or cleared; CMOS is never an input to the detection
        PV cmp byte [FPU_FLG], 0
        je .nf
        or al, 2
.nf:
%endif
%ifdef BUG_287_CMOS_LITERAL   ; RED fixture: 14h written as a literal instead of the computed byte (every other bit lost)
        mov al, 2
%endif
        mov [es:SHB + 0x14], al
%define MEAS_DRV
%ifdef ATLAS_FOREIGN_CMOS
%undef MEAS_DRV
%endif
%ifdef BUG_FOREIGN_MEASURED     ; RED fixture: the measured-values path writes the drive-type bytes on a foreign-CMOS board
%define MEAS_DRV
%endif
%ifdef MEAS_DRV                 ; M5: a board whose CMOS belongs to another BIOS keeps its drive-type bytes
        PV cmp byte [HD_PRES], 1
        jb .nohd                ; M12 (D45): HD_PRES counts the exposed ATA disks (0-2)
        mov byte [es:SHB + 0x12], 0xF0
        mov byte [es:SHB + 0x19], 0x2F
        PV mov ax, [G_CYL]
        mov [es:SHB + 0x1B], ax
        mov [es:SHB + 0x21], ax
        PV mov al, [G_HDS]
        mov [es:SHB + 0x1D], al
        mov word [es:SHB + 0x1E], 0xFFFF
        xor ah, ah
        cmp al, 8
        jbe .h8
        mov ah, 8
.h8:    mov [es:SHB + 0x20], ah
        PV mov al, [G_SPT]
        mov [es:SHB + 0x23], al
        PV cmp byte [HD_PRES], 2
        jb .noD
        mov byte [es:SHB + 0x12], 0xFF  ; M12 (D45): fixed disk 81h is drive D: type Fh (= the extended type in 1Ah, 2Fh = 47, user defined), geometry at 24h-2Ch
        mov byte [es:SHB + 0x1A], 0x2F
        PV mov ax, [G1_CYL]
        mov [es:SHB + 0x24], ax
        mov [es:SHB + 0x2A], ax
        PV mov al, [G1_HDS]
        mov [es:SHB + 0x26], al
        mov word [es:SHB + 0x27], 0xFFFF
        xor ah, ah
        cmp al, 8
        jbe .h8d
        mov ah, 8
.h8d:   mov [es:SHB + 0x29], ah
        PV mov al, [G1_SPT]
        mov [es:SHB + 0x2C], al
        jmp .done
.nohd:  mov byte [es:SHB + 0x12], 0
        mov byte [es:SHB + 0x19], 0
.noD:                           ; D60 F13: fewer than two exposed disks: drive D's extended type (1Ah) and user table (24h-2Ch) are cleared, not left as an earlier boot with two disks wrote them
%ifndef BUG_STALE_D             ; (these bytes are Atlas's only where MEAS_DRV exists: ami286 boards; the PB686's CMOS is the stock BIOS's and never gets here, D38)
        mov byte [es:SHB + 0x1A], 0
        xor ax, ax
        mov [es:SHB + 0x24], ax
        mov [es:SHB + 0x26], ax
        mov [es:SHB + 0x28], ax
        mov [es:SHB + 0x2A], ax
        mov [es:SHB + 0x2C], al
%endif
%endif
.done:  pop es
        pop ds
        ret

%ifndef M19_NO_RTC2
rtc_runa:                       ; M19 F-RTC-2: status A divider bits 6-4 not 010b (the oscillator stopped or the chain held in reset, with VRT = 1 so POST
        mov al, 0x0A            ; never wrote it): write 26h (32.768 kHz, 1024 Hz), as rtc_settime (INT 1Ah AH=03h) does. Used by cmos_post's valid-RTC
        call cmos_rd            ; path, rtc_write (Setup's save) and rtc_setdate (AH=05h). Clobbers AX
        and al, 0x70
        cmp al, 0x20
        je .r
        mov ah, 0x26
        mov al, 0x0A
        call cmos_wr
.r:     ret
%endif
rtc_write:                      ; ES=0; shadow 0,2,4,7,8,9 (packed BCD, 24 h) -> RTC under SET, in the RTC's own DM / 24h format
        mov al, 0x0B
        call cmos_rd
        mov dl, al              ; DL = live status B (DM bit 2, 24h bit 1)
        DMOFF
        or al, 0x80
        mov ah, al
        mov al, 0x0B
        call cmos_wr
%ifndef M19_NO_RTC2
        call rtc_runa           ; M19 F-RTC-2: under SET, a stopped divider is started, so the time Setup saves runs
%endif
        mov si, rtc_regs
.l:     cs lodsb
        cmp al, 0xFF
        je .d
        mov bl, al
        xor bh, bh
        mov al, [es:bx + SHB]
        cmp bl, 4
        jne .nh
        call hour_out
        jmp .st
.nh:    cmp bl, 6
        je .st
        test dl, 4
        jz .st
        call bcd2bin
.st:    mov ah, al
        mov al, bl
        call cmos_wr
        jmp .l
.d:     mov al, 0x0B
        call cmos_rd
        and al, 0x7F
        mov ah, al
        mov al, 0x0B
        call cmos_wr
        ret

bcd2bin: mov ah, al             ; AL packed BCD -> AL binary
        and al, 0x0F
        shr ah, 4
        aad
        ret
bin2bcd: aam                    ; AL binary (<100) -> AL packed BCD
        shl ah, 4
        or al, ah
        ret
hour_in:                        ; AL raw RTC hour, DL = status B -> AL packed BCD 24 h (clobbers AH, CL)
        xor cl, cl
        test dl, 2
        jnz .h24
        mov cl, al              ; 12 h mode: bit 7 = PM
        and cl, 0x80
        and al, 0x7F
.h24:   test dl, 4
        jnz .bin
        call bcd2bin
.bin:   test dl, 2
        jnz .out
        cmp al, 12
        jne .nz
        xor al, al
.nz:    test cl, cl
        jz .out
        add al, 12
.out:   jmp bin2bcd
hour_out:                       ; AL packed BCD 24 h, DL = status B -> AL raw RTC hour (clobbers AH, CL)
        call bcd2bin
        xor cl, cl
        test dl, 2
        jnz .conv
        cmp al, 12
        jb .am
        mov cl, 0x80
        sub al, 12
.am:    test al, al
        jnz .conv
        mov al, 12
.conv:  test dl, 4
        jnz .bin
        call bin2bcd
.bin:   or al, cl
        ret
rtc_norm:                       ; ES=0: shadow RTC fields 0,2,4,7,8,9 from the RTC's format to packed BCD 24 h
        pusha
        mov dl, [es:SHB + 0x0B]
        DMOFF
        mov si, rtc_regs
.l:     cs lodsb
        cmp al, 0xFF
        je .d
        mov bl, al
        xor bh, bh
        mov al, [es:bx + SHB]
        cmp bl, 4
        jne .nh
        call hour_in
        jmp .st
.nh:    cmp bl, 6
        je .st
        test dl, 4
        jz .st
        call bin2bcd
.st:    mov [es:bx + SHB], al
        jmp .l
.d:     popa
        ret
rtc_get:                        ; AL = RTC register (0,2,4,7,8,9) -> AL packed BCD 24 h, honouring status B (preserves BX, CX, DX)
        push bx
        push cx
        push dx
        mov bl, al
        mov al, 0x0B
        call cmos_rd
        mov dl, al
        DMOFF
        mov al, bl
        call cmos_rd
        cmp bl, 4
        jne .nh
        call hour_in
        jmp .x
.nh:    test dl, 4
        jz .x
        call bin2bcd
.x:     pop dx
        pop cx
        pop bx
        ret
rtc_regs: db 0, 2, 4, 7, 8, 9, 6, 0xFF

%ifdef ATLAS_CMOS_VERIFY
; cmos_vfy (ES = 0; F-5170-CMOSVFY, 2026-12-21): does CMOS 10h-3Fh hold what the shadow holds? Right after cmos_commit it must: the commit wrote every
; owned register from the shadow and took every other bit from CMOS into it. ZF set = every register read back equal; ZF clear = one did not (a cell
; that does not take or keep a write). Reads only. Clobbers AX, BX.
cmos_vfy:
        mov bx, 0x10
.l:     mov al, bl
        call cmos_rd
%ifdef BUG_M20_VFY_BLIND        ; RED fixture: the read-back is compared with itself (never differs)
        mov [es:bx + SHB], al
%endif
        cmp al, [es:bx + SHB]
        jne .x
        inc bx
        cmp bl, 0x40
        jb .l
.x:     ret
%endif

%ifdef ATLAS_CMOS_VERIFY
; cmos_unif (ES = 0; F-5170-LOSTPWR, D390 item 7): SI = start, CX = count of shadow bytes. ZF set = every byte is the same. A chip that came up all 00h can carry
; a sum that fits (a sum of zeros is zero), so a range of one repeated value is never taken for saved settings. No range Atlas writes looks like that: 15h/16h hold
; the base memory size (two different bytes) and 38h is the signature, which 3Ah cannot repeat (its bit 7 is not used on these boards; 39h can, since v0.95). Clobbers AL, CX, SI.
cmos_unif:
        mov al, [es:si]
.l:     cmp al, [es:si]
        jne .x
        inc si
        loop .l
        cmp al, al
.x:     ret
%endif

cmos_post:                      ; RTC init + validity + checksum check at POST; prints status
        pusha
        push es
        xor ax, ax
        mov es, ax
        mov al, 0x0D            ; M5: 0Dh first; status A/B are only initialised when the RTC lost power
        call cmos_rd
        mov bl, al
        mov al, 0x0C
        call cmos_rd
        test bl, 0x80
        jnz .rtcok
        mov ah, 0x26            ; lost power: status A 32.768 kHz/1024 Hz, status B = BCD + 24 h, no interrupts
        mov al, 0x0A
        call cmos_wr
        mov ah, 0x02
        jmp .wb
.rtcok:
%ifndef M19_NO_RTC2
        call rtc_runa           ; M19 F-RTC-2: VRT = 1 says nothing of the divider: a stopped one is started here, before status B
%endif
        mov al, 0x0B            ; valid RTC: keep DM / 24h / DSE, clear SET and the interrupt enables
        call cmos_rd
        and al, 0x07
        mov ah, al
.wb:    mov al, 0x0B
        call cmos_wr
        mov al, bl
        xor bp, bp              ; BP bit0 = checksum bad, bit1 = RTC lost power (0Dh bit 7 clear)
        test al, 0x80
        jnz .pw
        or bp, 2
.pw:
%ifndef M19_NO_CENT20
        test bl, 0x80           ; century 19h with a year 00-79: no clock this BIOS runs on was set in 1900-1979. The machine kept 19h over the year 2000, or
        jz .cdone               ; its old BIOS never wrote 32h. 20h, before the shadow, INT 1Ah or the day of week read it. 80-99 stay 19xx. (Lost power: the
        mov al, 0x32            ; date is reset below.) The year counts in the clock's own mode, BCD or binary, and only if it is a real year.
        call cmos_rd
        cmp al, 0x19
        jne .cdone
        call rtc_uip
        mov al, 0x0B
        call cmos_rd
        mov dl, al
        mov al, 9
        call cmos_rd
        test dl, 4
        jz .cbcd
        cmp al, 80
        jae .cdone
        jmp short .cset
.cbcd:  cmp al, 0x80
        jae .cdone
        call bcd_ok
        jc .cdone
.cset:  mov ax, 0x2032
        call cmos_wr
.cdone:
%endif
        call cmos_load
        mov si, SHB + 0x10
        mov cx, 0x1E
        call sum_range
        cmp ah, [es:SHB + 0x2E]
        jne .bad
        cmp al, [es:SHB + 0x2F]
        jne .bad
        mov si, SHB + 0x38
        mov cx, 6
        call sum_range
        cmp ah, [es:SHB + 0x3E]
        jne .badA
        cmp al, [es:SHB + 0x3F]
        jne .badA
%ifdef SET97_ON
        mov al, [es:SHB + 0x38]
        and al, S97_SIG         ; A2h or A3h, with or without the two settings of 0.96
        cmp al, 0xA2
        je .sumok
%else
        cmp byte [es:SHB + 0x38], 0xA2
        je .sumok
%ifndef M17_NO_S2MARK
        cmp byte [es:SHB + 0x38], 0xA3  ; M17 S2: a development build's save is a valid range too
        je .sumok
%endif
%endif
.badA:
%ifdef ATLAS_FOREIGN_CMOS      ; M5: standard range valid, Atlas range 38h-3Dh not ours yet: initialise only that range
        or bp, 4
        jmp .sumok
%endif
.bad:   or bp, 1
.sumok:
%ifdef ATLAS_CMOS_VERIFY
; F-5170-LOSTPWR (D390 item 7): BP bit 5 = the settings are one repeated value (blank): refused whatever the sums say, and the clock is not trusted either.
; BP bit 4 = the clock lost power but the settings pass every check (both sums, the signature, not blank): they are kept, only the clock is reset.
%ifndef BUG_M20_UNIF_OK         ; RED fixture: a blank range whose sum fits is taken for saved settings
        mov si, SHB + 0x10
        mov cx, 0x1E
        call cmos_unif
        je .unif
        mov si, SHB + 0x38      ; the Atlas range: 38h-3Ah only, because top_put has already put this boot's code into 3Bh
        mov cx, 3
        call cmos_unif
        jne .nuni
.unif:  or bp, 0x21
.nuni:
%endif
%ifndef BUG_M20_LP_DEFAULTS     ; RED fixture: lost power always loads the defaults, as before D390
        cmp bp, 2
        jne .nkeep
        or bp, 0x10
.nkeep:
%endif
%endif
        test bp, 4
        jz .nofa
%ifdef M19_TOPCODE
        mov al, [es:SHB + 0x3B]         ; M19: the range reset keeps 3Bh bits 6-4 (the top of base memory, written by POST this boot)
        and al, 0x70
        push ax
%endif
        mov di, SHB + 0x38
        mov cx, 6
        xor al, al
.fa:    mov [es:di], al
        inc di
        loop .fa
        mov byte [es:SHB + 0x38], 0xA2
%ifdef M19_TOPCODE
        pop ax
        or [es:SHB + 0x3B], al
%endif
%ifndef M17_NO_FPS1
        or byte [es:SHB + 0x3D], 0x40   ; M17 FPS-1 (D154 I2, D154-5): the Atlas range initialised alone gets the step test default On too (def_tab is not applied on this path)
%endif
%ifdef RELEASE_BUILD
        mov si, def_rel         ; M11b (D37): the Atlas range initialised alone (foreign CMOS) gets the release defaults too (ROM monitor Off)
        call def_apply
%endif
.nofa:  mov ax, bp             ; M11: tell Setup (private scratch, zeroed before INT 19h): it shows what happened instead of defaults appearing unannounced
%ifndef BUG_NOCSTFLAG
        PV mov [CMOS_ST], al
%endif
%ifdef AR9_ON
        shl al, 6               ; M18 AR-9 (D174): BP bit 1 (RTC lost power) -> 0Eh bit 7, bit 0 (checksum bad) -> bit 6 (bit 2 is foreign-CMOS only)
        and byte [es:SHB + 0x0E], 0x3F
        or [es:SHB + 0x0E], al  ; into the shadow: cmos_defaults keeps it and cmos_commit below writes it; bits 5-0 as they were
%endif
%ifdef ATLAS_CMOS_VERIFY
        test bp, 0x10
        jnz .rtcrst             ; F-5170-LOSTPWR: settings kept, the clock reset below
%endif
        test bp, 3
        jz .report
        call cmos_defaults
%ifdef ATLAS_CMOS_VERIFY
        test bp, 0x22           ; the clock reset: lost power, or blank settings
%else
        test bp, 2
%endif
        jz .nortc
.rtcrst:
%ifdef BUG_M20_LP_KEEPCLK       ; RED fixture: the clock that lost power is believed
        test bp, 0x10
        jnz .keptm
%endif
        mov byte [es:SHB + 0], 0        ; RTC lost power: 2026-01-01 00:00:00
        mov byte [es:SHB + 2], 0
        mov byte [es:SHB + 4], 0
        mov byte [es:SHB + 6], 5
        mov byte [es:SHB + 7], 1
        mov byte [es:SHB + 8], 1
        mov byte [es:SHB + 9], 0x26
%ifndef M17_NO_CENTURY
        mov byte [es:SHB + 0x32], 0x20  ; M17: the century of the reset date (cmos_defaults now keeps a valid one it found)
%endif
        call rtc_write
%ifdef ATLAS_CMOS_VERIFY
        test bp, 0x10
        jz .nortc
.keptm:
%ifdef SETUPPW_ON
%ifndef BUG_PW_LPKEEP           ; RED fixture: the password stays
        and word [es:SHB + 0x39], ~PW_BITS & 0xFFFF     ; v0.95: a clock that lost power means no Setup password, though the settings are kept
%endif
%endif
        and bp, ~2              ; from here on as for valid settings (the size check runs, nothing is reset to defaults)
        push bx
        mov bx, pc_rtclp        ; the RTC-LP row's checkpoint and serial line, then this board's own text (the table text says "defaults loaded")
        mov al, [cs:bx]
        out 0x80, al
        call post_ser
        pop bx
        jmp .report
%endif
.nortc: mov si, s_cmos_bad
        test bp, 1
        jnz .say
        mov si, s_rtc_bad
        jmp .say
.report:
%ifdef ATLAS_MONITOR
%ifndef M17_NO_S2MARK
%ifdef RELEASE_BUILD
%ifndef BUG_M17_S2_NOPROOF     ; RED fixture: without the marker test
%ifdef SET97_ON
        mov al, [es:SHB + 0x38]
        and al, ~(S97_WC | S97_PAU) & 0xFF
        cmp al, 0xA3
%else
        cmp byte [es:SHB + 0x38], 0xA3
%endif                          ; M17 S2 (D128): only A3h with valid sums is proof (here both sums passed and no range was reset: BP = 0 or 4, and 4 wrote A2h)
        jne .s2n
%endif
        test byte [es:SHB + 0x3D], 1    ; bit 0 = 1 is Off
        jnz .s2n
        PV or byte [CMOS_ST], 8         ; bit 3: the monitor was turned Off (Setup reads bits 0-2)
%ifdef BUG_M17_S2_WIDE
        mov byte [es:SHB + 0x3D], 1     ; RED fixture: all of 3Dh written
%elifndef BUG_M17_S2_NOSUM
        or byte [es:SHB + 0x3D], 1      ; the monitor Off, nothing else; the save below writes 38h = A2h and both sums
%endif
.s2n:
%endif
%endif
%endif
        mov si, s_cmos_ok
%ifdef ATLAS_FOREIGN_CMOS
%ifndef M15_NO_UXP2
%ifndef BUG_M15_UXP2_P01        ; RED fixture (tests/test_m15_uxp2.py X3a): the Atlas-range reset prints the plain OK line again
        test bp, 4              ; M15 UXP2 UX-P-01 (D98): only the Atlas range 38h-3Dh was reset (bit 2): say so on the CMOS line, not just "OK"
        jz .say
        mov si, s_cmos_at
%endif
%endif
%endif
%ifdef ATLAS_CMOS_VERIFY
        test bp, 0x10
        jz .say
        mov si, s_rtc_kept
%endif
.say:   call post_say           ; B3: CMOS-B / RTC-LP are table conditions (non-fatal); the OK text is not
%ifndef M18_NO_CMSZ
        test bp, 3              ; M18 (D238, AR-56 item 3): only when both sums were good and nothing was reset to defaults (the stored size means something)
        jnz .nosz
        call cmos_szchk
.nosz:
%endif
%ifdef MFM_ON
        call mf_meas            ; 0.95: cmos_measured, but a disk type set by hand stays
%else
        call cmos_measured
%endif
        call cmos_commit
%ifdef ATLAS_CMOS_VERIFY
        call cmos_vfy           ; F-5170-CMOSVFY: POST has just written its settings; a chip that does not give them back gets a line of its own
        jne .nheld              ; (CMOS-W, checkpoint DFh), after whatever the checksum line said above
%ifdef M19_TOPCODE
%ifndef M19_NO_PRIVLOC
        mov al, [es:SHB + 0x3B] ; ... and so does a 3Bh that does not hold the code top_put wrote this boot (the one POST keeps in the RAM home). This
%ifdef RED_HINT                 ; build does not use those bits, so nothing is lost: the line is there because the chip is failing
%ifdef BUG_RED_CMOSCMP          ; RED fixture: the hint bit is compared too, so a machine with redirection on gets the line at every start
        and al, 0x70
        cmp al, [es:0x400 + PRIV_HOME]
%else
        xor al, [es:0x400 + PRIV_HOME]
        test al, 0x70           ; the code only, not the hint in bit 0
%endif
%else
        and al, 0x70
        cmp al, [es:0x400 + PRIV_HOME]
%endif
        jne .nheld
%endif
%endif
        jmp short .held
.nheld: push bx
        mov bx, pc_cmosw        ; the CMOS-W row (src/core/postcodes.asm): its checkpoint and serial line, as post_say does for a row that has a text
        mov al, [cs:bx]
        out 0x80, al
        call post_ser
        pop bx
        mov si, s_cmos_nv
        call puts
.held:
%endif
%ifdef BUG_M17_S2_NOSUM        ; RED fixture: the bit set in CMOS after the save, the sums not repaired (bit 3 of CMOS_ST is set only with -DATLAS_MONITOR)
%ifdef RELEASE_BUILD
        PV test byte [CMOS_ST], 8
        jz .s2x
        mov al, 0x3D
        call cmos_rd
        or al, 1
        mov ah, al
        mov al, 0x3D
        call cmos_wr
.s2x:
%endif
%endif
        mov si, s_ext
        call puts
        mov ax, [es:SHB + 0x30]
        call print_dec
        mov si, s_kb
        call puts
%ifdef ATLAS_EXT_PROBE
%ifndef BUG_NO_MEMINIT
        push ds                 ; M9d (F1): the probe ran this boot (cold POST) and wrote all of it
        mov ax, 0x40
        mov ds, ax
        PV cmp byte [WARM_FLG], 0
        pop ds
        jne .noinit
        mov ax, [es:SHB + 0x30]
        test ax, ax
        jz .noinit
        mov si, s_extinit
        call puts
        mov ax, [es:SHB + 0x30]
        call print_dec
        mov si, s_kb
        call puts
.noinit:
%endif
%endif
        pop es
        popa
        ret
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-79 D262, wording AR-85 D266): the M18 text
s_cmos_ok:  db 'CMOS checksum OK', 13, 10, 0
%else
s_cmos_ok:  db 'CMOS settings valid', 13, 10, 0
%endif
%ifdef M15_NO_UXP2             ; M15 UXP2 UX-P-06 (D98): each notice says where to look next
s_cmos_bad: db 'CMOS check failed: defaults restored', 13, 10, 0
s_rtc_bad:  db 'RTC lost power - defaults loaded, clock reset', 13, 10, 0
%else
; D384 (gate 8 ruling): own wording, kept in the same 52-byte slot (one spare NUL) so no later ROM byte moves
s_cmos_bad: db 'CMOS check failed: defaults restored. See Setup.', 13, 10, 0, 0
s_rtc_bad:  db 'RTC lost power - defaults loaded, clock reset. Check Setup.', 13, 10, 0
%endif
%ifdef ATLAS_FOREIGN_CMOS
%ifndef M15_NO_UXP2             ; M15 UXP2 UX-P-01: the line for a POST that reset only the Atlas range (the owner's Q9 word "invalid"); DRAFT FOR THE OWNER (D31)
%ifdef M18_NO_RELABEL           ; M18.1 relabel (AR-96 D281): the M18 text
s_cmos_at:  db 'CMOS checksum OK; Atlas options invalid, defaults loaded. Check Setup.', 13, 10, 0
%else
s_cmos_at:  db 'CMOS settings valid; Atlas options invalid, defaults loaded. Check Setup.', 13, 10, 0
%endif
%endif
%endif
%ifdef ATLAS_CMOS_VERIFY
s_rtc_kept: db 'RTC lost power - saved settings kept, clock reset. Check date and time.', 13, 10, 0
s_cmos_nv:  db 'CMOS fault: a value just written did not read back. Check the clock chip.', 13, 10, 0
s_cmos_ns:  db 'CMOS fault: the settings did NOT read back as saved. Check the clock chip.', 13, 10, 'Press a key to restart.', 0
%endif
s_ext:      db 'Extended memory (sized): ', 0
s_extinit:  db 'Extended memory initialised: ', 0

cmos_apply:                     ; BDA 40:10 from the equipment byte, NUM LOCK from the Atlas range
        push ds
        mov al, 0x14
        call cmos_rd
        xor ah, ah
        and al, 0x3E            ; M5b: no floppy driven (INT 13h DL<80h = no drive): clear floppy-present and count bits
        mov bx, 0x40
        mov ds, bx
%ifdef ATLAS_FLOPPY
        PV cmp byte [FD_TYPEA], 0      ; M6: floppy-present/count bits from the drive types (CMOS 10h), not from 14h
        je .fb
        or al, 1
        PV cmp byte [FD_TYPEA + 1], 0
        je .fz
        or al, 0x40
        jmp short .fz
.fb:    PV cmp byte [FD_TYPEA + 1], 0
        je .fz
        or al, 1
.fz:    mov ah, 0
%endif
        mov [0x10], ax
        call equip_fix          ; M9b: COM/LPT counts, 287, video bits from what POST found
        mov al, 0x3B
        call cmos_rd
        test al, 1
        jz .n
        or byte [0x17], 0x20
.n:     pop ds
        ret

; Extended memory sizing: only protected mode reaches above 1 MB on a 286. Enable A20, enter PM with a RAM GDT at
; 0000:0700 (sel 08h = movable 64 KB window, sel 10h = low memory), probe one word per 64 KB from 1 MB to 16 MB, store
; KB in CMOS 30h/31h, set shutdown byte 0Fh=0Ah and pulse the 8042 reset: the only way back to real mode.
; Resume is handled at the top of POST (CMOS 0Fh = 0Ah). Open bus reads FFFFh, so absent RAM fails the pattern;
; address aliasing is NOT detected (documented limit). [M18 IS-13, 2026-10-26: it is now, by a marker in each block checked against the 1 MB block's;
; the line above is as first written, and stays true for -DM18_NO_IS13.]
%macro CMOS_WR_P 0              ; a CMOS write of ext_probe: interrupts are off, and part of it runs in protected mode with CS = F000h, where cmos_wr must not be
%ifdef BUG_POPF_PMIRET          ; RED fixture: the IRET in that window (tests/test_popf.py)
        call cmos_wr
%elifdef M19_NO_POPF
        call cmos_wr
%else
        call cmos_wr_off
%endif
%endmacro
%macro EXT_DRIVE 0              ; F-5170-EXTHOLD (2026-12-28, at.asm a20_test): the selector 0008h, never one of the two patterns, is driven on the data bus between the
%ifdef ATLAS_EXTHOLD            ; write and the read-back, so a bus that keeps its last word above the last card is not counted as memory. Clobbers AX
%ifndef M19_NO_EXTHOLD
        push es
        pop ax
%endif
%endif
%endmacro
ext_probe:
        mov al, 0x80            ; NMI off: POST's CMOS reads unmask it, and an NMI in PM (IDT = real IVT) is a triple fault
        out 0x70, al
        mov al, 2               ; A20 on
        call kbc_a20
%ifndef M17_NO_A20CHK
%ifndef BUG_M17_A20CHK_PROBE   ; RED fixture: the probe trusts the open command
        jc .na                  ; M17 B1-01 (D143 1A): no protected mode unless the gate is seen open. Closed, 1 MB + x is x: the probe
%ifdef BUG_M17_A20CHK_CF      ; RED fixture: CF only, the gate itself never tested
        jmp short .go
%else
        call a20_wopen          ; passes on conventional RAM and the F1 fill below zeroes 0-64 KB (IVT, BDA, this GDT, POST's stack). Write-first
        jnc .go                 ; (D143 1A item 3): 100000h is written before anything reads it
%endif
.na:                           ; the gate did not open (or the 8042 did not answer): real mode still, nothing above 1 MB written
%ifndef BUG_M17_A20CHK_STALE   ; RED fixture: 30h/31h keep what an earlier boot left
        mov ax, 0x0030          ; extended memory 0 KB in 30h/31h: nothing above 1 MB is reachable this boot (a stale size would reach INT 15h 88h)
        CMOS_WR_P
        mov al, 0x31
        CMOS_WR_P
%endif
        jmp probe_resume        ; on into POST the way the reset's resume goes (POST stack, gate closed, chipset_init), without the 8042 pulse
.go:
%endif
%endif
%ifdef ATLAS_CMOS_VERIFY
%define PROBE_SHUTCHK
%endif
%ifndef M19_NO_DEADCMOS       ; 2026-12-28: on every board. Without it a PB686 or NEAT whose CMOS chip is dead restarted for ever at checkpoint 04h
%define PROBE_SHUTCHK
%endif
%ifdef PROBE_SHUTCHK
%ifndef BUG_M20_PROBE_NOCHK     ; RED fixture: the probe trusts the shutdown byte unseen
        mov ax, 0x0A0F          ; F-5170-CMOSVFY (2026-12-21): the probe returns from protected mode through a CPU reset, and the reset entry knows it
        CMOS_WR_P            ; only by CMOS 0Fh = 0Ah. A cell that does not give 0Ah back would turn that reset into a cold POST and the probe
        mov al, 0x0F            ; again, for ever (checkpoint 04h, a dark screen). So 0Fh is written and read here, before protected mode: when it
        call cmos_rd            ; does not hold, no protected mode this boot, extended memory 0 KB, and POST goes on in real mode
        cmp al, 0x0A
        je .cvok
        mov ax, 0x000F
        CMOS_WR_P
        mov ax, 0x0030
        CMOS_WR_P
        mov al, 0x31
        CMOS_WR_P
        jmp probe_resume
.cvok:
%endif
%endif
        xor ax, ax
        mov es, ax
        mov di, 0x700
        mov cx, 12
        cld
        rep stosw
        mov word [es:0x467], probe_resume       ; M9a: 40:67 = resume address (BDA is rebuilt later in POST)
        mov word [es:0x469], 0xF000
        mov word [es:0x708], 0xFFFF
        mov byte [es:0x70D], 0x93
        mov word [es:0x710], 0xFFFF
        mov byte [es:0x715], 0x93
        lgdt [cs:gdtr_img]
        smsw ax
        or al, 1
        lmsw ax
        mov ax, 0x10
        mov ds, ax
        mov bl, 0x10
        xor dh, dh
.p:     mov [0x70C], bl
        mov ax, 0x08
        mov es, ax
        mov si, [es:0]
        mov word [es:0], 0xA55A
        EXT_DRIVE
        cmp word [es:0], 0xA55A
        jne .d
        mov word [es:0], 0x5AA5
        EXT_DRIVE
        cmp word [es:0], 0x5AA5
        jne .d
%ifdef M18_NO_IS13
        mov [es:0], si          ; non-destructive
        inc bl
        jnz .p
%else
        mov ah, 0xA5            ; M18 IS-13 (D176, tools/m18_changes.json): leave a marker naming this block (A5h, block number); the F1 fill below
        mov al, bl              ; zeroes every block the probe keeps, so nothing of it survives
        mov [es:0], ax
        mov byte [0x70C], 0x10  ; the 1 MB block: its marker must still be its own. If it now names this block, this block is the 1 MB block again
        mov ax, 0x08            ; (the address wrapped: a mirror of the memory already counted), and the probe stops here
        mov es, ax
        cmp word [es:0], 0xA510
        jne .d
        inc bl
        jnz .p                  ; up to the 16 MB wrap, as before: where the top 128 KB alias the BIOS ROM, the ROM fails the pattern and the probe stops
                                ; there by itself (2026-10-26: an explicit stop below FE0000h cost a 16 MB board 128 KB, test_m17_ramends E1; removed)
%endif
.d:     cmp bl, 0x10            ; nothing above 1 MB: a 1 MB machine keeps its 640K-1M RAM there only if the
        jne .e                  ; NEAT relocates it (6Bh bit 6, DS p. 50); try once with relocation on
        CS_MEM_RETRY .p, .e     ; M16 K0a: the chipset's memory-relocation retry (src/chipset/<chipset>/ops.inc; NEAT: 6Bh = 63h once; TACT82000: none, falls to .e)
.e:
%ifndef BUG_NO_MEMINIT
        mov dl, bl              ; M9d (F1): write every byte of extended memory once, in this protected-mode window, so its parity is valid
        mov bl, 0x10            ; (a RAMBANK with parity raises IOCHK on a read of a location nothing has written: HIMEM halted on iron).
        cmp bl, dl              ; DL = first block that failed the probe (0 = 256, the 16 MB wrap); nothing above 1 MB: nothing to do.
        je .fz
.f:     mov [0x70C], bl         ; window selector 08h = this 64 KB block (GDT in low memory, DS = 10h)
        mov ax, 0x08
        mov es, ax              ; reload: the descriptor cache follows the table
        xor di, di
        xor ax, ax
        mov cx, 0x8000
        cld
        rep stosw
        inc bl
        cmp bl, dl
        jne .f
.fz:    mov bl, dl
%endif
        mov al, bl
        sub al, 0x10            ; 64 KB blocks (wraps to 240 for 15 MB)
        xor ah, ah
        mov cl, 6
        shl ax, cl              ; KB
        mov cx, ax
        mov ah, cl
        mov al, 0x30
        CMOS_WR_P
        mov ah, ch
        mov al, 0x31
        CMOS_WR_P
        mov ah, 0x0A
        mov al, 0x0F
        CMOS_WR_P
%ifndef BUG_NO_PROBE_MAGIC
        mov ax, 0x10            ; M9c2: DS = low memory selector (base 0): record 0, magic + complement at 0:0580 (see post.asm)
        mov ds, ax
        mov byte [0x588], 0
        mov word [0x580], PM_LO
        mov word [0x582], PM_HI
        mov word [0x584], ~PM_LO & 0xFFFF
        mov word [0x586], ~PM_HI & 0xFFFF
%endif
        jmp cpu_reset_post      ; M9a: shared 8042 pulse (at.asm); M13: the POST variant (drains the output buffer first)
gdtr_img: dw 0x17, 0x700, 0

; ---- M9d (finding F3): the clock services DOS needs. Own code from the AT BIOS contract (INT 1Ah AH=00..05) and the MC146818 data sheet.
; Runtime writes go straight to the RTC (never through the POST shadow at 0:0800, which belongs to DOS once POST is over).
cmos_wr_rt:                     ; AL = reg, AH = value; interrupts off; NMI back on afterwards (nmi_rest); preserves all but AL
        or al, 0x80
        out 0x70, al
        jmp short $+2
        mov al, ah
        out 0x71, al
        jmp nmi_rest

rtc_uip:                        ; wait (bounded, 65536 polls) until the RTC is not mid-update; preserves everything but flags
%ifdef BUG_M18_RTC_NOUIP        ; RED fixture (D240 item 2): no wait; tests/test_m18_postchk.py UW reads the time inside the model's update window and must fail
        ret
%endif
        push ax
        push cx
        xor cx, cx
.l:     mov al, 0x0A
        call cmos_rd
        test al, 0x80
        jz .d
        loop .l
.d:     pop cx
        pop ax
        ret

dow_t:  db 0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4
dow_calc:                       ; AX = full year (e.g. 2026), BL = month 1-12, BH = day 1-31 -> AL = day of week, 1 = Sunday ... 7 (the AT RTC convention)
        push bx                 ; (Sakamoto: dow = y + y/4 - y/100 + y/400 + t[m-1] + d, y-1 for January and February, mod 7, 0 = Sunday)
        push cx
        push dx
        push si
        push bp
        mov si, ax
        mov bp, bx
        cmp bl, 3
        jae .a
        dec si
.a:     mov cx, si
        mov ax, si
        shr ax, 2
        add cx, ax
        mov ax, si
        xor dx, dx
        mov bx, 100
        div bx
        sub cx, ax
        mov ax, si
        xor dx, dx
        mov bx, 400
        div bx
        add cx, ax
        mov ax, bp
        xor ah, ah
        dec ax
        mov bx, ax
        mov al, [cs:bx + dow_t]
        xor ah, ah
        add cx, ax
        mov ax, bp
        mov al, ah
        xor ah, ah
        add cx, ax
        mov ax, cx
        xor dx, dx
        mov bx, 7
        div bx
        mov al, dl
        inc al
        pop bp
        pop si
        pop dx
        pop cx
        pop bx
        ret

bcd_ok:                         ; AL packed BCD: CF clear if both digits are 0-9, CF set if not. Preserves AL and AH.
        push ax
        and al, 0x0F
        cmp al, 10
        pop ax
        jae .bad
        cmp al, 0xA0
        jae .bad
        clc
        ret
.bad:   stc
        ret

; INT 1Ah AH=03h set RTC time: CH hour, CL minute, DH second (packed BCD, 24 h), DL = 1 daylight saving. CF clear = ok.
; SET (status B bit 7) is held while the three time registers and the DST bit are written, values in the RTC's own DM / 24h format
; (status B), then SET is released. A halted oscillator (status A divider not 010b) is started. Bad BCD or a time out of range: CF set, nothing written.
rtc_settime:
        pusha
        mov bp, sp
        mov al, [bp + 13]       ; CH hours
        call bcd_ok
        jc .bad
        cmp al, 0x23
        ja .bad
        mov al, [bp + 12]       ; CL minutes
        call bcd_ok
        jc .bad
        cmp al, 0x59
        ja .bad
        mov al, [bp + 11]       ; DH seconds
        call bcd_ok
        jc .bad
        cmp al, 0x59
        ja .bad
        pushf
        cli
        mov al, 0x0B
        call cmos_rd
        mov bl, al              ; BL = live status B (DM bit 2, 24h bit 1)
        mov ah, bl
        or ah, 0x80
        mov al, 0x0B
        call cmos_wr_rt         ; SET: the update cycle stops
        mov al, 0x0A
        call cmos_rd
        and al, 0x70
        cmp al, 0x20
        je .run
        mov ah, 0x26            ; oscillator was not running: 32.768 kHz, 1024 Hz periodic rate bits as POST sets them
        mov al, 0x0A
        call cmos_wr_rt
.run:   mov al, [bp + 11]       ; seconds
        call .conv
        mov ah, al
        xor al, al
        call cmos_wr_rt
        mov al, [bp + 12]       ; minutes
        call .conv
        mov ah, al
        mov al, 2
        call cmos_wr_rt
        mov dl, bl
        mov al, [bp + 13]       ; hours: 12 h / binary / BCD as the RTC wants (hour_out)
        call hour_out
        mov ah, al
        mov al, 4
        call cmos_wr_rt
        mov ah, bl              ; DST bit from DL of the caller, SET released
        and ah, 0x7E
        mov al, [bp + 10]
        and al, 1
        or ah, al
        mov al, 0x0B
        call cmos_wr_rt
        POPF_I
        mov byte [bp + 15], 0
        popa
        clc
        ret
.bad:   popa
        stc
        ret
.conv:  test bl, 4
        jz .cd
        jmp bcd2bin
.cd:    ret

; INT 1Ah AH=05h set RTC date: CH century, CL year, DH month, DL day (packed BCD). Month 1-12, day 1-31 and BCD digits are checked
; (CF set, nothing written, if not). The day of week (register 06h, 1 = Sunday) is computed from the date and written too.
rtc_setdate:
        pusha
        mov bp, sp
        mov al, [bp + 13]       ; century
        call bcd_ok
        jc .bad
        mov al, [bp + 12]       ; year
        call bcd_ok
        jc .bad
        mov al, [bp + 11]       ; month
        call bcd_ok
        jc .bad
        cmp al, 1
        jb .bad
        cmp al, 0x12
        ja .bad
        mov al, [bp + 10]       ; day
        call bcd_ok
        jc .bad
        cmp al, 1
        jb .bad
        cmp al, 0x31
        ja .bad
        pushf
        cli
        mov al, 0x0B
        call cmos_rd
        mov bl, al
        mov ah, bl
        or ah, 0x80
        mov al, 0x0B
        call cmos_wr_rt
%ifndef M19_NO_RTC2
        call rtc_runa           ; M19 F-RTC-2: as AH=03h, a stopped divider is started under SET (the writes below put NMI back)
%endif
        mov al, [bp + 12]       ; year
        call .conv
        mov ah, al
        mov al, 9
        call cmos_wr_rt
        mov al, [bp + 11]       ; month
        call .conv
        mov ah, al
        mov al, 8
        call cmos_wr_rt
        mov al, [bp + 10]       ; day
        call .conv
        mov ah, al
        mov al, 7
        call cmos_wr_rt
        mov ah, [bp + 13]       ; century (BCD, as the AT does)
        mov al, 0x32
        call cmos_wr_rt
        mov al, [bp + 13]
        call bcd2bin
        mov dl, 100
        mul dl                  ; AX = century * 100
        mov cx, ax
        mov al, [bp + 12]
        call bcd2bin
        xor ah, ah
        add cx, ax
        mov al, [bp + 11]       ; month, day to binary for the calculation
        call bcd2bin
        mov bl, al
        mov al, [bp + 10]
        call bcd2bin
        mov bh, al
        mov ax, cx
        call dow_calc
        mov ah, al
        mov al, 6
%ifndef BUG_NO_DOW
        call cmos_wr_rt
%endif
        mov al, 0x0B            ; SET off (status B as it was)
        call cmos_rd
        and al, 0x7F
        mov ah, al
        mov al, 0x0B
        call cmos_wr_rt
        POPF_I
        mov byte [bp + 15], 0
        popa
        clc
        ret
.bad:   popa
        stc
        ret
.conv:  push ax
        mov al, 0x0B
        call cmos_rd
        test al, 4
        pop ax
        jz .cd
        jmp bcd2bin
.cd:    ret

; POST: the BDA tick count (40:6C/6E) from the RTC time of day: ticks = seconds since midnight * 1573040 / 86400 (= 19663 / 1080),
; the midnight flag 40:70 cleared. The AT BIOS does this at every POST and DOS (IO.SYS CLOCK$) takes its time of day ONLY from
; INT 1Ah AH=00h at boot, so without it DOS starts at 00:00 (finding F3).
rtc_ticks_init:
        pusha
        push ds
        call rtc_uip
        mov al, 4
        call rtc_get
        mov ch, al
        mov al, 2
        call rtc_get
        mov cl, al
        xor al, al
        call rtc_get
        mov dh, al
        mov al, ch              ; an RTC that reads garbage (unset NVR = FFh, bad BCD digits, hour > 23, minute or second > 59): start at midnight
        call bcd_ok
        jc .bad
        cmp al, 0x23
        ja .bad
        mov al, cl
        call bcd_ok
        jc .bad
        cmp al, 0x59
        ja .bad
        mov al, dh
        call bcd_ok
        jc .bad
        cmp al, 0x59
        jbe .good
.bad:   xor si, si
        xor di, di
        jmp short .ok
.good:  push dx
        mov al, ch              ; hours * 3600
        call bcd2bin
        xor ah, ah
        mov dx, 3600
        mul dx
        mov si, ax
        mov di, dx
        mov al, cl              ; + minutes * 60
        call bcd2bin
        xor ah, ah
        mov dx, 60
        mul dx
        add si, ax
        adc di, dx
        pop dx
        mov al, dh              ; + seconds
        call bcd2bin
        xor ah, ah
        add si, ax
        adc di, 0
.ok:    mov bx, 19663
        mov ax, si
        mul bx
        mov cx, ax              ; low product
        mov bp, dx
        mov ax, di
        mul bx
        add bp, ax              ; BP:CX = secs * 19663
        mov bx, 1080
        mov ax, bp
        xor dx, dx
        div bx
        mov di, ax              ; high word of the quotient
        mov ax, cx
        div bx                  ; DX:AX / 1080 (DX = remainder of the high part)
        mov bx, 0x40
        mov ds, bx
%ifndef BUG_NO_TICK_INIT
        mov [0x6C], ax
        mov [0x6E], di
%endif
        mov byte [0x70], 0
        pop ds
        popa
        ret

; POST: the CMOS day of week (06h) was never maintained (finding F5): recompute it from the date registers and write it back if different.
dow_fix:
        pusha
        call rtc_uip
        mov al, 0x32
        call cmos_rd
        cmp al, 0x19
        jb .x
        cmp al, 0x21
        ja .x
        call bcd2bin
        mov dl, 100
        mul dl
        mov cx, ax
        mov al, 9
        call rtc_get
        call bcd_ok
        jc .x
        call bcd2bin
        xor ah, ah
        add cx, ax
        mov al, 8
        call rtc_get
        call bcd_ok
        jc .x
        cmp al, 1
        jb .x
        cmp al, 0x12
        ja .x
        call bcd2bin
        mov bl, al
        mov al, 7
        call rtc_get
        call bcd_ok
        jc .x
        cmp al, 1
        jb .x
        cmp al, 0x31
        ja .x
        call bcd2bin
        mov bh, al
        mov ax, cx
        call dow_calc
        mov bl, al
        mov al, 6
        call cmos_rd
        cmp al, bl
        je .x
        mov al, 0x0B
        call cmos_rd
        mov bh, al
        mov ah, al
        or ah, 0x80
        mov al, 0x0B
        call cmos_wr
        mov ah, bl
        mov al, 6
        call cmos_wr
        mov ah, bh
        mov al, 0x0B
        call cmos_wr
.x:     popa
        ret
