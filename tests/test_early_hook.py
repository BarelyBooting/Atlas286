# SPDX-License-Identifier: MIT
"""The early chipset op CS_EARLY (docs/CHIPSET-EARLY-OP.md) under Unicorn: a fixture chipset whose RAM does not answer until the op has run.
python tests/test_early_hook.py [board ...]   (default: every board)   Exit 0 all PASS, 1 any FAIL, 2 could not run.
Boards and chipsets are derived from boards/*/profile.inc. The fixture is planted in scratch copies, never in the tree. Evidence label U: a model, not iron.

E1 every shipped CS_EARLY body is free of stack use, RAM operands and STI (RED: a planted push).
E2 a board whose CS_EARLY is empty builds the same bytes with the invocation line removed from post.asm (RED: a nop in the op changes them).
E3 the fixture (RAM gate) boots: no RAM access while the gate is closed, same sizes and resets as the shipped image on ungated RAM; two models of the
   gate, closed again by every CPU reset, and closed at power-on only.
E4 resume (CMOS 0Fh = 0Ah) reaches the program and all 640 KB are unchanged.   E5 warm start: 40:72 is seen, chipset_init is not run, the op is.
RED: R1 no op (halts at F3h, RAM-NO); R2 the op moved behind the shutdown test (RAM touched too early, the resume lost); R3 a push in the op."""
import sys, os, re, shutil, tempfile, subprocess, pathlib, collections
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *
import relcheck
import json

IDX, DAT, KEY, VAL = 0xE8, 0xE9, 0x5A, 0xA5          # the fixture's ports: neither AT-standard nor any shipped chipset's
OPEN = '        mov al, 0x%02X\n        out 0x%02X, al\n        mov al, 0x%02X\n        out 0x%02X, al\n' % (KEY, IDX, VAL, DAT)
SITE = re.compile(r'^        CS_EARLY\b[^\n]*\n', re.M)
BODY = re.compile(r'(^%macro CS_EARLY 0\n)(.*?)(^%endmacro\n)', re.M | re.S)
RAM = 0xA0000
tally = collections.Counter()


def check(name, ok, msg='', cnr=False):
    st = 'COULD-NOT-RUN' if cnr else ('PASS' if ok else 'FAIL')
    tally[st] += 1
    print(st, name, '|', msg, flush=True)


def ops_of(root, board):
    t = (root / 'boards' / board / 'profile.inc').read_text()
    m = re.findall(r'^%include "(src/chipset/[^"]+/ops\.inc)"', t, re.M)
    assert len(m) == 1, (board, m)
    return m[0]


def body_faults(text):
    """what a CS_EARLY body may not contain; macros of the same ops file are followed"""
    macros = {m.group(1): m.group(2) for m in re.finditer(r'^%macro (\w+) \d+\n(.*?)^%endmacro', text, re.M | re.S)}
    if 'CS_EARLY' not in macros:
        return ['no CS_EARLY']
    bad, todo, seen = [], ['CS_EARLY'], set()
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        for l in macros[n].splitlines():
            c = l.split(';', 1)[0]
            if re.search(r'\b(push\w*|pop\w*|call|ret[fn]?|iret|int|into|enter|leave|sti|std|(rep\w*\s+)?(movs|stos|lods|scas|cmps|ins|outs)[bw])\b', c, re.I) or re.search(r'\[(?!\s*cs\s*:)', c, re.I):
                bad.append(c.strip())
            todo += [w for w in re.findall(r'\w+', c) if w in macros]
    return bad


