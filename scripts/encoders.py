#!/usr/bin/env python3
"""Existing encoders at 1080p on the Mac: harness.

  encoders.py raw                      raw frames of the clips, so that decoding costs nothing
  encoders.py trial CLIP NAME STEP...  one run each, with VMAF
  encoders.py quality CLIP [NAME...]   every step of an encoder once, with VMAF
  encoders.py round ROUND CLIP [NAME...]   one timing round at the middle step, in changing order
  encoders.py read CLIP                time for reading the raw frames alone
  encoders.py noise CLIP STRENGTH...   Apple's noise filter on the noisy clips of fps.py
  encoders.py show                     speed, and size at equal VMAF
  encoders.py commands

Clips: MEDIA=~/smear/media/enc FRAMES=300 make-clips.sh foodmarket, ride, driving. Each is
encoded twice in a row (600 frames). The ffmpeg is that of build-svt.sh.
"""
import json, math, os, shlex, statistics, subprocess, sys, tempfile, time
import bench
from bench import OUT, REPO, ROOT

FF = bench.alternate(os.environ.get("FFMPEG_SVT", f"{ROOT}/tools/ff3/bin/ffmpeg"))
FF2 = bench.FF
RAW = f"{ROOT}/media/enc"
CLIPS = ["foodmarket", "ride", "driving"]
FRAMES, RATE = 600, 60
LOG = f"{OUT}/encoders.jsonl"
VT = "-profile:v {p} -b:v {q}M -g 120 -bf 2"
SVT = "-c:v libsvtav1 -preset {n} -crf {q} -g 120"
X264 = "-c:v libx264 -preset {n} -crf {q} -g 120"
ENC = {  # name: arguments, steps, file type
    "h264_vt": ("-c:v h264_videotoolbox " + VT.replace("{p}", "high"), [6, 10, 18], "mp4"),
    "hevc_vt": ("-c:v hevc_videotoolbox -tag:v hvc1 " + VT.replace("{p}", "main"), [4, 8, 14], "mp4"),
    "hevc_vt_q": ("-c:v hevc_videotoolbox -tag:v hvc1 -profile:v main -q:v {q} -g 120 -bf 2", [45, 55, 65], "mp4"),
    **{f"x264_{n}": (X264.replace("{n}", n), steps, "mp4") for n, steps in (("ultrafast", [20, 25, 30]), ("veryfast", [18, 22, 27]), ("medium", [19, 24, 29]))},
    **{f"svt_{n}": (SVT.replace("{n}", str(n)), [38, 48, 56], "mp4") for n in (6, 8, 10)},
    # only for trials
    "hevc_vt_nob": ("-c:v hevc_videotoolbox -tag:v hvc1 -profile:v main -b:v {q}M -g 120 -bf 0", [], "mp4"),
    "svt_12": (SVT.replace("{n}", "12"), [], "mp4"),
    "hevc_vt_aq": ("-c:v hevc_videotoolbox -tag:v hvc1 -spatial_aq 1 " + VT.replace("{p}", "main"), [], "mp4"),
    "hevc_vt_10": ("-c:v hevc_videotoolbox -tag:v hvc1 -pix_fmt p010le " + VT.replace("{p}", "main10"), [], "mp4"),
    "hevc_vt_slow": ("-c:v hevc_videotoolbox -tag:v hvc1 -prio_speed 0 " + VT.replace("{p}", "main"), [], "mp4"),
    "h264_vt_slow": ("-c:v h264_videotoolbox -prio_speed 0 " + VT.replace("{p}", "high"), [], "mp4"),
}


