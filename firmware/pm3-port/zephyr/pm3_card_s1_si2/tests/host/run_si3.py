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
"""The frame path of PM3-Card-SI3 (R9B) from the firmware of the port, without a board.

    python run_si3.py [--build-dir DIR] [--work DIR] [--traces DIR] [--netlist DIR]
                      [--port N] [--only STAGE]... [--stamp DIR]

Four stages, each named in its own lines, and three sources of results:
the serial simulation (the device sim and the host harness), the RTL and
the routed netlist with its delays.

unit      The transaction layer of the firmware, src/pm3_fpga_spi.c, by its
          unit tests (tools/si3_frame_probe.c): the self-test port of SI2
          and the frame port of SI3 told apart from the wire, version and
          capacity, every reason of a failed read, the bounds by the
          capacity. Then the same C code on the traces of the design: every
          transaction in the order of the trace, and the command of the
          firmware (src/pm3_core.c, si3_frame) replayed as it issues it,
          status read, CAPTURE, polls, read. The traces are checked once
          more outside the simulator (fpga/si3/tools/si3_trace_check.py),
          and a copy with one data byte damaged has to fail that check.
tcp       The frame command over the PM3 protocol: pm3_device_sim is the
          board, its frame port written once more in C (sim/fpga_frame_model.c)
          and answering from its state, in the order of the requests; the
          client harness (harness/client_harness.c --frame) is the host. The
          host builds the digital input of the bench once more by its own
          rule and holds all 16384 bytes of a frame against it, read in
          four chunks of 4096. Eight cases: a whole frame, read again, a
          cancel after two chunks and the frame after it; START_TEST left
          low, no frame; one byte of the bus wrong at 4096; another frame in
          the store before the third chunk; the link gone before the third
          chunk is answered; START_TEST gone after a whole frame was read,
          the next capture never completing; the digital domain gone after a
          whole frame was read, the frame still in BigBuf, with its count of
          valid bytes, until the host says CMD_BUFF_CLEAR; the board of SI2
          behind the same firmware. A frame read before is not handed out by
          a download after a cancel or such a capture: the frame area of
          BigBuf is empty then, byte for byte.
serial    The same cases over a virtual serial pair of com0com. Is
          there none on this machine, nothing is opened and the verdict says
          that the serial pair was not tested.
design    The design itself with the simulator that comes with Vivado
          (fpga/si3/sim/si3_tb.sv): the RTL at 4 MHz, a whole frame and the
          ends of one, at the slow and the fast delays of the bench, and at
          8 MHz; the routed netlist with every delay, a whole frame at the
          slow corner with the MAX column of its SDF, the ends of one at both
          corners, the fast one with the MIN column. Its traces are what the
          unit stage replays.

Where the traces come from:
- --traces DIR names the traces of earlier simulations, DIR/<run>/trace.txt,
  the runs being those the design stage makes. The fingerprint of the RTL
  and of the testbench they were made with (DIR/design_sha256.txt) has to be
  the one of the files in fpga/si3 now: others, and nothing is replayed,
  the simulations have to run again. Changed firmware or Python alone does
  not need them to. A run directory without the verdict of its simulation in
  its log is no trace to judge: the stage says NOT TESTED for it.
- the netlist is --netlist DIR, the output of si3_build.tcl recorded to be of
  the RTL as it is now (--stamp), or built into --work at the guard of 13
  percent when it is not named. Its static timing at the guards 10, 12, 13,
  14 and 20 percent (10 and 13 have to be met) runs every time, also when
  traces are reused: it takes half a minute. Without --traces the eight
  simulations run into --work: the RTL in minutes each, the ends of a frame
  on the netlist in a quarter of an hour, a whole frame on the netlist in
  two and a half hours.
- --stamp DIR records for a directory of traces or of a netlist that it is
  of the design files as they are now, for one made before the record
  existed, by the one who ran it.

The exit code is 0 when everything selected passed, 1 when a check failed,
2 for what was not tested because the machine lacks it (Vivado, the RTL of
the card, a trace, a compiler), 3 when the test itself is out of order. What
is skipped says so by name (--only). The verdict is the last line printed:
tools/pm3_tests.sh takes it together with the code.
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
import run_loopback as loopback  # noqa: E402

EXIT_FAILED, EXIT_MISSING, EXIT_DISORDER = 1, 2, 3
SI3 = loopback.CARD_FPGA / "si3"
BUILD, CHECK, SIM = "../si3/tools/si3_build.tcl", "../si3/tools/si3_check.tcl", "../si3/tools/si3_sim.tcl"
TRACE_CHECK = SI3 / "tools" / "si3_trace_check.py"
STAMP = "design_sha256.txt"
# The guards of the board budget: the two that have to be met, and all of them
MET, GUARDS = (10, 13), (10, 12, 13, 14, 20)
# The warnings the build is allowed to leave, each with its count: the nine
# outputs that are constants by design (printed twice by the synthesis), the
# estimate of the router before the routes of the sign-off are applied (the
# static timing after them is what is judged), and what the timing report
# says of three pairs of clocks whose periods have no common multiple in
# 1000 cycles
ALLOWED = {
    "WARNING: [Synth 8-3917] design si3_top has port ": 18,
    "WARNING: [Route 35-328] Router estimated timing not met.": 1,
    "WARNING: [Timing 38-164] This design has multiple clocks.": 1,
    "WARNING: [Timing 38-127] No common period was found between clocks ": 3,
}
# What report_drc may hold, the methodology warnings of the store of the design
# with their count: the write enable of the four RAMB36 comes from a register
# with an asynchronous reset, the permission of the bench clearing the write
# side at once (fpga/si3/README.md). No error, and nothing else
ALLOWED_DRC = {"REQP-1839": ("RAMB36 async control check", 4)}
# What the design is in a run
RTL, NETLIST = "rtl", "netlist"
# name, rate, amount, delays of the board, RTL or netlist, corner of the netlist
RUNS = (
    ("rtl_4m_full", "4m", "full", "nominal", RTL, ""),
    ("rtl_4m_short", "4m", "short", "nominal", RTL, ""),
    ("rtl_4m_slow", "4m", "short", "slow", RTL, ""),
    ("rtl_4m_fast", "4m", "short", "fast", RTL, ""),
    ("rtl_8m_short", "8m", "short", "nominal", RTL, ""),
    ("gate_4m_full_slow", "4m", "full", "nominal", NETLIST, "slow"),
    ("gate_4m_slow", "4m", "short", "nominal", NETLIST, "slow"),
    ("gate_4m_fast", "4m", "short", "nominal", NETLIST, "fast"),
)
ECHO = ("frame ", "the first frame", "ADC clock", "capture:", "MISO moves", "host window", "window monitor",
        "window margins", "readout:", "si3_tb:")
# The cases of the client harness: name, what the sim does, its arguments
CASES = (
    ("whole", "a frame whole, read again, a cancel after two chunks and the frame after it", ["--board", "si3", "--stimulus"]),
    ("no_stimulus", "START_TEST low: no frame, the wait ends by itself", ["--board", "si3"]),
    ("flip", "one byte of the bus wrong at 4096", ["--board", "si3", "--stimulus", "--frame-flip", "4096"]),
    ("swap", "another frame in the store before the third chunk", ["--board", "si3", "--stimulus", "--frame-swap", "2"]),
    # The sim counts the commands of the frame port: the status, the capture, two chunks, then this one
    ("lost", "the link gone before the third chunk is answered", ["--board", "si3", "--stimulus", "--drop-link", "0x0193:5"]),
    # Counted the same way, without the requests refused before the port: the
    # status, the capture, a whole frame read, then this one finds START_TEST low
    ("stimulus_lost", "START_TEST low after a whole frame was read: the next capture never completes",
     ["--board", "si3", "--stimulus", "--stimulus-off", "0x0193:4"]),
    # The decision of the review as four steps: the frame is read, the digital domain
    # goes off alone and the frame is still to be had, a CANCEL is NOT_POWERED and
    # leaves it there, CMD_BUFF_CLEAR empties it
    ("fpga_off", "the digital domain off after a whole frame was read: the frame stays until the host clears it",
     ["--board", "si3", "--stimulus"]),
    ("si2_board", "the board of SI2 behind the same firmware", []),
)
STAGES = ("unit", "tcp", "serial", "design")
EXE = ".exe" if os.name == "nt" else ""
READOUT = re.compile(r"frame  frame \d+ whole \d+ us after the capture; \d+ bytes read in \d+ us on the SPI: \d+ bytes a second,"
                     r" \d+ times as long as the \d+ us the sampling takes")


# ---- The design files and their fingerprint

def design_files(which):
    """The files a trace or a netlist depends on: the RTL for a netlist, the RTL and
    the testbench with its script for a trace."""
    files = sorted((SI3 / "rtl").glob("*.sv"))
    if which == "trace":
        files += sorted((SI3 / "sim").glob("*.sv")) + [SI3 / "tools" / "si3_sim.tcl"]
    return files


def fingerprint(which):
    """sha256 over the names and the bytes of the files."""
    if not (SI3 / "rtl" / "si3_top.sv").is_file():
        raise loopback.Missing("the design of PM3-Card-SI3 is not at %s, set PM3_CARD_FPGA" % SI3)
    sha = hashlib.sha256()
    for path in design_files(which):
        sha.update(path.relative_to(SI3).as_posix().encode() + b"\0")
        sha.update(path.read_bytes())
    return sha.hexdigest()


def stamp(directory):
    """The record that a directory is of the design files as they are now."""
    directory = Path(directory)
    if not directory.is_dir():
        raise loopback.Missing("%s is not a directory to stamp" % directory)
    directory.joinpath(STAMP).write_text("netlist %s\ntrace %s\n" % (fingerprint("netlist"), fingerprint("trace")),
                                         encoding="ascii", newline="\n")


def stamped(directory, which):
    """The fingerprint a directory was recorded with, None without the record."""
    record = Path(directory) / STAMP
    if not record.is_file():
        return None
    found = re.search(r"^%s ([0-9a-f]{64})$" % which, record.read_text(encoding="ascii", errors="replace"), re.M)
    return found.group(1) if found else None


def of_this_design(directory, which, what):
    """Whether the traces or the netlist of a directory are of the files in fpga/si3 now."""
    recorded = stamped(directory, which)
    if recorded is None:
        raise loopback.Missing("%s in %s have no record of the design they were made with: --stamp the directory"
                               " if it is of the files as they are, or run the simulations again" % (what, directory))
    now = fingerprint(which)
    if recorded != now:
        raise loopback.Missing("%s in %s are of another design or testbench (%s against %s now): run the"
                               " simulations again" % (what, directory, recorded[:12], now[:12]))


# ---- Vivado

def run(script, work, args, what):
    """One Vivado run of a script of fpga/si3/tools in its work directory: the text of its log.
    The arguments are paths, which take their forward slashes, and numbers."""
    work.mkdir(parents=True, exist_ok=True)
    words = [arg.as_posix() if isinstance(arg, Path) else str(arg) for arg in args]
    return loopback.simulation_result(loopback.start_simulation(script, work, words), what)


def numbers(path):
    """verdict.txt of the build: name and value a line."""
    pairs = [line.split(" ", 1) for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if " " in line]
    return {name: value for name, value in pairs}


def run_name(name, rate, amount, delays, kind, corner):
    """How a run is named in the lines: the design and its conditions."""
    return "%s, the %s delays of the board, %s, %s" % (
        "the RTL" if kind == RTL else "the netlist, %s corner with the %s column of its SDF" % (
            corner, "MAX" if corner == "slow" else "MIN"), delays, rate, amount)


def simulate(work, name, rate, amount, delays, kind, corner, netlist=None):
    """One simulation of the bench; its lines are echoed, its verdict has to be there."""
    out = work / name
    args = [out, rate, amount, delays, "rtl"] if kind == RTL else [out, rate, amount, delays, netlist, corner]
    text = run(SIM, out, args, "of the simulation %s" % run_name(name, rate, amount, delays, kind, corner))
    loopback.echo(text, ECHO)
    wanted = "si3 simulation, %s: PASS" % run_name(name, rate, amount, delays, kind, corner)
    if not any(line.startswith(wanted) for line in text.splitlines()):
        raise loopback.Disorder("the script did not end with its verdict for the simulation %s" % name)
    return out / "trace.txt"


def trace_check(trace, what, damaged=False):
    """The trace checked outside the simulator. A damaged copy has to fail."""
    if damaged:
        # The second read of the trace that gave data of a frame (the first places the frame on the
        # stream): its seventh data byte changed. The check outside the simulator has to fail on it,
        # and so has the replay of the firmware layer
        lines = trace.read_text(encoding="ascii").split("\n")
        giving = 0
        for number, line in enumerate(lines):
            pairs = line.split()
            if len(pairs) > 12 and pairs[0].startswith("01:") and pairs[5].endswith(":00") and int(pairs[0][3:5], 16) & 0x10:
                giving += 1
                if giving == 2:
                    changed = list(pairs)
                    changed[12] = pairs[12][:3] + ("%02x" % (int(pairs[12][3:5], 16) ^ 0x01))
                    lines[number] = " ".join(changed)
                    trace = trace.with_name("trace_damaged.txt")
                    trace.write_text("\n".join(lines), encoding="ascii", newline="\n")
                    break
        else:
            raise loopback.Disorder("no second read with data of a frame in %s to damage" % what)
    result = subprocess.run([sys.executable, "-I", "-B", TRACE_CHECK.as_posix(), trace.as_posix()],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    sys.stdout.write(result.stdout)
    verdict = result.stdout.strip().split("\n")[-1] if result.stdout.strip() else ""
    if result.returncode == 0 and verdict.endswith(": PASS") and not damaged:
        return verdict
    if result.returncode == 1 and verdict.startswith("si3_trace_check: FAIL") and damaged:
        print("negative test, one data byte damaged before the check: %s" % verdict)
        return verdict
    raise loopback.Failed("%s: the trace check said %s with exit %d, %s" % (
        what, verdict, result.returncode, "a failure was wanted" if damaged else "a pass was wanted"))


def build(work):
    """Placed and routed at the nominal guard, with its reports: the directory of the netlist."""
    out = work / "build"
    text = run(BUILD, out, [out, "13"], "of the place and route of PM3-Card-SI3")
    verdict = numbers(out / "verdict.txt")
    for name in ("setup_wns_ns", "hold_whs_ns", "lines_setup_slack_ns", "lines_hold_slack_ns", "port_setup_worst_ns", "port_hold_worst_ns"):
        if name not in verdict or float(verdict[name]) < 0:
            raise loopback.Failed("the build at 13 percent: %s is %s" % (name, verdict.get(name)))
    if verdict.get("cdc_critical_rows", "1") != "0":
        raise loopback.Failed("the CDC report has %s critical rows" % verdict["cdc_critical_rows"])
    # Every warning of the log is one of the named ones, as often as named
    seen = dict.fromkeys(ALLOWED, 0)
    for line in text.splitlines():
        stripped = line.strip()
        named = [start for start in ALLOWED if stripped.startswith(start)]
        if named:
            seen[named[0]] += 1
        elif "WARNING" in line:
            raise loopback.Failed("the build has a warning it does not name:\n" + stripped)
    wrong = ["%s: %d in the log, %d named" % (start, seen[start], count) for start, count in ALLOWED.items() if seen[start] != count]
    if wrong:
        raise loopback.Failed("the warnings of the build are not as named:\n" + "\n".join(wrong))
    stamp(out)
    drc_named(out)
    for name, value in verdict.items():
        print("built: %s %s" % (name, value))
    print("placed and routed at 13 percent: the lines of the converter setup %s ns, hold %s ns; the port setup %s ns, hold %s ns; "
          "the design WNS %s ns, WHS %s ns; CDC rows: %s critical, %s warnings, %s info; the warnings of the log are the %d named ones"
          % (verdict["lines_setup_slack_ns"], verdict["lines_hold_slack_ns"], verdict["port_setup_worst_ns"],
             verdict["port_hold_worst_ns"], verdict["setup_wns_ns"], verdict["hold_whs_ns"], verdict["cdc_critical_rows"],
             verdict["cdc_warning_rows"], verdict["cdc_info_rows"], sum(ALLOWED.values())))
    return out


def drc_named(netlist):
    """report_drc of a built netlist: no error, and only the warnings that are named, as often."""
    report = netlist / "drc.rpt"
    if not report.is_file():
        raise loopback.Disorder("%s has no drc.rpt" % netlist)
    rows = re.findall(r"^\|\s*(\S+)\s*\|\s*(Error|Critical Warning|Warning)\s*\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|",
                      report.read_text(encoding="utf-8", errors="replace"), re.M)
    found = {rule: (description, int(count)) for rule, _, description, count in rows}
    if any(kind != "Warning" for _, kind, _, _ in rows):
        raise loopback.Failed("report_drc of %s has an error:\n%s" % (netlist, found))
    if found != ALLOWED_DRC:
        raise loopback.Failed("report_drc of %s is not as named: %s" % (netlist, found))
    print("report_drc: no error; %s" % ", ".join("%d x %s (%s)" % (count, rule, description)
                                                for rule, (description, count) in sorted(ALLOWED_DRC.items())))


def static_timing(netlist, work):
    """The routed design at the guards of the board budget; 10 and 13 percent have to be met, the
    others are reported. The lines of the converter at the slow and the fast corner, and the design."""
    out = work / "sta"
    run(CHECK, out, [netlist / "design.dcp", out, *GUARDS], "of the static timing of PM3-Card-SI3")
    text = (out / "sta.txt").read_text(encoding="utf-8", errors="replace")
    worst, verdict = {}, {}
    for line in text.splitlines():
        # "guard N: ..." are the lines of a guard as a whole; "guard N, slow corner: ..." the corners
        if not line.startswith("guard ") or not line.split()[1].endswith(":"):
            continue
        guard = int(line.split()[1].rstrip(":"))
        if ": the lines setup " in line:
            worst[guard] = line
        elif "the slacks are met" in line or "A SLACK IS NEGATIVE" in line:
            verdict[guard] = "the slacks are met" in line
    missing = [guard for guard in GUARDS if guard not in worst or guard not in verdict]
    if missing:
        raise loopback.Disorder("the static timing said nothing about the guards %s" % missing)
    for guard in GUARDS:
        print("%s: met" % worst[guard] if verdict[guard] else "%s: NOT met" % worst[guard])
    unmet = [guard for guard in MET if not verdict[guard]]
    if unmet:
        raise loopback.Failed("a slack is negative at a guard that has to be met (%s percent):\n%s"
                              % (", ".join(str(guard) for guard in unmet), "\n".join(worst[guard] for guard in unmet)))
    print("static timing: met at %s percent; %s" % (
        " and ".join(str(guard) for guard in MET),
        "; ".join("%d percent %s" % (guard, "met" if verdict[guard] else "NOT met, " + worst[guard].split("the design")[1].strip())
                  for guard in GUARDS if guard not in MET)))


def design(work, traces, netlist):
    """The netlist of the design with its static timing, and its simulations: run here, or the traces
    of an earlier run of this design are taken. The static timing takes half a minute: it runs again
    in both cases, on the netlist that is built here or named by --netlist."""
    if not Path(loopback.VIVADO).is_file():
        raise loopback.Missing("vivado.bat is not at %s, set VIVADO: the design is neither built, nor timed, nor"
                               " simulated" % loopback.VIVADO)
    if netlist is None:
        netlist = build(work)
    else:
        for name in ("design.dcp", "post.v", "slow.sdf", "fast.sdf"):
            if not (netlist / name).is_file():
                raise loopback.Missing("%s is not the output directory of si3_build.tcl, %s is missing" % (netlist, name))
        of_this_design(netlist, "netlist", "the netlist")
        verdict = numbers(netlist / "verdict.txt") if (netlist / "verdict.txt").is_file() else {}
        print("the netlist of %s is of the RTL as it is now (placed and routed earlier at %s percent, WNS %s ns, WHS %s ns):"
              " it is not built again" % (netlist, verdict.get("guard_percent", "?"), verdict.get("setup_wns_ns", "?"),
                                          verdict.get("hold_whs_ns", "?")))
        drc_named(netlist)
    static_timing(netlist, work)
    if traces is not None:
        of_this_design(traces, "trace", "the traces")
        print("the traces of %s are of the RTL and the testbench as they are now: nothing is simulated again" % traces)
        return traces
    for name, rate, amount, delays, kind, corner in RUNS:
        simulate(work, name, rate, amount, delays, kind, corner, netlist)
        print("simulated: %s" % name, flush=True)
    stamp(work)
    return work


# ---- The firmware layer

def run_probe(build_dir, *args):
    """tools/si3_frame_probe run with these arguments: its exit status and what it printed."""
    exe = build_dir / ("pm3_si3_probe" + EXE)
    if not exe.is_file():
        raise loopback.Missing("%s is not built, build the loopback first" % exe)
    result = subprocess.run([exe.as_posix(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return result.returncode, result.stdout, result.stderr


def probe(build_dir, trace=None):
    """The unit tests of the layer, or the firmware's sequence on a trace. Its lines."""
    code, out, err = run_probe(build_dir, *(["--canned"] if trace is None else [trace.as_posix()]))
    sys.stdout.write(out)
    sys.stdout.write(err)
    lines = out.strip().split("\n")
    verdict = lines[-1] if lines else ""
    if code or not verdict.startswith("si3 frame probe: PASS"):
        raise loopback.Failed("the probe of the firmware layer %s said %s with exit %d" % (
            "on %s" % trace if trace else "", verdict, code))
    return lines


