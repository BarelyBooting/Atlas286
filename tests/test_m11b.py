# SPDX-License-Identifier: MIT
"""M11b (the owner's answers D35-D40 to the M11 question batch).  Unicorn (U) plus the help generator on fixtures.
Usage: python tests/test_m11b.py            (builds the good images and every RED variant itself)
       python tests/test_m11b.py --table    (prints the boot-order table and the CMOS ownership table that docs/M11b.md carries, for the build in the working tree)
       python tests/test_m11b.py --golden FILE   (writes the CMOS fixture results of THIS tree's images as JSON: run it in a checkout of 8e70952 to get the pre-M11b reference,
                                              results/m11b/cmos-golden-8e70952.json, which the CMOS group compares against)

Groups (every one has a RED partner that is DRIVEN in the same run and must fail it; `PASS RED ...` = the broken variant failed the guard as required):
  B  boot order = a list of ATTEMPTS (D36): every order x CD mode x Zip mode x device state (unreadable / readable-not-bootable / bootable) against an oracle that is the
     PRINCIPLE (try the listed devices in order; the first that boots wins; a device that reads but will not boot never ends the sequence), RED -DBUG_NOBOOT_NEXT
  R  release vs development build (D37): the ROM monitor default, Load defaults, POST defaults, the help text derived from def_tab, the stamp.  RED: the two builds
     checked against each other's expectation, and -DBUG_REL_NODEF
  C  RTC on F10 (D40): only the edited fields are written, the rest is a fresh read.  RED -DBUG_RTC_SNAPSHOT
  O  CMOS ownership on a foreign-CMOS board (D38), and the checksum.  RED -DBUG_FOREIGN_OVERWRITE (Load defaults, POST defaults) and -DBUG_FOREIGN_MEASURED
  T  wording (Q1, Q2, Q4, Q6, Q8, Q9) in help.txt, on the screen and in the ROM image.  RED: the previous wording, -DBUG_NOBARHELP, -DBUG_OLDLABELS"""
import sys, os, json, struct, pathlib, itertools, subprocess, tempfile, re
sys.path.insert(0, 'tests'); sys.path.insert(0, 'tools')
from harness import *
from priv import P, PH, PRIV_PHYS
from screen import Screen, setup_any
from setupnav import SetupNav
from atapi_model import Ide, Dev
import test_setup as TS
from test_setup import UP, DN, LF, RT, TAB, ENT, ESC, F10, KY, SAVE, DISCARD, setup_machine, run
import mkhelp, relcheck
from cmos_defaults import default_of

ROOT = pathlib.Path(__file__).resolve().parent.parent
GOOD_DEFS = ('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK')      # the defines of this suite's good builds (see main); a judge that takes `defs` derives its expectation from cmos.asm under them
NO_FPS1 = '-DM17_NO_FPS1'
HELP = ROOT / 'src/setup/help.txt'
SETUP = ROOT / 'src/setup/setup.asm'
DOC = ROOT / 'docs/M11b.md'
GOLDEN = ROOT / 'results/m11b/cmos-golden-8e70952.json'
OLD_REV = '8e70952'
MON = '-DATLAS_MONITOR'      # 0.96: the R rows are about the ROM monitor's default, its Setup row and help; they run on builds that have the monitor. The other rows run on the shipped form


def monitor_nav(board):
    """SetupNav of a build with the monitor (its Advanced page has two more rows)"""
    old = os.environ.get('ATLAS_NASM_DEFS')
    os.environ['ATLAS_NASM_DEFS'] = MON + ' -DM17_NO_S2MARK'      # as the images below: without the S2 mark the rows of 0.96's four settings are not there either
    try:
        return SetupNav(board)
    finally:
        if old is None:
            os.environ.pop('ATLAS_NASM_DEFS', None)
        else:
            os.environ['ATLAS_NASM_DEFS'] = old


def build_env(defs, board, env=None):
    """harness.build with extra environment variables (MKHELP_BUG, ATLAS_HELP_FILE) for the duration of the build"""
    old = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    try:
        return build(tuple(defs), board=board)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ================================================================================ B. boot order = attempts
def cd_iso(kind):
    """El Torito image, no emulation, one 512-byte unit (boots at 07C0:0, DL=E0h).  kind: 'boot', 'nobrvd' (no El Torito), 'hd' (media 4, refused), 'badsum'.  'unread' is a drive with an empty tray (media None)."""
    if kind == 'unread':
        return None
    media = 4 if kind == 'hd' else 0
    iso = bytearray(40 * 2048)
    iso[16 * 2048:16 * 2048 + 7] = b'\x01CD001\x01'
    if kind != 'nobrvd':
        b = 17 * 2048
        iso[b:b + 7] = b'\x00CD001\x01'
        iso[b + 7:b + 7 + 23] = b'EL TORITO SPECIFICATION'
        iso[b + 0x47:b + 0x4B] = struct.pack('<I', 18)
    v = bytearray(32)
    v[0], v[1] = 1, 0
    v[4:12] = b'ATLAS B2'
    v[30], v[31] = 0x55, 0xAA
    w = sum(struct.unpack('<16H', bytes(v))) & 0xFFFF
    v[28:30] = struct.pack('<H', (-w) & 0xFFFF)
    if kind == 'badsum':
        v[28] ^= 1
    c = 18 * 2048
    iso[c:c + 32] = v
    e = bytearray(32)
    e[0], e[1] = 0x88, media
    e[6:8] = struct.pack('<H', 1)
    e[8:12] = struct.pack('<I', 20)
    iso[c + 32:c + 64] = e
    iso[20 * 2048:20 * 2048 + 4] = b'CDBT'
    return bytes(iso)


CD_STATES = ('unread', 'nobrvd', 'hd', 'badsum', 'boot')       # everything except 'boot' is a CD that does NOT boot (one reads fine but is not bootable)
DISK_STATES = ('unread', 'nonboot', 'boot')
DEV_C, DEV_A, DEV_Z = 0x80, 0x00, 0x81


class BootRig:
    """One POSTed machine; INT 13h is replaced by a stub whose answers are the device states of the case; the CD is the modelled ATAPI drive.  The boot is decided by the BIOS's own INT 19h."""
    def __init__(self, img, syms):
        self.syms = syms
        c = cmos_default()
        c[0x10] = 0x40
        fix_sums(c)
        self.m = m = Machine(img, syms, c, ram_kb=640)
        m.ide = Ide(Dev('cd', cd_iso('boot')))
        m.add_card(0x3D4)
        m.boot(0xF0000 + syms['post_setup_hook'])
        uc = m.uc
        uc.mem_write(0x500, b'\xCF')
        uc.mem_write(0x13 * 4, (0x500).to_bytes(2, 'little') + (0).to_bytes(2, 'little'))
        uc.mem_write(PH('ZIP_DRV'), bytes([DEV_Z]))               # the Zip answers as drive 81h (behind an ATA disk); POST found none in this rig
        self.states, self.tl, self.stop = {}, [], {}
        uc.hook_add(UC_HOOK_CODE, self._int13, begin=0x500, end=0x500)
        uc.hook_add(UC_HOOK_CODE, lambda u, a, s, d: self.tl.append('CD'), begin=0xF0000 + syms['cd_boot'], end=0xF0000 + syms['cd_boot'])
        self.int18 = 0xF0000 + syms['int18']

    def _int13(self, uc, addr, size, ud):
        ax = uc.reg_read(UC_X86_REG_AX)
        dl = uc.reg_read(UC_X86_REG_DX) & 255
        flo = uc.reg_read(UC_X86_REG_SS) * 16 + uc.reg_read(UC_X86_REG_SP) + 4
        fl = int.from_bytes(uc.mem_read(flo, 2), 'little')
        if ax >> 8 == 2:
            self.tl.append({DEV_A: 'A', DEV_C: 'C', DEV_Z: 'Z'}.get(dl, '?%02X' % dl))
            st = self.states.get(dl, 'unread')
            if st == 'unread':
                ax, fl = 0x2000, fl | 1
            else:
                sec = bytearray(512)
                sec[2] = dl
                if st == 'boot':
                    sec[510:512] = b'\x55\xAA'
                uc.mem_write(0x7C00, bytes(sec))
                ax, fl = 0x0001, fl & ~1
        else:
            ax, fl = ax & 0xFF, fl & ~1
        uc.reg_write(UC_X86_REG_AX, ax)
        uc.mem_write(flo, (fl & 0xFFFF).to_bytes(2, 'little'))

    def go(self, order, cd, zp, a, c, z, cds):
        """run INT 19h with CMOS 39h/3Dh = order/cd/zp.  -> (timeline with consecutive repeats removed, how it ended: 'A' 'C' 'Z' 'CD' or 'INT18')"""
        m, uc = self.m, self.m.uc
        m.cmos[0x39] = order
        m.cmos[0x3D] = (cd << 2) | (zp << 4)
        self.states = {DEV_A: a, DEV_C: c, DEV_Z: z}
        m.ide = Ide(Dev('cd', cd_iso(cds)))
        self.tl.clear()
        uc.mem_write(0x7C00, bytes(512))
        res = {}
        def stop(uc_, addr, size, ud):
            res['at'], res['dl'] = addr, uc_.reg_read(UC_X86_REG_DX) & 255
            uc_.emu_stop()
        hs = [uc.hook_add(UC_HOOK_CODE, stop, None, x, x) for x in (0x7C00, self.int18)]
        try:
            m.int(0x19, max_insn=8_000_000)
        finally:
            for h in hs:
                uc.hook_del(h)
        if res.get('at') == 0x7C00:
            end = {0x00: 'A', 0x80: 'C', 0x81: 'Z', 0xE0: 'CD'}.get(res['dl'], '?%02X' % res['dl'])
        elif res.get('at') == self.int18:
            end = 'INT18'
        else:
            end = 'HUNG'
        tl = [x for i, x in enumerate(self.tl) if i == 0 or self.tl[i - 1] != x]      # C: is read up to three times when unreadable: one attempt
        return tl, end


