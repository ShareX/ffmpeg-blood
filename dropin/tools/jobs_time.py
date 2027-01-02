#!/usr/bin/env python3
"""Seconds of command lines, against the fastest of several ways to ask ffmpeg for the same.

jobs_time.py SMEAR MEDIA LIST OUT.json [--runs 7] [--only TEXT]

LIST has lines `name | command` as behind the word ffmpeg, and lines `way: options` with what to try in front of the first -i for ffmpeg. The programs take turns, and the one that begins
changes. MEDIA is linked into a folder in memory; its files were read before. Nothing else may run.
"""
import ffmpeg_reference
import argparse, json, os, shlex, statistics, subprocess, tempfile, time

p = argparse.ArgumentParser()
p.add_argument("tool")
p.add_argument("media")
p.add_argument("list")
p.add_argument("out")
p.add_argument("--runs", type=int, default=7)
p.add_argument("--only", default="")
a = p.parse_args()
FF = ffmpeg_reference.pair()[0]
lines = [l.strip() for l in open(a.list) if l.strip() and not l.startswith("#")]
ways = [""] + [l[4:].strip() for l in lines if l.startswith("way:")]
out = json.load(open(a.out)) if os.path.exists(a.out) else {}


def run(tool, way, words, d):
    for f in os.listdir(d):
        if not os.path.islink(os.path.join(d, f)):
            os.remove(os.path.join(d, f))
    i = words.index("-i")
    while i >= 2 and words[i - 2].startswith("-") and words[i - 2] != "-y":
        i -= 2
    args = [*words[:i], *shlex.split(way), *words[i:]]
    t = time.perf_counter()
    r = subprocess.run([tool, "-v", "error", *args], cwd=d, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t = time.perf_counter() - t
    return t if r.returncode == 0 else 1e9


with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    for f in os.listdir(a.media):
        os.symlink(os.path.abspath(os.path.join(a.media, f)), os.path.join(d, f))
    for l in lines:
        if l.startswith("way:") or a.only not in l:
            continue
        name, _, text = l.partition(" | ")
        words = ["-y", *shlex.split(text)]
        say = subprocess.run([a.tool, "-v", "error", *words], cwd=d, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env={**os.environ, "SMEAR_SAY": "1"}).stderr.decode()
        if "done by smear" not in say:
            print(f"{name}: {say.strip()[:200]}")
            continue
        best = min(ways, key=lambda w: min(run(FF, w, words, d) for _ in range(2)))
        x = {"ours": [], "ffmpeg": []}
        for i in range(a.runs):
            for who in (("ours", "ffmpeg") if i % 2 else ("ffmpeg", "ours")):
                x[who].append(run(a.tool, "", words, d) if who == "ours" else run(FF, best, words, d))
        u, v = (statistics.median(x[w]) for w in ("ours", "ffmpeg"))
        out[name] = {**x, "way": best, "times": v / u}
        print(f"{name:44} {u:7.3f} {v:7.3f} {v / u:6.2f}  {best}", flush=True)
        json.dump(out, open(a.out, "w"), indent=1)
every = [r["times"] for r in out.values()]
print(len(every), "jobs, median", round(statistics.median(every), 2), "lowest", round(min(every), 2))
