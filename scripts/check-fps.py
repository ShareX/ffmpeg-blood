#!/usr/bin/env python3
"""Checks the files that smear --fps and --slow write.

  check-fps.py media          small inputs from media/fps/speed40.mp4: rates, sizes, HDR, odd times
  check-fps.py files          frame count, length, times, sound and decoding of every output
  check-fps.py errors         bad input and options: a message, status 1 and no output file
  check-fps.py repeat IN N    the same conversion N times; every frame must stay within 45 dB of the first
  check-fps.py same A B       PSNR between two files, frame by frame: seams, repeated runs

Each line is a JSON object with "ok"; the exit status is 1 if one is false.
"""
import json, os, re, subprocess, sys
import bench
from bench import FF, OURS, OUT, PROBE, ROOT

MEDIA = f"{ROOT}/media/check"
SOURCE = f"{ROOT}/media/fps/speed40.mp4"
X = "-c:v libx264 -preset veryfast -crf 14 -pix_fmt yuv420p -color_primaries bt709 -color_trc bt709 -colorspace bt709 -c:a aac -b:a 160k".split()
PQ = "-c:v hevc_videotoolbox -profile:v main10 -b:v 20M -tag:v hvc1 -c:a aac -b:a 160k".split()
# name: filter, encoder. All are 4 s with the sound of the source.
INPUTS = {
    "30": ("null", X), "24": ("fps=24", X), "25": ("fps=25", X), "2997": ("fps=30000/1001", X), "2398": ("fps=24000/1001", X),
    "portrait": ("crop=606:1080,scale=1080:1920", X), "720": ("scale=1280:720", X), "4k": ("scale=3840:2160", X),
    "hdr": ("scale=out_color_matrix=bt2020:out_range=tv,format=p010le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc", PQ),
    # every fifth frame missing, as from a screen recording or a phone in the dark
    "uneven": ("select=mod(n\\,5)", X), "small": ("scale=320:180", X), "bframes": ("null", [*X, "-bf", "3"]),
}
# input, arguments, output rate, times as long
JOBS = [
    ("30", "--fps 60", 60, 1), ("30", "--fps 120", 120, 1), ("30", "--fps 59.94", 60, 1), ("24", "--fps 60", 60, 1), ("25", "--fps 60", 60, 1),
    ("25", "--fps 50", 50, 1), ("2997", "--fps 59.94", 60000 / 1001, 1), ("2997", "--fps 60", 60000 / 1001, 1), ("2398", "--fps 60", 60, 1),
    ("30", "--slow 2", 30, 2), ("30", "--slow 4", 30, 4), ("30", "--slow 2 --fps 60", 60, 2), ("2997", "--slow 2", 30000 / 1001, 2),
    ("30", "--fps 60 --size 1280x720", 60, 1), ("4k", "--fps 60 --size 1920x1080", 60, 1), ("4k", "--fps 60 --bitrate 30M", 60, 1),
    ("portrait", "--fps 60", 60, 1), ("720", "--fps 60", 60, 1), ("small", "--fps 60", 60, 1), ("hdr", "--fps 60 --sdr", 60, 1),
    ("uneven", "--fps 60", 60, 1), ("bframes", "--fps 60", 60, 1), ("30", "--fps 60 --no-b-frames", 60, 1),
    ("30", "--fps 60 --size 16x16", 60, 1), ("one", "--fps 60", 60, 1), ("two", "--fps 60", 60, 1), ("silent", "--fps 60", 60, 1), ("late", "--fps 60", 60, 1),
]
BAD = [
    ("30", "--fps 30"), ("30", "--fps 24"), ("30", "--fps 0"), ("30", "--fps x"), ("30", "--fps 1000"), ("30", "--slow 1"), ("30", "--slow 9"),
    ("30", "--slow 1.5"), ("30", "--fps 60 --text hello"), ("30", "--fps 60 --logo x.png"), ("hdr", "--fps 60"), ("missing", "--fps 60"),
    ("cutoff", "--fps 60"), ("damaged", "--fps 60"), ("sound", "--fps 60"), ("text", "--fps 60"),
]


