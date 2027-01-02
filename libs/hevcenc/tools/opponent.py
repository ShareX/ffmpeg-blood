#!/usr/bin/env python3
"""Looks for the best way to use x265: many commands take turns on one clip.

    python3 opponent.py OUT.json CLIP.y4m [--runs 3] [--frames 60] [--ffmpeg NEW] [--old OLD] [--svt PROGRAM]

Each command runs at three qualities. The time and the size at equal quality are given as shares of those of "superfast, tuned for SSIM". Nothing else may run.
"""
import argparse
import importlib.util
import json
import os
import statistics

here = os.path.dirname(os.path.abspath(__file__))


def load(name):
    s = importlib.util.spec_from_file_location(name, os.path.join(here, name + ".py"))
    m = importlib.util.module_from_spec(s)
    with open(s.origin) as f:
        exec(compile(f.read().rsplit("\nmain()", 1)[0], s.origin, "exec"), m.__dict__)
    return m


curve, bd = load("curve"), load("bd")
BASE = "superfast/ssim"
CASES = [
    BASE, "superfast", "superfast/psnr", "superfast/ssim@1f", "superfast/ssim@3f", "superfast/ssim@4f", "superfast/ssim/asm=avx512", "superfast/ssim/no-sao=1", "superfast/ssim/bframes=8:b-adapt=0",
    "superfast/ssim/rc-lookahead=20", "superfast/ssim/aq-mode=0", "superfast/ssim/aq-mode=1", "superfast/ssim/no-wpp=1", "old superfast/ssim", "ultrafast/ssim", "ultrafast/ssim/aq-mode=2:sao=1",
    "faster/ssim", "veryfast/ssim", "fast/ssim", "medium/ssim", "svt-9", "svt-8", "svt-7",
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("result")
    a.add_argument("clip")
    a.add_argument("--runs", type=int, default=3)
    a.add_argument("--frames", type=int, default=60)
    a.add_argument("--cases", default="")
    a.add_argument("--ffmpeg")
    a.add_argument("--old", help="also compare this older build, separately labelled")
    a.add_argument("--svt", default=os.path.expanduser("~/work/svt/SVT-HEVC-1.5.1/Bin/Release/SvtHevcEncApp"))
    o = a.parse_args()
    o.ffmpeg, _ = curve.ffmpeg_reference.pair(o.ffmpeg)
    o.tool = ""
    cases = o.cases.split(",") if o.cases else [c for c in CASES if o.old or not c.startswith("old ")]
    if not o.old and any(c.startswith("old ") for c in cases):
        a.error("supply --old to compare a second release")
    work = "/dev/shm/bbhevcenc-opponent"
    os.makedirs(work, exist_ok=True)
    clip = work + "/in.y4m"
    curve.cut(o.clip, clip, o.frames)
    name = os.path.basename(o.clip).replace(".y4m", "")
    done = json.load(open(o.result)) if os.path.exists(o.result) else {}
    got = {c: {} for c in cases}
    for r in range(o.runs + 1):
        for c in cases:
            for p in (31, 36, 41) if c.startswith("svt") else (23, 28, 33):
                plain, _, threads = c.partition("@")
                line = curve.command(o, plain.replace("old ", ""), p, clip, "%s/%d-%d.hevc" % (work, cases.index(c), p))
                if c.startswith("old "):
                    line[0] = o.old
                if threads:
                    i = line.index("-x265-params")
                    line[i + 1] += ":frame-threads=" + threads[0]
                t = curve.run(line, line[-1] if not c.startswith("svt") else "%s/%d-%d.hevc" % (work, cases.index(c), p))
                if r or o.runs == 0:
                    got[c].setdefault(p, []).append(t)
    rows = {}
    for c in cases:
        rows[c] = []
        for p in got[c]:
            path = "%s/%d-%d.hevc" % (work, cases.index(c), p)
            q = curve.quality(o, clip, path)
            q.update(bytes=os.path.getsize(path), wall=statistics.median(x[0] for x in got[c][p]), cpu=statistics.median(x[1] for x in got[c][p]), point=p)
            rows[c].append(q)
    done[name] = rows
    with open(o.result, "w") as f:
        json.dump(done, f, indent=0)
    print("%s, %d pictures, %d runs\n%-40s %8s %8s %8s %8s" % (name, o.frames, o.runs, "", "time", "cpu", "VMAF", "SSIM"))
    for c in cases:
        r = [bd.ratio(rows[BASE], rows[c], "vmaf", w) for w in ("wall", "cpu", "bytes")] + [bd.ratio(rows[BASE], rows[c], "ssim_db")]
        print("%-40s %8.2f %8.2f %+7.1f%% %+7.1f%%" % (c, r[0], r[1], 100 * r[2] - 100, 100 * r[3] - 100))
    for f in os.listdir(work):
        os.remove(work + "/" + f)
    os.rmdir(work)


main()
