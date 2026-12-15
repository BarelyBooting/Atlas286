#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""floppyx.py - PC side of the cross-machine floppy validation kit for the Atlas 286 BIOS (own code, D2).  Windows, Python 3.

    python floppyx.py mkimage OUT.img                      1,474,560-byte raw image of the pattern
    python floppyx.py write   X: IMG --yes                 raw write of IMG to the floppy in drive X:, then read-back verify   (ELEVATED shell)
    python floppyx.py check   X: | IMG                     read the whole raw disk (or an image file), compare with the pattern, per-track table
    python floppyx.py dump    X: OUT.img                   raw read of the whole disk to a file (unreadable sectors are stored as 00 and listed)
    options: --size 737280 | 1228800   (the ONLY overrides: 720 KB or 1.2 MB media; default and only other size is 1,474,560)  --yes  (required by write)

PATTERN SPEC (single definition; tools/benchkit/fdtest.asm `fillpat` implements the same thing and tests/test_floppyx.py proves they agree in Unicorn):
    a track holds spt sectors x 512 bytes (1.44 MB: spt = 18, 9216 bytes; 720 KB: 9; 1.2 MB: 15); 80 cylinders, 2 heads.
    byte i of the track (cylinder cyl, head head) = (cyl*31 + head*17 + (i and 255)*7 + (i shr 8))  mod 256.
    tracks are ordered cylinder 0..79, and within a cylinder head 0 then head 1: disk offset of track t = t * spt * 512 with t = cyl*2 + head.
    (FDTEST /V, /W and this script all use that and nothing else.  Change it in all places or in none.)

SAFETY (enforced in code, tests/test_floppyx.py drives each refusal):
  * a drive letter is accepted only if Windows says DriveType 2 (removable) AND the reported disk geometry is exactly 1,474,560 bytes
    (or exactly the --size 737280/1228800 override); C:, D: and the system drive are refused before anything is queried; fixed disks, CD, network, RAM: refused;
  * write needs --yes; the physical device (NT device name, geometry) is printed before the first byte is touched; the volume is locked and dismounted for write;
  * an image-file target needs no hardware at all and runs the same compare/write code (tests use only image files).
ELEVATION: raw device access (\\\\.\\A:) needs an elevated shell ("Run as administrator"); without it the open fails with Windows error 5 (access denied) and this script says so.
UNFORMATTED / UNREADABLE DISK: Windows answers a raw read of a track it cannot decode with an error (23 CRC, 1117 I/O device error, 21 not ready, 1005 unrecognised ...), often after
  several seconds of retries per track.  The script does not crash: that track is retried sector by sector, reported as READ ERROR with the Windows code, and the scan goes on.
