# SPDX-License-Identifier: MIT
"""Where the external tools live (M14 T8, public reproducibility).  One place for the three paths the build and the 86Box runners need; each can be set with an
environment variable, and NASM has a default install path; 86Box has no default, so set ATLAS_86BOX.

    ATLAS_NASM        full path of nasm.exe   (default C:\\Program Files\\NASM\\nasm.exe; the project builds with NASM 3.02)
    ATLAS_86BOX       full path of 86Box.exe  (no default: set it)
    ATLAS_86BOX_ROMS  the roms folder         (default: the roms folder beside ATLAS_86BOX if that is set)

An empty variable counts as unset.  A path that does not exist is not repaired or guessed: the caller refuses with the path it was given.
tools/benchkit/mkcard.py is deliberately NOT routed through here: the card kit's D61 rule is NASM 3.02 at the one fixed full path, recorded in the kit manifest.
"""
import os, pathlib

DEFAULT_NASM = r"C:\Program Files\NASM\nasm.exe"
DEFAULT_86BOX = r"<set ATLAS_86BOX to the full path of 86Box.exe>"
DEFAULT_86BOX_ROMS = r"<set ATLAS_86BOX_ROMS to the roms folder>"


def nasm():
    return os.environ.get("ATLAS_NASM") or DEFAULT_NASM


def emu86():
    return os.environ.get("ATLAS_86BOX") or DEFAULT_86BOX


def roms86():
    r = os.environ.get("ATLAS_86BOX_ROMS")
    if r:
        return r
    if os.environ.get("ATLAS_86BOX"):
        return str(pathlib.Path(os.environ["ATLAS_86BOX"]).parent / "roms")
    return DEFAULT_86BOX_ROMS
