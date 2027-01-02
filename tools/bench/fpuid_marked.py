#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Diagnosis (E): build an INSTRUMENTED copy of tools/benchkit/fpuid.asm that sends one letter on COM1 (direct port I/O, bounded) at each stage, so the last letter before a
stop names the stage.  The original source is not edited; the instrumented copy is a generated file under build/ (never committed).

  python tools/bench/fpuid_marked.py OUT.asm          then:  nasm -f bin -o FPUIDM.COM OUT.asm

Letters: a entry, b banner printed, c FNINIT done, d settle done, e FNSTSW done, f status tested, g present, h NONE branch, i flush done, j DOS exit about to run.
"""
import pathlib, sys

SRC = pathlib.Path(__file__).resolve().parent.parent / 'benchkit' / 'fpuid.asm'


def main():
    out = pathlib.Path(sys.argv[1])
    t = SRC.read_text().replace('\r\n', '\n')

    def after(anchor, letter, nth=1):
        nonlocal t
        i = -1
        for _ in range(nth):
            i = t.index(anchor, i + 1)
        j = i + len(anchor)
        t = t[:j] + "\n        mov al, '%s'\n        call mk" % letter + t[j:]

    class Src(str):                # every anchor must still be in the source: a marker that was quietly left out would name the wrong stage
        def replace(self, a, b, n=-1):
            if a not in self: raise SystemExit('REFUSED: not in fpuid.asm any more: %r' % a)
            return Src(str.replace(self, a, b, n))
    t = Src(t).replace('start:  cld\n', "start:  cld\n        call mk_init\n        mov al, 'a'\n        call mk\n", 1)
    # b: right after the banner call
    t = t.replace("        call out\n        ; ---- 1. presence", "        call out\n        mov al, 'b'\n        call mk\n        ; ---- 1. presence", 1)
    if len(sys.argv) > 2 and sys.argv[2] == 'k':     # variant: read the status byte into a register first and announce it (is it the memory read that stops?)
        t = t.replace("        cmp byte [sw], 0\n        jne nofpu", "        mov bl, [sw]\n        mov al, 'k'\n        call mk\n        cmp bl, 0\n        jne nofpu", 1)
    t = t.replace("        fninit\n        mov cx, 200","        fninit\n        mov al, 'c'\n        call mk\n        mov cx, 200", 1)
    t = t.replace(".settle: loop .settle", ".settle: loop .settle\n        mov al, 'd'\n        call mk", 1)
    t = t.replace("        fnstsw [sw]\n", "        fnstsw [sw]\n        mov al, 'e'\n        call mk\n", 1)
    t = t.replace("        jne nofpu\n        fnstcw [cw]", "        jne nofpu\n        mov al, 'f'\n        call mk\n        fnstcw [cw]", 1)
    t = t.replace("nofpu:  mov si, s_none", "nofpu:  mov al, 'h'\n        call mk\n        mov si, s_none", 1)
    t = t.replace("        call out\n        call flush\n        mov cl, '1'\n", "        call out\n        call flush\n        mov al, 'i'\n        call mk\n        mov cl, '1'\n", 1)
    t = t.replace(".x:     mov al, [s_xc]\n", ".x:     mov al, 'j'\n        call mk\n        mov al, [s_xc]\n", 1)
    t += '''
mk_init:
        mov dx, 0x3FB
        mov al, 0x80
        out dx, al
        mov dx, 0x3F8
        mov al, 12
        out dx, al
        inc dx
        xor al, al
        out dx, al
        mov dx, 0x3FB
        mov al, 3
        out dx, al
        ret
mk:     push dx
        push cx
        push ax
        mov cx, 0xFFFF
.w:     mov dx, 0x3FD
        in al, dx
        test al, 0x20
        jnz .go
        loop .w
.go:    pop ax
        mov dx, 0x3F8
        out dx, al
        pop cx
        pop dx
        ret
'''
    out.write_text(t.replace('\n', '\r\n'))


if __name__ == '__main__':
    main()
