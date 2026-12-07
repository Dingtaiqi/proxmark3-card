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
"""The continuous I/Q path of PM3-Card-SI3 as numbers: the design, written once
here from its description, and the test vectors of its RTL.

    python -I -B si3_iq_model.py table  OUT.sv        the sine table as SystemVerilog
    python -I -B si3_iq_model.py vectors OUTDIR        ADC codes and the I/Q expected of them
    python -I -B si3_iq_model.py check OUTDIR         what the RTL delivered, against the model
    python -I -B si3_iq_model.py analysis             gain, phase, pass-band and stop-band

The design, sample by sample, a sample being the 8-bit code of the converter
taken at the falling edge of the returned clock:

  code        unsigned, 0 to 255, the centre at 128: x = code - 128, -128 to 127.
              (An assumption about the converter, not a measurement of it.)
  oscillator  a phase accumulator of 32 bits, +FTW a sample, from 0 at the
              first valid sample. The phase is cut to its top ten bits u.
  mixer       c = cosv(u) and s = sinv(u), integers -127 to 127 from one table
              of 256 entries, T[k] = round(127 cos(2 pi (k + 0.5) / 1024)), read
              by quadrant: the cosine of the phase (u + 0.5) / 1024 turns, and the
              same cosine a quarter turn back for the sine. I accumulates x*c,
              Q accumulates -x*s. A tone at the oscillator and phase phi gives
              I = A cos phi, Q = A sin phi; a tone delta above it turns by
              +2 pi delta t a second, as e^(-j w t) would.
  decimator   a phase accumulator of 339 a sample, modulo 64000: a pair comes
              out at the sample that makes it carry, 339 pairs in 64000 samples.
              The pair is the mean of the products over the samples since the
              pair before, 188 or 189 of them, the carrying sample included.
              The window is 4.72 us, the 64 clocks of the 13.56 MHz reader upstream.
  output      round(sum * 2 / (127 * length)), to -128 to 127, saturated.

The rounding adds a half and shifts arithmetically: exactly one half goes up.
"""
import math
import sys
from pathlib import Path

FS = 40_000_000
LO_HZ = 847_500
FTW = round(2 ** 32 * 339 / 16000)  # 90999620: 847500.0004 Hz, a third of a millihertz off
PHASE_BITS = 32
PHASE_TOP = 10                      # bits of the phase the table sees
DEC_STEP, DEC_MOD = 339, 64_000     # 211875 pairs a second
AMP = 127
SHIFT = 24
SCALE = {188: round(2 ** 25 / (127 * 188)), 189: round(2 ** 25 / (127 * 189))}  # 1405 and 1398
STREAM_SEED = 0x94A7DA31


def floor_half_up(x):
    return int(math.floor(x + 0.5))


def table():
    return [floor_half_up(AMP * math.cos(2 * math.pi * (k + 0.5) / 1024)) for k in range(256)]


TABLE = table()


def cosv(u):
    """The table at phase u, 0 to 1023: 127 cos(2 pi (u + 0.5) / 1024) rounded."""
    quadrant, index = (u >> 8) & 3, u & 255
    magnitude = TABLE[255 - index] if quadrant & 1 else TABLE[index]
    return -magnitude if (quadrant & 1) ^ (quadrant >> 1) else magnitude


def sinv(u):
    """The sine of the same phase: the cosine a quarter turn back."""
    return cosv((u - 256) & 1023)


def sat8(value):
    return -128 if value < -128 else 127 if value > 127 else value


def iq_stream(codes, phase0=0):
    """The pairs the design makes of the codes: (pair, last sample, length, I, Q), one a list entry."""
    phase, dec = phase0, 0
    acc_i = acc_q = length = 0
    pairs = []
    for n, code in enumerate(codes):
        x = code - 128
        u = phase >> (PHASE_BITS - PHASE_TOP)
        acc_i += x * cosv(u)
        acc_q -= x * sinv(u)
        length += 1
        dec += DEC_STEP
        if dec >= DEC_MOD:
            dec -= DEC_MOD
            pairs.append((len(pairs), n, length,
                          sat8((acc_i * SCALE[length] + (1 << (SHIFT - 1))) >> SHIFT),
                          sat8((acc_q * SCALE[length] + (1 << (SHIFT - 1))) >> SHIFT)))
            acc_i = acc_q = length = 0
        phase = (phase + FTW) % (1 << PHASE_BITS)
    return pairs