def attempts(order, cd, zp):
    """THE PRINCIPLE (D36): a configured boot order is a list of attempts.  First the extras set to First (CD, then Zip), then the order, then the extras set to Last."""
    out = []
    if cd == 1: out.append('CD')
    if zp == 1: out.append('Z')
    out += {0: ['C', 'A'], 1: ['A', 'C'], 2: ['C']}[order]
    if cd == 2: out.append('CD')
    if zp == 2: out.append('Z')
    return out


def oracle(order, cd, zp, st):
    """st: device -> state ('boot' boots, anything else does not).  -> (the attempts made, how it ends).  A device that reads but is not bootable never ends the sequence."""
    tl = []
    for d in attempts(order, cd, zp):
        tl.append(d)
        if st[d] == 'boot':
            return tl, d
    return tl, 'INT18'


def cases():
    """every (order, cd, zp, states): only the devices that are attempted vary; the others are bootable BAIT (a device that is not in the list must never be touched)"""
    for order, cd, zp in itertools.product((0, 1, 2), (0, 1, 2), (0, 1, 2)):
        att = attempts(order, cd, zp)
        doms = [(CD_STATES if d == 'CD' else DISK_STATES) for d in att]
        for combo in itertools.product(*doms):
            st = {d: 'boot' for d in ('A', 'C', 'Z', 'CD')}
            st.update(dict(zip(att, combo)))
            yield order, cd, zp, st


def boot_matrix(img, syms, board, limit=None):
    """-> (n, bad) with bad = [(case, got, want)]"""
    rig = BootRig(img, syms)
    n, bad = 0, []
    for order, cd, zp, st in cases():
        got = rig.go(order, cd, zp, st['A'], st['C'], st['Z'], st['CD'])
        want = oracle(order, cd, zp, st)
        n += 1
        if got != want:
            bad.append(((order, cd, zp, dict(st)), got, want))
    return n, bad


def boot_checks(img, syms, board, red=False):
    res = {}
    n, bad = boot_matrix(img, syms, board)
    res['B1 [%s] boot order = attempts: all %d combinations of order x CD mode x Zip mode x device states (unreadable / readable-not-bootable / bootable) end exactly as the attempt-list oracle says (attempts made, in order, and the result; "C: only" has no further device and ends at INT 18h; devices not in the list are bootable bait and must stay untouched)' % (board, n)] = (
        n > 0 and not bad, '%d cases, %d differ%s' % (n, len(bad), ('; first: ' + str(bad[0])[:300]) if bad else ''))
    # the three orders x C: x A: table (no CD, no Zip), the one in docs/M11b.md
    rig = BootRig(img, syms)
    q2 = rig.go(0, 0, 0, 'boot', 'nonboot', 'boot', 'boot')
    res['B2 [%s] Q2: "C: then A:", C: reads but has no boot sector (55AAh missing), A: is bootable -> A: is tried and boots' % board] = (q2 == (['C', 'A'], 'A'), str(q2))
    # the only cases that may differ between the old and the new INT 19h are order 0 with a readable-not-bootable C:, when something follows C:
    return res, bad


# ================================================================================ R. release vs development
def stamp_of(img):
    try: st = relcheck.stamp_of(bytes(img))
    except relcheck.Refused: return None, ''
    return st['version'], ' '.join([st['commit']] + st['tokens'])


def expected_3d(defs, release):
    """3Dh as the defaults leave it, read from cmos.asm (def_tab, + def_rel in a release) under the build's defines with RELEASE_BUILD set by `release`.
    M17 FPS-1 (D154 I2): 40h / 41h; under -DM17_NO_FPS1 the M11b values 00h / 01h.  BUG_* switches are ignored, so a RED build is judged by the correct table."""
    return default_of(0x3D, [d for d in defs if d != '-DRELEASE_BUILD'] + (['-DRELEASE_BUILD'] if release else []))


def release_checks(img, syms, board, release, tag='', defs=GOOD_DEFS):
    """release: what this image is EXPECTED to be.  The same function is run against the wrong kind of image as its RED partner.
    defs: the defines the expectation is derived under (2026-10-24, FPS-1: was the typed 01h / 00h of M11b)."""
    res = {}
    k = 'release' if release else 'development'
    want3d = expected_3d(defs, release)
    base = cmos_default(); base[0x08] = 0x01; base[0x39] = 2; base[0x3D] = 0x5A; fix_sums(base)
    # Load defaults + save
    c = bytearray(base)
    m, out = run(img, syms, c, SetupNav(board).keys('Restore all defaults') + [ENT, KY] + SAVE)      # by board: 0.95 put a Chipset page before Exit on NEAT
    got_ld = c[0x3D]
    res['R1 [%s] %s build: Load defaults + save leaves CMOS 3Dh = %02X (ROM monitor %s), checksums valid%s' % (board, k, want3d, 'Off' if release else 'On', tag)] = (
        out == 'save-reset' and got_ld == want3d and sums_ok(c), f'{out} 3Dh={got_ld:02X} sums={sums_ok(c)}')
    # POST path 1: bad standard checksum (first boot / battery)
    cp = cmos_default(checksum=False)
    mm = Machine(img, syms, cp, ram_kb=640); mm.boot(0xF0000 + syms['post_setup_hook'])
    res['R2 [%s] %s build: POST with a bad CMOS checksum loads defaults with 3Dh = %02X%s' % (board, k, want3d, tag)] = (cp[0x3D] == want3d and sums_ok(cp), f'3Dh={cp[0x3D]:02X}')
    # POST path 2 (PB686 only): standard range valid, Atlas range absent -> only the Atlas range is initialised
    if board == 'pb686':
        ca = cmos_default()
        for r in range(0x38, 0x40):
            ca[r] = 0
        ca[0x3D] = 0x44                                  # foreign junk in the Atlas range
        mm = Machine(img, syms, ca, ram_kb=640); mm.boot(0xF0000 + syms['post_setup_hook'])
        res['R3 [%s] %s build: POST that initialises only the Atlas range (foreign CMOS) gives 3Dh = %02X%s' % (board, k, want3d, tag)] = (ca[0x3D] == want3d and ca[0x38] == 0xA2, f'3Dh={ca[0x3D]:02X} 38h={ca[0x38]:02X}')
    # the help text must state the default that Load defaults really produced (the stale-refusal guard, as F2 does for the floppy)
    NAV = monitor_nav(board)
    m2 = TS.setup_machine(img, syms, bytearray(base), NAV.keys('ROM monitor on COM1 (handshake)'))
    m2.call('setup_main')
    raw = bytes(m2.uc.mem_read(0xB8000, 4000))
    row = lambda r: Screen(raw).row_text(r, setup_any())[4:79].rstrip()      # characters AND attribute (Setup's own attributes, from setup.asm)
    line2 = row(NAV.HELP + 1); rm = row(NAV.row('ROM monitor on COM1 (handshake)'))
    claimed = re.search(r'Default: (\w+)\.', line2)
    state = ('On', 'Off')[got_ld & 1]
    res['R4 [%s] %s build: the help of "ROM monitor on COM1" (row 21) says Default: %s, and that is what Load defaults produced%s' % (board, k, state, tag)] = (
        'ROM monitor' in rm and claimed is not None and claimed.group(1) == state and (state == 'Off') == release, f'item={rm[:30]!r} help 2={line2!r} produced={state}')
    name, stamp = stamp_of(img)
    res['R5 [%s] %s build: the stamp says "%s"%s' % (board, k, 'release' if release else 'no release marker', tag)] = (
        re.fullmatch(r'\d+\.\d+', name or '') is not None and (stamp.split()[-1] == 'release') == release, f'{name} ({stamp})')
    return res


