# SPDX-License-Identifier: MIT
"""B2 under Unicorn: RAM parity NMI (port 61h bit 2) as a Setup option, default OFF (D23), armed only after a successful full-memory init (fill F1 + test B1) and only on request.
Usage: python tests/test_b2.py (builds the image itself, once per RED switch)   B1_BOARD=86box-neat for the NEAT image.
Evidence label U (a model of the CPU, RAM, 61h, CMOS): NOT 86Box (it has no parity), NOT iron. Every guard has a RED build ('PASS RED ...' = the build broke the named check)."""
import sys, os, re, pathlib; sys.path.insert(0, 'tests')
from memmodel import *
from screen import STOP
from setupnav import SetupNav
ROOT = pathlib.Path(__file__).resolve().parent.parent
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', msg)
def wr(m, a, v, n=2): m.uc.mem_write(a, int(v).to_bytes(n, 'little'))
EXT0 = 0x100000
FAULT = lambda m: m.stuck(EXT0 + 0x10000 + 5 * 128 + 4, set=0x0008)            # a stuck bit in extended memory: a non-fatal fault (B1 shortens the extended size)

def boot(defs=(), parity=False, faults=(), cmos=None, ram_kb=1280, thorough=False):
    img, syms = build(tuple(defs), board=board)
    m = B1M(img, syms, cmos if cmos is not None else cmos_b1(thorough, parity), ram_kb=ram_kb)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.snap = None
    a = 0xF0000 + syms['post_scratch_clear']
    m.uc.hook_add(UC_HOOK_CODE, lambda uc, ad, sz, ud: setattr(m, 'snap', bytes(uc.mem_read(PRIV_PHYS, 0x400))), None, a, a)
    for f in faults: f(m)
    m.syms, m.fin = syms, 0xF0000 + syms['int19']
    cs, ip = m.boot(m.fin, max_insn=60_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == m.fin
    return m
def last61(m): return m.p61log[-1] if m.p61log else None
def armed(m): return last61(m) is not None and last61(m)[1] & 0x04 == 0

# ---------------------------------------------------------------------------------------------- spec list
# P0 default (option Off): the final 61h state is exactly what F1b left: IOCHK check on, RAM parity check OFF (bit 2 set)
# P1 option On + clean cold boot: parity armed (bit 2 clear), written at the END of POST (after checkpoint 0Ch, i.e. after the fill and the test), IOCHK still on
# P2 option On but the memory test found a fault: NOT armed; P3 option On, test disabled in the build (no verdict): NOT armed
# P4 warm boot: the verdict of the last cold boot is carried across (armed after a clean cold boot, not after a faulted one, not when the block is gone, not with the option Off)
# P5 the NMI handler says which: parity, IOCHK, both; a parity NMI halts (class F of the B3 table: checkpoint, beeps)
# P6 Setup: row on the Advanced page, default Off, toggles CMOS 3Dh bit 7 and nothing else, checksums valid, defaults load it Off
m0 = boot()
check('P0 default (Setup option Off, the shipped default): the final write to port 61h leaves the RAM parity check OFF (bit 2 set) and the I/O channel check ON (bit 3 clear) - the F1b state', m0.reached and last61(m0) is not None and last61(m0)[1] & 0x0C == 0x04, f'61h writes={[hex(v) for _, v in m0.p61log]}')
mb = boot(cmos=bytearray(128))
check('P0b the same after CMOS defaults are loaded (blank NVR): the default is Off', mb.reached and last61(mb) is not None and last61(mb)[1] & 0x0C == 0x04, f'61h writes={[hex(v) for _, v in mb.p61log]}')

m1 = boot(parity=True)
check('P1a option On + clean cold boot (fill and Quick test passed): parity armed - the final 61h write has bits 3 AND 2 clear', m1.reached and armed(m1) and last61(m1)[1] & 0x0C == 0, f'61h writes={[hex(v) for _, v in m1.p61log]} verdict={m1.snap[P["MT_STAT"]] if m1.snap else None} safe={m1.snap[P["MT_SAFE"]] if m1.snap else None}')
check('P1b ... and it is armed at the END of POST: every 61h write that clears bit 2 comes after checkpoint 0Ch (after the memory test and the fill)', all(n >= 12 for n, v in m1.p61log if v & 4 == 0) and any(v & 4 == 0 for n, v in m1.p61log), f'{[(n, hex(v)) for n, v in m1.p61log]}')
mt = boot(parity=True, thorough=True)
check('P1c option On + Thorough test passed: armed too', mt.reached and armed(mt), '')

m2 = boot(parity=True, faults=[FAULT])
check('P2 option On but the RAM test found a fault in extended memory: parity stays OFF (the verdict is not "passed"), POST goes on', m2.reached and not armed(m2) and m2.snap[P['MT_STAT']] == 2 and m2.snap[P['MT_SAFE']] == 0, f'61h={[hex(v) for _, v in m2.p61log]} stat={m2.snap[P["MT_STAT"]]}')
m3 = boot(('-DNO_B1_TEST',), parity=True)
check('P3 option On but the build has no memory test (no verdict): parity stays OFF', m3.reached and not armed(m3) and m3.snap[P['MT_SAFE']] == 0, f'61h={[hex(v) for _, v in m3.p61log]}')

# P4: warm boots
def warm(m, mutate=None):
    m.p80.clear(); m.p61log.clear(); m.snap = None
    m.uc.mem_write(0xB8000, bytes(4000))
    m.kbc_status |= 4
    wr(m, 0x472, 0x1234)
    if mutate: mutate(m)
    cs, ip = m.boot(m.fin, max_insn=60_000_000, max_resets=40)
    m.reached = (cs << 4) + ip == m.fin
    return m
mw = warm(boot(parity=True))
check('P4a warm boot after a CLEAN cold boot, option On: parity armed again (the verdict MT_SAFE was carried over the wipe of the private block)', mw.reached and armed(mw) and mw.snap[P['MT_STAT']] == 3 and mw.snap[P['MT_SAFE']] == 1, f'61h={[hex(v) for _, v in mw.p61log]} safe={mw.snap[P["MT_SAFE"]]}')
mw2 = warm(boot(parity=True, faults=[FAULT]))
check('P4b warm boot after a FAULTED cold boot: NOT armed (the bad verdict is carried too)', mw2.reached and not armed(mw2) and mw2.snap[P['MT_SAFE']] == 0, f'61h={[hex(v) for _, v in mw2.p61log]}')
def kill_block(m): m.uc.mem_write(PRIV_PHYS, bytes(8))
mw3 = warm(boot(parity=True), kill_block)
check('P4c warm boot whose old private block is gone (signature destroyed): NOT armed (no verdict to trust)', mw3.reached and not armed(mw3), f'61h={[hex(v) for _, v in mw3.p61log]}')
def option_off(m): m.cmos[0x3D] = 0
mw4 = warm(boot(parity=True), option_off)
check('P4d warm boot after a clean cold boot but the option is Off now: NOT armed', mw4.reached and not armed(mw4), '')
mc = boot(parity=True)
mc2 = warm(mc); mc3 = warm(mc2)
check('P4e a second warm boot in a row keeps the verdict (the carry chains)', mc3.reached and armed(mc3), '')

# P5: NMI handler
def nmi(p61):
    m = boot(parity=True)
    m.p80.clear(); m.ev.clear(); m.p61_in = p61
    uc = m.uc
    uc.reg_write(UC_X86_REG_SS, 0x30); uc.reg_write(UC_X86_REG_SP, 0xF0 - 6)
    uc.mem_write(0x300 + 0xF0 - 6, (m.stub).to_bytes(2, 'little') + (0xF000).to_bytes(2, 'little') + (2).to_bytes(2, 'little'))
    uc.mem_write(0xB8000, bytes(4000))
    uc.reg_write(UC_X86_REG_CS, 0xF000); uc.reg_write(UC_X86_REG_DS, 0x40)
    try: uc.emu_start(0xF0000 + m.syms['nmi_int'], 0xF0000 + m.stub, 0, 3_000_000)
    except UcError: pass
    m.at = uc.reg_read(UC_X86_REG_EIP) + 0xF0000
    m.scr = screen(m)
    return m
mp = nmi(0x80)
check('P5a NMI with the parity latch (61h bit 7): the screen says "Parity error", NOT "I/O channel check"; checkpoint FAh; the handler never returns', mp.scr.has('Parity error', STOP) and mp.scr.lacks('I/O channel') and 0xFA in mp.p80 and mp.at != 0xF0000 + mp.stub, f'p80={mp.p80}')
mi = nmi(0x40)
check('P5b NMI with the I/O channel check latch (bit 6): "I/O channel check", NOT "Parity error"; checkpoint FBh; halts', mi.scr.has('I/O channel check', STOP) and mi.scr.lacks('Parity') and 0xFB in mi.p80 and mi.at != 0xF0000 + mi.stub, f'p80={mi.p80}')
mx = nmi(0xC0)
check('P5c both latches: both texts are shown (I/O channel first, then the parity condition that halts); checkpoint FAh', mx.scr.has('I/O channel check', LOG) and mx.scr.has('Parity error', STOP) and 0xFA in mx.p80 and mx.at != 0xF0000 + mx.stub, f'p80={mx.p80}')
check('P5d armed or not, the handler of an NMI that is neither (the IRQ13 path calls it): returns at once, no text, no checkpoint', (lambda m: m.at == 0xF0000 + m.stub and not m.p80 and m.scr.lacks('Parity'))(nmi(0x00)), '')

# P6: Setup
UP, DN, LF, RT, TAB, ENT, ESC, F10 = 0x4800, 0x5000, 0x4B00, 0x4D00, 0x0F09, 0x1C0D, 0x011B, 0x4400
img_s, syms_s = build((), board=board)
PAR = SetupNav(board).keys('RAM parity check (NMI)')
import test_setup as TS                       # M11: F10 now opens the leave dialog (more keys than the 16-slot BDA ring holds): the Setup key feeder lives in test_setup
def setup_run(cmos, keys):
    m = TS.setup_machine(img_s, syms_s, cmos, keys)
    m.call('setup_main')
    return m
from screen import Screen, setup_any
def row(m, r): return Screen.read(m).row_text(r, setup_any())     # characters AND attribute (a Setup text cell must carry one of Setup's own attributes, derived from setup.asm)
c = cmos_default(checksum=False); c[0x3D] = 0x41; fix_sums(c)
m = setup_run(bytearray(c), PAR)
rows = [row(m, r) for r in range(4, 18)]
rr = [r for r in rows if 'RAM parity check (NMI)' in r]
check('P6a the Advanced page has the row "RAM parity check (NMI)" and it shows Off by default', len(rr) == 1 and 'Off' in rr[0].split('(NMI)')[1], ascii(rr))
c = bytearray(c); m = setup_run(c, PAR + [RT] + TS.SAVE)
check('P6b Right on that row, F10: CMOS 3Dh bit 7 set, the other bits of 3Dh unchanged (41h -> C1h), both checksums valid', c[0x3D] == 0xC1 and sums_ok(c), f'3Dh={c[0x3D]:02X} sums_ok={sums_ok(c)}')
c = bytearray(cmos_default(checksum=False)); c[0x3D] = 0xC1; fix_sums(c); m = setup_run(c, PAR + [RT] + TS.SAVE)
check('P6c ... and Right again turns it Off (the option is a plain Off/On toggle, nothing else in 3Dh moves)', c[0x3D] == 0x41 and sums_ok(c), f'3Dh={c[0x3D]:02X}')

# ---------------------------------------------------------------------------------------------- RED builds
r = boot(('-DBUG_B2_NOOPT',))
check('RED BUG_B2_NOOPT: parity armed whatever Setup says - the default-Off check P0 must FAIL', armed(r), f'61h={[hex(v) for _, v in r.p61log]}')
r = boot(('-DBUG_B2_NOVERDICT',), parity=True, faults=[FAULT])
check('RED BUG_B2_NOVERDICT: parity armed although the test found a fault - P2 must FAIL', armed(r), f'61h={[hex(v) for _, v in r.p61log]}')
r = boot(('-DBUG_B2_NOVERDICT_SET',), parity=True)
check('RED BUG_B2_NOVERDICT_SET: the memory test never hands over its verdict - a clean cold boot does NOT arm parity (P1a must FAIL)', not armed(r), f'61h={[hex(v) for _, v in r.p61log]}')
r = warm(boot(('-DBUG_B2_NOCARRY',), parity=True))
check('RED BUG_B2_NOCARRY: the verdict is not carried over the wipe of the private block - a warm boot does NOT arm parity (P4a must FAIL)', not armed(r), f'61h={[hex(v) for _, v in r.p61log]}')

print('INFO  could-not-run in U / E: a REAL parity error (86Box has no parity bits; the RAMBANK of the PB686 reports on the I/O channel check line, M9d F1), a real NMI delivered by hardware, the soak the roadmap asks for before the default may flip (100 cold boots, a long Windows session, RAMBANK fitted and removed): iron only, the owner.')
print(f"RESULT {tally['PASS']} PASS {tally['FAIL']} FAIL")
sys.exit(1 if tally['FAIL'] else 0)