def iq_runs(codes, runs):
    """The design over a clock that stops and comes back: `runs` are (first sample, count) of the
    valid stretches of the codes. A stretch starts a window at phase 0, and the window that ends on
    the last sample of a stretch that stopped is not output: the sample after it would end it."""
    pairs = []
    for first, count in runs:
        part = codes[first:] if count is None else codes[first:first + count]
        got = iq_stream(part)
        if count is not None and got and got[-1][1] == count - 1:
            got = got[:-1]
        pairs.extend(got)
    return pairs


def tone(codes_count, amplitude, phase_cycles, offset_hz=0.0):
    """Codes of a cosine of `amplitude` around the centre, at the oscillator plus `offset_hz`."""
    return [min(255, max(0, floor_half_up(128 + amplitude * math.cos(
        2 * math.pi * (LO_HZ + offset_hz) * n / FS + 2 * math.pi * phase_cycles))))
            for n in range(codes_count)]


def xorshift(codes_count, seed=STREAM_SEED):
    x, codes = seed, []
    for _ in range(codes_count):
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        codes.append(x & 255)
    return codes


SAMPLES = 64_000
CASES = [
    ("dc128", [128] * SAMPLES, "the centre code, nothing moves"),
    ("dc0", [0] * SAMPLES, "code 0: -128 against the oscillator"),
    ("dc255", [255] * SAMPLES, "code 255: +127 against the oscillator"),
    ("tone_i", tone(SAMPLES, 100, 0.0), "a tone at the oscillator, in phase: I = 100, Q = 0"),
    ("tone_q", tone(SAMPLES, 100, 0.25), "a quarter turn on: I = 0, Q = +100"),
    ("tone_mq", tone(SAMPLES, 100, -0.25), "a quarter turn back: I = 0, Q = -100"),
    ("tone_37", tone(SAMPLES, 100, 37 / 360), "37 degrees: I = 100 cos, Q = 100 sin"),
    ("off_p10k", tone(SAMPLES, 100, 0.0, 10_000), "10 kHz above the oscillator"),
    ("off_p50k", tone(SAMPLES, 100, 0.0, 50_000), "50 kHz above the oscillator"),
    ("off_m100k", tone(SAMPLES, 100, 0.0, -100_000), "100 kHz below the oscillator"),
    ("full_37", tone(SAMPLES, 127.5, 37 / 360), "full scale at both ends of the code, 37 degrees"),
    ("square_i", [255 if math.cos(2 * math.pi * LO_HZ * n / FS) >= 0 else 0 for n in range(SAMPLES)],
     "a square wave between the ends of the code, in phase: saturation"),
    ("image", tone(SAMPLES, 120, 0.0, 1_695_000), "a tone at twice the oscillator: the image the mixer makes"),
    ("random", xorshift(SAMPLES), "the stream of the bench, xorshift32 from 94a7da31"),
]
# The tones the RTL is calibrated with, by hand and not through the model: what a
# tone of 100 at phase phi must give, I = 100 cos phi and Q = 100 sin phi.
CALIBRATION = [("tone_i", 0.0), ("tone_q", 0.25), ("tone_mq", -0.25), ("tone_37", 37 / 360)]
# The stops of the clock in the middle of a case: (case, first sample of the stop, clocks without the clock)
STOPS = [("random", 31_777, 37), ("tone_37", 1_001, 3)]


def to_signed(value):
    return value - 256 if value > 127 else value


def stop_of(name):
    """The stop of a case, if its name ends in _stop."""
    for case, first, length in STOPS:
        if name == case + "_stop":
            return case, first, length
    return None


