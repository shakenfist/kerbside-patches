#!/bin/bash
# Build the static PID-1 KMS guests (init.c, init2.c) into the initrds
# and kernel image run.sh / run2.sh / run-trace.sh expect in this
# directory: vmlinuz, initrd.gz, initrd-fixed.gz, initrd2.gz,
# initrd2-fixed.gz.
#
# Reconstructed from what the session scratchpad's guest/, kmod/,
# ksys/, debs/ and kdebs/ directories showed had been done, since the
# built artefacts themselves (initrd*.gz, vmlinuz, *.ko) are not
# imported -- see ../../README.md. Not re-run or verified in the
# session that wrote it; treat it as a documented recipe and expect to
# fix it up the first time it is actually run. In particular the
# "fixed" modules step (3) rebuilds virtio-gpu.ko with a local,
# virtio-gpu-only version of the fix this project's linux series
# carries in the DRM core (../../../linux/series/v1/); that duplication
# is deliberate; see step 3.
#
# Env overrides:
#   DEBIAN_KERNEL_VERSION  Debian kernel package version providing the
#                          guest vmlinuz and stock modules (default:
#                          6.12.101-1, matching the deb13 kernel this
#                          rig was built and measured against).
#   WORK                   scratch directory for downloaded .debs and
#                          extracted sysroots (default: ./.build).
#
# Requires on the host: gcc (with static libc and Linux DRM headers --
# Debian's libc6-dev + libdrm-dev cover both), cpio, gzip, dpkg-deb,
# and either apt-get download or network access to snapshot.debian.org
# for step 2.
# pipefail so make_initrd's find|cpio|gzip cannot fail into a short but
# valid .gz that only shows up later as a guest which does not boot.
# The find|head substitutions below each carry `|| true` for it: one of
# the two module paths never exists under usrmerge, so find reliably
# exits non-zero, and head closing the pipe early can do the same.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
# 6.12.118-1, not the 6.12.101-1 the original measurement used: only
# 6.12.101's linux-image is still published, so a rig built on that
# default dead-ends at ../../../linux/rig/build-module.sh, which needs
# linux-headers/linux-kbuild/linux-source for the same version. See
# ../../../linux/README.md's "Choosing the kernel version".
DEBIAN_KERNEL_VERSION=${DEBIAN_KERNEL_VERSION:-6.12.118-1}
WORK=${WORK:-$HERE/.build}
# Everything below selects by this exact ABI rather than taking the
# first match in $WORK. $WORK persists between runs, so after a version
# change it holds both kernels' packages, both vmlinuz images and both
# module trees -- and an unordered `find | head -1` would pair this
# run's vmlinuz with the other kernel's modules, whose vermagic the
# guest then rejects as a bare EINVAL from finit_module().
GUEST_ABI=${DEBIAN_KERNEL_VERSION%-*}+deb13-amd64
mkdir -p "$WORK"

# 1. Compile the two static PID-1 programs. Each becomes the /init of
# its own initrd; init.c is the single-head guest, init2.c adds the
# vesafb (VGA / qxl-vga) and two-head paths matrix2.sh's coverage
# matrix needs.
build_init() {
    local src=$1 out=$2
    gcc -O2 -static -Wall -o "$WORK/$out" "$HERE/$src" -lm
}
build_init init.c init
build_init init2.c init2

# 2. Fetch the matching Debian guest kernel package (linux-image, not
# just linux-headers/linux-kbuild, which is what kdebs/ in the source
# scratchpad held -- those are for step 3, rebuilding a module, and do
# not carry vmlinuz or the stock .ko.xz files). `apt-get download`
# needs the package available in the host's apt sources; snapshot.debian.org
# is the fallback used here so this step also works on a host that
# does not carry a deb13 apt source.
fetch_kernel_image() {
    local pkg="linux-image-$GUEST_ABI"
    local deb="$WORK/${pkg}_${DEBIAN_KERNEL_VERSION}_amd64.deb"
    # Download from $WORK: apt-get download writes to the current
    # directory, and Dir::Cache::archives names the package cache rather
    # than the download target, so passing it left the .deb wherever the
    # caller was standing and the dpkg-deb below found nothing. Same bug,
    # and same fix, as ../sysroot/build.sh had.
    if (cd "$WORK" && apt-get download "$pkg" 2>/dev/null); then
        :
    else
        local url="https://snapshot.debian.org/archive/debian/latest/pool/main/l/linux/${pkg}_${DEBIAN_KERNEL_VERSION}_amd64.deb"
        echo "apt-get download failed; trying $url" >&2
        # Same filename apt-get download would have produced, not a
        # bare ${pkg}.deb: ../../../linux/rig/build-module.sh reads the
        # kernel version back out of this name to decide what to build
        # against, and a name without the version in it made it fall
        # through to its own hardcoded default instead.
        curl -fsSLo "$WORK/${pkg}_${DEBIAN_KERNEL_VERSION}_amd64.deb" "$url"
    fi
    mkdir -p "$WORK/kernel-sysroot"
    [ -f "$deb" ] || { echo "no $deb after fetching $pkg" >&2; exit 1; }
    dpkg-deb -x "$deb" "$WORK/kernel-sysroot"
}
fetch_kernel_image

VMLINUZ=$WORK/kernel-sysroot/boot/vmlinuz-$GUEST_ABI
[ -f "$VMLINUZ" ] || { echo "no $VMLINUZ in the extracted package" >&2; exit 1; }
cp "$VMLINUZ" "$HERE/vmlinuz"

