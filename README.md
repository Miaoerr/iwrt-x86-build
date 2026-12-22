# iwrt-x86-build

Personal CI for **iwrt**: official ImmortalWrt **x86_64 generic ext4-combined-efi**
ImageBuilder builds on a PVE VM.

## Key idea

- Use the official `downloads.immortalwrt.org` ImageBuilder of a fixed stable version.
- Fixed `ROOTFS_PARTSIZE=4063` (MiB): the generated whole-disk image is
  `4,294,213,120` bytes (uncompressed), which fits the existing **4,294,967,296-byte**
  (4 GiB) iwrt disk. (`4064` produces 4,295,261,696 bytes and does NOT fit!)
- Package list = `pkgs-all.txt` (439 packages exported from iwrt's
  `apk list --installed --quiet`, minus the two `luci-app-argon-config` packages
  that are no longer in the official feed).
- Only `ext4-combined-efi.img.gz` (plus its manifest) is published; ISO/QCOW2/VDI/VMDK/VHDX
  outputs are disabled in the ImageBuilder `.config`.

## Triggers

- `workflow_dispatch`: `version` = `latest` or explicit e.g. `25.12.2`; manual always builds.
- `schedule`: Monday 03:00 CST. Reads `stable_version` from
  `https://downloads.immortalwrt.org/.versions.json`; builds only when no release with
  tag prefix `iwrt-x86-<version>-` exists yet.

## What the workflow does

1. Gate (`scripts/gate.py`) decides version/should-build.
2. Downloads official `immortalwrt-imagebuilder-<version>-x86-64.Linux-x86_64.tar.zst`,
   verifies its sha256 against the target `sha256sums`.
3. Extracts, disables optional non-disk outputs in `.config`, runs:
   `make image PROFILE=generic ROOTFS_PARTSIZE=4063 PACKAGES="$(cat pkgs-all.txt)" EXTRA_IMAGE_NAME=rootfs4gfit`
4. `scripts/verify.py`:
   - manifest: required packages present (`luci-app-openclash`, its deps, tailscale, zerotier, …),
     forbidden packages absent (passwall, AdGuardHome, MosDNS, SmartDNS, Lucky, EasyTier,
     vlmcsd, wireguard, cups, cpufreq, argon-config pair, xray-core/chinadns-ng/dns2socks/ipt2socks/geo2txt/geoview),
     count = 439, all requested packages present;
   - gzip trailer/uncompressed size = 4,294,213,120 bytes (≤ 4,294,967,296);
   - GPT layout: p1 512..66047 (32 MiB), p2 66048..8387071 (8,321,024 sectors = 4063 MiB), p128 34..511 (BIOS boot);
   - sha256 matches ImageBuilder's `sha256sums`.
5. Publishes a GitHub Release with `img.gz`, `.manifest`, `SHA256SUMS.txt`.

## Flashing (manual, on iwrt)

- First time from the current iwrt layout: current sda2 ends at sector 8388574 vs image
  8387071 => partition table differs -> sysupgrade (LuCI → System → Backup/Flash Firmware,
  upload the `.img.gz`, **keep settings** checked) does a **full-disk write** once:
  32 MiB boot + 4063 MiB rootfs; `/etc` config is restored from sysupgrade backup.
- Afterwards every image built with the same `ROOTFS_PARTSIZE=4063` has the identical
  partition table; sysupgrade (save_partitions=1 default) writes kernel/rootfs partitions
  in place and restores config.
- The CI **does not** flash the VM; it only builds/verifies/publishes the image.
- Official ASU/owut is a different path: ASU max is 4096 MB but its worker has a 600 s
  timeout (4064/2048 timed out; 1024 succeeded), so 4063 cannot currently be built there.
  ASU also fails if packages outside official feeds are installed.

## Maintain

- Add/remove packages: edit `pkgs-all.txt` (names as from `apk list --installed --quiet`).
- If a future ImageBuilder changes partition layout, verify.py fails and no release is
  published — inspect and update builder.json only after checking the VM disk layout.

## Current artifacts from the debian11 validation

Not in this repo (2.8 GB); they live on debian11 under
`/usr/local/iwrt-build/immortalwrt-imagebuilder-25.12.2-x86-64.Linux-x86_64/bin/targets/x86/64/`.
