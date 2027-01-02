#!/usr/bin/env python3
"""Checks what bbgif, bbloud and bbmp3 write on the Mac, without numpy and Pillow, which their own scripts need.

  mac-check.py gif|loud|mp3 MEDIA_DIR BIN_DIR WORK_DIR OUT.jsonl

gif    every clip with every dithering: ffmpeg and Apple's ImageIO (BIN_DIR/apple-gif, from scripts/apple-gif.m) must show the
       same pixels, count and times; PSNR and size beside ffmpeg's own GIF; the same bytes from standard input and with one thread
loud   loudness, range and true peak beside ffmpeg's ebur128 in many formats; levelled files measured by ffmpeg
mp3    files by LAME in many settings against ffmpeg and mpg123; files by bbmp3 decoded by both

Every line of OUT.jsonl has "ok"; the exit status is 1 if one is false. The inputs come from scripts/mac-media.sh.
"""
import array, hashlib, itertools, json, math, os, re, subprocess, sys

from bench_reference import ref

FFMPEG, _ = ref.pair()
what, M, B, T, OUT = sys.argv[1], *map(os.path.abspath, sys.argv[2:6])
os.makedirs(T, exist_ok=True)
FF = [FFMPEG, "-v", "error", "-nostdin", "-y"]
rows = []


