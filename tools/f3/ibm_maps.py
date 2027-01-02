# SPDX-License-Identifier: MIT
"""F3: the IBM AT BIOS data area (40:00-FF) and CMOS (70h/71h) maps, as data, and Atlas's explained writes.
Own words, written from the public IBM AT / PS/2 technical-reference convention as summarised in `<repo>\\docs\\M9d2.md`, `kb\\bios-anatomy\\*.md` and the research notes the roadmap cites
(DEBUG-RESEARCH App. A, the MR anatomy note). **The map is cited from those notes, not re-read from an IBM original** (M9d said so for the BDA; the same holds here): a wrong cell here would make a wrong
write look explained or a right write look unexplained, so every owner below is also a claim to be checked against a real BIOS listing when one is at hand.
IBM_BDA(off) -> {'name', 'owner'};  IBM_CMOS(idx) -> {'name', 'owner'};  RULES_* = the writes Atlas is allowed to make, each with the reason (this is what "explained" means)."""

# (lo, hi, name, owner) ; owners: POST, keyboard, floppy, fixed disk, timer, video, serial, parallel, system (INT 15h/1Ah), DOS/applications, LAN, reserved
_BDA = [
    (0x00, 0x07, 'COM1-COM4 base I/O ports', 'POST'),
    (0x08, 0x0D, 'LPT1-LPT3 base I/O ports', 'POST'),
    (0x0E, 0x0F, 'LPT4 base (AT) / EBDA segment (PS/2): Atlas keeps it 0 (D18)', 'POST'),
    (0x10, 0x11, 'equipment word (INT 11h)', 'POST'),
    (0x12, 0x12, 'reserved (manufacturing test)', 'reserved'),
    (0x13, 0x14, 'base memory size in KB (INT 12h)', 'POST'),
    (0x15, 0x16, 'reserved (manufacturing / I/O channel error codes)', 'reserved'),
    (0x17, 0x17, 'keyboard shift flags 1', 'keyboard'),
    (0x18, 0x18, 'keyboard shift flags 2', 'keyboard'),
    (0x19, 0x19, 'Alt+keypad number accumulator', 'keyboard'),
    (0x1A, 0x1B, 'keyboard buffer head', 'keyboard'),
    (0x1C, 0x1D, 'keyboard buffer tail', 'keyboard'),
    (0x1E, 0x3D, 'keyboard buffer (16 words)', 'keyboard'),
    (0x3E, 0x3E, 'diskette recalibrate status', 'floppy'),
    (0x3F, 0x3F, 'diskette motor status', 'floppy'),
    (0x40, 0x40, 'diskette motor-off countdown', 'floppy'),
    (0x41, 0x41, 'diskette last operation status', 'floppy'),
    (0x42, 0x48, 'FDC status/command result bytes', 'floppy'),
    (0x49, 0x49, 'current video mode', 'video'),
    (0x4A, 0x4B, 'text columns', 'video'),
    (0x4C, 0x4D, 'video page size', 'video'),
    (0x4E, 0x4F, 'current page start offset', 'video'),
    (0x50, 0x5F, 'cursor position, pages 0-7', 'video'),
    (0x60, 0x61, 'cursor type (end/start line)', 'video'),
    (0x62, 0x62, 'active display page', 'video'),
    (0x63, 0x64, 'CRT controller base port', 'video'),
    (0x65, 0x65, 'mode select register copy (3x8)', 'video'),
    (0x66, 0x66, 'colour select register copy (3x9)', 'video'),
    (0x67, 0x6A, 'warm-resume return address (shutdown 05h/09h/0Ah)', 'POST'),
    (0x6B, 0x6B, 'last spurious interrupt (IRQ mask copy, AT)', 'POST'),
    (0x6C, 0x6F, 'timer tick count (18.2/s)', 'timer'),
    (0x70, 0x70, 'timer rollover (24 h) flag', 'timer'),
    (0x71, 0x71, 'Ctrl-Break flag (bit 7)', 'keyboard'),
    (0x72, 0x73, 'reset flag (1234h = warm boot, memory test skipped)', 'POST'),
    (0x74, 0x74, 'fixed disk last status', 'fixed disk'),
    (0x75, 0x75, 'number of fixed disks', 'fixed disk'),
    (0x76, 0x77, 'fixed disk control byte / port offset (XT; AT: reserved)', 'fixed disk'),
    (0x78, 0x7B, 'LPT1-4 time-out counts', 'POST'),
    (0x7C, 0x7F, 'COM1-4 time-out counts', 'POST'),
    (0x80, 0x81, 'keyboard buffer start offset', 'POST'),
    (0x82, 0x83, 'keyboard buffer end offset', 'POST'),
    (0x84, 0x84, 'EGA/VGA rows - 1', 'video'),
    (0x85, 0x86, 'EGA/VGA character height', 'video'),
    (0x87, 0x89, 'EGA/VGA control, switches, VGA flags', 'video'),
    (0x8A, 0x8A, 'display combination code index', 'video'),
    (0x8B, 0x8B, 'diskette last data-transfer rate', 'floppy'),
    (0x8C, 0x8E, 'fixed disk controller status, error, interrupt flag', 'fixed disk'),
    (0x8F, 0x8F, 'diskette controller information', 'floppy'),
    (0x90, 0x93, 'diskette media state, drives 0-3', 'floppy'),
    (0x94, 0x95, 'diskette current cylinder, drives 0-1', 'floppy'),
    (0x96, 0x96, 'keyboard status flags 3 (E0/E1 pending, right Ctrl/Alt, enhanced keyboard)', 'keyboard'),
    (0x97, 0x97, 'keyboard LED flags and command status', 'keyboard'),
    (0x98, 0x9B, 'user wait-complete flag pointer (INT 15h AH=83h)', 'system'),
    (0x9C, 0x9F, 'user wait count in microseconds', 'system'),
    (0xA0, 0xA0, 'wait active flag', 'system'),
    (0xA1, 0xA7, 'LAN A bytes', 'LAN'),
    (0xA8, 0xAB, 'pointer to the video parameter save area (EGA/VGA)', 'video'),
    (0xAC, 0xEF, 'reserved', 'reserved'),
    (0xF0, 0xFF, 'intra-application communication area', 'DOS/applications'),
]


