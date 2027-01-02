# SPDX-License-Identifier: MIT
"""What does each Atlas ROM write on a C&T CS8220 board (Hyundai Super-286C)? Runs an image on the CPU model with every port write, every read of a port the board does not
have, and every memory write outside RAM logged. A model, not iron: it says what the code sends, not what the board does with it.

python tests/cs8220_writes.py [--roms DIR] [--json FILE] [--sweep] [board ...]
  --roms DIR  the published files; every built image must be byte-identical to the one there, or that board is could-not-run
  --sweep     also: 23h, 92h, EDh, 1EDh-1EFh and so on read every constant 00h-FFh in turn; lists the values that make the ROM go on writing

THE BOARD (C&T CS8220 data sheet 2/86, printed p. 26, 27, 39, 40, 45; 82C206 decode from the PicoPower and IMP sheets): 82C206 at 00-0F, 20-23, 40-43, 71, 80-8F, A0-A1, C0-DF,
fully decoded; 82C202 and 8042 at 60-6F, 70-7F; 80287 logic at F0-FF; COM1 3F8, LPT1 378, floppy 3F2-3F7; a colour card at 3D4. ROM at E0000-FFFFF and FE0000-FFFFFF.
22h/23h: index 01h is the 82C206's register. What 23h gives for another index is in no sheet, so it is a parameter, as is a read of a port nobody answers:
  ff   open bus reads FFh                       zero  both read 00h        echo  the last byte written to any port
  c0   23h gives C0h whatever the index; the rest FFh
"""
import sys, os, json, re, pathlib, subprocess, hashlib, collections
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import *
import mmap, ctypes
KB = 1024
PROFILES = ('ff', 'zero', 'echo', 'c0')
STD = set(range(0, 0x10)) | {0x20, 0x21} | set(range(0x40, 0x44)) | {0x60, 0x61, 0x64, 0x70, 0x71} | set(range(0x80, 0x90)) | {0xA0, 0xA1} | set(range(0xC0, 0xE0)) \
    | {0xF0, 0xF1} | set(range(0x3F8, 0x400)) | set(range(0x378, 0x37B)) | set(range(0x3F2, 0x3F8)) | {0x3D4, 0x3D5, 0x3D8, 0x3DA}
# 1F0-1F7 and 3F6 (no disk fitted), the secondary channel and the other COM and LPT addresses are ordinary AT probes and get their own class
PROBE = set(range(0x1F0, 0x1F8)) | set(range(0x170, 0x178)) | {0x376} | set(range(0x2F8, 0x300)) | set(range(0x3E8, 0x3F0)) | set(range(0x2E8, 0x2F0)) | set(range(0x278, 0x27B)) \
    | set(range(0x3BC, 0x3BF)) | {0x3B4, 0x3B5, 0x3B8, 0x3BA, 0x3BF} | set(range(0x3C0, 0x3E0))


def cls(port): return 'std' if port in STD else 'probe' if port in PROBE else 'other'