# ================================================================================ C. RTC on F10 (D40)
ENTRY = {0: 0x56, 2: 0x34, 4: 0x12, 6: 0x04, 7: 0x15, 8: 0x07, 9: 0x26}          # the clock when Setup opens: 07/15/26 12:34:56
FRESH = {0: 0x21, 2: 0x41, 4: 0x13, 6: 0x05, 7: 0x16, 8: 0x08, 9: 0x27}          # the clock when F10 is pressed: 08/16/27 13:41:21  (every field differs)
ROWS = {8: 0, 7: 1, 9: 2, 4: 3, 2: 4, 0: 5}                                      # RTC register -> Setup row on the Standard page
USER = {8: 0x06, 7: 0x14, 9: 0x25, 4: 0x11, 2: 0x33, 0: 0x55}                    # Left (-1) from ENTRY: what the user typed
RTCREGS = {0, 2, 4, 6, 7, 8, 9, 0x0A, 0x0B}


def rtc_run(img, syms, keys, entry=ENTRY, fresh=FRESH, advance=True):
    c = cmos_default(); c[0x39] = 2
    for r, v in entry.items():
        c[r] = v
    fix_sums(c)
    m = setup_machine(img, syms, c, keys)
    if advance:
        def adv(uc, addr, size, ud):
            for r, v in fresh.items():
                m.cmos[r] = v                           # the RTC kept running while Setup was open
        m.uc.hook_add(UC_HOOK_CODE, adv, begin=0xF0000 + syms['do_save'], end=0xF0000 + syms['do_save'])
    m.call('setup_main')
    return m, c


def rtc_checks(img, syms, board):
    res = {}
    bad = []
    for reg, row in ROWS.items():
        m, c = rtc_run(img, syms, [DN] * row + [LF] + SAVE)
        want = dict(FRESH); want[reg] = USER[reg]
        got = {r: c[r] for r in want}
        wrote = {r for r, _ in m.cmos_writes} & RTCREGS
        if got != want or not m.reset_req or {0, 2, 4, 7, 8, 9, 6} - wrote:
            bad.append((hex(reg), {hex(k): hex(v) for k, v in got.items()}, {hex(k): hex(v) for k, v in want.items()}))
    res['C1 [%s] D40: Setup open across a clock advance, ONE field edited (each of the six in turn): that field is written as typed, the other five and the day of week come from the fresh read, not the Setup-entry snapshot' % board] = (
        not bad, 'mismatches: %s' % str(bad[:2])[:400])
    # nothing edited in the date/time: the RTC is not rewritten AT ALL (write trap: every OUT 71h is recorded)
    m, c = rtc_run(img, syms, [TAB, LF] + SAVE)                  # boot order is edited (2 -> 1), the clock is not
    wrote = [(r, v) for r, v in m.cmos_writes if r in RTCREGS]
    res['C2 [%s] D40: nothing edited in date/time -> no write to RTC registers 0-9, 0Ah, 0Bh at all (the clock keeps running); CMOS itself is saved' % board] = (
        m.reset_req and not wrote and c[0x39] == 1 and all(c[r] == FRESH[r] for r in FRESH) and sums_ok(c), f'reset={m.reset_req} rtc writes={wrote} 39h={c[0x39]} rtc={[hex(c[r]) for r in FRESH]}')
    # a month change that pulls the day back (31 Jan -> 28 Feb): the day was changed by the edit, so it is written; untouched fields are fresh
    ent = dict(ENTRY); ent[7] = 0x31; ent[8] = 0x01; ent[9] = 0x23
    fre = dict(FRESH); fre[7] = 0x31; fre[8] = 0x01; fre[9] = 0x23
    m, c = rtc_run(img, syms, [RT] + SAVE, entry=ent, fresh=fre)
    res['C3 [%s] D40: editing the month so that the day is pulled back (31 Jan -> 28 Feb 2023) writes the pulled-back day and the month; hour, minute, second, year are fresh' % board] = (
        (c[8], c[7], c[9], c[4], c[2], c[0]) == (0x02, 0x28, 0x23, fre[4], fre[2], fre[0]), f'month={c[8]:02X} day={c[7]:02X} year={c[9]:02X} h/m/s={c[4]:02X}/{c[2]:02X}/{c[0]:02X}')
    # no clock advance at all: the same fields are written (the merge is invisible when nothing moved)
    m, c = rtc_run(img, syms, [DN, DN, LF] + SAVE, advance=False)
    res['C4 [%s] D40: no advance during Setup, year edited -> year typed, the rest as it was' % board] = (
        all(c[r] == (USER[9] if r == 9 else ENTRY[r]) for r in ENTRY), str({hex(r): hex(c[r]) for r in ENTRY}))
    return res


# ================================================================================ O. CMOS ownership (D38)
FOREIGN_BOARDS = ('pb686',)
OWNED_FOREIGN = {0x10, 0x14, 0x15, 0x16, 0x17, 0x18, 0x2E, 0x2F, 0x30, 0x31, 0x32} | set(range(0x38, 0x40))
NOT_OWNED_FOREIGN = {0x0E, 0x11, 0x12, 0x13} | set(range(0x19, 0x2E)) | set(range(0x33, 0x38))
OWNED_OTHER = {0x0E} | set(range(0x10, 0x40))
ROW_NOTE = {0x0E: 'diagnostic status', 0x10: 'floppy A:/B: types', 0x11: 'reserved (AT)', 0x12: 'hard disk 0/1 type', 0x13: 'reserved (AT)', 0x14: 'equipment',
            0x15: 'base memory KB lo', 0x16: 'base memory KB hi', 0x17: 'extended memory KB lo (config)', 0x18: 'extended memory KB hi (config)',
            0x19: 'hard disk 0 type (user table)', 0x2E: 'checksum hi (10h-2Dh)', 0x2F: 'checksum lo', 0x30: 'extended KB lo (measured by POST)', 0x31: 'extended KB hi (measured)',
            0x32: 'century', 0x33: 'board BIOS (PB686: stock Phoenix)', 0x34: 'board BIOS (PB686: bit 0 = CPU speed)', 0x38: 'Atlas signature A2h; bits 4-3: write cache off, pause on the report', 0x39: 'boot order',
            0x3A: 'POST quick/thorough', 0x3B: 'NUM LOCK at boot', 0x3C: 'serial mirror speed, keyboard repeat, boot sector write warning, block mode off', 0x3D: 'CD/Zip/monitor/console/seek/parity bits', 0x3E: 'checksum hi (38h-3Dh)', 0x3F: 'checksum lo'}


