#!/usr/bin/env python3
"""Seconds of the jobs that decode films, against the fastest of several ways to ask ffmpeg for the same.

decoders_time.py SMEAR FOLDER OUT.json [--runs 7] [--only TEXT] [--all]     FOLDER has 20 s of 1080p in several kinds (docs/dropin.md, "Method")

The programs take turns, and the one that begins changes. Everything is in memory. Nothing else may run. With --all this program also does the jobs that its rules give to ffmpeg: so the rules were
found.
"""
import ffmpeg_reference
import argparse, json, os, statistics, subprocess, tempfile, time

p = argparse.ArgumentParser()
p.add_argument("tool")
p.add_argument("folder")
p.add_argument("out")
p.add_argument("--runs", type=int, default=7)
p.add_argument("--only", default="")
p.add_argument("--all", action="store_true")
a = p.parse_args()
MODE = "ours" if a.all else "best"
FF = ffmpeg_reference.pair()[0]
JOBS = {
    "one picture, png": ["-ss", "7.3", "-i", "{}", "-frames:v", "1", "o.png"],
    "one picture, jpeg": ["-ss", "12.9", "-i", "{}", "-frames:v", "1", "-q:v", "2", "o.jpg"],
    "one small picture": ["-ss", "7.3", "-i", "{}", "-frames:v", "1", "-vf", "scale=320:-2", "o.png"],
    "a picture each second": ["-i", "{}", "-vf", "fps=1", "o%03d.png"],
    "jpeg each second": ["-i", "{}", "-vf", "fps=1", "-q:v", "3", "o%03d.jpg"],
    "gif": ["-ss", "5", "-t", "4", "-i", "{}", "-vf", "fps=10,scale=480:-1", "o.gif"],
    "raw, small": ["-i", "{}", "-vf", "scale=320:180", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
    "raw, rgb": ["-i", "{}", "-t", "8", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
    "raw": ["-i", "{}", "-f", "rawvideo", "-"],
}
WAYS = {"plain": [], "one thread": ["-threads", "1"], "eight threads": ["-threads", "8"]}


def run(tool, args, d):
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    t = time.perf_counter()
    r = subprocess.run([tool, "-v", "error", "-y", *args], cwd=d, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t = time.perf_counter() - t
    assert r.returncode == 0, (args, r.stderr[-300:])
    return t


out = json.load(open(a.out)) if os.path.exists(a.out) else {}
with tempfile.TemporaryDirectory(dir="/dev/shm") as d:
    for film in sorted(os.listdir(a.folder)):
        path = os.path.abspath(os.path.join(a.folder, film))
        open(path, "rb").read()
        for job, words in JOBS.items():
            if a.only not in f"{film} {job}":
                continue
            args = [w.replace("{}", path) for w in words]
            say = subprocess.run([a.tool, "-v", "error", "-y", *args], cwd=d, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env={**os.environ, "SMEAR_SAY": "1", "SMEAR_USE": MODE}).stderr.decode()
            if "done by smear" not in say:
                print(film, job, say.strip()[:200])
                continue
            # Twice each way, and the best goes on against ours.
            best = min(WAYS, key=lambda w: min(run(FF, [*WAYS[w], *args], d) for _ in range(2)))
            os.environ["SMEAR_USE"] = MODE
            x = {"ours": [], "ffmpeg": []}
            for i in range(a.runs):
                for who in (("ours", "ffmpeg") if i % 2 else ("ffmpeg", "ours")):
                    x[who].append(run(a.tool, args, d) if who == "ours" else run(FF, [*WAYS[best], *args], d))
            u, v = (statistics.median(x[w]) for w in ("ours", "ffmpeg"))
            out[f"{film} | {job}"] = {**x, "way": best, "times": v / u}
            print(f"{film:10} {job:24} {u:7.3f} {v:7.3f} ({best}) {v / u:5.2f}", flush=True)
            json.dump(out, open(a.out, "w"), indent=1)
every = [r["times"] for r in out.values()]
print("median", round(statistics.median(every), 2), "lowest", round(min(every), 2))
