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
"""Run the board-less tests of the PM3-Card-S1-SI2 port.

    python run_loopback.py [--build-dir DIR] [--cc CC] [--cmake CMAKE] [--ninja NINJA]
                           [--mode MODE]... [--port N]
    python run_loopback.py --rtl [--gate NETLIST_DIR]
    python run_loopback.py --serial

The first form is the loopback of the PM3 protocol: tests/host is built, then
per mode pm3_device_sim is started and pm3_client_harness runs against it.
The exit code is 0 when every check passed. A mode is one of three kinds:
- a link fault (clean, segment, truncate, badcrc, corrupt, test_drop): the
  protocol checks with the bytes between the two sides made worse, then the
  digital domain, the FPGA configuration and its self-test port on a healthy
  model;
- a scenario, named as in loopback_scenario.h: only the digital domain and
  the configuration, with the model of the hardware failing that way;
- usb_drop: the host goes away while the FPGA is configured.
cmake and ninja come from the environment (CMAKE, NINJA), from the path, or
from the nRF Connect SDK toolchain; the C compiler from CC, then whatever
run_loopback.host_compiler() finds.

--rtl is the transaction layer against the RTL of the card, the one real
hardware model in these tests: pm3_spi_trace writes what it sends, the
testbench of the FPGA (proxmark3-card fpga/sim/selftest_tb.sv) clocks it
into adc27_top with the simulator that comes with Vivado, and the trace of
MOSI and MISO comes back for a byte by byte check. The list runs at 4 MHz,
the rate of the first board, and at 8 MHz, the most the SPIM of the
nRF52840 does, with the master as the testbench plays it: MOSI valid 59 ns
after the falling edge, MISO stable from 19 ns before every sampling edge
until 18 ns after it, the two ends included, SCK in eight phases against the
fast clock.
The window of the host is watched by event in the testbench: a move of MISO
in it, or X or Z, fails the run, and the script prints the least time to
spare on each side with the bit it was at. The directed cases put one pulse
on MISO from a second top level (proxmark3-card fpga/sim/selftest_glitch.sv),
thirteen in one Vivado session for the RTL at each rate and for the netlist
at each rate and corner: eleven in the window, among them one of a single
time step, one X, the first bit, a byte boundary, the last bit, and the two
ends of the window, have to be caught; two, one time step before the window
opens and one behind its close, have to pass with the data unchanged.
PM3_CARD_FPGA is the fpga directory of the card, VIVADO the vivado.bat to run.
--gate NETLIST_DIR does the same through the routed netlist of that directory,
post.v, slow.sdf / fast.sdf and cdc.rpt of build.tcl, with every delay: the
short list of the tool at 4 MHz and, as a stress test, at 8 MHz, the slow
corner with the MAX column of its SDF and the fast corner with the MIN
column. A netlist simulates about a millisecond in a quarter of an hour, two
run at a time.

--serial runs pm3_board_selftest, the digital self-test of a board from one
COM port, against the device sim on the other end of a virtual serial pair
(com0com), so that the serial backend of the tree carries every case: the
pass, one byte wrong, the hold of the digital domain asked for again, the
board gone from the port, the power that does not come up, a firmware
without a bitstream, another board, a port that is not there, one in use,
one where nothing answers. Then the cases of a power-off that only looks
confirmed, the sim telling CMD_STATUS a fault (--permit, --status-lines,
--mask-or, --pin-fail, --stall, --vanish): the AFE permit reads 1 at the
question after the power-off, the print has no AFE line, two prints carry
half of the pins each, the mask of the firmware disagrees with the pins, a
level is unknown, the question gets no answer, the board is gone at it, and
the permit that read 1 and is 0 again, which passes. Every case is judged by
the exit status and by lines of what the tool printed, among them that the
words of a confirmed power-off are not there when it is not confirmed. The
only ports opened are the two of a pair the registry names as com0com. Is
there none, nothing is opened and the verdict says that the serial
transport was not tested.

Every trace is judged by two things: the exit status of the comparator and
its line of counts, 0 differ with exit 0, exactly 1 differ with exit 1 for
the trace with one byte damaged before the check. Before a trace is judged,
the judge is tried on six cases of its own: a verdict with a failing exit
status, a comparator that dies, one that cannot read the trace, a netlist
directory that is not there, one without what build.tcl writes, and a
damaged byte. The first five are the test gone wrong and have to be told
apart from the sixth, the failure that is expected.

The exit code is 0 when everything passed, 1 when a check failed, 2 for the
arguments and what the machine lacks, 3 when the test itself is out of
order. The verdict is the last line printed: tools/pm3_tests.sh takes it
together with the code.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
# The tree stays as clean as it was, imported helper modules included
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent.parent))

from ncs_util import ncs_dirs  # noqa: E402

LINK_MODES = ["clean", "segment", "truncate", "badcrc", "corrupt", "test_drop"]
USB_DROP = "usb_drop"
# proxmark3-port/zephyr/pm3_card_s1_si2/tests/host, four levels up from the fpga tree
CARD_FPGA = Path(os.environ.get("PM3_CARD_FPGA") or HERE.parents[5] / "proxmark3-card" / "fpga")
VIVADO = os.environ.get("VIVADO") or "D:/Amd/2025.2/Vivado/bin/vivado.bat"

EXIT_FAILED, EXIT_MISSING, EXIT_DISORDER = 1, 2, 3
COUNTS = re.compile(r"pm3_spi_trace: (\d+) transactions, (\d+) data bytes compared, (\d+) differ, (\d+) failures")


class Failed(Exception):
    """A check of the device, of the RTL or of the board tool did not pass."""


class Missing(Exception):
    """The arguments, a tool, a file: nothing ran, or nothing can be judged."""


class Disorder(Exception):
    """The test itself is out of order: an output without its verdict, a comparator that dies."""


def scenarios():
    """The names of loopback_scenario.h, the second one on: the first is the healthy model."""
    text = (HERE / "loopback_scenario.h").read_text(encoding="utf-8")
    initializer = re.search(r"names\[SCENARIO_COUNT\] = \{(.*?)\}", text, re.S).group(1)
    names = re.findall(r'"([^"]+)"', initializer)
    return names[1:]


def modes():
    return LINK_MODES + scenarios() + [USB_DROP]


def host_compiler():
    """A C compiler for the host: CC, then the clang of this machine, then whatever is on the path."""
    for candidate in (os.environ.get("CC"), "D:/LLVM/bin/clang.exe", "D:/LLVM/bin/clang"):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    found = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not found:
        raise Missing("no host C compiler, set CC")
    return Path(found)


def build_tools():
    """cmake and ninja: the environment, the path, then the toolchain of the nRF Connect SDK."""
    tools = [os.environ.get("CMAKE") or shutil.which("cmake"), os.environ.get("NINJA") or shutil.which("ninja")]
    if not all(tools):
        try:
            toolchain, _ = ncs_dirs()
        except SystemExit:
            toolchain = None
        if toolchain is not None:
            bin_dir = toolchain / "opt/bin"
            suffix = ".exe" if os.name == "nt" else ""
            tools = [tools[0] or bin_dir / ("cmake" + suffix), tools[1] or bin_dir / ("ninja" + suffix)]
    if not all(tools):
        raise Missing("no cmake or ninja found, set CMAKE and NINJA")
    return [Path(tool) for tool in tools]


def build(build_dir, tools):
    subprocess.check_call([str(tools[0]), "-G", "Ninja", "-S", HERE.as_posix(), "-B", build_dir.as_posix(),
                           "-DCMAKE_C_COMPILER=" + host_compiler().as_posix(), "-DCMAKE_MAKE_PROGRAM=" + str(tools[1])])
    subprocess.check_call([str(tools[0]), "--build", build_dir.as_posix()])
    exe = ".exe" if os.name == "nt" else ""
    return (build_dir / ("pm3_device_sim" + exe), build_dir / ("pm3_client_harness" + exe),
            build_dir / ("pm3_spi_trace" + exe), build_dir / ("pm3_board_selftest" + exe))


def run_mode(sim, harness, mode, port):
    """One mode: the sim stays up, it boots per connection."""
    link_fault = None
    scenario = None
    if mode == USB_DROP:
        link_fault = mode
    elif mode not in LINK_MODES:
        scenario = mode
    link = "clean" if link_fault or scenario else mode

    device_args = ["--fault", link]
    client_args = ["--fault", link]
    if scenario:
        device_args += ["--scenario", scenario]
        client_args += ["--scenario", scenario, "--scenario-only"]
    if link_fault:
        device_args += ["--link-fault", link_fault]
        client_args += ["--link-fault", link_fault]

    with tempfile.TemporaryDirectory() as ready_dir:
        ready = Path(ready_dir) / "listening"
        device = subprocess.Popen([sim.as_posix(), "--port", str(port), "--ready-file", ready.as_posix()] + device_args,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        try:
            deadline = time.time() + 10
            while not ready.exists():
                if device.poll() is not None or time.time() > deadline:
                    return "the device sim did not start, is port %d in use? (--port)" % port
                time.sleep(0.05)
            result = subprocess.run([harness.as_posix(), "tcp:127.0.0.1:%d" % port] + client_args)
            if result.returncode:
                return "exit %d" % result.returncode
            return None
        finally:
            stop(device)


def stop(process):
    """Ends a sim of this run and gives its port a moment."""
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    time.sleep(0.3)


# ---- The judge of a trace

def transactions_of(trace):
    """The transactions of a trace file: one line each."""
    with open(trace, encoding="ascii", errors="replace") as handle:
        return sum(1 for line in handle if line.strip())


def judged(result, transactions):
    """What pm3_spi_trace check said, by its exit status and by its line of counts.

    0 when no byte differs and the status is 0, 1 when one byte differs and the status is 1.
    Anything else is the test out of order: no line of counts, a count that is not
    the trace's, differences without failed checks, a status that is not its own.
    """
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    counts = COUNTS.fullmatch(lines[-1]) if lines else None
    if counts is None:
        raise Disorder("pm3_spi_trace check ended without its line of counts, exit %s:\n%s" % (result.returncode, result.stdout[-1500:]))
    seen = tuple(int(value) for value in counts.groups())
    if seen[0] != transactions:
        raise Disorder("pm3_spi_trace check saw %d transactions, the trace has %d" % (seen[0], transactions))
    if seen[2] != seen[3]:
        raise Disorder("pm3_spi_trace check counts %d differing bytes and %d failed checks" % seen[2:])
    if (result.returncode, seen[2]) not in ((0, 0), (1, 1)):
        raise Disorder("pm3_spi_trace check exits %s with %d differing bytes; 0 with none and 1 with one are its own" % (result.returncode, seen[2]))
    return seen[1], seen[2]


def compare(trace_tool, trace, options, extra=()):
    return subprocess.run([trace_tool.as_posix(), "check", trace.as_posix(), *options, *extra],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def check_trace(trace_tool, trace, options, what):
    """A trace as the simulation left it: every byte the test source's. Then the same with one data byte
    damaged before the check: the comparator has to see that one byte and exit 1. Returns the count."""
    if not trace.is_file():
        raise Disorder("the simulation left no trace, %s" % trace)
    transactions = transactions_of(trace)
    result = compare(trace_tool, trace, options)
    print(result.stdout, end="")
    compared, differ = judged(result, transactions)
    if differ:
        raise Failed("%s: data bytes differ from what they should be" % what)
    print("negative test, one data byte damaged before the check:")
    negative = compare(trace_tool, trace, options, ["--flip-first"])
    for line in negative.stdout.splitlines():
        if line.strip().startswith(("FAIL", "damaged:", "pm3_spi_trace:")):
            print(line)
    if judged(negative, transactions) != (compared, 1):
        raise Failed("%s: the judge took the damaged trace for another one" % what)
    return "%d transactions, %d data bytes" % (transactions, compared)


def selfcheck(trace_tool, trace, options, build_dir):
    """The judge of a trace against its own cases before it judges one. Three are the test gone wrong
    and have to come out as a disorder; the fourth is the failure that is expected."""
    if not trace.is_file():
        raise Missing("no trace to try the judge on, run --rtl first")
    transactions = transactions_of(trace)
    counts = "pm3_spi_trace: %d transactions, 257 data bytes compared, 0 differ, 0 failures\n" % transactions

    def canned(code, out):
        return SimpleNamespace(returncode=code, stdout=out)

    gone_wrong = [
        ("the verdict with a failing exit status", canned(1, counts)),
        ("a comparator that dies", canned(0xC0000005, "")),
        ("a comparator that cannot read the trace", canned(2, "pm3_spi_trace: cannot open trace.txt\n")),
        ("the netlist directory that is not there", build_dir / "no-such-netlist"),
        ("a directory without what build.tcl writes", build_dir),
    ]
    passed = 0
    for name, subject in gone_wrong:
        try:
            if isinstance(subject, Path):
                netlist_directory(subject)
            else:
                judged(subject, transactions)
        except (Disorder, Missing):
            passed += 1
            print("  ok     selfcheck, %s: told apart as the test gone wrong" % name)
        else:
            raise Disorder("selfcheck, %s was taken for a good one" % name)
    compared, differ = judged(compare(trace_tool, trace, options, ["--flip-first"]), transactions)
    if differ != 1:
        raise Disorder("selfcheck, the damaged trace was taken for a good one")
    passed += 1
    print("  ok     selfcheck, exactly one byte damaged: %d bytes compared, 1 differs, the comparator exits 1" % compared)
    print("selfcheck: %d of %d cases told apart" % (passed, len(gone_wrong) + 1))


def netlist_directory(gate):
    """What --gate names: post.v, the two SDF files and the CDC report of build.tcl."""
    for name in ("post.v", "slow.sdf", "fast.sdf", "cdc.rpt"):
        if not (gate / name).is_file():
            raise Missing("%s is not the output directory of the card's build.tcl, %s is missing" % (gate, name))


# ---- The simulations of the card

def simulation_command(script, args):
    if not (CARD_FPGA / "tools" / script).is_file():
        raise Missing("the RTL of the card is not at %s, set PM3_CARD_FPGA" % CARD_FPGA)
    if not Path(VIVADO).is_file():
        raise Missing("vivado.bat is not at %s, set VIVADO" % VIVADO)
    command = [VIVADO, "-mode", "batch", "-nolog", "-nojournal", "-source", (CARD_FPGA / "tools" / script).as_posix(), "-tclargs", *args]
    if os.name == "nt":
        command = ["cmd", "/c"] + command
    return command


def start_simulation(script, work, args):
    """One simulation of the card through a script of fpga/tools, started in its work directory:
    Vivado leaves its notes in the directory it starts in."""
    work.mkdir(parents=True, exist_ok=True)
    log = work / "vivado.log"
    handle = open(log, "w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(simulation_command(script, args), cwd=work, stdout=handle, stderr=subprocess.STDOUT)
    return process, handle, log


def simulation_result(started, what):
    """Waits for a simulation and reads what its script printed."""
    process, handle, log = started
    process.wait()
    handle.close()
    text = log.read_text(encoding="utf-8", errors="replace")
    # The message of the script itself, a line of its own. Vivado echoes the
    # source of the script into the same log, behind a "#": the echo says the
    # same words and is not the error.
    if re.search(r"^no post\.v and \S+ in .+, run build\.tcl first$", text, re.M):
        raise Missing("%s has no post.v and SDF of build.tcl" % what)
    if process.returncode:
        tail = "\n".join(line for line in text.splitlines()[-12:] if not line.startswith("#"))
        raise Failed("the simulation %s did not pass, exit %d:\n%s" % (what, process.returncode, tail))
    return text


def echo(text, starts):
    for line in text.splitlines():
        if line.startswith(starts):
            print(line)


VERDICT = re.compile(r"^selftest simulation.*: PASS, trace in (.+)$", re.M)

# ---- The directed cases of the window monitor

# fpga/sim/selftest_glitch.sv puts one pulse on MISO, the case by a define of
# its name in upper case. A pulse in the window of the host, the two ends
# included, or X there has to be caught; one time step before the window
# opens, or one behind its close, has to pass with the data as it was.
GLITCHES = ("between", "first", "boundary", "last", "hold", "tick", "unknown", "to_open", "just_open", "from_close",
            "just_close", "before", "after")
GLITCH_OUTSIDE = ("before", "after")
GLITCH_VERDICT = re.compile(
    r"^selftest simulation(?: of the netlist, (?P<corner>(?:slow|fast) corner with the (?:MAX|MIN) column of its SDF))?"
    r", (?P<rate>4m|8m), glitch (?P<glitch>\w+): (?P<verdict>CAUGHT|OUTSIDE), (?P<words>.+)$", re.M)


def trace_counts(trace_tool, trace, options):
    """pm3_spi_trace check on a trace, judged by its status and its line of counts:
    the transactions, the data bytes compared, the ones that differ."""
    transactions = transactions_of(trace)
    result = compare(trace_tool, trace, options)
    compared, differ = judged(result, transactions)
    return transactions, compared, differ


def glitch_start(script, work, name, args, trace_tool):
    """The thirteen pulses in one Vivado session of a script of fpga/tools, started."""
    stimulus, trace = work / ("stimulus%s.txt" % name), work / ("trace%s.txt" % name)
    subprocess.check_call([trace_tool.as_posix(), "stimulate", stimulus.as_posix(), "--short"], stdout=subprocess.DEVNULL)
    simulation_dir = work / ("vivado" + name)
    return (name, trace, simulation_dir,
            start_simulation(script, simulation_dir, [*args(simulation_dir, stimulus, trace), *GLITCHES]))


def glitch_result(started, trace_tool, what, rate, corner=None):
    """The session of glitch_start, judged: one verdict for every pulse, each as its case says, at the
    rate and the corner of the session, and the trace of a pulse that was outside the window is the
    test source's, byte for byte."""
    name, trace, simulation_dir, run = started
    text = simulation_result(run, "of the pulses on MISO %s" % what)
    echo(text, ("window monitor", "window margins", "selftest simulation"))
    verdicts = [found.groupdict() for found in GLITCH_VERDICT.finditer(text)]
    seen = [verdict["glitch"] for verdict in verdicts]
    if sorted(seen) != sorted(GLITCHES):
        raise Disorder("the pulses on MISO %s gave the verdicts %s, not one for each of %s" % (what, seen, GLITCHES))
    column = "MAX" if corner == "slow" else "MIN"
    for verdict in verdicts:
        if verdict["rate"] != rate or (verdict["corner"] or "") != (
                "%s corner with the %s column of its SDF" % (corner, column) if corner else ""):
            raise Disorder("a verdict of the pulses on MISO %s speaks of %s %s" % (what, verdict["corner"], verdict["rate"]))
    caught = 0
    for verdict in verdicts:
        glitch, words = verdict["glitch"], verdict["words"]
        wanted = "OUTSIDE" if glitch in GLITCH_OUTSIDE else "CAUGHT"
        if verdict["verdict"] != wanted:
            raise Failed("the pulse %s on MISO %s was %s, it had to be %s: %s" % (glitch, what, verdict["verdict"], wanted, words))
        caught += verdict["verdict"] == "CAUGHT"
    whole = []
    for glitch in GLITCH_OUTSIDE:
        # The script leaves the trace of a pulse that was outside under its own name
        outside = trace.with_name("trace%s_%s.txt" % (name, glitch))
        if not outside.is_file():
            raise Disorder("the pulse %s on MISO %s was outside and left no trace" % (glitch, what))
        transactions, compared, differ = trace_counts(trace_tool, outside, ["--short"])
        if differ:
            raise Failed("the pulse %s on MISO %s was outside the window and still changed %d bytes" % (glitch, what, differ))
        whole.append("%d transactions, %d data bytes compared" % (transactions, compared))
    print("the window monitor %s: %d pulses caught, %d outside the window with the data unchanged (%s)" % (
        what, caught, len(GLITCH_OUTSIDE), "; ".join(whole)))


