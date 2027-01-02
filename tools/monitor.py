#!/usr/bin/env python
# SPDX-License-Identifier: MIT
"""Atlas 286 serial monitor host tool (M7, D13). Needs pyserial. SENDS NOTHING unless you ask:
  monitor.py COM5                       listen only: print the POST mirror (9600 8N1 by default), send nothing
  monitor.py COM5 --enter               repeat the handshake 'ATLAS!' every 50 ms for 20 s (power on / reset the machine meanwhile),
                                        stop at the monitor banner, then drop to a line prompt (type monitor commands)
  monitor.py COM5 --enter -c "db 0:400 20" -c bda     run read-only commands, then 'boot'
  commands that change state (eb ew o ob ow cmos set load go reset) are refused unless --allow-write is given
  monitor.py COM5 --enter --allow-write --load prog.bin --at 0:8000 --go    load (checksum = -sum, one byte) then go
From 0.96 the released ROMs have no monitor: --enter and the commands need a build with ATLAS_NASM_DEFS=-DATLAS_MONITOR.
"""
import argparse, sys, time
import serial
WRITE = {'eb', 'ew', 'o', 'ob', 'ow', 'load', 'go', 'reset'}
HS = b'ATLAS!'

def is_write(line):
    t = line.split()
    return bool(t) and (t[0].lower() in WRITE or (t[0].lower() == 'cmos' and len(t) > 1 and t[1].lower() == 'set'))

def drain(s, until=b'> ', timeout=3.0):
    buf, end = b'', time.time() + timeout
    while time.time() < end:
        d = s.read(256)
        if d:
            buf += d
            sys.stdout.write(d.decode('latin1')); sys.stdout.flush()
            if buf.endswith(until):
                break
    return buf

def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('port'); a.add_argument('--baud', type=int, default=9600)
    a.add_argument('--enter', action='store_true'); a.add_argument('--seconds', type=float, default=20)
    a.add_argument('-c', '--cmd', action='append', default=[]); a.add_argument('--allow-write', action='store_true')
    a.add_argument('--load'); a.add_argument('--at'); a.add_argument('--go', action='store_true')
    a.add_argument('--no-boot', action='store_true', help='stay in the monitor after the commands (interactive prompt)')
    o = a.parse_args()
    s = serial.Serial(o.port, o.baud, timeout=0.05)
    if not o.enter:
        print('listening on', o.port, o.baud, '8N1 (send nothing); Ctrl-C to stop')
        try:
            while True:
                d = s.read(256)
                if d: sys.stdout.write(d.decode('latin1')); sys.stdout.flush()
        except KeyboardInterrupt:
            return
    cmds = list(o.cmd)
    data = None
    if o.load:
        data = open(o.load, 'rb').read()
        if not o.at: sys.exit('--load needs --at seg:off')
        cmds.append(f'load {o.at} {len(data):x}')
        if o.go: cmds.append(f'go {o.at}')
    bad = [c for c in cmds if is_write(c)]
    if bad and not o.allow_write:
        sys.exit('refusing state-changing commands without --allow-write: ' + '; '.join(bad))
    buf, end = b'', time.time() + o.seconds
    while time.time() < end and b'> ' not in buf:                  # handshake until the prompt appears
        s.write(HS); d = s.read(512); buf += d
        sys.stdout.write(d.decode('latin1')); sys.stdout.flush()
        time.sleep(0.05)
    if b'> ' not in buf:
        sys.exit('\nno monitor prompt (Monitor Off in Setup? wrong port/rate? window is ~1 s, 0.3 s with POST quick)')
    for c in cmds:
        s.write(c.encode() + b'\r')
        if c.startswith('load') and data is not None:
            drain(s, b'\r\n', 3)                                   # READY line
            s.write(data + bytes([(-sum(data)) & 255]))
        drain(s, timeout=8)
    if o.no_boot:
        print('\n[interactive: type commands; Ctrl-C to quit]')
        try:
            while True:
                s.write(input().encode() + b'\r'); drain(s)
        except (KeyboardInterrupt, EOFError):
            return
    s.write(b'boot\r'); drain(s, b'booting\r\n')

if __name__ == '__main__':
    main()