def IBM_BDA(off):
    for lo, hi, name, owner in _BDA:
        if lo <= off <= hi:
            return {'name': name, 'owner': owner}
    return {'name': '(not listed)', 'owner': 'unmapped'}


_CMOS = [
    (0x00, 0x09, 'RTC time and date (seconds, alarm secs, minutes, alarm min, hours, alarm hours, weekday, day, month, year)', 'RTC'),
    (0x0A, 0x0D, 'RTC status registers A-D', 'RTC'),
    (0x0E, 0x0E, 'diagnostic status byte', 'POST'),
    (0x0F, 0x0F, 'shutdown status byte (warm-resume reason)', 'POST'),
    (0x10, 0x10, 'diskette drive types (A high nibble, B low)', 'Setup'),
    (0x11, 0x11, 'reserved (PS/2: fixed disk type 1 extension)', 'reserved'),
    (0x12, 0x12, 'fixed disk types (C high nibble, D low)', 'Setup'),
    (0x13, 0x13, 'reserved (PS/2: typematic)', 'reserved'),
    (0x14, 0x14, 'equipment byte', 'Setup'),
    (0x15, 0x16, 'base memory size in KB (low, high)', 'POST'),
    (0x17, 0x18, 'extended memory size in KB (low, high)', 'POST'),
    (0x19, 0x1A, 'fixed disk 1/2 extended type (PS/2; AT: reserved)', 'reserved'),
    (0x1B, 0x2D, 'reserved', 'reserved'),
    (0x2E, 0x2F, 'checksum of 10h-2Dh (high, low)', 'Setup'),
    (0x30, 0x31, 'extended memory found at POST (low, high)', 'POST'),
    (0x32, 0x32, 'century (BCD)', 'Setup'),
    (0x33, 0x33, 'information flags (bit 7 = 128 KB memory installed...)', 'POST'),
    (0x34, 0x37, 'reserved', 'reserved'),
    (0x38, 0x3D, 'Atlas range: signature, boot order, POST flags, Num Lock, serial, option bits', 'Atlas'),
    (0x3E, 0x3F, 'Atlas range checksum of 38h-3Dh (high, low)', 'Atlas'),
    (0x40, 0x7F, 'beyond the AT 64 bytes: model specific (Atlas uses none)', 'model-specific'),
]


def IBM_CMOS(idx):
    for lo, hi, name, owner in _CMOS:
        if lo <= idx <= hi:
            return {'name': name, 'owner': owner}
    return {'name': '(not listed)', 'owner': 'unmapped'}


