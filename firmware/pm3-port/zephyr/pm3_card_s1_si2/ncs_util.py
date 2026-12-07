# Copyright (C) Proxmark3 contributors. See AUTHORS.md for details.
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""Where the nRF Connect SDK and its toolchain are on this machine."""

import json
import os
from pathlib import Path
import sys


def ncs_dirs():
    """The toolchain bundle registered for the newest nRF Connect SDK."""
    root = Path(os.environ.get("NCSDIR", "D:/ncs"))
    west = Path("opt/bin/Scripts/west.exe")

    zephyr = Path(os.environ["NCS_ZEPHYR_BASE"]) if os.environ.get("NCS_ZEPHYR_BASE") else None
    if zephyr is None:
        candidates = sorted(p for p in root.glob("v*/zephyr") if (p / "CMakeLists.txt").exists())
        if not candidates:
            sys.exit("no nRF Connect SDK under %s, set NCS_ZEPHYR_BASE" % root)
        zephyr = candidates[-1]
    toolchain = Path(os.environ["NCS_TOOLCHAIN"]) if os.environ.get("NCS_TOOLCHAIN") else None
    if toolchain is None:
        # toolchains.json tells which bundle belongs to which SDK version
        registry = root / "toolchains"
        bundles = json.loads((registry / "toolchains.json").read_text(encoding="utf-8"))[0]["toolchains"]
        version = zephyr.parent.name
        matching = [b["identifier"]["bundle_id"] for b in bundles if version in b.get("ncs_versions", [])]
        if not matching:
            sys.exit("no toolchain registered for %s, set NCS_TOOLCHAIN" % version)
        toolchain = registry / matching[-1]
    if not (toolchain / west).exists():
        sys.exit("no west in %s" % toolchain)
    return toolchain, zephyr


def ncs_environment(toolchain):
    """The environment the toolchain bundle sets up."""
    env = os.environ.copy()
    entries = json.loads((toolchain / "environment.json").read_text(encoding="utf-8-sig"))["env_vars"]
    for entry in entries:
        key = entry["key"]
        if entry["type"] == "string":
            value = entry["value"]
        else:
            value = ";".join(str(toolchain / part) for part in entry["values"])
        if entry.get("existing_value_treatment") == "prepend_to":
            value += ";" + env.get(key, "")
        env[key] = value
    return env
