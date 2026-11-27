#!/usr/bin/env python3
"""Read the P2 Sun Sensor firmware version from src/sun_version.spin2.

src/sun_version.spin2 is the one place the version is recorded. Host tools import
this module rather than keeping a copy of the number:

    from sun_version import firmware_version
    print(firmware_version())          # "0.1.0"

The file states the version twice: as the constants VERSION_MAJOR, VERSION_MINOR and
VERSION_PATCH, and as the versionText string the firmware prints. They must agree,
so a mismatch raises VersionError instead of returning either one.

Run directly to print the version, or to check the file after a version bump:
    tools/sun_version.py
"""

import pathlib
import re
import sys

VERSION_FILE = pathlib.Path(__file__).resolve().parent.parent / "src" / "sun_version.spin2"

CONSTANT_RE = re.compile(r"^\s*VERSION_(MAJOR|MINOR|PATCH)\s*=\s*(\d+)", re.MULTILINE)
TEXT_RE = re.compile(r'^\s*versionText\s+BYTE\s+"([^"]*)"', re.MULTILINE)


class VersionError(Exception):
    """src/sun_version.spin2 is missing a field, or its two statements of the version disagree."""


def firmware_version(path: pathlib.Path = VERSION_FILE) -> str:
    """Return the firmware version as "major.minor.patch", checked against versionText."""
    source = path.read_text(encoding="ascii")

    parts = dict(CONSTANT_RE.findall(source))
    missing = [name for name in ("MAJOR", "MINOR", "PATCH") if name not in parts]
    if missing:
        raise VersionError(f"{path}: no VERSION_{', VERSION_'.join(missing)} constant")

    from_constants = f"{int(parts['MAJOR'])}.{int(parts['MINOR'])}.{int(parts['PATCH'])}"

    text = TEXT_RE.search(source)
    if not text:
        raise VersionError(f"{path}: no versionText string")
    if text.group(1) != from_constants:
        raise VersionError(
            f"{path}: versionText \"{text.group(1)}\" does not match the constants ({from_constants})"
        )
    return from_constants


def main() -> None:
    try:
        print(firmware_version())
    except (OSError, VersionError) as err:
        sys.exit(f"sun_version: {err}")


if __name__ == "__main__":
    main()
