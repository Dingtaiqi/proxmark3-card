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
"""The continuous receive path of PM3-Card-SI3 in the simulator that comes with Vivado, run after
run, and what the runs say. From anywhere:

    python -I -B tools/si3_stream_run.py rtl     DEST [--jobs N] [--only NAME]...
    python -I -B tools/si3_stream_run.py rates   DEST [--jobs N]
    python -I -B tools/si3_stream_run.py pause   DEST --mode M [--half-ns H] [--host ps|ideal] [--resolution-us R]
    python -I -B tools/si3_stream_run.py netlist DEST NETLIST_DIR [--jobs N] [--short]
    python -I -B tools/si3_stream_run.py mutants DEST [--jobs N]

Every run is tools/si3_stream_sim.tcl in its own directory under DEST, with the
stream_cfg.txt it needs; what the bench said is in its xsim.log and trace.txt,
and in DEST/results.jsonl. The commands end with a table each, DEST/<command>.md.

rtl      the scenarios on the RTL, at 4 MHz with the numbers of the PS:
            unit         the decimator alone against the model (si3_iq_sim.tcl)
            protocol     the commands, cuts, a retry, STOP and a START over, the
                         clock stopping, a frame in a stream, the frame port alone
            iq           the sixteen cases of the model through the pins of the
                         converter and the SPI, read while the stream runs
            negative     a byte wrong and a pair missing, put there on purpose in
                         a good batch; a host slowed until the buffer overflows
            overflow_*   nobody reading until the buffer is full, then drained
            wrap_iq      100 ms of the stream with the host keeping up
            pauses_*     pauses with the host coming back between them
            throughput_* the source faster than the line: the bytes a second
            polls_max, gap_max   the same with a STATUS before every batch, and
                         with 25 us between transactions instead of 5
rates    the line at 4, 8, 16 and 32 MHz: the most it takes (mode 3), and whether
         it keeps up with the hi-rate stream and with the I/Q stream. 4 and 8 MHz
         have to pass; at 16 and 32 MHz the host is ideal, and what comes of it
         is the result: the first failing waveform stays in the run directory.
pause    how long the host may stay away. For one mode and one line, a pause is
         looked for that loses nothing and one that loses a pair, eight probes at
         a time until the two are within the resolution: the last with nothing
         lost, and the first with a pair lost. Each is held against its own
         prediction, the bytes the buffer had free when the host went away over
         the bytes a second coming in, and the first pair lost against the rule
         of the producer. Then the boundary once more with another pattern of
         reading, and in the I/Q mode with every pair given held against the model.
netlist  the key runs on the routed design at the slow and the fast corner: the
         seven short steps of the protocol, three cases of the model, the same
         seven at 16 MHz, and the overflow (long; --short leaves it out).
mutants  the RTL changed on purpose four times, and the bench has to see it: a
         Q rounded differently, a pair of every block not written, pairs dropped
         and not counted, a pair counted a clock before its Q is in the buffer.

The exit code is 0 when everything that had to pass passed and every mutant was
seen, 1 when one did not, 2 for what the machine lacks (Vivado, a netlist),
3 when a run itself was out of order. VIVADO is the vivado.bat to run.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True

TOOLS = Path(__file__).resolve().parent           # fpga/si3/tools
SI3 = TOOLS.parent                                 # fpga/si3
VIVADO = os.environ.get("VIVADO") or "D:/Amd/2025.2/Vivado/bin/vivado.bat"
SIM, UNIT, MODEL = TOOLS / "si3_stream_sim.tcl", TOOLS / "si3_iq_sim.tcl", TOOLS / "si3_iq_model.py"
PAIR_RATE = 211_875                                # pairs a second in the I/Q mode
IQ_BYTES, HI_BYTES = 2 * PAIR_RATE, 8 * PAIR_RATE  # 423750 and 1695000 bytes a second
BUFFER_PAIRS, BLOCK_PAIRS = 8192, 128
EXIT_FAILED, EXIT_MISSING, EXIT_DISORDER = 1, 2, 3
ECHO = ("stream:", "MISO moves", "host window", "window monitor", "window margins", "si3_iq_tb:", "si3 I/Q model")
# The line, each rate by half its period in ns, and the host asked of it. The
# numbers of the PS have MOSI valid 59 ns after the falling edge: more than half
# a period from 16 MHz up, where only a host without a window can be modelled
RATES = ((4, "125", "ps"), (8, "62.5", "ps"), (16, "31.25", "ideal"), (32, "15.625", "ideal"))
START = threading.Lock()       # two Vivado started in the same second fight over a file of the tool's own
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
NOWHERE = Path(".")


class Missing(Exception):
    pass


class Disorder(Exception):
    pass


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def design_sha256():
    """Over the RTL, the bench, the scripts and this file: one digest for a set of runs."""
    files = sorted((SI3 / "rtl").glob("*.sv")) + [SI3 / "sim" / "si3_stream_tb.sv", SIM, UNIT, MODEL, Path(__file__).resolve()]
    return hashlib.sha256("".join("%s %s\n" % (p.name, sha256(p)) for p in files).encode()).hexdigest()


def model(args):
    """A command of the model of the I/Q path: its exit code and what it said."""
    result = subprocess.run([sys.executable, "-I", "-B", MODEL.as_posix(), *args], capture_output=True, text=True, errors="replace")
    return result.returncode, (result.stdout + result.stderr).strip().splitlines()


class Run:
    """One simulation in its own directory under the destination."""

    def __init__(self, name, config=None, unit=False, netlist=None, corner="", vectors=0, cases=None, stops=None, pauses=None,
                 rtl=None, after=None, expect="pass"):
        self.name, self.config, self.unit = name, config or {}, unit
        self.netlist, self.corner = netlist, corner
        self.vectors, self.cases, self.stops, self.pauses = vectors, cases, stops, pauses
        self.rtl, self.after, self.expect = rtl, after, expect
        self.exit = self.model_exit = None
        self.lines, self.model_lines, self.seconds, self.error = [], [], 0.0, None

    def text(self, start):
        for line in self.lines:
            if line.startswith(start):
                return line
        return ""

    def numbers(self, start):
        """The numbers of the first line that begins so, ints or floats as written."""
        found = self.text(start)
        return [float(w) if "." in w else int(w) for w in NUMBER.findall(found)] if found else None

    @property
    def verdict(self):
        if self.exit is None:
            return "not run"
        said = self.exit == 0 and (any("stream: PASS," in line for line in self.lines) if not self.unit else True)
        said = said and not any("stream: FAIL" in line for line in self.lines) and self.model_exit in (None, 0)
        return "passed" if said else "failed"

    @property
    def where(self):
        """What ended a run that did not pass: the line of the bench."""
        for line in self.lines:
            if line.startswith("stream: FAIL") or "does not" in line:
                return line
        for line in self.model_lines:
            if "FAIL" in line:
                return line
        if self.error:
            return self.error
        # What the bench said comes first: the message of a $fatal is in its
        # log and, said again by the script, in the console. A tool that failed
        # to start leaves a line of its own in the console, before the script ran
        for log in (self.folder / "xsim.log", self.folder / "run.log"):
            if getattr(self, "folder", NOWHERE).is_dir() and log.is_file():
                for line in log.read_text(errors="replace").splitlines():
                    if line.startswith("Fatal:"):
                        return line
        log = getattr(self, "folder", NOWHERE) / "run.log"
        if log.is_file():
            for line in log.read_text(errors="replace").splitlines():
                if line.startswith(("ERROR:", "MISO moves inside", "ERROR: [VRFC")):
                    return line
        return "exit %s" % self.exit

    def record(self):
        return {"name": self.name, "config": self.config, "unit": self.unit, "netlist": self.netlist.as_posix() if self.netlist else "",
                "corner": self.corner, "rtl": self.rtl.as_posix() if self.rtl else "", "expect": self.expect,
                "exit": self.exit, "model_exit": self.model_exit, "verdict": self.verdict, "seconds": round(self.seconds, 1),
                "error": self.error, "lines": self.lines, "model": self.model_lines}


def simulate(dest, run):
    folder = dest / run.name
    run.folder = folder
    folder.mkdir(parents=True, exist_ok=True)
    for stale in list(folder.glob("iq_rtl_*.txt")) + [folder / n for n in ("trace.txt", "xsim.log", "iq_wave_rtl.txt")]:
        if stale.is_file():
            stale.unlink()
    try:
        if run.vectors:
            code, said = model(["vectors", folder.as_posix(), str(run.vectors)])
            if code != 0:
                raise Disorder("the model wrote no vectors: %s" % said[-1:] if said else "the model wrote no vectors")
            if run.cases is not None:
                (folder / "iq_cases.txt").write_text("".join("%s\n" % case for case in run.cases), newline="\n")
            if run.stops is not None:
                (folder / "iq_stops.txt").write_text("".join("%s %d %d\n" % stop for stop in run.stops), newline="\n")
        config = ""
        if run.pauses is not None:
            config += "pauses.txt\n"
            (folder / "pauses.txt").write_text("".join("%g\n" % pause for pause in run.pauses), newline="\n")
        elif (folder / "pauses.txt").is_file():
            (folder / "pauses.txt").unlink()
        (folder / "stream_cfg.txt").write_text("".join("%s %s\n" % (key, value) for key, value in run.config.items()), newline="\n")
        command = [VIVADO, "-mode", "batch", "-nolog", "-nojournal", "-source", (UNIT if run.unit else SIM).as_posix(), "-tclargs", folder.as_posix()]
        if run.netlist is not None:
            command += [run.netlist.as_posix(), run.corner]
        env = dict(os.environ)
        if run.rtl is not None:
            env["SI3_RTL"] = run.rtl.as_posix()
        # and its files under APPDATA are its own: those of the user's profile are
        # fought over by two Vivado started together
        own = Path(tempfile.mkdtemp(prefix="si3_vivado_"))
        env["APPDATA"] = str(own)
        start = time.time()
        # The tool writes files of its own as it starts for some ten seconds: two
        # Vivado inside that window of each other fail on them. One at a time starts
        with START:
            time.sleep(20)
            with open(folder / "run.log", "w") as log:
                process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env)
        run.exit = process.wait()
        run.seconds = time.time() - start
        shutil.rmtree(own, ignore_errors=True)
        log = folder / "xsim.log"
        if log.is_file():
            run.lines = [line for line in log.read_text(errors="replace").splitlines() if line.startswith(ECHO)]
        if run.after and run.exit == 0:
            # the first valid sample of the stream of the bench, as the bench says: where the model starts
            clock = run.numbers("stream: the first valid sample came with clock")
            code, said = model([run.after, folder.as_posix()] + ([str(int(clock[0]))] if run.after == "stream" and clock else [])
                               # the wave of the mixer is written by the unit bench alone
                               + (["--no-wave"] if run.after == "check" and not run.unit else []))
            run.model_exit = code
            run.model_lines = said
            run.lines += said
    except (RuntimeError, OSError) as what:
        run.error = str(what)
        if run.exit is None:
            run.exit = EXIT_DISORDER
    return run


def run_many(dest, runs, jobs):
    if not Path(VIVADO).is_file():
        raise Missing("vivado.bat is not at %s, set VIVADO" % VIVADO)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(lambda run: simulate(dest, run), runs))
    with open(dest / "results.jsonl", "a", newline="\n") as handle:
        for run in runs:
            handle.write(json.dumps(dict(run.record(), design_sha256=design_sha256())) + "\n")
    for run in runs:
        print("%-26s %-7s exit %s%s  %s" % (run.name, run.verdict, run.exit, "" if run.model_exit is None else ", model %s" % run.model_exit,
                                            "" if run.verdict == "passed" or run.expect == "any" else run.where[:200]), flush=True)
    return runs


def table(header, rows):
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]


def write(dest, name, title, blocks):
    """A Markdown page of paragraphs and tables: a block is a text or a (header, rows)."""
    text = ["# %s" % title, ""]
    for block in blocks:
        if isinstance(block, str):
            text += [block, ""]
        else:
            header, rows = block
            text += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
            text += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
            text += [""]
    (dest / name).write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")


def numbers_of(run, start, count):
    """The numbers of a line of the bench, or a row of dashes: the line did not come."""
    found = run.numbers(start)
    return found if found is not None and len(found) == count else ["-"] * count


def settled(runs):
    """0 when all that had to pass passed, 1 otherwise; what was asked to fail had to fail."""
    bad = [run for run in runs if run.verdict == "not run" or (run.expect == "pass" and run.verdict != "passed")
           or (run.expect == "fail" and run.verdict == "passed")]
    for run in bad:
        print("%s: %s, %s" % (run.name, run.verdict, run.where), file=sys.stderr)
    return EXIT_DISORDER if any(run.verdict == "not run" for run in bad) else EXIT_FAILED if bad else 0


# ---- rtl: the scenarios

RTL_RUNS = (
    ("unit", dict(unit=True, vectors=64000, after="check")),
    ("protocol", dict(config={"scenario": "protocol"})),
    ("iq", dict(config={"scenario": "iq"}, vectors=64000, after="check")),
    ("negative", dict(config={"scenario": "negative", "mode": 2})),
    ("overflow_iq", dict(config={"scenario": "overflow", "mode": 1, "preroll_us": 60000, "dump": 1}, after="stream")),
    ("overflow_hi", dict(config={"scenario": "overflow", "mode": 2, "preroll_us": 20000})),
    ("overflow_max", dict(config={"scenario": "overflow", "mode": 3, "preroll_us": 2000})),
    ("wrap_iq", dict(config={"scenario": "wrap", "mode": 1, "preroll_us": 100000, "dump": 1}, after="stream")),
    ("pauses_iq", dict(config={"scenario": "pause", "mode": 1, "preroll_us": 2000, "drain_us": 2000, "dump": 1}, pauses=[20000, 37000, 30000],
                    after="stream")),
    ("pauses_hi", dict(config={"scenario": "pause", "mode": 2, "preroll_us": 500, "drain_us": 500}, pauses=[3000, 8000, 5000])),
    ("throughput_iq", dict(config={"scenario": "throughput", "mode": 1, "batches": 100, "dump": 1}, after="stream")),
    ("throughput_hi", dict(config={"scenario": "throughput", "mode": 2, "batches": 100})),
    ("throughput_max", dict(config={"scenario": "throughput", "mode": 3, "batches": 200})),
    ("polls_max", dict(config={"scenario": "throughput", "mode": 3, "batches": 200, "polls": 1})),
    ("gap_max", dict(config={"scenario": "throughput", "mode": 3, "batches": 200, "gap_ns": 24800})),
)


def command_rtl(dest, jobs, only):
    runs = [Run(name, **what) for name, what in RTL_RUNS if not only or name in only]
    run_many(dest, runs, jobs)
    plain, quick = [], []
    for run in runs:
        if run.name.startswith(("throughput", "polls", "gap")):
            mode, _, _, payload, ns, rate, line_rate, polls, _, dropped = numbers_of(run, "stream: " + run.config["scenario"] + ":", 10)
            there = payload != "-"
            quick.append([run.name, run.config.get("polls", 0), run.config.get("gap_ns", 4800), mode, payload,
                          "%.0f" % ns if there else "-", "%.0f" % rate if there else "-", "%.0f" % line_rate if there else "-",
                          polls, dropped, run.verdict])
        elif run.unit:
            said = [line for line in run.model_lines if line.startswith("si3 I/Q model check")]
            plain.append([run.name, "%.0f s" % run.seconds, run.verdict, said[-1] if said else run.where])
        else:
            said = [line for line in run.lines if line.startswith("stream:") and not line.startswith(("stream: scenario", "stream: PASS", "stream: the first valid sample"))]
            plain.append([run.name, "%.0f s" % run.seconds, run.verdict, "<br>".join(said)[-900:] if run.verdict == "passed" else run.where])
    write(dest, "rtl.md", "The continuous receive path of PM3-Card-SI3: the scenarios on the RTL at 4 MHz",
          ["The I/Q stream is %d bytes a second, the hi-rate stream of the bench %d; the buffer holds %d pairs."
           % (IQ_BYTES, HI_BYTES, BUFFER_PAIRS),
           (["name", "seconds", "verdict", "what the bench said"], plain),
           (["name", "polls a batch", "gap ns", "mode", "payload bytes", "ns", "payload bytes a second", "bytes a second on the line",
             "STATUS polls", "pairs dropped", "verdict"], quick)])
    return settled(runs)


# ---- rates: the line

# How long a stream is watched at a rate of the line. The buffer of 8192 pairs postpones a loss by
# its fill time, not more: 10 ms when the line takes half of what the source makes, 22 ms when it
# takes 56 percent, as the line of 8 MHz does of the hi-rate stream. Twenty ms said nothing of that
RATE_US = 60000


def command_rates(dest, jobs):
    runs = []
    for mhz, half, host in RATES:
        expect = "pass" if mhz <= 8 else "any"
        runs += [Run("rate_%dm_max" % mhz, {"scenario": "throughput", "mode": 3, "batches": 300, "half_ns": half, "host": host}, expect=expect),
                 Run("rate_%dm_hi" % mhz, {"scenario": "rate", "mode": 2, "preroll_us": RATE_US, "half_ns": half, "host": host}, expect=expect),
                 Run("rate_%dm_iq" % mhz, {"scenario": "rate", "mode": 1, "preroll_us": RATE_US, "half_ns": half, "host": host}, expect=expect)]
    run_many(dest, runs, jobs)
    rows = []
    for mhz, half, host in RATES:
        top, hi, iq = runs[3 * RATES.index((mhz, half, host)):3 * RATES.index((mhz, half, host)) + 3]
        _, _, _, payload, ns, rate, line_rate, _, _, top_dropped = numbers_of(top, "stream: throughput:", 10)
        _, _, _, _, _, _, _, _, hi_made, hi_dropped = numbers_of(hi, "stream: rate:", 10)
        _, _, _, _, _, _, _, _, iq_made, iq_dropped = numbers_of(iq, "stream: rate:", 10)
        margins = top.text("window margins")
        spare = NUMBER.findall(margins.split("hold side")[0].split("to spare")[1].split("ns")[0]) if "to spare" in margins else ["-"]
        rows.append([mhz, host, "%.0f" % (mhz * 1_000_000 / 8), "%.0f" % rate if payload != "-" else "-",
                     "%.0f" % line_rate if payload != "-" else "-",
                     "%s of %s" % (hi_dropped, hi_made) if hi_made != "-" else top.where[:80],
                     "%s of %s" % (iq_dropped, iq_made) if iq_made != "-" else top.where[:80],
                     "%s / %s / %s" % (top.verdict, hi.verdict, iq.verdict), spare[0]])
    write(dest, "rates.md", "The line of the nRF at 4, 8, 16 and 32 MHz: what it takes, and whether the streams keep up",
          ["The most the line takes is mode 3, the source faster than the line, the host reading batch after batch of 128 pairs: "
           "the payload a second with the seven bytes of header of a batch and the 5 us between transactions in. "
           "The I/Q stream is %d bytes a second, the hi-rate stream %d; with a fifth to spare %d and %d." % (
               IQ_BYTES, HI_BYTES, IQ_BYTES * 6 // 5, HI_BYTES * 6 // 5),
           "The two streams were read for %d ms each at every rate. The buffer of %d pairs postpones a loss by the time it "
           "takes to fill, and no longer: a stream that loses none in that window has the line to itself, one that loses "
           "from the start is faster than its line. The verdicts of the bench are its own: a run with pairs dropped, and "
           "every one of them accounted for, passes it; the column of the dropped says whether the stream kept up. "
           "At 16 and 32 MHz the host is ideal, without the window of the PS: MISO of this design moves up to 23 ns after "
           "the falling edge, more than the window leaves from 32 MHz up, and the bench stops there." % (RATE_US // 1000, BUFFER_PAIRS),
          (["SCK MHz", "host", "the limit, bytes a second", "payload bytes a second, the most", "bytes a second on the line",
            "hi-rate stream: pairs dropped of made in the window", "I/Q stream: pairs dropped of made in the window",
            "verdict of the bench: most, hi-rate, I/Q", "MISO quiet before the sampling edge, ns, the least"],
           rows)])
    return settled(runs)


# ---- pause: how long the host may stay away

def free_pairs(written, consumed):
    """By the rule of the producer: 64 blocks, a block is taken only when it is free whole, and the
    pair at the boundary of a block with none free is the first dropped."""
    return consumed // BLOCK_PAIRS * BLOCK_PAIRS + BUFFER_PAIRS - written


def pause_facts(run):
    """Of a run of the pause scenario: how long the host was away, what the buffer held when it
    went, what was dropped, and the first number the reader saw lost."""
    at = run.numbers("stream: pause 0:")
    end = run.numbers("stream: pause: mode")
    if at is None or end is None or len(at) < 6 or len(end) < 11:
        raise Disorder("%s: the bench said no pause: %s" % (run.name, run.where))
    return {"pause": at[1], "level": at[2], "written": at[3], "consumed": at[4], "dropped": end[7], "first_lost": end[10], "run": run}


def probe(dest, mode, half, host, pause_us, label, jobs, batch=None, polls=0, dump=0):
    config = {"scenario": "pause", "mode": mode, "half_ns": half, "host": host, "pause_us": "%.3f" % pause_us, "preroll_us": 1000}
    if dump:
        config["dump"] = 1
    if polls:
        config["polls"] = polls
    if batch:
        config["batch"] = batch
    (run,) = run_many(dest, [Run("pause_m%d_%s" % (mode, label), config, after="stream" if dump else None)], jobs)
    if run.verdict != "passed":
        raise Disorder("%s: %s" % (run.name, run.where))
    return pause_facts(run)


def boundary(dest, mode, half, host, resolution, jobs):
    """The last pause with nothing lost and the first with a pair lost, within the resolution."""
    rate = {1: PAIR_RATE, 2: 4 * PAIR_RATE}.get(mode)
    guess = {1: 20000.0, 2: 5000.0, 3: 200.0}[mode]
    seen = {}

    def ask(points, label):
        out = []
        for k, point in enumerate(points):
            facts = probe(dest, mode, half, host, point, "%s_%d" % (label, k), jobs)
            seen[point] = facts
            out.append(facts)
        return out

    low, high = guess, guess * 2
    first = ask([low, high], "bracket")
    if first[0]["dropped"]:                # the guess already loses: halve until one holds
        while first[0]["dropped"]:
            high, low = low, low / 2
            (first,) = ask([low], "down")
    elif not first[1]["dropped"]:          # the double still holds: double until one loses
        while not first[1]["dropped"] and high < 2_000_000:
            low, high = high, high * 2
            (first,) = ask([high], "up")
    good, bad = low, high
    rounds = 0
    while bad - good > resolution and rounds < 8:
        facts = ask([good + (bad - good) * (k + 1) / 9.0 for k in range(8)], "round%d" % rounds)
        good = max([f["pause"] for f in facts if not f["dropped"]] + [good])
        bad = min([f["pause"] for f in facts if f["dropped"]] + [bad])
        rounds += 1
    return good, bad, seen, rate


def command_pause(dest, mode, half, host, resolution, jobs):
    mhz = 2000 / float(half)
    good, bad, seen, rate = boundary(dest, mode, half, host, resolution, jobs)
    rows = []
    for what, point in (("the last pause with nothing lost", good), ("the first pause with a pair lost", bad)):
        f = seen[point]
        free = free_pairs(f["written"], f["consumed"])
        # the reader never crosses a block and the first pair lost opens one: the number it saw lost is that
        first = f["consumed"] // BLOCK_PAIRS * BLOCK_PAIRS + BUFFER_PAIRS
        rows.append([what, "%.3f" % f["pause"], f["level"], f["written"], f["consumed"], free, 2 * free,
                     "%.3f" % (free / rate * 1e6) if rate else "no fixed rate in mode 3",
                     f["dropped"], f["first_lost"] if f["dropped"] else "-", first,
                     "the same" if not f["dropped"] or f["first_lost"] == first else "NOT the same"])
    # The boundary with another pattern of reading: batches of 64 pairs and a STATUS before every batch
    again = []
    for side, point in (("under the boundary", good), ("over the boundary", bad)):
        f = probe(dest, mode, half, host, point, "again_%s" % side.split()[0], jobs, batch=64, polls=1)
        predicted = free_pairs(f["written"], f["consumed"]) / rate * 1e6 if rate else f["pause"]
        again.append([side, "%.3f" % f["pause"], f["written"], f["consumed"], "%.3f" % predicted, f["dropped"],
                      "as predicted" if (f["dropped"] > 0) == (f["pause"] > predicted) else "NOT as predicted"])
    # In the I/Q mode every pair given over the boundary is the model's: data that says nothing of its number
    model_line = "mode %d: not an I/Q stream" % mode
    model_ok = True
    if mode == 1:
        model_line = probe(dest, mode, half, host, bad, "again_model", jobs, dump=1)["run"].model_lines[-1]
        model_ok = model_line.startswith("si3 I/Q stream check: PASS")
    write(dest, "pause.md", "How long the nRF may stay away from the line: mode %d at %g MHz, host %s" % (mode, mhz, host),
          ["The buffer holds %d pairs in 64 blocks. A pair is written only into a block that is free whole, and the pair at "
           "the boundary of a block with none free is the first dropped: so the bytes the buffer has free when the host goes "
           "away, over the bytes a second coming in, say how long that is. The level is what was in the buffer when the host "
           "went away; the free bytes count the block the host had half read as taken. The last column: the first number the "
           "reader saw lost is the one the rule names." % BUFFER_PAIRS,
          (["pause", "us", "level, pairs", "written", "consumed", "free pairs", "free bytes", "free bytes over the rate, us",
            "pairs dropped", "first number seen lost", "the rule says", "the two"], rows),
          ["Once more, with batches of 64 pairs and a STATUS before every batch:"],
          (["side", "pause, us", "written", "consumed", "free bytes over the rate, us", "pairs dropped", "the prediction"], again)],
          ["The I/Q mode over the boundary, every pair given held against the model: " + model_line])
    ok = rows[1][-1] == "the same" and all(row[-1] == "as predicted" for row in again) and model_ok
    return 0 if ok else EXIT_FAILED


# ---- netlist

def command_netlist(dest, netlist, jobs, short, only):
    netlist = Path(netlist)
    missing = [name for name in ("post.v", "slow.sdf", "fast.sdf") if not (netlist / name).is_file()]
    if missing:
        raise Missing("%s is not the output of si3_build.tcl, %s is missing" % (netlist, missing))
    runs = []
    for corner in ("slow", "fast"):
        runs += [Run("gate_%s_protocol" % corner, {"scenario": "protocol", "steps": 7}, netlist=netlist, corner=corner),
                 Run("gate_%s_iq" % corner, {"scenario": "iq"}, netlist=netlist, corner=corner, vectors=16000,
                     cases=["tone_q", "tone_37", "random"], stops=[("random", 8000, 37)], after="check"),
                 Run("gate_%s_w16" % corner, {"scenario": "protocol", "steps": 7, "half_ns": "31.25", "host": "ideal"}, netlist=netlist, corner=corner, expect="any")]
        if not short:
            runs.append(Run("gate_%s_overflow" % corner, {"scenario": "overflow", "mode": 3, "preroll_us": 2000, "half_ns": "62.5"}, netlist=netlist, corner=corner))
    runs = [run for run in runs if not only or run.name in only]
    run_many(dest, runs, jobs)
    rows = []
    for run in runs:
        said = [line for line in run.model_lines if line.startswith("si3 I/Q model check")] or \
               [line for line in run.lines if line.startswith("stream:") and not line.startswith("stream: scenario") and not line.startswith("stream: PASS")]
        rows.append([run.name, "%.0f s" % run.seconds, run.verdict, run.where if run.verdict != "passed" else "<br>".join(said)[:600]])
    write(dest, "netlist.md", "The continuous receive path of PM3-Card-SI3 on the routed design, %s" % netlist.as_posix(),
          [([ "name", "seconds", "verdict", "what the bench said"], rows)])
    return settled(runs)


# ---- mutants: the bench has to see a change made on purpose

# name, the file, what the change is, the lines changed (each there once), and
# the runs that have to see it
MUTANTS = (
    ("iq_byte", "si3_iq_dsp.sv", "the low bit of I of every pair of a full window the other way up",
     (("i_pair<=sat8((scaled_i+35'sd8388608)>>>24);",
       "i_pair<=sat8((scaled_i+35'sd8388608)>>>24)^(window_length==8'd189?8'd1:8'd0);"),),
     (dict(unit=True, vectors=64000, after="check"), dict(config={"scenario": "iq"}, vectors=64000, after="check"))),
    ("skip_pair", "si3_stream_producer.sv", "the tenth pair of every block is not written: the buffer keeps what was there",
     (("wr_en<=1;wr_addr<={in_hand[12:0],1'b1};wr_data<={tag_q,q_now};",
       "wr_en<=in_hand[6:0]!=7'd9;wr_addr<={in_hand[12:0],1'b1};wr_data<={tag_q,q_now};"),),
     (dict(config={"scenario": "throughput", "mode": 2, "batches": 10}),)),
    ("silent_drop", "si3_stream_producer.sv", "pairs dropped and not counted",
     (("wire [31:0] dropped_next=drop?dropped+32'd1:(over?32'd0:dropped);", "wire [31:0] dropped_next=over?32'd0:dropped;"),),
     (dict(config={"scenario": "overflow", "mode": 3, "preroll_us": 2000}),)),
    ("count_early", "si3_stream_producer.sv",
     "a pair counted a clock before its Q is in the buffer: where the clock of the converter stops in between, the port "
     "gives a pair whose Q is not there",
     (("state<=BYTE_Q;", "state<=BYTE_Q;q_out<=1;"), ("state<=IDLE;q_out<=1;", "state<=IDLE;")),
     (dict(config={"scenario": "throughput", "mode": 2, "batches": 10}),)),
)


def command_mutants(dest, jobs):
    runs, rows = [], []
    for name, source, why, changes, probes in MUTANTS:
        copy = dest / name / "rtl"
        if copy.is_dir():
            shutil.rmtree(copy)
        shutil.copytree(SI3 / "rtl", copy)
        path = copy / source
        text = path.read_text(encoding="utf-8")
        for old, new in changes:
            if text.count(old) != 1:
                raise Disorder("%s: the line to change is not there once in %s: %s" % (name, source, old))
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8", newline="\n")
        for k, what in enumerate(probes):
            runs.append(Run("%s_%d" % (name, k), rtl=copy, expect="fail", **what))
    run_many(dest, runs, jobs)
    for name, source, why, changes, probes in MUTANTS:
        for run in (r for r in runs if r.name.startswith(name + "_")):
            rows.append([run.name, "%s: %s" % (source, why), run.verdict, run.where[:400]])
    write(dest, "mutants.md", "The RTL changed on purpose, and what the bench said of it",
          [(["name", "the change", "verdict (failed is what was asked)", "what the bench said"], rows)])
    return settled(runs)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["rtl", "rates", "pause", "netlist", "mutants"])
    parser.add_argument("dest", type=Path, help="where the runs go, one directory each")
    parser.add_argument("--jobs", type=int, default=4, help="how many simulations at a time (default: 4)")
    parser.add_argument("--only", action="append", default=None, help="one run by name, again and again")
    parser.add_argument("--mode", type=int, choices=[1, 2, 3], default=1, help="pause: 1 the I/Q stream, 2 the hi-rate stream, 3 as fast as the buffer takes")
    parser.add_argument("--half-ns", default="125", help="pause: half the period of SCK (default: 125, 4 MHz)")
    parser.add_argument("--host", choices=["ps", "ideal"], default="ps")
    parser.add_argument("--resolution-us", type=float, default=10.0, help="pause: the last good and the first bad within this (default: 10)")
    parser.add_argument("--netlist", type=Path, default=None, help="netlist: the output directory of si3_build.tcl")
    parser.add_argument("--short", action="store_true", help="netlist: without the overflow, which is long")
    args = parser.parse_args()
    if args.command == "netlist" and args.netlist is None:
        parser.error("netlist wants --netlist DIR")
    args.dest.mkdir(parents=True, exist_ok=True)
    try:
        if args.command == "rtl":
            code = command_rtl(args.dest, args.jobs, args.only)
        elif args.command == "rates":
            code = command_rates(args.dest, args.jobs)
        elif args.command == "pause":
            code = command_pause(args.dest, args.mode, args.half_ns, args.host, args.resolution_us, args.jobs)
        elif args.command == "netlist":
            code = command_netlist(args.dest, args.netlist, args.jobs, args.short, args.only)
        else:
            code = command_mutants(args.dest, args.jobs)
        fingerprint = design_sha256()
        with open(args.dest / "design_sha256.txt", "a", newline="\n") as handle:
            handle.write("%s %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), args.command, fingerprint))
        print("%s: %s, the design and its bench %s, in %s" % (args.command, "PASS" if code == 0 else "FAIL (exit %d)" % code, fingerprint[:16], args.dest))
        return code
    except (Missing, Disorder) as what:
        print("%s: %s" % (type(what).__name__, what), file=sys.stderr)
        return EXIT_MISSING if isinstance(what, Missing) else EXIT_DISORDER


if __name__ == "__main__":
    sys.exit(main())