def write_table(path):
    body = "\n".join("        8'd%3d: magnitude = 8'd%3d;" % (k, TABLE[k]) for k in range(256))
    text = """`timescale 1ns/1ps
// Generated by fpga/si3/tools/si3_iq_model.py: the magnitude table of the
// oscillator of the continuous I/Q path. T[k] = round(127 cos(2 pi (k + 0.5) / 1024)),
// 0 to 127. The sign and the quadrant are si3_iq_dsp.sv's, as the model's are.
module si3_iq_table(
    output reg [7:0] magnitude,
    input      [7:0] index);

    always @* begin
        case (index)
%s
            default: magnitude = 8'd0;
        endcase
    end
endmodule
""" % body
    Path(path).write_text(text, encoding="utf-8", newline="\n")
    print("the table of 256 entries written to %s" % path)


def write_vectors(outdir):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, codes, why in CASES:
        pairs = iq_stream(codes)
        (out / ("iq_in_%s.hex" % name)).write_text("".join("%02x\n" % code for code in codes), encoding="ascii", newline="\n")
        # pair, length of its window, I and Q as the bytes of the wire
        (out / ("iq_exp_%s.txt" % name)).write_text(
            "".join("%d %d %d %d\n" % (pair, length, i + 256 if i < 0 else i, q + 256 if q < 0 else q)
                    for pair, _, length, i, q in pairs), encoding="ascii", newline="\n")
        rows.append((name, len(codes), len(pairs), why))
    (out / "iq_cases.txt").write_text("".join("%s\n" % name for name, _, _ in CASES), encoding="ascii", newline="\n")
    (out / "iq_stops.txt").write_text("".join("%s %d %d\n" % stop for stop in STOPS), encoding="ascii", newline="\n")
    print("%d cases written to %s, %d samples each, and %d stops of the clock" % (len(rows), outdir, SAMPLES, len(STOPS)))
    for name, _, count, why in rows:
        print("  %-10s %4d pairs  %s" % (name, count, why))


def delivered(outdir, name):
    """The pairs a bench delivered for a case: `number I Q [sample]` a line, the bytes as they came
    off the wire, and the sample at the input when the pair came, where the bench knows it."""
    path = Path(outdir) / ("iq_rtl_%s.txt" % name)
    if not path.is_file():
        return None
    return [[int(word) for word in line.split()] for line in path.read_text(encoding="ascii").splitlines()
            if line.strip()]


def calibrate(outdir):
    """Gain and phase from the RTL's own outputs of known tones, against A cos phi and A sin phi."""
    failed = 0
    print("calibration: the mean of what the RTL delivered, against 100 cos phi and 100 sin phi by hand")
    for name, phi in CALIBRATION:
        got = delivered(outdir, name)
        if not got:
            print("  FAIL %-10s nothing delivered" % name)
            failed += 1
            continue
        mean_i = sum(to_signed(g[1]) for g in got) / len(got)
        mean_q = sum(to_signed(g[2]) for g in got) / len(got)
        amplitude = math.hypot(mean_i, mean_q)
        phase = math.atan2(mean_q, mean_i) / (2 * math.pi)
        good = abs(amplitude - 100) < 2 and abs((phase - phi + 0.5) % 1 - 0.5) * 360 < 2
        print("  %-4s %-10s I %8.3f (want %8.3f)  Q %8.3f (want %8.3f)  amplitude %.3f, phase %+.3f degrees" % (
            "ok" if good else "FAIL", name, mean_i, 100 * math.cos(2 * math.pi * phi), mean_q, 100 * math.sin(2 * math.pi * phi),
            amplitude, ((phase - phi + 0.5) % 1 - 0.5) * 360))
        failed += 0 if good else 1
    return failed


def bytes_of(pairs):
    return [(i + 256 if i < 0 else i, q + 256 if q < 0 else q) for _, _, _, i, q in pairs]