class CS8220(Machine):
    def __init__(self, img, syms, size=(640, 0), prof='ff', const=None, a20hang=True, lost=False):
        c = cmos_default()
        if lost:
            c[0x0D], c[0x2F], c[0x3F] = 0, c[0x2F] ^ 0x55, c[0x3F] ^ 0x55      # flat battery and wrong sums: POST loads its defaults, floppy A: 1.44 MB among them
        super().__init__(img, syms, c, ram_kb=1024)
        self.prof, self.const, self.a20hang = prof, const, a20hang
        self.cfg, self.cfgi, self.last, self.page, self.log, self.mlog, self.rlog = 0xC0, 0, 0xFF, {}, [], [], collections.Counter()
        self.phase, self.hang = 'POST', None
        self.kbc_out = 0xDD                 # what the 8042 output port reads (D0h); only the PB686 image asks
        low, ext = size[0] * KB, size[1] * KB
        self.buf = mmap.mmap(-1, 0x100000 + max(ext, 0x10000))
        ptr = ctypes.addressof(ctypes.c_char.from_buffer(self.buf))
        self.uc.mem_unmap(0, 0xA0000)
        self.uc.mem_map_ptr(0, low, UC_PROT_ALL, ptr)
        if low < 0xA0000:
            self.uc.mmio_map(low, 0xA0000 - low, lambda uc, a, size, ud: (1 << 8 * size) - 1, None, lambda *a: None, None)
        if ext:
            self.uc.mem_map_ptr(0x100000, ext, UC_PROT_ALL, ptr + 0x100000)
        self.uart, self.com1 = {}, bytearray()
        self.add_card(0x3D4)
        if 'mon_window' in syms:
            self.uc.mem_write(0xF0000 + syms['mon_window'], b'\xC3')      # waits for a timer the model does not have; no write in it matters: the monitor is off in a release
        self.names = sorted((v, k) for k, v in syms.items() if v < 0x10000)
        self.keys = [v for v, _ in self.names]
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._mw, None, 0xA0000, 0xFFFFFFFF)

    def where(self):
        a = ((self.uc.reg_read(UC_X86_REG_CS) << 4) + self.uc.reg_read(UC_X86_REG_EIP)) - 0xF0000
        if not 0 <= a < 0x10000:
            a = self.uc.reg_read(UC_X86_REG_EIP) & 0xFFFF          # protected mode: the selector's base is F0000
        i = bisect.bisect_right(self.keys, a) - 1
        return self.names[i][1] if i >= 0 else '?'

    def _mw(self, uc, access, addr, size, value, ud):
        if 0xB0000 <= addr < 0xC0000 or addr >= 0x100000:          # the video card's own memory, and memory above 1 MB (what POST's probe is for)
            return
        old = int.from_bytes(uc.mem_read(addr, size), 'little') if addr < 0x100000 else None
        self.mlog.append((self.phase, addr, size, value & ((1 << 8 * size) - 1), old, self.where()))

    def other(self, port):
        if self.const is not None:
            return self.const
        return {'ff': 0xFF, 'c0': 0xFF, 'zero': 0, 'echo': self.last}[self.prof]

    def _in(self, uc, port, size, ud):
        if port == 0x22:
            v = self.other(port)
        elif port == 0x23:
            v = self.cfg if self.cfgi == 1 or self.prof == 'c0' and self.const is None else self.other(port)
        elif 0x80 <= port <= 0x8F:
            v = self.page.get(port, 0)
        elif 0x3F8 <= port <= 0x3FF:         # a 16450: the registers hold what was written, the transmitter is always empty
            v = {2: 1, 5: 0x60, 6: 0xB0}.get(port & 7, self.uart.get(port & 7, 0))
        elif cls(port) == 'other':
            v = self.other(port)
        elif cls(port) == 'probe':
            return (1 << 8 * size) - 1
        else:
            return super()._in(uc, port, size, ud)
        if cls(port) == 'other':
            self.rlog[(self.phase, port, v, self.where())] += 1
        return v if size == 1 else v * 0x101

    def _out(self, uc, port, size, val, ud):
        val &= (1 << 8 * size) - 1
        self.log.append((self.phase, port, size, val, self.where()))
        self.last = val & 255
        if port == 0x22:
            self.cfgi = val & 255
        elif port == 0x23:
            if self.cfgi == 1:
                self.cfg = val & 255
        elif 0x80 <= port <= 0x8F:
            self.page[port] = val & 255
            if port == 0x80:
                self.last_post = val & 255
        elif 0x3F8 <= port <= 0x3FF:
            if port == 0x3F8 and not self.uart.get(3, 0) & 0x80:
                self.com1.append(val & 255)
            else:
                self.uart[port & 7] = val & 255
        elif port == 0x64 and val == 0xFE and self.a20hang and not self.a20:
            self.hang = 'CPU reset with A20 closed: the first fetch would be EFFFF0, no ROM there (INFERRED)'
            uc.emu_stop()
        elif cls(port) in ('std', 'probe'):
            super()._out(uc, port, size, val, ud)