Exit codes: 0 all identical / done, 1 differences or errors found, 2 refused or usage error."""
import sys, os, re, ctypes, argparse

SECTOR = 512
SIZES = {1474560: 18, 737280: 9, 1228800: 15}           # total bytes -> sectors per track (80 cylinders, 2 heads)
OVERRIDE_SIZES = (737280, 1228800)
DEFAULT_SIZE = 1474560
CYLS, HEADS = 80, 2

# ------------------------------------------------------------------------------------------------ pattern
def track_bytes(cyl, head, spt=18):
    """the pattern for one track (see PATTERN SPEC above)"""
    base = cyl * 31 + head * 17
    return bytes((base + (i & 255) * 7 + (i >> 8)) & 255 for i in range(spt * SECTOR))

def pattern_image(size=DEFAULT_SIZE):
    spt = SIZES[size]
    return b''.join(track_bytes(c, h, spt) for c in range(CYLS) for h in range(HEADS))

# ------------------------------------------------------------------------------------------------ I/O layers (same interface: read_at / write_at / flush / close)
class Refused(Exception): pass

class FileIO:
    """an image file"""
    def __init__(self, path, write=False):
        self.f = open(path, 'r+b' if write else 'rb'); self.path = path
    def read_at(self, off, n):
        self.f.seek(off); b = self.f.read(n)
        if len(b) != n: raise OSError(f'short image: {len(b)} of {n} bytes at offset {off}')
        return b
    def write_at(self, off, data):
        self.f.seek(off); self.f.write(data)
    def flush(self): self.f.flush(); os.fsync(self.f.fileno())
    def close(self): self.f.close()

class RawDev:
    """Win32 raw device (or any file) with FILE_FLAG_NO_BUFFERING: reads come from the disk, not from the cache.  Sector-aligned I/O only (we always move whole tracks/sectors)."""
    GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
    def __init__(self, path, write=False, lock=False):
        from ctypes import wintypes
        k = self.k = ctypes.WinDLL('kernel32', use_last_error=True); self.wt = wintypes
        k.CreateFileW.restype = ctypes.c_void_p
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        k.VirtualAlloc.restype = ctypes.c_void_p
        k.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
        for fn in (k.ReadFile, k.WriteFile):
            fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.SetFilePointerEx.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.POINTER(ctypes.c_longlong), wintypes.DWORD]
        k.FlushFileBuffers.argtypes = [ctypes.c_void_p]; k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.DeviceIoControl.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        acc = self.GENERIC_READ | (self.GENERIC_WRITE if write else 0)
        flags = 0x20000000 | (0x80000000 if write else 0)              # FILE_FLAG_NO_BUFFERING | FILE_FLAG_WRITE_THROUGH (0x80000000)
        h = k.CreateFileW(path, acc, 3, None, 3, flags, None)           # share read+write, OPEN_EXISTING
        if h is None or h == ctypes.c_void_p(-1).value:
            e = ctypes.get_last_error()
            raise OSError(e, f'cannot open {path}: Windows error {e}' + (' (access denied: raw device access needs an ELEVATED shell, "Run as administrator")' if e == 5 else ''))
        self.h, self.path = h, path
        self.buf = k.VirtualAlloc(None, 1 << 17, 0x3000, 4)             # page-aligned buffer, 128 KB
        if lock:
            n = wintypes.DWORD(0)
            for code, what in ((0x90018, 'lock'), (0x90020, 'dismount')):    # FSCTL_LOCK_VOLUME, FSCTL_DISMOUNT_VOLUME
                if not k.DeviceIoControl(h, code, None, 0, None, 0, ctypes.byref(n), None):
                    e = ctypes.get_last_error(); self.close()
                    raise OSError(e, f'cannot {what} the volume {path}: Windows error {e} (is another program using the disk?)')
    def _seek(self, off):
        if not self.k.SetFilePointerEx(self.h, off, None, 0): e = ctypes.get_last_error(); raise OSError(e, f'seek to {off} failed: Windows error {e}')
    def read_at(self, off, n):
        assert n <= (1 << 17) and off % SECTOR == 0 and n % SECTOR == 0
        self._seek(off); got = self.wt.DWORD(0)
        if not self.k.ReadFile(self.h, self.buf, n, ctypes.byref(got), None):
            e = ctypes.get_last_error(); raise OSError(e, f'read of {n} bytes at offset {off} failed: Windows error {e}')
        if got.value != n: raise OSError(0, f'short read: {got.value} of {n} bytes at offset {off}')
        return ctypes.string_at(self.buf, n)
    def write_at(self, off, data):
        assert len(data) <= (1 << 17) and off % SECTOR == 0 and len(data) % SECTOR == 0
        self._seek(off); ctypes.memmove(self.buf, data, len(data)); put = self.wt.DWORD(0)
        if not self.k.WriteFile(self.h, self.buf, len(data), ctypes.byref(put), None) or put.value != len(data):
            e = ctypes.get_last_error(); raise OSError(e, f'write of {len(data)} bytes at offset {off} failed: Windows error {e}')
    def flush(self):
        if not self.k.FlushFileBuffers(self.h):
            e = ctypes.get_last_error()
            if e not in (1, 6): raise OSError(e, f'flush failed: Windows error {e}')       # 1/6: not supported on some raw handles
    def close(self):
        if self.h: self.k.CloseHandle(self.h); self.h = None

# ------------------------------------------------------------------------------------------------ drive facts (Windows) and the safety gate
DRIVE_TYPES = {0: 'unknown', 1: 'no root directory', 2: 'removable', 3: 'fixed', 4: 'network', 5: 'CD-ROM', 6: 'RAM disk'}

def drive_info_win(letter):
    """(DriveType, geometry bytes or None, NT device name or '') for 'A'..'Z'.  Read-only queries; the disk itself is only opened for the geometry IOCTL."""
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.GetDriveTypeW.argtypes = [ctypes.c_wchar_p]
    dt = k.GetDriveTypeW(f'{letter}:\\')
    dev = ''
    buf = ctypes.create_unicode_buffer(520)
    if k.QueryDosDeviceW(f'{letter}:', buf, 520): dev = buf.value
    size = None
    if dt == 2:                                                        # only a removable drive is ever opened, and only to ask its geometry
        try:
            d = RawDev(f'\\\\.\\{letter}:')
            try:
                from ctypes import wintypes
                out = ctypes.create_string_buffer(32); n = wintypes.DWORD(0)       # DISK_GEOMETRY: cyl(8) mediatype(4) trk/cyl(4) sec/trk(4) bytes/sec(4)
                if d.k.DeviceIoControl(d.h, 0x70000, None, 0, out, 32, ctypes.byref(n), None):
                    import struct
                    cyl, _mt, tpc, spt, bps = struct.unpack('<qIIII', out.raw[:24]); size = cyl * tpc * spt * bps
            finally: d.close()
        except OSError as e:
            size = None; dev += f'  [could not open for geometry: {e}]'
    return dt, size, dev

DRIVE_RE = re.compile(r'^([A-Za-z]):[\\/]?$')

def authorize(target, size_override=None, write=False, drive_info=drive_info_win, sysdrive=None):
    """Decide what `target` is and whether it may be touched.  Returns (kind, size, description) with kind 'drive' or 'image'; raises Refused.  No I/O on the target happens here
    except the read-only geometry query for an accepted removable drive letter."""
    if size_override is not None and size_override not in OVERRIDE_SIZES:
        raise Refused(f'--size {size_override} refused: the only overrides are {OVERRIDE_SIZES[0]} (720 KB) and {OVERRIDE_SIZES[1]} (1.2 MB); 1.44 MB is the default')
    want = size_override or DEFAULT_SIZE
    m = DRIVE_RE.match(target)
    if not m:
        if re.match(r'^[\\/]{2}[.?][\\/]', target) or target.upper().startswith(('PHYSICALDRIVE', '\\\\')):
            raise Refused(f'{target}: device paths are refused; give a floppy drive letter (A:) or an image file')
        return 'image', want, f'image file {target}'
    letter = m.group(1).upper()
    sysdrive = (sysdrive or os.environ.get('SystemDrive', 'C:'))[:1].upper()
    if letter in ('C', 'D') or letter == sysdrive:
        raise Refused(f'{letter}: refused: C:, D: and the system drive are never touched')
    dt, size, dev = drive_info(letter)
    if dt != 2:
        raise Refused(f'{letter}: refused: DriveType is {dt} ({DRIVE_TYPES.get(dt, "?")}), only 2 (removable) is accepted')
    if size is None:
        raise Refused(f'{letter}: refused: the drive does not report a disk geometry (no disk in the drive, or it cannot be read) {dev}')
    if size != want:
        raise Refused(f'{letter}: refused: reported disk size is {size} bytes, required exactly {want}' + ('' if size_override else ' (1.44 MB); use --size 737280 / 1228800 only for a 720 KB / 1.2 MB disk'))
    return 'drive', want, f'{letter}: NT device {dev or "?"}, DriveType 2 (removable), geometry {size} bytes = {CYLS} cylinders x {HEADS} heads x {SIZES[want]} sectors x {SECTOR}'

def open_target(kind, target, write=False):
    if kind == 'image': return FileIO(target, write)
    letter = DRIVE_RE.match(target).group(1).upper()
    return RawDev(f'\\\\.\\{letter}:', write=write, lock=write)

# ------------------------------------------------------------------------------------------------ operations
def read_track(io, t, spt):
    """-> (data, errors): data = the track (unreadable sectors as 00), errors = [(sector 1..spt, message)]; whole-track read first, then sector by sector"""
    tl = spt * SECTOR
    try: return io.read_at(t * tl, tl), []
    except OSError as e: whole = str(e)
    data = bytearray(tl); errs = []
    for s in range(spt):
        try: data[s * SECTOR:(s + 1) * SECTOR] = io.read_at(t * tl + s * SECTOR, SECTOR)
        except OSError as e: errs.append((s + 1, str(e)))
    if not errs: errs = [(0, 'whole-track read failed (' + whole + ') but every sector read alone')]     # intermittent
    return bytes(data), errs

def compare_disk(io, size, log=print):
    """-> list of per-track dicts: t, cyl, head, status 'ok'|'diff'|'err', ndiff, first (offset within track), errs"""
    spt = SIZES[size]; res = []
    for t in range(CYLS * HEADS):
        c, h = divmod(t, HEADS)
        data, errs = read_track(io, t, spt)
        exp = track_bytes(c, h, spt)
        r = dict(t=t, cyl=c, head=h, status='ok', ndiff=0, first=None, errs=errs)
        if errs and any(s for s, _ in errs): r['status'] = 'err'
        diffs = [i for i in range(len(exp)) if data[i] != exp[i]]
        if r['status'] != 'err' and diffs: r['status'] = 'diff'
        r['ndiff'] = len(diffs); r['first'] = diffs[0] if diffs else None
        if diffs: r['got'], r['exp'] = data[diffs[0]], exp[diffs[0]]
        res.append(r)
    return res

def report(res, size, out=print):
    spt = SIZES[size]; mark = {'ok': '.', 'diff': 'X', 'err': 'E'}
    out('TRACK TABLE  (. identical   X differs   E read error)   cyl: head0 head1')
    for c in range(CYLS):
        out(f'  {c:02d}:  ' + '    '.join(mark[res[c * 2 + h]['status']] for h in range(2)) + ('' if all(res[c * 2 + h]['status'] == 'ok' for h in range(2)) else '   <--'))
    for r in res:
        if r['status'] == 'ok': continue
        base = r['t'] * spt * SECTOR
        if r['status'] == 'diff':
            out(f"DIFF cyl {r['cyl']:02d} head {r['head']}: {r['ndiff']} bytes differ, first at track offset 0x{r['first']:04X} = {r['first']} (disk offset {base + r['first']}): expected {r['exp']:02X} got {r['got']:02X}")
        else:
            out(f"READ ERROR cyl {r['cyl']:02d} head {r['head']}: {len(r['errs'])} unreadable sector(s) {[s for s, _ in r['errs']][:18]}; first: {r['errs'][0][1]}")
    ok = sum(r['status'] == 'ok' for r in res)
    out(f"{ok} of {len(res)} tracks identical" + (f"   ({sum(r['status'] == 'diff' for r in res)} differ, {sum(r['status'] == 'err' for r in res)} unreadable)" if ok != len(res) else ''))
    return ok == len(res)

def do_write(io_w, io_r, img, size, out=print):
    """write the whole image track by track through io_w, flush, then verify by reading io_r (a second, fresh handle for devices)"""
    spt = SIZES[size]; tl = spt * SECTOR
    for t in range(CYLS * HEADS):
        io_w.write_at(t * tl, img[t * tl:(t + 1) * tl])
        if t % 20 == 19: out(f'  wrote {t + 1} of {CYLS * HEADS} tracks')
    try:                    # M13 (iron 2026-10-10: a USB floppy drive ended the write with "flush failed: Windows error 21" and the read-back never ran)
        io_w.flush()
    except OSError as e:    # reported, and the caller still runs the read-back: a flush failure is never a silent skip
        out(f'FLUSH FAILED after writing all {CYLS * HEADS} tracks: {e} (the read-back below decides what reached the disk)')
        return str(e)
    return None

# ------------------------------------------------------------------------------------------------ commands
def main(argv=None, drive_info=drive_info_win, out=print):
    ap = argparse.ArgumentParser(prog='floppyx.py', description='Atlas 286 cross-machine floppy validation kit, PC side')
    ap.add_argument('cmd', choices=['mkimage', 'write', 'check', 'dump']); ap.add_argument('args', nargs='+')
    ap.add_argument('--size', type=int, default=None, help='720 KB (737280) or 1.2 MB (1228800) override; default 1,474,560')
    ap.add_argument('--yes', action='store_true', help='required by write')
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'mkimage':
            if len(a.args) != 1: raise Refused('usage: mkimage OUT.img')
            if a.size is not None and a.size not in OVERRIDE_SIZES: raise Refused(f'--size {a.size} refused (only 737280 or 1228800)')
            size = a.size or DEFAULT_SIZE; img = pattern_image(size)
            with open(a.args[0], 'wb') as f: f.write(img)
            out(f'wrote {a.args[0]}: {len(img)} bytes, {CYLS * HEADS} tracks of {SIZES[size] * SECTOR} bytes'); return 0
        if a.cmd == 'check':
            if len(a.args) != 1: raise Refused('usage: check X: | IMG')
            kind, size, desc = authorize(a.args[0], a.size, False, drive_info)
            out(f'TARGET (read only): {desc}')
            if kind == 'image' and not os.path.isfile(a.args[0]): raise Refused(f'{a.args[0]}: no such image file')
            io = open_target(kind, a.args[0])
            try: res = compare_disk(io, size)
            finally: io.close()
            return 0 if report(res, size, out) else 1
        if a.cmd == 'dump':
            if len(a.args) != 2: raise Refused('usage: dump X: OUT.img')
            kind, size, desc = authorize(a.args[0], a.size, False, drive_info)
            out(f'TARGET (read only): {desc}')
            io = open_target(kind, a.args[0]); spt = SIZES[size]; bad = []
            try:
                with open(a.args[1], 'wb') as f:
                    for t in range(CYLS * HEADS):
                        data, errs = read_track(io, t, spt); f.write(data)
                        bad += [(t // HEADS, t % HEADS, s, m) for s, m in errs]
            finally: io.close()
            out(f'dumped {CYLS * HEADS} tracks to {a.args[1]}; unreadable sectors (stored as 00): {len(bad)}')
            for c, h, s, m in bad[:40]: out(f'  cyl {c:02d} head {h} sector {s}: {m}')
            return 1 if bad else 0
        if a.cmd == 'write':
            if len(a.args) != 2: raise Refused('usage: write X: IMG --yes')
            kind, size, desc = authorize(a.args[0], a.size, True, drive_info)
            img = open(a.args[1], 'rb').read()
            if len(img) != size: raise Refused(f'{a.args[1]}: image is {len(img)} bytes, the target takes exactly {size}')
            out(f'TARGET (WILL BE OVERWRITTEN COMPLETELY): {desc}')
            if not a.yes: raise Refused('write refused: add --yes to confirm that the whole disk above is to be overwritten')
            if kind == 'image' and not os.path.isfile(a.args[0]):
                with open(a.args[0], 'wb') as f: f.write(bytes(size))
            elif kind == 'image' and os.path.getsize(a.args[0]) != size: raise Refused(f'{a.args[0]}: existing file is not {size} bytes; will not overwrite it')
            w = open_target(kind, a.args[0], True)
            flush_err = None
            try: flush_err = do_write(w, None, img, size, out)
            finally:
                try: w.close()
                except OSError as e:            # M13: a failing close must not skip the read-back either
                    out(f'CLOSE FAILED: {e}'); flush_err = flush_err or ('close: %s' % e)
            r = open_target(kind, a.args[0]); spt = SIZES[size]; tl = spt * SECTOR; bad = 0
            try:
                for t in range(CYLS * HEADS):
                    data, errs = read_track(r, t, spt)
                    if errs or data != img[t * tl:(t + 1) * tl]:
                        bad += 1; out(f'  read-back MISMATCH or error on cyl {t // 2:02d} head {t % 2}')
            finally: r.close()
            out(f'write done; read-back verify: {CYLS * HEADS - bad} of {CYLS * HEADS} tracks identical' + (f'; the write itself reported an error ({flush_err}): exit 1 whatever the read-back says' if flush_err else ''))
            return 0 if not bad and not flush_err else 1
    except Refused as e:
        out(f'REFUSED: {e}'); return 2
    except OSError as e:
        out(f'ERROR: {e}'); return 1

if __name__ == '__main__':
    sys.exit(main())
