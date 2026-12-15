# SPDX-License-Identifier: MIT
"""D121 T1-6 (86Box lane hygiene): python tests/test_t16_86box_hygiene.py   (desk test: no 86Box, no build, no hardware)
  1  every generator of an 86Box config (the files below) writes `time_sync = disabled` inside [Machine], not another section.
     Desk-measured 2026-10-21 on 86Box 6.0 [build 9001]: with the line the guest INT 1Ah RTC read 2000-00-00 00:00:06 on two boots; with it
     removed (-HostTime) it read the host date and time; the same line under [General] was ignored (guest followed the host).
  2  tools/run-86box.ps1 writes emu-identity.json (exe path, ProductVersion, exe SHA-256, machine, NVR SHA-256s), and -HostTime is the only way to omit the line.
  3  tools/smoke.py: staged_guard copies emu-identity.json into the row (a run without one is labelled MISSING, never silently empty) and write_report emits an `emulator` block."""
import sys, json, re, types, tempfile, pathlib, hashlib, importlib.util
ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('smoke', ROOT / 'tools' / 'smoke.py'); smoke = importlib.util.module_from_spec(spec); sys.path.insert(0, str(ROOT / 'tools')); spec.loader.exec_module(smoke)
tally = {'PASS': 0, 'FAIL': 0}
def check(name, ok, msg=''):
    tally['PASS' if ok else 'FAIL'] += 1
    print('PASS' if ok else 'FAIL', name, '|', str(msg)[:300])

GENS = ['tools/run-86box.ps1', 'tools/c1/run-86box-c1.ps1', 'tools/serial/vm86.py', 'tools/e1/e1lib.py']
def machine_section_has_time_sync(text):
    """the [Machine] section of a generator: from the literal '[Machine]' up to the next '[Video]' (all four generators write Video straight after Machine)"""
    i = text.find('[Machine]'); j = text.find('[Video]', i)
    sec = text[i:j] if i >= 0 and j > i else ''
    return bool(sec) and ('time_sync = disabled' in sec or '$tsLine' in sec), sec
for g in GENS:
    t = (ROOT / g).read_text(encoding='utf-8')
    if g.endswith('e1lib.py'): t = t.replace("'[Machine]'", '[Machine]').replace("'[Video]'", '[Video]')
    ok, sec = machine_section_has_time_sync(t)
    check(f'1 {g}: time_sync = disabled is inside [Machine]', ok, sec[:80].replace('\n', ' '))
# RED for the checker itself: a [General] placement, and a generator without the line, must both fail it
bad = '[General]\ntime_sync = disabled\n\n[Machine]\nmachine = x\n\n[Video]\n'
check('1 RED the checker refuses time_sync under [General] only', machine_section_has_time_sync(bad)[0] is False, '')
check('1 RED the checker refuses a [Machine] section without it', machine_section_has_time_sync('[Machine]\nmachine = x\n[Video]\n')[0] is False, '')

ps = (ROOT / 'tools' / 'run-86box.ps1').read_text(encoding='utf-8')
check('2 run-86box.ps1 has -HostTime as the only switch that omits the line', "[switch]$HostTime" in ps and "if ($HostTime) { '' } else { 'time_sync = disabled' }" in ps, '')
for k in ('exe_path', 'product_version', 'exe_sha256', 'machine', 'nvr', 'emu-identity.json'):
    check(f'2 run-86box.ps1 identity carries {k}', k in ps, '')

TMP = pathlib.Path(tempfile.mkdtemp(prefix='t16-'))
data = b'\x01' * 65536
h = hashlib.sha256(data).hexdigest()
def rd(identity):
    r = pathlib.Path(tempfile.mkdtemp(prefix='run-', dir=TMP)); (r / 'roms' / 'machines' / 'ami286').mkdir(parents=True); (r / 'roms' / 'machines' / 'ami286' / 'AMIC206.BIN').write_bytes(data)
    (r / 'run.txt').write_text('pid=1 exited=False')
    if identity is not None: (r / 'emu-identity.json').write_text(json.dumps(identity), encoding='utf-8')
    return r
