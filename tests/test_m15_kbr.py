# SPDX-License-Identifier: MIT
"""M15 KBR (G08 and the LED resync; switch M15_NO_KBR; D79, M15Q-11 YES) under Unicorn (evidence U: a model of the CPU, the 8042 and a keyboard; NOT iron, NOT 86Box).
Usage: python tests/test_m15_kbr.py            (builds pb686 and 86box-neat, the -DM15_NO_KBR fallback and every RED build itself)
Exit 1 if a good-build check FAILs, a RED is NOT caught, or the fallback build passes a check it cannot pass (a check that never fails is not a check).

THE CONTRACT (docs/M15-GROUP-CONTRACTS-2026-10-13.md section 5, records branch; own words there): at POST the keyboard interface and the keyboard reach a known state, never
halting, every wait bounded. (1) the 8042 interface test (ABh) in the self-test block, before spd_apply, its answer reported raw when it is not 00h; (2) after the B5 45h
re-enable and before led_post, the keyboard reset (FFh): FAh then AAh, AAh alone, a fail byte, or nothing within the bound; a resend (FEh) retried a bounded number of times;
every non-pass outcome is one POST line with the raw bytes (puts: screen and the COM1 mirror); (3) the command byte ends 45h and the keyboard ends enabled (F4h acknowledged, or
the failure reported); (4) a warm POST (40:72 = 1234h) does not reset the keyboard, it only re-sends the enable and the LEDs; (5) led_post: EDh taken but its data byte refused
three times -> exactly one enable, the 40:97 error bit kept; (6) bounded total time.

THE MODEL (KBRM below, on tests/test_m13_kbc.py KM): an 8042 with an output-buffer queue, the command byte, the output port (D0h / D1h) in two worlds for bits 6/7 under ADh
(`low`: read low, KM's synthetic world; `high`: read as written, the measured PB686 profile, D72), ABh answered with `if_answer` (None = no answer), an input buffer that can
stick full, and a keyboard that answers FFh with `reset_reply` (FAh AAh by default; FEh `resend_n` times first), F4h / EDh / data bytes with FAh, refuses LED data bytes with
FEh (`led_data_fail`), or is absent. Stale and late bytes are injected at named points (the 45h command-byte write; a symbol of the image). Not a real 8042: no timing, the
D8742 / Phoenix firmware behaviour is NOT MEASURED (whether ABh moves output-port bit 2 on the PB686 is unknown: `ab_forces_bit2` is the pessimistic world).
Expectations derive from the model and the image's symbols; the time bound derives from the constants in src/core/post.asm; none is typed.

Checks (each GREEN on the full build; the RED switch that must make it FAIL; contract fixture in brackets):
  KB0  interface test answer 01h, and no answer: one '8042 interface test' line with the raw byte / 'no answer'; 00h: no line             BUG_M15_KBR_IFIGNORE          [contract 1]
  KB1  healthy keyboard, cold POST: one ABh, one FFh, one F4h at POST, no KBR line, command byte 45h, output buffer empty, LEDs sent          BUG_M15_KBR_NOENABLE           [R12 normal]
  KB2  input buffer stuck full after the 45h write: POST reaches INT 19h within the budget, the reset line says 'no answer'                   BUG_M15_KBR_UNBOUNDED          [R1]
  KB3  keyboard absent: POST reaches INT 19h and the monitor window, one 'Keyboard reset' line, KBR's status reads within the derived bound  BUG_M15_KBR_HALT, _UNBOUNDED   [R2, R12]
  KB4  stale AAh in the output buffer before FFh and a spare FAh after the BAT: drained, no line, buffer empty at INT 19h                     BUG_M15_KBR_NODRAIN            [R3]
  KB5  FEh answered 10 times: FFh sent exactly KBR_SENDS times, a line with FE, F4h still sent; FEh once: two sends, no line                BUG_M15_KBR_RESEND_UNBOUNDED   [R4]
  KB6  BAT fails (FAh FCh): a line with 'FA FC', then F4h sent and acknowledged, command byte 45h                                            BUG_M15_KBR_NOENABLE           [R5]
  KB7  BAT never comes; a late FAh arrives after the BAT bound (at kbr_post.none): drained before F4h, buffer empty at INT 19h               BUG_M15_KBR_NODRAIN            [R6]
  KB8  end state on the healthy and the failing path: command byte 45h, F4h acknowledged                                                    BUG_B5_NO45                    [R7]
  KB9  order: ABh before spd_apply (pb686) and a20_post; FFh after the last 45h write and before led_post; F4h after FFh, before led_post     BUG_M15_KBR_ORDER, _LATE_IFTEST [R8]
  KB10 warm POST (40:72 = 1234h, system flag set): no FFh, F4h and the LEDs sent, no line                                                   BUG_M15_KBR_WARMRESET          [R9]
  KB11 pb686, ABh forcing output-port bit 2 (pessimistic world): SPD_CUR and the output port equal at kbr_post entry and at led_post entry,
       and the port's speed bit equals SPD_CUR's at INT 19h (86box-neat: n/a, no speed line)                                               BUG_M15_KBR_LATE_IFTEST        [R10]
  KB12 LED data byte refused three times: exactly one F4h after led_post starts, the keyboard not left waiting, 40:97 bit 7 set, KBD-NA line   BUG_M15_KBR_NORESYNC           [R11]
The fallback build (-DM15_NO_KBR, today's path) must FAIL every check except KB2-reach / KB3-reach style parts it shares with L0: it is reported per check as
'fallback fails' (expected) or 'fallback holds' (only allowed for the checks listed in FALLBACK_HOLDS, each with its reason).
"""
import sys, os, re, collections, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tests'))
from harness import *
from priv import P, PH
from memmodel import cmos_b1
import test_m13_kbc as K13            # the 8042 model KM (importing runs no test: its main is guarded)