def check_wave(outdir):
    """The mixer of the RTL over a whole turn, `phase c s` a line in iq_wave_rtl.txt, against the table."""
    path = Path(outdir) / "iq_wave_rtl.txt"
    if not path.is_file():
        print("  FAIL the mixer wrote no wave")
        return 1
    rows = [[int(word) for word in line.split()] for line in path.read_text(encoding="ascii").splitlines() if line.strip()]
    wrong = [(u, c, s) for u, c, s in rows if to_signed(c) != cosv(u) or to_signed(s) != sinv(u)]
    if len(rows) != 1024 or wrong:
        u, c, s = wrong[0] if wrong else (0, 0, 0)
        print("  FAIL the mixer over 1024 phases: %0d rows, %d phases off, the first phase %d: c %d s %d, the table's %d %d" % (
            len(rows), len(wrong), u, to_signed(c), to_signed(s), cosv(u), sinv(u)))
        return 1
    # The wave as numbers, by hand: its fundamental, and what a tone at the
    # oscillator comes to, mixed sample by sample in the doubles of the model
    import cmath
    wave = [complex(cosv(u), sinv(u)) for u in range(1024)]
    fundamental = abs(sum(w * cmath.exp(-2j * math.pi * u / 1024) for u, w in enumerate(wave))) / 1024
    print("  ok    the mixer over 1024 phases is the table's: c = %d at phase 0, %d at 256, %d at 512; s = %d at 256; amplitude %.4f" % (
        cosv(0), cosv(256), cosv(512), sinv(256), fundamental))
    return 0


def check(outdir, stop_cases=True):
    """What the RTL delivered, `number I Q` a line in iq_rtl_<case>.txt, against the model. A bench
    that took the latency down adds the sample at the input; it is read against the model's windows."""
    failed = check_wave(outdir)
    failed += calibrate(outdir)
    compared = 0
    latencies = []
    print("against the model:")
    wanted = [(name, codes, None) for name, codes, _ in CASES]
    if stop_cases:
        wanted += [(case + "_stop", dict((n, c) for n, c, _ in CASES)[case], (first, length)) for case, first, length in STOPS]
    hint = None
    for name, codes, stop in wanted:
        got = delivered(outdir, name)
        if got is None:
            print("  FAIL  %-14s the RTL delivered nothing" % name)
            failed += 1
            continue
        if [g[0] for g in got] != list(range(len(got))):
            print("  FAIL  %-14s the numbers of the pairs are not 0, 1, 2, ..." % name)
            failed += 1
            continue
        # The first valid sample is not the first code of the file when a clock
        # had to start: the model is started at the code that fits. With a stop
        # there is no search: the run begins at code 0 and again at the stop.
        if stop:
            first, length = stop
            moved = iq_runs(codes, [(0, first), (first, None)])
            offset, differ = 0, sum(1 for a, b in zip(bytes_of(moved), got) if a != tuple(b[1:3])) + abs(len(moved) - len(got))
        else:
            order = ([hint] if hint is not None else []) + [o for o in range(64) if o != hint]
            differ, offset, moved = None, None, None
            for candidate in order:
                tried = iq_stream(codes[candidate:])
                now = sum(1 for a, b in zip(bytes_of(tried), got) if a != tuple(b[1:3])) + abs(len(tried) - len(got))
                if differ is None or now < differ:
                    differ, offset, moved = now, candidate, tried
                if now == 0:
                    break
            hint = offset
        compared += len(got)
        if differ == 0:
            note = ""
            if len(got[0]) > 3 and not stop:
                # The sample at the input when each pair came, against the last of its window
                gaps = sorted(set(g[3] - offset - last for g, (_, last, _, _, _) in zip(got, moved)))
                latencies.extend(gaps)
                note = "; the pair came %s clocks after the sample that ended its window" % ", ".join(str(g) for g in gaps)
            print("  ok    %-14s %4d pairs, every one the model's, the first valid sample is code %d%s" % (name, len(got), offset, note))
        else:
            failed += 1
            first = next((k for k, (a, b) in enumerate(zip(moved, got)) if (a[3], a[4]) != (to_signed(b[1]), to_signed(b[2]))), -1)
            print("  FAIL  %-14s %d pairs differ or are missing of %d (the first at %d); the model from code %d has %d" % (
                name, differ, len(got), first, offset, len(moved)))
            if first >= 0:
                print("        want I %d Q %d, got I %d Q %d" % (
                    moved[first][3], moved[first][4], to_signed(got[first][1]), to_signed(got[first][2])))
    print("si3 I/Q model check: %s, %d pairs compared, %d checks failed%s" % (
        "PASS" if not failed else "FAIL", compared, failed,
        "; the pair comes %s clocks after the sample that ended its window" % " or ".join(str(g) for g in sorted(set(latencies))) if latencies else ""))
    return 1 if failed else 0