OWNER_NOTE = {'POST': 'BIOS initialises it at power-on', 'video': 'the video BIOS (an option ROM, or Atlas C1 later) owns it; Atlas writes only as the documented stand-in',
              'reserved': 'IBM lists it reserved: Atlas must not use it', 'DOS/applications': 'not the BIOS', 'LAN': 'not used on an AT'}

# What Atlas may WRITE, each with its reason. who = regex on the symbol group (text before the first '.'), phase = 'post' / 'services' / 'setup' / None (any), zero_only = the rule covers writes of zero only.
# Filled from the first observed run (docs/F3.md section 3): a write by a symbol that no rule here covers is UNEXPLAINED.
def _r(lo, hi, who, why, phase=None, **kw):
    d = {'lo': lo, 'hi': hi, 'who': who, 'why': why, 'phase': phase}
    d.update(kw)
    return d


RULES_BDA = [
    _r(0x00, 0xFF, 'entry', 'POST zeroes 40:00-FF at power-on as every BIOS does (zero carries no state; D18 allows zeros everywhere)', 'post', zero_only=True),
    _r(0x00, 0x01, 'entry', 'base-memory sizing probes word 0 of each 1 KB block; the block at 400h starts the BDA, so 40:00-01 holds the test patterns A55Ah / 5AA5h for a few instructions, the original is put back and POST zeroes the BDA straight after', 'post'),
    _r(0x00, 0x01, 'base_probe', 'the same base-memory probe where the loop is a routine (src/core/basemem.asm, v0.95): it runs twice, early and at checkpoint 07h, and puts the word back each time', 'post'),
    _r(0x13, 0x14, 'entry', 'POST publishes the base memory size (INT 12h, "Base memory" line, CMOS 15h/16h hold the installed size, one more); 639 because the top KB is the private block (D18, M9d2)', 'post'),
    _r(0x13, 0x14, 'base_early', 'v0.95: the size found early, so that the private block can be made before the chipset is set up; POST publishes the final size over it', 'post'),
    _r(0x12, 0x12, 'priv_home|ser_init', 'the code of the top of base memory in bits 6-4, by which every handler finds the private block, and in bit 0 whether console redirection is on (src/core/priv.inc PRIV_HOME, RED_HINT). IBM lists the byte as reserved: this is the one exception, accepted in decision D320', 'post', ruling='D320'),
    _r(0x1A, 0x1D, 'entry', 'POST resets the keyboard buffer head and tail to the start of the buffer (1Eh)', 'post'),
    _r(0x80, 0x83, 'entry', 'POST stores the keyboard buffer start (1Eh) and end (3Eh) offsets', 'post'),
    _r(0x10, 0x11, 'cmos_apply|equip_fix', 'equipment word from CMOS 14h and the detected devices (floppies, 287, video, serial/parallel counts); owner POST', 'post'),
    _r(0x67, 0x6A, 'ext_probe|mt_pm|mt_resume', 'return address for the warm resume after the extended-memory probe (and, B1, each protected-mode RAM-test session) resets the CPU (shutdown 0Ah protocol); owner POST; mt_resume clears it again', 'post'),
    _r(0x3E, 0x40, 'fd_init|fd_reset|int08|flop13|fd_wait', 'diskette recalibrate / motor status and motor-off countdown: the floppy driver and the timer tick own them', None),
    _r(0x3E, 0x3F, 'fd_reset_di', 'M17 FPS-1 (1ce86af): fd_reset_di is the second entry of fd_reset (DI = 0 at runtime, DI <> 0 from the POST step test fps_init); it zeroes the motor status (3Fh) and the recalibrate status (3Eh) as fd_reset always did, the floppy driver on its own bytes', None, zero_only=True),
    _r(0x41, 0x48, 'flop13|fd_init|fd_reset', 'diskette last status and FDC result bytes: the floppy driver', None),
    _r(0x8B, 0x8B, 'flop13|fd_init', 'diskette last data rate (the driver)', None),
    _r(0x8F, 0x95, 'fd_init|flop13|fd_reset', 'diskette controller information, media state and current cylinder per drive (the driver)', None),
    _r(0x74, 0x77, 'int13|ata_.*|hd_.*', 'fixed disk last status / count: the INT 13h fixed-disk driver', None),
    _r(0x8C, 0x8E, 'int13|ata_.*|hd_.*', 'fixed disk controller status, error, interrupt flag: the INT 13h fixed-disk driver', None),
    _r(0x6C, 0x70, 'int08|int1a|rtc_ticks_init|rtc_get', 'timer tick count and rollover: the INT 08h handler, INT 1Ah set-clock, and POST loading the count from the RTC', None),
    _r(0x78, 0x7B, 'lpt_init', 'parallel port time-out counts set when ports are found; owner POST', 'post'),
    _r(0x7C, 0x7F, 'ser_init', 'serial port time-out counts set when ports are found; owner POST', 'post'),
    _r(0x17, 0x19, 'int09|mod_lr|kb_.*', 'keyboard shift flags 1/2 and the Alt+keypad accumulator: INT 09h', None),
    _r(0x1A, 0x3D, 'int09|kb_put|kb_next|kb_.*', 'keyboard buffer head, tail and ring: INT 09h stores, INT 16h removes', None),
    _r(0x71, 0x71, 'int09', 'Ctrl-Break flag (bit 7): INT 09h', None),
    _r(0x96, 0x97, 'int09|mod_lr|kb_.*|led_.*|tm_kick', 'keyboard status 3 (E0/E1 pending, right Ctrl/Alt, enhanced) and the LED / command-status byte: INT 09h and the LED/typematic machinery (M9e, F1)', None),
    _r(0x49, 0x66, 'vid_mode|vid_init|tty|f02|f05|f06|f07|f09|f0e|c1_.*', 'the BUILT-IN text driver (POST console, and INT 10h when no video ROM answers) keeps the standard video fields it draws with: mode, columns, page, cursor, CRTC port, mode register; with a video ROM present its own INT 10h replaces this code (C1 will make it complete). Owner video; stand-in documented in docs/M9d2.md and D18', None),
    _r(0x10, 0x11, 'vid_init', 'C1: the built-in mode set picks the MDA or the CGA from 40:10 bits 5-4 (the IBM rule), so vid_init sets those two bits for the adapter it found before the first mode set; cmos_apply/equip_fix rewrite the word later from the same facts. Only when no video ROM owns INT 10h', 'post'),
    _r(0x84, 0x84, 'vid_init', 'M17 B2-04 (5b7c173, under M17_NO_PRTSC): POST with the built-in video sets rows - 1 = 24 as the AT POST leaves it, so INT 05h prints 25 rows; with a video ROM present its own POST sets the byte instead', 'post'),
    _r(0x84, 0x84, 'vid_mode', 'rows - 1, the EGA/VGA field the same driver sets for its 25-row text modes', None),
]