ctx = types.SimpleNamespace(built={'ami286': {'stage': [{'name': 'AMIC206.BIN', 'path': 'x', 'sha256': h}]}})
ident = {'exe_path': 'C:/x/86Box.exe', 'product_version': '6.0', 'exe_sha256': 'ab' * 32, 'machine': 'ami286', 'nvr': [{'name': 'ami286.nvr', 'sha256': 'cd' * 32}]}
row = smoke.Row('s1/boot/ami-hd', 's1'); ok = smoke.staged_guard(ctx, row, 'ami286', rd(ident))
check('3 staged_guard copies the identity (machine, ProductVersion, NVR sha256) into the row', ok and row.info.get('emulator') == ident, row.info.get('emulator'))
row = smoke.Row('s1/boot/ami-hd', 's1'); ok = smoke.staged_guard(ctx, row, 'ami286', rd(None))
check('3 RED no identity file -> labelled MISSING in the row, not absent and not empty', ok and str(row.info.get('emulator', '')).startswith('MISSING'), row.info.get('emulator'))
src = (ROOT / 'tools' / 'smoke.py').read_text(encoding='utf-8')
check("3 smoke.write_report emits the 'emulator' block (exe path, ProductVersion, SHA-256)", "'emulator': emu" in src and "'product_version'" in src and "'exe_sha256'" in src, '')

# ---- T1-6b: valid fixed RTC date in the normal NVR fixtures, one deliberately invalid fixture (tools/nvrdate.py)
import nvrdate
sys.path.insert(0, str(ROOT / 'tests')); import harness
base = bytes(harness.cmos_default())        # the shape of the real fixtures: A=00 B=02 D=80, century 20h, valid checksums
s = nvrdate.stamp(base)
bcd = lambda v: (v >> 4) * 10 + (v & 15)
check('4 stamp: 1990-01-01 12:00:00 Monday, BCD, century 19h', (bcd(s[0x32]) * 100 + bcd(s[9]), bcd(s[8]), bcd(s[7]), bcd(s[4]), bcd(s[2]), bcd(s[0]), s[6]) == (1990, 1, 1, 12, 0, 0, 2) and s[0x0B] & 4 == 0, s[:10].hex())
check('4 stamp leaves status A-D, 10h-2Dh and both checksums alone and the checksums stay valid', s[0x0A:0x0E] == base[0x0A:0x0E] and s[0x10:0x32] == base[0x10:0x32] and s[0x33:0x40] == base[0x33:0x40] and nvrdate.sums(s) == (True, True), nvrdate.sums(s))
bad = bytearray(base); bad[0x2F] ^= 0xFF
check('4 RED a deliberately corrupt checksum stays corrupt (stamp never repairs a fixture)', nvrdate.sums(nvrdate.stamp(bytes(bad)))[0] is False, '')
check('4 RED the old fixture is what the follow-up found: zeros in 00h-09h (month 00)', base[0:10] == bytes(10) and base[8] == 0, base[:10].hex())
inv = nvrdate.invalid(base)
check('4 invalid fixture: month 00, day 00, status D bit 7 clear and a BAD 2Eh/2Fh checksum (the checksum is what 86Box lets reach the BIOS path)', inv[8] == 0 and inv[7] == 0 and inv[0x0D] & 0x80 == 0 and nvrdate.sums(inv)[0] is False, inv[:14].hex())
try: nvrdate.stamp(bytes(16)); short_ok = False
except ValueError: short_ok = True
check('4 RED a too-short image raises', short_ok, '')
check('4 run-86box.ps1 stamps -Nvr unless INVALID in the name or -NvrAsIs; mknvr.py writes the INVALID fixture',
      "nvrdate.py') stamp" in ps and "-match 'INVALID'" in ps and '[switch]$NvrAsIs' in ps and 'INVALID-DATE-AND-CHECKSUM' in (ROOT / 'tools' / 'm8' / 'mknvr.py').read_text(encoding='utf-8'), '')
rec = json.loads((ROOT / 'tools' / 'nvr-fixtures-rtc.json').read_text())
check('4 tools/nvr-fixtures-rtc.json lists the stamped fixtures with both sha256 (regenerate: python tools/nvrdate.py record <repo>/build tools/nvr-fixtures-rtc.json)', len(rec['fixtures']) > 0 and all(len(v['stamped_sha256']) == 64 for v in rec['fixtures'].values()), len(rec['fixtures']))
print('RESULT %d PASS %d FAIL' % (tally['PASS'], tally['FAIL']))
sys.exit(1 if tally['FAIL'] else 0)
