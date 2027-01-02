# SPDX-License-Identifier: MIT
"""M15 UXP: which source lines a build assembles, as far as the M15_NO_UXP switch decides it. Used by the readers that take facts from the source text
(tools/mkhelp.py: Setup labels and the hs_ references; tools/b3/gen_postcodes.py: message texts), so a reader never takes the text of the branch the build
leaves out (finding F-UXP-1: both readers used to keep the LAST `label: db` line of a file, whatever its %if branch).
M15 UXP2 (D98): the M15_NO_UXP2 switch is decided the same way (no_uxp2), and the two nest (a UXP2 block inside the FULL branch of a UXP one).

M17 FPS-1 (D154): the M17_NO_FPS1 switch is decided too, but only for a caller that passes no_fps1 (True or False; tools/mkhelp.py does, for the
Setup label of item 1.9). With no_fps1=None (the default, every other caller) its blocks are followed for nesting only, as before.
Only `%ifdef` / `%ifndef` blocks of M15_NO_UXP and M15_NO_UXP2 (and M17_NO_FPS1 when asked) are decided; every other %if is followed for nesting only and
its lines count as assembled."""
import re


def uxp_off(defs):
    """True when the NASM defines (a string or a list) include -DM15_NO_UXP"""
    if isinstance(defs, str):
        defs = defs.split()
    return '-DM15_NO_UXP' in defs


def uxp2_off(defs):
    """True when the NASM defines (a string or a list) include -DM15_NO_UXP2"""
    if isinstance(defs, str):
        defs = defs.split()
    return '-DM15_NO_UXP2' in defs


def beep_off(defs):
    """True when the NASM defines (a string or a list) include -DM17_NO_POSTBEEP (M17 B2-16: the Setup item "Beep after POST" is a left-out branch of setup.asm)"""
    if isinstance(defs, str):
        defs = defs.split()
    return '-DM17_NO_POSTBEEP' in defs


def fps1_off(defs):
    """True when the NASM defines (a string or a list) include -DM17_NO_FPS1"""
    if isinstance(defs, str):
        defs = defs.split()
    return '-DM17_NO_FPS1' in defs


def fd06_off(defs):
    """True when the NASM defines (a string or a list) include -DM18_NO_FD06 (M18 FD-06: the Setup item "Primary IDE channel" is a left-out branch of setup.asm)"""
    if isinstance(defs, str):
        defs = defs.split()
    return '-DM18_NO_FD06' in defs


def abswap_off(defs):
    """True when the NASM defines (a string or a list) include -DM19_NO_ABSWAP (M19 A:/B: swap: the Setup item "Swap floppy drives" is a left-out branch of setup.asm)"""
    if isinstance(defs, str):
        defs = defs.split()
    return '-DM19_NO_ABSWAP' in defs


V095_NEEDS = {        # v0.95: each change and the switches it does not live with, as src/core/rom.asm decides it (tests/test_fdboot095.py N1 compares the two)
    'BBOOT_ON': ('M19_NO_BBOOT', 'M19_NO_ABSWAP', 'M18_NO_FD11', 'M14_NO_G3'),
    'SETUPPW_ON': ('M19_NO_SETUPPW', 'M19_NO_BBOOT', 'M19_NO_ABSWAP', 'M18_NO_FD11', 'M14_NO_G3'),
    'PARTGEO_ON': ('M19_NO_PARTGEO', 'M19_NO_GEOPACK', 'M18_NO_FD01', 'M18_NO_FD06', 'M18_NO_FD13', 'M14_NO_A15'),
    'POSTWORDS_ON': ('M19_NO_POSTWORDS',),
    'BLKSET_ON': ('M20_NO_MULT', 'M18_NO_FD06', 'M19_NO_SMALLHD', 'M19_NO_ENTRYSEG', 'M19_NO_PVONCE', 'M19_NO_ATAWT', 'M18_NO_FD13', 'M14_NO_A15', 'M14_NO_A16'),      # 0.96
    # the POST report (0.94), named here because SET97_ON stands on it
    'POST_SCREEN': ('M20_NO_UI', 'M15_NO_UXP', 'M15_NO_UXP2', 'M17_NO_KBRLINE', 'M17_NO_FPS1', 'M17_NO_BOUNDED', 'M18_NO_UX08', 'M18_NO_FD11', 'M18_NO_RELABEL', 'M18_NO_FSER1', 'M19_NO_ABSWAP',
                    'E1DIAG', 'NO_C1_VIDEO'),
}
V095_NEEDS['SET97_ON'] = ('M20_NO_SET97', 'M17_NO_S2MARK', 'M15_NO_KBR') + V095_NEEDS['BLKSET_ON'] + V095_NEEDS['POST_SCREEN']      # 0.96


OPT_IN = ('ATLAS_MONITOR',)      # 0.96: options that are OFF unless named; decided like the v0.95 changes (a name is in the v095 set when the build has it)


def v095_on(defs):
    """the v0.95 changes in a build with these NASM defines (a string or a list): a set of the names src/core/rom.asm defines. They decide Setup rows and help texts"""
    if isinstance(defs, str):
        defs = defs.split()
    on = {n for n, sw in V095_NEEDS.items() if not any('-D' + s in defs for s in sw)}
    return on | {n for n in OPT_IN if '-D' + n in defs}      # 0.96: off unless its define is given (the ROM monitor and console redirection)


