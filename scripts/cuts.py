#!/usr/bin/env python3
"""Scene cuts: test material with known cuts, and what `smear cuts` makes of it.

  cuts.py film NAME              bring a film from media/films to 1280 wide H.264 (bunny at 30 frames/s)
  cuts.py mixed NAME SEED CLIP...  pieces of the clips with a hard cut between any two
  cuts.py quiet NAME SEED CLIP...  no cut at all: flashes, fast pans, fades, dissolves, shaking
  cuts.py candidates NAME        places in a film that might be a cut, for labelling by eye
  cuts.py sheet NAME OUT.jpg N...  the frames before and after each place
  cuts.py judge NAME...          compare with the truth: $SMEAR_CUT_LABELS/NAME.txt for films
  cuts.py blended NAME           convert with --fps and look at the frames made at every true cut
"""
import json, os, random, re, subprocess, sys, tempfile
import bench
from bench import FF, OURS, OUT, PROBE, ROOT

MEDIA = f"{ROOT}/media/cuts"
TRUTH = os.environ.get("SMEAR_CUT_LABELS", MEDIA)  # films, labelled by eye; generated clips have theirs in MEDIA
X = "-an -c:v libx264 -preset veryfast -crf 14 -bf 0 -g 60 -pix_fmt yuv420p -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv".split()
FILMS = {"tears": ("films/tears_of_steel_720p.mov", "null"), "sintel": ("films/sintel.mkv", "null"),
         "bunny": ("fps/bunny.mp4", "select=not(mod(n\\,2)),setpts=N/30/TB,scale=1280:-2")}


def ff(*args):
    subprocess.run([FF, "-v", "error", "-nostdin", "-y", *args], check=True)


def frames_of(path):
    return int(bench.sh(PROBE, "-v", "error", "-count_packets", "-select_streams", "v", "-show_entries", "stream=nb_read_packets",
                        "-of", "csv=p=0", path).split()[0].strip(","))


def film(name):
    src, f = FILMS[name]
    rate = ["-r", "30"] if name == "bunny" else []
    ff("-i", f"{ROOT}/media/{src}", "-map", "0:v:0", "-vf", f, *rate, *X, f"{MEDIA}/{name}.mp4")
    print(name, frames_of(f"{MEDIA}/{name}.mp4"))