tally = collections.Counter()
KIND = ['good']
def check(name, ok, msg=''):
    ok = bool(ok)
    if KIND[0] == 'good':
        tally['PASS' if ok else 'FAIL'] += 1
        print('PASS' if ok else 'FAIL', name, '|', str(msg)[:420])
    else:
        print('     (%s) %s' % ('holds' if ok else 'fails', name), '|', str(msg)[:300])
    return ok
def rd(m, a, n=2): return int.from_bytes(m.mem(a, n), 'little')

# ---- constants of the bound, derived from the source (absent on a build without KBR: the bound check then FAILs, it is never skipped)
_SRC = (ROOT / 'src/core/post.asm').read_text(errors='replace')
def _const(name):
    m = re.search(r'^%s\s+equ\s+(\d+)' % name, _SRC, re.M)
    return int(m.group(1)) if m else None
KBR_BAT_N, KBR_SENDS, KBR_BYTES = _const('KBR_BAT_N'), _const('KBR_SENDS'), _const('KBR_BYTES')
def kbr_read_bound():
    """port-64h reads KBR may spend between its entry and led_post: the shared BAT budget, one 65536-read restart per byte taken, one bounded IBF wait per send,
    F4h by led_poll (3 sends, each an IBF wait and a reply wait), and the drains (16 each). None when the constants are absent."""
    if None in (KBR_BAT_N, KBR_SENDS, KBR_BYTES): return None
    return (KBR_BAT_N + KBR_SENDS * KBR_BYTES + KBR_SENDS + 6) * 65536 + (KBR_SENDS + 1) * 16 + 64

LINES = ('8042 interface test', 'Keyboard reset', 'Keyboard enable')