def probe_rejects(build_dir, trace):
    """The probe on a trace with one data byte damaged: it has to fail, and say what it saw."""
    code, out, _ = run_probe(build_dir, trace.as_posix())
    lines = out.strip().split("\n")
    verdict = lines[-1] if lines else ""
    if code == 0 or not verdict.startswith("si3 frame probe: FAIL"):
        raise loopback.Failed("the probe took %s, a trace with one byte damaged, for a good one: %s" % (trace.name, verdict))
    return [line.strip() for line in lines if line.startswith("  FAIL")]


def unit_canned(build_dir):
    """The unit tests of the layer, with busses of its own."""
    print("\n--- unit: the transaction layer of the firmware, src/pm3_fpga_spi.c")
    print("  ok     canned: %s" % probe(build_dir)[-1][len("si3 frame probe: "):], flush=True)


def completed(run_dir, what):
    """Whether the simulation of a run directory ended with its verdict. One that was interrupted
    or failed is no trace to judge: nothing is replayed of it."""
    verdict = "si3 simulation, %s: PASS" % what
    for name in ("run.log", "vivado.log"):
        log = run_dir / name
        if log.is_file():
            if any(line.startswith(verdict) for line in log.read_text(encoding="utf-8", errors="replace").splitlines()):
                return
            raise loopback.Missing("the run in %s did not end with its verdict (%s): the simulation was interrupted"
                                   " or failed, nothing is replayed" % (run_dir, what))
    raise loopback.Missing("the run in %s has no log of its simulation: nothing says its trace is whole" % run_dir)


