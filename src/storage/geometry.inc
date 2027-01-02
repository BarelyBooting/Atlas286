; SPDX-License-Identifier: MIT
; CARRIED OVER from Atlas286 setup/wip-f2-m4 @ 590a9d2, src/m3a/geometry.inc (our own code; checked for vendor ROM text 2026-10-04: none, Phoenix is named in comments only).
; Copyright (c) 2026 Tony Atkins. First written in the owner's earlier private Atlas286 project, MIT licensed there under
; BarelyBooting.com, the owner's own project identity (owner confirmation 2026-12-13).
; ============================================================================
; geometry.inc -- the FROZEN LBA-assisted CHS translation, and AH=08h packing.
;
; M3A-SCOPE.md section 1a froze this on 2026-09-02; R-ATLAS-4 made deriving it
; every boot the ruling. It is pinned OUTSIDE this file by
; an unpublished sibling project's tools/chs-geometry.py, whose test vectors are GENERATED --
; both research passes published hand-written fixture tables and EACH CONTAINED
; AN ARITHMETIC ERROR.
;
;   S = 63 always
;   H = first of {16, 32, 64, 128, 255} with N <= 1024 * H * 63
;   C = floor(N / (H * 63))
;   ceiling = 1024 * 255 * 63 = 16,450,560 sectors
;   past the ceiling: CAPPED at 1024/255/63 (R-ATLAS-6, applied 2026-09-28;
;   until then this file refused -- see m3a_translate)
;
; CHANGING S, THE HEAD SEQUENCE, OR THE ROUNDING IS NOT A REFACTOR. A partition
; table's CHS fields are self-consistent only with the geometry that wrote them,
; so a change silently invalidates every disk already partitioned under it.
; R-ATLAS-4 accepted that knowingly: deriving defends R4 by construction but
; CANNOT defend against a change to this algorithm, and the freeze plus its gate
; is the whole of that defence.
;
; 255, NEVER 256 -- MS-DOS through 7.10 will not boot a 256-head geometry.
;
; THE BUCKET LIMITS ARE ASSEMBLY-TIME CONSTANTS. An earlier draft computed
; 1024 * H * 63 at runtime with ten shifts and a 32-bit compare built by hand,
; and it was wrong twice before this note was written. H is a literal at every
; call site, so NASM folds the whole limit -- which is both correct by
; construction and auditable in the listing.
; ============================================================================

M3A_SPT             equ 63
M3A_MAX_CYL         equ 1024