class KBRM(K13.KM):
    def __init__(s, img, syms, cmos, world='low', if_answer=0x00, reset_reply=(0xFA, 0xAA), resend_n=0, kbd=True, led_data_fail=False, ibf_stuck_after45=False,
                 stale_after45=(), extra_after_reset=(), late_at=None, late_bytes=(), ab_forces_bit2=False, **k):
        s.world, s.if_answer, s.reset_reply, s.resend_n, s.kbd = world, if_answer, list(reset_reply), resend_n, kbd
        s.led_data_fail, s.ibf_stuck_after45, s.stale_after45, s.extra_after_reset = led_data_fail, ibf_stuck_after45, list(stale_after45), list(extra_after_reset)
        s.ab_forces_bit2 = ab_forces_bit2
        s.kev, s.text, s.cmdbyte, s.ibf_stuck, s.led_wait, s.led_mask_got, s.n64, s.marks = [], [], None, False, False, None, 0, {}
        s.q_at_f4 = None
        super().__init__(img, syms, cmos, **k)
        uc = s.uc
        def at(name, fn=None):
            if name in syms:
                a = 0xF0000 + syms[name]
                def cb(uc_, addr, size, ud, name=name, fn=fn):
                    s.kev.append(('at', name)); s.marks.setdefault(name, []).append(s.n64)
                    if fn: fn()
                uc.hook_add(UC_HOOK_CODE, cb, None, a, a)
        for n in ('spd_apply', 'a20_post', 'led_post', 'kbr_post', 'mon_window', 'a20_final', 'int19', 'entry.cold'):
            at(n)
        if late_at:
            at(late_at, lambda: s.q.extend(late_bytes))
        if 'putc' in syms:
            a = 0xF0000 + syms['putc']
            uc.hook_add(UC_HOOK_CODE, lambda uc_, addr, size, ud: s.text.append(chr(uc_.reg_read(UC_X86_REG_AX) & 0xFF)), None, a, a)
    def port_read(s):
        return s.port if s.world == 'high' else super().port_read()
    def _in(s, uc, port, size, ud):
        v = super()._in(uc, port, size, ud)
        if port == 0x64:
            s.n64 += 1
            if s.ibf_stuck: v |= 2
        return v
    def _out(s, uc, port, size, val, ud):
        val &= 255
        if port == 0x64:
            s.kev.append(('cmd', val))
            super()._out(uc, port, size, val, ud)
            if val == 0xAB:
                if s.ab_forces_bit2: s.port |= 4
                if s.if_answer is not None: s.q.append(s.if_answer)
            return
        if port == 0x60 and s.expect == 'cmd':
            s.cmdbyte = val; s.kev.append(('cb', val))
            super()._out(uc, port, size, val, ud)
            if val == 0x45:
                if s.ibf_stuck_after45: s.ibf_stuck = True
                s.q.extend(s.stale_after45); s.stale_after45 = []
            return
        if port == 0x60 and s.expect is None:                  # a byte for the keyboard
            s.log.append(('data', val))
            if s.ibf_stuck: return                              # the 8042 never takes it (a writer that ignored IBF loses it)
            s.kev.append(('kb', val))
            if not s.kbd: return
            if s.led_wait and val < 0x80:                       # the LED data byte
                if s.led_data_fail: s.q.append(0xFE); return    # refused: the keyboard keeps waiting for a data byte
                s.led_wait = False; s.led_mask_got = val; s.q.append(0xFA); return
            s.led_wait = False                                  # a command byte ends any wait for data
            if val == 0xF4 and s.q_at_f4 is None: s.q_at_f4 = list(s.q)      # 2026-10-26: what waits in the output buffer when POST enables the keyboard
            if val == 0xED: s.led_wait = True; s.q.append(0xFA)
            elif val == 0xFF:
                if s.resend_n > 0: s.resend_n -= 1; s.q.append(0xFE)
                else: s.q.extend(s.reset_reply); s.q.extend(s.extra_after_reset)
            else: s.q.append(0xFA)
            return
        super()._out(uc, port, size, val, ud)

def mk(B, port=0x49, saved_speed=None, **kw):
    img, syms = B
    c = cmos_b1(False)
    if saved_speed is not None:
        c[0x34] = (c[0x34] & ~1) | saved_speed
        fix_sums(c)
    m = KBRM(img, syms, c, port=port, ram_kb=2048, **kw)
    if 'mon_window' in syms: m.uc.mem_write(0xF0000 + syms['mon_window'], bytes([0xC3]))
    m.uc.mem_write(0xF0000 + syms['post_setup_hook'], bytes([0xC3]))
    m.add_card(0x3D4)
    m.syms = syms
    return m

def post(m, max_insn=150_000_000):
    fin = 0xF0000 + m.syms['int19']
    cs, ip = m.boot(fin, max_insn=max_insn, max_resets=40)
    m.reached = (cs << 4) + ip == fin
    return m

