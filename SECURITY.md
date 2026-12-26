<!-- SPDX-License-Identifier: CC-BY-4.0 -->
# Reporting a safety or data-loss problem

A BIOS runs before everything else. Most bugs here are ordinary and belong in a public issue. Two kinds do not:

- a fault that could damage hardware (for example wrong chipset or CMOS settings, wrong voltages or timings, writes to a device that should be left alone), and
- a fault that could corrupt or destroy data on a disk (for example a write to the wrong sector or the wrong drive, or a wrong geometry that overlaps a partition).

Please report these privately first, so a warning or a fix can come out before people are told how to trigger them.

## How to report

Use GitHub private vulnerability reporting. Open the Security tab of the repository (https://github.com/BarelyBooting/Atlas286/security) and choose "Report a vulnerability". Only the maintainer can read the report.

If the "Report a vulnerability" button is missing, open a public issue titled "security contact request", with no details, and the maintainer will arrange another way.

Please do not post vulnerabilities, credentials or private logs in public issues.

Please include the Atlas version shown on the screen, the ROM file name (and its SHA-256 if you can), the machine, what you did, and what was damaged or lost.

## What to expect

This is a hobby project run by one person. Reports are handled on a best-effort basis, and there is no response-time promise. A real report will be read and acknowledged when possible, and a warning in the release notes comes before details are published.

## Other kinds of problem

Everything else, including crashes, boot failures and compatibility problems, goes in a normal public issue. The BIOS is not a security boundary and has no network code.