RULES_CMOS = [
    _r(0x0E, 0x0E, 'cmos_commit', 'diagnostic status byte rewritten from the shadow', None),
    _r(0x10, 0x10, 'cmos_commit', 'drive types written back from Setup/the shadow', None),
    _r(0x12, 0x12, 'cmos_commit', 'fixed disk types written back', None),
    _r(0x14, 0x18, 'cmos_commit', 'equipment byte, base and extended memory size: recomputed at POST and written back', None),
    _r(0x2E, 0x2F, 'cmos_commit', 'checksum of 10h-2Dh recomputed on every commit', None),
    _r(0x30, 0x33, 'cmos_commit|ext_probe|mt_report', 'extended memory found (30h-31h; B1 shortens it after a RAM fault in extended memory), century, information flags', None),
    _r(0x38, 0x3F, 'cmos_commit', 'Atlas range 38h-3Fh (signature, boot order, POST flags, Num Lock, serial, option bits, checksum 3Eh/3Fh): the commit writes the whole image back', None),
    _r(0x11, 0x11, 'cmos_commit', 'reserved byte: the commit writes the shadow back, value UNCHANGED (a changed value would be unexplained)', None, unchanged_only=True),
    _r(0x13, 0x13, 'cmos_commit', 'reserved byte: written back unchanged', None, unchanged_only=True),
    _r(0x19, 0x2D, 'cmos_commit', 'reserved bytes: written back unchanged', None, unchanged_only=True),
    _r(0x34, 0x37, 'cmos_commit', 'reserved bytes: written back unchanged', None, unchanged_only=True),
    _r(0x0B, 0x0B, 'cmos_post|rtc_setdate|rtc_settime|rtc_write', 'RTC status register B (24-hour mode, BCD, no alarm interrupts) set by POST and by the clock services', None),
    _r(0x0A, 0x0A, 'rtc_settime|rtc_runa', 'RTC status register A (divider) touched by INT 1Ah AH=03h set time, and by rtc_runa (M19 F-RTC-2: POST, Setup save and AH=05h write 26h only when the divider is stopped)', None),
    _r(0x01, 0x01, 'alarm_rtc', 'alarm seconds: INT 1Ah AH=06h set alarm (v0.95)', 'services'),
    _r(0x03, 0x03, 'alarm_rtc', 'alarm minutes: INT 1Ah AH=06h set alarm (v0.95)', 'services'),
    _r(0x05, 0x05, 'alarm_rtc', 'alarm hours: INT 1Ah AH=06h set alarm (v0.95)', 'services'),
    _r(0x0B, 0x0B, 'alarm_1a', 'RTC status register B, the alarm interrupt bit: INT 1Ah AH=06h sets it and AH=07h clears it (v0.95)', 'services'),
    _r(0x00, 0x09, 'rtc_setdate|rtc_settime|rtc_write', 'RTC time and date registers: INT 1Ah AH=03h/05h and Setup\'s Standard page', None),
    _r(0x32, 0x32, 'rtc_setdate|rtc_write', 'century byte: INT 1Ah AH=05h set date', None),
    _r(0x0F, 0x0F, 'ext_probe|mt_pm|shut_dispatch', 'shutdown status byte: set before a CPU reset by the extended-memory probe, by the B1 RAM-test sessions and by the 87h/89h services, cleared by the resume', None),
]