def build_copy(board, op=None, core=None):
    """scratch copy with the op body and/or post.asm changed, built in fixture mode; returns image, symbols"""
    d = pathlib.Path(tempfile.mkdtemp(prefix='earlyhook-'))
    try:
        for s in ('src', 'boards', 'tools'):
            shutil.copytree(ROOT / s, d / s, ignore=shutil.ignore_patterns('__pycache__'))
        for rel, f in ((ops_of(d, board), op and (lambda t: BODY.subn(lambda m: m.group(1) + op + m.group(3), t))), ('src/core/post.asm', core)):
            if f:
                t, n = f((d / rel).read_text())
                assert n == 1, 'the fixture edit of %s matched %d times' % (rel, n)
                (d / rel).write_text(t)
        env = dict(os.environ, ATLAS_NASM_DEFS='-DSYMMAP -DATLAS_EXT_PROBE', ATLAS_BUILD_DATE='2026-12-23')
        r = subprocess.run([sys.executable, str(d / 'tools/build.py'), 'boards/' + board], cwd=d, env=env, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError((r.stdout + r.stderr)[-400:])
        cfg = json.loads((d / 'boards' / board / 'board.json').read_text())
        out = d / 'build' / cfg['name']
        img = (out / relcheck.output_name(cfg['output'], ())).read_bytes()
        syms = {}
        for l in (out / 'symbols.map').read_text().splitlines():
            m = re.match(r'\s*([0-9A-Fa-f]+)\s+([0-9A-Fa-f]+)\s+(\S+)\s*$', l)
            if m:
                syms[m.group(3)] = int(m.group(1), 16)
        return img, syms
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Gate(Machine):
    """low RAM reads FFh and ignores writes while the gate is closed; the cells keep their contents. relock: 'every' CPU reset or 'power' (the first only); None = no gate"""
    def __init__(self, img, syms, relock, sysflag=False, code=0):
        c = cmos_default(); c[0x0F] = code
        self.relock, self.shut, self.keep, self.early, self.opens, self.inits, self.keyed = relock, False, None, [], 0, 0, False
        super().__init__(img, syms, c, ram_kb=2048)
        if sysflag:
            self.kbc_status |= 4
        self.add_card(0x3D4)
        if 'mon_window' in syms: self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')          # no timer in the model
        a = 0xF0000 + syms['chipset_init']
        self.uc.hook_add(UC_HOOK_CODE, self._init, None, a, a)

    def _init(self, *a): self.inits += 1

    def _touch(self, uc, acc, addr, size, val, ud):
        if self.shut:
            self.early.append((uc.reg_read(UC_X86_REG_EIP), addr))

    def reset(self):
        super().reset()
        self.keyed = False
        if self.relock and not self.shut and (self.relock == 'every' or self.resets == 1):
            self.keep = bytes(self.uc.mem_read(0, RAM))
            self.uc.mem_write(0, b'\xFF' * RAM)
            self.uc.mem_protect(0, RAM, UC_PROT_READ)
            self.hk = self.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self._touch, None, 0, RAM - 1)      # only while shut: left in place it makes Unicorn mis-run the fake VGA ROM's RETF
            self.shut = True

    def _out(self, uc, port, size, val, ud):
        if port == IDX:
            self.keyed = val & 255 == KEY
        elif port == DAT:
            if self.keyed and val & 255 == VAL:
                self.opens += 1
                if self.shut:
                    uc.hook_del(self.hk)
                    uc.mem_protect(0, RAM, UC_PROT_ALL)
                    uc.mem_write(0, self.keep)
                    self.shut = False
        else:
            super()._out(uc, port, size, val, ud)


def run(b, relock, until=None, ram=(), **k):
    img, syms = b
    m = Gate(img, syms, relock, **k)
    for a, v in ram:
        m.uc.mem_write(a, v)
    end = until or 0xF0000 + syms['post_setup_hook']
    cs, ip = m.boot(end, max_insn=8_000_000, max_resets=8)
    m.done = (cs << 4) + ip == end
    m.size = m.cmos[0x15] | m.cmos[0x16] << 8, m.cmos[0x30] | m.cmos[0x31] << 8, int.from_bytes(m.mem(0x413, 2), 'little') if not m.shut else -1
    return m


def say(m): return 'done=%s resets=%d opens=%d chipset_init=%d early=%s sizes=%s last POST=%02X' % (
    m.done, m.resets, m.opens, m.inits, m.early[:2], m.size, getattr(m, 'last_post', 0))


TRAP = 0x5000
PATTERN = bytes((i * 7 + (i >> 8)) & 255 for i in range(0x90000 - 0x6000))
RESUME = [(0x6000, PATTERN), (0x467, TRAP.to_bytes(2, 'little') + b'\0\0'), (TRAP, b'\xEB\xFE')]


def resume(b, relock):
    m = Gate(*b, relock, sysflag=True, code=0x0A)
    for a, v in RESUME:
        m.uc.mem_write(a, v)
    before = bytes(m.uc.mem_read(0, RAM))
    cs, ip = m.boot(TRAP, max_insn=3_000_000, max_resets=2)
    m.done, m.size = (cs << 4) + ip == TRAP, None
    m.same = not m.shut and bytes(m.uc.mem_read(0, RAM)) == before
    return m


