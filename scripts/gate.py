#!/usr/bin/env python3
"""Decide whether/what version of ImmortalWrt x86_64 ImageBuilder to build.

Manual workflow_dispatch: build requested version (or latest stable), always.
Schedule (weekly): resolve stable_version from .versions.json; build only if no
release with tag prefix iwrt-x86-<version>- exists in this repo.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {r.stderr.strip()[:400]}")
    return r.stdout.strip()


def latest_stable(versions_url):
    req = urllib.request.Request(versions_url, headers={"User-Agent": "iwrt-x86-build"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        d = json.loads(resp.read().decode("utf-8"))
    v = d.get("stable_version")
    if not v:
        raise RuntimeError("stable_version missing in .versions.json")
    return v


def write_outputs(should, version):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        fh.write(f"should={'true' if should else 'false'}\n")
        fh.write(f"version={version}\n")


def main():
    cfg = json.load(open("builder.json", encoding="utf-8"))
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    inp = (os.environ.get("INPUT_VERSION") or "latest").strip()
    stable = None

    if inp in ("", "latest"):
        stable = latest_stable(cfg["versions_url"])
        version = stable
    else:
        version = inp

    if not re.fullmatch(r"[0-9]+\.[0-9]+(\.[0-9]+)?", version):
        raise RuntimeError(f"invalid version string: {version!r}")

    if event == "workflow_dispatch":
        print(f"manual build requested: version={version}")
        write_outputs(True, version)
        return

    # scheduled
    try:
        rels = json.loads(gh("api", f"repos/{repo}/releases?per_page=100"))
    except Exception as e:
        print(f"WARN cannot read releases: {e}", file=sys.stderr)
        rels = []
    prefix = f"iwrt-x86-{version}-"
    existing = [r.get("tag_name", "") for r in rels if not r.get("draft") and r.get("tag_name", "").startswith(prefix)]
    print(f"schedule: stable_version={version} existing_releases_for_version={existing}")
    if existing:
        print("already built this version -> skip")
        write_outputs(False, version)
        return
    print(f"no release for {version} yet -> build")
    write_outputs(True, version)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"GATE ERROR: {e}", file=sys.stderr)
        sys.exit(1)
