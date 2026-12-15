# SPDX-License-Identifier: MIT
"""KEYFEED script generators for the E1 stages (own code).  Every script runs in 8042 hardware mode (MODE HW: make/break codes through the 8042,
so each key goes through IRQ1 and the BIOS's own INT 09h), ends with `LOG E1-DONE` (the runner's stop marker) and uses `LOG SHOT:name` where the runner
should take a screenshot (the runner sees the tag appear in the guest's own log on the disk image, so the shot is synchronised with the guest, not with the host clock).
WAITSCREEN only reads the text page (B800/B000): in a DOS prompt or a DOS box it is a real check; in the Windows graphics screen it cannot see, so those steps
are timed waits (guest timer ticks, 18.2 per second) and are judged from the screenshots.  A WAITSCREEN that times out is logged `FAIL WAITSCREEN timeout` and `END FAIL`."""

def _std_open(flag, tag, launch=None):
    lines = list(launch) if launch else ['cd ' + chr(92) + 'windows', f'win {flag}']      # command lines typed in order; the last one starts Windows
    s = [f'; E1 {tag}', 'MODE HW', 'TIMEOUT 1100', 'WAIT 54', f'LOG E1 {tag}: {lines[-1]}']
    for ln in lines: s += [f'TEXT {ln}', 'KEY Enter', 'WAIT 18']
    return s + ['WAIT 900', 'LOG SHOT:pm-start', 'WAIT 36']

def _about(n='about'):
    return ['KEY Alt+H', 'WAIT 18', 'TEXT a', 'WAIT 360', f'LOG SHOT:{n}', 'WAIT 18', 'KEY Enter', 'WAIT 36']

def _run(cmd, wait):
    return ['KEY Alt+F', 'WAIT 18', 'TEXT r', 'WAIT 36', f'TEXT {cmd}', 'KEY Enter', f'WAIT {wait}']

def _dosbox(i, count):
    s = _run('command.com', 450) + [f'LOG SHOT:dosbox{i}', 'WAIT 18', 'TEXT ver', 'KEY Enter', 'WAITSCREEN MS-DOS Version', 'WAIT 18']
    if count:
        s += ['TEXT shutcnt2', 'KEY Enter', 'WAITSCREEN SHUTCNT 09h', 'WAIT 18']
    s += ['DUMP', 'TEXT exit', 'KEY Enter', 'WAIT 450', f'LOG back in Windows after DOS box {i}']
    return s

def _notepad():
    return (['KEY Alt+F', 'WAIT 18', 'TEXT r', 'WAIT 54', 'LOG SHOT:run-dialog', 'TEXT notepad', 'WAIT 18', 'LOG SHOT:run-typed', 'KEY Enter', 'WAIT 360',
            'LOG SHOT:notepad-open', 'TEXT E1 notepad line one', 'WAIT 36', 'LOG SHOT:notepad-typed', 'KEY Alt+F', 'WAIT 36', 'TEXT s', 'WAIT 90', 'LOG SHOT:saveas',
            'TEXT c:\\e1note.txt', 'WAIT 18', 'KEY Enter', 'WAIT 180', 'LOG SHOT:notepad-saved', 'KEY Alt+F', 'WAIT 36', 'TEXT x', 'WAIT 90', 'LOG SHOT:notepad-closed'])

def _winfile(confirm=False):
    return _run('winfile', 360) + ['LOG SHOT:winfile', 'WAIT 18', 'KEY Alt+F', 'WAIT 36', 'TEXT x', 'WAIT 270', 'LOG SHOT:winfile-closed'] + (['KEY Enter', 'WAIT 270'] if confirm else [])

def _exit_windows(extra_enter=False):
    s = ['KEY Alt+F', 'WAIT 18', 'TEXT x', 'WAIT 90', 'LOG SHOT:exit-dialog', 'KEY Enter', 'WAIT 900', 'KEY Enter', 'WAIT 90']
    if extra_enter: s += ['KEY Enter', 'WAIT 90']
    s += ['LOG left Windows: the DOS prompt must answer', 'TEXT mem', 'KEY Enter', 'WAITSCREEN Conventional', 'WAIT 18', 'DUMP']
    return s

def _fin():
    return ['LOG E1-DONE', 'END']

def win_std(flag='/S', boxes=3, count=False, apps=True, tag='win-standard', exit_extra=False, launch=None, fm_confirm=False):
    """Windows 3.x started with WIN <flag>: Program Manager, Help>About, `boxes` DOS boxes (File>Run command.com, ver, exit), optional Notepad save and File Manager,
    File>Exit Windows, then `mem` at the DOS prompt (the keyboard, DOS and the BIOS must have survived every mode switch)."""
    s = _std_open(flag, tag, launch) + _about()
    for i in range(1, boxes + 1): s += _dosbox(i, count)
    if apps: s += _notepad() + _winfile(fm_confirm)
    s += _exit_windows(exit_extra) + _fin()
    return CRLF.join(s) + CRLF