def run(cmd, **more):
    p = subprocess.run(cmd if isinstance(cmd, list) else cmd.split(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, **more)
    return p.returncode, p.stdout, p.stderr.decode(errors="replace")


def must(cmd, **more):
    code, out, err = run(cmd, **more)
    if code: sys.exit(f"{cmd}: {err}")
    return out


def note(ok, **row):
    rows.append(dict(ok=bool(ok), **row))
    print(json.dumps(rows[-1]), flush=True)


def sha(path): return hashlib.sha256(open(path, "rb").read()).hexdigest()


# --- GIF

def gif():
    pal = "split[a][b];[a]palettegen[p];[b][p]paletteuse"
    raw = "-f rawvideo -pix_fmt rgb24 -s 640x360 -r 12 -i".split()
    psnr = "[0]settb=1/12,setpts=N,format=gbrp[a];[1]settb=1/12,setpts=N,format=gbrp[b];[a][b]psnr"

    def score(src, path):
        e = run([FFMPEG, "-hide_banner", "-nostdin", *raw, src, "-i", path, "-filter_complex", psnr, "-f", "null", "-"])[2]
        return float(re.search(r"average:(\S+)", e).group(1))

    for clip in ("camera", "screen", "gradient", "still", "fractal"):
        src = f"{M}/{clip}.rgb"
        n = os.path.getsize(src) // (640 * 360 * 3)
        for dither, use in (("none", "=dither=none"), ("ordered", "=dither=bayer:bayer_scale=5"), ("diffusion", "=dither=atkinson")):
            a, b = f"{T}/a.gif", f"{T}/b.gif"
            ours = [f"{B}/bbgif", *f"make --size 640x360 --fps 12 --dither {dither}".split()]
            must(ours + ["--in", src, "-o", a])
            same = sha(a)
            must(ours + ["--in", src, "--threads", "1", "-o", b])
            one = sha(b) == same
            with open(src, "rb") as f: must(ours + ["-o", b, "--memory", "20"], stdin=f)
            piped = sha(b) == same
            must([*FF, *raw, src, "-filter_complex", pal + use, b])
            must([*FF, "-i", a, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgba", f"{T}/ff.rgba"])
            delays = [int(x) for x in must([f"{B}/apple-gif", a, f"{T}/apple.rgba"]).split()]
            due = [(i * 200 + 12) // 24 for i in range(n + 1)]
            starts = [int(x.split(b",")[0]) for x in must(f"ffprobe -v error -show_entries frame=pts -of csv=p=0 {a}").split()]
            right = dict(frames=os.path.getsize(f"{T}/ff.rgba") == n * 640 * 360 * 4, same_pixels_in_imageio=sha(f"{T}/ff.rgba") == sha(f"{T}/apple.rgba"),
                         times_ffmpeg=starts == due[:n], times_imageio=delays == [y - x for x, y in zip(due, due[1:])], one_thread_same=one, stdin_same=piped)
            note(all(right.values()), clip=clip, dither=dither, frames=n, wrong=[k for k, v in right.items() if not v], psnr=score(src, a), psnr_ffmpeg=score(src, b),
                 bytes=os.path.getsize(a), bytes_ffmpeg=os.path.getsize(b))


# --- loudness

def loud():
    def theirs(path):
        p = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-nostdin", "-i", path, "-af", "ebur128=peak=true:framelog=quiet:metadata=1,ametadata=print:file=-", "-f", "null", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        last = dict(l[11:].split("=") for l in p.stdout.splitlines() if l.startswith("lavfi.r128."))
        peak = float(re.search(r"Peak:\s+(\S+)", p.stderr[p.stderr.rindex("Summary:"):]).group(1))
        tops = [float(v) for k, v in last.items() if k.startswith("true_peaks_ch")]
        if tops and max(tops) > 0 and abs(20 * math.log10(max(tops)) - peak) < 0.06: peak = 20 * math.log10(max(tops))
        return dict(integrated=float(last["I"]), range=float(last["LRA"]), true_peak=round(peak, 3))

    def measure(name, path, allowed=0.1, reason=""):
        a, b = json.loads(must([f"{B}/bbloud", "measure", path])), theirs(path)
        d = {k: round(a[k] - b[k], 3) for k in b}
        note(abs(d["integrated"]) <= allowed and abs(d["true_peak"]) <= 0.2, job="measure", clip=name, bbloud={k: a[k] for k in b}, minus_ffmpeg=d, **({"reason": reason} if reason else {}))

    w = f"{T}/w.wav"
    for clip in ("talk", "music"):
        measure(clip, f"{M}/{clip}1.wav")
        for kind in ("s16le", "s24le", "s32le", "f32le"):
            must([*FF, "-i", f"{M}/{clip}1.wav", "-c:a", "pcm_" + kind, w])
            measure(f"{clip} {kind}", w)
        for rate in (8000, 11025, 16000, 22050, 32000, 44100, 88200, 96000, 192000):
            must([*FF, "-i", f"{M}/{clip}1.wav", "-ar", str(rate), "-c:a", "pcm_s24le", w])
            measure(f"{clip} {rate} Hz", w, 0.35 if rate < 16000 else 0.1, "low rates: ffmpeg bends the filter, see docs/loudness.md" if rate < 16000 else "")
    for name, pan in (("mono", "mono|c0=c0"), ("5.1", "5.1|c0=0.4*c0|c1=0.4*c1|c2=0.5*c0|c3=0.3*c1|c4=0.3*c1|c5=0.3*c0")):
        must([*FF, "-i", f"{M}/music1.wav", "-af", "pan=" + pan, "-c:a", "pcm_s24le", w])
        measure("music " + name, w)
    for clip in ("talk", "music"):
        for to in (-23, -16, -14):
            r = json.loads(must([f"{B}/bbloud", "level", "--to", str(to), "--peak", "-1.5", f"{M}/{clip}1.wav", "-o", w]))
            one = sha(w)
            must([f"{B}/bbloud", "level", "--threads", "1", "--to", str(to), "--peak", "-1.5", f"{M}/{clip}1.wav", "-o", w])
            b = theirs(w)
            off, over = round(b["integrated"] - to, 3), round(b["true_peak"] + 1.5, 3)
            note((abs(off) <= (0.1 if r["method"] == "gain" else 0.5) or not r["reached"]) and over <= 0.1 and sha(w) == one, job="level", clip=clip, target=to, method=r["method"],
                 gain_db=r["gain_db"], limiter_max_db=r["limiter_max_db"], reached=r["reached"], loudness_off=off, peak_over=over, one_thread_same=sha(w) == one)


# --- MP3

RMS, TOP = 2 ** -15 / 12 ** 0.5, 2 ** -14


def floats(cmd):
    code, out, err = run(cmd)
    a = array.array("f")
    a.frombytes(out[:len(out) // 4 * 4])
    return a, err


def distance(a, b):
    n, total, top = min(len(a), len(b)), 0.0, 0.0
    for x, y in zip(a, b):
        e = x - y
        total += e * e
        if e > top: top = e
        elif -e > top: top = -e
    return (total / n) ** 0.5 if n else 0.0, top


def mp3():
    sounds = []
    for name, src, more in (("music", "music1", []), ("talk_mono", "talk1", ["-ac", "1"])):
        sounds.append(f"{T}/{name}.wav")
        must([*FF, "-ss", "7", "-t", "5", "-i", f"{M}/{src}.wav", *more, "-c:a", "pcm_s16le", sounds[-1]])
    settings = [f"--resample {r} -m {m} -b 128" for r in (32, 44.1, 48) for m in "sjm"] + [f"--resample 44.1 -m j -b {b}" for b in (32, 64, 96, 160, 192, 256, 320)]
    settings += [f"--resample {r} -m {m} -b {b}" for r in (16, 22.05, 24) for m, b in (("j", 64), ("s", 160), ("m", 32))]
    settings += [f"--resample {r} -m {m} -b {b}" for r in (8, 11.025, 12) for m, b in (("j", 16), ("s", 64), ("m", 8))]
    settings += ["-V 0", "-V 4", "-V 9", "--abr 140", "-m f -b 128", "-b 128 -p", "-b 128 --nores", "-b 128 -t", "-b 128 --allshort", "-b 128 --noshort"]
    for src, opt in itertools.product(sounds, settings):
        f, w = f"{T}/l.mp3", f"{T}/l.wav"
        if os.path.exists(f): os.remove(f)
        if run(["lame", "--quiet", *opt.split(), src, f])[0] or not os.path.exists(f):
            note(True, job="decode", sound=os.path.basename(src), options=opt, skipped="LAME refuses these options")
            continue
        must([f"{B}/bbmp3", "decode", f, "-o", w, "--format", "f32"])
        a, row, good = array.array("f"), {}, True
        a.frombytes(open(w, "rb").read()[56:])
        for name, cmd in (("ffmpeg", [FFMPEG, "-v", "error", "-i", f, "-f", "f32le", "-"]), ("mpg123", ["mpg123", "-q", "-e", "f32", "-s", f])):
            b, _ = floats(cmd)
            rms, top = distance(a, b)
            row[name] = dict(length=len(b) - len(a), rms=float("%.2g" % rms), top=float("%.2g" % top))
            good = good and len(a) == len(b) and rms < RMS and top <= TOP
        note(good, job="decode", sound=os.path.basename(src), options=opt, **row)
    lengths = [0, 1, 575, 576, 1151, 1152, 1153, 94, 95, 96, 50000, 131072, 150001]
    for i, (src, rate, ch, kbits) in enumerate(itertools.product(sounds, (32000, 44100, 48000), (1, 2), (128, 160, 192, 224, 256, 320))):
        n, form = lengths[i % len(lengths)], ("pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le")[i % 4]
        w, m, one = f"{T}/e.wav", f"{T}/e.mp3", f"{T}/one.mp3"
        must([*FF, "-i", src, "-ac", str(ch), "-af", f"aresample={rate},atrim=end_sample={n}", "-c:a", form, w])
        must([f"{B}/bbmp3", "encode", w, "--bitrate", str(kbits), "-o", m])
        must([f"{B}/bbmp3", "encode", w, "--bitrate", str(kbits), "--threads", "1", "-o", one])
        wrong, snr, a = [] if sha(m) == sha(one) else ["one thread differs"], None, floats([FFMPEG, "-v", "error", "-i", w, "-f", "f32le", "-"])[0]
        for name, cmd in (("ffmpeg", [FFMPEG, "-v", "warning", "-i", m, "-f", "f32le", "-"]), ("mpg123", ["mpg123", "-q", "-e", "f32", "-s", m])):
            b, said = floats(cmd)
            said = [x for x in said.split("\n") if x and "detected only with low score" not in x]
            if said and n: wrong.append(name + ": " + said[0][:200])
            if len(b) != len(a): wrong.append(f"{name}: {len(b) // ch} samples, not {len(a) // ch}")
            elif n >= 50000:
                snr = round(10 * math.log10((sum(x * x for x in a) + 1e-9) / (distance(a, b)[0] ** 2 * len(a) + 1e-9)), 1)
                if snr < 3: wrong.append(f"{name}: noise only {snr} dB below the sound")
        note(not wrong and len(a) == n * ch, job="encode", sound=os.path.basename(src), rate=rate, channels=ch, kbits=kbits, samples=n, format=form, snr=snr, wrong=wrong)


{"gif": gif, "loud": loud, "mp3": mp3}[what]()
open(OUT, "w").write("".join(json.dumps(r) + "\n" for r in rows))
bad = sum(not r["ok"] for r in rows)
print(what, len(rows), "checks,", bad, "not ok")
sys.exit(bad > 0)