# ---- M12 (D42): the interrupt vector table, 256 vectors at 0000:0000-03FF. Owners from the public IBM PC/AT technical-reference convention as summarised in
# docs/research/windows-1-to-3.11-bios-requirements.md section 11, docs/research/answers-video-2026-10-06 (Q1.10) and RBIL's conventional names; cited from those notes,
# not re-read from an IBM original (the same caveat as the BDA map above). Owners: BIOS (a handler Atlas installs), BIOS default (Atlas's IRET until a program hooks it),
# BIOS data (a pointer to a table, not code), video ROM / disk ROM (an option ROM installs it), DOS, user, BASIC, reserved.
_IVT = [
    (0x00, 0x01, 'CPU: divide error, single step', 'BIOS default'), (0x02, 0x02, 'NMI (parity / I/O channel check)', 'BIOS'),
    (0x03, 0x07, 'CPU: breakpoint, overflow, print screen / BOUND, invalid opcode, coprocessor not available', 'BIOS default'),
    (0x08, 0x0F, 'IRQ0-7 (timer, keyboard, cascade/IRQ9, COM2, COM1, LPT2, floppy, LPT1)', 'BIOS'),
    (0x10, 0x1A, 'BIOS services: video, equipment, memory, disk, serial, system, keyboard, printer, ROM BASIC / no boot, bootstrap, time of day', 'BIOS'),
    (0x1B, 0x1C, 'Ctrl-Break and timer-tick user hooks', 'BIOS default'),
    (0x1D, 0x1D, 'video parameter table pointer', 'BIOS data'), (0x1E, 0x1E, 'diskette parameter table pointer', 'BIOS data'),
    (0x1F, 0x1F, 'graphics characters 80h-FFh pointer', 'BIOS data'),
    (0x20, 0x3F, 'DOS', 'DOS'),
    (0x40, 0x40, 'relocated diskette INT 13h (a fixed-disk ROM moves the old INT 13h here)', 'disk ROM'),
    (0x41, 0x41, 'fixed disk 0 parameter table pointer', 'BIOS data'),
    (0x42, 0x42, 'relocated system INT 10h (an EGA/VGA ROM moves the old INT 10h here)', 'video ROM'),
    (0x43, 0x44, 'EGA/VGA graphics character table pointers', 'video ROM'),
    (0x45, 0x45, 'reserved', 'reserved'), (0x46, 0x46, 'fixed disk 1 parameter table pointer', 'BIOS data'),
    (0x47, 0x49, 'reserved', 'reserved'), (0x4A, 0x4A, 'RTC alarm user hook', 'BIOS default'),
    (0x4B, 0x5F, 'reserved (later: network, VDS, ...)', 'reserved'),
    (0x60, 0x67, 'user program interrupts (67h: EMS)', 'user'), (0x68, 0x6F, 'not used (6Dh: VGA BIOS internal)', 'reserved'),
    (0x70, 0x77, 'IRQ8-15 (RTC, IRQ9 redirect, reserved, reserved, mouse, coprocessor, fixed disk, reserved)', 'BIOS'),
    (0x78, 0x7F, 'not used', 'reserved'), (0x80, 0x85, 'reserved for BASIC', 'BASIC'), (0x86, 0xF0, 'used by the BASIC interpreter while it runs', 'BASIC'),
    (0xF1, 0xFF, 'reserved for user program interrupts', 'user'),
]