def ideal_ddc(codes, pairs, offset_hz=0.0):
    """What a perfect mixer and the same windows make of the codes: unquantized, in doubles."""
    out = []
    for _, last, length, _, _ in pairs:
        first = last + 1 - length
        acc = 0j
        for n in range(first, last + 1):
            x = codes[n] - 128
            acc += x * complex(math.cos(2 * math.pi * (LO_HZ + offset_hz) * n / FS),
                               -math.sin(2 * math.pi * (LO_HZ + offset_hz) * n / FS))
        out.append(acc * 2 / length)
    return out


def complex_mean(values):
    return sum(values) / len(values)


def analysis():
    import cmath
    print("oscillator: word %d of 32 bits = round(2^32 * 339 / 16000), %.4f Hz, %+.4f Hz off 847500" % (
        FTW, FTW * FS / 2 ** 32, FTW * FS / 2 ** 32 - LO_HZ))
    print("pairs a second: %d, %.4f samples a pair, %.4f us a pair; 64000 samples give %d" % (
        FS * DEC_STEP / DEC_MOD, DEC_MOD / DEC_STEP, DEC_MOD / DEC_STEP * 1e6 / FS, DEC_STEP))
    print("bytes a second on the wire: %d" % (FS * DEC_STEP / DEC_MOD * 2))
    # The table: its fundamental against 127, and its harmonics
    cycle = [cosv(u) for u in range(1024)]
    fund = abs(sum(v * cmath.exp(-2j * math.pi * u / 1024) for u, v in enumerate(cycle))) * 2 / 1024
    print("table: the fundamental of cosv() is %.4f against %d, %+.4f percent" % (fund, AMP, (fund / AMP - 1) * 100))
    for harmonic in (3, 5, 7):
        level = abs(sum(v * cmath.exp(-2j * math.pi * harmonic * u / 1024) for u, v in enumerate(cycle))) * 2 / 1024
        print("table: harmonic %d at %.1f dB" % (harmonic, 20 * math.log10(max(level, 1e-12) / fund)))
    worst = max(abs(cycle[u] - AMP * math.cos(2 * math.pi * (u + 0.5) / 1024)) for u in range(1024))
    print("table: the largest step from the ideal cosine is %.3f of 127" % worst)
    # The window: lengths, and the response of a boxcar of the mean length
    lengths = sorted(set(length for _, _, length, _, _ in iq_stream([128] * 64000 * 4)))
    print("windows: lengths %s; the scale %s" % (lengths, {k: SCALE[k] for k in lengths}))
    mean_length = DEC_MOD / DEC_STEP
    print("the window is %.4f us; the 64 clocks of the 13.56 MHz reader are %.4f us" % (mean_length * 1e6 / FS, 64 * 1e6 / 13.56e6))
    print("%-34s %10s" % ("boxcar of %.2f samples, a tone away from the oscillator" % mean_length, "response"))
    for hz in (0, 10_000, 50_000, 100_000, 105_938, 211_875, 423_750, 500_000, 847_500, 1_000_000, 1_695_000):
        x = math.pi * hz * mean_length / FS
        response = 1.0 if x == 0 else math.sin(x) / x
        print("%-34s %9.3f dB" % ("%d Hz" % hz, 20 * math.log10(abs(response))))
    print()
    # Gain and phase of the fixed-point path against two references: the tone
    # as it was meant (A at phi), and what an ideal mixer makes of the very codes
    cases = [
        ("in phase, A = 100", tone(SAMPLES, 100, 0.0), 100 * cmath.exp(0j)),
        ("quarter turn, A = 100", tone(SAMPLES, 100, 0.25), 100j),
        ("- quarter turn, A = 100", tone(SAMPLES, 100, -0.25), -100j),
        ("37 degrees, A = 100", tone(SAMPLES, 100, 37 / 360), 100 * cmath.exp(2j * math.pi * 37 / 360)),
        ("full scale, 37 degrees", tone(SAMPLES, 127.5, 37 / 360), 127.5 * cmath.exp(2j * math.pi * 37 / 360)),
        ("A = 20, 37 degrees", tone(SAMPLES, 20, 37 / 360), 20 * cmath.exp(2j * math.pi * 37 / 360)),
        ("A = 3, 200 degrees", tone(SAMPLES, 3, 200 / 360), 3 * cmath.exp(2j * math.pi * 200 / 360)),
    ]
    print("a tone at the oscillator. Its amplitude against the tone as meant and against what an ideal")
    print("mixer makes of the very codes (in LSB); its phase against that mixer; the worst pair off the mean.")
    for name, codes, meant in cases:
        pairs = iq_stream(codes)
        got = [complex(i, q) for _, _, _, i, q in pairs]
        ideal = ideal_ddc(codes, pairs)
        m, mi = complex_mean(got), complex_mean(ideal)
        ripple = max(abs(g - m) for g in got)
        print("  %-24s amplitude %8.3f: %+.3f%% of the tone, %+.3f LSB of the ideal; phase %+.3f degrees; worst pair %5.2f LSB off" % (
            name, abs(m), (abs(m) / abs(meant) - 1) * 100, abs(m) - abs(mi),
            math.degrees(cmath.phase(m / mi)), ripple))
    print()
    # A tone away from the oscillator turns from pair to pair. The pairs are
    # demodulated at the centre of their own windows, since the windows are not
    # all one length, and the mean is the amplitude. Near half the pair rate the
    # boxcar folds what lies symmetric about the oscillator onto the tone, so the
    # ideal mixer over the same windows is the reference there, not the sinc.
    print("%-14s %9s %10s %10s %11s %8s" % ("away from it", "offset", "amplitude", "of the tone", "ideal mixer", "boxcar"))
    for sign, amplitude, hz in [("+", 100, 10_000), ("+", 100, 50_000), ("+", 100, 100_000), ("+", 100, 105_938),
                                ("-", 100, 50_000), ("-", 100, 100_000), ("+", 120, 500_000), ("+", 120, 1_000_000),
                                ("+", 120, 1_695_000)]:
        offset_hz = hz if sign == "+" else -hz
        codes = tone(SAMPLES, amplitude, 0.0, offset_hz)
        pairs = iq_stream(codes)
        got = [complex(i, q) for _, _, _, i, q in pairs]
        ideal = ideal_ddc(codes, pairs)             # mixed at the oscillator only: the tone stays a tone

        def demodulated(values):
            total = 0j
            for (_, last, length, _, _), value in zip(pairs[2:], values):
                centre = last + 0.5 - length / 2          # the middle of the window, in samples
                total += value * cmath.exp(-2j * math.pi * offset_hz * centre / FS)
            return abs(total / len(values))

        now, ideal_now = demodulated(got[2:]), demodulated(ideal[2:])
        x = math.pi * offset_hz * mean_length / FS
        boxcar = abs(math.sin(x) / x)
        print("%-14s %9d %10.3f %9.3f%% %10.3f%% %7.3f%%" % (
            "%s %d kHz" % (sign, hz // 1000), offset_hz, now, now / amplitude * 100,
            ideal_now / amplitude * 100, boxcar * 100))
    print()
    pairs = iq_stream(xorshift(SAMPLES * 4))
    print("the random stream: %d pairs, I from %d to %d, Q from %d to %d" % (
        len(pairs), min(p[3] for p in pairs), max(p[3] for p in pairs), min(p[4] for p in pairs), max(p[4] for p in pairs)))
    counts = {}
    for _, _, length, _, _ in pairs:
        counts[length] = counts.get(length, 0) + 1
    print("window lengths over %d samples: %s" % (SAMPLES * 4, counts))
    saturated = sum(1 for _, _, _, i, q in pairs if i in (-128, 127) or q in (-128, 127))
    print("pairs at an end of the 8-bit range: %d of %d" % (saturated, len(pairs)))


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "analysis"
    if command == "table":
        write_table(sys.argv[2])
    elif command == "vectors":
        write_vectors(sys.argv[2])
    elif command == "check":
        return check(sys.argv[2])
    elif command == "analysis":
        analysis()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
