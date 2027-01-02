#!/usr/bin/env python3
"""Size, quality and time of encoders on clips: the points from which curves are drawn.

    python3 curve.py OUT.json --clips A.y4m,B.y4m --cases CASE,CASE [--points P,P,P,P] [--frames N] [--runs N] [--ffmpeg F] [--tool T] [--svt S]

A case is NAME or NAME@THREADS: x265 presets with an optional tune and options ("medium", "fast/ssim", "ultrafast/none/bframes=4:aq-mode=2"), "x264-medium",
"svt-7", or "bb" with options after slashes ("bb/--speed/2"). Points are CRF, QP or --quality. What is in OUT.json already is not done again. The encodes run
alone, one after the other, from pictures in /dev/shm to a file there; quality is measured afterwards.
"""
import argparse
import json
import math
import os
import re
import statistics
import subprocess
import time
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "dropin" / "tools"))
import ffmpeg_reference

WORK = "/dev/shm/bbhevcenc-curve"
POINTS = {"x265": [20, 24, 28, 33], "x264": [18, 22, 26, 31], "svt": [24, 28, 32, 37], "bb": [22, 26, 30, 35]}


def family(case):
    n = case.split("@")[0]
    return "bb" if n == "bb" or n.startswith("bb/") else "x264" if n.startswith("x264-") else "svt" if n.startswith("svt-") else "x265"


def command(o, case, point, clip, out):
    name, _, threads = case.partition("@")
    kind = family(case)
    parts = name.split("/")
    head = [o.ffmpeg, "-v", "error", "-nostdin", "-i", clip]
    if kind == "bb":
        return [o.tool, clip, "--quality", str(point)] + parts[1:] + (["--threads", threads] if threads else []) + ["-o", out]
    if kind == "x264":
        return head + ["-c:v", "libx264", "-preset", name[5:], "-crf", str(point)] + (["-threads", threads] if threads else []) + ["-f", "h264", "-y", out]
    if kind == "svt":
        w, h, rate, per = size_of(clip)
        return [o.svt, "-i", clip, "-w", str(w), "-h", str(h), "-encMode", name[4:], "-rc", "0", "-q", str(point), "-intra-period", "255", "-b", out] + (["-lp", threads] if threads else [])
    more = ["log-level=error"]
    if threads == "1":
        more += ["pools=none", "frame-threads=1", "no-wpp=1"]
    elif threads:
        more += ["frame-threads=" + threads]
    tune = []
    if len(parts) > 1 and parts[1] != "none":
        tune = ["-tune", parts[1]]
    if len(parts) > 2:
        more += [parts[2]]
    return head + ["-c:v", "libx265", "-preset", parts[0], *tune, "-crf", str(point), "-x265-params", ":".join(more)] + (["-threads", "1"] if threads == "1" else []) + ["-f", "hevc", "-y", out]


def size_of(clip):
    with open(clip, "rb") as f:
        head = f.readline()
    w, h = (int(re.search(rb" %s(\d+)" % k, head)[1]) for k in (b"W", b"H"))
    r = re.search(rb" F(\d+):(\d+)", head)
    return w, h, int(r[1]), int(r[2])


