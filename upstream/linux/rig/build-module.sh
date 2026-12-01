#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build drm_kms_helper.ko against the guest kernel's own ABI, once
# stock and once with series/v1's patch applied, and wrap each in an
# initrd, for run-trace.sh's A (stock)/B (rebuilt, unpatched)/C
# (rebuilt, patched) comparison -- see ../results/ for what that
# comparison found and ../README.md for the whole rig.
#
# Run ../../qemu/rig/guest/build.sh first: this script takes the guest
# /init and the stock module set from its $WORK (guest/.build), and
# builds against the kernel version that built, so the rebuilt module's
# vermagic matches the vmlinuz run-trace.sh boots.
#
# Outputs, all in this directory:
#   drm_kms_helper-stock.ko, drm_kms_helper-fix.ko
#   initrd-rebuilt-unfixed.gz  (run-trace.sh's B)
#   initrd-rebuilt-fixed.gz    (run-trace.sh's C)
#
# Host prerequisites: gcc-14 (Debian trixie's default; the headers
# package pins CC to x86_64-linux-gnu-gcc-14 in .kernelvariables),
# make, bc, bison, flex, rsync, libelf-dev, libssl-dev, cpio, xz,
# dpkg-deb, patch, and apt-get download reaching a Debian mirror.
# Needs about 1 GB in $WORK. Most of a first run is fetching the
# 154 MB linux-source package; the two module builds are about ten
# seconds each on 16 cores. ../README.md's "Running the rig" has the
# measured figures and is the one to keep current.
#
# Env overrides:
#   DEBIAN_KERNEL_VERSION  Debian kernel package version to build
#                          against. Default: whatever
#                          ../../qemu/rig/guest/build.sh last built,
#                          read from its .build; failing that,
#                          6.12.118-1. It must be a version whose
#                          linux-headers/linux-kbuild/linux-source
#                          packages are still in the archive, which the
#                          original measurement's 6.12.101-1 no longer
#                          is (nor is it on snapshot.debian.org's
#                          "latest", being a security update) -- see
#                          ../README.md for how to pick one.
#   GUEST_BUILD            the directory ../../qemu/rig/guest/build.sh
#                          used as its own WORK, holding the guest
#                          /init, mods-stock and kernel-sysroot
#                          (default $QEMU_RIG/guest/.build). Needed
#                          only when that script was run with a
#                          non-default WORK.
#   QEMU_RIG               the qemu rig holding the guest (default
#                          ../../qemu/rig).
#   WORK                   scratch directory (default: ./.build).
#   JOBS                   make -j (default: nproc).
#
# pipefail matters here: make_initrd's find|cpio|gzip would otherwise
# report the exit status of gzip alone, and a cpio that failed halfway
# would leave a short but perfectly valid .gz that only shows up as a
# guest which does not boot.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
QEMU_RIG=${QEMU_RIG:-$HERE/../../qemu/rig}
GUEST_BUILD=${GUEST_BUILD:-$QEMU_RIG/guest/.build}
WORK=${WORK:-$HERE/.build}
JOBS=${JOBS:-$(nproc)}

if [ ! -x "$GUEST_BUILD/init" ] || [ ! -d "$GUEST_BUILD/mods-stock" ]; then
    echo "$GUEST_BUILD has no init / mods-stock: run $QEMU_RIG/guest/build.sh first" >&2
    exit 1
fi

