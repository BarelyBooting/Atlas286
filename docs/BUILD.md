<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Building Atlas 286

## What you need

- Windows with Python 3 (the tools were run on 3.14).
- NASM 3.02. The build looks for `C:\Program Files\NASM\nasm.exe`; set `ATLAS_NASM` to the full path of `nasm.exe` to use another. Other NASM versions are not checked.
- Git, for the commit name stamped into the image.
- To run the tests: `pip install unicorn` (the tests were run on Unicorn 2.1), plus Capstone for the "no 386 instruction" scan. The build itself needs neither.

## Build

From the repository root, on a clean checkout:

    python tools/build.py boards/pb686 --release
    python tools/verify-build.py build/pb686

The first command writes the images into `build/pb686/`. A release build refuses a dirty tree, any `-D` define and any test environment variable, so a release image always names the commit it came from. The second command re-derives each image from its manifest and prints `VERIFIED` or why not.

| File | Use |
|---|---|
| `RELEASE-<version>-<commit>-ATLAS286-PB686-U41-LOW-EVEN.BIN` | chip for socket U41 |
| `RELEASE-<version>-<commit>-ATLAS286-PB686-U40-HIGH-ODD.BIN` | chip for socket U40 |
| `RELEASE-<version>-<commit>-ATLAS286-PB686-COMBINED.BIN` | the whole 64 KB image |
| `RELEASE-<version>-<commit>-ATLAS286-PB686-COMBINED.manifest.json` | version, commit, mode and hashes |

`python tools/build.py boards/pb686` without `--release` makes a development image: the ROM monitor defaults On and the file names say `CANDIDATE-NOT-BURNED`. Do not burn one.

## Checking which release an image is

Three things name a release image, and they must agree.

1. The banner on the POST screen and the first serial line: `Atlas 286 (universal) <version> (<date> <commit> RELEASE)`, for example `Atlas 286 (universal) 0.9r1 (2026-12-13 abc1234 RELEASE)`. `<version>` is the release in the ROM's 5-character field: `0.9r1` is 0.9.0 release candidate 1, the git tag `v0.9.0-rc.1`. The field is 5 wide so that a version change moves no other byte of the image, and it has no hyphen because file names are split on `-`. `<commit>` is the first 7 characters of the git commit the image was built from and `<date>` is that commit's date. The `RELEASE` marker means a `--release` build; a development image has none.
2. The file names, `RELEASE-<version>-<commit>-...`, and the `.manifest.json` beside them. The manifest records `version`, `stamp` (the banner text), `commit`, `date`, `mode`, `clean`, and the size, 16-bit sum and SHA-256 of every file.
3. The SHA-256 of the image file: `sha256sum build/pb686/RELEASE-*-COMBINED.BIN`, to compare with the manifest and with the checksum list published with the release.

`python tools/verify-build.py build/pb686` checks that the banner inside the image, the file names and the manifest give the same version and commit, and that the hashes match the files. It prints `VERIFIED` on success.

The commit in the banner is a hash of the repository you built from. A build from the public repository and a build from any other repository that holds the same files have different commit hashes, so their images differ in the banner and in the checksum bytes. Compare images by the tag and the manifest of the repository you got them from, not by a hash copied from somewhere else.

## Same source, same image

A release does not read the clock: its date is the commit date. Build the same commit twice and the two SHA-256 values match. That is the reproducibility check. Do it on a second folder before any burn:

    sha256sum build/pb686/RELEASE-*-COMBINED.BIN

## Tests

    python tools/m16_test.py fast        # the suites that cover what you changed
    python tests/test_m19_review.py      # one suite; add --red to drive each fix's negative control

`fast` picks suites from the files you changed and caps its own run time. Run the full set of suites only before a release.

## CI

`.github/workflows/ci.yml` runs on every push and pull request, on a GitHub Windows runner: it installs NASM 3.02 from a pinned download (SHA-256 checked), builds both boards as releases, runs `verify-build`, builds the PB686 image a second time from a second checkout and compares the hashes, then runs `floorcheck`, `romlint` and the no-386-opcode check. Three parallel jobs then run the suites listed in `.github/ci-suites.txt` through `tools/ci_suites.py`, which judges each suite by its exit code, its PASS, FAIL and COULD-NOT-RUN lines and the deliberate-RED counts in `tools/smoke-baseline.json` (the rules of `tools/m16_test.py`). Logs are uploaded only when a step fails. `.github/workflows/extended.yml` (manual) runs longer suites listed in `.github/ci-suites-extended.txt`. `.github/workflows/release.yml` (manual) builds and attaches checksums to a draft prerelease; it publishes nothing.

NASM residual risk (accepted for RC1). The CI downloads NASM 3.02 from `https://www.nasm.us/pub/nasm/releasebuilds/3.02/win64/nasm-3.02-win64.zip` and enforces a SHA-256 (`NASM_ZIP_SHA256` in `.github/workflows/ci.yml`, checked with `sha256sum -c` in each "Install NASM" step) that the maintainers recorded when the workflow was written. That checksum is not independently authenticated upstream evidence: nasm.us publishes no checksum file for the Windows zip. It detects a change after that date. It does not detect a compromised upstream at that date. This is an accepted, documented residual risk for RC1.

Left out of the CI list, and why (derive the lists with `grep` for the path or tool named):

- Suites that read a reference set, a ledger or a record outside the repository (`<private work folder>/...`, a private ledger folder, results of past bench days): the identity, architecture, version, authpending, `test_m15_a1`, `_b3`, `_pathlen`, `_r03`, `_safehw_dyn`, `_entries` and `test_m17_small`, `_kbrline`, `_fps1` families. They stay local to the owner.
- Suites that start 86Box or need its files (`test_m17_rtc`, `test_t16_86box_hygiene`, `test_s1_geometry`, `test_m14_memsoak`, the `test_m18_*` 86Box suites). CI has no emulator and no third-party ROMs.
- Suites that need third-party payloads or bench rigs (`test_m9e_ati`, `test_m16_bench`, `test_m12_selftest`).
- Suites that take more than about 2.5 minutes on the reference machine go to the manual extended workflow if they need none of the above.
- `test_m11b` and the other long RED-heavy suites run in the extended workflow. They print deliberate negative-control FAIL lines; the judge uses exit code and the recorded count, not a grep for FAIL.
