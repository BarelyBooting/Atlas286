# SPDX-License-Identifier: MIT
"""The ladder: one entry per stage x machine.  Fields: title, os (installed image id), machine, rom ('clean' = the current main build; 'diag' = the same source built with -DCOUNT_SHUT),
mem (KB, None = the machine default 4096 / 2048), script (generator), ini (SYSTEM.INI edits applied to a copy of the installed image), files (host-side checks of files the guest wrote),
sub (BIOS subsystems the stage stresses), secs (cap), notes."""
import scripts as S
import e1lib as _L
_W = _L.WORK

SUB_STD = 'INT 15h 87h (HIMEM test, DOSX copy), INT 15h 88h, A20 (8042) via HIMEM, shutdown 09h PM->RM returns (CMOS 0Fh, 40:67), INT 16h/INT 09h (Alt chords, typing), INT 08h/1Ch timer, INT 13h (DOS file I/O)'
SUB_FMS = SUB_STD.replace('shutdown 09h', 'shutdown 0Ah (FasterModeSwitch=1)')
SUB_REAL = 'INT 16h/INT 09h, INT 08h timer, INT 10h, INT 13h (no protected mode; HIMEM/A20 used only by DOS=HIGH)'
NOTE_FILES = {'E1NOTE.TXT': 'E1 notepad line one'}

def std(osid, machine, tag, flag='/S', boxes=3, rom='clean', mem=None, count=False, ini=(), sub=SUB_STD, title=None, apps=True, secs=1500, exit_extra=False, notes='', launch=None, fm_confirm=False):
    return dict(title=title or f'{osid} WIN {flag} on {machine}', os=osid, machine=machine, rom=rom, mem=mem, ini=list(ini), sub=sub, secs=secs, notes=notes,
                script=lambda: S.win_std(flag, boxes, count, apps, tag, exit_extra, launch, fm_confirm), files=NOTE_FILES if apps else {},
                log_min={'(C)Copyright Micro': boxes} if boxes else {})      # the MS-DOS banner by a short marker (AR-28, D198; was the full banner line)

STAGES = {}
MACH = (('ami286', 'ami', 8192), ('pb286', 'pb', 2048))
FMS = ('SYSTEM.INI', 'standard', 'FasterModeSwitch', '1')
for m, sfx, mem in MACH:
    t = f'({m}, {mem} KB)'
    for osid, name in (('w31', 'Windows 3.1'), ('w311', 'Windows 3.11')):
        STAGES[f'{osid}-{sfx}-std'] = std(osid, m, f'{osid}-std', mem=mem, title=f'{name} WIN /S, 3 DOS boxes, Notepad save, File Manager, exit {t}')
        STAGES[f'{osid}-{sfx}-diag'] = std(osid, m, f'{osid}-diag', mem=mem, rom='diag', count=True, boxes=3, apps=False,
                                            title=f'{name} WIN /S, 3 DOS boxes with shutdown counters (COUNT_SHUT build) {t}')
        STAGES[f'{osid}-{sfx}-fms1'] = std(osid, m, f'{osid}-fms1', mem=mem, rom='diag', count=True, boxes=3, apps=True, ini=[FMS], sub=SUB_FMS,
                                            title=f'{name} WIN /S with FasterModeSwitch=1, 3 DOS boxes, counters (COUNT_SHUT build) {t}')
        STAGES[f'{osid}-{sfx}-dosx'] = std(osid, m, f'{osid}-dosx', mem=mem, boxes=0, apps=True, launch=(r'cd \windows', r'path c:\windows;c:\windows\system;c:', 'dosx krnl286'),
                                            title=f'{name} started by DOSX.EXE KRNL286 (no WIN.COM, no DSWAP): About, Notepad save, File Manager, exit {t}')
    STAGES[f'w31-{sfx}-soak'] = std('w31', m, 'w31-soak', mem=mem, rom='diag', count=True, boxes=8, apps=False, secs=2400,
                                    title=f'Windows 3.1 WIN /S: 8 DOS box start/exit cycles with shutdown counters {t}')
    STAGES[f'w30-{sfx}-real'] = std('w30', m, 'w30-real', flag='/R', boxes=2, mem=mem, sub=SUB_REAL, fm_confirm=True, title=f'Windows 3.0 WIN /R, 2 DOS boxes, Notepad save, exit {t}')
    STAGES[f'w30-{sfx}-std'] = std('w30', m, 'w30-std', flag='/S', boxes=3, mem=mem, fm_confirm=True, title=f'Windows 3.0 WIN /S, 3 DOS boxes, Notepad save, exit {t}')
    STAGES[f'w30-{sfx}-diag'] = std('w30', m, 'w30-diag', flag='/S', boxes=3, mem=mem, rom='diag', count=True, apps=False, title=f'Windows 3.0 WIN /S with shutdown counters {t}')

