# SPDX-License-Identifier: MIT
"""M9e F7 driver: our PB686 POST in Unicorn with the real ATI option ROM at C000 and the minimal port model of atiemu.py.
python tools/m9e/atirun.py [--eeprom-zero] [--mono]   prints what the ROM's init did to 40:8A and friends. No vendor bytes are stored."""
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests')); sys.path.insert(0, str(ROOT / 'tools' / 'm9e'))
from harness import *
from priv import PH as PHYS
import atiemu

def run(defs=(), mono=False, ee=None, audit=False, rom=None, max_insn=400_000_000, hooks=True, stop=None, timing=None):
    img, syms = build(defs, board='pb686')
    rom = rom if rom is not None else atiemu.load_rom()
    ports = atiemu.AtiPorts() if rom is None or len(rom) > 4096 else atiemu.NullPorts()
    ports.ee_words = ee
    m = atiemu.make_machine(Machine, img, syms, cmos_default(), ports, rom)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    st = {'insn': 0, 'rombytes': 0, 'j': None, 'first': None, 'writes8a': []}
    bk = 0xF0000 + syms['entry.back']
    def at_back(uc, addr, size, ud): st.setdefault('tback', st.get('t', 0))
    m.uc.hook_add(UC_HOOK_CODE, at_back, None, bk, bk)
    def code(uc, addr, size, ud):
        st['insn'] += 1; st['rombytes'] += size
        if addr == 0xC0000 + 0x7642 and st['j'] is None:
            st['j'] = (uc.reg_read(UC_X86_REG_BX), st['insn'], st['rombytes']); st['tj'] = st.get('t', 0)
    m.uc.hook_add(UC_HOOK_CODE, code, None, 0xC0000, 0xC7FFF)
    def w8a(uc, access, addr, size, value, ud):
        st['writes8a'].append((uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP), value & 0xFF, st['insn']))
    m.uc.hook_add(UC_HOOK_MEM_WRITE, w8a, None, 0x48A, 0x48A)
    # audit: low-memory bytes the ROM READS before it has itself written them (= its inputs from the system BIOS), and every port it touches
    st['inputs'] = {}; st['own'] = set(); st['ports_r'] = {}; st['ports_w'] = {}
    def rd_low(uc, access, addr, size, value, ud):
        if uc.reg_read(UC_X86_REG_CS) != 0xC000: return
        for a in range(addr, addr + size):
            if a not in st['own']: st['inputs'][a] = st['inputs'].get(a, 0) + 1
    def wr_low(uc, access, addr, size, value, ud):
        if uc.reg_read(UC_X86_REG_CS) != 0xC000: return
        for a in range(addr, addr + size): st['own'].add(a)
    if audit:
        m.uc.hook_add(UC_HOOK_MEM_READ, rd_low, None, 0, 0x7FF)
        m.uc.hook_add(UC_HOOK_MEM_WRITE, wr_low, None, 0, 0x7FF)
    m.add_card(0x3D4)
    fin = 0xF0000 + syms['int19']
    if timing is None:
        cs, ip = m.boot(fin, max_insn=max_insn, max_resets=6)
    else:
        cs, ip = timed_boot(m, ports, st, syms, fin, timing)
    return m, ports, st, syms, (cs, ip)