def ix(ev, e, last=False):
    hits = [i for i, x in enumerate(ev) if x == e]
    return (hits[-1] if last else hits[0]) if hits else None
def kbw(m, v): return [i for i, x in enumerate(m.kev) if x == ('kb', v)]
def text(m): return ''.join(m.text)
def kbr_lines(m): return [l for l in text(m).replace('\r', '').split('\n') if l.startswith(LINES)]
NA_RESET = 'Keyboard: no answer to reset, carrying on'    # AR-96 (D281); before: 'Keyboard: no answer to reset, continuing' (D143 1D / D146): the reset-got-no-byte line (was 'Keyboard reset (FFh): no answer, continuing')
def na_lines(m): return [l for l in text(m).replace('\r', '').split('\n') if l == NA_RESET]
def before(a, b): return a is not None and b is not None and a < b

def run_checks(B, tag, board, only=None):
    res = {}
    want = lambda n: only is None or n in only
    def ck(name, ok, msg):
        res[name] = bool(ok)
        check(f'{name} [{tag}] ' + DESC[name], ok, msg)
    pb = board == 'pb686'
    worlds = ('low', 'high') if pb else ('low',)
    if want('KB0'):
        out = []
        for ans, needle in ((0x01, '8042 interface test (ABh): 01'), (None, '8042 interface test (ABh): no answer')):
            m = post(mk(B, if_answer=ans))
            out.append((m.reached, needle in text(m), len([l for l in kbr_lines(m) if l.startswith(LINES[0])])))
        m0 = post(mk(B))
        ok = all(r and h and n == 1 for r, h, n in out) and m0.reached and not [l for l in kbr_lines(m0) if l.startswith(LINES[0])] and m0.kev.count(('cmd', 0xAB)) == 1
        ck('KB0', ok, f'(reached, raw line present, interface-test lines) for 01h / none: {out}; 00h: ABh x{m0.kev.count(("cmd", 0xAB))} lines={kbr_lines(m0)}')
    for w in worlds:
        if not (want('KB1') or want('KB8') or want('KB9')): break
        m = post(mk(B, world=w))
        ff, f4, led = kbw(m, 0xFF), kbw(m, 0xF4), ix(m.kev, ('at', 'led_post'))
        f4post = [i for i in f4 if led is not None and i < led]
        if want('KB1'):
            ck('KB1', m.reached and m.kev.count(('cmd', 0xAB)) == 1 and len(ff) == 1 and len(f4post) == 1 and not kbr_lines(m) and m.cmdbyte == 0x45 and not m.q
               and m.led_mask_got is not None, f'world={w} reached={m.reached} ABh x{m.kev.count(("cmd", 0xAB))} FFh x{len(ff)} F4h at POST x{len(f4post)} lines={kbr_lines(m)} '
               f'command byte={m.cmdbyte} buffer={[hex(v) for v in m.q]} LED mask={m.led_mask_got}')
        if want('KB8'):
            m6 = post(mk(B, world=w, reset_reply=(0xFA, 0xFC)))
            ends = [(mm.cmdbyte, bool([i for i in kbw(mm, 0xF4) if before(i, ix(mm.kev, ('at', 'led_post')))]), mm.reached) for mm in (m, m6)]
            ck('KB8', all(c == 0x45 and e and r for c, e, r in ends), f'world={w} (command byte at the end, F4h at POST, reached) healthy / BAT fail: {ends}')
        if want('KB9'):
            ab = ix(m.kev, ('cmd', 0xAB))
            sa = ix(m.kev, ('at', 'spd_apply')) if pb else None
            a2 = ix(m.kev, ('at', 'a20_post'))
            l45 = ix(m.kev, ('cb', 0x45), last=True)
            o = [before(ab, a2), before(ab, sa) if pb else True, len(ff) == 1 and before(l45, ff[0]) and before(ff[0], led),
                 bool(f4post) and before(ff[0] if ff else None, f4post[0])]
            ck('KB9', all(o), f'world={w} [ABh<a20_post, ABh<spd_apply{"" if pb else " (n/a: no speed line)"}, last 45h<FFh<led_post, FFh<F4h<led_post] = {o}; '
               f'indices ABh={ab} spd_apply={sa} a20_post={a2} last45h={l45} FFh={ff} F4h={f4} led_post={led}')
    if want('KB2'):
        m = post(mk(B, ibf_stuck_after45=True), max_insn=200_000_000)
        # D146: fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed (was: 'Keyboard reset (FFh): no answer' in a KBR line)
        ck('KB2', m.reached and bool(na_lines(m)),
           f'reached={m.reached} lines={kbr_lines(m)} no-answer lines={na_lines(m)} keyboard bytes taken after the stick={[hex(v) for k, v in m.kev if k == "kb"]}')
    if want('KB3'):
        m = post(mk(B, kbd=False), max_insn=200_000_000)
        k0, k1 = (m.marks.get('kbr_post') or [None])[0], (m.marks.get('led_post') or [None])[0]
        spent = (k1 - k0) if k0 is not None and k1 is not None else None
        bound = kbr_read_bound()
        rl = na_lines(m)        # D146: fixture invalidated by an intentional contract change; semantic assertion retained; no acceptance threshold relaxed (was: the one line starting 'Keyboard reset')
        ck('KB3', m.reached and 'a20_final' in m.marks and len(rl) == 1 and 'no answer' in rl[0] and spent is not None and bound is not None and spent <= bound,
           f'reached={m.reached} end of POST (a20_final) reached={"a20_final" in m.marks} reset lines={rl} KBR status reads={spent} bound={bound} '
           f'(= {spent / 1e6 if spent else 0:.2f} s at about 1 us per ISA read, INFERRED)')
    if want('KB4'):
        m = post(mk(B, stale_after45=(0xAA,), extra_after_reset=(0xFA,)))
        ck('KB4', m.reached and len(kbw(m, 0xFF)) == 1 and not kbr_lines(m) and not m.q and m.q_at_f4 == [] and m.led_mask_got is not None,
           f'reached={m.reached} FFh x{len(kbw(m, 0xFF))} lines={kbr_lines(m)} buffer at F4h={m.q_at_f4} at INT 19h={[hex(v) for v in m.q]} LED mask={m.led_mask_got}')
    if want('KB5'):
        m = post(mk(B, resend_n=10))
        rl = [l for l in kbr_lines(m) if l.startswith(LINES[1])]
        m1 = post(mk(B, resend_n=1))
        ok = (m.reached and KBR_SENDS is not None and len(kbw(m, 0xFF)) == KBR_SENDS and len(rl) == 1 and 'FE' in rl[0] and kbw(m, 0xF4)
              and m1.reached and len(kbw(m1, 0xFF)) == 2 and not kbr_lines(m1))
        ck('KB5', ok, f'FEh x10: reached={m.reached} FFh sent x{len(kbw(m, 0xFF))} (bound KBR_SENDS={KBR_SENDS}) line={rl} F4h x{len(kbw(m, 0xF4))}; '
           f'FEh x1: FFh sent x{len(kbw(m1, 0xFF))} lines={kbr_lines(m1)}')
    if want('KB6'):
        m = post(mk(B, reset_reply=(0xFA, 0xFC)))
        rl = [l for l in kbr_lines(m) if l.startswith(LINES[1])]
        f4 = kbw(m, 0xF4); ff = kbw(m, 0xFF)
        ok = m.reached and len(rl) == 1 and 'FA FC' in rl[0] and bool(f4) and bool(ff) and f4[0] > ff[0] and m.cmdbyte == 0x45 and not any(l.startswith(LINES[2]) for l in kbr_lines(m))
        ck('KB6', ok, f'reached={m.reached} lines={kbr_lines(m)} FFh={ff} F4h={f4} command byte={m.cmdbyte}')
    if want('KB7'):
        m = post(mk(B, reset_reply=(0xFA,), late_at='kbr_post.none', late_bytes=(0xFA,)), max_insn=200_000_000)
        rl = [l for l in kbr_lines(m) if l.startswith(LINES[1])]
        ok = m.reached and 'kbr_post.none' in m.marks and len(rl) == 1 and not m.q and m.q_at_f4 == [] and m.led_mask_got is not None and not any(l.startswith(LINES[2]) for l in kbr_lines(m))
        ck('KB7', ok, f'reached={m.reached} late byte injected={"kbr_post.none" in m.marks} lines={kbr_lines(m)} buffer at F4h={m.q_at_f4} at INT 19h={[hex(v) for v in m.q]} LED mask={m.led_mask_got}')
    if want('KB10'):
        m = post(mk(B))
        m.uc.mem_write(0x472, (0x1234).to_bytes(2, 'little')); m.sysflag = True
        m.kev.clear(); m.text.clear(); m.led_mask_got = None; m.marks.clear()
        post(m)
        led = ix(m.kev, ('at', 'led_post'))
        f4 = [i for i in kbw(m, 0xF4) if before(i, led)]
        ok = m.reached and 'entry.cold' not in m.marks and not kbw(m, 0xFF) and len(f4) == 1 and m.led_mask_got is not None and not kbr_lines(m)
        ck('KB10', ok, f'reached={m.reached} warm path={"entry.cold" not in m.marks} FFh x{len(kbw(m, 0xFF))} F4h at POST x{len(f4)} LED mask={m.led_mask_got} lines={kbr_lines(m)}')
    if want('KB11'):
        if not pb:
            print(f'n/a  KB11 [{tag}] no CPU speed line on this board (ATLAS_SPEED_CTL is the PB686 only): the speed shadow does not exist')
            res['KB11'] = True
        else:
            m = mk(B, port=0x49, saved_speed=0, ab_forces_bit2=True)
            snap = {}
            def grab(name):
                a = 0xF0000 + m.syms[name]
                m.uc.hook_add(UC_HOOK_CODE, lambda uc_, addr, size, ud: snap.setdefault(name, (rd(m, PH('SPD_CUR'), 1), m.port)), None, a, a)
            for n in ('kbr_post', 'led_post'):
                if n in m.syms: grab(n)
            post(m)
            sc = rd(m, PH('SPD_CUR'), 1)
            ok = m.reached and 'kbr_post' in snap and 'led_post' in snap and snap['kbr_post'] == snap['led_post'] and sc & 0x80 and (sc & 4) == (m.port & 4)
            ck('KB11', ok, f'reached={m.reached} (SPD_CUR, port) at kbr_post={snap.get("kbr_post")} at led_post={snap.get("led_post")} at INT 19h=({sc:02X}, {m.port:02X})')
    if want('KB12'):
        m = post(mk(B, led_data_fail=True))
        led = ix(m.kev, ('at', 'led_post'))
        f4 = [i for i in kbw(m, 0xF4) if led is not None and i > led]
        ok = m.reached and len(f4) == 1 and not m.led_wait and rd(m, 0x497, 1) & 0x80 and 'Keyboard: no answer' in text(m)
        ck('KB12', ok, f'reached={m.reached} F4h after led_post x{len(f4)} keyboard waiting for data={m.led_wait} 40:97={rd(m, 0x497, 1):02X} KBD-NA line={"Keyboard: no answer" in text(m)}')
    return res

