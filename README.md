# iwrt-x86-build

Personal CI for **iwrt**: official ImmortalWrt **x86_64 generic ext4-combined-efi**
ImageBuilder builds on a PVE VM.

## Key idea

- Use the official `downloads.immortalwrt.org` ImageBuilder of a fixed stable version.
- **Official default packages are not listed here**: ImageBuilder always adds
  `DEFAULT_PACKAGES` + profile packages + kernel automatically.
- `extra-packages.txt` = packages to add beyond the ImageBuilder default set (currently
  212: 202 installed packages not in the official release manifest such as
  zerotier/tailscale/openclash/etc., plus 10 packages present in the official release
  manifest but not in the ImageBuilder default set: attendedsysupgrade-common, grub2,
  grub2-efi, luci-app-attendedsysupgrade, luci-i18n-attendedsysupgrade-zh-cn,
  luci-i18n-firewall-zh-cn, luci-i18n-package-manager-zh-cn, owut, rpcd-mod-rpcsys,
  ucode-mod-uclient).
- `must-keep.txt` = empty by default. Only put official-default packages that might be
  removed by upstream but must be kept; currently none.
- `assert/forbidden.txt` = empty by default (optional build assertion for packages the
  user explicitly removed; not a ban on official defaults).
- Fixed **128 MiB boot partition + 3967 MiB rootfs**:
  - `CONFIG_TARGET_KERNEL_PARTSIZE=128` (set in the ImageBuilder `.config`)
  - `ROOTFS_PARTSIZE=3967` (passed to `make image`)
  - GPT layout: p1 `512..262655` (262144 sectors = 128 MiB),
    p2 `262656..8387071` (8124416 sectors = 3967 MiB), p128 `34..511` (BIOS boot).
  - Total image is still `4,294,213,120` bytes (uncompressed), fitting the
    **4,294,967,296-byte** (4 GiB) iwrt disk. The 128 MiB `/boot` gives ~120 MiB
    free, enough for the ~29 MB full config backup (including `/etc/openclash`).
- Only `ext4-combined-efi.img.gz` (plus its manifest) is published; ISO/QCOW2/VDI/VMDK/VHDX
  outputs are disabled in the ImageBuilder `.config`.
- Image suffix: `rootfs4gfit128`.

## Triggers

- `workflow_dispatch`: `version` = `latest` or explicit e.g. `25.12.2`; manual always builds.
- `schedule`: Monday 03:00 CST. Reads `stable_version` from
  `https://downloads.immortalwrt.org/.versions.json`; builds only when no release with
  tag prefix `iwrt-x86-<version>-` exists yet.

## What the workflow does

1. Gate (`scripts/gate.py`) decides version/should-build.
2. Downloads official `immortalwrt-imagebuilder-<version>-x86-64.Linux-x86_64.tar.zst`,
   verifies its sha256 against the target `sha256sums`, and downloads the official
   default manifest `immortalwrt-<version>-x86-64.manifest`.
3. Extracts, disables optional non-disk outputs in `.config`, sets
   `CONFIG_TARGET_KERNEL_PARTSIZE=128` and `CONFIG_TARGET_ROOTFS_PARTSIZE=3967`, runs:
   `make image PROFILE=generic ROOTFS_PARTSIZE=3967 PACKAGES="$(extra-packages.txt) $(must-keep.txt)" EXTRA_IMAGE_NAME=rootfs4gfit128`
4. `scripts/verify.py`:
   - validates the configured arithmetic first: kernel sectors = 128*2048,
     rootfs sectors = 3967*2048, p2 start = 512 + kernel sectors, partition end
     <= 4,294,967,296 bytes;
   - expected manifest = official release manifest ∪ extra-packages ∪ must-keep;
     asserts every expected package is present and nothing unexpected is present
     (no fixed manifest count);
   - forbidden packages (if any) absent; required packages present;
   - GPT layout: p1 `512..262655` (128 MiB), p2 `262656..8387071` (3967 MiB),
     p128 `34..511` (BIOS boot);
   - uncompressed image <= 4,294,967,296 bytes and >= partition end;
   - sha256 matches ImageBuilder's `sha256sums`.
5. Publishes a GitHub Release with `img.gz`, `.manifest`, `SHA256SUMS.txt`.

## Flashing (manual, on iwrt)

- First time from the current iwrt layout (4063 or old 4064.75): partition table differs
  -> sysupgrade (LuCI → System → Backup/Flash Firmware, upload the `.img.gz`,
  **keep settings** checked) does a **full-disk write** once: 128 MiB boot + 3967 MiB rootfs.
  `do_stage2` writes the new image first and then copies the config backup to the new
  `/boot` (128 MiB), so the ~29 MB backup fits.
- Afterwards every image built with the same 128/3967 setting has the identical
  partition table; sysupgrade (save_partitions=1 default) writes kernel/rootfs partitions
  in place and restores config. No data disk, small-flash mode, keep.d or rc.local hacks
  are needed; `/etc/openclash` stays on the rootfs.
- The CI **does not** flash the VM; it only builds/verifies/publishes the image.
- Official ASU/owut is a different path: official x86 images keep the default 32 MiB
  boot partition, so a full ~29 MB backup would not fit there; ASU also has a 600 s
  worker timeout (4064/2048 timed out; 1024 succeeded). To go back to an official
  32 MiB-boot image, slim the backup first or flash without keep-settings and restore
  a manually saved backup via Web upload (`/tmp`).

## Maintain

- Add/remove your extra packages: edit `extra-packages.txt` (one per line).
- Add an official-default package that must survive upstream removal: edit `must-keep.txt`.
- Official default additions/removals are followed automatically; if an extra or
  must-keep package disappears/renames upstream, the build fails and needs updating.
- If a future ImageBuilder changes partition layout, verify.py fails and no release is
  published — inspect and update builder.json only after checking the VM disk layout.
- Keep `kernel_partsize_mb + rootfs_partsize_mb` within the 4 GiB disk; verify.py checks
  the arithmetic and the actual GPT before publishing.
