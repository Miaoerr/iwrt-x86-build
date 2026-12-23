#!/usr/bin/env bash
# Build an official ImmortalWrt x86_64 ImageBuilder image with a fixed 128 MiB boot
# partition and 3967 MiB rootfs (total image still fits the 4 GiB iwrt disk).
set -euo pipefail

VERSION="$1"
CFG_FILE="${GITHUB_WORKSPACE:-.}/builder.json"
ROOT="${GITHUB_WORKSPACE:-.}"

read_cfg() {
  python3 - "$CFG_FILE" "$1" <<'PY'
import json,sys
c=json.load(open(sys.argv[1]))
print(c[sys.argv[2]])
PY
}

KERNEL_PARTSIZE=$(read_cfg kernel_partsize_mb)
ROOTFS_PARTSIZE=$(read_cfg rootfs_partsize_mb)
EXTRA_NAME=$(read_cfg image_suffix)

BASE="https://downloads.immortalwrt.org/releases/${VERSION}/targets/x86/64"
WORK="${ROOT}/work"
IB_TAR="immortalwrt-imagebuilder-${VERSION}-x86-64.Linux-x86_64.tar.zst"
IB_DIR="immortalwrt-imagebuilder-${VERSION}-x86-64.Linux-x86_64"

rm -rf "$WORK"
mkdir -p "$WORK/tmp" "$WORK/home"
cd "$WORK"

echo "== download ImageBuilder ${VERSION} =="
curl -fsSL --retry 3 -o "$IB_TAR" "$BASE/$IB_TAR"
curl -fsSL --retry 3 -o sha256sums "$BASE/sha256sums"
curl -fsSL --retry 3 -o official.manifest "$BASE/immortalwrt-${VERSION}-x86-64.manifest"

echo "== verify ImageBuilder sha256 =="
awk -v f="$IB_TAR" '$2==("*" f) || $2==f {print $1"  "f}' sha256sums > ib.sha256
cat ib.sha256
sha256sum -c ib.sha256

echo "== extract =="
tar --zstd -xf "$IB_TAR"
echo "$IB_DIR" > ibdir.txt

cd "$IB_DIR"
# We only need disk images; ISO/qcow/vdi/vmdk/vhdx require extra tools and are large.
sed -i -E 's/^CONFIG_(ISO_IMAGES|QCOW2_IMAGES|VDI_IMAGES|VMDK_IMAGES|VHDX_IMAGES)=y/# CONFIG_\1_IMAGES is not set/' .config

# ImageBuilder's `make image` only forwards ROOTFS_PARTSIZE; the kernel/boot
# partition size must be set in the ImageBuilder .config.
if grep -q '^CONFIG_TARGET_KERNEL_PARTSIZE=' .config; then
  sed -i "s/^CONFIG_TARGET_KERNEL_PARTSIZE=.*/CONFIG_TARGET_KERNEL_PARTSIZE=${KERNEL_PARTSIZE}/" .config
else
  echo "CONFIG_TARGET_KERNEL_PARTSIZE=${KERNEL_PARTSIZE}" >> .config
fi
if grep -q '^CONFIG_TARGET_ROOTFS_PARTSIZE=' .config; then
  sed -i "s/^CONFIG_TARGET_ROOTFS_PARTSIZE=.*/CONFIG_TARGET_ROOTFS_PARTSIZE=${ROOTFS_PARTSIZE}/" .config
else
  echo "CONFIG_TARGET_ROOTFS_PARTSIZE=${ROOTFS_PARTSIZE}" >> .config
fi
echo "== partition config =="
grep -E '^CONFIG_TARGET_(KERNEL|ROOTFS)_PARTSIZE=' .config

export TMPDIR="$WORK/tmp"
export HOME="$WORK/home"
EXTRA_PKGS="$(awk 'NF && $1 !~ /^#/ {printf "%s ", $1}' "${ROOT}/extra-packages.txt")"
MUST_KEEP="$(awk 'NF && $1 !~ /^#/ {printf "%s ", $1}' "${ROOT}/must-keep.txt")"
PKGS="${EXTRA_PKGS} ${MUST_KEEP}"
echo "extra packages: $(wc -w <<< "$EXTRA_PKGS"), must-keep: $(wc -w <<< "$MUST_KEEP")"

echo "== make image: PROFILE=generic KERNEL_PARTSIZE=${KERNEL_PARTSIZE} ROOTFS_PARTSIZE=${ROOTFS_PARTSIZE} EXTRA_IMAGE_NAME=${EXTRA_NAME} =="
set +e
make image PROFILE="generic" ROOTFS_PARTSIZE="${ROOTFS_PARTSIZE}" PACKAGES="${PKGS}" EXTRA_IMAGE_NAME="${EXTRA_NAME}" > "$WORK/build.log" 2>&1
rc=$?
set -e
tail -n 25 "$WORK/build.log" || true
if [ $rc -ne 0 ]; then
  echo "build failed (rc=$rc); last 120 log lines:"
  tail -n 120 "$WORK/build.log" || true
  exit $rc
fi
echo "build finished OK"