def IBM_IVT(v):
    for lo, hi, name, owner in _IVT:
        if lo <= v <= hi:
            return {'name': name, 'owner': owner}
    return {'name': '(not listed)', 'owner': 'unmapped'}


# What Atlas code may WRITE in 0000:0000-03FF (lo/hi are VECTOR numbers). Phases: 'early' = POST before ivt_settle (the IVT fill and POST's first stack, 0030:0100,
# whose slots are C0h-FFh), 'post' = POST after ivt_settle, 'services' / 'setup' as above. A write no rule covers is UNEXPLAINED: since M12 that includes every push of
# POST's stack into the IVT after ivt_settle (tests/test_m12_ivt.py drives BUG_IVT_NOMOVE through this gate).
RULES_IVT = [
    _r(0x00, 0xFF, 'entry', 'the IVT fill at POST 08 (every vector = the default handler, IRQs = dummy_irq), and before it the B3 RAM check (words 0000h, 0300h) and the base-memory probe of word 0', 'early'),
    _r(0x00, 0x00, 'base_probe', 'the same base-memory probe of word 0 on the M19_PACK boards, where the loop is a routine (src/core/basemem.asm); it puts the word back (tests/test_m12_ivt.py A1b)', 'early'),
    _r(0xC0, 0xFF, '.*', 'the first POST stack 0030:0100 is these 256 bytes (the IBM AT choice, Technical Reference: 0300h-03FFh = power-on/bootstrap stack; the only RAM B3 has proven). Unowned storage (D51): Atlas stops writing it at ivt_settle, before the option-ROM scan, and does not clean it up', 'early'),
    _r(0x00, 0xFF, 'ext_probe|probe_resume|shut_dispatch|chipset_init|kbc_.*', 'before the IVT fill: the extended-memory probe and its resume run on the early stack; the fill overwrites everything after them', 'early'),
    _r(0x1E, 0x1E, 'ivt_settle|fd_init', 'INT 1Eh: default installed before the option-ROM scan; fd_init picks drive A\'s table after it, only while the vector is still that default', None),
    _r(0x41, 0x41, 'ivt_settle', 'INT 41h -> the fixed-disk table in the private block, installed before the scan', None),
    _r(0x46, 0x46, 'ivt_settle', 'INT 46h -> a ROM table of zeros, installed before the scan', None),
    _r(0x00, 0x7F, 'install_vectors', 'the BIOS handlers of vec_table (svc.asm), installed before the scan', 'post'),
    _r(0x08, 0x08, 'scan_begin|scan_end', 'the option-ROM watchdog for the scan, and the real timer handler back afterwards (unless a ROM hooked INT 08h on top of it)', 'post'),
    _r(0x1D, 0x1D, 'ivt_settle', 'M18 IS-09 (D176): INT 1Dh -> the built-in video parameter table before the option-ROM scan, as the IBM AT POST sets it', 'early'),
    _r(0x1D, 0x1D, 'vid_init', 'C1: INT 1Dh -> the MDA/CGA parameter table, only when no video ROM took INT 10h (after the scan: see docs/M12-ivt.md, open question)', 'post'),
    _r(0x1F, 0x1F, 'vid_init', 'C1: INT 1Fh -> an empty upper-128 font, only when no video ROM took INT 10h (after the scan: open question)', 'post'),
    _r(0x60, 0x67, 'ivt_settle', 'M18 SV-18 (D173, the owner\'s AR-8): the user vectors 60h-67h become 0000:0000 before the option-ROM scan, as the IBM AT leaves them', 'early'),
    _r(0x80, 0xFF, 'ivt_settle', 'M18 SV-18 (D173): 80h-FFh (DOS, BASIC, applications) become 0000:0000 before the scan; it also clears the POST-stack residue in FEh-FFh', 'early'),
    _r(0x00, 0x00, 'a20_test', 'the A20 gate test complements word 0000:0000 (INT 00h offset) for one compare against FFFF:0010 and puts it back at once', None),
]
