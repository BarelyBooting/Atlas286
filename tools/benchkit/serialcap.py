# SPDX-License-Identifier: MIT
"""Bench serial capture for the PB686 COM1 POST mirror (our code).

  python tools/benchkit/serialcap.py COM6 OUTDIR [--arm-file PATH]

Listens at 9600 8N1 and appends everything to OUTDIR/serial-<port>.log, each line
prefixed with the PC's local time, plus a raw byte copy in serial-<port>.bin.
If --arm-file exists, it sends the 'ATLAS!' handshake every 50 ms until the
monitor prompt appears, runs READ-ONLY monitor commands, sends 'boot', and deletes
the arm file, so the break-in happens once. Nothing is sent while unarmed.
From 0.96 the released ROMs have no monitor (only a build with -DATLAS_MONITOR
answers): do not arm it on one, the handshake would be sent without end and DOS would read it.
"""
import os, sys, time, datetime, serial

HS = b'ATLAS!'
READONLY = ['help', 'regs', 'cmos', 'db 0:400 20', 'i 64']


def main():
    port, outdir = sys.argv[1], sys.argv[2]
    arm = sys.argv[sys.argv.index('--arm-file') + 1] if '--arm-file' in sys.argv else None
    os.makedirs(outdir, exist_ok=True)
    log = open(os.path.join(outdir, 'serial-%s.log' % port), 'a', buffering=1, encoding='ascii', errors='replace')
    raw = open(os.path.join(outdir, 'serial-%s.bin' % port), 'ab', buffering=0)
    s = serial.Serial(port, 9600, bytesize=8, parity='N', stopbits=1, timeout=0.05)
    stamp = lambda: datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3]
    log.write('\n==== capture start %s on %s, 9600 8N1, armed=%s\n' % (datetime.datetime.now().isoformat(timespec='seconds'), port, bool(arm and os.path.exists(arm))))
    line_start, recent, queue, last_hs = True, b'', None, 0.0

    def emit(data):
        nonlocal line_start
        raw.write(data)
        for ch in data.decode('ascii', errors='replace'):
            if line_start and ch not in '\r\n':
                log.write('[%s] ' % stamp())
                line_start = False
            if ch == '\n':
                log.write('\n')
                line_start = True
            elif ch != '\r':
                log.write(ch)

    while True:
        data = s.read(256)
        if data:
            emit(data)
            recent = (recent + data)[-200:]
        armed = arm and os.path.exists(arm)
        if armed and queue is None:
            if b'> ' in recent:                      # monitor prompt: run the read-only list
                queue = list(READONLY) + ['boot']   # recent still holds the prompt: the first command goes now
                log.write('\n==== monitor prompt seen; sending read-only commands\n')
            elif time.time() - last_hs > 0.05:
                s.write(HS)
                last_hs = time.time()
        if queue is not None and b'> ' in recent:
            cmd = queue.pop(0)
            recent = b''
            log.write('\n==== send: %s\n' % cmd)
            s.write(cmd.encode('ascii') + b'\r')
            if cmd == 'boot':
                queue = None
                try:
                    os.remove(arm)
                except OSError:
                    pass
                log.write('==== break-in test done; listening only\n')


if __name__ == '__main__':
    main()