def log(row):
    with open(LOG, "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row), flush=True)


def source(clip):
    return f"-stream_loop 1 -f rawvideo -pix_fmt yuv420p -s 1920x1080 -r {RATE} -i {RAW}/{clip}.yuv".split()


def command(name, step, clip, out):
    return [FF, "-v", "error", "-nostdin", "-y", *source(clip), "-frames:v", str(FRAMES),
            *ENC[name][0].replace("{q}", str(step)).split(), "-color_range", "tv", "-colorspace", "bt709", out]


def vmaf(out, clip):
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        # AV1 is decoded by the chip: this ffmpeg has no software decoder for it
        hw = ["-hwaccel", "videotoolbox"] if "svt" in out else []
        bench.score(FF, *hw, "-i", out, *source(clip), "-lavfi",
                    f"[0:v]{bench.alike(RATE)},format=yuv420p[a];[1:v]{bench.alike(RATE)}[b];[a][b]libvmaf=shortest=1:n_threads=10:n_subsample=2:"
                    f"log_fmt=json:log_path={tmp}/v")
        d = json.load(open(f"{tmp}/v"))
    if len(d["frames"]) != FRAMES / 2:
        sys.exit(f"{out}: {len(d['frames'])} frames compared")
    return round(d["pooled_metrics"]["vmaf"]["mean"], 3)


def encode(kind, name, step, clip, round_=0, score=False):
    out = f"{OUT}/enc-{clip}-{name}-{step}.{ENC[name][2]}"
    waited, load, therm = bench.wait_calm() if kind == "speed" else 0, os.getloadavg()[0], bench.sh("pmset", "-g", "therm")
    busy, t = bench.busy_seconds(), time.monotonic()
    p = subprocess.run(["/usr/bin/time", "-l", *command(name, step, clip, out)], capture_output=True, text=True)
    wall, busy = time.monotonic() - t, bench.busy_seconds() - busy
    if p.returncode:
        sys.exit(p.stderr[:800])
    cpu = [l.split() for l in p.stderr.splitlines() if " real " in l][0]
    row = dict(kind=kind, name=name, step=step, clip=clip, round=round_, wall=round(wall, 3), fps=round(FRAMES / wall, 1),
               cpu=float(cpu[2]) + float(cpu[4]), machine_cpu=round(busy, 2), size=os.path.getsize(out),
               mbit=round(os.path.getsize(out) * 8 / (FRAMES / RATE) / 1e6, 3), load=round(load, 2), waited=waited,
               therm="ok" if therm == bench.sh("pmset", "-g", "therm") and therm.count("No ") >= 3 else therm)
    if score:
        row["vmaf"] = vmaf(out, clip)
    os.remove(out)
    log(row)


def at_vmaf(points, want):
    """Mbit/s at a VMAF, on straight lines between the measured points over log(bit rate)."""
    p = sorted(points)
    for (v0, r0), (v1, r1) in zip(p, p[1:]):
        if v0 <= want <= v1:
            return math.exp(math.log(r0) + (want - v0) / (v1 - v0) * (math.log(r1) - math.log(r0)))
    return None


def show():
    rows = [json.loads(l) for l in open(LOG)]
    q = {(r["name"], r["clip"], r["step"]): r for r in rows if r["kind"] == "quality"}
    names = [n for n in ENC if any(k[0] == n for k in q)]
    for clip in CLIPS:
        print(f"\n{clip}: step: Mbit/s, VMAF, frames/s (median and range of the timing rounds)")
        for n in names:
            cells = []
            for (nn, c, s), r in sorted(q.items(), key=lambda k: k[1]["mbit"]):
                if (nn, c) == (n, clip):
                    f = [x["fps"] for x in rows if x["kind"] == "speed" and x["round"] > 0 and (x["name"], x["clip"], x["step"]) == (n, clip, s)]
                    cells.append(f"{s}: {r['mbit']:6.2f} {r['vmaf']:6.2f} " + (f"{statistics.median(f):6.1f} ({min(f):.0f}-{max(f):.0f})" if f else "-"))
            print(f"  {n:16}", " | ".join(cells))
    for want in map(float, os.environ.get("VMAF", "85 90 93 95").split()):
        print(f"\nat VMAF {want:g}: Mbit/s, and size against hevc_vt_q")
        for n in names:
            line, ratios = [], []
            for clip in CLIPS:
                get = lambda m: at_vmaf([(r["vmaf"], r["mbit"]) for (nn, c, s), r in q.items() if (nn, c) == (m, clip)], want)
                a, b = get(n), get("hevc_vt_q")
                line.append(f"{a:6.2f} {a / b * 100:4.0f} %" if a and b else f"{a:6.2f}    -  " if a else "     -      ")
                if a and b:
                    ratios.append(a / b)
            print(f"  {n:16}", " | ".join(line), f"  median {statistics.median(ratios) * 100:.0f} %" if len(ratios) == 3 else "")


def noise(clip, strengths):
    """The noisy frames of fps.py noise: 40 frames, the first five do not count."""
    full, app = f"{ROOT}/media/fps/{clip}-full.mp4", f"{REPO}/build/apple-noise"
    grain = "noise=all_seed=7:alls=12:allf=t"
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        subprocess.run([FF2, "-v", "error", "-nostdin", "-i", full, "-vf", f"trim=end_frame=40,{grain},format=nv12",
                        "-f", "rawvideo", f"{tmp}/in"], check=True)
        for s in strengths:
            waited = 0 if os.environ.get("NOWAIT") else bench.wait_calm()
            said = subprocess.run([app, s, f"{tmp}/in", f"{tmp}/out", "10"], capture_output=True, text=True)
            if said.returncode:
                sys.exit(said.stderr[:500])
            bench.score(FF2, "-f", "rawvideo", "-pix_fmt", "nv12", "-s", "1920x1080", "-r", "60", "-i", f"{tmp}/out", "-i", full, "-lavfi",
                        f"[0:v]{bench.alike(60)},format=yuv420p[d];[1:v]trim=end_frame=40,{bench.alike(60)}[c];"
                        f"[d][c]libvmaf=n_threads=10:feature=name=psnr:log_fmt=json:log_path={tmp}/v")
            f = [x["metrics"] for x in json.load(open(f"{tmp}/v"))["frames"]][5:]
            if os.environ.get("KEEP"):
                os.replace(f"{tmp}/out", f"{OUT}/noise-{clip}-{s}.nv12")
            log(dict(kind="noise", clip=clip, strength=float(s), psnr=round(statistics.mean(x["psnr_y"] for x in f), 2),
                     vmaf=round(statistics.mean(x["vmaf"] for x in f), 2), ms=float(said.stdout.split(",")[1].split()[0]), said=said.stdout.strip()))


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    what, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    main = [n for n in ENC if ENC[n][1]]
    if what == "raw":
        for c in CLIPS:
            subprocess.run([FF, "-v", "error", "-nostdin", "-y", "-i", f"{RAW}/fps/{c}-full.mp4", "-f", "rawvideo", "-pix_fmt", "yuv420p", f"{RAW}/{c}.yuv"], check=True)
            print(c, os.path.getsize(f"{RAW}/{c}.yuv") / 3110400)
    elif what == "trial":
        for step in args[2:]:
            encode("trial", args[1], float(step) if "." in step else int(step), args[0], score=True)
    elif what == "quality":
        for n in args[1:] or main:
            for step in ENC[n][1]:
                encode("quality", n, step, args[0], score=True)
    elif what == "round":
        jobs = [(n, ENC[n][1][1]) for n in (args[2:] or main)]
        r = int(args[0])
        k = r * 2 % len(jobs)
        for n, s in jobs[k:] + jobs[:k]:
            encode("speed", n, s, args[1], r)
    elif what == "read":
        for _ in range(3):
            t = time.monotonic()
            subprocess.run([FF, "-v", "error", "-nostdin", *source(args[0]), "-frames:v", str(FRAMES), "-f", "null", "-"], check=True)
            log(dict(kind="read", clip=args[0], wall=round(time.monotonic() - t, 3)))
    elif what == "noise":
        noise(args[0], args[1:])
    elif what == "show":
        show()
    elif what == "commands":
        for n in main:
            print(shlex.join(command(n, ENC[n][1][1], "CLIP", f"out.{ENC[n][2]}")).replace(ROOT, "~/smear"))
    else:
        sys.exit(__doc__)