def late(t):          # R2: the op behind the shutdown test, as a cold-only op would be
    t, n = SITE.subn('', t)
    t, k = re.subn(r'^\.norm:\n', '.norm:\n        CS_EARLY\n', t, flags=re.M)
    return t, n if k == 1 else 0


def main():
    boards = sys.argv[1:] or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/profile.inc'))
    dirs = sorted(p for p in (ROOT / 'src/chipset').glob('*/ops.inc'))
    if not boards or not dirs:
        check('population', False, 'no board or no chipset found', cnr=True)
    for p in dirs:
        check('E1 %s: CS_EARLY keeps the rules' % p.parent.name, not body_faults(p.read_text()), body_faults(p.read_text()))
    t = dirs[0].read_text()
    bad = body_faults(BODY.sub(lambda m: m.group(1) + '        push ax\n        mov al, [bx]\n' + m.group(3), t))
    check('E1 RED a planted push and RAM read are both seen', len(bad) == 2, bad)
    for bd in boards:
        empty = not BODY.search((ROOT / ops_of(ROOT, bd)).read_text()).group(2).strip()
        jobs = dict(shipped={}, green=dict(op=OPEN), r2=dict(op=OPEN, core=late), r3=dict(op='        push ax\n' + OPEN),
                    noline=dict(core=lambda t: SITE.subn('', t)), nop=dict(op='        nop\n'))
        with ThreadPoolExecutor(3) as ex:
            fut = {k: ex.submit(build_copy, bd, **v) for k, v in jobs.items()}
            B = {}
            for k, f in fut.items():
                try:
                    B[k] = f.result()
                except Exception as e:
                    check('%s build %s' % (bd, k), False, str(e)[:300], cnr=True)
        if len(B) != len(jobs):
            continue
        if empty:
            check('E2 %s: the empty op costs no byte' % bd, B['shipped'][0] == B['noline'][0], '%d bytes' % len(B['shipped'][0]))
            check('E2 RED %s: a nop in the op changes the image' % bd, B['nop'][0] != B['shipped'][0])
        else:
            print('INFO E2 %s: this board has an early op; no empty-op comparison' % bd)
        ref = run(B['shipped'], None)
        check('E3 %s: control, the shipped image on ungated RAM' % bd, ref.done and ref.opens == 0, say(ref))
        for rl in ('every', 'power'):
            m = run(B['green'], rl)
            check('E3 %s gate closed by %s reset: POST completes, no early RAM access, sizes and resets as the control' % (bd, rl),
                  m.done and not m.early and (m.size, m.resets, m.inits) == (ref.size, ref.resets, ref.inits) and m.opens == m.resets and m.resets > 1, say(m))
        m = resume(B['green'], 'every')
        check('E4 %s: resume 0Ah reaches the program, all 640 KB unchanged' % bd, m.done and m.same and not m.early and m.resets == 1 and m.opens == 1, 'same=%s %s' % (m.same, say(m)))
        warm = [(0x472, b'\x34\x12')]
        m = run(B['green'], 'every', ram=warm, sysflag=True)
        check('E5 %s: warm start, the op ran, chipset_init did not' % bd, m.done and not m.early and m.inits == 0 and m.opens == m.resets == 1, say(m))
        m = run(B['green'], 'every', sysflag=True)
        check('E5 %s: control, without 40:72 the same start runs chipset_init' % bd, m.done and m.inits > 0, say(m))
        m = run(B['shipped'], 'every')
        check('RED R1 %s: no op, POST halts at F3h (RAM-NO)' % bd, not m.done and bool(m.early) and getattr(m, 'last_post', 0) == 0xF3, say(m))
        m, r = run(B['r2'], 'every'), resume(B['r2'], 'every')
        check('RED R2 %s: op behind the shutdown test: early RAM access and the resume is lost' % bd, bool(m.early) and not (r.done and r.same), '%s / resume same=%s %s' % (say(m), r.same, say(r)))
        m = run(B['r3'], 'every')
        check('RED R3 %s: a push in the op is an early RAM access' % bd, bool(m.early), say(m))
    print('PASS %d FAIL %d COULD-NOT-RUN %d' % (tally['PASS'], tally['FAIL'], tally['COULD-NOT-RUN']))
    sys.exit(1 if tally['FAIL'] else (2 if tally['COULD-NOT-RUN'] or not tally['PASS'] else 0))


if __name__ == '__main__':
    main()
