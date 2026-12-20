# SPDX-License-Identifier: MIT
"""SAFEHW SH-2 / SH-4 engine (M15, D88): a NASM-source scanner for sensitive port writes.  Tests and records only: reads src/ and boards/, writes nothing there.
It follows what the assembler follows: the %include tree of a board file, %define / %assign / equ constants, %ifdef / %ifndef / %elifdef / %else (so a build's switches decide which
code exists), and macros (a macro's OUT is attributed to the routine that INVOKES it).  Every `out` is classified: the port (immediate, or the DX load found by a backward walk through
the straight-line code, following inc/dec/add/sub dx and equ names), the byte written (the AL load found the same way), and the enclosing routine (nearest preceding global label).
Anything the walk cannot resolve is reported as UNRESOLVED, never silently dropped (absence is not a pass).
Usage: python tools/safehw_scan.py boards/<name> [-D NAME ...] [--root DIR]   -> prints one line per sensitive emitter"""
import re, sys, pathlib

SENS_PORTS = {0x1F7: 'ata_cmd', 0x177: 'ata_cmd2', 0x3F5: 'fdc_data', 0x70: 'cmos_idx', 0x71: 'cmos_data', 0x64: 'kbc_cmd', 0x60: 'kbc_data'}

PREFIXES = ('rep', 'repe', 'repne', 'repz', 'repnz', 'lock')


class Ins:
    __slots__ = ('file', 'no', 'text', 'mn', 'ops', 'routine', 'local', 'via', 'kind', 'refs', 'deffile')

    def __init__(s, file, no, text, routine, local, via=None, kind='ins', deffile=None):
        s.file, s.no, s.text, s.routine, s.local, s.via, s.kind = file, no, text, routine, local, via, kind
        s.deffile = deffile or file         # M16 K0a: the file the text is IN (a macro body: where the macro is defined; `file` stays the invoking file, as tests rely on)
        s.mn, s.ops, s.refs = '', [], set()
        if kind == 'ins':
            parts = text.strip().split(None, 1)
            while parts and parts[0].lower() in PREFIXES and len(parts) > 1:
                parts = parts[1].split(None, 1)
            if parts:
                s.mn = parts[0].lower()
                s.ops = [o.strip() for o in parts[1].split(',')] if len(parts) > 1 else []

    def where(s):
        return '%s:%d' % (s.file, s.no)


def strip_comment(l):
    out, q = [], None
    for ch in l:
        if q:
            out.append(ch)
            if ch == q:
                q = None
        elif ch in '"\'':
            q = ch
            out.append(ch)
        elif ch == ';':
            break
        else:
            out.append(ch)
    return ''.join(out).rstrip()


LABEL_RE = re.compile(r'^\s*(\.?[A-Za-z_][\w$#@~?.]*)\s*:(?!:)\s*(.*)$')
EQU_RE = re.compile(r'^\s*([A-Za-z_][\w.]*)\s+equ\s+(.+)$', re.I)

# mnemonics that leave AL / DX unknown without naming it as the first operand
CLOBBER_ANY = {'mul', 'imul', 'div', 'idiv', 'cwd', 'cbw', 'aam', 'aad', 'lodsb', 'lodsw', 'xlat', 'xlatb', 'daa', 'das', 'aaa', 'aas', 'sahf', 'popa', 'insb', 'insw'}
CLOBBER_DX = {'mul', 'imul', 'div', 'idiv', 'cwd', 'popa', 'insw'}


