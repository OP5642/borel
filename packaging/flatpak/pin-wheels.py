#!/usr/bin/env python3
"""Pin Borel's Python dependencies to exact wheels for the Flatpak build.

The runtime's Python is what decides which wheels fit: freedesktop 25.08
carries Python 3.13.  Flatpak builds run without network access, so every file has to be named in
the manifest up front, with a checksum.  This script asks PyPI for the newest
release of each dependency that has a binary wheel for every architecture we
ship and for the runtime's Python, then writes those wheels out as a
flatpak-builder module.

Run it from anywhere; it rewrites python-deps.yml beside itself:

    python3 pin-wheels.py --python 3.13

Nothing else in the Flatpak build touches the network, and nothing here is
needed to *use* Borel -- it is only for whoever bumps the dependencies.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request

#: PyPI names of what Borel needs at runtime, in install order.  PySide6
#: ships Qt itself inside the wheel, which is why the Flatpak can sit on the
#: plain freedesktop runtime instead of a Qt one.
PACKAGES = [
    "shiboken6",
    "PySide6-Essentials",
    "numpy",
    "scipy",
    "pillow",
    "opencv-python-headless",
    "tifffile",
]

#: Flatpak architecture -> the wheel platform tags that run on it.
ARCHES = {
    "x86_64": ("manylinux", "x86_64"),
    "aarch64": ("manylinux", "aarch64"),
}


def pypi(name: str) -> dict:
    url = f"https://pypi.org/pypi/{name}/json"
    with urllib.request.urlopen(url, timeout=60) as response:
        return json.load(response)


def version_key(version: str) -> tuple:
    """Sort key good enough for release versions, which is all we accept."""
    return tuple(int(part) for part in version.split("."))


def is_release(version: str) -> bool:
    return re.fullmatch(r"\d+(\.\d+)*", version) is not None


def python_ok(requires: str | None, major: int, minor: int) -> bool:
    """Whether a release's Requires-Python admits the runtime's interpreter."""
    if not requires:
        return True
    for clause in requires.split(","):
        clause = clause.strip()
        match = re.fullmatch(r"(>=|>|<=|<|==|!=|~=)\s*(\d+)(?:\.(\d+))?(?:\.\*)?", clause)
        if match is None:
            continue
        op, want_major, want_minor = match.group(1), int(match.group(2)), match.group(3)
        here = (major, minor)
        there = (want_major, int(want_minor) if want_minor else 0)
        if op in (">=", "~=") and here < there:
            return False
        if op == ">" and here <= there:
            return False
        if op == "<=" and here > there:
            return False
        if op == "<" and here >= there:
            return False
        if op == "==" and here != there and want_minor:
            return False
    return True


def wheel_for(files: list[dict], arch: str, major: int, minor: int) -> dict | None:
    """The best wheel in a release for one architecture, or None."""
    family, machine = ARCHES[arch]
    exact = f"cp{major}{minor}"
    best = None
    for entry in files:
        name = entry.get("filename", "")
        if entry.get("yanked") or not name.endswith(".whl"):
            continue
        parts = name[:-4].split("-")
        if len(parts) < 5:
            continue
        python_tags, abi_tag, platform_tags = parts[-3], parts[-2], parts[-1]
        portable = platform_tags == "any"
        if not portable and not any(
            tag.startswith(family) and tag.endswith(machine)
            for tag in platform_tags.split(".")
        ):
            continue
        tags = python_tags.split(".")
        if portable:
            # A pure-Python wheel: no compiled code, so it runs anywhere.
            if abi_tag != "none" or not any(
                tag == f"py{major}" or tag == exact for tag in tags
            ):
                continue
            rank = 0
        elif abi_tag == "abi3":
            # An abi3 wheel works on its stated Python and everything newer.
            floors = [
                int(tag[3:]) for tag in tags
                if re.fullmatch(rf"cp{major}\d+", tag)
            ]
            if not floors or min(floors) > minor:
                continue
            rank = 1
        elif exact in tags:
            rank = 2
        else:
            continue
        # Prefer a wheel built for this exact Python over a portable abi3 one,
        # and the most specific platform tag when several apply.
        score = (rank, len(platform_tags))
        if best is None or score > best[0]:
            best = (score, entry)
    return best[1] if best else None


def pin(name: str, major: int, minor: int) -> tuple[str, dict[str, dict]]:
    """The newest release of a package, and the wheel to use on each arch."""
    data = pypi(name)
    releases = sorted(
        (v for v in data["releases"] if is_release(v)), key=version_key, reverse=True
    )
    for version in releases:
        files = data["releases"][version]
        if not files or not python_ok(files[0].get("requires_python"), major, minor):
            continue
        wheels = {}
        for arch in ARCHES:
            wheel = wheel_for(files, arch, major, minor)
            if wheel is None:
                break
            wheels[arch] = wheel
        else:
            return version, wheels
    raise SystemExit(
        f"no release of {name} has wheels for {', '.join(ARCHES)} "
        f"on Python {major}.{minor}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--python",
        default="3.13",
        help="the runtime's Python, as MAJOR.MINOR (default: 3.13)",
    )
    parser.add_argument(
        "--output",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "python-deps.yml"),
        help="where to write the module (default: python-deps.yml beside this)",
    )
    args = parser.parse_args()
    major, minor = (int(part) for part in args.python.split(".")[:2])

    lines = [
        "# Borel's Python dependencies, pinned to exact wheels.",
        "#",
        "# Generated by pin-wheels.py -- do not edit by hand.  To move to newer",
        f"# releases, run:  python3 pin-wheels.py --python {major}.{minor}",
        "#",
        "# PySide6-Essentials carries Qt itself, so the build needs no Qt runtime.",
        "name: python-deps",
        "buildsystem: simple",
        "build-commands:",
        "  - pip3 install --no-index --no-deps --prefix=${FLATPAK_DEST} wheels/*.whl",
        "sources:",
    ]
    report = []
    for name in PACKAGES:
        version, wheels = pin(name, major, minor)
        shared = len({wheel["url"] for wheel in wheels.values()}) == 1
        report.append(f"{name} {version}")
        for arch, wheel in wheels.items():
            lines += [
                "  - type: file",
                f"    url: {wheel['url']}",
                f"    sha256: {wheel['digests']['sha256']}",
                "    dest: wheels",
            ]
            if not shared:
                lines.append(f"    only-arches: [{arch}]")
            if shared:
                # One pure-Python wheel covers every architecture.
                break
    with open(args.output, "w") as handle:
        handle.write("\n".join(lines) + "\n")
    print(f"wrote {args.output}")
    for line in report:
        print("  " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
