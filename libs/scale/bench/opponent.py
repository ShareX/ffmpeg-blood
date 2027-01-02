"""Looks for the fastest command of ffmpeg: opponent.py BBSCALE MEDIA OUT.json RUNS CLIP FORMAT WxH [FILTER...]
Every command is run once to warm up and RUNS times in turn. Results are added to OUT.json. Before timing: swapoff -a, or parts
of the input can be swapped out."""
import json, os, sys
from commands import *
from exact import FORMATS, frame_bytes
from media import CLIPS

tool, media, out, runs, clip, fmt, to = sys.argv[1:8]
names = sys.argv[8:] or ["bilinear", "bicubic", "lanczos"]
runs, a, b = int(runs), CLIPS[clip][3], tuple(int(x) for x in to.split("x"))
frames = CLIPS[clip][4]
ffmpeg_path()
src = bring(f"{media}/{clip}.{fmt}")
rows = json.load(open(out)) if os.path.exists(out) else []
if any(r.get("ffmpeg_version") != VERSION for r in rows):
    sys.exit(f"Use a fresh output file for FFmpeg {VERSION}")
for name in names:
    todo = {"bbscale 4": bbscale(tool, 4, fmt, a, b, name, src)}
    for kind in ("scale", "zscale", "quick"):
        for threads, parts, apart in ((2, 1, False), (4, 1, False), (2, 2, False), (1, 3, False), (1, 4, False), (1, 4, True)):
            if kind == "quick" and (threads, parts) != (1, 4):
                continue
            todo[f"{VERSION} {kind} threads {threads} parts {parts}{' apart' if apart else ''}"] = ffmpeg(kind, threads, parts, fmt, a, b, name, src, frames, apart=apart)
    got = {k: [] for k in todo}
    for i in range(runs + 1):
        for k, c in todo.items():
            x = once(c, frames * frame_bytes(fmt, *b))
            if i:
                got[k].append(x)
    print(f"== {clip} {fmt} {a}->{b} {name}, {frames} frames")
    for k, x in sorted(got.items(), key=lambda q: middle([y[0] for y in q[1]])):
        t = middle([y[0] for y in x])
        rows.append(dict(ffmpeg_version=VERSION, clip=clip, format=fmt, a=a, b=b, filter=name, command=k, seconds=[round(y[0], 4) for y in x], cpu=round(middle([y[1] for y in x]), 3), mb=round(max(y[2] for y in x), 1), line=" & ".join(" ".join(c) for c in todo[k])))
        print(f"  {k:32s} {t:.3f} s  {t * 1000 / frames:6.2f} ms/frame  cpu {rows[-1]['cpu']:.2f}", flush=True)
    json.dump(rows, open(out, "w"), indent=0)
