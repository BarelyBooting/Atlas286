<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Contributing

Atlas 286 is a hobby project. Small, plain contributions are welcome and there is no ceremony. Reports from real machines are as useful as code.

## Report something

Open an issue and choose a form: firmware bug, hardware compatibility, OS compatibility or feature request. Give the version shown on the screen, the ROM file name, the machine, and what you expected against what happened. The SHA-256 of the ROM file is welcome too. A POST card code or the serial POST mirror output (COM1, 8N1) helps. A report that something works is useful too. If you have a 286 and have not tried Atlas on it, the [Identify my 286](https://github.com/BarelyBooting/Atlas286/issues/new?template=identify-my-286.yml) form needs only the board markings or a photo.

If a fault damaged hardware or corrupted data on a disk, report it privately: see `SECURITY.md`.

## Build and test

Windows, Python 3, NASM 3.02, git. `pip install unicorn==2.1.4 capstone==5.0.9`.

    python tools/build.py boards/pb686 --release     # needs a clean tree
    python tools/verify-build.py build/pb686/release
    python tools/m16_test.py fast                    # the suites your change can reach
    python tests/test_m19_review.py                  # one suite

`docs/BUILD.md` has the detail. CI runs a subset of the suites on each push and pull request; `python tools/ci_suites.py .github/ci-suites.txt --shard 1` runs the same list locally.

## Send a change

- Keep it small and say what it fixes. One change per pull request.
- A change under `src/` should come with a test that fails without it. Do not weaken or delete a test to make it pass.
- Do not copy code or data from a vendor BIOS, a disassembly, or a GPL BIOS (XUB, SeaBIOS, GLaBIOS and the like). Facts from specs, datasheets and your own measurements are fine. Say where a fact came from.
- Add the SPDX line at the top of any new source or Markdown file; `tests/test_spdx.py` checks it.
- Say how you tested it. "Not tested on hardware" is an acceptable answer.

By sending a change you confirm that you wrote it or have the right to share it. Your change will be under the project licences: MIT for source code, CC BY 4.0 for documentation (see the README).

## Support for a new board

New boards are a feature request first. Say whether you can run real hardware, capture serial output and read back a ROM. Chipset support is a lot of work and cannot be checked without the board.
