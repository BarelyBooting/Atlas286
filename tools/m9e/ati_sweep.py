# SPDX-License-Identifier: MIT
"""M9e F7: how robust is the 'the 2.2 s watchdog aborted the ATI init' conclusion against the clock model? For each (ROM-fetch us/byte, video-RAM us/access) the virtual time
to init step j with no watchdog, the IRQ0 ticks delivered (IF=1) by then, and whether a 40-tick watchdog would have aborted. python tools/m9e/ati_sweep.py > results/m9e/ati-sweep.txt"""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools' / 'm9e'))
import atirun
print('CPU 12 MHz, 6 clocks per instruction on average; one PIT tick = 54.925 ms; ticks counted only while IF=1; watchdog limit 40 ticks (M9d2) or 546 (M9e)')
print('rom_us/byte  vram_us/access | step j reached at (s) | ticks delivered by j | M9d2 watchdog (40) aborts?')
for rom in (0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.75, 1.0):
    for vram in (0.25, 0.5, 1.0):
        T = dict(cpu_mhz=12.0, rom_us=rom, io_us=1.0, vram_us=vram, clocks=6)
        m, ports, st, syms, at = atirun.run(defs=('-DWD_TICKS=60000',), timing=T)
        tj = st.get('tj', 0) / 1e6
        wd = st.get('wd_ticks', 0)
        print(f'{rom:10.2f} {vram:14.2f} | {tj:20.2f} | {wd:20d} | {"yes" if wd >= 40 else "no"}')
