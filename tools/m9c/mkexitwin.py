#!/usr/bin/env python
# SPDX-License-Identifier: MIT
r"""M9c: write EXITWIN.EXE, a minimal 16-bit Windows (NE) program of our own that calls USER.ExitWindows(0, 0) and then terminates.
Used so a keyboard-free test run can end Windows by itself and hand control back to DOS (the BIOS shutdown counters are read after that).
Own code, no vendor bytes.   python tools/m9c/mkexitwin.py OUT.EXE"""
import struct, sys

# ---- code segment: the usual task start (InitTask), then USER.ExitWindows(0, 0), then terminate
code = bytes([0x33, 0xED, 0x55, 0x9A, 0, 0, 0, 0, 0x6A, 0x00, 0x6A, 0x00, 0x6A, 0x00, 0x9A, 0, 0, 0, 0, 0xB8, 0x00, 0x4C, 0xCD, 0x21])   # xor bp,bp; push bp; call far KERNEL.InitTask; ExitWindows(0,0)
reloc_off = 15
SHIFT = 4
stub_code = bytes([0x0E, 0x1F, 0xBA, 0x0E, 0x00, 0xB4, 0x09, 0xCD, 0x21, 0xB8, 0x01, 0x4C, 0xCD, 0x21]) + b'This program requires Microsoft Windows.\r\n$'
mz = bytearray(0x80)
mz[0:2] = b'MZ'
total = 0x40 + len(stub_code)
struct.pack_into('<HH', mz, 2, total % 512, (total + 511) // 512)
struct.pack_into('<H', mz, 8, 4)                  # header paragraphs
struct.pack_into('<HH', mz, 0x0A, 0, 0xFFFF)      # min/max alloc
struct.pack_into('<HHHH', mz, 0x0E, 0, 0x100, 0, 0)   # ss, sp, checksum, ip
struct.pack_into('<HH', mz, 0x14, 0, 0)           # ip, cs  (code starts right after the 40h header)
struct.pack_into('<H', mz, 0x18, 0x40)            # relocation table offset
struct.pack_into('<I', mz, 0x3C, 0x80)            # e_lfanew
mz[0x40:0x40 + len(stub_code)] = stub_code
assert len(stub_code) < 0x40, len(stub_code)

NE = 0x80
seg_tab = NE + 0x40
res_tab = seg_tab + 16
resname = res_tab + 4                              # empty resource table: shift count word + end word
resname_b = bytes([5]) + b'EXITW' + struct.pack('<H', 0) + b'\x00'
modref = resname + len(resname_b)
modref_b = struct.pack('<HH', 1, 8)                # offsets of 'KERNEL' and 'USER' in the imported-names table
impnames = modref + len(modref_b)
impnames_b = b'\x00' + bytes([4]) + b'USER'
entry = impnames + len(impnames_b)
entry_b = bytes([1, 0xFF, 1, 0xCD, 0x3F, 1, 0, 0, 0])   # one movable entry (as TASKMAN.EXE has)
tables_end = entry + len(entry_b)
code_file = 0x200
data_file = 0x300
reloc_file = code_file + len(code)
reloc_b = struct.pack('<H', 2) + struct.pack('<BBHHH', 3, 1, 4, 1, 91) + struct.pack('<BBHHH', 3, 1, reloc_off, 2, 7)   # FAR pointer, import by ordinal, offset, module 1 (USER), ordinal 7 = ExitWindows
data_len = 0x10
hdr = bytearray(0x40)
hdr[0:2] = b'NE'
hdr[2], hdr[3] = 5, 0
struct.pack_into('<H', hdr, 4, entry - NE)         # entry table offset
struct.pack_into('<H', hdr, 6, len(entry_b))
struct.pack_into('<I', hdr, 8, 0)
struct.pack_into('<H', hdr, 0x0C, 0x0302)          # multiple instances (own data per instance), Windows API (as TASKMAN.EXE)
struct.pack_into('<H', hdr, 0x0E, 2)               # auto data segment = 2
struct.pack_into('<HH', hdr, 0x10, 0x200, 0xC00)   # heap, stack (as TASKMAN.EXE)
struct.pack_into('<HH', hdr, 0x14, 0, 1)           # IP, CS segment index
struct.pack_into('<HH', hdr, 0x18, 0, 2)           # SP = 0: the stack (size above) is appended to the data segment, SS = data segment
struct.pack_into('<HHH', hdr, 0x1C, 2, 2, 0)       # segments, module refs, non-resident name table size
struct.pack_into('<HHHH', hdr, 0x22, seg_tab - NE, res_tab - NE, resname - NE, modref - NE)
struct.pack_into('<H', hdr, 0x2A, impnames - NE)
struct.pack_into('<I', hdr, 0x2C, tables_end)      # non-resident name table (absolute, empty)
struct.pack_into('<HH', hdr, 0x30, 0, SHIFT)       # movable entries, alignment shift
struct.pack_into('<H', hdr, 0x34, 0)
hdr[0x36] = 2                                      # target OS: Windows
struct.pack_into('<H', hdr, 0x3E, 0x030A)
seg = struct.pack('<HHHH', code_file >> SHIFT, len(code), 0x1D50, len(code)) + struct.pack('<HHHH', data_file >> SHIFT, data_len, 0x0C51, 0x10)
img = bytearray(0x400)
img[0:0x80] = mz
img[NE:NE + 0x40] = hdr
img[seg_tab:seg_tab + 16] = seg
img[res_tab:res_tab + 4] = struct.pack('<HH', SHIFT, 0)
img[resname:resname + len(resname_b)] = resname_b
img[modref:modref + 4] = modref_b
img[impnames:impnames + len(impnames_b)] = impnames_b
img[entry:entry + len(entry_b)] = entry_b
img[code_file:code_file + len(code)] = code
img[reloc_file:reloc_file + len(reloc_b)] = reloc_b
assert reloc_file + len(reloc_b) <= data_file
open(sys.argv[1], 'wb').write(img)
print('wrote', sys.argv[1], len(img), 'bytes')