def through(script, name, options, args, trace_tool, work):
    """Stimulus, one simulation, the trace checked. The lines of the script about MISO are echoed."""
    stimulus, trace = work / ("stimulus%s.txt" % name), work / ("trace%s.txt" % name)
    subprocess.check_call([trace_tool.as_posix(), "stimulate", stimulus.as_posix(), *options], stdout=subprocess.DEVNULL)
    if trace.exists():
        trace.unlink()  # nothing of an earlier run is judged again
    simulation_dir = work / ("vivado" + name)
    text = simulation_result(start_simulation(script, simulation_dir, [*args(simulation_dir, stimulus, trace)]), name)
    echo(text, ("MISO moves", "host window", "window monitor", "window margins", "timing check", "selftest simulation"))
    verdict = VERDICT.search(text)
    if verdict is None or Path(verdict.group(1).strip()).name != trace.name:
        raise Disorder("the script printed no single verdict for %s" % trace)
    return check_trace(trace_tool, trace, options, name.strip("_"))


def gate_pair(trace_tool, work, gate, runs):
    """Two simulations of the netlist at a time: every one takes a quarter of an hour, and two Vivado
    that start in the same instant fail on a file of their own, so the second starts half a minute later."""
    started = []
    for name, corner, rate in runs:
        stimulus, trace = work / ("stimulus_gate_%s.txt" % name), work / ("trace_gate_%s.txt" % name)
        subprocess.check_call([trace_tool.as_posix(), "stimulate", stimulus.as_posix(), "--short"], stdout=subprocess.DEVNULL)
        if trace.exists():
            trace.unlink()  # nothing of an earlier run is judged again
        simulation_dir = work / ("vivado_gate_%s" % name)
        started.append((name, corner, rate, trace, simulation_dir,
                        start_simulation("selftest_gate.tcl", simulation_dir, [gate.as_posix(), simulation_dir.as_posix(),
                                                                              stimulus.as_posix(), trace.as_posix(), corner, rate])))
        if len(started) < len(runs):
            time.sleep(30)
    for name, corner, rate, trace, simulation_dir, run in started:
        text = simulation_result(run, "of the netlist, %s" % name)
        echo(text, ("MISO moves", "host window", "window monitor", "window margins", "timing check", "selftest simulation"))
        lines = text.splitlines()
        # The verdict of the script, and that every timing check it saw was at a first stage
        expected = "selftest simulation of the netlist, %s corner with the %s column of its SDF, %s: PASS" % (
            corner, "MAX" if corner == "slow" else "MIN", rate)
        if not any(line.startswith(expected) for line in lines) or \
                not any(line.endswith("every one at the first stage of a synchronizer") for line in lines):
            raise Disorder("the gate script did not end with its verdict for %s" % name)
        print("%s, the %s corner with the %s column of its SDF: %s" % (
            name, corner, "MAX" if corner == "slow" else "MIN",
            check_trace(trace_tool, trace, ["--short"], "the netlist, %s" % name)))