def cut(source, target, frames):
    with open(source, "rb") as f, open(target, "wb") as o:
        head = f.readline()
        w, h = (int(re.search(rb" %s(\d+)" % k, head)[1]) for k in (b"W", b"H"))
        deep = 2 if b"p10" in head else 1
        o.write(head)
        for _ in range(frames):
            line = f.readline()
            d = f.read(w * h * 3 // 2 * deep)
            if len(d) < w * h * 3 // 2 * deep:
                break
            o.write(line + d)


def run(line, out):
    if os.path.exists(out):
        os.remove(out)
    start = time.perf_counter()
    p = subprocess.Popen(line, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    said = p.stderr.read()
    _, status, use = os.wait4(p.pid, 0)
    took = time.perf_counter() - start
    if status:
        raise SystemExit("failed: " + " ".join(line) + "\n" + said[:300].decode(errors="replace"))
    return took, use.ru_utime + use.ru_stime, use.ru_maxrss / 1024


def quality(o, clip, stream):
    w, h, rate, per = size_of(clip)
    log = stream + ".json"
    # Pictures are paired by their numbers, whatever times the files give them. Without the same colours on both sides ffmpeg converts one of them before it compares: streams of this encoder say what they are, Y4M files do not.
    same = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709,settb=1/1000,setpts=N*40,split=3"
    graph = ("[0:v]" + same + "[a][b][c];[1:v]" + same + "[d][e][f];[a][d]libvmaf=model=version=vmaf_v0.6.1\\\\:name=vmaf|version=vmaf_v0.6.1neg\\\\:name=neg:n_threads=2:log_fmt=json:log_path=%s[x];[b][e]ssim[y];[c][f]psnr[z]" % log)
    p = subprocess.run([o.ffmpeg, "-hide_banner", "-nostdin", "-threads", "2", "-r", "%d/%d" % (rate, per), "-i", stream, "-i", clip, "-filter_complex", graph, "-map", "[x]", "-map", "[y]", "-map", "[z]", "-f", "null", "-"], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(p.stderr[-2000:])
    with open(log) as f:
        d = json.load(f)
    ssim = float(re.search(r"SSIM Y:([\d.]+)", p.stderr)[1])
    psnr = float(re.search(r"PSNR y:([\d.]+)", p.stderr)[1])
    os.remove(log)
    pool = d["pooled_metrics"]
    parts = {k: pool[f]["mean"] for k, f in (("adm", "integer_adm2"), ("vif0", "integer_vif_scale0"), ("vif1", "integer_vif_scale1"), ("vif2", "integer_vif_scale2"), ("vif3", "integer_vif_scale3"))}
    if getattr(o, "each", False):
        parts["each"] = [f["metrics"] for f in d["frames"]]
    return {"vmaf": pool["vmaf"]["mean"], "neg": pool["neg"]["mean"], **parts, "ssim": ssim, "ssim_db": -10 * math.log10(max(1 - ssim, 1e-9)), "psnr": psnr, "frames": len(d["frames"])}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("result")
    a.add_argument("--clips", required=True)
    a.add_argument("--cases", required=True)
    a.add_argument("--points", default="")
    a.add_argument("--frames", type=int, default=60)
    a.add_argument("--runs", type=int, default=1)
    a.add_argument("--again", action="store_true")
    a.add_argument("--quiet", action="store_true")
    a.add_argument("--side", type=int, default=1, help="how many encodes at once; more than 1 makes the times worthless")
    a.add_argument("--ffmpeg")
    a.add_argument("--tool", default=os.path.expanduser("~/work/bbhevcenc"))
    a.add_argument("--svt", default=os.path.expanduser("~/work/svt/SVT-HEVC-1.5.1/Bin/Release/SvtHevcEncApp"))
    o = a.parse_args()
    o.ffmpeg, _ = ffmpeg_reference.pair(o.ffmpeg)
    o.points = [int(x) for x in o.points.split(",") if x]
    done = json.load(open(o.result)) if os.path.exists(o.result) else {}
    work = "%s-%d" % (WORK, os.getpid())
    os.makedirs(work, exist_ok=True)
    try:
        for path in o.clips.split(","):
            name = os.path.basename(path).replace(".y4m", "")
            clip = work + "/in.y4m"
            jobs = [(c, p) for p in range(9) for c in o.cases.split(",") if p < len(o.points or POINTS[family(c)])]
            jobs = [(c, (o.points or POINTS[family(c)])[i]) for c, i in jobs]
            jobs = [(c, p) for c, p in jobs if o.again or "%s|%s|%d|%d" % (name, c, p, o.frames) not in done]
            if not jobs:
                continue
            cut(path, clip, o.frames)
            got = {}
            name_of = lambda i, c: "%s/%d.%s" % (work, i, "h264" if family(c) == "x264" else "hevc")
            if o.side > 1:
                with ThreadPoolExecutor(o.side) as pool:
                    for i, r in enumerate(pool.map(lambda j: run(command(o, j[1][0], j[1][1], clip, name_of(j[0], j[1][0])), name_of(j[0], j[1][0])), enumerate(jobs))):
                        got[i] = [r]
            for r in range(o.runs if o.side == 1 else 0):
                for i, (c, p) in enumerate(jobs):
                    got.setdefault(i, []).append(run(command(o, c, p, clip, name_of(i, c)), name_of(i, c)))
            waiting = list(enumerate(jobs))
            def judge(job):
                i, (c, p) = job
                out = "%s/%d.%s" % (work, i, "h264" if family(c) == "x264" else "hevc")
                q = quality(o, clip, out)
                q["bytes"] = os.path.getsize(out)
                q["mbit"] = q["bytes"] * 8 / q["frames"] * size_of(clip)[2] / size_of(clip)[3] / 1e6
                if o.side > 1:
                    os.remove(out)
                    return (c, p), q
                q["wall"] = statistics.median(x[0] for x in got[i])
                q["cpu"] = statistics.median(x[1] for x in got[i])
                q["rss_mb"] = max(x[2] for x in got[i])
                os.remove(out)
                return (c, p), q
            with ThreadPoolExecutor(2) as pool:
                for (c, p), q in pool.map(judge, waiting):
                    done["%s|%s|%d|%d" % (name, c, p, o.frames)] = q
                    if not o.quiet:
                        print("%-12s %-28s %3d  %8.0f kB %7.2f Mbit/s  vmaf %6.2f  ssim %6.3f dB  psnr %6.2f  %6.2f s  cpu %6.2f" % (name, c, p, q["bytes"] / 1000, q["mbit"], q["vmaf"], q["ssim_db"], q["psnr"], q.get("wall", 0), q.get("cpu", 0)), flush=True)
            with open(o.result, "w") as f:
                json.dump(done, f, indent=0, sort_keys=True)
    finally:
        for f in os.listdir(work):
            os.remove(work + "/" + f)
        os.rmdir(work)


main()