class Scan:
    def __init__(self, root, board, defs=(), ignore_defines=()):
        self.ignore_defines = set(ignore_defines)      # %define of these names is skipped (used to ask: what does this board contain without its profile switches?)
        self.root = pathlib.Path(root)
        self.board = board
        self.defs = {d: '1' for d in defs}
        self.alias_sites = []       # (file, line, kind 'define'|'equ', name, value) for every ACTIVE %define / %xdefine / equ: references() reads them
        self.equ = {}
        self.macros = {}
        self.ins = []
        self.routine, self.local = '<top>', ''
        self.files = []
        self.errors = []
        self.depth = 0
        self.unknown_depth = 0
        self.unknown_seen = []
        self.include(board)

    # ---- value evaluation (constants, equ names, %define'd values)
    def val(self, expr, depth=0):
        e = expr.strip()
        if not e or depth > 12:
            return None
        e = re.sub(r"'(.)'", lambda m: str(ord(m.group(1))), e)
        e = re.sub(r'\b0[xX]([0-9A-Fa-f]+)\b', lambda m: str(int(m.group(1), 16)), e)
        e = re.sub(r'\b([0-9][0-9A-Fa-f]*)[hH]\b', lambda m: str(int(m.group(1), 16)), e)
        e = re.sub(r'\b0[bB]([01]+)\b', lambda m: str(int(m.group(1), 2)), e)
        bad = []

        def rep(m):
            n = m.group(0)
            if n in self.equ:
                v = self.val(self.equ[n], depth + 1)
                if v is None:
                    bad.append(n)
                    return '0'
                return '(%d)' % v
            if n in self.defs and self.defs[n].strip():
                v = self.val(self.defs[n], depth + 1)
                if v is None:
                    bad.append(n)
                    return '0'
                return '(%d)' % v
            bad.append(n)
            return '0'
        e2 = re.sub(r'\b[A-Za-z_]\w*\b', rep, e)
        if bad:
            return None
        if not re.fullmatch(r'[0-9()+\-*|&^<>~ ]+', e2):
            return None
        try:
            return int(eval(e2, {'__builtins__': {}}, {}))
        except Exception:
            return None

    def cond(self, kind, rest):
        """-> True / False / None (cannot tell: both branches are kept, an over-approximation)"""
        rest = rest.strip()
        if kind in ('ifdef', 'elifdef'):
            return rest.split()[0] in self.defs
        if kind in ('ifndef', 'elifndef'):
            return rest.split()[0] not in self.defs
        v = self.val(rest)
        return None if v is None else bool(v)

    # ---- the preprocessor
    def include(self, rel):
        rel = rel.replace('\\', '/')
        p = self.root / rel
        if not p.is_file():
            self.errors.append('include not found: %s' % rel)
            return
        self.files.append(rel)
        lines = p.read_text(errors='replace').splitlines()
        self.run_lines(rel, [(i + 1, l) for i, l in enumerate(lines)], via=None, params=None)

    def run_lines(self, fname, numbered, via, params, deffile=None):
        deffile = deffile or fname
        stack = []          # each: [parent_active, branch_taken_already, this_branch_active]

        def active():
            return all(s[2] for s in stack)
        in_macro = None
        for no, raw in numbered:
            line = strip_comment(raw)
            if params is not None:
                line = self.subst(line, params)
            m = re.match(r'^\s*%(\w+)\b\s*(.*)$', line)
            d = m.group(1).lower() if m else None
            rest = m.group(2) if m else ''
            if in_macro is not None:
                if d == 'endmacro':
                    self.macros[in_macro[0]] = (in_macro[1], in_macro[2], in_macro[3])
                    in_macro = None
                else:
                    in_macro[2].append((no, raw))
                continue
            if d in ('ifdef', 'ifndef', 'if'):
                if not active():
                    stack.append([False, True, False, False])
                    continue
                c = self.cond(d, rest)
                stack.append([True, True if c is None else bool(c), True if c is None else bool(c), c is None])
                continue
            if d in ('elifdef', 'elifndef', 'elif'):
                s = stack[-1]
                if not s[0]:
                    continue
                if s[1]:
                    s[2] = False
                    continue
                c = self.cond(d, rest)
                s[2] = True if c is None else bool(c)
                s[3] = s[3] or c is None
                s[1] = s[2]
                continue
            if d == 'else':
                s = stack[-1]
                if s[0]:
                    s[2] = not s[1]
                    s[1] = True
                continue
            if d == 'endif':
                stack.pop()
                continue
            if not active():
                continue
            if d == 'macro':
                toks = rest.split()
                in_macro = (toks[0], toks[1] if len(toks) > 1 else '0', [], deffile)
                continue
            if d in ('define', 'xdefine'):
                mm = re.match(r'(\w+)(?:\(.*?\))?\s*(.*)$', rest)
                if mm and mm.group(1) not in self.ignore_defines:
                    self.defs[mm.group(1)] = mm.group(2).strip()
                    self.alias_sites.append((fname, no, 'define', mm.group(1), mm.group(2).strip()))
                continue
            if d == 'undef':
                self.defs.pop(rest.split()[0], None)
                continue
            if d == 'assign':
                mm = re.match(r'(\w+)\s+(.*)$', rest)
                if mm:
                    v = self.val(mm.group(2))
                    self.defs[mm.group(1)] = str(v if v is not None else mm.group(2))
                continue
            if d == 'include':
                arg = rest.strip()
                path = arg[1:-1] if arg[:1] in '"\'' else self.defs.get(arg, '').strip('"\'')
                if path:
                    self.include(path)
                continue
            if d == 'error' and not any(t[3] for t in stack):
                self.errors.append('%%error reachable at %s:%d' % (fname, no))
                continue
            if d:
                continue                       # %rep / %endrep / %endmacro stray: the body is scanned once
            lm = LABEL_RE.match(line)
            if lm:
                name = lm.group(1)
                if name.startswith('.'):
                    self.local = name
                else:
                    self.routine, self.local = name, ''
                self.ins.append(Ins(fname, no, name + ':', self.routine, self.local, via, 'label', deffile))
                line = lm.group(2)
            if not line.strip():
                continue
            e = EQU_RE.match(line)
            if e:
                self.equ[e.group(1)] = e.group(2).strip()
                self.alias_sites.append((fname, no, 'equ', e.group(1), e.group(2).strip()))
                continue
            tok = line.split(None, 1)
            head = tok[0]
            if head in self.macros and self.depth < 6:
                nargs = [a.strip() for a in tok[1].split(',')] if len(tok) > 1 else []
                self.depth += 1
                self.run_lines(fname, list(self.macros[head][1]), via=via or '%s:%d' % (fname, no), params=nargs, deffile=self.macros[head][2])
                self.depth -= 1
                continue
            x = Ins(fname, no, line, self.routine, self.local, via, deffile=deffile)
            if x.mn in ('call', 'jmp') and len(x.ops) == 1 and re.fullmatch(r'[A-Za-z_]\w*', self.defs.get(x.ops[0], '').strip()):
                x.ops = [self.defs[x.ops[0]].strip()]           # a call through a %define alias (M15 FDSTATE `call FD_OB`): the routine the alias names at THIS line
            x.refs = self.expand_names(' '.join(x.ops))          # M15 tools10 (F-3): every symbol name the operands mention, %define aliases expanded as of THIS line
            self.ins.append(x)

    NAME_RE = re.compile(r'(?<![\w.$@])[A-Za-z_][\w.]*')

    def expand_names(self, text, depth=0):
        """the identifier tokens of `text`, each also expanded through the %define and equ tables (an alias names what it stands for), to depth 8"""
        out = set()
        for t in self.NAME_RE.findall(re.sub(r"'[^']*'|\"[^\"]*\"", ' ', text)):
            out.add(t)
            if depth < 8:
                for tab in (self.defs, self.equ):
                    if t in tab and tab[t].strip() and tab[t].strip() != t:
                        out |= self.expand_names(tab[t], depth + 1)
        return out

    def references(self, name):
        """M15 tools10 (SAFEHW F-3): every live way `name` (a routine kept in the ROM as dead code) could be reached, from the source the assembler sees for this board:
          ins       any assembled line outside `name`'s own body whose operands name it or one of its locals (`name.x`), directly or through a %define / equ alias:
                    call, jmp, jcc (tail jumps too), `mov reg, name`, `push name`, `dw name` (a vector, dispatch or jump table entry), `lea`, `[name]`, ...
          alias     an active %define / %xdefine / equ whose value names it (an alias is a reference waiting for a use)
          fall      the instruction stream before its label does not end in ret / retf / iret / jmp: the previous routine falls into it
          label     the routine is not there at all (an empty population is a refusal, never a pass): one record with kind 'missing'
        -> list of dict(kind, file, line, routine, text)."""
        self._index()
        def hit(names): return any(n == name or n.startswith(name + '.') for n in names)
        res = []
        if name not in self.label_at:
            return [dict(kind='missing', file=None, line=None, routine=None, text='no label %s in this build' % name)]
        for x in self.ins:
            if x.kind == 'ins' and x.routine != name and hit(x.refs):
                res.append(dict(kind='ins', file=x.file, line=x.no, routine=x.routine, text=x.text.strip()))
        for f, no, k, n, v in self.alias_sites:
            if n != name and hit(self.expand_names(v)):
                res.append(dict(kind='alias', file=f, line=no, routine=None, text='%s %s %s' % (k, n, v)))
        li = self.label_at[name]
        prev = next((self.ins[j] for j in range(li - 1, -1, -1) if self.ins[j].kind == 'ins'), None)
        if prev is not None and prev.mn not in ('ret', 'retf', 'iret', 'jmp'):
            res.append(dict(kind='fall', file=prev.file, line=prev.no, routine=prev.routine, text='falls through into %s: %s' % (name, prev.text.strip())))
        return res

    @staticmethod
    def subst(line, params):
        line = line.replace('%0', str(len(params)))
        for k in range(len(params), 0, -1):
            line = line.replace('%%%d' % k, params[k - 1])
        return re.sub(r'%%(\w+)', r'..@\1', line)

    def imm(self, op):
        op = re.sub(r'^(byte|word)\s+', '', op.strip(), flags=re.I)
        return self.val(op)

    # ---- backward walk: straight-line code, and across labels by following every jump to the label (all paths must agree)
    JUMPS = ('jmp', 'jcxz', 'loop', 'loope', 'loopne', 'loopz', 'loopnz')

    def _index(self):
        if getattr(self, '_idx_done', False):
            return
        self._idx_done = True
        self.label_at = {}          # full name -> index of the label record
        self.jumps_to = {}          # full name -> [index of jump]
        for i, x in enumerate(self.ins):
            if x.kind == 'label':
                nm = x.text[:-1]
                self.label_at[(x.routine + nm) if nm.startswith('.') else nm] = i
        for i, x in enumerate(self.ins):
            if x.kind == 'ins' and (x.mn in self.JUMPS or (x.mn.startswith('j') and len(x.mn) <= 4)) and x.ops:
                t = x.ops[0].split()[-1]
                full = (x.routine + t) if t.startswith('.') else t
                self.jumps_to.setdefault(full, []).append(i)

    def dx_safe(self, name, _stack=()):
        """True when the global routine `name` provably leaves DX alone: it writes DX only between a `push dx` and the matching `pop dx`, uses no mul/div/cwd/popa/in dx,
        and every call it makes is itself dx_safe (so `mov dx, X / call settle / out dx, al` keeps DX = X).  Conservative: anything unusual is False."""
        self._index()
        cache = self.__dict__.setdefault('_dxs', {})
        if name in cache:
            return cache[name]
        if name in _stack or '.' in name or name not in self.label_at:
            return False
        body = [x for x in self.ins if x.routine == name]
        ok, held = True, 0
        for x in body:
            if x.kind != 'ins':
                continue
            mn, ops = x.mn, x.ops
            dst = ops[0].lower() if ops else ''
            if mn == 'push' and dst == 'dx':
                held += 1
                continue
            if mn == 'pop' and dst == 'dx':
                held -= 1
                continue
            if mn in CLOBBER_DX or mn == 'xchg' and any(o.lower() in ('dx', 'dl', 'dh') for o in ops):
                if held <= 0:
                    ok = False
                continue
            if mn == 'call':
                if not ops or not self.dx_safe(ops[0], _stack + (name,)):
                    if held <= 0:
                        ok = False
                continue
            if mn in ('cmp', 'test', 'push', 'out', 'jmp') or (mn.startswith('j')) or mn.startswith('loop'):
                continue
            if dst in ('dx', 'dl', 'dh') and held <= 0:
                ok = False
        # M18 FD-13 (2026-10-27): a routine that does not end in ret / retf / iret / jmp runs on into the next routine, which must be DX-safe too.
        # Until then a routine with no instruction of its own (a label straight before another label) was DX-safe whatever it fell into.
        own = [x for x in body if x.kind == 'ins']
        if ok and (not own or own[-1].mn not in ('ret', 'retf', 'iret', 'jmp')):
            nx = self._next_routine(name)
            ok = nx is not None and self.dx_safe(nx, _stack + (name,))
        cache[name] = ok and held == 0
        return cache[name]

    # M18 FD-13 (2026-10-27): the ATA task-file ports of either IDE channel. A CHANNEL PORT HELPER is a global routine whose instructions are exactly
    # `mov dx, P` (P a PRIMARY task-file port: 1F0h-1F7h or 3F6h) and then a jmp to, or a fall into, a CHANNEL TAIL (a routine with no instruction of its
    # own falls into the next one). A channel tail changes DX in one way only, `xor dl, 0x80` (P -> its secondary twin 170h-177h / 376h, chosen at run
    # time), and otherwise holds only pushf / popf, push, pop ds, test / cmp, jz / jnz to its own local labels and a final ret. `call helper` loads
    # DX = P or P ^ 80h; the walk names P (the ledger's ATA command class holds 1F7h and 177h alike). Any other shape: not a helper, the call stays unresolved.
    CHAN_PORTS = set(range(0x1F0, 0x1F8)) | {0x3F6}

    def _routines(self):
        if not hasattr(self, '_rseq'):
            self._rseq, self._rbody = [], {}
            for x in self.ins:
                if x.kind == 'label' and not x.text.startswith('.') and x.routine not in self._rbody:
                    self._rseq.append(x.routine)
                    self._rbody[x.routine] = []
                elif x.kind == 'ins' and x.routine in self._rbody:
                    self._rbody[x.routine].append(x)
        return self._rseq, self._rbody

    def _next_routine(self, name):
        seq, _ = self._routines()
        i = seq.index(name) if name in seq else -1
        return seq[i + 1] if 0 <= i < len(seq) - 1 else None

    def chan_tail(self, name):
        _, body = self._routines()
        b = body.get(name)
        if not b or b[-1].mn != 'ret':
            return False
        xors = 0
        for x in b[:-1]:
            mn, ops = x.mn, [o.lower() for o in x.ops]
            if mn == 'xor' and ops[:1] == ['dl'] and len(ops) == 2 and self.imm(ops[1]) == 0x80:
                xors += 1
            elif mn == 'call' and ops and self.dx_safe(x.ops[0]):      # M19 (2026-11-06): a call that provably leaves DX alone (the ibm5170's PV is `call priv_ds`)
                continue
            elif mn in ('pushf', 'popf', 'push', 'test', 'cmp') or (mn == 'pop' and ops == ['ds']) or (mn in ('jz', 'jnz', 'je', 'jne') and ops and ops[0].split()[-1].startswith('.')):
                continue
            else:
                return False
        return xors == 1

    def chan_port(self, name):
        """the primary port P a channel port helper `name` loads (see above), or None"""
        _, body = self._routines()
        n, hops = name, 0
        while n in body and not body[n] and hops < 4:
            n, hops = self._next_routine(n), hops + 1
        b = body.get(n)
        if not b or len(b) > 2 or b[0].mn != 'mov' or len(b[0].ops) != 2 or b[0].ops[0].lower() != 'dx':
            return None
        v = self.imm(b[0].ops[1])
        if v not in self.CHAN_PORTS:
            return None
        if len(b) == 2:
            j = b[1]
            return v if j.mn == 'jmp' and j.ops and self.chan_tail(j.ops[0].split()[-1]) else None
        nx = self._next_routine(n)
        return v if nx and self.chan_tail(nx) else None

    def back_reg(self, idx, reg, stack=False):
        """Value of DX ('dx') or AL ('al') just before self.ins[idx].  -> (kind, value, ins); kind is 'imm' or 'unres:<why>'
        stack=True (B2-18, added 2026-10-25): a `pop ax` (or `pop dx`) is followed back to its matching push in straight-line code (_match_push); when that push is of
        the same register the walk goes on from before the push, so `push ax / ... / pop ax / call fd_out` (FPS-1's fps_step) resolves to the AL before the push.
        Default False: every caller that does not ask keeps the old answer (a pop is unresolved)."""
        self._index()
        r = self._walk(idx - 1, reg, 0, set(), 0, stack)
        return r

    def _match_push(self, j):
        """index of the push that the pop at self.ins[j] takes back, found by walking back in straight-line code (calls and ints are taken as stack-balanced).
        None when the walk meets a label, a ret/jmp, an sp write, pusha/popa or the start: anything that is not one plain straight-line path."""
        depth = 0
        k = j - 1
        while k >= 0:
            x = self.ins[k]
            if x.kind == 'label':
                return None
            if x.kind == 'ins':
                mn = x.mn
                dst = x.ops[0].lower() if x.ops else ''
                if mn in ('ret', 'retf', 'iret', 'jmp', 'pusha', 'popa', 'enter', 'leave') or dst == 'sp':
                    return None
                if mn in ('push', 'pushf'):
                    if depth == 0:
                        return k
                    depth -= 1
                elif mn in ('pop', 'popf'):
                    depth += 1
            k -= 1
        return None

    def _walk(self, j, reg, delta, visited, depth, stack=False):
        fam = ('dx', 'dl', 'dh') if reg == 'dx' else ('ax', 'al', 'ah')
        while j >= 0:
            x = self.ins[j]
            here = j
            j -= 1
            if x.kind == 'label':
                if depth >= 8 or here in visited:
                    return ('cycle', None, x) if here in visited else ('unres:depth ' + x.text, None, x)
                visited = visited | {here}
                nm = x.text[:-1]
                full = (x.routine + nm) if nm.startswith('.') else nm
                preds = []
                prev = self.ins[here - 1] if here > 0 else None
                if prev is not None and not (prev.kind == 'ins' and prev.mn in ('ret', 'retf', 'iret', 'jmp')):
                    preds.append(('fall', here - 1))
                for ji in self.jumps_to.get(full, []):
                    preds.append(('jump', ji - 1))
                if not preds or len(preds) > 14:
                    return ('unres:entry ' + x.text, None, x)
                outs = []
                for kind, pj in preds:
                    outs.append(self._walk(pj, reg, delta, visited, depth + 1, stack))
                real = [o for o in outs if o[0] != 'cycle']
                if not real:
                    return ('unres:cycle ' + x.text, None, x)
                bad = [o for o in real if o[0] != 'imm']
                if bad:
                    return bad[0]
                vals = {o[1] for o in real}
                if len(vals) != 1:
                    return ('unres:paths disagree at ' + x.text, None, x)
                return real[0]
            mn, ops = x.mn, x.ops
            if mn == 'jmp' and ops and re.match(r'^(short\s+)?\$\+\d+$', ops[0]):
                continue                                   # the I/O delay jump: falls through
            if mn == 'call' and reg == 'dx' and ops:
                v = self.chan_port(ops[0])             # M18 FD-13: a channel port helper loads DX = its primary port (or the secondary twin)
                if v is not None:
                    return ('imm', (v + delta) & 0xFFFF, x)
            if mn == 'call' and reg == 'dx' and ops and self.dx_safe(ops[0]):
                continue
            if mn in ('ret', 'retf', 'iret', 'jmp'):
                return ('unres:flow ' + mn, None, x)
            if mn in ('call', 'int'):
                return ('unres:%s %s' % (mn, ops[0] if ops else ''), None, x)
            if not ops and mn not in CLOBBER_ANY:
                continue
            dst = ops[0].lower() if ops else ''
            if mn in CLOBBER_ANY:
                if reg == 'dx' and mn in CLOBBER_DX:
                    return ('unres:' + mn, None, x)
                if reg == 'al' and mn not in ('cwd', 'insw'):
                    return ('unres:' + mn, None, x)
                continue
            if mn in ('cmp', 'test', 'push', 'out') or (mn == 'in' and dst not in fam):
                continue
            if mn == 'xchg' and (dst in fam or (len(ops) > 1 and ops[1].lower() in fam)):
                return ('unres:xchg', None, x)
            if dst not in fam:
                continue
            if mn == 'pop':
                k = self._match_push(here) if stack and dst in ('ax', 'dx') else None
                if k is not None and self.ins[k].mn == 'push' and self.ins[k].ops and self.ins[k].ops[0].lower() == dst:
                    j = k - 1                              # the register is the one pushed: keep walking from before the push
                    continue
                return ('unres:pop', None, x)
            if mn == 'in':
                return ('unres:in', None, x)
            if reg == 'dx':
                if dst != 'dx':
                    return ('unres:' + x.text.strip(), None, x)
                if mn == 'inc':
                    delta += 1
                    continue
                if mn == 'dec':
                    delta -= 1
                    continue
                if len(ops) < 2:
                    return ('unres:' + x.text.strip(), None, x)
                if mn == 'mov':
                    v = self.imm(ops[1])
                    return ('imm', (v + delta) & 0xFFFF, x) if v is not None else ('unres:mov dx, ' + ops[1], None, x)
                if mn in ('add', 'sub'):
                    v = self.imm(ops[1])
                    if v is None:
                        return ('unres:%s dx, %s' % (mn, ops[1]), None, x)
                    delta += v if mn == 'add' else -v
                    continue
                if mn == 'xor' and ops[1].lower() == 'dx':
                    return ('imm', delta & 0xFFFF, x)
                return ('unres:' + x.text.strip(), None, x)
            if dst in ('al', 'ax'):
                if len(ops) < 2:
                    return ('unres:' + x.text.strip(), None, x)
                if mn == 'mov':
                    v = self.imm(ops[1])
                    return ('imm', v & 0xFF, x) if v is not None else ('unres:' + x.text.strip(), None, x)
                if mn == 'xor' and ops[1].lower() == dst:
                    return ('imm', 0, x)
                return ('unres:' + x.text.strip(), None, x)
            continue                                   # AH only
        return ('unres:start', None, None)

    def emitters(self):
        res = []
        for idx, x in enumerate(self.ins):
            if x.kind != 'ins' or x.mn != 'out' or len(x.ops) != 2:
                continue
            if x.ops[0].lower() == 'dx':
                k, port, _ = self.back_reg(idx, 'dx')
            else:
                port = self.imm(x.ops[0])
                k = 'imm' if port is not None else 'unres:port ' + x.ops[0]
            if x.ops[1].lower() == 'al':
                bk, byte, bins = self.back_reg(idx, 'al')
            else:
                bk, byte, bins = ('unres:out ' + x.ops[1], None, None)
            res.append(dict(idx=idx, file=x.file, line=x.no, via=x.via, routine=x.routine, local=x.local, port=port, port_kind=k, byte=byte, byte_kind=bk,
                            text=x.text.strip()))
        return res

    # ---- control flow inside the image: reachability by jumps and fall-through (calls are not followed), and the INT 13h AH dispatch chain
    def _target(self, x):
        t = x.ops[0].split()[-1] if x.ops else ''
        return (x.routine + t) if t.startswith('.') else t

    def reach(self, start):
        """set of instruction indexes reachable from index `start` by fall-through and jumps (calls and returns end a path; a call falls through)"""
        self._index()
        seen, todo = set(), [start]
        while todo:
            i = todo.pop()
            while 0 <= i < len(self.ins) and i not in seen:
                seen.add(i)
                x = self.ins[i]
                if x.kind == 'ins' and (x.mn in self.JUMPS or (x.mn.startswith('j') and len(x.mn) <= 4)) and x.ops:
                    tgt = self.label_at.get(self._target(x))
                    if tgt is not None:
                        todo.append(tgt)
                    if x.mn == 'jmp':
                        break
                if x.kind == 'ins' and x.mn in ('ret', 'retf', 'iret'):
                    break
                i += 1
        return seen

    def dispatch(self, routine, reg='al'):
        """{N: label index} for the chain `cmp <reg>, N` / `je|jz .label` in `routine` (N != 0)"""
        self._index()
        out = {}
        ins = self.ins
        for i, x in enumerate(ins[:-1]):
            if x.kind == 'ins' and x.routine == routine and x.mn == 'cmp' and len(x.ops) == 2 and x.ops[0].lower() == reg:
                y = ins[i + 1]
                if y.kind == 'ins' and y.mn in ('je', 'jz') and y.routine == routine:
                    n = self.imm(x.ops[1])
                    lab = self.label_at.get(self._target(y))
                    if n is not None and lab is not None:
                        out.setdefault(n, lab)
        return out

    def ah_set(self, routine, idx):
        """the AH values (dispatch constants N of `routine`) whose jump/fall-through closure contains instruction `idx`"""
        self._index()
        return {n for n, lab in self.dispatch(routine).items() if idx in self.reach(lab)}

    def jump_sources(self, label_idx):
        x = self.ins[label_idx]
        nm = x.text[:-1]
        full = (x.routine + nm) if nm.startswith('.') else nm
        return self.jumps_to.get(full, [])

    def find(self, pred):
        return [i for i, x in enumerate(self.ins) if x.kind == 'ins' and pred(x)]

    def call_sites(self, name, stack=False):
        """Every `call <name>`: the AL value at the call (literal, or the operand text of the load for a memory/register source).
        A call through a %define alias (`%define FD_OB fd_ob` ... `call FD_OB`) was already resolved, line by line, when the source was read (run_lines):
        M15 FDSTATE calls its command-block helper only through such an alias, so without that the scan would not see those sites at all.
        A tail call (`jmp <name>`) is a call site too: M15 C22's cmos_commit reaches cmos_wr only by `.one: ... jmp cmos_wr` (added 2026-10-14).
        stack=True walks AL through push/pop pairs (see back_reg); the default keeps the old answer."""
        res = []
        for idx, x in enumerate(self.ins):
            if x.kind == 'ins' and x.mn in ('call', 'jmp') and x.ops and x.ops[0] == name:
                bk, byte, bins = self.back_reg(idx, 'al', stack)
                res.append(dict(idx=idx, file=x.file, line=x.no, via=x.via, routine=x.routine, local=x.local, byte=byte, byte_kind=bk,
                                src=(bins.text.strip() if bins is not None else None)))
        return res