# The guest's kernel version decides everything else: a module whose
# vermagic does not match the booted vmlinuz is rejected by the
# guest's finit_module(), which passes no ignore-vermagic flag.
if [ -z "${DEBIAN_KERNEL_VERSION:-}" ]; then
    # The vmlinuz run-trace.sh will boot decides the ABI, because that
    # is the thing the rebuilt module's vermagic has to match.
    # $GUEST_BUILD persists between runs and can hold several kernels'
    # packages, so the newest deb there is not necessarily the one whose
    # vmlinuz is in place; `file` reads the version out of the image.
    # Highest version in $GUEST_BUILD is the fallback for a guest built
    # before this, or a vmlinuz `file` cannot read.
    abi=$(file -b "$QEMU_RIG/guest/vmlinuz" 2>/dev/null \
            | sed -n 's/.*version \([^ ]*\) .*/\1/p')
    deb=""
    if [ -n "$abi" ]; then
        deb=$(find "$GUEST_BUILD" -maxdepth 1 \
                   -name "linux-image-${abi}_*_amd64.deb" | head -1 || true)
    fi
    if [ -z "$deb" ]; then
        deb=$(find "$GUEST_BUILD" -maxdepth 1 \
                   -name 'linux-image-*_amd64.deb' | sort -V | tail -1 || true)
    fi
    if [ -n "$deb" ]; then
        DEBIAN_KERNEL_VERSION=$(basename "$deb" | sed 's/.*_\(.*\)_amd64\.deb/\1/')
        echo "building against the guest's kernel, $DEBIAN_KERNEL_VERSION"
    else
        DEBIAN_KERNEL_VERSION=6.12.118-1
    fi
fi
KVER=${DEBIAN_KERNEL_VERSION%-*}
ABI=${KVER}+deb13
mkdir -p "$WORK"

# Sanity-check it against the module tree guest/build.sh actually
# unpacked, rather than discovering the mismatch as an unhelpful
# "Invalid argument" from the guest's module load.
if [ -d "$GUEST_BUILD/kernel-sysroot" ]; then
    # Ask whether this ABI's tree is there, rather than listing the
    # trees and comparing the first: both /usr/lib/modules (usrmerge)
    # and /lib/modules (older packages) are accepted, and a $WORK
    # reused across versions holds a tree per kernel, so "the first
    # one" is neither this build's nor necessarily the guest's.
    have_tree=no
    for d in "$GUEST_BUILD/kernel-sysroot/usr/lib/modules/${ABI}-amd64" \
             "$GUEST_BUILD/kernel-sysroot/lib/modules/${ABI}-amd64"; do
        [ -d "$d" ] && have_tree=yes && break
    done
    if [ "$have_tree" != yes ]; then
        echo "no ${ABI}-amd64 module tree in $GUEST_BUILD/kernel-sysroot," >&2
        echo "so the guest was not built for the kernel this would build" >&2
        echo "against; rerun $QEMU_RIG/guest/build.sh with" >&2
        echo "DEBIAN_KERNEL_VERSION=$DEBIAN_KERNEL_VERSION" >&2
        exit 1
    fi
fi

# 1. Fetch the guest kernel's headers, kbuild and source packages.
#
# The headers and kbuild packages are what make the rebuilt module
# loadable in the guest: their include/generated/utsrelease.h gives the
# right vermagic, and their Module.symvers gives the same symbol CRCs
# Debian's own build used, so CONFIG_MODVERSIONS is satisfied against
# the stock drm.ko already loaded. Building from a vanilla linux.git
# checkout instead -- which this script used to do, by cloning the
# whole stable tree -- risks neither matching.
#
# linux-source-<major.minor> carries the Debian-patched tree Debian
# built from, as a single 154 MB .deb, so there is no clone here.
#
# Every package is pinned to $DEBIAN_KERNEL_VERSION. Unpinned,
# `apt-get download linux-source-6.12` takes the mirror's candidate,
# which after a point release is a different kernel from the headers:
# the module still loads, because vermagic comes from the headers, but
# it is no longer the kernel the measurement claims to be about. The
# paths of the four fetched packages are collected in $DEBS so the
# unpack step can use exactly them -- $WORK persists between runs, and
# globbing it would hand dpkg-deb both versions' packages after
# $DEBIAN_KERNEL_VERSION changes. Each linux-source deb holds its
# tarball at the same path, so whichever unpacked last would silently
# decide which kernel's DRM sources got built.
DEBS=()
fetch() {
    local pkg=$1 arch=$2
    local deb="$WORK/${pkg}_${DEBIAN_KERNEL_VERSION}_${arch}.deb"
    if [ -f "$deb" ]; then
        DEBS+=("$deb")
        return
    fi
    # apt-get download writes to the current directory and ignores
    # Dir::Cache::archives, which is the bug ../../qemu/rig/guest/build.sh
    # and ../../qemu/rig/sysroot/build.sh both had: cd first.
    if (cd "$WORK" && apt-get download "${pkg}=${DEBIAN_KERNEL_VERSION}"); then
        # Assert rather than trust: a download that produced some other
        # filename is a pin that did not hold, and is worth failing on
        # here rather than building something mislabelled.
        if [ -f "$deb" ]; then
            DEBS+=("$deb")
            return
        fi
        echo "apt-get download $pkg=$DEBIAN_KERNEL_VERSION left no $deb" >&2
        exit 1
    fi
    cat >&2 <<EOF

apt-get download $pkg failed. Its version is probably no longer in the
archive: Debian keeps only the current linux-headers/linux-kbuild/
linux-source for a release, and snapshot.debian.org's "latest" does not
carry superseded security updates either. Pick a version whose whole set
is present and pass it to both scripts, e.g.

  apt-cache search --names-only '^linux-headers-6\.12.*deb13-amd64\$'
  DEBIAN_KERNEL_VERSION=<ver> ../../qemu/rig/guest/build.sh
  DEBIAN_KERNEL_VERSION=<ver> $0

EOF
    exit 1
}
fetch "linux-headers-${ABI}-amd64" amd64
fetch "linux-headers-${ABI}-common" all
fetch "linux-kbuild-${ABI}" amd64
fetch "linux-source-${KVER%.*}" all