DESC = {
    'KB0': 'interface test: 01h and no answer each give one raw-byte line; 00h gives none; ABh sent once',
    'KB1': 'healthy keyboard, cold POST: one ABh, one FFh, one F4h at POST, no KBR line, command byte 45h, output buffer empty, LEDs sent',
    'KB2': 'input buffer stuck after the 45h write: POST reaches INT 19h within the instruction budget and says "no answer"',
    'KB3': 'keyboard absent: INT 19h and the monitor window reached, one reset line "no answer", KBR status reads within the bound derived from svc.asm',
    'KB4': 'stale AAh before FFh and a spare FAh after the BAT: drained, no line, output buffer empty at INT 19h, LEDs sent',
    'KB5': 'resend: FEh x10 -> FFh sent exactly KBR_SENDS times, one line with FE, F4h still sent; FEh x1 -> two sends, no line',
    'KB6': 'BAT fails (FAh FCh): one line with "FA FC", F4h sent after FFh and acknowledged, command byte 45h',
    'KB7': 'BAT never comes, a late FAh lands after the BAT bound: drained before F4h, one reset line, no enable line, buffer empty at INT 19h',
    'KB8': 'end state on the healthy and the BAT-fail path: command byte 45h, F4h sent at POST',
    'KB9': 'order: ABh before a20_post and spd_apply (pb686); FFh after the last 45h write and before led_post; F4h after FFh and before led_post',
    'KB10': 'warm POST (40:72 = 1234h, system flag): no FFh, one F4h, LEDs sent, no line',
    'KB11': 'pb686, ABh forcing output-port bit 2: (SPD_CUR, port) equal at kbr_post and at led_post; the port speed bit equals SPD_CUR at INT 19h',
    'KB12': 'LED data byte refused 3 times: exactly one F4h after led_post starts, keyboard not left waiting, 40:97 bit 7, KBD-NA line',
}
REDS = [  # (defines, checks that must FAIL)
    (('-DBUG_M15_KBR_IFIGNORE',), ('KB0',)),
    (('-DBUG_M15_KBR_UNBOUNDED',), ('KB2', 'KB3')),
    (('-DBUG_M15_KBR_HALT',), ('KB3',)),
    (('-DBUG_M15_KBR_NODRAIN',), ('KB4', 'KB7')),
    (('-DBUG_M15_KBR_RESEND_UNBOUNDED',), ('KB5',)),
    (('-DBUG_M15_KBR_NOENABLE',), ('KB1', 'KB6')),
    (('-DBUG_B5_NO45',), ('KB8',)),
    (('-DBUG_M15_KBR_ORDER',), ('KB9',)),
    (('-DBUG_M15_KBR_LATE_IFTEST',), ('KB9', 'KB11')),
    (('-DBUG_M15_KBR_WARMRESET',), ('KB10',)),
    (('-DBUG_M15_KBR_NORESYNC',), ('KB12',)),
]
# Checks the fallback (today's path) may pass, with the reason. Every other check must FAIL on it (each check discriminates KBR from L0).
FALLBACK_HOLDS = {}