def run_rtl(build_dir, gate=None):
    """The layer against the simulated RTL, then against the routed netlist with its delays."""
    exe = ".exe" if os.name == "nt" else ""
    trace_tool = build_dir / ("pm3_spi_trace" + exe)
    work = build_dir / "rtl"
    work.mkdir(exist_ok=True)
    if gate is not None:
        netlist_directory(gate)

    def rtl(rate):
        return through("selftest_sim.tcl", "_" + rate, [],
                       lambda d, s, t: [d.as_posix(), s.as_posix(), t.as_posix(), rate], trace_tool, work)

    four = rtl("4m")
    # The judge of a trace is tried on its own cases before it judges another one
    selfcheck(trace_tool, work / "trace_4m.txt", [], build_dir)
    print("RTL at 4 MHz: PASS, %s" % four)
    # The directed pulses on MISO, for the window monitor of the testbench
    glitch_result(glitch_start("selftest_sim.tcl", work, "_4m_glitch",
                               lambda d, s, t: [d.as_posix(), s.as_posix(), t.as_posix(), "4m"], trace_tool),
                  trace_tool, "in the RTL at 4 MHz", "4m")
    print("RTL at 8 MHz: PASS, %s" % rtl("8m"))
    glitch_result(glitch_start("selftest_sim.tcl", work, "_8m_glitch",
                               lambda d, s, t: [d.as_posix(), s.as_posix(), t.as_posix(), "8m"], trace_tool),
                  trace_tool, "in the RTL at 8 MHz", "8m")
    if gate is not None:
        runs = [("4m_slow", "slow", "4m"), ("4m_fast", "fast", "4m"), ("8m_slow", "slow", "8m"), ("8m_fast", "fast", "8m")]
        gate_pair(trace_tool, work, gate, runs[:2])
        print("routed netlist with its delays at 4 MHz: PASS")
        gate_pair(trace_tool, work, gate, runs[2:])
        print("routed netlist with its delays at 8 MHz, the stress test: PASS")
        # The pulses on the netlist, two sessions at a time as above
        for pair in (runs[:2], runs[2:]):
            started = []
            for name, corner, rate in pair:
                started.append(glitch_start("selftest_gate.tcl", work, "_%s_glitch" % name,
                                            (lambda c, r: lambda d, s, t: [gate.as_posix(), d.as_posix(), s.as_posix(), t.as_posix(), c, r])(
                                                corner, rate), trace_tool))
                if len(started) < len(pair):
                    time.sleep(30)
            for name, corner, rate in pair:
                glitch_result(started.pop(0), trace_tool, "on the netlist, %s corner with the %s column of its SDF at %s" % (
                    corner, "MAX" if corner == "slow" else "MIN", rate), rate, corner)
    # The verdict of pm3_tests.sh is this line: it comes last, so nothing of the above passed when it is missing
    print("rtl self-test: PASS")