SYSROOT=$WORK/sysroot
rm -rf "$SYSROOT"
mkdir -p "$SYSROOT"
for deb in "${DEBS[@]}"; do
    dpkg-deb -x "$deb" "$SYSROOT"
done
KDIR=$SYSROOT/usr/src/linux-headers-${ABI}-amd64

# 2. The flavour package's Makefile is one line that includes the
# -common package's Makefile by absolute path (/usr/src/...), which is
# only right when the packages are installed rather than unpacked into
# a sysroot. Point it at the sysroot instead -- the other path in there,
# the scripts -> ../../lib/linux-kbuild-*/scripts symlink, is already
# relative and resolves inside the sysroot on its own.
sed -i "s|^include /usr/src/|include $SYSROOT/usr/src/|" "$KDIR/Makefile"

# 3. Unpack just the DRM sources from the Debian source tarball. The
# include/drm headers the build uses come from $KDIR, not from here;
# these are only the .c files (and drivers/gpu/drm's own internal
# headers) that drm_kms_helper is built from.
SRC=$WORK/linux-source-${KVER%.*}
rm -rf "$SRC"
tar -C "$WORK" -xJf "$SYSROOT/usr/src/linux-source-${KVER%.*}.tar.xz" \
    "linux-source-${KVER%.*}/drivers/gpu/drm" \
    "linux-source-${KVER%.*}/include/drm"
DRM=$SRC/drivers/gpu/drm

# 4. Build drm_kms_helper.ko alone, as an external module against
# $KDIR. drivers/gpu/drm's own Makefile cannot be used as-is for that:
# it would descend into every GPU driver's subdirectory. Kbuild prefers
# a Kbuild file over a Makefile, so drop in one that keeps only the
# drm_kms_helper object list, lifted from the Makefile rather than
# copied, so it tracks whatever the kernel being built says.
# shellcheck disable=SC2016  # matching a literal $(CONFIG_...) is the point
awk '/^drm_kms_helper-y :=/,/^obj-\$\(CONFIG_DRM_KMS_HELPER\)/' \
    "$DRM/Makefile" \
    | sed 's/^obj-$(CONFIG_DRM_KMS_HELPER).*/obj-m += drm_kms_helper.o/' \
    > "$DRM/Kbuild"
grep -q '^obj-m' "$DRM/Kbuild" || {
    echo "could not lift the drm_kms_helper object list out of $DRM/Makefile" >&2
    exit 1
}