def ff(*args):
    subprocess.run([FF, "-v", "error", "-nostdin", "-y", *args], check=True)


def media():
    os.makedirs(MEDIA, exist_ok=True)
    at = lambda n: f"{MEDIA}/{n}.mp4"
    for name, (f, enc) in INPUTS.items():
        ff("-ss", "10", "-t", "4", "-i", SOURCE, "-vf", f, *(["-fps_mode", "vfr"] if name == "uneven" else []), *enc, at(name))
    for name, n in (("one", 1), ("two", 2)):
        ff("-i", SOURCE, "-an", "-frames:v", str(n), *X, at(name))
    ff("-i", at("30"), "-an", "-c", "copy", at("silent"))
    ff("-i", at("30"), "-vn", "-c", "copy", at("sound"))
    # the picture starts half a second after the sound
    ff("-i", at("30"), "-itsoffset", "0.5", "-i", at("30"), "-map", "1:v", "-map", "0:a", "-c", "copy", at("late"))
    whole = open(at("30"), "rb").read()
    open(at("cutoff"), "wb").write(whole[:len(whole) // 2])
    middle = bytearray(whole)
    for i in range(len(middle) // 3, len(middle) * 2 // 3, 97):
        middle[i] ^= 0x5A
    open(at("damaged"), "wb").write(middle)
    open(at("text"), "w").write("this is not a film\n" * 100)


def stream(path):
    d = json.loads(bench.sh(PROBE, "-v", "error", "-count_packets", "-select_streams", "v", "-show_entries",
                            "stream=r_frame_rate,avg_frame_rate,nb_read_packets,duration,start_time,width,height,color_space", "-of", "json", path))["streams"][0]
    a, b = d["avg_frame_rate"].split("/")
    return d | dict(rate=int(a) / int(b), n=int(d["nb_read_packets"]), length=float(d["duration"]), start=float(d["start_time"]))


def times(path):
    """Of the frames as they are shown."""
    out = bench.sh(PROBE, "-v", "error", "-select_streams", "v", "-show_entries", "packet=pts_time", "-of", "csv=p=0", path)
    return sorted(float(l.strip(",")) for l in out.split())


def sound(path):
    """Packet sizes and hashes, and the times apart from them."""
    if "audio" not in bench.sh(PROBE, "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", path):
        return [], []
    out = subprocess.run([FF, "-v", "error", "-nostdin", "-i", path, "-map", "0:a", "-c", "copy", "-copyts", "-f", "framemd5", "-"], capture_output=True, text=True).stdout
    rows = [re.split(r",\s*", l) for l in out.splitlines() if l and l[0] != "#"]
    return [(r[4], r[5]) for r in rows], [int(r[2]) for r in rows]


def report(rows):
    good = True
    for r in rows:
        print(json.dumps(r), flush=True)
        good = good and r["ok"]
    sys.exit(0 if good else 1)


def files(jobs):
    for name, args, rate, slow in jobs:
        src, out = f"{MEDIA}/{name}.mp4", f"{OUT}/check.mp4"
        p = subprocess.run(["/usr/bin/time", "-l", OURS, "-y", *args.split(), src, out], capture_output=True, text=True)
        if p.returncode:
            yield dict(input=name, args=args, ok=False, error=p.stderr.splitlines()[0])
            continue
        a, b, t = stream(src), stream(out), times(out)
        length = a["length"] * slow
        steps = [y - x for x, y in zip(t, t[1:])] or [1 / rate]
        faults = []
        if abs(b["n"] - length * rate) > 1: faults.append(f"{b['n']} frames, {length * rate:.2f} wanted")
        if abs(b["length"] - length) > 1 / rate + 0.001: faults.append(f"{b['length']} s, {length:.3f} wanted")
        if max(abs(s - 1 / rate) for s in steps) > 0.0011: faults.append(f"steps from {min(steps)} to {max(steps)}")
        if abs(b["start"] - a["start"]) > 0.0011: faults.append(f"starts at {b['start']}, source at {a['start']}")
        if slow > 1 and sound(out)[0]: faults.append("has sound")
        if slow == 1:
            (x, tx), (y, ty) = sound(src), sound(out)
            if x != y: faults.append(f"sound differs: {len(x)} and {len(y)} packets")
            elif tx != ty: faults.append(f"sound times differ, first {tx[:2]} and {ty[:2]}")
        said = subprocess.run([FF, "-v", "error", "-nostdin", "-i", out, "-f", "null", "-"], capture_output=True, text=True).stderr
        if said: faults.append("decoding: " + said[:200])
        yield dict(input=name, args=args, ok=not faults, frames=[a["n"], b["n"]], length=[a["length"], b["length"]], size=f"{b['width']}x{b['height']}",
                   matrix=b.get("color_space"), sound=len(sound(out)[0]), mib=round(int(re.search(r"(\d+)\s+peak memory", p.stderr)[1]) / 2**20),
                   said=p.stderr.splitlines()[0], faults=faults)
        os.remove(out)


def errors():
    out = f"{OUT}/check-bad.mp4"
    for name, args in BAD:
        for f in (out, out + ".part.mp4"):
            if os.path.exists(f): os.remove(f)
        try:
            p = subprocess.run([OURS, "-q", *args.split(), f"{MEDIA}/{name}.mp4", out], capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            yield dict(input=name, args=args, ok=False, status="hangs")
            continue
        left = [f for f in (out, out + ".part.mp4") if os.path.exists(f)]
        yield dict(input=name, args=args, ok=p.returncode == 1 and p.stderr.startswith("smear: ") and not left, status=p.returncode, said=p.stderr.strip()[:200], left=left)
    # an existing file stays as it is
    open(out, "w").write("mine")
    p = subprocess.run([OURS, "-q", "--fps", "60", f"{MEDIA}/30.mp4", out], capture_output=True, text=True)
    yield dict(input="30", args="--fps 60, output exists", ok=p.returncode == 1 and open(out).read() == "mine", status=p.returncode, said=p.stderr.strip())
    os.remove(out)
    p = subprocess.run([OURS, "-q", "--fps", "60", f"{MEDIA}/30.mp4", f"{OUT}/no/such/folder.mp4"], capture_output=True, text=True)
    yield dict(input="30", args="--fps 60, no such folder", ok=p.returncode == 1 and p.stderr.startswith("smear: "), status=p.returncode, said=p.stderr.strip())


def psnr(a, b):
    said = bench.score(FF, "-i", a, "-i", b, "-lavfi", f"[0:v]{bench.alike(60)}[x];[1:v]{bench.alike(60)}[y];[x][y]psnr=stats_file=-")
    return [float(v) for v in re.findall(r"psnr_y:(\S+)", said)]


def compare(a, b):
    y, n = psnr(a, b), [stream(f)["n"] for f in (a, b)]
    return dict(a=os.path.basename(a), b=os.path.basename(b), frames=n, compared=len(y), identical=sum(v == float("inf") for v in y),
                psnr_worst=str(min(y)), worst_at=y.index(min(y)), ok=n[0] == n[1] and min(y) >= 40)


def repeat(src, times):
    first, out, bad = f"{OUT}/check-first.mp4", f"{OUT}/check.mp4", []
    for k in range(times + 1):
        subprocess.run([OURS, "-q", "-y", "--fps", "60", "--bitrate", "100M", src, out if k else first], check=True)
        if k:
            y = psnr(first, out)
            bad += [(k, i, v) for i, v in enumerate(y) if v < 45]
    os.remove(first), os.remove(out)
    yield dict(input=os.path.basename(src), repeats=times, bad=bad, ok=not bad)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    what, a = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if what == "media":
        media()
    elif what == "files":
        report(files([j for j in JOBS if not a or j[0] in a]))
    elif what == "errors":
        report(errors())
    elif what == "same":
        report([compare(*a)])
    elif what == "repeat":
        report(repeat(a[0], int(a[1])))
    else:
        sys.exit(__doc__)
