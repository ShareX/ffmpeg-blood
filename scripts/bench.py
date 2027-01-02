#!/usr/bin/env python3
"""Timing harness.

  bench.py round SET ROUND     one interleaved round of a set, appended to the log
  bench.py candidates NAME...  each named ffmpeg candidate once
  bench.py references          near lossless versions of jobs 2 to 4 for VMAF
  bench.py commands            the exact commands of all sets
  bench.py show                medians, ranges and ratios from the log

One round runs every command of the set once, in rotating order. Round 0 is the
warm-up. Before each command: mains power, no thermal warning, load below 3.
"""
import ctypes, json, os, re, shlex, statistics, subprocess, sys, time

from bench_reference import alternate, ref

ROOT = os.path.expanduser("~/smear")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDR, HDR, LOGO = (f"{ROOT}/media/{f}" for f in ("sdr.mp4", "hdr.mp4", "logo.png"))
OUT = f"{ROOT}/out"
LOG = os.environ.get("BENCH_LOG", f"{OUT}/bench-{ref.VERSION}.jsonl")
FF, PROBE = ref.pair()
BREW = os.environ.get("FFMPEG_BREW", "/opt/homebrew/bin/ffmpeg")
OURS = f"{REPO}/build/smear"

HW = "-hwaccel videotoolbox -hwaccel_output_format videotoolbox_vld".split()
UP = "-init_hw_device videotoolbox=vt -filter_hw_device vt".split()
CL = "-init_hw_device videotoolbox=vt -init_hw_device opencl=cl@vt -filter_hw_device cl".split()
VT = "-c:v h264_videotoolbox -profile:v high -b:v 8M -g 60 -bf 2 -c:a copy".split()
X264 = "-c:v libx264 -preset medium -crf 23 -c:a copy".split()
CM = "color_matrix=bt709:color_primaries=bt709:color_transfer=bt709"
# scale_vt converts the picture but leaves the old matrix on the filter link
TAG = "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709"
# scale_vt does primaries, transfer and size, swscale the matrix and 8 bit: more work
# than scale_vt alone, but much faster on this machine (see the benchmark document)
SWS = ("scale_vt=1920:1080:color_matrix=bt2020nc:color_primaries=bt709:color_transfer=bt709,hwdownload,"
       "format=p010le,scale=in_color_matrix=bt2020:out_color_matrix=bt709")
TEXT = ("drawtext=fontfile=/System/Library/Fonts/Helvetica.ttc:text='smear benchmark'"
        ":fontsize=48:fontcolor=white:x=40:y=h-th-40")
# logo and text composed once on a transparent canvas
ONCE = ("color=c=black@0:s=1920x1080,format=rgba,trim=end_frame=1[bg];[1:v]format=rgba[lg];"
        f"[bg][lg]overlay=40:40:format=rgb,{TEXT}")
