#!/usr/bin/env python3
"""Frame rate conversion and filter baselines: harness.

  fps.py filters [NAME...]          ms per 1080p frame of ffmpeg filters, 1 to 10 processes
  fps.py make TOOL IN OUT [MBIT]    30 to 60 frames/s with one tool (also 25 to 50)
  fps.py quality CLIP TOOL...       rebuild every second frame of a clip, compare with the original
  fps.py round ROUND TOOL...        one interleaved timing round, file to file
  fps.py noise CLIP FILTER...       remove artificial noise again and compare with the clean clip
  fps.py show quality|speed|filters

A tool is smear, apple-MODE (scripts/apple-fps.m) or an ffmpeg filter from FPS below; with
"@6" behind its name the clip is cut into 6 parts that run at the same time and are joined.
Clips come from make-clips.sh. Quality is measured on the made frames only (odd numbers).
"""
import json, os, re, statistics, subprocess, sys, tempfile, time
import bench
from bench import FF, OURS, OUT, PROBE, REPO, ROOT

MEDIA = f"{ROOT}/media/fps"
SPEED_IN = os.environ.get("FPS_IN", f"{MEDIA}/speed.mp4")
LOG = {k: f"{OUT}/fps-{k}.jsonl" for k in ("quality", "speed", "filters", "noise")}
APPLE = f"{REPO}/build/apple-fps"

# {r} is the output rate
FPS = {
    "dup": "minterpolate=fps={r}:mi_mode=dup",
    "blend": "minterpolate=fps={r}:mi_mode=blend",
    "framerate": "framerate=fps={r}",
    "mci": "minterpolate=fps={r}:mi_mode=mci",
    "mci-aobmc": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc",
    "mci-vsbmc": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:vsbmc=1",
    "mci-bidir": "minterpolate=fps={r}:mi_mode=mci:me_mode=bidir",
    "mci-bidir-aobmc": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir",
    "mci-bidir-vsbmc": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1",
    "mci-mb8": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:mb_size=8",
    "mci-far": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:search_param=64",
    "mci-mb4": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:mb_size=4",
    "mci-mb8-far": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:mb_size=8:search_param=64",
    "mci-umh": "minterpolate=fps={r}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:me=umh",
    "mci-ds": "minterpolate=fps={r}:mi_mode=mci:me=ds",
    "mci-hexbs": "minterpolate=fps={r}:mi_mode=mci:me=hexbs",
    "mci-esa": "minterpolate=fps={r}:mi_mode=mci:me=esa",
}
OTHER = {
    "none": "null",
    "hqdn3d": "hqdn3d",
    "nlmeans": "nlmeans",
    "nlmeans-light": "nlmeans=p=5:r=9",
    "bwdif": "bwdif=mode=send_frame:deint=all",
}


