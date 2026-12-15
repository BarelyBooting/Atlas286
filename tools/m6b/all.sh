#!/bin/bash
# SPDX-License-Identifier: MIT
cd /d/Development/Atlas286-universal/build/m6b
for c in "ami286 m6b-2880.img cmos-50.nvr 35_2ed ami-2880" "ami286 m6b-1200.img cmos-20.nvr 525_2hd ami-1200" "ami286 m6b-720.img cmos-30.nvr 35_2dd ami-720" \
 "ami286 m6b-360.img cmos-10.nvr 525_2dd ami-360" "ami286 m6b-360.img cmos-20.nvr 525_2hd ami-360in12" "ami286 m6b-720.img cmos-40.nvr 35_2hd ami-720in144" \
 "pb286 m6b-1440.img cmos-40.nvr 35_2hd pb-1440" "pb286 m6b-2880.img cmos-50.nvr 35_2ed pb-2880" "pb286 m6b-1200.img cmos-20.nvr 525_2hd pb-1200" \
 "pb286 m6b-360.img cmos-20.nvr 525_2hd pb-360in12" "pb286 m6b-720.img cmos-30.nvr 35_2dd pb-720" "pb286 m6b-360.img cmos-10.nvr 525_2dd pb-360"; do
  echo "== $c"; ./run1.sh $c
done