CRLF = chr(13) + chr(10)

def win_real(flag='/R', boxes=2, tag='win-real', exit_extra=False):
    """Windows 3.0 Real Mode: the same walk (a DOS box in Real Mode is a COMMAND.COM child, no mode switch)."""
    return win_std(flag, boxes, False, True, tag, exit_extra)

def win2(boxes=2, count=False, tag='win2', rcmd='win', notepad=True, menu_keys=(('Alt+S', 'Special menu'),), exit_keys=('Alt+F', 'x'), runkey='TEXT r', child=True):
    r"""Windows 1.x/2.x (real mode, MS-DOS Executive): start, menus, (Notepad typed + saved with File>Save As), (a DOS child: E1MARK.COM, which writes C:\E1CHILD.TXT; Windows warns that
    E1MARK.PIF is missing and Tab+Enter accepts the standard defaults), then the exit keys, then DOS-prompt checks that do not depend on the screen: COPY makes C:\E1ALIVE.COM from SHUTCNT2.COM
    (DOS and the keyboard are alive after Windows exited); the host checks the files after the run."""
    s = ['; E1 ' + tag, 'MODE HW', 'TIMEOUT 1100', 'WAIT 54', f'LOG E1 {tag}: {rcmd}', 'TEXT cd \\windows', 'KEY Enter', 'WAIT 18', f'TEXT {rcmd}', 'KEY Enter', 'WAIT 900',
         'LOG SHOT:desktop', 'WAIT 36', 'KEY Alt+F', 'WAIT 90', 'LOG SHOT:file-menu', 'KEY Esc', 'WAIT 54']
    for k, nm in menu_keys:
        s += ['KEY ' + k, 'WAIT 90', 'LOG SHOT:menu-' + nm.split()[0].lower(), 'KEY Esc', 'WAIT 54']
    if notepad:
        s += ['KEY Esc', 'WAIT 36', 'KEY Alt+F', 'WAIT 36', runkey, 'WAIT 90', 'TEXT notepad', 'WAIT 18', 'KEY Enter', 'WAIT 540', 'LOG SHOT:notepad-open', 'TEXT E1 w2 note', 'WAIT 36',
              'KEY Alt+F', 'WAIT 54', 'TEXT a', 'WAIT 180', 'LOG SHOT:saveas', 'TEXT c:\\e1note.txt', 'WAIT 18', 'KEY Enter', 'WAIT 270', 'LOG SHOT:saved',
              'KEY Alt+F', 'WAIT 54', 'TEXT x', 'WAIT 360', 'LOG SHOT:notepad-closed', 'KEY Esc', 'WAIT 54']
    if child:
        s += ['KEY Esc', 'WAIT 36', 'KEY Alt+F', 'WAIT 36', runkey, 'WAIT 90', 'TEXT e1mark', 'WAIT 18', 'KEY Enter', 'WAIT 540', 'LOG SHOT:pif-warning', 'KEY Tab', 'WAIT 36',
              'KEY Enter', 'WAIT 720', 'LOG SHOT:dos-child', 'KEY Alt+Space', 'WAIT 90', 'LOG SHOT:child-sysmenu', 'TEXT c', 'WAIT 360', 'LOG SHOT:child-closed', 'KEY Esc', 'WAIT 54']
    s += ['LOG SHOT:before-exit', 'KEY ' + exit_keys[0], 'WAIT 36', 'TEXT ' + exit_keys[1], 'WAIT 360', 'LOG SHOT:exit-dialog', 'KEY Enter', 'WAIT 900', 'LOG SHOT:after-exit', 'KEY Enter', 'WAIT 90',
          'TEXT copy c:\\shutcnt2.com c:\\e1alive.com', 'KEY Enter', 'WAIT 180', 'DUMP',
          'MODE BUF', 'TEXT copy c:\\shutcnt2.com c:\\e1alivb.com', 'KEY Enter', 'WAIT 180', 'MODE HW',      # the same command through the BIOS buffer: separates "DOS is dead" from "IRQ1/INT 09h path is dead"
          'DUMP', 'TEXT type c:\\e1child.txt', 'KEY Enter', 'WAIT 90', 'DUMP', 'LOG E1-DONE', 'END']
    return CRLF.join(s) + CRLF


def win_ctl(tag='ctl'):
    r"""control for the DOS-version finding: start WIN, give it 50 s, then see whether DOS answers (COPY makes C:\E1ALIVE.COM)."""
    s = ['; E1 ' + tag, 'MODE HW', 'TIMEOUT 300', 'WAIT 54', 'LOG E1 ' + tag + ': win', 'TEXT cd \\windows', 'KEY Enter', 'WAIT 18', 'TEXT win', 'KEY Enter', 'WAIT 900',
         'LOG SHOT:after-win', 'TEXT copy c:\\shutcnt2.com c:\\e1alive.com', 'KEY Enter', 'WAIT 180', 'DUMP', 'LOG E1-DONE', 'END']
    return CRLF.join(s) + CRLF