def owned(board):
    return OWNED_FOREIGN if board in FOREIGN_BOARDS else OWNED_OTHER


def foreign_fixture():
    """a stock-Phoenix-looking CMOS: every byte the rule is about holds its own distinct non-default value; valid RTC, valid sums"""
    c = cmos_default()
    for r in [0x0E] + list(range(0x10, 0x38)):
        c[r] = ((0x6B ^ (r * 7)) | 0x11) & 0xFF
    c[0x10] = 0x22                                       # floppy A: 1.2 MB, B: 1.2 MB (default is 1.44 MB / none)
    c[0x14] = 0x41; c[0x15], c[0x16] = 0x80, 0x02; c[0x17], c[0x18] = 0x00, 0x08; c[0x30], c[0x31] = 0x00, 0x08; c[0x32] = 0x20
    c[0x38], c[0x39], c[0x3A], c[0x3B], c[0x3C], c[0x3D] = 0xA2, 1, 1, 1, 2, 0x5A
    fix_sums(c)
    return c


def cmos_after(img, syms, board):
    """-> {'ld': Load defaults + save, 'post': POST with a bad checksum, 'meas': POST with a valid CMOS (the measured-values path), 'edit': only floppy A: edited + save}, each as a 128-byte list"""
    out = {}
    c = foreign_fixture()
    run(img, syms, c, SetupNav(board).keys('Restore all defaults') + [ENT, KY] + SAVE)
    out['ld'] = list(c)
    c = foreign_fixture(); c[0x2F] ^= 0xFF                          # bad standard checksum
    mm = Machine(img, syms, c, ram_kb=640); mm.boot(0xF0000 + syms['post_setup_hook'])
    out['post'] = list(c)
    c = foreign_fixture()
    mm = Machine(img, syms, c, ram_kb=640); mm.boot(0xF0000 + syms['post_setup_hook'])
    out['meas'] = list(c)
    c = foreign_fixture()
    run(img, syms, c, SetupNav(board).keys('Floppy A: drive type') + [RT] + SAVE)                  # floppy A: only
    out['edit'] = list(c)
    return out


def changed(after, before):
    return {r for r in list(range(0x0E, 0x40)) if after[r] != before[r]}


F13_BYTES = frozenset([0x1A] + list(range(0x24, 0x2D)))     # M12 D60 F13 (docs/M12-storage2.md): drive D's extended type and user table are CLEARED when fewer than two disks are exposed; the golden (pre-M11b image) kept the stale bytes
F13_PATH = 'meas'                                               # the measured-values path (valid CMOS in, MEAS_DRV), the only place the golden fixture's one-disk run reaches them; on a non-foreign board only
F13_VALUE = 0


def o6_compare(aft, gold, own, board):
    """-> (owned differences per path, other-board differences per path, F13 violations).  Every owned byte equals the golden except the declared change class F13, whose bytes must hold F13_VALUE in F13_PATH (a stale golden value or any other value is a violation)."""
    diff, extra, f13 = {}, {}, []
    for k in ('ld', 'post', 'meas', 'edit'):
        g = gold[k]
        decl = F13_BYTES if (board not in FOREIGN_BOARDS and k == F13_PATH) else frozenset()
        diff[k] = [r for r in range(0x0E, 0x40) if (aft[k][r] ^ g[r]) & (0xFD if r == 0x14 else 0xFF) and (r in own) and r not in (0x2E, 0x2F) and r not in decl]     # M12 D50: 14h bit 1 (coprocessor) is now the POST probe's answer, which the pre-M11b image never stored
        f13 += [r for r in sorted(decl) if aft[k][r] != F13_VALUE]
        # on a non-foreign board the whole image is unchanged (but for F13); on the foreign board only not-owned bytes (and the sums that follow them) may differ
        extra[k] = [r for r in range(0x0E, 0x40) if aft[k][r] != g[r] and r not in own and board not in FOREIGN_BOARDS and r not in decl]
    return diff, extra, f13


FPS1_PATHS = ('ld', 'post')                                    # the two paths that load the defaults (Load defaults + save, POST with a bad checksum)


def fps1_bits(defs):
    """M17 FPS-1 (D154 I2) declared change class: the 3Dh bits the FPS-1 def_tab adds over the -DM17_NO_FPS1 def_tab, from cmos.asm under these defines
    (40h, the step test On; 0 when the defines already carry -DM17_NO_FPS1).  The golden (8e70952) predates it."""
    dev = [d for d in defs if d != '-DRELEASE_BUILD']
    return default_of(0x3D, dev) & ~default_of(0x3D, dev + [NO_FPS1]) & 0xFF


def set_3d(path_bytes, val):
    """3Dh := val with 3Eh/3Fh (the 16-bit sum of 38h-3Dh) moved by the same amount, so only 3Dh itself differs"""
    old = path_bytes[0x3D]
    s = ((path_bytes[0x3E] << 8 | path_bytes[0x3F]) + val - old) & 0xFFFF
    path_bytes[0x3D], path_bytes[0x3E], path_bytes[0x3F] = val, s >> 8, s & 0xFF


def golden_fps1(gold, bits):
    """the golden with the FPS-1 change class applied: in FPS1_PATHS 3Dh gains `bits` and the Atlas checksum follows; every other byte as it was"""
    g = {k: list(v) for k, v in gold.items()}
    for k in FPS1_PATHS:
        set_3d(g[k], g[k][0x3D] | bits)
    return g


def golden_ar9(gold, board, defs):
    """M18 AR-9 (gap audit SV-24, D174), 2026-10-26: the third declared change class. On an own-CMOS board (not FOREIGN_BOARDS) without -DM18_NO_AR9, POST
    sets CMOS 0Eh bit 6 when the standard checksum was bad: the 'post' path's 0Eh is the golden | 40h. Every other byte and path as it was."""
    if board in FOREIGN_BOARDS or '-DM18_NO_AR9' in defs:
        return gold
    g = {k: list(v) for k, v in gold.items()}
    g['post'][0x0E] |= 0x40
    return g


