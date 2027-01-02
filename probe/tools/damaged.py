#!/usr/bin/env python3
"""Changes random bytes in the headers of files and compares what this program and ffprobe say: damaged.py PROGRAM COUNT SEED FILE...

One to four bytes, bits or whole fields are changed. Standard output and the exit status have to be the same, with -v quiet: what a decoder says about damage is ffprobe's alone.
"""
import collections, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
tool, count, seed, files = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../dropin/tools"))
import ffmpeg_reference
_, REAL = ffmpeg_reference.pair()
room = tempfile.mkdtemp(prefix="damaged")


def heads(d):
    """Where the headers lie: the moov box, or the first 5000 bytes."""
    if d[4:8] == b"ftyp":
        i = d.find(b"moov")
        n = int.from_bytes(d[i - 4:i], "big")
        # Tables with thousands of packets would draw most of the changes.
        return [(0, 40), (i, min(i + n, i + 1200)), (max(i, i + n - 900), i + n - 4)]
    return [(0, min(len(d), 5000)), (max(0, len(d) - 700), len(d))] if d[:4] == b"\x1aE\xdf\xa3" else [(0, 300)]


def one(i):
    r = random.Random(seed * 1000003 + i)
    f = r.choice(files)
    d = bytearray(open(f, "rb").read())
    done = []
    for _ in range(r.choice((1, 1, 1, 2, 4))):
        a, b = r.choice(heads(d))
        at = r.randrange(a, b)
        x = r.choice(("bit", "byte", "small", "copy"))
        old = d[at]
        if x == "bit": d[at] ^= 1 << r.randrange(8)
        elif x == "byte": d[at] = r.randrange(256)
        elif x == "small": d[at] = r.choice((0, 1, 2, 255))
        else: d[at:at + 4] = d[a + (at - a) // 2:a + (at - a) // 2 + 4]
        done.append(f"{at}:{old:02x}>{d[at]:02x}")
    p = f"{room}/{i}{os.path.splitext(f)[1]}"
    open(p, "wb").write(d)
    words = ["-v", "quiet", "-show_format", "-show_streams", "-show_chapters", *(["-show_packets"] if r.random() < 0.5 else []), "-of", r.choice(("compact", "flat", "json")), p]
    env = dict(os.environ, SMEAR_SAY="1", SMEAR_FFPROBE=REAL)
    try:
        g = subprocess.run([tool, *words], capture_output=True, env=env, timeout=60)
        w = subprocess.run([REAL, *words], capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return "late", f, done, p, ""
    ours = b"done by smear" in g.stderr
    if b"ended unexpectedly" in g.stderr: return "fault", f, done, p, g.stderr[-300:]
    if g.stdout == w.stdout and g.returncode == w.returncode:
        os.remove(p)
        return ("same" if ours else "handed over"), f, done, p, ""
    a, b = g.stdout.split(b"\n"), w.stdout.split(b"\n")
    k = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
    x, y = (a + [b""])[k] if k < len(a) else b"", b[k] if k < len(b) else b""
    j = next((j for j in range(min(len(x), len(y))) if x[j] != y[j]), 0)
    return "different", f, done, p, f"{x[max(0, j - 40):j + 60]} / ffprobe {y[max(0, j - 40):j + 60]} (status {g.returncode} and {w.returncode})"


sums = collections.Counter()
with ThreadPoolExecutor(4) as e:
    for what, f, done, p, more in e.map(one, range(count)):
        sums[what] += 1
        if what in ("different", "fault", "late"): print(f"{what}: {os.path.basename(f)} {' '.join(done)} {p}\n    {more}")
print(dict(sums))
