"""Ten interleaved runs of every command after a warm-up: speed.py BBSCALE MEDIA OUT.json TABLE CLIP FORMAT WxH [FILTER...]
TABLE is four (all processors, files in memory), one (everything on one processor) or pipe (output through a pipe to a
reader that throws it away). The commands of ffmpeg are the fastest ones that opponent.py found, and the best single one.
Results are added to OUT.json, in place of earlier ones for the same case. Nothing else may run at the same time."""
import json, os, shlex, sys, time
from commands import *
from exact import frame_bytes
from media import CLIPS

tool, media, out, table, clip, fmt, to = sys.argv[1:8]
names = sys.argv[8:] or ["bilinear", "bicubic", "lanczos"]
a, b = CLIPS[clip][3], tuple(int(x) for x in to.split("x"))
ffmpeg_path()
src = bring(f"{media}/{clip}.{fmt}")
frames = os.path.getsize(src) // frame_bytes(fmt, *a)
want = frames * frame_bytes(fmt, *b)
rows = json.load(open(out)) if os.path.exists(out) else []
if any(r.get("ffmpeg_version") != VERSION for r in rows):
    sys.exit(f"Use a fresh output file for FFmpeg {VERSION}")


def f(kind, threads, parts, name, **k):
    return ffmpeg(kind, threads, parts, fmt, a, b, name, src, frames, **k)


for name in names:
    if table == "four":
        todo = {"bbscale": bbscale(tool, 4, fmt, a, b, name, src)}
        for kind, threads, parts in (("zscale", 1, 4), ("zscale", 1, 3), ("zscale", 2, 2),
                                     ("scale", 1, 4), ("zscale", 2, 1), ("zscale", 4, 1)):
            todo[f"{VERSION} {kind} threads {threads} parts {parts}"] = f(kind, threads, parts, name)
        todo[f"{VERSION} zscale threads 1 parts 4 apart"] = f("zscale", 1, 4, name, apart=True)
    elif table == "one":
        todo = {"bbscale": one_core(bbscale(tool, 1, fmt, a, b, name, src))}
        for kind in ("zscale", "scale"):
            todo[f"{VERSION} {kind} threads 1 parts 1"] = one_core(f(kind, 1, 1, name))
    elif table == "pipe":
        # Several processes cannot write one stream in order, so single commands only.
        todo = {"bbscale": bbscale(tool, 4, fmt, a, b, name, src)}
        for kind, threads in (("zscale", 2), ("zscale", 4), ("scale", 4)):
            todo[f"{VERSION} {kind} threads {threads} parts 1"] = f(kind, threads, 1, name)
        todo = {k: [["bash", "-o", "pipefail", "-c", shlex.join(c[0][:-1]) + " - | cat > /dev/null"]] for k, c in todo.items()}
    got = {k: [] for k in todo}
    load = os.getloadavg()[0]
    for i in range(11):
        for k, c in todo.items():
            x = once(c, None if table == "pipe" else want)
            if i:
                got[k].append(x)
    rows = [r for r in rows if (r["table"], r["clip"], r["format"], tuple(r["b"]), r["filter"]) != (table, clip, fmt, b, name)]
    for k, x in got.items():
        rows.append(dict(ffmpeg_version=VERSION, table=table, clip=clip, format=fmt, a=a, b=b, filter=name, frames=frames, command=k, seconds=[round(y[0], 4) for y in x], cpu=[round(y[1], 3) for y in x], mb=round(max(y[2] for y in x), 1), line=" & ".join(" ".join(c) for c in todo[k])))
    json.dump(rows, open(out, "w"), indent=0)
    us = middle([y[0] for y in got["bbscale"]])
    best = min((middle([y[0] for y in x]), k) for k, x in got.items() if k != "bbscale" and "apart" not in k)
    print(time.strftime("%H:%M:%S"), table, clip, to, name, f"bbscale {us:.3f} s, best {best[0]:.3f} s ({best[1]}), {best[0] / us:.2f} times", flush=True)
