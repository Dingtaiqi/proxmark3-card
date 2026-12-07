# The trace of fpga/si3/sim/si3_tb.sv checked once more, outside the simulator:
#   python -I -B fpga/si3/tools/si3_trace_check.py TRACE
# The trace has one line a transaction, its bytes as mosi:miso in hex. Every
# READ is judged against the stream of the bench (xorshift32 from 94a7da31,
# the low byte), computed here from nothing but that sentence: where a frame
# begins on the stream is found from the first eight bytes read at 0, and
# every byte of every other read that gave data has to be the stream at its
# address. A read that was refused (flags) has to give zeros. The status byte
# of every reply is checked against what the commands before it mean.
# Exit 0 when everything holds, 1 otherwise.
import sys

SEED = 0x94A7DA31
STREAM = 4200000
FRAME_BYTES = 16384
CHUNK_BYTES = 4096
VERSION = 0x02
WHOLE, RUNNING, REFUSED, CAPTURING = 0x10, 0x20, 0x40, 0x80
OUTSIDE, NOT_WHOLE = 0x01, 0x02


def stream(length):
    """The low byte of xorshift32 (13, 17, 5), from SEED, `length` samples."""
    out = bytearray(length)
    x = SEED
    for i in range(length):
        x ^= (x << 13) & 0xFFFFFFFF
        x ^= x >> 17
        x ^= (x << 5) & 0xFFFFFFFF
        out[i] = x & 0xFF
    return bytes(out)


def transactions(path):
    for number, line in enumerate(open(path, encoding="ascii").read().split("\n"), 1):
        pairs = line.split()
        if not pairs:
            continue
        mosi, miso = [], []
        for pair in pairs:
            if len(pair) != 5 or pair[2] != ":":
                raise SystemExit("line %d of the trace is not mosi:miso pairs: %s" % (number, line[:60]))
            mosi.append(int(pair[0:2], 16))
            miso.append(int(pair[3:5], 16))
        yield number, mosi, miso


def main(path):
    data = stream(STREAM)
    counts = {"transactions": 0, "reads": 0, "chunks": 0, "data_bytes": 0, "refused": 0}
    base = None            # where the frame being read begins on the stream
    frames = []            # [start, bytes checked, differing bytes] of every frame read
    whole = False          # the port announced a whole frame, by the status of the last reply
    count_next = None      # the frame_count the next whole frame carries
    count_last = None      # the frame_count of the last status read
    refused = False        # the flag of a refusal, as the commands so far leave it. The status byte
                           # of a reply is sent before its transaction ends: it tells of the commands
                           # before, never of its own
    problems = []

    def fail(text):
        problems.append(text)

    for number, mosi, miso in transactions(path):
        counts["transactions"] += 1
        command, status = mosi[0], miso[0]
        if command == 0x00:
            # status, 'P', 'M', version, the count, the kbytes, then 0: as the port of SI2 begins
            if len(miso) < 7 or miso[:7] != [miso[0], 0x50, 0x4D, VERSION, miso[4], 16, 0]:
                fail("line %d: NOP answered %s" % (number, " ".join("%02x" % b for b in miso[:7])))
            if status & RUNNING != RUNNING:
                fail("line %d: the port is not running: %02x" % (number, status))
            if bool(status & REFUSED) != refused:
                fail("line %d: the refusal flag is %d, %d is right after the commands before" % (number, status >> 6 & 1, refused))
            whole = status & WHOLE == WHOLE
            count_last = miso[4]
            if whole and count_next is not None and miso[4] != count_next:
                fail("line %d: frame_count %d, %d expected" % (number, miso[4], count_next))
            continue
        if command in (0x02, 0x03):
            # CAPTURE: the frame that was whole is not any more, and the next whole one counts one more.
            # CANCEL: the frame is not whole, and the count stays where it is.
            # The reply is the status alone: the count is not in it, so what the
            # next whole frame counts is taken from the NOP before. A CAPTURE or
            # a CANCEL of another length is refused and does nothing; its
            # refusal stays in the status until a proper one comes.
            proper = len(mosi) == 1
            if bool(status & REFUSED) != refused:
                fail("line %d: the refusal flag is %d, %d is right before the command %02x" % (number, status >> 6 & 1, refused, command))
            refused = not proper
            if not proper:
                continue
            if command == 0x02 and count_last is not None:
                count_next = (count_last + 1) & 0xFF
            elif command == 0x03:
                count_next = count_last
            whole = False
            base = None
            continue
        if command != 0x01:
            fail("line %d: a command of %02x" % (number, command))
            continue
        addr, length = (mosi[1] << 8) | mosi[2], (mosi[3] << 8) | mosi[4]
        if len(mosi) != length + 6:
            fail("line %d: a READ of %d bytes in a transaction of %d bytes" % (number, length, len(mosi)))
        counts["reads"] += 1
        if bool(status & REFUSED) != refused:
            fail("line %d: the refusal flag is %d, %d is right before the read" % (number, status >> 6 & 1, refused))
        if (miso[3] << 8) | miso[4] != addr or miso[2] != VERSION:
            fail("line %d: the head of the read came back %02x %02x %02x %02x, not version %02x and address %04x" % (
                number, miso[2], miso[3], miso[4], VERSION, addr))
        inside = addr < FRAME_BYTES and length >= 1 and addr + length <= FRAME_BYTES
        flags = miso[5]
        wanted = 0 if inside and whole else (OUTSIDE if not inside else NOT_WHOLE)
        if flags != wanted:
            fail("line %d: the read of %d, %d gave flags %02x, %02x is right (the frame whole: %s)" % (
                number, addr, length, flags, wanted, whole))
        if flags != 0:
            counts["refused"] += 1
            if any(miso[6:6 + length]):
                fail("line %d: the read of %d, %d was refused and still gave data" % (number, addr, length))
            if not whole:
                base = None
            continue
        if addr == 0 and length >= 8:
            # Where the frame begins: the one place of the stream these eight bytes are
            head = bytes(miso[6:14])
            found = data.find(head)
            if found < 0 or data.find(head, found + 1) >= 0:
                fail("line %d: the first eight bytes are on the stream %s" % (number, "nowhere" if found < 0 else "twice"))
                base = None
                continue
            base = found
            if not frames or frames[-1][0] != found:
                frames.append([found, 0, 0])
        if base is None:
            fail("line %d: data without a frame to measure it by" % number)
            continue
        for i in range(length):
            expected = data[base + addr + i]
            counts["data_bytes"] += 1
            frames[-1][1] += 1
            if miso[6 + i] != expected:
                frames[-1][2] += 1
                fail("line %d: byte %d of the frame is %02x, the stream has %02x" % (number, addr + i, miso[6 + i], expected))
        if addr % CHUNK_BYTES == 0 and length == CHUNK_BYTES:
            counts["chunks"] += 1
    print("trace %s" % path)
    print("%(transactions)d transactions, %(reads)d reads, %(chunks)d whole chunks, %(data_bytes)d data bytes against the stream, "
          "%(refused)d reads refused as they had to be" % counts)
    for index, (start, checked, differing) in enumerate(frames, 1):
        print("frame %d begins at index %d of the stream: %d bytes read, %d differ" % (index, start, checked, differing))
    for problem in problems[:40]:
        print("PROBLEM " + problem)
    if len(problems) > 40:
        print("... %d problems in all" % len(problems))
    print("si3_trace_check: %s" % ("PASS" if not problems else "FAIL, %d problems" % len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: si3_trace_check.py TRACE")
    sys.exit(main(sys.argv[1]))