def join(name, parts, cuts, kinds):
    with open(f"{MEDIA}/{name}.list", "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    ff("-f", "concat", "-safe", "0", "-i", f"{MEDIA}/{name}.list", "-c", "copy", f"{MEDIA}/{name}.mp4")
    with open(f"{MEDIA}/{name}.txt", "w") as f:
        f.writelines(f"{c} {k}\n" for c, k in zip(cuts, kinds))
    print(name, frames_of(f"{MEDIA}/{name}.mp4"), "frames", len(cuts), "cuts")


def mixed(name, seed, clips):
    """A third of the pieces as they are, a third dark, a third from the clip just seen: a jump in time and a closer view."""
    r, parts, cuts, kinds, at = random.Random(seed), [], [], [], 0
    last = None
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        for i in range(75):
            kind = ("plain", "dark", "similar")[i // 25]
            n = r.randint(8, 30)
            clip = last[0] if kind == "similar" and i % 2 and last else r.choice([c for c in clips if not last or c != last[0]])
            total = frames_of(f"{ROOT}/media/fps/{clip}-half.mp4")
            start = r.randint(0, max(0, total - n - 1))
            f = "null"
            if kind == "dark":
                f = "lutyuv=y=16+(val-16)*0.13:u=128+(val-128)*0.3:v=128+(val-128)*0.3"
            if kind == "similar" and i % 2:
                start = (last[1] + 35) % max(1, total - n - 1)
                f = f"crop=iw*0.8:ih*0.8:iw*{r.uniform(0, .2):.3f}:ih*{r.uniform(0, .2):.3f},scale=1920:1080"
            out = f"{tmp}/{i:03}.ts"
            ff("-i", f"{ROOT}/media/fps/{clip}-half.mp4", "-vf", f"trim=start_frame={start}:end_frame={start + n},setpts=N/30/TB,{f}", "-r", "30", *X, out)
            if i:
                cuts.append(at)
                kinds.append(f"{kind} {last[0]}-{clip}")
            at += frames_of(out)
            last = (clip, start)
            parts.append(out)
        join(name, parts, cuts, kinds)


def quiet(name, seed, clips):
    """One continuous picture: every change of clip is a dissolve or a fade through black."""
    r = random.Random(seed)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        parts = []
        for i in range(30):
            clip = r.choice(clips)
            src, kind = f"{ROOT}/media/fps/{clip}-half.mp4", ("flash", "pan", "shake", "fade", "zoom")[i % 5]
            total = frames_of(src)
            if kind == "flash":  # white for 1 to 3 frames, half to full strength, four times
                at = [r.randint(8 + 15 * k, 18 + 15 * k) for k in range(4)]
                on = "+".join(f"between(n,{a},{a + r.randint(0, 2)})" for a in at)
                f = f"lutyuv=y=val+(235-val)*{r.uniform(.5, 1):.2f}:u=128+(val-128)*.3:v=128+(val-128)*.3:enable='{on}'"
                f += f",trim=end_frame={total}"
            elif kind == "pan":  # over one enlarged picture, up to 5 % of the width per frame
                v = r.uniform(30, 95)
                f = f"trim=end_frame=1,loop=74:1,setpts=N/30/TB,scale=3840:2160,crop=1920:1080:'960+950*sin(n*{v / 950:.4f})':'540+300*sin(n*{r.uniform(.01, .05):.3f})'"
            elif kind == "shake":
                f = (f"scale=2304:1296,crop=1920:1080:'192+60*sin(n*{r.uniform(1, 2):.2f})+80*sin(n*{r.uniform(.3, .7):.2f})'"
                     f":'108+50*sin(n*{r.uniform(1, 2):.2f})+40*sin(n*{r.uniform(.3, .7):.2f})'")
            elif kind == "fade":  # out and in again within 8 to 12 frames each
                a, d = total // 3, r.randint(8, 12)
                f = f"split[p][q];[p]trim=end_frame={a + d},fade=out:{a}:{d}[p];[q]trim=start_frame={a + d},setpts=PTS-STARTPTS,fade=in:0:{d}[q];[p][q]concat=n=2"
            else:  # fast zoom
                f = f"trim=end_frame=1,loop=74:1,setpts=N/30/TB,scale=w='2*trunc(960*(1+0.9*abs(sin(n*{r.uniform(.05, .12):.3f}))))':h=-2:eval=frame,crop=1920:1080"
            out = f"{tmp}/{i:03}.mp4"
            ff("-i", src, "-filter_complex", f"[0:v]setpts=N/30/TB,{f},setsar=1,fps=30,format=yuv420p", *X, out)
            parts.append((out, frames_of(out), kind))
        graph, last, length = "", "0:v", parts[0][1] / 30
        for i in range(1, len(parts)):
            d = r.randint(10, 24) / 30
            graph += f"[{last}][{i}:v]xfade=transition={'fade' if i % 3 else 'fadeblack'}:duration={d:.4f}:offset={length - d:.4f}[x{i}];"
            last, length = f"x{i}", length - d + parts[i][1] / 30
        inputs = [a for p in parts for a in ("-i", p[0])]
        ff(*inputs, "-filter_complex", graph.rstrip(";"), "-map", f"[{last}]", "-r", "30", *X, f"{MEDIA}/{name}.mp4")
    open(f"{MEDIA}/{name}.txt", "w").close()
    print(name, frames_of(f"{MEDIA}/{name}.mp4"), "frames, no cut")


def scores(name):
    out = subprocess.run([OURS, "cuts", "--scores", f"{MEDIA}/{name}.mp4"], capture_output=True, text=True, check=True).stdout
    return {int(a): (float(t), float(s), c == "1") for a, t, s, c in (l.split() for l in out.splitlines())}


def candidates(name):
    """Union of two views: ffmpeg's scene score from 0.15, and peaks of our own mismatch from 0.25."""
    p = subprocess.run([FF, "-v", "info", "-nostdin", "-i", f"{MEDIA}/{name}.mp4", "-vf",
                        "scale=320:-2,select='gte(scene,0)',metadata=print:key=lavfi.scene_score", "-f", "null", "-"], capture_output=True, text=True)
    theirs = [float(x) for x in re.findall(r"scene_score=([\d.]+)", p.stderr)]
    ours = scores(name)
    for i in sorted(ours):
        a = theirs[i] if i < len(theirs) else 0
        near = max(ours[k][1] for k in (i - 1, i + 1) if k in ours)
        if a >= 0.15 or ours[i][1] >= 0.25 and ours[i][1] > 1.15 * near:
            print(i, ours[i][1], a, int(ours[i][2]))


def sheet(name, out, places):
    """Four frames per place: two before, two from it on."""
    want = [p + k for p in places for k in (-2, -1, 0, 1)]
    def either(ws):  # as a tree: ffmpeg's expressions may not be nested deeper than 100
        return f"eq(n,{ws[0]})" if len(ws) == 1 else f"({either(ws[:len(ws) // 2])}+{either(ws[len(ws) // 2:])})"
    sel = either(sorted(set(want)))
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        ff("-i", f"{MEDIA}/{name}.mp4", "-vf", f"select='{sel}',scale=240:-2,drawtext=fontfile=/System/Library/Fonts/Helvetica.ttc:text='%{{pts\\:hms}}':fontsize=14:fontcolor=yellow:x=4:y=4", "-fps_mode", "passthrough", f"{tmp}/%05d.png")
        have = {w: f"{tmp}/{i + 1:05}.png" for i, w in enumerate(sorted(set(want)))}
        for i, w in enumerate(want):
            if os.path.exists(have.get(w, "")):
                os.link(have[w], f"{tmp}/s{i:05}.png")
            else:
                sys.exit(f"no frame {w}")
        ff("-i", f"{tmp}/s%05d.png", "-vf", f"tile=8x{(len(places) + 1) // 2}:padding=3", "-frames:v", "1", "-q:v", "4", out)


def truth(name):
    path = f"{MEDIA}/{name}.txt" if os.path.exists(f"{MEDIA}/{name}.txt") else f"{TRUTH}/{name}.txt"
    rows = [l.split(maxsplit=1) for l in open(path) if l.strip() and l[0] != "#"]
    return {int(r[0]): (r[1].strip() if len(r) > 1 else "") for r in rows}


def judge(names):
    for name in names:
        t, s = truth(name), scores(name)
        found = {i for i, v in s.items() if v[2]}
        cuts = {i for i, k in t.items() if not k.startswith("ignore")}
        missed, wrong = sorted(cuts - found), sorted(found - set(t))
        minutes = max(v[0] for v in s.values()) / 60
        print(json.dumps(dict(clip=name, frames=len(s) + 1, minutes=round(minutes, 2), cuts=len(cuts), found=len(cuts & found),
                              share=round(100 * len(cuts & found) / len(cuts), 1) if cuts else None, false=len(wrong),
                              false_per_minute=round(len(wrong) / minutes, 2),
                              missed=[(i, s[i][1], t[i]) for i in missed], wrong=[(i, s[i][1]) for i in wrong])))


def blended(name):
    """Small grey frames of the output: a made frame at a cut must equal the one before or after it."""
    out = f"{OUT}/cuts-{name}.mp4"
    rate = subprocess.run([PROBE, "-v", "error", "-select_streams", "v", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", f"{MEDIA}/{name}.mp4"],
                          capture_output=True, text=True).stdout.strip().strip(",")
    a, b = map(int, rate.split("/"))
    subprocess.run([OURS, "-q", "-y", "--fps", f"{2 * a}/{b}", "--bitrate", "16M", f"{MEDIA}/{name}.mp4", out], check=True)
    W, H = 160, 90
    p = subprocess.Popen([FF, "-v", "error", "-nostdin", "-i", out, "-vf", f"scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    cuts = [i for i, k in truth(name).items() if not k.startswith("ignore")]
    want = {2 * c + k: None for c in cuts for k in (-2, -1, 0)}
    n = 0
    while True:
        d = p.stdout.read(W * H)
        if len(d) < W * H:
            break
        if n in want:
            want[n] = d
        n += 1
    os.remove(out)
    diff = lambda x, y: sum(abs(i - j) for i, j in zip(x, y)) / (W * H)
    bad = []
    for c in cuts:
        before, made, after = (want[2 * c + k] for k in (-2, -1, 0))
        near, whole = min(diff(made, before), diff(made, after)), diff(before, after)
        # coding noise is well below one step; a blend lies far from both
        if near > max(0.6, 0.12 * whole):
            bad.append((c, round(near, 2), round(whole, 2)))
    print(json.dumps(dict(clip=name, frames=n, source=frames_of(f"{MEDIA}/{name}.mp4"), cuts=len(cuts), clean=len(cuts) - len(bad),
                          share=round(100 * (1 - len(bad) / len(cuts)), 1), blended=bad)))


if __name__ == "__main__":
    os.makedirs(MEDIA, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    what, a = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if what == "film":
        film(a[0])
    elif what == "mixed":
        mixed(a[0], int(a[1]), a[2:])
    elif what == "quiet":
        quiet(a[0], int(a[1]), a[2:])
    elif what == "candidates":
        candidates(a[0])
    elif what == "sheet":
        sheet(a[0], a[1], list(map(int, a[2:])))
    elif what == "judge":
        judge(a)
    elif what == "blended":
        blended(a[0])
    else:
        sys.exit(__doc__)
