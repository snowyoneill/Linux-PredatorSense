#!/usr/bin/env bash
# check_fivr_lock.sh - confirm whether the BIOS has locked Intel voltage-offset
# programming (the FIVR mailbox, MSR 0x150), the same way the app's
# undervoltMailboxAlive() probe in core/intelctl.py does.
#
# A working mailbox always echoes the requested plane index in bits 42:40 of
# the response. A BIOS-locked mailbox (e.g. after a BIOS update) answers 0 or
# stale garbage with no echo. Read requests change nothing. Run as root.
#
# Exit codes: 0 = unlocked (undervolt available), 1 = locked, 2 = cannot tell.
set -u

BLOCK=$(( 0x150 / 8 ))   # /dev/cpu/*/msr is addressed in 8-byte blocks
PLANES=(1 2 3 4)         # gpu, cache, uncore, analogio (skip core: its echo is 0, same as a dead mailbox)

[ -d /dev/cpu ] || { echo "ERROR: /dev/cpu missing - run: sudo modprobe msr"; exit 2; }
[ "$(id -u)" -eq 0 ] || { echo "ERROR: run as root: sudo $0"; exit 2; }

# Send a mailbox read request for one plane to one CPU:
# undervolt pack_offset(plane) = (1<<63)|(plane<<40)|(1<<36), little-endian:
# byte 5 carries the plane (bit 40), byte 6 the read flag (bit 36), byte 7 bit 63.
msr_read_request() { # $1=cpu $2=plane
    printf "\x00\x00\x00\x00\x10\x0${2}\x00\x80" \
        | dd of="/dev/cpu/${1}/msr" bs=8 seek=$BLOCK conv=notrunc status=none
}

# Read the mailbox response from one CPU as 16 hex digits, most significant first.
msr_read_response() { # $1=cpu
    dd if="/dev/cpu/${1}/msr" bs=8 skip=$BLOCK count=1 2>/dev/null \
        | od -An -tx8 | tr -d ' \n'
}

mapfile -t CPUS < <(ls /dev/cpu | grep -E '^[0-9]+$' | sort -n)
[ "${#CPUS[@]}" -gt 0 ] || { echo "ERROR: no /dev/cpu/N/msr nodes - run: sudo modprobe msr"; exit 2; }

echo "Probing FIVR mailbox (MSR 0x150) on ${#CPUS[@]} CPU(s)..."
for plane in "${PLANES[@]}"; do
    for cpu in "${CPUS[@]}"; do msr_read_request "$cpu" "$plane"; done
    resp=$(msr_read_response "${CPUS[0]}")
    echo "  plane ${plane}: response=${resp}"
    # bits 42:40 (top 6 hex digits) must echo the plane index
    if [ "${resp:0:6}" = "$(printf '%06x' "$plane")" ]; then
        echo "RESULT: mailbox echoes the plane index -> voltage control is UNLOCKED, undervolt is available"
        exit 0
    fi
done
echo "RESULT: no plane echo -> voltage control is LOCKED by the BIOS, undervolt is unavailable until re-enabled (see README)"
exit 1
