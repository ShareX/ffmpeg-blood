#!/usr/bin/env python3
"""Runs commands with this program and with ffprobe and compares exit status, standard output and standard error, byte for byte.

compare.py PROGRAM LIST FILE...     each command of LIST on each file. `{}` in a command is the file; a line without it is run once.
Options: -j N at the same time (4), -o FOLDER keeps the two outputs of what differs, -q only the sums, --ours counts a command that ffprobe did as a fault.

Standard error: addresses are taken out, and of the lines about the program itself only their number has to be the same.
"""
import argparse, collections, os, re, shlex, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

p = argparse.ArgumentParser()
p.add_argument("program"); p.add_argument("list"); p.add_argument("files", nargs="*")
p.add_argument("-j", type=int, default=4); p.add_argument("-o"); p.add_argument("-q", action="store_true"); p.add_argument("--ours", action="store_true")
a = p.parse_args()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../dropin/tools"))
import ffmpeg_reference
_, REAL = ffmpeg_reference.pair()
ABOUT = re.compile(rb"^(ffprobe version |  built with |  configuration: |  lib[a-z]+ +\d)")


def told(err):
    out = []
    for l in err.split(b"\n"):
        if l.startswith(b"smear: "):
            continue
        out.append(b"<about>" if ABOUT.match(l) else re.sub(rb"0x[0-9a-f]{6,}", b"0x", l))
    return b"\n".join(out)


def one(job):
    words, name = job
    env = dict(os.environ, SMEAR_SAY="1", SMEAR_FFPROBE=REAL)
    try:
        x = subprocess.run([a.program, *words], capture_output=True, env=env, timeout=120, stdin=subprocess.DEVNULL)
        y = subprocess.run([REAL, *words], capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return name, "", "", ["took more than 120 s"]
    say = [l for l in x.stderr.split(b"\n") if l.startswith(b"smear: ")]
    ours = say == [b"smear: done by smear"]
    why = "" if ours else say[-1].decode(errors="replace").split("): ", 1)[-1] if say else "nothing was said"
    bad = []
    if x.returncode != y.returncode: bad.append(f"status {x.returncode}, ffprobe {y.returncode}")
    for what, g, w in (("output", x.stdout, y.stdout), ("standard error", told(x.stderr), told(y.stderr))):
        if g != w:
            gl, wl = g.split(b"\n"), w.split(b"\n")
            i = next((i for i in range(min(len(gl), len(wl))) if gl[i] != wl[i]), min(len(gl), len(wl)))
            bad.append(f"{what}, line {i + 1}: {gl[i][:110] if i < len(gl) else None}, ffprobe {wl[i][:110] if i < len(wl) else None}")
            if a.o:
                os.makedirs(a.o, exist_ok=True)
                n = re.sub(r"\W+", "_", name)[-120:]
                open(f"{a.o}/{n}.ours", "wb").write(g); open(f"{a.o}/{n}.theirs", "wb").write(w)
    return name, ours, why, bad


jobs = []
for l in open(a.list):
    l = l.strip()
    if not l or l.startswith("#"): continue
    if "{}" in l:
        for f in a.files: jobs.append(([w.replace("{}", f) for w in shlex.split(l)], l.replace("{}", os.path.basename(f))))
    else: jobs.append((shlex.split(l), l))
done, faults, whys = 0, 0, collections.Counter()
with ThreadPoolExecutor(a.j) as e:
    for name, ours, why, bad in e.map(one, jobs):
        if ours: done += 1
        else: whys[why] += 1
        if bad or (a.ours and not ours):
            faults += 1
            if not a.q: print(f"DIFFERENT {'ours' if ours else 'theirs'}: {name}\n    " + "\n    ".join(bad or [why]))
for w, n in whys.most_common(40):
    if not a.q: print(f"{n:5} to ffprobe: {w}")
print(f"{len(jobs)} commands, {done} done here, {faults} different")
sys.exit(faults > 0)
