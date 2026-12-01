## ------------------------------##
## ----- Intel CPU controls -----##
# ---------------------------------##
# Voltage monitoring and undervolting for Intel-based Predator / Nitro
# laptops. Voltage is read directly from MSR 0x198 via /dev/cpu/*/msr in
# pure Python - no msr-tools / rdmsr dependency required.
# ---------------------------------##

import os
import re
import shutil
import struct
import sys

from core.commandrunner import CommandRunner

## undervolt (https://github.com/georgewhewell/undervolt) lives in the local venv
UNDERVOLT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "venv", "lib", "python3.12", "site-packages", "undervolt.py",
)

## In a PyInstaller one-file bundle there is no venv, and sys.executable points at
## the bundle itself rather than a Python interpreter - running "sudo <bundle>
## undervolt.py -r" would launch another copy of the app (which would launch
## another, and so on). Frozen builds instead run the vendored copy of the
## undervolt script (bundled via main.spec into _MEIPASS/vendor) with a system
## python3. undervolt is stdlib-only, so any python3 works.
FROZEN = bool(getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"))
UNDERVOLT_FROZEN_MSG = (
    "Undervolt unavailable: no python3 interpreter found on this system."
)


def _undervolt_cmd(extra_args):
    """Build [interpreter, script, *extra_args] for the undervolt helper.
    Returns None when no usable interpreter/script pair exists (frozen build
    on a machine without python3)."""
    if FROZEN:
        py = shutil.which("python3") or shutil.which("python")
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        script = os.path.join(base, "vendor", "undervolt.py")
        if not py or not os.path.exists(script):
            return None
        return [py, script] + extra_args
    return [sys.executable, UNDERVOLT_PATH] + extra_args


# Reuse one runner per purpose instead of creating/destroying one every update
_undervolt_runner = CommandRunner()
_status_runner = CommandRunner()


def _clean_undervolt_output(output):
    """Strip Python logging prefixes (e.g. 'ERROR:root:') and blank lines so
    undervolt's own error text reads cleanly in the status box / popup."""
    lines = []
    for line in (output or "").splitlines():
        line = line.strip()
        if line.startswith("ERROR:root:"):
            line = line[len("ERROR:root:"):]
        if line:
            lines.append(line)
    return "\n".join(lines)


def _hasNonZeroOffset(output):
    """True if 'undervolt -r' style output shows a plausible non-zero offset
    on core or cache - the planes this app writes. A non-zero offset there
    proves voltage writes work, so the BIOS-lock warning must not be shown.
    Other planes are ignored: a dead mailbox answers them with stale garbage
    (e.g. 'uncore: 8000.0 mV' on a locked Tiger Lake)."""
    for match in re.finditer(r"^(?:core|cache):\s*(-?[0-9.]+)\s*mV",
                             output or "", re.MULTILINE):
        try:
            mv = float(match.group(1))
        except ValueError:
            continue
        if mv != 0.0 and abs(mv) <= 1000.0:
            return True
    return False


# --- FIVR mailbox availability probe --------------------------------------
# undervolt programs voltage offsets through the FIVR mailbox MSR 0x150. A
# working mailbox always echoes the requested plane index in bits 42:40 of the
# response (see undervolt's own unpack_offset doctests, e.g. a plane-4 read
# with a 0 offset answers 0x4<<40). When the BIOS locks voltage control -
# which a BIOS update does on Tiger Lake-H machines, see README - the mailbox
# is dead: reads return 0 or stale garbage with no plane echo. Probing is
# read-only in effect (a read request changes nothing) and runs in-process
# because the app itself runs as root.
FIVR_MAILBOX_MSR = 0x150
# Plane indices as in undervolt.PLANES; 'core' (0) is skipped because its echo
# is 0, indistinguishable from a dead mailbox.
_MAILBOX_PROBE_PLANES = (1, 2, 3, 4)


def _mailboxEchoes(response, plane_index):
    """True if a mailbox response echoes the requested plane index."""
    return (response >> 40) == plane_index


def _msrRead(addr, cpu=0):
    with open(f"/dev/cpu/{cpu}/msr", "rb") as f:
        f.seek(addr)
        return struct.unpack("Q", f.read(8))[0]


def _msrWrite(addr, val, cpu=0):
    with open(f"/dev/cpu/{cpu}/msr", "wb") as f:
        f.seek(addr)
        f.write(struct.pack("Q", val))


def undervoltMailboxAlive():
    """Send a FIVR mailbox read request per plane and check for the plane-index
    echo. Returns True (voltage control unlocked), False (locked by the BIOS)
    or None (cannot tell: no MSR access, e.g. msr module not loaded)."""
    try:
        cpus = sorted(int(d) for d in os.listdir("/dev/cpu/") if d.isdigit())
    except OSError:
        return None
    if not cpus:
        return None
    try:
        for plane_index in _MAILBOX_PROBE_PLANES:
            # undervolt.pack_offset(plane_index) read request:
            # (1<<63) | (plane<<40) | (1<<36)
            request = (1 << 63) | (plane_index << 40) | (1 << 36)
            for cpu in cpus:
                _msrWrite(FIVR_MAILBOX_MSR, request, cpu)
            if _mailboxEchoes(_msrRead(FIVR_MAILBOX_MSR, cpus[0]), plane_index):
                return True
        return False
    except OSError:
        return None


BIOS_LOCK_MSG = (
    "WARNING: voltage control appears LOCKED by the BIOS - the CPU rejects "
    "all voltage offset writes. This commonly happens after a BIOS update "
    "or if your CPU does not support undervolting (see the README's "
    "undervolt section). Offsets cannot be applied until it is re-enabled."
)


## Read the current undervoltage offsets
def checkUndervoltStatus(self):
    cmd = _undervolt_cmd(["-r"])
    if cmd is None:
        self.undervolt = UNDERVOLT_FROZEN_MSG
        return
    _status_runner.run("sudo", cmd)
    output = _status_runner.output
    if _status_runner.exitCode != 0:
        detail = _clean_undervolt_output(output) or \
            "the undervolt helper produced no output (is sudo configured correctly?)"
        self.undervolt = "Undervolt status check failed:\n" + detail
        return
    self.undervolt = output
    # Warn up-front when the BIOS has locked voltage control, instead of
    # silently showing 0.0 mV until the user wonders why nothing applies.
    # Only when no offset is currently applied - a non-zero offset proves
    # writes work, whatever the probe says.
    if undervoltMailboxAlive() is False and not _hasNonZeroOffset(output):
        self.undervolt = BIOS_LOCK_MSG + "\n\n" + output


## Apply the undervoltage offset values (negative mV)
def applyUndervolt(self, core, cache):
    self.undervoltError = ""
    cmd = _undervolt_cmd(["--core", "-" + str(core), "--cache", "-" + str(cache)])
    if cmd is None:
        self.undervolt = UNDERVOLT_FROZEN_MSG
        return
    _undervolt_runner.run("sudo", cmd)
    if _undervolt_runner.exitCode != 0:
        # undervolt verifies every write by reading it back; a mismatch means
        # the CPU/BIOS rejected it (e.g. "Failed to apply core: set -49.8,
        # read 0.0"). Surface that verbatim instead of failing silently.
        detail = _clean_undervolt_output(_undervolt_runner.output) or \
            "the undervolt helper produced no output"
        self.undervoltError = (
            "Undervolt failed: " + detail + "\n\n"
            "The CPU rejected the voltage offset write. This usually means "
            "voltage control is locked by the BIOS - a BIOS/firmware update "
            "re-locks it on many machines - or your CPU does not support "
            "undervolting (see the README's undervolt section)."
        )
        self.undervolt = self.undervoltError
        return
    ## Confirm the settings were properly applied
    checkUndervoltStatus(self)


## Read VCore (VID) from MSR 0x198 bits 47:32 on every core, via /dev/cpu/*/msr
def read_all_voltages():
    msr_reg = 0x198
    voltages = []

    try:
        cpus = sorted([int(d) for d in os.listdir("/dev/cpu/") if d.isdigit()])
    except FileNotFoundError:
        return voltages

    for cpu in cpus:
        try:
            with open(f"/dev/cpu/{cpu}/msr", "rb") as f:
                f.seek(msr_reg)
                raw_bytes = f.read(8)
                raw_val = struct.unpack("Q", raw_bytes)[0]
                # Extract bits 47:32 and scale
                vid = (raw_val >> 32) & 0xFFFF
                voltages.append(vid / 8192.0)
        except Exception:
            continue

    return voltages


## Update the current VCore
def checkVoltage(self):
    data = read_all_voltages()

    if data:
        avg_v = sum(data) / len(data)
        voltage = avg_v

        self.voltage = voltage

        if voltage < self.minrecordedVoltage:
            self.minrecordedVoltage = voltage
        if voltage > self.maxrecordedVoltage:
            self.maxrecordedVoltage = voltage