def ownership_checks(img, syms, board, golden, defs=GOOD_DEFS):
    res = {}
    fx = foreign_fixture()
    aft = cmos_after(img, syms, board)
    own = owned(board)
    notown = (set([0x0E]) | set(range(0x10, 0x40))) - own
    for k, nm in (('ld', 'Load defaults + save'), ('post', 'POST defaults (bad checksum)'), ('meas', 'POST measured values (valid CMOS)'), ('edit', 'an edit of floppy A: only + save')):
        ch = changed(aft[k], fx)
        viol = sorted(ch & notown)
        if board in FOREIGN_BOARDS:
            res['O%s [%s] D38: %s never modifies a byte Atlas does not own (%d bytes: 0Eh, 11h-13h, 19h-2Dh, 33h-37h)' % ({'ld': 1, 'post': 2, 'meas': 3, 'edit': 4}[k], board, nm, len(notown))] = (
                not viol and bool(ch), 'changed=%d, violations=%s' % (len(ch), ' '.join('%02X' % r for r in viol)))
    # checksum: exactly what the code does when only owned bytes change
    for k in ('ld', 'edit'):
        a = aft[k]
        s = sum(a[0x10:0x2E]) & 0xFFFF
        t = sum(a[0x38:0x3E]) & 0xFFFF
        res['O5%s [%s] checksum after %s: 2Eh/2Fh = 16-bit sum of 10h-2Dh AS THEY NOW ARE (the untouched foreign bytes included), 3Eh/3Fh = sum of 38h-3Dh; both recomputed from the shadow, never copied' % ('a' if k == 'ld' else 'b', board, k)] = (
            (a[0x2E] << 8 | a[0x2F]) == s and (a[0x3E] << 8 | a[0x3F]) == t and sums_ok(bytearray(a)), f'2E/2F={a[0x2E]:02X}{a[0x2F]:02X} sum={s:04X}')
    # owned bytes behave as before M11b: compare with the pre-M11b image's result (golden), on every board
    if golden is None:
        res['O6 [%s] the owned bytes come out exactly as the pre-M11b image (%s) produced them' % (board, OLD_REV)] = (None, 'COULD NOT RUN: %s missing' % GOLDEN.name)
    else:
        bits = fps1_bits(defs)
        gold = golden_fps1(golden[board], bits)          # M17 FPS-1 (D154 I2): the second declared change class, derived from cmos.asm (fixture invalidated by an intentional contract change, D144)
        gold = golden_ar9(gold, board, defs)             # M18 AR-9 (D174): the third, 0Eh bit 6 in the POST bad-checksum path on an own-CMOS board
        diff, extra, f13 = o6_compare(aft, gold, own, board)
        # M18 AR-9 (D174), 2026-10-26: the name gains the AR-9 class. Superseded name (M17): '... except the declared change classes F13 and FPS-1 (3Dh |= %02Xh in
        # Load defaults and POST defaults, sum 3Eh/3Fh following)'
        res['O6 [%s] the owned bytes (and, on a non-foreign board, every byte) come out exactly as the pre-M11b image (%s) produced them, except the declared change classes F13, FPS-1 (3Dh |= %02Xh in Load defaults and POST defaults, sum 3Eh/3Fh following) and AR-9 (0Eh |= 40h in POST defaults on an own-CMOS board)' % (board, OLD_REV, bits)] = (
            not any(diff.values()) and not any(extra.values()) and not f13, 'owned differences %s, other-board differences %s, F13 violations %s' % ({k: ['%02X' % r for r in v] for k, v in diff.items() if v}, {k: ['%02X' % r for r in v] for k, v in extra.items() if v}, ['%02X' % r for r in f13]))
        # negative controls for the FPS-1 class, every board: flipping the FPS-1 bit (from cmos.asm under the good defines, so it is never 0 here) in 3Dh, sum kept consistent, is caught
        fb = fps1_bits(GOOD_DEFS)
        def flagged3d(path):
            m = {k: list(v) for k, v in aft.items()}
            set_3d(m[path], m[path][0x3D] ^ fb)
            d, e, f = o6_compare(m, gold, own, board)
            return bool(fb) and bool(any(d.values()) or any(e.values()) or f)
        res['O6f [%s] control: 3Dh in Load defaults + save with the FPS-1 bit %02Xh flipped (the old default in an FPS-1 build, the new one in a -DM17_NO_FPS1 build; 3Eh/3Fh kept consistent) is caught' % (board, fb)] = (
            flagged3d('ld'), 'flipped %02Xh of 3Dh in the ld path' % fb)
        res['O6g [%s] control: the FPS-1 class does not excuse 3Dh in another path (the bit flipped in POST measured values, a valid CMOS that keeps its 3Dh)' % board] = (
            flagged3d('meas'), 'flipped %02Xh of 3Dh in the meas path' % fb)
        if board not in FOREIGN_BOARDS:
            # M18 AR-9 (D174) negative controls: the class is exact (0Eh bit 6 lost in the post path is caught) and stops at its path (0Eh bit 6 in Load defaults is caught)
            def flagged0e(path, val):
                m = {k: list(v) for k, v in aft.items()}
                m[path][0x0E] = val
                d, e, f = o6_compare(m, gold, own, board)
                return bool(any(d.values()) or any(e.values()) or f)
            res['O6h [%s] control: the AR-9 class is exact and stays in its path: 0Eh in POST defaults with bit 6 flipped, and 0Eh in Load defaults + save with bit 6 flipped, are each caught' % board] = (
                flagged0e('post', aft['post'][0x0E] ^ 0x40) and flagged0e('ld', aft['ld'][0x0E] ^ 0x40), '0Eh post=%02X ld=%02X' % (aft['post'][0x0E], aft['ld'][0x0E]))
        if board not in FOREIGN_BOARDS:
            # negative controls for the F13 exemption, on the REAL captured bytes of this build (each mutation must make the comparison fail)
            def flagged(path, r, val):
                m = {k: list(v) for k, v in aft.items()}
                m[path][r] = val
                d, e, f = o6_compare(m, gold, own, board)
                return bool(any(d.values()) or any(e.values()) or f)
            res['O6b [%s] control: an UNRELATED owned byte changed in the measured-values path (1Bh, drive C) is still caught by the O6 comparison' % board] = (
                flagged('meas', 0x1B, aft['meas'][0x1B] ^ 0x01), 'mutated 1Bh in the meas path')
            res['O6c [%s] control: an F13 byte (24h) left at the OLD golden value (F13 not applied) is caught' % board] = (
                flagged('meas', 0x24, gold['meas'][0x24]), 'mutated 24h to the golden value %02X' % gold['meas'][0x24])
            res['O6d [%s] control: the exemption stops at the declared set: 23h (last drive C byte) and 2Dh changed are caught' % board] = (
                flagged('meas', 0x23, aft['meas'][0x23] ^ 0x01) and flagged('meas', 0x2D, aft['meas'][0x2D] ^ 0x01), 'mutated 23h and 2Dh')
            res['O6e [%s] control: F13 does not excuse a change in another path (24h differs in Load defaults + save) ' % board] = (
                flagged('ld', 0x24, aft['ld'][0x24] ^ 0x01), 'mutated 24h in the ld path')
    return res, aft


def boot_table_md():
    """the boot-order tables of docs/M11b.md: before = the INT 19h of 8e70952 (the RED build -DBUG_NOBOOT_NEXT is exactly that code), after = this tree; both are RUN, not typed"""
    rigs = {}
    for name, defs in (('before', ('-DATLAS_EXT_PROBE', '-DBUG_NOBOOT_NEXT')), ('after', ('-DATLAS_EXT_PROBE',))):
        img, syms = build(defs, board='pb686')
        rigs[name] = BootRig(img, syms)
    nm = ('C: then A:', 'A: then C:', 'C: only')
    show = lambda r: ' '.join(r[0]) + ' -> ' + ('INT 18h' if r[1] == 'INT18' else 'boots ' + r[1] + ':')
    word = {'unread': 'unreadable', 'nonboot': 'readable, not bootable', 'boot': 'bootable', 'nobrvd': 'readable, no El Torito', 'hd': 'El Torito, hard-disk emulation (refused)', 'badsum': 'El Torito, bad checksum'}
    out = ['| order | C: | A: | before (8e70952) | after (M11b) | |', '|---|---|---|---|---|---|']
    for order in (0, 1, 2):
        for c in DISK_STATES:
            for a in DISK_STATES:
                b4 = rigs['before'].go(order, 0, 0, a, c, 'boot', 'boot')
                af = rigs['after'].go(order, 0, 0, a, c, 'boot', 'boot')
                out.append('| %s | %s | %s | %s | %s | %s |' % (nm[order], word[c], word[a], show(b4), show(af), 'CHANGED' if b4 != af else ''))
    out += ['', '| extra device | its state | before (8e70952) | after (M11b) | |', '|---|---|---|---|---|']
    for lab, cd, zp, states in (('CD first', 1, 0, CD_STATES), ('CD last', 2, 0, CD_STATES), ('Zip first', 0, 1, DISK_STATES), ('Zip last', 0, 2, DISK_STATES)):
        for s in states:
            args = (0, cd, zp, 'nonboot', 'nonboot', s if zp else 'boot', s if cd else 'boot')       # C: and A: read but do not boot, so a Last device is reached
            b4 = rigs['before'].go(*args)
            af = rigs['after'].go(*args)
            out.append('| %s | %s | %s | %s | %s |' % (lab, word[s], show(b4), show(af), 'CHANGED' if b4 != af else ''))
    return '\n'.join(out)


