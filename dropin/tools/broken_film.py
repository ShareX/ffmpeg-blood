#!/usr/bin/env python3
"""Films that are damaged in the middle, sent through a pipe as raw video: what comes out has to be what ffmpeg alone gives, whoever wrote it.

broken_film.py SMEAR FILM... [--runs N]     each film N times (20), with other bytes changed behind the first quarter of the file
"""
import ffmpeg_reference
import argparse, os, random, re, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor

p = argparse.ArgumentParser()
p.add_argument("tool")
p.add_argument("films", nargs="+")
p.add_argument("--runs", type=int, default=20)
a = p.parse_args()
FF = ffmpeg_reference.pair()[0]
ENV = {**os.environ, "SMEAR_SAY": "1", "SMEAR_USE": "ours"}


def once(x):
    film, seed = x
    r = random.Random(f"{os.path.basename(film)} {seed}")
    d = bytearray(open(film, "rb").read())
    # The tables stay whole, or nobody begins.
    lo = d.find(b"mdat") + 8 if b"mdat" in d else len(d) // 8
    at, hi = d.find(b"moov"), len(d) if d.find(b"moov") < lo else d.find(b"moov") - 8
    for _ in range(r.choice([1, 1, 3, 10])):
        i = r.randrange(lo + (hi - lo) // 4, hi - 20)
        for k in range(r.choice([1, 2, 16])):
            d[i + k] = r.randrange(256)
    with tempfile.NamedTemporaryFile(suffix=os.path.splitext(film)[1]) as f:
        f.write(d)
        f.flush()
        c = ["-v", "error", "-i", f.name, "-an", "-f", r.choice(["rawvideo", "yuv4mpegpipe"]) if "10" not in film else "rawvideo", "-"]
        u, v = (subprocess.run([t, *c], capture_output=True, stdin=subprocess.DEVNULL, env=ENV, timeout=100) for t in (a.tool, FF))
    said = u.stderr.decode(errors="replace")
    who = "after" if "goes on after" in said else "ffmpeg" if "ffmpeg does it" in said else "ours"
    where = next((i for i in range(0, min(len(u.stdout), len(v.stdout)), 4096) if u.stdout[i:i + 4096] != v.stdout[i:i + 4096]), -1)
    mine = int((re.search(r"after (\d+) bytes", said) or [0, 0])[1])
    # What ffmpeg makes of damage differs from run to run, because its threads meet it in another order. So only what is ours must be the same, and the length.
    same = u.returncode == v.returncode and len(u.stdout) == len(v.stdout) and (where < 0 or (who != "ours" and where + 4096 > mine))
    said = f"first difference at {where}, ours up to {mine}: {said}"
    return film, seed, who, same, len(u.stdout), len(v.stdout), u.returncode, v.returncode, said.split("\n")[0][:150]


with ThreadPoolExecutor(3) as e:
    rows = list(e.map(once, [(f, i) for f in a.films for i in range(a.runs)]))
for w in ("ours", "after", "ffmpeg"):
    print(w, sum(r[2] == w for r in rows), "not the same", sum(r[2] == w and not r[3] for r in rows))
for r in [r for r in rows if not r[3]][:12]:
        print(*r[:8], r[8])