def image(board, roms=None):
    """the image as --release makes it, plus its symbols: the same source, date and defines; checked against the published file when one is given"""
    cfg = json.loads((ROOT / 'boards' / board / 'board.json').read_text())
    date = subprocess.run(['git', 'show', '-s', '--format=%cs', 'fb7f63c'], cwd=ROOT, capture_output=True, text=True).stdout.strip() or '2026-12-28'
    env = dict(os.environ, ATLAS_NASM_DEFS='-DRELEASE_BUILD -DSYMMAP', ATLAS_STAMP_PLAIN='1', ATLAS_BUILD_DATE=date)
    r = subprocess.run([sys.executable, str(ROOT / 'tools/build.py'), 'boards/' + board], env=env, cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stdout + r.stderr)[-400:])
    import relcheck
    img = (ROOT / 'build' / cfg['name'] / relcheck.output_name(cfg['output'], ('-DRELEASE_BUILD', '-DSYMMAP'))).read_bytes()
    syms = {m.group(2): int(m.group(1), 16) for m in re.finditer(r'^\s*[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)\s+(\S+)\s*$', (ROOT / 'build' / cfg['name'] / 'symbols.map').read_text(), re.M)}
    if roms:
        m = [f for f in pathlib.Path(roms).glob('*.manifest.json') if json.loads(f.read_text())['board'] == board]
        if len(m) != 1:
            raise RuntimeError('%d published manifests for %s' % (len(m), board))
        name = next(f['name'] for f in json.loads(m[0].read_text())['files'] if f['role'] == 'combined')
        pub = (pathlib.Path(roms) / name).read_bytes()
        if pub != img:
            raise RuntimeError('the built image is not the published %s: %d bytes differ' % (name, sum(a != b for a, b in zip(pub, img))))
    return img, syms


KEYS = [0x4D00, 0x0F09, 0x0F09, 0x0F09, 0x4400, 0x4800, 0x4800, 0x1C0D]      # Right (month + 1), three pages by Tab, F10, Up, Up, Enter = save and reboot


def run(b, size=(640, 0), prof='ff', const=None, stop=None, setup=True, insn=200_000_000, a20hang=True, lost=False):
    img, syms = b
    m = CS8220(img, syms, size, prof, const, a20hang, lost)
    end = 0xF0000 + syms[stop or 'post_setup_hook']
    cs, ip = m.boot(end, max_insn=insn, max_resets=60)
    m.reached = (cs << 4) + ip == end and not m.hang
    m.text = re.sub(' +', ' ', bytes(m.uc.mem_read(0xB8000, 4000))[::2].decode('latin-1').replace('\0', ' '))  # screen-textonly: POST report and notice texts only; no colour is asserted here
    m.setup = m.boot19 = None
    if stop or not setup or not m.reached:
        return m
    # on to INT 19h, then Setup on the same machine as POST left it
    ctx = m.uc.context_save()
    m.phase = 'BOOT'
    m.uc.emu_start(end, 0xF0000 + syms['int19'], 0, 50_000_000)
    m.boot19 = m.uc.reg_read(UC_X86_REG_EIP) == syms['int19']
    m.uc.context_restore(ctx)
    m.phase = 'SETUP'
    ring = 0x1E
    for i, k in enumerate(KEYS):
        m.uc.mem_write(0x400 + ring + 2 * i, k.to_bytes(2, 'little'))
    m.uc.mem_write(0x41A, ring.to_bytes(2, 'little') + (ring + 2 * len(KEYS)).to_bytes(2, 'little'))
    m.call('setup_main', max_insn=80_000_000)
    m.setup = 'saved and reset' if m.reset_req else m.hang or 'did not get to the reset'
    return m


def others(m):
    """(phase, port, routine) -> the values written, for every port that is not an AT device of this board, and 22h/23h"""
    d = collections.OrderedDict()
    for ph, p, s, v, w in m.log:
        if cls(p) == 'other':
            d.setdefault((ph, p, w), []).append(v)
    return d