LST_RE = re.compile(r'^\s*(\d+)\s+([0-9A-F]{8})\s+([0-9A-F]+)\s*(?:<\d+>)?\s*(.*)$')
LST_NOADDR = re.compile(r'^\s*(\d+)\s+(?:<\d+>)?\s*(.*)$')
LBL_TXT = re.compile(r'^(\.?[A-Za-z_@][\w$#@~?.]*)\s*:(?!:)\s*(.*)$')


def is_local(name):
    return name.startswith('.') or '@' in name


class Listing:
    """The assembler's own view of the finished image: listing.txt (address, bytes, expanded source text, conditionals and macros already resolved) and symbols.map.
    Second, differently shaped, evidence for SH-2: out opcodes (EEh/EFh/E6h/E7h) are found in the BYTES, the DX/AL loads are read from the bytes (BAh iw, B0h ib, B8h iw), and the
    constants are the assembler's, not ours.  Routine attribution comes from the symbols.map address ranges, with the listing's own label lines as a second opinion."""
    def __init__(self, listing_path, map_path):
        self.recs = []          # (addr or None, bytes, text, lineno); label-only lines have bytes b''
        self.dx_safe_call = None    # M19 (2026-11-06): name -> True when that routine provably leaves DX alone (the caller passes Scan.dx_safe); None: no call allowed
        self.routine_by_label = []
        for ln in pathlib.Path(listing_path).read_text(errors='replace').splitlines():
            m = LST_RE.match(ln)
            if m:
                b = bytes.fromhex(m.group(3)) if len(m.group(3)) % 2 == 0 else b''
                self.recs.append((int(m.group(2), 16), b, m.group(4).strip(), int(m.group(1))))
                continue
            m = LST_NOADDR.match(ln)
            if m:
                self.recs.append((None, b'', m.group(2).strip(), int(m.group(1))))
        self.syms = []          # (addr, name) global code symbols, sorted
        txt = pathlib.Path(map_path).read_text(errors='replace')
        if '---- Section .text' in txt:
            for l in txt.split('---- Section .text')[1].splitlines():
                mm = re.match(r'\s*([0-9A-F]+)\s+([0-9A-F]+)\s+(\S+)$', l)
                if mm and not is_local(mm.group(3)) and '.' not in mm.group(3):
                    self.syms.append((int(mm.group(2), 16), mm.group(3)))
        self.syms.sort()
        # NASM lists the source lines of a FALSE %ifdef branch too (text only, no address, no bytes): a label line is a real label only if the assembler put it in symbols.map
        self.symnames = {n for _, n in self.syms}

    def sym_for(self, addr):
        best = None
        for a, n in self.syms:
            if a <= addr:
                best = n
            else:
                break
        return best

    def refs_to(self, name):
        """M15 tools10 (SAFEHW F-3), the BYTES' view of references() (second, differently shaped evidence): every assembled line OUTSIDE `name`'s own address range whose
        bytes reach `name`'s address: a rel16 CALL/JMP (E8/E9) or rel8 JMP/Jcc (EB, 70-7F, E0-E3) on a call/jump line landing anywhere in its range (kind 'transfer': exact,
        a coincidence is impossible), or a 16-bit little-endian word equal to its entry address elsewhere in a line's bytes (kind 'word': ADVISORY only.  Measured 2026-10-15:
        bytes alone cannot tell `push m3a_ata_readcmp` from an unrelated immediate of the same value (neat: an ATAPI CDB `push word` 036Ah; pb686 had none), so data and pointer
        references are asserted from the source view, references(), which sees the symbol names).  -> (addr of name or None, [dict(addr, line, routine_map, kind, why, text)])"""
        ents = [a for a, n in self.syms if n == name]
        if not ents:
            return None, []
        a0 = ents[0]
        a1 = next((a for a, n in self.syms if a > a0), 0x10000)
        word = a0.to_bytes(2, 'little')
        res = []
        for addr, b, text, ln in self.recs:
            if addr is None or not b or a0 <= addr < a1:
                continue
            lm = LBL_TXT.match(text)
            mn = ((lm.group(2) if lm else text).split() or [''])[0].lower()
            xfer = mn == 'call' or mn.startswith('j') or mn.startswith('loop')
            why, kind, rel = None, None, False
            if xfer and b[0] in (0xE8, 0xE9) and len(b) == 3:
                rel = True
                t = (addr + 3 + int.from_bytes(b[1:3], 'little', signed=True)) & 0xFFFF
                if a0 <= t < a1: why, kind = 'rel16 %s to %04X' % ('call' if b[0] == 0xE8 else 'jmp', t), 'transfer'
            elif xfer and (b[0] == 0xEB or 0x70 <= b[0] <= 0x7F or 0xE0 <= b[0] <= 0xE3) and len(b) == 2:
                rel = True
                t = (addr + 2 + int.from_bytes(b[1:2], 'little', signed=True)) & 0xFFFF
                if a0 <= t < a1: why, kind = 'rel8 jump to %04X' % t, 'transfer'
            if why is None and not rel and any(b[k:k + 2] == word for k in range(len(b) - 1)):
                why, kind = 'word %04X in the bytes' % a0, 'word'
            if why:
                res.append(dict(addr=addr, line=ln, routine_map=self.sym_for(addr), kind=kind, why=why, text=text))
        return a0, res

    def outs(self):
        """-> list of dict(routine_map, routine_lst, port, byte, line, addr, ...) for every out instruction found by opcode byte"""
        res = []
        cur = None
        for i, (addr, b, text, ln) in enumerate(self.recs):
            lm = LBL_TXT.match(text)
            if lm and not is_local(lm.group(1)) and lm.group(1) in self.symnames:
                cur = lm.group(1)
            if not b or not text:
                continue
            t = lm.group(2).strip() if lm else text
            if not t.lower().startswith('out'):
                continue
            op = b[0]
            if op not in (0xEE, 0xEF, 0xE6, 0xE7):
                continue
            port, byte, pk, bk = None, None, '', ''
            if op in (0xE6, 0xE7):
                port = b[1] if len(b) > 1 else None
            else:
                port, pk = self._walk(i, 'dx')
            if op in (0xEE, 0xE6):
                byte, bk = self._walk(i, 'al')
            res.append(dict(addr=addr, line=ln, routine_lst=cur, routine_map=self.sym_for(addr), port=port, byte=byte, pk=pk, bk=bk, text=t, op=op))
        return res

    CHAN_PORTS = set(range(0x1F0, 0x1F8)) | {0x3F6}

    def chan_port(self, target):
        """M18 FD-13, the bytes' view of Scan.chan_port: at `target` the record `mov dx, P` (BAh iw, P a primary ATA task-file port), then a short jump
        (EBh) to, or the next record at target + 3 as, a channel tail: records up to its ret (C3h) holding only pushf / popf (9Ch / 9Dh), push / pop DS
        (1Eh / 1Fh), push imm16 (68h), test r/m8, imm8 (F6h /0), jz / jnz rel8 (74h / 75h) and exactly one xor dl, 80h (80h F2h 80h). -> P or None"""
        if not hasattr(self, '_by_addr'):
            self._by_addr = {}
            for k, (a, b, t, ln) in enumerate(self.recs):
                if a is not None and b and a not in self._by_addr:
                    self._by_addr[a] = k
        k = self._by_addr.get(target)
        if k is None:
            return None
        a, b = self.recs[k][0], self.recs[k][1]
        if not (b[0] == 0xBA and len(b) == 3) or (b[1] | b[2] << 8) not in self.CHAN_PORTS:
            return None
        nxt = next(((a2, b2) for a2, b2, _, _ in self.recs[k + 1:] if a2 is not None and b2), None)
        if nxt is None:
            return None
        if nxt[1][0] == 0xEB and len(nxt[1]) == 2:
            tail = (nxt[0] + 2 + int.from_bytes(nxt[1][1:2], 'little', signed=True)) & 0xFFFF
        elif nxt[0] == a + 3:
            tail = nxt[0]
        else:
            return None
        return (b[1] | b[2] << 8) if self._chan_tail(tail) else None

    def _call_dx_safe(self, a, b):
        # M19 (2026-11-06): the target of the rel16 CALL at `a` is the START of exactly one global symbol (symbols.map) that dx_safe_call says leaves DX alone
        if self.dx_safe_call is None:
            return False
        t = (a + 3 + int.from_bytes(b[1:3], 'little', signed=True)) & 0xFFFF
        names = [n for s, n in self.syms if s == t]
        return len(names) == 1 and bool(self.dx_safe_call(names[0]))

    def _chan_tail(self, tail):
        # M18 FD-13: the records at `tail` are a channel tail (see chan_port): up to the first ret, only the listed opcodes and exactly one xor dl, 80h
        kt = self._by_addr.get(tail)
        if kt is None:
            return False
        xors = 0
        for a3, b3, _, _ in self.recs[kt:kt + 32]:
            if a3 is None or not b3:
                continue
            if b3 == b'\x80\xF2\x80':
                xors += 1
            elif b3 == b'\xC3':
                return xors == 1
            elif b3[0] == 0xE8 and len(b3) == 3 and self._call_dx_safe(a3, b3):      # M19: a rel16 call to a routine the source view proves DX-safe (ibm5170's PV)
                continue
            elif (len(b3) == 1 and b3[0] in (0x9C, 0x9D, 0x1E, 0x1F)) or (b3[0] == 0x68 and len(b3) == 3) or (b3[0] == 0xF6 and len(b3) >= 3 and not b3[1] & 0x38) or (b3[0] in (0x74, 0x75) and len(b3) == 2):
                continue
            else:
                return False
        return False

    def _walk(self, i, reg):
        fam = ('dx', 'dl', 'dh') if reg == 'dx' else ('ax', 'al', 'ah')
        delta = 0
        j = i - 1
        while j >= 0:
            addr, b, text, ln = self.recs[j]
            j -= 1
            t = text
            lm = LBL_TXT.match(t)
            if lm:
                # a label line: NASM puts the first instruction after the label on the same line
                inner = lm.group(2).strip()
                if not inner or not b:
                    return None, 'label ' + lm.group(1)
                t = inner
            if not b:
                continue
            parts = t.split(None, 1)
            mn = parts[0].lower() if parts else ''
            ops = [o.strip().lower() for o in parts[1].split(',')] if len(parts) > 1 else []
            if mn in ('ret', 'retf', 'iret', 'call', 'int') or (mn == 'jmp' and not re.match(r'(short\s+)?\$\+\d+$', ops[0] if ops else '')):
                if mn == 'call' and reg == 'dx' and b[0] == 0xE8 and len(b) == 3 and addr is not None:
                    v = self.chan_port((addr + 3 + int.from_bytes(b[1:3], 'little', signed=True)) & 0xFFFF)     # M18 FD-13
                    if v is not None:
                        return (v + delta) & 0xFFFF, ''
                return None, 'flow ' + mn
            if mn == 'jmp':
                continue
            dst = ops[0] if ops else ''
            if reg == 'dx':
                if b[0] == 0xBA and len(b) == 3 and mn == 'mov':
                    return ((b[1] | (b[2] << 8)) + delta) & 0xFFFF, ''
                if b[0] == 0x42 and mn == 'inc' and dst == 'dx':
                    delta += 1
                    continue
                if b[0] == 0x4A and mn == 'dec' and dst == 'dx':
                    delta -= 1
                    continue
                if mn in ('cmp', 'test', 'push', 'out') or dst not in fam and mn not in ('mul', 'imul', 'div', 'idiv', 'cwd', 'popa'):
                    continue
                return None, 'clobber ' + t[:30]
            else:
                if b[0] == 0xB0 and len(b) == 2 and mn == 'mov' and dst == 'al':
                    return b[1], ''
                if b[0] == 0xB8 and len(b) == 3 and mn == 'mov' and dst == 'ax':
                    return b[1], ''
                if b[0] in (0x30, 0x32) and b[1:2] == bytes([0xC0]) and mn == 'xor':
                    return 0, ''
                if b[0] in (0x31, 0x33) and b[1:2] == bytes([0xC0]) and mn == 'xor' and dst == 'ax':
                    return 0, ''
                if mn in ('cmp', 'test', 'push', 'out') or (dst not in fam and mn not in ('mul', 'imul', 'div', 'idiv', 'lodsb', 'lodsw', 'xlat', 'cbw', 'popa')):
                    continue
                if dst == 'ah' and mn in ('mov', 'xor', 'or', 'and', 'add', 'sub'):
                    continue
                return None, 'clobber ' + t[:30]
        return None, 'start'


def main(argv):
    root = pathlib.Path(__file__).resolve().parent.parent
    a = argv[1:]
    defs, board = [], None
    while a:
        t = a.pop(0)
        if t == '-D':
            defs.append(a.pop(0))
        elif t == '--root':
            root = pathlib.Path(a.pop(0))
        elif t == '--all':
            pass
        else:
            board = t
    s = Scan(root, board + '/board.asm', defs)
    allp = '--all' in argv
    for e in s.emitters():
        if allp or e['port'] in SENS_PORTS or e['port'] is None:
            print('%-6s %-26s %-16s %-10s %s:%d%s' % ('%X' % e['port'] if e['port'] is not None else '??', e['routine'] + e['local'],
                  ('%02Xh' % e['byte']) if e['byte'] is not None else e['byte_kind'][:16], SENS_PORTS.get(e['port'], e['port_kind'][:10]), e['file'], e['line'],
                  (' via ' + e['via']) if e['via'] else ''))
    print('errors:', s.errors, 'files:', len(s.files), 'ins:', len(s.ins))


if __name__ == '__main__':
    main(sys.argv)
