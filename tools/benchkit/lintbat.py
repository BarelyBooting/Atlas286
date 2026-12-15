#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""lintbat: refuses the MS-DOS 6.22 batch / CONFIG.SYS / KEYFEED-script patterns that fail silently on the bench card (own code).

  python tools/benchkit/lintbat.py FILE...            lint (.BAT / .CMD = batch, .SYS = CONFIG.SYS, .KEY = KEYFEED script); exit 1 on any error
  python tools/benchkit/lintbat.py --selftest         every rule against its RED fixture (tools/benchkit/lintbat_fixtures.py) and the GOOD fixtures
  python tools/benchkit/lintbat.py --rules            list the rules

There was no checker before this one: the earlier card README (tools/benchkit/card/README.md, 2026-10-08) only listed three limits in prose
("no IF /I, no redirection characters in REM lines, ERRORLEVEL tests are >=, labels are 8 characters").  Those four are rules here (B010, B020, B014, B030/B031),
with more found by reading the COMMAND.COM 6.22 behaviour the card relies on.  A rule that was never driven RED is not a rule: --selftest drives every one.

Errors fail the build (mkcard.py stops).  Warnings are printed.  Rule ids are stable.
"""
import re, sys, pathlib

RULES = {
    'B001': ('error', 'byte outside printable ASCII (batch files must be plain ASCII; DOS reads them with the OEM code page)'),
    'B002': ('error', 'LF without CR (files must be CRLF; a bare LF ends the line differently in COMMAND.COM and in EDIT)'),
    'B003': ('error', 'CR without LF'),
    'B004': ('error', 'file does not end with CRLF'),
    'B005': ('error', 'line longer than 127 characters (COMMAND.COM 6.22 truncates or refuses)'),
    'B006': ('error', 'empty file'),
    'B010': ('error', 'IF /I does not exist in MS-DOS 6.22 (compare each case separately)'),
    'B012': ('error', '%ERRORLEVEL% is not expanded by COMMAND.COM 6.22 (use IF ERRORLEVEL n)'),
    'B013': ('error', 'IF ERRORLEVEL needs a plain number (ERRORLEVEL == n does not work; ERRORLEVEL tests are >=)'),
    'B014': ('error', 'consecutive IF ERRORLEVEL tests must descend (the test is ">=": an ascending sequence makes the later test unreachable)'),
    'B020': ('error', 'redirection character in a REM line (REM text > x creates a file, REM text | x runs a command)'),
    'B021': ('warn', ':: comment (a label with an odd name); use REM'),
    'B030': ('error', 'label longer than 8 characters (DOS compares only the first 8; make it 8 or fewer)'),
    'B031': ('error', 'two labels equal in their first 8 characters / duplicate label'),
    'B032': ('error', 'GOTO to a label that does not exist in the file'),
    'B033': ('error', 'GOTO :label / GOTO :EOF is not MS-DOS 6.22 (write GOTO LABEL; there is no :EOF)'),
    'B040': ('error', 'syntax that does not exist in MS-DOS 6.22 COMMAND.COM'),
    'B041': ('error', 'CALL :label is not supported (call another .BAT by full path)'),
    'B050': ('error', 'FOR variable in a batch file must be %%X, not %X'),
    'B051': ('error', '%10 and above do not exist (it is %1 followed by 0); use SHIFT'),
    'B060': ('error', 'unquoted variable or parameter in an IF comparison (empty value makes a syntax error); quote both sides'),
    'B090': ('error', 'IF ... FOR: COMMAND.COM 6.22 silently does not execute a FOR that is the command of an IF (measured in 86Box 2026-10-09, tools/bench/dosprobe86.py); use a plain FOR, or GOTO around it'),
    'B080': ('error', 'IF ... command > file: COMMAND.COM 6.22 sets up the redirection BEFORE it evaluates the IF, so the file is created or truncated even when the condition is false (use IF cond CALL helper.BAT, or GOTO)'),
    'B081': ('warn', 'IF ... command >> file also creates the file when the condition is false'),
    'B070': ('error', 'redirection to COM1/AUX/PRN: blocks when nothing is connected; use BK.COM (direct, bounded)'),
    'K001': ('error', 'KEYFEED script: line longer than 200 characters'),
    'K002': ('error', 'KEYFEED script: unknown keyword'),
    'K003': ('error', 'KEYFEED script: bad argument'),
    'K004': ('error', 'KEYFEED script: estimated compiled size over the 6144-byte limit'),
    'K006': ('error', 'KEYFEED script: KEY names a key that KEYFEED does not know (not a single character, not in the keytab of tools/keyfeed/keyfeed.asm, or an unknown modifier)'),
    'K005': ('warn', 'KEYFEED script: no END (the script never finishes, KFWAIT would time out)'),
    'S001': ('error', 'CONFIG.SYS line longer than 255 characters'),
}

UNSUP = [(r'(?i)^\s*@?\s*(SETLOCAL|ENDLOCAL|PUSHD|POPD|START|TIMEOUT|FINDSTR|ASSOC|WHERE|MKLINK)\b', 'command not in MS-DOS 6.22'),
         (r'(?i)\bFOR\s+/[A-Z]', 'FOR /F /L /D /R do not exist'), (r'(?i)\bSET\s+/[AP]\b', 'SET /A and SET /P do not exist'), (r'%~', '%~ parameter modifiers do not exist'),
         (r'%\*', '%* does not exist'), (r'(?i)\bIF\s+(NOT\s+)?DEFINED\b', 'IF DEFINED does not exist (compare "%VAR%"=="")'), (r'(?i)\bEXIT\s+/B\b', 'EXIT /B does not exist'),
         (r'(?i)\bIF\s+(NOT\s+)?/', 'IF switch does not exist'), (r'(?i)\bECHO\(', 'ECHO( is not valid'), (r'\|\|', '|| does not exist'), (r'&&', '&& does not exist'),
         (r'&', '& command separator does not exist'), (r'\^', '^ escape does not exist')]


def strip_quotes(s):
    return re.sub(r'"[^"]*"', '""', s)


def lint_batch(text, issues, add):
    lines = text.split('\r\n')
    if lines and lines[-1] == '':
        lines.pop()
    labels = {}
    gotos = []
    prev_el = None
    for i, raw in enumerate(lines, 1):
        ln = raw
        if len(ln) > 127:
            add(i, 'B005', '%d characters' % len(ln))
        st = ln.strip()
        if not st:
            prev_el = None
            continue
        body = st.lstrip('@ ').strip()
        if st.startswith('::'):
            add(i, 'B021', st[:30])
            continue
        if st.startswith(':'):
            name = st[1:].split()[0] if st[1:].split() else ''
            key = name[:8].upper()
            if len(name) > 8:
                add(i, 'B030', ':%s is %d characters' % (name, len(name)))
            if key in labels and labels[key][1] is not None:
                add(i, 'B031', ':%s (first 8 = %s) also at line %d as :%s' % (name, key, labels[key][0], labels[key][1]))
            labels.setdefault(key, (i, name))
            prev_el = None
            continue
        if re.match(r'(?i)^REM\b', body) or body.upper() == 'REM':
            if re.search(r'[<>|]', body[3:]):
                add(i, 'B020', body[:50])
            prev_el = None
            continue
        code = strip_quotes(body)
        if re.match(r'(?i)^IF\s+/I\b', code) or re.search(r'(?i)\bIF\s+/I\b', code):
            add(i, 'B010', body[:50])
        if re.search(r'%ERRORLEVEL%', code, re.I):
            add(i, 'B012', body[:50])
        m = re.match(r'(?i)^IF\s+(NOT\s+)?ERRORLEVEL\s*(\S*)', code)
        if m:
            arg = m.group(2)
            if not re.fullmatch(r'\d+', arg):
                add(i, 'B013', body[:50])
                prev_el = None
            elif not m.group(1):
                n = int(arg)
                if prev_el is not None and n >= prev_el:
                    add(i, 'B014', 'IF ERRORLEVEL %d after IF ERRORLEVEL %d' % (n, prev_el))
                prev_el = n
            else:
                prev_el = None
        else:
            prev_el = None
        for rx, msg in UNSUP:
            if re.search(rx, code):
                add(i, 'B040', msg + ': ' + body[:40])
        if re.search(r'(?i)\bCALL\s+:', code):
            add(i, 'B041', body[:40])
        if re.match(r'(?i)^FOR\s+%[A-Za-z]\b', code):
            add(i, 'B050', body[:40])
        if re.search(r'(?<![%\w])%[1-9]\d', code):
            add(i, 'B051', body[:40])
        cm = re.match(r'(?i)^IF\s+(?:NOT\s+)?(\S+?)==(\S*)', body)
        if cm and (('%' in cm.group(1) and not cm.group(1).startswith('"')) or ('%' in cm.group(2) and not cm.group(2).startswith('"'))):
            add(i, 'B060', body[:50])
        if re.search(r'(?i)>>?\s*(COM[1-4]|AUX|PRN|LPT[1-3])\b(?!\.)', code):
            add(i, 'B070', body[:50])
        if re.match(r'(?i)^IF\s.*\s+FOR\s+%', code):
            add(i, 'B090', body[:60])
        if re.match(r'(?i)^IF\b', code):
            rest = code.replace('>>', '  ')
            for rm in re.finditer(r'>\s*(\S*)', rest):
                if rm.group(1).upper() not in ('NUL', 'CON', 'PRN', 'NUL:'):
                    add(i, 'B080', body[:60]); break
            if '>>' in code:
                add(i, 'B081', body[:60])
        for gm in re.finditer(r'(?i)\bGOTO\s+(\S+)', code):
            tgt = gm.group(1)
            if tgt.startswith(':'):
                add(i, 'B033', body[:40])
                continue
            tgt = re.split(r'[<>|]', tgt)[0]
            gotos.append((i, tgt))
    for i, tgt in gotos:
        if tgt[:8].upper() not in labels:
            add(i, 'B032', 'GOTO %s' % tgt)


def keyfeed_names():
    """M14 (G9): the key names KEYFEED understands, read from its own keytab (never typed here).  A tree without the source cannot validate KEY lines: that raises, it does not pass."""
    src = pathlib.Path(__file__).resolve().parents[2] / 'tools' / 'keyfeed' / 'keyfeed.asm'
    if not src.is_file():
        raise FileNotFoundError('lintbat cannot validate KEY names: %s not found' % src)
    t = src.read_text(errors='replace')
    tab = t[re.search(r'^keytab:', t, re.M).start():]
    tab = tab[:re.search(r'^\s*db\s+0\s*$', tab, re.M).start()]
    names = {m.group(1).upper() for m in re.finditer(r"^\s*db\s+'([A-Za-z0-9]+)',0,", tab, re.M)}
    if not names:
        raise ValueError('lintbat: no key names found in the keytab of %s' % src)
    return names


def key_ok(arg, names):
    a = arg.strip()
    if len(a) == 1:
        return True
    parts = a.split('+')
    return all(p.upper() in ('ALT', 'CTRL', 'SHIFT') for p in parts[:-1]) and (len(parts[-1]) == 1 or parts[-1].upper() in names)


def lint_key(text, issues, add):
    est = 0
    has_end = False
    mode_hw = False
    for i, ln in enumerate(text.split('\r\n'), 1):
        if len(ln) > 200:
            add(i, 'K001', '%d characters' % len(ln))
        s = ln.strip()
        if not s or s[0] in ';#' or s.upper().startswith('REM'):
            continue
        w = s.split(None, 1)
        kw = w[0].upper()
        arg = w[1] if len(w) > 1 else ''
        if kw not in ('TEXT', 'KEY', 'WAIT', 'TIMEOUT', 'WAITSCREEN', 'LOG', 'LOGSTATE', 'DUMP', 'MODE', 'REBOOT', 'END'):
            add(i, 'K002', kw)
            continue
        if kw in ('WAIT', 'TIMEOUT') and not re.fullmatch(r'\d+', arg.strip()):
            add(i, 'K003', s[:40])
        if kw in ('TEXT', 'KEY', 'WAITSCREEN') and not arg.strip():
            add(i, 'K003', s[:40])
        if kw == 'KEY' and arg.strip() and not key_ok(arg, keyfeed_names()):
            add(i, 'K006', s[:40])
        if kw == 'MODE':
            if arg.strip().upper() not in ('BUF', 'HW'):
                add(i, 'K003', s[:40])
            mode_hw = arg.strip().upper() == 'HW'
        if kw == 'TEXT':
            est += len(arg) * 4
        elif kw == 'KEY':
            est += 4 * (1 + arg.count('+') * 2)
        else:
            est += 4
        if kw == 'END':
            has_end = True
    if est > 6144:
        add(0, 'K004', 'estimated %d bytes (4 per key, pessimistic; the README gives 4 BUF / 3 HW)' % est)
    if not has_end:
        add(0, 'K005', 'no END line')


def lint_bytes(data, name='<bytes>', kind=None):
    """Returns a list of {'line','rule','severity','msg','file'}.  kind: bat | key | sys (default from the file extension)."""
    issues = []

    def add(line, rule, msg=''):
        issues.append({'file': name, 'line': line, 'rule': rule, 'severity': RULES[rule][0], 'msg': (RULES[rule][1] + (' [' + msg + ']' if msg else ''))})

    if kind is None:
        ext = pathlib.Path(name).suffix.upper()
        kind = {'.BAT': 'bat', '.CMD': 'bat', '.SYS': 'sys', '.KEY': 'key'}.get(ext, 'bat')
    if not data:
        add(0, 'B006')
        return issues
    for i, b in enumerate(data):
        if b > 126 or (b < 32 and b not in (9, 10, 13)):
            if not (b == 26 and i == len(data) - 1):
                add(data[:i].count(b'\n') + 1, 'B001', 'byte 0x%02X at offset %d' % (b, i))
                break
    t = data.decode('latin1')
    if re.search(r'(?<!\r)\n', t):
        add(t[:re.search(r'(?<!\r)\n', t).start()].count('\n') + 1, 'B002')
    if re.search(r'\r(?!\n)', t):
        add(t[:re.search(r'\r(?!\n)', t).start()].count('\n') + 1, 'B003')
    if not t.endswith('\r\n'):
        add(t.count('\n') + 1, 'B004')
    if kind == 'bat':
        lint_batch(t, issues, add)
    elif kind == 'key':
        lint_key(t, issues, add)
    elif kind == 'sys':
        for i, ln in enumerate(t.split('\r\n'), 1):
            if len(ln) > 255:
                add(i, 'S001')
    return issues


WARN_OK = ('B021', 'B081', 'K005')      # the only rules allowed to be warnings (pinned: the selftest fails when another rule is downgraded)


def selftest():
    import lintbat_fixtures as F
    bad = 0
    n = 0
    for rule, name, data in F.RED:
        n += 1
        got = {x['rule'] for x in lint_bytes(data, name, None)}
        if rule not in got:
            print('SELFTEST FAIL: %s did not flag %s (got %s)' % (name, rule, sorted(got))); bad += 1
    for name, data in F.GOOD:
        n += 1
        errs = [x for x in lint_bytes(data, name, None) if x['severity'] == 'error']
        if errs:
            print('SELFTEST FAIL: good fixture %s flagged: %s' % (name, [(e['rule'], e['line']) for e in errs])); bad += 1
    for r, (sev, _) in sorted(RULES.items()):      # M14 (G9): the gates refuse on 'error' only, so a downgrade to 'warn' must not pass unnoticed; only these rules are meant to be warnings
        if sev != 'error' and r not in WARN_OK:
            print('SELFTEST FAIL: rule %s has severity %r, the pinned warnings are %s' % (r, sev, sorted(WARN_OK))); bad += 1
    covered = {r for r, _, _ in F.RED}
    missing = sorted(set(RULES) - covered)
    if missing:
        print('SELFTEST FAIL: rules with no RED fixture: %s' % missing); bad += 1
    print('lintbat selftest: %d fixtures, %d rules, %s' % (n, len(RULES), 'FAIL (%d)' % bad if bad else 'all RED cases refused, all GOOD cases accepted'))
    return 1 if bad else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if '--rules' in argv:
        for k, (sev, msg) in sorted(RULES.items()):
            print('%s %-5s %s' % (k, sev, msg))
        return 0
    if '--selftest' in argv:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        return selftest()
    files = [a for a in argv if not a.startswith('--')]
    if not files:
        print(__doc__); return 2
    rc = 0
    for f in files:
        for x in lint_bytes(pathlib.Path(f).read_bytes(), f):
            print('%s:%d: %s %s %s' % (x['file'], x['line'], x['severity'], x['rule'], x['msg']))
            if x['severity'] == 'error':
                rc = 1
    return rc


if __name__ == '__main__':
    sys.exit(main())
