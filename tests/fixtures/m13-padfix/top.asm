; M13 fixture for tests/test_m13_tierb.py T7b (NOT a BIOS): a 64 KB image whose CODE holds FFh exactly at the usual low-half lane pads 7FFCh and 7FFDh
; (31 FF = xor di, di, the byte pattern that crashed a RED build's Setup), with no free FFh run in the low half except the two reserved bytes at offsets 0 and 1.
; tools/build.py must balance the lanes WITHOUT touching those two code bytes.
        cpu 286
        bits 16
        org 0
        db 0xFF, 0xFF                           ; the two reserved bytes (free, as boards/pb686/board.asm reserves them)
        times 0x7FFA - ($ - $$) db 0x90
        db 0x31, 0x31, 0xFF, 0xFF, 0xB0         ; xor si, si (31 31 is not used; any bytes) ... 7FFCh = FFh, 7FFDh = FFh: code, not free space
        times 0xFF00 - ($ - $$) db 0x90
        times 0x10000 - ($ - $$) db 0xFF        ; a free run in the high half (FFECh/FFEDh lie inside it)