def summary(m):
    kb = [v for i, (ph, p, s, v, w) in enumerate(m.log) if p == 0x60 and any(q == 0x64 and x == 0xD1 for _, q, _, x, _ in m.log[max(0, i - 1):i])]
    return dict(reached=m.reached, hang=m.hang, post=getattr(m, 'last_post', None), resets=m.resets, int19=m.boot19, setup=m.setup, cfg206=m.cfg,
                other=[(ph, '%X' % p, w, len(v), ' '.join('%X' % x for x in v[:12])) for (ph, p, w), v in others(m).items()],
                std=sorted({'%X' % p for _, p, _, _, _ in m.log if cls(p) == 'std'}, key=lambda x: int(x, 16)),
                probe=sorted({'%X' % p for _, p, _, _, _ in m.log if cls(p) == 'probe'}, key=lambda x: int(x, 16)),
                kbc_port=sorted({'%02X' % v for v in kb}), kbc_cmds=sorted({'%02X' % v for _, p, _, v, _ in m.log if p == 0x64}),
                cmos=sorted({'%02X' % r for r, _ in m.cmos_writes}),
                mem=[(ph, '%05X' % a, s, '%X' % v, 'same' if v == o else 'was %X' % o, w) for ph, a, s, v, o, w in m.mlog[:80]], mem_n=len(m.mlog),
                mem_diff=sum(v != o for _, _, _, v, o, _ in m.mlog),
                other_reads=[(ph, '%X' % p, '%X' % v, w, n) for (ph, p, v, w), n in m.rlog.items()],
                com1=m.com1.decode('latin-1')[:1500],
                chip=[l.strip() for l in re.findall(r'(Chipset: .{0,70})', m.text)])


def main():
    a = sys.argv[1:]
    def opt(n):
        if n in a:
            i = a.index(n); v = a[i + 1]; del a[i:i + 2]; return v
    roms, out = opt('--roms'), opt('--json')
    sweep = '--sweep' in a
    a = [x for x in a if x != '--sweep']
    res, bad = {}, 0
    for bd in a or sorted(p.parent.name for p in (ROOT / 'boards').glob('*/board.json')):
        try:
            b = image(bd, roms)
        except Exception as e:
            print('COULD-NOT-RUN', bd, str(e)[:300]); bad = 2; continue
        r = res[bd] = dict(sha256=hashlib.sha256(b[0]).hexdigest(), published=bool(roms), runs={}, sweep={})
        if sweep:
            base = None
            for k in [0xFF] + list(range(0xFF)):
                m = run(b, const=k, stop='ext_probe', setup=False, insn=20_000_000)
                o = [(p, w, len(v)) for (ph, p, w), v in others(m).items()]
                key = json.dumps([m.reached, m.hang, getattr(m, 'last_post', None), m.cfg, o])
                r['sweep'].setdefault(key, []).append(k)
            print(bd, 'sweep: %d behaviours' % len(r['sweep']))
            for key, ks in r['sweep'].items():
                print('   ', '%d values %s' % (len(ks), ' '.join('%02X' % k for k in ks[:20])), key[:400])
        else:
            for prof in PROFILES:
                r['runs'][prof] = s = summary(run(b, prof=prof))
                print(bd, prof, {k: s[k] for k in ('reached', 'hang', 'post', 'resets', 'int19', 'setup', 'cfg206', 'kbc_port', 'mem_n', 'mem_diff', 'chip')}, 'other ports:', sorted({o[1] for o in s['other']}), flush=True)
            r['runs']['ff no battery'] = s = summary(run(b, lost=True))
            print(bd, 'no battery', {k: s[k] for k in ('reached', 'hang', 'post', 'int19', 'setup', 'kbc_port')}, 'floppy ports:', [p for p in s['std'] if p in ('3F2', '3F5', '3F7')], flush=True)
            for size in ((512, 512), (640, 384), (512, 0)):
                r['runs']['ff %d+%d' % size] = s = summary(run(b, size=size))
                print(bd, size, {k: s[k] for k in ('reached', 'hang', 'post', 'int19', 'setup')}, flush=True)
    if out:
        pathlib.Path(out).write_text(json.dumps(res, indent=1))
    sys.exit(bad)


if __name__ == '__main__':
    main()
