#!/usr/bin/env python3
"""
get_apk.py — fetch an Android APK by package id.

Google Play itself exposes NO public APK download URL. The store page
(play.google.com/store/apps/details?id=...) is only HTML; the actual binary
requires an authenticated Google session + device identity, and scripting that
with account credentials violates Google Play's Terms of Service.

So this helper supports the two practical, legitimate routes:

  1. adb   — pull the APK off a device/emulator YOU own that has the app
             installed. Nothing third-party, nothing against anyone's ToS.
  2. mirror— open a public APK mirror (APKMirror / APKPure / F-Droid) for the
             package so you can download it manually. These are unofficial
             sources; verify the signature/hash before trusting the file.

Usage:
    python get_apk.py adb    com.axis.mobile -o ./out
    python get_apk.py mirror com.axis.mobile
    python get_apk.py mirror "https://play.google.com/store/apps/details?id=com.axis.mobile&hl=en"
"""

import argparse
import re
import subprocess
import sys
import webbrowser
from pathlib import Path


def extract_package(value: str) -> str:
    """Accept either a bare package id or a full Play Store URL."""
    m = re.search(r"[?&]id=([a-zA-Z0-9_.]+)", value)
    if m:
        return m.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_.]+", value):
        return value
    sys.exit(f"Could not find a package id in: {value!r}")


def run(cmd: list[str]) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError:
        sys.exit(f"'{cmd[0]}' not found. Install it and make sure it's on PATH.")
    except subprocess.CalledProcessError as e:
        sys.exit(f"Command failed: {' '.join(cmd)}\n{e.stderr.strip()}")
    return out.stdout.strip()


def pull_with_adb(package: str, out_dir: Path) -> None:
    """Locate every APK path for the package on the connected device and pull them."""
    devices = run(["adb", "devices"]).splitlines()[1:]
    attached = [d for d in devices if d.strip() and "device" in d]
    if not attached:
        sys.exit("No device/emulator detected. Run 'adb devices' and enable USB debugging.")

    paths_raw = run(["adb", "shell", "pm", "path", package])
    paths = [line.replace("package:", "").strip() for line in paths_raw.splitlines() if line.strip()]
    if not paths:
        sys.exit(f"Package '{package}' is not installed on the device.")

    out_dir.mkdir(parents=True, exist_ok=True)
    for i, remote in enumerate(paths):
        # A single app can be split into base.apk + config splits.
        name = f"{package}.apk" if len(paths) == 1 else f"{package}.split{i}.apk"
        dest = out_dir / name
        print(f"Pulling {remote} -> {dest}")
        run(["adb", "pull", remote, str(dest)])

    print(f"\nDone. {len(paths)} file(s) saved in {out_dir.resolve()}")
    if len(paths) > 1:
        print("Note: this is a split APK set. To install elsewhere use "
              "'adb install-multiple *.apk' or merge with a tool like APKEditor.")


def open_mirrors(package: str) -> None:
    urls = {
        "APKMirror": f"https://www.apkmirror.com/?post_type=app_release&searchtype=apk&s={package}",
        "APKPure":   f"https://apkpure.com/search?q={package}",
        "F-Droid":   f"https://f-droid.org/packages/{package}/",
    }
    print(f"Opening public mirrors for '{package}' (unofficial sources — verify before trusting):\n")
    for name, url in urls.items():
        print(f"  {name:9} {url}")
        webbrowser.open(url)


def main() -> None:
    p = argparse.ArgumentParser(description="Fetch an APK by package id or Play Store URL.")
    sub = p.add_subparsers(dest="mode", required=True)

    a = sub.add_parser("adb", help="Pull the APK from a connected device you own.")
    a.add_argument("target", help="Package id or Play Store URL")
    a.add_argument("-o", "--out", default="./apk_out", help="Output directory")

    m = sub.add_parser("mirror", help="Open public APK mirrors in a browser.")
    m.add_argument("target", help="Package id or Play Store URL")

    args = p.parse_args()
    package = extract_package(args.target)
    print(f"Package: {package}\n")

    if args.mode == "adb":
        pull_with_adb(package, Path(args.out))
    else:
        open_mirrors(package)


if __name__ == "__main__":
    main()
