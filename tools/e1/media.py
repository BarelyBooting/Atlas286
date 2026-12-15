# SPDX-License-Identifier: MIT
"""Where the installation media are and how each is installed.  Media are the owner's, read only: they are copied flat into a run image, never into the repository."""
import pathlib
import e1lib as _L
_W = _L.WORK
M = pathlib.Path(__import__('os').environ.get('ATLAS_MEDIA', r'<set ATLAS_MEDIA: retail installation media are not distributed>'))

def imgs(folder, names):
    return [M / folder / n for n in names]

SPEC = {
    'w30': dict(title='Windows 3.0 (7 x 720K)',
                disks=imgs('windows-3.0', [f'DISK0{i}.IMG' for i in range(1, 8)]),
                install_script='w30-install.key', install_run=[r'CD \WSRC', 'SETUP'], install_secs=2400),
    'w31': dict(title='Windows 3.1 (6 x 1.44M), unattended SETUP /H',
                disks=imgs('windows-3.1', [f'Disk0{i}.img' for i in range(1, 7)]),
                install_script='probe.key', noload=True, install_puts=[r'W3X.SHH=' + str(pathlib.Path(__file__).parent / 'scripts' / 'w3x.shh')],
                install_run=[r'CD \WSRC', r'SETUP /H:C:\W3X.SHH', 'SET M=E1-DONE', r'ECHO ] %M%>C:\E1DONE.TXT'], install_secs=1800, mem={'ami286': 8192, 'pb286': 2048}),
    'w311': dict(title='Windows 3.11 (6 x 1.44M), unattended SETUP /H',
                disks=imgs('windows-3.11', [f'DISK{i}.IMG' for i in range(1, 7)]),
                install_script='probe.key', noload=True, install_puts=[r'W3X.SHH=' + str(pathlib.Path(__file__).parent / 'scripts' / 'w3x.shh')],
                install_run=[r'CD \WSRC', r'SETUP /H:C:\W3X.SHH', 'SET M=E1-DONE', r'ECHO ] %M%>C:\E1DONE.TXT'], install_secs=1800, mem={'ami286': 8192, 'pb286': 2048}),
    'w211': dict(title='Windows/286 2.11 (4 x 1.2M 5.25), interactive SETUP, disks copied to C:\D1..D4',
                disks=None, flats=[('D%d' % i, [M / 'windows-2.11' / ('Disk%d.img' % i)]) for i in range(1, 5)],
                install_script='w211-install.key', install_run=[], install_secs=1800, mem={'ami286': 4096, 'pb286': 2048},
                install_puts=['CONFIG.SYS=' + str(_W / 'config-nohigh.sys')]),
    'w211e': dict(title='Windows/286 2.11, EGA hires display driver (diagnostic variant of w211)', disks=None, flats=[('D%d' % i, [M / 'windows-2.11' / ('Disk%d.img' % i)]) for i in range(1, 5)], install_script='w211e-install.key', install_run=[], install_secs=1800, mem={'ami286': 4096, 'pb286': 2048}, install_puts=['CONFIG.SYS=' + str(_W / 'config-nohigh.sys')]),
    'w203': dict(title='Windows 2.03 (5 x 720K), disks copied to C:\D1..D5', disks=None,
                flats=[('D%d' % i, [M / 'windows-2.03' / ('disk%d.img' % i)]) for i in range(1, 6)],
                install_script='w203-install.key', install_run=['FAKEVER'], install_secs=900, mem={'ami286': 4096, 'pb286': 2048},
                install_puts=['CONFIG.SYS=' + str(_W / 'config-bare.sys'), 'FAKEVER.COM=' + str(pathlib.Path(__file__).parent / 'FAKEVER.COM')]),
    'w104': dict(title='Windows 1.04 (7 x 360K 5.25): D1-D6 merged on one 2.88 floppy in A:', disks=None,
                flats=[], srcs=[M / 'windows-1.04' / n for n in ('D1_Setup.img', 'D2_Build.img', 'D3_Utility.img', 'D4_Font.img', 'D5_Apps.img', 'D6_Write.img')],
                install_script='w104-install.key', install_run=['FAKEVER'], install_secs=1500, super_floppy=True, mem={'ami286': 4096, 'pb286': 2048},
                install_puts=['CONFIG.SYS=' + str(_W / 'config-bare.sys'), 'FAKEVER.COM=' + str(pathlib.Path(__file__).parent / 'FAKEVER.COM')]),
}