# CONFIG_DEBUG_INFO_BTF_MODULES= switches off the per-module BTF step,
# which otherwise needs pahole (Debian's dwarves package, and root to
# install it) and produces nothing this rig uses. Installing dwarves
# and dropping the override works too.
build_module() {
    local label=$1
    make -C "$KDIR" M="$DRM" modules -j"$JOBS" CONFIG_DEBUG_INFO_BTF_MODULES=
    # Stock Debian modules ship stripped; the debug info is 6 MB an
    # initrd does not need.
    strip --strip-debug -o "$HERE/drm_kms_helper-$label.ko" "$DRM/drm_kms_helper.ko"
}

build_module stock

# `patch`, not `git am`: this is Debian's tree, not the series' base
# (../config.yaml's base_sha is a drm-misc-next commit), so both hunks
# land with an offset. The include/drm/drm_plane.h hunk is kernel-doc
# only and the build does not read that copy of the header anyway.
(cd "$SRC" && patch -p1 --no-backup-if-mismatch < "$HERE/../series/v1/"0001-*.patch)
grep -q 'ignore_damage_clips = false' "$DRM/drm_atomic_state_helper.c" || {
    echo "the patch did not reach $DRM/drm_atomic_state_helper.c" >&2
    exit 1
}
build_module fix

# The grep above proves the source changed; this proves the object did.
# Both builds share one object directory and rely on make noticing the
# patched drm_atomic_state_helper.c, so a rebuild that was skipped --
# preserved mtime, clock skew, a future patch touching only a header
# this build does not read -- would leave B and C identical and the
# comparison would report no effect, which is the one failure that
# looks like an answer rather than an error.
if cmp -s "$HERE/drm_kms_helper-stock.ko" "$HERE/drm_kms_helper-fix.ko"; then
    echo "drm_kms_helper-fix.ko is identical to the stock one:" >&2
    echo "the second build did not pick up series/v1's patch" >&2
    exit 1
fi

# 5. Wrap each in an initrd: the guest's /init plus /m/<module>.ko.xz,
# the stock set from the qemu rig with our drm_kms_helper swapped in.
#
# --check=crc32 --lzma2=dict=1MiB are what the kernel's own
# scripts/Makefile.modinst uses, and are not optional: the in-kernel xz
# decompressor rejects plain `xz -c` output (CRC64) with "decompression
# failed with status 6", which reaches the guest's /init as nothing more
# informative than EINVAL from finit_module().
make_initrd() {
    local label=$1 out=$2
    local mods=$WORK/mods-$label stage
    rm -rf "$mods"
    mkdir -p "$mods"
    cp "$GUEST_BUILD/mods-stock/"*.ko.xz "$mods/"
    xz -c --check=crc32 --lzma2=dict=1MiB "$HERE/drm_kms_helper-$label.ko" \
        > "$mods/drm_kms_helper.ko.xz"

    stage=$(mktemp -d)
    cp "$GUEST_BUILD/init" "$stage/init"
    chmod 755 "$stage/init"
    mkdir -p "$stage/m"
    cp "$mods/"*.ko.xz "$stage/m/"
    # --quiet drops cpio's "NNN blocks" chatter but keeps its real
    # diagnostics, which the old 2>/dev/null discarded along with it.
    (cd "$stage" && find . | cpio -o -H newc --quiet | gzip -9) > "$HERE/$out"
    rm -rf "$stage"
}
make_initrd stock initrd-rebuilt-unfixed.gz
make_initrd fix initrd-rebuilt-fixed.gz

cat <<EOF

Built, for Debian $DEBIAN_KERNEL_VERSION (${ABI}-amd64):
  $HERE/drm_kms_helper-stock.ko  -> $HERE/initrd-rebuilt-unfixed.gz
  $HERE/drm_kms_helper-fix.ko    -> $HERE/initrd-rebuilt-fixed.gz

Now run the three traces (see ../README.md):
  $HERE/run-trace.sh A-debian-stock $QEMU_RIG/guest/initrd.gz
  $HERE/run-trace.sh B-rebuilt-unfixed $HERE/initrd-rebuilt-unfixed.gz
  $HERE/run-trace.sh C-rebuilt-fixed $HERE/initrd-rebuilt-fixed.gz
EOF