def own_table_md():
    """the per-byte table docs/M11b.md carries: derived from the sets above (which ownership_checks proves against the running images)"""
    rows = ['| CMOS byte | what | ' + ' | '.join(['pb686 (foreign CMOS)', '86box-neat (ami286)']) + ' |', '|---|---|---|---|']
    def lab(r):
        return '%02Xh' % r
    r = 0x0E
    groups, cur = [], None
    allb = [0x0E] + list(range(0x10, 0x40))
    for r in allb:
        key = (r in OWNED_FOREIGN, r in OWNED_OTHER)
        if cur and cur[0] == key and r == cur[2] + 1 and (r not in ROW_NOTE or r == cur[1]):
            cur[2] = r
        else:
            cur = [key, r, r]
            groups.append(cur)
    for key, a, b in groups:
        note = ROW_NOTE.get(a, '')
        span = lab(a) if a == b else '%s-%s' % (lab(a), lab(b))
        rows.append('| %s | %s | %s | %s |' % (span, note or ('see neighbours' if False else ''), 'owned' if key[0] else 'NOT owned', 'owned' if key[1] else 'NOT owned'))
    return '\n'.join(rows)


# ================================================================================ T. wording
EXPECT = {
    'q6': ('Atlas disk I/O requires IDE LBA support.',      # D225 (AR-46 item 3): "IDE"; the owner's D39 wording said "ATA LBA"
           'CHS-only IDE disks are not currently supported.'),
    'q8': 'Left/Right select a page. Enter or Down moves into the page.',
    'q4': ('Save changes and reboot (F10)', 'Exit discarding changes (Esc)'),
    'q9': 'The Atlas options were invalid',
}


def uxp2_off_rec(rec):
    """M15 UXP2: the record is the group-off text (uxp2=off), or comes from a help.txt with no UXP2 records (the previous one, the RED fixture)"""
    return rec is None or rec.get('uxp2') != 'on'


def text_checks(help_text, tag=''):
    """the wording of the owner's answers, read from a help.txt text (the live file, or the previous one as the RED fixture)"""
    recs = mkhelp.parse_help(help_text)
    st2 = 'off' if '-DM15_NO_UXP2' in os.environ.get('ATLAS_NASM_DEFS', '').split() else 'on'      # M15 UXP2: the records of this switch state only
    recs = [r for r in recs if r.get('uxp2') in (None, st2)]
    item = {r['key']: r for r in recs if r['kind'] == '@' and (r['boards'] is None or 'pb686' in r['boards'])}
    string = {r['key']: r for r in recs if r['kind'] == '$' and (r['boards'] is None or 'pb686' in r['boards'])}
    L = lambda r: [ln for _, ln in r['lines']] if r else []
    res = {}
    NAV = SetupNav(); named = {r['label'].strip(): r for r in recs if r['kind'] == '@' and (r['boards'] is None or 'pb686' in r['boards'])}      # 0.94: a record may leave its row open (1.*), so by label
    r010 = L(named.get('Translation'))
    # M14 A15: the item Translation is written through mkhelp facts (HD_MODE1/2) that follow the build. The D39 wording must still be EXACTLY what an
    # M14_NO_A15 image shows; an A15 image says LBA28 or CHS instead (the D39 limitation is what A15 removes).
    def resolved(no15):
        old = os.environ.get('ATLAS_NASM_DEFS')
        os.environ['ATLAS_NASM_DEFS'] = '-DM14_NO_A15' if no15 else ''
        try:
            f = mkhelp.facts(mkhelp.read_setup(ROOT / 'src/setup/setup.asm'), ROOT)
        finally:
            if old is None:
                os.environ.pop('ATLAS_NASM_DEFS', None)
            else:
                os.environ['ATLAS_NASM_DEFS'] = old
        return [re.sub(r'\{(\w+)\}', lambda m_: f.get(m_.group(1), m_.group(0)), ln) for ln in r010]
    def resolved_facts():
        return mkhelp.facts(mkhelp.read_setup(ROOT / 'src/setup/setup.asm'), ROOT)
    r0n = resolved(True)
    res['T1 Q6/D39: the item Translation says "%s %s" (in an M14_NO_A15 image)%s' % (EXPECT['q6'][0], EXPECT['q6'][1], tag)] = (
        len(r0n) == 2 and r0n[0] == EXPECT['q6'][0] and r0n[1].startswith(EXPECT['q6'][1]), repr(r0n))
    r0a = resolved(False)
    res['T1b M14 A15: in an A15 image the item Translation names LBA28 and CHS and no longer says CHS-only disks are unsupported%s' % tag] = (
        len(r0a) == 2 and 'LBA28' in r0a[0] and 'CHS' in r0a[0] and 'not currently supported' not in ' '.join(r0a), repr(r0a))
    r18 = L(named.get('Boot from Zip (ATAPI)'))
    j = ' '.join(r18)
    res['T2 Q1: the item Boot from Zip says Off stops only the extra try and a Zip that is C: (no hard disk) still boots%s' % tag] = (
        len(r18) == 2 and 'Off stops only that try' in j and 'the Zip is C:' in j and 'still boots' in j, repr(r18))
    r10 = ' '.join(L(named.get('Boot order')))
    # M15 UXP2 UX-S-12 (D98, CC-T): the D36 meaning in new words; the uxp2=off record (and a help.txt older than UXP2) keeps the M11b words
    uxp2 = not uxp2_off_rec(named.get('Boot order'))
    res['T3 Q2: the item Boot order no longer says A: is not tried after a C: with no boot sector%s' % tag] = (
        'is not tried' not in r10 and (('until one boots' in r10 and ('C: only never tries A:' in r10 or 'B: then C: starts drive B: as A:' in r10)) if uxp2 else ('passes on' in r10 and 'C: only: no A:' in r10)), repr(r10))
    lab = tuple((item.get('%d.%d' % (NAV.page('Exit'), i)) or {}).get('label') for i in (0, 1))
    res['T4 Q4: the Exit-page rows are "%s" and "%s"%s' % (EXPECT['q4'][0], EXPECT['q4'][1], tag)] = (lab == EXPECT['q4'], repr(lab))
    bar = L(string.get('bar'))
    res['T5 Q8: the tab-bar help string is exactly "%s"%s' % (EXPECT['q8'], tag)] = (bar == [EXPECT['q8']], repr(bar))
    ca1 = L(string.get('ca1'))
    res['T6 Q9: notice ca1 starts "%s" and fits (%d)%s' % (EXPECT['q9'], mkhelp.HELP_LINE_MAX, tag)] = (
        len(ca1) == 1 and ca1[0].startswith(EXPECT['q9']) and len(ca1[0]) <= mkhelp.HELP_LINE_MAX, repr(ca1))
    ld3 = [re.sub(r'\{(\w+)\}', lambda m_: resolved_facts().get(m_.group(1), m_.group(0)), ln) for ln in L(string.get('ld3'))]     # M15: the PB686 text is a token (SPD_LD3) so the -DM15_NO_A1 image keeps the M14 wording
    res['T7 D38: the PB686 Load-defaults prompt no longer warns that stock bytes are overwritten, it says what it touches%s' % tag] = (
        bool(ld3) and 'overwritten' not in ld3[0] and "Atlas's own" in ld3[0], repr(ld3))
    return res


def git_state(root, rev):
    """'ok' | 'no-git' (no .git in root: a `git archive` export or a copy) | 'no-rev' (a repository that does not hold rev).  Anything but 'ok' means a git-dependent check COULD NOT RUN.
    Git-dependent checks in this suite (the complete list): T-RED (`git show OLD_REV:src/setup/help.txt`).  The stamp 'nogit' that build.py writes without git is not a check input here."""
    root = pathlib.Path(root)
    if not (root / '.git').exists():
        return 'no-git'
    try:
        r = subprocess.run(['git', 'cat-file', '-e', rev + '^{commit}'], cwd=root, capture_output=True)
    except OSError:
        return 'no-git'
    return 'ok' if r.returncode == 0 else 'no-rev'


def verdict(failed, caught, cnr):
    """-> (word, exit code).  FAIL (1) beats COULD-NOT-RUN (3) beats ok (0); a could-not-run is never counted as a pass nor reported as a fail."""
    if failed or not caught:
        return 'FAILED', 1
    if cnr:
        return 'COULD-NOT-RUN', 3
    return 'ok', 0


