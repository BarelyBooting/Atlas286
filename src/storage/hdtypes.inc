; SPDX-License-Identifier: MIT
; Atlas 286, 0.95: the fixed-disk type table at F000:E401, where AT software expects it: 47 rows of 16 bytes, type n at E401 + (n - 1) * 16, the layout of
; the INT 41h table. Facts from the published service tables for the 5170 and the 5162, which agree on types 1-14 and 16-23. They give no landing zones, so that word
; is 0 here. Type 15 is reserved. From 24 on the published tables differ from one another, and a wrong type can
; destroy a disk's contents, so those rows are zero; the user type (47) has its numbers in CMOS.
%macro HDT 4                    ; cylinders, heads, precompensation cylinder (FFFFh none, 0 all), sectors
        dw %1
        db %2
        dw 0, %3
        db 0
%if %2 > 8
        db 8                    ; control byte: more than 8 heads
%else
        db 0
%endif
        db 0, 0, 0
        dw 0
        db %4, 0
%endmacro
        HDT 306, 4, 128, 17             ; 1
        HDT 615, 4, 300, 17             ; 2
        HDT 615, 6, 300, 17             ; 3
        HDT 940, 8, 512, 17             ; 4
        HDT 940, 6, 512, 17             ; 5
        HDT 615, 4, 0xFFFF, 17          ; 6
        HDT 462, 8, 256, 17             ; 7
        HDT 733, 5, 0xFFFF, 17          ; 8
        HDT 900, 15, 0xFFFF, 17         ; 9
        HDT 820, 3, 0xFFFF, 17          ; 10
        HDT 855, 5, 0xFFFF, 17          ; 11
        HDT 855, 7, 0xFFFF, 17          ; 12
        HDT 306, 8, 128, 17             ; 13
        HDT 733, 7, 0xFFFF, 17          ; 14
        times 16 db 0                   ; 15, reserved
        HDT 612, 4, 0, 17               ; 16
        HDT 977, 5, 300, 17             ; 17
        HDT 977, 7, 0xFFFF, 17          ; 18
        HDT 1024, 7, 512, 17            ; 19
        HDT 733, 5, 300, 17             ; 20
        HDT 733, 7, 300, 17             ; 21
        HDT 733, 5, 300, 17             ; 22
        HDT 306, 4, 0, 17               ; 23
HDT_MAX equ 23
        times (47 - HDT_MAX) * 16 db 0  ; 24-47
