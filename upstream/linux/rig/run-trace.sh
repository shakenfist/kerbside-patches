#!/bin/bash
# Usage: run-trace.sh <label> <initrd>; boots the KMS dumb-buffer guest
# (../../qemu/rig/guest/init.c) under stock qemu and records virtio-gpu
# flush/transfer traces, to compare a stock drm_kms_helper.ko against
# one rebuilt with this series' patch (see build-module.sh) inside an
# initrd built with the rebuilt module swapped in.
#
# Inputs:
#   - $QEMU, a qemu-system-x86_64 that knows the two virtio-gpu
#     tracepoints below. Defaults to the qemu rig's own stock build
#     ($QEMU_RIG/build-stock/qemu-system-x86_64) when that exists, and
#     otherwise to whatever qemu-system-x86_64 is on $PATH: this project
#     only traces virtio-gpu commands, which a distribution qemu emits,
#     so it does not need the qemu series' own build. Check with
#     `qemu-system-x86_64 -trace help | grep virtio_gpu_cmd_res_flush`.
#   - $VMLINUZ, the guest kernel image, default $QEMU_RIG/guest/vmlinuz
#     (see ../../qemu/rig/guest/build.sh).
#   - <initrd>, a path to an initrd built by build-module.sh with
#     either the stock or the rebuilt drm_kms_helper.ko
# Writes to results/<label>/ here, a scratch directory local to this
# rig checkout -- curated summaries of past runs live in ../results/.
set -u
K=$(cd "$(dirname "$0")" && pwd)

# Validate both arguments before anything uses them. <label> names a
# directory this script then rm -rf's, so an empty one would make that
# results/ itself and take every previously collected run with it, and
# a label with a slash in it would point the delete somewhere else
# again. Without the arity check, no arguments at all dies as
# "$2: unbound variable" from inside a command substitution.
if [ $# -ne 2 ] || [ -z "$1" ] || [ -z "$2" ]; then
    echo "usage: $(basename "$0") <label> <initrd>" >&2
    exit 1
fi
case $1 in
    */*|.|..)
        echo "<label> names one directory under $K/results: got '$1'" >&2
        exit 1
        ;;
esac
if [ ! -r "$2" ]; then
    echo "cannot read initrd '$2' (build it with $K/build-module.sh)" >&2
    exit 1
fi
QEMU_RIG=${QEMU_RIG:-$K/../../qemu/rig}
Q=$QEMU_RIG
if [ -z "${QEMU:-}" ]; then
    if [ -x "$Q/build-stock/qemu-system-x86_64" ]; then
        QEMU=$Q/build-stock/qemu-system-x86_64
    else
        QEMU=qemu-system-x86_64
    fi
fi
VMLINUZ=${VMLINUZ:-$Q/guest/vmlinuz}
# Resolved before the cd below, so a relative <initrd> on the command
# line means what the caller meant rather than a path under results/.
INITRD=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
OUT=$K/results/$1
# Each step guarded: this script runs under `set -u` alone, so without
# the || exit a failed mkdir or cd would leave the cwd where the caller
# was standing and qemu would scatter serial.log, trace.log and
# qemu.log through it.
rm -rf "$OUT" || exit 1
mkdir -p "$OUT" || exit 1
cd "$OUT" || exit 1
timeout -s KILL ${SECS:-15} "$QEMU" -enable-kvm -m 512 -smp 2 \
    -kernel "$VMLINUZ" -initrd "$INITRD" \
    -append "console=ttyS0 loglevel=4 rdinit=/init anim.delay=2 anim.fps=30" \
    -vga none -device virtio-vga -display none -serial file:serial.log \
    -trace virtio_gpu_cmd_res_flush -trace virtio_gpu_cmd_res_xfer_toh_2d \
    -D trace.log -msg timestamp=on > qemu.log 2>&1
echo "== $1"
grep -a 'ANIM\|taint\|virtio' serial.log | head -5
for t in res_flush res_xfer_toh_2d; do
  echo "-- $t: $(grep -c $t trace.log) total; top geometries:"
  grep $t trace.log | sed 's/.*res 0x[0-9a-f]*, //' | sort | uniq -c | sort -rn | head -4
done