import pathlib as _pl
_T = _pl.Path(__file__).parent
SUB_W2 = 'INT 16h/INT 09h (Alt chords, typing), INT 08h timer, INT 10h, INT 13h, INT 21h EXEC of a DOS box (real mode only; no INT 15h 87h/89h, no shutdown dispatch)'
SUB_W211 = SUB_W2.replace('real mode only; no INT 15h 87h/89h, no shutdown dispatch', 'real mode; HIMEM.SYS loaded (A20/HMA, INT 15h 87h test at load), no shutdown dispatch expected')
def w2(osid, machine, mem, puts, tag, sub, title, boxes=2, notepad=True, menus=(('Alt+S', 'Special menu'),), exitk=('Alt+F', 'x'), runkey='TEXT r', child=True):
    return dict(title=title, os=osid, machine=machine, rom='clean', mem=mem, ini=[], sub=sub, secs=1200, notes='', files=({'E1NOTE.TXT': 'E1 w2 note'} if notepad else {}) | ({'E1CHILD.TXT': 'E1 child ran'} if child else {}) | {'E1ALIVE.COM': 'SHUTCNT 09h'}, pull=['E1CHILD.TXT', 'E1ALIVE.COM', 'E1ALIVB.COM'], info_files={'E1ALIVB.COM': 'SHUTCNT 09h'}, puts=puts + ['E1MARK.COM=' + str(_T / 'E1MARK.COM')], runs=['FAKEVER'],
                script=lambda: S.win2(boxes, False, tag, 'win', notepad, menus, exitk, runkey, child))
for m, sfx, mem in ((('ami286', 'ami', 4096), ('pb286', 'pb', 2048))[0], ('pb286', 'pb', 2048)):
    STAGES[f'w211-{sfx}-win'] = w2('w211', m, mem, ['CONFIG.SYS=' + str(_W / 'config-nohigh.sys'), 'FAKEVER.COM=' + str(_T / 'FAKEV401.COM')], 'w211', SUB_W211,
                                   f'Windows/286 2.11 (DOS reported as 4.01 by FAKEVER), Notepad save, DOS child, exit ({m})')
    STAGES[f'w203-{sfx}-win'] = w2('w203', m, mem, ['CONFIG.SYS=' + str(_W / 'config-bare.sys'), 'FAKEVER.COM=' + str(_T / 'FAKEVER.COM')], 'w203', SUB_W2,
                                   f'Windows 2.03 (DOS reported as 3.30 by FAKEVER), Notepad save, DOS child, exit ({m})')

RED = {'red-a20': '-DBUG_A20_NO_HANDSHAKE', 'red-eoi0a': '-DBUG_EOI_ON_0A', 'red-noclear': '-DBUG_NOCLEAR', 'red-neat6f': '-DBUG_NEAT_NO_6F', 'red-a20on': '-DBUG_A20_LEFT_ON'}
def _red(sid, base, rom, note):
    d = dict(STAGES[base]); d.update(rom=rom, red=RED[rom], notes=note, title='RED control: ' + d['title'] + ' with ' + RED[rom], secs=900)
    STAGES[sid] = d