# ---- The board self-test tool over a virtual serial pair

def virtual_pairs():
    """The COM ports of the virtual pairs of com0com, as the registry names them: com0com10 and
    com0com20 are one pair, com0com11 and com0com21 the next. Nothing is opened here."""
    try:
        import winreg
    except ImportError:
        return []
    pairs = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, "HARDWARE\\DEVICEMAP\\SERIALCOMM") as key:
            number = 0
            while True:
                try:
                    device, port, _ = winreg.EnumValue(key, number)
                except OSError:
                    break
                number += 1
                found = re.match(r"\\Device\\com0com(\d+)$", device)
                if found:
                    pairs.setdefault(int(found.group(1)) % 10, []).append(port)
    except OSError:
        return []
    return [sorted(ports) for _, ports in sorted(pairs.items()) if len(ports) == 2]


def absent_port():
    """The name of a COM port this Windows does not have, found by its name alone: nothing is opened."""
    import ctypes

    buffer = ctypes.create_unicode_buffer(1024)
    for number in range(200, 256):
        if not ctypes.windll.kernel32.QueryDosDeviceW("COM%d" % number, buffer, len(buffer)):
            return "COM%d" % number
    raise Missing("every name from COM200 to COM255 is a port on this machine")


def board_case(sim, tool, name, sim_port, sim_args, port, code, lines, absent=()):
    """One case for the board tool: the device sim with sim_args on sim_port, then the tool on
    port. Its exit status has to be code, every line of lines in what it printed, and no line
    of absent in it."""
    device = None
    try:
        if sim_args is not None:
            ready_dir = tempfile.mkdtemp()
            ready = Path(ready_dir) / "listening"
            device = subprocess.Popen([sim.as_posix(), "--serial", sim_port, "--ready-file", ready.as_posix(), *sim_args],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            deadline = time.time() + 15
            while not ready.exists():
                if device.poll() is not None or time.time() > deadline:
                    raise Disorder("the device sim did not take %s for the case %s" % (sim_port, name))
                time.sleep(0.05)
        try:
            result = subprocess.run([tool.as_posix(), port], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            raise Disorder("the board tool did not end on the case %s" % name)
    finally:
        stop(device)
    shown = result.stdout.strip().splitlines()
    # Judged together: the exit status, and the verdict of the last line
    verdict = "pm3_board_selftest: %s, exit %d" % ("PASS" if code == 0 else "FAIL", code)
    missing = [line for line in (verdict, *lines) if line not in result.stdout]
    found = [line for line in absent if line in result.stdout]
    last = shown[-1] if shown else ""
    if result.returncode != code or missing or found or not last.startswith(verdict):
        print("  FAIL   %s: exit %d, expected %d%s%s%s" % (name, result.returncode, code,
              ", without: " + "; ".join(missing) if missing else "",
              ", with: " + "; ".join(found) if found else "",
              "" if last.startswith(verdict) else ", last line: " + last))
        print("\n".join("         " + line for line in shown[-12:]))
        return False
    print("  ok     %s: exit %d, %s" % (name, code, last))
    return True


def serial_tests(sim, tool):
    """pm3_board_selftest over a virtual serial pair: the device sim holds one end, the tool the other."""
    pairs = virtual_pairs()
    if not pairs:
        # The boundary, said plainly: nothing was opened, the tool did not run
        print("no virtual serial pair of com0com in the registry of this machine: the serial transport")
        print("is not tested here, the board tool did not run; the protocol went over TCP only")
        print("board self-test over serial: NOT TESTED")
        return
    device_port, host_port = pairs[0]
    print("a virtual pair of com0com: the device sim on %s, the board tool on %s; no other port is opened" % (device_port, host_port))
    # What a confirmed power-off prints; none of it when the power-off is not confirmed
    confirmed_off = ["digital domain off: stage OFF, every enable pin and the AFE permit read 0"]
    cases = [
        ("the pass", device_port, [], host_port, 0,
         ["pm3_board_selftest: PASS, exit 0: %s, the 4096 bytes of burst 1 are the test source, the digital domain is off" % host_port,
          "8200 bytes in", "the self-test port answers after the load: the bitstream is confirmed",
          "every one of the 4096 bytes is the test source's", "digital domain off: stage OFF, every enable pin and the AFE permit read 0"]),
        ("one byte wrong", device_port, ["--scenario", "spi_flip"], host_port, 1,
         ["first mismatch at buffer offset 2048 (0x800): expected 0x35, read 0x6F", "digital domain off: stage OFF"]),
        ("the hold asked for again", device_port, ["--stall", "0x0191:2500"], host_port, 0,
         ["the hold of the digital domain:", "the domain is asked for again", "pm3_board_selftest: PASS, exit 0"]),
        ("the board gone from the port", device_port, ["--vanish", "0x0192"], host_port, 10,
         ["digital domain off: NOT CONFIRMED", "the firmware ends the hold by itself"]),
        ("the power does not come up", device_port, ["--scenario", "pg_timeout"], host_port, 7,
         ["the core did not reach its window", "digital domain off: stage OFF"]),
        ("a firmware without a bitstream", device_port, ["--scenario", "image_none"], host_port, 8,
         ["the firmware was built without a bitstream", "digital domain off: stage OFF"]),
        ("another board", device_port, ["--other-board"], host_port, 6,
         ["it is not the firmware of a PM3-Card-S1-SI2"]),  # the sim spells the name of another board into the version
        ("no such port", None, None, absent_port(), 3,
         ["Windows has no port of that name", "nothing was opened"]),
        ("the port in use", host_port, ["--mute"], host_port, 4,
         ["exists and cannot be opened"]),
        ("nothing answers", device_port, ["--mute"], host_port, 5,
         ["nothing answered the handshake"]),
        # A power-off is confirmed from one whole answer of CMD_STATUS after the request. The
        # sim tells CMD_STATUS the fault and keeps the enables and the stage of the firmware
        # at OFF: the tool has to fail on each, without the words of a confirmed power-off.
        # The first tool took these for an off: its search went through every line ever
        # printed, and one of the two lines it needed was always there from an earlier print
        ("the AFE permit on after the power-off", device_port, ["--permit", "0,0,1+"], host_port, 12,
         ["AFE........ permit 1, status snapshot 3", "the enable pins); AFE permit 1",
          "digital domain off: the AFE permit reads 1 after the request"],
         confirmed_off),
        ("the status without its AFE line", device_port, ["--status-lines", "no-afe-late"], host_port, 13,
         ["read back from this answer of CMD_STATUS: no AFE line", "digital domain off: NOT CONFIRMED, no AFE line"],
         confirmed_off),
        ("half of the pins in every status", device_port, ["--status-lines", "half"], host_port, 13,
         ["read back from this answer of CMD_STATUS: no AFE line", "FAIL, exit 13: at the start no AFE line"],
         confirmed_off),
        ("the mask of the enables against the pins", device_port, ["--mask-or", "8"], host_port, 13,
         ["the firmware's mask of the enables is 0x08, the pins read SYS 0 AUX 0 IO 0 AFE 0"],
         confirmed_off),
        ("the level of a pin unknown", device_port, ["--pin-fail", "afe"], host_port, 13,
         ["EN pins.... SYS 0 AUX 0 IO 0 AFE -1", "the reading of AFE failed (-1): its level is unknown"],
         confirmed_off),
        ("the status question without an answer at the power-off", device_port, ["--stall", "0x0108:3500:3"], host_port, 13,
         ["digital domain off: NOT CONFIRMED, CMD_STATUS has no answer in 3000 ms",
          "FAIL, exit 13: the self-test passed, the power-off is NOT CONFIRMED"],
         confirmed_off),
        ("the board gone at the status question of the power-off", device_port, ["--vanish", "0x0108:0:3"], host_port, 13,
         ["digital domain off: NOT CONFIRMED", "the power-off is NOT CONFIRMED"],
         confirmed_off),
        # The last answer counts, not an earlier one: the permit was 1 at the start, the
        # board was switched off, and the answer after that reads 0
        ("the AFE permit back to 0", device_port, ["--permit", "1,0"], host_port, 0,
         ["at the start the AFE permit reads 1", "AFE permit 0",
          "digital domain off: stage OFF, every enable pin and the AFE permit read 0 in one answer of CMD_STATUS"]),
    ]
    passed = 0
    for case in cases:
        passed += board_case(sim, tool, *case)
    print("board self-test over serial: %d of %d cases passed" % (passed, len(cases)))
    if passed != len(cases):
        raise Failed("%d of %d cases of the board self-test tool failed over the serial pair" % (len(cases) - passed, len(cases)))
    # The verdict of pm3_tests.sh is this line: it comes last
    print("board self-test over serial: PASS")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-dir", default=str(Path(tempfile.gettempdir()) / "pm3-loopback"))
    parser.add_argument("--cc", help="host C compiler")
    parser.add_argument("--cmake", help="path of cmake")
    parser.add_argument("--ninja", help="path of ninja")
    parser.add_argument("--mode", action="append", choices=modes(), dest="modes")
    parser.add_argument("--port", type=int, default=18888)
    parser.add_argument("--rtl", action="store_true", help="the transaction layer against the simulated RTL only")
    parser.add_argument("--gate", help="with --rtl: the directory of build.tcl, post.v, slow.sdf and fast.sdf of the routed netlist")
    parser.add_argument("--serial", action="store_true", help="the board self-test tool over a virtual serial pair")
    args = parser.parse_args()
    if args.cc:
        os.environ["CC"] = args.cc
    if args.cmake:
        os.environ["CMAKE"] = args.cmake
    if args.ninja:
        os.environ["NINJA"] = args.ninja
    if args.rtl and args.serial:
        parser.error("--rtl and --serial are two runs")

    sim, harness, _, board_tool = build(Path(args.build_dir), build_tools())
    if args.rtl:
        run_rtl(Path(args.build_dir), Path(args.gate) if args.gate else None)
        return
    if args.serial:
        serial_tests(sim, board_tool)
        return

    selected = args.modes or modes()
    failures = 0
    for mode in selected:
        print("\n=== mode %s" % mode, flush=True)
        why = run_mode(sim, harness, mode, args.port)
        failures += why is not None
        print("=== mode %s: %s" % (mode, "passed" if why is None else "FAILED, " + why), flush=True)

    print("\nloopback: %d of %d modes passed" % (len(selected) - failures, len(selected)))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    try:
        main()
    except Failed as why:
        print("run_loopback: a check failed: %s" % why, flush=True)
        sys.exit(EXIT_FAILED)
    except Missing as why:
        print("run_loopback: cannot run: %s" % why, file=sys.stderr, flush=True)
        sys.exit(EXIT_MISSING)
    except (subprocess.CalledProcessError, OSError) as why:
        # the build of the tools or their start, nothing was judged
        print("run_loopback: cannot run: %s" % why, file=sys.stderr, flush=True)
        sys.exit(EXIT_MISSING)
    except Disorder as why:
        print("run_loopback: the test itself is out of order: %s" % why, flush=True)
        sys.exit(EXIT_DISORDER)