def relabel_off(defs):
    """True when the NASM defines (a string or a list) include -DM18_NO_RELABEL (M18.1 relabel, AR-79 D262: the M18 Setup labels are a left-out branch of setup.asm)"""
    if isinstance(defs, str):
        defs = defs.split()
    return '-DM18_NO_RELABEL' in defs


def active_lines(text, no_uxp, no_uxp2=False, no_beep=False, no_fps1=None, no_fd06=None, no_relabel=None, no_abswap=None, no_speed=None, no_mfmset=None, v095=None, no_shadow=None, no_timing=None, no_atapi=None):
    """-> [(line, assembled)] for every line of `text`: assembled is False inside the M15_NO_UXP / M15_NO_UXP2 branch this switch state leaves out
    (the %if / %else / %endif lines of such a block are returned as not assembled too: they carry no text)"""
    off = {'M15_NO_UXP': bool(no_uxp), 'M15_NO_UXP2': bool(no_uxp2), 'M17_NO_POSTBEEP': bool(no_beep)}
    if no_fps1 is not None:
        off['M17_NO_FPS1'] = bool(no_fps1)
    if no_fd06 is not None:                 # M18 FD-06: decided only for a caller that passes it (tools/mkhelp.py), like M17_NO_FPS1
        off['M18_NO_FD06'] = bool(no_fd06)
    if no_relabel is not None:              # M18.1 relabel: decided only for a caller that passes it (tools/mkhelp.py), like M18_NO_FD06
        off['M18_NO_RELABEL'] = bool(no_relabel)
    if no_abswap is not None:               # M19 A:/B: swap: decided only for a caller that passes it (tools/mkhelp.py), like M18_NO_FD06
        off['M19_NO_ABSWAP'] = bool(no_abswap)
    if no_speed is not None:                # 0.94: a board without a CPU speed line has no "CPU speed" row (a board fact, not a switch): decided only for a caller that passes it
        off['ATLAS_SPEED_CTL'] = not no_speed
    if no_mfmset is not None:               # 0.95: the "MFM hard disks" row (src/core/priv.inc MFMSET_ON): decided only for a caller that passes it
        off['MFMSET_ON'] = not no_mfmset
    if v095 is not None:                    # the set v095_on() gives; names of a feature that is in, like ATLAS_SPEED_CTL
        off.update({n: n in v095 for n in tuple(V095_NEEDS) + OPT_IN})
    if no_shadow is not None:               # 0.95: the Chipset page: a board with ATLAS_SHADOW, not built with -DM19_NO_SHADOW (tools/mkhelp.py passes it)
        off['SHADOW_ON'] = not no_shadow
    if no_timing is not None:               # 0.95: its wait state rows (ATLAS_TIMING, -DM19_NO_TIMING)
        off['TIMING_ON'] = not no_timing
    if no_atapi is not None:                # 0.96: the CD-ROM and Zip rows: a board fact, like ATLAS_SPEED_CTL
        off['ATLAS_ATAPI'] = not no_atapi
    out, stack = [], []          # stack entries: None (another %if) or [is_uxp_block, branch_taken]
    for ln in text.splitlines():
        m = re.match(r'^\s*%(ifdef|ifndef)\s+(M15_NO_UXP2?|M17_NO_POSTBEEP|M17_NO_FPS1|M18_NO_FD06|M18_NO_RELABEL|M19_NO_ABSWAP|ATLAS_SPEED_CTL|MFMSET_ON|SHADOW_ON|TIMING_ON|ATLAS_ATAPI|' + '|'.join(tuple(V095_NEEDS) + OPT_IN) + r')\b', ln)
        if m and m.group(2) in off:
            stack.append([True, (m.group(1) == 'ifdef') == off[m.group(2)]])
            out.append((ln, False)); continue
        if re.match(r'^\s*%if', ln):
            stack.append(None); out.append((ln, all(s is None or s[1] for s in stack[:-1]))); continue
        if re.match(r'^\s*%else\b', ln) and stack and stack[-1] is not None:
            stack[-1][1] = not stack[-1][1]
            out.append((ln, False)); continue
        if re.match(r'^\s*%endif\b', ln) and stack:
            top = stack.pop()
            out.append((ln, top is None and all(s is None or s[1] for s in stack))); continue
        out.append((ln, all(s is None or s[1] for s in stack)))
    return out


def assembled_text(text, no_uxp, no_uxp2=False, no_beep=False, no_fps1=None, no_fd06=None, no_relabel=None, no_abswap=None, no_speed=None, no_mfmset=None, v095=None, no_shadow=None, no_timing=None, no_atapi=None):
    """the text with the left-out M15_NO_UXP / M15_NO_UXP2 branches removed (line count kept: a left-out line becomes empty)"""
    return '\n'.join(ln if ok else '' for ln, ok in active_lines(text, no_uxp, no_uxp2, no_beep, no_fps1, no_fd06, no_relabel, no_abswap, no_speed, no_mfmset, v095, no_shadow, no_timing, no_atapi)) + '\n'