_red('w31-ami-red-a20', 'w31-ami-std', 'red-a20', 'the 8042 A20 handshake removed from kbc_a20: HIMEM/Windows must not work')
_red('w31-ami-red-eoi0a', 'w31-ami-fms1', 'red-eoi0a', 'an extra EOI on the 0Ah shutdown path: tests whether Windows (FasterModeSwitch=1) notices')
_red('w31-ami-red-neat6f', 'w31-ami-std', 'red-neat6f', 'NEAT register 6Fh bit 1 not driven: on ami286 the A20 gate cannot be closed, HIMEM reported "Unable to control A20" in M9b (the M9c RED)')
_red('w31-ami-red-a20on', 'w31-ami-std', 'red-a20on', 'A20 left ON at the end of POST: the roadmap item "a Windows start with A20 stuck"')
_red('w31-ami-red-noclear', 'w31-ami-std', 'red-noclear', 'the CMOS shutdown byte is not cleared after dispatch: a later reset is misread')

STAGES['w104-ami-win'] = w2('w104', 'ami286', 4096, ['CONFIG.SYS=' + str(_W / 'config-bare.sys'), 'FAKEVER.COM=' + str(_T / 'FAKEVER.COM')], 'w104', SUB_W2,
                            'Windows 1.04 (DOS reported as 3.30 by FAKEVER), menus, End Session (no DOS child: the 1.04 File>Run dialog was not worked out) (ami286)', notepad=False, menus=(('Alt+V', 'View menu'), ('Alt+S', 'Special menu')), exitk=('Alt+S', 'e'), runkey='KEY Enter', child=False)
STAGES['w104-pb-win'] = dict(STAGES['w104-ami-win'], machine='pb286', mem=2048, title='Windows 1.04 (DOS reported as 3.30 by FAKEVER), menus, End Session (pb286)')

# controls for the Windows/286 2.11 finding (media/config, not BIOS): the DOS version FAKEVER reports decides whether WIN starts
for _v, _f, _why in (('33', 'FAKEVER.COM', 'DOS reported as 3.30: WIN200 shows its logo and never goes on (expected: no E1ALIVE.COM, stuck on the logo)'),
                     ('50', 'FAKEV500.COM', 'DOS reported as 5.00: WIN refuses and returns to DOS at once (expected: E1ALIVE.COM exists, screen shows only the prompt)')):
    STAGES[f'w211-ami-ctl-dos{_v}'] = dict(title=f'CONTROL Windows/286 2.11, {_why}', os='w211', machine='ami286', rom='clean', mem=4096, ini=[], sub='DOS-version dependence of WIN200 (not a BIOS service)', secs=200,
                                           notes=_why, files={'E1ALIVE.COM': 'SHUTCNT 09h'}, pull=['E1ALIVE.COM'], control=True, shots=[60, 120, 180],
                                           puts=['CONFIG.SYS=' + str(_W / 'config-nohigh.sys'), 'FAKEVER.COM=' + str(_T / _f)], runs=['FAKEVER'], script=lambda: S.win_ctl('w211-ctl'))

STAGES['w211e-ami-ctl-dos33'] = dict(STAGES['w211-ami-ctl-dos33'], os='w211e', title='CONTROL Windows/286 2.11 with the EGA high-resolution display driver (instead of VGA), DOS reported as 3.30: same logo stall as with the VGA driver (it is not the display driver)')
STAGES['w211-pb-ctl-dos33'] = dict(STAGES['w211-ami-ctl-dos33'], machine='pb286', mem=2048, title='CONTROL Windows/286 2.11 on pb286, DOS reported as 3.30: same logo stall as on ami286 (it is not the machine model)')

for _k in ('w104-ami-win', 'w104-pb-win'):      # no Windows-application file proof exists for 1.04 (its File>Run was not worked out): host-timed screenshots must be graphics screens
    STAGES[_k].update(shots=list(range(60, 170, 12)), gfx_min=3)
