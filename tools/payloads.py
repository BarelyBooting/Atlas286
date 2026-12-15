# SPDX-License-Identifier: MIT
"""Third-party test payloads by sha256 (D197, the owner's AR-27): option ROMs, operating systems and drivers that a test EXECUTES, never disassembles, dumps or
prints.  They live in PAYLOADS (default <payload folder>, $ATLAS_PAYLOADS overrides), never in the vendor-BIOS archive, each listed in PAYLOADS\\SHA256SUMS as
"<sha256> *<file name>" (sha256sum's format).  A test asks for a payload by its sha256; it gets the bytes only if the file named for that hash exists and
hashes to it.  Anything else is a refusal (Refused), which a test reports as COULD-NOT-RUN, never as a pass."""
import hashlib, os, pathlib

PAYLOADS = pathlib.Path(os.environ.get('ATLAS_PAYLOADS', r'<set ATLAS_PAYLOADS: third-party test payloads are not distributed>'))


class Refused(Exception):
    pass


def path_for(sha):
    """the file SHA256SUMS names for `sha` (it need not exist yet)"""
    sums = PAYLOADS / 'SHA256SUMS'
    if not sums.is_file():
        raise Refused('%s not found' % sums)
    names = [l.split(None, 1)[1].lstrip('*').strip() for l in sums.read_text(encoding='utf-8').splitlines() if l.strip() and l.split()[0].lower() == sha.lower()]
    if len(names) != 1:
        raise Refused('%s lists sha256 %s %d times, not once' % (sums, sha[:16], len(names)))
    if os.sep in names[0] or '/' in names[0] or names[0].startswith('.'):
        raise Refused('%s: the name for %s is not a plain file name' % (sums, sha[:16]))
    return PAYLOADS / names[0]


def load(sha):
    p = path_for(sha)
    if not p.is_file():
        raise Refused('%s not found (SHA256SUMS names it for %s)' % (p, sha[:16]))
    b = p.read_bytes()
    got = hashlib.sha256(b).hexdigest()
    if got != sha.lower():
        raise Refused('%s hashes to %s, not %s' % (p, got[:16], sha[:16]))
    return b