def old_help_text():
    r = subprocess.run(['git', 'show', '%s:src/setup/help.txt' % OLD_REV], cwd=ROOT, capture_output=True)
    if r.returncode:
        return None
    return r.stdout.decode('utf-8')


def screen_checks(board, good_img_syms):
    img, syms = good_img_syms
    res = {}
    base = cmos_default(); base[0x39] = 2; fix_sums(base)
    NAV = SetupNav(board)
    row = lambda m, r: Screen.read(m).row_text(r, setup_any())[4:79].rstrip()      # characters AND attribute (Setup's own attributes, from setup.asm)
    m = setup_machine(img, syms, bytearray(base), [UP]); m.call('setup_main')
    res['T8 [%s] Q8: focus on the tab bar -> the first help row reads "%s", the second is blank' % (board, EXPECT['q8'])] = (row(m, NAV.HELP) == EXPECT['q8'] and row(m, NAV.HELP + 1) == '', repr((row(m, NAV.HELP), row(m, NAV.HELP + 1))))
    m = setup_machine(img, syms, bytearray(base), [TAB] * NAV.page('Exit')); m.call('setup_main')
    sc = Screen.read(m)
    got = (sc.row_text(4, setup_any())[4:36].rstrip(), sc.row_text(5, setup_any())[4:36].rstrip())
    res['T9 [%s] Q4: the Exit page rows on the screen are %r' % (board, EXPECT['q4'])] = (got == EXPECT['q4'], repr(got))
    res['T10 [%s] Q9: the ROM image carries "%s" and not the old "not valid" wording' % (board, EXPECT['q9'])] = (
        EXPECT['q9'].encode() in mkhelp.expand(bytes(img)) and b'options were not valid' not in img, '')
    return res


# ================================================================================ driver
def show(r):
    for k, (ok, msg) in r.items():
        print('could-not-run' if ok is None else ('PASS' if ok else 'FAIL'), k, '|', msg)


RED_CNR = [0]      # RED partners whose guard could not run (a private input is missing): counted as could-not-run, never as caught or as a pass


def must_fail(name, rr, prefixes, only_expected=False):
    """a RED run: every guard in `prefixes` (a key prefix) must FAIL on it.  Prints the verdict line.
    A guard that could not run (None, e.g. O6 without the private golden file) cannot catch anything: the RED is reported COULD-NOT-RUN."""
    cant = [p for p in prefixes if any(k.startswith(p + ' ') and v[0] is None for k, v in rr.items())]
    if cant:
        print('COULD-NOT-RUN RED', name, '(guard %s could not run: not a pass, not a fail)' % ','.join(cant))
        RED_CNR[0] += 1
        return True
    miss = []
    for p in prefixes:
        hit = [v for k, v in rr.items() if k.startswith(p + ' ')]
        if not hit or hit[0][0] is not False:
            miss.append(p)
    print('PASS RED' if not miss else 'FAIL RED', name, ('caught ' + ','.join(prefixes)) if not miss else 'NOT CAUGHT ' + ','.join(miss))
    return not miss


def load_golden():
    return json.loads(GOLDEN.read_text()) if GOLDEN.exists() else None


def doc_table_ok(text):
    return own_table_md() in text


