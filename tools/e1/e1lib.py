#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""E1 library (own code, D2): run ONE 86Box VM in its own private directory, take window screenshots at chosen times,
stop early when the guest writes an end marker into its own KEYFEED.LOG, and pull files back off the finished disk.

Differences from tools/run-86box.ps1 (which stays untouched): its own run directory per label (so runs can go in parallel and never touch
the other agent's build\\86box-neat\\run), NO shared emulator lock, several screenshots per run, early stop on a marker, floppy A/B images,
and the exact 86box.cfg is kept as evidence.  Window capture is PrintWindow on a window parked off-screen, as the .ps1 does.

All paths: WORK (default: atlas286-e1-work in the temp folder; D197) holds ROM staging, disk images and 86Box run dirs (nothing of it is committed);
results\\e1\\<label>\\ gets the screenshots, KEYFEED.LOG, cfg and any pulled file (small, committed).
Evidence label: E = 86Box.  No hardware, no COM port, no CF card is ever touched."""
import os, re, sys, time, shutil, pathlib, subprocess, ctypes, ctypes.wintypes as wt, hashlib, json

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
WORK = pathlib.Path(os.environ.get('E1_WORK', os.path.join(__import__('tempfile').gettempdir(), 'atlas286-e1-work')))
sys.path.insert(0, str(ROOT / 'tools'))
import toolpaths
EMU = pathlib.Path(toolpaths.emu86())      # M14 T8: ATLAS_86BOX / ATLAS_86BOX_ROMS override the defaults
EMU_ROMS = pathlib.Path(toolpaths.roms86())
RESULTS = ROOT / 'results' / 'e1'
TAGRE = re.compile(rb'\] SHOT:([A-Za-z0-9_.-]+)' + bytes([13]))     # a complete log line (CR follows): a half-flushed tag is not taken
MARKER = b'] E1-DONE'          # KEYFEED.LOG line "[tick] E1-DONE" (written by `LOG E1-DONE` as the last script line)
MEM = {'ami286': 4096, 'pb286': 2048}
sys.path.insert(0, str(ROOT / 'tools'))
import hdgeom

# ---------------------------------------------------------------------------------------------------- ROM staging
def stage_roms(variant, machine, rom_dir):
    """WORK/roms/<variant>/ : machines/<machine>/<rom files> + video/ (copied once).  rom_dir: build dir of the board image(s)."""
    d = WORK / 'roms' / variant
    m = d / 'machines' / machine
    m.mkdir(parents=True, exist_ok=True)
    rd = pathlib.Path(rom_dir)
    if machine == 'pb286':      # M15 SMOKEFIX: the EXACT board.json names, never a glob (a '*U41-LOW-EVEN.BIN' glob can match another build's file in the same directory)
        bj = json.loads((ROOT / 'boards' / 'pb686' / 'board.json').read_text())
        shutil.copyfile(rd / bj['even_name'], m / 'LB_V332P.BIN')
        shutil.copyfile(rd / bj['odd_name'], m / 'HB_V332P.BIN')
    else:
        shutil.copyfile(rd / json.loads((ROOT / 'boards' / '86box-neat' / 'board.json').read_text())['output'], m / 'AMIC206.BIN')
    if not (d / 'video').exists():
        shutil.copytree(EMU_ROMS / 'video', d / 'video')
    return d

def rom_sha(variant, machine):
    m = WORK / 'roms' / variant / 'machines' / machine
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(m.iterdir())}

# ---------------------------------------------------------------------------------------------------- window capture (ctypes)
u32, g32 = ctypes.windll.user32, ctypes.windll.gdi32
u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
u32.GetDC.argtypes = [wt.HWND]; u32.GetDC.restype = wt.HDC
u32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
g32.CreateCompatibleDC.argtypes = [wt.HDC]; g32.CreateCompatibleDC.restype = wt.HDC
g32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]; g32.CreateCompatibleBitmap.restype = wt.HBITMAP
g32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]; g32.SelectObject.restype = wt.HGDIOBJ
g32.DeleteObject.argtypes = [wt.HGDIOBJ]
g32.DeleteDC.argtypes = [wt.HDC]
g32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]

class PT(ctypes.Structure): _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]
class WP(ctypes.Structure):
    _fields_ = [('length', ctypes.c_uint), ('flags', ctypes.c_uint), ('showCmd', ctypes.c_uint), ('ptMin', PT), ('ptMax', PT), ('rcNormal', wt.RECT)]
class BIH(ctypes.Structure):
    _fields_ = [('biSize', wt.DWORD), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long), ('biPlanes', wt.WORD), ('biBitCount', wt.WORD), ('biCompression', wt.DWORD),
                ('biSizeImage', wt.DWORD), ('biXPelsPerMeter', ctypes.c_long), ('biYPelsPerMeter', ctypes.c_long), ('biClrUsed', wt.DWORD), ('biClrImportant', wt.DWORD)]

def find_window(pid):
    found = []
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        p = wt.DWORD(); u32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid:
            r = wt.RECT(); u32.GetWindowRect(h, ctypes.byref(r))
            n = u32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1); u32.GetWindowTextW(h, buf, n + 1)
            area = max(r.right - r.left, 0) * max(r.bottom - r.top, 0)
            if buf.value and area > 0: found.append((area, h, buf.value))
        return True
    u32.EnumWindows(cb, 0)
    found.sort(reverse=True)
    return found[0][1] if found else None

def park(h):
    p = WP(); p.length = ctypes.sizeof(WP); u32.GetWindowPlacement(h, ctypes.byref(p))
    w, ht = p.rcNormal.right - p.rcNormal.left, p.rcNormal.bottom - p.rcNormal.top
    p.rcNormal.left = p.rcNormal.top = -30000; p.rcNormal.right = -30000 + w; p.rcNormal.bottom = -30000 + ht; p.showCmd = 4
    u32.SetWindowPlacement(h, ctypes.byref(p))

def shot(h, path):
    from PIL import Image
    r = wt.RECT(); u32.GetWindowRect(h, ctypes.byref(r))
    w, ht = max(r.right - r.left, 1), max(r.bottom - r.top, 1)
    sdc = u32.GetDC(None); mdc = g32.CreateCompatibleDC(sdc); bmp = g32.CreateCompatibleBitmap(sdc, w, ht)
    old = g32.SelectObject(mdc, bmp)
    u32.PrintWindow(h, mdc, 2)
    bi = BIH(); bi.biSize = ctypes.sizeof(BIH); bi.biWidth = w; bi.biHeight = -ht; bi.biPlanes = 1; bi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * ht * 4)
    g32.GetDIBits(mdc, bmp, 0, ht, buf, ctypes.byref(bi), 0)
    g32.SelectObject(mdc, old); g32.DeleteObject(bmp); g32.DeleteDC(mdc); u32.ReleaseDC(None, sdc)
    im = Image.frombuffer('RGBA', (w, ht), buf, 'raw', 'BGRA', 0, 1).convert('RGB')
    im.save(path, optimize=True)
    return im

# ---------------------------------------------------------------------------------------------------- one VM run
def write_cfg(run, machine, mem, disk=None, geom=None, floppy=None, floppy_type='35_2hd', floppy2=None, floppy2_type='525_2hd',
              video='vga', fpu='', extra_machine='', nvr=None):
    lines = ['[General]', 'confirm_exit = 0', 'confirm_reset = 0', 'confirm_save = 0', 'language = system', 'vid_renderer = qt_software', '',
             '[Machine]', f'machine = {machine}', f'mem_size = {mem}', 'cpu_use_dynarec = 0', 'time_sync = disabled']
    if fpu: lines.append(f'fpu_type = {fpu}')
    if extra_machine: lines.append(extra_machine)
    lines += ['', '[Video]', f'gfxcard = {video}', '', '[Input devices]', 'keyboard_type = keyboard_at', 'mouse_type = none', '',
              '[Sound]', 'sndcard = none', '', '[Network]', 'net_01_link = 0']
    if disk:
        shutil.copyfile(disk, run / 'disk.img')
        geom = geom or hdgeom.geom_for_file(run / 'disk.img')    # tools/hdgeom.json: 86Box reports LBA only for heads > 16 or cylinders >= 1024 (the M12 ROM refuses a CHS-only disk)
        lines += ['', '[Storage controllers]', 'hdc = ide_isa', '', '[Hard disks]', 'hdd_01_fn = disk.img', 'hdd_01_ide_channel = 0:0',
                  f'hdd_01_parameters = {geom}, 0, ide', 'hdd_01_speed = 1997_5400rpm']
    fd = []
    if floppy:
        shutil.copyfile(floppy, run / 'fd0.img'); fd += [f'fdd_01_type = {floppy_type}', 'fdd_01_fn = fd0.img']
    if floppy2:
        shutil.copyfile(floppy2, run / 'fd1.img'); fd += [f'fdd_02_type = {floppy2_type}', 'fdd_02_fn = fd1.img']
    if fd: lines += ['', '[Floppy and CD-ROM drives]'] + fd
    (run / '86box.cfg').write_text('\n'.join(lines) + '\n', encoding='ascii')
    if nvr:
        (run / 'nvr').mkdir(exist_ok=True)
        shutil.copyfile(nvr, run / 'nvr' / f'{machine}.nvr')

def has_marker(path, marker):
    try:
        with open(path, 'rb') as f:
            tail = b''
            while True:
                b = f.read(8 << 20)
                if not b: return False
                if marker in (tail + b): return True
                tail = b[-len(marker):]
    except OSError:
        return False

def run_vm(label, machine, variant, disk, seconds, shots=(), mem=None, marker=MARKER, nvr=None, minrun=20, poll=3, **cfg):
    """Start 86Box, stop at `seconds` or when `marker` appears in the disk image (checked every 15 s after `minrun`).
    shots: seconds at which a screenshot is taken (a final one is always taken).  Returns dict(label, ended='marker'|'timeout'|'exited', seconds, shots=[paths], run=Path)."""
    mem = mem or MEM[machine]
    run = WORK / 'runs' / label
    if run.exists(): shutil.rmtree(run)
    run.mkdir(parents=True)
    out = RESULTS / label
    out.mkdir(parents=True, exist_ok=True)
    nvr = nvr or WORK / 'def-nofd.nvr'
    write_cfg(run, machine, mem, disk=disk, nvr=nvr, **cfg)
    shutil.copyfile(run / '86box.cfg', out / '86box.cfg')
    roms = WORK / 'roms' / variant
    si = subprocess.STARTUPINFO(); si.dwFlags = 1; si.wShowWindow = 7
    p = subprocess.Popen([str(EMU), '-P', str(run), '-R', str(roms), '-N', '-L', str(run / '86box.log')], startupinfo=si)
    t0 = time.time(); h = None; parked = False; got = []; ended = 'timeout'; todo = sorted(shots); tagged = set()
    base_blob = b''
    if disk:
        base_blob = pathlib.Path(disk).read_bytes()          # what is already on the disk (an earlier run's marker or tags) must not count
    base_n = base_blob.count(marker); tagged = set(m.group(1).decode() for m in TAGRE.finditer(base_blob)); del base_blob
    try:
        last_chk = 0
        while True:
            now = time.time() - t0
            if p.poll() is not None: ended = 'exited'; break
            if h is None or not u32.IsWindow(h): h = find_window(p.pid); parked = False
            if h and not parked and now > 3: park(h); parked = True
            while todo and now >= todo[0] and h and parked:
                path = out / f'{label}-t{int(todo[0]):05d}.png'; shot(h, path); got.append(path); todo.pop(0)
            if disk and now > minrun and now - last_chk > poll:
                last_chk = now
                try: blob = (run / 'disk.img').read_bytes()
                except OSError: blob = b''
                for mt in TAGRE.finditer(blob):       # `LOG SHOT:name` in a KEYFEED script = take a screenshot now
                    nm = mt.group(1).decode()
                    if nm not in tagged and h and parked:
                        tagged.add(nm); path = out / f'{label}-{nm}.png'; shot(h, path); got.append(path)
                if blob.count(marker) > base_n: ended = 'marker'; time.sleep(3); break
            if now >= seconds: break
            time.sleep(0.5)
        elapsed = time.time() - t0
        final = out / f'{label}.png'
        if p.poll() is None and h and u32.IsWindow(h):
            time.sleep(1); shot(h, final); got.append(final)
    finally:
        if p.poll() is None:
            p.kill()
            try: p.wait(10)
            except Exception: pass
    after = run / 'disk.img'
    return dict(label=label, ended=ended, seconds=round(time.time() - t0, 1), shots=got, run=run, out=out, final=out / f'{label}.png', disk=after if disk else None)

# ---------------------------------------------------------------------------------------------------- disk helpers (own tools/fatput.py, tools/m9c/mkhd.py, tools/keyfeed/mkdisk.py)
def fatget(img, name, dest):
    r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'fatput.py'), 'get', str(img), name.replace('\\', '/').lstrip('/'), str(dest)], capture_output=True, text=True)
    return r.returncode == 0 and pathlib.Path(dest).exists()

def pull(res, *names):
    """copy files off the finished disk into results/e1/<label>/ ; returns {name: path or None}"""
    got = {}
    for n in ('KEYFEED.LOG',) + names:
        dest = res['out'] / f"{res['label']}-{n.replace('/', '_').replace(chr(92), '_').lstrip('_')}"
        got[n] = dest if res['disk'] and fatget(res['disk'], n, dest) else None
    return got

def keyfeed_summary(logpath):
    """-> dict(ok_waits, fail_waits, end='PASS'|'FAIL'|None, done=bool, lines) from KEYFEED.LOG text"""
    if not logpath or not pathlib.Path(logpath).exists(): return dict(ok=0, fails=0, end=None, done=False, text='')
    t = pathlib.Path(logpath).read_text(errors='replace')
    return dict(ok=t.count('ok WAITSCREEN'), fails=t.count('FAIL WAITSCREEN'), end=('PASS' if 'END PASS' in t else 'FAIL' if 'END FAIL' in t else None),
                done='E1-DONE' in t, text=t)

def mkdisk(out, base, script, runs=(), flats=(), puts=(), noload=False):
    """tools/keyfeed/mkdisk.py: copy of BASE + KEYFEED.COM + script as C:\\KEYFEED.KEY + CONFIG.SYS/AUTOEXEC.BAT (HIMEM, KEYFEED C:\\KEYFEED.KEY, then the --run lines)"""
    cmd = [sys.executable, str(ROOT / 'tools' / 'keyfeed' / 'mkdisk.py'), str(out), str(base), str(script)]
    for r in runs: cmd += ['--run', r]
    if noload: cmd.append('--noload')
    for dest, imgs in flats: cmd += ['--flat', dest] + [str(i) for i in imgs]
    for p in puts: cmd += ['--put', p]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stdout + r.stderr)
    return r.stdout

def screen_text(png):
    """the 80x25 text of a text-mode screenshot (tools/smoke_screen.py read_text); '' if it is not a text screen"""
    try:
        import smoke_screen
        rows, unk, origin, exact = smoke_screen.read_text(str(png))
        return chr(10).join(rows) if rows else ''
    except (smoke_screen.CalibrationMissing, smoke_screen.CalibrationRefused):
        raise                                   # AR-32 (D202): never a text an uncalibrated reader did not read
    except Exception as e:
        return f'<unreadable: {e}>'
