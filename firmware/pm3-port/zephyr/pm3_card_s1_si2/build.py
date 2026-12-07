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
"""Build the firmware with the nRF Connect SDK installed on the machine.

    python build.py [--build-dir DIR] [--bitstream FILE.bit] [--extra-configure-arg ARG]...

--bitstream embeds a Xilinx .bit file for CMD_SI2_FPGA_LOAD. The setting is
passed on every run, so one build directory serves both kinds of firmware.

NCS_TOOLCHAIN and NCS_ZEPHYR_BASE override the paths found under
D:/ncs (NCSDIR in the environment).
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

# The tree stays as clean as it was, imported helper modules included
sys.dont_write_bytecode = True

from ncs_util import ncs_dirs, ncs_environment  # noqa: E402

APP = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", default="D:/360Downloads/.pm3-si2-build/firmware")
    parser.add_argument("--extra-configure-arg", action="append", default=[])
    parser.add_argument("--bitstream", help="Xilinx .bit file to embed in the firmware")
    args = parser.parse_args()

    toolchain, zephyr = ncs_dirs()
    env = ncs_environment(toolchain)
    env.update(PYTHONUTF8="1", CMAKE_BUILD_PARALLEL_LEVEL=os.environ.get("CMAKE_BUILD_PARALLEL_LEVEL", "8"))
    env["ZEPHYR_BASE"] = zephyr.as_posix()
    build = Path(args.build_dir)

    bitstream = Path(args.bitstream).resolve() if args.bitstream else None
    if bitstream and not bitstream.is_file():
        sys.exit("no bitstream at %s" % bitstream)

    command = [str(toolchain / "opt/bin/Scripts/west.exe"), "build", "--no-sysbuild", "-b", "pm3_card_s1_si2/nrf52840",
               "-d", str(build), APP.as_posix(), "--",
               "-DPM3_FPGA_BITSTREAM=" + (bitstream.as_posix() if bitstream else "")]
    if args.extra_configure_arg:
        command += args.extra_configure_arg
    result = subprocess.run(command, cwd=zephyr.as_posix(), env=env)
    if result.returncode:
        sys.exit(result.returncode)
    for name in ("zephyr.hex", "zephyr.elf", "zephyr.bin"):
        print("%s %d bytes" % (name, (build / "zephyr" / name).stat().st_size))


if __name__ == "__main__":
    main()