def unit_traces(build_dir, traces):
    """The same C code on the traces of the design: every transaction, then the command of the firmware."""
    print("\n--- unit: the transaction layer on the traces of the design, in %s" % traces)
    for name, rate, amount, delays, kind, corner in RUNS:
        run_dir = traces / name
        trace = run_dir / "trace.txt"
        what = run_name(name, rate, amount, delays, kind, corner)
        completed(run_dir, what)
        checked = trace_check(trace, what)
        if name == "rtl_4m_full":
            # The copy with one data byte damaged goes through the check and the firmware layer as well
            trace_check(trace, what, damaged=True)
            damaged = trace.with_name("trace_damaged.txt")
            print("negative test, the firmware layer on the trace with one byte damaged: %s" % "; ".join(probe_rejects(build_dir, damaged)))
            damaged.unlink()
        lines = probe(build_dir, trace)
        by_command = [line.strip() for line in lines if line.strip().startswith("ok") and "the command of the firmware" in line]
        print("  ok     %s: %s; %s" % (name, checked, lines[-1][len("si3 frame probe: "):]), flush=True)
        for line in by_command:
            print("        " + line)


# ---- The device and the host

def harness_case(sim, harness, name, sim_args, device_port, host_port):
    """One case of the client harness against the device sim: what the harness printed. Over TCP
    device_port is the port number, over a serial pair it is the COM port of the sim."""
    with tempfile.TemporaryDirectory() as ready_dir:
        ready = Path(ready_dir) / "listening"
        link = ["--port", str(device_port)] if isinstance(device_port, int) else ["--serial", device_port]
        device = subprocess.Popen([sim.as_posix(), *link, "--ready-file", ready.as_posix(), *sim_args],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        try:
            deadline = time.time() + 15
            while not ready.exists():
                if device.poll() is not None or time.time() > deadline:
                    raise loopback.Disorder("the device sim did not start for the case %s" % name)
                time.sleep(0.05)
            try:
                result = subprocess.run([harness.as_posix(), host_port, "--frame", name], stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=300)
            except subprocess.TimeoutExpired:
                raise loopback.Disorder("the client harness did not end on the case %s" % name)
        finally:
            loopback.stop(device)
            device_text = device.stdout.read() if device.stdout else ""
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    lines = plain.splitlines()
    last = lines[-1] if lines else ""
    if result.returncode or not re.match(r"client: \d+ checks, 0 failed \(.*frame %s\)$" % re.escape(name), last):
        failed = [line for line in lines if line.startswith("  FAIL")]
        raise loopback.Failed("the case %s over %s: exit %d, %s\n%s\n%s" % (
            name, host_port, result.returncode, last, "\n".join(failed[:6]),
            "\n".join(line for line in device_text.splitlines() if "device" in line)[-600:]))
    return plain


def selfcheck(sim, harness, port):
    """The judge of the cases before it judges one: a harness that fails has to come out as a failure.
    The whole case against the board of SI2, which has no frame port, is that failure."""
    try:
        harness_case(sim, harness, "whole", [], port, "tcp:127.0.0.1:%d" % port)
    except loopback.Failed:
        print("  ok     selfcheck: the whole case against the board of SI2 fails, and is told apart")
        return
    raise loopback.Disorder("selfcheck: the whole case against the board of SI2 passed")


def frame_cases(sim, harness, transport, device_port, host_port):
    """The cases over one transport."""
    for name, why, sim_args in CASES:
        text = harness_case(sim, harness, name, sim_args, device_port, host_port)
        count = int(re.search(r"client: (\d+) checks", text).group(1))
        print("  ok     %s %s: %d checks, %s" % (transport, name, count, why), flush=True)
        if name == "whole":
            # The sampling and the readout, counted apart by the firmware, on the clock of the model
            found = READOUT.search(text)
            if not found:
                raise loopback.Disorder("the case whole did not print its sampling and readout times")
            print("        %s, on the clock of the model" % found.group(0))


def main():
    parser = argparse.ArgumentParser(description="the frame path of PM3-Card-SI3 without a board")
    parser.add_argument("--build-dir", type=Path, default=Path(tempfile.gettempdir()) / "pm3-loopback",
                        help="where the host tools of the loopback are built (default: the build directory of the loopback)")
    parser.add_argument("--work", type=Path, default=None,
                        help="where Vivado runs and keeps everything (default: si3/ in the build directory)")
    parser.add_argument("--traces", type=Path, help="the traces of earlier simulations of this design, instead of Vivado")
    parser.add_argument("--netlist", type=Path, help="the output of si3_build.tcl for the netlist, instead of building")
    parser.add_argument("--port", type=int, default=18893, help="the TCP port of the device sim (default: 18893)")
    parser.add_argument("--only", action="append", choices=STAGES, dest="only",
                        help="run this stage alone, the others are skipped by request (may be given more than once)")
    parser.add_argument("--stamp", type=Path, help="record that this directory of traces or of a netlist is of the design as it is now")
    args = parser.parse_args()
    if args.stamp is not None:
        stamp(args.stamp)
        print("si3 frame path: %s recorded as of the design in fpga/si3 as it is now" % args.stamp)
        return
    selected = args.only or list(STAGES)
    work = args.work or args.build_dir / "si3"

    sim, harness, _, _ = loopback.build(Path(args.build_dir), loopback.build_tools())
    not_tested = []
    if "unit" in selected:
        unit_canned(args.build_dir)
        if args.traces is not None:
            of_this_design(args.traces, "trace", "the traces")
            unit_traces(args.build_dir, args.traces)
        elif "design" not in selected:
            print("  NOT TESTED  the traces of the design: no --traces was named and the design stage is not selected")
    else:
        print("\nunit: SKIPPED by request")
    if "tcp" in selected:
        print("\n--- the serial simulation over TCP: the device sim is the board, the client harness the host, 127.0.0.1:%d" % args.port)
        selfcheck(sim, harness, args.port)
        frame_cases(sim, harness, "tcp", args.port, "tcp:127.0.0.1:%d" % args.port)
    else:
        print("tcp: SKIPPED by request")
    if "serial" in selected:
        print("\n--- the serial simulation over a virtual serial pair of com0com")
        pairs = loopback.virtual_pairs()
        if not pairs:
            # The boundary, said plainly: nothing was opened, the harness did not run
            print("no virtual serial pair of com0com in the registry of this machine: the serial transport")
            print("is not tested here, the client harness did not run; the frame command went over TCP only")
            not_tested.append("the serial pair")
        else:
            device_port, host_port = pairs[0]
            print("a virtual pair of com0com: the device sim on %s, the harness on %s; no other port is opened" % (device_port, host_port))
            frame_cases(sim, harness, "serial", device_port, host_port)
    else:
        print("serial: SKIPPED by request")
    if "design" in selected:
        print("\n--- the design with the simulator of Vivado, proxmark3-card fpga/si3: the RTL and the routed netlist")
        traces = design(work, args.traces, args.netlist)
        print("design: PASS")
        if "unit" in selected and args.traces is None:
            unit_traces(args.build_dir, traces)
    else:
        print("design: SKIPPED by request")

    # The verdict of pm3_tests.sh is this line: it comes last, so nothing of the above passed when it is missing
    skipped = [stage for stage in STAGES if stage not in selected]
    print("si3 frame path: PASS%s%s" % (
        ", over TCP, the serial pair NOT TESTED" if not_tested else "",
        ", skipped by request: %s" % ", ".join(skipped) if skipped else ""))


if __name__ == "__main__":
    try:
        main()
    except loopback.Failed as problem:
        print("FAILED: %s" % problem)
        sys.exit(EXIT_FAILED)
    except loopback.Missing as problem:
        print("NOT TESTED: %s" % problem)
        sys.exit(EXIT_MISSING)
    except (loopback.Disorder, OSError, ValueError, KeyError, AttributeError) as problem:
        print("OUT OF ORDER: %r" % problem)
        sys.exit(EXIT_DISORDER)
    except subprocess.CalledProcessError as problem:
        print("NOT TESTED: the build of the host tools: %s" % problem)
        sys.exit(EXIT_MISSING)