def main():
    args = sys.argv[1:]
    if args[:1] == ['--golden']:
        out = {}
        for board in ('pb686', '86box-neat'):
            img, syms = build(('-DATLAS_EXT_PROBE',), board=board)
            out[board] = cmos_after(img, syms, board)
        pathlib.Path(args[1]).write_text(json.dumps(out))
        print('wrote', args[1])
        return 0
    if args[:1] == ['--git-probe']:
        st = git_state(args[1] if len(args) > 1 else ROOT, OLD_REV)
        print('git state:', st, '(could-not-run: the git-dependent checks T-RED cannot run)' if st != 'ok' else '')
        return 0 if st == 'ok' else 3
    if args[:1] == ['--table']:
        print(own_table_md())
        print()
        print(boot_table_md())
        return 0
    failed = False
    cnr = 0                       # could-not-run count: neither pass nor fail (exit 3 when nothing failed)
    golden = load_golden()
    imgs, mimgs = {}, {}
    for board in ('pb686', '86box-neat'):
        print('=== good build', board)
        imgs[board] = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK'), board=board)      # M17 S2 (D128): after a development save 38h is A3h, an M17 expectation that tests/test_m17_s2.py owns; this suite keeps the M16 configuration of S2 (D124) (R3, O6), and so does every build below, so each RED is compared like with like (33 deliberate FAILs, D123)
        img, syms = imgs[board]
        r = {}
        rb, bad = boot_checks(img, syms, board)
        r.update(rb)
        mimgs[board] = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', MON), board=board)
        r.update(release_checks(*mimgs[board], board, False))
        r.update(rtc_checks(img, syms, board))
        ro, _ = ownership_checks(img, syms, board, golden)
        r.update(ro)
        r.update(screen_checks(board, imgs[board]))
        show(r)
        failed |= not all(ok is not False for ok, _ in r.values())
        cnr += sum(ok is None for ok, _ in r.values())
        if any(ok is None for ok, _ in r.values()):
            print('NOTE: a could-not-run above is not a pass and does not count toward the green result of this suite')
    print('=== wording in help.txt (live file)')
    r = text_checks(HELP.read_bytes().decode('utf-8'))
    r['T11 docs/M11b.md carries the CMOS ownership table exactly as the model above produces it'] = (
        doc_table_ok(DOC.read_text(encoding='utf-8')) if DOC.exists() else None, str(DOC) if DOC.exists() else 'COULD NOT RUN: docs/M11b.md is not in this tree')
    show(r)
    failed |= any(ok is False for ok, _ in r.values())
    cnr += sum(ok is None for ok, _ in r.values())
    caught = True
    print('=== RED partners: each broken variant must fail the guards named')
    # B: the pre-M11b INT 19h
    for board in ('pb686', '86box-neat'):
        img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_NOBOOT_NEXT'), board=board)
        rb, bad = boot_checks(img, syms, board)
        show({k: v for k, v in rb.items()})
        caught &= must_fail('-DBUG_NOBOOT_NEXT [%s]' % board, rb, ('B1', 'B2'))
        # specificity: the old code differs from the principle ONLY for order 0 (C: then A:) with a readable-not-bootable C: that is followed by another attempt
        stray = [b for b in bad if not (b[0][0] == 0 and b[0][3]['C'] == 'nonboot' and len(attempts(b[0][0], b[0][1], b[0][2])) > 1)]
        ok = bool(bad) and not stray
        print('PASS RED' if ok else 'FAIL RED', '-DBUG_NOBOOT_NEXT [%s] differs from the principle in %d cases, all of them "C: then A:" with a readable-but-not-bootable C:%s' % (board, len(bad), '' if ok else ' (stray: %s)' % str(stray[:1])[:200]))
        caught &= ok
    # R: wrong-kind images and the lost table entry
    for board in ('pb686', '86box-neat'):
        dimg, dsyms = mimgs[board]
        rimg, rsyms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DRELEASE_BUILD', MON), board=board)
        rr = release_checks(rimg, rsyms, board, True, ' (release image, release expectation)')
        show(rr)
        failed |= not all(ok for ok, _ in rr.values())
        names = ('R1', 'R2', 'R4', 'R5') + (('R3',) if board == 'pb686' else ())
        caught &= must_fail('release image checked as a development image [%s]' % board, release_checks(rimg, rsyms, board, False, ' (release image, development expectation)'), names)
        caught &= must_fail('development image checked as a release image [%s]' % board, release_checks(dimg, dsyms, board, True, ' (development image, release expectation)'), names)
        bimg, bsyms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DRELEASE_BUILD', '-DBUG_REL_NODEF', MON), board=board)
        caught &= must_fail('-DRELEASE_BUILD -DBUG_REL_NODEF [%s] (the release table lost its entry; help still says Off)' % board, release_checks(bimg, bsyms, board, True, ' (BUG_REL_NODEF)'), ('R1', 'R2', 'R4') + (('R3',) if board == 'pb686' else ()))
    # M17 FPS-1 (D154 I2, 2026-10-24): the R and O6 expectations are derived from cmos.asm under the build's defines.  The fallback -DM17_NO_FPS1 keeps the M11b
    # tables and is judged by them (3Dh 00h / 01h, the golden unchanged); each kind of image judged by the other's derivation must fail R1, R2 (R3) and O6.
    for board in ('pb686', '86box-neat'):
        names = ('R1', 'R2') + (('R3',) if board == 'pb686' else ())
        pick = lambda rr: {k: v for k, v in rr.items() if k.split(' ')[0] in names or k.startswith('O6 ')}
        nd = GOOD_DEFS + (NO_FPS1,)
        dimg, dsyms = mimgs[board]
        nimg, nsyms = build(nd + (MON,), board=board)
        nrimg, nrsyms = build(nd + ('-DRELEASE_BUILD', MON), board=board)
        rn = pick(release_checks(nimg, nsyms, board, False, ' (-DM17_NO_FPS1 image, its own expectation)', defs=nd))
        rn.update(pick(release_checks(nrimg, nrsyms, board, True, ' (-DM17_NO_FPS1 release image, its own expectation)', defs=nd)))
        ro, _ = ownership_checks(nimg, nsyms, board, golden, defs=nd)
        rn.update({k + ' (-DM17_NO_FPS1 image, its own expectation)': v for k, v in pick(ro).items()})
        show(rn)
        failed |= not all(ok is not False for ok, _ in rn.values())
        cnr += sum(ok is None for ok, _ in rn.values())
        for img_, syms_, rel_, d_, what in ((nimg, nsyms, False, GOOD_DEFS, '-DM17_NO_FPS1 image judged by the FPS-1 tables'),
                                            (nrimg, nrsyms, True, GOOD_DEFS, '-DM17_NO_FPS1 release image judged by the FPS-1 tables'),
                                            (dimg, dsyms, False, nd, 'FPS-1 image judged by the -DM17_NO_FPS1 tables')):
            rr = pick(release_checks(img_, syms_, board, rel_, ' (%s)' % what, defs=d_))
            if not rel_:
                rr.update(pick(ownership_checks(img_, syms_, board, golden, defs=d_)[0]))
            caught &= must_fail('%s [%s]' % (what, board), rr, names + (() if rel_ else ('O6',)))
    # C: the one-flag snapshot
    for board in ('86box-neat', 'pb686'):
        img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_RTC_SNAPSHOT'), board=board)
        rc = rtc_checks(img, syms, board)
        show(rc)
        caught &= must_fail('-DBUG_RTC_SNAPSHOT [%s]' % board, rc, ('C1', 'C3'))
        img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_RTC_ALWAYS'), board=board)
        rc = rtc_checks(img, syms, board)
        show({k: v for k, v in rc.items() if k.startswith('C2')})
        caught &= must_fail('-DBUG_RTC_ALWAYS [%s] (the clock is rewritten on every save)' % board, rc, ('C2',))
    # O
    img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_COMMIT_FOREIGN'), board='pb686')
    ro, _ = ownership_checks(img, syms, 'pb686', golden)
    show({k: v for k, v in ro.items() if k.startswith('O4')})
    caught &= must_fail('-DBUG_COMMIT_FOREIGN [pb686] (a save damages 12h)', ro, ('O4',))
    img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_FOREIGN_OVERWRITE'), board='pb686')
    ro, _ = ownership_checks(img, syms, 'pb686', golden)
    show(ro)
    caught &= must_fail('-DBUG_FOREIGN_OVERWRITE [pb686] (Load defaults and POST defaults overwrite the Phoenix bytes)', ro, ('O1', 'O2'))
    for board in ('pb686', '86box-neat'):                      # O6 (compare with the pre-M11b image) and O5 (checksums) need their own RED: a changed owned default / a save that skips the sums
        img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_NODEF144'), board=board)
        ro, _ = ownership_checks(img, syms, board, golden)
        show({k: v for k, v in ro.items() if k.startswith('O6')})
        caught &= must_fail('-DBUG_NODEF144 [%s] (an owned default differs from the pre-M11b image)' % board, ro, ('O6',))
        if board == '86box-neat':
            img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_STALE_D'), board=board)
            ro, _ = ownership_checks(img, syms, board, golden)
            show({k: v for k, v in ro.items() if k.startswith('O6')})
            caught &= must_fail('-DBUG_STALE_D [%s] (F13 not applied: the stale drive-D bytes survive)' % board, ro, ('O6',))
        img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_NOSUM'), board=board)
        ro, _ = ownership_checks(img, syms, board, golden)
        show({k: v for k, v in ro.items() if k.startswith('O5')})
        caught &= must_fail('-DBUG_NOSUM [%s] (the save skips the checksums)' % board, ro, ('O5a', 'O5b'))
    img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_FOREIGN_MEASURED'), board='pb686')
    ro, _ = ownership_checks(img, syms, 'pb686', golden)
    show(ro)
    caught &= must_fail('-DBUG_FOREIGN_MEASURED [pb686] (the measured-values path writes the drive-type bytes)', ro, ('O3',))
    # T
    old = old_help_text() if git_state(ROOT, OLD_REV) == 'ok' else None
    if old is None:
        print('could-not-run T-RED: git show %s:src/setup/help.txt failed (git state: %s); not a pass, not a fail: run this suite from a git clone' % (OLD_REV, git_state(ROOT, OLD_REV)))
        cnr += 1
    else:
        rt = text_checks(old, ' (previous help.txt)')
        show(rt)
        caught &= must_fail('previous help.txt (8e70952) against the new wording', rt, ('T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7'))
    img, syms = build(('-DATLAS_EXT_PROBE', '-DM17_NO_S2MARK', '-DBUG_NOBARHELP'), board='86box-neat')
    rs = screen_checks('86box-neat', (img, syms))
    show(rs)
    caught &= must_fail('-DBUG_NOBARHELP', rs, ('T8',))
    img, syms = build_env(('-DATLAS_EXT_PROBE', '-DBUG_OLDLABELS'), '86box-neat', {'MKHELP_BUG': 'label'})
    rs = screen_checks('86box-neat', (img, syms))
    show(rs)
    caught &= must_fail('-DBUG_OLDLABELS (+MKHELP_BUG=label)', rs, ('T9',))
    # T10 RED: an image built from the previous wording of the notice
    mut = HELP.read_bytes().decode('utf-8').replace('The Atlas options were invalid', 'The Atlas options were not valid')
    tmpd = pathlib.Path(tempfile.mkdtemp(prefix='m11b-help-'))
    (tmpd / 'help.txt').write_bytes(mut.encode('utf-8'))
    img, syms = build_env(('-DATLAS_EXT_PROBE',), '86box-neat', {'ATLAS_HELP_FILE': str(tmpd / 'help.txt')})
    rs = screen_checks('86box-neat', (img, syms))
    caught &= must_fail('ATLAS_HELP_FILE with the old notice wording', rs, ('T10',))
    # doc table guard
    if not DOC.exists():
        print('COULD-NOT-RUN RED a doctored ownership table in docs/M11b.md is refused by T11 (docs/M11b.md is not in this tree: not a pass, not a fail)')
        cnr += 1
    else:
        doc = DOC.read_text(encoding='utf-8')
        doctored = doc.replace('NOT owned', 'owned', 1)
        ok = doc_table_ok(doc) and not doc_table_ok(doctored) and doctored != doc
        print('PASS RED' if ok else 'FAIL RED', 'a doctored ownership table in docs/M11b.md is refused by T11')
        caught &= ok
    cnr += RED_CNR[0]
    word, rc = verdict(failed, caught, cnr)
    print('SUMMARY', word, 'failed=%s all_red_caught=%s could_not_run=%d exit=%d' % (failed, caught, cnr, rc))
    return rc


if __name__ == '__main__':
    sys.exit(main())