# Debian ships the modules under /usr/lib/modules since usrmerge; this
# looked only in /lib/modules, which trixie's kernel packages do not
# have, so MODDIR came back empty and every later step found nothing.
# Both are accepted, so an older package still works -- but it is this
# ABI's tree either way, not whichever one find happened to list first.
MODDIR=""
for d in "$WORK/kernel-sysroot/usr/lib/modules/$GUEST_ABI" \
         "$WORK/kernel-sysroot/lib/modules/$GUEST_ABI"; do
    [ -d "$d" ] && MODDIR=$d && break
done
if [ -z "$MODDIR" ]; then
    echo "no $GUEST_ABI module tree in the extracted kernel package" >&2
    exit 1
fi
STOCK_MODS="virtio_dma_buf.ko drm.ko drm_kms_helper.ko drm_shmem_helper.ko virtio-gpu.ko"

collect_stock_modules() {
    local dest=$1
    mkdir -p "$dest"
    local mod
    for mod in $STOCK_MODS; do
        local path
        path=$(find "$MODDIR" -name "${mod}*" | head -1 || true)
        [ -n "$path" ] || { echo "module $mod not found under $MODDIR" >&2; exit 1; }
        case $path in
            *.xz) cp "$path" "$dest/${mod}.xz" ;;
            # --check=crc32 --lzma2=dict=1MiB are what the kernel's own
            # scripts/Makefile.modinst uses, and what the in-kernel xz
            # decompressor will accept: plain `xz -c` output (CRC64)
            # fails module load with "decompression failed with status 6",
            # which reaches init.c as a bare EINVAL.
            *) xz -c --check=crc32 --lzma2=dict=1MiB "$path" > "$dest/${mod}.xz" ;;
        esac
    done
}

# 3. Rebuild virtio-gpu.ko with ignore_damage_clips recalculated on
# every atomic_check, matching the fix upstream later took for
# virtio-gpu alone (drm-misc-next a9cc9905ddb7). This is a *different*,
# narrower fix than the DRM-core one this project carries in
# upstream/linux/series/v1/ (which fixes every driver, not just
# virtio-gpu, by clearing the flag in
# __drm_atomic_helper_plane_duplicate_state()); the qemu rig's
# "-fixed" initrds predate that series and were the first prototype of
# the same underlying bug. Keeping both is deliberate: this one
# isolates the qemu-side measurement from the kernel series' own
# build, and upstream/linux/rig/build-module.sh rebuilds the DRM-core
# fix separately for the A/B/C comparison in
# upstream/linux/results/.
#
# The source scratchpad's kdebs/ (linux-headers + linux-kbuild for the
# same Debian kernel version) and ksys/ (those debs extracted) show
# this was done by building an out-of-tree module against the
# running kernel's headers. Reconstructing the exact one-line diff to
# virtio-gpu's atomic_check was not attempted here -- the diff was not
# preserved in the scratchpad in a form distinct from the DRM-core
# patch already carried in upstream/linux/series/v1/, so this step is
# left as a documented manual one rather than guessed at:
#
#   1. apt-get download / snapshot.debian.org the matching
#      linux-headers-<ver>+deb13-amd64, linux-headers-<ver>+deb13-common
#      and linux-kbuild-<ver>+deb13 packages, dpkg-deb -x each into a
#      sysroot (e.g. $WORK/kernel-headers-sysroot).
#   2. Check out the matching kernel source (the v<ver> tag in
#      https://git.kernel.org/pub/scm/linux/kernel/git/stable/linux.git;
#      upstream/linux/config.yaml's base_sha is a drm-misc-next commit,
#      not the guest's kernel), edit
#      drivers/gpu/drm/virtio/virtgpu_plane.c's atomic_check so it
#      recalculates ignore_damage_clips every time instead of only on
#      an fb change (this is what a9cc9905ddb7 does upstream; use it
#      as the reference once available on the target branch).
#   3. make -C "$WORK/kernel-headers-sysroot/usr/src/linux-headers-<ver>+deb13-amd64" \
#        M=$(pwd)/drivers/gpu/drm/virtio modules
#   4. Copy the resulting virtio-gpu.ko in place of the stock one
#      before running collect_stock_modules for the "-fixed" initrds.
echo "guest/build.sh: step 3 (rebuilding a fixed virtio-gpu.ko) is a documented manual step, see the comment above it" >&2

# 4. Assemble each initrd: /init plus /m/<module>.ko.xz.
make_initrd() {
    local init=$1 moddir=$2 out=$3
    local stage
    stage=$(mktemp -d)
    cp "$WORK/$init" "$stage/init"
    chmod 755 "$stage/init"
    mkdir -p "$stage/m"
    cp "$moddir"/*.ko.xz "$stage/m/"
    # --quiet drops cpio's "NNN blocks" chatter while keeping its real
    # diagnostics, which the old 2>/dev/null discarded along with it.
    (cd "$stage" && find . | cpio -o -H newc --quiet | gzip -9) > "$HERE/$out"
    rm -rf "$stage"
}

collect_stock_modules "$WORK/mods-stock"
make_initrd init "$WORK/mods-stock" initrd.gz
make_initrd init2 "$WORK/mods-stock" initrd2.gz

if [ -d "$WORK/mods-fixed" ]; then
    make_initrd init "$WORK/mods-fixed" initrd-fixed.gz
    make_initrd init2 "$WORK/mods-fixed" initrd2-fixed.gz
else
    echo "guest/build.sh: $WORK/mods-fixed not populated (see step 3); skipping initrd-fixed.gz / initrd2-fixed.gz" >&2
fi