; ---------------------------------------------------------------------------
; m3a_translate
;   in   SI:DI = total LBA sectors (SI high, DI low)
;   out  BX    = cylinders, CL = heads, CH = sectors-per-track
;        CF set = past the legacy ceiling. REFUSED, not wrapped.
;
; CORRECTED 2026-09-28 (DISPATCH m3b-storage-001 Lane C). R-ATLAS-6
; (docs/RULINGS.md, 2026-09-07) ruled "CAP. Do not refuse, do not wrap" and it
; was never applied here; the line above is what the code DID. It now CAPS:
; past 1024 x 255 x 63 the answer is 1024/255/63 (C a COUNT, so AH=08h's
; maximum index is 1023), CF CLEAR. CF is never set. The caller (hd_unit in
; src/core/int13.asm, .geo) stores this C, H and S and, unchanged from SI:DI,
; the IDENTIFY sector count N (G_TOT* for 80h, G1_TOT* for 81h; the call in
; progress reads the GW_TOT* copy), which AH=15h (CX:DX) and AH=48h report. Nothing stores
; C x H x S. [Corrected 2026-10-25, M18, gap audit FD-09 and D176; the two
; lines before said: "The caller keeps the true N (m3a_true_*) and publishes
; C x H x S = 16,450,560 (m3a_blocks_*)." No Atlas source has either name.]
; M3B-STORAGE-ROM.md s4.7 describes the same outcome as "clamp N to the
; ceiling before m3a_translate, which then lands in bucket 255 with C=1024";
; capping inside the routine gives exactly that answer for every N (the
; ceiling itself translates to 1024/255/63) and puts the rule in the one
; routine the pin executes. The sibling project's tools/chs-geometry.py @4b8486f is the
; regenerated pin; test/geometry-exec-test.py runs this routine against it.
;
; Touches no memory, so it is usable from ROM where there is nowhere to
; scribble. AX, DX and BP are clobbered; the caller reloads what it needs.
; ---------------------------------------------------------------------------

%ifndef M19_NO_GEOPACK
; v0.95: the five buckets as one loop, a third of the bytes; every N gives the answer of the five written-out copies below (tests/test_fdboot095.py G1).
m3a_translate:
        mov     cx, M3A_SPT << 8 | 16
.h:     mov     al, ch
        mul     cl
        mov     bp, ax                  ; BP = H * 63
        call    m3a_cyls
        jnc     .x
        cmp     cl, 255                 ; past 1024 x 255 x 63: CAPPED (R-ATLAS-6), BX = 1024
        je      .c
        shl     cl, 1
        jnz     .h
        dec     cl                      ; after 128: 255, not 256
        jmp     short .h
.c:     clc
.x:     ret

; m3a_cyls: BP = heads x sectors, SI:DI = N -> CF clear, BX = N / BP; or CF set, BX = 1024, when N > 1024 x BP. Clobbers AX, DX
m3a_cyls:
        mov     bx, M3A_MAX_CYL
        mov     dx, bp                  ; DX:AX = BP x 1024
        mov     ax, bp
        shr     dx, 6
        shl     ax, 10
        cmp     dx, si
        jb      .x
        ja      .d
        cmp     ax, di
        jb      .x
.d:     mov     dx, si                  ; the quotient is at most 1024: the DIV cannot overflow
        mov     ax, di
        div     bp
        xchg    ax, bx
        clc
.x:     ret
%else
; One bucket: %1 = head count. Everything below is folded at assembly time.
%macro M3A_BUCKET 1
    %assign _d      (%1) * M3A_SPT
    %assign _limlo  ((_d) * M3A_MAX_CYL) & 0xFFFF
    %assign _limhi  ((_d) * M3A_MAX_CYL) >> 16
        cmp     si, _limhi
        jb      %%fits
        ja      %%next
        cmp     di, _limlo
        jbe     %%fits
        jmp     %%next
%%fits:
        ; C = N / d. The quotient is at most 1024 by construction, so a single
        ; 16-bit DIV cannot overflow -- which is why the bucket search runs
        ; BEFORE the divide and not after it.
        mov     dx, si
        mov     ax, di
        mov     bp, _d
        div     bp                      ; AX = C
        mov     bx, ax
        mov     cl, %1
        mov     ch, M3A_SPT
        clc
        jmp     m3a_translate_done
%%next:
%endmacro

m3a_translate:
        M3A_BUCKET 16
        M3A_BUCKET 32
        M3A_BUCKET 64
        M3A_BUCKET 128
        M3A_BUCKET 255
        ; Past 1024 * 255 * 63. Refuse rather than wrap.
        ; ^ SUPERSEDED 2026-09-28 by R-ATLAS-6: CAP, do not refuse, do not
        ;   wrap. The `stc` that stood here is replaced by the ceiling
        ;   geometry itself; see the routine's header.
        mov     bx, M3A_MAX_CYL
        mov     cl, 255
        mov     ch, M3A_SPT
        clc
m3a_translate_done:
        ret
%endif

; ---------------------------------------------------------------------------
; m3a_pack_ah08 -- geometry -> the AH=08h register image.
;   in   BX = C, CL = H, CH = S
;   out  CH = max_cyl low 8, CL = (S & 3Fh) | (max_cyl bits 9-8 << 6), DH = H-1
;
; MAXIMA, NOT COUNTS. The three classic mistakes are named by both research
; passes and driven in chs-geometry.py's selftest:
;   returning C instead of C-1;
;   shifting the cylinder high bits straight into CL instead of into bits 7-6;
;   letting sector 0 through when BIOS sectors are one-based.
; ---------------------------------------------------------------------------
m3a_pack_ah08:
        push    ax
        dec     bx                      ; max_cyl = C - 1
        mov     al, cl                  ; H
        dec     al                      ; DH = H - 1, zero-based maximum
        mov     dh, al
        mov     al, ch                  ; S
        and     al, 0x3F
        mov     ah, bh                  ; max_cyl high byte
        and     ah, 0x03                ; bits 9-8 only
        shl     ah, 1
        shl     ah, 1
        shl     ah, 1
        shl     ah, 1
        shl     ah, 1
        shl     ah, 1                   ; into bits 7-6
        or      al, ah
        mov     cl, al                  ; CL = sectors | cyl high
        mov     ch, bl                  ; CH = max_cyl low 8
        inc     bx                      ; restore C for the caller
        pop     ax
        ret
