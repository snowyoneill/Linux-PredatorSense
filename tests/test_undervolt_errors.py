#!/usr/bin/env python3
"""Unit tests for the undervolt error-reporting helpers in core.intelctl.

Run from the repo root:
    QT_QPA_PLATFORM=offscreen python3 tests/test_undervolt_errors.py

Covers the pure helpers only (output cleaning, offset parsing, FIVR mailbox
echo check) - no hardware or subprocess access.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QCoreApplication

app = QCoreApplication([])  # CommandRunner (QProcess) is built at import time
from core import intelctl

# --- _clean_undervolt_output: strips logging prefixes / blank lines ---------
raw = ("ERROR:root:Failed to apply core: set -49.8046875, read 0.0\n\n")
assert intelctl._clean_undervolt_output(raw) == \
    "Failed to apply core: set -49.8046875, read 0.0"
assert intelctl._clean_undervolt_output("") == ""
assert intelctl._clean_undervolt_output(None) == ""

# --- _hasNonZeroOffset: parse 'undervolt -r' plane lines --------------------
assert not intelctl._hasNonZeroOffset(
    "temperature target: -30 (70C)\ncore: 0.0 mV\ncache: 0.0 mV\n")
assert intelctl._hasNonZeroOffset("core: -50.0 mV\ncache: -50.0 mV\n")
assert not intelctl._hasNonZeroOffset("no offsets here")
# stale garbage from a dead mailbox (uncore plane, implausible value) ignored
assert not intelctl._hasNonZeroOffset(
    "core: 0.0 mV\ncache: 0.0 mV\nuncore: 8000.0 mV\n")
# out-of-range core values are not believable either
assert not intelctl._hasNonZeroOffset("core: 8000.0 mV\n")

# --- _mailboxEchoes: plane-index echo in bits 42:40 of the response ---------
# Working-mailbox responses from undervolt's own unpack_offset doctests:
assert intelctl._mailboxEchoes(0x100f3400000, 1)   # plane 1, -99.6 mV
assert intelctl._mailboxEchoes(0x40000000000, 4)   # plane 4, 0 mV offset
# Locked/dead mailbox (measured on a BIOS-locked PH315-54): 0 or stale junk
assert not intelctl._mailboxEchoes(0x0, 1)
assert not intelctl._mailboxEchoes(0x0, 2)
assert not intelctl._mailboxEchoes(0x500000000, 3)

print("UNDERVOLT ERROR TESTS OK")