HABLE = ("zscale=w=1920:h=1080:t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
         "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
OV = "[v][o]overlay=eof_action=repeat,format=nv12"


def ff(*args, binary=FF):
    return [binary, "-v", "error", "-nostdin", "-y", *args]


def graph(video, g, pre=()):
    return ff(*pre, "-i", video, "-i", LOGO, "-filter_complex", g)


def ours(video, *args):
    return [OURS, "-q", "-y", "--size", "1920x1080", *args, video]


DECOR = ["--logo", LOGO, "--text", "smear benchmark"]
CMD = {
    # opponent A: software decode and filters, libx264 medium crf 23
    "A1": ff("-i", SDR, "-vf", "scale=1920:1080", *X264),
    "A2": graph(SDR, f"[0:v]scale=1920:1080[v];[v][1:v]overlay=40:40,{TEXT}") + X264,
    "A3": ff("-i", HDR, "-vf", HABLE, *X264),
    "A4": graph(HDR, f"[0:v]{HABLE}[v];[v][1:v]overlay=40:40,{TEXT}") + X264,
    "ours1": ours(SDR), "ours2": ours(SDR, *DECOR),
    "ours3": ours(HDR, "--sdr"), "ours4": ours(HDR, "--sdr", *DECOR),
    # candidates for opponent B
    "1hw": ff(*HW, "-i", SDR, "-vf", "scale_vt=1920:1080", *VT),
    "1hw_brew": ff(*HW, "-i", SDR, "-vf", "scale_vt=1920:1080", *VT, binary=BREW),
    "1sw": ff("-i", SDR, "-vf", "scale=1920:1080,format=nv12", *VT),
    "1sw_brew": ff("-i", SDR, "-vf", "scale=1920:1080,format=nv12", *VT, binary=BREW),
    "1swup": ff(*UP, "-i", SDR, "-vf", "format=nv12,hwupload,scale_vt=1920:1080", *VT),
    "2hw": graph(SDR, f"{ONCE}[o];[0:v]scale_vt=1920:1080,hwdownload,format=nv12[v];{OV}", HW) + VT,
    "2sw_once": graph(SDR, f"{ONCE}[o];[0:v]scale=1920:1080[v];{OV}") + VT,
    "2sw": graph(SDR, f"[0:v]scale=1920:1080[v];[v][1:v]overlay=40:40,{TEXT},format=nv12") + VT,
    "2cl": graph(SDR, f"{ONCE},format=yuva420p,hwupload[o];[0:v]scale_vt=1920:1080,hwmap[v];"
                      "[v][o]overlay_opencl,hwmap=mode=read,format=nv12", CL + HW) + VT,
    "3vt": ff(*HW, "-i", HDR, "-vf", f"scale_vt=1920:1080:{CM}", *VT),
    "3vt_tag": ff(*HW, "-i", HDR, "-vf", f"scale_vt=1920:1080:{CM},{TAG}", *VT),
    "3vt_nv12": ff(*HW, "-i", HDR, "-vf", f"scale_vt=1920:1080:{CM},{TAG},hwdownload,format=p010le,format=nv12", *VT),
    "3vt_sws": ff(*HW, "-i", HDR, "-vf", f"{SWS},format=nv12,{TAG}", *VT),
    "3cl": ff(*CL, *HW, "-i", HDR, "-vf", "scale_vt=1920:1080,hwmap=derive_device=opencl,tonemap_opencl="
              "tonemap=hable:t=bt709:m=bt709:p=bt709:r=tv:format=nv12,hwdownload,format=nv12", *VT),
    "3zs": ff(*HW, "-i", HDR, "-vf", f"scale_vt=1920:1080,hwdownload,format=p010le,{HABLE},format=nv12", *VT),
    "4vt": graph(HDR, f"[0:v]scale_vt=1920:1080:{CM},{TAG},hwdownload,format=p010le,format=yuv420p[v];"
                      f"[v][1:v]overlay=40:40,{TEXT},format=nv12", HW) + VT,
    "4sws_once": graph(HDR, f"{ONCE}[o];[0:v]{SWS},format=yuv420p,{TAG}[v];{OV}", HW) + VT,
    "4sws": graph(HDR, f"[0:v]{SWS},format=yuv420p,{TAG}[v];[v][1:v]overlay=40:40,{TEXT},format=nv12", HW) + VT,
    "4sws_nv12": graph(HDR, f"{ONCE}[o];[0:v]{SWS},format=nv12,{TAG}[v];[v][o]overlay=eof_action=repeat:format=auto,format=nv12", HW) + VT,
}
# opponent B: the fastest candidate that gives a right picture
B = {1: os.environ.get("B1", "1sw"), 2: os.environ.get("B2", "2sw"),
     3: os.environ.get("B3", "3vt_sws"), 4: os.environ.get("B4", "4sws_once")}
SETS = {str(n): [f"ours{n}", f"A{n}", B[n]] for n in B}


def busy_seconds():
    """CPU seconds the whole machine has worked since boot (user + system + nice)."""
    lib = ctypes.CDLL(None)
    ticks, count = (ctypes.c_uint * 4)(), ctypes.c_uint(4)
    lib.mach_host_self.restype = ctypes.c_uint
    if lib.host_statistics(lib.mach_host_self(), 3, ticks, ctypes.byref(count)):
        raise OSError("host_statistics")
    return (ticks[0] + ticks[1] + ticks[3]) / os.sysconf("SC_CLK_TCK")


def sh(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def alike(rate):
    """For both sides of a comparison: exact frame times, and the same colour tags. Without the tags
    ffmpeg converts one side from BT.601 to BT.709 when only the other one says BT.709."""
    return f"settb=1/{rate},setpts=N,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"


def score(binary, *args):
    """Runs a comparison and returns its output. A colour conversion that ffmpeg puts in by itself is an error."""
    p = subprocess.run([binary, "-hide_banner", "-v", "verbose", "-nostdin", *args, "-f", "null", "-"], capture_output=True, text=True)
    if p.returncode:
        sys.exit("comparison failed: " + p.stderr[-800:])
    for a, b in re.findall(r"auto_scale.* csp:(\S+ range:\S+) .*-> .* csp:(\S+ range:\S+) ", p.stderr):
        if a != b:
            sys.exit(f"ffmpeg converts colours on its own before comparing: {a} to {b}")
    return p.stdout


def wait_calm():
    started = time.time()
    time.sleep(3)
    while os.getloadavg()[0] >= 3:
        if time.time() - started > 240:
            sys.exit("load stays above 3, giving up")
        time.sleep(2)
    if "AC Power" not in sh("pmset", "-g", "batt"):
        sys.exit("not on mains power")
    return round(time.time() - started, 1)


def command(name):
    args = CMD[name]
    if name.endswith("_brew"):
        return [alternate(BREW), *args[1:]]
    return args


def run(name, round_no, label):
    args = command(name)
    target = f"{OUT}/{label}.mp4"
    waited, load, therm = wait_calm(), os.getloadavg()[0], sh("pmset", "-g", "therm")
    busy, t = busy_seconds(), time.monotonic()
    p = subprocess.run(["/usr/bin/time", "-l", *args, target], capture_output=True, text=True)
    wall, busy = time.monotonic() - t, busy_seconds() - busy
    err = p.stderr
    row = dict(ffmpeg_version=ref.VERSION, name=name, label=label, round=round_no, rc=p.returncode, wall=round(wall, 3),
               cpu=sum(float(re.search(rf"([\d.]+) {k}", err)[1]) for k in ("user", "sys")),
               machine_cpu=round(busy, 2),
               footprint=int(re.search(r"(\d+)\s+peak memory footprint", err)[1]),
               rss=int(re.search(r"(\d+)\s+maximum resident", err)[1]),
               size=os.path.getsize(target) if p.returncode == 0 else 0, waited=waited, load=round(load, 2),
               therm_same=therm == sh("pmset", "-g", "therm"),
               therm="ok" if therm.count("No ") >= 3 else therm, at=time.strftime("%H:%M:%S"))
    if p.returncode:
        row["error"] = err[:400]
    with open(LOG, "a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"{label:9} {name:9} r{round_no} rc={p.returncode} {wall:6.2f} s cpu {row['cpu']:6.1f} "
          f"machine {busy:6.1f} mem {row['footprint'] >> 20} MiB size {row['size'] >> 10} KiB "
          f"load {load:.1f} waited {waited:.0f} {row['therm']}", flush=True)
    return p.returncode


def show():
    rows = [json.loads(l) for l in open(LOG)]
    if any(row.get("ffmpeg_version") != ref.VERSION for row in rows):
        sys.exit(f"Expected an FFmpeg {ref.VERSION} benchmark log")
    med = {}
    for label in sorted({r["label"] for r in rows}):
        rs = [r for r in rows if r["label"] == label and r["round"] > 0]
        if not rs:
            continue
        w = [r["wall"] for r in rs]
        m = lambda k: statistics.median(r[k] for r in rs)
        med[label] = statistics.median(w)
        drift = abs(w[-1] - w[0]) / w[0] * 100
        print(f"{label:9} {rs[0]['name']:9} n={len(w)} median {med[label]:.2f} s ({min(w):.2f}-{max(w):.2f}) "
              f"first/last {drift:.1f}% cpu {m('cpu'):.1f} machine {m('machine_cpu'):.1f} "
              f"footprint {m('footprint') / 2**20:.0f} MiB rss {m('rss') / 2**20:.0f} MiB size {m('size') / 1e6:.1f} MB")
    for n in "1234":
        if f"job{n}-ours" in med:
            o = med[f"job{n}-ours"]
            print(f"job {n}: ours is {med[f'job{n}-B'] / o:.2f} x B, {med[f'job{n}-A'] / o:.2f} x A")


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what in ("round", "candidates", "references"):
        os.makedirs(OUT, exist_ok=True)
    if what == "round":
        names, r = SETS[sys.argv[2]], int(sys.argv[3])
        order = [(k, names[k]) for k in range(3)]
        order = order[r % 3:] + order[:r % 3]
        sys.exit(max(run(n, r, f"job{sys.argv[2]}-{'ours A B'.split()[k]}") for k, n in order))
    elif what == "candidates":
        for n in sys.argv[2:]:
            run(n, 0, n)
    elif what == "references":
        for n in sys.argv[2:] or "234":
            for who, name in zip(("ours", "A", "B"), SETS[n]):
                cmd = ["200M" if a == "8M" else "4" if a == "23" else a for a in command(name)]
                if who == "ours":
                    cmd[1:1] = ["--bitrate", "200M"]
                subprocess.run([*cmd, f"{OUT}/ref{n}-{who}.mp4"], check=True)
    elif what == "commands":
        for n, names in SETS.items():
            for who, name in zip(("ours", "A", "B"), names):
                print(f"# job {n}, {who}\n{shlex.join([*command(name), 'out.mp4'])}".replace(ROOT, "~/smear"))
    elif what == "show":
        show()
    else:
        sys.exit(__doc__)
