#!/usr/bin/env python3
"""Times bbhevcenc against x265 at equal quality: whole programs, from raw pictures in memory to a file in memory.

    python3 bench.py OUT.json POINTS.json CLIP.y4m... --cases CASE,CASE [--runs 10] [--frames N] [--points-frames N] [--quality 28]

POINTS.json comes from curve.py and has the same cases (without @THREADS). The first case runs at --quality; every other one at the CRF at which its VMAF is the same,
read from its curve. The clip lies in /dev/shm, and so does every new file; the old one is removed before each run. All cases of a clip take turns, once for warming up
and then --runs times. The table gives the median with the range, processor time, and the most memory. Nothing else may run on the machine.
"""
import argparse
import importlib.util
import json
import os
import platform
import statistics
import sys

here = os.path.dirname(os.path.abspath(__file__))


def load(name):
    s = importlib.util.spec_from_file_location(name, os.path.join(here, name + ".py"))
    m = importlib.util.module_from_spec(s)
    with open(s.origin) as f:
        # Without the call of main at the end.
        exec(compile(f.read().rsplit("\nmain()", 1)[0], s.origin, "exec"), m.__dict__)
    return m


curve, bd = load("curve"), load("bd")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("result")
    a.add_argument("points")
    a.add_argument("clips", nargs="+")
    a.add_argument("--cases", required=True)
    a.add_argument("--runs", type=int, default=10)
    a.add_argument("--frames", type=int, default=120)
    a.add_argument("--points-frames", type=int, default=60)
    a.add_argument("--quality", type=int, default=28)
    a.add_argument("--ffmpeg")
    a.add_argument("--tool", default=os.path.expanduser("~/work/bbhevcenc"))
    a.add_argument("--svt", default="")
    o = a.parse_args()
    o.ffmpeg, _ = curve.ffmpeg_reference.pair(o.ffmpeg)
    points = json.load(open(o.points))
    done = json.load(open(o.result)) if os.path.exists(o.result) else {"clips": {}}
    done.update({"machine": platform.platform(), "cores": os.cpu_count(), "frames": o.frames, "quality": o.quality})
    cases = o.cases.split(",")
    work = "/dev/shm/bbhevcenc-bench"
    os.makedirs(work, exist_ok=True)
    clip = work + "/in.y4m"
    for path in o.clips:
        name = os.path.basename(path).replace(".y4m", "")
        curves = {}
        for k, q in points.items():
            c, case, point, frames = k.split("|")
            if c == name and int(frames) == o.points_frames:
                curves.setdefault(case, []).append((q["vmaf"], float(point)))
        plain = lambda c: c.partition("@")[0]
        goal = dict((p, v) for v, p in curves[plain(cases[0])])
        x = sorted((p, v) for p, v in goal.items())
        goal = bd.value([p for p, _ in x], [v for _, v in x], bd.slopes([p for p, _ in x], [v for _, v in x]), o.quality)
        at = {}
        for c in cases:
            if c == cases[0]:
                at[c] = o.quality
                continue
            p = sorted(curves[plain(c)])
            xs, ys = [v for v, _ in p], [q for _, q in p]
            v = bd.value(xs, ys, bd.slopes(xs, ys), min(max(goal, xs[0]), xs[-1]))
            at[c] = round(v) if curve.family(c) == "bb" else round(v, 2)
        curve.cut(path, clip, o.frames)
        got = {c: [] for c in cases}
        for r in range(o.runs + 1):
            for c in cases:
                out = work + "/out.hevc"
                t = curve.run(curve.command(o, c, at[c], clip, out), out)
                if r:
                    got[c].append(list(t) + [os.path.getsize(out)])
        row = {}
        for c in cases:
            w = sorted(x[0] for x in got[c])
            row[c] = {"at": at[c], "wall": statistics.median(w), "least": w[0], "most": w[-1], "cpu": statistics.median(x[1] for x in got[c]), "rss_mb": max(x[2] for x in got[c]), "bytes": got[c][0][3], "runs": got[c]}
        done["clips"].setdefault(name, {}).update(row)
        print(name, "VMAF %.1f" % goal, flush=True)
        for c in cases:
            r = row[c]
            print("   %-22s at %5s  %6.3f s (%.3f to %.3f)  %.2f  cpu %6.2f  %4.0f MB  %8.0f kB" % (c, r["at"], r["wall"], r["least"], r["most"], r["wall"] / row[cases[0]]["wall"], r["cpu"], r["rss_mb"], r["bytes"] / 1000), flush=True)
        with open(o.result, "w") as f:
            json.dump(done, f, indent=0)
    for f in os.listdir(work):
        os.remove(work + "/" + f)
    os.rmdir(work)


main()
