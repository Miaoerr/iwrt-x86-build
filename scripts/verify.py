#!/usr/bin/env python3
"""Verify the ImageBuilder result for iwrt and stage release assets."""
import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import struct
import sys


def read_names(path):
    out = []
    for line in open(path, encoding="utf-8"):
        line = line.split("#", 1)[0].strip()
        if line:
            out.extend(line.split())
    return out


def main():
    version = sys.argv[1]
    root = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
    cfg = json.load(open(os.path.join(root, "builder.json")))
    work = os.path.join(root, "work")
    ibdir = open(os.path.join(work, "ibdir.txt")).read().strip()
    fwdir = os.path.join(work, ibdir, "bin", "targets", "x86", "64")
    img_name = f"immortalwrt-{version}-{cfg['image_suffix']}-x86-64-generic-ext4-combined-efi.img.gz"
    img_path = os.path.join(fwdir, img_name)
    man_name = f"immortalwrt-{version}-{cfg['image_suffix']}-x86-64-generic.manifest"
    man_path = os.path.join(fwdir, man_name)

    errors = []
    required = read_names(os.path.join(root, "assert", "required.txt"))
    forbidden = read_names(os.path.join(root, "assert", "forbidden.txt"))
    extra = read_names(os.path.join(root, "extra-packages.txt"))
    must_keep = read_names(os.path.join(root, "must-keep.txt"))
    official_path = os.path.join(work, "official.manifest")
    official_names = set()
    if not os.path.isfile(official_path):
        errors.append(f"official manifest not found: {official_path}")
    else:
        official_names = {l.split()[0] for l in open(official_path, encoding="utf-8") if l.strip()}

    # Validate the configured partition arithmetic before trusting the image.
    # x86 GPT layout: p1 starts at 512, p2 starts right after p1, and the
    # whole image (including metadata) must fit the 4 GiB target disk.
    try:
        kp_mb = int(cfg["kernel_partsize_mb"])
        rp_mb = int(cfg["rootfs_partsize_mb"])
        if cfg["expected_kernel_sectors"] != kp_mb * 2048:
            errors.append(f"kernel sectors {cfg['expected_kernel_sectors']} != {kp_mb} MiB * 2048")
        if cfg["expected_rootfs_sectors"] != rp_mb * 2048:
            errors.append(f"rootfs sectors {cfg['expected_rootfs_sectors']} != {rp_mb} MiB * 2048")
        if cfg["expected_rootfs_start"] != cfg["expected_boot_start"] + cfg["expected_kernel_sectors"]:
            errors.append("expected_rootfs_start != expected_boot_start + expected_kernel_sectors")
        end_sector = cfg["expected_rootfs_start"] + cfg["expected_rootfs_sectors"]
        if end_sector * 512 > cfg["max_image_bytes"]:
            errors.append(f"partition end {end_sector * 512} exceeds disk {cfg['max_image_bytes']}")
        print(f"configured layout: boot={kp_mb} MiB ({cfg['expected_kernel_sectors']} sectors), "
              f"rootfs={rp_mb} MiB ({cfg['expected_rootfs_sectors']} sectors), "
              f"p2_start={cfg['expected_rootfs_start']}, end_sector={end_sector}, "
              f"end_bytes={end_sector * 512}, disk={cfg['max_image_bytes']}")
    except KeyError as e:
        errors.append(f"builder.json missing key: {e}")

    # manifest
    if not os.path.isfile(man_path):
        errors.append(f"manifest not found: {man_path}")
        man_names = set()
    else:
        man_names = {l.split(" - ", 1)[0].strip() for l in open(man_path, encoding="utf-8") if l.strip()}
    for p in required:
        if p not in man_names:
            errors.append(f"manifest missing required package: {p}")
    for p in forbidden:
        if p in man_names:
            errors.append(f"manifest contains forbidden package: {p}")
    expected = official_names | set(extra) | set(must_keep)
    missing_req = sorted(expected - man_names)
    if missing_req:
        errors.append(f"manifest missing expected packages: {missing_req[:20]} (total {len(missing_req)})")
    unexpected = sorted(man_names - expected)
    if unexpected:
        errors.append(f"manifest has unexpected packages: {unexpected[:20]} (total {len(unexpected)})")

    # image exists
    if not os.path.isfile(img_path):
        errors.append(f"image not found: {img_path}")
        cand = glob.glob(os.path.join(fwdir, "*ext4-combined-efi.img.gz"))
        errors.append(f"candidates: {cand}")

    info = {}
    if os.path.isfile(img_path):
        sz = os.path.getsize(img_path)
        h = hashlib.sha256(open(img_path, "rb").read()).hexdigest()
        with open(img_path, "rb") as f:
            f.seek(-4, os.SEEK_END)
            isize = struct.unpack("<I", f.read(4))[0]
        # GPT from first 64 KiB decompressed
        head = gzip.open(img_path, "rb").read(65536)
        if head[0x1FE:0x200] != b"\x55\xaa":
            errors.append("missing MBR signature")
        # GPT header at LBA1
        hdr = head[512:512 + 92]
        if hdr[:8] != b"EFI PART":
            errors.append("missing GPT signature")
        else:
            part_lba = struct.unpack_from("<Q", hdr, 72)[0]
            nparts = struct.unpack_from("<I", hdr, 80)[0]
            esize = struct.unpack_from("<I", hdr, 84)[0]
            entries = {}
            for i in range(nparts):
                off = part_lba * 512 + i * esize
                e = head[off:off + esize]
                if len(e) < 56:
                    break
                type_guid = e[:16]
                if type_guid == b"\x00" * 16:
                    continue
                first, last = struct.unpack_from("<QQ", e, 32)
                name = e[56:128].decode("utf-16-le", "ignore").rstrip("\x00")
                entries[i + 1] = {"first": first, "last": last, "sectors": last - first + 1, "name": name}
            info["partitions"] = entries
            # expected: 1=Linux filesystem (boot/kernel), 2=Linux fs (rootfs), 128=BIOS boot 34..511
            if 1 not in entries or 2 not in entries or 128 not in entries:
                errors.append(f"GPT partitions unexpected: {entries}")
            else:
                p1, p2, p128 = entries[1], entries[2], entries[128]
                if p1["first"] != cfg["expected_boot_start"] or p1["sectors"] != cfg["expected_kernel_sectors"]:
                    errors.append(f"partition1 layout changed: {p1}")
                if p2["first"] != cfg["expected_rootfs_start"] or p2["sectors"] != cfg["expected_rootfs_sectors"]:
                    errors.append(f"partition2 layout changed: {p2}")
                if p128["first"] != 34 or p128["sectors"] != 478:
                    errors.append(f"BIOS boot partition changed: {p128}")
                if (p2["last"] + 1) * 512 > cfg["max_image_bytes"]:
                    errors.append(f"image end {(p2['last']+1)*512} exceeds disk {cfg['max_image_bytes']}")
        if isize > cfg["max_image_bytes"]:
            errors.append(f"uncompressed image {isize} > disk {cfg['max_image_bytes']}")
        if "partitions" in info and 2 in info["partitions"]:
            if isize < (info["partitions"][2]["last"] + 1) * 512:
                errors.append(f"uncompressed size {isize} smaller than partition end {(info['partitions'][2]['last']+1)*512}")
        info.update({"size_compressed": sz, "sha256": h, "size_uncompressed": isize})

    # compare with the sha256sums generated by ImageBuilder in the output dir
    sums_path = os.path.join(fwdir, "sha256sums")
    if os.path.isfile(img_path) and os.path.isfile(sums_path):
        ib_expected = None
        for line in open(sums_path, encoding="utf-8"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].lstrip("*") == img_name:
                ib_expected = parts[0]
        if ib_expected and ib_expected != info.get("sha256"):
            errors.append(f"sha256 mismatch vs ImageBuilder sha256sums: {ib_expected}")
        elif not ib_expected:
            errors.append(f"{img_name} not found in ImageBuilder sha256sums")

    print(f"=== verify {version} ===")
    print(f"official default packages: {len(official_names)}; extra: {len(extra)}; must-keep: {len(must_keep)}")
    print(f"manifest packages: {len(man_names)}")
    print(json.dumps(info, indent=2, ensure_ascii=False))
    if errors:
        for e in errors:
            print("ERROR:", e)
        sys.exit(1)

    art = os.path.join(root, "artifacts")
    shutil.rmtree(art, ignore_errors=True)
    os.makedirs(art)
    shutil.copy2(img_path, os.path.join(art, img_name))
    shutil.copy2(man_path, os.path.join(art, man_name))
    lines = []
    for f in sorted(os.listdir(art)):
        fp = os.path.join(art, f)
        if os.path.isfile(fp):
            h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
            lines.append(f"{h}  {f}")
    with open(os.path.join(art, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    print("ALL ASSERTIONS PASSED; artifacts staged in", art)
    print("image sha256:", info["sha256"])
    print("image compressed bytes:", info["size_compressed"], "uncompressed bytes:", info["size_uncompressed"])


if __name__ == "__main__":
    main()