def timed_boot(m, ports, st, syms, fin, T):
    """Like Machine.boot, but with a virtual clock: every instruction costs time (CPU clocks, ROM bytes fetched over the slow ISA path, I/O and video RAM
    cycles); IRQ0 arrives every 54.925 ms of virtual time and is delivered only when IF=1 (otherwise one stays latched, as an 8259 does), via the IVT vector
    POST installed (the option-ROM watchdog while the scan runs). T = dict(cpu_mhz, rom_us, io_us, vram_us, clocks)."""
    uc = m.uc
    m.fake_vga()
    st.update(t=0.0, ticks=0, delivered=0, pending=False, next=54925.0, wd_abort=None, ifwin=0)
    cpu_us = T.get('clocks', 7) / T['cpu_mhz']
    def cost(uc, addr, size, ud):
        c = cpu_us
        if 0xC0000 <= addr < 0xC8000:
            c += T['rom_us'] * size
            if 'rom_clocks' in T: c = T['rom_clocks'] / T['cpu_mhz'] + T['rom_us'] * size
        st['t'] += c
    uc.hook_add(UC_HOOK_CODE, cost, None, 0, 0xFFFFF)
    def memio(uc, access, addr, size, value, ud): st['t'] += T['vram_us']
    uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memio, None, 0xA0000, 0xBFFFF)
    def ioc(uc, port, size, ud):
        st['t'] += T['io_us']; return None
    wdc = 0x5F0
    while True:
        m.reset()
        pc = 0xFFFF0
        done = False
        while not done:
            try:
                uc.emu_start(pc, fin, 0, 256)
            except UcError as e:
                print('ERR', e, hex(uc.reg_read(UC_X86_REG_CS)), hex(uc.reg_read(UC_X86_REG_EIP))); return (0, 0)
            cs, ip = uc.reg_read(UC_X86_REG_CS), uc.reg_read(UC_X86_REG_EIP) & 0xFFFF
            pc = (cs << 4) + ip
            if m.reset_req: break
            if pc == fin: return cs, ip
            if st['t'] > T.get('max_s', 1e9) * 1e6: return cs, ip
            if st['t'] >= st['next']:
                st['next'] += 54925.0; st['pending'] = True
            fl = uc.reg_read(UC_X86_REG_EFLAGS)
            imr = m.imr21 if hasattr(m, 'imr21') else 0
            if st['pending'] and fl & 0x200 and not (ports.imr & 1):
                st['pending'] = False; st['delivered'] += 1
                sp = uc.reg_read(UC_X86_REG_SP); ss = uc.reg_read(UC_X86_REG_SS)
                sp = (sp - 6) & 0xFFFF
                uc.mem_write((ss << 4) + sp, ip.to_bytes(2, 'little') + cs.to_bytes(2, 'little') + (fl & 0xFFFF).to_bytes(2, 'little'))
                uc.reg_write(UC_X86_REG_SP, sp)
                off, seg = int.from_bytes(uc.mem_read(0x20, 2), 'little'), int.from_bytes(uc.mem_read(0x22, 2), 'little')
                uc.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300); uc.reg_write(UC_X86_REG_CS, seg); uc.reg_write(UC_X86_REG_EIP, off)
                pc = (seg << 4) + off
                if off == syms['wd_int08'] and seg == 0xF000: st['wd_ticks'] = st.get('wd_ticks', 0) + 1
        if not m.reset_req or m.resets > 6: return cs, ip


def report(m, ports, st, at, label):
    print('==', label)
    print('stopped at %04X:%04X' % at, 'insn in ROM:', st['insn'], 'bytes fetched from ROM:', st['rombytes'])
    print('step j entry (BX, insn, rombytes):', st['j'] and (hex(st['j'][0]),) + st['j'][1:], ' virtual time at j: %s ms' % (st.get('tj') and round(st['tj'] / 1000)))
    print('ROM returned to POST (entry.back) at virtual %s ms; IRQ0 delivered %s, watchdog ticks %s' % (st.get('tback') and round(st['tback'] / 1000), st.get('delivered'), st.get('wd_ticks')))
    print('40:8A =', hex(m.mem(0x48A, 1)[0]), ' writes:', [(hex(c), hex(i), hex(v), n) for c, i, v, n in st['writes8a']])
    print('40:84..8A', m.mem(0x484, 7).hex(), ' 40:10', m.mem(0x410, 2).hex(), ' 40:A8', m.mem(0x4A8, 4).hex(), ' 40:63', m.mem(0x463, 2).hex())

if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1:
        import os
        WD = int(os.environ.get('WD', '0'))
        for rom_us in [float(x) for x in sys.argv[1:]]:
            T = dict(cpu_mhz=12.0, rom_us=rom_us, io_us=1.0, vram_us=1.0, clocks=6)
            m, ports, st, syms, at = run(timing=T, defs=(('-DWD_TICKS=%d' % WD,) if WD else ()))
            report(m, ports, st, at, 'timed: ROM %.2f us/byte' % rom_us)
        raise SystemExit
    m, ports, st, syms, at = run()
    print('stopped at %04X:%04X' % at, 'insn in ROM:', st['insn'], 'bytes fetched from ROM:', st['rombytes'])
    print('step j entry (BX, insn, rombytes):', st['j'] and (hex(st['j'][0]),) + st['j'][1:])
    print('40:8A =', hex(m.mem(0x48A, 1)[0]), ' writes:', [(hex(c), hex(i), hex(v), n) for c, i, v, n in st['writes8a']])
    print('40:84..8A', m.mem(0x484, 7).hex(), ' 40:10', m.mem(0x410, 2).hex(), ' 40:A8', m.mem(0x4A8, 4).hex(), ' 40:63', m.mem(0x463, 2).hex())
    print('unknown ports', {hex(k): v for k, v in ports.unknown.items()})