if __name__ == '__main__':
    boards = [a for a in sys.argv[1:] if a in ('pb686', '86box-neat')] or ['pb686', '86box-neat']
    reds_on = '--no-reds' not in sys.argv
    missed, fb_bad = [], []
    for board in boards:
        run_checks(build((), board=board), board, board)
    good_fails = tally['FAIL']
    KIND[0] = 'other'
    for board in boards:
        print(f'---- fallback -DM15_NO_KBR [{board}] (today\'s path: every check must fail unless listed in FALLBACK_HOLDS)')
        r = run_checks(build(('-DM15_NO_KBR',), board=board), 'FALLBACK ' + board, board)
        for n, v in r.items():
            if n == 'KB11' and board != 'pb686': continue
            if v and n not in FALLBACK_HOLDS: fb_bad.append(f'{board}:{n}'); print('FAIL FALLBACK', board, n, 'HOLDS on -DM15_NO_KBR: the check does not tell KBR from L0')
            elif not v: print('PASS FALLBACK', board, n, 'fails on -DM15_NO_KBR (the check discriminates)')
    if reds_on:
        for board in boards:
            for defs, names in REDS:
                names = tuple(n for n in names if not (n == 'KB11' and board != 'pb686'))
                if not names: continue
                print(f'---- RED {" ".join(defs)} [{board}]')
                r = run_checks(build(defs, board=board), 'RED ' + board + ' ' + ' '.join(d[2:] for d in defs), board, only=names)
                for n in names:
                    c = not r.get(n, True)
                    print('PASS RED' if c else 'FAIL RED', board, ' '.join(defs), ('caught by ' if c else 'NOT CAUGHT by ') + n)
                    if not c: missed.append(f'{board}:{" ".join(defs)}:{n}')
    print(f"RESULT good builds {good_fails} FAIL, {tally['PASS']} PASS; fallback checks that do not discriminate: {fb_bad or 'none'}; REDs missed: {missed or ('none' if reds_on else 'NOT RUN (--no-reds)')}")
    sys.exit(1 if good_fails or missed or fb_bad or not reds_on else 0)