def log(kind, row):
    with open(LOG[kind], "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row), flush=True)


def rows(kind):
    return [json.loads(l) for l in open(LOG[kind])]


def probe(path):
    s = json.loads(bench.sh(PROBE, "-v", "error", "-count_packets", "-select_streams", "v", "-show_entries",
                            "stream=r_frame_rate,nb_read_packets,duration", "-of", "json", path))["streams"][0]
    a, b = s["r_frame_rate"].split("/")
    return int(a) / int(b), int(s["nb_read_packets"])


def encoder(mbit):
    return f"-c:v h264_videotoolbox -profile:v high -b:v {mbit}M -g 60 -bf 2".split()


def ffmpeg_whole(name, src, out, mbit):
    rate, n = probe(src)
    # the filter needs frames after the last one, and gives 2N frames only then
    f = f"tpad=stop_mode=clone:stop=2,{FPS[name].format(r=round(rate * 2))},format=nv12"
    subprocess.run([FF, "-v", "error", "-nostdin", "-y", "-i", src, "-vf", f, "-frames:v", str(2 * n),
                    *encoder(mbit), "-c:a", "copy", out], check=True)


def in_parts(name, parts, src, out, mbit):
    rate, n = probe(src)
    edges = [n * k // parts for k in range(parts + 1)]
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        jobs = []
        for k in range(parts):
            a, b = edges[k], edges[k + 1]
            if name.startswith("apple-"):
                jobs.append(subprocess.Popen([APPLE, name[6:], src, f"{tmp}/{k:02}.mp4", str(mbit), str(a), str(b - a)]))
                continue
            # two frames more than needed, repeated at the end of the file
            f = (f"trim=end_frame={b - a + 2},tpad=stop_mode=clone:stop=2,"
                 f"{FPS[name].format(r=round(rate * 2))},format=nv12")
            seek = ["-ss", f"{(a - 0.5) / rate:.6f}"] if a else []
            jobs.append(subprocess.Popen([FF, "-v", "error", "-nostdin", "-y", *seek, "-i", src, "-an", "-vf", f,
                                          "-frames:v", str(2 * (b - a)), *encoder(mbit), f"{tmp}/{k:02}.mp4"]))
        if any([p.wait() for p in jobs]):
            sys.exit("a part failed")
        with open(f"{tmp}/list", "w") as f:
            f.writelines(f"file '{tmp}/{k:02}.mp4'\n" for k in range(parts))
        subprocess.run([FF, "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", f"{tmp}/list",
                        "-i", src, "-map", "0:v", "-map", "1:a?", "-c", "copy", out], check=True)


def make(tool, src, out, mbit=8):
    if tool == "smear":
        rate = probe(src)[0]
        subprocess.run([OURS, "-q", "-y", "--fps", f"{rate * 2:g}", "--bitrate", f"{mbit}M", src, out], check=True)
    elif tool.startswith("apple-") and "@" not in tool:
        subprocess.run([APPLE, tool[6:], src, out, str(mbit)], check=True)
    elif "@" in tool:
        name, parts = tool.split("@")
        in_parts(name, int(parts), src, out, mbit)
    else:
        ffmpeg_whole(tool, src, out, mbit)


def quality(clip, tool):
    full, half, out = f"{MEDIA}/{clip}-full.mp4", f"{MEDIA}/{clip}-half.mp4", f"{OUT}/q-{clip}-{tool}.mp4"
    make(tool, half, out, 100)
    made, want = probe(out)[1], 2 * probe(half)[1]
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        bench.score(FF, "-i", out, "-i", full, "-lavfi",
                    f"[0:v]{bench.alike(60)}[a];[1:v]{bench.alike(60)}[b];[a][b]libvmaf=shortest=1:n_threads=10:"
                    f"feature=name=psnr:log_fmt=json:log_path={tmp}/v")
        frames = [f["metrics"] for f in json.load(open(f"{tmp}/v"))["frames"]]
    mean = lambda k, first: statistics.mean(f[k] for f in frames[first:want - 1:2])
    odd = [f["psnr_y"] for f in frames[1:want - 1:2]]
    log("quality", dict(clip=clip, tool=tool, frames=made, wanted=want, psnr=round(statistics.mean(odd), 3),
                        psnr_worst=round(min(odd), 2), vmaf=round(mean("vmaf", 1), 3),
                        kept_psnr=round(mean("psnr_y", 0), 2)))
    if not os.environ.get("KEEP"):
        os.remove(out)  # large: 100 Mbit/s


def noise(clip, filters_):
    """Noise is generated from a fixed seed; "null" as the filter scores the noisy clip itself."""
    full, sigma = f"{MEDIA}/{clip}-full.mp4", os.environ.get("NOISE", "12")
    for f in filters_:
        with tempfile.TemporaryDirectory(dir=OUT) as tmp:
            bench.score(FF, "-i", full, "-lavfi",
                            f"[0:v]trim=end_frame=40,split[c][n];[n]noise=all_seed=7:alls={sigma}:allf=t,{f},format=yuv420p[d];"
                            f"[d][c]libvmaf=n_threads=10:feature=name=psnr:log_fmt=json:log_path={tmp}/v")
            # the first frames lack a history for the filters that look back
            frames = [x["metrics"] for x in json.load(open(f"{tmp}/v"))["frames"]][5:]
        log("noise", dict(clip=clip, filter=f, noise=int(sigma), **{k: round(statistics.mean(x[m] for x in frames), 2)
                                                                    for k, m in (("psnr", "psnr_y"), ("vmaf", "vmaf"))}))


def timed(cmd):
    t = time.monotonic()
    p = subprocess.run(["/usr/bin/time", "-l", *cmd], capture_output=True, text=True)
    wall = time.monotonic() - t
    if p.returncode:
        sys.exit(p.stderr[:600])
    get = lambda pattern: float(re.search(pattern, p.stderr)[1])
    return dict(wall=round(wall, 3), cpu=round(get(r"([\d.]+) user") + get(r"([\d.]+) sys"), 2),
                footprint=int(get(r"(\d+)\s+peak memory footprint")))


def speed_round(r, tools):
    tools = tools[r % len(tools):] + tools[:r % len(tools)]
    for tool in tools:
        waited, load, therm = bench.wait_calm(), os.getloadavg()[0], bench.sh("pmset", "-g", "therm")
        out, busy = f"{OUT}/speed-{tool}.mp4", bench.busy_seconds()
        row = timed([sys.executable, __file__, "make", tool, SPEED_IN, out])
        row |= dict(tool=tool, round=r, source=os.path.basename(SPEED_IN), machine_cpu=round(bench.busy_seconds() - busy, 1),
                    size=os.path.getsize(out), load=round(load, 2), waited=waited,
                    therm="ok" if therm == bench.sh("pmset", "-g", "therm") and therm.count("No ") >= 3 else therm)
        log("speed", row)


def raw_frames(filter_, processes, frames):
    """Wall seconds for processes x frames from raw video, so that decoding costs nothing."""
    cmd = [FF, "-v", "error", "-nostdin", "-stream_loop", "-1", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "1920x1080",
           "-r", "30", "-i", f"{MEDIA}/raw.yuv", "-vf", f"trim=end_frame={frames},{filter_}", "-f", "null", "-"]
    t = time.monotonic()
    if any([p.wait() for p in [subprocess.Popen(cmd) for _ in range(processes)]]):
        sys.exit("filter failed: " + filter_)
    return time.monotonic() - t


def filters(names):
    raw = f"{MEDIA}/raw.yuv"
    if not os.path.exists(raw):  # 60 real frames
        subprocess.run([FF, "-v", "error", "-y", "-i", f"{MEDIA}/foodmarket-half.mp4", "-frames:v", "60",
                        "-f", "rawvideo", "-pix_fmt", "yuv420p", raw], check=True)
    for name in names or [*FPS, *OTHER]:
        f = (FPS | OTHER)[name].format(r=60)
        for processes in map(int, os.environ.get("PROCESSES", "1 2 4 6 10").split()):
            # the difference of a long and a short run leaves the start out; about 15 s for the long one
            few = 6
            short = raw_frames(f, processes, few)
            many = few + max(12, min(600, int(15 / max(short / few, 0.002))))
            bench.wait_calm()
            ms = []
            for _ in range(3):
                a, b = raw_frames(f, processes, few), raw_frames(f, processes, many)
                ms.append((b - a) / (many - few) / processes * 1000)
            log("filters", dict(name=name, processes=processes, frames=many, ms=round(statistics.median(ms), 2),
                                all=[round(x, 2) for x in ms]))


def show(kind):
    rs = rows(kind)
    if kind == "filters":
        for name in dict.fromkeys(r["name"] for r in rs):
            print(f"{name:14}", *[f"{r['processes']:2}: {r['ms']:7.2f} ({min(r['all']):.2f}-{max(r['all']):.2f})" for r in rs if r["name"] == name])
    elif kind == "quality":
        last = {(r["tool"], r["clip"]): r for r in rs}
        clips = list(dict.fromkeys(c for _, c in last))
        print(f"{'tool':18}", *[f"{c:>14}" for c in clips], f"{'median':>14}")
        for tool in dict.fromkeys(t for t, _ in last):
            have = [last.get((tool, c)) for c in clips]
            real = [h for h in have if h and h["clip"] != "cuts"]
            print(f"{tool:18}", *[f"{h['psnr']:6.2f} {h['vmaf']:7.2f}" if h else " " * 14 for h in have],
                  f"{statistics.median(h['psnr'] for h in real):6.2f} {statistics.median(h['vmaf'] for h in real):7.2f}"
                  if real else "", "" if all(h["frames"] == h["wanted"] for h in have if h) else "WRONG COUNT")
    else:
        rs = [r for r in rs if r["round"] > 0]
        for tool in dict.fromkeys(r["tool"] for r in rs):
            t = [r for r in rs if r["tool"] == tool]
            w, m = [r["wall"] for r in t], lambda k: statistics.median(r[k] for r in t)
            print(f"{tool:18} n={len(w)} {statistics.median(w):7.2f} s ({min(w):.2f}-{max(w):.2f}) first/last "
                  f"{abs(w[-1] / w[0] - 1) * 100:.1f}% cpu {m('cpu'):.1f} machine {m('machine_cpu'):.1f} "
                  f"footprint {m('footprint') / 2**20:.0f} MiB size {m('size') / 1e6:.1f} MB")


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    what, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if what == "filters":
        filters(args)
    elif what == "make":
        make(*args[:3], *map(int, args[3:]))
    elif what == "quality":
        for tool in args[1:]:
            quality(args[0], tool)
    elif what == "noise":
        noise(args[0], args[1:])
    elif what == "round":
        speed_round(int(args[0]), args[1:])
    elif what == "show":
        show(args[0])
    else:
        sys.exit(__doc__)
